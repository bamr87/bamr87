#!/usr/bin/env python3
"""Give agents-observe names a person can read, from what it already recorded.

agents-observe files a session under its folder's name and calls it
`<branch>:<id>:claude`; most subagents have no name at all. This reads each
session through the console's read-only adapter (tools/console/agents_observe.py)
and works out what to correct:

  projects    the repo the work was in: a worktree counts as its repo, a submodule as itself, and a home or
              temp folder as "No repository"
  titles      <the first prompt, about 60 characters> · <repo>@<branch>; the prompt comes first because the
              dashboard's sidebar shows some 25 characters, under a heading that already names the repo
  agents      a subagent's task, type and model; Claude Code's own calls become "side call · …"
  metadata    repo, repo address, worktree, host, runtime, the pull requests and issues it acted on, and the
              harness run that started it, under one key: `harness`
  unassigned  projects for the sessions that have none; only when you name this part

Without --apply it writes nothing: it prints what would change. A name a person chose is left alone: only an
empty name, or one the hooks made, is replaced. Every write is journaled first, and --undo RUN puts a run
back, except where something else changed the value since.

It runs beside agents-observe, on the same machine, and refuses any address but loopback. The console stays
read-only: no write goes through it.

Usage:
  tools/observe_enrich.py [--window 24h|7d|30d|all] [--parts projects,titles,...] [--full | --json]
  tools/observe_enrich.py --apply [--changed]      # --changed: only sessions with activity since the last such run
  tools/observe_enrich.py --runs                   # the runs that wrote, newest first
  tools/observe_enrich.py --undo RUN [--apply]

State: $XDG_STATE_HOME/bamr87/observe-enrich/ (the journal holds names made from prompts, so it is yours only).
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent / "console"))
import agents_observe as A  # noqa: E402
import observe_links as links  # noqa: E402

PARTS = ("projects", "titles", "agents", "metadata", "unassigned")
DEFAULT_PARTS = PARTS[:-1]
KINDS = {"project": "sessions moved to their repo's project", "title": "sessions given a title",
         "agent": "subagents named", "metadata": "sessions given links and facts"}
NO_REPO = "no-repo"
PROJECT_NAMES = {NO_REPO: "No repository"}
KEY = "harness"             # the one metadata key this writes
TITLE_PROMPT = 60
TASK_CLIP = 60
NOTHING_ASKED = "(nothing asked)"       # a window that was opened and closed again
SIDE_CALL = "side call"     # the console's agent tree hides agents by this name (web/src/pages/sessionsView.ts)
COMPACTED = ("<analysis>", "<summary>")     # how Claude Code's answer to its own compaction request starts
QUIET_S = 3600              # the hook names a session and records its branch while it runs: let it go first
SHOWN = 10                  # changes printed per kind without --full
AGENT_FIELDS = {"name": "name", "description": "description", "agent_type": "agentType"}    # PATCH's word: GET's
WRITES = (("POST", re.compile(r"^/projects$")), ("PATCH", re.compile(r"^/sessions/[^/]+(/metadata)?$")),
          ("PATCH", re.compile(r"^/agents/[^/]+$")))
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class EnrichError(Exception):
    """Something the person running this has to fix."""


# ---- writing -------------------------------------------------------------------------------------------------
def send(method: str, path: str, body: dict) -> dict:
    """One write to agents-observe: only the routes in WRITES, and only over loopback."""
    if not any(method == m and rx.match(path) for m, rx in WRITES):
        raise EnrichError(f"{method} {path} is not a write this tool makes")
    url = A.observe_url() + path
    if urllib.parse.urlsplit(url).hostname not in LOOPBACK:
        raise EnrichError(f"{A.observe_url()} is not a loopback address: run this on the machine agents-observe runs on")
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=A.TIMEOUT_S) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise A.ObserveUpstream(f"{method} {path} -> {e.code}: {e.read()[:200].decode('utf-8', 'replace')}", e.code) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ConnectionError(str(getattr(e, "reason", None) or e)) from None


def quoted(value: str) -> str:
    return urllib.parse.quote(str(value), safe="")


def merge_patch(old: dict, new: dict) -> dict:
    """The JSON merge patch that turns `old` into `new`: agents-observe merges metadata, and null removes a key."""
    patch: dict[str, Any] = {k: None for k in old if k not in new}
    for k, v in new.items():
        if isinstance(v, dict) and isinstance(old.get(k), dict):
            if deeper := merge_patch(old[k], v):
                patch[k] = deeper
        elif old.get(k) != v:
            patch[k] = v
    return patch


# ---- what a session should be called -------------------------------------------------------------------------
def slugify(name: str) -> str:
    """A project slug the way agents-observe makes one (its utils/slug.ts)."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def git(cwd: str, *args: str) -> str:
    try:
        done = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=5,
                              env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def web_address(remote: str) -> str:
    """A git remote as the https address of its page, without any login in it. "" for a local path."""
    m = re.match(r"^(?:https?://|ssh://|git://)?(?:[^@/]+@)?([\w.-]+\.[a-z]+)(?::\d+)?[:/](.+?)(?:\.git)?/?$", remote.strip())
    return f"https://{m[1]}/{m[2]}" if m else ""


class Repos:
    """Which repo a folder belongs to. Git answers for a folder that is still on this machine; the path does for
    one that is gone, or was on the Mac."""

    def __init__(self) -> None:
        self.seen: dict[str, tuple[str, str]] = {}

    def of(self, session: dict) -> tuple[str, str]:
        """(the repo's name, its web address), "" for what is not known."""
        cwd = str(session.get("startCwd") or "")
        if cwd not in self.seen:
            root = self._root(cwd)
            self.seen[cwd] = (A.repo_of({**session, "startCwd": root or cwd}),
                              web_address(git(cwd, "remote", "get-url", "origin")) if root else "")
        return self.seen[cwd]

    @staticmethod
    def _root(cwd: str) -> str:
        if not cwd.startswith("/") or not Path(cwd).is_dir():
            return ""
        top, _, common = git(cwd, "rev-parse", "--path-format=absolute", "--show-toplevel",
                             "--git-common-dir").partition("\n")
        if common.endswith("/.git"):                    # a worktree shares this with the checkout it came from
            return common[: -len("/.git")]
        if "/.git/modules/" in common:                  # a submodule, or a worktree of one
            return common.replace("/.git/modules/", "/", 1)
        return top


def hook_made(slug: str, sid: str) -> bool:
    """True for a session name no person chose: none, `<branch>:<id>:claude`, Claude's words with the id, or the
    start of the id, which --undo leaves."""
    return not slug or sid in slug or slug == sid[:8] or bool(re.fullmatch(rf".+:{re.escape(sid.split('-')[0])}(:\w+)?", slug))


def title_of(session: dict, folded: dict, repo: str, scrubber: A.Scrubber) -> str:
    """<first prompt> · <repo>@<branch>. "" when only the harness wrote in it, or with text off."""
    if not A.text_on():
        return ""
    prompt, asked = folded["first_prompt"], folded["prompts"]
    if not asked:           # the hooks may have been off, or lost it: the transcript is the other record
        texts = [p.get("text") for p in A._dicts(A._transcript(session["id"])[0].get("prompts"))]
        prompt, asked = next(filter(None, map(A.own_words, texts)), ""), len(texts)
    what = A.line(A.redact_text(prompt, scrubber), TITLE_PROMPT) if asked else NOTHING_ASKED
    branch = A.branch_of(session)
    where = "@".join(x for x in (repo, "" if branch == "HEAD" else branch) if x)
    return " · ".join(x for x in (what, where) if x) if what else ""


def model_name(model: str) -> str:
    """claude-opus-5-5 -> Opus 5.5. Any other model keeps its own name."""
    m = re.fullmatch(r"claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?", model)
    return f"{m[1].capitalize()} {m[2]}{'.' + m[3] if m[3] else ''}" if m else model


def launches(events: list[dict]) -> dict[str, dict]:
    """{subagent id: what the call that started it asked for}."""
    out = {}
    for e in events:
        p = e.get("payload") or {}
        if isinstance(p, dict) and p.get("tool_name") in links.LAUNCHERS and isinstance(p.get("tool_response"), dict):
            if aid := p["tool_response"].get("agentId"):
                out[str(aid)] = p.get("tool_input") or {}
    return out


def agent_words(agent: dict, ev: dict, asked: dict, spent: dict, worked: bool, kind: str,
                scrubber: A.Scrubber) -> dict:
    """The fields a subagent is missing. Its task comes first: nearly every type is `general-purpose`."""
    def clean(text: Any, limit: int) -> str:
        return A.line(A.redact_text(text, scrubber), limit)

    task = agent.get("description") or asked.get("description") or spent.get("description")
    kind = agent.get("agentType") or asked.get("subagent_type") or spent.get("agentType") or kind
    model = model_name(ev.get("model") or spent.get("model") or "")
    said = str(ev.get("said") or "")
    if worked:
        what = clean(task or said, TASK_CLIP)
        extra = ", ".join(x for x in (kind, model) if x)
        name = f"{what} ({extra})" if what and extra else what or extra
    else:
        what = "compaction summary" if said.lstrip().startswith(COMPACTED) else clean(said, TASK_CLIP)
        name = f"{SIDE_CALL} · {what}" if what else SIDE_CALL
        name += f" ({model})" if model else ""
    want = {"name": name, "description": clean(task, A.CLIP), "agent_type": kind}
    return {k: v for k, v in want.items() if v and not agent.get(AGENT_FIELDS[k])}


def facts_of(session: dict, events: list[dict], repo: str, url: str, scrubber: A.Scrubber) -> dict:
    """What the session belongs to, for its metadata. Only what is known; a pull request it only read is not here."""
    acted: dict[str, list[str]] = {"pull": [], "issues": []}
    for r in links.refs_of(events)["refs"]:
        if r["how"] != "read":
            acted[r["kind"]].append(f"{r['repo']}#{r['number']}")
    clean = lambda v: A.redact_text(v, scrubber)  # noqa: E731
    run = {k: v for k, v in (links.run_of(session["id"], clean) or {}).items() if v}
    facts = {"repo": repo, "repo_url": url, "worktree": A.worktree_of(session), "host": A.host_of(session),
             "runtime": A.runtime_of(session), "pull_requests": acted["pull"], "issues": acted["issues"], "run": run}
    return {k: v for k, v in facts.items() if v}


# ---- the plan ------------------------------------------------------------------------------------------------
def read_sessions(window: str) -> list[dict]:
    since = 0 if window == "all" else int((time.time() - A.parse_window(window)[1]) * 1000)
    rows = A.fetch("/sessions/recent", {"limit": 5000, "since": since or 1})
    return [r for r in rows if isinstance(r, dict) and r.get("id")] if isinstance(rows, list) else []


def machine_projects(sessions: list[dict], repos: Repos) -> set[str]:
    """The project slugs that agents-observe, a hook or this tool makes by itself. Any other project was made by a
    person, and its sessions stay in it."""
    made = {NO_REPO, *A.RUNTIMES}
    for s in sessions:
        cwd, transcript = str(s.get("startCwd") or ""), str(s.get("transcriptPath") or "")
        made |= {slugify(Path(cwd).name), slugify(Path(transcript).parent.name), slugify(repos.of(s)[0])}
    return made - {""}


def plan_session(session: dict, parts: set[str], made: set[str], repos: Repos, scrubber: A.Scrubber,
                 now: float) -> tuple[list[dict], bool]:
    """(the changes for one session, whether something has to wait for the session to go on)."""
    sid, slug, project = session["id"], str(session.get("slug") or ""), session.get("projectSlug")
    repo, url = repos.of(session)
    out: list[dict] = []
    waits = False
    own = A.agent_class_of(session)

    def change(kind: str, target: str, before: Any, after: Any) -> None:
        out.append({"kind": kind, "session": sid, "id": target, "before": before, "after": after})

    want = own if own == "grok-bot" else slugify(repo) or NO_REPO
    if project != want and ("projects" in parts and project in made or "unassigned" in parts and not project):
        change("project", sid, project, want)
    if not parts & {"titles", "agents", "metadata"}:
        return out, waits

    events = A._session_events(sid)
    folded = A.fold_events(events, session, scrubber, now)
    if "titles" in parts and own != "grok-bot" and hook_made(slug, sid):
        running = not session.get("stoppedAt") and now * 1000 - (session.get("lastActivity") or 0) < QUIET_S * 1000
        if running and not (slug and folded["first_prompt"]):
            waits = True
        elif (title := title_of(session, folded, repo, scrubber)) and title != slug:
            change("title", sid, slug or None, title)
    if "metadata" in parts:
        old = A._meta(session).get(KEY)
        old, new = old if isinstance(old, dict) else {}, facts_of(session, events, repo, url, scrubber)
        if old != new:
            change("metadata", sid, old or None, new)
    if "agents" in parts:
        stored = [a for a in A._dicts(A.fetch(f"/sessions/{quoted(sid)}/agents")) if a.get("id") not in (None, sid)]
        nameless = [a for a in stored if not a.get("name")]
        asked = launches(events) if nameless else {}
        worked = {str(e.get("agentId")) for e in events if e.get("hookName") != "SubagentStop"} | set(asked)
        kinds = {str(e.get("agentId")): str(e["payload"].get("agent_type") or "") for e in events
                 if e.get("hookName") in ("SubagentStart", "SubagentStop") and isinstance(e.get("payload"), dict)}
        stats: dict | None = None
        for a in nameless:
            aid = str(a["id"])
            ev = folded["by_agent"].get(aid)
            if not ev or not ev["stopped"]:
                waits = waits or bool(ev)       # still working: its model and last words are not known yet
                continue
            if aid in worked and not (a.get("description") or asked.get(aid)) and stats is None:
                stats = A._transcript(sid)[0]
            spent = next((s for s in A._dicts((stats or {}).get("subagents")) if s.get("agentId") == aid), {})
            words = agent_words(a, ev, asked.get(aid, {}), spent, aid in worked, kinds.get(aid, ""), scrubber)
            if words:
                change("agent", aid, {k: a.get(AGENT_FIELDS[k]) for k in words}, words)
    return out, waits


def plan(window: str, parts: set[str], only: dict[str, int] | None = None) -> dict:
    """Every change, and the sessions that are done with: read in full, with nothing left waiting."""
    sessions, repos, scrubber, now = read_sessions(window), Repos(), A._scrubber(), time.time()
    made = machine_projects(sessions, repos)
    changes, done, failed, skipped = [], {}, [], 0
    for s in sessions:
        if only is not None and only.get(s["id"]) == s.get("lastActivity"):
            skipped += 1
            continue
        try:
            found, waits = plan_session(s, parts, made, repos, scrubber, now)
        except A.ObserveUpstream as e:
            failed.append(f"session {s['id'][:8]}: {e}")
            continue
        changes += found
        if not waits:
            done[s["id"]] = s.get("lastActivity")
    return {"window": window, "parts": sorted(parts, key=PARTS.index), "sessions": len(sessions),
            "unchanged_skipped": skipped, "changes": changes, "done": done, "failed": failed}


# ---- applying and undoing ------------------------------------------------------------------------------------
def current(change: dict) -> Any:
    """What the store holds now where `change` would write."""
    if change["kind"] == "agent":
        agent = A.fetch(f"/agents/{quoted(change['id'])}")
        return {k: agent.get(AGENT_FIELDS[k]) for k in change["after"]}
    session = A.fetch(f"/sessions/{quoted(change['id'])}")
    if change["kind"] == "metadata":
        return A._meta(session).get(KEY)
    return session.get("projectSlug" if change["kind"] == "project" else "slug") or None


def project_id(slug: str) -> int:
    for _ in range(2):
        found = next((p for p in A._dicts(A.fetch("/projects")) if p.get("slug") == slug), None)
        if found:
            return found["id"]
        try:
            return send("POST", "/projects", {"slug": slug, "name": PROJECT_NAMES.get(slug, slug)})["id"]
        except A.ObserveUpstream as e:
            if e.code != 409:           # 409: a hook made it in between
                raise
    raise EnrichError(f"project {slug} could not be made or found")


def write(change: dict, old: Any, new: Any) -> None:
    kind, target = change["kind"], quoted(change["id"])
    if kind == "agent":
        send("PATCH", f"/agents/{target}", new)
    elif kind == "title":
        send("PATCH", f"/sessions/{target}", {"slug": new})
    elif kind == "project":
        send("PATCH", f"/sessions/{target}", {"projectId": project_id(new)})
    else:
        send("PATCH", f"/sessions/{target}/metadata", {KEY: merge_patch(old or {}, new) if new else None})


class State:
    """The journal, the sessions already dealt with, and one lock: two terminals may run this at once."""

    def __init__(self) -> None:
        self.dir = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "bamr87/observe-enrich"
        self.journal, self.seen_file = self.dir / "journal.jsonl", self.dir / "seen.json"

    def __enter__(self) -> "State":
        self.dir.mkdir(parents=True, exist_ok=True)
        self.dir.chmod(0o700)
        self._lock = (self.dir / "lock").open("w")
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._lock.close()
            raise EnrichError("another run is writing now: try again when it is done") from None
        return self

    def __exit__(self, *_: Any) -> None:
        self._lock.close()

    def note(self, run: str, change: dict) -> None:
        with self.journal.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"run": run, "at": A.as_of(), **change}, ensure_ascii=False) + "\n")

    def rows(self) -> list[dict]:
        if not self.journal.is_file():
            return []
        return [json.loads(ln) for ln in self.journal.read_text(encoding="utf-8").splitlines() if ln.strip()]

    def new_run(self) -> str:
        taken, stamp, n = {r["run"] for r in self.rows()}, time.strftime("%Y%m%dT%H%M%S"), 1
        while (run := stamp if n == 1 else f"{stamp}-{n}") in taken:
            n += 1
        return run

    def seen(self) -> dict[str, int]:
        try:
            doc = json.loads(self.seen_file.read_text())
        except (OSError, ValueError):
            return {}
        return doc if isinstance(doc, dict) else {}

    def remember(self, done: dict[str, int]) -> None:
        fresh = self.seen_file.with_suffix(".tmp")
        fresh.write_text(json.dumps({**self.seen(), **done}))
        fresh.replace(self.seen_file)


def apply(changes: list[dict], state: State, run: str) -> dict:
    """Write each change that still starts from the value the plan read. Journaled first, so a crash loses nothing."""
    result: dict[str, Any] = {"run": run, "written": Counter(), "moved_on": [], "failed": []}
    for c in changes:
        label = f"{c['kind']} {c['id'][:12]}"
        try:
            if (now := current(c)) != c["before"]:
                result["moved_on"].append(c)
                continue
            state.note(run, c)
            write(c, now, c["after"])
            result["written"][c["kind"]] += 1
        except A.ObserveUpstream as e:
            result["failed"].append((c, f"{label}: {e}"))
    return result


def undo_plan(run: str, state: State) -> tuple[list[dict], list[str]]:
    """(the changes that put a run back, newest first, and what cannot be put back)."""
    rows = [r for r in state.rows() if r["run"] == run]
    if not rows:
        raise EnrichError(f"no run {run} in {state.journal}: --runs lists them")
    back, kept = [], []
    for r in reversed(rows):
        label = f"{r['kind']} {r['id'][:12]}"
        if current(r) != r["after"]:
            kept.append(f"{label}: changed since, left alone")
        elif r["kind"] == "project" and r["before"] is None:
            kept.append(f"{label}: agents-observe cannot take a project away, it stays in {r['after']}")
        else:
            # A session with no name shows as the start of its id, and an empty name is refused: write that.
            before = r["id"][:8] if r["kind"] == "title" and not r["before"] else r["before"]
            back.append({"kind": r["kind"], "session": r["session"], "id": r["id"], "before": r["after"], "after": before})
    return back, kept


# ---- the command ---------------------------------------------------------------------------------------------
def shown(value: Any) -> str:
    if isinstance(value, dict):
        return ", ".join(f"{k}={shown(v)}" for k, v in value.items())
    if isinstance(value, list):
        return " ".join(map(str, value))
    return "(none)" if value in (None, "") else str(value)


def report(changes: list[dict], full: bool) -> None:
    for kind, what in KINDS.items():
        rows = [c for c in changes if c["kind"] == kind]
        if not rows:
            continue
        print(f"\n{len(rows)} {what}")
        for c in rows if full else rows[:SHOWN]:
            print(f"  {c['id'][:8]}  {shown(c['before'])}  ->  {shown(c['after'])}")
        if not full and len(rows) > SHOWN:
            print(f"  … {len(rows) - SHOWN} more (--full)")


def emptied(changes: list[dict], window: str) -> list[str]:
    """Projects that lose their last session. Only a plan over the whole store can say."""
    if window != "all":
        return []
    left = Counter(c["before"] for c in changes if c["kind"] == "project" and c["before"])
    return sorted(p["slug"] for p in A._dicts(A.fetch("/projects")) if left[p["slug"]] >= (p.get("sessionCount") or 0) > 0)


def run_apply(changes: list[dict], state: State) -> tuple[dict, int]:
    done = apply(changes, state, state.new_run())
    counts = ", ".join(f"{n} {k}" for k, n in sorted(done["written"].items())) or "nothing"
    print(f"wrote {counts}" + (f" (run {done['run']}; undo: tools/observe_enrich.py --undo {done['run']} --apply)"
                               if done["written"] else ""))
    if done["moved_on"]:
        print(f"{len(done['moved_on'])} left alone: the value changed after it was read")
    for _, why in done["failed"]:
        print(f"failed: {why}", file=sys.stderr)
    return done, 1 if done["failed"] else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--window", default="24h", help="how far back a session's last activity may lie (default 24h)")
    ap.add_argument("--parts", default=",".join(DEFAULT_PARTS), help=f"any of {','.join(PARTS)}")
    ap.add_argument("--apply", action="store_true", help="write; without it nothing is written")
    ap.add_argument("--changed", action="store_true", help="with --apply: skip sessions quiet since the last such run")
    ap.add_argument("--undo", metavar="RUN", help="put a run back (a preview without --apply)")
    ap.add_argument("--runs", action="store_true", help="list the runs that wrote")
    ap.add_argument("--full", action="store_true", help="print every change")
    ap.add_argument("--json", action="store_true", help="print the plan as JSON and write nothing")
    args = ap.parse_args(argv)
    parts = {p.strip() for p in args.parts.split(",") if p.strip()}
    if unknown := parts - set(PARTS):
        ap.error(f"unknown part: {', '.join(sorted(unknown))} (use {', '.join(PARTS)})")
    if args.window not in ("24h", "7d", "30d", "all"):
        ap.error("--window is 24h, 7d, 30d or all")
    if args.apply and args.json or args.changed and not args.apply:
        ap.error("--json only previews, and --changed needs --apply")
    state = State()
    try:
        if args.runs:
            runs: dict[str, Counter] = {}
            for r in state.rows():
                runs.setdefault(r["run"], Counter())[r["kind"]] += 1
            for run, kinds in sorted(runs.items(), reverse=True):
                print(run, ", ".join(f"{n} {k}" for k, n in sorted(kinds.items())))
            return 0
        if args.undo:
            back, kept = undo_plan(args.undo, state)
            report(back, args.full)
            if kept:
                print(f"\n{len(kept)} cannot be put back")
            for why in kept if args.full else kept[:SHOWN]:
                print(f"  {why}")
            if not args.full and len(kept) > SHOWN:
                print(f"  … {len(kept) - SHOWN} more (--full)")
            if not args.apply:
                print("\nA preview: nothing was written. Add --apply to put these back.")
                return 0
            with state:
                return run_apply(back, state)[1]
        if not args.apply:
            doc = plan(args.window, parts)
            if args.json:
                print(json.dumps({k: v for k, v in doc.items() if k != "done"}, ensure_ascii=False, indent=2))
                return 0
            report(doc["changes"], args.full)
            for why in doc["failed"]:
                print(f"not read: {why}", file=sys.stderr)
            if empty := emptied(doc["changes"], args.window):
                print(f"\nleft with no session: {', '.join(empty)} (this never deletes a project)")
            print(f"\nA preview of {doc['sessions']} sessions: nothing was written. Add --apply to write.")
            return 0
        with state:
            doc = plan(args.window, parts, state.seen() if args.changed else None)
            done, code = run_apply(doc["changes"], state)
            again = {c["session"] for c in done["moved_on"]} | {c["session"] for c, _ in done["failed"]}
            state.remember({k: v for k, v in doc["done"].items() if k not in again})
            for why in doc["failed"]:
                print(f"not read: {why}", file=sys.stderr)
            return 1 if doc["failed"] else code
    except ConnectionError as e:
        print(f"agents-observe is not reachable at {A.observe_url()}: {e}", file=sys.stderr)
        return 1
    except (EnrichError, A.ObserveError) as e:
        print(f"observe-enrich: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
