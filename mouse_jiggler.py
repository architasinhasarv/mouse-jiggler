#!/usr/bin/env python3
"""Cross-Platform Smart Mouse Jiggler - Native Cursor Mover & Sleep Inhibitor.

Moves the physical mouse cursor slightly at configurable intervals using each
OS's native local input API (Linux X11 XTest, Linux Wayland /dev/uinput,
Windows SendInput, macOS CGEventPost). Never initiates screen sharing,
remote desktop sessions, or screen recording.
"""

from __future__ import annotations

import argparse
import signal
import sys
import time
from typing import Callable, Optional, Sequence, TextIO

from movers import (
    InvalidConfigurationError,
    MouseJigglerError,
    SUPPORTED_PLATFORMS,
    create_mover,
    detect_platform,
)
from power import create_power_inhibitor


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description=(
            "Cross-Platform Smart Mouse Jiggler - Native cursor movement and "
            "sleep prevention without screen sharing or remote desktop."
        )
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=30.0,
        help="Seconds between cursor movements (default: 30)",
    )
    parser.add_argument(
        "--movement",
        "--pixels",
        dest="movement",
        type=int,
        default=15,
        help="Cursor movement distance in pixels (default: 15)",
    )
    parser.add_argument(
        "--dwell",
        type=float,
        default=1.0,
        help="Seconds to pause before returning cursor to original position (default: 1.0)",
    )
    parser.add_argument(
        "--step-delay",
        type=float,
        default=0.03,
        help="Seconds between smooth movement steps for visible cursor glide (default: 0.03)",
    )
    parser.add_argument(
        "--stealth",
        action="store_true",
        help="Run in stealth mode (prevent sleep without moving the cursor)",
    )
    parser.add_argument(
        "--platform",
        choices=SUPPORTED_PLATFORMS,
        default="auto",
        help="Target platform backend (default: auto)",
    )
    return parser.parse_args(argv)


def validate_config(args: argparse.Namespace) -> None:
    """Validate CLI configuration values."""
    if args.interval <= 0:
        raise InvalidConfigurationError(
            f"Invalid --interval value ({args.interval}). Must be greater than 0 seconds."
        )
    if args.movement < 1:
        raise InvalidConfigurationError(
            f"Invalid --movement value ({args.movement}). Must be at least 1 pixel."
        )
    if args.dwell < 0:
        raise InvalidConfigurationError(
            f"Invalid --dwell value ({args.dwell}). Cannot be negative."
        )
    if args.step_delay < 0:
        raise InvalidConfigurationError(
            f"Invalid --step-delay value ({args.step_delay}). Cannot be negative."
        )
    detect_platform(args.platform)


def _format_elapsed(seconds: int) -> str:
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def run_jiggler(
    args: argparse.Namespace,
    mover_factory: Callable[..., object] = create_mover,
    inhibitor_factory: Callable[..., object] = create_power_inhibitor,
    sleep_fn: Callable[[float], None] = time.sleep,
    time_fn: Callable[[], float] = time.time,
    max_cycles: Optional[int] = None,
    stdout: Optional[TextIO] = None,
    stderr: Optional[TextIO] = None,
) -> int:
    """Execute the jiggler loop and return a process exit code."""
    out = sys.stdout if stdout is None else stdout
    err = sys.stderr if stderr is None else stderr

    try:
        validate_config(args)
        resolved_platform = detect_platform(args.platform)
    except MouseJigglerError as exc:
        print(f"[Error] {exc}", file=err)
        return 2

    mover = None
    inhibitor = None

    try:
        if not args.stealth:
            mover = mover_factory(platform=args.platform, sleep_fn=sleep_fn)
            mover.open()

        inhibitor = inhibitor_factory(platform=args.platform)
        inhibit_active = inhibitor.inhibit("Keeping system awake")
    except MouseJigglerError as exc:
        if mover is not None:
            mover.close()
        print(f"[Error] {exc}", file=err)
        return 1
    except Exception as exc:
        if mover is not None:
            mover.close()
        print(f"[Error] Unexpected initialization failure: {exc}", file=err)
        return 1

    stop_requested = False

    def _handle_signal(signum, frame) -> None:
        nonlocal stop_requested
        del signum, frame
        stop_requested = True
        raise KeyboardInterrupt

    prev_sigint = signal.getsignal(signal.SIGINT)
    prev_sigterm = signal.getsignal(signal.SIGTERM)
    try:
        signal.signal(signal.SIGINT, _handle_signal)
        signal.signal(signal.SIGTERM, _handle_signal)
    except ValueError:
        # Running outside the main thread (e.g., certain test runners).
        pass

    backend_label = (
        "STEALTH (No cursor motion)"
        if args.stealth
        else f"NATIVE ({mover.backend_name})"
    )
    inhibit_label = (
        f"ACTIVE ({inhibitor.backend_name})"
        if inhibit_active
        else "UNAVAILABLE (Cursor movement only)"
        if not args.stealth
        else "UNAVAILABLE (Could not acquire OS sleep inhibitor)"
    )

    print("=" * 65, file=out)
    print("      SMART MOUSE JIGGLER — NATIVE KEEP-AWAKE UTILITY", file=out)
    print("=" * 65, file=out)
    print(f"  Platform:           {resolved_platform}", file=out)
    print(f"  Mode:               {backend_label}", file=out)
    print(f"  Interval:           Every {args.interval:g}s", file=out)
    if not args.stealth:
        print(f"  Movement:           {args.movement}px (dwell {int(args.dwell * 1000)}ms, returns to origin)", file=out)
    print(f"  OS Sleep Inhibit:   {inhibit_label}", file=out)
    print("=" * 65, file=out)
    print("  Status: RUNNING. Press Ctrl+C at any time to stop.", file=out)
    print("-" * 65, file=out)
    out.flush()

    start_time = time_fn()
    move_count = 0

    try:
        while max_cycles is None or move_count < max_cycles:
            remaining = float(args.interval)
            while remaining > 0 and not stop_requested:
                elapsed = max(0, int(time_fn() - start_time))
                out.write(
                    f"\r  [RUNNING] {_format_elapsed(elapsed)} | "
                    f"Cycles: {move_count:<4} | Next in: {remaining:5.1f}s   "
                )
                out.flush()
                step = min(1.0, remaining)
                sleep_fn(step)
                remaining -= step

            if stop_requested:
                break

            if args.stealth:
                move_count += 1
                out.write(
                    f"\r  [PULSE #{move_count}] System kept awake (Stealth Mode).              \n"
                )
                out.flush()
            else:
                assert mover is not None
                result = mover.jiggle(
                    distance=args.movement,
                    dwell_seconds=args.dwell,
                    step_delay=args.step_delay,
                )
                move_count += 1
                if result.start_pos is not None and result.target_pos is not None:
                    detail = (
                        f"{result.direction_label} "
                        f"{result.start_pos} -> {result.target_pos} -> {result.end_pos}"
                    )
                else:
                    detail = f"{result.direction_label} ({result.dx:+d}, {result.dy:+d}) -> returned"
                out.write(f"\r  [MOVE #{move_count}] {detail}          \n")
                out.flush()

    except KeyboardInterrupt:
        print("\n\n[Smart Mouse Jiggler] Stopped cleanly.", file=out)
        out.flush()
        return 0
    except MouseJigglerError as exc:
        print(f"\n[Error] {exc}", file=err)
        err.flush()
        return 1
    except Exception as exc:
        print(f"\n[Error] Unexpected runtime failure: {exc}", file=err)
        err.flush()
        return 1
    finally:
        if mover is not None:
            mover.close()
        if inhibitor is not None:
            inhibitor.uninhibit()
        try:
            signal.signal(signal.SIGINT, prev_sigint)
            signal.signal(signal.SIGTERM, prev_sigterm)
        except ValueError:
            pass

    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    return run_jiggler(args)


if __name__ == "__main__":
    sys.exit(main())
