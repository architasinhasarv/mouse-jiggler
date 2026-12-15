"""Windows native mouse mover using Win32 SendInput via ctypes.

Never uses remote desktop or screen-sharing APIs.
"""

from __future__ import annotations

import ctypes
import sys
from typing import Optional, Tuple

from .base import (
    BaseMouseMover,
    PlatformAPIError,
    ScreenBounds,
    UnsupportedEnvironmentError,
)

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

SM_CXSCREEN = 0
SM_CYSCREEN = 1
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

ULONG_PTR = ctypes.c_size_t


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]


def _get_last_error() -> int:
    get_err = getattr(ctypes, "get_last_error", None)
    return int(get_err()) if callable(get_err) else 0


def normalize_virtual_coordinate(coord: int, origin: int, span: int) -> int:
    """Convert pixel coordinate to 0..65535 absolute virtual-desktop coordinate."""
    if span <= 1:
        return 0
    return int(round(((coord - origin) * 65535) / (span - 1)))


class WindowsMouseMover(BaseMouseMover):
    """Native Windows cursor mover using user32.SendInput and GetCursorPos."""

    backend_name = "windows-sendinput"

    def __init__(self, user32_lib=None, sleep_fn=None, rng=None) -> None:
        kwargs = {"rng": rng}
        if sleep_fn is not None:
            kwargs["sleep_fn"] = sleep_fn
        super().__init__(**kwargs)
        self._user32 = user32_lib

    def open(self) -> None:
        if self._user32 is None:
            if not sys.platform.startswith("win") and sys.platform != "cygwin":
                raise UnsupportedEnvironmentError(
                    "WindowsMouseMover requires Windows (user32.dll)."
                )
            try:
                user32 = ctypes.WinDLL("user32", use_last_error=True)
            except OSError as exc:
                raise PlatformAPIError(f"Failed to load user32.dll: {exc}") from exc

            user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
            user32.GetCursorPos.restype = ctypes.c_int

            user32.GetSystemMetrics.argtypes = [ctypes.c_int]
            user32.GetSystemMetrics.restype = ctypes.c_int

            user32.SendInput.argtypes = [
                ctypes.c_uint,
                ctypes.POINTER(INPUT),
                ctypes.c_int,
            ]
            user32.SendInput.restype = ctypes.c_uint
            self._user32 = user32

        self._opened = True

    def _get_virtual_rect(self) -> Tuple[int, int, int, int]:
        if not self._opened or self._user32 is None:
            self.open()
        assert self._user32 is not None

        vx = int(self._user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
        vy = int(self._user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
        vw = int(self._user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
        vh = int(self._user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
        if vw <= 0 or vh <= 0:
            vx, vy = 0, 0
            vw = int(self._user32.GetSystemMetrics(SM_CXSCREEN))
            vh = int(self._user32.GetSystemMetrics(SM_CYSCREEN))
        if vw <= 0 or vh <= 0:
            raise PlatformAPIError("Windows GetSystemMetrics returned invalid screen dimensions.")
        return vx, vy, vw, vh

    def get_screen_bounds(self) -> ScreenBounds:
        vx, vy, vw, vh = self._get_virtual_rect()
        return ScreenBounds(vx, vy, vx + vw - 1, vy + vh - 1)

    def get_position(self) -> Tuple[int, int]:
        if not self._opened or self._user32 is None:
            self.open()
        assert self._user32 is not None

        point = POINT()
        ok = self._user32.GetCursorPos(ctypes.byref(point))
        if not ok:
            err = _get_last_error()
            raise PlatformAPIError(f"Windows GetCursorPos failed (error code {err}).")
        return int(point.x), int(point.y)

    def move_to(self, x: int, y: int) -> None:
        if not self._opened or self._user32 is None:
            self.open()
        assert self._user32 is not None

        vx, vy, vw, vh = self._get_virtual_rect()
        bounds = ScreenBounds(vx, vy, vx + vw - 1, vy + vh - 1)
        clamped_x, clamped_y = bounds.clamp(int(x), int(y))

        abs_x = normalize_virtual_coordinate(clamped_x, vx, vw)
        abs_y = normalize_virtual_coordinate(clamped_y, vy, vh)

        inp = INPUT()
        inp.type = INPUT_MOUSE
        inp.union.mi = MOUSEINPUT(
            dx=abs_x,
            dy=abs_y,
            mouseData=0,
            dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
            time=0,
            dwExtraInfo=0,
        )

        sent = self._user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        if sent != 1:
            err = _get_last_error()
            raise PlatformAPIError(
                f"Windows SendInput failed (sent={sent}, error code {err})."
            )
