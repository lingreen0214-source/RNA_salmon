"""TPM quantification pipeline steps: Salmon index/quant, transcript-level
Excel merge, and gene-level TPM aggregation. Salmon parameters mirror the
existing, already-validated ``run_rnaseq_tpm.sh``.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from rnaseq_app.core.gene_aggregation import (
    Tx2GeneMismatchError,
    aggregate_gene_level,
    build_combined_workbook,
    write_sample_csv,
)
from rnaseq_app.core.pipeline import GLOBAL, GlobalStep, PerSampleStep, PipelineContext, StepFailedError, run_and_wait
from rnaseq_app.core.sample_pairing import SamplePair
from rnaseq_app.core.steps_qc import FastpQC, WriteQCSummary, trimmed_fastq_paths
from rnaseq_app.core.tx2gene import build_tx2gene_cache, load_tx2gene


def _salmon_index_dir(ctx: PipelineContext) -> Path:
    return Path(ctx.work_dir) / "salmon_index"


def _salmon_quant_dir(ctx: PipelineContext, sample: SamplePair) -> Path:
    return Path(ctx.work_dir) / "salmon_quant" / sample.label


class BuildSalmonIndex(GlobalStep):
    name = "Build Salmon index"

    def is_done(self, ctx: PipelineContext) -> bool:
        return (_salmon_index_dir(ctx) / "info.json").exists()

    def run(self, ctx: PipelineContext, samples: list[SamplePair]) -> None:
        transcriptome = Path(ctx.reference_dir) / "gencode.v46.transcripts.fa.gz"
        if not transcriptome.exists():
            raise StepFailedError(self.name, GLOBAL, 1, f"Missing reference file: {transcriptome}")
        index_dir = _salmon_index_dir(ctx)
        index_dir.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            "salmon", "index",
            "-t", ctx.runner.to_native_path(str(transcriptome)),
            "-i", ctx.runner.to_native_path(str(index_dir)),
            "--gencode",
            "-p", str(ctx.threads),
        ]
        run_and_wait(ctx, self.name, GLOBAL, cmd)


class SalmonQuant(PerSampleStep):
    name = "Salmon quantification"

    def is_done(self, ctx: PipelineContext, sample: SamplePair) -> bool:
        return (_salmon_quant_dir(ctx, sample) / "quant.sf").exists()

    def run(self, ctx: PipelineContext, sample: SamplePair) -> None:
        out_dir = _salmon_quant_dir(ctx, sample)
        out_dir.parent.mkdir(parents=True, exist_ok=True)
        trimmed_r1, trimmed_r2 = trimmed_fastq_paths(ctx, sample)
        cmd = [
            "salmon", "quant",
            "-i", ctx.runner.to_native_path(str(_salmon_index_dir(ctx))),
            "-l", "A",
            "-p", str(ctx.threads),
            "--validateMappings", "--gcBias", "--seqBias",
            "-1", ctx.runner.to_native_path(str(trimmed_r1)),
            "-2", ctx.runner.to_native_path(str(trimmed_r2)),
            "-o", ctx.runner.to_native_path(str(out_dir)),
        ]
        run_and_wait(ctx, self.name, sample.label, cmd)


class MergeTpmExcel(GlobalStep):
    """Merges every sample's quant.sf into RNAseq_TPM_results.xlsx. Cheap
    (pure pandas, no subprocess) so it always re-runs to reflect whichever
    samples currently have quant.sf output, rather than being skipped via
    is_done."""

    name = "Merge transcript-level TPM to Excel"

    def is_done(self, ctx: PipelineContext) -> bool:
        return False

    def run(self, ctx: PipelineContext, samples: list[SamplePair]) -> None:
        quant_dir = Path(ctx.work_dir) / "salmon_quant"
        sample_dirs = [
            quant_dir / s.label for s in samples if (quant_dir / s.label / "quant.sf").exists()
        ]
        if not sample_dirs:
            raise StepFailedError(
                self.name, GLOBAL, 1, "No quant.sf files found — did Salmon quantification run?"
            )

        tpm_dict, count_dict = {}, {}
        for d in sample_dirs:
            df = pd.read_csv(d / "quant.sf", sep="\t")
            df["Name"] = df["Name"].str.split("|").str[0]
            tpm_dict[d.name] = df.set_index("Name")["TPM"]
            count_dict[d.name] = df.set_index("Name")["NumReads"]

        tpm_df = pd.DataFrame(tpm_dict)
        tpm_df.index.name = "TranscriptID"
        count_df = pd.DataFrame(count_dict)
        count_df.index.name = "TranscriptID"

        cols = list(tpm_df.columns)
        tpm_df["Mean_TPM"] = tpm_df[cols].mean(axis=1)
        tpm_df["Median_TPM"] = tpm_df[cols].median(axis=1)
        tpm_filtered = tpm_df[tpm_df[cols].sum(axis=1) > 0]

        out = Path(ctx.results_dir) / "RNAseq_TPM_results.xlsx"
        out.parent.mkdir(parents=True, exist_ok=True)
        with pd.ExcelWriter(out, engine="openpyxl") as writer:
            tpm_filtered.reset_index().to_excel(writer, sheet_name="TPM_filtered", index=False)
            tpm_df.reset_index().to_excel(writer, sheet_name="TPM_all", index=False)
            count_df.reset_index().to_excel(writer, sheet_name="RawCounts", index=False)

        ctx.on_output(self.name, GLOBAL, f"Saved {out}")


class BuildTx2Gene(GlobalStep):
    """Parses the GENCODE GTF once and caches a transcript->gene mapping
    table used by AggregateGeneLevel."""

    name = "Build gene annotation table"

    def _cache_path(self, ctx: PipelineContext) -> Path:
        return Path(ctx.reference_dir) / "tx2gene_v46.parquet"

    def is_done(self, ctx: PipelineContext) -> bool:
        return self._cache_path(ctx).exists()

    def run(self, ctx: PipelineContext, samples: list[SamplePair]) -> None:
        gtf = Path(ctx.reference_dir) / "gencode.v46.annotation.gtf.gz"
        if not gtf.exists():
            raise StepFailedError(
                self.name, GLOBAL, 1, f"Missing reference file: {gtf}"
            )
        ctx.on_output(self.name, GLOBAL, "Parsing GTF annotation...")
        build_tx2gene_cache(gtf, self._cache_path(ctx))
        ctx.on_output(self.name, GLOBAL, f"Saved {self._cache_path(ctx)}")


class AggregateGeneLevel(GlobalStep):
    """Aggregates each sample's transcript-level quant.sf up to gene level
    (gene_id, gene_name, gene_type, rawCount, TPM) — see
    core/gene_aggregation.py for the validated formula."""

    name = "Aggregate gene-level TPM"

    def is_done(self, ctx: PipelineContext) -> bool:
        return False

    def run(self, ctx: PipelineContext, samples: list[SamplePair]) -> None:
        cache_path = Path(ctx.reference_dir) / "tx2gene_v46.parquet"
        if not cache_path.exists():
            raise StepFailedError(self.name, GLOBAL, 1, "Gene annotation table not built yet.")
        tx2gene = load_tx2gene(cache_path)

        quant_dir = Path(ctx.work_dir) / "salmon_quant"
        sample_gene_dfs: dict[str, pd.DataFrame] = {}
        for sample in samples:
            qsf = quant_dir / sample.label / "quant.sf"
            if not qsf.exists():
                continue
            try:
                gene_df = aggregate_gene_level(qsf, tx2gene)
            except Tx2GeneMismatchError as exc:
                ctx.on_output(self.name, sample.label, f"WARNING: {exc}")
                continue
            sample_gene_dfs[sample.label] = gene_df
            out_csv = Path(ctx.results_dir) / f"{sample.label}_gene_TPM.csv"
            write_sample_csv(gene_df, out_csv)
            ctx.on_output(self.name, sample.label, f"Saved {out_csv}")

        if not sample_gene_dfs:
            raise StepFailedError(self.name, GLOBAL, 1, "No samples had gene-level TPM computed.")

        out_xlsx = Path(ctx.results_dir) / "RNAseq_TPM_gene_level.xlsx"
        build_combined_workbook(sample_gene_dfs, out_xlsx)
        ctx.on_output(self.name, GLOBAL, f"Saved {out_xlsx}")


def tpm_pipeline_steps() -> list[GlobalStep | PerSampleStep]:
    return [
        FastpQC(),
        BuildSalmonIndex(),
        SalmonQuant(),
        MergeTpmExcel(),
        BuildTx2Gene(),
        AggregateGeneLevel(),
        WriteQCSummary(),
    ]
