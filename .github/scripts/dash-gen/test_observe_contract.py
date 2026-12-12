#!/usr/bin/env python3
"""
The log plane's contract tests: docker-compose.yml <-> _data/fleet.yml <-> the
committed saved objects, asserted in BOTH directions.

Bidirectional is the point, the way test_schedule.py is bidirectional: a
declared dataset with no index template is as broken as a template for a
dataset nobody declared, and only checking one direction finds half of them.

Each test is a sensor for a failure this plane can have without erroring:

  * a port that moved in compose but not in the contract — the console then
    embeds a URL nothing is listening on, and an iframe renders blank;
  * Grafana published on 3000, which the wiki service already owns — compose
    starts, one of the two loses the port, and which one depends on ordering;
  * a hand-edited ILM policy — the cluster then expires on a schedule the
    contract does not describe, which is only visible as missing data later;
  * a dashboard id that drifted from the contract — same blank iframe, no
    error in any log, which is exactly why the ids are pinned.

    python3 .github/scripts/dash-gen/test_observe_contract.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fleet_observe as fo  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
COMPOSE = REPO_ROOT / "docker-compose.yml"
ENV_EXAMPLE = REPO_ROOT / ".env.example"
CONFIG = REPO_ROOT / "tools" / "observability"

CONTRACT = fo.load_contract()
CONTRACT_FLEET = yaml.safe_load((REPO_ROOT / "_data" / "fleet.yml").read_text())
DC = yaml.safe_load(COMPOSE.read_text())
SERVICES = DC["services"]
ELK = {n: s for n, s in SERVICES.items() if "elk" in (s.get("profiles") or [])}
METRICS = {n: s for n, s in SERVICES.items() if "metrics" in (s.get("profiles") or [])}
COLLECTOR = yaml.safe_load((CONFIG / "otel-collector" / "config.yaml").read_text())
ENV = dict(
    line.split("=", 1) for line in ENV_EXAMPLE.read_text().splitlines()
    if line and not line.startswith("#") and "=" in line
)


PORT_RX = re.compile(
    r"^(?:(?P<host>[\d.]+):)?"                      # optional bind address
    r"(?:\$\{[A-Z_][A-Z0-9_]*(?::-(?P<dflt>\d+))?\}|(?P<lit>\d+))"   # ${VAR:-N} or N
    r":(?P<container>\d+)$")


def _ports(svc: dict) -> list[str]:
    return [str(p) for p in (svc.get("ports") or [])]


def _host_ports(svc: dict) -> list[str]:
    """The port each mapping actually publishes on the host.

    Parsed rather than split on ':' — every port in this file is written
    `127.0.0.1:${NAME:-1234}:1234`, and a naive split lands inside the ${...}
    and compares the variable name to a number, which passes nothing and
    proves nothing.
    """
    out = []
    for spec in _ports(svc):
        m = PORT_RX.match(spec)
        assert m, f"unparsed port mapping {spec!r}"
        out.append(m.group("dflt") or m.group("lit"))
    return out


def _default(value: str) -> str:
    """A `${VAR:-default}` value as compose resolves it with VAR unset — the
    Docker default the contract holds; a node overrides it from .env."""
    m = re.fullmatch(r"\$\{[A-Z0-9_]+:-([^}]*)\}", value.strip())
    return m.group(1) if m else value


def _env(svc: dict) -> dict:
    raw = svc.get("environment") or []
    if isinstance(raw, dict):
        return {k: _default(str(v)) for k, v in raw.items()}
    return {k: _default(v) for k, v in (item.split("=", 1) for item in raw if "=" in item)}


# --------------------------------------------------------------------------- #
# the profile exists and is shaped like the rest of the file
# --------------------------------------------------------------------------- #
def test_the_elk_profile_holds_the_whole_stack():
    assert set(ELK) == {
        "elasticsearch", "logstash", "kibana", "filebeat", "grafana", "qdrant",
    }, sorted(ELK)


def test_the_cli_and_the_console_name_exactly_the_profile_members():
    """`docker compose --profile elk up` ALSO starts the default profile.

    So both front doors name the five services explicitly, and both lists have
    to stay equal to the profile — otherwise "start the log plane" starts the
    whole bench, or silently leaves a service out of it.
    """
    import re
    dash = (REPO_ROOT / "tools" / "dash").read_text()
    m = re.search(r"ELK_SERVICES=\(([^)]*)\)", dash)
    assert m, "tools/dash no longer names the elk services"
    assert set(m.group(1).split()) == set(ELK), sorted(set(m.group(1).split()) ^ set(ELK))

    sys.path.insert(0, str(REPO_ROOT / "tools" / "console"))
    import core  # noqa: WPS433
    assert set(core.ELK_SERVICES) == set(ELK), sorted(set(core.ELK_SERVICES) ^ set(ELK))
    argv, _ = core.build_argv("observe-up", {})
    for name in ELK:
        assert name in argv, f"{name} missing from the console's up command"


def test_grafana_also_carries_the_metrics_profile():
    # FF-0003 adds Prometheus + an OTel collector under `metrics`; Grafana has
    # to come up with either, or that work has to re-open this file.
    assert set(SERVICES["grafana"]["profiles"]) == {"elk", "metrics"}


def test_every_elk_service_follows_the_house_conventions():
    for name, svc in ELK.items():
        # No container_name: names are global to the Docker daemon, so the
        # Docker standard (docs/DOCKER.md rule N1, enforced by the drift gate)
        # drops them unless a script or config references the name.
        assert "container_name" not in svc, f"{name} sets container_name (Docker standard N1)"
        # The shared fleet network, not a per-project one: the log plane has to
        # see containers from every compose project, which is the whole reason
        # the network is named and shared (docs/CONTAINERS.md).
        net = (CONTRACT_FLEET.get("containers") or {}).get("network", "fleet")
        assert net in (svc.get("networks") or []), f"{name} is off the {net} network"
        for port in _ports(svc):
            assert port.startswith("127.0.0.1:"), f"{name} publishes {port} on all interfaces"


def test_every_elk_service_has_a_named_volume_or_is_stateless():
    for name, svc in ELK.items():
        # A bind mount starts with a path, or with `${VAR:-/path}` when a node
        # (rootless Podman) points it somewhere else; neither is a named volume.
        named = [v for v in (svc.get("volumes") or []) if not v.startswith((".", "/", "${"))]
        assert named, f"{name} has no named volume — its state dies with the container"
        for spec in named:
            vol = spec.split(":", 1)[0]
            assert vol in DC["volumes"], f"{name} mounts undeclared volume {vol}"


def test_the_stack_starts_in_dependency_order():
    for name in ("logstash", "kibana", "grafana"):
        dep = ELK[name].get("depends_on") or {}
        assert dep.get("elasticsearch", {}).get("condition") == "service_healthy", \
            f"{name} may start before elasticsearch can answer"
    assert (ELK["filebeat"].get("depends_on") or {}).get("logstash", {}).get("condition") \
        == "service_healthy", "filebeat may ship into a pipeline that is not listening"


def test_elasticsearch_waits_for_yellow_not_green():
    # A single node can never allocate a replica, so green never arrives and a
    # green healthcheck hangs the whole profile forever.
    test = " ".join(ELK["elasticsearch"]["healthcheck"]["test"])
    assert "wait_for_status=yellow" in test, test


# --------------------------------------------------------------------------- #
# compose <-> fleet.yml <-> .env.example
# --------------------------------------------------------------------------- #
def test_published_ports_match_the_urls_in_the_contract():
    want = {
        "elasticsearch": CONTRACT["logs"]["elasticsearch"],
        "kibana": CONTRACT["logs"]["kibana"],
        "grafana": CONTRACT["metrics"]["grafana"],
        "qdrant": CONTRACT["indexing"]["qdrant"],
    }
    for name, url in want.items():
        port = url.rsplit(":", 1)[1]
        published = _host_ports(ELK[name])
        assert port in published, \
            f"{name}: contract says {url}, compose publishes {published} — the console " \
            "would embed a URL nothing is listening on"


def test_grafana_does_not_take_the_wiki_port():
    # Grafana's own default is 3000 and the wiki has owned it since before this
    # plane existed. Two services on one port is a race, not an error.
    wiki = _host_ports(SERVICES["wiki"])
    assert "3000" in wiki, "the premise moved: the wiki no longer owns 3000"
    assert "3000" not in _host_ports(ELK["grafana"]), "grafana is publishing on the wiki's port"


def test_image_tags_agree_with_the_contract():
    want_elastic = CONTRACT["logs"]["stack_version"]
    want_grafana = CONTRACT["metrics"]["grafana_version"]
    for name in ("elasticsearch", "logstash", "kibana", "filebeat"):
        image = ELK[name]["image"]
        assert f":-{want_elastic}}}" in image, f"{name}: {image} does not default to {want_elastic}"
    assert f":-{want_grafana}}}" in ELK["grafana"]["image"], ELK["grafana"]["image"]
    assert ENV.get("ELASTIC_VERSION") == want_elastic, ".env.example drifted from the contract"
    assert ENV.get("GRAFANA_VERSION") == want_grafana, ".env.example drifted from the contract"


def test_heap_defaults_agree_everywhere_they_are_written():
    """Three copies of the same number: the contract, the compose default and
    .env.example. Elasticsearch takes roughly 2x its heap in RSS, and when it
    is too large for the machine the container exits 137 with no message of its
    own — so a stale copy here is a start failure that explains nothing."""
    heap = CONTRACT["logs"]["ship"]["heap"]
    es_env = _env(ELK["elasticsearch"])["ES_JAVA_OPTS"]
    assert f":-{heap['elasticsearch']}" in es_env, f"compose default drifted from {heap}"
    assert ENV.get("ES_HEAP") == heap["elasticsearch"], ".env.example drifted from the contract"
    ls_env = _env(ELK["logstash"])["LS_JAVA_OPTS"]
    assert f":-{heap['logstash']}" in ls_env, f"compose default drifted from {heap}"
    assert ENV.get("LS_HEAP") == heap["logstash"], ".env.example drifted from the contract"
    # -Xms and -Xmx must match: a JVM allowed to grow its heap will, and an
    # Elasticsearch that grows into the bench gets the rest of it OOM-killed.
    assert es_env.count(heap["elasticsearch"]) == 2, f"-Xms and -Xmx disagree: {es_env}"


def test_every_logstash_pipeline_sets_its_workers():
    """Left unset, each pipeline gets one worker per CPU the container sees:
    four pipelines on this bench's 11-CPU Docker VM were 44 workers, each with
    its own compiled filters, on a heap sized for the machine. The workers are
    sized for the heap, not the other way round; the heap itself is held by
    test_heap_defaults_agree_everywhere_they_are_written."""
    pipes = yaml.safe_load((CONFIG / "logstash" / "pipelines.yml").read_text())
    total = 0
    for pipe in pipes:
        workers = pipe.get("pipeline.workers")
        assert isinstance(workers, int) and workers >= 1, \
            f"{pipe['pipeline.id']}: pipeline.workers is unset, so it defaults to the CPU count"
        total += workers
    assert total <= 8, f"{total} pipeline workers for a {CONTRACT['logs']['ship']['heap']['logstash']} heap"


def test_env_example_declares_every_variable_the_elk_profile_reads():
    declared = set(ENV)
    for name, svc in ELK.items():
        for ref in re.findall(r"\$\{([A-Z_][A-Z0-9_]*)(?::-[^}]*)?\}", yaml.safe_dump(svc)):
            assert ref in declared, f"{name} reads ${ref} which .env.example never mentions"


def test_embedding_is_actually_enabled_on_both_uis():
    # Both settings are load-bearing for the console's Observe tab and both
    # fail the same way when wrong: a blank iframe and nothing in any log.
    kib = _env(ELK["kibana"])
    assert kib.get("SERVER_SECURITYRESPONSEHEADERS_DISABLEEMBEDDING") == "false"
    assert kib.get("SERVER_PUBLICBASEURL") , "kibana generates wrong absolute URLs without this"
    graf = _env(ELK["grafana"])
    assert graf.get("GF_SECURITY_ALLOW_EMBEDDING") == "true"
    assert graf.get("GF_AUTH_ANONYMOUS_ENABLED") == "true", "an embed cannot complete a login"
    assert graf.get("GF_AUTH_ANONYMOUS_ORG_ROLE") == "Viewer", "the portal is read-only"


def test_the_config_this_stack_mounts_is_committed():
    for name, svc in ELK.items():
        for spec in (svc.get("volumes") or []):
            src = spec.split(":", 1)[0]
            if src.startswith("./"):
                assert (REPO_ROOT / src[2:]).exists(), f"{name} mounts missing {src}"
                assert spec.endswith(":ro"), f"{name} mounts {src} writable"


# --------------------------------------------------------------------------- #
# the rendered cluster configuration is the committed one
# --------------------------------------------------------------------------- #
def test_committed_elasticsearch_config_equals_what_the_contract_renders():
    policies, templates = fo.render_all(CONTRACT)
    for path, rendered in ((CONFIG / "elasticsearch" / "ilm-policies.json", policies),
                           (CONFIG / "elasticsearch" / "index-templates.json", templates)):
        assert path.exists(), f"{path.name} is missing — run: tools/dash observe verify --write"
        assert json.loads(path.read_text()) == rendered, \
            f"{path.name} was hand-edited; re-render with tools/dash observe verify --write"


def test_committed_dashboards_equal_what_the_contract_renders():
    ndjson = CONFIG / "kibana" / "dashboards.ndjson"
    objs = [json.loads(line) for line in ndjson.read_text().splitlines() if line.strip()]
    assert objs == fo.kibana_saved_objects(CONTRACT), \
        "kibana saved objects drifted — tools/dash observe verify --write"
    grafana = CONFIG / "grafana" / "dashboards" / "fleet-logs.json"
    assert json.loads(grafana.read_text()) == fo.grafana_dashboard(CONTRACT), \
        "grafana dashboard drifted — tools/dash observe verify --write"


def test_kibana_import_format_is_one_object_per_line():
    # The saved-objects import API rejects a JSON array outright. This is the
    # kind of thing that only shows up as a failed bootstrap on a fresh volume.
    text = (CONFIG / "kibana" / "dashboards.ndjson").read_text()
    assert not text.lstrip().startswith("["), "NDJSON, not a JSON array"
    for line in text.splitlines():
        if line.strip():
            json.loads(line)


def test_every_dataset_has_a_policy_a_template_and_a_data_view():
    policies, templates = fo.render_all(CONTRACT)
    views = {o["attributes"]["title"] for o in fo.kibana_saved_objects(CONTRACT)
             if o["type"] == "index-pattern"}
    for key, dataset in CONTRACT["logs"]["datasets"].items():
        assert f"{dataset}-logs" in policies, f"{key} has no ILM policy"
        assert f"{dataset}-logs" in templates, f"{key} has no index template"
        assert f"logs-{dataset}-*" in views, f"{key} has no Kibana data view"
    # …and nothing the other way round.
    declared = {f"{d}-logs" for d in CONTRACT["logs"]["datasets"].values()}
    assert set(policies) == declared, f"orphan policies: {set(policies) - declared}"
    assert set(templates) == declared, f"orphan templates: {set(templates) - declared}"


def test_probing_services_get_service_dns_not_loopback():
    """Regression: the console reported all three planes DOWN while all three
    were up.

    It runs in a container, where `http://127.0.0.1:9200` is the container's own
    loopback and nothing is listening. The contract's URLs are the BROWSER's —
    they are also the embed URLs — so a server-side probe needs the service-DNS
    form. docker-compose.yml already draws exactly this distinction for Phoenix
    (PHOENIX_COLLECTOR_ENDPOINT vs PHOENIX_UI_URL); these are the same split for
    the rest of the planes, and the services that probe must carry them.
    """
    want = {"ES_URL": "http://elasticsearch:9200", "KIBANA_URL": "http://kibana:5601",
            "GRAFANA_URL": "http://grafana:3000", "LOGSTASH_URL": "http://logstash:8088",
            "QDRANT_URL": "http://qdrant:6333", "PROMETHEUS_URL": "http://prometheus:9090",
            "OTEL_COLLECTOR_URL": "http://otel-collector:13133",
            "OLLAMA_URL": "http://host.docker.internal:11434"}
    for svc in ("console", "devenv"):
        env = _env(SERVICES[svc])
        for name, url in want.items():
            assert env.get(name) == url, f"{svc}: {name} is {env.get(name)!r}, want {url!r}"
            assert "127.0.0.1" not in env[name], f"{svc}: {name} must not be loopback"
    # Grafana's CONTAINER port is 3000 even though the host publishes 3001 —
    # service DNS reaches the container port, and mixing the two is the bug.
    assert want["GRAFANA_URL"].endswith(":3000")
    assert CONTRACT["metrics"]["grafana"].endswith(":3001"), "the browser URL is the published one"
    # …and the module honours them.
    import os
    old = os.environ.get("GRAFANA_URL")
    os.environ["GRAFANA_URL"] = "http://grafana:3000"
    try:
        assert fo.probe_url("grafana", CONTRACT["metrics"]["grafana"]) == "http://grafana:3000"
    finally:
        if old is None:
            del os.environ["GRAFANA_URL"]
        else:
            os.environ["GRAFANA_URL"] = old
    # With nothing set, the contract URL is the answer — the native case.
    # "Nothing set" has to be made true: inside the console container (where
    # the console's own Tests job runs this file) KIBANA_URL IS set.
    old_kibana = os.environ.pop("KIBANA_URL", None)
    try:
        assert fo.probe_url("kibana", "http://127.0.0.1:5601") == "http://127.0.0.1:5601"
    finally:
        if old_kibana is not None:
            os.environ["KIBANA_URL"] = old_kibana


def test_qdrant_is_labelled_and_the_shipper_stack_is_not():
    """A labelled shipper ships its own output. That is a feedback loop.

    qdrant is a producer that happens to start with the profile, so it is
    labelled and its logs land in the container dataset. The five services
    that ARE the plane stay unlabelled.
    """
    shipper = {"elasticsearch", "logstash", "kibana", "filebeat", "grafana"}
    for name in shipper:
        labels = ELK[name].get("labels") or {}
        assert "com.bamr87.fleet.project" not in labels, f"{name} would ship its own output"
    labels = ELK["qdrant"].get("labels") or {}
    assert labels.get("com.bamr87.fleet.project") == "bamr87", labels
    assert ELK["qdrant"].get("logging", {}).get("driver") == "json-file"


def test_kilo_indexing_agrees_with_the_contract_and_includes_submodules():
    """Two copies of the same URLs: what Kilo reads, and what observe status probes.

    A drifted URL is an index that writes somewhere status never looks, which
    presents as an empty search and a green vector store. The scanner includes
    submodule working trees by walking the worktree — so the config must not
    exclude projects/, and status must be able to name every declared path.
    """
    # JSONC, as Kilo reads it: whole-line comments and trailing commas (tools/test_vscode_launch.py jsonc).
    text = re.sub(r"^\s*//.*$", "", (REPO_ROOT / "kilo.jsonc").read_text(), flags=re.M)
    cfg = json.loads(re.sub(r",(\s*[}\]])", r"\1", text))["indexing"]
    contract = CONTRACT["indexing"]
    assert cfg["enabled"] is True
    assert cfg["provider"] == contract["provider"]
    assert cfg["model"] == contract["model"]
    assert cfg["vectorStore"] == "qdrant"
    assert cfg["qdrant"]["url"] == contract["qdrant"]
    assert f":-{contract['qdrant_version']}}}" in ELK["qdrant"]["image"], ELK["qdrant"]["image"]
    assert ENV.get("QDRANT_VERSION") == contract["qdrant_version"]
    assert cfg["ollama"]["baseUrl"] == contract["embedder"]
    rules = [ln.strip() for ln in (REPO_ROOT / ".gitignore").read_text().splitlines()
             if ln.strip() and not ln.lstrip().startswith("#")]
    hiding = [r for r in rules if r.lstrip("/").rstrip("/*") == "projects"]
    assert not hiding, f".gitignore hides the submodule tree from the indexer: {hiding}"
    assert not (REPO_ROOT / ".kilocodeignore").exists()
    coverage = fo.submodule_coverage(REPO_ROOT)
    assert coverage["declared"] > 0
    assert coverage["declared"] == coverage["checked_out"] + len(coverage["empty"])


# --------------------------------------------------------------------------- #
# the portal
# --------------------------------------------------------------------------- #
def test_every_pinned_dashboard_id_resolves_in_a_committed_file():
    blob = ((CONFIG / "kibana" / "dashboards.ndjson").read_text()
            + (CONFIG / "grafana" / "dashboards" / "fleet-logs.json").read_text())
    for plane, ref in CONTRACT["portal"]["dashboards"].items():
        ident = ref.get("id") or ref.get("uid")
        assert ident, f"portal.{plane} pins no id"
        assert f'"{ident}"' in blob, \
            f"portal.{plane} embeds '{ident}', which no committed saved object defines"


def test_frame_src_covers_every_plane_the_portal_embeds():
    frame_src = CONTRACT["portal"]["frame_src"]
    for url in (CONTRACT["logs"]["kibana"], CONTRACT["metrics"]["grafana"],
                CONTRACT["traces"]["endpoint"]):
        assert url in frame_src, f"{url} is embedded but missing from portal.frame_src — the " \
                                 "browser will refuse the frame with only a console message"


def test_grafana_datasource_uid_is_pinned_and_matches_the_dashboard():
    ds = yaml.safe_load((CONFIG / "grafana" / "provisioning" /
                         "datasources" / "elasticsearch.yml").read_text())
    uids = {d["uid"] for d in ds["datasources"]}
    assert fo.GRAFANA_DS_UID in uids, "the dashboard points at a datasource uid nothing provisions"
    assert all(d.get("editable") is False for d in ds["datasources"]), \
        "a provisioned datasource edited in the UI silently diverges from this file"

    # Regression: every panel rendered "No data" with no error anywhere.
    # `interval: Daily` tells Grafana the index is date-PATTERNED, so it builds
    # names like `logs-fleet.*-2026.09.23` — which match nothing, because these
    # are data streams: one stable alias Elasticsearch rolls over behind.
    for d in ds["datasources"]:
        if d.get("type") != "elasticsearch":
            continue
        jd = d.get("jsonData") or {}
        assert "interval" not in jd, \
            f"interval={jd['interval']!r} makes Grafana query date-suffixed names a data stream never has"
        assert jd.get("timeField") == "@timestamp", jd
        assert jd.get("index", "").startswith("logs-"), jd


# --------------------------------------------------------------------------- #
# the redaction path
# --------------------------------------------------------------------------- #
def test_the_pipeline_drops_verbatim_copies_before_it_redacts():
    """Regression: the first live document leaked a token through `event.original`.

    Logstash's http input, in ECS-compatibility mode, stores the WHOLE raw
    request body in `event.original`. A gsub on `message` does not touch it, so
    the indexed document showed a correctly masked `message` sitting next to an
    unmasked copy of the same line. Redaction looked like it was working.

    The copies therefore have to be removed BEFORE the gsub runs, in the shared
    pipeline where both inputs pass.
    """
    conf = (CONFIG / "logstash" / "pipeline" / "90-enrich-out.conf").read_text()
    # Directives, not prose: the comments explaining this ordering mention both
    # words, so matching bare "gsub" finds a sentence rather than a filter.
    code = "\n".join(l for l in conf.splitlines() if not l.lstrip().startswith("#"))
    drop_at, gsub_at = code.find("remove_field =>"), code.find("gsub =>")
    assert drop_at >= 0, "nothing removes the verbatim copies"
    assert gsub_at >= 0, "nothing redacts"
    assert drop_at < gsub_at, "the verbatim copies must be dropped before redaction runs"
    for field in ("event.original", "[event][original]", "log.original"):
        assert field in conf, f"{field} survives into the index"
    for noise in ("http", "url", "user_agent", "@version"):
        assert f'"{noise}"' in conf, f"{noise} is http-input transport metadata, not log data"


def test_every_free_text_field_is_redacted_not_just_message():
    """A stack trace in `error.message` is exactly where a token ends up."""
    conf = (CONFIG / "logstash" / "pipeline" / "90-enrich-out.conf").read_text()
    for field in ('"message"', '"[error][message]"'):
        assert field in conf, f"{field} is never passed through gsub"
    # The patterns themselves must match the contract, or the two halves of the
    # guard (shipper-side and pipeline-side) cover different things.
    for prefix in CONTRACT["logs"]["redact"]:
        stem = prefix.rstrip("_-")
        assert stem in conf, f"fleet.yml declares {prefix} but the pipeline never matches it"


# --------------------------------------------------------------------------- #
# Claude Code's native OpenTelemetry path (FF-0003): collector + Prometheus
# --------------------------------------------------------------------------- #
METRICS_OWN = {"otel-collector", "prometheus"}


def test_the_metrics_profile_is_the_collector_prometheus_and_grafana():
    assert set(METRICS) == METRICS_OWN | {"grafana"}, sorted(METRICS)


def test_the_cli_and_the_console_name_exactly_the_metrics_services():
    dash = (REPO_ROOT / "tools" / "dash").read_text()
    m = re.search(r"METRICS_SERVICES=\(([^)]*)\)", dash)
    assert m, "tools/dash no longer names the metrics services"
    assert set(m.group(1).split()) == METRICS_OWN, m.group(1)
    sys.path.insert(0, str(REPO_ROOT / "tools" / "console"))
    import core  # noqa: WPS433
    assert set(core.METRICS_SERVICES) == METRICS_OWN, core.METRICS_SERVICES
    argv, _ = core.build_argv("observe-up", {})
    assert "metrics" in argv, "the console's up command never enables the metrics profile"
    for name in METRICS_OWN:
        assert name in argv, f"{name} missing from the console's up command"


def test_the_metrics_profile_stands_alone():
    """`--profile metrics` alone was an invalid project: grafana carries that
    profile but required elasticsearch, which only `elk` defines. FF-0003's
    acceptance is that profile on its own, so the dependency is optional."""
    dep = SERVICES["grafana"]["depends_on"]["elasticsearch"]
    assert dep.get("required") is False, "grafana makes --profile metrics an invalid project"
    assert dep.get("condition") == "service_healthy", "with elk up it must still wait for a cluster"


def test_the_otel_services_follow_the_house_conventions():
    net = (CONTRACT_FLEET.get("containers") or {}).get("network", "fleet")
    for name in METRICS_OWN:
        svc = SERVICES[name]
        assert "container_name" not in svc, f"{name} sets container_name (Docker standard N1)"
        assert net in (svc.get("networks") or []), f"{name} is off the {net} network"
        for port in _ports(svc):
            assert port.startswith("127.0.0.1:"), f"{name} publishes {port} on all interfaces"
        # Shipper-side: a labelled shipper ships its own output (see qdrant test).
        assert "labels" not in svc, f"{name} is labelled — Filebeat would ship the shipper"


def test_the_collector_publishes_otlp_http_and_never_phoenix_grpc_port():
    claude = fo.claude_contract(CONTRACT)
    port = claude["endpoint"].rsplit(":", 1)[1]
    published = _host_ports(SERVICES["otel-collector"])
    assert port in published, f"contract exports to {claude['endpoint']}, compose publishes {published}"
    assert "4317" not in published, "Phoenix owns 127.0.0.1:4317 (_data/ports.yml shared.phoenix)"
    assert claude["protocol"].startswith("http/"), "the published port is OTLP/HTTP"
    http = COLLECTOR["receivers"]["otlp"]["protocols"]["http"]["endpoint"]
    assert http.endswith(":4318"), http


def test_prometheus_is_published_where_the_contract_says():
    url = CONTRACT["metrics"]["prometheus"]
    assert url.rsplit(":", 1)[1] in _host_ports(SERVICES["prometheus"]), url
    assert "prometheus" in CONTRACT["metrics"]["datasources"], "grafana would not list it"


def test_otel_image_tags_agree_with_the_contract():
    claude = CONTRACT["claude_code"]
    assert f":-{claude['collector_version']}}}" in SERVICES["otel-collector"]["image"]
    assert ENV.get("OTEL_COLLECTOR_VERSION") == claude["collector_version"]
    want = CONTRACT["metrics"]["prometheus_version"]
    assert f":-{want}}}" in SERVICES["prometheus"]["image"]
    assert ENV.get("PROMETHEUS_VERSION") == want
    for name in METRICS_OWN:
        for ref in re.findall(r"\$\{([A-Z_][A-Z0-9_]*)(?::-[^}]*)?\}", yaml.safe_dump(SERVICES[name])):
            assert ref in ENV, f"{name} reads ${ref} which .env.example never mentions"


def test_prometheus_retention_and_start_timestamps_come_from_the_contract():
    cmd = " ".join(SERVICES["prometheus"]["command"])
    ret = CONTRACT["metrics"]["retention"]
    assert f"--storage.tsdb.retention.time={ret['time']}" in cmd, cmd
    assert f"--storage.tsdb.retention.size={ret['size']}" in cmd, cmd
    # Without this a short session's spend vanishes from increase() — the
    # first sample of a per-session cumulative counter is already non-zero.
    assert "created-timestamp-zero-ingestion" in cmd
    # …and every increase()/rate() in the panels is `anchored`, which only
    # parses with this flag: unanchored, they extrapolate a short session's
    # few samples (+15%..+93% measured). The flag and the queries go together.
    assert "promql-extended-range-selectors" in cmd, cmd
    exprs = [t["expr"] for p in fo.grafana_dashboard(CONTRACT)["panels"]
             if (p.get("datasource") or {}).get("type") == "prometheus" for t in p.get("targets", [])]
    assert exprs, "no Prometheus panel to check"
    for expr in exprs:
        for m in re.finditer(r"(increase|rate)\([^\[]*\[([^\]]+)\]([^)]*)\)", expr):
            assert m.group(3).strip().startswith("anchored"), f"unanchored {m.group(1)} in: {expr}"
    prom = yaml.safe_load((CONFIG / "prometheus" / "prometheus.yml").read_text())
    assert prom["global"]["scrape_interval"] == CONTRACT["metrics"]["scrape_interval"]
    job = prom["scrape_configs"][0]
    assert job["static_configs"][0]["targets"] == ["otel-collector:8889"]
    assert COLLECTOR["exporters"]["prometheus"]["endpoint"].endswith(":8889")
    assert job["scrape_protocols"][0] == "PrometheusProto", "only protobuf carries created timestamps"


def test_events_reach_elasticsearch_only_through_the_enrich_pipeline():
    """The redaction invariant, for the third input: the collector forwards
    events to Logstash's otlp-in, which forwards to enrich — no exporter in the
    collector may write to Elasticsearch directly."""
    exporters = COLLECTOR["exporters"]
    assert not any(k.startswith("elasticsearch") for k in exporters), "bypasses redaction"
    logs = COLLECTOR["service"]["pipelines"]["logs"]["exporters"]
    assert logs == ["otlphttp/logstash"], logs
    assert exporters["otlphttp/logstash"]["encoding"] == "json", "otlp-in decodes JSON"
    port = exporters["otlphttp/logstash"]["logs_endpoint"].split(":")[2].split("/")[0]
    conf = (CONFIG / "logstash" / "pipeline" / "20-otlp-in.conf").read_text()
    assert f"port => {port}" in conf, f"collector sends to :{port}, otlp-in listens elsewhere"
    assert 'send_to => ["enrich"]' in conf, "otlp-in must hand off to enrich"
    assert '"claude"' in conf and fo.load_contract()["logs"]["datasets"]["claude"] == "fleet.claude"
    pipes = yaml.safe_load((CONFIG / "logstash" / "pipelines.yml").read_text())
    assert any(p["path.config"].endswith("20-otlp-in.conf") for p in pipes), "otlp-in is not registered"


def test_a_nodes_journal_reaches_elasticsearch_only_through_the_enrich_pipeline():
    """The redaction invariant, for the fourth input: twindash triage posts a
    node's journal and its verdicts to journal-in, on the contract's port,
    published on loopback only, and journal-in hands everything to enrich."""
    port = CONTRACT["logs"]["logstash_journal"].rsplit(":", 1)[1]
    conf = (CONFIG / "logstash" / "pipeline" / "30-journal-in.conf").read_text()
    assert f"port => {port}" in conf, f"the contract says :{port}, journal-in listens elsewhere"
    assert 'send_to => ["enrich"]' in conf, "journal-in must hand off to enrich"
    assert "elasticsearch" not in conf.split("output", 1)[1], "journal-in bypasses redaction"
    for dataset in ("journal", "triage"):
        assert f'"{dataset}"' in conf and CONTRACT["logs"]["datasets"][dataset] == f"fleet.{dataset}"
    pipes = yaml.safe_load((CONFIG / "logstash" / "pipelines.yml").read_text())
    assert any(p["path.config"].endswith("30-journal-in.conf") for p in pipes), "journal-in is not registered"
    ports = [str(x) for x in ELK["logstash"]["ports"]]
    assert any(x.startswith("127.0.0.1:") and x.endswith(f":{port}") for x in ports), \
        f"journal-in :{port} is not published on loopback: {ports}"


def assert_redacted(namespace, fields):
    conf = (CONFIG / "logstash" / "pipeline" / "90-enrich-out.conf").read_text()
    for field in fields:
        rows = [l for l in conf.splitlines() if f'"[{namespace}][{field}]"' in l]
        assert rows, f"{namespace}.{field} is never redacted"
        for prefix in CONTRACT["logs"]["redact"]:
            stem = prefix.rstrip("_-")
            assert any(stem in r or (stem.startswith("gh") and "gh[pous]_" in r) for r in rows), \
                f"{namespace}.{field} is not redacted for {prefix}"


def test_claude_free_text_attributes_are_redacted_for_every_prefix():
    assert_redacted("claude", ("tool_parameters", "tool_input", "error", "prompt", "prompt_text", "response"))


def test_journal_and_triage_text_is_redacted_for_every_prefix():
    """A token in a journal line is also in its template, and a verdict quotes
    the line. Every mapped text field counts, except the ones the node's agent
    picks from a fixed list or computes (a hash, a rule or model name)."""
    computed = {"fingerprint", "fp", "source", "rule", "category", "verdict", "verdict_model"}
    _, templates = fo.render_all(CONTRACT)
    for dataset in ("journal", "triage"):
        props = templates[fo.index_template_name(dataset, CONTRACT)]["template"]["mappings"]["properties"]
        text = {k for k, v in props[dataset]["properties"].items() if v["type"] in ("keyword", "match_only_text")}
        assert_redacted(dataset, sorted(text - computed))


def test_traces_go_to_phoenix_as_openinference_under_the_contract_project():
    res = COLLECTOR["processors"]["resource/phoenix"]["attributes"]
    project = next(a["value"] for a in res if a["key"] == "openinference.project.name")
    assert project == fo.claude_contract(CONTRACT)["phoenix_project"], project
    # The lake's transcript exporter writes another project; sharing one would
    # double-count every local session.
    import fleet_lake  # noqa: WPS433
    assert project != fleet_lake.PROJECT_LOCAL_DEFAULT
    pipe = COLLECTOR["service"]["pipelines"]["traces"]
    assert "transform/openinference" in pipe["processors"]
    assert pipe["exporters"] == ["otlphttp/phoenix"]
    stmts = " ".join(COLLECTOR["processors"]["transform/openinference"]["trace_statements"][0]["statements"])
    for kind, span in (("LLM", "claude_code.llm_request"), ("TOOL", "claude_code.tool"),
                       ("AGENT", "claude_code.interaction")):
        assert f'"{kind}") where name == "{span}"' in stmts, f"{span} is not mapped to {kind}"


def test_a_local_models_cost_never_reaches_the_api_equivalent_totals():
    """Constitution § 30.4: Claude Code prices the node's Ollama model too ($0.79 in half an hour on
    2026-11-30), and every consumer sums these signals as Anthropic spend. The collector, the one
    ingress, removes a non-`claude-` model's cost from all three signals and keeps its tokens."""
    pipes = COLLECTOR["service"]["pipelines"]
    procs = COLLECTOR["processors"]
    local = 'not IsMatch(attributes["model"], "^claude-")'
    assert "filter/local-cost" in pipes["metrics"]["processors"], "metrics keep the local model's cost"
    dropped = " ".join(procs["filter/local-cost"]["metrics"]["datapoint"])
    assert 'metric.name == "claude_code.cost.usage"' in dropped and local in dropped
    assert "token" not in dropped, "the local model's tokens are its real work: keep them"
    assert "transform/local-cost" in pipes["logs"]["processors"], "events keep the local model's cost"
    logs = " ".join(procs["transform/local-cost"]["log_statements"][0]["statements"])
    for field in ('attributes["cost_usd"], 0.0', 'attributes["cost_usd_micros"], 0', 'attributes["cost_source"], "local"'):
        assert field in logs, f"{field} is not set for a local model's events"
    assert "transform/local-cost" in pipes["traces"]["processors"], "spans keep the local model's cost"
    spans = " ".join(procs["transform/local-cost"]["trace_statements"][0]["statements"])
    assert f'set(attributes["cost_usd"], 0.0) where attributes["cost_usd"] != nil and attributes["model"] != nil and {local}' in spans
    mapping = " ".join(procs["transform/openinference"]["trace_statements"][0]["statements"])
    assert f'set(attributes["llm.provider"], "local") where name == "claude_code.llm_request" and attributes["model"] != nil and {local}' in mapping
    for name in ("metrics", "logs", "traces"):
        order = pipes[name]["processors"]
        assert order[0] == "memory_limiter" and order[-1] == "batch", order


def test_the_grafana_prometheus_panels_use_the_pinned_datasource():
    ds = yaml.safe_load((CONFIG / "grafana" / "provisioning" / "datasources" / "prometheus.yml").read_text())
    uid = ds["datasources"][0]["uid"]
    assert uid == fo.GRAFANA_PROM_UID
    panels = [p for p in fo.grafana_dashboard(CONTRACT)["panels"]
              if (p.get("datasource") or {}).get("type") == "prometheus"]
    assert panels, "the contract lists prometheus but the dashboard has no panel for it"
    for p in panels:
        assert p["datasource"]["uid"] == uid, p["title"]


def test_the_client_env_is_what_the_contract_says_and_only_ours():
    env = fo.claude_env(CONTRACT)
    claude = fo.claude_contract(CONTRACT)
    assert set(env) <= set(fo.CLAUDE_ENV_KEYS)
    assert env["CLAUDE_CODE_ENABLE_TELEMETRY"] == "1"
    assert env["OTEL_EXPORTER_OTLP_ENDPOINT"] == claude["endpoint"]
    assert env["OTEL_EXPORTER_OTLP_PROTOCOL"] == claude["protocol"]
    assert env["OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE"] == claude["temporality"]
    assert env["OTEL_LOG_USER_PROMPTS"] == ("1" if claude["content"]["user_prompts"] else "0")
    assert env["OTEL_LOG_TOOL_DETAILS"] == ("1" if claude["content"]["tool_details"] else "0")
    assert ("OTEL_TRACES_EXPORTER" in env) == bool(claude["signals"]["traces"] and claude["traces_beta"])
    assert "OTEL_LOG_RAW_API_BODIES" not in env or claude["content"]["raw_api_bodies"]


def test_enable_then_disable_restores_the_settings_exactly():
    before = {"model": "opus", "env": {"MY_VAR": "x", "OTEL_LOG_TOOL_DETAILS": "0"},
              "permissions": {"allow": ["Bash(ls:*)"]}}
    on = fo.merge_claude_env(before, fo.claude_env(CONTRACT))
    assert on["model"] == "opus" and on["permissions"] == before["permissions"]
    assert on["env"]["MY_VAR"] == "x", "enable dropped a variable it does not own"
    off = fo.merge_claude_env(on, None)
    assert off == {"model": "opus", "env": {"MY_VAR": "x"}, "permissions": before["permissions"]}
    assert "env" not in fo.merge_claude_env({"env": {"OTEL_LOGS_EXPORTER": "otlp"}}, None)


# --------------------------------------------------------------------------- #
# the vendored payload
# --------------------------------------------------------------------------- #
def test_the_shipper_config_is_label_gated_and_points_at_logstash():
    fb = yaml.safe_load((CONFIG / "filebeat" / "filebeat.yml").read_text())
    tmpl = fb["filebeat.autodiscover"]["providers"][0]["templates"][0]
    fields = tmpl["condition"]["has_fields"]
    assert any("com.bamr87.fleet.project" in f for f in fields), \
        "filebeat must opt in by label (UPS-OPS-17), not by name or path"
    # Logstash, not Elasticsearch: the redaction filter is in the enrich pipeline.
    assert "output.logstash" in fb, "shipping straight to ES bypasses redaction"
    assert "output.elasticsearch" not in fb


def test_the_shipper_uses_an_input_filebeat_still_starts():
    """Filebeat 9 disabled the `log` input and its `container` preset. With one
    in the template every labelled container failed the autodiscover config
    check ("Container input is deprecated. Use Filestream input") and the log
    plane held no container logs from 2026-10-17 until this was noticed."""
    fb = yaml.safe_load((CONFIG / "filebeat" / "filebeat.yml").read_text())
    inputs = [cfg for prov in fb["filebeat.autodiscover"]["providers"]
              for tmpl in prov["templates"] for cfg in tmpl["config"]]
    assert inputs, "the template configures no input"
    for cfg in inputs:
        assert cfg["type"] == "filestream", f"{cfg['type']!r} is not started by the pinned Filebeat"
        # one input per container, or filestream refuses the duplicate id
        assert "${data.docker.container.id}" in cfg["id"], cfg["id"]
        parsers = [next(iter(p)) for p in cfg["parsers"]]
        assert parsers[0] == "container", "docker's json-file wrapper must be unwrapped first"
        nd = next(p["ndjson"] for p in cfg["parsers"] if "ndjson" in p)
        # what json.keys_under_root / add_error_key / message_key meant on the old input
        assert nd == {"target": "", "add_error_key": True, "message_key": "msg", "ignore_decoding_error": True}, nd
        assert not [k for k in cfg if k.startswith("json.")], "json.* options belong to the old input"
    major = int(str(CONTRACT_FLEET["observability"]["logs"]["stack_version"]).split(".")[0])
    assert major >= 9, "this shape is for Filebeat 9; an older pin needs the container input back"
    assert (CONFIG / "filebeat" / "filebeat.yml").read_bytes() == \
        (REPO_ROOT / "templates" / "elk" / "filebeat.fleet.yml").read_bytes(), "the vendored copy differs"


def test_phoenix_states_its_authentication_instead_of_inheriting_it():
    """Phoenix 21 turns authentication on when PHOENIX_ENABLE_AUTH is unset and
    the server binds beyond loopback (the image binds `::`). Neither exporter
    sends a key, so an unset variable means every trace is answered 401."""
    env = SERVICES["phoenix"]["environment"]
    auth = [e for e in env if str(e).startswith("PHOENIX_ENABLE_AUTH=")]
    assert auth == ["PHOENIX_ENABLE_AUTH=${PHOENIX_ENABLE_AUTH:-false}"], auth
    # stating it off is only sound while the plane stays on loopback
    for port in SERVICES["phoenix"]["ports"]:
        assert str(port).startswith("127.0.0.1:"), f"phoenix publishes {port} beyond loopback with auth off"
    exporter = COLLECTOR["exporters"]["otlphttp/phoenix"]
    assert "headers" not in exporter, "the collector sends a key now: revisit PHOENIX_ENABLE_AUTH's default"


# --------------------------------------------------------------------------- #
# A node's metrics on the one Prometheus (bamr87/bamr87#1200): scrape.d, the
# node overlay, the node block in _data/ports.yml and the fleet-node dashboard
# --------------------------------------------------------------------------- #
import fleet_observe_node as fon  # noqa: E402

PORTS_REGISTRY = yaml.safe_load((REPO_ROOT / "_data" / "ports.yml").read_text())
NODE_OVERLAY = REPO_ROOT / "compose" / "x870e.yml"
SCRAPE_D = "/etc/prometheus/scrape.d"


def _node_scrape_files() -> dict[str, dict]:
    node = fon.node_contract(CONTRACT)
    root = REPO_ROOT / node["scrape_dir"]
    files = {str(f.relative_to(REPO_ROOT)): yaml.safe_load(f.read_text()) for f in sorted(root.glob("*/*.yml"))}
    assert files, f"no node scrape file under {node['scrape_dir']}"
    return files


def _volume_target(spec: str) -> tuple[str, str]:
    src, target = str(spec).split(":")[:2]
    return src, target


def test_prometheus_reads_a_nodes_jobs_from_scrape_d_and_the_hub_slot_is_empty():
    prom = yaml.safe_load((CONFIG / "prometheus" / "prometheus.yml").read_text())
    assert prom.get("scrape_config_files") == [f"{SCRAPE_D}/*.yml"], prom.get("scrape_config_files")
    mounts = {_volume_target(v)[1]: _volume_target(v)[0] for v in SERVICES["prometheus"]["volumes"]}
    assert mounts.get(SCRAPE_D) == "./tools/observability/prometheus/scrape.d", mounts
    assert str(SERVICES["prometheus"]["volumes"]).count(SCRAPE_D) == 1, "two base mounts at one target"
    hub_slot = CONFIG / "prometheus" / "scrape.d"
    assert not list(hub_slot.glob("*.yml")), "the hub's scrape.d holds a job: a node's belongs under nodes/<node>/"
    assert (hub_slot / "README.md").exists(), "the empty slot says what it is for"


def test_every_node_scrape_target_is_a_registered_node_port_and_vice_versa():
    """A scrape job reads a port; the port has an owner row in `nodes:` that names the
    job; and every row that claims a job has one. Either half alone lets a listener
    nobody can name feed a dashboard, or a registered exporter go unscraped."""
    nodes = PORTS_REGISTRY.get("nodes") or {}
    for rel, doc in _node_scrape_files().items():
        node = rel.split("/")[-2]
        rows = (nodes.get(node) or {}).get("services") or {}
        assert rows, f"{rel}: _data/ports.yml has no nodes.{node} block"
        jobs = {}
        for job in doc.get("scrape_configs") or []:
            for sc in job.get("static_configs") or []:
                for target in sc.get("targets") or []:
                    host, port = target.rsplit(":", 1)
                    jobs[job["job_name"]] = (host, int(port))
                assert (sc.get("labels") or {}).get("node") == node, f"{rel}: {job['job_name']} is not labelled node={node}"
        assert jobs, f"{rel}: no scrape job"
        by_job = {svc["scrape"]: (name, svc) for name, svc in rows.items() if svc.get("scrape")}
        assert set(by_job) == set(jobs), (f"{rel}: jobs {sorted(jobs)} vs registered scrape rows "
                                          f"{sorted(by_job)} in _data/ports.yml nodes.{node}")
        for job, (host, port) in jobs.items():
            name, svc = by_job[job]
            assert svc["port"] == port, f"{rel}: job {job} scrapes :{port}, nodes.{node}/{name} says {svc['port']}"
            if svc["bind"] == "fleet":
                assert host not in ("127.0.0.1", "localhost", "host.containers.internal"), \
                    f"{rel}: {job} is a fleet-network service but is scraped at {host}"
            else:
                assert host == "host.containers.internal", \
                    f"{rel}: {job} is a host process; a container reaches it only as host.containers.internal"
        assert fon.node_contract(CONTRACT)["job"] in jobs, f"{rel}: no node-exporter job named {fon.node_contract(CONTRACT)['job']!r}"


def test_the_node_overlay_adds_the_exporter_and_swaps_the_scrape_mount_only():
    """compose/x870e.yml is layered over the base file on the node. It may only
    change where Prometheus reads its node jobs and add the node-exporter; it
    publishes nothing beyond loopback and alters no base service's identity."""
    ov = yaml.safe_load(NODE_OVERLAY.read_text())
    services = ov["services"]
    prom = services["prometheus"]
    assert set(prom) == {"volumes"}, f"the overlay changes more of prometheus than its mounts: {sorted(prom)}"
    mounts = {_volume_target(v)[1]: _volume_target(v)[0] for v in prom["volumes"]}
    node_dir = f"./{fon.node_contract(CONTRACT)['scrape_dir']}/x870e"
    assert mounts == {SCRAPE_D: node_dir}, mounts
    assert (REPO_ROOT / node_dir).is_dir(), node_dir
    ne = services["node-exporter"]
    assert ne["profiles"] == ["metrics"], "node-exporter rides the metrics profile with Prometheus"
    assert "ports" not in ne, "node-exporter publishes nothing on the host (it is scraped on the fleet network)"
    net = (CONTRACT_FLEET.get("containers") or {}).get("network", "fleet")
    assert ne["networks"] == [net], ne.get("networks")
    cmd = " ".join(ne["command"])
    assert "--collector.drm" in cmd, "the GPU comes from the drm collector; without the flag there are no node_drm_* series"
    assert "--path.rootfs=/host" in cmd and any(str(v).startswith("/:/host:ro") for v in ne["volumes"]), ne["volumes"]
    assert ne.get("pid") == "host"
    assert "container_name" not in ne, "Docker standard N1"
    for extra in set(services) - {"prometheus", "node-exporter"}:
        raise AssertionError(f"the overlay also touches {extra}: say why here, or keep it to the two")
    # The gpu the contract names is the one the scrape file and the dashboard are written for.
    assert fon.node_contract(CONTRACT)["gpu"]["driver"] == "amdgpu"


def test_the_node_dashboard_is_rendered_from_the_contract_and_pinned():
    path = CONFIG / "grafana" / "dashboards" / "fleet-node.json"
    want = json.dumps(fon.node_dashboard(CONTRACT), indent=2, sort_keys=True) + "\n"
    assert path.read_text() == want, "run `tools/dash observe verify --write`"
    dash = fon.node_dashboard(CONTRACT)
    node = fon.node_contract(CONTRACT)
    assert dash["uid"] == node["dashboard"]["uid"] == "fleet-node"
    assert dash["uid"] != fo.grafana_dashboard(CONTRACT)["uid"], "two dashboards, one uid: Grafana keeps one"
    panels = [p for p in dash["panels"] if p["type"] != "row"]
    assert panels
    exprs = []
    for p in panels:
        assert p["datasource"]["uid"] == fo.GRAFANA_PROM_UID, p["title"]
        for t in p["targets"]:
            assert t["datasource"]["uid"] == fo.GRAFANA_PROM_UID, p["title"]
            exprs.append(t["expr"])
    joined = " ".join(exprs)
    for series in ("node_drm_memory_vram_used_bytes", "node_drm_gpu_busy_percent", "node_hwmon_temp_celsius",
                   "node_filesystem_avail_bytes", "up{"):
        assert series in joined, f"the node dashboard has no panel over {series}"
    assert f'job="{node["job"]}"' in joined, "the panels name the node-exporter job the scrape file declares"
    assert f'chip_name="{node["gpu"]["driver"]}"' in joined, "GPU sensors are joined to the GPU's chip"
    assert "$__range" not in joined and "increase(" not in joined, \
        "a node's series are continuous: no range-total panel here, those belong to fleet-logs"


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
    print("OK — log plane contract tests" if not failures else f"FAIL — {failures} contract test(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
