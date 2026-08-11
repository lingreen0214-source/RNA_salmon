"""Build and cache a transcript -> gene (gene_id, gene_name, gene_type) mapping
table from a GENCODE GTF annotation file.

Only ``transcript`` feature rows are parsed (not exon/CDS/etc.) since GENCODE
puts gene_id/gene_name/gene_type/transcript_id attributes on every transcript
row already — this avoids parsing the much larger exon-level rows.
"""

from __future__ import annotations

import gzip
import re
from pathlib import Path

import pandas as pd

_ATTR_RE = re.compile(r'(\w+) "([^"]*)"')


def _parse_attributes(attr_field: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for key, value in _ATTR_RE.findall(attr_field):
        # GTF repeats "tag" multiple times; first occurrence of any other
        # key wins, which matches GENCODE's convention of listing the
        # canonical value first.
        attrs.setdefault(key, value)
    return attrs


def parse_gtf_transcripts(gtf_path: str | Path) -> pd.DataFrame:
    """Parse a (gzipped) GENCODE GTF and return one row per transcript with
    columns: transcript_id, gene_id, gene_name, gene_type.

    Transcript IDs and gene IDs keep their GENCODE version suffix
    (e.g. ``ENST00000456328.2``, ``ENSG00000290825.1``) since that is what
    Salmon's index (built from the matching GENCODE transcriptome FASTA)
    uses, and what the target output schema expects.
    """
    gtf_path = Path(gtf_path)
    opener = gzip.open if gtf_path.suffix == ".gz" else open

    rows: list[dict[str, str]] = []
    with opener(gtf_path, "rt") as fh:
        for line in fh:
            if line.startswith("#"):
                continue
            fields = line.rstrip("\n").split("\t")
            if len(fields) < 9 or fields[2] != "transcript":
                continue
            attrs = _parse_attributes(fields[8])
            rows.append(
                {
                    "transcript_id": attrs.get("transcript_id", ""),
                    "gene_id": attrs.get("gene_id", ""),
                    "gene_name": attrs.get("gene_name", ""),
                    "gene_type": attrs.get("gene_type", ""),
                }
            )

    df = pd.DataFrame(rows, columns=["transcript_id", "gene_id", "gene_name", "gene_type"])
    df = df[df["transcript_id"] != ""].drop_duplicates(subset="transcript_id")
    return df.set_index("transcript_id")


def build_tx2gene_cache(gtf_path: str | Path, cache_path: str | Path) -> pd.DataFrame:
    """Parse the GTF and write a cached tx2gene table to ``cache_path``
    (parquet). Returns the parsed DataFrame."""
    df = parse_gtf_transcripts(gtf_path)
    cache_path = Path(cache_path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    df.reset_index().to_parquet(cache_path, index=False)
    return df


def load_tx2gene(cache_path: str | Path, gtf_path: str | Path | None = None) -> pd.DataFrame:
    """Load the tx2gene table from its parquet cache, rebuilding it from
    ``gtf_path`` first if the cache is missing or older than the GTF."""
    cache_path = Path(cache_path)
    needs_build = not cache_path.exists()
    if not needs_build and gtf_path is not None:
        gtf_path = Path(gtf_path)
        if gtf_path.exists() and gtf_path.stat().st_mtime > cache_path.stat().st_mtime:
            needs_build = True

    if needs_build:
        if gtf_path is None:
            raise FileNotFoundError(
                f"tx2gene cache not found at {cache_path} and no gtf_path given to build it"
            )
        return build_tx2gene_cache(gtf_path, cache_path)

    return pd.read_parquet(cache_path).set_index("transcript_id")
