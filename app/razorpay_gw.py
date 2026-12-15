"""Thin Razorpay client: create an order, build the hosted-checkout form, verify signatures, refund. Uses only HTTPS + HMAC.

Nothing here trusts the browser: a payment counts only after the signature on it checks out (return link) or the signed
webhook arrives. Keys come from the environment (RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET / RAZORPAY_WEBHOOK_SECRET).
"""
import hmac
import hashlib
import requests
from flask import current_app

API = "https://api.razorpay.com/v1"
CHECKOUT = "https://api.razorpay.com/v1/checkout/embedded"


class GatewayError(Exception):
    pass


def _cfg(k):
    return current_app.config.get(k, "") or ""


def enabled():
    return bool(_cfg("RAZORPAY_KEY_ID") and _cfg("RAZORPAY_KEY_SECRET"))


def _call(method, path, payload=None):
    try:
        r = requests.request(method, API + path, json=payload, auth=(_cfg("RAZORPAY_KEY_ID"), _cfg("RAZORPAY_KEY_SECRET")), timeout=12)
    except requests.RequestException:
        raise GatewayError("The payment service is not reachable right now. Please try again.")
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code >= 400:
        raise GatewayError((data.get("error") or {}).get("description") or "The payment service refused this request.")
    return data


def create_order(amount_rupees, receipt, notes):
    """Amounts go to Razorpay in paise."""
    return _call("POST", "/orders", dict(amount=int(amount_rupees) * 100, currency="INR", receipt=receipt[:40], notes=notes, payment_capture=1))


def checkout_form(order_id, name, email, phone, callback_url, cancel_url):
    """Fields for Razorpay's hosted checkout. The browser POSTs them to CHECKOUT, pays there, and Razorpay sends the customer back to callback_url."""
    f = dict(key_id=_cfg("RAZORPAY_KEY_ID"), order_id=order_id, name="HomeMatch", description="Monthly salary, held safely until you confirm the work",
             callback_url=callback_url, cancel_url=cancel_url, **{"prefill[name]": name, "prefill[email]": email})
    if phone:
        f["prefill[contact]"] = phone
    return dict(action=CHECKOUT, fields=f)


def _sign(secret, msg):
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


def verify_payment(order_id, payment_id, signature):
    secret = _cfg("RAZORPAY_KEY_SECRET")
    if not (secret and order_id and payment_id and signature):
        return False
    return hmac.compare_digest(_sign(secret, f"{order_id}|{payment_id}".encode()), signature)


def verify_webhook(raw, signature):
    secret = _cfg("RAZORPAY_WEBHOOK_SECRET")
    return bool(secret and signature) and hmac.compare_digest(_sign(secret, raw), signature)


def refund(payment_id, amount_rupees, notes=None):
    return _call("POST", f"/payments/{payment_id}/refund", dict(amount=int(amount_rupees) * 100, notes=notes or {}, speed="normal"))
