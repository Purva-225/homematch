"""One-time passwords (OTP) for password recovery.

Security design
  * The code is never stored. We store HMAC-SHA256(secret_key, purpose|subject|code). A stolen database or Redis dump
    is useless without the server-side secret (6 digits alone would fall to brute force if only hashed).
  * The `subject` (who the code belongs to) is itself an HMAC of the email, so the store holds no emails.
  * Expiry   : Redis key TTL (5 minutes). Without Redis, an `expires_at` column in the database does the same job.
  * Attempts : 3 wrong guesses invalidate the code. The attacker must request a new one.
  * Resend   : issuing a new code replaces the old one, so only the LATEST code can ever work.
  * Limits   : 30 s between sends and 5 sends per hour per account (counters survive invalidation).
  * Single use: a correct code is consumed atomically (WATCH/MULTI in Redis, row lock in SQL).
  * No account enumeration: an unknown email gets a "ghost" code nobody knows, so every response looks identical.
"""
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta
from typing import NamedTuple
from flask import current_app
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from .extensions import db
from .models import OtpCode
from .observability import log_event

OTP_LEN = 6
TTL = int(os.getenv("OTP_TTL", "300"))
MAX_ATTEMPTS = int(os.getenv("OTP_MAX_ATTEMPTS", "3"))
COOLDOWN = int(os.getenv("OTP_COOLDOWN", "30"))
MAX_SENDS_PER_HOUR = int(os.getenv("OTP_MAX_SENDS_PER_HOUR", "5"))


class Issued(NamedTuple):
    ok: bool
    retry_after: int = 0


# ------------------------------------------------------------------ crypto helpers
def _secret():
    raw = os.getenv("OTP_SECRET")
    if raw:
        return raw.encode()
    return hashlib.sha256(b"homematch-otp|" + current_app.config["SECRET_KEY"].encode()).digest()


def subject_of(email):
    return hmac.new(_secret(), b"subject|" + email.strip().lower().encode(), hashlib.sha256).hexdigest()


def hash_code(purpose, subject, code):
    return hmac.new(_secret(), f"{purpose}|{subject}|{code}".encode(), hashlib.sha256).hexdigest()


def new_code():
    return f"{secrets.randbelow(10 ** OTP_LEN):0{OTP_LEN}d}"


# ------------------------------------------------------------------ Redis store (TTL does the expiring)
class RedisStore:
    def __init__(self, client):
        self.r = client

    def issue(self, subject, purpose, code_hash):
        k, cd, hr = (f"hm:otp:{x}:{purpose}:{subject}" for x in ("code", "cd", "hr"))
        if COOLDOWN > 0 and not self.r.set(cd, 1, nx=True, ex=COOLDOWN):
            return Issued(False, max(1, self.r.ttl(cd)))
        n = self.r.incr(hr)
        if n == 1:
            self.r.expire(hr, 3600)
        if n > MAX_SENDS_PER_HOUR:
            self.r.delete(cd)
            return Issued(False, max(1, self.r.ttl(hr)))
        pipe = self.r.pipeline()                       # replace the old code atomically: only the latest is valid
        pipe.delete(k)
        pipe.hset(k, mapping={"h": code_hash, "a": 0})
        pipe.expire(k, TTL)
        pipe.execute()
        return Issued(True)

    def verify(self, subject, purpose, code_hash):
        from redis.exceptions import WatchError
        k = f"hm:otp:code:{purpose}:{subject}"
        with self.r.pipeline() as p:
            while True:
                try:
                    p.watch(k)
                    stored = p.hget(k, "h")
                    if stored is None:
                        p.unwatch()
                        return "missing"
                    attempts = int(p.hget(k, "a") or 0) + 1
                    p.multi()
                    if hmac.compare_digest(stored, code_hash):
                        p.delete(k)                    # single use
                        res = "ok"
                    elif attempts >= MAX_ATTEMPTS:
                        p.delete(k)                    # too many guesses: invalidate
                        res = "locked"
                    else:
                        p.hset(k, "a", attempts)       # HSET keeps the TTL
                        res = "bad"
                    p.execute()
                    return res
                except WatchError:
                    continue


# ------------------------------------------------------------------ SQL store (works without Redis)
class SqlStore:
    @staticmethod
    def _now():
        return datetime.utcnow()

    def issue(self, subject, purpose, code_hash):
        for _ in range(2):
            with Session(db.engine) as s:
                now = self._now()
                row = s.scalar(select(OtpCode).where(OtpCode.subject == subject, OtpCode.purpose == purpose).with_for_update())
                if row:
                    wait = COOLDOWN - (now - row.sent_at).total_seconds()
                    if wait > 0:
                        return Issued(False, int(wait) + 1)
                    if (now - row.window_start).total_seconds() > 3600:
                        row.window_start, row.sends = now, 0
                    if row.sends >= MAX_SENDS_PER_HOUR:
                        return Issued(False, int(3600 - (now - row.window_start).total_seconds()) + 1)
                    row.code_hash, row.attempts, row.sent_at = code_hash, 0, now
                    row.expires_at, row.sends = now + timedelta(seconds=TTL), row.sends + 1
                else:
                    s.add(OtpCode(subject=subject, purpose=purpose, code_hash=code_hash, attempts=0, sent_at=now,
                                  window_start=now, sends=1, expires_at=now + timedelta(seconds=TTL)))
                try:
                    s.execute(delete(OtpCode).where(OtpCode.expires_at < now - timedelta(days=1)))   # housekeeping
                    s.commit()
                    return Issued(True)
                except IntegrityError:
                    s.rollback()                       # two first-sends raced; retry once as an update
        return Issued(False, COOLDOWN)

    def verify(self, subject, purpose, code_hash):
        with Session(db.engine) as s:
            now = self._now()
            row = s.scalar(select(OtpCode).where(OtpCode.subject == subject, OtpCode.purpose == purpose).with_for_update())
            if not row or not row.code_hash or row.expires_at < now:
                return "missing"
            attempts = row.attempts + 1
            if hmac.compare_digest(row.code_hash, code_hash):
                row.code_hash, res = "", "ok"          # blank the hash but KEEP the row: send counters must survive
            elif attempts >= MAX_ATTEMPTS:
                row.code_hash, res = "", "locked"
            else:
                row.attempts, res = attempts, "bad"
            s.commit()
            return res


# ------------------------------------------------------------------ choose a store
_redis = {"client": None, "failed_at": 0}


def _redis_store():
    url = os.getenv("REDIS_URL")
    if not url:
        return None
    if _redis["client"] is None:
        import redis
        _redis["client"] = redis.Redis.from_url(url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2)
    return RedisStore(_redis["client"])


def _call(method, *args):
    """Redis first; if Redis is unreachable fall back to SQL so password recovery keeps working (availability)."""
    rs = _redis_store()
    if rs is not None:
        try:
            res = getattr(rs, method)(*args)
            if method == "issue" or res != "missing":
                return res
        except Exception as e:
            log_event("otp.redis_down", level="error", error=str(e)[:150])
    return getattr(SqlStore(), method)(*args)


# ------------------------------------------------------------------ public API
def issue(email, purpose="reset"):
    """Create a new code. Returns (code, Issued). The caller sends `code` only if the account is real."""
    subject, code = subject_of(email), new_code()
    res = _call("issue", subject, purpose, hash_code(purpose, subject, code))
    return code, res


def verify(email, purpose, code):
    """Returns 'ok', 'bad' (wrong/expired/none) or 'locked' (this guess used up the last attempt)."""
    code = (code or "").strip()
    subject = subject_of(email)
    if not (code.isdigit() and len(code) == OTP_LEN):
        # still burn an attempt so that malformed guesses cannot be used to probe
        res = _call("verify", subject, purpose, hash_code(purpose, subject, "x"))
    else:
        res = _call("verify", subject, purpose, hash_code(purpose, subject, code))
    return "bad" if res == "missing" else res
