"""HLA genotype results view: a real per-sample x per-locus table (not just
a generic file-link list) plus Excel open/save-copy buttons — the "nicer
UI" this tab exists to provide."""

from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from rnaseq_app.core.steps_hla import DEFAULT_HLA_GENES

_ALT_ROW_COLOR = QColor("#eff3fa")
_HEADER_COLOR = QColor("#2f5496")


class HLAResultsPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._excel_path: Path | None = None

        layout = QVBoxLayout(self)

        self._title = QLabel("No HLA typing results yet — run the pipeline above first.")
        self._title.setWordWrap(True)
        layout.addWidget(self._title)

        self._table = QTableWidget()
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.verticalHeader().setVisible(False)
        headers = ["Sample"] + [f"HLA-{gene}" for gene in DEFAULT_HLA_GENES]
        self._table.setColumnCount(len(headers))
        self._table.setHorizontalHeaderLabels(headers)
        layout.addWidget(self._table)

        btn_row = QHBoxLayout()
        self._open_excel_btn = QPushButton("Open Excel")
        self._open_excel_btn.clicked.connect(self._open_excel)
        self._open_excel_btn.setEnabled(False)
        btn_row.addWidget(self._open_excel_btn)
        self._save_copy_btn = QPushButton("Save a copy as...")
        self._save_copy_btn.clicked.connect(self._save_copy_as)
        self._save_copy_btn.setEnabled(False)
        btn_row.addWidget(self._save_copy_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

    def set_results(self, genotypes: dict[str, dict[str, list[str]]], excel_path: Path | None) -> None:
        """``genotypes`` is ``{sample_label: {locus: [allele1, allele2]}}``
        — the same shape ``core/steps_hla.py::load_genotypes`` returns."""
        self._excel_path = excel_path if excel_path and excel_path.exists() else None
        self._open_excel_btn.setEnabled(self._excel_path is not None)
        self._save_copy_btn.setEnabled(self._excel_path is not None)

        if not genotypes:
            self._title.setText("No HLA typing results yet — run the pipeline above first.")
            self._table.setRowCount(0)
            return

        self._title.setText(f"HLA genotypes for {len(genotypes)} sample(s):")
        self._table.setRowCount(len(genotypes))
        for row, (sample_label, genotype) in enumerate(sorted(genotypes.items())):
            self._set_cell(row, 0, sample_label, bold=True)
            for col, gene in enumerate(DEFAULT_HLA_GENES, start=1):
                calls = genotype.get(gene) or []
                text = " / ".join(calls) if calls else "—"
                self._set_cell(row, col, text)
        self._table.resizeRowsToContents()

    def _set_cell(self, row: int, col: int, text: str, bold: bool = False) -> None:
        item = QTableWidgetItem(text)
        if bold:
            font = QFont()
            font.setBold(True)
            item.setFont(font)
        if row % 2 == 1:
            item.setBackground(_ALT_ROW_COLOR)
        self._table.setItem(row, col, item)

    def _open_excel(self) -> None:
        if self._excel_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._excel_path)))

    def _save_copy_as(self) -> None:
        if not self._excel_path:
            return
        dest, _ = QFileDialog.getSaveFileName(
            self, "Save a copy of HLA_Typing_results.xlsx",
            str(Path.home() / self._excel_path.name), "Excel files (*.xlsx)",
        )
        if not dest:
            return
        try:
            shutil.copy2(self._excel_path, dest)
        except OSError as exc:
            QMessageBox.critical(self, "Save failed", f"Could not save a copy:\n{exc}")
