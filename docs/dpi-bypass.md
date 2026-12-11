# Case study: a DPI-blocked network

This page records how the bridge was used to set up a working bypass on a
network that resets YouTube and Telegram. It is a field note, not a feature of
the server and not a recommendation to bypass anyone's rules.

Device: Samsung Galaxy Note 10 Lite (SM-N980F), Android 13 (SDK 33). No root.

## Split setup

| Target | Path | Result |
| --- | --- | --- |
| Telegram | MTProto proxy inside the app | works |
| YouTube (browser and app) | ByeByeDPI VPN, desync strategy | works |
| General HTTPS | same VPN | partial (28 of 84 tested domains) |

Two mechanisms were needed because they solve different layers of the block.

## What the VPN fixed

ByeByeDPI 1.8.3 (`io.github.romanvht.byedpi`) was installed from its release
APK and a strategy was chosen with the app's built-in tester over its Telegram,
Googlevideo, and Youtube site lists (60 strategies x 84 domains). The applied
strategy:

```text
-d1 -s1+s -s3+s -s6+s -s9+s -s12+s -s15+s -s20+s -s30+s -a1
```

With the VPN up, `m.youtube.com` in Chrome and the YouTube app both load their
home feed. The tunnel is a normal `VpnService` (`tun0`, local endpoint
`127.0.0.1:1080`).

## Why Telegram needed a proxy

Baseline: the Telegram app stayed on `Соединение...` indefinitely, and its
connections to the data centres never left `SYN-SENT`:

```text
SYN-SENT  192.168.1.20:49232  149.154.167.99:443
SYN-SENT  192.168.1.20:57856  149.154.167.51:5222
SYN-SENT  192.168.1.20:42862  149.154.175.100:5222
```

The same app stayed disconnected with the VPN on, and `https://telegram.org`
in Chrome with the VPN on returned `ERR_CONNECTION_RESET`. The desync strategy
covers TLS SNI blocks; it does not make MTProto reachable on this network.

Adding a public MTProto proxy through a `tg://proxy?...` link and pressing
"Подключить прокси" changed the result:

- the app left the `Соединение...` state and loaded its chat list;
- `ss -tn` showed 21 established connections to the proxy addresses and zero
  direct connections to `149.154.*`;
- the proxy leg also ran inside `tun0`, so both fixes worked at once.

The proxy server address and secret are omitted here on purpose: a public
proxy is an ephemeral, untrusted endpoint. Use your own or a trusted one.

## Reproducing with the bridge

The agent performed the usual loop: `observe`, `tap` by ref, read the returned
snapshot. Two practical notes from this device:

- `am start -n <package>/<activity>` fails for non-exported activities such as
  YouTube's `MainActivity` (`SecurityException: not exported`). The MCP
  `launch` tool falls back to `monkey` and works.
- The ByeByeDPI "Настройки" button on the main screen did not navigate when
  tapped, although it reports clickable. The settings activity opens with
  `am start -n io.github.romanvht.byedpi/.activities.SettingsActivity`.

Useful checks from a terminal:

```sh
adb shell 'ss -tn | grep 149.154'     # should be empty once the proxy works
adb shell 'ss -tn | grep <proxy-ip>'  # established proxy connections
adb shell ip addr show tun0           # VPN interface
```

## Limits

- A free public proxy can disappear or inject a sponsor channel; it sees
  connection metadata.
- Only one VPN can be active on Android; another VPN app replaces this tunnel.
- 28/84 is the app's test result, not a guarantee for every site.
- Autostart works through the app's boot receiver, but a reboot was not
  observed in this session.
