import asyncio
import json
import sys
import types
from pathlib import Path

import yaml
from _plugin_testkit import FakeRegistry
from conftest import TOKEN

ROOT = Path(__file__).resolve().parent.parent


def run(plugin, vera, lane, token=TOKEN):
    return plugin.vera_lane_sync(lane, vera.base, token)


# ── lane detection ──────────────────────────────────────────────────────────


def test_lane_of_matches_full_bodies_and_flags_half_edits(plugin):
    for name, body in plugin.LANES.items():
        assert plugin._lane_of(json.loads(json.dumps(body))) == name
    half = json.loads(json.dumps(plugin.LANES["local"]))
    half["model"]["name"] = "claude-sonnet-5-5"  # model.name only: the half-edit
    assert plugin._lane_of(half) == "mixed"


def test_lane_of_treats_missing_or_blank_section_as_empty(plugin):
    # Vera's GET can render an unset section as "" — local's pr_reviewer.model is "".
    cfg = {"model": dict(plugin.LANES["local"]["model"]), "pr_reviewer": ""}
    assert plugin._lane_of(cfg) == "local"


def test_panel_model_and_endpoint_always_move_together(plugin):
    """The Claude endpoint serves Claude ids only, and exists only on the cloud lane."""
    local, cloud = (plugin.LANES[k]["pr_reviewer"] for k in ("local", "cloud"))
    assert local.keys() == cloud.keys() == {"model", "gateway_base_url", "gateway_api_key_env"}
    assert not any(local.values())
    assert cloud["model"].startswith("claude-") and "anthropic-oauth" in cloud["gateway_base_url"]
    stale = {**json.loads(json.dumps(plugin.LANES["local"])), "pr_reviewer": {**cloud, "model": ""}}
    assert plugin._lane_of(stale) == "mixed"


# ── status ──────────────────────────────────────────────────────────────────


def test_status_reads_without_writing(plugin, vera):
    res = run(plugin, vera, "status")
    assert res == {"ok": True, "lane": "local", "main": "protolabs/smart", "detail": "status"}
    assert vera.posts == []


def test_status_reports_mixed(plugin, vera):
    vera.config["model"]["name"] = "claude-sonnet-5-5"
    assert run(plugin, vera, "status")["lane"] == "mixed"


# ── switching ───────────────────────────────────────────────────────────────


def test_switch_to_cloud_sends_the_whole_body_and_probes(plugin, vera):
    res = run(plugin, vera, "cloud")
    assert res == {"ok": True, "lane": "cloud", "main": "claude-sonnet-5-5", "detail": "switched, probe ok"}
    assert vera.posts == [{"config": plugin.LANES["cloud"]}]
    assert vera.config["pr_reviewer"]["model"] == "claude-sonnet-5-5"
    assert vera.config["model"]["temperature"] == 0.2  # untouched keys survive


def test_round_trip_back_to_local(plugin, vera):
    assert run(plugin, vera, "cloud")["ok"]
    res = run(plugin, vera, "local")
    assert res["ok"] and res["lane"] == "local"
    assert vera.posts[-1] == {"config": plugin.LANES["local"]}


def test_already_on_lane_skips_the_write_but_still_probes(plugin, vera):
    vera.probe = {"ok": False, "error": "gateway down"}
    res = run(plugin, vera, "local")
    assert vera.posts == []
    assert not res["ok"] and "probe failed: gateway down" in res["detail"]


def test_mixed_is_repaired_by_switching(plugin, vera):
    vera.config["model"]["name"] = "claude-sonnet-5-5"
    res = run(plugin, vera, "local")
    assert res["ok"] and res["lane"] == "local"


# ── failure cases: never report an unverified switch as done ────────────────


def test_refused_post_is_not_ok(plugin, vera):
    vera.refuse_post = 422
    res = run(plugin, vera, "cloud")
    assert not res["ok"] and res["lane"] == "local" and "config POST refused" in res["detail"]


def test_post_accepted_but_not_applied_is_not_ok(plugin, vera):
    vera.ignore_post = True
    res = run(plugin, vera, "cloud")
    assert not res["ok"] and res["detail"] == "asked for cloud, live config reads local"


def test_empty_config_read_is_unverified(plugin, vera):
    vera.read_body = {"config": {}}
    res = run(plugin, vera, "status")
    assert not res["ok"] and "returned no config" in res["detail"]


def test_bad_token_is_unreachable_not_an_answer(plugin, vera):
    res = run(plugin, vera, "cloud", token="wrong")
    assert not res["ok"] and res["detail"].startswith("unreachable:") and "401" in res["detail"]
    assert vera.posts == []


def test_unknown_lane_and_missing_credentials(plugin, vera):
    assert run(plugin, vera, "fast")["detail"] == "unknown lane 'fast'"
    assert run(plugin, vera, "status", token="")["detail"].startswith("no Vera URL/token")


# ── registration + credential resolution ────────────────────────────────────


def _install_supervisor(monkeypatch, records):
    sup = types.ModuleType("graph.fleet.supervisor")
    sup.remote_for_slug = lambda slug: records.get(slug)
    fleet = types.ModuleType("graph.fleet")
    fleet.supervisor = sup
    monkeypatch.setitem(sys.modules, "graph.fleet", fleet)
    monkeypatch.setitem(sys.modules, "graph.fleet.supervisor", sup)


def test_register_adds_one_described_tool(plugin):
    reg = FakeRegistry(plugin_id="vera-lane")
    plugin.register(reg)
    assert [t.name for t in reg.tools] == ["vera_lane"]
    assert "status | local | cloud" in reg.tools[0].description


def test_tool_uses_the_paired_remote_record(plugin, vera, monkeypatch):
    _install_supervisor(monkeypatch, {"vera-x": {"url": vera.base + "/", "token": TOKEN}})
    monkeypatch.delenv("VERA_TOKEN", raising=False)
    reg = FakeRegistry({"remote_id": "vera-x"}, plugin_id="vera-lane")
    plugin.register(reg)
    out = json.loads(asyncio.run(reg.tools[0].ainvoke({"lane": "cloud"})))
    assert out["ok"] and out["lane"] == "cloud"


def test_tool_without_a_paired_remote_fails_closed(plugin, monkeypatch):
    _install_supervisor(monkeypatch, {})
    monkeypatch.setenv("VERA_TOKEN", TOKEN)
    reg = FakeRegistry(plugin_id="vera-lane")
    plugin.register(reg)
    out = json.loads(asyncio.run(reg.tools[0].ainvoke({"lane": "status"})))
    assert not out["ok"] and out["detail"].startswith("no Vera URL/token")


# ── packaging ───────────────────────────────────────────────────────────────


def test_manifest_and_pyproject_versions_match():
    manifest = yaml.safe_load((ROOT / "protoagent.plugin.yaml").read_text())
    pyproject = (ROOT / "pyproject.toml").read_text()
    assert f'version = "{manifest["version"]}"' in pyproject
    assert manifest["id"] == "vera-lane" and manifest["enabled"] is False
