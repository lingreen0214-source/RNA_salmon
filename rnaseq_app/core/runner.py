"""Platform-agnostic abstraction for running long external commands
(salmon/hisat2/samtools/geneBody_coverage.py) without freezing the GUI.

Pipeline step code (see steps_tpm.py / steps_coverage.py /
steps_gene_coverage.py) should only ever talk to a ``CommandRunner`` — never
import QProcess or shell out to ``wsl.exe`` directly. That keeps the same
step classes usable from both LocalRunner (Mac) and WSLRunner (Windows).
"""

from __future__ import annotations

import shlex
from abc import ABC, abstractmethod
from typing import Callable

from PySide6.QtCore import QObject, QProcess, Signal


class RunHandle(QObject):
    """A handle to one running command. Emits ``output_line`` for each line
    of combined stdout/stderr as it arrives, and ``finished`` once with the
    process exit code (non-zero on failure, matching normal shell
    conventions).
    """

    output_line = Signal(str)
    finished = Signal(int)

    def __init__(
        self,
        process: QProcess,
        cancel_fn: Callable[[], None] | None = None,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._process = process
        self._cancel_fn = cancel_fn
        self._buffer = ""
        process.readyReadStandardOutput.connect(self._drain)
        process.readyReadStandardError.connect(self._drain)
        process.finished.connect(self._on_finished)

    def _drain(self) -> None:
        chunk = bytes(self._process.readAllStandardOutput())
        chunk += bytes(self._process.readAllStandardError())
        if not chunk:
            return
        text = chunk.decode("utf-8", errors="replace")
        self._buffer += text
        *complete_lines, self._buffer = self._buffer.split("\n")
        for line in complete_lines:
            self.output_line.emit(line)

    def _on_finished(self, exit_code: int, _exit_status) -> None:
        if self._buffer:
            self.output_line.emit(self._buffer)
            self._buffer = ""
        self.finished.emit(exit_code)

    @property
    def is_running(self) -> bool:
        return self._process.state() != QProcess.ProcessState.NotRunning

    @property
    def exit_code(self) -> int:
        return self._process.exitCode()

    def wait(self, timeout_ms: int = -1) -> int:
        """Block until the process finishes (only for use off the GUI
        thread / in tests — do not call this from the Qt event loop)."""
        self._process.waitForFinished(timeout_ms)
        return self.exit_code

    def cancel(self) -> None:
        if self._cancel_fn is not None:
            self._cancel_fn()
        else:
            self._process.kill()


class CommandRunner(ABC):
    """Runs a command line and streams its output. ``cmd[0]`` is always the
    tool name (e.g. ``"salmon"``) — the runner resolves it against whatever
    environment (native PATH on Mac, micromamba env inside WSL on Windows)
    it manages.

    Both platforms execute through a shell (bash) under the hood — Mac
    natively, Windows via ``wsl.exe``. ``run_shell`` is the primitive
    subclasses implement; ``run`` is a convenience for the common
    single-command case (no pipes) and quotes each argv element for you.
    """

    @abstractmethod
    def run_shell(self, script: str, cwd: str | None = None) -> RunHandle:
        """Start a raw shell command/pipeline (e.g. ``"hisat2 ... |
        samtools sort ..."``) with working directory ``cwd`` (in the app's
        own/native path form) and return a RunHandle streaming its output.
        Callers are responsible for shell-quoting any values they interpolate.
        """

    def run(self, cmd: list[str], cwd: str | None = None) -> RunHandle:
        """Start ``cmd`` (argv list, each element auto-quoted — no shell
        features like pipes/redirection) and return a RunHandle streaming
        its output. Use ``run_shell`` directly when you need a pipe."""
        script = shlex.join(cmd)
        return self.run_shell(script, cwd=cwd)

    @abstractmethod
    def to_native_path(self, path: str) -> str:
        """Translate a path from the app's own filesystem view into
        whatever form this runner's shell/tools expect (identity on Mac,
        ``/mnt/c/...`` translation on Windows/WSL)."""
