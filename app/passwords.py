"""Password strength rules. Enforced on the server (register, change, reset); the browser shows the same list live."""
import re

MIN_LEN, MAX_LEN = 8, 128
COMMON = {"password", "password1", "password@123", "passw0rd", "qwerty123", "12345678", "123456789", "1234567890",
          "iloveyou", "admin123", "welcome1", "letmein1", "homematch", "homematch1", "abc12345", "india123"}

RULES = [  # (id, label shown to the user)
    ("length", f"At least {MIN_LEN} characters"),
    ("upper", "One uppercase letter (A-Z)"),
    ("lower", "One lowercase letter (a-z)"),
    ("digit", "One number (0-9)"),
    ("special", "One special character (! @ # $ % & *)"),
    ("personal", "Does not contain your email name or common passwords"),
]


def failures(password, email=""):
    """Return the ids of the rules the password breaks (empty list = strong enough)."""
    pw, bad = password or "", []
    if not MIN_LEN <= len(pw) <= MAX_LEN:
        bad.append("length")
    if not re.search(r"[A-Z]", pw):
        bad.append("upper")
    if not re.search(r"[a-z]", pw):
        bad.append("lower")
    if not re.search(r"\d", pw):
        bad.append("digit")
    if not re.search(r"[^A-Za-z0-9\s]", pw):
        bad.append("special")
    local = (email or "").split("@")[0].lower()
    if pw.lower() in COMMON or (len(local) >= 4 and local in pw.lower()):
        bad.append("personal")
    return bad


def message(bad):
    labels = dict(RULES)
    parts = []
    need = [labels[b].lower() for b in bad if b != "personal"]
    if need:
        parts.append("it needs " + "; ".join(need))
    if "personal" in bad:
        parts.append("it must not contain your email name and must not be a common password")
    return "Password is too weak: " + "; ".join(parts) + "."
