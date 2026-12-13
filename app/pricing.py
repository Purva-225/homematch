"""Dynamic pricing: when requests outrun available workers, the suggested fare rises; when supply is plentiful it stays at the fair price.

The four questions a person would ask are answered first, then the surge model turns the same facts into a multiplier:
  1 Is demand greater than the number of workers available?
  2 Is this a high-demand location?
  3 Is it a peak period?
  4 Are enough workers available?
"""
from datetime import datetime, timedelta
import numpy as np
from sqlalchemy import select, func
from .extensions import db
from .models import User, WorkerProfile, Booking, MatchRequest, Notification, PENDING, HOLDING
from . import mltasks
from .ml import models, AREAS

MAX_MULT = 1.8                    # policy cap: no quote ever goes above 1.8x the fair price
_svc = {}


def _service():
    if "s" not in _svc:
        try:
            _svc["s"] = mltasks.Service("surge")
        except (OSError, KeyError, ValueError):
            _svc["s"] = None
    return _svc["s"]


def peak_hour(hour):
    return bool(mltasks._rush(np.array([float(hour)]))[0] > 0.45)


def market(skill, city, area=None, now=None):
    """Current demand and supply, read from the database."""
    now = now or datetime.utcnow()
    since = now - timedelta(hours=24)
    sup_q = select(func.count()).select_from(User).join(WorkerProfile).where(User.active.is_(True), User.city == city, WorkerProfile.skill == skill, WorkerProfile.available.is_(True))
    supply_city = db.session.scalar(sup_q) or 0
    busy = db.session.scalar(select(func.count(func.distinct(Booking.worker_id))).where(Booking.skill == skill, Booking.status.in_(HOLDING))) or 0
    pend = db.session.scalar(select(func.count()).select_from(Booking).join(User, User.id == Booking.customer_id).where(Booking.skill == skill, User.city == city, Booking.status.in_(PENDING))) or 0
    open_req = db.session.scalar(select(func.count()).select_from(MatchRequest).where(MatchRequest.skill == skill, MatchRequest.city == city, MatchRequest.status == "open")) or 0
    recent = db.session.scalar(select(func.count()).select_from(Booking).join(User, User.id == Booking.customer_id).where(Booking.skill == skill, User.city == city, Booking.created_at >= since)) or 0
    before = db.session.scalar(select(func.count()).select_from(Booking).join(User, User.id == Booking.customer_id).where(Booking.skill == skill, User.city == city, Booking.created_at >= since - timedelta(hours=24), Booking.created_at < since)) or 0
    supply = max(supply_city - busy, 0)
    demand = pend + open_req
    heat = 0.0
    if area:
        a_dem = db.session.scalar(select(func.count()).select_from(Booking).join(User, User.id == Booking.customer_id).where(Booking.skill == skill, User.city == city, User.area == area, Booking.created_at >= since)) or 0
        heat = min(1.0, a_dem / max(recent, 1) * 2.5) if recent else 0.0
    trend = float(np.clip((recent - before) / max(recent + before, 1), -1, 1))
    return dict(demand=demand, supply=supply, heat=heat, trend=trend, total_workers=supply_city)


def decide(m, hour):
    """The four questions, answered."""
    ratio = m["demand"] / max(m["supply"], 1)
    return dict(demand_exceeds_supply=m["demand"] > m["supply"], high_demand_area=m["heat"] >= 0.5, peak=peak_hour(hour), enough_workers=m["supply"] >= max(3, m["demand"] * 0.8), ratio=round(ratio, 2))


def multiplier(m, hour, dow=2, distance_km=3.0):
    svc = _service()
    if svc is None:
        d = decide(m, hour)
        return float(np.clip(1 + 0.4 * max(d["ratio"] - 1, 0) ** 0.7 + 0.1 * d["peak"] + 0.1 * d["high_demand_area"], 1, MAX_MULT))
    row = dict(demand=m["demand"], supply=max(m["supply"], 1), hour=hour, dow=dow, area_heat=m["heat"], trend=m["trend"], distance_km=distance_km,
               scarcity=float(np.clip(1 - m["supply"] / max(m["total_workers"], 1), 0, 1)), festival=0, rain=0)
    return float(np.clip(svc.predict([row])[0], 1.0, MAX_MULT))


def quote(skill, city, area=None, experience=None, now=None):
    """What to suggest for a monthly offer right now. `base` is the fair price, `suggested` includes any rise for demand."""
    now = now or datetime.now()
    m = market(skill, city, area)
    mult = multiplier(m, now.hour, now.weekday())
    base = models().estimate(skill, experience if experience is not None else 3, 4.2, city, area=area if area in AREAS.get(city, {}) else None, explain=False)["salary"]
    base = int(round(base / 50.0) * 50)
    sug = int(round(base * mult / 50.0) * 50)
    d = decide(m, now.hour)
    if mult >= 1.35:
        level, msg = "high", f"Very high demand for {skill}s{' in ' + area if area else ''} right now. Offers are running about {int(round((mult - 1) * 100))}% above usual."
    elif mult >= 1.1:
        level, msg = "busy", f"Demand is above normal{' in ' + area if area else ''}. A slightly higher offer gets answered faster."
    else:
        level, msg = "normal", "Demand is normal. A fair offer works well."
    return dict(base=base, suggested=sug, multiplier=round(mult, 2), level=level, message=msg, _facts=dict(market=m, decision=d))


def public_quote(skill, city, area=None, experience=None):
    q = quote(skill, city, area, experience)
    return {k: v for k, v in q.items() if not k.startswith("_")}


def rebalance(now=None, min_mult=1.35):
    """Where demand is far above supply, nudge idle workers who could help (once a day per worker)."""
    now = now or datetime.utcnow()
    sent = 0
    combos = db.session.execute(select(User.city, WorkerProfile.skill).join(WorkerProfile).where(User.role == "worker", User.active.is_(True)).distinct()).all()
    for city, skill in combos:
        m = market(skill, city)
        if multiplier(m, datetime.now().hour, datetime.now().weekday()) < min_mult:
            continue
        idle = db.session.scalars(select(User).join(WorkerProfile).where(User.city == city, WorkerProfile.skill == skill, WorkerProfile.available.is_(False), User.active.is_(True))).all()
        for w in idle:
            text = f"Requests for {skill}s are very high in {city} right now. Turn on availability to receive them."
            seen = db.session.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == w.id, Notification.text == text, Notification.created_at >= now - timedelta(hours=24)))
            if not seen:
                db.session.add(Notification(user_id=w.id, text=text, link="#/home"))
                sent += 1
    db.session.commit()
    return sent
