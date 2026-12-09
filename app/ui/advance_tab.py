"""Advance settings tab for cookies, network, post-processing, clipping, and CLI flags."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig
from app.constants import (
    BROWSERS,
    CONTAINERS,
    DEFAULT_CONCURRENT_FRAGMENTS,
    DEFAULT_SUBTITLE_LANGS,
    MAX_ARIA2_CONNECTIONS,
    MAX_CONCURRENT_FRAGMENTS,
)
from app.models import FirefoxEnvStatus


class AdvanceTab(QWidget):
    """Configuration tab for authentication, network, container/embedding, and clipping."""

    container_changed = Signal(str)
    settings_changed = Signal()
    mimic_firefox_toggled = Signal(bool)
    recheck_firefox_requested = Signal()

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self._config = config
        self._build_ui()
        self.load_from_config(config)
        self._connect_signals()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(10)

        layout.addWidget(self._build_cookie_group())
        layout.addWidget(self._build_network_group())
        layout.addWidget(self._build_postprocess_group())
        layout.addWidget(self._build_clip_group())
        layout.addWidget(self._build_extra_group())
        layout.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll)

    def _build_cookie_group(self) -> QGroupBox:
        cookie_grp = QGroupBox("Cookies && Authentication")
        cookie_form = QFormLayout(cookie_grp)
        cookie_form.setSpacing(8)

        self.cookie_mode_combo = QComboBox()
        self.cookie_mode_combo.addItem("None", "none")
        self.cookie_mode_combo.addItem("Import from Browser (--cookies-from-browser)", "browser")
        self.cookie_mode_combo.addItem("Cookies File (cookies.txt)", "file")
        cookie_form.addRow("Cookie Source:", self.cookie_mode_combo)

        browser_row = QHBoxLayout()
        browser_row.setContentsMargins(0, 0, 0, 0)
        self.cookie_browser_combo = QComboBox()
        self.cookie_browser_combo.addItems(list(BROWSERS))
        self.cookie_profile_edit = QLineEdit()
        self.cookie_profile_edit.setPlaceholderText("Profile name (optional, e.g. Default)")
        browser_row.addWidget(self.cookie_browser_combo, 1)
        browser_row.addWidget(self.cookie_profile_edit, 2)
        self._browser_row_widget = QWidget()
        self._browser_row_widget.setLayout(browser_row)
        cookie_form.addRow("Browser / Profile:", self._browser_row_widget)

        file_row = QHBoxLayout()
        file_row.setContentsMargins(0, 0, 0, 0)
        self.cookie_file_edit = QLineEdit()
        self.cookie_file_edit.setPlaceholderText("Path to Netscape cookies.txt file")
        self.cookie_browse_btn = QPushButton("Browse")
        file_row.addWidget(self.cookie_file_edit, 1)
        file_row.addWidget(self.cookie_browse_btn)
        self._file_row_widget = QWidget()
        self._file_row_widget.setLayout(file_row)
        cookie_form.addRow("Cookies File:", self._file_row_widget)

        self.mimic_firefox_chk = QCheckBox(
            "Mimic Firefox Session (--cookies-from-browser firefox --impersonate firefox --referer)"
        )
        cookie_form.addRow("", self.mimic_firefox_chk)

        ff_status_row = QHBoxLayout()
        ff_status_row.setContentsMargins(0, 0, 0, 0)
        self.firefox_status_lbl = QLabel("Checking Firefox & curl_cffi status...")
        self.firefox_status_lbl.setProperty("muted", True)
        self.firefox_status_lbl.setWordWrap(True)
        self.recheck_firefox_btn = QPushButton("Recheck")
        self.recheck_firefox_btn.setProperty("compact", True)
        ff_status_row.addWidget(self.firefox_status_lbl, 1)
        ff_status_row.addWidget(self.recheck_firefox_btn)
        cookie_form.addRow("Firefox Status:", ff_status_row)
        return cookie_grp

    def _build_network_group(self) -> QGroupBox:
        net_grp = QGroupBox("Network && Downloader")
        net_form = QFormLayout(net_grp)
        net_form.setSpacing(8)

        self.proxy_edit = QLineEdit()
        self.proxy_edit.setPlaceholderText("e.g. http://127.0.0.1:7890 or socks5://127.0.0.1:1080")
        net_form.addRow("Proxy URL:", self.proxy_edit)

        self.force_ipv4_chk = QCheckBox("Force IPv4 (--force-ipv4) — helps avoid VPN IPv6 leaks")
        net_form.addRow("", self.force_ipv4_chk)

        speed_row = QHBoxLayout()
        speed_row.setContentsMargins(0, 0, 0, 0)
        self.rate_limit_edit = QLineEdit()
        self.rate_limit_edit.setPlaceholderText("e.g. 5M, 500K (blank = unlimited)")
        self.concurrent_spin = QSpinBox()
        self.concurrent_spin.setRange(1, MAX_CONCURRENT_FRAGMENTS)
        self.concurrent_spin.setValue(DEFAULT_CONCURRENT_FRAGMENTS)
        self.concurrent_spin.setFixedWidth(70)
        speed_row.addWidget(self.rate_limit_edit, 1)
        speed_row.addWidget(QLabel("Concurrent Fragments:"))
        speed_row.addWidget(self.concurrent_spin)
        net_form.addRow("Rate Limit:", speed_row)

        aria_row = QHBoxLayout()
        aria_row.setContentsMargins(0, 0, 0, 0)
        self.use_aria2c_chk = QCheckBox("Use aria2c external downloader")
        self.aria2c_conn_spin = QSpinBox()
        self.aria2c_conn_spin.setRange(1, MAX_ARIA2_CONNECTIONS)
        self.aria2c_conn_spin.setValue(16)
        self.aria2c_conn_spin.setFixedWidth(70)
        aria_row.addWidget(self.use_aria2c_chk)
        aria_row.addStretch(1)
        aria_row.addWidget(QLabel("Connections:"))
        aria_row.addWidget(self.aria2c_conn_spin)
        net_form.addRow("External:", aria_row)
        return net_grp

    def _build_postprocess_group(self) -> QGroupBox:
        pp_grp = QGroupBox("Post-Processing && Embedding")
        pp_layout = QVBoxLayout(pp_grp)
        pp_layout.setSpacing(8)

        container_row = QHBoxLayout()
        container_row.addWidget(QLabel("Output Container Format:"))
        self.container_combo = QComboBox()
        self.container_combo.addItems(list(CONTAINERS))
        self.container_combo.setFixedWidth(120)
        container_row.addWidget(self.container_combo)
        container_row.addStretch(1)
        pp_layout.addLayout(container_row)

        self.fast_postprocess_chk = QCheckBox(
            "Fast Post-Processing (skip extra metadata/chapters/SponsorBlock/thumbnail passes)"
        )
        self.fast_postprocess_chk.setToolTip(
            "Each extra yt-dlp post-processor runs a separate full-file ffmpeg copy pass. "
            "Enable this to skip optional passes for maximum speed."
        )
        pp_layout.addWidget(self.fast_postprocess_chk)

        chk_grid = QGridLayout()
        chk_grid.setSpacing(8)
        self.embed_subs_chk = QCheckBox("Embed Subtitles (--embed-subs)")
        self.keep_external_subs_chk = QCheckBox("Keep external subtitle file")
        self.embed_thumb_chk = QCheckBox("Embed Thumbnail (+1 ffmpeg pass)")
        self.embed_meta_chk = QCheckBox("Embed Metadata (+1 ffmpeg pass)")
        self.embed_chapters_chk = QCheckBox("Embed Chapters (+1 ffmpeg pass)")
        self.split_chapters_chk = QCheckBox("Split Chapters into separate files")
        self.force_overwrite_chk = QCheckBox("Overwrite existing files")
        self.sponsorblock_chk = QCheckBox("SponsorBlock: Remove Sponsors (+1 pass)")

        checks = (
            (self.embed_subs_chk, 0, 0),
            (self.keep_external_subs_chk, 0, 1),
            (self.embed_thumb_chk, 1, 0),
            (self.embed_meta_chk, 1, 1),
            (self.embed_chapters_chk, 2, 0),
            (self.split_chapters_chk, 2, 1),
            (self.force_overwrite_chk, 3, 0),
            (self.sponsorblock_chk, 3, 1),
        )
        for chk, row, col in checks:
            chk_grid.addWidget(chk, row, col)
        pp_layout.addLayout(chk_grid)

        sub_lang_row = QHBoxLayout()
        sub_lang_row.addWidget(QLabel("Preferred Subtitle Languages:"))
        self.preferred_sub_langs_edit = QLineEdit()
        self.preferred_sub_langs_edit.setPlaceholderText(
            f"{DEFAULT_SUBTITLE_LANGS} (used for auto/batch subtitles)"
        )
        sub_lang_row.addWidget(self.preferred_sub_langs_edit, 1)
        pp_layout.addLayout(sub_lang_row)
        return pp_grp

    def _build_clip_group(self) -> QGroupBox:
        clip_grp = QGroupBox("Time-Range Clipping")
        clip_layout = QVBoxLayout(clip_grp)
        clip_layout.setSpacing(8)

        self.clip_enabled_chk = QCheckBox("Download only a specific time range (--download-sections)")
        clip_layout.addWidget(self.clip_enabled_chk)

        time_row = QHBoxLayout()
        self.clip_start_edit = QLineEdit()
        self.clip_start_edit.setPlaceholderText("00:00:00")
        self.clip_start_edit.setFixedWidth(110)
        self.clip_end_edit = QLineEdit()
        self.clip_end_edit.setPlaceholderText("00:05:00")
        self.clip_end_edit.setFixedWidth(110)
        self.force_keyframes_chk = QCheckBox("Force keyframes at cuts (more accurate, slower)")

        time_row.addWidget(QLabel("Start:"))
        time_row.addWidget(self.clip_start_edit)
        time_row.addSpacing(8)
        time_row.addWidget(QLabel("End:"))
        time_row.addWidget(self.clip_end_edit)
        time_row.addSpacing(12)
        time_row.addWidget(self.force_keyframes_chk)
        time_row.addStretch(1)
        clip_layout.addLayout(time_row)
        return clip_grp

    def _build_extra_group(self) -> QGroupBox:
        extra_grp = QGroupBox("Custom yt-dlp Arguments")
        extra_layout = QVBoxLayout(extra_grp)
        self.extra_args_edit = QLineEdit()
        self.extra_args_edit.setPlaceholderText("Optional extra flags, e.g. --geo-bypass --sleep-interval 2")
        extra_layout.addWidget(self.extra_args_edit)
        return extra_grp

    def _connect_signals(self) -> None:
        self.cookie_mode_combo.currentIndexChanged.connect(self._update_cookie_controls)
        self.cookie_browse_btn.clicked.connect(self._browse_cookie_file)
        self.mimic_firefox_chk.toggled.connect(self._on_mimic_firefox_toggled)
        self.recheck_firefox_btn.clicked.connect(self.recheck_firefox_requested.emit)
        self.clip_enabled_chk.toggled.connect(self._update_clip_controls)
        self.fast_postprocess_chk.toggled.connect(self._update_postprocess_controls)
        self.use_aria2c_chk.toggled.connect(self.aria2c_conn_spin.setEnabled)
        self.container_combo.currentTextChanged.connect(self.container_changed.emit)

        for widget in (
            self.cookie_mode_combo,
            self.cookie_browser_combo,
            self.container_combo,
        ):
            widget.currentIndexChanged.connect(lambda _i: self.settings_changed.emit())

        for edit in (
            self.cookie_profile_edit,
            self.cookie_file_edit,
            self.proxy_edit,
            self.rate_limit_edit,
            self.preferred_sub_langs_edit,
            self.extra_args_edit,
        ):
            edit.editingFinished.connect(self.settings_changed.emit)

        for chk in (
            self.force_ipv4_chk,
            self.use_aria2c_chk,
            self.fast_postprocess_chk,
            self.embed_subs_chk,
            self.keep_external_subs_chk,
            self.embed_thumb_chk,
            self.embed_meta_chk,
            self.embed_chapters_chk,
            self.split_chapters_chk,
            self.force_overwrite_chk,
            self.sponsorblock_chk,
        ):
            chk.toggled.connect(lambda _v: self.settings_changed.emit())

        self.aria2c_conn_spin.valueChanged.connect(lambda _v: self.settings_changed.emit())
        self.concurrent_spin.valueChanged.connect(lambda _v: self.settings_changed.emit())

    def load_from_config(self, cfg: AppConfig) -> None:
        idx = self.cookie_mode_combo.findData(cfg.cookie_mode)
        self.cookie_mode_combo.setCurrentIndex(max(0, idx))
        b_idx = self.cookie_browser_combo.findText(cfg.cookie_browser)
        self.cookie_browser_combo.setCurrentIndex(max(0, b_idx))
        self.cookie_profile_edit.setText(cfg.cookie_browser_profile)
        self.cookie_file_edit.setText(cfg.cookie_file)
        self.mimic_firefox_chk.setChecked(cfg.mimic_firefox)

        self.proxy_edit.setText(cfg.proxy)
        self.force_ipv4_chk.setChecked(cfg.force_ipv4)
        self.rate_limit_edit.setText(cfg.rate_limit)
        self.concurrent_spin.setValue(max(1, min(MAX_CONCURRENT_FRAGMENTS, cfg.concurrent_fragments)))
        self.use_aria2c_chk.setChecked(cfg.use_aria2c)
        self.aria2c_conn_spin.setValue(max(1, min(MAX_ARIA2_CONNECTIONS, cfg.aria2c_connections)))
        self.aria2c_conn_spin.setEnabled(cfg.use_aria2c)

        c_idx = self.container_combo.findText(cfg.default_container)
        self.container_combo.setCurrentIndex(max(0, c_idx))
        self.embed_subs_chk.setChecked(cfg.embed_subtitles)
        self.keep_external_subs_chk.setChecked(cfg.keep_external_subtitles)
        self.preferred_sub_langs_edit.setText(cfg.preferred_sub_langs)
        self.fast_postprocess_chk.setChecked(cfg.fast_postprocess)
        self.embed_thumb_chk.setChecked(cfg.embed_thumbnail)
        self.embed_meta_chk.setChecked(cfg.embed_metadata)
        self.embed_chapters_chk.setChecked(cfg.embed_chapters)
        self.split_chapters_chk.setChecked(cfg.split_chapters)
        self.force_overwrite_chk.setChecked(cfg.force_overwrite)
        self.sponsorblock_chk.setChecked(cfg.sponsorblock_remove)
        self.extra_args_edit.setText(cfg.extra_args)

        self.clip_enabled_chk.setChecked(False)
        self._update_cookie_controls()
        self._update_postprocess_controls(cfg.fast_postprocess)
        self._update_clip_controls(False)

    def save_to_config(self, cfg: AppConfig) -> None:
        cfg.cookie_mode = str(self.cookie_mode_combo.currentData() or "none")
        cfg.cookie_browser = self.cookie_browser_combo.currentText()
        cfg.cookie_browser_profile = self.cookie_profile_edit.text().strip()
        cfg.cookie_file = self.cookie_file_edit.text().strip()
        cfg.mimic_firefox = self.mimic_firefox_chk.isChecked()
        cfg.proxy = self.proxy_edit.text().strip()
        cfg.force_ipv4 = self.force_ipv4_chk.isChecked()
        cfg.rate_limit = self.rate_limit_edit.text().strip()
        cfg.concurrent_fragments = self.concurrent_spin.value()
        cfg.use_aria2c = self.use_aria2c_chk.isChecked()
        cfg.aria2c_connections = self.aria2c_conn_spin.value()
        cfg.default_container = self.container_combo.currentText()
        cfg.embed_subtitles = self.embed_subs_chk.isChecked()
        cfg.keep_external_subtitles = self.keep_external_subs_chk.isChecked()
        cfg.preferred_sub_langs = (
            self.preferred_sub_langs_edit.text().strip() or DEFAULT_SUBTITLE_LANGS
        )
        cfg.fast_postprocess = self.fast_postprocess_chk.isChecked()
        cfg.embed_thumbnail = self.embed_thumb_chk.isChecked()
        cfg.embed_metadata = self.embed_meta_chk.isChecked()
        cfg.embed_chapters = self.embed_chapters_chk.isChecked()
        cfg.split_chapters = self.split_chapters_chk.isChecked()
        cfg.force_overwrite = self.force_overwrite_chk.isChecked()
        cfg.sponsorblock_remove = self.sponsorblock_chk.isChecked()
        cfg.extra_args = self.extra_args_edit.text().strip()

    def set_container(self, container: str) -> None:
        idx = self.container_combo.findText(container)
        if idx >= 0:
            self.container_combo.blockSignals(True)
            self.container_combo.setCurrentIndex(idx)
            self.container_combo.blockSignals(False)

    def set_mimic_firefox_state(self, enabled: bool) -> None:
        self.mimic_firefox_chk.blockSignals(True)
        self.mimic_firefox_chk.setChecked(enabled)
        self.mimic_firefox_chk.blockSignals(False)
        self._update_cookie_controls()

    def set_firefox_env_status(self, status: FirefoxEnvStatus) -> None:
        self.firefox_status_lbl.setText(status.detail)
        self.firefox_status_lbl.setProperty("statusOk", not status.has_warning)
        self.firefox_status_lbl.setProperty(
            "statusWarn", status.impersonate_ready and status.has_warning
        )
        self.firefox_status_lbl.setProperty("statusErr", not status.impersonate_ready)
        self.firefox_status_lbl.style().unpolish(self.firefox_status_lbl)
        self.firefox_status_lbl.style().polish(self.firefox_status_lbl)

    def _on_mimic_firefox_toggled(self, checked: bool) -> None:
        self._update_cookie_controls()
        self.mimic_firefox_toggled.emit(checked)
        self.settings_changed.emit()

    def _update_cookie_controls(self) -> None:
        mimic = self.mimic_firefox_chk.isChecked()
        mode = self.cookie_mode_combo.currentData()
        self.cookie_mode_combo.setEnabled(not mimic)
        self._browser_row_widget.setEnabled((not mimic) and mode == "browser")
        self._file_row_widget.setEnabled((not mimic) and mode == "file")

    def _update_postprocess_controls(self, fast_enabled: bool) -> None:
        allow_extra = not fast_enabled
        for chk in (
            self.embed_thumb_chk,
            self.embed_meta_chk,
            self.embed_chapters_chk,
            self.split_chapters_chk,
            self.sponsorblock_chk,
        ):
            chk.setEnabled(allow_extra)

    def _update_clip_controls(self, enabled: bool) -> None:
        self.clip_start_edit.setEnabled(enabled)
        self.clip_end_edit.setEnabled(enabled)
        self.force_keyframes_chk.setEnabled(enabled)

    def _browse_cookie_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select cookies.txt",
            self.cookie_file_edit.text(),
            "Text Files (*.txt);;All Files (*.*)",
        )
        if path:
            self.cookie_file_edit.setText(path)
            self.settings_changed.emit()
