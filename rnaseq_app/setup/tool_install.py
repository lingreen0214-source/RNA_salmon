"""One-click "install environment" flow driving the GUI's setup panel:
downloads a small static micromamba binary and uses it to build a conda
environment (see environment.yml) containing salmon/hisat2/samtools/RSeQC/R
— on Mac, natively; on Windows, inside the WSL2 distro via WSLRunner.

Deliberately NOT a full Miniconda install: micromamba is a single ~10-30MB
static binary purpose-built for "create an env from a spec file", so the
app installer itself stays small and this step is the only place the
environment gets built.
"""

from __future__ import annotations

import platform
import shlex
import tarfile
from pathlib import Path
from typing import Callable

from rnaseq_app.core.downloads import download_file
from rnaseq_app.core.downloads_qt import run_and_block
from rnaseq_app.core.runner import CommandRunner

MICROMAMBA_URLS = {
    "linux-64": "https://micro.mamba.pm/api/micromamba/linux-64/latest",
    "osx-arm64": "https://micro.mamba.pm/api/micromamba/osx-arm64/latest",
    "osx-64": "https://micro.mamba.pm/api/micromamba/osx-64/latest",
}

ENV_NAME = "rnaseq"
ENVIRONMENT_YML = Path(__file__).parent / "environment.yml"

# Tool -> argv used to verify it's callable once the env is built.
VERSION_CHECKS: dict[str, list[str]] = {
    "salmon": ["salmon", "--version"],
    "hisat2": ["hisat2", "--version"],
    "samtools": ["samtools", "--version"],
    "RSeQC (geneBody_coverage.py)": ["geneBody_coverage.py", "--version"],
    "arcasHLA": ["arcasHLA", "--version"],
}

OutputCallback = Callable[[str], None]


def micromamba_platform_key(is_windows: bool) -> str:
    """Windows always resolves to linux-64 since micromamba there runs
    inside WSL2, not natively on Windows."""
    if is_windows:
        return "linux-64"
    machine = platform.machine().lower()
    if machine in ("arm64", "aarch64"):
        return "osx-arm64"
    return "osx-64"


def download_micromamba(
    dest_dir: Path, is_windows: bool, on_progress: Callable[[int, int | None], None] | None = None
) -> Path:
    """Download and unpack the micromamba static binary into
    ``dest_dir/micromamba``. This download happens on the host filesystem
    directly (plain Python, no runner needed) — for Windows the resulting
    file lands somewhere WSL can see via /mnt/c/..., same as any other
    app-managed file.
    """
    key = micromamba_platform_key(is_windows)
    url = MICROMAMBA_URLS[key]
    dest_dir.mkdir(parents=True, exist_ok=True)
    tarball = dest_dir / "micromamba.tar.bz2"
    download_file(url, tarball, on_progress=on_progress)

    with tarfile.open(tarball, "r:bz2") as tf:
        member = next(m for m in tf.getmembers() if m.name.endswith("bin/micromamba"))
        member.name = "micromamba"
        tf.extract(member, dest_dir, filter="data")

    tarball.unlink(missing_ok=True)
    return dest_dir / "micromamba"


def install_environment(
    runner: CommandRunner,
    micromamba_bin: str,
    mamba_root: str,
    on_output: OutputCallback = lambda line: None,
) -> str:
    """Create (or update, if it already exists) the ``rnaseq`` conda
    environment from environment.yml. Returns the environment's ``bin/``
    directory (in the app's native path form) — pass this to
    LocalRunner/WSLRunner's ``env_bin_dir`` so subsequent pipeline commands
    can find salmon/hisat2/etc. without depending on any shell startup hook.
    """
    native_bin = runner.to_native_path(micromamba_bin)
    native_root = runner.to_native_path(mamba_root)
    native_env_yml = runner.to_native_path(str(ENVIRONMENT_YML))

    on_output("Making micromamba executable...")
    handle = runner.run_shell(f"chmod +x {shlex.quote(native_bin)}")
    exit_code = run_and_block(handle, on_output)
    if exit_code != 0:
        raise RuntimeError("Failed to chmod micromamba binary")

    on_output("Creating the 'rnaseq' environment (salmon/hisat2/samtools/RSeQC/R)...")
    on_output("This can take 10-15 minutes the first time.")
    create_cmd = (
        f"MAMBA_ROOT_PREFIX={shlex.quote(native_root)} "
        f"{shlex.quote(native_bin)} create -y -n {ENV_NAME} -f {shlex.quote(native_env_yml)}"
    )
    handle = runner.run_shell(create_cmd)
    exit_code = run_and_block(handle, on_output)
    if exit_code != 0:
        raise RuntimeError("micromamba environment creation failed — see log above.")

    on_output("Environment created successfully.")
    return str(env_bin_dir(mamba_root))


def env_bin_dir(mamba_root: str) -> Path:
    return Path(mamba_root) / "envs" / ENV_NAME / "bin"


def verify_environment(
    runner: CommandRunner, on_output: OutputCallback = lambda line: None
) -> dict[str, bool]:
    """Runs each tool's --version check and returns a per-tool pass/fail
    map. Assumes ``runner`` was constructed with ``env_bin_dir`` pointing at
    the rnaseq environment's bin/ (see install_environment's return value)
    so these resolve without any shell activation step. Reports every
    failure explicitly rather than a single generic 'setup failed'."""
    results: dict[str, bool] = {}
    for label, argv in VERSION_CHECKS.items():
        handle = runner.run(argv)
        lines: list[str] = []
        exit_code = run_and_block(handle, lines.append)
        ok = exit_code == 0
        results[label] = ok
        status = "OK" if ok else "MISSING/FAILED"
        on_output(f"{label}: {status}")
        if not ok and lines:
            on_output("  " + lines[-1])
    return results
