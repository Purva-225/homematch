"""Routes for the worker's calendar, apartment openings, resume, and a family's posted requirements."""
from datetime import date, datetime, timedelta
from flask import jsonify, request
from sqlalchemy import select, func
from .api import api, need, body
from .services import notify
from .extensions import db
from .models import User, WorkerProfile, Booking, Requirement, WorkDay, Review, HOLDING, OPEN
from .ml import AREAS, SKILLS
from . import domestic as dm


# ------------------------------------------------------------------ worker calendar
@api.get("/worker/calendar")
@need("worker:manage")
def calendar_get(u):
    ym = request.args.get("month") or date.today().strftime("%Y-%m")
    try:
        a, b = dm.month_bounds(ym)
    except ValueError:
        return jsonify(error="Choose a valid month."), 400
    rows = {r.day: r for r in db.session.scalars(select(WorkDay).where(WorkDay.worker_id == u.id, WorkDay.day >= a, WorkDay.day <= b))}
    jobs = db.session.scalars(select(Booking).where(Booking.worker_id == u.id, Booking.status.in_(HOLDING))).all()
    homes = sorted({(j.customer.society or j.customer.area) for j in jobs if (j.customer.society or j.customer.area)})
    days = []
    for d in dm.daterange(a, b):
        r = rows.get(d)
        off = bool(r and r.status == "off")
        days.append(dict(date=d.isoformat(), dow=d.weekday(), status="off" if off else "work", society=(r.society if r else "") or "",
                         homes=[] if off else homes))
    return jsonify(month=ym, days=days, working=sum(1 for x in days if x["status"] == "work"), off=sum(1 for x in days if x["status"] == "off"),
                   homes=homes, society=u.society or "")


@api.post("/worker/calendar")
@need("worker:manage")
def calendar_set(u):
    d = body()
    status = d.get("status")
    if status not in ("work", "off"):
        return jsonify(error="Choose working or off."), 400
    try:
        days = [date.fromisoformat(x) for x in (d.get("dates") or [])][:62]
    except (TypeError, ValueError):
        return jsonify(error="Invalid date."), 400
    if not days:
        return jsonify(error="Pick at least one day."), 400
    lo, hi = date.today() - timedelta(days=62), date.today() + timedelta(days=400)
    if any(x < lo or x > hi for x in days):
        return jsonify(error="That date is too far from today."), 400
    soc = (d.get("society") or "").strip()[:80]
    for x in days:
        r = db.session.get(WorkDay, (u.id, x))
        if status == "work" and not soc:
            if r:
                db.session.delete(r)                       # back to the default: a normal working day
            continue
        if not r:
            r = WorkDay(worker_id=u.id, day=x)
            db.session.add(r)
        r.status, r.society = status, soc if status == "work" else ""
    db.session.commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ apartment openings (worker)
def _open_reqs(city, skill, society=None, area=None):
    busy = select(Booking.customer_id).where(Booking.skill == skill, Booking.status.in_(HOLDING))
    q = select(Requirement).where(Requirement.status == "open", Requirement.city == city, Requirement.skill == skill, Requirement.customer_id.not_in(busy))
    if society is not None:
        q = q.where(func.lower(Requirement.society) == society.lower())
    if area:
        q = q.where(Requirement.area == area)
    return db.session.scalars(q).all()


@api.get("/worker/openings")
@need("worker:manage")
def openings(u):
    p = u.profile
    soc = (u.society or "").strip()
    here = _open_reqs(u.city, p.skill, soc) if soc else []
    capacity = max(0, (p.max_houses_day or 5) - (p.houses_in_society or 0)) if p.open_to_more else 0
    near = {}
    for r in _open_reqs(u.city, p.skill, area=u.area):
        if r.society and r.society.lower() != soc.lower():
            near[r.society] = near.get(r.society, 0) + 1
    return jsonify(society=soc, houses=p.houses_in_society or 0, max_houses=p.max_houses_day or 5, capacity=capacity,
                   here=len(here), message=dm.pitch(p, soc, len(here), capacity),
                   nearby=[dict(society=k, families=v) for k, v in sorted(near.items(), key=lambda kv: -kv[1])[:4]])


# ------------------------------------------------------------------ a family posts what it needs
def _s_req(r):
    return dict(id=r.id, skill=r.skill, hire_type=r.hire_type, hours=r.hours, shift=r.shift, needs=dm.pick(r.needs, dm.NEEDS),
                budget_min=r.budget_min, budget_max=r.budget_max, society=r.society, area=r.area, city=r.city,
                at=r.created_at.date().isoformat())


@api.get("/requirements")
@need("booking:create")
def req_list(u):
    rows = db.session.scalars(select(Requirement).where(Requirement.customer_id == u.id, Requirement.status == "open").order_by(Requirement.id.desc())).all()
    return jsonify(items=[_s_req(r) for r in rows])


@api.post("/requirements")
@need("booking:create")
def req_new(u):
    d = body()
    skill = d.get("skill")
    if skill not in SKILLS:
        return jsonify(error="Choose the kind of help you need."), 400
    if not (u.society or "").strip():
        return jsonify(error="Add your apartment name first so workers in your building can see this."), 400
    for old in db.session.scalars(select(Requirement).where(Requirement.customer_id == u.id, Requirement.skill == skill, Requirement.status == "open")):
        old.status = "closed"                                # one live requirement per kind of help
    r = Requirement(customer_id=u.id, skill=skill, hire_type=d.get("hire_type") if d.get("hire_type") in dm.HIRE_TYPES else "full",
                    hours=max(0, min(int(d.get("hours") or 0), 24)), shift=d.get("shift") if d.get("shift") in ("morning", "evening", "fullday") else "",
                    needs=",".join(dm.pick(d.get("needs") or [], dm.NEEDS)), budget_min=max(0, int(d.get("budget_min") or 0)),
                    budget_max=max(0, int(d.get("budget_max") or 0)), city=u.city, area=u.area, society=u.society.strip())
    db.session.add(r)
    db.session.flush()
    for w in db.session.scalars(select(User).join(WorkerProfile).where(User.active.is_(True), User.city == u.city, WorkerProfile.skill == skill,
                                                                      func.lower(User.society) == u.society.strip().lower(), WorkerProfile.open_to_more.is_(True))):
        notify(w.id, f"A family in {u.society} needs a {skill}. You already work there.", "#/home")
    db.session.commit()
    return jsonify(requirement=_s_req(r)), 201


@api.delete("/requirements/<int:rid>")
@need("booking:create")
def req_close(u, rid):
    r = db.session.get(Requirement, rid)
    if not r or r.customer_id != u.id:
        return jsonify(error="Not found."), 404
    r.status = "closed"
    db.session.commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ resume (optional for the worker)
def _may_see_resume(viewer, w):
    if viewer.id == w.id or viewer.role == "admin" or w.profile.resume_public:
        return True
    return viewer.role == "customer" and db.session.execute(select(Booking.id).where(
        Booking.customer_id == viewer.id, Booking.worker_id == w.id, Booking.status.in_(OPEN + ("completed",)))).first() is not None


@api.get("/workers/<int:wid>/resume")
@need()
def resume(u, wid):
    w = db.session.get(User, wid)
    if not w or w.role != "worker":
        return jsonify(error="Worker not found."), 404
    if not _may_see_resume(u, w):
        return jsonify(error="This worker has not shared a resume. Ask them after you hire."), 403
    p = w.profile
    n = db.session.scalar(select(func.count()).select_from(Review).where(Review.worker_id == wid)) or 0
    return jsonify(resume=dict(
        name=w.name, hm_id=dm.hm_id("worker", w.id), age=dm.age(w.dob), skill=p.skill, job_type=dm.JOB_TYPES.get(p.job_type, "Full-time"),
        experience=p.experience, languages=p.languages, bio=p.bio, shift=p.shift, city=w.city, area=w.area, society=w.society or "",
        work_areas=dm.csv(p.work_areas), skills=dm.csv(p.skills_extra), docs=[dm.DOC_KINDS[x] for x in dm.pick(p.docs, dm.DOC_KINDS)],
        verified=p.verified == "verified", rating=p.rating, jobs_done=p.jobs_done, reviews=n, expected_salary=p.expected_salary,
        member_since=w.created_at.date().isoformat(), shared=bool(p.resume_public)))


# ------------------------------------------------------------------ apartment names already used in an area
@api.get("/societies")
@need()
def societies(u):
    city = request.args.get("city") if request.args.get("city") in AREAS else u.city
    area = request.args.get("area")
    q = select(User.society).where(User.city == city, User.society != "", User.active.is_(True))
    if area in AREAS.get(city, {}):
        q = q.where(User.area == area)
    return jsonify(items=sorted({s for s in db.session.scalars(q) if s})[:40])
