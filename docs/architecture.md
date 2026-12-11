# Architecture

The server is one process, one device, one conversation. It speaks MCP over
stdio, so the agent owns the lifetime of the process; there is no network
listener and no daemon.

```text
agent
  │  MCP (JSON-RPC over stdio)
  ▼
server.py ── Session ──► AndroidDevice ──► adb
  │            │              │
  │            │              ├─ shell()      bounded argv, no shell=True
  │            │              ├─ exec_out()   screenshots
  │            │              └─ retry        one rediscovery per call
  │            │
  │            └─ latest snapshot + refs
  │
  └─ ui.py: uiautomator XML -> rows with refs, tap points, flags
```

## Components

| Module | Responsibility |
| --- | --- |
| `server.py` | MCP handshake, tool catalog, dispatch, `Session`, errors. |
| `adb.py` | `AndroidDevice`: argv-level ADB wrapper, device state, input, logcat, install, screenshot, one retry. |
| `connection.py` | `Connector`: state file, discovery, selection, pairing, reconnect. |
| `mdns.py` | Unicast DNS query for `_adb-tls-connect._tcp`, PTR/SRV/TXT/A parsing. |
| `ui.py` | XML to compact tree, ref assignment, tap-point inheritance, text lookup. |
| `cli.py` | The same `Session` API without an MCP client, for debugging. |

## Observation pipeline

1. `adb shell uiautomator dump /dev/tty` (with retries) produces XML.
2. Every node with text, a content description, or an interesting flag
   (clickable, scrollable, editable, checkable, selected) becomes a row.
3. A row gets `e1…eN` in tree order. `tap` is its own centre when clickable,
   otherwise the centre of the nearest clickable ancestor.
4. The first `max_elements` rows are returned. `element_count`,
   `returned_count`, and `truncated` make truncation explicit.
5. `package` comes from the focused window; `snapshot_id` is a hash of the XML,
   so two identical screens share an id.
6. An empty tree triggers a screen-state check and a recovery hint (wakeup,
   unlock, or no accessible semantics).

Refs are intentionally short-lived. They refer to positions in one snapshot, and
the next action rebuilds the snapshot.

## Action pipeline

- Targeting is resolved in this order: `ref` → unique `text`/`desc`/`id` →
  `x/y`. Each mode is validated; ambiguity and disabled targets fail before
  ADB is called.
- `tap`, `swipe`, `type`, and `press` use `input` subcommands with explicit
  coordinates or keys.
- After the action, `Session` observes again and returns `{"action": ...,
  "snapshot": ...}`. `observe: false` skips the dump for speed.

## Discovery ladder

`Connector.ensure()` walks this list and returns the first success:

1. **Explicit selection.** `serial`, `host`, `port`, or `ANDROID_SERIAL`.
2. **Already attached.** `adb devices` is checked; the remembered device wins
   when several are attached.
3. **Cached address.** `adb connect <host:port>` from the state file. This
   survives an ADB server restart and a phone that stopped answering mDNS.
4. **Unicast mDNS.** A direct DNS query to the remembered host, an explicit
   host, or `ANDROID_DISCOVERY_HOSTS` returns the current
   `_adb-tls-connect._tcp` port. Multicast does not cross many VM/NAT setups,
   so the query is unicast.
5. **Subnet sweep.** `/24` probes (remembered and local) when `scan=true` or
   when there is no history.
6. **Pairing.** `pair_code` runs `adb pair`; `usb_pair` reads the code from the
   visible pairing dialog over USB first.

Selection rules:

- A remembered mDNS instance, or a matching host plus model, identifies the
  phone across a port or IP change.
- A different model at the same host is not adopted.
- With no history and several phones, `connect` stops and asks for `host` and
  `port`.
- With no history and one phone, it connects.
- Only the remembered phone is reconnected automatically; others are reported.

## State file

Default `~/.cache/android-use/connection.json`, overridable with
`ANDROID_USE_STATE`:

```json
{
  "serial": "192.168.1.20:33683",
  "host": "192.168.1.20",
  "port": 33683,
  "instance": "adb-<serial>-<suffix>._adb-tls-connect._tcp.local",
  "model": "SM-N980F",
  "subnet": "192.168.1.0/24",
  "updated_at": "2026-12-11T19:33:10+00:00"
}
```

Writes are atomic (temporary file plus rename). Discovery results are cached for
10 seconds to avoid flooding the phone's mDNS responder.

## Retry and errors

- `AndroidDevice._run` catches transport-loss errors (`device offline`,
  `device not found`, `connection reset`, `no devices`), reconnects once, and
  retries the command.
- `observe` retries the dump itself, because `uiautomator` occasionally writes
  a partial file.
- Errors carry the recovery step: `AdbError` for ADB failures,
  `ConnectionError` for discovery, `PairingRequired` for an unpaired phone,
  `ToolError` for invalid arguments or stale refs.

## Design choices

| Choice | Reason | Cost |
| --- | --- | --- |
| Accessibility tree over pixels | Cheap, deterministic, works with text-only models. | Invisible to custom-drawn UIs and visual defects. |
| Refs per snapshot | Prevents acting on a stale screen. | The agent must observe between actions. |
| One retry per call | Recovers a common wireless drop without hiding a dead device. | A long outage still needs `connect`. |
| Conservative selection | Avoids controlling the wrong phone on a shared network. | A first run with several phones needs input. |
| ASCII-only typing | Fails loudly instead of typing garbage. | No Cyrillic without a helper IME. |
| No shell tool | Keeps the MCP surface small and auditable. | Some diagnostics need a terminal. |
