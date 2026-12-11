#!/usr/bin/env python3
"""Integration smoke test for the MCP server. Requires a connected device."""

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADB = Path.home() / "tools" / "android-platform-tools" / "platform-tools" / "adb"


class Client:
    def __init__(self) -> None:
        env = os.environ.copy()
        env["ADB_PATH"] = str(ADB)
        self.proc = subprocess.Popen(
            [sys.executable, "-u", str(ROOT / "run_server.py")],
            cwd=ROOT,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.next_id = 1

    def send(self, method: str, params: dict | None = None) -> None:
        payload = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()

    def call(self, method: str, params: dict | None = None, timeout: float = 45):
        request_id = self.next_id
        self.next_id += 1
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            payload["params"] = params
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()
        ready, _, _ = select.select([self.proc.stdout], [], [], timeout)
        if not ready:
            raise TimeoutError(f"No response to {method} within {timeout}s")
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError(f"Server exited during {method}")
        response = json.loads(line)
        if "error" in response:
            raise RuntimeError(f"{method}: {response['error']}")
        return response["result"]

    def tool(self, name: str, arguments: dict | None = None):
        result = self.call("tools/call", {"name": name, "arguments": arguments or {}})
        content = result.get("content") or []
        text = content[0].get("text", "") if content else ""
        if result.get("isError"):
            raise RuntimeError(f"{name}: {text}")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text

    def close(self) -> None:
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()
        stderr = self.proc.stderr.read() if self.proc.stderr else ""
        if stderr.strip():
            print("server stderr:", stderr.strip(), file=sys.stderr)


def main() -> int:
    client = Client()
    try:
        init = client.call(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "smoke", "version": "0.1"},
            },
        )
        print("server:", init["serverInfo"], "protocol:", init["protocolVersion"])
        client.send("notifications/initialized")

        tools = client.call("tools/list")
        names = [tool["name"] for tool in tools["tools"]]
        print("tools:", ", ".join(names))
        assert {
            "observe",
            "tap",
            "swipe",
            "type",
            "press",
            "launch",
            "logs",
            "status",
            "connect",
        } <= set(names)

        status = client.tool("status")
        print("device:", status["model"], status["android"], status["serial"])

        # A dozing phone returns an empty accessibility tree; wake it first.
        if not status.get("screen_state", {}).get("awake", True):
            client.tool("press", {"key": "wakeup", "observe": False})
            print("wakeup: sent")

        connected = client.tool("connect", {"observe": False, "scan": False, "wait": 3})
        info = connected["connection"]
        print(
            "connect:",
            info["serial"],
            "transport:",
            info["transport"],
            "reused:",
            info["reused"],
        )
        assert info["connected"] is True

        # Dismiss a notification shade left over from a sleeping screen.
        client.tool("press", {"key": "home", "observe": False})

        launched = client.tool(
            "launch", {"package": "com.android.settings", "force_stop": True}
        )
        snapshot = launched.get("snapshot") or client.tool(
            "observe", {"max_elements": 60}
        )

        def is_search(element: dict) -> bool:
            label = (element.get("desc") or element.get("text") or "").casefold()
            return ("поиск" in label or "search" in label) and element.get("clickable")

        search = None
        for _ in range(15):
            search = next(
                (element for element in snapshot.get("elements", []) if is_search(element)),
                None,
            )
            if search:
                break
            time.sleep(1)
            snapshot = client.tool("observe", {"max_elements": 60})

        print(
            "observe:",
            snapshot.get("package"),
            f"{snapshot.get('element_count', 0)} elements",
        )
        if not search:
            raise RuntimeError(
                f"Search control not found among {len(snapshot.get('elements', []))} elements"
            )
        tapped = client.tool("tap", {"ref": search["ref"]})
        result_snapshot = tapped.get("snapshot") or {}
        result_activity = (result_snapshot.get("focus") or {}).get("activity") or ""
        print("tap ref:", search["ref"], "->", result_activity)
        assert "SearchActivity" in result_activity

        typed = client.tool("type", {"text": "wifi", "submit": True})
        typed_snapshot = typed.get("snapshot") or {}
        wifi_result = any(
            "wi-fi" in ((element.get("text") or element.get("desc") or "").casefold())
            for element in typed_snapshot.get("elements", [])
        )
        print("type wifi:", typed.get("ok"), "wifi result:", wifi_result)

        try:
            client.tool("type", {"text": "привет"})
        except RuntimeError as exc:
            assert "ASCII" in str(exc)
            print("unicode: rejected as expected")
        else:
            raise AssertionError("Unicode type should have been rejected")

        client.tool("press", {"key": "back", "observe": False})
        home = client.tool("press", {"key": "home"})
        print("home:", home.get("ok"), "->", (home.get("snapshot") or {}).get("package"))
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
