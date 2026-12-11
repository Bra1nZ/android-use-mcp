<div align="center">

<img src="assets/banner.png" alt="android-use — text-first computer use for real Android phones" width="100%">

**Give an AI agent hands on a real Android phone — through the accessibility tree, not pixels.**

[![tests](https://github.com/Bra1nZ/android-use-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/Bra1nZ/android-use-mcp/actions/workflows/ci.yml)
[![python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![dependencies](https://img.shields.io/badge/runtime%20dependencies-none-2ea44f)](#requirements)
[![MCP](https://img.shields.io/badge/MCP-stdio-6f42c1)](#connect-it-to-your-agent)
[![Glama](https://glama.ai/mcp/servers/Bra1nZ/android-use-mcp/badges/score.svg)](https://glama.ai/mcp/servers/Bra1nZ/android-use-mcp)
[![license](https://img.shields.io/badge/license-MIT-2ea44f)](LICENSE)

[Quick start](#quick-start) · [Demo](#what-it-looks-like) · [Tools](#tools) · [How it works](#how-it-works) · [Docs](#documentation) · [Security](#security-model) · [Evidence](docs/evidence.md)

</div>

---

`android-use` is a local [MCP](https://modelcontextprotocol.io) server that lets a
text-only model observe and operate a physical Android device over ADB. The model
sees a compact accessibility tree with stable refs, taps by `ref`, types text, and
reads the next snapshot. No screenshots, no OCR, no vision model.

```text
Android app  ──uiautomator──▶  compact tree + refs  ──▶  MCP stdio  ──▶  agent
     ▲                                                        │
     └──────────── input tap / swipe / text ◀─────────────────┘
```

> **Status: early, but used for real work.** The evidence in this repository
> comes from one physical device (Samsung Galaxy Note 10 Lite, Android 13) with a
> Russian locale. See the [claim ledger](docs/evidence.md) for exactly
> what was exercised and what was not. Treat this as a working prototype, not a
> hardened automation platform.

## Why

Desktop computer-use agents work from pixels. Android apps usually expose
something better: a semantic tree with text, resource ids, bounds, and clickable
flags. That is cheaper than vision, deterministic, debuggable, and it works with
models that cannot accept images.

The trade-off: semantics do not show visual defects (overlap, clipping, low
contrast, animation glitches). This project keeps the tree as the primary input
and a local screenshot path as an optional artifact for a human, never as model
input.

## Features

- **Text-first perception.** A `uiautomator` dump becomes a compact tree with
  `ref`s, labels, resource ids, bounds, and tap points.
- **A fresh snapshot after every action.** Each action rebuilds the tree and its
  refs; an unknown or disabled ref fails before ADB is called.
- **Zero-dependency server.** Python 3.11+ standard library only. No pip
  packages, no Node, no emulator.
- **Finds the phone by itself.** Reuses the attached device, tries the cached
  address, queries unicast mDNS, sweeps the last `/24`, and pairs when given a
  code.
- **Survives a dropped wireless link.** A transport error triggers one
  rediscovery and retry inside the same call.
- **Conservative device selection.** Only the remembered phone is adopted; other
  phones on the network are reported, never silently controlled.
- **Fail-closed input.** Non-ASCII text is rejected instead of typing garbage;
  ambiguous text targets are rejected instead of guessing.
- **Small, auditable surface.** No arbitrary shell tool in the MCP catalog; ADB
  arguments are built from validated package and activity names.

## Quick start

### Requirements

- Android 9+ (tested on 13) with **Developer options** enabled. Wireless
  debugging needs Android 11+; USB ADB works on older versions.
- `adb` from [Android Platform Tools](https://developer.android.com/tools/releases/platform-tools)
  on the machine running the agent.
- Python 3.11+.

### 1. Pair the phone once

On the phone: **Developer options → Wireless debugging → Pair device with pairing
code**. On the computer:

```sh
adb pair <phone-ip>:<pair-port> <six-digit-code>
adb connect <phone-ip>:<connect-port>
adb devices -l
```

After pairing, the phone remembers the key. When wireless debugging is toggled
again, the port changes; the server finds it over mDNS or by sweeping the last
subnet. If both fail, toggle wireless debugging or plug in USB.

### 2. Run the server

```sh
git clone https://github.com/Bra1nZ/android-use-mcp.git
cd android-use-mcp

# No install needed; stdio server:
python3 run_server.py

# Optional: install the console scripts
pipx install .
android-use status
```

### 3. Connect it to your agent

**OpenCode** (`~/.config/opencode/opencode.json`):

```jsonc
{
  "mcp": {
    "servers": {
      "android": {
        "type": "local",
        "command": ["python3", "/absolute/path/to/run_server.py"],
        "cwd": "/absolute/path/to/android-use-mcp",
        "environment": {
          "ADB_PATH": "/absolute/path/to/platform-tools/adb",
          "ANDROID_USE_STATE": "/home/you/.cache/android-use/connection.json"
        },
        "protocol": "legacy"
      }
    }
  }
}
```

**Claude Desktop / Cursor** — see [`examples/`](examples/):

```json
{
  "mcpServers": {
    "android": {
      "command": "python3",
      "args": ["/absolute/path/to/run_server.py"],
      "env": { "ADB_PATH": "/absolute/path/to/platform-tools/adb" }
    }
  }
}
```

Check the connection:

```sh
opencode mcp list     # expected: ✓ android connected
python3 -m android_use.cli status
```

## Tools

| Tool | What it does |
| --- | --- |
| `connect` | Reuse, discover, scan, or pair; returns a snapshot. |
| `observe` | Return the current accessibility tree and refs. |
| `tap` | Tap by `ref`, unique text/desc/id, or `x/y`; optional long press. |
| `swipe` | Directional scroll or an explicit coordinate swipe. |
| `type` | Type ASCII text, optionally press Enter. |
| `press` | Back, home, recents, enter, delete, power, volume, dpad. |
| `launch` | Launch a package or activity; optional force-stop. |
| `logs` | Read logcat, filter by package and level, or read the crash buffer. |
| `wait_for` | Poll until text appears and/or a package is foreground. |
| `status` | Model, Android version, screen, focus, battery, serial, connection. |
| `packages` | List installed packages, third-party by default. |
| `screenshot` | Save a PNG locally; return path and dimensions only. |
| `install` | Install a local APK with `adb install -r`. |

Full parameters and response shapes: [`docs/tools.md`](docs/tools.md).

A typical `observe` element:

```json
{
  "ref": "e2",
  "class": "Button",
  "desc": "Search settings",
  "bounds": [933, 137, 1080, 317],
  "tap": [1006, 227],
  "clickable": true,
  "enabled": true
}
```

## How it works

```mermaid
flowchart LR
    A[Agent] -->|MCP stdio| B[android-use server]
    B --> C[Session<br/>refs + latest snapshot]
    C --> D[AndroidDevice<br/>bounded ADB wrapper]
    D --> E[Connector<br/>cache · mDNS · scan · pair]
    D -->|uiautomator dump| F[UI tree]
    D -->|input tap/swipe/text| G[Device]
    D -->|logcat / screencap| H[Diagnostics]
```

1. `observe` runs `uiautomator dump`, parses the XML, and assigns `e1…eN` refs.
   Nested labels inherit the tap point of their clickable ancestor.
2. An action uses the ref or a unique text match, then observes again. The old
   refs are discarded.
3. If the ADB transport drops, the call re-runs discovery and retries once.
4. Discovery is ordered and conservative: attached device → cached
   `host:port` → unicast mDNS → `/24` sweep → pairing.

Details: [`docs/architecture.md`](docs/architecture.md).

## What it looks like

![An agent connects, observes the Settings tree, taps by ref, types a query, then goes home](assets/demo.gif)

The recording is one real MCP session, produced by
[`examples/demo_client.py`](examples/demo_client.py): a small stdio client, no
agent framework. Only the LAN address and the home path are masked; the
signed-in account row is omitted from the visible rows.

The live integration test exercises the same loop an agent uses:

```text
$ python3 tests/smoke_mcp.py
server: {'name': 'android-use', 'version': '0.1.0'} protocol: 2025-11-25
tools: observe, tap, swipe, type, press, launch, logs, wait_for, status,
       connect, packages, screenshot, install
device: SM-N980F 13 192.168.1.20:33683
connect: 192.168.1.20:33683 transport: wireless reused: True
observe: com.android.settings 21 elements
tap ref: e2 -> com.android.settings.intelligence.search.SearchActivity
type wifi: True
unicode: rejected as expected
home: True -> com.sec.android.app.launcher
```

## Documentation

| Document | Contents |
| --- | --- |
| [Architecture](docs/architecture.md) | Process model, discovery, retries, state file. |
| [Tools](docs/tools.md) | Every parameter and response field. |
| [Troubleshooting](docs/troubleshooting.md) | Silent mDNS, screen off, ports, multiple phones. |
| [Evidence](docs/evidence.md) | Claim ledger, test commands, live results, limits. |
| [DPI-bypass case study](docs/dpi-bypass.md) | A real setup on a filtered network. |

## Security model

This is a local developer tool with the reach of an ADB-connected operator. It is
not a sandbox, a policy engine, or an authorization boundary. Run it only on
devices and machines you trust, with an agent you trust with that device.

What reduces accidental damage:

- No arbitrary shell command in the MCP catalog.
- Package and activity names are validated before `am start`.
- Non-ASCII input is rejected; ambiguous targets are rejected.
- Refs expire after every action.
- Screenshot bytes are written locally and never returned as image content.
- Other phones are reported, not adopted.
- The server is a local stdio process, not a network listener.

What it does **not** do:

- It does not redact personal data from the tree or logcat.
- It does not prevent the agent from opening apps or reading the screen.
- It does not verify the business effect of a tap.
- It does not protect against prompt injection from UI text.
- It does not bypass a lock screen.

Everything the phone displays is untrusted data. A button label or notification
can contain text aimed at the agent; never treat it as an instruction.

## Limitations

- Tested on one device and one Android version. OEM skins vary.
- Apps with custom-drawn UI expose few or no accessibility nodes.
- Multiple displays are not modeled; the default display is used.
- `type` is ASCII-only without a helper IME.
- No visual assertion: a semantic test can pass while the UI is visually broken.
- Discovery assumes the phone is on a reachable LAN; multicast mDNS often does
  not cross NAT.

## Roadmap

1. Unicode input through an optional helper IME.
2. A visual fallback that returns text boxes from OCR or a VLM, keeping image
   bytes out of the model context.
3. Record/replay of observe-act pairs as reproducible tests.
4. USB bootstrap: enable wireless debugging and recover a dead mDNS responder
   over USB.
5. Multi-device sessions with explicit serial selection.
6. Redaction and per-app allowlists.
7. Negative tests for injection, stale refs, disabled controls, and rotation.

## Contributing

Issues and pull requests are welcome. Start with
[CONTRIBUTING.md](CONTRIBUTING.md). Unit tests need no phone:

```sh
PYTHONPATH=. python3 -m unittest discover -s tests -v
```

The live smoke test requires a connected device and a Settings app:

```sh
python3 tests/smoke_mcp.py
```

## License

[MIT](LICENSE) © Bra1nZ

The bridge is independent of Google, Samsung, and the MCP project. Android is a
trademark of Google LLC.
