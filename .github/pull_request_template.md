## What

<!-- One paragraph: the behavior change and why. -->

## Evidence

<!-- Commands you ran and their result. If you had no device, say so. -->

- [ ] Unit tests: `PYTHONPATH=. python3 -m unittest discover -s tests -v`
- [ ] Live smoke test: `python3 tests/smoke_mcp.py`
- [ ] No device available; behavior is unverified on hardware

## Checklist

- [ ] Errors name the recovery step.
- [ ] A negative test covers a violation of the rule (if applicable).
- [ ] Docs updated, including `docs/evidence.md` for behavior changes.
- [ ] No secrets, serials, LAN addresses, or personal data.
- [ ] The MCP surface stays small; no arbitrary shell tool.
