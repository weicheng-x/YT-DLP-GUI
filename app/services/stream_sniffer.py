"""Firefox launch and progress adapter. HTTP and session policy live in capture.py."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal

from app.constants import SNIFF_TIMEOUT_SECS
from app.services.capture import CaptureSession, StreamCaptureServer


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


class NativeFirefoxSniffWorker(QThread):
    status_changed = Signal(str)
    candidates = Signal(object)
    stream_captured = Signal(object)
    failed = Signal(str)

    def __init__(
        self, url: str, timeout_secs: int = SNIFF_TIMEOUT_SECS, parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self.session = CaptureSession(url, timeout_secs)
        self._stop = threading.Event()
        self._completed = False

    def cancel(self) -> None:
        self._stop.set()
        self.session.finish()

    def accept(self, close_tab: bool) -> None:
        self._completed = True
        self.session.finish(close_tab=close_tab)

    def run(self) -> None:
        firefox = find_firefox_executable()
        if not firefox:
            self.failed.emit(
                "Firefox was not found. Install Firefox and load the companion in Settings → Firefox."
            )
            return
        server = StreamCaptureServer(self.session)
        try:
            if self._stop.is_set():
                return
            server.start()
            if self._stop.is_set():
                return
            self.status_changed.emit("Connecting to Firefox…")
            subprocess.Popen([firefox, "-private-window", server.invitation])
            last_status = ""
            seen = 0
            delivered = False
            while not self._stop.is_set():
                state = self.session.snapshot()
                if state.ended:
                    if state.error and not self._completed:
                        self.failed.emit(state.error)
                    return
                if state.stream and not delivered:
                    delivered = True
                    self.stream_captured.emit(state.stream)
                if state.connected and state.chosen is None:
                    count = len(state.candidates)
                    status = (
                        "Play the video in the private Firefox tab"
                        if not count
                        else (
                            "Checking streams…"
                            if count == 1 and seen == 0
                            else "Choose the stream to analyze"
                        )
                    )
                    status += f"  ·  {state.remaining}s"
                    if status != last_status:
                        self.status_changed.emit(status)
                        last_status = status
                    if count and time.monotonic() - state.changed_at >= 0.8 and count != seen:
                        first = state.candidates[0]
                        if count == 1 and first.hint != "preview":
                            # Wait longer for a lone MP4 so a short preview does not win.
                            if first.kind != "MP4" or time.monotonic() - state.changed_at >= 2:
                                self.session.choose(first.number)
                        else:
                            seen = count
                            self.candidates.emit(state.candidates)
                self._stop.wait(0.1)
        except OSError:
            self.failed.emit(
                "Could not open Firefox or the local connection. Check Firefox setup in Settings."
            )
        finally:
            server.stop()
