"""Single-screen window for the self-contained bundled Mac build: drag
FASTQ in, click Run, get an Excel file out. No Setup tab (the salmon
binary + reference index ship inside the .app — see
core/bundled_resources.py), no gene-body-coverage/WSL-only features —
those are out of scope for this variant. See gui/main_window.py for the
full-featured researcher build this deliberately does NOT replace.
"""

from __future__ import annotations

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
    QVBoxLayout,
    QWidget,
)

from rnaseq_app.core import paths
from rnaseq_app.core.bundled_resources import BundledResourceError, build_bundled_runner, ensure_bundled_reference
from rnaseq_app.core.pipeline import PipelineContext, run_pipeline
from rnaseq_app.core.sample_pairing import SamplePair
from rnaseq_app.core.steps_qc import compute_qc_summary
from rnaseq_app.core.steps_tpm import tpm_pipeline_steps
from rnaseq_app.gui.log_console import LogConsole
from rnaseq_app.gui.pipeline_status_widget import PipelineStatusWidget
from rnaseq_app.gui.results_panel import ResultsPanel
from rnaseq_app.gui.sample_pairing_widget import SamplePairingWidget


class SimpleMainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("RNAseq TPM")
        self.resize(900, 750)

        self._samples: list[SamplePair] = []
        self._cancel_flag = False
        self._current_handle = None
        self._pipeline_running = False
        self._output_dir = str(Path.home() / "Documents" / "RNAseqApp_TPM_Results")
        self._runner = build_bundled_runner()

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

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
        self._run_btn = QPushButton("Run")
        self._run_btn.clicked.connect(self._on_run_clicked)
        btn_row.addWidget(self._run_btn)
        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.clicked.connect(self._on_cancel_clicked)
        self._cancel_btn.setEnabled(False)
        btn_row.addWidget(self._cancel_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        self._status_widget = PipelineStatusWidget()
        self._log_console = LogConsole()
        status_and_log = QSplitter()
        status_and_log.setOrientation(Qt.Orientation.Vertical)
        status_and_log.addWidget(self._status_widget)
        status_and_log.addWidget(self._log_console)
        status_and_log.setSizes([200, 150])
        layout.addWidget(status_and_log)

        self._qc_summary_label = QLabel("")
        self._qc_summary_label.setWordWrap(True)
        layout.addWidget(self._qc_summary_label)

        self._results_panel = ResultsPanel()
        layout.addWidget(self._results_panel)

        self._verify_bundled_data()

    # ------------------------------------------------------------------
    # Startup: make sure the pre-baked salmon index/tx2gene cache this
    # build shipped with is actually present before letting the user run
    # anything against it.
    # ------------------------------------------------------------------
    def _verify_bundled_data(self) -> None:
        try:
            ensure_bundled_reference()
        except BundledResourceError as exc:
            QMessageBox.critical(
                self,
                "Missing bundled reference data",
                f"This build is missing data it should have shipped with:\n\n{exc}\n\n"
                "Please reinstall the app or contact whoever provided it.",
            )
            self._run_btn.setEnabled(False)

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
            on_output=self._on_step_output,
            on_status=self._on_step_status,
            cancel_requested=lambda: self._cancel_flag,
            on_handle_started=self._on_handle_started,
        )

    def _on_step_output(self, step: str, sample: str, line: str) -> None:
        self._log_console.append_line(step, sample, line)

    def _on_step_status(self, step: str, sample: str, status: str) -> None:
        self._status_widget.update_status(step, sample, status)

    def _on_handle_started(self, handle) -> None:
        self._current_handle = handle

    def _on_run_clicked(self) -> None:
        if self._pipeline_running:
            return
        if not self._samples:
            QMessageBox.warning(self, "Run", "Drag in at least one paired FASTQ sample first.")
            return

        steps = tpm_pipeline_steps()
        step_names = [s.name for s in steps]
        self._status_widget.configure(step_names, [s.label for s in self._samples])
        self._log_console.append_plain(f"=== Starting TPM quantification for {len(self._samples)} sample(s) ===")

        self._cancel_flag = False
        self._current_handle = None
        self._set_running(True)
        try:
            ctx = self._make_context()
            result = run_pipeline(ctx, self._samples, steps)
            if result.ok:
                self._log_console.append_plain("=== Done ===")
            else:
                self._log_console.append_plain("=== Finished with errors ===")
                for name, err in result.failed_global_steps.items():
                    self._log_console.append_plain(f"  [{name}] {err}")
                for sample_label, err in result.failed_samples.items():
                    self._log_console.append_plain(f"  [{sample_label}] {err}")
            self._results_panel.set_results_dir(self._output_dir)
            self._update_qc_summary(ctx)
        finally:
            self._set_running(False)

    def _update_qc_summary(self, ctx: PipelineContext) -> None:
        qc_df = compute_qc_summary(ctx, self._samples)
        if qc_df.empty:
            self._qc_summary_label.setText("")
            return
        n_pass = int((qc_df["QC_Status"] == "Pass").sum())
        self._qc_summary_label.setText(
            f"QC: {n_pass}/{len(qc_df)} sample(s) passed — see the QC_Summary sheet in the Excel "
            "output for details, and the QC_Reports folder for per-sample reports."
        )

    def _on_cancel_clicked(self) -> None:
        self._cancel_flag = True
        if self._current_handle is not None and self._current_handle.is_running:
            self._current_handle.cancel()
        self._log_console.append_plain("Cancel requested — finishing current step, then stopping.")

    def _set_running(self, running: bool) -> None:
        self._pipeline_running = running
        self._run_btn.setEnabled(not running)
        self._cancel_btn.setEnabled(running)
