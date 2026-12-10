"""A small rule engine. Business policy lives here as data (name + condition + message), not as scattered if-statements.

A rule is evaluated against a context dict and returns a violation message (or None when it passes).
The first violated rule stops the action. Add or change a rule here without touching the booking code.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Optional
from flask import current_app


@dataclass(frozen=True)
class Rule:
    name: str
    description: str
    check: Callable[[dict], Optional[str]]      # returns message when violated
    code: int = 409


class RuleViolation(Exception):
    def __init__(self, rule, message):
        super().__init__(message)
        self.rule, self.msg, self.code = rule.name, message, rule.code


def evaluate(rules, ctx):
    for r in rules:
        msg = r.check(ctx)
        if msg:
            raise RuleViolation(r, msg)


# ---------------------------------------------------------------- booking.create rules
def _worker_exists(c):
    wp = c["wp"]
    return None if wp and wp.user.active else "Worker not found."


def _worker_available(c):
    return None if c["wp"].available else "This worker is not taking new work right now."


def _shift_matches(c):
    wp = c["wp"]
    if wp.shift != "fullday" and wp.shift != c["shift"]:
        return f"This worker only works the {wp.shift} shift."


def _slot_free(c):
    return None if c["slot_free"] else "This worker was just booked for that shift. Try another worker."


def _no_duplicate(c):
    return "You already have an open booking with this worker." if c["duplicate"] else None


def _queue_not_full(c):
    cap = current_app.config["MAX_PENDING_PER_WORKER"]
    return "This worker already has a full queue of requests. Try a similar worker." if c["queue_len"] >= cap else None


def _fair_pay_floor(c):
    """Platform policy: an offer below 50% of the model's fair salary is rejected (protects workers)."""
    floor = int(c["fair"] * .5)
    if c["salary"] < floor:
        return f"This offer is far below a fair salary (about ₹{int(c['fair']):,}/month). Offer at least ₹{floor:,}."


def _request_rate(c):
    limit = int(current_app.config.get("MAX_REQUESTS_PER_HOUR", 20))
    return "You are sending requests very quickly. Please wait a little before trying again." if c["recent"] >= limit else None


BOOKING_CREATE = [
    Rule("worker_exists", "The worker must exist and be active", _worker_exists, 404),
    Rule("worker_available", "The worker must be taking new work", _worker_available),
    Rule("shift_matches", "Requested shift must match the worker's shift", _shift_matches),
    Rule("slot_free", "One accepted customer per worker per shift", _slot_free),
    Rule("no_duplicate", "One open request per customer and worker", _no_duplicate),
    Rule("queue_not_full", "Cap on waiting requests per worker (fairness)", _queue_not_full),
    Rule("fair_pay_floor", "Offer must be at least 50% of the AI fair salary", _fair_pay_floor, 400),
    Rule("request_rate", "Anti-abuse: max new requests per customer per hour", _request_rate, 429),
]


def one_hour_ago():
    return datetime.utcnow() - timedelta(hours=1)
