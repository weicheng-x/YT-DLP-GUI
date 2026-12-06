"""Native Firefox Private Window stream sniffer with loopback HTTP bridge."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from PySide6.QtCore import QThread, Signal

from app.constants import (
    SNIFF_BRIDGE_HOST,
    SNIFF_BRIDGE_PORT,
    SNIFF_MAX_PAYLOAD_BYTES,
    SNIFF_TIMEOUT_SECS,
)
from app.core.stream_matcher import parse_captured_stream_payload
from app.models import CapturedStream

logger = logging.getLogger(__name__)


def find_firefox_executable() -> str:
    """Locate the native Mozilla Firefox executable on PATH or standard install locations."""
    for name in ("firefox.exe", "firefox") if sys.platform == "win32" else ("firefox",):
        found = shutil.which(name)
        if found:
            return found

    candidates: list[Path] = []
    if sys.platform == "win32":
        for env_var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            root = os.environ.get(env_var, "").strip()
            if root:
                candidates.append(Path(root) / "Mozilla Firefox" / "firefox.exe")
    elif sys.platform == "darwin":
        candidates.append(Path("/Applications/Firefox.app/Contents/MacOS/firefox"))

    for path in candidates:
        if path.is_file():
            return str(path)
    return ""


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class StreamCaptureServer:
    """Loopback-only HTTP server receiving captured stream payloads from Firefox."""

    def __init__(
        self,
        target_url: str,
        host: str = SNIFF_BRIDGE_HOST,
        port: int = SNIFF_BRIDGE_PORT,
    ) -> None:
        self.target_url = target_url
        self.host = host
        self.port = port
        self._lock = threading.Lock()
        self.captured_event = threading.Event()
        self.captured_stream: CapturedStream | None = None
        self._httpd: _ReusableThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def bound_port(self) -> int:
        if self._httpd is None:
            return self.port
        return int(self._httpd.server_address[1])

    def start(self) -> None:
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                logger.debug("SniffBridge: " + format, *args)

            def _send_json(self, status: int, body: dict[str, Any]) -> None:
                raw = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(raw)

            def do_OPTIONS(self) -> None:
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.end_headers()

            def do_GET(self) -> None:
                if self.path.rstrip("/") == "/status":
                    self._send_json(
                        200,
                        {"listening": True, "target_url": parent.target_url},
                    )
                else:
                    self._send_json(404, {"ok": False})

            def do_POST(self) -> None:
                if self.path.rstrip("/") != "/capture":
                    self._send_json(404, {"ok": False, "close_tab": False})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    self._send_json(400, {"ok": False, "close_tab": False})
                    return
                if length <= 0 or length > SNIFF_MAX_PAYLOAD_BYTES:
                    self._send_json(400, {"ok": False, "close_tab": False})
                    return
                raw = self.rfile.read(length)
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    self._send_json(400, {"ok": False, "close_tab": False})
                    return
                stream = parse_captured_stream_payload(payload, fallback_page_url=parent.target_url)
                if stream is None:
                    self._send_json(400, {"ok": False, "close_tab": False})
                    return
                with parent._lock:
                    if parent.captured_stream is not None:
                        self._send_json(200, {"ok": False, "close_tab": False})
                        return
                    parent.captured_stream = stream
                    parent.captured_event.set()
                self._send_json(200, {"ok": True, "close_tab": True})

        self._httpd = _ReusableThreadingHTTPServer((self.host, self.port), _Handler)
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            kwargs={"poll_interval": 0.2},
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except OSError as exc:
                logger.debug("Ignoring sniff bridge close error: %s", exc)
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None


class NativeFirefoxSniffWorker(QThread):
    """Launches native Firefox in Private mode and waits for the companion extension."""

    status_changed = Signal(str)
    stream_captured = Signal(object)  # CapturedStream
    timed_out = Signal(int)  # timeout_secs
    failed = Signal(str)
    cancelled = Signal()
    log_line = Signal(str)

    def __init__(
        self,
        url: str,
        timeout_secs: int = SNIFF_TIMEOUT_SECS,
        port: int = SNIFF_BRIDGE_PORT,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.url = url
        self.timeout_secs = timeout_secs
        self.port = port
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        firefox_exe = find_firefox_executable()
        if not firefox_exe:
            msg = (
                "Mozilla Firefox was not found. Please install Firefox and load the "
                "companion extension from the 'extension/' folder."
            )
            self.log_line.emit(f"Stream Sniffer error: {msg}")
            self.failed.emit(msg)
            return

        server = StreamCaptureServer(self.url, port=self.port)
        try:
            server.start()
        except OSError as exc:
            msg = f"Could not start local sniff listener on {SNIFF_BRIDGE_HOST}:{self.port}: {exc}"
            self.log_line.emit(f"Stream Sniffer error: {msg}")
            self.failed.emit(msg)
            return

        self.log_line.emit(
            f"Stream Sniffer: listening on http://{SNIFF_BRIDGE_HOST}:{server.bound_port} "
            f"(timeout {self.timeout_secs}s)"
        )
        self.status_changed.emit("Opening Firefox Private Window...")

        try:
            subprocess.Popen([firefox_exe, "-private-window", self.url])
            self.log_line.emit(f"Stream Sniffer: launched {firefox_exe} -private-window {self.url}")
            self.status_changed.emit("Listening for stream (click Play in Firefox)...")

            deadline = time.monotonic() + self.timeout_secs
            while not self._cancelled and not server.captured_event.is_set():
                if time.monotonic() >= deadline:
                    break
                server.captured_event.wait(timeout=0.2)
        except OSError as exc:
            msg = f"Failed to launch Firefox: {exc}"
            self.log_line.emit(f"Stream Sniffer error: {msg}")
            self.failed.emit(msg)
            return
        finally:
            server.stop()

        if server.captured_stream is not None:
            self.log_line.emit(f"Stream Sniffer matched: {server.captured_stream.stream_url}")
            self.stream_captured.emit(server.captured_stream)
        elif self._cancelled:
            self.log_line.emit("Stream Sniffer cancelled.")
            self.cancelled.emit()
        else:
            self.log_line.emit(
                f"Stream Sniffer timed out after {self.timeout_secs}s with no stream detected."
            )
            self.timed_out.emit(self.timeout_secs)
