"""
assist_briefs — what the assistant should know about the console section a person has open.

The docked assistant (web/src/assist/) is one capped, read-only Claude Code session per message, with the
`fleet` MCP server attached. Until this module its prompt named the same handful of tools on every page, so
a question asked on the PR queue, the switches or the costs started from `fleet_overview` and worked its way
over. On 2026-12-01 a session that worked the whole PR queue found the opposite pattern pays: an agent told
which harness data answers its task (the queue's groups, the CI summary comment, the structured AI review)
finished at about a third of the cost of one left to explore. And a prompt that names a tool or resource
that does not exist sends every session down a dead end (the `fleet://` resources, fixed in #1056).

So each console page has a brief here: what the section is for, the read tools that answer questions there
(in the order to try them, each with why), the hub files behind it, the console operations that act on it
(the assistant names them; it never runs one), and two or three questions people ask there. `_assist` puts
the brief of the page the message came from into the session's prompt (`section_of`, through core_refine),
and `/api/assist` serves the briefs so the dock offers the page's own questions.

test_assist_briefs.py holds the registry honest: every tool is a read tool the MCP server registers, every
file exists, every operation is in the console's allowlist, and every console page of the site's nav
(web/src/nav.ts) has a brief. Pure data and two functions: no network, no process, no write.
"""
from __future__ import annotations

import re
from typing import Any

SCHEMA = "assist-briefs/v1"
#: The longest brief block a prompt gets, so a brief cannot crowd out the question.
MAX_BLOCK_CHARS = 1600

# One brief per page. `paths` are matched as path prefixes on whole segments, the longest winning, so
# `/harnesses/health` is Health and `/projects/zer0-mistakes` is Projects. `tools` are (name, why) in the
# order to try them; `files` are hub files to Read; `ops` are console operation ids.
BRIEFS: list[dict[str, Any]] = [
    {"id": "overview", "section": "Overview", "title": "Overview", "paths": ["/overview"],
     "focus": "the fleet at a glance: what needs attention, the KPIs and how fresh each signal is",
     "tools": [("console_overview", "the console's health, the git head and each signal's age"),
               ("decision_queue", "everything waiting on the maintainer, in one call"),
               ("harness_health", "the trip wires that are tripped")],
     "ops": ["health", "prs-refresh"],
     "asks": ["What needs my attention today, in order?", "Which signals are stale, and which operation refreshes each?"]},
    {"id": "projects", "section": "Fleet", "title": "Projects", "paths": ["/projects"],
     "focus": "every registry project with its health, triage, CI and containers; a project page drills into one",
     "tools": [("fleet_status", "every project's health, triage and CI in one call"),
               ("project_detail", "one project in full"), ("fleet_inbox", "what is flagged for it")],
     "files": ["_data/projects.yml"],
     "asks": ["Which projects are red, and what is the one fix for each?", "Which projects have gone quiet, and is that a problem?"]},
    {"id": "desktop", "section": "Fleet", "title": "Desktop", "paths": ["/desktop"],
     "focus": "the bashOS desktop: every fleet app as an icon that opens in a window",
     "tools": [("fleet_apps", "every app with its live and local address")],
     "asks": ["Which apps can I open from here, and which answer right now?"]},
    {"id": "apps", "section": "Fleet", "title": "Apps", "paths": ["/apps"],
     "focus": "every fleet frontend, opened here: the live site or the local stack",
     "tools": [("fleet_apps", "every app with its live and local address and whether it can be framed")],
     "files": ["_data/ports.yml"],
     "asks": ["Which fleet frontends are down or cannot be framed?", "Which apps have a local dev stack, and which only a live site?"]},
    {"id": "inbox", "section": "Fleet", "title": "Inbox", "paths": ["/inbox"],
     "focus": "flagged issues, pull requests and failing workflows across the fleet",
     "tools": [("fleet_inbox", "the flagged items"), ("decision_queue", "which of them wait on the maintainer"),
               ("pr_queue", "the pull requests among them, by who moves each next (call it with limit=0 first)")],
     "asks": ["Triage the inbox: what needs me, what can an agent take, what can wait?",
              "Which flagged items share one cause, and what is the one fix?"]},
    {"id": "prs", "section": "Fleet", "title": "PR queue", "paths": ["/prs"],
     "focus": "every open pull request of the hub and the registry repos, who moves it next and why, and the "
              "bulk actions an agent carries out once the maintainer confirms. Gated pull requests are the maintainer's to "
              "merge on GitHub; an agent merges only an ungated one whose readiness is `ready`",
     "tools": [("pr_queue", "the queue by decision group: call it with limit=0 first, then one group's rows"),
               ("pr_detail", "one pull request in full, read live: readiness, files, threads, the AI review, the CI comment"),
               ("pr_plans", "the bulk actions waiting for a confirm"),
               ("decision_queue", "what waits on the maintainer fleet-wide")],
     "ops": ["prs-refresh", "prs-act", "prs-agent", "conflicts"],
     "asks": ["Which pull requests can I merge now, and in what order?",
              "Which failing pull requests share one cause, and what would fix it once?",
              "Which pull request is one merge away from unblocking several others?"]},
    {"id": "releases", "section": "Fleet", "title": "Releases", "paths": ["/releases"],
     "focus": "every pending release of the fleet (each open release-please pull request) compiled change by change, "
              "with its flags and the agent's review: a summary, highlights and risks that cite the changes, and a "
              "verdict. A review spends Claude budget and runs only after the maintainer confirms it",
     "tools": [("release_notes", "the pending releases: without pr a compact list, with pr one release in full"),
               ("pr_detail", "a release pull request read live: readiness, checks, threads")],
     "ops": ["releases", "releases-review"],
     "files": ["docs/RELEASE-NOTES.md"],
     "asks": ["Which pending releases are ready to ship, and which need a look first?",
              "Does each release's version bump match what its changes say?"]},
    {"id": "stars", "section": "Fleet", "title": "Stars", "paths": ["/stars"],
     "focus": "the open-source radar: the account's stars, what is rising, and what is like each fleet project",
     "tools": [("fleet_stars", "the radar's slices: review list, trending, matches per project")],
     "ops": ["stars-refresh", "stars-review"],
     "asks": ["Which starred repos should a fleet project adopt or borrow from?", "What is rising in the fleet's topics this week?"]},
    {"id": "roadmap", "section": "Fleet", "title": "Roadmap", "paths": ["/roadmap"],
     "focus": "feature specs across the fleet, each on the repo it serves",
     "tools": [("work_board", "where roadmap items sit among the open work")],
     "files": ["_data/roadmap.yml"],
     "asks": ["Which roadmap entries are ready to start, and which are blocked?", "What did the roadmap plan that no issue tracks yet?"]},
    {"id": "features", "section": "Fleet", "title": "Features", "paths": ["/features"],
     "focus": "what each repo does and what proves it: the feature index and its coverage",
     "files": ["_data/features_index.yml", "docs/features/features.yml"],
     "asks": ["Which repos have user features with no test or scenario?", "Which hub features are planned but not started?"]},
    {"id": "engagements", "section": "Fleet", "title": "Engagements", "paths": ["/engagements"],
     "focus": "projects as clients: estimates and actuals",
     "files": ["_data/engagements.yml", "_data/engagement_rates.yml"],
     "asks": ["Which engagements are over their estimate, and by how much?"]},
    {"id": "github", "section": "Fleet", "title": "GitHub", "paths": ["/github"],
     "focus": "issues, workflow runs and workflows through the console's GitHub connection",
     "tools": [("fleet_workflows", "each workflow's recent runs and failures"), ("fleet_inbox", "flagged issues and runs")],
     "asks": ["Which workflow runs failed today, and which are the same failure?"]},
    {"id": "gh-projects", "section": "Fleet", "title": "GitHub Projects", "paths": ["/gh-projects"],
     "focus": "GitHub Projects (v2) across every owner, as a table or a board, read-only",
     "tools": [("gh_projects", "every project of every owner"), ("gh_project_items", "one project's items")],
     "asks": ["Which items on the Fleet project have no Status or Priority?", "Which board items have not moved in two weeks?"]},
    {"id": "containers", "section": "Fleet", "title": "Containers", "paths": ["/containers"],
     "focus": "containers on every Docker host the console knows",
     "tools": [("fleet_docker", "every container per host, with a diagnosis per host")],
     "files": ["_data/docker.yml"],
     "asks": ["Which containers are unhealthy or restarting, and why?", "Which running containers belong to no fleet project?"]},
    {"id": "nodes", "section": "Fleet", "title": "Nodes", "paths": ["/nodes"],
     "focus": "where hub workloads run: each node's role, state, reachability, capacity and placed services",
     "tools": [("fleet_nodes", "each node and what is placed on it")],
     "asks": ["Which nodes are reachable, and what runs where?", "Is any placed service missing from its node?"]},
    {"id": "models", "section": "Fleet", "title": "Models", "paths": ["/models"],
     "focus": "the Hugging Face model plane on the x870e node (ADR 0033): every open-weight model the fleet pins by commit and digest, what the store holds and each runtime serves, each repo's model profile with its roles, candidates and scores, and the account's collections. Read from the projects/model-plane submodule; pulling, loading and evaluating stay the plane's deploy steps",
     "tools": [("model_plane", "the plane, or one repo's profile with repo=")],
     "files": ["docs/HUGGINGFACE.md", "docs/adr/0033-hugging-face-model-plane.md"],
     "asks": ["Which models does a runtime advertise that are not in the store?", "Which repos are not aligned with the plane, and what is each one's next step?",
              "Which model does law-ai load for each role, and what has been measured?"]},
    {"id": "space", "section": "Fleet", "title": "Space map", "paths": ["/space"],
     "focus": "what every repository commits, by size, type and folder, read from git, and what is worth cleaning up under the space budgets (constitution § 41): large files, heavy images, files nothing names, copies, build output, crowded folders and long source files. A finding is a question: search for the file and open it before proposing to remove it",
     "tools": [("fleet_space", "every repo on a line each, or with repo= (and path=, rule=) one repo's folders, largest files and findings"),
               ("code_search", "whether anything mentions a file before it is called unused")],
     "files": ["docs/SPACE-MAP.md", "docs/amendments/0055-space-budgets.md"],
     "asks": ["Which repos have the most to clean up, and what is it?", "Which files do several repos each keep a copy of, and where could they live once?",
              "Which folders of the hub should be split, and along which lines?"]},
    {"id": "harnesses", "section": "Harnesses", "title": "Inventory", "paths": ["/harnesses"],
     "focus": "every AI workflow in the fleet, graded against the harness standard",
     "tools": [("harness_scorecard", "the grades"), ("fleet_workflows", "one workflow's runs and findings"),
               ("workflow_lint", "the standards each workflow breaks")],
     "files": ["_data/harness_registry.yml"],
     "asks": ["Which AI workflows are off the harness standard, and what brings each back?",
              "Which harnesses are dormant or retired but still scheduled?"]},
    {"id": "harness-health", "section": "Harnesses", "title": "Health", "paths": ["/harnesses/health"],
     "focus": "the trip wires and the six-layer scorecard",
     "tools": [("harness_health", "the trip wires and why each tripped"), ("harness_scorecard", "the layers")],
     "ops": ["harness"],
     "asks": ["Which trip wires are tripped, and what clears each?", "Which layer of the scorecard is weakest, and why?"]},
    {"id": "schedules", "section": "Harnesses", "title": "Schedules", "paths": ["/schedules"],
     "focus": "every scheduled workflow: crons, caps and collisions",
     "tools": [("workflow_lines", "every workflow with its schedule and kill switch"), ("fleet_workflows", "recent runs")],
     "files": ["_data/fleet.yml"],
     "asks": ["Which schedules collide or fire on the hour?", "What runs in the next 24 hours, and what does it spend?"]},
    {"id": "agents", "section": "Harnesses", "title": "Agents", "paths": ["/agents"],
     "focus": "every loop in one record: its schedule, switches, agents, models, dollar caps, learning keys, every setting with the path it lives at, and where two copies of a value disagree (docs/ORCHESTRATION.md)",
     "tools": [("loops", "every loop and its state"), ("switches_list", "each loop's kill switch, live"),
               ("fleet_learning", "what each loop's output became"), ("fleet_graph", "what a loop feeds and needs")],
     "files": ["_data/fleet.yml", "_data/agents.yml"],
     "asks": ["Which loops have a warning, and which copy of the value is right?", "What does this loop run, on which model, and what may one run spend?"]},
    {"id": "loops", "section": "Harnesses", "title": "Loops", "paths": ["/loops"],
     "focus": "the control-plane loops: what each takes, its switch and what it landed",
     "tools": [("loops", "every loop and its state"), ("fleet_learning", "what each loop's output became"),
               ("switches_list", "each loop's kill switch")],
     "ops": ["loop-run"],
     "asks": ["Which loop is unhealthy, and what is the evidence?", "Which loops landed nothing in the last two weeks?"]},
    {"id": "switches", "section": "Harnesses", "title": "Switches", "paths": ["/switches"],
     "focus": "every loop's kill switch, live against _data/fleet.yml: drift, holds, and flips previewed then confirmed",
     "tools": [("switches_list", "every switch, live, with drift"), ("switch_preview", "what a flip would write; it writes nothing")],
     "ops": ["switches-apply"],
     "asks": ["Which loops are off, and is any switch drifting from _data/fleet.yml?", "What would flipping each drifting switch back write?"]},
    {"id": "workflows", "section": "Harnesses", "title": "Workflows", "paths": ["/workflows"],
     "focus": "every hub workflow and action: the standards, the failures classified by cause, retirement and design",
     "tools": [("fleet_workflows", "one workflow's runs, findings and failure classes"),
               ("workflow_lint", "the standards each breaks"), ("lake_runs", "the run history in the data lake")],
     "asks": ["Which workflows failed most this week, and is each the code, a setting, a quota or a flake?",
              "Which workflows break the hub's standards, and what is the fix for each?"]},
    {"id": "work", "section": "Harnesses", "title": "Work board", "paths": ["/work"],
     "focus": "every open item in the order the loops take it",
     "tools": [("work_board", "the board by lane"), ("work_item", "one item in full"), ("fleet_work", "what each loop takes next")],
     "files": ["_data/work_queue.yml"],
     "asks": ["What will the loops take next, and is that the right order?", "Which items are stuck or blocked, and why?"]},
    {"id": "sprints", "section": "Harnesses", "title": "Sprints", "paths": ["/sprints"],
     "focus": "the live expedite-sprint record: gates, phase, spend against the cap, trip wires, the retro",
     "files": ["docs/EXPEDITE-SPRINTS.md", "_data/sprints"],
     "asks": ["Where does the current sprint stand against its gates and its cap?"]},
    {"id": "deep-dive", "section": "Harnesses", "title": "Deep dive", "paths": ["/deep-dive"],
     "focus": "one repo a day, every repo once per cycle",
     "tools": [("deep_dive", "the cycle, today's repo and what each pass found")],
     "files": ["_data/deep-dive.yml"],
     "asks": ["What did the latest deep dive find, and what is still open from it?", "Which repos has this cycle not reached yet?"]},
    {"id": "refine", "section": "Harnesses", "title": "Refine", "paths": ["/refine"],
     "focus": "the harness itself: the surface check, Propose–Probe–Compose plans, evidence, the experience library, the review queue",
     "tools": [("refine_status", "the surface check and the plans"), ("refine_reviews", "previews waiting for review"),
               ("refine_library", "the lessons the context pack reads")],
     "ops": ["loop-run"],
     "asks": ["What does the surface check flag, and which lesson would fix it?", "Which loop-run previews wait for a review?"]},
    {"id": "learning", "section": "Harnesses", "title": "Learning", "paths": ["/learning"],
     "focus": "outcome learning, shadow only: what became of each loop's output, the landing estimate per loop and repo, the plan for the next slots and the replay test (docs/LEARNING.md)",
     "tools": [("fleet_learning", "each loop's outcomes, estimate, plan and replay")],
     "ops": ["learn-status", "learn-plan"],
     "asks": ["Which loop's output lands least, and on which repos?", "Does the estimate beat the loop's average in replay?"]},
    {"id": "graph", "section": "Harnesses", "title": "Graph", "paths": ["/graph"],
     "focus": "the fleet graph: what the control plane manages and how it relates — impact, lineage, paths, the surface-parity check, the change-impact report and the diff against a branch; its defaults are fleet.yml `graph:` (docs/FLEET-GRAPH.md)",
     "tools": [("fleet_graph", "summary, find, show, impact, lineage, path, check, report, diff and export")],
     "ops": ["graph-check"],
     "asks": ["What would break if this workflow stopped?", "What does this branch add to or drop from the control plane?",
              "Which surfaces does the parity check say are missing?"]},
    {"id": "costs", "section": "Spend", "title": "Costs", "paths": ["/costs"],
     "focus": "Claude spend and Actions minutes against the budget. Every figure is API-equivalent (estimate)",
     "tools": [("spend_vs_budget", "spend against each cap"), ("claude_telemetry", "tokens and cost by model and session")],
     "files": ["_data/ai_usage.yml", "_data/actions_usage.yml"],
     "asks": ["What drove spend this week against the budget?", "Which agent or workflow costs the most per useful result?"]},
    {"id": "live", "section": "Spend", "title": "Live activity", "paths": ["/live"],
     "focus": "sessions, jobs, spend, health and the deep dive, pushed every 5 seconds",
     "tools": [("live_snapshot", "the live view"), ("jobs_list", "the console's jobs"), ("sessions", "local Claude sessions")],
     "asks": ["What is running right now, and is anything stuck?"]},
    {"id": "activity", "section": "Spend", "title": "Agent activity", "paths": ["/activity"],
     "focus": "local sessions and CI agent runs, from the data lake",
     "tools": [("agent_activity", "agent runs and their outcomes"), ("sessions", "local sessions"),
               ("lake_recall", "past sessions by keyword")],
     "asks": ["What did the agents do today, and what landed?", "Which agent runs failed, and why?"]},
    {"id": "agent-sessions", "section": "Spend", "title": "Agent sessions", "paths": ["/activity/live"],
     "focus": "every agent session as agents-observe records it: title, repo, branch, state, subagents, tokens and API-equivalent cost; read-only",
     "tools": [("agent_observe_sessions", "the same rows"), ("agent_observe_session", "one session: its agents as a tree, its usage and, with links, its pull requests, run and traces"),
               ("agent_observe_waiting", "who has an open ask"), ("agent_observe_flow", "working, waiting and idle time")],
     "files": ["tools/console/agents_observe.py", "tools/console/docs/mcp-layer.md"],
     "asks": ["Which sessions need me, and what are they asking?", "Which running session costs the most, and what is it doing?"]},
    {"id": "agent-fleet", "section": "Spend", "title": "Agent fleet", "paths": ["/activity/fleet"],
     "focus": "all agent sessions of a window together: activity by repo, host, runtime, model or branch, waits, slow tools, causes of failure, and cost with how many transcripts were read; read-only",
     "tools": [("agent_observe_summary", "the totals, the causes, the cost per day, what subagents took and, with timeline, the lanes"),
               ("agent_observe_flow", "working, waiting and idle time, and slow tools"),
               ("agent_observe_sessions", "the sessions behind a row")],
     "files": ["tools/console/agents_observe.py", "tools/console/docs/mcp-layer.md"],
     "asks": ["What do tool calls fail on the most, and what would fix it?", "Which repo took the most agent time and money this week?"]},
    {"id": "traces", "section": "Observe", "title": "Traces", "paths": ["/observe/traces"],
     "focus": "the data lake and Phoenix: sessions and runs as traces",
     "tools": [("traces_query", "spans by session or run"), ("lake_status", "how fresh the lake is"), ("lake_runs", "runs")],
     "ops": ["lake-sync"],
     "asks": ["Which sessions or runs were slowest or most expensive today?"]},
    {"id": "lines", "section": "Observe", "title": "Lines", "paths": ["/observe/lines"],
     "focus": "every workflow with its provenance and kill switch",
     "tools": [("workflow_lines", "every workflow's line")],
     "asks": ["Which workflows have no kill switch or no provenance?"]},
    {"id": "logs", "section": "Observe", "title": "Logs", "paths": ["/observe/logs"],
     "focus": "the log plane (Elasticsearch and Kibana)",
     "tools": [("logs_search", "log events by query"), ("observability", "which planes are up")],
     "asks": ["What errors did the log plane see in the last hour, grouped by cause?"]},
    {"id": "metrics", "section": "Observe", "title": "Metrics", "paths": ["/observe/metrics"],
     "focus": "the metrics plane (Prometheus and Grafana)",
     "tools": [("prom_query", "a PromQL query"), ("claude_telemetry", "Claude Code's own metrics"), ("observability", "the planes")],
     "asks": ["How did token use and cost move today?"]},
    {"id": "xe", "section": "Observe", "title": "xe", "paths": ["/xe"],
     "focus": "the x870e node metered like a cloud: an hourly capacity bill and a per-service replacement bill at AWS, Azure and GCP list prices (alternatives, never summed), and the local model's tokens as electricity and at Anthropic, OpenAI and xAI list rates. Every figure is an estimate read on this machine and never published",
     "tools": [("observability", "which planes are up")],
     "files": ["tools/xe_meter/prices.json", "tools/xe_meter/README.md"],
     "asks": ["What would this hour of the node cost on each cloud, and which container drives it?", "What would today's local tokens have cost at API list prices?"]},
    {"id": "code-index", "section": "Observe", "title": "Code index", "paths": ["/observe/index"],
     "focus": "semantic search over the worktree, and how much of each project the index covers",
     "tools": [("code_search", "semantic search"), ("index_coverage", "chunks per project")],
     "asks": ["Which projects are missing from the code index, or stale in it?"]},
    {"id": "content", "section": "Content", "title": "Content sites", "paths": ["/content"],
     "focus": "the content atlas and the editorial plan of the fleet's sites",
     "files": ["_data/editorial.yml", "_data/writing.yml", "docs/CONTENT-ATLAS.md"],
     "ops": ["content-sync", "content-writing"],
     "asks": ["Which editorial directives are approved but not filed yet?", "Which site has gone quiet the longest?",
              "Which publication on the Writing page has the oldest latest article?"]},
    {"id": "voices", "section": "Content", "title": "Voices", "paths": ["/voices"],
     "focus": "the fleet voice model: edit, preview, file as a draft pull request",
     "files": ["_data/voices"],
     "asks": ["Which voices exist, and where is each one used?"]},
    {"id": "jobs", "section": "Operate", "title": "Jobs", "paths": ["/jobs"],
     "focus": "every console job with its live log; a job page is one job",
     "tools": [("console_jobs", "the jobs, newest first"), ("console_job_log", "one job's log")],
     "asks": ["Which jobs failed today, and why?", "Explain the last failed job and what would fix it."]},
    {"id": "ops", "section": "Operate", "title": "Operations", "paths": ["/ops"],
     "focus": "the allowlisted operations a job can run, and what each writes",
     "tools": [("console_ops", "every operation, its parameters and whether it writes remotely or spends")],
     "asks": ["Which operations write to GitHub or spend, and what gates each?", "Which operation clears today's red?"]},
    {"id": "toolbox", "section": "Operate", "title": "Toolbox", "paths": ["/toolbox"],
     "focus": "the scripts, skills and kits the hub provides",
     "files": ["CATALOG.md", "_data/skills.yml", "_data/templates.yml"],
     "asks": ["Which hub tool or skill fits the task on my screen?", "Which kits are behind in the fleet, and which fan-out brings them up?"]},
    {"id": "docs", "section": "Operate", "title": "Docs", "paths": ["/documentation"],
     "focus": "all of the hub's technical documentation, read in the page, and its API reference generated from the source (the Python API by Sphinx, the HTTP API from the console's OpenAPI document)",
     "tools": [("code_search", "finds the document, or the code, that covers a concept")],
     "files": ["docs/README.md", "AGENTS.md", "docs/constitution.md", "tools/apidocs/README.md"],
     "asks": ["Which document explains what I am looking at, and what does it say?", "Summarise this document and the decisions it depends on."]},
    {"id": "terminal", "section": "Operate", "title": "Terminal", "paths": ["/terminal"],
     "focus": "the terminal dash, in the page",
     "files": ["docs/TERMINAL-FRAMEWORK.md"],
     "asks": ["Which terminal dash keys and views answer what I am looking for?"]},
    {"id": "langchain", "section": "Operate", "title": "LangChain", "paths": ["/langchain"],
     "focus": "the local LangChain agent: a LangGraph agent on the node's pinned model, and its LangGraph server's chat",
     "files": ["docs/adr/0024-langchain-in-the-harness.md", "templates/langchain/README.md"],
     "asks": ["Which model does the local agent run on, and is its LangGraph server up?"]},
    {"id": "assist", "section": "Operate", "title": "Assist", "paths": ["/assist"],
     "focus": "the assistant itself: its configuration, and what its sessions did",
     "tools": [("assist_activity", "the assistant's messages and what it did on pages")],
     "asks": ["What did the assistant do on pages this week, and what did it cost?"]},
    {"id": "config", "section": "Settings", "title": "Config", "paths": ["/config"],
     "focus": "_data/fleet.yml, block by block: the control plane's settings",
     "files": ["_data/fleet.yml"],
     "asks": ["Which caps and budgets are closest to their limit?", "What does the block open on this page control?"]},
    {"id": "auth", "section": "Settings", "title": "Credentials", "paths": ["/auth"],
     "focus": "tokens, the gh login and rotation. Never read or repeat a secret's value",
     "files": ["_data/token_rotation.yml", "docs/TOKEN-ROTATION.md"],
     "asks": ["Which credentials are oldest or closest to expiry, and what rotates each?"]},
    {"id": "connect", "section": "Settings", "title": "Connect", "paths": ["/connect"],
     "focus": "giving the public page GitHub, or a running console",
     "files": ["docs/CONSOLE-PAGES.md"],
     "asks": ["What does connecting this page to a console let it do, and what does it never do?"]},
]


_PATH_RX = re.compile(r"(?:^|[\s(])(/[^\s)?#]*)")


def _path_of(context: str) -> str:
    """The first path in a context: the dock sends "/prs?pr=o/r%231 — PR queue · Harness Console", the eval
    set writes "Harnesses · Health (/harnesses/health)"."""
    m = _PATH_RX.search(str(context or ""))
    return (m.group(1).rstrip("/") or "/") if m else ""


def brief_for(context_or_path: str) -> dict[str, Any] | None:
    """The brief of the page a context or path names: path prefixes on whole segments, the longest winning."""
    path = _path_of(context_or_path)
    best, length = None, -1
    for b in BRIEFS:
        for p in b["paths"]:
            if (path == p or path.startswith(p + "/")) and len(p) > length:
                best, length = b, len(p)
    return best


def section_of(context: str) -> str:
    """The prompt's THIS SECTION block for the page a message came from."""
    b = brief_for(context)
    if b is None:
        return ("No section brief covers this page: start with the tools under HOW TO WORK, and read the page "
                "if one is attached.")
    where = b["title"] if b["title"] == b["section"] else f"{b['title']} ({b['section']})"
    lines = [f"The person is on {where}: {b['focus']}."]
    if b.get("tools"):
        lines.append("Start with these tools, in this order: "
                     + "; ".join(f"`{name}` ({why})" for name, why in b["tools"]) + ".")
    if b.get("files"):
        lines.append("Hub files behind this page: " + ", ".join(f"`{f}`" for f in b["files"]) + ".")
    if b.get("ops"):
        lines.append("Console operations that act here (name one when an action is warranted; you cannot run it): "
                     + ", ".join(f"`{o}`" for o in b["ops"]) + ".")
    return "\n".join(lines)[:MAX_BLOCK_CHARS]


def document() -> dict[str, Any]:
    """What the dock needs to offer each page's own questions: no prompt text, only titles, paths and asks."""
    return {"schema": SCHEMA, "briefs": [{k: b.get(k) for k in ("id", "section", "title", "paths")}
                                         | {"asks": list(b.get("asks") or [])} for b in BRIEFS]}
