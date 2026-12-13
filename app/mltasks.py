"""The four prediction tasks and the service that answers them.

  match   will this worker-request pair end in a completed job?          (classifier, then stacked)
  eta     how many minutes until the worker arrives?                     (regressor)
  surge   what fare multiplier balances this area right now?             (regressor)
  fraud   how risky is this booking or payment?                          (classifier, rare positives)

Training history is simulated from rules that mimic how a household-services market behaves, with the kind of dirt real
logs have (duplicates, blanks, impossible numbers). Once the app has logged real outcomes, `real=` rows are added to it.
"""
import numpy as np
from .gbdt import GBClassifier, auc, logloss, sigmoid
from .mlpipe import Workflow, load_artifact, save_artifact, evaluate

CITY_TIER = {"Mumbai": 3, "Delhi": 3, "Bengaluru": 3, "Pune": 2, "Hyderabad": 3, "Chennai": 2, "Kolhapur": 1, "Sangli": 1}


def _dirt(X, y, rng, ranges, names, miss=0.03, dup=0.02, bad=0.005, unlabeled=0.01):
    """Make clean simulated rows look like real logs, so step 2 has something to do."""
    X = X.copy()
    n, p = X.shape
    X[rng.random((n, p)) < miss] = np.nan
    cols = [j for j, k in enumerate(names) if k in ranges]
    for j in cols:
        m = rng.random(n) < bad
        lo, hi = ranges[names[j]]
        X[m, j] = np.where(rng.random(m.sum()) < 0.5, lo - abs(hi - lo) * 0.5, hi + abs(hi - lo) * 2)
    y = y.astype(float).copy()
    y[rng.random(n) < unlabeled] = np.nan
    d = rng.choice(n, int(n * dup), replace=False)
    return np.vstack([X, X[d]]), np.concatenate([y, y[d]])


def _rush(hour):
    return np.exp(-((hour - 8.5) ** 2) / 4.5) + np.exp(-((hour - 18.5) ** 2) / 6.0)


class Task:
    kind, protected, pos_weight, select_metric, threshold_rule = "classifier", (), False, "logloss", None
    rows = 12000


class Match(Task):
    name = "match"
    features = ["distance_km", "eta_min", "traffic", "same_society", "skill_fit", "shift_fit", "language_fit", "experience", "rating", "jobs_done", "verified",
                "cancel_rate", "load", "budget_ratio", "hour", "repeat_customer"]
    ranges = {"distance_km": (0, 60), "eta_min": (0, 240), "traffic": (0, 1), "same_society": (0, 1), "skill_fit": (0, 1), "shift_fit": (0, 1), "language_fit": (0, 1),
              "experience": (0, 50), "rating": (1, 5), "jobs_done": (0, 5000), "verified": (0, 1), "cancel_rate": (0, 1), "load": (0, 20), "budget_ratio": (0.2, 4),
              "hour": (0, 23), "repeat_customer": (0, 1)}
    protected = ("distance_km", "eta_min", "rating")
    select_metric = "logloss"

    def simulate(self, n, seed):
        r = np.random.default_rng(seed)
        hour = r.integers(5, 22, n).astype(float)
        dist = np.minimum(r.gamma(2.0, 2.2, n), 40)
        traffic = np.clip(0.15 + 0.6 * _rush(hour) + r.normal(0, 0.1, n), 0, 1)
        eta = 4 + dist * (2.5 + 5 * traffic) + r.normal(0, 3, n)
        same = ((dist < 0.8) & (r.random(n) < 0.7)).astype(float)
        skill = np.where(r.random(n) < 0.8, 1.0, r.uniform(0.3, 0.9, n))
        shift = np.where(r.random(n) < 0.75, 1.0, 0.0)
        lang = np.where(r.random(n) < 0.7, 1.0, r.choice([0.0, 0.5], n))
        exp = np.clip(r.gamma(2.2, 2.8, n), 0, 35)
        rating = np.clip(r.normal(4.15, 0.55, n), 1.5, 5)
        jobs = np.clip((exp * r.uniform(8, 40, n)).astype(int), 0, 3000).astype(float)
        ver = (r.random(n) < 0.6 + 0.04 * np.minimum(exp, 5)).astype(float)
        canc = np.clip(r.beta(1.4, 14, n) + 0.04 * (rating < 3.5), 0, 1)
        load = np.minimum(r.poisson(1.6, n), 12).astype(float)
        bud = np.clip(np.exp(r.normal(0, 0.28, n)), 0.45, 2.5)
        rep = (r.random(n) < 0.2).astype(float)
        z = (0.4 + 1.1 * (rating - 4) + 0.45 * np.log1p(exp) - 0.09 * dist - 0.018 * eta * (1 + traffic) + 0.7 * same + 2.2 * (skill - 0.8)
             + 1.1 * shift + 0.5 * lang + 0.5 * ver - 3.0 * canc - 0.22 * load + 1.3 * np.minimum(bud, 1.15) - 1.3 + 0.35 * rep
             + 0.9 * np.maximum(bud - 1.0, 0) * (rating > 4.3)                               # generous offers get better workers' attention
             - 1.0 * ((traffic > 0.55) & (dist > 6)) - 0.7 * ((load >= 4) & (eta > 40)))      # interactions: a single line cannot express these
        y = (r.random(n) < sigmoid(z)).astype(float)
        X = np.column_stack([dist, eta, traffic, same, skill, shift, lang, exp, rating, jobs, ver, canc, load, bud, hour, rep])
        return _dirt(X, y, r, self.ranges, self.features)


class Eta(Task):
    name, kind, select_metric = "eta", "regressor", "rmse"
    features = ["distance_km", "hour", "dow", "traffic", "city_tier", "rain", "worker_speed", "stairs_wait"]
    ranges = {"distance_km": (0, 80), "hour": (0, 23), "dow": (0, 6), "traffic": (0, 1), "city_tier": (1, 3), "rain": (0, 1), "worker_speed": (0.4, 2.0), "stairs_wait": (0, 15)}
    protected = ("distance_km",)
    rows = 9000

    def simulate(self, n, seed):
        r = np.random.default_rng(seed)
        hour = r.integers(5, 22, n).astype(float)
        dow = r.integers(0, 7, n).astype(float)
        dist = np.minimum(r.gamma(2.0, 2.4, n), 50)
        tier = r.choice([1.0, 2.0, 3.0], n, p=[.3, .3, .4])
        rain = (r.random(n) < 0.12).astype(float)
        speed = np.clip(r.normal(1.0, 0.2, n), 0.5, 1.8)
        wait = np.clip(r.gamma(2, 1.5, n), 0, 14)
        traffic = np.clip(0.1 + 0.55 * _rush(hour) * (dow < 5) + 0.12 * tier / 3 + 0.18 * rain + r.normal(0, 0.07, n), 0, 1)
        kmh = 28 * speed / (1 + 2.2 * traffic ** 2 + 0.25 * rain)
        eta = 3 + 60 * dist / np.maximum(kmh, 4) + wait + r.normal(0, 2.2, n) + (traffic > 0.7) * 0.4 * dist
        X = np.column_stack([dist, hour, dow, traffic, tier, rain, speed, wait])
        return _dirt(X, eta, r, self.ranges, self.features, unlabeled=0.005)


class Surge(Task):
    name, kind, select_metric = "surge", "regressor", "rmse"
    features = ["demand", "supply", "hour", "dow", "area_heat", "trend", "distance_km", "scarcity", "festival", "rain"]
    ranges = {"demand": (0, 2000), "supply": (0, 2000), "hour": (0, 23), "dow": (0, 6), "area_heat": (0, 1), "trend": (-1, 1), "distance_km": (0, 80),
              "scarcity": (0, 1), "festival": (0, 1), "rain": (0, 1)}
    protected = ("demand", "supply")
    rows = 9000

    def simulate(self, n, seed):
        r = np.random.default_rng(seed)
        supply = np.maximum(r.gamma(3, 6, n), 1)
        calm = r.random(n) < 0.7
        hour = r.integers(5, 22, n).astype(float)
        dow = r.integers(0, 7, n).astype(float)
        heat = r.beta(2, 3, n)
        trend = np.clip(r.normal(0, 0.35, n), -1, 1)
        fest = (r.random(n) < 0.05).astype(float)
        rain = (r.random(n) < 0.12).astype(float)
        base = supply * np.where(calm, r.uniform(0.4, 1.0, n), r.uniform(1.1, 6, n))
        demand = np.maximum(base * (1 + 0.5 * _rush(hour) + 0.5 * heat + 0.35 * np.maximum(trend, 0) + 0.8 * fest + 0.25 * rain), 0).round()
        dist = np.minimum(r.gamma(2, 2.5, n), 50)
        scar = r.beta(2, 4, n)
        ratio = demand / supply
        m = (1 + 0.55 * np.maximum(np.log(ratio + 1e-9) / np.log(2), 0) ** 0.85 * np.minimum(1, ratio) ** 0 * (ratio > 1)
             + 0.12 * _rush(hour) * (ratio > 0.8) + 0.18 * heat * (ratio > 0.9) + 0.1 * np.maximum(trend, 0) + 0.15 * scar * (ratio > 1) + 0.02 * np.minimum(dist, 15) / 3
             + 0.2 * fest + 0.06 * rain - 0.05 * (ratio < 0.5))
        m = np.clip(m + r.normal(0, 0.03, n), 0.9, 2.5)
        X = np.column_stack([demand, supply, hour, dow, heat, trend, dist, scar, fest, rain])
        return _dirt(X, m, r, self.ranges, self.features, unlabeled=0.005)


def _best_f1(y, p):
    ts = np.linspace(0.05, 0.95, 91)
    best = (0, 0.5)
    for t in ts:
        pr = p >= t
        tp = (pr & (y == 1)).sum()
        f = 2 * tp / max(pr.sum() + (y == 1).sum(), 1)
        best = max(best, (f, t))
    return float(best[1])


class Fraud(Task):
    name = "fraud"
    features = ["amount_ratio", "account_age_days", "bookings_24h", "cancels_7d", "failed_payments_7d", "hour", "worker_age_days", "worker_rating", "worker_verified",
                "past_flags", "payment_new", "city_change", "bookings_per_worker"]
    ranges = {"amount_ratio": (0.05, 12), "account_age_days": (0, 4000), "bookings_24h": (0, 60), "cancels_7d": (0, 60), "failed_payments_7d": (0, 40), "hour": (0, 23),
              "worker_age_days": (0, 4000), "worker_rating": (0, 5), "worker_verified": (0, 1), "past_flags": (0, 20), "payment_new": (0, 1), "city_change": (0, 1),
              "bookings_per_worker": (0, 60)}
    protected = ("amount_ratio", "past_flags")
    select_metric = "pr_auc"
    pos_weight = True
    threshold_rule = staticmethod(_best_f1)
    rows = 24000

    def simulate(self, n, seed):
        r = np.random.default_rng(seed)
        amt = np.clip(np.exp(r.normal(0, 0.22, n)), 0.3, 6)
        age = np.minimum(r.gamma(1.5, 160, n), 3500)
        b24 = np.minimum(r.poisson(0.35, n), 30).astype(float)
        canc = np.minimum(r.poisson(0.5, n), 30).astype(float)
        fail = np.minimum(r.poisson(0.15, n), 20).astype(float)
        hour = r.integers(0, 24, n).astype(float)
        wage = np.minimum(r.gamma(1.6, 220, n), 3500)
        wrate = np.clip(r.normal(4.1, 0.6, n), 1, 5)
        wver = (r.random(n) < 0.65).astype(float)
        flags = np.minimum(r.poisson(0.12, n), 10).astype(float)
        newpay = (r.random(n) < 0.12).astype(float)
        cch = (r.random(n) < 0.05).astype(float)
        bpw = np.minimum(r.poisson(1.0, n), 20).astype(float)
        z = (-4.7 + 1.0 * (np.abs(np.log(amt)) > 0.75) + 0.6 * np.abs(np.log(amt)) + 0.9 * (age < 14) + 0.18 * b24 ** 1.2 + 0.28 * canc + 0.7 * fail
             + 0.8 * ((hour <= 4) | (hour == 23)) + 0.9 * (wage < 20) + 0.5 * (wver == 0) - 0.5 * (wrate - 4) + 0.9 * flags + 0.9 * newpay * (age < 30)
             + 0.8 * cch + 0.2 * bpw + 1.4 * ((b24 >= 3) & (age < 30)) + 1.2 * ((amt > 1.6) & (newpay == 1)))
        z = -6.5 + 1.9 * (z + 4.7)                                                          # real fraud leaves sharper traces than honest noise
        y = (r.random(n) < sigmoid(z)).astype(float)
        X = np.column_stack([amt, age, b24, canc, fail, hour, wage, wrate, wver, flags, newpay, cch, bpw])
        return _dirt(X, y, r, self.ranges, self.features, unlabeled=0.003)


TASKS = {t.name: t() for t in (Match, Eta, Surge, Fraud)}


# ------------------------------------------------------------------ training
def stack(wf, log=print):
    """Combine the five models' answers with one more boosted-tree model (stacking). It learns from the validation rows,
    which no base model was fitted on, and is scored on the test rows, which nobody touched."""
    tr, va, te = wf.splits
    lg = lambda p: np.log(np.clip(p, 1e-4, 1 - 1e-4) / (1 - np.clip(p, 1e-4, 1 - 1e-4)))
    keys = list(wf.models)
    Z = lambda s: np.column_stack([lg(wf.models[k].predict(wf.Xs[s])) for k in keys])
    Zv, Zt = Z(va), Z(te)
    half = len(Zv) // 2
    st = GBClassifier(n_trees=120, lr=0.05, max_depth=2, min_leaf=40, seed=wf.seed)
    st.fit(Zv[:half], wf.yc[va][:half], val=(Zv[half:], wf.yc[va][half:]))
    ps = st.predict(Zt)
    pc = wf.models[wf.champion].predict(wf.Xs[te])
    y = wf.yc[te]
    res = {"stack": evaluate("classifier", y, ps, wf.thr), "champion": evaluate("classifier", y, pc, wf.thr)}
    use = logloss(y, ps) < logloss(y, pc)
    log(f"    stacked GBDT  logloss {res['stack']['logloss']} vs best single {res['champion']['logloss']}  -> {'use stack' if use else 'keep single'}")
    return st, keys, use, res


def train_task(name, quick=False, seed=7, log=print):
    t = TASKS[name]
    wf = Workflow(t, n=3000 if quick else None, seed=seed, tune=not quick, log=log).run()
    extra = {}
    if t.kind == "classifier":
        st, keys, use, res = stack(wf, log)
        extra = {"stack": {"model": st.to_dict(), "inputs": keys, "use": bool(use), "scores": res}}
        wf.report["stage_stack"] = res
    size = save_artifact(name, wf.artifact(extra))
    log(f"  deployed {name}.json ({size // 1024} KB), champion {wf.champion}")
    return wf


# ------------------------------------------------------------------ serving
class Service:
    """Loads a deployed task and answers for live rows (dicts keyed by feature name)."""

    def __init__(self, name):
        from .mlpipe import Preprocessor
        self.name = name
        self.task = TASKS[name]
        self.blob, self.models = load_artifact(name)
        self.pre = Preprocessor.from_dict(self.blob["preprocessor"])
        self.keep = self.blob["keep"]
        self.champion = self.blob["champion"]
        self.threshold = self.blob["threshold"]
        s = self.blob.get("stack")
        self.stacker = GBClassifier.from_dict(s["model"]) if s and s["use"] else None
        self.stack_inputs = s["inputs"] if s else None

    def matrix(self, rows):
        f = self.task.features
        X = np.array([[np.nan if r.get(k) is None else float(r[k]) for k in f] for r in rows], float).reshape(len(rows), len(f))
        return self.pre.transform(X)[:, self.keep]

    def predict(self, rows, model=None):
        Xs = self.matrix(rows)
        if model is None and self.stacker is not None:
            lg = lambda p: np.log(np.clip(p, 1e-4, 1 - 1e-4) / (1 - np.clip(p, 1e-4, 1 - 1e-4)))
            Z = np.column_stack([lg(self.models[k].predict(Xs)) for k in self.stack_inputs])
            return self.stacker.predict(Z)
        return self.models[model or self.champion].predict(Xs)

    def predict_matrix(self, X, model=None):
        """Same as predict, for rows already built as an array in task.features order."""
        Xs = self.pre.transform(np.asarray(X, float))[:, self.keep]
        if model is None and self.stacker is not None:
            lg = lambda p: np.log(np.clip(p, 1e-4, 1 - 1e-4) / (1 - np.clip(p, 1e-4, 1 - 1e-4)))
            Z = np.column_stack([lg(self.models[k].predict(Xs)) for k in self.stack_inputs])
            return self.stacker.predict(Z)
        return self.models[model or self.champion].predict(Xs)

    def reasons(self, row):
        """Per-feature contribution (log-odds or units) from the champion boosted model, for human-readable reasons."""
        m = next((self.models[k] for k in (self.champion, "xgb", "lgbm") if hasattr(self.models[k], "contributions")), None)
        if m is None:
            return []
        c = m.contributions(self.matrix([row]))[0]
        names = [self.task.features[j] for j in self.keep]
        return sorted(zip(names, c[:-1]), key=lambda t: -abs(t[1]))


def train_all(quick=False, log=print):
    return {n: train_task(n, quick=quick, log=log) for n in TASKS}
