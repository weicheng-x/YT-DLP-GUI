"""The only deletions are a job's own scratch files or an explicitly replaced target."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest

from app.core.planner import Tools
from app.models import DownloadRequest, JobState
from app.services import output
from app.services.execution import MediaOperation
from app.services.output import Artifact, Workspace
from app.services.process_utils import Cancelled, ProcessControl


def request(tmp_path, policy="keep"):
    return DownloadRequest(
        url="https://test.example/video",
        output_path=str(tmp_path / "Films.v2"),
        target_kind="folder",
        collision=policy,
        caption_mode="off",
        temp_dir=str(tmp_path / "temp"),
    )


def staged(area: Workspace, name: str, payload: str):
    f = area.stage / name
    f.write_text(payload)
    return Artifact(f, name)


def test_two_simultaneous_writers_never_mix_subtitles_or_touch_others(tmp_path):
    cfg = request(tmp_path)
    folder = Path(cfg.output_path)
    folder.mkdir()
    (folder / "Episode.ja.srt").write_text("original")
    barrier = threading.Barrier(2)

    def run(name):
        area = Workspace(cfg)
        try:
            assert area.request.is_folder and area.stage.parent == Path(cfg.temp_dir)
            media = staged(area, "Episode.mkv", name)
            sub = staged(area, "Episode.ja.srt", name)
            barrier.wait(4)
            files = area.publish([media, sub], ProcessControl())
            assert all(Path(p).read_text() == name for p in files)
            return [Path(f).name for f in files]
        finally:
            area.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(run, ["one", "two"])) == [
            ["Episode (1).mkv", "Episode (1).ja.srt"],
            ["Episode (2).mkv", "Episode (2).ja.srt"],
        ]
    assert (folder / "Episode.ja.srt").read_text() == "original"
    assert not list(Path(cfg.temp_dir).iterdir())


@pytest.mark.parametrize("answer", ["keep", "skip", "replace", "cancel"])
def test_ask_policy_targets_only_the_selected_files(tmp_path, answer):
    area = Workspace(request(tmp_path, "ask"))
    target = area.folder / "Test.mkv"
    target.write_text("old")
    media = staged(area, "Test.mkv", "new")

    def ask(c):
        assert c.paths == (target,)
        c.answer = answer
        c.resolved.set()

    try:
        if answer == "cancel":
            with pytest.raises(Cancelled):
                area.publish([media], ProcessControl(), ask)
        else:
            result = area.publish([media], ProcessControl(), ask)
            assert bool(result) == (answer != "skip")
            if answer == "keep":
                assert result == (str(area.folder / "Test (1).mkv"),)
        assert target.read_text() == ("new" if answer == "replace" else "old")
    finally:
        area.close()


def test_replacement_is_rolled_back_if_a_sidecar_is_locked(tmp_path):
    area = Workspace(request(tmp_path, "ask"))
    names = ["Episode.mkv", "Episode.en.srt"]
    for name in names:
        (area.folder / name).write_text("old")
    files = [staged(area, name, "new") for name in names]

    def ask(c):
        c.answer = "replace"
        c.resolved.set()

    original = output._move_new

    def blocked(src, dest):
        if src == files[1].source:
            raise PermissionError("in use")
        original(src, dest)

    try:
        with patch.object(output, "_move_new", side_effect=blocked), pytest.raises(PermissionError):
            area.publish(files, ProcessControl(), ask)
        assert [(area.folder / n).read_text() for n in names] == ["old", "old"]
    finally:
        area.close()


def test_replacement_requires_a_new_answer_if_a_file_changes(tmp_path):
    area = Workspace(request(tmp_path, "ask"))
    target = area.folder / "Test.mkv"
    target.write_text("old")
    media = staged(area, target.name, "download")
    prompts = []

    def ask(conflict):
        prompts.append(conflict.paths)
        if len(prompts) == 1:
            target.write_text("changed while the dialog was open")
            conflict.answer = "replace"
        else:
            conflict.answer = "skip"
        conflict.resolved.set()

    try:
        assert area.publish([media], ProcessControl(), ask) == ()
        assert prompts == [(target,), (target,)]
        assert target.read_text() == "changed while the dialog was open"
    finally:
        area.close()


def test_failed_rollback_never_deletes_previous_files(tmp_path):
    area = Workspace(request(tmp_path, "ask"))
    target = area.folder / "A.mkv"
    target.write_text("important")
    file = staged(area, "A.mkv", "new")

    def ask(c):
        c.answer = "replace"
        c.resolved.set()

    original = output._move_new

    def failure(src, dest):
        if dest == target:
            raise PermissionError("locked")
        original(src, dest)

    with (
        patch.object(output, "_move_new", side_effect=failure),
        pytest.raises(OSError, match="recovery"),
    ):
        area.publish([file], ProcessControl(), ask)
    recovery = Path(area.close())
    assert recovery.parent == area.folder
    assert next(recovery.glob("previous-*")).read_text() == "important"


def test_unowned_or_empty_files_are_never_published(tmp_path):
    area = Workspace(request(tmp_path))
    outside = tmp_path / "external.mp4"
    outside.write_text("user file")
    try:
        with pytest.raises(ValueError):
            area.publish([Artifact(outside, "movie.mp4")], ProcessControl())
        with pytest.raises(ValueError):
            area.publish([staged(area, "empty.mp4", "")], ProcessControl())
    finally:
        area.close()
    assert outside.read_text() == "user file"


def test_cancellation_before_launch_and_skip_do_no_work(tmp_path):
    control = ProcessControl()
    control.cancel()
    with patch("app.services.process_utils.subprocess.Popen") as proc, pytest.raises(Cancelled):
        control.run(["unused"])
    proc.assert_not_called()
    target = tmp_path / "movie.mkv"
    target.write_text("keep me")
    req = replace(request(tmp_path, "skip"), target_kind="file", output_path=str(target))
    op = MediaOperation(
        req, Tools("yt-dlp", "ffmpeg", "ffprobe"), ProcessControl(), lambda _: None, lambda _: None
    )
    with patch("app.services.process_utils.subprocess.Popen") as proc:
        assert op.run().state == JobState.SKIPPED
    proc.assert_not_called()
    assert target.read_text() == "keep me"


def test_successful_process_without_validated_media_never_means_done(tmp_path):
    control = ProcessControl()
    with patch.object(control, "run", return_value=""):
        op = MediaOperation(
            request(tmp_path), Tools("dl", "ff", "fp"), control, lambda _: None, lambda _: None
        )
        assert op.run().state == JobState.FAILED
