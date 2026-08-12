"""HLA typing pipeline steps: arcasHLA extract + genotype from a
genome-aligned BAM, then an Excel export covering class I (A/B/C) and
class II (DRB1/DQA1/DQB1/DPA1/DPB1) loci.

Reuses the same HISAT2 genome alignment the Gene Body Coverage pipeline
produces (``core/steps_coverage.py::ExtractHisat2Index``/``Hisat2Align``) —
arcasHLA's own docs only require "a sorted BAM" as input, no aligner-specific
requirement, so a second alignment step isn't needed. If Coverage already
ran for a sample, ``Hisat2Align.is_done()`` reports it done here too and the
HLA pipeline skips straight to extraction.
"""

from __future__ import annotations

import json
from pathlib import Path

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.workbook import Workbook

from rnaseq_app.core.pipeline import (
    GLOBAL,
    GlobalStep,
    PerSampleStep,
    PipelineContext,
    StepFailedError,
    run_and_wait,
)
from rnaseq_app.core.sample_pairing import SamplePair
from rnaseq_app.core.steps_coverage import ExtractHisat2Index, Hisat2Align, bam_path

# Class I (A/B/C) + the commonly-typed class II "D" loci — matches the
# "ABCD都要" ask: every major locus group, not just DRB1.
DEFAULT_HLA_GENES = ["A", "B", "C", "DRB1", "DQA1", "DQB1", "DPA1", "DPB1"]

_HEADER_FILL = PatternFill(start_color="FF2F5496", end_color="FF2F5496", fill_type="solid")
_HEADER_FONT = Font(color="FFFFFFFF", bold=True)
_ALT_ROW_FILL = PatternFill(start_color="FFEFF3FA", end_color="FFEFF3FA", fill_type="solid")
_MISSING_ALLELE = "—"  # em dash, shown when arcasHLA didn't call a locus


def _extract_dir(ctx: PipelineContext, sample: SamplePair) -> Path:
    return Path(ctx.work_dir) / "hla_extract" / sample.label


def _genotype_dir(ctx: PipelineContext, sample: SamplePair) -> Path:
    return Path(ctx.work_dir) / "hla_genotype" / sample.label


def _reference_marker(ctx: PipelineContext) -> Path:
    return Path(ctx.reference_dir) / "arcashla_reference.done"


def _genotype_json_path(ctx: PipelineContext, sample: SamplePair) -> Path | None:
    matches = sorted(_genotype_dir(ctx, sample).glob("*.genotype.json"))
    return matches[0] if matches else None


class PrepareArcasHLAReference(GlobalStep):
    """Runs ``arcasHLA reference --update`` once (downloads + indexes the
    IMGT/HLA allele database). ``is_done()`` uses a marker file this step
    writes itself rather than guessing arcasHLA's internal storage
    location, which lives wherever the ``arcas-hla`` conda package installs
    its scripts."""

    name = "Prepare arcasHLA reference"

    def is_done(self, ctx: PipelineContext) -> bool:
        return _reference_marker(ctx).exists()

    def run(self, ctx: PipelineContext, samples: list[SamplePair]) -> None:
        ctx.on_output(self.name, GLOBAL, "Downloading/building the IMGT/HLA reference (one-time)...")
        run_and_wait(ctx, self.name, GLOBAL, ["arcasHLA", "reference", "--update"])
        marker = _reference_marker(ctx)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("ok\n")


class ArcasHLAExtract(PerSampleStep):
    """Extracts chr6/HLA-region + unmapped reads from the genome BAM into a
    small paired FASTQ set arcasHLA's genotyper works from."""

    name = "arcasHLA extract"

    def is_done(self, ctx: PipelineContext, sample: SamplePair) -> bool:
        return any(_extract_dir(ctx, sample).glob("*.extracted.1.fq.gz"))

    def run(self, ctx: PipelineContext, sample: SamplePair) -> None:
        out_dir = _extract_dir(ctx, sample)
        out_dir.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            "arcasHLA", "extract",
            ctx.runner.to_native_path(str(bam_path(ctx, sample))),
            "-o", ctx.runner.to_native_path(str(out_dir)),
            "-t", str(ctx.threads),
        ]
        run_and_wait(ctx, self.name, sample.label, cmd)

        if not self.is_done(ctx, sample):
            raise StepFailedError(
                self.name, sample.label, 1, f"No *.extracted.1.fq.gz produced in {out_dir}"
            )


class ArcasHLAGenotype(PerSampleStep):
    """Genotypes HLA class I + class II loci from the extracted FASTQ pair."""

    name = "arcasHLA genotype"

    def is_done(self, ctx: PipelineContext, sample: SamplePair) -> bool:
        return _genotype_json_path(ctx, sample) is not None

    def run(self, ctx: PipelineContext, sample: SamplePair) -> None:
        extract_dir = _extract_dir(ctx, sample)
        fq1_matches = sorted(extract_dir.glob("*.extracted.1.fq.gz"))
        fq2_matches = sorted(extract_dir.glob("*.extracted.2.fq.gz"))
        if not fq1_matches or not fq2_matches:
            raise StepFailedError(
                self.name, sample.label, 1, f"Missing extracted FASTQ pair in {extract_dir}"
            )

        out_dir = _genotype_dir(ctx, sample)
        out_dir.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            "arcasHLA", "genotype",
            ctx.runner.to_native_path(str(fq1_matches[0])),
            ctx.runner.to_native_path(str(fq2_matches[0])),
            "-g", ",".join(DEFAULT_HLA_GENES),
            "-o", ctx.runner.to_native_path(str(out_dir)),
            "-t", str(ctx.threads),
        ]
        run_and_wait(ctx, self.name, sample.label, cmd)

        if not self.is_done(ctx, sample):
            raise StepFailedError(
                self.name, sample.label, 1, f"No *.genotype.json produced in {out_dir}"
            )


def load_genotypes(ctx: PipelineContext, samples: list[SamplePair]) -> dict[str, dict[str, list[str]]]:
    """Loads every sample's genotype.json that exists on disk. Used by both
    ExportHLAExcel and the GUI results table so they never disagree about
    what "the results" are."""
    genotypes: dict[str, dict[str, list[str]]] = {}
    for sample in samples:
        path = _genotype_json_path(ctx, sample)
        if path is None:
            continue
        with open(path) as fh:
            genotypes[sample.label] = json.load(fh)
    return genotypes


def _alleles_for(genotype: dict[str, list[str]], gene: str) -> tuple[str, str]:
    calls = genotype.get(gene) or []
    a1 = calls[0] if len(calls) > 0 else _MISSING_ALLELE
    a2 = calls[1] if len(calls) > 1 else (calls[0] if len(calls) == 1 else _MISSING_ALLELE)
    return a1, a2


class ExportHLAExcel(GlobalStep):
    """Merges every sample's genotype.json into HLA_Typing_results.xlsx: a
    Summary sheet (one row per sample, one column pair per locus) and a
    Detail sheet (long format, one row per sample+locus)."""

    name = "Export HLA typing Excel"

    def is_done(self, ctx: PipelineContext) -> bool:
        return False

    def run(self, ctx: PipelineContext, samples: list[SamplePair]) -> None:
        genotypes = load_genotypes(ctx, samples)
        if not genotypes:
            raise StepFailedError(self.name, GLOBAL, 1, "No genotype.json files found.")

        out = Path(ctx.results_dir) / "HLA_Typing_results.xlsx"
        out.parent.mkdir(parents=True, exist_ok=True)
        write_hla_workbook(genotypes, out)
        ctx.on_output(self.name, GLOBAL, f"Saved {out}")


def write_hla_workbook(genotypes: dict[str, dict[str, list[str]]], out_path: Path) -> None:
    """Pure function (no PipelineContext) so it's directly unit-testable —
    builds the same two-sheet workbook ExportHLAExcel writes."""
    wb = Workbook()

    summary = wb.active
    summary.title = "Summary"
    headers = ["Sample"] + [f"HLA-{gene}" for gene in DEFAULT_HLA_GENES]
    summary.append(headers)
    for col in range(1, len(headers) + 1):
        cell = summary.cell(row=1, column=col)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
    summary.freeze_panes = "A2"

    for row_i, (sample_label, genotype) in enumerate(sorted(genotypes.items()), start=2):
        row = [sample_label]
        for gene in DEFAULT_HLA_GENES:
            a1, a2 = _alleles_for(genotype, gene)
            row.append(f"{a1} / {a2}")
        summary.append(row)
        if row_i % 2 == 0:
            for col in range(1, len(headers) + 1):
                summary.cell(row=row_i, column=col).fill = _ALT_ROW_FILL

    for col in range(1, len(headers) + 1):
        letter = get_column_letter(col)
        width = max(len(str(headers[col - 1])), 14) + 2
        summary.column_dimensions[letter].width = width

    detail = wb.create_sheet("Detail")
    detail.append(["Sample", "Locus", "Allele 1", "Allele 2"])
    for col in range(1, 5):
        cell = detail.cell(row=1, column=col)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
    detail.freeze_panes = "A2"
    for sample_label, genotype in sorted(genotypes.items()):
        for gene in DEFAULT_HLA_GENES:
            a1, a2 = _alleles_for(genotype, gene)
            detail.append([sample_label, f"HLA-{gene}", a1, a2])
    for col, width in ((1, 20), (2, 12), (3, 18), (4, 18)):
        detail.column_dimensions[get_column_letter(col)].width = width

    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)


def hla_pipeline_steps() -> list[GlobalStep | PerSampleStep]:
    return [
        ExtractHisat2Index(),
        Hisat2Align(),
        PrepareArcasHLAReference(),
        ArcasHLAExtract(),
        ArcasHLAGenotype(),
        ExportHLAExcel(),
    ]
