"""The fleet graph at another commit: the base `dash graph diff` compares with.

graph.py reads only the checkout. A diff also needs the graph as it was on a
branch, a tag or a commit, and this module is the one place that reads one:
`git rev-parse` names the commit, `git archive` streams its tree into a
temporary directory, graph.build() reads that, and the directory is removed.
Nothing is checked out, so the working tree, the index and HEAD never change;
nothing reaches the network (a ref that was never fetched is an error, not a
fetch). A base is cached by commit, so a page that asks again costs nothing.

  at(root, ref) -> (sha, Graph)     the graph of `ref`, built once per commit
  local_files(root, graph)          the file nodes git ignores here: this machine's
                                    state (the lake, run records), never in a commit

A bad ref, an unknown commit or a host without git is a BaseError, which is a
ValueError: every door already turns that into its own refusal (ADR 0010,
docs/FLEET-GRAPH.md).
"""
from __future__ import annotations

import re
import subprocess
import tarfile
import tempfile
from pathlib import Path

from . import graph as fgraph

# A branch, tag, remote branch or commit, with ^ ~ @{…} suffixes: never an
# option (no leading `-`), never a range, never a path outside refs.
REF_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/@^~{}-]{0,119}$")
SHA_RX = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
GIT_TIMEOUT_S = 60
KEEP = 4  # bases kept in memory; a fifth drops the oldest

_CACHE: dict[tuple[str, str], fgraph.Graph] = {}


class BaseError(ValueError):
    """A base that cannot be read: a bad or unknown ref, or no git on this host."""


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                              timeout=GIT_TIMEOUT_S, check=False)
    except FileNotFoundError:
        raise BaseError("git is not installed on this host, so there is no base to compare with") from None
    except subprocess.TimeoutExpired:
        raise BaseError(f"git {args[0]} took longer than {GIT_TIMEOUT_S}s") from None


def commit_of(root: Path | str, ref: str) -> str:
    """The commit a ref names in this checkout, or BaseError."""
    if not REF_RX.match(ref) or ".." in ref:
        raise BaseError(f"{ref!r} is not a ref: give a branch, a tag or a commit, like origin/main")
    out = _git(Path(root), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    sha = out.stdout.strip()
    if out.returncode or not SHA_RX.match(sha):
        raise BaseError(f"this checkout has no commit {ref!r} (fetch it first)")
    return sha


def _extract(root: Path, sha: str, into: Path) -> None:
    """The commit's tree, streamed from `git archive` into `into`. The tar is
    git's own, and is still extracted with the `data` filter: no path leaves
    `into`, no link points out of it, no device is made."""
    proc = subprocess.Popen(["git", "-C", str(root), "archive", "--format=tar", sha],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdout is not None and proc.stderr is not None
    try:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
            tar.extractall(into, filter="data")
    except (tarfile.TarError, OSError) as exc:
        proc.kill()
        raise BaseError(f"could not read commit {sha[:9]}: {exc}") from None
    finally:
        proc.stdout.close()
        try:
            proc.wait(timeout=GIT_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    err = proc.stderr.read().decode("utf-8", "replace").strip()
    proc.stderr.close()
    if proc.returncode:
        raise BaseError(f"git archive {sha[:9]} failed: {err[:200]}")


def local_files(root: Path | str, g: fgraph.Graph) -> frozenset[str]:
    """The `file:` nodes whose path git ignores in this checkout. A commit never
    holds them, so whether one exists here says nothing about the control plane."""
    paths = {n["label"]: nid for nid, n in g.nodes.items() if n["kind"] == "file" and n["label"]}
    if not paths:
        return frozenset()
    try:
        out = subprocess.run(["git", "-C", str(root), "check-ignore", "--stdin"], input="\n".join(sorted(paths)) + "\n",
                             capture_output=True, text=True, timeout=GIT_TIMEOUT_S, check=False)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return frozenset()  # no git to ask: every presence is compared, which errs toward showing more
    if out.returncode not in (0, 1):  # 1: nothing ignored
        return frozenset()
    return frozenset(paths[p] for p in out.stdout.splitlines() if p in paths)


def at(root: Path | str, ref: str) -> tuple[str, fgraph.Graph]:
    """The graph of the commit `ref` names, built from git objects and cached by commit."""
    root = Path(root).resolve()
    sha = commit_of(root, ref)
    key = (str(root), sha)
    hit = _CACHE.get(key)
    if hit is None:
        # the checkout's own atlas reads the base's files: one reader, and the
        # temporary directory never enters the import path
        fgraph._atlas(root)
        with tempfile.TemporaryDirectory(prefix="fleet-graph-base-") as tmp:
            _extract(root, sha, Path(tmp))
            hit = fgraph.build(tmp)
        while len(_CACHE) >= KEEP:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = hit
    return sha, hit
