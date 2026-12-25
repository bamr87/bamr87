# NEW — AI contributor attribution: a role profile, a signing key and a trace for every AI commit

- **Status:** proposed
- **Number:** NEW
- **Date:** 2026-12-25
- **Proposed by:** Grok Bot, at Amr's direction on 2026-12-25: "there needs to be a constitutional amendment governing contributions by claude code, or any AI provider that identifies, and specializes in the different development functions. meaning, there should be a different contributor profile and skill set that signs each commit. the goal is to have greater transparency in the AI contribution and motivation/skillset behind it, with traceability on the agents session." On the identity model he chose one fleet machine account with per-role SSH keys, `.github/allowed_signers` and git trailers, and then asked to "add the github app as a roadmap item."
- **Ratified by:**
- **Affects:** constitution § 37 (new); PRD and feature ids: none
- **Supersedes:** none
- **Related:** constitution § 4 (roles), § 10.8 (build, align, and reuse), § 26 (Claude Code executes; Grok bots set direction), § 36.4 (freeze); [bamr87/bamr87#1444](https://github.com/bamr87/bamr87/issues/1444) (evaluate OpenLIT on XE), [bamr87/bamr87#1412](https://github.com/bamr87/bamr87/issues/1412) (agents-observe), [bamr87/bamr87#565](https://github.com/bamr87/bamr87/issues/565) (bot identity for PR comments: fleet app vs `GITHUB_TOKEN`)

## Context

Commits made by Claude Code, and by any other AI provider, land under one human or machine identity. Git history does not say which development function produced a change (design, implementation, review, QA, docs, ops, security, research), which skill or motivation was behind it, or which agent session and trace produced it. GitHub's contributor graph and avatars show the account that pushed, not the role that did the work.

Amr asked on 2026-12-25 how the kinds and types of AI contributions can be visualized through Git and GitHub, and traced back to the agent observation, evaluation and trace. The answer this amendment sets is to join three native records on the same keys (`commit_sha`, `agent.role` and `trace_id`): the signed commit and its trailers, the GitHub pull request, and the OpenTelemetry session on XE.

## Build, align, and reuse review (§ 10.8)

| Candidate | License | Decision | Why |
| --- | --- | --- | --- |
| [KIFFCollective/agentsign](https://github.com/KIFFCollective/agentsign) | Apache-2.0 | Align | Per-agent commit email, SSH signing key and token on one GitHub machine account; `.github/allowed_signers`; a CI check that the signing key matches the agent named on the commit, plus a per-commit status. Early development (v0.1.0), so the fleet follows the pattern and does not depend on the binary. |
| `git interpret-trailers` (Git) | GPL-2.0 (Git) | Adopt | Standard trailer block. `git log --format='%(trailers)'` and `git interpret-trailers --parse` already read it. No new format. |
| W3C Trace Context (`traceparent`) and Claude Code OpenTelemetry (`CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1`, `OTEL_LOG_TOOL_DETAILS=1`, `OTEL_METRICS_INCLUDE_REPOSITORY=true`) | W3C / vendor | Align | The session already carries a trace id, and tool details can record the commit revision. The trailer stores the id, not a private URL. |
| [git-ai-project/git-ai](https://github.com/git-ai-project/git-ai) and the [Agent Trace](https://agent-trace.dev/) specification | Apache-2.0 | Align (optional) | Line-level agent, model and session attribution in Git notes (`refs/notes/ai`, `git log --show-notes=ai`). Optional; commit trailers are the required record. |
| [openlit/openlit](https://github.com/openlit/openlit) | Apache-2.0 | Align | OTel-native agent and coding-agent backend under evaluation in #1444 as the replacement for Phoenix. Dashboards join on role, skill and trace id. |
| [grafana/agento11y](https://github.com/grafana/agento11y) | Apache-2.0 | Align | Coding-agent bridge to OTLP, including Grok Build, with repository and branch tags. Fills the coding agents OpenLIT's CLI does not list. |
| Arize Phoenix (already on XE) | ELv2 | Align | Current trace backend. The same OTel attributes work there until #1444 decides otherwise. |
| A custom attribution format or a new service | — | Build | Not required. Git trailers, SSH signatures, notes and OTel already cover the join. |

## Amendment

Add constitution § 37:

> ## 37. AI contributor attribution
>
> _(amendment `ai-contributor-attribution`)_
>
> 1. **Role taxonomy** — every commit an AI provider makes (Claude Code, Codex, Grok Build, OpenCode, a local executor, or any later provider) names one development function from this provider-agnostic roster: `architect`, `implementer`, `reviewer`, `qa`, `docs`, `ops`, `security`, `researcher`. The roster changes only by amendment. A provider is recorded separately from the role, so the same role can be filled by different providers.
> 2. **Phase 1 identity and signing** — the fleet uses **one fleet machine account**. Each role has its own git identity, `<Provider> <Role> <<role>@agents.bamr87.dev>`, and its own Ed25519 SSH signing key. The public keys are listed in `.github/allowed_signers`. A CI check verifies that the key that signed the commit is the key of the role the commit declares. The human author stays the maintainer where that preserves his contribution graph; the role is named in `Co-authored-by` and in the `Agent-*` trailers. GitHub shows the shared account, so the role is read from the trailers, the signature check and the commit status, not from the avatar.
> 3. **Trailers** — a commit an AI role makes carries these trailers, written with `git interpret-trailers`:
>    - `Co-authored-by: <Provider> <Role> <<role>@agents.bamr87.dev>`
>    - `Agent-Provider: <claude-code|codex|grok-build|opencode|xe-local|…>`
>    - `Agent-Role: <role from item 1>`
>    - `Agent-Skill: <comma-separated skills>`
>    - `Agent-Session-Id: <session id>`
>    - `Agent-Trace-Id: <W3C trace id>`
>
>    Private or internal XE URLs are never written into git history. Pull request checks and the harness console resolve `Agent-Trace-Id` into a link when they display it. Line-level attribution in `refs/notes/ai` (git-ai, the Agent Trace specification) is optional and does not replace these trailers.
> 4. **Telemetry and visualization** — an agent session runs with `OTEL_RESOURCE_ATTRIBUTES` that include `agent.role` and `agent.skill`, and records `vcs.ref.head.revision` when it commits. Git (`git log`, `git shortlog`, trailers, notes), GitHub (the signature check, a pull request summary of commits and lines per role, and `role:*` labels only where those labels already exist or the maintainer has approved them) and the XE observability stack (OpenLIT or Phoenix, and Grafana) join on `commit_sha`, `agent.role` and `trace_id`, in both directions: from a commit to its session, trace and evaluation, and from a trace to its commit and pull request.
> 5. **Roadmap: per-role GitHub Apps (Phase 2)** — after Phase 1 is in place, high-visibility roles, such as `reviewer` and `ops`, may be promoted to dedicated GitHub Apps. A GitHub App gives that role its own avatar and handle on GitHub, permissions limited to that role, its own audit log, and its own API rate limit. Promotion does not change the trailer names, the role roster, the signing rule or the OTel attributes, so history written under Phase 1 stays readable. Creating an app, installing it, or granting it permissions is a settings change only the maintainer makes (§ 4). This item is a roadmap, not a requirement to create any app.
> 6. **Rollout** — Claude Code implements this after ratification (§ 26): the `prepare-commit-msg` hook, the `.github/allowed_signers` rollout, the shared CI verification and pull request summary, and the harness-console trace link. Checks are warn-only until a repository adopts them. This amendment's pull request adds none of them. Nothing on the maintainer's machines changes until he approves that deploy (§ 10.5).

§ 34 stays unused here: it is reserved by the draft Django amendment noted in amendment 0042. § 37 is the next free section after § 36.

## Roadmap

- **Phase 1 (this amendment):** one fleet machine account, per-role SSH signing keys, `.github/allowed_signers`, the `Agent-*` trailers, and OTel attributes that join the commit to the session trace.
- **Phase 2 (roadmap):** promote high-visibility roles, such as `reviewer` and `ops`, to dedicated GitHub Apps, for a distinct GitHub avatar and handle, per-role least-privilege permissions, an audit log, and an independent API rate limit. The commit trailer schema and the OTel schema stay exactly the same, so nothing written in Phase 1 breaks. Each app is created only when the maintainer decides to.

## Freeze (§ 36.4)

§ 36.4 forbids a new amendment proposal until 2027-01-31 unless `flow.freeze.allow` names it, and drift check (w) enforces that. This proposal is made during the freeze because Amr asked for it on 2026-12-25. Following the `build-align-reuse` precedent (#1437), this pull request adds the slug `ai-contributor-attribution` to `_data/fleet.yml` `flow.freeze.allow`. Merging is Amr's decision; if he would rather wait for the freeze to end, the pull request can stay open or be closed and refiled after 2027-01-31.

## Consequences

- An AI commit names the provider, the role, the skill, the session and the trace, and the role's signature can be checked against `.github/allowed_signers`.
- Git, GitHub and the XE trace and evaluation views can be sliced by role and followed back to the agent session.
- Phase 2 can give selected roles their own GitHub App avatar without a second trailer schema.
- Follow-up, after ratification and executed by Claude Code (§ 26): the `prepare-commit-msg` hook, `.github/allowed_signers`, the shared CI verification and pull request summary, and the harness-console trace link. This pull request does not add them, and it does not create labels, apps, keys or settings.
- Merging the pull request that carries this record ratifies it. An agent never approves or merges it.
