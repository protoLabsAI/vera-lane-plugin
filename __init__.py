"""vera-lane — switch Vera between her local and cloud model lanes, or report the live lane.

Lane bodies mirror ``LANES`` in protoLabsAI/qaEngineer/scripts/vera_lane.py — that file is the
source of truth; update this copy if it changes. Always send the WHOLE body: a half-edit
(model.name only, or the panel model without its endpoint) makes every structural pass fail.
"""

import asyncio
import json
import logging
import os
import urllib.error
import urllib.request

from langchain_core.tools import tool

log = logging.getLogger("protoagent.plugins.vera-lane")

LANES = {
    "local": {
        "model": {"name": "protolabs/smart", "provider": "openai", "reasoning_effort": ""},
        "pr_reviewer": {"model": "", "gateway_base_url": "", "gateway_api_key_env": ""},
    },
    "cloud": {
        "model": {"name": "claude-sonnet-5-5", "provider": "anthropic-oauth", "reasoning_effort": ""},
        "pr_reviewer": {
            "model": "claude-sonnet-5-5",
            "gateway_base_url": "http://127.0.0.1:7870/api/models/anthropic-oauth/v1",
            "gateway_api_key_env": "A2A_AUTH_TOKEN",
        },
    },
}


def _call(base, path, body=None, token=None, timeout=60):
    req = urllib.request.Request(
        base + path,
        method="GET" if body is None else "POST",
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        if body is None or e.code in (401, 403):
            raise  # failed read or bad token: unreachable, not an answer
        doc = json.loads(e.read() or b"null")
        if not isinstance(doc, dict):
            raise
        return {"ok": False, "error": f"HTTP {e.code}", **doc}


def _lane_of(cfg):
    for name, want in LANES.items():
        if all(str((cfg.get(s) or {}).get(k) or "") == str(v) for s, keys in want.items() for k, v in keys.items()):
            return name
    return "mixed"


def _read(base, token):
    doc = _call(base, "/api/config", token=token)
    cfg = doc.get("config") if isinstance(doc, dict) else None
    if not isinstance(cfg, dict) or not cfg:
        raise RuntimeError(f"GET /api/config returned no config: {str(doc)[:200]}")
    return cfg


def vera_lane_sync(lane: str, base: str, token: str) -> dict:
    """Returns {ok, lane, main, detail}. ok=True means the lane is live AND the model answered."""
    if lane not in ("status", *LANES):
        return {"ok": False, "lane": None, "main": None, "detail": f"unknown lane {lane!r}"}
    if not base or not token:
        return {"ok": False, "lane": None, "main": None, "detail": "no Vera URL/token (is the remote paired?)"}
    try:
        cfg = _read(base, token)
        if lane == "status":
            return {"ok": True, "lane": _lane_of(cfg), "main": cfg["model"].get("name"), "detail": "status"}
        if _lane_of(cfg) != lane:
            res = _call(base, "/api/config", {"config": LANES[lane]}, token)
            if not res.get("ok"):
                return {
                    "ok": False,
                    "lane": _lane_of(cfg),
                    "main": cfg["model"].get("name"),
                    "detail": f"config POST refused: {res}",
                }
            cfg = _read(base, token)
        probe = _call(base, "/api/config/test-model", {}, token, timeout=90)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "lane": None, "main": None, "detail": f"unreachable: {exc}"}
    live = _lane_of(cfg)
    if live != lane:
        return {
            "ok": False,
            "lane": live,
            "main": cfg["model"].get("name"),
            "detail": f"asked for {lane}, live config reads {live}",
        }
    if not probe.get("ok"):
        return {
            "ok": False,
            "lane": live,
            "main": cfg["model"].get("name"),
            "detail": f"lane set but model probe failed: {probe.get('error')}",
        }
    return {"ok": True, "lane": live, "main": cfg["model"].get("name"), "detail": "switched, probe ok"}


def _target(remote_id: str) -> tuple[str, str]:
    """Vera's base URL + bearer from this hub's paired remote record; VERA_TOKEN env as fallback."""
    rec = {}
    try:
        from graph.fleet import supervisor

        rec = supervisor.remote_for_slug(remote_id) or {}
    except Exception as exc:  # noqa: BLE001
        log.warning("[vera-lane] remote lookup failed: %s", exc)
    base = (rec.get("url") or "").rstrip("/")
    return base, rec.get("token") or os.environ.get("VERA_TOKEN", "")


def register(registry):
    remote_id = str((registry.config or {}).get("remote_id") or "vera-b8bb")

    @tool
    async def vera_lane(lane: str = "status") -> str:
        """Report or switch Vera's (the fleet QA reviewer's) model lane. lane: status | local | cloud.

        local = protolabs/smart on the homelab (her normal lane). cloud = Claude Sonnet 5.5 on the
        Claude subscription for the whole panel, through her own Claude endpoint.
        Use when the operator asks to move Vera to local or cloud, or the local lane is down.
        A review already running finishes on its lane; the next review uses the new one. No restart.
        The cloud lane burns the 7-day Claude quota fast (her full panel once used it in ~2 days):
        tell the operator when you leave her on cloud. 'mixed' status = a half-edited config; fix
        it by switching to the lane wanted. Returns JSON {ok, lane, main, detail}; ok=false means
        the switch is NOT verified — report the detail, don't assume it worked.
        """
        base, token = _target(remote_id)
        res = await asyncio.to_thread(vera_lane_sync, (lane or "status").strip().lower(), base, token)
        if lane != "status":
            log.info("[vera-lane] %s -> ok=%s lane=%s detail=%s", lane, res["ok"], res["lane"], res["detail"])
        return json.dumps(res)

    registry.register_tool(vera_lane)
