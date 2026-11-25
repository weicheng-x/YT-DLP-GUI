"""Subprocess execution, termination, and tool probing utilities."""

from __future__ import annotations

import logging
import os
import subprocess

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
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags(),
                timeout=SUBPROCESS_TIMEOUT_SECS,
                check=False,
            )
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


def query_tool_version(exe_path: str, version_arg: str = "--version") -> str:
    """Query the first line of --version output from a CLI binary."""
    if not exe_path:
        return ""
    try:
        proc = subprocess.run(
            [exe_path, version_arg],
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
        return lines[0] if lines else ""
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("Version probe failed for %s: %s", exe_path, exc)
        return ""
