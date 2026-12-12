"""The feature review's settings: `_data/fleet.yml` `feature_review:` over DEFAULTS.

DEFAULTS is what a missing key means, never a second source of truth: the
fleet.yml block is the one place an operator changes a setting. Agents name a
model CLASS (`ai_models.classes`, ADR 0019), resolved here to the exact id the
class is bound to, so a provider switch is one line in fleet.yml.

Docs: docs/FEATURE-REVIEW.md.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

HUB = Path(__file__).resolve().parents[2]
SCHEMA = "feature-review/v1"
DECISIONS_SCHEMA = "feature-decisions/v1"
COST_LABEL = "API-equivalent (estimate)"
KINDS = ("validate", "critique", "suggest", "library", "harmonize", "spec")
ROLES = ("validator", "matcher", "critic", "librarian", "harmonizer")
ACTIONS = ("approve", "modify", "hold", "dismiss")
PRIORITIES = ("P0", "P1", "P2", "P3")
EFFORTS = ("S", "M", "L", "XL")

DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "weekday": 6,                 # ISO weekday a scheduled run does the week's work on or after (6 = Saturday)
    "max_age_days": 28,           # a repo's critic review is redone after this even when nothing changed
    "dedupe_jaccard": 0.6,        # an agent finding this close to an earlier one takes the earlier key
    "expire_weeks": 6,            # an agent finding nobody decided in this many weeks is set aside as expired
    "resolved_keep_weeks": 4,     # resolved and expired findings stay listed this long, then drop off
    "max_items": 12,              # items a grouped validator finding lists in full
    "run_usd": 6.0,               # the sum of the planned sessions' caps must fit this, or the lowest go
    "monthly_usd": 20.0,          # a scheduled run stops when the month's spend plus its caps would pass this
    "statuses": ["active", "maintenance", "experiment", "incubating"],
    "stale_planned_days": 120,    # a `planned` feature whose date is older than this is a stale plan
    "files": {
        "features": ["features/features.yml", "docs/features/features.yml", "_data/features.yml"],
        "prd": ["PRD.md", "docs/PRD.md"],
        "readme": ["README.md"],
    },
    "match": {
        "min_similarity": 0.34,   # tf-idf cosine for two features in different repos to be "the same capability"
        "max_clusters": 25,       # clusters handed to the harmonizer, largest first
        "max_size": 14,           # a component larger than this is split at a higher similarity
        "library_min_overlap": 3, # shared distinctive terms for a radar repo to be a library candidate for a feature
        "library_per_repo": 6,    # candidate pairs per repo handed to the librarian
    },
    "ai": {"enabled": True, "timeout_s": 420},
    "critic": {"class": "fast", "usd": 0.3, "max_turns": 2, "max_repos": 12,
               "max_critiques": 5, "max_suggestions": 3, "max_spec": 3},
    "librarian": {"class": "fast", "usd": 0.3, "max_turns": 2, "batch": 20, "max_batches": 3},
    "harmonizer": {"class": "standard", "usd": 0.75, "max_turns": 2},
    # Which declared dependency does which job: the matcher reports a capability the fleet serves with more
    # than one library. Names are matched case-insensitively against package names in the manifests.
    "capabilities": {
        "markdown": ["markdown-it", "markdown-it-py", "marked", "remark", "markdown", "mistune", "commonmarker",
                     "kramdown", "redcarpet", "python-markdown", "mdx", "showdown", "micromark"],
        "yaml": ["pyyaml", "ruamel.yaml", "js-yaml", "yaml", "psych"],
        "http-client": ["requests", "httpx", "aiohttp", "urllib3", "axios", "node-fetch", "got", "ky", "faraday",
                        "httparty"],
        "web-framework": ["fastapi", "flask", "django", "express", "koa", "hono", "sinatra", "rails", "starlette"],
        "test-runner": ["pytest", "jest", "vitest", "mocha", "rspec", "minitest", "playwright", "@playwright/test"],
        "cli-args": ["click", "typer", "argparse", "commander", "yargs", "cac", "thor", "cobra"],
        "llm-sdk": ["anthropic", "@anthropic-ai/sdk", "openai", "langchain", "langchain-core", "litellm",
                    "@langchain/core", "ai"],
        "orm": ["sqlalchemy", "django", "prisma", "drizzle-orm", "typeorm", "sequelize", "peewee", "activerecord"],
        "ui-kit": ["@mantine/core", "@mui/material", "bootstrap", "tailwindcss", "@chakra-ui/react", "bulma"],
        "search": ["lunr", "fuse.js", "flexsearch", "minisearch", "elasticsearch", "meilisearch", "whoosh"],
        "pdf": ["pypdf", "pdfplumber", "pymupdf", "pdf-lib", "pdfjs-dist", "reportlab", "prawn"],
        "ocr": ["pytesseract", "rapidocr-onnxruntime", "easyocr", "tesseract.js", "ocrmypdf"],
        "diagram": ["mermaid", "@mermaid-js/mermaid-cli", "graphviz", "d3", "cytoscape", "plantuml"],
    },
}


def _merge(base: dict, over: Any) -> dict:
    out = copy.deepcopy(base)
    if not isinstance(over, dict):
        return out
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k != "capabilities":
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_fleet(hub: Path = HUB) -> dict:
    """The fleet settings of the instance at `hub`, through the one settings framework (ADR 0021)."""
    try:
        from fleetcore import settings as fsettings           # the console and the TUI put tools/ on the path
    except ImportError:
        from tools.fleetcore import settings as fsettings     # python3 -m tools.feature_review, from the hub root
    values = fsettings.load(hub).values
    return values if isinstance(values, dict) else {}


def config(fleet: dict | None = None) -> dict:
    """The resolved settings: fleet.yml `feature_review:` over DEFAULTS, each agent's model class resolved."""
    fleet = fleet if isinstance(fleet, dict) else {}
    cfg = _merge(DEFAULTS, fleet.get("feature_review"))
    classes = ((fleet.get("ai_models") or {}).get("classes") or {}) if isinstance(fleet.get("ai_models"), dict) else {}
    for role in ("critic", "librarian", "harmonizer"):
        cls = str(cfg[role].get("class") or "")
        cfg[role]["model"] = cfg[role].get("model") or classes.get(cls)
    return cfg


def hub_repo(fleet: dict | None) -> str:
    hub = (fleet or {}).get("hub") if isinstance(fleet, dict) else None
    return str((hub or {}).get("repo") or "bamr87/bamr87")


def hub_owners(fleet: dict | None) -> list[str]:
    hub = (fleet or {}).get("hub") if isinstance(fleet, dict) else None
    owners = (hub or {}).get("owners") if isinstance(hub, dict) else None
    return [str(o) for o in owners] if isinstance(owners, list) and owners else ["bamr87"]
