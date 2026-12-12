"""`tools/dash features review …` (python3 -m tools.feature_review): the feature review's command line.

  status                    the latest week's headline (default)
  scan                      the $0 pass: gather, validator, matcher → _data/feature_review.yml; plans the agents
  run [--yes] [--scheduled] the pass with the agents: a plan without --yes; --scheduled is the LaunchAgent's
                            (switch, weekday, month budget; implies --yes)
  digest [--json]           the week's report
  list [--status S] [--kind K] [--repo R] [--role X] [--json]
  show <key>                one finding in full, with its decision
  decide --approve|--modify|--hold|--dismiss KEY… [--where kind=…,repo=…,status=…,role=…] [--note N] [--set k=v]
  apply [--write]           approved findings → roadmap and feature fragments (working tree; never commits)

Docs: docs/FEATURE-REVIEW.md.
"""
from __future__ import annotations

import argparse
import datetime as dt
import getpass
import subprocess
import sys
from pathlib import Path

from . import apply as ap
from . import gather as gt
from . import ledger as lg
from . import report as rp
from . import run as rn
from .config import ACTIONS, COST_LABEL, HUB, config, hub_repo, load_fleet


def _today(args) -> dt.date:
    return dt.date.fromisoformat(args.today) if getattr(args, "today", None) else dt.date.today()


def _ctx(args) -> rn.Context:
    hub = Path(args.hub).resolve() if args.hub else HUB
    fleet = load_fleet(hub)
    projects = Path(args.projects).expanduser() if getattr(args, "projects", None) else gt.default_projects_dir(hub)
    only = [x for r in (getattr(args, "repo", None) or []) for x in r.split(",") if x]
    return rn.Context(hub=hub, fleet=fleet, cfg=config(fleet), projects=projects, today=_today(args), only=only or None)


def _who(hub: Path) -> str:
    try:
        out = subprocess.run(["git", "-C", str(hub), "config", "user.name"], capture_output=True, text=True, timeout=5)
        if out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return getpass.getuser()


def cmd_status(args) -> int:
    ctx = _ctx(args)
    doc = lg.load(ctx.ledger_path())
    if doc.get("findings"):
        doc["summary"] = lg.summary(doc, lg.load_decisions(ctx.decisions_path()))
    print(rn.head(doc))
    return 0


def _run(args, *, spend: bool, scheduled: bool = False) -> int:
    ctx = _ctx(args)
    if scheduled:
        if not ctx.cfg.get("enabled", True):
            print("feature review: off (_data/fleet.yml feature_review.enabled is false)")
            return 0
        due, why = rn.is_due(lg.load(ctx.ledger_path()), ctx.cfg, ctx.today)
        if not due and not args.force:
            print(f"feature review: not due — {why}")
            return 0
    elif not ctx.cfg.get("enabled", True):
        print("feature review: note — feature_review.enabled is false; a run by hand still runs", file=sys.stderr)
    res = rn.execute(ctx, spend=spend, scheduled=scheduled, force=args.force, write=not args.no_write)
    c = res["counts"]
    print(f"feature review {ctx.week}: {len(ctx.repos)} repos, {sum(len(r.features) for r in ctx.repos)} features, "
          f"{len(ctx.deterministic)} validator and matcher findings, {len(ctx.clusters)} cross-repo clusters, "
          f"{len(ctx.candidates)} library pairs")
    print(f"  ledger: {c['new']} new, {c['seen']} seen again, {c['suppressed']} suppressed (dismissed before), "
          f"{c['resolved']} resolved, {c['expired']} expired, {c['pruned']} pruned")
    if res["sessions"] and not spend:
        total = sum(s.cap_usd for s in res["sessions"])
        print(f"  agents: {len(res['sessions'])} session(s) planned, at most ${total:g} {COST_LABEL} — "
              "add --yes to run them")
        for s in res["sessions"]:
            print(f"    {s.role:<10} {s.item:<24} ≤ ${s.cap_usd:g}")
    elif spend:
        print(f"  agents: {len(res['sessions'])} session(s), ${res['cost_usd']:g} {COST_LABEL}"
              + (f"; {res['budget_note']}" if res["budget_note"] else ""))
    for n in res["notes"][:12]:
        print(f"  note: {n['role']}: {n['reason']}")
    if not args.no_write:
        print(f"  wrote {lg.LEDGER} and {ctx.run_dir().relative_to(ctx.hub)}/report.md")
    print("  " + rn.head(res["doc"]))
    return 0


def cmd_scan(args) -> int:
    return _run(args, spend=False)


def cmd_run(args) -> int:
    if args.scheduled:
        return _run(args, spend=True, scheduled=True)
    return _run(args, spend=bool(args.yes))


def _rows(args) -> tuple[rn.Context, dict, dict, list[dict]]:
    ctx = _ctx(args)
    doc = lg.load(ctx.ledger_path())
    dec = lg.load_decisions(ctx.decisions_path())
    return ctx, doc, dec, lg.view(doc, dec)


def _select(rows: list[dict], where: str | None, status: str | None = None) -> list[dict]:
    conds = dict(x.split("=", 1) for x in (where or "").split(",") if "=" in x)
    if status:
        conds.setdefault("status", status)
    out = []
    for r in rows:
        ok = True
        for k, v in conds.items():
            want = v.split("|")
            if k == "status" and v == "pending":
                ok &= r["status"] in lg.PENDING
            elif str(r.get(k)) not in want:
                ok = False
        if ok:
            out.append(r)
    return out


def cmd_digest(args) -> int:
    _, doc, dec, _ = _rows(args)
    if args.json:
        print(rn.as_json({"summary": lg.summary(doc, dec), "week": doc.get("week")}))
    else:
        print(rp.render(doc, dec), end="")
    return 0


def cmd_list(args) -> int:
    _, _, _, rows = _rows(args)
    where = ",".join(f"{k}={v}" for k, v in (("kind", args.kind), ("repo", args.repo_name), ("role", args.role)) if v)
    rows = _select(rows, where, args.status)
    if args.json:
        print(rn.as_json(rows[: args.limit]))
        return 0
    for r in rows[: args.limit]:
        print(f"{r['key']}  {r['status']:<9} {r.get('kind'):<9} {r.get('priority', ''):<3} {str(r.get('repo'))[:18]:<18} "
              f"{str(r.get('title'))[:90]}")
    if len(rows) > args.limit:
        print(f"… {len(rows) - args.limit} more (--limit)")
    return 0


def cmd_show(args) -> int:
    _, _, _, rows = _rows(args)
    hit = [r for r in rows if r["key"] == args.key]
    if not hit:
        print(f"no finding {args.key}", file=sys.stderr)
        return 1
    print(rn.as_json(hit[0]))
    return 0


def cmd_decide(args) -> int:
    ctx, doc, dec, rows = _rows(args)
    actions = [a for a in ACTIONS if getattr(args, a) is not None]
    if len(actions) != 1:
        print("decide: give exactly one of --approve, --modify, --hold, --dismiss", file=sys.stderr)
        return 2
    action = actions[0]
    keys = [k for item in getattr(args, action) for k in item.split(",") if k]
    if args.where:
        keys += [r["key"] for r in _select(rows, args.where) if r["key"] not in keys]
    edits = dict(x.split("=", 1) for x in args.set or [] if "=" in x)
    try:
        res = lg.decide(dec, doc, keys, action, by=args.by or _who(ctx.hub), today=ctx.today, note=args.note,
                        edits=edits)
    except ValueError as exc:
        print(f"decide: {exc}", file=sys.stderr)
        return 2
    if res["unknown"]:
        print(f"  unknown key(s), skipped: {', '.join(res['unknown'][:10])}", file=sys.stderr)
    if args.dry_run:
        print(f"decide (dry run): would {action} {len(res['decided'])} finding(s)")
        return 0
    ctx.decisions_path().write_text(lg.dump_decisions(dec), encoding="utf-8")
    print(f"decide: {action} {len(res['decided'])} finding(s) → {lg.DECISIONS}")
    return 0


def cmd_apply(args) -> int:
    ctx, doc, dec, _ = _rows(args)
    steps = ap.plan(ctx.hub, doc, dec, gt.load_registry(ctx.hub), ctx.today, hub_repo(ctx.fleet))
    if not steps:
        print("apply: nothing approved waits to be applied")
        return 0
    for s in steps:
        print(f"  {'write' if args.write else 'would write'} {s['path']}  ({s['what']}, {s['key']})")
        if args.show:
            print("    " + s["text"].replace("\n", "\n    "))
    if not args.write:
        print(f"apply: {len(steps)} file(s) planned — add --write to write them (working tree only; commit them in a "
              "pull request: the merge numbers them)")
        return 0
    written = ap.write(ctx.hub, steps, dec, ctx.today)
    ctx.decisions_path().write_text(lg.dump_decisions(dec), encoding="utf-8")
    print(f"apply: wrote {len(written)} file(s); marked their decisions applied in {lg.DECISIONS}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dash features review", description="The weekly feature review (ADR 0030).")
    p.add_argument("--hub", help="the hub checkout (default: this one)")
    p.add_argument("--today", help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("status", help="the latest week's headline").set_defaults(func=cmd_status)
    for name, fn, hlp in (("scan", cmd_scan, "the $0 pass: gather, validator, matcher; plans the agents"),
                          ("run", cmd_run, "the pass with the agents (a plan without --yes)")):
        s = sub.add_parser(name, help=hlp)
        s.add_argument("--repo", action="append", help="only these repos (name or owner/name; repeatable)")
        s.add_argument("--projects", help="the folder that holds the submodule checkouts")
        s.add_argument("--force", action="store_true", help="review every repo and cluster, changed or not")
        s.add_argument("--no-write", action="store_true", help="write nothing (print only)")
        if name == "run":
            s.add_argument("--yes", action="store_true", help="run the agent sessions (they spend; capped)")
            s.add_argument("--scheduled", action="store_true", help="the LaunchAgent's run: switch, weekday, budget")
        s.set_defaults(func=fn)
    s = sub.add_parser("digest", help="the week's report")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_digest)
    s = sub.add_parser("list", help="findings, filtered")
    s.add_argument("--status", default="pending", help="pending (default) | new | open | held | approved | applied | "
                                                       "dismissed | resolved | expired")
    s.add_argument("--kind")
    s.add_argument("--repo", dest="repo_name")
    s.add_argument("--role")
    s.add_argument("--limit", type=int, default=60)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_list)
    s = sub.add_parser("show", help="one finding in full")
    s.add_argument("key")
    s.set_defaults(func=cmd_show)
    s = sub.add_parser("decide", help="approve, modify, hold or dismiss findings in bulk")
    for a in ACTIONS:
        s.add_argument(f"--{a}", nargs="*", metavar="KEY", help=f"{a} these keys (comma or space separated)")
    s.add_argument("--where", help="also every finding matching kind=…,repo=…,role=…,status=… (| for or)")
    s.add_argument("--note", help="the reason (shown on the page; kept with the decision)")
    s.add_argument("--set", action="append", metavar="FIELD=VALUE", help="modify: title, proposal, priority, effort, repo")
    s.add_argument("--by", help="who decides (default: git user.name)")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_decide)
    s = sub.add_parser("apply", help="approved findings → roadmap and feature fragments (working tree)")
    s.add_argument("--write", action="store_true", help="write the files (default: show the plan)")
    s.add_argument("--show", action="store_true", help="print each file")
    s.set_defaults(func=cmd_apply)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not getattr(args, "func", None):
        return cmd_status(args)
    return int(args.func(args) or 0)
