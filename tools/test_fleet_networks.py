#!/usr/bin/env python3
# ============================================================================
# File:          tools/test_fleet_networks.py
# Description:   Tests for tools/fleet_networks.py: which engines need an
#                upstream DNS server on new networks, which networks a compose
#                config uses, and what is created, re-created or only reported.
#                Stdlib only; no Docker (a fake runner answers each command).
# Author:        bamr87
# Created:       2026-12-03
# Last Modified: 2026-12-03
# Version:       1.0.0
# Usage:         python3 tools/test_fleet_networks.py
# ============================================================================
#
# Found on the SteamOS node on 2026-12-03: every network compose created had no
# upstream resolver, so it-journey's Jekyll could not reach rubygems.org while
# the hand-made `fleet` and `fleet-net` (created with --dns 169.254.1.1) could.

import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fleet_networks as fn  # noqa: E402

DNS = fn.PASTA_DNS


def runner(answers):
    """A fake `run`: the first answer whose key prefixes the argv, else rc 1."""
    calls = []

    def run(args):
        calls.append(args)
        for prefix, result in answers:
            if args[:len(prefix)] == prefix:
                return result
        return 1, "", "not stubbed"
    run.calls = calls
    return run


class EngineDns(unittest.TestCase):
    INFO = ["docker", "info"]

    def test_rootless_podman_with_pasta_gets_the_forwarder(self):
        run = runner([(self.INFO, (0, "true pasta", ""))])
        self.assertEqual(fn.network_dns(run, env={}), DNS)

    def test_docker_needs_nothing(self):
        # Docker's info has no .Host, so the template fails.
        run = runner([(self.INFO, (1, "", 'template: :1:7: executing "" at <.Host.Security.Rootless>'))])
        self.assertEqual(fn.network_dns(run, env={}), "")

    def test_rootful_podman_needs_nothing(self):
        run = runner([(self.INFO, (0, "false pasta", ""))])
        self.assertEqual(fn.network_dns(run, env={}), "")

    def test_the_environment_overrides_the_probe(self):
        run = runner([(self.INFO, (0, "true pasta", ""))])
        self.assertEqual(fn.network_dns(run, env={"FLEET_NETWORK_DNS": "off"}), "")
        self.assertEqual(fn.network_dns(run, env={"FLEET_NETWORK_DNS": "10.0.2.3"}), "10.0.2.3")
        self.assertEqual(run.calls, [], "an override must not probe the engine")


class UsedNetworks(unittest.TestCase):
    def test_a_service_without_networks_joins_default(self):
        cfg = {"services": {"web": {"networks": None}}, "networks": {"default": {"name": "p_default"}}}
        self.assertEqual(fn.used_networks(cfg), {"default": {"name": "p_default"}})

    def test_named_networks_and_an_external_one(self):
        cfg = {"services": {"web": {"networks": {"default": None, "fleet-net": None}}},
               "networks": {"default": {"name": "p_default"}, "fleet-net": {"name": "fleet-net", "external": True},
                            "unused": {"name": "p_unused"}}}
        self.assertEqual(sorted(fn.used_networks(cfg)), ["default", "fleet-net"])

    def test_network_mode_joins_nothing(self):
        cfg = {"services": {"agent": {"network_mode": "host"}}, "networks": {}}
        self.assertEqual(fn.used_networks(cfg), {})


def inspector(table):
    return lambda name: table.get(name)


class Plan(unittest.TestCase):
    def test_nothing_happens_where_no_dns_is_needed(self):
        self.assertEqual(fn.plan("p", {"default": {}}, "", inspector({})), [])

    def test_a_missing_network_is_created_with_compose_labels(self):
        acts = fn.plan("it-journey", {"default": {"name": "it-journey_default"}}, DNS, inspector({}))
        self.assertEqual(acts, [("create", "it-journey_default",
                                 {fn.PROJECT_LABEL: "it-journey", fn.NETWORK_LABEL: "default"})])

    def test_a_network_that_already_has_it_is_left_alone(self):
        have = {"p_default": {"dns": [DNS], "labels": {fn.PROJECT_LABEL: "p"}, "attached": True}}
        self.assertEqual(fn.plan("p", {"default": {"name": "p_default"}}, DNS, inspector(have)), [])

    def test_an_empty_network_without_it_is_recreated(self):
        have = {"p_default": {"dns": [], "labels": {fn.PROJECT_LABEL: "p", "keep": "me"}, "attached": False}}
        [(action, name, labels)] = fn.plan("p", {"default": {"name": "p_default"}}, DNS, inspector(have))
        self.assertEqual((action, name), ("recreate", "p_default"))
        self.assertEqual(labels["keep"], "me", "a re-created network keeps its labels")

    def test_a_network_in_use_is_reported_not_pulled_away(self):
        have = {"p_default": {"dns": [], "labels": {fn.PROJECT_LABEL: "p"}, "attached": True}}
        [(action, _, _)] = fn.plan("p", {"default": {"name": "p_default"}}, DNS, inspector(have))
        self.assertEqual(action, "warn")

    def test_another_projects_network_is_never_touched(self):
        have = {"shared": {"dns": [], "labels": {fn.PROJECT_LABEL: "other"}, "attached": False}}
        [(action, _, _)] = fn.plan("p", {"x": {"name": "shared"}}, DNS, inspector(have))
        self.assertEqual(action, "warn")

    def test_external_and_compose_only_networks_are_skipped(self):
        nets = {"fleet-net": {"name": "fleet-net", "external": True},
                "backend": {"name": "p_backend", "internal": True},
                "fixed": {"name": "p_fixed", "ipam": {"config": [{"subnet": "10.9.0.0/24"}]}},
                "plain": {"name": "p_plain", "ipam": {}}}
        acts = {name: action for action, name, _ in fn.plan("p", nets, DNS, inspector({}))}
        self.assertEqual(acts, {"p_backend": "skip", "p_fixed": "skip", "p_plain": "create"})


class Apply(unittest.TestCase):
    def test_create_passes_dns_and_labels(self):
        run = runner([(["docker", "network", "create"], (0, "", ""))])
        out = io.StringIO()
        rc = fn.apply([("create", "p_default", {fn.PROJECT_LABEL: "p", fn.NETWORK_LABEL: "default"})],
                      DNS, "p", runner=run, out=out)
        self.assertEqual(rc, 0)
        self.assertEqual(run.calls[0], ["docker", "network", "create", "--dns", DNS,
                                        "--label", f"{fn.NETWORK_LABEL}=default",
                                        "--label", f"{fn.PROJECT_LABEL}=p", "p_default"])
        self.assertIn("created with DNS", out.getvalue())

    def test_recreate_removes_first(self):
        run = runner([(["docker", "network"], (0, "", ""))])
        fn.apply([("recreate", "p_default", {fn.PROJECT_LABEL: "p"})], DNS, "p", runner=run, out=io.StringIO())
        self.assertEqual([c[:3] for c in run.calls], [["docker", "network", "rm"], ["docker", "network", "create"]])

    def test_a_warning_names_the_fix(self):
        out = io.StringIO()
        fn.apply([("warn", "p_default", "has no upstream DNS and containers are attached")], DNS, "p",
                 runner=runner([]), out=out)
        self.assertIn("fix: stop p", out.getvalue())


class Inspect(unittest.TestCase):
    def test_parses_dns_labels_and_attachment(self):
        run = runner([(["docker", "network", "inspect"], (0, '["169.254.1.1"]\t{"com.docker.compose.project":"p"}', "")),
                      (["docker", "ps"], (0, "abc123", ""))])
        self.assertEqual(fn.inspect_network("p_default", run),
                         {"dns": [DNS], "labels": {fn.PROJECT_LABEL: "p"}, "attached": True})

    def test_a_missing_network_is_none(self):
        self.assertIsNone(fn.inspect_network("nope", runner([])))

    def test_null_fields_read_as_empty(self):
        run = runner([(["docker", "network", "inspect"], (0, "null\tnull", "")), (["docker", "ps"], (0, "", ""))])
        self.assertEqual(fn.inspect_network("p_default", run), {"dns": [], "labels": {}, "attached": False})


class EnsureExternalNetwork(unittest.TestCase):
    """`ensure fleet-net`, which every `dash dev up` runs. On Docker the
    template inspect_network uses names a Podman-only field and fails, so an
    existing network read as missing, the create failed with "already exists",
    and the launcher died before anything started (review, 2026-12-03)."""

    def engine(self, kind, exists, create_ok=True, dns=()):
        calls, state = [], {"exists": exists}

        def run(args):
            calls.append(args)
            if args[:2] == ["docker", "info"]:
                return (0, "true pasta", "") if kind == "podman" else (1, "", "template: no .Host")
            if args[:3] == ["docker", "network", "inspect"]:
                if not state["exists"]:
                    return 1, "", "no such network"
                if "--format" in args:
                    if kind != "podman":
                        return 1, "", 'template: map has no entry for key "NetworkDNSServers"'
                    return 0, json.dumps(list(dns)) + "\t{}", ""
                return 0, "[{}]", ""
            if args[:3] == ["docker", "network", "create"]:
                if create_ok:
                    state["exists"] = True
                    return 0, "", ""
                return 1, "", "network with name fleet-net already exists"
            if args[:2] == ["docker", "ps"]:
                return 0, "", ""
            return 1, "", "unexpected"
        run.calls = calls
        run.state = state
        return run

    def test_an_existing_network_on_docker_is_left_alone(self):
        run = self.engine("docker", exists=True)
        self.assertEqual(fn.ensure("fleet-net", runner=run, env={}, out=io.StringIO()), 0)
        self.assertFalse([c for c in run.calls if c[:3] == ["docker", "network", "create"]], run.calls)

    def test_a_missing_network_on_docker_is_created_without_dns(self):
        run = self.engine("docker", exists=False)
        self.assertEqual(fn.ensure("fleet-net", runner=run, env={}, out=io.StringIO()), 0)
        create = [c for c in run.calls if c[:3] == ["docker", "network", "create"]]
        self.assertEqual(create, [["docker", "network", "create", "fleet-net"]])

    def test_losing_a_create_race_is_not_a_failure(self):
        run = self.engine("docker", exists=False, create_ok=False)
        orig = run
        def racing(args):
            r = orig(args)
            if args[:3] == ["docker", "network", "create"]:
                orig.state["exists"] = True  # another `up` made it meanwhile
            return r
        self.assertEqual(fn.ensure("fleet-net", runner=racing, env={}, out=io.StringIO()), 0)

    def test_a_network_that_cannot_be_created_fails(self):
        run = self.engine("docker", exists=False, create_ok=False)
        self.assertEqual(fn.ensure("fleet-net", runner=run, env={}, out=io.StringIO()), 1)

    def test_on_podman_a_network_without_dns_is_reported(self):
        out = io.StringIO()
        self.assertEqual(fn.ensure("fleet-net", runner=self.engine("podman", exists=True), env={}, out=out), 0)
        self.assertIn("no upstream DNS", out.getvalue())
        out = io.StringIO()
        fn.ensure("fleet-net", runner=self.engine("podman", exists=True, dns=[DNS]), env={}, out=out)
        self.assertEqual(out.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
