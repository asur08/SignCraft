"""Serves the built frontend, so one origin carries the pages and the API."""

from flask import Flask, abort, redirect, send_from_directory

CSP = (
    "default-src 'self'; script-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
# Fixed names next to index.html: what a phone needs to install the app and to share files into it.
APP_FILES = ("manifest.webmanifest", "sw.js", "icon-192.png", "icon-512.png", "icon-maskable.png")


def register_web(app: Flask) -> None:
    root = app.config["SC"].web_dir
    if not (root / "index.html").is_file():  # development uses the Vite server
        return

    @app.get("/assets/<path:name>")
    def asset(name):
        resp = send_from_directory(root / "assets", name)
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"  # names carry a content hash
        return resp

    @app.post("/share")
    def share():
        """A phone that shares a file is answered by sw.js. Without it the file is lost, so open the empty form."""
        return redirect("/?new=1", 303)

    @app.get("/")
    @app.get("/<path:path>")
    def page(path=""):
        if path == "api" or path.startswith("api/"):
            abort(404)
        if path in APP_FILES and (root / path).is_file():
            resp = send_from_directory(root, path)
            resp.headers["Cache-Control"] = "no-cache"
            resp.headers["Content-Security-Policy"] = CSP  # the default "sandbox" takes storage away from sw.js
            return resp
        resp = send_from_directory(root, "index.html")
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers["Content-Security-Policy"] = CSP
        return resp
