"""Shows produced Excel/CSV files after a pipeline run and lets the user
open them (or the whole results folder) with one click — the "Excel pops
out" payoff the whole app exists for."""

from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def _clear_layout(layout: QLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget:
            widget.deleteLater()
        elif item.layout():
            _clear_layout(item.layout())


class ResultsPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._results_dir: Path | None = None

        layout = QVBoxLayout(self)
        self._title = QLabel("No results yet.")
        layout.addWidget(self._title)

        self._file_buttons_layout = QVBoxLayout()
        layout.addLayout(self._file_buttons_layout)

        open_folder_row = QHBoxLayout()
        self._open_folder_btn = QPushButton("Open results folder")
        self._open_folder_btn.clicked.connect(self._open_folder)
        self._open_folder_btn.setEnabled(False)
        open_folder_row.addWidget(self._open_folder_btn)
        open_folder_row.addStretch()
        layout.addLayout(open_folder_row)

    def set_results_dir(self, results_dir: str | Path) -> None:
        self._results_dir = Path(results_dir)
        self._open_folder_btn.setEnabled(self._results_dir.exists())
        self.refresh()

    def refresh(self) -> None:
        _clear_layout(self._file_buttons_layout)

        if not self._results_dir or not self._results_dir.exists():
            self._title.setText("No results yet.")
            return

        excel_files = sorted(self._results_dir.glob("*.xlsx"))
        qc_reports = sorted(self._results_dir.glob("QC_Reports/*.html"))
        if not excel_files and not qc_reports:
            self._title.setText(f"No Excel output yet in {self._results_dir}")
            return

        self._title.setText(f"Results in {self._results_dir}:")
        for f in excel_files:
            row = QHBoxLayout()
            open_btn = QPushButton(f"Open {f.name}")
            open_btn.clicked.connect(lambda checked=False, path=f: self._open_file(path))
            row.addWidget(open_btn)
            save_as_btn = QPushButton("Save a copy as...")
            save_as_btn.clicked.connect(lambda checked=False, path=f: self._save_copy_as(path))
            row.addWidget(save_as_btn)
            row.addStretch()
            self._file_buttons_layout.addLayout(row)
        for f in qc_reports:
            row = QHBoxLayout()
            open_btn = QPushButton(f"Open {f.name}")
            open_btn.clicked.connect(lambda checked=False, path=f: self._open_file(path))
            row.addWidget(open_btn)
            row.addStretch()
            self._file_buttons_layout.addLayout(row)

    def _open_folder(self) -> None:
        if self._results_dir:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._results_dir)))

    def _open_file(self, path: Path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _save_copy_as(self, path: Path) -> None:
        dest, _ = QFileDialog.getSaveFileName(
            self, f"Save a copy of {path.name}", str(Path.home() / path.name), "Excel files (*.xlsx)"
        )
        if not dest:
            return
        try:
            shutil.copy2(path, dest)
        except OSError as exc:
            QMessageBox.critical(self, "Save failed", f"Could not save a copy:\n{exc}")
