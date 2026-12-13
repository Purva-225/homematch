"""Security, rules, encryption, queue and monitoring."""
from unittest import mock
from sqlalchemy import select, text
from app.extensions import db
from app.models import Notification, User
from conftest import H, signup


def test_token_auth_scopes_and_acl(app):
    _, wid = signup(app, "worker", 1, skill="cook")
    c, _ = signup(app, "customer", 1)
    anon = app.test_client()
    r = anon.post("/api/auth/token", json=dict(email="customer1@t.in", password="Secret@123", scopes=["worker:search"]))
    assert r.status_code == 200 and r.json["scopes"] == ["worker:search"]
    bearer = {"Authorization": "Bearer " + r.json["access_token"]}
    assert anon.get("/api/workers?skill=cook", headers=bearer).status_code == 200          # scope granted
    assert anon.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=9000), headers=bearer).status_code == 403  # scope missing
    assert anon.get("/api/workers", headers={"Authorization": "Bearer garbage"}).status_code == 401
    # a customer can never get an admin permission, whatever scopes they request
    r = anon.post("/api/auth/token", json=dict(email="customer1@t.in", password="Secret@123", scopes=["admin:manage"]))
    assert r.json["scopes"] == []
    assert c.get("/api/admin/overview").status_code == 403


def test_token_dies_when_password_changes(app):
    c, _ = signup(app, "customer", 2)
    tok = app.test_client().post("/api/auth/token", json=dict(email="customer2@t.in", password="Secret@123")).json["access_token"]
    h = {"Authorization": "Bearer " + tok}
    assert app.test_client().get("/api/notifications", headers=h).status_code == 200
    assert c.post("/api/me/password", json=dict(old="Secret@123", new="Newpass@456"), headers=H).status_code == 200
    assert app.test_client().get("/api/notifications", headers=h).status_code == 401


def test_rules_engine_blocks_unfair_offer(app):
    _, wid = signup(app, "worker", 3, skill="cook", experience=5)
    c, _ = signup(app, "customer", 3)
    r = c.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=1500), headers=H)
    assert r.status_code == 400 and "fair" in r.json["error"].lower()


def test_phone_encrypted_at_rest_but_readable(app):
    c, uid = signup(app, "customer", 4)
    with app.app_context():
        raw = db.session.execute(text("SELECT phone FROM users WHERE id=:i"), {"i": uid}).scalar()
        assert raw.startswith("enc1:") and "9000000" not in raw
    assert c.get("/api/auth/me").json["user"]["phone"] == "9000000004"


def test_notification_delivered_and_dropped_on_rollback(app):
    _, wid = signup(app, "worker", 5, skill="cook")
    c, _ = signup(app, "customer", 5)
    assert c.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=9000), headers=H).status_code == 201
    with app.app_context():
        assert db.session.scalar(select(Notification.id).where(Notification.user_id == wid)) is not None
        db.session.info.setdefault("notes", []).append(dict(user_id=wid, text="ghost", link=""))
        db.session.rollback()
        assert "notes" not in db.session.info


def test_broker_down_falls_back_without_failing_booking(app, monkeypatch):
    import app.mq as mq
    monkeypatch.setenv("MQ_BACKEND", "rabbitmq")
    monkeypatch.setattr(mq, "_rabbit_publish", mock.Mock(side_effect=ConnectionError("broker down")))
    _, wid = signup(app, "worker", 6, skill="cook")
    c, _ = signup(app, "customer", 6)
    assert c.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=9000), headers=H).status_code == 201


def test_metrics_protected_and_healthz_hides_instance(app, monkeypatch):
    c = app.test_client()
    assert c.get("/metrics").status_code == 404                                  # off unless a token is configured
    monkeypatch.setenv("METRICS_TOKEN", "s3cret")
    assert c.get("/metrics").status_code == 401
    body = c.get("/metrics", headers={"Authorization": "Bearer s3cret"}).get_data(as_text=True)
    assert "hm_http_requests_total" in body and "hm_workers_available" in body
    r = c.get("/healthz")
    assert r.json == {"status": "ok"} and "X-Served-By" not in r.headers and r.headers["X-Request-ID"]


def test_google_sso_flow_mocked(app, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "id"); monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "sec")
    c = app.test_client()
    r = c.get("/api/auth/oauth/google/start?role=customer")
    assert r.status_code == 302 and "accounts.google.com" in r.location
    state = r.location.split("state=")[1].split("&")[0]
    assert c.get("/api/auth/oauth/google/callback?code=x&state=WRONG").status_code == 302
    r = c.get("/api/auth/oauth/google/start?role=worker"); state = r.location.split("state=")[1].split("&")[0]
    with mock.patch("app.oauth.requests.post") as post, mock.patch("app.oauth.requests.get") as get:
        post.return_value.json.return_value = {"access_token": "t"}
        get.return_value.json.return_value = {"sub": "g-1", "email": "sso@t.in", "email_verified": True, "name": "Sso User"}
        assert c.get(f"/api/auth/oauth/google/callback?code=x&state={state}").status_code == 302
    me = c.get("/api/auth/me").json["user"]
    assert me["email"] == "sso@t.in" and me["role"] == "worker"
