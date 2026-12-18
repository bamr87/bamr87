#!/usr/bin/env python3
"""Tests for tools/prettier_fix.py: a change's own lines are formatted and nothing else, a
partial fix is kept only when it formats to the whole file's result, and CI never pushes
to a branch a bot or one of the hub's jobs writes.

Each test builds a throwaway git repository and runs a fake formatter (below), so neither
node nor pre-commit is needed. Usage: python3 tools/test_prettier_fix.py
(run by python-tests.yml and run-all-tests.sh)
"""
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prettier_fix as pfx  # noqa: E402

#: A formatter with Prettier's traits that matter here: it rewrites whole files, its output
#: depends on neighbouring lines (aligned comments, a list's indent), it refuses input it
#: cannot parse (a list with mixed indents), and it exits 1 when it rewrote something, as
#: pre-commit does. A line holding NONDET comes out different on every run.
FAKE = textwrap.dedent('''\
    import os, re, sys
    def fmt(text):
        lines = text.split("\\n")
        out, key_indent = [], None
        for i, line in enumerate(lines):
            if "NONDET" in line:
                path = os.environ["FAKE_COUNTER"]
                n = int(open(path).read() or 0) + 1 if os.path.exists(path) else 1
                open(path, "w").write(str(n))
                line = f"NONDET {n}"
            line = re.sub(r"\\s{2,}#", " #", line.rstrip()).replace('"', "'")
            m = re.match(r"^(\\s*)- ", line)
            if m:
                run = lines[i:i + next((k for k, l in enumerate(lines[i:]) if not re.match(r"^\\s*- ", l)), len(lines) - i)]
                if len({len(l) - len(l.lstrip()) for l in run}) > 1:
                    raise ValueError("a list with mixed indents")
                if key_indent is not None and len(m[1]) == key_indent:
                    line = "  " + line
            else:
                k = re.match(r"^(\\s*)[\\w-]+:$", line)
                key_indent = len(k[1]) if k else (key_indent if line.strip() == "" else None)
            out.append(line)
        return "\\n".join(out)
    changed = False
    for name in sys.argv[1:]:
        text = open(name, encoding="utf-8").read()
        try:
            new = fmt(text)
        except ValueError as exc:
            print(f"{name}: {exc}"); sys.exit(2)
        if new != text:
            open(name, "w", encoding="utf-8").write(new); changed = True
    sys.exit(1 if changed else 0)
''')


class Repo:
    def __init__(self, tmp: Path):
        self.root = tmp / "repo"
        self.root.mkdir()
        self.fake = tmp / "fake_formatter.py"
        self.fake.write_text(FAKE)
        os.environ["FAKE_COUNTER"] = str(tmp / "counter")
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                               "-c", "commit.gpgsign=false", *args],
                              cwd=self.root, check=True, capture_output=True, text=True).stdout

    def write(self, name, text):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def read(self, name):
        return (self.root / name).read_text()

    def commit(self, msg="c"):
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", msg)
        return self.git("rev-parse", "HEAD").strip()

    def fix(self, base, files=()):
        return pfx.fix(self.root, base, list(files), [sys.executable, str(self.fake)])


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = {k: os.environ.get(k) for k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM", "FAKE_COUNTER")}
        os.environ["GIT_CONFIG_GLOBAL"] = os.devnull   # no user diff or hook settings
        os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
        self.r = Repo(Path(self._tmp.name))

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def row(self, report, path):
        return next(r for r in report.results if r.path == path)


class FixTests(Base):
    def test_a_new_file_is_formatted_whole(self):
        self.r.write("keep.txt", "x\n")
        base = self.r.commit()
        self.r.write("new.yml", 'a: "1"   \nb: 2  # c\n')
        self.r.commit()
        rep = self.r.fix(base)
        self.assertEqual(self.r.read("new.yml"), "a: '1'\nb: 2 # c\n")
        row = self.row(rep, "new.yml")
        self.assertEqual((row.places, row.fixed, row.note), (1, 1, ""))

    def test_places_that_predate_the_change_are_left(self):
        self.r.write("doc.yml", "one: 1   \ntwo: 2\nthree: 3\nfour: 4\nfive: 5\n")
        base = self.r.commit()
        self.r.write("doc.yml", 'one: 1   \ntwo: 2\nthree: 3\nfour: 4\nfive: "5"\n')
        self.r.commit()
        rep = self.r.fix(base)
        self.assertEqual(self.r.read("doc.yml"), "one: 1   \ntwo: 2\nthree: 3\nfour: 4\nfive: '5'\n")
        row = self.row(rep, "doc.yml")
        self.assertEqual((row.places, row.fixed, row.note), (2, 1, "the rest predate this change"))

    def test_only_old_places_means_the_file_is_untouched(self):
        self.r.write("doc.yml", 'a: "1"\nb: 2\n')
        base = self.r.commit()
        self.r.write("doc.yml", 'a: "1"\nb: 3\n')
        self.r.commit()
        rep = self.r.fix(base)
        self.assertEqual(self.r.read("doc.yml"), 'a: "1"\nb: 3\n')
        self.assertEqual(self.row(rep, "doc.yml").note, "every place predates this change")
        self.assertEqual(rep.fixed, [])

    def test_a_hand_aligned_neighbour_keeps_its_padding(self):
        self.r.write("reg.yml", "a: 1      # first\nz: 9\n")
        base = self.r.commit()
        self.r.write("reg.yml", 'a: 1      # first\nb: "2"    # second\nz: 9\n')
        self.r.commit()
        self.r.fix(base)
        # The formatter rewrites both lines as one block; only the change's own line is taken.
        self.assertEqual(self.r.read("reg.yml"), "a: 1      # first\nb: '2' # second\nz: 9\n")

    def test_a_block_that_must_move_together_moves_together(self):
        text = "top:\n  pad: 1      # old\n  items:\n  - one\n  - two\n  other: x\n"
        self.r.write("list.yml", text)
        base = self.r.commit()
        self.r.write("list.yml", text.replace("  - two\n", '  - two\n  - "three"\n'))
        self.r.commit()
        rep = self.r.fix(base)
        # Indenting only the new item would leave a list the formatter cannot parse, so the
        # whole list block is taken; the padded line elsewhere predates the change and stays.
        self.assertEqual(self.r.read("list.yml"),
                         "top:\n  pad: 1      # old\n  items:\n    - one\n    - two\n    - 'three'\n  other: x\n")
        self.assertEqual(self.row(rep, "list.yml").fixed, 1)

    def test_a_file_no_try_can_verify_is_put_back(self):
        self.r.write("odd.txt", "keep   \nmid\nNONDET\nz\n")
        base = self.r.commit()
        self.r.write("odd.txt", "keep   \nmid\nNONDET x\nz\n")
        self.r.commit()
        rep = self.r.fix(base)
        self.assertEqual(self.r.read("odd.txt"), "keep   \nmid\nNONDET x\nz\n")
        row = self.row(rep, "odd.txt")
        self.assertEqual(row.fixed, 0)
        self.assertIn("would not format the same", row.note)

    def test_an_old_line_in_the_changed_block_moves_with_it_when_it_must(self):
        self.r.write("odd.txt", "keep   \nNONDET\nz\n")
        base = self.r.commit()
        self.r.write("odd.txt", "keep   \nNONDET x\nz\n")
        self.r.commit()
        self.r.fix(base)
        # The line-only try fails its check; the block the change sits in is the formatter's own.
        self.assertEqual(self.r.read("odd.txt"), "keep\nNONDET 1\nz\n")

    def test_a_renamed_file_counts_only_its_edited_lines(self):
        body = "".join(f"line{i}: {i}\n" for i in range(12))
        self.r.write("old.yml", 'debt: "x"\n' + body)
        base = self.r.commit()
        self.r.git("mv", "old.yml", "new.yml")
        self.r.write("new.yml", 'debt: "x"\n' + body + 'added: "y"\n')
        self.r.commit()
        self.r.fix(base)
        self.assertEqual(self.r.read("new.yml"), 'debt: "x"\n' + body + "added: 'y'\n")

    def test_names_with_a_space_or_a_quote(self):
        for name in ("a b.yml", 'q"x.yml'):
            self.r.write(name, "k: 1\n")
        base = self.r.commit()
        for name in ("a b.yml", 'q"x.yml'):
            self.r.write(name, 'k: 1\nn: "2"\n')
        self.r.commit()
        self.r.fix(base)
        for name in ("a b.yml", 'q"x.yml'):
            self.assertEqual(self.r.read(name), "k: 1\nn: '2'\n", name)

    def test_files_outside_the_change_are_never_rewritten(self):
        self.r.write("other.yml", 'a: "1"\n')
        self.r.write("mine.yml", "b: 1\n")
        base = self.r.commit()
        self.r.write("mine.yml", 'b: "2"\n')
        self.r.commit()
        self.r.fix(base, ["other.yml", "mine.yml"])
        self.assertEqual(self.r.read("other.yml"), 'a: "1"\n')
        self.assertEqual(self.r.read("mine.yml"), "b: '2'\n")

    def test_a_hook_that_fails_without_rewriting_is_said(self):
        self.r.write("x.yml", "k:\n  - a\n")
        base = self.r.commit()
        self.r.write("x.yml", "k:\n  - a\n    - b\n")
        self.r.commit()
        rep = self.r.fix(base)
        self.assertEqual(self.r.read("x.yml"), "k:\n  - a\n    - b\n")
        self.assertIn("exited non-zero", pfx.summary(rep))


class PartsTests(unittest.TestCase):
    def test_lines_are_counted_as_git_counts_them(self):
        self.assertEqual(pfx.split_lines(b"a\nb"), [b"a\n", b"b"])
        self.assertEqual(pfx.split_lines(b"a\r\nb\n"), [b"a\r\n", b"b\n"])
        self.assertEqual(pfx.split_lines(b""), [])

    def test_hunk_positions(self):
        h = pfx.Hunk.parse(pfx.HUNK.match(b"@@ -3,2 +3,2 @@"))
        self.assertEqual(h, pfx.Hunk(2, 2, 2, 2))
        self.assertTrue(h.touches({4}) and not h.touches({2, 5}))
        ins = pfx.Hunk.parse(pfx.HUNK.match(b"@@ -4,0 +5 @@"))   # inserts after line 4
        self.assertEqual(ins, pfx.Hunk(4, 0, 4, 1))
        self.assertTrue(ins.touches({5}) and ins.touches({4}) and not ins.touches({3, 6}))
        self.assertEqual(len(h.lines()), 2)
        self.assertEqual(pfx.Hunk(0, 2, 0, 1).lines(), [pfx.Hunk(0, 2, 0, 1)])

    def test_apply_takes_only_the_chosen_hunks(self):
        before, after = b"a\nB \nc\nD \n", b"a\nB\nc\nD\n"
        hunks = [pfx.Hunk(1, 1, 1, 1), pfx.Hunk(3, 1, 3, 1)]
        self.assertEqual(pfx.apply(before, after, hunks[1:]), b"a\nB \nc\nD\n")

    def test_summary(self):
        self.assertIn("already formatted", pfx.summary(pfx.Report([], 0, False)))
        rows = [pfx.Result(f"f{i}.md", 2, 1, "the rest predate this change") for i in range(pfx.ROWS + 3)]
        text = pfx.summary(pfx.Report(rows, 1, True))
        self.assertIn(f"Formatted {pfx.ROWS + 3} places in {pfx.ROWS + 3} files", text)
        self.assertIn("| `f0.md` | 2 | 1 | the rest predate this change |", text)
        self.assertIn("… and 3 more", text)


class SkipTests(Base):
    def test_ci_never_pushes_to_a_branch_a_bot_or_a_hub_job_writes(self):
        self.r.write(".github/workflows/pulse.yml",
                     "jobs:\n  x:\n    steps:\n      - uses: ./publish-data\n        with:\n          branch: chore/fleet-pulse\n")
        self.r.commit()
        for branch in ("chore/jev-ratify", "chore/fleet-pulse", "dependabot/npm/x", "wtd/y",
                       "release-please--branches--main", "wip/mac/z"):
            self.assertTrue(pfx.skip_reason(self.r.root, branch), branch)
        for branch in ("fix/thing", "agent/issue-12", "claude/session-a", "chore/jev-x"):
            self.assertEqual(pfx.skip_reason(self.r.root, branch), "", branch)


if __name__ == "__main__":
    unittest.main()
