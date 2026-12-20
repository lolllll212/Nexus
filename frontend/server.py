#!/usr/bin/env python3
"""HOLO — hand-gesture control deck (Jarvis V7 prototype). Stdlib only, port 4890.

Serves the deck page + the note cards it manipulates. Hand tracking is Google
MediaPipe (Apache-2.0) loaded from CDN in the page; every gesture on top is ours,
written clean — no third-party gesture code. Camera frames never leave the page.

Endpoints:
  GET  /               → holo.html
  GET  /api/notes      → [{name, title, body}] from the folder in holo.json
                         (falls back to ./sample-notes so it runs instantly)
  POST /api/state      → future Jarvis hook: writes state/holo-state.json so the
                         big brain can react to what the hands did ("Card pinned,
                         sir"). Nothing reads it yet by design — prototype stays
                         standalone until proven.
"""
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("HOLO_PORT", "4890"))

# the page, cached at boot: long-lived processes on macOS can silently lose file
# access (TCC) hours in — serving the boot-time copy beats a 500 "missing" page
try:
    PAGE_CACHE = [open(os.path.join(ROOT, "holo.html"), "rb").read()]
except OSError:
    PAGE_CACHE = [None]

def notes_dir():
    try:
        cfg = json.load(open(os.path.join(ROOT, "holo.json")))
        d = os.path.expanduser(cfg.get("folder", ""))
        if d and os.path.isdir(d):
            return d
    except Exception:
        pass
    return os.path.join(ROOT, "sample-notes")

def _note(path, n):
    try:
        text = open(path, encoding="utf-8", errors="ignore").read()
    except OSError:
        return None
    lines = [line for line in text.splitlines() if line.strip()]
    title = (lines[0].lstrip("# ").strip() if lines else n)[:48] or n
    rest = [line for line in lines[1:] if not line.startswith("#")]
    return {"name": n, "title": title, "body": "\n".join(rest)[:420],
            "full": "\n".join(lines[1:])[:4000]}

def load_notes(limit=18):
    out = []
    d = notes_dir()
    try:
        for n in sorted(x for x in os.listdir(d) if x.endswith((".md", ".txt")))[:limit]:
            note = _note(os.path.join(d, n), n)
            if note:
                out.append(note)
    except OSError:
        pass
    return out

def load_tree(limit_files=14):
    """One level deep: subfolders become ORBS; loose root files gather under 'NOTES'."""
    d = notes_dir()
    tree = []
    try:
        entries = sorted(os.listdir(d))
        loose = []
        for e in entries:
            p = os.path.join(d, e)
            if os.path.isdir(p) and not e.startswith("."):
                files = []
                for n in sorted(x for x in os.listdir(p) if x.endswith((".md", ".txt")))[:limit_files]:
                    note = _note(os.path.join(p, n), n)
                    if note:
                        files.append(note)
                if files:
                    tree.append({"kind": "folder", "name": e.upper()[:22], "files": files})
            elif e.endswith((".md", ".txt")):
                note = _note(p, e)
                if note:
                    loose.append(note)
        if loose:
            tree.append({"kind": "folder", "name": "NOTES", "files": loose[:limit_files]})
    except OSError:
        pass
    return tree

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):  # quiet
        pass

    def _send(self, code, body, ctype="application/json"):
        try:
            b = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            if ctype.startswith("text/html"):
                self.send_header("Cache-Control", "no-store")   # a stale cached page hid real fixes once
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            if getattr(self, "command", "") != "HEAD":
                self.wfile.write(b)
        except (BrokenPipeError, ConnectionResetError):
            pass

    MIME = {
        ".mjs": "text/javascript",
        ".js": "text/javascript",
        ".css": "text/css",
        ".wasm": "application/wasm",
        ".task": "application/octet-stream",
        ".glb": "model/gltf-binary",
        ".svg": "image/svg+xml",
        ".json": "application/json",
    }

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        p = self.path.split("?")[0]
        # Primary HOLO Hand-Gesture Control Deck (User UI)
        if p in ("/", "/holo", "/holo.html"):
            try:
                body = open(os.path.join(ROOT, "holo.html"), "rb").read()
                PAGE_CACHE[0] = body
            except OSError:
                body = PAGE_CACHE[0]          # disk access lost (TCC) — serve the boot copy
            if body is None:
                return self._send(500, {"error": "holo.html missing"})
            return self._send(200, body, "text/html; charset=utf-8")

        # Secondary Studio & Workshop OS view
        if p in ("/studio", "/react", "/workshop", "/index.html"):
            idx = os.path.join(ROOT, "index.html")
            if os.path.isfile(idx):
                return self._send(200, open(idx, "rb").read(), "text/html; charset=utf-8")
        if p == "/api/props":
            # PROPS: any .glb dropped into props/ becomes a grabbable 3D object
            try:
                names = sorted(x for x in os.listdir(os.path.join(ROOT, "props"))
                               if x.endswith(".glb"))[:6]
            except OSError:
                names = []
            return self._send(200, names)
        if p.startswith(("/vendor/", "/props/", "/assets/")):
            # self-hosted tracking libs and built frontend assets
            safe = os.path.normpath(p.lstrip("/"))
            allowed_prefixes = (f"vendor{os.sep}", f"props{os.sep}", f"assets{os.sep}")
            if safe.startswith(allowed_prefixes) and ".." not in safe.split(os.sep):
                full = os.path.join(ROOT, safe)
                if os.path.isfile(full):
                    ext = os.path.splitext(full)[1]
                    try:
                        return self._send(200, open(full, "rb").read(),
                                          self.MIME.get(ext, "application/octet-stream"))
                    except OSError:
                        pass
            return self._send(404, {"error": "not found"})
        if p == "/api/notes":
            return self._send(200, load_notes())
        if p == "/api/tree":
            return self._send(200, load_tree())
        return self._send(404, {"error": "not found"})

    def _read_json_body(self, max_bytes: int = 1024 * 1024):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None, "invalid Content-Length"
        if n < 0 or n > max_bytes:
            return None, f"payload exceeds {max_bytes} bytes"
        try:
            return json.loads(self.rfile.read(n) or b"{}"), None
        except Exception:
            return {}, None

    def do_POST(self):
        import tempfile

        p = self.path.split("?")[0]
        if p == "/api/diag":              # the page phones home its own crash report
            data, err = self._read_json_body()
            if err:
                return self._send(413 if "exceeds" in err else 400, {"error": err})
            if not isinstance(data, dict):
                data = {}
            data["ts"] = time.time()
            try:
                state_dir = os.path.join(ROOT, "state")
                os.makedirs(state_dir, exist_ok=True)
                with tempfile.NamedTemporaryFile("w", dir=state_dir, prefix=".holo-diag-", delete=False) as f:
                    tmp = f.name
                    json.dump(data, f, indent=2)
                os.replace(tmp, os.path.join(state_dir, "holo-diag.json"))
            except OSError:
                pass
            return self._send(200, {"ok": True})
        if p != "/api/state":
            return self._send(404, {"error": "not found"})
        data, err = self._read_json_body()
        if err:
            return self._send(413 if "exceeds" in err else 400, {"error": err})
        if not isinstance(data, dict):
            data = {}
        data["ts"] = time.time()
        try:
            state_dir = os.path.join(ROOT, "state")
            os.makedirs(state_dir, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", dir=state_dir, prefix=".holo-state-", delete=False) as f:
                tmp = f.name
                json.dump(data, f)
            os.replace(tmp, os.path.join(state_dir, "holo-state.json"))
        except OSError:
            pass
        return self._send(200, {"ok": True})

if __name__ == "__main__":
    print(f"HOLO deck on http://0.0.0.0:{PORT}  ·  notes: {notes_dir()}")
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
