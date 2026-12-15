#!/usr/bin/env python3
"""
api_reference — the generated half of the Docs page: the hub's Python API
reference and the console's HTTP API reference, as documents hub_docs.py lists
beside the written ones (UPS-DOC-05: reference derived from source is
generated, never written; docs/DOCS-SYSTEM.md gives each kind its generator).

  Python  Sphinx builds it (tools/apidocs/build.py: sphinx-autoapi reads the
          hub's source, the JSON builder writes one page per module) into
          HUB_APIDOCS_DIR (default .fleet/apidocs/). Each page is served at
          api/python/<module path> (tools.fleetcore.apps is
          api/python/tools/fleetcore/apps) as HTML, its links between pages
          rewritten here to the Docs page's own routes. Absent until built: the
          index says so and how.
  HTTP    The console's OpenAPI document (FastAPI's, from its routes and their
          docstrings), one Markdown document per route family
          (api/http/docs is every /api/docs… route) and an overview at
          api/http. A running console passes its live document; the public
          build reads it from a fresh interpreter (openapi_spec), so it is the
          same app either way.

Stdlib only; nothing here imports FastAPI or Sphinx.
"""
from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path
from urllib.parse import urljoin, urlsplit

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
PAGE = "/documentation"
PY = "api/python"
HTTP = "api/http"
SECTION = "API reference"
HUB = "bamr87/bamr87"
_HREF = re.compile(r'href="([^"]*)"')
_FAMILY = re.compile(r"^/api/([^/{]+)")


def apidocs_dir() -> Path:
    return Path(os.environ.get("HUB_APIDOCS_DIR") or REPO_ROOT / ".fleet" / "apidocs")


# --------------------------------------------------------------------------- #
# Python: the Sphinx build
# --------------------------------------------------------------------------- #
def python_address(docname: str) -> str:
    """A Sphinx page → its address: index → api/python, autoapi/index → api/python/packages,
    autoapi/tools/fleetcore/apps/index → api/python/tools/fleetcore/apps."""
    if docname == "index":
        return PY
    if docname == "autoapi/index":
        return f"{PY}/packages"
    name = docname[len("autoapi/"):] if docname.startswith("autoapi/") else docname
    return f"{PY}/{name[:-len('/index')] if name.endswith('/index') else name}"


def _target_uri(docname: str) -> str:
    """The URI the JSON builder links a page by (sphinxcontrib.serializinghtml get_target_uri)."""
    if docname == "index":
        return ""
    return docname[:-len("index")] if docname.endswith("/index") else docname + "/"


@lru_cache(maxsize=4)
def _manifest(path: str, _mtime_ns: int) -> dict | None:
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if doc.get("schema") == "apidocs/v1" else None


def manifest(apidir: Path | None = None) -> dict | None:
    path = (apidir or apidocs_dir()) / "manifest.json"
    try:
        return _manifest(str(path), path.stat().st_mtime_ns)
    except OSError:
        return None


def python_pages(apidir: Path | None = None) -> list[dict]:
    """Catalogue rows for every page of the build, or none when it has not been built."""
    m = manifest(apidir)
    if not m:
        return []
    rows = []
    for p in m.get("pages") or []:
        addr = python_address(p["docname"])
        source = p.get("source") or ("tools/apidocs/README.md" if p["kind"] in ("index", "page") else "")
        title = {"index": "Python API reference", "page": "Every package"}.get(p["kind"], p["title"])
        rows.append({"path": source, "address": addr, "dir": addr.rsplit("/", 1)[0] + "/", "title": title,
                     "summary": p.get("summary") or "", "words": int(p.get("words") or 0), "format": "html",
                     "section": SECTION, "_docname": p["docname"]})
    return rows


def python_status(apidir: Path | None = None) -> dict:
    """What the index says about the Python reference: built when, from which commit, with what."""
    m = manifest(apidir)
    if not m:
        return {"present": False, "hint": "The Python API reference is built by Sphinx: pip install -r "
                "tools/apidocs/requirements.txt, then python3 tools/apidocs/build.py."}
    return {"present": True, "built_at": m.get("built_at"), "commit": m.get("commit"), "sphinx": m.get("sphinx"),
            "autoapi": m.get("autoapi"), "modules": len(m.get("modules") or {}), "pages": len(m.get("pages") or []),
            "warnings": m.get("warnings", 0)}


def python_html(docname: str, apidir: Path | None = None) -> str:
    """One page's body, its links to other pages of the build rewritten to the Docs page's routes. KeyError (a 404)
    when the page is not on disk: a rebuild swapped the manifest between the index and this read."""
    apidir = apidir or apidocs_dir()
    m = manifest(apidir) or {}
    try:
        data = json.loads((apidir / m.get("pages_dir", "json") / f"{docname}.fjson").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise KeyError(docname) from None
    by_uri = {_target_uri(p["docname"]): python_address(p["docname"]) for p in m.get("pages") or []}
    return rewrite_links(data.get("body") or "", docname, by_uri)


def rewrite_links(body: str, docname: str, by_uri: dict[str, str]) -> str:
    """Relative hrefs → /documentation/<address>#anchor; a page the build does not list (the general index,
    the module index) → the reference's front page; anchors and absolute URLs are left as they are."""
    base = "https://apidocs.invalid/" + _target_uri(docname)

    def fix(m: re.Match) -> str:
        href = html.unescape(m.group(1))
        if not href or href.startswith("#") or re.match(r"^[a-z][a-z0-9+.-]*:", href, re.I) or href.startswith("//"):
            return m.group(0)
        parts = urlsplit(urljoin(base, href))
        addr = by_uri.get(parts.path.lstrip("/"), PY)
        return f'href="{PAGE}/{addr}{"#" + parts.fragment if parts.fragment else ""}"'

    return _HREF.sub(fix, body)


# --------------------------------------------------------------------------- #
# HTTP: the console's OpenAPI document
# --------------------------------------------------------------------------- #
_SPEC_CODE = "import json, sys, app; sys.stdout.write(json.dumps(app.app.openapi()))"


def openapi_spec(timeout: int = 120) -> dict | None:
    """The console's OpenAPI document, read from a fresh interpreter that imports app.py the way a test does
    (its job directory and page audit in a scratch directory), so a build never touches a running console's
    state. None when FastAPI is not installed or the import fails."""
    with tempfile.TemporaryDirectory(prefix="openapi-") as tmp:
        env = os.environ | {"DASH_CONSOLE_JOBS": tmp, "DASH_CONSOLE_PAGE_AUDIT": str(Path(tmp) / "audit.jsonl"),
                            "CONSOLE_AUTO_HEALTH": "0", "PYTHONWARNINGS": "ignore"}
        try:
            done = subprocess.run([sys.executable, "-c", _SPEC_CODE], cwd=HERE, env=env, capture_output=True,
                                  text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"api_reference: the console's OpenAPI document could not be read ({exc}); no HTTP reference",
                  file=sys.stderr)
            return None
        if done.returncode != 0:
            # Said, never swallowed: a build that drops the HTTP reference names why (usually FastAPI not installed).
            last = (done.stderr.strip().splitlines() or ["no output"])[-1][:300]
            print(f"api_reference: importing the console for its OpenAPI document failed: {last}; no HTTP reference",
                  file=sys.stderr)
            return None
        try:
            spec = json.loads(done.stdout)
        except ValueError:
            return None
    return spec if isinstance(spec, dict) and spec.get("paths") else None


def _family(path: str) -> str:
    m = _FAMILY.match(path)
    return m.group(1) if m else "site"


def _ref_name(schema: dict) -> str:
    ref = schema.get("$ref") or ""
    return ref.rsplit("/", 1)[-1] if ref else ""


def _type(schema: dict | None) -> str:
    schema = schema or {}
    if _ref_name(schema):
        return f"`{_ref_name(schema)}`"
    if "anyOf" in schema:
        return " or ".join(_type(s) for s in schema["anyOf"])
    if schema.get("type") == "array":
        return f"array of {_type(schema.get('items'))}"
    kind = schema.get("type") or "any"
    return f"{kind} (one of {', '.join(map(str, schema['enum']))})" if schema.get("enum") else kind


def _cell(text: object) -> str:
    return re.sub(r"\s+", " ", str(text or "")).replace("|", "\\|").strip()


def _operation(method: str, path: str, op: dict, schemas: set[str]) -> list[str]:
    lines = [f"## {method.upper()} {path}", ""]
    summary, description = (op.get("summary") or "").strip(), (op.get("description") or "").strip()
    if description:
        lines += [re.sub(r"\n(?!\n)", " ", description), ""]
    elif summary:
        lines += [summary + ".", ""]
    # The bearer token every /api route reads is said once, on the overview, not on every operation.
    params = [p for p in op.get("parameters") or [] if not (p.get("in") == "header" and str(p.get("name")).lower() == "authorization")]
    if params:
        lines += ["| Parameter | In | Type | Required | Description |", "| --- | --- | --- | --- | --- |"]
        for p in params:
            s = p.get("schema") or {}
            schemas.add(_ref_name(s))
            default = f" Default `{s['default']}`." if "default" in s and s["default"] not in (None, "") else ""
            lines.append(f"| `{p.get('name')}` | {p.get('in')} | {_cell(_type(s))} | {'yes' if p.get('required') else 'no'} | "
                         f"{_cell(p.get('description') or s.get('description') or '')}{default} |")
        lines.append("")
    body = (op.get("requestBody") or {}).get("content") or {}
    for media, spec in body.items():
        schemas.add(_ref_name(spec.get("schema") or {}))
        lines += [f"**Request body** (`{media}`): {_type(spec.get('schema'))}.", ""]
    responses = op.get("responses") or {}
    if responses:
        lines.append("**Responses:** " + "; ".join(
            f"`{code}` {_cell(r.get('description'))}" for code, r in sorted(responses.items())) + ".")
        lines.append("")
    return lines


def _schema_tables(spec: dict, names: set[str]) -> list[str]:
    comps = (spec.get("components") or {}).get("schemas") or {}
    out: list[str] = []
    for name in sorted(n for n in names if n and n in comps and not n.startswith(("HTTPValidationError", "ValidationError"))):
        s = comps[name]
        out += [f"### `{name}`", ""]
        if s.get("description"):
            out += [_cell(s["description"]), ""]
        props = s.get("properties") or {}
        if props:
            required = set(s.get("required") or [])
            out += ["| Field | Type | Required | Description |", "| --- | --- | --- | --- |"]
            out += [f"| `{k}` | {_cell(_type(v))} | {'yes' if k in required else 'no'} | {_cell(v.get('description') or '')} |"
                    for k, v in props.items()]
            out.append("")
    return out


GENERATED = "<!-- GENERATED from the console's OpenAPI document by tools/console/api_reference.py (http_pages) — not a file in the repository. -->"


def http_pages(spec: dict | None) -> list[dict]:
    """Catalogue rows with their Markdown: an overview at api/http, then one document per route family."""
    if not spec or not spec.get("paths"):
        return []
    families: dict[str, list[tuple[str, str, dict]]] = {}
    for path, item in spec["paths"].items():
        for method, op in item.items():
            if method in ("get", "post", "put", "patch", "delete") and isinstance(op, dict):
                families.setdefault(_family(path), []).append((method, path, op))
    rows = []
    overview = [GENERATED, "", "# HTTP API reference", "",
                f"> Every route the Harness Console serves, generated from its OpenAPI document ({spec.get('info', {}).get('title', 'the console')} {spec.get('info', {}).get('version', '')}): one page per route family, each operation with its parameters, body and responses.",
                "", "A running console answers on `http://127.0.0.1:4001` by default. Every `/api` route is behind the console's bearer token when one is set (`DASH_CONSOLE_TOKEN`), and only the Host names the console allows are served. A console also serves this document live as Swagger UI at `/docs` and as JSON at `/openapi.json`. The public build answers the GET documents from its snapshot instead ([docs/CONSOLE-PAGES.md](../../docs/CONSOLE-PAGES.md)).",
                "", "| Family | Operations | Paths |", "| --- | --- | --- |"]
    for fam in sorted(families):
        ops = families[fam]
        overview.append(f"| [`{fam}`]({PAGE}/{HTTP}/{fam}) | {len(ops)} | {_cell(', '.join(sorted({p for _, p, _ in ops}))[:300])} |")
    text = "\n".join(overview) + "\n"
    rows.append({"path": "tools/console/app.py", "address": HTTP, "dir": "api/", "title": "HTTP API reference",
                 "summary": f"Every route the Harness Console serves, from its OpenAPI document: {sum(map(len, families.values()))} operations in {len(families)} families.",
                 "words": len(text.split()), "format": "markdown", "section": SECTION, "_markdown": text})
    for fam, ops in sorted(families.items()):
        schemas: set[str] = set()
        lines = [GENERATED, "", f"# `/api/{fam}`" if fam != "site" else "# The page and its files", "",
                 f"> {len(ops)} operation{'s' if len(ops) != 1 else ''} of the console's HTTP API: {_cell(', '.join(f'{m.upper()} {p}' for m, p, _ in ops))[:200]}.", ""]
        for method, path, op in sorted(ops, key=lambda o: (o[1], o[0])):
            lines += _operation(method, path, op, schemas)
        tables = _schema_tables(spec, schemas)
        if tables:
            lines += ["## Schemas", ""] + tables
        text = "\n".join(lines).rstrip() + "\n"
        listed = ", ".join(f"{m.upper()} {p}" for m, p, _ in sorted(ops, key=lambda o: (o[1], o[0])))
        rows.append({"path": "tools/console/app.py", "address": f"{HTTP}/{fam}", "dir": f"{HTTP}/",
                     "title": f"/api/{fam}" if fam != "site" else "The page and its files",
                     "summary": (listed if len(listed) <= 200 else listed[:197].rsplit(",", 1)[0] + ", …"),
                     "words": len(text.split()), "format": "markdown", "section": SECTION, "_markdown": text})
    return rows
