"""Private staging and collision-safe publication of an output and its sidecars."""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from app.models import DownloadRequest
from app.services.process_utils import Cancelled, ProcessControl

log = logging.getLogger(__name__)
_publish_lock = threading.Lock()


@dataclass
class Conflict:
    paths: tuple[Path, ...]
    answer: str = "keep"
    resolved: threading.Event = field(default_factory=threading.Event)


@dataclass(frozen=True)
class Artifact:
    source: Path
    name: str
    group_stem: str = ""


def _names(artifacts: list[Artifact], index: int) -> list[str]:
    primary = artifacts[0].group_stem or Path(artifacts[0].name).stem
    if not index:
        return [item.name for item in artifacts]
    suffix = f" ({index})"
    return [
        primary + suffix + item.name[len(primary) :]
        if item.name.startswith(primary + ".")
        else Path(item.name).stem + suffix + Path(item.name).suffix
        for item in artifacts
    ]


def _move_new(src: Path, dest: Path) -> None:
    if os.name == "nt":
        # Unlike replace(), Windows rename refuses an existing file, even if
        # another process created it after the collision check.
        src.rename(dest)
    else:
        os.link(src, dest)
        src.unlink()


class Workspace:
    """Only directories created by this attempt may be cleaned up."""

    def __init__(self, req: DownloadRequest):
        path = Path(req.output_path).expanduser().absolute()
        self.folder = path if req.is_folder else path.parent
        self.folder.mkdir(parents=True, exist_ok=True)
        scratch = (
            Path(req.temp_dir).expanduser().absolute()
            if req.temp_dir and req.mode != "copy"
            else self.folder
        )
        scratch.mkdir(parents=True, exist_ok=True)
        self.stage = Path(tempfile.mkdtemp(prefix=".yt-job-", dir=scratch))
        self._ready: Path | None = None
        self._preserve_backups = False
        self.request = replace(
            req,
            output_path=str(self.stage if req.is_folder else self.stage / path.name),
            target_kind="folder" if req.is_folder else "file",
            temp_dir="",
        )

    @property
    def ready(self) -> Path:
        # Let FFmpeg write directly on the destination volume. A second full
        # file copy from the SSD is unnecessary when a mux is already needed.
        if self._ready is None:
            self._ready = Path(tempfile.mkdtemp(prefix=".yt-final-", dir=self.folder))
        return self._ready

    def require_owned(self, file: Path) -> None:
        if (
            not file.is_file()
            or file.is_symlink()
            or file.stat().st_size == 0
            or file.resolve().parent
            not in {self.stage.resolve(), self._ready.resolve() if self._ready else None}
        ):
            raise ValueError("A requested file is missing, empty or outside this job's workspace.")

    def close(self, keep: bool = False) -> str:
        recovery = ""
        cleanup_order = (
            (self._ready, self.stage) if self._preserve_backups else (self.stage, self._ready)
        )
        for folder in cleanup_order:
            if not folder:
                continue
            try:
                if (keep and not recovery and any(folder.iterdir())) or (
                    self._preserve_backups and folder == self._ready
                ):
                    recovery = str(folder)
                    continue
                shutil.rmtree(folder)
            except OSError:
                log.warning("Could not clean up a job folder.")
        return recovery

    def publish(
        self,
        items: list[Artifact],
        control: ProcessControl,
        ask: Callable[[Conflict], None] | None = None,
    ) -> tuple[str, ...]:
        if not items:
            raise ValueError("No output files were delivered.")
        if len({a.name.casefold() for a in items}) != len(items):
            raise ValueError("More than one output has the same filename.")
        prepared: list[Artifact] = []
        for item in items:
            control.check()
            if Path(item.name).name != item.name or item.name in ("", ".", ".."):
                raise ValueError("Invalid output filename.")
            self.require_owned(item.source)
            src = item.source
            if src.stat().st_dev != self.folder.stat().st_dev:
                dest = self.ready / f"transfer-{len(prepared)}.part"
                with src.open("rb") as reader, dest.open("xb") as writer:
                    while chunk := reader.read(4 * 1024 * 1024):
                        control.check()
                        writer.write(chunk)
                if dest.stat().st_size != src.stat().st_size:
                    raise OSError("Incomplete transfer to destination folder.")
                src = dest
            prepared.append(Artifact(src, item.name, item.group_stem))

        policy = "keep" if self.request.mode == "copy" else self.request.collision
        index = 0
        confirmed: dict[Path, os.stat_result] = {}
        while True:
            control.check()
            with _publish_lock:
                paths = tuple(self.folder / name for name in _names(prepared, index))
                existing = {p: p.lstat() for p in paths if os.path.lexists(p)}
                control.check()
                if not existing or (policy == "replace" and existing == confirmed):
                    try:
                        self._commit(prepared, paths, existing)
                        return tuple(map(str, paths))
                    except FileExistsError:
                        if policy == "keep":
                            index += 1
                            continue
                        raise
                if policy == "skip":
                    return ()
                if policy == "keep" or not ask:
                    index += 1
                    continue
                conflict = Conflict(tuple(existing))
            # Never hold the publication lock across a UI round trip.
            ask(conflict)
            while not conflict.resolved.wait(0.1):
                control.check()
            if conflict.answer == "cancel":
                raise Cancelled
            policy = conflict.answer if conflict.answer in ("keep", "replace", "skip") else "keep"
            confirmed = existing

    def _commit(
        self, items: list[Artifact], paths: tuple[Path, ...], existing: dict[Path, os.stat_result]
    ) -> None:
        backups = []
        published = []
        try:
            for k, (item, target) in enumerate(zip(items, paths, strict=True)):
                if target in existing:
                    if target.is_symlink() or not target.is_file():
                        raise ValueError("Cannot replace a folder or link.")
                    backup = self.ready / f"previous-{k}-{target.name}"
                    _move_new(target, backup)
                    backups.append((backup, target))
                _move_new(item.source, target)
                published.append((target, item.source))
        except (OSError, ValueError):
            # Restore as many members as possible even if another program
            # creates or locks a target while a replacement is in progress.
            failed = False
            for src, dest in [*reversed(published), *reversed(backups)]:
                try:
                    _move_new(src, dest)
                except OSError:
                    failed = True
            if failed:
                self._preserve_backups = any(src.exists() for src, _ in backups)
                raise OSError(
                    "A file changed during replacement. Check the destination and recovery folder."
                ) from None
            raise
