#!/usr/bin/env python3
"""The fleet-langchain kit held to the hub: stdlib + PyYAML, no LangChain, run by python-tests.yml.

  - fleet_models.json equals _data/fleet.yml `ai_models` (allowed ids, local tag, digest, endpoint, caps);
  - the package names no model id in its code (ADR 0019: the vendor and the model are data);
  - pyproject.toml carries floors only (docs/DEPENDENCIES.md) and the same version as VERSION and the code;
  - the contract's pure functions: allowed models, CLAUDE_AUTH_ORDER and the API-key scrub, the session's
    isolation and caps, the digest pin, outcomes, run records in the ledger's field names, the kill switch.

    python3 templates/langchain/test_langchain_kit.py                 # run
    python3 templates/langchain/test_langchain_kit.py --write-models  # regenerate fleet_models.json
"""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

import yaml

KIT = Path(__file__).resolve().parent
HUB = KIT.parents[1]
sys.path.insert(0, str(KIT))   # a test file may change sys.path (tools/test_architecture.py)

from fleet_langchain import contract  # noqa: E402

LEDGER_FIELDS = ("timestamp", "machine", "source", "call_site", "origin", "session_id", "model", "models", "usage",
                 "total_cost_usd", "cost_source", "cap_usd", "outcome", "auth_method", "duration_s")


def expected_models() -> dict:
    ai = yaml.safe_load((HUB / "_data" / "fleet.yml").read_text(encoding="utf-8"))["ai_models"]
    return {
        "schema": "fleet-models/v1",
        "source": ("bamr87/bamr87 _data/fleet.yml ai_models (constitution § 13.3, § 30.3); regenerate with: "
                   "python3 templates/langchain/test_langchain_kit.py --write-models"),
        "allowed": {k: list(v) for k, v in ai["allowed"].items()},
        "local": {name: {k: m[k] for k in ("tag", "digest", "endpoint", "context", "output")}
                  for name, m in ai["local"].items()},
    }


def render_models() -> str:
    return json.dumps(expected_models(), indent=2, ensure_ascii=False) + "\n"


def S(**overrides):
    return contract.settings({}, **overrides)


class Snapshot(unittest.TestCase):
    def test_models_snapshot_equals_fleet_yml(self):
        current = (KIT / "fleet_langchain" / "fleet_models.json").read_text(encoding="utf-8")
        self.assertEqual(current, render_models(),
                         "fleet_models.json drifted from _data/fleet.yml ai_models: run "
                         "python3 templates/langchain/test_langchain_kit.py --write-models")

    def test_code_names_no_model(self):
        ids = [m for ids in expected_models()["allowed"].values() for m in ids]
        pattern = re.compile(r"claude-(opus|sonnet|haiku)-[0-9]|" + "|".join(re.escape(m) for m in ids))
        for path in sorted((KIT / "fleet_langchain").glob("*.py")):
            hit = pattern.search(path.read_text(encoding="utf-8"))
            self.assertIsNone(hit, f"{path.name} names {hit and hit.group(0)!r}: model ids belong in "
                                   "fleet_models.json, read from _data/fleet.yml (ADR 0019)")

    def test_versions_agree(self):
        version = re.search(r"^version: (\S+)", (KIT / "VERSION").read_text(), re.M).group(1)
        pyproject = re.search(r'^version = "([^"]+)"', (KIT / "pyproject.toml").read_text(), re.M).group(1)
        self.assertEqual({version, pyproject, contract.KIT_VERSION}, {version})

    def test_dependencies_are_floors(self):
        text = (KIT / "pyproject.toml").read_text()
        specs = re.findall(r'"([A-Za-z0-9_.\-\[\]]+)([<>=~!^][^"]*)?"', text.split("[project.urls]")[0])
        for name, spec in specs:
            if spec:
                self.assertRegex(spec, r"^>=[0-9.]+$", f"{name}{spec}: floors only (docs/DEPENDENCIES.md)")


class Settings(unittest.TestCase):
    def test_model_must_be_allowed(self):
        self.assertEqual(S(model="anthropic/claude-haiku-5-5").model, "claude-haiku-5-5")
        with self.assertRaises(contract.ContractError):
            S(model="claude-3-5-sonnet-latest")

    def test_defaults_and_env(self):
        s = contract.settings({"FLEET_LLM_CHAIN": "local", "FLEET_LLM_MAX_BUDGET_USD": "0.25"})
        self.assertEqual(s.chain, ("local",))
        self.assertEqual(s.max_budget_usd, 0.25)
        self.assertEqual(s.auth_order, ("oauth",))
        self.assertEqual(s.local_model, expected_models()["allowed"]["local"][0])
        self.assertEqual(S().chain, contract.DEFAULT_CHAIN)

    def test_bad_values_are_refused(self):
        for bad in ({"chain": "gpt"}, {"auth_order": "password"}, {"max_budget_usd": 0}, {"max_turns": 0}):
            with self.assertRaises(contract.ContractError, msg=bad):
                S(**bad)

    def test_kill_switch(self):
        self.assertFalse(contract.settings({"FLEET_LLM_ENABLED": "false"}).enabled)
        self.assertTrue(contract.settings({"FLEET_LLM_ENABLED": "true"}).enabled)
        with self.assertRaises(contract.LLMDisabled):
            contract.check_enabled(contract.settings({"FLEET_LLM_ENABLED": "FALSE"}))

    def test_hub_passes_its_live_block(self):
        s = contract.settings({}, ai_models={"allowed": {"anthropic": ["x-1"], "local": []}, "local": {}}, model="x-1")
        self.assertEqual(s.model, "x-1")


class Auth(unittest.TestCase):
    def test_oauth_blanks_every_api_key(self):
        env, auth = contract.claude_env(S(max_tokens=10), {"ANTHROPIC_API_KEY": "sk-x"})
        self.assertEqual(auth, "oauth")
        self.assertEqual(env["ANTHROPIC_API_KEY"], "")
        self.assertEqual(env["ANTHROPIC_AUTH_TOKEN"], "")
        self.assertEqual(env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"], "10")

    def test_api_key_first_keeps_the_key(self):
        env, auth = contract.claude_env(S(auth_order="api_key,oauth"), {"ANTHROPIC_API_KEY": "sk-x"})
        self.assertEqual(auth, "api_key")
        self.assertNotIn("ANTHROPIC_API_KEY", env)

    def test_api_key_only_without_a_key_is_refused(self):
        with self.assertRaises(contract.ContractError):
            contract.claude_env(S(auth_order="api_key"), {})

    def test_session_is_tool_less_and_capped(self):
        opts = contract.claude_options(S(max_budget_usd=0.2, max_turns=1), "claude-haiku-5-5", "sys", {"A": "1"})
        self.assertEqual((opts["tools"], opts["setting_sources"], opts["mcp_servers"], opts["strict_mcp_config"]),
                         ([], [], {}, True))
        self.assertEqual((opts["max_budget_usd"], opts["max_turns"], opts["env"]), (0.2, 1, {"A": "1"}))


class Local(unittest.TestCase):
    def setUp(self):
        self.m = contract.local_model(S().local_model, S().models)

    def tags(self, digest):
        return lambda url, timeout: {"models": [{"name": self.m.tag, "digest": digest}]}

    def test_pinned_digest_serves(self):
        ok, why = contract.local_status(self.m, "http://ollama:11434", fetch=self.tags(self.m.digest.split(":")[1]))
        self.assertTrue(ok, why)

    def test_other_digest_is_refused(self):
        ok, why = contract.local_status(self.m, "http://ollama:11434", fetch=self.tags("deadbeef"))
        self.assertFalse(ok)
        self.assertIn("not the pinned", why)

    def test_unreachable_and_missing(self):
        def down(url, timeout):
            raise OSError("refused")
        self.assertIn("no Ollama", contract.local_status(self.m, "http://ollama:11434", fetch=down)[1])
        self.assertIn("not served", contract.local_status(self.m, "http://ollama:11434", fetch=lambda u, t: {"models": []})[1])

    def test_only_node_local_urls(self):
        for url in ("http://127.0.0.1:11434", "http://ollama:11434", "http://host.docker.internal:11434"):
            self.assertTrue(contract.node_local(url), url)
        for url in ("http://192.168.1.20:11434", "http://ollama.example.com", "ftp://127.0.0.1"):
            self.assertFalse(contract.node_local(url), url)
        sent = []
        ok, why = contract.local_status(self.m, "http://10.0.0.5:11434", fetch=lambda u, t: sent.append(u))
        self.assertFalse(ok)
        self.assertEqual(sent, [], "nothing is sent to a URL off the node")

    def test_container_url_comes_from_ollama_url(self):
        self.assertEqual(contract.settings({"OLLAMA_URL": "http://ollama:11434"}).ollama_url, "http://ollama:11434")
        self.assertEqual(contract.settings({"OLLAMA_URL": "http://ollama:11434",
                                            "FLEET_OLLAMA_URL": "http://127.0.0.1:11434"}).ollama_url,
                         "http://127.0.0.1:11434")

    def test_capabilities(self):
        shown = lambda url, body, timeout: {"capabilities": ["completion", "tools", "vision"]}
        self.assertIn("vision", contract.local_capabilities(self.m, "http://ollama:11434", post=shown))
        self.assertIsNone(contract.local_capabilities(self.m, "http://ollama:11434", post=lambda u, b, t: {}))
        self.assertIsNone(contract.local_capabilities(self.m, "http://10.1.2.3:11434", post=shown))

    def test_unlisted_local_model_is_refused(self):
        with self.assertRaises(contract.ContractError):
            contract.local_model("llama-anything", S().models)


class Plan(unittest.TestCase):
    up = contract.Probes(claude=lambda: (True, "cli"), api=lambda: (True, "api"), local=lambda m, url: (True, "ok"))

    def test_claude_needs_a_named_model(self):
        tiers = contract.plan(S(chain="claude_code"), {}, self.up)
        self.assertFalse(tiers[0].available)
        self.assertIn("FLEET_LLM_MODEL", tiers[0].reason)

    def test_api_tier_is_off_under_oauth(self):
        tiers = contract.plan(S(model="claude-haiku-5-5", chain="api"), {"ANTHROPIC_API_KEY": "k"}, self.up)
        self.assertFalse(tiers[0].available)

    def test_order_is_kept(self):
        tiers = contract.plan(S(model="claude-haiku-5-5"), {}, self.up)
        self.assertEqual([t.name for t in tiers], list(contract.DEFAULT_CHAIN))
        self.assertEqual(tiers[0].auth, "oauth")


class Records(unittest.TestCase):
    def test_record_has_the_ledger_fields_and_no_text(self):
        r = contract.run_record(S(), tier="claude_code", model="claude-haiku-5-5", outcome="ok", cost_usd=0.01,
                                cost_source="reported", usage={"input_tokens": 3, "output_tokens": 2}, started=0.0)
        for key in LEDGER_FIELDS:
            self.assertIn(key, r)
        self.assertEqual(r["cost_label"], "API-equivalent (estimate)")
        self.assertEqual(r["usage"]["input"], 3)

    def test_local_is_zero_metered_and_capless(self):
        r = contract.run_record(S(), tier="local", model="m", outcome="ok", cost_usd=0.0, cost_source="local")
        self.assertEqual((r["total_cost_usd"], r["cap_usd"], r["cost_source"]), (0.0, 0.0, "local"))

    def test_unknown_words_are_refused(self):
        with self.assertRaises(ValueError):
            contract.run_record(S(), tier="local", model="m", outcome="fine", cost_usd=0, cost_source="local")

    def test_outcomes(self):
        self.assertEqual(contract.outcome_of("success", False), "ok")
        self.assertEqual(contract.outcome_of("error_max_budget_usd", True), "budget_hit")
        self.assertEqual(contract.outcome_of("error_max_turns", True), "max_turns")
        self.assertEqual(contract.outcome_of("error_during_execution", True, 429), "usage_limit")
        self.assertEqual(contract.outcome_of("error_during_execution", True, 401), "credential_rejected")

    def test_fold(self):
        self.assertEqual(contract.fold_messages([("system", "s"), ("human", "q")]), ("s", "q"))
        self.assertEqual(contract.fold_messages([("human", "a"), ("ai", "b"), ("human", "c")]),
                         (None, "User: a\n\nAssistant: b\n\nUser: c"))


if __name__ == "__main__":
    if "--write-models" in sys.argv:
        (KIT / "fleet_langchain" / "fleet_models.json").write_text(render_models(), encoding="utf-8")
        print("wrote templates/langchain/fleet_langchain/fleet_models.json")
        raise SystemExit(0)
    unittest.main()
