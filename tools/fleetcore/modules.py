"""The module scorecard: every console module rated on visuals, tools,
configuration, doors and evidence (docs/MODULE-BUILDOUT.md; G6 of epic #1106).

A module is an item of the console's nav (`web/src/nav.ts`) outside the Profile
section, which holds the public site's own pages. Each of the five dimensions
scores 0, 1 or 2 from what the checkout already says, so the card is refreshed
by running it, never by rewriting it:

- visuals: the page's component (from the route table in `web/src/main.tsx`)
  and the local files it imports, two levels down. A chart component is 1;
  an interactive drawing (React Flow) is 2.
- tools: the page's brief in `tools/console/assist_briefs.py`. MCP tools or
  console operations is 1; both is 2.
- config: a settings section (`schemas/settings/fleet.schema.json`) whose docs
  are a doc of the module: one its brief names (`files` or focus) or one a
  feature implemented on its page is documented in (the graph's
  `implemented_in` and `documented_in` edges). A section edited in the file is 1; one with
  fields on the Config page is 2.
- doors, beside the page itself: an MCP tool, an operation, a `tools/dash`
  command an operation runs (the graph's `runs` edges), a slash command that
  names one of the operations, an F5 entry that runs the command, and a tab of
  the terminal dash (`TAB_PAGES` in `tools/tui/app.py`). Two or three is 1;
  four or more is 2.
- evidence: a scenario under `test/verify/scenarios/` that goes to the page is
  1; one with its bundle under `test/evidence/` is 2.

`graph.view(action="modules")` serves it on every door. Reads files only: no
subprocess, no network, no model.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

import yaml

SCHEMA = "module-scorecard/v1"
DIMENSIONS = {
    "visuals": "the page draws: 1 a chart, 2 an interactive drawing",
    "tools": "an agent can act: 1 MCP tools or console operations, 2 both",
    "config": "its settings are declared: 1 in the file, 2 with fields on the Config page",
    "doors": "ways in beside the page: 1 for two or three, 2 for four or more",
    "evidence": "it is verified like a user: 1 a scenario, 2 a scenario with its evidence bundle",
}
WEB = "tools/console/web/src"
SKIP_SECTIONS = ("Profile",)
CHART_FILES = tuple(f"{WEB}/components/{n}" for n in ("Charts", "Viz", "Columns", "StarMap"))
CHART_PACKAGES = ("@mantine/charts", "recharts")
DRAWINGS = ("@xyflow/react",)
_IMPORT = re.compile(r"""(?:import[^'"]*?from\s*|import\()\s*['"]([^'"]+)['"]""")


def _text(root: Path, rel: str) -> str:
    try:
        return (root / rel).read_text(encoding="utf-8")
    except OSError:
        return ""


def nav(root: Path) -> list[dict]:
    """The nav's items in order: label, path and section. A path written as a
    `to.x()` call is resolved from `lib/links.ts` when it returns one literal."""
    src = _text(root, f"{WEB}/nav.ts")
    start = src.find("export const NAV")
    block = src[start:src.find("\n];", start)] if start >= 0 else ""
    src_links = _text(root, f"{WEB}/lib/links.ts")
    links = dict(re.findall(r"^\s*(\w+): \(\) => '([^']+)',", src_links, re.M))
    # A path that depends on the build (`desktop: () => (FIRST ? '/' : '/desktop')`) takes
    # the branch that always answers: the second.
    links.update(re.findall(r"^\s*(\w+): \(\) => \([^?']+\? '[^']*' : '([^']+)'\),", src_links, re.M))
    out, section = [], ""
    for m in re.finditer(r"label: '([^']+)',\s*(items:|to: (?:'([^']+)'|to\.(\w+)\(\)))", block):
        if m.group(2) == "items:":
            section = m.group(1)
        else:
            out.append({"label": m.group(1), "path": m.group(3) or links.get(m.group(4) or "", ""), "section": section})
    return out


def page_files(root: Path) -> dict[str, str]:
    """Route path -> the file of the component it renders, from `main.tsx`."""
    src = _text(root, f"{WEB}/main.tsx")
    files: dict[str, str] = {}
    for names, rel in re.findall(r"import \{([^}]+)\} from '\./pages/([\w/]+)'", src):
        for name in names.split(","):
            files[name.strip()] = f"{WEB}/pages/{rel}.tsx"
    for name, rel in re.findall(r"const (\w+) = lazy\(\(\) => import\('\./pages/([\w/]+)'\)", src):
        files[name] = f"{WEB}/pages/{rel}.tsx"
    # An element held in a constant (`const desktop = <ErrorBoundary …><Desktop />`) or
    # chosen by a condition (`hasConsole() ? <AuthPage /> : …`) renders its first component.
    held = dict(re.findall(r"const (\w+) = <ErrorBoundary[^>]*><(\w+)", src))
    # Prettier breaks a long route over several lines, so any white space may stand between its parts.
    routes = re.findall(r'<Route\s+path="([^"]+)"\s+element=\{\s*(?:<Suspense[^>]*>\s*)?(?:[\w.()]+\s+\?\s+)?<?(\w+)', src)
    return {f"/{path}": files[held.get(comp, comp)] for path, comp in routes if held.get(comp, comp) in files}


def visuals(root: Path, rel: str | None) -> tuple[int, str]:
    """The strongest picture in the page's file, the local files it imports and theirs."""
    if not rel:
        return 0, "no page component in the route table"
    best, why, seen, frontier = 0, "tables and text only", set(), [rel]
    for _ in range(3):
        nxt = []
        for f in frontier:
            if f in seen:
                continue
            seen.add(f)
            for spec in _IMPORT.findall(_text(root, f)):
                local = _norm(f"{Path(f).parent.as_posix()}/{spec}") if spec.startswith(".") else ""
                if spec in DRAWINGS and best < 2:
                    best, why = 2, f"an interactive drawing ({spec}, in {Path(f).name})"
                elif (spec in CHART_PACKAGES or local in CHART_FILES) and best < 1:
                    best, why = 1, f"charts ({Path(local).name if local else spec}, in {Path(f).name})"
                if local:
                    nxt += [local + ext for ext in (".tsx", ".ts") if (root / (local + ext)).is_file()]
        frontier = nxt
    return best, why


def _norm(rel: str) -> str:
    parts: list[str] = []
    for p in rel.split("/"):
        if p == "..":
            if parts:
                parts.pop()
        elif p not in ("", "."):
            parts.append(p)
    return "/".join(parts)


def briefs(root: Path) -> list[dict]:
    """The assistant's page briefs, read as the literal they are (no console import)."""
    try:
        tree = ast.parse(_text(root, "tools/console/assist_briefs.py"))
    except SyntaxError:
        return []
    for node in tree.body:
        if isinstance(node, ast.AnnAssign | ast.Assign):
            target = node.target if isinstance(node, ast.AnnAssign) else node.targets[0]
            if isinstance(target, ast.Name) and target.id == "BRIEFS" and node.value is not None:
                try:
                    return list(ast.literal_eval(node.value))
                except ValueError:
                    return []
    return []


def brief_for(path: str, rows: list[dict]) -> dict:
    """The brief whose path is the longest whole-segment prefix of `path`."""
    best, size = {}, -1
    for b in rows:
        for p in b.get("paths", []):
            if (path == p or path.startswith(p.rstrip("/") + "/")) and len(p) > size:
                best, size = b, len(p)
    return best


def sections(root: Path) -> dict[str, dict]:
    """docs path -> the settings section that names it: its key and how many fields the console edits."""
    try:
        doc = json.loads(_text(root, "schemas/settings/fleet.schema.json") or "{}")
    except json.JSONDecodeError:
        return {}

    def resolve(node: dict) -> dict:
        ref = node.get("$ref", "")
        return doc.get("$defs", {}).get(ref.rsplit("/", 1)[-1], {}) if ref else node

    def console(node: dict) -> int:
        return sum(1 if (c := resolve(v)).get("x-edit") == "console" else console(c)
                   for v in node.get("properties", {}).values())

    out: dict[str, dict] = {}
    for key, ref in doc.get("properties", {}).items():
        node = resolve(ref)
        if node.get("x-docs"):
            prior = out.get(node["x-docs"])
            here = {"key": key, "console_fields": console(node)}
            if prior is None or here["console_fields"] > prior["console_fields"]:
                out[node["x-docs"]] = here
    return out


def slash_ops(root: Path) -> dict[str, str]:
    """operation -> the slash command whose frontmatter names it."""
    out: dict[str, str] = {}
    base = root / ".claude" / "commands"
    for f in sorted(base.rglob("*.md")) if base.is_dir() else []:
        text = f.read_text(encoding="utf-8")
        if not text.startswith("---"):
            continue
        try:
            meta = yaml.safe_load(text.split("---", 2)[1]) or {}
        except yaml.YAMLError:
            continue
        for op in ((meta.get("metadata") or {}).get("ops") or []) if isinstance(meta, dict) else []:
            out.setdefault(str(op), "/" + ":".join(f.relative_to(base).with_suffix("").parts))
    return out


def tui_pages(root: Path) -> set[str]:
    try:
        tree = ast.parse(_text(root, "tools/tui/app.py"))
    except SyntaxError:
        return set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "TAB_PAGES" for t in node.targets):
            return set(ast.literal_eval(node.value).values())
    return set()


def scenarios(root: Path) -> list[dict]:
    out = []
    for f in sorted((root / "test" / "verify" / "scenarios").glob("*.yml")):
        try:
            doc = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            continue
        gotos = [str(s["goto"]).split("?")[0].split("#")[0] for s in doc.get("steps") or []
                 if isinstance(s, dict) and "goto" in s]
        sid = str(doc.get("id") or f.stem)
        out.append({"id": sid, "gotos": gotos, "bundle": (root / "test" / "evidence" / sid / "README.md").is_file()})
    return out


def _band(n: int) -> int:
    return 2 if n >= 4 else 1 if n >= 2 else 0


def scorecard(root: Path | str, g: Any) -> dict:
    """Every module's five scores, the lowest total first: the order of the next build-out epics."""
    root = Path(root)
    items = [i for i in nav(root) if i["section"] not in SKIP_SECTIONS]
    files, rows_b, docs_sec = page_files(root), briefs(root), sections(root)
    slash, tui, scen = slash_ops(root), tui_pages(root), scenarios(root)
    launch = _text(root, ".vscode/launch.json")
    runs = {s.split(":", 1)[1]: d.split(":", 1)[1] for (s, r, d) in g.edges if r == "runs" and s.startswith("op:")}
    order = {s: i for i, s in enumerate(dict.fromkeys(i["section"] for i in items))}
    out = []
    for pos, item in enumerate(items):
        path = item["path"]
        b = brief_for(path, rows_b)
        tools, ops = [t[0] for t in b.get("tools", [])], list(b.get("ops", []))
        cmds = sorted({runs[o] for o in ops if o in runs})
        feats = sorted(s for (s, r, d) in g.edges if r == "implemented_in" and d == f"page:{path}")
        docs = sorted({f for f in b.get("files", []) if re.fullmatch(r"docs/[\w./-]+\.md", f)}
                      | set(re.findall(r"docs/[\w./-]+\.md", b.get("focus", "")))
                      | {d.split(":", 1)[1] for (s, r, d) in g.edges if r == "documented_in" and s in feats})
        sec = next((docs_sec[d] | {"docs": d} for d in docs if d in docs_sec), None)
        doors = {"mcp": bool(tools), "operation": bool(ops), "cli": bool(cmds),
                 "slash": sorted({slash[o] for o in ops if o in slash}),
                 "editor": [c for c in cmds if re.search(rf'"command": "tools/dash {re.escape(c)}[ "]', launch)],
                 "terminal": path in tui}
        hits = [s for s in scen if path and any(gt == path or gt.startswith(path.rstrip("/") + "/")
                                                for gt in s["gotos"])]
        file = files.get(path)
        vis, vis_why = visuals(root, file)
        scores = {
            "visuals": vis,
            "tools": 2 if tools and ops else 1 if tools or ops else 0,
            "config": 0 if not sec else 2 if sec["console_fields"] else 1,
            "doors": _band(sum(1 for v in doors.values() if v)),
            "evidence": 2 if any(s["bundle"] for s in hits) else 1 if hits else 0,
        }
        why = {
            "visuals": vis_why,
            "tools": f"{len(tools)} MCP tool(s), {len(ops)} operation(s)" if b else "no assistant brief",
            "config": (f"`{sec['key']}:` ({sec['docs']}), {sec['console_fields']} field(s) on the Config page"
                       if sec else f"no settings section names {', '.join(docs) or 'a doc of this page'}"),
            "doors": ", ".join(k for k, v in doors.items() if v) or "the page only",
            "evidence": ", ".join(s["id"] + (" + bundle" if s["bundle"] else "") for s in hits) or "no scenario",
        }
        out.append({"path": path, "label": item["label"], "section": item["section"], "file": file,
                    "in_graph": f"page:{path}" in g.nodes, "scores": scores, "total": sum(scores.values()),
                    "why": why, "doors": doors, "tools": tools, "ops": ops, "docs": docs,
                    "features": feats,
                    "_pos": (order[item["section"]], pos)})
    out.sort(key=lambda r: (r["total"], r["_pos"]))
    for r in out:
        del r["_pos"]
    tally = {d: {str(v): sum(1 for r in out if r["scores"][d] == v) for v in (0, 1, 2)} for d in DIMENSIONS}
    return {"schema": SCHEMA, "dimensions": DIMENSIONS, "max": 2 * len(DIMENSIONS), "count": len(out),
            "tally": tally, "modules": out,
            "inputs": [f"{WEB}/nav.ts", f"{WEB}/main.tsx", "tools/console/assist_briefs.py",
                       "schemas/settings/fleet.schema.json", ".claude/commands", ".vscode/launch.json",
                       "tools/tui/app.py", "test/verify/scenarios", "test/evidence"]}


def table(doc: dict) -> str:
    """The scorecard as the terminal prints it: one row per module, the lowest first."""
    dims = list(doc["dimensions"])
    out = [f"module scorecard · {doc['count']} modules · each dimension 0-2, {doc['max']} at most",
           f"  {'total':>5}  {'module':<28} " + " ".join(f"{d[:4]:>4}" for d in dims)]
    for r in doc["modules"]:
        name = f"{r['section']} / {r['label']}"
        out.append(f"  {r['total']:>5}  {name[:28]:<28} " + " ".join(f"{r['scores'][d]:>4}" for d in dims)
                   + f"  {r['path']}")
    out.append("  zeros by dimension: " + " · ".join(f"{d} {doc['tally'][d]['0']}" for d in dims))
    return "\n".join(out) + "\n"
