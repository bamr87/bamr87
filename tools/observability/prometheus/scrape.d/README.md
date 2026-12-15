# scrape.d — the hub's empty node slot

> What the base `docker-compose.yml` mounts at `/etc/prometheus/scrape.d`: nothing but this file, so Prometheus's `scrape_config_files` glob matches no file on a bench with no node, and a node's overlay replaces the mount with its own directory under [`../nodes/`](../nodes/x870e/node.yml).

No `*.yml` belongs here. A scrape job for a node goes in `../nodes/<node>/`, its ports go in `_data/ports.yml` `nodes:`, and `compose/<node>.yml` mounts that directory over this one (`docs/OBSERVABILITY.md`, "A node's metrics").
