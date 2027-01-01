"""Playground server for `zwoz play` (and helpers for `zwoz web`).

Serves the playground page (editor + 3D view) from package web assets and
exposes `POST /compile` which transpiles Zwoz source to JavaScript on the
server side. Standard library only.
"""

from __future__ import annotations

import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__
from .errors import ZwozError
from .transpiler import transpile_source

ASSETS_DIR = Path(__file__).parent / "webassets"

_ALLOWED_ASSETS = {
    "three.min.js": "application/javascript",
    "zwoz_runtime.js": "application/javascript",
    "zwoz3d.js": "application/javascript",
    "playground.html": "text/html; charset=utf-8",
    "page.html": "text/html; charset=utf-8",
}

_FALLBACK_DEMO = '''// A tiny spinning cube. Edit me, then press Run!
import "game3d" as g;

g.setup({"background": [18, 20, 38]});
g.camera(4, 3, 6);
g.look_at([0, 0, 0]);
g.ground(16, [36, 42, 64]);

let cube = g.cube(1.4, [255, 122, 80]);
cube.position = [0, 0.7, 0];

g.on_tick(fn(dt, t) {
    cube.rotate([dt * 0.7, dt * 1.1, 0]);
});

g.run();
'''


DEMOS = ("gem_collector", "rigged_hero", "human_model")
_DEMOS_DIR = ASSETS_DIR / "demos"


def demo_source(name: str = "gem_collector") -> str:
    """A bundled demo program by name (gem_collector has an embedded fallback)."""
    candidate = _DEMOS_DIR / f"{name}.zw"
    if candidate.is_file():
        return candidate.read_text(encoding="utf-8")
    if name == "gem_collector":
        return _FALLBACK_DEMO
    if name == "rigged_hero":
        return "// Rigged Hero demo not found in this installation.\nprint(\"see examples_web/rigged_hero.zw\");\n"
    return ""


class _Handler(BaseHTTPRequestHandler):
    server_version = "ZwozPlayground/0.3"

    def log_message(self, format, *args):  # noqa: A002 - keep the console quiet
        pass

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        # Playground assets change between Zwoz releases; never let a browser
        # silently reuse a stale copy (that once caused confusing errors).
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 (http.server API)
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            page = (ASSETS_DIR / "playground.html").read_text(encoding="utf-8")
            page = page.replace("%%DEMO_SOURCE%%", html.escape(demo_source()))
            page = page.replace("%%ZWOZ_VERSION%%", __version__)
            self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/favicon.ico":
            self._send(204, b"", "text/plain")
            return
        if path == "/demos":
            self._send_json({"demos": list(DEMOS)})
            return
        if path.startswith("/demo/"):
            name = path[len("/demo/"):]
            if name in DEMOS:
                self._send(200, demo_source(name).encode("utf-8"), "text/plain; charset=utf-8")
            else:
                self._send(404, b"unknown demo", "text/plain; charset=utf-8")
            return
        if path.startswith("/assets/"):
            name = path[len("/assets/"):]
            content_type = _ALLOWED_ASSETS.get(name)
            asset_path = ASSETS_DIR / name
            if content_type is not None and asset_path.is_file():
                self._send(200, asset_path.read_bytes(), content_type)
                return
        self._send(404, b"not found", "text/plain; charset=utf-8")

    def do_POST(self) -> None:  # noqa: N802 (http.server API)
        path = self.path.split("?", 1)[0]
        if path != "/compile":
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
            source = payload.get("source", "")
            if not isinstance(source, str):
                raise ValueError("source must be a string")
        except (ValueError, UnicodeDecodeError) as exc:
            self._send_json({"ok": False, "error": f"bad request: {exc}"})
            return
        try:
            result = {"ok": True, "js": transpile_source(source)}
        except ZwozError as exc:
            result = {"ok": False, "error": exc.format("<playground>")}
        except Exception as exc:  # pragma: no cover - defensive
            result = {"ok": False, "error": f"internal transpiler error: {exc}"}
        self._send_json(result)

    def _send_json(self, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self._send(200, body, "application/json")


def make_server(port: int = 8000, host: str = "0.0.0.0") -> ThreadingHTTPServer:
    """Create (but do not start) the playground HTTP server."""
    return ThreadingHTTPServer((host, port), _Handler)


def serve(port: int = 8000, host: str = "0.0.0.0") -> None:
    """Run the playground server (blocks until interrupted)."""
    server = make_server(port, host)
    print(f"Zwoz playground: http://localhost:{port}  (Ctrl-C to stop)")
    try:
        server.serve_forever()
    finally:
        server.server_close()
