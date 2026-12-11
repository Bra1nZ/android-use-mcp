# MCP client examples

Replace every `/absolute/path/...` value with your real path.

- `opencode.jsonc` — OpenCode `~/.config/opencode/opencode.json`.
- `claude-desktop.json` — Claude Desktop `claude_desktop_config.json`. The same
  shape works for Cursor's `.cursor/mcp.json`.

`ADB_PATH` is optional if `adb` is on `PATH`. `ANDROID_USE_STATE` is optional;
the default is `~/.cache/android-use/connection.json`.

Restart the client after editing its config, then ask it to call `android_status`
or `android_connect`.
