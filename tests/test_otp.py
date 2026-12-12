"""Password recovery: OTP security, limits, queue delivery, password rules, SSO identities."""
import json
import re
import time
from unittest import mock
import fakeredis
import pytest
from sqlalchemy import select, text
from app import delivery, mq, otp
from app.extensions import db
from app.models import OAuthIdentity, OtpCode, User
from conftest import H, signup

STRONG = "Str0ng!Pass"


def last_code():
    for m in reversed(delivery.OUTBOX):
        found = re.search(r"code is (\d{6})", m["text"])
        if found:
            return found.group(1)


def forgot(c, email, **kw):
    return c.post("/api/auth/forgot", json=dict(email=email, **kw), headers=H)


def reset(c, email, code, pw=STRONG):
    return c.post("/api/auth/reset", json=dict(email=email, otp=code, new_password=pw), headers=H)


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(otp, "COOLDOWN", 0)          # tests that need the cooldown set it themselves


# ------------------------------------------------------------------ password rules
def test_weak_passwords_rejected_everywhere(app):
    c = app.test_client()
    for pw, rule in [("short1!A", None), ("alllowercase1!", "upper"), ("ALLUPPERCASE1!", "lower"), ("NoDigitsHere!", "digit"),
                     ("NoSpecial123", "special"), ("Ab1!", "length"), ("Password@123", "personal")]:
        r = c.post("/api/auth/register", json=dict(role="customer", name="Weak One", email="weak@t.in", password=pw), headers=H)
        if rule:
            assert r.status_code == 400 and rule in r.json["rules"], (pw, r.json)
    r = c.post("/api/auth/register", json=dict(role="customer", name="Weak One", email="alexander@t.in", password="Alexander@99"), headers=H)
    assert r.status_code == 400 and "personal" in r.json["rules"]        # contains the email name
    assert c.post("/api/auth/register", json=dict(role="customer", name="Good One", email="good@t.in", password=STRONG), headers=H).status_code == 200


def test_change_password_enforces_rules_and_logs_out_other_devices(app):
    c1, _ = signup(app, "customer", 1)
    c2 = app.test_client()
    c2.post("/api/auth/login", json=dict(email="customer1@t.in", password="Secret@123"), headers=H)
    assert c2.get("/api/auth/me").json["user"]
    assert c1.post("/api/me/password", json=dict(old="Secret@123", new="weakpass"), headers=H).status_code == 400
    assert c1.post("/api/me/password", json=dict(old="Secret@123", new=STRONG), headers=H).status_code == 200
    assert c1.get("/api/auth/me").json["user"] is not None          # this device stays signed in
    assert c2.get("/api/auth/me").json["user"] is None              # the other device is signed out


# ------------------------------------------------------------------ happy path + storage
def test_full_reset_flow_and_single_use(app):
    c, _ = signup(app, "customer", 2)
    r = forgot(app.test_client(), "customer2@t.in")
    assert r.status_code == 200 and "resend_after" in r.json
    code = last_code()
    assert code and delivery.OUTBOX[-1]["to"] == "customer2@t.in"
    anon = app.test_client()
    assert reset(anon, "customer2@t.in", code).status_code == 200
    assert reset(anon, "customer2@t.in", code, "An0ther!Pass").status_code == 400       # a code works once
    assert app.test_client().post("/api/auth/login", json=dict(email="customer2@t.in", password="Secret@123"), headers=H).status_code == 401
    assert app.test_client().post("/api/auth/login", json=dict(email="customer2@t.in", password=STRONG), headers=H).status_code == 200
    assert any("password was changed" in m["subject"] for m in delivery.OUTBOX)         # security notice sent
    assert c.get("/api/auth/me").json["user"] is None                                    # old session died


def test_code_is_stored_only_as_hmac(app):
    signup(app, "customer", 3)
    forgot(app.test_client(), "customer3@t.in")
    code = last_code()
    with app.app_context():
        row = db.session.scalar(select(OtpCode))
        assert row.code_hash != code and len(row.code_hash) == 64
        assert row.code_hash == otp.hash_code("reset", row.subject, code)               # HMAC with the server secret
        assert "customer3" not in row.subject                                           # no email in the table either
        dump = " ".join(str(v) for v in db.session.execute(text("SELECT * FROM otp_codes")).fetchall()[0])
        assert code not in dump.replace(row.code_hash, "").replace(row.subject, "")


def test_unknown_email_looks_identical_and_sends_nothing(app):
    signup(app, "customer", 4)
    a = forgot(app.test_client(), "customer4@t.in")
    sent = len(delivery.OUTBOX)
    b = forgot(app.test_client(), "nobody@t.in")
    assert a.status_code == b.status_code == 200 and a.json == b.json
    assert len(delivery.OUTBOX) == sent
    for i in range(3):                                    # the ghost code locks exactly like a real one
        r = reset(app.test_client(), "nobody@t.in", "000000")
    assert r.json.get("code") == "locked"


# ------------------------------------------------------------------ attempts, resend, expiry, rate limits
def test_three_wrong_attempts_invalidate_the_code(app):
    signup(app, "customer", 5)
    forgot(app.test_client(), "customer5@t.in")
    good = last_code()
    wrong = "000000" if good != "000000" else "111111"
    c = app.test_client()
    assert reset(c, "customer5@t.in", wrong).json["code"] == "invalid"
    assert reset(c, "customer5@t.in", wrong).json["code"] == "invalid"
    assert reset(c, "customer5@t.in", wrong).json["code"] == "locked"                  # 3rd wrong guess
    assert reset(c, "customer5@t.in", good).status_code == 400                         # even the right code is dead now


def test_resend_invalidates_the_old_code(app):
    signup(app, "customer", 6)
    c = app.test_client()
    forgot(c, "customer6@t.in")
    first = last_code()
    forgot(c, "customer6@t.in")
    second = last_code()
    if first != second:
        assert reset(c, "customer6@t.in", first).status_code == 400                    # old code no longer valid
    assert reset(c, "customer6@t.in", second).status_code == 200                       # only the latest one works


def test_expired_code_rejected(app, monkeypatch):
    signup(app, "customer", 7)
    monkeypatch.setattr(otp, "TTL", 1)
    forgot(app.test_client(), "customer7@t.in")
    code = last_code()
    time.sleep(1.3)
    assert reset(app.test_client(), "customer7@t.in", code).status_code == 400


def test_cooldown_and_hourly_cap(app, monkeypatch):
    signup(app, "customer", 8)
    monkeypatch.setattr(otp, "COOLDOWN", 30)
    c = app.test_client()
    assert forgot(c, "customer8@t.in").status_code == 200
    r = forgot(c, "customer8@t.in")
    assert r.status_code == 429 and 1 <= r.json["retry_after"] <= 30
    monkeypatch.setattr(otp, "COOLDOWN", 0)
    codes = [forgot(c, "customer8@t.in").status_code for _ in range(6)]
    assert 429 in codes                                                              # at most 5 sends per hour


def test_weak_new_password_does_not_burn_an_attempt(app):
    signup(app, "customer", 9)
    forgot(app.test_client(), "customer9@t.in")
    good, c = last_code(), app.test_client()
    for _ in range(5):
        assert reset(c, "customer9@t.in", good, "weak").status_code == 400
    assert reset(c, "customer9@t.in", good).status_code == 200


# ------------------------------------------------------------------ Redis store (TTL), with a fake Redis server
def test_redis_store_ttl_attempts_resend_and_fallback(app, monkeypatch):
    signup(app, "customer", 10)
    fake = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setenv("REDIS_URL", "redis://fake")
    otp._redis["client"] = fake
    c = app.test_client()
    forgot(c, "customer10@t.in")
    first = last_code()
    key = [k for k in fake.keys("hm:otp:code:*")][0]
    assert 0 < fake.ttl(key) <= 300                                                  # Redis TTL expires it in 5 minutes
    assert fake.hget(key, "h") != first and len(fake.hget(key, "h")) == 64          # hashed, not plain
    with app.app_context():
        assert db.session.scalar(select(OtpCode.id)) is None                        # SQL fallback unused while Redis is up
    forgot(c, "customer10@t.in")
    second = last_code()
    if first != second:
        assert reset(c, "customer10@t.in", first).status_code == 400                 # resend replaced the key
    wrong = "000000" if second != "000000" else "111111"
    assert reset(c, "customer10@t.in", wrong).json["code"] == "invalid"
    assert int(fake.hget(key, "a")) >= 1 and fake.ttl(key) > 0                       # counter updates keep the TTL
    assert reset(c, "customer10@t.in", second).status_code == 200
    assert fake.exists(key) == 0                                                     # consumed
    # Redis dies -> recovery still works through SQL
    forgot(c, "customer10@t.in")
    monkeypatch.setattr(fake, "set", mock.Mock(side_effect=ConnectionError("redis down")))
    forgot(c, "customer10@t.in")
    assert reset(c, "customer10@t.in", last_code(), "An0ther!Pass").status_code == 200


def test_redis_three_attempts_lock(app, monkeypatch):
    signup(app, "customer", 11)
    fake = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setenv("REDIS_URL", "redis://fake")
    otp._redis["client"] = fake
    c = app.test_client()
    forgot(c, "customer11@t.in")
    good = last_code()
    wrong = "000000" if good != "000000" else "111111"
    assert fake.keys("hm:otp:code:*"), "the code must live in Redis, not in the SQL fallback"
    res = [reset(c, "customer11@t.in", wrong).json.get("code") for _ in range(3)]
    assert res == ["invalid", "invalid", "locked"]
    assert reset(c, "customer11@t.in", good).status_code == 400


# ------------------------------------------------------------------ queue + background delivery with retries
def test_otp_job_is_encrypted_on_the_queue(app, monkeypatch):
    signup(app, "customer", 12)
    seen = []
    monkeypatch.setitem(mq.HANDLERS, "message", lambda a, payload: seen.append(payload))
    forgot(app.test_client(), "customer12@t.in")
    assert seen and "enc" in seen[0] and "customer12" not in json.dumps(seen[0])


def test_delivery_retries_with_backoff_then_succeeds():
    calls, waits = [], []

    def flaky(job):
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("gateway timeout")
    with mock.patch.object(delivery, "send", flaky):
        assert delivery.deliver_with_retry(dict(channel="sms", to="+911234567890", text="x"), sleep=waits.append) is True
    assert len(calls) == 3 and waits == [1, 3]


def test_delivery_gives_up_after_all_retries_and_skips_retry_when_not_configured():
    waits = []
    with mock.patch.object(delivery, "send", mock.Mock(side_effect=RuntimeError("down"))):
        assert delivery.deliver_with_retry(dict(channel="email", to="a@b.c", text="x"), sleep=waits.append) is False
    assert waits == list(delivery.RETRY_DELAYS)
    waits.clear()
    with mock.patch.object(delivery, "send", mock.Mock(side_effect=delivery.NotConfigured("no smtp"))):
        assert delivery.deliver_with_retry(dict(channel="email", to="a@b.c", text="x"), sleep=waits.append) is False
    assert waits == []


def test_sms_channel_uses_phone_and_falls_back_to_email_without_one(app):
    signup(app, "customer", 13)                                   # has phone 9000000013
    forgot(app.test_client(), "customer13@t.in", channel="sms")
    assert delivery.OUTBOX[-1]["channel"] == "sms" and delivery.OUTBOX[-1]["to"] == "9000000013"
    with app.app_context():
        u = db.session.scalar(select(User).where(User.email == "customer13@t.in"))
        u.phone = ""
        db.session.commit()
    forgot(app.test_client(), "customer13@t.in", channel="sms")
    assert delivery.OUTBOX[-1]["channel"] == "email"


# ------------------------------------------------------------------ SSO identities
def _sso(c, monkeypatch, provider, info, role="customer"):
    monkeypatch.setenv(provider.upper() + "_CLIENT_ID", "id")
    monkeypatch.setenv(provider.upper() + "_CLIENT_SECRET", "sec")
    r = c.get(f"/api/auth/oauth/{provider}/start?role={role}")
    state = r.location.split("state=")[1].split("&")[0]
    with mock.patch("app.oauth.requests.post") as post, mock.patch("app.oauth.requests.get") as get:
        post.return_value.json.return_value = {"access_token": "t"}
        get.return_value.json.return_value = info
        return c.get(f"/api/auth/oauth/{provider}/callback?code=x&state={state}")


def test_facebook_login_creates_then_reuses_identity_and_never_links_unverified_email(app, monkeypatch):
    c = app.test_client()
    r = _sso(c, monkeypatch, "facebook", {"id": "fb-1", "name": "Fb User", "email": "fb@t.in"})
    assert r.status_code == 302 and c.get("/api/auth/me").json["user"]["email"] == "fb@t.in"
    c2 = app.test_client()
    _sso(c2, monkeypatch, "facebook", {"id": "fb-1", "name": "Fb User", "email": "changed@t.in"})
    assert c2.get("/api/auth/me").json["user"]["email"] == "fb@t.in"                   # matched by provider id
    signup(app, "customer", 14)
    c3 = app.test_client()
    r = _sso(c3, monkeypatch, "facebook", {"id": "fb-2", "name": "Imposter", "email": "customer14@t.in"})
    assert "auth=exists" in r.location and c3.get("/api/auth/me").json["user"] is None  # unverified email: no takeover
    c4 = app.test_client()
    _sso(c4, monkeypatch, "google", {"sub": "g-9", "name": "Real", "email": "customer14@t.in", "email_verified": True})
    assert c4.get("/api/auth/me").json["user"]["email"] == "customer14@t.in"           # Google verifies emails: linked
    with app.app_context():
        assert db.session.scalar(select(OAuthIdentity.id).where(OAuthIdentity.provider == "google")) is not None


def test_meta_lists_enabled_login_providers(app, monkeypatch):
    c = app.test_client()
    assert c.get("/api/meta").json["oauth"] == []
    monkeypatch.setenv("FACEBOOK_CLIENT_ID", "a"); monkeypatch.setenv("FACEBOOK_CLIENT_SECRET", "b")
    assert c.get("/api/meta").json["oauth"] == ["facebook"]


def verify(c, email, code):
    return c.post("/api/auth/verify-otp", json=dict(email=email, otp=code), headers=H)


def test_verify_then_ticket_flow(app):
    """The code is checked first; only then a one-time ticket lets the user choose a new password."""
    signup(app, "customer", 2)
    c = app.test_client()
    forgot(c, "customer2@t.in")
    code = last_code()
    wrong = "000000" if code != "000000" else "111111"
    assert verify(c, "customer2@t.in", wrong).json["code"] == "invalid"
    r = verify(c, "customer2@t.in", code)
    assert r.status_code == 200 and r.json["ticket"]
    ticket = r.json["ticket"]
    assert verify(c, "customer2@t.in", code).status_code == 400                       # the code itself is now used up
    no_ticket = c.post("/api/auth/reset", json=dict(email="customer2@t.in", new_password=STRONG), headers=H)
    assert no_ticket.status_code == 400                                               # no code, no ticket: refused
    other = c.post("/api/auth/reset", json=dict(email="customer3@t.in", ticket=ticket, new_password=STRONG), headers=H)
    assert other.status_code == 400                                                   # ticket is bound to one email
    weak = c.post("/api/auth/reset", json=dict(email="customer2@t.in", ticket=ticket, new_password="weak"), headers=H)
    assert weak.status_code == 400
    ok = c.post("/api/auth/reset", json=dict(email="customer2@t.in", ticket=ticket, new_password=STRONG), headers=H)
    assert ok.status_code == 200
    again = c.post("/api/auth/reset", json=dict(email="customer2@t.in", ticket=ticket, new_password="An0ther!Pass"), headers=H)
    assert again.status_code == 400                                                   # ticket dies once the password changed
    assert app.test_client().post("/api/auth/login", json=dict(email="customer2@t.in", password=STRONG), headers=H).status_code == 200


def test_three_wrong_codes_at_verify_step_lock(app):
    signup(app, "customer", 2)
    c = app.test_client()
    forgot(c, "customer2@t.in")
    good = last_code()
    wrong = "000000" if good != "000000" else "111111"
    assert verify(c, "customer2@t.in", wrong).json["code"] == "invalid"
    assert verify(c, "customer2@t.in", wrong).json["code"] == "invalid"
    assert verify(c, "customer2@t.in", wrong).json["code"] == "locked"
    assert verify(c, "customer2@t.in", good).status_code == 400
