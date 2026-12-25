"""All tables. Everything except Tenant is tenant-scoped."""

import secrets
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base

Money = Numeric(12, 2)
JOB_STATUSES = ("new", "designing", "proof_sent", "approved_production", "ready_pickup", "delivered", "cancelled")
CATEGORIES = ("flex_signage", "trophies_mementos", "uv_gifts", "laser_cutting", "print_stationery")
PRICING_TYPES = ("per_sqft", "tiered_unit", "sheet_laser", "custom_quote")
ROLES = ("owner", "designer", "counter_staff", "machine_operator")
MACHINE_TAGS = ("laser", "uv_print", "flex_eco", "framing")
QUOTE_SOURCES = ("whatsapp_bot", "counter", "enquiry_form")
ENQUIRY_STATUSES = ("new", "quoted", "closed")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def one_of(col: str, values) -> CheckConstraint:
    return CheckConstraint(f"{col} IN ({', '.join(repr(v) for v in values)})", name=f"ck_{col}")


class Timestamps:
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, server_default=func.now()
    )


class TenantScoped(Timestamps):
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), index=True, nullable=False
    )


def parent(col: str, table: str) -> ForeignKeyConstraint:
    """Composite FK: the parent row must belong to the same tenant."""
    return ForeignKeyConstraint(["tenant_id", col], [f"{table}.tenant_id", f"{table}.id"])


def own_key() -> UniqueConstraint:
    return UniqueConstraint("tenant_id", "id")


class Tenant(Timestamps, Base):
    __tablename__ = "tenants"
    name: Mapped[str] = mapped_column(String(160))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    tagline: Mapped[str] = mapped_column(String(200), default="")
    owner_name: Mapped[str] = mapped_column(String(120), default="")
    phone: Mapped[str] = mapped_column(String(20), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    address: Mapped[str] = mapped_column(Text, default="")
    shop_hours: Mapped[str] = mapped_column(String(160), default="")
    google_maps_url: Mapped[str] = mapped_column(String(500), default="")
    google_review_url: Mapped[str] = mapped_column(String(500), default="")
    gstin: Mapped[str] = mapped_column(String(20), default="")
    # GSTIN under the composition scheme: no GST is collected and bills are bills of supply.
    gst_composition: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    upi_id: Mapped[str] = mapped_column(String(100), default="")
    logo_key: Mapped[str] = mapped_column(String(500), default="", server_default="")  # our own copy
    primary_color: Mapped[str] = mapped_column(String(9), default="#0B6E99")
    whatsapp_phone_number_id: Mapped[str] = mapped_column(String(60), default="")
    whatsapp_access_token_encrypted: Mapped[str] = mapped_column(Text, default="")
    whatsapp_app_secret_encrypted: Mapped[str] = mapped_column(Text, default="")
    whatsapp_verify_token_encrypted: Mapped[str] = mapped_column(Text, default="")
    razorpay_key_id: Mapped[str] = mapped_column(String(60), default="")
    razorpay_key_secret_encrypted: Mapped[str] = mapped_column(Text, default="")
    razorpay_webhook_secret_encrypted: Mapped[str] = mapped_column(Text, default="")
    # One paid plan, collected by hand; an operator changes these with `python -m app.admin set-plan`.
    subscription_plan: Mapped[str] = mapped_column(String(20), default="trial")
    subscription_status: Mapped[str] = mapped_column(String(20), default="active")
    # Self-serve signups get an end date; empty means no limit (pilot and demo shops).
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    past_due_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # the last payment did not come
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    font_url: Mapped[str] = mapped_column(String(500), default="", server_default="")
    font_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    whatsapp_business_id: Mapped[str] = mapped_column(String(60), default="", server_default="")
    next_credit_number: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    credit_fy: Mapped[str] = mapped_column(String(7), default="", server_default="")
    next_quote_number: Mapped[int] = mapped_column(Integer, default=1001)
    next_job_number: Mapped[int] = mapped_column(Integer, default=1001)
    next_invoice_number: Mapped[int] = mapped_column(Integer, default=1001)
    invoice_fy: Mapped[str] = mapped_column(
        String(7), default="", server_default=""
    )  # invoice numbers restart each April
    __table_args__ = (
        one_of("subscription_plan", ("trial", "paid")),
        one_of("subscription_status", ("active", "pending", "past_due", "cancelled")),
    )


class User(TenantScoped, Base):
    __tablename__ = "users"
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(30))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # Raised on a password change or removal, which ends every other logged-in session.
    session_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    __table_args__ = (own_key(), one_of("role", ROLES))


class RateCardItem(TenantScoped, Base):
    __tablename__ = "rate_card_items"
    category: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    pricing_type: Mapped[str] = mapped_column(String(20))
    base_rate: Mapped[Decimal] = mapped_column(Money, default=0)
    min_chargeable_units: Mapped[Decimal] = mapped_column(Money, default=0)
    material_multiplier: Mapped[Decimal] = mapped_column(Numeric(6, 3), default=1)
    setup_fee: Mapped[Decimal] = mapped_column(Money, default=0)
    tier_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    addons_json: Mapped[list] = mapped_column(JSONB, default=list)
    gst_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=18)
    hsn_code: Mapped[str] = mapped_column(String(8), default="", server_default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Off: the WhatsApp bot collects the details and staff check the price before it goes out.
    instant_price: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Pieces in one priced unit, such as a box of 100 cards. Customers ask in pieces; the rate is per pack.
    pack_size: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    aliases: Mapped[str] = mapped_column(String(300), default="", server_default="")  # other names customers use
    __table_args__ = (
        own_key(),
        one_of("category", CATEGORIES),
        one_of("pricing_type", PRICING_TYPES),
        CheckConstraint("pack_size > 0", name="ck_pack_size"),
    )


class Customer(TenantScoped, Base):
    __tablename__ = "customers"
    name: Mapped[str] = mapped_column(String(160))
    company_name: Mapped[str] = mapped_column(String(160), default="")
    phone_whatsapp: Mapped[str] = mapped_column(String(20), index=True)
    email: Mapped[str] = mapped_column(String(200), default="")
    gstin: Mapped[str] = mapped_column(String(20), default="")
    address: Mapped[str] = mapped_column(Text, default="", server_default="")
    state_code: Mapped[str] = mapped_column(String(2), default="", server_default="")  # GST state code, e.g. 32
    total_orders: Mapped[int] = mapped_column(Integer, default=0)
    total_spend: Mapped[Decimal] = mapped_column(Money, default=0)
    __table_args__ = (own_key(), UniqueConstraint("tenant_id", "phone_whatsapp"))


class Quote(TenantScoped, Base):
    __tablename__ = "quotes"
    quote_number: Mapped[str] = mapped_column(String(30))
    customer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    line_items_json: Mapped[list] = mapped_column(JSONB, default=list)
    subtotal: Mapped[Decimal] = mapped_column(Money, default=0)
    gst_amount: Mapped[Decimal] = mapped_column(Money, default=0)
    total_amount: Mapped[Decimal] = mapped_column(Money, default=0)
    pdf_url: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(20), default="draft")
    source: Mapped[str] = mapped_column(String(20), default="counter")
    __table_args__ = (
        own_key(),
        UniqueConstraint("tenant_id", "quote_number"),
        parent("customer_id", "customers"),
        one_of("status", ("draft", "sent", "converted", "expired")),
        one_of("source", QUOTE_SOURCES),
    )


class Job(TenantScoped, Base):
    __tablename__ = "jobs"
    job_number: Mapped[str] = mapped_column(String(30))
    customer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    quote_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40))
    machine_tag: Mapped[str | None] = mapped_column(String(30))
    specifications_text: Mapped[str] = mapped_column(Text, default="")
    hsn_code: Mapped[str] = mapped_column(String(8), default="", server_default="")  # for jobs made without a quote
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(30), default="new", index=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    total_amount: Mapped[Decimal] = mapped_column(Money, default=0)
    gst_amount: Mapped[Decimal] = mapped_column(Money, default=0)
    amount_paid: Mapped[Decimal] = mapped_column(Money, default=0)
    balance_due: Mapped[Decimal] = mapped_column(Money, default=0)
    payment_status: Mapped[str] = mapped_column(String(20), default="unpaid")
    on_credit: Mapped[bool] = mapped_column(Boolean, default=False)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invoice_number: Mapped[str | None] = mapped_column(String(30))
    invoice_pdf_url: Mapped[str] = mapped_column(String(500), default="")
    # Set once, on the day the bill is made. The bill is never made again.
    invoiced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invoice_json: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    cancelled_bills_json: Mapped[list] = mapped_column(
        JSONB, default=list, server_default="[]"
    )  # with their credit notes
    files_json: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")  # kept files that are not proofs
    request_key: Mapped[str | None] = mapped_column(
        String(64)
    )  # one per "New job" form, so a retry cannot save it twice
    assigned_to_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    contact_name: Mapped[str] = mapped_column(String(160), default="", server_default="")  # someone else on this number
    track_token: Mapped[str] = mapped_column(String(40), unique=True, default=lambda: secrets.token_urlsafe(24))
    ready_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # the pickup message goes once
    __table_args__ = (
        own_key(),
        UniqueConstraint("tenant_id", "job_number"),
        UniqueConstraint("tenant_id", "invoice_number"),
        UniqueConstraint("tenant_id", "request_key"),
        parent("customer_id", "customers"),
        parent("quote_id", "quotes"),
        parent("assigned_to_user_id", "users"),
        one_of("status", JOB_STATUSES),
        one_of("category", CATEGORIES),
        one_of("payment_status", ("unpaid", "partial", "paid")),
        Index("ix_jobs_customer", "tenant_id", "customer_id"),
        Index("ix_jobs_board", "tenant_id", "status", "due_at"),
        CheckConstraint("balance_due = GREATEST(total_amount - amount_paid, 0)", name="ck_balance"),
        CheckConstraint("total_amount >= 0 AND amount_paid >= 0 AND balance_due >= 0", name="ck_amounts"),
    )


class ArtworkVersion(TenantScoped, Base):
    __tablename__ = "artwork_versions"
    job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    version_number: Mapped[int] = mapped_column(Integer)
    source_file_url: Mapped[str] = mapped_column(String(500), default="")
    proof_watermarked_url: Mapped[str] = mapped_column(String(500), default="")
    proof_pages_json: Mapped[list] = mapped_column(JSONB, default=list)
    print_ready_pdf_url: Mapped[str] = mapped_column(String(500), default="")
    print_ready_svg_url: Mapped[str] = mapped_column(String(500), default="")
    artwork_hash: Mapped[str] = mapped_column(String(64), default="")
    is_bulk_merge: Mapped[bool] = mapped_column(Boolean, default=False)
    bulk_row_count: Mapped[int] = mapped_column(Integer, default=0)
    approval_token: Mapped[str] = mapped_column(String(80), unique=True)
    approval_status: Mapped[str] = mapped_column(String(30), default="pending")
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_ip: Mapped[str] = mapped_column(String(64), default="")
    approved_user_agent: Mapped[str] = mapped_column(String(400), default="")
    # Filled when staff record a yes given by phone or across the counter, not on the client's own page.
    approved_by: Mapped[str] = mapped_column(String(120), default="", server_default="")
    approved_note: Mapped[str] = mapped_column(String(400), default="", server_default="")
    # The list and settings a set of name plates was made from, so the customer can correct a name.
    merge_json: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    client_feedback: Mapped[str] = mapped_column(Text, default="")
    feedback_attachment_url: Mapped[str] = mapped_column(String(500), default="")
    __table_args__ = (
        own_key(),
        UniqueConstraint("job_id", "version_number"),
        parent("job_id", "jobs"),
        one_of("approval_status", ("pending", "approved", "changes_requested")),
    )


class ProofAuditEvent(TenantScoped, Base):
    """Append-only; a Postgres trigger rejects UPDATE and DELETE."""

    __tablename__ = "proof_audit_events"
    artwork_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    action: Mapped[str] = mapped_column(String(30))
    client_ip: Mapped[str] = mapped_column(String(64))
    user_agent: Mapped[str] = mapped_column(String(400))
    artwork_version_hash: Mapped[str] = mapped_column(String(64))
    note: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (parent("artwork_version_id", "artwork_versions"),)


class Payment(TenantScoped, Base):
    __tablename__ = "payments"
    job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    payment_type: Mapped[str] = mapped_column(String(20))
    payment_mode: Mapped[str] = mapped_column(String(20))
    razorpay_payment_link_id: Mapped[str | None] = mapped_column(String(60), unique=True)
    razorpay_payment_id: Mapped[str | None] = mapped_column(String(60), unique=True)
    link_url: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    request_key: Mapped[str | None] = mapped_column(String(64))  # one per payment form, so a retry cannot count twice
    note: Mapped[str] = mapped_column(Text, default="", server_default="")
    recorded_by: Mapped[str] = mapped_column(String(120), default="", server_default="")
    # A wrong entry is voided with a reason, never deleted.
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voided_by: Mapped[str] = mapped_column(String(120), default="", server_default="")
    void_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    receipt_pdf_url: Mapped[str] = mapped_column(String(500), default="", server_default="")
    provider_url: Mapped[str] = mapped_column(String(500), default="", server_default="")  # Razorpay's own page
    __table_args__ = (
        parent("job_id", "jobs"),
        UniqueConstraint("tenant_id", "request_key"),
        CheckConstraint("amount > 0", name="ck_amount_positive"),
        CheckConstraint("status <> 'captured' OR paid_at IS NOT NULL", name="ck_captured_paid_at"),
        one_of("payment_type", ("advance", "balance", "full", "refund")),
        one_of("payment_mode", ("upi_link", "upi_qr", "cash", "card", "bank_transfer")),
        one_of("status", ("pending", "captured", "cancelled", "voided")),
    )


class WhatsAppSession(TenantScoped, Base):
    __tablename__ = "whatsapp_sessions"
    # The chat's address: a phone number, or Meta's user ID ("IN.abc") when the customer hides their number.
    customer_phone: Mapped[str] = mapped_column(String(160))
    contact_phone: Mapped[str] = mapped_column(String(20), default="", server_default="")  # typed by such a customer
    provider_user_id: Mapped[str] = mapped_column(String(160), default="", server_default="")  # Meta's ID, once known
    customer_name: Mapped[str] = mapped_column(String(160), default="")
    current_state: Mapped[str] = mapped_column(String(30), default="menu")
    collected_data_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    last_message_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_staff_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    needs_reply: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # a person must answer
    __table_args__ = (UniqueConstraint("tenant_id", "customer_phone"),)


class WhatsAppMessage(TenantScoped, Base):
    __tablename__ = "whatsapp_messages"
    customer_phone: Mapped[str] = mapped_column(String(160), index=True)
    direction: Mapped[str] = mapped_column(String(10))
    kind: Mapped[str] = mapped_column(String(20), default="text")
    body: Mapped[str] = mapped_column(Text, default="")
    payload_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    provider_message_id: Mapped[str | None] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(20), default="sent")
    __table_args__ = (
        UniqueConstraint("tenant_id", "provider_message_id"),
        Index("ix_messages_thread", "tenant_id", "customer_phone", "created_at"),
    )


class ChangeLog(TenantScoped, Base):
    """Who edited a job or a customer, and what it said before."""

    __tablename__ = "change_log"
    job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    customer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    by_name: Mapped[str] = mapped_column(String(120))
    changes_json: Mapped[list] = mapped_column(JSONB)
    __table_args__ = (
        parent("job_id", "jobs"),
        parent("customer_id", "customers"),
        Index("ix_change_log_job", "tenant_id", "job_id", "created_at"),
    )


class Notification(TenantScoped, Base):
    __tablename__ = "notifications"
    kind: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    chat: Mapped[str] = mapped_column(String(160), default="", server_default="")  # opens this conversation
    read_by_json: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")  # user ids
    __table_args__ = (Index("ix_notifications_recent", "tenant_id", "created_at"),)


class BackgroundTask(TenantScoped, Base):
    __tablename__ = "background_tasks"
    kind: Mapped[str] = mapped_column(String(40))
    payload_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (
        Index("ix_tasks_due", "run_at", postgresql_where=text("status = 'queued'")),
        Index(
            "ix_tasks_review",
            "tenant_id",
            text("(payload_json ->> 'job_id')"),
            unique=True,
            postgresql_where=text("kind = 'review_request'"),
        ),
    )


class Enquiry(TenantScoped, Base):
    """A customer's request from the shop's public order form. No price until staff turn it into a quote."""

    __tablename__ = "enquiries"
    customer_name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(20))
    category: Mapped[str | None] = mapped_column(String(40))
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    item_name: Mapped[str] = mapped_column(String(160), default="")  # as the customer saw it
    width: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    height: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    unit: Mapped[str] = mapped_column(String(10), default="")
    size: Mapped[str] = mapped_column(String(60), default="")
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str] = mapped_column(Text, default="")
    attachment_url: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(20), default="new")
    quote_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    client_ip: Mapped[str] = mapped_column(String(64), default="")
    __table_args__ = (
        own_key(),
        parent("item_id", "rate_card_items"),
        parent("quote_id", "quotes"),
        one_of("status", ENQUIRY_STATUSES),
        CheckConstraint(
            "category IS NULL OR category IN (" + ", ".join(repr(c) for c in CATEGORIES) + ")", name="ck_category"
        ),
        Index("ix_enquiries_inbox", "tenant_id", "status", "created_at"),
        Index("ix_enquiries_phone", "tenant_id", "phone", "created_at"),
    )
