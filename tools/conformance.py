#!/usr/bin/env python3
"""
File: tools/conformance.py
Description: Executable Universal Project Standard (UPS) checker. Runs the
             machine-checkable rows of _data/specs.yml against one repository
             (in-repo CI via fleet-conformance.yml, or `dash spec check`) or
             against every checked-out submodule (`dash spec fleet`, writing
             _data/conformance.yml — the file the repo-evolution brief reads so
             the weekly agent pass closes real gaps).
             Static and offline: file presence, byte parity, small greps. Rows
             with no implemented check are counted as `manual`; rows a check
             cannot decide offline are listed as `unverified`; rows at spec
             level `retired` are skipped. Results are pass | warn | fail |
             unverified: a warning is reported but never counts toward
             must_failed or `--gate`. Rules marked `rollout: warn` in the hub's
             docs/specs/WORK.contract.yml report a failure as a warning (delete the
             marker to make the rule gate), except the rule's `hard_fail:` cases,
             which always fail. The UPS-WORK, UPS-AGENT-07/08/09 and
             UPS-REPO-21 rows are keyed to that contract.
Author: bamr87
Created: 2026-09-01
Last Modified: 2026-11-15
Version: 0.3.3
Usage: python3 tools/conformance.py check [PATH] [--kinds site,app] [--tier active] [--gate] [--json] [--hub DIR]
       python3 tools/conformance.py fleet [--write _data/conformance.yml] [--json]
       python3 tools/conformance.py kinds [PATH]      # print detected kinds
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

CHECKER_VERSION = "0.3.3"
HUB_DEFAULT = Path(__file__).resolve().parent.parent
KINDS = ("site", "app", "api", "lib", "cli", "ext", "content", "fork")
LOCKFILES = ("package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", "Gemfile.lock",
             "poetry.lock", "Pipfile.lock", "uv.lock", "composer.lock")
TEXT_EXT = {".md", ".html", ".tsx", ".jsx", ".ts", ".js", ".py", ".rb", ".erb", ".liquid", ".yml", ".yaml",
            ".json", ".css", ".scss", ".toml", ".cfg", ".txt", ".sh"}
SKIP_DIRS = {".git", "node_modules", "_site", "site", "dist", "build", ".venv", "venv", "vendor", "__pycache__",
             ".next", "coverage", "assets/vendor", ".fleet-hub"}


# --------------------------------------------------------------------------- #
# repo model
# --------------------------------------------------------------------------- #
class Repo:
    def __init__(self, path: Path, hub: Path, instance: Path | None = None):
        self.path = path.resolve()
        # Two roots (docs/adr/0011): `hub` is the FRAMEWORK checkout — the spec,
        # the contracts, the kits and the tools a copy is compared against;
        # `instance` is the control plane that OWNS this repo — its registry and
        # its settings. They are the same directory unless an instance is named.
        self.hub = hub.resolve()
        self.instance = (instance or hub).resolve()
        self._tracked: list[str] | None = None
        self._files: list[Path] | None = None
        self.registry_entry: dict | None = None   # hub registry entry; fleet mode sets it

    def has(self, *rel: str) -> bool:
        return any((self.path / r).exists() for r in rel)

    def read(self, rel: str, limit: int = 400_000) -> str:
        p = self.path / rel
        try:
            return p.read_text(encoding="utf-8", errors="replace")[:limit] if p.is_file() else ""
        except OSError:
            return ""

    def tracked(self) -> list[str]:
        if self._tracked is None:
            try:
                out = subprocess.run(["git", "-C", str(self.path), "ls-files", "-z"], capture_output=True, text=True, check=True).stdout
                self._tracked = [x for x in out.split("\0") if x]
            except (subprocess.CalledProcessError, FileNotFoundError):
                self._tracked = [str(p.relative_to(self.path)) for p in self.files()]
        return self._tracked

    def files(self, exts: set[str] | None = None, max_files: int = 6000) -> list[Path]:
        if self._files is None:
            acc: list[Path] = []
            nested: list[Path] = []  # nested repos (submodules, vendored checkouts) are not this repo
            for p in sorted(self.path.rglob("*")):
                rel = p.relative_to(self.path)
                if any(part in SKIP_DIRS for part in rel.parts) or str(rel).startswith("assets/vendor"):
                    continue
                if any(str(rel).startswith(str(n) + "/") for n in nested):
                    continue
                if p.is_dir() and p != self.path and (p / ".git").exists():
                    nested.append(rel)
                    continue
                if p.is_file():
                    acc.append(p)
                    if len(acc) >= max_files:
                        break
            self._files = acc
        return [p for p in self._files if exts is None or p.suffix in exts]

    def grep(self, pattern: str, exts: set[str] | None = None, max_bytes: int = 300_000) -> str | None:
        """Return the relative path of the first text file matching `pattern`."""
        rx = re.compile(pattern)
        for p in self.files(exts or TEXT_EXT):
            try:
                if p.stat().st_size > max_bytes:
                    continue
                if rx.search(p.read_text(encoding="utf-8", errors="replace")):
                    return str(p.relative_to(self.path))
            except OSError:
                continue
        return None

    def glob1(self, pattern: str) -> str | None:
        for p in self.path.glob(pattern):
            return str(p.relative_to(self.path))
        return None

    # stack facts ---------------------------------------------------------- #
    def package_json(self) -> dict:
        try:
            return json.loads(self.read("package.json") or "{}")
        except json.JSONDecodeError:
            return {}

    def js(self) -> bool:
        return self.has("package.json")

    def python(self) -> bool:
        return self.has("pyproject.toml", "requirements.txt", "setup.py", "setup.cfg")

    def jekyll_config(self) -> str:
        return self.read("_config.yml")

    def zer0_theme(self) -> bool:
        c = self.jekyll_config()
        return bool(re.search(r"""remote_theme\s*:\s*["']?bamr87/zer0-mistakes|(?<![a-z_])theme\s*:\s*["']?jekyll-theme-zer0""", c))

    def is_theme_repo(self) -> bool:
        return bool(self.glob1("*.gemspec")) and "zer0" in (self.glob1("*.gemspec") or "")


def detect_kinds(r: Repo) -> list[str]:
    kinds: set[str] = set()
    pj = r.package_json()
    deps = {**(pj.get("dependencies") or {}), **(pj.get("devDependencies") or {})}
    pyreq = (r.read("pyproject.toml") + r.read("requirements.txt")).lower()
    if r.has("_config.yml") and ("jekyll" in r.read("Gemfile").lower() or r.zer0_theme() or r.has("_layouts", "_posts", "pages")):
        kinds.add("site")
    if r.has("mkdocs.yml"):
        kinds.add("site")
    if any(k in deps for k in ("react", "next", "vue", "svelte", "@angular/core")):
        kinds.add("app")
    if pj.get("engines", {}).get("vscode") or pj.get("contributes"):
        kinds.add("ext")
    if r.has("manage.py") or "django" in pyreq:
        kinds.update({"api", "app"})
    if any(k in pyreq for k in ("fastapi", "flask", "starlette", "aiohttp")):
        kinds.add("api")
    if r.has("config/application.rb"):
        kinds.add("app")
    if any(k in pyreq for k in ("click", "typer")) or "[project.scripts]" in pyreq:
        kinds.add("cli")
    if (r.has("pyproject.toml") or r.has("setup.py") or r.glob1("*.gemspec")) and not (kinds & {"api", "app", "site"}):
        kinds.add("lib")
    if pj.get("bin"):
        kinds.add("cli")
    if not r.js() and not r.python() and not r.has("Gemfile") and r.glob1("*.sh"):
        kinds.add("cli")
    for sub in ("frontend", "app", "web", "client"):
        if (r.path / sub / "package.json").exists():
            kinds.add("app")
        if (r.path / sub / "manage.py").exists() or (r.path / sub / "config" / "application.rb").exists():
            kinds.update({"app", "api"} if (r.path / sub / "manage.py").exists() else {"app"})
    for sub in ("backend", "api", "server"):
        if (r.path / sub).is_dir():
            kinds.add("api")
    if not kinds:
        kinds.add("content" if r.glob1("*.md") else "lib")
    return sorted(kinds)


# --------------------------------------------------------------------------- #
# checks — id -> function(repo, kinds) -> (ok, detail)
# --------------------------------------------------------------------------- #
CHECKS: dict[str, object] = {}


def check(rid: str):
    def deco(fn):
        CHECKS[rid] = fn
        return fn
    return deco


def _ok(msg: str = "") -> tuple[bool, str]:
    return True, msg


def _no(msg: str) -> tuple[bool, str]:
    return False, msg


# The hub-only lockfile exception (UPS-QA-40, UPS-REPO-07; its Dependabot half
# is UPS-QA-41) is declared once, in docs/specs/QUALITY.contract.yml, and parsed once,
# in tools/sanctioned_lockfiles.py, which check-drift (j) and unpin-deps.sh use
# too. The rules call this helper and nothing else, so a rewrite of either rule
# keeps the exception by keeping the call. Nothing here lists a path.
try:
    import sanctioned_lockfiles as _sanctioned
except ImportError:  # a checker copied without its sibling: no exception at all
    _sanctioned = None


def hub_lockfile_exception(r) -> tuple[set[str], list[str]]:
    """(tracked lockfile paths the hub-only exception covers, why any declared
    entry does not qualify). Both are empty unless `r` is the hub itself: its
    `origin` is bamr87/bamr87 (fleet-conformance checks the PR at `.` with the hub
    checked out separately at `.fleet-hub`) or it is the hub checkout. The list
    comes from r's own docs/specs/QUALITY.contract.yml, never from r.hub."""
    if not hasattr(r, "_hub_lock_exception"):
        covered, why = set(), []
        if _sanctioned is not None and _sanctioned.is_hub(r.path, r.hub):
            try:
                ok, why = _sanctioned.evaluate(r.path)
                covered = set(ok)
            except _sanctioned.ContractError as e:
                why = [str(e)]
        r._hub_lock_exception = (covered, why)
    return r._hub_lock_exception


@check("UPS-REPO-06")
def _readme(r, k):
    return _ok() if r.has("README.md", "README.rst") else _no("no README.md at the root")


@check("UPS-REPO-07")
def _no_lockfiles(r, k):
    bad = [t for t in r.tracked() if (Path(t).name in LOCKFILES and t not in hub_lockfile_exception(r)[0]) or "node_modules/" in t]
    return _ok() if not bad else _no(f"tracked: {', '.join(sorted(set(Path(b).name if 'node_modules' not in b else 'node_modules/' for b in bad))[:4])}")


# --- UPS-DOC: documentation (docs/specs/DOCS.md) --------------------------------- #
# The index and summary rows reuse the hub's own tools/docs_index.py — the
# generator every repo vendors — so the checker and the repo can never disagree
# about what a fresh index or a summary line is.

DOC_ROOT_RECORDS = {
    "README.md", "AGENTS.md", "CLAUDE.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md",
    "CODE_OF_CONDUCT.md", "SCHEMA.md", "PRD.md", "BACKLOG.md", "ATTRIBUTION.md",
}
DOC_WORD_BUDGET = 2000
_DOCS_INDEX: dict = {}


def _docs_index(r):
    """The hub's tools/docs_index.py as a module (None when the hub has none)."""
    path = r.hub / "tools" / "docs_index.py"
    if path not in _DOCS_INDEX:
        mod = None
        if path.is_file():
            import importlib.util
            spec = importlib.util.spec_from_file_location("docs_index", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        _DOCS_INDEX[path] = mod
    return _DOCS_INDEX[path]


def _waived(r, rid: str) -> bool:
    """A SHOULD row named under AGENTS.md's `## Standard deviations` heading."""
    a = r.read("AGENTS.md")
    m = re.search(r"^##[ \t]+Standard deviations[ \t]*$(.*?)(?=^##[ \t]|\Z)", a, re.M | re.S | re.I)
    return bool(m and re.search(re.escape(rid) + r"\b", m.group(1)))


def _prose_words(text: str) -> int:
    # Generated spans in every marker style the fleet uses (`:start`/`:end`,
    # `:begin`/`:end`, ` START`/` END`) are not prose anyone has to read.
    text = re.sub(r"<!-- AUTO:([\w-]+)[: ](?:start|begin)\b.*?<!-- AUTO:\1[: ]end\b.*?-->", " ", text,
                  flags=re.S | re.I)
    text = re.sub(r"^```.*?^```", " ", text, flags=re.S | re.M)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    return len(text.split())


@check("UPS-DOC-10")
def _readme_sections(r, k):
    t = r.read("README.md")
    h2 = re.findall(r"^##\s+(.+)$", t, re.M)
    if len(h2) < 3:
        return _no(f"README has {len(h2)} H2 sections (need Overview … Quick start … License)")
    joined = " | ".join(h2).lower()
    missing = [n for n, rx in (("Quick start/Usage", r"quick ?start|getting started|usage|install|working with this repo"), ("License", r"licen[cs]e")) if not re.search(rx, joined)]
    if (r.path / "docs").is_dir() and not re.search(r"\]\((\./)?docs/(README\.md)?(#[^)]*)?\)", t):
        missing.append("a link to docs/README.md")
    return _ok() if not missing else _no("README missing: " + ", ".join(missing))


@check("UPS-DOC-02")
def _doc_summaries(r, k):
    di = _docs_index(r)
    if di is None:
        return None, "hub tools/docs_index.py not found"
    index = r.read("docs/README.md")
    where = di.locate(index) if index else None
    docs = di.collect(str(r.path), di.parse_options(where[2] if where else ""))
    unsummarised = [doc["path"] for doc in docs if doc["source"] in ("fallback", "none")]
    multi_h1 = [doc["path"] for doc in docs if doc["h1"] > 1]
    problems = []
    if unsummarised:
        problems.append(f"{len(unsummarised)} document(s) without a summary line (e.g. {', '.join(unsummarised[:3])})")
    if multi_h1:
        problems.append(f"{len(multi_h1)} with several H1s (e.g. {', '.join(multi_h1[:3])})")
    return _ok(f"{len(docs)} documents") if not problems else _no("; ".join(problems) + " — python3 tools/docs_index.py --lint")


@check("UPS-DOC-03")
def _docs_index_fresh(r, k):
    if not (r.path / "docs").is_dir():
        return _ok("no docs/")
    di = _docs_index(r)
    if di is None:
        return None, "hub tools/docs_index.py not found"
    current, fresh = di.build(str(r.path))
    if current is None:
        return _no("no docs/README.md index — python3 tools/docs_index.py --write")
    if fresh is None:
        return _no("docs/README.md has no <!-- AUTO:docs-index:start --> span")
    return _ok() if current == fresh else _no("docs/README.md index is stale — python3 tools/docs_index.py --write")


@check("UPS-DOC-04")
def _root_docs(r, k):
    stray = []
    for t in r.tracked():
        if "/" in t or not t.lower().endswith(".md") or t in DOC_ROOT_RECORDS:
            continue
        head = r.read(t, 4000)
        fm = head.split("---", 2)[1] if head.startswith("---") and head.count("---") >= 2 else ""
        if re.search(r"^(layout|permalink):", fm, re.M):  # a Jekyll page, not a document
            continue
        if re.match(r"\s*<!--\s*generated\b", head, re.I):  # a report a tool writes at the root
            continue
        stray.append(t)
    if stray and _waived(r, "UPS-DOC-04"):
        return _ok("waived under Standard deviations: " + ", ".join(sorted(stray)[:6]))
    return _ok() if not stray else _no("not docs of record — move to docs/: " + ", ".join(sorted(stray)[:6]))


@check("UPS-DOC-08")
def _doc_budgets(r, k):
    over = []
    for f in ("AGENTS.md", "README.md"):
        n = _prose_words(r.read(f))
        if n > DOC_WORD_BUDGET:
            over.append(f"{f} {n} words")
    if not over:
        return _ok()
    if _waived(r, "UPS-DOC-08"):
        return _ok("over budget, waived under Standard deviations: " + ", ".join(over))
    return _no(f"over the {DOC_WORD_BUDGET}-word budget: " + ", ".join(over))


@check("UPS-DOC-09")
def _agents_shape(r, k):
    a = r.read("AGENTS.md")
    if not a:
        return _ok("no AGENTS.md, see UPS-AGENT-07")
    problems = []
    m = re.search(r"^#[ \t]+(.+?)[ \t]*$", a, re.M)
    if not m:
        problems.append("no H1")
    elif re.search(r"(?i)^agents\.md\b|claude\.md", m.group(1)):
        problems.append(f"titled `# {m.group(1)}` (title it with the repo name)")
    if re.search(r"(?i)moved verbatim from the former CLAUDE\.md", a):
        problems.append("an unfolded D4 \"moved verbatim\" block")
    return _ok() if not problems else _no("AGENTS.md: " + "; ".join(problems))


@check("UPS-REPO-12")
def _license(r, k):
    return _ok() if r.glob1("LICENSE*") or r.glob1("COPYING*") else _no("no LICENSE file")


@check("UPS-REPO-14")
def _security(r, k):
    return _ok() if r.has("SECURITY.md", ".github/SECURITY.md") else _no("no SECURITY.md")


@check("UPS-REPO-15")
def _contributing(r, k):
    return _ok() if r.has("CONTRIBUTING.md", ".github/CONTRIBUTING.md") or re.search(r"CONTRIBUTING", r.read("README.md")) else _no("no CONTRIBUTING.md or README link")


@check("UPS-REPO-16")
def _codeowners(r, k):
    return _ok() if r.has(".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS") else _no("no CODEOWNERS")


@check("UPS-REPO-17")
def _editorconfig(r, k):
    hub = (r.hub / ".editorconfig").read_bytes() if (r.hub / ".editorconfig").exists() else b""
    mine = (r.path / ".editorconfig").read_bytes() if r.has(".editorconfig") else None
    if mine is None:
        return _no("no .editorconfig")
    return _ok() if mine == hub else _no(".editorconfig differs from the hub copy")


@check("UPS-REPO-18")
def _issue_templates(r, k):
    d = r.path / ".github" / "ISSUE_TEMPLATE"
    have = {p.name for p in d.glob("*")} if d.is_dir() else set()
    need = ["bug_report.yml", "feature_request.yml"] + (["page_feedback.yml"] if {"site", "app"} & set(k) else [])
    missing = [n for n in need if n not in have and n.replace(".yml", ".md") not in have]
    return _ok() if not missing else _no("missing issue templates: " + ", ".join(missing))


@check("UPS-REPO-19")
def _pr_template(r, k):
    return _ok() if r.has(".github/pull_request_template.md", ".github/PULL_REQUEST_TEMPLATE.md", "pull_request_template.md") else _no("no PR template")


@check("UPS-REPO-32")
def _env_example(r, k):
    reads = r.grep(r"process\.env\.|os\.environ|os\.getenv|import\.meta\.env|ENV\[", {".py", ".ts", ".tsx", ".js", ".rb"})
    if not reads:
        return _ok("no env reads found")
    return _ok() if r.has(".env.example", ".env.sample", ".env.template") else _no(f"code reads env ({reads}) but no .env.example")


def _jsonc(path):
    """Parse a VS Code JSONC file: line comments stripped, trailing commas
    tolerated — what VS Code itself accepts. Returns (doc, error)."""
    import json
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        return None, str(e)
    text = re.sub(r"^\s*//.*$", "", text, flags=re.M)
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    try:
        return json.loads(text), ""
    except ValueError as e:
        return None, f"{path.name}: {e}"


@check("UPS-REPO-40")
def _vscode_front_door(r, k):
    """The editor is a front door (hub constitution § 20): .vscode/launch.json
    + tasks.json present and parseable, every preLaunchTask resolving to a
    task label. What the entries CALL is reviewed, not audited — a repo's own
    entry points cannot be enumerated offline for every stack."""
    launch = r.path / ".vscode" / "launch.json"
    tasks = r.path / ".vscode" / "tasks.json"
    if not launch.exists():
        return _no("no .vscode/launch.json (run/test/debug from the editor through the repo's own entry points)")
    ldoc, err = _jsonc(launch)
    if ldoc is None:
        return _no(f".vscode/launch.json does not parse: {err}")
    configs = ldoc.get("configurations") or []
    if not configs:
        return _no(".vscode/launch.json has no configurations")
    labels: set[str] = set()
    if tasks.exists():
        tdoc, err = _jsonc(tasks)
        if tdoc is None:
            return _no(f".vscode/tasks.json does not parse: {err}")
        labels = {str(x.get("label")) for x in (tdoc.get("tasks") or []) if isinstance(x, dict)}
    wanted = {str(c.get("preLaunchTask")) for c in configs if isinstance(c, dict) and c.get("preLaunchTask")}
    wanted |= {str(c.get("postDebugTask")) for c in configs if isinstance(c, dict) and c.get("postDebugTask")}
    missing = sorted(w for w in wanted if w not in labels)
    if missing:
        where = "no .vscode/tasks.json" if not tasks.exists() else "not in .vscode/tasks.json"
        return _no(f"launch.json names task(s) {', '.join(missing)} — {where}")
    return _ok(f"{len(configs)} configuration(s)" + (f", {len(labels)} task(s)" if labels else ""))


@check("UPS-AGENT-06")
def _claude_wf(r, k):
    return _ok() if r.has(".github/workflows/claude.yml") else _no("no .github/workflows/claude.yml")


@check("UPS-AGENT-10")
def _settings(r, k):
    return _ok() if r.has(".claude/settings.json") else _no("no .claude/settings.json baseline")


@check("UPS-AGENT-20")
def _schema(r, k):
    return _ok() if r.has("SCHEMA.md") else _no("no SCHEMA.md pyramid")


@check("UPS-AGENT-22")
def _vendored_parity(r, k):
    bad = []
    for name in ("schema_lint.py", "unwrap-prose.py"):
        mine = r.path / "tools" / name
        hub = r.hub / "tools" / name
        if mine.exists() and hub.exists() and mine.read_bytes() != hub.read_bytes():
            bad.append(name)
    return _ok() if not bad else _no("vendored copy differs from hub: " + ", ".join(bad))


@check("UPS-QA-01")
def _formatter(r, k):
    missing = []
    if r.js() and not (r.glob1(".prettierrc*") or r.has("prettier.config.js", "prettier.config.mjs") or "prettier" in r.read("package.json")):
        missing.append("prettier")
    if r.python() and "[tool.ruff" not in r.read("pyproject.toml") and not r.has("ruff.toml"):
        missing.append("ruff")
    return _ok() if not missing else _no("no formatter config: " + ", ".join(missing))


@check("UPS-QA-02")
def _ruff(r, k):
    if not r.python():
        return _ok("no python")
    if "[tool.ruff" not in r.read("pyproject.toml") and not r.has("ruff.toml"):
        return _no("ruff not configured")
    legacy = [f for f in (".flake8", ".pylintrc") if r.has(f)] + (["setup.cfg[flake8]"] if "[flake8]" in r.read("setup.cfg") else [])
    if legacy:
        return _no("legacy linter config present: " + ", ".join(legacy))
    # The fleet's values (templates/lint/ruff.toml). A difference is a warning, not a failure:
    # changing them reformats the repo, so it goes with that repo's formatting pass.
    text = r.read("ruff.toml") or r.read("pyproject.toml").split("[tool.ruff", 1)[-1]
    length = re.search(r"(?m)^line-length\s*=\s*(\d+)", text)
    chosen = re.search(r"(?ms)^select\s*=\s*\[(.*?)\]", text)
    rules = set(re.findall(r"[\"']([A-Z]+\d*)[\"']", chosen.group(1))) if chosen else set()
    differs = [] if length and length.group(1) == "120" else [f"line-length {length.group(1) if length else 'unset'} (120)"]
    if {"E", "F", "I", "B", "UP"} - rules and "ALL" not in rules:
        differs.append("select lacks " + ", ".join(sorted({"E", "F", "I", "B", "UP"} - rules)))
    return (WARN, "ruff settings differ from the fleet's: " + "; ".join(differs)) if differs else _ok()


@check("UPS-QA-03")
def _eslint(r, k):
    if not r.js():
        return _ok("no js")
    if r.glob1(".eslintrc*"):
        return _no("legacy .eslintrc present (use eslint.config.*)")
    return _ok() if r.glob1("eslint.config.*") or r.glob1("*/eslint.config.*") else _no("no eslint.config.*")


@check("UPS-QA-05")
def _oneline(r, k):
    return _ok() if r.has(".github/workflows/markdown-oneline.yml") else _no("no markdown-oneline.yml gate")


@check("UPS-QA-06")
def _precommit(r, k):
    if r.path.resolve() == r.hub.resolve():  # the hub owns the kit; test_lint_kit.py holds its own hooks to it
        return _ok() if r.has(".pre-commit-config.yaml") else _no("no .pre-commit-config.yaml")
    source = r.hub / "templates/lint/lint_kit.py"
    if not source.is_file():
        return None, "hub checkout has no lint kit; row not evaluated"
    spec = importlib.util.spec_from_file_location("lint_kit", source)
    kit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kit)
    ok, detail = kit.check(r.path)
    return _ok(detail) if ok else _no(detail)


TEST_DIR_SUFFIXES = (".py", ".ts", ".tsx", ".js", ".rb", ".sh", ".bats", ".go", ".rs", ".java", ".kt")
# Test-file names by stack: JS/TS, Python, Go (`*_test.go`, no tests dir by convention), Java/Kotlin.
TEST_FILE_GLOBS = ("**/*.test.*", "**/*.spec.*", "**/*_test.py", "**/test_*.py", "**/*_test.go",
                   "**/*Test.java", "**/*Tests.java", "**/*Test.kt", "**/*Tests.kt")


@check("UPS-QA-10")
def _tests_exist(r, k):
    for d in ("tests", "test", "spec", "__tests__"):
        p = r.path / d
        if p.is_dir() and any(f.is_file() and f.suffix in TEST_DIR_SUFFIXES for f in p.rglob("*")):
            return _ok()
    if any(r.glob1(g) for g in TEST_FILE_GLOBS):
        return _ok()
    return _no("no test files found")


@check("UPS-QA-11")
def _pytest_cfg(r, k):
    if not r.python():
        return _ok("no python")
    if r.has("pytest.ini") or "[tool:pytest]" in r.read("setup.cfg"):
        return _no("pytest configured in pytest.ini/setup.cfg (move to pyproject [tool.pytest.ini_options])")
    return _ok() if "[tool.pytest.ini_options]" in r.read("pyproject.toml") else _no("no [tool.pytest.ini_options] in pyproject.toml")


@check("UPS-QA-12")
def _js_tests(r, k):
    if not r.js() or "ext" in k:
        return _ok("n/a")
    if r.has("cypress") or r.glob1("cypress.config.*"):
        return _no("Cypress present (retired: migrate to Playwright)")
    pj = r.read("package.json") + " ".join(r.read(f"{s}/package.json") for s in ("frontend", "app", "web"))
    return _ok() if ("vitest" in pj or "@playwright/test" in pj or "jest" in pj) else _no("no vitest/playwright configured")


def _features(r):
    """Lazy import: features_index.py lives beside this file and needs only PyYAML."""
    if not hasattr(r, "_features_res"):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import features_index  # noqa: PLC0415
        r._features_res = features_index.analyze(r.path)
    return r._features_res


@check("UPS-QA-50")
def _feature_index(r, k):
    res = _features(r)
    if res["format"] == "none":
        return _no("no features/features.yml (seed: tools/fanout.sh --kit verify)")
    if res["format"] == "prose":
        return _no(f"{res['index']} is prose only — convert to features/features.yml (features/v1)")
    if not res["ok"]:
        return _no(f"{len(res['errors'])} error(s): {res['errors'][0]}")
    return _ok("legacy shape" if res["format"] == "legacy" else "")


@check("UPS-QA-51")
def _verify_kit(r, k):
    kit = _features(r)["kit"]
    if kit["legacy_evidence_kit"] and kit["legacy_visual_evidence_skill"]:
        return _ok("precedent evidence kit (test/visual/evidence-kit.mjs + visual-evidence skill)")
    missing = [name for name, present in (("verify/verify.yml", kit["config"]), ("verify/scenarios/*.yml", kit["scenarios"] > 0),
                                          ("verify/runner.mjs", kit["runner"]), (".github/workflows/verify.yml", kit["workflow"])) if not present]
    return _no("missing " + ", ".join(missing)) if missing else _ok()


@check("UPS-QA-53")
def _ui_verified(r, k):
    res = _features(r)
    if res["format"] in ("none", "prose"):
        return _no("no feature index to grade")
    c = res["counts"]
    if c["ui"] == 0:
        return _ok("no implemented UI features indexed")
    if c["ui_covered"] < c["ui"]:
        return _no(f"{c['ui'] - c['ui_covered']} of {c['ui']} implemented UI features have no test or scenario")
    if c["ui_verified"] == 0:
        return _no(f"{c['ui']} UI features covered, none carries a verified: stamp")
    return _ok(f"{c['ui_verified']}/{c['ui']} verified")


def _demo(r) -> dict:
    """Lazy, once per repo: demo.py lives beside this file and reads the manifest, the record and the documents."""
    if not hasattr(r, "_demo_res"):
        import demo  # noqa: PLC0415
        r._demo_res = demo.examine(r.path)
    return r._demo_res


@check("UPS-QA-70")
def _demo_manifest(r, k):
    res = _demo(r)
    if not res["present"]:
        return _no("no demo/demo.yml (seed: tools/fanout.sh --kit demo, docs/DEMO.md)")
    bad = res["manifest"]
    return _no(f"{len(bad)} error(s): {bad[0]}") if bad else _ok()


@check("UPS-QA-71")
def _demo_covers(r, k):
    res = _demo(r)
    if not res["present"]:
        return _ok("no demo (UPS-QA-70)")
    bad = res["unshown"]
    return _no(f"{len(bad)} not in the demo: {bad[0]}") if bad else _ok(f"{res['shows']['features']} features, {res['shows']['foundations']} foundations")


@check("UPS-QA-72")
def _demo_recorded(r, k):
    res = _demo(r)
    if not res["present"] or res["manifest"]:
        return _ok("no readable manifest (UPS-QA-70)")
    bad = res["record"]
    return _no(f"{len(bad)} problem(s): {bad[0]}") if bad else _ok("; ".join(res["notes"]))


@check("UPS-QA-73")
def _demo_documents(r, k):
    res = _demo(r)
    if not res["recorded"]:
        return _ok("not recorded (UPS-QA-72)")
    bad = res["stale"]
    return _no(f"{len(bad)} stale: {bad[0]} (demo.py render --write)") if bad else _ok()


@check("UPS-QA-20")
def _ci_caller(r, k):
    t = r.read(".github/workflows/ci.yml")
    if not t:
        return _no("no .github/workflows/ci.yml")
    if re.search(r"uses:\s*bamr87/bamr87/\.github/workflows/standard-ci\.yml@", t):
        return _ok()
    if re.search(r"uses:\s*bamr87/\.github/\.github/workflows/ci\.yml@", t):
        return _no("ci.yml calls bamr87/.github ci.yml, which is retired — call bamr87/bamr87 standard-ci.yml")
    return _no("ci.yml is bespoke (not a thin caller of the shared gate, bamr87/bamr87 standard-ci.yml)")


@check("UPS-QA-32")
def _release(r, k):
    return _ok() if r.has("release-please-config.json", ".release-please-manifest.json") else _no("no release-please config")


# Pin policy for `uses:` refs (UPS-QA-40). A ref is pinned when it names a
# release: a moving major tag (`@v1`), an exact release (`@v1.2.3`), or a full
# 40-char commit SHA (conventionally followed by a `# vX.Y.Z` comment, which is
# not required). Branch refs (`@main`, `@master`, `@stable`), partial versions
# (`@v1.2`), short SHAs and missing refs are not. Local paths (`./…`) carry no
# ref because they resolve in the same commit; that is how the hub calls its own
# workflows and actions. `docker://` images are out of scope.
PIN_RE = re.compile(r"v\d+|v\d+\.\d+\.\d+|[0-9a-f]{40}")
_USES_LINE = re.compile(r"""^\s*(?:-\s+)?uses:\s*(['"]?)([^\s'"#]+)\1""", re.M)


def uses_refs(text: str) -> list[str]:
    """Every `uses:` value in a workflow or action file: job-level reusable
    calls, workflow steps, and composite-action steps. Parsed as YAML so `run:`
    blocks that merely mention `uses:` are ignored; falls back to a line scan if
    the file does not parse."""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError:
        doc = None
    if not isinstance(doc, dict):
        return [m.group(2) for m in _USES_LINE.finditer(text)]
    out: list[str] = []

    def steps(lst):
        for st in lst if isinstance(lst, list) else []:
            if isinstance(st, dict) and isinstance(st.get("uses"), str):
                out.append(st["uses"].strip())

    for job in (doc.get("jobs") or {}).values() if isinstance(doc.get("jobs"), dict) else []:
        if isinstance(job, dict):
            if isinstance(job.get("uses"), str):
                out.append(job["uses"].strip())
            steps(job.get("steps"))
    if isinstance(doc.get("runs"), dict):
        steps(doc["runs"].get("steps"))
    return out


def unpinned_ref(uses: str) -> str | None:
    """None when `uses` satisfies the pin policy, else a short reason."""
    if uses.startswith("./") or uses.startswith("docker://") or "${{" in uses:
        return None
    if "@" not in uses:
        return "no ref"
    ref = uses.rsplit("@", 1)[1]
    if PIN_RE.fullmatch(ref):
        return None
    if re.fullmatch(r"[0-9a-f]{7,39}", ref):
        return "short SHA"
    if re.fullmatch(r"v?\d+(\.\d+)*", ref):
        return "not vMAJOR or vMAJOR.MINOR.PATCH"
    return "branch ref"


def _workflow_files(r) -> list[Path]:
    gh = r.path / ".github"
    files = [p for ext in ("*.yml", "*.yaml") for p in (gh / "workflows").glob(ext)]
    files += [p for name in ("action.yml", "action.yaml") for p in (gh / "actions").rglob(name)]
    return sorted(set(files))


@check("UPS-QA-40")
def _always_latest(r, k):
    bad = [t for t in r.tracked() if Path(t).name in LOCKFILES and t not in hub_lockfile_exception(r)[0]]
    if bad:
        return _no("committed lockfile: " + ", ".join(sorted({Path(b).name for b in bad})[:3]))
    loose: list[str] = []
    for p in _workflow_files(r):
        for u in uses_refs(p.read_text(encoding="utf-8", errors="replace")):
            why = unpinned_ref(u)
            if why:
                loose.append(f"{p.relative_to(r.path / '.github')}: {u} ({why})")
    if not loose:
        return _ok()
    more = f" (+{len(loose) - 3} more)" if len(loose) > 3 else ""
    return _no("uses: not pinned to @vN, @vX.Y.Z or a full SHA: " + "; ".join(loose[:3]) + more)


@check("UPS-QA-41")
def _dependabot(r, k):
    if not r.has(".github/dependabot.yml"):
        return _no("no .github/dependabot.yml")
    why = hub_lockfile_exception(r)[1]  # hub only: a sanctioned runtime whose entry is missing
    return _no("sanctioned runtime not covered: " + "; ".join(why)) if why else _ok()


@check("UPS-FE-01")
def _tokens(r, k):
    if r.zer0_theme():
        return _ok("theme-provided")
    hit = r.grep(r"--(fleet|zer0)-color-|--c-bg|@theme\s*\{|--color-canvas", {".css", ".scss"})
    return _ok(hit or "") if hit else _no("no design-token stylesheet (--fleet-* / --zer0-*)")


@check("UPS-FE-11")
def _skip_link(r, k):
    if r.zer0_theme():
        return _ok("theme-provided")
    hit = r.grep(r"#main-content|skip[- ]?(to|link)", {".html", ".tsx", ".jsx", ".erb", ".liquid", ".ts"})
    return _ok(hit or "") if hit else _no("no skip link found")


@check("UPS-FE-13")
def _feedback(r, k):
    if r.zer0_theme() or r.is_theme_repo():
        c = r.jekyll_config()
        m = re.search(r"page_feedback:\s*\n((?:\s+.+\n)+)", c)
        if m and re.search(r"enabled\s*:\s*true", m.group(1)):
            return _ok("theme widget enabled")
        return _no("zer0-mistakes theme but `page_feedback.enabled: true` is not set in _config.yml")
    hit = r.grep(r"<fleet-feedback|FeedbackButton|fleet-feedback\.js", {".html", ".tsx", ".jsx", ".erb", ".liquid", ".md"})
    return _ok(hit or "") if hit else _no("no feedback widget mounted (<fleet-feedback>)")


CHECKS["UPS-FB-01"] = _feedback


@check("UPS-FE-15")
def _404(r, k):
    if r.zer0_theme():
        return _ok("theme-provided")
    if r.has("404.html", "404.md", "pages/404.md", "public/404.html", "app/not-found.tsx", "src/app/not-found.tsx") or r.grep(r"NotFound|not-found", {".tsx", ".jsx", ".ts"}):
        return _ok()
    return _no("no 404 page/route")


@check("UPS-FE-25")
def _meta(r, k):
    if r.zer0_theme():
        return _ok("theme-provided")
    hit = r.grep(r'og:title|property="og:|jekyll-seo-tag|\{%\s*seo\s*%\}|export const metadata', {".html", ".tsx", ".erb", ".liquid", ".yml", ".ts"})
    return _ok(hit or "") if hit else _no("no og:/seo meta block")


# --------------------------------------------------------------------------- #
# § 18 fleet frontend platform (UPS-FE-70..73; docs/FRONTEND-PLATFORM.md).
# The tier comes from the registry `frontend:` block; tier none is N/A (pass).
# Warn-only per repo until `frontend.enforce: true`, then a failure. Static greps.
# --------------------------------------------------------------------------- #
FE_TIERS = ("shell", "tokens", "none")
FE_TOKEN_RX = r"@bamr87/fleet-tokens|fleet-tokens(\.css|\.json|@v?\d)|--fleet-color-"
FE_SHELL_RX = r"@bamr87/fleet-shell|<fleet-shell[\s>]|fleet-mfe\.json"
FE_STAMP_RX = r"fleet-(tokens|shell) (v\d+\.\d+\.\d+)"


def _frontend(r) -> dict | None:
    e = registry_entry(r)
    fe = (e or {}).get("frontend")
    return fe if isinstance(fe, dict) else None


def _fe_verdict(fe: dict, ok: bool, detail: str):
    if ok:
        return _ok(detail)
    if fe.get("enforce") is True:
        return _no(detail)
    return WARN, detail + " (warn-only until registry frontend.enforce: true)"


@check("UPS-FE-70")
def _fe_declared(r, k):
    e = registry_entry(r)
    if e is None:
        return None, "no hub registry entry for this repo; tier not decidable"
    fe = _frontend(r)
    if fe is None:
        return WARN, "registry entry has no frontend: block (§ 18; tier none if no frontend)"
    if fe.get("tier") not in FE_TIERS:
        return _fe_verdict(fe, False, f"frontend.tier {fe.get('tier')!r} not in {FE_TIERS}")
    return _ok("n/a: no frontend (tier none)" if fe["tier"] == "none" else f"tier {fe['tier']}")


@check("UPS-FE-71")
def _fe_tokens(r, k):
    fe = _frontend(r)
    if fe is None or fe.get("tier") not in ("shell", "tokens"):
        return _ok("n/a: no frontend tier declared" if fe is None else "n/a: tier none")
    if r.zer0_theme() or r.is_theme_repo():
        return _ok("theme-provided (zer0 consumes the fleet tokens)")
    hit = r.grep(FE_TOKEN_RX, {".css", ".scss", ".json", ".ts", ".tsx", ".js", ".html", ".kt", ".gd", ".toml", ".yml"})
    if hit and Path(hit).name.startswith(("fleet-feedback", "fleet-assist")):
        hit = None  # a vendored kit payload's own fallback tokens are not adoption
    return _fe_verdict(fe, bool(hit), hit or "no fleet design-token reference (@bamr87/fleet-tokens or --fleet-color-*)")


@check("UPS-FE-72")
def _fe_shell(r, k):
    fe = _frontend(r)
    if fe is None or fe.get("tier") != "shell":
        return _ok("n/a: not shell tier")
    hit = r.grep(FE_SHELL_RX, {".json", ".ts", ".tsx", ".js", ".jsx", ".html", ".kt", ".py"})
    return _fe_verdict(fe, bool(hit), hit or "fleet app shell not mounted (@bamr87/fleet-shell / <fleet-shell> / fleet-mfe.json)")


@check("UPS-FE-73")
def _fe_no_fork(r, k):
    fe = _frontend(r)
    if fe is None or fe.get("tier") not in ("shell", "tokens"):
        return _ok("n/a")
    want = str(fe.get("token_version") or "none")
    forks = []
    for t in r.tracked():
        name = Path(t).name
        if not (name.startswith("fleet-tokens.") or name.startswith("fleet-shell.")):
            continue
        m = re.search(FE_STAMP_RX, r.read(t, 4000))
        if not m or (m.group(1) == "tokens" and m.group(2) != want):
            forks.append(f"{t} ({'unstamped' if not m else m.group(2) + ' != ' + want})")
    return _fe_verdict(fe, not forks, "forked copy: " + "; ".join(forks[:3]) if forks else "")


@check("UPS-FB-07")
def _fb_template(r, k):
    return _ok() if r.has(".github/ISSUE_TEMPLATE/page_feedback.yml") else _no("no .github/ISSUE_TEMPLATE/page_feedback.yml")


@check("UPS-FB-04")
def _fb_capture(r, k):
    """Console/error capture installed — the half of a report an agent cannot
    ask the reader to reconstruct. The theme installs it from <head> under its
    own name; everyone else vendors the kit's buffer."""
    if r.zer0_theme() or r.is_theme_repo():
        return _ok("theme-provided (console-capture)")
    hit = r.grep(r"__fleetFeedback|fleet-feedback-capture", {".js", ".html", ".tsx", ".jsx", ".erb", ".liquid"})
    return _ok(hit or "") if hit else _no("no console/error capture buffer (vendor capture.js)")


@check("UPS-FB-23")
def _fb_contract(r, k):
    """The issue body contract. The marker comment is the machine-readable half
    — without it the issue pipeline re-templates a report that is already
    structured — and it only exists in an implementation that speaks the
    contract, so grepping for it checks the whole section shape by proxy.

    Theme consumers ship no widget of their own — the theme emits the body, the
    same way it provides the skip link and the 404 page. Deferring here is the
    model FB-01 and FB-04 already use."""
    if r.zer0_theme():
        return _ok("theme-provided")
    hit = r.grep(r"fleet-feedback v1 type=", {".js", ".ts", ".tsx", ".html", ".rb", ".py", ".liquid"})
    return _ok(hit or "") if hit else _no("no fleet-feedback issue marker — the widget does not emit the contract body")


# --------------------------------------------------------------------------- #
# UPS-BE-10/11 bind to `api, app (server-rendered)` (docs/specs/BACKEND.md). binds()
# reads only `applies:`, so an `app` repo binds whether or not anything of it
# runs on a server; these two rows apply the qualifier themselves. A repo with
# no server side (a browser-only SPA, a game, firmware, a stdio tool) has no
# HTTP process to answer /healthz or /version, and is N/A. Any one signal below
# keeps the rows checked, so a doubtful repo stays checked as before.
# --------------------------------------------------------------------------- #
BE_SERVER_FILES = ("manage.py", "config.ru", "config/application.rb", "Procfile", "fly.toml",
                   "wrangler.toml", "wrangler.json", "wrangler.jsonc", "Dockerfile*")
BE_SERVER_DIRS = ("", "app", "frontend", "web", "client", "backend", "api", "server")
BE_NODE_SERVER_DEPS = ("next", "nuxt", "@remix-run/node", "@remix-run/server-runtime", "@sveltejs/kit",
                       "@astrojs/node", "express", "fastify", "koa", "hono", "@nestjs/core", "wrangler")
BE_PY_SERVER_RX = (r"(?im)(?:^\s*|[\"'])(django|fastapi|flask|starlette|aiohttp|sanic|tornado|quart|litestar|"
                   r"falcon|bottle|uvicorn|gunicorn)(?=$|[\s<>=~!\[;@\"',])")
BE_RUBY_SERVER_RX = r"""(?m)^\s*gem\s+["'](rails|sinatra|hanami|roda|puma)["']"""
# Code that answers requests itself with no framework dependency: a Python
# BaseHTTPRequestHandler subclass, an asyncio or wsgiref server, Go's net/http.
# A static-file preview (SimpleHTTPRequestHandler, `python -m http.server`) is
# not a server side, and Node is left to its dependencies, because a static
# app's own tooling (playtest and preview scripts) starts an http server too.
BE_SERVE_CODE_RX = (r"\(\s*(?:http\.server\.)?BaseHTTPRequestHandler\s*\)|\bwsgiref\.simple_server\b"
                    r"|\basyncio\.start_server\(|\bhttp\.ListenAndServe(?:TLS)?\(")


def _manifest_dirs(r) -> list[Path]:
    """Where a dependency manifest counts: the root, each top-level directory
    and apps/* and packages/*, skipping nested repositories (as files() does)."""
    def own(p: Path) -> bool:
        return p.is_dir() and p.name not in SKIP_DIRS and not p.name.startswith(".") and not (p / ".git").exists()

    def children(p: Path) -> list[Path]:
        try:
            return sorted(q for q in p.iterdir() if own(q))
        except OSError:
            return []
    dirs = [r.path]
    for p in children(r.path):
        dirs.append(p)
        if p.name in ("apps", "packages"):
            dirs.extend(children(p))
    return dirs


def _server_dep(d: Path) -> str | None:
    """The server framework a directory's package.json, requirements.txt,
    pyproject.toml or Gemfile depends on, or None."""
    try:
        pj = json.loads((d / "package.json").read_text(encoding="utf-8")) if (d / "package.json").is_file() else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        pj = {}
    if isinstance(pj, dict):
        deps = {name for key in ("dependencies", "devDependencies") if isinstance(pj.get(key), dict) for name in pj[key]}
        hit = next((x for x in BE_NODE_SERVER_DEPS if x in deps), None)
        if hit:
            return f"package.json depends on {hit}"
    for name, rx in (("requirements.txt", BE_PY_SERVER_RX), ("pyproject.toml", BE_PY_SERVER_RX), ("Gemfile", BE_RUBY_SERVER_RX)):
        try:
            text = (d / name).read_text(encoding="utf-8", errors="replace") if (d / name).is_file() else ""
        except OSError:
            text = ""
        m = re.search(rx, re.sub(r"(?m)#.*$", "", text))
        if m:
            return f"{name} depends on {m.group(1)}"
    return None


def _server_side(r, k) -> str | None:
    """Why the repo runs a server (the BE-10/11 evidence), or None when nothing of it does."""
    if "api" in k or "api" in detect_kinds(r):
        return "kind api"
    for d in BE_SERVER_DIRS:
        for f in BE_SERVER_FILES:
            hit = r.glob1(f"{d}/{f}" if d else f)
            if hit:
                return hit
    for d in _manifest_dirs(r):
        dep = _server_dep(d)
        if dep:
            rel = d.relative_to(r.path)
            return dep if rel == Path(".") else f"{rel}/{dep}"
    for p in r.files({".py", ".go"}):
        rel = p.relative_to(r.path)
        if {"test", "tests"} & set(rel.parts) or p.name.startswith("test_") or p.name.endswith("_test.go"):
            continue
        try:
            if p.stat().st_size <= 300_000 and re.search(BE_SERVE_CODE_RX, p.read_text(encoding="utf-8", errors="replace")):
                return str(rel)
        except OSError:
            continue
    return None


BE_NA = "n/a: no server side found — binds to api and app (server-rendered), docs/specs/BACKEND.md"


@check("UPS-BE-10")
def _healthz(r, k):
    if _server_side(r, k) is None:
        return _ok(BE_NA)
    hit = r.grep(r"healthz|/health\b|readyz", {".py", ".ts", ".rb", ".js"})
    return _ok(hit or "") if hit else _no("no /healthz or /readyz route")


@check("UPS-BE-11")
def _version_route(r, k):
    if _server_side(r, k) is None:
        return _ok(BE_NA)
    hit = r.grep(r'["\']/version["\']|/api/version|route.*version', {".py", ".ts", ".rb", ".js"})
    return _ok(hit or "") if hit else _no("no /version endpoint")


@check("UPS-OPS-03")
def _env_not_tracked(r, k):
    bad = [t for t in r.tracked() if re.fullmatch(r"(.*/)?\.env(\.[A-Za-z]+)?", t) and not t.endswith((".example", ".sample", ".template"))]
    return _ok() if not bad else _no("tracked env file: " + ", ".join(bad[:3]))


# --------------------------------------------------------------------------- #
# UPS-WORK — planning & delivery (docs/specs/WORK.md), plus the rows that changed
# with it: UPS-AGENT-07/08/09 (decision D4) and UPS-REPO-21 (decision D5).
#
# KEYED TO THE CONTRACT. docs/specs/WORK.contract.yml (hub) is the machine contract
# for these rows: every path, key, list and regex it names under `definitions:`
# is read from it at run time (`_defs(r)`), never copied here. The few regexes
# the contract states only inside a rule's `pass:` text are in `RULE_RX`, keyed
# by rule id; tools/test_conformance_work.py fails if one stops appearing
# verbatim in the contract. When the hub checkout has no contract (it predates
# bamr87/bamr87#323), these rows report `unverified` instead of guessing.
#
# Result vocabulary (the contract's): pass | warn | fail | unverified. A check
# returns True / WARN / False / None. WARN is a deprecated-but-accepted shape
# (a rule's own `warn:` clause). Separately, every rule the contract marks
# `rollout: warn` reports a would-be fail as a warning too (see warn_only()),
# except a rule's `hard_fail:` cases (see hard_fail()), which always fail.
#
# One failure per root cause: a rule that only reads a file another rule owns
# passes, naming the owner, when the file is missing (CHANGELOG.md belongs to
# UPS-REPO-21; AGENTS.md and its `## Conventions` heading to UPS-AGENT-07).
# --------------------------------------------------------------------------- #
CONTRACT_FILE = "docs/specs/WORK.contract.yml"
WARN = "warn"
FLEET_TYPES_FALLBACK = ("bug", "feature", "docs", "chore", "ci", "refactor", "test", "security", "question")
SPEC_STALE_DAYS, BACKLOG_LAG_DAYS = 30, 60
# Regexes and literals the contract states inside a rule's `pass:` prose (it has
# no named definition for them). Each must appear verbatim in that rule's text.
RULE_RX = {
    "UPS-WORK-03": r"^- \[ \] \*\*(.+?)\*\*",
    "UPS-WORK-05/unreleased": r"^##\s*\[?unreleased\b",
    "UPS-WORK-05/tag": r"^v?\d+\.\d+\.\d+$",
    "UPS-WORK-05/heading": r"^##\s*\[?v?(\d+\.\d+\.\d+)",
    "UPS-WORK-11/task": r"^\s*[-*] \[[ xX]\] ",
    "UPS-WORK-11/id": r"\b(BL-\d{8}-\d{2}|T-\d{3,})\b",
    "UPS-WORK-11/hub-roadmap": "bamr87/bamr87/blob/main/_data/roadmap.yml",
    "UPS-WORK-12/section": r"^##\s+Conventions\b",
    "UPS-WORK-12/dod": r"Definition of Done|pull_request_template",
    "UPS-REPO-21/no-profile": "simple|node|python|ruby",
}

_CONTRACTS: dict[Path, dict | None] = {}


def contract(r) -> dict | None:
    """The hub's WORK contract: {"defs", "rules", "related"}, or None if absent."""
    if r.hub not in _CONTRACTS:
        p = r.hub / CONTRACT_FILE
        try:
            data = yaml.safe_load(p.read_text(encoding="utf-8")) if p.is_file() else None
        except (OSError, yaml.YAMLError):
            data = None
        _CONTRACTS[r.hub] = None if not isinstance(data, dict) else {
            "defs": data.get("definitions") or {}, "rules": data.get("rules") or {}, "related": data.get("related") or {}}
    return _CONTRACTS[r.hub]


def _need_contract(fn):
    """Decorator: report `unverified` (not pass/fail) when the hub has no contract."""
    def wrapped(r, k):
        if contract(r) is None:
            return None, f"hub checkout has no {CONTRACT_FILE} (bamr87/bamr87#323); row not evaluated"
        return fn(r, k)
    wrapped.__name__, wrapped.__doc__ = fn.__name__, fn.__doc__
    return wrapped


def _defs(r) -> dict:
    return (contract(r) or {}).get("defs") or {}


def _rule(r, rid: str) -> dict:
    c = contract(r) or {}
    return (c.get("rules") or {}).get(rid) or (c.get("related") or {}).get(rid) or {}


def warn_only(r) -> dict[str, str]:
    """Rules the contract marks `rollout: warn`: a failure is reported as a
    warning that never counts toward must_failed or `--gate`. Fleet Ops makes a
    rule gate by deleting its marker in docs/specs/WORK.contract.yml; nothing here
    changes."""
    c = contract(r) or {}
    rules = {**(c.get("rules") or {}), **(c.get("related") or {})}
    return {rid: "rollout: warn in docs/specs/WORK.contract.yml"
            + (" (rollout_effect: fails once the marker is removed)" if v.get("rollout_effect") else "")
            for rid, v in rules.items() if isinstance(v, dict) and v.get("rollout") == "warn"}


def _job_uses(r) -> list[tuple[str, str]]:
    """(value, workflow file) for every job-level `uses:` (the uses_keys
    workflow paths outside steps[]) in the repo's pin_scope workflows."""
    keys = [k for k in (_defs(r).get("uses_keys") or {}).get("workflow") or [] if "steps" not in k]
    return [(v, p.name) for p in _pin_files(r) if p.parent.name == "workflows" for v in (yaml_values(p, keys) or [])]


def hard_fail(r, rid: str) -> list[str]:
    """The rule's contract `hard_fail:` cases that hold, as details. Each case is
    `all_of: [{caller: <definition>, ref_re: <definition> | any}, ...]` over the
    job-level `uses:` values, compared up to the '@'. A hit is a fail even while
    the rule carries `rollout: warn` (run_checks never softens it)."""
    if contract(r) is None:
        return []
    d, out = _defs(r), []
    cases = _rule(r, rid).get("hard_fail") or {}
    calls = _job_uses(r) if cases else []
    for name, case in cases.items():
        if not isinstance(case, dict) or case.get("result", "fail") != "fail":
            continue
        found = []
        for want in case.get("all_of") or []:
            target = str(d.get(want.get("caller"), ""))
            rx = None if want.get("ref_re") == "any" else re.compile(d[want["ref_re"]])
            hit = next(((v, f) for v, f in calls if target and v.split("@", 1)[0] == target
                        and (rx is None or ("@" in v and rx.fullmatch(v.split("@", 1)[1])))), None)
            if hit is None:
                break
            found.append((want.get("caller"), hit))
        else:
            if not found:
                continue
            detail = str(case.get("detail") or f"hard_fail.{name}")
            for caller, (v, f) in found:  # fill "<caller>@<ref> in <file>" in all_of order
                detail = detail.replace(f"<{caller}>@<ref> in <file>", f"{v} in {f}", 1)
            out.append(f"hard_fail.{name}: {detail}")
    return out


def _hub_path(r, ref: str) -> Path:
    """A contract path: `hub:x` is relative to the hub checkout, anything else to the repo."""
    ref = str(ref).split()[0]
    return r.hub / ref[4:] if ref.startswith("hub:") else r.path / ref


def _skip(msg: str) -> tuple[None, str]:
    return None, msg


def _git(r, *args: str) -> str:
    try:
        return subprocess.run(["git", "-C", str(r.path), *args], capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def _last_commit(r, rel: str | None = None) -> dt.datetime | None:
    out = _git(r, "log", "-1", "--format=%ct", *(["--", rel] if rel else []))
    return dt.datetime.fromtimestamp(int(out), dt.timezone.utc) if out.isdigit() else None


def _origin_nwo(r) -> str | None:
    url = _git(r, "remote", "get-url", "origin")
    if not url and r.path == Path.cwd().resolve():
        url = os.environ.get("GITHUB_REPOSITORY", "")
    m = re.search(r"(?:github\.com[:/])?([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url)
    return m.group(1).lower() if m else None


def registry_entry(r) -> dict | None:
    """The repo's hub registry entry: set by fleet mode, else matched on the origin remote."""
    if r.registry_entry is None:
        r.registry_entry = {}
        nwo = _origin_nwo(r)
        reg = r.instance / "_data" / "projects.yml"
        if nwo and reg.is_file():
            for e in yaml.safe_load(reg.read_text(encoding="utf-8")) or []:
                if re.sub(r"^https://github\.com/", "", str(e.get("repo_url", ""))).rstrip("/").lower() == nwo:
                    r.registry_entry = e
                    break
    return r.registry_entry or None


def _jsonable(v):
    """YAML -> JSON data model: an unquoted `until: 2027-01-01` loads as a date."""
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_jsonable(x) for x in v]
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    return v


def sdlc_profile(r) -> tuple[dict | None, str, str | None]:
    """(profile, source, error) per the contract's `profile_precedence`:
    `.github/sdlc.yml` first, then the registry `sdlc:` block. A registry
    `modules:` list is normalised to the canonical map (allowed there only)."""
    if not hasattr(r, "_sdlc"):
        f = str(_defs(r).get("sdlc_file") or ".github/sdlc.yml")
        prof, src, err = None, "", None
        if r.has(f):
            src = f
            try:
                data = yaml.safe_load(r.read(f))
                prof = _jsonable(data) if isinstance(data, dict) else {}
                if not isinstance(data, dict):
                    err = "not a YAML mapping"
            except yaml.YAMLError as e:
                prof, err = {}, f"YAML error: {str(e).splitlines()[0]}"
        else:
            e = registry_entry(r)
            if e and isinstance(e.get("sdlc"), dict):
                prof, src = _jsonable(e["sdlc"]), "registry `sdlc:` block"
                if isinstance(prof.get("modules"), list):
                    prof["modules"] = {str(m): True for m in prof["modules"]}
        r._sdlc = (prof, src, err)
    return r._sdlc


def sdlc_modules(prof: dict | None) -> set[str]:
    m = (prof or {}).get("modules")
    if isinstance(m, dict):
        return {str(k) for k, v in m.items() if v}
    return {str(x) for x in m} if isinstance(m, list) else set()


def profile_kinds(r) -> list[str] | None:
    """Kinds from the profile (D6): `kinds:` if given, else the contract's
    `type_kinds` default for `type:`. Marker kinds (`hub`) are dropped."""
    prof = sdlc_profile(r)[0] or {}
    ks = prof.get("kinds") or (_defs(r).get("type_kinds") or {}).get(prof.get("type"))
    ks = [str(x) for x in ks or [] if str(x) in KINDS]
    return ks or None


def _backlog_decl(prof: dict | None) -> dict:
    b = (prof or {}).get("backlog")
    return b if isinstance(b, dict) else {}


def _adr_path(r, prof: dict | None) -> str:
    return str((prof or {}).get("adr_path") or _defs(r).get("adr_path_default") or "docs/adr").strip("/")


def _workflow_texts(r) -> list[tuple[str, str]]:
    d = r.path / ".github" / "workflows"
    return [(p.name, p.read_text(encoding="utf-8", errors="replace")) for p in sorted(d.glob("*.y*ml"))] if d.is_dir() else []


def _section(text: str, heading_rx: str) -> str | None:
    m = re.search(heading_rx + r".*$", text, re.I | re.M)
    if not m:
        return None
    nxt = re.search(r"^##\s", text[m.end():], re.M)
    return text[m.end(): m.end() + nxt.start()] if nxt else text[m.end():]


def _at(node, segs: list[str]) -> list:
    """Values at a contract key path: `<name>` = every value of a mapping,
    `key[]` = every item of the list at key, `key` = that key."""
    if not segs:
        return [node]
    seg, rest = segs[0], segs[1:]
    if seg.startswith("<") and seg.endswith(">"):
        return [v for x in (node.values() if isinstance(node, dict) else []) for v in _at(x, rest)]
    if seg.endswith("[]"):
        items = node.get(seg[:-2]) if isinstance(node, dict) else None
        return [v for x in (items if isinstance(items, list) else []) for v in _at(x, rest)]
    return _at(node[seg], rest) if isinstance(node, dict) and seg in node else []


def yaml_values(p: Path, keys: list[str]) -> list[str] | None:
    """String values parsed (yaml.safe_load) from p at the contract key paths
    `keys` (see _at). Raw text, comments and other keys never count.
    None = the file is not valid YAML."""
    try:
        doc = yaml.safe_load(p.read_text(encoding="utf-8", errors="replace"))
    except yaml.YAMLError:
        return None
    return [v.strip() for key in keys for v in _at(doc, str(key).split(".")) if isinstance(v, str)]


def uses_values(r, p: Path, only: str | None = None) -> list[str] | None:
    """The `uses:` values parsed from a pin_scope file at the contract's
    uses_keys (workflow keys under .github/workflows/, action keys elsewhere);
    `only` restricts to one key path. None = the file is not valid YAML."""
    keys = (_defs(r).get("uses_keys") or {}).get("workflow" if p.parent.name == "workflows" else "action") or []
    return yaml_values(p, [k for k in keys if only is None or k == only])


def _pin_files(r) -> list[Path]:
    """Contract pin_scope (globs relative to the repo root; `**` is recursive)."""
    out: set[Path] = set()
    for g in _defs(r).get("pin_scope") or []:
        out.update(p for p in r.path.glob(g) if p.is_file())
    return sorted(out)


# --- a JSON Schema subset, enough for templates/sdlc/sdlc.schema.json ------ #
# (PyYAML is the checker's only dependency; jsonschema is not installed in CI.)
SCHEMA_KEYWORDS = {"$schema", "$id", "title", "description", "default", "type", "const", "enum", "required",
                   "properties", "additionalProperties", "items", "minItems", "uniqueItems", "pattern",
                   "minLength", "if", "then", "else", "not", "anyOf", "allOf"}
_JSON_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool}


def schema_errors(inst, schema: dict, ptr: str = "") -> list[str]:
    """Violations as `<json-pointer>: message` (empty list = valid)."""
    errs: list[str] = []
    at = ptr or "/"
    unknown = set(schema) - SCHEMA_KEYWORDS
    if unknown:
        return [f"{at}: schema keyword(s) {', '.join(sorted(unknown))} not supported by the checker"]
    t = schema.get("type")
    if t:
        py = _JSON_TYPES.get(t)
        if py is None or not isinstance(inst, py) or (py is not bool and isinstance(inst, bool)):
            return [f"{at}: expected {t}"]
    if "const" in schema and inst != schema["const"]:
        errs.append(f"{at}: must be {json.dumps(schema['const'])}")
    if "enum" in schema and inst not in schema["enum"]:
        errs.append(f"{at}: {json.dumps(inst)} is not one of {', '.join(map(str, schema['enum']))}")
    if isinstance(inst, str):
        if "pattern" in schema and not re.search(schema["pattern"], inst):
            errs.append(f"{at}: {inst!r} does not match {schema['pattern']}")
        if len(inst) < schema.get("minLength", 0):
            errs.append(f"{at}: shorter than {schema['minLength']}")
    if isinstance(inst, list):
        if len(inst) < schema.get("minItems", 0):
            errs.append(f"{at}: fewer than {schema['minItems']} item(s)")
        if schema.get("uniqueItems") and len({json.dumps(x, sort_keys=True) for x in inst}) != len(inst):
            errs.append(f"{at}: items are not unique")
        if isinstance(schema.get("items"), dict):
            for i, x in enumerate(inst):
                errs += schema_errors(x, schema["items"], f"{ptr}/{i}")
    if isinstance(inst, dict):
        for req in schema.get("required", []):
            if req not in inst:
                errs.append(f"{at}: missing required `{req}`")
        props = schema.get("properties") or {}
        for key, val in inst.items():
            if key in props:
                errs += schema_errors(val, props[key], f"{ptr}/{key}")
            elif schema.get("additionalProperties") is False:
                errs.append(f"{ptr}/{key}: unknown key")
    for sub in schema.get("allOf", []):
        errs += schema_errors(inst, sub, ptr)
    if "anyOf" in schema and not any(not schema_errors(inst, s, ptr) for s in schema["anyOf"]):
        errs.append(f"{at}: matches none of anyOf")
    if "not" in schema and not schema_errors(inst, schema["not"], ptr):
        errs.append(f"{at}: matches a forbidden shape (not)")
    if "if" in schema:
        branch = schema.get("then") if not schema_errors(inst, schema["if"], ptr) else schema.get("else")
        if branch:
            errs += schema_errors(inst, branch, ptr)
    return errs


@check("UPS-WORK-01")
@_need_contract
def _sdlc_declared(r, k):
    """Contract UPS-WORK-01: a profile (sdlc_file, else registry_block) valid against sdlc_schema."""
    prof, src, err = sdlc_profile(r)
    if prof is None:
        return _no(f"no {_defs(r).get('sdlc_file')} and no registry `sdlc:` block")
    if err:
        return _no(f"{src}: {err}")
    sp = _hub_path(r, _defs(r).get("sdlc_schema", "hub:templates/sdlc/sdlc.schema.json"))
    if not sp.is_file():
        return _skip(f"{src} found, but the hub checkout has no {sp.relative_to(r.hub)} (bamr87/bamr87#324) to validate it")
    errs = schema_errors(prof, json.loads(sp.read_text(encoding="utf-8")))
    if errs:
        return _no(f"{src}: " + "; ".join(errs[:4]) + (f" (+{len(errs) - 4} more)" if len(errs) > 4 else ""))
    return _ok(f"{src} (type {prof.get('type')})")


@check("UPS-WORK-02")
@_need_contract
def _backlog_of_record(r, k):
    """Contract UPS-WORK-02: file mode = backlog.file exists and, in a
    backlog_lint_scope file parsed as YAML, a value at backlog_lint_keys matches
    backlog_lint_value_re (re.I). Comments, `name:` and invalid YAML never count."""
    b = _backlog_decl(sdlc_profile(r)[0])
    if (b.get("mode") or "issues") != "file":
        return _skip("issues mode: the fleet labels on Issues are not visible offline (UPS-WORK-14)")
    f = b.get("file")
    if not f or not r.has(f):
        return _no(f"backlog.mode is file but backlog.file {f or '(unset)'} is missing")
    d = _defs(r)
    rx = re.compile(d["backlog_lint_value_re"], re.I)
    keys = (d.get("backlog_lint_keys") or {}).get("workflow") or []
    files = sorted({p for g in d.get("backlog_lint_scope") or [] for p in r.path.glob(g) if p.is_file()})
    lint = next((p.name for p in files if any(rx.search(v) for v in yaml_values(p, keys) or [])), None)
    return _ok(f"{f}, linted in {lint}") if lint else _no(f"{f} has no CI lint (no workflow step or job runs a backlog lint; a sync job is not one)")


def _dod_block(text: str, rx: str) -> tuple[str, list[str]] | None:
    m = re.search(rx, text, re.S)
    return (m.group(1), re.findall(RULE_RX["UPS-WORK-03"], m.group(2), re.M)) if m else None


@check("UPS-WORK-03")
@_need_contract
def _definition_of_done(r, k):
    """Contract UPS-WORK-03: the first PR template carries the fleet-dod block with the reference boxes."""
    d = _defs(r)
    path = None
    for p in d.get("pr_templates") or []:
        path = r.glob1(p) if "*" in p else (p if r.has(p) else None)
        if path:
            break
    if not path:
        return _skip("no PR template in the tree; the owner's `.github` default applies and is not visible offline")
    mine = _dod_block(r.read(path), d["dod_block_re"])
    if not mine:
        return _no(f"{path} has no `<!-- fleet-dod:start vN -->` … `<!-- fleet-dod:end -->` block")
    ref_p = _hub_path(r, d["dod_reference"])
    ref = _dod_block(ref_p.read_text(encoding="utf-8"), d["dod_block_re"]) if ref_p.is_file() else None
    if not ref:
        return _skip(f"{path} has a v{mine[0]} block; the hub has no reference template (bamr87/bamr87#319) to compare")
    vers = _defs(r).get("dod_versions") or {"pass_offset": 0, "warn_offset": -1}
    n, have = int(ref[0]), int(mine[0])
    if have == n + int(vers.get("warn_offset", -1)) and have != n + int(vers.get("pass_offset", 0)):
        return WARN, f"{path} carries fleet-dod v{have}; the hub kit is v{n} (previous version: update during the rollout)"
    if have != n + int(vers.get("pass_offset", 0)):
        return _no(f"{path} carries fleet-dod v{have}; the hub kit is v{n}")
    if mine[1] != ref[1]:
        missing = [b for b in ref[1] if b not in mine[1]]
        return _no(f"{path} DoD boxes differ from the kit" + (f" (missing: {', '.join(missing)})" if missing else " (order or wording)"))
    return _ok(f"{path} (fleet-dod v{mine[0]})")


@check("UPS-WORK-04")
@_need_contract
def _adr_log(r, k):
    """Contract UPS-WORK-04 (and WORK-13): <adr_path>/<adr_index> + >= 1 adr_file_re
    file (adr_template_re never counts). adr_alias_re files (ADR-NNNN-slug.md)
    count with a warning until the D2 rename."""
    defs = _defs(r)
    d = _adr_path(r, sdlc_profile(r)[0])
    p = r.path / d
    names = sorted(x.name for x in p.glob("*.md")) if p.is_dir() else []
    tpl = re.compile(defs.get("adr_template_re") or r"^(ADR-)?0000-")
    canon = [n for n in names if re.match(defs["adr_file_re"], n) and not tpl.match(n)]
    alias = [n for n in names if re.match(defs["adr_alias_re"], n) and not tpl.match(n)]
    index = str(defs.get("adr_index") or "README.md")
    if not canon and not alias:
        return _no(f"no ADRs in {d}/ (NNNN-slug.md)")
    if not (p / index).is_file():
        return _no(f"{d}/ has {len(canon) + len(alias)} ADR(s) but no {index} index")
    if alias:
        return WARN, f"{d}/: deprecated ADR- names, rename to NNNN-slug.md (D2): " + ", ".join(alias[:4]) + (f" (+{len(alias) - 4} more)" if len(alias) > 4 else "")
    return _ok(f"{len(canon)} ADR(s) in {d}/")


CHECKS["UPS-WORK-13"] = CHECKS["UPS-WORK-04"]  # contract: same_as UPS-WORK-04


def _latest_tag(r) -> str | None:
    tags = [t for t in _git(r, "tag", "--list", "--sort=-v:refname").splitlines() if re.match(RULE_RX["UPS-WORK-05/tag"], t)]
    return tags[0] if tags else None


@check("UPS-WORK-05")
@_need_contract
def _changelog_hygiene(r, k):
    """Contract UPS-WORK-05: at most one [Unreleased]; newest heading == newest tag."""
    t = r.read(str(_defs(r).get("changelog") or "CHANGELOG.md"))
    if not t:
        return _ok("no CHANGELOG.md, see UPS-REPO-21")
    n = len(re.findall(RULE_RX["UPS-WORK-05/unreleased"], t, re.I | re.M))
    if n > 1:
        return _no(f"CHANGELOG.md has {n} `## [Unreleased]` headings (at most one)")
    m = re.search(RULE_RX["UPS-WORK-05/heading"], t, re.M)
    if not m:
        return _ok("no released version headings yet")
    tag = _latest_tag(r)
    if tag is None:
        return _ok(f"newest heading {m.group(1)}; no version tags in this checkout to compare")
    return _ok(f"{m.group(1)} = {tag}") if m.group(1) == tag.lstrip("v") else _no(f"newest CHANGELOG heading {m.group(1)} ≠ newest tag {tag}")


@check("UPS-WORK-06")
@_need_contract
def _features_hygiene(r, k):
    """Contract UPS-WORK-06: one catalog, no hand-maintained version header."""
    main = next((p for p in ("features/features.yml", "docs/features/features.yml") if r.has(p)), None)
    if main is None:
        return _ok("no features/features.yml (presence is UPS-QA-50)")
    t = r.read(main)
    head = "\n".join(t.splitlines()[:40])
    bad = (["duplicate _data/features.yml"] if r.has("_data/features.yml") else []) + (
        ["hand-maintained version header"] if re.search(r"^\s*#.*\bversion\s*:\s*v?\d+\.\d+", head, re.I | re.M)
        or re.search(r"^version\s*:", t, re.M) else [])
    return _ok() if not bad else _no(f"{main}: " + ", ".join(bad))


def _governance(r):
    """Run hub tools/governance_lint.py check on the repo (cached per repo)."""
    if getattr(r, "_gov", None) is None:
        import importlib.util
        if not (r.hub / "tools" / "governance_lint.py").is_file():
            return None
        spec = importlib.util.spec_from_file_location("governance_lint", r.hub / "tools" / "governance_lint.py")
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        r._gov = mod.check(r.path)
    return r._gov


_GOV_15 = re.compile(r"feature|prd|catalog|TODO-", re.I)


@check("UPS-WORK-17")
@_need_contract
def _pr_review(r, k):
    """Contract UPS-WORK-17 (constitution § 19): a job calls the hub's reusable
    pr-review.yml, which summarizes every CI failure on the PR. The hub defines
    it; every other repo calls it."""
    wf = "bamr87/bamr87/.github/workflows/pr-review.yml"
    if r.path.resolve() == r.hub:
        return _ok("the hub defines pr-review.yml") if r.has(".github/workflows/pr-review.yml") else _no("pr-review.yml is missing")
    for name, text in _workflow_texts(r):
        for jid, job in _jobs(text).items():
            if str((job or {}).get("uses") or "").split("@")[0] == wf:
                return _ok(f"{name} job `{jid}` calls pr-review.yml")
    return _no("no workflow calls bamr87/bamr87 pr-review.yml (seed with tools/fanout.sh --kit pr-review)")


@check("UPS-WORK-15")
@_need_contract
def _prd_features_link(r, k):
    """Contract UPS-WORK-15: PRD <-> feature catalog linked both ways (governance_lint)."""
    g = _governance(r)
    if g is None:
        return None, "hub has no tools/governance_lint.py"
    errs = [e for e in g["errors"] if _GOV_15.search(e) and "constitution" not in e and "amendment" not in e]
    return (_ok(f"{g['features']} <-> {g['prd']}") if not errs else _no("; ".join(errs[:3])))


@check("UPS-WORK-16")
@_need_contract
def _constitution(r, k):
    """Contract UPS-WORK-16: constitution + numbered amendment log (governance_lint)."""
    g = _governance(r)
    if g is None:
        return None, "hub has no tools/governance_lint.py"
    errs = [e for e in g["errors"] if re.search(r"constitution|amendment", e, re.I)]
    return (_ok(f"{g['constitution']}, {len(g['amendments'])} amendment(s)") if not errs else _no("; ".join(errs[:3])))


def _jobs(text: str) -> dict:
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return {}
    jobs = data.get("jobs") if isinstance(data, dict) else None
    return jobs if isinstance(jobs, dict) else {}


def _needs(job: dict) -> set[str]:
    n = job.get("needs") if isinstance(job, dict) else None
    return {n} if isinstance(n, str) else set(n or [])


def _closure(jobs: dict, start: str) -> set[str]:
    seen, todo = set(), [start]
    while todo:
        for n in _needs(jobs.get(todo.pop(), {})) - seen:
            seen.add(n)
            todo.append(n)
    return seen


@check("UPS-WORK-07")
@_need_contract
def _spec_gate(r, k):
    """Contract UPS-WORK-07 (binds only with modules.spec_driven): spec packages,
    BACKLOG.md, a spec-gate job every other job needs — either a `uses:` of the
    hub's reusable spec_gate_workflow (by reference; it runs both tools from the
    kit) or an in-repo job that runs spec_validator.py and backlog_lint.py —
    and any vendored kit tools byte-identical to the hub's copies."""
    if "spec_driven" not in sdlc_modules(sdlc_profile(r)[0]):
        return _ok("module spec_driven not declared")
    d = _defs(r)
    problems = ([] if r.glob1("specs/[0-9][0-9][0-9]-*/spec.md") else ["no specs/NNN-slug/spec.md"]) + \
               ([] if r.has("BACKLOG.md") else ["no BACKLOG.md"])
    gate_wf = str(d.get("spec_gate_workflow") or "bamr87/bamr87/.github/workflows/spec-gate.yml")
    gate = None
    for name, text in _workflow_texts(r):
        jobs = _jobs(text)
        for jid, job in jobs.items():
            by_ref = str((job or {}).get("uses") or "").split("@")[0] == gate_wf
            if by_ref or "spec_validator.py" in yaml.safe_dump(job):
                ungated = [o for o in jobs if o != jid and o not in _closure(jobs, jid) and jid not in _closure(jobs, o)]
                gate = (name, jid, ungated, by_ref or "backlog_lint.py" in text, by_ref)
                break
        if gate:
            break
    if not gate:
        problems.append(f"no CI job runs spec_validator.py or `uses:` {gate_wf} (spec-gate)")
    else:
        name, jid, ungated, linted, by_ref = gate
        if not linted:
            problems.append(f"{name} does not run backlog_lint.py")
        if ungated:
            problems.append(f"jobs in {name} not gated on `{jid}`: {', '.join(ungated)}")
    kit, note = _hub_path(r, d.get("spec_driven_kit", "hub:templates/spec-driven/tools/")), ""
    tools = set(d.get("spec_driven_tools") or [])
    if kit.is_dir():
        for rel in r.tracked():
            base = Path(rel).name
            if base in tools and (kit / base).is_file() and (r.path / rel).is_file() \
                    and (r.path / rel).read_bytes() != (kit / base).read_bytes():
                problems.append(f"{rel} differs from the hub kit")
    else:
        note = f"; hub kit {kit.relative_to(r.hub)}/ not in this checkout (bamr87/bamr87#325), tool parity unchecked"
    how = " (by reference)" if gate and gate[4] else ""
    return _no("; ".join(problems) + note) if problems else _ok(f"spec-gate `{gate[1]}` in {gate[0]}{how}{note}")


@check("UPS-WORK-08")
@_need_contract
def _freshness(r, k):
    """Contract UPS-WORK-08 (scorecard, SHOULD): in-progress spec idle > 30 days;
    backlog file last committed > 60 days before HEAD. The P0/P1 clause is online."""
    head = _last_commit(r)
    if head is None:
        return _skip("no git history in this checkout")
    now, flags = dt.datetime.now(dt.timezone.utc), []
    for spec in sorted(r.path.glob("specs/*/spec.md")):
        m = re.search(r"^\s*(?:[-*]\s*)?\**status\**\s*:\s*\**\s*([a-z-]+)", spec.read_text(encoding="utf-8", errors="replace"), re.I | re.M)
        last = _last_commit(r, str(spec.parent.relative_to(r.path)))
        if m and m.group(1).lower() == "in-progress" and last and (now - last).days > SPEC_STALE_DAYS:
            flags.append(f"{spec.parent.name} in-progress, idle {(now - last).days}d")
    b = _backlog_decl(sdlc_profile(r)[0]).get("file")
    if b and r.has(b):
        last = _last_commit(r, b)
        if last and (head - last).days > BACKLOG_LAG_DAYS:
            flags.append(f"{b} last touched {(head - last).days}d before the last commit")
    return _ok() if not flags else _no("; ".join(flags))


def fleet_types(r) -> set[str]:
    """Contract labels_source: _data/fleet.yml issue_pipeline.labels (types).

    The instance's settings win; an instance that does not set the labels gets
    the framework's, and a checkout with neither gets the fallback.
    """
    for root in dict.fromkeys((r.instance, r.hub)):
        try:
            cfg = yaml.safe_load((root / "_data" / "fleet.yml").read_text(encoding="utf-8")) or {}
            types = cfg["issue_pipeline"]["labels"]["types"]
        except (OSError, KeyError, TypeError, yaml.YAMLError):
            continue
        if types:
            return {str(t) for t in types}
    return set(FLEET_TYPES_FALLBACK)


def _form_labels(p: Path) -> list[str] | None:
    t = p.read_text(encoding="utf-8", errors="replace")
    if p.suffix == ".md":
        m = re.match(r"^---\s*\n(.*?)\n---", t, re.S)
        t = m.group(1) if m else ""
    try:
        labels = (yaml.safe_load(t) or {}).get("labels") or []
    except (yaml.YAMLError, AttributeError):
        return None
    return [x.strip() for x in labels.split(",")] if isinstance(labels, str) else [str(x) for x in labels]


@check("UPS-WORK-09")
@_need_contract
def _form_labels_check(r, k):
    """Contract UPS-WORK-09: no duplicate_label_re label; exactly one fleet type label (form_label_exempt aside)."""
    d = _defs(r)
    dup_rx = re.compile(d["duplicate_label_re"], re.I)
    exempt = set(d.get("form_label_exempt") or [])
    fd = r.path / ".github" / "ISSUE_TEMPLATE"
    forms = sorted(p for p in fd.glob("*") if p.suffix in (".yml", ".yaml", ".md") and p.stem != "config") if fd.is_dir() else []
    if not forms:
        return _skip("no issue forms in the tree (inherited forms are not visible offline)")
    types, bad = fleet_types(r), []
    for p in forms:
        labels = _form_labels(p)
        if labels is None:
            bad.append(f"{p.name} unparseable")
            continue
        if dup := [x for x in labels if dup_rx.match(x)]:
            bad.append(f"{p.name} applies {', '.join(dup)}")
        n = len(set(labels) & types)
        if p.stem not in exempt and n != 1:
            bad.append(f"{p.name} applies {n} fleet type labels (exactly one)")
    return _ok(f"{len(forms)} form(s); repo labels are UPS-WORK-14 (online)") if not bad else _no("; ".join(bad))


@check("UPS-WORK-10")
@_need_contract
def _hub_refs_pinned(r, k):
    """Contract UPS-WORK-10: every parsed `uses:` value (uses_keys) matching
    fleet_uses_value_re has a ref that fullmatches pinned_ref_re. `run:` text,
    other strings and comments are never inspected."""
    d = _defs(r)
    fleet, pin = re.compile(d["fleet_uses_value_re"]), re.compile(d["pinned_ref_re"])
    floating, broken = [], []
    for p in _pin_files(r):
        vals = uses_values(r, p)
        if vals is None:
            broken.append(str(p.relative_to(r.path)))
            continue
        for v in vals:
            m = fleet.match(v)
            if m and not pin.fullmatch(m.group(2)):
                floating.append(f"{p.name}: {m.group(1).rsplit('/', 1)[-1]}@{m.group(2)}")
    problems = ([f"not valid YAML: {', '.join(broken)}"] if broken else []) + (
        ["fleet workflow/action not pinned to @vN, @vX.Y.Z or a full SHA: " + ", ".join(floating[:4])
         + (f" (+{len(floating) - 4} more)" if len(floating) > 4 else "")] if floating else [])
    return _ok() if not problems else _no("; ".join(problems))


def _strip_md_links(t: str) -> str:
    return re.sub(r"!?\[[^\]]*\]\([^)]*\)|<https?://[^>]+>", "", t)


@check("UPS-WORK-11")
@_need_contract
def _planning_files(r, k):
    """Contract UPS-WORK-11: planning files hold no item list and link the backlog of record."""
    b = _backlog_decl(sdlc_profile(r)[0])
    link = b.get("file") if b.get("mode") == "file" and b.get("file") else "/issues"
    bad = []
    for f in _rule(r, "UPS-WORK-11").get("reads") or []:
        t = r.read(f)
        if not r.has(f):
            continue
        plain = _strip_md_links(t)
        if re.search(RULE_RX["UPS-WORK-11/task"], t, re.M):
            bad.append(f"{f} has task-list items")
        if ids := re.findall(RULE_RX["UPS-WORK-11/id"], plain):
            bad.append(f"{f} carries backlog ids ({', '.join(sorted(set(ids))[:3])})")
        if link not in t and RULE_RX["UPS-WORK-11/hub-roadmap"] not in t:
            bad.append(f"{f} does not link the backlog of record ({link})")
    return _ok() if not bad else _no("; ".join(bad))


@check("UPS-WORK-12")
@_need_contract
def _agents_conventions(r, k):
    """Contract UPS-WORK-12: AGENTS.md § Conventions names the backlog, the DoD and
    the literal adr_path (re.I; 'ADR' when the profile sets modules.adr: false).
    A missing AGENTS.md or `## Conventions` heading is UPS-AGENT-07's failure
    (Conventions is one of agents_required_headings); this row then passes."""
    a = r.read(str(_defs(r).get("agents_file") or "AGENTS.md"))
    if not a:
        return _ok("no AGENTS.md, see UPS-AGENT-07")
    sec = _section(a, RULE_RX["UPS-WORK-12/section"])
    if sec is None:
        return _ok("no `## Conventions` section, see UPS-AGENT-07")
    prof = sdlc_profile(r)[0]
    adr_off = isinstance((prof or {}).get("modules"), dict) and prof["modules"].get("adr") is False
    adr = "ADR" if adr_off else _adr_path(r, prof)
    missing = [n for n, ok in (("backlog", re.search(r"backlog", sec, re.I)),
                               ("Definition of Done", re.search(RULE_RX["UPS-WORK-12/dod"], sec, re.I)),
                               (f"ADR path `{adr}`", re.search(re.escape(adr), sec, re.I))) if not ok]
    return _ok() if not missing else _no("AGENTS.md § Conventions does not name: " + ", ".join(missing))


def _h2(r, text: str) -> list[str]:
    rx = _defs(r).get("agents_heading_re") or r"^##[ \t]+(.+?)[ \t]*#*[ \t]*$"
    return [h.strip() for h in re.findall(rx, text, re.M)]


@check("UPS-AGENT-07")
@_need_contract
def _agents_md(r, k):
    """Contract related.UPS-AGENT-07: agents_file has every agents_required_headings
    name (trimmed, case-insensitive; agents_heading_order / agents_extra_headings
    decide order and extras) and no agents_todo_re line."""
    d = _defs(r)
    a = r.read(str(d.get("agents_file") or "AGENTS.md"))
    if not a:
        return _no("no AGENTS.md (canonical agent file, D4)")
    want = [str(x) for x in d.get("agents_required_headings") or []]
    heads = [h.lower() for h in _h2(r, a)]
    problems = []
    absent = [w for w in want if w.lower() not in heads]
    if absent:
        problems.append("missing ## " + ", ".join(absent))
    elif d.get("agents_heading_order") and [h for h in heads if h in {w.lower() for w in want}] != [w.lower() for w in want]:
        problems.append("required headings out of order")
    if d.get("agents_extra_headings") is False and (extra := [h for h in heads if h not in {w.lower() for w in want}]):
        problems.append("extra headings: " + ", ".join(extra[:3]))
    if re.search(d.get("agents_todo_re") or r"^TODO:", a, re.M):
        problems.append("scaffold `TODO:` lines left")
    return _ok() if not problems else _no("AGENTS.md: " + "; ".join(problems))


@check("UPS-AGENT-08")
@_need_contract
def _claude_pointer(r, k):
    """Contract related.UPS-AGENT-08: claude_file has a claude_pointer_re line, no
    agents_required_headings heading, and <= claude_max_nonblank_lines non-blank lines."""
    d = _defs(r)
    t = r.read(str(d.get("claude_file") or "CLAUDE.md"))
    if not t:
        return _no("no CLAUDE.md pointer")
    problems = []
    if not re.search(d["claude_pointer_re"], t, re.M):
        problems.append(f"no `{d.get('claude_pointer', '@AGENTS.md')}` import line")
    want = {str(x).lower() for x in d.get("agents_required_headings") or []}
    if dup := [h for h in _h2(r, t) if h.lower() in want]:
        problems.append("carries AGENTS.md headings: " + ", ".join(dup[:3]))
    limit = int(d.get("claude_max_nonblank_lines", 20))
    n = sum(1 for line in t.splitlines() if line.strip())
    if n > limit:
        problems.append(f"{n} non-blank lines (max {limit})")
    return _ok() if not problems else _no("CLAUDE.md: " + "; ".join(problems))


@check("UPS-AGENT-09")
@_need_contract
def _agents_kit_stamp(r, k):
    """Contract related.UPS-AGENT-09: kit_stamp.file matches kit_stamp.re. A
    missing AGENTS.md is UPS-AGENT-07's failure."""
    ks = _defs(r).get("kit_stamp") or {}
    f = str(ks.get("file") or "AGENTS.md")
    a = r.read(f)
    if not a:
        return _ok(f"no {f}, see UPS-AGENT-07")
    m = re.search(ks["re"], a)
    return _ok(f"kit {m.group(1)} v{m.group(2)}") if m else _no(f"{f} lacks the kit stamp {ks.get('format', '')}".rstrip())


SQUASH_RE = re.compile(r"squash subject|squash[- ]merge is the default|gh pr merge\b[^\n]*--squash", re.I)


@check("UPS-AGENT-16")
def _agents_agree(r, k):
    """AGENTS.md does not contradict the merge-commit rule (constitution § 12.2)
    and names the pre-commit checks where the repo has them (UPS-QA-06)."""
    a = r.read("AGENTS.md")
    if not a:
        return _ok("no AGENTS.md, see UPS-AGENT-07")
    problems = []
    m = SQUASH_RE.search(a)
    if m:
        problems.append(f"says \"{m.group(0)}\" (the fleet lands merge commits)")
    if r.has(".pre-commit-config.yaml") and "pre-commit" not in a:
        problems.append("does not name the pre-commit checks")
    return _ok() if not problems else _no("AGENTS.md " + "; ".join(problems) + " (tools/fanout.sh --kit lint)")


@check("UPS-REPO-21")
@_need_contract
def _release_please(r, k):
    """Contract related.UPS-REPO-21: CHANGELOG.md; release_files parse; release-type
    allowed for the repo type (release_types); a job-level `uses:` of
    release_workflow at a pinned ref. A legacy_release_workflow caller (instead
    of release_workflow) fails at any ref; `rollout: warn` reports it as a warning
    (the rule's rollout_effect), like every other failure of this rule."""
    d = _defs(r)
    prof = sdlc_profile(r)[0] or {}
    rtype = prof.get("type")
    allowed_map = d.get("release_types") or {}
    if rtype in allowed_map and not allowed_map[rtype]:
        return _ok(f"type {rtype}: release-please does not apply")
    allowed = allowed_map.get(rtype) if rtype in allowed_map else RULE_RX["UPS-REPO-21/no-profile"].split("|")
    problems = [] if r.has(str(d.get("changelog") or "CHANGELOG.md")) else ["no CHANGELOG.md"]
    cfg = None
    for f in d.get("release_files") or []:
        if not r.has(f):
            problems.append(f"no {f}")
            continue
        try:
            data = json.loads(r.read(f))
        except json.JSONDecodeError:
            problems.append(f"{f} is not valid JSON")
            continue
        if f == "release-please-config.json":
            cfg = data
    if isinstance(cfg, dict):
        rt = ((cfg.get("packages") or {}).get(".") or {}).get("release-type")
        if rt not in allowed:
            problems.append(f"packages[\".\"].release-type is {rt!r} (allowed for {'type ' + rtype if rtype in allowed_map else 'a repo with no profile'}: {'|'.join(allowed)})")
    job_key = next(iter((d.get("uses_keys") or {}).get("workflow") or []), None)
    calls = [v for p in _pin_files(r) if p.parent.name == "workflows" for v in (uses_values(r, p, only=job_key) or [])]
    pin = re.compile(d["pinned_ref_re"])
    hub_refs = [v.split("@", 1)[1] for v in calls if v.split("@", 1)[0] == d["release_workflow"] and "@" in v]
    legacy = [v for v in calls if v.split("@", 1)[0] == d.get("legacy_release_workflow")]
    if hub_refs and not any(pin.fullmatch(x) for x in hub_refs):
        problems.append(f"release-please.yml called at an unpinned ref (@{hub_refs[0]})")
    elif not hub_refs and legacy:
        problems.append(f"migrate to {d['release_workflow']}@v1 (decision D3); today it calls {legacy[0]}")
    elif not hub_refs:
        problems.append(f"no job calls {d['release_workflow']}")
    return _no("; ".join(problems)) if problems else _ok()


# --------------------------------------------------------------------------- #
# running
# --------------------------------------------------------------------------- #
def load_specs(hub: Path) -> dict:
    return yaml.safe_load((hub / "_data" / "specs.yml").read_text(encoding="utf-8")) or {}


def binds(req: dict, kinds: list[str], tier: str) -> bool:
    if tier in ("fork", "archived"):
        return False
    applies = set(req.get("applies") or [])
    notes = " ".join(req.get("applies_notes") or []).lower()
    if "all" in applies:
        for kd in kinds:
            if f"except {kd}" in notes or (f"except" in notes and kd in notes.split("except", 1)[1]):
                if len(kinds) == 1:
                    return False
        return True
    return bool(applies & set(kinds))


QUALITY_CONTRACT_FILE = "docs/specs/QUALITY.contract.yml"


def quality_warn_only(r) -> dict[str, str]:
    """warn_only() for docs/specs/QUALITY.contract.yml: the rules (and related rows)
    it marks `rollout: warn` report a would-be fail as a warning. Read from the
    hub checkout like the WORK contract, into its own `qdata` (never `d`/`defs`,
    which belong to WORK.contract.yml). Kept beside warn_only() rather than inside
    it so either function can change without touching the other."""
    if r.hub not in _QUALITY_ROLLOUT:
        try:
            qdata = yaml.safe_load((r.hub / QUALITY_CONTRACT_FILE).read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            qdata = None
        qrules = {} if not isinstance(qdata, dict) else {**(qdata.get("rules") or {}), **(qdata.get("related") or {})}
        _QUALITY_ROLLOUT[r.hub] = {rid: f"rollout: warn in {QUALITY_CONTRACT_FILE}" for rid, v in qrules.items()
                                   if isinstance(v, dict) and v.get("rollout") == "warn"}
    return _QUALITY_ROLLOUT[r.hub]


_QUALITY_ROLLOUT: dict[Path, dict[str, str]] = {}


def run_checks(repo: Repo, kinds: list[str], tier: str, specs: dict) -> dict:
    results, unverified, warnings, manual = [], [], [], 0
    for req in specs.get("requirements", []):
        if req.get("level") == "retired":  # kept in the spec for history; never checked
            continue
        if not binds(req, kinds, tier):
            continue
        fn = CHECKS.get(req["id"])
        if fn is None:
            manual += 1
            continue
        try:
            ok, detail = fn(repo, kinds)
        except Exception as e:  # noqa: BLE001 — a checker bug must not hide the other results
            ok, detail = False, f"checker error: {e}"
        try:
            hard = hard_fail(repo, req["id"])
        except Exception as e:  # noqa: BLE001
            hard = [f"checker error (hard_fail): {e}"]
        if hard:  # a contract hard_fail case: always a fail, never softened by rollout: warn
            results.append({"id": req["id"], "level": req["level"], "ok": False, "hard_fail": True,
                            "detail": "; ".join(hard + ([detail] if ok is False and detail else [])),
                            "spec": req.get("area", "")})
            continue
        if ok is None:  # not decidable offline
            unverified.append({"id": req["id"], "level": req["level"], "detail": detail})
            continue
        rollout = {**quality_warn_only(repo), **warn_only(repo)}
        if ok == WARN or (not ok and req["id"] in rollout):  # reported, never counted
            warnings.append({"id": req["id"], "level": req["level"], "detail": detail,
                             "why_warn": "deprecated shape (the rule's warn clause)" if ok == WARN else rollout[req["id"]],
                             "spec": f"docs/specs/{area_file(req.get('area', ''), specs)}"})
            continue
        results.append({"id": req["id"], "level": req["level"], "ok": bool(ok), "detail": detail,
                        "spec": req.get("area", "")})
    failing = [x for x in results if not x["ok"]]
    return {
        "path": str(repo.path), "kinds": kinds, "tier": tier,
        "checked": len(results) + len(warnings), "passed": len(results) - len(failing),
        "must_failed": sum(1 for x in failing if x["level"] == "MUST"),
        "should_failed": sum(1 for x in failing if x["level"] == "SHOULD"),
        "manual": manual,
        "unverified": unverified,
        "warnings": warnings,
        "failing": [{"id": x["id"], "level": x["level"], "detail": x["detail"],
                     "spec": f"docs/specs/{area_file(x['spec'], specs)}", **({"hard_fail": True} if x.get("hard_fail") else {})}
                    for x in failing],
    }


def area_file(area: str, specs: dict) -> str:
    for a in specs.get("areas", []):
        if a["id"] == area:
            return Path(a["file"]).name
    return "README.md"


def render_text(res: dict, name: str) -> str:
    lines = [f"UPS conformance — {name}  kinds={','.join(res['kinds'])} tier={res['tier']}",
             f"  checked {res['checked']}  passed {res['passed']}  MUST failing {res['must_failed']}  "
             f"SHOULD failing {res['should_failed']}  manual {res['manual']}"
             + (f"  unverified {len(res['unverified'])}" if res.get("unverified") else "")
             + (f"  warnings {len(res['warnings'])}" if res.get("warnings") else "")]
    for f in sorted(res["failing"], key=lambda x: (x["level"] != "MUST", x["id"])):
        lines.append(f"  {'✗' if f['level'] == 'MUST' else '~'} {f['id']:<14} {f['level']:<6} {f['detail']}  ({f['spec']})")
    for w in res.get("warnings", []):
        lines.append(f"  ! {w['id']:<14} WARN   {w['detail']}  ({w['spec']}; {w['why_warn']})")
    for u in res.get("unverified", []):
        lines.append(f"  ? {u['id']:<14} {u['level']:<6} {u['detail']}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# fleet mode
# --------------------------------------------------------------------------- #
def registry_tier(entry: dict, standards: dict) -> str:
    if entry.get("tier"):
        return str(entry["tier"])
    ov = (standards.get("tier_overrides") or {}).get(entry.get("name"))
    if ov:
        return str(ov)
    return str((standards.get("status_tier") or {}).get(entry.get("status"), "experiment"))


def kinds_from_stack(entry: dict) -> list[str] | None:
    """Registry-declared kinds win; otherwise None (detect from files)."""
    k = entry.get("kinds")
    return [str(x) for x in k] if isinstance(k, list) and k else None


def instance_data(instance: Path, hub: Path, name: str) -> Path:
    """An instance's own `_data/<name>`, else the framework's as the default."""
    own = instance / "_data" / name
    return own if own.is_file() else hub / "_data" / name


def fleet(hub: Path, write: Path | None, as_json: bool, instance: Path | None = None) -> int:
    """Check every checked-out repo of one instance's registry.

    `hub` is the framework checkout (spec, contracts, kits, tools). `instance`
    is the control plane whose `_data/projects.yml` lists the repos and whose
    `projects/` holds them; it defaults to `hub`, the single-root layout. The
    registry is the instance's alone; `standards.yml` is the instance's when it
    has one, else the framework's tiers.
    """
    instance = instance or hub
    specs = load_specs(hub)
    registry = yaml.safe_load((instance / "_data" / "projects.yml").read_text(encoding="utf-8")) or []
    standards = yaml.safe_load(instance_data(instance, hub, "standards.yml").read_text(encoding="utf-8")) or {}
    repos, skipped = [], []
    for e in registry:
        sub = e.get("submodule_path")
        if not sub:
            continue
        path = instance / sub
        if not (path / ".git").exists() and not (path / "README.md").exists():
            skipped.append({"name": e["name"], "reason": "not checked out"})
            continue
        tier = registry_tier(e, standards)
        if tier in ("fork", "archived"):
            skipped.append({"name": e["name"], "reason": f"tier {tier}"})
            continue
        repo = Repo(path, hub, instance)
        repo.registry_entry = e
        kinds = kinds_from_stack(e) or profile_kinds(repo) or detect_kinds(repo)
        res = run_checks(repo, kinds, tier, specs)
        nwo = re.sub(r"^https://github\.com/", "", str(e.get("repo_url", ""))).rstrip("/")
        rec = {"name": e["name"], "nwo": nwo, "path": sub, **{k: v for k, v in res.items() if k != "path"}}
        repos.append(rec)
        if not as_json:
            print(render_text(res, e["name"]))
    out = {
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "spec_version": str(specs.get("version", "?")),
        "checker_version": CHECKER_VERSION,
        "implemented_checks": len(CHECKS),
        "summary": {
            "repos": len(repos),
            "conformant": sum(1 for r in repos if r["must_failed"] == 0),
            "must_failures": sum(r["must_failed"] for r in repos),
            "should_failures": sum(r["should_failed"] for r in repos),
            "warnings": sum(len(r.get("warnings", [])) for r in repos),
            "top_failing_ids": top_ids(repos),
        },
        "skipped": skipped,
        "repos": repos,
    }
    if as_json:
        print(json.dumps(out, indent=2))
    else:
        s = out["summary"]
        print(f"\nfleet: {s['repos']} repos, {s['conformant']} with no MUST failures, "
              f"{s['must_failures']} MUST / {s['should_failures']} SHOULD failures, {s['warnings']} warnings; skipped {len(skipped)}")
        print("most common MUST gaps: " + ", ".join(f"{i} ({n})" for i, n in s["top_failing_ids"][:8]))
    if write:
        header = ("# GENERATED by tools/conformance.py fleet — the fleet's UPS conformance snapshot.\n"
                  "# Read by dash-gen targets (the repo-evolution brief) and the dash. Regenerate with\n"
                  "# `tools/dash spec fleet --write`; do not hand-edit.\n")
        # The `security:` block is another generator's (tools/scorecard_snapshot.py,
        # fed by the weekly scorecard-sweep.yml): carry it over byte for byte, or a
        # local regeneration would wipe the week's sweep.
        prev = write.read_text(encoding="utf-8") if write.is_file() else ""
        start, end = security_span(prev)
        kept = "" if start is None else prev[start:end]
        write.write_text(header + yaml.safe_dump(out, sort_keys=False, allow_unicode=True, width=120) + kept,
                         encoding="utf-8")
        print(f"wrote {write}" + (" (security: block preserved)" if kept else ""))
    return 0


def security_span(text: str) -> tuple[int | None, int | None]:
    """[start, end) of the top-level `security:` block in conformance.yml text, or (None, None).

    The block runs from its `security:` line to the next top-level key (a line
    starting with a letter, digit, `_` or `"`) or the end of the file; its own
    comment and indented lines belong to it.
    """
    m = re.search(r"(?m)^security:[ \t]*(?:#.*)?$", text)
    if not m:
        return None, None
    nxt = re.search(r"(?m)^[A-Za-z0-9_\"']", text[m.end():])
    return m.start(), (m.end() + nxt.start()) if nxt else len(text)


def top_ids(repos: list[dict]) -> list[list]:
    counts: dict[str, int] = {}
    for r in repos:
        for f in r["failing"]:
            if f["level"] == "MUST":
                counts[f["id"]] = counts.get(f["id"], 0) + 1
    return [[i, n] for i, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Universal Project Standard checker")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="check one repository (default: cwd)")
    c.add_argument("path", nargs="?", default=".")
    c.add_argument("--kinds", help="comma-separated stack kinds (default: detect)")
    c.add_argument("--tier", default="active")
    c.add_argument("--gate", action="store_true", help="exit 1 on any MUST failure")
    c.add_argument("--json", action="store_true")
    c.add_argument("--hub", default=str(HUB_DEFAULT), help="hub checkout holding _data/specs.yml")
    f = sub.add_parser("fleet", help="check every checked-out submodule")
    f.add_argument("--write", nargs="?", const="",
                   help="write the snapshot (default: the instance's _data/conformance.yml)")
    f.add_argument("--json", action="store_true")
    f.add_argument("--hub", default=str(HUB_DEFAULT))
    k = sub.add_parser("kinds", help="print detected kinds for a path")
    k.add_argument("path", nargs="?", default=".")
    k.add_argument("--hub", default=str(HUB_DEFAULT))
    for p in (c, f, k):
        p.add_argument("--instance", default=os.environ.get("FLEET_HOME") or None,
                       help="the control plane that owns the repos: its _data/projects.yml and projects/ "
                            "(default: $FLEET_HOME, else --hub; docs/adr/0011)")
    a = ap.parse_args(argv)
    hub = Path(a.hub)
    instance = Path(a.instance) if a.instance else hub

    if a.cmd == "fleet":
        write = None if a.write is None else Path(a.write) if a.write else instance / "_data" / "conformance.yml"
        return fleet(hub, write, a.json, instance)
    repo = Repo(Path(a.path), hub, instance)
    if a.cmd == "kinds":
        print(",".join(detect_kinds(repo)))
        return 0
    kinds = [x.strip() for x in a.kinds.split(",") if x.strip()] if a.kinds else (profile_kinds(repo) or detect_kinds(repo))
    bad = [x for x in kinds if x not in KINDS]
    if bad:
        ap.error(f"unknown kinds: {bad} (valid: {', '.join(KINDS)})")
    res = run_checks(repo, kinds, a.tier, load_specs(hub))
    print(json.dumps(res, indent=2) if a.json else render_text(res, repo.path.name))
    return 1 if (a.gate and res["must_failed"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
