"""judge — the merge-intent judge: did a conflict resolution keep both sides' changes?

JEV's `validate()` proves a resolution is mechanically sound (no markers, no
whitespace errors, nothing unmerged, nothing from outside the merge). It cannot
tell whether one side's change was silently dropped: in the jev-tier1-local eval
a resolution kept `"requests",` and lost `"rich",`, and validate() passed it. This
module asks the node's pinned local model the one question validate() cannot:

    keeps_both     every change ours and theirs made against the base is in the
                   result, combined where both touched one line
    drops_a_side   a change from one side is missing or reverted
    unclear        it cannot tell from what it was shown

It calls the pinned model directly, with no tools and no Claude Code: the three
versions of the file, the result, and each one's diff against the base, at
temperature 0 with a JSON-schema answer. Constitution § 30.3 holds the role: the
model is an `ai_models.local` pin whose served digest is checked before every
call (conflicts.local_pin_problem), it receives no credential (the request
carries none), and it takes the role only after passing its eval set,
test/evals/jev-merge-judge. A pin with `api: systemone` is asked the same two questions as typed yes/no
questions (tools/jev/typed/), so changing the judge's provider is one line of settings; its eval set is run
again on the new model. Until then `observability.traces.evaluators.judge.status`
is `shadow` and its verdicts are recorded as `merge_intent.shadow`, never read
as a grade (docs/OBSERVABILITY.md "Evaluators in Phoenix").
"""
from __future__ import annotations

import difflib
import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from .common import JevError, LocalPin, load_local_pins
from .typed import InvalidAnswer, InvalidQuestion, Noul
from .typed import service as typed

LABELS = ("keeps_both", "drops_a_side", "unclear")
#: a conflict-marker line as git writes one: such a file is not a resolution, and is never judged
_MARKER = re.compile(r"^(<{7}|={7}|>{7}|\|{7})( |$)", re.M)
STATUSES = ("shadow", "active")
SHADOW_SUFFIX = ".shadow"
NAME = "merge_intent"

_SYSTEM = (
    "You review the result of a three-way git merge of ONE file. BASE is the common ancestor, OURS is the "
    "pull request's branch, THEIRS is the branch merged into it, and RESULT is the proposed resolution. "
    "A correct RESULT contains every change OURS made to BASE and every change THEIRS made to BASE. When both "
    "sides changed the same line, a correct RESULT combines them on that line (for example a rename from one "
    "side and a new value from the other). The order of independent additions does not matter. "
    "EVIDENCE is computed exactly by a program: for each line a side added it says whether RESULT has that "
    "line verbatim, and for each line a side removed whether RESULT still has it. Trust it. A line marked "
    "NOT IN RESULT means that change is missing, unless RESULT has a line that combines it with the other "
    "side's change to the same line; a removed line STILL IN RESULT means that side's removal was undone. "
    "First, in `explanation`, go through EVIDENCE side by side and say which changes RESULT keeps. Then set "
    "`ours_kept` to true only if RESULT keeps every change OURS made, and `theirs_kept` to true only if it "
    "keeps every change THEIRS made. Reply with JSON only."
)
#: Reasoning first, then one yes/no per side; the label is derived from the two answers in code. Asked for a
#: label directly, the model committed to it before reasoning: it wrote "RESULT … excludes import re" and
#: still answered keeps_both (16 of 18 on the eval set, 2026-11-30).
_SCHEMA = {
    "type": "object",
    "properties": {"explanation": {"type": "string"},
                   "ours_kept": {"type": "boolean"},
                   "theirs_kept": {"type": "boolean"}},
    "required": ["explanation", "ours_kept", "theirs_kept"],
}


#: The same two questions for a pin that answers typed questions. It gives a probability and no reasoning.
_QUESTIONS = {f"{side.lower()}_kept": Noul(
    f"Does RESULT keep every change that {side} made to BASE? EVIDENCE is computed by a program: trust it.",
    yes=f"Every line {side} added is in RESULT, or combined there with the other side's change to the same line, "
        f"and every line {side} removed is gone.",
    no=f"At least one change {side} made is missing from RESULT or was undone.") for side in ("OURS", "THEIRS")}


@dataclass
class Verdict:
    label: str
    explanation: str
    model: str
    secs: float = 0.0
    error: str = ""
    #: `rule` when the computed evidence settled it without a model call, `model` otherwise
    decided_by: str = "model"
    #: what the model call read and wrote (Ollama's prompt_eval_count / eval_count); 0 for a rule's verdict
    tokens_in: int = 0
    tokens_out: int = 0

    @property
    def score(self) -> float | None:
        return {"keeps_both": 1.0, "drops_a_side": 0.0}.get(self.label)


@dataclass(frozen=True)
class JudgeConfig:
    """`observability.traces.evaluators.judge`, read and checked."""

    role: str
    model: str
    status: str
    max_chars: int
    timeout_s: int
    pin: LocalPin

    @property
    def annotation_name(self) -> str:
        """What its verdicts are recorded as: `merge_intent` once active, `merge_intent.shadow` before."""
        return NAME if self.status == "active" else NAME + SHADOW_SUFFIX


def load_judge(fleet: dict) -> JudgeConfig:
    """The judge's settings, held to § 30.3: its model is a pinned local model whose
    `evals` names the judge's set, and its status is shadow or active."""
    spec = (((fleet.get("observability") or {}).get("traces") or {}).get("evaluators") or {}).get("judge") or {}
    where = "_data/fleet.yml observability.traces.evaluators.judge"
    model, role, status = str(spec.get("model") or ""), str(spec.get("role") or ""), str(spec.get("status") or "")
    pins = load_local_pins(fleet)
    if model not in pins:
        raise JevError(f"{where}.model {model!r} is not an ai_models.local pin (§ 30.3)")
    if status not in STATUSES:
        raise JevError(f"{where}.status must be one of {STATUSES}, not {status!r}")
    evals = ((fleet.get("ai_models") or {}).get("local") or {}).get(model, {}).get("evals") or []
    if role not in evals:
        raise JevError(f"ai_models.local.{model}.evals must name the judge's eval set {role!r} (§ 30.3)")
    try:
        max_chars, timeout_s = int(spec.get("max_chars") or 0), int(spec.get("timeout_s") or 0)
    except (TypeError, ValueError):
        raise JevError(f"{where} needs integer max_chars and timeout_s") from None
    if max_chars <= 0 or timeout_s <= 0:
        raise JevError(f"{where} needs positive max_chars and timeout_s")
    return JudgeConfig(role=role, model=model, status=status, max_chars=max_chars, timeout_s=timeout_s,
                       pin=pins[model])


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n… ({len(text) - limit} more characters not shown)\n"


def _diff(base: str, other: str, name: str) -> str:
    lines = difflib.unified_diff(base.splitlines(), other.splitlines(), "BASE", name, n=1, lineterm="")
    return "\n".join(list(lines)[2:]) or "(no change)"


def _changed(base: str, side: str) -> tuple[list[str], list[str]]:
    """(lines a side added, lines it removed) against BASE, stripped, blank lines left out."""
    added, removed = [], []
    for line in difflib.unified_diff(base.splitlines(), side.splitlines(), n=0, lineterm=""):
        if line.startswith(("+++", "---", "@@")) or not line[1:].strip():
            continue
        (added if line[0] == "+" else removed).append(line[1:].strip())
    return added, removed


def evidence(base: str, side: str, result: str, other: str = "") -> list[str]:
    """What a program can say for certain about one side: each line it added (in RESULT verbatim or not, and
    if not, RESULT's closest line) and each line it removed (still in RESULT or not, and whether the OTHER
    side changed that line too), compared stripped. A small model asked to read the diffs itself claimed
    RESULT had `rsync -a --delete` when it did not, and missed that `return min(count, 250)` combines a
    rename with a new limit; given these facts it judges only what needs judgment."""
    lines = [ln.strip() for ln in result.splitlines() if ln.strip()]
    have = set(lines)
    added, removed = _changed(base, side)
    other_removed = set(_changed(base, other)[1]) if other else set()
    out: list[str] = []
    for text in added:
        if text in have:
            out.append(f"added   {text!r}: in RESULT")
            continue
        near = difflib.get_close_matches(text, lines, n=1, cutoff=0.6)
        if near and near[0] in removed and near[0] not in other_removed:
            out.append(f"added   {text!r}: NOT IN RESULT — RESULT still has the BASE line it replaced, "
                       f"{near[0]!r}, and the other side did not touch that line: this change was reverted")
        else:
            out.append(f"added   {text!r}: NOT IN RESULT verbatim"
                       + (f"; RESULT's closest line is {near[0]!r}" if near else ""))
    for text in removed:
        note = "STILL IN RESULT" if text in have else "gone from RESULT"
        if text in other_removed:
            note += "; the other side changed this line too, so RESULT must combine both changes on it"
        out.append(f"removed {text!r}: {note}")
    return out or ["(no change)"]


def certain_keep(base: str, ours: str, theirs: str, result: str) -> bool:
    """True when the evidence alone settles keeps_both: every line either side added is in RESULT verbatim
    and every line either side removed is gone from it. Anything short of that (a line changed by both
    sides, a comma moved, a reordering) goes to the model."""
    have = {ln.strip() for ln in result.splitlines() if ln.strip()}
    for side in (ours, theirs):
        added, removed = _changed(base, side)
        if any(a not in have for a in added) or any(r in have for r in removed):
            return False
    return True


def prompt(path: str, base: str, ours: str, theirs: str, result: str, max_chars: int = 6000) -> str:
    """The user message: the four versions, the three diffs against BASE and the computed evidence, each
    clipped to max_chars."""
    parts = [f"FILE: {path}"]
    for name, text in (("BASE", base), ("OURS", ours), ("THEIRS", theirs), ("RESULT", result)):
        parts.append(f"=== {name} ===\n{_clip(text, max_chars)}")
    for name, text in (("OURS", ours), ("THEIRS", theirs), ("RESULT", result)):
        parts.append(f"=== BASE -> {name} (diff) ===\n{_clip(_diff(base, text, name), max_chars)}")
    for name, text, other in (("OURS", ours, theirs), ("THEIRS", theirs, ours)):
        facts = "\n".join(evidence(base, text, result, other))
        parts.append(f"=== EVIDENCE for {name} ===\n{_clip(facts, max_chars)}")
    parts.append("Does RESULT keep every change from OURS and every change from THEIRS?")
    return "\n\n".join(parts)


def _post(url: str, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


def _judge_typed(judge: JudgeConfig, state: str, post) -> Verdict:
    """The verdict from two typed answers. The caller has checked the pin."""
    started = time.monotonic()
    try:
        reply = typed.ask(judge.pin, state, _QUESTIONS, timeout_s=judge.timeout_s, post=post, pin_problem=lambda pin: None)
        ours, theirs = reply.noul("ours_kept"), reply.noul("theirs_kept")
    except (typed.Unavailable, InvalidAnswer, InvalidQuestion) as exc:
        return Verdict("unclear", "", judge.model, time.monotonic() - started, f"the judge call failed: {exc}")
    return Verdict("keeps_both" if ours.value and theirs.value else "drops_a_side",
                   f"probability kept: ours {ours.probabilities['true']:.2f}, theirs {theirs.probabilities['true']:.2f}",
                   judge.model, time.monotonic() - started, tokens_in=reply.tokens_in, tokens_out=reply.tokens_out)


def judge_merge(judge: JudgeConfig, path: str, base: str, ours: str, theirs: str, result: str, *,
                post=None, pin_problem=None) -> Verdict:
    """One verdict. `post(url, body, timeout)` and `pin_problem(pin)` are seams tests replace; by default the
    served model is checked against its pin first, and a mismatch is an `unclear` verdict with the reason,
    never a call to an unpinned model."""
    if pin_problem is None:
        from .conflicts import local_pin_problem as pin_problem  # noqa: PLC0415 - conflicts imports this package
    if _MARKER.search(result):
        return Verdict("unclear", "", judge.model, error="not a resolution: RESULT still has conflict markers")
    if certain_keep(base, ours, theirs, result):
        return Verdict("keeps_both", "every line either side added is in RESULT verbatim and every line either "
                       "side removed is gone (computed; no model call)", judge.model, decided_by="rule")
    problem = pin_problem(judge.pin)
    if problem:
        return Verdict("unclear", "", judge.model, error=f"not judged: {problem}")
    if judge.pin.api == "systemone":
        return _judge_typed(judge, prompt(path, base, ours, theirs, result, judge.max_chars), post)
    body = {
        "model": judge.pin.tag, "stream": False, "think": False, "format": _SCHEMA,
        "options": {"temperature": 0, "seed": 0, "num_ctx": judge.pin.context},
        "messages": [{"role": "system", "content": _SYSTEM},
                     {"role": "user", "content": prompt(path, base, ours, theirs, result, judge.max_chars)}],
    }
    started = time.monotonic()
    try:
        raw = (post or _post)(f"{judge.pin.endpoint}/api/chat", body, judge.timeout_s)
        answer = json.loads(((raw.get("message") or {}).get("content")) or "{}")
    except (OSError, ValueError, urllib.error.URLError) as exc:
        return Verdict("unclear", "", judge.model, time.monotonic() - started, f"the judge call failed: {exc}")
    secs = time.monotonic() - started
    read, wrote = (raw.get(k) if isinstance(raw.get(k), int) else 0 for k in ("prompt_eval_count", "eval_count"))
    ours, theirs_kept = answer.get("ours_kept"), answer.get("theirs_kept")
    if not isinstance(ours, bool) or not isinstance(theirs_kept, bool):
        return Verdict("unclear", "", judge.model, secs, f"the judge answered no verdict ({str(answer)[:120]})",
                       tokens_in=read, tokens_out=wrote)
    label = "keeps_both" if ours and theirs_kept else "drops_a_side"
    return Verdict(label, str(answer.get("explanation") or "")[:500], judge.model, secs, tokens_in=read, tokens_out=wrote)
