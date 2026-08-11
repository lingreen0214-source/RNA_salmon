"""Sample x pipeline-step status grid — gives a non-programmer a clear
"where are we" view instead of only a wall of scrolling log text, since
salmon/HISAT2/RSeQC don't expose reliable fine-grained progress percentages.
"""

from __future__ import annotations

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHeaderView, QTableWidget, QTableWidgetItem

from rnaseq_app.core.pipeline import GLOBAL, STATUS_DONE, STATUS_FAILED, STATUS_QUEUED, STATUS_RUNNING, STATUS_SKIPPED

_STATUS_DISPLAY = {
    STATUS_QUEUED: ("queued", QColor("#e0e0e0")),
    STATUS_RUNNING: ("running...", QColor("#fff3b0")),
    STATUS_DONE: ("done", QColor("#c8f7c5")),
    STATUS_FAILED: ("FAILED", QColor("#f7c5c5")),
    STATUS_SKIPPED: ("skipped", QColor("#d8e8f7")),
}

_GLOBAL_ROW_LABEL = "(overall)"


class PipelineStatusWidget(QTableWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._row_index: dict[str, int] = {}
        self._col_index: dict[str, int] = {}

    def configure(self, step_names: list[str], sample_labels: list[str]) -> None:
        row_labels = [_GLOBAL_ROW_LABEL] + list(sample_labels)
        self.setRowCount(len(row_labels))
        self.setColumnCount(len(step_names))
        self.setVerticalHeaderLabels(row_labels)
        self.setHorizontalHeaderLabels(step_names)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)

        self._row_index = {GLOBAL: 0}
        for i, label in enumerate(sample_labels, start=1):
            self._row_index[label] = i
        self._col_index = {name: i for i, name in enumerate(step_names)}

        for row in range(self.rowCount()):
            for col in range(self.columnCount()):
                self.setItem(row, col, QTableWidgetItem(""))

    def update_status(self, step_name: str, sample_label: str, status: str) -> None:
        row = self._row_index.get(sample_label)
        col = self._col_index.get(step_name)
        if row is None or col is None:
            return
        text, color = _STATUS_DISPLAY.get(status, (status, QColor("white")))
        item = self.item(row, col)
        if item is None:
            item = QTableWidgetItem()
            self.setItem(row, col, item)
        item.setText(text)
        item.setBackground(color)
