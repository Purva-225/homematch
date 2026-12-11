from datetime import datetime, date
from .security import EncryptedString
from .extensions import db

OPEN = ("requested", "countered", "accepted", "active")      # one such booking per customer-worker pair
PENDING = ("requested", "countered")
HOLDING = ("accepted", "active")                              # these occupy the worker's shift slot
SHIFTS = ("morning", "evening", "fullday")


def now():
    return datetime.utcnow()


class User(db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    role = db.Column(db.String(10), nullable=False, index=True)       # customer | worker | admin
    name = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(160), nullable=False, unique=True)
    phone = db.Column(EncryptedString, default="")
    password_hash = db.Column(db.String(255), nullable=False)
    city = db.Column(db.String(40), default="Pune")
    area = db.Column(db.String(60), default="")
    lat = db.Column(db.Float, default=0.0)
    lng = db.Column(db.Float, default=0.0)
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=now)
    profile = db.relationship("WorkerProfile", uselist=False, back_populates="user")


class WorkerProfile(db.Model):
    """Row doubles as the per-worker LOCK: every booking mutation does SELECT ... FOR UPDATE on it first."""
    __tablename__ = "worker_profiles"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    skill = db.Column(db.String(20), nullable=False, index=True)
    experience = db.Column(db.Integer, default=1)
    expected_salary = db.Column(db.Integer, default=8000)
    shift = db.Column(db.String(10), default="fullday")
    rating = db.Column(db.Float, default=0.0)
    jobs_done = db.Column(db.Integer, default=0)
    verified = db.Column(db.String(10), default="none")               # none | pending | verified | rejected
    available = db.Column(db.Boolean, default=True)
    bio = db.Column(db.String(300), default="")
    languages = db.Column(db.String(80), default="Hindi, Marathi")
    user = db.relationship("User", back_populates="profile")


class Booking(db.Model):
    __tablename__ = "bookings"
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    worker_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    skill = db.Column(db.String(20))
    shift = db.Column(db.String(10), nullable=False)
    start_date = db.Column(db.Date, default=date.today)
    offered_salary = db.Column(db.Integer, nullable=False)
    counter_salary = db.Column(db.Integer)
    final_salary = db.Column(db.Integer)
    note = db.Column(db.String(300), default="")
    status = db.Column(db.String(12), nullable=False, default="requested")
    status_note = db.Column(db.String(200), default="")
    # DB-level guards (NULL when not applicable; MySQL/SQLite allow many NULLs in a UNIQUE index)
    open_key = db.Column(db.String(40), unique=True)                  # "cust:worker" while status in OPEN
    slot_key = db.Column(db.String(40), unique=True)                  # "worker:shift" while status in HOLDING
    created_at = db.Column(db.DateTime, default=now)
    updated_at = db.Column(db.DateTime, default=now, onupdate=now)
    customer = db.relationship("User", foreign_keys=[customer_id])
    worker = db.relationship("User", foreign_keys=[worker_id])
    __table_args__ = (db.Index("ix_bk_worker_status", "worker_id", "status"),
                      db.Index("ix_bk_queue", "worker_id", "status", "created_at", "id"))


class Payment(db.Model):
    __tablename__ = "payments"
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"), nullable=False, unique=True)
    amount = db.Column(db.Integer, nullable=False)
    fee = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(10), default="held")                 # held | released | refunded
    created_at = db.Column(db.DateTime, default=now)
    settled_at = db.Column(db.DateTime)
    booking = db.relationship("Booking")


class Review(db.Model):
    __tablename__ = "reviews"
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"), unique=True)
    worker_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    stars = db.Column(db.Integer, nullable=False)
    text = db.Column(db.String(300), default="")
    created_at = db.Column(db.DateTime, default=now)
    customer = db.relationship("User", foreign_keys=[customer_id])


class Message(db.Model):
    __tablename__ = "messages"
    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    receiver_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    text = db.Column(db.String(500), nullable=False)
    created_at = db.Column(db.DateTime, default=now)


class Ticket(db.Model):
    __tablename__ = "tickets"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"))
    kind = db.Column(db.String(12), default="help")                   # help | payment | dispute | sos
    subject = db.Column(db.String(120), nullable=False)
    body = db.Column(db.String(600), default="")
    status = db.Column(db.String(10), default="open")                 # open | resolved
    resolution = db.Column(db.String(300), default="")
    created_at = db.Column(db.DateTime, default=now)
    user = db.relationship("User")


class Notification(db.Model):
    __tablename__ = "notifications"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    text = db.Column(db.String(200), nullable=False)
    link = db.Column(db.String(60), default="")
    read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=now)


class Favorite(db.Model):
    __tablename__ = "favorites"
    customer_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    worker_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)


class OtpCode(db.Model):
    """Fallback OTP store (used when Redis is not configured). Only an HMAC of the code is stored, never the code.
    `subject` is itself an HMAC of the email, so this table holds no emails either. One live row per subject+purpose:
    issuing a new code overwrites the old one, so only the latest code can ever be valid."""
    __tablename__ = "otp_codes"
    id = db.Column(db.Integer, primary_key=True)
    subject = db.Column(db.String(64), nullable=False)
    purpose = db.Column(db.String(24), nullable=False)
    code_hash = db.Column(db.String(64), nullable=False)
    attempts = db.Column(db.Integer, default=0, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    sent_at = db.Column(db.DateTime, nullable=False)
    window_start = db.Column(db.DateTime, nullable=False)
    sends = db.Column(db.Integer, default=1, nullable=False)
    __table_args__ = (db.UniqueConstraint("subject", "purpose", name="uq_otp_subject_purpose"),)


class OAuthIdentity(db.Model):
    """Links a user to an account at Google / Facebook. Login by provider id, never by an unverified email."""
    __tablename__ = "oauth_identities"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    provider = db.Column(db.String(16), nullable=False)
    subject = db.Column(db.String(64), nullable=False)
    __table_args__ = (db.UniqueConstraint("provider", "subject", name="uq_oauth_provider_subject"),)
