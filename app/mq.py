"""Asynchronous processing with a message queue.

Two kinds of job leave the web request and run in the background:
  notification  store an in-app notification (after the booking transaction commits)
  message       send an OTP / security email or SMS through a gateway, with retries (see delivery.py)

Why: a slow SMS gateway or a broken notification store must never slow down or break the user's action.

Backends (choose with MQ_BACKEND):
  memory    (default) in-process queue + background threads. No extra server. Jobs are lost if the process dies.
  rabbitmq  durable queues + persistent messages + acknowledgements (RABBITMQ_URL, `pip install pika`).
  kafka     partitioned log keyed by user id (KAFKA_BROKERS, kafka-python).
For rabbitmq / kafka run the consumer as its own process:   flask --app wsgi consume

Delivery is AT-LEAST-ONCE. If the broker is unreachable the job goes to the in-process queue instead, so the user's
request still succeeds. Jobs of kind `message` are ENCRYPTED on the queue because they contain one-time codes.
"""
import json
import os
import queue
import threading
import time
from flask import current_app
from sqlalchemy import event
from sqlalchemy.orm import Session
from .observability import METRICS, log_event

TOPICS = {"notification": "notifications", "message": "outbound_messages"}
_state = {"mem": None, "thread": None, "producer": None}


# ------------------------------------------------------------------ the consumers' work
def store_notification(app, payload):
    from .extensions import db
    from .models import Notification
    with app.app_context(), Session(db.engine) as s:
        s.add(Notification(user_id=payload["user_id"], text=payload["text"][:200], link=payload.get("link", "")))
        s.commit()
    METRICS.inc("hm_mq_consumed_total", topic=TOPICS["notification"])


def run_message(app, payload):
    from . import delivery
    from .security import decrypt
    with app.app_context():
        job = json.loads(decrypt(payload["enc"]))
    METRICS.inc("hm_mq_consumed_total", topic=TOPICS["message"])
    delivery.deliver_with_retry(job)


HANDLERS = {"notification": store_notification, "message": run_message}


# ------------------------------------------------------------------ publishing
def publish(payload, kind="notification"):
    app = current_app._get_current_object()
    if kind == "message":
        from .security import encrypt
        payload = {"enc": encrypt(json.dumps(payload))}      # one-time codes never sit on the queue in plain text
    backend = os.getenv("MQ_BACKEND", "memory")
    try:
        if backend == "rabbitmq":
            _rabbit_publish(kind, payload)
        elif backend == "kafka":
            _kafka_publish(kind, payload)
        else:
            _memory_publish(app, kind, payload)
        METRICS.inc("hm_mq_published_total", topic=TOPICS[kind], backend=backend)
    except Exception as e:                                   # broker down -> degrade, do not fail the user's action
        METRICS.inc("hm_mq_fallback_total", topic=TOPICS[kind])
        log_event("mq.publish_failed", level="error", backend=backend, kind=kind, error=str(e)[:200])
        try:
            _memory_publish(app, kind, payload)              # in-process fallback: no extra DB connection held here
        except Exception as e2:
            log_event("mq.job_lost", level="error", kind=kind, error=str(e2)[:200])


def publish_message(job):
    """Queue an email/SMS job (dict with channel, to, subject, text)."""
    publish(job, kind="message")


def _memory_publish(app, kind, payload):
    if app.config.get("MQ_SYNC"):                            # tests: deterministic, no thread
        return HANDLERS[kind](app, payload)
    if _state["mem"] is None:
        _state["mem"] = queue.Queue(maxsize=10000)
    if _state["thread"] is None or not _state["thread"].is_alive():
        t = threading.Thread(target=_memory_worker, args=(app,), daemon=True, name="hm-mq")
        t.start()
        _state["thread"] = t
    _state["mem"].put_nowait((kind, payload))


def _memory_worker(app):
    q = _state["mem"]
    while True:
        kind, payload = q.get()
        if kind == "message":                                # may sleep between retries: give it its own thread
            threading.Thread(target=_safe, args=(app, kind, payload), daemon=True).start()
        else:
            _safe(app, kind, payload)


def _safe(app, kind, payload):
    for attempt in range(3):
        try:
            return HANDLERS[kind](app, payload)
        except Exception as e:
            time.sleep(.2 * (attempt + 1))
            if attempt == 2:
                log_event("mq.job_lost", level="error", kind=kind, error=str(e)[:200])


def _rabbit_publish(kind, payload):
    import pika
    conn = pika.BlockingConnection(pika.URLParameters(os.environ["RABBITMQ_URL"]))
    try:
        ch = conn.channel()
        ch.queue_declare(queue=TOPICS[kind], durable=True)
        ch.basic_publish("", TOPICS[kind], json.dumps(payload).encode(), pika.BasicProperties(delivery_mode=2))
    finally:
        conn.close()


def _kafka_publish(kind, payload):
    from kafka import KafkaProducer
    if _state["producer"] is None:
        _state["producer"] = KafkaProducer(bootstrap_servers=os.environ["KAFKA_BROKERS"].split(","),
                                           acks="all", retries=3, linger_ms=5)
    key = str(payload.get("user_id", "")).encode() or None
    _state["producer"].send(TOPICS[kind], key=key, value=json.dumps(payload).encode()).get(timeout=5)


# ------------------------------------------------------------------ standalone consumer (rabbitmq / kafka)
def run_consumer(app):
    backend = os.getenv("MQ_BACKEND", "memory")
    by_topic = {v: k for k, v in TOPICS.items()}
    if backend == "rabbitmq":
        import pika
        conn = pika.BlockingConnection(pika.URLParameters(os.environ["RABBITMQ_URL"]))
        ch = conn.channel()
        ch.basic_qos(prefetch_count=20)
        for topic in TOPICS.values():
            ch.queue_declare(queue=topic, durable=True)

            def on_msg(c, method, props, body, topic=topic):
                try:
                    HANDLERS[by_topic[topic]](app, json.loads(body))
                    c.basic_ack(method.delivery_tag)         # ack only AFTER the work is done
                except Exception as e:
                    log_event("mq.consume_failed", level="error", topic=topic, error=str(e)[:200])
                    c.basic_nack(method.delivery_tag, requeue=True)
            ch.basic_consume(topic, on_msg)
        print("consuming from RabbitMQ …")
        ch.start_consuming()
    elif backend == "kafka":
        from kafka import KafkaConsumer
        cons = KafkaConsumer(*TOPICS.values(), bootstrap_servers=os.environ["KAFKA_BROKERS"].split(","),
                             group_id="homematch-workers", enable_auto_commit=False, auto_offset_reset="earliest")
        print("consuming from Kafka …")
        for m in cons:
            HANDLERS[by_topic[m.topic]](app, json.loads(m.value))
            cons.commit()
    else:
        print("MQ_BACKEND=memory: the consumer already runs inside each web process. Nothing to do.")


# ------------------------------------------------------------------ transaction hooks (publish only what was committed)
@event.listens_for(Session, "after_commit")
def _publish_after_commit(session):
    for n in session.info.pop("notes", []):
        publish(n)


@event.listens_for(Session, "after_rollback")
def _drop_on_rollback(session):
    session.info.pop("notes", None)                          # rolled-back booking => no phantom notification
