"""Native command execution for Mac (and any other real POSIX platform):
tools run directly on the local PATH, no WSL layer involved.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment

from rnaseq_app.core.runner import CommandRunner, RunHandle


class LocalRunner(CommandRunner):
    """Runs commands via ``bash -lc "<script>"``, using the app-managed
    micromamba environment's bin directory prepended to PATH.
    """

    def __init__(self, env_bin_dir: str | Path | None = None, isolate_shell: bool = False):
        """``isolate_shell`` skips ``~/.bash_profile``/``~/.bashrc`` (bash
        ``--noprofile --norc`` instead of a login shell ``-lc``) so a user's
        own shell config — e.g. a ``conda init`` block sourcing a
        different, version-mismatched ``salmon`` onto PATH — can't shadow
        the tools this runner was explicitly pointed at via
        ``set_env_bin_dir``. Used by the self-contained bundled build;
        left off by default so the full Setup-tab-driven app keeps
        whatever shell environment the user's install step relied on."""
        self._env_bin_dir = str(env_bin_dir) if env_bin_dir else None
        self._isolate_shell = isolate_shell

    def set_env_bin_dir(self, env_bin_dir: str | Path | None) -> None:
        self._env_bin_dir = str(env_bin_dir) if env_bin_dir else None

    def to_native_path(self, path: str) -> str:
        return path

    def run_shell(self, script: str, cwd: str | None = None) -> RunHandle:
        process = QProcess()
        if cwd:
            process.setWorkingDirectory(cwd)
        if self._env_bin_dir:
            # Start from the full parent environment (systemEnvironment()),
            # not QProcess's own default (which is empty and would drop
            # HOME/LANG/etc. entirely once we call setProcessEnvironment).
            env = QProcessEnvironment.systemEnvironment()
            existing_path = env.value("PATH", "")
            env.insert(
                "PATH",
                f"{self._env_bin_dir}:{existing_path}" if existing_path else self._env_bin_dir,
            )
            process.setProcessEnvironment(env)

        process.setProgram("bash")
        if self._isolate_shell:
            process.setArguments(["--noprofile", "--norc", "-c", script])
        else:
            process.setArguments(["-lc", script])

        handle = RunHandle(process, cancel_fn=process.kill)
        process.start()
        return handle
