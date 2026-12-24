"""
File: tools/jev/decide/engine.py
Description: The rules. One event in, one `Decision` out: who acts next (`to`), how
             strong an agent that needs (`tier`), which skills to load, the rule that
             decided and one sentence saying why. Four kinds of event: a `prompt`, a
             `command` with its output (any tool call), a failed `ci` run and an open
             `issue`. No model, no network, no clock and no file is read here, so the
             same event always gets the same answer in well under a millisecond.
             The answer is advice: nothing here re-runs, assigns, labels or blocks
             (constitution § 35.1), and a rule that does not know says `self` or
             `agent` with the reason rather than guessing a person's decision.
Usage: python3 -m tools.jev decide …; .claude/hooks/jevv_direction.py; tools/console/jev_api.py
Dependencies: the standard library only: the hook runs on whatever python3 is on PATH.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass
from typing import Any, Literal

SCHEMA = "jevv-decision/v1"

Kind = Literal["prompt", "command", "ci", "issue"]
#: Who acts next, cheapest first. `self`: the session carries on. `wait`: a limit or another party must clear
#: first. `rerun` and `script` cost no model. `agent`: hand it to an agent of `tier`. `person`: the maintainer.
To = Literal["self", "wait", "rerun", "script", "agent", "person"]
#: `ai_models.allowed.anthropic`'s three classes, by the work they are for, never by model id.
Tier = Literal["", "fast", "standard", "deep"]
KINDS: tuple[Kind, ...] = ("prompt", "command", "ci", "issue")
DELEGATES: tuple[To, ...] = ("self", "wait", "rerun", "script", "agent", "person")


class InvalidEvent(ValueError):
    """An event that is not one of the four kinds, or has a field of the wrong type."""


@dataclass(frozen=True)
class Decision:
    """One answer. `speak` marks the few answers worth an agent's attention: text put in front of an agent is
    paid for again on every later turn, so the default is to record and say nothing."""

    kind: Kind
    to: To
    rule: str
    why: str
    tier: Tier = ""
    skills: tuple[str, ...] = ()
    speak: bool = False
    label: str = ""             # what the event was: a command's class, a failure's cause, an issue's type

    def doc(self) -> dict[str, Any]:
        """The decision as JSON. `cost_usd` is what this taker has cost per accepted result: 0 for the takers that
        use no model, None when unknown; a caller that holds jevv's numbers fills it in for an agent."""
        return {"schema": SCHEMA, **asdict(self), "skills": list(self.skills),
                "cost_usd": 0 if self.to in ("wait", "rerun", "script") else None}


# --------------------------------------------------------------------------- #
# a failed CI run
# --------------------------------------------------------------------------- #
#: `workflow_atlas.classify_failure` causes, by who can act on them. A cause missing here goes to an agent.
_WAIT = {"usage-limit": "a shared Claude usage window is spent; it clears by itself, and a re-run now fails again",
         "quota": "a hosting plan's quota is full; a re-run fails again until what holds it is freed, such as the "
                  "preview environment of a finished pull request"}
#: A cap on one call. The classifier files these under capacity too, but no amount of waiting moves them.
_CAPPED = {"budget-cap": "the call reached its own dollar cap, and waiting does not change that; give it less to do "
                         "(a higher cap is the maintainer's decision)",
           "turn-limit": "the call reached its own turn cap, and waiting does not change that; give it less to do or "
                         "more turns"}
_PERSON = {"auth": "a credential was refused", "actions-permission": "the token may not do this"}
_FLAKY = {"api-rate-limit": "GitHub's API rate limit", "infra": "the runner or the network failed",
          "timeout": "the job ran out of time"}
_SCRIPT = {"lockfile-sync": "the lockfile does not match its manifest: regenerate it with the npm the job uses"}
#: Output of a failure whose cause the classifier could not name, that says the network or a download gave way.
_FLAKY_TEXT = re.compile(r"(?i)failed to (?:install browsers|download|fetch)|connection (?:reset|refused|timed out)"
                         r"|temporary failure|\b50[234] (?:bad gateway|service unavailable|gateway time)|ETIMEDOUT")
#: A step or message that says a deterministic command would fix it: a formatter, or a stale generated file.
_SCRIPT_TEXT = re.compile(r"(?i)\bis generated\b|\bregenerat|\bstale\b|\bwould reformat\b|\bout of date\b"
                          r"|\bdrifts? from\b|\bnot formatted\b|\brun `?(?:prettier|ruff format|tofu fmt|terraform fmt)")
#: A failing test counts only when it names the file and the command: `x.json is stale: run `…``.
_STALE_FILE = re.compile(r"(?i)\bis (?:stale|out of date)\b[^\n]{0,20}\brun\b")
_FORMAT_STEP = re.compile(r"(?i)^\W*(?:check )?(?:format(?:ting)?|fmt|prettier|one[- ]?line)\b")
#: The hub skill that covers a workflow's failures, by the workflow file's stem.
CI_SKILLS = {"drift-check": "drift-report", "conformance": "standardize-project", "issue-pipeline": "issue-pipeline"}
#: More than this many failures in a row of one workflow is not a small fix any more.
STUBBORN = 3


def ci(*, cause: str = "", evidence: str = "", workflow: str = "", step: str = "", attempt: int = 1,
       failures: int = 1, on_main: bool | None = None) -> Decision:
    """Who acts on one failed run. `cause` and `evidence` are the fleet's own classifier's
    (`workflow_atlas.classify_failure`); `attempt` is the run's attempt number; `failures` counts this workflow's
    failures in a row; `on_main` says whether the same job already fails on the default branch."""
    stem = workflow.rsplit("/", 1)[-1].removesuffix(".yml").removesuffix(".yaml")
    skills = (CI_SKILLS[stem],) if stem in CI_SKILLS else ()

    def out(to: To, rule: str, why: str, tier: Tier = "") -> Decision:
        return Decision("ci", to, rule, why, tier, skills if to in ("agent", "script") else (), True, cause)

    if cause in _WAIT:
        return out("wait", "ci.capacity", _WAIT[cause])
    if cause in _CAPPED:
        return out("agent", "ci.capped", _CAPPED[cause], "standard")
    if cause in _PERSON:
        return out("person", "ci.credential", f"{_PERSON[cause]}; only the owner can change it")
    flaky = _FLAKY.get(cause) or ("a download or the network failed" if cause in ("", "exit-code")
                                  and _FLAKY_TEXT.search(evidence) else "")
    if flaky:
        if attempt <= 1 and failures <= 1:
            return out("rerun", "ci.transient", f"{flaky}; run it once more before anyone reads it")
        return out("agent", "ci.not-transient", f"{flaky} again after a re-run, so it is not chance", "standard")
    if on_main:
        return out("agent", "ci.base-red", "the default branch fails the same way: fix it there, not on this branch",
                   "standard")
    if cause in _SCRIPT:
        return out("script", "ci.regenerate", _SCRIPT[cause])
    if (_FORMAT_STEP.search(step) or _STALE_FILE.search(evidence)
            or cause in ("gate", "exit-code", "") and _SCRIPT_TEXT.search(evidence)):
        return out("script", "ci.regenerate", "a generated or formatted file is stale: run the command the step names")
    if failures >= STUBBORN:
        return out("agent", "ci.stubborn", f"{failures} failures in a row", "deep")
    return out("agent", "ci.defect", "the code, a test or the workflow file has to change", "standard")


# --------------------------------------------------------------------------- #
# an open issue
# --------------------------------------------------------------------------- #
#: What only the owner can do, as an issue's own words say it: an explicit hand-off, a repository or security
#: setting, a credential to replace. Each phrase was right at least four times in five on the 163 older labelled
#: issues; "decide", "deploy", "token" and "epic" in a title were not, so they are not here.
_OWNER = re.compile(
    r"(?i)\bneeds? (?:amr|a human|the (?:owner|maintainer))\b|\bfor amr\b"
    r"|\b(?:secret scanning|push protection|private vulnerability reporting|branch protection|code scanning)\b[^.\n]{0,60}"
    r"\b(?:off|disabled|not enabled|missing|enable)\b"
    r"|\brepo(?:sitory)? settings?\b|\bunprotected\b|\b(?:rotate|revoke)\b|\b(?:constitution(?:al)?|needs an) amendment\b")
_OWNER_TITLE = re.compile(r"(?i)(?<![a-z])(?:token|credential|api key|secret)s?\b[^\n]{0,40}\b(?:expired|rejected|refused|401)\b"
                          r"|\b(?:secret scanning|push protection|code scanning|security settings?)\b")
_SIZE_TIER: dict[str, Tier] = {"size:xs": "fast", "size:s": "standard", "size:m": "standard", "size:l": "deep"}


def issue(*, title: str, body: str = "", type: str = "", size: str = "", stage: str = "",
          autonomy: str = "", human_gaps: Iterable[str] = (), open_blockers: int = 0,
          skills: Iterable[str] = ()) -> Decision:
    """Who takes one open issue. `type`, `size`, `stage`, `autonomy` and the gaps are the issue pipeline's own
    readings (`_data/issue_pipeline.yml`); `skills` are the router's suggestions for the title."""
    found = tuple(skills)

    def out(to: To, rule: str, why: str, tier: Tier = "") -> Decision:
        return Decision("issue", to, rule, why, tier, found if to == "agent" else (), True, type)

    if stage in ("in-pr", "done"):
        return out("wait", "issue.in-pr", "a pull request already carries it")
    if stage == "hold" or autonomy == "blocked":
        return out("person", "issue.hold", "a person put it on hold")
    if open_blockers:
        return out("wait", "issue.blocked-by", f"{open_blockers} prerequisite(s) still open")
    gaps = [g for g in human_gaps if g]
    if gaps:
        return out("person", "issue.human-gap", f"only a person can close: {'; '.join(gaps)[:160]}")
    if stage == "blocked":
        return out("person", "issue.blocked", "intake left a question only a person can answer")
    text = _OWNER.search(title) or _OWNER.search(body) or _OWNER_TITLE.search(title)
    if text:
        return out("person", "issue.owner", f"it asks for the owner: “{' '.join(text.group(0).split())[:60]}”")
    if size == "size:xl":
        return out("person", "issue.split", "too large to land in one change: a person says how to split it")
    tier = _SIZE_TIER.get(size, "standard")
    if type in ("docs", "chore") and size in ("size:xs", "size:s"):
        tier = "fast"
    if type == "security":
        return out("agent", "issue.security", "an agent can write it; a person reviews every security change",
                   "deep" if tier == "deep" else "standard")
    return out("agent", "issue.agent", "nothing in it needs a person before the review", tier)


# --------------------------------------------------------------------------- #
# a command and its output
# --------------------------------------------------------------------------- #
#: A shell command's class, by the first word pattern that fits; the order is priority.
_COMMANDS: tuple[tuple[str, re.Pattern[str]], ...] = tuple((name, re.compile(rx)) for name, rx in (
    ("spend", r"\bclaude\s+(?:-p|--print)\b|\bai-run\b|\bjev loop run\b"),
    ("publish", r"\bgit push\b|\bgh (?:pr|issue|release|api|repo|workflow|run) (?:create|merge|edit|close|comment|run|rerun|delete)"
                r"|\bnpm publish\b|\btwine upload\b"),
    ("gate", r"\bcheck-drift\b|\bschema_lint\b|\bgovernance_lint\b|\bconformance\b|\bactionlint\b|\bshellcheck\b|\bpre-commit\b"
             r"|\bflow\.py gate\b"),
    ("test", r"\bpytest\b|\btest_\w+\.py\b|\brun-all-tests\b|\bvitest\b|\bnpm (?:run )?test\b|\bcargo test\b|\bgo test\b|\btsc\b|\bmypy\b"),
    ("github", r"\bgh\s"),
    ("container", r"\b(?:podman|docker)\b|\btools/dash (?:up|down|dev)\b"),
    ("remote", r"\bssh\b|\bscp\b|\brsync\b"),
    ("network", r"\bcurl\b|\bwget\b"),
    ("install", r"\b(?:pip3?|npm|pnpm|uv|cargo|apt|brew|flatpak) (?:install|add|ci|sync)\b"),
    ("git", r"\bgit\s"),
    ("search", r"^\s*(?:grep|rg|find|fd|ls|tree)\b"),
    ("read", r"^\s*(?:cat|head|tail|sed -n|less|wc|jq|stat|file|diff)\b"),
    ("script", r"\b(?:python3?|node|bash|sh|ruby)\b"),
))
_TOOLS = {"Read": "read", "Grep": "search", "Glob": "search", "Edit": "edit", "Write": "edit", "NotebookEdit": "edit",
          "WebFetch": "network", "WebSearch": "network", "Skill": "skill", "Agent": "delegate", "Task": "delegate",
          "Workflow": "delegate"}
#: Why a tool call failed, from the first lines of its error text.
_ERRORS: tuple[tuple[str, re.Pattern[str]], ...] = tuple((name, re.compile(rx, re.I)) for name, rx in (
    ("refused", r"permission for this|auto mode cla|doesn't want to proceed|blocked by|denied by"),
    ("missing-command", r"command not found|no such file or directory: '?[\w./-]+'?$|executable not found"),
    ("missing-module", r"modulenotfounderror|cannot find module"),
    ("missing-path", r"no such file or directory|does not exist|not a git repository"),
    ("time", r"timed out|timeout"),
    ("network", r"could not resolve host|connection (?:refused|reset)|unreachable"),
    ("rate-limit", r"rate limit"),
    ("auth", r"bad credentials|unauthorized|http 40[13]|permission denied"),
    ("syntax", r"syntaxerror|syntax error|unexpected token"),
    ("test", r"assertionerror|\bfailed\b|✗"),
))
#: Output above this many characters is a few thousand tokens that every later turn reads again.
LARGE_OUTPUT = 20_000


def command_class(tool: str, text: str) -> str:
    if tool != "Bash":
        return _TOOLS.get(tool, "mcp" if tool.startswith("mcp__") else "other")
    return next((name for name, rx in _COMMANDS if rx.search(text)), "shell")


def error_class(error: str) -> str:
    """Why it failed. Text that starts with an exit code is what a command printed: it ran, so nobody refused it,
    whatever its output says about something being blocked."""
    ran = error.startswith("Exit code")
    return next((name for name, rx in _ERRORS if not (ran and name == "refused") and rx.search(error[:4000])), "exit-code")


def command(*, tool: str, text: str = "", ok: bool = True, error: str = "", output_chars: int = 0) -> Decision:
    """One tool call after it ran. `text` is the command (or the path a file tool was given), `error` the failure
    text. It is recorded and never spoken: the session already reads its own output, and the one hint tried here
    (the skill for a failed gate) was wrong three times in four on past sessions."""
    label = command_class(tool, text)
    if ok:
        if output_chars > LARGE_OUTPUT:
            return Decision("command", "self", "command.large-output",
                            f"{output_chars:,} characters came back; every later turn pays for them", label=label)
        return Decision("command", "self", "command.ok", "it worked", label=label)
    kind = error_class(error)
    if kind == "refused":
        return Decision("command", "person", "command.refused",
                        "a rule or the person refused it: do not reach the same result another way", label=label)
    if kind in ("rate-limit", "network"):
        return Decision("command", "wait", "command.transient", f"{kind}: it is not the command's fault", label=label)
    return Decision("command", "self", "command.failed", f"it failed ({kind}); the session reads the error", label=label)


# --------------------------------------------------------------------------- #
# a prompt
# --------------------------------------------------------------------------- #
def prompt(*, skills: Iterable[str] = (), named: bool = False) -> Decision:
    """A person's message, given the skills the router found for it (`skills.Router.match`)."""
    found = tuple(skills)
    if not found:
        return Decision("prompt", "self", "prompt.none", "no listed skill covers it")
    return Decision("prompt", "self", "prompt.named" if named else "prompt.skill",
                    "the message names it" if named else "its stated purpose matches the request",
                    skills=found, speak=not named)


# --------------------------------------------------------------------------- #
# one door for every caller that holds a document rather than typed arguments
# --------------------------------------------------------------------------- #
_FIELDS: dict[str, dict[str, tuple[type, ...]]] = {
    "ci": {"cause": (str,), "evidence": (str,), "workflow": (str,), "step": (str,), "attempt": (int,),
           "failures": (int,), "on_main": (bool, type(None))},
    "issue": {"title": (str,), "body": (str,), "type": (str,), "size": (str,), "stage": (str,), "autonomy": (str,),
              "human_gaps": (list, tuple), "open_blockers": (int,), "skills": (list, tuple)},
    "command": {"tool": (str,), "text": (str,), "ok": (bool,), "error": (str,), "output_chars": (int,)},
    "prompt": {"skills": (list, tuple), "named": (bool,)},
}
_NEEDED = {"issue": ("title",), "command": ("tool",)}
_RULES: dict[str, Callable[..., Decision]] = {"ci": ci, "issue": issue, "command": command, "prompt": prompt}


def decide(event: Mapping[str, Any]) -> Decision:
    """`{"kind": …, …fields}` → its decision; InvalidEvent names the field that is wrong."""
    kind = event.get("kind")
    if not isinstance(kind, str) or kind not in _FIELDS:
        raise InvalidEvent(f"kind = {kind!r}; it is one of {', '.join(KINDS)}")
    fields = {k: v for k, v in event.items() if k != "kind"}
    for name, value in fields.items():
        types = _FIELDS[kind].get(name)
        if types is None:
            raise InvalidEvent(f"a {kind} event has no field {name!r}; it takes {', '.join(_FIELDS[kind])}")
        if not isinstance(value, types) or isinstance(value, bool) and bool not in types:
            raise InvalidEvent(f"{kind}.{name} is {type(value).__name__}, not {types[0].__name__}")
        if isinstance(value, (list, tuple)) and not all(isinstance(v, str) for v in value):
            raise InvalidEvent(f"{kind}.{name} holds something that is not text")
    for name in _NEEDED.get(kind, ()):
        if not fields.get(name):
            raise InvalidEvent(f"a {kind} event needs {name!r}")
    return _RULES[kind](**fields)
