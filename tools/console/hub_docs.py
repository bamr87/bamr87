#!/usr/bin/env python3
"""
hub_docs — the hub's documentation, as the console's Docs page reads it.

Every piece of technical documentation the hub owns, in one catalogue:

  written    every Markdown document of the hub's own tree: the root
             documents of record (AGENTS.md, CONTRIBUTING.md, CHANGELOG.md,
             SCHEMA.md, PRD.md, CATALOG.md, …), docs/, and the READMEs,
             SCHEMAs and guides beside the code (tools/, infra/, compose/,
             schemas/, _data/, .vscode/), the kits (templates/), the workflows
             and their agents (.github/), the AI layer (.claude/, .agents/) and
             verification (test/). Not the submodules (each is its own repo),
             the daily reports (_reports/), the site's own pages (pages/: the
             profile) or a kit's template stubs (*.template.md).
  generated  the API reference (api_reference.py): the hub's Python API, built
             by Sphinx from the source (tools/apidocs/), and the console's HTTP
             API, from its OpenAPI document.

A written document's title and summary come from the document itself, through
docs_index.describe, so the page and docs/README.md never disagree. Each
document belongs to one section (SECTIONS), by the folder it lives in, so the
index can show one kind of documentation at a time.

One module, two consumers, like site_docs.py: app.py serves these documents
live (`add_routes`: /api/docs, /api/docs/<address>, /doc-assets/<path>) and
snapshot.py writes the same ones as static JSON for GitHub Pages, with the
images the documents show copied beside them.

What is never published (constitution § 14.2): a document whose front matter
says `site: exclude`, and any file a glob in the root `.siteignore` matches
(one glob or path prefix per line, `#` comments). Both hold for the images too.

A written document's address is its repository path without `.md`
(docs/HARNESS-OPS, AGENTS), a folder or file name that starts with a dot
spelled with an underscore instead (.github/agents/x.md is _github/agents/x:
the Pages upload drops hidden folders); a generated one's is under api/ (api/python/…,
api/http/…), a folder the repository does not have. The page is
/documentation/<address>, the document /api/docs/<address>. Only an address in
the catalogue is served, so a request can never name a file outside it. A
written document's text is the committed file as it stands in the checkout.

Pure functions on the stdlib plus the vendored docs_index; FastAPI is imported
inside add_routes only, so snapshot.py renders everything without it.
"""
from __future__ import annotations

import fnmatch
import functools
import json
import os
import posixpath
import re
from pathlib import Path

from site_docs import REPO_ROOT  # also puts tools/ on sys.path, where docs_index lives

import api_reference  # noqa: E402
import docs_index  # noqa: E402  (tools/docs_index.py, vendored byte-identical across the fleet)

SCHEMA = "hub-docs/v1"
#: The kinds of documentation, in the order the index shows them.
SECTIONS = ("Guides & records", api_reference.SECTION, "Tools & code", "Kits", "Workflows & automation", "AI layer", "Verification")
#: The top folders whose Markdown files are documents, and the section each belongs to. The root documents of
#: record are the first section's too.
ROOTS = {
    "docs": "Guides & records",
    "tools": "Tools & code", "infra": "Tools & code", "compose": "Tools & code", "schemas": "Tools & code",
    "_data": "Tools & code", ".vscode": "Tools & code",
    "templates": "Kits",
    ".github": "Workflows & automation",
    ".claude": "AI layer", ".agents": "AI layer",
    "test": "Verification",
}
#: Markdown files that are stubs a kit or GitHub fills in, not documents.
SKIP = re.compile(r"(^|/)[^/]+\.template\.md$|^\.github/ISSUE_TEMPLATE/|^\.github/pull_request_template\.md$")
#: The image files a document may show: copied into the public build, served by a console.
IMAGE_EXT = frozenset({".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"})
#: The repository the documents' "edit" links and every non-document link point at.
HUB = "bamr87/bamr87"
GROUP_TITLES = {"": "Repository root", "api/": "API reference"}

ADDRESS_RX = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/-]{0,200}$")
_LINK_RX = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_IMG_RX = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)|<img\b[^>]*\bsrc=[\"']([^\"']+)[\"']", re.I)
_FRONT_RX = re.compile(r"\A---[ \t]*\n.*?\n(?:---|\.\.\.)[ \t]*(?:\n|\Z)", re.S)


def address(path: str) -> str:
    """docs/HARNESS-OPS.md → docs/HARNESS-OPS, .github/agents/x.md → _github/agents/x: the document's address in
    the page and the API (web/src/lib/docLinks.ts docAddress is the same rule)."""
    path = path[:-3] if path.lower().endswith(".md") else path
    return "/".join("_" + seg[1:] if seg.startswith(".") and seg not in (".", "..") else seg for seg in path.split("/"))


def section_of(path: str) -> str:
    return ROOTS.get(path.split("/", 1)[0], SECTIONS[0]) if "/" in path else SECTIONS[0]


def _plain(text: str) -> str:
    """A summary or title as plain text: links and images to their words, no emphasis or code marks."""
    text = _LINK_RX.sub(lambda m: m.group(1), text.replace("\\|", "|"))
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    return re.sub(r"\s+", " ", text.replace("`", "")).strip()


def _siteignore(root: Path) -> list[str]:
    try:
        lines = (root / ".siteignore").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]


def _ignored(path: str, globs: list[str]) -> bool:
    return any(fnmatch.fnmatch(path, g) or path.startswith(g.rstrip("*").rstrip("/") + "/") for g in globs)


def _files(root: Path) -> list[str]:
    """Tracked and new (not ignored) files, as docs_index lists them (a fresh document shows before its commit),
    less what the root `.siteignore` keeps off the site (constitution § 14.2)."""
    globs = _siteignore(root)
    return [p for p in docs_index.list_files(str(root)) if not _ignored(p, globs)]


def _is_doc(path: str) -> bool:
    if not path.lower().endswith(".md") or SKIP.search(path):
        return False
    if "/" not in path:
        return path not in docs_index.ROOT_SKIP  # README.md is the GitHub profile, CLAUDE.md an import
    return path.split("/", 1)[0] in ROOTS


@functools.lru_cache(maxsize=2048)
def _describe(full: str, rel: str, _mtime_ns: int, _size: int) -> dict | None:
    """Title, summary, length and the images of one file, cached on its mtime and size (a console reads the set often)."""
    try:
        text = Path(full).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if docs_index.is_site_page(text):
        return None  # a Jekyll page at the root is the site's, not a document of record
    front = docs_index.split_front_matter(text)[0]
    if str(front.get("site", "")).strip().lower() == "exclude":
        return None  # an internal document (constitution § 14.2): never published
    title, summary, source, _h1 = docs_index.describe(text)
    name = rel.rsplit("/", 1)[-1]
    if source in ("fallback", "none") and "/" not in rel and name in docs_index.WELL_KNOWN:
        summary = docs_index.WELL_KNOWN[name]
    # A file with no H1 (a skill, an agent, a command) is named by its front matter, else by where it is.
    fallback = str(front.get("name") or "") or (f"{rel.rsplit('/', 2)[-2]}/{name}" if "/" in rel else name)
    body = _body(text)
    images = tuple(a or b for a, b in _IMG_RX.findall(body))
    return {"title": _plain(title) or fallback, "summary": _plain(summary), "words": len(body.split()), "_images": images}


def _body(text: str) -> str:
    """The document without its front matter: what the page renders."""
    return _FRONT_RX.sub("", text, count=1).lstrip("\n")


def _sort_key(row: dict) -> tuple:
    if row.get("format") == "markdown" and row.get("_markdown") is None:
        path = row["path"]
        name = path.rsplit("/", 1)[-1]
        if "/" not in path:  # the root documents in the order the index gives them
            order = docs_index.ROOT_ORDER
            return (order.index(name) if name in order else len(order), name.lower())
        # A folder's README first, its SCHEMA last, the rest by name.
        return ({"README.md": 0, "index.md": 0, "SCHEMA.md": 2}.get(name, 1), name.lower())
    return (1, row["address"].lower())  # a generated page, by its name


def _written(root: Path) -> list[dict]:
    out = []
    for path in _files(root):
        # A name an address cannot carry (a space, a #) is left out rather than listed and then refused.
        if not _is_doc(path) or not ADDRESS_RX.match(address(path)):
            continue
        full = root / path
        try:
            st = full.stat()
        except OSError:
            continue
        meta = _describe(str(full), path, st.st_mtime_ns, st.st_size)
        if meta is None:
            continue
        folder = path.rsplit("/", 1)[0] + "/" if "/" in path else ""
        out.append({"path": path, "address": address(path), "dir": folder, "format": "markdown",
                    "section": section_of(path)} | meta)
    return out


def catalogue(root: Path = REPO_ROOT, spec: dict | None = None, apidir: Path | None = None) -> list[dict]:
    """Every document, in index order: {path, address, dir, title, summary, words, format, section}, plus the
    private fields (`_…`) the document needs. `spec` is the console's OpenAPI document, `apidir` the Sphinx build."""
    rows, seen = [], set()
    globs = _siteignore(root)
    for row in _written(root) + api_reference.python_pages(apidir) + api_reference.http_pages(spec):
        # A Python page whose source the root .siteignore matches is left out too, whatever the build holds.
        if row["format"] == "html" and row["path"] and _ignored(row["path"], globs):
            continue
        if row["address"] not in seen:  # two files one address could name: the first keeps it
            seen.add(row["address"])
            rows.append(row)
    order = {s: i for i, s in enumerate(SECTIONS)}
    return sorted(rows, key=lambda d: (order.get(d["section"], len(order)), d["dir"].lower(), _sort_key(d)))


def index_doc(root: Path = REPO_ROOT, spec: dict | None = None, apidir: Path | None = None) -> dict:
    """The Docs page's index: the documents grouped by folder, each folder titled by its overview (its README, or
    the generated page named like the folder), the sections, and the state of the generated reference."""
    docs = catalogue(root, spec, apidir)
    by_address = {d["address"]: d for d in docs}
    groups: dict[str, dict] = {}
    for d in docs:
        g = groups.get(d["dir"])
        if g is None:
            g = groups[d["dir"]] = {"dir": d["dir"], "section": d["section"], "title": GROUP_TITLES.get(d["dir"], d["dir"]),
                                    "summary": "", "readme": None, "docs": []}
            overview = by_address.get(d["dir"].rstrip("/")) if d["dir"] else None
            if overview is not None:
                g.update(title=overview["title"], summary=overview["summary"], readme=overview["address"])
        if d["dir"] and d["format"] == "markdown" and d["path"].rsplit("/", 1)[-1] in ("README.md", "index.md") \
                and d["path"].startswith(d["dir"]):
            g.update(title=d["title"], summary=d["summary"], readme=d["address"])
        g["docs"].append({k: d[k] for k in ("address", "path", "title", "summary", "words", "format")})
    groups = _collapse(groups)
    counts = {s: 0 for s in SECTIONS}
    for d in docs:
        counts[d["section"]] = counts.get(d["section"], 0) + 1
    images = assets(root, docs)
    sizes = {p: list(wh) for p in images if (wh := image_size(root / p))}
    return {"schema": SCHEMA, "repo": HUB, "roots": ["(root)", *ROOTS], "count": len(docs),
            "sections": [{"name": s, "count": counts[s]} for s in SECTIONS],
            "groups": groups, "images": images, "image_sizes": sizes,
            "reference": {"python": api_reference.python_status(apidir),
                          "http": {"present": bool(spec and spec.get("paths")), "source": "the console's OpenAPI document"}}}


def _parent(folder: str) -> str:
    return folder.rstrip("/").rsplit("/", 1)[0] + "/" if "/" in folder.rstrip("/") else ""


def _collapse(groups: dict[str, dict]) -> list[dict]:
    """A folder that holds one document (a kit's README, a skill's SKILL.md, an action's README) is listed in
    its parent folder's group instead of as a group of one, deepest folders first. The groups come back in
    section order, then folder order."""
    order = {s: i for i, s in enumerate(SECTIONS)}
    moved = True
    while moved:  # a folder a move created may hold one document in turn
        moved = False
        for folder in sorted(groups, key=lambda f: -f.count("/")):
            g = groups.get(folder)
            if g is None or folder in GROUP_TITLES or len(g["docs"]) != 1:
                continue
            up = _parent(folder)
            parent = groups.get(up)
            if parent is None:
                parent = groups[up] = {"dir": up, "section": g["section"], "title": GROUP_TITLES.get(up, up),
                                       "summary": "", "readme": None, "docs": []}
            if parent["section"] != g["section"]:
                continue
            parent["docs"].append(g["docs"][0])
            parent["docs"].sort(key=lambda d: (d["address"] != parent["readme"], d["address"].lower()))
            del groups[folder]
            moved = True
    return sorted(groups.values(), key=lambda g: (order.get(g["section"], len(order)), g["dir"].lower()))


def _entry(addr: str, root: Path, spec: dict | None, apidir: Path | None) -> dict:
    addr = address(addr or "")
    if not ADDRESS_RX.match(addr) or ".." in addr.split("/"):
        raise ValueError("invalid document address")
    hit = next((d for d in catalogue(root, spec, apidir) if d["address"] == addr), None)
    if hit is None:
        raise KeyError(addr)
    return hit


def document(addr: str, root: Path = REPO_ROOT, spec: dict | None = None, apidir: Path | None = None) -> dict:
    """One document: its Markdown (`format: markdown`) or, for a page Sphinx built, its HTML (`format: html`).
    ValueError for an address that cannot be one; KeyError for one not in the set."""
    return _render(_entry(addr, root, spec, apidir), root, apidir)


def documents(root: Path = REPO_ROOT, spec: dict | None = None, apidir: Path | None = None):
    """Every document, rendered, from one read of the catalogue: what the public build writes."""
    for hit in catalogue(root, spec, apidir):
        yield _render(hit, root, apidir)


def _render(hit: dict, root: Path, apidir: Path | None) -> dict:
    public = {k: v for k, v in hit.items() if not k.startswith("_")}
    if hit["format"] == "html":
        return {"schema": SCHEMA, "repo": HUB} | public | {"html": api_reference.python_html(hit["_docname"], apidir)}
    if hit.get("_markdown") is not None:
        return {"schema": SCHEMA, "repo": HUB} | public | {"markdown": hit["_markdown"]}
    text = (root / hit["path"]).read_text(encoding="utf-8", errors="replace")
    return {"schema": SCHEMA, "repo": HUB} | public | {"markdown": _body(text)}


def assets(root: Path = REPO_ROOT, docs: list[dict] | None = None) -> list[str]:
    """The image files the written documents show, by repository path: what a document's <img> may load.
    Only a file the repository has, with an image's extension, that a catalogued document names."""
    files = set(_files(root))
    found = set()
    for d in docs if docs is not None else _written(root):
        for ref in d.get("_images") or ():
            ref = ref.split("#", 1)[0].split("?", 1)[0]
            if not ref or re.match(r"^[a-z][a-z0-9+.-]*:|^//", ref, re.I):
                continue
            path = posixpath.normpath(ref.lstrip("/") if ref.startswith("/") else posixpath.join(d["dir"], ref))
            if path in files and os.path.splitext(path)[1].lower() in IMAGE_EXT:
                found.add(path)
    if docs is None:
        found |= demo_pictures(root) & files
    return sorted(found)


def demo_pictures(root: Path = REPO_ROOT) -> set[str]:
    """Every picture of the recorded demo (_data/demo.json). The Demo page shows them all; the tour, a document,
    names only those of the story."""
    record = root / "_data" / "demo.json"
    if not record.is_file():
        return set()
    demo = json.loads(record.read_text(encoding="utf-8"))
    return {f"{demo['media']}/{shot['file']}" for proof in demo["proofs"].values() for shot in proof.get("shots") or ()}


def image_size(full: Path) -> tuple[int, int] | None:
    """Width and height from a PNG, GIF or JPEG header, or None. The page sets them on the <img>, so the
    browser keeps the image's room before it loads and a heading a link named stays where it was scrolled to."""
    try:
        with open(full, "rb") as fh:
            head = fh.read(32)
            if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
                return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
            if head[:6] in (b"GIF87a", b"GIF89a"):
                return int.from_bytes(head[6:8], "little"), int.from_bytes(head[8:10], "little")
            if head[:2] != b"\xff\xd8":
                return None
            fh.seek(2)
            while True:  # JPEG: walk the segments to the first start-of-frame
                marker = fh.read(2)
                if len(marker) < 2 or marker[0] != 0xFF:
                    return None
                if 0xC0 <= marker[1] <= 0xCF and marker[1] not in (0xC4, 0xC8, 0xCC):
                    frame = fh.read(7)
                    return int.from_bytes(frame[5:7], "big"), int.from_bytes(frame[3:5], "big")
                length = int.from_bytes(fh.read(2), "big")
                if length < 2:
                    return None
                fh.seek(length - 2, 1)
    except OSError:
        return None


def asset_url_path(path: str) -> str:
    """An image's path under /doc-assets/: its repository path with a leading dot spelled `_`, as a document's
    address is (.github/img/a.png is _github/img/a.png), so a console and the Pages upload serve the same URL."""
    return address(path)


def asset_file(path: str, root: Path = REPO_ROOT) -> Path | None:
    """The file for /doc-assets/<path> (`asset_url_path` of one of `assets()`), or None. The file is built from
    the catalogue's own entry, never from the request: the request only chooses which entry."""
    if not ADDRESS_RX.match(path or "") or ".." in path.split("/"):
        return None
    entry = next((known for known in assets(root) if asset_url_path(known) == path), None)
    if entry is None:
        return None
    base = root.resolve()
    full = (base / entry).resolve()
    return full if full.is_file() and base in full.parents else None


def add_routes(app, require_token) -> None:
    """GET /api/docs, /api/docs/<address> (behind the token) and /doc-assets/<path> (an <img> carries no
    token, and the files are the repository's public ones, like /diagrams/). Called by app.py before the page's
    catch-all route; here and not in app.py because app.py is held to its size (docs/ARCHITECTURE.md). The HTTP
    reference is this app's own OpenAPI document, so it is always the routes the console serves."""
    from fastapi import Depends, HTTPException
    from fastapi.responses import FileResponse

    guarded = [Depends(require_token)]

    @app.get("/api/docs", dependencies=guarded)
    def docs_index_route() -> dict:
        """Every hub document, grouped by folder and section: the Docs page's index."""
        return index_doc(spec=app.openapi())

    @app.get("/api/docs/{addr:path}", dependencies=guarded)
    def docs_document(addr: str) -> dict:
        """One hub document by its address (a written one's path without .md, or api/…), with its Markdown or HTML."""
        try:
            return document(addr, spec=app.openapi())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"no such document: {exc.args[0]}")

    @app.get("/doc-assets/{path:path}", include_in_schema=False)
    def docs_asset(path: str):
        """An image a document shows: only a file of `assets()`, never any other path."""
        hit = asset_file(path)
        if hit is None:
            raise HTTPException(status_code=404, detail="no such image")
        return FileResponse(hit, headers={"Cache-Control": "no-cache"})
