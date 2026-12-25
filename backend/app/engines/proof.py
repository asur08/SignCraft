"""Watermarked raster proofs. Clients never receive the print-ready vectors."""

import io
import math

import pymupdf
from PIL import Image, ImageDraw, ImageFont

from ..errors import AppError
from .textshape import FONT_DIR

Image.MAX_IMAGE_PIXELS = 40_000_000
PAGE_PX = 1400
GRID_COLS, GRID_ROWS, THUMB = 4, 5, 340
MAX_PROOF_PAGES = 1000
SINGLE_PAGES = 30  # above this the client gets sheets of many names, not one big page each
MANY_ROWS, MANY_THUMB = 6, 420


def _font(size: int, script: str = "Latin"):
    return ImageFont.truetype(str(FONT_DIR / f"{script}-Bold.ttf"), size)


def watermark(img: Image.Image, tenant_name: str) -> Image.Image:
    text = f"PROOF - FOR APPROVAL ONLY - {tenant_name.upper()}"
    diag = int(math.hypot(*img.size))
    size = max(14, int(math.sqrt(img.width * img.height)) // 30)
    script = "Malayalam" if any("ഀ" <= c <= "ൿ" for c in text) else "Latin"
    font = _font(size, script)
    layer = Image.new("RGBA", (diag, diag), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    step_x = int(draw.textlength(text, font)) + size * 3
    for row, y in enumerate(range(0, diag, size * 5)):
        for x in range(-(row % 2) * step_x // 2, diag, step_x):
            draw.text((x, y), text, font=font, fill=(214, 30, 80, 92))
    layer = layer.rotate(30, resample=Image.BICUBIC)
    left, top = (diag - img.width) // 2, (diag - img.height) // 2
    return Image.alpha_composite(
        img.convert("RGBA"), layer.crop((left, top, left + img.width, top + img.height))
    ).convert("RGB")


def rasterize(data: bytes, filename: str, px: int = PAGE_PX) -> list[Image.Image]:
    if filename.lower().rsplit(".", 1)[-1] in ("png", "jpg", "jpeg"):
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
        except Exception:
            raise AppError("This image could not be read.")
        img.thumbnail((PAGE_PX, PAGE_PX))
        rgba = img.convert("RGBA")
        flat = Image.new("RGBA", rgba.size, "white")
        return [Image.alpha_composite(flat, rgba).convert("RGB")]
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception:
        raise AppError("This PDF could not be read.")
    if len(doc) > MAX_PROOF_PAGES:
        raise AppError(f"A proof can hold {MAX_PROOF_PAGES} pages at most.")
    out = []
    for page in doc:
        zoom = px / max(page.rect.width, page.rect.height)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        out.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
    return out


def grid_sheets(
    pages: list[Image.Image], grid_rows: int = GRID_ROWS, thumb: int = THUMB, first: int = 0
) -> list[Image.Image]:
    per, sheets = GRID_COLS * grid_rows, []
    for start in range(0, len(pages), per):
        chunk = pages[start : start + per]
        rows = math.ceil(len(chunk) / GRID_COLS)
        cell_h = int(thumb * min(1.4, pages[0].height / pages[0].width)) + 40
        sheet = Image.new("RGB", (GRID_COLS * thumb, rows * cell_h), "white")
        draw = ImageDraw.Draw(sheet)
        for k, page in enumerate(chunk):
            t = page.copy()
            t.thumbnail((thumb - 20, cell_h - 50))
            x, y = (k % GRID_COLS) * thumb, (k // GRID_COLS) * cell_h
            sheet.paste(t, (x + (thumb - t.width) // 2, y + 8))
            draw.rectangle((x + 4, y + 4, x + thumb - 4, y + cell_h - 4), outline="#CBD5E1")
            draw.text((x + 12, y + cell_h - 34), str(first + start + k + 1), font=_font(22), fill="#334155")
        sheets.append(sheet)
    return sheets


def png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def preview(pdf: bytes) -> bytes:
    return png(rasterize(pdf, "x.pdf")[0])


def _many(data: bytes, tenant_name: str, count: int):
    """Sheets only, drawn a few at a time so a thousand names do not fill the memory."""
    source, per = pymupdf.open(stream=data, filetype="pdf"), GRID_COLS * MANY_ROWS
    for start in range(0, count, per):
        pages = []
        for n in range(start, min(start + per, count)):
            page = source[n]
            zoom = MANY_THUMB / max(page.rect.width, page.rect.height)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            pages.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
        yield watermark(grid_sheets(pages, MANY_ROWS, MANY_THUMB, start)[0], tenant_name)


def build_proof(data: bytes, filename: str, tenant_name: str) -> tuple[list[bytes], bytes]:
    """(stamped page JPEGs, light enough for a phone; proof PDF = grid sheets, and each page on its own for a short list)."""
    count = 0
    if filename.lower().endswith(".pdf"):
        try:
            count = len(pymupdf.open(stream=data, filetype="pdf"))
        except Exception:
            raise AppError("This PDF could not be read.")
        if count > MAX_PROOF_PAGES:
            raise AppError(f"A proof can hold {MAX_PROOF_PAGES} pages at most.")
    if count > SINGLE_PAGES:
        images = _many(data, tenant_name, count)
    else:
        raw = rasterize(data, filename)
        sheets = grid_sheets(raw) if len(raw) > 1 else []
        images = (watermark(p, tenant_name) for p in (*sheets, *raw))
    doc, stamped = pymupdf.open(), []
    for img in images:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=82)
        page = doc.new_page(width=img.width * 0.5, height=img.height * 0.5)
        page.insert_image(page.rect, stream=buf.getvalue())
        stamped.append(buf.getvalue())
    return stamped, doc.tobytes(deflate=True)
