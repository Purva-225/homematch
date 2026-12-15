import os
import re
import time
import json
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, date
from functools import wraps
from flask import Blueprint, jsonify, request, session, current_app
from sqlalchemy import select, func, or_, and_
from werkzeug.security import generate_password_hash, check_password_hash
from .extensions import db
from .models import (User, WorkerProfile, Booking, Payment, Review, Message, Ticket, Notification, Favorite,
                     OPEN, PENDING, HOLDING)
from . import services as sv
from .security import can, issue_token, verify_token, fingerprint, ACCESS_TTL, issue_reset_ticket, user_for_reset_ticket
from . import otp, passwords, delivery, mq
from .observability import log_event
from flask import g
from .ml import models, knn_rank, kmeans_segments, coords, AREAS, SKILLS, km
from . import dispatch, pricing
from .models import MatchRequest, RiskEvent, REASONS, Requirement, WorkDay
from . import domestic as dm

api = Blueprint("api", __name__, url_prefix="/api")
PHONE = re.compile(r"(\+?\d[\d\s\-]{8,}\d)")
_tries = defaultdict(list)


# ------------------------------------------------------------------ helpers
def me():
    """Cookie session for browsers; `Authorization: Bearer <token>` for API clients (scoped, short-lived)."""
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        u, scopes = verify_token(auth[7:])
        g.token_scopes = scopes
        g.uid = u.id if u else None
        return u
    uid = session.get("uid")
    u = db.session.get(User, uid) if uid else None
    u = u if u and u.active else None
    if u and "fp" in session and session["fp"] != fingerprint(u):
        u = None                          # password changed elsewhere: this old session is signed out
    g.uid = u.id if u else None
    return u


def need(*checks):
    """need("booking:create") asks the ACL for a permission; need("admin") still accepts plain role names."""
    perms = [c for c in checks if ":" in c]
    roles = [c for c in checks if ":" not in c]

    def deco(f):
        @wraps(f)
        def w(*a, **k):
            u = me()
            if not u:
                return jsonify(error="Please log in."), 401
            if (roles and u.role not in roles) or not all(can(u, p) for p in perms):
                log_event("access.denied", level="warning", uid=u.id, role=u.role, path=request.path)
                return jsonify(error="You do not have permission to do this."), 403
            return f(u, *a, **k)
        return w
    return deco


@api.errorhandler(sv.Conflict)
def _conflict(e):
    return jsonify(error=e.msg), e.code


@api.errorhandler(ValueError)
def _bad(e):
    return jsonify(error="Please check the values you entered."), 400


@api.before_request
def _csrf():
    if request.headers.get("Authorization", "").startswith("Bearer ") or request.path in ("/api/auth/token", "/api/payments/razorpay/callback", "/api/payments/razorpay/webhook"):
        return None                      # token requests carry no cookie, so there is nothing for CSRF to abuse
    if request.method in ("POST", "PATCH", "DELETE", "PUT") and request.headers.get("X-HM") != "1":
        return jsonify(error="Bad request."), 400


def body():
    return request.get_json(silent=True) or {}


def money(n):
    return f"₹{int(n):,}"


def s_user(u):
    d = dict(id=u.id, role=u.role, name=u.name, email=u.email, phone=u.phone, city=u.city, area=u.area, society=u.society or "",
             hm_id=dm.hm_id(u.role, u.id))
    if u.profile:
        d["profile"] = s_profile(u.profile, own=u)
    return d


def s_profile(p, own=None):
    d = dict(skill=p.skill, experience=p.experience, expected_salary=p.expected_salary, shift=p.shift,
             rating=p.rating, jobs_done=p.jobs_done, verified=p.verified, available=p.available, bio=p.bio,
             languages=p.languages, job_type=p.job_type or "full", work_areas=dm.csv(p.work_areas), max_km=p.max_km or 10,
             limits=dm.pick(p.limits, dm.LIMITS), skills_extra=dm.csv(p.skills_extra), docs=dm.pick(p.docs, dm.DOC_KINDS),
             houses_in_society=p.houses_in_society or 0, max_houses_day=p.max_houses_day or 5, open_to_more=bool(p.open_to_more),
             resume_public=bool(p.resume_public))
    if own is not None:                       # private to the worker (and our review team)
        d.update(upi_id=p.upi_id or "", current_salary=p.current_salary or 0, prev_same_society=bool(p.prev_same_society), left_reason=p.left_reason or "",
                 left_issue=bool(p.left_issue), left_note=p.left_note or "", dob=own.dob.isoformat() if own.dob else "",
                 age=dm.age(own.dob), address=own.address or "")
    return d


def trust(p):
    return min(100, int(30 * (p.verified == "verified") + 14 * (p.rating or 0) + min(p.jobs_done, 20) + min(p.experience, 10)))


def s_worker(w, viewer=None, dist=None, score=None, offer=None, eta=None, why=None):
    p = w.profile
    q = sv.queue_length(w.id)
    d = dict(id=w.id, name=w.name, city=w.city, area=w.area, society=w.society or "", age=dm.age(w.dob), hm_id=dm.hm_id("worker", w.id),
             **s_profile(p), trust=trust(p), queue=q, distance_km=dist, match=score, eta_min=eta, why=why or [])
    if viewer and viewer.role in ("customer", "admin"):
        d["lat"], d["lng"] = round(w.lat, 3), round(w.lng, 3)      # approximate (area level), used for the map
    if offer and dist is not None:
        d["accept_prob"] = models().accept_prob(offer, p.expected_salary, dist, q, p.rating)
    if viewer and viewer.role == "customer":
        d["fav"] = bool(db.session.get(Favorite, (viewer.id, w.id)))
    return d


def s_booking(b, viewer):
    role = "worker" if viewer.id == b.worker_id else "customer" if viewer.id == b.customer_id else "admin"
    pay = db.session.execute(select(Payment).where(Payment.booking_id == b.id)).scalar_one_or_none()
    reviewed = db.session.execute(select(Review.id).where(Review.booking_id == b.id)).first() is not None
    acts = sv.allowed_actions(b, role)
    if reviewed and "review" in acts:
        acts.remove("review")
    other = b.worker if role == "customer" else b.customer
    return dict(id=b.id, status=b.status, status_note=b.status_note, skill=b.skill, shift=b.shift,
                start_date=b.start_date.isoformat(), offered=b.offered_salary, counter=b.counter_salary,
                final=b.final_salary, note=b.note, created_at=b.created_at.isoformat() + "Z",
                hire_type=b.hire_type or "full", hours=b.hours or 0, needs=dm.pick(b.needs, dm.NEEDS),
                other=dict(id=other.id, name=other.name, area=other.area, city=other.city, society=other.society or "",
                           phone=other.phone if b.status in ("active", "completed") else None,
                           hm_id=dm.hm_id(other.role, other.id) if b.status in ("accepted", "active", "completed") else None,
                           id_verified=(other.profile.verified == "verified") if other.profile else None,
                           since=other.created_at.date().isoformat()),
                queue_pos=sv.queue_position(b) if role == "worker" else None,
                actions=acts, reviewed=reviewed,
                payment=dict(amount=pay.amount, fee=pay.fee, status=pay.status, failure=pay.failure or "", period=pay.period or "", provider=pay.provider) if pay else None,
                cust_rating=None)


# ------------------------------------------------------------------ public
@api.get("/meta")
def meta():
    return jsonify(areas={c: list(a) for c, a in AREAS.items()}, skills=SKILLS, shifts=["morning", "evening", "fullday"],
                   demo=False, oauth=[p for p in ("google", "facebook") if os.getenv(p.upper() + "_CLIENT_ID") and os.getenv(p.upper() + "_CLIENT_SECRET")],
                   password_rules=[dict(id=i, label=l) for i, l in passwords.RULES],
                   job_types=dm.JOB_TYPES, hire_types=dm.HIRE_TYPES, hire_hours=dm.HIRE_HOURS, limits=dm.LIMITS, needs=dm.NEEDS,
                   support_email=current_app.config.get("ADMIN_EMAIL", ""), pay_mode=pay_mode(), left_reasons=dm.LEFT_REASONS, doc_kinds=dm.DOC_KINDS, skill_extra=dm.SKILL_EXTRA)


def pay_mode():
    from . import payments
    return payments.mode()


@api.get("/stats")
def stats():
    return jsonify(workers=db.session.scalar(select(func.count()).select_from(WorkerProfile)),
                   verified=db.session.scalar(select(func.count()).select_from(WorkerProfile).where(WorkerProfile.verified == "verified")),
                   bookings=db.session.scalar(select(func.count()).select_from(Booking)),
                   cities=len(AREAS))


def _num(name, default, lo, hi, cast=float):
    try:
        return min(hi, max(lo, cast(request.args.get(name, default))))
    except (TypeError, ValueError):
        raise ValueError(name)


@api.get("/estimate")
def estimate():
    """Fair monthly pay with a typical range. Facts we do not know (jobs done, ID verified...) are filled with typical values."""
    try:
        sk, city = request.args.get("skill", "maid"), request.args.get("city", "Pune")
        exp, rt = _num("experience", 3, 0, 40, int), _num("rating", 4.0, 1.0, 5.0)
    except ValueError as e:
        return jsonify(error=f"Please check '{e}'."), 400
    if sk not in SKILLS or city not in AREAS:
        return jsonify(error="Unknown skill or city."), 400
    area = request.args.get("area")
    e = models().estimate(sk, exp, rt, city, area=area if area in AREAS[city] else None, verified=request.args.get("verified", "1") != "0", explain=False)
    return jsonify(salary=e["salary"], low=e["low"], high=e["high"])


# ------------------------------------------------------------------ auth
@api.post("/auth/register")
def register():
    d = body()
    email, pw, role = (d.get("email") or "").strip().lower(), d.get("password") or "", d.get("role")
    if role not in ("customer", "worker"):
        return jsonify(error="Choose customer or worker."), 400
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) or len((d.get("name") or "").strip()) < 2:
        return jsonify(error="Enter your name and a valid email address."), 400
    bad = passwords.failures(pw, email)
    if bad:
        return jsonify(error=passwords.message(bad), rules=bad), 400
    if db.session.scalar(select(User.id).where(User.email == email)):
        return jsonify(error="This email is already registered. Try logging in."), 409
    if role == "worker" and len(re.sub(r"\D", "", d.get("phone") or "")) < 10:
        return jsonify(error="Workers must enter a 10-digit mobile number."), 400
    city = d.get("city") if d.get("city") in AREAS else "Pune"
    area = d.get("area") if d.get("area") in AREAS[city] else next(iter(AREAS[city]))
    lat, lng = coords(city, area)
    u = User(role=role, name=d["name"].strip()[:80], email=email, phone=re.sub(r"[^\d+]", "", d.get("phone") or "")[:15],
             password_hash=generate_password_hash(pw), city=city, area=area, lat=lat, lng=lng)
    db.session.add(u)
    db.session.flush()
    if role == "worker":
        sk = d.get("skill") if d.get("skill") in SKILLS else "maid"
        exp = max(0, min(int(d.get("experience") or 0), 40))
        sal = int(d.get("expected_salary") or models().fair_salary(sk, exp, 4.0, city))
        if d.get("dob"):
            try:
                u.dob = dm.parse_dob(d["dob"])
            except ValueError as e:
                return jsonify(error=str(e)), 400
        u.society = (d.get("society") or "").strip()[:80]
        u.address = (d.get("address") or "").strip()[:200]
        jt = d.get("job_type") if d.get("job_type") in dm.JOB_TYPES else "full"
        db.session.add(WorkerProfile(user_id=u.id, skill=sk, experience=exp, expected_salary=sal, job_type=jt,
                                     shift=d.get("shift") if d.get("shift") in ("morning", "evening", "fullday") else "fullday",
                                     bio=(d.get("bio") or "")[:300]))
    db.session.commit()
    session["uid"], session["fp"] = u.id, fingerprint(u)
    return jsonify(user=s_user(u))


@api.post("/auth/login")
def login():
    d = body()
    email, key = (d.get("email") or "").strip().lower(), f"{request.remote_addr}|{(d.get('email') or '').lower()}"
    now = time.time()
    _tries[key] = [t for t in _tries[key] if now - t < 300]
    if len(_tries[key]) >= 8:
        return jsonify(error="Too many attempts. Wait a few minutes."), 429
    u = db.session.scalar(select(User).where(User.email == email))
    if not u or not u.active or not check_password_hash(u.password_hash, d.get("password") or ""):
        _tries[key].append(now)
        log_event("auth.login_failed", level="warning", ip=request.remote_addr)
        return jsonify(error="Wrong email or password."), 401
    session.clear()
    session["uid"], session["fp"] = u.id, fingerprint(u)
    session.permanent = True
    log_event("auth.login", uid=u.id, role=u.role)
    return jsonify(user=s_user(u))


@api.post("/auth/token")
def token():
    """API login: email + password (+ optional scopes) -> short-lived bearer token limited to the scopes you ask for."""
    d = body()
    key = f"tok|{request.remote_addr}|{(d.get('email') or '').lower()}"
    now = time.time()
    _tries[key] = [t for t in _tries[key] if now - t < 300]
    u = db.session.scalar(select(User).where(User.email == (d.get("email") or "").strip().lower()))
    if len(_tries[key]) >= 8 or not u or not u.active or not check_password_hash(u.password_hash, d.get("password") or ""):
        _tries[key].append(now)
        log_event("auth.token_denied", level="warning", ip=request.remote_addr)
        return jsonify(error="Wrong email or password."), 401
    tok, scopes = issue_token(u, d.get("scopes") if isinstance(d.get("scopes"), list) else None)
    log_event("auth.token_issued", uid=u.id, scopes=len(scopes))
    return jsonify(access_token=tok, token_type="Bearer", expires_in=ACCESS_TTL, scopes=scopes)


def _throttle(key, limit, window=3600):
    now = time.time()
    _tries[key] = [t for t in _tries[key] if now - t < window]
    if len(_tries[key]) >= limit:
        return True
    _tries[key].append(now)
    return False


@api.post("/auth/forgot")
def forgot():
    """Step 1 of password recovery. The answer is identical whether or not the email has an account."""
    d = body()
    email = (d.get("email") or "").strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        return jsonify(error="Enter a valid email address."), 400
    if _throttle(f"forgot|{request.remote_addr}", 10):
        return jsonify(error="Too many requests from this network. Try again later."), 429
    code, res = otp.issue(email, "reset")
    if not res.ok:
        return jsonify(error=f"Please wait {res.retry_after} seconds before asking for another code.", retry_after=res.retry_after), 429
    u = db.session.scalar(select(User).where(User.email == email))
    if u and u.active:
        channel = "sms" if d.get("channel") == "sms" and u.phone else "email"
        mq.publish_message(delivery.otp_job(channel, u.phone if channel == "sms" else u.email, code, otp.TTL // 60))
    log_event("otp.issued", known=bool(u))
    return jsonify(ok=True, resend_after=otp.COOLDOWN, expires_in=otp.TTL,
                   message="If an account exists for that email, we have sent a 6-digit code to its email or phone.")


@api.post("/auth/verify-otp")
def verify_otp():
    """Step 2: check the code only. On success the code is used up and a short-lived reset ticket is returned."""
    d = body()
    email, code = (d.get("email") or "").strip().lower(), d.get("otp") or ""
    if _throttle(f"reset|{request.remote_addr}", 30):
        return jsonify(error="Too many attempts from this network. Try again later."), 429
    res = otp.verify(email, "reset", code)
    if res == "locked":
        log_event("otp.locked", level="warning")
        return jsonify(error="Too many wrong codes. This code is no longer valid. Please request a new one.", code="locked"), 400
    u = db.session.scalar(select(User).where(User.email == email)) if res == "ok" else None
    if res != "ok" or not u or not u.active:
        log_event("otp.rejected", level="warning")
        return jsonify(error="That code is wrong or has expired.", code="invalid"), 400
    log_event("otp.verified", uid=u.id)
    return jsonify(ok=True, ticket=issue_reset_ticket(u))


@api.post("/auth/reset")
def reset_password():
    """Step 3: the reset ticket (or, for API clients, the code itself) plus a new strong password."""
    d = body()
    email, code, new = (d.get("email") or "").strip().lower(), d.get("otp") or "", d.get("new_password") or ""
    if _throttle(f"reset|{request.remote_addr}", 30):
        return jsonify(error="Too many attempts from this network. Try again later."), 429
    bad = passwords.failures(new, email)
    if bad:                                          # checked first, so a weak password does not burn a code attempt
        return jsonify(error=passwords.message(bad), rules=bad), 400
    if d.get("ticket"):
        u = user_for_reset_ticket(d["ticket"], email)
        if not u:
            return jsonify(error="This reset session has expired. Please request a new code.", code="invalid"), 400
    else:
        res = otp.verify(email, "reset", code)
        if res == "locked":
            log_event("otp.locked", level="warning")
            return jsonify(error="Too many wrong codes. This code is no longer valid. Please request a new one.", code="locked"), 400
        u = db.session.scalar(select(User).where(User.email == email)) if res == "ok" else None
        if res != "ok" or not u or not u.active:
            log_event("otp.rejected", level="warning")
            return jsonify(error="That code is wrong or has expired.", code="invalid"), 400
    u.password_hash = generate_password_hash(new)
    db.session.commit()
    session.clear()
    log_event("auth.password_reset", uid=u.id)
    mq.publish_message(delivery.password_changed_job(u.email))
    return jsonify(ok=True)


@api.post("/auth/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@api.get("/auth/me")
def whoami():
    u = me()
    return jsonify(user=s_user(u) if u else None)


@api.patch("/me")
@need()
def update_me(u):
    d = body()
    if d.get("name"):
        u.name = d["name"].strip()[:80]
    if "phone" in d:
        u.phone = re.sub(r"[^\d+]", "", d["phone"])[:15]
    if "society" in d:
        u.society = (d["society"] or "").strip()[:80]
    if "address" in d:
        u.address = (d["address"] or "").strip()[:200]
    if d.get("dob") and u.role == "worker":
        try:
            u.dob = dm.parse_dob(d["dob"])
        except ValueError as e:
            return jsonify(error=str(e)), 400
    if d.get("city") in AREAS:
        u.city = d["city"]
        u.area = d.get("area") if d.get("area") in AREAS[u.city] else next(iter(AREAS[u.city]))
        u.lat, u.lng = coords(u.city, u.area)
    db.session.commit()
    return jsonify(user=s_user(u))


@api.post("/me/password")
@need()
def change_pw(u):
    d = body()
    if not check_password_hash(u.password_hash, d.get("old") or ""):
        return jsonify(error="Your current password is wrong."), 400
    bad = passwords.failures(d.get("new"), u.email)
    if bad:
        return jsonify(error=passwords.message(bad), rules=bad), 400
    u.password_hash = generate_password_hash(d["new"])
    db.session.commit()
    if not getattr(g, "token_scopes", None):
        session["fp"] = fingerprint(u)    # keep THIS device signed in; every other device and token is signed out
    log_event("auth.password_changed", uid=u.id)
    mq.publish_message(delivery.password_changed_job(u.email))
    return jsonify(ok=True)


# ------------------------------------------------------------------ discovery
@api.get("/workers")
@need("worker:search")
def search_workers(u):
    a = request.args
    skill, shift = a.get("skill") or "maid", a.get("shift") or None
    city = a.get("city") if a.get("city") in AREAS else u.city
    area = a.get("area")
    xy = coords(city, area) if area in AREAS[city] else (u.lat, u.lng) if u.city == city else coords(city, None)
    budget = int(a.get("budget") or 0)
    reason = a.get("reason") if a.get("reason") in REASONS else None
    sort = a.get("sort", "match")
    hire = a.get("hire") if a.get("hire") in dm.HIRE_TYPES else ""
    needs = dm.pick(a.get("needs", ""), dm.NEEDS)
    lo, hi = int(a.get("min_salary") or 0), int(a.get("max_salary") or 0)
    if dispatch.ready():
        ranked, xy = dispatch.rank(u, skill, shift, city, area, budget, reason, verified=a.get("verified") == "1", available=a.get("available", "1") == "1",
                                   min_rating=float(a["min_rating"]) if a.get("min_rating") else None)
        out = [s_worker(r["worker"], u, r["dist"], r["score"], budget or None, r["eta"], r["why"]) for r in ranked]
    else:
        gone = dispatch.laid_off_ids(u.id)
        q = select(User).join(WorkerProfile).where(User.active.is_(True), User.city == city, WorkerProfile.skill == skill)
        if a.get("verified") == "1":
            q = q.where(WorkerProfile.verified == "verified")
        if a.get("available", "1") == "1":
            q = q.where(WorkerProfile.available.is_(True))
        if a.get("min_rating"):
            q = q.where(WorkerProfile.rating >= float(a["min_rating"]))
        rows = [w for w in db.session.scalars(q).all() if w.id not in gone]
        pool = [dict(id=w.id, skill=skill, lat=w.lat, lng=w.lng, expected_salary=w.profile.expected_salary,
                     rating=w.profile.rating or 3.5, experience=w.profile.experience, shift=w.profile.shift, obj=w) for w in rows]
        out = [s_worker(w["obj"], u, dist, score, budget or None) for score, dist, w in knn_rank(pool, skill, xy, budget, shift)]
    hidden = 0
    if needs or lo or hi:
        keep = [w for w in out if not dm.conflicts(w["limits"], needs) and w["expected_salary"] >= lo and (not hi or w["expected_salary"] <= hi)]
        hidden = sum(1 for w in out if dm.conflicts(w["limits"], needs))
        out = keep
    mine = (u.society or "").strip().lower() if u.role == "customer" else ""
    target = area if area in AREAS[city] else (u.area if u.city == city else "")
    for w in out:
        same = bool(mine) and (w["society"] or "").strip().lower() == mine and w["city"] == city
        w["same_society"] = same
        w["willing"] = dm.willing(",".join(w["work_areas"]), target, w["distance_km"], w["max_km"])
        w["hire_fit"] = dm.fits_hire(w["job_type"], hire)
        w["group"] = dm.group_of(same, w["willing"])
        if same:
            w["why"] = ["Already works in your apartment"] + [x for x in w["why"] if x != "Already works in your neighbourhood"]
    if sort == "salary":
        out.sort(key=lambda x: x["expected_salary"])
    elif sort == "rating":
        out.sort(key=lambda x: -x["rating"])
    elif sort == "distance":
        out.sort(key=lambda x: x["distance_km"])
    if sort == "match":                       # same apartment first, then nearby, then far or outside their range
        out.sort(key=lambda x: (x["group"], not x["hire_fit"]))
    return jsonify(workers=out[:60], total=len(out), center=dict(lat=xy[0], lng=xy[1]), hidden_by_limits=hidden,
                   groups={str(k): v for k, v in dm.GROUPS.items()})


@api.get("/workers/<int:wid>")
@need()
def worker_detail(u, wid):
    w = db.session.get(User, wid)
    if not w or w.role != "worker":
        return jsonify(error="Worker not found."), 404
    revs = db.session.scalars(select(Review).where(Review.worker_id == wid).order_by(Review.id.desc()).limit(10)).all()
    dist = round(km((u.lat, u.lng), (w.lat, w.lng)), 1) if u.lat else None
    fair = models().fair_for_profile(w.profile, w)
    br = dict(db.session.execute(select(Review.stars, func.count()).where(Review.worker_id == wid).group_by(Review.stars)).all())
    return jsonify(worker=s_worker(w, u, dist), fair_salary=fair, member_since=w.created_at.date().isoformat(),
                   breakdown={str(i): br.get(i, 0) for i in range(1, 6)}, review_count=sum(br.values()),
                   reviews=[dict(stars=r.stars, text=r.text, by=r.customer.name.split()[0], at=r.created_at.date().isoformat()) for r in revs])


@api.get("/favorites")
@need("favorite:manage")
def favs(u):
    ids = db.session.scalars(select(Favorite.worker_id).where(Favorite.customer_id == u.id)).all()
    ws = [db.session.get(User, i) for i in ids]
    return jsonify(workers=[s_worker(w, u, round(km((u.lat, u.lng), (w.lat, w.lng)), 1)) for w in ws if w])


@api.post("/favorites/<int:wid>")
@need("favorite:manage")
def fav_add(u, wid):
    if not db.session.get(Favorite, (u.id, wid)) and db.session.get(WorkerProfile, wid):
        db.session.add(Favorite(customer_id=u.id, worker_id=wid))
        db.session.commit()
    return jsonify(ok=True)


@api.delete("/favorites/<int:wid>")
@need("favorite:manage")
def fav_del(u, wid):
    f = db.session.get(Favorite, (u.id, wid))
    if f:
        db.session.delete(f)
        db.session.commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ bookings
@api.post("/bookings")
@need("booking:create")
def new_booking(u):
    bid = sv.create_booking(u, body())
    log_event("booking.created", booking=bid, customer=u.id)
    b = db.session.get(Booking, bid)
    return jsonify(booking=s_booking(b, u), your_position=sv.queue_position(b)), 201


@api.get("/bookings")
@need("booking:view")
def my_bookings(u):
    col = Booking.customer_id if u.role == "customer" else Booking.worker_id
    rows = db.session.scalars(select(Booking).where(col == u.id).order_by(Booking.id.desc()).limit(200)).all()
    return jsonify(bookings=[s_booking(b, u) for b in rows])


@api.get("/bookings/<int:bid>")
@need("booking:view")
def one_booking(u, bid):
    b = db.session.get(Booking, bid)
    if not b or u.id not in (b.customer_id, b.worker_id):
        return jsonify(error="Booking not found."), 404
    return jsonify(booking=s_booking(b, u))


@api.post("/bookings/<int:bid>/action")
@need("booking:act")
def booking_action(u, bid):
    d = body()
    sv.act(u, bid, d.get("action", ""), d)
    log_event("booking.action", booking=bid, action=d.get("action"), uid=u.id, role=u.role)
    return jsonify(booking=s_booking(db.session.get(Booking, bid), u))


# ------------------------------------------------------------------ dashboards
@api.get("/customer/dashboard")
@need("customer")
def cust_dash(u):
    bs = db.session.scalars(select(Booking).where(Booking.customer_id == u.id)).all()
    held = db.session.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).join(Booking).where(Booking.customer_id == u.id, Payment.status == "held"))
    todo = [s_booking(b, u) for b in bs if b.status in ("countered", "accepted", "active")][:6]
    return jsonify(active=sum(b.status == "active" for b in bs), pending=sum(b.status in PENDING for b in bs),
                   total=len(bs), held=held, todo=todo,
                   unread=db.session.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == u.id, Notification.read.is_(False))))


@api.get("/worker/dashboard")
@need("worker:manage")
def work_dash(u):
    p = u.profile
    reqs = db.session.scalars(select(Booking).where(Booking.worker_id == u.id, Booking.status.in_(PENDING))
                              .order_by(Booking.created_at, Booking.id)).all()
    cur = db.session.scalars(select(Booking).where(Booking.worker_id == u.id, Booking.status.in_(HOLDING))).all()
    out = []
    for b in reqs:
        d = s_booking(b, u)
        d["accept_note"] = _tie_note(b, u)
        out.append(d)
    checks = [("Phone number", bool(u.phone)), ("Date of birth", bool(u.dob)), ("Address and apartment", bool(u.address and u.society)),
              ("Areas you will work in", bool(p.work_areas)), ("Short bio", len(p.bio or "") > 15), ("Expected salary set", p.expected_salary > 0),
              ("ID verified", p.verified == "verified")]
    return jsonify(profile=s_profile(p, own=u), trust=trust(p), requests=out, current=[s_booking(b, u) for b in cur],
                   checklist=[dict(label=l, done=d) for l, d in checks],
                   fair_salary=models().fair_for_profile(p, u))


def _tie_note(b, w):
    xy = (w.lat, w.lng)
    d = round(km(xy, (b.customer.lat, b.customer.lng)), 1) if b.customer.lat else None
    return f"{d} km away" if d is not None else ""


@api.patch("/worker/profile")
@need("worker:manage")
def upd_profile(u):
    d, p = body(), u.profile
    if d.get("bio") is not None:
        p.bio = d["bio"][:300]
    if d.get("expected_salary"):
        p.expected_salary = max(1000, int(d["expected_salary"]))
    if d.get("shift") in ("morning", "evening", "fullday"):
        p.shift = d["shift"]
    if d.get("languages") is not None:
        p.languages = d["languages"][:80]
    if d.get("experience") is not None:
        p.experience = max(0, min(int(d["experience"]), 40))
    if d.get("phone") is not None:
        u.phone = re.sub(r"[^\d+]", "", d["phone"])[:15]
    err = _worker_details(u, p, d)
    if err:
        db.session.rollback()
        return jsonify(error=err), 400
    db.session.commit()
    return jsonify(user=s_user(u))


def _clamp(v, lo, hi, default):
    try:
        return max(lo, min(int(v), hi))
    except (TypeError, ValueError):
        return default


def _worker_details(u, p, d):
    """The long 'My details' form. Everything is optional; unknown keys and values are ignored."""
    if d.get("job_type") in dm.JOB_TYPES:
        p.job_type = d["job_type"]
    if d.get("skill") in SKILLS:
        p.skill = d["skill"]
    if "current_salary" in d:
        p.current_salary = _clamp(d["current_salary"], 0, 200000, 0)
    if "work_areas" in d:
        p.work_areas = ",".join(x for x in dm.csv(",".join(d["work_areas"]) if isinstance(d["work_areas"], list) else d["work_areas"]) if x in AREAS.get(u.city, {}))[:200]
    if "max_km" in d:
        p.max_km = _clamp(d["max_km"], 1, 50, 10)
    if "prev_same_society" in d:
        p.prev_same_society = bool(d["prev_same_society"])
    if d.get("left_reason") in dm.LEFT_REASONS or d.get("left_reason") == "":
        p.left_reason = d.get("left_reason", p.left_reason)
    if "left_issue" in d:
        p.left_issue = bool(d["left_issue"])
    if "left_note" in d:
        p.left_note = (d["left_note"] or "")[:200]
    if "upi_id" in d:
        v = (d["upi_id"] or "").strip()
        if v and not re.match(r"^[A-Za-z0-9._\-]{2,40}@[A-Za-z]{2,20}$", v):
            return "Enter a valid UPI ID like name@bank."
        p.upi_id = v
    if "limits" in d:
        p.limits = ",".join(dm.pick(d["limits"], dm.LIMITS))
    if "houses_in_society" in d:
        p.houses_in_society = _clamp(d["houses_in_society"], 0, 30, 0)
    if "max_houses_day" in d:
        p.max_houses_day = _clamp(d["max_houses_day"], 1, 30, 5)
    if "open_to_more" in d:
        p.open_to_more = bool(d["open_to_more"])
    if "skills_extra" in d:
        vals = d["skills_extra"] if isinstance(d["skills_extra"], list) else dm.csv(d["skills_extra"])
        p.skills_extra = ",".join(x for x in dict.fromkeys(str(v).strip()[:30] for v in vals) if x)[:200]
    if "docs" in d:
        p.docs = ",".join(dm.pick(d["docs"], dm.DOC_KINDS))
    if "resume_public" in d:
        p.resume_public = bool(d["resume_public"])
    return None


@api.post("/worker/availability")
@need("worker:manage")
def avail(u):
    u.profile.available = bool(body().get("available"))
    db.session.commit()
    return jsonify(available=u.profile.available)


@api.post("/worker/verification")
@need("worker:manage")
def verify_req(u):
    if u.profile.verified in ("none", "rejected"):
        u.profile.verified = "pending"
        db.session.commit()
    return jsonify(verified=u.profile.verified)


@api.get("/worker/earnings")
@need("worker:manage")
def earnings(u):
    rows = db.session.execute(select(Payment, Booking).join(Booking).where(Booking.worker_id == u.id, Payment.status.in_(("held", "released", "refunded", "refund_due"))).order_by(Payment.id.desc())).all()
    rel = sum(p.amount - p.fee for p, _ in rows if p.status == "released")
    held = sum(p.amount - p.fee for p, _ in rows if p.status == "held")
    months = sorted({p.created_at.strftime("%Y-%m") for p, _ in rows} | {date.today().strftime("%Y-%m")}, reverse=True)
    month = request.args.get("month") if request.args.get("month") in months else months[0]
    inm = [(p, b) for p, b in rows if p.created_at.strftime("%Y-%m") == month]
    row = lambda p, b: dict(booking=b.id, customer=b.customer.name, society=b.customer.society or "", amount=p.amount, fee=p.fee,
                            net=p.amount - p.fee, status=p.status, at=p.created_at.date().isoformat())
    return jsonify(wallet=rel, held=held, items=[row(p, b) for p, b in rows],
                   months=months, month=month, month_total=sum(p.amount - p.fee for p, _ in inm if p.status != "refunded"),
                   month_paid=sum(p.amount - p.fee for p, _ in inm if p.status == "released"),
                   month_held=sum(p.amount - p.fee for p, _ in inm if p.status == "held"),
                   month_items=[row(p, b) for p, b in inm])


@api.get("/payments")
@need("payment:view")
def my_payments(u):
    rows = db.session.execute(select(Payment, Booking).join(Booking).where(Booking.customer_id == u.id).order_by(Payment.id.desc())).all()
    return jsonify(items=[dict(booking=b.id, worker=b.worker.name, amount=p.amount, fee=p.fee, status=p.status,
                               at=p.created_at.date().isoformat()) for p, b in rows],
                   held=sum(p.amount for p, _ in rows if p.status == "held"),
                   released=sum(p.amount for p, _ in rows if p.status == "released"))


# ------------------------------------------------------------------ messages / notifications
def _has_link(a, b):
    return db.session.scalar(select(func.count()).select_from(Booking).where(
        or_(and_(Booking.customer_id == a, Booking.worker_id == b), and_(Booking.customer_id == b, Booking.worker_id == a)))) > 0


@api.get("/messages/conversations")
@need("message:use")
def convs(u):
    col, oth = (Booking.customer_id, Booking.worker_id) if u.role == "customer" else (Booking.worker_id, Booking.customer_id)
    ids = db.session.scalars(select(oth).where(col == u.id).distinct()).all()
    out = []
    for i in ids:
        o = db.session.get(User, i)
        last = db.session.scalars(select(Message).where(or_(and_(Message.sender_id == u.id, Message.receiver_id == i),
                                                            and_(Message.sender_id == i, Message.receiver_id == u.id))).order_by(Message.id.desc()).limit(1)).first()
        out.append(dict(id=i, name=o.name, last=last.text if last else "", at=last.created_at.isoformat() + "Z" if last else ""))
    out.sort(key=lambda x: x["at"], reverse=True)
    return jsonify(conversations=out)


@api.get("/messages/with/<int:oid>")
@need("message:use")
def thread(u, oid):
    after = int(request.args.get("after") or 0)
    ms = db.session.scalars(select(Message).where(Message.id > after, or_(and_(Message.sender_id == u.id, Message.receiver_id == oid),
                                                  and_(Message.sender_id == oid, Message.receiver_id == u.id))).order_by(Message.id)).all()
    o = db.session.get(User, oid)
    return jsonify(other=dict(id=oid, name=o.name if o else "?"), messages=[dict(id=m.id, mine=m.sender_id == u.id, text=m.text, at=m.created_at.isoformat() + "Z") for m in ms])


@api.post("/messages/with/<int:oid>")
@need("message:use")
def send(u, oid):
    t = (body().get("text") or "").strip()[:500]
    if not t or not db.session.get(User, oid) or not _has_link(u.id, oid):
        return jsonify(error="You can message someone once you have a booking request with them."), 403
    t = PHONE.sub("[phone hidden until booking is active]", t)
    db.session.add(Message(sender_id=u.id, receiver_id=oid, text=t))
    sv.notify(oid, f"New message from {u.name}", f"#/messages/{u.id}")
    db.session.commit()
    return jsonify(ok=True)


@api.get("/notifications")
@need()
def notes(u):
    rows = db.session.scalars(select(Notification).where(Notification.user_id == u.id).order_by(Notification.id.desc()).limit(30)).all()
    return jsonify(items=[dict(id=n.id, text=n.text, link=n.link, read=n.read, at=n.created_at.isoformat() + "Z") for n in rows],
                   unread=sum(not n.read for n in rows))


@api.post("/notifications/read")
@need()
def notes_read(u):
    db.session.execute(Notification.__table__.update().where(Notification.user_id == u.id).values(read=True))
    db.session.commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ support
@api.get("/tickets")
@need("ticket:create")
def my_tickets(u):
    rows = db.session.scalars(select(Ticket).where(Ticket.user_id == u.id).order_by(Ticket.id.desc())).all()
    return jsonify(items=[s_ticket(t) for t in rows])


def s_ticket(t):
    return dict(id=t.id, kind=t.kind, subject=t.subject, body=t.body, status=t.status, resolution=t.resolution,
                at=t.created_at.isoformat() + "Z", user=t.user.name, booking=t.booking_id)


@api.post("/tickets")
@need("ticket:create")
def new_ticket(u):
    d = body()
    if len((d.get("subject") or "").strip()) < 4:
        return jsonify(error="Write a short subject."), 400
    t = Ticket(user_id=u.id, kind=d.get("kind") if d.get("kind") in ("help", "payment") else "help",
               subject=d["subject"].strip()[:120], body=(d.get("body") or "")[:600])
    db.session.add(t)
    db.session.commit()
    return jsonify(ticket=s_ticket(t)), 201


@api.post("/sos")
@need("sos:create")
def sos(u):
    t = Ticket(user_id=u.id, kind="sos", subject=f"SOS from {u.name}", body=f"{u.area}, {u.city} · phone {u.phone or 'n/a'} · {(body().get('note') or '')[:300]}")
    db.session.add(t)
    db.session.commit()
    return jsonify(ok=True, message="Support is alerted. If you are in danger, call 112 now.")


# ------------------------------------------------------------------ assistant
RULES = [
    (r"salary|pay|rate|kitna|cost|price", "salary"), (r"escrow|safe|refund|money|payment|paisa", "money"),
    (r"queue|same time|first|who gets|tie", "queue"), (r"verify|verified|id\b", "verify"),
]


@api.post("/assistant")
@need()
def assistant(u):
    q = (body().get("message") or "").strip()[:400]
    if not q:
        return jsonify(reply="Ask me anything about salaries, bookings or payments.")
    text = None
    kind = next((k for r, k in RULES if re.search(r, q, re.I)), "help")
    if kind == "salary":
        sk = next((s for s in SKILLS if s in q.lower()), (u.profile.skill if u.profile else "maid"))
        v = models().fair_salary(sk, 4, 4.0, u.city)
        text = f"In {u.city}, a {sk} with ~4 years experience and 4★ rating typically earns about ₹{v:,}/month (model error ±₹{int(models().rmse)}). Use Find → 'Fair salary' to adjust for experience."
    elif kind == "money":
        text = "Your money is held safely (escrow) when you pay. It is released to the worker only after you confirm the work is done. If something goes wrong, report an issue and support refunds or splits it. Platform fee is 2%."
    elif kind == "queue":
        text = f"If many customers request the same worker, they form a first-come queue (earliest request first). The worker picks one; the first accepted request takes the shift and others are auto-closed with a message. The database locks each worker row so two people can never win the same shift."
    elif kind == "verify":
        text = "Workers upload ID in the profile, admin reviews it, and a ✔ Verified badge raises trust score and bookings."
    key = current_app.config["GEMINI_API_KEY"]
    if key:
        try:
            ctx = text or "General platform help."
            payload = {"contents": [{"parts": [{"text": f"You are HomeMatch support for an Indian domestic-worker platform. Answer in short, simple English only. Facts you may use: {ctx}\nUser: {q}"}]}]}
            req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{current_app.config['GEMINI_MODEL']}:generateContent?key={key}",
                                         json.dumps(payload).encode(), {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=8) as r:
                text = json.load(r)["candidates"][0]["content"]["parts"][0]["text"].strip()
        except Exception:
            pass
    return jsonify(reply=text or "I can help with salary estimates, how payments are protected, how requests are queued, and verification. Try: 'What salary should I pay a cook?'")


# ------------------------------------------------------------------ admin
def _recent_activity():
    ev = []
    for x in db.session.scalars(select(User).where(User.role != "admin").order_by(User.id.desc()).limit(4)):
        ev.append(dict(text=f"New {x.role} registered", sub=x.name, at=x.created_at))
    for b in db.session.scalars(select(Booking).order_by(Booking.id.desc()).limit(4)):
        ev.append(dict(text=f"Booking {b.status}", sub=f"{b.customer.name} and {b.worker.name}", at=b.updated_at or b.created_at))
    for t in db.session.scalars(select(Ticket).order_by(Ticket.id.desc()).limit(3)):
        ev.append(dict(text=f"Ticket {t.status}: {t.kind}", sub=t.subject, at=t.created_at))
    for r in db.session.scalars(select(Review).order_by(Review.id.desc()).limit(3)):
        ev.append(dict(text=f"Review submitted ({r.stars} stars)", sub=r.customer.name if r.customer else "", at=r.created_at))
    ev.sort(key=lambda e: e["at"], reverse=True)
    return [dict(text=e["text"], sub=e["sub"], at=e["at"].isoformat() + "Z") for e in ev[:7]]


@api.get("/admin/overview")
@need("admin:manage")
def adm_over(u):
    cnt = lambda m, *w: db.session.scalar(select(func.count()).select_from(m).where(*w))
    ws = db.session.scalars(select(WorkerProfile)).all()
    labels, names = kmeans_segments([(w.expected_salary, w.rating or 3.5, w.experience) for w in ws])
    seg = [dict(name=n, count=labels.count(i), avg=int(sum(w.expected_salary for w, l in zip(ws, labels) if l == i) / max(1, labels.count(i)))) for i, n in enumerate(names)]
    by = dict(db.session.execute(select(Booking.status, func.count()).group_by(Booking.status)).all())
    skills = [dict(skill=s, n=n, avg=int(a)) for s, n, a in db.session.execute(select(WorkerProfile.skill, func.count(), func.avg(WorkerProfile.expected_salary)).group_by(WorkerProfile.skill))]
    return jsonify(users=cnt(User), workers=len(ws), customers=cnt(User, User.role == "customer"),
                   pending_verif=cnt(WorkerProfile, WorkerProfile.verified == "pending"), open_tickets=cnt(Ticket, Ticket.status == "open"),
                   bookings=by, segments=seg, skills=skills,
                   verif=dict(db.session.execute(select(WorkerProfile.verified, func.count()).group_by(WorkerProfile.verified)).all()),
                   recent=_recent_activity(),
                   gmv=db.session.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.status == "released")),
                   fees=db.session.scalar(select(func.coalesce(func.sum(Payment.fee), 0)).where(Payment.status == "released")))


@api.get("/admin/verifications")
@need("admin:manage")
def adm_verif(u):
    rows = db.session.scalars(select(User).join(WorkerProfile).where(WorkerProfile.verified == "pending")).all()
    return jsonify(items=[dict(id=w.id, name=w.name, skill=w.profile.skill, city=w.city, area=w.area, experience=w.profile.experience) for w in rows])


@api.post("/admin/verifications/<int:wid>")
@need("admin:manage")
def adm_verif_do(u, wid):
    p = db.session.get(WorkerProfile, wid)
    if not p:
        return jsonify(error="Not found."), 404
    p.verified = "verified" if body().get("approve") else "rejected"
    sv.notify(wid, "Your ID verification was " + ("approved ✔" if p.verified == "verified" else "rejected. Please re-apply."), "#/profile")
    db.session.commit()
    return jsonify(verified=p.verified)


@api.get("/admin/tickets")
@need("admin:manage")
def adm_tix(u):
    rows = db.session.scalars(select(Ticket).order_by(Ticket.status.desc(), Ticket.id.desc()).limit(100)).all()
    return jsonify(items=[s_ticket(t) for t in rows])


@api.post("/admin/tickets/<int:tid>/resolve")
@need("admin:manage")
def adm_resolve(u, tid):
    d = body()
    t = db.session.get(Ticket, tid)
    if not t or t.status != "open":
        return jsonify(error="Ticket not found or already resolved."), 404
    outcome = d.get("outcome", "none")
    if t.booking_id and outcome in ("refund", "release"):
        def tx():
            wid = sv._peek_worker(t.booking_id)
            sv._lock_worker(wid)
            b = sv._lock_booking(t.booking_id)
            pay = db.session.scalar(select(Payment).where(Payment.booking_id == b.id))
            if b.status == "disputed" and pay and pay.status == "held":
                from . import payments
                if outcome == "refund":
                    payments.refund(pay, "admin", "dispute decision")
                else:
                    payments.release(pay, b, "admin")
                b.status = "cancelled" if outcome == "refund" else "completed"
                sv._set_keys(b)
                sv.notify(b.customer_id, f"Support decision on booking #{b.id}: {outcome}.", f"#/bookings/{b.id}")
                sv.notify(b.worker_id, f"Support decision on booking #{b.id}: {outcome}.", f"#/bookings/{b.id}")
            t.status, t.resolution = "resolved", (d.get("note") or outcome)[:300]
            sv.notify(t.user_id, f"Your ticket '{t.subject}' was resolved.", "#/support")
        sv.run_tx(tx)
    else:
        t.status, t.resolution = "resolved", (d.get("note") or "Resolved")[:300]
        sv.notify(t.user_id, f"Your ticket '{t.subject}' was resolved.", "#/support")
        db.session.commit()
    return jsonify(ok=True)


@api.get("/admin/users")
@need("admin:manage")
def adm_users(u):
    q = (request.args.get("q") or "").lower()
    rows = db.session.scalars(select(User).where(User.role != "admin").order_by(User.id.desc()).limit(300)).all()
    return jsonify(items=[dict(id=x.id, name=x.name, email=x.email, role=x.role, city=x.city, active=x.active) for x in rows
                          if q in x.name.lower() or q in x.email.lower()][:80])


@api.post("/admin/users/<int:uid>/toggle")
@need("admin:manage")
def adm_toggle(u, uid):
    x = db.session.get(User, uid)
    if not x or x.role == "admin":
        return jsonify(error="Not allowed."), 400
    x.active = not x.active
    db.session.commit()
    return jsonify(active=x.active)


# ------------------------------------------------------------------ re-hire, automatic matching, pricing
@api.get("/rehire")
@need("worker:search")
def rehire_context(u):
    """Has this customer hired for this job before? If yes the app asks how it went, so the next suggestions can learn from it."""
    skill = request.args.get("skill") or "maid"
    rows = db.session.scalars(select(Booking).where(Booking.customer_id == u.id, Booking.skill == skill,
                                                    Booking.status.in_(("cancelled", "completed", "disputed")), Booking.ended_from.in_(("accepted", "active")) | (Booking.status != "cancelled"))
                              .order_by(Booking.id.desc()).limit(5)).all()
    prev = [dict(booking_id=b.id, worker=b.worker.name, status=b.status, ended_reason=b.end_reason, laid_off=b.status == "cancelled") for b in rows]
    return jsonify(has_previous=bool(prev), previous=prev, reasons=[dict(code=k, label=v) for k, v in REASONS.items()])


@api.post("/rehire/reason")
@need("worker:search")
def rehire_reason(u):
    """The customer tells us why a worker was let go (also used when they ended it before saying so)."""
    d = body()
    b = db.session.get(Booking, int(d.get("booking_id") or 0))
    code = d.get("reason")
    if not b or b.customer_id != u.id or code not in REASONS:
        return jsonify(error="Please choose a reason."), 400
    if b.status == "cancelled":
        b.end_reason, b.end_note = code, (d.get("note") or "")[:200]
        db.session.commit()
    return jsonify(ok=True)


@api.post("/match/auto")
@need("booking:create")
def match_auto(u):
    d = body()
    skill, shift, city = d.get("skill"), d.get("shift"), d.get("city") if d.get("city") in AREAS else u.city
    if skill not in SKILLS or shift not in ("morning", "evening", "fullday"):
        return jsonify(error="Choose a job and a shift."), 400
    area = d.get("area") if d.get("area") in AREAS.get(city, {}) else (u.area or "")
    mr = MatchRequest(customer_id=u.id, skill=skill, shift=shift, city=city, area=area, budget=max(int(d.get("budget") or 0), 0),
                      reason=d.get("reason") if d.get("reason") in REASONS else None)
    db.session.add(mr)
    db.session.commit()
    dispatch.run_dispatch(city=city, skill=skill)
    db.session.refresh(mr)
    out = dict(status=mr.status, score=mr.score)
    if mr.worker_id:
        w = db.session.get(User, mr.worker_id)
        out.update(booking_id=mr.booking_id, worker=dict(id=w.id, name=w.name, area=w.area, rating=w.profile.rating))
    return jsonify(out), 201


@api.get("/pricing/quote")
@need("worker:search")
def price_quote(u):
    skill, city = request.args.get("skill") or "maid", request.args.get("city") if request.args.get("city") in AREAS else u.city
    area = request.args.get("area") if request.args.get("area") in AREAS.get(city, {}) else None
    return jsonify(pricing.public_quote(skill, city, area))


@api.get("/admin/risk")
@need("admin:manage")
def adm_risk(u):
    rows = db.session.scalars(select(RiskEvent).where(RiskEvent.action != "allow").order_by(RiskEvent.id.desc()).limit(50)).all()
    return jsonify(items=[dict(id=r.id, kind=r.kind, user=db.session.get(User, r.user_id).name, booking_id=r.booking_id, score=round(r.score * 100), action=r.action,
                               signals=r.signals, outcome=r.outcome, at=r.created_at.isoformat() + "Z") for r in rows])


@api.post("/admin/risk/<int:rid>")
@need("admin:manage")
def adm_risk_do(u, rid):
    r = db.session.get(RiskEvent, rid)
    out = body().get("outcome")
    if not r or out not in ("confirmed", "cleared"):
        return jsonify(error="Not found."), 404
    r.outcome = out
    db.session.commit()
    return jsonify(ok=True)


from . import api_domestic, api_pay  # noqa: E402,F401  (registers the extra routes on this blueprint)
