"""FASTQ QC + adapter/low-quality trimming (fastp) and a post-quantification
per-sample QC summary. fastp does both jobs (report + trim) in one static
binary, run once per sample before SalmonQuant ever sees the reads —
SalmonQuant in steps_tpm.py reads its input from ``trimmed_fastq_paths``
here rather than the sample's raw FASTQ.

fastp CLI flags and JSON report field names below were verified against
fastp's own docs/example report, not guessed:
https://github.com/OpenGene/fastp ; http://opengene.org/fastp/fastp.json

Salmon's ``percent_mapped`` field lives in ``aux_info/meta_info.json`` —
verified against Salmon's own file-formats docs.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pandas as pd

from rnaseq_app.core.pipeline import GLOBAL, GlobalStep, PerSampleStep, PipelineContext, run_and_wait
from rnaseq_app.core.sample_pairing import SamplePair

QC_SUMMARY_COLUMNS = [
    "Sample",
    "Mapping_Rate_%",
    "Reads_Passed_Filter_%",
    "Duplication_%",
    "Genes_Detected",
    "QC_Status",
    "Failure_Reasons",
]


def _fastp_dir(ctx: PipelineContext, sample: SamplePair) -> Path:
    return Path(ctx.work_dir) / "fastp" / sample.label


def trimmed_fastq_paths(ctx: PipelineContext, sample: SamplePair) -> tuple[Path, Path]:
    d = _fastp_dir(ctx, sample)
    return d / "trimmed_R1.fastq.gz", d / "trimmed_R2.fastq.gz"


def fastp_report_paths(ctx: PipelineContext, sample: SamplePair) -> tuple[Path, Path]:
    d = _fastp_dir(ctx, sample)
    return d / "report.json", d / "report.html"


def qc_report_dest_path(ctx: PipelineContext, sample: SamplePair) -> Path:
    """Where the sample's fastp HTML report is copied for the user to
    find alongside the Excel deliverables — work_dir/fastp/ is
    intermediate app-data, results_dir is what the results panels
    actually browse."""
    return Path(ctx.results_dir) / "QC_Reports" / f"{sample.label}_fastp_report.html"


def _salmon_quant_dir(ctx: PipelineContext, sample: SamplePair) -> Path:
    # Duplicated one-liner rather than imported from steps_tpm.py — that
    # module imports this one (for trimmed_fastq_paths), so importing
    # back would be circular. Matches this codebase's existing pattern of
    # each steps_*.py owning its own small private path helpers.
    return Path(ctx.work_dir) / "salmon_quant" / sample.label


class FastpQC(PerSampleStep):
    """Runs fastp on each raw FASTQ pair: quality/adapter trimming plus a
    JSON+HTML QC report. SalmonQuant reads the *trimmed* output this step
    produces, not the sample's original raw FASTQ."""

    name = "FASTQ QC + trimming (fastp)"

    def is_done(self, ctx: PipelineContext, sample: SamplePair) -> bool:
        r1, r2 = trimmed_fastq_paths(ctx, sample)
        json_path, _ = fastp_report_paths(ctx, sample)
        return r1.exists() and r2.exists() and json_path.exists()

    def run(self, ctx: PipelineContext, sample: SamplePair) -> None:
        out_r1, out_r2 = trimmed_fastq_paths(ctx, sample)
        out_r1.parent.mkdir(parents=True, exist_ok=True)
        json_path, html_path = fastp_report_paths(ctx, sample)
        cmd = [
            "fastp",
            "-i", ctx.runner.to_native_path(str(sample.r1)),
            "-I", ctx.runner.to_native_path(str(sample.r2)),
            "-o", ctx.runner.to_native_path(str(out_r1)),
            "-O", ctx.runner.to_native_path(str(out_r2)),
            "-j", ctx.runner.to_native_path(str(json_path)),
            "-h", ctx.runner.to_native_path(str(html_path)),
            "-w", str(ctx.threads),
        ]
        run_and_wait(ctx, self.name, sample.label, cmd)


def parse_fastp_json(json_path: str | Path) -> dict:
    """Pulls the handful of fastp report fields compute_qc_summary needs.
    Field names verified against fastp's own example report — see module
    docstring."""
    with open(json_path) as fh:
        data = json.load(fh)

    before_reads = data["summary"]["before_filtering"]["total_reads"]
    passed_reads = data["filtering_result"]["passed_filter_reads"]
    pass_rate = (passed_reads / before_reads * 100) if before_reads else 0.0

    return {
        "reads_before_filtering": before_reads,
        "reads_passed_filter": passed_reads,
        "pass_filter_rate_pct": pass_rate,
        "q30_rate_pct": data["summary"]["after_filtering"]["q30_rate"] * 100,
        "gc_content_pct": data["summary"]["after_filtering"]["gc_content"] * 100,
        "duplication_rate_pct": data["duplication"]["rate"] * 100,
    }


def salmon_mapping_rate(quant_dir: str | Path) -> float:
    """Reads Salmon's own reported mapping rate from
    <quant_dir>/aux_info/meta_info.json's ``percent_mapped`` field (already
    a 0-100 percentage)."""
    meta_path = Path(quant_dir) / "aux_info" / "meta_info.json"
    with open(meta_path) as fh:
        data = json.load(fh)
    return float(data["percent_mapped"])


def _genes_detected(ctx: PipelineContext, sample: SamplePair) -> int | None:
    gene_csv = Path(ctx.results_dir) / f"{sample.label}_gene_TPM.csv"
    if not gene_csv.exists():
        return None
    df = pd.read_csv(gene_csv)
    return int((df["TPM"] > 0).sum())


def compute_qc_summary(ctx: PipelineContext, samples: list[SamplePair]) -> pd.DataFrame:
    """Pure function: combines each sample's fastp report, Salmon mapping
    rate, and detected-gene count into one QC row, flagged Pass/Fail
    against ``ctx.qc_min_mapping_rate``/``ctx.qc_min_pass_filter_rate``.
    Never raises on a missing/incomplete sample — it's flagged Fail with a
    reason instead, since a GlobalStep sees every sample regardless of
    whether earlier per-sample steps succeeded for it."""
    rows = []
    for sample in samples:
        reasons: list[str] = []
        mapping_rate = None
        pass_filter_rate = None
        duplication_rate = None
        genes_detected = _genes_detected(ctx, sample)

        json_path, _ = fastp_report_paths(ctx, sample)
        if json_path.exists():
            fastp_stats = parse_fastp_json(json_path)
            pass_filter_rate = fastp_stats["pass_filter_rate_pct"]
            duplication_rate = fastp_stats["duplication_rate_pct"]
        else:
            reasons.append("FASTQ QC/trimming did not complete")

        quant_dir = _salmon_quant_dir(ctx, sample)
        try:
            mapping_rate = salmon_mapping_rate(quant_dir)
        except (FileNotFoundError, KeyError, json.JSONDecodeError):
            reasons.append("Quantification did not complete")

        if mapping_rate is not None and mapping_rate < ctx.qc_min_mapping_rate:
            reasons.append(f"Low mapping rate ({mapping_rate:.1f}% < {ctx.qc_min_mapping_rate:.0f}%)")
        if pass_filter_rate is not None and pass_filter_rate < ctx.qc_min_pass_filter_rate:
            reasons.append(
                f"Low read pass-filter rate ({pass_filter_rate:.1f}% < {ctx.qc_min_pass_filter_rate:.0f}%)"
            )

        rows.append(
            {
                "Sample": sample.label,
                "Mapping_Rate_%": mapping_rate,
                "Reads_Passed_Filter_%": pass_filter_rate,
                "Duplication_%": duplication_rate,
                "Genes_Detected": genes_detected,
                "QC_Status": "Fail" if reasons else "Pass",
                "Failure_Reasons": "; ".join(reasons),
            }
        )

    return pd.DataFrame(rows, columns=QC_SUMMARY_COLUMNS)


class WriteQCSummary(GlobalStep):
    """Appends a QC_Summary sheet to the already-written
    RNAseq_TPM_gene_level.xlsx (from AggregateGeneLevel) rather than a
    separate file — one Excel deliverable per run."""

    name = "Write QC summary"

    def is_done(self, ctx: PipelineContext) -> bool:
        return False

    def run(self, ctx: PipelineContext, samples: list[SamplePair]) -> None:
        for sample in samples:
            _, html_src = fastp_report_paths(ctx, sample)
            if html_src.exists():
                html_dest = qc_report_dest_path(ctx, sample)
                html_dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(html_src, html_dest)

        qc_df = compute_qc_summary(ctx, samples)
        out_xlsx = Path(ctx.results_dir) / "RNAseq_TPM_gene_level.xlsx"
        if not out_xlsx.exists():
            ctx.on_output(self.name, GLOBAL, f"Skipping QC summary — {out_xlsx} was not produced.")
            return
        with pd.ExcelWriter(out_xlsx, engine="openpyxl", mode="a", if_sheet_exists="replace") as writer:
            qc_df.to_excel(writer, sheet_name="QC_Summary", index=False)
        n_fail = int((qc_df["QC_Status"] == "Fail").sum())
        ctx.on_output(self.name, GLOBAL, f"QC summary: {len(qc_df) - n_fail}/{len(qc_df)} sample(s) passed.")
