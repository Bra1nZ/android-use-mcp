"""Thin, dependency-free ADB wrapper for agent use.

The wrapper deliberately exposes a bounded set of operations. It never runs a
local shell and validates package names before passing them to the device.
"""

from __future__ import annotations

import os
import re
import shlex
import struct
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .connection import Connector, find_adb, parse_device_lines
from .errors import AdbError

PACKAGE_RE = re.compile(r"^[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+$")
ACTIVITY_RE = re.compile(r"^[A-Za-z0-9_.$]+$")
LEVELS = {"V": 0, "D": 1, "I": 2, "W": 3, "E": 4, "F": 5}
THREADTIME_PRIORITY_RE = re.compile(
    r"^\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d+\s+\d+\s+\d+\s+([VDIWEF])\s"
)
FOCUS_RE = re.compile(r"u\d+\s+([A-Za-z0-9_.]+)/([A-Za-z0-9_.$]+)")
WINDOW_NAME_RE = re.compile(r"u\d+\s+([^{}]+)\}")
DISCONNECT_MARKERS = (
    "device offline",
    "no devices/emulators found",
    "error: closed",
    "connection reset",
    "cannot connect to",
    "protocol fault",
    "device unauthorized",
)
DISCONNECT_PATTERNS = (
    re.compile(r"device\s+['\"].*['\"]\s+not found"),
    re.compile(r"^adb:\s*device\s+.*not found"),
)


def _is_disconnect_error(message: str) -> bool:
    lowered = message.casefold()
    if any(marker in lowered for marker in DISCONNECT_MARKERS):
        return True
    return any(pattern.search(message) for pattern in DISCONNECT_PATTERNS)


class AndroidDevice:
    """A single Android device addressed through ADB.

    The device reconnects itself: the first call resolves a usable device, and
    an operation that hits a dropped transport triggers one rediscovery and
    retry. This is what makes wireless-debugging port changes invisible to the
    agent.
    """

    def __init__(
        self,
        serial: str | None = None,
        adb_path: str | None = None,
        timeout: int = 30,
        *,
        connector: Connector | None = None,
        auto_connect: bool = True,
    ):
        self.adb_path = adb_path or find_adb()
        self.serial = serial or os.environ.get("ANDROID_SERIAL") or None
        self.timeout = timeout
        self.auto_connect = auto_connect
        self.connector = connector or Connector(adb_path=self.adb_path)
        self._serial_verified = False

    # ------------------------------------------------------------------
    # Process helpers
    # ------------------------------------------------------------------
    def _base_run(
        self,
        args: list[str],
        *,
        timeout: int | None = None,
        text: bool = True,
        check: bool = True,
    ) -> subprocess.CompletedProcess:
        cmd = [self.adb_path, *args]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=text,
                errors="replace" if text else None,
                timeout=timeout or self.timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise AdbError(f"ADB command timed out: {' '.join(args[:3])}") from exc
        except OSError as exc:
            raise AdbError(f"Cannot run ADB: {exc}") from exc

        if check and proc.returncode != 0:
            stderr = proc.stderr if text else proc.stderr.decode("utf-8", "replace")
            stdout = proc.stdout if text else proc.stdout.decode("utf-8", "replace")
            detail = (stderr or stdout or "").strip()
            raise AdbError(detail or f"ADB exited with code {proc.returncode}")
        return proc

    def _run(
        self,
        args: list[str],
        *,
        timeout: int | None = None,
        text: bool = True,
        check: bool = True,
    ) -> subprocess.CompletedProcess:
        serial = self.ensure_serial()
        try:
            return self._base_run(
                ["-s", serial, *args], timeout=timeout, text=text, check=check
            )
        except AdbError as exc:
            if not self.auto_connect or not _is_disconnect_error(str(exc)):
                raise
            self._serial_verified = False
            info = self.connector.ensure(serial=self.serial, force=True, wait=3)
            self.serial = info["serial"]
            self._serial_verified = True
            return self._base_run(
                ["-s", self.serial, *args], timeout=timeout, text=text, check=check
            )

    def shell(self, *args: str, timeout: int | None = None, check: bool = True) -> str:
        proc = self._run(["shell", *args], timeout=timeout, text=True, check=check)
        return proc.stdout.strip()

    def exec_out(self, *args: str, timeout: int | None = None) -> str:
        proc = self._run(["exec-out", *args], timeout=timeout, text=True)
        return proc.stdout

    # ------------------------------------------------------------------
    # Device discovery
    # ------------------------------------------------------------------
    def devices(self) -> list[dict[str, str]]:
        return parse_device_lines(self._base_run(["devices", "-l"]).stdout)

    def ensure_serial(self, *, refresh: bool = False) -> str:
        if self.serial and self._serial_verified and not refresh:
            return self.serial

        info = self.connector.ensure(serial=self.serial, wait=3)
        self.serial = info["serial"]
        self._serial_verified = True
        return self.serial

    # ------------------------------------------------------------------
    # Device state
    # ------------------------------------------------------------------
    def getprop(self, name: str) -> str:
        return self.shell("getprop", name)

    def screen_size(self) -> tuple[int, int]:
        out = self.shell("wm", "size")
        match = re.search(r"Physical size:\s*(\d+)x(\d+)", out)
        if not match:
            match = re.search(r"(\d+)x(\d+)", out)
        if not match:
            raise AdbError(f"Cannot parse screen size: {out!r}")
        return int(match.group(1)), int(match.group(2))

    def current_focus(self) -> dict[str, Any]:
        out = self.shell("dumpsys", "window")
        window_name: str | None = None
        focused_app: dict[str, Any] | None = None
        for line in out.splitlines():
            if "mCurrentFocus=" in line:
                match = FOCUS_RE.search(line)
                if match:
                    package, activity = match.groups()
                    return {
                        "package": package,
                        "activity": activity,
                        "component": f"{package}/{activity}",
                    }
                # A dialog such as the keyguard bouncer has a window but no
                # package/activity suffix; keep it so observe can name it.
                window = WINDOW_NAME_RE.search(line)
                if window:
                    window_name = window.group(1).strip()
            elif "mFocusedApp=" in line and focused_app is None:
                match = FOCUS_RE.search(line)
                if match:
                    package, activity = match.groups()
                    focused_app = {
                        "package": package,
                        "activity": activity,
                        "component": f"{package}/{activity}",
                    }
        if focused_app:
            focused_app["window"] = window_name
            return focused_app
        if window_name:
            return {
                "package": None,
                "activity": None,
                "component": None,
                "window": window_name,
            }
        return {"package": None, "activity": None, "component": None}

    def screen_state(self, window_dump: str | None = None) -> dict[str, Any]:
        out = self.shell("dumpsys", "power")
        match = re.search(r"mWakefulness=(\w+)", out)
        wakefulness = match.group(1) if match else "Unknown"
        # dumpsys power does not report the keyguard on every OEM build, so
        # ask the window manager as well. Samsung keeps isKeyguardShowing here.
        window = (
            window_dump if window_dump is not None else self.shell("dumpsys", "window")
        )
        lockscreen = "mDreamingLockscreen=true" in out or any(
            marker in window
            for marker in (
                "mDreamingLockscreen=true",
                "mShowingLockscreen=true",
                "isKeyguardShowing=true",
            )
        )
        return {
            "wakefulness": wakefulness,
            "awake": wakefulness == "Awake",
            "lockscreen": lockscreen,
        }

    def status(self) -> dict[str, Any]:
        self.ensure_serial()
        width, height = self.screen_size()
        battery_raw = self.shell("dumpsys", "battery")
        battery_match = re.search(r"level:\s*(\d+)", battery_raw)
        focus = self.current_focus()
        model = self.getprop("ro.product.model") or self.getprop("ro.product.device")
        transport = "wireless" if ":" in self.serial else "usb"
        return {
            "serial": self.serial,
            "transport": transport,
            "model": model,
            "android": self.getprop("ro.build.version.release"),
            "sdk": int(self.getprop("ro.build.version.sdk") or 0),
            "screen": [width, height],
            "focus": focus,
            "screen_state": self.screen_state(),
            "battery": int(battery_match.group(1)) if battery_match else None,
        }

    # ------------------------------------------------------------------
    # Observe
    # ------------------------------------------------------------------
    def dump_ui(self, retries: int = 3, compressed: bool = True) -> str:
        """Dump the current accessibility tree and return the XML text."""
        self.ensure_serial()
        remote = f"/data/local/tmp/android_use_ui_{os.getpid()}.xml"
        last_error = ""
        use_compressed = compressed

        for attempt in range(retries):
            flag = "--compressed" if use_compressed else None
            args = ["uiautomator", "dump"]
            if flag:
                args.append(flag)
            args.append(remote)
            try:
                self.shell(*args, timeout=25, check=False)
                xml = self.exec_out("cat", remote, timeout=20).strip()
            except AdbError as exc:
                last_error = str(exc)
                xml = ""

            if xml.startswith("<?xml") and "<hierarchy" in xml:
                return xml

            last_error = last_error or "uiautomator produced no XML"
            if use_compressed:
                use_compressed = False
            else:
                time.sleep(0.4)

        raise AdbError(f"uiautomator dump failed: {last_error}")

    # ------------------------------------------------------------------
    # Act
    # ------------------------------------------------------------------
    def tap(self, x: int, y: int) -> str:
        return self.shell("input", "tap", str(int(x)), str(int(y)))

    def long_press(self, x: int, y: int, duration_ms: int = 900) -> str:
        return self.shell(
            "input",
            "swipe",
            str(int(x)),
            str(int(y)),
            str(int(x)),
            str(int(y)),
            str(int(duration_ms)),
        )

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> str:
        return self.shell(
            "input",
            "swipe",
            str(int(x1)),
            str(int(y1)),
            str(int(x2)),
            str(int(y2)),
            str(int(duration_ms)),
        )

    def keyevent(self, key: str) -> str:
        aliases = {
            "back": "4",
            "home": "3",
            "recents": "187",
            "overview": "187",
            "enter": "66",
            "delete": "67",
            "backspace": "67",
            "tab": "61",
            "escape": "111",
            "power": "26",
            "wakeup": "224",
            "sleep": "223",
            "volume_up": "24",
            "volume_down": "25",
            "menu": "82",
            "search": "84",
            "dpad_up": "19",
            "dpad_down": "20",
            "dpad_left": "21",
            "dpad_right": "22",
            "dpad_center": "23",
        }
        normalized = key.strip().lower()
        code = aliases.get(normalized)
        if code is None:
            if normalized.isdigit():
                code = normalized
            else:
                raise AdbError(
                    f"Unknown key {key!r}. Use one of: {', '.join(sorted(aliases))}."
                )
        return self.shell("input", "keyevent", code)

    def input_text(self, text: str) -> str:
        """Type ASCII text into the focused field.

        Android's `input text` command cannot type non-ASCII characters. The
        caller gets a clear error instead of silently entering garbage.
        """
        if any(ord(char) > 127 for char in text):
            raise AdbError(
                "ADB `input text` supports ASCII only. For Cyrillic/Unicode text, "
                "install an ADB helper IME or use the on-device keyboard."
            )

        output: list[str] = []
        lines = text.split("\n")
        for index, line in enumerate(lines):
            if line:
                encoded = line.replace(" ", "%s")
                quoted = shlex.quote(encoded)
                output.append(self.shell("input", "text", quoted))
            if index < len(lines) - 1:
                output.append(self.shell("input", "keyevent", "66"))
        return "\n".join(part for part in output if part)

    # ------------------------------------------------------------------
    # Launch and packages
    # ------------------------------------------------------------------
    def resolve_activity(self, package: str) -> str | None:
        out = self.shell(
            "cmd", "package", "resolve-activity", "--brief", package, check=False
        )
        for line in reversed(out.splitlines()):
            line = line.strip()
            if "/" in line and not line.startswith("priority="):
                return line
        return None

    @staticmethod
    def validate_package(package: str) -> str:
        if not PACKAGE_RE.fullmatch(package):
            raise AdbError(f"Invalid Android package name: {package!r}")
        return package

    def launch(
        self,
        package: str,
        activity: str | None = None,
        *,
        force_stop: bool = False,
    ) -> dict[str, Any]:
        self.validate_package(package)
        if force_stop:
            self.shell("am", "force-stop", package, check=False)

        component: str | None = None
        if activity:
            if "/" in activity:
                pkg_part, act_part = activity.split("/", 1)
                self.validate_package(pkg_part)
                if not ACTIVITY_RE.fullmatch(act_part):
                    raise AdbError(f"Invalid activity name: {activity!r}")
                component = activity
            else:
                if not ACTIVITY_RE.fullmatch(activity):
                    raise AdbError(f"Invalid activity name: {activity!r}")
                component = f"{package}/{activity}"
        else:
            component = self.resolve_activity(package)

        if component:
            proc = self._run(
                ["shell", "am", "start", "-W", "-n", component],
                timeout=30,
                check=False,
            )
            output = (proc.stdout or "") + (proc.stderr or "")
            if proc.returncode == 0 and "Error" not in output:
                time.sleep(0.4)
                return {"ok": True, "component": component, "output": output.strip()}

        # Fallback for devices where resolve-activity output is unusual.
        proc = self._run(
            [
                "shell",
                "monkey",
                "-p",
                package,
                "-c",
                "android.intent.category.LAUNCHER",
                "1",
            ],
            timeout=30,
            check=False,
        )
        output = ((proc.stdout or "") + (proc.stderr or "")).strip()
        if proc.returncode != 0 or "No activities found" in output:
            raise AdbError(f"Could not launch {package}: {output}")
        time.sleep(0.4)
        return {
            "ok": True,
            "component": component or package,
            "output": output,
        }

    def list_packages(
        self, *, filter_text: str | None = None, third_party: bool = True, limit: int = 300
    ) -> list[str]:
        args = ["pm", "list", "packages"]
        if third_party:
            args.append("-3")
        out = self.shell(*args, timeout=30)
        packages = sorted(
            line.removeprefix("package:").strip()
            for line in out.splitlines()
            if line.startswith("package:")
        )
        if filter_text:
            needle = filter_text.lower()
            packages = [pkg for pkg in packages if needle in pkg.lower()]
        return packages[: max(1, min(limit, 1000))]

    # ------------------------------------------------------------------
    # Logs, screenshots, APK install
    # ------------------------------------------------------------------
    def logcat(
        self,
        *,
        package: str | None = None,
        lines: int = 200,
        level: str = "V",
        crash: bool = False,
    ) -> str:
        lines = max(1, min(int(lines), 2000))
        args = ["logcat"]
        if crash:
            args += ["-b", "crash"]
        args += ["-d", "-v", "threadtime", "-t", str(lines)]

        if package and not crash:
            self.validate_package(package)
            pid = self.shell("pidof", package, check=False).strip().split()
            if pid:
                args += ["--pid", pid[0]]

        out = self.shell(*args, timeout=35)
        minimum = LEVELS.get(level.upper(), 0)
        kept: list[str] = []
        for line in out.splitlines():
            match = THREADTIME_PRIORITY_RE.match(line)
            if match:
                if LEVELS.get(match.group(1), 0) >= minimum:
                    kept.append(line)
            elif crash:
                kept.append(line)
        return "\n".join(kept) if kept else "(no matching log lines)"

    def screenshot(self, out_dir: str | None = None) -> dict[str, Any]:
        data = self._run(["exec-out", "screencap", "-p"], timeout=25, text=False).stdout
        if not data.startswith(b"\x89PNG"):
            raise AdbError("screencap did not return a PNG image")
        target_dir = Path(out_dir).expanduser() if out_dir else (
            Path.home() / ".cache" / "android-use" / "screenshots"
        )
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        path = target_dir / f"screen-{stamp}-{os.getpid()}.png"
        path.write_bytes(data)
        width, height = struct.unpack(">II", data[16:24])
        return {
            "path": str(path),
            "width": width,
            "height": height,
            "bytes": len(data),
        }

    def install(self, apk: str, *, reinstall: bool = True, timeout: int = 120) -> str:
        path = Path(apk).expanduser()
        if not path.is_file() or path.suffix.lower() != ".apk":
            raise AdbError(f"APK not found: {path}")
        args = ["install"]
        if reinstall:
            args.append("-r")
        args.append(str(path))
        proc = self._run(args, timeout=timeout, check=False)
        output = ((proc.stdout or "") + (proc.stderr or "")).strip()
        if proc.returncode != 0 or "Success" not in output:
            raise AdbError(f"APK install failed: {output}")
        return output
