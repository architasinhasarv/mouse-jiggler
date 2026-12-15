"""macOS native sleep/idle inhibitor using the built-in caffeinate utility."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

from .base import BasePowerInhibitor


class MacOSPowerInhibitor(BasePowerInhibitor):
    """Prevents macOS idle/display sleep via native caffeinate (-d -i -w <pid>)."""

    backend_name = "macos-caffeinate"

    def __init__(self, popen_fn=subprocess.Popen, which_fn=shutil.which) -> None:
        super().__init__()
        self._popen = popen_fn
        self._which = which_fn
        self._proc = None

    def inhibit(self, reason: str = "Keeping system awake") -> bool:
        del reason
        if self._active and self._proc is not None:
            return True

        caffeinate_path = self._which("caffeinate")
        if not caffeinate_path and sys.platform == "darwin":
            caffeinate_path = "/usr/bin/caffeinate"
        if not caffeinate_path:
            return False

        try:
            self._proc = self._popen(
                [caffeinate_path, "-d", "-i", "-w", str(os.getpid())],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._active = True
            return True
        except Exception:
            self._proc = None
            return False

    def uninhibit(self) -> None:
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=2)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            finally:
                self._proc = None
        self._active = False
