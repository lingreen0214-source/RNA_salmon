"""QC report tab: per-sample table (mapping rate / pass-filter rate /
duplication / genes detected / Pass-Fail) fed by
core/steps_qc.py::compute_qc_summary, plus adjustable Pass/Fail
thresholds and a way to open each sample's fastp HTML report. Mirrors
gui/hla_results_panel.py's table + Open Excel + Save-a-copy layout."""

from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QDoubleSpinBox,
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

from rnaseq_app.core.pipeline import PipelineContext
from rnaseq_app.core.sample_pairing import SamplePair
from rnaseq_app.core.steps_qc import qc_report_dest_path

_FAIL_ROW_COLOR = QColor("#f7c5c5")
_TABLE_HEADERS = [
    "Sample",
    "Mapping Rate %",
    "Reads Passed Filter %",
    "Duplication %",
    "Genes Detected",
    "Status",
    "Reason",
    "",
]


class QCReportPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._excel_path: Path | None = None
        self._sample_html_paths: dict[str, Path] = {}

        layout = QVBoxLayout(self)

        threshold_row = QHBoxLayout()
        threshold_row.addWidget(QLabel("Min mapping rate %:"))
        self._min_mapping_rate = QDoubleSpinBox()
        self._min_mapping_rate.setRange(0, 100)
        self._min_mapping_rate.setValue(50.0)
        threshold_row.addWidget(self._min_mapping_rate)
        threshold_row.addWidget(QLabel("Min reads passed filter %:"))
        self._min_pass_filter_rate = QDoubleSpinBox()
        self._min_pass_filter_rate.setRange(0, 100)
        self._min_pass_filter_rate.setValue(70.0)
        threshold_row.addWidget(self._min_pass_filter_rate)
        threshold_row.addStretch()
        layout.addLayout(threshold_row)

        self._title = QLabel("No QC results yet — run TPM quantification above first.")
        self._title.setWordWrap(True)
        layout.addWidget(self._title)

        self._table = QTableWidget()
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setColumnCount(len(_TABLE_HEADERS))
        self._table.setHorizontalHeaderLabels(_TABLE_HEADERS)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.verticalHeader().setVisible(False)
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

    def min_mapping_rate(self) -> float:
        return self._min_mapping_rate.value()

    def min_pass_filter_rate(self) -> float:
        return self._min_pass_filter_rate.value()

    def set_results(
        self,
        qc_df: pd.DataFrame,
        excel_path: Path | None,
        ctx: PipelineContext,
        samples: list[SamplePair],
    ) -> None:
        self._excel_path = excel_path if excel_path and excel_path.exists() else None
        self._open_excel_btn.setEnabled(self._excel_path is not None)
        self._save_copy_btn.setEnabled(self._excel_path is not None)
        self._sample_html_paths = {
            sample.label: qc_report_dest_path(ctx, sample) for sample in samples
        }

        if qc_df.empty:
            self._title.setText("No QC results yet — run TPM quantification above first.")
            self._table.setRowCount(0)
            return

        n_pass = int((qc_df["QC_Status"] == "Pass").sum())
        self._title.setText(f"QC summary: {n_pass}/{len(qc_df)} sample(s) passed.")

        self._table.setRowCount(len(qc_df))
        for row, record in enumerate(qc_df.to_dict("records")):
            is_fail = record["QC_Status"] == "Fail"
            self._set_cell(row, 0, record["Sample"], is_fail)
            self._set_cell(row, 1, _fmt(record["Mapping_Rate_%"]), is_fail)
            self._set_cell(row, 2, _fmt(record["Reads_Passed_Filter_%"]), is_fail)
            self._set_cell(row, 3, _fmt(record["Duplication_%"]), is_fail)
            self._set_cell(row, 4, "" if record["Genes_Detected"] is None else str(record["Genes_Detected"]), is_fail)
            self._set_cell(row, 5, record["QC_Status"], is_fail)
            self._set_cell(row, 6, record["Failure_Reasons"], is_fail)

            html_path = self._sample_html_paths.get(record["Sample"])
            btn = QPushButton("Open report")
            btn.setEnabled(bool(html_path and html_path.exists()))
            btn.clicked.connect(lambda checked=False, p=html_path: self._open_report(p))
            self._table.setCellWidget(row, 7, btn)
        self._table.resizeRowsToContents()

    def _set_cell(self, row: int, col: int, text: str, is_fail: bool) -> None:
        item = QTableWidgetItem(text)
        if is_fail:
            item.setBackground(_FAIL_ROW_COLOR)
        self._table.setItem(row, col, item)

    def _open_report(self, html_path: Path | None) -> None:
        if html_path and html_path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(html_path)))

    def _open_excel(self) -> None:
        if self._excel_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._excel_path)))

    def _save_copy_as(self) -> None:
        if not self._excel_path:
            return
        dest, _ = QFileDialog.getSaveFileName(
            self, f"Save a copy of {self._excel_path.name}",
            str(Path.home() / self._excel_path.name), "Excel files (*.xlsx)",
        )
        if not dest:
            return
        try:
            shutil.copy2(self._excel_path, dest)
        except OSError as exc:
            QMessageBox.critical(self, "Save failed", f"Could not save a copy:\n{exc}")


def _fmt(value: float | None) -> str:
    return "" if value is None or pd.isna(value) else f"{value:.1f}"
