# HomeMatch — Domestic Worker Platform

Customers find verified maids/cooks/drivers/babysitters; workers get requests; admin verifies and resolves disputes.
Flask + SQLAlchemy + **MySQL**, vanilla-JS single-page UI, from-scratch ML (NumPy).

## Run on your laptop (SQLite, 2 minutes)
```bash
python -m venv .venv && .venv\Scripts\activate        # Windows  (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python -m flask --app wsgi run                         # open http://127.0.0.1:5000
```
Demo logins (created automatically): `customer1@demo.in`, `worker1@demo.in` — password `demo123`; admin `admin@homematch.in` / `Admin@123`.

## Run with MySQL
```bash
docker compose up --build                              # app on http://localhost:8000 with MySQL 8
# or point at any MySQL:  set DATABASE_URL=mysql://user:pass@host:3306/homematch
```

## What each role can do
| Role | Pages |
|---|---|
| Customer | Home, Find help (ML-ranked, acceptance-chance bar, saved workers), Bookings (counter-offer, pay, confirm, review, report issue), Messages, Payments + "Where is my money?", Help/SOS, Profile |
| Worker | Home (queue of requests, availability switch, trust score, fair-salary check, ID verification), Jobs, Messages, Earnings, Help/SOS, Profile |
| Admin | Overview (K-Means segments, revenue), ID verification, Tickets (refund / release / reply), Users (suspend) |

## "100 customers want the same worker at the same second" — how MySQL handles it
All booking changes live in `app/services.py`.

1. **Per-worker lock.** Every create/accept/pay starts with `SELECT … FROM worker_profiles WHERE user_id=? FOR UPDATE`. Requests for the *same* worker line up on that row (a few ms each); requests for *different* workers never wait for each other.
2. **Fixed lock order** (worker row → booking row) everywhere, so transactions cannot lock each other in a circle (no deadlock). If MySQL still reports a deadlock (1213) or lock-wait timeout (1205), `run_tx` retries with jitter.
3. **Re-check after locking.** Status is read *again* after the lock is held, so two simultaneous "accept" clicks cannot both succeed.
4. **Database guards even if code has a bug:** `UNIQUE open_key` (one open booking per customer–worker, stops double-click duplicates) and `UNIQUE slot_key` (one accepted/active booking per worker per shift).
5. **Tie-break when area, distance and salary are identical:** FIFO queue `ORDER BY created_at, id`. The worker sees the queue position, accepts one; the first accept wins the shift and overlapping requests are auto-declined with a notification. A queue cap (`MAX_PENDING_PER_WORKER`, default 12) protects workers from floods.
6. `READ COMMITTED` isolation + `utf8mb4` + a sized connection pool (`DB_POOL`) are set automatically for MySQL.

Proof: `tests/test_concurrency.py` fires 40 simultaneous requests at one worker, 6 simultaneous accepts, 8 double-clicks, accept-vs-cancel races. Run on MySQL:
```bash
DATABASE_URL=mysql://user:pass@127.0.0.1/homematch_test pytest -q
```
(With the `FOR UPDATE` lines removed, the 40-request test fails — 16 requests got through a limit of 12 — so the locks are really doing the work.)

## ML inside the product
**Fair salary: six algorithms, one job each** (all written from scratch in NumPy, `app/regress.py`; pipeline in `app/salary_engine.py`):

| Algorithm | Job in the product |
|---|---|
| Lasso | Runs first. Drops variables that do not move pay (languages spoken, bio length), so the other models never see them. |
| Ridge | Stable "price drivers" (rupees per year of experience, per +0.5 rating...) even though experience and jobs done are almost the same number. |
| Polynomial | The curved experience curve ("your earning path"). |
| Decision Tree | Readable rules, shown as "Why this price?" under every estimate. |
| Random Forest | Interactions, and the price **range** (how much the trees disagree about this worker). |
| Gradient Boosting | The sharpest estimate. The model with the lowest cross-validated error sets the headline price. |

The old linear model is kept as the baseline, so the gain is measured (about 60% lower error on workers the models never saw). Open `#/ml` in the app ("How our pricing AI works") for the leaderboard and one piece of evidence per algorithm, and try all six on one worker.

Data is **simulated** from a known pricing rule (`app/salary_data.py`), because there is no real pay data yet. Retrain any time, for example on real bookings later: `flask --app wsgi train-models` (about 20 s; `--quick` skips the tuning). It writes `app/ml_artifacts/salary_engine.json`, which the app loads in milliseconds. Commit that file.

Other models in `app/ml.py`: Logistic Regression (GD) → chance a worker accepts an offer · KNN-style ranking → match % · K-Means → worker segments in admin.

## Deploy
See **deploy/README.md** (AWS: RDS MySQL + EC2, or Elastic Beanstalk).

## Matching, pricing, re-hire and fraud (v8)

All of it runs inside the app on NumPy only. Models are trained offline and loaded from `app/ml_artifacts/*.json`.

| Part | Where | What it does |
|---|---|---|
| Tree library | `app/regress.py`, `app/gbdt.py` | Decision Tree, Random Forest, Gradient Boosting, XGBoost-style and LightGBM-style boosting, written from scratch |
| 7-step workflow | `app/mlpipe.py`, `app/mltasks.py` | collect, clean, select, train (all five families, tuned), evaluate on held-out rows, deploy as JSON, predict |
| Matching | `app/dispatch.py` | pair features (distance, predicted arrival, traffic, same-society, fit, track record), stacked score 0-100, Hungarian assignment |
| Dynamic pricing | `app/pricing.py` | demand vs supply, location heat, peak hour, trend -> fare multiplier (capped at 1.8x) |
| Re-hire flow | `app/api.py` (`/api/rehire*`), `customer.js` | asks about earlier hires, learns the reason, never suggests a worker the customer let go |
| Fraud | `app/fraud.py` | risk score 0-1; a separate policy (`allow` / `review` / `block`) decides; fails open |

Commands:

    flask --app wsgi train-ml            # full training of all four tasks (about 20 s)
    flask --app wsgi train-ml --quick    # smoke run (overwrites artifacts with untuned models; rerun the full one after)
    flask --app wsgi dispatch            # assign open requests (cron, every few minutes)
    flask --app wsgi rebalance           # nudge idle workers where demand is high (cron, every 15 minutes)

Training data is simulated until the app has logged enough real outcomes. Retrain once real bookings accumulate.
