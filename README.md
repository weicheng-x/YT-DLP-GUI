# YT-DLP-GUI

A sleek, dark-themed desktop GUI wrapper for [yt-dlp](https://github.com/yt-dlp/yt-dlp) built with Python and PySide6 (Qt6).

## Features

- **Main Tab**
  - Syntax-highlighted URL bar with drag-and-drop URL support, clipboard monitor toggle, and `Analyze` / `Cancel`
  - Stale-metadata protection when changing URLs, editable title synced to output filename, and line-numbered description viewer
  - 16:9 thumbnail preview with duration overlay and optional `Download Thumbnail` checkbox
  - Tabular Video, Audio, and Subtitle stream selectors with individual single-stream download buttons
  - Automatic selection of available manual subtitles when `Embed Subtitles` is enabled
  - Live download telemetry (`Downloader`, `Downloaded`, `Total`, `Speed`, `Elapsed`, `Status`), HLS fragment progress tracking, and `+ Queue` / `Download` actions
- **Downloads Tab (Multi-Download Queue)**
  - Download multiple videos simultaneously inside a single window with configurable concurrency (`1–6`)
  - `+ Add URLs (Batch)` dialog for pasting multiple URLs at once with quality preset (`Best`, `1080p`, `720p`, `480p`, `Audio Only`), container, and auto-subtitle embedding
  - Per-job progress bar, size/speed readout, `Cancel`, `Retry`, `Open Folder`, and `Remove` actions
- **Advance Tab**
  - Browser cookie import (`--cookies-from-browser`) and Netscape `cookies.txt` support
  - Proxy URL (with credential masking in logs), `Force IPv4`, rate limit, concurrent fragments (`-N`), and `aria2c` acceleration
  - Output container format (`mkv`, `mp4`, `webm`, `auto`), soft-embed subtitles (auto-cleaning temporary `.vtt`/`.srt` files by default, with optional `Keep external subtitle file`), embed thumbnail/metadata/chapters, split chapters, overwrite, and SponsorBlock
  - Time-range clipping (`--download-sections`) with `--force-keyframes-at-cuts` and custom CLI arguments
- **Options Tab**
  - Asynchronous auto-detection of `yt-dlp`, `ffmpeg`, and `aria2c` from the app folder, managed bin directory, or system `PATH`, with manual path overrides
  - One-click `Update yt-dlp` (with automatic standalone binary download if `yt-dlp` was installed via `pip`)
  - Default download folder, filename template, clipboard behavior, Always-on-Top toggle, and bounded Activity Log

## Requirements

- Python 3.10+ (tested on Python 3.12)
- [`yt-dlp`](https://github.com/yt-dlp/yt-dlp) (auto-detected on `PATH`, adjacent to the app, or installed via **Options → Update yt-dlp**)
- [`ffmpeg`](https://ffmpeg.org/) (recommended for merging separate video/audio streams and embedding subtitles/metadata)
- [`aria2c`](https://aria2.github.io/) (optional external multi-connection downloader)

## Running from Source

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

## Development & Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m ruff check app main.py tests
.\.venv\Scripts\python.exe -m mypy app/core app/config.py app/models.py app/constants.py
```

## Bundling as a Standalone `.exe`

Run the included build script (uses [yt-dlp-gui.spec](yt-dlp-gui.spec) to exclude unused Qt modules and bundle assets):

```powershell
.\build.bat
```

The generated executable will appear in `dist\yt-dlp-gui.exe`.

## License

[MIT](LICENSE)
