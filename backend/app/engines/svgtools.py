"""Safe SVG parsing, units, style lookup, layer separation and SVG to PDF."""

import copy
import re

import cairosvg.surface
import pymupdf
from lxml import etree

from ..errors import AppError

SVG = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
INK = "http://www.inkscape.org/namespaces/inkscape"
NSMAP = {None: SVG, "xlink": XLINK, "inkscape": INK}
MM_PER = {"mm": 1.0, "cm": 10.0, "in": 25.4, "pt": 25.4 / 72, "pc": 25.4 / 6, "px": 25.4 / 96, "": 25.4 / 96}
FORBIDDEN = {"script", "foreignObject", "iframe", "animate", "set", "animateTransform", "animateMotion"}
DEF_TAGS = {
    "defs",
    "symbol",
    "clipPath",
    "mask",
    "pattern",
    "linearGradient",
    "radialGradient",
    "style",
    "metadata",
    "title",
    "desc",
    "namedview",
}
SHAPES = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "image", "use"}
HAIRLINE_MM = 0.001


def q(tag: str) -> str:
    return f"{{{SVG}}}{tag}"


def local(el) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def parse_svg(data: bytes):
    parser = etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False, remove_comments=True, remove_pis=True
    )
    try:
        root = etree.fromstring(data, parser)
    except (etree.XMLSyntaxError, ValueError):
        raise AppError("This SVG could not be read. Export it again as plain SVG.")
    if local(root) != "svg":
        raise AppError("The file is not an SVG.")
    for el in list(root.iter()):
        if not isinstance(el.tag, str):
            continue
        if local(el) in FORBIDDEN:
            el.getparent().remove(el)
            continue
        for key, val in list(el.attrib.items()):
            name = etree.QName(key).localname.lower()
            is_remote = name == "href" and not re.match(r"^(#|data:image/(png|jpe?g);)", val.strip(), re.I)
            css_remote = re.search(r"url\((?!\s*['\"]?\s*#)", val, re.I) or "@import" in val or "\\" in val
            if name.startswith("on") or is_remote or css_remote:
                del el.attrib[key]
        if local(el) == "style" and re.search(r"@import|\\|url\((?!\s*['\"]?\s*#)", el.text or "", re.I):
            el.text = ""
    _limit_use(root)
    return root


MAX_DRAWN = 100_000


def _limit_use(root) -> None:
    """<use> draws another element again, so a tiny file can ask for billions of shapes. Refuse those."""
    ids = {el.get("id"): el for el in root.iter() if isinstance(el.tag, str) and el.get("id")}
    seen: dict = {}

    def drawn(el, open_uses: tuple) -> int:
        if el in seen:
            return seen[el]
        total = 1 + sum(drawn(c, open_uses) for c in el if isinstance(c.tag, str))
        if local(el) == "use":
            ref = next((v for k, v in el.attrib.items() if etree.QName(k).localname == "href"), "").strip()
            target = ids.get(ref[1:]) if ref.startswith("#") else None
            if target is not None:
                if target in open_uses or len(open_uses) > 30:
                    raise AppError("This SVG repeats itself without end. Export it again as plain SVG.")
                total += drawn(target, (*open_uses, target))
        if total > MAX_DRAWN:
            raise AppError("This SVG has too many repeated shapes. Export it again with fewer copies.")
        seen[el] = total
        return total

    drawn(root, ())


def length(value: str | None, default=0.0) -> float:
    m = re.match(r"\s*(-?[\d.]+(?:e-?\d+)?)", value or "")
    try:
        return float(m.group(1)) if m else default
    except ValueError:
        return default


def to_mm(value: str | None):
    m = re.match(r"^\s*([\d.]+)\s*(mm|cm|in|pt|pc|px|)\s*$", value or "")
    return float(m.group(1)) * MM_PER[m.group(2)] if m else None


def geometry(root) -> tuple[float, float, list[float]]:
    """(width mm, height mm, viewBox)."""
    w, h = to_mm(root.get("width")), to_mm(root.get("height"))
    vb = [float(v) for v in re.split(r"[\s,]+", root.get("viewBox", "").strip()) if v]
    if len(vb) != 4:
        if not (w and h):
            raise AppError("The template needs a width and height or a viewBox.")
        vb = [0, 0, w / MM_PER["px"], h / MM_PER["px"]]
    w = w or vb[2] * MM_PER["px"]
    h = h or vb[3] * MM_PER["px"]
    if min(w, h, vb[2], vb[3]) <= 0 or max(w, h) > 5000:
        raise AppError("Template size must be between 0 and 5000 mm.")
    return w, h, vb


def _declared(el, name: str):
    for part in (el.get("style") or "").split(";"):
        k, _, v = part.partition(":")
        if k.strip() == name and v.strip():
            return v.strip()
    return el.get(name)


def _class_rules(root) -> dict:
    """Flat `.cls{...}` rules, which is how CorelDRAW writes its SVG styles."""
    css = "".join(s.text or "" for s in root.iter(q("style")))
    rules: dict[str, dict] = {}
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        decls = {k.strip(): v.strip() for k, _, v in (d.partition(":") for d in body.split(";")) if v}
        for s in sel.split(","):
            if s.strip().startswith("."):
                key = s.strip()[1:]
                rules[key] = {**rules.get(key, {}), **decls}
    return rules


def inline_classes(root) -> None:
    rules = _class_rules(root)
    for el in root.iter():
        if not isinstance(el.tag, str) or not el.get("class"):
            continue
        for cls in el.get("class").split():
            for k, v in rules.get(cls, {}).items():
                if _declared(el, k) is None:
                    el.set(k, v)


def style(el, name: str, default=None):
    node = el
    while node is not None:
        v = _declared(node, name)
        if v and v != "inherit":
            return v
        node = node.getparent()
    return default


def is_red(color: str | None) -> bool:
    """Red, or close enough that the designer meant a cut line."""
    c = (color or "").replace(" ", "").lower()
    if c == "red":
        return True
    if m := re.fullmatch(r"#([0-9a-f]{6})(?:[0-9a-f]{2})?", c):
        r, g, b = (int(m.group(1)[i : i + 2], 16) for i in (0, 2, 4))
    elif m := re.fullmatch(r"#([0-9a-f])([0-9a-f])([0-9a-f])", c):
        r, g, b = (int(x * 2, 16) for x in m.groups())
    elif m := re.fullmatch(r"rgb\((\d+(?:\.\d+)?)(%?),(\d+(?:\.\d+)?)%?,(\d+(?:\.\d+)?)%?\)", c):
        r, g, b = (float(m.group(i)) * (2.55 if m.group(2) else 1) for i in (1, 3, 4))
    else:
        return False
    return r >= 200 and g <= 70 and b <= 70


def layer_of(el) -> str:
    """CUT, ENGRAVE or ART. An explicit data-layer or layer name wins; pure red strokes cut; black engraves."""
    node = el
    while node is not None:
        label = " ".join(filter(None, (node.get("data-layer"), node.get("id"), node.get(f"{{{INK}}}label")))).lower()
        if re.search(r"\bcut\b", label):
            return "CUT"
        if re.search(r"\bengrave\b", label):
            return "ENGRAVE"
        node = node.getparent()
    if local(el) == "image":
        return "ART"
    if is_red(style(el, "stroke")):
        return "CUT"
    fill = (style(el, "fill", "black") or "").replace(" ", "").lower()
    if fill in ("black", "#000", "#000000", "rgb(0,0,0)"):
        return "ENGRAVE"
    return "ART"


def _set_laser_style(el, layer: str, mm_per_unit: float) -> None:
    for k in ("style", "class"):
        el.attrib.pop(k, None)
    if layer == "CUT":
        attrs = {"fill": "none", "stroke": "#FF0000", "stroke-width": f"{HAIRLINE_MM / mm_per_unit:.6f}"}
    else:
        attrs = {"fill": "#000000", "stroke": "none"}
    for k, v in attrs.items():
        el.set(k, v)


def split_layers(root, laser: bool, mm_per_unit: float) -> dict[str, list]:
    """Group every drawable by layer, keeping ancestor transforms and clips."""
    out: dict[str, list] = {"ART": [], "ENGRAVE": [], "CUT": []}

    def walk(el, chain):
        for child in el:
            tag = local(child)
            if not tag or tag in DEF_TAGS:
                continue
            if tag in SHAPES or (tag == "text" and not laser):
                layer = layer_of(child) if laser else "ART"
                node = copy.deepcopy(child)
                if laser and layer != "ART":
                    _set_laser_style(node, layer, mm_per_unit)
                for anc in reversed(chain):
                    wrap = etree.Element(
                        q("g"), {k: v for k, v in anc.attrib.items() if k not in ("id", "class", "data-layer")}
                    )
                    wrap.append(node)
                    node = wrap
                out[layer].append(node)
            else:
                walk(child, [*chain, child])

    walk(root, [])
    return out


def svg_doc(width_mm: float, height_mm: float, children, defs=()) -> bytes:
    root = etree.Element(
        q("svg"),
        {
            "width": f"{width_mm:.4f}mm",
            "height": f"{height_mm:.4f}mm",
            "viewBox": f"0 0 {width_mm:.4f} {height_mm:.4f}",
        },
        nsmap=NSMAP,
    )
    if defs:
        box = etree.SubElement(root, q("defs"))
        for d in defs:
            box.append(copy.deepcopy(d))
    for c in children:
        root.append(c)
    return etree.tostring(root, xml_declaration=True, encoding="utf-8")


def layer_group(name: str, children):
    g = etree.Element(q("g"), {"id": name, f"{{{INK}}}groupmode": "layer", f"{{{INK}}}label": name}, nsmap=NSMAP)
    for c in children:
        g.append(c)
    return g


def _no_fetch(url, *_):
    if url.startswith("data:image/"):
        from urllib.request import urlopen

        return urlopen(url).read()  # data: URI only; no network
    raise ValueError("External resources are blocked")


def svg_to_pdf(svg: bytes) -> bytes:
    return cairosvg.surface.PDFSurface.convert(bytestring=svg, unsafe=False, url_fetcher=_no_fetch)


def merge_pdfs(pdfs: list[bytes]) -> bytes:
    out = pymupdf.open()
    for data in pdfs:
        with pymupdf.open(stream=data, filetype="pdf") as src:
            out.insert_pdf(src)
    return out.tobytes(garbage=4, deflate=True)
