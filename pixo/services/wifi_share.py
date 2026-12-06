"""Local Wi-Fi file transfer server (stdlib http.server) for Phone <-> PC Notch Shelf."""

from __future__ import annotations

import html
import json
import mimetypes
import os
import re
import secrets
import socket
import threading
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from pixo.config import get_shelf_dir


def _safe_filename(raw: str) -> str:
    name = os.path.basename(raw.replace("\\", "/")).strip()
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return name or f"upload_{secrets.token_hex(3)}"


def _parse_multipart(content_type: str, body: bytes) -> List[Tuple[str, bytes]]:
    m = re.search(r'boundary=(?:"([^"]+)"|([^\s;]+))', content_type, re.IGNORECASE)
    if not m:
        return []
    boundary = (m.group(1) or m.group(2)).encode("latin-1", errors="ignore")
    delim = b"--" + boundary
    out: List[Tuple[str, bytes]] = []
    for part in body.split(delim):
        if not part or part.startswith(b"--"):
            continue
        if part.startswith(b"\r\n"):
            part = part[2:]
        hdr_end = part.find(b"\r\n\r\n")
        if hdr_end < 0:
            continue
        hdr_blob = part[:hdr_end].decode("utf-8", errors="replace")
        payload = part[hdr_end + 4 :]
        if payload.endswith(b"\r\n"):
            payload = payload[:-2]
        fn_match = re.search(r'filename="([^"]*)"', hdr_blob, re.IGNORECASE)
        if fn_match and fn_match.group(1):
            out.append((fn_match.group(1), payload))
    return out


def get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.3)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"


_MOBILE_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Pixo Transfer</title>
<style>
  :root { color-scheme: dark; }
  body {
    margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    background: #0d0f14; color: #f1f5f9; padding: 20px;
  }
  .card {
    max-width: 520px; margin: 0 auto; background: #161922;
    border: 1px solid #262b38; border-radius: 18px; padding: 18px;
    box-shadow: 0 12px 40px rgba(0,0,0,0.45);
  }
  h1 { margin: 0 0 4px; font-size: 20px; }
  p.sub { margin: 0 0 16px; color: #94a3b8; font-size: 13px; }
  .upload-box {
    display: flex; flex-direction: column; gap: 10px;
    background: #1d2230; border: 1px dashed #3b445b; border-radius: 14px;
    padding: 16px; margin-bottom: 18px;
  }
  input[type=file] { color: #cbd5e1; font-size: 14px; }
  button {
    background: #6366f1; color: white; border: 0; border-radius: 10px;
    padding: 11px 16px; font-weight: 600; font-size: 14px; cursor: pointer;
  }
  button:active { opacity: 0.85; }
  .item {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    background: #1b202d; border-radius: 12px; padding: 11px 13px; margin-top: 8px;
  }
  .name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 14px; }
  .meta { color: #94a3b8; font-size: 12px; }
  a.dl {
    text-decoration: none; background: #262c3d; color: #e2e8f0;
    padding: 7px 12px; border-radius: 9px; font-size: 13px; font-weight: 600;
    white-space: nowrap;
  }
  .status { font-size: 13px; color: #34d399; min-height: 18px; }
</style>
</head>
<body>
  <div class="card">
    <h1>Pixo Shelf</h1>
    <p class="sub">Send files to your PC or download items from the Notch Shelf.</p>
    <div class="upload-box">
      <input id="fileInput" type="file" multiple />
      <button onclick="uploadFiles()">Send to PC Shelf</button>
      <div id="status" class="status"></div>
    </div>
    <h2 style="font-size:15px;margin:0 0 8px;color:#cbd5e1;">Files on PC Shelf</h2>
    <div id="list">__FILES_HTML__</div>
  </div>
<script>
async function uploadFiles() {
  const input = document.getElementById('fileInput');
  const status = document.getElementById('status');
  if (!input.files.length) { status.textContent = 'Select a file first.'; return; }
  const fd = new FormData();
  for (const f of input.files) fd.append('files', f);
  status.textContent = 'Uploading...';
  try {
    const res = await fetch('/upload?t=__TOKEN__', { method: 'POST', body: fd });
    if (res.ok) {
      status.textContent = 'Uploaded! Reloading...';
      setTimeout(() => location.reload(), 600);
    } else {
      status.textContent = 'Upload failed.';
    }
  } catch (e) {
    status.textContent = 'Network error.';
  }
}
</script>
</body>
</html>"""


class WifiShareServer:
    def __init__(
        self,
        get_files: Callable[[], List[str]],
        on_file_uploaded: Callable[[str], None],
    ) -> None:
        self._get_files = get_files
        self._on_file_uploaded = on_file_uploaded
        self._token = secrets.token_urlsafe(8)
        self._server = None
        self._thread: Optional[threading.Thread] = None
        self.port: Optional[int] = None
        self.url: str = ""

    @property
    def is_running(self) -> bool:
        return self._server is not None

    def start(self) -> str:
        if self._server is not None:
            return self.url

        shelf_dir = get_shelf_dir()
        token = self._token
        get_files = self._get_files
        on_uploaded = self._on_file_uploaded

        class _ShareHandler(BaseHTTPRequestHandler):
            def log_message(self, format, *args) -> None:
                return

            def _check_token(self) -> Tuple[str, bool]:
                parsed = urllib.parse.urlsplit(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                ok = (qs.get("t") or [""])[0] == token
                return parsed.path, ok

            def _send_bytes(
                self, status: int, data: bytes, ctype: str = "text/html; charset=utf-8"
            ) -> None:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                path, ok = self._check_token()
                if not ok:
                    self._send_bytes(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain")
                    return

                if path == "/":
                    files = [p for p in get_files() if os.path.isfile(p)]
                    rows = []
                    for idx, fpath in enumerate(files):
                        name = html.escape(os.path.basename(fpath))
                        try:
                            sz = os.path.getsize(fpath)
                            if sz < 1024:
                                sz_str = f"{sz} B"
                            elif sz < 1024 * 1024:
                                sz_str = f"{sz / 1024:.1f} KB"
                            else:
                                sz_str = f"{sz / (1024 * 1024):.1f} MB"
                        except OSError:
                            sz_str = ""
                        rows.append(
                            f'<div class="item"><div style="min-width:0">'
                            f'<div class="name">{name}</div><div class="meta">{sz_str}</div></div>'
                            f'<a class="dl" href="/dl/{idx}?t={token}">Download</a></div>'
                        )
                    files_html = "".join(rows) if rows else '<p class="meta">Shelf is empty.</p>'
                    page = (
                        _MOBILE_HTML.replace("__FILES_HTML__", files_html)
                        .replace("__TOKEN__", token)
                        .encode("utf-8")
                    )
                    self._send_bytes(HTTPStatus.OK, page)
                    return

                if path.startswith("/dl/"):
                    try:
                        idx = int(path[4:])
                    except ValueError:
                        self._send_bytes(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")
                        return
                    files = [p for p in get_files() if os.path.isfile(p)]
                    if idx < 0 or idx >= len(files):
                        self._send_bytes(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")
                        return
                    target_path = Path(files[idx])
                    ctype = mimetypes.guess_type(target_path.name)[0] or "application/octet-stream"
                    try:
                        sz = target_path.stat().st_size
                        self.send_response(HTTPStatus.OK)
                        self.send_header("Content-Type", ctype)
                        self.send_header(
                            "Content-Disposition",
                            f'attachment; filename="{_safe_filename(target_path.name)}"',
                        )
                        self.send_header("Content-Length", str(sz))
                        self.end_headers()
                        with target_path.open("rb") as fp:
                            while chunk := fp.read(65536):
                                self.wfile.write(chunk)
                    except OSError:
                        self._send_bytes(HTTPStatus.NOT_FOUND, b"Read error", "text/plain")
                    return

                self._send_bytes(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")

            def do_POST(self) -> None:
                path, ok = self._check_token()
                if not ok:
                    self._send_bytes(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain")
                    return
                if path != "/upload":
                    self._send_bytes(HTTPStatus.NOT_FOUND, b"Not found", "text/plain")
                    return

                length = int(self.headers.get("Content-Length", "0") or 0)
                if length <= 0:
                    self._send_bytes(HTTPStatus.BAD_REQUEST, b"Empty upload", "text/plain")
                    return
                body = self.rfile.read(length)
                ctype = self.headers.get("Content-Type", "")
                saved = []
                for raw_name, data in _parse_multipart(ctype, body):
                    safe = _safe_filename(raw_name)
                    target = shelf_dir / safe
                    stem, ext = target.stem, target.suffix
                    counter = 1
                    while target.exists():
                        target = shelf_dir / f"{stem}_{counter}{ext}"
                        counter += 1
                    target.write_bytes(data)
                    saved.append(str(target))
                    on_uploaded(str(target))
                payload = json.dumps({"saved": saved}).encode("utf-8")
                self._send_bytes(HTTPStatus.OK, payload, "application/json")

        self._server = ThreadingHTTPServer(("0.0.0.0", 0), _ShareHandler)
        self._server.daemon_threads = True
        self.port = self._server.server_port
        ip = get_lan_ip()
        self.url = f"http://{ip}:{self.port}/?t={token}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self.url

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
        self.port = None
        self.url = ""
