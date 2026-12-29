#!/usr/bin/env python3
"""The space map: what every repository holds, by size, type and place, and what is worth cleaning up.

Constitution § 41 gives every repository a space budget. This module is what a person looks at to find
where the space went, and what an agent asks for the same answer (docs/SPACE-MAP.md):

  fleet(root)          every repository of the fleet on one page: files, bytes and lines by type, the size of
                       its git history, what is worth a review, and the files several repositories each keep
  repo(root, name)     one repository, file by file: size, type, lines, when it last changed and how often,
                       with the findings (RULES) that name the files behind them
  brief(doc, path)     the same document for one folder without the file list, for a terminal or an agent

  python3 -m fleetcore.space [repo] [--path FOLDER] [--rule RULE] [--limit N] [--json]   (tools/dash space)

What it reads is what is COMMITTED at each checkout's HEAD, from git's own objects: `ls-tree` for names,
sizes and content ids, `grep` for line counts and for the file names the text mentions, `log` for when each
file changed, `count-objects` for the history. Untracked and ignored files (node_modules, a build's output)
are on this machine and not in the repository, so they are not here. It writes nothing, reaches no network
and calls no model. A repository that is not checked out is `available: false` with the reason.

A finding is a question for a person and never a verdict. "Nothing here names this file" can be wrong (a
script may build the name, another repository may link to it), so § 41.4 asks for a search and a look
before anything is removed. The limits are `_data/fleet.yml` `space:`, read through fleetcore.settings.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import json
import os
import re
import subprocess
import sys
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import identity, settings, yamlio

FLEET_SCHEMA = "fleet-space/v1"
REPO_SCHEMA = "repo-space/v1"
ROOT_DEFAULT = Path(__file__).resolve().parents[2]
KB, MB = 1024, 1024 * 1024
TIMEOUT = 60       # seconds for one git command; the largest checkout answers its slowest in about one
WORKERS = 8
SHARED_ROWS = 60   # files several repositories hold, listed one by one; the groups carry the totals
LIMIT = 15

# The types, in the order every surface lists and colours them. The key is on the wire.
KINDS: dict[str, tuple[str, str]] = {
    "docs": ("Documents", "Markdown, plain text, PDF"),
    "code": ("Code", "source, scripts, styles, templates and notebooks"),
    "image": ("Images", "photos, screenshots, icons and drawings"),
    "data": ("Data and config", "JSON, YAML, CSV, settings and dotfiles"),
    "media": ("Audio, video, fonts", "sound, video and typefaces"),
    "binary": ("Archives and binaries", "zip, wasm, databases, models and compiled files"),
    "other": ("Other", "everything no rule here recognises"),
}
_EXT = {
    "docs": "md mdx markdown rst txt adoc org tex bib rtf pdf doc docx odt ppt pptx epub",
    "code": "py pyi ipynb js jsx mjs cjs ts tsx mts cts vue svelte astro rb erb rake gemspec go rs java kt kts scala "
            "swift m mm c h cc cpp cxx hpp hh cs fs vb php pl pm lua r jl dart ex exs erl clj hs ml gd gdshader tscn tres "
            "sh bash zsh fish ps1 psm1 bat cmd awk sed css scss sass less html htm xhtml liquid j2 jinja jinja2 njk hbs "
            "ejs tpl template sql graphql gql cypher jq proto tf tfvars hcl bicep nix cmake mk gradle groovy qml vim el sol wgsl "
            "glsl vert frag ru spi zpl dockerfile hook",
    "image": "png jpg jpeg gif webp avif svg ico icns bmp tif tiff heic psd xcf",
    "data": "json jsonl ndjson json5 jsonc yml yaml toml ini cfg conf config csv tsv xml plist properties env lock geojson "
            "webmanifest desktop service timer container network socket rules code-workspace code-snippets snap po pot ics log map "
            "uid import godot theme list mod sum kdl dockerignore gitkeep example sample",
    "media": "mp4 webm mov mkv avi mp3 wav ogg oga opus flac m4a aac mid midi woff woff2 ttf otf eot",
    "binary": "zip gz tgz tar bz2 xz zst 7z rar jar war whl vsix crx apk ipa dmg iso exe msi dll so dylib a o obj lib bin "
              "dat wasm pyc class db sqlite sqlite3 duckdb parquet pkl npy npz onnx pt pth safetensors gguf h5 pck swf",
}
KIND_OF_EXT = {ext: kind for kind, exts in _EXT.items() for ext in exts.split()}
KIND_OF_NAME = {
    **dict.fromkeys(("readme", "license", "licence", "copying", "notice", "authors", "contributors", "changelog", "codeowners"), "docs"),
    **dict.fromkeys(("makefile", "dockerfile", "containerfile", "gemfile", "rakefile", "justfile", "vagrantfile", "procfile",
                     "brewfile", "jenkinsfile"), "code"),
    **dict.fromkeys(("cname", "version", "py.typed"), "data"),
}
# Source a person reads and splits. HTML and data are left out of the long-file rule: a long page is usually written by a tool.
SPLITTABLE = frozenset("py js jsx mjs cjs ts tsx mts cts vue svelte rb go rs java kt scala swift c cc cpp cxx h hpp cs php pl "
                       "lua r jl dart ex exs gd sh bash zsh ps1 css scss sass less sql".split())

# Files that look like a tool made them or another project wrote them. The first group is what the finding is filed under.
BUILT = re.compile(
    r"^(?P<dir>(?:.*/)?(?:node_modules|bower_components|dist|__pycache__|\.next|\.nuxt|\.vercel/output|\.turbo|htmlcov|"
    r"site-packages|\.venv|venv|_site|vendor|third_party|\.pytest_cache|\.ruff_cache|\.mypy_cache))/"
    r"|(?:^|/)[^/]+\.(?:min|bundle)\.(?:js|css|mjs)$|\.(?:js|css|mjs|ts)\.map$|\.py[co]$|(?:^|/)(?:\.DS_Store|Thumbs\.db)$")
GENERATED = r"(@generated|do not edit|don't edit|never edit|auto-?generated|generated by|generated from)"
DENSE = 200        # bytes a line on average: code nobody typed, so a bundler or a minifier wrote it
HEAD_LINES = 12    # a file that says it is generated says so in its first lines
ASSET_EXT = _EXT["image"].split() + _EXT["media"].split()
# File names the text mentions, for the unnamed-file rule. One pattern in one pass, whatever the number of files.
NAMED = r"[A-Za-z0-9_.@%+~-]+\.(" + "|".join(sorted(ASSET_EXT)) + ")"
NAME_TAIL = re.compile(r"[a-z0-9_.@%+~-]+$")

# What a visual test compares with: its runner finds the picture by the folder, so no text names it.
BASELINE = re.compile(r"(?:-snapshots|__image_snapshots__|__screenshots__)/")

# rule -> what it says, why it matters and what to do, the certain before the inferred: a file that several rules name
# counts under the first (`flagged`). `law` rules are § 41's own limits: `space.defaults` holds their
# level, and the files § 41.9 exempts are left out of them. The others are what the map points out.
RULES: dict[str, dict] = {
    "large-file": {
        "family": "bloat", "title": "Files over the size limit", "law": "committed_file",
        "why": "Every clone downloads it, and history keeps each version of it.",
        "fix": "Compress it, keep it outside git (a release asset, a package, a download step), or list it in .github/lint-exclude with a reason."},
    "heavy-image": {
        "family": "bloat", "title": "Images over the image limit", "law": "image",
        "why": "A photo or a painted picture saved as PNG takes several times the space of the same picture as JPEG or WebP.",
        "fix": "Save it as JPEG, WebP or AVIF at the size it is shown, and change the tool that made it so the next one is right (§ 41.3)."},
    "copy": {
        "family": "bloat", "title": "The same content committed more than once",
        "why": "Copies drift apart: the next edit reaches one of them.",
        "fix": "Keep one and point the others at it. A copy a build needs can be made by the build."},
    "built": {
        "family": "bloat", "title": "Looks built or vendored",
        "why": "A build's output and another project's code add noise to every search, review and clone.",
        "fix": "Build or install it instead, and add the folder to .gitignore. Keep it when the repository serves it as it is."},
    "unnamed-file": {
        "family": "bloat", "title": "Not mentioned anywhere in the repository", "law": "unused_files",
        "why": "No committed text has the name of this image, sound, video or font, so it may be left over, or loaded by its folder.",
        "fix": "Check for code that reads the whole folder, the built output and the repositories that link here. Then open the file and remove it, or add it to unused_files.keep (§ 41.4)."},
    "history": {
        "family": "bloat", "title": "Git history far larger than the files",
        "why": "Large files that were removed or replaced are still in every full clone.",
        "fix": "Clone with --filter=blob:none. Rewriting history needs Amr's approval for that repository (§ 41.7)."},
    "crowded-folder": {
        "family": "organize", "title": "Folders with many code files side by side",
        "why": "A long flat folder hides which files belong together.",
        "fix": "Group the files that change together into subfolders, in a change that only moves them."},
    "long-file": {
        "family": "organize", "title": "Long source files",
        "why": "A file this long usually holds several concerns, and every change to it risks a conflict.",
        "fix": "Split it along the concerns it holds. A generated file needs a line at its top that says so."},
    "deep-path": {
        "family": "organize", "title": "Files deep in the tree",
        "why": "A deep path is hard to find, to type and to link.",
        "fix": "Lift the folder that adds no meaning on the way down."},
}
LEVELS = ("off", "warn", "error")


class Unavailable(Exception):
    """The repository cannot be read here; the message says why."""


@dataclass(frozen=True)
class File:
    path: str
    bytes: int
    kind: str
    sha: str
    lines: int | None = None      # None: not text (or empty)
    changed: int | None = None    # the last commit that touched it, epoch seconds; None in a shallow clone
    commits: int = 0

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    @property
    def folder(self) -> str:
        return self.path.rpartition("/")[0]


@dataclass(frozen=True)
class Scan:
    """What git says about one checkout's HEAD."""
    head: str
    committed_at: int | None
    files: tuple[File, ...]
    named: frozenset[str]         # lower-case names of assets the text mentions
    generated: frozenset[str]     # long files that say at their top that a tool wrote them
    exclude: tuple[str, ...]      # .github/lint-exclude, one expression per line
    history: int                  # bytes of git objects
    commits: int
    shallow: bool


@dataclass(frozen=True)
class Limits:
    """`space:` as it applies to one repository."""
    file_kb: int
    image_kb: int
    keep: tuple[str, ...]
    level: dict[str, str]
    review: dict[str, int]
    override: str = ""            # the reason this repository has values of its own
    archived: bool = False

    def key(self) -> str:
        return json.dumps(self.__dict__, sort_keys=True, default=list)


@dataclass
class Row:
    """A repository of the registry, or the hub."""
    name: str
    nwo: str
    path: Path
    branch: str = "main"
    category: str = ""
    status: str = ""
    submodule: str = ""
    hub: bool = False
    extra: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- #
# reading one checkout
# --------------------------------------------------------------------------- #
def _git(repo: Path, *args: str, ok: tuple[int, ...] = (0,)) -> str:
    """One git read. The hub sets submodule.recurse, which would send `grep` into every submodule, so it is off here,
    and the C locale is what keeps a one-pass search of a large tree under a second."""
    env = {**os.environ, "LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0"}
    cmd = ["git", "-C", str(repo), "-c", "submodule.recurse=false", "-c", "core.quotePath=false", *args]
    try:
        r = subprocess.run(cmd, capture_output=True, env=env, timeout=TIMEOUT, check=False)
    except subprocess.TimeoutExpired as exc:
        raise Unavailable(f"git {args[0]} did not answer within {TIMEOUT} s") from exc
    except OSError as exc:
        raise Unavailable(f"git could not start: {exc.strerror or exc}") from exc
    if r.returncode not in ok:
        said = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise Unavailable(said[0][:300] if said else f"git {args[0]} exited {r.returncode}")
    return r.stdout.decode("utf-8", "replace")


def head_of(repo: Path) -> str:
    """The commit checked out at `repo`. An uninitialised submodule is an empty folder, where git would answer for the
    repository above it, so the folder's own .git is asked for first."""
    if not (repo / ".git").exists():
        raise Unavailable("not checked out here")
    return _git(repo, "rev-parse", "HEAD").strip()


def kind_of(path: str, executable: bool = False) -> str:
    """A file's type from its name. Without an extension, a file with the executable bit is a script."""
    name = path.rsplit("/", 1)[-1].lower()
    stem, dot, ext = name.rpartition(".")
    if dot and stem and ext in KIND_OF_EXT:
        return KIND_OF_EXT[ext]
    if (known := KIND_OF_NAME.get(name) or KIND_OF_NAME.get(name.split(".")[0])) is not None:
        return known
    if name.startswith("."):
        return KIND_OF_EXT.get(ext, "data") if ext else "data"
    return "code" if executable else "other"


def scan(repo: Path, long_lines: int = 1500) -> Scan:
    """Read everything the map needs from `repo` at HEAD, in five git commands and two small ones."""
    head = head_of(repo)
    shallow = _git(repo, "rev-parse", "--is-shallow-repository").strip() == "true"

    lines: dict[str, int] = {}
    for row in _git(repo, "grep", "-I", "-c", "", head, ok=(0, 1)).splitlines():
        path, _, n = row[len(head) + 1:].rpartition(":")
        if n.isdigit():
            lines[path] = int(n)
    named = {n.lower() for n in _git(repo, "grep", "-h", "-o", "-I", "-i", "-E", NAMED, head, ok=(0, 1)).split("\n") if n}

    changed: dict[str, int] = {}
    commits: Counter[str] = Counter()
    total, when = 0, None
    for row in _git(repo, "log", "--format=%x01%ct", "--name-only", "--no-renames", head).split("\n"):
        if row.startswith("\x01"):
            total, when = total + 1, int(row[1:])
        elif row:
            changed.setdefault(row, when)     # the log runs newest first
            commits[row] += 1

    files, long_ones = [], []
    for rec in _git(repo, "ls-tree", "-r", "-l", "-z", head).split("\0"):
        meta, tab, path = rec.partition("\t")
        if not tab:
            continue
        mode, what, sha, size = meta.split()
        if what != "blob":                    # a submodule is a commit, not content of this repository
            continue
        f = File(path=path, bytes=int(size), sha=sha, kind=kind_of(path, mode == "100755"), lines=lines.get(path),
                 changed=None if shallow else changed.get(path), commits=0 if shallow else commits.get(path, 0))
        files.append(f)
        if _splittable(f) and (f.lines or 0) > long_lines:
            long_ones.append(path)

    generated: set[str] = set()
    if long_ones:
        for row in _git(repo, "grep", "-n", "-I", "-i", "-E", GENERATED, head, "--",
                        *(f":(literal){p}" for p in long_ones), ok=(0, 1)).splitlines():
            m = re.match(r"(.*?):(\d+):", row[len(head) + 1:])
            if m and int(m[2]) <= HEAD_LINES:
                generated.add(m[1])

    size = dict(r.split(": ", 1) for r in _git(repo, "count-objects", "-v").splitlines() if ": " in r)
    at = _git(repo, "log", "-1", "--format=%ct", head).strip()
    exclude: tuple[str, ...] = ()
    if any(f.path == ".github/lint-exclude" for f in files):
        exclude = tuple(x.strip() for x in _git(repo, "show", f"{head}:.github/lint-exclude").splitlines()
                        if x.strip() and not x.lstrip().startswith("#"))
    return Scan(head=head, committed_at=int(at) if at.isdigit() else None, files=tuple(files), named=frozenset(named),
                generated=frozenset(generated), exclude=exclude, commits=total, shallow=shallow,
                history=(int(size.get("size", 0)) + int(size.get("size-pack", 0))) * KB)


def _built(f: File) -> str:
    """The folder or file a build or another project put here, or '' for a file a person wrote. A bundle with an
    ordinary name is known by its lines: no one types two hundred characters to each."""
    if m := BUILT.search(f.path):
        return m["dir"] or f.path
    dense = f.lines and f.bytes >= 20 * KB and f.bytes / f.lines > DENSE and _ext(f.path) in SPLITTABLE
    return f.path if dense else ""


def _ext(path: str) -> str:
    return path.rsplit("/", 1)[-1].rpartition(".")[2].lower()


def _splittable(f: File) -> bool:
    """Source a person wrote and could split: not a build's output, not a minified file."""
    if _built(f):
        return False
    return _ext(f.path) in SPLITTABLE if "." in f.name.lstrip(".") else f.kind == "code"


# --------------------------------------------------------------------------- #
# the limits
# --------------------------------------------------------------------------- #
def limits(s: settings.Settings, repo: str = "", status: str = "", today: dt.date | None = None) -> Limits:
    """`space:` for one repository: the defaults, then its override, option by option (§ 41.2). An override whose
    `until` has passed no longer applies. A value the reader cannot use falls back to the committed schema's default."""
    over = s.get("space.overrides")
    mine = over.get(repo) if isinstance(over, dict) else None
    mine = mine if isinstance(mine, dict) else {}
    until = mine.get("until")
    if until is not None:
        try:
            until = until if isinstance(until, dt.date) else dt.date.fromisoformat(str(until))
        except ValueError:
            until = dt.date.min               # not a date: an end nobody can read has passed
        if until < (today or dt.date.today()):
            mine = {}

    def get(option: str, key: str, good):
        block = mine.get(option)
        for value in ((block.get(key) if isinstance(block, dict) else None), s.get(f"space.defaults.{option}.{key}")):
            if value is not None and good(value):
                return value
        return settings.default(f"space.defaults.{option}.{key}")

    def count(v) -> bool:
        return isinstance(v, int) and not isinstance(v, bool) and v >= 0

    review = {}
    for key in ("copy_min_kb", "unnamed_min_kb", "folder_files", "folder_depth", "file_lines", "history_ratio", "history_min_mb"):
        value = s.get(f"space.review.{key}")
        review[key] = value if count(value) else settings.default(f"space.review.{key}")
    # `off` without quotes is false in YAML 1.1; it means the word.
    level = {o: get(o, "level", lambda v: v is False or v in LEVELS) or "off" for o in ("committed_file", "image", "unused_files")}
    return Limits(file_kb=get("committed_file", "max_kb", count), image_kb=get("image", "max_kb", count),
                  keep=tuple(str(p) for p in get("unused_files", "keep", lambda v: isinstance(v, list)) or ()),
                  level=level, review=review, override=str(mine.get("reason") or "") if mine else "", archived=status == "archived")


# --------------------------------------------------------------------------- #
# the findings
# --------------------------------------------------------------------------- #
def _exempt(patterns: tuple[str, ...]):
    """`.github/lint-exclude`: each line is an expression that matches the whole path. One that does not compile is
    the lint kit's to report, so it exempts nothing here."""
    compiled = []
    for p in patterns:
        try:
            compiled.append(re.compile(p))
        except re.error:
            continue
    return lambda path: any(rx.fullmatch(path) for rx in compiled)


def findings(sc: Scan, lim: Limits) -> list[dict]:
    """Every rule that has something to say, in RULES' order. Each item names a path, what it costs in bytes (what a
    review could free, never a promise) and the number behind it. An archived repository is exempt (§ 41.9)."""
    if lim.archived:
        return []
    exempt = _exempt(sc.exclude)
    rv = lim.review
    got: dict[str, list[dict]] = defaultdict(list)
    built: dict[str, list[File]] = defaultdict(list)
    by_sha: dict[str, list[File]] = defaultdict(list)
    crowded: dict[str, list[File]] = defaultdict(list)
    deep: dict[str, list[File]] = defaultdict(list)

    for f in sc.files:
        made = _built(f)
        if made:
            built[made].append(f)
        elif f.kind == "code":
            crowded[f.folder].append(f)
        if f.bytes >= rv["copy_min_kb"] * KB and f.bytes:
            by_sha[f.sha].append(f)
        if f.path.count("/") > rv["folder_depth"] and not made:
            deep["/".join(f.path.split("/")[:rv["folder_depth"]])].append(f)
        if (f.lines or 0) > rv["file_lines"] and _splittable(f) and f.path not in sc.generated and not exempt(f.path):
            got["long-file"].append({"path": f.path, "bytes": f.bytes, "lines": f.lines})
        if exempt(f.path):
            continue
        if f.kind == "image" and f.bytes > lim.image_kb * KB:
            got["heavy-image"].append({"path": f.path, "bytes": f.bytes})
        elif f.bytes > lim.file_kb * KB:      # an image over both limits is one finding, the one that says what to do
            got["large-file"].append({"path": f.path, "bytes": f.bytes})
        if f.kind in ("image", "media") and f.bytes >= rv["unnamed_min_kb"] * KB and not made and not BASELINE.search(f.path) \
                and _tail(f.name) not in sc.named and not any(fnmatch.fnmatchcase(f.path, p) for p in lim.keep):
            got["unnamed-file"].append({"path": f.path, "bytes": f.bytes})

    for group in by_sha.values():
        if len(group) > 1:
            first, *rest = sorted(group, key=lambda f: (f.path.count("/"), len(f.path), f.path))
            got["copy"].append({"path": first.path, "bytes": sum(f.bytes for f in rest), "others": [f.path for f in rest]})
    for where, group in built.items():
        if any(f.bytes for f in group):       # a folder kept with an empty .gitkeep holds nothing yet
            got["built"].append({"path": where, "bytes": sum(f.bytes for f in group), "files": len(group), "folder": where != group[0].path})
    for where, group in crowded.items():
        if len(group) > rv["folder_files"]:
            got["crowded-folder"].append({"path": where, "bytes": sum(f.bytes for f in group), "files": len(group), "folder": True})
    for where, group in deep.items():
        got["deep-path"].append({"path": where, "bytes": sum(f.bytes for f in group), "files": len(group), "folder": True,
                                 "levels": max(f.path.count("/") for f in group)})
    held = sum(f.bytes for f in sc.files)
    if sc.history >= rv["history_min_mb"] * MB and sc.history > rv["history_ratio"] * held:
        got["history"].append({"path": "", "bytes": sc.history, "folder": True, "times": round(sc.history / max(held, 1), 1)})

    out = []
    for rule, spec in RULES.items():
        level = lim.level.get(spec.get("law", ""), "warn" if spec["family"] == "bloat" else "info")
        items = sorted(got.get(rule, []), key=lambda i: (-(i.get("lines") or 0), -i["bytes"], i["path"]))
        if items and level != "off":
            out.append({"rule": rule, "family": spec["family"], "level": level, "count": len(items),
                        "bytes": sum(i["bytes"] for i in items), "items": items})
    return out


def _tail(name: str) -> str:
    """The part of a file name the text search can see: a name with a space in it is found by what follows the space."""
    m = NAME_TAIL.search(name.lower())
    return m[0] if m else name.lower()


def flagged(sc: Scan, found: list[dict]) -> dict[str, str]:
    """The files a bloat finding is about, each with the first rule that names it, so a sum counts a file once. The
    original of a set of copies is not one of them, and history is no file."""
    out: dict[str, str] = {}
    for f in found:
        if f["family"] != "bloat" or f["rule"] == "history":
            continue
        for item in f["items"]:
            if f["rule"] == "copy":
                paths = item["others"]
            elif item.get("folder"):
                paths = [x.path for x in sc.files if x.path.startswith(item["path"] + "/")]
            else:
                paths = [item["path"]]
            for path in paths:
                out.setdefault(path, f["rule"])
    return out


# --------------------------------------------------------------------------- #
# the documents
# --------------------------------------------------------------------------- #
def rows(root: Path) -> list[Row]:
    """The hub, then every repository of the registry, in the registry's order."""
    root = Path(root)
    who = identity.resolve(root, env={})
    out = [Row(name=who.repo.split("/")[-1] if who.repo else root.name, nwo=who.repo or "", path=root, hub=True, category="dash", status="active")]
    path = root / "_data" / "projects.yml"
    registry = (yamlio.load(path) or []) if path.is_file() else []
    for p in registry if isinstance(registry, list) else []:
        if not isinstance(p, dict) or not p.get("name"):
            continue
        sub = str(p.get("submodule_path") or "")
        m = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", str(p.get("repo_url") or ""))
        nwo = m[1] if m else ""
        if nwo and nwo == out[0].nwo:
            continue                          # the hub's own registry entry is the row above
        out.append(Row(name=str(p["name"]), nwo=nwo, path=root / sub if sub else root / "projects" / str(p["name"]), submodule=sub,
                       branch=str(p.get("branch") or "main"), category=str(p.get("category") or ""), status=str(p.get("status") or "")))
    return out


_SCANS: dict[str, tuple[str, int, Scan]] = {}
_LOCK = threading.Lock()


def scanned(repo: Path, long_lines: int) -> Scan:
    """`scan`, kept for as long as the checkout stays on the same commit: what a commit holds never changes."""
    key, head = str(repo.resolve()), head_of(repo)
    with _LOCK:
        hit = _SCANS.get(key)
    if hit and hit[0] == head and hit[1] == long_lines:
        return hit[2]
    sc = scan(repo, long_lines)
    with _LOCK:
        _SCANS[key] = (sc.head, long_lines, sc)
    return sc


def totals(files) -> dict:
    """Files, bytes and lines, all together and by type (the types that are there, in KINDS' order)."""
    by: dict[str, dict] = {}
    for f in files:
        k = by.setdefault(f.kind, {"files": 0, "bytes": 0, "lines": 0})
        k["files"] += 1
        k["bytes"] += f.bytes
        k["lines"] += f.lines or 0
    return {**{m: sum(k[m] for k in by.values()) for m in ("files", "bytes", "lines")},
            "kinds": {k: by[k] for k in KINDS if k in by}}


def _iso(epoch: int | None) -> str | None:
    return dt.datetime.fromtimestamp(epoch, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if epoch else None


def _head(row: Row) -> dict:
    return {"name": row.name, "nwo": row.nwo, "category": row.category, "status": row.status, "path": row.submodule or ".",
            "branch": row.branch, "hub": row.hub}


def _facts(row: Row, sc: Scan, lim: Limits, found: list[dict]) -> dict:
    marked = flagged(sc, found)
    return {**_head(row), "available": True, "head": sc.head, "committed_at": _iso(sc.committed_at), **totals(sc.files),
            "history_bytes": sc.history, "commits": sc.commits, "shallow": sc.shallow,
            "review": {"files": len(marked), "bytes": sum(f.bytes for f in sc.files if f.path in marked)},
            "exempt": "archived" if lim.archived else ""}


def rules_doc() -> dict:
    return {k: {x: v[x] for x in ("family", "title", "why", "fix")} | {"law": bool(v.get("law"))} for k, v in RULES.items()}


def _limits_doc(lim: Limits) -> dict:
    return {"committed_file_kb": lim.file_kb, "image_kb": lim.image_kb, "keep": list(lim.keep), "levels": lim.level,
            "review": lim.review, "override": lim.override}


def _kinds_doc() -> list[dict]:
    return [{"id": k, "label": label, "holds": holds} for k, (label, holds) in KINDS.items()]


def shared(scans: list[tuple[str, Scan]], min_bytes: int) -> dict:
    """The files more than one repository commits byte for byte: every repository but one could take it from the other.
    `groups` adds them up by the set of repositories that share them, which is where a common home would pay."""
    where: dict[str, dict[str, str]] = defaultdict(dict)
    size: dict[str, int] = {}
    for name, sc in scans:
        for f in sc.files:
            if f.bytes >= max(min_bytes, 1):
                where[f.sha].setdefault(name, f.path)
                size[f.sha] = f.bytes
    items = [{"bytes": size[sha], "extra": size[sha] * (len(at) - 1), "where": [{"repo": r, "path": p} for r, p in at.items()]}
             for sha, at in where.items() if len(at) > 1]
    items.sort(key=lambda i: (-i["extra"], i["where"][0]["path"]))
    groups: dict[tuple[str, ...], dict] = {}
    for i in items:
        g = groups.setdefault(tuple(sorted(w["repo"] for w in i["where"])), {"files": 0, "extra": 0, "example": i["where"][0]["path"]})
        g["files"] += 1
        g["extra"] += i["extra"]
    return {"files": len(items), "extra": sum(i["extra"] for i in items), "items": items[:SHARED_ROWS],
            "groups": [{"repos": list(k), **v} for k, v in sorted(groups.items(), key=lambda kv: (-kv[1]["extra"], kv[0]))]}


def fleet(root: Path | str = ROOT_DEFAULT) -> dict:
    """Every repository of the instance at `root`, largest first, and what they hold in common."""
    root = Path(root)
    s = settings.load(root)
    all_rows = rows(root)

    def one(row: Row) -> tuple[dict, Scan | None]:
        lim = limits(s, row.name, row.status)
        try:
            sc = scanned(row.path, lim.review["file_lines"])
        except Unavailable as exc:
            return {**_head(row), "available": False, "reason": str(exc)}, None
        found = findings(sc, lim)
        doc = _facts(row, sc, lim, found)
        first = flagged(sc, found)            # `once` is what the finding adds to `review`: no file counted under two
        once: dict[str, dict] = defaultdict(lambda: {"files": 0, "bytes": 0})
        for f in sc.files:
            if f.path in first:
                once[first[f.path]]["files"] += 1
                once[first[f.path]]["bytes"] += f.bytes
        doc["findings"] = {f["rule"]: {"count": f["count"], "bytes": f["bytes"], "level": f["level"], "once": once[f["rule"]]} for f in found}
        return doc, sc

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        got = list(pool.map(one, all_rows))
    here = [d for d, sc in got if sc]
    here.sort(key=lambda d: (-d["bytes"], d["name"]))
    base = limits(s)
    kinds = {k: {m: sum(d["kinds"].get(k, {}).get(m, 0) for d in here) for m in ("files", "bytes", "lines")} for k in KINDS}
    return {"schema": FLEET_SCHEMA, "read_at": _iso(int(dt.datetime.now(dt.timezone.utc).timestamp())), "kinds": _kinds_doc(),
            "rules": rules_doc(), "limits": _limits_doc(base), "repos": here,
            "absent": [d for d, sc in got if not sc],
            "totals": {**{m: sum(d[m] for d in here) for m in ("files", "bytes", "lines", "history_bytes")},
                       "repos": len(here), "kinds": {k: v for k, v in kinds.items() if v["files"]},
                       "review": {m: sum(d["review"][m] for d in here) for m in ("files", "bytes")}},
            "shared": shared([(d["name"], sc) for d, sc in got if sc], base.review["copy_min_kb"] * KB)}


FILE_COLUMNS = ("path", "bytes", "kind", "lines", "changed", "commits")


def repo(root: Path | str, name: str) -> dict:
    """One repository, file by file. `files` is a table (`file_columns` names its columns) because a large repository
    has nine thousand of them. Raises KeyError for a name the registry does not have."""
    root = Path(root)
    row = next((r for r in rows(root) if name.lower() in (r.name.lower(), r.nwo.lower())), None)
    if row is None:
        raise KeyError(f"{name} is not a repository of this fleet")
    s = settings.load(root)
    lim = limits(s, row.name, row.status)
    head = {"schema": REPO_SCHEMA, "kinds_order": _kinds_doc(), "rules": rules_doc(), "limits": _limits_doc(lim)}
    try:
        sc = scanned(row.path, lim.review["file_lines"])
    except Unavailable as exc:
        return {**head, **_head(row), "available": False, "reason": str(exc)}
    found = findings(sc, lim)
    return {**head, **_facts(row, sc, lim, found), "findings": found, "file_columns": list(FILE_COLUMNS),
            "files_table": [[f.path, f.bytes, f.kind, f.lines, f.changed, f.commits] for f in sorted(sc.files, key=lambda f: f.path)]}


def _inside(path: str, folder: str) -> bool:
    return not folder or path == folder or path.startswith(folder + "/")


def brief(doc: dict, path: str = "", rule: str = "", limit: int = LIMIT) -> dict:
    """A repository document for one folder (`path`, the whole repository when empty): its totals, the folders and files
    directly in it, its largest files, and the findings inside it with `limit` items each. Raises KeyError for a path
    the repository does not have and ValueError for a rule there is no such thing as."""
    if rule and rule not in RULES:
        raise ValueError(f"rule must be one of {', '.join(RULES)}")
    limit = max(1, min(int(limit), 200))
    out = {k: v for k, v in doc.items() if k not in ("files_table", "file_columns", "kinds_order", "rules", "findings")}
    if not doc.get("available"):
        return out
    path = path.strip("/")
    files = [File(path=r[0], bytes=r[1], kind=r[2], sha="", lines=r[3], changed=r[4], commits=r[5])
             for r in doc["files_table"] if _inside(r[0], path)]
    if path and not files:
        raise KeyError(f"{doc['name']} has no folder or file {path}")
    down = len(path) + 1 if path else 0
    children: dict[str, list[File]] = defaultdict(list)
    for f in files:
        head, slash, _ = f.path[down:].partition("/")
        children[head + slash].append(f)
    inside = [{"name": n or path, **totals(fs)} for n, fs in children.items()]
    inside.sort(key=lambda c: (-c["bytes"], c["name"]))
    found = []
    for f in doc["findings"]:
        if rule and f["rule"] != rule:
            continue
        items = [i for i in f["items"] if _inside(i["path"], path) or any(_inside(o, path) for o in i.get("others", ()))]
        if items:
            spec = RULES[f["rule"]]
            found.append({"rule": f["rule"], "title": spec["title"], "fix": spec["fix"], "family": f["family"], "level": f["level"],
                          "count": len(items), "bytes": sum(i["bytes"] for i in items), "items": items[:limit]})
    return {**out, **totals(files), "folder": path, "inside": inside[:limit], "inside_count": len(inside),
            "largest": [{"path": f.path, "bytes": f.bytes, "kind": f.kind, "lines": f.lines, "changed": _iso(f.changed)}
                        for f in sorted(files, key=lambda f: (-f.bytes, f.path))[:limit]],
            "findings": found}


def compact(doc: dict, limit: int = LIMIT) -> dict:
    """The fleet document as a page of an agent's context: a line for each repository, and the largest shared groups."""
    limit = max(1, min(int(limit), 200))

    def line(d: dict) -> dict:
        kind, top = mostly(d)
        return {"name": d["name"], "files": d["files"], "bytes": d["bytes"], "mostly": f"{kind} {top}%", "history_bytes": d["history_bytes"],
                "review": d["review"], "findings": {k: v["count"] for k, v in d["findings"].items()}}

    return {"schema": doc["schema"], "read_at": doc["read_at"], "limits": doc["limits"], "totals": doc["totals"],
            "repos": [line(d) for d in doc["repos"][:limit]], "repo_count": len(doc["repos"]),
            "absent": {d["name"]: d["reason"] for d in doc["absent"]},
            "shared": {"files": doc["shared"]["files"], "extra": doc["shared"]["extra"], "groups": doc["shared"]["groups"][:8]},
            "rules": {k: v["title"] for k, v in RULES.items()}}


def mostly(d: dict) -> tuple[str, int]:
    """The type that takes the most of a repository's bytes, and its share in percent."""
    kind, held = max(d["kinds"].items(), key=lambda kv: kv[1]["bytes"], default=("other", {"bytes": 0}))
    return kind, round(100 * held["bytes"] / d["bytes"]) if d["bytes"] else 0


def view(root: Path | str = ROOT_DEFAULT, repo_name: str = "", path: str = "", rule: str = "", limit: int = 0) -> dict:
    """What an agent asks for: the fleet as `compact`, or one repository (or one folder of it) as `brief`. `limit` left
    at 0 is every repository for the fleet and LIMIT rows a list for one."""
    if repo_name:
        return brief(repo(root, repo_name), path, rule, limit or LIMIT)
    if path or rule:
        raise ValueError("a path or a rule needs a repo")
    return compact(fleet(root), limit or 200)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def size(n: int) -> str:
    """Bytes as a person reads them, in units of 1,024: 512 B · 9.4 KB · 126 MB · 1.4 GB."""
    value = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1000 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" or value >= 100 else f"{value:.1f} {unit}"
        value /= KB
    return f"{n} B"


def _count(n: int, noun: str) -> str:
    return f"{n:,} {noun}{'' if n == 1 else 's'}"


def _print_fleet(doc: dict, limit: int) -> None:
    t = doc["totals"]
    print(f"{t['repos']} repositories · {size(t['bytes'])} in {t['files']:,} files · {size(t['history_bytes'])} of git history · "
          f"{size(t['review']['bytes'])} in {t['review']['files']:,} files to review\n")
    print(f"{'repository':26} {'files':>7} {'size':>9} {'history':>9} {'to review':>10}  mostly")
    for d in doc["repos"][:limit]:
        kind, share = mostly(d)
        print(f"{d['name'][:26]:26} {d['files']:>7,} {size(d['bytes']):>9} {size(d['history_bytes']):>9} {size(d['review']['bytes']):>10}  "
              f"{KINDS[kind][0].lower()} {share}%")
    if len(doc["repos"]) > limit:
        print(f"… {len(doc['repos']) - limit} more (--limit)")
    for d in doc["absent"]:
        print(f"{d['name'][:26]:26} {d['reason']}")
    sh = doc["shared"]
    print(f"\nThe same file in several repositories: {sh['files']:,} files, {size(sh['extra'])} beyond the first copy")
    for g in sh["groups"][:5]:
        print(f"  {size(g['extra']):>9}  {_count(g['files'], 'file'):>9}  {', '.join(g['repos'][:4])}{' …' if len(g['repos']) > 4 else ''}")


def _print_repo(doc: dict) -> None:
    where = f"{doc['name']}{'/' + doc['folder'] if doc['folder'] else ''}"
    print(f"{where} @ {doc['head'][:9]} · {size(doc['bytes'])} in {doc['files']:,} files · {doc['lines']:,} lines · "
          f"git history {size(doc['history_bytes'])}\n")
    for c in doc["inside"]:
        kinds = ", ".join(f"{KINDS[k][0].lower()} {size(v['bytes'])}" for k, v in sorted(c["kinds"].items(), key=lambda kv: -kv[1]["bytes"])[:2])
        print(f"{size(c['bytes']):>9} {c['files']:>6,} files  {c['name']:32} {kinds}")
    if doc["inside_count"] > len(doc["inside"]):
        print(f"{'':>9} … {doc['inside_count'] - len(doc['inside'])} more (--limit)")
    if doc.get("exempt"):
        print("\nArchived, so § 41 exempts it: nothing is reported for review.")
    for f in doc["findings"]:
        print(f"\n{f['title']} [{f['rule']}, {f['level']}]: {f['count']:,} · {size(f['bytes'])}\n  {f['fix']}")
        for i in f["items"]:
            note = f"{i['lines']:,} lines" if i.get("lines") else _count(i["files"], "file") if i.get("folder") and i.get("files") else \
                f"{i['times']}× the files" if i.get("times") else f"also {', '.join(i['others'][:2])}{' …' if len(i['others']) > 2 else ''}" if i.get("others") else ""
            print(f"  {size(i['bytes']):>9}  {i['path'] or '(git history)'}{'  — ' + note if note else ''}")
        if f["count"] > len(f["items"]):
            print(f"  {'':>9}  … {f['count'] - len(f['items'])} more (--limit)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dash space", description="What every repository holds, by size, type and place, and what is worth cleaning up "
                                                                "(constitution § 41; docs/SPACE-MAP.md). Reads the checkouts; writes nothing.")
    ap.add_argument("repo", nargs="?", default="", help="one repository by its registry name; the whole fleet when left out")
    ap.add_argument("--path", default="", help="one folder of that repository")
    ap.add_argument("--rule", default="", choices=["", *RULES], metavar="RULE", help="one finding: " + " · ".join(RULES))
    ap.add_argument("--limit", type=int, default=0, help=f"rows per list (default {LIMIT}; every repository for the fleet)")
    ap.add_argument("--root", default="", help="the instance to read (default: FLEET_HOME, else this checkout)")
    ap.add_argument("--json", action="store_true", help="the document instead of the text")
    a = ap.parse_args(argv)
    root = Path(a.root) if a.root else identity.home()
    try:
        if not a.repo and not a.json and not a.path and not a.rule:
            _print_fleet(fleet(root), a.limit or 200)
            return 0
        doc = view(root, a.repo, a.path, a.rule, a.limit)
    except (KeyError, ValueError) as exc:
        print(f"dash space: {exc.args[0] if exc.args else exc}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(doc, indent=2, ensure_ascii=False))
        return 0
    if not doc["available"]:
        print(f"dash space: {doc['name']}: {doc['reason']}", file=sys.stderr)
        return 1
    _print_repo(doc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
