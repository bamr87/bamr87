"""The local LLM judge: one pattern (template, samples, counts, rule hits, what else was logged around it) → a
verdict in a fixed JSON schema, through Ollama's structured output at temperature 0.

Ollama is a systemd user unit that does not start at boot on x870e (VRAM stays free for games). With
`ollama = "on-demand"` the judge starts it when there is work and stops it again after `stop_idle` seconds without
any (only if it was the one that started it, and only when no model is loaded, i.e. nobody else is using it).
While a Steam game runs (`games = "pause"`) nothing is sent at all; the queue waits and the rules keep alerting."""
from __future__ import annotations

import json
import subprocess
import time

from ..collectors.steam import steam
from ..otlp import OFF, Span
from ..util import http, jget

VERDICTS = ["noise", "benign", "degraded", "suspicious", "critical"]
CATEGORIES = ["security", "hardware", "service", "system", "network", "config", "noise"]
SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": VERDICTS},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "category": {"type": "string", "enum": CATEGORIES},
        "title": {"type": "string"},
        "explanation": {"type": "string"},
        "action": {"type": "string"},
    },
    "required": ["verdict", "confidence", "category", "title", "explanation", "action"],
}

SYSTEM = """You triage Linux journal log patterns for one machine and decide whether its owner must look.

{machine}

Verdicts:
- noise: harmless, repetitive, expected on this setup; nothing to do except maybe silence it
- benign: a normal event worth recording (a login, a service the owner restarted)
- degraded: something is broken or wasting resources and should be fixed, but it is not dangerous
- suspicious: could be an intrusion, misuse or tampering (auth failures from unknown sources, new accounts,
  firewall or ssh changes, unexpected privileged activity)
- critical: data loss, failing hardware, a breach, or an outage happening now
Prefer the least alarming verdict the evidence supports. "suspicious" needs a security angle. Hardware errors
(disk I/O, GPU resets, machine checks) and kernel bugs are at least degraded. A rule that fired is a strong hint.

Answer in JSON only. confidence: 0 to 1. title: at most 80 characters. explanation: 1-3 sentences, what it means
and the likely cause. action: one concrete next step for this machine (a command or a setting), or "none".
Never suggest weakening security (chmod 666, disabling auth or the firewall)."""


def llm_attrs(body: dict, url: str) -> dict:
    """OpenInference attributes of an Ollama /api/chat request."""
    a = {"llm.provider": "ollama", "llm.system": "ollama", "llm.model_name": body["model"], "url.full": f"{url}/api/chat",
         "llm.invocation_parameters": json.dumps({**body["options"], "keep_alive": body["keep_alive"],
                                                  "think": body.get("think"), "format": "json schema (verdict)"}),
         "input.value": json.dumps(body["messages"], ensure_ascii=False), "input.mime_type": "application/json"}
    for i, msg in enumerate(body["messages"]):
        a[f"llm.input_messages.{i}.message.role"] = msg["role"]
        a[f"llm.input_messages.{i}.message.content"] = msg["content"]
    return a


def llm_result(out: dict) -> dict:
    """…and of its answer: the message, token counts and Ollama's own timings (nanoseconds → seconds)."""
    content = (out.get("message") or {}).get("content", "")
    p, c = out.get("prompt_eval_count"), out.get("eval_count")
    a = {"output.value": content, "output.mime_type": "application/json",
         "llm.output_messages.0.message.role": "assistant", "llm.output_messages.0.message.content": content,
         "llm.token_count.prompt": p, "llm.token_count.completion": c,
         "llm.token_count.total": p + c if p is not None and c is not None else None}
    for k in ("total_duration", "load_duration", "prompt_eval_duration", "eval_duration"):
        if out.get(k) is not None:
            a[f"ollama.{k.replace('_duration', '')}_seconds"] = round(out[k] / 1e9, 3)
    if c and out.get("eval_duration"):
        a["ollama.tokens_per_second"] = round(c / (out["eval_duration"] / 1e9), 1)
    return a


class LLM:
    def __init__(self, t: dict, machine: str, store=None) -> None:
        self.c = t["llm"]
        self.machine = machine
        self.store = store
        # a daemon restart must not forget that triage started the unit, or it would never stop it again; but only an
        # on-demand unit is triage's to stop: after a switch to "running", others (ragio, Claude Code) count on it
        if self.c["ollama"] != "on-demand" and store and store.get("ollama_started"):
            store.put("ollama_started", "")
        self.started_unit = bool(store and store.get("ollama_started") == "1" and subprocess.run(
            ["systemctl", "--user", "is-active", "--quiet", self.c["unit"]]).returncode == 0)
        self.last_work = time.time()
        self.calls: list[float] = []
        self.state = "idle"          # why it can or can't run right now, for status
        self.games: tuple[float, list] = (0.0, [])

    # ---- can we run? -------------------------------------------------------------------------------------------
    def gaming(self) -> list[str]:
        if time.time() - self.games[0] > 15:
            self.games = (time.time(), steam([]).get("games") or [])
        return self.games[1]

    def up(self) -> bool:
        st, _, _ = http(f"{self.c['url']}/api/version", timeout=2)
        return st == 200

    def ready(self) -> bool:
        """True when a call can go out now; self.state says why not."""
        if self.c["ollama"] == "off":
            self.state = "off ([triage.llm] ollama = off)"
            return False
        if self.c["games"] == "pause" and (g := self.gaming()):
            self.state = f"paused: game running ({', '.join(g)})"
            return False
        cut = time.time() - 3600
        self.calls = [t for t in self.calls if t >= cut]
        if len(self.calls) >= self.c["max_per_hour"]:
            self.state = f"rate limit: {len(self.calls)} calls in the last hour"
            return False
        if self.up():
            self.state = "ready"
            return True
        if self.c["ollama"] != "on-demand":
            self.state = "ollama not running (ollama = running: not starting it)"
            return False
        self.state = f"starting {self.c['unit']}"
        r = subprocess.run(["systemctl", "--user", "start", self.c["unit"]], capture_output=True, text=True, timeout=320)
        if r.returncode:
            self.state = f"could not start {self.c['unit']}: {r.stderr.strip()[:200]}"
            return False
        self.started_unit = True
        if self.store:
            self.store.put("ollama_started", "1")
        for _ in range(60):
            if self.up():
                self.state = "ready"
                return True
            time.sleep(1)
        self.state = f"{self.c['unit']} started but {self.c['url']} is not answering"
        return False

    def idle(self) -> None:
        """Stop the unit we started once there has been no work for stop_idle seconds and no model is loaded."""
        if not self.started_unit or time.time() - self.last_work < self.c["stop_idle"]:
            return
        ps = jget(f"{self.c['url']}/api/ps", timeout=3)
        if ps and ps.get("models"):
            return   # someone (maybe not us) has a model loaded; keep_alive will unload it, then we stop
        subprocess.run(["systemctl", "--user", "stop", self.c["unit"]], capture_output=True, timeout=60)
        self.started_unit = False
        if self.store:
            self.store.put("ollama_started", "")
        self.state = f"stopped {self.c['unit']} after {self.c['stop_idle'] // 60:.0f} idle min"

    # ---- judge ---------------------------------------------------------------------------------------------
    def judge(self, prompt: str, span: Span = OFF) -> dict:
        """One verdict. `span` (the judgment's trace) gets a child LLM span: messages, parameters, tokens, timings."""
        body = {"model": self.c["model"], "stream": False, "format": SCHEMA, "keep_alive": self.c["keep_alive"],
                "options": {"temperature": 0, "num_ctx": int(self.c["num_ctx"])},
                "messages": [{"role": "system", "content": SYSTEM.format(machine=self.machine)},
                             {"role": "user", "content": prompt}]}
        if not self.c.get("think", False):
            body["think"] = False
        self.calls.append(time.time())
        self.last_work = time.time()
        t = time.monotonic()
        with span.child("ollama.chat", "LLM", llm_attrs(body, self.c["url"])) as s:
            st, raw, _ = http(f"{self.c['url']}/api/chat", timeout=float(self.c["timeout"]), body=body)
            if st != 200:
                if st == 400 and b"think" in raw and "think" in body:   # a model without thinking support
                    body.pop("think")
                    st, raw, _ = http(f"{self.c['url']}/api/chat", timeout=float(self.c["timeout"]), body=body)
                if st != 200:
                    raise RuntimeError(f"ollama {st}: {raw[:200].decode(errors='replace')}")
            out = json.loads(raw)
            s.set(llm_result(out))
        v = json.loads(out["message"]["content"])
        conf = float(v.get("confidence") or 0)
        v["confidence"] = round(conf / 100 if conf > 1 else conf, 2)   # some models answer in percent anyway
        if v.get("verdict") not in VERDICTS:
            raise RuntimeError(f"no verdict in {out['message']['content'][:200]}")
        v["title"] = str(v.get("title") or "")[:120]
        v["seconds"] = round(time.monotonic() - t, 1)
        v["model"] = self.c["model"]
        v["tokens"] = [out.get("prompt_eval_count"), out.get("eval_count")]
        self.last_work = time.time()
        return v
