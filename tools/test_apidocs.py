#!/usr/bin/env python3
"""
test_apidocs — tools/apidocs/: the Python API reference Sphinx builds for the
Docs page.

What these hold:
  * the plan documents the hub's own code and nothing else: no test, no
    page source, a hyphenated file under its importable name, one module per name;
  * the source hash changes with a source and only then (--if-stale relies on it);
  * staging gives every folder a package, its docstring the folder README's summary;
  * a documented object's [source] link names its own lines (conf.linkcode_resolve);
  * a real build on a scratch tree, when Sphinx and sphinx-autoapi are
    installed: a page per module, the manifest's rows, nothing imported (a
    module whose import would fail is still documented), and a second build
    with --if-stale does nothing.

Stdlib only; run `python3 tools/test_apidocs.py`.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


build = _load("apidocs_build", HERE / "apidocs" / "build.py")

SCRATCH = {
    "tools/alpha.py": '"""Alpha: the first module."""\n\ndef greet(name: str) -> str:\n    """Say hello."""\n    return name\n',
    "tools/gen-thing.py": '"""A hyphenated script."""\nVALUE = 1\n',
    "tools/test_alpha.py": "def test_x():\n    pass\n",
    "tools/pkg/__init__.py": '"""A real package."""\n',
    "tools/pkg/beta.py": '"""Beta.\n\nImports what is not installed: autoapi never runs it."""\nimport not_a_module_anywhere\n\n'
                         'class Box:\n    """A box."""\n\n    @property\n    def size(self) -> int:\n        """Its size."""\n        return 1\n',
    "tools/plain/README.md": "# plain\n\n> A folder without an __init__.py.\n",
    "tools/plain/gamma.py": '"""Gamma."""\n',
    "tools/console/web/node_modules/x/y.py": "X = 1\n",
    "tools/console/web/src/z.py": "Z = 1\n",
    ".github/scripts/dash-gen/delta.py": '"""Delta, a generator."""\n',
    "templates/kit/skip.py": '"""Kit code is not the hub\'s own."""\n',
}


def scratch_tree(tmp: Path, git: bool = False) -> Path:
    for rel, text in SCRATCH.items():
        (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp / rel).write_text(text, encoding="utf-8")
    if git:  # files are listed as the hub's are: by git, hidden folders (.github) included
        subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
    return tmp


class Plan(unittest.TestCase):
    def test_the_hubs_own_code_under_importable_names(self):
        rows = dict((name, rel) for rel, name in build.plan(Path("/x"), files=list(SCRATCH)))
        self.assertEqual(rows, {
            "dash_gen.delta": ".github/scripts/dash-gen/delta.py",
            "tools.alpha": "tools/alpha.py",
            "tools.gen_thing": "tools/gen-thing.py",
            "tools.pkg": "tools/pkg/__init__.py",
            "tools.pkg.beta": "tools/pkg/beta.py",
            "tools.plain.gamma": "tools/plain/gamma.py",
        })

    def test_the_real_tree_documents_the_console_and_no_test(self):
        rows = build.plan(build.ROOT)
        names = {name for _, name in rows}
        self.assertIn("tools.console.hub_docs", names)
        self.assertIn("tools.fleetcore.apps", names)
        self.assertIn("tools.gen_catalog", names)
        self.assertTrue(any(n.startswith("dash_gen.") for n in names))
        self.assertFalse([rel for rel, _ in rows if Path(rel).name.startswith("test_")])
        self.assertEqual(len(names), len(rows), "two files under one module name")

    def test_siteignore_keeps_a_module_out(self):
        """Constitution § 14.2 holds for the reference too: a file the root .siteignore matches is not documented,
        and the hub_docs reading of that file is the same one."""
        with tempfile.TemporaryDirectory() as tmp:
            root = scratch_tree(Path(tmp))
            (root / ".siteignore").write_text("# internal\ntools/pkg/\ntools/gen-*.py\n", encoding="utf-8")
            names = {name for _, name in build.plan(root, files=list(SCRATCH))}
            self.assertEqual(names, {"dash_gen.delta", "tools.alpha", "tools.plain.gamma"})
            sys.path.insert(0, str(HERE / "console"))
            import hub_docs
            self.assertEqual(build.siteignore(root), hub_docs._siteignore(root))
            for path in ("tools/pkg/beta.py", "tools/gen-thing.py", "tools/alpha.py"):
                self.assertEqual(build.ignored(path, build.siteignore(root)), hub_docs._ignored(path, hub_docs._siteignore(root)), path)

    def test_the_hash_moves_with_a_source_and_only_then(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = scratch_tree(Path(tmp))
            rows = build.plan(root, files=list(SCRATCH))
            first = build.source_hash(root, rows)
            self.assertEqual(first, build.source_hash(root, rows))
            (root / "tools/alpha.py").write_text('"""Alpha, changed."""\n', encoding="utf-8")
            self.assertNotEqual(first, build.source_hash(root, rows))


class Stage(unittest.TestCase):
    def test_every_folder_is_a_package_named_by_its_readme(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = scratch_tree(Path(tmp) / "repo")
            dest = Path(tmp) / "stage"
            modules = build.stage(root, build.plan(root, files=list(SCRATCH)), dest)
            self.assertEqual(modules["tools.gen_thing"], "tools/gen-thing.py")
            self.assertEqual(modules["tools.plain"], "tools/plain")
            self.assertEqual((dest / "tools/plain/__init__.py").read_text(), '"""A folder without an __init__.py."""\n')
            self.assertEqual((dest / "tools/pkg/__init__.py").read_text(), '"""A real package."""\n')
            self.assertTrue((dest / "tools/__init__.py").is_file() and (dest / "dash_gen/__init__.py").is_file())


class Linkcode(unittest.TestCase):
    def test_an_object_links_to_its_own_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = scratch_tree(Path(tmp))
            sources = Path(tmp) / "sources.json"
            sources.write_text(json.dumps({"root": str(root), "repo": "o/r", "ref": "abc",
                                           "modules": {"tools.pkg.beta": "tools/pkg/beta.py", "tools.alpha": "tools/alpha.py"}}))
            os.environ["APIDOCS_SOURCES"] = str(sources)
            try:
                conf = _load("apidocs_conf", HERE / "apidocs" / "conf.py")
            finally:
                os.environ.pop("APIDOCS_SOURCES", None)
            url = "https://github.com/o/r/blob/abc/tools/"
            self.assertEqual(conf.linkcode_resolve("py", {"module": "tools.alpha", "fullname": "greet"}), url + "alpha.py#L3-L5")
            # A decorated method starts at its decorator.
            self.assertEqual(conf.linkcode_resolve("py", {"module": "tools.pkg.beta", "fullname": "Box.size"}), url + "pkg/beta.py#L9-L12")
            self.assertEqual(conf.linkcode_resolve("py", {"module": "tools.alpha", "fullname": "nope"}), url + "alpha.py")
            self.assertIsNone(conf.linkcode_resolve("js", {"module": "tools.alpha", "fullname": "greet"}))


class RealBuild(unittest.TestCase):
    def test_a_build_on_a_scratch_tree(self):
        try:
            import autoapi  # noqa: F401
            import sphinx  # noqa: F401
        except ImportError:
            self.skipTest("Sphinx or sphinx-autoapi is not installed (pip install -r tools/apidocs/requirements.txt)")
        with tempfile.TemporaryDirectory() as tmp:
            root = scratch_tree(Path(tmp) / "repo", git=True)
            out = Path(tmp) / "out"
            m = build.build(out, root)
            self.assertEqual(m["schema"], "apidocs/v1")
            by_module = {p["module"]: p for p in m["pages"] if p["module"]}
            self.assertIn("tools.pkg.beta", by_module, "a module whose import would fail is documented: nothing is imported")
            self.assertIn("dash_gen.delta", by_module)
            self.assertEqual(by_module["tools.alpha"]["summary"], "Alpha: the first module.")
            self.assertEqual(by_module["tools.alpha"]["source"], "tools/alpha.py")
            self.assertEqual(by_module["tools.pkg"]["kind"], "package")
            self.assertEqual(by_module["tools.alpha"]["kind"], "module")
            self.assertFalse([p for p in m["pages"] if "test_alpha" in p["docname"]])
            body = json.loads((out / m["pages_dir"] / "autoapi/tools/alpha/index.fjson").read_text())["body"]
            self.assertIn('id="tools.alpha.greet"', body)
            self.assertIn("tools/alpha.py#L3-L5", body, "the [source] link names the function's lines")
            self.assertFalse((out / m["pages_dir"] / "environment.pickle").exists() or (out / m["pages_dir"] / "_sources").exists())
            self.assertNotIn(tmp, json.dumps(m["pages"]) + body, "a scratch path of the build is in its output")
            self.assertTrue(build.build(out, root, if_stale=True).get("skipped"), "--if-stale rebuilt an unchanged tree")
            # A rebuild writes a new folder and swaps the manifest to it; the old pages go only after the swap.
            again = build.build(out, root)
            self.assertNotEqual(again["pages_dir"], m["pages_dir"])
            self.assertEqual(json.loads((out / "manifest.json").read_text())["pages_dir"], again["pages_dir"])
            self.assertEqual(sorted(p.name for p in out.iterdir() if p.is_dir()), [again["pages_dir"]])
            self.assertFalse((out / "manifest.json.tmp").exists())


if __name__ == "__main__":
    unittest.main(verbosity=1)
