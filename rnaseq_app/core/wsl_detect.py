"""Best-effort WSL2 availability check for Windows. Deliberately does NOT
attempt to install or repair WSL itself (see plan: v1 assumes WSL2 is
already present and only points the user at Microsoft's install docs if
it's missing) — this just answers "is it there and usable right now".
"""

from __future__ import annotations

import subprocess
import sys

WSL_INSTALL_DOCS_URL = "https://learn.microsoft.com/windows/wsl/install"


def _decode_wsl_output(raw: bytes) -> str:
    # `wsl.exe -l -v` frequently emits UTF-16LE on Windows regardless of
    # console codepage — and, critically, WITHOUT a BOM when stdout isn't a
    # real console (e.g. captured via subprocess.run, as we do here). BOM
    # sniffing alone misses that case, so also detect the "every other byte
    # is null" pattern typical of UTF-16LE-encoded ASCII text.
    if raw[:2] == b"\xff\xfe":
        return raw[2:].decode("utf-16-le", errors="ignore")
    sample = raw[:64]
    if sample and sample.count(b"\x00") > len(sample) // 3:
        return raw.decode("utf-16-le", errors="ignore")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode(errors="ignore")


def check_wsl_available(distro_name: str = "Ubuntu") -> tuple[bool, str]:
    """Returns (ok, message). ``ok`` is True only if wsl.exe responds AND a
    distro whose name contains ``distro_name`` (case-insensitive) is listed.
    """
    if sys.platform != "win32":
        return True, "not applicable (not running on Windows)"

    try:
        result = subprocess.run(
            ["wsl.exe", "-l", "-v"], capture_output=True, timeout=15
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False, f"WSL2 not found. Install it from: {WSL_INSTALL_DOCS_URL}"

    if result.returncode != 0:
        return False, f"WSL2 not available. Install it from: {WSL_INSTALL_DOCS_URL}"

    output = _decode_wsl_output(result.stdout)
    if distro_name.lower() not in output.lower():
        return False, (
            f"WSL2 is installed but no '{distro_name}' distro was found. "
            f"Install one (e.g. `wsl --install -d {distro_name}`) or see {WSL_INSTALL_DOCS_URL}"
        )
    return True, f"WSL2 with '{distro_name}' is ready."
