"""Streaming log pane: shows raw tool output line-by-line as pipeline steps
run, prefixed with which step/sample it came from."""

from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QPlainTextEdit

_MAX_LINES = 5000


class LogConsole(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setMaximumBlockCount(_MAX_LINES)
        font = QFont("Consolas" if self._has_font("Consolas") else "Courier New")
        font.setPointSize(9)
        self.setFont(font)

    @staticmethod
    def _has_font(name: str) -> bool:
        from PySide6.QtGui import QFontDatabase

        return name in QFontDatabase.families()

    def append_line(self, step: str, sample: str, line: str) -> None:
        prefix = f"[{step}]" if sample == "-" else f"[{step} / {sample}]"
        self.appendPlainText(f"{prefix} {line}")
        scrollbar = self.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def append_plain(self, line: str) -> None:
        self.appendPlainText(line)
        scrollbar = self.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
