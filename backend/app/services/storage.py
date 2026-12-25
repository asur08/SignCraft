"""Object storage. Keys always start with the tenant id."""

import uuid
from pathlib import Path

from ..db import current_tenant_id
from ..errors import AppError
from .security import cfg

TYPES = {
    "pdf": "application/pdf",
    "svg": "image/svg+xml",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "zip": "application/zip",
    "webm": "audio/webm",
    "ogg": "audio/ogg",
    "m4a": "audio/mp4",
    "mp3": "audio/mpeg",
    "aac": "audio/aac",
    "amr": "audio/amr",
    "mp4": "video/mp4",
    "3gp": "video/3gpp",
    "ttf": "font/ttf",
    "otf": "font/otf",
    "bin": "application/octet-stream",
}


def ext_of(name: str) -> str:
    return (name or "").lower().rsplit(".", 1)[-1]


def content_type(key: str) -> str:
    return TYPES.get(ext_of(key), "application/octet-stream")


def _s3():
    import boto3  # only needed when STORAGE_BACKEND=s3

    return boto3.client("s3", endpoint_url=cfg().s3_endpoint or None)


def _local(key: str) -> Path:
    root = cfg().storage_dir.resolve()
    path = (root / key).resolve()
    if not path.is_relative_to(root):
        raise AppError("File not found", 404, "NOT_FOUND")
    return path


def save(data: bytes, folder: str, ext: str) -> str:
    if ext not in TYPES:
        raise AppError("This file type is not supported.")
    key = f"{current_tenant_id()}/{folder}/{uuid.uuid4().hex}.{ext}"
    if cfg().storage_backend == "s3":
        _s3().put_object(Bucket=cfg().s3_bucket, Key=key, Body=data, ContentType=content_type(key))
    else:
        path = _local(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return key


def load(key: str, tenant_id=None) -> bytes:
    owner = str(tenant_id or current_tenant_id())
    if not key.startswith(owner + "/") or ".." in key:
        raise AppError("File not found", 404, "NOT_FOUND")
    if cfg().storage_backend == "s3":
        return _s3().get_object(Bucket=cfg().s3_bucket, Key=key)["Body"].read()
    path = _local(key)
    if not path.is_file():
        raise AppError("File not found", 404, "NOT_FOUND")
    return path.read_bytes()
