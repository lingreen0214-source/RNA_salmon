"""Aggregate Salmon transcript-level quant.sf output up to gene level.

Formula (validated against a known-good manual run, see
tests/test_gene_aggregation.py): for each gene_id, ``rawCount`` is the sum of
transcript NumReads and ``TPM`` is the sum of transcript TPM values across all
transcripts belonging to that gene. This matches the common "summed TPM"
gene-level convention.

Join key is the versioned transcript ID (e.g. ``ENST00000456328.2``) since
that is what both Salmon's quant.sf ``Name`` column and the GENCODE GTF's
``transcript_id`` attribute use when built from the same GENCODE release.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

GENE_COLUMNS = ["gene_id", "gene_name", "gene_type", "rawCount", "TPM"]

# Below this join hit-rate, something is wrong (e.g. GTF/transcriptome
# version mismatch) and results should not be trusted silently.
MIN_JOIN_HIT_RATE = 0.95


class Tx2GeneMismatchError(RuntimeError):
    """Raised when too few transcripts in quant.sf match the tx2gene table."""


def aggregate_gene_level(quant_sf_path: str | Path, tx2gene: pd.DataFrame) -> pd.DataFrame:
    """Aggregate one sample's quant.sf to gene level.

    Parameters
    ----------
    quant_sf_path: path to a Salmon ``quant.sf`` file.
    tx2gene: DataFrame indexed by transcript_id with columns
        gene_id, gene_name, gene_type (see :mod:`rnaseq_app.core.tx2gene`).

    Returns
    -------
    DataFrame with columns gene_id, gene_name, gene_type, rawCount, TPM,
    sorted by gene_id (matches GENCODE's natural gene ordering).
    """
    qsf = pd.read_csv(quant_sf_path, sep="\t")
    qsf = qsf.set_index("Name")

    hit_rate = qsf.index.isin(tx2gene.index).mean()
    if hit_rate < MIN_JOIN_HIT_RATE:
        raise Tx2GeneMismatchError(
            f"Only {hit_rate:.1%} of transcripts in {quant_sf_path} matched the "
            "tx2gene table — the GTF annotation version likely does not match "
            "the transcriptome FASTA used to build the Salmon index."
        )

    joined = qsf.join(tx2gene, how="left")
    grouped = (
        joined.groupby(["gene_id", "gene_name", "gene_type"], as_index=False, sort=True)
        .agg(rawCount=("NumReads", "sum"), TPM=("TPM", "sum"))
    )
    return grouped[GENE_COLUMNS]


def write_sample_csv(gene_df: pd.DataFrame, out_path: str | Path) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    gene_df.to_csv(out_path, index=False)
    return out_path


def build_combined_workbook(
    sample_gene_dfs: dict[str, pd.DataFrame], out_path: str | Path
) -> Path:
    """Write a multi-sheet workbook: one sheet per sample plus a Mean_TPM
    sheet averaging TPM across samples (gene_id/gene_name/gene_type carried
    over unchanged, rawCount/TPM columns per sample plus a Mean_TPM column).
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    sample_names = list(sample_gene_dfs.keys())
    base = sample_gene_dfs[sample_names[0]][["gene_id", "gene_name", "gene_type"]]

    tpm_wide = base.copy()
    for name, df in sample_gene_dfs.items():
        tpm_wide[name] = df.set_index("gene_id").reindex(base["gene_id"])["TPM"].values
    tpm_wide["Mean_TPM"] = tpm_wide[sample_names].mean(axis=1)

    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        for name, df in sample_gene_dfs.items():
            df.to_excel(writer, sheet_name=name[:31], index=False)
        tpm_wide.to_excel(writer, sheet_name="Mean_TPM", index=False)

    return out_path
