"""Build and test the Windows executable, then package an explicit set of release files."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from app import __version__

ROOT = Path(__file__).resolve().parents[1]
EXE = "yt-dlp-gui.exe"
EXTENSION = "yt-dlp-gui-firefox-extension.zip"
WINDOWS = "yt-dlp-gui-windows-x64.zip"
COMPANION = ("manifest.json", "background.js", "popup.html", "popup.js", "README.md")
DOCS = ("README.md", "LICENSE")


def archive(destination: Path, root: Path, names: list[str]) -> None:
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zipped:
        for name in names:
            zipped.write(root / name, name)
    with zipfile.ZipFile(destination, "r") as zipped:
        if zipped.namelist() != names or zipped.testzip() is not None:
            raise RuntimeError(f"Could not verify {destination.name}")


def checksum(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def package(stage: Path) -> None:
    """Use only project assets. Never add an entire potentially user-writable folder to a ZIP."""
    manifest = json.loads((ROOT / "extension" / "manifest.json").read_text(encoding="utf-8"))
    if manifest["version"] != __version__:
        raise ValueError("The Firefox companion version must match the desktop app.")
    folder = stage / "extension"
    folder.mkdir()
    for name in COMPANION:
        shutil.copyfile(ROOT / "extension" / name, folder / name)
    for name in DOCS:
        shutil.copyfile(ROOT / name, stage / name)
    archive(stage / EXTENSION, folder, list(COMPANION))
    archive(stage / WINDOWS, stage, [EXE, *DOCS, *("extension/" + name for name in COMPANION)])
    (stage / "SHA256SUMS").write_text(
        "".join(f"{checksum(stage / name)}  {name}\n" for name in [EXE, EXTENSION, WINDOWS]),
        encoding="ascii",
        newline="\n",
    )


def install_build(stage: Path, destination: Path) -> None:
    # Replace only the release files owned by the build. Rebuilding beside a portable
    # installation leaves its config, yt-dlp, FFmpeg, and any other files untouched.
    (destination / "extension").mkdir(parents=True, exist_ok=True)
    for name in [
        *(f"extension/{name}" for name in COMPANION),
        *DOCS,
        EXTENSION,
        WINDOWS,
        EXE,
        "SHA256SUMS",
    ]:
        (stage / name).replace(destination / name)


def build() -> None:
    if os.name != "nt" or platform.machine().lower() not in ("amd64", "x86_64") or sys.maxsize < 2**32:
        raise SystemExit("Build on 64-bit Windows with a 64-bit Python interpreter.")
    builds = ROOT / "build"
    builds.mkdir(exist_ok=True)
    output = ROOT / "dist" / ("v" + __version__)
    with tempfile.TemporaryDirectory(dir=builds, prefix="yt-gui-") as scratch:
        stage = Path(scratch) / "release"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "PyInstaller",
                "--noconfirm",
                "--workpath",
                str(Path(scratch) / "work"),
                "--distpath",
                str(stage),
                str(ROOT / "yt-dlp-gui.spec"),
            ],
            check=True,
            cwd=ROOT,
        )
        package(stage)
        subprocess.run([str(stage / EXE), "--smoke-test"], cwd=stage, check=True, timeout=75)
        install_build(stage, output)
    print(f"Verified v{__version__} in {output}")
    print((output / "SHA256SUMS").read_text(encoding="ascii"))


if __name__ == "__main__":
    build()
