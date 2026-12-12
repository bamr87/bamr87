#!/usr/bin/env python3
"""Turn the diff Prettier leaves in a checkout into pr-review findings.

prettier.yml runs the pre-commit prettier hook on the files a pull request
changes, then pipes `git diff -U0` here. Each unformatted file becomes one
`fleet-findings` line, at the first line Prettier would rewrite in the PR's
version of the file, naming how many places it rewrites and the command that
formats it; pr-review.yml posts it inline only when the PR added that line
(templates/pr-review/README.md#findings-how-a-repo-check-reports). A file with
eight small hunks is one comment, not eight. The rule ends in `:file`, so
pr-review keys the finding on (path, rule): a push that moves the first hunk
does not post it again. The job summary lists every file and its hunk count.
Nothing is pushed: the check reports and the author formats, so no bot's pull
request is ever rewritten under it.

Usage: git -c core.quotePath=false diff -U0 --no-color | python3 tools/prettier_findings.py \
           --findings fleet-findings.jsonl [--summary "$GITHUB_STEP_SUMMARY"]
"""
import argparse
import json
import re
import sys

RULE = "prettier:file"  # `:file`: pr-review's key for it leaves the line out
TOTAL = 400  # files; pr-review rejects an artifact holding more than 500
SHOWN = 6  # places a message names before "and N more"
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")


def parse_hunks(diff):
    """{path: [(first line, line count) in the PR's version, ...]} from a `-U0` diff."""
    hunks, path = {}, None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif path and (m := HUNK.match(line)):
            start, count = int(m.group(1)), int(m.group(2) or 1)
            # A pure insertion (count 0) sits after `start`; anchor it on that line.
            hunks.setdefault(path, []).append((max(start, 1), count))
    return hunks


def kind(path):
    return "docs" if path.endswith((".md", ".markdown")) else "code"


def place(start, count):
    return f"line {start}" if count <= 1 else f"lines {start}-{start + count - 1}"


def findings(hunks):
    """One finding per file, anchored on the first line Prettier would rewrite."""
    out = []
    for path, spans in sorted(hunks.items())[:TOTAL]:
        spans = sorted(spans)
        n = len(spans)
        where = ", ".join(place(s, c) for s, c in spans[:SHOWN]) + (f" and {n - SHOWN} more" if n > SHOWN else "")
        out.append({"path": path, "line": spans[0][0], "rule": RULE, "severity": "warning",
                    "message": f"Prettier formats this file differently in {n} place{'' if n == 1 else 's'} ({where}). "
                               f"Run: pre-commit run prettier --files {path}",
                    "kind": kind(path)})
    return out


def summary(hunks, posted):
    if not hunks:
        return "### Prettier\n\nEvery changed file Prettier formats is already formatted.\n"
    rows = "\n".join(f"| `{p}` | {len(s)} | {min(s)[0]} |" for p, s in sorted(hunks.items()))
    note = "" if posted == len(hunks) else f"\n{len(hunks) - posted} more file(s) past the cap of {TOTAL} findings.\n"
    return ("### Prettier\n\n"
            f"{len(hunks)} changed file(s) are not formatted. pr-review posts one finding per file, on the first "
            "line Prettier would rewrite, when this pull request adds that line. "
            "To fix them all, run `pre-commit run prettier --from-ref origin/main --to-ref HEAD`.\n\n"
            "| File | Places | First line |\n| --- | --- | --- |\n" + rows + "\n" + note)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--findings", required=True, help="fleet-findings.jsonl to write")
    ap.add_argument("--summary", help="markdown file to append the summary to")
    args = ap.parse_args(argv)
    hunks = parse_hunks(sys.stdin.read())
    found = findings(hunks)
    with open(args.findings, "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps(f) + "\n" for f in found)
    text = summary(hunks, len(found))
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as fh:
            fh.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
