#!/usr/bin/env python3
"""
Fixture tests for phoenix_evals.py — the evaluators written back into Phoenix.

Offline: spans are literals and Phoenix is a fake that records every request,
so these run in CI with no Phoenix up. Each test is a sensor for one way the
evaluators could mislead quietly:

  * a local model's 32k window read as a hosted model's 1M (or the reverse),
    so context pressure says "ok" for the session that thrashed;
  * the autocompact thrash the local tier died of on real PRs not read as failing;
  * a re-run stacking a second copy of every annotation (no upsert identifier);
  * a JEV row joined to a session Phoenix does not have (a 4xx that fails the run);
  * an experiment run filed against the example's public id (Phoenix answers 500).

    python3 .github/scripts/dash-gen/test_phoenix_evals.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import phoenix_evals as pe  # noqa: E402

FLEET = {
    "ai_models": {"local": {"qwen3-8b-cc": {"context": 32768}}},
    "observability": {"traces": {"endpoint": "http://127.0.0.1:6006", "evaluators": {
        "project": "claude-code-otel", "window_hours": 24, "max_spans": 5000, "identifier": "fleet-evaluators",
        "context_window": 1000000, "context_pressure": {"high": 0.6, "overflow": 0.9},
        "thrash_compactions": 3}}},
}
EV = pe.settings(FLEET)


def span(name: str, sid: str, session: str = "s1", **attrs) -> dict:
    return {"name": name, "context": {"span_id": sid, "trace_id": "t" * 32},
            "attributes": {"session.id": session, **attrs}}


def llm(sid: str, model: str, prompt: int, cache_read: int = 0, session: str = "s1", **kw) -> dict:
    attrs = {"model": model, "input_tokens": prompt - cache_read, "cache_read_tokens": cache_read,
             "cache_creation_tokens": 0, "success": True, "attempt": 1, **kw}
    return span("claude_code.llm_request", sid, session, **attrs)


class FakePhoenix(pe.Phoenix):
    """Records every request; answers the few reads the module makes."""

    def __init__(self, spans=(), sessions=(), datasets=None, configs=()):
        super().__init__("http://phoenix.test")
        self.calls: list[tuple[str, str, object, dict]] = []
        self._spans, self._sessions = list(spans), set(sessions)
        self._datasets = dict(datasets or {})
        self._configs = list(configs)

    def request(self, method, path, body=None, query=None):
        self.calls.append((method, path, body, query or {}))
        if path.endswith("/spans"):
            return {"data": self._spans, "next_cursor": None}
        if path.startswith("/v1/sessions/"):
            if path.rsplit("/", 1)[1] in self._sessions:
                return {"data": {}}
            raise pe.PhoenixError(f"GET {path} answered 404: not found")
        if path == "/v1/annotation_configs" and method == "GET":
            return {"data": [{"name": n, "id": f"cfg-{n}"} for n in self._configs], "next_cursor": None}
        if path == "/v1/annotation_configs" and method == "POST":
            return {"data": {"id": f"cfg-{body['name']}"}}
        if path == "/v1/datasets":
            name = (query or {}).get("name")
            return {"data": [{"name": name, "id": self._datasets[name]}] if name in self._datasets else []}
        if path == "/v1/datasets/upload":
            self._datasets[body["name"]] = "DS1"
            return {"data": {"dataset_id": "DS1", "version_id": "V1"}}
        if path.endswith("/examples"):
            return {"data": {"examples": [{"id": "case-a", "node_id": "RXhhbXBsZTox", "metadata": {"case": "case-a"}},
                                          {"id": "case-b", "node_id": "RXhhbXBsZToy", "metadata": {"case": "case-b"}}]}}
        if path.endswith("/experiments") and method == "POST":
            return {"data": {"id": "EXP1"}}
        if path.endswith("/runs"):
            return {"data": {"id": f"RUN-{body['dataset_example_id']}"}}
        return {}

    def posted(self, path: str) -> list:
        return [b for m, p, b, _ in self.calls if m == "POST" and p == path]


def test_settings_read_the_contract_and_the_local_windows():
    assert EV["windows"] == {"qwen3-8b-cc": 32768} and EV["context_window"] == 1000000
    assert EV["identifier"] == "fleet-evaluators" and EV["endpoint"] == "http://127.0.0.1:6006"
    bad = json.loads(json.dumps(FLEET))
    bad["observability"]["traces"]["evaluators"]["max_spans"] = 0
    try:
        pe.settings(bad)
    except ValueError:
        return
    raise AssertionError("a zero read cap must be refused")


def test_the_hub_contract_has_evaluators():
    ev = pe.settings(pe.load_fleet())
    assert ev["project"] == "claude-code-otel" and ev["thrash_compactions"] >= 2
    assert ev["context_window"] == 1_000_000, "every allowed hosted model has a 1M window"


def test_context_pressure_uses_the_local_pin_not_the_hosted_window():
    local = pe.context_pressure(llm("a", "qwen3-8b-cc", 30000), EV)
    hosted = pe.context_pressure(llm("b", "claude-opus-5-5", 30000), EV)
    assert local["label"] == "overflow" and local["score"] > 0.9, local
    assert hosted["label"] == "ok" and hosted["score"] == 0.03, hosted
    assert pe.context_pressure(span("claude_code.tool.execution", "c"), EV) is None


def test_the_prompt_counts_the_cache_both_ways():
    a = {"input_tokens": 10, "cache_read_tokens": 900, "cache_creation_tokens": 90}
    assert pe.prompt_tokens(a) == 1000
    reuse = pe.cache_reuse(llm("a", "claude-opus-5-5", 1000, cache_read=900))
    assert reuse["label"] == "high" and reuse["score"] == 0.9


def test_tool_and_call_outcomes():
    ok = pe.tool_outcome(span("claude_code.tool.execution", "t1", success="true", tool_name="Read"))
    bad = pe.tool_outcome(span("claude_code.tool.execution", "t2", success=False, error_class="ENOENT"))
    assert ok["label"] == "ok" and bad == {"label": "error", "score": 0.0, "explanation": "ENOENT"}
    assert pe.llm_call(llm("l1", "m", 10))["label"] == "ok"
    assert pe.llm_call(llm("l2", "m", 10, attempt=3))["label"] == "retried"
    failed = llm("l3", "m", 10)
    failed["attributes"]["success"] = "false"
    assert pe.llm_call(failed)["label"] == "failed"


def test_autocompact_thrash_reads_as_failing_even_at_low_peak_pressure():
    """The local tier's real-PR failure: 3+ compactions in a handful of requests, each compaction having
    just emptied the window, so the peak never looked high."""
    calls = [llm(f"c{i}", "qwen3-8b-cc", 8000, query_source_safe="compact" if i % 2 else "main") for i in range(7)]
    verdict = pe.session_health(calls, EV)
    assert verdict["label"] == "failing" and "3 compactions" in verdict["explanation"], verdict
    healthy = pe.session_health([llm("h1", "claude-opus-5-5", 50000)], EV)
    assert healthy["label"] == "healthy", healthy
    degraded = pe.session_health([llm("d1", "claude-opus-5-5", 700000)], EV)
    assert degraded["label"] == "degraded", "70% of the window is high pressure"


def test_every_annotation_carries_the_upsert_identifier():
    spans = [llm("a", "claude-opus-5-5", 1000), span("claude_code.tool.execution", "b", success=True)]
    rows = pe.span_annotations(spans, EV) + pe.session_annotations(spans, EV)
    assert rows and all(r["identifier"] == "fleet-evaluators" for r in rows), "a re-run must replace, not stack"
    assert {r["name"] for r in rows} == {"llm_call", "context_pressure", "cache_reuse", "tool_outcome",
                                         "session_health"}


def test_the_outcome_join_reads_rows_with_a_session_and_scores_them():
    led = Path(tempfile.mkdtemp()) / "jev.yml"
    led.write_text("resolutions:\n"
                   "  - {repo: o/r, pr: 1, tier: tier1, outcome: resolved, session: s-ok, cost_usd: 0.01}\n"
                   "  - {repo: o/r, pr: 2, tier: tier1_local, outcome: shadow-fail, session: s-bad, reason: markers}\n"
                   "  - {repo: o/r, pr: 3, tier: tier0, outcome: resolved}\n")
    rows = pe.jev_rows(led)
    assert [r["session"] for r in rows] == ["s-ok", "s-bad"], "a row no model ran in has nothing to join"
    ann = pe.outcome_annotation(rows[1], EV)
    assert ann["session_id"] == "s-bad" and ann["result"]["label"] == "shadow-fail" and ann["result"]["score"] == 0.0
    assert ann["metadata"]["cost_label"] == pe.COST_LABEL and "markers" in ann["result"]["explanation"]


def test_evaluate_writes_upserts_and_skips_sessions_phoenix_lacks():
    led = Path(tempfile.mkdtemp()) / "jev.yml"
    led.write_text("resolutions:\n"
                   "  - {repo: o/r, pr: 1, tier: tier1, outcome: resolved, session: s1}\n"
                   "  - {repo: o/r, pr: 2, tier: tier1, outcome: failed, session: gone}\n")
    phx = FakePhoenix(spans=[llm("a", "claude-opus-5-5", 1000)], sessions={"s1"}, configs=["tool_outcome"])
    args = SimpleNamespace(project=None, since="6h", dry_run=False, ledger=str(led))
    summary = pe.evaluate(args, fleet=FLEET, phx=phx)
    assert summary["jev_outcomes"] == 1 and summary["jev_rows_without_a_phoenix_session"] == 1
    [span_batch] = phx.posted("/v1/span_annotations")
    [session_batch] = phx.posted("/v1/session_annotations")
    assert {r["name"] for r in session_batch["data"]} == {"session_health", "jev_outcome"}
    assert all(r["identifier"] == "fleet-evaluators" for r in span_batch["data"] + session_batch["data"])
    created = [b["name"] for b in phx.posted("/v1/annotation_configs")]
    assert "tool_outcome" not in created and "session_health" in created, "an existing config is left as it is"


def test_a_dry_run_reads_and_writes_nothing():
    phx = FakePhoenix(spans=[llm("a", "claude-opus-5-5", 1000)])
    args = SimpleNamespace(project=None, since=None, dry_run=True, ledger=str(Path(tempfile.mkdtemp()) / "none.yml"))
    summary = pe.evaluate(args, fleet=FLEET, phx=phx)
    assert summary["dry_run"] and summary["span_annotations"] == 3
    assert not [c for c in phx.calls if c[0] != "GET"], "a dry run must not write"


def test_the_window_is_bounded():
    start, end = pe.window("2d", EV)
    assert start < end
    for bad in ("31d", "1w", "-1h"):
        try:
            pe.window(bad, EV)
        except ValueError:
            continue
        raise AssertionError(f"--since {bad} must be refused")


def test_an_eval_run_becomes_an_experiment_filed_against_example_node_ids():
    phx = FakePhoenix()
    inputs = {"case-a": {"id": "case-a", "input": {"x": 1}, "expected": {"label": "keeps_both"}, "source": "s"},
              "case-b": {"id": "case-b", "input": {"x": 2}, "expected": {"label": "drops_a_side"}, "source": "s"}}
    result = {"model": "qwen3-8b-cc", "mode": "model", "passed": 1, "failed": 1, "cost_usd": 0.0, "cases": [
        {"id": "case-a", "passed": True, "detail": "", "secs": 2.0,
         "actual": {"resolved": True, "judge": {"name": "merge_intent.shadow", "label": "keeps_both", "score": 1.0,
                                                "model": "qwen3-8b-cc", "decided_by": "rule", "status": "shadow"}}},
        {"id": "case-b", "passed": False, "detail": "missing 'rich'", "secs": 3.0, "actual": {"resolved": False}}]}
    url = pe.log_experiment(phx, "jev-tier1-local", result, inputs, ui="http://ui")
    assert url == "http://ui/datasets/DS1/experiments"
    [upload] = phx.posted("/v1/datasets/upload")
    assert upload["action"] == "create" and upload["example_ids"] == ["case-a", "case-b"]
    runs = phx.posted("/v1/experiments/EXP1/runs")
    assert [r["dataset_example_id"] for r in runs] == ["RXhhbXBsZTox", "RXhhbXBsZToy"], \
        "a run is filed against the example's GlobalID; the public id is a 500"
    evals = phx.posted("/v1/experiment_evaluations")
    names = sorted((e["experiment_run_id"], e["name"], e["annotator_kind"]) for e in evals)
    assert ("RUN-RXhhbXBsZTox", "merge_intent.shadow", "LLM") in names
    assert ("RUN-RXhhbXBsZToy", "pass", "CODE") in names and ("RUN-RXhhbXBsZToy", "resolved", "CODE") in names
    fail = next(e for e in evals if e["experiment_run_id"] == "RUN-RXhhbXBsZToy" and e["name"] == "pass")
    assert fail["result"] == {"label": "fail", "score": 0.0, "explanation": "missing 'rich'"}


def test_a_second_run_updates_the_dataset_in_place():
    phx = FakePhoenix(datasets={"evals/jev-merge-judge": "DS1"})
    inputs = {"case-a": {"id": "case-a", "input": {}, "expected": {}}}
    pe.log_experiment(phx, "jev-merge-judge", {"cases": [{"id": "case-a", "passed": True}]}, inputs, ui="u")
    [upload] = phx.posted("/v1/datasets/upload")
    assert upload["action"] == "update", "every experiment of a role compares over the same examples"


def test_the_client_sends_a_bearer_key_only_when_set_and_reports_http_errors():
    seen = []

    class Resp:
        def __init__(self, body):
            self.body = body

        def read(self):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(req, timeout):
        seen.append(req)
        return Resp(b'{"data": []}')

    pe.Phoenix("http://p", api_key="k", opener=opener).request("GET", "/v1/datasets")
    pe.Phoenix("http://p", api_key="", opener=opener).request("GET", "/v1/datasets")
    assert seen[0].get_header("Authorization") == "Bearer k" and seen[1].get_header("Authorization") is None

    def refused(req, timeout):
        raise OSError("connection refused")
    try:
        pe.Phoenix("http://p", api_key="", opener=refused).request("GET", "/v1/datasets")
    except pe.PhoenixError as exc:
        assert "not reachable" in str(exc)
        return
    raise AssertionError("an unreachable Phoenix must be a PhoenixError, not a traceback")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"  ✓ {t.__name__}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"  ✗ {t.__name__}: {type(e).__name__}: {e}")
    print("OK — phoenix evaluators" if not failed else f"FAIL — {failed} test(s)")
    raise SystemExit(1 if failed else 0)
