#!/usr/bin/env python3
"""Tests for the console's door to the space map (tools/console/space_api.py): both routes answer the shared reader's
documents for the instance the console shows, a repository that is not checked out is 200 with the reason, one nobody
registered is 404, a finding there is no such thing as is 400, and both sit behind the console's token.

    python3 tools/console/test_space_api.py      (needs the console's venv: fastapi)
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import space_api  # noqa: E402

try:
    from fastapi import FastAPI, Header, HTTPException
    from fastapi.testclient import TestClient
    HAS_FASTAPI = True
except ImportError:  # pragma: no cover - the console's venv has fastapi
    HAS_FASTAPI = False


@unittest.skipUnless(HAS_FASTAPI, "needs fastapi (the console's venv)")
class SpaceRoutes(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "_data").mkdir()
        (self.root / "_data" / "fleet.yml").write_text("hub: {repo: o/hub}\n", encoding="utf-8")
        (self.root / "_data" / "projects.yml").write_text("".join(
            f"- {{name: {n}, repo_url: 'https://github.com/o/{n}', submodule_path: projects/{n}}}\n" for n in ("app", "gone")), encoding="utf-8")
        app_dir = self.root / "projects" / "app"
        (app_dir / "docs").mkdir(parents=True)
        (app_dir / "docs" / "big.png").write_bytes(b"\x00" * 600 * 1024)
        (app_dir / "a.md").write_text("big.png\n", encoding="utf-8")
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
        who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        for args in (["init", "-q"], ["add", "-A"], [*who, "commit", "-q", "-m", "c"]):
            subprocess.run(["git", "-C", str(app_dir), *args], check=True, env=env)

        def require_token(authorization: str | None = Header(default=None)) -> None:
            if authorization != "Bearer t":
                raise HTTPException(status_code=401, detail="token")

        app = FastAPI()
        space_api.add_routes(app, require_token, lambda: self.root)
        self.client = TestClient(app)

    def get(self, url: str, status: int = 200) -> dict:
        r = self.client.get(url, headers={"Authorization": "Bearer t"})
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def test_the_fleet_and_its_brief(self):
        full = self.get("/api/space")
        self.assertEqual((full["schema"], [r["name"] for r in full["repos"]]), ("fleet-space/v1", ["app"]))
        self.assertEqual({d["name"] for d in full["absent"]}, {"hub", "gone"})
        brief = self.get("/api/space?view=brief")["repos"][0]
        self.assertEqual((brief["name"], brief["findings"], "kinds" in brief), ("app", {"heavy-image": 1}, False))

    def test_a_repository_file_by_file_and_one_folder_of_it(self):
        full = self.get("/api/space/app")
        self.assertEqual([r[0] for r in full["files_table"]], ["a.md", "docs/big.png"])
        brief = self.get("/api/space/app?view=brief&path=docs&rule=heavy-image")
        self.assertEqual((brief["files"], [f["rule"] for f in brief["findings"]]), (1, ["heavy-image"]))
        self.assertNotIn("files_table", brief)

    def test_one_that_is_not_checked_out_is_an_answer(self):
        doc = self.get("/api/space/gone")
        self.assertEqual((doc["available"], doc["reason"]), (False, "not checked out here"))

    def test_what_does_not_exist_is_refused(self):
        self.assertIn("nope", self.get("/api/space/nope", 404)["detail"])
        self.assertIn("nowhere", self.get("/api/space/app?view=brief&path=nowhere", 404)["detail"])
        self.assertIn("rule", self.get("/api/space/app?view=brief&rule=nonsense", 400)["detail"])
        self.get("/api/space?view=everything", 422)

    def test_both_routes_need_the_token(self):
        for url in ("/api/space", "/api/space/app"):
            self.assertEqual(self.client.get(url).status_code, 401)


if __name__ == "__main__":
    unittest.main()
