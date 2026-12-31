"""Environment checks for Firefox cookie access and curl_cffi TLS impersonation."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

from app.constants import SUBPROCESS_TIMEOUT_SECS
from app.models import FirefoxEnvStatus
from app.services.process_utils import creation_flags

logger = logging.getLogger(__name__)


def check_firefox_impersonate_support(ytdlp_exe: str) -> bool:
    """Check the selected yt-dlp installation, which has its own dependencies."""
    if not ytdlp_exe:
        return False
    try:
        proc = subprocess.run(
            [ytdlp_exe, "--ignore-config", "--list-impersonate-targets"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=SUBPROCESS_TIMEOUT_SECS,
            creationflags=creation_flags(),
            check=False,
        )
        if proc.returncode:
            return False
        for line in proc.stdout.lower().splitlines():
            if (
                line.lstrip().startswith("firefox")
                and "curl_cffi" in line
                and "unavailable" not in line
            ):
                return True
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("Failed to query impersonate targets: %s", exc)
    return False


def find_firefox_profiles() -> list[Path]:
    """Locate Firefox profile directories containing cookies.sqlite."""
    roots: list[Path] = []
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        roots.append(Path(appdata) / "Mozilla" / "Firefox" / "Profiles")
    elif sys.platform == "darwin":
        roots.append(Path.home() / "Library" / "Application Support" / "Firefox" / "Profiles")
    else:
        roots.append(Path.home() / ".mozilla" / "firefox")

    profiles: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for child in root.iterdir():
            if child.is_dir() and (child / "cookies.sqlite").is_file():
                profiles.append(child)
    profiles.sort(key=lambda p: (0 if "default-release" in p.name.lower() else 1, p.name))
    return profiles


def _firefox_process_running() -> bool:
    if sys.platform != "win32":
        return False
    try:
        proc = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq firefox.exe", "/NH"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=SUBPROCESS_TIMEOUT_SECS,
            creationflags=creation_flags(),
            check=False,
        )
        return "firefox.exe" in (proc.stdout or "").lower()
    except (OSError, subprocess.SubprocessError):
        return False


def is_firefox_db_locked(profiles: list[Path]) -> bool:
    """Check non-destructively whether Firefox is currently locking cookies.sqlite."""
    if not profiles:
        return False
    if sys.platform == "win32":
        for profile in profiles:
            lock_file = profile / "parent.lock"
            if lock_file.exists():
                try:
                    fd = os.open(str(lock_file), os.O_RDWR)
                    os.close(fd)
                except PermissionError:
                    return True
                except OSError:
                    continue
        if _firefox_process_running():
            return any((p / "cookies.sqlite-wal").exists() for p in profiles)
        return False

    return any(
        (p / "lock").is_symlink()
        or ((p / ".parentlock").exists() and (p / "cookies.sqlite-wal").exists())
        for p in profiles
    )


def probe_firefox_env(ytdlp_exe: str) -> FirefoxEnvStatus:
    """Inspect yt-dlp impersonation support and Firefox cookie lock state."""
    impersonate_ready = check_firefox_impersonate_support(ytdlp_exe)
    profiles = find_firefox_profiles()
    profile_found = bool(profiles)
    db_locked = is_firefox_db_locked(profiles)

    warnings: list[str] = []
    if not ytdlp_exe:
        warnings.append("Select or install yt-dlp in Settings → Tools to check Firefox support.")
    elif not impersonate_ready:
        warnings.append("The selected yt-dlp does not report Firefox support through curl_cffi.")
    if not profile_found:
        warnings.append("No Firefox profile with cookies.sqlite was found.")
    elif db_locked:
        warnings.append(
            "Firefox is currently running and may lock cookies.sqlite — close Firefox if cookie reading fails."
        )

    detail = (
        " ".join(warnings)
        if warnings
        else "Ready — yt-dlp supports Firefox impersonation and the cookie database is available."
    )
    return FirefoxEnvStatus(
        impersonate_ready=impersonate_ready,
        firefox_profile_found=profile_found,
        firefox_db_locked=db_locked,
        detail=detail,
    )
