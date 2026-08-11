"""First-run reference file downloads: the GENCODE transcriptome + GTF
annotation (needed by BuildSalmonIndex / BuildTx2Gene), plus the HISAT2
genome index and UCSC knownGene annotation used by the coverage pipeline
(re-exported here from steps_coverage so there's one registry the setup
panel can show progress for, even though those two also know how to
self-download lazily if a user runs the coverage pipeline without using
this upfront step).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from rnaseq_app.core.downloads import download_file, verify_gzip, verify_tar_gz
from rnaseq_app.core.steps_coverage import HISAT2_INDEX_URL, UCSC_KNOWN_GENE_URL

GENCODE_TRANSCRIPTOME_URL = (
    "https://ftp.ebi.ac.uk/pub/databases/gencode/Gencode_human/release_46/"
    "gencode.v46.transcripts.fa.gz"
)
GENCODE_GTF_URL = (
    "https://ftp.ebi.ac.uk/pub/databases/gencode/Gencode_human/release_46/"
    "gencode.v46.annotation.gtf.gz"
)

ProgressCallback = Callable[[str, int, int | None], None]  # (file_label, bytes_done, total)


@dataclass(frozen=True)
class ReferenceFile:
    label: str
    url: str
    filename: str
    verify: Callable[[Path], bool]
    required_for: str


REFERENCE_FILES: list[ReferenceFile] = [
    ReferenceFile(
        "GENCODE v46 transcriptome (~130MB)",
        GENCODE_TRANSCRIPTOME_URL,
        "gencode.v46.transcripts.fa.gz",
        verify_gzip,
        "TPM quantification (Salmon index)",
    ),
    ReferenceFile(
        "GENCODE v46 gene annotation GTF (~50MB)",
        GENCODE_GTF_URL,
        "gencode.v46.annotation.gtf.gz",
        verify_gzip,
        "gene-level TPM (gene_id/gene_name/gene_type)",
    ),
    ReferenceFile(
        "UCSC hg38 knownGene annotation (~20MB)",
        UCSC_KNOWN_GENE_URL,
        "hg38_knownGene.txt.gz",
        verify_gzip,
        "gene body coverage BED preparation",
    ),
    ReferenceFile(
        "HISAT2 GRCh38 genome index (~4.2GB)",
        HISAT2_INDEX_URL,
        "grch38_genome.tar.gz",
        verify_tar_gz,
        "gene body coverage alignment (HISAT2)",
    ),
]


def ensure_reference_file(
    ref: ReferenceFile,
    reference_dir: Path,
    on_progress: ProgressCallback | None = None,
    on_output: Callable[[str], None] = lambda line: None,
) -> Path:
    dest = reference_dir / ref.filename
    if dest.exists() and ref.verify(dest):
        on_output(f"{ref.label}: already present, skipping.")
        return dest

    on_output(f"Downloading {ref.label}...")
    download_file(
        ref.url,
        dest,
        on_progress=(lambda done, total: on_progress(ref.label, done, total)) if on_progress else None,
    )

    if not ref.verify(dest):
        raise RuntimeError(f"Downloaded {ref.label} failed integrity check ({dest}).")
    on_output(f"{ref.label}: done.")
    return dest


def ensure_all_references(
    reference_dir: Path,
    on_progress: ProgressCallback | None = None,
    on_output: Callable[[str], None] = lambda line: None,
    skip_large: bool = False,
) -> dict[str, Path]:
    """Downloads (or verifies already-present) every reference file. Pass
    ``skip_large=True`` to defer the ~4.2GB HISAT2 index (e.g. a user who
    only wants TPM quantification, not coverage QC, for now)."""
    reference_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, Path] = {}
    for ref in REFERENCE_FILES:
        if skip_large and ref.filename == "grch38_genome.tar.gz":
            on_output(f"{ref.label}: skipped (deferred).")
            continue
        results[ref.filename] = ensure_reference_file(ref, reference_dir, on_progress, on_output)
    return results
