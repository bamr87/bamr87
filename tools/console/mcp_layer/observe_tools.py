"""Read-only MCP tools over the console's /api/agents/observe/* routes.

Each tool is one GET. agents-observe itself is never a remote door: the
console allowlists GET routes, redacts text, and answers available:false when
the store is down. Registered from server.py.
"""
from __future__ import annotations

from typing import Any, Literal

WINDOW = Literal["1h", "24h", "7d", "30d"]
HOST = Literal["", "xe", "mac"]
STATE = Literal["", "needs_you", "working", "waiting", "idle", "ended"]
GROUP = Literal["project", "host", "agent_class", "runtime", "tool", "model", "repo", "branch", "state"]


def register(mcp, console, call, kit) -> None:
    """Add the seven agent_observe_* tools to `mcp`."""

    def get(path: str, **query: Any) -> Any:
        def run():
            return console.get(path, **{k: v for k, v in query.items() if v not in (None, "")})
        return call(run)

    @mcp.tool(annotations=kit.READ)
    def agent_observe_status() -> Any:
        """agents-observe health and version, newest event time and age, project and session counts, which
        sources answered (agents-observe, lake, OTel), and stale when the newest event is old. Versus
        agent_activity and sessions: this is the live hook stream on XE, including Mac sessions forwarded
        there. Read-only. When agents-observe is down the answer is available: false with the URL tried
        and the reason, never a secret."""
        return get("/api/agents/observe/status")

    @mcp.tool(annotations=kit.READ)
    def agent_observe_sessions(window: WINDOW = "24h", project: str = "", host: HOST = "",
                               agent_class: str = "", state: STATE = "", limit: int = 25, timeline: bool = False) -> Any:
        """One row per agents-observe session in the window, needs_you first: title, slug, repo, branch, host,
        model, state, duration, prompts, tool calls, failures, subagents, tokens, API-equivalent cost_usd
        and what it is doing now. usage_available: false means the transcript could not be read, so tokens
        and cost are null, not zero. url is a path on the console. timeline adds each session's lane: prompts and
        tool calls per time cell, and the cells an ask was open in. Versus agent_observe_session: this is the list;
        that one drills into one session. Versus sessions: sessions is host processes; this is the hook store. Window at most
        30 days. Read-only."""
        return get("/api/agents/observe/sessions", window=window, project=project, host=host,
                   agent_class=agent_class, state=state, limit=max(1, min(int(limit), 100)), timeline=timeline or None)

    @mcp.tool(annotations=kit.READ)
    def agent_observe_session(session: str, include: str = "summary") -> Any:
        """One agents-observe session by id or prefix. include is a comma list of summary, prompts, tools,
        failures, subagents, usage, compactions, links. Prompt and tool text is redacted and clipped. usage is
        the transcript's tokens and cost: in total, per model and per prompt. A prompt's cost includes the
        subagents it started, so never add the two. subagents lists the main agent and every subagent in tree
        order (parent, depth) with type, description, model and cost_usd where the transcript has them;
        with_children adds up an agent and all it started, and delegation is the subagents' share of the cost.
        links is what the session belongs to: refs, the pull requests and issues it opened, merged, changed or
        read; run, the harness run or loop that started it; traces, how many Phoenix holds and where.
        compactions is when the context was compacted and what triggered it. A missing transcript answers
        usage_available: false with null totals. prompts counts prompt hooks; transcript_prompts is the
        transcript's own count. Versus agent_observe_sessions: this is one session in full. Read-only."""
        return get("/api/agents/observe/session", session=session, include=include)

    @mcp.tool(annotations=kit.READ)
    def agent_observe_events(session: str, since: str = "", hook: str = "", search: str = "",
                             limit: int = 50, offset: int = 0) -> Any:
        """Timeline of one session, folded like twindash: time, hook, tool, what it was given (clipped),
        outcome, result excerpt, seconds. A status of orphaned is a tool call that lost its outcome: it is
        not running. Paged (limit at most 200) with how_to_narrow. Versus agent_observe_session: this is the event page, not the header. Read-only."""
        return get("/api/agents/observe/events", session=session, since=since, hook=hook, search=search,
                   limit=max(1, min(int(limit), 200)), offset=max(0, int(offset)))

    @mcp.tool(annotations=kit.READ)
    def agent_observe_waiting(window: WINDOW = "24h") -> Any:
        """Sessions with an open ask (a permission, a question or an approval) that have not ended, with the
        redacted ask and how long it has waited. Idle notices, connection notices and asks older than
        12 hours are not waiting now; the ones still flagged are listed as stale_pending. Versus
        agent_observe_sessions with state=needs_you: this splits waiting from stale pending. Read-only."""
        return get("/api/agents/observe/waiting", window=window)

    @mcp.tool(annotations=kit.READ)
    def agent_observe_summary(window: WINDOW = "24h", group_by: GROUP = "project", timeline: bool = False) -> Any:
        """Counts for the window: events by hook, sessions, prompts, tool calls by tool, failures,
        denials, tokens and API-equivalent cost, and the same split by one grouping. One call answers
        "review the agent activity". tokens and cost cover each session's whole transcript, and
        transcripts_missing says how many are left out. group_by tool counts each tool's own calls,
        failures and denials, with no cost. causes is what calls failed on or were refused for, most frequent
        first, with the last session each happened in. days is what the window's prompts cost per Mountain Time
        day, split by the same group (by model for tool); delegation is how many subagents ran, their share of
        the cost and the sessions that spent most on them. timeline adds each group's prompts and tool calls per
        time cell. Versus agent_activity: that analyses the lake; this reads the
        live hook store. Versus agent_observe_flow: that is time and waiting. Read-only."""
        return get("/api/agents/observe/summary", window=window, group_by=group_by, timeline=timeline or None)

    @mcp.tool(annotations=kit.READ)
    def agent_observe_flow(window: WINDOW = "24h") -> Any:
        """Where agent session time goes: seconds and share working, waiting on a person and idle, how long
        waits last, the sessions that need Amr now with the age of each ask, and the slowest tools by p50
        and p95 duration_ms. Tool calls that lost their outcome are counted apart and add no time. Versus
        agent_observe_summary: that counts events, tokens and cost; this is time. Versus
        agent_observe_waiting: that lists stale flags too. Read-only."""
        return get("/api/agents/observe/flow", window=window)
