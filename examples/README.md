# MCP client examples

Replace every `/absolute/path/...` value with your real path.

- `opencode.jsonc` — OpenCode `~/.config/opencode/opencode.json`.
- `claude-desktop.json` — Claude Desktop `claude_desktop_config.json`. The same
  shape works for Cursor's `.cursor/mcp.json`.
- `demo_client.py` — a compact stdio client with a readable transcript. Use it
  to check a device without an agent (and to record the README demo). It needs
  Python 3.11+ and an unlocked phone; no extra packages.

`ADB_PATH` is optional if `adb` is on `PATH`. `ANDROID_USE_STATE` is optional;
the default is `~/.cache/android-use/connection.json`.

Restart the client after editing its config, then ask it to call `android_status`
or `android_connect`.
