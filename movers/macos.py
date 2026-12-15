"""macOS native mouse mover using CoreGraphics CGEventPost via ctypes.

Checks Accessibility permission via AXIsProcessTrusted() and NEVER requests
Screen Recording permission or uses screen-capture APIs.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import sys
from typing import Optional, Tuple

from .base import (
    BaseMouseMover,
    DependencyMissingError,
    InputPermissionError,
    PlatformAPIError,
    ScreenBounds,
    UnsupportedEnvironmentError,
)

CGFloat = ctypes.c_double if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_float

kCGEventMouseMoved = 5
kCGMouseButtonLeft = 0
kCGHIDEventTap = 0

MACOS_ACCESSIBILITY_INSTRUCTIONS = (
    "macOS Accessibility permission is required to move the cursor.\n"
    "Screen Recording permission is NOT needed and will NOT be requested.\n"
    "To grant Accessibility permission:\n"
    "  1. Open System Settings -> Privacy & Security -> Accessibility\n"
    "  2. Enable your terminal app (e.g., Terminal, iTerm2) or Python interpreter\n"
    "  3. Re-run this utility\n"
    "Alternatively, run with --stealth to keep the Mac awake without moving the cursor."
)


class CGPoint(ctypes.Structure):
    _fields_ = [("x", CGFloat), ("y", CGFloat)]


class CGSize(ctypes.Structure):
    _fields_ = [("width", CGFloat), ("height", CGFloat)]


class CGRect(ctypes.Structure):
    _fields_ = [("origin", CGPoint), ("size", CGSize)]


class MacOSMouseMover(BaseMouseMover):
    """Native macOS cursor mover using CoreGraphics CGEventPost."""

    backend_name = "macos-coregraphics"

    def __init__(
        self,
        coregraphics_lib=None,
        appservices_lib=None,
        corefoundation_lib=None,
        sleep_fn=None,
        rng=None,
    ) -> None:
        kwargs = {"rng": rng}
        if sleep_fn is not None:
            kwargs["sleep_fn"] = sleep_fn
        super().__init__(**kwargs)
        self._cg = coregraphics_lib
        self._ax = appservices_lib
        self._cf = corefoundation_lib

    @staticmethod
    def _load_framework(explicit_lib, name: str, fallback_path: str):
        if explicit_lib is not None:
            return explicit_lib
        lib_path = ctypes.util.find_library(name) or fallback_path
        try:
            return ctypes.CDLL(lib_path)
        except OSError as exc:
            raise DependencyMissingError(
                f"Failed to load macOS framework '{name}' ({lib_path}): {exc}"
            ) from exc

    @staticmethod
    def _configure_signatures(cg, ax, cf) -> None:
        ax.AXIsProcessTrusted.argtypes = []
        ax.AXIsProcessTrusted.restype = ctypes.c_bool

        cg.CGEventCreate.argtypes = [ctypes.c_void_p]
        cg.CGEventCreate.restype = ctypes.c_void_p

        cg.CGEventGetLocation.argtypes = [ctypes.c_void_p]
        cg.CGEventGetLocation.restype = CGPoint

        cg.CGEventCreateMouseEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            CGPoint,
            ctypes.c_uint32,
        ]
        cg.CGEventCreateMouseEvent.restype = ctypes.c_void_p

        cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
        cg.CGEventPost.restype = None

        cg.CGMainDisplayID.argtypes = []
        cg.CGMainDisplayID.restype = ctypes.c_uint32

        cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
        cg.CGDisplayBounds.restype = CGRect

        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None

    def open(self) -> None:
        if self._opened and self._cg is not None:
            return

        if (
            self._cg is None
            and self._ax is None
            and self._cf is None
            and sys.platform != "darwin"
        ):
            raise UnsupportedEnvironmentError(
                "MacOSMouseMover requires macOS (CoreGraphics)."
            )

        cg = self._load_framework(
            self._cg,
            "CoreGraphics",
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics",
        )
        ax = self._load_framework(
            self._ax,
            "ApplicationServices",
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices",
        )
        cf = self._load_framework(
            self._cf,
            "CoreFoundation",
            "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation",
        )

        self._configure_signatures(cg, ax, cf)

        if not bool(ax.AXIsProcessTrusted()):
            raise InputPermissionError(MACOS_ACCESSIBILITY_INSTRUCTIONS)

        self._cg = cg
        self._ax = ax
        self._cf = cf
        self._opened = True

    def get_screen_bounds(self) -> ScreenBounds:
        if not self._opened or self._cg is None:
            self.open()
        assert self._cg is not None

        display_id = self._cg.CGMainDisplayID()
        rect = self._cg.CGDisplayBounds(display_id)
        width = int(rect.size.width)
        height = int(rect.size.height)
        if width <= 0 or height <= 0:
            raise PlatformAPIError("CoreGraphics CGDisplayBounds returned invalid dimensions.")
        min_x = int(rect.origin.x)
        min_y = int(rect.origin.y)
        return ScreenBounds(min_x, min_y, min_x + width - 1, min_y + height - 1)

    def get_position(self) -> Tuple[int, int]:
        if not self._opened or self._cg is None or self._cf is None:
            self.open()
        assert self._cg is not None and self._cf is not None

        event = self._cg.CGEventCreate(None)
        if not event:
            raise PlatformAPIError("CoreGraphics CGEventCreate failed while reading cursor location.")
        try:
            pt = self._cg.CGEventGetLocation(event)
            return int(round(pt.x)), int(round(pt.y))
        finally:
            self._cf.CFRelease(event)

    def move_to(self, x: int, y: int) -> None:
        if not self._opened or self._cg is None or self._cf is None:
            self.open()
        assert self._cg is not None and self._cf is not None

        bounds = self.get_screen_bounds()
        clamped_x, clamped_y = bounds.clamp(int(x), int(y))
        point = CGPoint(float(clamped_x), float(clamped_y))
        event = self._cg.CGEventCreateMouseEvent(
            None,
            kCGEventMouseMoved,
            point,
            kCGMouseButtonLeft,
        )
        if not event:
            raise PlatformAPIError("CoreGraphics CGEventCreateMouseEvent failed.")
        try:
            self._cg.CGEventPost(kCGHIDEventTap, event)
        finally:
            self._cf.CFRelease(event)
