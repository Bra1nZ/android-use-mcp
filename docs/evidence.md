# Evidence and claim ledger

This project is evidence-first by habit: a claim is listed with the check that
exercised it, the environment where it ran, and what remains unverified.

Last evidence run: **2026-12-11**, Samsung Galaxy Note 10 Lite (SM-N980F),
Android 13 (SDK 33), Russian locale, wireless ADB over a VM behind NAT.

## Automated tests

```sh
PYTHONPATH=. python3 -m unittest discover -s tests -v
```

Result: **32 tests, OK** (parser, state, selection, pairing, focus/keyguard).

The live integration test needs a connected device and launches Settings:

```sh
python3 tests/smoke_mcp.py
```

Result:

```text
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

The smoke test finds the search control by its accessible label, taps it by
`ref`, types `wifi`, verifies a Wi-Fi result appears, checks that Cyrillic is
rejected, and returns home. It is a manual integration check tied to one device
and locale, not a CI test.

## Live connection checks

- `connect` inside OpenCode reused the attached phone.
- `adb kill-server` followed by `connect` rediscovered the phone over unicast
  mDNS and reconnected (2.4 s).
- `adb disconnect` followed by `status()` in the same Python process
  reconnected inside the call, proving the retry path.
- After the phone's mDNS responder stopped answering, `connect` reconnected
  through the cached `host:port`.
- A corrupted state port (`39999`) was replaced by the real port when the device
  was already connected.
- With the screen dozing, `observe` returned zero elements, `screen_state`, and
  the wakeup hint; after `press wakeup` the launcher tree returned.

## Claim ledger

`tested` means an executed check with the environment recorded, not a
product-wide guarantee. `open` means no executed evidence yet.

| ID | Claim | Mechanism | Evidence | Scope | Status | Limitations | Verified |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C-01 | OpenCode connects to the MCP server and lists its tools. | Local stdio server registered under `mcp.servers.android`. | `opencode mcp list` showed `✓ android connected`; smoke test completed `initialize` and `tools/list`. | OpenCode 2.4.2, local stdio. | tested | No authentication; local only. | 2026-12-11 |
| C-02 | A uiautomator dump becomes a compact tree with refs and parent tap points. | `android_use/ui.py`, `observe`. | Parser tests; live snapshots returned 21–34 elements. | Standard uiautomator XML on Android 13. | tested | Apps without semantics expose little; labels are localized; the tree may contain personal data. | 2026-12-11 |
| C-03 | An agent can tap by ref and by unique text. | `Session.tap`, `_element_by_ref`, `_element_by_text`, ADB `input tap`. | Live tap on ref `e2` and on “Поиск настроек” both opened `SearchActivity`. | SM-N980F, Android 13, Russian locale. | tested | Refs expire after an action; ambiguous text is rejected. | 2026-12-11 |
| C-04 | Directional swipe changes the visible list. | `input swipe` with coordinates from the last screen size. | Settings list changed after an up swipe. | SM-N980F, Android 13. | tested | No fling control. | 2026-12-11 |
| C-05 | ASCII text and Enter reach a focused field. | `input text`, `keyevent 66`, shell-safe quoting. | Typed `wifi` into Settings search; results included Wi-Fi. | SM-N980F, Android 13. | tested | ASCII only; the target field must have focus. | 2026-12-11 |
| C-06 | Non-ASCII text is rejected before reaching the device. | Explicit check in `AndroidDevice.input_text`. | Live `type("привет")` returned a tool error mentioning ASCII. | This implementation. | tested (negative) | No Unicode input without a helper IME. | 2026-12-11 |
| C-07 | An installed app can be launched by package. | `cmd package resolve-activity`, `am start -W`, monkey fallback. | `launch com.android.settings` opened Settings; YouTube's non-exported activity launched through the fallback. | Installed apps with a launchable activity. | tested | Deep links and app permissions are not handled. | 2026-12-11 |
| C-08 | Recent logcat lines can be retrieved and filtered. | `logcat -d -v threadtime -t N`, optional PID and level. | Launcher lines returned; a warning-level Settings query returned an empty result. | Android 13, normal log buffer. | tested | Crash buffer not exercised; logs can contain personal data. | 2026-12-11 |
| C-09 | A dropped call reconnects inside the same process. | `_run` catches device-loss errors, re-runs discovery, retries once. | `adb disconnect`, then `status()` in the same process succeeded. | SM-N980F, Android 13. | tested | One retry per call; a long outage needs `connect` with `wait`. | 2026-12-11 |
| C-10 | The bridge reconnects after the ADB server is restarted. | `adb kill-server` → `start-server` → cached probe/mDNS → `adb connect`. | Live `adb kill-server` followed by `connect` returned the device in 2.4 s. | This host, wireless ADB. | tested | mDNS must answer or the port must be unchanged. | 2026-12-11 |
| C-11 | The bridge reconnects through the cached address when mDNS is silent. | `_ensure_once` tries `adb connect <cached host:port>` before discovery. | After the phone's mDNS stopped answering, `connect` reconnected via the cached port. | SM-N980F, Android 13. | tested | A changed port is not found this way. | 2026-12-11 |
| C-12 | Unicast mDNS finds the current wireless-debugging port. | `android_use/mdns.py`, PTR/SRV/TXT/A parsing, QU bit. | Live discovery returned the phone's `_adb-tls-connect` instance and current port; it also found a second phone on the same `/24`. | Same LAN, VM behind NAT. | tested | Multicast does not cross this NAT; the phone's responder went silent after `mdnsd` restarted. | 2026-12-11 |
| C-13 | A changed port or IP is matched to the remembered phone. | Instance, host, and model matching in `Connector`. | Selection and matching unit tests, including a port change, USB recovery, and a reused IP with another model. | This implementation. | tested (unit) | No live wireless-debugging toggle; that would cut the only control channel. | 2026-12-11 |
| C-14 | Other phones are not adopted silently. | `_choose` refuses unmatched candidates when history exists. | Unit test with a second instance; the live `/24` also exposed a second Android device. | Same LAN. | tested (unit + discovery) | A first run with several phones asks for host/port. | 2026-12-11 |
| C-15 | A stale state file heals from an already-connected device. | `_present` adopts a connected device matching host and model. | Port `39999` in the state was replaced by the real `33683` after a `connect`. | SM-N980F, Android 13. | tested | Requires the device to be connected and the model to match. | 2026-12-11 |
| C-16 | The pairing dialog can be parsed over USB. | Regex extraction of a six-digit code and `IP:port` from the UI XML. | Unit tests for the dialog and for a code that must not be read as a port. | This implementation. | tested (parser only) | The live USB pairing flow was not exercised; USB debugging was off. | 2026-12-11 |
| C-17 | A screen-off screen is reported, not silently empty. | `dumpsys power` in `screen_state`, hint in `observe`. | Live sleep → `observe` returned 0 elements, `Dozing`, and the hint; wakeup restored 26 elements. | SM-N980F, Android 13. | tested | The hint cannot unlock a secure phone. | 2026-12-11 |
| C-18 | A local APK can be installed. | `adb install -r`. | `install` returned Success for the ByeByeDPI 1.8.3 APK; the package appeared with that version. | SM-N980F, Android 13, arm64 APK. | tested | Signing and ABI compatibility were checked by hand for this file, not by the tool. | 2026-12-11 |
| C-19 | A screenshot can be saved locally without returning image data. | `exec-out screencap -p`, write PNG, return path/dimensions. | The MCP tool returned `path`, `width` 1080, `height` 2400, and `bytes` with no image content. | SM-N980F, Android 13. | tested | Files accumulate; not a visual assertion. | 2026-12-11 |
| C-20 | The MCP surface has no arbitrary shell tool. | Bounded tool catalog; package/activity validation; constant ADB arguments. | Code review of `server.py`, `adb.py`, `connection.py`. | Local trusted process. | reviewed | ADB is powerful; this is not a sandbox or an authorization boundary. | 2026-12-11 |
| C-21 | No local emulator was used. | Environment check. | `/dev/kvm` absent; the reference setup used a physical phone. | This Linux VM. | tested | A physical device or a KVM-capable host is required. | 2026-12-11 |
| C-22 | A keyguard bouncer is reported as locked even when it exposes a keypad tree. | `screen_state` checks `isKeyguardShowing` in `dumpsys window`; `observe` adds an unlock hint for a system-UI overlay. | Live Bouncer window: `lockscreen: true`; `observe` returned 38 keypad elements plus the unlock hint. Unit tests cover bouncer, app, and dozing dumps. | SM-N980F, Android 13. | tested | Detection is OEM-flavored; the bridge still cannot unlock the phone. | 2026-12-11 |

## Open claims and residual risk

- **Prompt injection through screen text.** The server instructs the model to
  treat UI text as data but cannot enforce it.
- **Personal data exposure.** Trees and logcat can contain names, accounts,
  notifications, and message text. Use a dedicated device or add redaction.
- **No visual verification.** Semantic tests can pass while the UI is visually
  broken.
- **No Unicode input.** Cyrillic and other non-ASCII text is rejected.
- **mDNS can go silent.** Observed live after `mdnsd` restarted.
- **First-time pairing needs a code or USB.** The agent has no channel to the
  phone before pairing.
- **No app allowlist.** The agent can interact with any app the device exposes.
- **No authentication.** Do not expose this server over a network.

## Environment

- Linux VM, kernel 6.12, Python 3.11.2
- OpenCode 2.4.2
- Android Platform Tools 37.0.3
- Samsung SM-N980F, Android 13 (SDK 33), Russian locale
- Wireless ADB over the local network, VM behind NAT
- A second Android device was visible on the same `/24` and was not controlled
