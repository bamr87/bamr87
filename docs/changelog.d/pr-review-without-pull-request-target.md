### Changed

- `pr-ai-review.yml` (reusable): the AI review runs on `pull_request`, no longer on `pull_request_target`, which GitHub refuses on a public repository that has no Actions policy allowing it (enforced 2026-12-02). Every checkout names its ref (the hub's tooling at the default branch or `hub-ref`, the pull request's base commit for the reviewer), so the pull request is still never checked out. The posting pass believes a `pull_request` run only when the pull request left `pr-ai-review.yml` as its base branch has it; a fork's pull request, whose run gets no secret, gets one line saying a maintainer reviews it from a terminal.
- `pr-review.yml` (reusable): the hub's copy no longer triggers on `pull_request_target`. The `readiness` job stays for a kit 0.4.0 stub in a repository whose policy still allows that event.
- Kit `pr-review` 0.5.0: the stub drops its `pull_request_target` trigger, and a second file, `pr-events.yml`, takes the same eight pull-request events on `pull_request` with one job that does nothing and holds no token; `pr-review.yml` runs when it finishes. It seeds against the current `v2`.

### Fixed

- The hub's AI review and the pull-request half of merge readiness start again: since 2026-12-03 every `pull_request_target` run ended `startup_failure` with no job.
- The CI-failure comment names GitHub's `pull_request_target` policy when a refused run is one of that event, where it used to suggest a missing `uses:` reference.
