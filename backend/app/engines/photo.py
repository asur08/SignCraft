"""iPhone photos (HEIC) as ordinary JPEGs."""

import io

import pillow_heif
from PIL import Image, ImageOps

from ..errors import AppError

LONGEST = 4000


def to_jpeg(data: bytes) -> bytes:
    pillow_heif.register_heif_opener()
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img).convert("RGB")
    except Exception:
        raise AppError("This iPhone photo could not be read. Send it as a JPEG.")
    img.thumbnail((LONGEST, LONGEST))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()


def logo_png(data: bytes) -> bytes:
    """A shop logo, small enough for every page and bill, with its see-through parts kept."""
    try:
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > 40_000_000:
            raise ValueError
        img = ImageOps.exif_transpose(img).convert("RGBA")
    except Exception:
        raise AppError("This picture could not be read. Use a PNG or JPEG under 40 megapixels.")
    box = img.getchannel("A").getbbox()
    img = img.crop(box) if box else img
    img.thumbnail((900, 400))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()
