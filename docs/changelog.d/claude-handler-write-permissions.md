<!-- docs/changelog.d/claude-handler-write-permissions.md -->

### Fixed

- `templates/agent-context/claude.yml` (kit 0.8.0): the `@claude` mention handler's `claude` job carries `contents: write`, `pull-requests: write` and `issues: write`, so a trusted work order ends in a pull request instead of a commit stranded on the runner (bash-365/bash-365.com#116: `git push` refused with 403 for `github-actions[bot]` under `contents: read`). The top-level `permissions:` stays `contents: read`, and the trusted-author gate, exact model, dollar ceiling, ordered credential and timeout are unchanged. The 0.7.0 shape is archived as `archive/claude-0.7.0.yml`, so `tools/fanout.sh --upgrade` reaches every untouched fleet copy; the hub's own `.github/workflows/claude.yml` is the kit rendered.
