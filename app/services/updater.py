"""Install the official stable release into the app-managed directory only."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from app.services.process_utils import ProcessControl

_API = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
_RELEASES = "https://github.com/yt-dlp/yt-dlp/releases/download/"
_MAX_SIZE = 150 * 1024 * 1024


def _open(url: str):
    return urlopen(Request(url, headers={"User-Agent": "yt-dlp-gui updater"}), timeout=15)


def install_release(directory: Path, control: ProcessControl) -> tuple[Path, str]:
    """Check GitHub's asset digest before executing or replacing anything."""
    control.check()
    with _open(_API) as response:
        data = json.loads(response.read(2 * 1024 * 1024))
    name = "yt-dlp.exe" if os.name == "nt" else "yt-dlp"
    tag = data.get("tag_name", "")
    if not re.fullmatch(r"\d{4}\.\d{2}\.\d{2}(?:\.\d+)?", tag):
        raise ValueError("Invalid release version.")
    asset: dict = next((a for a in data.get("assets", []) if a["name"] == name), {})
    url = f"{_RELEASES}{tag}/{name}"
    digest = asset.get("digest") or ""
    if asset.get("browser_download_url") != url or not re.fullmatch("sha256:[0-9a-f]{64}", digest):
        raise ValueError(
            "The release has no verifiable download. Your current installation is unchanged."
        )
    size = int(asset["size"])
    if not 0 < size <= _MAX_SIZE:
        raise ValueError("Unexpected release size.")
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / name
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        candidate = Path(tmp) / name
        h = hashlib.sha256()
        control.check()
        with _open(url) as response, candidate.open("xb") as out:
            if urlparse(response.geturl()).scheme != "https":
                raise ValueError("Unexpected download redirect.")
            while chunk := response.read(128 * 1024):
                control.check()
                if out.write(chunk) != len(chunk) or out.tell() > size:
                    raise ValueError("Unexpected update length.")
                h.update(chunk)
        if candidate.stat().st_size != size or digest != "sha256:" + h.hexdigest():
            raise ValueError("Download did not match the release checksum. Update cancelled.")
        if os.name != "nt":
            candidate.chmod(0o755)
        version = control.run([str(candidate), "--ignore-config", "--version"], timeout=25).strip()
        if version != tag:
            raise ValueError("The downloaded tool did not report the expected version.")
        control.check()
        candidate.replace(dest)
    return dest, tag
