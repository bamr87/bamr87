#!/usr/bin/env python3
# ============================================================================
# File:          tools/test_twindash_llm.py
# Description:   Tests for twindash's local LLM board: what the collector makes
#                of Ollama's log, how it tells the model and the client of a
#                request, and that triage only stops an Ollama it may stop.
#                Bare interpreter; no network, no Ollama, no systemd.
# Author:        bamr87
# Created:       2026-12-21
# Last Modified: 2026-12-21
# Version:       1.0.0
# Usage:         python3 tools/test_twindash_llm.py
# ============================================================================

import os
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "twindash"))
from twindash import boards, config, grafana  # noqa: E402
from twindash.collectors import llm  # noqa: E402
from twindash.triage import llm as judge  # noqa: E402

T0 = 1_800_000_000.0
CHAT = {"name": "qwen2.5:14b", "expires_at": "2027-01-15T09:00:00Z", "size": 100, "size_vram": 90, "context_length": 4096,
        "details": {"family": "qwen2", "parameter_size": "14.8B", "quantization_level": "Q4_K_M"}}
EMBED = {"name": "nomic-embed-text:latest", "expires_at": "2027-01-15T09:00:00Z", "size": 10, "size_vram": 10,
         "details": {"family": "nomic-bert"}}


def stamp(at: float) -> bytes:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(at)).encode() + f"{at % 1:.6f}".encode()[1:] + b"Z"


def generate(log: llm.OllamaLog, end: float, took: str = "11.44s", seconds: float = 11.44, began: float = 9.97,
             path: str = "/api/generate", status: int = 200, ip: str = "10.89.1.67", task: int = 0) -> None:
    """The lines one generation writes, as Ollama 0.40 wrote them on 2026-12-21."""
    at = stamp(end - seconds + began)
    for text in (b"slot launch_slot_: id  0 | task -1 | sampler chain: logits -> dist",
                 b"slot launch_slot_: id  0 | task %d | processing task, is_child = 0",
                 b"slot   operator(): id  0 | task %d | new prompt, n_ctx_slot = 4096, n_keep = 4, task.n_tokens = 515",
                 b"slot   operator(): id  0 | task %d | cached n_tokens = 172, memory_seq_rm [172, end)",
                 b"slot   operator(): id  0 | task %d | cached n_tokens = 400, memory_seq_rm [400, end)"):
        log.line(text % task if b"%d" in text else text, at)
    at = stamp(end)
    for text in (b"slot print_timing: id  0 | task %d | prompt eval time =     109.50 ms /   343 tokens (    0.32 ms per token,  3132.45 tokens per second)",
                 b"slot print_timing: id  0 | task %d |        eval time =    2519.59 ms /   217 tokens (   11.66 ms per token,    85.73 tokens per second)",
                 b"slot print_timing: id  0 | task %d |       total time =    2629.09 ms /   560 tokens",
                 b"slot      release: id  0 | task %d | stop processing: n_tokens = 731, truncated = 0"):
        log.line(text % task, at)
    log.line(f'[GIN] 2026/12/21 - 16:59:55 | {status} | {took:>10} | {ip:>15} | POST     "{path}"'.encode(), at)


class Log(unittest.TestCase):
    def setUp(self):
        self.log = llm.OllamaLog()

    def test_a_generation(self):
        generate(self.log, T0)
        (r,) = self.log.ended
        (t,) = r["tasks"]
        self.assertAlmostEqual(r["end"], T0, places=3)
        self.assertAlmostEqual(r["took"], 11.44)
        self.assertEqual((t.prompt, t.cached, t.evaluated, t.output), (515, 172, 343, 217))
        self.assertAlmostEqual(t.gen_seconds, 2.51959)
        self.assertEqual((self.log.req, self.log.err, self.log.gen_tps), (1, 0, 85.73))
        self.assertEqual(self.log.running, {})

    def test_durations(self):
        for text, want in (("73.799µs", 73.799e-6), ("1.72ms", 0.00172), ("201ms", 0.201), ("2.61s", 2.61), ("1m23s", 83), ("1h2m3s", 3723), ("2m0s", 120)):
            with self.subTest(text):
                self.log.ended.clear()
                self.log.line(f'[GIN] 2026/12/21 - 16:59:55 | 200 | {text:>12} | 10.89.1.67 | POST "/api/chat"'.encode())
                self.assertAlmostEqual(self.log.ended[0]["took"], want)

    def test_polls_and_other_endpoints_are_not_requests(self):
        for path in ("/api/ps", "/api/tags", "/api/version"):
            self.log.line(f'[GIN] 2026/12/21 - 16:59:55 | 200 | 70µs | 10.89.1.67 | GET "{path}"'.encode())
        self.assertEqual(self.log.req, 0)
        self.log.line(b'[GIN] 2026/12/21 - 16:59:55 | 200 | 1.2s | 10.89.1.67 | POST "/api/pull"')
        self.assertEqual((self.log.req, self.log.ended), (1, []))

    def test_an_embedding_of_several_texts_is_one_request(self):
        for i, n in ((0, 5), (2, 7)):
            for text in (b"processing task, is_child = 0", b"new prompt, n_ctx_slot = 2048, n_keep = 0, task.n_tokens = %d" % n,
                         b"cached n_tokens = 0, memory_seq_rm [0, end)", b"stop processing: n_tokens = %d, truncated = 0" % n):
                self.log.line(b"slot launch_slot_: id  0 | task %d | " % i + text)
        self.log.line(b'[GIN] 2026/12/21 - 16:39:38 | 200 | 6.56ms | 10.89.1.67 | POST "/api/embed"')
        s = llm.Server("ollama")
        s.count(self.log.ended[0], "ragio-app", EMBED["name"])
        self.assertEqual((s.recent[0]["prompt"], s.recent[0]["output"], s.recent[0]["tps"]), (12, 0, None))


class Attribution(unittest.TestCase):
    def setUp(self):
        self.s = llm.Server("ollama")
        self.s.ips, self.s.ips_at = {"10.89.1.67": "", "10.89.1.70": "fleet-console-1"}, time.time()

    def tick(self, *models):
        with mock.patch.object(llm, "jget", return_value={"models": [dict(m) for m in models]}):
            self.s.tick("http://x", 11434, {}, 0, {})

    def moved(self, model, minute):
        return {**model, "expires_at": f"2027-01-15T09:{minute:02}:00Z"}

    def test_the_model_whose_expiry_moved(self):
        other = {**CHAT, "name": "qwen3:8b"}
        self.tick(CHAT, other)
        generate(self.s.log, time.time())
        self.tick(CHAT, self.moved(other, 5))
        self.assertEqual(self.s.recent[0]["model"], "qwen3:8b")

    def test_an_embedding_and_an_answer_in_one_tick(self):
        self.tick(CHAT, EMBED)
        now = time.time()
        generate(self.s.log, now, path="/api/embed", task=1)
        generate(self.s.log, now, path="/api/chat", task=2)
        self.tick(self.moved(CHAT, 5), self.moved(EMBED, 5))
        self.assertEqual([r["model"] for r in self.s.recent], [CHAT["name"], EMBED["name"]])

    def test_two_that_could_be_it_are_not_guessed(self):
        other = {**CHAT, "name": "qwen3:8b"}
        self.tick(CHAT, other)
        generate(self.s.log, time.time())
        self.tick(self.moved(CHAT, 5), self.moved(other, 5))
        self.assertEqual(self.s.recent[0]["model"], "several")

    def test_the_move_was_seen_a_tick_before_the_line(self):
        other = {**CHAT, "name": "qwen3:8b"}
        self.tick(CHAT, other)
        self.tick(CHAT, self.moved(other, 5))
        generate(self.s.log, time.time())
        self.tick(CHAT, self.moved(other, 5))
        self.assertEqual(self.s.recent[0]["model"], "qwen3:8b")

    def test_the_model_the_log_says_loaded(self):
        """Its answer done, qwen2.5 was evicted for the next model before anyone asked /api/ps (2026-12-21, 10:08:09)."""
        other = {**CHAT, "name": "qwen3:8b"}
        self.tick()
        now = time.time()
        self.s.log.line(b'time=x level=INFO msg="template selection" model=registry.ollama.ai/library/qwen2.5:14b selected=y', stamp(now - 5))
        generate(self.s.log, now - 2)
        self.tick(other)
        self.assertEqual(self.s.recent[0]["model"], CHAT["name"])

    def test_the_model_that_was_unloaded_since(self):
        other = {**CHAT, "name": "qwen3:8b"}
        self.tick(CHAT)
        generate(self.s.log, time.time())
        self.tick(other)
        self.assertEqual(self.s.recent[0]["model"], CHAT["name"])

    def test_the_client_whose_socket_spoke_when_the_request_began(self):
        now = time.time()
        row = lambda port, pid, proc, sent, got: (  # noqa: E731
            f'0 0 127.0.0.1:{port} 127.0.0.1:11434 users:(("{proc}",pid={pid},fd=9))\n\t cubic lastsnd:{int(sent * 1000)} '
            f'lastrcv:{int((got or 0) * 1000)} bytes_sent:4201 ' + (f"bytes_received:{99 if got else 0}\n"))
        text = row(1, 11, "uvicorn", 60, 55) + row(2, 12, "triage", 11.44, None) + row(3, os.getpid(), "python3", 32.6, 0.01)
        self.s.port = 11434
        with mock.patch.object(llm, "client_name", side_effect=lambda pid, proc, _: proc), \
                mock.patch.object(llm, "run", return_value=text) as ss:
            self.s.look()
            self.s.look()
        self.assertEqual([c.args[0][1] for c in ss.call_args_list], ["-tinH", "-tinpH", "-tinH"])   # owners once
        generate(self.s.log, now)
        generate(self.s.log, now - 30, seconds=2.6, took="2.6s", began=0.1, task=3)
        self.tick(CHAT)
        self.assertEqual([r["client"] for r in self.s.recent], ["unknown", "triage"])

    def test_near_is_not_the_same(self):
        """ragio asked 60 ms after another program's request began (2026-12-21, 10:14:47)."""
        now = time.time()
        self.s.seen = {("a", "sent", 1): (now - 0.94, "ragio-app")}
        generate(self.s.log, now, took="1.00s", seconds=1.0, began=0.0)
        self.tick(CHAT)
        self.assertEqual(self.s.recent[0]["client"], "unknown")

    def test_what_a_socket_did_counts_once(self):
        """A call that opened and closed unseen, milliseconds after ragio's, is not ragio's (2026-12-21, 10:10:38)."""
        now = time.time()
        self.s.seen = {("a", "sent", 1): (now - 1.03, "ragio-app"), ("a", "received", 1): (now, "ragio-app")}
        self.s.spoke = {"a": now - 1.03}
        generate(self.s.log, now, took="1.03s", seconds=1.03, began=1.0, path="/api/embed")
        generate(self.s.log, now + 0.02, took="312µs", seconds=0.0, began=0.0, status=404, task=1)
        self.tick(EMBED)
        self.assertEqual([r["client"] for r in self.s.recent], ["unknown", "ragio-app"])

    def test_a_burst_over_one_connection(self):
        """Indexing embeds several batches between two looks; the connection stays its own."""
        now = time.time()
        self.s.seen = {("a", "sent", 1): (now - 2, "ragio-app")}
        self.s.spoke = {"a": now - 0.1}
        for i in range(8):
            generate(self.s.log, now - 1.8 + i * 0.2, took="200ms", seconds=0.2, began=0.0, path="/api/embed", task=i)
        generate(self.s.log, now + 1, took="200ms", seconds=0.2, began=0.0, path="/api/embed", task=9)
        self.tick(EMBED)
        self.assertEqual([r["client"] for r in self.s.recent], ["unknown"] + ["ragio-app"] * 8)

    def test_a_refused_request_is_no_models(self):
        self.tick(EMBED)
        self.s.log.line(b'[GIN] 2026/12/21 - 17:07:00 | 404 | 312us | 10.89.1.67 | POST "/api/generate"'.replace(b"us", "µs".encode()))
        self.tick(EMBED)
        self.assertEqual((self.s.recent[0]["model"], self.s.recent[0]["status"]), ("none", 404))

    def test_a_container_on_its_network(self):
        generate(self.s.log, time.time(), ip="10.89.1.70")
        self.tick(CHAT)
        self.assertEqual(self.s.recent[0]["client"], "fleet-console-1")

    def test_waited_and_the_totals(self):
        generate(self.s.log, time.time(), status=500)
        self.tick(CHAT)
        self.assertAlmostEqual(self.s.recent[0]["waited"], 9.97, places=2)
        self.assertAlmostEqual(self.s.recent[0]["tps"], 217 / 2.51959)
        self.assertEqual(self.s.total("tokens_total", kind="output"), 217)
        self.assertEqual(self.s.total("requests_failed_total"), 1)
        total = lambda: next(v for n, v, _ in self.s.metrics() if n == "requests_total")  # noqa: E731
        self.assertEqual(total(), 0)      # a new series starts at 0, or increase() never sees its first requests
        self.s.born = dict.fromkeys(self.s.born, time.monotonic() - llm.BORN - 1)
        self.assertEqual(total(), 1)

    def test_a_runner_that_died_is_not_still_running(self):
        self.s.log.line(b"slot launch_slot_: id  0 | task 9 | processing task, is_child = 0")
        self.tick(CHAT)
        self.assertEqual(len(self.s.request_rows()), 1)
        self.tick()
        self.assertEqual(self.s.request_rows(), [])

    def test_ollama_off(self):
        with mock.patch.object(llm, "jget", return_value=None):
            self.s.tick("http://x", 11434, {}, 0, {})
        self.assertIn(("up", 0, {"server": "ollama"}), self.s.metrics())
        self.assertEqual(self.s.model_rows(), [])


class ClientName(unittest.TestCase):
    def name(self, cgroup, cmdline="", proc="python3"):
        with mock.patch.object(llm, "read", side_effect=lambda p, *_: cgroup if p.endswith("cgroup") else cmdline):
            return llm.client_name(1, proc, {"c254ca5eef84": "ragio-app"})

    def test_names(self):
        app = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/"
        for want, args in {
            "ragio-app": ("0::/user.slice/libpod-c254ca5eef84897c48b09a.scope/container",),
            "twindash-triage": (app + "twindash-triage.service",),
            "ask.py": (app + "app-flatpak-code.scope", "python3\0-u\0/home/x/ask.py\0hello\0"),
            "ragio": (app + "x.scope", "python3\0-m\0ragio\0ask\0"),
            "python3": (app + "x.scope", "python3\0-c\0print(1)\0"),
            "curl": (app + "x.scope", "curl\0http://x\0", "curl"),
        }.items():
            with self.subTest(want):
                self.assertEqual(self.name(*args), want)


class Board(unittest.TestCase):
    def setUp(self):
        self.cfg = config.load(os.path.join(HERE, "twindash", "machines", "x870e.toml"))

    def test_the_board_is_there_and_valid(self):
        built = boards.build(self.cfg)
        self.assertEqual(built[-1].uid, "xe-llm")
        self.assertEqual(grafana.check(built), [])

    def test_no_ollama_no_board(self):
        self.cfg["apps"] = [a for a in self.cfg["apps"] if a["kind"] != "ollama"]
        self.assertNotIn("llm", [b.key for b in boards.build(self.cfg)])


class Triage(unittest.TestCase):
    """The unit is triage's to stop only when it is on-demand and triage started it."""

    def judge(self, mode):
        state = {"ollama_started": "1"}
        store = mock.Mock(get=lambda k, d="": state.get(k, d), put=state.__setitem__)
        c = {"ollama": mode, "unit": "ollama.service", "url": "http://x", "stop_idle": 0}
        with mock.patch.object(judge.subprocess, "run", return_value=mock.Mock(returncode=0)) as run, \
                mock.patch.object(judge, "jget", return_value={"models": []}):
            j = judge.LLM({"llm": c}, "x870e", store)
            j.last_work = 0
            j.idle()
        return state["ollama_started"], ["systemctl", "--user", "stop", "ollama.service"] in [a.args[0] for a in run.call_args_list]

    def test_on_demand_is_stopped_when_idle(self):
        self.assertEqual(self.judge("on-demand"), ("", True))

    def test_running_is_left_alone_even_after_a_switch(self):
        self.assertEqual(self.judge("running"), ("", False))


if __name__ == "__main__":
    unittest.main()
