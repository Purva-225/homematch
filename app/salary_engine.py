"""Fair-salary engine: six regression algorithms, each with a job to do.

  1. Lasso      -> runs FIRST and decides which variables matter (feature selection). The rest are dropped.
  2. Ridge      -> stable ₹-per-unit "price drivers" even though features are correlated.
  3. Polynomial -> the curved experience / rating relationship ("salary path").
  4. Tree       -> a small set of readable rules: "why this price?".
  5. Forest     -> interactions + the price RANGE (how much the trees disagree about this worker).
  6. Boosting   -> sharpest point estimate on complex patterns.
The champion (lowest cross-validated error) gives the headline price; all six are shown for transparency.
Trained offline with `flask --app wsgi train-models`; the result is a JSON file loaded in milliseconds.
"""
import json
import os
import time
from pathlib import Path
import numpy as np
from . import salary_data as D
from .regress import (GradientBoosting, Lasso, LinearRegressionGD, OLS, PolynomialRegression, RandomForest, Ridge, DecisionTree,
                      cross_validate, kfold_indices, mae, permutation_importance, r2, rmse)

SCHEMA = 3
ARTIFACT = Path(__file__).with_name("ml_artifacts") / "salary_engine.json"

INFO = {
    "linear": dict(name="Linear Regression (old)", job="Baseline", short="The model we had before. Straight-line effects only."),
    "lasso": dict(name="Lasso Regression", job="Feature selection", short="Shrinks useless features to exactly zero, so we keep only what moves pay."),
    "ridge": dict(name="Ridge Regression", job="Stable price drivers", short="Keeps coefficients stable when features are correlated (experience vs jobs done)."),
    "poly": dict(name="Polynomial Regression", job="Curved relationships", short="Captures the experience curve: big gains early, smaller gains later."),
    "tree": dict(name="Decision Tree", job="Readable rules", short="If-then rules that explain why a worker gets this price."),
    "forest": dict(name="Random Forest", job="Interactions and price range", short="Many trees vote; their disagreement gives an honest price range."),
    "boost": dict(name="Gradient Boosting", job="Complex patterns", short="Small trees that fix each other's mistakes: the sharpest estimate."),
}
ORDER = ["linear", "lasso", "ridge", "poly", "tree", "forest", "boost"]
CANDIDATES = ["ridge", "lasso", "poly", "tree", "forest", "boost"]          # eligible for champion (linear is the baseline)
DEFAULTS = dict(ridge=dict(lam=0.01), poly=dict(degree=2, lam=0.01), tree=dict(max_depth=6, min_leaf=10),
                forest=dict(n_trees=80, max_depth=10, min_leaf=3, max_features=0.5), boost=dict(max_depth=3, lr=0.08, n_trees=800))


def _ms(t0):
    return int((time.time() - t0) * 1000)


def _gd_to_linear(m):
    coef = m.w / m.sc.sd * m.ys
    return {"coef": np.round(coef, 4).tolist(), "intercept": round(float(m.ym + m.b * m.ys - m.sc.mu @ coef), 3)}


class SalaryEngine:
    # ------------------------------------------------------------------ training
    @classmethod
    def train(cls, n=4000, seed=7, tune=True, log=print):
        t_all = time.time()
        rows, y = D.make_rows(n, seed)
        X = D.design(rows)
        perm = np.random.default_rng(seed).permutation(n)
        n_te, n_ca = int(n * 0.2), int(n * 0.1)
        te, ca, tr = perm[:n_te], perm[n_te:n_te + n_ca], perm[n_te + n_ca:]
        Xtr, ytr, Xte, yte, Xca, yca = X[tr], y[tr], X[te], y[te], X[ca], y[ca]
        sub = lambda ix: {k: np.asarray(v)[ix] for k, v in rows.items()}
        floor = rmse(yte, D.true_for(sub(te)))
        rep = {"meta": {"rows": n, "train": len(tr), "calibration": len(ca), "test": len(te), "seed": seed, "tuned": tune,
                        "data": "Simulated worker pay generated from a known pricing rule (no real pay data yet).",
                        "error_floor": round(floor, 1), "y_mean": round(float(y.mean())), "y_std": round(float(y.std()))}}
        K, models, cv, params, fit_ms = 5, {}, {}, {}, {}

        # ---- baseline: the old linear model on every column
        t0 = time.time()
        make = lambda: LinearRegressionGD()
        cv["linear"] = cross_validate(make, Xtr, ytr, K, seed)[:2]
        base = LinearRegressionGD().fit(Xtr, ytr)
        models["linear"], fit_ms["linear"] = base, _ms(t0)
        log(f"baseline linear: cv {cv['linear'][0]:.0f}")

        # ---- 1. Lasso: which variables matter?
        t0 = time.time()
        lmax = Lasso.lam_max(Xtr, ytr)
        lams = lmax * np.logspace(0, -3.2, 28)
        fold_err = np.zeros((K, len(lams)))
        for fi, tef in enumerate(kfold_indices(len(ytr), K, seed)):
            trf = np.setdiff1d(np.arange(len(ytr)), tef)
            for li, (_, m) in enumerate(Lasso.path(Xtr[trf], ytr[trf], lams)):          # lams is already largest-first
                fold_err[fi, li] = rmse(ytr[tef], m.predict(Xtr[tef]))
        mean_e, se = fold_err.mean(0), fold_err.std(0) / np.sqrt(K)
        best_min = int(np.argmin(mean_e))
        best = int(np.where(mean_e <= mean_e[best_min] + se[best_min])[0][0])     # 1-SE rule: the sparsest model that is still as good as the best
        lam_sel = float(lams[best])
        lasso = Lasso(lam_sel).fit(Xtr, ytr)
        path = {lam: m for lam, m in Lasso.path(Xtr, ytr, lams)}
        kept_cols = np.abs(lasso.coef_) > 1e-9
        kept_vars = [v for v in D.VARIABLES if any(kept_cols[i] for i, c in enumerate(D.COLUMNS) if D.VAR_OF[c] == v)]
        keep = np.array([i for i, c in enumerate(D.COLUMNS) if D.VAR_OF[c] in kept_vars])
        cv["lasso"] = (float(mean_e[best]), float(fold_err[:, best].std()))
        models["lasso"], fit_ms["lasso"], params["lasso"] = lasso, _ms(t0), {"lambda": round(lam_sel, 5)}
        log(f"lasso: kept {kept_vars}  lambda={lam_sel:.4f}")
        Xs, Xtes, Xcas = Xtr[:, keep], Xte[:, keep], Xca[:, keep]
        cols_s = [D.COLUMNS[i] for i in keep]

        def pick(name, grid, make_fn, XX, simplest_first=False):
            """grid search by 5-fold CV (when tune), returns (best params, cv mean, cv std).
            simplest_first: prune - take the first (simplest) setting within one standard error of the best."""
            if not tune:
                return DEFAULTS[name], None, None
            res = [(p_, *cross_validate(lambda: make_fn(p_), XX, ytr, K, seed)[:2]) for p_ in grid]
            top = min(res, key=lambda r_: r_[1])
            if simplest_first:
                top = next(r_ for r_ in res if r_[1] <= top[1] + top[2] / np.sqrt(K))
            return top

        # ---- 2. Ridge on the selected variables
        t0 = time.time()
        p_, a, b = pick("ridge", [dict(lam=l) for l in (1e-4, 1e-3, 1e-2, 3e-2, 0.1, 0.3, 1.0)], lambda p: Ridge(**p), Xs)
        params["ridge"] = p_
        cv["ridge"] = (a, b) if a is not None else cross_validate(lambda: Ridge(**p_), Xs, ytr, K, seed)[:2]
        models["ridge"], fit_ms["ridge"] = Ridge(**p_).fit(Xs, ytr), _ms(t0)

        # ---- 3. Polynomial
        t0 = time.time()
        grid = [dict(degree=d, lam=l) for d in (1, 2, 3) for l in (1e-3, 1e-2, 1e-1, 1.0)]
        p_, a, b = pick("poly", grid, lambda p: PolynomialRegression(**p), Xs)
        params["poly"] = p_
        cv["poly"] = (a, b) if a is not None else cross_validate(lambda: PolynomialRegression(**p_), Xs, ytr, K, seed)[:2]
        models["poly"], fit_ms["poly"] = PolynomialRegression(**p_).fit(Xs, ytr), _ms(t0)
        log(f"poly: {p_}")

        # ---- 4. Decision tree
        t0 = time.time()
        grid = [dict(max_depth=d, min_leaf=m) for d in (3, 4, 5, 6) for m in (20,)]
        p_, a, b = pick("tree", grid, lambda p: DecisionTree(**p), Xs, simplest_first=True)
        params["tree"] = p_
        cv["tree"] = (a, b) if a is not None else cross_validate(lambda: DecisionTree(**p_), Xs, ytr, K, seed)[:2]
        models["tree"], fit_ms["tree"] = DecisionTree(**p_).fit(Xs, ytr), _ms(t0)
        log(f"tree: {p_}")

        # ---- 5. Random forest
        t0 = time.time()
        p_ = DEFAULTS["forest"]
        cv["forest"] = cross_validate(lambda: RandomForest(**p_, seed=seed), Xs, ytr, K, seed)[:2]
        forest = RandomForest(**p_, seed=seed).fit(Xs, ytr)
        models["forest"], fit_ms["forest"], params["forest"] = forest, _ms(t0), p_
        log(f"forest: cv {cv['forest'][0]:.0f} oob {forest.oob_rmse_:.0f}")

        # ---- 6. Gradient boosting
        t0 = time.time()
        grid = [dict(max_depth=d, lr=0.08, n_trees=800) for d in (2, 3, 4)]
        p_, a, b = pick("boost", grid, lambda p: GradientBoosting(**p, seed=seed), Xs)
        params["boost"] = p_
        cv["boost"] = (a, b) if a is not None else cross_validate(lambda: GradientBoosting(**p_, seed=seed), Xs, ytr, K, seed)[:2]
        gb = GradientBoosting(**p_, seed=seed).fit(Xs, ytr)
        models["boost"], fit_ms["boost"] = gb, _ms(t0)
        log(f"boost: {p_} best_iter {gb.best_iter_} cv {cv['boost'][0]:.0f}")

        eng = cls()
        eng.models, eng.keep, eng.kept_vars = models, keep, kept_vars
        eng.champion = min(CANDIDATES, key=lambda k: cv[k][0])

        # ---- leaderboard on the untouched test set
        pred_te = eng._predict_matrix(Xte)
        board = []
        for k in ORDER:
            board.append(dict(key=k, name=INFO[k]["name"], job=INFO[k]["job"], short=INFO[k]["short"], cv_rmse=round(cv[k][0], 1), cv_std=round(cv[k][1], 1),
                              test_rmse=round(rmse(yte, pred_te[k]), 1), test_mae=round(mae(yte, pred_te[k]), 1), test_r2=round(r2(yte, pred_te[k]), 4),
                              fit_ms=fit_ms[k], params=params.get(k, {})))
        rep["leaderboard"], rep["champion"] = board, eng.champion
        rep["improvement"] = {"over": "linear", "rmse_before": board[0]["test_rmse"], "rmse_after": next(b for b in board if b["key"] == eng.champion)["test_rmse"]}
        rep["improvement"]["pct"] = round(100 * (1 - rep["improvement"]["rmse_after"] / rep["improvement"]["rmse_before"]), 1)

        # ---- range: Random-Forest disagreement, scaled so that 90% of calibration workers fall inside
        sig = lambda XX: forest.predict_trees(XX[:, keep]).std(0)
        s_ca = sig(Xca)
        eng.sig_floor = float(0.3 * np.median(s_ca))
        pc = eng._predict_matrix(Xca)[eng.champion]
        eng.scale = float(np.quantile(np.abs(yca - pc) / np.maximum(s_ca, eng.sig_floor), 0.90))
        s_te = sig(Xte)
        half = eng.scale * np.maximum(s_te, eng.sig_floor)
        pt = pred_te[eng.champion]
        rep["forest"] = dict(n_trees=forest.n_trees, oob_rmse=round(forest.oob_rmse_, 1), scale=round(eng.scale, 2),
                             coverage=round(float(np.mean(np.abs(yte - pt) <= half)), 3), avg_width=round(float(2 * half.mean())),
                             importance=_importance(permutation_importance(forest, Xtes, yte), cols_s))

        # ---- Lasso evidence
        coefs = lasso.coef_
        rep["lasso"] = dict(lam=round(lam_sel, 5), lam_max=round(lmax, 4), rule="1-standard-error rule: the simplest model within one standard error of the best",
                            coefs=[dict(feature=c, var=D.VAR_OF[c], coef=round(float(coefs[i]), 1), kept=bool(abs(coefs[i]) > 1e-9)) for i, c in enumerate(D.COLUMNS)],
                            variables=[dict(var=v, label=D.LABEL[v], kept=v in kept_vars) for v in D.VARIABLES],
                            path=[dict(lam=round(float(l), 5), nonzero=int((np.abs(m.coef_) > 1e-9).sum()), coef=[round(float(c), 1) for c in m.coef_]) for l, m in sorted(path.items(), reverse=True)],
                            cv_curve=[dict(lam=round(float(l), 5), rmse=round(float(e), 1)) for l, e in zip(lams, mean_e)],
                            gb_all=None, gb_selected=None)
        if tune:
            gb_all = GradientBoosting(**params["boost"], seed=seed).fit(Xtr, ytr)
            rep["lasso"]["gb_all"] = round(rmse(yte, gb_all.predict(Xte)), 1)
            rep["lasso"]["gb_selected"] = board[-1]["test_rmse"]
        rep["selected"] = dict(variables=kept_vars, dropped=[v for v in D.VARIABLES if v not in kept_vars], columns=cols_s)

        # ---- Ridge evidence: a young platform has few workers and correlated features. Fit again and again on 300 random workers.
        rr = np.random.default_rng(seed + 5)
        B, m_small = (80 if tune else 15), 300
        draws = [rr.choice(len(ytr), m_small, replace=False) for _ in range(B)]
        ols_fits = [OLS().fit(Xtr[ix], ytr[ix]) for ix in draws]
        co_ols = np.array([o.coef_ for o in ols_fits])
        e_ols = float(np.mean([rmse(yte, o.predict(Xte)) for o in ols_fits]))
        ci, cj = D.COLUMNS.index("experience"), D.COLUMNS.index("jobs_done")
        trade = []
        for lam_b in (0.003, 0.01, 0.03, 0.1, 0.3):
            fits = [Ridge(lam_b).fit(Xtr[ix], ytr[ix]) for ix in draws]
            cf = np.array([f.coef_ for f in fits])
            trade.append(dict(lam=lam_b, exp_std=round(float(cf[:, ci].std()), 1), jobs_std=round(float(cf[:, cj].std()), 2),
                              rmse=round(float(np.mean([rmse(yte, f.predict(Xte)) for f in fits])), 1), coef=cf))
        ok = [t for t in trade if t["rmse"] <= e_ols * 1.01]               # strongest shrinkage that costs at most 1% accuracy
        pick_t = ok[-1] if ok else trade[0]
        co_rdg = pick_t.pop("coef")
        for t in trade:
            t.pop("coef", None)
        lam_boot = pick_t["lam"]
        ridge = models["ridge"]
        rep["ridge"] = dict(lam=params["ridge"]["lam"], boot_lam=lam_boot, sample=m_small, boot=B, corr_exp_jobs=round(float(np.corrcoef(Xtr[:, ci], Xtr[:, cj])[0, 1]), 3),
                            vif_experience=round(float(_vif(Xtr, ci)), 1), vif_jobs=round(float(_vif(Xtr, cj)), 1),
                            small_sample_rmse=dict(ols=round(e_ols, 1), ridge=pick_t["rmse"]), tradeoff=trade,
                            stability=[dict(feature=c, label=D.LABEL.get(c, c), ols_std=round(float(co_ols[:, i].std()), 2), ridge_std=round(float(co_rdg[:, i].std()), 2),
                                            ols_mean=round(float(co_ols[:, i].mean()), 2), ridge_mean=round(float(co_rdg[:, i].mean()), 2))
                                       for i, c in enumerate(D.COLUMNS) if c in ("experience", "jobs_done", "rating", "verified", "locality")],
                            drivers=_drivers(ridge, cols_s))

        # ---- Polynomial evidence: the experience curve
        xs = list(range(0, 16))
        probe = D.one_row("cook", "Pune", 0, 4.2, area="Kothrud")
        curve = {"x": xs, "truth": [], "linear": [], "poly": [], "boost": []}
        for e in xs:
            rw = D.one_row("cook", "Pune", e, 4.2, area="Kothrud")
            Xe = D.design(rw)
            curve["truth"].append(int(D.true_for(rw)[0]))
            curve["linear"].append(int(models["linear"].predict(Xe)[0]))
            curve["poly"].append(int(models["poly"].predict(Xe[:, keep])[0]))
            curve["boost"].append(int(models["boost"].predict(Xe[:, keep])[0]))
        rep["poly"] = dict(degree=params["poly"]["degree"], lam=params["poly"]["lam"], terms=len(models["poly"].terms), curve=curve, example="cook, Pune, Kothrud, rating 4.2",
                           rmse_linear_part=next(b for b in board if b["key"] == "ridge")["test_rmse"], rmse_poly=next(b for b in board if b["key"] == "poly")["test_rmse"])

        # ---- Tree evidence: the rules
        tree = models["tree"]
        rep["tree"] = dict(depth=tree.max_depth, leaves=len(tree.leaves()), min_leaf=params["tree"]["min_leaf"],
                           importance=_importance(tree.importance_ / max(tree.importance_.sum(), 1e-12), cols_s),
                           rules=[dict(text=_rule_text(c, cols_s), value=int(round(v, -1)), n=cnt) for c, v, cnt in sorted(tree.leaves(), key=lambda t: -t[2])[:8]])

        # ---- Boosting evidence: learning curve
        rep["boost"] = dict(n_trees=len(gb.trees), best_iter=gb.best_iter_, lr=gb.lr, depth=gb.max_depth, curve=[dict(n=i, train=round(a, 1), val=round(b, 1)) for i, a, b in gb.curve],
                            importance=_importance(gb.importance_, cols_s))
        rep["train_seconds"] = round(time.time() - t_all, 1)
        eng.report = rep
        eng.columns_selected = cols_s
        return eng

    # ------------------------------------------------------------------ prediction
    def _predict_matrix(self, X):
        Xs = X[:, self.keep]
        m = self.models
        return {"linear": m["linear"].predict(X), "lasso": m["lasso"].predict(X), "ridge": m["ridge"].predict(Xs), "poly": m["poly"].predict(Xs),
                "tree": m["tree"].predict(Xs), "forest": m["forest"].predict(Xs), "boost": m["boost"].predict(Xs)}

    def predict_rows(self, rows):
        return self._predict_matrix(D.design(rows))

    def estimate(self, rows, explain=True):
        """rows = one worker (see salary_data.one_row). Returns the headline price, range, all six opinions and the tree's reasons."""
        X = D.design(rows)
        by = {k: float(v[0]) for k, v in self._predict_matrix(X).items()}
        pt = by[self.champion]
        sg = float(self.models["forest"].predict_trees(X[:, self.keep]).std(0)[0])
        half = self.scale * max(sg, self.sig_floor)
        rnd = lambda v: int(round(v / 100.0) * 100)
        out = dict(salary=max(4000, rnd(pt)), low=max(3000, rnd(pt - half)), high=rnd(pt + half), model=self.champion, model_name=INFO[self.champion]["name"],
                   by_model={k: max(3000, rnd(v)) for k, v in by.items()}, spread=int(round(sg)))
        if explain:
            out["why"] = self.why(X)
        return out

    def why(self, X):
        Xs = X[:, self.keep][0]
        steps, val, n = self.models["tree"].path(Xs)
        cols = self.columns_selected
        return dict(steps=_merge([(cols[f], t, left) for f, t, left in steps]), value=int(round(val, -2)), n=n)

    def fair_salary(self, rows):
        return self.estimate(rows, explain=False)["salary"]

    def path_curve(self, skill, city, rating, area=None, verified=True, upto=15):
        xs = list(range(0, upto + 1))
        out = []
        for e in xs:
            est = self.estimate(D.one_row(skill, city, e, rating, area=area, verified=verified), explain=False)
            out.append(dict(experience=e, salary=est["salary"], low=est["low"], high=est["high"], poly=est["by_model"]["poly"]))
        return out

    # ------------------------------------------------------------------ save / load
    def save(self, path=ARTIFACT):
        m = self.models
        blob = dict(schema=SCHEMA, keep=self.keep.tolist(), kept_vars=self.kept_vars, champion=self.champion, scale=self.scale, sig_floor=self.sig_floor,
                    report=self.report, models=dict(linear=_gd_to_linear(m["linear"]), lasso=m["lasso"].to_dict(), ridge=m["ridge"].to_dict(), poly=m["poly"].to_dict(),
                                                    tree=m["tree"].to_dict(), forest=m["forest"].to_dict(), boost=m["boost"].to_dict()))
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(blob, separators=(",", ":")))
        return Path(path).stat().st_size

    @classmethod
    def load(cls, path=ARTIFACT):
        blob = json.loads(Path(path).read_text())
        if blob.get("schema") != SCHEMA:
            raise ValueError("model file is from another version")
        from .regress import _Linear
        e = cls()
        e.keep, e.kept_vars, e.champion = np.array(blob["keep"]), blob["kept_vars"], blob["champion"]
        e.scale, e.sig_floor, e.report = blob["scale"], blob["sig_floor"], blob["report"]
        e.columns_selected = [D.COLUMNS[i] for i in e.keep]
        md = blob["models"]
        e.models = dict(linear=_Linear.from_dict(md["linear"]), lasso=Lasso.from_dict(md["lasso"]), ridge=Ridge.from_dict(md["ridge"]),
                        poly=PolynomialRegression.from_dict(md["poly"], len(e.keep)), tree=DecisionTree.from_dict(md["tree"]),
                        forest=RandomForest.from_dict(md["forest"]), boost=GradientBoosting.from_dict(md["boost"]))
        return e


# ------------------------------------------------------------------ report helpers
def _vif(X, j):
    others = np.delete(X, j, axis=1)
    m = OLS().fit(others, X[:, j])
    return 1.0 / max(1e-6, 1 - r2(X[:, j], m.predict(others)))


def _importance(vals, cols):
    """column importances -> importance per variable (one-hot columns are summed), as percentages, largest first."""
    tot = {}
    for v, c in zip(np.maximum(vals, 0), cols):
        tot[D.VAR_OF[c]] = tot.get(D.VAR_OF[c], 0.0) + float(v)
    s = sum(tot.values()) or 1.0
    return sorted([dict(var=k, label=D.LABEL[k], pct=round(100 * v / s, 1)) for k, v in tot.items()], key=lambda d: -d["pct"])


def _drivers(ridge, cols):
    """Ridge coefficients in plain rupees: what one unit of each variable is worth, holding the rest fixed."""
    c = dict(zip(cols, ridge.coef_))
    out = []
    if "experience" in c:
        out.append(dict(label="Each extra year of experience", value=round(c["experience"]), unit="₹ / month"))
    if "rating" in c:
        out.append(dict(label="Each +0.5 rating", value=round(c["rating"] * 0.5), unit="₹ / month"))
    if "verified" in c:
        out.append(dict(label="ID verified", value=round(c["verified"]), unit="₹ / month"))
    if "locality" in c:
        out.append(dict(label="Each locality tier up", value=round(c["locality"]), unit="₹ / month"))
    if all(f"city_{x}" in c for x in D.CITIES):
        for x in ("Mumbai", "Sangli"):
            out.append(dict(label=f"{x} vs Pune", value=round(c[f"city_{x}"] - c["city_Pune"]), unit="₹ / month"))
    if all(f"skill_{x}" in c for x in D.SKILLS):
        for x in D.SKILLS:
            if x != "maid":
                out.append(dict(label=f"{x.capitalize()} vs maid", value=round(c[f"skill_{x}"] - c["skill_maid"]), unit="₹ / month"))
    return out


def _cond_text(col, thr, left):
    """One split in words (used for single steps)."""
    return _merge([(col, thr, left)])[0]


def _merge(conds):
    """Turn [(column, threshold, went_left)] into short sentences: one-hot chains become 'skill is cook or babysitter',
    repeated bounds on a number become one range."""
    groups, order = {}, []
    for col, thr, left in conds:
        var = D.VAR_OF[col]
        if var not in groups:
            groups[var], order = dict(inc=None, exc=[], lo=None, hi=None, tier_cols=col), order + [var]
        g = groups[var]
        if col.startswith(("skill_", "city_")):
            val = col.split("_", 1)[1]
            if left:
                g["exc"].append(val)
            else:
                g["inc"] = val
        elif left:
            g["hi"] = thr if g["hi"] is None else min(g["hi"], thr)
        else:
            g["lo"] = thr if g["lo"] is None else max(g["lo"], thr)
    out = []
    for var in order:
        g = groups[var]
        if var in ("skill", "city"):
            allv = D.SKILLS if var == "skill" else D.CITIES
            if g["inc"]:
                out.append(f"{var} is {g['inc']}")
            else:
                left_over = [v for v in allv if v not in g["exc"]]
                out.append(f"{var} is {' or '.join(left_over)}" if len(left_over) <= 3 else f"{var} is not {' or '.join(g['exc'])}")
        elif var == "verified":
            out.append("ID verified" if g["lo"] is not None else "ID not verified")
        else:
            lo, hi = g["lo"], g["hi"]
            fmt = (lambda v: f"{v:.2f}") if var == "rating" else (lambda v: f"{int(v)}")
            unit = " years" if var == "experience" else ""
            name = {"locality": "locality tier"}.get(var, D.LABEL.get(var, var).lower() if var not in ("experience", "rating") else var)
            if lo is not None and hi is not None:
                out.append(f"{name} above {fmt(lo)} up to {fmt(hi)}{unit}")
            elif hi is not None:
                out.append(f"{name} up to {fmt(hi)}{unit}")
            else:
                out.append(f"{name} above {fmt(lo)}{unit}")
    return out


def _rule_text(conds, cols):
    return " and ".join(_merge([(cols[f], t, left) for f, t, left in conds])) or "all workers"


# ------------------------------------------------------------------ process-wide instance
_engine = None


def engine(log=None):
    """Load the shipped artifact; if it is missing or from another version, train a quick one (about 10 s) and cache it."""
    global _engine
    if _engine is None:
        try:
            _engine = SalaryEngine.load()
        except Exception:
            _engine = SalaryEngine.train(n=3000, tune=False, log=log or (lambda *_: None))
            try:
                _engine.save()
            except OSError:
                pass
    return _engine
