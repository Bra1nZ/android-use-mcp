# Contributing

Thanks for taking a look. This project is small on purpose: standard library
only, no build step, one process.

## Development setup

```sh
git clone https://github.com/Bra1nZ/android-use-mcp.git
cd android-use-mcp
python3 --version    # 3.11+

PYTHONPATH=. python3 -m unittest discover -s tests -v
```

No virtualenv is required. If you add a dependency, explain why it cannot be
done with the standard library.

## Device tests

Unit tests do not need a phone. The live checks do:

```sh
adb devices -l
python3 tests/smoke_mcp.py
```

Please run them before a pull request that touches `adb.py`, `connection.py`,
`ui.py`, or `server.py`, and paste the output in the PR. If you cannot test on a
device, say so; that is fine, but the claim is then marked as unverified.

## What a good change looks like

- **Failure has a message.** Errors should name the recovery step (observe
  again, choose a unique target, reconnect).
- **Negative tests.** A rule is covered when a test shows that violating it
  fails: stale ref, ambiguous text, disabled element, non-ASCII input, wrong
  phone on the network.
- **Evidence, not adjectives.** If you change behavior, update the claim ledger
  in `docs/evidence.md` with the check you ran.
- **Small surface.** Do not add an arbitrary shell tool. Validate package and
  activity names before they reach ADB.
- **ASCII in code and docs.** Non-ASCII is fine in test fixtures where the
  point is Unicode rejection.

## Style

- Python 3.11+, type hints, `from __future__ import annotations`.
- Keep modules focused; `server.py` is the only place that knows MCP.
- No prints on stdout in the server; stdout is the protocol. Use `ANDROID_USE_DEBUG`
  for stderr diagnostics.
- Prefer explicit dict shapes over classes for tool responses; document them in
  `docs/tools.md`.

## Privacy

Do not commit:

- real device serials, LAN addresses, account names, or chat content;
- proxy credentials, tokens, or APKs;
- screenshots that show personal data.

Use `192.168.1.x` in examples and sanitize logs before pasting them.

## Pull request checklist

- [ ] Unit tests pass.
- [ ] Live smoke test run, or a note that no device was available.
- [ ] Docs updated (README, `docs/tools.md`, claim ledger as needed).
- [ ] No secrets or personal data.
- [ ] The change keeps the MCP surface small and explicit.
