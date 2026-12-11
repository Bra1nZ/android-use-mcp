#!/usr/bin/env python3
"""Record-friendly MCP demo: a tiny stdio client with a readable transcript.

It is intentionally a *client*, not a second server: the point is to show the
real JSON-RPC handshake and real tool results without an agent framework.

    python3 examples/demo_client.py
    python3 examples/demo_client.py --mask-addresses   # for public recordings

The phone must be unlocked. The script launches Settings, finds the search
control through the accessibility tree, taps it by ref, types an ASCII query,
and shows that non-ASCII input is rejected before it reaches the device.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import select
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "run_server.py"

RESET = "\033[0m"
DIM = "\033[2m"
BOLD = "\033[1m"
ACCENT = "\033[38;5;141m"
GREEN = "\033[38;5;84m"
CYAN = "\033[38;5;80m"
RED = "\033[38;5;203m"


class Client:
    def __init__(self) -> None:
        env = os.environ.copy()
        env.setdefault("PYTHONPATH", str(ROOT))
        self.proc = subprocess.Popen(
            [sys.executable, "-u", str(SERVER)],
            cwd=ROOT,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.next_id = 1

    def send(self, method: str, params: dict | None = None) -> None:
        payload: dict = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        assert self.proc.stdin
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()

    def call(self, method: str, params: dict | None = None, timeout: float = 60):
        request_id = self.next_id
        self.next_id += 1
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            payload["params"] = params
        assert self.proc.stdin and self.proc.stdout
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()
        ready, _, _ = select.select([self.proc.stdout], [], [], timeout)
        if not ready:
            raise TimeoutError(f"no response to {method} in {timeout}s")
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError(f"server exited during {method}")
        response = json.loads(line)
        if "error" in response:
            raise RuntimeError(f"{method}: {response['error']}")
        return response["result"]

    def tool(self, name: str, arguments: dict | None = None):
        result = self.call("tools/call", {"name": name, "arguments": arguments or {}})
        content = result.get("content") or []
        text = content[0].get("text", "") if content else ""
        if result.get("isError"):
            raise ToolFailure(text)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text

    def close(self) -> None:
        try:
            assert self.proc.stdin
            self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()
        if self.proc.stderr:
            noise = self.proc.stderr.read().strip()
            if noise:
                print(f"{DIM}server stderr: {noise}{RESET}", file=sys.stderr)


class ToolFailure(RuntimeError):
    """A tool returned isError: expected for the negative demo step."""


def say(text: str = "", color: str = "") -> None:
    print(f"{color}{text}{RESET}" if color else text, flush=True)
    time.sleep(0.18)


def prompt(text: str) -> None:
    print(f"\n{ACCENT}{BOLD}>{RESET} {ACCENT}", end="", flush=True)
    for char in text:
        print(char, end="", flush=True)
        time.sleep(0.014)
    print(RESET, flush=True)
    time.sleep(0.12)


def field(item: dict, *names: str) -> str:
    for name in names:
        value = item.get(name)
        if value:
            return str(value)
    return ""


def mask(value: str) -> str:
    """Replace the home directory and any IPv4 so a recording leaks no LAN."""
    value = value.replace(str(Path.home()), "~")
    return re.sub(r"(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?", "192.168.1.20:33683", value)


def element_label(item: dict) -> str:
    label = field(item, "text", "desc", "id")
    return label if len(label) <= 38 else label[:35] + "..."


def safe_rows(snapshot: dict) -> list[tuple[dict, str]]:
    """Rows worth showing in a public recording, without account headers.

    A settings screen often puts the signed-in name next to the account address.
    Both share a tap point, so dropping the tap point of an account-like row
    hides the name as well. Rows without an inherited tap point add little.
    """
    labelled = [(item, element_label(item)) for item in snapshot.get("elements", [])]
    private_taps = {
        tuple(item["tap"])
        for item, label in labelled
        if item.get("tap")
        and ("@" in label or "account" in label.casefold() or "аккаунт" in label.casefold())
    }
    rows: list[tuple[dict, str]] = []
    seen: set[tuple[int, int]] = set()
    for item, label in labelled:
        tap = item.get("tap")
        if not label or not tap:
            continue
        if item.get("tap_from") not in ("self", "parent") and not item.get("clickable"):
            continue
        if tuple(tap) in seen or tuple(tap) in private_taps:
            continue
        seen.add(tuple(tap))
        rows.append((item, label))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Compact MCP demo transcript.")
    parser.add_argument("--mask-addresses", action="store_true")
    args = parser.parse_args()

    display = mask if args.mask_addresses else (lambda value: value)
    client = Client()
    try:
        prompt("initialize")
        init = client.call(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "demo", "version": "0.1"},
            },
        )
        client.send("notifications/initialized")
        info = init["serverInfo"]
        say(f"  {GREEN}ok{RESET} {info['name']} {info['version']} · {init['protocolVersion']}")

        prompt("tools/list")
        tools = [tool["name"] for tool in client.call("tools/list")["tools"]]
        say(f"  {GREEN}ok{RESET} {len(tools)} tools")
        say(f"  {DIM}{', '.join(tools[:7])}{RESET}")
        say(f"  {DIM}{', '.join(tools[7:])}{RESET}")

        prompt("android.connect")
        status = client.tool("status")
        if not status.get("screen_state", {}).get("awake", True):
            client.tool("press", {"key": "wakeup", "observe": False})
            status = client.tool("status")
        connected = client.tool("connect", {"observe": False, "scan": False, "wait": 3})
        connection = connected["connection"]
        say(
            f"  {GREEN}ok{RESET} {status['model']} · Android {status['android']} · "
            f"{display(status['serial'])} · {connection['transport']}"
        )

        prompt("android.launch com.android.settings")
        launched = client.tool(
            "launch", {"package": "com.android.settings", "force_stop": True}
        )
        launched_snapshot = launched.get("snapshot") or {}
        launched_focus = launched_snapshot.get("focus") or {}
        say(
            f"  {GREEN}ok{RESET} {launched_snapshot.get('package')} · "
            f"{launched_focus.get('activity')}"
        )

        prompt("android.observe")
        snapshot = client.tool("observe", {"max_elements": 80})
        if snapshot.get("hint") or not snapshot.get("elements"):
            hint = snapshot.get("hint") or "empty accessibility tree"
            say(f"  {RED}blocked{RESET} {display(hint)}")
            return 2
        say(
            f"  {CYAN}{snapshot.get('package')}{RESET} · "
            f"{snapshot.get('screen')} · {snapshot.get('element_count')} elements"
        )
        rows = safe_rows(snapshot)
        for item, label in rows[:6]:
            say(f"  {DIM}{item['ref']:<4}{RESET} {label!r:<40} {DIM}tap {item['tap']}{RESET}")
        if len(rows) > 6:
            say(f"  {DIM}... {len(rows) - 6} more rows{RESET}")

        search = next(
            (
                item
                for item in snapshot["elements"]
                if item.get("clickable")
                and any(
                    word in field(item, "text", "desc", "id").casefold()
                    for word in ("search", "поиск")
                )
            ),
            None,
        )
        if not search:
            say(f"  {RED}error{RESET} no search control in this snapshot")
            return 2

        prompt(f"android.tap ref={search['ref']}")
        tapped = client.tool("tap", {"ref": search["ref"]})
        after = tapped.get("snapshot") or {}
        focus = after.get("focus") or {}
        say(f"  {GREEN}ok{RESET} {after.get('package')} · {focus.get('activity')}")

        prompt('android.type text="wifi" submit=true')
        typed = client.tool("type", {"text": "wifi", "submit": True})
        results = typed.get("snapshot") or {}
        hits = [
            element_label(item)
            for item in results.get("elements", [])
            if "wifi" in (field(item, "text", "desc", "id").casefold().replace("-", ""))
        ]
        say(f"  {GREEN}ok{RESET} {len(hits)} matching rows · {', '.join(hits[:3])}")

        prompt('android.type text="привет"')
        try:
            client.tool("type", {"text": "привет"})
        except ToolFailure as exc:
            message = str(exc)
            try:
                message = json.loads(message).get("error", message)
            except json.JSONDecodeError:
                pass
            first, _, rest = message.partition(". ")
            say(f"  {RED}rejected{RESET} {first}.")
            if rest:
                say(f"  {DIM}{rest}{RESET}")
        else:
            say(f"  {RED}unexpected{RESET} non-ASCII input was accepted")
            return 2

        prompt("android.screenshot")
        shot = client.tool("screenshot")
        say(f"  {GREEN}ok{RESET} {display(shot['path'])}")
        say(
            f"  {DIM}{shot['width']}x{shot['height']} · {shot['bytes']} bytes · "
            f"image stays on disk{RESET}"
        )

        prompt("android.press key=home")
        home = client.tool("press", {"key": "home"})
        say(f"  {GREEN}ok{RESET} {(home.get('snapshot') or {}).get('package')}")
        say(f"\n{DIM}13 tools, one device, stdio only.{RESET}")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
