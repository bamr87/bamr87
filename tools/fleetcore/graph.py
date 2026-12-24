#!/usr/bin/env python3
"""The fleet graph — everything the control plane manages and how it relates, as ONE model.

The hub already keeps a dozen partial maps: the registry (repos), the workflow
atlas (workflows → actions → published data), the switches map (loops → kill
switches), the agent inventory (agents → the sources they read → who writes
them), the feature index (features → requirements → tests), the roadmap, the
ADR and amendment logs, and four operator surfaces (the dash CLI, the console's
operations and API routes, the MCP tools, the console's pages). Each answers
its own question. None answers a question that crosses two of them: "what
depends on this file", "which loops read a source nobody writes", "what can a
person do in the terminal that an agent cannot do over MCP".

This module joins them. It reads only committed files and the checkout — no
network, no model, no write, no subprocess — so it gives the same answer in CI,
in the console and in an agent's MCP host (ADR 0010, docs/FLEET-GRAPH.md). The
one exception is `diff` against a git ref: its base is read from git objects by
graph_base.py, which never checks anything out over the working tree.

  build(root)        every node and edge, from the builders `graph.parts` names
  Graph.show(id)     one node with its edges, grouped by relation
  Graph.walk(id, …)  impact (what depends on it) or lineage (what it depends on)
  Graph.path(a, b)   the shortest chain of relations between two nodes
  check(graph)       findings: dangling edges, sources nobody writes, loops with
                     no workflow, scheduled workflows with no switch entry, and
                     the surface-parity gaps (an API route no MCP tool reaches,
                     a dash command no console operation runs)
  report(graph, ref) the change-impact report: impact grouped by kind, what to
                     regenerate, the findings it touches, as Markdown for a PR
  diff(base, head)   the nodes, edges and findings one graph adds or drops

  python3 -m fleetcore.graph [summary|find|show|impact|lineage|path|check|report|diff|export]   (tools/dash graph)

A node id is `<kind>:<key>` and is stable across builds; KINDS and RELS below
are the whole vocabulary, and a builder that needs a new one adds it there.

What is tunable is the `graph:` block of _data/fleet.yml, read through
fleetcore.settings (Config below): the console's cache, the default depth and
limit, the diff's base, the builders that run, each rule's severity and the
parity exemptions. A value the file leaves out is the committed schema's default.
"""
from __future__ import annotations

import argparse
import ast
import functools
import json
import re
import sys
from collections import Counter, deque
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from . import identity, settings, yamlio

SCHEMA = "fleet-graph/v1"  # bump on a breaking (non-additive) change
ROOT_DEFAULT = Path(__file__).resolve().parents[2]
HUB_DEFAULT = "bamr87/bamr87"

# kind (the id prefix) -> what a node of that kind is
KINDS = {
    "repo": "a repository: the hub or a registry project",
    "workflow": "a GitHub Actions workflow file in a repo",
    "action": "a composite action the hub provides",
    "ext": "an action or reusable workflow from outside the hub",
    "loop": "a switched loop (fleet.yml switches.loops)",
    "group": "a switch group (fleet.yml switches.groups)",
    "var": "a repository variable, by name",
    "secret": "a secret, by name only — never a value",
    "file": "a file in the hub checkout",
    "source": "a data source an agent reads (fleet.yml harness.sources, through _data/agents.yml)",
    "agent": "an AI agent (the inventory, _data/agents.yml)",
    "feature": "a user-facing feature (docs/features/features.yml)",
    "req": "a PRD requirement (FRn / NFRn)",
    "roadmap": "a roadmap entry (_data/roadmap.yml)",
    "adr": "an architecture decision record",
    "amendment": "a constitution amendment",
    "issue": "a GitHub issue named by a record, by number only",
    "cmd": "a tools/dash subcommand",
    "op": "a console operation (the job allowlist)",
    "route": "a console HTTP API route",
    "tool": "an MCP tool the console's layer serves",
    "page": "a console page",
}

# kind -> family: how a drawing groups and colours the kinds (the console's Graph
# page, the terminal dash), so both say the same. Closed like KINDS: a new kind
# names its family here. FAMILY_ORDER is the order the overview lays them out in.
FAMILIES: dict[str, str] = {
    "repo": "repos",
    "workflow": "code", "action": "code", "ext": "code", "file": "code",
    "loop": "control", "group": "control", "var": "control", "secret": "control",
    "agent": "agents", "source": "agents",
    "cmd": "surfaces", "op": "surfaces", "route": "surfaces", "tool": "surfaces", "page": "surfaces",
    "feature": "governance", "req": "governance", "roadmap": "governance", "adr": "governance",
    "amendment": "governance", "issue": "governance",
}
FAMILY_ORDER = ("repos", "code", "control", "agents", "surfaces", "governance")

# rel -> (what it says, which end depends on the other). "src": the source of
# the edge breaks when its target does; "dst": the target is produced or
# governed by the source; None: containment or reference, never traversed for
# impact (everything is owned by a repo, so following it would reach everything).
RELS: dict[str, tuple[str, str | None]] = {
    "manages": ("the hub manages a registry repo", None),
    "owns": ("a repo holds a workflow, action, loop or agent", None),
    "uses": ("a workflow or action calls an action or reusable workflow", "src"),
    "publishes": ("a workflow writes a committed data file", "dst"),
    "reads_var": ("a workflow reads a repository variable", "src"),
    "reads_secret": ("a workflow reads a secret", "src"),
    "runs": ("a loop runs a workflow; a console operation runs a dash command", "src"),
    "gated_by": ("a loop or workflow is switched by a repository variable", "src"),
    "in_group": ("a loop belongs to a switch group", "src"),
    "defined_in": ("an agent is defined by a workflow or a file", "src"),
    "part_of": ("an agent runs as part of a loop", "src"),
    "twin_of": ("a CI agent step and the local loop step that does the same work", None),
    "reads": ("an agent reads a data source", "src"),
    "writes": ("a workflow or agent is the declared writer of a data source", "dst"),
    "stored_at": ("a data source lives in a file", "src"),
    "serves": ("a feature serves a requirement", "dst"),
    "implemented_in": ("a feature's code", "src"),
    "documented_in": ("a feature's operator doc", None),
    "tested_by": ("a feature's test", None),
    "verified_by": ("a feature's user scenario", None),
    "targets": ("a roadmap entry is for a repo", None),
    "tracked_by": ("a roadmap entry or decision is delivered by an issue", None),
    "affects": ("an amendment or decision governs a feature or requirement", "dst"),
    "calls": ("an MCP tool calls a console API route", "src"),
}

SEVERITIES = ("error", "warn", "info")


@dataclass(frozen=True)
class Config:
    """The `graph:` block of _data/fleet.yml (tools/fleetcore/settings/models.py `Graph`).
    Each value the file leaves out, or gives in a shape the reader cannot use, is
    the committed schema's default; `severity` is merged over the default's map."""
    cache_s: float = 0.0
    depth: int = 1
    limit: int = 1
    diff_base: str = ""
    parts: tuple[str, ...] = ()
    severity: dict[str, str] = field(default_factory=dict)
    route_exempt: dict[str, str] = field(default_factory=dict)
    command_exempt: dict[str, str] = field(default_factory=dict)

    @classmethod
    def read(cls, s: settings.Settings) -> "Config":
        def get(key: str, kind: type, lo: int | None = None, hi: int | None = None):
            value, fallback = s.get(f"graph.{key}"), settings.default(f"graph.{key}")
            ok = isinstance(value, kind) and not isinstance(value, bool)
            value = value if ok else fallback
            return max(lo, min(hi, value)) if lo is not None else value

        def names(key: str) -> dict[str, str]:
            value = s.get(f"graph.{key}")
            return {str(k): str(v) for k, v in value.items()} if isinstance(value, dict) else {}

        sev = dict(settings.default("graph.severity") or {})
        sev.update({k: v for k, v in names("severity").items() if v in SEVERITIES})
        parts = s.get("graph.parts")
        return cls(cache_s=float(get("cache_s", int)), depth=get("depth", int, 1, 6), limit=get("limit", int, 1, 500),
                   diff_base=get("diff_base", str), severity=sev,
                   parts=tuple(str(p) for p in (parts if isinstance(parts, list) else settings.default("graph.parts"))),
                   route_exempt=names("route_exempt"), command_exempt=names("command_exempt"))


@functools.cache
def default_config() -> Config:
    """Every value at its default: a graph built by hand (a test, a saved export) has this."""
    return Config.read(settings.Settings({}, []))


def load_config(root: Path | str = ROOT_DEFAULT) -> Config:
    """The `graph:` block of the checkout at `root`, as that one file says (no instance overlay)."""
    return Config.read(settings.load(path=Path(root) / settings.FILE))

NWO_RX = re.compile(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$")
ISSUE_URL_RX = re.compile(r"github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull)/(\d+)")
WORKFLOW_FILE_RX = re.compile(r"^\.github/workflows/([\w.-]+)\.ya?ml$")
WRITER_WORKFLOW_RX = re.compile(r"\b([a-z][a-z0-9-]+)\.ya?ml\b")
REQ_RX = re.compile(r"^N?FR\d+$")
FEATURE_REF_RX = re.compile(r"\bHUB-\d{3}\b")
REQ_REF_RX = re.compile(r"\bN?FR\d+\b")
# `- **Status**: x` (ADRs) and `- **Status:** x` (amendments)
HEADER_RX = re.compile(r"^- \*\*([A-Za-z ]+):?\*\*:?\s*(.*)$")


class Graph:
    """Nodes by id and edges by (src, rel, dst). Mutated only by the builders."""

    def __init__(self, hub: str = HUB_DEFAULT, config: Config | None = None) -> None:
        self.hub = hub
        self.config = config or default_config()
        self.nodes: dict[str, dict] = {}
        self.edges: dict[tuple[str, str, str], dict] = {}
        self.inputs: list[dict] = []
        self.problems: list[str] = []
        self._out: dict[str, list[tuple[str, str]]] | None = None
        self._in: dict[str, list[tuple[str, str]]] | None = None

    # ------------------------------------------------------------- building
    def node(self, nid: str, label: str | None = None, **attrs) -> str:
        kind = nid.split(":", 1)[0]
        if kind not in KINDS:
            raise KeyError(f"unknown node kind in {nid!r}")
        n = self.nodes.get(nid)
        if n is None:
            n = self.nodes[nid] = {"id": nid, "kind": kind, "label": nid.split(":", 1)[1], "attrs": {}}
        if label:
            n["label"] = str(label)
        n["attrs"].update({k: v for k, v in attrs.items() if v not in (None, "", [], {})})
        return nid

    def edge(self, src: str, rel: str, dst: str, **attrs) -> None:
        if rel not in RELS:
            raise KeyError(f"unknown relation {rel!r}")
        self.edges.setdefault((src, rel, dst), {}).update({k: v for k, v in attrs.items() if v not in (None, "")})
        self._out = self._in = None

    def note_input(self, path: str, present: bool, count: int | None = None, why: str | None = None) -> None:
        self.inputs.append({"path": path, "present": present, "count": count, "problem": why})
        if why:
            self.problems.append(f"{path}: {why}")

    # -------------------------------------------------------------- reading
    def _index(self) -> None:
        if self._out is not None:
            return
        self._out, self._in = {}, {}
        for (s, rel, d) in sorted(self.edges):
            self._out.setdefault(s, []).append((rel, d))
            self._in.setdefault(d, []).append((rel, s))

    def out(self, nid: str) -> list[tuple[str, str]]:
        self._index()
        return self._out.get(nid, [])

    def into(self, nid: str) -> list[tuple[str, str]]:
        self._index()
        return self._in.get(nid, [])

    def brief(self, nid: str) -> dict:
        n = self.nodes.get(nid)
        return {"id": nid, "kind": nid.split(":", 1)[0], "label": n["label"] if n else nid.split(":", 1)[1]}

    def resolve(self, ref: str) -> str:
        """An id, or the one node whose id ends with the text given (`fleet-pulse`, `agents.yml`)."""
        if ref in self.nodes:
            return ref
        tail = [n for n in self.nodes if n.endswith(":" + ref) or n.endswith("/" + ref)]
        if len(tail) == 1:
            return tail[0]
        hits = tail or [n for n in self.nodes if ref.lower() in n.lower()]
        if len(hits) == 1:
            return hits[0]
        if not hits:
            raise KeyError(f"no node matches {ref!r}")
        more = " …" if len(hits) > 8 else ""
        raise KeyError(f"{ref!r} matches {len(hits)} nodes: {', '.join(sorted(hits)[:8])}{more}")

    def find(self, text: str = "", kind: str | None = None, limit: int = 50) -> dict:
        t = text.lower()
        hits = [n for n in self.nodes.values() if (not kind or n["kind"] == kind)
                and (not t or t in n["id"].lower() or t in n["label"].lower())]
        hits.sort(key=lambda n: n["id"])
        return {"count": len(hits), "nodes": [self.brief(n["id"]) for n in hits[:limit]]}

    def show(self, ref: str) -> dict:
        nid = self.resolve(ref)
        out: dict[str, list] = {}
        for rel, dst in self.out(nid):
            out.setdefault(rel, []).append(self.brief(dst) | self.edges[(nid, rel, dst)])
        inn: dict[str, list] = {}
        for rel, src in self.into(nid):
            inn.setdefault(rel, []).append(self.brief(src) | self.edges[(src, rel, nid)])
        return {"node": self.nodes[nid], "out": out, "in": inn}

    def walk(self, ref: str, mode: str = "impact", depth: int = 3, limit: int = 500) -> dict:
        """Impact: what breaks, goes stale or loses its ground when this node does.
        Lineage: what this node needs. Both follow only relations that carry a
        dependency (RELS), each in its own direction."""
        if mode not in ("impact", "lineage"):
            raise ValueError("mode must be impact or lineage")
        start = self.resolve(ref)
        seen = {start: 0}
        via: dict[str, dict] = {}
        queue = deque([start])
        while queue:
            cur = queue.popleft()
            if seen[cur] >= depth:
                continue
            steps = [(rel, other, "src") for rel, other in self.into(cur)]
            steps += [(rel, other, "dst") for rel, other in self.out(cur)]
            for rel, other, other_is in steps:
                dep = RELS[rel][1]
                if dep is None:
                    continue
                # the other end depends on `cur` when it is the end RELS names as dependent
                depends_on_cur = dep == other_is
                if depends_on_cur != (mode == "impact") or other in seen:
                    continue
                seen[other] = seen[cur] + 1
                via[other] = {"rel": rel, "from": cur}
                queue.append(other)
        rows = [self.brief(n) | {"depth": d, "via": via[n]} for n, d in seen.items() if n != start]
        rows.sort(key=lambda r: (r["depth"], r["kind"], r["id"]))
        by_kind = Counter(r["kind"] for r in rows)
        return {"node": self.brief(start), "mode": mode, "depth": depth, "count": len(rows),
                "by_kind": dict(sorted(by_kind.items())), "nodes": rows[:limit], "truncated": len(rows) > limit}

    def path(self, a: str, b: str) -> dict:
        """The shortest chain between two nodes, ignoring direction; containment
        (`owns`, `manages`) is used only when nothing else connects them."""
        src, dst = self.resolve(a), self.resolve(b)
        for skip in ({"owns", "manages"}, set()):
            prev: dict[str, tuple[str, str, str]] = {}
            queue, seen = deque([src]), {src}
            while queue and dst not in seen:
                cur = queue.popleft()
                steps = [(rel, o, "->") for rel, o in self.out(cur)] + [(rel, o, "<-") for rel, o in self.into(cur)]
                for rel, other, arrow in steps:
                    if rel in skip or other in seen:
                        continue
                    seen.add(other)
                    prev[other] = (cur, rel, arrow)
                    queue.append(other)
            if dst in seen:
                hops, cur = [], dst
                while cur != src:
                    p, rel, arrow = prev[cur]
                    hops.append({"from": p, "rel": rel, "direction": arrow, "to": cur})
                    cur = p
                return {"from": src, "to": dst, "length": len(hops), "hops": hops[::-1], "containment": not skip,
                        "nodes": [self.brief(n) for n in [src, *(h["to"] for h in hops[::-1])]]}
        return {"from": src, "to": dst, "length": None, "hops": [], "containment": False,
                "nodes": [self.brief(src), self.brief(dst)]}

    def kind_links(self) -> list[dict]:
        """Every (kind, relation, kind) the edges use, with how many edges: the overview's lines."""
        links = Counter((s.split(":", 1)[0], rel, d.split(":", 1)[0]) for (s, rel, d) in self.edges)
        return [{"from": a, "rel": r, "to": b, "count": n} for (a, r, b), n in sorted(links.items())]

    def hubs(self, limit: int = 8) -> list[dict]:
        """The nodes with the most edges, in or out, most first: where a reader starts. An edge from a
        node to itself counts once, as out."""
        out: Counter = Counter()
        inn: Counter = Counter()
        for (s, _, d) in self.edges:
            out[s] += 1
            if d != s:
                inn[d] += 1
        total = {n: out[n] + inn[n] for n in out.keys() | inn.keys() if n in self.nodes}
        top = sorted(total, key=lambda n: (-total[n], n))[:max(0, limit)]
        return [self.brief(n) | {"in": inn[n], "out": out[n], "edges": total[n]} for n in top]

    def summary(self) -> dict:
        kinds = Counter(n["kind"] for n in self.nodes.values())
        rels = Counter(rel for (_, rel, _) in self.edges)
        return {"schema": SCHEMA, "hub": self.hub, "nodes": len(self.nodes), "edges": len(self.edges),
                "by_kind": dict(sorted(kinds.items())), "by_rel": dict(sorted(rels.items())),
                "kind_links": self.kind_links(), "hubs": self.hubs(), "inputs": self.inputs, "problems": self.problems,
                "config": {"cache_s": self.config.cache_s, "depth": self.config.depth, "limit": self.config.limit,
                           "diff_base": self.config.diff_base, "file": settings.FILE, "block": "graph"}}

    def starts(self, ref: str) -> list[str]:
        """The nodes a reference names: a file in the hub's checkout (its own node
        and every hub node defined in it; another repo's file of the same name is
        not this one), else one node by id or unique tail."""
        path, hub = ref.removeprefix("file:"), self.hub.lower()
        hits = sorted(nid for nid, n in self.nodes.items() if nid == f"file:{path}" or (
            n["attrs"].get("file") == path and (n["kind"] not in ("workflow", "action") or nid.split(":")[1] == hub)))
        return hits or [self.resolve(ref)]

    def to_doc(self, kind: str | None = None) -> dict:
        """The whole graph, or one kind's nodes and every edge that touches them."""
        keep = sorted(k for k, n in self.nodes.items() if not kind or n["kind"] == kind)
        ids = set(keep)
        edges = sorted(e for e in self.edges if not kind or e[0] in ids or e[2] in ids)
        return {"schema": SCHEMA, "hub": self.hub, "kinds": KINDS, "families": FAMILIES,
                "rels": {r: {"means": m, "dependent": d} for r, (m, d) in RELS.items()},
                "nodes": [self.nodes[k] for k in keep],
                "edges": [{"from": s, "rel": r, "to": d} | self.edges[(s, r, d)] for (s, r, d) in edges],
                "inputs": self.inputs, "problems": self.problems, "config": asdict(self.config)}

    @classmethod
    def from_doc(cls, doc: object) -> "Graph":
        """A graph again from what `export` wrote: the base of a diff against a saved export."""
        if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
            raise ValueError(f"not a {SCHEMA} export")
        cfg = doc.get("config")  # its severities and exemptions, so its findings are the ones it had
        g = cls(str(doc.get("hub") or HUB_DEFAULT),
                Config.read(settings.Settings({"graph": cfg}, [])) if isinstance(cfg, dict) else None)
        try:
            for n in doc.get("nodes") or []:
                g.node(n["id"], n.get("label"), **(n.get("attrs") or {}))
            for e in doc.get("edges") or []:
                g.edge(e["from"], e["rel"], e["to"], **{k: v for k, v in e.items() if k not in ("from", "rel", "to")})
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"the export is malformed: {exc}") from None
        g.inputs, g.problems = list(doc.get("inputs") or []), list(doc.get("problems") or [])
        return g


# --------------------------------------------------------------------------- #
# inputs
# --------------------------------------------------------------------------- #
def _yaml(g: Graph, root: Path, rel: str):
    p = root / rel
    if not p.is_file():
        g.note_input(rel, False)
        return None
    try:
        doc = yamlio.load(p)
    except (OSError, yaml.YAMLError) as exc:
        g.note_input(rel, True, why=f"unreadable ({exc.__class__.__name__})")
        return None
    return doc


def _text(g: Graph, root: Path, rel: str) -> str | None:
    p = root / rel
    if not p.is_file():
        g.note_input(rel, False)
        return None
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        g.note_input(rel, True, why=f"unreadable ({exc.__class__.__name__})")
        return None


def nwo_of(url: str) -> str | None:
    m = NWO_RX.search(str(url or "").strip())
    return m.group(1) if m else None


def repo_id(nwo: str) -> str:
    return f"repo:{nwo.lower()}"


def workflow_id(nwo: str, stem: str) -> str:
    return f"workflow:{nwo.lower()}:{stem}"


def _file(g: Graph, root: Path, rel: str) -> str:
    rel = str(rel).strip()
    rel = rel[2:] if rel.startswith("./") else rel
    return g.node(f"file:{rel}", rel, exists=(root / rel).exists())


# --------------------------------------------------------------------------- #
# builders — one per part, each tolerant of a missing input
# --------------------------------------------------------------------------- #
def build_registry(g: Graph, root: Path, fleet: dict) -> None:
    hub = repo_id(g.hub)
    g.node(hub, g.hub, hub=True)
    rows = _yaml(g, root, "_data/projects.yml")
    if not isinstance(rows, list):
        return
    owners = {o.lower() for o in identity.from_settings(fleet).declared_owners} or {g.hub.split("/")[0].lower()}
    n = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        nwo = nwo_of(row.get("repo_url")) or f"{g.hub.split('/')[0]}/{row.get('name')}"
        rid = g.node(repo_id(nwo), nwo, name=row.get("name"), category=row.get("category"), status=row.get("status"),
                     branch=row.get("branch"), path=row.get("submodule_path"),
                     auto_evolve=bool(row.get("auto_evolve")) or None,
                     external=(nwo.split("/")[0].lower() not in owners) or None)
        g.edge(hub, "manages", rid)
        n += 1
    g.note_input("_data/projects.yml", True, n)


def _atlas(root: Path):
    loaded = sys.modules.get("workflow_atlas")
    if loaded is not None:  # one reader for every tree, a diff's base included: it is given the root it reads
        return loaded
    gen = str(root / ".github" / "scripts" / "dash-gen")
    if gen not in sys.path:  # once: a console that rebuilds the graph must not grow sys.path each time
        sys.path.insert(0, gen)
    import workflow_atlas  # noqa: WPS433 — dash-gen's own module, only when asked
    return workflow_atlas


def build_workflows(g: Graph, root: Path, fleet: dict) -> None:
    """The hub's `.github/`, through the workflow atlas's own parser."""
    try:
        atlas = _atlas(root).scan(root, fleet, g.hub)
    except Exception as exc:  # noqa: BLE001 — the atlas failing is reported as a missing part, not raised
        g.note_input(".github/workflows", (root / ".github" / "workflows").is_dir(),
                     why=f"workflow atlas failed ({exc.__class__.__name__}: {exc})"[:200])
        return
    hub = repo_id(g.hub)
    for act in atlas["actions"]:
        aid = g.node(f"action:{g.hub.lower()}:{act['id']}", act.get("name") or act["id"], file=act["file"])
        g.edge(hub, "owns", aid)
    for wf in atlas["workflows"]:
        wid = g.node(workflow_id(g.hub, wf["id"]), wf.get("name") or wf["id"], file=wf["file"], group=wf.get("group"),
                     triggers=wf.get("triggers"), crons=[c["cron"] for c in wf.get("crons") or []],
                     ai=bool(wf.get("ai_sites")) or None, opens_prs=wf.get("opens_prs") or None,
                     models=sorted({s["model"] for s in wf.get("ai_sites") or [] if s.get("model")}))
        g.edge(hub, "owns", wid)
        for ref in wf.get("uses") or []:
            g.edge(wid, "uses", _use_target(g, ref), ver=ref.get("ver"))
        for path in wf.get("publishes") or []:
            g.edge(wid, "publishes", _file(g, root, path))
        for name in wf.get("vars") or []:
            g.edge(wid, "reads_var", g.node(f"var:{name}"))
        for name in wf.get("secrets") or []:
            g.edge(wid, "reads_secret", g.node(f"secret:{name}"))
        for name in wf.get("switches") or []:
            g.edge(wid, "gated_by", g.node(f"var:{name}"))
    wa = _atlas(root)
    for act in atlas["actions"]:
        for raw in act.get("uses") or []:
            g.edge(f"action:{g.hub.lower()}:{act['id']}", "uses", _use_target(g, wa._ref(raw)))
    g.note_input(".github/workflows", True, len(atlas["workflows"]))
    g.note_input(".github/actions", True, len(atlas["actions"]))


def _use_target(g: Graph, ref: dict) -> str:
    """A `uses:` reference as a node: a hub action or workflow, or an external one."""
    owner = (ref.get("owner") or g.hub).lower()
    if ref.get("kind") == "action" and owner == g.hub.lower():
        return g.node(f"action:{owner}:{ref['target']}")
    if ref.get("kind") == "workflow" and owner == g.hub.lower():
        return g.node(workflow_id(owner, ref["target"]))
    if ref.get("kind") in ("action", "workflow"):
        return g.node(f"ext:{owner}/{ref['target']}", external=True)
    target = str(ref.get("target") or ref.get("ref") or "unknown").split("@", 1)[0]
    return g.node(f"ext:{target}", external=True)


def build_switches(g: Graph, root: Path, fleet: dict) -> None:
    sw = fleet.get("switches") if isinstance(fleet.get("switches"), dict) else {}
    for name, spec in (sw.get("groups") or {}).items():
        g.node(f"group:{name}", name, state=(spec or {}).get("state"))
    loops = sw.get("loops") or {}
    for lid, spec in loops.items():
        if not isinstance(spec, dict):
            continue
        gate = spec.get("gate") if isinstance(spec.get("gate"), dict) else {}
        nid = g.node(f"loop:{lid}", lid, repo=spec.get("repo"), default=spec.get("default"), state=spec.get("state"),
                     cron=spec.get("cron"), semantics=gate.get("semantics"), scope=spec.get("scope"))
        nwo = str(spec.get("repo") or g.hub)
        g.edge(g.node(repo_id(nwo), nwo), "owns", nid)
        m = WORKFLOW_FILE_RX.match(str(spec.get("workflow") or ""))
        if m:
            g.edge(nid, "runs", g.node(workflow_id(nwo, m.group(1))))
        if gate.get("name"):
            g.edge(nid, "gated_by", g.node(f"var:{gate['name']}"), kind=gate.get("kind"))
        if spec.get("group"):
            g.edge(nid, "in_group", g.node(f"group:{spec['group']}"))
    for key, cron in (fleet.get("schedule") or {}).items():
        stem = str(key).replace("_", "-")
        stem = {"rotate-tokens": "token-rotation"}.get(stem, stem)
        wid = workflow_id(g.hub, stem)
        if wid in g.nodes:
            g.node(wid, schedule_key=str(key), declared_cron=str(cron))
    g.note_input("_data/fleet.yml switches.loops", bool(loops), len(loops))


def build_fleet(g: Graph, root: Path, fleet: dict) -> None:
    """Every other repo's AI workflows and crons, from the committed scan."""
    reg = _yaml(g, root, "_data/harness_registry.yml")
    if not isinstance(reg, dict):
        return
    n = 0
    for repo in reg.get("repos") or []:
        nwo = str(repo.get("nwo") or "")
        if not nwo or nwo.lower() == g.hub.lower():
            continue
        rid = g.node(repo_id(nwo), nwo, archived=repo.get("archived") or None, scanned=repo.get("scanned"))
        for h in repo.get("harnesses") or []:
            m = WORKFLOW_FILE_RX.match(str(h.get("path") or ""))
            if not m:
                continue
            wid = g.node(workflow_id(nwo, m.group(1)), h.get("workflow"), file=h.get("path"), ai=True,
                         agent_kind=h.get("kind"), triggers=h.get("triggers"), crons=h.get("crons"),
                         models=[h["model"]] if h.get("model") else None, kit=h.get("kit"))
            g.edge(rid, "owns", wid)
            if h.get("switch"):
                g.edge(wid, "gated_by", g.node(f"var:{h['switch']}"))
            n += 1
    for row in reg.get("schedule") or []:
        owner = next((r.get("nwo") for r in reg.get("repos") or [] if r.get("repo") == row.get("repo")), None)
        m = WORKFLOW_FILE_RX.match(str(row.get("path") or ""))
        if not owner or not m or owner.lower() == g.hub.lower():
            continue
        wid = g.node(workflow_id(owner, m.group(1)), row.get("workflow"), file=row.get("path"),
                     ai=row.get("ai") or None)
        crons = sorted(set((g.nodes[wid]["attrs"].get("crons") or []) + [str(row.get("cron"))]))
        g.node(wid, crons=crons)
        g.edge(g.node(repo_id(owner), owner), "owns", wid)
    g.note_input("_data/harness_registry.yml", True, n)


def build_agents(g: Graph, root: Path, fleet: dict) -> None:
    doc = _yaml(g, root, "_data/agents.yml")
    if not isinstance(doc, dict):
        return
    agents = [a for a in doc.get("agents") or [] if isinstance(a, dict) and a.get("id")]
    ids = {a["id"] for a in agents}
    for sid, spec in (doc.get("sources") or {}).items():
        spec = spec if isinstance(spec, dict) else {}
        writer = spec.get("writer")
        snode = g.node(f"source:{sid}", sid, path=spec.get("path"), writer=writer,
                       slo=spec.get("slo") or (f"{spec['slo_days']}d" if spec.get("slo_days") else None))
        for path in re.findall(r"[\w./-]+\.(?:ya?ml|sqlite|json)", str(spec.get("path") or "")):
            g.edge(snode, "stored_at", _file(g, root, path))
        if isinstance(writer, str) and writer in ids:
            g.edge(g.node(f"agent:{writer}"), "writes", snode)
        elif isinstance(writer, str):
            for stem in WRITER_WORKFLOW_RX.findall(writer):
                wid = workflow_id(g.hub, stem)
                if wid in g.nodes:
                    g.edge(wid, "writes", snode)
    for a in agents:
        nwo = str(a.get("repo") or g.hub)
        aid = g.node(f"agent:{a['id']}", a["id"], agent_kind=a.get("kind"), category=a.get("category"),
                     model=a.get("model"), trigger=a.get("trigger"), where=a.get("where"),
                     per_run_usd=(a.get("budget") or {}).get("per_run_usd"), run_record=a.get("run_record"),
                     gaps=a.get("gaps"), local_entry=a.get("local_entry"))
        g.edge(g.node(repo_id(nwo), nwo), "owns", aid)
        where = str(a.get("where") or "")
        m = WORKFLOW_FILE_RX.match(where)
        if m:
            g.edge(aid, "defined_in", g.node(workflow_id(nwo, m.group(1))))
        elif where and nwo.lower() == g.hub.lower():
            g.edge(aid, "defined_in", _file(g, root, where))
        for sid in (a.get("reads") or {}):
            g.edge(aid, "reads", g.node(f"source:{sid}"))
        switch = a.get("switch") if isinstance(a.get("switch"), dict) else {}
        if switch.get("loop"):
            g.edge(aid, "part_of", g.node(f"loop:{switch['loop']}"))
        if switch.get("variable"):
            g.edge(aid, "gated_by", g.node(f"var:{switch['variable']}"))
        for other in a.get("counterparts") or []:
            if other in ids:
                g.edge(aid, "twin_of", g.node(f"agent:{other}"))
    g.note_input("_data/agents.yml", True, len(agents))


def _headers(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines()[:30]:
        m = HEADER_RX.match(line)
        if m:
            out[m.group(1).strip().lower()] = m.group(2).strip()
    return out


def build_governance(g: Graph, root: Path, fleet: dict) -> None:
    feats = _yaml(g, root, "docs/features/features.yml")
    rows = feats.get("features") if isinstance(feats, dict) else feats
    n = 0
    for f in rows if isinstance(rows, list) else []:
        if not isinstance(f, dict) or not f.get("id"):
            continue
        fid = g.node(f"feature:{f['id']}", f.get("title"), status=f.get("status"), surface=f.get("surface"))
        for req in f.get("prd") or []:
            if REQ_RX.match(str(req)):
                g.edge(fid, "serves", g.node(f"req:{req}"))
        link = f.get("link")
        if isinstance(link, str) and link.startswith("/"):  # a ui feature's link is its console page
            g.edge(fid, "implemented_in", g.node(f"page:/{link.strip('/')}"))
        elif isinstance(link, str) and link and not link.startswith("http"):
            g.edge(fid, "implemented_in", _file(g, root, link))
        if isinstance(f.get("docs"), str) and not f["docs"].startswith("http"):
            g.edge(fid, "documented_in", _file(g, root, f["docs"].split("#", 1)[0]))
        for rel, key in (("tested_by", "tests"), ("verified_by", "scenarios")):
            for path in f.get(key) or []:
                if isinstance(path, str):  # `{na: reason}` records why a feature has none
                    g.edge(fid, rel, _file(g, root, path))
        n += 1
    if rows is not None:
        g.note_input("docs/features/features.yml", True, n)

    road = _yaml(g, root, "_data/roadmap.yml")
    n = 0
    for r in road if isinstance(road, list) else []:
        if not isinstance(r, dict) or not r.get("id"):
            continue
        rid = g.node(f"roadmap:{r['id']}", r.get("title"), status=r.get("status"), priority=r.get("priority"))
        nwo = nwo_of(r.get("repo_url"))
        if nwo:
            g.edge(rid, "targets", g.node(repo_id(nwo), nwo))
        m = ISSUE_URL_RX.search(str(r.get("issue_url") or ""))
        if m:
            g.edge(rid, "tracked_by", g.node(f"issue:{m.group(1).lower()}#{m.group(2)}"))
        n += 1
    if road is not None:
        g.note_input("_data/roadmap.yml", True, n)

    for kind, folder in (("adr", "docs/adr"), ("amendment", "docs/amendments")):
        d = root / folder
        files = sorted(d.glob("[0-9][0-9][0-9][0-9]-*.md")) if d.is_dir() else []
        n = 0
        for p in files:
            if p.name.startswith("0000-"):
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            head = _headers(text)
            title = re.sub(r"^#\s*(?:ADR\s+)?\d{4}\s*[—-]\s*", "", text.split("\n", 1)[0]).strip()
            nid = g.node(f"{kind}:{p.name[:4]}", title[:160], status=head.get("status"),
                         file=p.relative_to(root).as_posix())
            m = re.search(r"#(\d+)", head.get("tracking", ""))
            if m:
                g.edge(nid, "tracked_by", g.node(f"issue:{g.hub.lower()}#{m.group(1)}"))
            refs = head.get("affects", "") if kind == "amendment" else ""
            for fid in sorted(set(FEATURE_REF_RX.findall(refs))):
                if f"feature:{fid}" in g.nodes:
                    g.edge(nid, "affects", f"feature:{fid}")
            for req in sorted(set(REQ_REF_RX.findall(refs))):
                if f"req:{req}" in g.nodes:
                    g.edge(nid, "affects", f"req:{req}")
            n += 1
        g.note_input(folder, d.is_dir(), n)


# ------------------------------------------------------------------ surfaces
CMD_RX = re.compile(r"^\s{4}([a-z][a-z0-9-]*)(?:\|[-a-z]+)*\)\s+cmd_\w+", re.M)
ROUTE_RX = re.compile(r"^[ \t]*@app\.(get|post|put|delete|patch|websocket)\(\s*\"([^\"]+)\"", re.M)
#: Where the console's routes and the MCP layer's tools are written: the main module of each, then the
#: sibling modules that hold what outgrew it (docs/ARCHITECTURE.md). A sibling that is absent is skipped.
ROUTE_FILES = ("tools/console/app.py", "tools/console/pr_api.py")
TOOL_FILES = ("tools/console/mcp_layer/server.py", "tools/console/mcp_layer/pr_tools.py")
OP_CMD_RX = re.compile(r"(?:DASH_GEN|DASH|TOOLS\s*/\s*\"dash\"\))\s*,\s*\"([a-z][a-z0-9-]*)\"")
# dash-gen subcommands that are spelled differently from the `tools/dash` command that runs them
GEN_TO_CMD = {"harnesses": "harnesses", "ai-usage": "gen", "health": "monitor", "targets": "gen", "readme": "gen",
              "scout": "scout", "issues": "issues", "ai-run": "ai"}


def _dict_literal(tree: ast.Module, name: str) -> ast.Dict | None:
    for node in tree.body:
        target = None
        if isinstance(node, ast.AnnAssign):
            target = node.target
        elif isinstance(node, ast.Assign):
            target = node.targets[0]
        if isinstance(target, ast.Name) and target.id == name and isinstance(node.value, ast.Dict):
            return node.value
    return None


def _op_command(src: str, tree: ast.Module, value: ast.AST, cmds: set[str]) -> str | None:
    """The dash command an operation's argv runs, read from its source."""
    seg = ast.get_source_segment(src, value) or ""
    if isinstance(value, ast.Name):
        fn = next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == value.id), None)
        seg = ast.get_source_segment(src, fn) or "" if fn else ""
    elif not isinstance(value, ast.Lambda):
        return None
    for word in OP_CMD_RX.findall(seg):
        word = word if word in cmds else GEN_TO_CMD.get(word)
        if word in cmds:
            return word
    return None


def _route_key(path: str) -> str:
    return re.sub(r"\{[^}]*\}", "{}", path.split("?", 1)[0]).rstrip("/") or "/"


def _same_shape(a: str, b: str) -> bool:
    """Two route keys name one route when they match segment by segment, `{}` standing for any one segment."""
    xs, ys = a.split("/"), b.split("/")
    return len(xs) == len(ys) and all(x == y or "{}" in (x, y) for x, y in zip(xs, ys))


def _literals(fn: ast.AST) -> set[str]:
    """Every `/api/…` path a function names, f-string placeholders as `{}`."""
    out = set()
    parts: set[int] = set()  # the constant pieces of an f-string are not paths of their own
    for node in ast.walk(fn):
        if isinstance(node, ast.JoinedStr):
            parts.update(id(v) for v in node.values)
            text = "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
            if text.startswith("/api/"):
                out.add(_route_key(text))
    for node in ast.walk(fn):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in parts \
                and node.value.startswith("/api/"):
            out.add(_route_key(node.value))
    return out


def _is_tool(fn: ast.FunctionDef) -> bool:
    for dec in fn.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Attribute) and target.attr == "tool":
            return True
    return False


def mcp_tools(src: str) -> dict[str, dict]:
    """tool name -> {routes, write} from the layer's source: the `/api/` paths
    each tool's body names, following calls to helpers and to other tools."""
    tree = ast.parse(src)
    fns = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    direct = {name: _literals(fn) for name, fn in fns.items()}
    calls = {name: {c.func.id for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                    and c.func.id in fns and c.func.id != name} for name, fn in fns.items()}
    for _ in range(4):  # helpers of helpers; the layer nests two deep
        for name in fns:
            for callee in calls[name]:
                direct[name] |= direct[callee]
    writes = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If):
            for sub in ast.walk(node):
                if isinstance(sub, ast.FunctionDef) and _is_tool(sub):
                    writes.add(sub.name)
    return {name: {"routes": sorted(direct[name]), "write": name in writes} for name, fn in fns.items() if _is_tool(fn)}


def build_surfaces(g: Graph, root: Path, fleet: dict) -> None:
    dash = _text(g, root, "tools/dash")
    cmds = set(CMD_RX.findall(dash or ""))
    for c in sorted(cmds):
        g.node(f"cmd:{c}", f"dash {c}")
    if dash is not None:
        g.note_input("tools/dash", True, len(cmds))

    core = _text(g, root, "tools/console/core.py")
    if core is not None:
        try:
            tree = ast.parse(core)
            ops = _dict_literal(tree, "OPS")
        except SyntaxError as exc:
            tree, ops = None, None
            g.note_input("tools/console/core.py", True, why=f"unparseable ({exc.msg})")
        n = 0
        for key, value in zip(ops.keys, ops.values) if ops else []:
            if not (isinstance(key, ast.Constant) and isinstance(value, ast.Call)):
                continue
            kw = {k.arg: k.value for k in value.keywords}
            title = kw["title"].value if isinstance(kw.get("title"), ast.Constant) else None
            group = kw["group"].value if isinstance(kw.get("group"), ast.Constant) else None
            oid = g.node(f"op:{key.value}", title, group=group, confirm=("remote" in kw or "confirm" in kw) or None)
            cmd = _op_command(core, tree, kw.get("argv"), cmds)
            if cmd:
                g.edge(oid, "runs", f"cmd:{cmd}")
            n += 1
        if ops:
            g.note_input("tools/console/core.py OPS", True, n)

    routes: dict[str, list[str]] = {}
    for rel in ROUTE_FILES:
        app = _text(g, root, rel) if rel == ROUTE_FILES[0] or (root / rel).is_file() else None
        found = ROUTE_RX.findall(app or "")
        for method, path in found:
            nid = g.node(f"route:{method.upper()} {path}", f"{method.upper()} {path}")
            routes.setdefault(_route_key(path), []).append(nid)
        if app is not None:
            g.note_input(rel, True, len(found))

    for rel in TOOL_FILES:
        layer = _text(g, root, rel) if rel == TOOL_FILES[0] or (root / rel).is_file() else None
        if layer is None:
            continue
        try:
            tools = mcp_tools(layer)
        except SyntaxError as exc:
            tools = {}
            g.note_input(rel, True, why=f"unparseable ({exc.msg})")
        for name, info in sorted(tools.items()):
            tid = g.node(f"tool:{name}", name, write=info["write"] or None)
            for key in info["routes"]:
                # a write tool reaches the route's writing methods, a read tool its GET; a path the tool
                # builds (`/api/index/{mode}`) reaches every route of that shape
                for rkey, rids in routes.items():
                    if rkey != key and not _same_shape(key, rkey):
                        continue
                    for rid in rids:
                        if info["write"] or rid.startswith("route:GET "):
                            g.edge(tid, "calls", rid)
        if tools:
            g.note_input(rel, True, len(tools))

    snap = _text(g, root, "tools/console/snapshot.py")
    if snap is not None:
        try:
            pages = _dict_literal(ast.parse(snap), "STATIC_ROUTES")
        except SyntaxError:
            pages = None
        n = 0
        for key, value in zip(pages.keys, pages.values) if pages else []:
            title = value.elts[0] if isinstance(value, ast.Tuple) and value.elts else None
            if isinstance(key, ast.Constant) and isinstance(title, ast.Constant):
                g.node(f"page:/{key.value}", title.value)
                n += 1
        g.note_input("tools/console/snapshot.py STATIC_ROUTES", bool(pages), n)


BUILDERS = {"registry": build_registry, "workflows": build_workflows, "switches": build_switches,
            "fleet": build_fleet, "agents": build_agents, "governance": build_governance, "surfaces": build_surfaces}


def build(root: Path | str = ROOT_DEFAULT, parts: tuple[str, ...] | None = None) -> Graph:
    """The graph of the checkout at `root`: the builders `parts` names, else the
    ones its `graph.parts` setting names. An unknown part given here is a
    KeyError; one in the file is skipped and reported among the problems."""
    root = Path(root)
    s = settings.load(path=root / settings.FILE)
    fleet = s.values if isinstance(s.values, dict) else {}
    cfg = Config.read(s)
    g = Graph(identity.from_settings(fleet).repo or HUB_DEFAULT, cfg)
    for part in parts if parts is not None else cfg.parts:
        if part not in BUILDERS:
            if parts is not None:
                raise KeyError(f"unknown part {part!r} (known: {', '.join(BUILDERS)})")
            g.problems.append(f"{settings.FILE} graph.parts: no builder called {part!r} (known: {', '.join(BUILDERS)})")
            continue
        BUILDERS[part](g, root, fleet)
    return g


# --------------------------------------------------------------------------- #
# checks
# --------------------------------------------------------------------------- #
# id -> (what it means, the fix). Each rule's severity is the `graph.severity`
# setting (Config): error fails `dash graph check`, warn fails it with --strict.
RULES: dict[str, tuple[str, str]] = {
    "dangling-edge": (
        "an edge names a node that no builder declared",
        "a builder bug: declare the node where the edge is added"),
    "source-without-writer": (
        "an agent reads a data source that nothing is declared to write",
        "give it a writer in _data/fleet.yml harness.sources, or stop reading it (constitution § 29.4)"),
    "loop-without-workflow": (
        "a switched hub loop names a workflow file the hub does not have",
        "fix the `workflow:` path in _data/fleet.yml switches.loops, or remove the entry"),
    "scheduled-without-loop": (
        "a hub workflow runs on a cron and no entry of the switches map runs it",
        "add it to _data/fleet.yml switches.loops (constitution § 17.1), or record its exemption there"),
    "uses-missing": (
        "a workflow or action calls a hub action or workflow that does not exist",
        "fix the `uses:` path"),
    "feature-file-missing": (
        "a feature names code, a doc, a test or a scenario that is not in the checkout",
        "fix the path in docs/features/features.yml"),
    "route-without-tool": (
        "a console API route that returns data has no MCP tool that calls it",
        "add a read tool over it in tools/console/mcp_layer/server.py, or list it in _data/fleet.yml graph.route_exempt with the reason"),
    "command-without-operation": (
        "a dash command no console operation runs: the browser and an agent over MCP cannot start it",
        "add an operation to tools/console/core.py OPS, or list it in _data/fleet.yml graph.command_exempt with the reason"),
}

# rule -> the file its fix is made in: where a finding sends the person who acts on it
RULE_FILES: dict[str, str] = {
    "dangling-edge": "tools/fleetcore/graph.py",
    "source-without-writer": settings.FILE,
    "loop-without-workflow": settings.FILE,
    "scheduled-without-loop": settings.FILE,
    "uses-missing": ".github/workflows",
    "feature-file-missing": "docs/features/features.yml",
    "route-without-tool": "tools/console/mcp_layer/server.py",
    "command-without-operation": "tools/console/core.py",
}


def route_exempt(path: str, exempt: dict[str, str]) -> str | None:
    """Why a route needs no MCP tool, from `graph.route_exempt`: a key ending in `*` is a prefix."""
    for key, why in exempt.items():
        if path == key or (key.endswith("*") and path.startswith(key[:-1])):
            return why
    return None


def _finding(rule: str, severity: str, node: str, message: str, file: str | None = None) -> dict:
    return {"rule": rule, "severity": severity, "node": node, "message": message, "file": file or RULE_FILES[rule]}


def check(g: Graph) -> list[dict]:
    out: list[dict] = []

    cfg = g.config

    def add(rule: str, node: str, message: str, file: str | None = None) -> None:
        out.append(_finding(rule, cfg.severity.get(rule, "warn"), node, message, file))

    def tail(nid: str) -> str:
        return nid.split(":", 2)[-1]

    for (s, rel, d) in sorted(g.edges):
        for end in (s, d):
            if end not in g.nodes:
                add("dangling-edge", end, f"{s} —{rel}→ {d}")
    hub = g.hub.lower()
    for n in sorted(g.nodes.values(), key=lambda n: n["id"]):
        nid, kind, attrs, label = n["id"], n["kind"], n["attrs"], n["label"]
        sources = [(rel, src) for rel, src in g.into(nid)]
        if kind == "source" and not attrs.get("writer"):
            readers = sum(1 for rel, _ in sources if rel == "reads")
            if readers:
                add("source-without-writer", nid, f"{label} is read by {readers} agent(s) and has no writer")
        if kind == "loop" and str(attrs.get("repo") or "").lower() == hub:
            for rel, dst in g.out(nid):
                if rel == "runs" and "file" not in g.nodes[dst]["attrs"]:
                    add("loop-without-workflow", nid, f"{label} runs {tail(dst)}.yml, which the hub does not have")
        if kind == "workflow" and nid.startswith(f"workflow:{hub}:") and attrs.get("crons"):
            if not any(rel == "runs" and src.startswith("loop:") for rel, src in sources):
                crons = ", ".join(attrs["crons"])
                add("scheduled-without-loop", nid, f"{attrs.get('file')} runs on {crons} with no switches.loops entry")
        if kind in ("workflow", "action") and nid.split(":")[1] == hub and "file" not in attrs:
            callers = sorted(tail(src) for rel, src in sources if rel == "uses")
            if callers:
                first = next((src for rel, src in sources if rel == "uses"), "")
                add("uses-missing", nid, f"called by {', '.join(callers[:4])} and not in the hub",
                    g.nodes.get(first, {}).get("attrs", {}).get("file"))
        if kind == "file" and attrs.get("exists") is False:
            feats = sorted({tail(src) for _, src in sources if src.startswith("feature:")})
            if feats:
                add("feature-file-missing", nid, f"{label} is named by {', '.join(feats[:4])}")
        if kind == "route" and label.startswith("GET /api") and not sources:
            if route_exempt(label.split(" ", 1)[1], cfg.route_exempt) is None:
                add("route-without-tool", nid, f"{label} is served to the page and reachable by no MCP tool")
        if kind == "cmd" and not sources and tail(nid) not in cfg.command_exempt:
            add("command-without-operation", nid, f"`tools/{label}` has no console operation")
    return out


def tally(findings: list[dict]) -> dict:
    out = {"error": 0, "warn": 0, "info": 0}
    for f in findings:
        out[f["severity"]] += 1
    return out


def check_doc(g: Graph) -> dict:
    findings = check(g)
    by_rule = Counter(f["rule"] for f in findings)
    return {"tally": tally(findings), "by_rule": dict(sorted(by_rule.items())), "findings": findings,
            "rules": [{"id": r, "severity": g.config.severity.get(r, "warn"), "means": m, "fix": fx, "file": RULE_FILES[r]}
                      for r, (m, fx) in RULES.items()]}


# --------------------------------------------------------------------------- #
# the change-impact report and the diff of two graphs
# --------------------------------------------------------------------------- #
REPORT_ROWS = 40  # per kind in the Markdown; the data keeps every row


def report(g: Graph, ref: str, depth: int = 3) -> dict:
    """What depends on a node, or on every hub node a file defines, grouped by
    kind; what would need regenerating or refreshing (a file a workflow
    publishes, a source a writer keeps); and the open findings on any of it.
    `markdown` is the same, ready for a pull request body."""
    starts = g.starts(ref)
    rows: dict[str, dict] = {}
    for s in starts:
        for r in g.walk(s, "impact", depth, limit=len(g.nodes))["nodes"]:
            if r["id"] not in starts and (r["id"] not in rows or r["depth"] < rows[r["id"]]["depth"]):
                rows[r["id"]] = r
    by_kind: dict[str, list[dict]] = {}
    for r in sorted(rows.values(), key=lambda r: (r["depth"], r["id"])):
        by_kind.setdefault(r["kind"], []).append(r)
    regen = []
    for nid in sorted(rows):
        if nid.startswith("file:"):
            for rel, src in g.into(nid):
                if rel == "publishes":
                    regen.append({"node": nid, "label": g.nodes[nid]["label"], "by": src, "how": "published by"})
        elif nid.startswith("source:"):
            writer = g.nodes[nid]["attrs"].get("writer")
            regen.append({"node": nid, "label": g.nodes[nid]["label"], "by": writer or "nobody",
                          "how": "written by" if writer else "declared writer: none"})
    touched = set(rows) | set(starts)
    findings = [f for f in check(g) if f["node"] in touched]
    doc = {"ref": ref, "nodes": [g.brief(s) for s in starts], "depth": depth, "count": len(rows),
           "by_kind": {k: len(v) for k, v in sorted(by_kind.items())},
           "groups": [{"kind": k, "nodes": v} for k, v in sorted(by_kind.items())],
           "regenerate": regen, "findings": findings}
    return doc | {"markdown": report_markdown(doc)}


def report_markdown(doc: dict) -> str:
    head = ", ".join(f"`{n['id']}`" for n in doc["nodes"][:6]) + (" …" if len(doc["nodes"]) > 6 else "")
    kinds = " · ".join(f"{k} {n}" for k, n in doc["by_kind"].items()) or "nothing"
    lines = [f"### Change impact: `{doc['ref']}`", "",
             f"{doc['count']} node(s) depend on {head} within {doc['depth']} step(s): {kinds}. "
             f"From the fleet graph: `tools/dash graph report {doc['ref']} --depth {doc['depth']}`.", ""]
    if doc["regenerate"]:
        lines += ["**Needs regenerating or refreshing**", ""]
        lines += [f"- `{r['node']}`: {r['how']} `{r['by']}`" for r in doc["regenerate"]] + [""]
    if doc["findings"]:
        lines += ["**Open findings on what it touches**", ""]
        lines += [f"- {f['severity']} `{f['rule']}`: {f['message']}" for f in doc["findings"]] + [""]
    for grp in doc["groups"]:
        rows = grp["nodes"]
        lines += [f"<details><summary>{grp['kind']} ({len(rows)})</summary>", ""]
        for r in rows[:REPORT_ROWS]:
            label = f" {r['label']}" if r["label"] != r["id"].split(":", 1)[1] else ""
            lines.append(f"- `{r['id']}`{label} (via `{r['via']['rel']}`, {r['depth']} step(s))")
        if len(rows) > REPORT_ROWS:
            lines.append(f"- … {len(rows) - REPORT_ROWS} more")
        lines += ["", "</details>", ""]
    return "\n".join(lines).rstrip() + "\n"


def diff(base: Graph, head: Graph, limit: int = 500, base_label: str = "base", head_label: str = "head",
         local: frozenset[str] = frozenset()) -> dict:
    """What `head` adds to, drops from or changes in `base`: nodes (with the
    attributes that changed), edges, check findings (one per rule and node),
    and the inputs one side read and the other did not. `local` names file
    nodes that only this machine has (git ignores them): whether they exist is
    left out of the comparison, and the ones that differ are listed instead."""
    bn, hn = set(base.nodes), set(head.nodes)
    changed, skipped = [], []
    for nid in sorted(bn & hn):
        a, b = base.nodes[nid], head.nodes[nid]
        keys = set(a["attrs"]) | set(b["attrs"])
        if nid in local and a["attrs"].get("exists") != b["attrs"].get("exists"):
            keys.discard("exists")
            skipped.append(nid)
        delta = {k: {"base": a["attrs"].get(k), "head": b["attrs"].get(k)}
                 for k in sorted(keys) if a["attrs"].get(k) != b["attrs"].get(k)}
        if a["label"] != b["label"]:
            delta["label"] = {"base": a["label"], "head": b["label"]}
        if delta:
            changed.append(head.brief(nid) | {"changes": delta})
    nodes = {"added": [head.brief(n) for n in sorted(hn - bn)], "removed": [base.brief(n) for n in sorted(bn - hn)],
             "changed": changed}
    edges = {"added": [{"from": s, "rel": r, "to": d} for (s, r, d) in sorted(set(head.edges) - set(base.edges))],
             "removed": [{"from": s, "rel": r, "to": d} for (s, r, d) in sorted(set(base.edges) - set(head.edges))]}
    bf = {(f["rule"], f["node"]): f for f in check(base)}
    hf = {(f["rule"], f["node"]): f for f in check(head)}
    findings = {"added": [hf[k] for k in sorted(hf.keys() - bf.keys())],
                "removed": [bf[k] for k in sorted(bf.keys() - hf.keys())]}
    seen_b, seen_h = ({i["path"]: bool(i["present"]) for i in g.inputs} for g in (base, head))
    inputs = [{"path": p, "base": seen_b.get(p, False), "head": seen_h.get(p, False)}
              for p in sorted(set(seen_b) | set(seen_h)) if seen_b.get(p, False) != seen_h.get(p, False)]
    by_kind: dict[str, Counter] = {}
    for side, rows in nodes.items():
        for r in rows:
            by_kind.setdefault(r["kind"], Counter())[side] += 1
    parts = {"nodes": nodes, "edges": edges, "findings": findings}
    tally = {name: {side: len(rows) for side, rows in part.items()} for name, part in parts.items()}
    truncated = any(len(rows) > limit for part in parts.values() for rows in part.values())
    for part in parts.values():
        for side in part:
            part[side] = part[side][:limit]
    return {"schema": SCHEMA, "base": {"label": base_label, "nodes": len(base.nodes), "edges": len(base.edges)},
            "head": {"label": head_label, "nodes": len(head.nodes), "edges": len(head.edges)},
            "same": not any(n for t in tally.values() for n in t.values()), "tally": tally,
            "by_kind": {k: {s: c.get(s, 0) for s in ("added", "removed", "changed")} for k, c in sorted(by_kind.items())},
            **parts, "inputs": inputs, "local": skipped, "truncated": truncated}


# --------------------------------------------------------------------------- #
# the view every surface serves: /api/graph, the MCP's fleet_graph, the page
# --------------------------------------------------------------------------- #
ACTIONS = ("summary", "find", "show", "impact", "lineage", "path", "check", "report", "diff", "export", "modules")
_CACHE: dict[str, tuple[float, Graph]] = {}


def cached(root: Path | str = ROOT_DEFAULT, now: float | None = None) -> Graph:
    import time
    now = time.monotonic() if now is None else now
    key = str(Path(root).resolve())
    hit = _CACHE.get(key)
    if hit is None or now - hit[0] > load_config(root).cache_s:  # `graph.cache_s`: the console polls
        hit = _CACHE[key] = (now, build(root))
    return hit[1]


def view(root: Path | str = ROOT_DEFAULT, action: str = "summary", node: str = "", to: str = "", text: str = "",
         kind: str = "", depth: int | None = None, limit: int | None = None, base: str = "",
         graph: Graph | None = None, base_graph: Graph | None = None) -> dict:
    """One question of the graph as one document. Raises KeyError for a node
    that does not resolve and ValueError for a bad argument (a base that is no
    commit included); the caller turns those into its own kind of refusal.
    `diff` compares this checkout with `base_graph`, or with the commit `base`
    names (`graph.diff_base` when empty), read from git objects by graph_base.py.
    A depth or limit left as None (or 0) is the `graph:` setting's."""
    if action not in ACTIONS:
        raise ValueError(f"action must be one of {', '.join(ACTIONS)}")
    if kind and kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(sorted(KINDS))}")
    g = graph or cached(root)
    cfg = g.config
    depth = max(1, min(int(depth or cfg.depth), 6))
    limit = max(1, min(int(limit or cfg.limit), 500))
    if action == "summary":
        s = g.summary()
        return s | {"kinds": KINDS, "rels": {r: {"means": m, "dependent": d} for r, (m, d) in RELS.items()},
                    "families": FAMILIES, "family_order": list(FAMILY_ORDER), "check": check_doc(g)["tally"]}
    if action == "find":
        return g.find(text, kind or None, limit)
    if action == "check":
        doc = check_doc(g)
        doc["findings"] = doc["findings"][:limit] if limit < len(doc["findings"]) else doc["findings"]
        return doc
    if action == "export":
        return g.to_doc(kind or None)
    if action == "modules":
        from . import modules  # the console's modules scored from this graph and the checkout
        return modules.scorecard(root, g)
    if action == "diff":
        label, local = "a saved export", frozenset()
        if base_graph is None:
            from . import graph_base  # the one reader of git objects: this module runs no subprocess
            ref = base or cfg.diff_base
            sha, base_graph = graph_base.at(root, ref)
            label, local = f"{ref} ({sha[:9]})", graph_base.local_files(root, g)
        return diff(base_graph, g, limit, base_label=label, head_label="this checkout", local=local)
    if not node:
        raise ValueError(f"`{action}` needs a node")
    if action == "show":
        doc = g.show(node)
        for side in ("out", "in"):
            doc[side] = {rel: {"count": len(rows), "nodes": rows[:limit]} for rel, rows in doc[side].items()}
        return doc
    if action == "report":
        return report(g, node, depth)
    if action == "path":
        if not to:
            raise ValueError("`path` needs `to`")
        return g.path(node, to)
    return g.walk(node, action, depth, limit)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def lines(doc: dict) -> list[dict]:
    """A `show`, `impact`, `lineage` or `check` document as the rows a terminal
    draws, in the document's order: {mark, node, kind, detail}. A `show` row's
    mark is the relation, `—rel→` for an edge out of the node and `←rel—` for
    one into it; a walk row's is its depth; a finding's is its severity. The
    TUI's Graph tab tables these (tools/tui/app.py)."""
    if "findings" in doc:
        return [{"mark": f["severity"], "node": f["node"], "kind": f["rule"], "detail": f["message"]}
                for f in doc["findings"]]
    if "mode" in doc:
        return [{"mark": str(n["depth"]), "node": n["id"], "kind": n["kind"],
                 "detail": f"{n['via']['rel']} · {n['via']['from']}"} for n in doc["nodes"]]
    out = []
    for side, arrow in (("out", "—{}→"), ("in", "←{}—")):
        for rel, part in sorted(doc.get(side, {}).items()):
            rows = part["nodes"] if isinstance(part, dict) else part
            count = part["count"] if isinstance(part, dict) else len(part)
            out += [{"mark": arrow.format(rel), "node": n["id"], "kind": n["kind"], "detail": n["label"]} for n in rows]
            if count > len(rows):
                out.append({"mark": arrow.format(rel), "node": "", "kind": "", "detail": f"… {count - len(rows)} more"})
    return out


def _print_rows(rows: list[dict]) -> None:
    for r in rows:
        extra = f"  depth {r['depth']} via {r['via']['rel']}" if "depth" in r else ""
        print(f"  {r['id']:<64} {r['label'][:60] if r['label'] != r['id'].split(':', 1)[1] else ''}{extra}".rstrip())


def _print_diff(doc: dict) -> None:
    t = doc["tally"]
    print(f"graph diff · {doc['base']['label']} → {doc['head']['label']}")
    print(f"  nodes +{t['nodes']['added']} −{t['nodes']['removed']} ~{t['nodes']['changed']} · "
          f"edges +{t['edges']['added']} −{t['edges']['removed']} · "
          f"findings +{t['findings']['added']} −{t['findings']['removed']}")
    for mark, side in (("+", "added"), ("−", "removed")):
        for r in doc["nodes"][side]:
            print(f"  {mark} {r['id']}")
    for r in doc["nodes"]["changed"]:
        print(f"  ~ {r['id']}  " + "; ".join(f"{k}: {v['base']!r} → {v['head']!r}" for k, v in r["changes"].items())[:160])
    for mark, side in (("+", "added"), ("−", "removed")):
        for e in doc["edges"][side]:
            print(f"  {mark} {e['from']} —{e['rel']}→ {e['to']}")
        for f in doc["findings"][side]:
            print(f"  {mark} {f['severity']:<5} {f['rule']:<26} {f['message']}")
    for i in doc["inputs"]:
        print(f"  ! input {i['path']}: read {'only by the base' if i['base'] else 'only by this checkout'}")
    if doc["local"]:
        print(f"  (not compared, git ignores them here: {', '.join(doc['local'])})")
    if doc["truncated"]:
        print("  … lists cut at --limit; --json for the rest")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="dash graph",
        description="The fleet graph: one model of what the control plane manages and how it relates. "
                    "Reads the checkout; writes nothing unless --out is given.")
    ap.add_argument("--root", default=str(ROOT_DEFAULT), help=argparse.SUPPRESS)
    ap.add_argument("--json", action="store_true", help="print JSON")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("summary", help="node and edge counts by kind, and the inputs read (the default)")
    p = sub.add_parser("find", help="nodes whose id or label contains the text")
    p.add_argument("text", nargs="?", default="")
    p.add_argument("--kind", choices=sorted(KINDS))
    p.add_argument("--limit", type=int, help="at most this many (default: graph.limit)")
    p = sub.add_parser("show", help="one node with every edge in and out")
    p.add_argument("node")
    for name, text in (("impact", "what depends on a node: what breaks or goes stale when it changes"),
                       ("lineage", "what a node depends on")):
        p = sub.add_parser(name, help=text)
        p.add_argument("node")
        p.add_argument("--depth", type=int, help="steps to walk, 1-6 (default: graph.depth)")
    p = sub.add_parser("path", help="the shortest chain of relations between two nodes")
    p.add_argument("a")
    p.add_argument("b")
    p = sub.add_parser("check", help="findings; exits 1 on an error, or on a warning with --strict")
    p.add_argument("--strict", action="store_true")
    p.add_argument("--rule", choices=sorted(RULES))
    p = sub.add_parser("report", help="the change-impact report for a node or a hub file, as Markdown for a PR body")
    p.add_argument("node")
    p.add_argument("--depth", type=int, help="steps to walk, 1-6 (default: graph.depth)")
    p = sub.add_parser("diff", help="what this checkout adds to or drops from a base: nodes, edges, findings")
    src = p.add_mutually_exclusive_group()
    src.add_argument("--base", default="", help="a branch, tag or commit, read from git objects (default: graph.diff_base)")
    src.add_argument("--base-file", help="a saved `export` instead of a commit")
    p.add_argument("--limit", type=int, default=500)
    p = sub.add_parser("export", help="the whole graph as JSON, to stdout or --out FILE")
    p.add_argument("--out")
    p.add_argument("--kind", choices=sorted(KINDS), help="only this kind's nodes and the edges that touch them")
    sub.add_parser("modules", help="every console module scored on visuals, tools, config, doors and evidence, "
                                   "the lowest first (docs/MODULE-BUILDOUT.md)")
    for name, parser in sub.choices.items():  # `--json` reads the same before or after the subcommand
        parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="print JSON")
    a = ap.parse_args(argv)
    g = build(a.root)
    cmd = a.cmd or "summary"
    depth = max(1, min(getattr(a, "depth", None) or g.config.depth, 6))
    try:
        if cmd == "summary":
            doc = g.summary()
            if not a.json:
                print(f"fleet graph · {doc['nodes']} nodes · {doc['edges']} edges · hub {doc['hub']}")
                print("  nodes  " + " · ".join(f"{k} {v}" for k, v in doc["by_kind"].items()))
                print("  edges  " + " · ".join(f"{k} {v}" for k, v in doc["by_rel"].items()))
                print("  hubs   " + " · ".join(f"{h['id']} {h['edges']}" for h in doc["hubs"]))
                for i in doc["inputs"]:
                    state = "missing" if not i["present"] else (i["problem"] or f"{i['count']} read")
                    print(f"  input  {i['path']}: {state}")
                return 0
        elif cmd == "find":
            doc = g.find(a.text, a.kind, a.limit or g.config.limit)
            if not a.json:
                print(f"{doc['count']} node(s)")
                _print_rows(doc["nodes"])
                return 0
        elif cmd == "show":
            doc = g.show(a.node)
            if not a.json:
                n = doc["node"]
                print(f"{n['id']} — {n['label']}")
                for k, v in sorted(n["attrs"].items()):
                    print(f"  {k}: {v}")
                for title, side in (("out", doc["out"]), ("in", doc["in"])):
                    for rel, rows in sorted(side.items()):
                        arrow = f"—{rel}→" if title == "out" else f"←{rel}—"
                        print(f"  {arrow} {len(rows)}")
                        for r in rows[:25]:
                            print(f"      {r['id']}")
                        if len(rows) > 25:
                            print(f"      … {len(rows) - 25} more (--json for all)")
                return 0
        elif cmd in ("impact", "lineage"):
            doc = g.walk(a.node, cmd, depth)
            if not a.json:
                verb = "depend on" if cmd == "impact" else "are needed by"
                print(f"{doc['count']} node(s) {verb} {doc['node']['id']} within {depth} step(s): "
                      + " · ".join(f"{k} {v}" for k, v in doc["by_kind"].items()))
                _print_rows(doc["nodes"])
                return 0
        elif cmd == "path":
            doc = g.path(a.a, a.b)
            if not a.json:
                if doc["length"] is None:
                    print(f"no path between {doc['from']} and {doc['to']}")
                    return 1
                print(doc["from"])
                for h in doc["hops"]:
                    arrow = f"—{h['rel']}→" if h["direction"] == "->" else f"←{h['rel']}—"
                    print(f"  {arrow} {h['to']}")
                return 0
        elif cmd == "check":
            doc = check_doc(g)
            if a.rule:
                doc["findings"] = [f for f in doc["findings"] if f["rule"] == a.rule]
                doc["tally"] = tally(doc["findings"])
                doc["by_rule"] = {a.rule: len(doc["findings"])}
            t = doc["tally"]
            failed = t["error"] > 0 or (a.strict and t["warn"] > 0)
            if not a.json:
                for f in doc["findings"]:
                    print(f"  {f['severity']:<5} {f['rule']:<26} {f['message']}")
                print(f"graph check: {t['error']} error(s), {t['warn']} warning(s), {t['info']} note(s)")
                return 1 if failed else 0
            print(json.dumps(doc, indent=1, default=str))
            return 1 if failed else 0
        elif cmd == "report":
            doc = report(g, a.node, depth)
            if not a.json:
                print(doc["markdown"], end="")
                return 0
        elif cmd == "diff":
            base_graph = None
            if a.base_file:
                try:
                    base_graph = Graph.from_doc(json.loads(Path(a.base_file).read_text(encoding="utf-8")))
                except (OSError, json.JSONDecodeError) as exc:
                    raise ValueError(f"cannot read {a.base_file}: {exc}") from None
            doc = view(a.root, "diff", base=a.base, limit=a.limit, graph=g, base_graph=base_graph)
            if a.base_file:
                doc["base"]["label"] = a.base_file
            if not a.json:
                _print_diff(doc)
                return 0
        elif cmd == "modules":
            doc = view(a.root, "modules", graph=g)
            if not a.json:
                from . import modules
                print(modules.table(doc), end="")
                return 0
        elif cmd == "export":
            exported = g.to_doc(a.kind)
            text = json.dumps(exported, indent=1, default=str)
            if a.out:
                Path(a.out).write_text(text + "\n", encoding="utf-8")
                print(f"wrote {a.out} ({len(exported['nodes'])} nodes, {len(exported['edges'])} edges)")
            else:
                print(text)
            return 0
    except (KeyError, ValueError) as exc:
        print(f"dash graph: {exc.args[0] if exc.args else exc}", file=sys.stderr)
        return 2
    print(json.dumps(doc, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
