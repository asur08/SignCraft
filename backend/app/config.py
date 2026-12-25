"""Environment-driven configuration, validated at startup."""

import os
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urlparse

from cryptography.fernet import Fernet
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

DEV_SECRET = "dev-only-not-secret"
# ponytail: fixed dev key so local data survives restarts; production refuses to start with it
DEV_FERNET = "0" * 43 + "="


@dataclass(frozen=True)
class Config:
    env: str
    secret_key: str
    encryption_key: str
    database_url: str
    public_base_url: str
    integration_mode: str
    storage_backend: str
    storage_dir: Path
    s3_bucket: str
    s3_endpoint: str
    graph_version: str
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    platform_key_id: str
    platform_key_secret: str
    platform_webhook_secret: str
    plan_ids: dict
    alert_url: str = ""
    web_dir: Path = ROOT / "frontend" / "dist"
    run_worker: bool = True
    rate_limits: bool = True
    trial_days: int = 14

    @property
    def is_prod(self) -> bool:
        return self.env == "production"

    @property
    def is_sandbox(self) -> bool:
        return self.integration_mode == "sandbox"


def load_config(**overrides) -> Config:
    e = os.environ.get
    cfg = Config(
        env=e("APP_ENV", "development"),
        secret_key=e("SECRET_KEY") or DEV_SECRET,
        encryption_key=e("ENCRYPTION_KEY") or DEV_FERNET,
        database_url=e("DATABASE_URL", "postgresql+psycopg://signcraft@127.0.0.1:54329/signcraft"),
        public_base_url=e("PUBLIC_BASE_URL", "http://localhost:5173").rstrip("/"),
        integration_mode=e("INTEGRATION_MODE", "sandbox"),
        storage_backend=e("STORAGE_BACKEND", "local"),
        storage_dir=(ROOT / "backend" / e("STORAGE_DIR", "../storage")).resolve(),
        s3_bucket=e("S3_BUCKET", ""),
        s3_endpoint=e("S3_ENDPOINT_URL", ""),
        graph_version=e("META_GRAPH_VERSION", "v26.0"),
        llm_base_url=e("LLM_BASE_URL", "").rstrip("/"),
        llm_api_key=e("LLM_API_KEY", ""),
        llm_model=e("LLM_MODEL", ""),
        platform_key_id=e("PLATFORM_RAZORPAY_KEY_ID", ""),
        platform_key_secret=e("PLATFORM_RAZORPAY_KEY_SECRET", ""),
        platform_webhook_secret=e("PLATFORM_RAZORPAY_WEBHOOK_SECRET") or DEV_SECRET,
        plan_ids={"starter": e("RAZORPAY_PLAN_STARTER", ""), "pro": e("RAZORPAY_PLAN_PRO", "")},
        trial_days=int(e("TRIAL_DAYS", "14")),
        alert_url=e("ALERT_URL", ""),
    )
    cfg = replace(cfg, **overrides)
    Fernet(cfg.encryption_key)
    if cfg.integration_mode not in ("sandbox", "live"):
        raise RuntimeError("INTEGRATION_MODE must be sandbox or live")
    local_db = urlparse(cfg.database_url).hostname in ("localhost", "127.0.0.1", "::1", "db")
    if cfg.is_prod or not local_db:  # a forgotten APP_ENV must not run on dev secrets
        weak = [
            n
            for n, v, d in (
                ("SECRET_KEY", cfg.secret_key, DEV_SECRET),
                ("ENCRYPTION_KEY", cfg.encryption_key, DEV_FERNET),
                ("PLATFORM_RAZORPAY_WEBHOOK_SECRET", cfg.platform_webhook_secret, DEV_SECRET),
            )
            if v == d
        ]
        if weak:
            raise RuntimeError(f"Set these before running in production: {', '.join(weak)}")
    if cfg.is_prod and not cfg.is_sandbox and "TRUSTED_PROXY_HOPS" not in os.environ:
        raise RuntimeError("Set TRUSTED_PROXY_HOPS (0 if there is no proxy), so logged client IPs are right")
    if cfg.public_base_url == "auto" and (cfg.is_prod or not cfg.is_sandbox):
        raise RuntimeError("PUBLIC_BASE_URL=auto is only for demos; set the real https address")
    if cfg.is_prod and cfg.is_sandbox:
        raise RuntimeError("Set INTEGRATION_MODE=live in production; sandbox sends nothing")
    return cfg
