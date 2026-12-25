"""Bulk variable-data merge: template + rows to print-ready PDF, layered SVG, zip and proofs."""

import copy
import io
import re
import zipfile
from dataclasses import dataclass, field, replace

import pymupdf
from lxml import etree

from ..errors import AppError
from . import svgtools as S
from . import textshape
from .textshape import outline, text_width

TAG = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")
MAX_ROWS = 1000
LINE_HEIGHT = 1.15
PT_MM = 25.4 / 72


@dataclass(frozen=True)
class MergeOptions:
    min_pt: float = 6.0
    laser: bool = False
    nest: bool = False
    sheet_w: float = 600.0
    sheet_h: float = 400.0
    gap: float = 2.0
    margin: float = 5.0
    name_field: str = "name"
    width_mm: float = 0.0  # set when the drawing does not say how big it is
    font: bytes = b""  # the shop's own font


@dataclass
class MergeResult:
    pdf: bytes
    svg: bytes
    zip: bytes
    piece_svgs: list[bytes]
    warnings: list[str] = field(default_factory=list)
    sheets: int = 0
    per_sheet: int = 0
    utilization: float = 0.0
    tags: list[str] = field(default_factory=list)
    cut_lines: int = 0


def load_template(data: bytes, filename: str):
    ext = filename.lower().rsplit(".", 1)[-1]
    if ext == "svg":
        root = S.parse_svg(data)
    elif ext == "pdf":
        root = _pdf_to_svg(data)
    else:
        raise AppError("Template must be an SVG or PDF.")
    S.inline_classes(root)
    _check_text(root)
    return root


SPLIT = (
    "The {{tags}} in this drawing are broken into pieces or are flowed text, so names would be lost. "
    "Select each name box, convert it to ordinary one-line text, type the tag again and export."
)


def _check_text(root) -> None:
    """A tag we cannot fill would print as {{name}}, or vanish. Refuse the drawing instead."""
    for el in root.iter():
        if not isinstance(el.tag, str) or S.local(el) in ("style", "title", "desc", "metadata"):
            continue
        if "{{" in (el.text or "") or "}}" in (el.text or ""):
            chain = [S.local(e) for e in (el, *el.iterancestors())]
            if "text" not in chain or any(n not in ("text", "tspan") for n in chain[: chain.index("text")]):
                raise AppError(SPLIT)
    for t in root.iter(S.q("text")):
        rest = TAG.sub("", "".join(t.itertext()))
        if "{{" in rest or "}}" in rest:
            raise AppError(SPLIT)


def _pdf_to_svg(data: bytes):
    """Take tagged text out of the PDF, outline the rest, then re-add tags as live <text>."""
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
        page = doc[0]
    except Exception:
        raise AppError("This PDF could not be read.")
    spans = [
        s
        for b in page.get_text("dict")["blocks"]
        for l in b.get("lines", [])
        for s in l["spans"]
        if TAG.search(s["text"])
    ]
    for s in spans:
        page.add_redact_annot(pymupdf.Rect(s["bbox"]))
    if spans:
        page.apply_redactions(images=0, graphics=0)
    root = S.parse_svg(page.get_svg_image(text_as_path=True).encode())
    W = page.rect.width
    root.set("width", f"{W}pt")
    root.set("height", f"{page.rect.height}pt")
    for s in spans:
        x0, _, x1, _ = s["bbox"]
        centered = abs((x0 + x1) / 2 - W / 2) < W * 0.03
        el = etree.SubElement(
            root,
            S.q("text"),
            {
                "x": str((x0 + x1) / 2 if centered else x0),
                "y": str(s["origin"][1]),
                "font-size": str(s["size"]),
                "fill": f"#{s['color']:06x}",
                "text-anchor": "middle" if centered else "start",
                "font-weight": "bold" if s["flags"] & 16 else "normal",
            },
        )
        el.text = s["text"]
    return root


def describe(data: bytes, filename: str) -> dict:
    root = load_template(data, filename)
    w, h, _ = S.geometry(root)
    fonts = [S.style(e, "font-family", "") for e in root.iter(S.q("text"), S.q("tspan"))]
    return {
        "tags": template_tags(root),
        "width_mm": round(w, 2),
        "height_mm": round(h, 2),
        "size_unclear": size_unclear(root),
        "fonts": list(dict.fromkeys(f.split(",")[0].strip(" '\"") for f in fonts if f))[:8],
    }


def size_unclear(root) -> bool:
    """No millimetres, inches or points: the same numbers mean different sizes in different programs."""
    return not re.match(r"^\s*[\d.]+\s*(mm|cm|in|pt|pc)\s*$", root.get("width", ""))


def _emoji(c: str) -> bool:
    return ord(c) >= 0x1F000 or 0x2600 <= ord(c) <= 0x27BF or ord(c) in (0xFE0F, 0x20E3)


def _checked_rows(tags: list[str], rows: list[dict], name_field: str, warnings: list) -> list[dict]:
    """Stop before anything is cut: every piece needs its name, in letters we can draw."""
    rows = [{str(k).lower(): str(v) for k, v in r.items()} for r in rows]
    if name_field in tags:
        blank = [str(i) for i, r in enumerate(rows, 1) if not r.get(name_field, "").strip()]
        if blank:
            raise AppError(f"No {name_field} in row {', '.join(blank[:10])}. Fill it in or remove the row.")
    bad, dropped = [], 0
    for i, row in enumerate(rows, 1):
        for tag in tags:
            lost = textshape.missing(row.get(tag, ""))
            pictures = {c for c in lost if _emoji(c)}
            if pictures:
                dropped += 1
                row[tag] = "".join(c for c in row[tag] if not _emoji(c)).strip()
            if lost - pictures:
                bad.append(f"row {i} ({''.join(sorted(lost - pictures))[:8]})")
    if bad:
        raise AppError(
            f"These letters would print as empty boxes: {', '.join(bad[:8])}. "
            "Upload a font that has them, or change the text."
        )
    if dropped:
        warnings.append(f"Emoji cannot be printed, so we left them out ({dropped} places)")
    return rows


def run_template(data: bytes, filename: str, rows: list[dict], opts) -> tuple["MergeResult", bytes]:
    """The merged files, and the one-name-per-page PDF the client proof is made from."""
    template = load_template(data, filename)
    if size_unclear(template) or opts.width_mm:
        if not opts.width_mm:
            raise AppError("This drawing does not say how big it is. Enter its width in mm.", 400, "SIZE_UNCLEAR")
        _, _, vb = S.geometry(template)
        template.set("viewBox", " ".join(str(v) for v in vb))
        template.set("width", f"{opts.width_mm}mm")
        template.set("height", f"{opts.width_mm * vb[3] / vb[2]}mm")
    textshape.use_font(opts.font)
    try:
        notes: list[str] = []
        rows = _checked_rows(template_tags(template), rows, opts.name_field, notes)
        result = merge(template, rows, opts)
        result.tags = template_tags(template)
    finally:
        textshape.use_font(b"")
    result.warnings[:0] = notes
    # Clients check one name per page, so the proof uses pieces even when the print file is nested.
    flat = result.pdf if not opts.nest else S.merge_pdfs([S.svg_to_pdf(s) for s in result.piece_svgs])
    return result, flat


def one_plate(data: bytes, filename: str, row: dict, opts, tenant_name: str) -> bytes:
    """One plate as a stamped picture, for a customer who is correcting a name."""
    from . import proof

    _, flat = run_template(data, filename, [row], replace(opts, nest=False))
    return proof.build_proof(flat, "plate.pdf", tenant_name)[0][0]


def template_tags(root) -> list[str]:
    found = [m.lower() for t in root.iter(S.q("text")) for m in TAG.findall("".join(t.itertext()))]
    return list(dict.fromkeys(found))


def _is_bold(el) -> bool:
    w = (S.style(el, "font-weight", "") or "").lower()
    return w in ("bold", "bolder") or (w.isdigit() and int(w) >= 600)


def _box_rect(root, el, names):
    """Container for a tag: <rect id="box-name">, if the designer drew one."""
    for n in names:
        for r in root.iter(S.q("rect")):
            if (r.get("id") or "").lower() == f"box-{n.lower()}":
                return r
    return None


def _max_width(root, el, names, x, anchor, vb) -> float:
    for node in (el, *el.iterancestors()):
        explicit = node.get("data-max-width")
        if explicit:
            return S.length(explicit)
    rect = _box_rect(root, el, names)
    if rect is not None:
        return S.length(rect.get("width"))
    left, right = x - vb[0], vb[0] + vb[2] - x
    room = {"middle": 2 * min(left, right), "end": left}.get(anchor, right)
    return max(room * 0.92, vb[2] * 0.05)


def _wrap_two(text: str, size: float, bold: bool):
    words = text.split()
    if len(words) < 2:
        return None
    options = ((" ".join(words[:i]), " ".join(words[i:])) for i in range(1, len(words)))
    return min(options, key=lambda p: max(text_width(p[0], size, bold), text_width(p[1], size, bold)))


def fit_text(text: str, size: float, max_w: float, min_size: float, bold: bool, can_wrap: bool):
    """Return (lines, size, horizontal scale, note). Shrink, then wrap, then condense; never overflow."""
    width = text_width(text, size, bold)
    if width <= max_w or not text:
        return [text], size, 1.0, ""
    floor = min(min_size, size)
    fitted = size * max_w / width
    if fitted >= floor:
        return [text], fitted, 1.0, ""
    if can_wrap and (pair := _wrap_two(text, size, bold)):
        widest = max(text_width(p, size, bold) for p in pair)
        wrapped = min(size, size * max_w / widest)
        if wrapped >= floor:
            return list(pair), wrapped, 1.0, "wrapped to two lines"
    return [text], floor, max_w / text_width(text, floor, bold), "condensed to fit at the minimum size"


def _stitched(el) -> list:
    """Drawing programs often cut a tag across several tspans. Put each tag back into one piece."""
    runs = list(_pieces(el))
    joined = "".join(t for _, t in runs)
    for m in reversed(list(TAG.finditer(joined))):
        ends, total = [], 0
        for _, t in runs:
            total += len(t)
            ends.append(total)
        first = next(i for i, e in enumerate(ends) if e > m.start())
        last = next(i for i, e in enumerate(ends) if e >= m.end())
        if first != last:
            runs[first : last + 1] = [(runs[first][0], "".join(t for _, t in runs[first : last + 1]))]
    return runs


def _pieces(el):
    """Yield (source element, text) for a <text> and its tspans."""
    if el.text and el.text.strip():
        yield el, el.text
    for t in el.iter(S.q("tspan")):
        if t.text and t.text.strip():
            yield t, t.text
        if t.tail and t.tail.strip():
            yield el, t.tail


def _chunks(el, row):
    """[(x, [(source element, filled text, tag names)])]; an explicit tspan x or y starts a new chunk."""
    chunks, seen = [], set()
    for src, raw in _stitched(el):
        names = [n.lower() for n in TAG.findall(raw)]
        text = re.sub(r"\s+", " ", TAG.sub(lambda m: str(row.get(m.group(1).lower(), "")), raw))
        moved = src is not el and src not in seen and (src.get("x") or src.get("y") or src.get("dy"))
        seen.add(src)
        if not chunks or moved:
            chunks.append((S.length(src.get("x"), chunks[-1][0] if chunks else S.length(el.get("x"))), []))
        chunks[-1][1].append((src, text, names))
    for x, runs in chunks:  # only the outer edges of a line are trimmed
        runs[0] = (runs[0][0], runs[0][1].lstrip(), runs[0][2])
        runs[-1] = (runs[-1][0], runs[-1][1].rstrip(), runs[-1][2])
    return chunks


def _line_y(src, el, y: float) -> float:
    return y if src is el else S.length(src.get("y"), y) + S.length(src.get("dy"))


def _draw(group, src, text, x, y, size, bold, anchor, scale):
    if not text:
        return
    attrs = {"d": outline(text, x, y, size, bold, anchor, scale), "fill": S.style(src, "fill", "#000000")}
    stroke = S.style(src, "stroke")
    if stroke and stroke != "none":
        attrs |= {"stroke": stroke, "stroke-width": S.style(src, "stroke-width", "1")}
    etree.SubElement(group, S.q("path"), attrs)


def _outline_text(root, el, row, opts, vb, mm_per_unit, warnings, label):
    group = etree.Element(S.q("g"))
    if el.get("transform"):
        group.set("transform", el.get("transform"))
    for k in ("id", "data-layer", "opacity"):
        if el.get(k):
            group.set(k, el.get(k))
    y, placed = S.length(el.get("y")) + S.length(el.get("dy")), set()
    for x, runs in _chunks(el, row):
        anchor = S.style(runs[0][0], "text-anchor", "start")
        names = [n for r in runs for n in r[2]]
        limit = _max_width(root, runs[0][0], names, x, anchor, vb) if names else None
        min_size = opts.min_pt * PT_MM / mm_per_unit
        if len(runs) == 1 and limit:
            src, text, _ = runs[0]
            size, bold = S.length(S.style(src, "font-size"), 16.0), _is_bold(src)
            lines, size, scale, note = fit_text(
                text, size, limit, min_size, bold, (el.get("data-wrap") or "true") != "false"
            )
            if note:
                warnings.append(f'{label}: "{text}" {note}')
            y = _line_y(src, el, y)
            top = y - (len(lines) - 1) * size * LINE_HEIGHT / 2
            for i, line in enumerate(lines):
                _draw(group, src, line, x, top + i * size * LINE_HEIGHT, size, bold, anchor, scale)
            continue
        # Several runs share one line: shrink them together, then condense, and lay them end to end.
        sizes = [S.length(S.style(r[0], "font-size"), 16.0) for r in runs]
        total = sum(text_width(r[1], z, _is_bold(r[0])) for r, z in zip(runs, sizes))
        shrink = scale = 1.0
        if limit and total > limit:
            shrink = min(1.0, max(limit / total, min_size / min(sizes)))
            scale = min(1.0, limit / (total * shrink))
            if scale < 1:
                warnings.append(f'{label}: "{"".join(r[1] for r in runs)}" condensed to fit at the minimum size')
        pen = x - {"middle": 0.5, "end": 1.0}.get(anchor, 0.0) * total * shrink * scale
        for (src, text, _), size in zip(runs, sizes):
            if src not in placed:
                y = _line_y(src, el, y)
                placed.add(src)
            _draw(group, src, text, pen, y, size * shrink, _is_bold(src), "start", scale)
            pen += text_width(text, size * shrink, _is_bold(src)) * scale
    return group


def render_piece(template, row: dict, opts: MergeOptions, warnings: list, label: str):
    """Template with one row filled in and every text node converted to outlines."""
    root = copy.deepcopy(template)
    w_mm, _, vb = S.geometry(root)
    for el in list(root.iter(S.q("text"))):
        new = _outline_text(root, el, row, opts, vb, w_mm / vb[2], warnings, label)
        new.tail = None
        el.getparent().replace(el, new)
    for r in list(root.iter(S.q("rect"))):
        if (r.get("id") or "").lower().startswith("box-"):
            r.getparent().remove(r)  # fitting guide, not artwork
    return root


def _place(nodes, x, y, w_mm, h_mm, vb, rotated=False):
    sx, sy = w_mm / vb[2], h_mm / vb[3]
    base = f"translate({x:.4f} {y:.4f})"
    if rotated:
        base += f" translate({h_mm:.4f} 0) rotate(90)"
    g = etree.Element(S.q("g"), {"transform": f"{base} scale({sx:.8f} {sy:.8f}) translate({-vb[0]} {-vb[1]})"})
    for n in nodes:
        g.append(copy.deepcopy(n))
    return g


def grid_fit(w, h, opts: MergeOptions):
    """Best of upright and turned 90 degrees. All pieces share one size, so a grid is the dense packing."""

    def count(pw, ph):
        usable_w, usable_h = opts.sheet_w - 2 * opts.margin, opts.sheet_h - 2 * opts.margin
        return (
            max(0, int((usable_w + opts.gap + 1e-6) // (pw + opts.gap))),
            max(0, int((usable_h + opts.gap + 1e-6) // (ph + opts.gap))),
        )

    up, turned = count(w, h), count(h, w)
    rotated = turned[0] * turned[1] > up[0] * up[1]
    cols, rows = turned if rotated else up
    if cols * rows == 0:
        raise AppError(
            f"A {w:.0f} × {h:.0f} mm piece does not fit the {opts.sheet_w:.0f} × {opts.sheet_h:.0f} mm sheet."
        )
    return cols, rows, rotated


def _layers_svg(pages, defs, page_w, page_h) -> bytes:
    """All pages stacked in one file, one top-level layer per purpose."""
    layers: dict[str, list] = {"ART": [], "ENGRAVE": [], "CUT": []}
    for i, page in enumerate(pages):
        for name, groups in page.items():
            if groups:
                g = etree.Element(S.q("g"), {"transform": f"translate(0 {i * (page_h + 10):.4f})"})
                for n in groups:
                    g.append(copy.deepcopy(n))
                layers[name].append(g)
    total_h = len(pages) * page_h + (len(pages) - 1) * 10
    return S.svg_doc(page_w, total_h, [S.layer_group(n, c) for n, c in layers.items() if c], defs)


def safe_name(text: str, index: int) -> str:
    stem = re.sub(r"[^\wഀ-ൿ -]+", "", text or "").strip().replace(" ", "_")[:60]
    return f"{index:03d}_{stem or 'item'}.svg"


def merge(template, rows: list[dict], opts: MergeOptions = MergeOptions()) -> MergeResult:
    if not rows:
        raise AppError("Add at least one row of data.")
    if len(rows) > MAX_ROWS:
        raise AppError(f"A run can hold {MAX_ROWS} rows at most.")
    rows = [{str(k).lower(): v for k, v in r.items()} for r in rows]
    w, h, vb = S.geometry(template)
    tags = template_tags(template)
    if not tags:
        raise AppError("The template has no {{tags}}. Add one, such as {{name}}.")
    warnings: list[str] = []
    missing = [t for t in tags if not any(str(r.get(t, "")).strip() for r in rows)]
    if missing:
        warnings.append(f"No data column for: {', '.join(missing)}")
    defs = [
        d
        for d in template.iter()
        if isinstance(d.tag, str)
        and S.local(d) in ("linearGradient", "radialGradient", "clipPath", "symbol", "mask", "pattern")
    ]
    for d in template.iter(S.q("defs")):
        defs += [c for c in d if isinstance(c.tag, str) and c not in defs]

    pieces = []
    for i, row in enumerate(rows, 1):
        label = f"Row {i}"
        blank = [t for t in tags if t not in missing and not str(row.get(t, "")).strip()]
        if blank:
            warnings.append(f"{label}: {', '.join(blank)} is empty")
        root = render_piece(template, row, opts, warnings, label)
        pieces.append(S.split_layers(root, opts.laser, w / vb[2]))

    def piece_page(p):
        return {k: [_place(v, 0, 0, w, h, vb)] if v else [] for k, v in p.items()}

    def page_svg(page, pw, ph):
        return S.svg_doc(pw, ph, [S.layer_group(n, [copy.deepcopy(x) for x in c]) for n, c in page.items() if c], defs)

    piece_svgs = [page_svg(piece_page(p), w, h) for p in pieces]
    if opts.nest:
        cols, per_col, rotated = grid_fit(w, h, opts)
        pw, ph = (h, w) if rotated else (w, h)
        per = cols * per_col
        pages = []
        for start in range(0, len(pieces), per):
            page: dict[str, list] = {"ART": [], "ENGRAVE": [], "CUT": []}
            for k, p in enumerate(pieces[start : start + per]):
                x = opts.margin + (k % cols) * (pw + opts.gap)
                y = opts.margin + (k // cols) * (ph + opts.gap)
                for name, nodes in p.items():
                    if nodes:
                        page[name].append(_place(nodes, x, y, w, h, vb, rotated))
            pages.append(page)
        page_w, page_h = opts.sheet_w, opts.sheet_h
        used = len(pieces) * w * h / (len(pages) * page_w * page_h) * 100
        stats = {"sheets": len(pages), "per_sheet": per, "utilization": round(used, 1)}
        page_svgs = [page_svg(p, page_w, page_h) for p in pages]
    else:
        pages, page_w, page_h = [piece_page(p) for p in pieces], w, h
        page_svgs, stats = piece_svgs, {"sheets": len(pieces), "per_sheet": 1, "utilization": 100.0}

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, (row, svg) in enumerate(zip(rows, piece_svgs), 1):
            z.writestr(safe_name(str(row.get(opts.name_field) or next(iter(row.values()), "")), i), svg)
    cuts = len(pieces[0]["CUT"]) if opts.laser else 0
    if opts.laser and not cuts:
        warnings.insert(0, "No cut lines found. Draw each cut line as a red outline, or the laser will not cut it")
    return MergeResult(
        cut_lines=cuts,
        pdf=S.merge_pdfs([S.svg_to_pdf(s) for s in page_svgs]),
        svg=_layers_svg(pages, defs, page_w, page_h),
        zip=buf.getvalue(),
        piece_svgs=piece_svgs,
        warnings=warnings,
        **stats,
    )
