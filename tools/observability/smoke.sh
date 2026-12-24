#!/usr/bin/env bash
# smoke.sh: prove the metrics path carries data, not just that its containers run. It posts one
# OTLP gauge to the collector and waits until Prometheus returns it by name.
#
# By default it does this in a throwaway compose project with its own network, volumes and free
# ports, so a plane that is already up is never joined, stopped or written to.
# Came from bamr87/fleet-observe scripts/smoke.sh with its history (docs/CONSOLIDATION.md).
set -Eeuo pipefail

usage() {
  cat <<'USAGE'
Usage: tools/dash observe smoke [--keep] [--no-up] [-h|--help]

Start the metrics profile (OTel Collector, Prometheus, Grafana) in a throwaway
compose project, post one OTLP/HTTP gauge with a unique name, and poll
Prometheus until it returns that gauge. The project and its volumes are removed
at the end. A config the collector or Prometheus refuses fails here too.

  --keep      leave the throwaway project running, to look at it
  --no-up     test the plane that is already running (`tools/dash observe up`):
              nothing is started or stopped, and one fleet_smoke_* gauge stays
              in its Prometheus until retention drops it
  -h, --help  show this help

SMOKE_TIMEOUT sets the seconds to wait for the gauge (default: 120).
Needs docker with compose v2, curl and jq. Exits 1 with a one-line reason.
USAGE
}

# Never the running plane's project: teardown removes this one's volumes.
project=fleet-observe-smoke
timeout="${SMOKE_TIMEOUT:-120}"
keep=0
throwaway=1
started=0

while (($#)); do
  case "$1" in
    --keep) keep=1 ;;
    --no-up) throwaway=0 ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      echo "smoke: unknown argument: $1 (see --help)" >&2
      exit 2
      ;;
  esac
  shift
done

if [[ ! "$timeout" =~ ^[0-9]+$ ]]; then
  echo "smoke: SMOKE_TIMEOUT must be a whole number of seconds, got: $timeout" >&2
  exit 2
fi

cd "$(dirname "${BASH_SOURCE[0]}")/../.."

for tool in docker curl jq; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "smoke: FAIL: $tool is required but not installed" >&2
    exit 1
  fi
done

if ((throwaway)); then
  # Its own network: on the shared one, this project would answer to the names `prometheus` and
  # `otel-collector` beside the real ones. Port 0 has Docker pick a free port.
  export FLEET_NETWORK="$project" OTLP_HTTP_PORT=0 PROMETHEUS_PORT=0 GRAFANA_PORT=0
  # An empty env file, so the run tests what is committed and not this machine's .env.
  compose() { docker compose -p "$project" --env-file /dev/null --profile metrics "$@"; }
else
  compose() { docker compose --profile metrics "$@"; }
fi

remove_hint="docker compose -p $project --profile metrics down -v"

fail() {
  if ((started)); then
    echo "smoke: last log lines of project $project:" >&2
    compose logs --no-color --tail 20 >&2 || echo "smoke: (could not read the logs)" >&2
  fi
  echo "smoke: FAIL: $*" >&2
  exit 1
}

teardown() {
  ((started)) || return 0
  if ((keep)); then
    echo "smoke: project $project is still running; remove it with: FLEET_NETWORK=$project $remove_hint" >&2
  elif ! compose down -v --remove-orphans >/dev/null 2>&1; then
    echo "smoke: WARN: could not remove project $project; run: FLEET_NETWORK=$project $remove_hint" >&2
  fi
}
trap teardown EXIT
trap 'exit 130' INT TERM

# host:port where the project publishes a container port. Asking compose follows the
# environment, .env and the defaults exactly as `up` resolved them.
published() {
  local addr
  addr="$(compose port "$1" "$2" 2>/dev/null)" || return 1
  [[ -n "$addr" ]] || return 1
  printf '%s\n' "$addr"
}

if ((throwaway)); then
  echo "smoke: starting the metrics profile as project $project"
  started=1
  compose up -d --wait --wait-timeout 180 --quiet-pull otel-collector prometheus grafana ||
    fail "the metrics profile did not come up healthy (compose's error is above)"
fi

why="start the plane first: tools/dash observe up"
if ((throwaway)); then why="it exited: its log is above"; fi
otlp="$(published otel-collector 4318)" || fail "otel-collector is not running; $why"
prom="$(published prometheus 9090)" || fail "prometheus is not running; $why"

metric="fleet_smoke_$(date +%s)_${RANDOM}"
# A gauge with no unit, so the collector's Prometheus exporter keeps the name as posted.
# BSD date has no %N, so the timestamp is whole seconds padded to nanoseconds.
payload="$(jq -cn --arg name "$metric" --arg ts "$(date +%s)000000000" '{
  resourceMetrics: [{
    resource: {attributes: [{key: "service.name", value: {stringValue: "fleet-smoke"}}]},
    scopeMetrics: [{
      scope: {name: "tools/observability/smoke.sh"},
      metrics: [{name: $name, description: "fleet observability smoke test",
                 gauge: {dataPoints: [{asDouble: 1, timeUnixNano: $ts}]}}]
    }]
  }]
}')"

# The collector's image has no shell, so compose cannot healthcheck it: accepting the POST is
# what shows it is ready.
deadline=$((SECONDS + 30))
until err="$(curl -fsS -o /dev/null --max-time 10 -H 'Content-Type: application/json' \
  --data "$payload" "http://$otlp/v1/metrics" 2>&1)"; do
  ((SECONDS < deadline)) || fail "the collector did not accept the OTLP/HTTP POST to http://$otlp/v1/metrics: $err"
  sleep 2
done
echo "smoke: ok: the collector accepted gauge $metric (http://$otlp)"

# How many series an instant query returns.
series() {
  curl -fsS --max-time 5 --get --data-urlencode "query=$1" "http://$prom/api/v1/query" |
    jq -r '.data.result | length'
}

# Poll until the query returns at least one series; give up at the shared deadline.
deadline=$((SECONDS + timeout))
wait_for() {
  local n
  while :; do
    n="$(series "$1" 2>/dev/null)" || n=0
    [[ "$n" =~ ^[1-9][0-9]*$ ]] && return 0
    ((SECONDS < deadline)) || return 1
    sleep 3
  done
}

# Readiness first. `up` is 1 as soon as Prometheus can scrape the exporter, whether or not any
# OTLP data arrived, so the check that counts is the posted gauge's own name.
wait_for 'up{instance="otel-collector:8889"} == 1' ||
  fail "Prometheus at http://$prom never scraped the collector within ${timeout}s"
wait_for "$metric" ||
  fail "posted $metric, but Prometheus at http://$prom did not return it within ${timeout}s"
echo "smoke: ok: Prometheus returned $metric (http://$prom)"
