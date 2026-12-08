#!/usr/bin/env python3
# ============================================================================
# File:          tools/fleet_networks.py
# Description:   Creates the networks a fleet compose project uses with an
#                upstream DNS server when the engine needs one, so containers
#                on rootless Podman can resolve names outside the network.
# Author:        bamr87
# Created:       2026-12-03
# Last Modified: 2026-12-03
# Version:       1.0.0
# Usage:
#   tools/fleet_networks.py dns                    # the DNS server new networks need here ('' = none)
#   tools/fleet_networks.py ensure NAME            # an external network, created with it if missing
#   tools/fleet_networks.py prepare -- <compose args>
#                                                  # a project's own networks, created or repaired
#   (called by tools/fleet-dev.sh and tools/dash before `docker compose up`)
# ============================================================================
#
# WHY THIS EXISTS
#
# Rootless Podman resolves names through aardvark-dns, one forwarder per
# network, whose upstream is the host's nameserver. On a host whose only
# nameserver is a loopback stub (systemd-resolved's 127.0.0.53, as on the
# SteamOS node), that upstream is unreachable from a container, so a network
# created without `--dns` resolves service names and nothing else. On
# 2026-12-03 it-journey's Jekyll died on `bundle install` (rubygems.org did not
# resolve) while djangoerp, which needs nothing outside, looked healthy; the
# hub's `fleet` and `fleet-net` worked only because they had been created by
# hand with `--dns 169.254.1.1`, pasta's DNS forwarder.
#
# Compose has no network option for an upstream resolver, so the fix is to
# create the network before compose does, with the labels compose looks for,
# which makes compose adopt it as its own. Nothing happens on Docker or on
# rootful Podman, where the engine's default already works.

import argparse
import json
import os
import subprocess
import sys

# pasta's built-in DNS forwarder, which Podman configures for rootless
# containers. It answers on every host, so using it where the host's own
# resolver would also have worked is harmless.
PASTA_DNS = "169.254.1.1"

PROJECT_LABEL = "com.docker.compose.project"
NETWORK_LABEL = "com.docker.compose.network"

# A network spec with any of these is created by compose exactly as written:
# re-creating it here would drop the option, and an internal network has no
# outside to resolve.
COMPOSE_ONLY_KEYS = ("internal", "ipam", "driver_opts", "enable_ipv6")


def run(args):
    """(rc, stdout, stderr) of a command. stdin is closed so a caller reading a
    list on its own stdin (fleet-dev.sh's `while read` loop) keeps it."""
    try:
        p = subprocess.run(args, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=120)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except OSError as exc:
        return 127, "", str(exc)


def network_dns(runner=run, env=None):
    """The DNS server a new network needs on this engine, or '' for none.

    FLEET_NETWORK_DNS overrides the probe: an address to use, or `off`.
    """
    env = os.environ if env is None else env
    override = env.get("FLEET_NETWORK_DNS")
    if override is not None:
        override = override.strip()
        return "" if override.lower() in ("", "off", "none", "0") else override
    # Docker's `info` has no `.Host`, so this template fails there and the
    # answer is the safe default.
    rc, out, _ = runner(["docker", "info", "--format",
                         "{{.Host.Security.Rootless}} {{.Host.RootlessNetworkCmd}}"])
    if rc == 0 and out.split() == ["true", "pasta"]:
        return PASTA_DNS
    return ""


def inspect_network(name, runner=run):
    """None when the network does not exist, else its DNS servers, labels and
    whether any container (running or stopped) is attached."""
    rc, out, _ = runner(["docker", "network", "inspect", name, "--format",
                         "{{json .NetworkDNSServers}}\t{{json .Labels}}"])
    if rc != 0:
        return None
    dns_raw, _, labels_raw = out.partition("\t")
    try:
        dns = json.loads(dns_raw) or []
        labels = json.loads(labels_raw) or {}
    except ValueError:
        dns, labels = [], {}
    rc, ids, _ = runner(["docker", "ps", "-aq", "--filter", f"network={name}"])
    return {"dns": list(dns), "labels": dict(labels),
            "attached": rc == 0 and bool(ids.strip())}


def used_networks(config):
    """{key: spec} of the networks a resolved compose config's services join."""
    nets = config.get("networks") or {}
    used = {}
    for svc in (config.get("services") or {}).values():
        joined = (svc or {}).get("networks")
        if joined is None:
            # `network_mode` (host, service:x) joins no compose network.
            keys = [] if (svc or {}).get("network_mode") else ["default"]
        elif isinstance(joined, dict):
            keys = list(joined)
        else:
            keys = list(joined)
        for key in keys:
            used[key] = nets.get(key) or {}
    return used


def plan(project, networks, dns, inspect):
    """The actions that give a project's networks an upstream resolver.

    `networks` is {key: spec} from the compose config; `inspect(name)` is
    inspect_network. Returns a list of (action, name, detail) where action is
    create, recreate, skip or warn. Pure, so the decisions are testable.
    """
    actions = []
    if not dns:
        return actions
    for key, spec in sorted(networks.items()):
        spec = spec or {}
        name = spec.get("name") or f"{project}_{key}"
        if spec.get("external"):
            continue
        if (spec.get("driver") or "bridge") != "bridge" or any(spec.get(k) for k in COMPOSE_ONLY_KEYS):
            actions.append(("skip", name, "declares options only compose applies"))
            continue
        labels = {PROJECT_LABEL: project, NETWORK_LABEL: key}
        labels.update({str(k): str(v) for k, v in (spec.get("labels") or {}).items()})
        have = inspect(name)
        if have is None:
            actions.append(("create", name, labels))
            continue
        if dns in have["dns"]:
            continue
        if have["labels"].get(PROJECT_LABEL) != project:
            actions.append(("warn", name, "belongs to another project and has no upstream DNS"))
        elif have["attached"]:
            actions.append(("warn", name, "has no upstream DNS and containers are attached"))
        else:
            actions.append(("recreate", name, dict(have["labels"], **labels)))
    return actions


def create_args(name, dns, labels):
    args = ["docker", "network", "create", "--dns", dns]
    for k, v in sorted((labels or {}).items()):
        args += ["--label", f"{k}={v}"]
    return args + [name]


def apply(actions, dns, project, runner=run, out=sys.stdout):
    """Carry out a plan. Returns 0, or 1 when a create failed."""
    rc = 0
    for action, name, detail in actions:
        if action == "create":
            r, _, err = runner(create_args(name, dns, detail))
            if r == 0:
                print(f"network {name}: created with DNS {dns}", file=out)
            else:
                print(f"network {name}: could not create it ({err}); compose will, without outside DNS", file=out)
                rc = 1
        elif action == "recreate":
            r, _, err = runner(["docker", "network", "rm", name])
            if r == 0:
                r, _, err = runner(create_args(name, dns, detail))
            if r == 0:
                print(f"network {name}: re-created with DNS {dns} (it had none)", file=out)
            else:
                print(f"network {name}: could not re-create it ({err})", file=out)
                rc = 1
        elif action == "warn":
            print(f"network {name}: {detail}, so names outside it will not resolve.", file=out)
            print(f"  fix: stop {project or 'the project'} (that removes the network) and start it again", file=out)
        elif action == "skip":
            print(f"network {name}: {detail}; left to compose (no outside DNS on this engine)", file=out)
    return rc


def cmd_dns(_args):
    print(network_dns())
    return 0


def network_exists(name, runner=run):
    """A plain inspect: the one question Docker and Podman answer the same way.
    (inspect_network's template names a Podman-only field, which Docker rejects,
    so on Docker it reads every network as missing.)"""
    rc, _, _ = runner(["docker", "network", "inspect", name])
    return rc == 0


def ensure(name, runner=run, env=None, out=sys.stdout):
    """An external network, created (with the DNS server this engine needs) if
    missing. Returns 0, or 1 when it is still missing after trying."""
    dns = network_dns(runner, env)
    if not network_exists(name, runner):
        cmd = ["docker", "network", "create"] + (["--dns", dns] if dns else []) + [name]
        r, _, err = runner(cmd)
        if r == 0:
            print(f"network {name}: created" + (f" with DNS {dns}" if dns else ""), file=out)
        elif not network_exists(name, runner):
            print(f"network {name}: could not create it: {err}", file=out)
            return 1
        # else: another `up` created it in between, which is what was wanted.
        return 0
    if dns:
        have = inspect_network(name, runner)
        if have is not None and dns not in have["dns"]:
            print(f"network {name}: has no upstream DNS, so names outside it will not resolve.", file=out)
            print(f"  fix: stop what is attached, `docker network rm {name}`, and start again", file=out)
    return 0


def cmd_ensure(args):
    return ensure(args.name)


def cmd_prepare(args):
    dns = network_dns()
    if not dns:
        return 0
    compose = list(args.compose)
    if compose and compose[0] == "--":
        compose = compose[1:]
    r, out, err = run(["docker", "compose", *compose, "config", "--format", "json"])
    try:
        config = json.loads(out) if r == 0 else None
    except ValueError:
        config = None
    if not config:
        # `up` reads the same files next and reports the real error.
        print(f"networks: could not read the compose config ({(err or 'no output').splitlines()[-1][:160]}); left to compose",
              file=sys.stderr)
        return 0
    project = config.get("name") or ""
    return apply(plan(project, used_networks(config), dns, inspect_network), dns, project)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Fleet compose networks with an upstream DNS server")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("dns", help="print the DNS server new networks need here ('' for none)")
    p = sub.add_parser("ensure", help="create an external network if it is missing")
    p.add_argument("name")
    p = sub.add_parser("prepare", help="create or repair a compose project's networks")
    p.add_argument("compose", nargs=argparse.REMAINDER, help="-- then the compose global arguments")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help()
        return 0
    return {"dns": cmd_dns, "ensure": cmd_ensure, "prepare": cmd_prepare}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
