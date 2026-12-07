#!/usr/bin/env python3
"""
Tests for .github/actions/codex-run — the fleet's OpenAI step on the ChatGPT
OAuth login (openai_auth: in _data/fleet.yml, docs/OPENAI-AUTH.md).

run.sh is driven end to end against a FAKE `codex` on PATH, so nothing here
needs the network, an OpenAI account or npm: the fake records the arguments
and environment it was called with and does what the case asks (answer, paint
a PNG, rotate the refresh token, report a spent usage window, refuse a model).

What is held:
  - no credential, a stale bundle, a lapsing access token or an API-key login
    is a clean no-op (exit 0, outcome skipped) that names the fix;
  - the call is read-only for review, forced to the ChatGPT login, and never
    sees OPENAI_API_KEY;
  - Codex gets a reader copy of the bundle (no refresh token) and no
    CODEX_AUTH_JSON in its environment, in every mode and in setup's home;
  - what the reviewer writes is redacted before it reaches a file;
  - an image is found where Codex left it and carries a provenance sidecar;
    no image is RED, never a silent success;
  - a refresh inside a home restored some other way is reported, a spent
    usage window is a warning, a retired model is named, and only Codex's own
    error decides which, never text it was reading;
  - no module in the checkout under review is imported by the step;
  - run.sh's defaults equal openai_auth: in _data/fleet.yml.

    python3 tools/test_codex_run.py
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml

HUB = Path(__file__).resolve().parent.parent
ACTION = HUB / ".github" / "actions" / "codex-run"
RUN = ACTION / "run.sh"
sys.path.insert(0, str(ACTION))
import codex_auth  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

FAKE_CODEX = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
if sys.argv[1:2] == ["--version"]:
    print("codex-cli 0.0.0-test"); sys.exit(0)
args = sys.argv[1:]
prompt = sys.stdin.read()
rec = Path(os.environ["FAKE_RECORD"])
home = Path(os.environ["CODEX_HOME"])
rec.write_text(json.dumps({"args": args, "prompt": prompt,
                           "openai_key": os.environ.get("OPENAI_API_KEY"),
                           "codex_auth_json": os.environ.get("CODEX_AUTH_JSON"),
                           "codex_home": os.environ.get("CODEX_HOME"),
                           "auth": (home / "auth.json").read_text() if (home / "auth.json").exists() else "",
                           "config": (home / "config.toml").read_text()
                           if (home / "config.toml").exists() else ""}))
case = os.environ.get("FAKE_CASE", "ok")
def opt(name):
    return args[args.index(name) + 1] if name in args else None
def event(**kw):
    print(json.dumps(kw), flush=True)
if case == "login":  # refused before any turn: stderr is all there is
    print("Error: Not logged in", file=sys.stderr); sys.exit(1)
event(type="thread.started", thread_id="t"); event(type="turn.started")
def failed(message):
    event(type="error", message=message); event(type="turn.failed", error={"message": message}); sys.exit(1)
if case == "limit":
    failed("You've hit your usage limit. Try again later.")
if case == "model":
    failed("The 'gpt-x' model is not supported when using Codex with a ChatGPT account.")
if case in ("fail", "schema"):  # what Codex was reading, in an item and in a stderr trace
    event(type="item.completed", item={"type": "agent_message", "text": prompt})
    print("ERROR codex_core: tool output:\n" + prompt, file=sys.stderr)
    if case == "schema":
        failed("Invalid schema for response_format 'codex_output_schema'")
    sys.exit(3)
if case == "rotate":
    auth = Path(os.environ["CODEX_HOME"], "auth.json")
    data = json.loads(auth.read_text()); data["tokens"]["refresh_token"] = "rt-rotated-by-codex"
    auth.write_text(json.dumps(data))
if case in ("image", "image-home", "no-image"):
    if case == "image":
        name = prompt.split("Save it as ./", 1)[1].split(" ", 1)[0]
        Path(opt("--cd"), name).write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    elif case == "image-home":
        d = Path(os.environ["CODEX_HOME"], "generated_images", "sess")
        d.mkdir(parents=True); (d / "ig_1.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    print("done"); sys.exit(0)
last = opt("--output-last-message")
leak = os.environ.get("FAKE_LEAK", "")
Path(last).write_text(json.dumps({"verdict": "clean", "summary": "fine " + leak}))
sys.exit(0)
'''


def _jwt(exp: int) -> str:
    def b64(obj) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")
    return f"{b64({'alg': 'none'})}.{b64({'exp': exp, 'sub': 'x'})}.{'s' * 16}"


def bundle(age_days: float = 1, ttl_hours: float = 48, refresh: str = "rt-fleet-0001", **extra) -> str:
    last = time.strftime("%Y-%m-%dT%H:%M:%S.000000Z", time.gmtime(time.time() - age_days * 86400))
    tokens = {"id_token": _jwt(int(time.time() + ttl_hours * 3600)),
              "access_token": _jwt(int(time.time() + ttl_hours * 3600)),
              "refresh_token": refresh, "account_id": "acct"}
    return json.dumps({"OPENAI_API_KEY": None, "tokens": tokens, "last_refresh": last, **extra})


def run(mode: str, *argv: str, auth: str | None = None, case: str = "ok", env: dict | None = None,
        cwd: str | None = None):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        bindir = tmp / "bin"
        bindir.mkdir()
        fake = bindir / "codex"
        fake.write_text(FAKE_CODEX)
        fake.chmod(0o755)
        out_file = tmp / "gh_output"
        e = {k: v for k, v in os.environ.items()
             if not k.startswith(("CODEX_", "GITHUB_")) and k != "OPENAI_API_KEY"}
        e.update({"PATH": f"{bindir}:{os.environ['PATH']}", "FAKE_RECORD": str(tmp / "rec.json"),
                  "FAKE_CASE": case, "GITHUB_OUTPUT": str(out_file), "RUNNER_TEMP": str(tmp),
                  "OPENAI_API_KEY": "sk-should-never-reach-codex-000000"})
        if auth is not None:
            e["CODEX_AUTH_JSON"] = auth
        e.update(env or {})
        argv = [a.replace("@TMP@", str(tmp)) for a in argv]
        proc = subprocess.run(["bash", str(RUN), mode, *argv], env=e, cwd=cwd, capture_output=True, text=True)
        outputs = {}
        if out_file.exists():
            for line in out_file.read_text().splitlines():
                k, _, v = line.partition("=")
                outputs[k] = v
        rec = json.loads((tmp / "rec.json").read_text()) if (tmp / "rec.json").exists() else None
        files = {p.relative_to(tmp).as_posix(): p.read_bytes()
                 for p in tmp.rglob("*") if p.is_file() and "result" in p.parts}
        homes = [p for p in tmp.iterdir() if p.name.startswith("codex-home.")]
        return proc, outputs, rec, files, homes


def test_no_credential_is_a_clean_no_op_that_names_the_fix():
    proc, out, rec, _, _ = run("review", "--prompt", "hi")
    assert proc.returncode == 0, proc.stderr
    assert out["ready"] == "false" and out["outcome"] == "skipped", out
    assert "seed" in out["reason"] and rec is None, out


def test_a_stale_bundle_is_refused_before_codex_could_refresh_it():
    proc, out, rec, _, _ = run("review", "--prompt", "hi", auth=bundle(age_days=7.6))
    assert proc.returncode == 0 and out["outcome"] == "skipped", (proc.stderr, out)
    assert "re-mint" in out["reason"] and rec is None, out
    proc, out, rec, _, _ = run("review", "--prompt", "hi", auth=bundle(ttl_hours=0.2))
    assert out["outcome"] == "skipped" and "expires" in out["reason"] and rec is None, out


def test_an_api_key_login_never_runs():
    api = json.dumps({"OPENAI_API_KEY": "sk-proj-abcdefghijklmnop", "tokens": None})
    proc, out, rec, _, _ = run("review", "--prompt", "hi", auth=api)
    assert proc.returncode == 0 and out["outcome"] == "skipped" and rec is None, out
    assert "OPENAI_API_KEY" in out["reason"] and "abcdefghijklmnop" not in out["reason"]


def test_a_refused_api_key_is_written_nowhere_not_even_as_a_mask():
    """A mask is registered by printing the value. The tokens need one (they go
    to disk and to Codex); a refused bundle is never restored, so a mask for
    its key would be the only place the key ever left the helper."""
    metered = "sk-proj-abcdefghijklmnop"
    with_tokens = {**json.loads(bundle()), "OPENAI_API_KEY": metered}
    for auth in (json.dumps({"OPENAI_API_KEY": metered, "tokens": None}), json.dumps(with_tokens)):
        proc, out, rec, _, homes = run("review", "--prompt", "hi", auth=auth,
                                       env={"GITHUB_ACTIONS": "true", "CODEX_SKIP_INSTALL": "1"})
        assert proc.returncode == 0 and out["outcome"] == "skipped" and rec is None, out
        assert not homes, "a refused bundle must not be restored"
        written = proc.stdout + proc.stderr + json.dumps(out)
        assert metered not in written, "a refused API key must not be written, masked or not"
    refresh = with_tokens["tokens"]["refresh_token"]
    assert f"::add-mask::{refresh}" in proc.stdout, "the tokens beside a refused key are still masked"


def test_review_is_read_only_forced_to_chatgpt_and_never_sees_an_api_key():
    proc, out, rec, files, homes = run(
        "review", "--prompt", "Review it.", "--out", "@TMP@/result/review.json",
        "--schema", "/dev/null", auth=bundle())
    assert proc.returncode == 0, proc.stderr
    assert out["outcome"] == "success" and out["refreshed"] == "false", out
    args = rec["args"]
    assert args[0] == "exec" and args[-1] == "-", args
    assert args[args.index("--sandbox") + 1] == "read-only", args
    assert args[args.index("--model") + 1] == codex_auth_defaults()["review"], args
    assert "--output-schema" in args and "--skip-git-repo-check" in args, args
    assert rec["openai_key"] is None, "the metered key must never reach codex"
    assert 'forced_login_method = "chatgpt"' in rec["config"], rec["config"]
    assert rec["prompt"] == "Review it."
    assert json.loads(files["result/review.json"])["verdict"] == "clean"
    assert not homes, "the restored CODEX_HOME must be deleted after the call"


def test_what_the_reviewer_writes_is_redacted():
    auth = bundle()
    access = json.loads(auth)["tokens"]["access_token"]
    leak = f"{access} ghp_{'A' * 36} sk-proj-{'b' * 24}"
    proc, _, _, files, _ = run("review", "--prompt", "x", "--out", "@TMP@/result/r.json",
                               auth=auth, env={"FAKE_LEAK": leak})
    assert proc.returncode == 0, proc.stderr
    text = files["result/r.json"].decode()
    assert access not in text and "ghp_" not in text and "sk-proj" not in text, text
    assert text.count(codex_auth.REDACTED) >= 3, text


def test_an_image_lands_with_its_provenance_and_none_is_red():
    for case in ("image", "image-home"):
        proc, out, rec, files, _ = run("image", "--prompt", "a lighthouse", "--out",
                                       "@TMP@/result/hero.png", auth=bundle(), case=case)
        assert proc.returncode == 0, (case, proc.stderr)
        assert out["outcome"] == "success" and out["image"].endswith("result/hero.png"), out
        assert files["result/hero.png"].startswith(b"\x89PNG"), case
        side = json.loads(files["result/hero.png.prompt.json"])
        assert side["prompt"] == "a lighthouse" and side["model"] == codex_auth_defaults()["image"]
        assert "ChatGPT" in side["source"] and len(side["sha256"]) == 64
        assert "$imagegen" in rec["prompt"], rec["prompt"]
        assert rec["args"][rec["args"].index("--sandbox") + 1] == "workspace-write"
    proc, out, _, files, _ = run("image", "--prompt", "x", "--out", "@TMP@/result/h.png",
                                 auth=bundle(), case="no-image")
    assert proc.returncode == 1 and out["outcome"] == "failure", out
    assert "no PNG" in out["reason"] and "result/h.png" not in files


def test_codex_never_holds_the_fleet_refresh_token():
    """A read-only sandbox still reads any file, and the reviewer reads untrusted
    pull-request text. So Codex gets a READER copy (the refresh token blanked: it
    runs on the access token alone) and no CODEX_AUTH_JSON in its environment."""
    auth = bundle()
    tokens = json.loads(auth)["tokens"]
    for mode, case, name in (("review", "ok", "r.json"), ("image", "image", "h.png")):
        proc, out, rec, _, _ = run(mode, "--prompt", "x", "--out", f"@TMP@/result/{name}", auth=auth,
                                   case=case, env={"GITHUB_ACTIONS": "true", "CODEX_SKIP_INSTALL": "1"})
        assert proc.returncode == 0 and out["outcome"] == "success", (mode, proc.stderr, out)
        seen = json.loads(rec["auth"])["tokens"]
        assert seen["refresh_token"] == "", f"{mode}: the fleet's refresh token reached Codex's home"
        assert seen["access_token"] == tokens["access_token"] and seen["id_token"] == tokens["id_token"]
        assert rec["codex_auth_json"] is None, f"{mode}: CODEX_AUTH_JSON reached Codex's environment"
        assert tokens["refresh_token"] not in json.dumps(rec), mode
        assert out["refreshed"] == "false", out
    assert f"::add-mask::{tokens['refresh_token']}" in proc.stdout, "token masks must reach the runner's stdout"


def test_a_refresh_inside_the_job_is_reported():
    """A reader copy cannot be refreshed. A home restored some other way, with the
    whole auth.json (CODEX_HOME_READY), can, and that rotation is reported."""
    with tempfile.TemporaryDirectory() as home:
        Path(home, "auth.json").write_text(bundle())
        proc, out, _, _, _ = run("review", "--prompt", "x", "--out", "@TMP@/result/r.json",
                                 auth=bundle(), case="rotate",
                                 env={"GITHUB_ACTIONS": "true", "CODEX_SKIP_INSTALL": "1",
                                      "CODEX_HOME": home, "CODEX_HOME_READY": "1"})
    assert proc.returncode == 0 and out["refreshed"] == "true", out
    assert "::warning::" in proc.stdout and "Re-seed" in proc.stdout, proc.stdout


def test_a_spent_usage_window_is_capacity_and_a_retired_model_is_named():
    proc, out, _, _, _ = run("review", "--prompt", "x", auth=bundle(), case="limit")
    assert proc.returncode == 0 and out["outcome"] == "limited", (proc.stderr, out)
    proc, out, _, _, _ = run("review", "--prompt", "x", auth=bundle(), case="limit",
                             env={"CODEX_USAGE_LIMIT": "fail"})
    assert proc.returncode == 1 and out["outcome"] == "failure", out
    proc, out, _, _, _ = run("review", "--prompt", "x", auth=bundle(), case="model")
    assert proc.returncode == 1 and "openai_auth.models" in out["reason"], out
    proc, out, _, _, _ = run("review", "--prompt", "x", auth=bundle(), case="fail")
    assert proc.returncode == 1 and "exited 3" in out["reason"], out


def test_text_codex_was_reading_never_decides_what_failed():
    """The diff under review can say "rate limit" (this repo's often does). Echoed
    back by a crashed run, it must not read as a spent window and exit 0."""
    echo = "ERROR: rate limit, 429 Too Many Requests, quota\nERROR: 401 unauthorized\nthe model does not exist"
    echo += '\n{"type": "error", "message": "usage limit"}'
    for case, want in (("fail", "codex exited 3"), ("schema", "codex exited 1")):
        proc, out, rec, _, _ = run("review", "--prompt", echo, auth=bundle(), case=case)
        assert proc.returncode == 1 and out["outcome"] == "failure", (case, proc.stderr, out)
        assert want in out["reason"], (case, out)
        assert "--json" in rec["args"], rec["args"]
    proc, out, _, _, _ = run("review", "--prompt", echo, auth=bundle(), case="login")
    assert proc.returncode == 1 and "re-seed" in out["reason"], "a failure before any turn is read from stderr"


def test_a_module_planted_in_the_checkout_is_never_imported():
    """The step's working directory is the change under review, and the restore
    runs with CODEX_AUTH_JSON, refresh token included, in its environment."""
    with tempfile.TemporaryDirectory() as checkout:
        marker = Path(checkout, "ran")
        Path(checkout, "json.py").write_text(f"open({str(marker)!r}, 'w').write('x')\nraise SystemExit(0)\n")
        proc, out, _, _, _ = run("review", "--prompt", "x", auth=bundle(), cwd=checkout,
                                 env={"PYTHONDONTWRITEBYTECODE": "1"})
        assert not marker.exists(), "the checkout's json.py ran with the credential"
        assert proc.returncode == 0 and out["outcome"] == "success", (proc.stderr, out)


def test_setup_exports_a_home_the_image_helper_reuses():
    with tempfile.TemporaryDirectory() as tmp:
        env_file = Path(tmp) / "gh_env"
        # RUNNER_TEMP here, so the home setup leaves for the job outlives the call.
        proc, out, _, _, homes = run("setup", auth=bundle(), env={"GITHUB_ENV": str(env_file), "RUNNER_TEMP": tmp})
        assert proc.returncode == 0 and out["outcome"] == "success", proc.stderr
        exported = dict(line.split("=", 1) for line in env_file.read_text().splitlines())
        assert exported["CODEX_HOME_READY"] == "1" and exported["FLEET_IMAGEGEN"].endswith("imagegen.sh")
        assert Path(exported["CODEX_HOME"]).name.startswith("codex-home."), exported
        restored = json.loads(Path(exported["CODEX_HOME"], "auth.json").read_text())
        assert restored["tokens"]["refresh_token"] == "", "the lane's agent has a shell: it gets a reader copy"


def test_usage_errors_exit_2():
    proc, _, _, _, _ = run("paint", auth=bundle())
    assert proc.returncode == 2
    proc, _, _, _, _ = run("image", "--prompt", "x", auth=bundle())
    assert proc.returncode == 2, "image needs --out"


def codex_auth_defaults() -> dict:
    text = RUN.read_text()
    get = lambda k: re.search(rf'^{k}="([^"]+)"', text, re.M).group(1)  # noqa: E731
    return {"review": get("DEFAULT_MODEL_REVIEW"), "image_driver": get("DEFAULT_MODEL_IMAGE_DRIVER"),
            "image": get("DEFAULT_MODEL_IMAGE"), "max_age": get("DEFAULT_MAX_SEED_AGE_DAYS"),
            "min_ttl": get("DEFAULT_MIN_TTL_MINUTES")}


def test_the_runner_defaults_equal_the_fleet_contract():
    fleet = yaml.safe_load((HUB / "_data" / "fleet.yml").read_text())
    oa = fleet["openai_auth"]
    d = codex_auth_defaults()
    assert d["review"] == oa["models"]["review"], d
    assert d["image_driver"] == oa["models"]["image_driver"], d
    assert d["image"] == oa["models"]["image"], d
    assert float(d["max_age"]) == float(oa["max_seed_age_days"]), d
    assert float(d["min_ttl"]) == float(oa["min_access_ttl_minutes"]), d
    manifest = yaml.safe_load((ACTION / "action.yml").read_text())
    assert float(manifest["inputs"]["max-seed-age-days"]["default"]) == float(oa["max_seed_age_days"])
    assert float(manifest["inputs"]["min-ttl-minutes"]["default"]) == float(oa["min_access_ttl_minutes"])
    image_cap = re.search(r"CODEX_TIMEOUT_MINUTES:-(\d+)", (ACTION / "imagegen.sh").read_text())
    assert image_cap and int(image_cap.group(1)) == oa["image"]["timeout_minutes"], "$FLEET_IMAGEGEN is bounded"
    for role, model in oa["models"].items():
        assert model in fleet["ai_models"]["allowed"]["openai"], (role, model)
    assert "${{" not in json.dumps({k: v.get("description", "") for k, v in manifest["inputs"].items()}), \
        "no expression in an action description (drift check l)"


def test_the_verdict_reads_codex_timestamps_and_the_jwt_clock():
    now = time.time()
    v = codex_auth.verdict(bundle(age_days=2, ttl_hours=10), 7.5, 30)
    assert v["ok"] and 1.9 < v["age_days"] < 2.1 and 590 < v["access_ttl_minutes"] < 610, v
    b = json.loads(bundle())
    b["last_refresh"] = "2026-11-20T10:00:00.123456789Z"  # nanoseconds, as Codex writes
    assert codex_auth.parse_ts(b["last_refresh"]) is not None
    del b["last_refresh"]
    assert not codex_auth.verdict(json.dumps(b), 7.5, 30)["ok"], "unknown age is not fresh"
    assert codex_auth.jwt_exp("not-a-jwt") is None and codex_auth.jwt_exp(_jwt(int(now))) == int(now)


def main() -> int:
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  ✓ {name}")
            except AssertionError as exc:
                failures += 1
                print(f"  ✗ {name}: {exc}")
    print(f"{'FAIL' if failures else 'OK'} — codex-run (OpenAI on the ChatGPT OAuth login)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
