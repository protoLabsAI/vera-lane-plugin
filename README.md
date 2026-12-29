# vera-lane

A protoAgent plugin with one agent tool, **`vera_lane`**, that reports or switches the model
lane of a QA reviewer agent (called Vera in the tool and settings names). The switch is live over
the reviewer's operator API and needs no restart.

| lane | main model | gateway-only panel parts (structural engine, base verifier) |
|---|---|---|
| `local` (normal) | `protolabs/smart` | local |
| `cloud` | `claude-sonnet-5-5` on a Claude subscription | `claude-sonnet-5-5` through the reviewer's own Claude endpoint |

The model names are fixed in `LANES` in `__init__.py`. Edit them to match your gateway.

`vera_lane(lane="status" | "local" | "cloud")` returns JSON `{ok, lane, main, detail}`.
For a switch, `ok: true` means the live config reads the lane you asked for **and** the model
answered `POST /api/config/test-model`. `status` only reads the config. A `status` of `mixed`
means the config was half-edited. Switching to a lane repairs it.

## Credentials

None are stored here. The tool reads the reviewer's base URL and bearer token from this host's
**paired remote record** (`remotes.json`), looked up by `remote_id` (default `vera-b8bb`).
**A paired record is required**: without it there is no URL, and the tool refuses. `VERA_TOKEN`
is used only when the record has a URL but no token. The token is never logged or returned.

## Install

Needs protoAgent 0.250.0 or newer. Run from your protoAgent checkout, or use
**Settings → Plugins** in the console:

```sh
python -m server plugin install https://github.com/protoLabsAI/vera-lane-plugin
```

Then enable it in Settings → Plugins (it ships disabled). Pair the reviewer as a remote fleet
member, and set `vera_lane.remote_id` to its id.

## Things to know

- A review that is **already running** finishes on its lane. The next review uses the new one.
- Two finder lanes (correctness, removed-behavior) run on Claude Sonnet in **both** modes. The
  error fallback is DeepSeek in both modes.
- The cloud lane uses up a 7-day Claude quota fast: a full panel once used it in about 2 days.
  When the quota runs out, reviews fall back to DeepSeek at lower quality. Don't leave it on
  cloud without saying so.
- A fresh or rebuilt reviewer boots on `local`. The lane is live state, not config-as-code.
- **The source of truth for the lane bodies is `LANES` in
  [`qaEngineer/scripts/vera_lane.py`](https://github.com/protoLabsAI/qaEngineer/blob/main/scripts/vera_lane.py).**
  If that changes, update `LANES` in `__init__.py` too.

## Develop

```
make dev && make gate     # ruff + host-free pytest (a real local HTTP stand-in for Vera)
```

Release: bump `version` in `protoagent.plugin.yaml` and `pyproject.toml`, then land the
squash subject `chore: release vX.Y.Z`, or run `gh workflow run Release`.
