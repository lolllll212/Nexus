"""Tests for the loopback-only local web inspection tool."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from nexus.infrastructure.adapters.execution import local_web_tools
from nexus.infrastructure.adapters.execution.extended_tools import EXTENDED_HANDLERS, TOOL_DEFS

PAGE = """<!doctype html>
<html><head><title>Nexus Dev</title>
<script type="module" src="/@vite/client"></script>
<script>window.__ready = true;</script>
</head><body>
<main><h1>Hello Dev</h1><h2>Second section</h2>
<p>Rendered by the NEXUS local web tool.</p>
<a href="/about">About us</a>
<form action="/save" method="post">
<input name="email" type="email" placeholder="Email">
<textarea name="note" placeholder="Note"></textarea>
<button type="submit">Save</button>
</form>
</main></body></html>
"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler contract
        body = PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        return


@pytest.fixture
def dev_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_tool_is_advertised_and_dispatchable():
    assert "inspect_local_web" in {entry["id"] for entry in TOOL_DEFS}
    assert "inspect_local_web" in EXTENDED_HANDLERS


async def test_registry_resolves_the_tool():
    from nexus.infrastructure.adapters.execution.builtin_tools import (
        BuiltinToolRegistry,
        default_builtin_tools,
    )

    registry = BuiltinToolRegistry(default_builtin_tools())
    assert await registry.get("inspect_local_web") is not None


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "http://10.0.0.5/",
        "http://192.168.1.10:5173/",
        "http://169.254.169.254/latest/meta-data/",
    ],
)
async def test_rejects_non_loopback_targets(url):
    result = await local_web_tools.inspect_local_web({"url": url})
    assert result["ok"] is False
    assert "loopback" in result["error"]


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://127.0.0.1/", ""])
async def test_rejects_non_http_schemes_and_empty_urls(url):
    result = await local_web_tools.inspect_local_web({"url": url})
    assert result["ok"] is False
    assert result["error"]


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:5173/",
        "http://app.localhost:5173/",
        "http://127.0.0.1:5173/",
        "http://[::1]:5173/",
        "http://0.0.0.0:5173/",
    ],
)
def test_accepts_every_loopback_spelling(url):
    assert local_web_tools._loopback_error(url) is None


async def test_sees_a_local_dev_server_without_rendering(dev_server):
    result = await local_web_tools.inspect_local_web({"url": dev_server, "render": False})

    assert result["ok"] is True
    assert result["status"] == 200
    assert result["title"] == "Nexus Dev"
    assert result["rendered"] is False
    assert {"level": "h1", "text": "Hello Dev"} in result["headings"]
    assert {"level": "h2", "text": "Second section"} in result["headings"]
    assert "Rendered by the NEXUS local web tool." in result["text"]
    assert any(link["url"].endswith("/about") for link in result["links"])

    labels = {control["label"] for control in result["controls"]}
    assert "Save" in labels
    assert any(control["placeholder"] == "Email" for control in result["controls"])
    assert result["forms"] == 1
    assert result["scripts"]["total"] >= 2
    assert "vite" in result["frameworks"]
    assert any("JavaScript did not run" in note for note in result["notes"])


async def test_falls_back_to_http_when_no_browser_is_installed(dev_server, monkeypatch):
    monkeypatch.setattr(local_web_tools, "_find_browser", lambda override=None: None)

    result = await local_web_tools.inspect_local_web({"url": dev_server, "screenshot": True})

    assert result["ok"] is True
    assert result["rendered"] is False
    assert result["screenshot"] is None
    assert any("no Chrome" in note for note in result["notes"])
    assert any("screenshot was requested" in note for note in result["notes"])


async def test_unreachable_port_is_actionable():
    result = await local_web_tools.inspect_local_web({"url": "http://127.0.0.1:1/", "render": False})

    assert result["ok"] is False
    assert "could not reach" in result["error"]
    assert "dev server" in result["hint"]


async def test_include_dom_returns_markup(dev_server):
    result = await local_web_tools.inspect_local_web(
        {"url": dev_server, "render": False, "include_dom": True}
    )

    assert "<h1>Hello Dev</h1>" in result["dom"]
    assert result["dom_chars"] == len(result["dom"])
    assert result["dom_truncated"] is False
