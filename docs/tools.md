# Tool reference

All tools are called over MCP stdio. In OpenCode Code Mode they appear as
`tools.android.<name>(...)`. Every action tool returns a fresh observation by
default; pass `"observe": false` to skip it and save a dump.

## observe

Return the current screen as a compact accessibility tree.

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `max_elements` | integer 20–500 | 120 | Maximum rows to return. |
| `screenshot` | boolean | false | Also save a PNG locally; its path and size are added to the response. |

Response:

```json
{
  "snapshot_id": "3f0c9a1b2c4d",
  "package": "com.android.settings",
  "root_package": "com.android.settings",
  "rotation": 0,
  "screen": [1080, 2400],
  "element_count": 34,
  "returned_count": 34,
  "truncated": false,
  "focus": {"package": "com.android.settings", "activity": ".Settings"},
  "captured_at": "2026-12-11T20:10:00+00:00",
  "age_ms": 0,
  "elements": []
}
```

Each element has `ref`, `class`, `bounds`, `center`, `clickable`, `enabled`, and,
when present, `text`, `desc`, `id`, `tap`, `tap_from`, `long_clickable`,
`scrollable`, `editable`, `checked`, `selected`, `focused`, `password`, `depth`.

- `ref` is assigned per observation, in tree order (`e1…eN`). It expires after
  any action.
- `tap` is the centre of the element when it is clickable, otherwise the centre
  of the nearest clickable ancestor. `tap_from` is `self`, `parent`, or `none`.
- If the screen is off, the response contains `screen_state` and a `hint`. A
  locked screen or a system-UI overlay (keyguard, shade, dialog) adds the same
  fields even when the tree has elements, because a keypad is not the app.

## tap

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `ref` | string | — | Ref from the latest observation. |
| `text` | string | — | Unique visible text, content description, or resource id. |
| `x`, `y` | integer | — | Explicit screen coordinates. |
| `long` | boolean | false | Long press instead of tap. |
| `observe` | boolean | true | Return a fresh snapshot. |

Exactly one targeting mode is required. `text` must resolve to one tap point;
ambiguous matches return an error listing candidates. Disabled elements are
rejected.

## swipe

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `direction` | `up`/`down`/`left`/`right` | — | Directional scroll; `up` moves content up (finger up). |
| `x1`, `y1`, `x2`, `y2` | integer | — | Explicit swipe instead of a direction. |
| `duration_ms` | integer 50–3000 | 300 | Gesture duration. |
| `observe` | boolean | true | Return a fresh snapshot. |

## type

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `text` | string | required | ASCII only. Non-ASCII is rejected before touching the device. |
| `submit` | boolean | false | Press Enter after typing. |
| `observe` | boolean | true | Return a fresh snapshot. |

## press

`key` accepts `back`, `home`, `recents`, `enter`, `delete`, `tab`, `escape`,
`power`, `wakeup`, `sleep`, `volume_up`, `volume_down`, `menu`, `search`,
`dpad_up`, `dpad_down`, `dpad_left`, `dpad_right`, `dpad_center`.

## launch

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `package` | string | required | Installed package name. |
| `activity` | string | — | Optional activity; otherwise the launcher activity is resolved. |
| `force_stop` | boolean | false | Stop the app before launching. |
| `observe` | boolean | true | Return a fresh snapshot. |

`activity` and `package` are validated. If the resolved activity is not
exported, the wrapper falls back to a `monkey` launch.

## logs

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `package` | string | — | Filter by app package (resolved to a PID). |
| `lines` | integer 1–2000 | 200 | Number of recent lines. |
| `level` | `V`/`D`/`I`/`W`/`E`/`F` | `V` | Minimum level. |
| `crash` | boolean | false | Read the crash buffer instead of the main buffer. |

Response: `package`, `level`, `crash`, `line_count`, `text`.

## wait_for

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `text` | string | — | Wait until this text is visible. |
| `package` | string | — | Wait until this package is foreground. |
| `timeout` | number 0.5–60 | 10 | Seconds. |
| `interval` | number 0.2–5 | 1 | Poll interval. |
| `max_elements` | integer 20–500 | 120 | Snapshot size while polling. |

At least one of `text` or `package` is required. Response: `found`,
`elapsed_ms`, and usually `snapshot`; on timeout, `timeout_s` and
`last_error` when one occurred.

## status

No parameters. Returns:

```json
{
  "serial": "192.168.1.20:33683",
  "transport": "wireless",
  "model": "SM-N980F",
  "android": "13",
  "sdk": 33,
  "screen": [1080, 2400],
  "focus": {"package": "...", "activity": "..."},
  "screen_state": {"wakefulness": "Awake", "awake": true, "lockscreen": false},
  "battery": 74,
  "connection": {"serial": "...", "transport": "wireless", "reused": true}
}
```

## connect

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `serial` | string | — | Explicit ADB serial. |
| `host` | string | — | Phone IP to probe. |
| `port` | integer | — | ADB or pairing port. |
| `scan` | boolean | true | Sweep the last known `/24` if the remembered host does not answer. |
| `wait` | number 0–60 | 10 | Seconds to keep retrying while the phone appears. |
| `pair_code` | string | — | Six-digit code from the pairing dialog. |
| `usb_pair` | boolean | false | Read the code from the phone screen over USB, then pair over Wi-Fi. |
| `observe` | boolean | true | Return a fresh snapshot. |

## packages

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `filter` | string | — | Substring match on the package name. |
| `third_party` | boolean | true | Exclude system apps by default. |
| `limit` | integer 1–1000 | 300 | Maximum rows. |

## screenshot

No parameters. Saves `screen-<timestamp>-<pid>.png` under
`~/.cache/android-use/screenshots/` and returns `path`, `width`, `height`,
`bytes`. Image bytes are never returned as MCP content.

## install

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `apk` | string | required | Local path to the APK. |
| `reinstall` | boolean | true | Pass `-r` to replace an existing install. |

Response: `ok`, `apk`, `output`.

## Errors

Errors are returned as MCP tool errors with a JSON body:

```json
{"error": "Ref 'e9' is stale or unknown. Call android_observe and use a fresh ref.", "type": "tool_error"}
```

Messages name the recovery step on purpose: observe again, wake the screen,
choose a unique target, or reconnect the device.
