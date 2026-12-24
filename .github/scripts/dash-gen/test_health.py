#!/usr/bin/env python3
"""The health board grades what it measured (dash_gen.py `health`).

Two false readings of 2026-12-23: 18 repos were red for "CI failing (skipped)",
because a run whose jobs were skipped counted as a failure, and a repository that
answers 404 on GitHub was green, because every failed read left a healthy zero.

Usage: python3 .github/scripts/dash-gen/test_health.py   (offline)
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dash_gen  # noqa: E402

TH = dash_gen.load_thresholds()
PROJECT = {"name": "x", "repo_url": "https://github.com/bamr87/x", "status": "experiment"}


def run(conclusion, name="CI", status="completed"):
    return {"status": status, "conclusion": conclusion, "name": name}


def health(repo, runs=()):
    """gather_health against a fake GitHub that holds one repo document and its runs."""
    def api(path, *, paginate=False):
        if path == "repos/bamr87/x":
            return repo
        if repo is None:
            return None
        if "/actions/runs" in path:
            return {"workflow_runs": list(runs)}
        return [] if paginate else None
    with mock.patch.object(dash_gen, "gh_api", side_effect=api) as called:
        return dash_gen.gather_health(PROJECT, TH), called.call_count


REPO = {"stargazers_count": 1, "pushed_at": None}


class CiStats(unittest.TestCase):
    def test_runs_without_a_verdict_do_not_count(self):
        runs = [run("skipped"), run("cancelled"), run(None, status="in_progress"), run("success"), run("skipped")]
        self.assertEqual(dash_gen.ci_stats(runs), {"last": "success", "pass_rate": 100, "failing": []})

    def test_a_failure_behind_a_skipped_run_is_still_the_last_verdict(self):
        got = dash_gen.ci_stats([run("skipped"), run("failure", "Tests"), run("success"), run("timed_out", "Build")])
        self.assertEqual(got, {"last": "failure", "pass_rate": 33, "failing": ["Build", "Tests"]})

    def test_only_skipped_runs_are_no_verdict(self):
        self.assertIsNone(dash_gen.ci_stats([run("skipped")])["last"])


class Attention(unittest.TestCase):
    def test_a_skipped_run_is_not_failing_ci(self):
        got, _ = health(REPO, [run("skipped"), run("success")])
        self.assertEqual(got["attention"], {"level": "green", "reasons": ["healthy"]})

    def test_a_failed_run_is_red(self):
        got, _ = health(REPO, [run("skipped"), run("failure")])
        self.assertEqual(got["attention"], {"level": "red", "reasons": ["CI failing (failure)"]})

    def test_a_repository_github_does_not_return_is_never_healthy(self):
        got, calls = health(None)
        self.assertEqual((got["readable"], got["attention"]["level"], got["attention_rank"]), (False, "amber", 1))
        self.assertIn("not readable on GitHub", got["attention"]["reasons"][0])
        self.assertEqual(calls, 1, "nothing else is asked of a repository that is not there")


if __name__ == "__main__":
    unittest.main()
