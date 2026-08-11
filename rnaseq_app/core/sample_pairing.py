"""Auto-pair dropped FASTQ files into R1/R2 sample pairs by filename.

Mis-pairing R1/R2 is a silent, severe correctness bug (wrong reads paired
for alignment/quantification) — so this module never guesses past an
ambiguity. Anything it can't confidently pair is surfaced to the caller as
``unmatched`` or ``ambiguous`` for the user to resolve in the GUI.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# Matches common Illumina-style paired FASTQ naming:
#   PatientX_S01_L001_R1_001.fastq.gz
#   CRC-14-12_R2.fastq.gz
#   Sample_A_R1_001.fq.gz
_FASTQ_RE = re.compile(
    r"^(?P<prefix>.+)_R(?P<read>[12])(?P<suffix>(?:_\d+)?)\.(?:fastq|fq)\.gz$",
    re.IGNORECASE,
)


@dataclass
class SamplePair:
    label: str
    r1: Path
    r2: Path


@dataclass
class PairingResult:
    pairs: list[SamplePair] = field(default_factory=list)
    # prefix -> list of files where only one of R1/R2 was found
    unmatched: dict[str, list[Path]] = field(default_factory=dict)
    # prefix -> list of files where more than one file mapped to the same
    # (prefix, read) slot (e.g. duplicate/renamed copies dropped together)
    ambiguous: dict[str, list[Path]] = field(default_factory=dict)
    # files that didn't match the expected FASTQ naming pattern at all
    unrecognized: list[Path] = field(default_factory=list)


def _default_label(prefix: str) -> str:
    """Turn a filename prefix into a friendlier default sample label,
    e.g. 'Cellentia_Sample_11_S87_L004' -> 'Sample_11'."""
    match = re.search(r"Sample[_-]?(\d+)", prefix, re.IGNORECASE)
    if match:
        return f"Sample_{match.group(1)}"
    return prefix


def pair_fastq_files(paths: list[str | Path]) -> PairingResult:
    result = PairingResult()
    # group_key -> {1: path, 2: path}, preserving multiple-match lists for
    # ambiguity detection.
    groups: dict[str, dict[int, list[Path]]] = {}
    # group_key -> prefix (without the lane/chunk suffix) for friendlier labels
    group_prefixes: dict[str, str] = {}

    for raw in paths:
        path = Path(raw)
        match = _FASTQ_RE.match(path.name)
        if not match:
            result.unrecognized.append(path)
            continue
        prefix = match.group("prefix")
        suffix = match.group("suffix")
        read = int(match.group("read"))
        group_key = f"{prefix}{suffix}"
        group_prefixes[group_key] = prefix
        groups.setdefault(group_key, {1: [], 2: []})[read].append(path)

    for group_key, reads in sorted(groups.items()):
        r1_list, r2_list = reads[1], reads[2]
        if len(r1_list) > 1 or len(r2_list) > 1:
            result.ambiguous[group_key] = r1_list + r2_list
            continue
        if len(r1_list) == 1 and len(r2_list) == 1:
            result.pairs.append(
                SamplePair(
                    label=_default_label(group_prefixes[group_key]),
                    r1=r1_list[0],
                    r2=r2_list[0],
                )
            )
            continue
        # exactly one side present
        result.unmatched[group_key] = r1_list + r2_list

    return result
