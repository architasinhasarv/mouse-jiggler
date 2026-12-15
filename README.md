# Smart Mouse Jiggler

> **Cross-Platform Native Cursor Mover & Keep-Awake Utility for Linux, Windows, and macOS**

Smart Mouse Jiggler prevents your computer from going idle or sleeping by making minimal, native cursor movements at configurable intervals and immediately returning the cursor to its original position.

---

## Quick Start

### Linux / macOS
```bash
cd /path/to/mouse-jiggler
./run.sh
```
*(Or run `python3 mouse_jiggler.py` directly. See [First-Time Setup](#installation--execution) below if running on Linux Wayland or macOS for the first time.)*

### Windows (PowerShell / CMD)
```powershell
cd path\to\mouse-jiggler
python mouse_jiggler.py
```

**To stop at any time:** Press **`Ctrl + C`** in the terminal.

---

## Run According to Your Preferences

Pick the command that matches how you want it to behave:

| Preference | Linux / macOS Command | Windows Command |
|---|---|---|
| **Default** (smooth `15px` glide every `30s`, `1s` pause) | `./run.sh` | `python mouse_jiggler.py` |
| **Frequent visible test** (move `20px` every `5s`) | `./run.sh --interval 5 --movement 20` | `python mouse_jiggler.py --interval 5 --movement 20` |
| **Keep chat apps active** (move `3px` every `15s`) | `./run.sh --interval 15 --movement 3` | `python mouse_jiggler.py --interval 15 --movement 3` |
| **Minimal / subtle** (move `2px` every `60s`) | `./run.sh --interval 60 --movement 2` | `python mouse_jiggler.py --interval 60 --movement 2` |
| **Extra slow / high-latency glide** (`2s` pause, `60ms` step) | `./run.sh --movement 25 --dwell 2.0 --step-delay 0.06` | `python mouse_jiggler.py --movement 25 --dwell 2.0 --step-delay 0.06` |
| **Stealth mode** (prevent sleep **without** moving cursor) | `./run.sh --stealth` | `python mouse_jiggler.py --stealth` |
| **Stealth mode with custom log pulse** (every `60s`) | `./run.sh --stealth --interval 60` | `python mouse_jiggler.py --stealth --interval 60` |
| **Force specific OS backend** (`auto`, `linux`, `windows`, `macos`) | `./run.sh --platform linux` | `python mouse_jiggler.py --platform windows` |

### All Command-Line Options

| Option | Default | Valid Range | Description |
|---|---|---|---|
| `--interval <seconds>` | `30` | `> 0` | Seconds to wait between cursor movements (supports decimals, e.g. `15` or `2.5`). |
| `--movement <pixels>` | `15` | `>= 1` | Distance in pixels to glide the cursor before returning (`--pixels` also accepted). |
| `--dwell <seconds>` | `1.0` | `>= 0` | Pause at the moved position before gliding back to the original position. |
| `--step-delay <seconds>` | `0.03` | `>= 0` | Delay between movement steps for smooth, visible cursor motion (`0` = instant jump). |
| `--stealth` | `False` | flag | Do not move the cursor; only use the OS's native sleep/idle inhibitor. |
| `--platform <target>` | `auto` | `auto`, `linux`, `windows`, `macos` | Auto-detect OS (`auto`) or explicitly select a platform backend. |

---

## Privacy & Native Design

This tool uses **only local, native OS input and power APIs**:
- **No screen sharing**
- **No remote desktop sessions** (never uses GNOME Mutter `RemoteDesktop` or XDG Desktop Portal `ScreenCast`/`RemoteDesktop`)
- **No screenshots or screen recording**
- **No screen-sharing or remote-control indicators**

### Platform Backends

| OS / Environment | Native Cursor Movement API | Native Sleep Inhibition API |
|---|---|---|
| **Linux (Wayland)** | `/dev/uinput` kernel virtual mouse (`evdev`) | `org.gnome.SessionManager` / `org.freedesktop.ScreenSaver` / `systemd-logind` |
| **Linux (X11)** | `XTest` (`libX11` + `libXtst` via `ctypes`) | `org.gnome.SessionManager` / `org.freedesktop.ScreenSaver` / `systemd-logind` |
| **Windows** | Win32 `SendInput` (`user32.dll` via `ctypes`) | `SetThreadExecutionState` (`kernel32.dll` via `ctypes`) |
| **macOS** | CoreGraphics `CGEventPost` (`ctypes`) | `caffeinate -d -i` |

---

## Installation & Execution

### Ubuntu / Linux

1. **Check which display session you are running (optional):**
   ```bash
   echo "$XDG_SESSION_TYPE"
   ```
   *(The app auto-detects this for you when using `--platform auto`.)*

2. **Install dependencies:**
   - **X11 sessions** (`x11` / Ubuntu on Xorg): Uses `libX11` and `libXtst` (usually pre-installed). If missing:
     ```bash
     sudo apt update && sudo apt install -y libx11-6 libxtst6 python3
     ```
   - **Wayland sessions** (`wayland` — default on modern Ubuntu): Uses `/dev/uinput` via `evdev` (and `python3-dbus` for GNOME sleep inhibition):
     ```bash
     pip install -r requirements.txt
     # Or via apt on Ubuntu/Debian:
     sudo apt update && sudo apt install -y python3-evdev python3-dbus
     ```

3. **Wayland `/dev/uinput` Permission Configuration (one-time setup):**
   On Linux Wayland, non-root users need write permission to `/dev/uinput`:
   ```bash
   echo 'KERNEL=="uinput", GROUP="input", MODE="0660"' | sudo tee /etc/udev/rules.d/99-uinput.rules
   sudo usermod -aG input "$USER"
   sudo modprobe uinput
   sudo udevadm control --reload-rules && sudo udevadm trigger
   ```
   **Log out and log back in** (or reboot) for the `input` group membership to take effect.

4. **Run on Linux:**
   ```bash
   ./run.sh --interval 30 --movement 3
   ```

---

### Windows

1. **Prerequisites:** Python 3.8+ (uses built-in `ctypes` + `user32.dll` / `kernel32.dll`; no third-party packages required).
2. **Run on Windows:**
   ```powershell
   python mouse_jiggler.py --interval 30 --movement 3
   ```

---

### macOS

1. **Prerequisites:** Python 3.8+ (uses built-in `ctypes` + `CoreGraphics` / `ApplicationServices` and `/usr/bin/caffeinate`; no third-party packages required).
2. **Accessibility Permission (one-time setup):**
   macOS requires **Accessibility** permission to post synthetic mouse movement events. **Screen Recording permission is NOT required and is never requested.**
   - Open **System Settings -> Privacy & Security -> Accessibility**.
   - Enable your terminal application (e.g., **Terminal**, **iTerm2**, or IDE terminal).
3. **Run on macOS:**
   ```bash
   python3 mouse_jiggler.py --interval 30 --movement 3
   ```

---

## Project Structure

```text
mouse-jiggler/
├── mouse_jiggler.py      # CLI entrypoint and main loop
├── movers/
│   ├── __init__.py       # OS detection and mover factory
│   ├── base.py           # Common mover interface, bounds clamping, errors
│   ├── linux.py          # Linux Wayland (/dev/uinput) & X11 (XTest) movers
│   ├── windows.py        # Windows Win32 SendInput mover
│   └── macos.py          # macOS CoreGraphics CGEventPost mover
├── power/
│   ├── __init__.py       # Power inhibitor factory
│   ├── base.py           # Common sleep inhibitor interface
│   ├── linux.py          # GNOME / Freedesktop / logind D-Bus inhibitor
│   ├── windows.py        # Win32 SetThreadExecutionState inhibitor
│   └── macos.py          # macOS caffeinate inhibitor
├── requirements.txt
├── run.sh                # Linux/macOS launcher
├── README.md
└── tests/
    ├── __init__.py
    ├── test_movers.py
    └── test_power_and_cli.py
```

---

## Troubleshooting

- **`Python package 'evdev' is required for native Wayland cursor movement`**  
  Install `evdev` (`pip install -r requirements.txt` or `sudo apt install python3-evdev`), or run with `--stealth`.

- **`Missing write permission for /dev/uinput`**  
  Apply the `udev` rule and `input` group steps under *Ubuntu / Linux* above, then log out and back in.

- **`Kernel device '/dev/uinput' was not found`**  
  Load the kernel module with `sudo modprobe uinput`.

- **`macOS Accessibility permission is required`**  
  Grant Accessibility access to your terminal app under **System Settings -> Privacy & Security -> Accessibility**. Do not grant Screen Recording permission; it is unnecessary.

- **`No supported Linux display session detected`**  
  You are likely in a headless SSH/TTY session without `WAYLAND_DISPLAY` or `DISPLAY`. Run inside a desktop session or use `--stealth`.

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
