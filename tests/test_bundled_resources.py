"""Verifies the bundled-Mac-build bootstrap wiring: that symlinking the
pre-baked salmon_index/tx2gene cache into place actually satisfies the
real BuildSalmonIndex/BuildTx2Gene.is_done() checks the pipeline uses —
not a parallel, potentially-drifting existence check.

Symlink creation needs a privilege Windows doesn't grant by default
(unlike macOS/Linux) — skipped there rather than testing something that
can't reflect how this code actually behaves on its one target platform.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from rnaseq_app.core import bundled_resources, paths
from rnaseq_app.core.bundled_resources import BundledResourceError, ensure_bundled_reference
from rnaseq_app.core.steps_tpm import BuildSalmonIndex, BuildTx2Gene


@pytest.fixture
def fake_resource_dir(tmp_path: Path) -> Path:
    resource_dir = tmp_path / "bundle_resources"
    index_dir = resource_dir / "salmon_index"
    index_dir.mkdir(parents=True)
    (index_dir / "info.json").write_text("{}")

    tx2gene = resource_dir / "tx2gene_v46.parquet"
    tx2gene.write_bytes(b"parquet-bytes")

    salmon_bin = resource_dir / "salmon_env" / "bin"
    salmon_bin.mkdir(parents=True)
    (salmon_bin / "salmon").write_text("#!/bin/sh\necho fake-salmon\n")

    return resource_dir


@pytest.fixture
def app_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "app_data"
    monkeypatch.setattr(paths, "app_data_dir", lambda: data_dir)
    return data_dir


@pytest.mark.skipif(
    sys.platform == "win32", reason="symlink creation needs elevated privilege on Windows"
)
def test_ensure_bundled_reference_satisfies_real_is_done_checks(
    fake_resource_dir: Path, app_data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bundled_resources, "bundle_resource_dir", lambda: fake_resource_dir)

    work_dir = ensure_bundled_reference()

    assert work_dir == paths.intermediate_dir(bundled_resources.PROJECT_NAME)
    assert (work_dir / "salmon_index").is_symlink()
    assert paths.tx2gene_cache_path().is_symlink()

    from rnaseq_app.core.pipeline import PipelineContext
    from rnaseq_app.core.local_runner import LocalRunner

    ctx = PipelineContext(
        runner=LocalRunner(),
        reference_dir=str(paths.reference_dir()),
        work_dir=str(work_dir),
        results_dir=str(work_dir),
    )
    assert BuildSalmonIndex().is_done(ctx) is True
    assert BuildTx2Gene().is_done(ctx) is True


@pytest.mark.skipif(
    sys.platform == "win32", reason="symlink creation needs elevated privilege on Windows"
)
def test_ensure_bundled_reference_is_idempotent(
    fake_resource_dir: Path, app_data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bundled_resources, "bundle_resource_dir", lambda: fake_resource_dir)

    ensure_bundled_reference()
    work_dir = ensure_bundled_reference()  # second call must not raise/fail on existing symlinks

    assert (work_dir / "salmon_index").resolve() == (fake_resource_dir / "salmon_index").resolve()


def test_ensure_bundled_reference_raises_on_missing_data(
    tmp_path: Path, app_data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty_resource_dir = tmp_path / "empty_bundle"
    empty_resource_dir.mkdir()
    monkeypatch.setattr(bundled_resources, "bundle_resource_dir", lambda: empty_resource_dir)

    with pytest.raises(BundledResourceError):
        ensure_bundled_reference()


def test_bundle_resource_dir_dev_mode_fallback() -> None:
    # Not frozen (no sys._MEIPASS) -> falls back to packaging/bundled_reference
    # relative to the package root, rather than raising.
    resolved = bundled_resources.bundle_resource_dir()
    assert resolved.name == "bundled_reference"
    assert resolved.parent.name == "packaging"


def test_build_bundled_runner_sets_isolated_env_bin_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bundled_resources, "bundle_resource_dir", lambda: tmp_path)

    runner = bundled_resources.build_bundled_runner()

    assert runner._isolate_shell is True
    assert runner._env_bin_dir == str(tmp_path / "salmon_env" / "bin")
