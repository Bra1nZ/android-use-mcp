# Troubleshooting

## The device is not found

Check the transport first:

```sh
adb devices -l
python3 -m android_use.cli status
```

If `adb devices` is empty, the phone either dropped wireless debugging or changed
its port. Run `connect` again; it tries the cached address, then unicast mDNS,
then a `/24` sweep. If all fail, toggle wireless debugging on the phone or use
USB.

## Wireless debugging port changed

The connect port is random per toggle. The server matches the remembered phone
by mDNS instance or host plus model, so a changed port is picked up
automatically. This phone's mDNS responder once stopped advertising after
`mdnsd` restarted; the cached `host:port` kept working. If the port changed while
mDNS was silent, there is no out-of-band channel left: toggle wireless debugging
again or connect USB.

## More than one phone is attached or advertising

The server never guesses. With a remembered phone, only that phone is adopted.
Without history and several candidates, `connect` returns the candidates and
asks for `host` and `port`:

```json
{"host": "192.168.1.20", "port": 33683, "scan": false}
```

You can also set `ANDROID_SERIAL` or pass `serial` to any tool.

## `observe` returns zero elements

Read `screen_state` and the `hint` in the response.

- `Dozing` / `awake: false`: the screen is off. Call `press` with
  `key=wakeup`, then observe again.
- `lockscreen: true`: ask the user to unlock. The bridge does not bypass a lock
  screen.
- Awake, unlocked, still empty: the app may draw on a canvas or disable
  accessibility. Use the screenshot tool for a human or a separate vision
  fallback; report the limitation instead of guessing taps.

## A tap does nothing

- Refs expire after every action. If a ref was taken before the previous tap,
  it is stale; observe again.
- Some Compose or custom UIs report a clickable button whose tap is swallowed.
  In that case, try tapping the label, use `x/y`, or open the screen directly:

  ```sh
  adb shell am start -n <package>/<activity>
  ```

  Observed example: the ByeByeDPI "Настройки" button did not navigate, while
  `am start -n io.github.romanvht.byedpi/.activities.SettingsActivity` worked.
- A modal window can cover the tree. Check the foreground window:

  ```sh
  adb shell dumpsys window windows | grep -E 'mCurrentFocus|Window #'
  ```

## `am start -n` fails with `SecurityException: not exported`

This is expected for activities without an exported intent filter. Use the MCP
`launch` tool; it resolves the launcher activity and falls back to `monkey`,
which can start it.

## `pm list packages` fails with a `SecurityException` about user 150

On devices with a Secure Folder or a work profile, a bare `pm list packages`
can trip over secondary users. Use `--user 0`, which the `packages` tool does by
default.

## Non-ASCII text is rejected

ADB's `input text` cannot type Cyrillic, CJK, or emoji reliably. The bridge
rejects such input instead of entering mojibake. Options: type an ASCII query,
paste from the clipboard manually, or add a helper IME (roadmap).

## `uiautomator dump` fails or returns a partial file

The wrapper retries the dump and asks `uiautomator` to write to stdout. If an app
is mid-animation, wait and observe again. Very large trees are truncated by
`max_elements`; increase it up to 500.

## "Connection reset" or "offline" mid-session

`AndroidDevice` reconnects once inside the same call for known transport errors.
If that fails, run `connect` with a larger `wait`. A VPN or a network switch can
also drop the wireless ADB session; reconnect after the network settles.

## ADB server restart

The bridge starts the server on demand and reconnects through the cached
address. `adb kill-server` followed by a tool call works; a manual
`adb start-server` is not required.

## USB pairing

If wireless debugging cannot be enabled without a cable, connect USB, enable USB
debugging, and call `connect` with `usb_pair: true`. The bridge reads the pairing
code and the Wi-Fi address from the dialog, then pairs over Wi-Fi. This path is
implemented but was not exercised on the reference device; see
[evidence](evidence.md).

## Screenshots are saved but invisible to the model

That is deliberate. The screenshot tool returns a path, width, height, and byte
count. Image bytes stay on the controlling machine for a human or a separate
vision component.
