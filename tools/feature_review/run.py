"""One pass: gather → validator → matcher → (the agents) → ledger → summary and report.

  scan(ctx)                  the $0 half: every repo read, validated and matched; returns the context the
                             agents need and the deterministic findings
  plan_agents(ctx, state)    the sessions this week would start (critic per changed repo, librarian batches,
                             the harmonizer), each with its cap, trimmed to the run cap and the month's headroom
  execute(ctx, ...)          the whole pass; `spend=False` plans the agents and runs none (the default without --yes)

Docs: docs/FEATURE-REVIEW.md.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import agents as ag
from . import gather as gt
from . import ledger as lg
from . import match as mt
from . import report as rp
from . import validate as vd
from .config import COST_LABEL, hub_repo


@dataclass
class Context:
    hub: Path
    fleet: dict
    cfg: dict
    projects: Path
    today: dt.date
    only: list[str] | None = None
    targets: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    repos: list = field(default_factory=list)
    deterministic: list = field(default_factory=list)
    clusters: list = field(default_factory=list)
    pairs: list = field(default_factory=list)
    table: list = field(default_factory=list)
    candidates: list = field(default_factory=list)
    radar: dict = field(default_factory=dict)
    roadmap: dict = field(default_factory=dict)

    @property
    def week(self) -> str:
        return lg.iso_week(self.today)

    def ledger_path(self) -> Path:
        return self.hub / lg.LEDGER

    def decisions_path(self) -> Path:
        return self.hub / lg.DECISIONS

    def run_dir(self) -> Path:
        return self.hub / ".fleet" / "feature-review" / self.week


def scan(ctx: Context) -> Context:
    ctx.targets, ctx.skipped = gt.load_targets(ctx.hub, ctx.projects, ctx.fleet, ctx.cfg, ctx.only)
    ctx.repos = [gt.read_repo(t, ctx.cfg) for t in ctx.targets]
    ctx.deterministic = [f for r in ctx.repos for f in vd.validate_repo(r, ctx.cfg, ctx.today)]
    ctx.clusters, ctx.pairs = mt.clusters(ctx.repos, ctx.cfg)
    ctx.table = mt.capability_table(ctx.repos, ctx.cfg)
    if not ctx.only:   # a divergence is a fleet fact: a one-repo run cannot see it
        ctx.deterministic += mt.divergence_findings(ctx.table)
    ctx.radar = gt.read_radar(ctx.hub)
    ctx.roadmap = gt.read_roadmap(ctx.hub)
    ctx.candidates = mt.library_candidates(ctx.repos, ctx.radar, ctx.cfg)
    return ctx


def _basis(clusters: list[dict], table: list[dict]) -> str:
    return hashlib.sha1(json.dumps([[c["id"] for c in clusters], table], sort_keys=True).encode()).hexdigest()[:12]


def plan_agents(ctx: Context, doc: dict, *, force: bool = False) -> tuple[list[ag.Session], list[dict]]:
    """→ (sessions, skipped reasons). Nothing here spends."""
    cfg = ctx.cfg
    notes: list[dict] = []
    if not cfg["ai"].get("enabled", True):
        return [], [{"role": "all", "reason": "feature_review.ai.enabled is false"}]
    sessions: list[ag.Session] = []
    titles = {(r.name, str(f["id"])): str(f.get("title") or "") for r in ctx.repos for f in r.features}
    near = mt.nearest(ctx.pairs)
    meta = {t.name: {"category": t.category, "description": t.description} for t in ctx.targets}
    by_repo: dict[str, list[dict]] = {}
    for f in ctx.deterministic:
        by_repo.setdefault(f["repo"], []).append(f)
    prev = doc.get("repos") or {}
    due = []
    for r in ctx.repos:
        if not r.features or not r.sha:
            continue
        p = prev.get(r.name) or {}
        changed = p.get("critic_fingerprint") != r.fingerprint
        try:
            age = (ctx.today - dt.date.fromisoformat(str(p.get("critic_at") or "")[:10])).days
        except ValueError:
            age = 10_000
        if force or changed or age >= int(cfg["max_age_days"]):
            due.append((0 if changed else 1, -age, r))
    due.sort(key=lambda x: (x[0], x[1], x[2].name))
    max_repos = int(cfg["critic"]["max_repos"])
    for n, (_, _, r) in enumerate(due):
        if n >= max_repos:
            notes.append({"role": "critic", "reason": f"{r.name}: past critic.max_repos ({max_repos}); next week"})
            continue
        nr = [dict(x, other_title=titles.get((x["other_repo"], x["other_id"]), "")) for x in near.get(r.name, [])]
        payload = ag.critic_payload(r, meta.get(r.name, {}), by_repo.get(r.name, []), nr, ctx.roadmap.get(r.name, []))
        sessions.append(ag.Session("critic", r.name, float(cfg["critic"]["usd"]), 10 + n,
                                   ag.critic_prompt(payload, cfg), {"payload": payload}))
    memo = doc.get("library_memo") or {}
    fresh = [c for c in ctx.candidates if mt.pair_key(c) not in memo]
    size = max(1, int(cfg["librarian"]["batch"]))
    batches = [fresh[i:i + size] for i in range(0, len(fresh), size)][: int(cfg["librarian"]["max_batches"])]
    for i, b in enumerate(batches, 1):
        sessions.append(ag.Session("librarian", f"batch-{i}", float(cfg["librarian"]["usd"]), 40 + i,
                                   ag.librarian_prompt(b), {"pairs": b}))
    clusters = [c for c in ctx.clusters if not c.get("kit")]
    basis = _basis(clusters, ctx.table)
    if clusters and not ctx.only and (force or doc.get("clusters_basis") != basis):
        sessions.append(ag.Session("harmonizer", "fleet", float(cfg["harmonizer"]["usd"]), 5,
                                   ag.harmonizer_prompt(clusters, ctx.table), {"clusters": clusters, "basis": basis}))
    elif clusters and not ctx.only:
        notes.append({"role": "harmonizer", "reason": "the clusters did not change since its last run"})
    for role in ("critic", "librarian", "harmonizer"):
        if not cfg[role].get("model"):
            notes.append({"role": role, "reason": f"class {cfg[role].get('class')!r} is not in ai_models.classes"})
            sessions = [s for s in sessions if s.role != role]
    return sessions, notes


def month_headroom(ctx: Context) -> tuple[float | None, str]:
    """The month's room under `feature_review.monthly_usd`, from the AI ledger's rows this loop wrote; and the
    budget.loops position. None when the ledger cannot be read (a scheduled run then does not spend)."""
    try:
        from tools.jev.loop_budget import budget_position, local_spend
    except ImportError as exc:
        return None, f"the loops budget cannot be read ({exc})"
    month = ctx.today.strftime("%Y-%m")
    try:
        spent, _ = local_spend(lambda rec: rec.get("loop") == "feature-review"
                               and str(rec.get("timestamp") or "").startswith(month))
        pos = budget_position(ctx.fleet, scheduled=True)
    except Exception as exc:   # noqa: BLE001 — JevError and friends: an unreadable ledger is not an empty month
        return None, f"the AI ledger cannot be read ({exc})"
    room = min(float(ctx.cfg["monthly_usd"]) - spent, float(pos.stop_usd) - float(pos.spent_usd))
    return max(0.0, round(room, 4)), (f"feature review ${spent:.2f} of ${float(ctx.cfg['monthly_usd']):g} this month; "
                                      f"loops ${pos.spent_usd:.2f} of the ${pos.stop_usd:g} scheduled stop")


def execute(ctx: Context, *, spend: bool, scheduled: bool = False, force: bool = False,
            runner: ag.Runner | None = None, write: bool = True, log=print) -> dict:
    """The pass. Returns {doc, counts, sessions, dropped, notes, report}."""
    scan(ctx)
    doc = lg.load(ctx.ledger_path())
    decisions = lg.load_decisions(ctx.decisions_path())
    sessions, notes = plan_agents(ctx, doc, force=force)
    headroom, budget_note = (month_headroom(ctx) if (spend and scheduled) else (None, ""))
    if spend and scheduled and headroom is None:
        notes.append({"role": "all", "reason": budget_note + " — a scheduled run does not spend"})
        sessions = []
    kept, dropped = ag.trim(sessions, float(ctx.cfg["run_usd"]), headroom)
    for s in dropped:
        notes.append({"role": s.role, "reason": f"{s.item}: its ${s.cap_usd:g} cap does not fit the run cap or the "
                                                f"month ({COST_LABEL})"})
    new = list(ctx.deterministic)
    ran: list[dict] = []
    ran_roles = {"validator"} | (set() if ctx.only else {"matcher"})   # a one-repo run computes no fleet facts
    repos_state = doc.setdefault("repos", {})
    if spend and kept:
        call = runner or ag.run_session
        hrepo = hub_repo(ctx.fleet)
        rdir = ctx.run_dir()
        if write:
            rdir.mkdir(parents=True, exist_ok=True)
        facts = {r.name: r for r in ctx.repos}
        for s in kept:
            text, meta = call(s, ctx.cfg, hrepo)
            rec = {"role": s.role, "item": s.item, "cost_usd": meta.get("cost_usd"), "outcome": meta.get("outcome"),
                   "turns": meta.get("turns"), "found": 0}
            if write:
                (rdir / f"{s.role}-{s.item}.prompt.txt").write_text(s.prompt, encoding="utf-8")
                (rdir / f"{s.role}-{s.item}.answer.txt").write_text(text, encoding="utf-8")
            try:
                if s.role == "critic":
                    got = ag.parse_critic(text, s.payload["payload"], ctx.cfg, facts[s.item])
                    repos_state.setdefault(s.item, {}).update(
                        {"critic_fingerprint": facts[s.item].fingerprint, "critic_at": ctx.today.isoformat()})
                elif s.role == "librarian":
                    got, memo = ag.parse_librarian(text, s.payload["pairs"])
                    doc.setdefault("library_memo", {}).update(
                        {k: {**v, "at": ctx.today.isoformat()} for k, v in memo.items()})
                else:
                    got = ag.parse_harmonizer(text, s.payload["clusters"])
                    doc["clusters_basis"] = s.payload["basis"]
                new += got
                rec["found"] = len(got)
                ran_roles.add(s.role)
                log(f"  {s.role} {s.item}: {len(got)} finding(s) · ${meta.get('cost_usd') or 0:.4f} {COST_LABEL}")
            except ValueError as exc:
                rec["error"] = str(exc)[:200]
                log(f"  {s.role} {s.item}: no usable answer ({exc}; outcome {meta.get('outcome')}, exit {meta.get('exit')})")
            ran.append(rec)
    elif not spend and not (ctx.cfg["ai"].get("enabled", True)):
        new += mt.fallback_findings(ctx.clusters, ctx.candidates)
    for r in ctx.repos:
        st = repos_state.setdefault(r.name, {})
        st.update({"fingerprint": r.fingerprint, "sha": r.sha[:12], "ref": r.ref, "features": len(r.features),
                   "requirements": len(r.requirements), "features_file": r.features_file, "prd_file": r.prd_file,
                   "error": r.error})
    scanned = {r.name for r in ctx.repos if r.sha}
    counts = lg.merge(doc, new, decisions, week=ctx.week, today=ctx.today.isoformat(), cfg=ctx.cfg,
                      scanned=scanned, ran_roles=ran_roles)
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    cost = round(sum(float(x["cost_usd"]) for x in ran if isinstance(x.get("cost_usd"), (int, float))), 4)
    doc.update({"schema": lg.SCHEMA, "generated_at": now, "week": ctx.week, "clusters": ctx.clusters,
                "capabilities": ctx.table, "skipped": ctx.skipped})
    if not ctx.only:
        doc["last_full_week"] = ctx.week
    doc.setdefault("runs", []).append({
        "at": now, "week": ctx.week, "scheduled": scheduled, "only": ctx.only or None, "repos": len(ctx.repos),
        "features": sum(len(r.features) for r in ctx.repos), "sessions_planned": len(sessions),
        "sessions_run": len(ran), "sessions": ran, "cost_usd": cost, "counts": counts,
        "notes": [f"{n['role']}: {n['reason']}" for n in notes][:30]})
    doc["runs"] = doc["runs"][-26:]
    doc["summary"] = lg.summary(doc, decisions)
    report = rp.render(doc, decisions, ctx, sessions=kept if not spend else [], notes=notes, budget_note=budget_note)
    if write:
        ctx.ledger_path().parent.mkdir(parents=True, exist_ok=True)
        ctx.ledger_path().write_text(lg.dump(doc), encoding="utf-8")
        ctx.run_dir().mkdir(parents=True, exist_ok=True)
        (ctx.run_dir() / "report.md").write_text(report, encoding="utf-8")
    return {"doc": doc, "counts": counts, "sessions": kept, "dropped": dropped, "notes": notes, "report": report,
            "cost_usd": cost, "budget_note": budget_note}


def is_due(doc: dict, cfg: dict, today: dt.date) -> tuple[bool, str]:
    """A scheduled run does the week's work once an ISO week, on or after `weekday`."""
    week = lg.iso_week(today)
    if today.isoweekday() < int(cfg.get("weekday") or 6):
        return False, f"not before ISO weekday {cfg.get('weekday')} (today is {today.isoweekday()})"
    done = [r for r in doc.get("runs") or [] if r.get("scheduled") and r.get("week") == week and not r.get("only")]
    if done:
        return False, f"this week ({week}) already ran at {done[-1].get('at')}"
    return True, f"due: {week}"


def head(doc: dict) -> str:
    s = doc.get("summary") or {}
    if not s:
        return "no feature review yet — run `tools/dash features review scan`"
    st = s.get("by_status") or {}
    last = s.get("last_run") or {}
    return (f"{s.get('week')}: {s.get('pending', 0)} pending ({st.get('new', 0)} new, {st.get('held', 0)} held), "
            f"{st.get('approved', 0)} approved to apply, {st.get('applied', 0)} applied, {st.get('dismissed', 0)} "
            f"dismissed · last run {last.get('at')} ${last.get('cost_usd') or 0:g} {COST_LABEL}")


def as_json(obj: Any) -> str:
    return json.dumps(obj, indent=2, default=str, ensure_ascii=False)
