#!/usr/bin/env python3
"""Format the lines a change touches, and only those: Prettier as a fix, not a review.

prettier.yml runs this on a pull request's changed files and pushes the result back to
the branch, so formatting is fixed by the formatter rather than reported for someone to
fix (docs/specs/QUALITY.md UPS-QA-01). It runs the repository's own pre-commit prettier
hook, so the pin, the arguments and .prettierignore are the ones a local commit uses.

It then keeps each place Prettier rewrote only when that place touches a line the change
added or changed since its merge base. A place that predates the change is put back: many
hand-written files on main are not Prettier-clean, and a whole-file rewrite would add
hundreds of unrelated lines to the pull request and conflict with every other pull
request that edits the file.

Keeping some places and not others is safe only when the result still formats to exactly
what Prettier wrote for the whole file, which shows that the kept places changed layout
and nothing else. A file that fails that check is put back as it was and named in the
summary.

Usage:
  python3 tools/prettier_fix.py fix --base origin/main [FILE ...]   # format your branch's lines
  python3 tools/prettier_fix.py skip-reason BRANCH                  # why CI must not push there

`fix` edits the working tree and commits nothing. With no FILE it takes every file that
differs from the merge base. Untracked files are not seen, because the changed lines come
from `git diff`. `skip-reason` prints why the job must not push to BRANCH, or nothing.
"""
from __future__ import annotations

import argparse
import codecs
import os
import re
import shlex
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

#: the repository's own hook, so CI formats exactly as a local commit would
FORMATTER = ("pre-commit", "run", "prettier", "--files")
#: `@@ -a,b +c,d @@`; an omitted count is 1
HUNK = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.M)
#: branches whose content a tool writes, beyond what jev ratify already counts as automation
TOOL_OWNED = ("release-please--", "wip/")
#: summary rows past this many are counted, not listed
ROWS = 200


class FixError(Exception):
    pass


def git(root: Path, *args: str) -> bytes:
    p = subprocess.run(["git", *args], cwd=root, capture_output=True)
    if p.returncode:
        raise FixError(f"git {' '.join(args)}: {p.stderr.decode(errors='replace').strip()}")
    return p.stdout


def split_lines(data: bytes) -> list[bytes]:
    """Lines as git counts them: each ends after a \\n, and a last line without one is kept."""
    parts = data.split(b"\n")
    lines = [p + b"\n" for p in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


@dataclass(frozen=True)
class Hunk:
    """One `-U0` hunk as 0-based slices: old[old:old+old_n] became new[new:new+new_n]."""
    old: int
    old_n: int
    new: int
    new_n: int

    @classmethod
    def parse(cls, m: re.Match) -> "Hunk":
        a, b = int(m[1]), int(m[2] if m[2] is not None else 1)
        c, d = int(m[3]), int(m[4] if m[4] is not None else 1)
        # With no lines on a side, `-U0` names the line AFTER which the change sits.
        return cls(a - 1 if b else a, b, c - 1 if d else c, d)

    def lines(self) -> list["Hunk"]:
        """A block rewritten line for line, as one hunk per line; any other block whole."""
        if self.old_n == self.new_n > 1:
            return [Hunk(self.old + i, 1, self.new + i, 1) for i in range(self.old_n)]
        return [self]

    def touches(self, lines: set[int]) -> bool:
        """Whether this hunk rewrites one of `lines` (1-based, in the old version), or,
        when it only inserts, sits right next to one."""
        if self.old_n:
            return any(n in lines for n in range(self.old + 1, self.old + self.old_n + 1))
        return self.old in lines or self.old + 1 in lines


def _unquote(raw: bytes) -> str:
    """A path as `git diff` prints it: C-quoted when it holds a quote, a backslash or a control byte."""
    if raw.startswith(b'"') and raw.endswith(b'"'):
        raw = codecs.escape_decode(raw[1:-1])[0]
    return raw.decode("utf-8", "surrogateescape")


def changed_lines(root: Path, base: str) -> dict[str, set[int]]:
    """{path: the 1-based lines of the working tree's version that differ from the merge base
    of `base` and HEAD}. A pure deletion marks the lines on both sides of it, since formatting
    there can change. Renames are followed, so a moved file counts only its edited lines."""
    mb = git(root, "merge-base", base, "HEAD").decode().strip()
    diff = git(root, "-c", "core.quotePath=false", "diff", "-U0", "--inter-hunk-context=0", "-M", "--no-color",
               "--no-ext-diff", "--no-relative", "--src-prefix=a/", "--dst-prefix=b/", mb, "--")
    out: dict[str, set[int]] = {}
    path = None
    for line in diff.split(b"\n"):
        if line.startswith(b"+++ "):
            target = line[4:].removesuffix(b"\t")  # git ends a name holding a space with a tab
            path = None if target == b"/dev/null" else _unquote(target)
            path = path[2:] if path and path.startswith("b/") else path
        elif path and line.startswith(b"@@"):
            m = HUNK.match(line)
            if m:
                h = Hunk.parse(m)
                out.setdefault(path, set()).update(
                    range(h.new + 1, h.new + h.new_n + 1) if h.new_n else (h.new, h.new + 1))
    return out


def rewrite_hunks(before: bytes, after: bytes) -> list[Hunk]:
    """The places the formatter rewrote, as git's `-U0` hunks between the two versions."""
    with tempfile.TemporaryDirectory() as tmp:
        a, b = Path(tmp, "a"), Path(tmp, "b")
        a.write_bytes(before)
        b.write_bytes(after)
        p = subprocess.run(["git", "diff", "--no-index", "--text", "-U0", "--inter-hunk-context=0", "--no-color",
                            "--no-ext-diff", "--", str(a), str(b)], capture_output=True)
    if p.returncode not in (0, 1):
        raise FixError(f"git diff --no-index: {p.stderr.decode(errors='replace').strip()}")
    return [Hunk.parse(m) for m in HUNK.finditer(p.stdout)]


def apply(before: bytes, after: bytes, hunks: list[Hunk]) -> bytes:
    """`before` with only these of the formatter's hunks applied."""
    old, new = split_lines(before), split_lines(after)
    for h in sorted(hunks, key=lambda h: h.old, reverse=True):
        old[h.old:h.old + h.old_n] = new[h.new:h.new + h.new_n]
    return b"".join(old)


def run_formatter(root: Path, formatter: list[str], files: list[str]) -> int:
    """Run the formatter over `files` in place; its output goes to this run's log."""
    if not files:
        return 0
    p = subprocess.run([*formatter, *files], cwd=root, capture_output=True, text=True, errors="replace")
    sys.stdout.write(p.stdout + p.stderr)
    sys.stdout.flush()
    return p.returncode


@dataclass
class Result:
    path: str
    places: int          # places Prettier would rewrite in the whole file
    fixed: int           # of them, the ones this change touched and that were kept
    note: str = ""


@dataclass
class Report:
    results: list[Result]
    formatter_rc: int
    rewrote_any: bool

    @property
    def fixed(self) -> list[Result]:
        return [r for r in self.results if r.fixed]


def fix(root: Path, base: str, files: list[str], formatter: list[str]) -> Report:
    changed = changed_lines(root, base)
    names = files or sorted(changed)
    names = [f for f in dict.fromkeys(names) if (root / f).is_file() and not (root / f).is_symlink()]
    before = {f: (root / f).read_bytes() for f in names}
    rc = run_formatter(root, formatter, names)
    after = {f: (root / f).read_bytes() for f in names}

    results: dict[str, Result] = {}
    # Two tries per file, finest first: the change's own lines (a block Prettier rewrote line
    # for line is split, so a hand-aligned neighbour keeps its alignment), then the whole blocks
    # those lines sit in (a re-indented list must move together).
    tries: dict[str, list[bytes]] = {}
    for f in names:
        if after[f] == before[f]:
            continue
        hunks = rewrite_hunks(before[f], after[f])
        if not hunks:
            (root / f).write_bytes(before[f])
            results[f] = Result(f, 0, 0, "the formatter changed it in a way git shows no lines for, so it was left")
            continue
        lines = changed.get(f, set())
        blocks = [h for h in hunks if h.touches(lines)]
        if not blocks:
            (root / f).write_bytes(before[f])
            results[f] = Result(f, len(hunks), 0, "every place predates this change")
            continue
        pieces = [p for h in hunks for p in h.lines()]
        own = [p for p in pieces if p.touches(lines)]
        results[f] = Result(f, len(hunks), len(blocks), "" if len(blocks) == len(hunks) else "the rest predate this change")
        if len(own) == len(pieces):
            continue                                       # the formatter's whole file stands
        cands = [apply(before[f], after[f], own)]
        # every block is the change's: then the second try is the formatter's own file
        coarse = after[f] if len(blocks) == len(hunks) else apply(before[f], after[f], blocks)
        tries[f] = cands + ([coarse] if coarse != cands[0] else [])

    # A partly formatted file must format to exactly what the whole file did, which shows the kept
    # places changed layout and nothing else. A file no try passes goes back as it was.
    while tries:
        for f, cands in tries.items():
            (root / f).write_bytes(cands[0])
        run_formatter(root, formatter, [f for f, cands in tries.items() if cands[0] != after[f]])
        retry: dict[str, list[bytes]] = {}
        for f, cands in tries.items():
            if (root / f).read_bytes() == after[f]:
                (root / f).write_bytes(cands[0])
            elif cands[1:]:
                retry[f] = cands[1:]
            else:
                (root / f).write_bytes(before[f])
                results[f].fixed = 0
                results[f].note = ("fixing only this change's lines would not format the same as the whole file, "
                                   "so it was left as it was")
        tries = retry
    ordered = [results[f] for f in names if f in results]
    return Report(ordered, rc, rewrote_any=any(after[f] != before[f] for f in names))


def summary(report: Report) -> str:
    fixed = report.fixed
    places = sum(r.fixed for r in fixed)
    head = "## Prettier\n\n"
    if not report.results:
        head += "Every changed file Prettier reads is already formatted."
        if report.formatter_rc and not report.rewrote_any:
            head += " The hook exited non-zero without rewriting anything (a file it cannot parse?); see the log."
        return head + "\n"
    head += (f"Formatted {places} place{'s' * (places != 1)} in {len(fixed)} file{'s' * (len(fixed) != 1)}, "
             "all on lines this change touched." if fixed else "Nothing to format on the lines this change touched.")
    left = [r for r in report.results if not r.fixed]
    if left:
        head += (f" {len(left)} file{'s' * (len(left) != 1)} keep{'s' * (len(left) == 1)} formatting that predates "
                 "this change; the next change to those lines formats them.")
    rows = ["| File | Places Prettier would rewrite | Fixed | Note |", "| --- | ---: | ---: | --- |"]
    rows += [f"| `{r.path}` | {r.places} | {r.fixed} | {r.note} |" for r in report.results[:ROWS]]
    if len(report.results) > ROWS:
        rows.append(f"| … and {len(report.results) - ROWS} more | | | |")
    return head + "\n\n" + "\n".join(rows) + "\n"


def skip_reason(root: Path, branch: str) -> str:
    """Why the job must not push a fix to `branch`, or "". A branch a bot or one of the hub's
    own jobs writes holds that writer's bytes, and some prove their diff is exactly their plan
    (the JEV ratify guard), so the definition is jev ratify's own automation set: the record
    branch, every literal `branch:` a workflow publishes to, `dependabot/` and `wtd/`."""
    if branch.startswith(TOOL_OWNED):
        return f"`{branch}` is a release or saved-work branch that a tool writes"
    from jev import ratify  # tools/ is on the path as this script's directory; needs PyYAML, which pre-commit installs
    if ratify._is_automation(branch, ratify._automation_branches(ratify.Tree(root, "HEAD"))):
        return f"`{branch}` is a branch a bot or one of the hub's own jobs writes, and its bytes are theirs"
    return ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fix", help="format the lines this branch changed since its merge base with --base")
    f.add_argument("--base", required=True, help="the branch or commit the change is measured from")
    f.add_argument("--summary", type=Path, help="append the Markdown summary to this file")
    f.add_argument("--formatter", default=shlex.join(FORMATTER),
                   help="command the file names are appended to (default: %(default)s)")
    f.add_argument("files", nargs="*", help="files to consider (default: every file the change touches)")
    s = sub.add_parser("skip-reason", help="print why CI must not push a fix to BRANCH, or nothing")
    s.add_argument("branch")
    args = ap.parse_args(argv)
    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").decode().strip()).resolve()

    if args.cmd == "skip-reason":
        why = skip_reason(root, args.branch)
        if why:
            print(why)
        return 0

    files = [os.path.relpath(Path(f).resolve(), root) for f in args.files]  # as given from any directory
    report = fix(root, args.base, files, shlex.split(args.formatter))
    text = summary(report)
    print("\n" + text)
    if args.summary:
        with args.summary.open("a", encoding="utf-8") as fh:
            fh.write(text)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except FixError as exc:
        print(f"prettier_fix: {exc}", file=sys.stderr)
        sys.exit(2)
