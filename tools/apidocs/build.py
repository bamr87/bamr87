#!/usr/bin/env python3
"""
apidocs — build the hub's Python API reference with Sphinx.

The reference is generated from the source, never written (UPS-DOC-05), and
Sphinx does the generating, the role docs/DOCS-SYSTEM.md gives it: library
reference from docstrings. The output is not a site of its own: the JSON
builder writes one document per module, and the console's Docs page renders
them beside the hub's other documents (tools/console/hub_docs.py), on a
running console and in the public build alike.

What is documented: every non-test Python module of the hub's own code,
`tools/` (the scripts, the console, fleetcore, jev, weekly, the TUI) and
`.github/scripts/dash-gen/`. Both are staged as packages, `tools` and
`dash_gen`, under names Python can carry (`gen-catalog.py` is the module
`tools.gen_catalog`); a folder with no `__init__.py` gets one whose
docstring is its README's summary line. sphinx-autoapi reads the staged
copies statically, so nothing is imported.

What is never documented (constitution § 14.2): a file a glob in the root
`.siteignore` matches, the same rule the Docs page applies to documents.

Output (default .fleet/apidocs/, gitignored):
  pages-<stamp>/  the JSON builder's output: <docname>.fjson per page. Each
                  build writes a new folder, then swaps manifest.json to name
                  it (os.replace) and removes the older folders, so a console
                  reading the reference during a rebuild never meets a
                  manifest whose pages are gone
  manifest.json   apidocs/v1: when, from which commit, the source hash, the
                  folder of its pages (`pages_dir`), the module → file map, and
                  one row per page (docname, title, summary, words, module, kind)
  build.log       Sphinx's warnings (the hub's docstrings are prose, so
                  there are many; none fails the build)

Usage:
  python3 tools/apidocs/build.py [--out DIR] [--if-stale] [--json]
    --if-stale   do nothing when the manifest's source hash matches the
                 sources (the public build runs this twice)
  Exit 0 when built or current; 3 when Sphinx or sphinx-autoapi is not
  installed (pip install -r tools/apidocs/requirements.txt), which a caller
  may treat as "no reference"; 1 when the build itself failed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import hashlib
import html
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DEFAULT_OUT = ROOT / ".fleet" / "apidocs"
SCHEMA = "apidocs/v1"
REPO = "bamr87/bamr87"

#: (repository folder, package name) — the hub's own Python, staged as packages.
SOURCES = (("tools", "tools"), (".github/scripts/dash-gen", "dash_gen"))
#: Folders that are not the hub's Python: the page's sources, generated code, installs.
SKIP_DIRS = frozenset({"node_modules", "__pycache__", "web", "dist", "migrations", "vendor"})
#: Tests and smoke scripts document nothing a caller uses.
SKIP_FILE = re.compile(r"^(test_.*|.*_test|conftest|smoke_.*)\.py$")
#: Pages Sphinx writes that are not a document of the reference.
SPECIAL = frozenset({"genindex", "py-modindex", "search"})

_TAG = re.compile(r"<[^>]+>")
_P = re.compile(r"<p>(.*?)</p>", re.S)

ROOT_PAGE = """Python API reference
====================

The hub's own Python, generated from its source by Sphinx (sphinx-autoapi reads
the files; nothing is imported): ``tools`` — the scripts, the console, fleetcore,
jev, weekly and the TUI — and ``dash_gen``, the generators under
``.github/scripts/dash-gen/``. A module whose file name has a hyphen is listed
under its importable name (``gen-catalog.py`` is ``tools.gen_catalog``). Each
entry links to its lines on GitHub.

Rebuild it with ``python3 tools/apidocs/build.py``.

.. toctree::
   :maxdepth: 2
"""


def _docs_index():
    """tools/docs_index.py, loaded by path: its file list and its summary line."""
    spec = importlib.util.spec_from_file_location("docs_index", ROOT / "tools" / "docs_index.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ident(name: str) -> str:
    out = re.sub(r"[^0-9A-Za-z_]", "_", name)
    return f"m_{out}" if out[:1].isdigit() else out


def siteignore(root: Path) -> list[str]:
    """The root `.siteignore` globs (constitution § 14.2), one per line, `#` comments; tools/console/hub_docs.py
    reads the same file the same way, and tools/test_apidocs.py holds the two equal."""
    try:
        lines = (root / ".siteignore").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]


def ignored(path: str, globs: list[str]) -> bool:
    return any(fnmatch.fnmatch(path, g) or path.startswith(g.rstrip("*").rstrip("/") + "/") for g in globs)


def plan(root: Path = ROOT, files: list[str] | None = None) -> list[tuple[str, str]]:
    """(repository path, module name) for every file to document, sorted. A name two files would share keeps the
    first; a file the root `.siteignore` matches is never documented."""
    files = _docs_index().list_files(str(root)) if files is None else files
    globs = siteignore(root)
    out: dict[str, str] = {}
    for rel in sorted(files):
        if not rel.endswith(".py") or ignored(rel, globs):
            continue
        for folder, package in SOURCES:
            if not rel.startswith(folder + "/"):
                continue
            parts = rel[len(folder) + 1:].split("/")
            if any(p in SKIP_DIRS or p.startswith(".") for p in parts[:-1]) or SKIP_FILE.match(parts[-1]):
                break
            stem = parts[-1][:-3]
            names = [package] + [_ident(p) for p in parts[:-1]] + ([] if stem == "__init__" else [_ident(stem)])
            out.setdefault(".".join(names), rel)
            break
    return sorted(((rel, name) for name, rel in out.items()), key=lambda x: x[1])


def source_hash(root: Path, rows: list[tuple[str, str]]) -> str:
    """What the reference is built from: every staged file, this builder, its Sphinx configuration and the
    `.siteignore` that decides what is left out."""
    h = hashlib.sha256()
    for rel in [r for r, _ in rows] + ["tools/apidocs/build.py", "tools/apidocs/conf.py", ".siteignore"]:
        h.update(rel.encode())
        try:
            h.update(hashlib.sha256((root / rel).read_bytes()).digest())
        except OSError:
            h.update(b"-")
    return h.hexdigest()


def stage(root: Path, rows: list[tuple[str, str]], dest: Path) -> dict[str, str]:
    """Copy the files under their module paths; give every folder an __init__.py. Module → repository path."""
    di = _docs_index()
    modules: dict[str, str] = {}
    for rel, name in rows:
        target = dest.joinpath(*name.split("."))
        target = target / "__init__.py" if rel.endswith("/__init__.py") else target.with_suffix(".py")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, target)
        modules[name] = rel
    for folder, package in SOURCES:
        base = dest / package
        if not base.is_dir():
            continue
        for d in [base, *[p for p in base.rglob("*") if p.is_dir()]]:
            init = d / "__init__.py"
            name = ".".join([package, *d.relative_to(base).parts])
            if init.exists():
                continue
            src = folder + ("/" + "/".join(d.relative_to(base).parts) if d != base else "")
            readme = root / src / "README.md"
            summary = di.describe(readme.read_text(encoding="utf-8"))[1] if readme.is_file() else ""
            summary = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", summary).replace("\\|", "|").replace('"""', "'''")
            init.write_text(f'"""{summary or f"The {src}/ folder."}"""\n', encoding="utf-8")
            modules.setdefault(name, src)
    return modules


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub("", fragment))).strip()


def pages(json_dir: Path, modules: dict[str, str]) -> list[dict]:
    """One row per page of the build: what the Docs page lists."""
    rows = []
    for f in sorted(json_dir.rglob("*.fjson")):
        docname = f.relative_to(json_dir).with_suffix("").as_posix()
        if docname in SPECIAL:
            continue
        data = json.loads(f.read_text(encoding="utf-8"))
        body = data.get("body") or ""
        module = ""
        if docname.startswith("autoapi/") and docname.endswith("/index"):
            module = docname[len("autoapi/"):-len("/index")].replace("/", ".")
        para = next((_text(p) for p in _P.findall(body) if _text(p)), "")
        summary = re.match(r"(.+?[.!?])(\s|$)", para)
        summary = summary.group(1) if summary else para
        if len(summary) > 240:  # cut at a word, never through one
            summary = summary[:240].rsplit(" ", 1)[0].rstrip(",;:—- ") + "…"
        source = modules.get(module, "")
        if docname == "index":
            kind = "index"
        elif not module:
            kind = "page"
        else:  # a package is a folder, or its __init__.py
            kind = "package" if not source.endswith(".py") or source.endswith("__init__.py") else "module"
        rows.append({"docname": docname, "title": _text(data.get("title") or "") or docname, "summary": summary,
                     "words": len(_text(body).split()), "module": module, "kind": kind, "source": source})
    return rows


def _git(root: Path, *args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=15).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def build(out: Path = DEFAULT_OUT, root: Path = ROOT, if_stale: bool = False) -> dict:
    """Build the reference into `out`; return its manifest. Raises ImportError without Sphinx or sphinx-autoapi."""
    rows = plan(root)
    digest = source_hash(root, rows)
    manifest_path = out / "manifest.json"
    if if_stale and manifest_path.is_file():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        if old.get("source_hash") == digest and (out / old.get("pages_dir", "json") / "index.fjson").is_file():
            return old | {"skipped": True}
    import sphinx  # noqa: F401  (ImportError: not installed)
    import autoapi  # noqa: F401
    from sphinx.cmd.build import build_main

    ref = os.environ.get("GITHUB_SHA") or _git(root, "rev-parse", "HEAD") or "main"
    with tempfile.TemporaryDirectory(prefix="apidocs-") as tmp:
        work = Path(tmp)
        modules = stage(root, rows, work / "stage")
        src = work / "src"
        src.mkdir()
        (src / "index.rst").write_text(ROOT_PAGE, encoding="utf-8")
        sources = work / "sources.json"
        sources.write_text(json.dumps({"root": str(root), "repo": REPO, "ref": ref, "modules": modules}), encoding="utf-8")
        # A new folder each build: the pages the current manifest names stay whole until the swap below.
        out.mkdir(parents=True, exist_ok=True)
        pages_dir = f"pages-{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%f')}"
        json_dir = out / pages_dir
        log = out / "build.log"
        env = {"APIDOCS_STAGE_DIRS": os.pathsep.join(str(work / "stage" / p) for _, p in SOURCES if (work / "stage" / p).is_dir()),
               "APIDOCS_SOURCES": str(sources)}
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            rc = build_main(["-b", "json", "-q", "-E", "-j", "auto", "-c", str(HERE), "-d", str(work / "doctrees"),
                             "-w", str(log), str(src), str(json_dir)])
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        if rc != 0:
            shutil.rmtree(json_dir, ignore_errors=True)  # half a build is never named by a manifest; it goes
            raise RuntimeError(f"sphinx-build exited {rc}; see {log}")
        # Sphinx's own state, which a full rebuild (-E) never reads again: only the pages are kept.
        for leftover in ("environment.pickle", "_sources", "_static", ".buildinfo", "last_build"):
            target = json_dir / leftover
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
        warnings = sum(1 for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if "WARNING" in line)
        import sphinx as sx
        import autoapi as aa
        manifest = {
            "schema": SCHEMA, "built_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "commit": ref, "source_hash": digest, "sphinx": sx.__version__, "autoapi": aa.__version__,
            "warnings": warnings, "repo": REPO, "pages_dir": pages_dir, "modules": modules,
            "pages": pages(json_dir, modules),
        }
    # The swap: a reader sees the old manifest and its pages, or the new one and its pages, never a mix.
    staged = out / "manifest.json.tmp"
    staged.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    os.replace(staged, manifest_path)
    for older in [p for p in out.iterdir() if p.is_dir() and p.name != pages_dir and (p.name == "json" or p.name.startswith("pages-"))]:
        shutil.rmtree(older, ignore_errors=True)
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=Path(os.environ.get("HUB_APIDOCS_DIR") or DEFAULT_OUT))
    ap.add_argument("--if-stale", action="store_true", help="do nothing when the sources have not changed")
    ap.add_argument("--json", action="store_true", help="print the manifest without its page rows")
    args = ap.parse_args(argv)
    try:
        m = build(args.out.resolve(), ROOT, args.if_stale)
    except ImportError as exc:
        print(f"apidocs: {exc.name or exc} is not installed — pip install -r tools/apidocs/requirements.txt; "
              "the Docs page shows no Python API reference until it is built", file=sys.stderr)
        return 3
    except RuntimeError as exc:
        print(f"apidocs: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({k: v for k, v in m.items() if k not in ("pages", "modules")}, indent=2))
    else:
        state = "current" if m.get("skipped") else "built"
        print(f"apidocs: {state} — {len(m['pages'])} pages, {len(m['modules'])} modules, {m['warnings']} Sphinx warnings → {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
