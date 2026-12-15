#!/usr/bin/env python3
"""Code-index analysis for the harness.

Kilo writes this worktree, including checked-out submodules, into Qdrant.
Native Ollama on the Mac embeds the query. This module does not start either
service and does not copy chunks into Elasticsearch — the vector store stays
the source of truth. What it adds is the question the store cannot answer by
itself: which projects share a pattern, and which do not.

`dash index harmonize` is the method. A pattern that scores above
`observability.indexing.analysis.min_score` in one submodule and not another
is a harmonization gap the harness can act on. Coverage is the other half:
a declared submodule with no chunks, or a dot-directory the scanner skips,
is code the harness cannot see.

The dot-directories are the one thing this module does write. Kilo's scanner
globs with `dot: false` and has no setting for it, so `.github` — the control
plane — never reaches Kilo's collection. `dash index supplement` embeds the
tracked files of those trees into a collection of the hub's own, beside
Kilo's, and every search here reads both. It is a dry run until `--apply`,
and it embeds only with the model `ai_models.local` pins (constitution § 30.3).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import yaml

import fleet_observe as fo

REPO_ROOT = fo.REPO_ROOT
_GITMODULES_PATH = re.compile(r"^\s*path\s*=\s*(\S+)\s*$", re.M)
HUB = "_hub"
# The scanner walks with dot:false, so `.github` never enters the collection.
# The control plane lives there. Coverage reports the blind spot every time.
BLIND_SPOTS = (".github",)
# Kilo names the collection after a hash of the workspace ROOT PATH, so the name
# cannot be recomputed here: the same tree is /Users/bamr87/bamr87 on the host
# and /workspace in a container, which hash differently. The store is asked
# instead, and this env var is the operator's override when it guesses wrong.
COLLECTION_ENV = "QDRANT_COLLECTION"
WORKSPACE_PREFIX = "ws-"
# The trees the scanner skips go into a collection of the hub's own, never into
# Kilo's: Kilo clears its collection whenever it rebuilds, and the points would
# go with it. Same model, same distance, so one query vector scores both.
SUPPLEMENT_DEFAULTS = {"collection": "fleet-dotdirs", "paths": list(BLIND_SPOTS), "serve": False,
                       "max_file_bytes": 262144,
                       "chunk_lines": 40, "chunk_overlap": 8, "chunk_chars": 2400, "max_chunks": 20000,
                       "batch": 32, "deadline_s": 600}
_SUPPLEMENT_BOUNDS = (("max_file_bytes", 1024, 4 * 1024 * 1024), ("chunk_lines", 5, 400), ("chunk_overlap", 0, 100),
                      ("chunk_chars", 400, 8000), ("max_chunks", 1, 200000), ("batch", 1, 128),
                      ("deadline_s", 10, 3600))
# A lockfile is thousands of chunks that answer no question.
SKIP_NAMES = frozenset({"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "Gemfile.lock", "uv.lock", "poetry.lock"})
MIN_CHUNK_CHARS = 40
DISTANCE = "Cosine"
_SHA256 = re.compile(r"^sha256:[0-9a-f]{64}$")


def supplement_config(indexing: dict | None = None) -> dict:
    """`observability.indexing.supplement`, clamped: which dot-directories the hub indexes itself, and the caps."""
    if indexing is None:
        indexing = fo.load_contract().get("indexing") or {}
    raw = indexing.get("supplement") or {}
    out = dict(SUPPLEMENT_DEFAULTS)
    name = str(raw.get("collection") or "").strip()
    # Never a `ws-` name: that prefix is how the workspace's own collection is recognised.
    if name and not name.startswith(WORKSPACE_PREFIX):
        out["collection"] = name
    paths = [str(p).strip().strip("/") for p in (raw.get("paths") or []) if str(p).strip()]
    # Only a dot-directory at the root. Anything else is the scanner's, and a tree indexed twice answers twice.
    out["paths"] = ([p for p in paths if p.startswith(".") and "/" not in p and p not in (".", "..", ".git")]
                    or list(BLIND_SPOTS))
    for key, low, high in _SUPPLEMENT_BOUNDS:
        try:
            out[key] = min(high, max(low, int(raw.get(key, out[key]))))
        except (TypeError, ValueError):
            out[key] = SUPPLEMENT_DEFAULTS[key]
    out["chunk_overlap"] = min(out["chunk_overlap"], out["chunk_lines"] - 1)
    # Built is not served. A search reads the supplement only when the contract says so, and the contract
    # says so only once the embedder's eval set passes (constitution § 30.3); `true`, never a truthy string.
    out["serve"] = raw.get("serve") is True
    return out


def analysis_config(contract: dict | None = None) -> dict:
    indexing = (contract if contract is not None else fo.load_contract()).get("indexing") or {}
    analysis = indexing.get("analysis") or {}
    try:
        min_score = float(analysis.get("min_score", 0.66))
    except (TypeError, ValueError):
        min_score = 0.66
    try:
        limit = int(analysis.get("limit", 40))
    except (TypeError, ValueError):
        limit = 40
    # The contract's URLs are the BROWSER's (loopback — they are also the links
    # the console renders). A process inside a container has to be told where it
    # can actually reach the service, which is what QDRANT_URL / OLLAMA_URL are
    # for; compose sets them on console and devenv. Without them this module
    # asked the container's own loopback and reported "Qdrant has no collection"
    # while the store held 17k points.
    return {
        "min_score": min(1.0, max(0.0, min_score)),
        "limit": min(100, max(1, limit)),
        "qdrant": fo.probe_url("qdrant", indexing.get("qdrant") or ""),
        "embedder": fo.probe_url("ollama", indexing.get("embedder") or ""),
        "model": indexing.get("model") or "nomic-embed-text",
        "supplement": supplement_config(indexing),
    }


def project_of(file_path: str) -> str:
    """`projects/<name>/...` is a submodule. Everything else is the hub."""
    parts = Path(file_path).parts
    if len(parts) >= 2 and parts[0] == "projects":
        return parts[1]
    return HUB


def declared_projects(root: Path | str | None = None) -> list[str]:
    root = Path(root or REPO_ROOT)
    try:
        text = (root / ".gitmodules").read_text()
    except OSError:
        return []
    names = []
    for rel in _GITMODULES_PATH.findall(text):
        parts = Path(rel).parts
        if len(parts) >= 2 and parts[0] == "projects":
            names.append(parts[1])
        elif parts:
            names.append(parts[-1])
    return names


def group_hits(hits: list[dict]) -> dict[str, dict]:
    """Best hit per project. A later weaker hit must not replace a stronger one."""
    best: dict[str, dict] = {}
    for hit in hits:
        project = hit.get("project") or project_of(hit.get("filePath") or "")
        score = float(hit.get("score") or 0)
        current = best.get(project)
        if current is None or score > float(current.get("score") or 0):
            best[project] = {**hit, "project": project, "score": score}
    return best


def harmonize_report(projects: list[str], hits: list[dict], min_score: float) -> dict:
    """Projects above the floor have the pattern. The rest are the gap list."""
    grouped = group_hits(hits)
    present = []
    gaps = []
    for name in projects:
        hit = grouped.get(name)
        if hit and float(hit["score"]) >= min_score:
            present.append(hit)
        else:
            gaps.append(name)
    present.sort(key=lambda h: -float(h["score"]))
    hub = grouped.get(HUB)
    return {
        "min_score": min_score,
        "matched": present,
        "gaps": gaps,
        "hub": hub if hub and float(hub["score"]) >= min_score else None,
        "projects": len(projects),
    }


def coverage_report(counts: dict[str, int], projects: list[str], blind: dict[str, int] | None = None) -> dict:
    """Declared projects against chunk counts. Zero chunks means the harness cannot see that tree."""
    rows = []
    missing = []
    for name in projects:
        n = int(counts.get(name) or 0)
        rows.append({"project": name, "chunks": n})
        if n == 0:
            missing.append(name)
    rows.sort(key=lambda r: -r["chunks"])
    blind = blind or {}
    return {
        "projects": rows,
        "missing": missing,
        "hub_chunks": int(counts.get(HUB) or 0),
        # Every tree the scanner skips, whether or not the supplement was asked to cover it.
        "blind_spots": [{"path": path, "chunks": int(blind.get(path) or 0)}
                        for path in dict.fromkeys((*BLIND_SPOTS, *blind))],
    }


def _get(url: str, timeout: int = 15) -> dict | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as fh:
            return json.loads(fh.read().decode())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None


def _send(method: str, url: str, payload: dict, timeout: int = 60) -> dict | None:
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as fh:
            return json.loads(fh.read().decode())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None


def _post(url: str, payload: dict, timeout: int = 60) -> dict | None:
    return _send("POST", url, payload, timeout)


def collection_env() -> str:
    """An operator's explicit collection name, which always wins."""
    return (os.environ.get(COLLECTION_ENV) or "").strip()


def pick_collection(names: list[str], points: dict[str, int] | None = None,
                    override: str = "") -> str | None:
    """Which of the store's collections is this workspace's code index.

    Pure, because the choice is the part worth testing: the name is a hash of a
    path this process may not even see under the same string, so there is
    nothing to recompute and everything to choose. An explicit override wins;
    then a `ws-` name (Kilo's workspace prefix) over anything else; then, among
    equals, the one holding the most points.
    """
    if override:
        return override
    names = [n for n in names if n]
    if not names:
        return None
    pool = [n for n in names if n.startswith(WORKSPACE_PREFIX)] or names
    if len(pool) == 1:
        return pool[0]
    points = points or {}
    return max(pool, key=lambda n: (int(points.get(n) or 0), n))


def list_collections(qdrant: str) -> list[str] | None:
    """Collection names in the store, or None when the store did not answer.

    The difference matters: an empty list means the scan has not run, None
    means this process cannot reach Qdrant at all (the usual cause being a
    containerised caller asking its own loopback). Reporting both as "no
    collection" sent the operator looking for a scan that had already written
    17k points.
    """
    listed = _get(f"{qdrant.rstrip('/')}/collections")
    if not listed:
        return None
    return [c.get("name") for c in ((listed.get("result") or {}).get("collections") or []) if c.get("name")]


def points_count(qdrant: str, name: str) -> int:
    detail = _get(f"{qdrant.rstrip('/')}/collections/{name}") or {}
    return int((detail.get("result") or {}).get("points_count") or 0)


def resolve_collection(qdrant: str, supplement: str | None = None) -> tuple[str | None, str | None, list[str]]:
    """(collection, error, names_seen). Never raises; a down store is a document.

    The hub's own supplement is never the answer: it holds the dot-directories
    only, and with Kilo's collection gone it would otherwise be picked as the
    workspace's index. It stays in `names_seen`, which is how a caller knows
    it is there to search."""
    override = collection_env()
    names = list_collections(qdrant)
    if names is None:
        if override:
            # The operator named it; let the search fail loudly on the URL instead.
            return override, None, []
        return None, (f"Qdrant is not reachable at {qdrant} — set QDRANT_URL to an address this process "
                      f"can reach (the fleet containers use http://qdrant:6333)"), []
    supplement = supplement or supplement_config()["collection"]
    own = [n for n in names if n != supplement]
    if not own and not override:
        return None, (f"Qdrant at {qdrant} holds no collection — "
                      f"the workspace scan has not written one yet"), names
    counts = {n: points_count(qdrant, n) for n in own} if len(own) > 1 else {}
    return pick_collection(own, counts, override), None, names


def collection_name(qdrant: str) -> str | None:
    return resolve_collection(qdrant)[0]


def embed(text: str, embedder: str, model: str) -> list[float] | None:
    doc = _post(f"{embedder.rstrip('/')}/api/embed", {"model": model, "input": text}, timeout=90)
    if not doc:
        return None
    vectors = doc.get("embeddings") or ([doc["embedding"]] if doc.get("embedding") else [])
    if not vectors or not isinstance(vectors[0], list):
        return None
    return vectors[0]


def _hits_from(found: dict | None) -> list[dict] | None:
    if not found:
        return None
    hits = []
    for row in found.get("result") or []:
        payload = row.get("payload") or {}
        path = payload.get("filePath") or ""
        hits.append({
            "score": float(row.get("score") or 0),
            "filePath": path,
            "startLine": payload.get("startLine"),
            "endLine": payload.get("endLine"),
            "codeChunk": (payload.get("codeChunk") or "")[:240],
            "project": project_of(path),
        })
    return hits


def _search_vector(qdrant: str, name: str, vector: list[float], limit: int, filt: dict | None = None) -> list[dict] | None:
    body: dict = {
        "vector": vector,
        "limit": limit,
        "with_payload": ["filePath", "startLine", "endLine", "codeChunk"],
    }
    if filt:
        body["filter"] = filt
    return _hits_from(_post(f"{qdrant}/collections/{name}/points/search", body))


def _supplement_of(cfg: dict) -> dict:
    return cfg.get("supplement") or supplement_config()


def _ready(cfg: dict) -> tuple[str, str, list[float], str | None] | str:
    """Embed the query once. A string return is the error; the last item is
    the supplement collection, when the store holds one."""
    qdrant = (cfg.get("qdrant") or "").rstrip("/")
    embedder = cfg.get("embedder") or ""
    if not qdrant or not embedder:
        return "indexing contract has no qdrant or embedder URL"
    supplement = _supplement_of(cfg)["collection"]
    name, error, seen = resolve_collection(qdrant, supplement)
    if error or not name:
        return error or f"Qdrant at {qdrant} holds no collection"
    vector = embed(cfg["_query"], embedder, cfg.get("model") or "nomic-embed-text")
    if not vector:
        return (f"the embedder at {embedder} returned no embedding — is native Ollama running on the Mac? "
                f"(a containerised caller needs OLLAMA_URL, e.g. http://host.docker.internal:11434)")
    served = _supplement_of(cfg)["serve"] and supplement in seen
    return qdrant, name, vector, supplement if served else None


def merge_hits(first: list[dict], second: list[dict], limit: int) -> list[dict]:
    """The two rankings taken in turn, each in its own order: first[0], second[0], first[1], …

    By rank, not by score. One ranking by score let the workspace's 443k chunks
    outrank the control plane's 2.9k on almost every question about it: prose
    in docs and in forty submodules scores above the workflow it describes. On
    the eval set's 20 real questions, one score ranking put the right `.github`
    file in the first ten hits for 5; taking turns, for 13 (2026-11-30). It is
    the reason `harmonize` asks each project separately."""
    out: list[dict] = []
    for i in range(max(len(first), len(second))):
        out.extend(hits[i] for hits in (first, second) if i < len(hits))
    return out[:max(1, limit)]


def search_hits(query: str, cfg: dict, limit: int | None = None) -> tuple[list[dict], str | None]:
    """Embed once, search the workspace collection and the hub's supplement, tag each hit with its project."""
    ready = _ready({**cfg, "_query": query})
    if isinstance(ready, str):
        return [], ready
    qdrant, name, vector, supplement = ready
    limit = limit or cfg["limit"]
    hits = _search_vector(qdrant, name, vector, limit)
    if hits is None:
        return [], "Qdrant search did not answer"
    if supplement:
        # A supplement that does not answer costs the dot-directories, not the search. Its hits under the
        # floor go before the turn-taking: the floor would drop them anyway, and each would cost the
        # workspace a place first.
        own = [h for h in _search_vector(qdrant, supplement, vector, limit) or [] if h["score"] >= cfg["min_score"]]
        hits = merge_hits(hits, own, limit)
    return hits, None


def _count(qdrant: str, name: str, key: str, value: str, exact: bool = False) -> int | None:
    doc = _post(
        f"{qdrant.rstrip('/')}/collections/{name}/points/count",
        {"filter": {"must": [{"key": key, "match": {"value": value}}]}, "exact": exact},
    )
    if not doc:
        return None
    return int((doc.get("result") or {}).get("count") or 0)


def coverage(cfg: dict | None = None, root: Path | str | None = None) -> dict:
    cfg = cfg or analysis_config()
    projects = declared_projects(root)
    qdrant = (cfg.get("qdrant") or "").rstrip("/")
    sup = _supplement_of(cfg)
    name, error, seen = (resolve_collection(qdrant, sup["collection"]) if qdrant
                         else (None, "indexing contract has no qdrant URL", []))
    built = sup["collection"] in seen
    # A tree is covered when a search can reach it: a supplement that is built but not served covers nothing.
    supplement = sup["collection"] if built and sup["serve"] else None
    counts: dict[str, int] = {}
    blind: dict[str, int] = {}
    if not name:
        error = error or f"Qdrant at {qdrant} holds no collection"
    else:
        for project in projects:
            n = _count(qdrant, name, "pathSegments.1", project)
            if n is None:
                error = "Qdrant count did not answer"
                break
            counts[project] = n
        if error is None:
            hub = 0
            for top in ("tools", "docs", "pages", "_data"):
                n = _count(qdrant, name, "pathSegments.0", top)
                hub += n or 0
            counts[HUB] = hub
            for path in dict.fromkeys((*BLIND_SPOTS, *sup["paths"])):
                blind[path] = _count(qdrant, name, "pathSegments.0", path) or 0
                if supplement:
                    blind[path] += _count(qdrant, supplement, "pathSegments.0", path, exact=True) or 0
    report = coverage_report(counts, projects, blind)
    report["collection"] = name
    # The hub's own collection for the trees the scanner skips: absent until
    # `dash index supplement --apply` has run against this store.
    report["supplement"] = {"collection": sup["collection"], "paths": sup["paths"], "present": built,
                            "served": bool(supplement),
                            "chunks": points_count(qdrant, sup["collection"]) if built else 0}
    # What the store actually holds and where it was asked, so a wrong pick (or a
    # QDRANT_COLLECTION typo) is visible in the document instead of looking like
    # an index that covers nothing.
    report["collections"] = seen
    report["collection_source"] = "env" if collection_env() else "listing"
    report["qdrant"] = qdrant
    report["error"] = error
    report["present"] = error is None
    return report


def search(query: str, cfg: dict | None = None, limit: int | None = None) -> dict:
    cfg = cfg or analysis_config()
    hits, error = search_hits(query, cfg, limit)
    return {
        "present": error is None,
        "error": error,
        "query": query,
        "min_score": cfg["min_score"],
        "hits": [h for h in hits if h["score"] >= cfg["min_score"]],
        "below_floor": sum(1 for h in hits if h["score"] < cfg["min_score"]),
    }


def harmonize(query: str, cfg: dict | None = None, root: Path | str | None = None) -> dict:
    """One embedding, then the best hit inside each submodule.

    A global top-k would let one noisy project fill the window and mark every
    other project a gap. Filtering on pathSegments.1 is what makes the gap
    list mean "this repo does not have the pattern."
    """
    cfg = cfg or analysis_config()
    projects = declared_projects(root)
    ready = _ready({**cfg, "_query": query})
    if isinstance(ready, str):
        report = harmonize_report(projects, [], cfg["min_score"])
        report.update({"present": False, "error": ready, "query": query})
        return report
    qdrant, name, vector, supplement = ready
    hits = []
    error = None
    for project in projects:
        found = _search_vector(
            qdrant, name, vector, 1,
            {"must": [{"key": "pathSegments.1", "match": {"value": project}}]},
        )
        if found is None:
            error = "Qdrant search did not answer"
            break
        hits.extend(found)
    hub_hits = _search_vector(
        qdrant, name, vector, 1,
        {"must_not": [{"key": "pathSegments.0", "match": {"value": "projects"}}]},
    ) or []
    hits.extend(hub_hits)
    if supplement:
        # The hub's dot-directories are hub code too; group_hits keeps the stronger of the two.
        hits.extend(_search_vector(qdrant, supplement, vector, 1) or [])
    report = harmonize_report(projects, hits, cfg["min_score"])
    report.update({"present": error is None, "error": error, "query": query})
    return report


# --------------------------------------------------------------------------- #
# The supplement: the dot-directories the scanner skips, embedded by the hub
# --------------------------------------------------------------------------- #
def tracked_files(root: Path, paths: list[str]) -> list[str] | None:
    """Tracked files under `paths`, or None when git could not say.

    Tracked only: a committed file is public already, and an untracked one
    (a local settings file, a scratch note) has no business in a shared store."""
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", *paths],
                             capture_output=True, timeout=30, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return sorted(p for p in out.decode("utf-8", "replace").split("\0") if p)


def read_indexable(path: Path, max_bytes: int) -> tuple[str, str] | None:
    """(text, sha256) of a file worth embedding; None for a link, a binary, or one over the size cap."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > max_bytes:
            return None
        raw = path.read_bytes()
    except OSError:
        return None
    if b"\0" in raw:
        return None
    try:
        return raw.decode("utf-8"), hashlib.sha256(raw).hexdigest()
    except UnicodeDecodeError:
        return None


def chunk_lines(text: str, max_lines: int, overlap: int, max_chars: int) -> list[dict]:
    """Line windows of at most `max_lines` lines and about `max_chars` characters, sharing up to `overlap` lines.

    One over-long line (Markdown here is one paragraph per line) is its own
    chunk, cut at `max_chars`: the embedder would truncate it anyway."""
    lines = text.splitlines()
    chunks: list[dict] = []
    start = 0
    while start < len(lines):
        end, size = start, 0
        while end < len(lines) and end - start < max_lines:
            size += len(lines[end]) + 1
            if size > max_chars and end > start:
                break
            end += 1
        body = "\n".join(lines[start:end])[:max_chars]
        if len(body.strip()) >= MIN_CHUNK_CHARS:
            chunks.append({"startLine": start + 1, "endLine": end, "codeChunk": body})
        if end >= len(lines):
            break
        # Never step back over more than half a window: a window cut short by its length would otherwise
        # repeat nearly all of itself.
        start = max(end - min(overlap, (end - start) // 2), start + 1)
    return chunks


def supplement_plan(root: Path | str | None, sup: dict) -> dict:
    """What the supplement should hold, read from the tree alone: no store, no embedder."""
    root = Path(root or REPO_ROOT)
    files = tracked_files(root, sup["paths"])
    if files is None:
        return {"error": f"git could not list the tracked files under {', '.join(sup['paths'])} in {root}",
                "files": {}, "skipped": 0}
    planned: dict[str, dict] = {}
    skipped = 0
    for rel in files:
        got = None if Path(rel).name in SKIP_NAMES else read_indexable(root / rel, sup["max_file_bytes"])
        chunks = chunk_lines(got[0], sup["chunk_lines"], sup["chunk_overlap"], sup["chunk_chars"]) if got else []
        if chunks:
            planned[rel] = {"hash": got[1], "chunks": chunks}
        else:
            skipped += 1
    return {"error": None, "files": planned, "skipped": skipped}


def stored_files(qdrant: str, name: str) -> dict[str, dict] | None:
    """filePath -> {hash, chunks} for what the supplement holds; None when the store did not answer."""
    seen: dict[str, dict] = {}
    offset = None
    for _ in range(1000):
        body: dict = {"limit": 1000, "with_payload": ["filePath", "fileHash"], "with_vector": False}
        if offset is not None:
            body["offset"] = offset
        doc = _post(f"{qdrant}/collections/{name}/points/scroll", body)
        if not doc:
            return None
        result = doc.get("result") or {}
        for point in result.get("points") or []:
            payload = point.get("payload") or {}
            path = payload.get("filePath")
            if path:
                row = seen.setdefault(path, {"hash": payload.get("fileHash") or "", "chunks": 0})
                row["chunks"] += 1
        offset = result.get("next_page_offset")
        if offset is None:
            break
    return seen


def supplement_diff(planned: dict[str, dict], stored: dict[str, dict]) -> dict:
    """Which files to embed again and which to drop.

    A file is current only when the store holds its hash AND every one of its
    chunks: a run that stopped part-way through a file left the hash on the
    chunks it did write."""
    changed = sorted(path for path, plan in planned.items()
                     if (stored.get(path) or {}).get("hash") != plan["hash"]
                     or (stored.get(path) or {}).get("chunks") != len(plan["chunks"]))
    return {"changed": changed, "removed": sorted(path for path in stored if path not in planned),
            "chunks": sum(len(planned[path]["chunks"]) for path in changed)}


def embed_many(texts: list[str], embedder: str, model: str) -> list[list[float]] | None:
    doc = _post(f"{embedder.rstrip('/')}/api/embed", {"model": model, "input": texts}, timeout=180)
    vectors = (doc or {}).get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        return None
    return vectors


def pin_problem(cfg: dict, fleet: dict | None = None) -> str | None:
    """Why the embedder may not run an indexing job, or None when it may.

    Constitution § 30.3: a local model runs an embedding job only when it is
    listed in `ai_models.allowed.local` and pinned by tag, manifest digest and
    weights in `ai_models.local`, and it is served under exactly those. The
    same three comparisons as JEV's `local_pin_problem` (tools/jev/conflicts.py),
    made here because a generator does not import an engine. The pin's own
    endpoint is the node's loopback; this process asks the embedder where it
    can reach it, which inside a container is another address for the same
    server."""
    model = cfg.get("model") or ""
    if fleet is None:
        try:
            fleet = yaml.safe_load(fo.FLEET_DEFAULT.read_text()) or {}
        except (OSError, yaml.YAMLError) as exc:
            return f"_data/fleet.yml could not be read ({exc})"
    models = fleet.get("ai_models") or {}
    spec = (models.get("local") or {}).get(model)
    if model not in ((models.get("allowed") or {}).get("local") or []) or not isinstance(spec, dict):
        return (f"{model} is not pinned in _data/fleet.yml ai_models.local: a local model runs an embedding job "
                f"only when it is listed in ai_models.allowed.local and pinned by tag and digest (constitution § 30.3)")
    tag = str(spec.get("tag") or f"{model}:latest")
    digest, weights = str(spec.get("digest") or ""), str(spec.get("weights") or "")
    if not _SHA256.match(digest) or not _SHA256.match(weights):
        return f"_data/fleet.yml ai_models.local.{model} needs digest and weights as sha256:<64 hex> (§ 30.3)"
    embedder = (cfg.get("embedder") or "").rstrip("/")
    tags = _get(f"{embedder}/api/tags")
    show = _post(f"{embedder}/api/show", {"model": tag}, timeout=15)
    if tags is None or show is None:
        return f"the embedder at {embedder} did not answer, so its pin could not be checked"
    served = next((m for m in (tags.get("models") or []) if m.get("name") == tag), None)
    if served is None:
        return f"{tag} is not served at {embedder} (ollama pull {model})"
    if "sha256:" + str(served.get("digest") or "") != digest:
        return f"{tag} is served with digest sha256:{str(served.get('digest'))[:12]}…, not the pinned {digest[:19]}…"
    if weights.replace("sha256:", "sha256-") not in str(show.get("modelfile") or ""):
        return f"{tag}'s weights are not the pinned {weights[:19]}…"
    return None


def _points(path: str, digest: str, chunks: list[dict], vectors: list[list[float]]) -> list[dict]:
    segments = {str(i): part for i, part in enumerate(Path(path).parts)}
    return [{
        # Stable per file and span, so writing a file again replaces its points instead of adding to them.
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{path}#{chunk['startLine']}-{chunk['endLine']}")),
        "vector": vector,
        # Kilo's payload shape, so one reader (`_hits_from`, `_count`) serves both collections.
        "payload": {"filePath": path, "fileHash": digest, "codeChunk": chunk["codeChunk"],
                    "startLine": chunk["startLine"], "endLine": chunk["endLine"],
                    "segmentHash": hashlib.sha256(chunk["codeChunk"].encode()).hexdigest(),
                    "pathSegments": segments},
    } for chunk, vector in zip(chunks, vectors)]


def _drop_file(qdrant: str, name: str, path: str) -> bool:
    return _post(f"{qdrant}/collections/{name}/points/delete?wait=true",
                 {"filter": {"must": [{"key": "filePath", "match": {"value": path}}]}}) is not None


def supplement_sync(cfg: dict | None = None, root: Path | str | None = None, apply: bool = False,
                    fleet: dict | None = None) -> dict:
    """Bring the supplement level with the tree. A dry run unless `apply`.

    Reads: the tracked files of the configured dot-directories, and what the
    store holds. Writes, only with `apply` and only into the supplement
    collection: the changed files' chunks, embedded by the pinned model. It
    stops at the chunk cap and the deadline, and a run that stops is finished
    by running it again."""
    cfg = cfg or analysis_config()
    sup = _supplement_of(cfg)
    qdrant, name = (cfg.get("qdrant") or "").rstrip("/"), sup["collection"]
    plan = supplement_plan(root, sup)
    report = {"collection": name, "paths": sup["paths"], "qdrant": qdrant, "model": cfg.get("model"),
              "present": False, "applied": False, "files": len(plan["files"]),
              "chunks": sum(len(f["chunks"]) for f in plan["files"].values()), "skipped": plan["skipped"],
              "changed": [], "removed": [], "to_embed": 0, "embedded": 0, "seconds": 0.0, "error": plan["error"]}
    if report["error"]:
        return report
    if report["chunks"] > sup["max_chunks"]:
        report["error"] = (f"{report['chunks']} chunks is over the cap of {sup['max_chunks']} "
                           f"(observability.indexing.supplement.max_chunks)")
        return report
    names = list_collections(qdrant) if qdrant else None
    if names is None:
        report["error"] = (f"Qdrant is not reachable at {qdrant or '(no URL in the contract)'} — set QDRANT_URL "
                           f"to an address this process can reach")
        return report
    report["present"] = name in names
    stored = stored_files(qdrant, name) if report["present"] else {}
    if stored is None:
        report["error"] = f"Qdrant did not list the points of {name}"
        return report
    diff = supplement_diff(plan["files"], stored)
    report.update(changed=diff["changed"], removed=diff["removed"], to_embed=diff["chunks"])
    if not apply or not (diff["changed"] or diff["removed"]):
        return report
    report["error"] = pin_problem(cfg, fleet)
    if report["error"]:
        return report
    embedder, model = cfg.get("embedder") or "", cfg.get("model") or ""
    started = time.monotonic()
    if not report["present"]:
        probe = embed_many([name], embedder, model)
        if not probe or _send("PUT", f"{qdrant}/collections/{name}",
                              {"vectors": {"size": len(probe[0]), "distance": DISTANCE}}) is None:
            report["error"] = (f"could not create {name}: "
                               f"{'Qdrant refused it' if probe else f'the embedder at {embedder} returned nothing'}")
            return report
        report["present"] = True
    for path in diff["removed"]:
        if not _drop_file(qdrant, name, path):
            report["error"] = f"Qdrant did not delete the points of {path}"
            break
    for path in diff["changed"] if not report["error"] else []:
        if time.monotonic() - started > sup["deadline_s"]:
            report["error"] = (f"stopped at the {sup['deadline_s']}s deadline with {report['embedded']} of "
                               f"{diff['chunks']} chunks written — run it again to finish")
            break
        entry = plan["files"][path]
        if not _drop_file(qdrant, name, path):
            report["error"] = f"Qdrant did not delete the points of {path}"
            break
        for at in range(0, len(entry["chunks"]), sup["batch"]):
            part = entry["chunks"][at:at + sup["batch"]]
            # The path leads each text: a chunk of a workflow says little about which workflow it is.
            vectors = embed_many([f"{path}\n{chunk['codeChunk']}" for chunk in part], embedder, model)
            if vectors is None:
                report["error"] = f"the embedder at {embedder} returned no embeddings for {path}"
                break
            if _send("PUT", f"{qdrant}/collections/{name}/points?wait=true",
                     {"points": _points(path, entry["hash"], part, vectors)}) is None:
                report["error"] = f"Qdrant did not accept the points of {path}"
                break
            report["embedded"] += len(part)
        if report["error"]:
            break
    report["seconds"] = round(time.monotonic() - started, 1)
    report["applied"] = report["error"] is None
    return report


def _print_hits(hits: list[dict]) -> None:
    for hit in hits:
        line = hit.get("startLine")
        where = f"{hit.get('filePath')}:{line}" if line else hit.get("filePath")
        print(f"  {float(hit.get('score') or 0):.3f}  {hit.get('project'):<16} {where}")


def cmd_status(_args) -> int:
    cfg = analysis_config()
    report = coverage(cfg)
    print(f"qdrant      {cfg['qdrant']}")
    print(f"collection  {report.get('collection') or 'none'}  ({report.get('collection_source')})")
    if len(report.get("collections") or []) > 1:
        print(f"  store holds: {', '.join(report['collections'])}  (override with {COLLECTION_ENV})")
    print(f"embedder    {cfg['model']}  {cfg['embedder']}")
    print(f"min_score   {cfg['min_score']}")
    if report.get("error"):
        print(f"coverage    DOWN  {report['error']}")
        return 1
    rows = report["projects"]
    indexed = sum(1 for r in rows if r["chunks"])
    print(f"coverage    {indexed}/{len(rows)} submodules have chunks, hub {report['hub_chunks']}")
    for spot in report["blind_spots"]:
        mark = "BLIND" if spot["chunks"] == 0 else "ok"
        print(f"  [{mark}] {spot['path']}  {spot['chunks']} chunks")
    sup = report["supplement"]
    state = ("not built — tools/dash index supplement --apply" if not sup["present"]
             else f"{sup['chunks']} chunks" + ("" if sup["served"] else
                                               ", built but not served (observability.indexing.supplement.serve)"))
    print(f"supplement  {sup['collection']}  {state}")
    missing = report["missing"]
    if missing:
        print("  not in the index: " + ", ".join(missing))
    return 0


def cmd_coverage(_args) -> int:
    report = coverage()
    if report.get("error"):
        print(report["error"])
        return 1
    width = max((len(r["project"]) for r in report["projects"]), default=8)
    for row in report["projects"]:
        print(f"  {row['project']:<{width}}  {row['chunks']:7d}")
    print(f"  {HUB:<{width}}  {report['hub_chunks']:7d}")
    return 0


def cmd_search(args) -> int:
    query = " ".join(args.query or []).strip()
    if not query:
        print("usage: dash index search <pattern>")
        return 2
    doc = search(query)
    if doc.get("error"):
        print(doc["error"])
        return 1
    print(f"{len(doc['hits'])} hits at or above {doc['min_score']} ({doc['below_floor']} dropped)")
    _print_hits(doc["hits"])
    return 0


def cmd_harmonize(args) -> int:
    query = " ".join(args.query or []).strip()
    if not query:
        print("usage: dash index harmonize <pattern>")
        return 2
    doc = harmonize(query)
    if doc.get("error"):
        print(doc["error"])
        return 1
    print(f"pattern    {query}")
    print(f"floor      {doc['min_score']}")
    print(f"present    {len(doc['matched'])}/{doc['projects']}")
    _print_hits(doc["matched"])
    if doc["hub"]:
        print("hub")
        _print_hits([doc["hub"]])
    if doc["gaps"]:
        print(f"gaps       {len(doc['gaps'])}")
        print("  " + ", ".join(doc["gaps"]))
    return 0


def cmd_supplement(args) -> int:
    report = supplement_sync(apply=bool(getattr(args, "apply", False)))
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2))
        return 1 if report["error"] else 0
    print(f"collection  {report['collection']}  ({'present' if report['present'] else 'not created yet'})")
    print(f"trees       {', '.join(report['paths'])}")
    print(f"tracked     {report['files']} files, {report['chunks']} chunks "
          f"({report['skipped']} skipped: binary, over the size cap, a lockfile or empty)")
    print(f"stale       {len(report['changed'])} files to embed ({report['to_embed']} chunks), "
          f"{len(report['removed'])} to drop")
    for path in (report["changed"] + report["removed"])[:12]:
        print(f"  {path}")
    if len(report["changed"]) + len(report["removed"]) > 12:
        print(f"  … and {len(report['changed']) + len(report['removed']) - 12} more")
    if report["error"]:
        print(f"ERROR       {report['error']}")
        return 1
    if report["applied"]:
        print(f"embedded    {report['embedded']} chunks with {report['model']} in {report['seconds']}s")
    elif report["changed"] or report["removed"]:
        print("dry run     nothing was written — add --apply")
    else:
        print("up to date")
    return 0


def run(args) -> int:
    return {"status": cmd_status, "coverage": cmd_coverage, "search": cmd_search,
            "harmonize": cmd_harmonize, "supplement": cmd_supplement}[args.index_cmd](args)


def add_arguments(parser) -> None:
    sub = parser.add_subparsers(dest="index_cmd", required=True)
    sub.add_parser("status", help="collection, embedder, submodule coverage, scanner blind spots")
    sub.add_parser("coverage", help="chunk counts per submodule")
    p_search = sub.add_parser("search", help="semantic search, hits below the contract floor dropped")
    p_search.add_argument("query", nargs="*")
    p_harm = sub.add_parser("harmonize", help="which submodules share a pattern, and which do not")
    p_harm.add_argument("query", nargs="*")
    p_sup = sub.add_parser("supplement", help="index the dot-directories the scanner skips (.github): "
                                              "what is stale, and with --apply embed it")
    p_sup.add_argument("--apply", action="store_true",
                       help="write to the hub's own collection (default: a dry run that writes nothing)")
    p_sup.add_argument("--json", action="store_true", help="the report as JSON")
    parser.set_defaults(func=run)
