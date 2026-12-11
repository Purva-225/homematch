import os, sys, pytest
os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/hm_test.db")
os.environ["SEED_DEMO"] = "0"
os.environ["OTP_PROVIDER"] = "capture"      # emails/SMS are kept in memory, never sent
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import create_app
from app.extensions import db

H = {"X-HM": "1"}


@pytest.fixture()
def app():
    a = create_app({"TESTING": True, "MQ_SYNC": True,
                    "SQLALCHEMY_ENGINE_OPTIONS": {"pool_size": 60, "max_overflow": 60}})
    with a.app_context():
        db.drop_all()
        db.create_all()
        from app.seed import seed
        seed(a)
    from app import delivery, otp
    delivery.OUTBOX.clear()
    from app import api as _api
    _api._tries.clear()                      # per-IP throttles must not leak between tests
    otp._redis["client"] = None
    yield a


def signup(app, role, i, **extra):
    c = app.test_client()
    d = dict(role=role, name=f"{role.title()} {i}", email=f"{role}{i}@t.in", password="Secret@123", phone=f"9000000{i:03d}",
             city="Pune", area="Kothrud", **extra)
    r = c.post("/api/auth/register", json=d, headers=H)
    assert r.status_code == 200, r.json
    return c, r.json["user"]["id"]


def login(app, email, pw="Secret@123"):
    c = app.test_client()
    assert c.post("/api/auth/login", json=dict(email=email, password=pw), headers=H).status_code == 200
    return c
