"""Modal dialog for queuing multiple video URLs in one batch."""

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
    QVBoxLayout,
)

from app.constants import CONTAINERS, QUALITY_PRESETS
from app.core.validation import extract_urls_from_text


class BatchAddDialog(QDialog):
    """Lets the user paste multiple video URLs and queue them together."""

    def __init__(
        self,
        default_output_dir: str,
        default_container: str,
        default_embed_subs: bool,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Batch URLs")
        self.resize(540, 400)
        self._build_ui(default_output_dir, default_container, default_embed_subs)
        self._connect_signals()
        self._refresh_url_count()

    def _build_ui(
        self,
        default_output_dir: str,
        default_container: str,
        default_embed_subs: bool,
    ) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        layout.addWidget(QLabel("Paste video URLs (one per line):"))
        self.urls_edit = QPlainTextEdit()
        self.urls_edit.setPlaceholderText(
            "https://www.youtube.com/watch?v=...\n"
            "https://tver.jp/episodes/..."
        )
        layout.addWidget(self.urls_edit, 1)

        form = QFormLayout()
        form.setSpacing(8)

        self.quality_combo = QComboBox()
        for label, code in QUALITY_PRESETS:
            self.quality_combo.addItem(label, code)
        form.addRow("Quality Preset:", self.quality_combo)

        dir_row = QHBoxLayout()
        dir_row.setContentsMargins(0, 0, 0, 0)
        self.folder_edit = QLineEdit(default_output_dir)
        self.browse_btn = QPushButton("Browse")
        dir_row.addWidget(self.folder_edit, 1)
        dir_row.addWidget(self.browse_btn)
        form.addRow("Output Folder:", dir_row)

        self.container_combo = QComboBox()
        self.container_combo.addItems(list(CONTAINERS))
        idx = self.container_combo.findText(default_container)
        self.container_combo.setCurrentIndex(max(0, idx))
        self.container_combo.setFixedWidth(120)
        form.addRow("Container:", self.container_combo)

        self.embed_subs_chk = QCheckBox("Auto-embed available subtitles")
        self.embed_subs_chk.setChecked(default_embed_subs)
        form.addRow("", self.embed_subs_chk)
        layout.addLayout(form)

        footer = QHBoxLayout()
        self.count_lbl = QLabel("Detected 0 valid URL(s)")
        self.count_lbl.setProperty("muted", True)
        self.cancel_btn = QPushButton("Cancel")
        self.add_btn = QPushButton("Add to Downloads")
        footer.addWidget(self.count_lbl, 1)
        footer.addWidget(self.cancel_btn)
        footer.addWidget(self.add_btn)
        layout.addLayout(footer)

    def _connect_signals(self) -> None:
        self.urls_edit.textChanged.connect(self._refresh_url_count)
        self.browse_btn.clicked.connect(self._browse_folder)
        self.cancel_btn.clicked.connect(self.reject)
        self.add_btn.clicked.connect(self.accept)

    def _refresh_url_count(self) -> None:
        urls = self.selected_urls()
        self.count_lbl.setText(f"Detected {len(urls)} valid URL(s)")
        self.add_btn.setEnabled(bool(urls))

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

    def output_dir(self) -> str:
        return self.folder_edit.text().strip()

    def container(self) -> str:
        return self.container_combo.currentText()

    def embed_subtitles(self) -> bool:
        return self.embed_subs_chk.isChecked()
