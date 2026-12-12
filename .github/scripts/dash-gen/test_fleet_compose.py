#!/usr/bin/env python3
"""
Fixture tests for the fleet's container plane — the port map and the overrides.

Offline: no docker, no network, no submodule checkout. Every test is a sensor
for a way this can fail WITHOUT an error message, which is the whole failure
mode of container orchestration:

  * a port collision does not raise at `docker compose up` — the second binder
    fails, the container restarts, and the symptom is a flapping service three
    layers from the cause;
  * a generated override that appends instead of replacing brings the original
    colliding port back alongside the new one;
  * a livereload port remapped into the middle of a site's block leaves the
    site working and reload silently dead;
  * and a project matched by `name` instead of `submodule_path` is simply
    absent from the fleet — `zer0-CMS` lives in `projects/zer0-cms`.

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


def _project(slug="demo", port=4010):
    return {"name": slug, "slug": slug, "dev_port": port,
            "dir": REPO_ROOT / "projects" / slug,
            "compose": REPO_ROOT / "projects" / slug / "docker-compose.yml"}


# --------------------------------------------------------------------------- #
# parsing what a compose file actually wrote
# --------------------------------------------------------------------------- #
def test_every_port_shape_the_fleet_actually_uses_parses():
    cases = {
        "4000:4000": (None, "4000", 4000),
        "127.0.0.1:4000:4000": ("127.0.0.1", "4000", 4000),
        "${SITE_PORT:-4000}:4000": (None, "${SITE_PORT:-4000}", 4000),
        # djangoerp writes a VARIABLE bind address. Before this parsed, its five
        # mappings fell through unremapped — a collision the map cannot see.
        "${BIND_HOST:-127.0.0.1}:${POSTGRES_PORT:-5433}:5432":
            ("${BIND_HOST:-127.0.0.1}", "${POSTGRES_PORT:-5433}", 5432),
        "127.0.0.1:6379:6379/tcp": ("127.0.0.1", "6379", 6379),
    }
    for spec, (ip, host, cont) in cases.items():
        p = fc.parse_port(spec)
        assert p, f"failed to parse {spec!r}"
        assert p["host_ip"] == ip and p["host"] == host and p["cont"] == cont, (spec, p)


def test_a_port_that_publishes_nothing_is_left_alone():
    # `"5432"` exposes without publishing; there is nothing to remap and
    # nothing that can collide.
    assert fc.parse_port("5432") is None
    assert fc.parse_port("5432/tcp") is None


# --------------------------------------------------------------------------- #
# the allocation
# --------------------------------------------------------------------------- #
def test_host_ports_are_remapped_and_container_ports_are_not():
    services = {"site": {"ports": ["4000:4000", "35729:35729"]}}
    ports, _ = fc.allocate_ports(_project("zer0-pages", 4012), services, CONTRACT)
    assert ports["site"] == ["127.0.0.1:4012:4000", "127.0.0.1:35732:35729"], ports
    # The container port is the app's own config; changing it would break the
    # app rather than free a port.
    for m in ports["site"]:
        assert m.endswith((":4000", ":35729"))


def test_livereload_is_allocated_from_its_own_range_not_the_sequence():
    """Jekyll embeds the livereload port in the page it serves.

    Allocating it sequentially would put it inside the site's port block, and
    the site would look fine while reload quietly stopped working.
    """
    services = {"site": {"ports": ["4000:4000", "35729:35729"]}}
    ports, _ = fc.allocate_ports(_project("x", 4012), services, CONTRACT)
    lr_lo, lr_hi = CONTRACT["ports"]["livereload"]
    lr = int(ports["site"][1].split(":")[1])
    assert lr_lo <= lr <= lr_hi, f"{lr} outside the livereload range"


def test_livereload_ports_are_unique_across_projects():
    """The regression that the generator's own validator caught.

    Counting livereload from the low end of the range restarts at that number
    for every project, so all six Jekyll sites were handed 35730 and only the
    first would ever bind. Deriving it from dev_port's offset makes it unique
    wherever dev_port is.
    """
    services = {"s": {"ports": ["4000:4000", "35729:35729"]}}
    seen = set()
    for slug, port in (("a", 4010), ("b", 4012), ("c", 4014), ("d", 4016), ("e", 4018)):
        ports, _ = fc.allocate_ports(_project(slug, port), services, CONTRACT)
        lr = ports["s"][1]
        assert lr not in seen, f"{slug} reuses livereload {lr}"
        seen.add(lr)


def test_allocation_is_stable_across_runs():
    # A regenerate that reshuffles the map invalidates every bookmark and every
    # launch config that referenced it.
    services = {"a": {"ports": ["3000:3000"]}, "b": {"ports": ["8000:8000", "9000:9000"]}}
    first, _ = fc.allocate_ports(_project("p", 8010), services, CONTRACT)
    second, _ = fc.allocate_ports(_project("p", 8010), services, CONTRACT)
    assert first == second


def test_multiple_services_share_one_project_block_in_order():
    services = {"web": {"ports": ["3000:3000"]}, "api": {"ports": ["3001:3001"]}}
    ports, _ = fc.allocate_ports(_project("ai-seed", 3014), services, CONTRACT)
    assert ports["web"] == ["127.0.0.1:3014:3000"]
    assert ports["api"] == ["127.0.0.1:3015:3001"]


# --------------------------------------------------------------------------- #
# validation — the part that runs before anything is written
# --------------------------------------------------------------------------- #
def test_a_collision_between_projects_is_an_error_not_a_warning():
    allocs = {
        "a": {"dev_port": 4010, "kind": "jekyll", "ports": {"s": ["127.0.0.1:4010:4000"]}},
        "b": {"dev_port": 4012, "kind": "jekyll", "ports": {"s": ["127.0.0.1:4010:4000"]}},
    }
    errs = fc.validate(allocs, CONTRACT)
    assert any("already taken" in e for e in errs), errs


def test_landing_on_a_hub_port_is_an_error():
    allocs = {"a": {"dev_port": 4010, "kind": "jekyll",
                    "ports": {"s": ["127.0.0.1:4001:4000"]}}}   # the console
    errs = fc.validate(allocs, CONTRACT)
    assert any("Harness Console" in e for e in errs), errs


def test_a_dev_port_outside_its_kind_range_is_an_error():
    allocs = {"a": {"dev_port": 9999, "kind": "jekyll", "ports": {}}}
    assert any("outside the jekyll range" in e for e in fc.validate(allocs, CONTRACT)), \
        "a port outside its range would collide with another kind's block"


def test_the_committed_registry_validates_clean():
    """The real map, not a fixture. This is the test that fails when someone
    adds a project and picks a port by eye."""
    ports = [(p["dev_port"], p["name"]) for p in REGISTRY if p.get("dev_port")]
    assert ports, "no project declares dev_port"
    nums = [n for n, _ in ports]
    dupes = {n for n in nums if nums.count(n) > 1}
    assert not dupes, f"duplicate dev_port in the registry: {dupes}"
    for n, name in ports:
        assert n not in fc.HUB_PORTS, f"{name}: dev_port {n} is the hub's {fc.HUB_PORTS[n]}"
        kinds = [k for k, (lo, hi) in CONTRACT["ports"].items()
                 if k != "livereload" and lo <= n <= hi]
        assert kinds, f"{name}: dev_port {n} is in no declared range"


# --------------------------------------------------------------------------- #
# the override document
# --------------------------------------------------------------------------- #
def test_the_override_replaces_ports_rather_than_appending():
    """`!override` is load-bearing.

    Without it compose MERGES the two port lists, so the original colliding
    port comes back alongside the new one and the project still refuses to
    start — with a conflict on a port the override appears to have changed.
    """
    services = {"site": {"ports": ["4000:4000"]}}
    text = fc.render_override(_project("zer0-pages", 4012), services, CONTRACT)
    assert "ports: !override" in text
    assert "networks: !override" in text


def test_the_override_is_valid_yaml_once_the_compose_tags_are_known():
    services = {"site": {"ports": ["4000:4000", "35729:35729"]},
                "db": {"image": "postgres:15-alpine", "ports": ["5432:5432"]}}
    text = fc.render_override(_project("p", 8010), services, CONTRACT)

    class L(yaml.SafeLoader):
        pass
    L.add_constructor("!override", lambda ldr, node:
                      ldr.construct_sequence(node) if isinstance(node, yaml.SequenceNode)
                      else ldr.construct_scalar(node))
    doc = yaml.load(text, Loader=L)
    assert set(doc["services"]) == {"site", "db"}
    assert doc["networks"][CONTRACT["network"]]["external"] is True
    assert doc["networks"][CONTRACT["network"]]["name"] == CONTRACT["network"]


def test_every_service_joins_the_shared_network_keeping_its_own():
    services = {"web": {"networks": ["barody-network"], "ports": ["8000:8000"]}}
    text = fc.render_override(_project("barodybroject", 4020), services, CONTRACT)
    assert "barody-network" in text, "a project's internal network must survive"
    assert CONTRACT["network"] in text


def test_a_shared_service_is_only_disabled_when_the_project_opted_in():
    services = {"postgres": {"image": "postgres:16-alpine"}}
    # No opt-in: the project keeps its own Postgres, just on a free port.
    assert fc.disabled_services(_project("law-ai", 8010), services) == {}
    # Opt-in: its app has been repointed at the hub's `db`, so its own is off.
    p = dict(_project("law-ai", 8010), shared_services=["postgres"])
    assert fc.disabled_services(p, services) == {"postgres": "postgres"}


def test_disabling_uses_a_profile_nothing_activates():
    services = {"postgres": {"image": "postgres:16-alpine", "ports": ["5432:5432"]}}
    p = dict(_project("law-ai", 8010), shared_services=["postgres"])
    text = fc.render_override(p, services, CONTRACT)
    assert 'profiles: !override ["disabled"]' in text


# --------------------------------------------------------------------------- #
# the shared database
# --------------------------------------------------------------------------- #
def test_db_init_creates_one_database_per_opted_in_project():
    projects = [{"slug": "law-ai", "database": True}, {"slug": "aieo", "database": True},
                {"slug": "it-journey"}]
    sh = fc.render_db_init(projects, CONTRACT)
    assert 'ensure "law_ai" "law_ai"' in sh, "a hyphen is not legal in an unquoted identifier"
    assert 'ensure "aieo" "aieo"' in sh
    assert "it_journey" not in sh, "a project that did not ask for a database must not get one"


def test_db_init_is_idempotent_by_construction():
    """Postgres runs /docker-entrypoint-initdb.d ONCE, on an empty data dir.

    A volume created before a project was registered would never see it, so
    `dash up` re-pipes the same script on every start — which is only safe if
    every statement is guarded.
    """
    sh = fc.render_db_init([{"slug": "x", "database": True}], CONTRACT)
    assert "WHERE NOT EXISTS" in sh
    assert sh.count("WHERE NOT EXISTS") >= 2, "both the role and the database need the guard"
    assert "set -euo pipefail" in sh


# --------------------------------------------------------------------------- #
# target resolution
# --------------------------------------------------------------------------- #
def test_groups_resolve_to_registered_projects():
    projects = [{"slug": s, "dev_port": 4010 + i}
                for i, s in enumerate(["it-journey"])]
    targets, problems = fc.resolve_targets(projects, CONTRACT, [], "jekyll", False)
    assert {t["slug"] for t in targets} == {"it-journey"}
    # The rest of the group is not checked out here — reported, never fatal.
    assert all("not a registered project" in p for p in problems)


def test_an_unknown_group_is_reported_with_the_list():
    _, problems = fc.resolve_targets([], CONTRACT, [], "nope", False)
    assert any("no such group" in p for p in problems), problems


def test_every_group_member_exists_in_the_registry():
    """A typo in a group name silently drops a project from `--group`."""
    known = {Path(p["submodule_path"]).name for p in REGISTRY if p.get("submodule_path")}
    for group, members in (CONTRACT.get("groups") or {}).items():
        for m in members:
            assert m in known, f"containers.groups.{group} names '{m}', which is not a submodule"


# --------------------------------------------------------------------------- #
# the two port spaces
# --------------------------------------------------------------------------- #
def test_workspace_ranges_never_overlap_the_fleet_ranges():
    """Nine projects have no compose file and still run inside `devenv`.

    devenv publishes a block for them, and the fleet map publishes one per
    project. If the two overlap, an F5 in the workspace and a `dash up` want
    the same host port — and the loser does not error, it just never binds.
    """
    ranges = CONTRACT["ports"]
    ws = {k: v for k, v in ranges.items() if k.startswith("workspace")}
    fleet = {k: v for k, v in ranges.items()
             if not k.startswith("workspace") and k != "livereload"}
    assert ws, "no workspace range declared, but devenv still publishes one"
    for wk, (wlo, whi) in ws.items():
        for fk, (flo, fhi) in fleet.items():
            assert whi < flo or wlo > fhi, \
                f"{wk} {wlo}-{whi} overlaps {fk} {flo}-{fhi}"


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


def test_no_project_dev_port_lands_in_the_workspace_block():
    ws = [v for k, v in CONTRACT["ports"].items() if k.startswith("workspace")]
    for p in REGISTRY:
        n = p.get("dev_port")
        if not n:
            continue
        for lo, hi in ws:
            assert not lo <= n <= hi, \
                f"{p['name']}: dev_port {n} is inside devenv's workspace block {lo}-{hi}"


# --------------------------------------------------------------------------- #
# the dev-stack registry: _data/ports.yml, gated by tools/fleet-compose.py
# --------------------------------------------------------------------------- #
PORTS_REGISTRY = yaml.safe_load((REPO_ROOT / "_data" / "ports.yml").read_text())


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
