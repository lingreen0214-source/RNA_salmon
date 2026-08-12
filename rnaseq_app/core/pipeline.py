"""Declarative pipeline runner: an ordered list of steps, each either
"global" (runs once, e.g. build the Salmon index) or "per-sample" (runs once
per dropped FASTQ pair, e.g. Salmon quant). Every step is idempotent via
``is_done()`` so re-running a pipeline after a partial/failed run only
redoes what's missing — mirroring the ``if [ ! -f ... ]`` checks already
used throughout the original bash scripts.

This module only depends on QtCore's QEventLoop (not any GUI widgets) to
bridge a CommandRunner's async signals into a simple blocking call for step
authors — see ``run_and_wait``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable

from PySide6.QtCore import QEventLoop

from rnaseq_app.core.runner import CommandRunner
from rnaseq_app.core.sample_pairing import SamplePair

# Status values reported via PipelineContext.on_status.
STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"  # already done from a previous run

GLOBAL = "-"  # sample_label used for global (non-per-sample) steps


class StepFailedError(RuntimeError):
    def __init__(self, step_name: str, sample_label: str, exit_code: int, tail_output: str):
        self.step_name = step_name
        self.sample_label = sample_label
        self.exit_code = exit_code
        self.tail_output = tail_output
        super().__init__(
            f"{step_name} ({sample_label}) failed with exit code {exit_code}:\n{tail_output}"
        )


@dataclass
class PipelineContext:
    runner: CommandRunner
    reference_dir: str
    work_dir: str  # intermediate outputs: salmon_index/, salmon_quant/, bam/, gene_body_coverage/
    results_dir: str  # final Excel outputs
    threads: int = 4
    # Sanity-check floors used by steps_qc.py's WriteQCSummary to flag
    # (not exclude) a sample — see core/steps_qc.py::compute_qc_summary.
    qc_min_mapping_rate: float = 50.0
    qc_min_pass_filter_rate: float = 70.0
    on_output: Callable[[str, str, str], None] = field(default=lambda step, sample, line: None)
    on_status: Callable[[str, str, str], None] = field(default=lambda step, sample, status: None)
    cancel_requested: Callable[[], bool] = field(default=lambda: False)
    # Called with each RunHandle right after it starts, so a GUI Cancel
    # button can call handle.cancel() to interrupt a step that's currently
    # blocked inside run_and_wait()/wait_for_handle()'s nested event loop —
    # checking cancel_requested() alone only takes effect *between* steps.
    on_handle_started: Callable[[object], None] = field(default=lambda handle: None)


def run_and_wait(
    ctx: PipelineContext,
    step_name: str,
    sample_label: str,
    cmd: list[str],
    cwd: str | None = None,
    tolerate_failure: bool = False,
) -> int:
    """Run ``cmd`` via ``ctx.runner``, streaming its output through
    ``ctx.on_output``, blocking (via a nested Qt event loop) until it
    finishes. Raises StepFailedError on non-zero exit unless
    ``tolerate_failure`` is set (e.g. RSeQC's optional R plotting step).
    Returns the process exit code.
    """
    handle = ctx.runner.run(cmd, cwd=cwd)
    return wait_for_handle(ctx, step_name, sample_label, handle, tolerate_failure=tolerate_failure)


def wait_for_handle(
    ctx: PipelineContext,
    step_name: str,
    sample_label: str,
    handle,
    tolerate_failure: bool = False,
) -> int:
    """Block (via a nested Qt event loop) until an already-started
    RunHandle finishes, streaming its output through ``ctx.on_output``.
    Used directly by steps that need ``runner.run_shell()`` (e.g. a shell
    pipe) instead of the plain-argv ``run_and_wait`` helper above.
    """
    tail_lines: list[str] = []

    def _on_line(line: str) -> None:
        ctx.on_output(step_name, sample_label, line)
        tail_lines.append(line)
        if len(tail_lines) > 40:
            del tail_lines[0]

    ctx.on_handle_started(handle)

    loop = QEventLoop()
    handle.output_line.connect(_on_line)
    handle.finished.connect(lambda _code: loop.quit())
    loop.exec()

    exit_code = handle.exit_code
    if exit_code != 0 and not tolerate_failure:
        raise StepFailedError(step_name, sample_label, exit_code, "\n".join(tail_lines))
    return exit_code


class GlobalStep(ABC):
    """A pipeline step that runs once, not per-sample (e.g. build index)."""

    name: str

    @abstractmethod
    def is_done(self, ctx: PipelineContext) -> bool: ...

    @abstractmethod
    def run(self, ctx: PipelineContext, samples: list[SamplePair]) -> None:
        """``samples`` is the full sample list — needed by aggregation
        steps that operate on whatever per-sample outputs exist on disk."""


class PerSampleStep(ABC):
    """A pipeline step that runs once per dropped FASTQ pair."""

    name: str

    @abstractmethod
    def is_done(self, ctx: PipelineContext, sample: SamplePair) -> bool: ...

    @abstractmethod
    def run(self, ctx: PipelineContext, sample: SamplePair) -> None: ...


@dataclass
class PipelineRunResult:
    failed_samples: dict[str, str] = field(default_factory=dict)  # label -> error message
    failed_global_steps: dict[str, str] = field(default_factory=dict)  # step name -> error message

    @property
    def ok(self) -> bool:
        return not self.failed_samples and not self.failed_global_steps


def run_pipeline(
    ctx: PipelineContext,
    samples: list[SamplePair],
    steps: list[GlobalStep | PerSampleStep],
) -> PipelineRunResult:
    """Execute steps in order.

    - A failed GlobalStep aborts the whole pipeline (downstream steps
      almost always hard-depend on it, e.g. the Salmon index).
    - A failed PerSampleStep only takes that one sample out of all
      subsequent per-sample steps; other samples and later global
      aggregation steps (which just work off whatever output files exist)
      continue.
    """
    result = PipelineRunResult()
    failed_labels: set[str] = set()

    for step in steps:
        if ctx.cancel_requested():
            break

        if isinstance(step, GlobalStep):
            if step.is_done(ctx):
                ctx.on_status(step.name, GLOBAL, STATUS_SKIPPED)
                continue
            ctx.on_status(step.name, GLOBAL, STATUS_RUNNING)
            try:
                step.run(ctx, samples)
            except StepFailedError as exc:
                ctx.on_status(step.name, GLOBAL, STATUS_FAILED)
                result.failed_global_steps[step.name] = str(exc)
                break
            ctx.on_status(step.name, GLOBAL, STATUS_DONE)
            continue

        # PerSampleStep
        for sample in samples:
            if sample.label in failed_labels:
                ctx.on_status(step.name, sample.label, STATUS_SKIPPED)
                continue
            if ctx.cancel_requested():
                break
            if step.is_done(ctx, sample):
                ctx.on_status(step.name, sample.label, STATUS_SKIPPED)
                continue
            ctx.on_status(step.name, sample.label, STATUS_RUNNING)
            try:
                step.run(ctx, sample)
            except StepFailedError as exc:
                ctx.on_status(step.name, sample.label, STATUS_FAILED)
                result.failed_samples[sample.label] = str(exc)
                failed_labels.add(sample.label)
                continue
            ctx.on_status(step.name, sample.label, STATUS_DONE)

    return result
