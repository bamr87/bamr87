---
schema: '0.1'
coverage: listed
---

# SCHEMA — infra/cloudflared

> The remote door to the fleet MCP server on an enrolled node: a rootless Podman Quadlet that runs cloudflared beside the `mcp` sidecar on the `fleet` network (constitution § 25.6, § 30.1).

## Conventions

- Not OpenTofu: `.github/workflows/infra.yml` validates only directories with `.tf` files and skips this one. A node gets the file by a deploy step (§ 10.5), described in `docs/XE-RUNBOOK.md`.
- The Quadlet is the twin of `docker-compose.yml`'s `mcp-tunnel` service and carries the same command line; a change to one is a change to the other, in the same pull request.
- No tunnel credential is ever in the tree: a named tunnel's token is a Podman secret the unit references by name, and the hostname it serves goes into the node's `.env` (`HARNESS_MCP_ALLOW_HOSTS`), never here.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `README.md` | file | What the tunnel is for, the quick and the named form, how to start it on a node and how to read its hostname | required |
| `fleet-mcp-tunnel.container` | file | The Quadlet for `~/.config/containers/systemd/`: cloudflared on the `fleet` network, pointed at `mcp:4002` with the loopback Host rewrite, its metrics on `127.0.0.1:4003`, the SteamOS ordering and the log-plane labels | required |

## Placement

- A second tunnelled service → its own `<service>-tunnel.container` here, with a row in this table and the `mcp-layer.md` note that explains why it is exposed.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No tunnel token, hostname or quick-tunnel URL (constitution § 25.6: quick-tunnel hostnames are unstable and are never committed).
- No `PublishPort` beyond loopback: the tunnel is the door, the node's LAN stays closed (§ 30.1).
