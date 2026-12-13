#!/usr/bin/env python3
"""
hub_docs — the hub's documentation, as the console's Docs page reads it.

The set is the one docs/README.md indexes (tools/docs_index.py): the root
documents of record (AGENTS.md, CONTRIBUTING.md, CHANGELOG.md, SCHEMA.md,
PRD.md, CATALOG.md, …) and every Markdown file under docs/. Unlike that index,
which lists a folder with its own README as one row, every file is here, so
each one is a page. A document's title and summary come from the document
itself, through docs_index.describe, so the page and the index never disagree.

One module, two consumers, like site_docs.py: app.py serves these documents
live (`add_routes`: /api/docs, /api/docs/<address>, /doc-assets/<path>) and
snapshot.py writes the same ones as static JSON for GitHub Pages, with the
images copied beside them.

What is never published (constitution § 14.2): a document whose front matter
says `site: exclude`, and any file a glob in the root `.siteignore` matches
(one glob or path prefix per line, `#` comments). Both hold for the images too.

A document's address is its repository path without `.md` (docs/HARNESS-OPS,
AGENTS): the page is /documentation/<address>, the document
/api/docs/<address>. Only an address in the catalogue is served, so a request
can never name a file outside it. The text is the committed file as it stands
in the checkout; the snapshot adds nothing to it.

Pure functions on the stdlib plus the vendored docs_index; FastAPI is imported
inside add_routes only, so snapshot.py renders everything without it.
"""
from __future__ import annotations

import fnmatch
import functools
import os
import re
from pathlib import Path

from site_docs import REPO_ROOT  # also puts tools/ on sys.path, where docs_index lives

import docs_index  # noqa: E402  (tools/docs_index.py, vendored byte-identical across the fleet)

SCHEMA = "hub-docs/v1"
#: The folders whose every Markdown file is a document, beside the root documents of record.
ROOTS = ("docs",)
#: The files under ROOTS an <img> in a document may show: copied into the public build, served by a console.
IMAGE_EXT = frozenset({".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"})
#: The repository the documents' "edit" links and every non-document link point at.
HUB = "bamr87/bamr87"
ROOT_TITLE = "Repository root"

ADDRESS_RX = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/-]{0,200}$")
_LINK_RX = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_FRONT_RX = re.compile(r"\A---[ \t]*\n.*?\n(?:---|\.\.\.)[ \t]*(?:\n|\Z)", re.S)


def address(path: str) -> str:
    """docs/HARNESS-OPS.md → docs/HARNESS-OPS: the document's address in the page and the API."""
    return path[:-3] if path.lower().endswith(".md") else path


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
    if not path.lower().endswith(".md"):
        return False
    if "/" not in path:
        return path not in docs_index.ROOT_SKIP  # README.md is the GitHub profile, CLAUDE.md an import
    return any(path.startswith(r + "/") for r in ROOTS)


@functools.lru_cache(maxsize=1024)
def _describe(full: str, at_root: bool, _mtime_ns: int, _size: int) -> dict | None:
    """Title, summary and length of one file, cached on its mtime and size (a console reads the set often)."""
    try:
        text = Path(full).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if docs_index.is_site_page(text):
        return None  # a Jekyll page at the root is the site's, not a document of record
    if str(docs_index.split_front_matter(text)[0].get("site", "")).strip().lower() == "exclude":
        return None  # an internal document (constitution § 14.2): never published
    title, summary, source, _h1 = docs_index.describe(text)
    name = os.path.basename(full)
    if source in ("fallback", "none") and at_root and name in docs_index.WELL_KNOWN:
        summary = docs_index.WELL_KNOWN[name]
    return {"title": _plain(title) or name, "summary": _plain(summary), "words": len(_body(text).split())}


def _body(text: str) -> str:
    """The document without its front matter: what the page renders."""
    return _FRONT_RX.sub("", text, count=1).lstrip("\n")


def _sort_key(path: str) -> tuple:
    name = path.rsplit("/", 1)[-1]
    if "/" not in path:  # the root documents in the order the index gives them
        order = docs_index.ROOT_ORDER
        return (order.index(name) if name in order else len(order), name.lower())
    # A folder's README first, its SCHEMA last, the rest by name.
    return ({"README.md": 0, "index.md": 0, "SCHEMA.md": 2}.get(name, 1), name.lower())


def catalogue(root: Path = REPO_ROOT) -> list[dict]:
    """Every document, in index order: {path, address, dir, title, summary, words}."""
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
        meta = _describe(str(full), "/" not in path, st.st_mtime_ns, st.st_size)
        if meta is None:
            continue
        folder = path.rsplit("/", 1)[0] + "/" if "/" in path else ""
        out.append({"path": path, "address": address(path), "dir": folder} | meta)
    # Folders in tree order (a folder, then the folders inside it), the root documents first.
    return sorted(out, key=lambda d: (d["dir"].lower(), _sort_key(d["path"])))


def index_doc(root: Path = REPO_ROOT) -> dict:
    """The Docs page's index: the documents grouped by folder, each folder titled by its README."""
    docs = catalogue(root)
    groups: dict[str, dict] = {}
    for d in docs:
        g = groups.setdefault(d["dir"], {"dir": d["dir"], "title": d["dir"] or ROOT_TITLE, "summary": "", "readme": None, "docs": []})
        if d["dir"] and d["path"].rsplit("/", 1)[-1] in ("README.md", "index.md"):
            g.update(title=d["title"], summary=d["summary"], readme=d["address"])
        g["docs"].append({k: d[k] for k in ("address", "path", "title", "summary", "words")})
    images = assets(root)
    sizes = {p: list(wh) for p in images if (wh := image_size(root / p))}
    return {"schema": SCHEMA, "repo": HUB, "roots": list(ROOTS), "count": len(docs), "groups": list(groups.values()),
            "images": images, "image_sizes": sizes}


def _entry(addr: str, root: Path) -> dict:
    if not ADDRESS_RX.match(addr or "") or ".." in addr.split("/"):
        raise ValueError("invalid document address")
    addr = address(addr)
    hit = next((d for d in catalogue(root) if d["address"] == addr), None)
    if hit is None:
        raise KeyError(addr)
    return hit


def document(addr: str, root: Path = REPO_ROOT) -> dict:
    """One document with its Markdown. ValueError for an address that cannot be one; KeyError for one not in the set."""
    hit = _entry(addr, root)
    text = (root / hit["path"]).read_text(encoding="utf-8", errors="replace")
    return {"schema": SCHEMA, "repo": HUB} | hit | {"markdown": _body(text)}


def assets(root: Path = REPO_ROOT) -> list[str]:
    """The image files under ROOTS, by repository path: what a document's <img> may load."""
    return [p for p in _files(root)
            if any(p.startswith(r + "/") for r in ROOTS) and os.path.splitext(p)[1].lower() in IMAGE_EXT]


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


def asset_file(path: str, root: Path = REPO_ROOT) -> Path | None:
    """The file for /doc-assets/<path>, or None when the path is not one of `assets()`."""
    if not ADDRESS_RX.match(path or "") or ".." in path.split("/") or path not in set(assets(root)):
        return None
    full = (root / path).resolve()
    return full if full.is_file() and root.resolve() in full.parents else None


def add_routes(app, require_token) -> None:
    """GET /api/docs, /api/docs/<address> (behind the token) and /doc-assets/<path> (an <img> carries no
    token, and the files are the repository's public ones, like /diagrams/). Called by app.py before the page's
    catch-all route; here and not in app.py because app.py is held to its size (docs/ARCHITECTURE.md)."""
    from fastapi import Depends, HTTPException
    from fastapi.responses import FileResponse

    guarded = [Depends(require_token)]

    @app.get("/api/docs", dependencies=guarded)
    def docs_index_route() -> dict:
        """Every hub document, grouped by folder: the Docs page's index."""
        return index_doc()

    @app.get("/api/docs/{addr:path}", dependencies=guarded)
    def docs_document(addr: str) -> dict:
        """One hub document by its address (its path without .md), with its Markdown."""
        try:
            return document(addr)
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
