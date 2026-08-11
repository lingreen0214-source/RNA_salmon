"""First-run setup tab: WSL2 status (Windows), one-click environment
install (micromamba + salmon/hisat2/samtools/RSeQC/R), and reference file
downloads. Everything here is safe to re-run — each step is idempotent.
"""

from __future__ import annotations

import platform
import sys
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QGroupBox, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

from rnaseq_app.core import paths
from rnaseq_app.core.wsl_detect import check_wsl_available
from rnaseq_app.gui.log_console import LogConsole
from rnaseq_app.setup.reference_download import ensure_all_references
from rnaseq_app.setup.tool_install import download_micromamba, install_environment, verify_environment


class SetupPanel(QWidget):
    environment_ready = Signal(str)  # emits env_bin_dir once install succeeds

    def __init__(self, parent=None):
        super().__init__(parent)
        self._runner = None

        layout = QVBoxLayout(self)

        self._platform_label = QLabel(self._platform_status_text())
        self._platform_label.setWordWrap(True)
        layout.addWidget(self._platform_label)

        env_group = QGroupBox("1. Install bioinformatics tools (one-time, ~10-15 min)")
        env_layout = QVBoxLayout(env_group)
        self._install_btn = QPushButton("Install / Check Environment")
        self._install_btn.clicked.connect(self._on_install_clicked)
        env_layout.addWidget(self._install_btn)
        self._env_status = QLabel("Not checked yet.")
        env_layout.addWidget(self._env_status)
        layout.addWidget(env_group)

        ref_group = QGroupBox("2. Download reference files (one-time, ~4.4GB total)")
        ref_layout = QVBoxLayout(ref_group)
        self._download_btn = QPushButton("Download Reference Files")
        self._download_btn.clicked.connect(self._on_download_clicked)
        ref_layout.addWidget(self._download_btn)
        self._download_progress = QProgressBar()
        self._download_progress.setRange(0, 100)
        ref_layout.addWidget(self._download_progress)
        note = QLabel("Requires internet access. Already-downloaded files are reused, never re-fetched silently.")
        note.setWordWrap(True)
        ref_layout.addWidget(note)
        layout.addWidget(ref_group)

        self._log = LogConsole()
        layout.addWidget(self._log)

        self._progress_bytes_seen = 0

    def set_runner(self, runner) -> None:
        self._runner = runner

    def _platform_status_text(self) -> str:
        if sys.platform == "win32":
            ok, msg = check_wsl_available()
            prefix = "✓" if ok else "✗"
            return f"Windows detected. {prefix} {msg}"
        return f"{platform.system()} detected — tools run natively (no WSL needed)."

    def _on_install_clicked(self) -> None:
        if self._runner is None:
            self._log.append_plain("ERROR: no command runner configured for this platform.")
            return

        self._install_btn.setEnabled(False)
        try:
            tools_dir = paths.tools_dir()
            micromamba_bin = tools_dir / "micromamba"
            is_windows = sys.platform == "win32"

            if not micromamba_bin.exists():
                self._log.append_plain("Downloading micromamba...")
                download_micromamba(tools_dir, is_windows, on_progress=self._on_micromamba_progress)
                self._log.append_plain("micromamba downloaded.")

            mamba_root = str(tools_dir / "mamba_root")
            env_bin_dir = install_environment(
                self._runner, str(micromamba_bin), mamba_root, on_output=self._log.append_plain
            )
            # Reconfigure the runner to resolve tools from the newly-built
            # env before verifying — the runner instance itself doesn't
            # change, just where it looks for salmon/hisat2/etc.
            self._runner.set_env_bin_dir(env_bin_dir)
            self.environment_ready.emit(env_bin_dir)

            self._env_status.setText("Verifying tools...")
            results = verify_environment(self._runner, on_output=self._log.append_plain)
            if all(results.values()):
                self._env_status.setText("All tools OK ✓")
            else:
                missing = [tool for tool, ok in results.items() if not ok]
                self._env_status.setText(f"Missing/failed: {', '.join(missing)} — see log below.")
        except Exception as exc:  # noqa: BLE001 — surface any setup failure to the user, don't crash the app
            self._log.append_plain(f"ERROR: {exc}")
            self._env_status.setText("Installation failed — see log below.")
        finally:
            self._install_btn.setEnabled(True)

    def _on_micromamba_progress(self, done: int, total: int | None) -> None:
        if total:
            self._download_progress.setValue(int(done / total * 100))

    def _on_download_clicked(self) -> None:
        self._download_btn.setEnabled(False)
        self._download_progress.setValue(0)
        try:

            def on_progress(label: str, done: int, total: int | None) -> None:
                if total:
                    self._download_progress.setValue(int(done / total * 100))

            ensure_all_references(
                paths.reference_dir(), on_progress=on_progress, on_output=self._log.append_plain
            )
            self._download_progress.setValue(100)
        except Exception as exc:  # noqa: BLE001
            self._log.append_plain(f"ERROR: {exc}")
        finally:
            self._download_btn.setEnabled(True)
