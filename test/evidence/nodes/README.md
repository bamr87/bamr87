# Nodes verification

HUB-068 passed the [Nodes scenario](../../verify/scenarios/nodes.yml) at 1280×800 and 390×844 on 2027-01-01. See the [runner report](report.json) for the recorded steps.

The earlier page used “off” for a deployment setting. The [desktop](desktop-nodes-full.png) and [mobile](mobile-nodes-full.png) pages now label x870e “deployment disabled” and the enabled edge “not probed” on the static build. Declared capacity remains visible. The [desktop](desktop-overview-nodes.png) and [phone](mobile-overview-nodes.png) Overview lines agree with the Nodes page and direct the reader to a console for placement drift. Both layouts fit the viewport.

A separate loopback console showed engine availability as unknown or unavailable when its container engine could not be read. Both viewport checks passed without displaying a spurious zero CPU measurement. This test changed no node settings and performed no remote deployment.

## Historical checks

The console and terminal captures below predate the x870e naming and deployment labels. They document earlier placement and socket tests.

## A running console (the interactive pass)

`GET /api/nodes` on a console from this branch, with the operator's Docker engine and forge disabled as committed. The edge was read through `docker ps` and `docker info`, and forge was never dialled. Both viewports had no console errors and no sideways scroll.

| Image | What it shows |
| --- | --- |
| `console-desktop-nodes.png` | mac up, with 11 CPUs and 7.7 GiB in the Docker engine (the VM ceiling that motivated ADR 0003) and 16 of its 19 placed hub services running. forge is off and never probed. Drift is 0, and the placement table shows what runs now and what would change |
| `console-mobile-nodes.png` | the same at 390 wide |
| `console-desktop-overview.png` | the Overview line: mac up, forge off, a green "placement drift: 0 service(s)" |
| `console-mobile-overview.png` | the same at 390 wide |

These four images were taken before the review fix below. That console could list the edge's containers, so its zero was measured, and the page reads the same after the fix. Only the drift description now names the nodes it covers ("…whose containers were read: mac").

## A console with no Docker socket (the review fix)

The default compose console has no Docker socket. It reaches the edge, which is local, but cannot list its containers. Before the fix the document then said `drift: []`, and the page and the Overview showed a green "0 service(s)" that nothing had measured. Now `status_doc()` lists in `drift_read` the nodes whose containers were read, and sets `drift` to `null` when that list is empty. Every surface then says **not read**.

This pass ran a console from this branch with uvicorn on `127.0.0.1:4893` and `CONSOLE_AUTO_HEALTH=0`. `DOCKER_HOST` pointed at a socket that does not exist (`unix:///var/run/no-docker.sock`), so `docker ps` and `docker info` failed the way they do in the container. Playwright (`playwright-core` driving the system Chrome) took the screenshots on 2026-11-16. All nine checks passed at both widths, with no console errors. `GET /api/nodes` returned `probed: true`, `drift: null` and `drift_read: []`. The mac card had `containers: null` and its `docker_error` set.

| Image | Viewport | What it shows |
| --- | --- | --- |
| `console-nosocket-desktop-nodes.png` | 1280×800 | mac is up with "containers unread: failed to connect to the docker API …" in amber, and its capacity is not measured. The section reads "Placement drift: not read" with an info chip, "not measured: no node's containers were read". There is no green line, and the placement table has no "running now" or "what would change" columns, because nothing was read |
| `console-nosocket-mobile-nodes.png` | 390×844 | the same at phone width, with no sideways scroll |
| `console-nosocket-desktop-overview.png` | 1280×800 | the Overview's Nodes line: mac up, forge off, and an info-tone "placement drift: not read" instead of a green zero |
| `console-nosocket-mobile-overview.png` | 390×844 | the same line wrapped at phone width |

The same case is held offline by `tools/test_fleetcore_nodes.py` `test_drift_is_not_read_when_no_node_s_containers_were_read`. It stubs `docker ps` to fail on the edge, then asserts `drift is None`, `drift_read == []` and the CLI line "placement drift: not read". `tools/console/test_console.py` asserts the same over HTTP, and so do `test_fleetcore_mcp.py` for the MCP tool and `test_pages.py` for the public snapshot.

## The terminal dash

| Image | What it shows |
| --- | --- |
| `tui-docker-node-column.svg` | the Docker tab (`tools/tui/app.py`, 160×40) with the new Node column. Every container on `local` maps to `mac`. The map is read from fleet.yml and probes nothing; `tools/tui/test_app.py` `t_docker_node_column` holds `forge (off)` and `—` for an unnamed host |

Raw data: [`report.json`](report.json).
