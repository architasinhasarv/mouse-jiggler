"""Windows native sleep/idle inhibitor using SetThreadExecutionState."""

from __future__ import annotations

import ctypes
import sys

from .base import BasePowerInhibitor

ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002
ES_CONTINUOUS = 0x80000000


class WindowsPowerInhibitor(BasePowerInhibitor):
    """Prevents Windows sleep and display idle via kernel32.SetThreadExecutionState."""

    backend_name = "windows-execution-state"

    def __init__(self, kernel32_lib=None) -> None:
        super().__init__()
        self._kernel32 = kernel32_lib

    def _get_kernel32(self):
        if self._kernel32 is not None:
            return self._kernel32
        if not sys.platform.startswith("win") and sys.platform != "cygwin":
            return None
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.SetThreadExecutionState.argtypes = [ctypes.c_uint32]
        kernel32.SetThreadExecutionState.restype = ctypes.c_uint32
        self._kernel32 = kernel32
        return self._kernel32

    def inhibit(self, reason: str = "Keeping system awake") -> bool:
        del reason
        try:
            k32 = self._get_kernel32()
            if k32 is None:
                return False
            flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
            prev_state = k32.SetThreadExecutionState(flags)
            self._active = prev_state != 0
            return self._active
        except Exception:
            return False

    def uninhibit(self) -> None:
        if not self._active:
            return
        try:
            k32 = self._get_kernel32()
            if k32 is not None:
                k32.SetThreadExecutionState(ES_CONTINUOUS)
        except Exception:
            pass
        finally:
            self._active = False
