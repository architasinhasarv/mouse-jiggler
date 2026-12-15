"""Linux native sleep/idle inhibitor using D-Bus power-management interfaces.

Uses org.gnome.SessionManager (with fallback to org.freedesktop.ScreenSaver or
org.freedesktop.login1). Never uses RemoteDesktop or ScreenCast APIs.
"""

from __future__ import annotations

import os
from typing import Optional

from .base import BasePowerInhibitor


class LinuxPowerInhibitor(BasePowerInhibitor):
    """Inhibits sleep and idle on Linux desktops via D-Bus."""

    backend_name = "linux-dbus"

    def __init__(self, bus=None) -> None:
        super().__init__()
        self._bus = bus
        self._mode: Optional[str] = None
        self._cookie = None
        self._login1_fd = None

    def _get_session_bus(self):
        if self._bus is not None:
            return self._bus
        import dbus

        self._bus = dbus.SessionBus()
        return self._bus

    def inhibit(self, reason: str = "Keeping system awake") -> bool:
        if self._active:
            return True

        try:
            import dbus
            bus = self._get_session_bus()
        except Exception:
            return False

        # 1. GNOME SessionManager (4 = inhibit suspend, 8 = inhibit idle -> 12)
        try:
            sm_obj = bus.get_object("org.gnome.SessionManager", "/org/gnome/SessionManager")
            sm_iface = dbus.Interface(sm_obj, "org.gnome.SessionManager")
            self._cookie = sm_iface.Inhibit(
                "SmartMouseJiggler",
                dbus.UInt32(0),
                reason,
                dbus.UInt32(12),
            )
            self._mode = "gnome"
            self._active = True
            self.backend_name = "gnome-session-inhibit"
            return True
        except Exception:
            pass

        # 2. Freedesktop ScreenSaver (KDE, XFCE, etc.)
        try:
            ss_obj = bus.get_object("org.freedesktop.ScreenSaver", "/ScreenSaver")
            ss_iface = dbus.Interface(ss_obj, "org.freedesktop.ScreenSaver")
            self._cookie = ss_iface.Inhibit("SmartMouseJiggler", reason)
            self._mode = "freedesktop"
            self._active = True
            self.backend_name = "freedesktop-screensaver-inhibit"
            return True
        except Exception:
            pass

        # 3. systemd-logind system bus inhibitor
        try:
            sys_bus = dbus.SystemBus()
            logind_obj = sys_bus.get_object("org.freedesktop.login1", "/org/freedesktop/login1")
            logind_iface = dbus.Interface(logind_obj, "org.freedesktop.login1.Manager")
            fd_obj = logind_iface.Inhibit("idle:sleep", "SmartMouseJiggler", reason, "block")
            self._login1_fd = fd_obj.take() if hasattr(fd_obj, "take") else int(fd_obj)
            self._mode = "logind"
            self._active = True
            self.backend_name = "systemd-logind-inhibit"
            return True
        except Exception:
            return False

    def uninhibit(self) -> None:
        if not self._active:
            return

        try:
            if self._mode == "gnome" and self._cookie is not None and self._bus is not None:
                import dbus
                sm_obj = self._bus.get_object("org.gnome.SessionManager", "/org/gnome/SessionManager")
                sm_iface = dbus.Interface(sm_obj, "org.gnome.SessionManager")
                sm_iface.Uninhibit(self._cookie)
            elif self._mode == "freedesktop" and self._cookie is not None and self._bus is not None:
                import dbus
                ss_obj = self._bus.get_object("org.freedesktop.ScreenSaver", "/ScreenSaver")
                ss_iface = dbus.Interface(ss_obj, "org.freedesktop.ScreenSaver")
                ss_iface.UnInhibit(self._cookie)
            elif self._mode == "logind" and self._login1_fd is not None:
                os.close(self._login1_fd)
        except Exception:
            pass
        finally:
            self._cookie = None
            self._login1_fd = None
            self._mode = None
            self._active = False
