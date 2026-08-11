"""Resumable HTTP downloads shared by the coverage-BED prep step and the
first-run reference-file setup (transcriptome/GTF/HISAT2 index). A 4.2GB
single-threaded download over a flaky connection with no resume is exactly
the kind of pain point the original manual README workflow already hit
(there's a stray ``.cyberducksegment`` file in the data folder as evidence).
"""

from __future__ import annotations

import gzip
import tarfile
from pathlib import Path
from typing import Callable

import requests

ProgressCallback = Callable[[int, int | None], None]  # (bytes_done, total_bytes_or_None)

_CHUNK_SIZE = 1024 * 1024  # 1MB


def download_file(
    url: str,
    dest: str | Path,
    on_progress: ProgressCallback | None = None,
    timeout: int = 30,
) -> Path:
    """Download ``url`` to ``dest`` with resume support: partial data is
    written to ``dest.part`` and a ``Range`` header continues an interrupted
    download on retry. ``dest`` is only created once the download completes
    successfully, so a half-finished download never looks "done" to
    ``is_done()`` checks elsewhere.
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest.with_suffix(dest.suffix + ".part")

    resume_from = part_path.stat().st_size if part_path.exists() else 0
    headers = {"Range": f"bytes={resume_from}-"} if resume_from else {}

    with requests.get(url, headers=headers, stream=True, timeout=timeout) as response:
        if resume_from and response.status_code == 200:
            # Server ignored the Range request (doesn't support resume) —
            # start over instead of corrupting the file with an offset mismatch.
            resume_from = 0
            part_path.unlink(missing_ok=True)
        elif response.status_code not in (200, 206):
            response.raise_for_status()

        total = response.headers.get("Content-Length")
        total_bytes = int(total) + resume_from if total is not None else None

        mode = "ab" if resume_from else "wb"
        bytes_done = resume_from
        with open(part_path, mode) as fh:
            for chunk in response.iter_content(chunk_size=_CHUNK_SIZE):
                if not chunk:
                    continue
                fh.write(chunk)
                bytes_done += len(chunk)
                if on_progress:
                    on_progress(bytes_done, total_bytes)

    part_path.replace(dest)
    return dest


def verify_gzip(path: str | Path) -> bool:
    """Best-effort integrity check for a .gz file (no upstream checksum is
    published for these URLs, so this is "is it readable", not cryptographic
    verification)."""
    try:
        with gzip.open(path, "rb") as fh:
            while fh.read(1024 * 1024):
                pass
        return True
    except OSError:
        return False


def verify_tar_gz(path: str | Path) -> bool:
    try:
        with tarfile.open(path, "r:gz") as tf:
            tf.getnames()
        return True
    except (OSError, tarfile.TarError):
        return False
