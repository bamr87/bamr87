#!/usr/bin/env python3
"""Tests of the demo (tools/demo.py, tools/demo_sandbox.py; constitution § 39, docs/DEMO.md).

Offline and without a container: a throwaway repository, and a recording made by hand in the shape the
sandbox returns. The inner half of the sandbox is run for real where it needs no container (the
pseudo-terminal, a service, a test file). Run:
    python3 tools/test_demo.py
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

import demo
import demo_sandbox as box

HUB = Path(__file__).resolve().parent.parent
FEATURES = """schema: features/v1
features:
  - {id: APP-001, title: Greets, implemented: true, surface: cli, link: app.py, tests: [tests/test_app.py]}
  - {id: APP-002, title: Has a page, implemented: true, surface: ui, link: /, tests: [tests/test_app.py]}
  - {id: APP-003, title: Not yet, implemented: false, surface: cli}
"""
MANIFEST = {
    "schema": "demo/v1", "title": "App, end to end", "summary": "It greets.", "repo": "bamr87/app", "sandbox": {"setup": ["true"]},
    "foundations": [{"id": "core", "title": "Core", "summary": "The greeting | itself.", "paths": ["app.py"]},
                    {"id": "page", "title": "Page", "summary": "Shows it.", "paths": ["app.py"], "needs": ["core"]}],
    "chapters": [{"id": "one", "title": "One", "summary": "First.", "scenes": [
        {"id": "greet", "title": "It greets", "say": "Look at\n  the name.", "features": ["APP-001"], "foundations": ["core"],
         "run": ["echo hello", {"cmd": "echo again", "expect": {"contains": ["again"]}}]},
        {"id": "page", "title": "The page", "say": "One page.", "features": ["APP-002"], "foundations": ["page"], "scenario": "home"}]}]}
SCENARIO = "schema: scenario/v1\nid: home\ntitle: The home page\nfeature: APP-002\nsteps:\n  - goto: /\n"


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def run_result(text: str, ok: bool = True) -> dict:
    return {"ok": ok, "error": "" if ok else "exit 1, expected 0", "exit": 0 if ok else 1, "ms": 12, "text": text, "lines": text.count("\n") + 1, "lines_cut": 0,
            "cast": {"version": 2, "width": 110, "height": 32, "events": [[0.0, "o", text]]}, "cast_cut": 0}


def sandbox_result(plan: dict, commit: str, partial: bool = False, **over) -> dict:
    """What demo_sandbox.record() returns when everything passes."""
    shot = {"viewport": "desktop", "name": "home", "file": "home--desktop-home.webp", "width": 1280, "height": 800}
    return {"runs": {r["id"]: run_result(r["cmd"].removeprefix("echo ")) for r in plan["runs"]},
            "tests": {t["path"]: {"ok": True, "exit": 0, "ms": 9, "tail": ["OK"]} for t in plan["tests"]},
            "scenarios": {i: {"ok": True, "title": "The home page", "steps": 2, "viewports": [{"name": "desktop", "ok": True, "error": ""}], "shots": [], "error": ""}
                          for i in plan["scenarios"]},
            "media": {i: [shot] for i in plan["scenarios"]}, "partial": partial, "seconds": 3, "out": "",
            "source": {"commit": commit, "commit_date": "2026-12-26T00:00:00Z", "dirty": False},
            "sandbox": {"kind": "container", "engine": "podman", "image": "img", "network": "none", "credentials": "none", "capabilities": "none",
                        "python": "3.12", "node": "26", "playwright": "1"}} | over


class Case(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict("os.environ")      # these tests are themselves run inside a recording
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("DEMO_RECORDING", None)
        tmp = tempfile.TemporaryDirectory(prefix="demo-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "app"
        files = {"app.py": "print('hello')\n", "tests/test_app.py": "import unittest\nif __name__ == '__main__':\n    unittest.main()\n",
                 "features/features.yml": FEATURES, "verify/verify.yml": "schema: verify/v1\napp: {static_dir: site}\n", "verify/runner.mjs": "",
                 "verify/scenarios/home.yml": SCENARIO, "README.md": "# App\n\n<!-- demo:scene greet -->\n<!-- /demo -->\n"}
        for rel, text in files.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(text, encoding="utf-8")
        self.manifest(MANIFEST)
        git(self.root, "init", "-q", "-b", "main")
        self.commit()

    def manifest(self, data: dict) -> None:
        (self.root / "demo").mkdir(exist_ok=True)
        (self.root / "demo/demo.yml").write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    def changed(self, change) -> demo.Demo:
        data = copy.deepcopy(MANIFEST)
        change(data)
        self.manifest(data)
        return demo.Demo(self.root)

    def commit(self) -> str:
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "x")
        return git(self.root, "rev-parse", "HEAD")

    def record(self, only: set[str] | None = None, **over) -> dict:
        """Record without a container, and write what `run --write` writes."""
        d = demo.Demo(self.root)
        plan = demo.make_plan(d, only)
        got = demo.assemble(d, plan, sandbox_result(plan, git(self.root, "rev-parse", "HEAD"), partial=bool(only), **over), demo.load_record(d) if only else None)
        for shots in [p.get("shots") or [] for p in got["proofs"].values()]:
            for s in shots:
                d.media_dir.mkdir(exist_ok=True)
                (d.media_dir / s["file"]).write_bytes(b"webp")
        demo.write_documents(d, got)
        return got


class Manifest(Case):
    def test_valid(self):
        self.assertEqual(demo.validate(demo.Demo(self.root)), ([], []))

    def test_everything_wrong_is_named(self):
        """Each mistake alone gives one error that names it."""
        scene = lambda d: d["chapters"][0]["scenes"][0]  # noqa: E731
        for change, says in ((lambda d: d.update(schema="x"), "schema: demo/v1"), (lambda d: d.update(title=""), "missing `title`"),
                             (lambda d: d["sandbox"].update(network=True), "no scene has a network"),
                             (lambda d: d["sandbox"].update(services=[{"start": "x", "ready": "https://example.com"}]), "a service needs"),
                             (lambda d: scene(d).update(id="Bad Id"), "lower-case words"), (lambda d: scene(d).update(say=" "), "says nothing"),
                             (lambda d: scene(d).pop("run"), "does nothing"), (lambda d: scene(d).update(test="nope.py"), "not a test this tool can run"),
                             (lambda d: scene(d).update(scenario="nope"), "not a scenario"), (lambda d: d["foundations"][0].update(paths=["nope"]), "does not exist"),
                             (lambda d: d["foundations"][0].update(needs=["nope"]), "not a foundation")):
            with self.subTest(says):
                err, _ = demo.validate(self.changed(change))
                self.assertTrue(any(says in e for e in err), err)

    def test_a_planned_feature_cannot_be_shown(self):
        err, _ = demo.validate(self.changed(lambda d: d["chapters"][0]["scenes"][0].update(features=["APP-001", "APP-003"])))
        self.assertIn("APP-003, which is not an implemented feature", err[0])

    def test_a_foundation_no_scene_shows_is_a_gap(self):
        _, gaps = demo.validate(self.changed(lambda d: d["chapters"][0]["scenes"][1].update(foundations=[])))
        self.assertEqual(gaps, ["foundation `page` is not in the demo: no scene shows it"])

    def test_na_is_not_a_proof(self):
        """`tests: [{na: …}]` excuses a feature from the index's coverage and not from the demo."""
        text = FEATURES + "  - {id: APP-004, title: Quiet, implemented: true, tests: [{na: self-validating}]}\n"
        (self.root / "features/features.yml").write_text(text, encoding="utf-8")
        _, gaps = demo.validate(demo.Demo(self.root))
        self.assertEqual(len(gaps), 1, gaps)
        self.assertIn("APP-004", gaps[0])

    def test_a_pending_feature_is_in_the_demo_too(self):
        (self.root / "features/features.d").mkdir()
        (self.root / "features/features.d/soon.yml").write_text("id: APP-NEW\ntitle: Soon\nimplemented: true\ntests: [tests/test_app.py]\n", encoding="utf-8")
        self.assertIn("APP-NEW:soon", demo.Demo(self.root).features)

    def test_no_manifest(self):
        (self.root / "demo/demo.yml").unlink()
        res = demo.examine(self.root)
        self.assertEqual((res["present"], res["ok"]), (False, False))


class Plan(Case):
    def test_everything_is_run_once(self):
        """A feature a scene names keeps its own scenarios and tests in the run, and a shared one is listed once."""
        p = demo.make_plan(demo.Demo(self.root))
        self.assertEqual([r["id"] for r in p["runs"]], ["greet/0", "greet/1"])
        self.assertEqual((p["scenarios"], [t["path"] for t in p["tests"]]), (["home"], ["tests/test_app.py"]))
        self.assertEqual(p["remote"], "https://github.com/bamr87/app.git")

    def test_only(self):
        d = demo.Demo(self.root)
        p = demo.make_plan(d, {"greet"})
        self.assertEqual((len(p["runs"]), p["scenarios"], p["tests"]), (2, [], []))
        self.assertEqual(demo.make_plan(d, {"APP-002"})["scenarios"], ["home"])
        with self.assertRaisesRegex(demo.DemoError, "neither a scene nor a feature"):
            demo.make_plan(d, {"nope"})

    def test_since_picks_what_changed(self):
        base = self.commit()
        self.assertEqual(demo.changed_since(demo.Demo(self.root), base), set())
        d = self.changed(lambda m: m["chapters"][0]["scenes"][0].update(run="echo new", say="Other words."))
        self.assertEqual(demo.changed_since(d, base), {"greet"})
        self.changed(lambda m: m["chapters"][0]["scenes"][0].update(say="Other words."))
        self.assertEqual(demo.changed_since(demo.Demo(self.root), base), set(), "wording is not a change in what a scene does")

    def test_how_a_test_file_is_run(self):
        d = demo.Demo(self.root)
        for rel, text, want in (("a_test.py", "def test(): pass\n", {"cmd": "python3 -m pytest -q a_test.py"}), ("x.test.mjs", "", {"cmd": "node --test x.test.mjs"}),
                                ("web/src/v.test.ts", "", {"cwd": "web", "cmd": "npx vitest run src/v.test.ts"}), ("notes.yml", "", None)):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(text, encoding="utf-8")
            (self.root / "web").mkdir(exist_ok=True)
            (self.root / "web/package.json").write_text("{}", encoding="utf-8")
            with self.subTest(rel):
                self.assertEqual(d.test_command(rel), want)


class Record(Case):
    def test_recorded_is_ok_and_rendering_again_changes_nothing(self):
        self.record()
        res = demo.examine(self.root)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["totals"]["features"], {"total": 2, "ok": 2, "seen": 1, "run": 1, "tested": 0})
        d = demo.Demo(self.root)
        first = demo.view(d, demo.load_record(d))
        self.assertEqual(json.dumps(demo.view(d, first)), json.dumps(first))
        self.assertEqual(demo.write_documents(d, first), [])

    def test_rewording_needs_rendering_and_a_new_command_needs_recording(self):
        self.record()
        self.changed(lambda m: m["chapters"][0]["scenes"][0].update(say="Other words."))
        res = demo.examine(self.root)
        self.assertEqual((res["record"], sorted(res["stale"])), ([], ["demo/README.md", "demo/demo.json"]))
        self.changed(lambda m: m["chapters"][0]["scenes"][0].update(run="echo new"))
        self.assertIn("changed since it was recorded", demo.examine(self.root)["record"][0])

    def test_a_walk_in_no_scene_is_listed_with_an_address_of_its_own(self):
        self.changed(lambda m: m["chapters"][0]["scenes"][1].update(id="home", scenario=None, run="echo page"))
        self.commit()
        self.record()
        d = demo.Demo(self.root)
        self.assertEqual(demo.view(d, demo.load_record(d))["others"],
                         [{"id": "walk-home", "proof": "scenario:home", "title": "The home page", "features": ["APP-002"]}])

    def test_a_gate_inside_the_recording_judges_only_the_manifest(self):
        self.assertFalse(demo.examine(self.root)["ok"], "never recorded")
        with mock.patch.dict("os.environ", {"DEMO_RECORDING": "1"}):
            res = demo.examine(self.root)
            self.assertTrue(res["ok"], res)
            self.assertIn("only the manifest", res["notes"][0])
            self.changed(lambda m: m["chapters"][0]["scenes"][1].update(features=[], scenario=None, run="echo x"))
            self.assertTrue(demo.examine(self.root)["ok"], "APP-002 still has its own scenario")
            self.changed(lambda m: m["foundations"][0].update(paths=["nope"]))
            self.assertFalse(demo.examine(self.root)["ok"])

    def test_a_partial_run_keeps_the_rest(self):
        first = self.record()
        self.changed(lambda m: m["chapters"][0]["scenes"][0].update(run="echo new"))
        head = self.commit()
        second = self.record({"greet"})
        scenes = {s["id"]: s for c in second["chapters"] for s in c["scenes"]}
        self.assertEqual(second["recorded"], first["recorded"], "the header is the last full run's, so two branches do not both rewrite it")
        self.assertEqual(scenes["greet"]["commit"], head[:12])
        self.assertNotEqual(scenes["page"]["commit"], head[:12])
        self.assertTrue(demo.examine(self.root)["ok"])

    def test_a_failure_is_shown_and_fails(self):
        with mock.patch(f"{__name__}.run_result", lambda text: globals()["_failed"](text)):
            self.record()
        res = demo.examine(self.root)
        self.assertIn("scene `greet` failed when it was recorded", res["record"])

    def test_a_failed_test_is_reported_beside_a_scene_that_passed(self):
        self.record(tests={"tests/test_app.py": {"ok": False, "exit": 1, "ms": 9, "tail": ["boom"]}})
        res = demo.examine(self.root)
        self.assertFalse(res["ok"])
        self.assertTrue(any(x.startswith("APP-001 failed when it was recorded: tests/test_app.py") for x in res["record"]), res["record"])
        self.assertIn("**fail**", (self.root / "demo/README.md").read_text(encoding="utf-8"))

    def test_only_a_clean_sandbox_recording_counts(self):
        self.record(source={"commit": "a" * 40, "commit_date": "", "dirty": True})
        self.assertIn("uncommitted", demo.examine(self.root)["record"][0])
        self.record(sandbox={"kind": "host", "image": "x", "python": "3", "node": "2"})
        self.assertIn("not made in the sandbox", demo.examine(self.root)["record"][0])

    def test_a_credential_or_a_home_path_stops_the_write(self):
        d = demo.Demo(self.root)
        plan = demo.make_plan(d)
        for text, says in (("ghp_" + "a" * 36, "credential"), (str(Path.home()) + "/x", "path of this machine")):
            got = sandbox_result(plan, "a" * 40)
            got["runs"]["greet/0"] = run_result(text)
            with self.subTest(says), self.assertRaisesRegex(demo.DemoError, says):
                demo.assemble(d, plan, got, None)

    def test_a_feature_newer_than_the_record_is_a_note(self):
        self.record()
        (self.root / "features/features.yml").write_text(FEATURES + "  - {id: APP-005, title: New, implemented: true, tests: [tests/test_app.py]}\n", encoding="utf-8")
        res = demo.examine(self.root)
        self.assertTrue(res["ok"], res)
        self.assertIn("APP-005", res["notes"][0])


def _failed(text: str) -> dict:
    return {"ok": False, "error": "exit 1, expected 0", "exit": 1, "ms": 1, "text": text, "lines": 1, "lines_cut": 0,
            "cast": {"version": 2, "width": 110, "height": 32, "events": []}, "cast_cut": 0}


class Documents(Case):
    def test_a_quote_is_filled_and_goes_stale(self):
        self.record()
        readme = self.root / "README.md"
        text = readme.read_text(encoding="utf-8")
        self.assertIn("$ echo hello\nhello", text)
        self.assertIn("(demo/README.md#greet)", text)
        readme.write_text(text.replace("\nhello", "\ngoodbye"), encoding="utf-8")
        self.assertEqual(demo.examine(self.root)["stale"], ["README.md"])

    def test_a_quote_links_by_the_shortest_way(self):
        (self.root / "docs").mkdir()
        (self.root / "docs/a.md").write_text("<!-- demo:scene greet -->\n<!-- /demo -->\n", encoding="utf-8")
        self.record()
        self.assertIn("(../demo/README.md#greet)", (self.root / "docs/a.md").read_text(encoding="utf-8"))
        d = demo.Demo(self.root)
        self.assertEqual(demo.link_from(d, self.root / "demo")("demo/README.md"), "README.md")

    def test_quotes_are_found_whatever_git_is_set_to(self):
        git(self.root, "config", "submodule.recurse", "true")
        self.record()
        self.assertIn("$ echo hello\nhello", (self.root / "README.md").read_text(encoding="utf-8"))

    def test_a_git_error_is_not_read_as_no_quotes(self):
        failed = subprocess.CompletedProcess([], 128, "", "fatal: no")
        with mock.patch.object(demo.subprocess, "run", return_value=failed), self.assertRaisesRegex(demo.DemoError, "fatal: no"):
            demo.span_documents(demo.Demo(self.root))

    def test_an_example_in_a_code_fence_stays(self):
        body = lambda what, arg: f"[{what} {arg}]\n```\nout\n```"  # noqa: E731
        text = "```markdown\n<!-- demo:scene a -->\nkeep\n<!-- /demo -->\n```\n<!-- demo:scene b -->\nold\n<!-- /demo -->\nend"
        got = demo.respan(text, body, "x.md")
        self.assertEqual(got, "```markdown\n<!-- demo:scene a -->\nkeep\n<!-- /demo -->\n```\n<!-- demo:scene b -->\n\n[scene b]\n```\nout\n```\n\n<!-- /demo -->\nend")
        self.assertEqual(demo.respan(got, body, "x.md"), got)
        with self.assertRaisesRegex(demo.DemoError, "never closed"):
            demo.respan("<!-- demo:summary -->\n", body, "x.md")

    def test_a_quote_of_no_scene(self):
        self.record()
        (self.root / "README.md").write_text("<!-- demo:scene nope -->\n<!-- /demo -->\n", encoding="utf-8")
        self.assertIn("quotes scene `nope`", demo.examine(self.root)["record"][0])

    def test_output_with_backticks_stays_in_its_fence(self):
        self.assertTrue(demo.fence("a\n```\nb").startswith("````console\n"))

    def test_the_tour_has_every_feature_and_foundation(self):
        self.record()
        text = (self.root / "demo/README.md").read_text(encoding="utf-8")
        for part in ("APP-001", "APP-002", "flowchart TD", "f0 --> f1", "The greeting \\| itself.", "media/home--desktop-home.webp", '<a id="greet"></a>'):
            self.assertIn(part, text)
        self.assertNotIn("APP-003", text)

    def test_missing_and_left_over_pictures_are_stale(self):
        self.record()
        media = self.root / "demo/media"
        (media / "home--desktop-home.webp").rename(media / "old.webp")
        self.assertEqual(demo.examine(self.root)["stale"], ["demo/media/home--desktop-home.webp", "demo/media/old.webp"])


class Sandbox(unittest.TestCase):
    """The half that runs inside the container, where it needs none."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="demo-box-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        for name in ("WORK", "STATE"):
            p = mock.patch.object(box, name, self.tmp)
            p.start()
            self.addCleanup(p.stop)

    def step(self, cmd: str, **kw) -> dict:
        return box.run_step({"cmd": cmd, **kw})

    def test_a_command_runs_on_a_terminal(self):
        got = self.step("test -t 1 && printf 'tty %s\\n' \"$COLUMNS\"")
        self.assertEqual((got["ok"], got["text"]), (True, f"tty {box.COLS}"))

    def test_expectations(self):
        self.assertTrue(self.step("exit 3", expect={"exit": 3})["ok"])
        self.assertIn("exit 3, expected 0", self.step("exit 3")["error"])
        self.assertIn("'no'", self.step("echo yes", expect={"contains": ["no"]})["error"])

    def test_long_output_is_cut_and_counted(self):
        got = self.step("seq 1 500")
        self.assertEqual((got["lines"], got["lines_cut"]), (500, 500 - box.TEXT_LINES))
        got = self.step("seq 1 50", lines=3)
        self.assertEqual((got["text"], got["lines_cut"]), ("1\n2\n3", 47))
        self.assertEqual("".join(e[2] for e in got["cast"]["events"]).split(), ["1", "2", "3"])

    def test_a_command_that_never_ends_is_stopped(self):
        self.assertEqual(self.step("sleep 60", timeout_s=0.5)["exit"], 124)

    def test_a_redrawn_line_is_its_last_state(self):
        self.assertEqual(box.plain("10%\r50%\r100%\r\n\x1b[32mdone\x1b[0m\r\n"), "100%\ndone")

    def test_silence_is_shortened(self):
        got = box.compress([[0.0, "a"], [0.01, "b"], [30.0, "c"]])
        self.assertEqual(got, [[0.0, "ab"], [box.IDLE_CAP_S, "c"]])

    def test_the_environment_holds_nothing_of_the_callers(self):
        with mock.patch.dict("os.environ", {"FLEET_TOKEN": "x", "HOME": "/home/somebody"}):
            env = box._env()
        self.assertNotIn("FLEET_TOKEN", env)
        self.assertNotIn("somebody", env["HOME"])

    def test_scenes_have_no_network_and_no_capability(self):
        """The one command that starts the recording container."""
        seen: list[list[str]] = []

        class Proc:
            stdout: list[str] = []

            def __init__(self, cmd, **kw):
                seen.append(cmd)

            def wait(self):
                return 0

        (self.tmp / "state").mkdir()
        with mock.patch.object(box.subprocess, "Popen", Proc):
            box._container("podman", "img", self.tmp, False, "scenes", self.tmp / "cache", 5, print)
            box._container("podman", "img", self.tmp, True, "setup", self.tmp / "cache", 5, print)
        scenes, setup = (" ".join(c) for c in seen)
        for flag in ("--network none", "--cap-drop ALL", "no-new-privileges"):
            self.assertIn(flag, scenes)
        self.assertNotIn(f"{self.tmp}/cache:", scenes)
        self.assertIn(f"{self.tmp}/cache:", setup)
        self.assertNotIn("--network", setup)
        for cmd in (scenes, setup):
            self.assertNotRegex(cmd, r" (-e|--env|--env-file|--privileged) ")

    def test_no_engine_is_an_error_and_never_the_host(self):
        with mock.patch.object(box.shutil, "which", return_value=None), self.assertRaisesRegex(box.SandboxError, "container or not at all"):
            box.engine()


class Hub(unittest.TestCase):
    def test_the_hub_shows_everything(self):
        self.assertEqual(demo.validate(demo.Demo(HUB)), ([], []))

    def test_the_cli_answers(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(demo.main(["plan", str(HUB), "--only", "layers", "--json"]), 0)
        self.assertEqual({r["id"].split("/")[0] for r in json.loads(out.getvalue())["runs"]}, {"layers"})


if __name__ == "__main__":
    unittest.main(verbosity=1)
