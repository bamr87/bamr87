"""
Sphinx configuration for the hub's Python API reference.

Run by tools/apidocs/build.py, never by hand: it stages the sources as
importable packages, writes the root page and points this file at both
through the environment (APIDOCS_STAGE_DIRS, APIDOCS_SOURCES). The JSON
builder's output is what the console's Docs page renders
(tools/console/hub_docs.py), so no HTML theme is configured.

sphinx-autoapi reads the source statically (astroid): nothing is imported,
so documenting a module never runs its import-time code and needs none of
its dependencies. Each documented object links to its lines on GitHub
(sphinx.ext.linkcode), found with `ast` in the real file.
"""
from __future__ import annotations

import ast
import json
import os
from functools import lru_cache
from pathlib import Path

project = "bamr87 hub"
author = "bamr87"
root_doc = "index"
exclude_patterns: list[str] = []
html_copy_source = False  # the console links each object to GitHub instead

extensions = ["autoapi.extension", "sphinx.ext.napoleon", "sphinx.ext.linkcode"]

autoapi_dirs = [d for d in os.environ.get("APIDOCS_STAGE_DIRS", "").split(os.pathsep) if d]
autoapi_root = "autoapi"
# The public surface: what a caller of a module may use. Private helpers,
# dunder methods and names a module only re-exports stay out.
autoapi_options = ["members", "undoc-members", "show-inheritance", "show-module-summary"]
autoapi_member_order = "bysource"
autoapi_python_class_content = "both"
autoapi_add_toctree_entry = True
autoapi_keep_files = False

# The hub's docstrings are prose, not reStructuredText: a stray `*` or a
# Markdown list is a warning in the build log, never a failure.
suppress_warnings = ["autoapi.python_import_resolution", "ref.python", "docutils"]

_SOURCES: dict = {}
if os.environ.get("APIDOCS_SOURCES"):
    _SOURCES = json.loads(Path(os.environ["APIDOCS_SOURCES"]).read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def _tree(path: str) -> ast.Module | None:
    try:
        return ast.parse((Path(_SOURCES["root"]) / path).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, KeyError, ValueError):
        return None


def _span(path: str, fullname: str) -> tuple[int, int] | None:
    """The lines of `fullname` (Class.method, function, CONSTANT) in the file, decorators included."""
    tree = _tree(path)
    if tree is None:
        return None
    body = tree.body
    node: ast.AST | None = None
    for part in fullname.split("."):
        node = None
        for child in body:
            if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == part:
                node = child
            elif isinstance(child, (ast.Assign, ast.AnnAssign)):
                targets = child.targets if isinstance(child, ast.Assign) else [child.target]
                if any(isinstance(t, ast.Name) and t.id == part for t in targets):
                    node = child
            if node is not None:
                break
        if node is None:
            return None
        body = getattr(node, "body", [])
    start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
    return start, getattr(node, "end_lineno", None) or start


def linkcode_resolve(domain: str, info: dict) -> str | None:
    """An object's lines on GitHub, at the commit the reference was built from."""
    if domain != "py" or not _SOURCES:
        return None
    path = _SOURCES.get("modules", {}).get(info.get("module") or "")
    if not path or not path.endswith(".py"):
        return None
    base = f"https://github.com/{_SOURCES['repo']}/blob/{_SOURCES['ref']}/{path}"
    span = _span(path, info.get("fullname") or "")
    if not span:
        return base
    return f"{base}#L{span[0]}" if span[0] == span[1] else f"{base}#L{span[0]}-L{span[1]}"
