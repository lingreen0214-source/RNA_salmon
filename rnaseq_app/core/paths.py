"""Central place for resolving where the app stores its own data
(installed tools, cached reference files, intermediate pipeline outputs)
and for detecting when a user-chosen path lives inside a cloud-sync folder
(OneDrive/iCloud Drive/Dropbox) that large intermediate files should avoid.

Nothing else in the app should hand-build paths into the app's own data
directory — go through here so there is exactly one place that knows the
platform-specific rules.
"""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path

APP_NAME = "RNAseqApp"


def app_data_dir() -> Path:
    """Root directory for everything the app manages itself: installed
    tools, cached reference genome/annotation files, tx2gene cache, and
    intermediate pipeline outputs (bam/, salmon_quant/, gene_body_coverage/).

    Deliberately NOT inside any user-chosen project folder, so it can't
    accidentally end up inside a OneDrive/iCloud-synced tree.
    """
    system = platform.system()
    if system == "Windows":
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            base = str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    # Fallback (not a target platform for this app, but keep it sane).
    return Path.home() / f".{APP_NAME.lower()}"


def reference_dir() -> Path:
    return app_data_dir() / "reference"


def tools_dir() -> Path:
    return app_data_dir() / "tools"


def tx2gene_cache_path(gencode_version: str = "v46") -> Path:
    return reference_dir() / f"tx2gene_{gencode_version}.parquet"


def intermediate_dir(project_name: str) -> Path:
    """Working directory for a specific run's intermediate outputs
    (salmon_quant/, bam/, gene_body_coverage/), keyed by a user-chosen
    project name so multiple projects don't collide.
    """
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in project_name) or "default"
    return app_data_dir() / "projects" / safe_name


def setup_state_path() -> Path:
    return app_data_dir() / "setup_state.json"


# ---------------------------------------------------------------------------
# Cloud-sync detection
# ---------------------------------------------------------------------------

_CLOUD_SYNC_MARKERS = (
    "onedrive",
    "icloud",
    "icloud drive",
    "com~apple~clouddocs",
    "dropbox",
    "google drive",
    "googledrive",
)


def _windows_onedrive_roots() -> list[Path]:
    roots = []
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        value = os.environ.get(var)
        if value:
            roots.append(Path(value))
    return roots


def is_cloud_synced_path(path: str | Path) -> bool:
    """Best-effort detection of whether ``path`` lives inside a known
    cloud-sync folder (OneDrive, iCloud Drive, Dropbox, Google Drive).

    This is a heuristic (folder-name and known-root matching), not a
    filesystem-level guarantee — good enough to show a warning, not to
    silently change behavior.
    """
    path = Path(path).resolve()
    parts_lower = [p.lower() for p in path.parts]

    if any(marker in part for part in parts_lower for marker in _CLOUD_SYNC_MARKERS):
        return True

    if sys.platform == "win32":
        for root in _windows_onedrive_roots():
            try:
                path.relative_to(root.resolve())
                return True
            except ValueError:
                continue

    if platform.system() == "Darwin":
        icloud_root = Path.home() / "Library" / "Mobile Documents"
        try:
            path.relative_to(icloud_root)
            return True
        except ValueError:
            pass

    return False
