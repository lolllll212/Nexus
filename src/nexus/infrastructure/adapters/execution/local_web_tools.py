"""See local development servers - ``http://127.0.0.1:5173`` style URLs.

``web_fetch`` is deliberately SSRF-guarded, so loopback URLs are refused. This
module is the narrow, explicit exception: it accepts loopback hosts only
(``localhost``, ``127.0.0.0/8``, ``::1``, ``0.0.0.0``), fetches the page, and
when a Chrome-family browser is installed renders it headlessly so
client-rendered dev servers (Vite, Next, CRA, SvelteKit) are visible after
JavaScript runs. Nothing about the request leaves the machine.
"""

from __future__ import annotations

import asyncio
import base64
import html as html_lib
import ipaddress
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from nexus.infrastructure.adapters.security.ssrf import safe_http_fetch_detailed

_LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})
_BROWSER_NAMES = (
    "chrome",
    "chrome.exe",
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "msedge",
    "msedge.exe",
    "brave-browser",
)
_SKIP_TAGS = {"script", "style", "noscript", "template"}
_FRAMEWORK_MARKERS = (
    ("react", ("data-reactroot", "react.development", "__reactroot")),
    ("next.js", ("__next_data__", "/_next/static")),
    ("vite", ("/@vite/client", "/node_modules/.vite")),
    ("vue", ("data-v-", "__vue__")),
    ("svelte", ("svelte-", "__svelte")),
    ("angular", ("ng-version", "ng-app")),
)


def _clamp_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


def _clamp_float(value: Any, default: float, minimum: float, maximum: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(value or "")).strip()


def _loopback_error(url: str) -> str | None:
    """Return None when ``url`` targets this machine, else an actionable error."""
    try:
        parsed = urlparse((url or "").strip())
    except ValueError as exc:
        return f"could not parse url: {exc}"
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        return f"only http and https URLs are supported (got '{scheme or 'none'}')"
    host = (parsed.hostname or "").lower()
    if not host:
        return "URL is missing a hostname"
    if host == "localhost" or host.endswith(".localhost") or host in _LOOPBACK_NAMES:
        return None
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return (
            f"'{host}' is not a loopback host; inspect_local_web only sees local pages. "
            "Use web_fetch for public URLs."
        )
    if not (ip.is_loopback or ip.is_unspecified):
        return (
            f"'{host}' is not a loopback address; inspect_local_web only sees local pages. "
            "Use web_fetch for public URLs."
        )
    return None


def _candidate_browsers() -> list[str]:
    found: list[str] = []
    for name in _BROWSER_NAMES:
        which = shutil.which(name)
        if which:
            found.append(which)

    roots: list[Path] = []
    relative: list[str] = []
    if os.name == "nt":
        for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(env)
            if base:
                roots.append(Path(base))
        relative = [
            "Google/Chrome/Application/chrome.exe",
            "Microsoft/Edge/Application/msedge.exe",
            "Chromium/Application/chrome.exe",
            "BraveSoftware/Brave-Browser/Application/brave.exe",
        ]
    elif sys.platform == "darwin":
        roots = [Path("/Applications")]
        relative = [
            "Google Chrome.app/Contents/MacOS/Google Chrome",
            "Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "Chromium.app/Contents/MacOS/Chromium",
        ]
    else:
        roots = [Path("/usr/bin"), Path("/usr/local/bin"), Path("/snap/bin")]
        relative = ["google-chrome", "chromium", "chromium-browser", "microsoft-edge"]

    for root in roots:
        for item in relative:
            candidate = root / item
            if candidate.is_file():
                found.append(str(candidate))

    deduped: list[str] = []
    for path in found:
        if path not in deduped:
            deduped.append(path)
    return deduped


def _find_browser(override: str | None = None) -> str | None:
    if override:
        which = shutil.which(override)
        if which:
            return which
        candidate = Path(override).expanduser()
        if candidate.is_file():
            return str(candidate)
    candidates = _candidate_browsers()
    return candidates[0] if candidates else None


class _PageStructureParser(HTMLParser):
    """Headings, form controls, scripts and framework markers from served HTML."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.headings: list[dict[str, str]] = []
        self.controls: list[dict[str, str]] = []
        self.forms = 0
        self.scripts: dict[str, Any] = {"total": 0, "inline": 0, "sources": []}
        self._skip_depth = 0
        self._capture: str | None = None
        self._buffer: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.lower(): (value or "") for key, value in attrs}
        if tag in _SKIP_TAGS:
            if tag == "script":
                self.scripts["total"] += 1
                src = values.get("src", "").strip()
                if src:
                    absolute = urljoin(self.base_url, src)
                    if len(self.scripts["sources"]) < 40 and absolute not in self.scripts["sources"]:
                        self.scripts["sources"].append(absolute)
                else:
                    self.scripts["inline"] += 1
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag in ("h1", "h2", "h3", "button"):
            self._capture = tag
            self._buffer = []
            return
        if tag == "form":
            self.forms += 1
            return
        if tag == "input":
            self.controls.append(
                {
                    "tag": "input",
                    "type": values.get("type") or "text",
                    "name": values.get("name", ""),
                    "placeholder": values.get("placeholder", ""),
                    "label": values.get("aria-label", ""),
                }
            )
        elif tag in ("textarea", "select"):
            self.controls.append(
                {
                    "tag": tag,
                    "type": tag,
                    "name": values.get("name", ""),
                    "placeholder": values.get("placeholder", ""),
                    "label": values.get("aria-label", ""),
                }
            )

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._capture:
            self._buffer.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if self._capture != tag:
            return
        text = _clean(" ".join(self._buffer))
        if text:
            if tag == "button":
                self.controls.append(
                    {
                        "tag": "button",
                        "type": "button",
                        "name": "",
                        "placeholder": "",
                        "label": text[:120],
                    }
                )
            else:
                self.headings.append({"level": tag, "text": text[:200]})
        self._capture = None
        self._buffer = []


def _structure(dom: str, final_url: str) -> dict[str, Any]:
    parser = _PageStructureParser(final_url)
    try:
        parser.feed(dom)
        parser.close()
    except Exception:
        return {
            "headings": [],
            "controls": [],
            "forms": 0,
            "scripts": {"total": 0, "inline": 0, "sources": []},
        }

    deduped: list[dict[str, str]] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    for control in parser.controls:
        key = (
            control["tag"],
            control["type"],
            control["name"],
            control["placeholder"],
            control["label"],
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(control)
    return {
        "headings": parser.headings[:40],
        "controls": deduped[:80],
        "forms": parser.forms,
        "scripts": parser.scripts,
    }


def _framework_hints(dom: str) -> list[str]:
    lowered = dom.lower()
    hints: list[str] = []
    for name, markers in _FRAMEWORK_MARKERS:
        if any(marker in lowered for marker in markers) and name not in hints:
            hints.append(name)
    return hints


def _readable(dom: str, final_url: str) -> tuple[str, str, list[dict[str, str]]]:
    # Imported lazily: extended_tools imports this module at load time.
    from nexus.infrastructure.adapters.execution.extended_tools import _extract_readable_html

    return _extract_readable_html(dom, final_url)


def _png_dimensions(path: str) -> tuple[int | None, int | None]:
    try:
        with open(path, "rb") as handle:
            header = handle.read(24)
        if len(header) >= 24 and header[:8] == b"\x89PNG\r\n\x1a\n":
            width, height = struct.unpack(">II", header[16:24])
            return int(width), int(height)
    except OSError:
        pass
    return None, None


def _invoke_browser(
    browser: str,
    url: str,
    *,
    timeout: float,
    budget_ms: int,
    width: int,
    height: int,
    screenshot_path: str | None,
    dump_dom: bool,
) -> tuple[str | None, str, str | None]:
    profile = tempfile.mkdtemp(prefix="nexus-localweb-profile-")
    args = [
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-background-networking",
        "--disable-sync",
        "--disable-default-apps",
        "--disable-dev-shm-usage",
        "--mute-audio",
        "--hide-scrollbars",
        "--disable-gpu",
        f"--window-size={width},{height}",
        f"--virtual-time-budget={budget_ms}",
    ]
    if screenshot_path:
        args.append(f"--screenshot={screenshot_path}")
    if dump_dom:
        args.append("--dump-dom")
    args.append(url)

    last_error: str | None = None
    try:
        for headless in ("--headless=new", "--headless"):
            try:
                completed = subprocess.run(
                    [browser, headless, *args],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                    shell=False,
                )
            except subprocess.TimeoutExpired:
                return None, "", f"headless browser timed out after {timeout:g}s"
            except OSError as exc:
                return None, "", f"could not start headless browser: {exc}"

            stderr = completed.stderr or ""
            if completed.returncode == 0:
                return completed.stdout or "", stderr, None
            last_error = f"headless browser exited {completed.returncode}: {stderr.strip()[-400:]}"
        return None, "", last_error
    finally:
        shutil.rmtree(profile, ignore_errors=True)


def _render_with_browser(
    browser: str,
    url: str,
    *,
    timeout: float,
    budget_ms: int,
    width: int,
    height: int,
    screenshot_path: str | None,
) -> tuple[str | None, str, str | None]:
    dom, stderr, error = _invoke_browser(
        browser,
        url,
        timeout=timeout,
        budget_ms=budget_ms,
        width=width,
        height=height,
        screenshot_path=screenshot_path,
        dump_dom=True,
    )
    if screenshot_path and not Path(screenshot_path).is_file():
        # Some builds ignore --screenshot together with --dump-dom; retry alone.
        _dom, stderr_shot, error_shot = _invoke_browser(
            browser,
            url,
            timeout=timeout,
            budget_ms=budget_ms,
            width=width,
            height=height,
            screenshot_path=screenshot_path,
            dump_dom=False,
        )
        stderr = stderr_shot or stderr
        error = error or error_shot
    return dom, stderr, error


async def inspect_local_web(params: dict[str, Any]) -> dict[str, Any]:
    """Fetch (and optionally render) a loopback URL such as a Vite dev server."""
    started = time.monotonic()
    url = str(params.get("url") or "").strip()
    if not url:
        return {"ok": False, "error": "url is required", "url": ""}

    blocked = _loopback_error(url)
    if blocked:
        return {
            "ok": False,
            "url": url,
            "error": blocked,
            "hint": "Use web_fetch for public URLs.",
        }

    timeout = _clamp_float(params.get("timeout"), 25.0, 5.0, 120.0)
    max_chars = _clamp_int(params.get("max_chars"), 8000, 500, 50_000)
    render = params.get("render", True) is not False
    screenshot = bool(params.get("screenshot", False))
    include_base64 = bool(params.get("include_base64", False))
    include_dom = bool(params.get("include_dom", False))
    budget_ms = _clamp_int(params.get("virtual_time_budget_ms"), 4000, 0, 30_000)
    width = _clamp_int(params.get("window_width"), 1440, 320, 3840)
    height = _clamp_int(params.get("window_height"), 900, 240, 2160)

    try:
        response = await asyncio.to_thread(
            safe_http_fetch_detailed,
            url,
            timeout=min(timeout, 30.0),
            allow_local=True,
            max_bytes=1_000_000,
        )
    except Exception as exc:
        return {
            "ok": False,
            "url": url,
            "error": f"could not reach {url}: {exc}",
            "hint": "Start the dev server and confirm the port, then retry.",
        }

    status = int(response["status"])
    final_url = str(response["final_url"])
    redirect_blocked = _loopback_error(final_url)
    if redirect_blocked:
        return {
            "ok": False,
            "url": url,
            "final_url": final_url,
            "error": f"redirect left loopback: {redirect_blocked}",
        }

    headers = {str(key).lower(): str(value) for key, value in dict(response["headers"]).items()}
    content_type = headers.get("content-type", "")
    body = str(response["body"])

    notes: list[str] = []
    dom = body
    rendered = False
    browser: str | None = None
    stderr = ""
    screenshot_path: str | None = None

    if not render:
        notes.append("render=false: JavaScript did not run, so client-rendered content may be missing")
    elif status >= 400:
        notes.append(f"HTTP {status}: skipped rendering the error page")
    else:
        browser = _find_browser(str(params.get("browser_path") or "") or None)
        if browser is None:
            notes.append(
                "no Chrome/Edge/Chromium found; reporting the raw HTTP response, so "
                "client-rendered content may be missing. Install a browser or pass browser_path."
            )
        else:
            if screenshot:
                screenshot_path = str(Path(tempfile.mkdtemp(prefix="nexus-localweb-shot-")) / "viewport.png")
            dom_out, stderr, render_error = await asyncio.to_thread(
                _render_with_browser,
                browser,
                url,
                timeout=timeout,
                budget_ms=budget_ms,
                width=width,
                height=height,
                screenshot_path=screenshot_path,
            )
            if render_error:
                notes.append(render_error)
            elif dom_out and dom_out.strip():
                dom = dom_out
                rendered = True
            else:
                notes.append("headless browser returned no DOM; reporting the raw HTTP response")

    title, text, links = _readable(dom, final_url)
    structure = _structure(dom, final_url)

    screenshot_payload: dict[str, Any] | None = None
    if screenshot_path and Path(screenshot_path).is_file():
        data = Path(screenshot_path).read_bytes()
        png_width, png_height = _png_dimensions(screenshot_path)
        screenshot_payload = {
            "path": screenshot_path,
            "bytes": len(data),
            "width": png_width,
            "height": png_height,
            "format": "png",
        }
        if include_base64:
            screenshot_payload["image_base64"] = base64.b64encode(data).decode("ascii")
    elif screenshot:
        notes.append("screenshot was requested but no browser produced one")

    if stderr and stderr.strip() and not rendered:
        notes.append(f"browser stderr: {stderr.strip()[-300:]}")

    payload: dict[str, Any] = {
        "ok": status < 400,
        "url": url,
        "final_url": final_url,
        "status": status,
        "content_type": content_type,
        "title": title,
        "headings": structure["headings"],
        "text": text[:max_chars],
        "text_truncated": len(text) > max_chars,
        "links": links,
        "controls": structure["controls"],
        "forms": structure["forms"],
        "scripts": structure["scripts"],
        "frameworks": _framework_hints(dom),
        "rendered": rendered,
        "browser": browser if rendered else None,
        "dom_chars": len(dom),
        "screenshot": screenshot_payload,
        "notes": notes,
        "duration_ms": int((time.monotonic() - started) * 1000),
    }
    if include_dom:
        payload["dom"] = dom[: min(200_000, max_chars * 4)]
        payload["dom_truncated"] = len(dom) > len(payload["dom"])
    if status >= 400:
        payload["error"] = f"HTTP {status}: {_clean(text)[:300] or 'request failed'}"
    return payload
