"""Exercise release verification and cancellation without network access."""

import hashlib
import io
import json
import os
from unittest.mock import Mock

import pytest

from app.services import updater
from app.services.process_utils import Cancelled, ProcessControl

NAME = "yt-dlp.exe" if os.name == "nt" else "yt-dlp"
VERSION = "2026.10.26"
CONTENT = b"test binary, never executed"


class Download(io.BytesIO):
    def geturl(self):
        return "https://release-assets.githubusercontent.com/test"


@pytest.fixture()
def release(tmp_path, monkeypatch):
    path = tmp_path / NAME
    path.write_bytes(b"existing")
    control = ProcessControl()

    def verify(args, *, timeout):
        assert args[1:] == ["--ignore-config", "--version"]
        assert path.read_bytes() == b"existing"
        return VERSION

    monkeypatch.setattr(control, "run", Mock(side_effect=verify))
    url = f"{updater._RELEASES}{VERSION}/{NAME}"
    asset = {
        "name": NAME,
        "browser_download_url": url,
        "size": len(CONTENT),
        "digest": "sha256:" + hashlib.sha256(CONTENT).hexdigest(),
    }

    def open_url(request):
        if request == updater._API:
            return io.BytesIO(json.dumps({"tag_name": VERSION, "assets": [asset]}).encode())
        assert request == url
        return Download(CONTENT)

    monkeypatch.setattr(updater, "_open", open_url)
    return path, asset, control


def test_install_only_after_verification(release):
    path, _, control = release
    assert updater.install_release(path.parent, control) == (path, VERSION)
    assert path.read_bytes() == CONTENT
    assert list(path.parent.iterdir()) == [path]
    control.run.assert_called_once()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("size", len(CONTENT) + 1),
        ("size", len(CONTENT) - 1),
        ("size", 0),
        ("digest", None),
        ("digest", "sha256:" + "0" * 64),
        ("browser_download_url", "https://example.org/yt-dlp"),
        ("name", "different-tool"),
    ],
)
def test_unverified_candidate_never_runs_or_replaces(release, field, value):
    path, asset, control = release
    asset[field] = value
    with pytest.raises(ValueError):
        updater.install_release(path.parent, control)
    control.run.assert_not_called()
    assert path.read_bytes() == b"existing" and list(path.parent.iterdir()) == [path]


def test_mismatched_version_keeps_installed_binary(release):
    path, _, control = release
    control.run.side_effect = None
    control.run.return_value = "2000.01.01"
    with pytest.raises(ValueError, match="expected version"):
        updater.install_release(path.parent, control)
    assert path.read_bytes() == b"existing" and list(path.parent.iterdir()) == [path]


def test_cancellation_at_last_step_keeps_installed_binary(release):
    path, _, control = release

    def cancel(*args, **kw):
        control.cancel()
        return VERSION

    control.run.side_effect = cancel
    with pytest.raises(Cancelled):
        updater.install_release(path.parent, control)
    assert path.read_bytes() == b"existing" and list(path.parent.iterdir()) == [path]
