"""Tests for native OS power/sleep inhibitors and CLI execution."""

from __future__ import annotations

import io
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import mouse_jiggler
from movers import InputPermissionError, InvalidConfigurationError, MoveResult
from power import (
    LinuxPowerInhibitor,
    MacOSPowerInhibitor,
    WindowsPowerInhibitor,
    create_power_inhibitor,
)
from power.windows import ES_CONTINUOUS, ES_DISPLAY_REQUIRED, ES_SYSTEM_REQUIRED


class TestPowerInhibitors(unittest.TestCase):
    """Tests for Linux, Windows, and macOS native sleep inhibitors."""

    def test_create_power_inhibitor_by_platform(self) -> None:
        self.assertIsInstance(create_power_inhibitor("linux"), LinuxPowerInhibitor)
        self.assertIsInstance(create_power_inhibitor("windows"), WindowsPowerInhibitor)
        self.assertIsInstance(create_power_inhibitor("macos"), MacOSPowerInhibitor)

    def test_windows_power_inhibitor_sets_and_clears_execution_state(self) -> None:
        k32 = SimpleNamespace(SetThreadExecutionState=MagicMock(return_value=0x80000000))
        inhibitor = WindowsPowerInhibitor(kernel32_lib=k32)

        self.assertTrue(inhibitor.inhibit())
        self.assertTrue(inhibitor.is_active)
        k32.SetThreadExecutionState.assert_called_with(
            ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
        )

        inhibitor.uninhibit()
        self.assertFalse(inhibitor.is_active)
        k32.SetThreadExecutionState.assert_called_with(ES_CONTINUOUS)

    def test_macos_power_inhibitor_spawns_and_terminates_caffeinate(self) -> None:
        fake_proc = MagicMock()
        popen = MagicMock(return_value=fake_proc)
        inhibitor = MacOSPowerInhibitor(
            popen_fn=popen,
            which_fn=lambda name: "/usr/bin/caffeinate" if name == "caffeinate" else None,
        )

        self.assertTrue(inhibitor.inhibit())
        self.assertTrue(inhibitor.is_active)
        cmd = popen.call_args.args[0]
        self.assertEqual(cmd[:3], ["/usr/bin/caffeinate", "-d", "-i"])

        inhibitor.uninhibit()
        self.assertFalse(inhibitor.is_active)
        fake_proc.terminate.assert_called_once()

    def test_linux_power_inhibitor_uses_gnome_session_manager(self) -> None:
        sm_iface = MagicMock()
        sm_iface.Inhibit.return_value = 99
        fake_bus = MagicMock()
        fake_dbus = SimpleNamespace(
            Interface=MagicMock(return_value=sm_iface),
            UInt32=lambda v: v,
        )
        inhibitor = LinuxPowerInhibitor(bus=fake_bus)

        with patch.dict("sys.modules", {"dbus": fake_dbus}):
            self.assertTrue(inhibitor.inhibit("Keeping system awake"))
            self.assertEqual(inhibitor.backend_name, "gnome-session-inhibit")
            inhibitor.uninhibit()

        sm_iface.Inhibit.assert_called_once_with("SmartMouseJiggler", 0, "Keeping system awake", 12)
        sm_iface.Uninhibit.assert_called_once_with(99)


class TestCLIAndRunner(unittest.TestCase):
    """Tests for CLI options, intervals, stealth mode, Ctrl+C, and errors."""

    def test_parse_args_and_validation(self) -> None:
        args = mouse_jiggler.parse_args(
            ["--interval", "30", "--movement", "4", "--platform", "linux"]
        )
        self.assertEqual(args.interval, 30.0)
        self.assertEqual(args.movement, 4)
        self.assertEqual(args.platform, "linux")
        self.assertFalse(args.stealth)
        mouse_jiggler.validate_config(args)

    def test_invalid_interval_returns_exit_code_2(self) -> None:
        args = mouse_jiggler.parse_args(["--interval", "0", "--movement", "3"])
        stdout = io.StringIO()
        stderr = io.StringIO()
        code = mouse_jiggler.run_jiggler(args, stdout=stdout, stderr=stderr)
        self.assertEqual(code, 2)
        self.assertIn("--interval", stderr.getvalue())

    def test_invalid_movement_raises_validation_error(self) -> None:
        args = mouse_jiggler.parse_args(["--interval", "10", "--movement", "0"])
        with self.assertRaises(InvalidConfigurationError):
            mouse_jiggler.validate_config(args)

    def test_normal_mode_runs_configured_interval_and_cleans_up(self) -> None:
        fake_mover = MagicMock()
        fake_mover.backend_name = "mock-mover"
        fake_mover.jiggle.return_value = MoveResult(
            direction_label="Right",
            dx=3,
            dy=0,
            start_pos=(100, 200),
            target_pos=(103, 200),
            end_pos=(100, 200),
        )
        fake_inhibitor = MagicMock()
        fake_inhibitor.backend_name = "mock-power"
        fake_inhibitor.inhibit.return_value = True

        sleeps = []
        args = mouse_jiggler.parse_args(["--interval", "2", "--movement", "3", "--platform", "linux"])
        stdout = io.StringIO()
        stderr = io.StringIO()

        code = mouse_jiggler.run_jiggler(
            args,
            mover_factory=lambda **kw: fake_mover,
            inhibitor_factory=lambda **kw: fake_inhibitor,
            sleep_fn=sleeps.append,
            time_fn=lambda: 0.0,
            max_cycles=2,
            stdout=stdout,
            stderr=stderr,
        )

        self.assertEqual(code, 0)
        self.assertEqual(fake_mover.jiggle.call_count, 2)
        fake_mover.jiggle.assert_called_with(distance=3, dwell_seconds=1.0, step_delay=0.03)
        self.assertEqual(sleeps, [1.0, 1.0, 1.0, 1.0])
        fake_mover.close.assert_called_once()
        fake_inhibitor.uninhibit.assert_called_once()

    def test_stealth_mode_skips_mover_and_only_inhibits_sleep(self) -> None:
        mover_factory = MagicMock()
        fake_inhibitor = MagicMock()
        fake_inhibitor.backend_name = "mock-power"
        fake_inhibitor.inhibit.return_value = True

        args = mouse_jiggler.parse_args(["--interval", "1", "--stealth", "--platform", "linux"])
        stdout = io.StringIO()
        stderr = io.StringIO()

        code = mouse_jiggler.run_jiggler(
            args,
            mover_factory=mover_factory,
            inhibitor_factory=lambda **kw: fake_inhibitor,
            sleep_fn=lambda _: None,
            time_fn=lambda: 0.0,
            max_cycles=1,
            stdout=stdout,
            stderr=stderr,
        )

        self.assertEqual(code, 0)
        mover_factory.assert_not_called()
        fake_inhibitor.inhibit.assert_called_once()
        fake_inhibitor.uninhibit.assert_called_once()
        self.assertIn("Stealth Mode", stdout.getvalue())

    def test_ctrl_c_exits_cleanly_and_releases_resources(self) -> None:
        fake_mover = MagicMock()
        fake_mover.backend_name = "mock-mover"
        fake_inhibitor = MagicMock()
        fake_inhibitor.backend_name = "mock-power"
        fake_inhibitor.inhibit.return_value = True

        def interrupt_sleep(_):
            raise KeyboardInterrupt

        args = mouse_jiggler.parse_args(["--interval", "5", "--platform", "linux"])
        stdout = io.StringIO()
        stderr = io.StringIO()

        code = mouse_jiggler.run_jiggler(
            args,
            mover_factory=lambda **kw: fake_mover,
            inhibitor_factory=lambda **kw: fake_inhibitor,
            sleep_fn=interrupt_sleep,
            time_fn=lambda: 0.0,
            stdout=stdout,
            stderr=stderr,
        )

        self.assertEqual(code, 0)
        self.assertIn("Stopped cleanly", stdout.getvalue())
        fake_mover.close.assert_called_once()
        fake_inhibitor.uninhibit.assert_called_once()

    def test_permission_error_fails_with_clear_message(self) -> None:
        fake_mover = MagicMock()
        fake_mover.open.side_effect = InputPermissionError("Configure udev rules for /dev/uinput")

        args = mouse_jiggler.parse_args(["--platform", "linux"])
        stdout = io.StringIO()
        stderr = io.StringIO()

        code = mouse_jiggler.run_jiggler(
            args,
            mover_factory=lambda **kw: fake_mover,
            stdout=stdout,
            stderr=stderr,
        )

        self.assertEqual(code, 1)
        self.assertIn("99-uinput.rules" if "99-uinput" in stderr.getvalue() else "udev", stderr.getvalue())
        fake_mover.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
