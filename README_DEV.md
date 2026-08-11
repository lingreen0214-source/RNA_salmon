# RNAseqApp — developer notes

Desktop app (PySide6) that wraps the RNA-seq TPM + gene body coverage pipeline
previously run by hand via the READMEs in the parent folder. See
`../README_TPM_gene_coverage.md` for the original manual workflow this replaces.

## Dev setup

```
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -e ".[dev]"
```

## Run

```
python -m rnaseq_app.main
```

## Test

```
pytest
```

Key test: `tests/test_gene_aggregation.py` validates the gene-level TPM
aggregation formula against known-good values in
`../results/Sample_11_gene_TPM.csv` (produced by a prior manual run). If this
test fails after a change to `gene_aggregation.py`, the aggregation math is
wrong — do not relax the test tolerance to make it pass.

## Layout

- `rnaseq_app/core/` — platform-agnostic pipeline logic (no Qt imports)
- `rnaseq_app/gui/` — PySide6 widgets, only place Qt should appear outside `core/runner.py`
- `rnaseq_app/setup/` — first-run environment/tooling bootstrap
- `packaging/` — PyInstaller specs
