#!/usr/bin/env python3
"""
Fixture tests for fleet_lake.py — the local data lake + the Phoenix exporter.

Guards the properties that make the lake trustworthy as the local stack's
record of what GitHub holds, and the traces trustworthy as evidence:

  * log parsing reads what claude-code-action actually prints with its
    DEFAULT `show_full_output: false` (SDK options, init model, the result
    block, the session id) and, with full output, assistant turns and tool
    calls with their log-line timestamps; an unrelated log yields nothing;
  * the hub's loops are read too: claude-cost's `claude-run-result` echo
    (whose `type` key follows the cost), a run's several Claude calls summed
    once each though the zip prints every job twice, and a call with no
    readable cost counted as unknown — never $0 — down to the review, which
    keeps skipped and no-job runs a real $0;
  * trace and span ids are DETERMINISTIC functions of the run/session key,
    so a re-export cannot duplicate a trace;
  * run spans nest run → job → step, the Claude step becomes the AGENT span
    carrying model/turns/cost, failure conclusions become ERROR status, and
    every span has a non-negative duration;
  * session spans come out of a real-shaped ~/.claude/projects transcript:
    one LLM span per assistant message (streamed duplicates folded), tool
    spans closed by their tool_result, everything under the session root;
  * the SQLite layer upserts idempotently (a second sync is an update, not a
    duplicate) and the export ledger keeps already-shipped runs out of the
    next selection unless forced;
  * iter_log_entries — the generator the log plane's shipper replays through —
    yields exactly what store_logs used to consume, in the same order, and
    store_logs still truncates at its per-run cap (the refactor that gave the
    lake a second sink must not have changed the first one);
  * `lake recall` finds a stored session by the words of its prompt or one
    turn, one result per session up to the limit, refuses an empty query
    (exit 2), redacts each excerpt before clipping it, matches only the
    redacted text (a query cannot probe a masked token, home or address),
    keeps its deadline while it redacts, and never writes the lake, with or
    without FTS5; and
  * the status / runs / lines documents the console serves are JSON-safe.

Deliberately dependency-light — no network, no gh, no OpenTelemetry, no
pytest. Needs only PyYAML:

    python3 .github/scripts/dash-gen/test_fleet_lake.py
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import io
import json
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fleet_lake as fl  # noqa: E402

DOCTOR_LOG = """\
2026-09-01T06:49:35.7088555Z Running Claude Code via SDK (full output hidden for security)...
2026-09-01T06:49:35.7090906Z SDK options: {
2026-09-01T06:49:35.7091173Z   "model": "opus",
2026-09-01T06:49:35.7092160Z   "maxTurns": 160,
2026-09-01T06:49:35.7092439Z   "allowedTools": [
2026-09-01T06:49:35.7092779Z     "Bash(gh:*)",
2026-09-01T06:49:35.7097563Z     "Read",
2026-09-01T06:49:35.7098612Z     "Write"
2026-09-01T06:49:35.7098857Z   ],
2026-09-01T06:49:35.7102326Z }
2026-09-01T06:49:38.2931074Z {
2026-09-01T06:49:38.2931942Z   "type": "system",
2026-09-01T06:49:38.2932628Z   "subtype": "init",
2026-09-01T06:49:38.2933548Z   "message": "Claude Code initialized",
2026-09-01T06:49:38.2934186Z   "model": "claude-opus-5"
2026-09-01T06:49:38.2934639Z }
2026-09-01T07:03:53.8555712Z {
2026-09-01T07:03:53.8556123Z   "type": "result",
2026-09-01T07:03:53.8556661Z   "subtype": "success",
2026-09-01T07:03:53.8557112Z   "is_error": false,
2026-09-01T07:03:53.8557392Z   "duration_ms": 855589,
2026-09-01T07:03:53.8557866Z   "num_turns": 134,
2026-09-01T07:03:53.8558133Z   "total_cost_usd": 9.0937255,
2026-09-01T07:03:53.8558466Z   "permission_denials_count": 28,
2026-09-01T07:03:53.8560558Z }
2026-09-01T07:03:54.2959653Z Set session_id: b217ef2a-0fde-4dc9-abc9-fad002da889b
"""

FULL_OUTPUT_LOG = """\
2026-09-01T10:00:00.0000000Z {"type":"system","subtype":"init","model":"claude-sonnet-5"}
2026-09-01T10:00:05.0000000Z {"type":"assistant","message":{"content":[{"type":"tool_use","name":"Read","input":{}}]}}
2026-09-01T10:00:09.0000000Z {"type":"user","message":{"content":[{"type":"tool_result","tool_use_id":"x"}]}}
2026-09-01T10:00:12.0000000Z {"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","input":{}},{"type":"text","text":"done"}],"usage":{"input_tokens":120,"output_tokens":40,"cache_read_input_tokens":900,"cache_creation_input_tokens":10}}}
2026-09-01T10:00:20.0000000Z {"type":"result","subtype":"success","is_error":false,"duration_ms":20000,"num_turns":2,"total_cost_usd":0.05,"usage":{"input_tokens":130,"output_tokens":41,"cache_read_input_tokens":900,"cache_creation_input_tokens":10}}
"""


def test_parse_agent_log_default_output_shape():
    facts = fl.parse_agent_log(DOCTOR_LOG)
    assert facts["model"] == "claude-opus-5", facts       # the resolved model, not the alias
    assert facts["max_turns"] == 160 and facts["allowed_tools"] == ["Bash(gh:*)", "Read", "Write"]
    assert facts["num_turns"] == 134 and abs(facts["cost_usd"] - 9.0937255) < 1e-9
    assert facts["duration_ms"] == 855589 and facts["permission_denials"] == 28
    assert facts["is_error"] is False and facts["result_subtype"] == "success"
    assert facts["session_id"] == "b217ef2a-0fde-4dc9-abc9-fad002da889b"
    assert facts["started_at"].startswith("2026-09-01T06:49:38") and facts["ended_at"].startswith("2026-09-01T07:03:53")
    assert "tool_calls" not in facts and "input_tokens" not in facts   # hidden output → absent, not 0
    assert fl.parse_agent_log("2026-09-01T00:00:00.0Z npm ci\n2026-09-01T00:00:01.0Z ok\n") == {}


def test_parse_agent_log_full_output_turns_and_tools():
    facts = fl.parse_agent_log(FULL_OUTPUT_LOG)
    assert facts["model"] == "claude-sonnet-5" and facts["turns"] == 2
    assert [c["name"] for c in facts["tool_calls"]] == ["Read", "Bash"]
    assert facts["tool_calls"][0]["at"].startswith("2026-09-01T10:00:05")
    assert facts["input_tokens"] == 130 and facts["output_tokens"] == 41  # the result block wins
    assert facts["cache_read_tokens"] == 900 and facts["cache_write_tokens"] == 10
    assert facts["tool_errors"] == 0 and facts["cost_source"] == "cli"


def test_parse_agent_log_records_cost_source_and_tool_errors():
    """The run-record contract's last two fields (constitution § 29.2): a failed
    tool result is counted whatever its key order, a hidden-output log leaves the
    count absent rather than 0, and a run with no readable cost says `unread`."""
    failed = FULL_OUTPUT_LOG.replace('{"type":"tool_result","tool_use_id":"x"}',
                                     '{"is_error":true,"type":"tool_result","tool_use_id":"x","content":"boom"}')
    facts = fl.parse_agent_log(failed)
    assert facts["tool_errors"] == 1 and [c["name"] for c in facts["tool_calls"]] == ["Read", "Bash"], facts
    hidden = fl.parse_agent_log(DOCTOR_LOG)
    assert hidden["cost_source"] == "cli" and "tool_errors" not in hidden
    tmp = Path(tempfile.mkdtemp())
    try:
        conn = fl.connect(tmp)
        fl.record_agent_run(conn, 1, "bamr87/x", {"agent_calls": 1, "cost_unread": 1, "cost_source": "unread"})
        fl.record_agent_run(conn, 2, "bamr87/x", {})
        rows = {r[0]: r[1] for r in conn.execute("SELECT run_id, cost_source FROM agent_runs")}
        conn.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    assert rows == {1: "unread", 2: "none"}, rows


def test_ids_are_deterministic_and_nonzero():
    a, b = fl.trace_id_for("run:bamr87/x:1"), fl.trace_id_for("run:bamr87/x:1")
    assert a == b and a != 0 and 0 < a < 2 ** 128
    assert fl.trace_id_for("run:bamr87/x:2") != a
    s1, s2 = fl.span_id_for("k", "job:9"), fl.span_id_for("k", "job:9")
    assert s1 == s2 and 0 < s1 < 2 ** 64 and fl.span_id_for("k", "job:10") != s1
    assert len(fl.hex_trace(a)) == 32


def _run_fixture(conclusion="success"):
    run = {"id": 1, "nwo": "bamr87/x", "workflow_name": "Claude", "workflow_path": ".github/workflows/claude.yml",
           "event": "issue_comment", "status": "completed", "conclusion": conclusion, "run_attempt": 1,
           "created_at": "2026-09-01T06:49:00Z", "run_started_at": "2026-09-01T06:49:00Z",
           "updated_at": "2026-09-01T07:04:00Z", "html_url": "https://github.com/bamr87/x/actions/runs/1"}
    jobs = [{"id": 9, "name": "doctor", "conclusion": conclusion, "started_at": "2026-09-01T06:49:08Z",
             "completed_at": "2026-09-01T07:03:57Z", "runner_name": "GitHub Actions 1", "html_url": "j"}]
    steps = {9: [
        {"number": 1, "name": "Set up job", "conclusion": "success", "started_at": "2026-09-01T06:49:09Z",
         "completed_at": "2026-09-01T06:49:12Z"},
        {"number": 7, "name": "Diagnose & fix", "conclusion": conclusion, "started_at": "2026-09-01T06:49:18Z",
         "completed_at": "2026-09-01T07:03:54Z"},
        {"number": 8, "name": "Untimed", "conclusion": "skipped", "started_at": None, "completed_at": None},
    ]}
    return run, jobs, steps


def test_run_spans_nest_and_carry_agent_facts():
    run, jobs, steps = _run_fixture()
    agent = fl.parse_agent_log(DOCTOR_LOG)
    spans = fl.build_run_spans(run, jobs, steps, agent)
    names = [(s["name"], s["kind"]) for s in spans]
    assert names == [("Claude", "CHAIN"), ("doctor", "CHAIN"), ("Set up job", "CHAIN"), ("Diagnose & fix", "AGENT")], names
    root, job, _, step = spans
    assert job["parent_id"] == root["span_id"] and step["parent_id"] == job["span_id"]
    assert all(s["trace_id"] == root["trace_id"] for s in spans)
    assert all(s["end"] >= s["start"] > 0 for s in spans)
    a = step["attributes"]
    assert a["openinference.span.kind"] == "AGENT" and a["llm.model_name"] == "claude-opus-5"
    assert a["claude.num_turns"] == 134 and abs(a["llm.cost.total"] - 9.0937255) < 1e-9
    assert a["session.id"] == root["attributes"]["session.id"] == "b217ef2a-0fde-4dc9-abc9-fad002da889b"
    assert "llm.token_count.prompt" not in a           # None attributes are dropped, not sent as null
    assert root["attributes"]["github.run_id"] == 1 and root["status"] == "OK"
    # the same input yields the same ids — a re-export is idempotent at Phoenix
    again = fl.build_run_spans(run, jobs, steps, agent)
    assert [s["span_id"] for s in again] == [s["span_id"] for s in spans]
    # tool calls (full output) hang off the agent step, closed by the next call
    full = fl.parse_agent_log(FULL_OUTPUT_LOG)
    full["started_at"] = "2026-09-01T06:50:00Z"
    with_tools = fl.build_run_spans(run, jobs, steps, full)
    tools = [s for s in with_tools if s["kind"] == "TOOL"]
    assert [t["attributes"]["tool.name"] for t in tools] == ["Read", "Bash"]
    assert all(t["parent_id"] == with_tools[3]["span_id"] for t in tools)


def test_run_spans_failure_is_error_status():
    run, jobs, steps = _run_fixture("failure")
    spans = fl.build_run_spans(run, jobs, steps, None)
    assert spans[0]["status"] == "ERROR" and spans[1]["status"] == "ERROR"
    assert [s["kind"] for s in spans] == ["CHAIN", "CHAIN", "CHAIN", "CHAIN"]  # no agent facts → no AGENT span
    assert spans[0]["attributes"]["session.id"] == "gh-run-1"


def _session_records():
    base = "2026-09-01T12:00:0{}.000Z"
    return [
        {"type": "queue-operation", "operation": "enqueue", "timestamp": base.format(0),
         "sessionId": "sess-1", "content": "fix the build"},
        {"type": "user", "timestamp": base.format(1), "sessionId": "sess-1", "cwd": "/w/repo",
         "gitBranch": "main", "version": "2.1.0", "userType": "external", "entrypoint": "cli",
         "message": {"role": "user", "content": "fix the build"}},
        {"type": "assistant", "timestamp": base.format(2), "sessionId": "sess-1", "uuid": "u1",
         "message": {"id": "msg_1", "model": "claude-sonnet-5", "content": [
             {"type": "text", "text": "Looking."}, {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "make"}}],
             "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 0}}},
        # a streamed duplicate of the same message (same id): folded, not a second turn
        {"type": "assistant", "timestamp": base.format(2), "sessionId": "sess-1", "uuid": "u1b",
         "message": {"id": "msg_1", "model": "claude-sonnet-5", "content": [], "usage": {"input_tokens": 10, "output_tokens": 7}}},
        {"type": "user", "timestamp": base.format(5), "sessionId": "sess-1",
         "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}},
        {"type": "assistant", "timestamp": base.format(6), "sessionId": "sess-1", "uuid": "u2",
         "message": {"id": "msg_2", "model": "claude-sonnet-5", "content": [{"type": "text", "text": "Fixed."}],
                     "usage": {"input_tokens": 12, "output_tokens": 3}}},
    ]


def test_session_spans_from_transcript():
    spans = fl.build_session_spans(_session_records(), "/x/sess-1.jsonl")
    kinds = [s["kind"] for s in spans]
    assert kinds == ["AGENT", "LLM", "TOOL", "LLM"], kinds
    root, turn1, tool, turn2 = spans
    assert root["attributes"]["session.id"] == "sess-1" and root["attributes"]["claude.turns"] == 2
    assert root["attributes"]["input.value"] == "fix the build" and root["attributes"]["claude.cwd"] == "/w/repo"
    assert turn1["parent_id"] == root["span_id"] and tool["parent_id"] == turn1["span_id"]
    assert tool["attributes"]["tool.name"] == "Bash" and json.loads(tool["attributes"]["input.value"]) == {"command": "make"}
    assert tool["end"] - tool["start"] == 3_000_000_000       # closed by the tool_result 3s later
    assert turn1["attributes"]["llm.token_count.completion"] == 7  # the last streamed usage wins
    assert turn2["attributes"]["output.value"] == "Fixed."
    assert root["start"] <= min(s["start"] for s in spans) and root["end"] >= max(s["end"] for s in spans)
    assert fl.build_session_spans([], "x") == [] and fl.build_session_spans([{"type": "x"}], "x") == []
    # deterministic across calls
    assert [s["span_id"] for s in fl.build_session_spans(_session_records(), "/x/sess-1.jsonl")] == \
        [s["span_id"] for s in spans]
    assert root["attributes"]["dash.trace_key"] == "session:sess-1" and root["attributes"]["claude.sidechain"] is False
    # a sub-agent transcript beside the main one carries the parent's sessionId:
    # same session.id, but its own trace key (and therefore its own trace id)
    side = fl.build_session_spans(_session_records(), "/x/agent-abc.jsonl")
    assert side[0]["attributes"]["session.id"] == "sess-1" and side[0]["attributes"]["claude.sidechain"] is True
    assert side[0]["attributes"]["dash.trace_key"] == "session:sess-1/agent-abc"
    assert side[0]["trace_id"] != root["trace_id"] and side[0]["name"].endswith("(sub-agent)")


def test_recent_runs_surfaces_runs_that_actually_ran_the_agent():
    """The console's "Agent runs" table reads this.

    `runs.ai=1` marks an AI WORKFLOW, not a run that invoked the agent — a
    mention handler fires and skips on every issue comment. Ordering purely by
    recency therefore filled the window with skips and pushed every row that
    had a model/turns/cost out of the one view built to show them.
    """
    tmp = Path(tempfile.mkdtemp())
    try:
        conn = fl.connect(tmp)
        base = {"nwo": "bamr87/x", "workflow_name": "Claude", "workflow_path": ".github/workflows/claude.yml",
                "event": "issue_comment", "status": "completed", "head_branch": "main", "head_sha": "a",
                "run_number": 1, "logs_url": "l", "ai": 1, "synced_at": "2026-09-01T08:00:00Z",
                "html_url": "h", "run_attempt": 1}
        # 3 NEWER skipped runs, and 1 OLDER run that really ran the agent
        for i, (rid, created, concl) in enumerate([
                (901, "2026-09-03T00:00:00Z", "skipped"),
                (902, "2026-09-02T00:00:00Z", "skipped"),
                (903, "2026-09-01T12:00:00Z", "skipped"),
                (904, "2026-08-20T00:00:00Z", "success")]):
            fl.upsert(conn, "runs", {**base, "id": rid, "created_at": created,
                                     "run_started_at": created, "updated_at": created,
                                     "conclusion": concl}, ["id"])
        fl.record_agent_run(conn, 904, "bamr87/x", fl.parse_agent_log(DOCTOR_LOG))
        conn.commit()
        conn.close()
        rows = fl.recent_runs(tmp, limit=2)
        assert rows, "no runs returned"
        assert rows[0]["id"] == 904, [r["id"] for r in rows]      # agent run first
        assert rows[0]["model"] and rows[0]["num_turns"], rows[0]
        # recency still orders the rest
        assert rows[1]["id"] == 901, [r["id"] for r in rows]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_sqlite_upserts_idempotently_and_ledger_gates_selection():
    tmp = Path(tempfile.mkdtemp())
    try:
        conn = fl.connect(tmp)
        run, jobs, steps = _run_fixture()
        row = {**run, "head_branch": "main", "head_sha": "abc", "run_number": 1, "logs_url": "l", "ai": 1,
               "synced_at": "2026-09-01T08:00:00Z"}
        for _ in range(2):  # a second sync is an update, not a duplicate
            fl.upsert(conn, "runs", row, ["id"])
            for j in jobs:
                fl.upsert(conn, "jobs", {"id": j["id"], "run_id": run["id"], "nwo": run["nwo"], "name": j["name"],
                                         "status": "completed", "conclusion": j["conclusion"],
                                         "started_at": j["started_at"], "completed_at": j["completed_at"],
                                         "runner_name": j["runner_name"], "html_url": j["html_url"]}, ["id"])
                for s in steps[j["id"]]:
                    fl.upsert(conn, "steps", {"job_id": j["id"], "number": s["number"], "name": s["name"],
                                              "status": "completed", "conclusion": s["conclusion"],
                                              "started_at": s["started_at"], "completed_at": s["completed_at"]},
                              ["job_id", "number"])
            fl.record_agent_run(conn, run["id"], run["nwo"], fl.parse_agent_log(DOCTOR_LOG))
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM steps").fetchone()[0] == 3
        agent = conn.execute("SELECT * FROM agent_runs").fetchone()
        assert agent["num_turns"] == 134 and json.loads(agent["allowed_tools"]) == ["Bash(gh:*)", "Read", "Write"]
        # the bundle round-trips into the same spans the pure builder makes
        r, j, st, a = fl._run_bundle(conn, run["id"])
        spans = fl.build_run_spans(r, j, st, a)
        assert [s["kind"] for s in spans] == ["CHAIN", "CHAIN", "CHAIN", "AGENT"]
        # export ledger: selected until exported, then skipped unless forced
        assert fl.select_runs(conn, days=36500, limit=10, force=False) == [1]
        fl.upsert(conn, "exports", {"key": "run:bamr87/x:1", "kind": "run", "trace_id": fl.hex_trace(spans[0]["trace_id"]),
                                    "spans": len(spans), "endpoint": "http://phoenix", "exported_at": "2026-09-01T09:00:00Z"},
                  ["key"])
        conn.commit()
        assert fl.select_runs(conn, days=36500, limit=10, force=False) == []
        assert fl.select_runs(conn, days=36500, limit=10, force=True) == [1]
        conn.close()
        # the console documents
        status = fl.status_dict(tmp, probe=False)
        assert status["present"] and status["tables"]["runs"] == 1 and status["exports"]["count"] == 1
        assert status["agent_runs"]["count"] == 1 and status["agent_runs"]["models"] == {"claude-opus-5": 1}
        runs = fl.recent_runs(tmp, limit=5)
        assert runs and runs[0]["id"] == 1 and runs[0]["model"] == "claude-opus-5" and runs[0]["exported_at"]
        json.dumps(status); json.dumps(runs); json.dumps(fl.lines(tmp))
        assert fl.status_dict(tmp / "nowhere", probe=False)["present"] is False
        assert fl.recent_runs(tmp / "nowhere") == [] and fl.lines(tmp / "nowhere") == []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_session_facts_mirror_the_spans_and_price_the_turns():
    facts = fl.session_facts(_session_records(), "/x/sess-1.jsonl", mtime="2026-09-01T12:10:00Z")
    sess, turns, tools = facts["session"], facts["turns"], facts["tools"]
    # the SAME trace key the exporter uses — a stored session joins to its trace
    spans = fl.build_session_spans(_session_records(), "/x/sess-1.jsonl")
    assert sess["key"] == spans[0]["attributes"]["dash.trace_key"] == "session:sess-1"
    assert sess["session_id"] == "sess-1" and sess["sidechain"] == 0 and sess["repo"]
    assert sess["turns"] == len(turns) == 2 and sess["tool_calls"] == len(tools) == 1
    assert sess["git_branch"] == "main" and sess["cwd"] == "/w/repo" and sess["version"] == "2.1.0"
    assert sess["first_prompt"] == "fix the build" and sess["mtime"] == "2026-09-01T12:10:00Z"
    # streamed duplicate folded: one turn, the LAST usage winning (output 7, not 5)
    # (the last usage replaces the first WHOLESALE — that is the streaming shape,
    # where the final usage message carries the turn's complete totals, so the
    # first record's cache_read of 100 is superseded by the duplicate's absence)
    assert turns[0]["message_id"] == "msg_1" and turns[0]["output_tokens"] == 7
    assert turns[0]["cache_read_tokens"] == 0 and turns[0]["tool_calls"] == 1
    assert json.loads(sess["models"]) == ["claude-sonnet-5"]
    assert sess["input_tokens"] == 22 and sess["output_tokens"] == 10   # summed over both turns
    # a priced model yields a real cost — a $0 total would mean a missing PRICING row
    assert sess["cost_usd"] > 0 and turns[0]["cost_usd"] > 0
    # the tool call is closed by its tool_result, 3s later, and did not error
    assert tools[0]["name"] == "Bash" and tools[0]["duration_ms"] == 3000 and tools[0]["is_error"] == 0
    assert sess["tool_errors"] == 0
    assert fl.session_facts([], "/x/y.jsonl") is None and fl.session_facts([{"type": "x"}], "/x/y.jsonl") is None
    # a sub-agent transcript gets its own row, not a collision with the parent's
    side = fl.session_facts(_session_records(), "/x/agent-abc.jsonl")
    assert side["session"]["key"] == "session:sess-1/agent-abc" and side["session"]["sidechain"] == 1


def test_tool_result_errors_are_counted():
    recs = _session_records()
    for r in recs:
        content = (r.get("message") or {}).get("content")
        if isinstance(content, list) and content and content[0].get("type") == "tool_result":
            content[0]["is_error"] = True
    facts = fl.session_facts(recs, "/x/sess-1.jsonl")
    assert facts["session"]["tool_errors"] == 1 and facts["tools"][0]["is_error"] == 1


def test_store_session_replaces_rather_than_appends():
    tmp = Path(tempfile.mkdtemp())
    try:
        conn = fl.connect(tmp)
        facts = fl.session_facts(_session_records(), "/x/sess-1.jsonl")
        for _ in range(2):                      # re-extracting the same transcript
            fl.store_session(conn, facts)
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM session_turns").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM session_tools").fetchone()[0] == 1
        # a RESUMED session is shorter-or-longer, never additive: rows mirror the transcript
        grown = fl.session_facts(_session_records()[:3], "/x/sess-1.jsonl")
        fl.store_session(conn, grown)
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM session_turns").fetchone()[0] == 1
        status = fl.status_dict(tmp, probe=False)
        assert status["sessions"]["count"] == 1 and status["tables"]["session_tools"] == 1
        json.dumps(status)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_review_unifies_both_planes_and_finds_problems():
    tmp = Path(tempfile.mkdtemp())
    try:
        assert fl.review(tmp / "nowhere")["present"] is False
        conn = fl.connect(tmp)
        fl.store_session(conn, fl.session_facts(_session_records(), "/x/sess-1.jsonl"))
        run, jobs, steps = _run_fixture()
        fl.upsert(conn, "runs", {**run, "head_branch": "main", "head_sha": "a", "run_number": 1,
                                 "logs_url": "l", "ai": 1, "synced_at": "2026-09-01T08:00:00Z"}, ["id"])
        fl.record_agent_run(conn, run["id"], run["nwo"], fl.parse_agent_log(DOCTOR_LOG))
        conn.commit()
        conn.close()
        before = (tmp / fl.DB_NAME).read_bytes()
        doc = fl.review(tmp, days=36500)
        assert (tmp / fl.DB_NAME).read_bytes() == before, "looking at Agent activity wrote to the lake"
        assert sorted(p.name for p in tmp.iterdir()) == [fl.DB_NAME], "and left a file beside it"
        assert doc["present"]
        assert doc["local"]["sessions"] == 1 and doc["local"]["turns"] == 2
        assert doc["ci"]["agent_runs"] == 1 and doc["ci"]["runs"] == 1
        # the two planes are summed, not reported separately only
        assert doc["totals"]["cost_usd"] == round(doc["local"]["cost_usd"] + doc["ci"]["cost_usd"], 4)
        assert doc["totals"]["turns"] == doc["local"]["turns"] + doc["ci"]["turns"]
        assert doc["local"]["tools"][0]["name"] == "Bash"
        assert doc["ci"]["models"] == {"claude-opus-5": 1}
        # nothing exported yet -> both planes count as untraced, and it is flagged
        assert doc["totals"]["untraced"] == 2
        assert any(f["title"] == "traces not shipped to Phoenix" for f in doc["findings"])
        json.dumps(doc, default=str)
        # the window actually excludes: a 0-day window sees nothing
        assert fl.review(tmp, days=0)["totals"]["traces"] == 0
        # repo filter narrows the local plane to a repo that has no sessions
        assert fl.review(tmp, days=36500, repo="nope")["local"]["sessions"] == 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_review_keeps_one_repo_however_it_is_named():
    """A session's repo is a folder name and a CI run's is owner/name: one filter value keeps both planes."""
    tmp = Path(tempfile.mkdtemp())
    try:
        conn = fl.connect(tmp)
        fl.store_session(conn, fl.session_facts(_session_records(), "/x/sess-1.jsonl"))
        run, jobs, steps = _run_fixture()
        fl.upsert(conn, "runs", {**run, "head_branch": "main", "head_sha": "a", "run_number": 1,
                                 "logs_url": "l", "ai": 1, "synced_at": "2026-09-01T08:00:00Z"}, ["id"])
        fl.record_agent_run(conn, run["id"], run["nwo"], fl.parse_agent_log(DOCTOR_LOG))
        name = run["nwo"].split("/")[-1]
        conn.execute("UPDATE sessions SET repo=?", (name,))     # the session was run in that repo's checkout
        conn.commit()
        conn.close()
        for want in (run["nwo"], name, "/" + run["nwo"] + "/"):
            doc = fl.review(tmp, days=36500, repo=want)
            assert doc["local"]["sessions"] == 1, want
            assert doc["ci"]["runs"] == 1, want
        other = fl.review(tmp, days=36500, repo="bamr87/nope")
        assert other["local"]["sessions"] == 0 and other["ci"]["runs"] == 0
        # a name is matched whole: `_` and `%` in it are not SQL wildcards
        assert fl.repo_filter("repo", "a_b") == (" AND (repo=? OR repo LIKE ? ESCAPE '\\')", ["a_b", "%/a\\_b"])
        assert fl.repo_filter("repo", None) == ("", [])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_review_survives_a_lake_that_predates_the_session_tables():
    """A lake built before `lake sessions` existed has no session tables. Review
    must report an empty local plane, not die on `no such table: sessions`."""
    tmp = Path(tempfile.mkdtemp())
    try:
        conn = fl.connect(tmp)
        for t in ("sessions", "session_turns", "session_tools"):
            conn.execute(f"DROP TABLE {t}")
        conn.execute("ALTER TABLE agent_runs DROP COLUMN cost_source")
        conn.execute("UPDATE meta SET value='1' WHERE key='schema_version'")
        conn.commit()
        conn.close()
        before = (tmp / fl.DB_NAME).read_bytes()
        doc = fl.review(tmp, days=36500)          # must not raise
        assert doc["present"] and doc["local"]["sessions"] == 0
        assert (tmp / fl.DB_NAME).read_bytes() == before, "looking at Agent activity upgraded the lake"
        assert fl.status_dict(tmp, probe=False)["present"]     # guarded the same way
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_findings_flag_unpriced_models_and_ci_failures():
    import ai_activity
    # every model the fixtures use must be priced, or every cost total is a lie
    for m in ("claude-opus-5", "claude-sonnet-5"):
        assert ai_activity.normalize_model(m) in ai_activity.PRICING, m
    f = fl._findings({"local": {"models": {"claude-made-up-9": 3}}, "ci": {}, "totals": {}})
    assert any("claude-made-up-9" in x["detail"] for x in f if x["title"] == "models with no price row")
    f2 = fl._findings({"local": {}, "ci": {"errors": 2, "agent_runs": 5, "denials": 4,
                                           "failed_runs": 1, "runs": 5}, "totals": {}})
    titles = {x["title"] for x in f2}
    assert "CI agent runs ended in error" in titles and "permission denials in CI" in titles
    assert "AI workflow runs failed" in titles
    assert all(x["severity"] in ("error", "warn", "info") for x in f2)


def test_owned_projects_excludes_external_and_filters():
    cfg = {"hub_nwo": "bamr87/bamr87"}
    registry = [{"name": "alpha", "repo_url": "https://github.com/bamr87/alpha"},
                {"name": "skills", "repo_url": "https://github.com/microsoft/skills"},
                {"name": "nourl"}]
    got = fl.owned_projects(registry, cfg, None)
    assert [nwo for _, nwo in got] == ["bamr87/bamr87", "bamr87/alpha"]   # hub injected first; external dropped
    assert [nwo for _, nwo in fl.owned_projects(registry, cfg, ["alpha"])] == ["bamr87/alpha"]
    assert [nwo for _, nwo in fl.owned_projects(registry, cfg, ["bamr87/bamr87"])] == ["bamr87/bamr87"]


def test_attribute_cleaning_and_time_helpers():
    a = fl._clean_attrs({"s": "x", "n": None, "d": {"k": 1}, "l": [1, "b"], "b": True, "f": 1.5})
    assert "n" not in a and a["d"] == '{"k": 1}' and a["l"] == ["1", "b"] and a["b"] is True
    assert fl.to_ns("2026-09-01T00:00:00Z") == 1788220800 * 1_000_000_000
    assert fl.to_ns(None) is None and fl.parse_iso("nope") is None
    assert fl.iso("2026-09-01T00:00:00Z") == "2026-09-01T00:00:00Z"


def test_otel_probe_answers_instead_of_raising():
    """`lake export` asks this before shipping, to print an install hint.

    find_spec() on a dotted name imports the parent package, so on an
    interpreter without opentelemetry the probe RAISED ModuleNotFoundError and
    the hint never printed — the console surfaced a traceback on every real
    export instead. It must return a bool either way.
    """
    assert isinstance(fl._otel_available(), bool)


def test_seven_digit_subsecond_stamps_parse_on_every_interpreter():
    """claude-code-action logs .NET-style 100ns ticks — SEVEN fractional digits.
    fromisoformat took only 3 or 6 before Python 3.11, so this used to parse as
    None on an older interpreter and crash the export in _agent_step."""
    ns = fl.to_ns("2026-09-01T06:49:38.2932628Z")
    assert ns == 1788245378293262080, ns                     # truncated to µs, not dropped
    assert fl.to_ns("2026-09-01T06:49:38.293262Z") == ns     # same instant, 6 digits
    assert fl.to_ns("2026-09-01T06:49:38.29326289Z") == ns   # 8 digits too
    # and the crash itself: an unparseable stamp must not take the run down
    steps = [{"number": 1, "name": "Set up job", "started_at": "not-a-date", "completed_at": None},
             {"number": 2, "name": "Diagnose", "started_at": "2026-09-01T06:49:18Z",
              "completed_at": "2026-09-01T07:03:54Z"}]
    picked = fl._agent_step(steps, {"started_at": "2026-09-01T06:49:38.2932628Z"})
    assert picked and picked["number"] == 2, picked
    assert fl._agent_step(steps, {"started_at": "not-a-date"})["number"] == 2


# --------------------------------------------------------------------------- #
# the two sinks on one extractor
# --------------------------------------------------------------------------- #
class _FakeResp:
    def __init__(self, content): self.status_code, self.content = 200, content


class _FakeSession:
    """Stands in for the requests.Session `lake sync` builds. Counts calls,
    because 'one download feeding two sinks' is the property under test."""
    def __init__(self, entries): self.entries, self.calls = entries, 0

    def get(self, _url, timeout=None):
        self.calls += 1
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, text in self.entries:
                zf.writestr(name, text)
        return _FakeResp(buf.getvalue())


LOG_ENTRIES = [
    ("0_setup.txt", "2026-09-20T10:00:00Z per-job roll-up\n"),
    ("build/1_Checkout.txt", "2026-09-20T10:00:01Z checking out\n"),
    ("build/2_Test.txt", "2026-09-20T10:00:02Z ERROR: nope\n"),
]


def test_iter_log_entries_yields_step_files_before_job_rollups():
    session = _FakeSession(LOG_ENTRIES)
    got = [name for name, _raw, _text in fl.iter_log_entries(session, "https://x/logs")]
    # store_logs sorted step files (those with a "/") first and then by name;
    # the ordering decides what survives the byte cap, so it is load-bearing.
    assert got == ["build/1_Checkout.txt", "build/2_Test.txt", "0_setup.txt"], got
    assert session.calls == 1, "one download per run, not one per entry"


def test_iter_log_entries_is_silent_on_a_missing_or_broken_zip():
    class Dead:
        def get(self, *_a, **_k): raise OSError("no network")
    assert list(fl.iter_log_entries(Dead(), "https://x/logs")) == []

    class NotAZip:
        def get(self, *_a, **_k): return _FakeResp(b"not a zip at all")
    assert list(fl.iter_log_entries(NotAZip(), "https://x/logs")) == []


def test_store_logs_still_truncates_at_the_per_run_cap():
    conn = fl.connect(tempfile.mkdtemp())
    big = [("build/1_Big.txt", "2026-09-20T10:00:00Z " + "x" * 5000 + "\n")]
    stored, _agent = fl.store_logs(conn, _FakeSession(big), 1, "https://x/logs", max_bytes=100)
    rows = conn.execute("SELECT truncated, text FROM logs WHERE run_id = 1").fetchall()
    assert stored == 1 and rows[0]["truncated"] == 1, "the cap stopped applying"
    assert "truncated at per-run cap" in rows[0]["text"]


def test_store_logs_returns_the_agent_text_it_always_did():
    entries = [("build/1_Claude.txt", "2026-09-20T10:00:00Z total_cost_usd: 0.42\n"),
               ("build/2_Other.txt", "2026-09-20T10:00:01Z nothing interesting\n")]
    conn = fl.connect(tempfile.mkdtemp())
    stored, agent_text = fl.store_logs(conn, _FakeSession(entries), 9, "https://x/logs",
                                       max_bytes=1_000_000)
    assert stored == 2
    assert "total_cost_usd" in agent_text
    assert "nothing interesting" not in agent_text, "only agent-relevant entries are collected"


def test_the_shipments_ledger_exists_beside_the_exports_ledger():
    # The log plane's idempotency store. Same contract as `exports`: a run in
    # here is skipped unless --force, so re-running the shipper is free.
    conn = fl.connect(tempfile.mkdtemp())
    cols = {r[1] for r in conn.execute("PRAGMA table_info(shipments)")}
    assert cols == {"key", "sink", "docs", "bytes", "endpoint", "shipped_at"}, cols
    assert "shipments" in fl.TABLES, "status would not count it"


# --------------------------------------------------------------------------- #
# the hub's own loops: claude-cost's echo, several Claude calls per run, and
# cost that is unknown rather than $0
# --------------------------------------------------------------------------- #
def _echo(session: str, turns: int, cost: float, duration: int) -> str:
    """claude-cost's `claude-run-result` payload, in the CLI's own key order:
    `type` comes AFTER num_turns and total_cost_usd (the shape the parser
    used to read forward from `type` and miss both)."""
    return json.dumps({
        "duration_api_ms": duration - 1000, "session_id": session, "total_cost_usd": cost,
        "usage": {"input_tokens": 192, "cache_creation_input_tokens": 2000,
                  "cache_read_input_tokens": 90000, "output_tokens": 900},
        "modelUsage": {"claude-haiku-5-5": {"inputTokens": 30, "outputTokens": 2, "costUSD": 0.0003},
                       "claude-opus-5-5": {"inputTokens": 162, "outputTokens": 898, "costUSD": cost - 0.0003}},
        "permission_denials": [{"tool_name": "Bash"}, {"tool_name": "Write"}],
        "is_error": False, "num_turns": turns, "subtype": "success", "result": "done",
        "type": "result", "duration_ms": duration}, separators=(",", ":"))


def _tier_log(hour: int, session: str, turns: int, cost: float, duration: int) -> tuple[str, str, str]:
    """One issue-pipeline tier job as GitHub's zip holds it: the agent step's
    file, the claude-cost step's file, and the per-job roll-up of both."""
    t = f"2026-11-07T{hour:02d}"
    agent = (
        f"{t}:44:07.0290000Z Running Claude Code via SDK (full output hidden for security)...\n"
        f'{t}:44:07.0290100Z SDK options: {{\n{t}:44:07.0290200Z   "model": "opus",\n'
        f'{t}:44:07.0290300Z   "maxTurns": 250,\n{t}:44:07.0290400Z   "allowedTools": [\n'
        f'{t}:44:07.0290500Z     "Read",\n{t}:44:07.0290600Z     "Write"\n{t}:44:07.0290700Z   ]\n'
        f"{t}:44:07.0290800Z }}\n{t}:44:07.6664407Z {{\n"
        f'{t}:44:07.6694066Z   "type": "system",\n{t}:44:07.6703993Z   "subtype": "init",\n'
        f'{t}:44:07.6733964Z   "message": "Claude Code initialized",\n'
        f'{t}:44:07.6763883Z   "model": "claude-opus-5-5"\n{t}:44:07.6793835Z }}\n'
        f"{t}:58:39.2091451Z {{\n"
        f'{t}:58:39.2091798Z   "type": "result",\n{t}:58:39.2092116Z   "subtype": "success",\n'
        f'{t}:58:39.2092412Z   "is_error": false,\n{t}:58:39.2092678Z   "duration_ms": {duration},\n'
        f'{t}:58:39.2092954Z   "num_turns": {turns},\n{t}:58:39.2093249Z   "total_cost_usd": {cost},\n'
        f'{t}:58:39.2094119Z   "permission_denials_count": 2,\n{t}:58:39.2094452Z   "modelUsage": {{\n'
        f'{t}:58:39.2094735Z     "claude-haiku-5-5": {{\n{t}:58:39.2095102Z       "contextWindow": 1000000\n'
        f'{t}:58:39.2095727Z     }},\n{t}:58:39.2095979Z     "claude-opus-5-5": {{\n'
        f'{t}:58:39.2096262Z       "contextWindow": 1000000\n{t}:58:39.2096830Z     }}\n'
        f"{t}:58:39.2097041Z   }}\n{t}:58:39.2097505Z }}\n"
        f"{t}:58:39.6102048Z Log saved to /home/runner/work/_temp/claude-execution-output.json\n"
        f"{t}:58:39.6102493Z Set session_id: {session}\n")
    cost_step = (
        f"{t}:58:39.6586551Z \x1b[36;1mprintf 'claude-run-result %s\\n' \"$result\"\x1b[0m\n"
        f"{t}:58:39.6987956Z claude-run-result {_echo(session, turns, cost, duration)}\n")
    return agent, cost_step, agent + cost_step


TIERS = [(7, "1295a0ad-3a48-4f42-89ba-c92c57ef6562", 184, 6.4238041, 871647),
         (8, "51b38cf8-415e-41a4-85ce-8d93a94fe1ff", 165, 4.8263, 1183822),
         (9, "2ead88a7-cb8d-4cbd-aced-640d11ac24b3", 54, 1.5718, 260380)]

TIMED_OUT_LOG = """\
2026-11-07T10:00:00.0000000Z SDK options: {
2026-11-07T10:00:00.0000100Z   "maxTurns": 240
2026-11-07T10:00:00.0000200Z }
2026-11-07T10:00:01.0000000Z {
2026-11-07T10:00:01.0000100Z   "type": "system",
2026-11-07T10:00:01.0000200Z   "subtype": "init",
2026-11-07T10:00:01.0000300Z   "model": "claude-opus-5-5"
2026-11-07T10:00:01.0000400Z }
2026-11-07T10:45:00.0000000Z ##[error]The action 'Diagnose & fix' has timed out after 45 minutes.
"""


def test_claude_cost_echo_yields_turns_cost_and_model():
    """The hub's loops: the action's reduced block AND claude-cost's echo of
    the same call. One call, the echo's usage and per-model cost, the init's
    stamp — and the echo alone (the only record on an abort path) reads too."""
    _agent, cost_step, rollup = _tier_log(*TIERS[0])
    facts = fl.parse_agent_log(rollup)
    assert facts["agent_calls"] == 1 and facts["cost_unread"] == 0, facts
    assert facts["num_turns"] == 184 and abs(facts["cost_usd"] - 6.4238041) < 1e-9, facts
    assert facts["model"] == "claude-opus-5-5"            # the costliest model, not the first listed
    assert facts["session_id"] == TIERS[0][1] and facts["duration_ms"] == 871647
    assert facts["input_tokens"] == 192 and facts["cache_read_tokens"] == 90000
    assert facts["cache_write_tokens"] == 2000 and facts["output_tokens"] == 900
    assert facts["permission_denials"] == 2 and facts["max_turns"] == 250
    assert facts["is_error"] is False and facts["result_subtype"] == "success"
    assert facts["started_at"] == "2026-11-07T07:44:07.6703993Z"
    assert facts["ended_at"].startswith("2026-11-07T07:58:39.2")   # the agent's block, not the echo
    echo_only = fl.parse_agent_log(cost_step)
    assert echo_only["num_turns"] == 184 and abs(echo_only["cost_usd"] - 6.4238041) < 1e-9, echo_only
    assert echo_only["model"] == "claude-opus-5-5" and echo_only["agent_calls"] == 1
    # the reduced block names models with no cost: it must not outvote the init record
    block_only = fl.parse_agent_log(_agent)
    assert block_only["model"] == "claude-opus-5-5" and block_only["num_turns"] == 184, block_only


def test_a_multi_job_run_sums_its_calls_without_double_counting():
    """The issue pipeline runs Claude in three tier jobs; GitHub's zip holds
    each job as step files AND a roll-up. Three calls, summed, counted once."""
    entries = []
    for tier in TIERS:
        agent, cost_step, rollup = _tier_log(*tier)
        entries += [agent, cost_step, rollup]           # step files + the roll-up
    facts = fl.parse_agent_log(fl.ENTRY_SEP.join(entries))
    assert facts["agent_calls"] == 3 and facts["cost_unread"] == 0, facts
    assert facts["num_turns"] == 184 + 165 + 54, facts["num_turns"]
    assert abs(facts["cost_usd"] - (6.4238041 + 4.8263 + 1.5718)) < 1e-6, facts["cost_usd"]
    assert facts["duration_ms"] == 871647 + 1183822 + 260380
    assert facts["session_id"] == TIERS[0][1] and facts["permission_denials"] == 6
    assert facts["started_at"].startswith("2026-11-07T07:44") and facts["ended_at"].startswith("2026-11-07T09:58")
    # entry order does not matter (zip names sort `10_…` before `9_…`)
    again = fl.parse_agent_log(fl.ENTRY_SEP.join(reversed(entries)))
    assert again["agent_calls"] == 3 and abs(again["cost_usd"] - facts["cost_usd"]) < 1e-9


def test_claude_code_action_log_is_one_readable_call():
    facts = fl.parse_agent_log(DOCTOR_LOG)
    assert facts["agent_calls"] == 1 and facts["cost_unread"] == 0
    assert fl.parse_agent_log(FULL_OUTPUT_LOG)["agent_calls"] == 1


def test_an_unreadable_call_is_unknown_not_zero():
    """An agent that timed out before its result left no cost: the call is
    counted, its cost is ABSENT (never 0) — and a truncated echo still yields
    what it carries."""
    facts = fl.parse_agent_log(TIMED_OUT_LOG)
    assert facts["agent_calls"] == 1 and facts["cost_unread"] == 1, facts
    assert "cost_usd" not in facts and "num_turns" not in facts, facts
    assert facts["model"] == "claude-opus-5-5" and facts["max_turns"] == 240
    # one tier read, one timed out: the readable part, flagged partial
    mixed = fl.parse_agent_log(fl.ENTRY_SEP.join([_tier_log(*TIERS[0])[2], TIMED_OUT_LOG]))
    assert mixed["agent_calls"] == 2 and mixed["cost_unread"] == 1 and abs(mixed["cost_usd"] - 6.4238041) < 1e-9
    cut = '2026-11-07T11:00:00.0Z claude-run-result {"num_turns":12,"total_cost_usd":0.5,"type":"result","duration_ms":9'
    truncated = fl.parse_agent_log(cut)
    assert truncated["num_turns"] == 12 and truncated["cost_usd"] == 0.5, truncated
    assert fl.parse_agent_log("2026-11-07T00:00:00.0Z claude-auth: using oauth\n") == {}


def test_cost_state_separates_real_zero_from_unknown():
    s = fl.cost_state
    assert s({"has_agent": 1, "cost_usd": 1.5, "cost_unread": 0, "agent_calls": 1}) == ("known", "result")
    assert s({"has_agent": 1, "cost_usd": 1.5, "cost_unread": 1, "agent_calls": 2}) == ("partial", "no-result")
    assert s({"has_agent": 1, "cost_usd": None, "cost_unread": 1, "agent_calls": 1}) == ("unknown", "no-result")
    assert s({"has_agent": 1, "cost_usd": None, "agent_calls": None}) == ("unknown", "stale")
    assert s({"conclusion": "skipped", "status": "completed"}) == ("zero", "skipped")
    assert s({"status": "in_progress"}) == ("unknown", "pending")
    assert s({"status": "completed", "conclusion": "success", "has_logs": 1}) == ("zero", "no-claude-step")
    assert s({"status": "completed", "conclusion": "cancelled", "jobs": 1, "steps_ran": 0}) == ("zero", "no-job-ran")
    assert s({"status": "completed", "conclusion": "cancelled", "jobs": 0}) == ("zero", "no-job-ran")
    assert s({"status": "completed", "conclusion": "success", "jobs": 2, "steps_ran": 9}) == ("unknown", "no-log")
    assert s({"status": "completed", "conclusion": "success", "jobs": 0}) == ("unknown", "no-log")
    assert fl._usd(None) == "unknown" and fl._usd(0.0) == "$0.00" and fl._usd(1.5, 2) == "$1.50 +2 unknown"


def _lake_run(conn, rid: int, path: str, conclusion: str | None, status: str = "completed",
              nwo: str = "bamr87/bamr87") -> None:
    fl.upsert(conn, "runs", {
        "id": rid, "nwo": nwo, "workflow_path": f".github/workflows/{path}", "workflow_name": path,
        "event": "schedule", "status": status, "conclusion": conclusion, "head_branch": "main",
        "head_sha": "a", "run_attempt": 1, "run_number": rid, "created_at": "2026-11-07T07:40:53Z",
        "run_started_at": "2026-11-07T07:40:53Z", "updated_at": "2026-11-07T09:00:00Z",
        "html_url": f"https://github.com/{nwo}/actions/runs/{rid}", "logs_url": "l", "ai": 1,
        "synced_at": "2026-11-07T16:00:00Z"}, ["id"])


def _lake_logs(conn, rid: int, entries: list[tuple[str, str]]) -> None:
    for name, text in entries:
        fl.upsert(conn, "logs", {"run_id": rid, "entry": name, "bytes": len(text), "truncated": 0,
                                 "text": text}, ["run_id", "entry"])


def test_review_shows_the_hub_loops_cost_and_unknown_instead_of_zero():
    tmp = Path(tempfile.mkdtemp())
    try:
        conn = fl.connect(tmp)
        # 1: the issue pipeline, three tiers, step files + roll-ups
        _lake_run(conn, 1, "issue-pipeline.yml", "success")
        entries = []
        for i, tier in enumerate(TIERS):
            agent, cost_step, rollup = _tier_log(*tier)
            entries += [(f"Tier {i}/8_Implement.txt", agent), (f"Tier {i}/9_Report Claude run cost.txt", cost_step),
                        (f"{i}_Tier {i}.txt", rollup)]
        _lake_logs(conn, 1, entries + [("3_Scan issues.txt", "2026-11-07T07:41:00Z gate: 3 issues\n")])
        fl.record_agent_run(conn, 1, "bamr87/bamr87", fl.parse_agent_log(fl.stored_agent_text(conn, 1)))
        # 2, 3: claude.yml skipped wholesale, and a completed run whose log has no Claude step
        _lake_run(conn, 2, "claude.yml", "skipped")
        _lake_run(conn, 3, "claude.yml", "success")
        _lake_logs(conn, 3, [("0_gate.txt", "2026-11-07T07:41:00Z not a mention; nothing to do\n")])
        # 4: the doctor timed out before its result; 5: a run still going;
        # 6: a run whose jobs ran but whose log the lake never fetched
        _lake_run(conn, 4, "fleet-pulse.yml", "failure")
        _lake_logs(conn, 4, [("0_Fix failing workflows.txt", TIMED_OUT_LOG)])
        fl.record_agent_run(conn, 4, "bamr87/bamr87", fl.parse_agent_log(fl.stored_agent_text(conn, 4)))
        _lake_run(conn, 5, "issue-pipeline.yml", None, status="in_progress")
        _lake_run(conn, 6, "repo-evolution.yml", "success")
        fl.upsert(conn, "jobs", {"id": 60, "run_id": 6, "nwo": "bamr87/bamr87", "name": "evolve",
                                 "status": "completed", "conclusion": "success"}, ["id"])
        fl.upsert(conn, "steps", {"job_id": 60, "number": 1, "name": "Set up job", "status": "completed",
                                  "conclusion": "success"}, ["job_id", "number"])
        # 7: cancelled before any job started
        _lake_run(conn, 7, "claude.yml", "cancelled")
        conn.commit()
        conn.close()

        doc = fl.review(tmp, days=36500)
        ci = doc["ci"]
        rows = {w["workflow_path"].split("/")[-1]: w for w in ci["workflows"]}
        tiers_usd = round(6.4238041 + 4.8263 + 1.5718, 4)
        assert rows["issue-pipeline.yml"]["runs"] == 2 and rows["issue-pipeline.yml"]["cost_unknown"] == 1
        assert rows["issue-pipeline.yml"]["cost_usd"] == tiers_usd and rows["issue-pipeline.yml"]["turns"] == 403
        assert rows["claude.yml"] == {**rows["claude.yml"], "runs": 3, "cost_usd": 0.0, "cost_unknown": 0}
        assert rows["fleet-pulse.yml"]["cost_usd"] is None and rows["fleet-pulse.yml"]["cost_unknown"] == 1
        assert rows["repo-evolution.yml"]["cost_usd"] is None
        assert ci["cost_unknown"] == 3 and ci["cost_unknown_reasons"] == {"no-result": 1, "pending": 1, "no-log": 1}
        assert ci["cost_label"] == doc["totals"]["cost_label"] == "API-equivalent (estimate)"
        hub = next(r for r in ci["repos"] if r["repo"] == "bamr87/bamr87")
        assert hub["runs"] == 2 and hub["turns"] == 403 and hub["cost_usd"] == tiers_usd and hub["cost_unknown"] == 1
        assert ci["turns"] == 403 and round(ci["cost_usd"], 4) == tiers_usd
        assert any(f["title"] == "CI agent cost unknown" and "3 AI workflow runs" in f["detail"]
                   for f in doc["findings"]), doc["findings"]
        top = ci["top_runs"][0]
        assert top["id"] == 1 and top["agent_calls"] == 3 and top["cost_unread"] == 0
        json.dumps(doc, default=str)
        # and the printed review says so
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            fl.cmd_review(argparse.Namespace(lake=str(tmp), days=36500, repo=None, limit=10, json=False))
        text = out.getvalue()
        line = lambda name: next(x for x in text.splitlines() if name in x).rstrip()
        assert line("bamr87/bamr87/fleet-pulse.yml").endswith("1 runs unknown"), text
        assert line("bamr87/bamr87/claude.yml").endswith("3 runs $0.00"), text
        assert line("bamr87/bamr87/issue-pipeline.yml").endswith(f"2 runs ${tiers_usd:.2f} +1 unknown"), text
        assert "API-equivalent (estimate)" in text
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_sync_rereads_rows_an_older_parser_left_without_cost():
    """A run's log is downloaded once; a parser fix must still reach it. The
    re-read is offline, fills a stale row, and never replaces a known cost
    with an unreadable one."""
    tmp = Path(tempfile.mkdtemp())
    try:
        conn = fl.connect(tmp)
        _lake_run(conn, 1, "issue-pipeline.yml", "success")
        _lake_logs(conn, 1, [(f"{i}_Tier {i}.txt", _tier_log(*t)[2]) for i, t in enumerate(TIERS)])
        fl.upsert(conn, "agent_runs", {"run_id": 1, "nwo": "bamr87/bamr87", "model": "claude-opus-5-5"},
                  ["run_id"])                                          # what the old parser stored
        _lake_run(conn, 2, "fleet-pulse.yml", "success")
        _lake_logs(conn, 2, [("0_doctor.txt", TIMED_OUT_LOG)])
        fl.upsert(conn, "agent_runs", {"run_id": 2, "nwo": "bamr87/bamr87", "cost_usd": 0.75, "num_turns": 9},
                  ["run_id"])                                          # a cost the capped text lost
        conn.commit()
        assert fl.reparse_stored(conn, "bamr87/bamr87", "2026-11-01T00:00:00Z") == 1
        conn.commit()
        row = conn.execute("SELECT * FROM agent_runs WHERE run_id=1").fetchone()
        assert row["agent_calls"] == 3 and row["num_turns"] == 403 and row["cost_unread"] == 0
        assert abs(row["cost_usd"] - (6.4238041 + 4.8263 + 1.5718)) < 1e-6
        kept = conn.execute("SELECT * FROM agent_runs WHERE run_id=2").fetchone()
        assert kept["cost_usd"] == 0.75 and kept["agent_calls"] is None
        assert fl.reparse_stored(conn, "bamr87/bamr87", "2026-11-01T00:00:00Z") == 0   # idempotent
        assert fl.reparse_stored(conn, "bamr87/bamr87", "2026-12-01T00:00:00Z") == 0   # window-bound
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_an_older_lake_gains_the_new_agent_columns_in_place():
    tmp = Path(tempfile.mkdtemp())
    try:
        raw = sqlite3.connect(str(tmp / fl.DB_NAME))
        raw.execute("CREATE TABLE agent_runs (run_id INTEGER PRIMARY KEY, nwo TEXT, model TEXT, "
                    "cost_usd REAL, num_turns INTEGER)")
        raw.execute("INSERT INTO agent_runs (run_id, nwo, model) VALUES (1, 'bamr87/x', 'claude-opus-5')")
        raw.commit()
        raw.close()
        conn = fl.connect(tmp)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(agent_runs)")}
        assert {"agent_calls", "cost_unread"} <= cols, cols
        assert conn.execute("SELECT agent_calls FROM agent_runs").fetchone()[0] is None   # stale, kept
        assert conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0] == str(fl.SCHEMA_VERSION)
        conn.close()
        fl.connect(tmp).close()                                         # a second connect is a no-op
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class _Listed:
    """One row of PyGithub's issues listing: attributes plus the payload dict the listing filled."""

    def __init__(self, number, state="open", pull=None, state_reason=None, labels=()):
        self.number, self.state, self.title, self.body = number, state, f"item {number}", ""
        self.pull_request = object() if pull is not None else None
        self.labels = [type("L", (), {"name": n})() for n in labels]
        self.user = type("U", (), {"login": "bamr87"})()
        self.created_at = self.updated_at = dt.datetime(2026, 11, 1, tzinfo=dt.timezone.utc)
        self.closed_at = None if state == "open" else dt.datetime(2026, 11, 3, tzinfo=dt.timezone.utc)
        self.html_url = f"https://github.com/bamr87/x/issues/{number}"
        self._rawData = {"state_reason": state_reason, **({"pull_request": pull} if pull is not None else {})}

    @property
    def raw_data(self):  # the property PyGithub completes with one request per issue: the sync must not touch it
        raise AssertionError("raw_data would refetch every listed issue")


class _Repo:
    def __init__(self, issues, fail_after=None):
        self.issues, self.fail_after = issues, fail_after

    def get_issues(self, **kw):
        for i, issue in enumerate(self.issues):
            if self.fail_after is not None and i >= self.fail_after:
                raise RuntimeError("listing broke")
            yield issue


def test_the_issue_sync_stores_why_it_closed_and_when_it_merged():
    """Outcome learning reads these two columns; before them a merged pull request and a rejected one
    were both just `closed`, and so were a fixed issue and a duplicate."""
    tmp = Path(tempfile.mkdtemp())
    try:
        conn = fl.connect(tmp)
        start = dt.datetime(2026, 10, 1, tzinfo=dt.timezone.utc)
        repo = _Repo([
            _Listed(1, "closed", pull={"merged_at": "2026-11-03T04:05:06Z"}),
            _Listed(2, "closed", pull={"merged_at": None}),
            _Listed(3, "closed", state_reason="completed"),
            _Listed(4, "closed", state_reason="not_planned"),
            _Listed(5, "open", labels=("ai-scout",)),
        ])
        assert fl.sync_issues(conn, repo, "bamr87/x", start, cap=50) == 5
        rows = {r["number"]: (r["is_pr"], r["state"], r["state_reason"], r["merged_at"])
                for r in conn.execute("SELECT * FROM issues")}
        assert rows == {1: (1, "closed", None, "2026-11-03T04:05:06Z"), 2: (1, "closed", None, None),
                        3: (0, "closed", "completed", None), 4: (0, "closed", "not_planned", None),
                        5: (0, "open", None, None)}, rows
        # a listing that breaks part way says so and keeps what it read
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert fl.sync_issues(conn, _Repo([_Listed(6), _Listed(7)], fail_after=1), "bamr87/x", start, cap=50) == 1
        assert "issues: stopped after 1 (RuntimeError)" in err.getvalue(), err.getvalue()
        assert conn.execute("SELECT COUNT(*) FROM issues").fetchone()[0] == 6
        conn.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_an_issue_with_no_payload_dict_reads_as_unknown_not_as_an_outcome():
    bare = type("I", (), {})()
    assert fl.issue_outcome(bare) == (None, None)
    odd = type("I", (), {"_rawData": {"state_reason": "", "pull_request": "not-a-dict"}})()
    assert fl.issue_outcome(odd) == (None, None)


def test_an_older_lake_gains_the_outcome_columns_in_place():
    tmp = Path(tempfile.mkdtemp())
    try:
        raw = sqlite3.connect(str(tmp / fl.DB_NAME))
        raw.execute("CREATE TABLE issues (nwo TEXT, number INTEGER, title TEXT, state TEXT, is_pr INTEGER, "
                    "labels TEXT, author TEXT, created_at TEXT, updated_at TEXT, closed_at TEXT, html_url TEXT, "
                    "body TEXT, PRIMARY KEY (nwo, number))")
        raw.execute("INSERT INTO issues (nwo, number, state, is_pr) VALUES ('bamr87/x', 9, 'closed', 1)")
        raw.commit()
        raw.close()
        conn = fl.connect(tmp)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(issues)")}
        assert {"state_reason", "merged_at"} <= cols, cols
        old = conn.execute("SELECT state_reason, merged_at FROM issues WHERE number = 9").fetchone()
        assert tuple(old) == (None, None)                               # unread, never guessed
        conn.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class _WfEntry:
    def __init__(self, name, sha):
        self.name, self.path, self.sha = name, f".github/workflows/{name}", sha


class _WfRepo:
    """PyGithub's repository object as sync_workflows uses it: a listing, then one file at a time."""

    def __init__(self, files=None, listing_error=None, broken=()):
        self.files, self.listing_error, self.broken, self.fetched = files or {}, listing_error, set(broken), []

    def get_contents(self, path):
        if path == ".github/workflows":
            if self.listing_error is not None:
                raise self.listing_error
            return [_WfEntry(n, f"sha-{n}") for n in sorted(self.files)]
        name = Path(path).name
        self.fetched.append(name)
        if name in self.broken:
            raise RuntimeError("blob unavailable")
        return type("Blob", (), {"decoded_content": self.files[name].encode()})()


def _http_error(status):
    exc = RuntimeError(f"HTTP {status}")
    exc.status = status
    return exc


def test_sync_workflows_reports_what_it_read():
    """`tools/dash workflows sync` (ADR 0007) must tell "no workflows" from "could not read": a 404 listing is
    a repository with no .github/workflows; any other failure is an unread repository, said with its status."""
    tmp = Path(tempfile.mkdtemp())
    try:
        conn = fl.connect(tmp)
        assert conn.execute("SELECT COUNT(*) FROM workflow_reads").fetchone()[0] == 0  # the table exists
        rep: dict = {}
        files = {"a.yml": "name: a\non: push\njobs: {}\n", "b.yaml": "name: b\non: push\njobs: {}\n",
                 "c.yml": "name: c\non: push\njobs: {}\n", "README.md": "# not a workflow"}
        repo = _WfRepo(files, broken={"c.yml"})
        fl.sync_workflows(conn, repo, "bamr87/x", "t0", max_files=10, report=rep)
        assert rep["listed"] and rep["error"] is None and rep["files"] == 3 and not rep["truncated"], rep
        assert rep["paths"] == [".github/workflows/a.yml", ".github/workflows/b.yaml"], rep["paths"]
        assert rep["failed"] == [".github/workflows/c.yml"] and rep["fetched"] == 2, rep
        repo.fetched.clear()
        rep2: dict = {}
        fl.sync_workflows(conn, repo, "bamr87/x", "t1", max_files=1, report=rep2)
        assert rep2["truncated"] and rep2["paths"] == [".github/workflows/a.yml"] and rep2["fetched"] == 0, rep2
        assert repo.fetched == [], "an unchanged blob was fetched again"
        rep3: dict = {}
        assert fl.sync_workflows(conn, _WfRepo(listing_error=_http_error(404)), "bamr87/y", "t1", 10, rep3) == {}
        assert rep3["listed"] and rep3["files"] == 0 and rep3["error"] is None, rep3
        rep4: dict = {}
        fl.sync_workflows(conn, _WfRepo(listing_error=_http_error(403)), "bamr87/z", "t1", 10, rep4)
        assert not rep4["listed"] and "HTTP 403" in rep4["error"], rep4
        fl.sync_workflows(conn, _WfRepo(listing_error=_http_error(500)), "bamr87/z", "t1", 10)  # no report: as before
        conn.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- #
# recall: keyword search over the stored sessions, read-only
# --------------------------------------------------------------------------- #
GHP = "ghp_" + "A1b2C3d4E5" * 4            # token-shaped, never a real one
HOME = "/Users/alice"


def _scrub():
    """The context pack's Scrubber with a fixed home and no host names, so the
    assertions do not depend on the machine the tests run on."""
    import fleet_context
    return fleet_context.Scrubber(home=HOME, hosts=[], paths=[]).text


def _transcript(sid: str, prompt: str, replies: list[str], days_ago: float = 1.0,
                cwd: str = "/w/alpha") -> list[dict]:
    at = fl.utcnow() - dt.timedelta(days=days_ago)

    def stamp(seconds: int) -> str:
        return fl.iso(at + dt.timedelta(seconds=seconds))

    recs = [{"type": "user", "timestamp": stamp(0), "sessionId": sid, "cwd": cwd,
             "message": {"role": "user", "content": prompt}}]
    for i, text in enumerate(replies):
        recs.append({"type": "assistant", "timestamp": stamp(i + 1), "sessionId": sid, "uuid": f"{sid}-u{i}",
                     "message": {"id": f"{sid}-m{i}", "model": "claude-sonnet-5",
                                 "content": [{"type": "text", "text": text}],
                                 "usage": {"input_tokens": 1, "output_tokens": 1}}})
    return recs


def _recall_lake(tmp: Path, extra: int = 0) -> Path:
    """Three sessions (one 100 days old) and `extra` that all say "widget"."""
    sessions = [
        ("sess-a", "rebuild the recall index for the lake",
         ["Looking at the lake first.", "The recall index is built in memory, per call."], 1.0, "alpha"),
        ("sess-b", "fix the flaky build", ["Fixed the flaky build in tools/dash."], 2.0, "beta"),
        ("sess-old", "an old recall index question", ["Long ago."], 100.0, "alpha"),
    ] + [(f"sess-w{i:02d}", f"widget pass {i}", [f"widget {i} done"], 3.0 + i / 100, "gamma")
         for i in range(extra)]
    conn = fl.connect(tmp)
    for sid, prompt, replies, ago, repo in sessions:
        facts = fl.session_facts(_transcript(sid, prompt, replies, ago, f"/w/{repo}"), f"/x/{sid}.jsonl")
        facts["session"]["repo"] = repo          # repo_for reads the disk; the fixture names it outright
        fl.store_session(conn, facts)
    conn.commit()
    conn.close()
    return tmp


def test_recall_finds_the_session_by_its_words_with_an_excerpt():
    tmp = Path(tempfile.mkdtemp())
    try:
        _recall_lake(tmp)
        doc = fl.recall(tmp, "Recall INDEX", scrub=_scrub())
        assert doc["schema"] == "lake-recall/v1" and doc["present"] and doc["terms"] == ["recall", "index"]
        assert doc["engine"] == ("fts5" if fl.fts5_available() else "substring"), doc["engine"]
        assert doc["window_days"] == 30 and doc["limit"] == 10 and doc["note"] is None, doc
        # one result per session (sess-a matches in its prompt AND a turn); the 100-day-old one is outside 30 days
        assert [r["key"] for r in doc["results"]] == ["session:sess-a"], doc["results"]
        r = doc["results"][0]
        assert set(r) == {"key", "session_id", "repo", "started_at", "ended_at", "match", "turn", "excerpt"}, r
        assert r["session_id"] == "sess-a" and r["repo"] == "alpha" and r["started_at"] <= r["ended_at"], r
        assert "recall index" in r["excerpt"].lower(), r
        json.dumps(doc)
        # a word prefix matches, and a wider window reaches the old session
        assert [x["key"] for x in fl.recall(tmp, "rebuil", scrub=_scrub())["results"]] == ["session:sess-a"]
        wide = fl.recall(tmp, "recall index", days=365, scrub=_scrub())
        assert {x["key"] for x in wide["results"]} == {"session:sess-a", "session:sess-old"}, wide["results"]
        # a turn matches too and says which one; --repo narrows; every word must match the same row
        flaky = fl.recall(tmp, "flaky tools", scrub=_scrub())["results"]
        assert [(x["key"], x["match"], x["turn"]) for x in flaky] == [("session:sess-b", "turn", 0)], flaky
        assert fl.recall(tmp, "flaky", repo="alpha", scrub=_scrub())["results"] == []
        assert fl.recall(tmp, "flaky memory", scrub=_scrub())["results"] == []
        # FTS5 syntax never reaches sqlite: quotes, operators and column filters are only words
        odd = fl.recall(tmp, 'flaky" OR NEAR(build) body:* -', scrub=_scrub())
        assert odd["note"] is None and odd["terms"] == ["flaky", "or", "near", "build", "body"], odd
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_recall_returns_one_row_per_session_up_to_the_limit():
    tmp = Path(tempfile.mkdtemp())
    try:
        _recall_lake(tmp, extra=15)
        keys = [r["key"] for r in fl.recall(tmp, "widget", limit=5, scrub=_scrub())["results"]]
        assert len(keys) == 5 and len(set(keys)) == 5, keys
        capped = fl.recall(tmp, "widget", limit=500, scrub=_scrub())
        assert capped["limit"] == fl.RECALL_LIMIT_MAX == 50 and len(capped["results"]) == 15, capped["limit"]
        assert fl.recall(tmp, "widget", limit=0, scrub=_scrub())["limit"] == 1
        assert fl.recall(tmp, "widget", days=10 ** 6, scrub=_scrub())["window_days"] == fl.RECALL_DAYS_MAX
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert fl.main(["--lake", str(tmp), "recall", "--query", "widget", "--limit", "3", "--json"]) == 0
        doc = json.loads(out.getvalue())
        assert doc["limit"] == 3 and len(doc["results"]) == 3, doc
        assert all(r["key"].startswith("session:sess-w") for r in doc["results"]), doc["results"]
        # bounded in time too: past its deadline sqlite is interrupted and the document says so
        saved = fl.RECALL_DEADLINE_S, fl.RECALL_PROGRESS_OPS
        fl.RECALL_DEADLINE_S, fl.RECALL_PROGRESS_OPS = -1.0, 1
        try:
            late = fl.recall(tmp, "widget", scrub=_scrub())
        finally:
            fl.RECALL_DEADLINE_S, fl.RECALL_PROGRESS_OPS = saved
        assert late["results"] == [] and "limit" in (late["note"] or ""), late
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_recall_checks_its_deadline_in_python_too():
    """Redaction runs in Python, where sqlite's progress handler never looks,
    so the deadline is also checked between batches and while hits are folded.
    A fake clock stands in for the time; the handler is set never to fire."""
    tmp = Path(tempfile.mkdtemp())

    class Clock:
        now = 1000.0

        def monotonic(self) -> float:
            return self.now

    clock, scrub, calls = Clock(), _scrub(), []

    def slow(cost: float):
        def run(text: str) -> str:
            calls.append(text)
            clock.now += cost
            return scrub(text)
        return run

    saved = fl.time, fl.RECALL_BATCH, fl.RECALL_PROGRESS_OPS
    try:
        _recall_lake(tmp, extra=15)
        fl.time, fl.RECALL_PROGRESS_OPS = clock, 10 ** 9
        # one row spends the whole budget: the next batch is never redacted
        fl.RECALL_BATCH = 1
        doc = fl.recall(tmp, "widget", scrub=slow(fl.RECALL_DEADLINE_S + 1))
        assert doc["results"] == [] and "limit" in (doc["note"] or "") and len(calls) == 1, (doc, len(calls))
        # every row fits one batch and the budget runs out inside it: the hits are not folded
        fl.RECALL_BATCH, calls[:] = 1000, []
        doc = fl.recall(tmp, "widget", scrub=slow(fl.RECALL_DEADLINE_S / 4))
        assert doc["indexed"] == len(calls) > 4 and doc["results"] == [], (doc, len(calls))
        assert "limit" in (doc["note"] or ""), doc
    finally:
        fl.time, fl.RECALL_BATCH, fl.RECALL_PROGRESS_OPS = saved
        shutil.rmtree(tmp, ignore_errors=True)


def test_recall_refuses_an_empty_query():
    tmp = Path(tempfile.mkdtemp())
    try:
        _recall_lake(tmp)
        for query in ("", "   ", "!!! -- ??", "___", None):
            try:
                fl.recall(tmp, query, scrub=_scrub())
            except ValueError:
                continue
            raise AssertionError(f"recall accepted the empty query {query!r}")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert fl.main(["--lake", str(tmp), "recall", "--query", "  "]) == 2
            try:
                fl.main(["--lake", str(tmp), "recall"])          # no --query at all: argparse's usage error
            except SystemExit as exc:
                assert exc.code == 2, exc.code
            else:
                raise AssertionError("recall ran without --query")
        assert "no words" in err.getvalue(), err.getvalue()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_recall_excerpts_are_redacted_before_they_are_clipped():
    tmp = Path(tempfile.mkdtemp())
    try:
        filler = "lorem ipsum " * 60
        text = f"{filler}the deploy key {GHP} sits in {HOME}/work/secrets.txt beside the deploy notes {filler}"
        conn = fl.connect(tmp)
        fl.store_session(conn, fl.session_facts(_transcript("sess-r", "where is it", [text]), "/x/sess-r.jsonl"))
        conn.commit()
        conn.close()
        for scrub in (_scrub(), None):            # None: the context pack's default Scrubber, as the CLI runs
            ex = fl.recall(tmp, "deploy key", scrub=scrub)["results"][0]["excerpt"]
            assert len(ex) <= fl.RECALL_EXCERPT_CHARS and ex.startswith("…") and ex.endswith("…"), ex
            assert GHP not in ex and GHP[4:16] not in ex and "ghp_[REDACTED]" in ex, ex
            assert HOME not in ex and "alice" not in ex and "~/work/secrets.txt" in ex, ex
        # a token straddling the window's start: clipped first, its tail would be too short to mask
        tok = "ghp_" + "Z9" * 20
        text = "x" * 50 + " " + tok + " " + "y " * 30 + "needle" + " z" * 300
        start = text.index("needle") - (fl.RECALL_EXCERPT_CHARS - 2) // 3
        assert text.index(tok) < start < text.index(tok) + len(tok), "the fixture no longer straddles"
        ex = fl.recall_excerpt(text, ["needle"], _scrub())
        assert "Z9Z9Z9" not in ex and "needle" in ex and len(ex) <= fl.RECALL_EXCERPT_CHARS, ex
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_recall_matches_only_the_redacted_text():
    """Whether a query matches must not say what the redaction hides. When the
    raw turn was indexed and only the excerpt redacted, `ghp a1b2c3d4e5a1`
    found the session and `ghp a1b2c3d4e5a2` did not, so a token could be
    rebuilt a prefix at a time from excerpts that only ever said
    `ghp_[REDACTED]`; the same held for a masked home's user name and an
    address. Recall indexes and matches the Scrubber's output only."""
    tmp = Path(tempfile.mkdtemp())
    try:
        text = (f"rotate the deploy token {GHP} kept in {HOME}/work/secrets.txt "
                f"and mail someone@example.com about it")
        conn = fl.connect(tmp)
        fl.store_session(conn, fl.session_facts(_transcript("sess-s", "token chores", [text]), "/x/sess-s.jsonl"))
        conn.commit()
        conn.close()
        body = GHP[4:]
        hidden = [f"ghp {body[:12]}", f"ghp {body[:11]}2", body[:12], body[:4],
                  "alice", "alice secrets", "users alice", "someone", "someone example", "example com"]
        for fts in (True, False):
            for query in hidden:
                doc = fl.recall(tmp, query, scrub=_scrub(), fts=fts)
                assert doc["note"] is None and doc["results"] == [], (fts, query, doc)
            for query in ("rotate deploy token", "secrets", "ghp", "work secrets"):
                doc = fl.recall(tmp, query, scrub=_scrub(), fts=fts)
                assert [r["key"] for r in doc["results"]] == ["session:sess-s"], (fts, query, doc)
                ex = doc["results"][0]["excerpt"]
                assert body[:8] not in ex and "alice" not in ex and "someone" not in ex, ex
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_recall_never_writes_the_lake():
    tmp = Path(tempfile.mkdtemp())
    db = Path(fl.lake_paths(tmp)[1])
    try:
        _recall_lake(tmp)
        before = (db.read_bytes(), db.stat().st_mtime_ns, sorted(p.name for p in tmp.iterdir()))
        db.chmod(0o444)                           # a lake it could not write even if it tried
        for fts in (True, False):
            doc = fl.recall(tmp, "recall index", scrub=_scrub(), fts=fts)
            assert doc["note"] is None and [r["key"] for r in doc["results"]] == ["session:sess-a"], doc
        db.chmod(0o644)
        after = (db.read_bytes(), db.stat().st_mtime_ns, sorted(p.name for p in tmp.iterdir()))
        assert after == before, "recall wrote to the lake"
    finally:
        if db.exists():
            db.chmod(0o644)
        shutil.rmtree(tmp, ignore_errors=True)


def test_recall_without_fts5_is_a_substring_search_with_the_same_contract():
    tmp = Path(tempfile.mkdtemp())
    try:
        _recall_lake(tmp, extra=3)
        doc = fl.recall(tmp, "recall index", fts=False, scrub=_scrub())
        assert doc["engine"] == "substring" and [r["key"] for r in doc["results"]] == ["session:sess-a"], doc
        assert doc["results"][0]["match"] == "first_prompt", doc["results"]   # the prompt before the turns
        assert fl.recall(tmp, "flaky", repo="alpha", fts=False, scrub=_scrub())["results"] == []
        assert fl.recall(tmp, "flaky memory", fts=False, scrub=_scrub())["results"] == []
        assert len(fl.recall(tmp, "widget", limit=2, fts=False, scrub=_scrub())["results"]) == 2
        # newest session first when there is no rank to order by
        assert [r["key"] for r in fl.recall(tmp, "widget", fts=False, scrub=_scrub())["results"]] == \
            ["session:sess-w00", "session:sess-w01", "session:sess-w02"]
        # case folds beyond ASCII, as FTS5's tokenizer does (sqlite's own lower() leaves "Ü" alone)
        conn = fl.connect(tmp)
        fl.store_session(conn, fl.session_facts(_transcript("sess-u", "ÜBERSICHT der Größe", ["ok"]), "/x/sess-u.jsonl"))
        conn.commit()
        conn.close()
        for fts in (True, False):
            found = fl.recall(tmp, "übersicht", fts=fts, scrub=_scrub())["results"]
            assert [r["key"] for r in found] == ["session:sess-u"], (fts, found)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_recall_answers_on_a_missing_lake_and_on_one_without_sessions():
    tmp = Path(tempfile.mkdtemp())
    try:
        doc = fl.recall(tmp / "nowhere", "anything")
        assert doc["present"] is False and doc["results"] == [] and "lake sessions" in doc["note"], doc
        assert not (tmp / "nowhere").exists(), "recall created a lake directory"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert fl.main(["--lake", str(tmp / "nowhere"), "recall", "--query", "x"]) == 1
        conn = fl.connect(tmp)
        for t in ("sessions", "session_turns", "session_tools"):
            conn.execute(f"DROP TABLE {t}")
        conn.commit()
        conn.close()
        doc = fl.recall(tmp, "anything", scrub=_scrub())
        assert doc["present"] and doc["results"] == [] and "no session tables" in doc["note"], doc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_the_cost_label_is_the_fleet_one():
    import ai_activity
    assert fl.COST_LABEL == ai_activity.COST_LABEL == "API-equivalent (estimate)"


# --------------------------------------------------------------------------- #
def test_every_writer_of_the_lake_takes_the_same_lock():
    """fleet_lake and content_atlas open the SAME sqlite file, so one waits for the other: at sqlite's 5 s
    default content-sync died on "database is locked" mid-refresh, and across the Docker VM boundary sqlite's
    lock is not seen at all (lake_store.py)."""
    import content_atlas
    import lake_store
    assert lake_store.LOCK_TIMEOUT_S >= 30 and lake_store.WAIT_S > lake_store.STALE_S
    assert content_atlas.DB_NAME == Path(fl.lake_paths(None)[1]).name
    tmp = Path(tempfile.mkdtemp())
    wait, lake_store.WAIT_S = lake_store.WAIT_S, 0.1
    try:
        for first, second in ((fl, content_atlas), (content_atlas, fl)):
            conn = first.connect(tmp)
            try:
                second.connect(tmp).close()
                raise AssertionError(f"{second.__name__} wrote beside {first.__name__}")
            except lake_store.LakeBusy:
                pass
            finally:
                conn.close()
            second.connect(tmp).close()
    finally:
        lake_store.WAIT_S = wait
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- #
# the console's assistant: its page audit and ledger rows, and the sessions behind them
# --------------------------------------------------------------------------- #
def _page_session(sid: str, tools: list[tuple[str, bool]], days_ago: float = 1.0) -> list[dict]:
    """A transcript whose assistant turn calls `tools` ((name, is_error) each)."""
    at = fl.utcnow() - dt.timedelta(days=days_ago)

    def stamp(seconds: int) -> str:
        return fl.iso(at + dt.timedelta(seconds=seconds))

    recs = [{"type": "user", "timestamp": stamp(0), "sessionId": sid, "cwd": "/w/hub", "entrypoint": "sdk-cli",
             "message": {"role": "user", "content": "what is on this page"}}]
    for i, (name, is_error) in enumerate(tools):
        recs.append({"type": "assistant", "timestamp": stamp(2 * i + 1), "sessionId": sid, "uuid": f"{sid}-u{i}",
                     "message": {"id": f"{sid}-m{i}", "model": "claude-sonnet-5",
                                 "content": [{"type": "tool_use", "id": f"{sid}-t{i}", "name": name, "input": {}}],
                                 "usage": {"input_tokens": 10, "output_tokens": 5}}})
        recs.append({"type": "user", "timestamp": stamp(2 * i + 2), "sessionId": sid,
                     "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"{sid}-t{i}",
                                                              "content": "refused" if is_error else "ok",
                                                              "is_error": is_error}]}})
    return recs


def _audit_rows(*rows: dict) -> list[dict]:
    at = fl.iso(fl.utcnow() - dt.timedelta(hours=2)).replace("Z", "+00:00")
    base = {"at": at, "session": "abcd1234", "client": "dock", "kind": "console", "origin": None, "repo": None,
            "action": "snapshot", "target": "", "mode": "look", "outcome": "ok", "ms": 40}
    return [{**base, "id": f"line{i:08d}", **r} for i, r in enumerate(rows)]


def test_the_assistants_tables_exist_and_status_counts_them():
    conn = fl.connect(tempfile.mkdtemp())
    assert {r[1] for r in conn.execute("PRAGMA table_info(page_audit)")} == {
        "id", "at", "session", "client", "kind", "origin", "repo", "action", "target", "mode", "outcome", "ms",
        "synced_at"}
    assert {"session_id", "cost_usd", "cost_source", "outcome"} <= {r[1] for r in conn.execute("PRAGMA table_info(assist_runs)")}
    assert {"page_audit", "assist_runs"} <= set(fl.TABLES), "status would not count them"
    conn.close()


def test_ingesting_the_assistants_records_is_idempotent():
    conn = fl.connect(tempfile.mkdtemp())
    try:
        audit = _audit_rows({}, {"action": "click", "outcome": "refused"}, {"action": "attach", "client": "paired"})
        runs = [{"session_id": "sess-dock", "at": "2026-11-20T09:00:00+00:00", "model": "claude-sonnet-5-5",
                 "outcome": "ok", "cost_usd": 0.16, "cost_source": "reported", "cap_usd": 2.0, "turns": 5,
                 "duration_s": 12.0, "cli_version": "2.1.308"},
                {"session_id": None, "at": "2026-11-20T09:05:00+00:00", "model": None, "outcome": "no_result",
                 "cost_usd": 2.0, "cost_source": "estimated", "cap_usd": 2.0, "turns": None, "duration_s": None,
                 "cli_version": None}]
        assert fl.ingest_assist(conn, audit, runs, "now") == (3, 1), "a row with no session cannot be keyed"
        assert fl.ingest_assist(conn, audit, runs, "later") == (0, 1), "an audit line already held is skipped"
        assert conn.execute("SELECT COUNT(*) FROM page_audit").fetchone()[0] == 3
        assert conn.execute("SELECT synced_at FROM page_audit LIMIT 1").fetchone()[0] == "now", "immutable: not rewritten"
        assert conn.execute("SELECT COUNT(*) FROM assist_runs").fetchone()[0] == 1
    finally:
        conn.close()


def test_the_assist_report_tells_a_docked_session_from_a_paired_one():
    """A session the console started is in the ledger (docked); a person's own session that attached with a
    pairing code is not (paired), and its transcript is the only cost record it has."""
    conn = fl.connect(tempfile.mkdtemp())
    try:
        for sid, tools in (("sess-dock", [("mcp__fleet__page_snapshot", False), ("mcp__fleet__fleet_overview", False)]),
                           ("sess-pair", [("mcp__fleet__page_snapshot", False), ("mcp__fleet__page_click", True),
                                          ("mcp__harness__page_read", False)]),
                           ("sess-none", [("Bash", False), ("mcp__fleet__fleet_overview", False)])):
            fl.store_session(conn, fl.session_facts(_page_session(sid, tools), f"/x/{sid}.jsonl"))
        runs = [{"session_id": "sess-dock", "at": fl.iso(fl.utcnow()).replace("Z", "+00:00"), "model": "claude-sonnet-5-5",
                 "outcome": "ok", "cost_usd": 0.16, "cost_source": "reported", "cap_usd": 2.0, "turns": 5,
                 "duration_s": 12.0, "cli_version": "2.1.308"}]
        audit = _audit_rows({}, {"action": "click", "outcome": "refused", "client": "paired"},
                            {"action": "attach", "client": "paired", "kind": "fleet", "origin": "http://127.0.0.1:4000"},
                            {"action": "end", "client": "operator", "kind": "fleet", "origin": "http://127.0.0.1:4000"})
        fl.ingest_assist(conn, audit, runs, "now")
        conn.commit()
        doc = fl.assist_report(conn, days=30)
        assert doc["schema"] == "lake-assist/v1" and doc["agent"] == "local:console-assist"
        pc = doc["page_commands"]
        assert (pc["lines"], pc["commands"], pc["attaches"], pc["ended_by_operator"]) == (4, 2, 1, 1), pc
        assert pc["by_outcome"] == {"ok": 1, "refused": 1} and pc["by_client"] == {"dock": 1, "paired": 1}
        assert pc["origins"] == {"http://127.0.0.1:4000": 2}
        m = doc["messages"]
        assert (m["messages"], m["cost_usd"], m["with_transcript"], m["cost_unreported"]) == (1, 0.16, 1, 0), m
        ps = doc["page_sessions"]
        assert (ps["sessions"], ps["docked"], ps["paired"]) == (2, 1, 1), ps
        how = {x["session"]: x for x in ps["recent"]}
        assert how["sess-doc"]["how"] == "docked" and how["sess-pai"]["how"] == "paired"
        assert (how["sess-pai"]["page_calls"], how["sess-pai"]["page_errors"]) == (3, 1), \
            "a page tool counts under whatever name the server was added as"
        assert "sess-non" not in how, "a session that never touched a page is not one of these"
        assert ps["paired_cost_usd"] is not None and "whole" in ps["note"].lower()
        # a window the records fall outside of is empty, not an error
        old = fl.assist_report(conn, days=0)
        assert old["page_commands"]["lines"] == 4
    finally:
        conn.close()


def test_lake_assist_reads_the_real_readers_files():
    """The command goes through tools/fleetcore/assistlog.py, the reader the console and the MCP layer use."""
    tmp = Path(tempfile.mkdtemp())
    audit = tmp / "page-audit.jsonl"
    at = fl.iso(fl.utcnow() - dt.timedelta(hours=1)).replace("Z", "+00:00")
    audit.write_text(json.dumps({"id": "aaaaaaaaaaaa", "at": at, "session": "abcd1234", "client": "dock",
                                 "kind": "console", "action": "snapshot", "target": "", "mode": "look",
                                 "outcome": "ok", "ms": 40}) + "\nnot a line\n", encoding="utf-8")
    ledger = tmp / "ledger.json"
    ledger.write_text(json.dumps({"version": 2, "runs": {
        "s1": {"session_id": "s1", "timestamp": at, "source": "console assist", "model": "claude-sonnet-5-5",
               "outcome": "ok", "cost_source": "reported", "total_cost_usd": 0.2, "usage": {"turns": 3}},
        "s2": {"session_id": "s2", "timestamp": at, "source": "jev loop repo-scout/scout", "outcome": "ok",
               "total_cost_usd": 9.0}}}), encoding="utf-8")
    ap = argparse.ArgumentParser()
    fl.add_arguments(ap)
    args = ap.parse_args(["--lake", str(tmp / "lake"), "assist", "--audit", str(audit), "--ledger", str(ledger), "--json"])
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert args.func(args) == 0
    doc = json.loads(out.getvalue())
    assert doc["ingested"]["audit_new"] == 1 and doc["ingested"]["runs"] == 1, doc["ingested"]
    assert doc["messages"]["cost_usd"] == 0.2, "another agent's ledger row is not the assistant's"
    assert doc["page_commands"]["commands"] == 1


def main() -> int:
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  ✓ {name}")
            except AssertionError as exc:
                failures += 1
                print(f"  ✗ {name}: {exc}")
    print(f"{'FAIL' if failures else 'OK'} — fleet_lake fixture tests")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
