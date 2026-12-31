# YT-DLP-GUI

A Windows desktop app for [yt-dlp](https://github.com/yt-dlp/yt-dlp). Paste a link, choose the file you want and download. You can see the expected filename, captions and destination before starting. Custom arguments are optional under **Advanced**.

**[Download v2.1.0 for Windows x64](https://github.com/weicheng-x/YT-DLP-GUI/releases/download/v2.1.0/yt-dlp-gui-windows-x64.zip)** · [All release files and checksums](https://github.com/weicheng-x/YT-DLP-GUI/releases/tag/v2.1.0)

## Get started

1. Extract the Windows ZIP into a folder you trust. Run `yt-dlp-gui.exe`. The ZIP includes the matching Firefox companion. You can also download the EXE by itself.
2. Open **Settings → Tools**. Use **Install or update yt-dlp** or select your existing copy. The updater checks the file size, SHA-256 digest supplied by GitHub and reported version before replacing the managed copy.
3. Get a [Windows build of FFmpeg](https://ffmpeg.org/download.html#build-windows) with both `ffmpeg.exe` and `ffprobe.exe`. Keep them together. Select FFmpeg or put both files beside the app or on PATH. Click **Check tools**.
4. In **New download**, paste a link. Choose **Video + audio**, **Audio only**, **Video only · silent** or **Subtitles only**. Use **Analyze** for a preview and exact tracks, or go straight to **Download**.
5. Follow the job in **Downloads**. Open the folder from the completed row. Use the **•••** menu to view files, troubleshoot a failure or make a Windows copy.

The app and companion are unsigned. Python is only needed for running from source. yt-dlp, FFmpeg and optional [aria2c](https://aria2.github.io/) are separate tools. Some sites have additional requirements listed in [yt-dlp's installation guide](https://github.com/yt-dlp/yt-dlp/wiki/Installation). Only download media you have permission to save.

## Captions

| Choose | What you get |
| --- | --- |
| **Windows captions** | One MKV with available text subtitles converted to switchable SRT. In Media Player, open **Subtitles** next to the volume control and choose your language, such as `ja` for Japanese. Captions can start off. |
| **Separate SRT file** | The video and a separate `.srt` file. Useful for MP4 or players that load external captions. |
| **Always visible** | One language permanently drawn into the picture. Requires an FFmpeg build with the subtitles filter and a compatible video encoder. It re-encodes the video and takes longer. |
| **Keep original track** | Embedded subtitles in a format supported by the selected container. The player must support that subtitle format. |
| **Separate source file** | The supplied subtitle file in its source format. |
| **Off** | No subtitles requested. |

**Windows captions** is the default on new installations. A separate SRT can also be saved alongside the MKV. The app copies the picture and sound without re-encoding for ordinary caption conversions. This preserves the original codecs, so the player still needs to support those codecs. Precise clip cuts, permanent captions and explicit recoding can change the picture.

**Want several languages?** In **Settings → Defaults → Language or language code**, enter a list such as `ja,en` or a filter such as `all,-en.*,-live_chat`. The latter skips English variants and live chat. Analyze keeps the filter and shows how many tracks match. To override it for one download, select an individual track in **Language**. For permanent captions, choose just one track.

**Using SponsorBlock?** You can save a separate SRT or source subtitle file with **Video + audio**, including in a batch. If SponsorBlock removes a segment, the separate file may go out of sync. You can continue with both options enabled or turn off **Remove sponsor segments using SponsorBlock** in **Settings → Processing** to preserve the original timing.

**Already downloaded the video?** Use **Downloads → Save Windows copy…**. Pick the video, select one embedded text track or provide a separate subtitle file, then click **Save a copy**. For example, `Episode.mp4` stays in place and `Episode.windows.mkv` appears alongside it. You can choose another folder. This is a local operation using FFmpeg and FFprobe. It requires no new download and keeps the main video and all audio tracks. Bitmap subtitles need a text alternative.

**No captions available?** Try another language or include auto-generated captions under Advanced. The app can convert supplied text. It cannot create a transcript. A video without requested text shows a warning. Subtitles-only downloads and permanent captions require a subtitle file with timed text.

## Sniff Stream in Firefox

Keep this option for pages where a regular download cannot find the media. Install the **v2 companion** in Firefox, then start playback yourself in the paired private tab.

1. Go to **Settings → Firefox** for the setup address and companion folder.
2. In a regular Firefox window open `about:debugging#/runtime/this-firefox`. Choose **Load Temporary Add-on** and select `extension/manifest.json`. You can also load the separate Firefox extension ZIP directly.
3. Allow the companion in private windows through `about:addons`. Repeat temporary installation after Firefox restarts.
4. Paste the page link into **New download**, select **Sniff Stream** and press Play in the private tab. Choose a candidate if more than one appears.

Only the paired tab is monitored. Invitations expire, the loopback port changes per session and browser cookies stay in Firefox. The tab stays open by default. If you opt in to automatic closing, it closes after successful analysis. Short-lived links can expire in the queue. Use **Capture again** to get a fresh link. Some sites require playback inside their own player. See the [companion setup and troubleshooting guide](extension/README.md).

## Daily use

- **Multiple links** — paste several links or click **Add multiple links**. Review the duplicate and invalid counts, then choose options for the whole batch. Each link queues one item.
- **Existing files** — **Keep both** is the default. You can also skip an existing file or ask before replacing it. If more than six files conflict, **Show Details** lists them all. Related subtitle files are renamed with their video. Clear completed removes completed and skipped rows. Retry failed leaves cancelled jobs alone.
- **Advanced** — choose a container, specific tracks, a clip, speed limit, thumbnail or custom yt-dlp arguments such as `--retries 5`. Quote paths containing spaces. Arguments apply to this download or batch until you explicitly save them as defaults. The app highlights conflicts with quality, format or speed. It reserves output paths, progress, subtitles and job-control options. Only use arguments you trust.
- **Settings** — choose defaults, network and cookie options, processing, staging and concurrency. Up to six jobs can run at once. **Settings → Activity** contains recent messages. Clipboard monitoring is off by default.
- **Shortcuts** — **Ctrl+L** focuses the link, **Enter** analyzes it, **Ctrl+Enter** downloads and **Ctrl+Shift+V** opens a batch from the clipboard. **Ctrl+1 / 2 / 3** selects the three pages. In Downloads, **Enter** runs the row action and **Shift+F10** opens the menu.

Changing a link clears one-off arguments, clip times and thumbnail requests, even if you skipped Analyze. The app keeps recognized private options such as passwords and authorization headers out of saved defaults. Use **Settings → Network** to check whether your selected yt-dlp supports Firefox requests.

### Upgrading from v1

Start v2 beside a trusted previous `config.json` to import settings on the first run. The original configuration stays in place. Previously saved custom arguments are held for review in Advanced. Replace the temporary v1 Firefox companion with v2.

Normal settings live in `%APPDATA%\yt-dlp-gui\config.json`. Create an empty `portable.txt` beside the executable before first launch for local settings, or set `YT_DLP_GUI_CONFIG_DIR`. Managed yt-dlp lives in `%LOCALAPPDATA%\yt-dlp-gui\bin`. Jobs and activity history stay in memory. The app uses explicit yt-dlp options and ignores external yt-dlp configuration files.

## Development

Tested on Windows x64 with Python 3.12 and PySide6. Use PowerShell from the project root.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
.\.venv\Scripts\python.exe main.py
```

The UI shares a download editor for individual and batch jobs. The planner creates immutable requests. The queue owns job state and retries. Worker threads run the Qt-independent media operation, which stages files, verifies streams and publishes the results. Firefox pairing and protocol checks are isolated from Qt.

For eligible analyzed downloads with separate picture and sound, yt-dlp retrieves both formats in one invocation. FFmpeg combines the inputs and converts text in one pass. Optional processing such as chapter splitting can require the standard multi-step path. The benchmark compares the local merge-and-caption stage on generated media and checks the audio and video stream hashes.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests tools main.py
.\.venv\Scripts\python.exe -m mypy app main.py
node --test tests/extension.test.cjs

# Optional integration test with generated media served on localhost
$env:YTDLP_TEST_EXE = (Get-Command yt-dlp.exe).Source
$env:FFMPEG_TEST_EXE = (Get-Command ffmpeg.exe).Source
.\.venv\Scripts\python.exe -m pytest -q tests/test_local_media.py
.\.venv\Scripts\python.exe -m tools.benchmark_mux --ffmpeg $env:FFMPEG_TEST_EXE --rounds 7

# Build the windowed EXE, verify it starts, package both ZIPs and generate SHA256SUMS
.\build.ps1
```

The build also works with `build.bat`. Release files go in `dist/v2.1.0/`. Only the application, documentation, license and explicit companion files enter the archives.

[MIT license](LICENSE)
