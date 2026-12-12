"""Security building blocks: signed access tokens, role permissions (ACL) and encryption at rest.

* Tokens  : short-lived signed tokens (`Authorization: Bearer ...`) carrying scopes. Browser users keep using the
            HttpOnly session cookie; API clients / mobile apps use tokens.
* ACL     : one table, role -> set of permissions. Routes ask for a permission, never for a role name.
* Encrypt : Fernet (AES-128-CBC + HMAC) for sensitive columns (phone numbers). Keys can be rotated.
"""
import base64
import hashlib
import os
from flask import current_app, g
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy.types import String, TypeDecorator

# ------------------------------------------------------------------ ACL
PERMISSIONS = {
    "customer": {"worker:search", "worker:view", "favorite:manage", "booking:create", "booking:view", "booking:act",
                 "payment:view", "message:use", "ticket:create", "sos:create", "notification:use", "assistant:use"},
    "worker": {"worker:view", "worker:manage", "booking:view", "booking:act", "message:use", "ticket:create",
               "sos:create", "notification:use", "assistant:use", "earnings:view"},
    "admin": {"worker:search", "worker:view", "worker:view", "admin:manage", "notification:use", "assistant:use"},
}


def role_permissions(role):
    return set(PERMISSIONS.get(role, ()))


def can(user, perm):
    """Role must own the permission AND, for token requests, the token must carry that scope."""
    if not user or perm not in role_permissions(user.role):
        return False
    scopes = getattr(g, "token_scopes", None)          # None -> cookie session (full role permissions)
    return scopes is None or perm in scopes


# ------------------------------------------------------------------ tokens
ACCESS_TTL = int(os.getenv("TOKEN_TTL", "3600"))


def _ser():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="homematch.access.v1")


def _fingerprint(user):
    """Changing the password (or deactivating) invalidates every token already issued."""
    return hashlib.sha256((user.password_hash or "").encode()).hexdigest()[:12]


def issue_token(user, scopes=None):
    allowed = role_permissions(user.role)
    scopes = sorted(allowed if not scopes else allowed & set(scopes))
    return _ser().dumps({"uid": user.id, "role": user.role, "scopes": scopes, "fp": _fingerprint(user)}), scopes


def verify_token(token):
    """Return (user, scopes) or (None, None)."""
    from .extensions import db
    from .models import User
    try:
        data = _ser().loads(token, max_age=ACCESS_TTL)
    except (BadSignature, SignatureExpired):
        return None, None
    u = db.session.get(User, data.get("uid"))
    if not u or not u.active or data.get("fp") != _fingerprint(u):
        return None, None
    return u, set(data.get("scopes") or [])


# ------------------------------------------------------------------ encryption at rest
_PREFIX = "enc1:"


def _fernets():
    from cryptography.fernet import Fernet, MultiFernet
    raw = os.getenv("ENCRYPTION_KEYS") or os.getenv("ENCRYPTION_KEY")
    if raw:
        keys = [k.strip().encode() for k in raw.split(",") if k.strip()]
    else:   # dev fallback: derive from SECRET_KEY so nothing breaks; set ENCRYPTION_KEY in production
        secret = (current_app.config.get("SECRET_KEY") if current_app else "dev") or "dev"
        keys = [base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())]
    return MultiFernet([Fernet(k) for k in keys])     # first key encrypts, all keys can decrypt (rotation)


def encrypt(value: str) -> str:
    if not value or value.startswith(_PREFIX):
        return value
    return _PREFIX + _fernets().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    if not value or not value.startswith(_PREFIX):
        return value                                   # legacy plaintext rows still readable
    try:
        return _fernets().decrypt(value[len(_PREFIX):].encode()).decode()
    except Exception:
        current_app.logger.error("could not decrypt a protected value (wrong ENCRYPTION_KEY?)")
        return ""


class EncryptedString(TypeDecorator):
    """Transparent column encryption: Python sees plain text, the database stores ciphertext."""
    impl = String(255)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return encrypt(value) if value else value

    def process_result_value(self, value, dialect):
        return decrypt(value) if value else value


# ------------------------------------------------------------------ password policy
COMMON_PASSWORDS = {"password", "password1", "password123", "12345678", "123456789", "1234567890", "qwerty123", "qwertyuiop",
                    "iloveyou", "admin123", "welcome1", "letmein123", "abc12345", "homematch", "homematch1", "india123",
                    "passw0rd", "p@ssw0rd", "p@ssword1", "11111111", "00000000", "asdfghjkl", "football1", "monkey123"}
SPECIALS = "!@#$%^&*()-_=+[]{};:,.<>/?~|\\'\"`"


def password_problems(pw, email="", name=""):
    """Return a list of unmet rules (empty list = strong enough). Same rules are shown live in the UI."""
    pw = pw or ""
    bad = []
    if not 8 <= len(pw) <= 64:
        bad.append("8 to 64 characters")
    if not any(c.islower() for c in pw):
        bad.append("a lowercase letter")
    if not any(c.isupper() for c in pw):
        bad.append("an uppercase letter")
    if not any(c.isdigit() for c in pw):
        bad.append("a number")
    if not any(c in SPECIALS for c in pw):
        bad.append("a special character such as ! @ # $ %")
    low = pw.lower()
    if low in COMMON_PASSWORDS or low.replace("@", "a").replace("0", "o") in COMMON_PASSWORDS:
        bad.append("not a common password")
    local = (email or "").split("@")[0].lower()
    parts = [x for x in [local] + (name or "").lower().split() if len(x) >= 4]
    if any(x in low for x in parts):
        bad.append("not contain your name or email")
    return bad


def check_password(pw, email="", name=""):
    """Raise ValueError with a friendly message when the password is weak."""
    bad = password_problems(pw, email, name)
    if bad:
        raise ValueError("Password needs: " + ", ".join(bad) + ".")

RESET_TICKET_TTL = 600


def issue_reset_ticket(user):
    """Given only after the OTP was verified. Bound to the email and to the current password hash,
    so it stops working the moment the password is changed (single use, no storage needed)."""
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="homematch.reset.v1").dumps({"e": user.email, "fp": _fingerprint(user)})


def user_for_reset_ticket(ticket, email):
    from .models import User
    from .extensions import db
    try:
        data = URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="homematch.reset.v1").loads(ticket or "", max_age=RESET_TICKET_TTL)
    except (BadSignature, SignatureExpired):
        return None
    u = db.session.query(User).filter(User.email == data.get("e")).first()
    if not u or not u.active or u.email != email or data.get("fp") != _fingerprint(u):
        return None
    return u


fingerprint = _fingerprint          # public name: also stored in the cookie session so a password change logs out other devices
