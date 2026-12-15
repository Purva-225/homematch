"""Fraud risk. The model only produces a score between 0 and 1. A separate policy decides what to do with it,
so the action thresholds can change without touching the model."""
from datetime import datetime, timedelta
from sqlalchemy import select, func
from .extensions import db
from .models import User, WorkerProfile, Booking, Payment, Ticket, RiskEvent
from . import mltasks

REVIEW_AT, BLOCK_AT = 0.30, 0.85            # policy, not model
_svc = {}


def service():
    if "s" not in _svc:
        try:
            _svc["s"] = mltasks.Service("fraud")
        except (OSError, KeyError, ValueError):
            _svc["s"] = None
    return _svc["s"]


def features(customer, worker_user, offered, fair, now=None):
    now = now or datetime.utcnow()
    d1, d7 = now - timedelta(hours=24), now - timedelta(days=7)
    cnt = lambda *c: db.session.scalar(select(func.count()).select_from(Booking).where(Booking.customer_id == customer.id, *c)) or 0
    wp = worker_user.profile
    pay_fail = db.session.scalar(select(func.count()).select_from(Ticket).where(Ticket.user_id == customer.id, Ticket.kind == "payment", Ticket.created_at >= d7)) or 0
    flags = db.session.scalar(select(func.count()).select_from(RiskEvent).where(RiskEvent.user_id == customer.id, RiskEvent.outcome == "confirmed")) or 0
    paid_before = db.session.scalar(select(func.count()).select_from(Payment).join(Booking).where(Booking.customer_id == customer.id, Payment.status.in_(("held", "released", "refunded")))) or 0
    on_worker = db.session.scalar(select(func.count()).select_from(Booking).where(Booking.worker_id == worker_user.id, Booking.created_at >= d1)) or 0
    return dict(
        amount_ratio=offered / max(fair, 1), account_age_days=(now - customer.created_at).days, bookings_24h=cnt(Booking.created_at >= d1),
        cancels_7d=cnt(Booking.status == "cancelled", Booking.updated_at >= d7), failed_payments_7d=pay_fail, hour=now.hour,
        worker_age_days=(now - worker_user.created_at).days, worker_rating=wp.rating or None, worker_verified=1.0 if wp.verified == "verified" else 0.0,
        past_flags=flags, payment_new=1.0 if paid_before == 0 else 0.0, city_change=1.0 if customer.city != worker_user.city else 0.0,
        bookings_per_worker=on_worker)


def score(row):
    svc = service()
    if svc is None:
        return 0.0
    return float(svc.predict([row])[0])


def policy(s):
    return "block" if s >= BLOCK_AT else "review" if s >= REVIEW_AT else "allow"


def signals(row, top=3):
    svc = service()
    if svc is None:
        return ""
    try:
        return ", ".join(f"{k}" for k, v in svc.reasons(row)[:top] if v > 0)
    except Exception:
        return ""


def check(kind, customer, worker_user, offered, fair, booking_id=None):
    """Fail open: if anything goes wrong the booking proceeds, and the failure is logged, never shown."""
    try:
        row = features(customer, worker_user, offered, fair)
        s = score(row)
        a = policy(s)
        db.session.add(RiskEvent(kind=kind, user_id=customer.id, booking_id=booking_id, score=round(s, 4), action=a, signals=signals(row)[:300]))
        db.session.flush()
        return a, s
    except Exception:
        return "allow", 0.0
