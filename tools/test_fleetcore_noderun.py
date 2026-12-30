#!/usr/bin/env python3
"""
Tests for tools/fleetcore/noderun.py and the `--node` half of `tools/dash dev`
(ADR 0023 decision 3): a command meant for a node runs in the node's checkout over
one SSH connection of its own, a followed stack's allocated ports come with it, and
on the edge or on the node itself there is no SSH at all.

No network and no Docker: a stub `ssh` (and `docker`) on PATH writes down its argv.

    python3 tools/test_fleetcore_noderun.py
"""
from __future__ import annotations

import os
import shlex
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from fleetcore import nodes, noderun as nr  # noqa: E402

REGISTRY = {"projects": {
    "bamr87": {"host": "hub", "services": {"dash": {"port": 4000, "served_by": "devenv"}, "console": {"port": 4001},
                                           "langgraph": {"port": 8120}}},
    "app": {"host": "compose", "services": {"web": {"port": 8111}, "site": {"port": 4010, "livereload": 35730}},
            "debug": {"web": {"port": 5710}}, "unique": {"neo4j": [7474, 7687]}}}}


def model(**hosts) -> nodes.Model:
    raw = {"mac": {"role": "edge", "docker": "local"},
           "box": {"role": "workload", "docker": "ssh://box", "ssh": "box", "checkout": "~/hub", "hostname": "boxname"}}
    raw.update(hosts)
    return nodes.load_model({"nodes": {"edge": "mac", "hosts": raw}, "containers": {}})


def inner(command: str) -> str:
    """The script inside `bash -lc '<script>'`."""
    parts = shlex.split(command)
    assert parts[:2] == ["bash", "-lc"] and len(parts) == 3, parts
    return parts[2]


class StackPorts(unittest.TestCase):
    def test_following_a_project_carries_every_allocated_port(self):
        self.assertEqual([p for _, p in nr.stack_ports(["dev", "logs", "app", "web"], REGISTRY)],
                         [8111, 4010, 35730, 5710, 7474, 7687])

    def test_the_core_carries_only_the_services_named(self):
        # The link already carries the core; asking for 4001 again would take the native console's port.
        self.assertEqual(nr.stack_ports(["dev", "logs", "hub"], REGISTRY), [])
        self.assertEqual(nr.stack_ports(["dev", "logs", "hub", "langgraph", "--profile", "langchain"], REGISTRY),
                         [("langgraph", 8120)])

    def test_nothing_else_opens_a_port(self):
        for args in (["up"], ["dev", "up", "app"], ["dev", "logs", "app", "--once"], ["dev", "logs"], ["dev", "logs", "nope"]):
            self.assertEqual(nr.stack_ports(args, REGISTRY), [], args)


class Command(unittest.TestCase):
    def test_the_node_runs_its_own_checkout_in_a_login_shell(self):
        self.assertEqual(inner(nr.remote_command("~/my hub", ["dev", "up", "a b"])),
                         "cd \"$HOME\"/'my hub' && exec tools/dash dev up 'a b'")
        self.assertEqual(inner(nr.remote_command("/srv/hub", ["up"])), "cd /srv/hub && exec tools/dash up")

    def test_an_argument_cannot_become_a_second_command(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tools").mkdir()
            dash = Path(d) / "tools" / "dash"
            dash.write_text('#!/bin/sh\nfor a in "$@"; do printf "<%s>" "$a"; done\n', encoding="utf-8")
            dash.chmod(0o755)
            out = subprocess.run(["sh", "-c", nr.remote_command(d, ["dev", "up", "x; touch owned", "$(id)"])],
                                 capture_output=True, text=True, cwd=d)
            self.assertTrue(out.stdout.endswith("<dev><up><x; touch owned><$(id)>"), out)
            self.assertFalse((Path(d) / "owned").exists())

    def test_only_the_named_switches_travel(self):
        with mock.patch.dict(os.environ, {"DEBUGPY_ENABLE": "1", "GH_TOKEN": "secret-value"}):
            script = inner(nr.remote_command("~/hub", ["dev", "up", "app"]))
        self.assertIn("export DEBUGPY_ENABLE=1 && ", script)
        self.assertNotIn("secret-value", script)

    def test_forwards_are_loopback_on_a_connection_of_their_own(self):
        argv = nr.ssh_argv(model().hosts["box"], ["dev", "logs", "app"], [("web", 8111)], tty=False,
                           banner=nr.banner_for([("web", 8111)]))
        self.assertEqual(argv[argv.index("-L") + 1], "127.0.0.1:8111:127.0.0.1:8111")
        self.assertIn("ControlPath=none", argv)
        self.assertIn("ExitOnForwardFailure=yes", argv)
        self.assertEqual(argv[-2], "box")
        # What the debug tasks' `endsPattern` waits for (.vscode/tasks.json).
        self.assertIn("ports held on 127.0.0.1: web 8111", inner(argv[-1]))

    def test_a_followed_log_ends_on_the_node_when_it_ends_here(self):
        # Seen on x870e, 2026-12-29: with no terminal, `logs -f` outlived the ssh that ran it.
        host = model().hosts["box"]
        self.assertIn("-tt", nr.ssh_argv(host, ["dev", "logs", "app"], [], tty=False))
        for args in (["dev", "logs", "app", "--once"], ["dev", "up", "app"]):
            self.assertFalse({"-t", "-tt"} & set(nr.ssh_argv(host, args, [], tty=False)), args)

    def test_a_debug_task_is_released_even_when_nothing_is_left_to_forward(self):
        # A second session, or the node itself: the task waits for this line either way.
        argv = nr.ssh_argv(model().hosts["box"], ["dev", "logs", "app"], [], tty=False, banner=nr.banner_for([("web", 8111)]))
        self.assertNotIn("-L", argv)
        self.assertIn("ports held on 127.0.0.1: web 8111", inner(argv[-1]))
        m = model()
        with mock.patch.object(nr.nodes, "load_model", return_value=m), mock.patch.object(nr, "here", return_value=True), \
                mock.patch.object(nr, "stack_ports", return_value=[("web", 8111)]), mock.patch.object(os, "execv", side_effect=SystemExit) as execv, \
                mock.patch.dict(os.environ, {"DASH_DEV_NODE": "box"}), mock.patch("builtins.print") as said:
            self.assertRaises(SystemExit, nr.main, ["box", "--", "dev", "logs", "app"])
            self.assertNotIn("DASH_DEV_NODE", os.environ)
        said.assert_called_once_with("ports held on 127.0.0.1: web 8111")
        self.assertEqual(execv.call_args.args[1][1:], ["dev", "logs", "app"])

    def test_a_port_already_held_here_is_seen(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            port = s.getsockname()[1]
            self.assertTrue(nr.held(port))
        self.assertFalse(nr.held(port))


class Here(unittest.TestCase):
    def on(self, hostname: str, node: str) -> bool:
        m = model()
        with mock.patch.object(socket, "gethostname", return_value=hostname):
            return nr.here(m, m.hosts[node])

    def test_the_node_knows_itself_and_is_not_the_edge(self):
        self.assertTrue(self.on("boxname.local", "box"))
        self.assertFalse(self.on("boxname.local", "mac"))

    def test_any_other_machine_is_the_edge(self):
        self.assertTrue(self.on("some-laptop", "mac"))
        self.assertFalse(self.on("some-laptop", "box"))


class DashDev(unittest.TestCase):
    """`tools/dash dev … --node`, end to end against the committed nodes: block."""

    def setUp(self):
        fleet = yaml.safe_load((ROOT / "_data" / "fleet.yml").read_text(encoding="utf-8"))
        self.edge = fleet["nodes"]["edge"]
        self.node, self.host = next((k, h) for k, h in fleet["nodes"]["hosts"].items() if h.get("ssh"))
        if socket.gethostname().split(".")[0].lower() == str(self.host.get("hostname") or "").lower():
            self.skipTest("this machine is the node")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name in ("ssh", "docker"):
            stub = Path(self.tmp.name) / name
            stub.write_text(f'#!/bin/sh\nprintf "{name} %s\\n" "$*" >> "{self.tmp.name}/log"\n', encoding="utf-8")
            stub.chmod(0o755)

    def dash(self, *args, **env):
        proc = subprocess.run([str(ROOT / "tools" / "dash"), *args], capture_output=True, text=True, timeout=120,
                              stdin=subprocess.DEVNULL,
                              env={**os.environ, "PATH": self.tmp.name + os.pathsep + os.environ["PATH"],
                                   "PYTHON": sys.executable, **env})
        log = Path(self.tmp.name) / "log"
        return proc, log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    def test_node_goes_over_ssh_and_starts_nothing_here(self):
        for form in (("dev", "up", "djangoerp", "--node", self.node), ("dev", "--node=" + self.node, "up", "djangoerp")):
            (Path(self.tmp.name) / "log").unlink(missing_ok=True)
            proc, calls = self.dash(*form)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(len(calls), 1, calls)
            self.assertTrue(calls[0].startswith("ssh ") and f" {self.host['ssh']} " in calls[0], calls)
            self.assertIn("exec tools/dash dev up djangoerp", calls[0])
            self.assertNotIn("--node", calls[0])

    def test_the_default_node_is_followed_and_the_edge_overrides_it(self):
        _, calls = self.dash("dev", "ps", "--all", DASH_DEV_NODE=self.node)
        self.assertTrue(calls and calls[0].startswith("ssh "), calls)
        (Path(self.tmp.name) / "log").unlink()
        _, calls = self.dash("dev", "ps", "hub", "--node", self.edge, DASH_DEV_NODE=self.node)
        self.assertTrue(calls and all(c.startswith("docker ") for c in calls), calls)

    def test_an_exec_keeps_its_own_flags(self):
        _, calls = self.dash("dev", "exec", "djangoerp", "web", "tool", "--node", "5", DASH_DEV_NODE=self.node)
        self.assertIn("exec tools/dash dev exec djangoerp web tool --node 5", calls[0])

    def test_a_registry_question_is_answered_here(self):
        proc, calls = self.dash("dev", "list", DASH_DEV_NODE=self.node)
        self.assertEqual((proc.returncode, calls), (0, []), proc.stderr)

    def test_an_unknown_or_missing_node_is_refused(self):
        for args in (("dev", "up", "djangoerp", "--node", "nowhere"), ("dev", "up", "djangoerp", "--node"), ("node", "run", self.node)):
            proc, calls = self.dash(*args)
            self.assertEqual((proc.returncode, calls), (2, []), (args, proc.stderr))


if __name__ == "__main__":
    unittest.main(verbosity=1)
