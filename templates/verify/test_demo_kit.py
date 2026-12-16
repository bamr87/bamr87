#!/usr/bin/env python3
"""The verify kit's sandbox and demo (0.4.0): the modules, the hub's rendered copies, and the console adopter.

Runs with the standard library (+ PyYAML) and Node: `python3 templates/verify/test_demo_kit.py`.
Without Node it skips locally and fails in CI (the tests_ux_harness convention). The end-to-end sandbox
case also needs the hub's browser toolchain (test/verify/node_modules) and a Chromium; it skips without.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import yaml

HUB = Path(__file__).resolve().parents[2]
KIT = HUB / "templates" / "verify"
DEMO = KIT / "demo"
HUB_VERIFY = HUB / "test" / "verify"
CONSOLE = HUB_VERIFY / "console"
NODE = shutil.which("node")
IN_CI = os.environ.get("CI") == "true"
SEEDED = ["director.mjs", "recorder.mjs", "music.mjs", "media.mjs", "stage.html", "README.md"]


def kit_version() -> str:
    m = re.search(r"^version:\s*(\S+)", (KIT / "VERSION").read_text(encoding="utf-8"), re.M)
    assert m, "templates/verify/VERSION has no version:"
    return m.group(1)


def node(script: str, cwd: Path = DEMO, timeout: int = 120) -> str:
    r = subprocess.run([NODE, "--input-type=module", "-e", script], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise AssertionError(f"node failed: {r.stderr.strip()[-800:]}")
    return r.stdout


def needs_node(test):
    def wrapper(self):
        if not NODE:
            if IN_CI:
                self.fail("node is required in CI")
            self.skipTest("node not installed")
        return test(self)
    wrapper.__name__ = test.__name__
    wrapper.__doc__ = test.__doc__
    return wrapper


class KitFiles(unittest.TestCase):
    def test_version_lists_every_demo_module(self):
        text = (KIT / "VERSION").read_text(encoding="utf-8")
        for name in SEEDED:
            self.assertTrue((DEMO / name).is_file(), name)
            self.assertIn(name, text.split("files:", 1)[1].split("\n", 1)[0], f"VERSION files: misses demo/{name}")

    def test_fanout_seeds_every_demo_module(self):
        fanout = (HUB / "tools" / "fanout.sh").read_text(encoding="utf-8")
        m = re.search(r"for demo_file in ([^;]+); do", fanout)
        self.assertIsNotNone(m, "seed_verify seeds verify/demo/*")
        self.assertEqual(m.group(1).split(), SEEDED)

    def test_hub_copies_are_renders_of_the_kit(self):
        """test/verify/ is a machine seed: the runner rendered at the kit's version, the demo modules verbatim."""
        rendered = (KIT / "runner.mjs").read_text(encoding="utf-8").replace("__KIT_VERSION__", kit_version())
        self.assertEqual((HUB_VERIFY / "runner.mjs").read_text(encoding="utf-8"), rendered, "re-render test/verify/runner.mjs")
        for name in SEEDED:
            if name == "README.md":
                continue
            self.assertEqual((HUB_VERIFY / "demo" / name).read_bytes(), (DEMO / name).read_bytes(), f"copy templates/verify/demo/{name} to test/verify/demo/")

    def test_outgoing_runner_is_archived(self):
        self.assertTrue((KIT / "archive" / "runner-0.3.1.mjs").is_file())
        self.assertIn("__KIT_VERSION__", (KIT / "archive" / "runner-0.3.1.mjs").read_text(encoding="utf-8"))

    def test_demo_modules_carry_no_version_stamp(self):
        """An unchanged module must stay byte-identical across kit versions (fanout's upgrade rule)."""
        for name in SEEDED:
            self.assertNotIn("__KIT_VERSION__", (DEMO / name).read_text(encoding="utf-8"), name)

    def test_stage_exposes_what_the_director_calls(self):
        stage = (DEMO / "stage.html").read_text(encoding="utf-8")
        director = (DEMO / "director.mjs").read_text(encoding="utf-8")
        for fn in sorted(set(re.findall(r"S\('([a-zA-Z]+)'", director))):
            self.assertTrue(re.search(rf"\n  (async )?{fn}\(", stage), f"stage.html has no window.stage.{fn}")
        for el in ("#app", "#caption", "#card", "#lower", "#cursor", "#term"):
            self.assertIn(f'id="{el[1:]}"', stage)


class KitModules(unittest.TestCase):
    @needs_node
    def test_every_module_parses(self):
        for f in [KIT / "runner.mjs", *sorted(DEMO.glob("*.mjs"))]:
            r = subprocess.run([NODE, "--check", str(f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{f.name}: {r.stderr}")

    @needs_node
    def test_score_is_deterministic_and_well_formed(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = node(f"""import {{ renderScore }} from './music.mjs';
const plan = {{ seconds: 24, downbeat: 2.2, peak: 14, outro: 19 }};
renderScore(plan, '{tmp}/a.wav'); renderScore(plan, '{tmp}/b.wav');
console.log('ok');""")
            self.assertIn("ok", out)
            a, b = Path(tmp, "a.wav").read_bytes(), Path(tmp, "b.wav").read_bytes()
            self.assertEqual(a, b, "the same plan renders the same audio")
            self.assertEqual(a[:4], b"RIFF"); self.assertEqual(a[8:12], b"WAVE")
            fmt, channels, rate = struct.unpack("<HHI", a[20:28])
            self.assertEqual((fmt, channels, rate), (3, 2, 48000), "32-bit float stereo at 48 kHz")
            samples = struct.unpack(f"<{(len(a) - 44) // 4}f", a[44:])
            peak = max(abs(x) for x in samples[::50])
            self.assertLessEqual(peak, 0.9), self.assertGreater(peak, 0.5)
            self.assertAlmostEqual(len(samples) / 2 / 48000, 24.05, places=1)

    @needs_node
    def test_recorder_cuts_pauses_out_of_the_timeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = node(f"""import {{ Recorder }} from './recorder.mjs';
import fs from 'node:fs';
const cdp = {{ on() {{}}, send: async () => ({{ data: Buffer.from('x').toString('base64') }}) }};
const r = new Recorder(cdp, '{tmp}/frames', {{ maxFrames: 100, maxWallMs: 60000 }});
r.startT = 100; r.n = 0;
const frame = (t) => r.onFrame({{ data: 'eA==', metadata: {{ timestamp: t }}, sessionId: 1 }});
frame(100.5); frame(101);                // kept
r.pauses.push([101.5, 111.5]);           // ten seconds of waiting
frame(105);                              // inside the pause: dropped
frame(112); r.endT = 113;
const s = r.writeList('{tmp}/list.txt');
const list = fs.readFileSync('{tmp}/list.txt', 'utf8');
const total = list.split('\\n').filter((l) => l.startsWith('duration')).reduce((a, l) => a + Number(l.split(' ')[1]), 0);
console.log(JSON.stringify({{ frames: s.frames, seconds: s.seconds, total }}));""")
            res = json.loads(out.strip().splitlines()[-1])
            self.assertEqual(res["frames"], 3)
            self.assertAlmostEqual(res["seconds"], 3.0, places=3)        # 13 s of wall clock minus 10 s cut
            self.assertAlmostEqual(res["total"], 3.0 - 0.5, places=3)    # the list starts at the first frame

    @needs_node
    def test_srt_cues_run_until_the_next(self):
        with tempfile.TemporaryDirectory() as tmp:
            node(f"""import {{ writeSrt }} from './media.mjs';
writeSrt([{{ t: 1, text: 'One' }}, {{ t: 4.5, text: 'Two' }}, {{ t: 6, text: '' }}, {{ t: 7, text: 'Three' }}], 9.25, '{tmp}/c.srt');""")
            srt = Path(tmp, "c.srt").read_text(encoding="utf-8")
            self.assertIn("1\n00:00:01,150 --> 00:00:04,500\nOne", srt)
            self.assertIn("2\n00:00:04,650 --> 00:00:06,000\nTwo", srt)
            self.assertIn("3\n00:00:07,150 --> 00:00:09,250\nThree", srt)


class ConsoleAdopter(unittest.TestCase):
    def setUp(self):
        self.cfg = yaml.safe_load((HUB_VERIFY / "console.yml").read_text(encoding="utf-8"))
        self.scenarios = {}
        for f in sorted((CONSOLE / "scenarios").glob("*.yml")):
            s = yaml.safe_load(f.read_text(encoding="utf-8"))
            self.scenarios[s["id"]] = s

    def test_sandbox_holds_no_credential_and_reaches_nothing(self):
        sb = self.cfg["sandbox"]
        self.assertEqual(sb["network"], "local")
        self.assertIn("claude", sb["path_deny"])
        env = sb["env"]
        self.assertEqual(env["DASH_CONSOLE_GITHUB_WRITES"], "off")
        self.assertEqual(env["HARNESS_MCP_ALLOW_WRITES"], "0")
        self.assertTrue(env["GH_CONFIG_DIR"].startswith("${SANDBOX}/"), "no gh login: an empty config dir")
        self.assertEqual(env["DASH_DOCKER_HOST"], "")
        for name in ("DASH_CONSOLE_JOBS", "DASH_CONSOLE_STATE", "DASH_AI_LEDGER", "DASH_PRQUEUE_DIR", "DASH_DECISIONS_INDEX", "DASH_CONSOLE_ENV_FILE", "HARNESS_MCP_DOTENV"):
            self.assertTrue(env[name].startswith("${SANDBOX}/"), f"{name} must live in the sandbox, not the checkout")
        for k, v in env.items():
            self.assertNotRegex(k, r"TOKEN|SECRET|PASSWORD|API_KEY", f"{k}: no credential is ever set in the sandbox")
            self.assertNotRegex(str(v), r"gh[pousr]_[A-Za-z0-9]{20,}|sk-ant-", f"{k} looks like a secret")
        self.assertIn("${PORT}", self.cfg["app"]["url"])

    def test_spend_figures_are_redacted_in_every_screenshot(self):
        red = [re.compile(r) for r in self.cfg["redact"]]
        for text in ("projected monthly Claude CI spend 552.49 USD", "Claude in CI $1,234"):
            self.assertTrue(any(r.search(text) for r in red), text)
        for text in ("43 projects", "2,036 nodes", "89.1% completion"):
            self.assertFalse(any(r.search(text) for r in red), text)

    def test_demo_plays_scenarios_that_exist(self):
        order = self.cfg["demo"]["scenarios"]
        self.assertEqual(sorted(order), sorted(self.scenarios), "every console scenario is in the film, and only those")
        self.assertIn(self.cfg["demo"]["peak"], order)
        self.assertTrue((HUB / self.cfg["demo"]["frame_init"]).is_file())

    def test_scenarios_stand_alone_and_name_real_features(self):
        features = {f["id"] for f in yaml.safe_load((HUB / "docs/features/features.yml").read_text(encoding="utf-8"))["features"]}
        for sid, s in self.scenarios.items():
            self.assertEqual(s.get("start"), "/", f"{sid}: a test opens its start page first")
            for fid in [s.get("feature")] if s.get("feature") else s.get("features", []):
                self.assertIn(fid, features, f"{sid}: {fid} is not in docs/features/features.yml")
            self.assertTrue(any("expect" in step for step in s["steps"]), f"{sid}: a scene that checks nothing proves nothing")
            self.assertTrue(any("screenshot" in step for step in s["steps"]), f"{sid}: one screenshot for the evidence bundle")

    def test_captions_fit_one_line(self):
        def strip(t):
            return re.sub(r"\{\{[^}]+\}\}", "000", re.sub(r"<[^>]+>", "", str(t)))
        for sid, s in self.scenarios.items():
            lines = [s.get("demo", {}).get("narration", "")] + [step["caption"] for step in s["steps"] if "caption" in step]
            for line in filter(None, lines):
                self.assertLessEqual(len(strip(line)), 110, f"{sid}: {line!r} is longer than the caption band holds")

    def test_fixtures_hold_no_private_repo_and_seed_fresh(self):
        index = json.loads((CONSOLE / "fixtures" / "decision-index.json").read_text(encoding="utf-8"))
        detail = json.loads((CONSOLE / "fixtures" / "pr-detail.json").read_text(encoding="utf-8"))
        self.assertNotIn("searches", index, "left out, so any search config accepts the index")
        self.assertFalse([k for k, v in index["repos"].items() if v.get("private")])
        self.assertFalse([k for k, v in {**index["prs"], **index["issues"]}.items() if v.get("private")])
        self.assertLessEqual(set(detail["prs"]), set(index["prs"]))
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "DASH_DECISIONS_INDEX": f"{tmp}/d/index.json", "DASH_PRQUEUE_DIR": f"{tmp}/q"}
            r = subprocess.run([sys.executable, str(CONSOLE / "seed.py")], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            seeded = json.loads(Path(tmp, "d", "index.json").read_text(encoding="utf-8"))
            self.assertGreater(min(s["at"] for s in seeded["stages"].values()), time.time(), "stamped ahead, so it stays fresh")
            self.assertTrue(Path(tmp, "q", "detail.json").is_file())


class SandboxEndToEnd(unittest.TestCase):
    """A static site in the sandbox: --start serves it, the scenario passes, and an outside request is refused."""

    def test_static_site_in_a_sandbox(self):
        if not NODE or not (HUB_VERIFY / "node_modules" / "@playwright" / "test").is_dir():
            self.skipTest("needs node and test/verify/node_modules (npm i --no-save @playwright/test yaml)")
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp, "site"); site.mkdir()
            (site / "index.html").write_text('<!doctype html><main><h1>Sandbox works</h1><img src="https://example.com/x.png"></main>', encoding="utf-8")
            scen = Path(tmp, "scenarios"); scen.mkdir()
            (scen / "home.yml").write_text("id: home\nstart: /\nsteps:\n  - expect: { text: Sandbox works }\n  - caption: ignored in a test run\n  - screenshot: home\n", encoding="utf-8")
            cfg = Path(tmp, "verify.yml")
            cfg.write_text(yaml.safe_dump({"app": {"static_dir": str(site), "url": "http://127.0.0.1:${PORT}", "ready": "/", "timeout_s": 30},
                                           "sandbox": {"network": "local"}, "scenarios": str(scen), "evidence_dir": f"{tmp}/out"}), encoding="utf-8")
            env = {**os.environ, "GH_TOKEN": "ghp_" + "x" * 30}
            r = subprocess.run([NODE, str(HUB_VERIFY / "runner.mjs"), "--config", str(cfg), "--start", "--out", f"{tmp}/out"],
                               cwd=tmp, env=env, capture_output=True, text=True, timeout=180)
            if "cannot launch Chromium" in r.stderr:
                self.skipTest("no Chromium (npx playwright install chromium, or VERIFY_CHROMIUM)")
            self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
            report = json.loads(Path(tmp, "out", "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["passed"], 1)
            self.assertEqual(report["sandbox"]["blocked_requests"], {"example.com": 1})
            steps = json.loads(Path(tmp, "out", "home", "report.json").read_text(encoding="utf-8"))["viewports"][0]["steps"]
            self.assertTrue(any(s.get("demo_only") for s in steps), "a caption is a no-op in a test run")


if __name__ == "__main__":
    unittest.main(verbosity=1)
