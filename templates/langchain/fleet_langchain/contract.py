"""The fleet's AI contract for LangChain, as plain data and pure functions.

Everything a call must satisfy before it reaches a model lives here, with no
LangChain import, so the hub's own test suite (stdlib only) holds it:

- the model is an exact id from `ai_models.allowed` (constitution § 13.3), named
  by configuration, never chosen in code (UPS-OPS-16, ADR 0019);
- a local model is pinned by tag and digest, and the digest the server reports
  is checked before the model is used (§ 30.3);
- Claude is reached with the credential order the repo's CLAUDE_AUTH_ORDER
  names, OAuth by default: an API key in the environment is hidden from the
  Claude Code CLI unless that order allows it (`ai_auth` in _data/fleet.yml);
- every call carries a dollar cap, a turn cap and an output-token cap;
- every call, a failed one too, leaves one run record in the AI ledger's field
  names, its cost labelled API-equivalent (estimate) (§ 10.7, § 29.2), and a
  local model's run says `cost_source: local`, never summed with API figures
  (§ 30.4);
- FLEET_LLM_ENABLED=false stops every call (§ 17).

The model ids themselves are data (`fleet_models.json`, a snapshot of
`ai_models` that the hub's test_langchain_kit.py holds equal to _data/fleet.yml);
the hub passes its live `ai_models` instead of the snapshot.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

try:
    import fcntl
except ImportError:   # Windows
    fcntl = None

KIT_VERSION = "0.1.0"
COST_LABEL = "API-equivalent (estimate)"

TIER_CLAUDE = "claude_code"   # Claude through the Claude Code CLI (claude-agent-sdk): OAuth, a capped one-shot session
TIER_API = "api"              # Claude through langchain-anthropic: an API key, only when CLAUDE_AUTH_ORDER allows one
TIER_LOCAL = "local"          # the node's pinned local model through Ollama (langchain-ollama): $0 metered
TIERS = (TIER_CLAUDE, TIER_API, TIER_LOCAL)
DEFAULT_CHAIN = (TIER_CLAUDE, TIER_LOCAL)
AUTH_METHODS = ("oauth", "api_key")
DEFAULT_AUTH_ORDER = ("oauth",)       # _data/fleet.yml ai_auth.default since 2026-11-15

DEFAULT_MAX_BUDGET_USD = 0.50
DEFAULT_MAX_TURNS = 2
DEFAULT_MAX_TOKENS = 4096
DEFAULT_TIMEOUT_S = 300.0

API_KEY_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
OAUTH_VAR = "CLAUDE_CODE_OAUTH_TOKEN"
#: the ledger's outcome words (.github/scripts/dash-gen/README.md, run-record schema)
OUTCOMES = ("ok", "budget_hit", "max_turns", "usage_limit", "credential_rejected", "agent_error",
            "unparseable", "timeout", "interrupted", "startup_failed", "refused")
COST_SOURCES = ("reported", "estimated", "no-spend", "tokens", "local")

log = logging.getLogger("fleet_langchain.runs")
#: a run record is the per-call usage line UPS-OPS-16 requires, so it is not left to the root logger's
#: WARNING default: an app that configures nothing still passes it to whatever handler it adds
log.setLevel(logging.INFO)


class FleetLLMError(RuntimeError):
    """A call that ended without an answer. `record` is its run record, written already."""

    def __init__(self, message: str, *, outcome: str = "agent_error", record: dict | None = None):
        super().__init__(message)
        self.outcome = outcome
        self.record = record


class ContractError(FleetLLMError):
    """A call the contract refused before any model was reached: nothing was spent."""

    def __init__(self, message: str, *, outcome: str = "refused"):
        super().__init__(message, outcome=outcome)


class LLMDisabled(ContractError):
    """FLEET_LLM_ENABLED is false: the kill switch is off."""


class NoTierAvailable(ContractError):
    """No tier of the chain can serve a call; the message says why each could not."""


# ----------------------------------------------------------------------------- the models (data, not code)

@dataclass(frozen=True)
class LocalModel:
    name: str
    tag: str
    digest: str
    endpoint: str
    context: int
    output: int


def packaged_models() -> dict:
    """The snapshot of `ai_models` this kit was released with."""
    return json.loads(resources.files("fleet_langchain").joinpath("fleet_models.json").read_text(encoding="utf-8"))


def models_from(ai_models: Mapping[str, Any] | None = None) -> dict:
    """`ai_models` as the kit reads it: the hub's live block when given, else the packaged snapshot.
    Accepts the full `_data/fleet.yml` block (extra keys such as `weights` or `evals` are ignored)."""
    data = dict(ai_models) if ai_models is not None else packaged_models()
    allowed = data.get("allowed") or {}
    return {
        "allowed": {"anthropic": [str(m) for m in allowed.get("anthropic") or []],
                    "local": [str(m) for m in allowed.get("local") or []]},
        "local": {str(name): dict(spec) for name, spec in (data.get("local") or {}).items()},
    }


def local_model(name: str, models: Mapping[str, Any]) -> LocalModel:
    if name not in models["allowed"]["local"]:
        raise ContractError(f"local model {name!r} is not in ai_models.allowed.local "
                            f"({', '.join(models['allowed']['local']) or 'none'}) — constitution § 30.3")
    spec = models["local"].get(name)
    if not spec or not spec.get("tag") or not spec.get("digest"):
        raise ContractError(f"local model {name!r} has no pinned tag and digest in ai_models.local — § 30.3")
    return LocalModel(name=name, tag=str(spec["tag"]), digest=str(spec["digest"]),
                      endpoint=str(spec.get("endpoint") or "http://127.0.0.1:11434"),
                      context=int(spec.get("context") or 8192), output=int(spec.get("output") or 2048))


def check_model(model: str | None, models: Mapping[str, Any]) -> str:
    """The exact allowed Anthropic id `model` names (an `anthropic/` prefix is accepted), or ContractError."""
    if not model:
        raise ContractError("no Claude model is named: set FLEET_LLM_MODEL (or pass model=) to an id from "
                            "ai_models.allowed.anthropic — UPS-OPS-16 names the model in config, never in code")
    name = model.split("/", 1)[1] if model.startswith("anthropic/") else model
    allowed = models["allowed"]["anthropic"]
    if name not in allowed:
        raise ContractError(f"model {model!r} is not in ai_models.allowed.anthropic ({', '.join(allowed)}) — "
                            "constitution § 13.3 allows exact pinned ids only")
    return name


# ----------------------------------------------------------------------------- settings

@dataclass(frozen=True)
class Settings:
    """One call site's configuration, resolved from arguments, then the environment, then the defaults."""
    model: str | None
    local_model: str
    chain: tuple[str, ...]
    auth_order: tuple[str, ...]
    max_budget_usd: float
    max_turns: int
    max_tokens: int
    timeout_s: float
    ollama_url: str
    source: str
    call_site: str
    run_log: str | None
    enabled: bool
    models: dict = field(repr=False, compare=False, default_factory=dict)


def _split(value: str | Iterable[str] | None) -> tuple[str, ...]:
    if value is None:
        return ()
    items = value.split(",") if isinstance(value, str) else list(value)
    out: list[str] = []
    for item in items:
        item = str(item).strip()
        if item and item not in out:
            out.append(item)
    return tuple(out)


def _number(raw: Any, name: str, kind: type, minimum: float):
    try:
        value = kind(raw)
    except (TypeError, ValueError):
        raise ContractError(f"{name} must be a number, not {raw!r}") from None
    if value < minimum:
        raise ContractError(f"{name} must be at least {minimum}, not {value}")
    return value


def enabled(env: Mapping[str, str]) -> bool:
    """The kill switch: on unless FLEET_LLM_ENABLED is `false` (the fleet's `!= 'false'` semantics)."""
    return str(env.get("FLEET_LLM_ENABLED", "")).strip().lower() != "false"


def settings(env: Mapping[str, str] | None = None, *, ai_models: Mapping[str, Any] | None = None,
             **overrides: Any) -> Settings:
    """Resolve one call site's settings. Keyword overrides win over FLEET_LLM_* variables, which win over
    the defaults. Raises ContractError for anything the contract does not allow."""
    env = os.environ if env is None else env
    models = models_from(ai_models)

    def pick(key: str, var: str, default: Any = None) -> Any:
        value = overrides.get(key)
        if value is None or value == "":
            value = env.get(var) or default
        return value

    model = pick("model", "FLEET_LLM_MODEL")
    local = pick("local_model", "FLEET_LLM_LOCAL_MODEL", (models["allowed"]["local"] or [""])[0])
    chain = _split(pick("chain", "FLEET_LLM_CHAIN")) or DEFAULT_CHAIN
    unknown = [t for t in chain if t not in TIERS]
    if unknown:
        raise ContractError(f"unknown tier(s) {', '.join(unknown)} in the chain; the tiers are {', '.join(TIERS)}")
    order = _split(pick("auth_order", "CLAUDE_AUTH_ORDER")) or DEFAULT_AUTH_ORDER
    bad = [m for m in order if m not in AUTH_METHODS]
    if bad:
        raise ContractError(f"unknown auth method(s) {', '.join(bad)} in CLAUDE_AUTH_ORDER; "
                            f"the methods are {', '.join(AUTH_METHODS)}")
    local_spec = models["local"].get(local) or {}
    return Settings(
        model=check_model(model, models) if model else None,
        local_model=str(local),
        chain=chain,
        auth_order=order,
        max_budget_usd=_number(pick("max_budget_usd", "FLEET_LLM_MAX_BUDGET_USD", DEFAULT_MAX_BUDGET_USD),
                               "FLEET_LLM_MAX_BUDGET_USD", float, 0.01),
        max_turns=_number(pick("max_turns", "FLEET_LLM_MAX_TURNS", DEFAULT_MAX_TURNS), "FLEET_LLM_MAX_TURNS", int, 1),
        max_tokens=_number(pick("max_tokens", "FLEET_LLM_MAX_TOKENS", DEFAULT_MAX_TOKENS),
                           "FLEET_LLM_MAX_TOKENS", int, 1),
        timeout_s=_number(pick("timeout_s", "FLEET_LLM_TIMEOUT_S", DEFAULT_TIMEOUT_S), "FLEET_LLM_TIMEOUT_S", float, 1),
        ollama_url=str(pick("ollama_url", "FLEET_OLLAMA_URL", env.get("OLLAMA_URL") or local_spec.get("endpoint")
                            or "http://127.0.0.1:11434")),
        source=str(pick("source", "FLEET_LLM_SOURCE", "fleet-langchain")),
        call_site=str(pick("call_site", "FLEET_LLM_CALL_SITE", "app")),
        run_log=pick("run_log", "FLEET_LLM_RUN_LOG") or None,
        enabled=enabled(env) if overrides.get("enabled") is None else bool(overrides["enabled"]),
        models=models,
    )


def check_enabled(s: Settings) -> None:
    if not s.enabled:
        raise LLMDisabled("FLEET_LLM_ENABLED is false: the kill switch is off, no model is called (§ 17)")


# ----------------------------------------------------------------------------- Claude: auth and the session's options

def claude_env(s: Settings, env: Mapping[str, str]) -> tuple[dict[str, str], str]:
    """The variables a Claude Code session is started with over the inherited environment, and the auth method
    chosen by CLAUDE_AUTH_ORDER. Under `oauth` every API-key variable is set empty, because the CLI prefers a
    key it can see over the OAuth login; under `api_key` the key is left as it is. The values never leave this
    dict: nothing here is logged."""
    out = {"CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(s.max_tokens)}
    has_key = any(env.get(v) for v in API_KEY_VARS)
    for method in s.auth_order:
        if method == "oauth":
            out.update({v: "" for v in API_KEY_VARS})
            return out, "oauth"
        if method == "api_key" and has_key:
            return out, "api_key"
    raise ContractError("CLAUDE_AUTH_ORDER names no method this process can use "
                        f"(order: {', '.join(s.auth_order)}; no API key is set)")


#: a one-shot completion never gets a tool: no built-in tool (`--tools ""`), no MCP server, no settings,
#: CLAUDE.md or hooks from the filesystem (`--setting-sources=`), so an app's AGENTS.md is never in the prompt
SESSION_ISOLATION = {"tools": [], "setting_sources": [], "mcp_servers": {}, "strict_mcp_config": True}
NO_TOOLS_NOTE = "You have no tools in this context. Answer directly, in one message."


def claude_options(s: Settings, model: str, system: str | None, env_overrides: Mapping[str, str]) -> dict:
    """The keyword arguments for claude_agent_sdk.ClaudeAgentOptions: the session's caps and its isolation."""
    prompt = f"{system}\n\n{NO_TOOLS_NOTE}" if system else NO_TOOLS_NOTE
    return {**SESSION_ISOLATION, "model": model, "system_prompt": prompt, "max_turns": s.max_turns,
            "max_budget_usd": s.max_budget_usd, "env": dict(env_overrides)}


def outcome_of(subtype: str | None, is_error: bool, api_error_status: int | None = None) -> str:
    """A Claude Code result record's outcome, in the ledger's words."""
    if subtype == "success" and not is_error:
        return "ok"
    if subtype == "error_max_budget_usd":
        return "budget_hit"
    if subtype == "error_max_turns":
        return "max_turns"
    if api_error_status in (401, 403):
        return "credential_rejected"
    if api_error_status == 429:
        return "usage_limit"
    return "agent_error"


# ----------------------------------------------------------------------------- messages

def fold_messages(turns: Iterable[tuple[str, str]]) -> tuple[str | None, str]:
    """(role, text) pairs, in LangChain's message types, folded into (system, prompt) for a one-shot session:
    system messages become the system prompt, one remaining turn passes through as it is, and a longer
    conversation is rendered as a labelled transcript rather than silently dropped."""
    system: list[str] = []
    rest: list[tuple[str, str]] = []
    for role, text in turns:
        if not text:
            continue
        if role == "system":
            system.append(text)
        else:
            rest.append(({"ai": "Assistant", "human": "User", "tool": "Tool"}.get(role, role.title()), text))
    prompt = rest[0][1] if len(rest) == 1 else "\n\n".join(f"{who}: {text}" for who, text in rest)
    return ("\n\n".join(system) or None), prompt


def text_of(content: Any) -> str:
    """The plain text of a LangChain message's content, whatever its shape."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p if isinstance(p, str) else str(p.get("text", "")) if isinstance(p, dict) else ""
                       for p in content)
    return "" if content is None else str(content)


# ----------------------------------------------------------------------------- the local model

def _get_json(url: str, timeout: float) -> Any:
    with urllib.request.urlopen(url, timeout=timeout) as resp:   # noqa: S310 - the operator's own Ollama
        return json.loads(resp.read().decode("utf-8"))


def _hex(digest: str | None) -> str:
    return str(digest or "").split(":", 1)[-1].strip().lower()


#: where a node's model server may be reached from: its loopback, or the node's own container network (the
#: `ollama` service on the `fleet` network, the host gateway from a container) — never a LAN address (§ 30.1)
NODE_LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1", "ollama", "host.docker.internal", "host.containers.internal")


def node_local(url: str) -> bool:
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and (parts.hostname or "") in NODE_LOCAL_HOSTS


def local_status(m: LocalModel, url: str, *, timeout: float = 2.0,
                 fetch: Callable[[str, float], Any] = _get_json) -> tuple[bool, str]:
    """Whether the Ollama at `url` serves `m` at its pinned digest (§ 30.3), and why not. A URL off the node
    is refused before anything is sent to it (§ 30.1)."""
    if not node_local(url):
        return False, (f"{url} is not on this node: a local model is reached on loopback or the node's own "
                       f"container network ({', '.join(NODE_LOCAL_HOSTS)}), never over the LAN (§ 30.1)")
    try:
        tags = fetch(url.rstrip("/") + "/api/tags", timeout)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return False, f"no Ollama answered at {url} ({exc.__class__.__name__})"
    for row in (tags or {}).get("models") or []:
        if m.tag in (row.get("name"), row.get("model")):
            served, pinned = _hex(row.get("digest")), _hex(m.digest)
            if served == pinned:
                return True, f"{m.tag} at {url}, digest {pinned[:12]} as pinned"
            return False, (f"{m.tag} at {url} serves digest {served[:12] or '?'}, not the pinned {pinned[:12]}: "
                           "re-pull it, or re-pin ai_models.local through a gated change (§ 30.3)")
    return False, f"{m.tag} is not served at {url}"


def _post_json(url: str, body: dict, timeout: float) -> Any:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:   # noqa: S310 - the operator's own Ollama
        return json.loads(resp.read().decode("utf-8"))


def local_capabilities(m: LocalModel, url: str, *, timeout: float = 2.0,
                       post: Callable[[str, dict, float], Any] = _post_json) -> list[str] | None:
    """What the served model can take (Ollama /api/show `capabilities`: completion, tools, thinking, vision…),
    or None when the server does not say. A caller offers image or PDF input only when `vision` is listed."""
    if not node_local(url):
        return None
    try:
        shown = post(url.rstrip("/") + "/api/show", {"model": m.tag}, timeout)
    except (urllib.error.URLError, OSError, ValueError):
        return None
    caps = (shown or {}).get("capabilities")
    return [str(c) for c in caps] if isinstance(caps, list) else None


# ----------------------------------------------------------------------------- run records

def usage_of(raw: Mapping[str, Any] | None, turns: int | None = None) -> dict:
    """A usage block in the ledger's shape from Claude's or LangChain's token counts."""
    raw = raw or {}

    def n(*keys: str) -> int:
        for k in keys:
            v = raw.get(k)
            if isinstance(v, int) and not isinstance(v, bool):
                return v
        return 0

    details = raw.get("input_token_details") if isinstance(raw.get("input_token_details"), dict) else {}
    return {"input": n("input_tokens", "input"), "output": n("output_tokens", "output"),
            "cache_write": n("cache_creation_input_tokens", "cache_write") or int(details.get("cache_creation") or 0),
            "cache_read": n("cache_read_input_tokens", "cache_read") or int(details.get("cache_read") or 0),
            "turns": turns if turns is not None else (1 if raw else 0)}


def run_record(s: Settings, *, tier: str, model: str | None, outcome: str, cost_usd: float | None,
               cost_source: str, usage: Mapping[str, Any] | None = None, session_id: str | None = None,
               auth_method: str | None = None, started: float | None = None, error: str | None = None,
               extra: Mapping[str, Any] | None = None) -> dict:
    """One run record in the AI ledger's field names (.github/scripts/dash-gen/README.md#run-record-schema),
    plus `tier`, `cost_label` and `kit`. It holds counts, never a prompt, an answer or a credential."""
    if outcome not in OUTCOMES:
        raise ValueError(f"unknown outcome {outcome!r}")
    if cost_source not in COST_SOURCES:
        raise ValueError(f"unknown cost_source {cost_source!r}")
    cap = s.max_budget_usd if tier != TIER_LOCAL else 0.0
    record = {
        "timestamp": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "machine": socket.gethostname().split(".")[0],
        "source": s.source, "call_site": s.call_site, "origin": "app", "tier": tier,
        "session_id": session_id, "model": model, "models": [model] if model else [],
        "usage": usage_of(usage) if usage is None or "input" not in usage else dict(usage),
        "total_cost_usd": None if cost_usd is None else round(float(cost_usd), 6),
        "cost_source": cost_source, "cost_label": COST_LABEL, "cap_usd": cap,
        "outcome": outcome, "auth_method": auth_method,
        "duration_s": round(time.monotonic() - started, 3) if started is not None else None,
        "kit": f"fleet-langchain {KIT_VERSION}",
    }
    if error:
        record["error"] = " ".join(str(error).split())[:300]
    if extra:
        record.update({k: v for k, v in extra.items() if k not in record})
    return record


def emit(record: dict, run_log: str | None) -> None:
    """Write one run record: a log line on `fleet_langchain.runs` (the record under `extra["fleet_run"]`, so a
    JSON log formatter ships it), and, when FLEET_LLM_RUN_LOG names a file, one JSON line appended to it under
    an exclusive lock. A record that cannot be written is logged as a warning, never raised: the answer stands."""
    usage = record.get("usage") or {}
    cost = record.get("total_cost_usd")
    log.info("llm_call tier=%s model=%s outcome=%s in=%s out=%s cost=%s (%s)", record.get("tier"),
             record.get("model"), record.get("outcome"), usage.get("input"), usage.get("output"),
             "?" if cost is None else f"${cost:.4f}", record.get("cost_source"), extra={"fleet_run": record})
    if not run_log:
        return
    path = Path(run_log).expanduser()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            if fcntl is not None:   # Windows has no flock: the append is still one write
                fcntl.flock(fh, fcntl.LOCK_EX)
            fh.write(json.dumps(record, sort_keys=True) + "\n")
    except OSError as exc:
        log.warning("could not append the run record to %s: %s", path, exc)


# ----------------------------------------------------------------------------- the chain

@dataclass(frozen=True)
class Tier:
    name: str
    available: bool
    reason: str
    model: str | None = None
    auth: str | None = None


def _installed(module: str) -> bool:
    import importlib.util
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def probe_claude() -> tuple[bool, str]:
    """claude-agent-sdk installed and a Claude Code CLI to start (the SDK's bundled one, or one on PATH).
    Whether a login exists cannot be read without the CLI (a macOS keychain), so a missing one shows up as a
    `credential_rejected` record and the chain moves on."""
    import shutil
    if not _installed("claude_agent_sdk"):
        return False, "claude-agent-sdk is not installed (the [claude] extra)"
    import importlib.util
    spec = importlib.util.find_spec("claude_agent_sdk")
    bundled = bool(spec and spec.origin and (Path(spec.origin).parent / "_bundled" / "claude").exists())
    if bundled or shutil.which("claude"):
        return True, "claude-agent-sdk with " + ("its bundled CLI" if bundled else "the claude CLI on PATH")
    return False, "no Claude Code CLI (neither the SDK's bundled one nor `claude` on PATH)"


def probe_api() -> tuple[bool, str]:
    if not _installed("langchain_anthropic"):
        return False, "langchain-anthropic is not installed (the [api] extra)"
    return True, "langchain-anthropic installed"


@dataclass
class Probes:
    """What the chain checks before it builds a tier. Each returns (available, reason); tests replace them."""
    claude: Callable[[], tuple[bool, str]] = probe_claude
    api: Callable[[], tuple[bool, str]] = probe_api
    local: Callable[[LocalModel, str], tuple[bool, str]] = local_status


def plan(s: Settings, env: Mapping[str, str] | None = None, probes: Probes | None = None) -> list[Tier]:
    """The chain's tiers in order, each with whether it can serve and why. Pure over `env` and `probes`."""
    env = os.environ if env is None else env
    probes = probes or Probes()
    has_key = any(env.get(v) for v in API_KEY_VARS)
    out: list[Tier] = []
    for name in s.chain:
        if name in (TIER_CLAUDE, TIER_API) and not s.model:
            out.append(Tier(name, False, "no Claude model named (FLEET_LLM_MODEL)"))
            continue
        if name == TIER_CLAUDE:
            try:
                _, auth = claude_env(s, env)
            except ContractError as exc:
                out.append(Tier(name, False, str(exc), s.model))
                continue
            ok, why = probes.claude()
            out.append(Tier(name, ok, f"{why}; auth {auth}" if ok else why, s.model, auth if ok else None))
        elif name == TIER_API:
            if "api_key" not in s.auth_order:
                out.append(Tier(name, False, "CLAUDE_AUTH_ORDER does not allow api_key (the fleet default is oauth)",
                                s.model))
            elif not has_key:
                out.append(Tier(name, False, "no ANTHROPIC_API_KEY is set", s.model))
            else:
                ok, why = probes.api()
                out.append(Tier(name, ok, why, s.model, "api_key" if ok else None))
        else:
            try:
                m = local_model(s.local_model, s.models)
            except ContractError as exc:
                out.append(Tier(name, False, str(exc)))
                continue
            if not _installed("langchain_ollama"):
                out.append(Tier(name, False, "langchain-ollama is not installed (the [local] extra)", m.name))
                continue
            ok, why = probes.local(m, s.ollama_url)
            out.append(Tier(name, ok, why, m.name, None))
    return out


def describe(s: Settings, tiers: list[Tier]) -> dict:
    """The doctor's document: what this call site would do, without calling a model."""
    local = s.models["local"].get(s.local_model) or {}
    return {
        "kit": f"fleet-langchain {KIT_VERSION}", "enabled": s.enabled,
        "model": s.model, "allowed": s.models["allowed"],
        "local_model": {"name": s.local_model, "tag": local.get("tag"), "digest": local.get("digest"),
                        "url": s.ollama_url},
        "auth_order": list(s.auth_order),
        "caps": {"max_budget_usd": s.max_budget_usd, "max_turns": s.max_turns, "max_tokens": s.max_tokens,
                 "timeout_s": s.timeout_s},
        "chain": [{"tier": t.name, "available": t.available, "reason": t.reason, "model": t.model, "auth": t.auth}
                  for t in tiers],
        "records": {"logger": log.name, "run_log": s.run_log, "source": s.source, "call_site": s.call_site},
        "cost_label": COST_LABEL,
    }
