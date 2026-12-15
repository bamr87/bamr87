#!/usr/bin/env python3
"""
Tests for tools/eval_status.py — what each eval set tests and the stale-eval check (constitution § 13.2).

The key test is `test_one_character_of_the_prompt_makes_the_set_stale`: in a scratch control plane
with a recorded run, changing one character of the bound prompt flips the set to stale and the
check reports it, and a run recorded for the new text makes the check clean again. Everything runs
offline: a scratch git repository, no model, no network.

Run: python3 tools/test_eval_status.py
"""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import eval_status, evals  # noqa: E402

aimodels = eval_status._aimodels()   # the one module the code under test reads, so `forget()` reaches its cache

PROMPT = "tools/review.prompt.txt"
SETTINGS = {"ai_models": {"allowed": {"acme": ["acme-big-1", "acme-small-1"], "local": ["node-8b"]},
                          "local": {"node-8b": {}, "node-embed": {}}},
            "review": {"budget_usd": 2, "model": "acme-big-1"}}


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def review_set(model: str = "acme-big-1", **over) -> dict:
    return {"schema": "evals/v1", "role": "review", "mode": "model", "model": model,
            "under_test": [PROMPT, {"fleet": "review.budget_usd"}],
            "cases": [{"id": f"c{i}"} for i in range(3)], **over}


class Plane(unittest.TestCase):
    """A scratch control plane in a git repository: one model-backed set bound to a prompt and a cap."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        write(self.root, "_data/fleet.yml", yaml.safe_dump(SETTINGS))
        write(self.root, PROMPT, "Decide: ready or blocked.\n")
        self.put_set(review_set())
        write(self.root, "test/evals/rules/cases.yml", yaml.safe_dump({
            "schema": "evals/v1", "role": "rules", "mode": "deterministic", "target": "tools/rules.py", "cases": [{"id": "c0"}]}))
        self.git("init", "-q")
        self.commit("the plane")

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                               "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
                              capture_output=True, text=True, check=True).stdout

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD").strip()

    def put_set(self, data: dict) -> None:
        write(self.root, "test/evals/review/cases.yml", yaml.safe_dump(data, sort_keys=False))
        aimodels.yamlio.forget()

    def record(self, model: str = "acme-big-1", **over) -> None:
        """A whole green run of the set as it stands, appended as the runner appends it."""
        (now,) = [s for s in eval_status.sets(self.root) if s["role"] == "review"]
        row = {**aimodels.run_record("review", model, "acme", 3, 0, aimodels.WHOLE_SET, now["set"], 0.1, "2026-12-08",
                                      under_test=now["under_test"]), **over}
        runs = aimodels.eval_runs(self.root) + [row]
        write(self.root, "_data/eval_runs.yml", yaml.safe_dump({"schema": aimodels.RUNS_SCHEMA, "runs": runs}))
        aimodels.yamlio.forget()

    def findings(self, base: str | None = None) -> list[dict]:
        aimodels.yamlio.forget()
        return eval_status.stale_report(self.root, base)["findings"]

    def cli(self, *argv: str) -> tuple[int, str]:
        import argparse
        ap = argparse.ArgumentParser()
        eval_status.add_commands(ap.add_subparsers(dest="cmd", required=True))
        out = io.StringIO()
        aimodels.yamlio.forget()
        with contextlib.redirect_stdout(out):
            code = eval_status.command(ap.parse_args(list(argv)), self.root)
        return code, out.getvalue()


class StaleCheck(Plane):
    def test_a_set_never_measured_warns_and_never_fails(self):
        (found,) = self.findings()
        self.assertEqual((found["role"], found["state"], found["level"]), ("review", "no baseline", "warn"))
        self.assertEqual(found["rerun"], "python3 tools/evals.py run review --record")
        self.assertEqual(self.cli("stale", "--strict")[0], 0, "a set with no baseline cannot regress: it only warns")

    def test_a_change_answers_only_for_the_sets_it_touched(self):
        base = self.git("rev-parse", "HEAD").strip()
        self.assertEqual(self.findings(base), [], "nothing changed since the base")
        write(self.root, "docs/notes.md", "unrelated\n")
        self.assertEqual(self.findings(base), [], "a file no set tests")
        write(self.root, PROMPT, "Decide: ready or blocked!\n")
        (found,) = self.findings(base)
        self.assertEqual((found["level"], found["changed"]), ("warn", [PROMPT]))

    def test_one_character_of_the_prompt_makes_the_set_stale(self):
        self.record()
        base = self.commit("a recorded run")
        self.assertEqual(self.findings(), [], "the whole set passed on the prompt in the tree")
        write(self.root, PROMPT, "Decide: ready or blocked?\n")          # one character
        (found,) = self.findings(base)
        self.assertEqual((found["state"], found["level"], found["changed"]), ("stale", "stale", [PROMPT]))
        self.assertIn("what the set tests", found["why"])
        code, out = self.cli("stale", "--base", base, "--github")
        self.assertEqual(code, 0, "it reports; it fails only under --strict")
        self.assertIn("STALE review on acme-big-1: stale", out)
        self.assertIn(f"changed: {PROMPT}", out)
        self.assertIn("::warning title=Eval set review is unmeasured::", out)
        self.assertEqual(self.cli("stale", "--base", base, "--strict")[0], 1)
        self.record()                                                    # a run on the new text
        self.assertEqual(self.findings(base), [])
        self.assertEqual(self.cli("stale", "--base", base, "--strict")[0], 0)

    def test_a_cap_a_case_and_the_model_each_void_the_run(self):
        self.record()
        base = self.commit("a recorded run")
        write(self.root, "_data/fleet.yml", yaml.safe_dump({**SETTINGS, "review": {"budget_usd": 5, "model": "acme-big-1"}}))
        self.assertEqual(self.findings(base)[0]["changed"], ["fleet: review.budget_usd"])
        self.git("checkout", "-q", "--", "_data/fleet.yml")
        self.put_set(review_set(cases=[{"id": f"c{i}"} for i in range(4)]))
        (found,) = self.findings(base)
        self.assertEqual((found["state"], found["changed"]), ("stale", ["its cases (cases.yml)"]))
        self.put_set(review_set(model="acme-small-1"))
        (found,) = self.findings(base)
        self.assertEqual((found["state"], found["level"]), ("unproven", "stale"), "proven on the old model only")
        self.assertEqual(found["changed"], ["its model (acme-big-1 → acme-small-1)"])
        self.record(model="acme-small-1")
        self.assertEqual(self.findings(base), [], "the pin is no part of either digest: the run on the new model stands")

    def test_a_run_recorded_before_the_set_was_bound_is_stale(self):
        self.record(under_test=None)
        (found,) = self.findings()
        self.assertEqual((found["state"], found["level"]), ("stale", "stale"))
        self.assertIn("recorded before the set said what it tests", found["why"])

    def test_a_run_on_another_model_is_no_baseline(self):
        """A local candidate's run says nothing of the model the set is held to: the set still only warns."""
        self.record(model="node-8b", failed=1, passed=2)
        (found,) = self.findings()
        self.assertEqual((found["model"], found["state"], found["level"]), ("acme-big-1", "unproven", "warn"))
        self.assertEqual(self.cli("stale", "--strict")[0], 0)
        out = self.cli("list")[1]
        self.assertIn("last run   2026-12-08 on node-8b: 2 passed, 1 failed (all)", out)
        self.assertIn("stands     unproven on acme-big-1: no run on this model is recorded", out)

    def test_the_rerun_says_what_it_costs(self):
        self.assertIn("spends", self.findings()[0]["cost"])
        self.put_set(review_set(model="node-8b"))
        self.assertIn("$0 metered, on the node", self.findings()[0]["cost"])
        self.assertIn("$0 metered, on the node", self.cli("stale")[1])

    def test_the_base_is_exported_inside_its_own_folder(self):
        """A set at the base that names a path outside the tree writes nothing beside the export."""
        self.put_set(review_set(under_test=[PROMPT, "../escaped.txt", "/etc/hosts"]))
        base = self.commit("a set that climbs")
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "export"
            dest.mkdir()
            eval_status.at_ref(self.root, base, dest)
            self.assertTrue((dest / PROMPT).is_file())
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["export"])
            self.assertFalse((dest / "etc").exists())

    def test_a_failed_run_and_a_sample_are_not_proof(self):
        self.record(failed=1, passed=2)
        self.assertEqual(self.findings()[0]["state"], "failed")
        self.record(scope="2 of 3 cases")
        self.assertEqual(self.findings()[0]["state"], "partial")

    def test_a_new_set_and_a_part_no_longer_tested_are_named(self):
        base = self.git("rev-parse", "HEAD").strip()
        self.put_set(review_set(under_test=[PROMPT]))
        self.assertIn("fleet: review.budget_usd (no longer tested)", self.findings(base)[0]["changed"])
        write(self.root, "test/evals/other/cases.yml", yaml.safe_dump({**review_set(), "role": "other"}))
        self.assertEqual({f["role"]: f["changed"] for f in self.findings(base)}["other"], ["the set is new"])

    def test_a_base_this_checkout_does_not_have_is_an_error(self):
        code, out = self.cli("stale", "--base", "no-such-ref")
        self.assertEqual(code, 2)
        self.assertIn("cannot read 'no-such-ref'", out)


class Listing(Plane):
    def test_it_says_what_each_set_tests_and_how_it_stands(self):
        rows = {r["role"]: r for r in eval_status.listing(self.root)}
        review = rows["review"]
        self.assertEqual([(p["what"], p["kind"]) for p in review["tests"]], [(PROMPT, "file"), ("fleet: review.budget_usd", "setting")])
        self.assertTrue(review["under_test"].startswith("sha256:"))
        self.assertEqual((review["model"], review["state"], review["last"]), ("acme-big-1", "no baseline", None))
        self.assertEqual(rows["rules"]["state"], "deterministic")
        _, out = self.cli("list")
        self.assertIn("review  (model · acme-big-1 · 3 cases)", out)
        self.assertIn("fleet: review.budget_usd = 2", out)
        self.assertIn("last run   no baseline", out)
        self.assertIn("tools/rules.py (its code, called directly)", out)

    def test_the_last_recorded_run_is_shown_with_its_standing(self):
        self.record()
        review = {r["role"]: r for r in eval_status.listing(self.root)}["review"]
        self.assertEqual((review["state"], review["last"]["date"], review["last"]["passed"]), ("proven", "2026-12-08", 3))
        self.assertIn("last run   2026-12-08 on acme-big-1: 3 passed, 0 failed (all)\n  stands     proven on acme-big-1", self.cli("list")[1])
        code, out = self.cli("list", "--json")
        self.assertEqual((code, json.loads(out)[0]["role"]), (0, "review"))
        self.assertEqual(self.cli("list", "--names")[1].split(), ["review", "rules"])

    def test_a_set_takes_its_model_from_the_setting_it_names(self):
        data = review_set()
        del data["model"]
        self.put_set({**data, "model_from": "review.model"})
        self.assertEqual({r["role"]: r["model"] for r in eval_status.listing(self.root)}["review"], "acme-big-1")


class Binding(Plane):
    def errors(self, data: dict) -> list[str]:
        self.put_set(data)
        return eval_status.binding_errors(data, SETTINGS, self.root)

    def test_a_model_backed_set_must_say_what_it_tests(self):
        data = review_set()
        del data["under_test"]
        self.assertIn("under_test is missing", self.errors(data)[0])
        self.assertEqual(self.errors(review_set(under_test=[])), ["under_test must be a non-empty list of files and `{fleet: key}` settings"])
        self.assertEqual(eval_status.binding_errors({"mode": "deterministic"}, SETTINGS, self.root), [])

    def test_every_part_must_be_readable(self):
        errs = self.errors(review_set(under_test=["tools/gone.txt", {"fleet": "review.no_such_key"}]))
        self.assertEqual(errs, ["under_test: tools/gone.txt cannot be read",
                                "under_test: fleet: review.no_such_key cannot be read: no such key in _data/fleet.yml"])

    def test_a_part_outside_the_tree_is_refused(self):
        errs = self.errors(review_set(under_test=["/etc/hosts", "../other/prompt.txt"]))
        self.assertEqual(errs, ["under_test: /etc/hosts is not a path inside the tree",
                                "under_test: ../other/prompt.txt is not a path inside the tree"])

    def test_a_local_model_is_never_a_part_either(self):
        write(self.root, "_data/fleet.yml", yaml.safe_dump({**SETTINGS, "index": {"model": "node-embed"}}))
        (err,) = self.errors(review_set(under_test=[PROMPT, {"fleet": "index.model"}]))
        self.assertIn("is a model (node-embed)", err)

    def test_the_model_is_never_a_part(self):
        (err,) = self.errors(review_set(under_test=[PROMPT, {"fleet": "review.model"}]))
        self.assertIn("is a model (acme-big-1)", err)
        self.assertIn("a switch must not void the run that proved it", err)

    def test_a_key_with_a_dot_in_it_is_given_as_a_list(self):
        write(self.root, "_data/fleet.yml", yaml.safe_dump({**SETTINGS, "budget": {"call_sites": {"review.yml:step": 1}}}))
        data = review_set(under_test=[{"fleet": ["budget", "call_sites", "review.yml:step"]}])
        self.assertEqual(self.errors(data), [])
        (part,) = aimodels.tested(self.root, data)[1]
        self.assertEqual((part["what"], part["value"]), ("fleet: budget.call_sites.review.yml:step", 1))


class TheCommittedSets(unittest.TestCase):
    """The hub's own sets: every model-backed one says what it tests, and all of it is in the tree."""

    def test_every_model_backed_set_is_bound_and_readable(self):
        rows = eval_status.listing()
        model_backed = [r for r in rows if r["mode"] == "model"]
        self.assertGreaterEqual(len(model_backed), 5)
        for r in model_backed:
            self.assertTrue(r["tests"], f"{r['role']} names nothing under under_test")
            self.assertTrue(r["under_test"], f"{r['role']}: a part cannot be read: {[p['what'] for p in r['tests'] if not p['sha']]}")
            self.assertTrue(r["model"], f"{r['role']} names no model (model: or model_from:)")
            self.assertTrue(any(p["kind"] == "file" for p in r["tests"]), f"{r['role']} tests no file: a prompt lives in one")

    def test_the_runner_refuses_its_own_set_without_a_binding(self):
        data = evals.load_set(evals.EVALS_DIR / "t1-intake" / "cases.yml")
        self.assertEqual(eval_status.binding_errors(data, evals.fleet_config()), [])
        del data["under_test"]
        self.assertIn("under_test is missing", eval_status.binding_errors(data, evals.fleet_config())[0])

    def test_the_intake_set_asks_the_prompt_it_says_it_tests(self):
        (part,) = [r for r in eval_status.listing() if r["role"] == "t1-intake"][0]["tests"]
        self.assertEqual(part["what"], "test/evals/t1-intake/prompt.txt")
        self.assertEqual(evals.INTAKE_PROMPT_FILE, evals.ROOT / part["what"])
        text = evals.INTAKE_PROMPT_FILE.read_text(encoding="utf-8")
        for field in ("{types}", "{repo}", "{title}", "{summary}", "{gaps}"):
            self.assertIn(field, text)

    def test_the_commands_run_on_the_tree(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(evals.main(["list"]), 0)
            self.assertEqual(evals.main(["stale"]), 0)
        self.assertIn("console-assist  (model", out.getvalue())


if __name__ == "__main__":
    unittest.main()
