#!/usr/bin/env python3
"""Tests for the console's door to the xe meter (tools/console/xe_api.py): the latest report is read
without measuring, refresh=1 measures, a failure answers 502 without the exception's text, and the
route sits behind the console's token.

    python3 tools/console/test_xe_api.py      (needs the console's venv: fastapi)
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import xe_api  # noqa: E402
import xe_meter.meter as xe_meter  # noqa: E402

try:
    from fastapi import FastAPI, Header, HTTPException
    from fastapi.testclient import TestClient
    HAS_FASTAPI = True
except ImportError:  # pragma: no cover - the console's venv has fastapi
    HAS_FASTAPI = False


@unittest.skipUnless(HAS_FASTAPI, "needs fastapi (the console's venv)")
class XeMeterRoute(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.reports = Path(tmp.name)
        patcher = mock.patch.object(xe_meter, "REPORTS", self.reports)
        patcher.start()
        self.addCleanup(patcher.stop)

        def require_token(authorization: str | None = Header(default=None)) -> None:
            if authorization != "Bearer t":
                raise HTTPException(status_code=401, detail="token")

        app = FastAPI()
        xe_api.add_routes(app, require_token)
        self.client = TestClient(app)
        self.auth = {"Authorization": "Bearer t"}

    def write_latest(self, doc: dict) -> None:
        (self.reports / "latest.json").write_text(json.dumps(doc))

    def test_latest_report_is_read_without_measuring(self) -> None:
        self.write_latest({"hour": "2026-12-12T22:00", "totals": {}})
        with mock.patch.object(xe_meter, "main", side_effect=AssertionError("measured")):
            r = self.client.get("/api/xe/meter", headers=self.auth)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["hour"], "2026-12-12T22:00")

    def test_refresh_measures_again(self) -> None:
        self.write_latest({"hour": "old"})
        with mock.patch.object(xe_meter, "main", side_effect=lambda: self.write_latest({"hour": "new"})) as main:
            r = self.client.get("/api/xe/meter?refresh=1", headers=self.auth)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["hour"], "new")
        main.assert_called_once()

    def test_failure_answers_502_without_the_exception_text(self) -> None:
        with mock.patch.object(xe_meter, "main", side_effect=OSError("/secret/path unreadable")), \
                contextlib.redirect_stderr(io.StringIO()) as log:
            r = self.client.get("/api/xe/meter", headers=self.auth)
        self.assertEqual(r.status_code, 502)
        self.assertEqual(r.json()["detail"], xe_api.UNREADABLE)
        self.assertNotIn("/secret/path", r.text)
        self.assertIn("/secret/path", log.getvalue())

    def test_the_route_needs_the_token(self) -> None:
        self.write_latest({"hour": "h"})
        self.assertEqual(self.client.get("/api/xe/meter").status_code, 401)


if __name__ == "__main__":
    unittest.main()
