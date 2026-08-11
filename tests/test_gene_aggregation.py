"""Validate the gene-level TPM aggregation formula against known-good values
from a prior manual run (results/Sample_11_gene_TPM.csv in the parent data
folder). If this test fails after touching gene_aggregation.py or
tx2gene.py, the aggregation math is wrong — do not loosen the tolerance to
make it pass.

These tests need real project data (a GENCODE GTF + an existing Sample_11
quant.sf + the historical ground-truth CSV) that lives in the parent data
folder, not in this git repo. They are skipped automatically if that data
isn't present (e.g. on a machine that only has the app code checked out).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from rnaseq_app.core.gene_aggregation import GENE_COLUMNS, aggregate_gene_level
from rnaseq_app.core.tx2gene import build_tx2gene_cache

DATA_DIR = Path(__file__).resolve().parents[2]
GTF_PATH = DATA_DIR / "reference" / "gencode.v46.annotation.gtf.gz"
QUANT_SF_PATH = DATA_DIR / "salmon_quant" / "Sample_11" / "quant.sf"
GROUND_TRUTH_CSV = DATA_DIR / "results" / "Sample_11_gene_TPM.csv"
CACHE_PATH = Path(__file__).parent / "_cache" / "tx2gene_v46_test.parquet"

pytestmark = pytest.mark.skipif(
    not (GTF_PATH.exists() and QUANT_SF_PATH.exists() and GROUND_TRUTH_CSV.exists()),
    reason="requires real project data in the parent RNAseq data folder",
)


@pytest.fixture(scope="module")
def tx2gene():
    return build_tx2gene_cache(GTF_PATH, CACHE_PATH)


@pytest.fixture(scope="module")
def ground_truth():
    return pd.read_csv(GROUND_TRUTH_CSV)


def test_output_schema(tx2gene):
    result = aggregate_gene_level(QUANT_SF_PATH, tx2gene)
    assert list(result.columns) == GENE_COLUMNS


def test_row_count_matches_ground_truth(tx2gene, ground_truth):
    result = aggregate_gene_level(QUANT_SF_PATH, tx2gene)
    assert len(result) == len(ground_truth)


def test_gene_order_matches_ground_truth(tx2gene, ground_truth):
    result = aggregate_gene_level(QUANT_SF_PATH, tx2gene)
    assert list(result["gene_id"]) == list(ground_truth["gene_id"])
    assert list(result["gene_name"]) == list(ground_truth["gene_name"])


def test_rawcount_and_tpm_match_ground_truth(tx2gene, ground_truth):
    result = aggregate_gene_level(QUANT_SF_PATH, tx2gene)
    merged = ground_truth.merge(result, on="gene_id", suffixes=("_truth", "_mine"))
    assert len(merged) == len(ground_truth)

    raw_diff = (merged["rawCount_truth"] - merged["rawCount_mine"]).abs()
    tpm_diff = (merged["TPM_truth"] - merged["TPM_mine"]).abs()
    assert raw_diff.max() < 1e-6, f"largest rawCount mismatch: {raw_diff.max()}"
    assert tpm_diff.max() < 1e-6, f"largest TPM mismatch: {tpm_diff.max()}"


def test_known_gene_tspan6(tx2gene):
    result = aggregate_gene_level(QUANT_SF_PATH, tx2gene).set_index("gene_id")
    row = result.loc["ENSG00000000003.16"]
    assert row["gene_name"] == "TSPAN6"
    assert row["rawCount"] == pytest.approx(844.337, abs=1e-3)
    assert row["TPM"] == pytest.approx(7.983175, abs=1e-6)


def test_gene_type_mostly_matches_ground_truth(tx2gene, ground_truth):
    """gene_type comes from the GTF's gene-level biotype (constant per
    gene). The historical ground-truth CSV appears to have picked up a
    transcript-level biotype for a small minority of genes with mixed
    transcript types (~0.6%) — that looks like a quirk of the earlier
    ad-hoc processing, not something to replicate. We assert our
    (canonically correct) gene_type still agrees for the large majority of
    genes as a sanity check, without requiring exact match on that column.
    """
    result = aggregate_gene_level(QUANT_SF_PATH, tx2gene)
    merged = ground_truth.merge(result, on="gene_id", suffixes=("_truth", "_mine"))
    match_rate = (merged["gene_type_truth"] == merged["gene_type_mine"]).mean()
    assert match_rate > 0.99, f"gene_type match rate too low: {match_rate:.2%}"


def test_join_hit_rate_is_high(tx2gene):
    qsf = pd.read_csv(QUANT_SF_PATH, sep="\t").set_index("Name")
    hit_rate = qsf.index.isin(tx2gene.index).mean()
    assert hit_rate > 0.99, f"tx2gene join hit rate too low: {hit_rate:.2%}"
