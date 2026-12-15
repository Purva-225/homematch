import os
import click
from flask import Flask, jsonify, render_template, request
from sqlalchemy import select, func, text
from .config import Config
from .extensions import db


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if config:
        app.config.update(config)
    if app.config["SECRET_KEY"] == "dev-only-change-me" and os.getenv("APP_ENV") == "production":
        raise RuntimeError("Set SECRET_KEY in production.")
    hops = int(os.getenv("TRUSTED_PROXIES", "1"))      # proxies in front of us (nginx, ALB, CDN): real client IP + https
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops)
    db.init_app(app)
    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
        _sqlite_serialised_writes(app)
    from .observability import init_observability
    init_observability(app)
    from . import mq  # noqa: F401  (registers the commit hooks that publish queued notifications)
    from .api import api
    from .oauth import oauth
    app.register_blueprint(api)
    app.register_blueprint(oauth)

    @app.get("/healthz")
    def healthz():
        db.session.execute(text("SELECT 1"))
        return jsonify(status="ok")

    @app.after_request
    def headers(r):
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["Referrer-Policy"] = "same-origin"
        r.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; form-action 'self' https://api.razorpay.com; frame-ancestors 'none'"
        if request.path.startswith("/api/"):
            r.headers["Cache-Control"] = "no-store"
        return r

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.errorhandler(404)
    def nf(e):
        if request.path.startswith("/api/"):
            return jsonify(error="Not found."), 404
        if request.path.startswith("/static/") or "." in request.path.rsplit("/", 1)[-1]:
            return "Not found", 404
        return render_template("index.html")

    @app.errorhandler(500)
    def err(e):
        db.session.rollback()
        return jsonify(error="Something went wrong on our side. Please try again."), 500

    @app.cli.command("consume")
    def consume_cmd():
        """Run the message-queue consumer (needed for MQ_BACKEND=rabbitmq or kafka)."""
        mq.run_consumer(app)

    @app.cli.command("train-models")
    @click.option("--rows", default=4000, show_default=True, help="size of the simulated pay data")
    @click.option("--seed", default=7, show_default=True)
    @click.option("--quick", is_flag=True, help="skip hyper-parameter search (about 10 s instead of 30 s)")
    def train_models_cmd(rows, seed, quick):
        """Re-train the six salary models and write app/ml_artifacts/salary_engine.json."""
        from .salary_engine import SalaryEngine
        eng = SalaryEngine.train(n=rows, seed=seed, tune=not quick, log=click.echo)
        size = eng.save()
        click.echo(f"champion: {eng.champion}   saved {size // 1024} KB   in {eng.report['train_seconds']} s")
        for b in eng.report["leaderboard"]:
            click.echo(f"  {b['name']:26s} test RMSE Rs{b['test_rmse']:>7.0f}   R2 {b['test_r2']:.3f}")

    @app.cli.command("train-ml")
    @click.option("--quick", is_flag=True, help="small data, no tuning (a few seconds)")
    @click.argument("tasks", nargs=-1)
    def train_ml_cmd(quick, tasks):
        """Run the full 7-step workflow for matching, arrival time, surge pricing and fraud (all five tree families each)."""
        from . import mltasks
        for name in tasks or mltasks.TASKS:
            mltasks.train_task(name, quick=quick, log=click.echo)

    @app.cli.command("dispatch")
    def dispatch_cmd():
        """Assign every open worker request (run every few minutes with cron or a systemd timer)."""
        from . import dispatch
        click.echo(f"assigned {dispatch.run_dispatch()} requests")

    @app.cli.command("rebalance")
    def rebalance_cmd():
        """Tell idle workers where demand is far above supply (run every 15 minutes)."""
        from . import pricing
        click.echo(f"notified {pricing.rebalance()} workers")

    @app.cli.command("encrypt-phones")
    def encrypt_phones_cmd():
        """One-off: widen users.phone and encrypt phone numbers already stored as plain text."""
        from sqlalchemy.orm.attributes import flag_modified
        from .models import User
        if db.engine.dialect.name in ("mysql", "mariadb"):
            db.session.execute(text("ALTER TABLE users MODIFY phone VARCHAR(255)"))
            db.session.commit()
        n = 0
        for u in db.session.scalars(select(User)):
            if u.phone:
                flag_modified(u, "phone")
                n += 1
        db.session.commit()
        print(f"encrypted {n} phone numbers")

    @app.cli.command("init-db")
    def init_db_cmd():
        """Create tables (+ admin, + demo data if SEED_DEMO=1). Safe to run repeatedly."""
        init_db(app)
        print("database ready")

    if os.getenv("AUTO_INIT", "1") == "1":
        init_db(app)
    return app


def _sqlite_serialised_writes(app):
    """SQLite has no row locks, so take the single write lock up-front (BEGIN IMMEDIATE) -> same guarantees, dev only."""
    from sqlalchemy import event
    with app.app_context():
        eng = db.engine

    @event.listens_for(eng, "connect")
    def _c(conn, _):
        conn.isolation_level = None
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA journal_mode=WAL")

    @event.listens_for(eng, "begin")
    def _b(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")


def init_db(app):
    """Several gunicorn workers boot at once: a MySQL advisory lock makes exactly one of them create/seed."""
    with app.app_context():
        mysql = db.engine.dialect.name in ("mysql", "mariadb")
        pg = db.engine.dialect.name == "postgresql"
        conn = db.engine.connect() if (mysql or pg) else None
        try:
            if mysql:
                conn.execute(text("SELECT GET_LOCK('homematch_init', 60)"))
            if pg:
                conn.execute(text("SELECT pg_advisory_lock(727201)"))
            db.create_all()
            if mysql:   # older databases have users.phone VARCHAR(20); encrypted values are longer
                n = conn.execute(text("SELECT CHARACTER_MAXIMUM_LENGTH FROM information_schema.columns WHERE table_schema=DATABASE() "
                                      "AND table_name='users' AND column_name='phone'")).scalar()
                if n and n < 255:
                    conn.execute(text("ALTER TABLE users MODIFY phone VARCHAR(255) NULL"))
            ensure_columns()
            from .seed import seed
            seed(app)
        finally:
            if conn is not None:
                conn.execute(text("SELECT RELEASE_LOCK('homematch_init')" if mysql else "SELECT pg_advisory_unlock(727201)"))
                conn.commit() if pg else None
                conn.close()


NEW_COLUMNS = {
    "users": [("society", "VARCHAR(80) DEFAULT ''"), ("address", "VARCHAR(200) DEFAULT ''"), ("dob", "DATE")],
    "worker_profiles": [("job_type", "VARCHAR(8) DEFAULT 'full'"), ("current_salary", "INTEGER DEFAULT 0"), ("work_areas", "VARCHAR(200) DEFAULT ''"),
                        ("max_km", "INTEGER DEFAULT 10"), ("prev_same_society", "BOOLEAN DEFAULT FALSE"), ("left_reason", "VARCHAR(12) DEFAULT ''"),
                        ("left_issue", "BOOLEAN DEFAULT FALSE"), ("left_note", "VARCHAR(200) DEFAULT ''"), ("limits", "VARCHAR(120) DEFAULT ''"),
                        ("houses_in_society", "INTEGER DEFAULT 0"), ("max_houses_day", "INTEGER DEFAULT 5"), ("open_to_more", "BOOLEAN DEFAULT TRUE"),
                        ("upi_id", "VARCHAR(60) DEFAULT ''"), ("skills_extra", "VARCHAR(200) DEFAULT ''"), ("docs", "VARCHAR(120) DEFAULT ''"), ("resume_public", "BOOLEAN DEFAULT FALSE")],
    "bookings": [("hire_type", "VARCHAR(10) DEFAULT 'full'"), ("hours", "INTEGER DEFAULT 0"), ("needs", "VARCHAR(120) DEFAULT ''"),
                 ("end_reason", "VARCHAR(20)"), ("end_note", "VARCHAR(200)"), ("ended_from", "VARCHAR(12)"), ("ended_at", "DATETIME")],
    "payments": [("provider", "VARCHAR(10) DEFAULT 'demo'"), ("period", "VARCHAR(7) DEFAULT ''"), ("order_id", "VARCHAR(40)"), ("rzp_payment_id", "VARCHAR(40)"),
                 ("payee_id", "INTEGER"), ("attempts", "INTEGER DEFAULT 0"), ("failure", "VARCHAR(200) DEFAULT ''"), ("paid_at", "DATETIME")],
    "reviews": [("punctuality", "INTEGER"), ("quality", "INTEGER"), ("behaviour", "INTEGER")],
}


def ensure_columns():
    """create_all() makes missing tables but never adds columns to existing ones; do that here (idempotent)."""
    from sqlalchemy import inspect
    with db.engine.begin() as conn:                       # one connection for the whole job (SQLite allows one writer)
        insp = inspect(conn)
        for table, cols in NEW_COLUMNS.items():
            if not insp.has_table(table):
                continue
            have = {c["name"] for c in insp.get_columns(table)}
            for name, ddl in cols:
                if name not in have:
                    if conn.dialect.name == "postgresql":
                        ddl = ddl.replace("DATETIME", "TIMESTAMP")
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
