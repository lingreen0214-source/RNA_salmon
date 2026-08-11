"""Tests for the generic pipeline runner using fake steps (no real
subprocess/Qt process involved) — verifies idempotency skipping, per-sample
failure isolation, and global-step-failure abort behavior."""

from __future__ import annotations

from rnaseq_app.core.pipeline import (
    GLOBAL,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_SKIPPED,
    GlobalStep,
    PerSampleStep,
    PipelineContext,
    StepFailedError,
    run_pipeline,
)
from rnaseq_app.core.sample_pairing import SamplePair


class FakeRunner:
    def to_native_path(self, path):
        return path


def make_ctx(statuses: list[tuple[str, str, str]]):
    return PipelineContext(
        runner=FakeRunner(),
        reference_dir="/ref",
        work_dir="/work",
        results_dir="/results",
        on_status=lambda step, sample, status: statuses.append((step, sample, status)),
    )


class AlwaysDoneGlobalStep(GlobalStep):
    name = "already done"

    def is_done(self, ctx):
        return True

    def run(self, ctx, samples):
        raise AssertionError("should never run when is_done() is True")


class RecordingPerSampleStep(PerSampleStep):
    name = "record"

    def __init__(self):
        self.ran_for = []

    def is_done(self, ctx, sample):
        return False

    def run(self, ctx, sample):
        self.ran_for.append(sample.label)


class FailingPerSampleStep(PerSampleStep):
    name = "fail-on-B"

    def is_done(self, ctx, sample):
        return False

    def run(self, ctx, sample):
        if sample.label == "Sample_B":
            raise StepFailedError(self.name, sample.label, 1, "boom")


class FailingGlobalStep(GlobalStep):
    name = "fail-global"

    def is_done(self, ctx):
        return False

    def run(self, ctx, samples):
        raise StepFailedError(self.name, GLOBAL, 1, "index build failed")


def _samples():
    return [
        SamplePair(label="Sample_A", r1="A_R1.fastq.gz", r2="A_R2.fastq.gz"),
        SamplePair(label="Sample_B", r1="B_R1.fastq.gz", r2="B_R2.fastq.gz"),
    ]


def test_already_done_global_step_is_skipped():
    statuses = []
    ctx = make_ctx(statuses)
    result = run_pipeline(ctx, _samples(), [AlwaysDoneGlobalStep()])
    assert result.ok
    assert (AlwaysDoneGlobalStep.name, GLOBAL, STATUS_SKIPPED) in statuses


def test_per_sample_step_runs_for_all_samples():
    step = RecordingPerSampleStep()
    ctx = make_ctx([])
    result = run_pipeline(ctx, _samples(), [step])
    assert result.ok
    assert step.ran_for == ["Sample_A", "Sample_B"]


def test_failed_sample_is_excluded_from_later_steps_but_others_continue():
    statuses = []
    ctx = make_ctx(statuses)
    second_step = RecordingPerSampleStep()
    result = run_pipeline(ctx, _samples(), [FailingPerSampleStep(), second_step])

    assert not result.ok
    assert "Sample_B" in result.failed_samples
    assert "Sample_A" not in result.failed_samples
    # Sample_B failed on step 1, so step 2 should skip it but still run Sample_A.
    assert second_step.ran_for == ["Sample_A"]
    assert ("fail-on-B", "Sample_B", STATUS_FAILED) in statuses
    assert ("record", "Sample_A", STATUS_DONE) in statuses
    assert ("record", "Sample_B", STATUS_SKIPPED) in statuses


def test_failed_global_step_aborts_remaining_pipeline():
    statuses = []
    ctx = make_ctx(statuses)
    downstream = RecordingPerSampleStep()
    result = run_pipeline(ctx, _samples(), [FailingGlobalStep(), downstream])

    assert not result.ok
    assert "fail-global" in result.failed_global_steps
    assert downstream.ran_for == []  # never reached
