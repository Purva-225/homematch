"""Regression algorithms written from scratch with NumPy (no scikit-learn at runtime).

Each class exists for a reason in the product (see salary_engine.py):
  Lasso                -> feature selection (drops variables that do not move pay)
  Ridge                -> stable coefficients when features are correlated (experience vs jobs_done)
  PolynomialRegression -> curved relationships (the experience curve)
  DecisionTree         -> readable rules ("why this price?")
  RandomForest         -> complex interactions + an honest price range (spread of the trees)
  GradientBoosting     -> the sharpest point estimate on complex patterns
  LinearRegressionGD   -> the old baseline, kept so the improvement can be measured
"""
import itertools
import numpy as np


# ------------------------------------------------------------------ metrics and helpers
def rmse(y, p):
    return float(np.sqrt(np.mean((np.asarray(y, float) - np.asarray(p, float)) ** 2)))


def mae(y, p):
    return float(np.mean(np.abs(np.asarray(y, float) - np.asarray(p, float))))


def r2(y, p):
    y, p = np.asarray(y, float), np.asarray(p, float)
    return float(1 - ((y - p) ** 2).sum() / max(((y - y.mean()) ** 2).sum(), 1e-12))


def kfold_indices(n, k, seed=0):
    perm = np.random.default_rng(seed).permutation(n)
    return [perm[i::k] for i in range(k)]


def cross_validate(make, X, y, k=5, seed=0, fit_kw=None):
    """Returns (mean fold RMSE, std of fold RMSEs, out-of-fold predictions)."""
    oof, scores = np.zeros(len(y)), []
    for te in kfold_indices(len(y), k, seed):
        tr = np.setdiff1d(np.arange(len(y)), te)
        m = make().fit(X[tr], y[tr], **(fit_kw or {}))
        oof[te] = m.predict(X[te])
        scores.append(rmse(y[te], oof[te]))
    return float(np.mean(scores)), float(np.std(scores)), oof


class Scaler:
    def fit(self, X):
        self.mu = X.mean(0)
        sd = X.std(0)
        self.sd = np.where(sd < 1e-12, 1.0, sd)
        return self

    def transform(self, X):
        return (X - self.mu) / self.sd


def _r(a, d=5):
    return np.round(np.asarray(a, float), d).tolist()


# ------------------------------------------------------------------ linear family
class LinearRegressionGD:
    """The original model: batch gradient descent on standardised features. Kept as the baseline."""

    def fit(self, X, y, lr=0.05, iters=1500):
        self.sc = Scaler().fit(X)
        Z = self.sc.transform(X)
        self.ym, self.ys = y.mean(), y.std() or 1.0
        yc = (y - self.ym) / self.ys
        self.w, self.b = np.zeros(Z.shape[1]), 0.0
        for _ in range(iters):
            err = Z @ self.w + self.b - yc
            self.w -= lr * (Z.T @ err) / len(y)
            self.b -= lr * err.mean()
        return self

    def predict(self, X):
        return (self.sc.transform(X) @ self.w + self.b) * self.ys + self.ym


class _Linear:
    """Shared plumbing: standardise X and y, solve in standard units, report coefficients in rupees per unit."""

    def _prep(self, X, y):
        self.sc = Scaler().fit(X)
        self.ym, self.ys = float(y.mean()), float(y.std()) or 1.0
        return self.sc.transform(X), (y - self.ym) / self.ys

    def _finish(self, wz):
        self.wz = wz
        self.coef_ = wz / self.sc.sd * self.ys
        self.intercept_ = float(self.ym - self.sc.mu @ self.coef_)
        return self

    def predict(self, X):
        return X @ self.coef_ + self.intercept_

    def to_dict(self):
        return {"coef": _r(self.coef_, 4), "intercept": round(self.intercept_, 3)}

    @classmethod
    def from_dict(cls, d):
        m = cls.__new__(cls)
        m.coef_, m.intercept_ = np.array(d["coef"]), d["intercept"]
        return m


class OLS(_Linear):
    """Ordinary least squares. Used only to show how unstable coefficients get when features are correlated."""

    def fit(self, X, y):
        Z, yz = self._prep(X, y)
        return self._finish(np.linalg.lstsq(Z, yz, rcond=None)[0])


class Ridge(_Linear):
    """L2 penalty: minimise ||y - Zw||^2 / n + lam * ||w||^2. Shrinks correlated coefficients together, so they stay stable."""

    def __init__(self, lam=0.1):
        self.lam = lam

    def fit(self, X, y):
        Z, yz = self._prep(X, y)
        n, p = Z.shape
        return self._finish(np.linalg.solve(Z.T @ Z / n + self.lam * np.eye(p), Z.T @ yz / n))


def _soft(v, t):
    return np.sign(v) * np.maximum(np.abs(v) - t, 0.0)


class Lasso(_Linear):
    """L1 penalty by coordinate descent: minimise ||y - Zw||^2 / (2n) + lam * ||w||_1. Useless features get exactly 0."""

    def __init__(self, lam=0.05, iters=300, tol=1e-7):
        self.lam, self.iters, self.tol = lam, iters, tol

    @staticmethod
    def lam_max(X, y):
        sc = Scaler().fit(X)
        Z, yz = sc.transform(X), (y - y.mean()) / (y.std() or 1.0)
        return float(np.abs(Z.T @ yz).max() / len(y))

    def fit(self, X, y, w0=None):
        Z, yz = self._prep(X, y)
        n, p = Z.shape
        w = np.zeros(p) if w0 is None else w0.copy()
        r = yz - Z @ w
        sq = (Z ** 2).sum(0) / n
        for _ in range(self.iters):
            biggest = 0.0
            for j in range(p):
                if sq[j] == 0:
                    continue
                rho = Z[:, j] @ r / n + w[j] * sq[j]
                new = _soft(rho, self.lam) / sq[j]
                d = new - w[j]
                if d != 0.0:
                    r -= Z[:, j] * d
                    w[j] = new
                    biggest = max(biggest, abs(d))
            if biggest < self.tol:
                break
        return self._finish(w)

    @classmethod
    def path(cls, X, y, lams):
        """Warm-started solutions from the largest lambda down: the 'coefficient path'."""
        w, out = None, []
        for lam in sorted(lams, reverse=True):
            m = cls(lam).fit(X, y, w0=w)
            w = m.wz
            out.append((lam, m))
        return out


def _poly_terms(p, degree):
    terms = [(j,) for j in range(p)]
    for d in range(2, degree + 1):
        terms += list(itertools.combinations_with_replacement(range(p), d))
    return terms


class PolynomialRegression:
    """Curved relationships: expand every feature and interaction up to `degree`, then fit with a Ridge penalty
    (a high-degree polynomial without a penalty over-fits badly)."""

    def __init__(self, degree=2, lam=0.01):
        self.degree, self.lam = degree, lam

    def _expand(self, Z):
        return np.column_stack([np.prod(Z[:, t], axis=1) for t in self.terms])

    def fit(self, X, y):
        self.sc = Scaler().fit(X)
        self.terms = _poly_terms(X.shape[1], self.degree)
        self.ridge = Ridge(self.lam).fit(self._expand(self.sc.transform(X)), y)
        return self

    def predict(self, X):
        return self.ridge.predict(self._expand(self.sc.transform(X)))

    def to_dict(self):
        return {"degree": self.degree, "lam": self.lam, "mu": _r(self.sc.mu, 6), "sd": _r(self.sc.sd, 6), "ridge": self.ridge.to_dict()}

    @classmethod
    def from_dict(cls, d, p):
        m = cls(d["degree"], d["lam"])
        m.sc = Scaler()
        m.sc.mu, m.sc.sd = np.array(d["mu"]), np.array(d["sd"])
        m.terms = _poly_terms(p, d["degree"])
        m.ridge = Ridge.from_dict(d["ridge"])
        return m


# ------------------------------------------------------------------ trees
class Binner:
    """Quantile bins (max 32 per feature) so that split search is one bincount per node, like LightGBM's histograms."""

    def fit(self, X, max_bins=32):
        self.edges = []
        for j in range(X.shape[1]):
            u = np.unique(X[:, j])
            if len(u) <= max_bins:
                e = (u[:-1] + u[1:]) / 2
            else:
                e = np.unique(np.quantile(X[:, j], np.linspace(0, 1, max_bins + 1)[1:-1]))
            self.edges.append(e)
        self.nb = max(len(e) + 1 for e in self.edges)
        return self

    def transform(self, X):
        return np.column_stack([np.searchsorted(self.edges[j], X[:, j], side="left") for j in range(X.shape[1])]).astype(np.int32)


class DecisionTree:
    """CART regression tree. Greedy splits that maximise variance reduction; leaves predict the mean."""

    def __init__(self, max_depth=5, min_leaf=10, max_features=None, seed=0):
        self.max_depth, self.min_leaf, self.max_features, self.seed = max_depth, min_leaf, max_features, seed

    def fit(self, X, y):
        self.binner = Binner().fit(X)
        return self._grow(self.binner.transform(X), np.asarray(y, float), None, None)

    def fit_binned(self, Xb, y, binner, idx=None, rng=None):
        self.binner = binner
        return self._grow(Xb, y, idx, rng)

    def _grow(self, Xb, y, idx, rng):
        n, p = Xb.shape
        rng = rng or np.random.default_rng(self.seed)
        B, edges = self.binner.nb, self.binner.edges
        k = p if not self.max_features else max(1, int(round(self.max_features * p)))
        feat, thr, left, right, val, cnt = [], [], [], [], [], []
        self.importance_ = np.zeros(p)
        offs_all = np.arange(p) * B

        def grow(ix, depth):
            node = len(val)
            val.append(float(y[ix].mean())), feat.append(-1), thr.append(0.0), left.append(-1), right.append(-1), cnt.append(len(ix))
            if depth >= self.max_depth or len(ix) < 2 * self.min_leaf:
                return node
            cols = np.arange(p) if k >= p else np.sort(rng.choice(p, k, replace=False))
            sub = Xb[ix][:, cols]
            yy = y[ix]
            flat = (sub + offs_all[: len(cols)]).ravel()
            size = len(cols) * B
            c = np.bincount(flat, minlength=size).reshape(len(cols), B)
            s = np.bincount(flat, weights=np.repeat(yy, len(cols)), minlength=size).reshape(len(cols), B)
            cl, sl = c.cumsum(1)[:, :-1], s.cumsum(1)[:, :-1]
            m, S = len(ix), yy.sum()
            cr, sr = m - cl, S - sl
            ok = (cl >= self.min_leaf) & (cr >= self.min_leaf)
            gain = np.where(ok, sl ** 2 / np.maximum(cl, 1) + sr ** 2 / np.maximum(cr, 1) - S ** 2 / m, -np.inf)
            best = int(np.argmax(gain))
            g = gain.flat[best]
            if not np.isfinite(g) or g <= 1e-9:
                return node
            fi, b = divmod(best, B - 1)
            f = int(cols[fi])
            if b >= len(edges[f]):
                return node
            feat[node], thr[node] = f, float(edges[f][b])
            self.importance_[f] += g
            go = Xb[ix, f] <= b
            left[node] = grow(ix[go], depth + 1)
            right[node] = grow(ix[~go], depth + 1)
            return node

        grow(np.arange(n) if idx is None else np.asarray(idx), 0)
        self.feat, self.thr = np.array(feat), np.array(thr)
        self.left, self.right, self.val, self.cnt = np.array(left), np.array(right), np.array(val), np.array(cnt)
        return self

    def _leaves(self, X):
        n = len(X)
        node = np.zeros(n, dtype=int)
        rows = np.arange(n)
        for _ in range(self.max_depth + 1):
            f = self.feat[node]
            leaf = f < 0
            if leaf.all():
                break
            go = X[rows, np.maximum(f, 0)] <= self.thr[node]
            node = np.where(leaf, node, np.where(go, self.left[node], self.right[node]))
        return node

    def predict(self, X):
        return self.val[self._leaves(np.asarray(X, float))]

    def path(self, x):
        """Rules followed by one row: [(feature, threshold, went_left)], leaf mean, leaf size."""
        node, steps = 0, []
        while self.feat[node] >= 0:
            f, t = int(self.feat[node]), float(self.thr[node])
            left = x[f] <= t
            steps.append((f, t, bool(left)))
            node = int(self.left[node] if left else self.right[node])
        return steps, float(self.val[node]), int(self.cnt[node])

    def leaves(self):
        """Every root-to-leaf rule: [(conditions, value, size)] for printing the whole tree as text."""
        out = []

        def walk(node, conds):
            if self.feat[node] < 0:
                out.append((conds, float(self.val[node]), int(self.cnt[node])))
                return
            f, t = int(self.feat[node]), float(self.thr[node])
            walk(int(self.left[node]), conds + [(f, t, True)])
            walk(int(self.right[node]), conds + [(f, t, False)])

        walk(0, [])
        return out

    def to_dict(self):
        return {"max_depth": self.max_depth, "feat": self.feat.tolist(), "thr": _r(self.thr, 5), "left": self.left.tolist(),
                "right": self.right.tolist(), "val": _r(self.val, 2), "cnt": self.cnt.tolist(), "imp": _r(self.importance_, 3)}

    @classmethod
    def from_dict(cls, d):
        t = cls(max_depth=d["max_depth"])
        t.feat, t.thr, t.left, t.right = np.array(d["feat"]), np.array(d["thr"]), np.array(d["left"]), np.array(d["right"])
        t.val, t.cnt, t.importance_ = np.array(d["val"]), np.array(d["cnt"]), np.array(d["imp"])
        return t


class RandomForest:
    """Bagging + random feature subsets. Averages many deep, decorrelated trees: captures interactions and the
    spread between trees tells us how unsure the model is for this particular worker."""

    def __init__(self, n_trees=80, max_depth=10, min_leaf=3, max_features=0.5, seed=0):
        self.n_trees, self.max_depth, self.min_leaf, self.max_features, self.seed = n_trees, max_depth, min_leaf, max_features, seed

    def fit(self, X, y):
        y = np.asarray(y, float)
        rng = np.random.default_rng(self.seed)
        self.binner = Binner().fit(X)
        Xb = self.binner.transform(X)
        n = len(y)
        self.trees, self.importance_ = [], np.zeros(X.shape[1])
        oob_sum, oob_cnt = np.zeros(n), np.zeros(n)
        for _ in range(self.n_trees):
            boot = rng.integers(0, n, n)
            t = DecisionTree(self.max_depth, self.min_leaf, self.max_features).fit_binned(Xb, y, self.binner, idx=boot, rng=rng)
            self.trees.append(t)
            out = np.setdiff1d(np.arange(n), boot)
            oob_sum[out] += t.predict(X[out])
            oob_cnt[out] += 1
            self.importance_ += t.importance_ / max(t.importance_.sum(), 1e-12)
        self.importance_ /= self.n_trees
        seen = oob_cnt > 0
        self.oob_pred_ = np.where(seen, oob_sum / np.maximum(oob_cnt, 1), y.mean())
        self.oob_rmse_ = rmse(y[seen], self.oob_pred_[seen])
        return self

    def predict_trees(self, X):
        return np.array([t.predict(X) for t in self.trees])

    def predict(self, X):
        return self.predict_trees(X).mean(0)

    def to_dict(self):
        return {"trees": [t.to_dict() for t in self.trees], "imp": _r(self.importance_, 5), "oob_rmse": round(self.oob_rmse_, 2)}

    @classmethod
    def from_dict(cls, d):
        m = cls(n_trees=len(d["trees"]))
        m.trees, m.importance_, m.oob_rmse_ = [DecisionTree.from_dict(t) for t in d["trees"]], np.array(d["imp"]), d["oob_rmse"]
        return m


class GradientBoosting:
    """Squared-loss boosting: start from the mean, then add small trees that each fix the previous mistakes
    (fit to the residuals, scaled by a learning rate). Early stopping picks how many trees to keep."""

    def __init__(self, n_trees=400, lr=0.08, max_depth=3, min_leaf=8, subsample=0.8, patience=25, seed=0):
        self.n_trees, self.lr, self.max_depth, self.min_leaf = n_trees, lr, max_depth, min_leaf
        self.subsample, self.patience, self.seed = subsample, patience, seed

    def fit(self, X, y, val=None):
        y = np.asarray(y, float)
        if val is None:                                      # carve out 15% for early stopping
            rng0 = np.random.default_rng(self.seed + 1)
            pick = rng0.permutation(len(y))
            cut = int(len(y) * 0.85)
            tr, va = pick[:cut], pick[cut:]
            Xv, yv = X[va], y[va]
            X, y = X[tr], y[tr]
        else:
            Xv, yv = val
        rng = np.random.default_rng(self.seed)
        self.binner = Binner().fit(X)
        Xb = self.binner.transform(X)
        self.init_ = float(y.mean())
        F, Fv = np.full(len(y), self.init_), np.full(len(yv), self.init_)
        self.trees, self.curve, best, best_i = [], [], np.inf, 0
        self.importance_ = np.zeros(X.shape[1])
        for i in range(1, self.n_trees + 1):
            sel = rng.choice(len(y), int(len(y) * self.subsample), replace=False) if self.subsample < 1 else None
            t = DecisionTree(self.max_depth, self.min_leaf).fit_binned(Xb, y - F, self.binner, idx=sel, rng=rng)
            self.trees.append(t)
            F += self.lr * t.predict(X)
            Fv += self.lr * t.predict(Xv)
            self.importance_ += t.importance_
            ev = rmse(yv, Fv)
            if i % 5 == 0 or i == 1:
                self.curve.append((i, rmse(y, F), ev))
            if ev < best - 1e-6:
                best, best_i = ev, i
            elif i - best_i >= self.patience:
                break
        self.trees = self.trees[:best_i]
        self.best_iter_, self.val_rmse_ = best_i, float(best)
        self.importance_ /= max(self.importance_.sum(), 1e-12)
        return self

    def predict(self, X):
        out = np.full(len(X), self.init_)
        for t in self.trees:
            out += self.lr * t.predict(X)
        return out

    def to_dict(self):
        return {"init": self.init_, "lr": self.lr, "trees": [t.to_dict() for t in self.trees], "imp": _r(self.importance_, 5),
                "best_iter": self.best_iter_, "val_rmse": round(self.val_rmse_, 2), "curve": [[i, round(a, 2), round(b, 2)] for i, a, b in self.curve]}

    @classmethod
    def from_dict(cls, d):
        m = cls(lr=d["lr"])
        m.init_, m.trees, m.importance_ = d["init"], [DecisionTree.from_dict(t) for t in d["trees"]], np.array(d["imp"])
        m.best_iter_, m.val_rmse_, m.curve = d["best_iter"], d["val_rmse"], [tuple(c) for c in d["curve"]]
        return m


def permutation_importance(model, X, y, repeats=3, seed=0):
    """How much does RMSE grow when one column is shuffled? Less biased than impurity importance."""
    rng, base = np.random.default_rng(seed), rmse(y, model.predict(X))
    out = np.zeros(X.shape[1])
    for j in range(X.shape[1]):
        for _ in range(repeats):
            Xp = X.copy()
            Xp[:, j] = rng.permutation(Xp[:, j])
            out[j] += rmse(y, model.predict(Xp)) - base
    return out / repeats
