"""Tests for the UX harness (ux/README.md): its Node suite, the fleet MCP tools that put it in an agent's hands
(mcp_layer/ux_tools.py) on a stubbed process runner, and its wiring into tools/dash.

Run: python3 tools/console/test_ux_harness.py. The Node half needs `node` (it skips on a workstation without
one and fails in CI); the MCP half needs the `mcp` package, like test_mcp_layer.py.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
IN_CI = os.environ.get("CI") == "true"

try:
    from mcp_layer import ux_tools
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # the MCP SDK is the console's dependency, not the bare interpreter's
    ux_tools = None


class NodeSuite(unittest.TestCase):
    def test_the_harness_node_tests_pass(self):
        node = shutil.which("node")
        if not node:
            if IN_CI:
                self.fail("node is not on PATH in CI: the UX harness's suite cannot run")
            self.skipTest("no node on this PATH")
        done = subprocess.run([node, "--test", str(HERE / "ux" / "ux.test.mjs")], capture_output=True, text=True, timeout=300, check=False)
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-2000:])


def completed(stdout: str = "", code: int = 0, stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=[], returncode=code, stdout=stdout, stderr=stderr)


@unittest.skipIf(ux_tools is None, "the mcp package is not installed")
class Tools(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.env = {"HOME": self.home, "PATH": "/nonexistent", "FLEET_UX_NODE": "node"}

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def test_node_is_found_on_path_by_name_or_through_the_flatpak_host(self):
        self.assertEqual(ux_tools.node_argv({"FLEET_UX_NODE": "/opt/node/bin/node --no-warnings"}), ["/opt/node/bin/node", "--no-warnings"])
        bin_dir = Path(self.home) / "bin"
        bin_dir.mkdir()
        for name in ("flatpak-spawn",):
            p = bin_dir / name
            p.write_text("#!/bin/sh\n")
            p.chmod(0o755)
        argv = ux_tools.node_argv({"HOME": self.home, "PATH": str(bin_dir)}, flatpak=True)
        self.assertEqual(argv[:3], ["flatpak-spawn", "--host", "env"])
        self.assertIn(f"FLEET_UX_HOME={self.home}/.cache/fleet-ux", argv)
        self.assertEqual(argv[-1], "node")
        with self.assertRaises(ToolError):
            ux_tools.node_argv({"HOME": self.home, "PATH": str(bin_dir)}, flatpak=False)

    def test_the_harness_home_ignores_a_sandboxed_xdg_cache(self):
        # A Flatpak sandbox points XDG_CACHE_HOME inside itself; the audit on the host writes under HOME (2026-12-02).
        env = {"HOME": "/home/x", "XDG_CACHE_HOME": "/home/x/.var/app/editor/cache"}
        self.assertEqual(str(ux_tools.ux_home(env)), "/home/x/.cache/fleet-ux")
        self.assertEqual(str(ux_tools.ux_home({**env, "FLEET_UX_HOME": "/tmp/ux"})), "/tmp/ux")

    def test_the_contract_is_handed_to_the_audit_as_json(self):
        path = Path(ux_tools.contract_json(self.env))
        doc = json.loads(path.read_text())
        self.assertEqual(doc["schema"], "frontend-ux-contract/v1")
        self.assertTrue(any(n["id"] == "UX-NAV-01" for n in doc["norms"]))

    def test_audit_runs_the_walker_with_the_contract_and_returns_the_compact_report(self):
        report = {
            "schema": "ux-audit/v1", "base": "http://127.0.0.1:5173", "generated": "now", "viewport": {"name": "desktop"},
            "out": "/cache/audit/x", "counts": {"total": 2},
            "pages": [{"route": "/costs", "label": "Costs", "section": "Spend", "ms": 900,
                       "facts": {"h1": ["Costs"], "scroll": {"height": 2000, "viewport": 1000}, "controls": {"total": 974}}}],
            "findings": [{"id": "dense", "severity": "info", "category": "organization", "page": "/costs", "title": "974 controls", "detail": "x" * 900},
                         {"id": "overflow-x", "severity": "warn", "category": "ui", "page": "/", "title": "sideways"}],
            "evaluation": {"norms": [{"id": "UX-ORG-01", "status": "proposed", "verdict": "warn", "findings": 1}],
                           "stories": [{"id": "UX-STORY-03", "want": "the point first", "verdict": "warn"}]},
            "trend": {"since": "then", "new": ["dense@/costs"], "fixed": []},
        }
        seen = {}

        def run(argv, timeout):
            seen["argv"] = argv
            return completed("noise before\n" + json.dumps(report) + "\n")

        out = ux_tools.audit(routes="/costs, not-a-route,/config", severity="warn", env=self.env, run=run)
        argv = seen["argv"]
        self.assertEqual(argv[0], "node")
        self.assertTrue(argv[1].endswith("ux/audit.mjs"))
        self.assertEqual(argv[argv.index("--only") + 1], "/costs,/config")
        self.assertTrue(argv[argv.index("--contract") + 1].endswith("contract.json"))
        self.assertEqual([f["id"] for f in out["findings"]], ["overflow-x"])  # severity=warn keeps warn and worse
        self.assertEqual(out["pages"][0], {"route": "/costs", "label": "Costs", "section": "Spend", "ms": 900, "h1": "Costs",
                                           "screens": 2.0, "controls": 974, "error": None})
        self.assertEqual(out["norms"][0]["verdict"], "warn")
        self.assertEqual(out["trend"]["new"], ["dense@/costs"])
        self.assertEqual(out["report"], "/cache/audit/x")
        self.assertLessEqual(len(ux_tools.audit(env=self.env, run=run)["findings"][0]["detail"]), 300)

    def test_audit_refuses_a_remote_plain_http_base_and_explains_a_walker_that_did_not_run(self):
        with self.assertRaises(ToolError):
            ux_tools.audit(base="http://example.com", env=self.env, run=lambda a, t: completed())
        with self.assertRaisesRegex(ToolError, "dash ux serve"):
            ux_tools.audit(env=self.env, run=lambda a, t: completed(code=2, stderr="page.goto: net::ERR_CONNECTION_REFUSED ECONNREFUSED"))

    def test_a_base_is_judged_by_its_host_not_its_first_characters(self):
        # The AI review of #1069: a prefix test let a remote host that only reads as local through.
        for base in ("http://127.0.0.1.evil.test", "http://localhost.evil.test:8080", "http://localhost@evil.test/",
                     "http://127.0.0.1:5173@evil.test", "https://user@site.test", "http://127.0.0.1:port",
                     "http://example.com", "ftp://127.0.0.1", "https://"):
            self.assertIsNotNone(ux_tools.base_allowed(base), base)
            with self.assertRaises(ToolError, msg=base):
                ux_tools.audit(base=base, env=self.env, run=lambda a, t: self.fail(f"the walker ran for {a}"))
        for base in ("http://127.0.0.1:5173", "http://localhost:4001", "http://[::1]:5173", "https://bamr87.github.io/bamr87"):
            self.assertIsNone(ux_tools.base_allowed(base), base)

    def test_hmr_lists_the_modules_and_filters_them(self):
        modules = [{"file": "pages/Apps.tsx", "exports": ["inside"]}, {"file": "jobs/JobLog.tsx", "exports": ["useJobTail"]}]
        seen = {}

        def run(argv, timeout):
            seen["argv"] = argv
            return completed(json.dumps(modules))

        out = ux_tools.hmr(filter="pages/", env=self.env, run=run)
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["modules"][0]["file"], "pages/Apps.tsx")
        # The paths are arguments after the script, never part of its text.
        script = seen["argv"][seen["argv"].index("-e") + 1]
        self.assertNotIn("web/src", script)
        self.assertTrue(seen["argv"][-2].endswith("ux/hmr.mjs") and seen["argv"][-1].endswith("web/src"))

    def test_history_reads_the_runs_and_says_what_changed(self):
        home = ux_tools.ux_home(self.env)
        home.mkdir(parents=True)
        rows = [{"key": "k", "at": "1", "base": "http://a", "signatures": ["x@/a", "y@/b"], "counts": {"total": 2}},
                {"key": "k", "at": "2", "base": "http://a", "signatures": ["y@/b", "z@/c"], "counts": {"total": 2}}]
        (home / "history.jsonl").write_text("\n".join(json.dumps(r) for r in rows[:1]) + "\n{torn\n" + json.dumps(rows[1]) + "\n")
        out = ux_tools.history(env=self.env)
        self.assertEqual(out["total"], 2)
        self.assertEqual([r["at"] for r in out["runs"]], ["1", "2"])
        self.assertIsNone(out["runs"][0]["new"])
        self.assertEqual((out["runs"][1]["new"], out["runs"][1]["fixed"]), (["z@/c"], ["x@/a"]))
        self.assertEqual(ux_tools.history(base="http://b", env=self.env)["runs"], [])

    def test_dev_reports_hot_swaps_reloads_and_a_server_that_is_down(self):
        log = ux_tools.ux_home(self.env) / "dev" / "5999.log"
        log.parent.mkdir(parents=True)
        log.write_text("[vite] (client) hmr update /src/pages/Costs.tsx\n"
                       "[vite] (client) hmr invalidate /src/pages/RepoApp.tsx Could not Fast Refresh (\"KIND_TEXT\" export is incompatible)\n"
                       "[vite] (client) page reload src/main.tsx\n")
        out = ux_tools.dev(port=5999, env=self.env)
        self.assertFalse(out["up"])
        self.assertEqual([e["kind"] for e in out["events"]], ["hot-swap", "warning", "reload"])
        self.assertEqual(out["reloads"], 1)
        self.assertIn("page_attach", out["note"])

    def test_the_tools_register_read_only(self):
        tools = {}

        class Fake:
            def tool(self, annotations=None, **_):
                def deco(fn):
                    tools[fn.__name__] = annotations
                    return fn
                return deco

        ux_tools.register(Fake(), lambda fn: fn(), SimpleNamespace(READ="read-only"))
        self.assertEqual(tools, {"ux_audit": "read-only", "ux_hmr": "read-only", "ux_history": "read-only", "ux_dev": "read-only"})


class Wiring(unittest.TestCase):
    def test_dash_routes_ux_and_lists_it(self):
        dash = (ROOT / "tools" / "dash").read_text(encoding="utf-8")
        self.assertIn('    ux)      cmd_ux "$@" ;;', dash)
        self.assertIn('echo "dash ux: --port needs a number" >&2; return 2;', dash)
        self.assertNotIn("from '$TOOLS", dash, "a path is spliced into the hmr script")
        for sub in ("setup)", "serve)", "audit)", "walk)", "hmr)", "history)", "dev)", "eval)"):
            self.assertIn(f"    {sub}", dash.split("cmd_ux() {", 1)[1].split("\n}\n", 1)[0], sub)
        self.assertIn("dash ux [setup|serve|audit|walk|hmr|history|dev|eval]", dash)
        self.assertIn('walk)    ux_contract && FLEET_UX_HOME="$UX_HOME_DIR" node "$TOOLS/console/ux/walk.mjs"', dash)

    def test_the_server_registers_the_ux_tools(self):
        server = (HERE / "mcp_layer" / "server.py").read_text(encoding="utf-8")
        self.assertIn("ux_tools.register(mcp, call, SimpleNamespace(READ=READ))", server)

    def test_the_skill_names_the_tools_it_uses(self):
        skill = (ROOT / ".claude" / "skills" / "ux-evolve" / "SKILL.md").read_text(encoding="utf-8")
        for name in ("ux_audit", "ux_hmr", "ux_dev", "ux_history", "page_attach", "page_navigate", "page_highlight", "tools/dash ux serve"):
            self.assertIn(name, skill, name)


if __name__ == "__main__":
    unittest.main()
