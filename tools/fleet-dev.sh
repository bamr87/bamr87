#!/usr/bin/env bash
# ============================================================================
# File:          tools/fleet-dev.sh
# Description:   THE entry point for the fleet dev stack — launch, debug and
#                work on any submodule (or all of them) from the hub.
# Author:        bamr87
# Created:       2026-09-20
# Last Modified: 2026-09-20
# Version:       1.0.0
# Usage:
#   tools/fleet-dev.sh up [project...|--all]     start (default: hub)
#   tools/fleet-dev.sh up --group G [project...] a collection from _data/fleet.yml containers.groups
#   tools/fleet-dev.sh up <project> --debug      ...with the repo's debugpy layer
#   tools/fleet-dev.sh up <project> --profile P  ...plus a compose profile (zer0-cms: imagegen)
#   tools/fleet-dev.sh up <project> --wait S     ...wait up to S seconds for it to answer (default 300)
#   tools/fleet-dev.sh up <project> --no-wait    ...return once the containers are created
#   tools/fleet-dev.sh down [project...|--group G|--all]   stop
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
# So each submodule runs as its OWN compose project (`-p <name>`), and they
# interconnect over the external network `fleet-net`. That is the standard
# multi-repo pattern and it is what actually scales to ~40 repos: per-project
# namespacing, `down` on one leaves the others alone, containers auto-named
# `<project>-<service>-1`, and a submodule started from its own directory joins
# the same network.
#
# The hub owns WHERE things are published (compose/overrides/*.yml, generated
# from _data/ports.yml); each submodule stays authoritative for WHAT it builds
# and is never modified. See docs/FLEET-COMPOSE.md.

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
    fleet = yaml.safe_load(open(os.path.join(root, "_data/fleet.yml"))) or {}
    groups = (fleet.get("containers") or {}).get("groups") or {}
    if what == "groups":
        for name, members in groups.items():
            print(f"{name}\t{' '.join(members or [])}")
    elif sys.argv[2] in groups:
        for member in groups[sys.argv[2]] or []:
            print(member)
    else:
        print(f"fleet-dev: no such group '{sys.argv[2]}' (have: {', '.join(sorted(groups)) or 'none'})", file=sys.stderr)
        sys.exit(1)
elif what == "list":
    for name, spec in projects.items():
        spec = spec or {}
        svcs = list((spec.get("services") or {}).keys())
        print(f"{name}\t{spec.get('host','?')}\t{','.join(svcs) or '-'}")
elif what == "urls":
    name = sys.argv[2]
    spec = projects.get(name) or {}
    # An excluded service is never started, so printing a URL for it would
    # advertise a port nothing is listening on.
    skip = set(spec.get("exclude") or {})
    for sname, alloc in (spec.get("services") or {}).items():
        if sname in skip:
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
# submodule started from its own directory can join the hub's Phoenix. It is
# created with an upstream DNS server where the engine needs one (rootless
# Podman behind a loopback resolver; tools/fleet_networks.py says why).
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
  [[ "$p" == "hub" ]] && label="fleet-hub"
  svcs="$(dc "$p" config --services </dev/null 2>/dev/null | tr '\n' ',')" || svcs=""
  if [[ -n "$svcs" && ${#EXTRA[@]} -gt 0 ]]; then
    model="$(dc "$p" --profile '*' config --format json </dev/null 2>/dev/null)" || model=""
  fi
  "$PY" "$ROOT/tools/fleet_smoke.py" wait --project "$p" --label "$label" --timeout "$timeout" \
    ${svcs:+--services "$svcs"} ${model:+"--up-args=${EXTRA[*]}"} <<<"$model"
}

# The shared trace store, on the network the projects are on. `fleet-hub`
# attaches its own Phoenix to fleet-net (compose/shared.yml). The core that
# `tools/dash up` runs (compose project `fleet`) has Phoenix on the `fleet`
# network only, so a project that exports to `phoenix:4317` (bashos, law-ai)
# resolved no such host and ran without traces. Attach the core's Phoenix with
# the same two aliases. Recreating that container drops the attachment and the
# next `up` puts it back.
SHARED_ALIASES=(phoenix fleet-phoenix)
ensure_shared() {
  local core="${COMPOSE_PROJECT_NAME:-fleet}" cid a args=()
  # fleet-hub's own Phoenix already answers; a second one would split the traces.
  [[ -z "$(docker ps -q --filter label=com.docker.compose.project=fleet-hub \
            --filter label=com.docker.compose.service=phoenix 2>/dev/null)" ]] || return 0
  cid="$(docker ps -q --filter "label=com.docker.compose.project=${core}" \
          --filter label=com.docker.compose.service=phoenix 2>/dev/null | head -1)"
  [[ -n "$cid" ]] || return 0
  if docker inspect -f '{{range $k, $_ := .NetworkSettings.Networks}}{{$k}} {{end}}' "$cid" \
      | tr ' ' '\n' | grep -qx "$NETWORK"; then
    return 0
  fi
  for a in "${SHARED_ALIASES[@]}"; do args+=(--alias "$a"); done
  if docker network connect "${args[@]}" "$NETWORK" "$cid" 2>/dev/null; then
    c_dim "  shared Phoenix attached to $NETWORK as ${SHARED_ALIASES[*]}"
  else
    c_warn "  could not attach the shared Phoenix to $NETWORK: traces from this project are dropped"
  fi
}

ensure_submodule() {
  local path="$1" name="$2"
  [[ -f "$ROOT/$path" ]] || die "projects/$name is not checked out (run: git submodule update --init projects/$name)"
}

# --- compose argv for one project -----------------------------------------
# The hub is a pseudo-project backed by compose/fleet.yml; everything else is
# the submodule's own file plus the hub's generated override. `-f base -f
# override` resolves relative paths against the FIRST file's directory, so the
# submodule's build contexts stay correct while the hub owns the port mapping.
compose_args() {
  local name="$1"
  local prof
  if [[ "$name" == "hub" ]]; then
    printf '%s\n' -p fleet-hub --env-file "$ENV_FILE" -f "$ROOT/compose/fleet.yml"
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

# Projects named on the command line, or every checked-out one for --all.
targets() {
  if [[ $# -eq 0 ]]; then echo hub; return; fi
  if [[ "$1" == "--all" ]]; then
    echo hub
    while IFS= read -r p; do
      local path; path="$(reg_query compose-path "$p")"
      [[ -f "$ROOT/$path" ]] && echo "$p"
    done < <(reg_query compose-projects)
    return
  fi
  printf '%s\n' "$@"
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
# which reads as a broken stack rather than a one-command migration.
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
    c_warn "  ⚠ $p/$svc: its volume holds PostgreSQL $old but the image is $new — it will refuse to start."
    if [[ "$how" == "auto" ]]; then
      c_warn "    fix: tools/dash dev db-upgrade $p --service $svc --yes    (backs up first; a dry run without --yes)"
    else
      c_warn "    TimescaleDB: dump/restore by hand (docs/DOCKER.md), or drop the volume if the data is disposable."
    fi
  done <<<"$out"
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
  ensure_env; ensure_network
  local failed=0 started=() p
  read_targets "$@"
  for p in ${TARGETS[@]+"${TARGETS[@]}"}; do
    c_ok "→ up $p"
    [[ "$p" == "hub" ]] || ensure_shared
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

cmd_down() {
  ensure_env
  local p
  read_targets "$@"
  for p in ${TARGETS[@]+"${TARGETS[@]}"}; do
    c_ok "→ down $p"
    dc "$p" down ${EXTRA[@]+"${EXTRA[@]}"} </dev/null || c_warn "  $p: nothing to stop"
  done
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
  c_dim "  ! = submodule not checked out    host=devenv → docker compose exec devenv"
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
  local seen=0 want_profile=0 want_group=0 want_wait=0 wait_set=0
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
