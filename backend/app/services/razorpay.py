"""Razorpay payment links, subscriptions and UPI QR."""
import io
import secrets
from urllib.parse import quote, urlencode

import httpx
import segno

from ..errors import AppError
from .security import base_url, cfg, decrypt

API = "https://api.razorpay.com/v1"


def _post(path: str, key_id: str, secret: str, body: dict) -> dict:
    try:
        r = httpx.post(f"{API}{path}", auth=(key_id, secret), json=body, timeout=20)
        r.raise_for_status()
        return r.json()
    except httpx.HTTPError as exc:
        raise AppError("Razorpay did not accept the request. Check the keys in Agency settings.", 502,
                       "PAYMENT_PROVIDER") from exc


def own_link() -> tuple[str, str]:
    """(token, URL) of our own payment page."""
    token = f"plink_{secrets.token_urlsafe(18)}"
    return token, f"{base_url()}/pay/{token}"


def uses_razorpay(tenant) -> bool:
    return not cfg().is_sandbox and bool(tenant.razorpay_key_id)


def create_link(tenant, job, customer, amount, reference: str) -> tuple[str, str]:
    """(Razorpay's link id, Razorpay's page)."""
    data = _post("/payment_links", tenant.razorpay_key_id, decrypt(tenant.razorpay_key_secret_encrypted), {
        "amount": int(amount * 100), "currency": "INR", "reference_id": reference,
        "description": f"{job.job_number} {job.title}"[:200],
        "customer": {"name": customer.name, "contact": customer.phone_whatsapp},
        "notify": {"sms": False, "email": False}})
    return data["id"], data["short_url"]


def cancel_link(tenant, link_id: str) -> None:
    if not cfg().is_sandbox and tenant.razorpay_key_id:
        _post(f"/payment_links/{link_id}/cancel", tenant.razorpay_key_id,
              decrypt(tenant.razorpay_key_secret_encrypted), {})


def create_subscription(tenant, plan: str) -> tuple[str, str]:
    if cfg().is_sandbox:
        sub_id = f"sub_{secrets.token_urlsafe(12)}"
        return sub_id, ""
    if not cfg().plan_ids.get(plan):
        raise AppError("This plan is not on sale yet.", 503, "PLAN_UNAVAILABLE")
    data = _post("/subscriptions", cfg().platform_key_id, cfg().platform_key_secret, {
        "plan_id": cfg().plan_ids[plan], "total_count": 120, "notes": {"tenant_id": str(tenant.id), "plan": plan}})
    return data["id"], data["short_url"]


def upi_uri(tenant, amount, note: str) -> str:
    if not tenant.upi_id:
        return ""
    return "upi://pay?" + urlencode(
        {"pa": tenant.upi_id, "pn": tenant.name, "am": f"{amount:.2f}", "cu": "INR", "tn": note}, quote_via=quote)


def qr_svg(uri: str) -> str:
    if not uri:
        return ""
    buf = io.BytesIO()
    segno.make(uri, error="m").save(buf, kind="svg", scale=5, border=2, xmldecl=False)
    return buf.getvalue().decode()
