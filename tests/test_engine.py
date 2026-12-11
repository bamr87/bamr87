"""The engine: run files, task loading, the ledger, `status`, and one item's way through the loop.

Offline and fast: no model server, no container. Run with `python3 -m unittest -v` from the repository root."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import localloop  # noqa: E402
from localloop import Check, Engine, Item, Ledger, Patch, Task  # noqa: E402


class FakeModel:
    """Answers from a script, one answer per call, and records what it was asked."""

    model = "fake-model"

    def __init__(self, answers: list[dict | None]):
        self.answers, self.calls = list(answers), []

    def chat(self, messages, schema, temperature, max_tokens=2200, think=None):
        self.calls.append({"messages": messages, "schema": schema, "temperature": temperature, "think": think})
        answer = self.answers.pop(0)
        if answer is None:
            raise localloop.ModelError("no usable answer")
        return answer, {"prompt_tokens": 10, "output_tokens": 5, "eval_s": 0.1, "prompt_s": 0.05, "load_s": 0.0, "wall_s": 0.2, "done_reason": "stop"}


class FakeTask(Task):
    """A draft is accepted when its `n` is even. Writes into a dict instead of a repository."""

    name = "fake"
    schema = {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}

    def __init__(self, review: bool = False, verify_fails: int = 0, patch: bool = False):
        super().__init__(Path("."), argparse.Namespace())
        self.review_schema = {"type": "object"} if review else None
        self.verify_fails, self.patch = verify_fails, patch
        self.written: dict[str, dict] = {}
        self.reverted: list[str] = []

    def draft(self, item, reason):
        return [{"role": "user", "content": f"draft {item.id}"}]

    def check(self, item, draft):
        return Check([] if draft["n"] % 2 == 0 else [f"{draft['n']} is odd"], {"seen": draft["n"]})

    def repair(self, item, draft, check):
        if self.patch:
            return Patch([{"role": "user", "content": "just the number"}], self.schema, lambda part: {"n": part["n"]})
        return [{"role": "user", "content": "again: " + "; ".join(check.problems)}]

    def review(self, item, draft, check):
        return [{"role": "user", "content": "review"}]

    def merge(self, item, draft, review, check):
        return draft, ([review["objection"]] if review.get("objection") else [])

    def apply(self, item, draft, check, stamp):
        self.written[item.id] = {"draft": dict(draft), "stamp": stamp}
        item.data["kind"] = "even"

    def verify(self, item):
        if self.verify_fails:
            self.verify_fails -= 1
            return ["the written copy is wrong"]
        return []

    def revert(self, item):
        self.reverted.append(item.id)
        self.written.pop(item.id, None)


def engine(task: Task, answers: list[dict | None], folder: Path, attempts: int = 4) -> tuple[Engine, FakeModel, Ledger]:
    model, ledger = FakeModel(answers), Ledger(folder / "ledger.jsonl")
    eng = Engine(task, model, ledger, argparse.Namespace(attempts=attempts, workers=1, only=None, limit=0, dry_run=False))
    eng.say = lambda msg: None
    return eng, model, ledger


class EngineWork(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.item = Item(id="a/one", group="a", path=self.folder / "one")

    def tearDown(self):
        self.tmp.cleanup()

    def events(self, ledger: Ledger, kind: str) -> list[dict]:
        return [e for e in ledger.read() if e["event"] == kind]

    def test_a_failed_check_is_repaired_and_the_repair_is_written(self):
        task = FakeTask()
        eng, model, ledger = engine(task, [{"n": 1}, {"n": 2}], self.folder)
        self.assertEqual(eng.work(self.item, "generate"), "done")
        self.assertEqual(task.written["a/one"]["draft"], {"n": 2})
        self.assertEqual(task.written["a/one"]["stamp"], {"loop": "localloop", "task": "fake", "model": "fake-model"})
        self.assertIn("1 is odd", model.calls[1]["messages"][0]["content"])  # the repair saw the problem
        self.assertGreater(model.calls[1]["temperature"], model.calls[0]["temperature"])  # more freedom on a repair
        done = self.events(ledger, "item")[-1]
        self.assertEqual((done["result"], done["attempts"], done["kind"]), ("done", 2, "even"))

    def test_the_attempt_limit_ends_an_item_as_failed_with_its_last_problems(self):
        eng, _, ledger = engine(FakeTask(), [{"n": 1}, {"n": 3}, {"n": 5}], self.folder, attempts=3)
        self.assertEqual(eng.work(self.item, "generate"), "failed")
        last = self.events(ledger, "item")[-1]
        self.assertEqual((last["result"], last["problems"]), ("failed", ["5 is odd"]))

    def test_an_unusable_answer_costs_one_attempt(self):
        eng, _, ledger = engine(FakeTask(), [None, {"n": 4}], self.folder)
        self.assertEqual(eng.work(self.item, "generate"), "done")
        self.assertEqual([e["ok"] for e in self.events(ledger, "llm")], [False, True])

    def test_a_patch_asks_for_one_part_and_the_merge_puts_it_back(self):
        task = FakeTask(patch=True)
        eng, model, ledger = engine(task, [{"n": 1}, {"n": 6}], self.folder)
        self.assertEqual(eng.work(self.item, "generate"), "done")
        self.assertEqual([e["role"] for e in self.events(ledger, "llm")], ["draft", "patch"])
        self.assertEqual(task.written["a/one"]["draft"], {"n": 6})

    def test_a_review_objection_sends_the_draft_back(self):
        task = FakeTask(review=True)
        eng, _, ledger = engine(task, [{"n": 2}, {"objection": "off topic"}, {"n": 4}, {}], self.folder)
        self.assertEqual(eng.work(self.item, "generate"), "done")
        self.assertEqual([e["objections"] for e in self.events(ledger, "review")], [["off topic"], []])
        self.assertEqual(task.written["a/one"]["draft"], {"n": 4})

    def test_a_page_that_fails_verification_is_reverted_and_tried_again(self):
        task = FakeTask(verify_fails=1)
        eng, _, ledger = engine(task, [{"n": 2}, {"n": 4}], self.folder)
        self.assertEqual(eng.work(self.item, "generate"), "done")
        self.assertEqual(task.reverted, ["a/one"])
        self.assertEqual(len(self.events(ledger, "verify")), 1)

    def test_a_stop_ends_the_item_before_the_next_attempt(self):
        eng, model, _ = engine(FakeTask(), [{"n": 2}], self.folder)
        eng.stop.set()
        self.assertEqual(eng.work(self.item, "generate"), "stopped")
        self.assertEqual(model.calls, [])


class LedgerAndStatus(unittest.TestCase):
    def test_a_line_cut_short_by_a_kill_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "deep" / "ledger.jsonl"
            Ledger(path).write("run", task="t")
            with path.open("a") as f:
                f.write('{"t": 1, "event": "ite')  # the process is killed here
            Ledger(path).write("run", task="t")  # the next run opens the ledger again
            self.assertEqual([e["event"] for e in Ledger(path).read()], ["run", "run"])

    def test_status_counts_the_latest_result_of_each_item_and_by_kind(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "ledger.jsonl")
            ledger.write("run", task="t")
            ledger.write("llm", item="a", ok=True, prompt_tokens=100, output_tokens=50, eval_s=1.0, prompt_s=0.5)
            ledger.write("item", item="a", result="failed", attempts=4, problems=["x"], kind="k1")
            ledger.write("item", item="a", result="done", attempts=2, kind="k1")  # a later run's result wins
            ledger.write("item", item="b", result="failed", attempts=4, problems=["too short"], kind="k2")
            ledger.write("run-end", task="t")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(localloop.status(ledger), 0)
            text = out.getvalue()
            self.assertIn("1 done, 1 failed", text)
            self.assertRegex(text, r"k1\s+1 done, 0 failed")
            self.assertRegex(text, r"k2\s+0 done, 1 failed")
            self.assertIn("failed  b: too short", text)


class TasksAndRunFiles(unittest.TestCase):
    def test_a_task_can_be_a_package(self):
        self.assertIn("wargames-tutorials", localloop.task_names())
        self.assertEqual(localloop.load_task("wargames-tutorials").name, "wargames-tutorials")

    def test_a_run_file_resolves_paths_from_its_own_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "targets" / "x.toml"
            run.parent.mkdir()
            run.write_text('task = "wargames-tutorials"\nrepo = "../site"\nstate_dir = "~/state"\n[run]\nworkers = 3\n')
            cfg = localloop.read_config(run)
            self.assertEqual(cfg["repo"], str((Path(tmp) / "site").resolve()))
            self.assertEqual(cfg["state_dir"], str((Path.home() / "state").resolve()))
            self.assertEqual(cfg["run"], {"workers": 3})

    def test_a_run_file_with_an_unknown_key_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "x.toml"
            run.write_text('task = "wargames-tutorials"\nrepository = "."\n')
            with self.assertRaises(SystemExit):
                localloop.read_config(run)

    def cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(ROOT / "localloop.py"), *args], capture_output=True, text=True, timeout=60)

    def test_an_unknown_run_option_in_a_run_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "x.toml"
            run.write_text(f'task = "wargames-tutorials"\nrepo = "{ROOT / "tests" / "fixtures" / "site"}"\n[run]\nnum-ctx = 4096\n')
            r = self.cli("run", "--config", str(run), "--dry-run")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("unknown option", r.stderr)

    def test_a_dry_run_lists_the_work_from_the_repository_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "x.toml"
            run.write_text(f'task = "wargames-tutorials"\nrepo = "{ROOT / "tests" / "fixtures" / "site"}"\nstate_dir = "{tmp}/state"\n[run]\nonly = ["bandit/*"]\n')
            r = self.cli("run", "--config", str(run), "--dry-run")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(sorted(l.split()[1] for l in r.stdout.splitlines() if l.startswith(("generate", "update"))),
                             ["bandit/bandit1.md", "bandit/bandit2.md", "bandit/bandit4.md", "bandit/index.md"])


if __name__ == "__main__":
    unittest.main()
