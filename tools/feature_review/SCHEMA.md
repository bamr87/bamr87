---
schema: "0.1"
coverage: listed
---

# SCHEMA — tools/feature_review

> The weekly feature review (`tools/dash features review`, docs/FEATURE-REVIEW.md, ADR 0030): every fleet repo's feature index and PRD validated, matched across the fleet, critiqued by capped agents, decided in bulk, and applied as roadmap and feature fragments.

## Conventions

- One module per stage; `run.py` sequences them and is the only module that writes the ledger. A stage reads its inputs and returns findings; it writes nothing.
- A finding is a plain dict (`kind`, `role`, `repo`, `title`, `proposal`, …); `ledger.finding_key` gives its stable key. A deterministic finding carries a `rule`; an agent's does not.
- Config is `_data/fleet.yml` `feature_review:`; `config.DEFAULTS` is what a missing key means, never a second source of truth. Agents name a model class, never a model.
- Every model call is `agents.run_session` (one tool-less `dash-gen ai-run`); a test passes its own runner. Nothing here writes to GitHub.
- Tests are `tools/test_feature_review.py`, offline: git on throwaway repositories, the model as a function the test supplies.

## Structure

| entry | kind | purpose | rules |
| --- | --- | --- | --- |
| `README.md` | file | What each module does and how a finding travels from a repo to the roadmap | required |
| `SCHEMA.md` | file | This file | required |
| `__init__.py` | file | Package marker | required |
| `__main__.py` | file | `python3 -m tools.feature_review` | required |
| `config.py` | file | `feature_review:` over DEFAULTS, the model classes resolved; the kinds, roles, actions, priorities and efforts | required |
| `gather.py` | file | The hub and every eligible registry repo with a checkout, each read at `origin/<branch>`: features, PRD requirements, goals and catalog, README summary, dependencies, tree, fingerprint; the radar and the roadmap per project | required |
| `validate.py` | file | The validator: one finding per repo and rule (dangling paths, status contradictions, untraced and unknown requirements, orphan requirements, unproven features, stale plans, catalog drift, no index or PRD) | required |
| `match.py` | file | The matcher: tf-idf clusters of features across repos, the capability spread, library candidates from the radar, the findings it raises with the agents off | required |
| `agents.py` | file | The critic, librarian and harmonizer: prompts, schemas, the cap trim and the capped tool-less call | required |
| `ledger.py` | file | Keys, dedupe and suppression, resolve and expiry, bulk decisions, the joined view and the week's summary with each role's acceptance | required |
| `apply.py` | file | Approved decisions as roadmap fragments (and, for a hub feature, a feature fragment) in the working tree | required |
| `report.py` | file | The week's report in Markdown | required |
| `page.py` | file | The console page's document (`review_doc`): the ledger joined with the decisions, framework-free so the published snapshot builds it without FastAPI | required |
| `run.py` | file | One pass: scan, plan, the agents, the ledger, the report; the weekly due check | required |
| `cli.py` | file | The command line: `status`, `scan`, `run`, `digest`, `list`, `show`, `decide`, `apply` | required |

## Placement

- A new validator rule → `validate.RULES` and `validate_repo`, a row in docs/FEATURE-REVIEW.md, a case in the test.
- A new agent → its prompt, parser and session in `agents.py`, its plan in `run.plan_agents`, its settings in `config.DEFAULTS` and `_data/fleet.yml`, its role in `config.ROLES`.
- A new write → `apply.py` (the working tree) only. A GitHub write is never added here: approved work leaves through the roadmap and the executors that already exist.
- Anything unrouted → propose an entry in this table first, then create it.

## Forbidden

- No write outside `_data/feature_review.yml`, `_data/feature_decisions.yml` (through `decide` and `apply`), `.fleet/feature-review/` and the fragments `apply --write` names.
- No model call with a tool, an MCP server or a credential; no literal model id.
- No secrets, no network reads.
