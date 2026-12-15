#!/usr/bin/env python3
"""eval_runs — the model half of the eval runner (tools/evals.py): one headless call, which tells
"the model failed" from "there was no model to ask", and the row a finished run leaves in
_data/eval_runs.yml (ADR 0019, docs/AI-MODELS.md).

A model is asked through a RUNNER, and a run says which (ADR 0027 phase L3): the Claude Code CLI
(`claude -p`), the fleet-langchain kit's `local` tier for a single call to the node's pinned local
model (ADR 0024; tools/eval_local_ask.py), or a direct call to the node's model server (the merge
judge). `ask()` picks the runner from the model's provider in `ai_models.allowed`, so `--model
<a local pin>` reaches the node's model and never Anthropic's API. A run on a local model also
states the served digest, its turns, tokens, wall clock and the energy the node's GPU drew
(constitution § 30.4). Tests: tools/test_evals.py, tools/test_fleetcore_aimodels.py."""
from __future__ import annotations

import datetime as dt
import functools
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
EVALS_DIR = ROOT / "test" / "evals"
#: The recorded model runs: what `tools/dash ai switch` reads as proof that a role passes on a
#: model (ADR 0019, docs/AI-MODELS.md). This runner is its only writer.
RUNS_YML = ROOT / "_data" / "eval_runs.yml"
RUNS_HEADER = """\
# _data/eval_runs.yml — recorded eval runs (schema eval-runs/v1; ADR 0019, docs/AI-MODELS.md).
# WRITTEN ONLY by `python3 tools/evals.py run <role> --model <id> --record`. Never edit a row by
# hand: a row is the evidence that a role's eval set passed on a model, and `tools/dash ai switch`
# reads a switch as safe only from it. One row per model run, oldest first; the latest row for a
# role and a model decides. A row is proof only when `scope` is `all` (the whole set ran),
# `failed` is 0, `set` still matches the set in the tree and `under_test` still matches what the
# set tests (its prompt, step spec and caps). Cost is API-equivalent (estimate).
# A row may also say how the run ran (ADR 0027 L3): `runner`, the served `digest` of a local model,
# `turns`, `tokens`, `secs` and, on a node, `energy_wh` with its `energy_source`; a run on a local
# model carries `cost_source: local` and is $0 metered (constitution § 30.4).
"""


#: constitution § 10.7: every AI dollar figure this runner prints carries it
COST_LABEL = "API-equivalent (estimate)"


# --------------------------------------------------------------------------- #
# results
# --------------------------------------------------------------------------- #
@dataclass
class CaseResult:
    id: str
    passed: bool
    expected: dict
    actual: dict = field(default_factory=dict)
    detail: str = ""
    #: wall-clock and metered cost of the case, where the adapter measures them (a Phoenix experiment run's
    #: duration; cost labelled COST_LABEL, 0 for a local model)
    secs: float = 0.0
    usd: float = 0.0
    #: model calls and tokens of the case, where the runner reports them (ADR 0027 L3); 0 when it does not
    turns: int = 0
    tokens_in: int = 0
    tokens_out: int = 0

    def ran(self, how: dict) -> "CaseResult":
        """Take what one call measured (eval_runs.ask's `how`, JEV's Workspace.usage)."""
        self.turns += int(how.get("turns") or 0)
        self.tokens_in += int(how.get("input") or 0)
        self.tokens_out += int(how.get("output") or 0)
        self.secs = round(self.secs + float(how.get("secs") or 0), 1)
        return self


@dataclass
class RoleResult:
    role: str
    mode: str
    dry_run: bool = False
    model: str | None = None
    cost_usd: float = 0.0
    #: how the model was asked, with the runner's version (`claude-code 2.1.340`), and for a local model
    #: the manifest digest the node served and the energy its GPU drew meanwhile (eval_runs.EnergyMeter)
    runner: str | None = None
    digest: str | None = None
    energy_wh: float | None = None
    energy_source: str = ""
    errors: list[str] = field(default_factory=list)
    #: things a reader should know that are neither an error nor a case (where a run's files are, …)
    notes: list[str] = field(default_factory=list)
    cases: list[CaseResult] = field(default_factory=list)
    #: the set's cases by id, as loaded: what a Phoenix experiment records as its dataset (not in to_json)
    inputs: dict = field(default_factory=dict, repr=False)
    #: how many cases a ranked set needs to pass (its `min_pass`); None for a set that needs every case
    min_pass: int | None = None

    @property
    def passed(self) -> int:
        return sum(1 for c in self.cases if c.passed)

    @property
    def failed(self) -> int:
        return sum(1 for c in self.cases if not c.passed)

    @property
    def ok(self) -> bool:
        if self.errors:
            return False
        if self.min_pass is not None:
            return self.passed >= self.min_pass
        return self.failed == 0

    def to_json(self) -> dict:
        return {
            "role": self.role, "mode": self.mode, "dry_run": self.dry_run,
            "model": self.model, "cost_usd": round(self.cost_usd, 4), "cost_label": COST_LABEL,
            "passed": self.passed, "failed": self.failed, "min_pass": self.min_pass, "ok": self.ok,
            "errors": self.errors, "notes": self.notes,
            "how": how_it_ran(self),
            "cases": [asdict(c) for c in self.cases],
        }


def load_set(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: not a mapping")
    return data


def stopped(case_id: str, why, data: dict, res: RoleResult) -> str:
    return f"stopped at {case_id}: {why}; {len(data['cases']) - len(res.cases)} case(s) have no result"


class NoResult(RuntimeError):
    """The call ended before the model could answer: a spent usage window, a refused credential, a
    timeout. Capacity or plumbing, so it stops the run as an error and is never a failed case."""


def claude_json(argv: list[str]) -> dict:
    """The CLI's JSON envelope for one headless call. Running out of turns is the model's own
    failure to answer; any other error is NoResult."""
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=300, check=False)
    except subprocess.TimeoutExpired as exc:
        raise NoResult(f"claude did not finish in {exc.timeout:g}s") from exc
    try:
        envelope = json.loads(proc.stdout)
    except ValueError:
        envelope = {}
    envelope = envelope if isinstance(envelope, dict) else {}
    if envelope.get("subtype") == "error_max_turns":
        raise RuntimeError("the model used its one turn without answering")
    if proc.returncode != 0 or envelope.get("is_error") or not envelope:
        said = proc.stderr.strip() or str(envelope.get("result") or envelope.get("subtype") or "no JSON on stdout")
        raise NoResult(f"claude exited {proc.returncode}: {said[:200]}")
    return envelope


# --------------------------------------------------------------------------- #
# runners: how a model is asked, and what a run says about it (ADR 0027 L3)
# --------------------------------------------------------------------------- #
RUNNER_CLAUDE = "claude-code"          # the Claude Code CLI; on a local model, pointed at the node's Ollama
RUNNER_LANGCHAIN = "fleet-langchain"   # ADR 0024's adapter, its `local` tier: one call, no tool loop
RUNNER_OLLAMA = "ollama-chat"          # a direct /api/chat call to the node's model server
LOCAL_ASK = ROOT / "tools" / "eval_local_ask.py"
KIT_DIR = ROOT / "templates" / "langchain"
#: The Python that has fleet-langchain's `local` extra (langchain-core, langchain-ollama). The hub's
#: console virtualenv installs it (tools/console/requirements.txt); a node may keep a smaller one.
LANGCHAIN_PYTHON_VAR = "FLEET_LANGCHAIN_PYTHON"
ASK_TIMEOUT_S = 300


def provider_of(model: str | None, cfg: dict) -> str | None:
    """Which provider of `ai_models.allowed` lists the model: `anthropic`, `local`, …; None when none does."""
    allowed = (cfg.get("ai_models") or {}).get("allowed") or {}
    return next((str(p) for p, models in allowed.items() if model in (models or [])), None)


def langchain_python(env: dict | None = None) -> str:
    env = os.environ if env is None else env
    named = env.get(LANGCHAIN_PYTHON_VAR)
    if named:
        return str(Path(named).expanduser())
    console = ROOT / ".venv-console" / "bin" / "python"
    return str(console) if console.is_file() else sys.executable


@functools.lru_cache(maxsize=1)
def claude_version() -> str:
    """`claude --version` as `2.1.340`, or "" when it cannot be read: a runner's version is evidence, never
    a guess. Asked once a process, and not through `subprocess.run`, which is the seam of a model call."""
    try:
        with subprocess.Popen(["claude", "--version"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              stdin=subprocess.DEVNULL, text=True) as proc:
            out, _ = proc.communicate(timeout=60)
    except (OSError, subprocess.SubprocessError):
        return ""
    return (str(out or "").split() or [""])[0]


def claude_runner() -> str:
    return f"{RUNNER_CLAUDE} {claude_version()}".strip()


def server_version(endpoint: str, fetch=None) -> str:
    """The node's model server version (Ollama `/api/version`), or "" when it does not say."""
    def _get(url: str) -> dict:
        with urllib.request.urlopen(url, timeout=10) as resp:  # noqa: S310 - the pinned loopback endpoint
            return json.loads(resp.read() or b"{}")
    try:
        return str(((fetch or _get)(endpoint.rstrip("/") + "/api/version") or {}).get("version") or "")
    except (OSError, ValueError):
        return ""


def served_digest(endpoint: str, tag: str, fetch=None) -> str:
    """The manifest digest the node's model server reports for `tag` (`sha256:…`), or "" when it does not
    answer or does not serve it. Read at run time: a row records what was served, not what was pinned."""
    def _get(url: str) -> dict:
        with urllib.request.urlopen(url, timeout=10) as resp:  # noqa: S310 - the pinned loopback endpoint
            return json.loads(resp.read() or b"{}")
    try:
        tags = (fetch or _get)(endpoint.rstrip("/") + "/api/tags")
    except (OSError, ValueError):
        return ""
    digest = next((str(m.get("digest") or "") for m in (tags or {}).get("models") or [] if m.get("name") == tag), "")
    return f"sha256:{digest}" if digest and not digest.startswith("sha256:") else digest


def _n(raw, *keys: str) -> int:
    for key in keys:
        value = raw.get(key) if isinstance(raw, dict) else None
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return 0


def ask(prompt: str, model: str, cap: float, *, cfg: dict, system: str | None = None,
        extra_argv: tuple[str, ...] = (), env: dict | None = None) -> tuple[str, float, dict]:
    """One question, one answer: (text, cost in USD, how it ran). `how` is {"runner", "turns", "input",
    "output", "secs"}. The model's provider picks the runner: a `local` pin goes to the node's model
    through the fleet-langchain kit ($0 metered, no credential, the kit checks the served digest); any
    other id goes to `claude -p` with one turn and the dollar cap. NoResult when no model answered."""
    started = time.monotonic()
    if provider_of(model, cfg) == "local":
        request = {"prompt": prompt, "system": system, "model": model, "ai_models": cfg.get("ai_models") or {},
                   "timeout_s": ASK_TIMEOUT_S}
        run_env = dict(os.environ if env is None else env)
        run_env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(KIT_DIR), run_env.get("PYTHONPATH")]))
        try:
            proc = subprocess.run([langchain_python(run_env), str(LOCAL_ASK)], input=json.dumps(request),
                                  capture_output=True, text=True, timeout=ASK_TIMEOUT_S + 30, check=False, env=run_env)
        except subprocess.TimeoutExpired as exc:
            raise NoResult(f"the local model did not finish in {exc.timeout:g}s") from exc
        except OSError as exc:
            raise NoResult(f"the fleet-langchain runner could not start: {exc}") from exc
        try:
            reply = json.loads(proc.stdout) if proc.returncode == 0 else {}
        except ValueError:
            reply = {}
        if not isinstance(reply, dict) or "answer" not in reply:
            raise NoResult(f"the fleet-langchain runner exited {proc.returncode}: "
                           f"{(proc.stderr.strip() or 'no JSON on stdout')[:300]}")
        runs = [r for r in reply.get("runs") or [] if isinstance(r, dict)]
        how = {"runner": str(reply.get("runner") or RUNNER_LANGCHAIN), "turns": len(runs) or 1,
               "input": sum(_n(r.get("usage"), "input") for r in runs),
               "output": sum(_n(r.get("usage"), "output") for r in runs),
               "secs": round(time.monotonic() - started, 1)}
        return str(reply.get("answer") or "").strip(), 0.0, how
    argv = ["claude", "-p", prompt]
    if system:
        argv += ["--append-system-prompt", system]
    argv += ["--model", model, "--max-turns", "1", *extra_argv, "--max-budget-usd", f"{cap:.2f}",
             "--output-format", "json"]
    envelope = claude_json(argv)
    usage = envelope.get("usage") if isinstance(envelope.get("usage"), dict) else {}
    how = {"runner": RUNNER_CLAUDE, "turns": _n(envelope, "num_turns") or 1,
           "input": _n(usage, "input_tokens") + _n(usage, "cache_read_input_tokens")
           + _n(usage, "cache_creation_input_tokens"),
           "output": _n(usage, "output_tokens"), "secs": round(time.monotonic() - started, 1)}
    return str(envelope.get("result") or "").strip(), float(envelope.get("total_cost_usd") or 0), how


class EnergyMeter:
    """The energy the node's GPU drew while a local-model run ran (constitution § 30.4: electricity is
    measured and stated as energy beside the run). It samples the amdgpu hwmon board-power sensor once a
    second and integrates. That is the card alone: no CPU, memory, disks or supply loss (the CPU's RAPL
    counter is root-only here), so `source` says so and the figure is a floor, never the wall socket.
    `wh` is None where there is no sensor: an unknown is never written as zero."""

    SOURCE = ("GPU board power over the run (amdgpu hwmon, sampled at 1 Hz, idle draw included); "
              "excludes CPU, memory, disks and supply loss")

    def __init__(self, sensor: Path | None = None, interval: float = 1.0, clock=time.monotonic) -> None:
        self.sensor = sensor if sensor is not None else self.find()
        self.interval, self._clock = interval, clock
        self._joules, self._last, self._stop, self._thread = 0.0, None, threading.Event(), None

    @staticmethod
    def find(root: Path = Path("/sys/class/drm")) -> Path | None:
        """The discrete card's sensor: of the amdgpu power sensors, the one on the card with the most VRAM."""
        best: tuple[int, Path] | None = None
        for sensor in sorted(root.glob("card*/device/hwmon/hwmon*/power1_average")):
            try:
                if (sensor.parent / "name").read_text().strip() != "amdgpu":
                    continue
                vram = int((sensor.parents[2] / "mem_info_vram_total").read_text())
            except (OSError, ValueError):
                continue
            if best is None or vram > best[0]:
                best = (vram, sensor)
        return best[1] if best else None

    def sample(self) -> None:
        """One reading, in microwatts, integrated over the time since the last one."""
        now = self._clock()
        try:
            watts = int(self.sensor.read_text()) / 1e6
        except (OSError, ValueError, AttributeError):
            self._last = None
            return
        if self._last is not None:
            self._joules += watts * (now - self._last)
        self._last = now

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            self.sample()

    def __enter__(self) -> "EnergyMeter":
        if self.sensor is not None:
            self.sample()
            self._thread = threading.Thread(target=self._loop, name="energy-meter", daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        if self._thread is not None:
            self._stop.set()
            self._thread.join(timeout=5)
            self.sample()

    @property
    def wh(self) -> float | None:
        return round(self._joules / 3600, 2) if self.sensor is not None and self._last is not None else None


def how_it_ran(res) -> dict:
    """The part of a row that says how the run ran: the runner, the served digest, turns, tokens, wall
    clock and energy. Only what was measured: a key is absent, never zero, when the run did not say."""
    how: dict = {}
    if getattr(res, "runner", None):
        how["runner"] = res.runner
    if getattr(res, "digest", None):
        how["digest"] = res.digest
    turns = sum(int(getattr(c, "turns", 0) or 0) for c in res.cases)
    read = sum(int(getattr(c, "tokens_in", 0) or 0) for c in res.cases)
    wrote = sum(int(getattr(c, "tokens_out", 0) or 0) for c in res.cases)
    secs = sum(float(getattr(c, "secs", 0) or 0) for c in res.cases)
    if turns:
        how["turns"] = turns
    if read or wrote:
        how["tokens"] = {"input": read, "output": wrote}
    if secs:
        how["secs"] = round(secs, 1)
    if getattr(res, "energy_wh", None) is not None:
        how["energy_wh"] = res.energy_wh
        how["energy_source"] = res.energy_source
    return how


def record_runs(results: list, cfg: dict, *, path: Path | None = None, evals_dir: Path | None = None,
                today: str | None = None, instance: Path | None = None) -> list[str]:
    """Append one row per model run to _data/eval_runs.yml and say what was written. A dry run, a
    deterministic role and a run that stopped on an error leave no row: none of them is a result
    on a model. A run that took only some cases is recorded as a sample, which is never proof."""
    from fleetcore import aimodels  # the reader of this file owns the shape of a row

    path = RUNS_YML if path is None else path
    evals_dir = EVALS_DIR if evals_dir is None else evals_dir
    allowed = (cfg.get("ai_models") or {}).get("allowed") or {}
    today = today or dt.date.today().isoformat()
    rows, notes = [], []
    for res in results:
        if res.mode != "model" or res.dry_run or not res.model or res.errors or not res.cases:
            notes.append(f"not recorded: {res.role} ({'dry run' if res.dry_run else 'no model run to record'})")
            continue
        cases = evals_dir / res.role / "cases.yml"
        try:
            doc = yaml.safe_load(cases.read_text(encoding="utf-8"))
            ids = {c.get("id") for c in doc["cases"]}
        except (OSError, KeyError, TypeError, yaml.YAMLError):
            doc, ids = {}, set()
        ran = {c.id for c in res.cases}  # by id: one case asked three times is not three cases
        scope = aimodels.WHOLE_SET if ids and ran == ids else f"{len(ran)} of {len(ids)} cases"
        provider = next((str(p) for p, models in allowed.items() if res.model in (models or [])), None)
        how = how_it_ran(res)
        if provider == "local":   # $0 metered, and never summed with an API figure (constitution § 30.4)
            how["cost_source"] = "local"
        under_test = aimodels.tested(ROOT if instance is None else instance, doc)[0]
        rows.append(aimodels.run_record(res.role, res.model, provider, res.passed, res.failed, scope,
                                        aimodels.set_hash(cases), res.cost_usd, today, how=how, under_test=under_test))
        through = f" through {how['runner']}" if how.get("runner") else ""
        notes.append(f"recorded: {res.role} on {res.model}{through} ({scope}: {res.passed} passed, {res.failed} failed) → {path.name}")
    if rows:
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except OSError:
            doc = {}
        runs = [r for r in doc.get("runs") or [] if isinstance(r, dict)] if isinstance(doc, dict) else []
        body = yaml.safe_dump({"schema": aimodels.RUNS_SCHEMA, "runs": runs + rows}, sort_keys=False, allow_unicode=True, width=1000)
        path.write_text(RUNS_HEADER + body, encoding="utf-8")
    return notes
