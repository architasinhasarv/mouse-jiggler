"""Linux native mouse movers for Wayland (/dev/uinput) and X11 (XTest).

Never uses GNOME Mutter RemoteDesktop, XDG Desktop Portal ScreenCast/RemoteDesktop,
or any screen-sharing APIs.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import errno
import os
from typing import Mapping, Optional, Tuple

from .base import (
    BaseMouseMover,
    DependencyMissingError,
    InputPermissionError,
    PlatformAPIError,
    ScreenBounds,
    UnsupportedEnvironmentError,
)

UINPUT_PATH = "/dev/uinput"

UDEV_PERMISSION_INSTRUCTIONS = (
    "Missing write permission for /dev/uinput.\n"
    "To allow native Wayland cursor movement without screen sharing, configure udev:\n"
    "  1. Create a udev rule:\n"
    '     echo \'KERNEL=="uinput", GROUP="input", MODE="0660"\' | '
    "sudo tee /etc/udev/rules.d/99-uinput.rules\n"
    "  2. Add your user to the 'input' group:\n"
    "     sudo usermod -aG input $USER\n"
    "  3. Reload udev rules (and load uinput if needed):\n"
    "     sudo modprobe uinput\n"
    "     sudo udevadm control --reload-rules && sudo udevadm trigger\n"
    "  4. Log out and log back in (or reboot) for group changes to apply.\n"
    "Alternatively, run with --stealth to keep the system awake without moving the cursor."
)


def detect_linux_display_server(env: Optional[Mapping[str, str]] = None) -> str:
    """Detect active Linux display server ('wayland' or 'x11')."""
    environ = os.environ if env is None else env
    session_type = (environ.get("XDG_SESSION_TYPE") or "").strip().lower()
    wayland_display = (environ.get("WAYLAND_DISPLAY") or "").strip()
    x11_display = (environ.get("DISPLAY") or "").strip()

    if session_type == "wayland":
        return "wayland"
    if wayland_display and session_type != "x11":
        return "wayland"
    if session_type == "x11" or x11_display:
        return "x11"

    raise UnsupportedEnvironmentError(
        "No supported Linux display session detected (neither Wayland nor X11). "
        "Start a graphical session or use --stealth to inhibit sleep without cursor movement."
    )


class LinuxUInputMover(BaseMouseMover):
    """Native Wayland cursor mover using Linux /dev/uinput via python-evdev."""

    backend_name = "linux-wayland-uinput"

    def __init__(
        self,
        uinput_path: str = UINPUT_PATH,
        evdev_module=None,
        sleep_fn=None,
        rng=None,
    ) -> None:
        kwargs = {"rng": rng}
        if sleep_fn is not None:
            kwargs["sleep_fn"] = sleep_fn
        super().__init__(**kwargs)
        self._uinput_path = uinput_path
        self._evdev = evdev_module
        self._device = None
        self._ecodes = None

    def open(self) -> None:
        if self._opened and self._device is not None:
            return

        evdev_mod = self._evdev
        if evdev_mod is None:
            try:
                import evdev as imported_evdev
                evdev_mod = imported_evdev
            except ImportError as exc:
                raise DependencyMissingError(
                    "Python package 'evdev' is required for native Wayland cursor movement.\n"
                    "Install it with:\n"
                    "  pip install evdev\n"
                    "or on Ubuntu/Debian:\n"
                    "  sudo apt install python3-evdev\n"
                    "Alternatively, run with --stealth to prevent sleep without moving the cursor."
                ) from exc

        if not os.path.exists(self._uinput_path):
            raise UnsupportedEnvironmentError(
                f"Kernel device '{self._uinput_path}' was not found.\n"
                "Load the uinput kernel module with:\n"
                "  sudo modprobe uinput"
            )

        if not os.access(self._uinput_path, os.W_OK):
            raise InputPermissionError(UDEV_PERMISSION_INSTRUCTIONS)

        ecodes = evdev_mod.ecodes
        capabilities = {
            ecodes.EV_REL: [ecodes.REL_X, ecodes.REL_Y],
            ecodes.EV_KEY: [ecodes.BTN_LEFT],
        }
        uinput_error_cls = getattr(getattr(evdev_mod, "uinput", None), "UInputError", ())

        try:
            self._device = evdev_mod.UInput(
                capabilities,
                name="SmartMouseJiggler Virtual Mouse",
                devnode=self._uinput_path,
            )
        except PermissionError as exc:
            raise InputPermissionError(UDEV_PERMISSION_INSTRUCTIONS) from exc
        except FileNotFoundError as exc:
            raise UnsupportedEnvironmentError(
                f"Kernel device '{self._uinput_path}' is unavailable. Run: sudo modprobe uinput"
            ) from exc
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EPERM):
                raise InputPermissionError(UDEV_PERMISSION_INSTRUCTIONS) from exc
            raise PlatformAPIError(f"Failed to open {self._uinput_path}: {exc}") from exc
        except uinput_error_cls as exc:
            msg = str(exc).lower()
            if "cannot be opened for writing" in msg or "permission" in msg:
                raise InputPermissionError(UDEV_PERMISSION_INSTRUCTIONS) from exc
            raise PlatformAPIError(f"Failed to open {self._uinput_path}: {exc}") from exc

        self._ecodes = ecodes
        self._opened = True
        # Give libinput/compositor time to register the virtual mouse device.
        self._sleep(0.5)

    def close(self) -> None:
        if self._device is not None:
            try:
                self._device.close()
            except Exception:
                pass
            self._device = None
        self._opened = False

    def get_position(self) -> Optional[Tuple[int, int]]:
        # Wayland intentionally isolates global cursor coordinates from user processes.
        return None

    def move_to(self, x: int, y: int) -> None:
        raise PlatformAPIError(
            "Absolute cursor positioning is not supported on /dev/uinput; use relative movement."
        )

    def move_relative(self, dx: int, dy: int) -> None:
        if not self._opened or self._device is None or self._ecodes is None:
            self.open()

        assert self._device is not None and self._ecodes is not None
        try:
            if dx != 0:
                self._device.write(self._ecodes.EV_REL, self._ecodes.REL_X, int(dx))
            if dy != 0:
                self._device.write(self._ecodes.EV_REL, self._ecodes.REL_Y, int(dy))
            self._device.syn()
        except OSError as exc:
            raise PlatformAPIError(f"Failed to emit uinput pointer event: {exc}") from exc


class LinuxX11Mover(BaseMouseMover):
    """Native X11 cursor mover using libX11 and libXtst (XTest) via ctypes."""

    backend_name = "linux-x11-xtest"

    def __init__(
        self,
        display_name: Optional[str] = None,
        x11_lib=None,
        xtst_lib=None,
        sleep_fn=None,
        rng=None,
    ) -> None:
        kwargs = {"rng": rng}
        if sleep_fn is not None:
            kwargs["sleep_fn"] = sleep_fn
        super().__init__(**kwargs)
        self._display_name = display_name
        self._x11 = x11_lib
        self._xtst = xtst_lib
        self._display = None

    @staticmethod
    def _load_libraries(x11_lib, xtst_lib):
        if x11_lib is None:
            x11_name = ctypes.util.find_library("X11") or "libX11.so.6"
            try:
                x11_lib = ctypes.CDLL(x11_name)
            except OSError as exc:
                raise DependencyMissingError(
                    "Unable to load X11 library (libX11). Install it with:\n"
                    "  sudo apt install libx11-6"
                ) from exc

        if xtst_lib is None:
            xtst_name = ctypes.util.find_library("Xtst") or "libXtst.so.6"
            try:
                xtst_lib = ctypes.CDLL(xtst_name)
            except OSError as exc:
                raise DependencyMissingError(
                    "Unable to load XTest library (libXtst). Install it with:\n"
                    "  sudo apt install libxtst6"
                ) from exc

        return x11_lib, xtst_lib

    @staticmethod
    def _configure_signatures(x11_lib, xtst_lib) -> None:
        x11_lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11_lib.XOpenDisplay.restype = ctypes.c_void_p

        x11_lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
        x11_lib.XCloseDisplay.restype = ctypes.c_int

        x11_lib.XDefaultScreen.argtypes = [ctypes.c_void_p]
        x11_lib.XDefaultScreen.restype = ctypes.c_int

        x11_lib.XRootWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x11_lib.XRootWindow.restype = ctypes.c_ulong

        x11_lib.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x11_lib.XDisplayWidth.restype = ctypes.c_int

        x11_lib.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x11_lib.XDisplayHeight.restype = ctypes.c_int

        x11_lib.XQueryPointer.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint),
        ]
        x11_lib.XQueryPointer.restype = ctypes.c_int

        x11_lib.XFlush.argtypes = [ctypes.c_void_p]
        x11_lib.XFlush.restype = ctypes.c_int

        xtst_lib.XTestFakeMotionEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_ulong,
        ]
        xtst_lib.XTestFakeMotionEvent.restype = ctypes.c_int

    def open(self) -> None:
        if self._opened and self._display:
            return

        x11_lib, xtst_lib = self._load_libraries(self._x11, self._xtst)
        self._configure_signatures(x11_lib, xtst_lib)

        display_arg = (
            self._display_name.encode("utf-8") if self._display_name is not None else None
        )
        display = x11_lib.XOpenDisplay(display_arg)
        if not display:
            display_label = self._display_name or os.environ.get("DISPLAY", "<unset>")
            raise PlatformAPIError(
                f"Failed to open X11 display '{display_label}'. "
                "Verify DISPLAY is set and X11 authorization is valid."
            )

        self._x11 = x11_lib
        self._xtst = xtst_lib
        self._display = display
        self._opened = True

    def close(self) -> None:
        if self._display and self._x11 is not None:
            try:
                self._x11.XCloseDisplay(self._display)
            except Exception:
                pass
        self._display = None
        self._opened = False

    def get_screen_bounds(self) -> ScreenBounds:
        if not self._opened or not self._display:
            self.open()
        screen = self._x11.XDefaultScreen(self._display)
        width = int(self._x11.XDisplayWidth(self._display, screen))
        height = int(self._x11.XDisplayHeight(self._display, screen))
        if width <= 0 or height <= 0:
            raise PlatformAPIError("X11 returned invalid screen dimensions.")
        return ScreenBounds(0, 0, width - 1, height - 1)

    def get_position(self) -> Tuple[int, int]:
        if not self._opened or not self._display:
            self.open()
        screen = self._x11.XDefaultScreen(self._display)
        root = self._x11.XRootWindow(self._display, screen)

        root_return = ctypes.c_ulong()
        child_return = ctypes.c_ulong()
        root_x = ctypes.c_int()
        root_y = ctypes.c_int()
        win_x = ctypes.c_int()
        win_y = ctypes.c_int()
        mask_return = ctypes.c_uint()

        ok = self._x11.XQueryPointer(
            self._display,
            root,
            ctypes.byref(root_return),
            ctypes.byref(child_return),
            ctypes.byref(root_x),
            ctypes.byref(root_y),
            ctypes.byref(win_x),
            ctypes.byref(win_y),
            ctypes.byref(mask_return),
        )
        if not ok:
            raise PlatformAPIError("XQueryPointer failed to read cursor position.")
        return int(root_x.value), int(root_y.value)

    def move_to(self, x: int, y: int) -> None:
        if not self._opened or not self._display:
            self.open()
        bounds = self.get_screen_bounds()
        clamped_x, clamped_y = bounds.clamp(int(x), int(y))
        ok = self._xtst.XTestFakeMotionEvent(self._display, -1, clamped_x, clamped_y, 0)
        if not ok:
            raise PlatformAPIError("XTestFakeMotionEvent failed to move cursor.")
        self._x11.XFlush(self._display)


def create_linux_mover(env: Optional[Mapping[str, str]] = None, **kwargs) -> BaseMouseMover:
    """Create the appropriate native Linux mouse mover for Wayland or X11."""
    display_server = detect_linux_display_server(env)
    if display_server == "wayland":
        return LinuxUInputMover(**kwargs)
    return LinuxX11Mover(**kwargs)
