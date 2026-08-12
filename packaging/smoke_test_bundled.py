"""CI smoke test for the bundled Mac build: proves the salmon + fastp
binaries that got copied into the frozen .app actually run (dylib
resolution didn't break) and that the pre-baked index + tx2gene cache it
ships with are mutually compatible — end to end, against a real
(synthetic) FASTQ pair, run through fastp *first* exactly like the real
pipeline (steps_tpm.py's FastpQC runs before SalmonQuant).

Deliberately does NOT launch the GUI (no Qt event loop / display needed
in CI) — it drives the same fastp/salmon binaries and the same
core/gene_aggregation.py used by the real pipeline, directly, against
whatever quant.sf comes out. The synthetic reads are random and won't
map to anything meaningfully, which is fine: salmon still reports one
quant.sf row per index transcript regardless of mapping rate, so this
still exercises the full fastp -> index -> quant.sf -> tx2gene join ->
gene-level Excel path with real files, just with TPM ~= 0 throughout.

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
    fastp_bin = resources / "salmon_env" / "bin" / "fastp"
    salmon_index = resources / "salmon_index"
    tx2gene_path = resources / "tx2gene_v46.parquet"

    for label, p in [
        ("salmon binary", salmon_bin),
        ("fastp binary", fastp_bin),
        ("salmon index", salmon_index / "info.json"),
        ("tx2gene cache", tx2gene_path),
    ]:
        if not p.exists():
            print(f"FAIL: {label} not found at {p} — the .app is missing bundled data.", file=sys.stderr)
            return 1

    print("== salmon --version ==")
    subprocess.run([str(salmon_bin), "--version"], check=True)
    print("== fastp --version ==")
    subprocess.run([str(fastp_bin), "--version"], check=True)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        raw_r1 = tmp_path / "smoke_raw_R1.fastq"
        raw_r2 = tmp_path / "smoke_raw_R2.fastq"
        _write_synthetic_fastq(raw_r1, n_reads=500, read_len=75, seed=1)
        _write_synthetic_fastq(raw_r2, n_reads=500, read_len=75, seed=2)

        r1 = tmp_path / "smoke_trimmed_R1.fastq.gz"
        r2 = tmp_path / "smoke_trimmed_R2.fastq.gz"
        fastp_json = tmp_path / "fastp_report.json"
        print("== fastp (synthetic reads) ==")
        subprocess.run(
            [
                str(fastp_bin),
                "-i", str(raw_r1),
                "-I", str(raw_r2),
                "-o", str(r1),
                "-O", str(r2),
                "-j", str(fastp_json),
                "-h", str(tmp_path / "fastp_report.html"),
                "-w", "2",
            ],
            check=True,
        )
        if not r1.exists() or not r2.exists() or not fastp_json.exists():
            print("FAIL: fastp did not produce trimmed FASTQ + JSON report", file=sys.stderr)
            return 1

        quant_dir = tmp_path / "quant"
        print("== salmon quant (fastp-trimmed synthetic reads) ==")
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
            f"(fastp -> index + tx2gene + bundled salmon binary all compatible)."
        )
        return 0


if __name__ == "__main__":
    sys.exit(main())
