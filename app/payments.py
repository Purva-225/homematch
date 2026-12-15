"""Salary payments. One Payment row per booking, always for the agreed monthly salary and always tied to the worker who must receive it.

   created --(checkout paid)--> held --(customer confirms work)--> released --> Payout row (one per payment)
      |                          |
      +--(checkout failed)--> failed (retry makes a new order)     +--(cancel / dispute refund)--> refunded

The status is changed in exactly one place per source: the signed return link, the signed webhook, or an explicit user/admin action.
Each change takes the same locks as bookings (worker, then booking, then payment), so a return link and a webhook that arrive
together cannot both apply.
"""
from datetime import datetime
from flask import current_app
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from .extensions import db
from .models import Booking, Payment, PaymentEvent, Payout, WorkerProfile
from . import razorpay_gw as gw
from .services import Conflict, notify, run_tx, _lock_worker, _lock_booking, _peek_worker
from .observability import log_event

LIVE = ("held", "released", "refund_due")


def mode():
    return "razorpay" if gw.enabled() else "demo"


def month_of(d):
    return d.strftime("%Y-%m")


def log(pay, source, kind, old, new, detail="", event_id=None):
    db.session.add(PaymentEvent(payment_id=pay.id if pay else None, source=source, kind=kind, event_id=event_id, old_status=old, new_status=new, detail=(detail or "")[:300]))


def _set(pay, new, source, kind, detail="", event_id=None):
    old, pay.status = pay.status, new
    log(pay, source, kind, old, new, detail, event_id)


def _seen(event_id):
    return bool(event_id) and db.session.scalar(select(PaymentEvent.id).where(PaymentEvent.event_id == event_id)) is not None


# ------------------------------------------------------------------ the customer starts paying
def start(cust, bid, return_base):
    """Create a Razorpay order for this booking's monthly salary and return the checkout form."""
    if not gw.enabled():
        raise Conflict("Online payment is not switched on for this site.", 400)
    wid = _peek_worker(bid)
    if wid is None:
        raise Conflict("Booking not found.", 404)

    def tx():
        _lock_worker(wid)
        b = _lock_booking(bid)
        if b.customer_id != cust.id:
            raise Conflict("Booking not found.", 404)
        if b.status != "accepted" or not b.final_salary:
            raise Conflict("This booking is not waiting for payment.")
        amount = int(b.final_salary)                          # always the agreed salary; the browser never sends an amount
        pay = db.session.scalar(select(Payment).where(Payment.booking_id == b.id).with_for_update())
        if pay and pay.status in LIVE:
            raise Conflict("This salary is already paid.")
        n = (pay.attempts if pay else 0) + 1
        try:
            order = gw.create_order(amount, f"hm{b.id}n{n}", dict(booking=b.id, worker=b.worker_id, customer=cust.id, period=month_of(b.start_date)))
        except gw.GatewayError as e:
            raise Conflict(str(e), 502)
        fee = round(amount * current_app.config["PLATFORM_FEE"])
        if not pay:
            pay = Payment(booking_id=b.id, amount=amount, fee=fee, status="created")
            db.session.add(pay)
        old = pay.status
        pay.amount, pay.fee, pay.provider, pay.status = amount, fee, "razorpay", "created"
        pay.period, pay.order_id, pay.payee_id, pay.attempts, pay.failure = month_of(b.start_date), order["id"], b.worker_id, n, ""
        db.session.flush()
        log(pay, "start", "order_created", old, "created", f"order {order['id']} attempt {n} amount {amount}")
        return order["id"], b

    order_id, b = run_tx(tx)
    return gw.checkout_form(order_id, cust.name, cust.email, cust.phone, return_base + "/api/payments/razorpay/callback", return_base + f"/api/payments/razorpay/cancelled?b={b.id}")


# ------------------------------------------------------------------ money arrived
def mark_paid(order_id, rzp_payment_id, source, event_id=None, amount_paise=None):
    """Idempotent. Returns the payment's status afterwards."""
    pay0 = db.session.scalar(select(Payment).where(Payment.order_id == order_id))
    if not pay0:
        log_event("payment.unknown_order", level="warning", order=order_id)
        return None
    wid = _peek_worker(pay0.booking_id)

    def tx():
        _lock_worker(wid)
        b = _lock_booking(pay0.booking_id)
        pay = db.session.scalar(select(Payment).where(Payment.id == pay0.id).with_for_update().execution_options(populate_existing=True))
        if _seen(event_id):
            return pay.status
        if amount_paise is not None and int(amount_paise) != pay.amount * 100:
            pay.rzp_payment_id = pay.rzp_payment_id or rzp_payment_id
            _set(pay, "refund_due", source, "amount_mismatch", f"paid {amount_paise} paise, expected {pay.amount * 100}", event_id)
            return pay.status
        if pay.status in ("held", "released", "refunded", "refund_due"):
            if pay.rzp_payment_id and rzp_payment_id and pay.rzp_payment_id != rzp_payment_id:
                log(pay, source, "duplicate_payment", pay.status, pay.status, f"second payment {rzp_payment_id}", event_id)
                _refund_gateway(rzp_payment_id, pay.amount, "duplicate")
            else:
                log(pay, source, "repeat", pay.status, pay.status, "", event_id)
            return pay.status
        pay.rzp_payment_id, pay.paid_at, pay.failure = rzp_payment_id, datetime.utcnow(), ""
        if b.status == "accepted":
            _set(pay, "held", source, "paid", f"payment {rzp_payment_id}", event_id)
            b.status = "active"
            notify(b.worker_id, f"₹{pay.amount} salary for {pay.period} is held safely for you. You can start on {b.start_date:%d %b}.", f"#/bookings/{b.id}")
            notify(b.customer_id, f"Payment of ₹{pay.amount} received. {b.worker.name} is confirmed.", f"#/bookings/{b.id}")
        else:                                                # paid, but the booking was cancelled or declined meanwhile: give it back
            _set(pay, "refund_due", source, "paid_after_close", f"booking is {b.status}", event_id)
            if _refund_gateway(rzp_payment_id, pay.amount, "booking closed"):
                _set(pay, "refunded", "system", "auto_refund", "booking was closed", None)
                pay.settled_at = datetime.utcnow()
        return pay.status

    return run_tx(tx)


def mark_failed(order_id, code, reason, source, event_id=None):
    pay0 = db.session.scalar(select(Payment).where(Payment.order_id == order_id))
    if not pay0:
        return None
    wid = _peek_worker(pay0.booking_id)

    def tx():
        _lock_worker(wid)
        _lock_booking(pay0.booking_id)
        pay = db.session.scalar(select(Payment).where(Payment.id == pay0.id).with_for_update().execution_options(populate_existing=True))
        if _seen(event_id):
            return pay.status
        if pay.status != "created":                           # already paid (or settled): a failed attempt changes nothing
            log(pay, source, "failed_ignored", pay.status, pay.status, reason or code, event_id)
            return pay.status
        pay.failure = (reason or code or "Payment failed")[:200]
        _set(pay, "failed", source, "failed", f"{code}: {reason}", event_id)
        notify(db.session.get(Booking, pay.booking_id).customer_id, "Your payment did not go through. You can try again.", f"#/bookings/{pay.booking_id}")
        return pay.status

    return run_tx(tx)


# ------------------------------------------------------------------ refunds and payout
def _refund_gateway(rzp_payment_id, amount, why):
    """True when Razorpay accepted the refund. Never raises: callers record 'refund_due' so an admin can retry."""
    if not (gw.enabled() and rzp_payment_id):
        return False
    try:
        gw.refund(rzp_payment_id, amount, {"why": why})
        return True
    except gw.GatewayError as e:
        log_event("payment.refund_failed", level="error", payment=rzp_payment_id, error=str(e))
        return False


def refund(pay, source="system", why="refund"):
    """Give the customer their money back. Called while the booking row is locked."""
    if pay.status == "created":
        pay.failure = "Booking closed before payment"
        _set(pay, "failed", source, "closed_unpaid")
        return pay.status
    if pay.status not in ("held", "refund_due"):
        return pay.status
    if pay.provider == "razorpay":
        ok = _refund_gateway(pay.rzp_payment_id, pay.amount, why)
        _set(pay, "refunded" if ok else "refund_due", source, "refund" if ok else "refund_pending", why)
    else:
        _set(pay, "refunded", source, "refund", why)
    pay.settled_at = datetime.utcnow() if pay.status == "refunded" else None
    return pay.status


def release(pay, b, source="system"):
    """Customer confirmed the work: the worker is credited. Only the worker named on the order can be credited, once."""
    if pay.payee_id and pay.payee_id != b.worker_id:
        log_event("payment.wrong_payee", level="error", payment=pay.id, payee=pay.payee_id, worker=b.worker_id)
        raise Conflict("This payment is not for this worker. Support has been alerted.", 409)
    pay.payee_id = pay.payee_id or b.worker_id
    _set(pay, "released", source, "released", f"to worker {b.worker_id}")
    pay.settled_at = datetime.utcnow()
    wp = db.session.get(WorkerProfile, b.worker_id)
    db.session.add(Payout(payment_id=pay.id, worker_id=b.worker_id, booking_id=b.id, period=pay.period or month_of(b.start_date), amount=pay.amount - pay.fee,
                          upi_id=(wp.upi_id or "") if wp else ""))
