"""Subprocess execution, termination, and tool probing utilities."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

from app.constants import SUBPROCESS_TIMEOUT_SECS

logger = logging.getLogger(__name__)


def creation_flags() -> int:
    """Return Windows CREATE_NO_WINDOW flag to suppress child console popups."""
    if os.name == "nt":
        return subprocess.CREATE_NO_WINDOW
    return 0


def subprocess_env() -> dict[str, str]:
    """Build UTF-8 normalized environment variables for yt-dlp subprocesses."""
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def kill_process_tree(proc: subprocess.Popen[str] | None) -> None:
    """Terminate a subprocess and any child processes (ffmpeg/aria2c) cleanly."""
    if proc is None or proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            result = subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags(),
                timeout=SUBPROCESS_TIMEOUT_SECS,
                check=False,
            )
            if result.returncode == 0 or proc.poll() is not None:
                return
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("Process tree termination fallback for PID %s: %s", proc.pid, exc)
        try:
            proc.kill()
        except OSError:
            pass


def query_tool_version(exe_path: str, version_arg: str = "--version", *, name: str = "") -> str:
    """Query the first line of --version output from a CLI binary."""
    if not exe_path:
        return ""
    try:
        proc = subprocess.run(
            [exe_path, "--ignore-config", version_arg] if name == "ytdlp" else [exe_path, version_arg],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=SUBPROCESS_TIMEOUT_SECS,
            creationflags=creation_flags(),
            check=False,
        )
        lines = (proc.stdout or "").strip().splitlines()
        if proc.returncode or not lines:
            return ""
        expected = {
            "ytdlp": r"^\d{4}\.\d{1,2}\.\d{1,2}",
            "ffmpeg": "^ffmpeg version",
            "ffprobe": "^ffprobe version",
            "aria2c": "^aria2(c)? version",
        }
        return lines[0] if re.match(expected.get(name, ""), lines[0], re.IGNORECASE) else ""
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("Version probe failed for %s: %s", exe_path, exc)
        return ""


class Cancelled(Exception):
    """Cancellation is a state, independent of any subprocess error text."""


class ProcessControl:
    """One attempt owns one process at a time. Never wait for taskkill on the UI thread."""

    def __init__(self) -> None:
        self.stopped = threading.Event()
        self._lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None

    def check(self) -> None:
        if self.stopped.is_set():
            raise Cancelled

    def cancel(self) -> None:
        if self.stopped.is_set():
            return
        self.stopped.set()
        with self._lock:
            proc = self._process
        if proc is not None:
            threading.Thread(target=kill_process_tree, args=(proc,), daemon=True).start()

    def run(
        self,
        args: list[str],
        *,
        cwd: Path | None = None,
        timeout: float | None = None,
        on_line: Callable[[str], None] | None = None,
        private_link: bool = False,
    ) -> str:
        self.check()
        payload = None
        if private_link:
            if len(args) < 3 or args[-2] != "--" or any(c in args[-1] for c in "\r\n"):
                raise ValueError("Invalid private link.")
            # Avoid exposing a signed browser URL in the yt-dlp process command line.
            payload = args[-1] + "\n"
            args = [*args[:-2], "--batch-file", "-"]
        proc = subprocess.Popen(
            args,
            stdin=subprocess.PIPE if payload else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if on_line else subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creation_flags(),
            env=subprocess_env(),
            cwd=cwd,
            bufsize=1,
        )
        with self._lock:
            self._process = proc
        try:
            self.check()
            if on_line:
                assert proc.stdout is not None
                if payload and proc.stdin:
                    try:
                        proc.stdin.write(payload)
                    finally:
                        proc.stdin.close()
                last = ""
                for raw in proc.stdout:
                    self.check()
                    line = raw.strip()
                    if line:
                        on_line(line)
                        if line.startswith("ERROR:") or not last.startswith("ERROR:"):
                            last = line
                proc.wait()
                stdout, stderr = "", last
            else:
                stdout, stderr = proc.communicate(input=payload, timeout=timeout)
            self.check()
            if proc.returncode:
                lines = (stderr or stdout or "").strip().splitlines()
                raise RuntimeError(
                    lines[-1][:800]
                    if lines
                    else f"{Path(args[0]).name} exited with code {proc.returncode}."
                )
            return stdout
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"{Path(args[0]).name} timed out. Try again.") from None
        finally:
            if proc.poll() is None:
                kill_process_tree(proc)
                proc.wait()
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe:
                    pipe.close()
            with self._lock:
                self._process = None


def burn_supported(ffmpeg: str, control: ProcessControl) -> bool:
    """The subtitles filter depends on libass. Some FFmpeg distributions omit it."""
    listing = control.run([ffmpeg, "-hide_banner", "-filters"], timeout=10)
    return bool(re.search(r"(?m)^\s*\S+\s+subtitles\s+V->V\b", listing))
