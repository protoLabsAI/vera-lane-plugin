"""Test bootstrap — load the plugin host-free and stand up a fake Vera operator API.

The fake is a real stdlib HTTP server (not a mocked ``_call``), so the tests exercise the
actual request bodies, headers and error handling the tool sends over the wire.
"""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _plugin_testkit import install_host_stubs, load_plugin  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PLUGIN_ID = "vera-lane"
TOKEN = "test-token"

install_host_stubs()


@pytest.fixture
def plugin():
    return load_plugin(ROOT, PLUGIN_ID)


class FakeVera:
    """Vera's /api/config surface. ``config`` is her live config; knobs simulate failures."""

    def __init__(self):
        self.config = {
            "model": {"name": "protolabs/smart", "provider": "openai", "reasoning_effort": "", "temperature": 0.2},
            "pr_reviewer": {"model": ""},
        }
        self.posts: list[dict] = []
        self.refuse_post: int | None = None  # HTTP status to refuse a config POST with
        self.ignore_post = False  # accept the POST but don't apply it
        self.probe = {"ok": True}
        self.read_body = None  # override the GET /api/config response

    def handler(self):
        vera = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def _send(self, code, doc):
                raw = json.dumps(doc).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _authed(self):
                if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                    self._send(401, {"detail": "Unauthorized"})
                    return False
                return True

            def do_GET(self):
                if not self._authed():
                    return
                if self.path == "/api/config":
                    return self._send(200, vera.read_body if vera.read_body is not None else {"config": vera.config})
                self._send(404, {"detail": "not found"})

            def do_POST(self):
                if not self._authed():
                    return
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if self.path == "/api/config":
                    vera.posts.append(body)
                    if vera.refuse_post:
                        return self._send(vera.refuse_post, {"detail": "refused"})
                    if not vera.ignore_post:
                        for section, keys in body["config"].items():
                            vera.config.setdefault(section, {}).update(keys)
                    return self._send(200, {"ok": True})
                if self.path == "/api/config/test-model":
                    return self._send(200, vera.probe)
                self._send(404, {"detail": "not found"})

        return H


@pytest.fixture
def vera():
    fake = FakeVera()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), fake.handler())
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    fake.base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield fake
    srv.shutdown()
    srv.server_close()
