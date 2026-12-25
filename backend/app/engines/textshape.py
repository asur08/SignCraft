"""Shape text with HarfBuzz (needed for Malayalam conjuncts) and return vector outlines."""
from functools import lru_cache
from pathlib import Path

import uharfbuzz as hb

FONT_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"
OURS = ("Latin", "LatinExt", "Malayalam")
CHAIN = OURS
_custom = b""


@lru_cache
def _font(name: str, bold: bool):
    face = hb.Face(_custom if name == "Custom" else
                   (FONT_DIR / f"{name}-{'Bold' if bold else 'Regular'}.ttf").read_bytes())
    return hb.Font(face), face.upem, frozenset(face.unicodes)


def use_font(data: bytes) -> None:
    """Draw with the shop's own font first, ours for the letters it lacks. Empty bytes: ours only."""
    global CHAIN, _custom
    _custom, CHAIN = data, ("Custom", *OURS) if data else OURS
    _font.cache_clear()


def font_letters(data: bytes) -> int:
    try:
        return len(hb.Face(data).unicodes)
    except Exception:
        return 0


def missing(text: str) -> set[str]:
    """Characters no font here can draw. They would print as empty boxes."""
    have = [_font(n, False)[2] for n in CHAIN]
    return {c for c in text if not c.isspace() and c not in "\u200c\u200d" and not any(ord(c) in h for h in have)}


def _pick(ch: str, bold: bool, previous: str) -> str:
    # Marks and joiners must stay in the run of the letter they attach to.
    if ch in "‌‍" or ch.isspace():
        return previous
    if previous == "Malayalam" and ord(ch) in _font(previous, bold)[2] and not ch.isascii():
        return previous
    for name in CHAIN:
        if ord(ch) in _font(name, bold)[2]:
            return name
    return CHAIN[0]


def _runs(text: str, bold: bool):
    runs: list[tuple[str, str]] = []
    for ch in text:
        name = _pick(ch, bold, runs[-1][0] if runs else CHAIN[0])
        if runs and runs[-1][0] == name:
            runs = [*runs[:-1], (name, runs[-1][1] + ch)]
        else:
            runs = [*runs, (name, ch)]
    return runs


def shape(text: str, bold: bool = False) -> tuple[float, list]:
    """Return (advance in em, [(font name, glyph id, x em, y em)])."""
    x, glyphs = 0.0, []
    for name, chunk in _runs(text, bold):
        font, upem, _ = _font(name, bold)
        buf = hb.Buffer()
        buf.add_str(chunk)
        buf.guess_segment_properties()
        hb.shape(font, buf, {})
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
            glyphs.append((name, info.codepoint, x + pos.x_offset / upem, pos.y_offset / upem))
            x += pos.x_advance / upem
    return x, glyphs


def text_width(text: str, size: float, bold: bool = False) -> float:
    return shape(text, bold)[0] * size


def outline(text: str, x: float, y: float, size: float, bold: bool = False, anchor: str = "start",
            x_scale: float = 1.0) -> str:
    """SVG path data for `text` with its baseline at (x, y)."""
    width, glyphs = shape(text, bold)
    origin = x - {"start": 0.0, "middle": 0.5, "end": 1.0}.get(anchor, 0.0) * width * size * x_scale
    parts: list[str] = []
    for name, gid, gx, gy in glyphs:
        font, upem, _ = _font(name, bold)
        k = size / upem
        ox, oy = origin + gx * size * x_scale, y - gy * size

        def pt(px, py, ox=ox, oy=oy, k=k):
            return f"{ox + px * k * x_scale:.4f} {oy - py * k:.4f}"

        funcs = hb.DrawFuncs()
        funcs.set_move_to_func(lambda a, b, d: parts.append(f"M{pt(a, b)}"))
        funcs.set_line_to_func(lambda a, b, d: parts.append(f"L{pt(a, b)}"))
        funcs.set_quadratic_to_func(lambda a, b, c, e, d: parts.append(f"Q{pt(a, b)} {pt(c, e)}"))
        funcs.set_cubic_to_func(lambda a, b, c, e, f, g, d: parts.append(f"C{pt(a, b)} {pt(c, e)} {pt(f, g)}"))
        funcs.set_close_path_func(lambda d: parts.append("Z"))
        font.draw_glyph(gid, funcs, None)
    return "".join(parts)
