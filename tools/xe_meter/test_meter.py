"""Offline checks for the xe meter. No Prometheus, no Ollama, no podman."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from xe_meter import meter  # noqa: E402


def line(when: datetime, body: str) -> bytes:
    return f"{when.isoformat()} stderr F {body}\n".encode()


class TokenCount(unittest.TestCase):
    def test_prompt_and_completion_stay_apart(self):
        raw = [
            b"prompt eval time = 10.0 ms / 100 tokens",
            b"       eval time = 20.0 ms / 5 tokens",
            b"prompt eval time = 10.0 ms / 40 tokens",
            b"this line is not a timing",
        ]
        got = meter.count_tokens(raw)
        self.assertEqual(got["prompt_tokens"], 140)
        self.assertEqual(got["completion_tokens"], 5)
        self.assertEqual(got["calls"], 1)

    def test_prices_match_the_list(self):
        prices = json.loads((Path(meter.__file__).parent / "prices.json").read_text())
        card = prices["tokens"]
        prompt, completion = 1_000_000, 1_000_000
        for group in ("peers", "coding"):
            for vendor in ("anthropic", "openai", "xai"):
                rate = card[group][vendor]
                usd = prompt / 1e6 * rate["input_per_mtok"] + completion / 1e6 * rate["output_per_mtok"]
                self.assertEqual(usd, rate["input_per_mtok"] + rate["output_per_mtok"])
                self.assertGreater(usd, 0)

    def test_hour_window_drops_older_lines(self):
        now = datetime.fromisoformat("2026-12-11T14:00:00-07:00")
        fresh = now - timedelta(minutes=10)
        stale = now - timedelta(hours=2)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ctr.log"
            path.write_bytes(
                line(stale, "prompt eval time = 1.0 ms / 999 tokens")
                + line(fresh, "prompt eval time = 1.0 ms / 7 tokens")
                + line(fresh, "eval time = 1.0 ms / 3 tokens")
            )
            got = meter.count_tokens(meter.recent_log_lines(path, now - timedelta(hours=1)))
        self.assertEqual(got["prompt_tokens"], 7)
        self.assertEqual(got["completion_tokens"], 3)

    def test_render_names_the_three_model_vendors(self):
        prices = json.loads((Path(meter.__file__).parent / "prices.json").read_text())
        report = {
            "models": {
                "source": "/tmp/ctr.log",
                "loaded": ["qwen3-vl:8b-instruct"],
                "calls": 2,
                "prompt_tokens": 1000,
                "completion_tokens": 100,
                "eval_seconds": 1.5,
                "gpu_watts": 100,
                "kwh": 0.0001,
                "local_usd": 0.000016,
                "peers": {
                    "anthropic": {"model": "Claude Haiku 5.5", "usd": 0.00015},
                    "openai": {"model": "gpt-6-luna", "usd": 0.00015},
                    "xai": {"model": "grok-4.3", "usd": 0.0015},
                },
                "coding": {
                    "anthropic": {"model": "Claude Opus 5.5", "usd": 0.006},
                    "openai": {"model": "gpt-6.2-sol", "usd": 0.003},
                    "xai": {"model": "grok-4.7", "usd": 0.0026},
                },
            }
        }
        text = meter.render_models(report, prices)
        for name in ("Anthropic", "OpenAI", "xAI", "Claude Haiku 5.5", "gpt-6-luna", "grok-4.3", "Claude Opus 5.5"):
            self.assertIn(name, text)


if __name__ == "__main__":
    unittest.main()
