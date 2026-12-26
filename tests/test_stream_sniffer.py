"""Protocol and lifetime checks for the private-tab Firefox handoff."""

from __future__ import annotations

import http.client
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from app.services.capture import MAX_AGE, CaptureSession, StreamCaptureServer
from app.services.stream_sniffer import find_firefox_executable

PAGE = "https://player.example.org/watch?id=1"
CONNECT = {"action": "connect", "protocol": 2, "tab": 10, "private": True}
POLL = {"action": "poll", "tab": 10}
OFFER = {
    "action": "offer",
    "tab": 10,
    "number": 3,
    "host": "media.example.org",
    "kind": "HLS",
    "size": 150,
    "hint": "master",
}
DELIVER = {
    "action": "deliver",
    "tab": 10,
    "number": 3,
    "url": "https://media.example.org/master.m3u8?token=abc",
    "title": "Example page",
    "type": "application/vnd.apple.mpegurl",
}


def paired():
    s = CaptureSession(PAGE)
    invite = s.invite
    code, result = s.dispatch(invite, CONNECT)
    assert code == 200 and result["page"] == PAGE
    assert s.dispatch(invite, CONNECT)[0] == 403
    return s, result["key"]


def test_session_requires_paired_private_tab_and_selection():
    s, key = paired()
    assert s.dispatch("not-the-key", POLL)[0] == 403
    assert s.dispatch(key, dict(OFFER, tab=2))[0] == 403
    assert s.dispatch(key, dict(OFFER, cookie="private"))[0] == 400
    assert s.dispatch(key, OFFER)[0] == 200
    assert s.dispatch(key, OFFER)[0] == 400
    assert s.dispatch(key, dict(OFFER, number=2, hint="preview"))[0] == 200
    assert [c.number for c in s.snapshot().candidates] == [3, 2]
    assert s.dispatch(key, DELIVER)[0] == 409
    s.choose(3)
    assert s.dispatch(key, POLL) == (200, {"action": "choose", "number": 3})
    assert s.dispatch(key, dict(DELIVER, number=2))[0] == 400
    assert s.dispatch(key, dict(DELIVER, cookie="a=b"))[0] == 400
    assert s.dispatch(key, dict(DELIVER, url="https://wrong.example.org/master.m3u8"))[0] == 400
    assert s.dispatch(key, dict(DELIVER, url="https://media.example.org/part.ts"))[0] == 400
    assert s.dispatch(key, dict(DELIVER, type="text/html"))[0] == 400
    assert s.dispatch(key, DELIVER)[0] == 200
    assert s.dispatch(key, DELIVER)[0] == 409
    result = s.snapshot().stream
    assert result and result.page_url == PAGE and result.referer == "https://player.example.org/watch"
    assert result.stream_url == DELIVER["url"] and not hasattr(result, "cookie")
    assert s.dispatch(key, POLL) == (200, {"action": "wait"})
    s.finish(close_tab=True)
    assert s.dispatch(key, POLL) == (200, {"action": "close"})
    assert s.dispatch(key, POLL)[0] == 410
    s.clear()
    assert not s.snapshot().stream and not s.snapshot().candidates


@pytest.mark.parametrize("changes", [{"private": False}, {"protocol": 1}])
def test_protocol_mismatch_and_private_access(changes):
    s = CaptureSession(PAGE)
    assert s.dispatch(s.invite, dict(CONNECT, **changes))[0] == 409
    assert s.snapshot().error and not s.snapshot().connected


def test_timeout_extension_stop_and_disconnect():
    with patch("app.services.capture.time.monotonic") as clock:
        clock.return_value = 1
        s, key = paired()
        assert s.snapshot().remaining == 60
        s.extend()
        assert s.snapshot().remaining == 120
        for _ in range(12):
            s.extend()
        assert s.snapshot().remaining == MAX_AGE
        clock.return_value = 12
        assert s.snapshot().ended and "disconnect" in s.snapshot().error
        assert s.dispatch(key, OFFER)[0] == 410
        s, key = paired()
        s.finish(close_tab=True)
        assert s.snapshot().ended and s.dispatch(key, POLL)[0] == 410
        missing = CaptureSession(PAGE)
        clock.return_value += 31
        assert "did not connect" in missing.snapshot().error


def test_local_server_has_no_status_cors_or_credential_capture():
    s = CaptureSession(PAGE)
    srv = StreamCaptureServer(s)
    srv.start()

    def request(body, method="POST", path="/v2", **kwargs):
        conn = http.client.HTTPConnection("127.0.0.1", srv.bound_port, timeout=3)
        try:
            conn.request(
                method,
                path,
                body,
                {"Content-Type": "application/json", "X-YTDLP-Session": s.invite, **kwargs},
            )
            resp = conn.getresponse()
            assert resp.getheader("Access-Control-Allow-Origin") is None
            return resp.status, resp.read()
        finally:
            conn.close()

    try:
        assert srv.invitation.startswith("file:") and PAGE not in srv.invitation
        assert request(b"", "GET", "/status")[0] >= 400
        assert request(b"", "OPTIONS")[0] >= 400
        assert request(b"{}", "POST", "/capture")[0] == 403
        assert request(b"{")[0] == 400
        assert request(b"[]")[0] == 400
        assert request(b"{}", "POST", Host="other.example.org")[0] == 403
        assert request(b"a" * 65537)[0] == 400
        assert request(b"{}", "POST", Origin="https://elsewhere.example.org")[0] == 403
        assert request(b"{}", "POST", **{"X-YTDLP-Session": ""})[0] == 403
        assert request(json.dumps(CONNECT).encode(), Origin="moz-extension://unit-test")[0] == 200
    finally:
        srv.stop()
    assert not srv.invitation and not srv.bound_port and s.snapshot().ended


def test_find_firefox_executable_uses_which(monkeypatch, tmp_path: Path) -> None:
    fake_exe = tmp_path / "firefox.exe"
    fake_exe.write_text("", encoding="utf-8")
    monkeypatch.setattr("shutil.which", lambda name: str(fake_exe) if "firefox" in name else None)
    assert find_firefox_executable() == str(fake_exe)
