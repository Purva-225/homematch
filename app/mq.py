"""Asynchronous processing with a message queue.

Why: sending a notification must never slow down or break a booking. The booking transaction commits first
(strong consistency), then a small message is published and a consumer stores it (eventual consistency).

Backends (choose with MQ_BACKEND):
  memory    (default) in-process queue + background thread. No extra server. Messages are lost if the process dies.
  rabbitmq  durable queue + persistent messages + acknowledgements (needs RABBITMQ_URL, `pip install pika`).
  kafka     partitioned log keyed by user id so one user's events stay in order (needs KAFKA_BROKERS, kafka-python).
For rabbitmq / kafka run the consumer as its own process:   flask --app wsgi consume

Delivery is AT-LEAST-ONCE: a crash between "store" and "ack" can show the same notification twice. That is the
deliberate trade-off for never losing one. If the broker is unreachable we write the notification directly (fallback)
so availability is preserved.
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

TOPIC = "notifications"
_state = {"mem": None, "thread": None, "producer": None}


# ------------------------------------------------------------------ the consumer's work
def store_notification(app, payload):
    """Idempotent enough for display: one row per message. Uses its own short session (never the request's)."""
    from .extensions import db
    from .models import Notification
    with app.app_context(), Session(db.engine) as s:
        s.add(Notification(user_id=payload["user_id"], text=payload["text"][:200], link=payload.get("link", "")))
        s.commit()
    METRICS.inc("hm_mq_consumed_total", topic=TOPIC)


# ------------------------------------------------------------------ publishing
def publish(payload):
    app = current_app._get_current_object()
    backend = os.getenv("MQ_BACKEND", "memory")
    try:
        if backend == "rabbitmq":
            _rabbit_publish(payload)
        elif backend == "kafka":
            _kafka_publish(payload)
        else:
            _memory_publish(app, payload)
        METRICS.inc("hm_mq_published_total", topic=TOPIC, backend=backend)
    except Exception as e:                                   # broker down -> degrade, do not fail the user's action
        METRICS.inc("hm_mq_fallback_total", topic=TOPIC)
        log_event("mq.publish_failed", level="error", backend=backend, error=str(e)[:200])
        try:
            _memory_publish(app, payload)                    # in-process fallback queue: no extra DB connection held here
        except Exception as e2:
            log_event("notification.lost", level="error", error=str(e2)[:200])


def _memory_publish(app, payload):
    if app.config.get("MQ_SYNC"):                            # tests: deterministic, no thread
        return store_notification(app, payload)
    if _state["mem"] is None:
        _state["mem"] = queue.Queue(maxsize=10000)
    if _state["thread"] is None or not _state["thread"].is_alive():
        t = threading.Thread(target=_memory_worker, args=(app,), daemon=True, name="hm-mq")
        t.start()
        _state["thread"] = t
    _state["mem"].put_nowait(payload)


def _memory_worker(app):
    q = _state["mem"]
    while True:
        payload = q.get()
        for attempt in range(3):
            try:
                store_notification(app, payload)
                break
            except Exception as e:
                time.sleep(.2 * (attempt + 1))
                if attempt == 2:
                    log_event("notification.lost", level="error", error=str(e)[:200])


def _rabbit_publish(payload):
    import pika
    conn = pika.BlockingConnection(pika.URLParameters(os.environ["RABBITMQ_URL"]))
    try:
        ch = conn.channel()
        ch.queue_declare(queue=TOPIC, durable=True)
        ch.basic_publish("", TOPIC, json.dumps(payload).encode(), pika.BasicProperties(delivery_mode=2))
    finally:
        conn.close()


def _kafka_publish(payload):
    from kafka import KafkaProducer
    if _state["producer"] is None:
        _state["producer"] = KafkaProducer(bootstrap_servers=os.environ["KAFKA_BROKERS"].split(","),
                                           acks="all", retries=3, linger_ms=5)
    _state["producer"].send(TOPIC, key=str(payload["user_id"]).encode(), value=json.dumps(payload).encode()).get(timeout=5)


# ------------------------------------------------------------------ standalone consumer (rabbitmq / kafka)
def run_consumer(app):
    backend = os.getenv("MQ_BACKEND", "memory")
    if backend == "rabbitmq":
        import pika
        conn = pika.BlockingConnection(pika.URLParameters(os.environ["RABBITMQ_URL"]))
        ch = conn.channel()
        ch.queue_declare(queue=TOPIC, durable=True)
        ch.basic_qos(prefetch_count=20)

        def on_msg(c, method, props, body):
            try:
                store_notification(app, json.loads(body))
                c.basic_ack(method.delivery_tag)             # ack only AFTER it is stored
            except Exception as e:
                log_event("mq.consume_failed", level="error", error=str(e)[:200])
                c.basic_nack(method.delivery_tag, requeue=True)
        ch.basic_consume(TOPIC, on_msg)
        print("consuming from RabbitMQ …")
        ch.start_consuming()
    elif backend == "kafka":
        from kafka import KafkaConsumer
        cons = KafkaConsumer(TOPIC, bootstrap_servers=os.environ["KAFKA_BROKERS"].split(","), group_id="homematch-notify",
                             enable_auto_commit=False, auto_offset_reset="earliest")
        print("consuming from Kafka …")
        for m in cons:
            store_notification(app, json.loads(m.value))
            cons.commit()                                    # commit offset only after the row is stored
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
