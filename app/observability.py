"""Logging + monitoring.

Logging   : one JSON object per line on stdout (systemd/journald, Docker or the CloudWatch agent ships it).
            Every request gets a request id (X-Request-ID) that also appears in every log line of that request.
Metrics   : Prometheus text format at GET /metrics. Grafana reads it from Prometheus; the CloudWatch agent can scrape
            the same endpoint. /metrics is disabled unless METRICS_TOKEN is set and must be sent as a Bearer token.
Business  : gauges such as bookings by status are read from the database at scrape time, so every gunicorn worker
            reports the same truth. HTTP counters are per worker process (a `pid` label) and Prometheus sums them.
"""
import json
import logging
import os
import socket
import sys
import threading
import time
import uuid
from collections import defaultdict
from flask import Response, g, jsonify, request

BUCKETS = (.01, .025, .05, .1, .25, .5, 1, 2.5, 5)
INSTANCE = os.getenv("INSTANCE_NAME") or socket.gethostname()


class Metrics:
    def __init__(self):
        self.lock = threading.Lock()
        self.counters = defaultdict(float)
        self.hist = defaultdict(lambda: [0] * (len(BUCKETS) + 1) + [0.0])     # bucket counts, +Inf, sum

    def inc(self, name, value=1, **labels):
        with self.lock:
            self.counters[(name, tuple(sorted(labels.items())))] += value

    def observe(self, name, seconds, **labels):
        with self.lock:
            h = self.hist[(name, tuple(sorted(labels.items())))]
            for i, b in enumerate(BUCKETS):
                if seconds <= b:
                    h[i] += 1
            h[len(BUCKETS)] += 1
            h[-1] += seconds

    @staticmethod
    def _l(labels, extra=()):
        items = list(labels) + list(extra) + [("pid", str(os.getpid())), ("instance", INSTANCE)]
        return "{" + ",".join(f'{k}="{v}"' for k, v in items) + "}"

    def render(self):
        out = []
        with self.lock:
            for (name, labels), v in sorted(self.counters.items()):
                out.append(f"{name}{self._l(labels)} {v:g}")
            for (name, labels), h in sorted(self.hist.items()):
                for i, b in enumerate(BUCKETS):
                    out.append(f"{name}_bucket{self._l(labels, [('le', b)])} {h[i]}")
                out.append(f"{name}_bucket{self._l(labels, [('le', '+Inf')])} {h[len(BUCKETS)]}")
                out.append(f"{name}_count{self._l(labels)} {h[len(BUCKETS)]}")
                out.append(f"{name}_sum{self._l(labels)} {h[-1]:.6f}")
        return "\n".join(out) + "\n"


METRICS = Metrics()


# ------------------------------------------------------------------ logging
class JsonFormatter(logging.Formatter):
    def format(self, r):
        d = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(r.created)) + f".{int(r.msecs):03d}Z",
             "level": r.levelname.lower(), "msg": r.getMessage(), "instance": INSTANCE}
        d.update(getattr(r, "fields", {}))
        try:
            d["request_id"] = g.request_id
        except RuntimeError:
            pass
        if r.exc_info:
            d["exc"] = self.formatException(r.exc_info)
        return json.dumps(d, default=str)


_log = logging.getLogger("homematch")


def setup_logging(app):
    if _log.handlers:
        return
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    _log.addHandler(h)
    if os.getenv("LOG_FILE"):
        fh = logging.FileHandler(os.environ["LOG_FILE"])
        fh.setFormatter(JsonFormatter())
        _log.addHandler(fh)
    _log.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
    _log.propagate = False


def log_event(event, level="info", **fields):
    """Business / security event, e.g. log_event('booking.created', booking=12, customer=3)."""
    _log.log(getattr(logging, level.upper(), logging.INFO), event, extra={"fields": fields})
    METRICS.inc("hm_events_total", event=event)


# ------------------------------------------------------------------ Flask wiring
def init_observability(app):
    setup_logging(app)

    @app.before_request
    def _start():
        g.t0 = time.perf_counter()
        g.request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]

    @app.after_request
    def _done(r):
        t0 = getattr(g, "t0", None)
        if t0 is not None:
            dt = time.perf_counter() - t0
            ep = request.url_rule.rule if request.url_rule else "unmatched"
            METRICS.inc("hm_http_requests_total", method=request.method, endpoint=ep, status=r.status_code)
            METRICS.observe("hm_http_request_seconds", dt, endpoint=ep)
            if request.path not in ("/healthz", "/metrics") and not request.path.startswith("/static/"):
                _log.info("request", extra={"fields": dict(method=request.method, path=request.path, status=r.status_code,
                                                           ms=round(dt * 1000, 1), uid=getattr(g, "uid", None),
                                                           ip=request.headers.get("X-Real-IP") or request.remote_addr)})
        r.headers["X-Request-ID"] = getattr(g, "request_id", "")
        r.headers["X-Served-By"] = INSTANCE                  # shows which server behind the load balancer answered
        return r

    @app.get("/metrics")
    def metrics():
        token = os.getenv("METRICS_TOKEN")
        if not token:
            return jsonify(error="Not found."), 404
        if request.headers.get("Authorization") != f"Bearer {token}":
            return jsonify(error="Unauthorized."), 401
        from sqlalchemy import select, func
        from .extensions import db
        from .models import Booking, User, WorkerProfile, Payment
        lines = [METRICS.render()]
        for status, n in db.session.execute(select(Booking.status, func.count()).group_by(Booking.status)):
            lines.append(f'hm_bookings{{status="{status}"}} {n}')
        for role, n in db.session.execute(select(User.role, func.count()).group_by(User.role)):
            lines.append(f'hm_users{{role="{role}"}} {n}')
        lines.append(f"hm_workers_available {db.session.scalar(select(func.count()).select_from(WorkerProfile).where(WorkerProfile.available == True)) or 0}")  # noqa: E712
        for status, n in db.session.execute(select(Payment.status, func.count()).group_by(Payment.status)):
            lines.append(f'hm_payments{{status="{status}"}} {n}')
        return Response("\n".join(lines) + "\n", mimetype="text/plain; version=0.0.4")
