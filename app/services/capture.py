"""Short-lived Firefox rendezvous. No public status, source or credential endpoints."""

from __future__ import annotations

import hmac
import json
import re
import secrets
import socket
import tempfile
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from app.constants import SNIFF_MAX_PAYLOAD_BYTES, SNIFF_TIMEOUT_SECS
from app.core.stream_matcher import is_stream_response
from app.core.validation import redact_text, validate_url
from app.models import CapturedStream

PROTOCOL = 2
MAX_AGE = 300
MAX_CHOICES = 24
_SETUP = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<meta name="referrer" content="no-referrer"><title>Connect Firefox · yt-dlp GUI</title>
<style>body{font:17px/1.6 system-ui;background:#16191e;color:#e8eff5;margin:10vh auto;
max-width:36em;padding:28px}h1{color:#62debf;font-size:27px}code{color:#94ddff}</style>
<h1>Connecting to Sniff Stream…</h1>
<p>When the Firefox companion is ready, your video page will open in this private tab. Press Play there.</p>
<h2>Still here?</h2><ol><li>In a regular Firefox window, open <code>about:debugging#/runtime/this-firefox</code>.</li>
<li>Choose <b>Load Temporary Add-on</b> and select <b>manifest.json</b> in the companion folder.
You can open this folder in the app under Settings → Firefox.</li>
<li>In <code>about:addons</code>, allow the companion to run in private windows.</li>
<li>Go back to the app and press <b>Sniff Stream</b> again.</li></ol>
<p>Firefox removes temporary add-ons on restart. Close this tab if you stop capture.</p></html>"""


@dataclass(frozen=True)
class Candidate:
    number: int
    host: str
    kind: str
    size: int | None
    hint: str

    @property
    def priority(self) -> int:
        if self.hint == "preview":
            return 0
        return 3 if self.hint == "master" else 1 if self.kind == "MP4" else 2


@dataclass(frozen=True)
class CaptureState:
    connected: bool
    remaining: int
    candidates: tuple[Candidate, ...]
    stream: CapturedStream | None
    error: str
    ended: bool
    chosen: int | None
    changed_at: float


class CaptureSession:
    """A one-use invitation, then a distinct session token tied to one private tab."""

    def __init__(self, page: str, timeout: int = SNIFF_TIMEOUT_SECS):
        self.page = validate_url(page)
        self.timeout = timeout
        self.invite = secrets.token_urlsafe(32)
        self._key = secrets.token_urlsafe(32)
        self._lock = threading.Lock()
        self._tab: int | None = None
        self._start = time.monotonic()
        self._deadline = self._start + 30
        self._last = self._start
        self._changed = self._start
        self._choices: dict[int, Candidate] = {}
        self._selection: int | None = None
        self._stream: CapturedStream | None = None
        self._error = ""
        self._command = ""
        self._ended = False

    def _expire(self) -> None:
        now = time.monotonic()
        if self._ended:
            return
        if now >= self._deadline:
            if self._tab is None:
                self._error = (
                    "Firefox did not connect. Reload the companion and allow it in private windows."
                )
            elif not self._command:
                self._error = "Capture timed out. Check playback in Firefox and try again."
            self._ended = True
        elif self._tab is not None and now - self._last > 8:
            self._error = "The Firefox companion disconnected. Reconnect to try again."
            self._ended = True

    def snapshot(self) -> CaptureState:
        with self._lock:
            self._expire()
            return CaptureState(
                self._tab is not None,
                max(0, int(self._deadline - time.monotonic() + 0.99)),
                tuple(sorted(self._choices.values(), key=lambda c: -c.priority)),
                self._stream,
                self._error,
                self._ended,
                self._selection,
                self._changed,
            )

    def extend(self) -> None:
        with self._lock:
            self._expire()
            if self._tab is not None and not self._ended and not self._command:
                self._deadline = min(self._start + MAX_AGE, self._deadline + 60)

    def choose(self, index: int) -> None:
        with self._lock:
            if self._selection is None and index in self._choices and not self._ended:
                self._selection = index
                self._deadline = min(self._start + MAX_AGE, time.monotonic() + 12)

    def finish(self, *, close_tab: bool = False) -> None:
        with self._lock:
            if self._ended:
                return
            self._command = "close" if close_tab and self._stream else "stop"
            if self._tab is None or self._command == "stop":
                self._ended = True
            else:
                self._deadline = time.monotonic() + 2.5

    def clear(self) -> None:
        with self._lock:
            self._ended = True
            self.invite = self._key = self.page = ""
            self._choices.clear()
            self._stream = None

    def dispatch(self, token: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        with self._lock:
            self._expire()
            if self._ended:
                return 410, {}
            secret = self.invite if self._tab is None else self._key
            if not token or not token.isascii() or not hmac.compare_digest(secret, token):
                return 403, {}
            verb = body.get("action")
            tab = body.get("tab")
            if type(tab) is not int or tab < 0:
                return 400, {}
            if self._tab is None:
                if verb != "connect" or set(body) != {"action", "protocol", "tab", "private"}:
                    return 400, {}
                if body["protocol"] != PROTOCOL or body["private"] is not True:
                    self._error = (
                        "Load the matching Firefox companion from Settings → Firefox."
                        if body["protocol"] != PROTOCOL
                        else "Allow the companion in Firefox private windows."
                    )
                    self._ended = True
                    return 409, {}
                self._tab = tab
                self.invite = ""
                self._last = self._start = time.monotonic()
                self._deadline = self._last + self.timeout
                return 200, {"key": self._key, "page": self.page, "protocol": PROTOCOL}
            if self._tab != tab:
                return 403, {}
            if verb == "stop" and set(body) == {"action", "tab"}:
                self._ended = True
                self._error = (
                    "Capture stopped in Firefox. The tab was closed, stopped or navigated away."
                )
                return 200, {}
            if verb == "poll" and set(body) == {"action", "tab"}:
                self._last = time.monotonic()
                if self._command:
                    self._ended = True
                    return 200, {"action": self._command}
                if self._stream is not None:
                    return 200, {"action": "wait"}
                if self._selection is not None:
                    return 200, {"action": "choose", "number": self._selection}
                return 200, {"action": "listen"}
            if verb == "offer" and self._selection is None and not self._command:
                return self._offer(body)
            if (
                verb == "deliver"
                and self._selection is not None
                and not self._stream
                and not self._command
            ):
                return self._deliver(body)
            return 409, {}

    def _offer(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        if set(body) != {"action", "tab", "number", "host", "kind", "size", "hint"}:
            return 400, {}
        n, host, kind, size, hint = (body[k] for k in ("number", "host", "kind", "size", "hint"))
        if (
            type(n) is not int
            or not 0 <= n < MAX_CHOICES
            or n in self._choices
            or not isinstance(host, str)
            or not re.fullmatch(r"[\w.\-:]{1,255}", host, re.ASCII)
            or kind not in ("HLS", "DASH", "MP4")
            or hint not in ("preview", "master", "")
            or size is not None
            and (type(size) is not int or not 0 <= size < 2**60)
        ):
            return 400, {}
        self._choices[n] = Candidate(n, host, kind, size, hint)
        self._last = self._changed = time.monotonic()
        self._deadline = min(self._start + MAX_AGE, max(self._deadline, self._last + 30))
        return 200, {}

    def _deliver(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        if (
            set(body) != {"action", "tab", "number", "url", "type", "title"}
            or type(body["number"]) is not int
            or body["number"] != self._selection
            or not all(isinstance(body[k], str) for k in ("url", "type", "title"))
        ):
            return 400, {}
        choice = self._choices[body["number"]]
        media = validate_url(body["url"])
        mime = body["type"]
        if (
            urlsplit(media).hostname != choice.host
            or len(mime) > 128
            or len(body["title"]) > 400
            or not is_stream_response(media, mime, choice.size)
        ):
            return 400, {}
        src = urlsplit(self.page)
        referer = urlunsplit((src.scheme, src.netloc, src.path, "", ""))
        self._stream = CapturedStream(
            media, self.page, redact_text(body["title"]), referer=referer, content_type=mime
        )
        self._last = time.monotonic()
        self._deadline = min(self._last + 130, self._start + MAX_AGE)
        return 200, {}


class _Listener(HTTPServer):
    allow_reuse_address = False

    def handle_error(
        self, request: socket.socket | tuple[bytes, socket.socket], client_address: Any
    ) -> None:
        # Discard malformed/aborted requests without logging any user data.
        pass


class StreamCaptureServer:
    def __init__(self, session: CaptureSession):
        self.session = session
        self._httpd: _Listener | None = None
        self._thread: threading.Thread | None = None
        self._temp: tempfile.TemporaryDirectory[str] | None = None
        self.invitation = ""

    @property
    def bound_port(self) -> int:
        return self._httpd.server_port if self._httpd else 0

    def start(self) -> None:
        owner = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 1.25

            def log_message(self, format: str, *args: Any) -> None:
                pass

            def _send(self, status: int, response: dict[str, Any]) -> None:
                body = json.dumps(response).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self) -> None:
                origin = self.headers.get("Origin", "")
                if (
                    self.path != "/v2"
                    or self.headers.get("Host") != f"127.0.0.1:{owner.bound_port}"
                    or origin
                    and not origin.startswith("moz-extension://")
                ):
                    self._send(403, {})
                    return
                length = self.headers.get("Content-Length", "")
                if (
                    self.headers.get_content_type() != "application/json"
                    or self.headers.get("Transfer-Encoding")
                    or not re.fullmatch("[0-9]{1,6}", length)
                    or not 0 < int(length) <= SNIFF_MAX_PAYLOAD_BYTES
                ):
                    self._send(400, {})
                    return
                try:
                    data = json.loads(self.rfile.read(int(length)))
                    if not isinstance(data, dict):
                        raise TypeError
                    status, response = owner.session.dispatch(
                        self.headers.get("X-YTDLP-Session", ""), data
                    )
                except (ValueError, TypeError, RecursionError):
                    status, response = 400, {}
                self._send(status, response)

        self._httpd = _Listener(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, args=(0.08,), daemon=True)
        self._thread.start()
        # Only an app-created local file can initiate pairing. Its document contains
        # no URL, key or remote resources. The fragment never travels over HTTP.
        self._temp = tempfile.TemporaryDirectory(prefix="yt-dlp-gui-pair-")
        page = Path(self._temp.name) / "connect-firefox.html"
        page.write_text(_SETUP, encoding="utf8")
        self.invitation = f"{page.as_uri()}#v2.{self.bound_port}.{self.session.invite}"

    def stop(self) -> None:
        self.session.clear()
        self.invitation = ""
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None
        if self._temp:
            self._temp.cleanup()
            self._temp = None
