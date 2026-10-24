import os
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
    db.init_app(app)
    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
        _sqlite_serialised_writes(app)
    from .api import api
    app.register_blueprint(api)

    @app.get("/healthz")
    def healthz():
        db.session.execute(text("SELECT 1"))
        return jsonify(status="ok")

    @app.after_request
    def headers(r):
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["Referrer-Policy"] = "same-origin"
        r.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'"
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
        conn = db.engine.connect() if mysql else None
        try:
            if mysql:
                conn.execute(text("SELECT GET_LOCK('homematch_init', 60)"))
            db.create_all()
            from .seed import seed
            seed(app)
        finally:
            if conn is not None:
                conn.execute(text("SELECT RELEASE_LOCK('homematch_init')"))
                conn.close()
