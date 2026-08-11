"""Part C: gene body coverage for a user-chosen list of genes of interest.

Ported from the existing, already-working ``run_gene_coverage.py`` — same
UCSC refGene download, longest-transcript-per-gene selection, and BED12
writing logic, just restructured from argv/print() into a function that a
GUI panel can call with a progress callback instead of a CLI script.
"""

from __future__ import annotations

import gzip
from collections import defaultdict
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

from rnaseq_app.core.downloads import download_file, verify_gzip
from rnaseq_app.core.pipeline import PipelineContext, run_and_wait

REFGENE_URL = "http://hgdownload.soe.ucsc.edu/goldenPath/hg38/database/refGene.txt.gz"

OutputCallback = Callable[[str], None]


class GeneNotFoundError(RuntimeError):
    def __init__(self, missing_genes: list[str]):
        self.missing_genes = missing_genes
        super().__init__(f"Genes not found in refGene: {', '.join(missing_genes)}")


def _parse_refgene_for_genes(refgene_gz: Path, genes: set[str]) -> list[dict]:
    """refGene.txt.gz columns (0-indexed): 1:name(NM_...) 2:chrom 3:strand
    4:txStart 5:txEnd 8:exonCount 9:exonStarts 10:exonEnds 12:name2(gene symbol)."""
    transcripts = []
    with gzip.open(refgene_gz, "rt") as fh:
        for line in fh:
            fields = line.rstrip("\n").split("\t")
            if len(fields) < 13:
                continue
            gene_name = fields[12].upper()
            if gene_name not in genes:
                continue
            tx_start, tx_end = int(fields[4]), int(fields[5])
            exon_starts = [int(x) for x in fields[9].strip(",").split(",") if x]
            exon_ends = [int(x) for x in fields[10].strip(",").split(",") if x]
            transcripts.append(
                {
                    "gene": gene_name,
                    "name": fields[1],
                    "chrom": fields[2],
                    "strand": fields[3],
                    "tx_start": tx_start,
                    "tx_end": tx_end,
                    "tx_len": tx_end - tx_start,
                    "exon_starts": exon_starts,
                    "exon_ends": exon_ends,
                }
            )
    return transcripts


def _select_longest_transcript_per_gene(transcripts: list[dict], genes: list[str]) -> list[dict]:
    by_gene: dict[str, list[dict]] = defaultdict(list)
    for t in transcripts:
        by_gene[t["gene"]].append(t)

    selected = []
    missing = []
    for gene in genes:
        if gene not in by_gene:
            missing.append(gene)
            continue
        selected.append(max(by_gene[gene], key=lambda t: t["tx_len"]))

    if missing:
        raise GeneNotFoundError(missing)
    return selected


def _write_gene_bed(selected: list[dict], out_bed: Path) -> None:
    out_bed.parent.mkdir(parents=True, exist_ok=True)
    with open(out_bed, "w") as fh:
        for t in selected:
            block_sizes = ",".join(str(e - s) for s, e in zip(t["exon_starts"], t["exon_ends"]))
            block_starts = ",".join(str(s - t["tx_start"]) for s in t["exon_starts"])
            chrom_no_prefix = t["chrom"][3:] if t["chrom"].startswith("chr") else t["chrom"]
            fh.write(
                "\t".join(
                    str(x)
                    for x in [
                        chrom_no_prefix,
                        t["tx_start"],
                        t["tx_end"],
                        t["gene"],
                        0,
                        t["strand"],
                        t["tx_start"],
                        t["tx_end"],
                        0,
                        len(t["exon_starts"]),
                        block_sizes,
                        block_starts,
                    ]
                )
                + "\n"
            )


def run_gene_of_interest_coverage(
    ctx: PipelineContext,
    genes: list[str],
    bam_files: list[Path],
    on_output: OutputCallback = lambda line: None,
) -> Path:
    """Run gene body coverage for a user-chosen set of gene symbols against
    already-aligned BAM files (from the main coverage pipeline's Hisat2Align
    step). Returns the path to the exported Excel workbook.
    """
    genes = [g.upper() for g in genes]
    if not genes:
        raise ValueError("No genes specified")
    if not bam_files:
        raise ValueError("No BAM files available — run gene body coverage alignment first")

    refgene_gz = Path(ctx.reference_dir) / "hg38_refGene.txt.gz"
    if not refgene_gz.exists() or not verify_gzip(refgene_gz):
        on_output("Downloading UCSC refGene annotation...")
        download_file(REFGENE_URL, refgene_gz)

    on_output(f"Searching refGene for: {', '.join(genes)}")
    transcripts = _parse_refgene_for_genes(refgene_gz, set(genes))
    selected = _select_longest_transcript_per_gene(transcripts, genes)
    for t in selected:
        on_output(f"  {t['gene']}: {t['name']}  {t['chrom']}:{t['tx_start']:,}-{t['tx_end']:,} ({t['tx_len']:,} bp)")

    gene_label = "_".join(genes[:4])
    bed_path = Path(ctx.reference_dir) / f"genes_of_interest_{gene_label}.bed"
    _write_gene_bed(selected, bed_path)
    on_output(f"BED written: {bed_path}")

    out_dir = Path(ctx.work_dir) / "gene_body_coverage_goi"
    out_dir.mkdir(parents=True, exist_ok=True)

    pct_data: dict[str, np.ndarray] = {}
    for bam in bam_files:
        sample = bam.stem.replace(".sorted", "")
        out_prefix = out_dir / f"{sample}_{gene_label}"
        on_output(f"Sample: {sample}")
        cmd = [
            "geneBody_coverage.py",
            "-r", ctx.runner.to_native_path(str(bed_path)),
            "-i", ctx.runner.to_native_path(str(bam)),
            "-o", ctx.runner.to_native_path(str(out_prefix)),
            "--minimum_length", "100",
        ]
        run_and_wait(ctx, "Gene-of-interest coverage", sample, cmd, tolerate_failure=True)

        txt = Path(str(out_prefix) + ".geneBodyCoverage.txt")
        if not txt.exists():
            on_output(f"  WARNING: no output for {sample}, skipping")
            continue

        df = pd.read_csv(txt, sep="\t", index_col=0)
        if df.shape[0] > 0:
            values = df.iloc[0].values.astype(float)
        else:
            with open(txt) as fh:
                values = np.array(fh.readline().strip().split("\t")[1:], dtype=float)
        total = values.sum()
        pct_data[sample] = values / total * 100 if total > 0 else values

    if not pct_data:
        raise RuntimeError("No coverage output was generated for any sample.")

    pct_df = pd.DataFrame(pct_data, index=range(1, 101))
    pct_df.index.name = "Percentile_5to3"

    rows = []
    for sample, cov in pct_data.items():
        five_p, three_p, mid = cov[:20].mean(), cov[80:].mean(), cov[20:80].mean()
        r53 = five_p / three_p if three_p > 0 else float("nan")
        r35 = three_p / five_p if five_p > 0 else float("nan")
        cv = cov.std() / cov.mean() if cov.mean() > 0 else float("nan")
        bias = "5prime bias" if r53 > 1.2 else ("3prime bias" if r35 > 1.2 else "Uniform")
        rows.append(
            {
                "Sample": sample,
                "Genes_Analyzed": ", ".join(t["gene"] for t in selected),
                "5prime_Cov(pct1-20)": round(five_p, 4),
                "Mid_Cov(pct21-80)": round(mid, 4),
                "3prime_Cov(pct81-100)": round(three_p, 4),
                "5prime_3prime_Ratio": round(r53, 4),
                "3prime_5prime_Ratio": round(r35, 4),
                "Coverage_CV": round(cv, 4),
                "Bias_Assessment": bias,
            }
        )

    out_xlsx = Path(ctx.results_dir) / f"GeneBodyCoverage_{gene_label}.xlsx"
    out_xlsx.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(out_xlsx, engine="openpyxl") as writer:
        pd.DataFrame(rows).to_excel(writer, sheet_name="Summary", index=False)
        pct_df.reset_index().to_excel(writer, sheet_name="Percentile_5to3", index=False)

    on_output(f"Saved {out_xlsx}")
    return out_xlsx
