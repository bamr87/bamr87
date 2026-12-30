#!/usr/bin/env bash
# ============================================================================
# File:          tools/fleet-dev.sh
# Description:   THE fleet launcher — starts the hub's core and any submodule
#                (or all of them) as containers; `tools/dash up` and
#                `tools/dash dev` both run this.
# Author:        bamr87
# Created:       2026-09-20
# Last Modified: 2026-12-29
# Version:       2.1.0
# Usage:
#   tools/fleet-dev.sh up [hub] [project...]     start (default: hub, the core)
#   tools/fleet-dev.sh up --group G [project...] a collection from _data/fleet.yml containers.groups, without the core (`dash up --group G` adds it)
#   tools/fleet-dev.sh up --all [--force]        ...the core and every checked-out project (capped)
#   tools/fleet-dev.sh up <project> --debug      ...with the repo's debugpy layer
#   tools/fleet-dev.sh up <project> --profile P  ...plus a compose profile (zer0-cms: imagegen)
#   tools/fleet-dev.sh up <project> --wait S     ...wait up to S seconds for it to answer (default 300)
#   tools/fleet-dev.sh up <project> --no-wait    ...return once the containers are created
#   tools/fleet-dev.sh up hub -- devenv          the workspace container alone, without the core's stores and console
#   tools/dash dev <up|down|ps|logs|...> --node N   the same command in node N's checkout over SSH (read by tools/dash, not here)
#   tools/fleet-dev.sh down [hub] [project...|--group G|--all] [-- -v]
#                                                stop (the core last); `-- -v` drops volumes too
#   tools/fleet-dev.sh build <project> [svc...]  build images
#   tools/fleet-dev.sh ps [project...|--group G] what is running, with URLs
#   tools/fleet-dev.sh groups                    the collections and their projects
#   tools/fleet-dev.sh logs <project> [svc]      follow logs (--once: the last 200 lines, then exit)
#   tools/fleet-dev.sh exec <project> <svc> ...  run a command in a service
#   tools/fleet-dev.sh config <project>          resolved compose for one project
#   tools/fleet-dev.sh db-upgrade <project> [--service S] [--yes]
#                                                upgrade a Postgres MAJOR without losing data
#   tools/fleet-dev.sh smoke {record|check|show} [--project P]
#                                                exercise every container; record/assert the baseline
#   tools/fleet-dev.sh ports [project]           the allocation table
#   tools/fleet-dev.sh list                      projects and how they are hosted
# ============================================================================
#
# WHY A DRIVER AND NOT ONE COMPOSE FILE
#
# Compose `include:` merges everything into a single project namespace, and
# across 16 independent repos the service names collide hard: `jekyll` is
# claimed by 5 projects, `redis` by 4, `worker`/`frontend`/`web` by 3 each.
# One file would silently fuse law-ai's frontend with ai-seed's.
#
# So each submodule runs as its OWN compose project (`-p <name>`). The hub's
# core (docker-compose.yml, compose project `fleet`, `hub` here) runs on its own
# `fleet` network. Projects reach the few services they share through a second,
# narrow network, `fleet-net`: only the core's Phoenix, Postgres and Redis are
# attached to it, under the names projects use (`phoenix`, `fleet-db`,
# `fleet-redis`), and only the project services that need one join it. A
# service joins every network it is on under its service name, so one broad
# network had `redis` resolve to three containers and fredgar-ai's web reach
# djangoerp's Postgres (tools/fleet-compose.py says how membership is earned).
#
# The hub owns WHERE things are published (compose/overrides/*.yml, generated
# from _data/ports.yml); each submodule stays authoritative for WHAT it builds
# and is never modified. See docs/CONTAINERS.md and docs/FLEET-COMPOSE.md.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Resolve a python that actually has PyYAML. `python3` on a stock macOS with
# Homebrew is frequently a bare interpreter while /usr/bin/python3 carries it,
# so probing beats assuming — this script is the fleet's front door and must
# not die on a fresh checkout. Same candidates, same order, as tools/dash:
# $PYTHON, python3, /usr/bin/python3 (FLEET_SYSTEM_PYTHON overrides it),
# python, then the hub's venvs .venv-dashgen and .venv-console.
resolve_py() {
  local cand
  for cand in "${PYTHON:-}" python3 "${FLEET_SYSTEM_PYTHON:-/usr/bin/python3}" python \
      "$ROOT/.venv-dashgen/bin/python" "$ROOT/.venv-console/bin/python"; do
    [[ -n "$cand" ]] || continue
    command -v "$cand" >/dev/null 2>&1 || continue
    "$cand" -c 'import yaml' >/dev/null 2>&1 && { echo "$cand"; return 0; }
  done
  return 1
}
if ! PY="$(resolve_py)"; then
  printf '\033[31mfleet-dev: no python with PyYAML found.\033[0m\n' >&2
  printf '  fix: python3 -m pip install -r .github/scripts/dash-gen/requirements.txt    (or set PYTHON=, or run inside devenv)\n' >&2
  exit 2
fi

ENV_FILE="$ROOT/compose/fleet.env"
NETWORK="fleet-net"
DEBUG=0
EXTRA=()
PROFILES=()
ALL=0
FORCE=0
# Seconds `up` waits for a project's allocated services to answer; 0 = don't.
WAIT="${FLEET_UP_WAIT:-300}"

c_ok()   { printf '\033[32m%s\033[0m\n' "$*"; }
c_warn() { printf '\033[33m%s\033[0m\n' "$*"; }
c_err()  { printf '\033[31m%s\033[0m\n' "$*" >&2; }
c_dim()  { printf '\033[2m%s\033[0m\n' "$*"; }

die() { c_err "fleet-dev: $*"; exit 1; }

# --- registry access -------------------------------------------------------
# One python call per query rather than a yaml parser in bash. `host` tells us
# whether a project has a compose project of its own or runs inside devenv.
reg_query() {
  "$PY" - "$@" <<'PY'
import sys, os, yaml
root = os.environ["FLEET_ROOT"]
reg = yaml.safe_load(open(os.path.join(root, "_data/ports.yml"))) or {}
projects = reg.get("projects") or {}
what = sys.argv[1]

def containers():
    fleet = yaml.safe_load(open(os.path.join(root, "_data/fleet.yml"))) or {}
    return fleet.get("containers") or {}

if what == "compose-projects":
    for name, spec in projects.items():
        if (spec or {}).get("host") == "compose":
            print(name)
elif what == "compose-path":
    print((projects.get(sys.argv[2]) or {}).get("compose", ""))
elif what == "host":
    print((projects.get(sys.argv[2]) or {}).get("host", ""))
elif what == "profiles":
    # The compose profiles `up` activates for this project (see compose_args).
    for prof in (projects.get(sys.argv[2]) or {}).get("profiles") or []:
        print(prof)
elif what in ("group", "groups"):
    # Collections are _data/fleet.yml `containers.groups`, the same list
    # `tools/dash up --group` reads, so a group is defined once for both.
    groups = containers().get("groups") or {}
    if what == "groups":
        for name, members in groups.items():
            print(f"{name}\t{' '.join(members or [])}")
    elif sys.argv[2] in groups:
        for member in groups[sys.argv[2]] or []:
            print(member)
    else:
        print(f"fleet-dev: no such group '{sys.argv[2]}' (have: {', '.join(sorted(groups)) or 'none'})", file=sys.stderr)
        sys.exit(1)
elif what == "cap":
    print(int(containers().get("max_projects") or 8))
elif what == "list":
    for name, spec in projects.items():
        spec = spec or {}
        svcs = list((spec.get("services") or {}).keys())
        print(f"{name}\t{spec.get('host','?')}\t{','.join(svcs) or '-'}")
elif what == "urls":
    name = "bamr87" if sys.argv[2] == "hub" else sys.argv[2]
    spec = projects.get(name) or {}
    # An excluded service is never started, so printing a URL for it would
    # advertise a port nothing is listening on.
    skip = set(spec.get("exclude") or {})
    for sname, alloc in (spec.get("services") or {}).items():
        if sname in skip or (alloc or {}).get("served_by"):
            continue
        band = (alloc or {}).get("band", "")
        if band in ("jekyll", "frontend", "api", "docs", "hub"):
            print(f"{sname}\thttp://127.0.0.1:{alloc['port']}")
    for sname, alloc in (spec.get("debug") or {}).items():
        print(f"{sname} (debugpy)\t127.0.0.1:{alloc['port']}")
PY
}
export FLEET_ROOT="$ROOT"

is_project() { reg_query compose-projects | grep -qx "$1"; }

# --- preconditions ---------------------------------------------------------
ensure_env() {
  if [[ ! -f "$ENV_FILE" ]]; then
    c_dim "  compose/fleet.env missing — generating from _data/ports.yml"
    "$PY" "$ROOT/tools/fleet-compose.py" env >/dev/null
  fi
}

# `fleet-net` is external so it outlives any one compose project and a
# submodule started from its own directory can still reach the shared
# services. It is created with an upstream DNS server where the engine needs
# one (rootless Podman behind a loopback resolver; tools/fleet_networks.py says
# why).
ensure_network() {
  if ! docker network inspect "$NETWORK" >/dev/null 2>&1; then
    c_dim "  creating network $NETWORK"
  fi
  "$PY" "$ROOT/tools/fleet_networks.py" ensure "$NETWORK" </dev/null 2>&1 | sed 's/^/  /' >&2 \
    || c_warn "  could not make sure $NETWORK exists; compose names it if a project needs it"
}

# A project's OWN networks (`<project>_default` and any it declares), created
# before compose does so they get the same upstream DNS. Without it, a container
# on rootless Podman resolves its sibling services and nothing else: it-journey's
# Jekyll could not reach rubygems.org. A no-op on Docker.
prepare_networks() {
  local p="$1"
  compose_args_or_die "$p"
  "$PY" "$ROOT/tools/fleet_networks.py" prepare -- "${ARGS[@]}" </dev/null 2>&1 | sed 's/^/  /' \
    || c_warn "  $p: could not check its networks; compose will create them"
}

# Hold until the project's allocated services answer (tools/fleet_smoke.py wait),
# for at most $2 seconds. Only the services this start selected: a stopped
# container of a service behind a profile nobody activated (mkdocs after an
# earlier `--profile docs`) is not this start failing, and neither is one left out
# of `up law-ai -- backend`. Compose's own `config --services` ignores names, so
# fleet_smoke.py works that set out from the config with every profile on.
wait_ready() {
  local p="$1" timeout="$2" label="$1" svcs model=""
  [[ "$p" == "hub" ]] && label="${COMPOSE_PROJECT_NAME:-fleet}"
  svcs="$(dc "$p" config --services </dev/null 2>/dev/null | tr '\n' ',')" || svcs=""
  if [[ -n "$svcs" && ${#EXTRA[@]} -gt 0 ]]; then
    model="$(dc "$p" --profile '*' config --format json </dev/null 2>/dev/null)" || model=""
  fi
  "$PY" "$ROOT/tools/fleet_smoke.py" wait --project "$p" --label "$label" --timeout "$timeout" \
    ${svcs:+--services "$svcs"} ${model:+"--up-args=${EXTRA[*]}"} <<<"$model"
}

# The shared plane: the core's services that projects use, attached to
# `fleet-net` under the names projects use. Phoenix is shared by default
# (law-ai and bashos export to `phoenix:6006`, and their own copy is profiled
# out by their override); Postgres and Redis are there for a project that opts
# in by pointing its connection at `fleet-db` / `fleet-redis`. Recreating one
# of these containers drops its attachment; the next `up` restores it. The
# service name itself (`db`, `redis`) is never an alias here, so a project's
# own `db` keeps meaning its own.
SHARED_ATTACH=("phoenix:phoenix fleet-phoenix" "db:fleet-db" "redis:fleet-redis")
ensure_shared() {
  local core="${COMPOSE_PROJECT_NAME:-fleet}" entry svc aliases cid a args
  for entry in "${SHARED_ATTACH[@]}"; do
    svc="${entry%%:*}"; aliases="${entry#*:}"
    cid="$(docker ps -q --filter "label=com.docker.compose.project=${core}" \
            --filter "label=com.docker.compose.service=${svc}" 2>/dev/null | head -1)"
    [[ -n "$cid" ]] || continue
    if docker inspect -f '{{range $k, $_ := .NetworkSettings.Networks}}{{$k}} {{end}}' "$cid" \
        | tr ' ' '\n' | grep -qx "$NETWORK"; then
      continue
    fi
    args=()
    for a in $aliases; do args+=(--alias "$a"); done
    if docker network connect "${args[@]}" "$NETWORK" "$cid" 2>/dev/null; then
      c_dim "  shared $svc attached to $NETWORK as $aliases"
    else
      c_warn "  could not attach the core's $svc to $NETWORK: projects that use it cannot reach it"
    fi
  done
}

ensure_submodule() {
  local path="$1" name="$2"
  [[ -f "$ROOT/$path" ]] || die "projects/$name is not checked out (run: git submodule update --init projects/$name)"
}

# Can `up` start this name? The core always; a project when it is a compose
# project in _data/ports.yml and checked out.
startable() {
  local p="$1" path
  [[ "$p" == "hub" ]] && return 0
  if ! is_project "$p"; then
    c_warn "  $p: not a compose-hosted project in _data/ports.yml (tools/dash dev list) — skipped"
    return 1
  fi
  path="$(reg_query compose-path "$p")"
  if [[ ! -f "$ROOT/$path" ]]; then
    c_warn "  $p: not checked out (git submodule update --init projects/$p) — skipped"
    return 1
  fi
}

# --- compose argv for one project -----------------------------------------
# `hub` is the core: the root docker-compose.yml under its pinned project name,
# with the root .env (no --env-file, which would replace it: the Podman keys in
# it keep devenv and console from crash-looping) and FLEET_PROFILES plus any
# --profile. Everything else is the submodule's own file plus the hub's
# generated override. `-f base -f override` resolves relative paths against the
# FIRST file's directory, so the submodule's build contexts stay correct while
# the hub owns the port mapping.
compose_args() {
  local name="$1"
  local prof
  if [[ "$name" == "hub" ]]; then
    printf '%s\n' --project-directory "$ROOT"
    for prof in ${FLEET_PROFILES:-}; do printf '%s\n' --profile "$prof"; done
    for prof in ${PROFILES[@]+"${PROFILES[@]}"}; do printf '%s\n' --profile "$prof"; done
    return
  fi
  local path; path="$(reg_query compose-path "$name")"
  [[ -n "$path" ]] || die "unknown project '$name' (try: tools/fleet-dev.sh list)"
  ensure_submodule "$path" "$name"
  printf '%s\n' -p "$name" --env-file "$ENV_FILE" -f "$ROOT/$path"

  # Profiles are a global compose flag, so they belong here and not after the
  # subcommand: `up`, `ps`, `logs` and `down` then all see the same services.
  # The registry's `profiles:` are the ones a project needs to start at all
  # (every zer0-cms service is behind one, and a bare `up` there selected
  # nothing: "no service selected"); `--profile X` on the command line adds one.
  while IFS= read -r prof; do
    [[ -n "$prof" ]] && printf '%s\n' --profile "$prof"
  done < <(reg_query profiles "$name")
  for prof in ${PROFILES[@]+"${PROFILES[@]}"}; do printf '%s\n' --profile "$prof"; done

  # --debug layers the repo's OWN docker-compose.debug.yml — the file that
  # actually starts debugpy and bind-mounts the source. Without it an attach
  # config connects to nothing, because the normal command has no debugger in
  # it. djangoerp is the exception: its main compose is already debug-capable
  # behind DEBUGPY_ENABLE, so it ships no debug file and needs none.
  if [[ "$DEBUG" == "1" ]]; then
    local dbg="${path%/docker-compose.yml}/docker-compose.debug.yml"
    if [[ -f "$ROOT/$dbg" ]]; then
      printf '%s\n' -f "$ROOT/$dbg"
    else
      c_dim "  ($name ships no docker-compose.debug.yml — using the main stack)" >&2
    fi
  fi

  # The hub override goes LAST so its port allocation wins over both.
  [[ -f "$ROOT/compose/overrides/$name.yml" ]] && \
    printf '%s\n' -f "$ROOT/compose/overrides/$name.yml"
  return 0
}

# `compose_args` is always consumed through a subshell (process substitution or
# $(...)), where `die` can only kill the SUBSHELL — the caller carries on. With an
# empty array that became a bare `docker compose up -d`, which on bash >= 4.4
# (i.e. CI and Linux) silently targets whatever compose file is in the CWD: the
# HUB stack. So every consumer verifies it got arguments.
compose_args_or_die() {
  local name="$1" a
  ARGS=()
  while IFS= read -r a; do ARGS+=("$a"); done < <(compose_args "$name")
  [[ ${#ARGS[@]} -gt 0 ]] || die "could not resolve compose arguments for '$name'"
}

dc() {
  local name="$1"; shift
  compose_args_or_die "$name"
  docker compose "${ARGS[@]}" "$@"
}

# What a command acts on, one name per line, each once: the core first wherever
# `hub` was typed (a refused core must stop the run before a project starts), then
# --all (every checked-out compose project) or the names given, which --group's
# members already joined (see main). No name at all means the core.
targets() {
  local seen=" " p path
  emit() { [[ "$seen" == *" $1 "* ]] && return 0; seen+="$1 "; echo "$1"; }
  if [[ "$ALL" == "1" ]]; then
    emit hub
    while IFS= read -r p; do
      path="$(reg_query compose-path "$p")"
      [[ -f "$ROOT/$path" ]] && emit "$p"
    done < <(reg_query compose-projects)
  fi
  for p in "$@"; do [[ "$p" == "hub" ]] && emit hub; done
  for p in "$@"; do emit "$p"; done
  [[ "$ALL" == "1" || $# -gt 0 ]] || emit hub
}

# --all starts everything checked out, up to containers.max_projects: this bench
# OOM-killed Elasticsearch at a 1 GB heap with five extra containers, and
# law-ai alone pulls neo4j, ollama, vllm and Phoenix.
check_cap() {
  [[ "$ALL" == "1" && "$FORCE" != "1" ]] || return 0
  local cap n
  cap="$(reg_query cap)"
  n="$(targets | grep -vcx hub || true)"
  if (( n > cap )); then
    die "refusing --all: $n projects exceeds containers.max_projects ($cap). Name the ones you want, use --group, or pass --force."
  fi
}

print_urls() {
  local name="$1" any=0
  while IFS=$'\t' read -r svc url; do
    [[ -z "$svc" ]] && continue
    [[ $any -eq 0 ]] && any=1
    printf '      %-22s %s\n' "$svc" "$url"
  done < <(reg_query urls "$name")
}

# --- commands --------------------------------------------------------------
# Warn BEFORE `up` when a Postgres volume is behind its image. Otherwise the
# database restarts in a loop with "database files are incompatible with server",
# which reads as a broken stack rather than a one-command migration. For the
# core this REFUSES instead (returns 1): a recreate there replaces the database
# every project uses with one that restarts in a loop.
pg_preflight() {
  local p="$1" a out rc=0 args=()
  while IFS= read -r a; do args+=("$a"); done < <(compose_args "$p" 2>/dev/null)
  # A preflight is advisory: an unresolvable project is the caller's problem to
  # report, not this function's.
  [[ ${#args[@]} -gt 0 ]] || return 0
  out="$("$ROOT/tools/pg-major-upgrade.sh" --check -- "${args[@]}" 2>/dev/null)" || rc=$?
  [[ $rc -eq 3 ]] || return 0
  local tag svc old new how
  while IFS=$'\t' read -r tag svc old new how; do
    [[ "$tag" == "MISMATCH" ]] || continue
    if [[ "$p" == "hub" ]]; then
      c_err "  ✗ fleet/$svc: its volume holds PostgreSQL $old but the image is $new — it would restart in a loop."
      c_err "    fix: tools/pg-major-upgrade.sh --service $svc --yes -- --project-directory .    (backs up first; a dry run without --yes)"
      continue
    fi
    c_warn "  ⚠ $p/$svc: its volume holds PostgreSQL $old but the image is $new — it will refuse to start."
    if [[ "$how" == "auto" ]]; then
      c_warn "    fix: tools/dash dev db-upgrade $p --service $svc --yes    (backs up first; a dry run without --yes)"
    else
      c_warn "    TimescaleDB: dump/restore by hand (docs/DOCKER.md), or drop the volume if the data is disposable."
    fi
  done <<<"$out"
  [[ "$p" != "hub" ]]
}

# One database and role per project that declares `database: true` in
# _data/projects.yml, re-applied on every start: Postgres runs its init
# directory only on an EMPTY volume, so a volume that predates a project would
# never get one. Every statement in the script is guarded.
provision_databases() {
  local initsh="$ROOT/tools/fleet/db-init/10-fleet-databases.sh" _
  [[ -f "$initsh" ]] || return 0
  for _ in $(seq 1 30); do
    # </dev/null: `compose exec` forwards stdin even with -T.
    dc hub exec -T db pg_isready -q </dev/null >/dev/null 2>&1 && break
    sleep 2
  done
  dc hub exec -T db bash -s < "$initsh" 2>&1 | sed 's/^/  /' \
    || c_warn "  databases not provisioned (db not ready); the next \`tools/dash up\` does it"
}

# A core port that a native process or the link already holds (on the edge: the
# console on 4001, x870e's 5432 and 6379) fails compose half-way, after it has
# recreated the containers. Say so before anything is touched.
hub_ports_free() {
  local a svcs=() cfg
  for a in ${EXTRA[@]+"${EXTRA[@]}"}; do [[ "$a" == -* ]] || svcs+=("$a"); done
  cfg="$(dc hub config --format json ${svcs[@]+"${svcs[@]}"} </dev/null 2>/dev/null)" || return 0
  [[ -n "$cfg" ]] || return 0
  printf '%s' "$cfg" | RUNNING="$(dc hub ps --services --status running </dev/null 2>/dev/null)" "$PY" -c '
import json, os, socket, sys
try:
    services = json.load(sys.stdin).get("services") or {}
except ValueError:
    sys.exit(0)
taken = []
for name, svc in sorted(services.items()):
    if name in os.environ["RUNNING"].split():
        continue
    for p in svc.get("ports") or []:
        port = str(p.get("published") or "")
        with socket.socket() as s:
            s.settimeout(0.3)
            if port.isdigit() and s.connect_ex(("127.0.0.1", int(port))) == 0:
                taken.append(f"{name} :{port}")
if taken:
    print("  not starting the core: something else on this machine already holds " + ", ".join(taken), file=sys.stderr)
    print("    the core runs on a node:       tools/dash node run x870e -- up", file=sys.stderr)
    print("    the workspace container here:  tools/dash up -- devenv", file=sys.stderr)
    sys.exit(1)
'
}

up_hub() {
  # A `fleet-hub` stack started before the launchers merged (2026-12-03) holds
  # 4000/4001, and nothing here stops it any more: `hub` means the core.
  if [[ -n "$(docker ps -q --filter label=com.docker.compose.project=fleet-hub 2>/dev/null)" ]]; then
    c_warn "  a leftover fleet-hub stack is running (from before 2026-12-03); stop it first:"
    c_warn "    docker compose -p fleet-hub --profile '*' down"
  fi
  hub_ports_free || return 1
  pg_preflight hub </dev/null || return 1
  prepare_networks hub
  dc hub up -d ${EXTRA[@]+"${EXTRA[@]}"} || return 1
  # `up -- devenv` is the workspace alone (what the edge runs for its frontends):
  # with no database started, waiting a minute for one only delays the entry.
  [[ -z "$(dc hub ps -q db </dev/null 2>/dev/null)" ]] || provision_databases
  print_urls hub
}

# The names a command acts on, read in full BEFORE anything runs: a command in
# the loop that reads stdin (`docker compose exec` forwards it even with -T)
# would otherwise swallow the rest of the list, silently.
read_targets() {
  local p
  TARGETS=()
  while IFS= read -r p; do TARGETS+=("$p"); done < <(targets "$@")
}

cmd_up() {
  ensure_env; ensure_network; check_cap
  local failed=0 started=() p explicit=" $* "
  read_targets "$@"
  for p in ${TARGETS[@]+"${TARGETS[@]}"}; do
    # A name given on the command line that cannot start is a failure; a
    # --group or --all member that is not checked out is a skip with a reason.
    if ! startable "$p"; then [[ "$explicit" == *" $p "* ]] && failed=1; continue; fi
    c_ok "→ up $p"
    if [[ "$p" == "hub" ]]; then
      # Every project needs the core's network, Phoenix and databases; a core
      # that did not start (a refused Postgres volume above all) stops here.
      if up_hub; then started+=("$p"); else c_err "  the core did not start — not starting the projects"; return 1; fi
      ensure_shared
      continue
    fi
    ensure_shared
    pg_preflight "$p" </dev/null
    prepare_networks "$p"
    if dc "$p" up -d ${EXTRA[@]+"${EXTRA[@]}"} </dev/null; then print_urls "$p"; started+=("$p"); else c_err "  $p failed"; failed=1; fi
  done
  # Wait after starting everything, against ONE deadline, so several projects
  # come up in parallel and the total is the slowest one, not the sum.
  if [[ "$WAIT" != "0" ]]; then
    local deadline left
    deadline=$(( $(date +%s) + WAIT ))
    for p in ${started[@]+"${started[@]}"}; do
      left=$(( deadline - $(date +%s) ))
      (( left > 0 )) || left=1
      wait_ready "$p" "$left" || { c_err "  $p did not come up"; failed=1; }
    done
  fi
  return $failed
}

# Projects first, the core LAST: it owns the shared services every project
# above may be attached to. A name given on the command line that is no project
# here fails, as in `up`: a typo must not read as "stopped".
cmd_down() {
  ensure_env
  local p hub=0 failed=0 explicit=" $* "
  read_targets "$@"
  for p in ${TARGETS[@]+"${TARGETS[@]}"}; do
    if [[ "$p" == "hub" ]]; then hub=1; continue; fi
    if ! startable "$p"; then [[ "$explicit" == *" $p "* ]] && failed=1; continue; fi
    c_ok "→ down $p"
    dc "$p" down ${EXTRA[@]+"${EXTRA[@]}"} </dev/null || c_warn "  $p: nothing to stop"
  done
  if [[ $hub -eq 1 ]]; then
    c_ok "→ down hub"
    # Every profile, or a service started under one (elk, traces…) keeps
    # running and keeps the `fleet` network from being removed.
    dc hub --profile '*' down ${EXTRA[@]+"${EXTRA[@]}"} </dev/null || c_warn "  the core: nothing to stop"
  fi
  return $failed
}

cmd_ps() {
  ensure_env
  local p
  read_targets "$@"
  for p in ${TARGETS[@]+"${TARGETS[@]}"}; do
    printf '\n\033[1m%s\033[0m\n' "$p"
    dc "$p" ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}' </dev/null 2>/dev/null || true
  done
}

cmd_build()  { ensure_env; local p="${1:?project}"; shift; dc "$p" build "$@"; }
# --once prints the last lines and exits: what a console job runs, since a job
# that follows forever has no end and holds a slot until someone cancels it.
cmd_logs() {
  ensure_env; local p="${1:?project}"; shift
  if [[ "${1:-}" == "--once" ]]; then shift; dc "$p" logs --tail=200 "$@"; return; fi
  dc "$p" logs -f --tail=100 "$@"
}
cmd_exec()   { ensure_env; local p="${1:?project}"; shift; dc "$p" exec "$@"; }
cmd_config() { ensure_env; dc "${1:?project}" config; }
cmd_ports()  { "$PY" "$ROOT/tools/fleet-compose.py" show "$@"; }

# Connect to and exercise every running container, then hold the fleet to what
# was observed. `record` writes _data/smoke.yml; `check` re-probes and diffs.
cmd_smoke()  { "$PY" "$ROOT/tools/fleet_smoke.py" "$@"; }

# A Postgres MAJOR bump orphans existing volumes (the fleet-wide image bump in
# docs/DOCKER.md triggers exactly that). The helper backs up the raw volume,
# dumps, recreates on the new layout and restores; DRY RUN unless --yes.
cmd_db_upgrade() {
  local p="${1:?project}"; shift
  ensure_env; ensure_network
  compose_args_or_die "$p"
  "$ROOT/tools/pg-major-upgrade.sh" "$@" -- "${ARGS[@]}"
}

cmd_list() {
  printf '%-24s %-10s %s\n' PROJECT HOST SERVICES
  printf -- '---------------------------------------------------------------------\n'
  while IFS=$'\t' read -r name host svcs; do
    local mark=" "
    if [[ "$host" == "compose" ]]; then
      local path; path="$(reg_query compose-path "$name")"
      [[ -f "$ROOT/$path" ]] || mark="!"
    fi
    printf '%s%-23s %-10s %s\n' "$mark" "$name" "$host" "$svcs"
  done < <(reg_query list)
  printf -- '---------------------------------------------------------------------\n'
  c_dim "  ! = submodule not checked out    host=hub → the core (tools/dash up)    host=devenv → docker compose exec devenv"
}

# The collections `--group` takes. A member that is not a checked-out,
# compose-hosted project is marked, because `--group` skips it.
cmd_groups() {
  local compose; compose="$(reg_query compose-projects)"
  printf '%-12s %s\n' GROUP PROJECTS
  while IFS=$'\t' read -r name members; do
    local shown=() m path
    for m in $members; do
      path="$(reg_query compose-path "$m")"
      if ! grep -qx "$m" <<<"$compose"; then shown+=("$m(not compose-hosted)")
      elif [[ ! -f "$ROOT/$path" ]]; then shown+=("$m!")
      else shown+=("$m"); fi
    done
    printf '%-12s %s\n' "$name" "${shown[*]-}"
  done < <(reg_query groups)
  c_dim "  ! = submodule not checked out    groups live in _data/fleet.yml containers.groups"
}

# The header, down to its closing rule: a fixed line range dropped the last
# commands whenever a usage line was added above them.
usage() { sed -n '2,/^# ====*$/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

main() {
  local cmd="${1:-help}"; shift || true
  # `exec` hands everything after the project and service to the container's
  # command, flags and `--` included (`dash dev exec law-ai backend pytest --wait 5`).
  if [[ "$cmd" == "exec" ]]; then cmd_exec "$@"; return; fi
  # Pass anything after `--` straight through to docker compose.
  EXTRA=()
  PROFILES=()
  DEBUG=0
  local args=() groups=()
  local seen=0 want_profile=0 want_wait=0 want_group=0 wait_set=0
  # --all and --force pick targets, so only the commands that take
  # targets read them; `exec <p> <svc> cmd --all` keeps its own.
  local takes_targets=0
  [[ "$cmd" == "up" || "$cmd" == "down" || "$cmd" == "ps" ]] && takes_targets=1
  for a in "$@"; do
    if [[ $seen -eq 1 ]]; then EXTRA+=("$a")
    elif [[ $want_profile -eq 1 ]]; then PROFILES+=("$a"); want_profile=0
    elif [[ $want_group -eq 1 ]]; then groups+=("$a"); want_group=0
    elif [[ $want_wait -eq 1 ]]; then WAIT="$a"; want_wait=0; wait_set=1
    elif [[ "$a" == "--" ]]; then seen=1
    elif [[ "$a" == "--debug" ]]; then DEBUG=1
    elif [[ "$a" == "--profile" ]]; then want_profile=1
    elif [[ "$a" == --profile=* ]]; then PROFILES+=("${a#--profile=}")
    elif [[ "$a" == "--group" ]]; then want_group=1
    elif [[ "$a" == --group=* ]]; then groups+=("${a#--group=}")
    elif [[ "$cmd" == "up" && "$a" == "--no-wait" ]]; then WAIT=0; wait_set=1
    elif [[ "$cmd" == "up" && "$a" == "--wait" ]]; then want_wait=1
    elif [[ "$cmd" == "up" && "$a" == --wait=* ]]; then WAIT="${a#--wait=}"; wait_set=1
    elif [[ $takes_targets -eq 1 && "$a" == "--all" ]]; then ALL=1
    elif [[ $takes_targets -eq 1 && "$a" == "--force" ]]; then FORCE=1
    elif [[ $takes_targets -eq 1 && "$a" == -* ]]; then die "unknown flag '$a' (try: help)"
    else args+=("$a"); fi
  done
  [[ $want_profile -eq 0 ]] || die "--profile needs a name"
  [[ $want_group -eq 0 ]] || die "--group needs a name (try: tools/dash dev groups)"

  # A collection is its projects, named on the command line in its place.
  # Resolved here, in the main shell: `targets` runs in a subshell, where an
  # unknown group could not stop the command, and an empty list means the hub.
  # A member that is not checked out is skipped here, by name: reaching compose
  # with it ends the script, and `down --group` left the members after it running.
  if [[ ${#groups[@]} -gt 0 ]]; then
    case "$cmd" in up|down|ps) ;; *) die "--group works with up, down and ps (not $cmd)" ;; esac
    local g m members path
    for g in "${groups[@]}"; do
      members="$(reg_query group "$g")" || exit 1   # reg_query named the groups there are
      [[ -n "$members" ]] || die "group '$g' has no projects"
      while IFS= read -r m; do
        [[ " ${args[*]-} " == *" $m "* ]] && continue
        path="$(reg_query compose-path "$m")"
        if [[ -n "$path" && -f "$ROOT/$path" ]]; then args+=("$m")
        else c_warn "  $m: not checked out (git submodule update --init projects/$m), skipped" >&2; fi
      done <<<"$members"
    done
    [[ ${#args[@]} -gt 0 ]] || die "no project of --group ${groups[*]} is checked out"
  fi
  if [[ "$cmd" == "up" ]]; then
    [[ $want_wait -eq 0 ]] || die "--wait needs a number of seconds"
    [[ "$WAIT" =~ ^[0-9]+$ ]] || die "--wait (or FLEET_UP_WAIT) takes whole seconds, not '$WAIT'"
    # A debug stack waits for its debugger before it serves (fredgar-ai runs
    # `debugpy --wait-for-client`), and VS Code attaches only after this returns.
    if [[ "$DEBUG" == "1" && $wait_set -eq 0 ]]; then WAIT=0; fi
  fi
  set -- ${args[@]+"${args[@]}"}

  case "$cmd" in
    up)     cmd_up "$@" ;;
    down)   cmd_down "$@" ;;
    ps)     cmd_ps "$@" ;;
    build)  cmd_build "$@" ;;
    logs)   cmd_logs "$@" ;;
    exec)   cmd_exec "$@" ;;
    config) cmd_config "$@" ;;
    ports)  cmd_ports "$@" ;;
    smoke)  cmd_smoke "$@" ;;
    db-upgrade) cmd_db_upgrade "$@" ;;
    list)   cmd_list ;;
    groups) cmd_groups ;;
    help|-h|--help) usage ;;
    *) die "unknown command '$cmd' (try: help)" ;;
  esac
}

main "$@"
