#!/usr/bin/env bash
#
# install-feature-review.sh — the weekly feature review, on a schedule
#
# Installs a per-user macOS LaunchAgent (com.bamr87.feature-review) that runs
# once a day, off the hour, against the hub checkout at --root:
#   tools/dash features review run --scheduled
# The run does the week's work once an ISO week, on or after
# _data/fleet.yml feature_review.weekday (Saturday), so a Mac asleep on the
# day catches up the next: the $0 validator and matcher over every repo's
# feature index and PRD, then — when anything changed and the month's budget
# allows — the capped, tool-less critic, librarian and harmonizer sessions.
# It writes _data/feature_review.yml and .fleet/feature-review/<week>/report.md
# in the checkout and nothing else: no commit, no push, no GitHub write. The
# maintainer decides the findings on the console's /features/review
# (docs/FEATURE-REVIEW.md, ADR 0030). Off: feature_review.enabled: false.
#
# This changes the Mac, so run it yourself (§ 10.5). launchd runs a missed
# job after wake. Output is appended to ~/Library/Logs/bamr87-feature-review.log.
#
# Usage:
#   tools/install-feature-review.sh [--root PATH] [--at HH:MM]   # install/update (default 08:47 local)
#   tools/install-feature-review.sh --uninstall                  # remove the agent
#   tools/install-feature-review.sh [--root PATH] --print-job    # print the job script, install nothing
#   tools/install-feature-review.sh [--root PATH] --print-plist  # print the plist, install nothing
#

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LABEL="com.bamr87.feature-review"
PLIST="${HOME}/Library/LaunchAgents/${LABEL}.plist"
LOG="${HOME}/Library/Logs/bamr87-feature-review.log"
AT="08:47"
MODE=install

while [[ $# -gt 0 ]]; do
    case $1 in
        --uninstall)   MODE=uninstall; shift ;;
        --print-job)   MODE=print-job; shift ;;
        --print-plist) MODE=print-plist; shift ;;
        --root)        ROOT="${2:?--root needs a path}"; shift 2 ;;
        --at)          AT="${2:?--at needs HH:MM}"; shift 2 ;;
        -h|--help)     sed -n '2,26p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *)             echo "unknown option: $1" >&2; exit 1 ;;
    esac
done

[[ "$AT" =~ ^([01][0-9]|2[0-3]):([0-5][0-9])$ ]] || { echo "--at must be HH:MM (24-hour)" >&2; exit 1; }
HOUR=$((10#${BASH_REMATCH[1]}))
MINUTE=$((10#${BASH_REMATCH[2]}))
# No hub schedule fires on the hour (AGENTS.md); neither does this one.
[[ "$MINUTE" -ne 0 ]] || { echo "--at must be off the hour (minute 00 is refused)" >&2; exit 1; }

if [[ "$MODE" != uninstall ]]; then
    ROOT="$(cd "$ROOT" 2>/dev/null && pwd)" || { echo "--root: not a directory" >&2; exit 1; }
    [[ -x "$ROOT/tools/dash" && -d "$ROOT/tools/feature_review" ]] \
        || { echo "--root $ROOT is not a hub checkout with the feature review (tools/dash, tools/feature_review/)" >&2; exit 1; }
    [[ "$ROOT" != *"'"* ]] || { echo "--root may not contain a single quote" >&2; exit 1; }
fi

# The job, as bash 3.2 runs it (macOS /bin/bash). The interpreter is the first
# with PyYAML; `claude` must be on PATH for the agents (without it the run is
# the $0 half and says so).
job_script() {
    cat <<EOF
cd '${ROOT}' || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:\${HOME}/.local/bin:\${PATH}"
PY=""
for cand in "\${PYTHON:-}" python3 /usr/bin/python3; do
    [ -n "\$cand" ] || continue
    command -v "\$cand" >/dev/null 2>&1 || continue
    if "\$cand" -c 'import yaml' >/dev/null 2>&1; then PY="\$cand"; break; fi
done
[ -n "\$PY" ] || { echo "feature-review: no python3 with PyYAML on PATH" >&2; exit 1; }
export PYTHON="\$PY"
step() {
    echo "--- \$* (\$(date '+%H:%M:%S'))"
    "\$@"
    rc=\$?
    [ "\$rc" -eq 0 ] || echo "feature-review: '\$*' exited \$rc"
    return 0
}
echo "=== feature-review \$(date) ==="
step tools/dash features review run --scheduled
echo "=== feature-review done \$(date) ==="
EOF
}

xml_escape() { sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'; }

plist() {
    cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>${LABEL}</string>

    <key>ProgramArguments</key>
    <array>
        <string>/bin/bash</string>
        <string>-c</string>
        <string>
$(job_script | xml_escape)
        </string>
    </array>

    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key>
        <integer>${HOUR}</integer>
        <key>Minute</key>
        <integer>${MINUTE}</integer>
    </dict>

    <key>ProcessType</key>
    <string>Background</string>

    <key>StandardOutPath</key>
    <string>${LOG}</string>
    <key>StandardErrorPath</key>
    <string>${LOG}</string>
</dict>
</plist>
EOF
}

case "$MODE" in
    print-job)   job_script; exit 0 ;;
    print-plist) plist; exit 0 ;;
esac

[[ "$(uname)" == "Darwin" ]] || { echo "launchd is macOS-only; on Linux use cron/systemd instead" >&2; exit 1; }
uid="$(id -u)"

if [[ "$MODE" == uninstall ]]; then
    launchctl bootout "gui/${uid}/${LABEL}" 2>/dev/null || true
    rm -f "$PLIST"
    echo "Removed ${LABEL}."
    exit 0
fi

mkdir -p "${HOME}/Library/LaunchAgents" "${HOME}/Library/Logs"
plist > "$PLIST"
plutil -lint "$PLIST" >/dev/null

# Reload cleanly whether or not a previous version was bootstrapped.
launchctl bootout "gui/${uid}/${LABEL}" 2>/dev/null || true
launchctl bootstrap "gui/${uid}" "$PLIST"

printf 'Installed %s: daily at %02d:%02d against %s (the week\x27s work once, on or after feature_review.weekday).\n' "$LABEL" "$HOUR" "$MINUTE" "$ROOT"
echo "Log: ${LOG}"
