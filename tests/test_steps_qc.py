"""Tests for the QC pieces in core/steps_qc.py — all pure-function/pure-data
tests (no real fastp/salmon subprocess), mirroring tests/test_pipeline.py and
tests/test_steps_coverage.py's style: fixture files written directly to
tmp_path, no mocking framework needed."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from rnaseq_app.core.pipeline import PipelineContext
from rnaseq_app.core.sample_pairing import SamplePair
from rnaseq_app.core.steps_qc import (
    compute_qc_summary,
    fastp_report_paths,
    parse_fastp_json,
    salmon_mapping_rate,
)


class FakeRunner:
    def to_native_path(self, path):
        return path


def make_ctx(work_dir, results_dir, qc_min_mapping_rate=50.0, qc_min_pass_filter_rate=70.0) -> PipelineContext:
    return PipelineContext(
        runner=FakeRunner(),
        reference_dir=str(work_dir),
        work_dir=str(work_dir),
        results_dir=str(results_dir),
        qc_min_mapping_rate=qc_min_mapping_rate,
        qc_min_pass_filter_rate=qc_min_pass_filter_rate,
    )


def _fastp_json_dict(before_reads=1000, passed_reads=950, q30_rate=0.95, gc_content=0.5, dup_rate=0.1):
    # Shape verified against fastp's own example report (http://opengene.org/fastp/fastp.json).
    return {
        "summary": {
            "before_filtering": {"total_reads": before_reads},
            "after_filtering": {"q30_rate": q30_rate, "gc_content": gc_content},
        },
        "filtering_result": {"passed_filter_reads": passed_reads},
        "duplication": {"rate": dup_rate},
    }


def _write_fastp_report(ctx, sample, **kwargs):
    json_path, html_path = fastp_report_paths(ctx, sample)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(_fastp_json_dict(**kwargs)))
    html_path.write_text("<html></html>")


def _write_salmon_meta(ctx, sample, percent_mapped):
    quant_dir = ctx_quant_dir(ctx, sample)
    aux_dir = quant_dir / "aux_info"
    aux_dir.mkdir(parents=True, exist_ok=True)
    (aux_dir / "meta_info.json").write_text(json.dumps({"percent_mapped": percent_mapped}))


def ctx_quant_dir(ctx, sample):
    return Path(ctx.work_dir) / "salmon_quant" / sample.label


def _write_gene_tpm_csv(ctx, sample, n_detected, n_zero=2):
    rows = [{"gene_id": f"G{i}", "gene_name": f"g{i}", "gene_type": "protein_coding", "rawCount": 10, "TPM": 5.0} for i in range(n_detected)]
    rows += [{"gene_id": f"Z{i}", "gene_name": f"z{i}", "gene_type": "protein_coding", "rawCount": 0, "TPM": 0.0} for i in range(n_zero)]
    out = Path(ctx.results_dir) / f"{sample.label}_gene_TPM.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out, index=False)


def test_parse_fastp_json(tmp_path):
    json_path = tmp_path / "report.json"
    json_path.write_text(json.dumps(_fastp_json_dict(before_reads=1000, passed_reads=800, q30_rate=0.9, gc_content=0.45, dup_rate=0.2)))

    result = parse_fastp_json(json_path)

    assert result["reads_before_filtering"] == 1000
    assert result["reads_passed_filter"] == 800
    assert result["pass_filter_rate_pct"] == 80.0
    assert result["q30_rate_pct"] == 90.0
    assert result["gc_content_pct"] == 45.0
    assert result["duplication_rate_pct"] == 20.0


def test_salmon_mapping_rate(tmp_path):
    aux_dir = tmp_path / "aux_info"
    aux_dir.mkdir()
    (aux_dir / "meta_info.json").write_text(json.dumps({"percent_mapped": 72.345}))

    assert salmon_mapping_rate(tmp_path) == 72.345


def test_compute_qc_summary_passes_when_above_thresholds(tmp_path):
    ctx = make_ctx(tmp_path / "work", tmp_path / "results")
    sample = SamplePair(label="Sample_A", r1="A_R1.fastq.gz", r2="A_R2.fastq.gz")

    _write_fastp_report(ctx, sample, before_reads=1000, passed_reads=900)  # 90% pass
    _write_salmon_meta(ctx, sample, percent_mapped=80.0)
    _write_gene_tpm_csv(ctx, sample, n_detected=100)

    qc_df = compute_qc_summary(ctx, [sample])

    row = qc_df.iloc[0]
    assert row["QC_Status"] == "Pass"
    assert row["Failure_Reasons"] == ""
    assert row["Mapping_Rate_%"] == 80.0
    assert row["Genes_Detected"] == 100


def test_compute_qc_summary_fails_on_low_mapping_rate(tmp_path):
    ctx = make_ctx(tmp_path / "work", tmp_path / "results", qc_min_mapping_rate=50.0)
    sample = SamplePair(label="Sample_A", r1="A_R1.fastq.gz", r2="A_R2.fastq.gz")

    _write_fastp_report(ctx, sample, before_reads=1000, passed_reads=900)
    _write_salmon_meta(ctx, sample, percent_mapped=30.0)  # below the 50% floor
    _write_gene_tpm_csv(ctx, sample, n_detected=100)

    qc_df = compute_qc_summary(ctx, [sample])

    row = qc_df.iloc[0]
    assert row["QC_Status"] == "Fail"
    assert "Low mapping rate" in row["Failure_Reasons"]


def test_compute_qc_summary_fails_on_low_pass_filter_rate(tmp_path):
    ctx = make_ctx(tmp_path / "work", tmp_path / "results", qc_min_pass_filter_rate=70.0)
    sample = SamplePair(label="Sample_A", r1="A_R1.fastq.gz", r2="A_R2.fastq.gz")

    _write_fastp_report(ctx, sample, before_reads=1000, passed_reads=500)  # 50% pass, below 70% floor
    _write_salmon_meta(ctx, sample, percent_mapped=90.0)
    _write_gene_tpm_csv(ctx, sample, n_detected=100)

    qc_df = compute_qc_summary(ctx, [sample])

    row = qc_df.iloc[0]
    assert row["QC_Status"] == "Fail"
    assert "Low read pass-filter rate" in row["Failure_Reasons"]


def test_compute_qc_summary_flags_missing_upstream_data_without_raising(tmp_path):
    ctx = make_ctx(tmp_path / "work", tmp_path / "results")
    sample = SamplePair(label="Sample_A", r1="A_R1.fastq.gz", r2="A_R2.fastq.gz")
    # Nothing written for this sample — simulates FastpQC/SalmonQuant failing
    # for it upstream, which WriteQCSummary must still handle gracefully.

    qc_df = compute_qc_summary(ctx, [sample])

    row = qc_df.iloc[0]
    assert row["QC_Status"] == "Fail"
    assert "FASTQ QC/trimming did not complete" in row["Failure_Reasons"]
    assert "Quantification did not complete" in row["Failure_Reasons"]
    assert row["Genes_Detected"] is None
