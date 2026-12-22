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
GROUP = Literal["project", "host", "agent_class", "tool"]


def register(mcp, console, call, kit) -> None:
    """Add the six agent_observe_* tools to `mcp`."""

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
                               agent_class: str = "", state: STATE = "", limit: int = 25) -> Any:
        """One row per agents-observe session in the window: id, project, host, agent class, cwd, branch,
        permission mode, state (needs_you first), started, last activity, prompts, tool calls, failures,
        and what it is doing now. Versus agent_observe_session: this is the list; that one drills into
        one session. Versus sessions: sessions is host processes; this is the hook store. Window at most
        30 days. Read-only."""
        return get("/api/agents/observe/sessions", window=window, project=project, host=host,
                   agent_class=agent_class, state=state, limit=max(1, min(int(limit), 100)))

    @mcp.tool(annotations=kit.READ)
    def agent_observe_session(session: str, include: str = "summary") -> Any:
        """One agents-observe session by id or prefix. include is a comma list of summary, prompts, tools,
        failures, subagents, usage. Prompt and tool text is redacted and clipped. usage comes from
        transcript-stats; a missing transcript answers usage_available: false. Versus
        agent_observe_sessions: this is one session in full. Read-only."""
        return get("/api/agents/observe/session", session=session, include=include)

    @mcp.tool(annotations=kit.READ)
    def agent_observe_events(session: str, since: str = "", hook: str = "", search: str = "",
                             limit: int = 50, offset: int = 0) -> Any:
        """Timeline of one session, folded like twindash: time, hook, tool, what it was given (clipped),
        outcome, result excerpt, seconds. Paged (limit at most 200) with how_to_narrow. Reading events
        may correct stored session status on agents-observe v0.9.12; derived state still uses the last
        event. Versus agent_observe_session: this is the event page, not the header. Read-only."""
        return get("/api/agents/observe/events", session=session, since=since, hook=hook, search=search,
                   limit=max(1, min(int(limit), 200)), offset=max(0, int(offset)))

    @mcp.tool(annotations=kit.READ)
    def agent_observe_waiting(window: WINDOW = "24h") -> Any:
        """Sessions whose latest meaningful event is Notification, PermissionRequest or Elicitation and
        that are not ended, with the redacted message and how long they have waited. Old pending flags
        on stale sessions are listed separately as stale_pending, not as waiting now. Versus
        agent_observe_sessions with state=needs_you: this splits waiting from stale pending. Read-only."""
        return get("/api/agents/observe/waiting", window=window)

    @mcp.tool(annotations=kit.READ)
    def agent_observe_summary(window: WINDOW = "24h", group_by: GROUP = "project") -> Any:
        """Counts for the window: events by hook, sessions, prompts, tool calls by tool, failures,
        denials, and token totals where transcripts exist, with a coverage note. One call answers
        "review the agent activity". Versus agent_activity: that analyses the lake; this reads the live
        hook store. Cost figures, when present, are API-equivalent (estimate). Read-only."""
        return get("/api/agents/observe/summary", window=window, group_by=group_by)
