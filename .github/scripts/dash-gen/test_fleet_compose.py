#!/usr/bin/env python3
"""
Fixture tests for the fleet's container plane: the core Postgres's per-project
databases, the container contract in _data/fleet.yml, and the one port map.

Offline: no docker, no network, no submodule checkout. Every test is a sensor
for a way this can fail WITHOUT an error message, which is the whole failure
mode of container orchestration:

  * a database script that depends on what is checked out comes out empty in
    CI and drifts;
  * a second port map (`dev_port`, retired 2026-12-03) disagrees with the first
    and two launchers publish one project on two ports;
  * a group naming a project the launcher cannot start drops it from `--group`;
  * and the workspace block devenv publishes drifts from the one the registry
    reserves, which is how a site sat on an unreachable port (#702).

    python3 .github/scripts/dash-gen/test_fleet_compose.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fleet_compose as fc  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
CONTRACT = fc.load_contract()
REGISTRY = fc.load_projects()


# --------------------------------------------------------------------------- #
# the shared database
# --------------------------------------------------------------------------- #
def test_db_init_creates_one_database_per_opted_in_project():
    projects = [{"slug": "law-ai", "database": True}, {"slug": "aieo", "database": True},
                {"slug": "it-journey"}]
    sh = fc.render_db_init(projects)
    assert 'ensure "law_ai" "law_ai"' in sh, "a hyphen is not legal in an unquoted identifier"
    assert 'ensure "aieo" "aieo"' in sh
    assert "it_journey" not in sh, "a project that did not ask for a database must not get one"


def test_db_init_is_idempotent_by_construction():
    """Postgres runs /docker-entrypoint-initdb.d ONCE, on an empty data dir.

    A volume created before a project was registered would never see it, so
    `dash up` re-pipes the same script on every start — which is only safe if
    every statement is guarded.
    """
    sh = fc.render_db_init([{"slug": "x", "database": True}])
    assert "WHERE NOT EXISTS" in sh
    assert sh.count("WHERE NOT EXISTS") >= 2, "both the role and the database need the guard"
    assert "set -euo pipefail" in sh


def test_database_projects_come_from_the_registry_not_the_checkout():
    """CI checks out no submodules; the script must not depend on them."""
    rows = [{"name": "zer0-CMS", "submodule_path": "projects/not-checked-out-here", "database": True},
            {"name": "plain", "submodule_path": "projects/plain"}]
    got = fc.database_projects(rows)
    assert [p["slug"] for p in got] == ["not-checked-out-here"], "keyed on the directory, present or not"


def test_the_committed_db_init_matches_the_registry():
    want = fc.render_db_init(fc.database_projects(REGISTRY))
    assert fc.DB_INIT.read_text() == want, "stale tools/fleet/db-init — run: tools/dash gen compose"


# --------------------------------------------------------------------------- #
# one port map
# --------------------------------------------------------------------------- #
def test_the_registry_has_no_second_port_map():
    """`dev_port` in _data/projects.yml was a second port map beside
    _data/ports.yml; the two disagreed (law-ai 8110 against 8010, bashos 8116
    against 8028) and `dash up` and `dash dev up` published one project on two
    ports. Retired 2026-12-03: a project's ports are its _data/ports.yml entry."""
    stale = [p["name"] for p in REGISTRY if "dev_port" in p]
    assert not stale, f"dev_port is back in _data/projects.yml for {stale}; allocate in _data/ports.yml"
    fleet = yaml.safe_load((REPO_ROOT / "_data" / "fleet.yml").read_text()) or {}
    ranges = set((fleet.get("containers") or {}).get("ports") or {})
    assert all(k.startswith("workspace") for k in ranges), \
        f"containers.ports holds {sorted(ranges)}; only the workspace block lives there (bands are in _data/ports.yml)"


# --------------------------------------------------------------------------- #
# groups
# --------------------------------------------------------------------------- #
PORTS_REGISTRY = yaml.safe_load((REPO_ROOT / "_data" / "ports.yml").read_text())


def test_every_group_member_is_a_project_the_launcher_starts():
    """A typo in a group, or a member with no compose allocation, silently
    drops a project from `dash up --group` (tools/fleet-dev.sh skips it)."""
    startable = {n for n, s in (PORTS_REGISTRY.get("projects") or {}).items()
                 if (s or {}).get("host") == "compose"}
    assert CONTRACT.get("groups"), "containers.groups is empty"
    for group, members in (CONTRACT.get("groups") or {}).items():
        for m in members:
            assert m in startable, \
                f"containers.groups.{group} names '{m}', which is not a host: compose project in _data/ports.yml"


# --------------------------------------------------------------------------- #
# the workspace block devenv publishes
# --------------------------------------------------------------------------- #
def test_devenv_publishes_only_declared_workspace_ports():
    """The compose file and the contract have to agree about which ports the
    workspace owns, or the block drifts back into being hand-maintained."""
    import re
    dc = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text())
    published = []
    for spec in dc["services"]["devenv"]["ports"]:
        m = re.search(r"127\.0\.0\.1:(\d+)-(\d+):", str(spec))
        if m:
            published.append((int(m.group(1)), int(m.group(2))))
    assert published, "devenv publishes no ranges"
    ws = [v for k, v in CONTRACT["ports"].items() if k.startswith("workspace")]
    for lo, hi in published:
        assert any(wlo <= lo and hi <= whi for wlo, whi in ws), \
            f"devenv publishes {lo}-{hi}, which no containers.ports.workspace* range covers"


# --------------------------------------------------------------------------- #
# the dev-stack registry: _data/ports.yml, gated by tools/fleet-compose.py
# --------------------------------------------------------------------------- #
def _dev_stack_gate():
    """tools/fleet-compose.py (drift check (m)), loaded by path: its name has a dash."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("fleet_compose_gate", REPO_ROOT / "tools" / "fleet-compose.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_port_registry_workspace_bands_are_the_contracts():
    """_data/ports.yml's `host: devenv` projects live on its workspace bands,
    and the app portal frames those ports. Bands wider or other than the block
    the contract reserves for devenv would offer an address devenv never
    publishes, which is how bamr87.github.io sat on an unreachable 4012 (#702)."""
    bands = PORTS_REGISTRY["bands"]
    ws = {k: v for k, v in CONTRACT["ports"].items() if k.startswith("workspace")}
    assert {k for k in bands if k.startswith("workspace")} == set(ws), (sorted(bands), sorted(ws))
    for k, rng in ws.items():
        assert list(bands[k]["range"]) == list(rng), \
            f"_data/ports.yml {k} {bands[k]['range']} is not containers.ports.{k} {rng}"


def test_the_dev_stack_gate_keeps_devenv_on_the_workspace_block():
    """Drift check (m): a devenv-hosted allocation outside the workspace block
    is unreachable, a compose one inside it collides with devenv, a workspace
    site's livereload has its own band, and bands never overlap."""
    gate = _dev_stack_gate()
    assert gate.validate(PORTS_REGISTRY) == [], gate.validate(PORTS_REGISTRY)
    bands = {"jekyll": {"range": [4010, 4039]}, "livereload": {"range": [35730, 35759]},
             "workspace": {"range": [4040, 4069]}, "workspace_livereload": {"range": [35760, 35789]}}

    def problems(host, band, port, lr=None, bands=bands):
        alloc = {"port": port, "band": band, "var": "X_PORT", **({"livereload": lr} if lr else {})}
        # a compose file that is not on disk: the gate skips its service check
        proj = {"host": host, "compose": "projects/absent/docker-compose.yml", "services": {"web": alloc}}
        return gate.validate({"bands": bands, "projects": {"p": proj}})

    assert problems("devenv", "workspace", 4040, lr=35760) == []
    assert problems("compose", "jekyll", 4010, lr=35730) == []
    assert any("must be a workspace band" in p for p in problems("devenv", "jekyll", 4012, lr=35732))
    assert any("for host=devenv projects only" in p for p in problems("compose", "workspace", 4040))
    assert any("livereload 35732 outside band 'workspace_livereload'" in p
               for p in problems("devenv", "workspace", 4040, lr=35732))
    overlapping = {**bands, "frontend": {"range": [5000, 5199]}, "workspace_node": {"range": [5000, 5019]}}
    assert any("overlap" in p for p in problems("compose", "jekyll", 4010, bands=overlapping))


def test_the_node_block_registers_every_listener_with_an_owner_and_a_lawful_bind():
    """`nodes:` in _data/ports.yml: what listens on a fleet node beside the compose
    stack (bamr87/bamr87#1205). Every row names an owner and a bind; a LAN bind
    is only a recorded exception (constitution § 30.1); an unidentified port cites
    its issue; a host-bound port is claimed against the allocation, a container
    port is not; and the committed block validates clean."""
    gate = _dev_stack_gate()
    assert gate.validate(PORTS_REGISTRY) == [], gate.validate(PORTS_REGISTRY)
    x870e = PORTS_REGISTRY["nodes"]["x870e"]["services"]
    assert {"node-exporter", "twindash-exporter", "twindash-triage"} <= set(x870e), sorted(x870e)
    assert x870e["unidentified-8081"]["status"] == "unidentified" and "#1197" in x870e["unidentified-8081"]["issue"]
    bands = {"api": {"range": [8100, 8149]}}

    def problems(svc, project_port=None):
        reg = {"bands": bands, "nodes": {"n": {"services": {"s": svc}}}}
        if project_port:
            reg["projects"] = {"p": {"host": "hub", "services": {"web": {"port": project_port, "band": "api", "var": "P"}}}}
        return gate.validate(reg)

    ok = {"port": 9105, "bind": "loopback", "owner": "twindash"}
    assert problems(ok) == []
    assert any("no owner" in p for p in problems({"port": 9105, "bind": "loopback"}))
    assert any("bind must be one of" in p for p in problems({"port": 9105, "bind": "0.0.0.0", "owner": "x"}))
    assert any("port must be an integer" in p for p in problems({"port": "9105", "bind": "loopback", "owner": "x"}))
    assert any("status must be one of" in p for p in problems({**ok, "status": "mystery"}))
    assert problems({**ok, "status": "planned"}) == []  # a deployed-later unit reserves its port
    assert any("§ 30.1" in p for p in problems({"port": 8123, "bind": "lan", "owner": "ha"}))
    assert problems({"port": 8123, "bind": "lan", "owner": "ha", "status": "personal"}) == []
    assert problems({"port": 8123, "bind": "lan", "owner": "ha", "token": True}) == []
    assert any("cites the issue" in p for p in problems({"port": 8081, "bind": "lan", "owner": "unknown", "status": "unidentified"}))
    # a host-bound node port collides with an allocation on the same number; a container port does not
    assert any("claimed twice" in p for p in problems({"port": 8123, "bind": "loopback", "owner": "ha"}, project_port=8123))
    assert problems({"port": 8123, "bind": "fleet", "owner": "c"}, project_port=8123) == []
    assert any("no services" in p for p in gate.validate({"bands": bands, "nodes": {"n": {}}}))


def test_a_service_joining_fleet_net_keeps_its_default_network():
    """A service that names no networks is on the implicit `default`; an
    override listing only fleet-net REPLACED that, and law-ai's backend lost
    `postgres` (stress run on x870e, 2026-12-03). One that names its own
    networks stays additive."""
    import os
    import tempfile

    class Tags(yaml.SafeLoader):
        pass

    def any_tag(loader, _suffix, node):
        if isinstance(node, yaml.SequenceNode):
            return loader.construct_sequence(node)
        if isinstance(node, yaml.MappingNode):
            return loader.construct_mapping(node)
        return loader.construct_scalar(node)

    Tags.add_multi_constructor("!", any_tag)
    gate = _dev_stack_gate()
    tracing = ["PHOENIX_COLLECTOR_ENDPOINT=http://phoenix:6006"]
    compose = {"services": {"phoenix": {"image": "arizephoenix/phoenix"},
                            "api": {"image": "x", "environment": tracing},
                            "worker": {"image": "x", "environment": tracing, "networks": ["backend"]}},
               "networks": {"backend": {}}}
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "docker-compose.yml")
        with open(path, "w") as fh:
            fh.write(yaml.safe_dump(compose))
        text = gate.gen_override({"shared": {"phoenix": {"default": True}}, "projects": {}},
                                 "p", {"host": "compose", "compose": path, "services": {}})
    services = yaml.load(text, Loader=Tags)["services"]
    assert services["api"]["networks"] == ["default", "fleet-net"], services["api"]
    assert services["worker"]["networks"] == ["fleet-net"], "a declared network list stays additive"


def test_a_compose_file_that_already_matches_gets_no_override():
    """A repo that publishes its allocated port through its variable needs nothing from
    the hub. An override with an empty service block would be a null service."""
    import os
    import tempfile

    gate = _dev_stack_gate()
    spec = {"port": 8121, "band": "api", "var": "ARCH_PORT"}

    def override(port: str):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "docker-compose.yml")
            with open(path, "w") as fh:
                fh.write(yaml.safe_dump({"services": {"app": {"image": "x", "ports": [port]}}}))
            return gate.gen_override({"shared": {}, "projects": {}}, "p",
                                     {"host": "compose", "compose": path, "services": {"app": spec}})

    assert override("127.0.0.1:${ARCH_PORT:-8121}:8121") is None
    assert "8121" in override("8000:8121"), "a hardcoded port is still overridden"


# --------------------------------------------------------------------------- #
def main() -> int:
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  ✓ {name}")
            except AssertionError as exc:
                failures += 1
                print(f"  ✗ {name}: {exc}")
    print("OK — container plane tests" if not failures else f"FAIL — {failures} test(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
