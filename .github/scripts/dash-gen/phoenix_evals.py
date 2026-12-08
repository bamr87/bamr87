#!/usr/bin/env python3
"""
phoenix_evals — evaluators written back into Arize Phoenix, the hub's trace plane.

Phoenix holds every Claude Code span (project `claude-code-otel`, from the OTel
collector), but a span says what happened, not whether it was any good, and
nothing joined a run to what became of its output (ADR 0009). This module
writes that judgment back onto Phoenix's own objects, so its UI filters, sorts
and compares by it. Three families, all local and $0 — no GitHub write, no
hosted model:

  trace evaluators   CODE annotations on the live spans of one project:
                       tool_outcome      a tool execution succeeded or errored
                       llm_call          a model request was ok, retried or failed
                       context_pressure  prompt tokens over the model's window
                                         (a local pin's own context; the local
                                         tier's real-PR failure was autocompact
                                         thrash in a 32k window)
                       cache_reuse       the prompt's share served from cache
                     and one per session:
                       session_health    healthy / degraded / failing, from the
                                         session's tool errors, failed calls,
                                         compactions and peak context pressure
  outcome join       a JEV ledger row that recorded its Claude session id
                     (_data/jev_resolutions.yml `session`) → a session
                     annotation `jev_outcome`: what JEV did with that attempt
  experiments        an eval run (`tools/evals.py run <role> --phoenix`) → the
                     role's cases as a Phoenix dataset (`evals/<role>`, one
                     example per case id), the run as an experiment, each case
                     as a run with its evaluations (`pass`, each boolean the
                     adapter reports, and the merge-intent judge's verdict)

The LLM judge itself is tools/jev/judge.py (a role of the node's pinned local
model, § 30.3); its verdicts arrive here as experiment evaluations named
`merge_intent.shadow` until its eval set passes and a gated PR makes it active.

Every annotation is written with the same `identifier`
(observability.traces.evaluators.identifier), so Phoenix upserts it: a re-run
replaces the last verdict, never stacks a second. Settings:
_data/fleet.yml observability.traces.evaluators. Doc: docs/OBSERVABILITY.md
"Evaluators in Phoenix".

  dash-gen phoenix evaluate [--since 24h] [--project P] [--dry-run] [--json]
  (front door: tools/dash observe evaluate; console op observe-evaluate)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
FLEET_YML = ROOT / "_data" / "fleet.yml"
LEDGER = ROOT / "_data" / "jev_resolutions.yml"
COST_LABEL = "API-equivalent (estimate)"

#: The annotation configs Phoenix shows each evaluator's scale with. Created when missing and assigned
#: to the project; an existing config of the same name is left as it is (an operator may have tuned it).
CONFIGS = [
    {"name": "tool_outcome", "type": "CATEGORICAL", "optimization_direction": "MAXIMIZE",
     "description": "a tool execution succeeded or errored (claude_code.tool.execution)",
     "values": [{"label": "ok", "score": 1}, {"label": "error", "score": 0}]},
    {"name": "llm_call", "type": "CATEGORICAL", "optimization_direction": "MAXIMIZE",
     "description": "a model request was ok, needed a retry, or failed (claude_code.llm_request)",
     "values": [{"label": "ok", "score": 1}, {"label": "retried", "score": 0.5}, {"label": "failed", "score": 0}]},
    {"name": "context_pressure", "type": "CONTINUOUS", "optimization_direction": "MINIMIZE",
     "description": "prompt tokens (input + cache read + cache write) over the model's context window",
     "lower_bound": 0, "upper_bound": 1},
    {"name": "cache_reuse", "type": "CONTINUOUS", "optimization_direction": "MAXIMIZE",
     "description": "the share of the prompt served from the prompt cache", "lower_bound": 0, "upper_bound": 1},
    {"name": "session_health", "type": "CATEGORICAL", "optimization_direction": "MAXIMIZE",
     "description": "a session's tool errors, failed calls, compactions and peak context pressure, in one verdict",
     "values": [{"label": "healthy", "score": 1}, {"label": "degraded", "score": 0.5},
                {"label": "failing", "score": 0}]},
    {"name": "jev_outcome", "type": "CATEGORICAL", "optimization_direction": "MAXIMIZE",
     "description": "what JEV did with this conflict attempt (_data/jev_resolutions.yml)",
     "values": [{"label": "resolved", "score": 1}, {"label": "shadow-pass", "score": 1},
                {"label": "failed", "score": 0}, {"label": "shadow-fail", "score": 0},
                {"label": "escalated"}, {"label": "dry-run"}]},
    {"name": "merge_intent", "type": "CATEGORICAL", "optimization_direction": "MAXIMIZE",
     "description": "the local-model judge: did a conflict resolution keep both sides' changes (tools/jev/judge.py)",
     "values": [{"label": "keeps_both", "score": 1}, {"label": "drops_a_side", "score": 0}, {"label": "unclear"}]},
    {"name": "merge_intent.shadow", "type": "CATEGORICAL", "optimization_direction": "MAXIMIZE",
     "description": "the merge-intent judge while in shadow (§ 30.3): recorded, never a grade",
     "values": [{"label": "keeps_both", "score": 1}, {"label": "drops_a_side", "score": 0}, {"label": "unclear"}]},
]
OUTCOME_SCORE = {"resolved": 1.0, "shadow-pass": 1.0, "failed": 0.0, "shadow-fail": 0.0}


# --------------------------------------------------------------------------- #
# settings
# --------------------------------------------------------------------------- #
def load_fleet(path: Path = FLEET_YML) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def settings(fleet: dict) -> dict:
    """`observability.traces.evaluators` with its endpoint and the context window of every model it knows.
    The server-side address comes from PHOENIX_COLLECTOR_ENDPOINT when set (the console and devenv set it
    to the sibling service), else the contract's loopback endpoint; the UI link from PHOENIX_UI_URL."""
    traces = ((fleet.get("observability") or {}).get("traces") or {})
    ev = dict(traces.get("evaluators") or {})
    if not ev:
        raise ValueError("_data/fleet.yml observability.traces.evaluators is missing")
    contract = str(traces.get("endpoint") or "http://127.0.0.1:6006").rstrip("/")
    ev["endpoint"] = (os.environ.get("PHOENIX_COLLECTOR_ENDPOINT") or contract).rstrip("/")
    ev["ui"] = (os.environ.get("PHOENIX_UI_URL") or contract).rstrip("/")
    windows = {str(m): int(spec["context"]) for m, spec in
               (((fleet.get("ai_models") or {}).get("local")) or {}).items() if (spec or {}).get("context")}
    ev["windows"] = windows
    for key in ("window_hours", "max_spans", "context_window", "thrash_compactions"):
        ev[key] = int(ev.get(key) or 0)
        if ev[key] <= 0:
            raise ValueError(f"observability.traces.evaluators.{key} must be a positive integer")
    pressure = ev.get("context_pressure") or {}
    ev["high"], ev["overflow"] = float(pressure.get("high", 0.6)), float(pressure.get("overflow", 0.9))
    ev["identifier"] = str(ev.get("identifier") or "fleet-evaluators")
    ev["project"] = str(ev.get("project") or "claude-code-otel")
    return ev


# --------------------------------------------------------------------------- #
# the Phoenix REST client (stdlib only)
# --------------------------------------------------------------------------- #
class PhoenixError(RuntimeError):
    pass


class Phoenix:
    """The few calls this module makes, against Phoenix's /v1 REST API. `opener(request, timeout)` is a
    seam tests replace; PHOENIX_API_KEY is sent as a bearer token when Phoenix runs with authentication."""

    def __init__(self, base: str, *, api_key: str | None = None, timeout: float = 20.0, opener=None):
        self.base = base.rstrip("/")
        self.api_key = api_key if api_key is not None else os.environ.get("PHOENIX_API_KEY")
        self.timeout = timeout
        self.opener = opener or (lambda req, timeout: urllib.request.urlopen(req, timeout=timeout))

    def request(self, method: str, path: str, body=None, query: dict | None = None):
        url = self.base + path
        if query:
            url += "?" + urllib.parse.urlencode({k: v for k, v in query.items() if v is not None}, doseq=True)
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with self.opener(req, self.timeout) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300] if hasattr(exc, "read") else ""
            raise PhoenixError(f"{method} {path} answered {exc.code}: {detail}") from None
        except (urllib.error.URLError, OSError) as exc:
            raise PhoenixError(f"{method} {path}: Phoenix is not reachable at {self.base} ({exc})") from None
        return json.loads(raw) if raw.strip() else {}

    def spans(self, project: str, start: str, end: str, limit: int, names: list[str] | None = None) -> list[dict]:
        out, cursor = [], None
        while len(out) < limit:
            page = self.request("GET", f"/v1/projects/{urllib.parse.quote(project, safe='')}/spans",
                                query={"start_time": start, "end_time": end, "cursor": cursor,
                                       "limit": min(1000, limit - len(out)), "name": names or None})
            out += page.get("data") or []
            cursor = page.get("next_cursor")
            if not cursor:
                break
        return out[:limit]

    def annotate(self, kind: str, rows: list[dict], batch: int = 500) -> int:
        """POST span, trace or session annotations, `batch` at a time; returns how many were sent."""
        if kind not in ("span", "trace", "session"):
            raise ValueError(kind)
        for i in range(0, len(rows), batch):
            self.request("POST", f"/v1/{kind}_annotations", {"data": rows[i:i + batch]}, query={"sync": "true"})
        return len(rows)

    def session_exists(self, session_id: str) -> bool:
        try:
            self.request("GET", f"/v1/sessions/{urllib.parse.quote(session_id, safe='')}")
            return True
        except PhoenixError as exc:
            if " 404" in str(exc) or "answered 404" in str(exc):
                return False
            raise

    def ensure_configs(self, project: str, configs: list[dict] = CONFIGS) -> list[str]:
        """Create each missing annotation config and assign every one to the project; returns those created."""
        have, cursor = {}, None
        while True:
            page = self.request("GET", "/v1/annotation_configs", query={"cursor": cursor, "limit": 100})
            for c in page.get("data") or []:
                have[c.get("name")] = c.get("id")
            cursor = page.get("next_cursor")
            if not cursor:
                break
        created = []
        for cfg in configs:
            if cfg["name"] not in have:
                res = self.request("POST", "/v1/annotation_configs", cfg)
                have[cfg["name"]] = (res.get("data") or {}).get("id")
                created.append(cfg["name"])
            self.request("PUT", f"/v1/projects/{urllib.parse.quote(project, safe='')}/annotation_configs/"
                                f"{urllib.parse.quote(cfg['name'], safe='')}")
        return created

    # -- datasets and experiments ------------------------------------------------ #
    def dataset_id(self, name: str) -> str | None:
        for d in self.request("GET", "/v1/datasets", query={"name": name, "limit": 10}).get("data") or []:
            if d.get("name") == name:
                return d.get("id")
        return None

    def upload_dataset(self, name: str, description: str, inputs: list, outputs: list, metadata: list,
                       example_ids: list[str]) -> dict:
        action = "update" if self.dataset_id(name) else "create"
        body = {"action": action, "name": name, "description": description, "inputs": inputs,
                "outputs": outputs, "metadata": metadata, "example_ids": example_ids}
        return (self.request("POST", "/v1/datasets/upload", body, query={"sync": "true"}) or {}).get("data") or {}

    def examples(self, dataset_id: str) -> list[dict]:
        return ((self.request("GET", f"/v1/datasets/{dataset_id}/examples") or {}).get("data") or {}).get("examples") or []

    def create_experiment(self, dataset_id: str, name: str, description: str, metadata: dict) -> dict:
        body = {"name": name, "description": description, "metadata": metadata, "repetitions": 1}
        return (self.request("POST", f"/v1/datasets/{dataset_id}/experiments", body) or {}).get("data") or {}

    def create_run(self, experiment_id: str, example_id: str, output, start: str, end: str,
                   error: str | None = None) -> str:
        body = {"dataset_example_id": example_id, "output": output, "repetition_number": 1,
                "start_time": start, "end_time": end, "error": error}
        return ((self.request("POST", f"/v1/experiments/{experiment_id}/runs", body) or {}).get("data") or {})["id"]

    def evaluate_run(self, run_id: str, name: str, kind: str, result: dict, start: str, end: str,
                     metadata: dict | None = None) -> None:
        body = {"experiment_run_id": run_id, "name": name, "annotator_kind": kind, "start_time": start,
                "end_time": end, "result": result, "metadata": metadata or {}}
        self.request("POST", "/v1/experiment_evaluations", body)


# --------------------------------------------------------------------------- #
# pure: the trace evaluators
# --------------------------------------------------------------------------- #
def _attrs(span: dict) -> dict:
    return span.get("attributes") or {}


def _truthy(value) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    return None


def _int(value) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _sid(span: dict) -> str:
    return str((span.get("context") or {}).get("span_id") or span.get("span_id") or "")


def prompt_tokens(a: dict) -> int:
    """Claude Code's input_tokens EXCLUDE the cache: the prompt is the three-way sum (docs/OBSERVABILITY.md)."""
    return _int(a.get("input_tokens")) + _int(a.get("cache_read_tokens")) + _int(a.get("cache_creation_tokens"))


def window_for(model: str, ev: dict) -> int:
    return int((ev.get("windows") or {}).get(model) or ev["context_window"])


def tool_outcome(span: dict) -> dict | None:
    if span.get("name") != "claude_code.tool.execution":
        return None
    a = _attrs(span)
    ok = _truthy(a.get("success"))
    if ok is None:
        return None
    if ok:
        return {"label": "ok", "score": 1.0, "explanation": f"{a.get('tool_name') or 'tool'} succeeded"}
    why = a.get("error_class") or a.get("error.type") or a.get("error") or "no error class recorded"
    return {"label": "error", "score": 0.0, "explanation": str(why)[:300]}


def llm_call(span: dict) -> dict | None:
    if span.get("name") != "claude_code.llm_request":
        return None
    a = _attrs(span)
    ok, attempt = _truthy(a.get("success")), _int(a.get("attempt")) or 1
    if ok is False:
        return {"label": "failed", "score": 0.0,
                "explanation": f"the request failed (attempt {attempt}, stop {a.get('stop_reason') or '?'})"}
    if attempt > 1:
        return {"label": "retried", "score": 0.5, "explanation": f"succeeded on attempt {attempt}"}
    return {"label": "ok", "score": 1.0, "explanation": f"one attempt, stop {a.get('stop_reason') or '?'}"}


def context_pressure(span: dict, ev: dict) -> dict | None:
    if span.get("name") != "claude_code.llm_request":
        return None
    a = _attrs(span)
    prompt, model = prompt_tokens(a), str(a.get("model") or "")
    if prompt <= 0:
        return None
    window = window_for(model, ev)
    frac = round(prompt / window, 4)
    label = "overflow" if frac >= ev["overflow"] else "high" if frac >= ev["high"] else "ok"
    return {"label": label, "score": frac,
            "explanation": f"{prompt} prompt tokens of {model or 'the model'}'s {window}-token window"}


def cache_reuse(span: dict) -> dict | None:
    if span.get("name") != "claude_code.llm_request":
        return None
    a = _attrs(span)
    prompt = prompt_tokens(a)
    if prompt <= 0:
        return None
    share = round(_int(a.get("cache_read_tokens")) / prompt, 4)
    return {"label": "high" if share >= 0.5 else "low", "score": share,
            "explanation": f"{_int(a.get('cache_read_tokens'))} of {prompt} prompt tokens read from the cache"}


SPAN_EVALUATORS = (("tool_outcome", lambda s, ev: tool_outcome(s)), ("llm_call", lambda s, ev: llm_call(s)),
                   ("context_pressure", context_pressure), ("cache_reuse", lambda s, ev: cache_reuse(s)))


def session_health(spans: list[dict], ev: dict) -> dict:
    """One verdict for a session from its spans in the window. failing: autocompact thrash (at least
    `thrash_compactions` compactions), a request at overflow pressure, or three failed requests. degraded:
    a failed request, high pressure, or a quarter of four or more tool calls in error. healthy otherwise."""
    tools = [tool_outcome(s) for s in spans]
    tools = [t for t in tools if t]
    calls = [s for s in spans if s.get("name") == "claude_code.llm_request"]
    failed = sum(1 for s in calls if (llm_call(s) or {}).get("label") == "failed")
    retried = sum(1 for s in calls if (llm_call(s) or {}).get("label") == "retried")
    compactions = sum(1 for s in calls if str(_attrs(s).get("query_source_safe") or "") == "compact")
    pressures = [p["score"] for p in (context_pressure(s, ev) for s in calls) if p]
    peak = max(pressures, default=0.0)
    errors = sum(1 for t in tools if t["label"] == "error")
    models = sorted({str(_attrs(s).get("model")) for s in calls if _attrs(s).get("model")})
    facts = (f"{len(calls)} requests ({failed} failed, {retried} retried), {compactions} compactions, "
             f"peak context {peak:.0%}, {errors}/{len(tools)} tool errors; model {', '.join(models) or '?'}")
    if compactions >= ev["thrash_compactions"] or peak >= ev["overflow"] or failed >= 3:
        return {"label": "failing", "score": 0.0, "explanation": facts}
    if failed or peak >= ev["high"] or (len(tools) >= 4 and errors / len(tools) >= 0.25):
        return {"label": "degraded", "score": 0.5, "explanation": facts}
    return {"label": "healthy", "score": 1.0, "explanation": facts}


def span_annotations(spans: list[dict], ev: dict) -> list[dict]:
    rows = []
    for span in spans:
        sid = _sid(span)
        if not sid:
            continue
        for name, fn in SPAN_EVALUATORS:
            result = fn(span, ev)
            if result:
                rows.append({"span_id": sid, "name": name, "annotator_kind": "CODE", "result": result,
                             "identifier": ev["identifier"], "metadata": {"evaluator": "phoenix_evals"}})
    return rows


def session_annotations(spans: list[dict], ev: dict) -> list[dict]:
    by_session: dict[str, list[dict]] = defaultdict(list)
    for span in spans:
        sess = str(_attrs(span).get("session.id") or "")
        if sess:
            by_session[sess].append(span)
    return [{"session_id": sess, "name": "session_health", "annotator_kind": "CODE",
             "result": session_health(group, ev), "identifier": ev["identifier"],
             "metadata": {"evaluator": "phoenix_evals", "spans": len(group)}}
            for sess, group in sorted(by_session.items())]


# --------------------------------------------------------------------------- #
# pure: the outcome join (JEV ledger → session annotations)
# --------------------------------------------------------------------------- #
def jev_rows(path: Path = LEDGER) -> list[dict]:
    if not path.is_file():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [r for r in data.get("resolutions") or [] if isinstance(r, dict) and r.get("session")]


def outcome_annotation(row: dict, ev: dict) -> dict:
    outcome = str(row.get("outcome") or "")
    meta = {k: row.get(k) for k in ("repo", "pr", "tier", "model", "date", "files", "lines", "cost_source")
            if row.get(k) not in (None, "")}
    meta["cost_usd"] = row.get("cost_usd", 0.0)
    meta["cost_label"] = COST_LABEL
    return {"session_id": str(row["session"]), "name": "jev_outcome", "annotator_kind": "CODE",
            "result": {"label": outcome, "score": OUTCOME_SCORE.get(outcome),
                       "explanation": f"{row.get('repo')}#{row.get('pr')} {row.get('tier')}: "
                                      f"{str(row.get('reason') or '')[:400]}"},
            "identifier": ev["identifier"], "metadata": meta}


# --------------------------------------------------------------------------- #
# experiments: one eval run → a Phoenix experiment
# --------------------------------------------------------------------------- #
def _iso(t: dt.datetime) -> str:
    return t.astimezone(dt.UTC).isoformat()


def _git_head() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              timeout=10, stdin=subprocess.DEVNULL).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def case_evaluations(case: dict) -> list[tuple[str, str, dict, dict]]:
    """(name, annotator_kind, result, metadata) for one case result: `pass`, every boolean the adapter put in
    `actual`, and the judge's verdict when the adapter attached one (`actual.judge`)."""
    actual = case.get("actual") or {}
    evals = [("pass", "CODE", {"label": "pass" if case.get("passed") else "fail",
                               "score": 1.0 if case.get("passed") else 0.0,
                               "explanation": str(case.get("detail") or "")[:500] or None}, {})]
    for key, value in actual.items():
        if isinstance(value, bool):
            evals.append((key, "CODE", {"label": str(value).lower(), "score": 1.0 if value else 0.0}, {}))
    judge = actual.get("judge")
    if isinstance(judge, dict) and judge.get("label"):
        evals.append((str(judge.get("name") or "merge_intent"), "LLM",
                      {"label": judge["label"], "score": judge.get("score"),
                       "explanation": str(judge.get("explanation") or judge.get("error") or "")[:500] or None},
                      {"model": judge.get("model"), "decided_by": judge.get("decided_by"),
                       "status": judge.get("status")}))
    return evals


def log_experiment(phx: Phoenix, role: str, result: dict, inputs: dict[str, dict], *, ui: str,
                   started: dt.datetime | None = None) -> str:
    """Record one role's run (RoleResult.to_json()) as a Phoenix experiment; returns the UI address.
    The dataset is the set's cases (example id = case id), refreshed in place on every run, so every
    experiment of a role compares over the same examples."""
    cases = result.get("cases") or []
    ids = [c["id"] for c in cases if c["id"] in inputs]
    if not ids:
        raise PhoenixError(f"{role}: no case to record")
    name = f"evals/{role}"
    up = phx.upload_dataset(
        name, f"The {role} eval set (test/evals/{role}/cases.yml), one example per case id.",
        inputs=[inputs[i].get("input") or {} for i in ids], outputs=[inputs[i].get("expected") or {} for i in ids],
        metadata=[{"case": i, "source": inputs[i].get("source"), "pass": inputs[i].get("pass")} for i in ids],
        example_ids=ids)
    dataset_id = up.get("dataset_id") or phx.dataset_id(name)
    if not dataset_id:
        raise PhoenixError(f"Phoenix did not return a dataset id for {name}")
    examples = phx.examples(dataset_id)
    by_case = {}
    for ex in examples:
        # `id` is the stable public id this upload gave the example (the case id); an experiment run is
        # filed against the example's GlobalID, `node_id` (a public id there is a 500 from Phoenix).
        key = (ex.get("metadata") or {}).get("case") or ex.get("id")
        by_case[str(key)] = ex.get("node_id") or ex["id"]
    model = result.get("model") or result.get("mode") or "?"
    now = started or dt.datetime.now(dt.UTC)
    exp = phx.create_experiment(
        dataset_id, f"{role} · {model} · {now:%Y-%m-%d %H:%M}Z",
        f"tools/evals.py run {role}: {result.get('passed')} passed, {result.get('failed')} failed",
        {"role": role, "model": model, "mode": result.get("mode"), "passed": result.get("passed"),
         "failed": result.get("failed"), "cost_usd": result.get("cost_usd"), "cost_label": COST_LABEL,
         "git_head": _git_head()})
    clock = now
    for case in cases:
        example = by_case.get(case["id"])
        if not example:
            continue
        start = clock
        clock = clock + dt.timedelta(seconds=float(case.get("secs") or 0.0))
        output = {"passed": case.get("passed"), "actual": case.get("actual") or {}, "detail": case.get("detail")}
        run_id = phx.create_run(exp["id"], example, output, _iso(start), _iso(clock))
        for name_, kind, res, meta in case_evaluations(case):
            phx.evaluate_run(run_id, name_, kind, {k: v for k, v in res.items() if v is not None},
                             _iso(start), _iso(clock), meta)
    return f"{ui}/datasets/{dataset_id}/experiments"


# --------------------------------------------------------------------------- #
# the evaluate command
# --------------------------------------------------------------------------- #
_SINCE = re.compile(r"^(\d+)([hd])$")


def window(since: str | None, ev: dict, now: dt.datetime | None = None) -> tuple[str, str]:
    now = now or dt.datetime.now(dt.UTC)
    hours = ev["window_hours"]
    if since:
        m = _SINCE.match(since.strip())
        if not m:
            raise ValueError(f"--since takes <n>h or <n>d, not {since!r}")
        hours = int(m.group(1)) * (24 if m.group(2) == "d" else 1)
    if hours > 24 * 30:
        raise ValueError("--since is at most 30d")
    return _iso(now - dt.timedelta(hours=hours)), _iso(now)


def evaluate(args, fleet: dict | None = None, phx: Phoenix | None = None) -> dict:
    ev = settings(fleet or load_fleet())
    project = args.project or ev["project"]
    phx = phx or Phoenix(ev["endpoint"])
    start, end = window(args.since, ev)
    spans = phx.spans(project, start, end, ev["max_spans"])
    span_rows, session_rows = span_annotations(spans, ev), session_annotations(spans, ev)
    outcome_rows, unmatched = [], 0
    for row in jev_rows(Path(args.ledger) if args.ledger else LEDGER):
        if phx.session_exists(str(row["session"])):
            outcome_rows.append(outcome_annotation(row, ev))
        else:
            unmatched += 1
    summary = {"project": project, "window": [start, end], "spans": len(spans),
               "span_annotations": len(span_rows), "session_annotations": len(session_rows),
               "jev_outcomes": len(outcome_rows), "jev_rows_without_a_phoenix_session": unmatched,
               "labels": _label_counts(span_rows + session_rows + outcome_rows), "dry_run": bool(args.dry_run),
               "ui": f"{ev['ui']}/projects"}
    if args.dry_run:
        return summary
    summary["configs_created"] = phx.ensure_configs(project)
    phx.annotate("span", span_rows)
    phx.annotate("session", session_rows + outcome_rows)
    return summary


def _label_counts(rows: list[dict]) -> dict:
    out: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in rows:
        out[r["name"]][str((r.get("result") or {}).get("label"))] += 1
    return {k: dict(v) for k, v in sorted(out.items())}


def render(summary: dict) -> str:
    lines = [f"phoenix evaluate: {summary['spans']} spans in {summary['project']} "
             f"({summary['window'][0][:16]} → {summary['window'][1][:16]}){' — dry run, nothing written' if summary['dry_run'] else ''}",
             f"  {summary['span_annotations']} span annotations, {summary['session_annotations']} session_health, "
             f"{summary['jev_outcomes']} jev_outcome ({summary['jev_rows_without_a_phoenix_session']} ledger rows "
             "with a session id not in Phoenix)"]
    for name, labels in summary["labels"].items():
        lines.append(f"  {name:18} " + ", ".join(f"{k} {v}" for k, v in sorted(labels.items())))
    if summary.get("configs_created"):
        lines.append(f"  created annotation configs: {', '.join(summary['configs_created'])}")
    lines.append(f"  open {summary['ui']}")
    return "\n".join(lines)


def add_arguments(p: argparse.ArgumentParser) -> None:
    sub = p.add_subparsers(dest="phoenix_cmd", required=True)
    e = sub.add_parser("evaluate", help="run the trace evaluators and the JEV outcome join; write the annotations")
    e.add_argument("--since", help="look-back, <n>h or <n>d (default observability.traces.evaluators.window_hours)")
    e.add_argument("--project", help="the Phoenix project (default observability.traces.evaluators.project)")
    e.add_argument("--ledger", help="a JEV ledger other than _data/jev_resolutions.yml")
    e.add_argument("--dry-run", action="store_true", help="read and judge, write nothing")
    e.add_argument("--json", action="store_true")
    p.set_defaults(func=main)


def main(args: argparse.Namespace) -> int:
    try:
        summary = evaluate(args)
    except (PhoenixError, ValueError) as exc:
        print(f"phoenix evaluate: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2) if args.json else render(summary))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="phoenix_evals", description=__doc__.split("\n\n")[0])
    add_arguments(ap)
    parsed = ap.parse_args()
    sys.exit(parsed.func(parsed))
