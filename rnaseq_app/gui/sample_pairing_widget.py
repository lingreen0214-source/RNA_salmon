"""Drag-and-drop FASTQ intake: accepts files dropped from Explorer/Finder or
picked via a file dialog, auto-pairs R1/R2 by filename, and surfaces any
pairing ambiguity for the user to resolve rather than guessing — mis-paired
reads are a silent, severe correctness bug (see core/sample_pairing.py).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from rnaseq_app.core.sample_pairing import SamplePair, pair_fastq_files


class SamplePairingWidget(QWidget):
    pairs_changed = Signal(list)  # list[SamplePair]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)

        layout = QVBoxLayout(self)

        self._drop_hint = QLabel(
            "Drag paired FASTQ files here (*_R1_*.fastq.gz / *_R2_*.fastq.gz),\n"
            "or click 'Add Files...' below."
        )
        self._drop_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drop_hint.setStyleSheet(
            "border: 2px dashed #999; padding: 24px; color: #666; border-radius: 6px;"
        )
        layout.addWidget(self._drop_hint)

        btn_row = QHBoxLayout()
        add_btn = QPushButton("Add Files...")
        add_btn.clicked.connect(self._browse_files)
        clear_btn = QPushButton("Clear All")
        clear_btn.clicked.connect(self._clear)
        btn_row.addWidget(add_btn)
        btn_row.addWidget(clear_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(["Sample Label (editable)", "R1 file", "R2 file"])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self._table)

        self._warnings = QLabel("")
        self._warnings.setStyleSheet("color: #b00020;")
        self._warnings.setWordWrap(True)
        layout.addWidget(self._warnings)

        self._all_files: list[Path] = []
        self._pairs: list[SamplePair] = []
        self._updating_table = False

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        self._add_files(paths)

    def _browse_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "Select FASTQ files", "", "FASTQ files (*.fastq.gz *.fq.gz);;All files (*)"
        )
        self._add_files([Path(f) for f in files])

    def _add_files(self, paths: list[Path]) -> None:
        for p in paths:
            if p not in self._all_files:
                self._all_files.append(p)
        self._rebuild()

    def _clear(self) -> None:
        self._all_files = []
        self._rebuild()

    def _rebuild(self) -> None:
        result = pair_fastq_files(self._all_files)
        self._pairs = result.pairs

        self._updating_table = True
        self._table.setRowCount(len(result.pairs))
        for row, pair in enumerate(result.pairs):
            self._table.setItem(row, 0, QTableWidgetItem(pair.label))
            r1_item = QTableWidgetItem(pair.r1.name)
            r1_item.setFlags(r1_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            r2_item = QTableWidgetItem(pair.r2.name)
            r2_item.setFlags(r2_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self._table.setItem(row, 1, r1_item)
            self._table.setItem(row, 2, r2_item)
        self._updating_table = False

        warnings = []
        if result.unmatched:
            warnings.append(f"⚠ {len(result.unmatched)} file(s) are missing their R1/R2 partner and were skipped.")
        if result.ambiguous:
            warnings.append(
                f"⚠ {len(result.ambiguous)} group(s) have duplicate/ambiguous files — remove duplicates before running."
            )
        if result.unrecognized:
            warnings.append(
                f"⚠ {len(result.unrecognized)} file(s) don't look like paired FASTQ files and were ignored."
            )
        self._warnings.setText("\n".join(warnings))

        self.pairs_changed.emit(self._pairs)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating_table or item.column() != 0:
            return
        row = item.row()
        if 0 <= row < len(self._pairs):
            old = self._pairs[row]
            self._pairs[row] = SamplePair(label=item.text().strip() or old.label, r1=old.r1, r2=old.r2)
            self.pairs_changed.emit(self._pairs)

    def samples(self) -> list[SamplePair]:
        return list(self._pairs)
