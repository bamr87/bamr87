#!/usr/bin/env python3
"""
games — the fleet's games registry and the weekly game rotation.

The repo-evolution loop improves one REPOSITORY per pass. In a repository that
holds games that unit is too coarse: "improve godotgo" lands on whichever game
the agent happens to open, and the rest never get a turn. This module gives the
loop a second, finer unit — the GAME — without a second loop:

  * `_data/games.yml` is the registry: for every repository that holds games,
    where a game lives, how it is verified, which of its own documents an agent
    must read first, and the list of its games;
  * `pick()` is the rotation: one game per repository per ISO week, in registry
    order, so every game comes round and two runs in one week agree;
  * `render_focus()` is the section the evolution planner (evolution.py) adds to
    that repository's brief: this week's game, its documents, its gate, and
    what one pass on a game should be.

Deterministic and offline. The planner runs in CI on a hub checkout that has no
submodules, so the games are LISTED here rather than discovered there;
`--check` compares the lists with whatever submodules are checked out and
`--refresh` rewrites them from those checkouts.

    dash-gen games                 the rotation: this week and the weeks after
    dash-gen games --json          the same, as data (the console's plan op)
    dash-gen games --check         registry problems fail; checkout drift warns
    dash-gen games --refresh       rewrite each `games:` list from its checkout

Docs: docs/GAME-EVOLUTION.md · tests: test_games.py (no network, no pytest).
"""

from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import re
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
GAMES_DEFAULT = REPO_ROOT / "_data" / "games.yml"
REGISTRY_DEFAULT = REPO_ROOT / "_data" / "projects.yml"

SCHEMA = "games/v1"
# A game's name becomes a path component and a shell argument in the brief.
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
REQUIRED = ("project", "kind", "path", "gate", "docs", "games")
PLACEHOLDER = "{game}"


# --------------------------------------------------------------------------- #
# registry
# --------------------------------------------------------------------------- #
def load(path: Path | str = GAMES_DEFAULT) -> dict:
    """The registry as data; a missing file is an empty registry, not an error —
    the evolution planner must still plan when nobody has declared any games."""
    path = Path(path)
    if not path.exists():
        return {"schema": SCHEMA, "repos": []}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    data.setdefault("repos", [])
    return data


def entry_for(data: dict | None, project: str) -> dict | None:
    """The registry entry for a project (by registry name), if it holds games."""
    for entry in (data or {}).get("repos") or []:
        if entry.get("project") == project and entry.get("games"):
            return entry
    return None


def problems(data: dict, project_names: set[str] | None = None) -> list[str]:
    """Everything wrong with the registry itself. `project_names` (the names in
    _data/projects.yml) adds the cross-check that every entry names a real project."""
    out: list[str] = []
    if data.get("schema") != SCHEMA:
        out.append(f"schema is {data.get('schema')!r}, expected {SCHEMA!r}")
    seen: set[str] = set()
    for i, entry in enumerate(data.get("repos") or []):
        project = entry.get("project")
        where = f"repos[{i}] ({project or '?'})"
        for key in REQUIRED:
            if not entry.get(key):
                out.append(f"{where}: missing `{key}`")
        if project in seen:
            out.append(f"{where}: project listed twice")
        seen.add(project)
        if project_names is not None and project and project not in project_names:
            out.append(f"{where}: not a project in the registry (_data/projects.yml)")
        games = entry.get("games") or []
        for name in games:
            if not isinstance(name, str) or not NAME_RE.match(name):
                out.append(f"{where}: game name {name!r} must match {NAME_RE.pattern}")
        if len(set(games)) != len(games):
            out.append(f"{where}: a game is listed twice")
        if not isinstance(entry.get("docs") or [], list):
            out.append(f"{where}: `docs` must be a list of paths")
        # A repository with several games must say which one a path or a gate is for.
        if len(games) > 1 and PLACEHOLDER not in str(entry.get("path") or ""):
            out.append(f"{where}: `path` needs {PLACEHOLDER} when the repository holds several games")
    return out


# --------------------------------------------------------------------------- #
# rotation
# --------------------------------------------------------------------------- #
def week_number(day: dt.date) -> int:
    """A counter that rises by one each ISO week, so the rotation steps once a
    week and a run on Monday and a dispatch on Thursday pick the same game."""
    # 0001-01-01 is a Monday, so this counts whole Monday-to-Sunday weeks and
    # does not skip a step where an ISO year has 52 weeks instead of 53.
    return (day.toordinal() - 1) // 7


def pick(entry: dict, day: dt.date, game: str | None = None) -> dict:
    """This run's game for one repository: `game` when the operator named one
    (KeyError if the repository has no such game), otherwise the rotation's."""
    games = list(entry["games"])
    if game:
        if game not in games:
            raise KeyError(f"{entry['project']} has no game {game!r} (it has: {', '.join(games)})")
        index = games.index(game)
    else:
        index = week_number(day) % len(games)
    name = games[index]
    fill = lambda text: str(text).replace(PLACEHOLDER, name)  # noqa: E731
    return {
        "project": entry["project"],
        "kind": entry["kind"],
        "game": name,
        "index": index,
        "count": len(games),
        "path": fill(entry["path"]),
        "gate": fill(entry["gate"]),
        "docs": [fill(d) for d in entry.get("docs") or []],
        "others": [g for g in games if g != name],
        "chosen": bool(game),
    }


def render_focus(chosen: dict, operator_focus: bool = False) -> str:
    """The brief section for a repository that holds games (evolution.py adds it
    under its own heading). It narrows the pass to ONE game and says what a pass
    on a game is, in the goals' own vocabulary, so the hard rules in the
    workflow prompt (surgical, draft-only, lanes) still hold unchanged.
    `operator_focus`: the brief carries one, and a dispatch can name a game only
    there, so the rotation's pick gives way to it."""
    docs = "\n".join(f"  - `{d}`" for d in chosen["docs"]) or "  - _(none declared)_"
    turn = ("the operator chose it for this run" if chosen["chosen"] else
            f"game {chosen['index'] + 1} of {chosen['count']} in the weekly rotation")
    others = ", ".join(f"`{g}`" for g in chosen["others"]) or "none"
    return "\n".join([
        f"This repository holds {chosen['count']} game(s), and each pass takes ONE. This run's game is "
        f"**{chosen['game']}** at `{chosen['path']}` ({turn}).",
        "",
        *(["- **The operator focus above wins.** If it asks for work on another of this repository's games, that "
           "game is this run's game instead: read everything below for it (its directory, documents and gate "
           f"follow the same pattern), and count {chosen['game']} among the games that are not this run's.", ""]
          if operator_focus and chosen["others"] and not chosen["chosen"] else []),
        "- **Read first**, whichever of these exist. They are the game's own rules and they override the "
        "general goals below:",
        docs,
        f"- **Gate:** `{chosen['gate']}` is what decides whether this game still works. Run it if this "
        "environment can. It may lack the game's engine or the permission to run that script; when it does, "
        "say exactly that under Verification, list what you ran instead, and note that the pull request's "
        "own CI runs the gate. Never report a gate as passed that you did not run.",
        "- **What a pass on a game is:** ONE small, complete improvement to this game, with the test that "
        "proves it. Choose, in this order: a direction the game's own contributing document lists under "
        "where it should go next (take the smallest one, and say which); a bug you can reproduce; behaviour "
        "that exists but no test holds; a document that no longer matches the code. Then update the game's "
        "documents so they still describe it, and regenerate anything the game says is generated.",
        "- **Stay in the game.** Change its own directory, plus shared code only when the game's documents "
        "send you there and the repository's gate for that shared code also passes.",
        f"- **Not this run:** {others}. They come round on later weeks; list what you noticed about them "
        "under Not done instead of touching them.",
        "- **Nothing worth doing is a valid result.** A game is better left alone than changed for the sake "
        "of a diff.",
    ])


# --------------------------------------------------------------------------- #
# checkouts
# --------------------------------------------------------------------------- #
def submodule_dir(project: str, registry: list[dict], root: Path = REPO_ROOT) -> Path | None:
    for row in registry:
        if row.get("name") == project and row.get("submodule_path"):
            return root / row["submodule_path"]
    return None


def discover(entry: dict, checkout: Path | None) -> list[str] | None:
    """The games a checkout actually holds, by the entry's `discover` glob (the
    game is the directory holding each match). None when there is nothing to
    compare with: no glob declared, or the submodule is not checked out."""
    pattern = entry.get("discover")
    if not pattern or checkout is None or not checkout.is_dir() or not any(checkout.iterdir()):
        return None
    found = {Path(match).parent.name for match in glob.glob(str(checkout / pattern))}
    return sorted(found)


def drift(data: dict, registry: list[dict], root: Path = REPO_ROOT) -> list[str]:
    """Where a `games:` list and its checkout disagree. Warnings, never failures:
    a working tree is whatever branch somebody left it on."""
    out: list[str] = []
    for entry in data.get("repos") or []:
        found = discover(entry, submodule_dir(entry.get("project", ""), registry, root))
        if found is None:
            continue
        listed = set(entry.get("games") or [])
        for name in sorted(set(found) - listed):
            out.append(f"{entry['project']}: `{name}` is in the checkout but not in games.yml")
        for name in sorted(listed - set(found)):
            out.append(f"{entry['project']}: `{name}` is in games.yml but not in the checkout")
    return out


def refresh(path: Path, registry: list[dict], root: Path = REPO_ROOT) -> tuple[list[str], list[str]]:
    """Rewrite each `games:` list from its checkout, keeping every other line of
    the file (comments included) and the rotation order: what is gone is dropped
    and what is new goes last. Returns (what changed, what could not be)."""
    data = load(path)
    text = path.read_text(encoding="utf-8")
    changed: list[str] = []
    failed: list[str] = []
    for entry in data.get("repos") or []:
        found = discover(entry, submodule_dir(entry.get("project", ""), registry, root))
        listed = entry.get("games") or []
        if found is None or found == sorted(listed):
            continue
        if not found:
            failed.append(f"{entry['project']}: no `{entry['discover']}` in its checkout (another branch?), list kept")
            continue
        names = [g for g in listed if g in found] + [g for g in found if g not in listed]
        # never past the next entry: its list is another repository's
        block = re.compile(
            r"(- project: " + re.escape(entry["project"]) + r"[ \t]*(?:#.*)?\n(?:(?!\s*- project: ).*\n)*?[ \t]+games: )\[[^\]]*\]")
        text, n = block.subn(lambda m: m.group(1) + "[" + ", ".join(names) + "]", text, count=1)
        if n:
            changed.append(f"{entry['project']}: {len(names)} game(s)")
        else:
            failed.append(f"{entry['project']}: its `games:` is not a one-line [a, b] list, edit it by hand: {', '.join(names)}")
    if changed:
        path.write_text(text, encoding="utf-8")
    return changed, failed


# --------------------------------------------------------------------------- #
# the rotation as a table
# --------------------------------------------------------------------------- #
def schedule(data: dict, day: dt.date, weeks: int = 4) -> list[dict]:
    rows = []
    for entry in data.get("repos") or []:
        if not entry.get("games"):
            continue
        ahead = [pick(entry, day + dt.timedelta(weeks=w))["game"] for w in range(weeks)]
        rows.append({
            "project": entry["project"], "kind": entry["kind"], "count": len(entry["games"]),
            "this_week": ahead[0], "next": ahead[1:], "gate": pick(entry, day)["gate"],
            # every game takes one pass per `count` weeks
            "weeks_per_cycle": len(entry["games"]),
        })
    return rows


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--games", default=str(GAMES_DEFAULT), metavar="PATH",
                        help="the games registry (default _data/games.yml)")
    parser.add_argument("--registry", default=str(REGISTRY_DEFAULT), metavar="PATH",
                        help="project registry (default _data/projects.yml)")
    parser.add_argument("--date", default="", metavar="YYYY-MM-DD",
                        help="plan as of this day (default today, UTC)")
    parser.add_argument("--weeks", type=int, default=4, metavar="N",
                        help="how many weeks of the rotation to show (default 4)")
    parser.add_argument("--json", action="store_true", help="print the rotation as JSON")
    parser.add_argument("--check", action="store_true",
                        help="validate the registry (problems exit 1; checkout drift only warns)")
    parser.add_argument("--refresh", action="store_true",
                        help="rewrite each `games:` list from its checked-out submodule")
    parser.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    path = Path(args.games)
    data = load(path)
    registry = yaml.safe_load(Path(args.registry).read_text(encoding="utf-8")) or []
    day = dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(dt.timezone.utc).date()

    if args.refresh:
        changed, failed = refresh(path, registry)
        for line in changed or ([] if failed else ["nothing to refresh"]):
            print(f"  {line}")
        for line in failed:
            sys.stderr.write(f"  ✗ {line}\n")
        if failed:
            return 1
        data = load(path)

    found = problems(data, {row.get("name") for row in registry})
    warnings = drift(data, registry)
    if args.check:
        for line in found:
            print(f"  ✗ {line}")
        for line in warnings:
            print(f"  ! {line}")
        total = sum(len(e.get("games") or []) for e in data.get("repos") or [])
        print(f"games registry: {len(data.get('repos') or [])} repositories, {total} games, "
              f"{len(found)} problem(s), {len(warnings)} checkout difference(s)")
        return 1 if found else 0
    if found:
        for line in found:
            sys.stderr.write(f"  ✗ {line}\n")
        return 1

    rows = schedule(data, day, max(1, args.weeks))
    if args.json:
        print(json.dumps({"date": day.isoformat(), "week": week_number(day), "repos": rows},
                         separators=(",", ":")))
        return 0
    year, week, _ = day.isocalendar()
    print(f"Game rotation — week {year}-W{week:02d} (one game per repository per week)")
    for row in rows:
        then = " → ".join(row["next"]) or "—"
        print(f"  {row['project']:<16} {row['this_week']:<18} then {then}")
        print(f"  {'':<16} {row['count']} game(s), one full cycle every {row['weeks_per_cycle']} week(s)"
              f" · gate: {row['gate']}")
    for line in warnings:
        sys.stderr.write(f"  ! {line}\n")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_arguments(p)
    raise SystemExit(run(p.parse_args()))
