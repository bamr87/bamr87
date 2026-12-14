#!/usr/bin/env python3
"""
test_api_reference — the generated half of the Docs page (api_reference.py).

What these hold:
  * a Sphinx page's address, and its links to other pages rewritten to the Docs
    page's routes (an anchor and an absolute URL left alone, a page the build
    does not list sent to the reference's front page);
  * the Python reference is absent, with how to build it, until a build exists,
    and listed page by page once one does;
  * the HTTP reference: one document per route family and an overview, each
    operation with its parameters, body, responses and schemas, the bearer
    token said once rather than on every operation;
  * with FastAPI installed, the console's own OpenAPI document read from a
    fresh interpreter, documenting the Docs routes themselves.

Stdlib only (FastAPI optional); run `python3 tools/console/test_api_reference.py`.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import api_reference as ar  # noqa: E402

SPEC = {
    "openapi": "3.1.0", "info": {"title": "Harness Console", "version": "1.0.0"},
    "paths": {
        "/api/docs": {"get": {"summary": "Docs Index Route", "description": "Every hub document.",
                              "parameters": [{"name": "authorization", "in": "header", "required": False, "schema": {"type": "string"}}],
                              "responses": {"200": {"description": "Successful Response"}}}},
        "/api/docs/{addr}": {"get": {"summary": "Docs Document", "description": "One hub document.",
                                     "parameters": [{"name": "addr", "in": "path", "required": True, "schema": {"type": "string"}},
                                                    {"name": "limit", "in": "query", "required": False, "schema": {"type": "integer", "default": 50}}],
                                     "responses": {"200": {"description": "Successful Response"}, "404": {"description": "Not found"}}}},
        "/api/work/preview": {"post": {"summary": "Work Preview",
                                       "requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/WorkPlan"}}}},
                                       "responses": {"200": {"description": "Successful Response"}}}},
        "/theme.css": {"get": {"summary": "Theme Css", "responses": {"200": {"description": "CSS"}}}},
    },
    "components": {"schemas": {"WorkPlan": {"description": "A staged plan.", "required": ["items"],
                                            "properties": {"items": {"type": "array", "items": {"type": "string"}},
                                                           "note": {"anyOf": [{"type": "string"}, {"type": "null"}]}}}}},
}


class PythonReference(unittest.TestCase):
    def test_addresses(self):
        self.assertEqual(ar.python_address("index"), "api/python")
        self.assertEqual(ar.python_address("autoapi/index"), "api/python/packages")
        self.assertEqual(ar.python_address("autoapi/tools/fleetcore/apps/index"), "api/python/tools/fleetcore/apps")

    def test_links_become_the_docs_pages_routes(self):
        by_uri = {"autoapi/tools/fleetcore/apps/": "api/python/tools/fleetcore/apps",
                  "autoapi/tools/fleetcore/views/": "api/python/tools/fleetcore/views", "": "api/python"}
        body = ('<a href="../views/#tools.fleetcore.views.dash_view">v</a><a href="#local">l</a>'
                '<a href="https://github.com/o/r/blob/x/a.py#L1">s</a><a href="../../../../genindex/">g</a><a href="../../../../">i</a>')
        out = ar.rewrite_links(body, "autoapi/tools/fleetcore/apps/index", by_uri)
        self.assertIn('href="/documentation/api/python/tools/fleetcore/views#tools.fleetcore.views.dash_view"', out)
        self.assertIn('href="#local"', out)
        self.assertIn('href="https://github.com/o/r/blob/x/a.py#L1"', out)
        self.assertEqual(out.count('href="/documentation/api/python"'), 2, "the general index and the front page go to the front page")

    def test_absent_until_built_then_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            apidir = Path(tmp)
            self.assertEqual(ar.python_pages(apidir), [])
            status = ar.python_status(apidir)
            self.assertFalse(status["present"])
            self.assertIn("tools/apidocs/build.py", status["hint"])
            (apidir / "pages-1/autoapi/tools/alpha").mkdir(parents=True)
            (apidir / "pages-1/index.fjson").write_text(json.dumps({"title": "Python API reference", "body": "<h1>x</h1>"}))
            (apidir / "pages-1/autoapi/tools/alpha/index.fjson").write_text(json.dumps({"title": "tools.alpha", "body": '<a href="../../../">up</a>'}))
            (apidir / "manifest.json").write_text(json.dumps({"schema": "apidocs/v1", "built_at": "t", "commit": "c", "pages_dir": "pages-1", "modules": {"tools.alpha": "tools/alpha.py"},
                                                              "pages": [{"docname": "index", "title": "x", "summary": "", "words": 3, "module": "", "kind": "index", "source": ""},
                                                                        {"docname": "autoapi/tools/alpha/index", "title": "tools.alpha", "summary": "Alpha.", "words": 9,
                                                                         "module": "tools.alpha", "kind": "module", "source": "tools/alpha.py"}]}))
            rows = {r["address"]: r for r in ar.python_pages(apidir)}
            self.assertEqual(set(rows), {"api/python", "api/python/tools/alpha"})
            self.assertEqual((rows["api/python/tools/alpha"]["path"], rows["api/python/tools/alpha"]["dir"], rows["api/python/tools/alpha"]["format"]),
                             ("tools/alpha.py", "api/python/tools/", "html"))
            self.assertTrue(ar.python_status(apidir)["present"])
            self.assertIn('href="/documentation/api/python"', ar.python_html("autoapi/tools/alpha/index", apidir))
            # A page the manifest lists but the disk no longer holds (a rebuild swapped in between) is a 404, not a 500.
            (apidir / "pages-1/autoapi/tools/alpha/index.fjson").unlink()
            with self.assertRaises(KeyError):
                ar.python_html("autoapi/tools/alpha/index", apidir)


class HttpReference(unittest.TestCase):
    def test_one_document_per_family_and_an_overview(self):
        rows = {r["address"]: r for r in ar.http_pages(SPEC)}
        self.assertEqual(set(rows), {"api/http", "api/http/docs", "api/http/work", "api/http/site"})
        self.assertEqual({r["section"] for r in rows.values()}, {"API reference"})
        self.assertIn("[`docs`](/documentation/api/http/docs) | 2 |", rows["api/http"]["_markdown"])
        docs = rows["api/http/docs"]["_markdown"]
        self.assertIn("## GET /api/docs/{addr}", docs)
        self.assertIn("| `limit` | query | integer | no |  Default `50`. |", docs)
        self.assertIn("`404` Not found", docs)
        self.assertNotIn("authorization", docs, "the bearer token is said once, on the overview")
        self.assertIn("bearer token", rows["api/http"]["_markdown"])
        work = rows["api/http/work"]["_markdown"]
        self.assertIn("**Request body** (`application/json`): `WorkPlan`.", work)
        self.assertIn("| `items` | array of string | yes |", work)
        self.assertIn("| `note` | string or null | no |", work)
        self.assertEqual(rows["api/http/docs"]["summary"], "GET /api/docs, GET /api/docs/{addr}")
        self.assertEqual(ar.http_pages(None), [])
        self.assertEqual(ar.http_pages({"paths": {}}), [])

    def test_the_consoles_own_document(self):
        try:
            import fastapi  # noqa: F401
        except ImportError:
            self.skipTest("FastAPI is not installed")
        saved = os.environ.get("DASH_CONSOLE_JOBS")
        spec = ar.openapi_spec()
        self.assertEqual(os.environ.get("DASH_CONSOLE_JOBS"), saved, "reading the document changed this process's environment")
        self.assertIsNotNone(spec, "the console's OpenAPI document could not be read")
        self.assertIn("/api/docs/{addr}", spec["paths"])
        rows = {r["address"]: r for r in ar.http_pages(spec)}
        self.assertIn("api/http/docs", rows)
        self.assertIn("One hub document by its address", rows["api/http/docs"]["_markdown"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
