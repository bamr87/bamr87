### Added

- The Harness Console, the terminal dash and the fleet MCP server show the instance `FLEET_HOME` names (ADR 0011 decision 1, `tools/fleetcore/instance.py`): its registry, snapshots, identity and pages, `fleet.yml` as the framework's defaults plus its overlay, and GitHub writes only for repositories under its `hub.owners`. `GET /api/instance` reports it. Operations that run `tools/dash` are refused with 403 under another instance until their tools accept one (phase P2). Without `FLEET_HOME` nothing changes.
