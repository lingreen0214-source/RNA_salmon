"""Tiny Qt-event-loop bridge shared by setup/tool_install.py and any other
non-pipeline code that needs to block on a RunHandle. Mirrors
core/pipeline.py's wait_for_handle but without requiring a PipelineContext
(setup runs before any pipeline exists)."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEventLoop

from rnaseq_app.core.runner import RunHandle


def run_and_block(
    handle: RunHandle, on_output: Callable[[str], None] = lambda line: None
) -> int:
    loop = QEventLoop()
    handle.output_line.connect(on_output)
    handle.finished.connect(lambda _code: loop.quit())
    loop.exec()
    return handle.exit_code
