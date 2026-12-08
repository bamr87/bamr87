"""ux_tools — the UX harness on the fleet MCP server (../ux/README.md).

Two read-only tools that let an agent in a Claude Code session work a console page the way a person
sees it, beside the page tools (page_attach, page_snapshot, page_navigate, page_highlight):

  ux_audit  walk the console's nav pages in a headless browser (../ux/audit.mjs) and return the ranked
            findings — navigation, organization, ui — instead of one long page outline per page.
  ux_hmr    which page modules reload the whole tab when edited (../ux/hmr.mjs): a reload ends the
            session paired with that tab, so an agent batches those edits and makes the rest live.

Both run Node in this process's machine. A Claude Code session inside a Flatpak sandbox (the editor's
own) has no `node`, so `node_argv` reaches the host's through `flatpak-spawn --host`; FLEET_UX_NODE
names one by hand. Neither tool writes anything but its report, under the user cache.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
from types import SimpleNamespace
from typing import Any, Literal

from mcp.server.mcpserver.exceptions import ToolError

UX_DIR = Path(__file__).resolve().parents[1] / "ux"
WEB_SRC = Path(__file__).resolve().parents[1] / "web" / "src"
CONTRACT = Path(__file__).resolve().parents[3] / "docs" / "specs" / "FRONTEND.contract.yml"
DEFAULT_BASE = "http://127.0.0.1:5173"
AUDIT_TIMEOUT_S = 480   # the whole nav (about 50 pages) takes 2–3 minutes, in every layout about 3; one route a few seconds
HMR_TIMEOUT_S = 60
FINDINGS_MAX = 100
SEVERITY_RANK = {"crit": 3, "warn": 2, "info": 1}


def node_argv(env: dict[str, str] | None = None, flatpak: bool | None = None) -> list[str]:
    """The argv that starts Node from this process: FLEET_UX_NODE, `node` on PATH, or the host's through flatpak-spawn."""
    env = os.environ if env is None else env
    if env.get("FLEET_UX_NODE"):
        return shlex.split(env["FLEET_UX_NODE"])
    found = shutil.which("node", path=env.get("PATH"))
    if found:
        return [found]
    in_flatpak = Path("/.flatpak-info").exists() if flatpak is None else flatpak
    if in_flatpak and shutil.which("flatpak-spawn", path=env.get("PATH")):
        home = env.get("HOME", "")
        return ["flatpak-spawn", "--host", "env", f"PATH={home}/.local/bin:/usr/local/bin:/usr/bin:/bin",
                f"FLEET_UX_HOME={ux_home(env)}", "node"]
    raise ToolError("no Node to run the UX harness: install Node (it runs the console's web build too), "
                    "or set FLEET_UX_NODE to the command that starts it")


def ux_home(env: dict[str, str] | None = None) -> Path:
    """Where the harness keeps its reports, its history and the dev server's log: the user cache, never the repository."""
    env = os.environ if env is None else env
    # Not XDG_CACHE_HOME: a Flatpak sandbox points it inside the sandbox, while the audit runs on the host
    # (flatpak-spawn) and would write its history somewhere this process never reads (seen 2026-12-02).
    return Path(env.get("FLEET_UX_HOME") or Path(env.get("HOME") or Path.home()) / ".cache" / "fleet-ux")


def contract_json(env: dict[str, str] | None = None) -> str:
    """The UX contract (docs/specs/FRONTEND.contract.yml) written as JSON for the audit, which has no YAML reader."""
    import yaml  # the hub's baseline dependency; imported here so the module loads without it in tests that stub it

    out = ux_home(env) / "contract.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))), encoding="utf-8")
    return str(out)


def compact(report: dict, severity: str = "", limit: int = 40, path: str = "") -> dict:
    """The audit as an agent needs it: counts, one line per page, and the findings at or above `severity`, worst first."""
    floor = SEVERITY_RANK.get(severity, 0)
    kept = [f for f in report.get("findings") or [] if SEVERITY_RANK.get(f.get("severity"), 0) >= floor]
    limit = max(1, min(int(limit), FINDINGS_MAX))
    pages = []
    for p in report.get("pages") or []:
        facts = p.get("facts") or {}
        scroll = facts.get("scroll") or {}
        screens = round(scroll["height"] / scroll["viewport"], 1) if scroll.get("viewport") else None
        pages.append({"route": p.get("route"), "label": p.get("label"), "section": p.get("section"), "ms": p.get("ms"),
                      "h1": (facts.get("h1") or [None])[0], "screens": screens,
                      "controls": (facts.get("controls") or {}).get("total"), "error": p.get("error")})
    return {
        "schema": report.get("schema"), "base": report.get("base"), "generated": report.get("generated"),
        "viewport": report.get("viewport"), "counts": report.get("counts"), "pages": pages,
        "findings": [{**f, "detail": str(f.get("detail") or "")[:300]} for f in kept[:limit]],
        "more": max(0, len(kept) - limit), "report": path,
        "norms": [{k: n.get(k) for k in ("id", "status", "verdict", "findings")} for n in (report.get("evaluation") or {}).get("norms") or []],
        "stories": [{k: st.get(k) for k in ("id", "want", "verdict")} for st in (report.get("evaluation") or {}).get("stories") or []],
        "trend": report.get("trend"),
        "next": "Fix the worst first; ux_hmr says which files reload the tab (batch those); "
                "re-run ux_audit with routes= the pages you changed.",
    }


def _run(argv: list[str], timeout: int) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as e:
        raise ToolError(f"the UX harness ran past {timeout}s: pass routes= for fewer pages") from e
    except OSError as e:
        raise ToolError(f"could not start the UX harness: {e}") from e


LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def base_allowed(base: str) -> str | None:
    """Why `base` may not be audited, or None when it may: plain http only to this machine, https to a host.

    Judged on the parsed URL, never its first characters: a prefix test passed `http://127.0.0.1.evil.test`,
    `http://localhost.evil.test` and `http://localhost@evil.test` (whose host is evil.test) — the AI review of
    #1069. A user part is refused outright: it is how a URL that reads as local points elsewhere.
    """
    try:
        parts = urlsplit(base)
        _ = parts.port  # raises on a port that is not a number in range
    except ValueError:
        return f"not a URL with a valid port: {base!r}"
    host = (parts.hostname or "").lower()
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return f"a URL with a user part is refused (its host is {host or 'unclear'}): {base!r}"
    if parts.scheme == "http" and host in LOOPBACK_HOSTS:
        return None
    if parts.scheme == "https" and host:
        return None
    return f"base must be a loopback dev server or console (http://127.0.0.1, localhost or ::1), or an https site: {base!r}"


def audit(routes: str = "", base: str = "", viewport: str = "desktop", severity: str = "", limit: int = 40,
          env: dict[str, str] | None = None, run: Any = _run) -> dict:
    """Run ../ux/audit.mjs and return its compact report (the tool's body, apart from the MCP decorator)."""
    env = os.environ if env is None else env
    base = (base or env.get("FLEET_UX_BASE") or DEFAULT_BASE).rstrip("/")
    refused = base_allowed(base)
    if refused:
        raise ToolError(refused)
    only = ",".join(r.strip() for r in routes.split(",") if r.strip().startswith("/"))
    argv = [*node_argv(env), str(UX_DIR / "audit.mjs"), "--json", "--base", base, "--viewport", viewport,
            "--contract", contract_json(env)]
    if only:
        argv += ["--only", only]
    done = run(argv, AUDIT_TIMEOUT_S)
    lines = [ln for ln in (done.stdout or "").splitlines() if ln.startswith("{")]
    if done.returncode == 2 or not lines:
        tail = (done.stderr or done.stdout or "").strip()[-600:]
        hint = "start the page first (`tools/dash ux serve`), or run `tools/dash ux setup` once" if "ECONNREFUSED" in tail or "playwright" in tail.lower() else ""
        raise ToolError(f"the UX audit did not run: {tail or 'no output'}" + (f" — {hint}" if hint else ""))
    report = json.loads(lines[-1])
    return compact(report, severity=severity, limit=limit, path=str(report.get("out") or ""))


def hmr(filter: str = "", env: dict[str, str] | None = None, run: Any = _run) -> dict:
    """Run ../ux/hmr.mjs over the page's source and return the modules an edit would reload the tab for."""
    # The paths go in as arguments, never into the script's text.
    script = ("const [mod, src] = process.argv.slice(1);"
              "const { hmrReport } = await import(mod);"
              "console.log(JSON.stringify(hmrReport(src)));")
    done = run([*node_argv(env), "--input-type=module", "-e", script, (UX_DIR / "hmr.mjs").as_uri(), str(WEB_SRC)], HMR_TIMEOUT_S)
    if done.returncode != 0:
        raise ToolError(f"the hot-swap lint did not run: {(done.stderr or '').strip()[-400:]}")
    modules = [m for m in json.loads(done.stdout.strip().splitlines()[-1]) if filter in m["file"]]
    return {"modules": modules, "count": len(modules),
            "why": "a .tsx module that exports anything but components is reloaded whole on edit, and a reload "
                   "ends the session paired with that tab: batch those edits, or move the helper to a .ts module first"}


def history(base: str = "", limit: int = 10, env: dict[str, str] | None = None) -> dict:
    """The audit's run history (newest last): per run its counts, norm and story verdicts, and what changed since the run before."""
    path = ux_home(env) / "history.jsonl"
    rows = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue  # a torn line from an interrupted write
    if base:
        rows = [r for r in rows if r.get("base", "").startswith(base.rstrip("/"))]
    limit = max(1, min(int(limit), 50))
    shown = []
    for i, r in enumerate(rows[-limit:]):
        before = next((p for p in reversed(rows[: len(rows) - limit + i]) if p.get("key") == r.get("key")), None) if len(rows) > limit else \
            next((p for p in reversed(rows[:i]) if p.get("key") == r.get("key")), None)
        sig_now, sig_then = set(r.get("signatures") or []), set((before or {}).get("signatures") or [])
        shown.append({k: r.get(k) for k in ("at", "base", "viewport", "routes", "pages", "git", "counts", "ms", "norms", "stories", "report")}
                     | {"new": sorted(sig_now - sig_then) if before else None, "fixed": sorted(sig_then - sig_now) if before else None})
    return {"runs": shown, "total": len(rows), "path": str(path)}


DEV_LOG_TAIL = 400  # lines of the dev server's log read for its recent events


def dev(port: int = 5173, events: int = 12, env: dict[str, str] | None = None) -> dict:
    """The live loop: is a `dash ux serve` dev server up on `port`, and what did its last edits do (hot-swap or reload)."""
    import urllib.request

    url = f"http://127.0.0.1:{int(port)}/"
    try:
        with urllib.request.urlopen(url, timeout=3) as r:  # noqa: S310 (loopback only)
            up = r.status == 200
    except OSError:
        up = False
    log = ux_home(env) / "dev" / f"{int(port)}.log"
    recent = []
    if log.exists():
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines()[-DEV_LOG_TAIL:]:
            if "hmr update" in line:
                recent.append({"kind": "hot-swap", "line": line.strip()[-200:]})
            elif "page reload" in line:
                recent.append({"kind": "reload", "line": line.strip()[-200:]})
            elif "Could not Fast Refresh" in line or "error" in line.lower():
                recent.append({"kind": "warning", "line": line.strip()[-200:]})
    recent = recent[-max(1, min(int(events), 50)):]
    return {"url": url, "up": up, "log": str(log) if log.exists() else None, "events": recent,
            "reloads": sum(1 for e in recent if e["kind"] == "reload"),
            "note": "a reload ends the session paired with the tab: re-pair (page_attach) after one" if any(e["kind"] == "reload" for e in recent) else ""}


def register(mcp: Any, call: Any, kit: SimpleNamespace) -> None:
    """Add the UX harness's tools to `mcp`. `kit.READ` is server.py's read-only annotation."""

    @mcp.tool(annotations=kit.READ)
    def ux_audit(routes: str = "", base: str = "", viewport: Literal["desktop", "assistant", "mobile", "all"] = "desktop",
                 severity: Literal["", "crit", "warn", "info"] = "", limit: int = 40) -> Any:
        """Audit the console's pages as a person meets them, in ONE call: a headless browser opens every page of
        the nav (or `routes`), reads each as facts and returns the findings ranked worst first, each with its
        category (navigation: can a person find and recognise where they are; organization: is the important
        part reachable; ui: does every control say what it is), the page, and the evidence. `pages` is one line
        per page (its heading, how many screens tall, how many controls, how long it took). Start here before
        reading pages one by one with page_snapshot; it never clicks or types, and the Terminal page is never
        opened. A whole walk takes 2–3 minutes; pass routes= the pages you changed to re-check them in seconds.
        viewport=all judges each page at the desktop's width, with the docked assistant's space taken from it and at a
        phone's: use it after a layout change. Read-only: it writes only its report under the user cache."""
        return call(lambda: audit(routes=routes, base=base, viewport=viewport, severity=severity, limit=limit))

    @mcp.tool(annotations=kit.READ)
    def ux_hmr(filter: str = "") -> Any:
        """Which console page modules reload the whole browser tab when edited, instead of being hot-swapped: a
        .tsx file that exports anything but components (a helper, a hook, a constant). A reload ends the
        session paired with that tab (page_attach), so before editing a page live, check it here, and batch
        the edits that reload or move the helper out first. `filter` keeps the modules whose path holds it.
        Read-only."""
        return call(lambda: hmr(filter=filter))

    @mcp.tool(annotations=kit.READ)
    def ux_history(base: str = "", limit: int = 10) -> Any:
        """The UX audit's run history, oldest to newest: each run's counts, its verdict on every norm and user story
        of docs/specs/FRONTEND.contract.yml, and which findings are new or fixed since the run before it with the same
        base, viewport and routes. Use it to show whether a session made the console better and to spot a norm
        that regressed. `base` keeps the runs against one page. Read-only: it reads the history file ux_audit writes."""
        return call(lambda: history(base=base, limit=limit))

    @mcp.tool(annotations=kit.READ)
    def ux_dev(port: int = 5173, events: int = 12) -> Any:
        """The live editing loop: whether the `tools/dash ux serve` dev server answers on `port`, and its recent
        events from its log — `hot-swap` (an edit landed in place), `reload` (the tab reloaded, which ends the
        session paired with it: page_attach again), `warning` (why a module could not be hot-swapped). Check it
        after each edit you want a person to watch. Read-only."""
        return call(lambda: dev(port=port, events=events))
