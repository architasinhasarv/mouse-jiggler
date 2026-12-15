"""Tests for platform detection, movement geometry, and native mouse movers."""

from __future__ import annotations

import ctypes
import errno
import os
from pathlib import Path
import random
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from movers import (
    DependencyMissingError,
    InputPermissionError,
    InvalidConfigurationError,
    LinuxUInputMover,
    LinuxX11Mover,
    MacOSMouseMover,
    PlatformAPIError,
    ScreenBounds,
    UnsupportedEnvironmentError,
    WindowsMouseMover,
    create_mover,
    detect_linux_display_server,
    detect_platform,
)
from movers.base import choose_movement_delta, compute_bounded_target
from movers.windows import (
    INPUT_MOUSE,
    MOUSEEVENTF_ABSOLUTE,
    MOUSEEVENTF_MOVE,
    MOUSEEVENTF_VIRTUALDESK,
    normalize_virtual_coordinate,
)


class TestNoScreenSharingAPIs(unittest.TestCase):
    """Ensure forbidden screen-sharing / remote-desktop APIs are never present."""

    FORBIDDEN_TOKENS = (
        "org.gnome.Mutter.RemoteDesktop",
        "org.freedesktop.portal.RemoteDesktop",
        "org.freedesktop.portal.ScreenCast",
        "CGRequestScreenCaptureAccess",
        "CGPreflightScreenCaptureAccess",
        "CGWindowListCreateImage",
    )

    def test_no_forbidden_apis_in_source(self) -> None:
        project_root = Path(__file__).resolve().parent.parent
        source_files = [
            project_root / "mouse_jiggler.py",
            *sorted((project_root / "movers").glob("*.py")),
            *sorted((project_root / "power").glob("*.py")),
        ]
        for path in source_files:
            content = path.read_text(encoding="utf-8")
            for token in self.FORBIDDEN_TOKENS:
                self.assertNotIn(
                    token,
                    content,
                    f"Forbidden screen-sharing API '{token}' found in {path}",
                )


class TestPlatformDetection(unittest.TestCase):
    """Tests for OS and Linux display server auto-detection."""

    def test_detect_platform_auto(self) -> None:
        self.assertEqual(detect_platform("auto", sys_platform="linux"), "linux")
        self.assertEqual(detect_platform("auto", sys_platform="win32"), "windows")
        self.assertEqual(detect_platform("auto", sys_platform="darwin"), "macos")

    def test_detect_platform_explicit_and_invalid(self) -> None:
        self.assertEqual(detect_platform("windows", sys_platform="linux"), "windows")
        self.assertEqual(detect_platform("macos", sys_platform="linux"), "macos")
        with self.assertRaises(InvalidConfigurationError):
            detect_platform("solaris")
        with self.assertRaises(UnsupportedEnvironmentError):
            detect_platform("auto", sys_platform="freebsd13")

    def test_detect_linux_display_server(self) -> None:
        # Wayland takes precedence even when XWayland DISPLAY is also set.
        self.assertEqual(
            detect_linux_display_server(
                {"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}
            ),
            "wayland",
        )
        self.assertEqual(
            detect_linux_display_server({"WAYLAND_DISPLAY": "wayland-1", "DISPLAY": ":0"}),
            "wayland",
        )
        self.assertEqual(
            detect_linux_display_server({"XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"}),
            "x11",
        )
        self.assertEqual(detect_linux_display_server({"DISPLAY": ":1"}), "x11")
        with self.assertRaises(UnsupportedEnvironmentError):
            detect_linux_display_server({})

    def test_create_mover_selects_correct_backend(self) -> None:
        wayland_mover = create_mover(
            "auto",
            sys_platform="linux",
            env={"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-0"},
        )
        self.assertIsInstance(wayland_mover, LinuxUInputMover)

        x11_mover = create_mover(
            "auto",
            sys_platform="linux",
            env={"XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"},
        )
        self.assertIsInstance(x11_mover, LinuxX11Mover)

        self.assertIsInstance(create_mover("auto", sys_platform="win32"), WindowsMouseMover)
        self.assertIsInstance(create_mover("auto", sys_platform="darwin"), MacOSMouseMover)


class TestMovementCalculations(unittest.TestCase):
    """Tests for minimal delta generation and screen boundary clamping."""

    def test_choose_movement_delta(self) -> None:
        rng = random.Random(42)
        label, dx, dy = choose_movement_delta(3, rng=rng)
        self.assertTrue(label)
        self.assertIn(abs(dx), (0, 3))
        self.assertIn(abs(dy), (0, 3))
        self.assertTrue(dx != 0 or dy != 0)

        with self.assertRaises(InvalidConfigurationError):
            choose_movement_delta(0)

    def test_compute_bounded_target_clamps_and_flips_at_edges(self) -> None:
        bounds = ScreenBounds(0, 0, 1919, 1079)
        self.assertEqual(compute_bounded_target(500, 500, 3, 0, bounds), (503, 500))
        # Top-left corner: moving (-3, -3) flips inward to (+3, +3)
        self.assertEqual(compute_bounded_target(0, 0, -3, -3, bounds), (3, 3))
        # Bottom-right corner: moving (+3, +3) flips inward to (1916, 1076)
        self.assertEqual(compute_bounded_target(1919, 1079, 3, 3, bounds), (1916, 1076))

    def test_compute_bounded_target_supports_negative_multi_monitor_coords(self) -> None:
        bounds = ScreenBounds(-1920, 0, 1919, 1079)
        self.assertEqual(compute_bounded_target(-1920, 100, -4, 0, bounds), (-1916, 100))
        self.assertEqual(compute_bounded_target(-500, 200, 4, -4, bounds), (-496, 196))


class TestLinuxUInputMover(unittest.TestCase):
    """Tests for Linux Wayland /dev/uinput mover."""

    def test_missing_evdev_dependency_raises_clear_error(self) -> None:
        mover = LinuxUInputMover(evdev_module=None)
        with patch.dict("sys.modules", {"evdev": None}):
            with self.assertRaises(DependencyMissingError) as ctx:
                mover.open()
        self.assertIn("evdev", str(ctx.exception))

    def test_missing_uinput_device_raises_unsupported_error(self) -> None:
        fake_evdev = SimpleNamespace(
            ecodes=SimpleNamespace(EV_REL=2, REL_X=0, REL_Y=1, EV_KEY=1, BTN_LEFT=0x110),
            UInput=MagicMock(),
        )
        mover = LinuxUInputMover(
            uinput_path="/nonexistent/uinput_device",
            evdev_module=fake_evdev,
            sleep_fn=lambda _: None,
        )
        with self.assertRaises(UnsupportedEnvironmentError) as ctx:
            mover.open()
        self.assertIn("modprobe uinput", str(ctx.exception))

    def test_permission_denied_raises_udev_instructions(self) -> None:
        class FakeUInputError(Exception):
            pass

        with tempfile.NamedTemporaryFile() as tmp:
            fake_evdev = SimpleNamespace(
                ecodes=SimpleNamespace(EV_REL=2, REL_X=0, REL_Y=1, EV_KEY=1, BTN_LEFT=0x110),
                uinput=SimpleNamespace(UInputError=FakeUInputError),
                UInput=MagicMock(side_effect=PermissionError(errno.EACCES, "Permission denied")),
            )
            mover = LinuxUInputMover(
                uinput_path=tmp.name,
                evdev_module=fake_evdev,
                sleep_fn=lambda _: None,
            )
            with self.assertRaises(InputPermissionError) as ctx:
                mover.open()
            self.assertIn("99-uinput.rules", str(ctx.exception))

    def test_evdev_uinput_error_cannot_open_for_writing_raises_udev_instructions(self) -> None:
        class FakeUInputError(Exception):
            pass

        with tempfile.NamedTemporaryFile() as tmp:
            fake_evdev = SimpleNamespace(
                ecodes=SimpleNamespace(EV_REL=2, REL_X=0, REL_Y=1, EV_KEY=1, BTN_LEFT=0x110),
                uinput=SimpleNamespace(UInputError=FakeUInputError),
                UInput=MagicMock(
                    side_effect=FakeUInputError('"/dev/uinput" cannot be opened for writing')
                ),
            )
            mover = LinuxUInputMover(
                uinput_path=tmp.name,
                evdev_module=fake_evdev,
                sleep_fn=lambda _: None,
            )
            with self.assertRaises(InputPermissionError) as ctx:
                mover.open()
            self.assertIn("99-uinput.rules", str(ctx.exception))

    def test_jiggle_emits_minimal_relative_move_and_returns(self) -> None:
        with tempfile.NamedTemporaryFile() as tmp:
            fake_device = MagicMock()
            ecodes = SimpleNamespace(EV_REL=2, REL_X=0, REL_Y=1, EV_KEY=1, BTN_LEFT=0x110)
            fake_evdev = SimpleNamespace(ecodes=ecodes, UInput=MagicMock(return_value=fake_device))
            sleeps = []

            mover = LinuxUInputMover(
                uinput_path=tmp.name,
                evdev_module=fake_evdev,
                sleep_fn=sleeps.append,
                rng=random.Random(1),
            )
            with mover:
                result = mover.jiggle(distance=3, dwell_seconds=0.3)

            self.assertIsNone(result.start_pos)
            self.assertIn(0.3, sleeps)
            write_calls = [c.args for c in fake_device.write.call_args_list]
            # Net X and Y displacement across the cycle must cancel out to 0.
            net_x = sum(val for etype, code, val in write_calls if code == ecodes.REL_X)
            net_y = sum(val for etype, code, val in write_calls if code == ecodes.REL_Y)
            self.assertEqual(net_x, 0)
            self.assertEqual(net_y, 0)
            # 3 steps out + 3 steps back = 6 syn() calls with default step_delay
            self.assertEqual(fake_device.syn.call_count, 6)
            fake_device.close.assert_called_once()


class _FakeX11Lib:
    def __init__(self, width=1920, height=1080, start_x=500, start_y=400, fail_open=False):
        self.width = width
        self.height = height
        self.x = start_x
        self.y = start_y
        self.fail_open = fail_open
        self.closed = False
        self.flushed = 0
        self.XOpenDisplay = MagicMock(side_effect=self._open)
        self.XCloseDisplay = MagicMock(side_effect=self._close)
        self.XDefaultScreen = MagicMock(return_value=0)
        self.XRootWindow = MagicMock(return_value=101)
        self.XDisplayWidth = MagicMock(return_value=width)
        self.XDisplayHeight = MagicMock(return_value=height)
        self.XQueryPointer = MagicMock(side_effect=self._query_pointer)
        self.XFlush = MagicMock(side_effect=self._flush)

    def _open(self, name):
        del name
        return 0 if self.fail_open else 0x1234

    def _close(self, display):
        del display
        self.closed = True
        return 0

    def _query_pointer(self, display, root, root_ret, child_ret, rx, ry, wx, wy, mask):
        del display, root, root_ret, child_ret, wx, wy, mask
        rx._obj.value = self.x
        ry._obj.value = self.y
        return 1

    def _flush(self, display):
        del display
        self.flushed += 1
        return 1


class _FakeXTestLib:
    def __init__(self, x11_lib: _FakeX11Lib):
        self.x11 = x11_lib
        self.moves = []
        self.XTestFakeMotionEvent = MagicMock(side_effect=self._motion)

    def _motion(self, display, screen, x, y, delay):
        del display, screen, delay
        self.moves.append((x, y))
        self.x11.x = x
        self.x11.y = y
        return 1


class TestLinuxX11Mover(unittest.TestCase):
    """Tests for Linux X11 XTest mover."""

    def test_open_display_failure_raises_platform_error(self) -> None:
        x11 = _FakeX11Lib(fail_open=True)
        xtst = _FakeXTestLib(x11)
        mover = LinuxX11Mover(display_name=":99", x11_lib=x11, xtst_lib=xtst)
        with self.assertRaises(PlatformAPIError):
            mover.open()

    def test_jiggle_moves_and_restores_original_position(self) -> None:
        x11 = _FakeX11Lib(start_x=500, start_y=400)
        xtst = _FakeXTestLib(x11)
        sleeps = []
        mover = LinuxX11Mover(
            x11_lib=x11,
            xtst_lib=xtst,
            sleep_fn=sleeps.append,
            rng=random.Random(3),
        )
        with mover:
            result = mover.jiggle(distance=3, dwell_seconds=0.3)

        self.assertEqual(result.start_pos, (500, 400))
        self.assertEqual(result.end_pos, (500, 400))
        self.assertNotEqual(result.target_pos, (500, 400))
        # 3 steps out + 3 steps back
        self.assertEqual(len(xtst.moves), 6)
        self.assertEqual(xtst.moves[-1], (500, 400))
        self.assertIn(0.3, sleeps)
        self.assertTrue(x11.closed)


class _FakeUser32:
    def __init__(self, start_x=600, start_y=300, fail_send=False):
        self.x = start_x
        self.y = start_y
        self.fail_send = fail_send
        self.sent_inputs = []
        self.GetCursorPos = MagicMock(side_effect=self._get_cursor_pos)
        self.GetSystemMetrics = MagicMock(side_effect=self._get_metrics)
        self.SendInput = MagicMock(side_effect=self._send_input)

    def _get_metrics(self, idx):
        return {
            0: 1920,
            1: 1080,
            76: 0,
            77: 0,
            78: 1920,
            79: 1080,
        }[idx]

    def _get_cursor_pos(self, pt_ptr):
        pt_ptr._obj.x = self.x
        pt_ptr._obj.y = self.y
        return 1

    def _send_input(self, count, inputs_ptr, size):
        self.sent_inputs.append((count, size, inputs_ptr._obj.type, inputs_ptr._obj.union.mi.dx, inputs_ptr._obj.union.mi.dy, inputs_ptr._obj.union.mi.dwFlags))
        if self.fail_send:
            return 0
        dx = inputs_ptr._obj.union.mi.dx
        dy = inputs_ptr._obj.union.mi.dy
        self.x = int(round((dx * 1919) / 65535))
        self.y = int(round((dy * 1079) / 65535))
        return count


class TestWindowsMover(unittest.TestCase):
    """Tests for Windows SendInput mover."""

    def test_requires_windows_when_no_mock_provided(self) -> None:
        mover = WindowsMouseMover()
        with patch("movers.windows.sys.platform", "linux"):
            with self.assertRaises(UnsupportedEnvironmentError):
                mover.open()

    def test_normalize_virtual_coordinate(self) -> None:
        self.assertEqual(normalize_virtual_coordinate(0, 0, 1920), 0)
        self.assertEqual(normalize_virtual_coordinate(1919, 0, 1920), 65535)
        self.assertEqual(normalize_virtual_coordinate(-1920, -1920, 3840), 0)

    def test_jiggle_uses_sendinput_and_restores_position(self) -> None:
        user32 = _FakeUser32(start_x=600, start_y=300)
        sleeps = []
        mover = WindowsMouseMover(user32_lib=user32, sleep_fn=sleeps.append, rng=random.Random(2))
        with mover:
            result = mover.jiggle(distance=3, dwell_seconds=0.3)

        self.assertEqual(result.start_pos, (600, 300))
        self.assertEqual(result.end_pos, (600, 300))
        # 3 steps out + 3 steps back
        self.assertEqual(len(user32.sent_inputs), 6)
        expected_flags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
        self.assertEqual(user32.sent_inputs[0][2], INPUT_MOUSE)
        self.assertEqual(user32.sent_inputs[0][5], expected_flags)
        self.assertIn(0.3, sleeps)

    def test_sendinput_failure_raises_platform_error(self) -> None:
        user32 = _FakeUser32(fail_send=True)
        mover = WindowsMouseMover(user32_lib=user32, sleep_fn=lambda _: None)
        with self.assertRaises(PlatformAPIError):
            mover.jiggle(distance=3)


class _FakeCoreGraphics:
    def __init__(self, start_x=400.0, start_y=400.0):
        self.x = start_x
        self.y = start_y
        self.posted = []
        self.CGMainDisplayID = MagicMock(return_value=1)
        self.CGDisplayBounds = MagicMock(side_effect=self._display_bounds)
        self.CGEventCreate = MagicMock(return_value=0xAAAA)
        self.CGEventGetLocation = MagicMock(side_effect=self._get_loc)
        self.CGEventCreateMouseEvent = MagicMock(side_effect=self._create_mouse_event)
        self.CGEventPost = MagicMock(side_effect=self._post)

    def _display_bounds(self, display_id):
        del display_id
        from movers.macos import CGPoint, CGRect, CGSize
        return CGRect(CGPoint(0.0, 0.0), CGSize(1440.0, 900.0))

    def _get_loc(self, event):
        del event
        from movers.macos import CGPoint
        return CGPoint(self.x, self.y)

    def _create_mouse_event(self, source, event_type, point, button):
        del source, event_type, button
        return ("mouse_event", point.x, point.y)

    def _post(self, tap, event):
        del tap
        _, x, y = event
        self.posted.append((int(x), int(y)))
        self.x = x
        self.y = y


class TestMacOSMover(unittest.TestCase):
    """Tests for macOS CoreGraphics CGEventPost mover."""

    def test_requires_accessibility_permission(self) -> None:
        cg = _FakeCoreGraphics()
        ax = SimpleNamespace(AXIsProcessTrusted=MagicMock(return_value=False))
        cf = SimpleNamespace(CFRelease=MagicMock())
        mover = MacOSMouseMover(coregraphics_lib=cg, appservices_lib=ax, corefoundation_lib=cf)
        with self.assertRaises(InputPermissionError) as ctx:
            mover.open()
        self.assertIn("Accessibility", str(ctx.exception))
        self.assertIn("Screen Recording permission is NOT needed", str(ctx.exception))

    def test_jiggle_moves_and_restores_position(self) -> None:
        cg = _FakeCoreGraphics(start_x=400.0, start_y=400.0)
        ax = SimpleNamespace(AXIsProcessTrusted=MagicMock(return_value=True))
        cf = SimpleNamespace(CFRelease=MagicMock())
        sleeps = []

        mover = MacOSMouseMover(
            coregraphics_lib=cg,
            appservices_lib=ax,
            corefoundation_lib=cf,
            sleep_fn=sleeps.append,
            rng=random.Random(5),
        )
        with mover:
            result = mover.jiggle(distance=4, dwell_seconds=0.3)

        self.assertEqual(result.start_pos, (400, 400))
        self.assertEqual(result.end_pos, (400, 400))
        # 4 steps out + 4 steps back
        self.assertEqual(len(cg.posted), 8)
        self.assertEqual(cg.posted[-1], (400, 400))
        self.assertIn(0.3, sleeps)
        # Released: initial get_position, 8 mouse events, final get_position
        self.assertEqual(cf.CFRelease.call_count, 10)


if __name__ == "__main__":
    unittest.main()
