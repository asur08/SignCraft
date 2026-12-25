import pytest


@pytest.fixture
def web(app, tmp_path):
    """A second app, so the shared one keeps its real static folder."""
    from app import create_app

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<title>SignCraft</title>")
    (tmp_path / "assets" / "a.js").write_text("1")
    (tmp_path.parent / "outside.txt").write_text("private")
    other = create_app(
        database_url=app.config["SC"].database_url, web_dir=tmp_path, run_worker=False, rate_limits=False
    )
    return other.test_client()


def test_pages_fall_back_to_the_app(web):
    for path in ("/", "/proof/some-token", "/settings"):
        r = web.get(path)
        assert r.status_code == 200 and b"SignCraft" in r.data
        assert r.headers["Cache-Control"] == "no-cache"
        assert "script-src 'self'" in r.headers["Content-Security-Policy"]
        assert "sandbox" not in r.headers["Content-Security-Policy"]


def test_assets_are_cached_and_missing_ones_are_404(web):
    assert "immutable" in web.get("/assets/a.js").headers["Cache-Control"]
    assert web.get("/assets/old.js").status_code == 404
    assert b"private" not in web.get("/assets/..%2f..%2foutside.txt").data


def test_unknown_api_path_is_never_the_app(web):
    r = web.get("/api/public/nope")
    assert r.status_code == 404 and r.is_json


def test_health_responds(web):
    assert web.get("/api/health").status_code == 200
