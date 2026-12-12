### Added

- `standard-ci.yml` input `lint` (`report` by default, `gate`, `off`): runs the caller's pre-commit hooks on the files a pull request changes when the repo has a `.pre-commit-config.yaml`. In `report` a failing hook never fails the job.
- Kit `lint` (`tools/fanout.sh --kit lint`): seeds `.pre-commit-config.yaml` and the Prettier, markdownlint, yamllint and Ruff configs (UPS-QA-01..06, docs/LINTING.md).

### Changed

- UPS-QA-01: Prettier formats JS, TS, CSS and JSON only; it no longer formats Markdown or YAML. UPS-QA-02: the hub's black and flake8 hooks are retired for Ruff.
