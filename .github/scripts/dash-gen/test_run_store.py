#!/usr/bin/env python3
"""
Fixture tests for run_store.py — the Actions run store and the job fetch on
several threads.

The store exists because the sweep paid for detail it then dropped, and could
not finish paying: one request at a time, its time ceiling stopped it at 849 of
the 2,638 runs it needed on 2026-12-11. So the invariants here are about paying
once, keeping what was paid for, and measuring every run:

  * a job row prices to the same minutes the sweep published, so the snapshot
    can be rebuilt from the store;
  * a run the store holds is never requested again, with or without the old
    job-minute cache, and the second sweep adds no row for it;
  * an estimate is never stored: only a measured run is a fact;
  * the fetch on six threads publishes exactly what one thread publishes, and
    a ceiling of N requests is N requests, not N plus the threads in flight;
  * no row names a person, and no run of a repo that is not public is
    stored: the branch is public, and the fleet reads forks and private repos;
  * the data branch is created with no parent, only ever appended to, and
    fetched without the months the window does not touch.

No network. The git cases drive a bare repository in a temporary directory and
are skipped where git is missing. Runs either way:

    python3 .github/scripts/dash-gen/test_run_store.py
    python3 -m pytest .github/scripts/dash-gen/test_run_store.py -q
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import actions_analytics  # noqa: E402
import run_store  # noqa: E402
import test_actions_analytics as base  # noqa: E402 - its FakeApi and run fixtures

CHECKS: list[tuple[str, bool]] = []
NOW = base.NOW
HUB = base.HUB
NWO = "bamr87/bamr87"
iso = base.iso


def check(label: str, ok: bool) -> None:
    CHECKS.append((label, bool(ok)))


# --------------------------------------------------------------------------- #
# fixtures
# --------------------------------------------------------------------------- #
def mkrun(rid: int, *, minutes_ago: float, conclusion: str = "success", wf: int = 1,
          actor: dict | None = None, **extra) -> dict:
    run = base.mkrun(rid, wf=wf, created=NOW - dt.timedelta(minutes=minutes_ago),
                     conclusion=conclusion)
    run.update(html_url=f"https://github.com/{NWO}/actions/runs/{rid}", logs_url=f"logs/{rid}",
               head_branch="main", head_sha=f"{rid:040x}", run_number=rid,
               actor=actor or {"login": "bamr87", "type": "User"},
               triggering_actor=actor or {"login": "bamr87", "type": "User"},
               pull_requests=[], **extra)
    return run


def mkjob(jid: int, rid: int, *, seconds: float = 90.0, steps: int = 3,
          conclusion: str = "success") -> dict:
    start = NOW - dt.timedelta(hours=1)
    return {"id": jid, "run_id": rid, "run_attempt": 1, "name": f"job {jid}",
            "status": "completed", "conclusion": conclusion, "created_at": iso(start),
            "started_at": iso(start), "completed_at": iso(start + dt.timedelta(seconds=seconds)),
            "runner_id": 7, "runner_name": "GitHub Actions 7",
            "runner_group_name": "GitHub Actions", "labels": ["ubuntu-latest"],
            "html_url": f"https://github.com/{NWO}/actions/runs/{rid}/job/{jid}",
            "check_run_url": f"https://api.github.com/repos/{NWO}/check-runs/{jid}",
            "steps": [{"number": n, "name": f"step {n}", "status": "completed",
                       "conclusion": "success", "started_at": iso(start),
                       "completed_at": iso(start + dt.timedelta(seconds=10 * n))}
                      for n in range(1, steps + 1)]}


def fleet(n: int) -> tuple[dict, dict]:
    """`n` completed runs of one workflow, one 90-second job each."""
    runs = [mkrun(i, minutes_ago=10 * i) for i in range(1, n + 1)]
    return {NWO: runs}, {r["id"]: [mkjob(1000 + r["id"], r["id"])] for r in runs}


class PublicApi(base.FakeApi):
    """base.FakeApi with a repo lookup that answers: the store keeps only the
    runs of a repo GitHub says is public. Name a repo in `private` or `silent`
    (the lookup fails) to take that away."""
    private: frozenset = frozenset()
    silent: frozenset = frozenset()

    def get(self, path, params=None, kind="other"):
        nwo = "/".join(path.split("/")[2:4])
        if path != f"/repos/{nwo}":
            return super().get(path, params, kind)
        self.calls[kind] += 1
        if nwo in self.silent:
            raise RuntimeError("404")
        hidden = nwo in self.private
        return {"full_name": nwo, "default_branch": self.default_branches.get(nwo),
                "private": hidden, "visibility": "private" if hidden else "public"}


class ThreadedApi(PublicApi):
    """The fixture API for several threads: one lock, a pause so the threads
    really interleave, and a count of the clients it was asked for."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._lock = threading.Lock()
        self.forks = 0
        self.threads: set[int] = set()

    def get(self, path, params=None, kind="other"):
        if "/jobs" in path:
            time.sleep(0.002)
        with self._lock:
            self.threads.add(threading.get_ident())
            return super().get(path, params, kind)

    def fork(self):
        with self._lock:
            self.forks += 1
        return self


def report_of(api, **kw) -> dict:
    kw.setdefault("now", NOW)
    kw.setdefault("cache", actions_analytics.JobCache(None))
    return actions_analytics.build_report([HUB], api, **kw)


# --------------------------------------------------------------------------- #
# rows
# --------------------------------------------------------------------------- #
def case_a_stored_job_prices_as_the_api_job() -> None:
    jobs = [mkjob(1, 9, seconds=61), mkjob(2, 9, seconds=600, conclusion="failure"),
            {**mkjob(3, 9), "conclusion": "skipped"},
            {**mkjob(4, 9), "labels": ["self-hosted", "linux"]},
            {**mkjob(5, 9), "runner_id": None, "runner_name": ""}]
    rows = [run_store.slim_job(NWO, j) for j in jobs]
    check("a stored job prices to the same job-minutes as the API's",
          actions_analytics.job_minutes(rows) == actions_analytics.job_minutes(jobs)
          and actions_analytics.job_minutes(jobs)["job_min"] == 12)
    check("every step is kept, with its times",
          [s["name"] for s in rows[0]["steps"]] == ["step 1", "step 2", "step 3"]
          and all(s["started_at"] and s["completed_at"] for s in rows[0]["steps"]))
    check("what no question reads is dropped",
          "html_url" not in rows[0] and "check_run_url" not in rows[0])


def case_no_row_names_a_person() -> None:
    stranger = {"login": "calvin-seamons", "type": "User"}
    row = run_store.slim_run(NWO, mkrun(1, minutes_ago=5, actor=stranger))
    check("another person's login is stored as `other`",
          row["actor"] == "other" and row["triggering_actor"] == "other"
          and "calvin-seamons" not in json.dumps(row))
    check("the fleet owner is `owner`, in an org's repo too",
          run_store.slim_run("bash-365/bashos", mkrun(2, minutes_ago=5))["actor"] == "owner")
    bot = {"login": "github-actions[bot]", "type": "Bot"}
    check("a bot keeps its name (a bot-opened PR is what stalls on approval)",
          run_store.slim_run(NWO, mkrun(3, minutes_ago=5, actor=bot))["triggering_actor"]
          == "github-actions[bot]")
    with_pr = run_store.slim_run(NWO, mkrun(4, minutes_ago=5) | {"pull_requests": [{"number": 77}]})
    check("the pull request number is kept", with_pr["pr"] == 77 and row["pr"] is None)
    check("slimming a slim row changes nothing", run_store.slim_run(NWO, with_pr) == with_pr)


# --------------------------------------------------------------------------- #
# the store
# --------------------------------------------------------------------------- #
def case_a_sweep_is_one_file_and_reads_back() -> None:
    with tempfile.TemporaryDirectory() as d:
        store = run_store.RunStore(Path(d))
        run = run_store.slim_run(NWO, mkrun(5, minutes_ago=30)) | {"job_min": 2, "billed_jobs": 1}
        key = run_store.run_key(NWO, run)
        check("a new run is queued", store.add(key, run, [run_store.slim_job(NWO, mkjob(50, 5))]))
        check("the same run is not queued twice", store.add(key, run, []) is False)
        path = store.write_sweep(NOW)
        check("the file is named for its sweep, under its year and month",
              path is not None and path.relative_to(d).as_posix()
              == "sweeps/2026/09/2026-09-03T015520Z.jsonl.gz")
        rows = list(run_store.read_rows(path))
        check("a sweep row, the run, then its job",
              [r["kind"] for r in rows] == ["sweep", "run", "job"]
              and rows[0] == {"kind": "sweep", "schema": "actions-runs/v1",
                              "swept_at": "2026-09-03T01:55:20Z", "runs": 1, "jobs": 1, "steps": 3})
        check("nothing new, no file", store.write_sweep(NOW + dt.timedelta(days=1)) is None)

        again = run_store.RunStore(Path(d))
        check("the store is its own index",
              again.load(NOW - dt.timedelta(days=14)) == 1
              and again.get(key) == {"job_min": 2, "billed_jobs": 1})

        twin = Path(d) / "twin.jsonl.gz"
        run_store.write_rows(twin, rows)
        check("the same rows are the same bytes", twin.read_bytes() == path.read_bytes())


def case_load_reads_only_the_sweeps_the_window_can_hold() -> None:
    with tempfile.TemporaryDirectory() as d:
        for age, rid in ((40, 1), (3, 2)):
            store = run_store.RunStore(Path(d))
            run = run_store.slim_run(NWO, mkrun(rid, minutes_ago=age * 1440)) | {"job_min": 1}
            store.add(run_store.run_key(NWO, run), run)
            store.write_sweep(NOW - dt.timedelta(days=age))
        store = run_store.RunStore(Path(d))
        store.load(NOW - dt.timedelta(days=14))
        check("a sweep older than the window is not read",
              store.files_read == 1 and store.get(f"{NWO}#2#1") and not store.get(f"{NWO}#1#1"))
        bad = Path(d) / "sweeps" / "2026" / "09" / "2026-09-02T000000Z.jsonl.gz"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_bytes(b"not gzip")
        broken = run_store.RunStore(Path(d))
        broken.load(NOW - dt.timedelta(days=14))
        check("an unreadable sweep is reported and the rest are still read",
              broken.error and "2026-09-02T000000Z" in broken.error and broken.get(f"{NWO}#2#1"))


def case_a_stored_run_is_never_requested_again() -> None:
    runs, jobs = fleet(6)
    runs[NWO].append(mkrun(90, minutes_ago=5, conclusion="skipped"))
    with tempfile.TemporaryDirectory() as d:
        first_api = PublicApi(runs, jobs)
        store = run_store.RunStore(Path(d))
        handoff: dict = {}
        first = report_of(first_api, store=store, runs_listing=handoff)
        check("the first sweep fetches every executed run once", first_api.calls["jobs"] == 6)
        check("the listing it hands to ai-usage (#1087) is the one it stored from",
              len(handoff["repos"][NWO]["runs"]) == 7)
        check("it stores each run, each job and each step",
              store.new == {"runs": 7, "jobs": 6, "steps": 18})
        check("the snapshot says what the store gained",
              first["coverage"]["store"] == {"runs_known_before": 0, "sweeps_read": 0,
                                             "runs_new": 7, "jobs_new": 6, "steps_new": 18,
                                             "runs_withheld": 0, "error": None})
        path = store.write_sweep(NOW)
        kinds = [r["kind"] for r in run_store.read_rows(path)]
        check("a run that cannot bill is one row and no request",
              kinds.count("run") == 7 and kinds.count("job") == 6)
        skipped = [r for r in run_store.read_rows(path) if r.get("id") == 90][0]
        check("…stored as measured zero", skipped["job_basis"] == "no-jobs"
              and skipped["job_min"] == 0)

        second_api = PublicApi(runs, jobs)
        again = run_store.RunStore(Path(d))
        again.load(NOW - dt.timedelta(days=14))
        second = report_of(second_api, store=again)          # and no job-minute cache at all
        check("the second sweep makes no job request", second_api.calls["jobs"] == 0)
        check("…and publishes the same minutes",
              second["totals"]["total_min"] == first["totals"]["total_min"] == 12.0
              and second["totals"]["sampled"] is False)
        check("…and stores nothing twice",
              again.new["runs"] == 0 and again.write_sweep(NOW + dt.timedelta(days=1)) is None)


def case_only_a_public_repo_is_stored() -> None:
    runs, jobs = fleet(4)
    for label, attr in (("a private repo", "private"), ("a repo that did not say", "silent")):
        with tempfile.TemporaryDirectory() as d:
            api = PublicApi(runs, jobs)
            setattr(api, attr, frozenset({NWO}))
            store, cache = run_store.RunStore(Path(d)), actions_analytics.JobCache(None)
            rep = report_of(api, store=store, cache=cache)
            check(f"{label} is measured and published as before",
                  api.calls["jobs"] == 4 and rep["totals"]["total_min"] == 8.0)
            check("…and none of its runs reaches the store",
                  store.new == {"runs": 0, "jobs": 0, "steps": 0} and store.write_sweep(NOW) is None
                  and rep["coverage"]["store"]["runs_withheld"] == 4)
            again = PublicApi(runs, jobs)
            setattr(again, attr, frozenset({NWO}))
            report_of(again, store=run_store.RunStore(Path(d)), cache=cache)
            check("…the job-minute cache is what remembers them", again.calls["jobs"] == 0)


def case_an_estimate_is_not_a_fact() -> None:
    runs, jobs = fleet(5)
    with tempfile.TemporaryDirectory() as d:
        store = run_store.RunStore(Path(d))
        short = report_of(PublicApi(runs, jobs), store=store, max_job_calls=2)
        check("a short budget leaves estimates", short["totals"]["sampled"] is True)
        check("only the measured runs are stored", store.new["runs"] == 2)
        store.write_sweep(NOW)

        api = PublicApi(runs, jobs)
        later = run_store.RunStore(Path(d))
        later.load(NOW - dt.timedelta(days=14))
        full = report_of(api, store=later)
        check("the next sweep measures exactly the runs left over",
              api.calls["jobs"] == 3 and later.new["runs"] == 3
              and full["totals"]["sampled"] is False)


def case_the_old_cache_fills_the_store_once() -> None:
    runs, jobs = fleet(3)
    cache = actions_analytics.JobCache(None)
    report_of(PublicApi(runs, jobs), cache=cache)         # a sweep from before the store
    with tempfile.TemporaryDirectory() as d:
        api = PublicApi(runs, jobs)
        store = run_store.RunStore(Path(d))
        report_of(api, cache=cache, store=store)
        path = store.write_sweep(NOW)
        rows = [r for r in run_store.read_rows(path) if r["kind"] == "run"]
        check("minutes the cache holds reach the store without a request",
              api.calls["jobs"] == 0 and len(rows) == 3
              and all(r["job_basis"] == "cache" and r["job_min"] == 2 for r in rows))
        after = run_store.RunStore(Path(d))
        after.load(NOW - dt.timedelta(days=14))
        cold = PublicApi(runs, jobs)
        report_of(cold, store=after)
        check("…so the cache can go: the store alone answers", cold.calls["jobs"] == 0)


# --------------------------------------------------------------------------- #
# the job fetch on several threads
# --------------------------------------------------------------------------- #
def _with_fast_pacing(fn):
    saved = run_store.JOB_RATE_PER_SECOND
    run_store.JOB_RATE_PER_SECOND = 100000.0
    try:
        return fn()
    finally:
        run_store.JOB_RATE_PER_SECOND = saved


def case_six_threads_publish_what_one_does() -> None:
    runs, jobs = fleet(40)
    serial = report_of(PublicApi(runs, jobs))
    api = ThreadedApi(runs, jobs)
    store = run_store.RunStore(None)
    parallel = _with_fast_pacing(lambda: report_of(api, job_workers=6, store=store))
    check("every run is fetched exactly once", sorted(api.job_requests) == list(range(1, 41)))
    check("more than one thread did the fetching, each with its own client",
          len(api.threads) > 1 and api.forks == 6)
    check("the workflow rows are identical", parallel["workflows"] == serial["workflows"])
    check("the totals are identical, and nothing is sampled",
          parallel["totals"] == serial["totals"] and parallel["totals"]["sampled"] is False)
    check("every run and job reached the store", store.new == {"runs": 40, "jobs": 40, "steps": 120})
    check("the API block says how many threads",
          parallel["coverage"]["api"]["job_workers"] == 6
          and serial["coverage"]["api"]["job_workers"] == 1)


def case_a_ceiling_of_n_is_n_requests_on_any_number_of_threads() -> None:
    runs, jobs = fleet(40)
    one = PublicApi(runs, jobs)
    report_of(one, max_job_calls=7)
    api = ThreadedApi(runs, jobs)
    rep = _with_fast_pacing(lambda: report_of(api, job_workers=6, max_job_calls=7))
    check("six threads stop at the ceiling, not past it", api.calls["jobs"] == 7)
    check("…having fetched the same runs one thread would have",
          sorted(api.job_requests) == sorted(one.job_requests))
    check("…and say why", rep["coverage"]["api"]["job_fetch_stopped_by"] == "calls"
          and rep["totals"]["sampled"] is True)


def case_the_loop_counts_errors_paces_claims_and_stops_on_time() -> None:
    done: list[int] = []

    def work(_api, item):
        if item == 3:
            raise RuntimeError("boom")
        done.append(item)

    got = run_store.run_budgeted(list(range(6)), work, api=None, budget=10)
    check("an error is counted and the loop goes on",
          got == {"done": 5, "errors": 1, "stopped_by": None, "seconds": got["seconds"],
                  "workers": 1} and done == [0, 1, 2, 4, 5])

    ticks = iter(range(100))
    got = run_store.run_budgeted(list(range(50)), lambda _a, _i: None, api=None, budget=50,
                                 max_seconds=5, clock=lambda: next(ticks))
    check("the time ceiling stops it and is named",
          got["stopped_by"] == "time" and 0 < got["done"] < 50)

    waits: list[float] = []
    got = run_store.run_budgeted(list(range(8)), lambda _a, _i: None, api=None, budget=8,
                                 workers=2, rate=10.0, clock=lambda: 0.0, sleep=waits.append)
    check("claims are paced by one clock across the threads",
          got["done"] == 8 and sorted(round(w, 1) for w in waits)
          == [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7])

    got = run_store.run_budgeted([1, 2, 3], lambda _a, _i: None, api=None, budget=3,
                                 used=lambda: 99)
    check("requests already spent count against the ceiling too",
          got["done"] == 0 and got["stopped_by"] == "calls")


# --------------------------------------------------------------------------- #
# git: the data branch
# --------------------------------------------------------------------------- #
def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                          check=True).stdout.strip()


def _sweep(root: Path, rid: int, when: dt.datetime) -> None:
    store = run_store.RunStore(root)
    run = run_store.slim_run(NWO, mkrun(rid, minutes_ago=1)) | {"job_min": 2, "billed_jobs": 1}
    store.add(run_store.run_key(NWO, run), run, [run_store.slim_job(NWO, mkjob(rid * 10, rid))])
    store.write_sweep(when)


def case_the_branch_is_created_appended_and_fetched_sparse() -> None:
    if not shutil.which("git"):
        check("git cases (skipped: no git here)", True)
        return
    saved = {k: os.environ.get(k) for k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")}
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        (tmp / "gitconfig").write_text("")
        os.environ.update(GIT_CONFIG_GLOBAL=str(tmp / "gitconfig"), GIT_CONFIG_NOSYSTEM="1")
        try:
            remote = tmp / "remote.git"
            subprocess.run(["git", "init", "--bare", "--quiet", str(remote)], check=True)
            _git(remote, "config", "uploadpack.allowFilter", "true")
            _git(remote, "config", "uploadpack.allowAnySHA1InWant", "true")
            url, branch = remote.as_uri(), run_store.BRANCH_DEFAULT

            a = tmp / "a"
            got = run_store.fetch_store(a, url, now=NOW, token="not-a-real-token")
            check("a remote without the branch is a new store, not a failure",
                  got["state"] == "new" and run_store.RunStore(a).ready)
            _sweep(a, 1, NOW - dt.timedelta(days=90))          # an old month
            _sweep(a, 2, NOW)
            pushed = run_store.publish_store(a, token="not-a-real-token")
            check("the first publish creates the branch", pushed["state"] == "pushed")
            check("…with no parent: it shares nothing with main",
                  _git(remote, "rev-list", "--count", branch) == "1")
            check("…and its commit starts no run",
                  "[skip ci]" in _git(remote, "log", "-1", "--format=%s", branch))
            check("a publish with nothing new is `none`",
                  run_store.publish_store(a)["state"] == "none")
            check("the token is in no checkout's config",
                  "not-a-real-token" not in (a / ".git" / "config").read_text()
                  and "AUTHORIZATION" not in (a / ".git" / "config").read_text())

            b = tmp / "b"
            got = run_store.fetch_store(b, url, now=NOW)
            tree = _git(b, "ls-tree", "-r", "--name-only", "HEAD").splitlines()
            check("a fetch brings the months the window touches, and only those",
                  got["state"] == "ready" and got["files"] == 1
                  and len([p for p in tree if p.endswith(".jsonl.gz")]) == 2
                  and not (b / "sweeps" / "2026" / "06").exists())
            missing = _git(b, "rev-list", "--objects", "--missing=print", "HEAD")
            check("…the older sweep's bytes were never downloaded",
                  any(line.startswith("?") for line in missing.splitlines()))
            store = run_store.RunStore(b)
            check("…and the store indexes what it fetched",
                  store.load(NOW - dt.timedelta(days=14)) == 1 and store.get(f"{NWO}#2#1"))
            check("status counts the checkout",
                  run_store.status(b) | {"dir": ""} == {
                      "dir": "", "ready": True, "files": 1, "sweeps": 1, "runs": 1, "jobs": 1,
                      "steps": 3, "first_run": iso(NOW - dt.timedelta(minutes=1)),
                      "last_run": iso(NOW - dt.timedelta(minutes=1))})

            c = tmp / "c"
            run_store.fetch_store(c, url, now=NOW)
            _sweep(b, 3, NOW + dt.timedelta(minutes=1))
            _sweep(c, 4, NOW + dt.timedelta(minutes=2))
            first = run_store.publish_store(b)
            second = run_store.publish_store(c)                # its push is refused once
            check("two sweeps that raced both land", first["state"] == "pushed"
                  and second["state"] == "pushed")
            final = _git(remote, "ls-tree", "-r", "--name-only", branch).splitlines()
            check("…and no file was lost or rewritten",
                  len([p for p in final if p.endswith(".jsonl.gz")]) == 4
                  and _git(remote, "rev-list", "--count", branch) == "3")

            (c / "sweeps" / "2026" / "09" / "2026-09-03T015520Z.jsonl.gz").unlink()
            _sweep(c, 5, NOW + dt.timedelta(minutes=3))
            careless = run_store.publish_store(c)
            kept = _git(remote, "ls-tree", "-r", "--name-only", branch).splitlines()
            check("a file deleted from a checkout is not deleted from the store",
                  careless["state"] == "pushed"
                  and len([p for p in kept if p.endswith(".jsonl.gz")]) == 5)
            edited = c / "sweeps" / "2026" / "09" / "2026-09-03T015720Z.jsonl.gz"
            run_store.write_rows(edited, [{"kind": "sweep", "edited": True}])
            _git(c, "add", "--sparse", "--", str(edited.relative_to(c)))
            refused = run_store.publish_store(c)
            check("a change to a stored file is refused, by name",
                  refused["state"] == "failed" and "2026-09-03T015720Z" in refused["error"])

            again = run_store.fetch_store(b, url, now=NOW)
            check("a second fetch into the same checkout moves it to the tip",
                  again["state"] == "ready" and again["files"] == 4)
            check("a publish from a directory that was never fetched fails with a reason",
                  run_store.publish_store(tmp / "nowhere")["state"] == "failed")
            unreachable = run_store.fetch_store(tmp / "e", (tmp / "no-such.git").as_uri(), now=NOW)
            check("an unreachable remote is `failed`, not `new`", unreachable["state"] == "failed")
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def case_the_months_fetched_cover_the_window_and_its_margin() -> None:
    at = dt.datetime(2026, 12, 12, 5, 43, tzinfo=dt.timezone.utc)
    check("a window inside one month fetches that month",
          run_store.recent_dirs(dt.datetime(2026, 12, 28, tzinfo=dt.timezone.utc), 14)
          == ["sweeps/2026/12"])
    check("a window that reaches back over a month end fetches both",
          run_store.recent_dirs(at, 14) == ["sweeps/2026/11", "sweeps/2026/12"])
    check("…and over a year end",
          run_store.recent_dirs(dt.datetime(2027, 1, 3, tzinfo=dt.timezone.utc), 14)
          == ["sweeps/2026/12", "sweeps/2027/01"])


# --------------------------------------------------------------------------- #
def main() -> int:
    for fn in (case_a_stored_job_prices_as_the_api_job,
               case_no_row_names_a_person,
               case_a_sweep_is_one_file_and_reads_back,
               case_load_reads_only_the_sweeps_the_window_can_hold,
               case_a_stored_run_is_never_requested_again,
               case_only_a_public_repo_is_stored,
               case_an_estimate_is_not_a_fact,
               case_the_old_cache_fills_the_store_once,
               case_six_threads_publish_what_one_does,
               case_a_ceiling_of_n_is_n_requests_on_any_number_of_threads,
               case_the_loop_counts_errors_paces_claims_and_stops_on_time,
               case_the_branch_is_created_appended_and_fetched_sparse,
               case_the_months_fetched_cover_the_window_and_its_margin):
        fn()

    failed = [label for label, ok in CHECKS if not ok]
    print()
    for label, ok in CHECKS:
        print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    print()
    if failed:
        print(f"FAILED ({len(failed)}/{len(CHECKS)})")
        return 1
    print(f"OK ({len(CHECKS)} checks)")
    return 0


def test_run_store() -> None:
    """pytest entry point — the same checks `main()` runs as a script."""
    CHECKS.clear()
    assert main() == 0, [label for label, ok in CHECKS if not ok]


if __name__ == "__main__":
    raise SystemExit(main())
