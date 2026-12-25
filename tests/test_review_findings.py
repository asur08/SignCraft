"""Cases found in the Python review."""

import re
from datetime import datetime

import pytest

from app.engines import merge, svgtools
from app.services import nlp

NOW = datetime(2026, 12, 2, 10, tzinfo=nlp.IST)
HEAD = '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" viewBox="0 0 100 50">'


@pytest.mark.parametrize(
    "text,qty",
    [
        ("6 x 4 feet flex banner", None),
        ("5 x 3 ft board", None),
        ("Rahul 9847012345 flex banner", None),
        ("6 x 4 feet flex banner 2 nos", 2),
        ("25 wooden mementos 8 inch", 25),
    ],
)
def test_size_and_phone_are_not_quantity(text, qty):
    assert nlp.quantity(text) == qty


def test_dates():
    assert nlp.due_date("in 4-5 days", NOW).day == 7
    assert nlp.due_date("5/1", NOW).date().isoformat() == "2027-01-05"
    assert nlp.due_date("24/12", NOW).date().isoformat() == "2026-12-24"


def test_amount_needs_digits_and_whole_word(ctx):
    def amounts(text):
        r = nlp.parse_job(text)
        return r["total_amount"], r["advance_paid"]

    assert amounts("total, advance 500") == (None, "500.00")
    assert amounts("subtotal 500") == (None, None)


def test_mixed_units():
    d = nlp.dimensions("4ft x 6 inches")
    assert (float(d["width"]), d["height"], d["unit"]) == (48.0, "6", "inches")


def spans(body, row):
    """Horizontal extent of each drawn run."""
    piece = merge.render_piece(
        merge.load_template((HEAD + body + "</svg>").encode(), "t.svg"), row, merge.MergeOptions(), [], ""
    )
    out = []
    for p in piece.iter(svgtools.q("path")):
        xs = [float(x) for x in re.findall(r"(-?[\d.]+) -?[\d.]+", p.get("d"))]
        out.append((min(xs), max(xs)))
    return out


@pytest.mark.parametrize("anchor", ["start", "middle", "end"])
def test_tspan_runs_do_not_overlap_or_overflow(anchor):
    x = {"start": 5, "middle": 50, "end": 95}[anchor]
    body = f'<text x="{x}" y="25" font-size="5" text-anchor="{anchor}">Name: <tspan>{{{{name}}}}</tspan> Class 5</text>'
    for name in ("Anu", "Venkatanarayanan Subrahmanian Namboothiripad"):
        runs = spans(body, {"name": name})
        assert len(runs) == 3
        assert all(a[1] < b[0] for a, b in zip(runs, runs[1:]))
        assert runs[0][0] >= 0 and runs[-1][1] <= 100
        if anchor == "middle":
            assert (runs[0][0] + runs[-1][1]) / 2 == pytest.approx(50, abs=1)


def test_tag_case_is_ignored():
    r = merge.merge(
        merge.load_template((HEAD + '<text x="5" y="25">{{Name}}</text></svg>').encode(), "t.svg"), [{"name": "Anu"}]
    )
    assert r.warnings == []


def test_quoted_local_gradient_survives_and_remote_does_not():
    keep = svgtools.parse_svg((HEAD + """<rect fill="url( '#g')"/></svg>""").encode())
    drop = svgtools.parse_svg((HEAD + """<rect fill="url('http://x/#g')"/></svg>""").encode())
    assert keep[0].get("fill") and not drop[0].get("fill")


def test_group_fill_rule_is_kept():
    r = merge.merge(
        merge.load_template(
            (
                HEAD + '<g fill-rule="evenodd"><path d="M0 0h9v9z"/></g><text x="5" y="25">{{name}}</text></svg>'
            ).encode(),
            "t.svg",
        ),
        [{"name": "A"}],
    )
    assert b'fill-rule="evenodd"' in r.svg
