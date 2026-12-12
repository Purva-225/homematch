"""From-scratch ML used by the product.
  Fair salary  -> salary_engine.py (Lasso selects features, Ridge explains drivers, Polynomial draws the experience curve,
                  Decision Tree gives the rules, Random Forest gives the range, Gradient Boosting gives the sharpest price)
  Accept chance -> LogisticRegression (gradient descent) here
  Matches      -> KNN ranking, Worker segments -> K-Means. NumPy only."""
import math
import numpy as np
from functools import lru_cache
from .salary_data import SKILLS, BASE, CITY_BUMP, AREAS, one_row
from .salary_engine import engine, INFO


def km(a, b):
    (la1, lo1), (la2, lo2) = a, b
    p = math.pi / 180
    x = math.sin((la2 - la1) * p / 2) ** 2 + math.cos(la1 * p) * math.cos(la2 * p) * math.sin((lo2 - lo1) * p / 2) ** 2
    return 12742 * math.asin(math.sqrt(x))


def coords(city, area):
    return AREAS.get(city, {}).get(area) or next(iter(AREAS.get(city, AREAS["Pune"]).values()))


class LogisticRegressionGD:
    def fit(self, X, y, lr=0.3, iters=1500):
        self.mu, self.sd = X.mean(0), X.std(0) + 1e-9
        Z = (X - self.mu) / self.sd
        self.w, self.b = np.zeros(Z.shape[1]), 0.0
        for _ in range(iters):
            p = 1 / (1 + np.exp(-(Z @ self.w + self.b)))
            self.w -= lr * (Z.T @ (p - y)) / len(y)
            self.b -= lr * (p - y).mean()
        return self

    def proba(self, X):
        return 1 / (1 + np.exp(-(((X - self.mu) / self.sd) @ self.w + self.b)))


class Models:
    def __init__(self, seed=7):
        r = np.random.default_rng(seed)
        n = 1500
        # acceptance: offered/expected ratio, rating, distance, queue length
        ratio = r.uniform(.6, 1.4, n)
        dist = r.uniform(0, 20, n)
        queue = r.integers(0, 10, n)
        rt = r.uniform(3, 5, n)
        z = 9 * (ratio - .95) - .06 * dist - .05 * queue + .3 * (rt - 4)
        y = (r.random(n) < 1 / (1 + np.exp(-z))).astype(float)
        self.accept = LogisticRegressionGD().fit(np.c_[ratio, dist, queue, rt], y)

    # ---- fair salary (six-model engine)
    @property
    def rmse(self):
        """Typical error of the headline price on workers the models never saw (rupees)."""
        rep = engine().report
        return next(b["test_rmse"] for b in rep["leaderboard"] if b["key"] == rep["champion"])

    def estimate(self, skill, exp, rating, city, area=None, jobs_done=None, verified=True, languages=2, bio_len=120, explain=True):
        return _estimate(skill, city, int(exp), round(float(rating), 2), area, None if jobs_done is None else int(jobs_done), bool(verified), int(languages), int(bio_len), explain)

    def fair_salary(self, skill, exp, rating, city, **kw):
        return self.estimate(skill, exp, rating, city, explain=False, **kw)["salary"]

    def fair_for_profile(self, p, user, rating=None):
        """Fair salary for a stored worker: uses everything we know about them."""
        langs = len([x for x in (p.languages or "").split(",") if x.strip()]) or 1
        return self.estimate(p.skill, p.experience or 0, rating if rating is not None else (p.rating or 4.0), user.city, area=getattr(user, "area", None),
                             jobs_done=p.jobs_done or 0, verified=(p.verified == "verified"), languages=langs, bio_len=len(p.bio or ""), explain=False)["salary"]

    def accept_prob(self, offered, expected, dist_km, queue, rating):
        p = float(self.accept.proba(np.array([[offered / max(expected, 1), dist_km, queue, rating or 4.0]]))[0])
        return round(p, 2)


@lru_cache(maxsize=4096)
def _estimate(skill, city, exp, rating, area, jobs, verified, languages, bio_len, explain):
    return engine().estimate(one_row(skill, city, exp, rating, area=area, jobs_done=jobs, verified=verified, languages=languages, bio_len=bio_len), explain=explain)


def knn_rank(workers, want_skill, cust_xy, budget, want_shift, k=None):
    """workers: list of dicts {skill, lat, lng, expected_salary, rating, experience, shift}. Returns (score, dist) sorted."""
    pool = [w for w in workers if w["skill"] == want_skill]
    out = []
    for w in pool:
        d = km(cust_xy, (w["lat"], w["lng"]))
        sal_gap = abs(w["expected_salary"] - budget) / max(budget, 1) if budget else 0
        shift_pen = 0 if want_shift in (None, "", w["shift"]) or w["shift"] == "fullday" else 0.5
        dist = math.sqrt((d / 10) ** 2 + (2 * sal_gap) ** 2 + ((5 - w["rating"]) / 2) ** 2
                         + ((10 - min(w["experience"], 10)) / 20) ** 2 + shift_pen ** 2)
        out.append((round(max(0, 100 - dist * 45)), round(d, 1), w))
    out.sort(key=lambda t: (-t[0], t[1], t[2]["id"]))
    return out[:k] if k else out


def kmeans_segments(rows, k=3, iters=30):
    """rows: [(salary, rating, experience)] -> labels list and names ordered by salary."""
    if len(rows) < k:
        return [0] * len(rows), ["Core"]
    X = np.array(rows, dtype=float)
    Z = (X - X.mean(0)) / (X.std(0) + 1e-9)
    C = Z[np.argsort(Z[:, 0])[np.linspace(0, len(Z) - 1, k).astype(int)]]
    for _ in range(iters):
        lab = np.argmin(((Z[:, None] - C[None]) ** 2).sum(2), 1)
        for j in range(k):
            if (lab == j).any():
                C[j] = Z[lab == j].mean(0)
    order = np.argsort([X[lab == j, 0].mean() if (lab == j).any() else 0 for j in range(k)])
    names = ["Budget", "Core", "Premium"][:k]
    remap = {int(j): i for i, j in enumerate(order)}
    return [remap[int(l)] for l in lab], names


_models = None


def models():
    global _models
    if _models is None:
        _models = Models()
    return _models
