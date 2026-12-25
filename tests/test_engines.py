import io
import json
import re
import zipfile

import pymupdf
import pytest
from openpyxl import Workbook
from PIL import Image, ImageDraw

from app.engines import datasource, merge, svgtools, vectorize
from app.engines.textshape import outline, shape, text_width
from app.errors import AppError
from app.seed import NAMES, TEMPLATE

ROWS = [{"name": NAMES[i % len(NAMES)], "rank": "1st", "category": "ഒപ്പന", "date": "12 Dec"} for i in range(25)]


def template():
    return merge.load_template(TEMPLATE, "t.svg")


def test_bulk_25_names_to_outlined_pdf():
    r = merge.merge(template(), ROWS, merge.MergeOptions(laser=True))
    doc = pymupdf.open(stream=r.pdf, filetype="pdf")
    assert len(doc) == 25
    assert all(not p.get_fonts() and not p.get_text().strip() for p in doc)  # nothing for CorelDRAW to miss
    assert doc[0].rect.width == pytest.approx(120 / 25.4 * 72, abs=0.01)
    assert b"<text" not in r.svg and b"{{" not in r.svg
    names = zipfile.ZipFile(io.BytesIO(r.zip)).namelist()
    assert len(names) == len(set(names)) == 25


def test_laser_layers_are_exact():
    r = merge.merge(template(), ROWS[:2], merge.MergeOptions(laser=True))
    content = pymupdf.open(stream=r.pdf, filetype="pdf")[0].read_contents().decode("latin1")
    assert re.findall(r"([\d.]+) w\b", content) == ["0.00283465"]  # 0.001 mm
    assert "1 0 0 RG" in content
    assert re.search(rb'id="CUT"', r.svg) and re.search(rb'id="ENGRAVE"', r.svg)
    cut = r.svg.split(b'id="CUT"')[1]
    assert b"#FF0000" in cut and b'fill="#000000"' not in cut


@pytest.mark.parametrize("name", [*NAMES, "X" * 200, "word " * 40])
def test_text_never_exceeds_container(name):
    lines, size, scale, _ = merge.fit_text(" ".join(name.split()), 10, 100, 2.5, True, True)
    assert all(text_width(l, size, True) * scale <= 100.001 for l in lines)
    assert size >= 2.5


def test_short_text_keeps_size_and_long_text_wraps():
    assert merge.fit_text("Ann", 10, 100, 2, True, True) == (["Ann"], 10, 1.0, "")
    lines, *_, note = merge.fit_text("Venkatanarayanan Subrahmanian Namboothiripad Junior", 10, 60, 3.5, True, True)
    assert len(lines) == 2 and "wrapped" in note


def test_malayalam_shaping_forms_conjuncts():
    _, glyphs = shape("ക്ഷ")
    assert len(glyphs) == 1 and glyphs[0][0] == "Malayalam" and glyphs[0][1] != 0
    assert all(g[1] for g in shape("ലക്ഷ്മി Menon ₹500")[1])
    assert outline("അ", 0, 0, 10).startswith("M")


def test_nesting_fits_without_overlap_and_rotates():
    o = merge.MergeOptions(nest=True, sheet_w=600, sheet_h=400, gap=2, margin=5)
    cols, rows, rotated = merge.grid_fit(120, 60, o)
    w, h = (60, 120) if rotated else (120, 60)
    assert 10 + cols * w + (cols - 1) * 2 <= 600 and 10 + rows * h + (rows - 1) * 2 <= 400
    assert cols * rows == 27
    with pytest.raises(AppError):
        merge.grid_fit(700, 500, o)
    r = merge.merge(template(), ROWS, o)
    page = pymupdf.open(stream=r.pdf, filetype="pdf")[0]
    assert r.sheets == 1 and page.rect.width == pytest.approx(600 / 25.4 * 72, abs=0.01)


def test_pdf_template():
    doc = pymupdf.open()
    page = doc.new_page(width=340, height=170)
    page.insert_text((100, 80), "{{name}}", fontsize=20)
    page.insert_text((30, 150), "Static", fontsize=14)
    r = merge.merge(merge.load_template(doc.tobytes(), "t.pdf"), [{"name": "Anjali"}])
    out = pymupdf.open(stream=r.pdf, filetype="pdf")
    assert len(out) == 1 and not out[0].get_fonts()
    assert out[0].rect.width == pytest.approx(340, abs=0.1)


def test_svg_is_sanitised():
    evil = (
        b'<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]><svg xmlns="http://www.w3.org/2000/svg" '
        b'xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 9 9" onload="a()"><script>1</script>'
        b'<image xlink:href="http://169.254.169.254/x"/><image xlink:href="file:///etc/passwd"/>'
        b'<rect style="fill:url(http://x/y)" onclick="b()"/><text>&x;{{name}}</text></svg>'
    )
    out = svgtools.etree.tostring(svgtools.parse_svg(evil))
    for bad in (b"script", b"onload", b"onclick", b"169.254", b"passwd", b"http://x/y", b"root:"):
        assert bad not in out.replace(b'SYSTEM "file:///etc/passwd"', b"")
    for junk in (b"", b"<html/>", b"not xml"):
        with pytest.raises(AppError):
            svgtools.parse_svg(junk)


def test_template_without_tags_rejected():
    with pytest.raises(AppError, match="no {{tags}}"):
        merge.merge(svgtools.parse_svg(b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"/>'), ROWS)


def test_warns_about_missing_and_empty_columns():
    r = merge.merge(template(), [{"name": "A", "rank": "1st"}, {"name": "", "rank": "2nd"}])
    assert any("category" in w and "No data" in w for w in r.warnings)
    assert "Row 2: name is empty" in r.warnings


def test_vectorizer_traces_shape_not_background():
    im = Image.new("RGB", (160, 120), "#eeeeee")
    d = ImageDraw.Draw(im)
    d.ellipse((30, 20, 120, 100), fill="#aa3333")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=30)
    r = vectorize.vectorize(buf.getvalue())
    pix = pymupdf.open(stream=r["pdf"], filetype="pdf")[0].get_pixmap()
    assert pix.pixel(3, 3) == (255, 255, 255) and pix.pixel(pix.width // 2, pix.height // 2) == (0, 0, 0)
    assert r["paths"] == 1
    blank = io.BytesIO()
    Image.new("RGB", (50, 50), "white").save(blank, "PNG")
    for bad in (blank.getvalue(), b"junk"):
        with pytest.raises(AppError):
            vectorize.vectorize(bad)


def test_messy_paste():
    rows = datasource.parse_pasted(
        "*Winners:*\n1. Anjali Menon - 1st Prize - Dance\n2) ലക്ഷ്മി - Second - ഒപ്പന\n"
        "[12/03, 4:15 pm] Priya: Joseph K | 3rd | Mime\n\n- Fathima Zahra"
    )
    assert [r["name"] for r in rows] == ["Anjali Menon", "ലക്ഷ്മി", "Joseph K", "Fathima Zahra"]
    assert rows[0] | {} == {"name": "Anjali Menon", "rank": "1st Prize", "category": "Dance", "serial": "1"}
    with pytest.raises(AppError):
        datasource.parse_pasted("\n\n")


def test_excel_and_csv():
    wb = Workbook()
    for row in (["Student Name", "Position", "Event"], ["Anu", "1st", "Mime"], [None, None, None]):
        wb.active.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    assert datasource.parse_file(buf.getvalue(), "a.xlsx") == [{"name": "Anu", "rank": "1st", "category": "Mime"}]
    assert datasource.parse_file("name,custom_1\nഅനു,x".encode(), "a.csv") == [{"name": "അനു", "custom_1": "x"}]
    assert datasource.parse_file(b"Anu\nBinu", "a.csv") == [{"name": "Anu"}, {"name": "Binu"}]


def test_bulk_api_end_to_end(mcs, new_job):
    job = new_job()

    def send(status=201, **kw):
        return mcs.form(
            "/bulk/merge",
            {"template": (io.BytesIO(TEMPLATE), "t.svg"), "rows": json.dumps(ROWS), "laser": "1", "nest": "1", **kw},
            status,
        )

    out = send(job_id=job["id"])
    assert out["rows"] == 25 and out["artwork"]["pages"] == 27  # 2 grid sheets + 25 pages
    assert mcs.get(f"/jobs/{job['id']}")["status"] == "proof_sent"
    for key in ("pdf", "svg", "zip", "proof", "preview"):
        assert mcs.client.get(out[key]).status_code == 200
    assert send()["sheets"] == 1
    assert "attachment" in mcs.client.get(out["svg"]).headers["Content-Disposition"]
    send(400, rows="[]")
    send(400, rows="oops")
    send(400, sheet_w="nan")
    assert mcs.call(
        "post",
        "/bulk/template",
        200,
        data={"template": (io.BytesIO(TEMPLATE), "t.svg")},
        content_type="multipart/form-data",
    )["tags"] == ["name", "rank", "category", "date"]
    assert len(mcs.post("/bulk/parse-text", {"text": "A\nB"})["rows"]) == 2
    mcs.form("/bulk/parse-file", {"file": (io.BytesIO(b"x"), "a.exe")}, 400)


def test_vectorize_api(mcs):
    im = Image.new("RGB", (90, 90), "white")
    ImageDraw.Draw(im).rectangle((20, 20, 70, 70), fill="black")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    out = mcs.form("/bulk/vectorize", {"file": (io.BytesIO(buf.getvalue()), "a.png"), "threshold": "90"})
    assert out["paths"] == 1 and mcs.client.get(out["preview"]).status_code == 200
    mcs.form("/bulk/vectorize", {"file": (io.BytesIO(b"not png"), "a.png")}, 400)
