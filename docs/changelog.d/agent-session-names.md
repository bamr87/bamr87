### Added

- `tools/observe_enrich.py` gives agents-observe's sessions and subagents readable names, files each session under its repo, and records the pull requests, issues and harness run it belongs to. It previews by default, journals every write and can undo a run.

### Fixed

- A session whose first prompt came with an open file from the editor is titled by the prompt, not by its repo and branch.
- With `AGENTS_OBSERVE_TEXT=0`, a session's stored name is passed on only when the hook made it, because a name can quote a prompt.
