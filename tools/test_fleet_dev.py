#!/usr/bin/env python3
# ============================================================================
# File:          tools/test_fleet_dev.py
# Description:   Tests for the fleet dev stack's launcher (tools/fleet-dev.sh)
#                and its smoke test (tools/fleet_smoke.py): every compose-hosted
#                project selects a service, compose profiles reach compose as
#                global flags, the hub is found under the compose project that
#                is running, and `check` holds what is deployed.
#                Also the PyYAML interpreter probe tools/dash shares
#                with fleet-dev.sh (issue #1072).
#                Bare interpreter + PyYAML; no network, no Docker (a stub
#                `docker` records what the launcher would have run).
# Author:        bamr87
# Created:       2026-11-17
# Last Modified: 2026-12-02
# Version:       1.1.0
# Usage:         python3 tools/test_fleet_dev.py
#                run by tools/run-all-tests.sh
# ============================================================================
#
# Each test is something a local deploy of the workspace found on 2026-11-17:
# `dash dev up zer0-cms` answered "no service selected", the smoke test called
# a healthy console absent, and a check with only part of the fleet up reported
# every project nobody had started as a regression.

import contextlib
import io
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import types
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import fleet_smoke as fs  # noqa: E402

with open(os.path.join(ROOT, "_data", "ports.yml"), encoding="utf-8") as fh:
    PORTS = yaml.safe_load(fh)
PROJECTS = PORTS["projects"]
with open(os.path.join(ROOT, "_data", "fleet.yml"), encoding="utf-8") as fh:
    GROUPS = ((yaml.safe_load(fh) or {}).get("containers") or {}).get("groups") or {}


def compose_projects():
    """Compose-hosted projects whose submodule is checked out here."""
    for name, spec in PROJECTS.items():
        if (spec or {}).get("host") != "compose":
            continue
        path = os.path.join(ROOT, spec["compose"])
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                yield name, spec, yaml.safe_load(fh) or {}


def service_profile_list(svc):
    prof = (svc or {}).get("profiles") or []
    return [str(p) for p in prof] if isinstance(prof, list) else [str(prof)]


class RegistryProfiles(unittest.TestCase):
    """`profiles:` in _data/ports.yml — what `dash dev up <project>` activates."""

    def test_every_compose_project_starts_something(self):
        # zer0-cms puts every service behind a profile; a bare `up` selected none.
        seen = 0
        for name, spec, doc in compose_projects():
            seen += 1
            active = {str(p) for p in spec.get("profiles") or []}
            started = [s for s, body in (doc.get("services") or {}).items()
                       if not service_profile_list(body) or active & set(service_profile_list(body))]
            self.assertTrue(started, f"`dash dev up {name}` would select no service: "
                                     f"every one is behind a profile and ports.yml activates {sorted(active) or 'none'}")
        if not seen:
            self.skipTest("no compose-hosted submodule is checked out")

    def test_a_registry_profile_exists_in_the_compose_file(self):
        # A typo here is silent: compose accepts an unknown profile and starts nothing for it.
        for name, spec, doc in compose_projects():
            declared = {p for body in (doc.get("services") or {}).values() for p in service_profile_list(body)}
            for prof in spec.get("profiles") or []:
                self.assertIn(str(prof), declared, f"{name}: ports.yml activates profile {prof!r}, "
                                                   f"which no service in {spec['compose']} declares")


class Launcher(unittest.TestCase):
    """tools/fleet-dev.sh, with a stub `docker` that writes down its arguments."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fleet-dev-")
        self.log = os.path.join(self.tmp, "argv.log")
        stub = os.path.join(self.tmp, "docker")
        with open(stub, "w", encoding="utf-8") as fh:
            fh.write('#!/bin/sh\nprintf "%s\\n" "$*" >> "$FLEET_DEV_TEST_LOG"\nexit 0\n')
        os.chmod(stub, os.stat(stub).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def run_dev(self, *args):
        if not os.path.isfile(os.path.join(ROOT, PROJECTS["zer0-cms"]["compose"])):
            self.skipTest("projects/zer0-cms is not checked out")
        env = dict(os.environ, PATH=self.tmp + os.pathsep + os.environ["PATH"],
                   FLEET_DEV_TEST_LOG=self.log, PYTHON=sys.executable)
        proc = subprocess.run(["bash", os.path.join(HERE, "fleet-dev.sh"), *args],
                              capture_output=True, text=True, env=env, timeout=120)
        calls = []
        if os.path.exists(self.log):
            with open(self.log, encoding="utf-8") as fh:
                calls = [line.split() for line in fh.read().splitlines() if line.startswith("compose ")]
        return proc, calls

    def test_the_registry_profile_reaches_compose_before_the_subcommand(self):
        # `--profile` is a global compose flag: after `up` it is an error, and
        # only before it do ps, logs and down see the same services as up.
        proc, calls = self.run_dev("config", "zer0-cms")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(calls), 1, calls)
        argv = calls[0]
        self.assertIn("--profile", argv)
        self.assertEqual(argv[argv.index("--profile") + 1], "content")
        self.assertLess(argv.index("--profile"), argv.index("config"))

    def test_a_command_line_profile_is_added_to_the_registry_ones(self):
        for form in (("--profile", "imagegen"), ("--profile=imagegen",)):
            with self.subTest(form=form):
                if os.path.exists(self.log):
                    os.remove(self.log)
                proc, calls = self.run_dev("config", "zer0-cms", *form)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                argv = calls[0]
                given = [argv[i + 1] for i, a in enumerate(argv) if a == "--profile"]
                self.assertEqual(given, ["content", "imagegen"])
                self.assertEqual(argv[-1], "config", "the profile name leaked into the subcommand's arguments")

    def test_a_project_without_profiles_gets_none(self):
        proc, calls = self.run_dev("config", "gitorio")
        if not calls:
            self.skipTest("projects/gitorio is not checked out")
        self.assertNotIn("--profile", calls[0])

    def test_profile_without_a_name_is_refused(self):
        proc, calls = self.run_dev("config", "zer0-cms", "--profile")
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(calls, "compose ran although --profile had no name")

    # --group: a collection from _data/fleet.yml containers.groups (the Mac edge
    # launches repos one at a time or as a group, ADR 0023).
    def test_a_group_runs_each_of_its_projects_once(self):
        web = GROUPS.get("web") or []
        if "zer0-cms" not in web or not os.path.isfile(os.path.join(ROOT, PROJECTS["gitorio"]["compose"])):
            self.skipTest("the web group or projects/gitorio is not here")
        for form in (("--group", "web"), ("--group=web",), ("gitorio", "--group", "web")):
            with self.subTest(form=form):
                if os.path.exists(self.log):
                    os.remove(self.log)
                proc, calls = self.run_dev("ps", *form)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                started = [argv[argv.index("-p") + 1] for argv in calls]
                self.assertEqual(sorted(started), sorted(web), calls)
                self.assertEqual(len(started), len(set(started)), "a project named twice ran twice")

    def test_an_unknown_or_unnamed_group_is_refused_before_compose(self):
        for form, why in ((("--group", "no-such-group"), "no such group"),
                          (("--group",), "--group needs a name")):
            with self.subTest(form=form):
                proc, calls = self.run_dev("up", *form)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn(why, proc.stderr)
                self.assertFalse(calls, "compose ran for a group that does not resolve")

    def test_a_group_only_goes_with_up_down_and_ps(self):
        proc, calls = self.run_dev("logs", "--group", next(iter(GROUPS), "web"))
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(calls)

    def test_groups_lists_every_collection(self):
        proc, _ = self.run_dev("groups")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        listed = {line.split()[0] for line in proc.stdout.splitlines() if line[:1].isalnum()}
        self.assertTrue(set(GROUPS) <= listed, (GROUPS, proc.stdout))


class Groups(unittest.TestCase):
    """containers.groups names projects `dash dev up --group` can start."""

    def run_in(self, checked_out, *args):
        """The launcher in a throwaway hub whose group `g` is a, b and c, with only
        `checked_out` on disk and a stub `docker`; returns the projects compose got."""
        with tempfile.TemporaryDirectory(prefix="fleet-group-") as hub:
            def put(path, text, mode=0o644):
                path = os.path.join(hub, path)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(text)
                os.chmod(path, mode)
            for tool in ("fleet-dev.sh", "pg-major-upgrade.sh"):
                with open(os.path.join(HERE, tool), encoding="utf-8") as fh:
                    put(f"tools/{tool}", fh.read(), 0o755)
            put("_data/ports.yml", yaml.safe_dump({"projects": {
                p: {"host": "compose", "compose": f"projects/{p}/docker-compose.yml"} for p in "abc"}}))
            put("_data/fleet.yml", "containers: {groups: {g: [a, b, c]}}\n")
            put("compose/fleet.env", "")
            put("bin/docker", f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{hub}/argv.log"\nexit 0\n', 0o755)
            put("argv.log", "")
            for p in checked_out:
                put(f"projects/{p}/docker-compose.yml", "services: {}\n")
            proc = subprocess.run(["bash", os.path.join(hub, "tools", "fleet-dev.sh"), *args], capture_output=True, text=True,
                                  env=dict(os.environ, PATH=os.path.join(hub, "bin") + os.pathsep + os.environ["PATH"],
                                           PYTHON=sys.executable, FLEET_UP_WAIT="0"), timeout=120)
            with open(os.path.join(hub, "argv.log"), encoding="utf-8") as fh:
                calls = [line.split() for line in fh if line.startswith("compose ")]
        return proc, [c[c.index("-p") + 1] if "-p" in c else "hub" for c in calls if args[0] in c]

    def test_a_member_that_is_not_checked_out_does_not_abandon_the_others(self):
        # `down --group ai` died at the first missing member and left the rest running.
        for cmd in ("up", "down"):
            with self.subTest(cmd=cmd):
                proc, ran = self.run_in("ac", cmd, "--group", "g")
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertEqual(ran, ["a", "c"])
                self.assertIn("b: not checked out", proc.stderr)

    def test_a_group_with_nothing_checked_out_is_refused_not_the_hub(self):
        proc, ran = self.run_in("", "down", "--group", "g")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("no project of --group g is checked out", proc.stderr)
        self.assertEqual(ran, [], "an empty list means the hub")

    def test_every_group_member_is_a_compose_hosted_project(self):
        compose = {n for n, s in PROJECTS.items() if (s or {}).get("host") == "compose"}
        for group, members in GROUPS.items():
            for member in members or []:
                self.assertIn(member, compose, f"containers.groups.{group}: {member} has no compose stack "
                                               "in _data/ports.yml, so `dash dev up --group` cannot start it")


def fact(name, state="running", health=None):
    return {"container": name, "state": state, "health": health, "image": "img", "status": ""}


class SmokeTopology(unittest.TestCase):
    """Where fleet_smoke.py looks for a project's containers."""

    def test_the_hub_is_found_under_the_core_project(self):
        # `tools/dash up` and `dash dev up hub` both run the hub as compose
        # project `fleet`. Until 2026-12-03 the second made it `fleet-hub`, and
        # reading `fleet-hub` alone called a healthy console absent.
        live = {"fleet": {"console": fact("fleet-console-1", health="healthy")}}
        self.assertEqual(fs.project_label("bamr87", live), "fleet")
        self.assertEqual(fs.projects_up(PORTS, live), {"bamr87"})

    def test_a_leftover_fleet_hub_stack_is_not_the_hub(self):
        # A `fleet-hub` stack started before the launchers merged is a stray
        # copy, not the hub: the core is what `dash up` manages.
        live = {"fleet": {"console": fact("fleet-console-1")},
                "fleet-hub": {"console": fact("fleet-hub-console-1")}}
        self.assertEqual(fs.project_label("bamr87", live), "fleet")

    def test_other_projects_keep_their_own_name(self):
        self.assertEqual(fs.project_label("law-ai", {"fleet": {"console": fact("fleet-console-1")}}), "law-ai")

    def test_only_a_running_container_makes_a_project_up(self):
        live = {"zer0-cms": {"content": fact("zer0-cms-content-1", "exited")},
                "gitorio": {"dev": fact("gitorio-dev-1")}}
        self.assertEqual(fs.projects_up(PORTS, live), {"gitorio"})

    def test_a_docker_run_copy_does_not_replace_the_compose_container(self):
        # A review console started with `docker run` from the compose image
        # carried the same project/service labels and no healthcheck.
        real, copy = fact("fleet-console-1", health="healthy"), fact("console-review")
        self.assertGreater(fs._rank("fleet", "console", real), fs._rank("fleet", "console", copy))
        self.assertGreater(fs._rank("fleet", "console", copy), fs._rank("fleet", "console", fact("fleet-console-1", "exited")))

    def test_profiles_the_registry_activates_are_not_optional(self):
        if not os.path.isfile(os.path.join(ROOT, PROJECTS["zer0-cms"]["compose"])):
            self.skipTest("projects/zer0-cms is not checked out")
        self.assertEqual(fs.service_profiles(PORTS, "zer0-cms", "content"), [])
        self.assertEqual(fs.service_profiles(PORTS, "zer0-cms", "imagegen"), ["imagegen"])

    def test_the_hubs_own_profiles_are_read_from_the_root_compose_file(self):
        self.assertEqual(fs.service_profiles(PORTS, "bamr87", "mkdocs"), ["docs"])
        self.assertEqual(fs.service_profiles(PORTS, "bamr87", "console"), [])


class SmokeCheck(unittest.TestCase):
    """`check` holds what is deployed; `--all` holds everything recorded."""

    REG = {"projects": {
        "bamr87": {"host": "hub", "services": {
            "console": {"port": 4001, "band": "hub"},
            "mkdocs": {"port": 8001, "band": "docs"}}},
        "law-ai": {"host": "compose", "services": {"backend": {"port": 8110, "band": "api"}}},
        "cv-pro": {"host": "devenv", "services": {"vite": {"port": 5000, "band": "frontend"}}},
    }}
    OK = {"state": "running", "ok": True, "verdict": "ok", "http": "2xx", "exec_user": "vscode"}
    BASE = {"expectations": {"bamr87/console": dict(OK, health="healthy"),
                             "bamr87/mkdocs": dict(OK, http="3xx", exec_user="root"),
                             "law-ai/backend": dict(OK, exec_user="root")}}

    def check(self, live, http_ok=True, all_=False, project=None):
        saved = {n: getattr(fs, n) for n in ("containers", "inspect_all", "probe_http", "probe_exec", "load_baseline")}
        fs.containers = lambda: live
        fs.inspect_all = lambda names: {}
        fs.probe_http = lambda port, path="/": ({"kind": "http", "ok": True, "status": 200, "status_class": "2xx"} if http_ok
                                                else {"kind": "http", "ok": False, "error": "URLError"})
        fs.probe_exec = lambda container: {"kind": "exec", "ok": True, "user": "vscode"}
        fs.load_baseline = lambda: self.BASE
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                rc = fs.cmd_check(self.REG, types.SimpleNamespace(project=project, all=all_))
        finally:
            for name, fn in saved.items():
                setattr(fs, name, fn)
        return rc, out.getvalue()

    CORE = {"fleet": {"console": fact("fleet-console-1", health="healthy")}}

    def test_a_project_nobody_started_is_not_a_regression(self):
        rc, out = self.check(self.CORE)
        self.assertEqual(rc, 0, out)
        self.assertIn("not up, not checked (1): law-ai", out)
        self.assertNotIn("cv-pro", out, "a devenv-hosted project has no container to be up")
        self.assertIn("1 services match", out)

    def test_a_profile_nobody_started_is_reported_not_failed(self):
        rc, out = self.check(self.CORE)
        self.assertIn("optional, profile not started (1): bamr87/mkdocs[docs]", out)

    def test_all_holds_the_projects_that_are_not_up(self):
        rc, out = self.check(self.CORE, all_=True)
        self.assertEqual(rc, 1, out)
        self.assertIn("✗ law-ai/backend", out)
        self.assertIn("✗ bamr87/mkdocs", out)

    def test_naming_a_project_is_strict_too(self):
        rc, out = self.check(self.CORE, project="law-ai")
        self.assertEqual(rc, 1, out)

    def test_a_running_service_that_stops_answering_still_fails(self):
        rc, out = self.check(self.CORE, http_ok=False)
        self.assertEqual(rc, 1, out)
        self.assertIn("✗ bamr87/console", out)

    def test_nothing_deployed_is_not_a_failure(self):
        rc, out = self.check({"someone-elses": {"web": fact("web-1")}})
        self.assertEqual(rc, 0, out)
        self.assertIn("nothing from the registry is running", out)


class InterpreterProbe(unittest.TestCase):
    """tools/dash and tools/fleet-dev.sh find a Python that imports PyYAML.

    Issue #1072: with no PyYAML on $PYTHON, python3, /usr/bin/python3 or
    python, `dash graph check` died in a ModuleNotFoundError traceback while
    the hub's own .venv-dashgen had it. Each script is copied into a scratch
    root; PATH holds only stub interpreters and the few tools the scripts need,
    and FLEET_SYSTEM_PYTHON points the /usr/bin/python3 probe at a stub too.
    """

    TOOLS_NEEDED = ("bash", "dirname", "cat", "sed")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "root")
        self.bin = os.path.join(self.tmp.name, "bin")
        self.log = os.path.join(self.tmp.name, "calls.log")
        os.makedirs(os.path.join(self.root, "tools"))
        os.makedirs(self.bin)
        for script in ("dash", "fleet-dev.sh"):
            with open(os.path.join(HERE, script), encoding="utf-8") as src:
                self._write(os.path.join(self.root, "tools", script), src.read())
        for tool in self.TOOLS_NEEDED:
            os.symlink(shutil.which(tool), os.path.join(self.bin, tool))
        # Every interpreter the scripts probe before the venvs lacks PyYAML.
        for name in ("python3", "python", "sys-python3"):
            self._stub(os.path.join(self.bin, name), has_yaml=False)

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, path, text):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)

    def _stub(self, path, has_yaml):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self._write(path, "#!/bin/bash\n"
                    f'echo "$0 $*" >> "{self.log}"\n'
                    f"exit {0 if has_yaml else 1}\n")

    def _venv(self, name):
        path = os.path.join(self.root, name, "bin", "python")
        self._stub(path, has_yaml=True)
        return path

    def _run(self, script, *args, trace=False):
        env = {"PATH": self.bin, "HOME": self.tmp.name,
               "FLEET_SYSTEM_PYTHON": os.path.join(self.bin, "sys-python3")}
        cmd = [os.path.join(self.bin, "bash")] + (["-x"] if trace else [])
        cmd += [os.path.join(self.root, "tools", script), *args]
        return subprocess.run(cmd, env=env, capture_output=True, text=True,
                              timeout=60, check=False)

    def _calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as fh:
            return fh.read().splitlines()

    def test_dash_uses_the_dashgen_venv(self):
        venv = self._venv(".venv-dashgen")
        res = self._run("dash", "graph", "check")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(f"{venv} -m fleetcore.graph check", self._calls())

    def test_dash_falls_back_to_the_console_venv(self):
        venv = self._venv(".venv-console")
        res = self._run("dash", "graph", "check")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(f"{venv} -m fleetcore.graph check", self._calls())

    def test_an_interpreter_that_resolves_today_still_wins(self):
        self._stub(os.path.join(self.bin, "python3"), has_yaml=True)
        venv = self._venv(".venv-dashgen")
        res = self._run("dash", "graph", "check")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("python3 -m fleetcore.graph check",
                      [c.split("/")[-1] for c in self._calls()])
        self.assertFalse(any(c.startswith(venv) for c in self._calls()))

    def test_dash_without_pyyaml_says_so_without_a_traceback(self):
        res = self._run("dash", "graph", "check")
        self.assertEqual(res.returncode, 2)
        self.assertIn("no python with PyYAML found", res.stderr)
        self.assertIn("fix:", res.stderr)
        self.assertNotIn("Traceback", res.stdout + res.stderr)

    def test_dash_keys_without_pyyaml_is_not_silent(self):
        # cmd_keys probes for the anthropic SDK with its output sent to
        # /dev/null, which used to swallow the message and exit 2 on nothing.
        res = self._run("dash", "keys", "status")
        self.assertEqual(res.returncode, 2)
        self.assertIn("no python with PyYAML found", res.stderr)
        self.assertIn("fix:", res.stderr)

    def test_all_loops_fail_without_pyyaml(self):
        # `for r in $(_active_repos)` looped over nothing and exited 0.
        for script in ("adopt-release.sh", "protect-branch.sh"):
            self._stub(os.path.join(self.root, "tools", script), has_yaml=True)
        for args in (("adopt-release", "--all"), ("protect", "--all"),
                     ("protect", "--all", "--check")):
            with self.subTest(args=args):
                res = self._run("dash", *args)
                self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
                self.assertIn("no python with PyYAML found", res.stderr)
        self.assertFalse([c for c in self._calls() if ".sh" in c])

    def test_dash_gen_gets_the_resolved_interpreter(self):
        venv = self._venv(".venv-dashgen")
        self._write(os.path.join(self.root, "tools", "dash-gen"),
                    '#!/bin/bash\necho "PYTHON=${PYTHON:-unset} $*"\n')
        res = self._run("dash", "agents", "--check")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), f"PYTHON={venv} agents --check")

    def test_dash_gen_without_pyyaml_says_so(self):
        res = self._run("dash", "gen", "health")
        self.assertEqual(res.returncode, 2)
        self.assertIn("no python with PyYAML found", res.stderr)

    def test_dash_help_needs_no_python(self):
        res = self._run("dash", "help")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("dash status", res.stdout)

    def test_fleet_dev_probes_the_same_venvs(self):
        venv = self._venv(".venv-dashgen")
        res = self._run("fleet-dev.sh", "help", trace=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(f"PY={venv}", res.stderr)
        probed = [c.split(" ")[0] for c in self._calls()]
        self.assertEqual([os.path.basename(p) for p in probed[:3]],
                         ["python3", "sys-python3", "python"])

    def test_dash_status_works_without_pyyaml(self):
        res = self._run("dash", "status")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("== Drift ==", res.stdout)
        self.assertIn("no python with PyYAML found", res.stdout)
        self.assertNotIn("Traceback", res.stdout + res.stderr)

    def test_dash_and_fleet_dev_probe_the_same_candidates_in_order(self):
        # Both venvs present but bare, so every candidate is probed and fails.
        for name in (".venv-dashgen", ".venv-console"):
            self._stub(os.path.join(self.root, name, "bin", "python"),
                       has_yaml=False)
        orders = {}
        for script, args in (("dash", ("graph", "check")),
                             ("fleet-dev.sh", ("help",))):
            if os.path.exists(self.log):
                os.remove(self.log)
            self.assertEqual(self._run(script, *args).returncode, 2)
            orders[script] = [c.split(" ")[0] for c in self._calls()]
        self.assertEqual(orders["dash"], orders["fleet-dev.sh"])
        self.assertEqual(
            [os.path.relpath(p, self.tmp.name) for p in orders["dash"]],
            ["bin/python3", "bin/sys-python3", "bin/python",
             "root/.venv-dashgen/bin/python", "root/.venv-console/bin/python"])

    def test_fleet_dev_without_pyyaml_says_so(self):
        res = self._run("fleet-dev.sh", "help")
        self.assertEqual(res.returncode, 2)
        self.assertIn("no python with PyYAML found", res.stderr)
        self.assertNotIn("Traceback", res.stdout + res.stderr)


class SmokeWait(unittest.TestCase):
    """`wait`, which `dash dev up` runs: on 2026-12-03 `up it-journey` exited 0
    and printed its URL while Jekyll was failing `bundle install` inside."""

    REG = {"projects": {
        "it-journey": {"host": "compose", "services": {"jekyll": {"port": 4010, "band": "jekyll"}}},
        "djangoerp": {"host": "compose", "exclude": ["worker"], "services": {
            "web": {"port": 8111, "band": "api"},
            "db": {"port": 5433, "band": "database"},
            "worker": {"port": 8199, "band": "api"}}},
        "bamr87": {"host": "hub", "services": {
            "dash": {"port": 4000, "band": "hub", "served_by": "devenv"},
            "console": {"port": 4001, "band": "hub"},
            "mkdocs": {"port": 8001, "band": "docs"}}},
    }}

    def wait(self, project, frames, answering=(), timeout=60, label=None, services=None, counts=None):
        """Run cmd_wait against a sequence of `docker ps` snapshots (the last one
        repeats) and a set of ports that answer, on a fake clock. `counts` is the
        restart count of every container at each poll."""
        saved = {n: getattr(fs, n) for n in ("containers", "answers", "last_logs", "restart_counts")}
        frames = list(frames)
        counts = iter(counts or ())
        fs.restart_counts = lambda names: dict.fromkeys(names, next(counts, 0))
        now = [0.0]
        fs.containers = lambda: frames.pop(0) if len(frames) > 1 else frames[0]
        fs.answers = lambda alloc: alloc["port"] in answering
        fs.last_logs = lambda container, lines=15: "Could not fetch specs from https://rubygems.org/"
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                rc = fs.cmd_wait(self.REG, types.SimpleNamespace(project=project, label=label, timeout=timeout,
                                                                 services=services),
                                 clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
        finally:
            for name, fn in saved.items():
                setattr(fs, name, fn)
        return rc, out.getvalue()

    def test_a_service_that_answers_passes(self):
        rc, out = self.wait("it-journey", [{"it-journey": {"jekyll": fact("it-journey-jekyll-1")}}], answering={4010})
        self.assertEqual(rc, 0, out)
        self.assertIn("✓ jekyll: answering on 127.0.0.1:4010", out)

    def test_a_container_that_exits_fails_fast_with_its_logs(self):
        frames = [{"it-journey": {"jekyll": fact("it-journey-jekyll-1")}},
                  {"it-journey": {"jekyll": fact("it-journey-jekyll-1", state="exited")}}]
        rc, out = self.wait("it-journey", frames, timeout=600)
        self.assertEqual(rc, 1, out)
        self.assertIn("✗ jekyll", out)
        self.assertIn("rubygems.org", out)
        self.assertNotIn("after 600s", out, "an exited container must not wait for the timeout")

    def test_a_service_still_silent_at_the_timeout_fails_and_says_where_to_look(self):
        rc, out = self.wait("it-journey", [{"it-journey": {"jekyll": fact("it-journey-jekyll-1")}}], timeout=10)
        self.assertEqual(rc, 1, out)
        self.assertIn("not answering on 127.0.0.1:4010 after 10s", out)
        self.assertIn("tools/dash dev logs it-journey jekyll", out)

    def test_excluded_and_uncreated_services_are_not_waited_for(self):
        live = {"djangoerp": {"web": fact("djangoerp-web-1")}}
        rc, out = self.wait("djangoerp", [live], answering={8111})
        self.assertEqual(rc, 0, out)
        self.assertNotIn("worker", out)
        self.assertIn("- db: no container", out)

    def test_an_unhealthy_container_is_not_ready_even_if_its_port_answers(self):
        frames = [{"it-journey": {"jekyll": fact("it-journey-jekyll-1", health="unhealthy")}}]
        rc, out = self.wait("it-journey", frames, answering={4010}, timeout=6)
        self.assertEqual(rc, 1, out)

    def test_a_stopped_container_this_start_did_not_select_is_not_a_failure(self):
        # mkdocs left exited by an earlier `--profile docs`; this `up` selected
        # only the console (review, 2026-12-03: a plain `dash up` exited 1).
        live = {"fleet": {"console": fact("fleet-console-1"), "mkdocs": fact("fleet-mkdocs-1", state="exited")}}
        rc, out = self.wait("hub", [live], answering={4001}, label="fleet", services="console,devenv,db")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("mkdocs", out)

    def test_a_container_still_starting_its_healthcheck_is_not_ready(self):
        # A published port accepts TCP before the server behind it listens.
        frames = [{"djangoerp": {"web": fact("djangoerp-web-1"), "db": fact("djangoerp-db-1", health="health: starting")}}]
        rc, out = self.wait("djangoerp", frames, answering={8111, 5433}, timeout=10)
        self.assertEqual(rc, 1, out)
        self.assertIn("✗ db: not answering", out)

    def test_a_crash_loop_fails_after_the_grace_not_the_timeout(self):
        frames = [{"it-journey": {"jekyll": fact("it-journey-jekyll-1", state="restarting")}}]
        rc, out = self.wait("it-journey", frames, timeout=600)
        self.assertEqual(rc, 1, out)
        self.assertIn("keeps restarting", out)
        self.assertNotIn("after 600s", out)

    def test_a_brief_running_does_not_reset_the_crash_loop_timer(self):
        # A loop that runs a few seconds before it dies (a failing bundle install).
        up, down = ({"it-journey": {"jekyll": fact("it-journey-jekyll-1", state=s)}} for s in ("running", "restarting"))
        rc, out = self.wait("it-journey", [down, up, up] * 200, timeout=600)
        self.assertEqual(rc, 1, out)
        self.assertIn("keeps restarting (30s)", out)

    def test_podmans_crash_loop_is_seen_by_its_restart_count(self):
        # Podman 6.0.2 never says `restarting`: the container reads `running`
        # (or, for a moment, `exited`) while its restart count climbs.
        up, gone = ({"it-journey": {"jekyll": fact("it-journey-jekyll-1", state=s)}} for s in ("running", "exited"))
        rc, out = self.wait("it-journey", [up, up, gone] * 200, timeout=600, counts=range(0, 600))
        self.assertEqual(rc, 1, out)
        self.assertIn("keeps restarting (30s)", out)

    def test_one_restart_on_the_way_up_is_not_a_crash_loop(self):
        # A web service that died once waiting for its database, then served.
        up, gone = ({"it-journey": {"jekyll": fact("it-journey-jekyll-1", state=s)}} for s in ("running", "exited"))
        rc, out = self.wait("it-journey", [gone, up], answering={4010}, counts=[0] + [1] * 50)
        self.assertEqual(rc, 0, out)

    def test_an_old_restart_count_is_not_a_restart(self):
        frames = [{"it-journey": {"jekyll": fact("it-journey-jekyll-1")}}]
        rc, out = self.wait("it-journey", frames, answering={4010}, counts=[7] * 50)
        self.assertEqual(rc, 0, out)

    def test_podmans_pending_healthcheck_reads_as_starting(self):
        # The Status strings `podman ps` (6.0.2) and `docker ps` print.
        for status, health in (("Up 2 seconds (starting)", "health: starting"),
                               ("Up 2 seconds (health: starting)", "health: starting"),
                               ("Up 12 seconds (healthy)", "healthy"),
                               ("Up 3 minutes (unhealthy)", "unhealthy"),
                               ("Up 3 minutes", None), ("Exited (1) 2 seconds ago", None)):
            with self.subTest(status=status):
                self.assertEqual(fs.health_of(status), health)
        saved, fs.sh = fs.sh, lambda args, **kw: (0, "djangoerp\tdb\tdjangoerp-db-1\trunning\tUp 2 seconds (starting)\tpostgres", "")
        try:
            self.assertIn(fs.containers()["djangoerp"]["db"]["health"], fs.NOT_READY_HEALTH)
        finally:
            fs.sh = saved

    MODEL = {"services": {
        "backend": {"depends_on": {"db": {}, "vllm": {"required": False}}}, "db": {},
        "frontend": {"depends_on": {"backend": {}}},
        "vllm": {"profiles": ["gpu"], "depends_on": {"weights": {}}}, "weights": {"profiles": ["gpu"]}}}

    def test_names_after_the_dashes_narrow_what_is_waited_for(self):
        default = {"backend", "db", "frontend"}
        for words, want in (("--build backend", {"backend", "db"}),
                            ("--no-deps backend", {"backend"}),
                            ("--build", default),
                            ("vllm", {"vllm", "weights"})):
            with self.subTest(words=words):
                self.assertEqual(fs.selected(self.MODEL, default, words.split()), want)
        self.assertEqual(fs.selected(None, default, ["backend"]), default)

    def test_the_hub_waits_on_its_own_services_not_devenvs(self):
        rc, out = self.wait("hub", [{"fleet": {"console": fact("fleet-console-1")}}],
                            answering={4001}, label="fleet")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("dash", out.replace("dash dev", ""))


class OneLauncher(unittest.TestCase):
    """`tools/dash up` and `tools/dash dev up` are one launcher since 2026-12-03:
    `dash up <p>` used a second port map (`dev_port`) and joined every project
    service to the core's `fleet` network, and `dash dev up hub` started a
    second copy of the core as `fleet-hub`. Also what the review on 2026-12-03
    found the parser swallowing. Needs no submodule checkout."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fleet-launcher-")
        self.log = os.path.join(self.tmp, "argv.log")
        stub = os.path.join(self.tmp, "docker")
        with open(stub, "w", encoding="utf-8") as fh:
            fh.write('#!/bin/sh\nprintf "%s\\n" "$*" >> "$FLEET_DEV_TEST_LOG"\nexit 0\n')
        os.chmod(stub, os.stat(stub).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def run_tool(self, tool, *args, **env_extra):
        env = dict(os.environ, PATH=self.tmp + os.pathsep + os.environ["PATH"],
                   FLEET_DEV_TEST_LOG=self.log, PYTHON=sys.executable, **env_extra)
        env.pop("FLEET_PROFILES", None)
        proc = subprocess.run(["bash", os.path.join(HERE, tool), *args],
                              capture_output=True, text=True, env=env, timeout=120)
        calls = []
        if os.path.exists(self.log):
            with open(self.log, encoding="utf-8") as fh:
                calls = [line.split() for line in fh.read().splitlines() if line.startswith("compose ")]
        return proc, calls

    def test_the_hub_is_the_core_with_its_own_env(self):
        proc, calls = self.run_tool("fleet-dev.sh", "up", "hub", "--no-wait")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        up = [c for c in calls if c[-2:] == ["up", "-d"]]
        self.assertEqual(len(up), 1, calls)
        self.assertEqual(up[0][1:3], ["--project-directory", ROOT])
        # --env-file would replace the root .env, whose Podman keys keep devenv
        # and console from crash-looping; -p fleet-hub would start a second copy.
        self.assertNotIn("--env-file", up[0])
        self.assertNotIn("fleet-hub", " ".join(" ".join(c) for c in calls))

    def test_dash_up_runs_the_same_launcher(self):
        proc, calls = self.run_tool("dash", "up", "--no-wait")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(any(c[1:3] == ["--project-directory", ROOT] and c[-2:] == ["up", "-d"] for c in calls), calls)

    def test_down_takes_the_core_down_last_with_every_profile(self):
        proc, calls = self.run_tool("dash", "down", "-v")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        down = [c for c in calls if "down" in c]
        self.assertTrue(down, calls)
        last = down[-1]
        self.assertEqual(last[1:3], ["--project-directory", ROOT])
        self.assertIn("*", last, "a service under an unnamed profile would keep the network alive")
        self.assertEqual(last[-2:], ["down", "-v"])

    def test_down_reports_an_unknown_name_and_fails(self):
        # `dash dev down lawai` exited 0 having stopped nothing.
        proc, calls = self.run_tool("fleet-dev.sh", "down", "lawai")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("lawai: not a compose-hosted project", proc.stdout + proc.stderr)
        self.assertFalse([c for c in calls if "down" in c], calls)
        # `dash down lawai` still stops the core, and says the name was no project.
        proc, calls = self.run_tool("dash", "down", "lawai")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("lawai: not a compose-hosted project", proc.stdout + proc.stderr)
        self.assertEqual([c[-1] for c in calls if "down" in c], ["down"], calls)

    def test_the_core_starts_first_wherever_hub_is_typed(self):
        proc, _ = self.run_tool("fleet-dev.sh", "up", "no-such-project", "hub", "--no-wait")
        out = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 1, out)
        self.assertLess(proc.stdout.index("→ up hub"), proc.stdout.index("no-such-project: not a compose"), out)

    def test_an_unknown_group_is_refused_before_compose_runs(self):
        proc, calls = self.run_tool("fleet-dev.sh", "up", "--group", "nope", "--no-wait")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("no such group 'nope'", proc.stderr)
        self.assertFalse([c for c in calls if "up" in c], calls)

    def test_exec_passes_every_argument_to_the_container(self):
        proc, calls = self.run_tool("fleet-dev.sh", "exec", "hub", "db", "pytest", "--wait", "5", "--", "-k", "x")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(calls[-1][-8:], ["exec", "db", "pytest", "--wait", "5", "--", "-k", "x"])

    def stdin_reading_stub(self):
        # The real `docker compose exec` forwards stdin even with -T; this stub
        # does too, which is what swallowed the target list (review, 2026-12-03).
        stub = os.path.join(self.tmp, "docker")
        with open(stub, "w", encoding="utf-8") as fh:
            fh.write('#!/bin/sh\nprintf "%s\\n" "$*" >> "$FLEET_DEV_TEST_LOG"\n'
                     'case " $* " in *" exec "*) cat >/dev/null ;; esac\nexit 0\n')

    def test_a_command_that_reads_stdin_does_not_swallow_the_targets(self):
        self.stdin_reading_stub()
        proc, _ = self.run_tool("fleet-dev.sh", "up", "hub", "gitorio", "--no-wait")
        self.assertIn("gitorio", proc.stdout + proc.stderr,
                      "the loop never reached gitorio: something read the target list")

    def test_an_unknown_flag_is_refused_before_anything_starts(self):
        proc, calls = self.run_tool("dash", "up", "--foo")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("unknown flag '--foo'", proc.stderr)
        self.assertFalse([c for c in calls if "up" in c], calls)

    def test_a_group_member_that_is_not_checked_out_is_skipped_not_failed(self):
        # `dash up` names the core, so it starts even when no member is here.
        proc, _ = self.run_tool("dash", "up", "--group", "web", "--no-wait")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_debug_skips_the_wait_unless_asked(self):
        proc, _ = self.run_tool("fleet-dev.sh", "up", "hub", "--debug")
        self.assertNotIn("waiting for", proc.stdout)
        proc, _ = self.run_tool("fleet-dev.sh", "up", "hub", "--debug", "--wait", "5")
        self.assertIn("waiting for", proc.stdout)

    def stub(self, body=""):
        """A `docker` that logs its arguments and answers what `body` says."""
        log = os.path.join(self.tmp, "calls.log")
        with open(os.path.join(self.tmp, "docker"), "w", encoding="utf-8") as fh:
            fh.write(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\ncase " $* " in\n{body}\n*) ;;\nesac\nexit 0\n')
        open(log, "w").close()
        return lambda: [c for c in open(log, encoding="utf-8").read().splitlines() if c.startswith("compose ")]

    def test_the_workspace_alone_waits_for_no_database(self):
        # `up -- devenv` starts no `db` (the stub's `ps -q db` answers nothing), and
        # the provisioning loop used to poll one for a minute before giving up.
        calls = self.stub()
        proc, _ = self.run_tool("fleet-dev.sh", "up", "hub", "--no-wait", "--", "devenv")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue([c for c in calls() if c.endswith(" up -d devenv")], calls())
        self.assertFalse([c for c in calls() if " exec " in c], calls())

    def test_the_core_is_not_half_started_over_a_port_someone_holds(self):
        # 2026-12-29: on the edge the native console has 4001 and the link 5432 and
        # 6379. Compose recreated the core's containers and then failed on the first.
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            port = s.getsockname()[1]
            config = json.dumps({"services": {"console": {"ports": [{"published": str(port)}]}}})
            for running, code in (("", 1), ("console", 0)):
                calls = self.stub(f"""*" config --format json "*) echo '{config}' ;;\n*" ps --services "*) echo '{running}' ;;""")
                proc, _ = self.run_tool("fleet-dev.sh", "up", "hub", "--no-wait")
                self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
                started = [c for c in calls() if " up -d" in c]
                if code:
                    self.assertIn(f"console :{port}", proc.stderr)
                    self.assertEqual(started, [], "compose ran although a port was taken")
                else:
                    self.assertTrue(started, "a core that is already running must stay startable")

    def test_up_waits_only_for_the_service_named_after_the_dashes(self):
        # `up hub -- console` with a mkdocs left exited by an earlier start: the
        # wait read `config --services`, which ignores the name, and exited 1.
        with open(os.path.join(self.tmp, "docker"), "w", encoding="utf-8") as fh:
            fh.write("""#!/bin/sh
case " $* " in
  *" config --services "*) printf 'console\\nmkdocs\\n' ;;
  *" config --format json "*) echo '{"services": {"console": {}, "mkdocs": {}}}' ;;
  *" ps -a --format "*) printf 'fleet\\tmkdocs\\tfleet-mkdocs-1\\texited\\tExited (1) 2 days ago\\timg\\n' ;;
esac
exit 0
""")
        proc, _ = self.run_tool("fleet-dev.sh", "up", "hub", "--wait", "5", "--", "console")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("console: no container", proc.stdout)
        proc, _ = self.run_tool("fleet-dev.sh", "up", "hub", "--wait", "5")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("✗ mkdocs", proc.stdout)

    def test_help_lists_every_command(self):
        proc, _ = self.run_tool("fleet-dev.sh", "help")
        for cmd in ("up", "down", "build", "ps", "logs", "exec", "config", "db-upgrade", "smoke", "ports", "list"):
            self.assertIn(f"tools/fleet-dev.sh {cmd} ", proc.stdout)
        self.assertNotIn("WHY A DRIVER", proc.stdout)

    def test_a_bad_fleet_up_wait_breaks_only_up(self):
        proc, _ = self.run_tool("fleet-dev.sh", "list", FLEET_UP_WAIT="5m")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc, calls = self.run_tool("fleet-dev.sh", "up", "hub", FLEET_UP_WAIT="5m")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("whole seconds", proc.stderr)
        self.assertFalse([c for c in calls if "up" in c], "compose ran despite the refusal")


if __name__ == "__main__":
    unittest.main()
