#!/usr/bin/env python3
"""Run the pre-commit hooks on a pull request's changed files and report what they find.

lint.yml calls this with the list of files a pull request changes. Every hook in
.pre-commit-config.yaml is run on its own, on the pull request's bytes, and sorted
by what it leaves behind:

  format   the hook rewrote a file. Each place becomes one `fleet-findings` line
           (severity warning) at the first line it would change in the PR's version
           of the file. Nothing is pushed: the check reports and the author formats,
           so no bot's pull request is ever rewritten under it.
  defect   the hook failed and rewrote nothing (or still fails after its own fix):
           a file that does not parse, a duplicated YAML key, an undefined name, a
           shellcheck warning. Each `path:line` the tool printed becomes one finding
           (severity error).

pr-review.yml posts a finding inline only when the pull request added that line
(templates/pr-review/README.md#findings-how-a-repo-check-reports); the job summary
lists them all. The hook list is read from the config, so a new hook is covered
the day it is added. Exit 1 only with --gate and at least one defect.

Usage: python3 tools/lint_report.py --files-from changed.txt --findings fleet-findings.jsonl \
           [--summary "$GITHUB_STEP_SUMMARY"] [--skip id,id] [--gate]
"""
import argparse
import difflib
import json
import re
import subprocess
import sys
from pathlib import Path

CONFIG = ".pre-commit-config.yaml"
PER_FILE = 10
TOTAL = 400  # pr-review rejects an artifact holding more than 500
MESSAGE_MAX = 1000
HOOK_ID = re.compile(r"^\s*-\s+id:\s*([A-Za-z0-9_.-]+)\s*$", re.M)
# `path:line[:col][:] message`, as ruff, yamllint (parsable), actionlint,
# markdownlint-cli2 and shellcheck (gcc) print it.
LOCATED = re.compile(r"^(?P<path>[^\s:][^:\n]*):(?P<line>\d+)(?::\d+)?:?\s+(?P<msg>\S.*)$")
# `path: message` with no line, as check-json and check-toml print it: anchored on line 1.
WHOLE_FILE = re.compile(r"^(?P<path>[^\s:][^:\n]*): (?P<msg>\S.*)$")
# shellcheck's default output: "In tools/x.sh line 12:" then the code and the message.
SHELLCHECK_AT = re.compile(r"^In (?P<path>\S+) line (?P<line>\d+):$")
SHELLCHECK_MSG = re.compile(r"(SC\d+ \([a-z]+\): .*)$")
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def hook_ids(text):
    """Every hook id in a .pre-commit-config.yaml, in file order, once each."""
    seen = []
    for hook in HOOK_ID.findall(text):
        if hook not in seen:
            seen.append(hook)
    return seen


def changed_spans(before, after):
    """[(first line, line count)] in `before` for each place `after` differs, like `diff -U0` hunks."""
    old, new = before.splitlines(), after.splitlines()
    spans = []
    for tag, i1, i2, _j1, _j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag != "equal":
            # A pure insertion (count 0) sits after line i1; anchor it on that line.
            spans.append((max(i1 + 1 if i2 > i1 else i1, 1), i2 - i1))
    return spans or [(1, 0)]  # only the final newline differs


def parse_defects(output, files):
    """[(path, line, message)] for each located line of a hook's output that names a checked file."""
    known, out, pending = set(files), [], None
    for raw in ANSI.sub("", output).splitlines():
        line = raw.rstrip()
        if m := SHELLCHECK_AT.match(line):
            pending = (m.group("path"), int(m.group("line")))
            continue
        if pending and (m := SHELLCHECK_MSG.search(line)):
            if pending[0] in known:
                out.append((pending[0], pending[1], m.group(1)))
            pending = None
            continue
        m = LOCATED.match(line)
        if m and m.group("path") in known:
            out.append((m.group("path"), max(int(m.group("line")), 1), m.group("msg")))
        elif (m := WHOLE_FILE.match(line)) and m.group("path") in known:
            out.append((m.group("path"), 1, m.group("msg")))
    return list(dict.fromkeys(out))


def kind(path):
    return "docs" if path.endswith((".md", ".markdown")) else "code"


def format_findings(hook, hunks):
    out = []
    for path, spans in sorted(hunks.items()):
        for start, count in spans[:PER_FILE]:
            where = f"line {start}" if count <= 1 else f"lines {start}-{start + count - 1}"
            out.append({"path": path, "line": start, "rule": hook, "severity": "warning",
                        "message": f"{hook} formats {where} differently. "
                                   f"Run: pre-commit run {hook} --files {path}",
                        "kind": kind(path)})
    return out


def defect_findings(hook, defects):
    per_file, out = {}, []
    for path, line, msg in defects:
        per_file[path] = per_file.get(path, 0) + 1
        if per_file[path] <= PER_FILE:
            out.append({"path": path, "line": line, "rule": hook, "severity": "error",
                        "message": f"{hook}: {msg}"[:MESSAGE_MAX], "kind": kind(path)})
    return out


def sh(cmd):
    """(exit code, stdout+stderr) of a command."""
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    return proc.returncode, proc.stdout


def read(files):
    return {f: Path(f).read_bytes() for f in files if Path(f).is_file()}


def run_hook(hook, files, run=sh):
    """Run one hook on `files` and say what it left: pass, format, defect or error.

    Files a hook rewrites are put back as they were, so the next hook reads the pull
    request's own bytes, and a run on a working tree never keeps a change.
    """
    cmd = ["pre-commit", "run", hook, "--files", *files]
    result = {"hook": hook, "status": "pass", "hunks": {}, "defects": [], "log": ""}
    before = read(files)
    rc, out = run(cmd)
    if rc == 0:
        return result
    result["log"] = out
    if rc != 1:  # pre-commit itself failed (a hook environment that would not install)
        result["status"] = "error"
        return result
    after = read(files)
    rewritten = [f for f in before if after.get(f) != before[f]]
    if rewritten:
        result["status"] = "format"
        result["hunks"] = {f: changed_spans(before[f].decode("utf-8", "replace"), after[f].decode("utf-8", "replace"))
                           for f in rewritten}
        # On the fixed tree, whatever still fails is something the hook cannot fix.
        rc2, out2 = run(cmd)
        if rc2 == 1 and read(files) == after:
            result["defects"], result["log"] = parse_defects(out2, files), out2
        for f in before:
            if Path(f).read_bytes() != before[f]:
                Path(f).write_bytes(before[f])
    else:
        result["status"], result["defects"] = "defect", parse_defects(out, files)
    return result


def summarize(results, posted, total, gate):
    lines = ["### Lint", ""]
    if all(r["status"] == "pass" for r in results):
        return "\n".join(lines + [f"Every hook passed on the changed files ({len(results)} hooks).", ""])
    lines += ["| Hook | Result | Files | Places |", "| --- | --- | --- | --- |"]
    for r in results:
        if r["status"] == "pass":
            continue
        files = sorted(set(r["hunks"]) | {d[0] for d in r["defects"]})
        places = sum(len(s) for s in r["hunks"].values()) + len(r["defects"])
        label = {"format": "would reformat", "defect": "**defect**", "error": "could not run"}[r["status"]]
        if r["status"] == "format" and r["defects"]:
            label = "would reformat, and **defect**"
        shown = ", ".join(f"`{f}`" for f in files[:5]) + (f" and {len(files) - 5} more" if len(files) > 5 else "")
        lines.append(f"| `{r['hook']}` | {label} | {shown or 'see the log'} | {places or ''} |")
    lines += ["", "pr-review posts a finding only on lines this pull request adds. To fix what a hook can fix, "
              "run `pre-commit run --from-ref origin/main --to-ref HEAD` and commit the result."]
    if total > posted:
        lines.append(f"{total - posted} more past the per-file ({PER_FILE}) and total ({TOTAL}) caps.")
    defects = [r for r in results if r["defects"] or r["status"] == "defect"]
    if defects:
        lines.append("A defect fails this check." if gate else
                     "Defects are reported and do not fail this check yet (`vars.LINT_GATE` is not `true`).")
    for r in results:
        if r["status"] in ("defect", "error") or r["defects"]:
            lines += ["", f"<details><summary><code>{r['hook']}</code> output</summary>", "", "```text",
                      ANSI.sub("", r["log"]).strip()[-6000:], "```", "", "</details>"]
    return "\n".join(lines) + "\n"


def main(argv=None, run=sh):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--files-from", required=True, help="file listing the changed paths, one per line")
    ap.add_argument("--findings", required=True, help="fleet-findings.jsonl to write")
    ap.add_argument("--summary", help="markdown file to append the summary to")
    ap.add_argument("--skip", default="", help="comma-separated hook ids another workflow already runs")
    ap.add_argument("--gate", action="store_true", help="exit 1 when a hook reports a defect")
    ap.add_argument("--config", default=CONFIG)
    args = ap.parse_args(argv)

    files = [f for f in Path(args.files_from).read_text(encoding="utf-8").splitlines() if f and Path(f).is_file()]
    skip = {s.strip() for s in args.skip.split(",") if s.strip()}
    hooks = [h for h in hook_ids(Path(args.config).read_text(encoding="utf-8")) if h not in skip]
    results = [run_hook(h, files, run) for h in hooks] if files else []

    found = []
    for r in results:
        found += defect_findings(r["hook"], r["defects"]) + format_findings(r["hook"], r["hunks"])
    total = len(found)
    # Defects first, so the cap never drops one in favour of a formatting note.
    found.sort(key=lambda f: f["severity"] != "error")
    found = found[:TOTAL]
    with open(args.findings, "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps(f) + "\n" for f in found)
    text = summarize(results, len(found), total, args.gate) if files else "### Lint\n\nNo changed file left to check.\n"
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as fh:
            fh.write(text)
    print(text)
    for r in results:
        if r["status"] == "error":
            print(f"::warning::The {r['hook']} hook could not run (its environment did not install?). See the summary.")
    defective = [r["hook"] for r in results if r["defects"] or r["status"] == "defect"]
    if defective:
        level = "error" if args.gate else "warning"
        print(f"::{level}::Lint defects from: {', '.join(defective)}. See the job summary.")
    return 1 if args.gate and defective else 0


if __name__ == "__main__":
    sys.exit(main())
