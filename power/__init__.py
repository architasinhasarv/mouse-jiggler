"""Cross-platform native power/sleep inhibitor factory."""

from __future__ import annotations

from typing import Optional

from movers import detect_platform

from .base import BasePowerInhibitor
from .linux import LinuxPowerInhibitor
from .macos import MacOSPowerInhibitor
from .windows import WindowsPowerInhibitor


def create_power_inhibitor(
    platform: str = "auto",
    sys_platform: Optional[str] = None,
    **kwargs,
) -> BasePowerInhibitor:
    """Create the native sleep inhibitor for the detected or specified platform."""
    resolved = detect_platform(platform, sys_platform=sys_platform)
    if resolved == "linux":
        return LinuxPowerInhibitor(**kwargs)
    if resolved == "windows":
        return WindowsPowerInhibitor(**kwargs)
    if resolved == "macos":
        return MacOSPowerInhibitor(**kwargs)
    raise ValueError(f"Unsupported platform: {resolved}")


__all__ = [
    "BasePowerInhibitor",
    "LinuxPowerInhibitor",
    "MacOSPowerInhibitor",
    "WindowsPowerInhibitor",
    "create_power_inhibitor",
]
