"""Blurry logo to clean one-colour vector."""

import io

import numpy as np
import potrace
from PIL import Image, ImageFilter, ImageOps

from ..errors import AppError
from . import svgtools as S

TRACE_PX = 1400


def otsu(gray: np.ndarray) -> int:
    hist = np.bincount(gray.ravel(), minlength=256).astype(float)
    w = np.cumsum(hist)
    m = np.cumsum(hist * np.arange(256))
    with np.errstate(divide="ignore", invalid="ignore"):
        between = (m[-1] * w / w[-1] - m) ** 2 / (w * (w[-1] - w))
    return int(np.nanargmax(np.where(np.isfinite(between), between, -1)))


def vectorize(data: bytes, invert: bool = False, threshold: int | None = None) -> dict:
    try:
        img = Image.open(io.BytesIO(data))
        if img.format not in ("PNG", "JPEG", "WEBP"):
            raise ValueError
        if img.width * img.height > 40_000_000:
            raise AppError("Image is too large. Use one under 40 megapixels.")
        rgba = ImageOps.exif_transpose(img).convert("RGBA")
    except AppError:
        raise
    except Exception:
        raise AppError("Upload a PNG, JPEG or WebP image.")
    flat = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba).convert("RGB")
    scale = TRACE_PX / max(flat.size)
    flat = flat.resize((max(1, round(flat.width * scale)), max(1, round(flat.height * scale))), Image.LANCZOS)
    flat = flat.filter(ImageFilter.GaussianBlur(1.2))

    # Background = border colour. Distance from it separates any logo colour, not only dark on light.
    a = np.asarray(flat).astype(float)
    border = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    dist = np.sqrt(((a - np.median(border, axis=0)) ** 2).sum(axis=2))
    if dist.max() < 20:
        raise AppError("No logo found: the image is almost one flat colour.")
    norm = (dist / dist.max() * 255).astype(np.uint8)
    mask = norm > (otsu(norm) if threshold is None else threshold)
    if invert:
        mask = ~mask
    mask = np.asarray(Image.fromarray((mask * 255).astype(np.uint8)).filter(ImageFilter.MedianFilter(5))) > 127
    if not mask.any():
        raise AppError("Nothing left to trace. Try a lower threshold.")

    parts = []
    for curve in potrace.Bitmap(~mask).trace(turdsize=12, alphamax=1.0, opttolerance=0.3):
        parts.append(f"M{curve.start_point.x:.2f} {curve.start_point.y:.2f}")
        for s in curve.segments:
            pts = (s.c, s.end_point) if s.is_corner else (s.c1, s.c2, s.end_point)
            cmd = "L" if s.is_corner else "C"
            parts.append(cmd + " ".join(f"{p.x:.2f} {p.y:.2f}" for p in pts))
        parts.append("Z")
    if not parts:
        raise AppError("Nothing left to trace. Try a lower threshold.")
    h, w = mask.shape
    width_mm = 100.0
    g = S.etree.Element(S.q("g"), {"id": "ENGRAVE", "transform": f"scale({width_mm / w:.8f})"})
    S.etree.SubElement(g, S.q("path"), {"d": "".join(parts), "fill": "#000000", "fill-rule": "evenodd"})
    svg = S.svg_doc(width_mm, h * width_mm / w, [g])
    return {"svg": svg, "pdf": S.svg_to_pdf(svg), "paths": sum(p == "Z" for p in parts)}
