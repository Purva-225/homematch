import os

BASE = os.path.dirname(os.path.abspath(__file__))


def db_url() -> str:
    """DATABASE_URL accepts sqlite:///file.db or mysql://user:pass@host/db (auto-converted to PyMySQL)."""
    url = os.getenv("DATABASE_URL") or "sqlite:///" + os.path.join(os.path.dirname(BASE), "homematch.db")
    if url.startswith("mysql://"):
        url = "mysql+pymysql://" + url[len("mysql://"):]
    for old in ("postgres://", "postgresql://"):          # PostgreSQL: postgres://user:pass@host:5432/db
        if url.startswith(old):
            url = "postgresql+psycopg2://" + url[len(old):]
    if url.startswith("mysql+pymysql://") and "charset=" not in url:
        url += ("&" if "?" in url else "?") + "charset=utf8mb4"
    return url


class Config:
    SQLALCHEMY_DATABASE_URI = db_url()
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("COOKIE_SECURE", "0") == "1"
    MAX_PENDING_PER_WORKER = int(os.getenv("MAX_PENDING_PER_WORKER", "12"))
    PLATFORM_FEE = 0.02
    ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@homematch.in")
    ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "Admin@123")
    SEED_DEMO = os.getenv("SEED_DEMO", "1") == "1"
    # Payments. With both keys set, "Pay" goes through Razorpay Checkout; without them it stays in demo mode.
    RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "")
    RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "")
    RAZORPAY_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")
    PUBLIC_URL = os.getenv("PUBLIC_URL", "")                 # e.g. https://homematch.example.com (used for the return link)
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

    @staticmethod
    def engine_options():
        o = {"pool_pre_ping": True, "pool_recycle": 280}
        if SQLALCHEMY_DATABASE_URI_STARTS("mysql"):
            # READ COMMITTED: fewer gap locks -> far fewer deadlocks under concurrent inserts
            o.update(isolation_level="READ COMMITTED", pool_size=int(os.getenv("DB_POOL", "20")),
                     max_overflow=int(os.getenv("DB_OVERFLOW", "20")), pool_timeout=20)
        elif SQLALCHEMY_DATABASE_URI_STARTS("postgresql"):
            o.update(pool_size=int(os.getenv("DB_POOL", "20")), max_overflow=int(os.getenv("DB_OVERFLOW", "20")), pool_timeout=20)
        return o


def SQLALCHEMY_DATABASE_URI_STARTS(p):
    return Config.SQLALCHEMY_DATABASE_URI.startswith(p)


Config.SQLALCHEMY_ENGINE_OPTIONS = Config.engine_options()
