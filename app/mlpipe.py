"""The seven-step ML workflow, shared by every model in the product (matching, arrival time, pricing, fraud).

  1 collect      historical rows: simulated history plus real logged outcomes once they exist
  2 preprocess   remove duplicates and impossible values, fill gaps, tame outliers (and remember how, for serving)
  3 select       drop constant, duplicated and useless features
  4 train        Decision Tree, Random Forest, Gradient Boosting, XGBoost, LightGBM, each tuned on a validation split
  5 evaluate     metrics on data nobody trained or tuned on
  6 deploy       one JSON file per task, loaded by the app (see mltasks.py)
  7 predict      the app builds the same features for a live request and asks the file's models

Every stage writes what it did into a report, so a run can be audited.
"""
import json
import time
from pathlib import Path
import numpy as np
from .gbdt import (ForestClassifier, GBClassifier, LightGBM, TreeClassifier, XGBoost, auc, average_precision, brier, logloss, precision_recall)
from .regress import DecisionTree, GradientBoosting, RandomForest, mae, permutation_importance, r2, rmse

ARTIFACT_DIR = Path(__file__).with_name("ml_artifacts")
NAMES = {"dt": "Decision Tree", "rf": "Random Forest", "gb": "Gradient Boosting", "xgb": "XGBoost", "lgbm": "LightGBM"}
ORDER = ["dt", "rf", "gb", "xgb", "lgbm"]
LOADERS = {
    "classifier": {"dt": TreeClassifier.from_dict, "rf": ForestClassifier.from_dict, "gb": GBClassifier.from_dict, "xgb": XGBoost.from_dict, "lgbm": LightGBM.from_dict},
    "regressor": {"dt": DecisionTree.from_dict, "rf": RandomForest.from_dict, "gb": GradientBoosting.from_dict, "xgb": XGBoost.from_dict, "lgbm": LightGBM.from_dict},
}


def make_model(kind, key, p, seed=0, pos_weight=1.0):
    if kind == "classifier":
        return {"dt": lambda: TreeClassifier(**p), "rf": lambda: ForestClassifier(**p, seed=seed), "gb": lambda: GBClassifier(**p, seed=seed),
                "xgb": lambda: XGBoost("logistic", **p, scale_pos_weight=pos_weight, seed=seed),
                "lgbm": lambda: LightGBM("logistic", **p, scale_pos_weight=pos_weight, seed=seed)}[key]()
    return {"dt": lambda: DecisionTree(**p), "rf": lambda: RandomForest(**p, seed=seed), "gb": lambda: GradientBoosting(**p, seed=seed),
            "xgb": lambda: XGBoost("squared", **p, seed=seed), "lgbm": lambda: LightGBM("squared", **p, seed=seed)}[key]()


# small search grids: enough to tune, cheap enough to re-run
GRIDS = {
    "dt": [dict(max_depth=d, min_leaf=m) for d in (5, 7, 9) for m in (20, 60)],
    "rf": [dict(n_trees=40, max_depth=d, min_leaf=m, max_features=0.6) for d in (8, 11) for m in (10,)],
    "gb": [dict(n_trees=250, lr=0.1, max_depth=d, min_leaf=30) for d in (3, 4)],
    "xgb": [dict(n_trees=300, lr=0.1, max_depth=d, lam=l, min_child_weight=3.0) for d in (4, 6) for l in (1.0, 8.0)],
    "lgbm": [dict(n_trees=300, lr=0.1, num_leaves=n, min_data=30) for n in (15, 31)],
}


# ------------------------------------------------------------------ step 2: preprocess
class Preprocessor:
    """Learns from training data how to repair a row, and repairs live rows the same way."""

    def fit(self, X, names, ranges):
        self.names, self.ranges = list(names), {k: list(v) for k, v in ranges.items()}
        Xv = self._invalid_to_nan(X)
        self.median = np.nanmedian(Xv, axis=0)
        self.lo = np.nanpercentile(Xv, 0.5, axis=0)
        self.hi = np.nanpercentile(Xv, 99.5, axis=0)
        return self

    def _invalid_to_nan(self, X):
        X = np.array(X, float)
        for j, n in enumerate(self.names):
            if n in self.ranges:
                lo, hi = self.ranges[n]
                X[(X[:, j] < lo) | (X[:, j] > hi), j] = np.nan
        return X

    def transform(self, X):
        X = self._invalid_to_nan(X)
        X = np.where(np.isnan(X), self.median, X)
        return np.clip(X, self.lo, self.hi)

    def to_dict(self):
        return {"names": self.names, "ranges": self.ranges, "median": self.median.tolist(), "lo": self.lo.tolist(), "hi": self.hi.tolist()}

    @classmethod
    def from_dict(cls, d):
        p = cls()
        p.names, p.ranges = d["names"], d["ranges"]
        p.median, p.lo, p.hi = np.array(d["median"]), np.array(d["lo"]), np.array(d["hi"])
        return p


def clean(X, y, names, ranges):
    """Remove duplicate rows and rows without a usable label. Returns (X, y, report)."""
    X, y = np.array(X, float), np.array(y, float)
    n0 = len(y)
    keep = ~np.isnan(y)
    X, y = X[keep], y[keep]
    rep = {"rows_in": n0, "rows_without_label": int((~keep).sum())}
    key = np.column_stack([np.nan_to_num(X, nan=-9.99e9), y])
    _, first = np.unique(key, axis=0, return_index=True)
    first.sort()
    rep["duplicates_removed"] = int(len(y) - len(first))
    X, y = X[first], y[first]
    bad = 0
    for j, n in enumerate(names):
        if n in ranges:
            lo, hi = ranges[n]
            bad += int(((X[:, j] < lo) | (X[:, j] > hi)).sum())
    rep["impossible_values_fixed"] = bad
    rep["missing_values_filled"] = int(np.isnan(X).sum())
    rep["rows_out"] = int(len(y))
    return X, y, rep


# ------------------------------------------------------------------ step 3: feature selection
def select_features(X, y, names, kind, protected=(), seed=0, min_share=0.004):
    """Drop (a) constant columns, (b) one of any pair correlated above 0.97, (c) columns a quick forest finds useless."""
    p = X.shape[1]
    drop = {}
    for j in range(p):
        if X[:, j].std() < 1e-12 and names[j] not in protected:
            drop[j] = "constant"
    live = [j for j in range(p) if j not in drop]
    for a in range(len(live)):
        for b in range(a + 1, len(live)):
            i, j = live[a], live[b]
            if i in drop or j in drop:
                continue
            if abs(np.corrcoef(X[:, i], X[:, j])[0, 1]) > 0.97 and names[j] not in protected:
                drop[j] = f"duplicates {names[i]}"
    live = [j for j in range(p) if j not in drop]
    cut = int(len(y) * 0.7)
    rf = (ForestClassifier if kind == "classifier" else RandomForest)(n_trees=25, max_depth=7, min_leaf=20, max_features=0.6, seed=seed).fit(X[:cut][:, live], y[:cut])
    imp = permutation_importance(rf, X[cut:][:, live], y[cut:], repeats=2, seed=seed)
    share = np.maximum(imp, 0) / max(np.maximum(imp, 0).sum(), 1e-12)
    for k, j in enumerate(live):
        if share[k] < min_share and names[j] not in protected:
            drop[j] = f"adds nothing ({share[k] * 100:.2f}% importance)"
    keep = [j for j in range(p) if j not in drop]
    return keep, {names[j]: why for j, why in drop.items()}, {names[live[k]]: round(float(share[k]), 4) for k in range(len(live))}


# ------------------------------------------------------------------ step 5: evaluate
def evaluate(kind, y, p, threshold=0.5):
    if kind == "classifier":
        pr, rc = precision_recall(y, p, threshold)
        return dict(auc=round(auc(y, p), 4), pr_auc=round(average_precision(y, p), 4), logloss=round(logloss(y, p), 4), brier=round(brier(y, p), 4),
                    precision=round(pr, 3), recall=round(rc, 3), threshold=threshold)
    return dict(rmse=round(rmse(y, p), 4), mae=round(mae(y, p), 4), r2=round(r2(y, p), 4))


def calibration(y, p, bins=10):
    """Predicted chance versus what really happened, by band: the check that '80%' really means about 80%."""
    edges = np.quantile(p, np.linspace(0, 1, bins + 1))
    out = []
    for a, b in zip(edges[:-1], edges[1:]):
        m = (p >= a) & (p <= b) if b == edges[-1] else (p >= a) & (p < b)
        if m.sum():
            out.append(dict(predicted=round(float(p[m].mean()), 3), actual=round(float(y[m].mean()), 3), n=int(m.sum())))
    return out


def _score(kind, metric, y, p):
    if metric == "pr_auc":
        return -average_precision(y, p)                   # lower is better everywhere
    return logloss(y, p) if kind == "classifier" else rmse(y, p)


# ------------------------------------------------------------------ the workflow
class Workflow:
    def __init__(self, task, n=None, seed=7, tune=True, log=print, real=None):
        self.task, self.seed, self.tune, self.log, self.real = task, seed, tune, log, real
        self.n = n or task.rows
        self.report = {"task": task.name, "kind": task.kind, "stages": {}}

    def stage(self, key, info):
        self.report["stages"][key] = info
        self.log(f"  [{key}] " + ", ".join(f"{k}={v}" for k, v in info.items() if not isinstance(v, (dict, list)))[:200])

    def run(self):
        t, kind, names = self.task, self.task.kind, self.task.features
        t0 = time.time()
        self.log(f"{t.name}: {kind}")
        # 1 collect
        Xraw, y = t.simulate(self.n, self.seed)
        n_real = 0
        if self.real is not None and len(self.real[1]) >= 200:
            Xraw, y, n_real = np.vstack([Xraw, self.real[0]]), np.concatenate([y, self.real[1]]), len(self.real[1])
        self.stage("collect", dict(rows=len(y), simulated=len(y) - n_real, real_logged=n_real, positives=round(float(np.nanmean(y)), 4) if kind == "classifier" else None))
        # 2 preprocess
        Xc, yc, rep = clean(Xraw, y, names, t.ranges)
        order = np.random.default_rng(self.seed).permutation(len(yc))
        Xc, yc = Xc[order], yc[order]
        n = len(yc)
        n_te, n_va = int(n * 0.2), int(n * 0.15)
        te, va, tr = slice(0, n_te), slice(n_te, n_te + n_va), slice(n_te + n_va, n)
        pre = Preprocessor().fit(Xc[tr], names, t.ranges)                      # learned on training rows only
        Xp = pre.transform(Xc)
        rep.update(winsorised_to="0.5th-99.5th percentile", train=n - n_te - n_va, validation=n_va, test=n_te)
        self.stage("preprocess", rep)
        # 3 select
        keep, dropped, shares = select_features(Xp[tr], yc[tr], names, kind, t.protected, self.seed)
        sel_names = [names[j] for j in keep]
        Xs = Xp[:, keep]
        self.stage("select", dict(kept=len(keep), dropped=len(dropped), dropped_features=dropped, importance=shares))
        # 4 train
        pw = 1.0
        if kind == "classifier" and t.pos_weight:
            pw = float((1 - yc[tr].mean()) / max(yc[tr].mean(), 1e-6)) ** 0.5
        models, params, val_score, fit_s = {}, {}, {}, {}
        for key in ORDER:
            grid = GRIDS[key] if self.tune else GRIDS[key][-1:]
            best = None
            tt = time.time()
            for g in grid:
                m = make_model(kind, key, g, self.seed, pw)
                m.fit(Xs[tr], yc[tr], **({"val": (Xs[va], yc[va])} if key in ("gb", "xgb", "lgbm") else {}))
                s = _score(kind, t.select_metric, yc[va], m.predict(Xs[va]))
                if best is None or s < best[0]:
                    best = (s, g, m)
            val_score[key], params[key], models[key] = best[0], best[1], best[2]
            fit_s[key] = round(time.time() - tt, 1)
            self.log(f"    {NAMES[key]:18s} validation {t.select_metric}: {abs(best[0]):.4f}   {best[1]}   {fit_s[key]}s")
        champion = min(ORDER, key=lambda k: val_score[k])
        self.stage("train", dict(champion=champion, tuned=self.tune, seconds=round(time.time() - t0, 1)))
        # 5 evaluate (untouched test rows)
        board = []
        thr = 0.5
        if kind == "classifier" and t.threshold_rule:
            thr = t.threshold_rule(yc[va], models[champion].predict(Xs[va]))
        for key in ORDER:
            pt = models[key].predict(Xs[te])
            board.append(dict(key=key, name=NAMES[key], params=params[key], fit_s=fit_s[key], validation=round(abs(val_score[key]), 4), **evaluate(kind, yc[te], pt, thr)))
        pc = models[champion].predict(Xs[te])
        info = dict(champion=champion, leaderboard=board)
        if kind == "classifier":
            info["calibration"] = calibration(yc[te], pc)
        self.stage("evaluate", info)
        self.report["thresholds"] = {"champion_threshold": round(float(thr), 4)}
        self.thr, self.pre, self.keep, self.sel_names = thr, pre, keep, sel_names
        self.models, self.champion, self.params = models, champion, params
        self.Xs, self.yc, self.splits = Xs, yc, (tr, va, te)
        self.report["seconds"] = round(time.time() - t0, 1)
        return self

    def artifact(self, extra=None):
        d = dict(schema=1, task=self.task.name, kind=self.task.kind, features=self.task.features, selected=self.sel_names, keep=list(map(int, self.keep)),
                 preprocessor=self.pre.to_dict(), champion=self.champion, threshold=self.thr,
                 models={k: m.to_dict() for k, m in self.models.items()}, report=self.report)
        if extra:
            d.update(extra)
        return d


def save_artifact(name, blob):
    ARTIFACT_DIR.mkdir(exist_ok=True)
    path = ARTIFACT_DIR / f"{name}.json"
    path.write_text(json.dumps(blob, separators=(",", ":")))
    return path.stat().st_size


def load_artifact(name):
    blob = json.loads((ARTIFACT_DIR / f"{name}.json").read_text())
    loaders = LOADERS[blob["kind"]]
    models = {k: loaders[k](d) for k, d in blob["models"].items()}
    return blob, models
