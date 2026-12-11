#!/usr/bin/env python3
"""Manual CLI for the Android bridge, useful for debugging without an MCP client."""

from __future__ import annotations

import argparse
import json
import sys

from android_use.adb import AdbError, AndroidDevice
from android_use.server import Session, ToolError
from android_use.ui import find_by_ref


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Control an Android device over ADB.")
    parser.add_argument("--serial", help="ADB serial (default: auto-detect one device)")
    parser.add_argument("--adb", help="Path to the adb binary")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Device status")

    connect = sub.add_parser("connect", help="Discover, pair and connect")
    connect.add_argument("--host", help="Phone IP address")
    connect.add_argument("--port", type=int, help="ADB or pairing port")
    connect.add_argument("--scan", dest="scan", action="store_true", default=True)
    connect.add_argument("--no-scan", dest="scan", action="store_false")
    connect.add_argument("--wait", type=float, default=10.0)
    connect.add_argument("--pair-code", help="Six-digit pairing code")
    connect.add_argument("--usb-pair", action="store_true")

    observe = sub.add_parser("observe", help="Dump the accessibility tree")
    observe.add_argument("--max-elements", type=int, default=120)
    observe.add_argument("--screenshot", action="store_true")

    tap = sub.add_parser("tap", help="Tap an element or coordinate")
    tap.add_argument("--ref", help="Element ref from a fresh observation")
    tap.add_argument("--text", help="Unique visible text/desc/id")
    tap.add_argument("--x", type=int)
    tap.add_argument("--y", type=int)
    tap.add_argument("--long", action="store_true")
    tap.add_argument("--no-observe", action="store_true")

    swipe = sub.add_parser("swipe", help="Swipe/scroll")
    swipe.add_argument("--direction", choices=["up", "down", "left", "right"])
    swipe.add_argument("--x1", type=int)
    swipe.add_argument("--y1", type=int)
    swipe.add_argument("--x2", type=int)
    swipe.add_argument("--y2", type=int)
    swipe.add_argument("--duration-ms", type=int, default=300)
    swipe.add_argument("--no-observe", action="store_true")

    type_cmd = sub.add_parser("type", help="Type ASCII text")
    type_cmd.add_argument("--text", required=True)
    type_cmd.add_argument("--submit", action="store_true")
    type_cmd.add_argument("--no-observe", action="store_true")

    press = sub.add_parser("press", help="Send a key")
    press.add_argument("--key", required=True)
    press.add_argument("--no-observe", action="store_true")

    launch = sub.add_parser("launch", help="Launch an app")
    launch.add_argument("--package", required=True)
    launch.add_argument("--activity")
    launch.add_argument("--force-stop", action="store_true")
    launch.add_argument("--no-observe", action="store_true")

    logs = sub.add_parser("logs", help="Read logcat")
    logs.add_argument("--package")
    logs.add_argument("--lines", type=int, default=200)
    logs.add_argument("--level", choices=["V", "D", "I", "W", "E", "F"], default="V")
    logs.add_argument("--crash", action="store_true")

    packages = sub.add_parser("packages", help="List packages")
    packages.add_argument("--filter")
    packages.add_argument("--all", action="store_true", help="Include system apps")
    packages.add_argument("--limit", type=int, default=300)

    sub.add_parser("screenshot", help="Save a PNG locally")

    install = sub.add_parser("install", help="Install a local APK")
    install.add_argument("--apk", required=True)
    install.add_argument("--no-reinstall", action="store_true")

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    session = Session(AndroidDevice(serial=args.serial, adb_path=args.adb))
    observe = not getattr(args, "no_observe", False)

    try:
        if args.command == "status":
            payload = session.status()
        elif args.command == "connect":
            payload = session.connect(
                host=args.host,
                port=args.port,
                scan=args.scan,
                wait=args.wait,
                pair_code=args.pair_code,
                usb_pair=args.usb_pair,
                observe=False,
            )
        elif args.command == "observe":
            payload = session.observe(
                max_elements=args.max_elements, screenshot=args.screenshot
            )
        elif args.command == "tap":
            if args.ref:
                session.observe()
                if not find_by_ref(session.snapshot or {}, args.ref):
                    raise ToolError(f"Ref {args.ref!r} is not present on the current screen.")
                payload = session.tap(ref=args.ref, long=args.long, observe=observe)
            elif args.text:
                payload = session.tap(text=args.text, long=args.long, observe=observe)
            elif args.x is not None and args.y is not None:
                payload = session.tap(
                    x=args.x, y=args.y, long=args.long, observe=observe
                )
            else:
                raise ToolError("Use --ref, --text, or both --x and --y.")
        elif args.command == "swipe":
            payload = session.swipe(
                direction=args.direction,
                x1=args.x1,
                y1=args.y1,
                x2=args.x2,
                y2=args.y2,
                duration_ms=args.duration_ms,
                observe=observe,
            )
        elif args.command == "type":
            payload = session.type_text(
                text=args.text, submit=args.submit, observe=observe
            )
        elif args.command == "press":
            payload = session.press(key=args.key, observe=observe)
        elif args.command == "launch":
            payload = session.launch(
                package=args.package,
                activity=args.activity,
                force_stop=args.force_stop,
                observe=observe,
            )
        elif args.command == "logs":
            payload = session.logs(
                package=args.package,
                lines=args.lines,
                level=args.level,
                crash=args.crash,
            )
        elif args.command == "packages":
            payload = session.packages(
                filter_text=args.filter,
                third_party=not args.all,
                limit=args.limit,
            )
        elif args.command == "screenshot":
            payload = session.screenshot()
        elif args.command == "install":
            payload = session.install(apk=args.apk, reinstall=not args.no_reinstall)
        else:
            raise ToolError(f"Unknown command: {args.command}")
    except (AdbError, ToolError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.command == "logs" and isinstance(payload, dict):
        print(payload.get("text", ""))
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
