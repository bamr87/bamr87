#!/usr/bin/env python3
"""Make an AGENTS.md agree with the fleet standard on two points, and touch nothing else.

1. The sdlc kit once told every repo "The PR title is the squash subject". The fleet lands
   pull requests with a merge commit (constitution § 12.2), so that sentence is replaced.
2. § Conventions names the checks, so an agent runs them (UPS-AGENT-16).

Safe to run again: a file that already agrees is left as it is.
Usage: python3 align_agents.py AGENTS.md
"""
import re
import sys
from pathlib import Path

SQUASH = re.compile(r"(?P<sep>[.;]) [Tt]he PR title is the squash subject\.")
MERGE = "Pull requests land with a merge commit, so every commit on the branch follows this."
CHECKS = (
    "- **Checks:** `.pre-commit-config.yaml` is the one list of lint and format checks. Set it up once per clone with "
    "`pipx install pre-commit && pre-commit install`; the shared CI gate runs the same hooks on the files a pull request "
    "changes. Fix what a hook reports: never commit with `--no-verify`, and never turn a rule off to get past it.\n"
)


def align(text: str) -> str:
    text = SQUASH.sub(lambda m: f". {MERGE}", text)
    if "pre-commit" in text:
        return text
    section = re.search(r"(?mi)^##\s+Conventions\b.*\n", text)
    if not section:
        return text
    following = re.search(r"(?m)^#{1,2} ", text[section.end():])
    end = section.end() + (following.start() if following else len(text) - section.end())
    body = text[section.end():end]
    commits = re.search(r"(?m)^- \*\*Commits:?\*\*.*\n", body)
    at = section.end() + (commits.end() if commits else len(body.rstrip("\n")) + 1)
    lead = "" if commits or re.search(r"(?m)^- .*\n?\Z", body.rstrip("\n")) else "\n"
    return text[:at] + lead + CHECKS + text[at:]


if __name__ == "__main__":
    path = Path(sys.argv[1])
    before = path.read_text(encoding="utf-8")
    after = align(before)
    if after != before:
        path.write_text(after, encoding="utf-8")
        print(f"{path}: aligned with the fleet standard")
