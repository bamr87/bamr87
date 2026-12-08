#!/usr/bin/env bash
# ============================================================================
# infra/gcp/deploy.sh — plan, and only when told apply, one of the platform's
# Google Cloud modules (ADR 0020, docs/HOSTING.md). Run by the maintainer with
# OpenTofu and their own Google Cloud sign-in; CI never runs it (infra.yml only
# validates the HCL, and holds no cloud credential).
#
#   gcloud auth application-default login          # once, as yourself
#   export GCP_PROJECT_ID=<the project>            # never committed
#   # a new project needs two APIs before its first plan: docs/HOSTING.md
#   infra/gcp/deploy.sh foundation                 # what would change
#   infra/gcp/deploy.sh foundation --apply         # change it, from that plan
#   infra/gcp/deploy.sh node                       # the machine (plans nothing
#                                                  # while node.enabled is false)
#   infra/gcp/deploy.sh dev                        # the development instance
#                                                  # (dev.enabled ships on; only
#                                                  # --apply creates it)
#   infra/gcp/deploy.sh dev --destroy              # plan removing it; then --apply
#
# What is created is decided by _data/hosting.yml, which each module reads
# itself. This script only supplies what must stay out of the repo:
#
#   GCP_PROJECT_ID        the project (required to plan)
#   GCP_BILLING_ACCOUNT   foundation only: with it, a budget ALERT is created
#   GCP_BUDGET_USD        foundation only: the alert's monthly amount (50)
#
# These are read when PLANNING. An apply uses the values saved in the plan and
# passes none, so the same shell need not have them set. The project a plan was
# made for is saved beside it: an apply counts its API use there, and refuses
# when GCP_PROJECT_ID is set to another project.
#
# --apply applies the plan the last run saved, and refuses when that plan is
# older than the module or _data/hosting.yml: a change after the plan needs a
# new plan (constitution § 10.5). --destroy plans the removal of everything a
# target created, and is accepted for `dev` only: the development instance is
# the one thing here that is meant to be thrown away. State lives outside every checkout
# (FLEET_INFRA_STATE, default ~/.local/state/bamr87-infra), as for the nodes.
# ============================================================================
set -euo pipefail

usage() { echo "usage: $0 <foundation|node|dev> [--apply|--destroy]" >&2; exit 2; }

MODULE="${1:-}"
APPLY=0
DESTROY=0
case "${2:-}" in
  --apply) APPLY=1 ;;
  --destroy) DESTROY=1 ;;
  "") ;;
  *) usage ;;
esac
case "$MODULE" in
  foundation|node|dev) ;;
  *) usage ;;
esac
if [[ "$DESTROY" -eq 1 && "$MODULE" != dev ]]; then
  echo "deploy: --destroy is for the development instance only; the landing zone and the node are not removed by this script" >&2
  exit 2
fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
# The development instance is the machine module with its own state.
case "$MODULE" in
  foundation) DIR="$HERE/foundation" ;;
  *) DIR="$HERE/node" ;;
esac
HOSTING="$ROOT/_data/hosting.yml"
TOOL="${TOFU:-tofu}"

command -v "$TOOL" >/dev/null 2>&1 || { echo "deploy: OpenTofu is required (brew install opentofu; https://opentofu.org/docs/intro/install/)" >&2; exit 1; }
[[ -f "$HOSTING" ]] || { echo "deploy: $HOSTING is missing" >&2; exit 1; }

STATE_DIR="${FLEET_INFRA_STATE:-$HOME/.local/state/bamr87-infra}"
STATE="$STATE_DIR/gcp-$MODULE.tfstate"
PLAN="$STATE_DIR/gcp-$MODULE.tfplan"
PLANNED_FOR="$PLAN.project" # the project the saved plan was made for
mkdir -p "$STATE_DIR"
export TF_DATA_DIR="$STATE_DIR/gcp-$MODULE/.terraform"
export TF_IN_AUTOMATION=1

if [[ "$APPLY" -eq 1 ]]; then
  [[ -f "$PLAN" && -s "$PLANNED_FOR" ]] || { echo "deploy: no saved plan; run '$0 $MODULE' first and read it" >&2; exit 1; }
  # A plan made before the last edit describes a change nobody has read.
  newer="$(find "$DIR" "$HOSTING" -type f -newer "$PLAN" -print -quit)"
  [[ -z "$newer" ]] || { echo "deploy: $newer changed after the plan was made; run '$0 $MODULE' again and read the new plan" >&2; exit 1; }
  project="$(<"$PLANNED_FOR")"
  [[ "${GCP_PROJECT_ID:-$project}" == "$project" ]] || { echo "deploy: the saved plan is for project $project and GCP_PROJECT_ID is $GCP_PROJECT_ID; run '$0 $MODULE' again and read the new plan" >&2; exit 1; }
  # A person's own sign-in needs a project to count API use against: the plan's.
  export GOOGLE_CLOUD_QUOTA_PROJECT="${GOOGLE_CLOUD_QUOTA_PROJECT:-$project}"
  echo "deploy: applying the saved plan for $MODULE in project $project"
  # A saved plan carries the values it was planned with, and OpenTofu refuses it
  # when the environment gives a different one ("Mismatch between input and plan
  # variable value"). So an apply passes no variable at all: whatever was set when
  # the plan was made (the project, a billing account) is what gets applied.
  env -u TF_VAR_project_id -u TF_VAR_billing_account -u TF_VAR_budget_usd -u TF_VAR_instance \
    "$TOOL" -chdir="$DIR" apply -input=false "$PLAN"
  rm -f "$PLAN" "$PLANNED_FOR"
  exit 0
fi

# Planning: what must stay out of the repo comes from the environment.
[[ -n "${GCP_PROJECT_ID:-}" ]] || { echo "deploy: set GCP_PROJECT_ID to the Google Cloud project (it is never written in the repo)" >&2; exit 1; }
export GOOGLE_CLOUD_QUOTA_PROJECT="${GOOGLE_CLOUD_QUOTA_PROJECT:-$GCP_PROJECT_ID}"
export TF_VAR_project_id="$GCP_PROJECT_ID"
if [[ "$MODULE" == foundation ]]; then
  export TF_VAR_billing_account="${GCP_BILLING_ACCOUNT:-}"
  [[ -z "${GCP_BUDGET_USD:-}" ]] || export TF_VAR_budget_usd="$GCP_BUDGET_USD"
else
  export TF_VAR_instance="$MODULE"
fi

# A plan that fails leaves nothing an --apply could pick up.
rm -f "$PLAN" "$PLANNED_FOR"
# -reconfigure: the node and the development instance share one module, each with its own state.
"$TOOL" -chdir="$DIR" init -input=false -upgrade -reconfigure -backend-config="path=$STATE" >/dev/null
if [[ "$DESTROY" -eq 1 ]]; then
  "$TOOL" -chdir="$DIR" plan -input=false -destroy -out="$PLAN"
  echo
  echo "deploy: nothing was changed. This plan REMOVES the development instance from project $GCP_PROJECT_ID."
else
  "$TOOL" -chdir="$DIR" plan -input=false -out="$PLAN"
  echo
  echo "deploy: nothing was changed. This is the plan for '$MODULE' in project $GCP_PROJECT_ID."
fi
printf '%s\n' "$GCP_PROJECT_ID" > "$PLANNED_FOR"
echo "deploy: to apply exactly this plan: $0 $MODULE --apply"
