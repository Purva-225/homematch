"""Dispatch: which worker should get which request.

  1 retrieve   workers of the right skill and city, free for the shift
  2 featurise  one row per (request, worker) pair: distance, predicted arrival, traffic, same-society, fit, track record
  3 score      tree ensembles (stacked) turn each pair into a 0-100 score
  4 assign     a Hungarian assignment picks the set of pairs with the best total score, respecting worker capacity
"""
import math
from collections import defaultdict
from datetime import datetime, timedelta
import numpy as np
from sqlalchemy import select, func
from .extensions import db
from .models import User, WorkerProfile, Booking, Review, Ticket, MatchRequest, OPEN, PENDING, HOLDING
from .ml import km, coords, AREAS
from . import mltasks

SOCIETY_KM = 0.3
_svc = {}


def service(name):
    if name not in _svc:
        try:
            _svc[name] = mltasks.Service(name)
        except (OSError, KeyError, ValueError):
            _svc[name] = None
    return _svc[name]


def ready():
    return service("match") is not None


def traffic_index(hour, tier):
    """How congested the roads are at this hour (0 clear - 1 jammed)."""
    return float(np.clip(0.12 + 0.5 * mltasks._rush(np.array([hour]))[0] + 0.05 * (tier - 1), 0, 1))


# ------------------------------------------------------------------ assignment (Kuhn-Munkres)
def hungarian(cost):
    """Minimum-cost assignment for an n x m matrix, n <= m, in O(n^2 m). Returns col index per row."""
    cost = np.asarray(cost, float)
    n, m = cost.shape
    assert n <= m
    INF = float("inf")
    u, v = np.zeros(n + 1), np.zeros(m + 1)
    p, way = np.zeros(m + 1, int), np.zeros(m + 1, int)
    for i in range(1, n + 1):
        p[0], j0 = i, 0
        minv, used = np.full(m + 1, INF), np.zeros(m + 1, bool)
        while True:
            used[j0] = True
            i0, delta, j1 = p[j0], INF, 0
            cur = cost[i0 - 1] - u[i0] - v[1:]
            for j in range(1, m + 1):
                if not used[j]:
                    if cur[j - 1] < minv[j]:
                        minv[j], way[j] = cur[j - 1], j0
                    if minv[j] < delta:
                        delta, j1 = minv[j], j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while j0:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
    out = np.full(n, -1)
    for j in range(1, m + 1):
        if p[j]:
            out[p[j] - 1] = j - 1
    return out


def assign(scores, capacity=None, floor=0.0):
    """scores: requests x workers (higher is better, nan = not allowed). capacity: jobs each worker may take now (default 1).
    Returns {request_index: worker_index} maximising the total score; pairs under `floor` are left unassigned."""
    S = np.asarray(scores, float)
    R, W = S.shape
    cap = np.ones(W, int) if capacity is None else np.asarray(capacity, int)
    cols = np.repeat(np.arange(W), cap)
    if R == 0 or len(cols) == 0:
        return {}
    big = 1e6
    C = np.where(np.isnan(S[:, cols]) | (S[:, cols] < floor), big, -S[:, cols])
    if R <= len(cols):
        pick = hungarian(C)
        pairs = [(i, cols[j]) for i, j in enumerate(pick) if j >= 0 and C[i, j] < big / 2]
    else:                                              # more requests than seats: solve the transpose
        pick = hungarian(C.T)
        pairs = [(i, cols[j]) for j, i in enumerate(pick) if i >= 0 and C[i, j] < big / 2]
    return {int(i): int(w) for i, w in pairs}


# ------------------------------------------------------------------ candidates and pair features
def laid_off_ids(customer_id):
    """Workers this customer ended after they had agreed to work. Never suggested again."""
    return set(db.session.scalars(select(Booking.worker_id).where(Booking.customer_id == customer_id, Booking.status == "cancelled",
                                                                  Booking.ended_from.in_(("accepted", "active")))).all())


def candidates(skill, city, shift=None, verified=False, available=True, min_rating=None, exclude=()):
    q = select(User).join(WorkerProfile).where(User.active.is_(True), User.city == city, WorkerProfile.skill == skill)
    if verified:
        q = q.where(WorkerProfile.verified == "verified")
    if available:
        q = q.where(WorkerProfile.available.is_(True))
    if min_rating:
        q = q.where(WorkerProfile.rating >= min_rating)
    rows = db.session.scalars(q).all()
    return [w for w in rows if w.id not in set(exclude)]


def worker_facts(workers, now=None):
    """Everything about each worker that the pair features need, using a few grouped queries (not one per worker)."""
    ids = [w.id for w in workers]
    if not ids:
        return {}
    facts = {i: dict(load=0, ended=0, total=0, homes=[], disputes=0) for i in ids}
    rows = db.session.execute(select(Booking.worker_id, Booking.status, Booking.ended_from, User.lat, User.lng, Booking.customer_id)
                              .join(User, User.id == Booking.customer_id).where(Booking.worker_id.in_(ids))).all()
    for wid, st, ended_from, lat, lng, cid in rows:
        f = facts[wid]
        if st in PENDING:
            f["load"] += 1
        if st in HOLDING and lat:
            f["homes"].append((lat, lng))
        if st not in PENDING:
            f["total"] += 1
        if st == "cancelled" and ended_from in ("accepted", "active") or st == "declined":
            f["ended"] += 1
    for wid, n in db.session.execute(select(Booking.worker_id, func.count()).join(Ticket, Ticket.booking_id == Booking.id)
                                     .where(Booking.worker_id.in_(ids), Ticket.kind == "dispute").group_by(Booking.worker_id)).all():
        facts[wid]["disputes"] = n
    return facts


def _lang_fit(want, have):
    want = {x.strip().lower() for x in (want or "").split(",") if x.strip()}
    have = {x.strip().lower() for x in (have or "").split(",") if x.strip()}
    if not want:
        return None
    return 1.0 if want & have else 0.0


def pair_rows(req, workers, facts, repeat_ids=()):
    """req: dict(lat, lng, shift, budget, hour, dow, city, languages). Returns feature array in Match.features order plus raw extras."""
    tier = mltasks.CITY_TIER.get(req["city"], 2)
    hour, dow = req.get("hour", 10), req.get("dow", 2)
    traffic = traffic_index(hour, tier)
    rows, extra = [], []
    eta_svc = service("eta")
    dists = np.array([km((req["lat"], req["lng"]), (w.lat, w.lng)) for w in workers])
    if eta_svc is not None:
        E = np.array([[d, hour, dow, traffic, tier, np.nan, np.nan, np.nan] for d in dists], float)
        etas = eta_svc.predict_matrix(E)
    else:
        etas = 4 + dists * (2.5 + 5 * traffic)
    for w, d, eta in zip(workers, dists, etas):
        p, f = w.profile, facts[w.id]
        same = float(any(km((req["lat"], req["lng"]), h) <= SOCIETY_KM for h in f["homes"]))
        shift = 1.0 if req.get("shift") in (None, "", p.shift) or p.shift == "fullday" else 0.0
        bud = (req["budget"] / max(p.expected_salary, 1)) if req.get("budget") else np.nan
        canc = f["ended"] / f["total"] if f["total"] else np.nan
        rows.append([d, max(float(eta), 1.0), traffic, same, 1.0, shift, _lang_fit(req.get("languages"), p.languages) if req.get("languages") else np.nan,
                     p.experience or 0, p.rating or np.nan, p.jobs_done or 0, 1.0 if p.verified == "verified" else 0.0, canc, f["load"], bud, hour,
                     1.0 if w.id in repeat_ids else 0.0])
        extra.append(dict(eta=float(eta), same=bool(same)))
    X = np.array(rows, float).reshape(len(workers), len(mltasks.TASKS["match"].features))
    return X, extra


def score_pairs(X):
    """0-100 for every row. Falls back to a plain heuristic if no model has been deployed."""
    svc = service("match")
    if svc is None:
        d, e = X[:, 0], X[:, 1]
        return np.clip(100 - 3 * d - 0.4 * e, 0, 100)
    return svc.predict_matrix(X) * 100.0


PHRASES = {
    "distance_km": ("Lives close to you", "A bit far from you"), "eta_min": ("Can reach you quickly", "Would take a while to reach you"),
    "same_society": ("Already works in your neighbourhood", None), "rating": ("Highly rated", "Rated lower than others"),
    "experience": ("Experienced", "Newer to the work"), "jobs_done": ("Many jobs completed", None), "verified": ("ID verified", "Not ID verified yet"),
    "cancel_rate": ("Rarely cancels", "Has cancelled before"), "load": ("Has time for new work", "Busy with other requests"),
    "budget_ratio": ("Your budget suits them", "Your budget is on the low side"), "shift_fit": ("Works your shift", "Different shift"),
    "traffic": (None, "Roads are busy right now"), "repeat_customer": ("You have worked together before", None), "language_fit": ("Speaks your language", None),
}


def reasons(req, worker, facts, repeat_ids, top=3):
    X, _ = pair_rows(req, [worker], {worker.id: facts[worker.id]}, repeat_ids)
    svc = service("match")
    if svc is None:
        return []
    out = []
    names = [svc.task.features[j] for j in svc.keep]
    m = next((svc.models[k] for k in (svc.champion, "xgb", "lgbm") if hasattr(svc.models[k], "contributions")), None)
    if m is None:
        return []
    c = m.contributions(svc.pre.transform(X)[:, svc.keep])[0][:-1]
    for k in np.argsort(-np.abs(c)):
        ph = PHRASES.get(names[k])
        if ph and abs(c[k]) > 0.05:
            t = ph[0] if c[k] > 0 else None                  # only say what is good about a worker
            if t and t not in out:
                out.append(t)
        if len(out) >= top:
            break
    return out


# ------------------------------------------------------------------ what "why did you let them go" changes
def aspect_averages(ids):
    rows = db.session.execute(select(Review.worker_id, func.avg(Review.punctuality), func.avg(Review.quality), func.avg(Review.behaviour), func.avg(Review.stars))
                              .where(Review.worker_id.in_(ids)).group_by(Review.worker_id)).all()
    return {wid: dict(punctuality=pu, quality=qu, behaviour=be, stars=st) for wid, pu, qu, be, st in rows}


def reason_fit(code, w, facts, aspects, fair=None):
    """0-100: how well this worker answers the thing the customer disliked last time."""
    p, a, f = w.profile, aspects.get(w.id, {}), facts[w.id]
    star = a.get("stars") or p.rating or 3.5

    def asp(k):
        return a.get(k) or star
    n = lambda x, lo, hi: float(np.clip((x - lo) / (hi - lo), 0, 1))
    canc = f["ended"] / f["total"] if f["total"] else 0.1
    ver = 1.0 if p.verified == "verified" else 0.0
    if code == "punctuality":
        s = 0.6 * n(asp("punctuality"), 3, 5) + 0.25 * (1 - n(canc, 0, 0.3)) + 0.15 * n(p.jobs_done, 0, 40)
    elif code == "quality":
        s = 0.55 * n(asp("quality"), 3, 5) + 0.25 * n(p.experience, 0, 10) + 0.2 * n(p.jobs_done, 0, 40)
    elif code == "behaviour":
        s = 0.6 * n(asp("behaviour"), 3, 5) + 0.2 * ver + 0.2 * (1 - n(f["disputes"], 0, 2))
    elif code == "trust":
        s = 0.4 * ver + 0.25 * n(p.jobs_done, 0, 40) + 0.2 * (1 - n(f["disputes"], 0, 2)) + 0.15 * n(star, 3.5, 5)
    elif code == "price":
        s = 1 - n(p.expected_salary / max(fair or p.expected_salary, 1), 0.8, 1.3)
    elif code == "fit":
        s = 0.5 * n(p.experience, 0, 10) + 0.3 * n(star, 3.5, 5) + 0.2 * n(p.jobs_done, 0, 40)
    else:
        s = 0.5 * n(star, 3, 5) + 0.5 * n(p.jobs_done, 0, 40)
    return 100 * s


REASON_NOTE = {
    "punctuality": "Strong on-time record", "quality": "Known for good work", "behaviour": "Praised for good conduct", "trust": "Verified and well established",
    "price": "Fairly priced", "fit": "Experienced for this kind of work",
}


def rank(customer, skill, shift, city, area=None, budget=0, reason=None, verified=False, available=True, min_rating=None, hour=None, limit=None, with_reasons=3):
    """The ranked list for the find page: each item is (worker, score 0-100, distance km, eta min, why, extras)."""
    xy = coords(city, area) if area in AREAS.get(city, {}) else (customer.lat, customer.lng) if customer.city == city and customer.lat else coords(city, None)
    now = datetime.now()
    req = dict(lat=xy[0], lng=xy[1], shift=shift, budget=budget, hour=now.hour if hour is None else hour, dow=now.weekday(), city=city)
    out_ids = laid_off_ids(customer.id)
    ws = candidates(skill, city, shift, verified, available, min_rating, exclude=out_ids)
    if not ws:
        return [], xy
    facts = worker_facts(ws)
    repeat = set(db.session.scalars(select(Booking.worker_id).where(Booking.customer_id == customer.id, Booking.status == "completed")).all())
    X, extra = pair_rows(req, ws, facts, repeat)
    base = score_pairs(X)
    final = base.copy()
    notes = [None] * len(ws)
    if reason:
        asp = aspect_averages([w.id for w in ws])
        rf = np.array([reason_fit(reason, w, facts, asp) for w in ws])
        final = 0.6 * base + 0.4 * rf
        notes = [REASON_NOTE.get(reason) if r >= 60 else None for r in rf]
    order = np.argsort(-final, kind="stable")
    if limit:
        order = order[:limit]
    out = []
    for rank_i, k in enumerate(order):
        w = ws[k]
        why = reasons(req, w, facts, repeat) if rank_i < with_reasons else []
        if notes[k]:
            why = [notes[k]] + why[:2]
        out.append(dict(worker=w, score=int(round(final[k])), dist=round(float(X[k, 0]), 1), eta=int(round(extra[k]["eta"])), why=why, same=extra[k]["same"]))
    return out, xy


# ------------------------------------------------------------------ batch dispatch of open requests
def run_dispatch(city=None, skill=None, floor=45.0, max_age_h=24):
    """Assign every open MatchRequest (per city and skill group) jointly. Creates the booking request for each assignment."""
    from . import services as sv
    cutoff = datetime.utcnow() - timedelta(hours=max_age_h)
    q = select(MatchRequest).where(MatchRequest.status == "open")
    if city:
        q = q.where(MatchRequest.city == city)
    if skill:
        q = q.where(MatchRequest.skill == skill)
    reqs = db.session.scalars(q.order_by(MatchRequest.id)).all()
    groups = defaultdict(list)
    for r in reqs:
        if r.created_at < cutoff:
            r.status = "expired"
        else:
            groups[(r.city, r.skill)].append(r)
    done = 0
    for (c, s), rs in groups.items():
        ws = candidates(s, c)
        if not ws:
            continue
        facts = worker_facts(ws)
        now = datetime.now()
        S = np.full((len(rs), len(ws)), np.nan)
        for i, r in enumerate(rs):
            cust = db.session.get(User, r.customer_id)
            xy = coords(c, r.area) if r.area in AREAS.get(c, {}) else (cust.lat, cust.lng) if cust.lat else coords(c, None)
            req = dict(lat=xy[0], lng=xy[1], shift=r.shift, budget=r.budget or 0, hour=now.hour, dow=now.weekday(), city=c)
            bad = laid_off_ids(cust.id)
            repeat = set(db.session.scalars(select(Booking.worker_id).where(Booking.customer_id == cust.id, Booking.status == "completed")).all())
            X, _ = pair_rows(req, ws, facts, repeat)
            sc = score_pairs(X)
            if r.reason:
                asp = aspect_averages([w.id for w in ws])
                sc = 0.6 * sc + 0.4 * np.array([reason_fit(r.reason, w, facts, asp) for w in ws])
            for j, w in enumerate(ws):
                busy = db.session.execute(select(Booking.id).where(Booking.customer_id == cust.id, Booking.worker_id == w.id, Booking.status.in_(OPEN))).first()
                ok = w.id not in bad and not busy and (r.shift in ("", None, w.profile.shift) or w.profile.shift == "fullday")
                S[i, j] = sc[j] if ok else np.nan
        cap = np.array([max(1, 3 - facts[w.id]["load"]) for w in ws])            # a worker can take a few new requests, fewer when already busy
        # a worker with a held shift can only be given one request per shift, so cap at 1 for the pass
        cap = np.minimum(cap, 1)
        for i, j in assign(S, cap, floor).items():
            r, w = rs[i], ws[j]
            cust = db.session.get(User, r.customer_id)
            fair = int(w.profile.expected_salary)
            offer = r.budget or fair
            try:
                bid = sv.create_booking(cust, dict(worker_id=w.id, shift=r.shift, salary=offer))
            except sv.Conflict:
                continue
            r.status, r.worker_id, r.booking_id, r.score = "assigned", w.id, bid, int(round(S[i, j]))
            sv.notify(cust.id, f"We found a match: {w.name}. Your request has been sent.", f"#/bookings/{bid}")
            done += 1
    db.session.commit()
    return done
