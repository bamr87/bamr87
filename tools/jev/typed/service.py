"""service — ask the pinned decision model, whoever makes it, and record what it said.

One line picks the provider: `_data/fleet.yml` `jev.typed.model`, an `ai_models.local` pin with
`api: systemone`. Nothing here names a vendor or a model. On the x870e node that pin is served by Ollama; the
served digest is checked against it before every request (§ 30.3), and the server is reached on loopback or
the node's container network only (§ 30.1). No request carries a credential.

An answer is advice. `jev.typed.mode` is `off` (no call at all) or `shadow` (answer and record; nothing acts on
it). There is no third mode: a loop that follows an answer is a gated change with that question's own eval set
(docs/adr/0036-jevv-value-model.md). Every way of not having an answer is an exception a caller turns into
"keep the existing rule": Unavailable (off, unpinned, not serving, timed out) or InvalidAnswer.

  python3 -m tools.jev typed status
  python3 -m tools.jev typed ask request.json      {"state": …, "questions": {…}}; `-` reads stdin
  python3 -m tools.jev typed triage                the open issues the model would send to the owner, in shadow
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import http.client
import json
import os
import sys
import time
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..common import JevError, LocalPin, load_fleet, load_local_pins
from ..decide.journal import main_root, read
from .questions import (InvalidAnswer, InvalidQuestion, Question, Reply, parse_questions, parse_reply, reply_doc,
                        request_body)

ROOT = Path(__file__).resolve().parents[3]
PATH = "/v1/systemone"
MODES = ("off", "shadow")
LOG = Path(".fleet") / "typed" / "decisions.jsonl"
#: where a node's own model server may be, seen from the host or from a container on it (§ 30.1)
NODE_HOSTS = ("127.0.0.1", "localhost", "ollama", "host.docker.internal", "host.containers.internal")

type Post = Callable[[str, dict[str, Any], float], Any]
type PinProblem = Callable[[LocalPin], str | None]


class Unavailable(JevError):
    """No provider answered; the message says why. The caller keeps its own rule."""


@dataclasses.dataclass(frozen=True, slots=True)
class TypedConfig:
    mode: str
    pin: LocalPin | None
    timeout_s: float


def load_typed(fleet: dict[str, Any], env: Mapping[str, str] | None = None) -> TypedConfig:
    """`jev.typed`, checked. `OLLAMA_URL` (what the console container is started with) moves the pin's
    address when loopback is not the node's, and only to another name for the same node."""
    where = "_data/fleet.yml jev.typed"
    spec = (fleet.get("jev") or {}).get("typed") or {}
    mode, model, timeout = str(spec.get("mode") or "off"), str(spec.get("model") or ""), spec.get("timeout_s", 10)
    if mode not in MODES:
        raise JevError(f"{where}.mode must be one of {MODES}, not {mode!r}")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise JevError(f"{where}.timeout_s must be a positive number")
    if not model:
        return TypedConfig(mode, None, float(timeout))
    pin = load_local_pins(fleet).get(model)
    if pin is None:
        raise JevError(f"{where}.model {model!r} is not an ai_models.local pin (§ 30.3)")
    if pin.api != "systemone":
        raise JevError(f"{where}.model {model!r} answers `{pin.api}`; a typed question needs a pin with api: systemone")
    url = (os.environ if env is None else env).get("OLLAMA_URL", "").rstrip("/")
    if url:
        parts = urlsplit(url)
        if parts.scheme != "http" or parts.hostname not in NODE_HOSTS:
            raise JevError(f"OLLAMA_URL is not this node ({', '.join(NODE_HOSTS)}): a model is never reached over "
                           "the network (§ 30.1)")
        if "@" in parts.netloc:     # the address is repeated in messages, and no request carries a credential
            raise JevError("OLLAMA_URL holds a user name or password: give the address alone")
        pin = dataclasses.replace(pin, endpoint=url)
    return TypedConfig(mode, pin, float(timeout))


def _post(url: str, body: dict[str, Any], timeout: float) -> Any:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - the node's own address (load_typed)
        return json.loads(resp.read() or b"{}")


def _pin_problem(pin: LocalPin) -> str | None:
    from ..conflicts import local_pin_problem  # noqa: PLC0415 - conflicts is the whole engine; load it when asked
    try:
        problem: str | None = local_pin_problem(pin)
    except (http.client.HTTPException, AttributeError, TypeError) as exc:   # not HTTP, cut off, or not the shape
        return f"what answers at {pin.endpoint} is not a model server this can read ({type(exc).__name__})"
    return problem


def ask(pin: LocalPin, state: Any, questions: Mapping[str, Question], *, timeout_s: float,
        post: Post | None = None, pin_problem: PinProblem | None = None) -> Reply:
    """One request to the pinned model. `post` and `pin_problem` are seams tests replace."""
    body = request_body(pin.tag, state, questions)
    problem = (pin_problem or _pin_problem)(pin)
    if problem:
        raise Unavailable(problem)
    try:
        raw = (post or _post)(pin.endpoint + PATH, body, timeout_s)
    except ValueError:
        raise InvalidAnswer("the response is not JSON") from None
    except (OSError, http.client.HTTPException) as exc:     # refused, timed out, cut off, or not a 200
        raise Unavailable(f"{pin.tag} did not answer ({type(exc).__name__}: {exc})") from None
    return parse_reply(questions, raw)


def digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _kept(doc: Mapping[str, Any], questions: Mapping[str, Question], reply: Reply) -> list[dict[str, Any]]:
    """The answers without a word of the caller's: each question by its place in the request, each option by its
    place in the question (a yes/no is 0 for yes, 1 for no). Whoever holds the request can read them back."""
    out = []
    for name in questions:
        a, chances = reply.answers[name], list(reply.answers[name].probabilities.values())
        out.append({"type": doc["answers"][name]["type"], "pick": chances.index(max(chances)),
                    "probabilities": [round(p, 6) for p in chances], "confidence": round(a.confidence, 4)})
    return out


def record(root: Path, row: Mapping[str, Any]) -> bool:
    """Append one record, readable by its owner only. False when it cannot be written: the answer stands."""
    path = main_root(root) / LOG
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
    except OSError as exc:
        sys.stderr.write(f"jev typed: the decision was not recorded ({exc})\n")
        return False
    return True


def records(root: Path) -> list[dict[str, Any]]:
    """What has been recorded, in the main checkout whichever worktree asks; a missing record is an empty one."""
    return list(read(main_root(root) / LOG))


def status(fleet: dict[str, Any], *, env: Mapping[str, str] | None = None,
           pin_problem: PinProblem | None = None) -> dict[str, Any]:
    """Whether a question would be answered now, and if not, why. Asks the server only when a model is set."""
    try:
        cfg = load_typed(fleet, env)
    except JevError as exc:
        return {"ready": False, "mode": "off", "model": None, "reason": str(exc)}
    reason = ("typed questions are off (_data/fleet.yml jev.typed.mode)" if cfg.mode == "off"
              else "no decision model is pinned (_data/fleet.yml jev.typed.model)" if cfg.pin is None
              else (pin_problem or _pin_problem)(cfg.pin))
    return {"ready": reason is None, "mode": cfg.mode, "model": cfg.pin.model if cfg.pin else None, "reason": reason}


def answer(request: Any, *, fleet: dict[str, Any], root: Path = ROOT, caller: str = "", about: str = "",
           post: Post | None = None, env: Mapping[str, str] | None = None,
           pin_problem: PinProblem | None = None) -> dict[str, Any]:
    """A whole System One request in, its response out, one record written. What the CLI and the HTTP API run.
    `about` is the hub's own reference for what was asked about (`owner/repo#n`), so a result can be joined to it.

    The response adds `jev`: the decision's id, the mode, the milliseconds it took (the pin check
    included), and whether it was recorded. The record holds digests of the state and the questions, never their text
    or the names in them."""
    if not isinstance(request, Mapping):
        raise InvalidQuestion("the request must be an object with `state` and `questions`")
    extra = sorted(set(request) - {"model", "state", "questions"})
    if extra:
        raise InvalidQuestion(f"the request has fields this API does not take: {', '.join(map(repr, extra))}")
    questions = parse_questions(request.get("questions"))
    cfg = load_typed(fleet, env)
    if cfg.mode == "off" or cfg.pin is None:
        raise Unavailable(str(status(fleet, env=env)["reason"]))
    if request.get("model") not in (None, "", cfg.pin.model, cfg.pin.tag):
        raise InvalidQuestion(f"the model is set in _data/fleet.yml jev.typed.model ({cfg.pin.model}); leave `model` out")
    started = time.monotonic()
    row = {"schema": "typed-decision/v1", "decision_id": str(uuid.uuid4()), "caller": caller[:80], "mode": cfg.mode,
           "asked_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "model": cfg.pin.model,
           "model_digest": cfg.pin.digest, "questions": len(questions), "acted_on": False,
           "questions_sha256": digest(request["questions"]), "input_sha256": digest(request.get("state")),
           "cost_usd": 0, "cost_source": "local", **({"about": about} if about else {})}
    try:
        reply = ask(cfg.pin, request.get("state"), questions, timeout_s=cfg.timeout_s, post=post, pin_problem=pin_problem)
    except (Unavailable, InvalidAnswer) as exc:
        record(root, {**row, "outcome": type(exc).__name__, "latency_ms": round(1000 * (time.monotonic() - started), 1)})
        raise
    latency = round(1000 * (time.monotonic() - started), 1)
    doc = reply_doc(questions, reply)
    kept = record(root, {**row, "outcome": "answered", "latency_ms": latency, "usage": doc["usage"],
                         "answers": _kept(doc, questions, reply)})
    return {**doc, "jev": {"decision_id": row["decision_id"], "mode": cfg.mode, "latency_ms": latency, "recorded": kept}}


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def add_arguments(ap: argparse.ArgumentParser) -> None:
    sub = ap.add_subparsers(dest="action", required=True)
    sub.add_parser("status", help="whether a question would be answered now, and why not")
    p = sub.add_parser("ask", help="answer one request (JSON with `state` and `questions`)")
    p.add_argument("file", help="the request's file, or - for stdin")
    p = sub.add_parser("triage", help="ask, in shadow, which issues the rules give to an agent need the owner first")
    p.add_argument("--limit", type=int, default=0, help="ask about at most this many new issues (default: all)")
    p.add_argument("--json", action="store_true")


def main(args: argparse.Namespace) -> int:
    fleet = load_fleet()
    if args.action == "status":
        doc = status(fleet)
        print(json.dumps(doc, indent=1))
        return 0 if doc["ready"] else 1
    if args.action == "triage":
        from .. import triage  # noqa: PLC0415  one question of many; it reads the queue and the lake
        return triage.main(args, fleet)
    try:
        text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
        print(json.dumps(answer(json.loads(text), fleet=fleet, caller="cli"), indent=1))
    except (InvalidQuestion, InvalidAnswer, OSError, ValueError) as exc:
        print(f"jev typed: {exc}", file=sys.stderr)
        return 2 if not isinstance(exc, InvalidAnswer) else 1
    return 0
