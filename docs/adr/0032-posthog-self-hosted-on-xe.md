# ADR 0032 — Self-host PostHog on the local XE server as shared fleet infrastructure for the fleet's public web surfaces

- **Status**: accepted
- **Accepted in**: https://github.com/bamr87/bamr87/pull/1376 (merged 2026-12-18 by @bamr87)
- **Date**: 2026-12-16
- **Deciders**: Amr (maintainer), who chose self-hosting on XE on a voice call, Dec 16, 2026, 5:10 PM MT, and chose on Dec 16, 2026, 7:39 PM MST to move the plan from bamr87/gitorio into bamr87/bamr87 as shared fleet infrastructure; originally recorded by the Tools agent in bamr87/gitorio (proposed ADR 0002 there, bamr87/gitorio#217), ported here by the Platform Architect agent
- **Related**: epic #1368; tasks #1369, #1370, #1371, #1372, #1373, #1374, #1375; feature `HUB-NEW:posthog-self-host-public-web`; backlog item #584; originals bamr87/gitorio#209 and bamr87/gitorio#217; constitution § 10.5 (hands off the Mac; approved deploy steps), § 22 (repository cap)
- **Tracking**: #1368

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

The fleet's public web surfaces — public sites and browser UIs such as Gitorio's browser UI, a static React app on GitHub Pages — mostly have no shared product analytics, session replay or browser error tracking. PostHog offers all three. A fit report prepared on Dec 16, 2026 recommended **PostHog Cloud** (free tier, one project) over self-hosting, because self-hosted deployments "are officially unsupported", the hobby edition allows one organization and one project, and the hobby Docker Compose stack is heavy. Amr chose **self-hosting on his local XE server** anyway, so the data stays on his own hardware, and later chose to hold the plan in the hub as **shared fleet infrastructure**, with Gitorio's browser UI as one consumer.

Facts that constrain the decision:

- **License.** PostHog is MIT ("MIT Expat") outside `ee/`; `ee/` is under the proprietary PostHog Enterprise license; the PostHog/posthog-foss mirror is pure MIT. posthog-js is "(Apache-2.0 AND MIT)". These are compatible with GPLv3 projects such as Bashcrawl as long as SDK license notices are kept.
- **Footprint.** 4 vCPU, 16 GB RAM and more than 30 GB disk; about 54 containers, including ClickHouse, PostgreSQL, Redis, Redpanda and Temporal. The installer supports Ubuntu amd64 only. There is no Kubernetes option.
- **Limits.** One organization and one project on hobby self-host; no RBAC. Across the fleet that means every public surface shares one project, separated, if at all, by properties such as host.
- **Existing stack.** XE already runs local observability: Phoenix for traces, ELK for logs, Prometheus/Grafana for metrics, all local-only by construction.
- **Security.** PostHog disclosed a breach on Dec 11, 2026 in which third-party AI provider keys sent in plain text (LLM traces, AI chats, SQL queries) were taken.

## Decision

Plan the adoption of self-hosted PostHog on XE as shared fleet infrastructure for the fleet's **public web surfaces**: web analytics, session replay and browser errors, sent with posthog-js. Gitorio's browser UI is the first candidate consumer; each further surface opts in through its own PR. This ADR records the plan; it does not deploy anything or change any app.

- Scope excludes LLM tracing / AI observability and feature flags for bot behavior. Agent and CI telemetry stays in Phoenix and ELK.
- PostHog Cloud's free tier stays optional for public sites.
- No keys, tokens, GitHub PATs, prompts or LLM traces are ever sent to PostHog.
- Static frontends stay static (for Gitorio, its constitution §2). Analytics is optional and never a required backend; each consumer app, including Gitorio's `?demo=1`, keeps working when PostHog is unreachable.
- The epic, this ADR and the planning issues stay in bamr87/bamr87. The deployable parts (Compose stack, env templates, backup scripts, rollback runbook) are planned to land in **bamr87/posthog-xe**, a proposed repo that is pending Amr's confirmation, including the § 22 repository cap, and would be added as a submodule under `projects/`.
- The work is tracked by epic #1368 and its seven sub-issues: (a) #1369 provision XE resources, (b) #1370 Docker Compose install per upstream docs, (c) #1371 networking, auth and access control, (d) #1372 posthog-js integration with license-notice compliance, (e) #1373 data-boundary rules, (f) #1374 backups and monitoring, (g) #1375 rollback plan.

## Consequences

**Positive**

- Browser analytics, replay and errors for the fleet's public web surfaces stay on Amr's own hardware, run once rather than per repo.
- Clear boundaries keep agent and CI telemetry in the existing local stack.

**Negative**

- Self-hosting is unsupported; recovery after data loss is the owner's job, so backups (#1374) matter.
- About 54 containers compete with XE's existing workloads for 16 GB+ RAM.
- One project only, with no RBAC, shared by every public surface.
- **Open risk:** fleet notes describe XE (hostname `steamdeck`) as SteamOS with rootless Podman, while the hobby installer supports Ubuntu amd64 only. Task (a) (#1369) must confirm the platform and choose a supported path, such as an Ubuntu amd64 VM on XE.
- A browser on GitHub Pages (HTTPS) can only send events to an HTTPS endpoint, so ingestion needs TLS and a reachable host (#1371).

## Alternatives considered

- **PostHog Cloud (free tier)** — recommended by the research: no servers to run, same product. Not chosen by Amr; kept optional for public sites.
- **Lighter self-hosted analytics (Umami, MIT; Plausible CE)** — much lighter for site traffic, but without session replay and error tracking in one product.
- **Keep the plan in bamr87/gitorio** — the original home; Amr chose the hub instead, because the service is shared fleet infrastructure and Gitorio is one consumer.
- **Do nothing** — keeps zero infrastructure but leaves no view of public web usage, sessions or errors.

## Supersedes / Superseded by

- Supersedes: none
- Superseded by: none
