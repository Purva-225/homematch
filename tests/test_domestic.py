"""Worker details, apartment ranking, work limits, calendar, monthly earnings, resume, IDs and requirements."""
from datetime import date
from conftest import signup, login, H


def worker(app, i, **kw):
    c, wid = signup(app, "worker", i, skill="maid", dob="1990-05-21", job_type="part", society="Skyline Heights", **kw)
    return c, wid


def test_worker_register_needs_mobile_and_adult_dob(app):
    c = app.test_client()
    base = dict(role="worker", name="Asha K", email="a@t.in", password="Secret@123", city="Pune", area="Kothrud")
    assert c.post("/api/auth/register", json=base, headers=H).status_code == 400            # no mobile number
    assert c.post("/api/auth/register", json={**base, "phone": "9000000001", "dob": "2015-01-01"}, headers=H).status_code == 400
    r = c.post("/api/auth/register", json={**base, "phone": "9000000001", "dob": "1990-05-21", "job_type": "livein"}, headers=H)
    assert r.status_code == 200 and r.json["user"]["profile"]["job_type"] == "livein"
    assert r.json["user"]["profile"]["age"] >= 30 and r.json["user"]["hm_id"].startswith("HMW-")


def test_public_view_hides_private_details(app):
    wc, wid = worker(app, 1)
    wc.patch("/api/worker/profile", json=dict(current_salary=7000, left_reason="salary", left_issue=True, left_note="x", limits=["dust", "bogus"]), headers=H)
    cc, _ = signup(app, "customer", 1)
    w = cc.get(f"/api/workers/{wid}").json["worker"]
    for k in ("current_salary", "left_reason", "left_issue", "left_note", "dob", "address"):
        assert k not in w
    assert w["limits"] == ["dust"] and w["age"] >= 30                    # unknown tags dropped, age shown instead of date of birth
    me = wc.get("/api/auth/me").json["user"]["profile"]
    assert me["current_salary"] == 7000 and me["left_reason"] == "salary"


def test_same_apartment_first_then_near_then_far(app):
    far_c, far = signup(app, "worker", 2, skill="maid", dob="1990-05-21", society="Other Tower")
    far_c.patch("/api/worker/profile", json=dict(max_km=1, work_areas=["Baner"]), headers=H)      # will not come to Kothrud
    near_c, near = signup(app, "worker", 3, skill="maid", dob="1990-05-21", society="Other Tower")
    mine_c, mine = worker(app, 4)
    cc, _ = signup(app, "customer", 2)
    cc.patch("/api/me", json=dict(society="skyline heights"), headers=H)                          # matching is case-insensitive
    rows = cc.get("/api/workers?skill=maid&city=Pune&area=Kothrud").json["workers"]
    ids = [w["id"] for w in rows]
    assert ids[0] == mine and rows[0]["same_society"] and rows[0]["group"] == 0
    assert ids.index(near) < ids.index(far) and rows[ids.index(far)]["group"] == 2 and not rows[ids.index(far)]["willing"]


def test_work_limits_remove_unsuitable_workers(app):
    a_c, a = worker(app, 5)
    a_c.patch("/api/worker/profile", json=dict(limits=["dust"]), headers=H)
    b_c, b = worker(app, 6)
    cc, _ = signup(app, "customer", 3)
    ids = [w["id"] for w in cc.get("/api/workers?skill=maid&city=Pune&needs=dust").json["workers"]]
    assert b in ids and a not in ids
    assert cc.get("/api/workers?skill=maid&city=Pune&needs=dust").json["hidden_by_limits"] == 1
    assert a in [w["id"] for w in cc.get("/api/workers?skill=maid&city=Pune").json["workers"]]


def test_price_range_and_hire_type(app):
    lo_c, lo = worker(app, 7)
    lo_c.patch("/api/worker/profile", json=dict(expected_salary=5000), headers=H)
    hi_c, hi = worker(app, 8)
    hi_c.patch("/api/worker/profile", json=dict(expected_salary=12000, job_type="full"), headers=H)
    cc, _ = signup(app, "customer", 4)
    r = cc.get("/api/workers?skill=maid&city=Pune&min_salary=8000&max_salary=15000").json["workers"]
    assert [w["id"] for w in r] == [hi]
    r = cc.get("/api/workers?skill=maid&city=Pune&hire=ondemand").json["workers"]
    assert r[0]["job_type"] == "part"                                                  # on-demand work favours part-time workers


def test_calendar_default_working_and_days_off(app):
    c, _ = worker(app, 9)
    ym = date.today().strftime("%Y-%m")
    d = c.get(f"/api/worker/calendar?month={ym}").json
    assert d["off"] == 0 and d["working"] == len(d["days"])
    day = date.today().isoformat()
    assert c.post("/api/worker/calendar", json=dict(dates=[day], status="off"), headers=H).status_code == 200
    assert c.get(f"/api/worker/calendar?month={ym}").json["off"] == 1
    c.post("/api/worker/calendar", json=dict(dates=[day], status="work", society="Skyline Heights"), headers=H)
    d = c.get(f"/api/worker/calendar?month={ym}").json
    assert d["off"] == 0 and [x for x in d["days"] if x["date"] == day][0]["society"] == "Skyline Heights"
    assert c.get("/api/worker/calendar?month=2026-13").status_code == 400
    assert c.post("/api/worker/calendar", json=dict(dates=["1999-01-01"], status="off"), headers=H).status_code == 400


def test_requirement_notifies_workers_in_the_same_apartment(app):
    wc, wid = worker(app, 10)
    oc, oid = signup(app, "worker", 11, skill="maid", dob="1990-05-21", society="Other Tower")
    cc, _ = signup(app, "customer", 5)
    assert cc.post("/api/requirements", json=dict(skill="maid"), headers=H).status_code == 400          # needs an apartment first
    cc.patch("/api/me", json=dict(society="Skyline Heights"), headers=H)
    assert cc.post("/api/requirements", json=dict(skill="maid", hire_type="half", hours=4), headers=H).status_code == 201
    assert cc.post("/api/requirements", json=dict(skill="maid"), headers=H).status_code == 201          # replaces the old one
    assert len(cc.get("/api/requirements").json["items"]) == 1
    o = wc.get("/api/worker/openings").json
    assert o["here"] == 1 and "need a maid" in o["message"]
    assert any("Skyline Heights" in n["text"] for n in wc.get("/api/notifications").json["items"])
    assert not any("Skyline" in n["text"] for n in oc.get("/api/notifications").json["items"])
    assert oc.get("/api/worker/openings").json["here"] == 0


def test_house_limit_message(app):
    c, _ = worker(app, 12)
    c.patch("/api/worker/profile", json=dict(houses_in_society=5, max_houses_day=5), headers=H)
    assert "daily limit" in c.get("/api/worker/openings").json["message"]
    c.patch("/api/worker/profile", json=dict(open_to_more=False), headers=H)
    assert "not taking more homes" in c.get("/api/worker/openings").json["message"]


def test_resume_is_optional_and_private_until_shared_or_hired(app):
    wc, wid = worker(app, 13)
    cc, _ = signup(app, "customer", 6)
    assert cc.get(f"/api/workers/{wid}/resume").status_code == 403
    wc.patch("/api/worker/profile", json=dict(resume_public=True, docs=["aadhaar", "nope"], skills_extra=["Dishes"]), headers=H)
    r = cc.get(f"/api/workers/{wid}/resume").json["resume"]
    assert r["docs"] == ["Aadhaar card"] and r["skills"] == ["Dishes"] and "dob" not in r and r["hm_id"].startswith("HMW-")


def test_ids_are_exchanged_only_after_acceptance(app):
    wc, wid = worker(app, 14)
    cc, cid = signup(app, "customer", 7)
    b = cc.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=8000, hire_type="half", hours=4, needs=["pets", "x"]), headers=H).json["booking"]
    assert b["hire_type"] == "half" and b["hours"] == 4 and b["needs"] == ["pets"] and b["other"]["hm_id"] is None
    assert wc.post(f"/api/bookings/{b['id']}/action", json=dict(action="accept"), headers=H).status_code == 200
    seen_by_c = cc.get(f"/api/bookings/{b['id']}").json["booking"]["other"]
    seen_by_w = wc.get(f"/api/bookings/{b['id']}").json["booking"]["other"]
    assert seen_by_c["hm_id"] == f"HMW-{wid:06d}" and seen_by_w["hm_id"] == f"HMC-{cid:06d}"


def test_monthly_earnings_total(app):
    wc, wid = worker(app, 15)
    cc, _ = signup(app, "customer", 8)
    b = cc.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=10000), headers=H).json["booking"]
    wc.post(f"/api/bookings/{b['id']}/action", json=dict(action="accept"), headers=H)
    cc.post(f"/api/bookings/{b['id']}/action", json=dict(action="pay"), headers=H)
    e = wc.get("/api/worker/earnings").json
    assert e["month"] == date.today().strftime("%Y-%m") and e["month_total"] == e["month_held"] > 0 and e["month_paid"] == 0
    cc.post(f"/api/bookings/{b['id']}/action", json=dict(action="confirm_complete"), headers=H)
    e = wc.get("/api/worker/earnings").json
    assert e["month_paid"] == e["month_total"] and e["month_items"][0]["customer"].startswith("Customer")


def test_location_update_and_societies_list(app):
    cc, _ = signup(app, "customer", 9)
    r = cc.patch("/api/me", json=dict(city="Mumbai", area="Bandra", society="Sea View"), headers=H).json["user"]
    assert (r["city"], r["area"], r["society"]) == ("Mumbai", "Bandra", "Sea View")
    assert "Sea View" in cc.get("/api/societies?city=Mumbai&area=Bandra").json["items"]
