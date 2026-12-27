### Added

- `fleet-demo.yml`: a reusable workflow that checks a repo's demo (`demo/demo.yml`), records the scenes a pull request changes in a container with no network and no credential, and uploads the result as `demo-bundle`. Advisory until the caller sets `gate: true`. The kit, `templates/demo/`, seeds the caller once a `v2` release carries this workflow ([DEMO.md](docs/DEMO.md)).
- `conformance.py`: UPS-QA-70 to UPS-QA-73, whether a repo has a demo, shows every feature and foundation in it, has recorded it in the sandbox, and keeps its documents equal to the record. All four warn until the fleet has the kit.
