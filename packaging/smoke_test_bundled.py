"""CI smoke test for the bundled Mac build: proves the salmon binary that
got copied into the frozen .app actually runs (dylib resolution didn't
break) and that the pre-baked index + tx2gene cache it ships with are
mutually compatible — end to end, against a real (synthetic) FASTQ pair.

Deliberately does NOT launch the GUI (no Qt event loop / display needed
in CI) — it drives the same salmon binary and the same
core/gene_aggregation.py used by the real pipeline, directly, against
whatever quant.sf comes out. The synthetic reads are random and won't
map to anything meaningfully, which is fine: salmon still reports one
quant.sf row per index transcript regardless of mapping rate, so this
still exercises the full index -> quant.sf -> tx2gene join -> gene-level
Excel path with real files, just with TPM ~= 0 throughout.

Usage: python packaging/smoke_test_bundled.py dist/macos/RNAseqTPM.app
"""

from __future__ import annotations

import random
import subprocess
import sys
import tempfile
from pathlib import Path

# Run from the repo's own venv (see build-macos.yml), so these resolve.
from rnaseq_app.core.gene_aggregation import GENE_COLUMNS, aggregate_gene_level
from rnaseq_app.core.tx2gene import load_tx2gene


def _write_synthetic_fastq(path: Path, n_reads: int, read_len: int, seed: int) -> None:
    rng = random.Random(seed)
    bases = "ACGT"
    with path.open("w") as fh:
        for i in range(n_reads):
            seq = "".join(rng.choice(bases) for _ in range(read_len))
            qual = "I" * read_len
            fh.write(f"@synthetic_read_{i}\n{seq}\n+\n{qual}\n")


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: smoke_test_bundled.py <path to .app>", file=sys.stderr)
        return 2

    app_path = Path(sys.argv[1]).resolve()
    resources = app_path / "Contents" / "Resources"
    salmon_bin = resources / "salmon_env" / "bin" / "salmon"
    salmon_index = resources / "salmon_index"
    tx2gene_path = resources / "tx2gene_v46.parquet"

    for label, p in [
        ("salmon binary", salmon_bin),
        ("salmon index", salmon_index / "info.json"),
        ("tx2gene cache", tx2gene_path),
    ]:
        if not p.exists():
            print(f"FAIL: {label} not found at {p} — the .app is missing bundled data.", file=sys.stderr)
            return 1

    print("== salmon --version ==")
    subprocess.run([str(salmon_bin), "--version"], check=True)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        r1 = tmp_path / "smoke_R1.fastq"
        r2 = tmp_path / "smoke_R2.fastq"
        _write_synthetic_fastq(r1, n_reads=500, read_len=75, seed=1)
        _write_synthetic_fastq(r2, n_reads=500, read_len=75, seed=2)

        quant_dir = tmp_path / "quant"
        print("== salmon quant (synthetic reads) ==")
        subprocess.run(
            [
                str(salmon_bin), "quant",
                "-i", str(salmon_index),
                "-l", "A",
                "-1", str(r1),
                "-2", str(r2),
                "-o", str(quant_dir),
                "-p", "2",
                "--validateMappings",
            ],
            check=True,
        )

        quant_sf = quant_dir / "quant.sf"
        if not quant_sf.exists():
            print("FAIL: salmon quant did not produce quant.sf", file=sys.stderr)
            return 1

        tx2gene = load_tx2gene(tx2gene_path)
        gene_df = aggregate_gene_level(quant_sf, tx2gene)

        if gene_df.empty:
            print("FAIL: gene-level aggregation produced zero rows", file=sys.stderr)
            return 1
        missing_cols = set(GENE_COLUMNS) - set(gene_df.columns)
        if missing_cols:
            print(f"FAIL: gene-level output missing columns {missing_cols}", file=sys.stderr)
            return 1

        print(
            f"OK: {len(gene_df)} genes aggregated from {quant_sf} "
            f"(index + tx2gene + bundled salmon binary are compatible)."
        )
        return 0


if __name__ == "__main__":
    sys.exit(main())
