"""Single sign-on with Google and Facebook (OAuth 2.0 authorization-code flow).

Enabled per provider when <PROVIDER>_CLIENT_ID and <PROVIDER>_CLIENT_SECRET are set (GOOGLE_*, FACEBOOK_*).
The user signs in at the provider; we never see their password there. We check the `state` value (CSRF), then start the
same HttpOnly cookie session that password login uses.

Who gets logged in
  1. Someone who signed in with this provider before: matched by the provider's account id (OAuthIdentity table).
  2. Else, an existing HomeMatch account with the same email: linked ONLY if the provider says the email is verified.
     Google does. Facebook may not, so for Facebook we refuse to link and ask the user to log in with a password.
  3. Else a new account is created.

Redirect URI to register at the provider:   <PUBLIC_URL>/api/auth/oauth/<provider>/callback
"""
import os
import secrets
import requests
from flask import Blueprint, jsonify, redirect, request, session
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash
from .extensions import db
from .models import OAuthIdentity, User, WorkerProfile
from .ml import AREAS, coords, models
from .observability import log_event
from .security import fingerprint

oauth = Blueprint("oauth", __name__, url_prefix="/api/auth/oauth")

PROVIDERS = {
    "google": dict(auth="https://accounts.google.com/o/oauth2/v2/auth", token="https://oauth2.googleapis.com/token",
                   info="https://openidconnect.googleapis.com/v1/userinfo", scope="openid email profile", sub="sub",
                   email_verified=lambda i: bool(i.get("email_verified"))),
    "facebook": dict(auth="https://www.facebook.com/v19.0/dialog/oauth", token="https://graph.facebook.com/v19.0/oauth/access_token",
                     info="https://graph.facebook.com/v19.0/me?fields=id,name,email", scope="email,public_profile", sub="id",
                     email_verified=lambda i: False),
}


def _cfg(name):
    p = PROVIDERS.get(name)
    cid, sec = os.getenv(f"{(name or '').upper()}_CLIENT_ID"), os.getenv(f"{(name or '').upper()}_CLIENT_SECRET")
    return (p, cid, sec) if p and cid and sec else (None, None, None)


def _redirect_uri(name):
    return (os.getenv("PUBLIC_URL") or request.host_url).rstrip("/") + f"/api/auth/oauth/{name}/callback"


def _fail(code="failed"):
    return redirect(f"/#/?auth={code}")


@oauth.get("/<name>/start")
def start(name):
    p, cid, _ = _cfg(name)
    if not p:
        return jsonify(error="This sign-in method is not set up."), 404
    role = request.args.get("role")
    session["oauth_state"] = secrets.token_urlsafe(24)
    session["oauth_role"] = role if role in ("customer", "worker") else "customer"
    q = dict(client_id=cid, redirect_uri=_redirect_uri(name), response_type="code", scope=p["scope"], state=session["oauth_state"])
    if name == "google":
        q["prompt"] = "select_account"
    return redirect(p["auth"] + "?" + "&".join(f"{k}={requests.utils.quote(str(v), safe='')}" for k, v in q.items()))


@oauth.get("/<name>/callback")
def callback(name):
    p, cid, sec = _cfg(name)
    if not p:
        return _fail()
    if not request.args.get("state") or request.args.get("state") != session.pop("oauth_state", None):
        log_event("auth.oauth_bad_state", level="warning", provider=name)
        return _fail()
    try:
        tok = requests.post(p["token"], data=dict(code=request.args.get("code", ""), client_id=cid, client_secret=sec,
                            redirect_uri=_redirect_uri(name), grant_type="authorization_code"), timeout=8).json()
        info = requests.get(p["info"], headers={"Authorization": "Bearer " + tok["access_token"]}, timeout=8).json()
    except Exception:
        log_event("auth.oauth_failed", level="warning", provider=name)
        return _fail()
    sub, email = str(info.get(p["sub"]) or ""), (info.get("email") or "").lower()
    if not sub:
        return _fail()
    ident = db.session.scalar(select(OAuthIdentity).where(OAuthIdentity.provider == name, OAuthIdentity.subject == sub))
    u = db.session.get(User, ident.user_id) if ident else None
    if not u:
        if not email:
            return _fail("noemail")
        u = db.session.scalar(select(User).where(User.email == email))
        if u and not p["email_verified"](info):
            log_event("auth.oauth_link_refused", level="warning", provider=name)
            return _fail("exists")
        if not u:
            role = session.pop("oauth_role", "customer")
            city = "Pune"
            area = next(iter(AREAS[city]))
            lat, lng = coords(city, area)
            u = User(role=role, name=(info.get("name") or email.split("@")[0])[:80], email=email, city=city, area=area,
                     lat=lat, lng=lng, password_hash=generate_password_hash(secrets.token_urlsafe(32)))   # no usable password
            db.session.add(u)
            db.session.flush()
            if role == "worker":
                db.session.add(WorkerProfile(user_id=u.id, skill="maid", experience=0, shift="fullday",
                                             expected_salary=int(models().fair_salary("maid", 0, 4.0, city))))
            log_event("auth.oauth_signup", uid=u.id, role=role, provider=name)
        db.session.add(OAuthIdentity(user_id=u.id, provider=name, subject=sub))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return _fail()
    if not u.active:
        return _fail()
    session.clear()
    session["uid"], session["fp"] = u.id, fingerprint(u)
    session.permanent = True
    log_event("auth.oauth_login", uid=u.id, provider=name)
    return redirect("/")
