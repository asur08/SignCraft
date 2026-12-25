"""Long name lists, other programs' drawings, fonts and cut lines."""

import io
import json

import pytest

from app.engines import merge, proof, svgtools
from app.errors import AppError

HEAD = '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" viewBox="0 0 100 50">'


def svg(body, head=HEAD):
    return (head + body + "</svg>").encode()


def run(body, rows, head=HEAD, **opts):
    return merge.run_template(svg(body, head), "t.svg", rows, merge.MergeOptions(**opts))[0]


def test_tag_cut_across_tspans_is_filled():
    body = '<text x="5" y="25"><tspan>{{na</tspan><tspan>me}}</tspan></text>'
    r = run(body, [{"name": "Anjali"}])
    assert r.warnings == [] and b"{{" not in r.svg and r.svg.count(b"<path") == 1


@pytest.mark.parametrize(
    "body",
    [
        '<flowRoot><flowPara>{{name}}</flowPara></flowRoot><text x="1" y="9">{{rank}}</text>',
        '<text x="1" y="9">{{</text><text x="9" y="9">name}}</text>',
    ],
)
def test_drawings_that_would_lose_names_are_refused(body):
    with pytest.raises(AppError, match="names would be lost"):
        run(body, [{"name": "A"}])


def test_missing_name_and_missing_letters_stop_the_run():
    body = '<text x="5" y="25">{{name}}</text>'
    with pytest.raises(AppError, match="row 2"):
        run(body, [{"name": "A"}, {"name": " "}])
    with pytest.raises(AppError, match="empty boxes"):
        run(body, [{"name": "अनु"}])
    assert any("Emoji" in w for w in run(body, [{"name": "Anu 🎉"}]).warnings)


def test_unclear_size_is_asked_for():
    head = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 170 85">'
    body = '<text x="5" y="25">{{name}}</text>'
    with pytest.raises(AppError, match="how big"):
        run(body, [{"name": "A"}], head)
    assert b'width="60.0000mm"' in run(body, [{"name": "A"}], head, width_mm=60).piece_svgs[0]


def test_near_red_cuts_and_none_is_said():
    assert svgtools.is_red("#ED1C24") and svgtools.is_red("rgb(230,30,40)") and not svgtools.is_red("#ff8800")
    text = '<text x="5" y="25">{{name}}</text>'
    r = run('<rect width="90" height="40" fill="none" stroke="#ee1c25"/>' + text, [{"name": "A"}], laser=True)
    assert r.cut_lines == 1
    r = run('<rect width="90" height="40" fill="none" stroke="#0000ff"/>' + text, [{"name": "A"}], laser=True)
    assert r.cut_lines == 0 and "No cut lines" in r.warnings[0]


def test_long_list_gets_sheets_not_pages():
    r = run('<text x="5" y="25">{{name}}</text>', [{"name": f"Name {i}"} for i in range(250)])
    pages, pdf = proof.build_proof(r.pdf, "proof.pdf", "Shop")
    assert len(pages) == 11 and pdf.startswith(b"%PDF")


def test_shop_font(mcs):
    from app.engines.textshape import FONT_DIR

    font = (FONT_DIR / "Latin-Bold.ttf").read_bytes()
    mcs.form("/bulk/font", {"file": (io.BytesIO(b"\x00\x01\x00\x00junk"), "a.ttf")}, 400)
    assert mcs.form("/bulk/font", {"file": (io.BytesIO(font), "shop.ttf")})["name"] == "shop.ttf"
    out = mcs.form(
        "/bulk/merge",
        {
            "template": (io.BytesIO(svg('<text x="5" y="25">{{name}}</text>')), "t.svg"),
            "rows": json.dumps([{"name": "Anu"}]),
        },
    )
    assert out["rows"] == 1
    assert mcs.call("delete", "/bulk/font")["name"] == ""
