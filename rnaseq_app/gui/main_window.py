"""Top-level window: ties together setup, FASTQ intake, pipeline execution,
and results — the whole "drag files in, click a button, get Excel out"
experience this app exists for.

Design note on threading: pipelines run directly on the GUI thread. Each
subprocess step blocks via a *nested* Qt event loop (see
core/pipeline.py::wait_for_handle), which still pumps paint/input events —
so the window stays responsive (repaints, and the Cancel button click is
processed) even though run_pipeline() doesn't return until the whole
pipeline finishes or is cancelled. This avoids the real complexity of
moving QProcess objects across threads for an MVP; if pipelines grow long
job queues later, moving orchestration to a QThread is the natural next step.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from rnaseq_app.core import paths
from rnaseq_app.core.local_runner import LocalRunner
from rnaseq_app.core.pipeline import PipelineContext, run_pipeline
from rnaseq_app.core.sample_pairing import SamplePair
from rnaseq_app.core.steps_coverage import coverage_pipeline_steps
from rnaseq_app.core.steps_hla import hla_pipeline_steps, load_genotypes
from rnaseq_app.core.steps_qc import compute_qc_summary
from rnaseq_app.core.steps_tpm import tpm_pipeline_steps
from rnaseq_app.core.wsl_runner import WSLRunner
from rnaseq_app.gui.gene_coverage_panel import GeneCoveragePanel
from rnaseq_app.gui.hla_results_panel import HLAResultsPanel
from rnaseq_app.gui.log_console import LogConsole
from rnaseq_app.gui.pipeline_status_widget import PipelineStatusWidget
from rnaseq_app.gui.qc_panel import QCReportPanel
from rnaseq_app.gui.results_panel import ResultsPanel
from rnaseq_app.gui.sample_pairing_widget import SamplePairingWidget
from rnaseq_app.gui.setup_panel import SetupPanel

DEFAULT_DISTRO = "Ubuntu"


def _build_runner():
    if sys.platform == "win32":
        return WSLRunner(distro_name=DEFAULT_DISTRO)
    return LocalRunner()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("RNA-seq TPM + Gene Body Coverage")
        self.resize(1100, 750)

        self._runner = _build_runner()
        self._samples: list[SamplePair] = []
        self._cancel_flag = False
        self._current_handle = None
        self._pipeline_running = False

        self._output_dir = str(Path.home() / "Documents" / "RNAseqApp_Results")

        tabs = QTabWidget()
        self.setCentralWidget(tabs)

        tabs.addTab(self._build_setup_tab(), "1. Setup")
        tabs.addTab(self._build_run_tab(), "2. Run Pipeline")
        tabs.addTab(self._build_gene_tab(), "3. Gene of Interest")
        tabs.addTab(self._build_hla_tab(), "4. HLA Typing")
        tabs.addTab(self._build_qc_tab(), "5. QC Report")

    # ------------------------------------------------------------------
    # Setup tab
    # ------------------------------------------------------------------
    def _build_setup_tab(self) -> QWidget:
        self._setup_panel = SetupPanel()
        self._setup_panel.set_runner(self._runner)
        return self._setup_panel

    # ------------------------------------------------------------------
    # Run tab
    # ------------------------------------------------------------------
    def _build_run_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)

        self._pairing_widget = SamplePairingWidget()
        self._pairing_widget.pairs_changed.connect(self._on_pairs_changed)
        layout.addWidget(self._pairing_widget)

        config_row = QHBoxLayout()
        config_row.addWidget(QLabel("Results folder:"))
        self._output_dir_field = QLineEdit(self._output_dir)
        self._output_dir_field.editingFinished.connect(self._on_output_dir_changed)
        config_row.addWidget(self._output_dir_field)
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_output_dir)
        config_row.addWidget(browse_btn)
        config_row.addWidget(QLabel("Threads:"))
        self._threads_spin = QSpinBox()
        self._threads_spin.setRange(1, 32)
        self._threads_spin.setValue(4)
        config_row.addWidget(self._threads_spin)
        layout.addLayout(config_row)

        btn_row = QHBoxLayout()
        self._run_tpm_btn = QPushButton("Run TPM Quantification")
        self._run_tpm_btn.clicked.connect(self._on_run_tpm_clicked)
        btn_row.addWidget(self._run_tpm_btn)
        self._run_coverage_btn = QPushButton("Run Gene Body Coverage")
        self._run_coverage_btn.clicked.connect(self._on_run_coverage_clicked)
        btn_row.addWidget(self._run_coverage_btn)
        self._run_hla_btn = QPushButton("Run HLA Typing")
        self._run_hla_btn.clicked.connect(self._on_run_hla_clicked)
        btn_row.addWidget(self._run_hla_btn)
        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.clicked.connect(self._on_cancel_clicked)
        self._cancel_btn.setEnabled(False)
        btn_row.addWidget(self._cancel_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        self._status_widget = PipelineStatusWidget()
        self._log_console = LogConsole()
        # Status table above the log console: "what's happening" (clear,
        # glanceable) above "raw detail" (for troubleshooting).
        status_and_log = QSplitter()
        status_and_log.setOrientation(Qt.Orientation.Vertical)
        status_and_log.addWidget(self._status_widget)
        status_and_log.addWidget(self._log_console)
        status_and_log.setSizes([250, 300])
        layout.addWidget(status_and_log)

        self._results_panel = ResultsPanel()
        layout.addWidget(self._results_panel)

        return widget

    # ------------------------------------------------------------------
    # Gene-of-interest tab
    # ------------------------------------------------------------------
    def _build_gene_tab(self) -> QWidget:
        self._gene_panel = GeneCoveragePanel()
        self._gene_panel.set_context_provider(self._make_context_if_ready)
        return self._gene_panel

    # ------------------------------------------------------------------
    # HLA typing tab
    # ------------------------------------------------------------------
    def _build_hla_tab(self) -> QWidget:
        self._hla_results_panel = HLAResultsPanel()
        return self._hla_results_panel

    # ------------------------------------------------------------------
    # QC report tab
    # ------------------------------------------------------------------
    def _build_qc_tab(self) -> QWidget:
        self._qc_panel = QCReportPanel()
        return self._qc_panel

    # ------------------------------------------------------------------
    # Sample intake / config
    # ------------------------------------------------------------------
    def _on_pairs_changed(self, pairs: list[SamplePair]) -> None:
        self._samples = pairs

    def _browse_output_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose results folder", self._output_dir)
        if chosen:
            self._output_dir = chosen
            self._output_dir_field.setText(chosen)

    def _on_output_dir_changed(self) -> None:
        self._output_dir = self._output_dir_field.text().strip() or self._output_dir

    # ------------------------------------------------------------------
    # Pipeline execution
    # ------------------------------------------------------------------
    def _make_context(self) -> PipelineContext:
        work_dir = str(paths.intermediate_dir("default"))
        Path(work_dir).mkdir(parents=True, exist_ok=True)
        Path(self._output_dir).mkdir(parents=True, exist_ok=True)

        return PipelineContext(
            runner=self._runner,
            reference_dir=str(paths.reference_dir()),
            work_dir=work_dir,
            results_dir=self._output_dir,
            threads=self._threads_spin.value(),
            qc_min_mapping_rate=self._qc_panel.min_mapping_rate(),
            qc_min_pass_filter_rate=self._qc_panel.min_pass_filter_rate(),
            on_output=self._on_step_output,
            on_status=self._on_step_status,
            cancel_requested=lambda: self._cancel_flag,
            on_handle_started=self._on_handle_started,
        )

    def _make_context_if_ready(self) -> PipelineContext | None:
        if not self._output_dir:
            return None
        return self._make_context()

    def _on_step_output(self, step: str, sample: str, line: str) -> None:
        self._log_console.append_line(step, sample, line)

    def _on_step_status(self, step: str, sample: str, status: str) -> None:
        self._status_widget.update_status(step, sample, status)

    def _on_handle_started(self, handle) -> None:
        self._current_handle = handle

    def _on_run_tpm_clicked(self) -> None:
        self._run_pipeline(tpm_pipeline_steps(), "TPM quantification", on_finished=self._update_qc_results)

    def _on_run_coverage_clicked(self) -> None:
        self._run_pipeline(coverage_pipeline_steps(), "Gene body coverage")

    def _on_run_hla_clicked(self) -> None:
        self._run_pipeline(hla_pipeline_steps(), "HLA typing", on_finished=self._update_hla_results)

    def _run_pipeline(self, steps, label: str, on_finished=None) -> None:
        if self._pipeline_running:
            return
        if not self._samples:
            QMessageBox.warning(self, label, "Drag in at least one paired FASTQ sample first.")
            return

        step_names = [s.name for s in steps]
        self._status_widget.configure(step_names, [s.label for s in self._samples])
        self._log_console.append_plain(f"=== Starting {label} for {len(self._samples)} sample(s) ===")

        self._cancel_flag = False
        self._current_handle = None
        self._set_running(True)
        try:
            ctx = self._make_context()
            result = run_pipeline(ctx, self._samples, steps)
            if result.ok:
                self._log_console.append_plain(f"=== {label} completed successfully ===")
            else:
                self._log_console.append_plain(f"=== {label} finished with errors ===")
                for name, err in result.failed_global_steps.items():
                    self._log_console.append_plain(f"  [{name}] {err}")
                for sample_label, err in result.failed_samples.items():
                    self._log_console.append_plain(f"  [{sample_label}] {err}")
            self._results_panel.set_results_dir(self._output_dir)
            if on_finished is not None:
                on_finished(ctx)
        finally:
            self._set_running(False)

    def _update_hla_results(self, ctx: PipelineContext) -> None:
        genotypes = load_genotypes(ctx, self._samples)
        excel_path = Path(ctx.results_dir) / "HLA_Typing_results.xlsx"
        self._hla_results_panel.set_results(genotypes, excel_path)

    def _update_qc_results(self, ctx: PipelineContext) -> None:
        qc_df = compute_qc_summary(ctx, self._samples)
        excel_path = Path(ctx.results_dir) / "RNAseq_TPM_gene_level.xlsx"
        self._qc_panel.set_results(qc_df, excel_path, ctx, self._samples)

    def _on_cancel_clicked(self) -> None:
        self._cancel_flag = True
        if self._current_handle is not None and self._current_handle.is_running:
            self._current_handle.cancel()
        self._log_console.append_plain("Cancel requested — finishing current step, then stopping.")

    def _set_running(self, running: bool) -> None:
        self._pipeline_running = running
        self._run_tpm_btn.setEnabled(not running)
        self._run_coverage_btn.setEnabled(not running)
        self._run_hla_btn.setEnabled(not running)
        self._cancel_btn.setEnabled(running)
