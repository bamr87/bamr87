# infra/cloudflared — the remote door to the fleet MCP server on a node

> A rootless Podman Quadlet that runs cloudflared beside the `mcp` sidecar on an enrolled node, so a remote agent such as Grok Bot reaches the Harness Console's MCP layer over streamable HTTP with a bearer token while nothing on the node listens on the LAN (constitution § 25.6, § 30.1).

## What runs

| Piece | Where | Why |
| --- | --- | --- |
| [`fleet-mcp-tunnel.container`](fleet-mcp-tunnel.container) | `~/.config/containers/systemd/` on the node | cloudflared on the shared `fleet` network, pointed at the sidecar's alias `mcp:4002` with Host rewritten to `127.0.0.1:4002` (the loopback name the server allows); its metrics on `127.0.0.1:4003` for `tools/dash mcp --tunnel-url` |

It is the twin of `docker-compose.yml`'s `mcp-tunnel` service (profile `mcp-tunnel`), with the same command line. The compose service is the right form on a bench where the whole stack is started and stopped together; the Quadlet is the right form on a node that runs rootless Podman and should keep the tunnel across a compose restart or a reboot, exactly as [`infra/ollama/`](../ollama/README.md) keeps the model server. Two SteamOS facts shape the unit (bamr87/bamr87#1197): `network-online.target` never arrives, so the implicit network dependency is switched off, and boot start is a per-node choice, so the `[Install]` section stays and a node that wants every tunnel start approved disables the unit instead.

The tunnel is a door, not a lock. The lock is the sidecar's own bearer, `HARNESS_MCP_TOKEN`, which the `mcp` service reads from the node's `.env` (never from the environment, never the console token): without it the sidecar refuses to serve HTTP, and with it every request without the header is answered `401`, which the compose healthcheck counts as healthy. Writes stay off unless the operator turns a scope on.

## Quick tunnel or named tunnel

| Form | Hostname | When |
| --- | --- | --- |
| **Quick** (the default `Exec=`) | `https://<random>.trycloudflare.com/mcp`, new on every start | a session, a demo, a connector you will re-point |
| **Named** (the commented `Exec=` and `Secret=`) | one you own on Cloudflare, stable | a standing connector; needs a one-time `cloudflared tunnel login` and a domain |

A named tunnel's token is a Podman secret the unit references by name (`podman secret create fleet-mcp-tunnel-token -`, read from stdin), and its hostname goes into the node's `.env` as `HARNESS_MCP_ALLOW_HOSTS` so the sidecar's Host allowlist admits it. Neither the token nor the hostname is ever committed (§ 25.6).

## Install on a node (a deploy step, § 10.5)

The ordered steps, with the verification after each one and the rollback, are the XE runbook: [docs/XE-RUNBOOK.md](../../docs/XE-RUNBOOK.md). In short:

```bash
cp infra/cloudflared/fleet-mcp-tunnel.container ~/.config/containers/systemd/
systemctl --user daemon-reload && systemctl --user start fleet-mcp-tunnel
tools/dash mcp --tunnel-url                    # https://<hostname>/mcp, written to .dash-live/mcp-tunnel-url
```

## Related

- [tools/console/docs/mcp-layer.md](../../tools/console/docs/mcp-layer.md): the server, its tokens, scopes and the connector handshake a remote client must complete.
- [docs/MCP-SERVERS.md](../../docs/MCP-SERVERS.md): the registry and the transport rules.
- [infra/ollama/](../ollama/README.md): the other Quadlet on the node, and the SteamOS notes it shares.
