"""
File: tools/jev/decide/skills.py
Description: Which registered skill or command fits a request. The catalogue is what the
             repository already ships: the `name` and `description` of every
             `.claude/skills/*/SKILL.md` and `.claude/commands/**/*.md`, so a new skill is
             routable the day it lands. A match is one of three, strongest first: the
             request names the skill; it contains a phrase the description puts in
             quotes; or it contains one of the CUES below, the words people really used
             for that skill. Scoring shared words against the descriptions was tried and
             dropped: on 216 real requests it was wrong more often than right
             (docs/JEV.md, "How it was tested"). A wrong suggestion is read by the agent
             on every later turn and a missed one costs nothing, so when in doubt: none.
Usage: Router(load(root)).match("why is the drift gate red?")
Dependencies: the standard library only: the hook runs on whatever python3 is on PATH.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

_FRONT = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.S)
_DESCRIPTION = re.compile(r"^description:[ \t]*(.+?)(?=\n[A-Za-z_-]+:|\Z)", re.S | re.M)
_QUOTED = re.compile(r"[\"“]([^\"”]{6,80})[\"”]")
#: What people wrote when a skill was the right one, for the skills whose own description does not say it that
#: way. Each name must be a registered skill (tools/test_jev_decide.py holds that); keep a cue only while the
#: replay shows it right more often than wrong.
CUES: dict[str, re.Pattern[str]] = {name: re.compile(rx, re.I) for name, rx in {
    "future-features": r"\bbacklog (?:item|feature|entry)\b|\badd (?:this|it|an?) (?:as )?(?:an? )?(?:epic|roadmap)\b"
                       r"|\b(?:to|on) the (?:roadmap|backlog)\b",
    "new-project": r"\b(?:build|create|initiali[sz]e|start|restore (?:it|this) into) (?:me )?a new (?:repo|project)\b",
    "register-project": r"\bregister (?:it|this|them|the repo) (?:in|with) the (?:hub|dash|registry)\b",
    "ux-evolve": r"\b(?:improve|update|replace|redesign)\b[^.\n]{0,40}\b(?:tab|page|sidebar|layout)\b|\bui ?/ ?ux\b|\b(?:explore|walk ?through) the (?:console|ui)\b|\bui spacing\b",
    "verify-feature": r"\bvisual evidence\b|\b(?:validate|verify)\b[^.\n]{0,80}\b(?:console|browser"
                      r"|frontend|locally|every (?:page|repo)|all the pages)\b|\brun it locally\b[^.\n]{0,40}\bvalidate\b",
    "drift-report": r"\bdrift[- ](?:gate|check)\b[^.\n]{0,40}\b(?:fail|red|broke)",
    "issue-pipeline": r"\btriage (?:the |all |these |open )?issues?\b|\bissue (?:queue|backlog)\b",
    "actions-triage": r"\bactions (?:minutes|cost|usage|bill)\b",
}.items()}
#: Only the start of a message is read: a long paste mentions everything.
HEAD_CHARS = 1200
MAX_SKILLS = 2


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    phrases: tuple[str, ...]


@dataclass(frozen=True)
class Match:
    name: str
    how: Literal["named", "phrase", "cue"]


def _flat(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def load(root: Path) -> list[Skill]:
    """Every skill and command under `root/.claude`, by name; a file with no description is skipped."""
    out: list[Skill] = []
    base = root / ".claude"
    commands = base / "commands"
    files = [(p.parent.name, p) for p in sorted((base / "skills").glob("*/SKILL.md"))]
    files += [(":".join(p.relative_to(commands).with_suffix("").parts), p) for p in sorted(commands.rglob("*.md"))]
    for name, path in files:
        try:
            with path.open(encoding="utf-8", errors="replace") as fh:
                front = _FRONT.match(fh.read(8192))
        except OSError:
            continue
        found = _DESCRIPTION.search(front.group(1)) if front else None
        if not found:
            continue
        text = " ".join(found.group(1).replace('\\"', '"').replace("''", "'").split())
        phrases = tuple(_flat(p) for p in _QUOTED.findall(text.strip("\"'")) if "<" not in p and len(_flat(p).split()) > 1)
        out.append(Skill(name, text, phrases))
    return out


class Router:
    """The catalogue, ready to answer; `match` returns at most MAX_SKILLS, or none."""

    def __init__(self, catalogue: Iterable[Skill]) -> None:
        self.skills = list(catalogue)

    def match(self, text: str) -> list[Match]:
        text = text[:HEAD_CHARS]
        flat, lowered = f" {_flat(text)} ", text.lower()
        named = [Match(s.name, "named") for s in self.skills if _names(s.name, lowered)]
        phrase = [Match(s.name, "phrase") for s in self.skills if any(f" {p} " in flat for p in s.phrases)]
        cue = [Match(s.name, "cue") for s in self.skills if s.name in CUES and CUES[s.name].search(text)]
        return (named or phrase or cue)[:MAX_SKILLS]


def _names(name: str, lowered: str) -> bool:
    """Whether the request says a skill's name: `/name`, or the bare name when it is not an ordinary word."""
    if re.search(rf"(?:^|\s)/{re.escape(name)}(?![\w-])", lowered):
        return True
    return ("-" in name or ":" in name) and bool(re.search(rf"(?<![\w/.-]){re.escape(name)}(?![\w/-])", lowered))
