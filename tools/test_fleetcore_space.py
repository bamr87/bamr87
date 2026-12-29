#!/usr/bin/env python3
"""Tests for the space map's reader (tools/fleetcore/space.py, docs/SPACE-MAP.md): a file's type, size, lines and last
change as git has them, § 41's limits with their overrides, every finding with what it must leave out, a file counted
once however many findings name it, and the documents the page, the command and the MCP tool read. Each repository here
is made in a temporary folder.

    python3 tools/test_fleetcore_space.py
"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from fleetcore import settings, space  # noqa: E402

KB = 1024
WHO = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


def git(repo: Path, *args: str, when: int = 1_800_000_000) -> str:
    env = {**os.environ, **WHO, "GIT_AUTHOR_DATE": f"{when} +0000", "GIT_COMMITTER_DATE": f"{when} +0000"}
    return subprocess.run(["git", "-C", str(repo), *args], env=env, check=True, capture_output=True, text=True).stdout


def noise(size: int, seed: int = 0) -> bytes:
    """Bytes that are not text, different for each seed."""
    return b"\x00" + bytes([seed % 251]) + b"\x01" * (size - 2)


class Repos(unittest.TestCase):
    """An instance: a hub with a registry and one repository, `app`, under projects/."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        self.registry("app")
        self.settings_file("")
        self.app = self.root / "projects" / "app"
        self.app.mkdir(parents=True)
        git(self.app, "init", "-q", "-b", "main")

    def registry(self, *names: str, **more: str) -> None:
        data = self.root / "_data"
        data.mkdir(exist_ok=True)
        rows = [f"- name: {n}\n  repo_url: https://github.com/o/{n}\n  submodule_path: projects/{n}\n  status: {more.get(n, 'active')}\n" for n in names]
        (data / "projects.yml").write_text("".join(rows), encoding="utf-8")

    def settings_file(self, space_block: str) -> None:
        (self.root / "_data" / "fleet.yml").write_text("hub: {repo: o/hub}\n" + space_block, encoding="utf-8")

    def commit(self, files: dict[str, str | bytes], repo: Path | None = None, when: int = 1_800_000_000) -> None:
        repo = repo or self.app
        for name, body in files.items():
            p = repo / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(body if isinstance(body, bytes) else body.encode())
        git(repo, "add", "-A", "-f")
        git(repo, "commit", "-q", "-m", "c", when=when)

    def found(self) -> dict[str, dict]:
        return {f["rule"]: f for f in space.repo(self.root, "app")["findings"]}

    def paths(self, rule: str) -> list[str]:
        return [i["path"] for i in self.found().get(rule, {"items": []})["items"]]


class Reading(Repos):
    def test_a_file_has_its_size_type_lines_and_last_change(self):
        self.commit({"src/a.py": "x = 1\ny = 2\n", "logo.png": noise(100)}, when=1_700_000_000)
        self.commit({"src/a.py": "x = 1\ny = 2\nz = 3\n"}, when=1_800_000_000)
        doc = space.repo(self.root, "app")
        self.assertEqual(doc["file_columns"], ["path", "bytes", "kind", "lines", "changed", "commits"])
        self.assertEqual(doc["files_table"], [["logo.png", 100, "image", None, 1_700_000_000, 1], ["src/a.py", 18, "code", 3, 1_800_000_000, 2]])
        self.assertEqual((doc["files"], doc["bytes"], doc["lines"], doc["commits"]), (2, 118, 3, 2))

    def test_only_what_is_committed_counts(self):
        self.commit({"a.md": "one\n"})
        (self.app / "new.md").write_text("not added\n")
        (self.app / "a.md").write_text("changed and longer\n")
        self.assertEqual([r[:2] for r in space.repo(self.root, "app")["files_table"]], [["a.md", 4]])

    def test_a_type_comes_from_the_name(self):
        want = {"README.md": "docs", "a/b.TSX": "code", "x.svg": "image", "d.yml": "data", "f.woff2": "media", "z.zip": "binary", "Makefile": "code",
                "Dockerfile.dev": "code", "odd.zzz": "other"}
        self.assertEqual({n: space.kind_of(n) for n in want}, want)
        self.assertEqual(space.kind_of("bin/run", executable=True), "code")

    def test_every_type_has_a_label_and_no_extension_has_two(self):
        self.assertEqual(set(space.KIND_OF_EXT.values()) - set(space.KINDS), set())
        exts = [e for block in space._EXT.values() for e in block.split()]
        self.assertEqual(len(exts), len(set(exts)))

    def test_a_repository_set_to_recurse_is_read_by_itself(self):
        """The hub sets submodule.recurse, which once sent the search into every submodule and failed on the first."""
        inner = self.root / "inner"
        inner.mkdir()
        git(inner, "init", "-q", "-b", "main")
        self.commit({"deep.md": "deep\n"}, repo=inner)
        self.commit({"a.md": "a\n"})
        git(self.app, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(inner), "sub")
        git(self.app, "commit", "-q", "-m", "sub")
        git(self.app, "config", "submodule.recurse", "true")
        self.assertEqual([r[0] for r in space.repo(self.root, "app")["files_table"]], [".gitmodules", "a.md"])

    def test_a_folder_that_is_not_a_checkout_says_so(self):
        """git would answer for the repository above it, so an empty submodule folder must not look like the hub."""
        self.registry("app", "gone")
        (self.root / "projects" / "gone").mkdir()
        self.commit({"a.md": "a\n"})
        doc = space.repo(self.root, "gone")
        self.assertEqual((doc["available"], doc["reason"]), (False, "not checked out here"))
        self.assertIn("gone", [d["name"] for d in space.fleet(self.root)["absent"]])

    def test_a_name_with_spaces_and_accents_is_read_whole(self):
        self.commit({"my folder/été 1.png": noise(50)})
        self.assertEqual(space.repo(self.root, "app")["files_table"][0][0], "my folder/été 1.png")

    def test_a_new_commit_is_read_and_the_same_one_is_not_read_twice(self):
        self.commit({"a.md": "a\n"})
        first = space.scanned(self.app, 1500)
        self.assertIs(space.scanned(self.app, 1500), first)
        self.commit({"b.md": "b\n"})
        self.assertEqual(len(space.scanned(self.app, 1500).files), 2)


class TheLimits(Repos):
    def lim(self, block: str = "", repo: str = "app", today: dt.date = dt.date(2026, 12, 28)) -> space.Limits:
        self.settings_file(block)
        return space.limits(settings.load(self.root), repo, "active", today)

    def test_the_defaults_are_section_41s(self):
        lim = self.lim()
        self.assertEqual((lim.file_kb, lim.image_kb, lim.keep), (1000, 500, ()))
        self.assertEqual(lim.level, {"committed_file": "error", "image": "warn", "unused_files": "warn"})

    def test_an_override_changes_one_option_of_one_repository(self):
        block = "space:\n  overrides:\n    app:\n      reason: themes\n      image: {max_kb: 900}\n      unused_files: {keep: ['themes/*']}\n"
        lim = self.lim(block)
        self.assertEqual((lim.image_kb, lim.level["image"], lim.keep, lim.override), (900, "warn", ("themes/*",), "themes"))
        self.assertEqual(self.lim(block, repo="other").image_kb, 500)

    def test_an_override_ends_on_its_date(self):
        block = "space:\n  overrides:\n    app: {reason: r, until: %s, image: {max_kb: 900}}\n"
        self.assertEqual(self.lim(block % "2026-12-28").image_kb, 900)
        self.assertEqual(self.lim(block % "2026-12-27").image_kb, 500)
        self.assertEqual(self.lim(block % "soon").image_kb, 500)

    def test_a_value_that_cannot_be_used_falls_back(self):
        lim = self.lim("space:\n  defaults: {image: {max_kb: lots, level: loud}}\n  review: {folder_files: -1}\n")
        self.assertEqual((lim.image_kb, lim.level["image"], lim.review["folder_files"]), (500, "warn", 60))

    def test_off_without_quotes_means_off(self):
        self.assertEqual(self.lim("space:\n  defaults: {image: {level: off}}\n").level["image"], "off")


class TheFindings(Repos):
    def test_an_image_over_both_limits_is_one_finding(self):
        self.commit({"big.png": noise(1100 * KB), "ok.png": noise(500 * KB, 1), "data.csv": noise(1001 * KB, 2), "README.md": "big.png ok.png\n"})
        self.assertEqual((self.paths("heavy-image"), self.paths("large-file")), (["big.png"], ["data.csv"]))
        self.assertEqual(self.found()["large-file"]["level"], "error")

    def test_a_file_nothing_names(self):
        self.commit({"img/used.png": noise(30 * KB, 1), "img/My Photo.PNG": noise(30 * KB, 2), "img/left over.jpg": noise(30 * KB, 3),
                     "img/small.png": noise(5 * KB, 4), "tests/home.spec.js-snapshots/home.png": noise(30 * KB, 5),
                     "README.md": "![a](img/used.png) ![b](<img/my photo.png>)\n"})
        self.assertEqual(self.paths("unnamed-file"), ["img/left over.jpg"])

    def test_keep_and_the_lint_exemption_are_honoured(self):
        self.settings_file("space:\n  overrides:\n    app: {reason: themes, unused_files: {keep: ['themes/*']}}\n")
        self.commit({"themes/a/wall.jpg": noise(30 * KB), "raw/huge.bin": noise(1100 * KB, 1), ".github/lint-exclude": "# why\nraw/.*\n"})
        self.assertEqual(set(self.found()) & {"unnamed-file", "large-file"}, set())

    def test_copies_keep_the_one_nearest_the_top(self):
        self.commit({"a/b/one.bin": noise(20 * KB), "one.bin": noise(20 * KB), "tiny1.txt": "x\n", "tiny2.txt": "x\n"})
        self.assertEqual(self.found()["copy"]["items"], [{"path": "one.bin", "bytes": 20 * KB, "others": ["a/b/one.bin"]}])

    def test_built_and_vendored_folders(self):
        self.commit({"web/dist/app.js": "a\n" * 9, "web/dist/x/y.js": "b\n", "src/app.js": "c\n", "node_modules/p/index.js": "d\n"})
        self.assertEqual({i["path"]: i["files"] for i in self.found()["built"]["items"]}, {"web/dist": 2, "node_modules": 1})

    def test_a_bundle_with_an_ordinary_name_is_known_by_its_lines(self):
        self.commit({"lib/thing.js": "x" * (30 * KB) + "\n", "lib/real.js": "let a = 1;\n" * 3000})
        self.assertEqual(self.paths("built"), ["lib/thing.js"])

    def test_long_source_files_leave_out_what_a_tool_wrote(self):
        self.commit({"long.py": "a = 1\n" * 1501, "short.py": "a = 1\n" * 1500, "made.py": "# Generated by gen.py; do not edit.\n" + "a = 1\n" * 1600,
                     "says.py": "a = 1\n" * 1600 + "# generated by hand\n", "long.md": "a\n" * 4000})
        self.assertEqual(self.paths("long-file"), ["says.py", "long.py"])

    def test_a_crowded_folder_counts_the_code_directly_in_it(self):
        self.commit({**{f"flat/m{i}.py": f"a = {i}\n" for i in range(61)}, **{f"split/{i % 3}/m{i}.py": f"b = {i}\n" for i in range(90)},
                     **{f"notes/{i}.md": f"{i}\n" for i in range(90)}})
        self.assertEqual([(i["path"], i["files"]) for i in self.found()["crowded-folder"]["items"]], [("flat", 61)])
        self.assertEqual(self.found()["crowded-folder"]["level"], "info")

    def test_a_deep_path_is_named_by_the_folder_to_lift(self):
        self.commit({"a/b/c/d/e/f/g/h/i.md": "x\n", "a/b/c/d/e/f/g/h.md": "x\n"})
        self.assertEqual(self.found(), {})
        self.commit({"a/b/c/d/e/f/g/h/i/j.md": "x\n"})
        self.assertEqual([(i["path"], i["files"], i["levels"]) for i in self.found()["deep-path"]["items"]], [("a/b/c/d/e/f/g/h", 1, 9)])

    def test_history_far_larger_than_the_files(self):
        self.settings_file("space:\n  review: {history_min_mb: 1, history_ratio: 5}\n")
        self.commit({"big.bin": os.urandom(2 * KB * KB)})
        git(self.app, "rm", "-q", "big.bin")
        self.commit({"a.md": "a\n"})
        item = self.found()["history"]["items"][0]
        self.assertGreater(item["bytes"], KB * KB)
        self.assertEqual(space.repo(self.root, "app")["review"], {"files": 0, "bytes": 0})

    def test_a_level_of_off_is_silent_and_an_archived_repository_is_exempt(self):
        self.commit({"big.png": noise(600 * KB), "README.md": "big.png\n"})
        self.assertIn("heavy-image", self.found())
        self.settings_file("space:\n  defaults: {image: {level: 'off'}}\n")
        self.assertNotIn("heavy-image", self.found())
        self.settings_file("")
        self.registry("app", app="archived")
        doc = space.repo(self.root, "app")
        self.assertEqual((doc["findings"], doc["exempt"], doc["files"]), ([], "archived", 2))

    def test_a_file_counts_once_under_the_most_certain_finding(self):
        """bashos' wallpapers were a heavy image, a file nothing names and a copy: 300 MB to review in 212 MB of files."""
        self.commit({"a.png": noise(600 * KB), "sub/a.png": noise(600 * KB), "dist/b.png": noise(600 * KB, 1), "c.png": noise(30 * KB, 2)})
        row = next(r for r in space.fleet(self.root)["repos"] if r["name"] == "app")
        once = {k: v["once"] for k, v in row["findings"].items()}
        self.assertEqual({k: v["files"] for k, v in once.items()}, {"heavy-image": 3, "copy": 0, "built": 0, "unnamed-file": 1})
        self.assertEqual(sum(v["bytes"] for v in once.values()), row["review"]["bytes"])
        self.assertEqual(sum(v["files"] for v in once.values()), row["review"]["files"])


class TheDocuments(Repos):
    def setUp(self) -> None:
        super().setUp()
        self.registry("app", "two")
        self.two = self.root / "projects" / "two"
        self.two.mkdir()
        git(self.two, "init", "-q", "-b", "main")
        self.commit({"docs/a.md": "a\n", "docs/img/x.png": noise(600 * KB), "src/main.py": "a = 1\n"})
        self.commit({"kit/x.png": noise(600 * KB), "README.md": "x.png\n"}, repo=self.two)

    def test_the_fleet_adds_up_and_says_who_shares_what(self):
        doc = space.fleet(self.root)
        self.assertEqual([r["name"] for r in doc["repos"]], ["app", "two"])
        self.assertEqual(doc["totals"]["bytes"], sum(r["bytes"] for r in doc["repos"]))
        self.assertEqual(sum(k["bytes"] for k in doc["totals"]["kinds"].values()), doc["totals"]["bytes"])
        self.assertEqual(doc["shared"]["groups"], [{"repos": ["app", "two"], "files": 1, "extra": 600 * KB, "example": "docs/img/x.png"}])
        self.assertEqual([d["name"] for d in doc["absent"]], ["hub"])

    def test_a_name_in_any_case_or_with_its_owner(self):
        self.assertEqual({space.repo(self.root, n)["name"] for n in ("app", "APP", "o/app")}, {"app"})
        with self.assertRaises(KeyError):
            space.repo(self.root, "nope")

    def test_a_brief_is_one_folder_with_what_is_in_it(self):
        doc = space.view(self.root, "app", path="docs")
        self.assertEqual((doc["folder"], doc["files"], [c["name"] for c in doc["inside"]]), ("docs", 2, ["img/", "a.md"]))
        self.assertEqual([f["rule"] for f in doc["findings"]], ["heavy-image", "unnamed-file"])
        self.assertEqual(space.view(self.root, "app", path="src")["findings"], [])
        self.assertNotIn("files_table", doc)
        with self.assertRaises(KeyError):
            space.view(self.root, "app", path="doc")
        with self.assertRaises(ValueError):
            space.view(self.root, "app", rule="nonsense")

    def test_a_size_reads_one_way(self):
        """The same cases as tools/console/web/src/pages/spaceView.test.ts: the page and the command agree."""
        cases = {0: "0 B", 999: "999 B", 1000: "1.0 KB", 1536: "1.5 KB", 102400: "100 KB", 1_048_576: "1.0 MB", 1_288_490_189: "1.2 GB"}
        self.assertEqual({n: space.size(n) for n in cases}, cases)

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = space.main([*args, "--root", str(self.root)])
        return code, out.getvalue(), err.getvalue()

    def test_the_command(self):
        code, out, _ = self.run_cli()
        self.assertEqual(code, 0)
        self.assertRegex(out, r"(?m)^app .* images 100%$")
        self.assertIn("docs/img/x.png", self.run_cli("app", "--rule", "heavy-image")[1])
        self.assertEqual(json.loads(self.run_cli("app", "--json")[1])["name"], "app")
        self.assertEqual(self.run_cli("nope")[0], 2)
        code, _, err = self.run_cli("hub")
        self.assertEqual((code, "not checked out here" in err), (1, True))

    def test_every_rule_says_what_why_and_what_to_do(self):
        for rule, spec in space.RULES.items():
            self.assertTrue(all(spec[k] for k in ("title", "why", "fix")), rule)
            self.assertIn(spec["family"], ("bloat", "organize"))


if __name__ == "__main__":
    unittest.main()
