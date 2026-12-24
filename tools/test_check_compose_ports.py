#!/usr/bin/env python3
# ============================================================================
# File:          tools/test_check_compose_ports.py
# Purpose:       Tests for tools/check_compose_ports.py: every way a compose
#                file opens a port beyond loopback, both port forms, Compose's
#                merge tags, and the list of overlays allowed to.
# Usage:         python3 tools/test_check_compose_ports.py
# ============================================================================

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_compose_ports as ccp  # noqa: E402


class OneEntry(unittest.TestCase):
    def test_loopback_forms_pass(self):
        for port in (
            "127.0.0.1:9090:9090",
            "127.0.0.1:${PROMETHEUS_PORT:-9090}:9090",
            "127.0.0.1:5353:5353/udp",
            {"target": 80, "published": "8080", "host_ip": "127.0.0.1"},
        ):
            with self.subTest(port=port):
                self.assertTrue(ccp.on_loopback(port))

    def test_every_open_form_fails(self):
        # All but the first got past the harmonizer's T1 rule on 2026-12-23.
        for port in (
            "9090:9090",
            "${PROMETHEUS_PORT:-9090}:9090",
            "0.0.0.0:${PROMETHEUS_PORT:-9090}:9090",
            "192.168.1.5:${PROMETHEUS_PORT:-9090}:9090",
            "[::]:${PROMETHEUS_PORT:-9090}:9090",
            "${BIND:-127.0.0.1}:9090:9090",
            "9090",
            9090,
            {"target": 80, "published": "8080"},
            {"target": 80, "published": "8080", "host_ip": "0.0.0.0"},
        ):
            with self.subTest(port=port):
                self.assertFalse(ccp.on_loopback(port))


class WholeTree(unittest.TestCase):
    def tree(self, **overlays):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "compose" / "overrides").mkdir(parents=True)
        (root / "docker-compose.yml").write_text(
            'services:\n  db:\n    image: postgres\n  web:\n    ports:\n      - "127.0.0.1:80:80"\n')
        for name, text in overlays.items():
            (root / "compose" / f"{name}.yml").write_text(text)
        return root

    def test_an_open_port_is_named_with_its_file_and_service(self):
        root = self.tree(node='services:\n  db:\n    ports: !override\n      - "5432:5432"\n')
        failures, _ = ccp.check(root, {})
        self.assertEqual(failures, ["compose/node.yml: db: 5432:5432 is not bound to 127.0.0.1"])

    def test_a_projects_override_is_read_too(self):
        root = self.tree()
        (root / "compose/overrides/app.yml").write_text('services:\n  api:\n    ports: !override\n      - "8000:8000"\n')
        failures, _ = ccp.check(root, {})
        self.assertEqual(failures, ["compose/overrides/app.yml: api: 8000:8000 is not bound to 127.0.0.1"])

    def test_a_reset_and_an_empty_service_publish_nothing(self):
        root = self.tree(node="services:\n  web:\n    ports: !reset []\n  db:\n")
        self.assertEqual(ccp.check(root, {}), ([], []))

    def test_a_declared_lan_overlay_is_reported_not_failed(self):
        root = self.tree(lan='services:\n  web:\n    ports: !override\n      - "80:80"\n')
        self.assertEqual(ccp.check(root, {"compose/lan.yml": "a reason"}),
                         ([], ["compose/lan.yml: 1 port(s) open by design: a reason"]))

    def test_an_exemption_nothing_needs_any_more_fails(self):
        root = self.tree(lan='services:\n  web:\n    ports: !override\n      - "127.0.0.1:80:80"\n')
        failures, _ = ccp.check(root, {"compose/lan.yml": "a reason", "compose/gone.yml": "a reason"})
        self.assertEqual(len(failures), 2)


class TheHub(unittest.TestCase):
    def test_the_committed_compose_files_pass(self):
        failures, _ = ccp.check(Path(__file__).resolve().parent.parent, ccp.LAN_OVERLAYS)
        self.assertEqual(failures, [])


if __name__ == "__main__":
    unittest.main()
