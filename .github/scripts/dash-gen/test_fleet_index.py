#!/usr/bin/env python3
"""Pure tests for the code-index analysis. No Qdrant, no Ollama."""
from __future__ import annotations

import contextlib
import os
import subprocess
import tempfile
from pathlib import Path

import fleet_index as fi


@contextlib.contextmanager
def _env(**values):
    """Run with ONLY the given probe/override variables set, whatever the shell has."""
    keys = ("QDRANT_URL", "OLLAMA_URL", fi.COLLECTION_ENV)
    old = {k: os.environ.get(k) for k in keys}
    for k in keys:
        os.environ.pop(k, None)
    os.environ.update({k: v for k, v in values.items() if v})
    try:
        yield
    finally:
        for k, v in old.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v


def test_project_of_splits_submodules_from_the_hub():
    assert fi.project_of("projects/djangoerp/invoices/services.py") == "djangoerp"
    assert fi.project_of("tools/console/core.py") == fi.HUB
    assert fi.project_of(".github/scripts/dash-gen/fleet_observe.py") == fi.HUB


def test_group_hits_keeps_the_stronger_score():
    hits = [
        {"filePath": "projects/law-ai/a.py", "score": 0.70},
        {"filePath": "projects/law-ai/b.py", "score": 0.81},
        {"filePath": "tools/dash", "score": 0.90},
    ]
    grouped = fi.group_hits(hits)
    assert grouped["law-ai"]["score"] == 0.81
    assert grouped["law-ai"]["filePath"].endswith("b.py")
    assert fi.HUB in grouped


def test_harmonize_splits_on_the_floor():
    projects = ["djangoerp", "law-ai", "bashcrawl"]
    hits = [
        {"project": "djangoerp", "score": 0.76, "filePath": "projects/djangoerp/invoices/services.py"},
        {"project": "law-ai", "score": 0.50, "filePath": "projects/law-ai/docs/local-ai.md"},
        {"project": fi.HUB, "score": 0.70, "filePath": "docs/OBSERVABILITY.md"},
    ]
    report = fi.harmonize_report(projects, hits, 0.66)
    assert [h["project"] for h in report["matched"]] == ["djangoerp"]
    assert report["gaps"] == ["law-ai", "bashcrawl"]
    assert report["hub"]["filePath"] == "docs/OBSERVABILITY.md"


def test_a_weak_hub_hit_is_not_reported_as_present():
    report = fi.harmonize_report(["djangoerp"], [{"project": fi.HUB, "score": 0.40, "filePath": "README.md"}], 0.66)
    assert report["hub"] is None
    assert report["gaps"] == ["djangoerp"]


def test_coverage_marks_a_declared_project_with_no_chunks_missing():
    report = fi.coverage_report(
        {"djangoerp": 12, "bashcrawl": 0, fi.HUB: 4},
        ["djangoerp", "bashcrawl"],
        {".github": 0},
    )
    assert report["missing"] == ["bashcrawl"]
    assert report["projects"][0]["project"] == "djangoerp"
    assert report["blind_spots"] == [{"path": ".github", "chunks": 0}]


def test_analysis_config_clamps_a_bad_floor():
    cfg = fi.analysis_config({"indexing": {"analysis": {"min_score": 9, "limit": 0},
                                          "qdrant": "http://127.0.0.1:6333",
                                          "embedder": "http://127.0.0.1:11434",
                                          "model": "nomic-embed-text"}})
    assert cfg["min_score"] == 1.0
    assert cfg["limit"] == 1


def test_the_contract_names_the_analysis_floor():
    with _env():
        cfg = fi.analysis_config()
    assert cfg["min_score"] >= 0.6
    assert cfg["model"] == "nomic-embed-text"
    assert cfg["embedder"].startswith("http://127.0.0.1:")
    assert cfg["qdrant"].startswith("http://127.0.0.1:")


# ---------------------------------------------------------- collection lookup
# Regression: index_coverage and code_search reported "Qdrant has no collection"
# while the store held 17,341 points in ws-6a20496fc5c7ac5d. The console runs in
# a container, where the contract's http://127.0.0.1:6333 is its own loopback —
# the same bug test_observe_contract.py's probe-URL test covers for the other
# planes, which this module was not going through.
def test_a_containerised_caller_is_told_where_to_reach_the_store():
    contract = {"indexing": {"qdrant": "http://127.0.0.1:6333", "embedder": "http://127.0.0.1:11434"}}
    with _env(QDRANT_URL="http://qdrant:6333", OLLAMA_URL="http://host.docker.internal:11434"):
        cfg = fi.analysis_config(contract)
    assert cfg["qdrant"] == "http://qdrant:6333"
    assert cfg["embedder"] == "http://host.docker.internal:11434"
    # …and the browser URL is still what the contract says when nothing overrides it.
    with _env():
        assert fi.analysis_config(contract)["qdrant"] == "http://127.0.0.1:6333"


def test_pick_collection_prefers_the_workspace_prefix_then_the_biggest():
    assert fi.pick_collection([]) is None
    assert fi.pick_collection(["ws-6a20496fc5c7ac5d"]) == "ws-6a20496fc5c7ac5d"
    # A `ws-` collection wins over anything else in the same store.
    assert fi.pick_collection(["other", "ws-abc"]) == "ws-abc"
    # Two workspaces: the one the scan actually filled.
    assert fi.pick_collection(["ws-a", "ws-b"], {"ws-a": 12, "ws-b": 17341}) == "ws-b"
    # No `ws-` at all: fall back to the whole store, still by size.
    assert fi.pick_collection(["x", "y"], {"x": 5, "y": 1}) == "x"
    # The operator's override always wins, even over a store that lists others.
    assert fi.pick_collection(["ws-a"], {}, override="ws-mine") == "ws-mine"


@contextlib.contextmanager
def _listing(names):
    """Stub the one network call in the lookup. `None` means the store did not answer."""
    saved = fi.list_collections
    fi.list_collections = lambda _url: names
    try:
        yield
    finally:
        fi.list_collections = saved


def test_resolve_collection_separates_unreachable_from_unwritten():
    with _env(), _listing(None):
        name, error, seen = fi.resolve_collection("http://127.0.0.1:6333")
    assert name is None and seen == []
    assert "not reachable" in error and "QDRANT_URL" in error and "127.0.0.1:6333" in error

    with _env(), _listing([]):
        name, error, _ = fi.resolve_collection("http://qdrant:6333")
    assert name is None and "holds no collection" in error

    with _env(), _listing(["ws-6a20496fc5c7ac5d"]):
        assert fi.resolve_collection("http://qdrant:6333") == ("ws-6a20496fc5c7ac5d", None,
                                                               ["ws-6a20496fc5c7ac5d"])


def test_an_override_survives_a_store_that_does_not_answer():
    with _env(**{fi.COLLECTION_ENV: "ws-6a20496fc5c7ac5d"}), _listing(None):
        name, error, _ = fi.resolve_collection("http://127.0.0.1:6333")
    assert (name, error) == ("ws-6a20496fc5c7ac5d", None)


def test_search_names_the_url_it_could_not_reach():
    cfg = {"qdrant": "http://127.0.0.1:6333", "embedder": "http://127.0.0.1:11434",
           "model": "nomic-embed-text", "min_score": 0.66, "limit": 40}
    with _env(), _listing(None):
        doc = fi.search("retry with backoff", cfg)
    assert doc["present"] is False and doc["hits"] == []
    assert "QDRANT_URL" in doc["error"]


def test_coverage_reports_where_it_looked_and_what_it_found():
    with _env(), _listing(None):
        report = fi.coverage({"qdrant": "http://127.0.0.1:6333", "embedder": "x", "min_score": 0.66, "limit": 1})
    assert report["present"] is False
    assert report["qdrant"] == "http://127.0.0.1:6333"
    assert report["collection_source"] == "listing"
    assert report["collections"] == []



# ---- the supplement: the dot-directories the scanner skips -----------------
@contextlib.contextmanager
def _stubbed(**replacements):
    """Replace module functions for one test, and put them back."""
    saved = {name: getattr(fi, name) for name in replacements}
    for name, fn in replacements.items():
        setattr(fi, name, fn)
    try:
        yield
    finally:
        for name, fn in saved.items():
            setattr(fi, name, fn)


def _plan_of(files):
    return lambda _root, _sup: {"error": None, "skipped": 0, "files": files}


def _chunk(n=1):
    return [{"startLine": i, "endLine": i, "codeChunk": f"chunk {i}"} for i in range(1, n + 1)]


def _supplement_cfg(**supplement):
    return {"qdrant": "http://q", "embedder": "http://e", "model": "m", "min_score": 0.66, "limit": 4,
            "supplement": fi.supplement_config({"supplement": supplement})}


def test_the_supplement_config_is_clamped_and_never_a_workspace_name():
    cfg = fi.supplement_config({"supplement": {
        "collection": "ws-6a20496fc5c7ac5d", "paths": ["tools", ".github/", ".git", "../x", ".claude"],
        "chunk_lines": 10_000, "chunk_overlap": 99, "batch": 0, "max_chunks": "many", "serve": "true"}})
    assert cfg["collection"] == fi.SUPPLEMENT_DEFAULTS["collection"]
    assert cfg["paths"] == [".github", ".claude"]
    assert (cfg["chunk_lines"], cfg["chunk_overlap"], cfg["batch"]) == (400, 99, 1)
    assert cfg["max_chunks"] == fi.SUPPLEMENT_DEFAULTS["max_chunks"]
    assert cfg["serve"] is False
    assert fi.supplement_config({"supplement": {"serve": True}})["serve"] is True
    bare = fi.supplement_config({})
    assert bare["paths"] == list(fi.BLIND_SPOTS) and bare["serve"] is False


def test_the_contract_names_the_supplement_and_whether_it_is_served():
    with _env():
        sup = fi.analysis_config()["supplement"]
    assert sup["collection"] == "fleet-dotdirs" and ".github" in sup["paths"]
    assert isinstance(sup["serve"], bool)


def test_chunks_cover_every_line_and_always_advance():
    text = "\n".join(f"line {i} of a file, with enough words in it to count" for i in range(1, 101))
    chunks = fi.chunk_lines(text, 40, 8, 100_000)
    assert chunks[0]["startLine"] == 1 and chunks[-1]["endLine"] == 100
    assert chunks[1]["startLine"] == 33
    for before, after in zip(chunks, chunks[1:]):
        assert before["startLine"] < after["startLine"] <= before["endLine"] + 1


def test_a_long_line_is_its_own_chunk_cut_at_the_cap():
    chunks = fi.chunk_lines("x" * 5000 + "\na second line, long enough to be kept as a chunk of its own\n", 40, 8, 1000)
    assert (chunks[0]["startLine"], chunks[0]["endLine"], len(chunks[0]["codeChunk"])) == (1, 1, 1000)
    assert chunks[1]["startLine"] == 2


def test_a_scrap_is_not_a_chunk():
    assert fi.chunk_lines("pyyaml\n", 40, 8, 2400) == []


def test_the_plan_reads_tracked_text_files_only():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        subprocess.run(["git", "-C", tmp, "init", "-q"], check=True, capture_output=True)
        (root / ".github" / "workflows").mkdir(parents=True)
        (root / ".github" / "workflows" / "ci.yml").write_text(
            "name: ci\n" + "".join(f"  step-{i}: run the check number {i}\n" for i in range(30)))
        (root / ".github" / "package-lock.json").write_text('{"packages": {"a": {"version": "1.0.0"}}}\n' * 4)
        (root / ".github" / "logo.bin").write_bytes(b"\0\1\2" * 100)
        (root / ".github" / "note.md").write_text("a local note that was never committed to this repository\n")
        (root / "tool.py").write_text("print('not a dot-directory: the scanner already indexes this file')\n")
        subprocess.run(["git", "-C", tmp, "add", ".github/workflows/ci.yml", ".github/package-lock.json",
                        ".github/logo.bin", "tool.py"], check=True, capture_output=True)
        plan = fi.supplement_plan(root, fi.supplement_config({}))
    assert plan["error"] is None
    assert list(plan["files"]) == [".github/workflows/ci.yml"]   # not the untracked note, not tool.py
    assert plan["skipped"] == 2                                   # the lockfile and the binary


def test_a_file_is_stale_on_a_new_hash_or_a_missing_chunk_and_dropped_when_gone():
    planned = {"same": {"hash": "1", "chunks": _chunk(2)}, "edited": {"hash": "2", "chunks": _chunk(1)},
               "half-written": {"hash": "3", "chunks": _chunk(3)}, "new": {"hash": "4", "chunks": _chunk(1)}}
    stored = {"same": {"hash": "1", "chunks": 2}, "edited": {"hash": "old", "chunks": 1},
              "half-written": {"hash": "3", "chunks": 2}, "gone": {"hash": "9", "chunks": 4}}
    diff = fi.supplement_diff(planned, stored)
    assert diff == {"changed": ["edited", "half-written", "new"], "removed": ["gone"], "chunks": 5}


def test_two_rankings_take_turns_whatever_their_scores():
    workspace = [{"filePath": f"docs/{i}.md", "score": 0.9 - i / 100} for i in range(4)]
    own = [{"filePath": ".github/workflows/x.yml", "score": 0.67}]
    merged = fi.merge_hits(workspace, own, 4)
    assert [h["filePath"] for h in merged] == ["docs/0.md", ".github/workflows/x.yml", "docs/1.md", "docs/2.md"]
    assert fi.merge_hits(workspace, [], 2) == workspace[:2]


def test_the_supplement_is_never_picked_as_the_workspace_collection():
    with _env(), _listing(["fleet-dotdirs"]):
        name, error, seen = fi.resolve_collection("http://q", "fleet-dotdirs")
    assert name is None and "no collection" in error and seen == ["fleet-dotdirs"]
    with _env(), _listing(["fleet-dotdirs", "ws-6a20496fc5c7ac5d"]):
        name, error, seen = fi.resolve_collection("http://q", "fleet-dotdirs")
    assert name == "ws-6a20496fc5c7ac5d" and error is None and "fleet-dotdirs" in seen


def test_a_built_supplement_is_searched_only_when_the_contract_serves_it():
    listing = lambda _q, _s=None: ("ws-1", None, ["ws-1", "fleet-dotdirs"])  # noqa: E731
    searched = []

    def search(_q, name, _v, _limit, _filt=None):
        searched.append(name)
        if name == "ws-1":
            return [{"filePath": "docs/a.md", "score": 0.80}, {"filePath": "docs/b.md", "score": 0.70}]
        return [{"filePath": ".github/workflows/x.yml", "score": 0.67},
                {"filePath": ".github/workflows/noise.yml", "score": 0.60}]

    with _stubbed(resolve_collection=listing, embed=lambda *_a: [0.1], _search_vector=search):
        off, _ = fi.search_hits("where is x", _supplement_cfg())
        assert searched == ["ws-1"]
        on, _ = fi.search_hits("where is x", _supplement_cfg(serve=True))
    assert [h["filePath"] for h in off] == ["docs/a.md", "docs/b.md"]
    # its turn in the ranking, and nothing of it from under the floor
    assert [h["filePath"] for h in on] == ["docs/a.md", ".github/workflows/x.yml", "docs/b.md"]


def test_a_dry_run_reads_and_never_writes():
    wrote = []
    stored = {".github/a.yml": {"hash": "old", "chunks": 1}, ".github/gone.yml": {"hash": "x", "chunks": 2}}
    with _stubbed(list_collections=lambda _u: ["ws-1", "fleet-dotdirs"], stored_files=lambda _q, _n: stored,
                  supplement_plan=_plan_of({".github/a.yml": {"hash": "new", "chunks": _chunk(2)}}),
                  _send=lambda *a, **_k: wrote.append(a), _post=lambda *a, **_k: wrote.append(a)):
        report = fi.supplement_sync(_supplement_cfg(), root=".", apply=False)
    assert report["changed"] == [".github/a.yml"] and report["removed"] == [".github/gone.yml"]
    assert (report["to_embed"], report["embedded"], report["applied"], report["error"]) == (2, 0, False, None)
    assert wrote == []


def test_apply_stops_at_the_pin_before_it_writes():
    wrote = []
    with _stubbed(list_collections=lambda _u: ["ws-1"], supplement_plan=_plan_of({".github/a.yml": {"hash": "n", "chunks": _chunk()}}),
                  _send=lambda *a, **_k: wrote.append(a), _post=lambda *a, **_k: wrote.append(a)):
        report = fi.supplement_sync(_supplement_cfg(), root=".", apply=True,
                                    fleet={"ai_models": {"allowed": {"local": []}, "local": {}}})
    assert "not pinned" in report["error"] and "30.3" in report["error"]
    assert report["applied"] is False and wrote == []


def test_the_chunk_cap_refuses_a_runaway_plan():
    asked = []
    with _stubbed(list_collections=lambda _u: asked.append(_u) or [],
                  supplement_plan=_plan_of({".github/a.yml": {"hash": "n", "chunks": _chunk(3)}})):
        report = fi.supplement_sync(_supplement_cfg(max_chunks=2), root=".", apply=True)
    assert "over the cap of 2" in report["error"] and asked == []


def _pinned(model="m"):
    return {"ai_models": {"allowed": {"local": [model]}, "local": {model: {
        "tag": f"{model}:latest", "digest": "sha256:" + "a" * 64, "weights": "sha256:" + "b" * 64,
        "endpoint": "http://127.0.0.1:11434", "context": 2048, "output": 768}}}}


def test_the_pin_is_checked_where_this_process_reaches_the_embedder():
    asked = []

    def tags(url, timeout=15):
        asked.append(url)
        return {"models": [{"name": "m:latest", "digest": served}]}

    show = lambda url, payload, timeout=60: asked.append(url) or {"modelfile": "FROM /blobs/sha256-" + "b" * 64}  # noqa: E731
    cfg = {"model": "m", "embedder": "http://ollama:11434/"}
    with _stubbed(_get=tags, _post=show):
        served = "a" * 64
        assert fi.pin_problem(cfg, _pinned()) is None
        served = "c" * 64
        assert "digest" in fi.pin_problem(cfg, _pinned())
    assert asked[:2] == ["http://ollama:11434/api/tags", "http://ollama:11434/api/show"]   # not the pin's loopback


def test_an_unpinned_embedder_may_not_run_an_indexing_job():
    problem = fi.pin_problem({"model": "nomic-embed-text", "embedder": "http://127.0.0.1:9"},
                             {"ai_models": {"allowed": {"local": []}, "local": {}}})
    assert "not pinned" in problem and "30.3" in problem


def test_the_contracts_embedder_is_pinned():
    import yaml
    fleet = yaml.safe_load(fi.fo.FLEET_DEFAULT.read_text())
    model = fleet["observability"]["indexing"]["model"]
    assert model in fleet["ai_models"]["allowed"]["local"]
    assert "index-supplement" in fleet["ai_models"]["local"][model]["evals"]


def test_a_supplement_that_is_built_but_not_served_covers_nothing():
    counted = []

    def count(_q, name, _key, value, exact=False):
        counted.append((name, value))
        return 7

    listing = lambda _q, _s=None: ("ws-1", None, ["ws-1", "fleet-dotdirs"])  # noqa: E731
    with _stubbed(resolve_collection=listing, _count=count, points_count=lambda _q, _n: 2914,
                  declared_projects=lambda _root=None: []):
        off = fi.coverage(_supplement_cfg())
        on = fi.coverage(_supplement_cfg(serve=True))
    assert off["supplement"] == {"collection": "fleet-dotdirs", "paths": [".github"], "present": True,
                                 "served": False, "chunks": 2914}
    assert off["blind_spots"] == [{"path": ".github", "chunks": 7}]
    assert on["supplement"]["served"] is True and on["blind_spots"] == [{"path": ".github", "chunks": 14}]
    assert ("fleet-dotdirs", ".github") in counted


if __name__ == "__main__":
    import sys
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  ✓ {name}")
            except Exception as exc:
                failed += 1
                print(f"  ✗ {name}: {exc}")
    print("OK — code index analysis" if not failed else f"{failed} failed")
    sys.exit(1 if failed else 0)
