"""Cross-platform native mouse mover factory and exports."""

from __future__ import annotations

import sys
from typing import Mapping, Optional

from .base import (
    BaseMouseMover,
    DependencyMissingError,
    InputPermissionError,
    InvalidConfigurationError,
    MouseJigglerError,
    MoveResult,
    PlatformAPIError,
    ScreenBounds,
    UnsupportedEnvironmentError,
)
from .linux import (
    LinuxUInputMover,
    LinuxX11Mover,
    create_linux_mover,
    detect_linux_display_server,
)
from .macos import MacOSMouseMover
from .windows import WindowsMouseMover

SUPPORTED_PLATFORMS = ("auto", "linux", "windows", "macos")


def detect_platform(
    platform_arg: str = "auto",
    sys_platform: Optional[str] = None,
) -> str:
    """Resolve '--platform' ('auto', 'linux', 'windows', 'macos') to a canonical OS name."""
    normalized = (platform_arg or "auto").strip().lower()
    if normalized not in SUPPORTED_PLATFORMS:
        raise InvalidConfigurationError(
            f"Unsupported platform '{platform_arg}'. Choose from: {', '.join(SUPPORTED_PLATFORMS)}."
        )

    if normalized != "auto":
        return normalized

    raw_platform = (sys.platform if sys_platform is None else sys_platform).lower()
    if raw_platform.startswith("linux"):
        return "linux"
    if raw_platform.startswith("win") or raw_platform == "cygwin":
        return "windows"
    if raw_platform == "darwin":
        return "macos"

    raise UnsupportedEnvironmentError(
        f"Unsupported operating system '{raw_platform}'."
    )


def create_mover(
    platform: str = "auto",
    sys_platform: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    **kwargs,
) -> BaseMouseMover:
    """Instantiate the native mouse mover for the detected or specified platform."""
    resolved = detect_platform(platform, sys_platform=sys_platform)
    if resolved == "linux":
        return create_linux_mover(env=env, **kwargs)
    if resolved == "windows":
        return WindowsMouseMover(**kwargs)
    if resolved == "macos":
        return MacOSMouseMover(**kwargs)
    raise UnsupportedEnvironmentError(f"Unsupported platform '{resolved}'.")


__all__ = [
    "BaseMouseMover",
    "DependencyMissingError",
    "InputPermissionError",
    "InvalidConfigurationError",
    "LinuxUInputMover",
    "LinuxX11Mover",
    "MacOSMouseMover",
    "MouseJigglerError",
    "MoveResult",
    "PlatformAPIError",
    "SUPPORTED_PLATFORMS",
    "ScreenBounds",
    "UnsupportedEnvironmentError",
    "WindowsMouseMover",
    "create_linux_mover",
    "create_mover",
    "detect_linux_display_server",
    "detect_platform",
]
