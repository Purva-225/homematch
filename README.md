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
Linear Regression (gradient descent) → fair salary · Logistic Regression (GD) → chance a worker accepts an offer · KNN-style ranking → match % · K-Means → worker segments in admin. All in `app/ml.py`, trained from synthetic data at start-up.

## Deploy
See **deploy/README.md** (AWS: RDS MySQL + EC2, or Elastic Beanstalk).
