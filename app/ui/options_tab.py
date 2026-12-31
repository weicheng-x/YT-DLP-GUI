"""Preferences for future jobs, executable checks, Firefox setup and safe activity logs."""

from __future__ import annotations

from collections import deque
from typing import Any

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app import __version__
from app.config import AppConfig, app_base_dir, default_downloads_dir, default_temp_dir
from app.constants import (
    BROWSERS,
    CONTAINERS,
    DEFAULT_FILENAME_TEMPLATE,
    LOG_FLUSH_INTERVAL_MS,
    MAX_ARIA2_CONNECTIONS,
    MAX_CONCURRENT_DOWNLOADS,
    MAX_CONCURRENT_FRAGMENTS,
    MAX_LOG_LINES,
)
from app.core.planner import CAPTIONS, LANGUAGES, POLICIES, QUALITY, Tools
from app.core.validation import redact_text
from app.icons import FOLDER_OPEN_SVG, REFRESH_SVG
from app.models import FirefoxEnvStatus
from app.services.stream_sniffer import find_firefox_executable
from app.services.workers import FirefoxProbeWorker, ToolProbeWorker
from app.ui.controls import (
    Browse,
    Combo,
    ShortLabel,
    button,
    divider,
    field,
    label,
    panel,
    scroll,
)


class OptionsTab(QWidget):
    settings_changed = Signal(str)
    update_ytdlp_requested = Signal()
    tools_checked = Signal(object)

    def __init__(self, cfg: AppConfig):
        super().__init__()
        self.cfg = cfg
        self.controls: dict[str, QWidget] = {}
        self._probe: ToolProbeWorker | None = None
        self._firefox: FirefoxProbeWorker | None = None
        self._pending_logs: deque[str] = deque(maxlen=MAX_LOG_LINES)
        self._log_timer = QTimer(self)
        self._log_timer.setSingleShot(True)
        self._log_timer.setInterval(LOG_FLUSH_INTERVAL_MS)
        self._log_timer.timeout.connect(self._flush)
        self._probe_timer = QTimer(self)
        self._probe_timer.setSingleShot(True)
        self._probe_timer.setInterval(550)
        self._probe_timer.timeout.connect(self.refresh_detected_tools)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 4, 16, 10)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        root.addWidget(self.tabs)
        self.pages: dict[str, int] = {}
        self._defaults()
        self._tools()
        self._network()
        self._processing()
        self._firefox_setup()
        self._logs()
        footer = QHBoxLayout()
        self.status = ShortLabel(
            "Settings are saved automatically. Queued jobs keep their original options.", "muted"
        )
        footer.addWidget(self.status, 1)
        footer.addWidget(label("yt-dlp GUI   v" + __version__, "muted"))
        root.addLayout(footer)
        self._sync()

    def open_page(self, page: str) -> None:
        self.tabs.setCurrentIndex(self.pages[page])

    def _page(self, name: str) -> QVBoxLayout:
        content = QWidget()
        box = QVBoxLayout(content)
        box.setContentsMargins(0, 10, 4, 4)
        box.setSpacing(10)
        self.pages[name] = self.tabs.addTab(scroll(content), name)
        return box

    def _control(self, key: str, w: Any) -> Any:
        self.controls[key] = w
        value = getattr(self.cfg, key)
        if isinstance(w, QCheckBox):
            w.setChecked(value)
            w.toggled.connect(lambda v: self._set(key, v))
        elif isinstance(w, QSpinBox):
            w.setValue(value)
            w.valueChanged.connect(lambda v: self._set(key, v))
        elif isinstance(w, Combo):
            if w.isEditable() and w.findData(value) < 0:
                w.setEditText(value)
            else:
                w.choose(value)
            w.currentTextChanged.connect(lambda: self._set(key, w.value()))
        elif isinstance(w, (Browse, QLineEdit)):
            edit = w.edit if isinstance(w, Browse) else w
            edit.setText(value)
            edit.textChanged.connect(lambda v: self._set(key, v.strip()))
        return w

    def _set(self, key: str, value: Any) -> None:
        if getattr(self.cfg, key) == value:
            return
        setattr(self.cfg, key, value)
        self._sync()
        if key in ("ytdlp_path", "ffmpeg_path", "aria2c_path"):
            self._probe_timer.start()
        self.settings_changed.emit(key)

    def _box(self, key: str, name: str) -> QCheckBox:
        return self._control(key, QCheckBox(name))

    def _number(self, key: str, name: str, maximum: int) -> QWidget:
        spin = QSpinBox()
        spin.setRange(1, maximum)
        return field(name, self._control(key, spin))

    def _select(self, key: str, name: str, values: Any, editable: bool = False) -> QWidget:
        combo = Combo(values)
        if editable:
            combo.setEditable(True)
            combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        return field(name, self._control(key, combo))

    def _defaults(self) -> None:
        box = self._page("Defaults")
        card, layout = panel()
        layout.addWidget(label("New downloads", "heading"))
        layout.addWidget(
            field(
                "Default download folder",
                self._control(
                    "default_output_dir",
                    Browse("Default download folder", placeholder=default_downloads_dir()),
                ),
            )
        )
        grid = QGridLayout()
        for n, control in enumerate(
            (
                self._select("default_quality", "Video quality", QUALITY),
                self._select(
                    "default_container", "Preferred container", [(c.upper(), c) for c in CONTAINERS]
                ),
                self._select("caption_mode", "Subtitles", CAPTIONS),
                self._select("preferred_sub_langs", "Language or language code", LANGUAGES, True),
                self._select("collision", "If the name exists", POLICIES),
                self._number(
                    "max_concurrent_downloads", "Simultaneous downloads", MAX_CONCURRENT_DOWNLOADS
                ),
            )
        ):
            grid.addWidget(control, n // 2, n % 2)
            grid.setColumnStretch(n % 2, 1)
        layout.addLayout(grid)
        layout.addWidget(
            label(
                "Windows captions use MKV. For MP4, select Separate SRT file. Automatic language prefers manual English, then another available manual track.",
                "muted",
                wrap=True,
            )
        )
        layout.addWidget(self._box("include_auto", "Include auto-generated captions"))
        layout.addWidget(
            self._box("keep_external_subtitles", "Also save a separate subtitle file when embedding")
        )
        layout.addWidget(divider())
        edit = QLineEdit()
        edit.setPlaceholderText(DEFAULT_FILENAME_TEMPLATE)
        layout.addWidget(
            field(
                "Automatic filename template (without file extension)",
                self._control("filename_template", edit),
            )
        )
        layout.addWidget(
            label(
                "Use %(title)s for the title and %(id)s for a unique media ID. Custom arguments are in New download → Advanced.",
                "muted",
                wrap=True,
            )
        )
        box.addWidget(card)
        other, behavior = panel()
        behavior.addWidget(label("Window and clipboard", "heading"))
        behavior.addWidget(self._box("always_on_top", "Keep this window on top"))
        behavior.addWidget(self._box("monitor_clipboard", "Offer copied links in New download"))
        behavior.addWidget(
            self._box(
                "auto_analyze_clipboard", "Automatically analyze a copied link when the editor is empty"
            )
        )
        box.addWidget(other)
        box.addStretch(1)

    def _tools(self) -> None:
        box = self._page("Tools")
        card, layout = panel()
        top = QHBoxLayout()
        top.addWidget(label("Executable paths", "heading"))
        top.addStretch(1)
        self.refresh = button("Check tools", "", REFRESH_SVG)
        self.refresh.clicked.connect(self.refresh_detected_tools)
        ffmpeg = button("Get FFmpeg ↗", "link")
        ffmpeg.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://ffmpeg.org/download.html#build-windows"))
        )
        top.addWidget(ffmpeg)
        top.addWidget(self.refresh)
        layout.addLayout(top)
        layout.addWidget(
            label(
                "Leave paths blank for automatic discovery. Keep FFprobe beside FFmpeg or on PATH.",
                "muted",
                wrap=True,
            )
        )
        self.tool_labels = {}
        for key, name in (
            ("ytdlp", "yt-dlp"),
            ("ffmpeg", "FFmpeg"),
            ("ffprobe", "FFprobe"),
            ("aria2c", "aria2c (optional)"),
        ):
            if key != "ffprobe":
                picker = Browse(
                    name,
                    directory=False,
                    filters="Programs (*.exe);;All files (*)",
                    placeholder="Find automatically",
                )
                layout.addWidget(field(name, self._control(key + "_path", picker)))
            status = ShortLabel(name + "  ·  Checking…", "muted")
            self.tool_labels[key] = status
            layout.addWidget(status)
        layout.addWidget(divider())
        self.update_btn = button("Install or update yt-dlp", "primary")
        self.update_btn.clicked.connect(self.update_ytdlp_requested)
        row = QHBoxLayout()
        row.addWidget(self.update_btn)
        self.update_status = label(
            "Installs the stable release in your user folder. Custom installations stay unchanged.",
            "muted",
            wrap=True,
        )
        row.addWidget(self.update_status, 1)
        layout.addLayout(row)
        box.addWidget(card)
        box.addStretch(1)

    def use_managed_path(self, path: str) -> None:
        picker = self.controls["ytdlp_path"]
        if isinstance(picker, Browse):
            picker.setText(path)

    def refresh_detected_tools(self) -> None:
        self._probe_timer.stop()
        if self._probe:
            self._probe.cancel()
        self._probe = task = ToolProbeWorker(Tools.resolve(self.cfg), self)
        self.refresh.setEnabled(False)
        task.probed.connect(self._tools_probed)
        task.finished.connect(self._probe_finished)
        task.finished.connect(task.deleteLater)
        task.start()

    def _tools_probed(self, results: dict[str, tuple[str, str]]) -> None:
        if self.sender() is not self._probe:
            return
        for key, widget in self.tool_labels.items():
            path, ver = results[key]
            name = {"ytdlp": "yt-dlp", "ffmpeg": "FFmpeg", "ffprobe": "FFprobe", "aria2c": "aria2c"}[
                key
            ]
            good = bool(ver)
            state = "Ready" if good else "Check the executable" if path else "Not found"
            widget.setText(
                f"{name}  ·  {state}"
                + ("  ·  " + ver if good else "")
                + ("  ·  " + path if path else "")
            )
            widget.setStyleSheet(
                "color:#74e6ca" if good else "" if key == "aria2c" else "color:#ffcb82"
            )
        self.tools_checked.emit(results)

    def _probe_finished(self) -> None:
        if self.sender() is self._probe:
            self._probe = None
            self.refresh.setEnabled(True)

    def _network(self) -> None:
        box = self._page("Network")
        card, layout = panel()
        layout.addWidget(label("Transfer settings", "heading"))
        cols = QHBoxLayout()
        rate = QLineEdit()
        rate.setPlaceholderText("Unlimited, e.g. 4M")
        cols.addWidget(field("Default speed limit", self._control("rate_limit", rate)))
        cols.addWidget(
            self._number("concurrent_fragments", "Parallel fragments", MAX_CONCURRENT_FRAGMENTS)
        )
        layout.addLayout(cols)
        cols = QHBoxLayout()
        cols.addWidget(self._box("use_aria2c", "Use aria2c for direct downloads"))
        cols.addWidget(
            self._number("aria2c_connections", "Connections per file", MAX_ARIA2_CONNECTIONS)
        )
        layout.addLayout(cols)
        layout.addWidget(self._box("force_ipv4", "Use IPv4 only"))
        proxy = QLineEdit()
        proxy.setPlaceholderText("Optional, e.g. http://localhost:8080")
        layout.addWidget(field("Proxy", self._control("proxy", proxy)))
        layout.addWidget(
            label(
                "Proxy addresses containing credentials are kept only for this session.",
                "muted",
                wrap=True,
            )
        )
        box.addWidget(card)
        card, layout = panel()
        layout.addWidget(label("Sign-in for ordinary links", "heading"))
        layout.addWidget(
            label(
                "Only use your own authorized session. These settings are separate from Sniff Stream.",
                "muted",
                wrap=True,
            )
        )
        pair = QHBoxLayout()
        pair.addWidget(
            self._select(
                "cookie_mode",
                "Cookies",
                (("Off", "none"), ("From browser", "browser"), ("From file", "file")),
            )
        )
        pair.addWidget(
            self._select("cookie_browser", "Browser", [(b.capitalize(), b) for b in BROWSERS])
        )
        layout.addLayout(pair)
        layout.addWidget(
            field("Browser profile (optional)", self._control("cookie_browser_profile", QLineEdit()))
        )
        layout.addWidget(
            field(
                "Cookies file",
                self._control(
                    "cookie_file",
                    Browse("Cookies file", directory=False, filters="Cookies (*.txt);;All files (*)"),
                ),
            )
        )
        layout.addWidget(
            self._box("mimic_firefox", "Use the Firefox profile and yt-dlp’s Firefox request mode")
        )
        self.probe_ff = button("Check Firefox profile support", "link")
        self.probe_ff.clicked.connect(self._probe_profile)
        layout.addWidget(self.probe_ff)
        self.ff_status = label("", "muted", wrap=True)
        self.ff_status.hide()
        layout.addWidget(self.ff_status)
        box.addWidget(card)
        box.addStretch(1)

    def _probe_profile(self) -> None:
        if self._firefox:
            return
        self.probe_ff.setEnabled(False)
        self._firefox = task = FirefoxProbeWorker(self.cfg.resolved_ytdlp(), self)
        task.probed.connect(self._profile_result)
        task.finished.connect(self._profile_done)
        task.finished.connect(task.deleteLater)
        task.start()

    def _profile_result(self, result: FirefoxEnvStatus) -> None:
        self.ff_status.setText(result.detail)
        self.ff_status.setStyleSheet("color:#ffcb82" if result.has_warning else "color:#74e6ca")
        self.ff_status.show()

    def _profile_done(self) -> None:
        self.probe_ff.setEnabled(True)
        self._firefox = None

    def _processing(self) -> None:
        box = self._page("Processing")
        card, layout = panel()
        layout.addWidget(label("Temporary files", "heading"))
        layout.addWidget(self._box("use_temp_dir", "Stage downloads in a temporary folder"))
        layout.addWidget(
            self._control("temp_dir", Browse("Temporary folder", placeholder=default_temp_dir()))
        )
        layout.addWidget(
            label(
                "Each attempt has its own workspace. Leave staging off to use the destination drive throughout.",
                "muted",
                wrap=True,
            )
        )
        box.addWidget(card)
        card, layout = panel()
        layout.addWidget(label("Optional video processing", "heading"))
        layout.addWidget(self._box("fast_postprocess", "Skip optional processing for faster saves"))
        layout.addWidget(
            label(
                "The app combines merging and caption conversion when possible. Optional steps may require additional passes.",
                "muted",
                wrap=True,
            )
        )
        for key, name in (
            ("embed_metadata", "Embed title and metadata"),
            ("embed_chapters", "Embed chapters"),
            ("embed_thumbnail", "Embed cover art"),
            ("split_chapters", "Split chapters into files"),
            ("sponsorblock_remove", "Remove sponsor segments using SponsorBlock"),
        ):
            layout.addWidget(self._box(key, name))
        box.addWidget(card)
        box.addStretch(1)

    def _firefox_setup(self) -> None:
        box = self._page("Firefox")
        card, layout = panel(18, 12)
        layout.addWidget(label("Sniff Stream in Firefox", "heading"))
        self.companion = app_base_dir() / "extension"
        found = (self.companion / "manifest.json").is_file()
        firefox = find_firefox_executable()
        layout.addWidget(
            label(
                "Firefox found" if firefox else "Install Firefox to use Sniff Stream.",
                "accent" if firefox else "warning",
            )
        )
        layout.addWidget(
            label(
                "1.   In a regular Firefox window, open about:debugging#/runtime/this-firefox.",
                "field",
                wrap=True,
            )
        )
        row = QHBoxLayout()
        copy = button("Copy setup address")
        copy.clicked.connect(
            lambda: QApplication.clipboard().setText("about:debugging#/runtime/this-firefox")
        )
        row.addWidget(copy)
        browse = button("Open companion folder", "", FOLDER_OPEN_SVG)
        browse.setEnabled(found)
        browse.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.companion)))
        )
        row.addWidget(browse)
        row.addStretch(1)
        layout.addLayout(row)
        if not found:
            layout.addWidget(
                label(
                    "Extract the matching Firefox extension ZIP into a folder named extension beside the app.",
                    "warning",
                    wrap=True,
                )
            )
        layout.addWidget(
            label(
                "2.   Choose Load Temporary Add-on and open the companion’s manifest.json.",
                "field",
                wrap=True,
            )
        )
        layout.addWidget(
            label(
                "3.   In about:addons, select the companion and allow it to run in private windows.",
                "field",
                wrap=True,
            )
        )
        layout.addWidget(
            label(
                "4.   Paste a page link, click Sniff Stream and press Play in the private tab.",
                "field",
                wrap=True,
            )
        )
        layout.addWidget(
            label(
                "Reload the temporary add-on each time Firefox restarts. Older versions of the companion cannot connect to this app.",
                "muted",
                wrap=True,
            )
        )
        layout.addWidget(divider())
        layout.addWidget(
            self._box("close_capture_tab", "Close the paired tab after successful analysis")
        )
        layout.addWidget(
            label(
                "Only the paired tab is monitored. The app receives the selected stream link and page title, without browser cookies. A site may limit playback to its own player.",
                "muted",
                wrap=True,
            )
        )
        box.addWidget(card)
        box.addStretch(1)

    def _logs(self) -> None:
        page = QWidget()
        box = QVBoxLayout(page)
        row = QHBoxLayout()
        row.addWidget(label("Activity for this session", "heading"), 1)
        copy = button("Copy")
        copy.clicked.connect(self._copy)
        clear = button("Clear")
        clear.clicked.connect(self._clear)
        row.addWidget(copy)
        row.addWidget(clear)
        box.addLayout(row)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("code")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(MAX_LOG_LINES)
        self.log_view.setPlaceholderText("Download, conversion and tool checks will appear here.")
        self.log_view.setAccessibleName("Activity log")
        box.addWidget(self.log_view, 1)
        self.pages["Activity"] = self.tabs.addTab(page, "Activity")

    def append_log(self, text: str) -> None:
        self._pending_logs.append(redact_text(text))
        if not self._log_timer.isActive():
            self._log_timer.start()

    def _flush(self) -> None:
        if self._pending_logs:
            self.log_view.appendPlainText("\n".join(self._pending_logs))
            self._pending_logs.clear()

    def _clear(self) -> None:
        self._pending_logs.clear()
        self.log_view.clear()

    def _copy(self) -> None:
        self._flush()
        QApplication.clipboard().setText(self.log_view.toPlainText())

    def _sync(self) -> None:
        cfg = self.cfg
        settings = {
            "cookie_mode": not cfg.mimic_firefox,
            "cookie_browser": cfg.cookie_mode == "browser" and not cfg.mimic_firefox,
            "cookie_browser_profile": cfg.cookie_mode == "browser"
            and not cfg.mimic_firefox
            or cfg.mimic_firefox
            and cfg.cookie_browser == "firefox",
            "cookie_file": cfg.cookie_mode == "file" and not cfg.mimic_firefox,
            "temp_dir": cfg.use_temp_dir,
            "auto_analyze_clipboard": cfg.monitor_clipboard,
            "aria2c_connections": cfg.use_aria2c,
        }
        for key in (
            "embed_metadata",
            "embed_thumbnail",
            "embed_chapters",
            "split_chapters",
            "sponsorblock_remove",
        ):
            settings[key] = not cfg.fast_postprocess
        for key, enabled in settings.items():
            self.controls[key].setEnabled(enabled)

    def shutdown(self) -> None:
        self._probe_timer.stop()
        for task in (self._probe, self._firefox):
            if task:
                task.cancel()
