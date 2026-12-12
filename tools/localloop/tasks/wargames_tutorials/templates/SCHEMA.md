---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/localloop/tasks/wargames_tutorials/templates

> The lab templates: hand-written, verified labs with options, chosen by a page's study-guide topics (docs/TEMPLATES.md).

## Conventions

- Every option of every template passes `selftest` in the lab before it is committed, and its purpose notes are true of every option's output.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `*.toml` | pattern | One family's templates: `shell`, `web`, `binary`, `crypto`, `vm` |  |

## Placement

- New template → the file of its first family, then `selftest --template ID`.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No template that builds an exploit, a payload, an injection, a crash, a shell or a change of user (docs/SAFETY.md).
