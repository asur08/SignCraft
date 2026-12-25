"""Secret encryption and signed download links."""

import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app, has_request_context, request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from ..errors import AppError

LINK_MAX_AGE = 60 * 60 * 24 * 14


def cfg():
    return current_app.config["SC"]


def base_url() -> str:
    """Address for links we hand out. "auto" (demos only) uses whatever address the page was opened on."""
    if cfg().public_base_url != "auto":
        return cfg().public_base_url
    return request.url_root.rstrip("/") if has_request_context() else "http://localhost:8000"


def encrypt(value: str) -> str:
    return Fernet(cfg().encryption_key).encrypt(value.encode()).decode() if value else ""


def decrypt(value: str) -> str:
    if not value:
        return ""
    try:
        return Fernet(cfg().encryption_key).decrypt(value.encode()).decode()
    except InvalidToken:
        raise AppError("A saved key can no longer be read. Enter it again in Shop settings.", 500, "KEY_UNREADABLE")


def valid_hmac(secret: str, body: bytes, signature: str) -> bool:
    if not secret or not signature:
        return False
    return hmac.compare_digest(hmac.new(secret.encode(), body, hashlib.sha256).hexdigest(), signature)


def _links():
    return URLSafeTimedSerializer(cfg().secret_key, salt="file-link")


def public_file_url(key: str) -> str:
    return f"{base_url()}/api/public/files/{_links().dumps(key)}"


def read_file_token(token: str) -> str:
    try:
        return _links().loads(token, max_age=LINK_MAX_AGE)
    except BadSignature:
        raise AppError("This link has expired. Ask the shop for a new one.", 404, "NOT_FOUND")


def _resets():
    return URLSafeTimedSerializer(cfg().secret_key, salt="password-reset")


def reset_url(user) -> str:
    """Works for one day and one use: a new password raises the session version it names."""
    return f"{cfg().public_base_url}/reset/{_resets().dumps([str(user.id), user.session_version])}"


def read_reset_token(token: str) -> tuple[str, int]:
    try:
        user_id, version = _resets().loads(token, max_age=60 * 60 * 24)
        return user_id, version
    except (BadSignature, ValueError):
        raise AppError("This link was already used or is too old. Ask for a new one.", 404, "LINK_USED")
