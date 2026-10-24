from conftest import H, signup, login


def test_full_lifecycle(app):
    cc, cid = signup(app, "customer", 1)
    wc, wid = signup(app, "worker", 1, skill="cook", experience=5, expected_salary=10000, shift="fullday", bio="Good home cook with years of experience")
    r = cc.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=9500), headers=H)
    assert r.status_code == 201 and r.json["your_position"] == 1
    bid = r.json["booking"]["id"]
    # duplicate open booking is refused
    assert cc.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=9500), headers=H).status_code == 409
    # worker counters, customer accepts the counter, customer pays, confirms, reviews
    assert wc.post(f"/api/bookings/{bid}/action", json=dict(action="counter", amount=10000), headers=H).json["booking"]["status"] == "countered"
    assert cc.post(f"/api/bookings/{bid}/action", json=dict(action="accept_counter"), headers=H).json["booking"]["final"] == 10000
    # wrong-role action is rejected
    assert cc.post(f"/api/bookings/{bid}/action", json=dict(action="accept"), headers=H).status_code == 409
    assert cc.post(f"/api/bookings/{bid}/action", json=dict(action="pay"), headers=H).json["booking"]["payment"]["status"] == "held"
    assert cc.get("/api/payments").json["held"] == 10000
    assert wc.get("/api/worker/earnings").json["held"] == 9800
    assert cc.post(f"/api/bookings/{bid}/action", json=dict(action="confirm_complete"), headers=H).json["booking"]["status"] == "completed"
    assert wc.get("/api/worker/earnings").json["wallet"] == 9800
    assert cc.post(f"/api/bookings/{bid}/action", json=dict(action="review", stars=5, text="great"), headers=H).status_code == 200
    assert cc.post(f"/api/bookings/{bid}/action", json=dict(action="review", stars=5), headers=H).status_code == 409
    assert cc.get(f"/api/workers/{wid}").json["worker"]["rating"] == 5.0
    # slot is free again -> new booking allowed
    assert cc.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=9500), headers=H).status_code == 201


def test_dispute_refund_by_admin(app):
    cc, _ = signup(app, "customer", 1)
    wc, wid = signup(app, "worker", 1, skill="maid")
    bid = cc.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=7000), headers=H).json["booking"]["id"]
    wc.post(f"/api/bookings/{bid}/action", json=dict(action="accept"), headers=H)
    cc.post(f"/api/bookings/{bid}/action", json=dict(action="pay"), headers=H)
    cc.post(f"/api/bookings/{bid}/action", json=dict(action="report_issue", reason="did not come"), headers=H)
    ad = login(app, "admin@homematch.in", "Admin@123")
    t = [x for x in ad.get("/api/admin/tickets").json["items"] if x["kind"] == "dispute"][0]
    assert ad.post(f"/api/admin/tickets/{t['id']}/resolve", json=dict(outcome="refund"), headers=H).status_code == 200
    assert cc.get("/api/payments").json["items"][0]["status"] == "refunded"
    assert cc.get(f"/api/bookings/{bid}").json["booking"]["status"] == "cancelled"


def test_security_basics(app):
    c = app.test_client()
    assert c.get("/api/customer/dashboard").status_code == 401
    assert c.post("/api/auth/login", json={}).status_code == 400            # missing CSRF header
    cc, _ = signup(app, "customer", 1)
    assert cc.get("/api/admin/overview").status_code == 403
    wc, wid = signup(app, "worker", 1)
    assert cc.post(f"/api/messages/with/{wid}", json=dict(text="hi"), headers=H).status_code == 403   # no booking yet
    cc.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=7000), headers=H)
    cc.post(f"/api/messages/with/{wid}", json=dict(text="call me 98765 43210 please"), headers=H)
    txt = wc.get(f"/api/messages/with/{cc.get('/api/auth/me').json['user']['id']}").json["messages"][0]["text"]
    assert "98765" not in txt


def test_ml_and_search(app):
    cc, _ = signup(app, "customer", 1)
    assert 4000 < cc.get("/api/estimate?skill=cook&experience=5&city=Pune").json["salary"] < 20000
    wc, wid = signup(app, "worker", 1, skill="cook")
    res = cc.get("/api/workers?skill=cook&budget=9000&area=Kothrud").json["workers"]
    assert res and "accept_prob" in res[0] and res[0]["match"] <= 100
