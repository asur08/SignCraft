"""The message wording a shop must get approved at Meta, so it can write first to a customer.

The numbers match the values each message is sent with; keep them in step with the `params` in the code."""

import httpx

from ..errors import AppError
from .security import cfg, decrypt

TEMPLATES = {
    "estimate_ready": "Hi {{1}}, your estimate {{2}} is {{3}}. See it here: {{4}} . Reply yes to confirm.",
    "advance_due": "Order {{1}} is confirmed. Please pay the advance of {{2}} here: {{3}} . Thank you!",
    "proof_ready": "Hi {{1}}, the proof for {{2}} is ready. Please check and approve it here: {{3}} . Thank you!",
    "proof_approved": "Approved: {{1}}. We will start work on {{2}} soon. Thank you!",
    "order_ready": "Hi {{1}}, your order {{2}} is ready for pickup. Balance due: {{3}}. Payment: {{4}} . Thank you!",
    "payment_received": "We received {{1}} for {{2}}. Thank you!",
    "balance_due": "Hi {{1}}, {{2}} is due for order {{3}}. Pay by UPI here: {{4}} . Thank you!",
    "bill_ready": "Hi {{1}}, here is your bill {{2}} for {{3}}: {{4}} . Thank you!",
    "order_link": "Hi {{1}}, follow your order {{2}} here: {{3}} . Thank you!",
    "order_late": "Hi {{1}}, your order {{2}} is taking a little longer. We will message you when it is ready.",
    "review_request": "Hi {{1}}, thank you for choosing {{2}}! A short review helps us a lot: {{3}} . See you again.",
}


def check(tenant) -> dict[str, str]:
    """What Meta says about each one: approved, waiting, refused or missing."""
    if not (tenant.whatsapp_business_id and tenant.whatsapp_access_token_encrypted):
        raise AppError("Save the WhatsApp Business account ID and access token first.")
    try:
        r = httpx.get(
            f"https://graph.facebook.com/{cfg().graph_version}/{tenant.whatsapp_business_id}/message_templates",
            params={"fields": "name,status", "limit": 200},
            timeout=20,
            headers={"Authorization": f"Bearer {decrypt(tenant.whatsapp_access_token_encrypted)}"},
        )
        r.raise_for_status()
        found = {t["name"]: t["status"] for t in r.json()["data"]}
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        raise AppError("Meta did not answer the check. Look at the account ID and access token.", 502, "META")
    words = {"APPROVED": "approved", "PENDING": "waiting", "REJECTED": "refused"}
    return {name: words.get(found.get(name), "missing" if name not in found else "waiting") for name in TEMPLATES}
