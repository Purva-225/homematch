"""Razorpay routes: start checkout, the return link, the signed webhook, and a status check for the result page."""
import json
from flask import jsonify, request, redirect, current_app
from sqlalchemy import select
from .api import api, need
from .extensions import db
from .models import Booking, Payment, PaymentEvent
from . import payments, razorpay_gw as gw
from .observability import log_event


def _base():
    return (current_app.config.get("PUBLIC_URL") or request.url_root).rstrip("/")


def _back(bid):
    return redirect(f"{_base()}/#/payments/result/{int(bid)}", 303)


@api.post("/bookings/<int:bid>/pay/start")
@need("booking:act")
def pay_start(u, bid):
    return jsonify(payments.start(u, bid, _base()))


@api.route("/payments/razorpay/callback", methods=["POST"])
def pay_return():
    """Razorpay sends the customer back here (success or failure). We trust the signature, not the browser."""
    f = request.form
    meta = {}
    try:
        meta = json.loads(f.get("error[metadata]") or "{}")
    except ValueError:
        pass
    order_id = f.get("razorpay_order_id") or meta.get("order_id") or ""
    pid = f.get("razorpay_payment_id") or meta.get("payment_id") or ""
    pay = db.session.scalar(select(Payment).where(Payment.order_id == order_id)) if order_id else None
    if not pay:
        log_event("payment.return_unknown", level="warning", order=order_id)
        return redirect(f"{_base()}/#/payments", 303)
    if f.get("razorpay_signature"):
        if gw.verify_payment(order_id, pid, f["razorpay_signature"]):
            payments.mark_paid(order_id, pid, "return")
        else:
            log_event("payment.bad_signature", level="warning", order=order_id)
            payments.log(pay, "return", "bad_signature", pay.status, pay.status, "signature did not match")
            db.session.commit()
    elif f.get("error[code]") or f.get("error[description]"):
        payments.mark_failed(order_id, f.get("error[code]", ""), f.get("error[description]", ""), "return")
    return _back(pay.booking_id)


@api.route("/payments/razorpay/cancelled", methods=["GET", "POST"])
def pay_cancelled():
    """The customer closed the Razorpay page without paying. Nothing is charged; the booking stays waiting for payment."""
    try:
        bid = int(request.args.get("b", "0"))
    except ValueError:
        bid = 0
    return _back(bid) if bid else redirect(f"{_base()}/#/payments", 303)


@api.post("/payments/razorpay/webhook")
def pay_webhook():
    raw = request.get_data()
    if not gw.verify_webhook(raw, request.headers.get("X-Razorpay-Signature", "")):
        log_event("payment.webhook_rejected", level="warning")
        return jsonify(error="Bad signature."), 400
    try:
        ev = json.loads(raw)
    except ValueError:
        return jsonify(error="Bad body."), 400
    eid, kind = request.headers.get("X-Razorpay-Event-Id") or "", ev.get("event", "")
    ent = ((ev.get("payload") or {}).get("payment") or {}).get("entity") or {}
    refund = ((ev.get("payload") or {}).get("refund") or {}).get("entity") or {}
    if kind in ("payment.captured", "order.paid"):
        payments.mark_paid(ent.get("order_id", ""), ent.get("id", ""), "webhook", eid or None, ent.get("amount"))
    elif kind == "payment.failed":
        payments.mark_failed(ent.get("order_id", ""), ent.get("error_code", ""), ent.get("error_description", ""), "webhook", eid or None)
    elif kind == "refund.processed":
        pay = db.session.scalar(select(Payment).where(Payment.rzp_payment_id == refund.get("payment_id", "")))
        if pay and pay.status == "refund_due" and not payments._seen(eid or None):
            payments._set(pay, "refunded", "webhook", "refund_processed", "", eid or None)
            db.session.commit()
    return jsonify(ok=True)


@api.get("/payments/status/<int:bid>")
@need()
def pay_status(u, bid):
    b = db.session.get(Booking, bid)
    if not b or u.id not in (b.customer_id, b.worker_id):
        return jsonify(error="Not found."), 404
    pay = db.session.scalar(select(Payment).where(Payment.booking_id == bid))
    return jsonify(booking=bid, booking_status=b.status, status=pay.status if pay else "none", amount=pay.amount if pay else b.final_salary or 0,
                   period=pay.period if pay else "", failure=pay.failure if pay else "", worker=b.worker.name)
