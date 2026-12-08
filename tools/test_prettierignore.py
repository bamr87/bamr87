#!/usr/bin/env python3
"""Prettier leaves generated files alone and runs as one bounded process.

The drift gate byte-compares most generated files, and the loop that writes each
of the rest puts its own bytes back on the next run, so .prettierignore must
cover both of the hub's records of what is generated: every `merge=jev-regen`
path in .gitattributes and every tracked `generated` row in _data/SCHEMA.md.
Paths are matched by git's own ignore engine (`git check-ignore`), whose syntax
.prettierignore shares, so an anchor or a bare name means here what it means to
Prettier.

The hook half holds the pre-commit prettier hook to one process with capped
workers: with neither, `pre-commit run prettier --all-files` started a process
per core, each with a worker per core, and filled x870e's 59 GB of RAM and 30 GB
of swap in 90 s (2026-12-07).

Usage: python3 tools/test_prettierignore.py   (run by python-tests.yml and run-all-tests.sh)
"""
import re
import subprocess
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
IGNORE = ROOT / ".prettierignore"
# The extensions the hook hands Prettier (its `types_or`).
FORMATTED = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".json", ".md", ".markdown", ".yml", ".yaml"}
MAX_WORKERS = 8


def _tracked(paths):
    out = subprocess.run(["git", "ls-files", "-z", "--", *paths], cwd=ROOT, capture_output=True, text=True,
                         check=True).stdout
    return sorted(p for p in set(out.split("\0")) if p and Path(p).suffix in FORMATTED)


def regenerated_paths():
    """Every path .gitattributes routes through the jev-regen merge driver."""
    paths = []
    for line in (ROOT / ".gitattributes").read_text().splitlines():
        fields = line.split()
        if fields and not fields[0].startswith("#") and "merge=jev-regen" in fields[1:]:
            paths.append(fields[0].lstrip("/"))
    return _tracked(paths)


def generated_data_paths():
    """Every `generated` file row in _data/SCHEMA.md that is committed."""
    names = re.findall(r"^\| `([^`]+)` \| file \|.*\| generated \|$", (ROOT / "_data/SCHEMA.md").read_text(), re.M)
    return _tracked(f"_data/{n}" for n in names)


def unignored(paths):
    """The paths .prettierignore does not exclude, as git's matcher reads it."""
    proc = subprocess.run(
        ["git", "-c", f"core.excludesFile={IGNORE}", "check-ignore", "--no-index", "-v", "-n", "-z", "--stdin"],
        input="\0".join(paths) + "\0", cwd=ROOT, capture_output=True, text=True)
    if proc.returncode not in (0, 1):
        raise RuntimeError(proc.stderr)
    fields = proc.stdout.split("\0")
    missing = []
    for source, _line, pattern, path in zip(*[iter(fields[:-1])] * 4):
        if not source or Path(source).resolve() != IGNORE.resolve() or pattern.startswith("!"):
            missing.append(path)
    return missing


def prettier_hook():
    config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text())
    return next(h for repo in config["repos"] for h in repo["hooks"] if h["id"] == "prettier")


class PrettierIgnoreTests(unittest.TestCase):
    def assert_ignored(self, paths):
        self.assertTrue(paths, "found no paths to check: the record changed shape")
        missing = unignored(paths)
        self.assertEqual(missing, [], "add these to the generator block in .prettierignore: "
                         + ", ".join(f"/{p}" for p in missing))

    def test_every_jev_regen_file_is_ignored(self):
        self.assert_ignored(regenerated_paths())

    def test_every_generated_data_file_is_ignored(self):
        self.assert_ignored(generated_data_paths())

    def test_hand_written_files_stay_formatted(self):
        # Root anchors must hold: a bare `README.md` would also skip all 124 hand-written ones.
        paths = ["tools/README.md", "docs/JEV.md", "_data/fleet.yml", "_data/projects.yml"]
        self.assertEqual(unignored(paths), paths)


class PrettierHookTests(unittest.TestCase):
    def test_one_process(self):
        self.assertIs(prettier_hook().get("require_serial"), True)

    def test_workers_capped(self):
        args = prettier_hook().get("args", [])
        if "--no-parallel" in args:
            return
        caps = [int(a.split("=", 1)[1]) for a in args if a.startswith("--parallel-workers=")]
        self.assertTrue(caps, "pass --parallel-workers=N (or --no-parallel): the default is one worker per core")
        self.assertLessEqual(caps[0], MAX_WORKERS)


if __name__ == "__main__":
    unittest.main()
