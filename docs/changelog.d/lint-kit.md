### Added

- `standard-lint.yml`: a reusable workflow that runs the repo's `.pre-commit-config.yaml` on the files a change touches. `standard-ci.yml` calls it as its `lint` job, docs-only changes included; a repo with a CI of its own calls it directly. A failing hook fails a repo that carries the lint kit and warns any other.
- `standard-ci.yml`: the `ci` job says when it ran no test at all, and fails in a repo that carries the lint kit. Before this, a repo whose code is not at the repo root passed with nothing tested by this gate.
- `standard-ci.yml`: a `test-command` gets the fleet's Node or Python when only a subdirectory has a project file, and Go at the version in `go.mod`, so a repo can move its own test job into the gate.
- `templates/lint/` and `tools/fanout.sh --kit lint [--format]`: the fleet's one list of lint and format checks (UPS-QA-06, now a MUST), the same in every repo and tier, on a commit and in CI.
- `tools/conformance.py`: UPS-QA-06 compares the file with the hub's copy, UPS-QA-02 warns about ruff settings that differ from the fleet's, and UPS-AGENT-16 checks that `AGENTS.md` agrees with the merge-commit rule and names the checks.
