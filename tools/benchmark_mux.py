"""Benchmark the local mux step using generated, silent test material.

Run from the repository root with python -m tools.benchmark_mux --ffmpeg PATH.
The timed sections include FFmpeg startup and file creation. They exclude
network transfers, subtitle extraction, FFprobe and hash checks.
"""

from __future__ import annotations

import argparse
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from app.core.media import mux_command
from app.models import DownloadRequest


def benchmark(ffmpeg: str, root: Path, rounds: int) -> None:
    def run(*args: str) -> str:
        return subprocess.check_output(
            [ffmpeg, "-nostdin", "-loglevel", "error", "-n", *args], text=True, cwd=root
        )

    run(
        "-f",
        "lavfi",
        "-i",
        "testsrc2=s=1280x720:r=30:d=4",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-threads",
        "4",
        "-crf",
        "22",
        "short.mp4",
    )
    run("-stream_loop", "19", "-i", "short.mp4", "-c", "copy", "video.mp4")
    run("-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "80", "-c:a", "aac", "audio.m4a")
    (root / "text.vtt").write_text(
        "WEBVTT\n\n00:00:00.300 --> 00:00:10.000\nTest caption\n", encoding="utf8"
    )
    req = DownloadRequest(
        url="", output_path="single.mkv", caption_mode="windows", separate_inputs=True
    )
    cmd = mux_command(
        ffmpeg,
        req,
        [Path("video.mp4"), Path("audio.m4a")],
        [("en", Path("text.vtt"))],
        Path("single.mkv"),
    )

    def checksums(path: str, kind: str) -> str:
        return run(
            "-i",
            path,
            "-map",
            "0:" + kind + ":0",
            "-c",
            "copy",
            "-f",
            "streamhash",
            "-hash",
            "sha256",
            "-",
        ).strip()

    def once(single: bool) -> float:
        start = time.perf_counter()
        if single:
            subprocess.run(cmd, cwd=root, check=True)
        else:
            run(
                "-i",
                "video.mp4",
                "-i",
                "audio.m4a",
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c",
                "copy",
                "merged.mkv",
            )
            run(
                "-i",
                "merged.mkv",
                "-i",
                "text.vtt",
                "-map",
                "0:v:0",
                "-map",
                "0:a:0",
                "-map",
                "1:s:0",
                "-c",
                "copy",
                "-c:s",
                "srt",
                "-metadata:s:s:0",
                "language=eng",
                "-disposition:s:0",
                "default",
                "double.mkv",
            )
        return time.perf_counter() - start

    print(
        "Input MiB",
        round(sum((root / f).stat().st_size for f in ("video.mp4", "audio.m4a")) / 2**20, 2),
    )
    timings: dict[bool, list[float]] = {True: [], False: []}
    for i in range(rounds + 1):
        for single in (i % 2 == 0, i % 2 == 1):
            elapsed = once(single)
            if i:
                timings[single].append(elapsed)
        if not i:
            for kind, original in (("v", "video.mp4"), ("a", "audio.m4a")):
                expected = checksums(original, kind)
                for output in ("single.mkv", "double.mkv"):
                    if checksums(output, kind) != expected:
                        raise ValueError("Stream hash changed for " + output)
                print("Both outputs match", original, expected)
            for output in ("single.mkv", "double.mkv"):
                if "Test caption" not in run("-i", output, "-map", "0:s:0", "-f", "srt", "-"):
                    raise ValueError("Missing captions in " + output)
        for name in ("single.mkv", "merged.mkv", "double.mkv"):
            (root / name).unlink()
    for key, series in timings.items():
        print(
            "One pass" if key else "Two passes",
            [round(s, 3) for s in series],
            "median",
            round(statistics.median(series), 3),
            "s",
        )
    print(
        "Reduction in local processing time",
        round(100 * (1 - statistics.median(timings[True]) / statistics.median(timings[False])), 1),
        "%",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--rounds", type=int, default=5)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        benchmark(args.ffmpeg, Path(directory), max(1, args.rounds))
