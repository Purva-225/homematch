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
    society = db.Column(db.String(80), default="")                    # apartment / housing society (optional)
    address = db.Column(db.String(200), default="")
    dob = db.Column(db.Date)                                          # workers only; the public sees age, never the date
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
    job_type = db.Column(db.String(8), default="full")                 # full | part | livein
    current_salary = db.Column(db.Integer, default=0)                  # what they earn now (private)
    work_areas = db.Column(db.String(200), default="")                 # comma list; empty = anywhere in the city
    max_km = db.Column(db.Integer, default=10)                         # how far they are willing to travel
    prev_same_society = db.Column(db.Boolean, default=False)           # worked in the same apartment before (private)
    left_reason = db.Column(db.String(12), default="")                 # why they left earlier work (private)
    left_issue = db.Column(db.Boolean, default=False)
    left_note = db.Column(db.String(200), default="")
    limits = db.Column(db.String(120), default="")                     # work limits / allergies they chose to share (tags only)
    houses_in_society = db.Column(db.Integer, default=0)               # homes they already serve in their apartment
    max_houses_day = db.Column(db.Integer, default=5)
    open_to_more = db.Column(db.Boolean, default=True)
    skills_extra = db.Column(db.String(200), default="")
    docs = db.Column(db.String(120), default="")                       # kinds of documents they can provide (no numbers stored)
    resume_public = db.Column(db.Boolean, default=False)
    upi_id = db.Column(db.String(60), default="")                      # where salary is paid out (private)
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
    end_reason = db.Column(db.String(20))                             # why the customer ended it (see REASONS)
    end_note = db.Column(db.String(200), default="")
    ended_from = db.Column(db.String(12))                             # status it was in when ended: accepted | active | ...
    ended_at = db.Column(db.DateTime)
    hire_type = db.Column(db.String(10), default="full")              # full | half | ondemand
    hours = db.Column(db.Integer, default=0)                           # hours per day (0 = not stated)
    needs = db.Column(db.String(120), default="")
    open_key = db.Column(db.String(40), unique=True)                  # "cust:worker" while status in OPEN
    slot_key = db.Column(db.String(40), unique=True)                  # "worker:shift" while status in HOLDING
    created_at = db.Column(db.DateTime, default=now)
    updated_at = db.Column(db.DateTime, default=now, onupdate=now)
    customer = db.relationship("User", foreign_keys=[customer_id])
    worker = db.relationship("User", foreign_keys=[worker_id])
    __table_args__ = (db.Index("ix_bk_worker_status", "worker_id", "status"),
                      db.Index("ix_bk_queue", "worker_id", "status", "created_at", "id"))


class Payment(db.Model):
    """Money for one booking: the month's salary. created -> held -> released | refunded, or created -> failed (can be retried)."""
    __tablename__ = "payments"
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"), nullable=False, unique=True)
    amount = db.Column(db.Integer, nullable=False)
    fee = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(14), default="held")                 # created | failed | held | released | refunded | refund_due
    provider = db.Column(db.String(10), default="demo")               # demo | razorpay
    period = db.Column(db.String(7), default="")                      # the month this salary is for, YYYY-MM
    order_id = db.Column(db.String(40), unique=True)                  # Razorpay order
    rzp_payment_id = db.Column(db.String(40), unique=True)            # Razorpay payment (set once the customer pays)
    payee_id = db.Column(db.Integer, db.ForeignKey("users.id"))      # the worker who must receive it, fixed when the order is made
    attempts = db.Column(db.Integer, default=0)
    failure = db.Column(db.String(200), default="")
    created_at = db.Column(db.DateTime, default=now)
    paid_at = db.Column(db.DateTime)
    settled_at = db.Column(db.DateTime)


class PaymentEvent(db.Model):
    """Append-only log of everything that happened to a payment (checkout, return link, webhook). Used for audit and for ignoring repeats."""
    __tablename__ = "payment_events"
    id = db.Column(db.Integer, primary_key=True)
    payment_id = db.Column(db.Integer, db.ForeignKey("payments.id"), index=True)
    source = db.Column(db.String(10), nullable=False)               # start | return | webhook | system | admin
    kind = db.Column(db.String(40), nullable=False)
    event_id = db.Column(db.String(80), unique=True)                  # Razorpay's event id: the same webhook is never applied twice
    old_status = db.Column(db.String(14))
    new_status = db.Column(db.String(14))
    detail = db.Column(db.String(300), default="")
    created_at = db.Column(db.DateTime, default=now)


class Payout(db.Model):
    """What the worker is owed for a released payment. One row per payment, so a salary can never be paid out twice."""
    __tablename__ = "payouts"
    id = db.Column(db.Integer, primary_key=True)
    payment_id = db.Column(db.Integer, db.ForeignKey("payments.id"), nullable=False, unique=True)
    worker_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"), nullable=False)
    period = db.Column(db.String(7), default="")
    amount = db.Column(db.Integer, nullable=False)                    # after the platform fee
    upi_id = db.Column(db.String(60), default="")                     # worker's payout address at that time
    status = db.Column(db.String(10), default="credited")             # credited to the wallet; bank/UPI transfer is a separate step
    created_at = db.Column(db.DateTime, default=now)


class Review(db.Model):
    __tablename__ = "reviews"
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"), unique=True)
    worker_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    stars = db.Column(db.Integer, nullable=False)
    punctuality = db.Column(db.Integer)                               # optional 1-5 aspect ratings
    quality = db.Column(db.Integer)
    behaviour = db.Column(db.Integer)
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


REASONS = {
    "quality": "The quality of work was not good",
    "punctuality": "Often late or absent",
    "behaviour": "Behaviour or attitude",
    "trust": "A trust or safety concern",
    "price": "It was too expensive for me",
    "fit": "Their skills did not fit what I need",
    "no_longer_needed": "I no longer need help",
    "other": "Something else",
}


class MatchRequest(db.Model):
    """A customer asking 'find me someone'. The dispatcher assigns open requests together."""
    __tablename__ = "match_requests"
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True, nullable=False)
    skill = db.Column(db.String(20), nullable=False)
    shift = db.Column(db.String(10), nullable=False)
    city = db.Column(db.String(40), nullable=False)
    area = db.Column(db.String(60), default="")
    budget = db.Column(db.Integer, default=0)
    reason = db.Column(db.String(20))                                 # why they let the previous worker go, if they did
    status = db.Column(db.String(10), default="open", index=True)    # open | assigned | expired
    worker_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"))
    score = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=now)


class RiskEvent(db.Model):
    """One fraud check. The model produces a score; the policy layer (fraud.py) picks the action."""
    __tablename__ = "risk_events"
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(12), nullable=False)                   # booking | payment
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"))
    score = db.Column(db.Float, nullable=False)
    action = db.Column(db.String(8), nullable=False)                  # allow | review | block
    signals = db.Column(db.String(300), default="")
    outcome = db.Column(db.String(10))                                # confirmed | cleared (set by an admin; becomes training data)
    created_at = db.Column(db.DateTime, default=now, index=True)


class Requirement(db.Model):
    """A family says: I need a <skill> in my apartment. Workers who already serve that apartment hear about it."""
    __tablename__ = "requirements"
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True, nullable=False)
    skill = db.Column(db.String(20), nullable=False)
    hire_type = db.Column(db.String(10), default="full")
    hours = db.Column(db.Integer, default=0)
    shift = db.Column(db.String(10), default="")
    needs = db.Column(db.String(120), default="")
    budget_min = db.Column(db.Integer, default=0)
    budget_max = db.Column(db.Integer, default=0)
    city = db.Column(db.String(40), nullable=False)
    area = db.Column(db.String(60), default="")
    society = db.Column(db.String(80), default="", index=True)
    status = db.Column(db.String(8), default="open", index=True)      # open | closed
    created_at = db.Column(db.DateTime, default=now)
    customer = db.relationship("User", foreign_keys=[customer_id])


class WorkDay(db.Model):
    """One day on a worker's job calendar. Days with no row count as working days."""
    __tablename__ = "work_days"
    worker_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    day = db.Column(db.Date, primary_key=True)
    status = db.Column(db.String(4), default="work")                  # work | off
    society = db.Column(db.String(80), default="")
