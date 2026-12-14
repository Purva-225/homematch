"""The six salary algorithms: each is checked on the property it is meant for, then the trained engine and the API."""
import json
import numpy as np
import pytest
from app import salary_data as D
from app.regress import (DecisionTree, GradientBoosting, Lasso, OLS, PolynomialRegression, RandomForest, Ridge, rmse)
from app.salary_engine import ARTIFACT, SalaryEngine, engine


def toy(n=1500, seed=0):
    r = np.random.default_rng(seed)
    X = np.c_[r.uniform(0, 10, n), r.uniform(0, 1, n), r.integers(0, 2, n)]
    return X, r


# ------------------------------------------------------------------ the algorithms
def test_tree_learns_a_step_that_a_line_cannot():
    X, r = toy()
    y = 1000 + 800 * (X[:, 0] > 5) + r.normal(0, 20, len(X))
    tree, line = DecisionTree(max_depth=2, min_leaf=10).fit(X, y), OLS().fit(X, y)
    assert rmse(y, tree.predict(X)) < 0.45 * rmse(y, line.predict(X))      # histogram bins put the cut near 5, not exactly on it
    steps, leaf, n = tree.path(np.array([8.0, 0.5, 1]))
    assert steps[0][0] == 0 and 4.5 < steps[0][1] < 5.5 and abs(leaf - 1800) < 60       # first split is on column 0 near 5


def test_forest_handles_interactions_better_than_one_tree():
    X, r = toy(2000)
    y = 500 * (X[:, 0] > 5) * (X[:, 2] == 1) + 300 * X[:, 1] + r.normal(0, 20, len(X))        # needs x0 AND x2
    tr, te = slice(0, 1500), slice(1500, None)
    tree = DecisionTree(max_depth=3, min_leaf=10).fit(X[tr], y[tr])
    forest = RandomForest(n_trees=40, max_depth=8, seed=1).fit(X[tr], y[tr])
    assert rmse(y[te], forest.predict(X[te])) < rmse(y[te], tree.predict(X[te]))
    assert forest.oob_rmse_ < 120
    assert forest.predict_trees(X[te]).std(0).mean() > 0                                       # trees disagree: usable as a spread


def test_boosting_improves_with_trees_and_stops_early():
    X, r = toy(2000)
    y = 800 * np.sin(X[:, 0] / 2) + 300 * X[:, 1] * X[:, 2] + r.normal(0, 30, len(X))
    few = GradientBoosting(n_trees=3, lr=0.1, max_depth=3).fit(X, y)
    many = GradientBoosting(n_trees=300, lr=0.1, max_depth=3, patience=15).fit(X, y)
    assert many.val_rmse_ < 0.5 * few.val_rmse_
    assert 3 < many.best_iter_ <= 300 and len(many.trees) == many.best_iter_
    assert many.curve[-1][2] >= many.val_rmse_ - 1e-6                                         # curve ends at or after the best point


def test_polynomial_follows_a_curve_a_line_misses():
    X, r = toy()
    y = 200 * X[:, 0] ** 2 / 10 + r.normal(0, 10, len(X))
    assert rmse(y, PolynomialRegression(2, 1e-4).fit(X, y).predict(X)) < 0.1 * rmse(y, OLS().fit(X, y).predict(X))


def test_ridge_is_steadier_than_least_squares_on_correlated_features():
    r = np.random.default_rng(3)
    n, spread_o, spread_r = 60, [], []
    for _ in range(80):
        a = r.normal(size=n)
        X = np.c_[a, a + r.normal(0, 0.05, n), r.normal(size=n)]                              # first two are near copies
        y = 3 * a + 2 * X[:, 2] + r.normal(0, 1, n)
        spread_o.append(OLS().fit(X, y).coef_[0]), spread_r.append(Ridge(0.1).fit(X, y).coef_[0])
    assert np.std(spread_r) < 0.4 * np.std(spread_o)


def test_ridge_matches_closed_form():
    X, r = toy()
    y = 5 * X[:, 0] + r.normal(0, 1, len(X))
    m = Ridge(0.2).fit(X, y)
    Z = (X - X.mean(0)) / X.std(0)
    yz = (y - y.mean()) / y.std()
    w = np.linalg.solve(Z.T @ Z / len(X) + 0.2 * np.eye(3), Z.T @ yz / len(X))
    assert np.allclose(m.coef_, w / X.std(0) * y.std())


def test_lasso_zeroes_useless_features_and_strong_penalty_zeroes_all():
    r = np.random.default_rng(5)
    X = r.normal(size=(1200, 6))
    y = 4 * X[:, 0] - 3 * X[:, 1] + r.normal(0, 0.5, 1200)                                    # columns 2..5 are noise
    m = Lasso(0.1).fit(X, y)
    assert np.all(m.coef_[2:] == 0) and abs(m.coef_[0]) > 2 and abs(m.coef_[1]) > 2
    assert np.all(Lasso(Lasso.lam_max(X, y) * 1.01).fit(X, y).coef_ == 0)


def test_models_agree_with_scikit_learn():
    sk = pytest.importorskip("sklearn")
    from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
    from sklearn.linear_model import Ridge as SRidge
    from sklearn.tree import DecisionTreeRegressor
    X, r = toy(2400)
    y = 900 * np.tanh(X[:, 0] - 5) + 300 * X[:, 1] * X[:, 2] + r.normal(0, 40, len(X))
    tr, te = slice(0, 1800), slice(1800, None)
    cmp = lambda mine, ref: rmse(y[te], mine.fit(X[tr], y[tr]).predict(X[te])) <= 1.15 * rmse(y[te], ref.fit(X[tr], y[tr]).predict(X[te])) + 5
    assert cmp(DecisionTree(6, 10), DecisionTreeRegressor(max_depth=6, min_samples_leaf=10))
    assert cmp(RandomForest(60, 10, 3, 0.7, seed=0), RandomForestRegressor(60, max_depth=10, min_samples_leaf=3, max_features=0.7, random_state=0))
    assert cmp(GradientBoosting(300, 0.08, 3), GradientBoostingRegressor(n_estimators=300, learning_rate=0.08, max_depth=3, subsample=0.8, random_state=0))
    mine, ref = Ridge(0.01).fit(X[tr], y[tr]), SRidge(alpha=0.01 * 1800).fit((X[tr] - X[tr].mean(0)) / X[tr].std(0), y[tr])
    assert abs(rmse(y[te], mine.predict(X[te])) - rmse(y[te], ref.predict((X[te] - X[tr].mean(0)) / X[tr].std(0)))) < 5


# ------------------------------------------------------------------ the shipped engine
def test_artifact_is_current_and_champion_beats_the_old_model():
    rep = engine().report
    assert rep["meta"]["tuned"] and rep["improvement"]["pct"] >= 30
    board = {b["key"]: b for b in rep["leaderboard"]}
    assert board[rep["champion"]]["cv_rmse"] == min(board[k]["cv_rmse"] for k in ("ridge", "lasso", "poly", "tree", "forest", "boost"))   # champion = lowest CV error
    assert board["boost"]["test_rmse"] < board["linear"]["test_rmse"] * 0.6
    assert board["poly"]["test_rmse"] < board["ridge"]["test_rmse"] * 0.6                    # curved beats straight
    assert board["forest"]["test_rmse"] < board["linear"]["test_rmse"]
    assert rep["meta"]["error_floor"] < board[rep["champion"]]["test_rmse"]                   # nothing beats the noise


def test_lasso_dropped_the_decoys_and_kept_the_real_drivers():
    sel = engine().report["selected"]
    assert {"languages", "bio_len"} <= set(sel["dropped"])
    assert {"skill", "city", "experience", "rating"} <= set(sel["variables"])


def test_ridge_evidence_shows_stability_gain():
    st = {s["feature"]: s for s in engine().report["ridge"]["stability"]}
    assert st["experience"]["ridge_std"] < 0.7 * st["experience"]["ols_std"]
    assert st["jobs_done"]["ridge_std"] < 0.7 * st["jobs_done"]["ols_std"]
    assert engine().report["ridge"]["corr_exp_jobs"] > 0.9


def test_range_is_calibrated_on_unseen_workers():
    cov = engine().report["forest"]["coverage"]
    assert 0.85 <= cov <= 0.96


def test_estimate_has_range_all_models_and_reasons():
    e = engine().estimate(D.one_row("cook", "Mumbai", 9, 4.4))
    assert e["low"] <= e["salary"] <= e["high"] and e["salary"] % 100 == 0
    assert set(e["by_model"]) == {"linear", "lasso", "ridge", "poly", "tree", "forest", "boost"}
    assert e["why"]["steps"] and e["why"]["n"] > 0
    truth = float(D.true_for(D.one_row("cook", "Mumbai", 9, 4.4))[0])
    assert abs(e["salary"] - truth) < 1500


def test_pay_rises_with_experience_and_city_matters():
    path = engine().path_curve("cook", "Pune", 4.2)
    assert len(path) == 16 and path[15]["salary"] > path[0]["salary"] * 1.2
    assert engine().fair_salary(D.one_row("maid", "Mumbai", 5, 4.0)) > engine().fair_salary(D.one_row("maid", "Sangli", 5, 4.0))


def test_save_and_load_give_identical_predictions(tmp_path):
    eng = SalaryEngine.train(n=1500, seed=3, tune=False, log=lambda *_: None)
    p = tmp_path / "e.json"
    eng.save(p)
    again = SalaryEngine.load(p)
    rows, _ = D.make_rows(50, seed=9)
    a, b = eng.predict_rows(rows), again.predict_rows(rows)
    assert all(np.allclose(a[k], b[k], atol=0.5) for k in a)
    assert json.loads(p.read_text())["schema"] == 3


def test_artifact_file_exists():
    assert ARTIFACT.exists()


# ------------------------------------------------------------------ the API
def test_estimate_endpoint_shows_only_price_and_range(app):
    c = app.test_client()
    r = c.get("/api/estimate?skill=cook&city=Pune&experience=8&rating=4.3")
    assert r.status_code == 200
    d = r.json
    assert set(d) == {"salary", "low", "high"} and d["low"] <= d["salary"] <= d["high"]       # no model names, no internals
    assert c.get("/api/estimate?skill=wizard").status_code == 400
    assert c.get("/api/estimate?experience=abc").status_code == 400
    assert c.get("/api/estimate?experience=999&rating=99").status_code == 200              # clamped, not crashed


def test_landing_page_has_no_dead_or_internal_links(app):
    c = app.test_client()
    js = c.get("/static/js/pages/landing.js").get_data(as_text=True)
    for bad in ("#/architecture", "#/ml", "How it is built", "pricing AI", "with AI"):
        assert bad not in js, bad


def test_app_does_not_expose_how_it_is_built(app):
    c = app.test_client()
    for path in ("/api/ml/report", "/api/ml/salary-path", "/static/js/pages/architecture.js", "/static/js/pages/mllab.js"):
        assert c.get(path).status_code == 404
    r = c.get("/healthz")
    assert r.json == {"status": "ok"} and "X-Served-By" not in r.headers
