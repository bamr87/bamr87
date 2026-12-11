#!/usr/bin/env python3
"""
localloop — keep a small local model busy with long, checkable work on a repository.

A big model is asked to be right. A small one is asked to try, and something that is
not a model decides whether the attempt is kept. This engine is that arrangement:

    work list  ->  draft  ->  check  ->  (repair, up to N times)  ->  review  ->  apply  ->  verify
       task        model      task            model                    model      task       task

The engine owns the loop, the model client, the workers, the ledger and the stop
signal. A *task* (a module or package in ``tasks/``) owns everything about one kind of work:
which items exist, which of them need work and why (missing, stale, failing), the
prompts and the JSON shape the model must answer in, the mechanical checks, how an
accepted draft is written into the repository, and the independent check that runs
after it is written. A draft that fails that last check is taken back out.

The model never touches the repository and never runs a command: it answers in JSON
(the server enforces the schema), and the task's code does the rest. That is what
lets an 8B model do this work unattended: its mistakes cost one more attempt.

Usage:
  localloop.py tasks                                  # the tasks this checkout has
  localloop.py run --config targets/NAME.toml         # a named run: repository, task and options in one file
  localloop.py run TASK --repo PATH --dry-run         # what needs work, and why
  localloop.py run TASK --repo PATH                   # work through it once
  localloop.py run TASK --repo PATH --watch 900       # … and look again every 15 minutes
  localloop.py run TASK --repo PATH --only 'bandit/*' --limit 5
  localloop.py status --config targets/NAME.toml      # counts, tokens, how busy the GPU was
  localloop.py selftest --config targets/NAME.toml    # the task's worked examples pass its own checks

Options given on the command line win over the config file. Stdlib only (Python 3.11+).
Talks to an Ollama server on loopback. See README.md and docs/ beside this file.
"""
from __future__ import annotations

import argparse
import fnmatch
import importlib.util
import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen3-8b-cc"


_PRINT_LOCK = threading.Lock()


def say(msg: str) -> None:
    with _PRINT_LOCK:
        print(time.strftime("%H:%M:%S ") + msg, flush=True)


# ----------------------------------------------------------------------------- the task contract
@dataclass
class Item:
    """One unit of work: a page, a file, a record.

    A task may keep anything in ``data``. One key is read by the engine: ``data["kind"]``, a short label
    (for example the template a draft was built from), is written into the ledger's item events and
    `status` counts results by it."""
    id: str  # stable and human-readable, e.g. "bandit/bandit5.md"
    group: str  # items of one group are worked in order by one worker
    path: Path
    data: dict = field(default_factory=dict)


@dataclass
class Check:
    """What the task's mechanical checks found. ``problems`` are sentences the model can act on."""
    problems: list[str] = field(default_factory=list)
    evidence: dict = field(default_factory=dict)


@dataclass
class Patch:
    """A repair that asks the model for one part of a draft instead of all of it.

    A small model asked to rewrite everything fixes one mistake and makes another somewhere else. ``merge`` puts the
    answer back into the draft and returns the whole draft, which is then checked like any other."""
    messages: list[dict]
    schema: dict
    merge: Callable[[dict], dict]
    max_tokens: int = 700


class Task:
    """Subclass this in ``tasks/<name>.py`` or ``tasks/<name>/__init__.py`` and expose it as ``TASK``."""

    name = ""
    summary = ""
    schema: dict = {}  # JSON Schema of a draft
    max_tokens = 2200  # the longest answer the model may give
    review_thinks = False  # let the model think before a review, whatever --think says
    review_schema: dict | None = None  # JSON Schema of a review, or None for no review pass

    def __init__(self, repo: Path, opts: argparse.Namespace):
        self.repo, self.opts = repo, opts

    @staticmethod
    def add_arguments(ap: argparse.ArgumentParser) -> None:
        """Task-specific command-line options."""

    def prepare(self) -> list[str]:
        """Check what the task needs before any work (a container image, a tool). Return problems."""
        return []

    def items(self) -> list[Item]:
        raise NotImplementedError

    def needs_work(self, item: Item) -> str | None:
        """Why this item needs work now ("generate", "update", "fix"), or None to leave it alone."""
        raise NotImplementedError

    def draft(self, item: Item, reason: str) -> list[dict]:
        """Chat messages asking for a first draft. Raise to record the item as failed without asking the model."""
        raise NotImplementedError

    def schema_for(self, item: Item) -> dict:
        """JSON Schema of a draft for this item; called after draft(). Override when the shape depends on the item."""
        return self.schema

    def check(self, item: Item, draft: dict) -> Check:
        """Mechanical checks on a draft. No model."""
        raise NotImplementedError

    def repair(self, item: Item, draft: dict, check: Check) -> list[dict] | Patch:
        """Chat messages asking for a corrected draft, given what the checks found; or a Patch, to ask for one part of it."""
        raise NotImplementedError

    def review(self, item: Item, draft: dict, check: Check) -> list[dict] | None:
        """Chat messages for a second pass that sees the evidence, or None."""
        return None

    def merge(self, item: Item, draft: dict, review: dict, check: Check) -> tuple[dict, list[str]]:
        """Fold a review into the draft. Objections returned here send the draft back for repair."""
        return draft, []

    def apply(self, item: Item, draft: dict, check: Check, stamp: dict) -> None:
        """Write the accepted draft into the repository."""
        raise NotImplementedError

    def verify(self, item: Item) -> list[str]:
        """Independent check of what apply() wrote. Problems make the engine call revert()."""
        return []

    def revert(self, item: Item) -> None:
        raise NotImplementedError


# ----------------------------------------------------------------------------- the model
class ModelError(Exception):
    pass


class Ollama:
    """A chat client for one model. Calls are serialized: one GPU serves one stream well."""

    def __init__(self, url: str, model: str, think: bool, start_cmd: str | None, slots: int, num_ctx: int = 0):
        self.url, self.model, self.think, self.start_cmd = url.rstrip("/"), model, think, start_cmd
        self.slots = threading.Semaphore(max(1, slots))
        self.num_ctx = num_ctx  # 0: whatever the model's own settings say
        self.up_lock = threading.Lock()
        self.can_think: bool | None = None  # asked of the server once

    def thinks(self) -> bool:
        if self.can_think is None:
            try:
                self.can_think = "thinking" in (self._post("/api/show", {"model": self.model}, 10).get("capabilities") or [])
            except (urllib.error.URLError, OSError, ValueError):
                return False  # ask again next time
        return self.can_think

    def _post(self, path: str, body: dict | None, timeout: float) -> dict:
        req = urllib.request.Request(self.url + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)

    def alive(self) -> bool:
        try:
            self._post("/api/version", None, 3)
            return True
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def ensure_up(self) -> bool:
        """The server on this machine is stopped between runs; bring it back when it is down."""
        with self.up_lock:
            if self.alive():
                return True
            if self.start_cmd:
                say(f"model server is down; running: {self.start_cmd}")
                subprocess.run(self.start_cmd, shell=True, capture_output=True, timeout=120)
            for _ in range(40):
                if self.alive():
                    return True
                time.sleep(1.5)
            return False

    def chat(self, messages: list[dict], schema: dict, temperature: float, max_tokens: int = 2200, think: bool | None = None) -> tuple[dict, dict]:
        think = (self.think if think is None else think) and self.thinks()
        # A small model sometimes falls into repeating itself inside one string until the limit: a mild
        # repeat penalty makes that rarer, and the token limit bounds what one such answer costs.
        body = {"model": self.model, "messages": messages, "stream": False, "think": think, "format": schema,
                "options": {"temperature": temperature, "num_predict": max_tokens + (2500 if think else 0), "repeat_penalty": 1.1}}
        if self.num_ctx:
            body["options"]["num_ctx"] = self.num_ctx
        last = "no attempt"
        for _ in range(4):
            with self.slots:
                waited = time.time()
                try:
                    r = self._post("/api/chat", body, 900)
                except urllib.error.HTTPError as exc:  # the server answered and said no: retrying the same request cannot help
                    raise ModelError(f"the model server refused the request: HTTP {exc.code} {exc.read()[:200].decode('utf-8', 'replace')}") from exc
                except (urllib.error.URLError, OSError) as exc:
                    last = f"{type(exc).__name__}: {exc}"
                    r = None
            if r is None:
                if not self.ensure_up():
                    raise ModelError(f"the model server at {self.url} does not answer ({last})")
                continue
            stats = {"prompt_tokens": r.get("prompt_eval_count", 0), "output_tokens": r.get("eval_count", 0),
                     "eval_s": r.get("eval_duration", 0) / 1e9, "prompt_s": r.get("prompt_eval_duration", 0) / 1e9,
                     "load_s": r.get("load_duration", 0) / 1e9, "wall_s": time.time() - waited, "done_reason": r.get("done_reason")}
            text = (r.get("message") or {}).get("content", "")
            try:
                obj = json.loads(text)
            except ValueError as exc:
                raise ModelError(f"the answer is not JSON ({exc}); done_reason={stats['done_reason']}; it ends: {text[-160:]!r}") from exc
            if not isinstance(obj, dict):
                raise ModelError("the answer is JSON but not an object")
            return obj, stats
        raise ModelError(f"the model server kept failing ({last})")


# ----------------------------------------------------------------------------- the ledger
class Ledger:
    """One JSON line per event. It is the run's memory for `status`; the repository is the memory for resume."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        # A kill can leave the last line half written. End it, or the next event is glued onto it and lost too.
        if path.exists() and path.stat().st_size:
            with path.open("rb+") as f:
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    f.write(b"\n")

    def write(self, event: str, **fields) -> None:
        rec = {"t": round(time.time(), 2), "event": event, **fields}
        with self.lock, self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def read(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue  # a line cut short by a kill; the rest of the ledger is still good
        return out


# ----------------------------------------------------------------------------- the loop
def kind(item: Item) -> dict:
    return {"kind": str(item.data["kind"])} if item.data.get("kind") else {}


class Engine:
    def __init__(self, task: Task, llm: Ollama, ledger: Ledger, opts: argparse.Namespace):
        self.task, self.llm, self.ledger, self.opts = task, llm, ledger, opts
        self.stop = threading.Event()
        self.say = say
        self.counts = {"done": 0, "failed": 0}

    def ask(self, item: Item, role: str, attempt: int, messages: list[dict], schema: dict, temperature: float, max_tokens: int | None = None) -> dict | None:
        try:
            obj, stats = self.llm.chat(messages, schema, temperature, max_tokens or self.task.max_tokens, True if role == "review" and self.task.review_thinks else None)
        except ModelError as exc:
            self.ledger.write("llm", item=item.id, role=role, attempt=attempt, ok=False, error=str(exc))
            return None
        self.ledger.write("llm", item=item.id, role=role, attempt=attempt, ok=True, **stats)
        return obj

    def work(self, item: Item, reason: str) -> str:
        started = time.time()
        task = self.task
        request: list[dict] | Patch = task.draft(item, reason)
        problems: list[str] = ["no draft yet"]
        for attempt in range(1, self.opts.attempts + 1):
            if self.stop.is_set():
                return "stopped"
            # A repair that repeats the mistake needs more freedom, not less: the temperature rises with each attempt.
            temperature = min(0.9, 0.45 + 0.15 * attempt)
            if isinstance(request, Patch):
                part = self.ask(item, "patch", attempt, request.messages, request.schema, temperature, request.max_tokens)
                draft = request.merge(part) if part is not None else None
            else:
                draft = self.ask(item, "draft" if attempt == 1 else "repair", attempt, request, task.schema_for(item), temperature)
            if draft is None:
                problems = ["the model gave no usable answer"]
                continue
            check = task.check(item, draft)
            self.ledger.write("check", item=item.id, attempt=attempt, problems=check.problems, draft=draft)
            if check.problems:
                problems = check.problems
                request = task.repair(item, draft, check)
                continue
            review_messages = task.review(item, draft, check) if task.review_schema else None
            if review_messages:
                review = self.ask(item, "review", attempt, review_messages, task.review_schema, 0.2)
                if review is not None:
                    draft, objections = task.merge(item, draft, review, check)
                    self.ledger.write("review", item=item.id, attempt=attempt, objections=objections)
                    if objections:  # nothing is written while the reviewer objects; the attempt limit ends the argument
                        problems = objections
                        request = task.repair(item, draft, Check(objections, check.evidence))
                        continue
            stamp = {"loop": "localloop", "task": task.name, "model": self.llm.model}
            task.apply(item, draft, check, stamp)
            problems = task.verify(item)
            if problems:
                task.revert(item)
                self.ledger.write("verify", item=item.id, attempt=attempt, problems=problems)
                request = task.repair(item, draft, Check(problems, check.evidence))
                continue
            self.ledger.write("item", item=item.id, result="done", reason=reason, attempts=attempt, seconds=round(time.time() - started, 1), **kind(item))
            return "done"
        self.ledger.write("item", item=item.id, result="failed", reason=reason, attempts=self.opts.attempts,
                          seconds=round(time.time() - started, 1), problems=problems[:6], **kind(item))
        return "failed"

    def worker(self, groups: "queue.Queue[list[tuple[Item, str]]]", total: int) -> None:
        while not self.stop.is_set():
            try:
                batch = groups.get_nowait()
            except queue.Empty:
                return
            for item, reason in batch:
                if self.stop.is_set():
                    return
                try:
                    result = self.work(item, reason)
                except Exception as exc:  # one broken item must not end a long run; the ledger keeps the cause
                    self.ledger.write("item", item=item.id, result="failed", reason=reason, error=f"{type(exc).__name__}: {exc}", **kind(item))
                    result = "failed"
                if result in self.counts:
                    self.counts[result] += 1
                    n = self.counts["done"] + self.counts["failed"]
                    self.say(f"[{n}/{total}] {result:6} {item.id} ({reason})")

    def pending(self) -> list[tuple[Item, str]]:
        todo = []
        for item in self.task.items():
            if self.opts.only and not any(fnmatch.fnmatch(item.id, pat) for pat in self.opts.only):
                continue
            reason = self.task.needs_work(item)
            if reason:
                todo.append((item, reason))
        return todo[: self.opts.limit] if self.opts.limit else todo

    def run_once(self) -> int:
        todo = self.pending()
        if self.opts.dry_run:
            for item, reason in todo:
                print(f"{reason:9} {item.id}")
            print(f"\n{len(todo)} item(s) need work")
            return len(todo)
        if not todo:
            self.say("nothing needs work")
            return 0
        if not self.llm.ensure_up():
            raise SystemExit(f"the model server at {self.llm.url} does not answer and could not be started")
        by_group: dict[str, list[tuple[Item, str]]] = {}
        for item, reason in todo:
            by_group.setdefault(item.group, []).append((item, reason))
        groups: "queue.Queue[list[tuple[Item, str]]]" = queue.Queue()
        for batch in sorted(by_group.values(), key=len, reverse=True):  # the long groups first, so workers finish together
            groups.put(batch)
        self.counts = {"done": 0, "failed": 0}
        self.ledger.write("run", task=self.task.name, model=self.llm.model, items=len(todo), workers=self.opts.workers, think=self.llm.think)
        self.say(f"{len(todo)} item(s) in {len(by_group)} group(s); model {self.llm.model}; {self.opts.workers} worker(s)")
        started = time.time()
        threads = [threading.Thread(target=self.worker, args=(groups, len(todo)), daemon=True) for _ in range(self.opts.workers)]
        for t in threads:
            t.start()
        for t in threads:
            while t.is_alive():
                t.join(0.5)
        self.ledger.write("run-end", task=self.task.name, seconds=round(time.time() - started, 1), **self.counts)
        self.say(f"pass finished in {int(time.time() - started)}s: {self.counts['done']} done, {self.counts['failed']} failed")
        return len(todo)


# ----------------------------------------------------------------------------- command line
def task_names() -> list[str]:
    out = []
    for p in sorted((HERE / "tasks").iterdir()):
        if p.name.startswith(("_", ".")):
            continue
        if p.suffix == ".py":
            out.append(p.stem.replace("_", "-"))
        elif (p / "__init__.py").exists():
            out.append(p.name.replace("_", "-"))
    return out


def load_task(name: str):
    stem = name.replace("-", "_")
    module, package = HERE / "tasks" / f"{stem}.py", HERE / "tasks" / stem / "__init__.py"
    path = module if module.exists() else package if package.exists() else None
    if path is None:
        raise SystemExit(f"no task {name!r}; `localloop.py tasks` lists them")
    search = [str(path.parent)] if path == package else None
    spec = importlib.util.spec_from_file_location(f"localloop_task_{stem}", path, submodule_search_locations=search)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.TASK


CONFIG_KEYS = {"task", "repo", "state_dir", "run"}


def read_config(path: Path) -> dict:
    """A run file: `task`, `repo` and `state_dir` at the top, and a [run] table of option defaults (dest names)."""
    with path.open("rb") as f:
        cfg = tomllib.load(f)
    unknown = set(cfg) - CONFIG_KEYS
    if unknown:
        raise SystemExit(f"{path}: unknown key(s) {sorted(unknown)}; the top level takes task, repo, state_dir and a [run] table")
    for key in ("repo", "state_dir"):
        if key in cfg:  # relative to the file, so a run file can travel with its repository
            cfg[key] = str((path.resolve().parent / Path(cfg[key]).expanduser()).resolve())
    return cfg


def state_dir(opts: argparse.Namespace, repo: Path, task: str) -> Path:
    if opts.state_dir:
        return Path(opts.state_dir)
    base = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
    return base / "localloop" / repo.name / task


def status(ledger: Ledger) -> int:
    events = ledger.read()
    if not events:
        print(f"no ledger at {ledger.path}")
        return 1
    latest: dict[str, dict] = {}
    for e in events:
        if e["event"] == "item":
            latest[e["item"]] = e
    calls = [e for e in events if e["event"] == "llm" and e.get("ok")]
    done = [e for e in latest.values() if e["result"] == "done"]
    failed = [e for e in latest.values() if e["result"] == "failed"]
    out_tok = sum(c["output_tokens"] for c in calls)
    eval_s = sum(c["eval_s"] + c["prompt_s"] for c in calls)
    spans = []  # wall time the loop was running, pass by pass
    start = None
    for e in events:
        if e["event"] == "run":
            start = e["t"]
        elif e["event"] == "run-end" and start is not None:
            spans.append((start, e["t"]))
            start = None
    if start is not None:
        spans.append((start, events[-1]["t"]))
    wall = sum(b - a for a, b in spans)
    print(f"ledger         {ledger.path}")
    print(f"items          {len(done)} done, {len(failed)} failed")
    if done:
        tries = [e.get("attempts", 1) for e in done]
        print(f"attempts       {sum(tries) / len(tries):.2f} per accepted item; {sum(1 for t in tries if t == 1)} accepted on the first draft")
    print(f"model calls    {len(calls)} answered, {sum(1 for e in events if e['event'] == 'llm' and not e.get('ok'))} unusable")
    print(f"tokens         {sum(c['prompt_tokens'] for c in calls):,} in, {out_tok:,} out")
    if calls and eval_s:
        print(f"speed          {out_tok / max(sum(c['eval_s'] for c in calls), 1e-9):.0f} output tokens a second while generating")
    if wall:
        print(f"GPU busy       {100 * eval_s / wall:.0f}% of {wall / 60:.0f} min of loop time")
        if done:
            print(f"throughput     {len(done) / (wall / 3600):.0f} accepted items an hour")
    kinds = sorted({e["kind"] for e in latest.values() if e.get("kind")})
    if kinds:
        print("by kind")
        for k in kinds:
            ok = sum(1 for e in done if e.get("kind") == k)
            bad = sum(1 for e in failed if e.get("kind") == k)
            print(f"  {k:30} {ok} done, {bad} failed")
    for e in sorted(failed, key=lambda e: e["item"]):
        why = "; ".join(e.get("problems", [])[:2]) or e.get("error", "")
        print(f"  failed  {e['item']}: {why[:200]}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Keep a small local model busy with long, checkable work on a repository.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tasks", help="list the tasks")
    parsers = {}
    for name, text in (("run", "work through a task"), ("status", "summarise a task's ledger"), ("selftest", "run a task's own checks on its worked examples")):
        p = sub.add_parser(name, help=text)
        p.add_argument("task", nargs="?", help="the task (default: the config file's)")
        p.add_argument("--config", type=Path, help="a run file (TOML): task, repo, state_dir and [run] option defaults")
        p.add_argument("--repo", type=Path, help="the repository to work on")
        p.add_argument("--state-dir", help="where the ledger lives (default: $XDG_STATE_HOME/localloop/<repo>/<task>)")
        parsers[name] = p
    p = parsers["run"]
    p.add_argument("--model", default=os.environ.get("LOCALLOOP_MODEL", DEFAULT_MODEL))
    p.add_argument("--url", default=os.environ.get("OLLAMA_HOST_URL", DEFAULT_URL))
    p.add_argument("--think", action="store_true", help="let the model think before it answers (slower)")
    p.add_argument("--start-cmd", default=None, help="a command that starts the model server when it is down")
    p.add_argument("--workers", type=int, default=2, help="items in flight at once (default 2: one drafting while one is checked)")
    p.add_argument("--llm-slots", type=int, default=1, help="requests sent to the server at once; match OLLAMA_NUM_PARALLEL (default 1)")
    p.add_argument("--attempts", type=int, default=4, help="drafts per item before it is recorded as failed (default 4)")
    p.add_argument("--num-ctx", type=int, default=0, help="context window to ask the server for, in tokens; smaller uses less GPU memory, so another model can stay loaded beside this one (default: the model's own setting)")
    p.add_argument("--only", action="append", help="work only on item ids matching this glob (repeatable)")
    p.add_argument("--limit", type=int, default=0, help="stop after this many items")
    p.add_argument("--dry-run", action="store_true", help="list what needs work and why; call no model")
    p.add_argument("--watch", type=int, default=0, metavar="SECONDS", help="after a pass, wait this long and look again")

    # The task and the config file decide which options exist, so read them before the real parse.
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("cmd", nargs="?")
    pre.add_argument("task", nargs="?")
    pre.add_argument("--config", type=Path)
    early, _ = pre.parse_known_args()
    cfg = read_config(early.config) if early.config and early.cmd in parsers else {}
    task_name = early.task if early.task in task_names() else cfg.get("task")
    if early.cmd in ("run", "selftest") and task_name:
        for name in ("run", "selftest"):
            load_task(task_name).add_arguments(parsers[name])  # a task may add its own options
    if early.cmd in parsers and cfg.get("run"):
        p = parsers[early.cmd]
        known = {a.dest for a in p._actions}
        if early.cmd == "run":
            unknown = set(cfg["run"]) - known
            if unknown:
                raise SystemExit(f"{early.config}: [run] has unknown option(s) {sorted(unknown)}; use the option names with underscores (num_ctx, start_cmd)")
        p.set_defaults(**{k: v for k, v in cfg["run"].items() if k in known})

    opts = ap.parse_args()
    if opts.cmd == "tasks":
        for name in task_names():
            t = load_task(name)
            print(f"{t.name:24} {t.summary}")
        return 0
    opts.task = opts.task or cfg.get("task")
    if not opts.task:
        ap.error("name a task, or give --config with a `task` key")
    repo_arg = opts.repo or cfg.get("repo")
    if not repo_arg:
        ap.error("give --repo, or --config with a `repo` key")
    repo = Path(repo_arg).expanduser().resolve()
    if not repo.is_dir():
        ap.error(f"the repository {repo} does not exist")
    opts.state_dir = opts.state_dir or cfg.get("state_dir")
    task_cls = load_task(opts.task)
    if opts.cmd == "selftest":
        task = task_cls(repo, opts)
        if not hasattr(task, "selftest"):
            print(f"{task_cls.name} has no selftest")
            return 0
        problems = task.prepare()
        for problem in problems:
            print(f"cannot start: {problem}", file=sys.stderr)
        return 1 if (problems or task.selftest()) else 0
    ledger = Ledger(state_dir(opts, repo, task_cls.name) / "ledger.jsonl")
    if opts.cmd == "status":
        return status(ledger)
    task = task_cls(repo, opts)
    engine = Engine(task, Ollama(opts.url, opts.model, opts.think, opts.start_cmd, opts.llm_slots, opts.num_ctx), ledger, opts)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: (engine.say("stopping after the items in flight"), engine.stop.set()))
    if not opts.dry_run:
        problems = task.prepare()
        if problems:
            for problem in problems:
                print(f"cannot start: {problem}", file=sys.stderr)
            return 2
    while True:
        engine.run_once()
        if not opts.watch or opts.dry_run or engine.stop.is_set():
            break
        engine.say(f"looking again in {opts.watch}s")
        if engine.stop.wait(opts.watch):
            break
    return 1 if engine.counts.get("failed") else 0


if __name__ == "__main__":
    sys.exit(main())
