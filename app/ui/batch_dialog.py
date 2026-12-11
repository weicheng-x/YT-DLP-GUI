"""Two-step wizard dialog for queuing multiple video URLs in one batch."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.constants import (
    AUDIO_QUALITY_PRESETS,
    CONTAINERS,
    DEFAULT_SUBTITLE_LANGS,
    QUALITY_PRESETS,
)
from app.core.validation import extract_urls_from_text


class BatchAddDialog(QDialog):
    """Two-step wizard: Step 1 pastes & deduplicates URLs; Step 2 sets batch options."""

    def __init__(
        self,
        default_output_dir: str,
        default_container: str,
        default_embed_subs: bool,
        default_keep_ext_subs: bool = False,
        default_sub_langs: str = DEFAULT_SUBTITLE_LANGS,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Batch URLs")
        self.resize(560, 440)
        self._build_ui(
            default_output_dir,
            default_container,
            default_embed_subs,
            default_keep_ext_subs,
            default_sub_langs,
        )
        self._connect_signals()
        self._refresh_url_count()
        self._sync_option_states()

    def _build_ui(
        self,
        default_output_dir: str,
        default_container: str,
        default_embed_subs: bool,
        default_keep_ext_subs: bool,
        default_sub_langs: str,
    ) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.step_header = QLabel("Step 1 of 2 — Paste Video URLs")
        self.step_header.setStyleSheet("font-weight: 600; font-size: 14px; color: #FFFFFF;")
        layout.addWidget(self.step_header)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_step1_urls())
        self.stack.addWidget(
            self._build_step2_options(
                default_output_dir,
                default_container,
                default_embed_subs,
                default_keep_ext_subs,
                default_sub_langs,
            )
        )
        layout.addWidget(self.stack, 1)

        footer = QHBoxLayout()
        self.count_lbl = QLabel("Detected 0 unique valid URL(s)")
        self.count_lbl.setProperty("muted", True)
        self.back_btn = QPushButton("<- Back")
        self.back_btn.setProperty("secondary", True)
        self.back_btn.setVisible(False)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setProperty("secondary", True)
        self.next_btn = QPushButton("Next ->")
        self.add_btn = QPushButton("Add to Downloads")
        self.add_btn.setVisible(False)

        footer.addWidget(self.count_lbl, 1)
        footer.addWidget(self.back_btn)
        footer.addWidget(self.cancel_btn)
        footer.addWidget(self.next_btn)
        footer.addWidget(self.add_btn)
        layout.addLayout(footer)

    def _build_step1_urls(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        v.addWidget(QLabel("Paste video URLs (one per line; duplicates are removed automatically):"))
        self.urls_edit = QPlainTextEdit()
        self.urls_edit.setPlaceholderText(
            "https://www.youtube.com/watch?v=...\n"
            "https://tver.jp/episodes/..."
        )
        v.addWidget(self.urls_edit, 1)
        return page

    def _build_step2_options(
        self,
        default_output_dir: str,
        default_container: str,
        default_embed_subs: bool,
        default_keep_ext_subs: bool,
        default_sub_langs: str,
    ) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 4, 0, 0)
        v.setSpacing(10)

        note = QLabel("These options will be applied to every URL in this batch (fast queuing).")
        note.setProperty("muted", True)
        v.addWidget(note)

        form = QFormLayout()
        form.setSpacing(10)

        self.quality_combo = QComboBox()
        for label, code in QUALITY_PRESETS:
            self.quality_combo.addItem(label, code)
        form.addRow("Video Quality:", self.quality_combo)

        self.audio_combo = QComboBox()
        for label, code in AUDIO_QUALITY_PRESETS:
            self.audio_combo.addItem(label, code)
        form.addRow("Audio Quality:", self.audio_combo)

        sub_box = QVBoxLayout()
        sub_box.setContentsMargins(0, 0, 0, 0)
        sub_box.setSpacing(6)
        self.download_subs_chk = QCheckBox("Download available subtitles")
        self.download_subs_chk.setChecked(True)
        self.embed_subs_chk = QCheckBox("Soft-embed subtitles into video")
        self.embed_subs_chk.setChecked(default_embed_subs)
        self.keep_ext_subs_chk = QCheckBox("Keep external .vtt / .srt files after embedding")
        self.keep_ext_subs_chk.setChecked(default_keep_ext_subs)

        langs_row = QHBoxLayout()
        langs_row.setContentsMargins(0, 0, 0, 0)
        langs_row.setSpacing(6)
        langs_row.addWidget(QLabel("Languages:"))
        self.sub_langs_edit = QLineEdit(default_sub_langs.strip() or DEFAULT_SUBTITLE_LANGS)
        self.sub_langs_edit.setPlaceholderText(f"{DEFAULT_SUBTITLE_LANGS} (e.g. ja,en)")
        langs_row.addWidget(self.sub_langs_edit, 1)

        self.sub_mode_hint = QLabel("")
        self.sub_mode_hint.setProperty("muted", True)
        self.sub_mode_hint.setWordWrap(True)

        sub_box.addWidget(self.download_subs_chk)
        sub_box.addWidget(self.embed_subs_chk)
        sub_box.addWidget(self.keep_ext_subs_chk)
        sub_box.addLayout(langs_row)
        sub_box.addWidget(self.sub_mode_hint)
        form.addRow("Subtitles:", sub_box)

        self.container_combo = QComboBox()
        self.container_combo.addItems(list(CONTAINERS))
        idx = self.container_combo.findText(default_container)
        self.container_combo.setCurrentIndex(max(0, idx))
        self.container_combo.setFixedWidth(120)
        form.addRow("Container:", self.container_combo)

        dir_row = QHBoxLayout()
        dir_row.setContentsMargins(0, 0, 0, 0)
        self.folder_edit = QLineEdit(default_output_dir)
        self.browse_btn = QPushButton("Browse")
        dir_row.addWidget(self.folder_edit, 1)
        dir_row.addWidget(self.browse_btn)
        form.addRow("Output Folder:", dir_row)

        v.addLayout(form)
        v.addStretch(1)
        return page

    def _connect_signals(self) -> None:
        self.urls_edit.textChanged.connect(self._refresh_url_count)
        self.quality_combo.currentIndexChanged.connect(self._sync_option_states)
        self.download_subs_chk.toggled.connect(self._sync_option_states)
        self.embed_subs_chk.toggled.connect(self._sync_option_states)
        self.keep_ext_subs_chk.toggled.connect(self._sync_option_states)
        self.browse_btn.clicked.connect(self._browse_folder)
        self.next_btn.clicked.connect(self._go_to_step2)
        self.back_btn.clicked.connect(self._go_to_step1)
        self.cancel_btn.clicked.connect(self.reject)
        self.add_btn.clicked.connect(self.accept)

    def _go_to_step1(self) -> None:
        self.stack.setCurrentIndex(0)
        self.step_header.setText("Step 1 of 2 — Paste Video URLs")
        self.back_btn.setVisible(False)
        self.next_btn.setVisible(True)
        self.add_btn.setVisible(False)
        self._refresh_url_count()

    def _go_to_step2(self) -> None:
        urls = self.selected_urls()
        if not urls:
            return
        self.stack.setCurrentIndex(1)
        self.step_header.setText(f"Step 2 of 2 — Batch Download Options ({len(urls)} URL(s))")
        self.back_btn.setVisible(True)
        self.next_btn.setVisible(False)
        self.add_btn.setVisible(True)
        self._sync_option_states()

    def _refresh_url_count(self) -> None:
        urls = self.selected_urls()
        self.count_lbl.setText(f"Detected {len(urls)} unique valid URL(s)")
        self.next_btn.setEnabled(bool(urls))
        self.add_btn.setEnabled(bool(urls))

    def _sync_option_states(self) -> None:
        is_audio_only = self.quality_preset() == "audio"
        if is_audio_only and self.audio_quality_preset() == "none":
            self.audio_combo.setCurrentIndex(0)
        none_idx = self.audio_combo.findData("none")
        if none_idx >= 0:
            model = self.audio_combo.model()
            if hasattr(model, "item"):
                item = model.item(none_idx)
                if item is not None:
                    item.setEnabled(not is_audio_only)
        self.container_combo.setEnabled(not is_audio_only)

        dl_subs = self.download_subs_chk.isChecked()
        self.sub_langs_edit.setEnabled(dl_subs)
        self.embed_subs_chk.setEnabled(dl_subs and not is_audio_only)
        self.keep_ext_subs_chk.setEnabled(
            dl_subs and not is_audio_only and self.embed_subs_chk.isChecked()
        )
        if not dl_subs:
            self.sub_mode_hint.setText("No subtitles will be downloaded.")
        elif is_audio_only or not self.embed_subs_chk.isChecked():
            self.sub_mode_hint.setText(
                "External .vtt / .srt subtitle files will be saved to the output folder."
            )
        elif self.keep_ext_subs_chk.isChecked():
            self.sub_mode_hint.setText(
                "Subtitles will be soft-embedded and also saved as external .vtt / .srt files."
            )
        else:
            self.sub_mode_hint.setText(
                "Subtitles will be soft-embedded into the video (temp subtitle files removed)."
            )

    def _browse_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Select Output Folder", self.folder_edit.text()
        )
        if folder:
            self.folder_edit.setText(folder)

    def selected_urls(self) -> list[str]:
        return extract_urls_from_text(self.urls_edit.toPlainText())

    def quality_preset(self) -> str:
        return str(self.quality_combo.currentData() or "best")

    def audio_quality_preset(self) -> str:
        preset = str(self.audio_combo.currentData() or "best")
        if self.quality_preset() == "audio" and preset == "none":
            return "best"
        return preset

    def download_subtitles(self) -> bool:
        return self.download_subs_chk.isChecked()

    def embed_subtitles(self) -> bool:
        return (
            self.quality_preset() != "audio"
            and self.download_subs_chk.isChecked()
            and self.embed_subs_chk.isChecked()
        )

    def keep_external_subtitles(self) -> bool:
        return self.embed_subtitles() and self.keep_ext_subs_chk.isChecked()

    def subtitle_langs(self) -> str:
        return self.sub_langs_edit.text().strip() or DEFAULT_SUBTITLE_LANGS

    def output_dir(self) -> str:
        return self.folder_edit.text().strip()

    def container(self) -> str:
        return self.container_combo.currentText()
