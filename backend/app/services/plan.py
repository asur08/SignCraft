"""What a shop may do when its trial or subscription runs out: finish work in hand, but take no new jobs."""

from datetime import timedelta

from ..errors import AppError
from ..models import utcnow
from .security import cfg

GRACE = timedelta(days=7)  # after a payment is missed


def plans_on_sale() -> bool:
    """There is one plan, paid by hand. PLAN_ON_SALE=1 says it can be bought, so free trials may end."""
    return cfg().is_sandbox or cfg().plan_on_sale


def trial_over(tenant) -> bool:
    """No trial ends while there is nothing to buy."""
    return (
        tenant.subscription_plan == "trial"
        and tenant.trial_ends_at is not None
        and tenant.trial_ends_at <= utcnow()
        and plans_on_sale()
    )


def locked(tenant) -> bool:
    status = tenant.subscription_status
    if status == "past_due":
        return bool(tenant.past_due_since and utcnow() - tenant.past_due_since > GRACE)
    return status == "cancelled" or trial_over(tenant)


def require_open(tenant) -> None:
    if not locked(tenant):
        return
    if tenant.subscription_status in ("past_due", "cancelled"):
        raise AppError(
            "Your subscription is not active, so new jobs are paused. Work in hand still works. Contact us to renew.",
            402,
            "SUBSCRIPTION",
        )
    raise AppError(
        "Your free trial has ended, so new jobs are paused. Work in hand still works. Contact us to go on.",
        402,
        "TRIAL_ENDED",
    )
