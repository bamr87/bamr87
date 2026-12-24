### Added

- `standard-ci.yml`: a `lint` job runs the repo's own `.pre-commit-config.yaml` on the files a change touches, docs-only changes included. It warns until the repo's `vars.REQUIRE_LINT` (or the `require-lint` input) is `true`, then it fails. A repo without the file is unaffected.
- `standard-ci.yml`: the `ci` job says when it ran no test at all, and fails when `vars.REQUIRE_TESTS` (or the `require-tests` input) is `true`. Before this, a repo whose code is not at the repo root passed with nothing tested.
- `templates/lint/` and `tools/fanout.sh --kit lint [--format]`: the fleet's one list of lint and format checks (UPS-QA-06, now a MUST), the same on a commit and in CI.
- `tools/conformance.py`: UPS-AGENT-16, `AGENTS.md` agrees with the merge-commit rule and names the checks (a warning during the rollout).
