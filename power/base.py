"""Base interface for native OS sleep and idle inhibitors."""

from __future__ import annotations

from abc import ABC, abstractmethod


class BasePowerInhibitor(ABC):
    """Prevents OS sleep and idle lock using native power-management APIs."""

    backend_name: str = "none"

    def __init__(self) -> None:
        self._active = False

    @property
    def is_active(self) -> bool:
        return self._active

    def __enter__(self) -> "BasePowerInhibitor":
        self.inhibit()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.uninhibit()

    @abstractmethod
    def inhibit(self, reason: str = "Keeping system awake") -> bool:
        """Activate sleep/idle inhibition. Returns True if inhibition is active."""

    @abstractmethod
    def uninhibit(self) -> None:
        """Release any active sleep/idle inhibition."""
