"""The week's report in Markdown: what the pass found, what waits on the maintainer, what each role cost.

Written to `.fleet/feature-review/<week>/report.md` (git-ignored) and printed by `digest`; the console shows the
same facts from `_data/feature_review.yml`. Docs: docs/FEATURE-REVIEW.md#the-report.
"""
from __future__ import annotations

from typing import Any

from . import ledger as lg
from .config import COST_LABEL, KINDS

KIND_TITLE = {"validate": "Validate — claims the files do not back", "critique": "Critique — existing features",
              "suggest": "Suggest — new features", "library": "Libraries that already do it",
              "harmonize": "Harmonize and consolidate across repos", "spec": "PRD and spec changes"}


def _line(r: dict) -> str:
    d = r.get("decision") or {}
    tail = f" — held {d.get('at')}" if r["status"] == "held" else ""
    title = str(r.get("title") or "")
    where = "" if title.startswith(f"{r.get('repo')}:") else f"{r.get('repo')}: "
    return f"- `{r['key']}` **{r.get('priority', 'P2')}** {where}{title} _({r.get('role')}, {r['status']}{tail})_"


def render(doc: dict, decisions: dict, ctx: Any = None, *, sessions: list | None = None, notes: list | None = None,
           budget_note: str = "", limit: int = 40) -> str:
    s = doc.get("summary") or lg.summary(doc, decisions)
    rows = lg.view(doc, decisions)
    st = s.get("by_status") or {}
    last = s.get("last_run") or {}
    out = [f"# Feature review — {doc.get('week')}", "",
           f"Generated {doc.get('generated_at')} over {last.get('repos') or 0} repositories. "
           f"**{s.get('pending', 0)} pending** ({st.get('new', 0)} new this week, {st.get('open', 0)} carried, "
           f"{st.get('held', 0)} held) · {st.get('approved', 0)} approved and not applied · {st.get('applied', 0)} "
           f"applied · {st.get('dismissed', 0)} dismissed · {st.get('resolved', 0)} resolved by themselves.", "",
           f"This run: {last.get('sessions_run') or 0} of {last.get('sessions_planned') or 0} agent session(s), "
           f"${last.get('cost_usd') or 0:g} {COST_LABEL}." + (f" {budget_note}." if budget_note else ""), "",
           "Decide on the console (**Fleet → Feature review**, `/features/review`) or with "
           "`tools/dash features review decide`; `tools/dash features review apply` turns approvals into roadmap "
           "and feature fragments in the working tree.", ""]
    for kind in KINDS:
        pend = [r for r in rows if r.get("kind") == kind and r["status"] in lg.PENDING]
        if not pend:
            continue
        out += [f"## {KIND_TITLE[kind]} ({len(pend)})", ""]
        out += [_line(r) for r in pend[:limit]]
        if len(pend) > limit:
            out.append(f"- … and {len(pend) - limit} more")
        out.append("")
    roles = s.get("roles") or {}
    out += ["## The roles", "", "| Role | Raised | Pending | Approved | Dismissed | Acceptance | Cost |",
            "| --- | --- | --- | --- | --- | --- | --- |"]
    for name, r in roles.items():
        acc = f"{r['acceptance_pct']}%" if r.get("acceptance_pct") is not None else "—"
        out.append(f"| {name} | {r['raised']} | {r['pending']} | {r['approved']} | {r['dismissed']} | {acc} | "
                   f"${r.get('cost_usd') or 0:g} |")
    out.append("")
    if sessions:
        out += ["## Planned agent sessions (not run: add `--yes`)", ""]
        out += [f"- {x.role} `{x.item}` — at most ${x.cap_usd:g}" for x in sessions]
        out += [f"- in all at most ${sum(x.cap_usd for x in sessions):g} {COST_LABEL}", ""]
    if notes:
        out += ["## Notes", ""] + [f"- {n['role']}: {n['reason']}" for n in notes[:30]] + [""]
    clusters = [c for c in doc.get("clusters") or [] if not c.get("kit")]
    if clusters:
        out += ["## Capabilities several repos describe", ""]
        out += [f"- `{c['id']}` {', '.join(c['repos'])} — {', '.join(c['terms'][:5])}" for c in clusters[:15]]
        out.append("")
    if doc.get("skipped"):
        out += ["## Not read", ""] + [f"- {x['repo']}: {x['reason']}" for x in doc["skipped"]] + [""]
    return "\n".join(out).rstrip() + "\n"
