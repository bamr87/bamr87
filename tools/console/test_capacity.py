"""No live fleet or credentials needed. Exercise fleetcore, dash, HTTP and JSON-RPC."""
import copy
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "console"))
from fleetcore import capacity, mcp_server  # noqa: E402

BATCH = {"period": "week", "quantity": 20, "resources": [
    {"resource": "GPU", "unit": "min", "supply": 480, "unavailable": 50, "used": 30, "committed": 40, "perJob": 24},
    {"resource": "Output", "unit": "tokens", "supply": 100000, "perJob": 8000},
    {"resource": "Review", "unit": "min", "supply": 0, "perJob": 10, "advisory": True},
]}
MIX = {"resources": [{"resource": "GPU", "unit": "min", "supply": 100},
                     {"resource": "CI", "unit": "min", "supply": 30}],
       "orders": [{"id": "A", "quantity": 8, "accepted": 2, "cancelled": 1, "receipts": 1,
                   "requirements": {"GPU": 20, "CI": 5}},
                  {"id": "B", "quantity": 5, "requirements": {"GPU": 10, "CI": 5}}]}


class Capacity(unittest.TestCase):
    def test_netting(self):
        original = copy.deepcopy(BATCH)
        p = capacity.plan(BATCH)
        self.assertEqual(p["limiting"], ["Output"])
        self.assertEqual((p["feasible"], p["remaining"]), (12, 8))
        self.assertEqual(p["rows"][0]["balance"], 360)
        self.assertEqual(p["rows"][2]["shortfall"], 200)
        self.assertTrue(p["advisoryOnly"])
        self.assertEqual(original, BATCH)
        self.assertEqual(p, capacity.plan(original))

    def test_shared_supply(self):
        p = capacity.plan(MIX)
        self.assertEqual([o["feasible"] for o in p["orders"]], [4, 2])
        self.assertEqual(p["orders"][1]["limiting"], ["GPU", "CI"])
        self.assertEqual([r["remaining"] for r in p["rows"]], [0, 0])
        self.assertEqual([r["shortfall"] for r in p["rows"]], [30, 15])
        reverse = capacity.plan(dict(MIX, orders=MIX["orders"][::-1]))
        self.assertEqual([o["feasible"] for o in reverse["orders"]], [5, 1])

    def test_unknown_and_zero(self):
        for supply, status in [(None, "unknown"), (0, "deferred")]:
            p = capacity.plan(dict(BATCH, resources=[dict(BATCH["resources"][0], supply=supply)]))
            self.assertEqual(p["status"], status)
            self.assertEqual(p["feasible"], 0)
            self.assertEqual(p["rows"][0]["shortfall"], None if supply is None else 600)
        self.assertEqual(capacity.plan(dict(BATCH, quantity=0))["status"], "full")

    def test_bad_inputs(self):
        row = BATCH["resources"][0]
        invalid = [dict(BATCH, quantity=v) for v in (True, 0.1, -1, 2**53, "5", None)]
        invalid += [dict(BATCH, resources=[r]) for r in [dict(row, perJob=0), dict(row, used=-1),
                    dict(row, supply=False), dict(row, advisory=True), dict(row, unit=""), dict(row, perJob=2**52)]]
        invalid += [dict(BATCH, resources=[row, dict(row, resource=" gpu ")]), dict(BATCH, apply=True),
                    dict(BATCH, orders=[]), dict(BATCH, schema="v2"), dict(MIX, orders=MIX["orders"] * 2),
                    dict(MIX, orders=[dict(MIX["orders"][0], receipts=10)]),
                    dict(MIX, orders=[dict(MIX["orders"][0], requirements={"X": 2})])]
        for bad in invalid:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                capacity.plan(bad)

    def test_conservation(self):
        rng = random.Random(36)
        for _ in range(100):
            case = copy.deepcopy(MIX)
            for r in case["resources"]:
                r.update(supply=rng.randrange(200), used=rng.randrange(20), committed=rng.randrange(20))
            p = capacity.plan(case)
            for r in p["rows"]:
                self.assertLessEqual(r["allocated"], max(0, r["balance"]))
                self.assertEqual(r["remaining"] + r["allocated"], r["balance"])
            for o in p["orders"]:
                self.assertEqual(o["remaining"] + o["feasible"], o["needed"])

    def test_dash(self):
        for case in (MIX, BATCH, dict(BATCH, apply=True)):
            result = subprocess.run(["bash", str(TOOLS / "dash"), "capacity"], input=json.dumps(case),
                                    text=True, capture_output=True, cwd=TOOLS.parent, timeout=15)
            if "apply" in case:
                self.assertNotEqual(result.returncode, 0)
            else:
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), capacity.plan(case))

    def test_rpc(self):
        self.assertTrue(mcp_server.TOOLS["fleet_capacity"]["annotations"]["readOnlyHint"])
        result = mcp_server.handle({"id": 1, "method": "tools/call", "jsonrpc": "2.0",
                                    "params": {"name": "fleet_capacity", "arguments": {"scenario": MIX}}})
        self.assertEqual(json.loads(result["result"]["content"][0]["text"]), capacity.plan(MIX))

    def test_api(self):
        try:
            from fastapi.testclient import TestClient
        except ImportError:
            self.skipTest("install console requirements for HTTP tests")
        import app
        path = "/api/capacity/preview"
        with patch.dict(os.environ, DASH_CONSOLE_TOKEN="capacity-fixture"), patch.object(app.core, "work_board") as work:
            client = TestClient(app.app, base_url="http://127.0.0.1:4001")
            self.assertEqual(client.post(path, json=BATCH).status_code, 401)
            client.headers["Authorization"] = "Bearer capacity-fixture"
            for case in (BATCH, MIX):
                self.assertEqual(client.post(path, json=case).json(), capacity.plan(case))
            self.assertEqual(client.post(path, json=dict(MIX, apply=True)).status_code, 422)
            work.assert_not_called()


if __name__ == "__main__":
    unittest.main()
