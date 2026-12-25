"""Serves the built frontend, so one origin carries the pages and the API."""

from flask import Flask, abort, send_from_directory

CSP = (
    "default-src 'self'; script-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


def register_web(app: Flask) -> None:
    root = app.config["SC"].web_dir
    if not (root / "index.html").is_file():  # development uses the Vite server
        return

    @app.get("/assets/<path:name>")
    def asset(name):
        resp = send_from_directory(root / "assets", name)
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"  # names carry a content hash
        return resp

    @app.get("/")
    @app.get("/<path:path>")
    def page(path=""):
        if path == "api" or path.startswith("api/"):
            abort(404)
        resp = send_from_directory(root, "index.html")
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers["Content-Security-Policy"] = CSP
        return resp
