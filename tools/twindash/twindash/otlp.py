"""Traces to an OpenTelemetry backend (Arize Phoenix) over OTLP/HTTP, stdlib only: the few protobuf messages a
trace needs, encoded by hand, instead of the opentelemetry SDK a monitored machine's system python doesn't have.
(Phoenix's /v1/traces takes protobuf only, not OTLP JSON.)

  tracer = Tracer("http://127.0.0.1:6006/v1/traces", "twindash-triage", project="twindash-triage")
  with tracer.span("triage.judge", "CHAIN", {"input.value": prompt}) as root:
      with root.child("ollama.chat", "LLM") as llm:
          llm.set({"llm.model_name": model, "llm.token_count.prompt": 812})

A trace is sent when its root span ends, from a background thread: nothing waits on the backend, and a backend that
is down only costs those spans (counted in `dropped`). url "" turns sending off; spans still work. Span kinds are
OpenInference's (CHAIN, LLM, TOOL, AGENT, …), which Phoenix uses to draw and filter traces; attribute names follow
its semantic conventions (input.value, llm.input_messages.0.message.content, llm.token_count.prompt, session.id)."""
from __future__ import annotations

import json
import os
import queue
import struct
import threading
import time
import urllib.error
import urllib.request

INTERNAL, CLIENT = 1, 3          # OTel SpanKind
OK, ERROR = 1, 2                 # OTel StatusCode


# ---- protobuf: varints, tags, length-delimited fields ------------------------------------------------------
def _varint(n: int) -> bytes:
    n &= (1 << 64) - 1
    out = bytearray()
    while True:
        b, n = n & 0x7F, n >> 7
        out.append(b | 0x80 if n else b)
        if not n:
            return bytes(out)


def _tag(field: int, wire: int) -> bytes:
    return _varint(field << 3 | wire)


def _bytes(field: int, data: bytes) -> bytes:
    return _tag(field, 2) + _varint(len(data)) + data


def _str(field: int, s: str) -> bytes:
    return _bytes(field, s.encode("utf-8", "replace"))


def _uint(field: int, n: int) -> bytes:
    return _tag(field, 0) + _varint(n)


def _fixed64(field: int, n: int) -> bytes:
    return _tag(field, 1) + struct.pack("<Q", n)


def _any(v) -> bytes:
    """AnyValue: string 1, bool 2, int 3, double 4; anything else as JSON text."""
    if isinstance(v, bool):
        return _uint(2, int(v))
    if isinstance(v, int):
        return _uint(3, v)
    if isinstance(v, float):
        return _tag(4, 1) + struct.pack("<d", v)
    return _str(1, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str))


def _attrs(field: int, attrs: dict) -> bytes:
    """repeated KeyValue {key 1, value 2}; None values are left out."""
    return b"".join(_bytes(field, _str(1, k) + _bytes(2, _any(v))) for k, v in attrs.items() if v is not None)


# ---- spans ---------------------------------------------------------------------------------------------
class Span:
    def __init__(self, tracer: "Tracer", name: str, kind: str, parent: "Span | None", attrs: dict | None) -> None:
        self.tracer, self.name, self.parent = tracer, name, parent
        self.trace_id = parent.trace_id if parent else os.urandom(16)
        self.span_id = os.urandom(8)
        self.attrs = {"openinference.span.kind": kind, **(attrs or {})}
        self.otel_kind = CLIENT if kind == "LLM" else INTERNAL
        self.start = self.end = 0
        self.status: tuple[int, str] = (0, "")
        self.children: list[Span] = []

    @property
    def trace_hex(self) -> str:
        return self.trace_id.hex()

    def child(self, name: str, kind: str = "CHAIN", attrs: dict | None = None) -> "Span":
        s = Span(self.tracer, name, kind, self, attrs)
        self.children.append(s)
        return s

    def set(self, attrs: dict) -> None:
        self.attrs.update(attrs)

    def fail(self, message: str) -> None:
        self.status = (ERROR, message[:1000])

    def __enter__(self) -> "Span":
        self.start = time.time_ns()
        return self

    def __exit__(self, etype, e, tb) -> bool:
        self.end = time.time_ns()
        if e is not None and self.status[0] != ERROR:
            self.fail(f"{etype.__name__}: {e}")
        elif self.status[0] == 0:
            self.status = (OK, "")
        if self.parent is None:
            self.tracer.done(self)
        return False

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def encode(self) -> bytes:
        """Span: trace_id 1, span_id 2, parent_span_id 4, name 5, kind 6, start 7, end 8, attributes 9, status 15."""
        b = _bytes(1, self.trace_id) + _bytes(2, self.span_id)
        if self.parent:
            b += _bytes(4, self.parent.span_id)
        b += _str(5, self.name) + _uint(6, self.otel_kind) + _fixed64(7, self.start) + _fixed64(8, self.end or self.start)
        b += _attrs(9, self.attrs)
        code, msg = self.status
        return b + _bytes(15, (_str(2, msg) if msg else b"") + _uint(3, code))


class Tracer:
    def __init__(self, url: str, service: str, project: str = "", resource: dict | None = None) -> None:
        self.url = url
        self.resource = {"service.name": service, "openinference.project.name": project or None, **(resource or {})}
        self.q: queue.Queue = queue.Queue(maxsize=200)
        self.sent = self.dropped = 0
        self.error = ""
        if url:
            threading.Thread(target=self.loop, daemon=True).start()

    def span(self, name: str, kind: str = "CHAIN", attrs: dict | None = None) -> Span:
        return Span(self, name, kind, None, attrs)

    def done(self, root: Span) -> None:
        if not self.url:
            return
        try:
            self.q.put_nowait(root)
        except queue.Full:
            self.dropped += sum(1 for _ in root.walk())

    def request(self, spans: list[Span]) -> bytes:
        """ExportTraceServiceRequest {resource_spans 1 {resource 1 {attributes 1}, scope_spans 2 {scope 1, spans 2}}}."""
        scope = _bytes(1, _str(1, "twindash") + _str(2, "1"))
        scope_spans = scope + b"".join(_bytes(2, s.encode()) for s in spans)
        return _bytes(1, _bytes(1, _attrs(1, self.resource)) + _bytes(2, scope_spans))

    def loop(self) -> None:
        while True:
            spans = list(self.q.get().walk())
            req = urllib.request.Request(self.url, data=self.request(spans),
                                         headers={"content-type": "application/x-protobuf"})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    r.read()
                self.sent += len(spans)
                self.error = ""
            except (OSError, ValueError, urllib.error.HTTPError) as e:
                self.dropped += len(spans)
                self.error = f"{type(e).__name__}: {e}"[:200]


OFF = Tracer("", "off").span("off")    # a parent for code that traces only when given a real span
