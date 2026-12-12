---
schema: '0.1'
coverage: listed
---

# SCHEMA — .agents

> A byte-identical mirror of `.claude/skills/` for agent hosts that read `.agents/skills` instead of `.claude/` (Codex, OpenCode-based hosts). `.claude/skills/` is the one skills root; drift check (v) in `tools/check-drift.sh` holds this copy equal.

## Structure

| entry | kind | purpose | rules |
|---|---|---|---|
| `SCHEMA.md` | file | This contract | required |
| `skills/` | dir | The mirror of `../.claude/skills/`: one directory per skill (`SKILL.md` plus any supporting files) | required terminal generated |

## Placement

- A new or changed skill goes in `../.claude/skills/`, never here. Copy it over with `rsync -a --checksum --delete .claude/skills/ .agents/skills/` from the repo root. Do not add a second skills root.

## Forbidden

- No credentials, tokens, or machine-local paths that are not already public.
