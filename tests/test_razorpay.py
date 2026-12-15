"""Razorpay flow with the network call faked: order, return link, failure and retry, webhooks, refunds, and who gets paid."""
import hmac, hashlib, json
import pytest
from conftest import signup, H
from app.extensions import db
from app.models import Payment, PaymentEvent, Payout, Booking
from app import razorpay_gw as gw

KEY, SECRET, WH = "rzp_test_abc", "sekret", "whsec"


@pytest.fixture()
def rz(app, monkeypatch):
    app.config.update(RAZORPAY_KEY_ID=KEY, RAZORPAY_KEY_SECRET=SECRET, RAZORPAY_WEBHOOK_SECRET=WH, PUBLIC_URL="http://hm.test")
    calls = []
    n = {"i": 0}

    def fake(method, path, payload=None):
        calls.append((method, path, payload))
        if path == "/orders":
            n["i"] += 1
            return {"id": f"order_{n['i']}", "amount": payload["amount"]}
        return {"id": "rfnd_1"}
    monkeypatch.setattr(gw, "_call", fake)
    return calls


def sig(order, pid, secret=SECRET):
    return hmac.new(secret.encode(), f"{order}|{pid}".encode(), hashlib.sha256).hexdigest()


def hook(c, kind, order, pid, amount, eid, secret=WH, **extra):
    body = json.dumps({"event": kind, "payload": {"payment": {"entity": dict(id=pid, order_id=order, amount=amount, **extra)}}}).encode()
    s = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return c.post("/api/payments/razorpay/webhook", data=body, headers={"X-Razorpay-Signature": s, "X-Razorpay-Event-Id": eid, "Content-Type": "application/json"})


def accepted(app, i=1, salary=9000):
    wc, wid = signup(app, "worker", i, skill="maid", dob="1990-05-21")
    cc, cid = signup(app, "customer", i)
    b = cc.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=salary), headers=H).json["booking"]
    assert wc.post(f"/api/bookings/{b['id']}/action", json=dict(action="accept"), headers=H).status_code == 200
    return wc, wid, cc, cid, b["id"]


def pay(app, bid):
    return db.session.scalar(db.select(Payment).where(Payment.booking_id == bid))


def test_demo_mode_without_keys(app):
    wc, wid, cc, cid, bid = accepted(app)
    assert cc.get("/api/meta").json["pay_mode"] == "demo"
    assert cc.post(f"/api/bookings/{bid}/pay/start", headers=H).status_code == 400
    assert cc.post(f"/api/bookings/{bid}/action", json=dict(action="pay"), headers=H).status_code == 200


def test_order_uses_agreed_salary_and_names_the_worker(app, rz):
    wc, wid, cc, cid, bid = accepted(app, salary=9000)
    assert cc.get("/api/meta").json["pay_mode"] == "razorpay"
    r = cc.post(f"/api/bookings/{bid}/pay/start", json=dict(amount=1), headers=H).json          # an amount from the browser is ignored
    assert r["action"] == gw.CHECKOUT and r["fields"]["order_id"] == "order_1" and r["fields"]["callback_url"] == "http://hm.test/api/payments/razorpay/callback"
    assert rz[0][2]["amount"] == 900000 and rz[0][2]["notes"]["worker"] == wid
    with app.app_context():
        p = pay(app, bid)
        assert (p.status, p.amount, p.payee_id, p.provider) == ("created", 9000, wid, "razorpay") and len(p.period) == 7
    assert cc.post(f"/api/bookings/{bid}/action", json=dict(action="pay"), headers=H).status_code == 400   # no shortcut around Razorpay


def test_only_the_customer_can_start_payment(app, rz):
    wc, wid, cc, cid, bid = accepted(app)
    other, _ = signup(app, "customer", 5)
    assert other.post(f"/api/bookings/{bid}/pay/start", headers=H).status_code == 404
    assert wc.post(f"/api/bookings/{bid}/pay/start", headers=H).status_code == 404            # the worker cannot pay for the booking


def test_signed_return_marks_paid_and_activates(app, rz):
    wc, wid, cc, cid, bid = accepted(app)
    cc.post(f"/api/bookings/{bid}/pay/start", headers=H)
    c = app.test_client()                                                                         # Razorpay's POST carries no cookie and no X-HM header
    r = c.post("/api/payments/razorpay/callback", data=dict(razorpay_order_id="order_1", razorpay_payment_id="pay_1", razorpay_signature=sig("order_1", "pay_1")))
    assert r.status_code == 303 and r.headers["Location"] == f"http://hm.test/#/payments/result/{bid}"
    with app.app_context():
        assert pay(app, bid).status == "held" and pay(app, bid).rzp_payment_id == "pay_1"
        assert db.session.get(Booking, bid).status == "active"
    s = cc.get(f"/api/payments/status/{bid}").json
    assert s["status"] == "held" and s["booking_status"] == "active"


def test_forged_signature_does_not_pay(app, rz):
    wc, wid, cc, cid, bid = accepted(app)
    cc.post(f"/api/bookings/{bid}/pay/start", headers=H)
    c = app.test_client()
    c.post("/api/payments/razorpay/callback", data=dict(razorpay_order_id="order_1", razorpay_payment_id="pay_1", razorpay_signature=sig("order_1", "pay_1", "wrong")))
    with app.app_context():
        assert pay(app, bid).status == "created" and db.session.get(Booking, bid).status == "accepted"
        assert db.session.scalar(db.select(PaymentEvent).where(PaymentEvent.kind == "bad_signature"))


def test_failure_then_retry_then_success(app, rz):
    wc, wid, cc, cid, bid = accepted(app)
    cc.post(f"/api/bookings/{bid}/pay/start", headers=H)
    c = app.test_client()
    meta = json.dumps({"order_id": "order_1", "payment_id": "pay_x"})
    c.post("/api/payments/razorpay/callback", data={"error[code]": "BAD_REQUEST_ERROR", "error[description]": "Payment failed at the bank", "error[metadata]": meta})
    s = cc.get(f"/api/payments/status/{bid}").json
    assert s["status"] == "failed" and "bank" in s["failure"] and s["booking_status"] == "accepted"
    assert cc.post(f"/api/bookings/{bid}/pay/start", headers=H).json["fields"]["order_id"] == "order_2"           # retry makes a fresh order
    with app.app_context():
        assert pay(app, bid).status == "created" and pay(app, bid).attempts == 2
    c.post("/api/payments/razorpay/callback", data=dict(razorpay_order_id="order_2", razorpay_payment_id="pay_2", razorpay_signature=sig("order_2", "pay_2")))
    assert cc.get(f"/api/payments/status/{bid}").json["status"] == "held"


def test_late_failure_of_an_old_order_cannot_undo_a_paid_one(app, rz):
    wc, wid, cc, cid, bid = accepted(app)
    cc.post(f"/api/bookings/{bid}/pay/start", headers=H)
    c = app.test_client()
    c.post("/api/payments/razorpay/callback", data=dict(razorpay_order_id="order_1", razorpay_payment_id="pay_1", razorpay_signature=sig("order_1", "pay_1")))
    assert hook(c, "payment.failed", "order_1", "pay_9", 900000, "ev_f", error_code="X", error_description="late").status_code == 200
    assert cc.get(f"/api/payments/status/{bid}").json["status"] == "held"


def test_webhook_pays_even_if_the_customer_never_returns(app, rz):
    wc, wid, cc, cid, bid = accepted(app)
    cc.post(f"/api/bookings/{bid}/pay/start", headers=H)
    c = app.test_client()
    assert hook(c, "payment.captured", "order_1", "pay_1", 900000, "ev_1").status_code == 200
    assert cc.get(f"/api/payments/status/{bid}").json["status"] == "held"
    assert hook(c, "payment.captured", "order_1", "pay_1", 900000, "ev_1").status_code == 200             # the same event twice
    assert hook(c, "order.paid", "order_1", "pay_1", 900000, "ev_2").status_code == 200                      # a different event for the same payment
    with app.app_context():
        assert pay(app, bid).status == "held" and db.session.scalar(db.select(db.func.count()).select_from(PaymentEvent).where(PaymentEvent.kind == "paid")) == 1


def test_webhook_rejects_bad_signature_and_wrong_amount(app, rz):
    wc, wid, cc, cid, bid = accepted(app)
    cc.post(f"/api/bookings/{bid}/pay/start", headers=H)
    c = app.test_client()
    assert hook(c, "payment.captured", "order_1", "pay_1", 900000, "e", secret="nope").status_code == 400
    assert cc.get(f"/api/payments/status/{bid}").json["status"] == "created"
    hook(c, "payment.captured", "order_1", "pay_1", 100, "e2")                                              # paid ₹1 for a ₹9,000 salary
    assert cc.get(f"/api/payments/status/{bid}").json["status"] == "refund_due"
    assert cc.get(f"/api/bookings/{bid}").json["booking"]["status"] == "accepted"


def test_payment_after_cancel_is_refunded(app, rz):
    wc, wid, cc, cid, bid = accepted(app)
    cc.post(f"/api/bookings/{bid}/pay/start", headers=H)
    cc.post(f"/api/bookings/{bid}/action", json=dict(action="cancel"), headers=H)
    assert cc.get(f"/api/payments/status/{bid}").json["status"] == "failed"            # unpaid order closed with the booking
    c = app.test_client()
    hook(c, "payment.captured", "order_1", "pay_1", 900000, "e3")                       # ...but money still arrives
    assert cc.get(f"/api/payments/status/{bid}").json["status"] == "refunded"          # money arrived for a closed booking: it is given back
    assert cc.get(f"/api/bookings/{bid}").json["booking"]["status"] == "cancelled"
    # the safe path: a paid order whose booking is closed is refunded
    wc2, wid2, cc2, cid2, bid2 = accepted(app, 2)
    cc2.post(f"/api/bookings/{bid2}/pay/start", headers=H)
    with app.app_context():
        b = db.session.get(Booking, bid2); b.status = "cancelled"; db.session.commit()
    hook(c, "payment.captured", "order_2", "pay_2", 900000, "e4")
    assert cc2.get(f"/api/payments/status/{bid2}").json["status"] == "refunded"
    assert any(p.endswith("/refund") for _, p, _ in rz)


def test_second_payment_for_the_same_order_is_refunded(app, rz):
    wc, wid, cc, cid, bid = accepted(app)
    cc.post(f"/api/bookings/{bid}/pay/start", headers=H)
    c = app.test_client()
    hook(c, "payment.captured", "order_1", "pay_1", 900000, "a")
    hook(c, "payment.captured", "order_1", "pay_dup", 900000, "b")
    assert any(p == "/payments/pay_dup/refund" for _, p, _ in rz)
    with app.app_context():
        assert pay(app, bid).rzp_payment_id == "pay_1" and pay(app, bid).status == "held"


def test_release_credits_only_the_named_worker_once(app, rz):
    wc, wid, cc, cid, bid = accepted(app, salary=10000)
    cc.post(f"/api/bookings/{bid}/pay/start", headers=H)
    c = app.test_client()
    hook(c, "payment.captured", "order_1", "pay_1", 1000000, "z")
    wc.patch("/api/worker/profile", json=dict(upi_id="asha@okaxis"), headers=H)
    assert cc.post(f"/api/bookings/{bid}/action", json=dict(action="confirm_complete"), headers=H).status_code == 200
    with app.app_context():
        po = db.session.scalar(db.select(Payout).where(Payout.booking_id == bid))
        assert po.worker_id == wid and po.amount == 10000 - 200 and po.upi_id == "asha@okaxis" and pay(app, bid).status == "released"
    e = wc.get("/api/worker/earnings").json
    assert e["month_paid"] == 9800
    assert cc.post(f"/api/bookings/{bid}/action", json=dict(action="confirm_complete"), headers=H).status_code in (400, 409)
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count()).select_from(Payout)) == 1


def test_wrong_payee_is_blocked(app, rz):
    wc, wid, cc, cid, bid = accepted(app)
    cc.post(f"/api/bookings/{bid}/pay/start", headers=H)
    hook(app.test_client(), "payment.captured", "order_1", "pay_1", 900000, "w")
    other, oid = signup(app, "worker", 7, skill="maid", dob="1990-05-21")
    with app.app_context():
        p = pay(app, bid); p.payee_id = oid; db.session.commit()
    assert cc.post(f"/api/bookings/{bid}/action", json=dict(action="confirm_complete"), headers=H).status_code == 409
    with app.app_context():
        assert pay(app, bid).status == "held" and db.session.scalar(db.select(db.func.count()).select_from(Payout)) == 0


def test_upi_id_is_checked(app):
    wc, _ = signup(app, "worker", 3, skill="maid", dob="1990-05-21")
    assert wc.patch("/api/worker/profile", json=dict(upi_id="not an id"), headers=H).status_code == 400
    assert wc.patch("/api/worker/profile", json=dict(upi_id="asha@okaxis"), headers=H).status_code == 200
