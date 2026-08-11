"""Wires the self-contained bundled-Mac build to the pre-baked reference
data and salmon binary shipped inside the .app, so first launch needs no
Setup-tab step at all. Only used by ``main_bundled.py`` — the full app
(``main.py``) never imports this and is unaffected.

The CI build (see .github/workflows/build-macos.yml) bakes a salmon
index + tx2gene parquet cache and drops them, plus a self-contained
salmon_env/, under PyInstaller's frozen resource dir. At runtime this
module symlinks those into the exact paths BuildSalmonIndex/BuildTx2Gene
already check via ``is_done()`` (core/steps_tpm.py), rather than copying —
these are multi-GB, read-only, and only ever read by salmon.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from rnaseq_app.core import paths
from rnaseq_app.core.local_runner import LocalRunner
from rnaseq_app.core.pipeline import PipelineContext
from rnaseq_app.core.steps_tpm import BuildSalmonIndex, BuildTx2Gene

PROJECT_NAME = "default"


class BundledResourceError(RuntimeError):
    """Raised when this build is missing the pre-baked data it expects to
    ship with — a broken/incomplete build, not a user-fixable problem."""


def bundle_resource_dir() -> Path:
    """PyInstaller's frozen resource dir (``sys._MEIPASS``) when running
    from a built .app, or a local dev-mode fallback under
    packaging/bundled_reference/ so this can be exercised without a full
    PyInstaller build."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[2] / "packaging" / "bundled_reference"


def bundled_salmon_bin_dir() -> Path:
    return bundle_resource_dir() / "salmon_env" / "bin"


def _relink(target: Path, source: Path) -> None:
    """Make ``target`` a symlink to ``source``, replacing anything already
    there (a stale symlink from a previous build/version, or a leftover
    real file/dir from before this bundled variant existed on this
    machine)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink() or target.exists():
        if target.is_symlink() and target.resolve() == source.resolve():
            return
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            target.unlink()
    target.symlink_to(source, target_is_directory=source.is_dir())


def ensure_bundled_reference() -> Path:
    """Symlinks the bundled salmon_index/ and tx2gene parquet into the
    paths BuildSalmonIndex/BuildTx2Gene check via is_done(), so both steps
    report already-done on every launch. Idempotent — safe to call every
    startup. Returns the work_dir those steps will run against.

    Raises BundledResourceError if the expected pre-baked data isn't
    present (a broken build), and re-raises via is_done() as a
    double-check that the symlinks actually satisfy the real check the
    pipeline uses, not a parallel one that could drift out of sync.
    """
    resource_dir = bundle_resource_dir()
    salmon_index_src = resource_dir / "salmon_index"
    tx2gene_src = resource_dir / "tx2gene_v46.parquet"

    if not (salmon_index_src / "info.json").exists():
        raise BundledResourceError(
            f"Bundled salmon index not found at {salmon_index_src} — this build is "
            "missing its pre-baked reference data."
        )
    if not tx2gene_src.exists():
        raise BundledResourceError(
            f"Bundled tx2gene cache not found at {tx2gene_src} — this build is "
            "missing its pre-baked reference data."
        )

    work_dir = paths.intermediate_dir(PROJECT_NAME)
    reference_dir = paths.reference_dir()
    reference_dir.mkdir(parents=True, exist_ok=True)

    _relink(work_dir / "salmon_index", salmon_index_src)
    _relink(paths.tx2gene_cache_path(), tx2gene_src)

    probe_ctx = PipelineContext(
        runner=LocalRunner(),
        reference_dir=str(reference_dir),
        work_dir=str(work_dir),
        results_dir=str(work_dir),
    )
    if not BuildSalmonIndex().is_done(probe_ctx):
        raise BundledResourceError(
            f"Symlinked salmon index at {work_dir / 'salmon_index'} but the pipeline's "
            "own is_done() check still reports it missing."
        )
    if not BuildTx2Gene().is_done(probe_ctx):
        raise BundledResourceError(
            f"Symlinked tx2gene cache at {paths.tx2gene_cache_path()} but the pipeline's "
            "own is_done() check still reports it missing."
        )

    return work_dir


def build_bundled_runner() -> LocalRunner:
    """A LocalRunner pointed at the bundled salmon_env/bin, isolated from
    the user's own shell profile so a machine-installed salmon (a real
    possibility for RNA-seq researchers) can't shadow the bundled one."""
    runner = LocalRunner(isolate_shell=True)
    runner.set_env_bin_dir(str(bundled_salmon_bin_dir()))
    return runner
