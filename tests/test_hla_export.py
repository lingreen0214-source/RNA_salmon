"""Unit tests for the HLA typing Excel export — pure openpyxl logic, no
real arcasHLA binary needed (mirrors how test_gene_aggregation.py /
test_steps_coverage.py avoid needing real salmon/hisat2 installed)."""

from __future__ import annotations

import openpyxl
import pytest

from rnaseq_app.core.steps_hla import DEFAULT_HLA_GENES, _alleles_for, write_hla_workbook


def test_write_hla_workbook_summary_and_detail_sheets(tmp_path):
    genotypes = {
        "Sample_11": {
            "A": ["A*01:01:01", "A*29:02:01"],
            "B": ["B*08:01:01", "B*44:03:01"],
            "C": ["C*07:01:01", "C*16:01:01"],
            "DRB1": ["DRB1*03:01:01", "DRB1*07:01:01"],
            "DQA1": ["DQA1*02:01:01", "DQA1*05:01:01"],
            "DQB1": ["DQB1*02:01:01", "DQB1*02:02:01"],
            "DPA1": ["DPA1*01:03:01", "DPA1*02:01:01"],
            "DPB1": ["DPB1*04:01:01", "DPB1*04:02:01"],
        },
        "Sample_12": {
            "A": ["A*02:01:01", "A*03:01:01"],
            "B": ["B*07:02:01", "B*15:01:01"],
            "C": ["C*03:04:01", "C*07:02:01"],
            "DRB1": ["DRB1*01:01:01", "DRB1*15:01:01"],
            "DQA1": ["DQA1*01:01:01"],  # homozygous call — single allele
            "DQB1": ["DQB1*05:01:01", "DQB1*06:02:01"],
            "DPA1": [],  # locus not called at all
            "DPB1": ["DPB1*02:01:02", "DPB1*04:01:01"],
        },
    }

    out = tmp_path / "HLA_Typing_results.xlsx"
    write_hla_workbook(genotypes, out)

    assert out.exists()
    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == ["Summary", "Detail"]

    summary = wb["Summary"]
    headers = ["Sample"] + [f"HLA-{g}" for g in DEFAULT_HLA_GENES]
    assert [c.value for c in summary[1]] == headers
    # Rows are sorted by sample label.
    assert summary["A2"].value == "Sample_11"
    assert summary["B2"].value == "A*01:01:01 / A*29:02:01"
    assert summary["A3"].value == "Sample_12"

    # Homozygous call (single allele reported) shows the same allele twice.
    dqa1_col = headers.index("HLA-DQA1") + 1
    assert summary.cell(row=3, column=dqa1_col).value == "DQA1*01:01:01 / DQA1*01:01:01"

    # Untyped locus shows the em-dash placeholder, not a crash/blank.
    dpa1_col = headers.index("HLA-DPA1") + 1
    assert summary.cell(row=3, column=dpa1_col).value == "— / —"

    detail = wb["Detail"]
    assert [c.value for c in detail[1]] == ["Sample", "Locus", "Allele 1", "Allele 2"]
    detail_rows = [tuple(c.value for c in row) for row in detail.iter_rows(min_row=2)]
    assert len(detail_rows) == len(genotypes) * len(DEFAULT_HLA_GENES)
    assert ("Sample_11", "HLA-A", "A*01:01:01", "A*29:02:01") in detail_rows
    assert ("Sample_12", "HLA-DPA1", "—", "—") in detail_rows


@pytest.mark.parametrize(
    "calls,expected",
    [
        (["A*01:01:01", "A*29:02:01"], ("A*01:01:01", "A*29:02:01")),
        (["A*01:01:01"], ("A*01:01:01", "A*01:01:01")),
        ([], ("—", "—")),
    ],
)
def test_alleles_for_handles_zero_one_two_calls(calls, expected):
    genotype = {"A": calls} if calls else {}
    assert _alleles_for(genotype, "A") == expected
