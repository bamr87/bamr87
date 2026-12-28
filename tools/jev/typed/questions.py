"""questions — the three typed questions, their answers, and the checks both ways. No network, no provider.

The shapes are the System One request (`POST /v1/systemone`), which TypeSafe published and which Ollama and
llama.cpp's server also answer, so one encoding reaches a hosted or a local model from any maker:

  noul    yes or no            one probability that the answer is yes
  choice  one of 2 to 64       a probability per option
  score   a level, 2 to 10     a probability per level, lowest first

An answer that is not what was asked — an option nobody offered, probabilities that do not sum to 1, a pick
that is not the likeliest — raises InvalidAnswer. It is never moved to the nearest valid one.

Confidence is computed here from the probabilities, by TypeSafe's published formulas
(https://docs.typesafe.ai/confidence.md), and the server's own figure is dropped: Ollama's documented example
reports 0.89 for a distribution those formulas put at 0.97, so two providers' figures cannot be compared.
"""
from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

MAX_QUESTIONS = 64
MAX_OPTIONS = 64
MAX_LEVELS = 10
MAX_BYTES = 64 * 1024       # Ollama's limit on a local request's state and questions together
SUM_TOLERANCE = 0.001


class InvalidQuestion(ValueError):
    """The caller's request is wrong: nothing was asked."""


class InvalidAnswer(ValueError):
    """The provider answered something other than what was asked: there is no answer."""


@dataclass(frozen=True, slots=True)
class Noul:
    """A yes/no question. `yes` and `no` say when each is right."""

    instructions: str
    yes: str = ""
    no: str = ""


@dataclass(frozen=True, slots=True)
class Choice:
    """One option of several; each maps to its description, or None."""

    instructions: str
    options: Mapping[str, str | None]


@dataclass(frozen=True, slots=True)
class Score:
    """A level on a scale, described lowest first."""

    instructions: str
    levels: Sequence[str]


type Question = Noul | Choice | Score


@dataclass(frozen=True, slots=True)
class Answer[T]:
    """The likeliest answer, every probability behind it, and one confidence from 0 (uniform) to 1 (certain)."""

    value: T
    probabilities: Mapping[str, float]
    confidence: float


@dataclass(frozen=True, slots=True)
class Reply:
    """The answers to one request, read by the type that was asked."""

    model: str
    answers: Mapping[str, Answer[bool] | Answer[str] | Answer[int]]
    tokens_in: int
    tokens_out: int

    def _get(self, name: str, kind: type) -> Any:
        answer = self.answers[name]
        if type(answer.value) is not kind:
            raise InvalidAnswer(f"{name!r} was not asked as a {kind.__name__} question")
        return answer

    def noul(self, name: str) -> Answer[bool]:
        answer: Answer[bool] = self._get(name, bool)
        return answer

    def choice(self, name: str) -> Answer[str]:
        answer: Answer[str] = self._get(name, str)
        return answer

    def score(self, name: str) -> Answer[int]:
        answer: Answer[int] = self._get(name, int)
        return answer


# --------------------------------------------------------------------------- #
# questions
# --------------------------------------------------------------------------- #
def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidQuestion(f"{where} must be a non-empty string")
    return value


def _only(raw: Mapping[str, Any], allowed: set[str], where: str) -> None:
    extra = sorted(set(raw) - allowed)
    if extra:
        raise InvalidQuestion(f"{where} has fields this API does not take: {', '.join(map(repr, extra))}")


def parse_questions(raw: Any) -> dict[str, Question]:
    """The `questions` object of a request, as types."""
    if not isinstance(raw, Mapping) or not 1 <= len(raw) <= MAX_QUESTIONS:
        raise InvalidQuestion(f"questions must be an object of 1 to {MAX_QUESTIONS} named questions")
    out: dict[str, Question] = {}
    for name, q in raw.items():
        where = f"questions.{name}"
        if not isinstance(q, Mapping):
            raise InvalidQuestion(f"{where} must be an object")
        _only(q, {"type", "instructions", "criteria"}, where)
        kind, criteria, text = q.get("type"), q.get("criteria"), _text(q.get("instructions"), f"{where}.instructions")
        if kind == "noul":
            if criteria is None:
                criteria = {}
            if not isinstance(criteria, Mapping):
                raise InvalidQuestion(f"{where}.criteria must be an object with `true` and `false`")
            _only(criteria, {"true", "false"}, f"{where}.criteria")
            yes, no = (_text(criteria[k], f"{where}.criteria.{k}") if criteria.get(k) is not None else ""
                       for k in ("true", "false"))
            out[str(name)] = Noul(text, yes, no)
        elif kind == "choice":
            if not isinstance(criteria, Mapping) or not 2 <= len(criteria) <= MAX_OPTIONS:
                raise InvalidQuestion(f"{where}.criteria must be an object of 2 to {MAX_OPTIONS} options")
            out[str(name)] = Choice(text, {str(k): None if v is None else _text(v, f"{where}.criteria.{k}")
                                           for k, v in criteria.items()})
        elif kind == "score":
            if not isinstance(criteria, list) or not 2 <= len(criteria) <= MAX_LEVELS:
                raise InvalidQuestion(f"{where}.criteria must be a list of 2 to {MAX_LEVELS} levels, lowest first")
            out[str(name)] = Score(text, [_text(v, f"{where}.criteria[{i}]") for i, v in enumerate(criteria)])
        else:
            raise InvalidQuestion(f"{where}.type must be noul, choice or score, not {kind!r}")
    return out


def _wire(q: Question) -> dict[str, Any]:
    match q:
        case Noul(instructions=text, yes=yes, no=no):
            criteria = {k: v for k, v in (("true", yes), ("false", no)) if v}
            return {"type": "noul", "instructions": text, **({"criteria": criteria} if criteria else {})}
        case Choice(instructions=text, options=options):
            return {"type": "choice", "instructions": text, "criteria": dict(options)}
        case Score(instructions=text, levels=levels):
            return {"type": "score", "instructions": text, "criteria": list(levels)}


def request_body(model: str, state: Any, questions: Mapping[str, Question]) -> dict[str, Any]:
    """The System One request. The state is any JSON value; the two together stay under the limit a local
    server takes, so a long state is refused here and never cut."""
    if state is None or state == "":
        raise InvalidQuestion("state must not be empty")
    body = {"model": model, "state": state, "questions": {name: _wire(q) for name, q in questions.items()}}
    parse_questions(body["questions"])       # a question built in code is held to the same limits
    try:
        size = len(json.dumps(body, allow_nan=False).encode())
    except (TypeError, ValueError) as exc:
        raise InvalidQuestion(f"state is not JSON ({exc})") from None
    if size > MAX_BYTES:
        raise InvalidQuestion(f"state and questions are {size} bytes together; the limit is {MAX_BYTES}")
    return body


# --------------------------------------------------------------------------- #
# answers
# --------------------------------------------------------------------------- #
def confidence(probabilities: Sequence[float]) -> float:
    """For a yes/no or a choice: how far the likeliest stands above an even spread."""
    even = 1 / len(probabilities)
    return max(0.0, (max(probabilities) - even) / (1 - even))


def level_confidence(probabilities: Sequence[float]) -> float:
    """For a score: how tightly the levels sit around the likeliest, against an even spread around the middle."""
    n, top = len(probabilities), max(range(len(probabilities)), key=probabilities.__getitem__)
    spread = sum(p * abs(i - top) for i, p in enumerate(probabilities))
    even = sum(abs(i - (n - 1) / 2) for i in range(n)) / n
    return max(0.0, 1 - spread / even)


def _probability(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
        raise InvalidAnswer(f"{where} is not a probability: {value!r}")
    return float(value)


def _distribution(raw: Any, names: Sequence[str], where: str) -> dict[str, float]:
    if not isinstance(raw, Mapping) or set(raw) != set(names):
        raise InvalidAnswer(f"{where}.probabilities does not cover exactly what was offered")
    out = {name: _probability(raw[name], f"{where}.probabilities.{name}") for name in names}
    if abs(sum(out.values()) - 1) > SUM_TOLERANCE:
        raise InvalidAnswer(f"{where}.probabilities sum to {sum(out.values()):.4f}, not 1")
    return out


def _answer(q: Question, raw: Any, where: str) -> Answer[bool] | Answer[str] | Answer[int]:
    kind = _wire(q)["type"]
    if not isinstance(raw, Mapping) or raw.get("type") != kind:
        raise InvalidAnswer(f"{where} is not a {kind} answer")
    match q:
        case Noul():
            p = _probability(raw.get("noul"), f"{where}.noul")
            return Answer(p >= 0.5, {"true": p, "false": 1 - p}, confidence([p, 1 - p]))
        case Choice(options=options):
            dist = _distribution(raw.get("probabilities"), list(options), where)
            pick = raw.get("choice")
            if not isinstance(pick, str) or pick not in dist or dist[pick] < max(dist.values()):
                raise InvalidAnswer(f"{where}.choice {pick!r} is not the likeliest option offered")
            return Answer(pick, dist, confidence(list(dist.values())))
        case Score(levels=levels):
            dist = _distribution(raw.get("probabilities"), [str(i) for i in range(len(levels))], where)
            spread = list(dist.values())
            return Answer(spread.index(max(spread)), dist, level_confidence(spread))


def parse_reply(questions: Mapping[str, Question], raw: Any) -> Reply:
    """A provider's response, checked against what was asked."""
    answers = raw.get("answers") if isinstance(raw, Mapping) else None
    if not isinstance(answers, Mapping) or set(answers) != set(questions):
        raise InvalidAnswer("the response does not answer exactly the questions asked")
    usage = raw.get("usage")
    tokens = usage if isinstance(usage, Mapping) else {}
    read, wrote = (v if type(v) is int else 0 for v in (tokens.get("input_tokens"), tokens.get("output_tokens")))
    return Reply(model=str(raw.get("model") or ""), tokens_in=read, tokens_out=wrote,
                 answers={name: _answer(q, answers[name], f"answers.{name}") for name, q in questions.items()})


def reply_doc(questions: Mapping[str, Question], reply: Reply) -> dict[str, Any]:
    """The System One response shape again, so a client of that API can read this one."""
    out: dict[str, Any] = {}
    for name, a in reply.answers.items():
        q, probabilities = questions[name], {k: round(p, 6) for k, p in a.probabilities.items()}
        match q:
            case Noul():
                out[name] = {"type": "noul", "noul": probabilities["true"]}
            case Choice():
                out[name] = {"type": "choice", "choice": a.value, "probabilities": probabilities}
            case Score(levels=levels):
                expected = sum(i * p for i, p in enumerate(a.probabilities.values()))
                out[name] = {"type": "score", "score": round(expected, 4), "probabilities": probabilities,
                             "legend": {str(i): text for i, text in enumerate(levels)}}
        out[name]["confidence"] = round(a.confidence, 4)
    return {"model": reply.model, "answers": out,
            "usage": {"input_tokens": reply.tokens_in, "output_tokens": reply.tokens_out}}
