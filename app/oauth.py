"""Single sign-on with Google (OAuth 2.0 authorization-code flow + OpenID Connect userinfo).

Enabled only when GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are set. The user signs in at Google, we never see
their Google password. We require a *verified* Google email, check the `state` value against CSRF, and then
start the same HttpOnly cookie session that password login uses.

Redirect URI to register in Google Cloud Console:   <PUBLIC_URL>/api/auth/oauth/google/callback
"""
import os
import secrets
import requests
from flask import Blueprint, jsonify, redirect, request, session
from sqlalchemy import select
from werkzeug.security import generate_password_hash
from .extensions import db
from .models import User, WorkerProfile
from .ml import AREAS, coords, models
from .observability import log_event

oauth = Blueprint("oauth", __name__, url_prefix="/api/auth/oauth")
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
INFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


def _enabled():
    return bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET"))


def _redirect_uri():
    base = (os.getenv("PUBLIC_URL") or request.host_url).rstrip("/")
    return base + "/api/auth/oauth/google/callback"


@oauth.get("/google/start")
def start():
    if not _enabled():
        return jsonify(error="Google sign-in is not set up."), 404
    role = request.args.get("role")
    session["oauth_state"] = secrets.token_urlsafe(24)
    session["oauth_role"] = role if role in ("customer", "worker") else "customer"
    q = dict(client_id=os.environ["GOOGLE_CLIENT_ID"], redirect_uri=_redirect_uri(), response_type="code",
             scope="openid email profile", state=session["oauth_state"], prompt="select_account")
    return redirect(AUTH_URL + "?" + "&".join(f"{k}={requests.utils.quote(str(v), safe='')}" for k, v in q.items()))


@oauth.get("/google/callback")
def callback():
    if not _enabled():
        return redirect("/#/")
    if not request.args.get("state") or request.args.get("state") != session.pop("oauth_state", None):
        log_event("auth.oauth_bad_state", level="warning")
        return redirect("/#/?auth=failed")
    try:
        tok = requests.post(TOKEN_URL, data=dict(code=request.args.get("code", ""), client_id=os.environ["GOOGLE_CLIENT_ID"],
                            client_secret=os.environ["GOOGLE_CLIENT_SECRET"], redirect_uri=_redirect_uri(),
                            grant_type="authorization_code"), timeout=8).json()
        info = requests.get(INFO_URL, headers={"Authorization": "Bearer " + tok["access_token"]}, timeout=8).json()
    except Exception:
        log_event("auth.oauth_failed", level="warning")
        return redirect("/#/?auth=failed")
    email = (info.get("email") or "").lower()
    if not email or not info.get("email_verified"):
        return redirect("/#/?auth=failed")
    u = db.session.scalar(select(User).where(User.email == email))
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
            db.session.add(WorkerProfile(user_id=u.id, skill="maid", experience=0,
                                         expected_salary=int(models().fair_salary("maid", 0, 4.0, city)), shift="fullday"))
        log_event("auth.oauth_signup", uid=u.id, role=role)
    if not u.active:
        return redirect("/#/?auth=failed")
    db.session.commit()
    session.clear()
    session["uid"] = u.id
    session.permanent = True
    log_event("auth.oauth_login", uid=u.id)
    return redirect("/")
