#!/usr/bin/env python3
"""The console showing another owner's instance (ADR 0011: FLEET_HOME).

The console fixes its instance when it starts, so each check runs a fresh
interpreter with FLEET_HOME pointing at a fixture instance — the bash-365
shape: an organization's `.github` repo holding its registry, its settings
overlay and its identity, and nothing of the framework.

Offline. Needs FastAPI for the HTTP half (it skips without it):
    python3 tools/console/test_console_instance.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent

FLEET = textwrap.dedent("""\
    hub:
      repo: acme/.github
      owners: [acme]
      default_branch: main
""")
PROJECTS = textwrap.dedent("""\
    - {name: site, slug: site, repo_url: https://github.com/acme/site, category: docs, status: active}
    - {name: runtime, slug: runtime, repo_url: https://github.com/acme/runtime, category: dev-tools, status: active}
    - {name: upstream, slug: upstream, repo_url: https://github.com/someone/upstream, category: dev-tools, status: active}
""")
PROFILE = "name: Acme Inc\nhandle: acme\nsite: {title: acme, url: https://acme.example}\n"

PROBE = textwrap.dedent("""\
    import json, sys
    sys.path.insert(0, %(here)r)
    import core, github_link, site_docs
    out = {"instance": not core.finstance.is_framework(core.INSTANCE), "data": str(core.DATA)}
    state = core.load_state()
    out["projects"] = sorted(p["name"] for p in state["registry"]["projects"])
    out["hub"] = core.load_settings()["hub"]["repo"]
    out["toolchain_kept"] = bool(core.load_settings().get("toolchain"))
    out["nodes_borrowed"] = "nodes" in core.load_settings()
    out["writable"] = sorted(github_link.fleet_repos())
    out["profile"] = site_docs.profile().get("name")
    out["ua"] = github_link.USER_AGENT
    try:
        core.build_argv(sorted(core.OPS)[0], {})
        out["refused"] = None
    except core.finstance.OtherInstance as exc:
        out["refused"] = str(exc)
    try:
        from fastapi.testclient import TestClient
        import app
        c = TestClient(app.app, base_url="http://127.0.0.1:4001")
        out["api_instance"] = c.get("/api/instance").json()
        out["api_title"] = app.app.title
        r = c.post("/api/jobs", json={"op": "keys-status", "params": {}})
        out["api_job"] = [r.status_code, r.json().get("detail", "")]
    except ImportError:
        out["api_instance"] = None
    print(json.dumps(out))
""")


def probe(env_home: str | None) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("FLEET_HOME", "DASH_CONSOLE_TOKEN")}
    if env_home:
        env["FLEET_HOME"] = env_home
    env["DASH_CONSOLE_JOBS"] = tempfile.mkdtemp(prefix="console-instance-jobs-")
    r = subprocess.run([sys.executable, "-c", PROBE % {"here": str(HERE)}], env=env, cwd=HERE,
                       capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        raise AssertionError(f"probe failed:\n{r.stderr[-3000:]}")
    return json.loads(r.stdout.strip().splitlines()[-1])


class InstanceConsoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        inst = Path(cls.tmp.name) / ".github"
        (inst / "_data").mkdir(parents=True)
        (inst / "_data" / "fleet.yml").write_text(FLEET)
        (inst / "_data" / "projects.yml").write_text(PROJECTS)
        (inst / "_data" / "profile.yml").write_text(PROFILE)
        cls.inst = inst
        cls.out = probe(str(inst))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_shows_only_the_instance_registry(self):
        self.assertTrue(self.out["instance"])
        self.assertEqual(self.out["projects"], ["runtime", "site", "upstream"])

    def test_settings_are_defaults_plus_the_overlay(self):
        self.assertEqual(self.out["hub"], "acme/.github")
        self.assertTrue(self.out["toolchain_kept"])
        self.assertFalse(self.out["nodes_borrowed"])

    def test_writes_reach_only_owned_repos(self):
        # the external row is listed but not writable; the instance repo itself is
        self.assertEqual(self.out["writable"], ["acme/.github", "acme/runtime", "acme/site"])

    def test_identity_is_the_instances(self):
        self.assertEqual(self.out["profile"], "Acme Inc")
        self.assertEqual(self.out["ua"], "acme-harness-console")

    def test_operations_that_would_act_on_this_checkout_are_refused(self):
        self.assertIn("ADR 0011 P2", self.out["refused"] or "")

    def test_http_surface(self):
        if self.out.get("api_instance") is None:
            self.skipTest("FastAPI not installed")
        self.assertEqual(self.out["api_title"], "acme Harness Console")
        self.assertEqual(self.out["api_instance"]["identity"]["owners"], ["acme"])
        self.assertEqual(self.out["api_job"][0], 403)


class ThisCheckoutTests(unittest.TestCase):
    """Without FLEET_HOME nothing changes: the bamr87 console, its whole fleet, its operations."""

    def test_unchanged(self):
        out = probe(None)
        self.assertFalse(out["instance"])
        self.assertGreater(len(out["projects"]), 20)
        self.assertEqual(out["hub"], "bamr87/bamr87")
        self.assertIn("bamr87/bamr87", out["writable"])
        self.assertNotIn("bash-365/bash-365.com", out["writable"])   # single-owner rule kept (#1007's notes)
        self.assertIsNone(out["refused"])
        if out.get("api_instance") is not None:
            self.assertEqual(out["api_title"], "bamr87 Harness Console")


if __name__ == "__main__":
    unittest.main()
