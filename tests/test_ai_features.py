"""Matching, dynamic pricing, re-hire flow, fraud scoring and the tree-model workflow."""
import itertools
import numpy as np
import pytest
from conftest import H, signup
from app import dispatch, pricing, fraud, mltasks
from app.extensions import db
from app.models import Booking, RiskEvent


# ---------------------------------------------------------------- assignment optimiser
def test_hungarian_matches_scipy():
    opt = pytest.importorskip("scipy.optimize")
    rng = np.random.default_rng(0)
    for _ in range(100):
        n = int(rng.integers(1, 8)); m = int(rng.integers(n, 10))
        C = rng.random((n, m)) * 100
        a = dispatch.hungarian(C)
        r, c = opt.linear_sum_assignment(C)
        assert abs(C[np.arange(n), a].sum() - C[r, c].sum()) < 1e-6 and len(set(a)) == n


def test_assign_respects_capacity_and_forbidden_pairs_exactly():
    rng = np.random.default_rng(3)
    S = rng.random((4, 3)) * 100
    S[0, 1] = np.nan
    cap = [2, 1, 1]
    best = max(sum(S[i, j] for i, j in enumerate(c)) for c in itertools.product(range(3), repeat=4)
               if not any(np.isnan(S[i, j]) for i, j in enumerate(c)) and all(c.count(j) <= cap[j] for j in range(3)))
    got = dispatch.assign(S, cap)
    assert abs(sum(S[i, j] for i, j in got.items()) - best) < 1e-9


def test_assign_more_requests_than_workers_and_floor():
    S = np.array([[90., 10.], [80., 20.], [70., 30.]])
    got = dispatch.assign(S)
    assert len(got) == 2 and sum(S[i, j] for i, j in got.items()) == 120      # 90 + 30 beats 80 + 30 or 90 + 20
    assert dispatch.assign(np.array([[30.]]), floor=45) == {}


# ---------------------------------------------------------------- tree models
def test_deployed_tasks_beat_baselines_on_unseen_data():
    for name, key, metric, better in (("match", "auc", "auc", 0.72), ("eta", "r2", "r2", 0.85), ("surge", "r2", "r2", 0.85), ("fraud", "auc", "auc", 0.78)):
        b, _ = mltasks.load_artifact(name)
        board = {r["key"]: r for r in b["report"]["stages"]["evaluate"]["leaderboard"]}
        assert set(board) == {"dt", "rf", "gb", "xgb", "lgbm"}
        assert board[b["champion"]][metric] >= better, (name, board[b["champion"]])
        assert board[b["champion"]][metric] >= board["dt"][metric]


def test_workflow_cleans_dirty_rows():
    b, _ = mltasks.load_artifact("match")
    pre = b["report"]["stages"]["preprocess"]
    assert pre["duplicates_removed"] > 0 and pre["impossible_values_fixed"] > 0 and pre["missing_values_filled"] > 0


def test_service_handles_missing_and_absurd_inputs():
    s = mltasks.Service("match")
    p = s.predict([dict(distance_km=-5, eta_min=None, rating=99), {}])
    assert p.shape == (2,) and ((p >= 0) & (p <= 1)).all()


# ---------------------------------------------------------------- dynamic pricing
def _m(d, s, heat=0.2, trend=0.0):
    return dict(demand=d, supply=s, heat=heat, trend=trend, total_workers=max(s, 25))


def test_surge_rises_when_demand_outruns_supply():
    calm = pricing.multiplier(_m(10, 15), 11)
    rush = pricing.multiplier(_m(100, 20, 0.7, 0.3), 18)
    assert calm < 1.15 and rush > 1.5 and rush <= pricing.MAX_MULT
    d = pricing.decide(_m(100, 20, 0.7), 18)
    assert d["demand_exceeds_supply"] and d["high_demand_area"] and d["peak"] and not d["enough_workers"]
    d = pricing.decide(_m(10, 15), 3)
    assert not d["demand_exceeds_supply"] and d["enough_workers"]


def test_quote_endpoint_reveals_no_internals(app):
    cc, _ = signup(app, "customer", 1)
    r = cc.get("/api/pricing/quote?skill=maid&city=Pune&area=Kothrud")
    assert r.status_code == 200 and set(r.json) == {"base", "suggested", "multiplier", "level", "message"}
    assert r.json["suggested"] >= r.json["base"] * 0.95


# ---------------------------------------------------------------- re-hire flow
def _hire_and_end(app, cc, wid, reason_code):
    bid = cc.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=9000), headers=H).json["booking"]["id"]
    return bid


def test_laid_off_worker_is_never_recommended_and_reason_changes_ranking(app):
    cc, cid = signup(app, "customer", 1)
    ws = [signup(app, "worker", i, skill="maid", experience=3 + i, expected_salary=7000 + 100 * i, shift="fullday", bio="Reliable and careful with housework")[1] for i in range(1, 7)]
    base = [w["id"] for w in cc.get("/api/workers?skill=maid&city=Pune").json["workers"]]
    assert set(ws) <= set(base)
    # nothing to ask yet
    assert cc.get("/api/rehire?skill=maid").json["has_previous"] is False
    victim = base[0]
    from conftest import login
    vc = login(app, f"worker{ws.index(victim) + 1}@t.in")
    bid = cc.post("/api/bookings", json=dict(worker_id=victim, shift="morning", salary=9000), headers=H).json["booking"]["id"]
    vc.post(f"/api/bookings/{bid}/action", json=dict(action="accept"), headers=H)
    cc.post(f"/api/bookings/{bid}/action", json=dict(action="pay"), headers=H)
    r = cc.post(f"/api/bookings/{bid}/action", json=dict(action="cancel", reason_code="punctuality", reason="always late"), headers=H)
    assert r.status_code == 200
    ctx = cc.get("/api/rehire?skill=maid").json
    assert ctx["has_previous"] and ctx["previous"][0]["laid_off"] and ctx["previous"][0]["ended_reason"] == "punctuality"
    assert cc.get("/api/rehire?skill=cook").json["has_previous"] is False
    for reason in (None, "punctuality", "quality", "behaviour", "trust", "price", "fit"):
        url = "/api/workers?skill=maid&city=Pune" + (f"&reason={reason}" if reason else "")
        assert victim not in [w["id"] for w in cc.get(url).json["workers"]], reason
    # an auto-match never picks them either
    mr = cc.post("/api/match/auto", json=dict(skill="maid", shift="morning", reason="punctuality"), headers=H)
    assert mr.status_code == 201 and mr.json.get("worker", {}).get("id") != victim


def test_reason_changes_who_is_on_top(app):
    from app.models import Review
    cc, cid = signup(app, "customer", 1)
    late, tidy = [signup(app, "worker", i, skill="maid", experience=5, expected_salary=8000, shift="fullday", bio="Reliable and careful with housework")[1] for i in (1, 2)]
    with app.app_context():
        for wid, p, q in ((late, 2, 5), (tidy, 5, 3)):
            for k in range(3):
                db.session.add(Review(worker_id=wid, customer_id=cid, stars=4, punctuality=p, quality=q, behaviour=4))
        db.session.commit()
    first = lambda reason: cc.get(f"/api/workers?skill=maid&city=Pune&reason={reason}").json["workers"][0]["id"]
    assert first("punctuality") == tidy and first("quality") == late


# ---------------------------------------------------------------- fraud
def test_fraud_score_separates_risky_from_normal_and_policy_is_separate():
    calm = dict(amount_ratio=1.0, account_age_days=400, bookings_24h=0, cancels_7d=0, failed_payments_7d=0, hour=11, worker_age_days=500, worker_rating=4.5,
                worker_verified=1, past_flags=0, payment_new=0, city_change=0, bookings_per_worker=1)
    risky = dict(amount_ratio=3.5, account_age_days=2, bookings_24h=8, cancels_7d=6, failed_payments_7d=4, hour=2, worker_age_days=5, worker_rating=2.0,
                 worker_verified=0, past_flags=2, payment_new=1, city_change=1, bookings_per_worker=9)
    a, b = fraud.score(calm), fraud.score(risky)
    assert a < 0.2 and b > 0.5 and b > 4 * a
    assert fraud.policy(0.05) == "allow" and fraud.policy(0.4) == "review" and fraud.policy(0.95) == "block"


def test_normal_booking_is_scored_and_logged_not_blocked(app):
    cc, _ = signup(app, "customer", 1)
    wc, wid = signup(app, "worker", 1, skill="maid", shift="fullday", expected_salary=8000, bio="Reliable and careful with housework")
    assert cc.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=8000), headers=H).status_code == 201
    with app.app_context():
        ev = db.session.scalars(db.select(RiskEvent)).all()
        assert len(ev) == 1 and ev[0].action == "allow" and ev[0].booking_id


def test_fraud_fails_open_if_model_missing(app, monkeypatch):
    monkeypatch.setattr(fraud, "service", lambda: None)
    cc, _ = signup(app, "customer", 1)
    wc, wid = signup(app, "worker", 1, skill="maid", shift="fullday", expected_salary=8000, bio="Reliable and careful with housework")
    assert cc.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=8000), headers=H).status_code == 201


def test_admin_risk_endpoints_need_admin(app):
    cc, _ = signup(app, "customer", 1)
    assert cc.get("/api/admin/risk").status_code == 403
