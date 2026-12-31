"""Release archives must never collect personal configuration, logs or downloads."""

import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from app import __version__
from tools import build_release as build


def test_setup_guides_point_to_the_current_release():
    desktop = (build.ROOT / "README.md").read_text(encoding="utf-8")
    companion = (build.ROOT / "extension" / "README.md").read_text(encoding="utf-8")
    assert f"/releases/download/v{__version__}/{build.WINDOWS}" in desktop
    assert f"/releases/tag/v{__version__}" in desktop
    assert f"dist/v{__version__}/" in desktop
    assert f"YT-DLP-GUI v{__version__}" in companion


def test_packages_are_allowlisted_and_rebuild_preserves_settings(tmp_path: Path):
    staging = tmp_path / "staging"
    staging.mkdir()
    (staging / build.EXE).write_bytes(b"sample executable")
    (staging / "config.json").write_text("private settings")
    (staging / "download.mp4").touch()
    target = tmp_path / "distribution"
    target.mkdir()
    personal = target / "config.json"
    personal.write_text("keep this")
    build.package(staging)
    build.install_build(staging, target)
    assert personal.read_text() == "keep this"
    with ZipFile(target / build.WINDOWS) as app, ZipFile(target / build.EXTENSION) as addon:
        assert set(addon.namelist()) == set(build.COMPANION)
        expected = {"extension/" + name for name in build.COMPANION}
        assert set(app.namelist()) == expected | set(build.DOCS) | {build.EXE}
        assert json.loads(addon.read("manifest.json"))["version"] == __version__
        assert app.read(build.EXE) == (target / build.EXE).read_bytes()
        for name in build.COMPANION:
            assert addon.read(name) == app.read("extension/" + name)
    lines = (target / "SHA256SUMS").read_text().splitlines()
    assert len(lines) == 3
    for line in lines:
        digest, name = line.split()
        assert hashlib.sha256((target / name).read_bytes()).hexdigest() == digest


def test_mismatched_companion_stops_the_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(build, "__version__", "0.0.0")
    with pytest.raises(ValueError, match="must match"):
        build.package(tmp_path)
    assert not list(tmp_path.iterdir())
