#!/usr/bin/env python3
"""
Fixture tests for tools/jev/judge.py — the merge-intent judge, a role of the
node's pinned local model (constitution § 30.3). Offline: Ollama is replaced
by a fake `post`, the pin check by a fake `pin_problem`, so these run in CI
where no model exists. The judge's real accuracy is its eval set's job
(test/evals/jev-merge-judge, `tools/evals.py run jev-merge-judge`).

Run: python3 tools/test_jev_judge.py
"""
from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.jev import judge as J  # noqa: E402
from tools.jev.common import JevError, LocalPin, load_fleet  # noqa: E402

DIGEST, WEIGHTS = "sha256:" + "a" * 64, "sha256:" + "b" * 64
PIN = LocalPin("tiny", "tiny:latest", DIGEST, WEIGHTS, "http://127.0.0.1:11434", 32768, 8192)
JUDGE = J.JudgeConfig(role="jev-merge-judge", model="tiny", status="shadow", max_chars=6000, timeout_s=60,
                      pin=PIN)
BASE = "def cap(items):\n    n = len(items)\n    return min(n, 100)\n"
OURS = "def cap(items):\n    count = len(items)\n    return min(count, 100)\n"
THEIRS = "def cap(items):\n    n = len(items)\n    return min(n, 250)\n"
COMBINED = "def cap(items):\n    count = len(items)\n    return min(count, 250)\n"
DROPPED = "def cap(items):\n    count = len(items)\n    return min(count, 100)\n"


def _fleet(**judge) -> dict:
    spec = {"role": "jev-merge-judge", "model": "tiny", "status": "shadow", "max_chars": 6000, "timeout_s": 60}
    spec.update(judge)
    return {"ai_models": {"allowed": {"local": ["tiny"]},
                          "local": {"tiny": {"tag": "tiny:latest", "digest": DIGEST, "weights": WEIGHTS,
                                             "endpoint": "http://127.0.0.1:11434", "context": 32768,
                                             "output": 8192, "evals": ["jev-merge-judge"]}}},
            "observability": {"traces": {"evaluators": {"judge": spec}}}}


def _refused(fleet: dict, needle: str) -> None:
    try:
        J.load_judge(fleet)
    except JevError as exc:
        assert needle in str(exc), exc
        return
    raise AssertionError(f"load_judge accepted a judge it must refuse ({needle})")


def _answer(ours_kept: bool, theirs_kept: bool, seen: list | None = None):
    def post(url, body, timeout):
        if seen is not None:
            seen.append((url, body, timeout))
        content = {"explanation": "checked", "ours_kept": ours_kept, "theirs_kept": theirs_kept}
        return {"message": {"content": json.dumps(content)}}
    return post


def test_the_hub_judge_is_a_pinned_local_role_in_shadow():
    judge = J.load_judge(load_fleet())
    assert judge.model in load_fleet()["ai_models"]["allowed"]["local"]
    assert judge.status in J.STATUSES and judge.role == "jev-merge-judge"
    if judge.status == "shadow":
        assert judge.annotation_name == "merge_intent.shadow", "a shadow verdict must never read as a grade"


def test_the_judge_is_refused_without_its_pin_its_eval_set_or_a_status():
    _refused(_fleet(model="other"), "not an ai_models.local pin")
    _refused(_fleet(status="maybe"), "status must be one of")
    fleet = _fleet()
    fleet["ai_models"]["local"]["tiny"]["evals"] = ["jev-tier1-local"]
    _refused(fleet, "must name the judge's eval set")
    _refused(_fleet(max_chars=0), "positive max_chars")
    assert J.load_judge(_fleet(status="active")).annotation_name == "merge_intent"


def test_evidence_states_what_a_program_can_know_for_certain():
    ours = J.evidence(BASE, OURS, DROPPED, THEIRS)
    assert any("'count = len(items)': in RESULT" in f for f in ours), ours
    theirs = J.evidence(BASE, THEIRS, DROPPED, OURS)
    assert any("'return min(n, 250)': NOT IN RESULT" in f for f in theirs), theirs
    assert any("the other side changed this line too" in f for f in theirs), theirs
    sh_base, sh_ours = "rsync -a src/ dest/\necho done\n", "rsync -a --delete src/ dest/\necho done\n"
    sh_theirs, sh_result = "set -e\nrsync -a src/ dest/\necho done\n", "set -e\nrsync -a src/ dest/\necho done\n"
    reverted = J.evidence(sh_base, sh_ours, sh_result, sh_theirs)
    assert any("this change was reverted" in f for f in reverted), reverted


def test_a_result_keeping_every_line_both_sides_wrote_is_settled_without_the_model():
    base, ours, theirs = "a\nb\n", "a\nb\nours\n", "a\nb\ntheirs\n"
    calls: list = []
    v = J.judge_merge(JUDGE, "f.txt", base, ours, theirs, "a\nb\ntheirs\nours\n", post=_answer(False, False, calls),
                      pin_problem=lambda pin: None)
    assert v.label == "keeps_both" and v.decided_by == "rule" and not calls, "a certain case must not call a model"
    assert not J.certain_keep(BASE, OURS, THEIRS, COMBINED), "a line both sides changed needs judgment"


def test_the_label_is_derived_from_the_two_answers():
    for ours, theirs, label in ((True, True, "keeps_both"), (True, False, "drops_a_side"),
                                (False, True, "drops_a_side")):
        v = J.judge_merge(JUDGE, "limits.py", BASE, OURS, THEIRS, COMBINED, post=_answer(ours, theirs),
                          pin_problem=lambda pin: None)
        assert v.label == label and v.decided_by == "model", (ours, theirs, v)
    assert J.Verdict("keeps_both", "", "m").score == 1.0 and J.Verdict("unclear", "", "m").score is None


def test_a_model_verdict_says_what_it_read_and_wrote_and_a_rule_verdict_says_nothing():
    def post(url, body, timeout):
        content = {"explanation": "checked", "ours_kept": True, "theirs_kept": False}
        return {"message": {"content": json.dumps(content)}, "prompt_eval_count": 812, "eval_count": 64}

    v = J.judge_merge(JUDGE, "limits.py", BASE, OURS, THEIRS, COMBINED, post=post, pin_problem=lambda pin: None)
    assert (v.decided_by, v.tokens_in, v.tokens_out) == ("model", 812, 64), v
    v = J.judge_merge(JUDGE, "limits.py", BASE, OURS, THEIRS, COMBINED, post=_answer(True, True),
                      pin_problem=lambda pin: None)
    assert (v.tokens_in, v.tokens_out) == (0, 0), "a server that reports no counts is not read as having counted"


def test_the_request_is_pinned_deterministic_credential_free_and_reasons_first():
    seen: list = []
    J.judge_merge(JUDGE, "limits.py", BASE, OURS, THEIRS, COMBINED, post=_answer(True, True, seen),
                  pin_problem=lambda pin: None)
    [(url, body, timeout)] = seen
    assert url == "http://127.0.0.1:11434/api/chat" and timeout == 60
    assert body["model"] == "tiny:latest" and body["options"]["temperature"] == 0 and body["think"] is False
    assert body["options"]["num_ctx"] == 32768
    assert list(body["format"]["properties"]) == ["explanation", "ours_kept", "theirs_kept"], \
        "reasoning first: asked for a label first, the model committed before it looked"
    flat = json.dumps(body).lower()
    for secret in ("authorization", "api_key", "x-api-key", "bearer"):
        assert secret not in flat, f"the judge's request must carry no credential ({secret})"
    assert "=== EVIDENCE for OURS ===" in body["messages"][1]["content"]


def test_a_pin_that_takes_typed_questions_is_asked_the_same_two_and_its_failures_are_unclear():
    typed_judge = dataclasses.replace(JUDGE, pin=dataclasses.replace(PIN, api="systemone"))
    seen: list = []

    def ask(ours: float, theirs: float):
        def post(url, body, timeout):
            seen.append((url, body, timeout))
            return {"model": "tiny", "usage": {"input_tokens": 900, "output_tokens": 2},
                    "answers": {"ours_kept": {"type": "noul", "noul": ours}, "theirs_kept": {"type": "noul", "noul": theirs}}}
        return J.judge_merge(typed_judge, "limits.py", BASE, OURS, THEIRS, COMBINED, post=post, pin_problem=lambda pin: None)

    v = ask(0.97, 0.91)
    assert (v.label, v.decided_by, v.tokens_in, v.tokens_out, v.error) == ("keeps_both", "model", 900, 2, ""), v
    assert "ours 0.97" in v.explanation
    assert ask(0.97, 0.2).label == "drops_a_side"
    url, body, timeout = seen[0]
    assert (url, timeout, sorted(body["questions"])) == ("http://127.0.0.1:11434/v1/systemone", 60, ["ours_kept", "theirs_kept"])
    assert "=== EVIDENCE for OURS ===" in body["state"]
    v = ask(0.97, 1.7)
    assert v.label == "unclear" and "not a probability" in v.error, v


def test_an_unpinned_or_failing_model_is_unclear_never_a_verdict():
    v = J.judge_merge(JUDGE, "f", BASE, OURS, THEIRS, COMBINED, post=_answer(True, True),
                      pin_problem=lambda pin: "tiny:latest is not the pinned digest")
    assert v.label == "unclear" and v.error.startswith("not judged"), v

    def down(url, body, timeout):
        raise OSError("connection refused")
    v = J.judge_merge(JUDGE, "f", BASE, OURS, THEIRS, COMBINED, post=down, pin_problem=lambda pin: None)
    assert v.label == "unclear" and "failed" in v.error, v
    v = J.judge_merge(JUDGE, "f", BASE, OURS, THEIRS, COMBINED, pin_problem=lambda pin: None,
                      post=lambda u, b, t: {"message": {"content": '{"explanation": "hm"}'}})
    assert v.label == "unclear" and "no verdict" in v.error, v


def test_a_file_with_conflict_markers_is_never_judged():
    """A local resolution that left its markers still holds both sides' lines, and the keep rule read it
    as keeps_both (2026-11-30). A file with markers is not a resolution."""
    marked = "<<<<<<< HEAD\nimport sys\n=======\nimport re\n>>>>>>> main\n"
    calls: list = []
    v = J.judge_merge(JUDGE, "r.py", "", "import sys\n", "import re\n", marked, post=_answer(True, True, calls),
                      pin_problem=lambda pin: None)
    assert v.label == "unclear" and "conflict markers" in v.error and not calls, v


def test_long_files_are_clipped_not_dropped():
    big = "x = 1\n" * 5000
    text = J.prompt("big.py", big, big + "y = 2\n", big + "z = 3\n", big, max_chars=500)
    assert "more characters not shown" in text and len(text) < 6000


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except AssertionError as e:  # noqa: PERF203
            failed += 1
            print(f"FAIL {t.__name__}: {e}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"ERR  {t.__name__}: {type(e).__name__}: {e}")
    print(f"{len(tests) - failed}/{len(tests)} passed")
    raise SystemExit(1 if failed else 0)
