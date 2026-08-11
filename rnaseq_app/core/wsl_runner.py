"""Windows command execution: shells out to ``wsl.exe`` since Salmon,
HISAT2, samtools and RSeQC have no native Windows builds.

Assumes a WSL2 distro is already present and that the app's one-click
"install environment" step (see setup/tool_install.py) has already created a
micromamba environment named ``rnaseq`` inside it. Rather than depending on
a shell-startup hook (``micromamba activate`` needs ``micromamba shell
init`` to have wired itself into ``~/.bashrc`` first, which is one more
thing that can silently fail to take effect), this runner just prepends the
env's known ``bin/`` directory straight onto ``PATH`` for every command —
one less moving part.
"""

from __future__ import annotations

import shlex
from pathlib import PureWindowsPath

from PySide6.QtCore import QProcess

from rnaseq_app.core.runner import CommandRunner, RunHandle


def winpath_to_wsl(path: str) -> str:
    """Translate a Windows path (``C:\\Users\\user\\My Folder``) into its
    WSL-visible form (``/mnt/c/Users/user/My Folder``). Paths that are
    already POSIX-style (no drive letter) are passed through with
    backslashes normalized to forward slashes.
    """
    win_path = PureWindowsPath(path)
    drive = win_path.drive
    if not drive:
        return path.replace("\\", "/")
    drive_letter = drive.rstrip(":").lower()
    posix_form = win_path.as_posix()
    rest = posix_form[len(drive):]
    return f"/mnt/{drive_letter}{rest}"


class WSLRunner(CommandRunner):
    def __init__(self, distro_name: str = "Ubuntu", env_bin_dir: str | None = None):
        """``env_bin_dir``, if given, is the rnaseq micromamba env's bin/
        directory in the app's own (Windows) path form — it gets translated
        to its WSL-visible form and prepended to PATH for every command."""
        self._distro = distro_name
        self._env_bin_dir = env_bin_dir
        self._run_counter = 0

    def set_env_bin_dir(self, env_bin_dir: str | None) -> None:
        self._env_bin_dir = env_bin_dir

    def to_native_path(self, path: str) -> str:
        return winpath_to_wsl(path)

    def _pidfile(self, run_id: int) -> str:
        return f"/tmp/rnaseq_app_run_{run_id}.pid"

    def run_shell(self, script: str, cwd: str | None = None) -> RunHandle:
        self._run_counter += 1
        run_id = self._run_counter
        pidfile = self._pidfile(run_id)

        shell_cmd = script
        if cwd:
            shell_cmd = f"cd {shlex.quote(self.to_native_path(cwd))} && {shell_cmd}"

        path_prefix = ""
        if self._env_bin_dir:
            wsl_bin_dir = self.to_native_path(self._env_bin_dir)
            path_prefix = f'export PATH={shlex.quote(wsl_bin_dir)}:"$PATH"; '

        # `setsid` makes bash the leader of a new process group, so `$$`
        # (captured before `exec` replaces the shell with the real command,
        # keeping the same PID) is a valid target for a process-group kill
        # on cancel — killing just the `wsl.exe` wrapper process would NOT
        # reliably stop the Linux-side command it launched.
        script = f"{path_prefix}echo $$ > {shlex.quote(pidfile)}; exec {shell_cmd}"

        process = QProcess()
        process.setProgram("wsl.exe")
        process.setArguments(["-d", self._distro, "--", "setsid", "bash", "-lc", script])

        def cancel() -> None:
            killer = QProcess()
            killer.start(
                "wsl.exe",
                [
                    "-d",
                    self._distro,
                    "--",
                    "bash",
                    "-lc",
                    f"[ -f {shlex.quote(pidfile)} ] && kill -TERM -$(cat {shlex.quote(pidfile)}) 2>/dev/null",
                ],
            )
            killer.waitForFinished(5000)
            # Also kill the wrapper in case the group kill above didn't
            # land (e.g. pidfile was never written yet).
            process.kill()

        handle = RunHandle(process, cancel_fn=cancel)
        process.start()
        return handle
