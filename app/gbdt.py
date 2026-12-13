"""Tree-based classifiers and regressors, written from scratch with NumPy.

The five families used by the matching, pricing and fraud models:
  DecisionTree      one tree makes the prediction                              (regress.DecisionTree, wrapped below)
  RandomForest      many independent trees vote                                 (regress.RandomForest, wrapped below)
  GradientBoosting  trees built one after another on the previous errors       (GBClassifier below, GradientBoosting in regress.py)
  XGBoost           second-order (Newton) boosting with a regularised objective: leaf weight -G/(H+lambda), split gain
                    1/2[GL^2/(HL+l) + GR^2/(HR+l) - G^2/(H+l)] - gamma, min child weight, row/column subsampling,
                    level-wise growth.
  LightGBM          histogram boosting that grows the tree LEAF-WISE (always splits the leaf with the biggest gain, up to
                    num_leaves), builds only the smaller child's histogram and gets the sibling by subtraction, and can use
                    GOSS (keep all large-gradient rows, sample the rest).
All classifiers return probabilities from predict(); regressors return values.
"""
import numpy as np
from .regress import Binner, DecisionTree, GradientBoosting, RandomForest, _r, rmse


# ------------------------------------------------------------------ metrics
def sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -35, 35)))


def auc(y, p):
    """Probability that a random positive is scored above a random negative (rank statistic, ties averaged)."""
    y, p = np.asarray(y), np.asarray(p, float)
    order = np.argsort(p, kind="mergesort")
    ranks = np.empty(len(p))
    sp = p[order]
    i = 0
    while i < len(sp):
        j = i
        while j + 1 < len(sp) and sp[j + 1] == sp[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1
        i = j + 1
    pos = y == 1
    n1, n0 = pos.sum(), (~pos).sum()
    return float((ranks[pos].sum() - n1 * (n1 + 1) / 2) / max(n1 * n0, 1))


def average_precision(y, p):
    """Area under the precision-recall curve (what matters when positives are rare, like fraud)."""
    y = np.asarray(y)
    o = np.argsort(-np.asarray(p, float), kind="mergesort")
    tp = np.cumsum(y[o] == 1)
    prec = tp / np.arange(1, len(y) + 1)
    return float((prec * (y[o] == 1)).sum() / max((y == 1).sum(), 1))


def logloss(y, p):
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    y = np.asarray(y, float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def brier(y, p):
    return float(np.mean((np.asarray(p, float) - np.asarray(y, float)) ** 2))


def precision_recall(y, p, threshold):
    pred = np.asarray(p) >= threshold
    y = np.asarray(y) == 1
    tp = (pred & y).sum()
    return float(tp / max(pred.sum(), 1)), float(tp / max(y.sum(), 1))


# ------------------------------------------------------------------ classic trees as probability estimators
class TreeClassifier(DecisionTree):
    """One tree. A leaf's value is the share of positive cases that landed in it."""
    kind = "classifier"

    def predict(self, X):
        return np.clip(super().predict(X), 0.0, 1.0)


class ForestClassifier(RandomForest):
    """Average of many trees' probabilities (Breiman's probability forest)."""
    kind = "classifier"

    def predict(self, X):
        return np.clip(super().predict(X), 0.0, 1.0)


class GBClassifier(GradientBoosting):
    """Friedman's gradient boosting with log-loss: each tree fits the residual y - p, and each leaf then takes one Newton
    step  sum(residual) / sum(p(1-p))."""
    kind = "classifier"

    def fit(self, X, y, val=None):
        y = np.asarray(y, float)
        if val is None:
            pick = np.random.default_rng(self.seed + 1).permutation(len(y))
            cut = int(len(y) * 0.85)
            tr, va = pick[:cut], pick[cut:]
            Xv, yv, X, y = X[va], y[va], X[tr], y[tr]
        else:
            Xv, yv = val
        rng = np.random.default_rng(self.seed)
        self.binner = Binner().fit(X)
        Xb = self.binner.transform(X)
        pr = float(np.clip(y.mean(), 1e-4, 1 - 1e-4))
        self.init_ = float(np.log(pr / (1 - pr)))
        F, Fv = np.full(len(y), self.init_), np.full(len(yv), self.init_)
        self.trees, self.curve, best, best_i = [], [], np.inf, 0
        self.importance_ = np.zeros(X.shape[1])
        for i in range(1, self.n_trees + 1):
            p = sigmoid(F)
            sel = rng.choice(len(y), int(len(y) * self.subsample), replace=False) if self.subsample < 1 else None
            t = DecisionTree(self.max_depth, self.min_leaf).fit_binned(Xb, y - p, self.binner, idx=sel, rng=rng)
            leaf = t._leaves(X)
            num = np.bincount(leaf, weights=y - p, minlength=len(t.val))
            den = np.bincount(leaf, weights=p * (1 - p), minlength=len(t.val))
            t.val = np.where(den > 1e-9, num / np.maximum(den, 1e-9), 0.0)                    # Newton step per leaf
            t.val = np.clip(t.val, -6, 6)
            self.trees.append(t)
            F += self.lr * t.predict(X)
            Fv += self.lr * t.predict(Xv)
            self.importance_ += t.importance_
            ev = logloss(yv, sigmoid(Fv))
            if i % 5 == 0 or i == 1:
                self.curve.append((i, logloss(y, sigmoid(F)), ev))
            if ev < best - 1e-6:
                best, best_i = ev, i
            elif i - best_i >= self.patience:
                break
        self.trees = self.trees[:best_i]
        self.best_iter_, self.val_rmse_ = best_i, float(best)
        self.importance_ /= max(self.importance_.sum(), 1e-12)
        return self

    def predict_raw(self, X):
        out = np.full(len(X), self.init_)
        for t in self.trees:
            out += self.lr * t.predict(X)
        return out

    def predict(self, X):
        return sigmoid(self.predict_raw(X))


# ------------------------------------------------------------------ gradient / hessian trees (XGBoost and LightGBM engines)
class GHTree:
    """A tree grown from gradients g and hessians h with histograms.
    grow='level' -> XGBoost style: depth by depth up to max_depth.
    grow='leaf'  -> LightGBM style: repeatedly split the leaf with the best gain until num_leaves.
    Leaf weight = -G / (H + lam); split gain = 1/2 [GL^2/(HL+lam) + GR^2/(HR+lam) - G^2/(H+lam)] - gamma."""

    def __init__(self, grow="level", max_depth=6, num_leaves=31, lam=1.0, gamma=0.0, min_child_weight=1.0, min_data=1, colsample=1.0):
        self.grow, self.max_depth, self.num_leaves, self.lam, self.gamma = grow, max_depth, num_leaves, lam, gamma
        self.min_child_weight, self.min_data, self.colsample = min_child_weight, min_data, colsample

    def fit(self, Xb, g, h, binner, idx=None, rng=None, w=None):
        n, p = Xb.shape
        rng = rng or np.random.default_rng(0)
        B, edges, lam = binner.nb, binner.edges, self.lam
        cols = np.arange(p) if self.colsample >= 1 else np.sort(rng.choice(p, max(1, int(np.ceil(self.colsample * p))), replace=False))
        k = len(cols)
        offs = np.arange(k) * B
        gw = g if w is None else g * w
        hw = h if w is None else h * w
        feat, thr, left, right, val = [], [], [], [], []
        self.gain_by_feature = np.zeros(p)

        def new_node(G, H):
            feat.append(-1), thr.append(0.0), left.append(-1), right.append(-1), val.append(float(-G / (H + lam)))
            return len(val) - 1

        def hist(ix):
            flat = (Xb[ix][:, cols] + offs).ravel()
            size = k * B
            Gh = np.bincount(flat, weights=np.repeat(gw[ix], k), minlength=size).reshape(k, B)
            Hh = np.bincount(flat, weights=np.repeat(hw[ix], k), minlength=size).reshape(k, B)
            Ch = np.bincount(flat, minlength=size).reshape(k, B)
            return Gh, Hh, Ch

        def best_split(hs, G, H, m):
            Gh, Hh, Ch = hs
            GL, HL, CL = Gh.cumsum(1)[:, :-1], Hh.cumsum(1)[:, :-1], Ch.cumsum(1)[:, :-1]
            GR, HR, CR = G - GL, H - HL, m - CL
            ok = (HL >= self.min_child_weight) & (HR >= self.min_child_weight) & (CL >= self.min_data) & (CR >= self.min_data) & (CL > 0) & (CR > 0)
            gain = np.where(ok, 0.5 * (GL ** 2 / (HL + lam) + GR ** 2 / (HR + lam) - G ** 2 / (H + lam)) - self.gamma, -np.inf)
            b = int(np.argmax(gain))
            fi, bi = divmod(b, B - 1)
            return float(gain.flat[b]), fi, bi

        ix0 = np.arange(n) if idx is None else np.asarray(idx)
        hs0 = hist(ix0)
        G0, H0 = float(gw[ix0].sum()), float(hw[ix0].sum())
        root = new_node(G0, H0)
        # each open leaf: node id -> dict(ix, hs, G, H, depth, best)
        open_ = {root: dict(ix=ix0, hs=hs0, G=G0, H=H0, depth=0)}
        open_[root]["best"] = best_split(hs0, G0, H0, len(ix0)) if self._can_split(0, len(ix0)) else (-np.inf, 0, 0)
        leaves = 1

        def split(node, st):
            nonlocal leaves
            gain, fi, bi = st["best"]
            f = int(cols[fi])
            self.gain_by_feature[f] += gain
            feat[node], thr[node] = f, float(edges[f][bi])
            mask = Xb[st["ix"], f] <= bi
            lix, rix = st["ix"][mask], st["ix"][~mask]
            small_left = len(lix) <= len(rix)
            hs_small = hist(lix if small_left else rix)                                   # build only the smaller child...
            hs_big = tuple(a - b for a, b in zip(st["hs"], hs_small))                     # ...the sibling is parent minus child
            hl, hr = (hs_small, hs_big) if small_left else (hs_big, hs_small)
            out = []
            for ix_, hs_, side in ((lix, hl, "l"), (rix, hr, "r")):
                G, H = float(hs_[0][0].sum()), float(hs_[1][0].sum())
                nd = new_node(G, H)
                (left if side == "l" else right)[node] = nd
                d = st["depth"] + 1
                info = dict(ix=ix_, hs=hs_, G=G, H=H, depth=d)
                info["best"] = best_split(hs_, G, H, len(ix_)) if self._can_split(d, len(ix_)) else (-np.inf, 0, 0)
                out.append((nd, info))
            leaves += 1
            return out

        if self.grow == "leaf":
            while leaves < self.num_leaves and open_:
                node = max(open_, key=lambda q: open_[q]["best"][0])
                st = open_[node]
                if st["best"][0] <= 0:
                    break
                del open_[node]
                for nd, info in split(node, st):
                    open_[nd] = info
        else:
            queue = [root]
            while queue:
                node = queue.pop(0)
                st = open_.pop(node)
                if st["best"][0] <= 0:
                    continue
                for nd, info in split(node, st):
                    open_[nd] = info
                    queue.append(nd)
        self.feat, self.thr = np.array(feat), np.array(thr)
        self.left, self.right, self.val = np.array(left), np.array(right), np.array(val)
        self.depth = self._depth()
        return self

    def _can_split(self, depth, m):
        if m < 2 * max(self.min_data, 1):
            return False
        return not (self.max_depth is not None and self.max_depth > 0 and depth >= self.max_depth)

    def _depth(self):
        d, frontier = 0, [0]
        while frontier:
            frontier = [c for nd in frontier if self.feat[nd] >= 0 for c in (self.left[nd], self.right[nd])]
            d += 1 if frontier else 0
        return d

    def predict(self, X):
        n = len(X)
        node, rows = np.zeros(n, dtype=int), np.arange(n)
        for _ in range(self.depth + 1):
            f = self.feat[node]
            leaf = f < 0
            if leaf.all():
                break
            go = X[rows, np.maximum(f, 0)] <= self.thr[node]
            node = np.where(leaf, node, np.where(go, self.left[node], self.right[node]))
        return self.val[node]

    def contributions(self, X, out, scale):
        """Saabas attribution: every split moves the prediction from the parent's value to the child's value; credit that to the split feature."""
        n = len(X)
        node, rows = np.zeros(n, dtype=int), np.arange(n)
        out[:, -1] += scale * self.val[0]
        for _ in range(self.depth + 1):
            f = self.feat[node]
            inner = f >= 0
            if not inner.any():
                break
            go = X[rows, np.maximum(f, 0)] <= self.thr[node]
            child = np.where(go, self.left[node], self.right[node])
            r, ff = rows[inner], f[inner]
            np.add.at(out, (r, ff), scale * (self.val[child[inner]] - self.val[node[inner]]))
            node = np.where(inner, child, node)

    def to_dict(self):
        return {"feat": self.feat.tolist(), "thr": _r(self.thr, 5), "left": self.left.tolist(), "right": self.right.tolist(), "val": _r(self.val, 5), "depth": self.depth}

    @classmethod
    def from_dict(cls, d):
        t = cls()
        t.feat, t.thr, t.left, t.right, t.val, t.depth = (np.array(d["feat"]), np.array(d["thr"]), np.array(d["left"]), np.array(d["right"]), np.array(d["val"]), d["depth"])
        return t


class _Boosted:
    """Shared boosting loop. Subclasses decide how a tree is grown and how rows are sampled."""
    kind = "classifier"
    name = "boosted"

    def _objective(self, F, y):
        """gradient and hessian of the loss at the current raw score F."""
        if self.objective == "logistic":
            p = sigmoid(F)
            w = np.where(y == 1, self.scale_pos_weight, 1.0)
            return (p - y) * w, np.maximum(p * (1 - p), 1e-6) * w
        return F - y, np.ones_like(F)

    def _loss(self, y, F):
        return logloss(y, sigmoid(F)) if self.objective == "logistic" else rmse(y, F)

    def _prior(self, y):
        if self.objective == "logistic":
            pr = float(np.clip(y.mean(), 1e-4, 1 - 1e-4))
            return float(np.log(pr / (1 - pr)))
        return float(y.mean())

    def fit(self, X, y, val=None):
        y = np.asarray(y, float)
        if val is None:
            pick = np.random.default_rng(self.seed + 1).permutation(len(y))
            cut = int(len(y) * 0.85)
            tr, va = pick[:cut], pick[cut:]
            Xv, yv, X, y = X[va], y[va], X[tr], y[tr]
        else:
            Xv, yv = val
        rng = np.random.default_rng(self.seed)
        self.binner = Binner().fit(X, self.max_bins)
        Xb = self.binner.transform(X)
        self.init_ = self._prior(y)
        F, Fv = np.full(len(y), self.init_), np.full(len(yv), self.init_)
        self.trees, self.curve, best, best_i = [], [], np.inf, 0
        self.importance_ = np.zeros(X.shape[1])
        for i in range(1, self.n_trees + 1):
            g, h = self._objective(F, y)
            idx, w = self._rows(g, rng)
            t = self._tree().fit(Xb, g, h, self.binner, idx=idx, rng=rng, w=w)
            self.trees.append(t)
            F += self.lr * t.predict(X)
            Fv += self.lr * t.predict(Xv)
            self.importance_ += t.gain_by_feature
            ev = self._loss(yv, Fv)
            if i % 5 == 0 or i == 1:
                self.curve.append((i, self._loss(y, F), ev))
            if ev < best - 1e-7:
                best, best_i = ev, i
            elif i - best_i >= self.patience:
                break
        self.trees = self.trees[:best_i]
        self.best_iter_, self.val_loss_ = best_i, float(best)
        self.importance_ /= max(self.importance_.sum(), 1e-12)
        return self

    def predict_raw(self, X):
        out = np.full(len(X), self.init_)
        for t in self.trees:
            out += self.lr * t.predict(X)
        return out

    def predict(self, X):
        raw = self.predict_raw(X)
        return sigmoid(raw) if self.objective == "logistic" else raw

    def contributions(self, X):
        """(n, p+1): how much each feature pushed the raw score away from the base value (last column = base)."""
        X = np.asarray(X, float)
        out = np.zeros((len(X), X.shape[1] + 1))
        out[:, -1] = self.init_
        for t in self.trees:
            t.contributions(X, out, self.lr)
        return out

    def to_dict(self):
        return {"objective": self.objective, "lr": self.lr, "init": self.init_, "trees": [t.to_dict() for t in self.trees], "imp": _r(self.importance_, 5),
                "best_iter": self.best_iter_, "curve": [[i, round(a, 5), round(b, 5)] for i, a, b in self.curve]}

    @classmethod
    def from_dict(cls, d):
        m = cls(objective=d["objective"], lr=d["lr"])
        m.init_, m.trees, m.importance_ = d["init"], [GHTree.from_dict(t) for t in d["trees"]], np.array(d["imp"])
        m.best_iter_, m.curve = d["best_iter"], [tuple(c) for c in d["curve"]]
        return m


class XGBoost(_Boosted):
    """XGBoost's algorithm: Newton boosting, regularised leaf weights (lam) and split penalty (gamma), min_child_weight,
    row subsampling, column subsampling, level-wise trees, optional scale_pos_weight for rare positives."""
    name = "xgboost"

    def __init__(self, objective="logistic", n_trees=400, lr=0.1, max_depth=5, lam=1.0, gamma=0.0, min_child_weight=1.0, subsample=0.8, colsample=0.8,
                 scale_pos_weight=1.0, patience=20, max_bins=64, seed=0):
        self.objective, self.n_trees, self.lr, self.max_depth, self.lam, self.gamma = objective, n_trees, lr, max_depth, lam, gamma
        self.min_child_weight, self.subsample, self.colsample, self.scale_pos_weight = min_child_weight, subsample, colsample, scale_pos_weight
        self.patience, self.max_bins, self.seed = patience, max_bins, seed
        self.kind = "classifier" if objective == "logistic" else "regressor"

    def _tree(self):
        return GHTree("level", self.max_depth, lam=self.lam, gamma=self.gamma, min_child_weight=self.min_child_weight, colsample=self.colsample)

    def _rows(self, g, rng):
        if self.subsample >= 1:
            return None, None
        return np.sort(rng.choice(len(g), int(len(g) * self.subsample), replace=False)), None


class LightGBM(_Boosted):
    """LightGBM's algorithm: histogram bins, leaf-wise growth bounded by num_leaves, histogram subtraction, min_data_in_leaf,
    GOSS sampling (keep the top_rate rows with the largest gradients, sample other_rate of the rest and up-weight them)."""
    name = "lightgbm"

    def __init__(self, objective="logistic", n_trees=400, lr=0.1, num_leaves=24, max_depth=-1, min_data=20, lam=1.0, min_gain=0.0, feature_fraction=0.8,
                 goss=True, top_rate=0.2, other_rate=0.1, scale_pos_weight=1.0, patience=20, max_bins=64, seed=0):
        self.objective, self.n_trees, self.lr, self.num_leaves, self.max_depth, self.min_data = objective, n_trees, lr, num_leaves, max_depth, min_data
        self.lam, self.min_gain, self.feature_fraction, self.goss, self.top_rate, self.other_rate = lam, min_gain, feature_fraction, goss, top_rate, other_rate
        self.scale_pos_weight, self.patience, self.max_bins, self.seed = scale_pos_weight, patience, max_bins, seed
        self.kind = "classifier" if objective == "logistic" else "regressor"

    def _tree(self):
        return GHTree("leaf", self.max_depth, num_leaves=self.num_leaves, lam=self.lam, gamma=self.min_gain, min_child_weight=1e-3, min_data=self.min_data, colsample=self.feature_fraction)

    def _rows(self, g, rng):
        if not self.goss:
            return None, None
        n = len(g)
        a, b = int(n * self.top_rate), int(n * self.other_rate)
        order = np.argsort(-np.abs(g))
        top, rest = order[:a], order[a:]
        pick = rng.choice(rest, min(b, len(rest)), replace=False)
        w = np.ones(n)
        w[pick] = (1 - self.top_rate) / self.other_rate                                      # make up for the rows we skipped
        return np.concatenate([top, pick]), w
