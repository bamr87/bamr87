#!/usr/bin/env python3
"""
assist_local — the console's LangChain agent: a question answered on the node's pinned local model (ADR 0024).

The `assist-local` operation (core.py OPS) runs this file as a job. It is the docked assistant's $0 sibling for a
console with no `claude` CLI (the console container has none): a LangGraph ReAct agent on the model
`_data/fleet.yml` `ai_models.local` pins, served by the node's Ollama, with the fleet MCP layer's read tools,
served by the same MCP layer every Claude session uses and bridged to LangChain tools here, narrowed to
`langchain.tools`. (Not langchain-mcp-adapters: it caps `mcp<2`, and the hub's layer is built on mcp 2's
MCPServer — the two cannot share a venv. The bridge is the adapter's one job, ~20 lines; ADR 0024.) It reads; it never writes, runs a job, or reaches the network beyond the node.

What holds it, all from `_data/fleet.yml` `langchain:` and the fleet-langchain kit (templates/langchain):
  the switch       `langchain.enabled` (off until its eval set passes on the pinned model, § 30.3)
  the pin          the served digest is checked against `ai_models.local` before the first call (§ 30.3);
                   the server must be on the node: loopback or the node's container network (§ 30.1)
  the caps         `max_turns` (model calls), `timeout_s` (wall clock, enforced here: the job runner only
                   marks a job stalled), `max_tokens` (per answer), `tool_output_chars` (per tool result)
  no secret        the MCP server is started with a minimal environment: the console's URL and token, never a
                   model credential; the model sees only the prompt and the tools' read results
  the record       one row in the AI ledger per message (source `console assist-local`, cost_source `local`,
                   $0 metered, § 30.4), and the same result/outcome files the `assist` op writes, so the
                   console renders both alike (core_refine.assist_job_fields)

    python3 tools/console/assist_local.py --request-file R --result-file A --outcome-file O
    tools/dash ops run assist-local question="what waits on Amr?"     # through the console
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import importlib.util
import json
import os
import re
import socket
import sys
import time
import uuid
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FLEET = ROOT / "_data" / "fleet.yml"
PROMPT = HERE / "assist_local.prompt.txt"
AGENT = "local:console-assist-local"
SOURCE = "console assist-local"
QUESTION_MAX = 4000
CONTEXT_MAX = 300
HISTORY_TURNS = 6          # earlier exchanges a conversation replays into the next question
HISTORY_CHARS = 1500       # each side of each replayed exchange, cut
CONVERSATION_RX = re.compile(r"^[0-9a-f]{8,32}$")
NEEDS = ("fleet_langchain", "langchain", "langchain_ollama", "langgraph", "mcp")
DEFAULTS = {"enabled": False, "local_model": None, "max_turns": 6, "max_tokens": 2048, "timeout_s": 240,
            "tool_output_chars": 6000, "tools": [], "approve_tools": []}
#: the full tool result a server run keeps as the call's artifact and shows in the page's artifact panel
ARTIFACT_CHARS = 20000
DESC = ("A LangGraph agent on the node's pinned local model (Ollama, $0 metered) with the fleet MCP layer's "
        "read tools, narrowed to _data/fleet.yml langchain.tools: it answers from the fleet's own data and "
        "names the tool each fact came from. Capped by langchain.max_turns and timeout_s; recorded in the AI "
        "ledger (source `console assist-local`, cost_source local). No write tool, no job, no network beyond "
        "the node. Off until its eval set passes on the pinned model (§ 30.3; langchain.enabled).")
#: the variables the MCP server is started with: the console it reads and how it reads it, nothing else
MCP_ENV_PASS = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "DASH_CONSOLE_URL", "DASH_CONSOLE_TOKEN",
                "DASH_CONSOLE_HOST_HEADER")   # a sidecar reaching http://console:4001 names the loopback host the
#                                               console's DNS-rebinding guard admits (the mcp service does the same)


# ----------------------------------------------------------------------------- config (PyYAML only)

def config(doc: dict | None = None) -> dict:
    """`_data/fleet.yml` `langchain:` over the defaults, with `ai_models` beside it. ValueError names a bad key."""
    doc = yaml.safe_load(FLEET.read_text(encoding="utf-8")) if doc is None else doc
    block = doc.get("langchain") or {}
    unknown = sorted(set(block) - set(DEFAULTS))
    if unknown:
        raise ValueError(f"unknown key(s) {', '.join(unknown)} in langchain: (allowed: {', '.join(DEFAULTS)})")
    cfg = {**DEFAULTS, **block}
    ai_models = doc.get("ai_models") or {}
    local = ((ai_models.get("allowed") or {}).get("local")) or []
    if cfg["local_model"] not in local:
        raise ValueError(f"langchain.local_model {cfg['local_model']!r} is not in ai_models.allowed.local")
    for key in ("max_turns", "max_tokens", "timeout_s", "tool_output_chars"):
        if not isinstance(cfg[key], int) or isinstance(cfg[key], bool) or cfg[key] < 1:
            raise ValueError(f"langchain.{key} must be a positive whole number")
    if not isinstance(cfg["tools"], list) or not cfg["tools"] or not all(isinstance(t, str) for t in cfg["tools"]):
        raise ValueError("langchain.tools must list the MCP tools the agent may call")
    gated = cfg["approve_tools"]
    if not isinstance(gated, list) or not all(isinstance(t, str) for t in gated) or set(gated) - set(cfg["tools"]):
        raise ValueError("langchain.approve_tools must list tools from langchain.tools (the calls that wait for a "
                         "person's decision on the LangGraph server)")
    cfg["ai_models"] = ai_models
    return cfg


CONFIG_WRONG = "_data/fleet.yml langchain: cannot be used as written; the console's log says which key or line"


def _config_wrong(exc: Exception) -> str:
    """What a response says when config() refuses: a fixed sentence. The exception's text goes to the log."""
    sys.stderr.write(f"[console] _data/fleet.yml langchain: {exc}\n")
    return CONFIG_WRONG


_CHECK: dict = {"at": 0.0, "reason": None}


def unavailable(now: float | None = None) -> str | None:
    """Why the operation cannot run in this process, or None. Cached for a minute: the console asks on every
    /api/ops, and the pin check is an HTTP round trip to Ollama."""
    now = time.time() if now is None else now
    if now - _CHECK["at"] < 60:
        return _CHECK["reason"]
    reason = None
    try:
        cfg = config()
    except (OSError, ValueError, yaml.YAMLError) as exc:
        reason = _config_wrong(exc)
    else:
        missing = [m for m in NEEDS if importlib.util.find_spec(m) is None]
        if not cfg["enabled"]:
            reason = ("off: _data/fleet.yml langchain.enabled is false — it is turned on, by a gated change, once "
                      "its eval set passes on the pinned local model (constitution § 30.3)")
        elif missing:
            reason = (f"not installed in this console's Python: {', '.join(missing)} "
                      "(tools/console/requirements.txt installs fleet-langchain[agent])")
        else:
            from fleet_langchain import contract
            s = contract.settings(ai_models=cfg["ai_models"], chain="local", local_model=cfg["local_model"])
            ok, why = contract.local_status(contract.local_model(s.local_model, s.models), s.ollama_url)
            reason = None if ok else f"the local model cannot serve: {why}"
    _CHECK.update(at=now, reason=reason)
    return reason


def argv(params: dict, job_dir: Path) -> list[str]:
    """The job's command: this file with a request file the console wrote, and the result and outcome files
    `core_refine.assist_job_fields` reads, so the console renders the answer as it renders `assist`'s."""
    question = str(params.get("question") or "").strip()
    if not question:
        raise ValueError("question is required")
    if not config()["enabled"]:
        raise ValueError("the local assistant is off: _data/fleet.yml langchain.enabled is false")
    if len(question) > QUESTION_MAX or "\0" in question:
        raise ValueError(f"question must be at most {QUESTION_MAX} characters, with no NUL")
    context = " ".join(str(params.get("context") or "").split())[:CONTEXT_MAX] or "the console, no page named"
    conversation = str(params.get("conversation") or "").strip()
    if conversation and not CONVERSATION_RX.match(conversation):
        raise ValueError("conversation must be 8-32 lowercase hex characters")
    rid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    folder = Path(job_dir) / "assist-local"
    folder.mkdir(parents=True, exist_ok=True)
    request = folder / f"{rid}.request.json"
    request.write_text(json.dumps({"question": question, "context": context, "conversation": conversation or None,
                                   "history": history(folder, conversation) if conversation else []}),
                       encoding="utf-8")
    return [sys.executable, str(Path(__file__).resolve()), "--request-file", str(request),
            "--result-file", str(folder / f"{rid}.result.json"), "--outcome-file", str(folder / f"{rid}.outcome.json")]


def history(folder: Path, conversation: str) -> list[dict]:
    """The conversation so far, replayed from this console's own records, never from the request: each earlier
    question of `conversation` that has an answer, oldest first, the newest HISTORY_TURNS, each side cut to
    HISTORY_CHARS (the model's 32k context is shared with the tools' results)."""
    turns: list[dict] = []
    for req in sorted(folder.glob("*.request.json")):
        try:
            doc = json.loads(req.read_text(encoding="utf-8"))
            res = json.loads(req.with_name(req.name.replace(".request.json", ".result.json")).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if doc.get("conversation") != conversation or res.get("is_error") or not res.get("result"):
            continue
        turns.append({"question": str(doc.get("question") or "")[:HISTORY_CHARS],
                      "answer": str(res["result"])[:HISTORY_CHARS]})
    return turns[-HISTORY_TURNS:]


def _ledger_path() -> Path:
    return Path(os.environ.get("DASH_AI_LEDGER") or "~/.claude/ai-activity-ledger.json").expanduser()


def status_doc(local: bool = True) -> dict:
    """The LangChain page's document (`langchain/v1`): the switch, the settings, whether it can run here and
    why not, the local model and its pin, the kit, and the agent's recent runs from the AI ledger. A published
    build (`local=False`) carries the settings only: no machine's probe, path or ledger."""
    from fleetcore import assistlog
    doc: dict = {"schema": "langchain/v1", "agent": AGENT, "op": "assist-local", "source": SOURCE,
                 "max_question_chars": QUESTION_MAX, "history_turns": HISTORY_TURNS, "local": local,
                 "cost_label": "$0 metered (local model, constitution § 30.4)", "config": None, "config_error": None,
                 "enabled": False, "unavailable": None, "model": None, "kit": None, "runs": None}
    try:
        cfg = config()
    except (OSError, ValueError, yaml.YAMLError) as exc:
        doc["config_error"] = _config_wrong(exc)
        return doc
    spec = (cfg["ai_models"].get("local") or {}).get(cfg["local_model"]) or {}
    doc["enabled"] = bool(cfg["enabled"])
    doc["config"] = {k: cfg[k] for k in ("local_model", "max_turns", "max_tokens", "timeout_s", "tool_output_chars",
                                         "tools", "approve_tools")}
    doc["model"] = {"name": cfg["local_model"], "tag": spec.get("tag"), "digest": str(spec.get("digest") or "")[:19],
                    "context": spec.get("context"), "url": None, "serving": None, "reason": None,
                    "capabilities": None, "vision": False}
    doc["server"] = {"public_url": None, "studio_url": None}
    if not local:
        doc["unavailable"] = "The local assistant runs on the operator's machine, not in a published build."
        return doc
    doc["unavailable"] = unavailable()
    installed = importlib.util.find_spec("fleet_langchain") is not None
    doc["kit"] = {"installed": installed, "missing": [m for m in NEEDS if importlib.util.find_spec(m) is None]}
    if installed:
        from fleet_langchain import contract
        s = contract.settings(ai_models=cfg["ai_models"], chain="local", local_model=cfg["local_model"])
        doc["kit"]["version"] = contract.KIT_VERSION
        m = contract.local_model(s.local_model, s.models)
        ok, why = contract.local_status(m, s.ollama_url)
        doc["model"].update(url=s.ollama_url, serving=ok, reason=why)
        if ok:
            caps = contract.local_capabilities(m, s.ollama_url)
            doc["model"].update(capabilities=caps, vision="vision" in (caps or []))
    # the LangGraph server's own loopback address, for LangGraph's clients (Studio needs a LangSmith login)
    public = f"http://127.0.0.1:{os.environ.get('BAMR87_LANGGRAPH_PORT') or 8120}"
    doc["server"] = {"public_url": public, "studio_url": f"https://smith.langchain.com/studio/?baseUrl={public}"}
    rows = assistlog.read_runs(_ledger_path(), source=SOURCE)
    doc["runs"] = {"summary": assistlog.summarize_runs(rows),
                   "recent": [{**r, "session_id": (r["session_id"] or "")[:11] or None} for r in reversed(rows[-25:])]}
    return doc


def mcp_env(env: dict) -> dict:
    """The MCP layer's environment: the console it reads and how, read-only — no broad writes, no legacy
    console_run, no scope, no page — and nothing else (a stdio server starts from a minimal environment)."""
    child = {k: env[k] for k in MCP_ENV_PASS if env.get(k)}
    child.update({"DASH_CONSOLE_URL": env.get("DASH_CONSOLE_URL") or "http://127.0.0.1:4001",
                  "HARNESS_MCP_SKIP_INSTALL": "1", "HARNESS_MCP_ALLOW_WRITES": "0",
                  "HARNESS_MCP_FLEET_COMPAT": "0", "HARNESS_MCP_SCOPES": "", "HARNESS_MCP_PAGE_SESSION": ""})
    return child


def prompt(context: str) -> str:
    return PROMPT.read_text(encoding="utf-8").replace("{{CONTEXT}}", context)


# ----------------------------------------------------------------------------- the run (LangChain from here)

def _say(mark: str, text: str) -> None:
    """One activity line in the condensed format the dock parses (core_refine.assist_activity)."""
    print(f"  {mark} {' '.join(str(text).split())[:300]}", flush=True)


def cut(text: str, limit: int) -> str:
    """A tool result cut to `limit` characters: an 8B model's 32k context is what every result spends."""
    return text if len(text) <= limit else f"{text[:limit]}\n… [cut at {limit} of {len(text)} characters]"


def bridge(call, spec, limit: int):
    """One MCP tool as a LangChain tool: its name, description and JSON schema as the server lists them, its
    call sent through `call(name, args)` (an open session's `call_tool`, or one that opens a session per call),
    its text result cut to `limit`. An error result is returned as text the model can read, not raised: the
    agent can try another tool."""
    from langchain_core.tools import StructuredTool
    schema = getattr(spec, "input_schema", None) or getattr(spec, "inputSchema", None) or {"type": "object",
                                                                                          "properties": {}}

    async def run(**kwargs):
        result = await call(spec.name, kwargs)
        text = "".join(getattr(block, "text", "") for block in result.content)
        failed = getattr(result, "is_error", False) or getattr(result, "isError", False)
        text = f"error from {spec.name}: {text}" if failed else text
        # the model reads the cut text; the call keeps the full result (to ARTIFACT_CHARS, with its true length)
        # as its artifact
        return cut(text, limit), {"text": text[:ARTIFACT_CHARS], "chars": len(text)}

    return StructuredTool.from_function(coroutine=run, name=spec.name, args_schema=schema,
                                        description=(spec.description or spec.name)[:1024],
                                        response_format="content_and_artifact")


def mcp_server(env: dict):
    """The fleet MCP layer as a stdio server started with this interpreter (whose venv holds mcp 2)."""
    from mcp import StdioServerParameters
    return StdioServerParameters(command=sys.executable, args=["-m", "mcp_layer.server"], cwd=str(HERE),
                                 env=mcp_env(env))


def build_agent(model, tools, cfg: dict, context: str, extra: tuple = ()):
    """The agent both entry points run: LangChain's create_agent (a LangGraph ReAct loop) with the system
    prompt and a model-call cap inside the graph, so a LangGraph server run is capped whatever its client asks.
    `extra` is the server's middleware (server_middleware); the console job runs without it."""
    from langchain.agents import create_agent
    from langchain.agents.middleware import ModelCallLimitMiddleware
    return create_agent(model, tools, system_prompt=prompt(context),
                        middleware=[ModelCallLimitMiddleware(run_limit=cfg["max_turns"], exit_behavior="end"),
                                    *extra])


def server_middleware(cfg: dict) -> tuple:
    """What a LangGraph server run adds to the agent (ADR 0024), each for a feature of the page's server mode:

      ToolResultUI   the state's `ui` and `context` keys, and after every tool call one generative-UI message
                     `tool_result` (the tool, its args and its full result, to ARTIFACT_CHARS) attached to the AI
                     message that made the call — the page renders it with a local component and opens it in its
                     artifact panel; no remote UI bundle is served
      ContextNote    when the person's input carries `context` (what they have open in that panel), the model is
                     told, for that call only — the note is never written to the thread
      HITL           LangChain's HumanInTheLoopMiddleware for the tools `langchain.approve_tools` lists (none by
                     default): such a call stops for a person's decision (approve, edit or reject), which the
                     page's interrupt inbox answers

    The console job runs without these: a job cannot answer an interrupt, and it renders no generative UI."""
    from typing import Annotated, Any, Sequence, TypedDict

    from langchain.agents.middleware import AgentMiddleware, HumanInTheLoopMiddleware
    from langchain_core.messages import AIMessage, SystemMessage
    from langgraph.graph.ui import AnyUIMessage, push_ui_message, ui_message_reducer

    # The functional form on purpose: this module's `from __future__ import annotations` would turn a class
    # body's annotations into strings that LangGraph resolves against module globals, where these local imports
    # are not (measured: NameError NotRequired). create_agent merges this with its own state (messages, …).
    FleetState = TypedDict("FleetState", {"ui": Annotated[Sequence[AnyUIMessage], ui_message_reducer],
                                          "context": Any}, total=False)

    class ToolResultUI(AgentMiddleware):
        state_schema = FleetState

        async def awrap_tool_call(self, request, handler):
            result = await handler(request)
            artifact = getattr(result, "artifact", None)
            if isinstance(artifact, dict) and isinstance(artifact.get("text"), str):
                full, chars = artifact["text"], int(artifact.get("chars") or len(artifact["text"]))
            else:
                full = str(getattr(result, "content", "") or "")
                chars = len(full)
            caller = next((m for m in reversed((request.state or {}).get("messages") or [])
                           if isinstance(m, AIMessage)), None)
            push_ui_message("tool_result",
                            {"tool": request.tool_call["name"], "args": request.tool_call.get("args") or {},
                             "content": full[:ARTIFACT_CHARS], "chars": chars,
                             "truncated": chars > len(full[:ARTIFACT_CHARS])},
                            metadata={"message_id": caller.id} if caller is not None and caller.id else None)
            return result

    class ContextNote(AgentMiddleware):
        async def awrap_model_call(self, request, handler):
            opened = (request.state or {}).get("context")
            if opened:
                base = request.system_message.content if request.system_message is not None else ""
                note = ("The person has this open in the console's artifact panel: "
                        + json.dumps(opened, default=str)[:1500])
                request = request.override(system_message=SystemMessage(content=f"{base}\n\n{note}"))
            return await handler(request)

    middleware: list = [ToolResultUI(), ContextNote()]
    if cfg["approve_tools"]:
        middleware.append(HumanInTheLoopMiddleware(
            interrupt_on={t: {"allowed_decisions": ["approve", "edit", "reject"]} for t in cfg["approve_tools"]},
            description_prefix="The local agent wants to call a fleet read tool that needs a person's decision"))
    return tuple(middleware)


async def make_graph(run_config=None):
    """The graph the LangGraph server serves (tools/console/langgraph.json; the `langgraph` compose service,
    profile `langchain`; ADR 0024): the same agent as the `assist-local` op, built per run. It refuses to
    build while `langchain.enabled` is false. Each tool call opens its own MCP session, because a server run
    outlives no session it could hold. Per-model-call run records go to the `fleet_langchain.runs` logger and,
    with FLEET_LLM_RUN_LOG, a JSONL file (source `langgraph server`)."""
    from fleet_langchain import contract
    from fleet_langchain.local import local_chat_model
    from mcp import Client
    cfg = config()
    if not cfg["enabled"]:
        raise RuntimeError("the local agent is off: _data/fleet.yml langchain.enabled is false (§ 30.3)")
    env = dict(os.environ)
    s = contract.settings(env, ai_models=cfg["ai_models"], chain="local", local_model=cfg["local_model"],
                          max_tokens=cfg["max_tokens"], timeout_s=cfg["timeout_s"], source="langgraph server",
                          call_site="langgraph")
    model = local_chat_model(s)
    server = mcp_server(env)
    async with Client(server) as client:
        specs = [t for t in (await client.list_tools()).tools if t.name in set(cfg["tools"])]

    async def call(name, args):
        async with Client(server) as session:
            return await session.call_tool(name, args)

    return build_agent(model, [bridge(call, t, cfg["tool_output_chars"]) for t in specs], cfg,
                       "the console's LangChain page (LangGraph server mode) or LangGraph Studio",
                       extra=server_middleware(cfg))


async def answer(req: dict, cfg: dict, env: dict) -> dict:
    """Run the agent (LangChain's create_agent: a LangGraph ReAct loop) once. Returns {answer, outcome, turns, usage, model, tools_called}."""
    from fleet_langchain import contract
    from fleet_langchain.local import local_chat_model
    from langchain_core.messages import AIMessage, HumanMessage
    from langgraph.errors import GraphRecursionError
    from mcp import Client

    s = contract.settings(env, ai_models=cfg["ai_models"], chain="local", local_model=cfg["local_model"],
                          max_tokens=cfg["max_tokens"], timeout_s=cfg["timeout_s"], source=SOURCE,
                          call_site="console")
    model = local_chat_model(s)          # the kill switch and the digest pin, checked here
    out = {"answer": None, "outcome": "ok", "turns": 0, "usage": {"input": 0, "output": 0}, "model": s.local_model,
           "tools_called": []}
    async with Client(mcp_server(env)) as client:
        allowed = set(cfg["tools"])
        tools = [bridge(client.call_tool, t, cfg["tool_output_chars"]) for t in (await client.list_tools()).tools
                 if t.name in allowed]
        _say("◂", f"{len(tools)} read tool(s) from the fleet MCP layer; model {s.local_model} (local, $0 metered)")
        agent = build_agent(model, tools, cfg, req.get("context") or "")
        try:
            replay = []
            for turn in req.get("history") or []:
                replay += [HumanMessage(turn["question"]), AIMessage(turn["answer"])]
            async for update in agent.astream({"messages": [*replay, HumanMessage(req["question"])]},
                                              config={"recursion_limit": 2 * cfg["max_turns"] + 1},
                                              stream_mode="updates"):
                for message in (update.get("model") or {}).get("messages", []):   # only the model node's new turns
                    if not isinstance(message, AIMessage):
                        continue
                    out["turns"] += 1
                    meta = message.usage_metadata or {}
                    out["usage"]["input"] += int(meta.get("input_tokens") or 0)
                    out["usage"]["output"] += int(meta.get("output_tokens") or 0)
                    text = contract.text_of(message.content).strip()
                    if message.tool_calls:
                        if text:
                            _say("◂", text)
                        for call in message.tool_calls:
                            out["tools_called"].append(call["name"])
                            _say("▸", f"{call['name']} {json.dumps(call.get('args') or {}, default=str)[:200]}")
                    elif text:
                        out["answer"] = text
        except GraphRecursionError:
            out["outcome"] = "max_turns"
    if out["outcome"] == "ok" and not out["answer"]:
        out["outcome"] = "unparseable"
    return out


def ledger_row(result: dict, sid: str, started: float) -> dict:
    """The run in the AI ledger's run-record schema (.github/scripts/dash-gen/README.md): $0 metered, its own
    cost source, never summed with API figures (§ 30.4)."""
    return {"timestamp": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "machine": socket.gethostname().split(".")[0], "repo": "bamr87/bamr87", "session_id": sid,
            "models": [result["model"]], "model": result["model"], "tier": "local",
            "usage": {"input": result["usage"]["input"], "output": result["usage"]["output"], "cache_write": 0,
                      "cache_read": 0, "turns": result["turns"]},
            "total_cost_usd": 0.0, "cost_source": "local", "cap_usd": 0.0, "source": SOURCE, "call_site": "local",
            "origin": "local", "outcome": result["outcome"], "auth_method": None,
            "cli_version": None, "duration_s": round(time.monotonic() - started, 1)}


def record(row: dict) -> str | None:
    """Write the row through the ledger's one writer (dash-gen ai_activity.record_run, flock'd); the error, if
    the ledger refused it."""
    import core  # this folder: core puts dash-gen on sys.path once (core._dash_gen_on_path)
    core._dash_gen_on_path()
    import ai_activity
    path = Path(os.environ.get("DASH_AI_LEDGER") or "~/.claude/ai-activity-ledger.json").expanduser()
    try:
        ai_activity.record_run(path, row, wait_s=30)
    except Exception as exc:  # LedgerUnreadable, a lock timeout, a full disk: said, never swallowed
        return f"{exc.__class__.__name__}: {exc}"
    return None


def main(argv_: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--request-file", required=True)
    ap.add_argument("--result-file", required=True)
    ap.add_argument("--outcome-file", required=True)
    a = ap.parse_args(argv_)
    req = json.loads(Path(a.request_file).read_text(encoding="utf-8"))
    cfg = config()
    sid = f"lc-{uuid.uuid4()}"
    started = time.monotonic()
    _say("◂", f"question received; {cfg['max_turns']} model call(s) and {cfg['timeout_s']} s at most")
    try:
        result = asyncio.run(asyncio.wait_for(answer(req, cfg, dict(os.environ)), timeout=cfg["timeout_s"]))
    except TimeoutError:
        result = {"answer": None, "outcome": "timeout", "turns": 0, "usage": {"input": 0, "output": 0},
                  "model": cfg["local_model"], "tools_called": [], "error": f"no answer within {cfg['timeout_s']} s"}
    except Exception as exc:  # the kit's refusals (pin, switch) and the agent's failures: recorded, then said
        result = {"answer": None, "outcome": getattr(exc, "outcome", "agent_error"), "turns": 0,
                  "usage": {"input": 0, "output": 0}, "model": cfg["local_model"], "tools_called": [],
                  "error": f"{exc.__class__.__name__}: {exc}"}
    ledger_error = record(ledger_row(result, sid, started))
    ok = result["outcome"] == "ok"
    Path(a.result_file).write_text(json.dumps({
        "result": result["answer"] or result.get("error") or "", "num_turns": result["turns"],
        "subtype": "success" if ok else result["outcome"], "is_error": not ok, "session_id": sid,
        "modelUsage": {result["model"]: {"inputTokens": result["usage"]["input"],
                                         "outputTokens": result["usage"]["output"], "costUSD": 0.0}},
        "total_cost_usd": 0.0, "tools_called": result["tools_called"]}, indent=2), encoding="utf-8")
    Path(a.outcome_file).write_text(json.dumps({
        "kind": result["outcome"], "cost_usd": 0.0, "cost_source": "local", "agent": AGENT,
        **({"ledger_error": ledger_error} if ledger_error else {})}, indent=2), encoding="utf-8")
    print(result["answer"] or f"no answer: {result.get('error') or result['outcome']}", flush=True)
    print(f"[{result['outcome']}] {result['turns']} model call(s), {len(result['tools_called'])} tool call(s), "
          f"{result['usage']['input']} in / {result['usage']['output']} out, $0 metered (local)"
          + (f"; NOT LEDGERED: {ledger_error}" if ledger_error else ""), flush=True)
    return 0 if ok and not ledger_error else 1


if __name__ == "__main__":
    raise SystemExit(main())
