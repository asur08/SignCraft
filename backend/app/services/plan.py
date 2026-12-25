"""What a shop may do when its trial or subscription runs out: finish work in hand, but take no new jobs."""

from datetime import timedelta

from ..errors import AppError
from ..models import utcnow
from .security import cfg

GRACE = timedelta(days=7)  # after a failed charge, banks often succeed on a later try


def plans_on_sale() -> bool:
    return cfg().is_sandbox or any(cfg().plan_ids.values())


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
        "Your free trial has ended, so new jobs are paused. Work in hand still works. Contact us to choose a plan.",
        402,
        "TRIAL_ENDED",
    )
