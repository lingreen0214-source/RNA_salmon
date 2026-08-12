"""Gene body coverage (RNA quality QC) pipeline steps: HISAT2 alignment,
RSeQC geneBody_coverage.py, Excel export. Mirrors the per-sample flow in
README_TPM_gene_coverage.md Part B, which is what actually produced the
existing gene_body_coverage/*.geneBodyCoverage.txt and
results/GeneBodyCoverage_results.xlsx files already on disk.
"""

from __future__ import annotations

import gzip
import tarfile
from pathlib import Path

import numpy as np
import pandas as pd

from rnaseq_app.core.downloads import download_file, verify_gzip
from rnaseq_app.core.pipeline import (
    GLOBAL,
    GlobalStep,
    PerSampleStep,
    PipelineContext,
    StepFailedError,
    run_and_wait,
    wait_for_handle,
)
from rnaseq_app.core.sample_pairing import SamplePair

UCSC_KNOWN_GENE_URL = "http://hgdownload.soe.ucsc.edu/goldenPath/hg38/database/knownGene.txt.gz"
HISAT2_INDEX_URL = "https://genome-idx.s3.amazonaws.com/hisat/grch38_genome.tar.gz"

MIN_TRANSCRIPT_LENGTH = 5000
MAX_TRANSCRIPTS = 1000


def bam_path(ctx: PipelineContext, sample: SamplePair) -> Path:
    """Genome-aligned, sorted+indexed BAM path for a sample — also reused
    by steps_hla.py as arcasHLA's extraction input."""
    return Path(ctx.work_dir) / "bam" / f"{sample.label}.sorted.bam"


def _coverage_bed_path(ctx: PipelineContext) -> Path:
    return Path(ctx.reference_dir) / "hg38_knownGene_1k.bed"


def _hisat2_index_prefix(ctx: PipelineContext) -> Path:
    return Path(ctx.reference_dir) / "hisat2_index" / "grch38" / "genome"


def _coverage_out_prefix(ctx: PipelineContext, sample: SamplePair) -> Path:
    return Path(ctx.work_dir) / "gene_body_coverage" / sample.label


def build_coverage_bed(knowngene_txt_gz: Path, out_bed: Path) -> int:
    """Convert UCSC knownGene.txt.gz to BED12, keep transcripts longer than
    MIN_TRANSCRIPT_LENGTH, cap at MAX_TRANSCRIPTS (subsampling for speed —
    matches the existing README's ``awk ... | head -1000`` shortcut)."""
    rows: list[list[object]] = []
    with gzip.open(knowngene_txt_gz, "rt") as fin:
        for line in fin:
            fields = line.rstrip("\n").split("\t")
            if len(fields) < 10:
                continue
            chrom = fields[1][3:] if fields[1].startswith("chr") else fields[1]
            tx_start, tx_end = int(fields[3]), int(fields[4])
            if tx_end - tx_start <= MIN_TRANSCRIPT_LENGTH:
                continue
            exon_starts = [int(x) for x in fields[8].strip(",").split(",") if x]
            exon_ends = [int(x) for x in fields[9].strip(",").split(",") if x]
            block_sizes = ",".join(str(e - s) for s, e in zip(exon_starts, exon_ends))
            block_starts = ",".join(str(s - tx_start) for s in exon_starts)
            rows.append(
                [chrom, tx_start, tx_end, fields[0], 0, fields[2], tx_start, tx_end, 0, fields[7], block_sizes, block_starts]
            )
            if len(rows) >= MAX_TRANSCRIPTS:
                break

    out_bed.parent.mkdir(parents=True, exist_ok=True)
    with open(out_bed, "w") as fout:
        for row in rows:
            fout.write("\t".join(str(x) for x in row) + "\n")
    return len(rows)


class PrepareCoverageBed(GlobalStep):
    """Downloads UCSC knownGene annotation and converts it to the subsampled
    BED12 file geneBody_coverage.py needs. Pure Python — no subprocess, so
    it doesn't matter whether it "runs on Windows or WSL"."""

    name = "Prepare coverage annotation (BED)"

    def is_done(self, ctx: PipelineContext) -> bool:
        return _coverage_bed_path(ctx).exists()

    def run(self, ctx: PipelineContext, samples: list[SamplePair]) -> None:
        knowngene_gz = Path(ctx.reference_dir) / "hg38_knownGene.txt.gz"
        if not knowngene_gz.exists() or not verify_gzip(knowngene_gz):
            ctx.on_output(self.name, GLOBAL, "Downloading UCSC knownGene annotation...")
            download_file(
                UCSC_KNOWN_GENE_URL,
                knowngene_gz,
                on_progress=lambda done, total: ctx.on_output(
                    self.name, GLOBAL, f"  {done // (1024 * 1024)}MB downloaded"
                )
                if done % (5 * 1024 * 1024) < 65536
                else None,
            )

        ctx.on_output(self.name, GLOBAL, "Converting to BED12...")
        n = build_coverage_bed(knowngene_gz, _coverage_bed_path(ctx))
        ctx.on_output(self.name, GLOBAL, f"Wrote {n} transcripts to {_coverage_bed_path(ctx)}")


class ExtractHisat2Index(GlobalStep):
    """Downloads (if needed) and extracts the ~4.2GB pre-built HISAT2
    GRCh38 genome index. Pure Python (tarfile) — the extracted files just
    need to land somewhere readable via /mnt/c/... from WSL, they don't
    need to be extracted "inside" WSL."""

    name = "Prepare HISAT2 genome index"

    def is_done(self, ctx: PipelineContext) -> bool:
        prefix = _hisat2_index_prefix(ctx)
        # HISAT2 large genomes use a ".ht2l" first-part extension instead of ".ht2".
        return any(
            prefix.with_name(prefix.name + suffix).exists() for suffix in (".1.ht2", ".1.ht2l")
        )

    def run(self, ctx: PipelineContext, samples: list[SamplePair]) -> None:
        tarball = Path(ctx.reference_dir) / "grch38_genome.tar.gz"
        if not tarball.exists():
            ctx.on_output(self.name, GLOBAL, "Downloading HISAT2 genome index (~4.2GB, one-time)...")
            download_file(
                HISAT2_INDEX_URL,
                tarball,
                on_progress=lambda done, total: ctx.on_output(
                    self.name, GLOBAL, f"  {done // (1024 * 1024)}MB downloaded"
                )
                if done % (50 * 1024 * 1024) < 1024 * 1024
                else None,
            )

        extract_dir = Path(ctx.reference_dir) / "hisat2_index"
        extract_dir.mkdir(parents=True, exist_ok=True)
        ctx.on_output(self.name, GLOBAL, "Extracting genome index...")
        with tarfile.open(tarball, "r:gz") as tf:
            tf.extractall(extract_dir)  # noqa: S202 — trusted first-party reference download

        if not self.is_done(ctx):
            raise StepFailedError(
                self.name, GLOBAL, 1, f"Extraction finished but index not found at {_hisat2_index_prefix(ctx)}.*.ht2"
            )


class Hisat2Align(PerSampleStep):
    """HISAT2 align piped straight into samtools sort, then index — a real
    shell pipe, so this uses run_shell rather than run()."""

    name = "HISAT2 alignment"

    def is_done(self, ctx: PipelineContext, sample: SamplePair) -> bool:
        bam = bam_path(ctx, sample)
        return bam.exists() and bam.with_suffix(bam.suffix + ".bai").exists()

    def run(self, ctx: PipelineContext, sample: SamplePair) -> None:
        bam = bam_path(ctx, sample)
        bam.parent.mkdir(parents=True, exist_ok=True)
        index_prefix = ctx.runner.to_native_path(str(_hisat2_index_prefix(ctx)))
        r1 = ctx.runner.to_native_path(str(sample.r1))
        r2 = ctx.runner.to_native_path(str(sample.r2))
        bam_native = ctx.runner.to_native_path(str(bam))

        script = (
            f"hisat2 -x '{index_prefix}' -1 '{r1}' -2 '{r2}' -p {ctx.threads} "
            f"--dta --rna-strandness RF 2>&1 | "
            f"samtools sort -@ {ctx.threads} -o '{bam_native}' -"
        )
        handle = ctx.runner.run_shell(script)
        wait_for_handle(ctx, self.name, sample.label, handle)

        run_and_wait(
            ctx,
            self.name,
            sample.label,
            ["samtools", "index", ctx.runner.to_native_path(str(bam))],
        )


class GeneBodyCoverage(PerSampleStep):
    """Runs RSeQC's geneBody_coverage.py. It shells out internally to
    Rscript to draw a PDF — if R isn't set up that step logs noisily but
    the .geneBodyCoverage.txt (all the Excel export needs) is still
    written, so we tolerate a non-zero exit and only fail if the .txt is
    actually missing."""

    name = "Gene body coverage (RSeQC)"

    def is_done(self, ctx: PipelineContext, sample: SamplePair) -> bool:
        return Path(str(_coverage_out_prefix(ctx, sample)) + ".geneBodyCoverage.txt").exists()

    def run(self, ctx: PipelineContext, sample: SamplePair) -> None:
        out_prefix = _coverage_out_prefix(ctx, sample)
        out_prefix.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            "geneBody_coverage.py",
            "-r", ctx.runner.to_native_path(str(_coverage_bed_path(ctx))),
            "-i", ctx.runner.to_native_path(str(bam_path(ctx, sample))),
            "-o", ctx.runner.to_native_path(str(out_prefix)),
            "--minimum_length", "100",
        ]
        run_and_wait(ctx, self.name, sample.label, cmd, tolerate_failure=True)

        if not self.is_done(ctx, sample):
            raise StepFailedError(
                self.name, sample.label, 1,
                f"geneBody_coverage.py did not produce {out_prefix}.geneBodyCoverage.txt",
            )


class ExportCoverageExcel(GlobalStep):
    """Merges every sample's .geneBodyCoverage.txt into
    GeneBodyCoverage_results.xlsx (Summary + full percentile profile)."""

    name = "Export coverage Excel"

    def is_done(self, ctx: PipelineContext) -> bool:
        return False

    def run(self, ctx: PipelineContext, samples: list[SamplePair]) -> None:
        cov_dir = Path(ctx.work_dir) / "gene_body_coverage"
        txt_files = sorted(cov_dir.glob("*.geneBodyCoverage.txt"))
        if not txt_files:
            raise StepFailedError(self.name, GLOBAL, 1, "No .geneBodyCoverage.txt files found.")

        pct_data: dict[str, np.ndarray] = {}
        for txt in txt_files:
            name = txt.name.replace(".geneBodyCoverage.txt", "")
            df = pd.read_csv(txt, sep="\t", index_col=0)
            if df.shape[0] > 0:
                values = df.iloc[0].values.astype(float)
            else:
                with open(txt) as fh:
                    values = np.array(fh.readline().strip().split("\t")[1:], dtype=float)
            total = values.sum()
            pct_data[name] = values / total * 100 if total > 0 else values

        pct_df = pd.DataFrame(pct_data, index=range(1, 101))
        pct_df.index.name = "Percentile_5to3"

        rows = []
        for name, cov in pct_data.items():
            five_p = cov[:20].mean()
            three_p = cov[80:].mean()
            mid = cov[20:80].mean()
            r53 = five_p / three_p if three_p > 0 else float("nan")
            r35 = three_p / five_p if five_p > 0 else float("nan")
            cv = cov.std() / cov.mean() if cov.mean() > 0 else float("nan")
            bias = "5prime bias" if r53 > 1.2 else ("3prime bias" if r35 > 1.2 else "Uniform")
            rows.append(
                {
                    "Sample": name,
                    "5prime_Cov(pct1-20)": round(five_p, 4),
                    "Mid_Cov(pct21-80)": round(mid, 4),
                    "3prime_Cov(pct81-100)": round(three_p, 4),
                    "5prime_3prime_Ratio": round(r53, 4),
                    "3prime_5prime_Ratio": round(r35, 4),
                    "Coverage_CV": round(cv, 4),
                    "Bias_Assessment": bias,
                }
            )

        summary = pd.DataFrame(rows)
        out = Path(ctx.results_dir) / "GeneBodyCoverage_results.xlsx"
        out.parent.mkdir(parents=True, exist_ok=True)
        with pd.ExcelWriter(out, engine="openpyxl") as writer:
            summary.to_excel(writer, sheet_name="Summary", index=False)
            pct_df.reset_index().to_excel(writer, sheet_name="Percentile_5to3", index=False)

        ctx.on_output(self.name, GLOBAL, f"Saved {out}")


def coverage_pipeline_steps() -> list[GlobalStep | PerSampleStep]:
    return [
        PrepareCoverageBed(),
        ExtractHisat2Index(),
        Hisat2Align(),
        GeneBodyCoverage(),
        ExportCoverageExcel(),
    ]
