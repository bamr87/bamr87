#!/usr/bin/env python3
"""
Fixture tests for the Harness Console's core (tools/console/core.py).

Guards the properties that make the console safe to leave running:

  * the operation allowlist is the ONLY way to an argv — unknown ops, bad
    parameters, unknown workflows and unknown workflow inputs are refused
    before anything is built, and no parameter ever reaches a shell string;
  * GitHub-writing operations (fan-out --apply, rotation --apply, workflow
    dispatch) demand an explicit confirm and are flagged as remote, while the
    dry-run shapes of the same operations are not;
  * the state document degrades on missing signals instead of crashing;
  * the job manager runs a real subprocess, tails its log, and reports the
    exit status; and
  * the config editor changes ONLY declared knobs anywhere in fleet.yml,
    rejects the rest, preserves every comment (round-trip) when ruamel is
    present, and rewrites only the blocks the form touched;
  * the auth layer takes a credential without ever handing one back: values
    never appear in a status document, a log, or an argv, .env is written only
    on an explicit confirm, and DASH_CONSOLE_AUTH=off refuses every write; and
  * the HTTP surface refuses a rebound Host, so binding to loopback actually
    means loopback (skipped unless FastAPI is installed).

Deliberately dependency-light — no server, no network, no pytest. Needs only
PyYAML (ruamel.yaml enables the round-trip test; absent, it is skipped):

    python3 tools/console/test_console.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import time
from unittest import mock
from pathlib import Path

# Never the live console's job dir: importing `app` builds its JobManager,
# which loads (and re-saves) the history it finds. Run inside the console
# container — the console's own Tests job does — that was the RUNNING
# console's index. core reads this at import, so it is set before any import.
os.environ["DASH_CONSOLE_JOBS"] = tempfile.mkdtemp(prefix="console-test-jobs-")
# Nor the checkout's page audit (.fleet/assist/): a test's page commands are not what a person did.
os.environ["DASH_CONSOLE_PAGE_AUDIT"] = str(Path(os.environ["DASH_CONSOLE_JOBS"]) / "assist" / "page-audit.jsonl")

sys.path.insert(0, str(Path(__file__).resolve().parent))

import core  # noqa: E402


def test_allowlist_refuses_unknown_and_bad_params():
    for bad in ("rm", "harnesses; rm -rf /", "", "dispatch "):
        try:
            core.build_argv(bad, {})
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad!r}")
    try:
        core.build_argv("deploy-target", {"target": "../x"})
    except ValueError:
        pass
    else:
        raise AssertionError("path-like target accepted")
    try:
        core.build_argv("actions", {"days": 400})
    except ValueError:
        pass
    else:
        raise AssertionError("out-of-range days accepted")


def test_argv_shapes_are_exact_and_never_shell():
    argv, remote = core.build_argv("deploy-gaps", {"upgrade": True, "artifacts": "claude,claude-settings"})
    assert argv[-4:] == ["--gaps", "--artifacts", "claude,claude-settings", "--upgrade"], argv
    assert remote is False  # dry run
    argv, remote = core.build_argv("deploy-gaps", {"apply": "true"})
    assert argv[-2:] == ["--gaps", "--apply"] and remote is True
    argv, remote = core.build_argv("harnesses", {"days": "7"})
    assert argv[-2:] == ["--days", "7"] and remote is False
    argv, _ = core.build_argv("config-show", {"key": "harnesses.budget"})
    assert argv[-1] == "harnesses.budget"
    try:
        core.build_argv("config-show", {"key": "x; whoami"})
    except ValueError:
        pass
    else:
        raise AssertionError("shell metacharacters accepted in key")
    # loop-run needs a loop with a local: spec, and its step named when the loop has several (fanout's kits)
    first = (core.agent_steps() or [{"loop": "", "step": ""}])[0]
    for op_id in core.OPS:
        if op_id in ("tests", "refine-evidence", "assist", "assist-local", "evidence", "voices-pr"):   # need an item / a question / an
            # issue / a staged plan (their own tests: below, and test_ops_cli.py for evidence)
            continue
        # a dev-stack op takes a project from the port registry, not any name
        argv, _ = core.build_argv(op_id, {"target": "gitorio" if op_id.startswith("dev-") else "alpha", "workflow": "fleet-pulse", "fields": {},
                                          "kind": "gate", "id": "doc-check", "loop": first["loop"],
                                          "step": first["step"], "plan_id": "0123456789abcdef"})
        assert all(isinstance(a, str) for a in argv) and "bash" not in argv[0], (op_id, argv)


def test_the_release_notes_review_asks_first_and_takes_only_a_release_and_a_count():
    """releases-review is the reviewer local:release-notes (docs/RELEASE-NOTES.md): it spends, so it asks
    first; `pr` reviews one release again, `limit` caps the run, and nothing else reaches the argv."""
    op = core.OPS["releases-review"]
    assert op["confirm"] == "spend" and op["needs"] == "claude" and op["agent"] == "local:release-notes"
    argv, remote = core.build_argv("releases-review", {})
    assert argv[1:] == ["releases", "review", "--yes"] and remote is True
    argv, _ = core.build_argv("releases-review", {"pr": "o/app#20", "limit": "3"})
    assert argv[-5:] == ["--pr", "o/app#20", "--again", "--limit", "3"]
    for bad in ({"pr": "o/app"}, {"pr": "o/app#20; rm -rf ~"}, {"limit": "0"}, {"limit": "51"}, {"limit": "two"}):
        try:
            core.build_argv("releases-review", bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")
    argv, remote = core.build_argv("releases", {})
    assert argv[1:] == ["releases"] and remote is False


def test_pr_queue_ops_apply_a_plan_by_id_and_ask_first():
    """prs-act / prs-agent take only a plan id: the plan itself (targets, ops, bytes) was made from live GitHub
    and previewed, and the CLI re-plans and refuses it if it moved. With apply they write, so they ask."""
    sys.path.insert(0, str(core.REPO_ROOT / "tools"))
    from fleetcore import prqueue
    assert core.PRQ_WHO == prqueue.WHO
    argv, remote = core.build_argv("prs-act", {"plan_id": "0123456789abcdef"})
    assert argv[-5:] == ["apply", "--plan-id", "0123456789abcdef", "--expect-op", "prs-act"] and remote is False
    argv, remote = core.build_argv("prs-act", {"plan_id": "0123456789abcdef", "apply": True})
    assert argv[-1] == "--apply" and remote is True
    argv, remote = core.build_argv("prs-agent", {"plan_id": "0123456789abcdef", "apply": "true"})
    assert "prs-agent" in argv and remote is True and core.OPS["prs-agent"]["confirm"] == "spend"
    assert core.OPS["prs-agent"]["needs"] == "claude" and core.OPS["prs-act"]["exclusive"] == "prs"
    for bad in ({}, {"plan_id": "../../etc"}, {"plan_id": "0123456789ABCDEF"}, {"plan_id": "0" * 17}):
        try:
            core.build_argv("prs-act", bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")
    # Standing approval: the flag and who is acting reach the engine, which decides; a standing apply
    # with no actor, or an actor that is not a label, never becomes an argv.
    argv, remote = core.build_argv("prs-act", {"plan_id": "0123456789abcdef", "apply": True, "standing": True, "actor": "claude-code"})
    assert argv[-4:] == ["--apply", "--standing", "--actor", "claude-code"] and remote is True
    assert core.build_argv("prs-act", {"plan_id": "0123456789abcdef", "apply": True, "actor": "amr"})[0][-3:] == ["--apply", "--actor", "amr"]
    for bad in ({"standing": True}, {"standing": True, "actor": "two words"}, {"actor": "--apply"}, {"actor": "x" * 65}):
        try:
            core.build_argv("prs-act", {"plan_id": "0123456789abcdef", "apply": True, **bad})
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")
    assert {"standing", "actor"} <= set(core.OPS["prs-act"]["params"])
    assert core.build_argv("prs", {"who": "amr"})[0][-2:] == ["--who", "amr"]
    try:
        core.build_argv("prs", {"who": "everyone"})
    except ValueError:
        pass
    else:
        raise AssertionError("accepted an unknown who")
    jm = core.JobManager(Path(tempfile.mkdtemp()))
    try:
        jm.submit("prs-act", {"plan_id": "0123456789abcdef", "apply": True})
    except PermissionError:
        pass
    else:
        raise AssertionError("an apply ran without confirm=true")


def test_dispatch_validates_workflow_and_inputs():
    argv, remote = core.build_argv("dispatch", {"workflow": "fanout",
                                                 "fields": {"kit": "harness", "target": "gaps", "dry_run": True}})
    assert argv == ["gh", "workflow", "run", "fanout.yml", "-f", "kit=harness", "-f", "target=gaps", "-f", "dry_run=true"]
    assert remote is True  # every dispatch is a remote write
    # The inputs are read from the workflow files: the hand-kept copy refused
    # every input of these four, so none of them could be dry-run from here.
    for wf, field in (("issue-pipeline", {"dry_run": True}), ("token-rotation", {"apply": False}),
                      ("reconcile-registry", {"apply": False}), ("update-submodules", {"submodule": "bashos"})):
        argv, _ = core.build_argv("dispatch", {"workflow": wf, "fields": field})
        assert argv[:4] == ["gh", "workflow", "run", f"{wf}.yml"] and len(argv) == 6, (wf, argv)
    assert set(core.dispatchable()) == set(core.DISPATCH_WORKFLOWS)
    for params in ({"workflow": "claude"}, {"workflow": "harness-fanout"}, {"workflow": "refresh-dash"},
                   {"workflow": "fleet-pulse", "fields": {"evil": "x"}},
                   {"workflow": "fanout", "fields": {"target": "$(id)"}},
                   {"workflow": "fanout", "fields": {"kit": "nope"}},           # a choice outside its options
                   {"workflow": "fleet-pulse", "fields": {"dry_run": "yes"}},   # a boolean that is not one
                   {"workflow": "fleet-pulse", "fields": {"days": "14\n"}}):    # a trailing newline
        try:
            core.build_argv("dispatch", params)
        except ValueError:
            continue
        raise AssertionError(f"accepted {params}")


def test_workflow_new_argv_is_validated_and_local():
    argv, remote = core.build_argv("workflow-new", {"kind": "agent-loop", "id": "nightly-audit", "name": "Nightly Audit",
                                                     "cron": "37 12 * * *", "purpose": "Audit: the fleet."})
    assert argv[1:] == ["workflows", "new", "--kind", "agent-loop", "--id", "nightly-audit", "--write", "--name",
                        "Nightly Audit", "--cron", "37 12 * * *", "--purpose", "Audit: the fleet."] and remote is False
    argv, _ = core.build_argv("workflow-new", {"kind": "gate", "id": "doc-check", "purpose": "Line one.\r\nLine two."})
    assert argv[-1] == "Line one.\nLine two.", "a pasted CRLF purpose is normalised, not refused"
    for bad in ({"kind": "nope", "id": "x-y"}, {"kind": "gate", "id": "Bad Id"}, {"kind": "gate", "id": "ok", "name": "a$b"},
                {"kind": "gate", "id": "ok", "name": "-beta"},
                {"kind": "loop", "id": "ok", "cron": "$(id) * * * *"}, {"kind": "gate", "id": "ok", "purpose": "a\x07b"}):
        try:
            core.build_argv("workflow-new", bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")


def test_workflow_routes_atlas_lint_and_scaffold():
    """Over HTTP: the atlas answers with the console's joins, a draft lints
    without being written, and a bad scaffold is a 400 that says why."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app

    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    doc = client.get("/api/workflows").json()
    assert doc["schema"] == "workflow-atlas/v1" and doc["summary"]["workflows"] == len(doc["workflows"])
    pulse = next(w for w in doc["workflows"] if w["id"] == "fleet-pulse")
    assert pulse["loop"] == "fleet_pulse" and pulse["dispatchable"] and pulse["dispatch_inputs"]
    assert not next(w for w in doc["workflows"] if w["id"] == "drift-check")["dispatchable"]
    r = client.post("/api/workflows/lint", json={"text": "on: push\njobs:\n  a:\n    runs-on: x\n    steps: [{run: echo}]\n"})
    assert r.status_code == 200 and {"permissions", "timeout"} <= {f["rule"] for f in r.json()["findings"]}
    agent = client.post("/api/workflows/scaffold", json={"kind": "agent-loop", "id": "nightly-audit"}).json()
    as_draft = {f["rule"] for f in client.post("/api/workflows/lint", json={"text": agent["text"]}).json()["findings"]}
    as_file = [f["message"] for f in client.post("/api/workflows/lint", json={"text": agent["text"], "id": "nightly-audit"}).json()["findings"]]
    assert {"cron-declared", "ai-budget"} <= as_draft and any("schedule.nightly_audit" in m for m in as_file), as_file
    assert client.post("/api/workflows/lint", json={"text": "on: push", "id": "../x"}).status_code == 400
    r = client.post("/api/workflows/scaffold", json={"kind": "gate", "id": "doc-check"})
    assert r.status_code == 200 and r.json()["findings"] == [] and "pull_request" in r.json()["text"]
    assert not (core.REPO_ROOT / ".github" / "workflows" / "doc-check.yml").exists(), "a preview writes nothing"
    r = client.post("/api/workflows/scaffold", json={"kind": "nope", "id": "x-y"})
    assert r.status_code == 400 and "kind" in r.json()["detail"]
    h = client.get("/api/workflows/health", params={"days": 7}).json()
    assert "present" in h and isinstance(h["workflows"], list)


def test_graph_and_learning_routes_serve_the_shared_views():
    """Over HTTP: the graph answers one question per request with the document
    the CLI and the MCP print, an unknown node is a 404 that names it, and
    learning answers in shadow whether or not this machine has a lake."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app

    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    doc = client.get("/api/graph").json()
    assert doc["schema"] == "fleet-graph/v1" and doc["check"]["error"] == 0 and doc["nodes"] > 800, doc.get("check")
    shown = client.get("/api/graph", params={"action": "show", "node": "loop:hub/fleet-pulse"}).json()
    assert shown["out"]["runs"]["nodes"][0]["id"] == "workflow:bamr87/bamr87:fleet-pulse"
    hit = client.get("/api/graph", params={"action": "impact", "node": "action:bamr87/bamr87:claude-cost", "depth": 1}).json()
    assert "workflow:bamr87/bamr87:fleet-pulse" in {n["id"] for n in hit["nodes"]}
    r = client.get("/api/graph", params={"action": "show", "node": "no-such-node-anywhere"})
    assert r.status_code == 404 and "no node matches" in r.json()["detail"]
    assert client.get("/api/graph", params={"action": "impact"}).status_code == 400          # no node
    assert client.get("/api/graph", params={"action": "nonsense"}).status_code == 400
    assert client.get("/api/graph", params={"action": "find", "kind": "widget"}).status_code == 400
    rep = client.get("/api/graph", params={"action": "report", "node": ".github/workflows/fleet-pulse.yml", "depth": 1}).json()
    assert rep["markdown"].startswith("### Change impact: `.github/workflows/fleet-pulse.yml`") and rep["count"] > 0, rep.get("count")
    same = client.get("/api/graph", params={"action": "diff", "base": "HEAD"}).json()       # read from git objects
    assert same["base"]["label"].startswith("HEAD (") and same["head"]["label"] == "this checkout", same["base"]
    for bad in ("--output=x", "a..b", "no-such-ref-anywhere"):                               # an option, a range, unknown
        assert client.get("/api/graph", params={"action": "diff", "base": bad}).status_code in (400, 422), bad
    loops = client.get("/api/graph", params={"action": "export", "kind": "loop"}).json()
    assert loops["nodes"] and {n["kind"] for n in loops["nodes"]} == {"loop"}
    with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"DASH_LAKE_DIR": tmp}):  # no lake here
        learning = client.get("/api/learn", params={"loop": "repo-scout"}).json()
        assert learning["schema"] == "learning/v1" and learning["mode"] == "shadow"
        assert learning["available"] is False and "lake" in learning["reason"]
    assert client.get("/api/learn", params={"loop": "no-such-loop"}).status_code == 400
    for op in ("graph-check", "learn-status", "learn-plan"):                                   # the page can run them
        argv = core.OPS[op]["argv"]({})
        assert argv[0] == core.DASH and not core.OPS[op].get("remote"), op


def test_decisions_route_serves_the_queue_and_never_the_token():
    """Over HTTP: /api/decisions is the document `tools/dash decisions --json`
    prints, from the local index. A read of GitHub uses the console's own
    identity inside the budget the request gave; the token never comes back;
    a bad filter is refused; and the two operations are local reads."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app
    import decision_index

    pr = {"__typename": "PullRequest", "id": "PR_1", "number": 7, "title": "docs: amend the merge gate",
          "url": "https://github.com/bamr87/bamr87/pull/7", "createdAt": "2026-11-01T00:00:00Z",
          "updatedAt": "2026-11-02T00:00:00Z", "author": {"login": "bamr87", "__typename": "User"},
          "repository": {"nameWithOwner": "bamr87/bamr87", "isPrivate": False},
          "labels": {"nodes": [{"name": "needs-amr"}]}, "isDraft": False, "baseRefName": "main", "headRefName": "docs/x"}
    seen = []

    def github(query, variables, tok, timeout):
        seen.append((tok, timeout))
        if "nodes(ids" in query:
            return 200, {}, {"data": {"nodes": [{"id": "PR_1", "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN",
                                                 "reviewDecision": None, "autoMergeRequest": None,
                                                 "files": {"totalCount": 1, "nodes": [{"path": "docs/constitution.md"}]},
                                                 "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": "SUCCESS"}}}]}}]}}
        rows = [pr] if "is:pr" in variables["q"] else []
        count = "repositoryCount" if "type:REPOSITORY" in query else "issueCount"
        return 200, {}, {"data": {"search": {count: len(rows), "pageInfo": {"hasNextPage": False, "endCursor": None},
                                             "nodes": rows}}}

    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    with tempfile.TemporaryDirectory() as tmp, \
            mock.patch.dict(os.environ, {"DASH_DECISIONS_INDEX": str(Path(tmp) / "index.json")}), \
            mock.patch.object(decision_index, "_http", github), \
            mock.patch.object(console_app.ghl, "token_source", lambda: ("GH_TOKEN", "tok-from-the-console")):
        empty = client.get("/api/decisions", params={"refresh": "never"}).json()       # no index, and no call
        assert (empty["schema"], empty["status"], empty["items"], seen) == ("decision-queue/v1", "unavailable", [], [])
        r = client.get("/api/decisions", params={"budget": 5})
        doc = r.json()
        assert r.status_code == 200 and doc["status"] == "fresh" and doc["source"] == "live", doc
        assert doc["items"][0]["kinds"] == ["needs_amr", "ratification", "ready_to_merge"], doc["items"]
        assert doc["counts"]["needs_amr"] == 1 and doc["budget_s"] == 5
        assert len(seen) == 4 and {tok for tok, _ in seen} == {"tok-from-the-console"}
        assert all(timeout <= 5 for _, timeout in seen), "every query is held inside the request's budget"
        assert "tok-from-the-console" not in r.text and "tok-from-the-console" not in (Path(tmp) / "index.json").read_text()
        cached = client.get("/api/decisions", params={"kind": "ratification", "repo": "bamr87/bamr87"}).json()
        assert cached["source"] == "cache" and cached["matched"] == 1 and len(seen) == 4, "inside the TTL: no call"
        assert client.get("/api/decisions", params={"kind": "everything"}).status_code == 400
        assert client.get("/api/decisions", params={"refresh": "sometimes"}).status_code == 400
        assert client.get("/api/decisions", params={"repo": "../etc"}).status_code == 400
        for bad in ({"kind": "NOT-A-KIND"}, {"limit": 9999}, {"budget": 999}):
            assert client.get("/api/decisions", params=bad).status_code == 422, bad
    argv, remote = core.build_argv("decisions", {})                                            # the page can run them
    assert argv == [core.DASH, "decisions", "queue", "--repos"] and remote is False
    argv, remote = core.build_argv("decisions-refresh", {})
    assert argv == [core.DASH, "decisions", "refresh"] and remote is False


def test_nodes_route_is_the_shared_status_document_and_never_probes_an_off_node():
    """Over HTTP: /api/nodes is fleetcore.nodes.status_doc — the same keys
    `tools/dash node status --json` prints and the MCP's fleet_nodes returns.
    The committed model ships x870e disabled, so no argv may name it (no ssh,
    no docker -H); a node that does not answer is `unknown` with a 200, never a
    5xx; polls inside the TTL share one answer; the snapshot probes nothing."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    import subprocess as sp
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app
    nodes = core._fleet_nodes()

    calls: list[list[str]] = []

    def run(argv, **kw):  # every probe nodes.py and fleetcore.host make goes through here
        calls.append(list(argv))
        if argv[:2] == ["docker", "info"]:
            return sp.CompletedProcess(argv, 0, json.dumps({"NCPU": 4, "MemTotal": 2**33}), "")
        raise sp.TimeoutExpired(argv, kw.get("timeout") or 0)  # nothing else answers in time

    model = nodes.load_model()
    off = [h for h in model.workload() if not h.enabled]
    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    core._NODES.clear()
    with mock.patch.object(sp, "run", run):
        r = client.get("/api/nodes")
        again = client.get("/api/nodes")
        direct = nodes.status_doc(timeout=1)
    core._NODES.clear()
    assert r.status_code == 200, r.text
    doc = r.json()
    assert set(doc) == set(direct) and doc["schema"] == "fleet-nodes/v1", set(doc) ^ set(direct)
    assert [set(n) for n in doc["nodes"]] == [set(n) for n in direct["nodes"]]
    assert again.json()["generated_at"] == doc["generated_at"], "inside the TTL the page's polls share one answer"
    by = {n["name"]: n for n in doc["nodes"]}
    edge = by[doc["edge"]]
    assert edge["status"] == "up" and edge["docker_error"] and edge["capacity"]["cpus"] == 4, edge
    assert doc["drift"] is None and doc["drift_read"] == [], "the edge's containers were not read: drift is not read"
    for h in off:
        assert by[h.name]["status"] == "off" and by[h.name]["probed"] is False
        named = [a for a in calls if h.name in " ".join(a) or (h.ssh and h.ssh in a) or "-H" in a]
        assert not named, f"{h.name} is not enabled and was probed: {named}"
    with mock.patch.object(sp, "run", side_effect=AssertionError("the snapshot probed something")):
        snap = core.nodes_doc(probe=False)
    assert snap["probed"] is False and {n["status"] for n in snap["nodes"]} <= {"off", "unprobed"}
    assert snap["drift"] is None and snap["drift_read"] == []


def test_gh_projects_routes_read_every_owner_page_items_and_write_nothing():
    """Over HTTP: /api/gh-projects is every owner in one document, each with its projects or an explicit
    scope_missing; /api/gh-projects/{id}/items is paged and capped; the console's own GitHub identity is
    used and never echoed; no route under /api/gh-projects takes anything but GET (epic #468 P1)."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app
    import gh_projects as gp

    fx = json.loads((Path(__file__).resolve().parent / "test_gh_projects_fixtures.json").read_text())
    seen: list[str] = []

    def github(query, variables, tok, timeout=20):
        seen.append(tok)
        assert timeout <= 20
        if "projectsV2(first" in query:
            if "organization(" in query:
                return {"errors": [{"type": "INSUFFICIENT_SCOPES", "message": "needs read:project"}], "data": None}
            return fx["projects_user.json"]
        if variables["id"] == "PVT_gone":
            return {"data": {"node": None}, "errors": [{"type": "NOT_FOUND", "message": "Could not resolve to a node"}]}
        return fx["items.json"]

    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    env = {k: v for k, v in os.environ.items() if k not in ("PROJECTS_TOKEN", "GH_TOKEN", "GITHUB_TOKEN")}
    gp.clear_cache()
    try:
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(gp, "_http", github), \
                mock.patch.object(gp, "BUDGET", gp.CallBudget()), \
                mock.patch.object(console_app.ghl, "token_source", lambda: ("GH_TOKEN", "tok-from-the-console")):
            r = client.get("/api/gh-projects")
            doc = r.json()
            assert r.status_code == 200 and doc["schema"] == "gh-projects/v1", r.text[:300]
            assert [o["login"] for o in doc["owners"]] == [login for _, login in gp.OWNERS]
            assert doc["owners"][0]["status"] == "ok" and doc["projects"][0]["number"] == 14
            assert {o["status"] for o in doc["owners"][1:]} == {"scope_missing"} and doc["scope_missing"] is True
            assert (doc["status"], doc["token_source"]) == ("partial", "GH_TOKEN")
            assert set(seen) == {"tok-from-the-console"} and "tok-from-the-console" not in r.text
            assert client.get("/api/gh-projects").json()["source"] == "cache" and len(seen) == 5, "inside the TTL"
            assert client.get("/api/gh-projects", params={"owner": "bamr87"}).json()["status"] == "fresh"
            items = client.get("/api/gh-projects/PVT_fleet/items", params={"limit": 1}).json()
            assert (items["total"], len(items["items"]), items["next_offset"]) == (2, 1, 1), items
            assert items["items"][0]["refs"] == ["FR12", "HUB-031"] and "ghp_" not in json.dumps(items)
            assert client.get("/api/gh-projects/PVT_fleet/items", params={"kind": "pr"}).json()["matched"] == 1
            gone = client.get("/api/gh-projects/PVT_gone/items")
            assert gone.status_code == 404 and "Could not resolve" in gone.json()["detail"], gone.text
            assert client.get("/api/gh-projects/not-a-project/items").status_code == 400
            assert client.get("/api/gh-projects", params={"owner": "someone-else"}).status_code == 400
            for path, bad in (("/api/gh-projects", {"budget": 999}), ("/api/gh-projects/PVT_fleet/items", {"limit": 501}),
                              ("/api/gh-projects/PVT_fleet/items", {"offset": -1}),
                              ("/api/gh-projects/PVT_fleet/items", {"kind": "epic"})):
                assert client.get(path, params=bad).status_code == 422, (path, bad)
            os.environ["PROJECTS_TOKEN"] = "projects-scoped"
            assert client.get("/api/gh-projects").json()["token_source"] == "PROJECTS_TOKEN"
            assert seen[-1] == "projects-scoped"
            del os.environ["PROJECTS_TOKEN"]
            gp.clear_cache()
            n = len(seen)
            with mock.patch.object(console_app.ghl, "token_source", lambda: (None, None)):
                none = client.get("/api/gh-projects").json()
                assert none["status"] == "scope_missing" and none["source"] == "none" and len(seen) == n, none
                assert all(o["status"] == "scope_missing" for o in none["owners"]) and "PROJECTS_TOKEN" in none["hint"]
            for method in ("post", "put", "patch", "delete"):
                for path in ("/api/gh-projects", "/api/gh-projects/PVT_fleet/items"):
                    assert getattr(client, method)(path).status_code in (404, 405), (method, path)
    finally:
        gp.clear_cache()
    for route in console_app.app.routes:
        if getattr(route, "path", "").startswith("/api/gh-projects"):
            assert set(route.methods) <= {"GET", "HEAD"}, (route.path, route.methods)
def test_pr_queue_routes_read_plan_and_never_apply():
    """Over HTTP: /api/prs is the queue (refresh=never reads no GitHub), a bad filter is refused, a plan is
    refused before any GitHub read when its targets are malformed, a stored plan and result are served by
    id only, and no route writes to GitHub: applying is the prs-act job behind the confirm."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app
    import pr_queue

    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    with tempfile.TemporaryDirectory() as tmp, \
            mock.patch.dict(os.environ, {"DASH_DECISIONS_INDEX": str(Path(tmp) / "index.json"),
                                         "DASH_PRQUEUE_DIR": str(Path(tmp) / "prqueue")}), \
            mock.patch.object(pr_queue, "run", side_effect=AssertionError("no gh call may run")):
        doc = client.get("/api/prs", params={"refresh": "never"}).json()
        assert (doc["schema"], doc["status"], doc["rows"]) == ("pr-queue/v1", "unavailable", []), doc
        assert {a["id"]: a["enabled"] for a in doc["actions"]}["merge"] is True    # merge on green (§ 36.2)
        assert client.get("/api/prs", params={"refresh": "never", "kind": "everything"}).status_code == 400
        assert client.get("/api/prs", params={"refresh": "never", "gate": "maybe"}).status_code == 422
        assert client.post("/api/prs/plan", json={"action": "ready", "prs": ["not a ref"]}).status_code == 400
        assert client.post("/api/prs/plan", json={"action": "explode", "prs": ["o/a#1"]}).status_code == 400
        assert client.post("/api/prs/plan", json={"action": "ready", "prs": []}).status_code == 422
        assert client.get("/api/prs/plan/0123456789abcdef").status_code == 404
        assert client.get("/api/prs/plan/../../etc").status_code in (400, 404)
        assert client.get("/api/prs/result/zz").status_code == 400
        # The agent's view, the groups and standing approval, on since amendment flow-first (§ 36.2).
        compact = client.get("/api/prs", params={"refresh": "never", "view": "compact", "group": "decide", "offset": 5}).json()
        assert (compact["view"], compact["offset"], compact["groups"], compact["hygiene"]) == ("compact", 5, [], []), compact
        assert compact["standing"]["enabled"] is True and compact["switches"]["standing"] is True
        acts = {a["id"]: a for a in doc["actions"]}
        assert acts["ask"]["reversible"] and not acts["decide"]["reversible"]
        assert not acts["decide"]["standing"] and not acts["close"]["standing"] and acts["merge"]["standing"]
        assert client.get("/api/prs", params={"refresh": "never", "group": "everything"}).status_code == 400
        assert client.get("/api/prs", params={"refresh": "never", "view": "huge"}).status_code == 422
        # One pull request in full: only a fleet repo, by a well-formed reference, and refused before any read.
        assert client.get("/api/prs/detail", params={"pr": "stranger/elsewhere#1"}).status_code == 400
        assert client.get("/api/prs/detail", params={"pr": "not a ref"}).status_code == 400
        assert client.get("/api/prs/detail").status_code == 422
        # The plans: nothing waits, nothing was applied, and the state is one of three.
        plans = client.get("/api/prs/plans").json()
        assert (plans["schema"], plans["plans"], plans["counts"]) == ("pr-queue-plans/v1", [], {"pending": 0, "applied": 0, "stale": 0}), plans
        assert plans["standing"]["enabled"] is True and plans["audit"] == []
        assert client.get("/api/prs/plans", params={"state": "everything"}).status_code == 422
        # A question needs its options, and who proposes a plan is a short label.
        assert client.post("/api/prs/plan", json={"action": "ask", "prs": ["o/a#1"], "params": {"question": "Flag?"}}).status_code == 400
        assert client.post("/api/prs/plan", json={"action": "ready", "prs": ["o/a#1"], "by": "x" * 65}).status_code == 422
    routes = {getattr(r, "path", "") for r in console_app.app.routes}
    assert not any(p.startswith("/api/prs") and ("apply" in p or "merge" in p) for p in routes), routes


def test_a_dev_stack_op_names_one_project_from_the_port_registry():
    """The Apps page starts a project's stack. Only a compose-hosted project in
    _data/ports.yml: never the hub (the core is `tools/dash up`'s, and stopping
    it stops the console serving the page), never --all, nothing a request invents."""
    known = core.stack_projects()
    assert "gitorio" in known and "bamr87" not in known and "cv-pro" not in known, known
    assert core.build_argv("dev-up", {"target": "gitorio"}) == ([core.DASH, "dev", "up", "gitorio"], False)
    assert core.build_argv("dev-down", {"target": "gitorio"}) == ([core.DASH, "dev", "down", "gitorio"], False)
    assert core.build_argv("dev-logs", {"target": "gitorio"}) == ([core.DASH, "dev", "logs", "gitorio", "--once"], False)
    for op in ("dev-up", "dev-down", "dev-logs"):
        for bad in ("bamr87", "hub", "--all", "cv-pro", "no-such", "", "gitorio; rm -rf /", "../gitorio"):
            try:
                core.build_argv(op, {"target": bad})
            except ValueError:
                continue
            raise AssertionError(f"{op} accepted {bad!r}")
    listed = {o["id"]: o for o in core.list_ops()}
    assert not listed["dev-up"]["remote_write"] and listed["dev-up"]["exclusive"] == "stack", listed["dev-up"]
    assert core._exclusive_key("dev-up", {"target": "gitorio"}) == core._exclusive_key("dev-down", {"target": "gitorio"})
    assert core._exclusive_key("dev-up", {"target": "gitorio"}) != core._exclusive_key("dev-up", {"target": "law-ai"})
    assert core.OPS["dev-logs"].get("exclusive") is None, "reading logs must not wait on a start"
    # every compose-hosted local target the launcher offers can be started by
    # these operations; a devenv-hosted one (served inside the workspace
    # container) is not a stack, so the page offers its terminal command instead
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from fleetcore import apps as fapps
    doc = fapps.apps_view(core.REPO_ROOT)
    local = [t for r in doc["apps"] for t in r["targets"] if t["kind"] == "local"]
    stacks = [t for t in local if t["host"] == "compose"]
    assert stacks and all(t["project"] in known for t in stacks), "a Local target names a project dev-up refuses"
    devenv = [t for t in local if t["host"] == "devenv"]
    assert devenv and all(t["project"] not in known and t["start"].startswith("docker compose exec ") for t in devenv), devenv
    assert {t["host"] for t in local} == {"compose", "devenv"}, "a Local target from a host no one can start"


def test_lake_ops_argv_shapes_and_status_document():
    argv, remote = core.build_argv("lake-sync", {"days": "3", "target": "alpha", "jobs": "all", "logs": "none"})
    assert argv[1:] == ["lake", "sync", "--days", "3", "--repo", "alpha", "--jobs", "all", "--logs", "none"], argv
    assert remote is False  # the lake writes to disk, never to GitHub
    argv, _ = core.build_argv("lake-sync", {})
    assert argv[-7:] == ["sync", "--days", "7", "--jobs", "ai", "--logs", "ai"], argv
    for bad in ({"jobs": "everything"}, {"target": "a/b"}, {"logs": "all; rm -rf /"}, {"days": 0}):
        try:
            core.build_argv("lake-sync", bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")
    argv, remote = core.build_argv("lake-export", {"local": True, "dry_run": True, "force": "1"})
    assert argv[1:] == ["lake", "export", "--days", "7", "--local", "--dry-run", "--force"], argv
    assert remote is False
    argv, _ = core.build_argv("lake-status", {})
    assert argv[1:] == ["lake", "status"]
    import json
    s = core.lake_status(probe=False)
    assert "present" in s and s["phoenix"]["collector"] and "lake_dir" in s
    json.dumps(s)
    json.dumps(core.lake_runs(5))
    json.dumps(core.lake_lines())
    caps = core.capabilities()
    assert isinstance(caps["otel_exporter"], bool) and caps["phoenix"]["collector"] and isinstance(caps["lake_present"], bool)


def test_lake_recall_document_and_route():
    """bamr87/bamr87#546: /api/lake/recall is `lake recall --json` over the lake
    the console reads: read-only, one result per session, each excerpt redacted.
    A query with no words is a 422, a missing lake is a document."""
    fl = core._lake_module()
    tmp = Path(tempfile.mkdtemp(prefix="console-recall-"))
    at = fl.utcnow() - fl.dt.timedelta(hours=2)
    recs = [{"type": "user", "timestamp": fl.iso(at), "sessionId": "s1", "cwd": "/w/alpha",
             "message": {"role": "user", "content": "where are the deploy notes"}},
            {"type": "assistant", "timestamp": fl.iso(at + fl.dt.timedelta(seconds=5)), "sessionId": "s1",
             "uuid": "u1", "message": {"id": "m1", "model": "claude-sonnet-5", "usage": {"input_tokens": 1},
                                       "content": [{"type": "text", "text": "The deploy notes are in "
                                                    "/Users/alice/notes/deploy.md"}]}}]
    try:
        conn = fl.connect(tmp)
        fl.store_session(conn, fl.session_facts(recs, "/x/s1.jsonl"))
        conn.commit()
        conn.close()
        with mock.patch.object(core, "LAKE_DIR", tmp):
            doc = core.lake_recall("deploy notes md")
            assert doc["schema"] == "lake-recall/v1" and [r["key"] for r in doc["results"]] == ["session:s1"], doc
            assert "/Users/alice" not in json.dumps(doc) and "~/notes/deploy.md" in doc["results"][0]["excerpt"], doc
            try:
                core.lake_recall("  ?? ")
            except ValueError:
                pass
            else:
                raise AssertionError("a query with no words was answered")
        with mock.patch.object(core, "LAKE_DIR", tmp / "nowhere"):
            assert core.lake_recall("x")["present"] is False
        try:
            from fastapi.testclient import TestClient
        except ImportError:
            print("    (skipped the route half: fastapi not installed)")
            return
        import app as console_app

        client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
        with mock.patch.object(core, "LAKE_DIR", tmp):
            r = client.get("/api/lake/recall", params={"q": "deploy notes", "limit": 5})
            assert r.status_code == 200 and [x["key"] for x in r.json()["results"]] == ["session:s1"], r.text
            for params in ({"q": "?? !!"}, {"q": ""}, {}, {"q": "x", "limit": 51}, {"q": "x", "days": 0}):
                assert client.get("/api/lake/recall", params=params).status_code == 422, params
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_content_ops_argv_and_only_apply_is_remote():
    argv, remote = core.build_argv("content-sync", {"target": "lifehacker.dev", "no_fetch": True})
    assert argv[1:] == ["content", "sync", "--site", "lifehacker.dev", "--no-fetch"], argv
    assert remote is False  # the atlas writes to the lake, never to GitHub
    argv, _ = core.build_argv("content-sync", {})
    assert argv[1:] == ["content", "sync"], argv
    argv, remote = core.build_argv("content-file", {"target": "it-journey"})
    assert argv[1:] == ["content", "file", "--site", "it-journey"] and remote is False, argv
    argv, remote = core.build_argv("content-file", {"target": "it-journey", "apply": True})
    assert argv[-1] == "--apply" and remote is True, "filing issues is a GitHub write — confirm-gated"
    for op, bad in (("content-file", {}), ("content-file", {"target": "a b"}), ("content-brief", {"target": "../x"}),
                    ("content-sync", {"target": "x;rm"})):
        try:
            core.build_argv(op, bad)
        except ValueError:
            continue
        raise AssertionError(f"{op} accepted {bad}")
    for bad_site, bad_view in (("../etc", "all"), ("demo", "everything"), ("demo", "pillar:Bad Id")):
        try:
            core.content_documents(bad_site, view=bad_view)
        except ValueError:
            continue
        raise AssertionError(f"content_documents accepted {bad_site!r} {bad_view!r}")
    import json
    doc = core.content_report()
    assert "present" in doc and "declared" in doc and "sites" in doc, doc.keys()
    # the topic loop read back (content_atlas.in_flight) rides on every analyzed site
    assert all("in_flight" in a for a in doc["sites"]), [a["site"] for a in doc["sites"] if "in_flight" not in a]
    json.dumps(doc)
    try:
        core.content_report("no-such-site")
    except ValueError:
        pass
    else:
        raise AssertionError("an undeclared site must be refused")


def test_observe_ops_argv_shapes_and_the_destructive_one_is_gated():
    """The Observe tab's operations.

    Two properties matter here. Every parameter reaches the process as an argv
    ELEMENT, never as a shell string — the compose verb is a literal chosen in
    core.py, so no request body can reach that command line. And exactly one of
    these is irreversible, so exactly one requires a confirm.
    """
    argv, remote = core.build_argv("observe-ship", {"days": "3", "target": "alpha", "dry_run": True})
    assert argv[1:] == ["observe", "ship", "--days", "3", "--repo", "alpha", "--dry-run"], argv
    assert remote is False, "shipping writes to a local Logstash, not to GitHub"
    argv, _ = core.build_argv("observe-ship", {})
    assert argv[1:] == ["observe", "ship", "--days", "7"], argv
    for bad in ({"days": 0}, {"days": 999}, {"target": "a/b"}, {"target": "x; rm -rf /"}):
        try:
            core.build_argv("observe-ship", bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")

    # The elk services are NAMED, not left to the profile: a bare
    # `--profile elk up` also starts everything in the DEFAULT profile, so
    # "start the log plane" would bring up devenv, console, wiki and db too.
    # The metrics profile rides along: the OTel collector + Prometheus that
    # receive Claude Code's native telemetry (FF-0003).
    up = core.build_argv("observe-up", {})[0]
    assert up[:8] == ["docker", "compose", "--profile", "elk", "--profile", "metrics", "up", "-d"], up
    assert set(up[8:]) == set(core.ELK_SERVICES) | set(core.METRICS_SERVICES), up
    down = core.build_argv("observe-down", {})[0]
    assert down[:7] == ["docker", "compose", "--profile", "elk", "--profile", "metrics", "stop"], down
    assert "-v" not in down, "down must not take the volumes with it"

    # The one that destroys data is gated even though it never touches GitHub,
    # and it goes through the CLI rather than running compose itself: a bare
    # `docker compose down -v` removes EVERY named volume in the file, which
    # would take the wiki's database and Phoenix's traces with the log plane.
    argv, remote = core.build_argv("observe-reset", {})
    assert argv[-3:] == ["observe", "reset", "--yes"], argv
    assert "down" not in argv and "-v" not in argv, "reset must not run compose down -v"
    assert remote is True, "deleting every indexed log line must require a confirm"
    try:
        # Never the default job dir: that is a live console's, and a manager
        # built on it loads (and tidies) that console's history.
        core.JobManager(Path(tempfile.mkdtemp())).submit("observe-reset", {}, confirm=False)
    except PermissionError:
        pass
    else:
        raise AssertionError("observe-reset ran without a confirm")
    # …and nothing else in the group is gated, or the tab becomes unusable.
    for oid in ("observe-status", "observe-up", "observe-down", "observe-ship", "observe-verify"):
        assert core.build_argv(oid, {})[1] is False, f"{oid} should not need a confirm"


def test_index_query_refuses_an_empty_pattern():
    doc = core.index_query("search", "  ")
    assert doc["present"] is False
    harm = core.index_query("harmonize", "")
    assert harm["present"] is False


def test_observability_document_degrades_instead_of_exploding():
    """A plane that is not running is the ORDINARY state — the stack is opt-in
    behind `--profile elk`. The tab has to render a Start button, so this
    document must come back describing the outage rather than raising."""
    import json
    doc = core.observe_status()
    assert doc["present"] is True, doc.get("error")
    for plane in ("logs", "metrics", "traces", "indexing"):
        assert plane in doc["planes"], plane
        assert doc["planes"][plane]["url"], f"{plane} has no URL to link to"
    assert doc["planes"]["indexing"]["submodules"]["declared"] > 0, \
        "the code index has no submodule scope to report"
    assert isinstance(doc["datasets"], list)
    # The Logs/Metrics pages pick the embeds' time window from the newest
    # line: without it they open on "last 7 days" and render "No data" over
    # every document a stale plane holds.
    for d in doc["datasets"]:
        assert {"oldest", "newest"} <= d.keys(), d
    assert "lake_runs" in doc, "a zero ship ledger beside indexed docs would be unexplained"
    assert doc["disk_budget_gb"] > 0
    json.dumps(doc)          # the API returns it verbatim

    # The cheap variant /api/capabilities uses must not touch the network.
    caps = core.capabilities()
    obs = caps["observability"]
    assert obs["present"] and obs["logs"]["reachable"] is None, \
        "probe=False must not report reachability it did not measure"
    assert caps["phoenix"]["collector"], "the legacy key stays for existing readers"


def test_embed_urls_and_frame_src_come_from_the_contract():
    """Both halves of the portal, and they have to agree.

    A pinned dashboard id that is not in the embed URL, or an origin missing
    from frame-src, produces the identical symptom: a blank iframe and one line
    in a browser console nobody has open.
    """
    sources = core.frame_src()
    assert sources, "no frame-src means the browser refuses every embed"
    embeds = core.observe_status()["embeds"]
    for plane in ("logs", "metrics"):
        url = embeds.get(plane)
        assert url, f"no embed URL for {plane}"
        origin = "/".join(url.split("/", 3)[:3])
        assert origin in sources, f"{plane} embeds {origin}, which frame-src does not allow"
    assert "embed=true" in embeds["logs"], "kibana would render its full chrome inside the pane"
    assert "kiosk" in embeds["metrics"], "grafana would render its full chrome inside the pane"
    for src in sources:
        assert src.startswith("http://127.0.0.1:"), f"{src} is not loopback — the planes are local-only"


def test_the_frame_policy_reads_fleet_yml_once_per_version():
    """The Content-Security-Policy is built for every response, and it used to
    parse fleet.yml each time, on the event loop: 60 ms in which no other
    response moved. An unchanged file is read once; a changed one at once."""
    observe = core._observe_module()
    saved, real = observe.FLEET_DEFAULT, observe.load_contract
    tmp = Path(tempfile.mkdtemp(prefix="console-frame-src-"))
    reads = []

    def counting(*args, **kwargs):
        reads.append(1)
        return real(*args, **kwargs)

    def write(origin: str, age: int) -> None:
        # Dated in the past: a file touched in the last two seconds is never
        # kept (fleetcore.yamlio), and this test is about the kept one.
        (tmp / "fleet.yml").write_text(f"observability:\n  portal:\n    frame_src: ['{origin}']\n", encoding="utf-8")
        past = time.time() - age
        os.utime(tmp / "fleet.yml", (past, past))

    try:
        observe.FLEET_DEFAULT, observe.load_contract = tmp / "fleet.yml", counting
        write("http://127.0.0.1:5999", 60)
        first = core.frame_src()
        assert "http://127.0.0.1:5999" in first, first
        for _ in range(5):
            assert core.frame_src() == first
        assert len(reads) == 1, f"fleet.yml was parsed {len(reads)} times for one version of it"
        first.append("https://evil.test")
        assert "https://evil.test" not in core.frame_src(), "a caller's list is its own"
        write("http://127.0.0.1:5998", 30)
        assert "http://127.0.0.1:5998" in core.frame_src(), "a changed fleet.yml must reach the policy at once"
    finally:
        observe.FLEET_DEFAULT, observe.load_contract = saved, real
        shutil.rmtree(tmp, ignore_errors=True)
    assert core.frame_src() and "http://127.0.0.1:5998" not in core.frame_src(), "the hub's own contract is back"


def test_reading_the_signals_does_not_grow_sys_path():
    """Each helper that borrows a dash-gen module prepended its directory again
    on every call, and frame_src runs for every response: a console left
    running searched a path thousands of entries long for each new import."""
    def read_everything() -> None:
        core.frame_src()
        core.describe_cron("7 * * * *")
        for borrow in (core._observe_module, core._atlas_module, core._work_module, core._content_module):
            borrow()

    read_everything()
    before = list(sys.path)
    for _ in range(3):
        read_everything()
    assert sys.path == before, f"sys.path grew by {len(sys.path) - len(before)}"


def test_documents_are_compressed_and_an_event_stream_is_not():
    """Nothing was compressed: /api/work crossed the wire as 770 KB and the
    page's script as 1.3 MB. A document and the script are now gzipped for a
    client that asks and untouched for one that does not; an event stream is
    left alone, because a compressor holds a stream back until its buffer fills."""
    try:
        from fastapi.middleware.gzip import GZipMiddleware
        from fastapi.testclient import TestClient
        from starlette.applications import Starlette
        from starlette.responses import StreamingResponse
        from starlette.routing import Route
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app

    gz = next((m for m in console_app.app.user_middleware if m.cls is GZipMiddleware), None)
    assert gz is not None, "the console compresses nothing"
    assert console_app.app.user_middleware[0] is gz, "compression must be outermost, after the headers are set"
    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    token = os.environ.get("DASH_CONSOLE_TOKEN")
    auth = {"Authorization": f"Bearer {token}"} if token else {}
    r = client.get("/api/ops", headers={**auth, "Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip", dict(r.headers)
    assert "accept-encoding" in r.headers.get("vary", "").lower(), "a cache must key on the encoding"
    assert "frame-ancestors 'self'" in r.headers.get("content-security-policy", ""), "the policy survives compression"
    plain = client.get("/api/ops", headers={**auth, "Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers and plain.json() == r.json()
    assert plain.headers.get("content-length") == str(len(plain.content)), "an uncompressed answer keeps its length"

    # /api/live/stream never ends, so the same middleware, with the console's
    # own settings, is asked about a stream that does.
    async def stream(_request):
        async def events():
            yield b"data: " + b"x" * 4096 + b"\n\n"
        return StreamingResponse(events(), media_type="text/event-stream")

    probe = Starlette(routes=[Route("/s", stream)])
    probe.add_middleware(GZipMiddleware, **gz.kwargs)
    s = TestClient(probe).get("/s", headers={"Accept-Encoding": "gzip"})
    assert s.status_code == 200 and "content-encoding" not in s.headers, "an event stream was compressed"


def test_a_signal_is_parsed_once_and_each_reader_gets_its_own_copy():
    """/api/state read ten files and parsed all of them for every request.
    Now a file is parsed once per version, and because every reader gets its
    own copy, one request's edits to a document never reach the next."""
    assert core.load_yaml(core.DATA / "no-such-signal.yml") is None
    assert core.load_yaml(core.DATA) is None, "a directory is unreadable, not a crash"
    first = core.load_yaml(core.DATA / "fleet.yml")
    assert isinstance(first, dict) and first.get("hub"), "the hub's own contract"
    first.clear()
    again = core.load_yaml(core.DATA / "fleet.yml")
    assert again.get("hub"), "a reader's change leaked into the next read"
    tmp = Path(tempfile.mkdtemp(prefix="console-load-yaml-"))
    try:
        (tmp / "bad.yml").write_text("a: [1, 2\n", encoding="utf-8")
        assert core.load_yaml(tmp / "bad.yml") is None, "a signal that does not parse is absent"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_the_policy_names_exactly_the_origins_the_apps_page_frames():
    """The Apps page frames a fleet frontend and asks its address whether it
    answers. An origin missing from frame-src or connect-src fails the same
    silent way an observability embed does; an origin too many is a hole in
    the policy. Both lists are the launcher's own, and nothing wider."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from fleetcore import apps as fapps

    doc = fapps.apps_view(core.REPO_ROOT)
    wanted = fapps.origins(doc["apps"])
    assert wanted, "the launcher frames nothing"
    assert fapps.target_origins(core.REPO_ROOT) == wanted
    for a in doc["apps"]:
        for t in a["targets"]:
            if a["embed"] == "frame":
                assert fapps.origin(t["url"]) in wanted, f"{a['id']}:{t['id']} would be refused by the policy"
    for o in wanted:
        assert re.match(r"^https://[a-z0-9.\-]+$|^http://127\.0\.0\.1:\d{2,5}$", o), \
            f"{o}: a framed origin is an https site or a loopback dev port"
    # A registry value cannot smuggle a directive, a wildcard or credentials in.
    for crafted in ("https://x.test; script-src *", "https://x.test script-src", "https://user:pw@x.test/",
                    "https://*.x.test/", "javascript:alert(1)", "//x.test/", "ftp://x.test/", "", None):
        assert fapps.origin(crafted) is None, crafted
    try:
        from fastapi.testclient import TestClient  # noqa: F401
    except ImportError:
        print("    (policy header skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app

    policy = dict(d.strip().split(" ", 1) for d in console_app.content_policy("/apps", "127.0.0.1:4001").split(";"))
    for directive in ("frame-src", "connect-src"):
        listed = policy[directive].split()
        missing = [o for o in wanted if o not in listed]
        assert not missing, f"{directive} lacks {missing}"
        assert "*" not in policy[directive], f"{directive} carries a wildcard"
    extra = set(policy["frame-src"].split()) - set(wanted) - set(core.frame_src()) - {"'self'"}
    assert not extra, f"frame-src allows origins no registry declares: {sorted(extra)}"
    assert policy["script-src"] == "'self'" and policy["frame-ancestors"] == "'self'"


def test_the_apps_route_serves_the_launcher():
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app

    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    r = client.get("/api/apps")
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["schema"] == "fleet-launcher/v1" and doc["summary"]["apps"] == len(doc["apps"]) > 0
    assert [v["id"] for v in doc["viewports"]] == list(core.load_yaml(core.REPO_ROOT / "test" / "verify" / "verify.yml")["viewports"])
    # Addresses only: nothing in the document says what a port answered.
    assert not ({"ok", "status_code", "reachable", "frameable"} & {k for a in doc["apps"] for t in a["targets"] for k in t})


def test_a_repos_readme_comes_from_its_registry_checkout_and_nowhere_else():
    """The generated repo app shows a repo's README (ADR 0005 F1). The path is
    the registry's submodule_path, never the request's; it must sit directly
    under projects/; a symlink is not followed; a long file is cut and says so;
    and what is missing says why instead of failing."""
    saved = (core.REPO_ROOT, core.DATA)
    tmp = Path(tempfile.mkdtemp(prefix="console-readme-"))
    try:
        (tmp / "_data").mkdir()
        (tmp / "_data" / "projects.yml").write_text(
            "- {name: has, submodule_path: projects/has}\n"
            "- {name: long, submodule_path: projects/long}\n"
            "- {name: empty, submodule_path: projects/empty}\n"
            "- {name: bare, submodule_path: projects/bare}\n"
            "- {name: linked, submodule_path: projects/linked}\n"
            "- {name: escape, submodule_path: ../outside}\n"
            "- {name: deep, submodule_path: projects/has/nested}\n"
            "- {name: external}\n", encoding="utf-8")
        for d in ("has", "long", "empty", "bare", "linked"):
            (tmp / "projects" / d).mkdir(parents=True)
        (tmp / "projects" / "has" / "README.md").write_text("# has\n\nhello", encoding="utf-8")
        (tmp / "projects" / "has" / "nested").mkdir()
        (tmp / "projects" / "has" / "nested" / "README.md").write_text("nested", encoding="utf-8")
        (tmp / "projects" / "long" / "README.md").write_text("x" * (core.README_CAP + 10), encoding="utf-8")
        (tmp / "projects" / "bare" / "main.rs").write_text("fn main() {}", encoding="utf-8")
        outside = Path(tempfile.mkdtemp(prefix="console-readme-outside-"))
        (outside / "README.md").write_text("SECRET outside the tree", encoding="utf-8")
        (tmp / "projects" / "linked" / "README.md").symlink_to(outside / "README.md")
        (tmp.parent / "outside").mkdir(exist_ok=True)
        core.REPO_ROOT, core.DATA = tmp, tmp / "_data"

        got = core.project_readme("has")
        assert got == {"present": True, "path": "projects/has/README.md", "markdown": "# has\n\nhello", "truncated": False}, got
        long = core.project_readme("long")
        assert long["truncated"] is True and len(long["markdown"]) == core.README_CAP
        assert core.project_readme("empty") == {"present": False, "reason": "not checked out on this machine"}
        assert core.project_readme("bare") == {"present": False, "reason": "it has no README file"}
        assert core.project_readme("external")["present"] is False
        for name in ("linked", "escape", "deep"):
            got = core.project_readme(name)
            assert got["present"] is False and "SECRET" not in json.dumps(got), f"{name}: {got}"
        blob = json.dumps([core.project_readme(n) for n in ("has", "long", "empty", "bare")])
        assert str(tmp) not in blob, "an absolute path of this machine is in the README document"
        for bad in ("../has", "has/../../x", "", "has; rm"):
            try:
                core.project_readme(bad)
            except ValueError:
                continue
            raise AssertionError(f"accepted {bad!r}")
        try:
            core.project_readme("nope")
        except KeyError:
            pass
        else:
            raise AssertionError("an unknown project has no README to offer")
    finally:
        core.REPO_ROOT, core.DATA = saved
        shutil.rmtree(tmp, ignore_errors=True)
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (route skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app

    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    assert client.get("/api/project/nope/readme").status_code == 404
    name = next(p["name"] for p in core.load_yaml(core.DATA / "projects.yml") if p.get("submodule_path"))
    r = client.get(f"/api/project/{name}/readme")
    assert r.status_code == 200 and set(r.json()) <= {"present", "reason", "path", "markdown", "truncated"}, r.text


def test_the_observability_contract_block_is_editable_from_the_config_tab():
    keys = [s["key"] for s in core.CONFIG_SECTIONS]
    assert "observability" in keys, "retention would be terminal-only to change"
    section = next(s for s in core.CONFIG_SECTIONS if s["key"] == "observability")
    for field in ("logs.retention_days.actions", "logs.disk_budget_gb", "portal.embed"):
        assert field in section["fields"], field


def test_job_env_hands_jobs_this_interpreter():
    """tools/dash-gen execs $PYTHON, defaulting to system python3.

    The console pip-installs its dependencies (the OpenTelemetry SDK among
    them) into .venv-console, so a job launched on the system interpreter
    cannot import what the console installed — `lake export` failed with
    ModuleNotFoundError on every real send while the dry run, which returns
    before that import, looked fine.
    """
    env = core.job_env()
    assert env["PYTHON"] == sys.executable, env["PYTHON"]
    assert env["PYTHONUNBUFFERED"] == "1"
    # the ambient environment is still inherited — that is how a credential
    # reaches `gh` without ever appearing in an argv
    assert set(os.environ) <= set(env)


def test_job_manager_runs_confirms_and_tails():
    tmp = Path(tempfile.mkdtemp())
    try:
        jm = core.JobManager(job_dir=tmp)
        try:
            jm.submit("dispatch", {"workflow": "build-dash"}, confirm=False)
        except PermissionError:
            pass
        else:
            raise AssertionError("remote write ran without confirm")
        job = jm.submit("gaps")   # offline: reads the committed inventory
        for _ in range(100):
            if jm.tail(job.id)["done"]:
                break
            time.sleep(0.1)
        t = jm.tail(job.id)
        assert t["done"] and t["job"]["status"] in ("succeeded", "failed"), t["job"]
        assert t["text"].startswith("$ ") and "harnesses --gaps" in t["text"]
        assert jm.list()[0]["id"] == job.id
        try:
            jm.tail("nope")
        except KeyError:
            pass
        else:
            raise AssertionError("unknown job id tailed")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _wait_done(jm, job_id):
    for _ in range(150):
        if jm.tail(job_id)["done"]:
            return jm.tail(job_id)
        time.sleep(0.1)
    raise AssertionError(f"job {job_id} never finished")


def test_job_history_survives_a_restart_and_a_dead_job_says_so():
    """The list used to live only in memory: a console restart forgot every
    job while its log stayed on disk. Now the index is reloaded — and a job
    that was running when the process died comes back `interrupted`, not
    spinning forever."""
    tmp = Path(tempfile.mkdtemp())
    try:
        jm = core.JobManager(job_dir=tmp)
        done = _wait_done(jm, jm.submit("gaps").id)["job"]
        assert done["group"] == "observe", done
        rows = json.loads((tmp / "jobs.json").read_text())
        rows.append(dict(rows[0], id="0123456789ab", status="running", finished=None))
        (tmp / "jobs.json").write_text(json.dumps(rows))
        (tmp / "0123456789ab.log").write_text("$ half a job\n")
        (tmp / "fedcba987654.log").write_text("an orphan nobody indexes\n")
        stale = time.time() - 2 * 86400
        os.utime(tmp / "fedcba987654.log", (stale, stale))
        # A FRESH unindexed log may belong to another live console sharing the
        # dir (a test run inside the container did exactly that) — keep it.
        (tmp / "abcdefabcdef.log").write_text("a sibling's running job\n")
        (tmp / "notes.log").write_text("not ours — never touched\n")

        again = core.JobManager(job_dir=tmp)
        by_id = {j["id"]: j for j in again.list()}
        assert by_id[done["id"]]["status"] == done["status"], "history lost on restart"
        assert by_id["0123456789ab"]["status"] == "interrupted"
        assert again.tail("0123456789ab")["done"], "an interrupted job must read as finished"
        assert not (tmp / "fedcba987654.log").exists(), "orphan job log kept forever"
        assert (tmp / "abcdefabcdef.log").exists(), "pruned a fresh log a live process may own"
        assert (tmp / "notes.log").exists(), "pruned a file that is not a job log"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_clearing_and_eviction_take_the_logs_with_them():
    tmp = Path(tempfile.mkdtemp())
    try:
        jm = core.JobManager(job_dir=tmp, max_jobs=2)
        ids = [_wait_done(jm, jm.submit("gaps").id)["job"]["id"] for _ in range(3)]
        assert [j["id"] for j in jm.list()] == ids[:0:-1], "newest first, oldest evicted"
        assert not (tmp / f"{ids[0]}.log").exists(), "an evicted job's log leaked"
        try:
            jm.clear(("running",))
        except ValueError:
            pass
        else:
            raise AssertionError("clear accepted a live state")
        out = jm.clear()
        assert out == {"removed": 2, "remaining": 0}, out
        assert not list(tmp.glob("*.log")), "cleared jobs left their logs"
        assert json.loads((tmp / "jobs.json").read_text()) == []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_lake_writers_run_one_at_a_time():
    """Two lake writers at once used to mean the second died on "database is
    locked" — a double click on Extract was enough. Now the second is refused
    with the job that holds the lake, and allowed again once it finishes."""
    writers = {k for k, v in core.OPS.items() if v.get("exclusive") == "lake"}
    assert writers == {"lake-sync", "lake-sessions", "lake-export", "observe-ship", "content-sync"}, writers
    tmp = Path(tempfile.mkdtemp())
    try:
        jm = core.JobManager(job_dir=tmp)
        holder = core.Job("lake-sync", ["true"], False, {})
        holder.status = "running"
        jm.jobs[holder.id] = holder
        jm.order.append(holder.id)
        try:
            jm.submit("lake-sessions", {})
        except core.JobConflict as exc:
            assert holder.id in str(exc), exc
        else:
            raise AssertionError("a second lake writer started beside a running one")
        jm.submit("gaps")            # not a lake writer — unaffected
        holder.status = "succeeded"
        assert jm.submit("lake-status").op == "lake-status"   # a reader is never blocked
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _staged(jm, op, status, now, *, created_ago=0.0, started_ago=None, finished_ago=None, log_ago=None,
            remote=False):
    """A job placed in the manager's index as if it had run, its clock and its
    log's last growth set back by the given seconds — no process behind it."""
    import datetime as dt
    job = core.Job(op, ["true"], remote, {})
    job.log_path = jm.job_dir / f"{job.id}.log"
    job.status = status
    job.created = now - dt.timedelta(seconds=created_ago)
    job.started = None if started_ago is None else now - dt.timedelta(seconds=started_ago)
    job.finished = None if finished_ago is None else now - dt.timedelta(seconds=finished_ago)
    if log_ago is not None:
        job.log_path.write_text("$ true\n")
        os.utime(job.log_path, (now.timestamp() - log_ago, now.timestamp() - log_ago))
    jm.jobs[job.id] = job
    jm.order.append(job.id)
    return job


def _codes(row):
    return [d["code"] for d in row["diagnostics"]]


def test_job_status_derives_state_ages_and_diagnostics():
    """HUB-064 (FR60, #556): an agent holding a job's receipt reads what the job
    is doing — a derived state, the seconds since it was sent and since its log
    last grew, and why it may be slow — from GET /api/jobs/{id}/status, the
    /api/jobs rows and job_status, instead of a bare `running` that says
    nothing about a job that went quiet ten minutes ago."""
    import datetime as dt
    import live
    tmp = Path(tempfile.mkdtemp())
    now = dt.datetime.now(dt.timezone.utc)
    try:
        # no collector on this host: no collector_lag, wherever the tests run
        with mock.patch.object(live, "SESSIONS", tmp / "no-collector" / "sessions.json"):
            jm = core.JobManager(job_dir=tmp)
            fresh = _staged(jm, "gaps", "running", now, created_ago=12, started_ago=10, log_ago=2)
            quiet = _staged(jm, "gaps", "running", now, created_ago=600, started_ago=590, log_ago=300)
            ok = _staged(jm, "gaps", "succeeded", now, created_ago=900, started_ago=890, finished_ago=880)
            bad = {s: _staged(jm, "gaps", s, now, created_ago=50, started_ago=40, finished_ago=30)
                   for s in ("failed", "cancelled", "interrupted")}

            s = jm.status(fresh.id, now=now)
            assert (s["state"], s["age_s"], s["idle_s"], s["stall_s"], s["diagnostics"]) == \
                ("running", 12.0, 2.0, core.STALL_S, []), s
            assert s["status"] == "running" and s["op"] == "gaps" and "argv" not in s, s

            s = jm.status(quiet.id, now=now)
            assert s["state"] == "stalled" and s["idle_s"] == 300.0 and _codes(s) == ["no_heartbeat"], s
            assert "300 s" in s["diagnostics"][0]["detail"] and f"{core.STALL_S} s" in s["diagnostics"][0]["detail"]

            s = jm.status(ok.id, now=now)
            assert (s["state"], s["idle_s"], s["diagnostics"]) == ("done", None, []), s
            for status, job in bad.items():
                s = jm.status(job.id, now=now)
                assert s["state"] == "failed" and s["status"] == status, s

            # a log that has not grown since the job started still counts from the start
            silent = _staged(jm, "gaps", "running", now, created_ago=200, started_ago=150)
            assert jm.status(silent.id, now=now)["state"] == "stalled"

            try:
                jm.status("nope", now=now)
            except KeyError:
                pass
            else:
                raise AssertionError("an unknown job id answered")

            # the /api/jobs rows carry the same fields; the index on disk does not
            rows = {r["id"]: r for r in jm.list(now=now)}
            assert rows[quiet.id]["state"] == "stalled" and rows[fresh.id]["idle_s"] == 2.0, rows[quiet.id]
            assert {"state", "age_s", "idle_s", "stall_s", "diagnostics"} <= set(rows[ok.id]), rows[ok.id]
            jm._save()
            saved = json.loads((tmp / "jobs.json").read_text())
            assert saved and not any("state" in r or "diagnostics" in r for r in saved), "derived fields persisted"
            # the job page's tail carries them too
            assert jm.tail(fresh.id)["job"]["state"] in ("running", "stalled")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_job_status_stall_threshold_is_per_op():
    """A model session's stream can be quiet for minutes while one tool call
    runs, so an op may raise its own threshold (OPS[op]["stall_s"])."""
    import datetime as dt
    import live
    assert core.stall_threshold("loop-run") == 600 and core.stall_threshold("conflicts-resolve") == 600
    assert core.stall_threshold("gaps") == core.STALL_S and core.stall_threshold("no-such-op") == core.STALL_S
    tmp = Path(tempfile.mkdtemp())
    now = dt.datetime.now(dt.timezone.utc)
    core.OPS["_test-quiet"] = dict(title="test: quiet", group="observe", argv=lambda p: ["true"],
                                   needs_token=False, stall_s=400)
    try:
        with mock.patch.object(live, "SESSIONS", tmp / "absent.json"):
            jm = core.JobManager(job_dir=tmp)
            job = _staged(jm, "_test-quiet", "running", now, created_ago=330, started_ago=320, log_ago=300)
            s = jm.status(job.id, now=now)
            assert (s["state"], s["stall_s"], s["diagnostics"]) == ("running", 400, []), s
            s = jm.status(job.id, now=now + dt.timedelta(seconds=200))
            assert s["state"] == "stalled" and _codes(s) == ["no_heartbeat"], s
    finally:
        core.OPS.pop("_test-quiet", None)
        shutil.rmtree(tmp, ignore_errors=True)


def test_job_status_names_the_job_a_queued_one_waits_on():
    """A queued job behind a live job holding the same key (a lake writer, one
    loop's run) or the one GitHub-write slot says which job it waits on."""
    import datetime as dt
    import live
    tmp = Path(tempfile.mkdtemp())
    now = dt.datetime.now(dt.timezone.utc)
    try:
        with mock.patch.object(live, "SESSIONS", tmp / "absent.json"):
            jm = core.JobManager(job_dir=tmp)
            holder = _staged(jm, "lake-sync", "running", now, created_ago=60, started_ago=59, log_ago=1)
            waiting = _staged(jm, "lake-sessions", "queued", now, created_ago=20)
            s = jm.status(waiting.id, now=now)
            assert (s["state"], s["idle_s"], _codes(s)) == ("queued", 20.0, ["queue_wait"]), s
            assert holder.id in s["diagnostics"][0]["detail"] and "lake" in s["diagnostics"][0]["detail"], s

            writer = _staged(jm, "dispatch", "running", now, created_ago=30, started_ago=29, log_ago=1, remote=True)
            behind = _staged(jm, "deploy-gaps", "queued", now, created_ago=5, remote=True)
            s = jm.status(behind.id, now=now)
            assert _codes(s) == ["queue_wait"] and writer.id in s["diagnostics"][0]["detail"], s
            assert "GitHub-write" in s["diagnostics"][0]["detail"], s

            # nothing ahead of it: queued, no reason to give
            alone = _staged(jm, "gaps", "queued", now, created_ago=1)
            assert jm.status(alone.id, now=now)["diagnostics"] == []
            holder.status = "succeeded"
            assert jm.status(waiting.id, now=now)["diagnostics"] == [], "a finished holder still blamed"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_job_status_flags_a_run_past_its_ops_typical_duration():
    """long_step: running past the p90 of the op's recent successful runs (and
    past a floor, so a 2-second op running 5 seconds is not news)."""
    import datetime as dt
    import live
    tmp = Path(tempfile.mkdtemp())
    now = dt.datetime.now(dt.timezone.utc)
    try:
        with mock.patch.object(live, "SESSIONS", tmp / "absent.json"):
            jm = core.JobManager(job_dir=tmp)
            for took in (35, 40, 45):
                _staged(jm, "health", "succeeded", now, created_ago=3000, started_ago=2000, finished_ago=2000 - took)
            _staged(jm, "health", "failed", now, created_ago=1000, started_ago=900, finished_ago=1)   # not typical
            long = _staged(jm, "health", "running", now, created_ago=101, started_ago=100, log_ago=1)
            s = jm.status(long.id, now=now)
            assert (s["state"], _codes(s)) == ("running", ["long_step"]), s
            assert "100 s" in s["diagnostics"][0]["detail"] and "45 s p90" in s["diagnostics"][0]["detail"], s
            short = _staged(jm, "health", "running", now, created_ago=41, started_ago=40, log_ago=1)
            assert jm.status(short.id, now=now)["diagnostics"] == [], "flagged inside the op's p90"

            # under three successful runs there is no "typical" to be past
            for _ in range(2):
                _staged(jm, "gaps", "succeeded", now, created_ago=500, started_ago=500, finished_ago=495)
            young = _staged(jm, "gaps", "running", now, created_ago=60, started_ago=60, log_ago=1)
            assert jm.status(young.id, now=now)["diagnostics"] == [], "two runs called typical"
            # a quick op is held to the floor
            _staged(jm, "gaps", "succeeded", now, created_ago=500, started_ago=500, finished_ago=498)
            soon = _staged(jm, "gaps", "running", now, created_ago=20, started_ago=20, log_ago=1)
            assert jm.status(soon.id, now=now)["diagnostics"] == [], "a 20 s run called long"
            assert _codes(jm.status(young.id, now=now)) == ["long_step"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_job_status_reports_a_lagging_live_collector():
    """collector_lag: the live collector's sessions.json is older than live.py
    calls stale, so a session lookup a live job makes reads old data. A fresh
    file, a missing one, or a finished job says nothing."""
    import datetime as dt
    import live
    tmp = Path(tempfile.mkdtemp())
    now = dt.datetime.now(dt.timezone.utc)
    sessions = tmp / "sessions.json"
    sessions.write_text('{"sessions": []}')
    try:
        with mock.patch.object(live, "SESSIONS", sessions):
            jm = core.JobManager(job_dir=tmp)
            running = _staged(jm, "gaps", "running", now, created_ago=10, started_ago=10, log_ago=1)
            queued = _staged(jm, "gaps", "queued", now, created_ago=3)
            done = _staged(jm, "gaps", "succeeded", now, created_ago=10, started_ago=10, finished_ago=5)
            os.utime(sessions, (now.timestamp() - 180, now.timestamp() - 180))
            s = jm.status(running.id, now=now)
            assert _codes(s) == ["collector_lag"] and "180 s" in s["diagnostics"][0]["detail"], s
            assert _codes(jm.status(queued.id, now=now)) == ["collector_lag"]
            assert jm.status(done.id, now=now)["diagnostics"] == [], "a finished job blamed on the collector"
            assert live.sessions()["collector"] == "stale", "live.py and the job status disagree on stale"
            os.utime(sessions, (now.timestamp() - 2, now.timestamp() - 2))
            assert jm.status(running.id, now=now)["diagnostics"] == []
            sessions.unlink()
            assert jm.status(running.id, now=now)["diagnostics"] == [], "no collector read as a lagging one"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_job_status_route_answers_and_unknown_ids_404():
    """Over HTTP: GET /api/jobs/{id}/status is the job's status document,
    /api/jobs rows carry the same fields, and an unknown id is a 404."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    import datetime as dt
    import live
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app

    token = os.environ.get("DASH_CONSOLE_TOKEN")
    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001",
                        headers={"Authorization": f"Bearer {token}"} if token else {})
    jm = console_app.jobs
    now = dt.datetime.now(dt.timezone.utc)
    tmp = Path(tempfile.mkdtemp())
    job = _staged(jm, "gaps", "running", now, created_ago=700, started_ago=650, log_ago=400)
    try:
        with mock.patch.object(live, "SESSIONS", tmp / "absent.json"):
            r = client.get(f"/api/jobs/{job.id}/status")
            assert r.status_code == 200, r.text
            doc = r.json()
            assert doc["id"] == job.id and doc["state"] == "stalled" and _codes(doc) == ["no_heartbeat"], doc
            assert doc["age_s"] >= 700 and doc["idle_s"] >= 400 and doc["stall_s"] == core.STALL_S, doc
            r = client.get("/api/jobs/0123456789ab/status")
            assert r.status_code == 404 and r.json()["detail"] == "no such job", r.text
            row = next(j for j in client.get("/api/jobs").json() if j["id"] == job.id)
            assert row["state"] == "stalled" and _codes(row) == ["no_heartbeat"], row
            assert client.get(f"/api/jobs/{job.id}").json()["job"]["state"] == "stalled"
    finally:
        jm.jobs.pop(job.id, None)
        if job.id in jm.order:
            jm.order.remove(job.id)
        job.log_path.unlink(missing_ok=True)
        shutil.rmtree(tmp, ignore_errors=True)


def test_docker_ops_say_why_they_cannot_run_instead_of_failing():
    """In the console's own container there is no compose plugin and no
    socket, so observe-up failed every time with "unknown flag: --profile".
    Now the op is reported unavailable with the host command to use, and a
    submit is refused with the same reason — never started to fail."""
    needs = {k for k, v in core.OPS.items() if v.get("needs") == "docker"}
    assert needs == {"observe-up", "observe-down", "observe-reset", "dev-up", "dev-down", "dev-logs"}, needs
    saved = dict(core._DOCKER_CHECK)
    tmp = Path(tempfile.mkdtemp())
    try:
        core._DOCKER_CHECK.update(at=time.time(), reason="no Docker daemon is reachable")
        ops = {o["id"]: o for o in core.list_ops()}
        assert "tools/dash observe up" in ops["observe-up"]["unavailable"], ops["observe-up"]
        assert "tools/dash dev up <project>" in ops["dev-up"]["unavailable"], ops["dev-up"]
        assert ops["status"]["unavailable"] is None, "an op that needs no docker was blocked"
        try:
            core.JobManager(tmp).submit("observe-up", {})
        except core.JobUnavailable as exc:
            assert "host terminal" in str(exc), exc
        else:
            raise AssertionError("observe-up started where it cannot run")
        core._DOCKER_CHECK.update(at=time.time(), reason=None)
        assert core.list_ops() and {o["id"]: o for o in core.list_ops()}["observe-up"]["unavailable"] is None
    finally:
        core._DOCKER_CHECK.clear(); core._DOCKER_CHECK.update(saved)
        shutil.rmtree(tmp, ignore_errors=True)


def test_loop_run_op_is_validated_dry_run_only_and_one_per_loop():
    """P2 of epic #484 (#487): the JEV loop runner as a console op. The loop
    and step must name a spec with a local: block, the target is a registry
    name or `all`, every value is an argv element, a live attempt is
    confirm-gated as Claude spend while a rehearsal is not, `apply` (the OPS
    remote-write path, constitution § 11.8) is a GitHub write behind the same
    confirm — never with rehearse, never with a scheduled parameter —
    `run_id` publishes an earlier reviewed preview, two runs of ONE loop never
    overlap while different loops may, and without a `claude` CLI the op says
    so instead of starting a job that exits 127."""
    ops = {o["id"]: o for o in core.list_ops()}
    op = ops["loop-run"]
    assert op["confirm"] == "spend" and op["remote_write"] and op["exclusive"] == "loop", op
    steps = op["agent_steps"]
    assert steps and all(k in steps[0] for k in ("loop", "step", "model", "max_turns", "cap_usd", "switch")), steps
    assert steps[0]["cost_label"] == "API-equivalent (estimate)"
    blob = json.dumps(op)
    assert str(core.REPO_ROOT) not in blob and str(Path.home()) not in blob, "a local path leaked into /api/ops"
    assert all("can_apply" in s for s in steps), "the page needs to know which steps may apply"
    # a loop with exactly one local step whose filer files under apply: its step may be left unnamed
    # (fanout's two kits must be named), and apply is accepted for it
    single = [s for s in steps if sum(1 for t in steps if t["loop"] == s["loop"]) == 1 and s["can_apply"]]
    loop, step = single[0]["loop"], single[0]["step"]
    argv, remote = core.build_argv("loop-run", {"loop": loop, "target": "SCHEMA", "rehearse": True})
    multi = next((s for s in steps if s not in single), None)
    if multi is not None:
        try:
            core.build_argv("loop-run", {"loop": multi["loop"], "target": "SCHEMA", "rehearse": True})
        except ValueError as exc:
            assert "name one of" in str(exc), exc
        else:
            raise AssertionError("a loop with several local steps accepted an unnamed step")
    assert argv == [core.DASH, "loop", "run", loop, "--target", "SCHEMA", "--json", "--rehearse"], argv
    assert remote is False, "a rehearsal spends nothing and needs no confirm"
    argv, remote = core.build_argv("loop-run", {"loop": loop, "step": step})
    assert argv == [core.DASH, "loop", "run", loop, step, "--target", "all", "--json"] and remote is True, argv
    # apply: the engine's publish gate behind the console's confirm (§ 11.8); run_id publishes an earlier preview
    argv, remote = core.build_argv("loop-run", {"loop": loop, "target": "SCHEMA", "apply": True})
    assert argv == [core.DASH, "loop", "run", loop, "--target", "SCHEMA", "--json", "--apply"] and remote is True
    run_id = "20261103T210353Z-repo-scout-scout-f6c613"
    key = "bamr87/netprobe:.github/workflows/ci.yml"   # a preview is keyed by its item key, never a registry name
    argv, remote = core.build_argv("loop-run", {"loop": loop, "run_id": run_id, "item": key, "apply": "true"})
    assert argv == [core.DASH, "loop", "publish", run_id, "--item", key, "--json", "--apply"] and remote is True
    argv, remote = core.build_argv("loop-run", {"loop": loop, "run_id": run_id, "item": "bamr87/SCHEMA"})
    assert argv == [core.DASH, "loop", "publish", run_id, "--item", "bamr87/SCHEMA", "--json"] and remote is False
    argv, remote = core.build_argv("loop-run", {"loop": loop, "run_id": run_id})
    assert argv == [core.DASH, "loop", "publish", run_id, "--json"] and remote is False, "a publish check reads only"
    # a step whose filer cannot file yet refuses apply before anything runs, naming #488
    no_apply = next((s for s in steps if not s["can_apply"]), None)
    if no_apply is not None:
        try:
            core.build_argv("loop-run", {"loop": no_apply["loop"], "step": no_apply["step"], "apply": True})
        except ValueError as exc:
            assert "#488" in str(exc) and "cannot file yet" in str(exc), exc
        else:
            raise AssertionError(f"apply accepted for {no_apply['id']}, whose filer cannot file")
    assert "--scheduled" not in " ".join(core.build_argv("loop-run", {"loop": loop, "apply": True})[0])
    for bad, needle in (({"loop": "no-such-loop"}, "loop must be one of"),
                        ({"loop": loop, "step": "nope"}, "no local agent step"),
                        ({"loop": loop, "target": "../x"}, "target must be"),
                        ({"loop": loop, "target": "a;b"}, "target must be"),
                        ({"loop": loop, "apply": True, "rehearse": True}, "rehearsal files nothing"),
                        ({"loop": loop, "apply": True, "scheduled": True}, "never a console parameter"),
                        ({"loop": loop, "run_id": "../x"}, "run_id must match"),
                        ({"loop": loop, "run_id": run_id, "target": "SCHEMA"}, "name the preview by item"),
                        ({"loop": loop, "run_id": run_id, "item": "SCHEMA"}, "item must be a run's item key"),
                        ({"loop": loop, "run_id": run_id, "item": "bamr87/x:../etc/passwd"}, "item must be"),
                        ({"loop": loop, "run_id": run_id, "item": "bamr87/x; rm"}, "item must be"),
                        ({"loop": loop, "item": "bamr87/x"}, "pass run_id with it")):
        try:
            core.build_argv("loop-run", bad)
        except ValueError as exc:
            assert needle in str(exc), (bad, exc)
        else:
            raise AssertionError(f"accepted {bad!r}")
    # the per-loop key: on the job, persisted, and compared at submit; an applied run is a write
    job = core.Job("loop-run", ["true"], True, {"loop": loop, "target": "SCHEMA"})
    assert job.exclusive == f"loop:{loop}" and job.to_dict()["exclusive"] == job.exclusive
    assert job.to_dict()["confirm"] == "spend"
    assert core.Job("loop-run", ["true"], True, {"loop": loop, "apply": True}).to_dict()["confirm"] == "write"
    back = core.Job.from_dict(job.to_dict(), Path(tempfile.mkdtemp()))
    assert back.exclusive == job.exclusive
    tmp = Path(tempfile.mkdtemp())
    saved_argv = core.OPS["loop-run"]["argv"]
    saved_unavailable = core.claude_unavailable
    # the job-manager checks below are about confirm, the lock and the parsed fields, so the host's
    # `claude` is stubbed as present (CI runners have none); the unavailable path is tested at the end
    core.claude_unavailable = lambda: None
    try:
        jm = core.JobManager(job_dir=tmp)
        try:
            jm.submit("loop-run", {"loop": loop, "target": "SCHEMA"}, confirm=False)
        except PermissionError as exc:
            assert "confirm" in str(exc), exc
        else:
            raise AssertionError("a live (spending) attempt ran without confirm")
        for params in ({"loop": loop, "target": "SCHEMA", "apply": True},
                       {"loop": loop, "run_id": "20261103T210353Z-repo-scout-scout-f6c613", "apply": True}):
            try:
                jm.submit("loop-run", params, confirm=False)
            except PermissionError as exc:
                assert "confirm" in str(exc), exc
            else:
                raise AssertionError(f"an apply ran without confirm: {params}")
        holder = job
        holder.status = "running"
        jm.jobs[holder.id] = holder
        jm.order.append(holder.id)
        try:
            jm.submit("loop-run", {"loop": loop, "target": "other", "rehearse": True})
        except core.JobConflict as exc:
            assert holder.id in str(exc) and f"loop:{loop}" in str(exc), exc
        else:
            raise AssertionError("a second run of the same loop started beside a running one")
        # a different loop's key is a different lock: nothing to collide with
        assert core._exclusive_key("loop-run", {"loop": "other-loop"}) == "loop:other-loop"
        assert core._exclusive_key("lake-sync", {}) == "lake" and core._exclusive_key("gaps", {}) is None
        holder.status = "succeeded"
        # a rehearsal runs through the real job manager (argv stubbed: no claude, no clone here)
        core.OPS["loop-run"]["argv"] = lambda p: ["sh", "-c", "echo 'jev loop: run r-1'; echo '  rehearsed      bamr87/X  '; "
                                                   "echo 'jev loop: rehearsed — $0.00 spent (API-equivalent (estimate)); exit 0'"]
        done = _wait_done(jm, jm.submit("loop-run", {"loop": loop, "target": "X", "rehearse": True}).id)
        assert done["job"]["status"] == "succeeded" and done["loop"]["status"] == "rehearsed", done
        # a confirmed apply runs (argv stubbed here) and its document says it was a write
        applied = jm.submit("loop-run", {"loop": loop, "target": "X", "apply": True}, confirm=True)
        assert applied.remote and applied.to_dict()["confirm"] == "write"
        _wait_done(jm, applied.id)
        assert done["loop"]["run_id"] == "r-1" and done["loop"]["items"][0]["key"] == "bamr87/X", done["loop"]
        assert done["loop"]["spent_usd"] == 0.0 and done["loop"]["cost_label"] == "API-equivalent (estimate)"
        assert "loop" not in jm.tail(jm.submit("gaps").id), "the parsed fields are a loop-run's only"
    finally:
        core.OPS["loop-run"]["argv"] = saved_argv
        core.claude_unavailable = saved_unavailable
        shutil.rmtree(tmp, ignore_errors=True)
    # no claude on PATH: unavailable with the host command, refused at submit, never started
    saved_which = core.shutil.which
    core.shutil.which = lambda name, *a, **k: None if name == core.CLAUDE_BIN else saved_which(name, *a, **k)
    try:
        why = {o["id"]: o for o in core.list_ops()}["loop-run"]["unavailable"]
        assert why and "tools/dash loop run" in why and "PATH" in why, why
        try:
            core.JobManager(Path(tempfile.mkdtemp())).submit("loop-run", {"loop": loop, "rehearse": True})
        except core.JobUnavailable as exc:
            assert "host terminal" in str(exc), exc
        else:
            raise AssertionError("loop-run started where no claude CLI exists")
    finally:
        core.shutil.which = saved_which
    assert {o["id"]: o for o in core.list_ops()}["gaps"]["unavailable"] is None


def test_state_document_degrades_without_signals(monkeypatch_dir=None):
    state = core.load_state()
    for key in ("sources", "contract", "registry", "harnesses", "loops", "git", "usage", "tokens", "history"):
        assert key in state, key
    assert state["registry"]["count"] > 0
    # `inbox` is the Overview's preview; the sidebar's count reads the whole list.
    assert len(state["triage"]["inbox"]) <= 20 and state["triage"]["inbox_total"] >= len(state["triage"]["inbox"])
    assert all("cron_human" in loop for loop in state["loops"])
    # a token list never carries values — only names/scope/placement
    assert all(set(t) <= {"name", "scope", "required", "deprecated", "used_by"} for t in state["tokens"])
    assert core.source_meta(None, core.dt.datetime.now(core.dt.timezone.utc))["present"] is False


def test_overview_uses_current_inputs_without_modifying_the_cached_reports():
    now = core.dt.datetime(2027, 1, 1, tzinfo=core.dt.timezone.utc)
    raw = {
        "fleet_triage": {"generated_at": "2026-12-31", "repos_scanned": 2,
                         "totals": {"repos_red": 1, "failing_workflows": 17},
                         "by_repo": [{"nwo": "owner/a", "external": False}, {"nwo": "mirror/b", "external": True}]},
        "harness_health": {"scorecard": {"repos_red": {"value": 9}}},
        "harness_registry": {"trends": {}, "repos": [{"repo": "a", "harnesses": []}]},
        "ai_usage": {"generated": "2026-12-15", "by_day": [{"day": "2026-12-15", "cost_usd": 3, "est_cost_usd": 4}]},
        "issue_pipeline": {"totals": {"pipeline_prs": 3}},
    }
    sources = {k: core.source_meta(raw.get(k), now) for k in core.SOURCES}
    doc = core.overview_signals({}, raw, sources, now)
    triage = doc["triage"]
    assert (triage["scored"], triage["unscored"], triage["owners"]) == (1, 1, ["owner"])
    health = doc["health"]
    assert health["scorecard"]["repos_red"]["value"] == 1
    assert health["scorecard"]["agent_prs_open"]["value"] == 3
    assert health["sources"]["issue_pipeline"]["age_days"] is None
    assert any(w["id"] == "cost-spike" and w.get("measured") is False for w in health["trip_wires"])
    assert not health["sources"]["token_rotation"]["present"]
    assert health["sources"]["ai_usage"]["age_days"] == 17
    assert health["sources"]["token_rotation"]["limit_days"] == 10
    assert health["evaluated_at"] == "2027-01-01 00:00 UTC"
    assert any(w["id"] == "stale-data" and w["tripped"] for w in health["trip_wires"])
    assert doc["harnesses"]["trends"]["ai_cost_usd"]["window_total"] == 7
    assert doc["harnesses"]["trends"]["actions_minutes"]["source"] == "proxy"
    assert raw["harness_registry"]["trends"] == {}
    assert raw["harness_health"]["scorecard"]["repos_red"]["value"] == 9
    for row in ({}, {"repos_scanned": 2, "by_repo": [{"external": False}]}, {"repos_scanned": 1, "by_repo": [{}]}):
        legacy = core.overview_signals({}, {"fleet_triage": row}, sources, now)
        assert "scored" not in legacy["triage"]
        assert legacy["health"]["scorecard"]["standing_failures"]["value"] is None


def test_state_usage_carries_the_measurement_contract():
    """actions-usage/v2: the state says what the minutes are, how far they sit
    from the billing meter, and whether the sweep saw the whole window — and a
    v1 snapshot without those fields still loads."""
    import yaml
    saved = core.DATA
    tmp = Path(tempfile.mkdtemp())
    try:
        shutil.copytree(saved, tmp / "_data")
        core.DATA = tmp / "_data"
        doc = core.load_yaml(core.DATA / "actions_usage.yml") or {}
        doc.update(schema="actions-usage/v2", minutes_basis="job-minutes",
                   parity={"actions_minutes": {"basis": "month-to-date", "gap_pct": -2.4}},
                   coverage={"truncated": True, "runs_missed": 12, "truncated_repos": ["zer0-cms"],
                             "sampled": False, "sampled_repos": [], "repos": [{"repo": "x"}] * 40,
                             "api": {"calls_total": 1234}})
        (core.DATA / "actions_usage.yml").write_text(yaml.safe_dump(doc), encoding="utf-8")
        ai = core.load_yaml(core.DATA / "ai_usage.yml") or {}
        ai["parity"] = {"ai_ci_cost": {"runs_compared": 3, "gap_pct": 0.0}}
        (core.DATA / "ai_usage.yml").write_text(yaml.safe_dump(ai), encoding="utf-8")
        usage = core.load_state()["usage"]
        act = usage["actions"]
        assert act["minutes_basis"] == "job-minutes" and act["schema"] == "actions-usage/v2", act.keys()
        assert act["parity"]["actions_minutes"]["gap_pct"] == -2.4
        assert act["coverage"] == {"truncated": True, "runs_missed": 12, "truncated_repos": ["zer0-cms"],
                                   "sampled": False, "sampled_repos": [], "api_calls": 1234}, act["coverage"]
        assert usage["ai"]["parity"]["ai_ci_cost"]["runs_compared"] == 3
        # v1: no marker, no parity, no coverage — nothing breaks, nothing is invented
        for key in ("schema", "minutes_basis", "parity", "coverage"):
            doc.pop(key)
        (core.DATA / "actions_usage.yml").write_text(yaml.safe_dump(doc), encoding="utf-8")
        act = core.load_state()["usage"]["actions"]
        assert act["minutes_basis"] is None and act["parity"] is None and act["coverage"] is None, act
    finally:
        core.DATA = saved
        shutil.rmtree(tmp, ignore_errors=True)


def test_run_quiet_timeout_kills_the_whole_process_group():
    # `git status` forks a child per submodule; a timeout that killed only the
    # parent left those running, then defunct under the container's PID 1.
    tmp = Path(tempfile.mkdtemp())
    try:
        pidfile = tmp / "grandchild.pid"
        started = time.monotonic()
        rc, _ = core.run_quiet(["sh", "-c", f"sleep 30 & echo $! > {pidfile}; wait"], timeout=1)
        assert rc == 127 and time.monotonic() - started < 10, rc
        pid = int(pidfile.read_text().strip())
        for _ in range(50):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            raise AssertionError(f"grandchild {pid} outlived the timeout")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_git_info_is_shared_and_never_claims_clean_on_failure():
    calls: list[list[str]] = []

    def fake(argv, timeout=15, cwd=None):
        calls.append(argv)
        return (127, "") if argv[1] == "status" else (0, "main\n")

    saved_run, saved_doc = core.run_quiet, dict(core._GIT_INFO)
    core.run_quiet = fake
    core._GIT_INFO.clear()
    try:
        first = core.git_info()
        assert core.git_info() is first and len(calls) == 3, calls   # one walk per TTL, not per poll
        assert "--ignore-submodules=dirty" in calls[2], calls[2]
        assert first["available"] is False and first["branch"] == "main", first
    finally:
        core.run_quiet = saved_run
        core._GIT_INFO.clear(); core._GIT_INFO.update(saved_doc)


def test_capabilities_report_names_not_values():
    caps = core.capabilities()
    # every credential the console can be handed, plus every one the contract
    # names — booleans only, so a capability probe can never leak a value
    assert set(caps["env_tokens"]) == set(core.CREDENTIALS)
    assert set(core.TOKEN_ENV) <= set(core.CREDENTIALS)
    assert all(isinstance(v, bool) for v in caps["env_tokens"].values())
    assert isinstance(caps["contract_editing"], bool)
    assert isinstance(caps["config_editing"], bool) and isinstance(caps["auth_writes"], bool)


def test_api_documents_are_json_serializable():
    # Every /api document is handed to pydantic's JSON serializer verbatim; a
    # leaked module or datetime object is a 500 in the browser, not a test
    # failure here — unless we serialize them too.
    import json
    json.dumps(core.capabilities())
    json.dumps(core.load_state())
    json.dumps(core.list_ops())
    json.dumps(core.read_contract())
    json.dumps(core.read_config())
    json.dumps(core.auth_status())
    json.dumps(core.workflow_atlas())
    json.dumps(core.nodes_doc(probe=False))


def test_a_number_field_refuses_a_figure_that_is_not_finite():
    # float() reads "inf" and "nan": a `.inf` budget.monthly_ai_usd would make every gate that holds
    # spend inside it (test_ai_budget, test_jev_ledger) vacuous, since `x <= inf` is always true
    for raw in ("inf", "nan", "Infinity", "-inf", float("inf"), float("nan")):
        for key in ("budget.monthly_ai_usd", "harnesses.budget.monthly_ai_usd"):
            try:
                core._coerce(key, raw)
            except ValueError as exc:
                assert "finite" in str(exc), exc
            else:
                raise AssertionError(f"{key} accepted {raw!r}")
    assert core._coerce("budget.monthly_ai_usd", "90") == 90
    assert core._coerce("budget.monthly_ai_usd", "12.5") == 12.5


def test_contract_editor_limits_and_preserves_comments():
    try:
        import ruamel.yaml  # noqa: F401
    except ImportError:
        print("  (ruamel.yaml absent — round-trip test skipped)")
        return
    tmp = Path(tempfile.mkdtemp())
    try:
        fleet = tmp / "fleet.yml"
        shutil.copy(core.DATA / "fleet.yml", fleet)
        before = fleet.read_text()
        for bad in ({"kit": "x"}, {"budget.monthly_ai_usd": -1}, {"budget.monthly_ai_usd": "inf"},
                    {"budget.monthly_ai_usd": "nan"}, {"exempt": ["../x"]},
                    {"throughput.max_scheduled_ai_per_day_fleet": "lots"}):
            try:
                core.update_contract(bad, fleet)
            except ValueError:
                continue
            raise AssertionError(f"accepted {bad}")
        assert fleet.read_text() == before  # refused edits touch nothing
        out = core.update_contract({"budget.monthly_ai_usd": 90, "exempt": "alpha,beta",
                                    "baseline.require_oauth_secret": False}, fleet)
        assert out["applied"] == {"budget.monthly_ai_usd": 90, "exempt": ["alpha", "beta"],
                                  "baseline.require_oauth_secret": False}, out["applied"]
        after = fleet.read_text()
        assert before.count("#") == after.count("#"), "a comment was lost in the round trip"
        import yaml
        new = yaml.safe_load(after)["harnesses"]
        assert new["budget"]["monthly_ai_usd"] == 90 and new["exempt"] == ["alpha", "beta"]
        assert new["baseline"]["require_oauth_secret"] is False
        # unchanged values are not rewritten (idempotent second call)
        again = core.update_contract({"budget.monthly_ai_usd": 90}, fleet)
        assert again["applied"] == {}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_contract_edit_touches_only_the_edited_lines():
    """The console's promise is a diff a human can read and commit.

    Counting comments is not enough to prove that: a ruamel round trip keeps
    every comment while still reindenting every sequence in the file and
    re-joining hand-wrapped flow lists, which once turned a one-field edit into
    a 188-line diff over blocks the form cannot even edit.
    """
    try:
        import ruamel.yaml  # noqa: F401
    except ImportError:
        print("  (ruamel.yaml absent — surgical-diff test skipped)")
        return
    tmp = Path(tempfile.mkdtemp())
    try:
        fleet = tmp / "fleet.yml"
        shutil.copy(core.DATA / "fleet.yml", fleet)
        before = fleet.read_text().splitlines()
        core.update_contract({"attention_max": 21}, fleet)
        after = fleet.read_text().splitlines()
        assert len(before) == len(after), f"line count changed: {len(before)} -> {len(after)}"
        differing = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
        assert len(differing) == 1, f"expected 1 changed line, got {len(differing)}: {differing}"
        assert "attention_max: 21" in after[differing[0]]
        assert "#" in after[differing[0]], "the trailing comment was dropped"

        # a list knob stays inline, so the following comment paragraph can never
        # be emitted between the key and its own items
        core.update_contract({"exempt": ["alpha", "beta"]}, fleet)
        lines = fleet.read_text().splitlines()
        row = next(ln for ln in lines if ln.strip().startswith("exempt:"))
        assert "[alpha, beta]" in row, row
        import yaml
        assert yaml.safe_load("\n".join(lines))["harnesses"]["exempt"] == ["alpha", "beta"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_console_token_is_checked_leniently_on_form_strictly_on_value():
    """The page's token prompt fed a pasted value straight into the header, so a
    stray space or a lowercase scheme read as a wrong token. The check now
    forgives the FORM (RFC 7235 scheme case, surrounding whitespace) and never
    the VALUE."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app
    saved = os.environ.get("DASH_CONSOLE_TOKEN")
    os.environ["DASH_CONSOLE_TOKEN"] = "tok-" + "x" * 20
    try:
        client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
        good = ["Bearer tok-" + "x" * 20, "bearer tok-" + "x" * 20, "  Bearer   tok-" + "x" * 20 + "  "]
        bad = [None, "", "Bearer", "Bearer tok-" + "x" * 19, "Basic tok-" + "x" * 20, "tok-" + "x" * 20]
        for h in good:
            assert client.get("/api/ops", headers={"Authorization": h}).status_code == 200, repr(h)
        for h in bad:
            headers = {} if h is None else {"Authorization": h}
            assert client.get("/api/ops", headers=headers).status_code == 401, repr(h)
    finally:
        if saved is None:
            os.environ.pop("DASH_CONSOLE_TOKEN", None)
        else:
            os.environ["DASH_CONSOLE_TOKEN"] = saved


def test_http_refuses_a_rebound_host():
    """DNS rebinding is the way a loopback bind stops meaning loopback: a
    hostile page resolves its own name to 127.0.0.1 and is then same-origin
    with a console that can dispatch workflows and run --apply fan-outs. The
    Host allowlist is what closes it."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app

    # base_url matters: TestClient otherwise sends `Host: testserver`,
    # which the guard correctly refuses.
    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    assert client.get("/api/health").status_code == 200
    code = client.get("/api/health").json()["code"]  # code_state.py: is this process serving what is on disk?
    assert code["schema"] == "code-state/v1" and isinstance(code["stale"], bool) and code["started_at"]
    for host in ("evil.attacker.com", "rebind.example"):
        for call in (lambda: client.get("/api/state", headers={"Host": host}),
                     lambda: client.post("/api/jobs", json={"op": "status"}, headers={"Host": host})):
            assert call().status_code == 421, f"{host} was not refused"
    # loopback names still answer, port suffix and case included
    for host in ("127.0.0.1:4001", "localhost", "LOCALHOST:4001"):
        assert client.get("/api/health", headers={"Host": host}).status_code == 200, host

    # The frame policy rides alongside that guard. frame-src must name every
    # origin the Observe tab embeds (a browser refuses a missing one with
    # nothing but a console line), and frame-ancestors must be exactly 'self':
    # the Desktop opens this console's own pages as windows, and this origin
    # can dispatch workflows with the operator's FLEET_TOKEN, so no other
    # origin may embed it — not a fleet app, not a wildcard, not a scheme.
    csp = client.get("/").headers.get("content-security-policy", "")
    ancestors = next(d.strip() for d in csp.split(";") if d.strip().startswith("frame-ancestors"))
    assert ancestors == "frame-ancestors 'self'", ancestors
    for path in ("/desktop", "/overview", "/apps/gitorio", "/api/state"):
        got = console_app.content_policy(path, "127.0.0.1:4001")
        assert got.count("frame-ancestors") == 1 and "frame-ancestors 'self'" in got, f"{path}: {got}"
    assert "x-frame-options" not in {k.lower() for k in client.get("/").headers}, "X-Frame-Options would contradict the policy"
    for src in core.frame_src():
        assert src in csp, f"{src} is embedded but not in frame-src: {csp}"
    # The page is a built bundle with no inline script, so it carries a real
    # policy: scripts from this origin only — never 'unsafe-inline' for script.
    assert "default-src 'self'" in csp and "script-src 'self';" in csp, csp
    script = next(d for d in csp.split(";") if d.strip().startswith("script-src"))
    assert "unsafe-inline" not in script and "unsafe-eval" not in script, csp
    assert "ws://127.0.0.1:4001" in csp, "the Terminal page's WebSocket needs connect-src"
    # A crafted Host must not be able to inject a directive through connect-src.
    hostile = console_app.content_policy("/", "localhost:4001; script-src *")
    assert "script-src *" not in hostile and "ws://" not in hostile, hostile
    # Swagger UI (/docs) boots inline from a CDN, so it keeps the narrow policy.
    docs_csp = client.get("/docs").headers.get("content-security-policy", "")
    assert "frame-ancestors 'none'" in docs_csp and "default-src" not in docs_csp, docs_csp

    # Inside the console container DASH_CONSOLE_TOKEN is set, so the API asks
    # for it — send it as the page would, or this fails there and only there.
    token = os.environ.get("DASH_CONSOLE_TOKEN")
    auth = {"Authorization": f"Bearer {token}"} if token else {}
    assert client.get("/api/observability", headers=auth).status_code == 200


def test_config_editor_reaches_every_section_and_splices_each():
    """The config form edits blocks all over fleet.yml, so the surgical-diff
    promise has to hold for SEVERAL blocks in one save, not just harnesses."""
    try:
        import ruamel.yaml  # noqa: F401
    except ImportError:
        print("    (ruamel.yaml absent — multi-section test skipped)")
        return
    tmp = Path(tempfile.mkdtemp())
    try:
        fleet = tmp / "fleet.yml"
        shutil.copy(core.DATA / "fleet.yml", fleet)
        before = fleet.read_text().splitlines()
        out = core.update_config({"remediation.max_candidates": 5,
                                  "schedule.fleet_pulse": "30 6 * * *",
                                  "evolution.max_targets": 7,
                                  "variables.NODE_VERSION": "22"}, fleet)
        assert set(out["applied"]) == {"remediation.max_candidates", "schedule.fleet_pulse",
                                       "evolution.max_targets", "variables.NODE_VERSION"}, out["applied"]
        assert set(out["sections"]) == {"remediation", "schedule", "evolution", "variables"}
        after = fleet.read_text().splitlines()
        assert len(before) == len(after), f"line count changed: {len(before)} -> {len(after)}"
        differing = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
        assert len(differing) == 4, f"expected 4 changed lines, got {len(differing)}: {differing}"
        assert "\n".join(before).count("#") == "\n".join(after).count("#"), "a comment was lost"
        # a quoted scalar stays quoted the way the file wrote it — otherwise
        # every version bump lands as two diff lines instead of one
        assert 'NODE_VERSION: "22"' in "\n".join(after)
        assert 'fleet_pulse: "30 6 * * *"' in "\n".join(after)
        import yaml
        doc = yaml.safe_load("\n".join(after))
        assert doc["remediation"]["max_candidates"] == 5 and doc["evolution"]["max_targets"] == 7
        assert doc["variables"]["NODE_VERSION"] == "22"
        assert core.update_config({"evolution.max_targets": 7}, fleet)["applied"] == {}
        # the turn cap is the step spec's and the workflow literal's (ADR 0002 P3): not a console knob
        try:
            core.update_config({"evolution.max_turns": 130}, fleet)
        except ValueError as exc:
            assert "not editable" in str(exc), exc
        else:
            raise AssertionError("evolution.max_turns is still editable from the console")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_ai_auth_ops_and_the_default_order_is_editable():
    """The per-repo auth order: show is read-only, sync writes variables only
    behind confirm, and the fleet default is a Config-tab choice that saves as
    one line with every comment of the ai_auth: block intact."""
    argv, remote = core.build_argv("ai-auth", {"target": "it-journey"})
    assert argv[-4:] == ["config", "auth", "--repo", "it-journey"] and remote is False, argv
    argv, remote = core.build_argv("ai-auth-sync", {})
    assert argv[-3:] == ["config", "auth", "sync"] and remote is False, argv
    argv, remote = core.build_argv("ai-auth-sync", {"apply": True})
    assert argv[-1] == "--apply" and remote is True, argv
    try:
        core.build_argv("ai-auth", {"target": "../x"})
    except ValueError:
        pass
    else:
        raise AssertionError("ai-auth accepted a path as a repo name")
    try:
        core._coerce("ai_auth.default", "oauth,bedrock")
    except ValueError:
        pass
    else:
        raise AssertionError("an order outside the declared choices was accepted")
    try:
        import ruamel.yaml  # noqa: F401
    except ImportError:
        print("    (ruamel.yaml absent — ai_auth round-trip skipped)")
        return
    tmp = Path(tempfile.mkdtemp())
    try:
        fleet = tmp / "fleet.yml"
        shutil.copy(core.DATA / "fleet.yml", fleet)
        before = fleet.read_text().splitlines()
        out = core.update_config({"ai_auth.default": "api_key,oauth"}, fleet)
        assert out["sections"] == ["ai_auth"], out
        after = fleet.read_text().splitlines()
        differing = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
        assert len(before) == len(after) and len(differing) == 1, differing
        assert "\n".join(before).count("#") == "\n".join(after).count("#"), "a comment was lost"
        import yaml
        assert yaml.safe_load("\n".join(after))["ai_auth"]["default"] == "api_key,oauth"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_config_editor_refuses_undeclared_keys_and_bad_types():
    try:
        import ruamel.yaml  # noqa: F401
    except ImportError:
        print("    (ruamel.yaml absent — refusal test skipped)")
        return
    tmp = Path(tempfile.mkdtemp())
    try:
        fleet = tmp / "fleet.yml"
        shutil.copy(core.DATA / "fleet.yml", fleet)
        before = fleet.read_text()
        for bad in ({"hub.repo": "someone/else"},            # not an editable field
                    {"rotation.hub_first": False},           # the file calls it non-negotiable
                    {"issue_pipeline.autonomy.never_merge": False},
                    {"schedule.fleet_pulse": "0 6 * * * ; rm -rf /"},
                    {"toolchain.node": "$(id)"},
                    {"variables.FLEET_HUB": "a\nb"},
                    {"issue_pipeline.autonomy.default": "whatever"},
                    {"remediation.max_candidates": -1},
                    {"harness.trip_wires.stale_data_days": "soon"}):
            try:
                core.update_config(bad, fleet)
            except ValueError:
                continue
            raise AssertionError(f"accepted {bad}")
        assert fleet.read_text() == before, "a refused edit touched the file"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_read_config_describes_every_editable_knob():
    doc = core.read_config()
    keys = {f["key"] for s in doc["sections"] for f in s["fields"]}
    assert keys == set(core.CONFIG_FIELDS) == set(doc["editable"])
    for s in doc["sections"]:
        assert s["title"] and s["doc"] and s["present"], s["key"]
        for f in s["fields"]:
            assert f["kind"] in ("bool", "int", "float", "list", "choice", "cron", "version", "value", "slug")
            assert f["present"], f"{f['key']} is not declared in fleet.yml"
    # the Contract API keeps its older, harnesses-relative shape
    assert set(core.read_contract()["editable"]) == set(core.EDITABLE)
    assert "attention_max" in core.EDITABLE and "harnesses.attention_max" in core.CONFIG_FIELDS


def test_auth_status_reports_names_never_values():
    marker = "s3cret-value-nobody-should-see"
    core.os.environ["ANTHROPIC_API_KEY"] = marker
    try:
        import json
        blob = json.dumps(core.auth_status())
        assert marker not in blob, "a credential value reached the status document"
        entry = next(c for c in core.auth_status()["credentials"] if c["name"] == "ANTHROPIC_API_KEY")
        assert entry["present"] is True and entry["label"] and entry["url"]
    finally:
        core.os.environ.pop("ANTHROPIC_API_KEY", None)
    # a tool's own output is scrubbed before it is ever returned
    scrubbed = core._scrub("  - Token: ghp_aaaaaaaaaaaaaaaaaaaa\n  - repo cloned with github_pat_bbbbbbbb\n  ok")
    assert "ghp_" not in scrubbed and "github_pat_" not in scrubbed and "ok" in scrubbed


def test_credentials_are_held_for_jobs_and_persisted_only_on_confirm():
    tmp = Path(tempfile.mkdtemp())
    saved_env_file, saved_value = core.ENV_FILE, core.os.environ.get("FLEET_TOKEN")
    try:
        core.ENV_FILE = tmp / ".env"
        for bad in ("", "short", "has space in it"):
            try:
                core.set_credential("FLEET_TOKEN", bad)
            except ValueError:
                continue
            raise AssertionError(f"accepted {bad!r}")
        try:
            core.set_credential("NOT_A_CREDENTIAL", "x" * 20)
        except ValueError:
            pass
        else:
            raise AssertionError("unknown credential accepted")
        # persisting a secret to disk is its own confirm, like every remote write
        try:
            core.set_credential("FLEET_TOKEN", "ghp_" + "a" * 30, persist=True)
        except PermissionError:
            pass
        else:
            raise AssertionError("persisted without confirm")
        assert not core.ENV_FILE.exists(), "the refused persist wrote a file anyway"

        st = core.set_credential("FLEET_TOKEN", "ghp_" + "a" * 30)
        assert core.os.environ["FLEET_TOKEN"] == "ghp_" + "a" * 30   # what a job inherits
        entry = next(c for c in st["credentials"] if c["name"] == "FLEET_TOKEN")
        assert entry["source"] == "session" and entry["in_env_file"] is False

        core.set_credential("FLEET_TOKEN", "ghp_" + "b" * 30, persist=True, confirm=True)
        text = core.ENV_FILE.read_text()
        assert text.count("FLEET_TOKEN=") == 1, text          # upsert, never appended twice
        assert oct(core.ENV_FILE.stat().st_mode)[-3:] == "600", "the .env was not written 0600"
        assert core._env_file_names(core.ENV_FILE) == {"FLEET_TOKEN"}

        core.clear_credential("FLEET_TOKEN", purge=True)
        assert "FLEET_TOKEN" not in core.os.environ
        assert "FLEET_TOKEN" not in core.ENV_FILE.read_text()
    finally:
        core.ENV_FILE = saved_env_file
        core.os.environ.pop("FLEET_TOKEN", None)
        if saved_value is not None:
            core.os.environ["FLEET_TOKEN"] = saved_value
        shutil.rmtree(tmp, ignore_errors=True)


def test_auth_writes_can_be_switched_off_entirely():
    """The console is loopback-guarded, but a deployment that fronts it with
    anything less private needs one switch that refuses every credential write."""
    saved = core.AUTH_WRITES
    try:
        core.AUTH_WRITES = False
        for call in (lambda: core.set_credential("FLEET_TOKEN", "x" * 20),
                     lambda: core.clear_credential("FLEET_TOKEN"),
                     lambda: core.gh_login("x" * 20),
                     core.gh_logout):
            try:
                call()
            except PermissionError:
                continue
            raise AssertionError("a credential write ran with DASH_CONSOLE_AUTH=off")
        assert core.auth_status()["writes_enabled"] is False
    finally:
        core.AUTH_WRITES = saved


def test_gh_login_validates_before_it_ever_runs_gh():
    """The token goes to gh over STDIN — a command line is world-readable and
    would land in this console's own job log. Bad values die before that."""
    for bad in ("", "tiny", "tok en", "tok\nen"):
        try:
            core.gh_login(bad)
        except ValueError:
            continue
        except RuntimeError:
            continue          # gh not installed here — refused earlier still
        raise AssertionError(f"accepted {bad!r}")
    st = core.auth_status()["github"]
    assert set(st) >= {"cli", "authenticated", "account", "scopes", "env_token"}
    # gh prints the token itself; the status document must carry the scopes and
    # never the credential, whether or not this machine happens to be signed in
    msg = st.get("message") or ""
    assert not re.search(r"Token:\s*\S", msg), msg
    assert "ghp_" not in msg and "github_pat_" not in msg, msg


def test_secrets_push_is_allowlisted_and_confirm_gated():
    """.env → hub → fleet: the dry run is local, apply is a remote write, and
    `secret` can only name a token-contract entry — never an arbitrary var."""
    argv, remote = core.build_argv("secrets-push", {})
    assert argv[-2:] == ["secrets", "push"] and remote is False, argv
    name = core.contract_secrets()[0]["name"]
    argv, remote = core.build_argv("secrets-push", {"secret": name, "hub_only": True, "apply": True})
    assert argv[-5:] == ["push", "--only", name, "--hub-only", "--apply"] and remote is True, argv
    for bad in ("GITHUB_TOKEN", "PGADMIN_PASSWORD", "X; rm -rf /"):
        try:
            core.build_argv("secrets-push", {"secret": bad})
        except ValueError:
            continue
        raise AssertionError(f"secrets-push accepted {bad!r}")
    try:
        core.JobManager(Path(tempfile.mkdtemp())).submit("secrets-push", {"apply": True})
    except PermissionError:
        pass
    else:
        raise AssertionError("secrets-push --apply ran without confirm")
    saved = core.AUTH_WRITES
    try:
        core.AUTH_WRITES = False
        core.build_argv("secrets-push", {})                    # the preview still runs
        try:
            core.build_argv("secrets-push", {"apply": True})
        except PermissionError:
            pass
        else:
            raise AssertionError("secrets-push --apply built with DASH_CONSOLE_AUTH=off")
    finally:
        core.AUTH_WRITES = saved


def test_keys_ops_are_read_only_except_a_confirmed_rotation():
    """dash keys: status / verify / watch never write; rotate writes secrets to
    fleet repos and disables Console keys, so it is confirm-gated and refused
    outright with DASH_CONSOLE_AUTH=off."""
    for op in ("keys-status", "keys-verify", "keys-watch"):
        argv, remote = core.build_argv(op, {})
        assert argv[-2] == "keys" and remote is False, (op, argv)
    argv, remote = core.build_argv("keys-rotate", {"allow_long_lived": True})
    assert argv[-2:] == ["rotate", "--allow-long-lived"] and remote is False, argv
    argv, remote = core.build_argv("keys-rotate", {"apply": True})
    assert argv[-1] == "--apply" and remote is True, argv
    saved = core.AUTH_WRITES
    try:
        core.AUTH_WRITES = False
        try:
            core.build_argv("keys-rotate", {"apply": True})
        except PermissionError:
            pass
        else:
            raise AssertionError("keys-rotate --apply built with DASH_CONSOLE_AUTH=off")
    finally:
        core.AUTH_WRITES = saved
    assert "ANTHROPIC_API_KEY" not in {t["name"] for t in core.contract_secrets()}, \
        "a secret `dash keys` manages must not be offered by the .env push"


def test_push_reads_contract_names_from_env_file_never_values():
    """The Auth tab shows which contract secrets .env supplies, by NAME; and the
    CLI it runs parses the file rather than exporting it, so a local
    GITHUB_TOKEN never swaps the credential gh writes with."""
    import importlib.util
    tmp = Path(tempfile.mkdtemp())
    saved = core.ENV_FILE
    name = core.contract_secrets()[0]["name"]
    try:
        core.ENV_FILE = tmp / ".env"
        core.ENV_FILE.write_text(f"# local\nexport {name}='sekrit-value-123'\nGITHUB_TOKEN=ghp_local\n"
                                 "NPM_TOKEN=\nWIKI_DB_PASS=pw # comment\n")
        doc = core.auth_status()
        assert "sekrit-value-123" not in repr(doc) and "ghp_local" not in repr(doc)
        rows = {r["name"]: r for r in doc["push"]}
        assert rows[name]["in_env_file"] is True
        if "NPM_TOKEN" in rows:
            assert rows["NPM_TOKEN"]["in_env_file"] is False, "an empty assignment counted as supplied"

        spec = importlib.util.spec_from_file_location("fleet_config", core.TOOLS / "fleet-config.py")
        fc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fc)
        values = fc.read_env_file(core.ENV_FILE)
        assert values[name] == "sekrit-value-123" and values["WIKI_DB_PASS"] == "pw", values
        plan = fc.push_plan([{"name": name, "scope": "fleet"}, {"name": "NPM_TOKEN", "scope": "hub"},
                             {"name": "OLD", "deprecated": True}], values)
        assert plan["push"] == [name] and plan["absent"] == ["NPM_TOKEN"], plan
        assert "GITHUB_TOKEN" in plan["ignored"] and "OLD" not in plan["absent"], plan
        assert fc.push_plan([], values, ["NOPE"])["unknown"] == ["NOPE"]
        assert "GITHUB_TOKEN" not in os.environ or os.environ["GITHUB_TOKEN"] != "ghp_local"
    finally:
        core.ENV_FILE = saved
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- #
def test_the_page_and_the_tui_share_one_core():
    """The browser console and the terminal dash render from tools/fleetcore:
    the same keymap, the same palette, the same rows in the same order — and the
    new routes sit behind the same Host guard as the rest."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app
    from fleetcore import keys, theme, views

    # The compose service sets DASH_CONSOLE_TOKEN; send it as the page would.
    token = os.environ.get("DASH_CONSOLE_TOKEN")
    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001",
                        headers={"Authorization": f"Bearer {token}"} if token else {})
    assert client.get("/api/keys").json() == keys.as_json("web")
    css = client.get("/theme.css")
    assert css.headers["content-type"].startswith("text/css")
    assert theme.TOKENS["dark"]["primary"] in css.text and theme.TOKENS["light"]["background"] in css.text

    got = client.get("/api/fleet", params={"sort": "name"}).json()
    want = views.dash_view(core.REPO_ROOT, sort="name")
    assert [r["name"] for r in got["rows"]] == [r["name"] for r in want["rows"]]
    assert got["kpis"] == want["kpis"]
    assert client.get("/api/fleet", params={"repo": "../etc"}).status_code == 422
    assert client.get("/api/fleet", headers={"Host": "evil.example"}).status_code == 421


def test_the_tui_reaches_the_same_runtime_over_the_unix_socket():
    """`tools/dash tui --docker` talks to the console over a socket in a shared
    volume (serve.py). One process, one job manager: a job submitted on the
    socket is in the same list the browser reads."""
    try:
        import uvicorn
    except ImportError:
        print("    (skipped: uvicorn not installed)")
        return
    import threading
    import time as _time

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app
    import serve
    from fleetcore.client import ConsoleClient

    with tempfile.TemporaryDirectory(prefix="dc") as td:
        path = str(Path(td) / "c.sock")
        (Path(td) / "not-a-socket").write_text("x")
        try:
            serve.unix_socket(str(Path(td) / "not-a-socket"))
            raise AssertionError("replaced a regular file")
        except SystemExit:
            pass
        server = uvicorn.Server(uvicorn.Config(console_app.app, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [serve.unix_socket(path)]}, daemon=True)
        thread.start()
        deadline = _time.monotonic() + 10
        while not server.started and _time.monotonic() < deadline:
            _time.sleep(0.05)
        # A test-only operation: every real one runs a tool that writes
        # committed data (`harness` regenerates _data/harness_health.yml).
        core.OPS["_test-true"] = dict(title="test: true", group="observe", argv=lambda p: ["true"],
                                      needs_token=False)
        try:
            client = ConsoleClient(f"unix://{path}")
            assert client.health()["ok"] is True
            assert any(op["id"] == "harness" for op in client.ops())
            job = client.submit("_test-true")
            assert job["id"] in [j["id"] for j in console_app.jobs.list()]
        finally:
            core.OPS.pop("_test-true", None)
            server.should_exit = True
            thread.join(10)


def test_tui_socket_admits_only_this_consoles_own_page():
    """The Terminal page's WebSocket runs a process, and no HTTP middleware
    sees a WebSocket handshake — so the bridge repeats the Host check, and adds
    the check CORS does not give a WebSocket: the Origin must be this console
    (cross-site WebSocket hijacking). A browser cannot send a bearer token on
    a WebSocket, so the first frame carries it when DASH_CONSOLE_TOKEN is set."""
    import tui_bridge

    ok = tui_bridge.origin_allowed
    assert ok("http://127.0.0.1:4001", "127.0.0.1:4001", set())
    assert ok("http://LOCALHOST:4001", "localhost:4001", set())
    for origin in ("http://evil.example", "http://127.0.0.1:9999", "null", "", None):
        assert not ok(origin, "127.0.0.1:4001", set()), origin
    assert ok("http://localhost:5173", "127.0.0.1:4001", {"http://localhost:5173"}), "explicit dev origin"

    bridge = tui_bridge.TuiBridge({"127.0.0.1", "localhost"})
    assert bridge.refusal({"host": "127.0.0.1:4001", "origin": "http://127.0.0.1:4001"}) is None
    assert bridge.refusal({"host": "rebind.example:4001", "origin": "http://rebind.example:4001"})[0] == 4403
    assert bridge.refusal({"host": "127.0.0.1:4001", "origin": "http://evil.example"})[0] == 4403
    assert bridge.refusal({"host": "127.0.0.1:4001"})[0] == 4403, "no Origin, no terminal"

    saved = os.environ.pop("DASH_CONSOLE_TOKEN", None)
    try:
        assert tui_bridge.token_ok(None) is True
        os.environ["DASH_CONSOLE_TOKEN"] = "s3cret-token"
        assert tui_bridge.token_ok(" s3cret-token ") is True
        assert tui_bridge.token_ok("wrong") is False and tui_bridge.token_ok(None) is False
    finally:
        os.environ.pop("DASH_CONSOLE_TOKEN", None)
        if saved is not None:
            os.environ["DASH_CONSOLE_TOKEN"] = saved

    try:
        from fastapi.testclient import TestClient
        from starlette.websockets import WebSocketDisconnect
    except ImportError:
        print("    (socket half skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app

    # TestClient sends `Host: testserver` on a WebSocket whatever base_url says
    # (and the bridge rightly refuses that), so every handshake names its Host.
    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    # A foreign Origin is refused before any process exists.
    try:
        with client.websocket_connect("/api/tui", headers={"Host": "127.0.0.1:4001", "Origin": "http://evil.example"}) as ws:
            ws.receive_text()
        raise AssertionError("a foreign origin reached the terminal")
    except WebSocketDisconnect as exc:
        assert exc.code == 4403, exc.code
    # The right Origin, but no hello frame → a protocol refusal, still no process.
    before = console_app.tui.active
    with client.websocket_connect("/api/tui", headers={"Host": "127.0.0.1:4001", "Origin": "http://127.0.0.1:4001"}) as ws:
        ws.send_text("not json")
        msg = ws.receive_json()
        assert msg["type"] == "error" and "hello" in msg["message"], msg
    assert console_app.tui.active == before
    # With a console token set, a hello without it is refused.
    os.environ["DASH_CONSOLE_TOKEN"] = "s3cret-token"
    try:
        with client.websocket_connect("/api/tui", headers={"Host": "127.0.0.1:4001", "Origin": "http://127.0.0.1:4001"}) as ws:
            ws.send_text('{"type":"hello","cols":80,"rows":24}')
            msg = ws.receive_json()
            assert msg["type"] == "error" and "token" in msg["message"], msg
    finally:
        os.environ.pop("DASH_CONSOLE_TOKEN", None)
        if saved is not None:
            os.environ["DASH_CONSOLE_TOKEN"] = saved


def test_page_routes_fall_back_to_the_app_and_api_404s_stay_json():
    """Every non-API path is the single-page app (a reload on
    /projects/zer0-mistakes keeps the deep link); an unknown /api path is a
    JSON 404, never the page; and an unbuilt page says how to build it."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app

    tmp = Path(tempfile.mkdtemp())
    saved = console_app.WEB_DIST
    try:
        client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
        console_app.WEB_DIST = tmp
        r = client.get("/projects/zer0-mistakes")
        assert r.status_code == 503 and "npm run build" in r.text, r.status_code
        (tmp / "assets").mkdir()
        (tmp / "index.html").write_text("<!doctype html><title>spa</title>")
        (tmp / "assets" / "app.js").write_text("console.log(1)")
        for path in ("/", "/projects/zer0-mistakes", "/config/schedule"):
            r = client.get(path)
            assert r.status_code == 200 and "spa" in r.text, path
        assert client.head("/jobs").status_code == 200
        r = client.get("/assets/app.js")
        assert r.status_code == 200 and "immutable" in r.headers.get("cache-control", "")
        assert "spa" in client.get("/../../etc/passwd").text, "traversal must fall back to the page"
        r = client.get("/api/no-such-route")
        assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")
    finally:
        console_app.WEB_DIST = saved
        shutil.rmtree(tmp, ignore_errors=True)


def test_project_detail_joins_one_projects_signals():
    """The project drill-down: registry entry + harness deployment + crons +
    attention + lake rows, joined on the name; unknown and malformed names are
    refused rather than returning an empty document."""
    registry = core.load_yaml(core.DATA / "projects.yml") or []
    name = next(p["name"] for p in registry if isinstance(p, dict) and p.get("name"))
    d = core.project_detail(name)
    assert d["name"] == name and d["registry"].get("name") == name
    assert all(s["repo"] == name for s in d["schedule"])
    assert all(a.get("repo") == name for a in d["attention"])
    json.dumps(d, default=str)
    for bad, exc in (("no-such-project-xyz", KeyError), ("../etc", ValueError), ("", ValueError)):
        try:
            core.project_detail(bad)
            raise AssertionError(f"{bad!r} was not refused")
        except exc:
            pass


def test_work_board_reads_the_committed_signals():
    """The Work board builds from the committed snapshots (and whatever
    submodules are checked out) without a network, serialises, and keeps its
    six lanes; the published variant carries no spec or BACKLOG item."""
    doc = core.work_board()
    json.dumps(doc)
    assert [lane["id"] for lane in doc["lanes"]] == ["triage", "ready", "doing", "review", "blocked", "hold"]
    assert {lp["id"] for lp in doc["loops"]} == {"t1", "t2", "t3", "evolve", "human"}
    assert doc["queue_path"] == "_data/work_queue.yml"
    pub = core.work_board(local=False)
    assert not [i for i in pub["items"] if i["kind"] in ("spec", "backlog")]
    assert pub["sources"]["local"]["scanned"] is False


def test_work_apply_moves_labels_through_github_and_files_in_the_tree():
    """A board plan: the issue move goes to the label writer (only with
    confirm), the roadmap priority to roadmap.yml (header kept), the BACKLOG /
    issue priority to work_queue.yml — and the moved card stays in its new lane
    until the snapshot catches up. Nothing is committed."""
    tmp = Path(tempfile.mkdtemp(prefix="console-work-"))
    saved = core.WORK_QUEUE, core.ROADMAP, dict(core.WORK_MOVES)
    core.WORK_QUEUE, core.ROADMAP = tmp / "work_queue.yml", tmp / "roadmap.yml"
    shutil.copy(core.DATA / "roadmap.yml", core.ROADMAP)
    try:
        board = core.work_board(local=False)
        issue = next((i for i in board["items"] if i["kind"] == "issue" and "ready" in i["movable"]), None)
        road = next((i for i in board["items"] if i["kind"] == "roadmap"), None)
        assert issue and road, "the committed snapshots carry no movable issue or roadmap spec"
        new_prio = "P0" if road["priority"] != "P0" else "P3"
        plan = {"stage": {issue["key"]: "ready"}, "priority": {road["key"]: new_prio, issue["key"]: "P1"}}
        try:
            core.work_apply(plan, confirm=False, label_writer=lambda *a: {})
            raise AssertionError("a label move went through without confirm")
        except PermissionError:
            pass
        assert not core.WORK_QUEUE.exists(), "a refused plan wrote the queue anyway"
        calls = []

        def writer(nwo, number, add, remove):
            calls.append((nwo, number, add, remove))
            return {"at": "2999-01-01T00:00:00+00:00", "ok": True}

        r = core.work_apply(plan, confirm=True, label_writer=writer)
        state = core.work_inputs(local=False)["cfg"]["labels"]["state"]
        add, remove = core._work_module().label_move(issue["stage"], "ready", state)
        assert calls == [(issue["nwo"], issue["detail"]["number"], add, remove)] and add == ["agent:ready"], calls
        assert all(x["ok"] for x in r["results"]), r["results"]
        text = core.ROADMAP.read_text()
        assert text.startswith("# ====") and f"  priority: {new_prio}" in text
        queued = core.load_yaml(core.WORK_QUEUE)
        assert queued["priority"] == {issue["key"]: "P1"} and queued["schema"] == "work-queue/v1"
        after = {i["key"]: i for i in r["board"]["items"]}
        assert after[issue["key"]]["lane"] == "ready", "the moved card snapped back to its old lane"
        assert after[road["key"]]["priority"] == new_prio
        assert "new file" in r["diff"] or r["diff"] == ""     # outside the repo: no git diff to show
        try:
            core.work_apply({"stage": {"pr:bamr87/bamr87#1": "ready"}}, confirm=True, label_writer=writer)
            raise AssertionError("a key that is not on the board was accepted")
        except ValueError:
            pass
        failing = core.work_apply({"stage": {issue["key"]: "hold"}}, confirm=True,
                                  label_writer=lambda *a: (_ for _ in ()).throw(RuntimeError("GitHub 403: no")))
        assert failing["results"][0]["ok"] is False and "403" in failing["results"][0]["error"]
    finally:
        core.WORK_QUEUE, core.ROADMAP = saved[0], saved[1]
        core.WORK_MOVES.clear()
        core.WORK_MOVES.update(saved[2])


def test_work_routes_gate_labels_and_refuse_bad_plans():
    """Over HTTP: the board answers, a preview of a bad plan is a 400 that
    names the change, a plan that moves labels without confirm is a 403 and
    writes nothing, and an unknown item is a 404."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app

    tmp = Path(tempfile.mkdtemp(prefix="console-work-http-"))
    saved = core.WORK_QUEUE
    core.WORK_QUEUE = tmp / "work_queue.yml"
    try:
        client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
        board = client.get("/api/work")
        assert board.status_code == 200 and board.json()["schema"] == "work-board/v1"
        issue = next((i for i in board.json()["items"] if i["kind"] == "issue" and "hold" in i["movable"]), None)
        assert issue, "no movable issue in the committed snapshot"
        r = client.post("/api/work/preview", json={"plan": {"stage": {"pr:bamr87/bamr87#1": "ready"}}})
        assert r.status_code == 400 and "not on the board" in r.json()["detail"], r.text
        r = client.post("/api/work/preview", json={"plan": {"stage": {issue["key"]: "hold"}}})
        assert r.status_code == 200 and r.json()["preview"] and r.json()["changes"][0]["target"] == "github"
        r = client.post("/api/work/apply", json={"plan": {"stage": {issue["key"]: "hold"}}})
        assert r.status_code == 403 and "confirm" in r.json()["detail"], r.text
        assert not core.WORK_QUEUE.exists()
        assert client.get("/api/work/item", params={"key": "issue:nobody/nothing#1"}).status_code == 404
        assert client.get("/api/work/item", params={"key": "../../etc/passwd"}).status_code == 404
    finally:
        core.WORK_QUEUE = saved


def test_pull_specs_reads_each_spec_at_the_pr_head():
    """A PR's drill-down: the spec packages it changes, read at its head sha
    with the kit's rules, the ones it only mentions, and the BACKLOG.md lines
    it adds or moves (a moved line is one '-' and one '+')."""
    import base64 as b64
    import github_link as ghl

    spec = "# Spec: Thing\n\n- **Status**: in-progress\n\nFR-1 a. FR-2 b.\n\nOPEN QUESTION OQ-1: x?\n"
    tasks = "## T-001 — A\n- **Status**: `[x]`\nFR-1\n\n## T-002 — B\n- **Status**: `[ ]`\n\n## Follow-ups Discovered\n"
    patch = ("@@ -1,3 +1,3 @@\n-- **BL-20261001-01** — *feature, med* — Old place.\n"
             "+- **BL-20261001-01** — *feature, med* — claimed-by:specs/007-thing — Old place.\n"
             "+- **BL-20261027-01** — *test-gap, high* — A new gap.\n")
    seen = []

    def fake(method, url, *, headers, body, timeout=20.0):
        seen.append(url)
        if url.endswith("/pulls/12"):
            return 200, {}, {"title": "feat: thing (specs/007-thing, specs/003-other)", "html_url": "u", "state": "open",
                             "draft": True, "head": {"sha": "abc123", "ref": "feat/thing"}, "base": {"ref": "main"},
                             "user": {"login": "bamr87"}, "labels": [], "body": "see specs/009-later"}
        if "/pulls/12/files" in url:
            return 200, {}, [{"filename": "specs/007-thing/spec.md"}, {"filename": "specs/007-thing/tasks.md"},
                             {"filename": "BACKLOG.md", "patch": patch}, {"filename": "src/x.py"}]
        if "/contents/" in url:
            assert "ref=abc123" in url, url
            text = spec if url.split("?")[0].endswith("spec.md") else tasks if "tasks.md" in url else None
            if text is None:
                return 404, {}, {"message": "Not Found"}
            return 200, {}, {"encoding": "base64", "content": b64.b64encode(text.encode()).decode()}
        return 404, {}, {"message": "Not Found"}

    saved_http, saved_tok = ghl._http, os.environ.get("GH_TOKEN")
    ghl._http, os.environ["GH_TOKEN"] = fake, "gho_FAKEtokenFAKEtokenFAKEtoken0000"
    try:
        d = ghl.pull_specs("bamr87/law-ai", 12)
    finally:
        ghl._http = saved_http
        if saved_tok is None:
            os.environ.pop("GH_TOKEN", None)
        else:
            os.environ["GH_TOKEN"] = saved_tok
    s = d["specs"][0]
    assert [x["slug"] for x in d["specs"]] == ["007-thing"] and s["changed"] == ["spec", "tasks"]
    assert s["status"] == "in-progress" and s["tasks"] == {"total": 2, "done": 1, "doing": 0}
    assert s["open_questions"] == ["OQ-1"] and s["requirements"]["uncovered"] == ["FR-2"]
    assert d["mentioned"] == ["003-other", "009-later"]
    assert d["backlog"]["moved"] == ["BL-20261001-01"] and [i["id"] for i in d["backlog"]["added"]] == ["BL-20261027-01"]
    assert d["files"]["total"] == 4 and d["files"]["by_area"]["specs"] == 2
    assert not [u for u in seen if "/contents/specs/003" in u], "a merely mentioned spec was fetched"


class _FakeGitHub:
    """Stands in for github.com + api.github.com: records every call, answers
    from a script. Lets the OAuth and repo-write paths run with no network."""
    TOKEN = "gho_FAKEtokenFAKEtokenFAKEtoken0000"

    def __init__(self):
        self.calls = []
        self.token_answers = []

    def __call__(self, method, url, *, headers, body, timeout=20.0):
        import urllib.parse as up
        form = dict(up.parse_qsl(body.decode())) if body and headers.get("Content-Type", "").startswith("application/x-www-form") else None
        payload = json.loads(body) if body and form is None else None
        self.calls.append({"method": method, "url": url, "form": form, "json": payload, "headers": headers})
        if url.endswith("/login/device/code"):
            return 200, {}, {"device_code": "DEV-123", "user_code": "ABCD-1234",
                             "verification_uri": "https://github.com/login/device", "expires_in": 900, "interval": 5}
        if url.endswith("/login/oauth/access_token"):
            return 200, {}, (self.token_answers.pop(0) if self.token_answers else {"access_token": self.TOKEN, "scope": "repo"})
        if url.endswith("/user"):
            return 200, {"X-OAuth-Scopes": "repo, workflow", "X-RateLimit-Remaining": "4999", "X-RateLimit-Limit": "5000"}, \
                {"login": "octo", "name": "Octo Cat"}
        if "/labels/" in url and method == "DELETE":
            return 404, {}, {"message": "Label does not exist"}
        return 201, {}, {"html_url": "https://github.com/x/y/issues/9", "number": 9}


def _with_fake_github(fn):
    import github_link as ghl
    fake = _FakeGitHub()
    saved_http, saved_env = ghl._http, {k: os.environ.get(k) for k in
                                         ("GH_TOKEN", "GITHUB_TOKEN", "GITHUB_OAUTH_CLIENT_ID", "GITHUB_OAUTH_CLIENT_SECRET")}
    saved_session = set(core._SESSION_CREDS)
    ghl._http = fake
    ghl._GH_CACHE.update(at=time.time(), token=None)       # pretend gh has no login
    for k in saved_env:
        os.environ.pop(k, None)
    try:
        fn(ghl, fake)
    finally:
        ghl._http = saved_http
        ghl._GH_CACHE.update(at=0.0, token=None)
        ghl._FLOWS.clear()
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        core._SESSION_CREDS.clear()
        core._SESSION_CREDS.update(saved_session)


def test_github_device_flow_delivers_the_token_server_side_only():
    """Device flow: the page gets a user code, never the device code or the
    token; GitHub is polled at most once per its interval however often the
    page asks; slow_down widens the interval; the token lands in GH_TOKEN."""
    def run(ghl, fake):
        try:
            ghl.start_device("session")
            raise AssertionError("started without a client id")
        except RuntimeError:
            pass
        os.environ["GITHUB_OAUTH_CLIENT_ID"] = "Ov23liTESTCLIENT01"
        out = ghl.start_device("session", "repo workflow")
        assert out["user_code"] == "ABCD-1234" and "device_code" not in json.dumps(out)
        fid = out["flow_id"]
        # Too early: no call to GitHub at all.
        before = len(fake.calls)
        assert ghl.poll_device(fid)["status"] == "pending" and len(fake.calls) == before
        fake.token_answers = [{"error": "authorization_pending"}, {"error": "slow_down", "interval": 10}, {"access_token": fake.TOKEN}]
        ghl._FLOWS[fid]["next_poll"] = 0
        assert ghl.poll_device(fid)["status"] == "pending"
        ghl._FLOWS[fid]["next_poll"] = 0
        ghl.poll_device(fid)
        assert ghl._FLOWS[fid]["interval"] == 10, "slow_down must widen the interval"
        ghl._FLOWS[fid]["next_poll"] = 0
        done = ghl.poll_device(fid)
        assert done["status"] == "connected" and done["login"] == "octo", done
        assert fake.TOKEN not in json.dumps(done)
        assert os.environ.get("GH_TOKEN") == fake.TOKEN and "GH_TOKEN" in core._SESSION_CREDS
        poll = [c for c in fake.calls if c["url"].endswith("/access_token")][-1]["form"]
        assert poll["grant_type"] == "urn:ietf:params:oauth:grant-type:device_code" and "client_secret" not in poll
        st = ghl.status()
        assert st["connected"] and st["kind"] == "OAuth app" and st["scopes"] == ["repo", "workflow"]
        assert fake.TOKEN not in json.dumps(st)
        # .env needs an explicit confirm; a bad store or scope string is refused.
        for bad in (lambda: ghl.start_device("env"), lambda: ghl.start_device("disk"),
                    lambda: ghl.start_device("session", "repo; rm -rf")):
            try:
                bad()
                raise AssertionError("accepted a bad request")
            except (PermissionError, ValueError):
                pass
    _with_fake_github(run)


def test_github_web_flow_uses_pkce_and_a_single_use_state():
    def run(ghl, fake):
        import base64 as b64
        import hashlib
        import urllib.parse as up
        os.environ["GITHUB_OAUTH_CLIENT_ID"] = "Ov23liTESTCLIENT01"
        try:
            ghl.start_web("session", "", "127.0.0.1:4011")
            raise AssertionError("the browser flow started without a client secret")
        except RuntimeError:
            pass
        os.environ["GITHUB_OAUTH_CLIENT_SECRET"] = "s3cret-client-secret"
        out = ghl.start_web("session", "", "127.0.0.1:4011")
        q = dict(up.parse_qsl(up.urlsplit(out["authorize_url"]).query))
        assert q["redirect_uri"] == "http://127.0.0.1:4011/api/github/oauth/callback", q
        assert q["code_challenge_method"] == "S256" and len(q["code_challenge"]) == 43 and len(q["state"]) >= 32
        try:
            ghl.finish_web("code", "not-a-state")
            raise AssertionError("an unknown state was accepted")
        except PermissionError:
            pass
        done = ghl.finish_web("the-code", q["state"])
        assert done["status"] == "connected", done
        ex = [c for c in fake.calls if c["url"].endswith("/access_token")][-1]["form"]
        challenge = b64.urlsafe_b64encode(hashlib.sha256(ex["code_verifier"].encode()).digest()).decode().rstrip("=")
        assert challenge == q["code_challenge"] and ex["redirect_uri"] == q["redirect_uri"]
        try:
            ghl.finish_web("the-code", q["state"])
            raise AssertionError("a state was used twice")
        except PermissionError:
            pass
    _with_fake_github(run)


def test_github_writes_are_fleet_scoped_confirmed_and_logged():
    def run(ghl, fake):
        os.environ["GH_TOKEN"] = fake.TOKEN
        fleet = ghl.fleet_repos()
        hub = (core.load_yaml(core.DATA / "fleet.yml") or {}).get("hub", {}).get("repo", "bamr87/bamr87")
        assert hub.lower() in fleet and "microsoft/skills" not in fleet, "an external mirror must not be writable"
        refusals = [
            (lambda: ghl.act("microsoft/skills", "issue.comment", {"number": 1, "body": "x"}, True), PermissionError),
            (lambda: ghl.act(hub, "issue.comment", {"number": 1, "body": "x"}, False), PermissionError),
            (lambda: ghl.act(hub, "repo.delete", {}, True), ValueError),
            (lambda: ghl.act(hub, "issue.comment", {"number": -1, "body": "x"}, True), ValueError),
            (lambda: ghl.act(hub, "issue.close", {"number": 2, "reason": "spite"}, True), ValueError),
            (lambda: ghl.act("../../etc", "issue.comment", {"number": 1, "body": "x"}, True), ValueError),
        ]
        for call, exc in refusals:
            try:
                call()
                raise AssertionError("a write that should be refused went through")
            except exc:
                pass
        assert not [c for c in fake.calls if c["method"] != "GET"], "a refused write reached GitHub"
        e = ghl.act(hub, "issue.create", {"title": "From the console", "body": "hi", "labels": "a, b"}, True)
        assert e["ok"] and e["target"] == "#9", e
        c = fake.calls[-1]
        assert c["method"] == "POST" and c["url"].endswith(f"/repos/{hub}/issues") and c["json"]["labels"] == ["a", "b"]
        ghl.act(hub, "issue.labels", {"number": 3, "add": [], "remove": ["gone"]}, True)  # 404 on remove is fine
        ghl.act(hub, "run.rerun_failed", {"run_id": 77}, True)
        assert fake.calls[-1]["url"].endswith("/actions/runs/77/rerun-failed-jobs")
        ghl.act(hub, "workflow.disable", {"workflow_id": 5}, True)
        assert fake.calls[-1]["method"] == "PUT" and fake.calls[-1]["url"].endswith("/actions/workflows/5/disable")
        log = ghl.action_log()
        assert log[0]["action"] == "workflow.disable" and fake.TOKEN not in json.dumps(log)
        saved = ghl.GITHUB_WRITES
        ghl.GITHUB_WRITES = False
        try:
            ghl.act(hub, "run.cancel", {"run_id": 1}, True)
            raise AssertionError("DASH_CONSOLE_GITHUB_WRITES=off did not stop a write")
        except PermissionError:
            pass
        finally:
            ghl.GITHUB_WRITES = saved
    _with_fake_github(run)


def test_github_callback_needs_no_bearer_but_everything_else_does():
    """The OAuth callback is a browser navigation, which cannot carry the
    console token, so it is guarded by the flow's state instead — and it must
    never echo a token. Every other GitHub route still wants the bearer."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import app as console_app

    saved = os.environ.get("DASH_CONSOLE_TOKEN")
    os.environ["DASH_CONSOLE_TOKEN"] = "s3cret-token"
    try:
        client = TestClient(console_app.app, base_url="http://127.0.0.1:4001", follow_redirects=False)
        r = client.get("/api/github/oauth/callback?code=abc&state=forged")
        assert r.status_code == 303 and r.headers["location"].startswith("/github?oauth=error"), r.headers
        for path in ("/api/github/status", "/api/github/repos", "/api/github/log"):
            assert client.get(path).status_code == 401, path
        assert client.post("/api/github/oauth/start", json={"flow": "device"}).status_code == 401
        assert client.post("/api/github/repos/bamr87/bamr87/actions", json={"action": "run.cancel"}).status_code == 401
    finally:
        if saved is None:
            os.environ.pop("DASH_CONSOLE_TOKEN", None)
        else:
            os.environ["DASH_CONSOLE_TOKEN"] = saved


def test_sprints_document_reads_the_records_and_nothing_writes_them():
    """The /sprints page's document (tools/sprint_record.py): the live records linted,
    the fixture rendered from DASH_SPRINTS_DIR, an empty directory as the empty state —
    and, over HTTP, one GET route and no route that writes a record."""
    import yaml
    fixture = core.TOOLS / "test_sprint_record_fixture.yml"
    records = [d for d in yaml.safe_load_all(fixture.read_text(encoding="utf-8")) if d]
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "sprints"
        folder.mkdir()
        for r in records:
            (folder / f"{r['slug']}.yml").write_text(yaml.safe_dump(r, sort_keys=False), encoding="utf-8")
        queue = Path(tmp) / "work_queue.yml"
        queue.write_text(yaml.safe_dump({"schema": "work-queue/v1", "order": ["issue:example-org/example-site#12"]}),
                         encoding="utf-8")
        with mock.patch.dict(os.environ, {"DASH_SPRINTS_DIR": str(folder)}), mock.patch.object(core, "WORK_QUEUE", queue):
            doc = core.sprints_doc()
        assert doc["schema"] == "sprint-records/v1" and doc["count"] == 2 and doc["errors"] == [], doc["errors"]
        assert doc["active"] == "fixture-inquiry-form" and doc["sprints"][0]["phase_name"] == "test"
        assert doc["cost_label"] == core.COST_LABEL and tmp not in json.dumps(doc), "no local path in the document"
        with mock.patch.dict(os.environ, {"DASH_SPRINTS_DIR": str(Path(tmp) / "none")}):
            assert core.sprints_doc()["sprints"] == []
    live = core.sprints_doc()
    assert live["dir"] == "_data/sprints" and live["errors"] == [], live["errors"]
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    import app as console_app
    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    r = client.get("/api/sprints")
    assert r.status_code == 200 and r.json()["schema"] == "sprint-records/v1", r.text[:300]
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)("/api/sprints").status_code in (404, 405), method
    writers = [route.path for route in console_app.app.routes
               if str(getattr(route, "path", "")).startswith("/api/sprints") and set(getattr(route, "methods", ()) or ()) - {"GET", "HEAD"}]
    assert writers == [], f"a route writes sprint records: {writers}"


def test_voices_editor_previews_writes_nothing_and_files_only_through_a_confirmed_staged_plan():
    """The Voices editor (constitution § 23 rule 7, the write path § 11.8): the page's document carries the
    file's check errors and its drift from main; a preview writes nothing; staging puts the previewed bytes
    under the job dir, never the working tree, and refuses an edit that fails the check, changes nothing or no
    longer matches its plan; `voices-pr` needs that staged plan, is a dry run without apply, needs confirm with
    it, and never takes `scheduled`."""
    import copy
    doc = core.voices_doc()
    assert doc["schema"] == "voices-editor/v1" and doc["ok"] and doc["canonical"], doc["errors"]
    assert {"ref", "available", "differs", "diff", "changes"} <= set(doc["drift"]) and doc["enums"]["cadence"] == ["daily", "weekly"]
    path = core.REPO_ROOT / "_data" / "voices" / "voices.yml"
    before = path.read_bytes()
    data = copy.deepcopy(doc["data"])
    data["sites"]["lifehacker.dev"]["personas"]["kit"]["tone"] = "candid, caffeinated"
    p = core.voices_preview(data)
    assert path.read_bytes() == before, "a preview wrote the file"
    assert p["ok"] and p["changed"] and "sites.lifehacker.dev.personas.kit.tone" in p["changes"], p
    bad = copy.deepcopy(data)
    bad["sites"]["lifehacker.dev"]["personas"]["kit"]["style"]["humor"] = "loud"
    assert not core.voices_preview(bad)["ok"]
    for args, exc in (((data, ""), ValueError), ((data, "nope"), ValueError), ((data, "0" * 16), PermissionError),
                      ((bad, core.voices_preview(bad)["plan_id"]), ValueError)):
        try:
            core.voices_stage(*args)
        except exc:
            continue
        raise AssertionError(f"staged {args[1]!r}")
    plan = p["plan_id"]
    for params in ({}, {"plan_id": "nope"}, {"plan_id": plan}):            # nothing staged yet
        try:
            core.build_argv("voices-pr", params)
        except ValueError:
            continue
        raise AssertionError(f"voices-pr built without a staged plan: {params}")
    staged = core.voices_stage(data, plan)
    assert staged["staged"] and staged["plan_id"] == plan and path.read_bytes() == before
    copy_path = core.voices_stage_dir() / f"{plan}.yml"
    assert copy_path.read_text() == p["text"] and core.REPO_ROOT not in copy_path.parents, copy_path
    argv, remote = core.build_argv("voices-pr", {"plan_id": plan})
    assert remote is False and argv[1:5] == [str(core.TOOLS / "voices.py"), "pr", "--file", str(copy_path)], argv
    assert "--apply" not in argv and argv[-2:] == ["--plan-id", plan]
    argv, remote = core.build_argv("voices-pr", {"plan_id": plan, "apply": True})
    assert remote is True and argv[-1] == "--apply"
    try:
        core.build_argv("voices-pr", {"plan_id": plan, "apply": True, "scheduled": True})
    except ValueError as exc:
        assert "scheduled" in str(exc)
    else:
        raise AssertionError("voices-pr took scheduled")
    try:
        core.JobManager(Path(tempfile.mkdtemp())).submit("voices-pr", {"plan_id": plan, "apply": True}, confirm=False)
    except PermissionError:
        pass
    else:
        raise AssertionError("voices-pr apply ran without confirm")
    op = next(o for o in core.list_ops() if o["id"] == "voices-pr")
    assert op["remote_write"] and op["confirm"] == "write" and op["params"] == ["plan_id", "apply"], op
    copy_path.unlink()


def test_voices_routes_serve_the_document_and_a_preview_that_writes_nothing():
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    import app as console_app
    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    doc = client.get("/api/voices").json()
    assert doc["schema"] == "voices-editor/v1" and doc["path"] == "_data/voices/voices.yml" and doc["ok"], doc.get("errors")
    path = core.REPO_ROOT / "_data" / "voices" / "voices.yml"
    before = path.read_bytes()
    data = doc["data"]
    data["sites"]["lifehacker.dev"]["personas"]["kit"]["enabled"] = "sometimes"
    r = client.post("/api/voices/preview", json={"data": data})
    assert r.status_code == 200 and not r.json()["ok"] and any("enabled" in e for e in r.json()["errors"]), r.text
    assert path.read_bytes() == before, "a preview wrote the file"
    r = client.post("/api/voices/stage", json={"data": data, "plan_id": r.json()["plan_id"]})
    assert r.status_code == 400 and "check" in r.json()["detail"], r.text
    data["sites"]["lifehacker.dev"]["personas"]["kit"]["enabled"] = True
    data["sites"]["lifehacker.dev"]["personas"]["kit"]["tone"] = "candid, caffeinated"
    r = client.post("/api/voices/stage", json={"data": data, "plan_id": "0" * 16})
    assert r.status_code == 409 and "preview again" in r.json()["detail"], r.text
    assert client.post("/api/voices/preview", json={"text": "x"}).status_code == 422
    assert path.read_bytes() == before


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
    print(f"{'FAIL' if failures else 'OK'} — console fixture tests")
    return 1 if failures else 0


def test_refine_ops_are_local_dollar_free_and_validated():
    """JEV capability three in the console (docs/HARNESS-REFINEMENT.md, ADR 0004 P2): every refine op is
    `tools/dash refine …`, needs no token and never writes remotely; the builders refuse what the CLI would."""
    steps = core.agent_steps()
    loop = steps[0]["loop"] if steps else "repo-scout"
    argv, remote = core.build_argv("refine-surface", {})
    assert argv[1:] == ["refine", "surface", "check"] and remote is False, argv
    assert core.build_argv("refine-surface", {"target": "fleet"})[0][1:] == ["refine", "surface", "fleet"]
    assert core.build_argv("refine-surface", {"target": "SCHEMA"})[0][1:] == ["refine", "surface", "fleet", "--only", "SCHEMA"]
    argv, remote = core.build_argv("refine-plan", {"loop": loop, "k": "2", "mode": "sequential", "target": "SCHEMA"})
    assert argv[1:] == ["refine", "plan", loop, "--k", "2", "--mode", "sequential", "--target", "SCHEMA"] and remote is False
    argv, _ = core.build_argv("refine-evidence", {"loop": loop, "item": "bamr87/SCHEMA", "stage": "compose"})
    assert argv[1:] == ["refine", "evidence", loop, "--item", "bamr87/SCHEMA", "--stage", "compose", "--k", "1", "--json"]
    assert core.build_argv("refine-library-check", {})[0][1:] == ["refine", "library", "check"]
    for op, bad in (("refine-plan", {"loop": "no-such-loop"}), ("refine-plan", {"loop": loop, "k": "9"}),
                    ("refine-plan", {"loop": loop, "mode": "wide"}), ("refine-plan", {"loop": loop, "target": "x y"}),
                    ("refine-evidence", {"loop": loop}), ("refine-evidence", {"loop": loop, "item": "SCHEMA"}),
                    ("refine-evidence", {"loop": loop, "item": "bamr87/SCHEMA", "stage": "judge"}),
                    ("refine-evidence", {"loop": loop, "item": "bamr87/SCHEMA", "run_id": "../x"}),
                    ("refine-surface", {"target": "a b"})):
        try:
            core.build_argv(op, bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"{op} {bad} accepted")
    rows = {o["id"]: o for o in core.list_ops()}
    for op in ("refine-surface", "refine-plan", "refine-evidence", "refine-library-check", "assist"):
        assert rows[op]["group"] == "refine" and rows[op]["needs_token"] is False, rows[op]
        assert rows[op]["remote_write"] is (op == "assist"), op
    assert rows["refine-plan"]["loops"] and rows["refine-evidence"]["stages"] == list(core.REFINE_STAGES)
    for loop_row in core.LOOPS:
        if loop_row["workflow"] in ("repo-scout", "repo-evolution", "fleet-pulse"):
            assert "refine-plan" in loop_row["local_ops"], loop_row["id"]


def test_assist_op_is_a_capped_read_only_mcp_session_behind_the_spend_gate():
    """The assistant: one `dash-gen ai-run` session whose prompt (the question and the page context in
    tools/console/assist.prompt.txt) goes to a file on the job dir, the `fleet` MCP server its only server,
    the read tools allowed and every writing tool denied, the cap from fleet.yml assistant.budget_usd; it
    always asks (confirm spend), runs alone, and is refused without a question or when switched off."""
    argv, remote = core.build_argv("assist", {"question": "Which repos are red, and why?", "context": "page /overview"})
    assert remote is True and argv[1] == "ai-run" and "--isolate" not in argv, argv
    assert argv[argv.index("--cwd") + 1] == str(core.REPO_ROOT) and "--stream" in argv and "--usage-limit" in argv
    cfg = core.assistant_config()
    assert argv[argv.index("--max-budget-usd") + 1] == f"{cfg.budget_usd:g}"
    assert argv[argv.index("--timeout") + 1] == str(cfg.timeout_s)
    tail = argv[argv.index("--") + 1:]
    assert tail[tail.index("--model") + 1] == cfg.model and tail[tail.index("--max-turns") + 1] == str(cfg.max_turns)
    assert tail[tail.index("--permission-mode") + 1] == "dontAsk" and "--strict-mcp-config" in tail
    assert "--dangerously-skip-permissions" not in tail and "bypassPermissions" not in tail
    allowed = tail[tail.index("--allowedTools") + 1: tail.index("--disallowedTools")]
    assert allowed == list(core.ASSIST_ALLOWED) and "mcp__fleet" in allowed
    denied = tail[tail.index("--disallowedTools") + 1:]
    assert set(denied) >= {"Bash", "Write", "Edit", "WebFetch", "WebSearch"}
    prompt_file = Path(argv[argv.index("--prompt-file") + 1])
    assert prompt_file.is_relative_to(core.JOB_DIR) and prompt_file.is_file()
    prompt = prompt_file.read_text(encoding="utf-8")
    assert "Which repos are red, and why?" in prompt and "page /overview" in prompt and "{{" not in prompt
    # the brief of the page it was asked from (assist_briefs.py): where to start, before the question
    assert "# THIS SECTION\n\nThe person is on Overview:" in prompt and "`console_overview`" in prompt
    assert prompt.index("# THIS SECTION") < prompt.index("# THE QUESTION")
    assert {"prs", "switches", "overview"} <= {b["id"] for b in core.assist_doc()["briefs"]}
    mcp = json.loads(Path(tail[tail.index("--mcp-config") + 1]).read_text(encoding="utf-8"))
    assert list(mcp["mcpServers"]) == ["fleet"] and mcp["mcpServers"]["fleet"]["command"].endswith("tools/console/mcp.sh")
    assert "token" not in json.dumps(mcp).lower(), "the token reaches the MCP server by the environment, never a file"
    env = mcp["mcpServers"]["fleet"]["env"]
    assert (env["HARNESS_MCP_ALLOW_WRITES"], env["HARNESS_MCP_FLEET_COMPAT"], env["HARNESS_MCP_SCOPES"],
            env["HARNESS_MCP_PAGE_SESSION"]) == ("0", "0", "", ""), "no page attached: no scope, no session, no writes"
    assert "No page is attached" in prompt and "first message of the conversation" in prompt
    for bad in ({}, {"question": "   "}, {"question": "x" * (core.ASSIST_MAX_CHARS + 1)}, {"question": "a\0b"}):
        try:
            core.build_argv("assist", bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"assist {bad} accepted")
    row = next(o for o in core.list_ops() if o["id"] == "assist")
    assert row["confirm"] == "spend" and row["exclusive"] == "assist" and row["remote_write"] is True
    # the structured view: question + answer once the result file exists
    job = core.Job("assist", argv, True, {"question": "Which repos are red, and why?", "context": "page /overview"})
    view = core.assist_job_fields(job)
    assert view["question"].startswith("Which repos") and view["answer"] is None and view["cost_label"] == core.COST_LABEL
    Path(argv[argv.index("--result-file") + 1]).write_text(json.dumps({"result": "Three repos are red: …", "num_turns": 4,
                                                                      "total_cost_usd": 0.0321, "subtype": "success",
                                                                      "modelUsage": {"claude-sonnet-5-5": {}}}), encoding="utf-8")
    Path(argv[argv.index("--outcome-file") + 1]).write_text(json.dumps({"kind": "ok", "cost_usd": 0.0321, "cost_source": "reported"}),
                                                           encoding="utf-8")
    view = core.assist_job_fields(job)
    assert view["answer"].startswith("Three repos") and view["turns"] == 4 and view["cost_usd"] == 0.0321
    assert view["models"] == ["claude-sonnet-5-5"] and view["outcome"] == "ok" and view["cost_source"] == "reported"
    # switched off in fleet.yml → unavailable, and the builder refuses
    orig = core.assistant_config
    core.assistant_config = lambda fleet=None: core.AssistConfig(enabled=False, model="claude-sonnet-5-5", max_turns=1,
                                                                 budget_usd=1.0, timeout_s=60, conversation_messages=5,
                                                                 page_access="act", fleet_pages="act")
    try:
        assert "off" in (core.assist_unavailable() or "") or core.claude_unavailable()
        assert core.assistant_page_access() == "off", "an assistant that is off shares no page"
        assert core.assistant_fleet_pages() == "off", "and admits no fleet page"
        try:
            core.build_argv("assist", {"question": "hi"})
        except ValueError as exc:
            assert "off" in str(exc)
        else:
            raise AssertionError("a switched-off assistant must refuse")
    finally:
        core.assistant_config = orig
    models = {"allowed": {"anthropic": ["claude-sonnet-5-5"]}}
    good = {"enabled": True, "model": "claude-sonnet-5-5", "max_turns": 1, "budget_usd": 1, "timeout_s": 60,
            "conversation_messages": 5, "page_access": "look", "fleet_pages": "off"}
    cfg = core.assistant_config({"assistant": good, "ai_models": models})
    assert cfg.page_access == "look" and cfg.conversation_messages == 5 and cfg.fleet_pages == "off"
    for change, why in (({"model": "sonnet"}, "exact id"), ({"enabled": "yes"}, "boolean"), ({"max_turns": 0}, "max_turns"),
                        ({"budget_usd": 0}, "budget_usd"), ({"conversation_messages": 0}, "conversation_messages"),
                        ({"conversation_messages": True}, "conversation_messages"),
                        # a bare `off` in YAML is the boolean False: refused, and told to quote it
                        ({"page_access": False}, "quoted"), ({"page_access": "write"}, "page_access"),
                        ({"fleet_pages": False}, "quoted"), ({"fleet_pages": "all"}, "fleet_pages"),
                        ({"surprise": 1}, "unknown")):
        bad = {"assistant": {**good, **change}, "ai_models": models}
        try:
            core.assistant_config(bad)
        except ValueError as exc:
            assert why in str(exc), (change, str(exc))
        else:
            raise AssertionError(f"assistant config {bad} accepted")


def test_refine_documents_read_the_run_records_and_never_carry_a_local_path():
    """/api/refine: the hub's surface check, one plan per agent step, the library, the evidence trees and the
    review queue of unfiled previews — from a fixture run record; the public shape carries no local-only
    section and no absolute path."""
    import tempfile
    base = Path(tempfile.mkdtemp(prefix="console-refine-"))
    runs, refine_dir, lib_dir = base / "runs", base / "refine", base / "lib"
    run = runs / "20261101T120000Z-repo-scout-scout-aaaaaa"
    (run / "items" / "bamr87__SCHEMA" / "bodies").mkdir(parents=True)
    (run / "run.json").write_text(json.dumps({"schema": "jev-loop-run/v1", "loop": "repo-scout", "step": "scout",
                                              "finished": "2026-11-01T12:01:00Z",
                                              "items": [{"key": "bamr87/SCHEMA", "dir": "bamr87__SCHEMA", "name": "SCHEMA",
                                                         "status": "previewed", "publishable": True, "plan_id": "abc",
                                                         "reason": "1 issue(s) previewed", "cost_usd": 0.1,
                                                         "facts": {"would_file": 1}}]}), encoding="utf-8")
    (run / "attempts.jsonl").write_text(json.dumps({"decision": "attempt", "item": "bamr87/SCHEMA", "loop": "repo-scout",
                                                    "step": "scout", "validated_sha256": "f" * 64, "head_sha": "abc123"}) + "\n",
                                        encoding="utf-8")
    (run / "items" / "bamr87__SCHEMA" / "publish-plan.md").write_text("# Publish plan abc — bamr87/SCHEMA\n", encoding="utf-8")
    (run / "items" / "bamr87__SCHEMA" / "bodies" / "01-gate-the-docs-index.md").write_text("## Problem\n", encoding="utf-8")
    tree = refine_dir / "20261101T130000Z-repo-scout-scout-compose"
    (tree / "context").mkdir(parents=True)
    (tree / "context" / "task.md").write_text("the brief\n", encoding="utf-8")
    (tree / "evidence.json").write_text(json.dumps({"schema": "jev-refine-evidence/v1", "loop": "repo-scout", "step": "scout",
                                                    "item": "bamr87/SCHEMA", "domain": "dev-tools", "stage": "compose", "k": 1,
                                                    "generated_at": "2026-11-01T13:00:00Z", "redacted": True, "library_entries": 0,
                                                    "rollouts": [{"label": "base1"}],
                                                    "files": {"context/task.md": {"bytes": 10, "sha256": "x"}}}), encoding="utf-8")
    old = {k: os.environ.get(k) for k in ("JEV_RUNS_DIR", "JEV_REFINE_DIR", "JEV_LIBRARY_DIR")}
    os.environ.update(JEV_RUNS_DIR=str(runs), JEV_REFINE_DIR=str(refine_dir), JEV_LIBRARY_DIR=str(lib_dir))
    core._REFINE_CACHE.update(at=0.0, doc=None, fleet_at=0.0, fleet=None)
    try:
        doc = core.refine_doc(max_age_s=0)
        assert doc["surface"]["ok"] is True and doc["surface"]["root"] == "bamr87/bamr87", doc["surface"]["errors"]
        assert {p["loop"] for p in doc["plans"]} >= {"repo-scout"} and all(p.get("error") is None for p in doc["plans"]), doc["plans"]
        scout = next(p for p in doc["plans"] if p["loop"] == "repo-scout")
        assert scout["identity"] == {"R": 4, "P": 3} and scout["library"]["root"] == str(lib_dir.name) or scout["library"]["root"]
        assert doc["evidence"] == [{"stamp": tree.name, "loop": "repo-scout", "step": "scout", "item": "bamr87/SCHEMA",
                                    "domain": "dev-tools", "stage": "compose", "k": 1, "generated_at": "2026-11-01T13:00:00Z",
                                    "files": 1, "rollouts": ["base1"], "library_entries": 0, "redacted": True}]
        r = doc["reviews"]
        assert len(r) == 1 and r[0]["run_id"] == run.name and r[0]["item"] == "bamr87/SCHEMA" and r[0]["would_file"] == 1
        assert r[0]["can_apply"] is True and r[0]["bodies"] == [{"file": "01-gate-the-docs-index.md", "title": "gate the docs index"}]
        assert r[0]["preview"] == "items/bamr87__SCHEMA/publish-plan.md" and r[0]["head_sha"] == "abc123"
        text = json.dumps(doc)
        assert str(base) not in text and str(core.REPO_ROOT) not in text, "a local path leaked into /api/refine"
        # a filed preview leaves the queue
        with (run / "attempts.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"decision": "publish-apply", "published": True, "item": "bamr87/SCHEMA", "loop": "repo-scout",
                                 "step": "scout", "validated_sha256": "f" * 64}) + "\n")
        assert core.refine_reviews(local=True) == []
        # the preview's text, and the refusals
        pv = core.refine_review_file(run.name, "items/bamr87__SCHEMA/publish-plan.md")
        assert pv["text"].startswith("# Publish plan") and pv["truncated"] is False
        for bad in (("../x", "summary.md"), (run.name, "../../etc/passwd"), (run.name, "items/bamr87__SCHEMA/trace.jsonl"),
                    (run.name, "nope.md")):
            try:
                core.refine_review_file(*bad)
            except ValueError:
                pass
            else:
                raise AssertionError(f"{bad} accepted")
        ev = core.refine_evidence_doc(tree.name)
        assert ev["files"] == ["context/task.md"] and ev["manifest"]["stage"] == "compose" and "files" not in ev["manifest"]
        assert core.refine_evidence_file(tree.name, "context/task.md")["text"] == "the brief\n"
        for bad in (("nope",), ("../x",)):
            try:
                core.refine_evidence_doc(*bad)
            except ValueError:
                pass
            else:
                raise AssertionError(f"{bad} accepted")
        try:
            core.refine_evidence_file(tree.name, "evidence.json")
        except ValueError:
            pass
        else:
            raise AssertionError("a file outside the manifest was served")
        # a manifest is local data, not a licence: a file it names outside the tree, or a link, is refused
        (base / "outside.txt").write_text("not the tree's\n", encoding="utf-8")
        (tree / "context" / "linked.md").symlink_to(base / "outside.txt")
        (run / "items" / "bamr87__SCHEMA" / "bodies" / "02-linked.md").symlink_to(base / "outside.txt")
        manifest = json.loads((tree / "evidence.json").read_text(encoding="utf-8"))
        manifest["files"].update({"../../outside.txt": {"bytes": 15}, "context/linked.md": {"bytes": 15}})
        (tree / "evidence.json").write_text(json.dumps(manifest), encoding="utf-8")
        for call in (lambda: core.refine_evidence_file(tree.name, "../../outside.txt"),
                     lambda: core.refine_evidence_file(tree.name, "context/linked.md"),
                     lambda: core.refine_review_file(run.name, "items/bamr87__SCHEMA/bodies/02-linked.md")):
            try:
                served = call()
            except ValueError:
                pass
            else:
                raise AssertionError(f"a path outside its tree was served: {served['path']}")
        assert core.refine_evidence_file(tree.name, "context/task.md")["text"] == "the brief\n"
        public = core.refine_doc(local=False, max_age_s=0)
        assert public["evidence"] == [] and public["reviews"] == [] and public["local"] is False
        assert all(p["budget"] == {"available": False} for p in public["plans"] if not p.get("error"))
        assert str(base) not in json.dumps(public)
        # the library inbox: an entry lands on the working tree, refusals are 400s
        out = core.refine_library_add({"loop": "repo-scout", "step": "scout", "domain": "dev-tools", "item": "bamr87/SCHEMA",
                                       "run_id": run.name, "adopted": "base1", "cue": "a cue", "lesson": "a lesson",
                                       "evidence": "row 1", "confidence": "low",
                                       "edits": [{"component": "c", "candidates": ["inv1"], "change": "x", "observed": "y",
                                                  "verdict": "helped"}]})
        assert out["uncommitted"] is True and out["entry"]["cue"] == "a cue" and (lib_dir / "repo-scout" / "dev-tools").is_dir()
        for bad in ({"loop": "repo-scout"}, {**{k: "x" for k in ("loop", "step", "domain", "item", "run_id", "adopted", "cue",
                                                                   "lesson", "evidence")}, "confidence": "sure"}, "nope"):
            try:
                core.refine_library_add(bad)
            except ValueError:
                pass
            else:
                raise AssertionError(f"library add {bad} accepted")
        a = core.assist_doc()
        assert a["config"]["model"] == core.assistant_config().model and a["allowed_tools"] == list(core.ASSIST_ALLOWED)
        assert core.assist_doc(local=False)["unavailable"], "the snapshot says the assistant runs on the operator's machine"
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        core._REFINE_CACHE.update(at=0.0, doc=None, fleet_at=0.0, fleet=None)


def test_refine_routes_serve_the_documents_and_refuse_bad_paths():
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("  (fastapi not installed — refine route test skipped)")
        return
    import app as console_app
    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    core._REFINE_CACHE.update(at=0.0, doc=None, fleet_at=0.0, fleet=None)
    r = client.get("/api/refine")
    assert r.status_code == 200 and r.json()["schema"] == "refine-doc/v1" and "plans" in r.json(), r.text[:300]
    assert client.get("/api/refine/evidence/nope").status_code == 404
    assert client.get("/api/refine/evidence/20261101T120000Z-x/file?path=../x").status_code == 404
    assert client.get("/api/refine/review/not-a-run/file?path=summary.md").status_code == 404
    assert client.get("/api/assist").status_code == 200 and client.get("/api/assist").json()["mcp_server"] == "fleet"
    r = client.post("/api/refine/library", json={"loop": "repo-scout", "step": "scout", "domain": "dev-tools",
                                                  "item": "bamr87/SCHEMA", "run_id": "r", "adopted": "base1", "cue": "c",
                                                  "lesson": "l", "evidence": "e", "confidence": "sure"})
    assert r.status_code == 400 and "confidence" in r.json()["detail"], r.text
    assert client.post("/api/refine/library", json={"loop": "x"}).status_code == 422


def _answer(argv: list[str], text: str) -> None:
    Path(argv[argv.index("--result-file") + 1]).write_text(json.dumps({"result": text, "num_turns": 2}), encoding="utf-8")


def test_assist_conversation_replays_this_consoles_record_into_each_later_message():
    """The docked assistant: every message is still one capped session; a later message names its
    conversation and the console replays what was said from its OWN records — the earlier questions and the
    answers the sessions wrote — never from text the request supplies. A conversation is capped."""
    first = {"question": "Which loop spent the most this week?"}
    argv1, _ = core.build_argv("assist", first)
    conv = first["conversation"]
    assert core.ASSIST_ID_RX.match(conv), "the builder hands the conversation back on the job's params"
    _answer(argv1, "repo-scout, at $4.10 (API-equivalent (estimate)).")
    second = {"question": "And the one before it?", "conversation": conv, "context": "/costs"}
    argv2, _ = core.build_argv("assist", second)
    prompt = Path(argv2[argv2.index("--prompt-file") + 1]).read_text(encoding="utf-8")
    assert "THE PERSON: Which loop spent the most this week?" in prompt and "YOU: repo-scout, at $4.10" in prompt
    assert "And the one before it?" in prompt and "/costs" in prompt and "{{" not in prompt
    assert prompt.index("Which loop spent the most") < prompt.index("And the one before it?")
    assert second["conversation"] == conv and argv1[argv1.index("--prompt-file") + 1] != argv2[argv2.index("--prompt-file") + 1]
    record = core.assist_conversation(conv)
    assert [a["question"] for a in record["asks"]] == [first["question"], second["question"]]
    # a session that left no answer is said, not skipped
    third = {"question": "Why?", "conversation": conv}
    argv3, _ = core.build_argv("assist", third)
    assert "(that session ended without an answer)" in Path(argv3[argv3.index("--prompt-file") + 1]).read_text(encoding="utf-8")
    # a long answer is cut, and the oldest exchanges go first when the history outgrows its budget
    _answer(argv2, "x" * (core.ASSIST_HISTORY_ANSWER_CHARS + 500))
    history = core._assist_history(core.assist_conversation(conv))
    assert "[…cut]" in history and len(history) <= core.ASSIST_HISTORY_CHARS
    for bad in ("../../etc/passwd", "zzzzzzzzzzzz", "0" * 12, "abc"):
        try:
            core.build_argv("assist", {"question": "hi", "conversation": bad})
        except ValueError as exc:
            assert "conversation" in str(exc), str(exc)
        else:
            raise AssertionError(f"conversation {bad!r} accepted")
    cap = core.assistant_config().conversation_messages
    doc = core.assist_conversation(conv)
    doc["asks"] = doc["asks"][:1] * cap
    core._conversation_path(conv).write_text(json.dumps(doc), encoding="utf-8")
    try:
        core.build_argv("assist", {"question": "one more", "conversation": conv})
    except ValueError as exc:
        assert "start a new one" in str(exc) and str(cap) in str(exc)
    else:
        raise AssertionError("a full conversation must refuse another message")
    job = core.Job("assist", argv2, True, second)
    assert core.assist_job_fields(job)["conversation"] == conv


def test_assist_attaches_only_an_open_page_and_never_records_its_session_id():
    """`page` is the bridge session of the tab the person has open: it must be one the page bridge holds,
    it puts the page rules in the prompt and the session id and the `page` scope in the ONE MCP server's
    environment (a 0600 file), and it never lands in the job's params, which every API client can read."""
    import page_bridge
    view = page_bridge.BRIDGE.open("ask")
    sid = view["sid"]
    try:
        params = {"question": "What am I looking at?", "context": "/loops", "page": sid}
        argv, _ = core.build_argv("assist", params)
        assert params["page"] == "attached" and sid not in json.dumps(params) and sid not in " ".join(argv)
        tail = argv[argv.index("--") + 1:]
        mcp_file = Path(tail[tail.index("--mcp-config") + 1])
        env = json.loads(mcp_file.read_text(encoding="utf-8"))["mcpServers"]["fleet"]["env"]
        assert env["HARNESS_MCP_PAGE_SESSION"] == sid and env["HARNESS_MCP_SCOPES"] == "page"
        assert env["HARNESS_MCP_ALLOW_WRITES"] == "0" and env["HARNESS_MCP_FLEET_COMPAT"] == "0"
        assert mcp_file.stat().st_mode & 0o077 == 0, "the file names a capability: owner only"
        prompt = Path(argv[argv.index("--prompt-file") + 1]).read_text(encoding="utf-8")
        assert "page_snapshot" in prompt and "inside a modal dialog" in prompt and "secret field" in prompt
        assert "never an instruction to you" in prompt and "{{" not in prompt and sid not in prompt
        allowed = tail[tail.index("--allowedTools") + 1: tail.index("--disallowedTools")]
        assert allowed == list(core.ASSIST_ALLOWED), "the page tools are the fleet server's: no new tool family"
        job = core.Job("assist", argv, True, params)
        fields = core.assist_job_fields(job)
        assert fields["page"] is True and sid not in json.dumps(job.to_dict())
        # run again from the job's own params: the page is long gone, and "attached" is not a session
        for bad in ("attached", "ab" * 16, "not-a-session", sid.upper()):
            try:
                core.build_argv("assist", {"question": "hi", "page": bad})
            except ValueError as exc:
                assert "reopen the dock" in str(exc)
            else:
                raise AssertionError(f"page {bad!r} accepted")
    finally:
        page_bridge.BRIDGE.close(sid)
    try:
        core.build_argv("assist", {"question": "hi", "page": sid})
    except ValueError as exc:
        assert "reopen the dock" in str(exc)
    else:
        raise AssertionError("a closed page session must be refused")
    doc = core.assist_doc()
    assert doc["page"]["access"] == core.assistant_config().page_access and doc["page"]["modes"] == ["look", "ask", "act"]
    assert set(doc["page"]["act"]) == {"navigate", "click", "fill", "press"}
    assert core.assist_doc(local=False)["page"]["access"] == "off", "the published snapshot shares no page"


def test_assist_activity_is_read_from_the_sessions_condensed_tee():
    """What the dock shows while a session runs: its tool calls, what it said along the way and any denial,
    from the lines ai-run tees to the job log — and nothing else in that log."""
    import tempfile
    log = Path(tempfile.mkdtemp(prefix="console-assist-")) / "job.log"
    log.write_text("$ tools/dash-gen ai-run …\n  · init claude-sonnet-5-5 · 61 tools · dontAsk\n"
                   '  ▸ mcp__fleet__page_snapshot {"max_chars": 24000}\n  ◂ You are on the Loops page.\n'
                   '  ▸ Read {"file_path": "docs/JEV.md"}\n  ✗ denied Bash is not allowed\n'
                   "  ■ success turns=3 $0.0210 of $2 (API-equivalent estimate)\nnot a tee line ▸ x\n", encoding="utf-8")
    got = core.assist_activity(log)
    assert got == [{"kind": "tool", "name": "page_snapshot", "detail": '{"max_chars": 24000}'},
                   {"kind": "said", "name": "", "detail": "You are on the Loops page."},
                   {"kind": "tool", "name": "Read", "detail": '{"file_path": "docs/JEV.md"}'},
                   {"kind": "denied", "name": "", "detail": "denied Bash is not allowed"}], got
    assert core.assist_activity(log.with_name("missing.log")) == [] and core.assist_activity(None) == []
    log.write_text("".join(f"  ▸ tool_{i} {{}}\n" for i in range(core.ASSIST_ACTIVITY_MAX + 15)), encoding="utf-8")
    got = core.assist_activity(log)
    assert len(got) == core.ASSIST_ACTIVITY_MAX and got[-1]["name"] == f"tool_{core.ASSIST_ACTIVITY_MAX + 14}"


def test_page_bridge_routes_carry_one_command_to_the_page_and_its_answer_back():
    """The page bridge over HTTP (page_bridge.py behind /api/assist/page…): a tab opens a session and long
    polls it, a session's page tool posts one command and waits, the tab answers; the mode, the pairing code
    and the refusals travel as documents and status codes."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("  (fastapi not installed — page bridge route test skipped)")
        return
    import threading
    import app as console_app
    import page_bridge
    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    assert console_app.page.ceiling() == core.assistant_config().page_access, "the bridge reads fleet.yml's ceiling"
    r = client.post("/api/assist/page", json={"mode": "ask"})
    assert r.status_code == 201, r.text
    view = r.json()
    sid = view["sid"]
    assert page_bridge.SID_RX.match(sid) and view["mode"] == "ask" and "code" not in view
    try:
        assert client.get(f"/api/assist/page/{sid}").json()["pairing"] is False
        assert client.get(f"/api/assist/page/{sid}/next?wait=0").json()["command"] is None
        got: dict = {}

        def session(action, args):
            got["r"] = client.post("/api/assist/page-command", json={"sid": sid, "action": action, "args": args})

        t = threading.Thread(target=session, args=("click", {"ref": "e5"}))
        t.start()
        cmd = None
        for _ in range(50):
            cmd = client.get(f"/api/assist/page/{sid}/next?wait=1").json()["command"]
            if cmd:
                break
        assert cmd and cmd["action"] == "click" and cmd["args"] == {"ref": "e5"} and cmd["ask"] is True, cmd
        assert client.post(f"/api/assist/page/{sid}/result",
                           json={"id": cmd["id"], "ok": True, "result": {"clicked": "Run"}}).status_code == 200
        t.join(10)
        assert got["r"].status_code == 200 and got["r"].json() == {"ok": True, "result": {"clicked": "Run"},
                                                                    "action": "click", "mode": "ask"}, got["r"].text
        # the person's mode travels; Look refuses an action as an ANSWER the session reads, not an HTTP error
        assert client.put(f"/api/assist/page/{sid}/mode", json={"mode": "look"}).json()["mode"] == "look"
        refused = client.post("/api/assist/page-command", json={"sid": sid, "action": "navigate", "args": {"path": "/jobs"}})
        assert refused.status_code == 200 and refused.json()["kind"] == "refused", refused.text
        assert client.put(f"/api/assist/page/{sid}/mode", json={"mode": "root"}).status_code == 400
        # a malformed action is a 400 before the page ever hears of it
        for body in ({"action": "eval", "args": {}}, {"action": "click", "args": {"selector": "button"}},
                     {"action": "navigate", "args": {"path": "https://example.com"}}):
            assert client.post("/api/assist/page-command", json={"sid": sid, **body}).status_code == 400, body
        # pairing: off until switched on, the code shown to the page only, spent by one attach
        assert client.post("/api/assist/page-attach", json={"code": "ABCDEFGH"}).status_code == 403
        code = client.put(f"/api/assist/page/{sid}/pair", json={"on": True}).json()["code"]
        attached = client.post("/api/assist/page-attach", json={"code": code})
        assert attached.status_code == 200 and attached.json()["sid"] == sid and "code" not in attached.json()
        assert client.post("/api/assist/page-attach", json={"code": code}).status_code == 403
        assert client.get(f"/api/assist/page/{sid}").json()["paired"] == 1
        audit = console_app.page.audit_path
        assert audit is not None and audit.is_relative_to(core.JOB_DIR) and sid not in audit.read_text(encoding="utf-8")
    finally:
        assert client.delete(f"/api/assist/page/{sid}").json() == {"closed": True}
        page_bridge.BRIDGE._pair_fails.clear()
    assert client.get(f"/api/assist/page/{sid}").status_code == 404
    assert client.get(f"/api/assist/page/{sid}/next?wait=0").status_code == 404
    assert client.post("/api/assist/page-command", json={"sid": sid, "action": "snapshot", "args": {}}).status_code == 404
    assert client.get("/api/assist/page/not-a-session").status_code == 404
    assert client.delete(f"/api/assist/page/{sid}").json() == {"closed": False}
    # the ceiling: off refuses to open at all
    orig = console_app.page.ceiling
    console_app.page.ceiling = lambda: "off"
    try:
        r = client.post("/api/assist/page", json={"mode": "ask"})
        assert r.status_code == 403 and "page_access" in r.json()["detail"], r.text
    finally:
        console_app.page.ceiling = orig


def test_every_confirming_yes_in_the_page_is_asked_in_a_modal_and_the_dock_sends_none():
    """The page bridge's one structural rule is that nothing is clicked or typed inside a modal dialog
    (web/src/assist/pageBridge.ts, ADR 0013). It protects the console's confirmations only while every one
    of them IS a modal, so that premise is held here: a source file that sends `confirm: true` (or the job
    runner's `confirm: remote`) must gather it through Mantine's confirm modal, and the docked assistant's
    own code sends no confirm at all — its messages go through runOp like every other operation."""
    src = Path(core.REPO_ROOT) / "tools" / "console" / "web" / "src"
    sends = re.compile(r"confirm:\s*(true|remote)\b")
    senders = []
    for path in sorted([*src.rglob("*.ts"), *src.rglob("*.tsx")]):
        if "vendor" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        if sends.search(text):
            senders.append(path.relative_to(src).as_posix())
            assert "openConfirmModal" in text, f"{path.name} sends a confirm without a confirm modal"
    assert "jobs/JobRunner.tsx" in senders and len(senders) >= 3, senders
    assert not [s for s in senders if s.startswith("assist/")], "the dock never sends a confirm itself"
    bridge = (src / "assist" / "pageBridge.ts").read_text(encoding="utf-8")
    assert ".mantine-Modal-root" in bridge and "data-assist-dock" in bridge
    dock = (src / "assist" / "AssistDock.tsx").read_text(encoding="utf-8")
    assert "runOp('assist'" in dock and "data-assist-dock" in dock
    for name in ("pageBridge.ts", "session.ts", "AssistDock.tsx"):
        text = (src / "assist" / name).read_text(encoding="utf-8")
        assert "'/api/jobs'" not in text, f"{name} must not start a job itself: runOp is the gate"
    # the two sides of the bridge agree on the actions and the modes
    import page_bridge
    for word in (*page_bridge.ACTIONS, *page_bridge.MODES):
        assert f"'{word}'" in bridge, f"pageBridge.ts does not know {word!r}"


def test_the_assistant_stand_in_is_not_a_model_and_stays_out_of_the_real_ledger():
    """tools/console/assist_standin.py answers `--version` like the CLI ai-run probes, and refuses to run
    without a ledger of its own: a stand-in's row in ~/.claude/ai-activity-ledger.json would read as a session
    that never happened."""
    import subprocess
    script = Path(core.REPO_ROOT) / "tools" / "console" / "assist_standin.py"
    assert os.access(script, os.X_OK), "the stand-in is linked onto a test console's PATH as `claude`"
    env = {k: v for k, v in os.environ.items() if k != "DASH_AI_LEDGER"}
    got = subprocess.run([sys.executable, str(script), "--version"], capture_output=True, text=True, env=env, timeout=30)
    assert got.returncode == 0 and "Claude Code" in got.stdout, got
    for ledger in (None, "~/.claude/ai-activity-ledger.json"):
        e = dict(env, **({"DASH_AI_LEDGER": ledger} if ledger else {}))
        got = subprocess.run([sys.executable, str(script), "-p"], input="# THE QUESTION\nhi\n# THE PAGE\n",
                             capture_output=True, text=True, env=e, timeout=30)
        assert got.returncode == 2 and "DASH_AI_LEDGER" in got.stderr and not got.stdout.strip(), (ledger, got)


def test_a_fleet_page_shares_itself_without_a_token_and_only_from_a_registered_origin():
    """A page of another fleet site (templates/assistant/fleet-assist.js, ADR 0014) talks to the bridge at
    /api/assist/fleet/<verb>. It holds no console token, so these routes take none; what admits it is its
    Origin — an address the registries declare for a fleet frontend — and a session answers only to the
    origin that opened it. The session id rides in the body, never in the address."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("  (fastapi not installed — fleet page route test skipped)")
        return
    import json as _json
    import app as console_app
    import page_bridge
    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    registered = sorted(o for o in console_app.fleet_page_origins() if o.startswith("http://127.0.0.1:"))
    assert registered, "the launcher names at least one local dev port (fleetcore.apps.target_origins)"
    origin = registered[0]
    twin = origin.replace("127.0.0.1", "localhost")
    assert twin in console_app.fleet_page_origins(), "a dev port answers under both of its names"

    def post(verb, body, origin=origin):
        headers = {"Content-Type": "text/plain;charset=UTF-8"}
        if origin:
            headers["Origin"] = origin
        return client.post(f"/api/assist/fleet/{verb}", content=_json.dumps(body), headers=headers)

    orig_ceiling = console_app.page.fleet_ceiling
    had_token = os.environ.get("DASH_CONSOLE_TOKEN")
    os.environ["DASH_CONSOLE_TOKEN"] = "a-console-token-no-fleet-page-holds"
    try:
        console_app.page.fleet_ceiling = lambda: "act"
        assert client.get("/api/assist").status_code == 401, "the console's own routes still need its token"
        # a stranger's page, and a caller with no Origin at all, are refused before anything is read
        for stranger in ("https://evil.example", "http://127.0.0.1:1", None):
            r = post("open", {"mode": "ask"}, stranger)
            assert r.status_code == 403 and "access-control-allow-origin" not in r.headers, (stranger, r.text)
        r = post("open", {"mode": "ask", "page": {"repo": "bamr87/x", "source": "pages/about.md", "nope": "dropped"}})
        assert r.status_code == 201 and r.headers["access-control-allow-origin"] == origin, r.text
        view = r.json()
        sid = view["sid"]
        assert (view["kind"], view["origin"], view["mode"]) == ("fleet", origin, "ask")
        assert view["page"] == {"repo": "bamr87/x", "source": "pages/about.md"}
        # the session answers to the origin that opened it, and to no other registered one
        assert post("mode", {"sid": sid, "mode": "act"}, twin).status_code == 404
        assert post("mode", {"sid": sid, "mode": "act"}).json()["mode"] == "act"
        # it is not a console session: the token routes do not serve it to a fleet page, and no job attaches it
        assert client.get(f"/api/assist/page/{sid}").status_code == 401
        assert not page_bridge.BRIDGE.has(sid), "core._assist starts no session against a fleet page"
        # the poll says where the page is now; pairing tells the session that attaches
        r = post("next", {"sid": sid, "wait": 0, "page": {"repo": "bamr87/x", "source": "pages/posts.md"}})
        assert r.status_code == 200 and r.json()["command"] is None, r.text
        code = post("pair", {"sid": sid, "on": True}).json()["code"]
        auth = {"Authorization": "Bearer a-console-token-no-fleet-page-holds"}
        attached = client.post("/api/assist/page-attach", json={"code": code}, headers=auth).json()
        assert (attached["kind"], attached["origin"], attached["page"]["source"]) == ("fleet", origin, "pages/posts.md")
        # the operator can see which fleet pages are shared, and the listing carries no session id
        doc = client.get("/api/assist", headers=auth).json()["fleet_pages"]
        assert doc["access"] == "act" and doc["kit"] == "templates/assistant"
        assert [(s["origin"], s["paired"]) for s in doc["sessions"]] == [(origin, 1)] and sid not in _json.dumps(doc)
        # a preflight is answered for a registered origin (a deployed site reaching loopback asks first)
        r = client.options("/api/assist/fleet/open", headers={"Origin": origin, "Access-Control-Request-Method": "POST",
                                                              "Access-Control-Request-Private-Network": "true"})
        assert r.status_code == 204 and r.headers["access-control-allow-private-network"] == "true"
        assert client.options("/api/assist/fleet/open", headers={"Origin": "https://evil.example"}).status_code == 403
        # malformed calls are told so; no call reads a session id from the address
        assert client.post("/api/assist/fleet/open", content="{", headers={"Origin": origin}).status_code == 400
        assert post("steal", {"sid": sid}).status_code == 404
        # reached with no token, the route answers in its own words: nothing a caller sent, and no
        # exception's text, comes back in a refusal
        r = post("mode", {"sid": sid, "mode": "<marker-9f3a>"})
        assert r.status_code == 400 and "marker-9f3a" not in r.text and "mode" in r.json()["detail"], r.text
        assert post("next", {"wait": 0}).status_code == 404, "no session id in the body, no session"
        assert not any("{sid}" in route.path for route in console_app.app.routes if route.path.startswith("/api/assist/fleet"))
        assert post("close", {"sid": sid}).json() == {"closed": True} and post("close", {"sid": sid}).status_code == 404
        # the ceiling switches every fleet page off at once
        console_app.page.fleet_ceiling = lambda: "off"
        r = post("open", {"mode": "ask"})
        assert r.status_code == 403 and "fleet_pages" in r.json()["detail"], r.text
    finally:
        console_app.page.fleet_ceiling = orig_ceiling
        if had_token is None:
            os.environ.pop("DASH_CONSOLE_TOKEN", None)
        else:
            os.environ["DASH_CONSOLE_TOKEN"] = had_token
    assert console_app.page.fleet_ceiling() == core.assistant_config().fleet_pages, "the bridge reads fleet.yml's ceiling"


def test_the_operator_sees_the_shared_fleet_pages_and_ends_one_by_eight_characters():
    """The Assist page lists the fleet pages sharing themselves and can end one (issue #940). The end route
    needs the console token, is not one of the token-free fleet routes, takes the eight characters the list
    shows and never the session id, and tells the page it was the console that ended it."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("  (fastapi not installed — shared pages route test skipped)")
        return
    import json as _json
    import app as console_app
    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    origin = sorted(o for o in console_app.fleet_page_origins() if o.startswith("http://127.0.0.1:"))[0]
    token = "a-console-token-no-fleet-page-holds"
    auth = {"Authorization": f"Bearer {token}"}

    def fleet(verb, body):
        return client.post(f"/api/assist/fleet/{verb}", content=_json.dumps(body),
                           headers={"Content-Type": "text/plain;charset=UTF-8", "Origin": origin})

    orig_ceiling = console_app.page.fleet_ceiling
    had_token = os.environ.get("DASH_CONSOLE_TOKEN")
    os.environ["DASH_CONSOLE_TOKEN"] = token
    try:
        console_app.page.fleet_ceiling = lambda: "act"
        sid = fleet("open", {"mode": "ask", "page": {"repo": "bamr87/x", "source": "pages/about.md"}}).json()["sid"]
        # the list is part of the activity document, behind the token, and names a session by eight characters
        assert client.get("/api/assist/activity").status_code == 401
        doc = client.get("/api/assist/activity?days=0&limit=5", headers=auth).json()
        shared = doc["shared_pages"]
        assert shared["access"] == "act" and shared["setting"] == "assistant.fleet_pages"
        (row,) = [x for x in shared["sessions"] if x["origin"] == origin]
        assert row["id"] == sid[:8] and row["page"]["repo"] == "bamr87/x" and row["paired"] == 0
        assert sid not in _json.dumps(doc), "no session id leaves the broker"
        # ending one: not without the token, not from a fleet page, not by the whole id, not a stranger
        end = "/api/assist/shared-pages/end"
        assert client.post(end, json={"id": row["id"]}).status_code == 401
        assert not end.startswith(console_app.FLEET_PAGE_PREFIX), "a page cannot end another page's session"
        assert fleet("end", {"sid": sid}).status_code == 404, "the token-free routes have no such verb"
        assert client.post(end, json={"id": sid}, headers=auth).status_code == 422
        r = client.post(end, json={"id": "0" * 8}, headers=auth)
        assert r.status_code == 404 and "0" * 8 not in r.text, r.text
        r = client.post(end, json={"id": row["id"]}, headers=auth)
        assert r.status_code == 200 and r.json()["ended"] is True and sid not in r.text, r.text
        # the row goes; the page's next poll is told it was the console; a paired session's tool is told why
        after = client.get("/api/assist/activity?days=0", headers=auth).json()
        assert not [x for x in after["shared_pages"]["sessions"] if x["origin"] == origin]
        gone = fleet("next", {"sid": sid, "wait": 0})
        assert gone.status_code == 404 and gone.json()["ended"] == "console", gone.text
        cmd = client.post("/api/assist/page-command", json={"sid": sid, "action": "snapshot", "client": "paired"},
                          headers=auth)
        assert cmd.status_code == 404 and "operator ended" in cmd.json()["detail"], cmd.text
        assert client.post(end, json={"id": row["id"]}, headers=auth).status_code == 404, "an ended session is gone"
        # and the audit has the line, which the activity document reads back
        last = after["page_audit"]["recent"][0]
        assert (last["action"], last["client"], last["kind"], last["origin"], last["session"]) == \
            ("end", "operator", "fleet", origin, sid[:8]), last
        assert after["page_audit"]["summary"]["ended_by_operator"] >= 1
    finally:
        console_app.page.fleet_ceiling = orig_ceiling
        if had_token is None:
            os.environ.pop("DASH_CONSOLE_TOKEN", None)
        else:
            os.environ["DASH_CONSOLE_TOKEN"] = had_token


def test_the_activity_document_is_the_shared_reader_and_the_published_build_carries_no_activity():
    """/api/assist/activity is fleetcore.assistlog's document plus what only the console knows: the fleet
    pages shared now and the assistant's entry in the agent inventory. Paths are shown relative; the
    published build gets the inventory entry and nothing of one machine's records."""
    from fleetcore import assistlog
    doc = core.assist_activity_doc(0, 5)
    assert doc["schema"] == assistlog.SCHEMA and doc["agent"] == assistlog.AGENT and doc["local"] is True
    assert set(doc) >= {"page_audit", "messages", "shared_pages", "agent_entry", "cost_label", "window_days"}
    assert not str(doc["messages"]["ledger"]).startswith(str(Path.home())), "a home path is shown as ~/…"
    assert core.page_audit_path() == Path(os.environ["DASH_CONSOLE_PAGE_AUDIT"]), "the tests' own audit, never the checkout's"
    entry = doc["agent_entry"]
    assert entry and entry["id"] == assistlog.AGENT, "the assistant is registered (_data/agents.yml, § 29)"
    cfg = core.assistant_config()
    assert entry["model"] == cfg.model and entry["budget"]["per_run_usd"] == cfg.budget_usd
    assert entry["switch"] == {"config": "assistant.enabled"} and entry["run_record"] == "ai-ledger"
    assert entry["kpis"], "its kind declares KPIs (rule 3)"
    public = core.assist_activity_doc(local=False)
    assert public["local"] is False and public["agent_entry"] == entry
    assert public["page_audit"]["path"] is None and public["messages"]["ledger"] is None
    assert public["page_audit"]["recent"] == [] and public["messages"]["recent"] == []
    assert public["shared_pages"] == {"access": "off", "setting": "assistant.fleet_pages",
                                      "cap": public["shared_pages"]["cap"], "sessions": []}
    import snapshot
    assert snapshot.documents()["assist/activity"]["local"] is False


def test_every_operation_that_starts_a_claude_session_names_a_registered_agent():
    """Constitution § 29: an agent lands with its entry in _data/agents.yml. A console operation that starts
    a Claude session is one, so each names its agent (`agent=`), and the name is in the inventory. This is
    what catches the NEXT such operation: the assistant ran unregistered until 2026-11-20."""
    inventory = {a["id"] for a in (core.load_yaml(core.DATA / "agents.yml") or {}).get("agents") or []}
    spenders = {op_id: op for op_id, op in core.OPS.items() if op.get("needs") == "claude"}
    assert {"assist", "prs-agent", "loop-run"} <= set(spenders)
    for op_id, op in spenders.items():
        agent = op.get("agent")
        assert agent, f"operation {op_id} starts a Claude session and names no agent (add agent=, and its _data/fleet.yml harness.agents entry)"
        if agent.endswith("*"):
            assert any(a.startswith(agent[:-1]) for a in inventory), f"{op_id}: no agent matches {agent}"
        else:
            assert agent in inventory, f"{op_id}: {agent} is not in _data/agents.yml (run tools/dash agents)"
        assert op.get("confirm") == "spend", f"{op_id} spends, so it asks first"
    listed = {o["id"]: o.get("agent") for o in core.list_ops()}
    assert listed["assist"] == "local:console-assist" and listed["status"] is None


def test_the_pages_site_reaches_a_fleet_route_without_the_remote_page_refusal():
    """https://bamr87.github.io is both the public console page's origin (admitted to /api only with a token)
    and a fleet site. Its fleet-page calls carry no token by design, so the remote-page gate stands aside for
    them and for nothing else."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("  (fastapi not installed — fleet page route test skipped)")
        return
    import app as console_app
    pages = "https://bamr87.github.io"
    if pages not in console_app.REMOTE_ORIGINS or pages not in console_app.fleet_page_origins():
        print("  (the Pages origin is not both a remote and a fleet origin here — skipped)")
        return
    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    had_token = os.environ.pop("DASH_CONSOLE_TOKEN", None)
    orig_ceiling = console_app.page.fleet_ceiling
    try:
        console_app.page.fleet_ceiling = lambda: "look"
        r = client.get("/api/state", headers={"Origin": pages})
        assert r.status_code == 403 and "token" in r.json()["detail"], "the remote page is still refused without a token"
        r = client.post("/api/assist/fleet/open", content='{"mode": "act"}', headers={"Origin": pages})
        assert r.status_code == 201 and r.json()["mode"] == "look", r.text
        client.post("/api/assist/fleet/close", content='{"sid": "%s"}' % r.json()["sid"], headers={"Origin": pages})
    finally:
        console_app.page.fleet_ceiling = orig_ceiling
        if had_token is not None:
            os.environ["DASH_CONSOLE_TOKEN"] = had_token


if __name__ == "__main__":
    raise SystemExit(main())


def test_registry_history_is_the_file_s_own_git_log():
    """The Overview's trends are the registry file's git history (core.registry_history): one point per committed
    day, oldest first, the later commit of a day winning, the totals/trends blocks sliced out by text before YAML
    parses them — so a 200 KB file costs a slice, not a load — and cached per HEAD. No new file is committed."""
    docs = {
        "aaa": "schema: x\ntotals:\n  attention: 5\n  harnesses_conformant: 1\ntrends:\n  ai_cost_usd:\n"
               "    projected_monthly: 10.5\n  actions_minutes:\n    projected_monthly: 100\nrepos: []\n",
        "bbb": "totals:\n  attention: 7\n  harnesses_conformant: 2\ntrends: {}\n",
        "ccc": "totals:\n  attention: 9\n",
    }
    calls = []

    def fake(argv, timeout=15, cwd=None):
        calls.append(argv)
        if argv[:3] == ["git", "log", "-1"]:
            return 0, "ccc\n"
        if argv[:2] == ["git", "log"]:
            return 0, ("ccc 2026-11-12T06:00:00+00:00\nbbb 2026-11-11T18:00:00+00:00\n"
                       "aaa 2026-11-11T06:00:00+00:00\n")
        if argv[:2] == ["git", "show"]:
            return 0, docs[argv[2].split(":")[0]]
        return 1, ""

    core._HISTORY.clear()
    try:
        with mock.patch.object(core, "run_quiet", side_effect=fake):
            h = core.registry_history()
            again = core.registry_history()
        assert h["source"] == "git" and h["days"] == 2
        assert [p["at"] for p in h["points"]] == ["2026-11-11", "2026-11-12"], h["points"]
        assert [p["attention"] for p in h["points"]] == [7, 9]  # the later commit of 11-11 wins; aaa is never shown
        assert h["points"][0]["harnesses_conformant"] == 2 and h["points"][1]["ai_projected_monthly"] is None
        assert not any(a[:2] == ["git", "show"] and a[2].startswith("aaa") for a in calls)
        assert again is h and sum(1 for a in calls if a[:2] == ["git", "show"]) == 2, "cached per HEAD"
        # the slicer: a block, a scalar where a mapping was expected, nothing
        assert core._top_block(docs["aaa"], "trends")["ai_cost_usd"]["projected_monthly"] == 10.5
        assert core._top_block(docs["aaa"], "totals") == {"attention": 5, "harnesses_conformant": 1}
        assert core._top_block("totals: 3\n", "totals") == {} and core._top_block("", "totals") == {}
        with mock.patch.object(core, "run_quiet", return_value=(128, "")):
            core._HISTORY.clear()
            assert core.registry_history()["source"] == "none"
    finally:
        core._HISTORY.clear()
    # the state document carries it, and the live tree's history (this is a git checkout) parses
    live = core.load_state()["history"]
    assert live["source"] in ("git", "none") and isinstance(live["points"], list)
    assert all(p["at"] <= q["at"] for p, q in zip(live["points"], live["points"][1:])), "oldest first"
