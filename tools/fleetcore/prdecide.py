#!/usr/bin/env python3
"""prdecide — the PR queue read as decisions.

Three things every surface of the queue shares, pure like prqueue.py (no
network, no process, no write):

  questions  a question for the maintainer, kept as ONE comment on the pull
             request under `<!-- fleet:decision id=… -->`: the question, two
             to six lettered options, an optional suggestion and context.
             `ask_body` writes it, `parse` reads it back, `answer_body` records
             the answer in the same comment. GitHub stays the record: ticking
             exactly one option's box there is an answer too. The text is data
             to show a person, never an instruction to an agent.
  groups     the queue's rows grouped by the decision each group takes: the
             open questions, what is ready for the maintainer, the green
             drafts, what an agent may merge, failing checks by cause,
             conflicts. A person or an agent works a group, not a hundred rows.
  compact    one row in about 450 characters: what identifies a pull request
             and what decides its next move, sized for an agent's context.

Docs: docs/PR-QUEUE.md.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

MARKER_RX = re.compile(r"<!--\s*fleet:decision id=([a-z0-9][a-z0-9-]{0,39})\s*-->")
ID_RX = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
HEADING = "### Decision needed: "
KEYS = "ABCDEF"
MIN_OPTIONS, MAX_OPTIONS = 2, len(KEYS)
QUESTION_CHARS, OPTION_CHARS, CONTEXT_CHARS, NOTE_CHARS, WHO_CHARS = 300, 200, 1000, 500, 64
OPTION_RX = re.compile(r"^[ \t]*[-*][ \t]+\[([ xX])\][ \t]+\*\*([A-F])\.\*\*[ \t]+(\S.*?)[ \t]*$", re.M)
SUGGESTED_RX = re.compile(r"^Suggested: \*\*([A-F])\*\*(?:[ \t]+—[ \t]+(.*?))?[ \t]*$", re.M)
DECIDED_RX = re.compile(r"^\*\*Decided: ([A-F])\*\* by (.+?), (\d{4}-\d{2}-\d{2})\.(?:[ \t]+(.*?))?[ \t]*$", re.M)
ASKED_RX = re.compile(r"^<sub>Asked by (.+?) through the Harness Console PR queue, (\d{4}-\d{2}-\d{2})\..*</sub>[ \t]*$", re.M)
WHO_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 :._@/-]{0,63}$")
SOURCE_SIGNATURE = "<!-- fleet:source=pr-queue trigger=console run=local -->"
FOOTER = "Answer it on the console's PR queue, or tick one box here. An agent never answers it."


def marker(decision_id: str) -> str:
    return f"<!-- fleet:decision id={decision_id} -->"


def _line(text: Any, limit: int) -> str:
    """One line of plain text: whitespace collapsed, no HTML comment (a marker cannot be smuggled in),
    no leading list or heading mark, cut at `limit`."""
    out = re.sub(r"\s+", " ", str(text or "")).replace("<!--", "").replace("-->", "").strip()
    return re.sub(r"^[#>*\-+ ]+", "", out)[:limit].strip()


def slug(question: str) -> str:
    """A question's default id: its first six words. The same question on the same pull request is the
    same decision, so asking it twice is a no-op."""
    words = re.findall(r"[a-z0-9]+", str(question or "").lower())[:6]
    return ("-".join(words)[:40].strip("-")) or "question"


def check_ask(params: dict | None) -> dict:
    """An `ask` normalized: {id, question, options, suggested, context, asked_by}. Raises ValueError with
    what is wrong; nothing here is ever run."""
    p = dict(params or {})
    question = _line(p.get("question"), QUESTION_CHARS)
    if not question:
        raise ValueError("ask needs a question (one line)")
    raw = p.get("options")
    raw = [raw] if isinstance(raw, str) else list(raw or [])
    options = [o for o in (_line(x, OPTION_CHARS) for x in raw) if o]
    if not MIN_OPTIONS <= len(options) <= MAX_OPTIONS:
        raise ValueError(f"ask needs {MIN_OPTIONS} to {MAX_OPTIONS} options (yes/no is two)")
    if len(set(o.lower() for o in options)) != len(options):
        raise ValueError("two options say the same thing")
    did = str(p.get("id") or "").strip().lower() or slug(question)
    if not ID_RX.match(did):
        raise ValueError("id: lower-case letters, digits and hyphens, at most 40 characters")
    out: dict[str, Any] = {"id": did, "question": question, "options": options}
    suggested = str(p.get("suggested") or "").strip().upper()
    if suggested:
        if suggested not in KEYS[:len(options)]:
            raise ValueError(f"suggested must be one of {', '.join(KEYS[:len(options)])}")
        out["suggested"] = suggested
        why = _line(p.get("suggested_why"), OPTION_CHARS)
        if why:
            out["suggested_why"] = why
    context = re.sub(r"[ \t]+\n", "\n", str(p.get("context") or "")).replace("<!--", "").replace("-->", "").strip()
    if len(context) > CONTEXT_CHARS:
        raise ValueError(f"context: at most {CONTEXT_CHARS} characters")
    if context:
        # A context line must never read as an option, a suggestion, an answer or the footer.
        out["context"] = "\n".join(("> " + ln) if ln.strip() else ">" for ln in context.splitlines())
    asked_by = str(p.get("asked_by") or "an agent").strip()
    if not WHO_RX.match(asked_by):
        raise ValueError(f"asked_by: a short label of at most {WHO_CHARS} characters")
    out["asked_by"] = asked_by
    return out


def ask_body(ask: dict, today: str) -> str:
    """The question's comment. One comment per decision id, found again by its marker (§ 19.2)."""
    lines = [HEADING + ask["question"], ""]
    lines += [f"- [ ] **{KEYS[i]}.** {text}" for i, text in enumerate(ask["options"])]
    if ask.get("suggested"):
        lines += ["", f"Suggested: **{ask['suggested']}**" + (f" — {ask['suggested_why']}" if ask.get("suggested_why") else "")]
    if ask.get("context"):
        lines += ["", ask["context"]]
    lines += ["", f"<sub>Asked by {ask['asked_by']} through the Harness Console PR queue, {today}. {FOOTER}</sub>",
              marker(ask["id"]), SOURCE_SIGNATURE]
    return "\n".join(lines)


def parse(body: str | None) -> dict | None:
    """A decision comment as data: its id, question, options, suggestion, who asked and the answer if
    there is one. None when the comment carries no decision marker. `open` is whether it still waits;
    `problem` says why an answer could not be read (two boxes ticked, no options)."""
    text = str(body or "")
    m = MARKER_RX.search(text)
    if not m:
        return None
    head = text[:m.start()]
    lines = [ln.strip() for ln in head.splitlines() if ln.strip()]
    question = next((ln[len(HEADING):] for ln in lines if ln.startswith(HEADING)), lines[0] if lines else "")
    options = [{"key": key, "text": _line(t, OPTION_CHARS), "chosen": mark != " "} for mark, key, t in OPTION_RX.findall(head)]
    out: dict[str, Any] = {"id": m.group(1), "question": _line(question, QUESTION_CHARS), "options": options}
    s = SUGGESTED_RX.search(head)
    if s and any(o["key"] == s.group(1) for o in options):
        out["suggested"] = s.group(1)
        if s.group(2):
            out["suggested_why"] = _line(s.group(2), OPTION_CHARS)
    context = [ln[1:].strip() for ln in head.splitlines() if ln.startswith(">")]
    if context:
        out["context"] = "\n".join(context)[:CONTEXT_CHARS]
    a = ASKED_RX.search(head)
    if a:
        out.update(asked_by=a.group(1)[:WHO_CHARS], asked_at=a.group(2))
    d = DECIDED_RX.search(head)
    ticked = [o["key"] for o in options if o["chosen"]]
    if d and any(o["key"] == d.group(1) for o in options):
        out["decided"] = {k: v for k, v in (("choice", d.group(1)), ("by", d.group(2)[:WHO_CHARS]), ("at", d.group(3)),
                                            ("note", _line(d.group(4), NOTE_CHARS) or None)) if v}
    elif len(ticked) == 1:  # the box ticked on GitHub: the maintainer's answer, given there
        out["decided"] = {"choice": ticked[0], "via": "checkbox"}
    elif len(ticked) > 1:
        out["problem"] = "more than one option is ticked"
    if len(options) < MIN_OPTIONS:
        out["problem"] = "its options could not be read"
    out["open"] = "decided" not in out
    return out


def answer_body(body: str, choice: str, note: str | None, by: str, today: str) -> str:
    """The same comment with the answer recorded: the chosen option ticked, every other one cleared, and
    one `Decided:` line above the footer. Raises ValueError when `choice` is not one of its options."""
    text = str(body or "")
    m = MARKER_RX.search(text)
    parsed = parse(text)
    if not m or not parsed:
        raise ValueError("this comment carries no decision")
    choice = str(choice or "").strip().upper()
    if choice not in {o["key"] for o in parsed["options"]}:
        raise ValueError(f"{choice or 'nothing'} is not one of its options ({', '.join(o['key'] for o in parsed['options'])})")
    if not WHO_RX.match(str(by or "")):
        raise ValueError("by: a short label")
    head, tail = text[:m.start()], text[m.start():]
    head = OPTION_RX.sub(lambda o: f"- [{'x' if o.group(2) == choice else ' '}] **{o.group(2)}.** {o.group(3)}", head)
    head = DECIDED_RX.sub("", head)
    decided = f"**Decided: {choice}** by {by}, {today}." + (f" {_line(note, NOTE_CHARS)}" if _line(note, NOTE_CHARS) else "")
    asked = ASKED_RX.search(head)
    if asked:
        head = head[:asked.start()].rstrip("\n") + "\n\n" + decided + "\n\n" + head[asked.start():]
    else:
        head = head.rstrip("\n") + "\n\n" + decided + "\n"
    return re.sub(r"\n{3,}", "\n\n", head) + tail


def open_decisions(r: dict) -> list[dict]:
    return [d for d in r.get("decisions") or [] if d.get("open")]


# --------------------------------------------------------------------------- #
# Groups: the queue by the decision each group takes
# --------------------------------------------------------------------------- #
#: (id, title, who moves it, the bulk action that does, what the group is). First match wins, in this order.
#: The next move of a pull request that only a second reader holds (§ 12.8).
SECOND_READ = "read the whole diff in a session that wrote none of it, record that on the pull request, then merge it"
GROUPS: tuple[tuple[str, str, str, str | None, str], ...] = (
    ("questions", "Questions for you", "amr", "decide",
     "Someone asked you to choose. An answer given here is recorded on the pull request."),
    ("decide", "Ready for your decision", "amr", None,
     "Green, conflict-free and ready. The review gate keeps the merge with you, and you merge on GitHub (§ 11.2)."),
    ("mark-ready", "Green drafts to mark ready", "agent", "ready",
     "Drafts whose checks pass and whose description leaves nothing open. Marking one ready starts its review."),
    ("agent-merge", "An agent may merge these", "agent", None,
     "No gate holds them. An agent merges each with a merge commit after a live recheck (§ 12.2)."),
    ("second-read", "Waiting for a second read", "agent", None,
     "No gate holds them, but a session that wrote none of it reads each one before an agent merges it (§ 12.8)."),
    ("fix-checks", "Failing checks", "agent", "agent",
     "A check fails on the head commit. One cause often covers several pull requests: fix the cause once."),
    ("rerun", "Cancelled checks to re-run", "agent", "rerun", "A run was cancelled and no later run replaced it."),
    ("update", "Behind their base", "agent", "update-branch", "The repo wants the branch up to date with its base."),
    ("conflicts", "Conflicts", "loop", None,
     "JEV resolves these, by script first and then with a capped model in a local session (§ 12.7)."),
    ("waiting", "Waiting on a machine", "loop", None, "Checks are running or GitHub is still computing. Nothing to do yet."),
    ("author", "With their author", "author", None, "A draft that says it is not finished, or work the author still owes."),
    ("other", "Needs a look", "amr", None,
     "Something only you can unblock: a held run, a branch protection, a pull request CI never ran on."),
)
GROUP_IDS = tuple(g[0] for g in GROUPS)
#: The parts of `decide`, by the kind of decision. First match wins.
DECIDE_PARTS = (("release", "Releases"), ("ratification", "Ratifications"), ("security", "Security"),
                ("harness", "AI harness"), ("dependabot", "Dependabot"))
_EARLIER = " (an earlier run)"


def group_of(r: dict) -> str:
    """The one group a row belongs to."""
    nxt = r.get("next") or {}
    who, act = nxt.get("who"), nxt.get("act")
    if open_decisions(r):
        return "questions"
    if who == "amr" and act == "merge":
        return "decide"
    if act == "ready":
        return "mark-ready"
    if who == "agent" and act == "merge":
        return "agent-merge"
    if who == "agent" and nxt.get("action") == SECOND_READ:
        return "second-read"
    if act == "agent":
        return "fix-checks"
    if act == "rerun":
        return "rerun"
    if act == "update-branch":
        return "update"
    if who == "loop":
        return "conflicts" if r.get("mergeable") == "CONFLICTING" else "waiting"
    if who == "author":
        return "author"
    return "other"


def _repo_name(repo: Any) -> str:
    return str(repo or "").split("/")[-1]


def cause_of(r: dict) -> tuple[str, str]:
    """A failing pull request's cause, as (id, title): its repo and the checks that fail. Pull requests of
    one repo failing the same checks share a cause, and usually one fix."""
    names = sorted({str(n).removesuffix(_EARLIER) for n in (r.get("checks") or {}).get("failing") or []})
    repo = _repo_name(r.get("repo"))
    title = f"{repo}: " + (", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "") if names else "a failing check")
    return f"{str(r.get('repo') or '').lower()}|{'|'.join(n.lower() for n in names)}", title


def _part_of(group: str, r: dict) -> tuple[str, str] | None:
    if group == "decide":
        kinds = set(r.get("kinds") or [])
        return next(((k, t) for k, t in DECIDE_PARTS if k in kinds), ("other", "Other gated changes"))
    if group == "fix-checks":
        return cause_of(r)
    return None


def groups(rows: Iterable[dict], standing: Iterable[str] = ()) -> list[dict]:
    """The rows as groups, empty ones left out, in GROUPS order. Each carries its rows' keys, its parts
    (the kinds of decision, the causes of failure; largest first for causes) and whether its bulk action
    is one an agent may apply under standing approval (`standing`)."""
    rows = list(rows)
    standing = set(standing)
    by: dict[str, list[dict]] = {gid: [] for gid in GROUP_IDS}
    for r in rows:
        by[group_of(r)].append(r)
    out = []
    for gid, title, who, act, hint in GROUPS:
        members = by[gid]
        if not members:
            continue
        parts: dict[str, dict] = {}
        for r in members:
            part = _part_of(gid, r)
            if part:
                parts.setdefault(part[0], {"id": part[0], "title": part[1], "count": 0, "keys": []})
                parts[part[0]]["keys"].append(r["key"])
                parts[part[0]]["count"] += 1
        ordered = list(parts.values())
        if gid == "fix-checks":
            ordered.sort(key=lambda p: (-p["count"], p["title"].lower()))
        elif gid == "decide":
            order = [k for k, _ in DECIDE_PARTS] + ["other"]
            ordered.sort(key=lambda p: order.index(p["id"]))
        out.append({"id": gid, "title": title, "who": who, "act": act, "hint": hint, "count": len(members),
                    "keys": [r["key"] for r in members], "parts": ordered, "standing": bool(act and act in standing)})
    return out


def hygiene(rows: Iterable[dict], standing: Iterable[str] = ()) -> list[dict]:
    """What a pull request says about itself that the queue reads differently, as work an agent can close:
    the missing needs-amr label and the out-of-date next-action comment. Cuts across the groups."""
    rows = list(rows)
    standing = set(standing)
    out = []
    unlabelled = [r for r in rows if "unlabelled" in (r.get("flags") or [])]
    can = [r["key"] for r in unlabelled if (r.get("label") or {}).get("repo_has_label") is not False]
    without = sorted({str(r.get("repo")) for r in unlabelled if (r.get("label") or {}).get("repo_has_label") is False})
    if unlabelled:
        item: dict[str, Any] = {"id": "label", "title": "Gated, with no needs-amr label", "act": "needs-amr", "count": len(can),
                                "keys": can, "standing": "needs-amr" in standing,
                                "hint": "The review gate holds these by path, but the label does not say so (§ 12.4)."}
        if without:
            item["blocked"] = {"count": len(unlabelled) - len(can), "repos": without,
                               "why": "the repo has no needs-amr label yet; creating one is a repo change the queue does not make"}
        out.append(item)
    stale = [r["key"] for r in rows if "stale-comment" in (r.get("flags") or [])]
    if stale:
        out.append({"id": "comment", "title": "Next-action comment out of date", "act": "comment", "count": len(stale),
                    "keys": stale, "standing": "comment" in standing,
                    "hint": "A fact contradicts the comment: commits after it, or an action it names that no longer applies."})
    return out


# --------------------------------------------------------------------------- #
# The compact row: an agent's view
# --------------------------------------------------------------------------- #
def _compact_deps(d: dict | None) -> dict | None:
    """A row's ties in a few dozen characters: what it waits on by key, and how many build on it or share its files."""
    if not d:
        return None
    out = {"after": [e["key"] for e in d.get("after") or []][:3],
           "outside": [e["key"] for e in d.get("external") or [] if e.get("open")][:2],
           "blocks": len(d.get("blocks") or []), "overlaps": len(d.get("overlaps") or []), "cluster": d.get("cluster")}
    out = {k: v for k, v in out.items() if v}
    return out or None


def compact(r: dict) -> dict:
    """One row as an agent needs it: identity, the checks' state, the gate, who moves it next, what is
    left before it merges, and any question on it. Empty and false fields are left out, and the URL is
    `https://github.com/<key with # as /pull/>`. `prio` is the priority tier and `deps` what ties it to other
    open pull requests (prdeps.py). Everything else is one `pr_detail` call away."""
    checks = r.get("checks") or {}
    gate = r.get("gate") or {}
    nxt = r.get("next") or {}
    rd = r.get("readiness") or {}
    out: dict[str, Any] = {
        "key": r.get("key"), "title": str(r.get("title") or "")[:90], "author": r.get("author"),
        "draft": bool(r.get("draft")), "age_days": r.get("age_days"), "idle_days": r.get("idle_days"), "files": r.get("files"),
        "kinds": [k for k in r.get("kinds") or [] if k != "draft"], "labels": (r.get("labels") or [])[:5],
        "checks": checks.get("state"), "failing": [str(n)[:60] for n in (checks.get("failing") or [])[:2]],
        "gate": str(gate.get("reason") or "")[:110] if gate.get("gated") else None,
        "who": nxt.get("who"), "next": str(nxt.get("action") or "")[:110], "act": nxt.get("act"),
        "verdict": rd.get("verdict"),
        "left": [str(i.get("text") or "")[:80] for i in rd.get("items") or [] if i.get("state") == "todo"][:3],
        "group": group_of(r),
        "questions": [{"id": d.get("id"), "question": d.get("question"), "open": bool(d.get("open")),
                       **({"decided": d["decided"].get("choice")} if d.get("decided") else {})} for d in r.get("decisions") or []],
        "prio": (r.get("priority") or {}).get("tier"),
        "deps": _compact_deps(r.get("deps")),
    }
    return {k: v for k, v in out.items() if v not in (None, [], "", False, 0) or k == "age_days"}
