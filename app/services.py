"""Booking engine. ALL state changes go through here so concurrency rules live in one place.

Concurrency design (works on MySQL/InnoDB, MariaDB, and degrades safely on SQLite):
  1. LOCK ORDER  worker_profiles row  ->  bookings row.  Same order everywhere => no lock cycles => no deadlocks
                 between booking operations. (Rare engine deadlocks are still retried by run_tx.)
  2. SERIALISE   per worker, not globally: 1000 customers hitting 1000 different workers never wait on each other;
                 100 customers hitting the SAME worker queue on that one row lock for a few ms each.
  3. GUARD       UNIQUE open_key (one open booking per customer-worker) and UNIQUE slot_key (one accepted/active
                 booking per worker per shift) are the last line of defence even if code had a bug.
  4. TIE-BREAK   same area / distance / salary => the FIFO queue (created_at, id). The worker sees that order and
                 accepts; the first accept wins the slot, overlapping requests are auto-declined with a message.
  5. STATE GUARD every transition re-reads the row FOR UPDATE and checks the status *after* taking the lock.
"""
import random
import time
from datetime import date, datetime
from flask import current_app
from sqlalchemy import select, func, or_
from sqlalchemy.exc import OperationalError, IntegrityError
from .extensions import db
from . import rules
from .ml import models
from .observability import log_event
from .models import (User, WorkerProfile, Booking, Payment, Review, Notification, Ticket, RiskEvent,
                     OPEN, PENDING, HOLDING, REASONS)
from . import fraud


class Conflict(Exception):
    def __init__(self, msg, code=409):
        super().__init__(msg)
        self.msg, self.code = msg, code


def notify(uid, text, link=""):
    """Notifications favour AVAILABILITY: they are queued and delivered after the booking transaction commits.
    If the queue or the notification store is down, the booking itself still succeeds (see mq.py)."""
    db.session.info.setdefault("notes", []).append(dict(user_id=uid, text=text[:200], link=link))


def run_tx(fn, tries=5):
    """Run fn() as one transaction; retry on deadlock / lock-wait timeout (MySQL errors 1213 / 1205)."""
    for n in range(tries):
        try:
            res = fn()
            db.session.commit()
            return res
        except OperationalError as e:
            db.session.rollback()
            code = getattr(getattr(e, "orig", None), "args", [None])[0]
            retriable = code in (1213, 1205) or "locked" in str(e).lower()
            if not retriable or n == tries - 1:
                raise
            time.sleep(random.uniform(0.02, 0.08) * (n + 1))
        except Exception:
            db.session.rollback()
            raise


def _lock_worker(worker_id):
    q = select(WorkerProfile).where(WorkerProfile.user_id == worker_id).with_for_update() \
        .execution_options(populate_existing=True)
    return db.session.execute(q).scalar_one_or_none()


def _lock_booking(bid):
    q = select(Booking).where(Booking.id == bid).with_for_update().execution_options(populate_existing=True)
    return db.session.execute(q).scalar_one_or_none()


def _peek_worker(bid):
    return db.session.execute(select(Booking.worker_id).where(Booking.id == bid)).scalar_one_or_none()


def _overlap(shift_a, shift_b):
    return shift_a == "fullday" or shift_b == "fullday" or shift_a == shift_b


def _set_keys(b):
    b.open_key = f"{b.customer_id}:{b.worker_id}" if b.status in OPEN else None
    b.slot_key = f"{b.worker_id}:{b.shift}" if b.status in HOLDING else None


def _free_slot(worker_id, shift, ignore=None):
    rows = db.session.execute(select(Booking).where(Booking.worker_id == worker_id,
                                                   Booking.status.in_(HOLDING))).scalars()
    return not any(_overlap(shift, r.shift) and r.id != ignore for r in rows)


def queue_position(b):
    if b.status not in PENDING:
        return None
    ahead = db.session.execute(select(func.count()).select_from(Booking).where(
        Booking.worker_id == b.worker_id, Booking.status.in_(PENDING),
        or_(Booking.created_at < b.created_at, (Booking.created_at == b.created_at) & (Booking.id < b.id)))).scalar()
    return ahead + 1


def queue_length(worker_id):
    return db.session.execute(select(func.count()).select_from(Booking).where(
        Booking.worker_id == worker_id, Booking.status.in_(PENDING))).scalar()


# ---------------------------------------------------------------- create
def create_booking(cust, data):
    wid, shift = int(data.get("worker_id", 0)), data.get("shift", "")
    salary = int(data.get("salary", 0))
    if shift not in ("morning", "evening", "fullday") or salary < 1000:
        raise Conflict("Choose a shift and a valid monthly salary.", 400)
    try:
        start = date.fromisoformat(data.get("start_date") or date.today().isoformat())
    except ValueError:
        raise Conflict("Invalid start date.", 400)

    def tx():
        wp = _lock_worker(wid)                       # <- serialises all requests for THIS worker
        ctx = dict(wp=wp, shift=shift, salary=salary, slot_free=True, duplicate=False, queue_len=0, fair=0, recent=0)
        if wp and wp.user.active:
            ctx.update(
                slot_free=_free_slot(wid, shift),
                duplicate=bool(db.session.execute(select(Booking.id).where(
                    Booking.customer_id == cust.id, Booking.worker_id == wid, Booking.status.in_(OPEN))).first()),
                queue_len=queue_length(wid),
                fair=models().fair_for_profile(wp, wp.user, rating=max(wp.rating or 0, 3.8)),
                recent=db.session.scalar(select(func.count()).select_from(Booking).where(
                    Booking.customer_id == cust.id, Booking.created_at >= rules.one_hour_ago())) or 0)
        try:
            rules.evaluate(rules.BOOKING_CREATE, ctx)   # <- business policy lives in rules.py
        except rules.RuleViolation as e:
            log_event("booking.rejected", rule=e.rule, customer=cust.id, worker=wid)
            raise Conflict(e.msg, e.code)
        verdict, _risk = fraud.check("booking", cust, wp.user, salary, ctx["fair"])
        if verdict == "block":
            log_event("booking.blocked", customer=cust.id, worker=wid)
            raise Conflict("We could not complete this request. Please contact support if you think this is a mistake.", 403)
        b = Booking(customer_id=cust.id, worker_id=wid, skill=wp.skill, shift=shift, start_date=start,
                    offered_salary=salary, note=(data.get("note") or "")[:300], status="requested",
                    hire_type=data.get("hire_type") if data.get("hire_type") in ("full", "half", "ondemand") else "full",
                    hours=max(0, min(int(data.get("hours") or 0), 24)),
                    needs=",".join(x for x in (data.get("needs") or []) if x in ("dust", "chemicals", "smoke", "heavy", "standing", "stairs", "pets")))
        _set_keys(b)
        db.session.add(b)
        db.session.flush()
        ev = db.session.scalar(select(RiskEvent).where(RiskEvent.user_id == cust.id, RiskEvent.booking_id.is_(None), RiskEvent.kind == "booking").order_by(RiskEvent.id.desc()))
        if ev:
            ev.booking_id = b.id
        notify(wid, f"New request from {cust.name} · ₹{salary}/month", f"#/bookings/{b.id}")
        return b.id

    try:
        return run_tx(tx)
    except IntegrityError:
        raise Conflict("You already have an open booking with this worker.")


# ---------------------------------------------------------------- transitions
def allowed_actions(b, role):
    s = b.status
    if role == "worker":
        return {"requested": ["accept", "counter", "decline"], "countered": ["decline"],
                "accepted": ["decline"], "active": []}.get(s, [])
    if role == "customer":
        return {"requested": ["cancel"], "countered": ["accept_counter", "cancel"], "accepted": ["pay", "cancel"],
                "active": ["confirm_complete", "report_issue", "cancel"], "completed": ["review"]}.get(s, [])
    return []


def act(user, bid, action, data):
    wid = _peek_worker(bid)
    if wid is None:
        raise Conflict("Booking not found.", 404)

    def tx():
        _lock_worker(wid)                            # lock order: worker first ...
        b = _lock_booking(bid)                       # ... then the booking row
        if b.customer_id != user.id and b.worker_id != user.id:
            raise Conflict("Not your booking.", 403)
        role = "worker" if b.worker_id == user.id else "customer"
        if action not in allowed_actions(b, role):
            raise Conflict(f"That is not possible now (booking is {b.status}).")
        fn = globals()["_do_" + action]
        fn(b, user, data)
        _set_keys(b)
        b.updated_at = datetime.utcnow()
        return b.id

    try:
        return run_tx(tx)
    except IntegrityError:
        raise Conflict("Someone else just took that slot.")


def _confirm_slot(b):
    if not _free_slot(b.worker_id, b.shift, ignore=b.id):
        raise Conflict("That shift was just taken by another employer.")
    b.status = "accepted"
    b.final_salary = b.counter_salary or b.offered_salary
    _set_keys(b)
    db.session.flush()
    # auto-decline overlapping rivals, so nobody waits on a worker who is gone
    rivals = db.session.execute(select(Booking).where(Booking.worker_id == b.worker_id, Booking.id != b.id,
                                                      Booking.status.in_(PENDING)).with_for_update()).scalars().all()
    for r in rivals:
        if _overlap(r.shift, b.shift):
            r.status, r.status_note = "declined", "Worker accepted another employer first."
            _set_keys(r)
            notify(r.customer_id, f"{b.worker.name} accepted another request. Your request was closed.", f"#/bookings/{r.id}")


def _do_accept(b, user, d):
    _confirm_slot(b)
    notify(b.customer_id, f"{b.worker.name} accepted! Pay to secure the booking.", f"#/bookings/{b.id}")


def _do_counter(b, user, d):
    amt = int(d.get("amount", 0))
    if amt < 1000:
        raise Conflict("Enter a valid counter amount.", 400)
    b.counter_salary, b.status = amt, "countered"
    notify(b.customer_id, f"{b.worker.name} countered with ₹{amt}/month.", f"#/bookings/{b.id}")


def _do_decline(b, user, d):
    was_hold = b.status in HOLDING
    b.status, b.status_note = "declined", (d.get("reason") or "")[:200]
    if was_hold:
        pay = db.session.execute(select(Payment).where(Payment.booking_id == b.id)).scalar_one_or_none()
        if pay and pay.status in ("held", "created"):
            from . import payments
            payments.refund(pay, "system", "worker declined")
    notify(b.customer_id, f"{b.worker.name} declined your request.", f"#/bookings/{b.id}")


def _do_accept_counter(b, user, d):
    _confirm_slot(b)
    notify(b.worker_id, f"{b.customer.name} accepted your counter offer.", f"#/bookings/{b.id}")


def _do_cancel(b, user, d):
    pay = db.session.execute(select(Payment).where(Payment.booking_id == b.id)).scalar_one_or_none()
    if pay and pay.status in ("held", "created"):
        from . import payments
        payments.refund(pay, "system", "customer cancelled")
    code = d.get("reason_code") if d.get("reason_code") in REASONS else ("other" if d.get("reason") else None)
    b.ended_from, b.ended_at = b.status, datetime.utcnow()
    b.end_reason, b.end_note = code, (d.get("reason") or "")[:200]
    b.status, b.status_note = "cancelled", (d.get("reason") or (REASONS.get(code) if code else "") or "Cancelled by customer")[:200]
    notify(b.worker_id, f"{b.customer.name} cancelled the booking.", f"#/bookings/{b.id}")


def _do_pay(b, user, d):
    from . import payments
    if payments.mode() == "razorpay":
        raise Conflict("Please pay from the secure payment page.", 400)
    amt = b.final_salary
    fee = round(amt * current_app.config["PLATFORM_FEE"])
    db.session.add(Payment(booking_id=b.id, amount=amt, fee=fee, status="held", provider="demo", period=b.start_date.strftime("%Y-%m"), payee_id=b.worker_id, paid_at=datetime.utcnow()))
    b.status = "active"
    notify(b.worker_id, f"₹{amt} is held safely for you. You can start on {b.start_date:%d %b}.", f"#/bookings/{b.id}")


def _do_confirm_complete(b, user, d):
    pay = db.session.execute(select(Payment).where(Payment.booking_id == b.id)).scalar_one()
    if pay.status != "held":
        raise Conflict("The payment for this booking is not held.", 409)
    from . import payments
    payments.release(pay, b, "system")
    b.status = "completed"
    wp = _lock_worker(b.worker_id)
    wp.jobs_done += 1
    notify(b.worker_id, f"₹{pay.amount - pay.fee} released to your wallet. Great work!", f"#/bookings/{b.id}")


def _do_report_issue(b, user, d):
    b.status = "disputed"
    db.session.add(Ticket(user_id=user.id, booking_id=b.id, kind="dispute",
                          subject=f"Issue with booking #{b.id}", body=(d.get("reason") or "")[:600]))
    notify(b.worker_id, "The customer reported an issue. Support will review it.", f"#/bookings/{b.id}")


def _do_review(b, user, d):
    stars = int(d.get("stars", 0))
    if not 1 <= stars <= 5:
        raise Conflict("Pick 1 to 5 stars.", 400)
    if db.session.execute(select(Review.id).where(Review.booking_id == b.id)).first():
        raise Conflict("Already reviewed.")
    asp = {k: (int(d[k]) if str(d.get(k, "")).isdigit() and 1 <= int(d[k]) <= 5 else None) for k in ("punctuality", "quality", "behaviour")}
    db.session.add(Review(booking_id=b.id, worker_id=b.worker_id, customer_id=user.id, stars=stars, text=(d.get("text") or "")[:300], **asp))
    db.session.flush()
    avg = db.session.execute(select(func.avg(Review.stars)).where(Review.worker_id == b.worker_id)).scalar()
    _lock_worker(b.worker_id).rating = round(float(avg), 2)
    notify(b.worker_id, f"{b.customer.name} left you {stars}★.", "#/home")
