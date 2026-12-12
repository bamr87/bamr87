"""claude_telemetry.py: Prometheus/ES reads shaped for the console, no identity leaks, cost labelled."""
import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_telemetry as ct  # noqa: E402

PROM = {
    'count by (__name__)': [{"metric": {"__name__": "claude_code_session_count_total"}, "value": [0, "1"]},
                            {"metric": {"__name__": "claude_code_cost_usage_USD_total"}, "value": [0, "1"]}],
    "token_usage": [{"metric": {"type": "cacheRead", "model": "m1"}, "value": [0, "10130"]},
                    {"metric": {"type": "output", "model": "m1"}, "value": [0, "4"]}],
    "cost_usage": [{"metric": {"model": "m1"}, "value": [0, "0.1015"]}],
    "session_count": [{"metric": {}, "value": [0, "1"]}],
}
SID = "abcdef12-3456-7890-abcd-ef1234567890"
ES = {"hits": {"hits": [{"_source": {"@timestamp": "t", "event": {"action": "api_request"},
                                     "claude": {"session_id": SID, "model": "m1", "cost_usd": 0.1, "user_email": "x@y",
                                                "input_tokens": 2}}}]},
      "aggregations": {"a": {"buckets": [{"key": "api_request", "doc_count": 1}]},
                       "sessions": {"s": {"buckets": [{"key": SID, "doc_count": 1, "last": {"value_as_string": "t"},
                                                       "cost": {"value": 0.1}, "in": {"value": 2}, "out": {"value": 4},
                                                       "cr": {"value": 10130}, "cc": {"value": 9633},
                                                       "models": {"buckets": [{"key": "m1"}]}}]}}}}


def fake_prom(q):
    for k, v in PROM.items():
        if k in q:
            return v
    return []


class Endpoints(unittest.TestCase):
    """Where the module looks for Prometheus and the log store, held to what compose sets."""

    def test_the_fleets_name_is_read_and_the_old_one_still_wins(self):
        default = "http://host.docker.internal:9200"
        self.assertEqual(ct.endpoint({"ES_URL": "http://elasticsearch:9200/"}, ct.ES_ENV, default),
                         "http://elasticsearch:9200")
        self.assertEqual(ct.endpoint({"ES_URL": "http://elasticsearch:9200", "ELASTICSEARCH_URL": "http://es:9200"},
                                     ct.ES_ENV, default), "http://es:9200")
        self.assertEqual(ct.endpoint({"ELASTICSEARCH_URL": "", "ES_URL": "http://elasticsearch:9200"},
                                     ct.ES_ENV, default), "http://elasticsearch:9200")
        self.assertEqual(ct.endpoint({}, ct.ES_ENV, default), default)

    def test_compose_sets_a_name_this_module_reads_on_every_service_that_runs_it(self):
        """The bug this holds: compose set ES_URL, the module read only ELASTICSEARCH_URL, and the console
        fell back to an address rootless Podman cannot reach. Text, not YAML: the test needs no PyYAML."""
        compose = (Path(__file__).resolve().parents[2] / "docker-compose.yml").read_text(encoding="utf-8")
        blocks = re.split(r"^  (?=[a-z][\w-]*:\s*$)", compose, flags=re.M)
        for service in ("console", "devenv"):
            block = next((b for b in blocks if b.startswith(f"{service}:")), None)
            self.assertIsNotNone(block, f"docker-compose.yml has no `{service}:` service on a line of its own")
            for names in (ct.ES_ENV, ct.PROM_ENV):
                set_here = [n for n in names if re.search(rf"^\s+- {n}=\S", block, flags=re.M)]
                self.assertTrue(set_here, f"docker-compose.yml sets none of {names} on {service}")
                self.assertTrue(all(re.search(rf"^\s+- {n}=http://[a-z][\w-]*:\d+", block, flags=re.M)
                                    for n in set_here), f"{service}: {set_here} must be a service address")


class Telemetry(unittest.TestCase):
    def setUp(self):
        ct._cache.clear()

    def test_metrics_totals_and_cost_label(self):
        with mock.patch.object(ct, "_prom_vec", fake_prom):
            m = ct.metrics("1h")
        self.assertEqual(m["totals"]["tokens"], 10134)
        self.assertEqual(m["totals"]["sessions"], 1)
        self.assertEqual(m["cost"]["label"], "API-equivalent (estimate)")
        self.assertEqual(m["totals"]["cost_usd_api_equivalent"], 0.1015)
        self.assertEqual(m["tokens"][0]["type"], "cacheRead")

    def test_window_validated(self):
        with self.assertRaises(ValueError):
            ct.metrics("30d")

    def test_events_shape_no_identity(self):
        with mock.patch.object(ct, "_es", lambda body: ES):
            e = ct.events("24h", None, 5)
        self.assertEqual(e["counts"], {"api_request": 1})
        self.assertEqual(e["sessions"][0]["session"], SID[:8])
        self.assertEqual(e["sessions"][0]["tokens"]["cache_read"], 10130)
        self.assertNotIn("x@y", json.dumps(e))
        self.assertNotIn(SID, json.dumps(e))

    def test_session_filter_rejects_junk(self):
        with self.assertRaises(ValueError):
            ct.events("24h", "a b\"}", 5)

    def test_snapshot_degrades(self):
        def boom(*a, **k):
            raise OSError("down")
        with mock.patch.object(ct, "_prom_vec", boom), mock.patch.object(ct, "_es", boom):
            s = ct.snapshot("24h")
        self.assertIn("error", s["series"])
        self.assertIn("error", s["events"])
        self.assertIn("error", s["metrics"]["sessions"])


if __name__ == "__main__":
    unittest.main()
