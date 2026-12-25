import json

from flask import Blueprint, request

from ..db import db
from ..engines import datasource, merge, pricing, proof, textshape, vectorize
from ..engines.limits import heavy
from ..errors import AppError
from ..models import Job
from ..services import jobs as svc
from ..services import storage, whatsapp
from .common import artwork_json, body, file_url, limiter, ok, roles, text, upload

bp = Blueprint("bulk", __name__)


@bp.post("/bulk/parse-text")
@roles("designer", "counter_staff")
def parse_text():
    return ok({"rows": datasource.parse_pasted(text(body(), "text", 100_000, "Paste the list first."))})


@bp.post("/bulk/parse-file")
@roles("designer", "counter_staff")
def parse_file():
    return ok({"rows": datasource.parse_file(*upload("file", ("xlsx", "csv")))})


@bp.post("/bulk/template")
@roles("designer", "counter_staff")
def inspect():
    return ok(heavy(merge.describe, *upload("template", ("svg", "pdf"))))


def _options() -> merge.MergeOptions:
    f = request.form

    def number(key, default, low, high):
        v = float(pricing.num(f.get(key) or default, key.replace("_", " ").capitalize()))
        if not low <= v <= high:
            raise AppError(f"{key.replace('_', ' ').capitalize()} must be between {low} and {high}.")
        return v

    return merge.MergeOptions(
        min_pt=number("min_pt", 6, 2, 72),
        laser=f.get("laser") == "1",
        nest=f.get("nest") == "1",
        sheet_w=number("sheet_w", 600, 20, 5000),
        sheet_h=number("sheet_h", 400, 20, 5000),
        gap=number("gap", 2, 0, 50),
        margin=number("margin", 5, 0, 100),
        width_mm=number("width_mm", 0, 0, 5000) if f.get("width_mm") else 0,
        font=_shop_font(),
    )


def _shop_font() -> bytes:
    key = whatsapp.current_tenant().font_url
    return storage.load(key) if key else b""


@bp.get("/bulk/font")
def font():
    return ok({"name": whatsapp.current_tenant().font_name})


@bp.post("/bulk/font")
@roles("designer")
def set_font():
    data, name = upload("file", ("ttf", "otf"))
    if len(data) > 8 * 1024 * 1024 or textshape.font_letters(data) < 26:
        raise AppError("This font file could not be used. Upload a .ttf or .otf file under 8 MB.")
    t = whatsapp.current_tenant()
    t.font_url, t.font_name = storage.save(data, "fonts", storage.ext_of(name)), name[:120]
    db.commit()
    return ok({"name": t.font_name}, 201)


@bp.delete("/bulk/font")
@roles("designer")
def remove_font():
    t = whatsapp.current_tenant()
    t.font_url = t.font_name = ""
    db.commit()
    return ok({"name": ""})


def _rows() -> list[dict]:
    try:
        rows = json.loads(request.form.get("rows", ""))
    except ValueError:
        raise AppError("The row data is not valid.")
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise AppError("The row data is not valid.")
    return [{str(k)[:60]: str(v)[:300] for k, v in r.items()} for r in rows]


@bp.post("/bulk/merge")
@limiter.limit("20/minute")
@roles("designer", "counter_staff")
def run():
    tpl, name = upload("template", ("svg", "pdf"))
    rows, opts = _rows(), _options()
    job = svc.find(Job, request.form["job_id"], "Job", lock=True) if request.form.get("job_id") else None
    result, flat = heavy(merge.run_template, tpl, name, rows, opts)
    out = {
        "rows": len(rows),
        "warnings": result.warnings,
        "cut_lines": result.cut_lines,
        "sheets": result.sheets,
        "per_sheet": result.per_sheet,
        "utilization": result.utilization,
        "zip": file_url(storage.save(result.zip, "bulk", "zip")),
    }
    if job:
        art = svc.add_artwork(
            job, tpl, name, proof_source=flat, print_pdf=result.pdf, print_svg=result.svg, bulk_rows=len(rows)
        )
        db.commit()
        a = artwork_json(art)
        return ok(
            {
                **out,
                "pdf": a["print_pdf"],
                "svg": a["print_svg"],
                "proof": a["proof_pdf"],
                "preview": a["thumb"],
                "artwork": a,
            },
            201,
        )
    pages, proof_pdf = heavy(proof.build_proof, flat, "proof.pdf", whatsapp.current_tenant().name)
    return ok(
        {
            **out,
            "pdf": file_url(storage.save(result.pdf, "bulk", "pdf")),
            "svg": file_url(storage.save(result.svg, "bulk", "svg")),
            "proof": file_url(storage.save(proof_pdf, "bulk", "pdf")),
            "preview": file_url(storage.save(pages[0], "bulk", "png")),
        },
        201,
    )


@bp.post("/bulk/vectorize")
@limiter.limit("20/minute")
@roles("designer", "counter_staff")
def trace():
    data, _ = upload("file", ("png", "jpg", "jpeg", "webp"))
    raw = request.form.get("threshold")
    level = int(pricing.num(raw, "Threshold")) if raw else None
    r = heavy(vectorize.vectorize, data, request.form.get("invert") == "1", level)
    preview = heavy(proof.preview, r["pdf"])
    return ok(
        {
            "paths": r["paths"],
            "svg": file_url(storage.save(r["svg"], "vector", "svg")),
            "pdf": file_url(storage.save(r["pdf"], "vector", "pdf")),
            "preview": file_url(storage.save(preview, "vector", "png")),
        },
        201,
    )
