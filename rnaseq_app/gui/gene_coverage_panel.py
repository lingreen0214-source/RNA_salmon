"""Part C tab: coverage for a user-chosen list of genes, reusing whatever
BAM files the main coverage pipeline already produced."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from rnaseq_app.core.pipeline import PipelineContext
from rnaseq_app.core.steps_gene_coverage import run_gene_of_interest_coverage
from rnaseq_app.gui.log_console import LogConsole


class GeneCoveragePanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._ctx_provider: Callable[[], PipelineContext | None] | None = None

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Gene symbols (space-separated, e.g. TP53 EGFR MYC CDH1 EPCAM):"))
        self._gene_input = QLineEdit()
        layout.addWidget(self._gene_input)

        run_row = QHBoxLayout()
        self._run_btn = QPushButton("Run Gene Coverage")
        self._run_btn.clicked.connect(self._on_run_clicked)
        run_row.addWidget(self._run_btn)
        run_row.addStretch()
        layout.addLayout(run_row)

        note = QLabel("Requires the gene body coverage pipeline to have already aligned your samples (produces bam/*.sorted.bam).")
        note.setWordWrap(True)
        layout.addWidget(note)

        self._log = LogConsole()
        layout.addWidget(self._log)

    def set_context_provider(self, provider: Callable[[], PipelineContext | None]) -> None:
        self._ctx_provider = provider

    def _on_run_clicked(self) -> None:
        if self._ctx_provider is None:
            return
        ctx = self._ctx_provider()
        if ctx is None:
            self._log.append_plain("Set up the environment and choose an output folder first.")
            return

        genes_text = self._gene_input.text().strip()
        if not genes_text:
            self._log.append_plain("Enter at least one gene symbol.")
            return
        genes = genes_text.split()

        bam_dir = Path(ctx.work_dir) / "bam"
        bam_files = sorted(bam_dir.glob("*.sorted.bam"))
        if not bam_files:
            self._log.append_plain(f"No aligned BAM files found in {bam_dir} — run the coverage pipeline first.")
            return

        self._run_btn.setEnabled(False)
        try:
            out_path = run_gene_of_interest_coverage(ctx, genes, bam_files, on_output=self._log.append_plain)
            self._log.append_plain(f"Done! Saved: {out_path}")
        except Exception as exc:  # noqa: BLE001 — surface to the user instead of crashing
            self._log.append_plain(f"ERROR: {exc}")
        finally:
            self._run_btn.setEnabled(True)
