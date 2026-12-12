#!/usr/bin/env bash
#
# install-live-collector.sh — keep the console's /live page fed on this machine
#
# The Harness Console runs in a container and cannot see host processes, so
# tools/console/live_collector.py runs on the HOST and writes
# <root>/.dash-live/sessions.json every 5 s (the pid, origin, cpu, rss, age and
# cwd of every Claude Code process; never an argument, never a prompt). With no
# collector the page reads `collector: missing` — the state XE was found in on
# 2026-12-10 (docs/XE-RUNBOOK.md step 6). This installs it as a service that
# restarts and survives a login:
#
#   macOS  a per-user LaunchAgent, com.bamr87.live-collector (RunAtLoad + KeepAlive)
#   Linux  --systemd: a systemd USER service, bamr87-live-collector (Restart=always)
#
# It is a $0, model-free local job, registered in _data/agents.yml by
# `tools/dash agents` like every other installer here (constitution § 29).
# Output goes to ~/Library/Logs/bamr87-live-collector.log, or on Linux to
# $XDG_STATE_HOME/bamr87/live-collector.log.
#
# Usage:
#   tools/install-live-collector.sh [--root PATH]            # install/update the LaunchAgent (macOS)
#   tools/install-live-collector.sh --uninstall              # remove it
#   tools/install-live-collector.sh --systemd [--root PATH]  # Linux node: the systemd user service
#   tools/install-live-collector.sh --systemd --uninstall    # remove the service
#   tools/install-live-collector.sh [--root PATH] --print-plist | --print-unit | --print-job   # print, install nothing
#

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LABEL="com.bamr87.live-collector"
PLIST="${HOME}/Library/LaunchAgents/${LABEL}.plist"
LOG="${HOME}/Library/Logs/bamr87-live-collector.log"
MODE=install
RUNTIME=launchd
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/bamr87"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT="bamr87-live-collector"

while [[ $# -gt 0 ]]; do
    case $1 in
        --uninstall)   MODE=uninstall; shift ;;
        --print-plist) MODE=print-plist; shift ;;
        --print-unit)  MODE=print-unit; shift ;;
        --print-job)   MODE=print-job; shift ;;
        --systemd)     RUNTIME=systemd; shift ;;
        --root)        ROOT="${2:?--root needs a path}"; shift 2 ;;
        -h|--help)     sed -n '2,27p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *)             echo "unknown option: $1" >&2; exit 1 ;;
    esac
done

if [[ "$MODE" != uninstall ]]; then
    ROOT="$(cd "$ROOT" 2>/dev/null && pwd)" || { echo "--root: not a directory" >&2; exit 1; }
    [[ -f "$ROOT/tools/console/live_collector.py" ]] \
        || { echo "--root $ROOT is not a hub checkout (no tools/console/live_collector.py)" >&2; exit 1; }
    [[ "$ROOT" != *"'"* && "$ROOT" != *'"'* ]] || { echo "--root may not contain a quote" >&2; exit 1; }
fi

# The job, as /bin/bash runs it: the collector, from the checkout, looping until
# it is stopped. launchd and systemd start it without a login shell, so the
# usual tool prefixes are added to PATH first. (The command line below is what
# `tools/dash agents` reads as this agent's `runs`.)
job_script() {
    cat <<EOF
cd '${ROOT}' || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:\${PATH}"
tools/console/live_collector.py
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

    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>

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

unit_service() {
    cat <<EOF
# ${UNIT}.service — written by tools/install-live-collector.sh --systemd; edit the installer, not this file.
[Unit]
Description=bamr87 live collector: Claude Code processes on this host for the console's /live page

[Service]
ExecStart=/bin/bash ${STATE_DIR}/live-collector.sh
Restart=always
RestartSec=5
StandardOutput=append:${STATE_DIR}/live-collector.log
StandardError=append:${STATE_DIR}/live-collector.log

[Install]
WantedBy=default.target
EOF
}

case "$MODE" in
    print-plist) plist; exit 0 ;;
    print-unit)  unit_service; exit 0 ;;
    print-job)   job_script; exit 0 ;;
esac

if [[ "$RUNTIME" == systemd ]]; then
    command -v systemctl >/dev/null 2>&1 || { echo "--systemd needs systemctl (a Linux node)" >&2; exit 1; }
    if [[ "$MODE" == uninstall ]]; then
        systemctl --user disable --now "${UNIT}.service" 2>/dev/null || true
        rm -f "${UNIT_DIR:?}/${UNIT:?}.service" "${STATE_DIR:?}/live-collector.sh"
        systemctl --user daemon-reload
        echo "Removed ${UNIT}.service."
        exit 0
    fi
    mkdir -p "$STATE_DIR" "$UNIT_DIR"
    job_script > "${STATE_DIR}/live-collector.sh"
    chmod 700 "${STATE_DIR}/live-collector.sh"
    unit_service > "${UNIT_DIR}/${UNIT}.service"
    systemctl --user daemon-reload
    systemctl --user enable --now "${UNIT}.service"
    echo "Installed ${UNIT}.service against ${ROOT} (runs tools/console/live_collector.py)."
    echo "Log: ${STATE_DIR}/live-collector.log · sessions: ${ROOT}/.dash-live/sessions.json"
    exit 0
fi

[[ "$(uname)" == "Darwin" ]] || { echo "launchd is macOS-only; on a Linux node pass --systemd" >&2; exit 1; }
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

launchctl bootout "gui/${uid}/${LABEL}" 2>/dev/null || true
launchctl bootstrap "gui/${uid}" "$PLIST"

echo "Installed ${LABEL} against ${ROOT} (runs tools/console/live_collector.py; restarted by launchd, started at login)."
echo "Log: ${LOG} · sessions: ${ROOT}/.dash-live/sessions.json"
