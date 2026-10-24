"""From-scratch ML used by the product: LinearRegression(GD) -> fair salary, LogisticRegression(GD) -> chance a
worker accepts an offer, KNN -> ranked matches, K-Means -> worker segments. NumPy only; trains in <1s at start."""
import math
import numpy as np

SKILLS = ["maid", "cook", "cleaner", "babysitter", "driver"]
BASE = {"maid": 7000, "cook": 9000, "cleaner": 6500, "babysitter": 10000, "driver": 12500}
CITY_BUMP = {"Mumbai": 1.18, "Pune": 1.0, "Sangli": 0.82}
AREAS = {
    "Pune": {"Kothrud": (18.5074, 73.8077), "Baner": (18.5590, 73.7868), "Hinjewadi": (18.5912, 73.7389),
             "Wakad": (18.5987, 73.7607), "Viman Nagar": (18.5679, 73.9143), "Hadapsar": (18.5089, 73.9260),
             "Aundh": (18.5580, 73.8075), "Kharadi": (18.5515, 73.9400)},
    "Mumbai": {"Andheri": (19.1136, 72.8697), "Bandra": (19.0596, 72.8295), "Powai": (19.1176, 72.9060),
               "Borivali": (19.2307, 72.8567), "Thane": (19.2183, 72.9781)},
    "Sangli": {"Vishrambag": (16.8524, 74.5815), "Miraj": (16.8300, 74.6400), "Madhavnagar": (16.8700, 74.5600)},
}


def km(a, b):
    (la1, lo1), (la2, lo2) = a, b
    p = math.pi / 180
    x = math.sin((la2 - la1) * p / 2) ** 2 + math.cos(la1 * p) * math.cos(la2 * p) * math.sin((lo2 - lo1) * p / 2) ** 2
    return 12742 * math.asin(math.sqrt(x))


def coords(city, area):
    return AREAS.get(city, {}).get(area) or next(iter(AREAS.get(city, AREAS["Pune"]).values()))


def _onehot(skill):
    return [1.0 if skill == s else 0.0 for s in SKILLS]


def _feat(skill, exp, rating, city):
    return _onehot(skill) + [exp, rating, CITY_BUMP.get(city, 1.0)]


class LinearRegressionGD:
    def fit(self, X, y, lr=0.05, iters=1500):
        self.mu, self.sd = X.mean(0), X.std(0) + 1e-9
        Z = (X - self.mu) / self.sd
        self.ym = y.mean()
        self.w, self.b = np.zeros(Z.shape[1]), 0.0
        yc = (y - self.ym) / 1000
        for _ in range(iters):
            err = Z @ self.w + self.b - yc
            self.w -= lr * (Z.T @ err) / len(y)
            self.b -= lr * err.mean()
        return self

    def predict(self, X):
        return ((X - self.mu) / self.sd) @ self.w * 1000 + self.b * 1000 + self.ym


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
        skills = r.choice(SKILLS, n)
        cities = r.choice(list(CITY_BUMP), n, p=[.3, .5, .2])
        exp = r.integers(0, 16, n)
        rating = np.clip(r.normal(4.0, .5, n), 2.5, 5.0)
        X = np.array([_feat(s, e, q, c) for s, e, q, c in zip(skills, exp, rating, cities)])
        sal = np.array([BASE[s] * CITY_BUMP[c] + e * 280 + (q - 3.8) * 900 for s, c, e, q in zip(skills, cities, exp, rating)])
        sal += r.normal(0, 450, n)
        self.salary = LinearRegressionGD().fit(X, sal)
        resid = np.sqrt(np.mean((self.salary.predict(X) - sal) ** 2))
        self.rmse = float(resid)
        # acceptance: offered/expected ratio, rating, distance, queue length
        ratio = r.uniform(.6, 1.4, n)
        dist = r.uniform(0, 20, n)
        queue = r.integers(0, 10, n)
        rt = r.uniform(3, 5, n)
        z = 9 * (ratio - .95) - .06 * dist - .05 * queue + .3 * (rt - 4)
        y = (r.random(n) < 1 / (1 + np.exp(-z))).astype(float)
        self.accept = LogisticRegressionGD().fit(np.c_[ratio, dist, queue, rt], y)

    def fair_salary(self, skill, exp, rating, city):
        v = float(self.salary.predict(np.array([_feat(skill, exp, rating, city)]))[0])
        return int(round(max(4000, v) / 100) * 100)

    def accept_prob(self, offered, expected, dist_km, queue, rating):
        p = float(self.accept.proba(np.array([[offered / max(expected, 1), dist_km, queue, rating or 4.0]]))[0])
        return round(p, 2)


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
