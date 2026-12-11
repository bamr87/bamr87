---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/localloop/systemd

> The systemd user service that runs one localloop run file on the node, stoppable mid-run.

## Conventions

- The unit assumes the hub is checked out at `~/bamr87`.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `README.md` | file | Linking, starting and stopping the service | required |
| `localloop@.service` | file | `localloop@NAME` runs `targets/NAME.toml`, logging under `~/.local/state/localloop/` | required |

## Placement

- A timer for `watch`-style runs → beside the unit here, with its README line.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No unit that starts a run at boot without a person's approval (constitution § 10.5).
