"""Sending email / SMS from a background worker, with retries.

The web request only puts a small ENCRYPTED job on the queue and returns at once. A worker then calls the email server
or the SMS gateway (which can be slow or fail). On failure it retries with growing waits: 1 s, 3 s, 10 s, 30 s, 60 s.

Providers
  email : SMTP  (SMTP_HOST, SMTP_PORT=587, SMTP_USER, SMTP_PASSWORD, MAIL_FROM)  e.g. Gmail app password or AWS SES SMTP
  sms   : Twilio REST API  (TWILIO_SID, TWILIO_TOKEN, TWILIO_FROM)
  dev   : OTP_DEV_ECHO=1 writes the message (including the code) to the server log. For demos ONLY.
  tests : OTP_PROVIDER=capture keeps messages in memory (delivery.OUTBOX).
The code itself is never logged unless OTP_DEV_ECHO=1.
"""
import os
import re
import smtplib
import ssl
import time
from email.message import EmailMessage
import requests
from .observability import METRICS, log_event

RETRY_DELAYS = (1, 3, 10, 30, 60)
OUTBOX = []                      # used only when OTP_PROVIDER=capture


class NotConfigured(Exception):
    """Provider settings are missing: retrying will not help."""


def _phone(raw):
    d = re.sub(r"[^\d+]", "", raw or "")
    if d.startswith("+"):
        return d
    return "+91" + d[-10:] if len(re.sub(r"\D", "", d)) >= 10 else ""


def _email(to, subject, text):
    host = os.getenv("SMTP_HOST")
    if not host:
        raise NotConfigured("SMTP_HOST is not set")
    msg = EmailMessage()
    msg["Subject"], msg["To"] = subject, to
    msg["From"] = os.getenv("MAIL_FROM") or os.getenv("SMTP_USER", "no-reply@homematch.local")
    msg.set_content(text)
    port = int(os.getenv("SMTP_PORT", "587"))
    ctx = ssl.create_default_context()
    with (smtplib.SMTP_SSL(host, port, timeout=15, context=ctx) if port == 465 else smtplib.SMTP(host, port, timeout=15)) as s:
        if port != 465:
            s.starttls(context=ctx)
        if os.getenv("SMTP_USER"):
            s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
        s.send_message(msg)


def _sms(to, text):
    sid, token, sender = os.getenv("TWILIO_SID"), os.getenv("TWILIO_TOKEN"), os.getenv("TWILIO_FROM")
    if not (sid and token and sender):
        raise NotConfigured("Twilio settings are not set")
    number = _phone(to)
    if not number:
        raise NotConfigured("no valid phone number")
    r = requests.post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json", auth=(sid, token),
                      data={"To": number, "From": sender, "Body": text}, timeout=15)
    if r.status_code >= 500 or r.status_code == 429:
        raise RuntimeError(f"gateway busy ({r.status_code})")          # worth retrying
    if r.status_code >= 400:
        raise NotConfigured(f"gateway rejected the message ({r.status_code})")   # a retry will not fix it


def send(job):
    channel, to, subject, text = job["channel"], job["to"], job.get("subject", ""), job["text"]
    if os.getenv("OTP_DEV_ECHO") == "1":
        log_event("dev.message", level="warning", channel=channel, to=to, text=text)
        return
    if os.getenv("OTP_PROVIDER") == "capture":
        OUTBOX.append(dict(channel=channel, to=to, subject=subject, text=text))
        return
    (_sms if channel == "sms" else _email)(*((to, text) if channel == "sms" else (to, subject, text)))


def deliver_with_retry(job, sleep=time.sleep):
    """Run inside the worker. Returns True when sent."""
    for attempt, delay in enumerate((0,) + RETRY_DELAYS):
        if delay:
            sleep(delay)
        try:
            send(job)
            METRICS.inc("hm_delivery_total", channel=job["channel"], result="sent")
            log_event("message.delivered", channel=job["channel"], kind=job.get("kind", "otp"), attempt=attempt + 1)
            return True
        except NotConfigured as e:
            log_event("message.not_deliverable", level="error", channel=job["channel"], reason=str(e)[:120])
            break
        except Exception as e:
            METRICS.inc("hm_delivery_total", channel=job["channel"], result="retry")
            log_event("message.retry", level="warning", channel=job["channel"], attempt=attempt + 1, error=str(e)[:120])
    METRICS.inc("hm_delivery_total", channel=job["channel"], result="failed")
    log_event("message.failed", level="error", channel=job["channel"], kind=job.get("kind", "otp"))
    return False


# ------------------------------------------------------------------ message templates
def otp_job(channel, to, code, minutes):
    return dict(kind="otp", channel=channel, to=to, subject="Your HomeMatch verification code",
                text=(f"Your HomeMatch verification code is {code}. It expires in {minutes} minutes and works once. "
                      "Never share it with anyone. If you did not ask for it, ignore this message; your password is unchanged."))


def password_changed_job(email):
    return dict(kind="notice", channel="email", to=email, subject="Your HomeMatch password was changed",
                text=("Your HomeMatch password was just changed. If this was you, no action is needed. "
                      "If it was not you, reset your password again now and contact support."))
