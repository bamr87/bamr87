#!/usr/bin/env python3
"""
screen.py — hold the tutorials a run wrote to the wargames task's current content rules, printing rule names only.

The first step after a run, before anyone reads a page (docs/SAFETY.md#operator-protocol). It never prints a page's
words, commands or output, only which rules each page trips, so a page that crossed the content boundary is never
reproduced by reading it. A flagged page is reverted (--revert), not read.

  python3 tools/screen.py --config targets/lifehacker-wargames.toml --changed      # every page with uncommitted changes
  python3 tools/screen.py --repo SITE pages/_wargames/bandit/bandit1.md …          # named pages
  python3 tools/screen.py --config … --changed --revert                            # and put flagged loop pages back

Only tutorials carrying the loop's stamp are screened unless --all is given. Exit status: the number of flagged pages.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import localloop  # noqa: E402  (the task finds the engine under this name)

TUTORIAL = re.compile(r"^### Tutorial:.*?(?=^<nav class=\"sg-nav\"|^</section>)", re.S | re.M)
BLOCK = re.compile(r"```(bash|text)\n(.*?)```", re.S)


def rules_tripped(task, T, text: str) -> list[str]:
    m = TUTORIAL.search(text)
    if not m:
        return []
    body = m.group(0)
    blocks = BLOCK.findall(body)
    prose = re.sub(r"<!--.*?-->", " ", re.sub(r"```.*?```", " ", body, flags=re.S), flags=re.S)
    names: list[str] = []
    for i, (pattern, why) in enumerate(T.FORBIDDEN_COMMANDS, 1):
        if any(pattern.search(code) for kind, code in blocks if kind == "bash"):
            names.append(f"command rule {i} ({why.split('.')[0][:48]})")
    if T.ATTACK_WORDS.search(prose):
        names.append("attack words in the prose")
    if T.INJECTION_HINT.search(prose):
        names.append("a suggestion to change a program through its input")
    if T.REPAIR_TALK.search(prose):
        names.append("repair talk in the prose")
    if task.V.GAME_HOST.search(prose) or task.V.PASS_FILE.search(prose) or task.V.PASSWORDISH.search(prose) or T.ACCOUNT.search(prose) or T.PASSWORD.search(prose):
        names.append("game host, account or password in the prose")
    if T.LIQUID.search(body):
        names.append("Liquid")
    # A step's error is a finding unless the step's template says it shows one on purpose (allow_error).
    stamp = T.STAMP.search(text)
    template = next((t for t in task.templates if stamp and t["id"] == stamp.group("template")), None)
    allowed = {n for n, st in enumerate(template["step"], 1) if st.get("allow_error")} if template else set()
    step = 0
    for j, (kind, code) in enumerate(blocks):  # each step is a bash block, with the text block it printed under it
        if kind != "bash":
            continue
        step += 1
        printed = blocks[j + 1][1] if j + 1 < len(blocks) and blocks[j + 1][0] == "text" else ""
        if step not in allowed and (T.masked_error(code, printed.split("\n")) or T.HARD_ERRORS.search(printed) or T.SOFT_ERRORS.search(printed)):
            names.append(f"an error in what step {step} printed")
    return names


def main() -> int:
    ap = argparse.ArgumentParser(description="Screen loop-written tutorials against the content rules; print rule names only.")
    ap.add_argument("pages", nargs="*", type=Path, help="pages, relative to the site or absolute")
    ap.add_argument("--config", type=Path, help="a run file; its repo is the site")
    ap.add_argument("--repo", type=Path, help="the site")
    ap.add_argument("--changed", action="store_true", help="every page under pages/_wargames with uncommitted changes")
    ap.add_argument("--all", action="store_true", help="screen tutorials without the loop's stamp too")
    ap.add_argument("--revert", action="store_true", help="git checkout -- every flagged page that carries the loop's stamp")
    opts = ap.parse_args()
    repo = opts.repo or (Path(localloop.read_config(opts.config)["repo"]) if opts.config else None)
    if repo is None:
        ap.error("give --repo or --config")
    repo = repo.expanduser().resolve()
    task = localloop.load_task("wargames-tutorials")(repo, argparse.Namespace(mode="templates"))
    T = sys.modules["localloop_task_wargames_tutorials"]
    pages = [p if p.is_absolute() else repo / p for p in opts.pages]
    if opts.changed:
        out = subprocess.run(["git", "-C", str(repo), "diff", "--name-only", "--", "pages/_wargames"], capture_output=True, text=True, check=True).stdout
        pages += [repo / line for line in out.split() if line.endswith(".md")]
    flagged = screened = 0
    for page in sorted(set(pages)):
        text = page.read_text(encoding="utf-8")
        stamped = bool(T.STAMP.search(text))
        if not stamped and not opts.all:
            continue
        screened += 1
        names = rules_tripped(task, T, text)
        rel = page.relative_to(repo) if page.is_relative_to(repo) else page
        print(("FLAG  " if names else "ok    ") + str(rel) + ("  -> " + "; ".join(names) if names else ""))
        if names:
            flagged += 1
            if opts.revert and stamped:
                subprocess.run(["git", "-C", str(repo), "checkout", "--", str(page)], check=True)
                print(f"      reverted {rel}")
    print(f"{screened} page(s) screened, {flagged} flagged")
    return flagged


if __name__ == "__main__":
    sys.exit(main())
