### Added

- The Graph module (epic #1106). The console's **Graph** page draws the fleet graph: the kinds and how they join, a node's neighbourhood, impact and lineage, the path between two nodes and the check, with the state in the address, saved views and pins. Its workbench runs every action with its terminal and MCP twins. Three actions are new on every door (`tools/dash graph`, `/api/graph`, MCP `fleet_graph`): `report`, the change-impact report for a node or a hub file as Markdown for a pull request; `diff`, what this checkout adds to or drops from a branch, tag or commit read from git objects (nothing checked out or fetched) or from a saved export; and `export`. The terminal dash gains a Graph tab (8). Docs: `docs/FLEET-GRAPH.md`.

### Changed

- The fleet graph's settings are `_data/fleet.yml` `graph:` (model `Graph`, `tools/fleetcore/settings/models.py`): the cache, the default depth and row limit and the diff base are edited on the Config page; each check rule's severity, the surface-parity exemptions (moved from code unchanged) and the builders that run change by pull request. A caller that gives no depth or limit gets the setting: `fleet_graph`'s `depth` and `limit` now default to `0`, meaning the setting.
