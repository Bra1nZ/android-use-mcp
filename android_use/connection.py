"""Connection management: discovery, selection, pairing and reconnection.

The goal is that an agent never has to be told a serial or a port. The bridge

1. reuses an already connected device,
2. reconnects to the last known phone by unicast mDNS (the port changes whenever
   wireless debugging is toggled),
3. falls back to a subnet sweep,
4. can pair with a code, including reading the code from the pairing dialog when
   the phone is also connected over USB.

Only the cached device is reconnected automatically. Other phones on the same
network are reported as candidates, never adopted silently.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import mdns
from .errors import AdbError, ConnectionError, PairingRequired

DEFAULT_ADB = Path.home() / "tools" / "android-platform-tools" / "platform-tools" / "adb"
DEFAULT_STATE = Path.home() / ".cache" / "android-use" / "connection.json"

WIRELESS_SERIAL_RE = re.compile(r"^(?P<host>\[[^\]]+\]|[^:]+):(?P<port>\d+)$")
PAIR_CODE_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")
SPACED_PAIR_CODE_RE = re.compile(r"(?<!\d)(\d{3})[ \u00a0]+(\d{3})(?!\d)")
IP_PORT_RE = re.compile(r"\b((?:\d{1,3}\.){3}\d{1,3}):(\d{2,5})\b")
IP_RE = re.compile(r"\b((?:\d{1,3}\.){3}\d{1,3})\b")
PORT_RE = re.compile(r"(?<!\d)(\d{4,5})(?!\d)")


def find_adb() -> str:
    """Locate the adb binary, preferring an explicit environment variable."""
    candidate = os.environ.get("ADB_PATH") or os.environ.get("ADB")
    if candidate:
        path = Path(candidate).expanduser()
        if not path.exists():
            raise AdbError(f"ADB binary not found: {path}")
        return str(path)

    if DEFAULT_ADB.exists():
        return str(DEFAULT_ADB)

    found = shutil.which("adb")
    if found:
        return found

    raise AdbError(
        "ADB is not installed. Set ADB_PATH or install Android Platform Tools."
    )


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def split_serial(serial: str) -> tuple[str | None, int | None]:
    """Split a wireless serial into host and port; USB serials have neither."""
    match = WIRELESS_SERIAL_RE.match(serial)
    if not match:
        return None, None
    host = match.group("host").strip("[]")
    return host, int(match.group("port"))


def serial_for(host: str, port: int) -> str:
    return f"{host}:{int(port)}"


@dataclass
class DeviceRecord:
    """What we remember about the last successfully used device."""

    serial: str
    host: str | None = None
    port: int | None = None
    instance: str | None = None
    model: str | None = None
    subnet: str | None = None
    updated_at: str | None = None

    @property
    def transport(self) -> str:
        return "wireless" if self.host else "usb"


class StateStore:
    """Small JSON file with the last device, tolerant of corruption."""

    def __init__(self, path: str | Path | None = None):
        configured = os.environ.get("ANDROID_USE_STATE")
        self.path = Path(configured).expanduser() if configured else Path(path).expanduser() if path else DEFAULT_STATE

    def load(self) -> DeviceRecord | None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(raw, dict) or not isinstance(raw.get("serial"), str):
            return None
        known = {field: raw.get(field) for field in DeviceRecord.__dataclass_fields__}
        return DeviceRecord(**known)

    def save(self, record: DeviceRecord) -> None:
        record.updated_at = utc_now()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(
                json.dumps(asdict(record), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            temp.replace(self.path)
        except OSError:
            # A read-only home should not break device control.
            pass

    def clear(self) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass


def parse_device_lines(output: str) -> list[dict[str, str]]:
    devices: list[dict[str, str]] = []
    for line in output.splitlines()[1:]:
        line = line.strip()
        if not line or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        item: dict[str, str] = {"serial": parts[0], "state": parts[1]}
        for part in parts[2:]:
            if ":" in part:
                key, value = part.split(":", 1)
                item[key] = value
        devices.append(item)
    return devices


def local_subnets() -> list[str]:
    """Return /24 subnets for local IPv4 interfaces, skipping virtual ones."""
    subnets: list[str] = []
    output = ""
    try:
        proc = subprocess.run(
            ["ip", "-4", "-o", "addr", "show"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        output = proc.stdout
    except (OSError, subprocess.TimeoutExpired):
        output = ""

    pattern = re.compile(
        r"^\d+:\s+(\S+)\s+inet\s+((?:\d{1,3}\.){3}\d{1,3})/\d+"
    )
    skipped = ("lo", "docker", "br-", "virbr", "veth", "tun", "tap", "vpn")
    for line in output.splitlines():
        match = pattern.match(line)
        if not match:
            continue
        interface, address = match.groups()
        if interface.startswith(skipped) or address.startswith("127."):
            continue
        try:
            subnets.append(str(mdns.subnet_from_ip(address)))
        except ValueError:
            continue

    if not subnets:
        # Portable fallback: discover the primary address with a UDP connect.
        try:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            probe.connect(("192.0.2.1", 9))
            address = probe.getsockname()[0]
            probe.close()
            if address and not address.startswith("127."):
                subnets.append(str(mdns.subnet_from_ip(address)))
        except OSError:
            pass
    return list(dict.fromkeys(subnets))


def _describe(services: list[mdns.MdnsService]) -> str:
    return ", ".join(
        f"{service.host}:{service.port}" for service in services
    ) or "(none)"


class Connector:
    """Finds, connects to, and remembers one Android device."""

    def __init__(
        self,
        adb_path: str | None = None,
        *,
        state_path: str | Path | None = None,
        timeout: int = 30,
        discovery_timeout: float = 0.9,
        scan_timeout: float = 4.0,
    ):
        self.adb_path = str(adb_path or find_adb())
        self.store = StateStore(state_path)
        self.timeout = timeout
        self.discovery_timeout = discovery_timeout
        self.scan_timeout = scan_timeout
        self.discovery_ttl = 10.0
        self._discovery_cache: dict[
            tuple[Any, ...], tuple[float, list[mdns.MdnsService], list[mdns.MdnsService], list[dict[str, Any]]]
        ] = {}
        self.last_result: dict[str, Any] | None = None

    # ------------------------------------------------------------------
    # ADB primitives (no device required)
    # ------------------------------------------------------------------
    def _run(
        self, args: list[str], *, timeout: int | None = None, check: bool = True
    ) -> subprocess.CompletedProcess:
        cmd = [self.adb_path, *args]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=timeout or self.timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise ConnectionError(f"ADB command timed out: {' '.join(args[:3])}") from exc
        except OSError as exc:
            raise ConnectionError(f"Cannot run ADB: {exc}") from exc

        if check and proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            raise ConnectionError(detail or f"ADB exited with code {proc.returncode}")
        return proc

    def start_server(self) -> None:
        self._run(["start-server"], timeout=15, check=False)

    def devices(self) -> list[dict[str, str]]:
        return parse_device_lines(self._run(["devices", "-l"]).stdout)

    def disconnect(self, serial: str) -> str:
        proc = self._run(["disconnect", serial], timeout=15, check=False)
        return (proc.stdout or proc.stderr or "").strip()

    # ------------------------------------------------------------------
    # State helpers
    # ------------------------------------------------------------------
    def record(self) -> DeviceRecord | None:
        return self.store.load()

    def _adopt(
        self,
        device: dict[str, str],
        *,
        instance: str | None = None,
        transport_hint: str | None = None,
    ) -> DeviceRecord:
        serial = device["serial"]
        host, port = split_serial(serial)
        cached = self.store.load()
        if instance is None and cached and cached.host and cached.host == host:
            instance = cached.instance
        if instance is None and host and port:
            # Learn the stable mDNS instance so an IP change can still be matched.
            try:
                for service in mdns.discover(
                    host, timeout=min(self.discovery_timeout, 0.6)
                ).connect:
                    if service.port == port:
                        instance = service.instance
                        break
            except OSError:
                instance = None
        subnet = None
        if host:
            try:
                subnet = str(mdns.subnet_from_ip(host))
            except ValueError:
                subnet = None
        record = DeviceRecord(
            serial=serial,
            host=host,
            port=port,
            instance=instance,
            model=device.get("model") or (cached.model if cached else None),
            subnet=subnet,
            updated_at=utc_now(),
        )
        self.store.save(record)
        return record

    def _finish(
        self,
        record: DeviceRecord,
        *,
        reused: bool,
        discovered: list[mdns.MdnsService] | None = None,
        pairing: list[mdns.MdnsService] | None = None,
        attempts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        result = {
            "connected": True,
            "serial": record.serial,
            "transport": record.transport,
            "host": record.host,
            "port": record.port,
            "model": record.model,
            "reused": reused,
            "discovered": [
                {"serial": serial_for(s.host, s.port), "instance": s.instance}
                for s in (discovered or [])
            ],
            "pairing": [
                {"host": s.host, "port": s.port} for s in (pairing or [])
            ],
            "attempts": attempts or [],
            "state_file": str(self.store.path),
        }
        self.last_result = result
        return result

    # ------------------------------------------------------------------
    # Device matching
    # ------------------------------------------------------------------
    @staticmethod
    def _matches_record(
        device: dict[str, str], record: DeviceRecord | None, wanted: str | None
    ) -> bool:
        serial = device["serial"]
        if wanted and serial == wanted:
            return True
        if not record:
            return False
        if serial == record.serial:
            return True
        host, _ = split_serial(serial)
        if record.host and host == record.host:
            # The port changes whenever wireless debugging is toggled.
            cached_model = (record.model or "").replace("_", " ").casefold()
            current_model = (device.get("model") or "").replace("_", " ").casefold()
            if cached_model and current_model and cached_model != current_model:
                return False
            return True
        return False

    @staticmethod
    def _model_matches(cached_model: str | None, current_model: str | None) -> bool:
        cached = (cached_model or "").replace("_", " ").casefold()
        current = (current_model or "").replace("_", " ").casefold()
        return bool(cached and current and cached == current)

    def _present(
        self,
        devices: list[dict[str, str]],
        *,
        wanted: str | None,
        record: DeviceRecord | None,
    ) -> DeviceRecord | None:
        healthy = [device for device in devices if device["state"] == "device"]
        for device in healthy:
            if self._matches_record(device, record, wanted):
                return self._adopt(device)
        if record and record.host:
            # USB recovery: the same phone can be plugged in when Wi-Fi is broken.
            usb_devices = [d for d in healthy if ":" not in d["serial"]]
            if len(usb_devices) == 1 and self._model_matches(
                record.model, usb_devices[0].get("model")
            ):
                return self._adopt(usb_devices[0])
        if not wanted and not record and len(healthy) == 1:
            return self._adopt(healthy[0])
        return None

    @staticmethod
    def _wanted_serial(
        explicit: str | None, record: DeviceRecord | None
    ) -> str | None:
        return explicit or os.environ.get("ANDROID_SERIAL") or (record.serial if record else None)

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------
    def _discover(
        self,
        *,
        host: str | None,
        wanted: str | None,
        record: DeviceRecord | None,
        scan: bool,
    ) -> tuple[list[mdns.MdnsService], list[mdns.MdnsService], list[dict[str, Any]]]:
        cache_key = (
            host,
            wanted,
            record.host if record else None,
            record.port if record else None,
            bool(scan),
        )
        now = time.monotonic()
        cached = self._discovery_cache.get(cache_key)
        if cached and now - cached[0] <= self.discovery_ttl:
            _, cached_connect, cached_pairing, cached_attempts = cached
            return list(cached_connect), list(cached_pairing), [
                dict(item) for item in cached_attempts
            ]

        hosts: list[str] = []
        if host:
            hosts.append(host)
        if wanted:
            wanted_host, _ = split_serial(wanted)
            if wanted_host:
                hosts.append(wanted_host)
        if record and record.host:
            hosts.append(record.host)
        env_hosts = os.environ.get("ANDROID_DISCOVERY_HOSTS", "")
        hosts.extend(part.strip() for part in env_hosts.split(",") if part.strip())

        attempts: list[dict[str, Any]] = []
        connect: list[mdns.MdnsService] = []
        pairing: list[mdns.MdnsService] = []

        for candidate_host in dict.fromkeys(hosts):
            try:
                result = mdns.discover(
                    candidate_host, timeout=self.discovery_timeout
                )
            except OSError as exc:
                attempts.append({"host": candidate_host, "error": str(exc)})
                continue
            attempts.append(
                {
                    "host": candidate_host,
                    "connect": len(result.connect),
                    "pairing": len(result.pairing),
                }
            )
            connect.extend(result.connect)
            pairing.extend(result.pairing)

        if scan or (not hosts and not connect):
            subnets: list[str] = []
            if record and record.subnet:
                subnets.append(record.subnet)
            subnets.extend(local_subnets())
            for subnet in dict.fromkeys(subnets):
                try:
                    result = mdns.scan_subnet(subnet, timeout=self.scan_timeout)
                except (OSError, ValueError) as exc:
                    attempts.append({"subnet": subnet, "error": str(exc)})
                    continue
                attempts.append(
                    {
                        "subnet": subnet,
                        "hosts": result.hosts_queried,
                        "connect": len(result.connect),
                        "pairing": len(result.pairing),
                    }
                )
                connect.extend(result.connect)
                pairing.extend(result.pairing)

        def dedupe(services: list[mdns.MdnsService]) -> list[mdns.MdnsService]:
            seen: dict[tuple[str, int], mdns.MdnsService] = {}
            for service in services:
                if not service.port:
                    continue
                seen.setdefault((service.host, service.port), service)
            return list(seen.values())

        connect = dedupe(connect)
        pairing = dedupe(pairing)
        self._discovery_cache[cache_key] = (
            time.monotonic(),
            connect,
            pairing,
            attempts,
        )
        return connect, pairing, attempts

    def _choose(
        self,
        candidates: list[mdns.MdnsService],
        *,
        wanted: str | None,
        record: DeviceRecord | None,
    ) -> list[mdns.MdnsService]:
        """Pick only the known device; never silently adopt someone else's phone."""
        wanted_host, _ = split_serial(wanted) if wanted else (None, None)
        if record and not record.host and not wanted_host:
            # The last session was USB. One wireless candidate is that phone
            # after the cable was unplugged; several candidates need a choice.
            if len(candidates) == 1:
                return candidates
            if len(candidates) > 1:
                raise ConnectionError(
                    "Several Android devices are advertising wireless debugging: "
                    f"{_describe(candidates)}. Choose one with host and port."
                )
        if record or wanted:
            chosen = []
            for service in candidates:
                if (
                    (record and record.instance and service.instance == record.instance)
                    or (record and record.host and service.host == record.host)
                    or (wanted_host and service.host == wanted_host)
                ):
                    chosen.append(service)
            if chosen:
                return chosen
            if candidates:
                raise ConnectionError(
                    "The last Android device was not found, but other wireless "
                    f"devices are advertising: {_describe(candidates)}. "
                    "Not connecting to them automatically. If one of these is the "
                    "intended phone, pass its host and port explicitly."
                )
            return []

        if len(candidates) > 1:
            raise ConnectionError(
                "Several Android devices are advertising wireless debugging: "
                f"{_describe(candidates)}. Choose one with host and port."
            )
        return candidates

    # ------------------------------------------------------------------
    # Connect
    # ------------------------------------------------------------------
    def connect_wireless(
        self, host: str, port: int, *, timeout: int = 20
    ) -> tuple[bool, str]:
        serial = serial_for(host, port)
        proc = self._run(["connect", serial], timeout=timeout, check=False)
        output = ((proc.stdout or "") + (proc.stderr or "")).strip()
        ok = "connected to" in output.lower() and "failed" not in output.lower()
        return ok, output or f"adb connect exited with code {proc.returncode}"

    def _wait_for_serial(
        self, serial: str, *, timeout: float = 6.0
    ) -> dict[str, str] | None:
        deadline = time.monotonic() + max(0.0, timeout)
        last: dict[str, str] | None = None
        while True:
            for device in self.devices():
                if device["serial"] != serial:
                    continue
                last = device
                if device["state"] != "offline":
                    return device
            if time.monotonic() >= deadline:
                return last
            time.sleep(0.25)

    def _connect_explicit(self, host: str, port: int) -> dict[str, Any]:
        serial = serial_for(host, port)
        for device in self.devices():
            if device["serial"] == serial and device["state"] == "device":
                record = self._adopt(device)
                return self._finish(record, reused=True)
        ok, message = self.connect_wireless(host, port)
        device = self._wait_for_serial(serial)
        if device and device["state"] == "device":
            record = self._adopt(device)
            return self._finish(
                record,
                reused=False,
                attempts=[{"host": host, "port": port, "connect": message, "ok": ok}],
            )
        state = device["state"] if device else "missing"
        raise ConnectionError(
            f"adb connect {serial} returned {message!r}; device state is {state}."
        )

    # ------------------------------------------------------------------
    # Pairing
    # ------------------------------------------------------------------
    def pair(
        self,
        code: str,
        *,
        host: str | None = None,
        port: int | None = None,
        connect_wait: float = 8.0,
    ) -> dict[str, Any]:
        code = str(code).strip()
        if not re.fullmatch(r"\d{6}", code):
            raise ConnectionError("The pairing code must be exactly six digits.")

        record = self.store.load()
        host = host or os.environ.get("ANDROID_PAIR_HOST") or (record.host if record else None)
        pairing: list[mdns.MdnsService] = []
        if host:
            try:
                pairing = mdns.discover(
                    host, timeout=self.discovery_timeout
                ).pairing
            except OSError:
                pairing = []
        if not port and pairing:
            port = pairing[0].port
        if not host or not port:
            raise ConnectionError(
                "Cannot determine the pairing address. Open Wireless debugging -> "
                "Pair device with pairing code on the phone, then pass pair_host and "
                "pair_port (or keep the phone on USB and use usb_pair=true)."
            )

        serial = serial_for(host, int(port))
        proc = self._run(["pair", serial, code], timeout=45, check=False)
        output = ((proc.stdout or "") + (proc.stderr or "")).strip()
        if "successfully paired" not in output.lower():
            raise ConnectionError(
                f"Pairing with {serial} failed: {output or 'no output'}. "
                "Keep the pairing dialog open and try again."
            )

        # Pairing and connecting use different ports; rediscover the connect port.
        result = self.ensure(host=host, wait=connect_wait, allow_pairing=False)
        return {
            "paired": True,
            "pair_host": host,
            "pair_port": int(port),
            "pair_output": output,
            "connection": result,
        }

    def _usb_dump(self, serial: str) -> str:
        remote = f"/data/local/tmp/android_use_pair_{os.getpid()}.xml"
        self._run(
            ["-s", serial, "shell", "uiautomator", "dump", remote],
            timeout=25,
            check=False,
        )
        proc = self._run(
            ["-s", serial, "exec-out", "cat", remote], timeout=20, check=False
        )
        return proc.stdout if "<hierarchy" in proc.stdout else ""

    @staticmethod
    def _pair_dialog_details(xml: str) -> tuple[str | None, int | None, str | None]:
        texts = re.findall(r'(?:text|content-desc)="([^"]*)"', xml)
        joined = " ".join(texts)
        joined = SPACED_PAIR_CODE_RE.sub(r"\1\2", joined)

        code_match = PAIR_CODE_RE.search(joined)
        code = code_match.group(1) if code_match else None

        address_match = IP_PORT_RE.search(joined)
        host = address_match.group(1) if address_match else None
        port = int(address_match.group(2)) if address_match else None
        if not host:
            ip_match = IP_RE.search(joined)
            host = ip_match.group(1) if ip_match else None
        if not port:
            port_match = PORT_RE.search(joined)
            port = int(port_match.group(1)) if port_match else None
        return host, port, code

    def _usb_wifi_ip(self, serial: str) -> str | None:
        proc = self._run(
            ["-s", serial, "shell", "ip", "-4", "addr", "show", "wlan0"],
            timeout=15,
            check=False,
        )
        match = IP_RE.search(proc.stdout or "")
        return match.group(1) if match else None

    def pair_from_usb(self, *, connect_wait: float = 8.0) -> dict[str, Any]:
        """Read the pairing code from the dialog over USB, then pair over Wi-Fi."""
        usb = next(
            (
                device
                for device in self.devices()
                if device["state"] == "device" and ":" not in device["serial"]
            ),
            None,
        )
        if not usb:
            raise ConnectionError(
                "No USB-connected device found. Connect the phone with a data cable "
                "and accept the USB debugging prompt, or pass pair_code manually."
            )

        xml = self._usb_dump(usb["serial"])
        if not xml:
            raise ConnectionError(
                "Could not read the screen over USB. Unlock the phone, open "
                "Wireless debugging -> Pair device with pairing code, then retry."
            )

        host, port, code = self._pair_dialog_details(xml)
        if not host:
            host = self._usb_wifi_ip(usb["serial"])
        if not code:
            raise ConnectionError(
                "The pairing dialog with a six-digit code was not visible. Open "
                "Wireless debugging -> Pair device with pairing code and retry."
            )
        if not host or not port:
            raise ConnectionError(
                "The pairing address was not visible in the dialog. Pass pair_host "
                "and pair_port explicitly."
            )

        result = self.pair(code, host=host, port=port, connect_wait=connect_wait)
        result["usb_serial"] = usb["serial"]
        result["code_read_from_usb"] = True
        return result

    # ------------------------------------------------------------------
    # Ensure connection
    # ------------------------------------------------------------------
    def _ensure_once(
        self,
        *,
        wanted: str | None,
        host: str | None,
        port: int | None,
        scan: bool,
        force: bool,
        allow_pairing: bool,
    ) -> dict[str, Any]:
        self.start_server()
        devices = self.devices()
        record = self.store.load()

        if force:
            for device in devices:
                if device["state"] != "offline":
                    continue
                if self._matches_record(device, record, wanted):
                    self.disconnect(device["serial"])
            devices = self.devices()

        if host and port:
            return self._connect_explicit(host, int(port))

        present = self._present(devices, wanted=wanted, record=record)
        if present:
            return self._finish(present, reused=True)

        healthy = [device for device in devices if device["state"] == "device"]
        if not wanted and not record and len(healthy) > 1:
            serials = ", ".join(device["serial"] for device in healthy)
            raise ConnectionError(
                f"Multiple Android devices are connected ({serials}). "
                "Pass serial, or host and port."
            )

        attempts: list[dict[str, Any]] = []
        wanted_host, _ = split_serial(wanted) if wanted else (None, None)
        cached_is_intended = (
            not wanted
            or (record is not None and wanted == record.serial)
            or (record is not None and wanted_host == record.host)
        )
        if record and record.host and record.port and not host and cached_is_intended:
            # The port survives a screen-off or an ADB server restart; mDNS may
            # stay silent while the phone dozes, so probe the last address first.
            serial = serial_for(record.host, record.port)
            ok, message = self.connect_wireless(
                record.host, record.port, timeout=8
            )
            attempts.append(
                {
                    "host": record.host,
                    "port": record.port,
                    "cached": True,
                    "connect": message,
                    "ok": ok,
                }
            )
            device = self._wait_for_serial(serial, timeout=2.0)
            if device and device["state"] == "device":
                adopted = self._adopt(device)
                return self._finish(
                    adopted,
                    reused=False,
                    attempts=attempts,
                )

        connect, pairing, discovery_attempts = self._discover(
            host=host, wanted=wanted, record=record, scan=scan
        )
        attempts.extend(discovery_attempts)
        chosen = self._choose(connect, wanted=wanted, record=record)

        for service in chosen:
            serial = serial_for(service.host, service.port)
            for device in devices:
                if device["serial"] == serial and device["state"] == "device":
                    adopted = self._adopt(device, instance=service.instance)
                    return self._finish(
                        adopted,
                        reused=True,
                        discovered=connect,
                        pairing=pairing,
                        attempts=attempts,
                    )
            ok, message = self.connect_wireless(service.host, service.port)
            attempts.append(
                {
                    "host": service.host,
                    "port": service.port,
                    "connect": message,
                    "ok": ok,
                }
            )
            device = self._wait_for_serial(serial)
            if device and device["state"] == "device":
                adopted = self._adopt(device, instance=service.instance)
                return self._finish(
                    adopted,
                    reused=False,
                    discovered=connect,
                    pairing=pairing,
                    attempts=attempts,
                )
            if device and device["state"] == "unauthorized":
                raise ConnectionError(
                    f"{serial} is connected but not authorized. Unlock the phone and "
                    "accept the 'Allow USB debugging?' prompt, then retry."
                )

        if pairing and allow_pairing:
            service = pairing[0]
            raise PairingRequired(
                "The phone is advertising wireless debugging but is not paired with "
                f"this computer (pairing port {service.port} is open). On the phone "
                "open Developer options -> Wireless debugging -> Pair device with "
                "pairing code. Then call connect with pair_code, or connect with "
                "usb_pair=true if the phone is on USB.",
                host=service.host,
                port=service.port,
            )

        if connect:
            detail = "; ".join(
                f"{item.get('host')}:{item.get('port')} -> {item['connect']}"
                for item in attempts
                if isinstance(item.get("connect"), str) and item.get("port")
            )
            raise ConnectionError(
                "Wireless devices were found but could not be connected. "
                f"{detail or 'adb connect failed'}. Check that the phone is unlocked "
                "and wireless debugging is still on."
            )

        raise ConnectionError(
            "No Android device found. Check that USB or wireless debugging is on "
            "and that this computer is on the same network. Set "
            "ANDROID_DISCOVERY_HOSTS=<phone-ip> to probe a specific host, or call "
            "connect with scan=true to sweep the last known subnet."
        )

    def ensure(
        self,
        *,
        serial: str | None = None,
        host: str | None = None,
        port: int | None = None,
        scan: bool = False,
        force: bool = False,
        wait: float = 0.0,
        allow_pairing: bool = True,
    ) -> dict[str, Any]:
        """Return a usable device, reconnecting to the remembered one if needed."""
        record = self.store.load()
        wanted = self._wanted_serial(serial, record)
        deadline = time.monotonic() + max(0.0, float(wait))

        while True:
            try:
                return self._ensure_once(
                    wanted=wanted,
                    host=host,
                    port=port,
                    scan=scan,
                    force=force,
                    allow_pairing=allow_pairing,
                )
            except PairingRequired:
                raise
            except ConnectionError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(1.0)

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        try:
            devices = self.devices()
            error = None
        except ConnectionError as exc:
            devices = []
            error = str(exc)
        record = self.store.load()
        return {
            "adb": self.adb_path,
            "devices": devices,
            "cached": asdict(record) if record else None,
            "last": self.last_result,
            "error": error,
        }
