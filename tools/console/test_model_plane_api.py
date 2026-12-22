#!/usr/bin/env python3
"""Tests for the console's door to the Hugging Face model plane (tools/console/model_plane_api.py): the
document is the shared reader's, a plane that is not checked out answers 200 with the reason, a profile
answers 400 for a name that is not a repo, 404 for a repo with no profile and 503 with no plane, a failure
answers 502 without the plane's text, and both routes sit behind the console's token. A stand-in
`bin/model-plane` prints made-up documents, so nothing reaches the node.

    python3 tools/console/test_model_plane_api.py      (needs the console's venv: fastapi)
"""
from __future__ import annotations

import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import model_plane_api  # noqa: E402
from fleetcore import modelplane  # noqa: E402

try:
    from fastapi import FastAPI, Header, HTTPException
    from fastapi.testclient import TestClient
    HAS_FASTAPI = True
except ImportError:  # pragma: no cover - the console's venv has fastapi
    HAS_FASTAPI = False

STUB = """#!/bin/sh
here="$(cd "$(dirname "$0")/.." && pwd)"
printf '%s\\n' "$*" >> "$here/calls.log"
case "$1" in
  json) [ -f "$here/broken" ] && { echo "model-plane: secret detail from the plane" >&2; exit 1; }
        echo '{"schema": "fleet-hf-models/v1", "node": "n", "runtimes": {}, "models": [], "repos": []}' ;;
  account) echo '{"user": "someone", "collections": []}' ;;
  profile) [ -f "$here/broken" ] && { echo "model-plane: secret detail from the plane" >&2; exit 1; }
           if [ "$2" = law-ai ]; then echo '{"repo": "law-ai", "state": "conflict", "roles": []}'
           else echo "model-plane: $2 has no profile (known: law-ai)" >&2; exit 1; fi ;;
esac
"""


@unittest.skipUnless(HAS_FASTAPI, "needs fastapi (the console's venv)")
class ModelPlaneRoutes(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        cmd = self.root / modelplane.BIN
        cmd.parent.mkdir(parents=True)
        cmd.write_text(STUB)
        cmd.chmod(0o755)
        patcher = mock.patch.object(modelplane, "HUB", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

        def require_token(authorization: str | None = Header(default=None)) -> None:
            if authorization != "Bearer t":
                raise HTTPException(status_code=401, detail="token")

        app = FastAPI()
        model_plane_api.add_routes(app, require_token)
        self.client = TestClient(app)
        self.auth = {"Authorization": "Bearer t"}

    def get(self, path: str):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            r = self.client.get(path, headers=self.auth)
        self.log = err.getvalue()
        return r

    def calls(self) -> list[str]:
        log = self.root / modelplane.PLANE / "calls.log"
        return log.read_text().splitlines() if log.exists() else []

    def test_the_document_is_the_readers(self) -> None:
        r = self.get("/api/model-plane")
        self.assertEqual(r.status_code, 200)
        doc = r.json()
        self.assertEqual(doc["schema"], modelplane.SCHEMA)
        self.assertTrue(doc["available"])
        self.assertEqual(doc["plane"]["node"], "n")
        self.assertEqual(doc["account"]["user"], "someone")
        self.assertEqual(self.calls(), ["json", "account collections --json"])

    def test_probe_off_reaches_the_plane_as_offline(self) -> None:
        self.assertEqual(self.get("/api/model-plane?probe=0").status_code, 200)
        self.assertEqual(self.calls()[0], "json --offline")

    def test_no_plane_is_200_with_the_reason(self) -> None:
        shutil.rmtree(self.root / modelplane.PLANE)
        r = self.get("/api/model-plane")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["available"])
        self.assertIn("git submodule update --init projects/model-plane", r.json()["reason"])

    def test_a_profile_and_its_refusals(self) -> None:
        r = self.get("/api/model-plane/profile/law-ai")
        self.assertEqual((r.status_code, r.json()["state"]), (200, "conflict"))
        r = self.get("/api/model-plane/profile/ghost")
        self.assertEqual((r.status_code, r.json()["detail"]), (404, "ghost has no model profile"))
        r = self.get("/api/model-plane/profile/-rf")
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "not a repo name"))
        self.assertNotIn("profile -rf --json", self.calls(), "a name that is not a repo never reaches the plane")
        shutil.rmtree(self.root / modelplane.PLANE)
        r = self.get("/api/model-plane/profile/law-ai")
        self.assertEqual(r.status_code, 503)
        self.assertIn("not checked out", r.json()["detail"])

    def test_a_failing_profile_is_502_without_the_planes_text(self) -> None:
        (self.root / modelplane.PLANE / "broken").touch()
        r = self.get("/api/model-plane/profile/law-ai")
        self.assertEqual(r.status_code, 502)
        self.assertEqual(r.json()["detail"], model_plane_api.UNREADABLE)
        self.assertIn("secret detail", self.log, "the reason goes to the console's log")

    def test_a_reader_bug_is_502_and_logged(self) -> None:
        with mock.patch.object(modelplane, "document", side_effect=RuntimeError("boom")):
            r = self.get("/api/model-plane")
        self.assertEqual((r.status_code, r.json()["detail"]), (502, model_plane_api.UNREADABLE))
        self.assertIn("boom", self.log)

    def test_both_routes_need_the_token(self) -> None:
        for path in ("/api/model-plane", "/api/model-plane/profile/law-ai"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.calls(), [], "nothing ran without the token")

    def test_the_console_adds_the_routes(self) -> None:
        app = (HERE / "app.py").read_text()
        self.assertIn("model_plane_api.add_routes(app, require_token)", app)


if __name__ == "__main__":
    unittest.main()
