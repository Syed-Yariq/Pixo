"""Local Wi-Fi file transfer server (Flask) for Phone <-> PC Notch Shelf."""

from __future__ import annotations

import html
import os
import secrets
import socket
import threading
from pathlib import Path
from typing import Callable, List, Optional

from pixo.config import get_shelf_dir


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

        from flask import Flask, abort, jsonify, request, send_file
        from werkzeug.serving import WSGIRequestHandler, make_server
        from werkzeug.utils import secure_filename

        shelf_dir = get_shelf_dir()
        app = Flask("pixo_share")
        token = self._token

        @app.get("/")
        def index():
            if request.args.get("t") != token:
                abort(403)
            files = [p for p in self._get_files() if os.path.isfile(p)]
            rows = []
            for idx, path in enumerate(files):
                name = html.escape(os.path.basename(path))
                try:
                    sz = os.path.getsize(path)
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
            page = _MOBILE_HTML.replace("__FILES_HTML__", files_html).replace("__TOKEN__", token)
            return page

        @app.get("/dl/<int:idx>")
        def download(idx: int):
            if request.args.get("t") != token:
                abort(403)
            files = [p for p in self._get_files() if os.path.isfile(p)]
            if idx < 0 or idx >= len(files):
                abort(404)
            return send_file(files[idx], as_attachment=True)

        @app.post("/upload")
        def upload():
            if request.args.get("t") != token:
                abort(403)
            uploaded = request.files.getlist("files")
            saved = []
            for f in uploaded:
                if not f.filename:
                    continue
                safe = secure_filename(f.filename) or f"upload_{secrets.token_hex(3)}"
                target = shelf_dir / safe
                stem, ext = target.stem, target.suffix
                counter = 1
                while target.exists():
                    target = shelf_dir / f"{stem}_{counter}{ext}"
                    counter += 1
                f.save(str(target))
                saved.append(str(target))
                self._on_file_uploaded(str(target))
            return jsonify({"saved": saved})

        class _QuietHandler(WSGIRequestHandler):
            def log_message(self, format, *args):
                return

        self._server = make_server(
            "0.0.0.0", 0, app, threaded=True, request_handler=_QuietHandler
        )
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
            except Exception:
                pass
            self._server = None
        self.port = None
        self.url = ""
