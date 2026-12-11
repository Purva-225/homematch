"""Race tests. Run against SQLite (default) or real MySQL/MariaDB:
   DATABASE_URL=mysql://hm:hm@127.0.0.1/homematch pytest tests/test_concurrency.py -q"""
import threading
from conftest import H, signup, login
from app.extensions import db
from app.models import Booking
from sqlalchemy import select, func


def blast(fns):
    """Release all callables at the same instant; return their results."""
    gate, out = threading.Barrier(len(fns)), [None] * len(fns)

    def run(i, f):
        gate.wait()
        try:
            out[i] = f()
        except Exception as e:                      # surface thread crashes as test failures
            out[i] = e
    ts = [threading.Thread(target=run, args=(i, f)) for i, f in enumerate(fns)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    for o in out:
        assert not isinstance(o, Exception), repr(o)
    return out


def customers(app, n, start=1):
    return [signup(app, "customer", i)[0] for i in range(start, start + n)]


def test_many_customers_same_worker_same_everything(app):
    """40 identical requests (same area, same salary, same shift) hit ONE worker at the same instant."""
    wc, wid = signup(app, "worker", 1, skill="maid", shift="fullday")
    cs = customers(app, 40)
    res = blast([lambda c=c: c.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=8000), headers=H) for c in cs])
    codes = [r.status_code for r in res]
    cap = app.config["MAX_PENDING_PER_WORKER"]
    assert codes.count(201) == cap and codes.count(409) == 40 - cap and 500 not in codes
    # FIFO queue is gap-free and unique: positions 1..cap, no duplicates
    mine = [b for b in wc.get("/api/bookings").json["bookings"]]
    assert sorted(b["queue_pos"] for b in mine) == list(range(1, cap + 1))


def test_two_accepts_race_exactly_one_wins(app):
    wc, wid = signup(app, "worker", 1, skill="maid", shift="fullday")
    cs = customers(app, 6)
    ids = [c.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=8000), headers=H).json["booking"]["id"] for c in cs]
    res = blast([lambda i=i: app.test_client().post("/api/auth/login", json=dict(email="worker1@t.in", password="Secret@123"), headers=H) and None for i in ids[:1]])
    clients = [login(app, "worker1@t.in") for _ in ids]
    res = blast([lambda c=c, i=i: c.post(f"/api/bookings/{i}/action", json=dict(action="accept"), headers=H) for c, i in zip(clients, ids)])
    codes = [r.status_code for r in res]
    assert codes.count(200) == 1 and codes.count(409) == len(ids) - 1, codes
    with app.app_context():
        st = [b.status for b in db.session.scalars(select(Booking)).all()]
        assert st.count("accepted") == 1 and st.count("declined") == len(ids) - 1


def test_double_click_same_customer(app):
    wc, wid = signup(app, "worker", 1, skill="cook")
    cc, _ = signup(app, "customer", 1)
    res = blast([lambda: cc.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=9000), headers=H) for _ in range(8)])
    codes = [r.status_code for r in res]
    assert codes.count(201) == 1 and codes.count(409) == 7, codes


def test_different_workers_do_not_block_each_other(app):
    ws = [signup(app, "worker", i, skill="cook")[1] for i in range(1, 11)]
    cs = customers(app, 30)
    res = blast([lambda c=c, w=ws[i % 10]: c.post("/api/bookings", json=dict(worker_id=w, shift="morning", salary=9000), headers=H) for i, c in enumerate(cs)])
    assert all(r.status_code == 201 for r in res), [r.status_code for r in res]


def test_accept_vs_cancel_race_is_consistent(app):
    wc, wid = signup(app, "worker", 1, skill="maid")
    cc, _ = signup(app, "customer", 1)
    bid = cc.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=8000), headers=H).json["booking"]["id"]
    w2 = login(app, "worker1@t.in")
    res = blast([lambda: w2.post(f"/api/bookings/{bid}/action", json=dict(action="accept"), headers=H),
                 lambda: cc.post(f"/api/bookings/{bid}/action", json=dict(action="cancel"), headers=H)])
    final = cc.get(f"/api/bookings/{bid}").json["booking"]["status"]
    assert final in ("accepted", "cancelled") and sorted(r.status_code for r in res) in ([200, 200], [200, 409])
    with app.app_context():       # slot key must match the final state (no leaked lock)
        b = db.session.get(Booking, bid)
        assert (b.slot_key is not None) == (b.status == "accepted")


def test_shift_overlap_fullday_blocks_morning(app):
    wc, wid = signup(app, "worker", 1, skill="maid", shift="fullday")
    c1, _ = signup(app, "customer", 1)
    c2, _ = signup(app, "customer", 2)
    b1 = c1.post("/api/bookings", json=dict(worker_id=wid, shift="fullday", salary=9000), headers=H).json["booking"]["id"]
    b2 = c2.post("/api/bookings", json=dict(worker_id=wid, shift="morning", salary=9000), headers=H).json["booking"]["id"]
    wc.post(f"/api/bookings/{b1}/action", json=dict(action="accept"), headers=H)
    assert c2.get(f"/api/bookings/{b2}").json["booking"]["status"] == "declined"
    assert c2.post("/api/bookings", json=dict(worker_id=wid, shift="evening", salary=9000), headers=H).status_code == 409
