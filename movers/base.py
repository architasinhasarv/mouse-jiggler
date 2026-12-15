"""Base abstractions, errors, and geometry helpers for native mouse movers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
import random
import time
from typing import Optional, Sequence, Tuple


class MouseJigglerError(Exception):
    """Base exception for Mouse Jiggler errors."""


class DependencyMissingError(MouseJigglerError):
    """Raised when a required OS library or Python package is missing."""


class InputPermissionError(MouseJigglerError):
    """Raised when OS input permissions (e.g., uinput, Accessibility) are missing."""


class UnsupportedEnvironmentError(MouseJigglerError):
    """Raised when the current OS or display environment is unsupported."""


class PlatformAPIError(MouseJigglerError):
    """Raised when a native platform API call fails."""


class InvalidConfigurationError(MouseJigglerError):
    """Raised when user-supplied configuration options are invalid."""


@dataclass(frozen=True)
class ScreenBounds:
    """Inclusive virtual screen coordinate bounds."""

    min_x: int
    min_y: int
    max_x: int
    max_y: int

    def clamp(self, x: int, y: int) -> Tuple[int, int]:
        """Clamp coordinates so they stay strictly within screen bounds."""
        clamped_x = max(self.min_x, min(self.max_x, x))
        clamped_y = max(self.min_y, min(self.max_y, y))
        return clamped_x, clamped_y


@dataclass(frozen=True)
class MoveResult:
    """Summary of a single jiggle movement cycle."""

    direction_label: str
    dx: int
    dy: int
    start_pos: Optional[Tuple[int, int]]
    target_pos: Optional[Tuple[int, int]]
    end_pos: Optional[Tuple[int, int]]


DEFAULT_DIRECTIONS: Tuple[Tuple[str, int, int], ...] = (
    ("Right", 1, 0),
    ("Down", 0, 1),
    ("Left", -1, 0),
    ("Up", 0, -1),
    ("Diagonal Down-Right", 1, 1),
    ("Diagonal Up-Left", -1, -1),
    ("Diagonal Up-Right", 1, -1),
    ("Diagonal Down-Left", -1, 1),
)


def choose_movement_delta(
    distance: int,
    directions: Sequence[Tuple[str, int, int]] = DEFAULT_DIRECTIONS,
    rng: Optional[random.Random] = None,
) -> Tuple[str, int, int]:
    """Select a small randomized movement direction and pixel delta."""
    if distance < 1:
        raise InvalidConfigurationError("Movement distance must be at least 1 pixel.")
    chooser = rng if rng is not None else random
    label, ux, uy = chooser.choice(directions)
    return label, ux * distance, uy * distance


def compute_bounded_target(
    pos_x: int,
    pos_y: int,
    dx: int,
    dy: int,
    bounds: Optional[ScreenBounds],
) -> Tuple[int, int]:
    """Compute a target position inside screen bounds, flipping axis if at an edge."""
    if bounds is None:
        return pos_x + dx, pos_y + dy

    target_x = pos_x + dx
    if target_x < bounds.min_x or target_x > bounds.max_x:
        flipped_x = pos_x - dx
        target_x = flipped_x if bounds.min_x <= flipped_x <= bounds.max_x else target_x

    target_y = pos_y + dy
    if target_y < bounds.min_y or target_y > bounds.max_y:
        flipped_y = pos_y - dy
        target_y = flipped_y if bounds.min_y <= flipped_y <= bounds.max_y else target_y

    return bounds.clamp(target_x, target_y)


class BaseMouseMover(ABC):
    """Common interface for all platform-specific native mouse movers."""

    backend_name: str = "base"

    def __init__(self, sleep_fn=time.sleep, rng: Optional[random.Random] = None) -> None:
        self._sleep = sleep_fn
        self._rng = rng
        self._opened = False

    def __enter__(self) -> "BaseMouseMover":
        self.open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def open(self) -> None:
        """Initialize any native input handles or virtual devices."""
        self._opened = True

    def close(self) -> None:
        """Release any native input handles or virtual devices."""
        self._opened = False

    @abstractmethod
    def get_position(self) -> Optional[Tuple[int, int]]:
        """Return current cursor position (x, y) if readable, or None."""

    def get_screen_bounds(self) -> Optional[ScreenBounds]:
        """Return virtual screen bounds if supported by the platform."""
        return None

    @abstractmethod
    def move_to(self, x: int, y: int) -> None:
        """Move the cursor to an absolute screen coordinate."""

    def move_relative(self, dx: int, dy: int) -> None:
        """Move the cursor by a relative delta (dx, dy)."""
        pos = self.get_position()
        if pos is None:
            raise PlatformAPIError("Relative movement is not implemented for this backend.")
        target_x, target_y = compute_bounded_target(
            pos[0], pos[1], dx, dy, self.get_screen_bounds()
        )
        self.move_to(target_x, target_y)

    def jiggle(
        self,
        distance: int = 15,
        dwell_seconds: float = 1.0,
        step_delay: float = 0.03,
    ) -> MoveResult:
        """Move the cursor smoothly, dwell so it is clearly visible, and return."""
        if distance < 1:
            raise InvalidConfigurationError("Movement distance must be at least 1 pixel.")
        if dwell_seconds < 0:
            raise InvalidConfigurationError("Dwell duration cannot be negative.")
        if step_delay < 0:
            raise InvalidConfigurationError("Step delay cannot be negative.")

        if not self._opened:
            self.open()

        label, dx, dy = choose_movement_delta(distance, rng=self._rng)
        start_pos = self.get_position()

        if start_pos is not None:
            bounds = self.get_screen_bounds()
            target_x, target_y = compute_bounded_target(
                start_pos[0], start_pos[1], dx, dy, bounds
            )
            actual_dx = target_x - start_pos[0]
            actual_dy = target_y - start_pos[1]
            deltas = _split_smooth_deltas(actual_dx, actual_dy, step_delay)

            cur_x, cur_y = start_pos
            for idx, (step_dx, step_dy) in enumerate(deltas):
                cur_x += step_dx
                cur_y += step_dy
                self.move_to(cur_x, cur_y)
                if step_delay > 0 and idx < len(deltas) - 1:
                    self._sleep(step_delay)

            if dwell_seconds > 0:
                self._sleep(dwell_seconds)

            for idx, (step_dx, step_dy) in enumerate(reversed(deltas)):
                cur_x -= step_dx
                cur_y -= step_dy
                self.move_to(cur_x, cur_y)
                if step_delay > 0 and idx < len(deltas) - 1:
                    self._sleep(step_delay)

            end_pos = self.get_position() or start_pos
            return MoveResult(
                direction_label=label,
                dx=actual_dx,
                dy=actual_dy,
                start_pos=start_pos,
                target_pos=(target_x, target_y),
                end_pos=end_pos,
            )

        # Relative-only backend (e.g., Linux /dev/uinput on Wayland)
        deltas = _split_smooth_deltas(dx, dy, step_delay)
        for idx, (step_dx, step_dy) in enumerate(deltas):
            self.move_relative(step_dx, step_dy)
            if step_delay > 0 and idx < len(deltas) - 1:
                self._sleep(step_delay)

        if dwell_seconds > 0:
            self._sleep(dwell_seconds)

        for idx, (step_dx, step_dy) in enumerate(reversed(deltas)):
            self.move_relative(-step_dx, -step_dy)
            if step_delay > 0 and idx < len(deltas) - 1:
                self._sleep(step_delay)

        return MoveResult(
            direction_label=label,
            dx=dx,
            dy=dy,
            start_pos=None,
            target_pos=None,
            end_pos=None,
        )


def _split_smooth_deltas(
    dx: int, dy: int, step_delay: float, max_steps: int = 25
) -> Tuple[Tuple[int, int], ...]:
    """Break (dx, dy) into smooth integer steps whose sum equals (dx, dy)."""
    if step_delay <= 0 or (dx == 0 and dy == 0):
        return ((dx, dy),)

    steps = min(max(abs(dx), abs(dy)), max_steps)
    increments = []
    prev_x = 0
    prev_y = 0
    for i in range(1, steps + 1):
        curr_x = int(round(dx * i / steps))
        curr_y = int(round(dy * i / steps))
        increments.append((curr_x - prev_x, curr_y - prev_y))
        prev_x, prev_y = curr_x, curr_y
    return tuple(increments)
