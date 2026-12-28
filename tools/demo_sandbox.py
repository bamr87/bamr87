#!/usr/bin/env python3
"""
File: tools/demo_sandbox.py
Description: The room a repo's demo is recorded in (constitution § 39,
             docs/DEMO.md). tools/demo.py decides WHAT is shown; this runs it,
             and nothing here knows what a feature is.

             A recording is three steps:

               1. clone    the commit being shown, from the local repository, into
                           a throwaway folder. Its remote and its branch are made
                           neutral, so no path of this machine is on show.
               2. setup    in a container WITH network: install what the repo
                           needs, build the app. Nothing is recorded.
               3. scenes   in a new container WITHOUT network: run the commands on
                           a pseudo-terminal, walk the scenarios in a browser, run
                           the tests.

             Both containers drop every capability, run as an ordinary user, see
             only the throwaway folder, and are given no variable of the caller's
             environment, so there is no credential to show or to leak. There is
             no weaker mode: without a container engine nothing is recorded.

             The same file is the program inside the container (`inner …`), which
             is why that half is standard library only.
Author: bamr87
Created: 2026-12-26
Usage: imported by tools/demo.py; `demo_sandbox.py inner <setup|scenes>` runs inside the container.
"""
from __future__ import annotations

import codecs
import concurrent.futures as cf
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

STATE = Path("/sandbox")      # inside the container: plan, tool, venv, home, results
WORK = Path("/showroom")      # inside the container: the clone. A word no address or file in a repo uses, so a leak check can look for it
COLS, ROWS = 110, 32
IDLE_CAP_S = 0.8              # a longer silence is played back as this
MERGE_S = 0.05                # output arriving closer together than this is one event
CAST_CHARS = 14_000           # of one command's output; the rest is cut, and counted
TEXT_LINES, TEXT_CHARS = 80, 7_000
TAIL_LINES = 6
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")


class SandboxError(RuntimeError):
    """The sandbox could not be made or a phase of it failed (one-line message)."""


# --------------------------------------------------------------------------- #
# Outside: the clone, the image and the two containers
# --------------------------------------------------------------------------- #
def engine() -> str:
    named = os.environ.get("DEMO_ENGINE")
    for name in [named] if named else ["podman", "docker"]:
        if shutil.which(name):
            return name
    raise SandboxError(f"no container engine ({named or 'podman or docker'} is not on PATH): "
                       "a demo is recorded in a container or not at all")


def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def _must(cmd: list[str], what: str, **kw) -> str:
    proc = _run(cmd, **kw)
    if proc.returncode:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or ["no output"]
        raise SandboxError(f"{what}: {tail[0]}")
    return proc.stdout.strip()


def workdir(name: str, commit: str) -> Path:
    """Under the user's cache, not /tmp: a container engine on the other side of a VM or an app sandbox sees it."""
    base = Path(os.environ.get("DEMO_WORKDIR") or
                Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "fleet-demo")
    return base / f"{re.sub(r'[^A-Za-z0-9._-]', '-', name)}-{commit[:12]}-{os.getpid()}"


def clone(repo: Path, dest: Path, remote: str, overlay: bool) -> dict:
    """The commit at HEAD, on a branch called main with a neutral remote. With `overlay`, the uncommitted
    files go on top and the recording says it is dirty."""
    head = _must(["git", "-C", str(repo), "rev-parse", "HEAD"], "git rev-parse")
    _must(["git", "clone", "--quiet", "--depth", "50", f"file://{repo}", str(dest)], "git clone")
    git = ["git", "-C", str(dest), "-c", "user.name=demo", "-c", "user.email=demo@invalid"]
    if _must([*git, "rev-parse", "HEAD"], "git rev-parse") != head:
        raise SandboxError(f"the clone is not at {head[:12]}")
    dirty = bool(_must(["git", "-C", str(repo), "status", "--porcelain", "--ignore-submodules"], "git status"))
    if overlay and dirty:
        listed = _run(["git", "-C", str(repo), "ls-files", "-z", "-m", "-o", "-d", "--exclude-standard"]).stdout
        for rel in sorted({r for r in listed.split("\0") if r}):
            src, to = repo / rel, dest / rel
            if src.is_dir():             # a submodule or a nested repository is not this repo's content
                continue
            if src.is_symlink() or src.is_file():
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, to, follow_symlinks=False)
            elif to.is_file():
                to.unlink()
        _must([*git, "add", "-A"], "git add")
        _must([*git, "commit", "--quiet", "--no-verify", "-m", "the working tree being shown"], "git commit")
    _must([*git, "checkout", "--quiet", "-B", "main"], "git checkout")
    _must([*git, "remote", "set-url", "origin", remote], "git remote")
    _must([*git, "update-ref", "refs/remotes/origin/main", "HEAD"], "git update-ref")
    when = _must(["git", "-C", str(repo), "show", "-s", "--format=%cI", "HEAD"], "git show")
    return {"commit": head, "commit_date": when, "dirty": dirty and overlay}


def image(eng: str, dockerfile: Path, packages: list[str], log) -> str:
    """Build the sandbox image once per (Dockerfile, packages); return its tag."""
    key = hashlib.sha256(dockerfile.read_bytes() + " ".join(sorted(packages)).encode()).hexdigest()[:12]
    tag = f"localhost/fleet-demo-sandbox:{key}"
    if _run([eng, "image", "inspect", tag]).returncode == 0:
        return tag
    log(f"building the sandbox image {tag} (once per version of its Dockerfile)")
    ctx = dockerfile.parent
    proc = _run([eng, "build", "-t", tag, "--build-arg", f"PACKAGES={' '.join(sorted(packages))}",
                 "-f", str(dockerfile), str(ctx)])
    if proc.returncode:
        raise SandboxError("the sandbox image does not build: " + ((proc.stderr or proc.stdout).strip().splitlines()[-1:] or [""])[0])
    return tag


def _container(eng: str, tag: str, root: Path, network: bool, phase: str, cache: Path, timeout_s: int, log) -> None:
    name = f"fleet-demo-{phase}-{os.getpid()}"
    user = [*(["--userns", "keep-id"] if "podman" in Path(eng).name else []), "--user", f"{os.getuid()}:{os.getgid()}"]
    cmd = [eng, "run", "--rm", "--init", "--name", name, *user,
           "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--security-opt", "label=disable",
           "--pids-limit", "8192", "--memory", "12g", "--shm-size", "1g",
           "-v", f"{root / 'repo'}:{WORK}", "-v", f"{root / 'state'}:{STATE}"]
    if network:       # the package caches are only of use, and only mounted, while something is being installed
        cmd += ["-v", f"{cache}:{STATE}/cache"]
    else:
        cmd += ["--network", "none"]
    cmd += ["-w", str(WORK), tag, "python3", f"{STATE}/tool/demo_sandbox.py", "inner", phase]
    log_path = root / "state" / f"{phase}.log"
    with open(log_path, "w", encoding="utf-8") as fh:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        late = threading.Event()
        remove = lambda: _run([eng, "rm", "-f", name])      # noqa: E731  (only ever the container this call started)
        timer = threading.Timer(timeout_s, lambda: (late.set(), remove()))
        timer.start()
        try:
            for line in proc.stdout or ():
                fh.write(line)
                if line.startswith("· "):
                    log(line.rstrip()[2:])
            rc = proc.wait()
        except BaseException:
            remove()
            proc.wait()
            raise
        finally:
            timer.cancel()
    if late.is_set():
        raise SandboxError(f"{phase} took longer than {timeout_s} s and was stopped")
    if rc:
        tail = [x for x in log_path.read_text(encoding="utf-8").splitlines() if x.strip()][-12:]
        raise SandboxError(f"{phase} failed (exit {rc}); the end of {log_path}:\n  " + "\n  ".join(tail))


def record(repo: Path, plan: dict, dockerfile: Path, packages: list[str], root: Path, *, overlay: bool = False,
           timeout_s: int = 3600, log=print) -> dict:
    """Clone, set up, run the scenes; return the results with how they were made. Files stay under `root`."""
    eng = engine()
    tag = image(eng, dockerfile, packages, log)
    state = root / "state"
    for sub in ("tool", "home", "out"):
        (state / sub).mkdir(parents=True, exist_ok=True)
    cache = root.parent / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    shutil.copy2(Path(__file__).resolve(), state / "tool" / "demo_sandbox.py")
    src = clone(repo, root / "repo", plan["remote"], overlay)
    (state / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    began = time.time()
    log(f"setting up {src['commit'][:12]} in the sandbox (network on, nothing recorded)")
    _container(eng, tag, root, True, "setup", cache, timeout_s, log)
    log("recording (network off)")
    _container(eng, tag, root, False, "scenes", cache, timeout_s, log)
    result = json.loads((state / "out" / "result.json").read_text(encoding="utf-8"))
    base = next((ln.split()[1].split("@")[0] for ln in dockerfile.read_text(encoding="utf-8").splitlines()
                 if ln.startswith("FROM ")), "")
    result["source"] = src
    result["sandbox"] = {"kind": "container", "engine": Path(eng).name, "image": base, "network": "none",
                         "credentials": "none", "capabilities": "none"} | result.pop("inside")
    result["seconds"] = round(time.time() - began)
    result["out"] = str(state / "out")
    return result


# --------------------------------------------------------------------------- #
# Inside: one command on a pseudo-terminal
# --------------------------------------------------------------------------- #
def _env(extra: dict | None = None) -> dict:
    home = STATE / "home"
    return {"PATH": f"{STATE}/venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "HOME": str(home), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TERM": "xterm-256color", "TZ": "UTC",
            "COLUMNS": str(COLS), "LINES": str(ROWS), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1",
            "PLAYWRIGHT_BROWSERS_PATH": os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/ms-playwright"),
            "DEMO_PLAYWRIGHT": os.environ.get("DEMO_PLAYWRIGHT", "latest"), "DEMO_RECORDING": "1", "PAGER": "cat", "GIT_PAGER": "cat",
            "npm_config_cache": f"{STATE}/cache/npm", "PIP_CACHE_DIR": f"{STATE}/cache/pip",
            "npm_config_update_notifier": "false", "PIP_DISABLE_PIP_VERSION_CHECK": "1"} | (extra or {})


def plain(text: str) -> str:
    """What the terminal shows once it is done: no escape codes, and a line redrawn in place is its last state."""
    text = ANSI.sub("", text).replace("\r\n", "\n")
    return "\n".join(line.rsplit("\r", 1)[-1].rstrip() for line in text.split("\n")).strip("\n")


def compress(events: list[list]) -> list[list]:
    """Join output that arrived together and shorten long silences, so a player shows the work and not the wait."""
    out: list[list] = []
    clock = last = 0.0
    for t, data in events:
        gap, last = t - last, t
        if out and gap < MERGE_S:
            out[-1][1] += data
            continue
        clock += min(gap, IDLE_CAP_S)
        out.append([round(clock, 2), data])
    return out


def terminal(cmd: str, cwd: Path, env: dict, timeout_s: float) -> dict:
    """Run `cmd` in bash on a pty; return its exit code, its timed output and its text."""
    import fcntl
    import pty
    import select
    import struct
    import termios

    start = time.time()
    pid, fd = pty.fork()
    if pid == 0:                                                  # the child: the command itself
        try:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
            os.chdir(cwd)
            os.execvpe("bash", ["bash", "-c", cmd], env)
        finally:
            os._exit(127)
    dec = codecs.getincrementaldecoder("utf-8")("replace")
    events: list[list] = []
    timed_out = False
    while True:
        left = start + timeout_s - time.time()
        if left <= 0:
            timed_out = True
            os.killpg(pid, signal.SIGKILL)
            break
        if not select.select([fd], [], [], min(left, 1.0))[0]:
            continue
        try:
            chunk = os.read(fd, 65536)
        except OSError:                                           # Linux: EIO when the child side closes
            break
        if not chunk:
            break
        events.append([time.time() - start, dec.decode(chunk)])
    _, status = os.waitpid(pid, 0)
    os.close(fd)
    code = 124 if timed_out else os.waitstatus_to_exitcode(status)
    return {"exit": code, "ms": round((time.time() - start) * 1000), "events": events,
            "output": plain("".join(d for _, d in events))}


def run_step(step: dict) -> dict:
    """One command of a scene: what it printed, whether it did what the scene says, and the recording."""
    got = terminal(step["cmd"], WORK / step.get("cwd", "."), _env(step.get("env")), step.get("timeout_s", 180))
    expect = step.get("expect") or {}
    want = expect.get("exit", 0)
    missing = [s for s in expect.get("contains", []) if s not in got["output"]]
    error = ""
    if got["exit"] != want:
        error = f"exit {got['exit']}, expected {want}"
    elif missing:
        error = f"the output does not contain {missing[0]!r}"
    keep = min(int(step.get("lines") or TEXT_LINES), TEXT_LINES)          # a scene may ask for only the first lines
    kept, used, rows, cut = [], 0, 0, 0
    for t, data in compress(got["events"]):
        part = data[:max(0, CAST_CHARS - used)]
        if step.get("lines"):
            part = "".join(part.splitlines(keepends=True)[:max(0, keep - rows)])
        cut += len(data) - len(part)
        if part:
            kept.append([t, part])
            used += len(part)
            rows += part.count("\n")
    lines = got["output"].split("\n")
    text = "\n".join(lines[:keep])[:TEXT_CHARS]
    shown = text.count("\n") + 1
    return {"ok": not error, "error": error, "exit": got["exit"], "ms": got["ms"], "text": text,
            "lines": len(lines), "lines_cut": max(0, len(lines) - shown),
            "cast": {"version": 2, "width": COLS, "height": ROWS, "events": [[t, "o", d] for t, d in kept]},
            "cast_cut": cut}


def test_step(step: dict) -> dict:
    """One test file: its exit code and the last lines it printed."""
    start = time.time()
    try:
        proc = subprocess.run(["bash", "-c", step["cmd"]], cwd=WORK / step.get("cwd", "."), env=_env(), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=step.get("timeout_s", 900))
        code, raw = proc.returncode, proc.stdout
    except subprocess.TimeoutExpired as exc:
        code, raw = 124, exc.stdout or b""
    lines = [x for x in plain(raw.decode("utf-8", "replace")).split("\n") if x.strip()]
    return {"ok": code == 0, "exit": code, "ms": round((time.time() - start) * 1000),
            "tail": [x[:200] for x in lines[-TAIL_LINES:]]}


# --------------------------------------------------------------------------- #
# Inside: the scenarios
# --------------------------------------------------------------------------- #
def serve(app: dict, log_path: Path) -> subprocess.Popen | None:
    """Start the app the way its verify config says a user would; wait until it answers."""
    url = str(app.get("url") or "http://127.0.0.1:4000").rstrip("/")
    port = int(url.rsplit(":", 1)[1]) if re.search(r":\d+$", url) else 80
    if app.get("start"):
        cmd = ["bash", "-c", app["start"]]
    elif app.get("static_dir"):
        cmd = ["python3", "-m", "http.server", str(port), "--bind", "127.0.0.1", "-d", app["static_dir"]]
    else:
        return None
    return start(cmd, url + "/" + str(app.get("ready") or "/").lstrip("/"), int(app.get("timeout_s") or 180), log_path)


def start(cmd: list[str], ready: str, timeout_s: int, log_path: Path) -> subprocess.Popen | None:
    """A long-running program in a process group of its own, once `ready` answers; None when it never does."""
    import urllib.error
    import urllib.request

    proc = subprocess.Popen(cmd, cwd=WORK, env=_env(), stdout=open(log_path, "wb"), stderr=subprocess.STDOUT, start_new_session=True)
    deadline = time.time() + timeout_s
    while time.time() < deadline and proc.poll() is None:
        try:
            with urllib.request.urlopen(ready, timeout=5):
                return proc
        except urllib.error.HTTPError as exc:
            if exc.code < 500:
                return proc
        except OSError:
            pass                              # not listening yet; asked again below until the deadline
        time.sleep(0.5)
    if proc.poll() is None:
        os.killpg(proc.pid, signal.SIGTERM)
    return None


def walk(verify: dict, ids: list[str], shard: int) -> dict[str, dict]:
    """Run one group of scenarios with the repo's own runner; read each scenario's report."""
    out = STATE / "out" / f"walk-{shard}"
    subprocess.run(["node", verify["runner"], "--config", verify["config"], "--only", ",".join(ids), "--out", str(out), "--no-fail", "--by", "ci"],
                   cwd=WORK, env=_env(), stdout=open(STATE / "out" / f"walk-{shard}.log", "wb"), stderr=subprocess.STDOUT, timeout=3000)
    done: dict[str, dict] = {}
    for report in sorted(out.glob("*/report.json")):
        doc = json.loads(report.read_text(encoding="utf-8"))
        views, shots, steps = [], [], 0
        for v in doc.get("viewports", []):
            bad = next((s for s in v.get("steps", []) if not s.get("ok") and not s.get("skipped")), None)
            steps += len(v.get("steps", []))
            views.append({"name": v["name"], "ok": bool(v.get("ok")),
                          "error": f"{bad['step']}: {bad.get('error', '')}"[:300] if bad else ""})
            for rel in v.get("screenshots", []):
                shots.append({"viewport": v["name"], "name": Path(rel).stem.removeprefix(f"{v['name']}-"), "evidence": rel,
                              "file": str((report.parent / Path(rel).name).relative_to(STATE / "out")),
                              "width": v["width"], "height": v["height"]})
        done[doc["id"]] = {"ok": bool(doc.get("ok")), "title": doc.get("title", ""), "steps": steps,
                           "viewports": views, "shots": shots, "error": doc.get("error", "")}
    return done


def picture(shot: dict, name: str) -> str | None:
    """A screenshot small enough to commit: WebP beside the results."""
    src, dest = STATE / "out" / shot["file"], STATE / "out" / "media" / f"{name}.webp"
    dest.parent.mkdir(exist_ok=True)
    ok = subprocess.run(["cwebp", "-quiet", "-q", "80", "-m", "6", str(src), "-o", str(dest)]).returncode == 0
    return dest.name if ok else None


# --------------------------------------------------------------------------- #
# Inside: the two phases
# --------------------------------------------------------------------------- #
def say(msg: str) -> None:
    print(f"· {msg}", flush=True)


def inner_setup(plan: dict) -> int:
    subprocess.run([sys.executable, "-m", "venv", f"{STATE}/venv"], check=True)
    for cmd in plan["setup"]:
        say(f"setup: {cmd if len(cmd) < 110 else cmd[:107] + '...'}")
        rc = subprocess.run(["bash", "-c", cmd], cwd=WORK, env=_env()).returncode
        if rc:
            print(f"setup command failed (exit {rc}): {cmd}")
            return rc
    return 0


def inner_scenes(plan: dict) -> int:
    out = STATE / "out"
    result: dict = {"runs": {}, "tests": {}, "scenarios": {}, "media": {}}
    services = []
    for i, s in enumerate(plan.get("services") or []):
        services.append(start(["bash", "-c", s["start"]], s["ready"], int(s.get("timeout_s") or 60), out / f"service-{i}.log"))
        if services[-1] is None:
            print(f"the service `{s['start']}` never answered at {s['ready']} (state/out/service-{i}.log)")
            return 1
    for i, step in enumerate(plan["runs"], 1):               # in order: one command may build on the last
        got = result["runs"][step["id"]] = run_step(step)
        say(f"{i}/{len(plan['runs'])} {'ok  ' if got['ok'] else 'FAIL'} {step['cmd'][:90]}{'' if got['ok'] else '  ← ' + got['error']}")

    jobs = max(1, min(int(plan.get("jobs") or 4), os.cpu_count() or 1))
    server, ids = None, plan["scenarios"]
    if ids:
        server = serve(plan["verify"]["app"], out / "app.log")
        if server is None:
            why = "the app did not start in the sandbox (state/out/app.log)"
            result["scenarios"] = {i: {"ok": False, "title": "", "steps": 0, "viewports": [], "shots": [], "error": why} for i in ids}
            say(f"FAIL {why}")
            ids = []
    with cf.ThreadPoolExecutor(max_workers=jobs * 2) as pool:
        walks = [pool.submit(walk, plan["verify"], ids[n::jobs], n) for n in range(jobs) if ids[n::jobs]]
        tests = {pool.submit(test_step, t): t for t in plan["tests"]}
        for fut in cf.as_completed([*walks, *tests]):
            if fut in tests:
                result["tests"][tests[fut]["path"]] = fut.result()
            else:
                result["scenarios"].update(fut.result())
                say(f"walked {len(result['scenarios'])}/{len(plan['scenarios'])} scenarios")
    for i in ids:
        result["scenarios"].setdefault(i, {"ok": False, "title": "", "steps": 0, "viewports": [], "shots": [], "error": "the runner left no report"})
    # A test that failed beside the others gets one run alone: sharing a machine is not a defect of the repo.
    for t in plan["tests"]:
        if not result["tests"][t["path"]]["ok"]:
            again = test_step(t)
            result["tests"][t["path"]] = again | {"alone": True}
            say(f"{'ok  ' if again['ok'] else 'FAIL'} {t['path']} (run alone)")
    for proc in [server, *services]:
        if proc is not None:
            os.killpg(proc.pid, signal.SIGTERM)

    for want in plan["pictures"]:
        shots = result["scenarios"].get(want["scenario"], {}).get("shots", [])
        chosen = [s for s in shots if not want.get("shots") or s["name"] in want["shots"]]
        seen: set[str] = set()
        for shot in chosen:
            if not want.get("shots") and shot["viewport"] in seen:       # none named: the first of each viewport
                continue
            seen.add(shot["viewport"])
            name = f"{want['scenario']}--{shot['viewport']}-{shot['name']}"
            file = picture(shot, name)
            if file:
                result["media"].setdefault(want["scenario"], []).append(
                    {"viewport": shot["viewport"], "name": shot["name"], "file": file, "width": shot["width"], "height": shot["height"]})

    version = lambda *c: subprocess.run(c, capture_output=True, text=True, env=_env()).stdout.strip()  # noqa: E731
    result["inside"] = {"python": version("python3", "-c", "import platform;print(platform.python_version())"),
                        "node": version("node", "--version").lstrip("v"), "playwright": os.environ.get("DEMO_PLAYWRIGHT", "")}
    (out / "result.json").write_text(json.dumps(result), encoding="utf-8")
    bad = sum(not x["ok"] for group in ("runs", "tests", "scenarios") for x in result[group].values())
    say(f"recorded {len(result['runs'])} commands, {len(result['scenarios'])} scenarios and {len(result['tests'])} tests; {bad} failed")
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] != ["inner"] or argv[1:] not in (["setup"], ["scenes"]):
        print("this half of the tool runs inside the sandbox; use tools/demo.py run", file=sys.stderr)
        return 2
    plan = json.loads((STATE / "plan.json").read_text(encoding="utf-8"))
    return inner_setup(plan) if argv[1] == "setup" else inner_scenes(plan)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
