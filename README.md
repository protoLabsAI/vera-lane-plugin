# vera-lane

A protoAgent plugin with one agent tool, **`vera_lane`**, that reports or switches Vera's
model lane. Vera is the fleet's QA reviewer. The switch is live over her operator API and
takes about a second, with no restart.

| lane | main model | gateway-only panel parts (structural engine, base verifier) |
|---|---|---|
| `local` (normal) | `protolabs/smart` on the homelab replicas | local |
| `cloud` | `claude-sonnet-5-5` on the Claude subscription | DeepSeek (`protolabs/cloud`) |

`vera_lane(lane="status" | "local" | "cloud")` returns JSON `{ok, lane, main, detail}`.
`ok: true` means the live config reads the lane you asked for **and** the model answered
`POST /api/config/test-model`. Anything else is reported as unverified, never assumed.
A `status` of `mixed` means someone half-edited her config. Switching to a lane repairs it.

## Credentials

None are stored here. The tool reads Vera's base URL and bearer from the hub's **paired
remote record** (`remotes.json`, the same one the hub's `/agents/<id>/…` proxy uses), looked
up by `remote_id` (default `vera-b8bb`). If no paired record exists, it falls back to the
`VERA_TOKEN` env var, and without a URL it refuses. The token is never logged or returned.

## Install

```
protoagent plugin install https://github.com/protoLabsAI/vera-lane-plugin
```

Then enable it in Settings ▸ Plugins (it ships disabled). If the hub pairs Vera under a
different id, set `vera_lane.remote_id`.

## Things to know

- A review that is **already running** finishes on its lane. The next review uses the new one.
- Two finder lanes (correctness, removed-behavior) run on Claude Sonnet in **both** modes. The
  error fallback is DeepSeek in both modes.
- The cloud lane burns the 7-day Claude quota fast: her full panel once used it in about 2
  days. When the quota runs out she falls back to DeepSeek at lower quality. Don't leave her
  on cloud without saying so.
- A fresh or rebuilt Vera boots on `local`. The lane is live state, not config-as-code.
- **The source of truth for the lane bodies is `LANES` in `protoLabsAI/qaEngineer/scripts/vera_lane.py`.**
  If that changes, update `LANES` in `__init__.py` too.

## Develop

```
make dev && make gate     # ruff + host-free pytest (a real local HTTP stand-in for Vera)
```

Release: bump `version` in `protoagent.plugin.yaml` and `pyproject.toml`, then land the
squash subject `chore: release vX.Y.Z`, or run `gh workflow run Release`.
