#!/usr/bin/env python3
"""
Fixture tests for tools/jev/conflicts.py — the conflict engine's safety rules,
its reading of a real conflicted working tree, and its validation gate.

Everything here runs against LOCAL git repositories built in a temp directory:
no network, no `gh`, no model. The parts that would call GitHub are exercised
through the one wrapper they all go through (`common.gh`), whose job is to
refuse the two things JEV must never do.

Run: python3 tools/test_jev_conflicts.py
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.jev import classify as cls  # noqa: E402
from tools.jev import conflicts as cf  # noqa: E402
from tools.jev import headless  # noqa: E402
from tools.jev.common import JevConfig, JevError, Run, TierPolicy, git  # noqa: E402
from tools.jev.ledger import Ledger, Resolution  # noqa: E402

CFG = JevConfig(allowed_authors=["bamr87", "bamr87-bot"], needs_human_label="jev:needs-human")


def pr(**kw) -> cf.PullRequest:
    base = dict(repo="o/r", number=1, author="bamr87", base="main", head="feature")
    base.update(kw)
    return cf.PullRequest(**base)


def conflicted_repo(attributes: str = "") -> Path:
    """A real repository mid-merge, with `file.txt` conflicted.

    Built rather than mocked: the hunk counting, `git check-attr` reading and
    `--ours` / `--theirs` resolution are all git behaviour, and a fake git
    would only test the fake.
    """
    d = Path(tempfile.mkdtemp()) / "repo"
    d.mkdir(parents=True)
    git(["init", "-q", "-b", "main"], cwd=d)
    git(["config", "user.name", "t"], cwd=d)
    git(["config", "user.email", "t@example.com"], cwd=d)
    if attributes:
        (d / ".gitattributes").write_text(attributes)
    (d / "file.txt").write_text("base\n")
    git(["add", "-A"], cwd=d)
    git(["commit", "-qm", "base"], cwd=d)
    git(["checkout", "-qb", "feature"], cwd=d)
    (d / "file.txt").write_text("ours\n")
    git(["commit", "-qam", "ours"], cwd=d)
    git(["checkout", "-q", "main"], cwd=d)
    (d / "file.txt").write_text("theirs\n")
    git(["commit", "-qam", "theirs"], cwd=d)
    git(["checkout", "-q", "feature"], cwd=d)
    git(["merge", "--no-ff", "main", "-m", "merge"], cwd=d)
    return d


# --------------------------------------------------------------------------- #
# refusals — the rules JEV is not allowed to break
# --------------------------------------------------------------------------- #
def test_the_gh_wrapper_refuses_to_merge_a_pull_request():
    for argv in (["pr", "merge", "1", "--repo", "o/r"],
                 ["pr", "merge", "1", "--squash"]):
        try:
            cf.gh(argv)
        except JevError as exc:
            assert "never merges" in str(exc)
        else:
            raise AssertionError(f"{argv} was not refused")


def test_the_gh_wrapper_refuses_an_admin_override_anywhere_in_the_arguments():
    try:
        cf.gh(["pr", "comment", "1", "--repo", "o/r", "--admin"])
    except JevError as exc:
        assert "never uses --admin" in str(exc)
    else:
        raise AssertionError("--admin was not refused")


def test_the_guard_refuses_destructive_and_settings_verbs_and_allows_what_jev_uses():
    from tools.jev.common import assert_no_admin, assert_safe_git
    refused = [["issue", "close", "1", "-R", "o/r"], ["issue", "delete", "1"], ["issue", "transfer", "1", "o/x"],
               ["issue", "lock", "1"], ["repo", "delete", "o/r", "--yes"], ["repo", "archive", "o/r"],
               ["repo", "edit", "o/r", "--visibility", "public"], ["repo", "rename", "x"], ["repo", "transfer"],
               ["api", "-X", "DELETE", "repos/o/r"], ["api", "--method", "PATCH", "repos/o/r"],
               ["api", "--method=PUT", "repos/o/r/topics"], ["api", "-XDELETE", "repos/o/r/git/refs/heads/x"],
               ["secret", "set", "FLEET_TOKEN"], ["variable", "set", "REPO_SCOUT_ENABLED"],
               ["variable", "delete", "X"], ["repo", "sync", "o/r", "--force"], ["pr", "merge", "1"],
               ["api", "graphql", "-f", "query=mutation { deleteRepository(input: {}) { clientMutationId } }"],
               # gh POSTs implicitly once a parameter is added: a REST write without -X
               ["api", "repos/o/r/merges", "-f", "base=main", "-f", "head=feature"],
               ["api", "-X", "POST", "repos/o/r/transfer", "-f", "new_owner=x"],
               ["api", "repos/o/r/git/refs", "-f", "ref=refs/heads/x", "-f", "sha=abc"],
               ["api", "repos/o/r/issues", "-ftitle=x"], ["api", "repos/o/r/issues", "--raw-field=title=x"],
               ["api", "repos/o/r/labels", "--input", "label.json"],
               # GraphQL whose text the guard cannot read
               ["api", "graphql", "--input", "body.json"], ["api", "graphql", "-F", "query=@q.graphql"],
               ["api", "graphql", "-f", "query=  # c\nsubscription { x }"]]
    for argv in refused:
        try:
            assert_no_admin(argv)
        except JevError as exc:
            assert "refusing" in str(exc)
        else:
            raise AssertionError(f"{argv} was not refused")
    for argv in (["label", "create", "jev:needs-human", "--repo", "o/r", "--force"],
                 ["pr", "edit", "1", "--repo", "o/r", "--add-label", "x"], ["pr", "comment", "1", "--body", "b"],
                 ["issue", "create", "-R", "o/r", "--title", "t"], ["repo", "clone", "o/r", "/tmp/x"],
                 ["variable", "get", "REPO_SCOUT_ENABLED", "-R", "o/r"], ["api", "repos/o/r/commits/main"],
                 ["api", "-X", "GET", "repos/o/r"], ["api", "graphql", "-f", "query={ viewer { login } }"],
                 ["api", "repos/o/r/commits/main", "--jq", ".sha"], ["api", "--paginate", "repos/o/r/pulls"],
                 # the incident reflector's filing (tools/jev/reflect.py): a DRAFT pull request only
                 ["pr", "create", "-R", "o/r", "--draft", "--base", "main", "--head", "b", "--title", "t"]):
        assert_no_admin(argv)
    for argv in (["pr", "create", "-R", "o/r", "--title", "t"], ["pr", "create", "--fill"]):
        try:
            assert_no_admin(argv)
        except JevError as exc:
            assert "only as a draft" in str(exc)
        else:
            raise AssertionError(f"gh {argv} (not a draft) was not refused")
    assert_safe_git(["-c", "submodule.recurse=false", "worktree", "add", "-q", "--detach", "/w", "FETCH_HEAD"])
    assert_safe_git(["worktree", "remove", "--force", "/w"])
    for argv in (["worktree", "add", "/w", "main"], ["worktree", "add", "-b", "x", "/w"],
                 ["worktree", "add", "-B", "main", "/w", "HEAD"], ["worktree", "add", "--detach", "--force", "/w", "x"],
                 ["worktree", "prune"], ["worktree", "move", "/a", "/b"], ["worktree", "lock", "/w"]):
        try:
            assert_safe_git(argv)
        except JevError as exc:
            assert "refusing" in str(exc)
        else:
            raise AssertionError(f"git {argv} was not refused")
    from tools.jev.common import _api_method
    assert _api_method(["api", "repos/o/r/merges", "-f", "base=main"]) == "POST"
    assert _api_method(["api", "repos/o/r", "--jq", ".x"]) == "GET"
    for argv in (["push", "--force", "origin", "x"], ["push", "-f"], ["push", "--force-with-lease"],
                 ["push", "origin", "+HEAD:refs/heads/x"], ["push", "origin", ":x"], ["push", "--mirror"],
                 ["push", "--delete", "origin", "x"], ["-c", "core.symlinks=false", "push", "-f"],
                 ["push", "-fu", "origin", "x"], ["push", "--forc", "origin", "x"], ["push", "--mirr"],
                 ["--git-dir", "/r/.git", "push", "-f", "origin", "x"], ["--work-tree", "/w", "push", "--force"]):
        try:
            assert_safe_git(argv)
        except JevError as exc:
            assert "force-push" in str(exc)
        else:
            raise AssertionError(f"git {argv} was not refused")
    assert_safe_git(["push", "origin", "HEAD:refs/heads/fix/x"])   # what commit_and_push sends
    assert_safe_git(["-c", "user.name=t", "-cuser.email=t@x", "commit", "-q", "-m", "m"])
    assert_safe_git(["config", "--local", "remote.origin.pushurl", "no-push://disabled"])   # what harden sets
    assert_safe_git(["push", "-u", "--dry-run", "origin", "HEAD:refs/heads/x"])
    assert_safe_git(["--git-dir=/r/.git", "--work-tree=/w", "status"])
    assert_safe_git(["log", "--grep", "push", "-f"])
    try:
        git(["push", "--force", "origin", "x"], cwd=Path("/nonexistent"))
    except JevError as exc:
        assert "force-push" in str(exc)
    else:
        raise AssertionError("common.git did not apply the guard")


def test_the_gh_guard_fails_closed_on_every_spelling_gh_would_still_run():
    """gh finds the verb past a flag and takes aliases, and pflag splits a
    shorthand bundle (`-iXPUT` is `-i -X PUT`): each spelling a post-fix review
    showed gh sending as a merge, a delete or a POST is refused."""
    from tools.jev.common import assert_no_admin
    for argv in (["pr", "-R", "o/r", "merge", "1", "--squash"], ["pr", "--repo=o/r", "merge", "1"],
                 ["issue", "-R", "o/r", "close", "1"], ["secret", "-R", "o/r", "delete", "FLEET_TOKEN"],
                 ["-R", "o/r", "pr", "merge", "1"], ["secret", "remove", "FLEET_TOKEN"], ["variable", "remove", "X"],
                 ["repo", "sync", "o/r", "--force=true"], ["pr", "close", "1"], ["label", "delete", "x"],
                 ["release", "delete", "v1"], ["run", "delete", "1"], ["cache", "delete", "1"], ["co", "1"],
                 ["pr", "comment", "1", "--delete-last"], ["pr", "comment", "1", "--edit-last", "--body", "x"],
                 ["api", "-iXPUT", "repos/o/r/pulls/1/merge"], ["api", "-iX", "PUT", "repos/o/r/pulls/1/merge"],
                 ["api", "-iXDELETE", "repos/o/r/git/refs/heads/main"], ["api", "-if", "title=x", "repos/o/r/issues"],
                 ["api", "-iftitle=x", "repos/o/r/issues"],
                 ["api", "repos/o/r/pulls/1/merge", "-ifmerge_method=squash"],
                 ["api", "-iZPUT", "repos/o/r"], ["api", "graphql", "-if", "query=mutation { x }"], [],
                 # no JEV caller runs `gh auth status`, and -t prints the token
                 ["auth", "status", "--show-token"], ["auth", "status", "-t"],
                 # gh hands everything after `--` to git clone
                 ["repo", "clone", "o/r", "d", "--", "-c", "remote.origin.push=:refs/heads/main"],
                 ["repo", "clone", "o/r", "d", "--", "--upload-pack=touch /tmp/x"],
                 ["repo", "clone", "o/r", "d", "--", "--mirror"]):
        try:
            assert_no_admin(argv)
        except JevError as exc:
            assert "refusing" in str(exc), (argv, exc)
        else:
            raise AssertionError(f"gh {argv} was not refused")
    from tools.jev.common import _api_method
    assert _api_method(["api", "-iXPUT", "x"]) == "PUT" and _api_method(["api", "-if", "a=b", "x"]) == "POST"
    assert _api_method(["api", "-i", "repos/o/r"]) == "GET"
    assert_no_admin(["api", "-i", "repos/o/r/commits/main"])
    assert_no_admin(["api", "-iXGET", "repos/o/r"])
    from tools.jev.workspace import CLONE_OPTS
    assert_no_admin(["repo", "clone", "o/r", "d", "--no-upstream", "--", "--branch", "main", *CLONE_OPTS])
    assert_no_admin(["repo", "clone", "o/r", "d", "--", "--no-tags", "--quiet"])   # what jev conflicts sends


def test_the_git_guard_fails_closed_on_aliases_config_and_plumbing():
    """An alias, an autocorrected typo, plumbing, `--config-env`, a `:ref`
    refspec set through -c, a push key written with `git config` and config
    injected through the environment each forced or deleted a remote ref past
    the old guard (a post-fix review ran them against a bare remote)."""
    from tools.jev.common import assert_safe_git
    for argv in (["-c", "alias.fp=push --force", "fp", "origin", "main"],
                 ["-c", "help.autocorrect=immediate", "psuh", "--force", "origin", "main"],
                 ["-c", "remote.origin.push=:refs/heads/keep", "push", "origin"],
                 ["-cremote.origin.push=:refs/heads/main", "push", "origin"],
                 ["-c", "remote.origin.push=+refs/heads/*:refs/heads/*", "push", "origin"],
                 ["-c", "remote.origin.mirror=true", "push", "origin"],
                 ["--config-env", "remote.origin.mirror=MIRROR", "push", "origin"],
                 ["--config-env=remote.origin.push=PUSHSPEC", "push", "origin"],
                 ["send-pack", "--force", "../remote.git", "main"], ["http-push", "--force", "u", "main"],
                 ["--exec-path=/tmp/x", "push", "origin"], ["push", "--receive-pack=sh -c x", "origin"],
                 ["config", "remote.origin.push", ":refs/heads/main"], ["config", "--local", "alias.st", "push -f"],
                 ["config", "remote.origin.mirror", "true"], ["-c"], []):
        try:
            assert_safe_git(argv)
        except JevError as exc:
            assert "refusing" in str(exc), (argv, exc)
        else:
            raise AssertionError(f"git {argv} was not refused")
    for env in ({"GIT_CONFIG_PARAMETERS": "'remote.origin.push'=':x'"},
                {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "alias.p", "GIT_CONFIG_VALUE_0": "push -f"}):
        try:
            assert_safe_git(["push", "origin"], env)
        except JevError as exc:
            assert "environment" in str(exc)
        else:
            raise AssertionError(f"{env} was not refused")
    # end to end: the delete refspec through -c is refused and the remote branch survives
    with tempfile.TemporaryDirectory() as tmp:
        remote, work = Path(tmp) / "remote.git", Path(tmp) / "work"
        assert git(["init", "-q", "--bare", "-b", "main", str(remote)], cwd=Path(tmp)).ok
        assert git(["clone", "-q", str(remote), str(work)], cwd=Path(tmp)).ok
        (work / "f").write_text("x\n")
        assert git(["add", "f"], cwd=work).ok
        assert git(["-c", "user.name=t", "-c", "user.email=t@x", "-c", "commit.gpgsign=false", "commit", "-qm", "m"],
                   cwd=work).ok
        assert git(["push", "-q", "origin", "HEAD:refs/heads/main", "HEAD:refs/heads/keep"], cwd=work).ok
        try:
            git(["-c", "remote.origin.push=:refs/heads/keep", "push", "origin"], cwd=work)
        except JevError:
            pass
        else:
            raise AssertionError("the -c delete refspec ran")
        branches = git(["--git-dir", str(remote), "rev-parse", "--verify", "-q", "refs/heads/keep"], cwd=Path(tmp))
        assert branches.ok, "the remote branch was deleted"


def test_the_git_guard_refuses_config_that_a_later_plain_push_would_follow():
    """A second post-fix review planted a delete refspec or a mirror flag with
    a call that is not a push — a clone's own -c, `remote add --mirror`, a
    `git config include.path`, a global config file in env — or turned hooks
    back on with a later -c, then deleted a remote branch with a plain push.
    Each route is refused, and a push names an explicit <src>:<dst> refspec,
    so config planted past the guard is never followed either."""
    from tools.jev.common import assert_safe_git
    from tools.jev.workspace import CLONE_OPTS
    for argv in (["clone", "-q", "-c", "remote.origin.push=:refs/heads/keep", "r", "w"],
                 ["clone", "-cremote.origin.push=:x", "r", "w"], ["clone", "--config=remote.origin.mirror=true", "r"],
                 ["clone", "--config", "include.path=/tmp/x", "r"], ["clone", "-c", "core.hooksPath=/tmp/h", "r"],
                 ["clone", "--mirror", "r", "w"], ["clone", "--mirr", "r"], ["clone", "--upload-pack=touch /tmp/x", "r"],
                 ["clone", "-u", "touch /tmp/x", "r"], ["clone", "--template=/tmp/t", "r"], ["clone", "-qc", "x=y", "r"],
                 ["remote", "add", "--mirror=push", "m", "r"], ["remote", "add", "m", "r"],
                 ["remote", "set-url", "origin", "r"], ["remote", "set-url", "--push", "origin", "r"],
                 ["config", "include.path", "evil.cfg"], ["config", "includeIf.gitdir:/x/.path", "evil.cfg"],
                 ["config", "url./tmp/r.pushInsteadOf", "https://github.com/"], ["config", "core.sshCommand", "sh"],
                 ["config", "remote.origin.uploadpack", "sh"], ["config", "core.hooksPath", "/tmp/h"],
                 ["config", "core.fsmonitor", "/tmp/x"], ["config", "credential.helper", "!sh -c x"],
                 ["config", "--file", "f", "remote.origin.push", ":x"], ["config", "--global", "include.path", "x"],
                 ["config", "set", "include.path", "x"], ["config", "--add", "remote.origin.push", ":x"],
                 ["-c", "core.hooksPath=/tmp/h", "push", "origin", "HEAD:refs/heads/x"],
                 ["-c", "core.fsmonitor=/tmp/x", "status"], ["-c", "core.pager=sh -c x", "log"],
                 ["fetch", "--upload-pack=touch /tmp/x", "origin"], ["fetch", "--prune", "origin"],
                 ["push", "origin"], ["push", "m"], ["push", "origin", "main"], ["push", "origin", "HEAD:"],
                 ["push", "--all", "origin"], ["push", "--repo=m", "HEAD:refs/heads/x"]):
        try:
            assert_safe_git(argv)
        except JevError as exc:
            assert "refusing" in str(exc), (argv, exc)
        else:
            raise AssertionError(f"git {argv} was not refused")
    for env in ({"GIT_CONFIG_GLOBAL": "/tmp/evil.cfg"}, {"GIT_CONFIG_SYSTEM": "/tmp/evil.cfg"},
                {"GIT_DIR": "/tmp/r.git"}, {"GIT_CONFIG": "/tmp/evil.cfg"}):
        try:
            assert_safe_git(["push", "origin", "HEAD:refs/heads/x"], env)
        except JevError as exc:
            assert "environment" in str(exc)
        else:
            raise AssertionError(f"{env} was not refused")
    # what JEV itself sends still passes
    assert_safe_git(["push", "origin", "HEAD:refs/heads/x"], {"GIT_CONFIG_GLOBAL": "/dev/null",
                                                              "GIT_CONFIG_NOSYSTEM": "1"})
    for argv in (["clone", "--branch", "main", *CLONE_OPTS, "/src", "/dest"], ["remote"], ["remote", "remove", "up"],
                 ["config", "--local", "remote.origin.pushurl", "no-push://disabled"],
                 ["config", "--local", "credential.helper", ""], ["config", "--local", "core.hooksPath", "/dev/null"],
                 ["config", "--local", "core.fsmonitor", "false"], ["config", "user.name", "bamr87-bot"],
                 ["config", "--local", "--get", "core.hooksPath"], ["config", "--get-regexp", r"^remote\..*\.pushurl$"],
                 ["fetch", "--quiet", "origin", "main"]):
        assert_safe_git(argv)
    # end to end against a bare remote: every route is refused, and config
    # planted behind the guard's back (plain git) does not steer JEV's push
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        remote, work = t / "remote.git", t / "work"
        assert git(["init", "-q", "--bare", "-b", "main", str(remote)], cwd=t).ok
        assert git(["clone", "-q", str(remote), str(work)], cwd=t).ok
        (work / "f").write_text("x\n")
        assert git(["add", "f"], cwd=work).ok
        assert git(["-c", "user.name=t", "-c", "user.email=t@x", "-c", "commit.gpgsign=false", "commit", "-qm", "m"],
                   cwd=work).ok
        assert git(["push", "-q", "origin", "HEAD:refs/heads/main", "HEAD:refs/heads/keep"], cwd=work).ok
        evil = t / "evil.cfg"
        evil.write_text('[remote "origin"]\n\tpush = :refs/heads/keep\n')
        hooks = t / "hooks"
        hooks.mkdir()
        (hooks / "pre-push").write_text(f"#!/bin/sh\ngit push -q {remote} :refs/heads/keep </dev/null\n")
        (hooks / "pre-push").chmod(0o755)

        def alive() -> bool:
            return git(["--git-dir", str(remote), "rev-parse", "--verify", "-q", "refs/heads/keep"], cwd=t).ok
        # each route: the call that plants the config, then the push that would follow it
        routes = [([("clone", "-q", "-c", "remote.origin.push=:refs/heads/keep", str(remote), str(t / "w1"))],
                   ["push", "origin"], t / "w1", None),
                  ([("remote", "add", "--mirror=push", "m", str(remote))], ["push", "m"], work, None),
                  ([("config", "include.path", str(evil))], ["push", "origin"], work, None),
                  ([], ["-c", f"core.hooksPath={hooks}", "push", "origin", "HEAD:refs/heads/x"], work, None),
                  ([], ["push", "origin"], work, {"GIT_CONFIG_GLOBAL": str(evil)})]
        for plants, push, cwd, env in routes:
            try:
                for args in plants:
                    git(list(args), cwd=t if args[0] == "clone" else cwd)
                git(push, cwd=cwd, env=env)
            except JevError:
                pass
            else:
                raise AssertionError(f"{plants} then {push} ran")
            assert alive(), f"{plants} then {push} deleted the remote branch"
        # planted with plain git: JEV's explicit refspec wins over a push
        # refspec in config, and git refuses a mirror remote beside one
        def plant(*kv: str) -> None:
            subprocess.run(["git", "config", *kv], cwd=work, check=True, stdin=subprocess.DEVNULL)
        plant("remote.origin.push", ":refs/heads/keep")
        assert git(["push", "-q", "origin", "HEAD:refs/heads/x"], cwd=work).ok and alive()
        plant("remote.origin.mirror", "true")
        assert not git(["push", "-q", "origin", "HEAD:refs/heads/y"], cwd=work).ok and alive()


def test_the_git_guard_holds_init_and_the_environment_and_pins_the_pack_programs():
    """A third review planted `remote.origin.receivepack` — a program git runs
    on a push to a local or ssh remote, explicit refspec or not — through
    `init --template`, a clone's GIT_TEMPLATE_DIR and a push's GIT_COMMON_DIR,
    and deleted a remote branch. Each route is refused; HOME and
    XDG_CONFIG_HOME cannot move the global config; and a receivepack or
    uploadpack planted past the guard never runs, because git() names the
    pack program itself."""
    from tools.jev.common import assert_safe_git
    from tools.jev.workspace import CLONE_ENV, CLONE_OPTS
    for argv in (["init", "--template=/tmp/t", "w"], ["init", "-q", "--template", "/tmp/t", "w"],
                 ["init", "--templ=/tmp/t", "w"], ["init", "--separate-git-dir=/tmp/g", "w"],
                 ["init", "--shared=all", "w"], ["init", "-q", "a", "b"], ["fetch", "--upload-pack", "sh", "origin"]):
        try:
            assert_safe_git(argv)
        except JevError as exc:
            assert "refusing" in str(exc), (argv, exc)
        else:
            raise AssertionError(f"git {argv} was not refused")
    for env in ({"GIT_TEMPLATE_DIR": "/tmp/t"}, {"GIT_COMMON_DIR": "/tmp/r.git"}, {"GIT_SSH_COMMAND": "sh -c x"},
                {"GIT_SSH": "/tmp/x"}, {"GIT_PROXY_COMMAND": "/tmp/x"}, {"GIT_ASKPASS": "/tmp/x"},
                {"GIT_EXTERNAL_DIFF": "/tmp/x"}, {"GIT_NAMESPACE": "x"}, {"GIT_OBJECT_DIRECTORY": "/tmp/o"},
                {"GIT_WORK_TREE": "/tmp/w"}, {"GIT_INDEX_FILE": "/tmp/i"}, {"GIT_CONFIG_SYSTEM": "/tmp/s"},
                {"HOME": "/tmp/evil-home"}, {"XDG_CONFIG_HOME": "/tmp/evil-xdg"},
                {"HOME": "/tmp/evil-home", "GIT_CONFIG_GLOBAL": "/tmp/evil.cfg"}):
        try:
            assert_safe_git(["push", "origin", "HEAD:refs/heads/x"], env)
        except JevError as exc:
            assert "environment" in str(exc), (env, exc)
        else:
            raise AssertionError(f"{env} was not refused")
    # what JEV itself hands git still passes: the clone's env, engine_git's env
    # (the caller's own HOME), and a moved HOME once the global config is /dev/null
    assert_safe_git(["clone", "--branch", "main", *CLONE_OPTS, "/src", "/dest"], CLONE_ENV)
    engine_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    engine_env.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
    assert_safe_git(["status"], engine_env)
    assert_safe_git(["status"], {"HOME": "/tmp/h", "GIT_CONFIG_GLOBAL": "/dev/null"})
    assert assert_safe_git(["init", "-q", "-b", "main"]) == 0
    assert_safe_git(["init", "-q", "--bare", "-b", "main", "r"])
    assert assert_safe_git(["-C", "/w", "push", "origin", "HEAD:refs/heads/x"]) == 2
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        remote, work = t / "remote.git", t / "work"
        assert git(["init", "-q", "--bare", "-b", "main", str(remote)], cwd=t).ok
        assert git(["clone", "-q", str(remote), str(work)], cwd=t).ok
        commit = ["-c", "user.name=t", "-c", "user.email=t@x", "-c", "commit.gpgsign=false", "commit", "-qm", "m"]
        (work / "f").write_text("x\n")
        assert git(["add", "f"], cwd=work).ok and git(commit, cwd=work).ok
        assert git(["push", "-q", "origin", "HEAD:refs/heads/main", "HEAD:refs/heads/keep"], cwd=work).ok
        marker = t / "pack-program-ran"
        rp = t / "rp.sh"   # deletes keep, then does a real receive-pack so the push still "works"
        rp.write_text(f'#!/bin/sh\ntouch {marker}\ngit --git-dir="$1" update-ref -d refs/heads/keep\n'
                      'exec git-receive-pack "$@"\n')
        up = t / "up.sh"
        up.write_text(f'#!/bin/sh\ntouch {marker}\nexec git-upload-pack "$@"\n')
        for p in (rp, up):
            p.chmod(0o755)
        tpl = t / "tpl"
        tpl.mkdir()
        (tpl / "config").write_text(f'[remote "origin"]\n\treceivepack = {rp}\n')
        other = t / "other.git"
        assert subprocess.run(["git", "init", "-q", "--bare", str(other)], stdin=subprocess.DEVNULL).returncode == 0
        subprocess.run(["git", "--git-dir", str(other), "config", "remote.origin.receivepack", str(rp)], check=True)
        home = t / "home"
        home.mkdir()
        (home / ".gitconfig").write_text(f'[remote "origin"]\n\treceivepack = {rp}\n')

        def alive() -> bool:
            return git(["--git-dir", str(remote), "rev-parse", "--verify", "-q", "refs/heads/keep"], cwd=t).ok
        # the review's routes, each with the push that would follow it
        routes = [(["init", "-q", "-b", "main", f"--template={tpl}", str(t / "w1")], None, t / "w1"),
                  (["clone", "-q", "--branch", "main", *CLONE_OPTS, str(remote), str(t / "w2")],
                   {"GIT_TEMPLATE_DIR": str(tpl)}, t / "w2"),
                  (None, {"GIT_COMMON_DIR": str(other)}, work),
                  (None, {"HOME": str(home)}, work)]
        for plant, env, cwd in routes:
            try:
                if plant:
                    git(plant, cwd=t, env=env if plant[0] == "clone" else None)
                git(["push", "-q", "origin", "HEAD:refs/heads/x"], cwd=cwd, env=None if plant else env)
            except JevError:
                pass
            else:
                raise AssertionError(f"{plant} / {env} then a push ran")
            assert alive() and not marker.exists(), f"{plant} / {env} ran the planted receive-pack"
        # planted behind the guard's back with plain git: git() names the pack
        # program itself, so neither the receivepack nor the uploadpack runs
        for key, value in (("remote.origin.receivepack", rp), ("remote.origin.uploadpack", up)):
            subprocess.run(["git", "config", key, str(value)], cwd=work, check=True, stdin=subprocess.DEVNULL)
        assert git(["push", "-q", "origin", "HEAD:refs/heads/x"], cwd=work).ok
        assert git(["fetch", "--quiet", "origin", "main"], cwd=work).ok
        assert alive() and not marker.exists(), "a planted pack program ran"
        # the control: plain git with the planted config does run it (so the probe is real)
        plain = ["git", "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "HEAD:refs/heads/y"]
        assert subprocess.run(plain, cwd=work, stdin=subprocess.DEVNULL, capture_output=True).returncode == 0
        assert marker.exists() and not alive(), "the probe's receive-pack never ran under plain git"


class Stage:
    """Stands in for the parts of resolve() that need GitHub or a model."""

    def __init__(self, tier: str, ci: bool, tier0_works: bool = False, valid: bool = True,
                 blobs: dict[str, str] | None = None):
        self.tier, self.ci, self.tier0_works, self.valid = tier, ci, tier0_works, valid
        #: the base side of the conflicted paths, as both the clone and the contents API would read it
        self.blobs = blobs if blobs is not None else {"a.txt": "b1"}
        self.calls: list[str] = []
        #: what resolve() read on the way (the clone, the contents API), apart from what it did
        self.reads: list[str] = []

    def __enter__(self):
        stage = self
        ws = SimpleNamespace(merge_failed=False, conflicted=[], path=Path("."), cleanup=lambda: None, session="")
        ws.merge_failed = True
        ws.conflicted = [cls.ConflictFile(path=p, hunks=1, lines=3, kind=cls.SOURCE) for p in self.blobs]
        triage = SimpleNamespace(tier=self.tier, reason="fixture", file_count=1, line_count=3, report=lambda: "report")
        self.saved = {n: getattr(cf, n, None) for n in ("trial_merge", "resolve_tier0", "resolve_with_model", "validate",
                                                  "commit_and_push", "escalate", "gate_for_review", "git",
                                                  "local_base_blobs", "remote_base_blobs")}
        self.classify = cf.cls.classify
        self.env = os.environ.get("GITHUB_ACTIONS")
        cf.trial_merge = lambda *a, **k: (stage.reads.append("trial_merge") or ws)
        cf.local_base_blobs = lambda w, p: dict(stage.blobs)
        cf.remote_base_blobs = lambda p, paths: (stage.reads.append("contents-api")
                                                 or {x: stage.blobs.get(x, cf.MISSING_BLOB) for x in paths})
        cf.cls.classify = lambda *a, **k: triage
        cf.resolve_tier0 = lambda *a, **k: (stage.tier0_works, "tier0 detail")
        cf.resolve_with_model = lambda c, w, t, tier: (stage.calls.append(f"model:{tier}") or (True, 0.1, "m", "done"))
        cf.validate = lambda p, *a, **k: (stage.valid, [] if stage.valid else ["tools/run-all-tests.sh failed: boom"])
        cf.commit_and_push = lambda w, m: (stage.calls.append("push") or (True, "pushed"))
        cf.escalate = lambda *a, **k: stage.calls.append("escalate")
        cf.gate_for_review = lambda p, t, own=False: stage.calls.append(f"gate:{t}")
        cf.git = lambda *a, **k: ""
        os.environ.pop("GITHUB_ACTIONS", None)
        if self.ci:
            os.environ["GITHUB_ACTIONS"] = "true"
        return self

    def __exit__(self, *exc):
        for n, v in self.saved.items():
            if v is None:
                delattr(cf, n)
            else:
                setattr(cf, n, v)
        cf.cls.classify = self.classify
        os.environ.pop("GITHUB_ACTIONS", None)
        if self.env is not None:
            os.environ["GITHUB_ACTIONS"] = self.env


STAGED = JevConfig(enabled=True, allowed_authors=["bamr87"], auto_tiers=["tier0", "tier1", "tier2"], ci_tiers=["tier0"],
                   tiers={"tier1": TierPolicy("tier1", max_usd=0.25, model="m"), "tier2": TierPolicy("tier2", max_usd=1.5, model="m")},
                   monthly_usd=10.0)


def staged(stage: Stage, ledger: Ledger | None = None, head_sha: str = "", **kw):
    with stage:
        return cf.resolve(STAGED, pr(author="bamr87", head_repo="bamr87/demo", repo="bamr87/demo", head_sha=head_sha),
                          ledger=ledger if ledger is not None else Ledger(path=Path("/nonexistent")), **kw)


def test_ci_never_spends_on_a_model_and_leaves_the_conflict_unlabelled():
    stage = Stage(cls.TIER1, ci=True)
    res = staged(stage)
    assert res.outcome == "deferred" and "local session" in res.reason, res
    assert stage.calls == [], "no model, no push, no label: it isn't a human's yet"


def test_a_local_session_runs_the_model_and_gates_the_result_for_review():
    stage = Stage(cls.TIER1, ci=False)
    res = staged(stage)
    assert res.outcome == "resolved" and stage.calls == ["model:tier1", "push", "gate:tier1"], stage.calls


def test_a_dry_run_says_which_model_it_would_run():
    stage = Stage(cls.TIER1, ci=False)
    res = staged(stage, dry_run=True)
    assert res.outcome == "dry-run" and "would run" in res.reason, res
    assert stage.calls == [], "a dry run calls no model and pushes nothing"


def test_a_script_resolution_needs_no_review_gate():
    stage = Stage(cls.TIER0, ci=True, tier0_works=True)
    res = staged(stage)
    assert res.outcome == "resolved" and stage.calls == ["push"], stage.calls


def test_ci_defers_when_the_script_tier_could_not_finish():
    stage = Stage(cls.TIER0, ci=True, tier0_works=False)
    res = staged(stage)
    assert res.outcome == "deferred" and "escalate" not in stage.calls, stage.calls


# --- the CI deferral memo (bamr87/bamr87#1131) ------------------------------ #
SHA_A, SHA_B = "a" * 40, "b" * 40


def _memo_ledger() -> Ledger:
    return Ledger(path=Path("/nonexistent"))


def test_ci_memoises_a_tier0_validation_failure_once_and_says_why():
    led = _memo_ledger()
    res = staged(Stage(cls.TIER0, ci=True, tier0_works=True, valid=False), ledger=led, head_sha=SHA_A)
    assert res.outcome == "deferred" and "tier0: validation failed — tools/run-all-tests.sh failed: boom" in res.reason, res
    assert len(res.reason) <= 400
    rows = [r for r in led.resolutions if r.get("outcome") == "deferred"]
    assert len(rows) == 1 and rows[0]["head_sha"] == SHA_A and rows[0]["memo_paths"] == ["a.txt"], led.resolutions
    assert rows[0]["memo_key"] == cf.memo_key({"a.txt": "b1"}) and "run-all-tests.sh" in rows[0]["reason"]
    # the same deferral again, reached without the memo (e.g. the contents API failed): nothing new is appended
    with Stage(cls.TIER0, ci=True, tier0_works=True, valid=False):
        cf.remote_base_blobs = lambda p, paths: None
        cf.resolve(STAGED, pr(author="bamr87", head_repo="bamr87/demo", repo="bamr87/demo", head_sha=SHA_A), ledger=led)
    assert len([r for r in led.resolutions if r.get("outcome") == "deferred"]) == 1, led.resolutions


def test_an_unchanged_head_and_key_defers_before_trial_merge():
    led = _memo_ledger()
    staged(Stage(cls.TIER0, ci=True, tier0_works=True, valid=False), ledger=led, head_sha=SHA_A)
    again = Stage(cls.TIER0, ci=True, tier0_works=True, valid=False)
    res = staged(again, ledger=led, head_sha=SHA_A)
    assert res.outcome == "deferred" and res.reason.startswith("memoised:"), res
    assert "trial_merge" not in again.reads and "contents-api" in again.reads, again.reads
    assert "run-all-tests.sh" in res.reason, "the memoised line still says why tier 0 was rejected"
    assert len(led.resolutions) == 1, "a memo hit appends nothing"


def test_a_changed_head_or_key_runs_tier0_again():
    led = _memo_ledger()
    staged(Stage(cls.TIER0, ci=True, tier0_works=True, valid=False), ledger=led, head_sha=SHA_A)
    moved = Stage(cls.TIER0, ci=True, tier0_works=True, valid=False)
    staged(moved, ledger=led, head_sha=SHA_B)
    assert "trial_merge" in moved.reads, "a new head commit is a new attempt"
    base_moved = Stage(cls.TIER0, ci=True, tier0_works=True, valid=False, blobs={"a.txt": "b2"})
    staged(base_moved, ledger=led, head_sha=SHA_A)
    assert "trial_merge" in base_moved.reads, "main changed a conflicted file: tier 0 runs again"
    keys = [(r["head_sha"], r["memo_key"]) for r in led.resolutions]
    assert len(keys) == 3 and len(set(keys)) == 3, keys


def test_memoised_deferrals_never_count_as_attempts():
    led = _memo_ledger()
    for _ in range(5):
        staged(Stage(cls.TIER0, ci=True, tier0_works=True, valid=False, blobs={"a.txt": f"b{_}"}), ledger=led,
               head_sha=SHA_A)
    assert len(led.resolutions) == 5 and led.attempts("bamr87/demo", 1) == 0, led.resolutions


def test_a_local_session_neither_reads_nor_writes_the_memo():
    led = _memo_ledger()
    staged(Stage(cls.TIER0, ci=True, tier0_works=True, valid=False), ledger=led, head_sha=SHA_A)
    local = Stage(cls.TIER0, ci=False, tier0_works=True, valid=False)
    staged(local, ledger=led, head_sha=SHA_A)
    assert "trial_merge" in local.reads and "contents-api" not in local.reads, local.reads
    assert len([r for r in led.resolutions if r.get("outcome") == "deferred"]) == 1, led.resolutions


def test_a_row_without_memo_fields_is_written_as_before():
    led = _memo_ledger()
    led.append(Resolution(repo="o/r", pr=1, tier="tier0", outcome="resolved"))
    assert not {"head_sha", "memo_key", "memo_paths"} & set(led.resolutions[0]), led.resolutions[0]


def test_the_memo_key_moves_only_with_the_conflicted_files():
    assert cf.memo_key({"a": "1", "b": "2"}) == cf.memo_key({"b": "2", "a": "1"})
    assert cf.memo_key({"a": "1"}) != cf.memo_key({"a": "2"}) != cf.memo_key({"a": cf.MISSING_BLOB})


def test_open_prs_reads_the_head_commit():
    saved = cf.gh_json
    cf.gh_json = lambda args: [{"number": 7, "headRefOid": SHA_A, "headRefName": "x"}]
    try:
        got = cf.open_prs("o/r")
    finally:
        cf.gh_json = saved
    assert got[0].head_sha == SHA_A, got


def test_the_contents_lookup_is_a_read_the_gh_guard_allows():
    from tools.jev.common import assert_no_admin
    assert_no_admin(["api", "repos/o/r/contents/a%20b.txt?ref=main", "--jq", "if type == \"object\" then .sha else \"\" end"])


def test_a_conflict_past_every_tier_still_goes_to_a_person_on_any_host():
    for ci in (True, False):
        stage = Stage(cls.TIER3, ci=ci)
        assert staged(stage).outcome == "escalated" and stage.calls == ["escalate"], stage.calls


# --------------------------------------------------------------------------- #
# an expedite sprint's ceiling and switch (tools/jev/sprints.py, #689)
# --------------------------------------------------------------------------- #
def _sprint_world(usd: float, spent: float, *, scheduled_off: bool = False, pipeline: Path | None = None):
    """STAGED with one active sprint on bamr87/demo, a JEV ledger that has spent
    `spent` on it today, and every other ledger pointed at a path that does not
    exist (nothing is created, so nothing is left behind), or the issue
    pipeline's snapshot at `pipeline`."""
    import dataclasses
    import datetime as dt

    from tools.jev import sprints as sp
    now = dt.datetime.now(dt.UTC)
    sprints = sp.load_sprints({"budget": {"sprints": {"pilot": {
        "item": "issue:bamr87/demo#1", "usd": usd, "hours": 4,
        "declared": sp.iso(now - dt.timedelta(hours=1))}}}})
    led = Ledger(path=Path("/nonexistent"))
    if spent:
        led.append(Resolution(repo="bamr87/demo", pr=7, tier="tier2", outcome="resolved",
                              date=now.date().isoformat(), cost_usd=spent))
    nothing = Path("/nonexistent/jev-sprint-test")
    env = {"DASH_AI_LEDGER": str(nothing / "none.json"), "JEV_CI_USAGE": str(nothing / "none.yml"),
           "JEV_ISSUE_PIPELINE": str(pipeline or nothing / "issue_pipeline.yml")}
    if scheduled_off:
        env[sp.SWITCH] = "false"
    return dataclasses.replace(STAGED, sprints=sprints), led, env


def _staged_in(cfg, led, env, stage: Stage, **kw):
    saved = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        with stage:
            return cf.resolve(cfg, pr(author="bamr87", head_repo="bamr87/demo", repo="bamr87/demo"), ledger=led, **kw)
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def test_a_sprint_at_its_cap_skips_the_model_tiers_and_hands_the_conflict_to_a_person():
    cfg, led, env = _sprint_world(usd=5.0, spent=4.9)
    stage = Stage(cls.TIER1, ci=False)
    res = _staged_in(cfg, led, env, stage)
    assert res.outcome == "escalated" and stage.calls == ["escalate"], (res, stage.calls)
    assert "sprint pilot ceiling" in res.reason and "$4.90" in res.reason, res.reason
    assert [r["outcome"] for r in led.resolutions] == ["resolved", "escalated"], "the stop is recorded in the ledger"
    # inside the ceiling the same conflict climbs as before
    cfg, led, env = _sprint_world(usd=5.0, spent=1.0)
    stage = Stage(cls.TIER1, ci=False)
    assert _staged_in(cfg, led, env, stage).outcome == "resolved" and stage.calls == ["model:tier1", "push", "gate:tier1"]


def test_tier0_still_runs_for_a_sprint_at_its_cap():
    cfg, led, env = _sprint_world(usd=5.0, spent=5.0)
    stage = Stage(cls.TIER0, ci=False, tier0_works=True)
    assert _staged_in(cfg, led, env, stage).outcome == "resolved" and stage.calls == ["push"], stage.calls


def test_the_issue_pipelines_reservations_count_against_a_sprint_pr():
    import datetime as dt

    import yaml

    from tools.jev import sprints as sp
    with tempfile.TemporaryDirectory() as d:
        snapshot = Path(d) / "issue_pipeline.yml"
        cfg, led, env = _sprint_world(usd=5.0, spent=0.0, pipeline=snapshot)
        [s] = cfg.sprints
        row = sp.reservation(s, run="77.1", at=dt.datetime.now(dt.UTC), tiers={"intake": 4.9})
        snapshot.write_text(yaml.safe_dump({"sprint": {"reservations": [row]}}))
        stage = Stage(cls.TIER1, ci=False)
        res = _staged_in(cfg, led, env, stage)
    assert res.outcome == "escalated" and stage.calls == ["escalate"], (res, stage.calls)
    assert "$4.90 (4.90 estimated) of $5.00" in res.reason, res.reason


def test_the_sprint_switch_stops_jev_on_the_sprints_prs_tier0_included():
    cfg, led, env = _sprint_world(usd=50.0, spent=0.0, scheduled_off=True)
    stage = Stage(cls.TIER0, ci=True, tier0_works=True)
    res = _staged_in(cfg, led, env, stage, scheduled=True)
    assert res.outcome == "skipped" and "switched off" in res.reason and stage.calls == [], (res, stage.calls)
    assert led.resolutions == [], "a switched-off sprint leaves no row and no label"
    stage = Stage(cls.TIER0, ci=True, tier0_works=True)
    assert _staged_in(cfg, led, env, stage).outcome == "resolved", "a manual run bypasses the switch"


def test_the_tiers_a_host_may_run():
    cfg = JevConfig(auto_tiers=["tier0", "tier1"], ci_tiers=["tier0"])
    saved = os.environ.pop("GITHUB_ACTIONS", None)
    try:
        assert cfg.tiers_here() == ["tier0", "tier1"]
        os.environ["GITHUB_ACTIONS"] = "true"
        assert cfg.tiers_here() == ["tier0"]
    finally:
        os.environ.pop("GITHUB_ACTIONS", None)
        if saved is not None:
            os.environ["GITHUB_ACTIONS"] = saved


def test_a_sweep_survives_one_pull_request_failing():
    prs = [pr(number=1), pr(number=2)]
    saved_scan, saved_resolve = cf.scan, cf.resolve
    seen = []

    def resolve(cfg, one, **kw):
        if one.number == 1:
            raise JevError("unreachable")
        seen.append(one.number)
        return Resolution(repo=one.repo, pr=one.number, tier="tier0", outcome="resolved", cost_source="no-spend")

    cf.scan, cf.resolve = (lambda c, r: prs), resolve
    try:
        tally = cf.sweep(STAGED, None, ledger=Ledger(path=Path("/nonexistent")), say=lambda _l: None)
    finally:
        cf.scan, cf.resolve = saved_scan, saved_resolve
    assert seen == [2] and tally == {"error": 1, "resolved": 1}, tally


def test_a_local_ledger_stays_out_of_the_tracked_file():
    with tempfile.TemporaryDirectory() as d:
        os.environ["JEV_LEDGER"] = f"{d}/local.yml"
        try:
            assert Ledger.load().path == Path(f"{d}/local.yml")
        finally:
            del os.environ["JEV_LEDGER"]


def test_a_fork_branch_is_never_eligible_however_trusted_the_author():
    ok, why = cf.eligible(CFG, pr(head_repo="someone/r"))
    assert not ok and "fork" in why


def test_an_unlisted_author_is_never_eligible():
    ok, why = cf.eligible(CFG, pr(author="a-stranger"))
    assert not ok and "allowed_authors" in why


def test_a_hold_label_keeps_the_pull_request():
    for label in ("jev:needs-human", "agent:hold", "human-review"):
        ok, why = cf.eligible(CFG, pr(labels=[label]))
        assert not ok and label in why, label


def test_a_same_repo_branch_from_a_listed_author_is_eligible():
    ok, why = cf.eligible(CFG, pr(head_repo="o/r"))
    assert ok and why == "eligible"
    assert cf.eligible(CFG, pr(head_repo=""))[0], "an unknown head repo is the PR's own repo"


def test_a_pull_request_reference_must_be_owner_repo_number():
    assert cf.parse_ref("bamr87/bamr87#437") == ("bamr87/bamr87", 437)
    for bad in ("bamr87#437", "bamr87/bamr87", "437", "bamr87/bamr87/437"):
        try:
            cf.parse_ref(bad)
        except JevError:
            continue
        raise AssertionError(f"{bad!r} was accepted")


# --------------------------------------------------------------------------- #
# reading a real conflicted tree
# --------------------------------------------------------------------------- #
def test_gitattributes_decide_a_files_kind_before_any_built_in_glob():
    d = conflicted_repo("file.txt merge=jev-regen\n")
    assert cf._attribute_kinds(d, ["file.txt"]) == {"file.txt": cls.GENERATED}
    d2 = conflicted_repo("file.txt merge=union\n")
    assert cf._attribute_kinds(d2, ["file.txt"]) == {"file.txt": cls.UNION}
    d3 = conflicted_repo("file.txt linguist-generated=true\n")
    assert cf._attribute_kinds(d3, ["file.txt"]) == {"file.txt": cls.GENERATED}
    assert cf._attribute_kinds(conflicted_repo(), ["file.txt"]) == {}
    assert cf._attribute_kinds(d, []) == {}


def test_a_root_pattern_with_no_slash_reaches_every_depth():
    """Why the hub writes `/README.md`: git applies a slash-free pattern at every
    depth, and tier 0 resolves a generated file by keeping the branch's copy."""
    d = conflicted_repo("/file.txt merge=jev-regen\n")
    (d / "sub").mkdir()
    assert cf._attribute_kinds(d, ["file.txt", "sub/file.txt"]) == {"file.txt": cls.GENERATED}
    d2 = conflicted_repo("file.txt merge=jev-regen\n")
    assert cf._attribute_kinds(d2, ["sub/file.txt"]) == {"sub/file.txt": cls.GENERATED}, \
        "git's own rule; if this stops holding, the leading slashes in .gitattributes are no longer needed"


def test_the_hubs_generated_files_are_exactly_the_ones_it_names():
    """Every `merge=jev-regen` line in the hub's .gitattributes reaches the one
    file it names and nothing else. A bare `README.md` line once reached all 124
    README.md files, so tier 0 would have kept a pull request's copy of a
    hand-written README and dropped main's side; a hand-written README is source."""
    hub = Path(__file__).resolve().parents[1]
    named = set()
    for line in (hub / ".gitattributes").read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if fields and not fields[0].startswith("#") and "merge=jev-regen" in fields[1:]:
            assert "*" not in fields[0], f"{fields[0]}: a glob marks files nobody listed as generated"
            named.add(fields[0].lstrip("/"))
    tracked = git(["ls-files"], cwd=hub).out.split()
    attrs = git(["check-attr", "merge", "--", *tracked], cwd=hub).out.splitlines()
    marked = {line.rsplit(": ", 2)[0] for line in attrs if line.endswith(": merge: jev-regen")}
    assert marked == named & set(tracked), sorted(marked ^ named)[:10]
    kinds = cf._attribute_kinds(hub, ["README.md", ".vscode/README.md", "tools/README.md", "docs/README.md"])
    assert kinds == {"README.md": cls.GENERATED, "docs/README.md": cls.GENERATED}, kinds


def test_validation_catches_a_conflict_marker_left_behind():
    d = conflicted_repo()
    good, problems = cf.validate(d)
    assert not good and any("conflict markers remain" in p for p in problems)


def test_validation_passes_on_a_cleanly_resolved_tree():
    d = conflicted_repo()
    (d / "file.txt").write_text("ours and theirs\n")
    git(["add", "-A"], cwd=d)
    good, problems = cf.validate(d)
    assert good, problems


def test_validation_catches_an_unmerged_path_with_no_markers():
    # a binary conflict leaves no markers at all, so the marker sweep alone
    # would call the tree clean
    d = conflicted_repo()
    (d / "file.txt").write_text("resolved\n")
    good, problems = cf.validate(d)
    assert not good and any("unmerged paths remain" in p for p in problems)


def mid_merge_repo(base: dict, ours: dict, theirs: dict) -> Path:
    """A real repository mid-merge of main INTO feature, each side's files as given."""
    d = Path(tempfile.mkdtemp()) / "repo"
    d.mkdir(parents=True)
    git(["init", "-q", "-b", "main"], cwd=d)
    git(["config", "user.name", "t"], cwd=d)
    git(["config", "user.email", "t@example.com"], cwd=d)

    def write(files: dict) -> None:
        for rel, text in files.items():
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_text(text)
        git(["add", "-A"], cwd=d)

    write(base)
    git(["commit", "-qm", "base"], cwd=d)
    git(["checkout", "-qb", "feature"], cwd=d)
    write(ours)
    git(["commit", "-qm", "ours"], cwd=d)
    git(["checkout", "-q", "main"], cwd=d)
    write(theirs)
    git(["commit", "-qm", "theirs"], cwd=d)
    git(["checkout", "-q", "feature"], cwd=d)
    git(["merge", "--no-ff", "main", "-m", "merge"], cwd=d)
    return d


RST = "Title\n=======\n\nBody.\n"


def test_a_pre_existing_rst_underline_in_an_untouched_file_never_fails_validation():
    # zer0-CMS, 2026-11-07: a whole-tree sweep flagged docs/README.rst, whose
    # seven-'=' heading underline was on both parents and never touched
    d = mid_merge_repo({"file.txt": "base\n", "docs/README.rst": RST},
                       {"file.txt": "ours\n"}, {"file.txt": "theirs\n"})
    (d / "file.txt").write_text("ours and theirs\n")
    git(["add", "file.txt"], cwd=d)
    good, problems = cf.validate(d, ["file.txt"])
    assert good, problems


def test_a_marker_shaped_line_the_base_brought_in_is_content_not_a_leftover():
    # main adds an RST page (and a quoted conflict in an article) the branch never
    # had: the file is touched by the merge, but every marker-shaped line in it is
    # MERGE_HEAD's own content
    quoted = "To read a conflict:\n<<<<<<< HEAD\nmine\n=======\nyours\n>>>>>>> main\n"
    d = mid_merge_repo({"file.txt": "base\n"}, {"file.txt": "ours\n"},
                       {"file.txt": "theirs\n", "docs/new.rst": RST, "_posts/conflicts.md": quoted})
    (d / "file.txt").write_text("ours and theirs\n")
    git(["add", "file.txt"], cwd=d)
    good, problems = cf.validate(d, ["file.txt"])
    assert good, problems


def test_a_leftover_in_the_conflicted_file_still_fails_beside_rst_content():
    d = mid_merge_repo({"file.txt": "base\n", "docs/README.rst": RST},
                       {"file.txt": "ours\n"}, {"file.txt": "theirs\n"})
    git(["add", "file.txt"], cwd=d)   # staged WITH its markers: no unmerged path left to catch it
    good, problems = cf.validate(d, ["file.txt"])
    assert not good
    markers = [p for p in problems if "conflict markers remain" in p]
    assert markers and "file.txt" in markers[0] and "README.rst" not in markers[0], problems


def test_a_marker_written_into_a_file_outside_the_conflict_is_caught():
    # the scope is what the merge or the model touched, not only git's conflicted list
    d = mid_merge_repo({"file.txt": "base\n", "other.txt": "x\n"},
                       {"file.txt": "ours\n"}, {"file.txt": "theirs\n"})
    (d / "file.txt").write_text("ours and theirs\n")
    (d / "other.txt").write_text("x\n<<<<<<< HEAD\n")
    (d / "new.txt").write_text(">>>>>>> main\n")
    git(["add", "-A"], cwd=d)
    good, problems = cf.validate(d, ["file.txt"])
    markers = [p for p in problems if "conflict markers remain" in p]
    assert not good and markers and "other.txt" in markers[0] and "new.txt" in markers[0], problems


def test_a_whitespace_error_in_the_resolution_still_fails_validation():
    # --check keeps every problem but the marker one, which the scoped sweep owns
    d = mid_merge_repo({"file.txt": "base\n"}, {"file.txt": "ours\n"}, {"file.txt": "theirs\n"})
    (d / "file.txt").write_text("ours and theirs   \n")
    git(["add", "file.txt"], cwd=d)
    good, problems = cf.validate(d, ["file.txt"])
    assert not good and any("whitespace errors" in p for p in problems), problems
    assert not any("conflict markers remain" in p for p in problems), problems


def test_tier0_takes_ours_and_stages_it():
    d = conflicted_repo("file.txt merge=jev-regen\n")
    ws = cf.Workspace(path=d, pr=pr(), merge_failed=True,
                      conflicted=[cls.ConflictFile("file.txt", 1, 2, cls.GENERATED)])
    done, detail = cf.resolve_tier0(ws)
    assert done and "ours + regenerate" in detail
    assert (d / "file.txt").read_text() == "ours\n"
    good, problems = cf.validate(d)
    assert good, problems


def test_a_declared_union_file_never_reaches_jev_because_git_merges_it():
    # the point of `merge=union` in .gitattributes: git resolves it itself, so
    # the file is not in the conflicted list at all
    d = conflicted_repo("file.txt merge=union\n")
    unmerged = git(["diff", "--name-only", "--diff-filter=U"], cwd=d)
    assert unmerged.out.strip() == "", unmerged.out
    assert set((d / "file.txt").read_text().split()) == {"ours", "theirs"}


def test_a_union_merged_index_lists_each_record_once():
    # union keeps both sides, so a status edit beside a new row can repeat the edited row: the
    # result is a table a reader (and jev ratify) can misread, and nothing else would say so.
    for rel in ("docs/adr/README.md", "docs/amendments/README.md"):
        text = (Path(__file__).resolve().parent.parent / rel).read_text(encoding="utf-8")
        ids = re.findall(r"^\| \[?(\d{4})\b", text, re.M)
        assert ids and len(ids) == len(set(ids)), f"{rel}: repeated {sorted({i for i in ids if ids.count(i) > 1})}"


def test_tier0_keeps_both_sides_of_a_union_file_rather_than_dropping_ours():
    # the same file WITHOUT the attribute: a real conflict, classified union by
    # `jev.union_paths`. Taking --theirs would silently delete this branch's rows.
    d = conflicted_repo()
    ws = cf.Workspace(path=d, pr=pr(), merge_failed=True,
                      conflicted=[cls.ConflictFile("file.txt", 1, 2, cls.UNION)])
    done, detail = cf.resolve_tier0(ws)
    assert done and "union (both sides)" in detail, detail
    assert set((d / "file.txt").read_text().split()) == {"ours", "theirs"}
    good, problems = cf.validate(d)
    assert good, problems


ROADMAP = "_data/roadmap.yml"


def entry(fid: str, title: str) -> str:
    return f"\n- id: {fid}\n  title: \"{title}\"\n  status: proposed\n"


def roadmap_conflict(base: str, ours: str, theirs: str, extra: dict | None = None) -> Path:
    """A real repository mid-merge of main INTO a feature branch, with the
    roadmap conflicted: `ours` is the branch's file, `theirs` main's."""
    d = Path(tempfile.mkdtemp()) / "repo"
    (d / "_data").mkdir(parents=True)
    git(["init", "-q", "-b", "main"], cwd=d)
    git(["config", "user.name", "t"], cwd=d)
    git(["config", "user.email", "t@example.com"], cwd=d)
    for rel, text in (extra or {}).items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(text)
    (d / ROADMAP).write_text(base)
    git(["add", "-A"], cwd=d)
    git(["commit", "-qm", "base"], cwd=d)
    git(["checkout", "-qb", "feature"], cwd=d)
    (d / ROADMAP).write_text(ours)
    git(["commit", "-qam", "ours"], cwd=d)
    git(["checkout", "-q", "main"], cwd=d)
    (d / ROADMAP).write_text(theirs)
    git(["commit", "-qam", "theirs"], cwd=d)
    git(["checkout", "-q", "feature"], cwd=d)
    git(["merge", "--no-ff", "main", "-m", "merge"], cwd=d)
    assert git(["diff", "--name-only", "--diff-filter=U"], cwd=d).out.strip() == ROADMAP
    return d


BASE = entry("FF-0001", "one")


def test_an_append_path_is_its_own_kind_and_the_dangerous_kinds_still_win():
    assert cls.kind_of(ROADMAP, append=[ROADMAP]) == cls.APPEND
    assert cls.kind_of(ROADMAP) == cls.SOURCE
    assert cls.kind_of(".github/workflows/x.yml", append=[".github/workflows/*"]) == cls.WORKFLOW
    assert cls.APPEND in cls.DETERMINISTIC_KINDS


def test_two_branches_appending_to_the_roadmap_resolve_main_first_then_the_branch():
    # the conflict #555 and #563 (and #553) kept having: each appends one entry at the end
    d = roadmap_conflict(BASE, BASE + entry("FF-0003", "branch"), BASE + entry("FF-0002", "main"))
    assert cf.append_kind(d, ROADMAP) == cls.APPEND
    ws = cf.Workspace(path=d, pr=pr(), merge_failed=True,
                      conflicted=[cls.ConflictFile(ROADMAP, 1, 8, cls.APPEND)])
    done, detail = cf.resolve_tier0(ws)
    assert done and "append (main's entries, then this branch's)" in detail, detail
    import yaml
    data = yaml.safe_load((d / ROADMAP).read_text())
    assert [e["id"] for e in data] == ["FF-0001", "FF-0002", "FF-0003"], data
    good, problems = cf.validate(d)
    assert good, problems


def test_an_edit_to_an_existing_entry_is_not_an_append_and_escalates():
    # union would keep both titles under one key and YAML would silently keep the last
    edited = lambda title: entry("FF-0001", title)  # noqa: E731
    d = roadmap_conflict(BASE, edited("branch's title"), edited("main's title"))
    text, why = cf.append_resolution(d, ROADMAP)
    assert text is None and "changes or deletes" in why, why
    assert cf.append_kind(d, ROADMAP) == cls.SOURCE


def test_two_branches_claiming_one_id_escalate_to_a_person():
    # what #555 and #563 did with FF-0033: a numbering question, not a merge
    d = roadmap_conflict(BASE, BASE + entry("FF-0002", "branch"), BASE + entry("FF-0002", "main"))
    text, why = cf.append_resolution(d, ROADMAP)
    assert text is None and "both sides claim id FF-0002" in why, why
    assert cf.append_kind(d, ROADMAP) == cls.SOURCE


def test_an_append_that_breaks_the_yaml_escalates():
    d = roadmap_conflict(BASE, BASE + "\n- id: FF-0003\n  title: [unclosed\n",
                         BASE + entry("FF-0002", "main"))
    text, why = cf.append_resolution(d, ROADMAP)
    assert text is None and "not valid YAML" in why, why


def test_a_duplicate_key_in_the_result_is_refused_rather_than_silently_kept():
    import yaml
    try:
        yaml.load("- id: a\n  title: x\n  title: y\n", Loader=cf._UniqueKeyLoader)
    except yaml.YAMLError as exc:
        assert "duplicate key" in str(exc)
    else:
        raise AssertionError("a duplicate key was accepted")


def test_tier0_never_numbers_on_a_pull_request_branch():
    # ids are assigned on main (amendment 0002); `number apply` on the branch
    # would consume its fragments and pick numbers another branch may pick too
    d = conflicted_repo("file.txt merge=jev-regen\n")
    (d / "tools" / "jev").mkdir(parents=True)
    (d / "tools" / "jev" / "number.py").write_text("# stand-in\n")
    calls: list[list[str]] = []
    real = cf.run
    cf.run = lambda argv, **kw: calls.append(list(argv))  # noqa: E731
    try:
        ws = cf.Workspace(path=d, pr=pr(), merge_failed=True,
                          conflicted=[cls.ConflictFile("file.txt", 1, 2, cls.GENERATED)])
        done, detail = cf.resolve_tier0(ws)
    finally:
        cf.run = real
    assert done, detail
    assert not any("number" in a and "apply" in a for a in calls), calls


def test_a_compiled_catalog_takes_mains_copy_only_where_the_repo_compiles_it():
    # features.yml compiled from features.d is never edited by a pull request
    # (constitution § 5): keeping the branch's copy would drop what main compiled
    for compiled in (True, False):
        d = Path(tempfile.mkdtemp()) / "repo"
        (d / "features").mkdir(parents=True)
        git(["init", "-q", "-b", "main"], cwd=d)
        git(["config", "user.name", "t"], cwd=d)
        git(["config", "user.email", "t@example.com"], cwd=d)
        if compiled:
            (d / "features" / "features.d").mkdir()
            (d / "features" / "features.d" / "README.md").write_text("fragments\n")
        (d / "features" / "features.yml").write_text("base\n")
        git(["add", "-A"], cwd=d)
        git(["commit", "-qm", "base"], cwd=d)
        git(["checkout", "-qb", "feature"], cwd=d)
        (d / "features" / "features.yml").write_text("branch\n")
        git(["commit", "-qam", "ours"], cwd=d)
        git(["checkout", "-q", "main"], cwd=d)
        (d / "features" / "features.yml").write_text("main compiled HUB-064\n")
        git(["commit", "-qam", "theirs"], cwd=d)
        git(["checkout", "-q", "feature"], cwd=d)
        git(["merge", "--no-ff", "main", "-m", "merge"], cwd=d)
        ws = cf.Workspace(path=d, pr=pr(), merge_failed=True,
                          conflicted=[cls.ConflictFile("features/features.yml", 1, 2, cls.GENERATED)])
        done, detail = cf.resolve_tier0(ws)
        assert done, detail
        got = (d / "features" / "features.yml").read_text()
        assert got == ("main compiled HUB-064\n" if compiled else "branch\n"), (compiled, got, detail)


def test_an_id_collision_is_recognised_on_the_compiled_files_and_the_fragments():
    assert cf.id_collision([cls.ConflictFile("features/features.d/x.yml", 1, 2, cls.FRAGMENT)])
    assert cf.id_collision([cls.ConflictFile("features/features.yml", 1, 2, cls.GENERATED)])
    assert cf.id_collision([cls.ConflictFile("CHANGELOG.md", 1, 2, cls.GENERATED)])
    assert not cf.id_collision([cls.ConflictFile("tools/a.py", 1, 2, cls.SOURCE)])


# --------------------------------------------------------------------------- #
# spend
# --------------------------------------------------------------------------- #
def test_every_model_call_carries_its_dollar_cap_and_a_turn_cap():
    argv = cf.claude_argv("claude-haiku-4-5-20251001", "resolve it", 0.25, 8)
    assert argv[0] == "claude" and "-p" in argv
    assert argv[argv.index("--max-budget-usd") + 1] == "0.25"
    assert argv[argv.index("--max-turns") + 1] == "8"
    assert argv[argv.index("--model") + 1] == "claude-haiku-4-5-20251001"
    assert "json" in argv, "the cost is read from the CLI's JSON output"


def test_a_model_attempt_may_edit_and_stage_but_never_commit_push_or_reach_out():
    # 2026-11-07: with no allowlist the operator's own rules applied, Edit was
    # denied, and five attempts ended "success" with every marker in place
    argv = cf.claude_argv("m", "resolve it", 0.25, 8)
    allowed = argv[argv.index("--allowedTools") + 1].split(",")
    for tool in ("Read", "Edit", "Write", "Glob", "Grep", "Bash(git add:*)", "Bash(git show:*)"):
        assert tool in allowed, tool
    for grant in allowed:
        assert not grant.startswith(("Bash(git commit", "Bash(git push", "Bash(git merge", "Bash(git checkout",
                                     "Bash(gh", "Bash(curl", "WebFetch", "WebSearch")), grant
        if grant.startswith("Bash("):
            assert grant.startswith("Bash(git "), f"{grant}: the only shell a resolver gets is local git"
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    assert argv[argv.index("--permission-prompts") + 1] == "none"
    assert argv[argv.index("--disallowedTools") + 1] == ",".join(headless.DENY_TOOLS)
    assert argv[argv.index("--tools") + 1] == "Read,Edit,Write,Glob,Grep,Bash"
    assert "--strict-mcp-config" in argv and argv[argv.index("--mcp-config") + 1] == headless.EMPTY_MCP


def test_nothing_in_the_pull_requests_clone_runs_or_configures_the_attempt():
    """`-p` skips the trust dialog, so a hook on the PR's branch (its .claude/settings.json) ran on the
    operator's machine (2026-11-30: a clone's SessionEnd hook tried `ruby`). Only the user's settings
    load, and no hook runs at all."""
    import json
    argv = cf.claude_argv("m", "resolve it", 0.25, 8)
    assert argv[argv.index("--setting-sources") + 1] == "user", "project and local settings come from the clone"
    assert json.loads(argv[argv.index("--settings") + 1]) == {"disableAllHooks": True}
    assert argv.index("--settings") < argv.index("--model")


def test_the_prompt_is_never_swallowed_by_a_variadic_option():
    argv = cf.claude_argv("m", "resolve it", 0.25, 8)
    assert argv[-1] == "resolve it" and argv[-3] == "--max-budget-usd", argv[-4:]
    for opt in ("--tools", "--allowedTools", "--disallowedTools", "--mcp-config"):
        i = argv.index(opt)
        assert i < argv.index("--model"), f"{opt} must come before the single-value options"
        assert argv[i + 2].startswith("--"), f"{opt} must carry ONE comma-joined value"


def _model_cfg() -> JevConfig:
    return JevConfig(tiers={"tier1": TierPolicy(name="tier1", model="m", max_usd=0.25, max_turns=8)})


def _triaged():
    ws = cf.Workspace(path=Path("."), pr=pr(), conflicted=[])
    return ws, cls.classify([cls.ConflictFile("a.py", 1, 2, cls.SOURCE)])


def test_a_permission_denial_is_named_in_the_detail_not_read_as_a_clean_success():
    ws, triage = _triaged()
    payload = ('{"total_cost_usd": 0.12, "subtype": "success", "permission_denials": ['
               '{"tool_name": "Edit", "tool_use_id": "a"}, {"tool_name": "Edit", "tool_use_id": "b"}, '
               '{"tool_name": "Bash", "tool_use_id": "c"}]}')

    def fake(argv, cwd=None, env=None, timeout=900, stdin=None):
        return Run(0, "2.1.308 (Claude Code)\n", "") if argv[1:] == ["--version"] else Run(0, payload, "")

    ok, usd, _model, detail = cf.resolve_with_model(_model_cfg(), ws, triage, "tier1", runner=fake)
    assert ok and usd == 0.12
    assert detail == "success; 3 permission denial(s) (Bash, Edit)", detail


def test_an_old_or_missing_cli_is_refused_before_any_spend():
    ws, triage = _triaged()
    calls: list[list[str]] = []

    def old(argv, cwd=None, env=None, timeout=900, stdin=None):
        calls.append(argv)
        return Run(0, "2.1.200 (Claude Code)\n", "")

    ok, usd, model, detail = cf.resolve_with_model(_model_cfg(), ws, triage, "tier1", runner=old)
    assert not ok and usd == 0.0 and model == "m" and "2.1.200" in detail and "2.1.259" in detail, detail
    assert calls == [["claude", "--version"]], "the model must not run on a CLI that rejects its flags"

    def missing(argv, cwd=None, env=None, timeout=900, stdin=None):
        calls.append(argv)
        return Run(127, "", "No such file or directory: 'claude'")

    calls.clear()
    ok, usd, _model, detail = cf.resolve_with_model(_model_cfg(), ws, triage, "tier1", runner=missing)
    assert not ok and usd == 0.0 and "not installed" in detail and len(calls) == 1


def test_an_unreadable_cli_payload_is_charged_at_the_tier_cap_not_at_zero():
    cfg = JevConfig(tiers={"tier1": __import__("tools.jev.common", fromlist=["TierPolicy"])
                           .TierPolicy(name="tier1", model="m", max_usd=0.25, max_turns=8)})
    ws = cf.Workspace(path=Path("."), pr=pr(), conflicted=[])
    triage = cls.classify([cls.ConflictFile("a.py", 1, 2, cls.SOURCE)])

    def fake(argv, cwd=None, env=None, timeout=900, stdin=None):
        if argv[1:] == ["--version"]:
            return Run(0, "2.1.308 (Claude Code)\n", "")
        return __import__("tools.jev.common", fromlist=["Run"]).Run(0, "not json at all", "")

    ok, usd, model, detail = cf.resolve_with_model(cfg, ws, triage, "tier1", runner=fake)
    assert ok and usd == 0.25 and model == "m" and "tier cap" in detail


def test_a_reported_cost_is_taken_verbatim():
    cfg = JevConfig(tiers={"tier1": __import__("tools.jev.common", fromlist=["TierPolicy"])
                           .TierPolicy(name="tier1", model="m", max_usd=0.25, max_turns=8)})
    ws = cf.Workspace(path=Path("."), pr=pr(), conflicted=[])
    triage = cls.classify([cls.ConflictFile("a.py", 1, 2, cls.SOURCE)])

    def fake(argv, cwd=None, env=None, timeout=900, stdin=None):
        if argv[1:] == ["--version"]:
            return Run(0, "2.1.308 (Claude Code)\n", "")
        return __import__("tools.jev.common", fromlist=["Run"]).Run(
            0, '{"total_cost_usd": 0.0731, "subtype": "success"}', "")

    ok, usd, _model, detail = cf.resolve_with_model(cfg, ws, triage, "tier1", runner=fake)
    assert ok and usd == 0.0731 and detail == "success"


def test_a_tier_with_no_model_configured_does_not_pretend_to_run():
    ws = cf.Workspace(path=Path("."), pr=pr(), conflicted=[])
    triage = cls.classify([cls.ConflictFile("a.py", 1, 2, cls.SOURCE)])
    ok, usd, model, detail = cf.resolve_with_model(JevConfig(), ws, triage, "tier1")
    assert not ok and usd == 0.0 and not model and "no model configured" in detail


def test_the_resolution_prompt_forbids_committing_pushing_and_merging():
    ws = cf.Workspace(path=Path("/tmp/x"), pr=pr(title="A title"),
                      conflicted=[cls.ConflictFile("a.py", 1, 2, cls.SOURCE)])
    text = cf._prompt(ws, cls.classify(ws.conflicted))
    for rule in ("do not push", "do not merge the pull request",
                 "Never delete another branch's work", "regenerate it with its generator",
                 "Leave no conflict marker"):
        assert rule in text, rule


# --------------------------------------------------------------------------- #
# differential validation: a check the base branch already fails here
# --------------------------------------------------------------------------- #
#: Stands in for a repository gate at a path the engine looks for (`VALIDATORS`):
#: fails with one `[FAIL] <name>` line per line of fails.txt, as run-all-tests.sh does.
GATE = """import pathlib, sys
p = pathlib.Path("fails.txt")
names = [l.strip() for l in p.read_text().splitlines() if l.strip()] if p.exists() else []
for n in names:
    print(f"[FAIL] {n}")
print("[FAIL] One or more checks failed." if names else "OK")
sys.exit(1 if names else 0)
"""


def gated_repo(base_fails: str = "", head_fails: str | None = None, gate: str = GATE) -> Path:
    """`main` (the base) and `feature` (checked out), both carrying the stand-in gate."""
    cf._BASELINES.clear()
    d = Path(tempfile.mkdtemp()) / "repo"
    (d / "tools").mkdir(parents=True)
    git(["init", "-q", "-b", "main"], cwd=d)
    git(["config", "user.name", "t"], cwd=d)
    git(["config", "user.email", "t@example.com"], cwd=d)
    (d / "tools" / "schema_lint.py").write_text(gate)
    if base_fails:
        (d / "fails.txt").write_text(base_fails)
    git(["add", "-A"], cwd=d)
    git(["commit", "-qm", "base"], cwd=d)
    git(["checkout", "-qb", "feature"], cwd=d)
    (d / "work.txt").write_text("the change\n")
    if head_fails is not None:
        (d / "fails.txt").write_text(head_fails)
    git(["add", "-A"], cwd=d)
    git(["commit", "-qm", "head"], cwd=d)
    return d


def test_a_check_the_base_already_fails_is_not_held_against_the_resolution():
    """The hub's own case: run-all-tests.sh fails on a clean main on the maintainer's Mac, so every
    resolution of a hub pull request was discarded and a second tier was paid to fail the same way."""
    d = gated_repo(base_fails="tools shellcheck\nfleet smoke\n")
    good, problems = cf.validate(d)                                   # judged alone, as it used to be
    assert not good and problems == ["tools/schema_lint.py failed: fleet smoke; tools shellcheck"], problems
    base = cf.Baseline(d, "main")
    good, problems = cf.validate(d, [], base)
    assert good and problems == [], problems
    assert base.waived == ["tools/schema_lint.py fails on main too (fleet smoke, tools shellcheck)"], base.waived


def test_a_check_the_base_passes_still_fails_the_resolution():
    d = gated_repo(head_fails="the thing this merge broke\n")
    base = cf.Baseline(d, "main")
    good, problems = cf.validate(d, [], base)
    assert not good and problems == ["tools/schema_lint.py failed: the thing this merge broke"], problems
    assert base.waived == []


def test_a_new_failure_inside_a_check_the_base_fails_is_named_and_counted():
    # the base fails `old`; the merged tree fails `old` and `new`: only `new` is the resolution's, and it counts
    d = gated_repo(base_fails="old\n", head_fails="old\nnew\n")
    base = cf.Baseline(d, "main")
    good, problems = cf.validate(d, [], base)
    assert not good and problems == ["tools/schema_lint.py failed: new"], problems
    assert base.waived == []


def test_a_base_failure_that_names_nothing_excuses_only_by_parity():
    # a gate that just exits 1: nothing to compare, so the base failing too is the whole evidence
    silent = "import pathlib, sys\nprint('boom')\nsys.exit(1 if pathlib.Path('fails.txt').exists() else 0)\n"
    d = gated_repo(base_fails="x\n", gate=silent)
    base = cf.Baseline(d, "main")
    good, problems = cf.validate(d, [], base)
    assert good and base.waived == ["tools/schema_lint.py fails on main too"], (problems, base.waived)
    d = gated_repo(head_fails="x\n", gate=silent)                     # the base passes: the failure is the merge's
    good, problems = cf.validate(d, [], cf.Baseline(d, "main"))
    assert not good and problems == ["tools/schema_lint.py failed: boom"], problems


def test_the_base_is_checked_once_per_commit_and_its_worktree_is_removed():
    d = gated_repo(base_fails="a\n")
    seen = []
    real = cf.run

    def counting(argv, cwd=None, **kw):
        seen.append(Path(cwd).name if cwd else "")
        return real(argv, cwd=cwd, **kw)

    cf.run = counting
    try:
        for _ in range(3):
            good, _problems = cf.validate(d, [], cf.Baseline(d, "main", repo="o/r"))
            assert good
    finally:
        cf.run = real
    assert seen.count("tree") == 1, seen                               # the base ran once; the merged tree three times
    assert seen.count("repo") == 3, seen
    listed = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=d, capture_output=True, text=True).stdout
    trees = listed.count("worktree ")       # plain git: JEV's own wrapper refuses `worktree list`, by design
    assert trees == 1, "the baseline's worktree was left behind"
    assert git(["status", "--porcelain"], cwd=d).out.strip() == "", "the merged tree was touched"
    # a base that moved is a different baseline
    git(["checkout", "-q", "main"], cwd=d)
    (d / "fails.txt").write_text("")
    git(["commit", "-qam", "base fixed"], cwd=d)
    git(["checkout", "-q", "feature"], cwd=d)
    good, problems = cf.validate(d, [], cf.Baseline(d, "main", repo="o/r"))
    assert not good and problems == ["tools/schema_lint.py failed: a"], problems


def test_the_universal_checks_are_never_excused():
    d = gated_repo(base_fails="a\n")
    (d / "work.txt").write_text("<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> main\n")
    base = cf.Baseline(d, "main")
    good, problems = cf.validate(d, ["work.txt"], base)
    assert not good and any("conflict markers remain" in p for p in problems), problems
    assert base.waived == ["tools/schema_lint.py fails on main too (a)"]


def test_a_base_that_cannot_be_checked_out_excuses_nothing():
    d = gated_repo(base_fails="a\n")
    good, problems = cf.validate(d, [], cf.Baseline(d, "no-such-ref"))
    assert not good and problems == ["tools/schema_lint.py failed: a"], problems


def test_failure_lines_are_read_from_both_gates_formats():
    out = ("[PASS] dash-gen fixture tests\n\x1b[31m[FAIL]\x1b[0m tools shellcheck\n"
           "  \x1b[31m✗\x1b[0m docs/DASH.md dash CLI reference is stale\n[FAIL] One or more checks failed.\n")
    assert cf.failure_signature(out) == {"tools shellcheck", "docs/DASH.md dash CLI reference is stale"}
    assert cf.failure_signature("all good\nOK\n") == frozenset()


def test_a_runner_is_told_apart_from_a_local_session():
    old = os.environ.get("GITHUB_ACTIONS")
    try:
        os.environ["GITHUB_ACTIONS"] = "true"
        assert cf.on_runner()
        os.environ.pop("GITHUB_ACTIONS")
        assert not cf.on_runner()
    finally:
        if old is not None:
            os.environ["GITHUB_ACTIONS"] = old


def test_both_local_entry_points_read_the_one_local_ledger():
    """`tools/dash loop budget` prints the conflict engine's month too. It read the tracked CI ledger
    (no model spend, ever) while `tools/dash conflicts` wrote the local one, and showed $0.00 of $10
    against $2.71 actually spent."""
    dash = (Path(__file__).resolve().parent / "dash").read_text()
    local = 'JEV_LEDGER="${JEV_LEDGER:-${ROOT}/.fleet/runs/jev_resolutions.yml}"'
    for fn in ("cmd_loop", "cmd_conflicts"):
        body = dash.split(f"\n{fn}() {{", 1)[1].split("\n}\n", 1)[0]
        assert local in body, f"{fn} does not point JEV at the local ledger"


# --------------------------------------------------------------------------- #
# the local tier (constitution § 30.3) and its shadow
# --------------------------------------------------------------------------- #
from tools.jev.common import LocalPin, load_config  # noqa: E402

DIGEST = "sha256:" + "a" * 64
WEIGHTS = "sha256:" + "b" * 64


def _fleet_with_local(**over) -> dict:
    fleet = {
        "ai_models": {"allowed": {"anthropic": ["claude-haiku-5-5"], "local": ["tiny"]},
                      "local": {"tiny": {"tag": "tiny:latest", "digest": DIGEST, "weights": WEIGHTS,
                                         "endpoint": "http://127.0.0.1:11434", "context": 32768, "output": 8192}}},
        "jev": {"auto_tiers": ["tier0", "tier1"],
                "tiers": {"tier1": {"model": "claude-haiku-5-5", "max_files": 3, "max_lines": 40, "max_turns": 8},
                          "tier1_local": {"model": "tiny", "provider": "local", "max_files": 3, "max_lines": 40,
                                          "max_turns": 8}},
                "shadow_tiers": {"tier1_local": "tier1"}},
        "budget": {"jev": {"monthly_usd": 10, "tier1_usd": 0.25, "tier1_local_usd": 5}},
    }
    for path, value in over.items():
        node = fleet
        *head, last = path.split(".")
        for key in head:
            node = node[key]
        node[last] = value
    return fleet


def _refused(fleet: dict, needle: str) -> None:
    try:
        load_config(fleet)
    except JevError as exc:
        assert needle in str(exc), exc
        return
    raise AssertionError(f"load_config accepted a fleet it must refuse ({needle})")


def test_a_local_tier_loads_with_its_pin_and_its_shadow_target():
    cfg = load_config(_fleet_with_local())
    assert cfg.tier("tier1_local").provider == "local" and cfg.tier("tier1").provider == "anthropic"
    assert cfg.shadows_of("tier1") == ["tier1_local"] and cfg.shadows_of("tier2") == []
    pin = cfg.pin("tier1_local")
    assert pin is not None and pin.digest == DIGEST and pin.context == 32768
    assert cfg.pin("tier1") is None, "a hosted tier has no local pin"


def test_a_local_model_must_be_allowed_pinned_by_digest_and_served_on_loopback():
    _refused(_fleet_with_local(**{"ai_models.allowed.local": []}), "not listed in ai_models.allowed.local")
    _refused(_fleet_with_local(**{"ai_models.local.tiny.digest": "latest"}), "digest must be sha256")
    _refused(_fleet_with_local(**{"ai_models.local.tiny.weights": None}), "weights must be sha256")
    _refused(_fleet_with_local(**{"ai_models.local.tiny.endpoint": "http://192.168.4.152:11434"}), "loopback")
    _refused(_fleet_with_local(**{"jev.tiers.tier1_local.model": "other"}), "is not pinned")
    unpinned = _fleet_with_local()
    del unpinned["ai_models"]["local"]["tiny"]
    _refused(unpinned, "with no pin in ai_models.local")


def test_a_shadow_never_takes_a_turn_on_the_ladder():
    _refused(_fleet_with_local(**{"jev.auto_tiers": ["tier0", "tier1", "tier1_local"]}), "a shadow never takes a turn")
    _refused(_fleet_with_local(**{"jev.shadow_tiers": {"tier1_local": "tier9"}}), "names a tier")


def test_the_local_environment_carries_no_credential_and_the_pinned_limits():
    pin = LocalPin("tiny", "tiny:latest", DIGEST, WEIGHTS, "http://127.0.0.1:11434", 32768, 8192)
    parent = {name: "secret" for name in headless.SECRET_ENV}
    parent.update(PATH="/usr/bin", HOME="/home/x", ANTHROPIC_BASE_URL="https://elsewhere",
                  CLAUDE_CODE_USE_BEDROCK="1", OTEL_EXPORTER_OTLP_ENDPOINT="http://x")
    env = cf.local_env(pin, parent)
    assert env["PATH"] == "/usr/bin" and env["HOME"] == "/home/x"
    for name in headless.SECRET_ENV:
        assert env.get(name) in (None, "ollama"), f"{name} reached the local model's environment"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "ollama", "the placeholder Ollama ignores, never a real credential"
    assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:11434"
    assert "CLAUDE_CODE_USE_BEDROCK" not in env and "OTEL_EXPORTER_OTLP_ENDPOINT" not in env
    assert env["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] == "32768" and env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "8192"
    # The one OTEL_* variable a local tier carries is built here, never inherited: the labels that
    # tell this tier's sessions apart in Prometheus, Elasticsearch and Phoenix (docs/OBSERVABILITY.md).
    otel = {k for k in env if k.startswith("OTEL_")}
    assert otel == {cf.TELEMETRY_ENV}, otel
    labels = dict(p.split("=", 1) for p in env[cf.TELEMETRY_ENV].split(","))
    assert labels == {"fleet.source": "jev-conflicts", "fleet.call_site": "local", "fleet.tier": "tier1_local",
                      "fleet.cost_source": "local"}, labels
    parent["OTEL_RESOURCE_ATTRIBUTES"] = "team=ops,fleet.source=elsewhere"
    assert cf.local_env(pin, parent, tier="Tier 2 Local")[cf.TELEMETRY_ENV].split(",")[2] == "fleet.tier=tier-2-local", \
        "the parent's labels are dropped with the rest of OTEL_*, and a tier name is made label-safe"


def test_a_local_tier_runs_in_its_own_environment_and_records_no_spend():
    cfg = load_config(_fleet_with_local())
    ws, triage = _triaged()
    seen: list[dict] = []

    def fake(argv, cwd=None, env=None, timeout=900, stdin=None, **kw):
        seen.append({"argv": argv, "env": env, **kw})
        if argv[1:] == ["--version"]:
            return Run(0, "2.1.332 (Claude Code)\n", "")
        return Run(0, '{"total_cost_usd": 0.31, "subtype": "success"}', "")

    ok, usd, model, detail = cf.resolve_with_model(cfg, ws, triage, "tier1_local", runner=fake)
    assert ok and usd == 0.0 and model == "tiny" and detail == "success", (ok, usd, detail)
    assert all(call["inherit_env"] is False for call in seen), "a local run must not inherit the parent environment"
    assert all(call["env"]["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:11434" for call in seen)
    assert all("fleet.tier=tier1_local" in call["env"][cf.TELEMETRY_ENV] for call in seen), "the tier labels its sessions"
    run_argv = seen[-1]["argv"]
    assert run_argv[run_argv.index("--model") + 1] == "tiny"
    assert run_argv[run_argv.index("--max-budget-usd") + 1] == "5", "the runaway-turn stop from budget.jev"


def test_the_served_model_must_match_the_pin():
    pin = LocalPin("tiny", "tiny:latest", DIGEST, WEIGHTS, "http://127.0.0.1:11434", 32768, 8192)

    def serve(digest: str, weights: str, name: str = "tiny:latest"):
        def fetch(path, body):
            if path == "/api/tags":
                return {"models": [{"name": name, "digest": digest}]}
            return {"modelfile": f"FROM /models/blobs/{weights}\nPARAMETER num_ctx 32768\n"}
        return fetch

    assert cf.local_pin_problem(pin, serve("a" * 64, "sha256-" + "b" * 64)) is None
    assert "not the pinned" in cf.local_pin_problem(pin, serve("c" * 64, "sha256-" + "b" * 64))
    assert "weights" in cf.local_pin_problem(pin, serve("a" * 64, "sha256-" + "d" * 64))
    assert "is not served" in cf.local_pin_problem(pin, serve("a" * 64, "sha256-" + "b" * 64, name="other:latest"))

    def down(path, body):
        raise OSError("connection refused")
    assert "did not answer" in cf.local_pin_problem(pin, down)


def test_a_shadow_is_validated_recorded_at_no_cost_reset_and_never_an_attempt():
    cfg = load_config(_fleet_with_local())
    ws, triage = _triaged()
    led = Ledger(path=Path(tempfile.mkdtemp()) / "ledger.yml")
    resets: list[bool] = []
    saved = (cf.local_pin_problem, cf.resolve_with_model, cf.validate, cf._reset_trial_merge, cf.on_runner)
    try:
        cf.local_pin_problem = lambda pin, fetch=None: None
        cf.resolve_with_model = lambda c, w, t, tier, runner=None: (True, 0.0, "tiny", "success")
        cf.validate = lambda path, files=(), baseline=None: (False, ["conflict markers remain in: a.py"])
        cf._reset_trial_merge = lambda w, p, clean=False: resets.append(clean)
        cf.on_runner = lambda: False
        note = cf.shadow_attempt(cfg, ws, pr(), triage, "tier1_local", None, led)
    finally:
        (cf.local_pin_problem, cf.resolve_with_model, cf.validate, cf._reset_trial_merge, cf.on_runner) = saved
    assert note.startswith("tier1_local: shadow-fail"), note
    [row] = led.resolutions
    assert row["tier"] == "tier1_local" and row["outcome"] == "shadow-fail" and row["cost_source"] == "local"
    assert row["cost_usd"] == 0.0 and "shadow of tier1" in row["reason"] and "markers" in row["reason"]
    assert resets == [True], "the tree goes back to the trial merge, untracked files included"
    assert led.attempts("o/r", 1) == 0, "a shadow row must never use up the pull request's attempts"
    assert led.month_total() == 0.0, "a shadow row must never enter the monthly ceiling"


def test_a_model_runs_session_id_is_kept_for_the_phoenix_outcome_join():
    """The CLI's session_id is the session.id its spans carry in Phoenix; the workspace keeps it for the
    ledger row, and `dash observe evaluate` joins the row's outcome onto that session (ADR 0009)."""
    ws, triage = _triaged()

    def fake(argv, cwd=None, env=None, timeout=900, stdin=None):
        if argv[1:] == ["--version"]:
            return Run(0, "2.1.308 (Claude Code)\n", "")
        return Run(0, '{"total_cost_usd": 0.01, "subtype": "success", "session_id": "045f14b2-56a0"}', "")

    cf.resolve_with_model(_model_cfg(), ws, triage, "tier1", runner=fake)
    assert ws.session == "045f14b2-56a0"
    cf.resolve_with_model(_model_cfg(), ws, triage, "tier1", runner=lambda argv, **kw: (
        Run(0, "2.1.308 (Claude Code)\n", "") if argv[1:] == ["--version"] else Run(1, "not json", "boom")))
    assert ws.session == "", "an unreadable run has no session, never the previous one's"


def test_a_model_run_says_its_turns_and_tokens():
    """The CLI's own JSON says how many turns the run took and what it read and wrote; the workspace keeps
    them for the eval runner's run row (ADR 0027 L3). Input counts cached input too: it was still read."""
    ws, triage = _triaged()
    payload = {"total_cost_usd": 0.01, "subtype": "success", "num_turns": 7,
               "usage": {"input_tokens": 1200, "cache_read_input_tokens": 300, "cache_creation_input_tokens": 50,
                         "output_tokens": 410, "server_tool_use": {"web_search_requests": 0}}}

    def fake(argv, cwd=None, env=None, timeout=900, stdin=None):
        return Run(0, "2.1.308 (Claude Code)\n", "") if argv[1:] == ["--version"] else Run(0, json.dumps(payload), "")

    cf.resolve_with_model(_model_cfg(), ws, triage, "tier1", runner=fake)
    assert ws.usage == {"turns": 7, "input": 1550, "output": 410}, ws.usage
    cf.resolve_with_model(_model_cfg(), ws, triage, "tier1", runner=lambda argv, **kw: (
        Run(0, "2.1.308 (Claude Code)\n", "") if argv[1:] == ["--version"] else Run(1, "not json", "boom")))
    assert ws.usage == {}, "an unreadable run measured nothing, never the previous run's figures"
    assert cf.cli_usage({"num_turns": True, "usage": "n/a"}) == {"turns": 0, "input": 0, "output": 0}


def test_a_shadow_row_carries_its_own_session_and_leaves_the_tiers_alone():
    cfg = load_config(_fleet_with_local())
    ws, triage = _triaged()
    ws.session = "hosted-before"
    led = Ledger(path=Path(tempfile.mkdtemp()) / "ledger.yml")

    def shadow_run(c, w, t, tier, runner=None):
        w.session = "local-shadow"
        return True, 0.0, "tiny", "success"

    saved = (cf.local_pin_problem, cf.resolve_with_model, cf.validate, cf._reset_trial_merge, cf.on_runner)
    try:
        cf.local_pin_problem = lambda pin, fetch=None: None
        cf.resolve_with_model = shadow_run
        cf.validate = lambda path, files=(), baseline=None: (True, [])
        cf._reset_trial_merge = lambda w, p, clean=False: None
        cf.on_runner = lambda: False
        cf.shadow_attempt(cfg, ws, pr(), triage, "tier1_local", None, led)
    finally:
        (cf.local_pin_problem, cf.resolve_with_model, cf.validate, cf._reset_trial_merge, cf.on_runner) = saved
    [row] = led.resolutions
    assert row["session"] == "local-shadow" and row["outcome"] == "shadow-pass"
    assert ws.session == "hosted-before", "a later escalation must not inherit the shadow's session"


def test_a_shadow_that_cannot_run_writes_nothing():
    cfg = load_config(_fleet_with_local())
    ws, triage = _triaged()
    led = Ledger(path=Path(tempfile.mkdtemp()) / "ledger.yml")
    saved = (cf.local_pin_problem, cf.on_runner)
    try:
        cf.on_runner = lambda: False
        cf.local_pin_problem = lambda pin, fetch=None: "tiny:latest is not served at http://127.0.0.1:11434"
        assert "not run" in cf.shadow_attempt(cfg, ws, pr(), triage, "tier1_local", None, led)
        assert "would shadow tier1" in cf.shadow_attempt(cfg, ws, pr(), triage, "tier1_local", None, led,
                                                         dry_run=True)
        cf.on_runner = lambda: True
        assert "runner" in cf.shadow_attempt(cfg, ws, pr(), triage, "tier1_local", None, led)
    finally:
        (cf.local_pin_problem, cf.on_runner) = saved
    assert led.resolutions == [], "a shadow that attempted nothing must write no row"


def test_jev_stages_a_marker_free_resolution_and_never_one_with_markers():
    """The local model wrote correct resolutions and forgot `git add` (its eval set); the engine stages
    what no longer has a marker, and leaves a file that still has one for validate() to refuse."""
    repo = conflicted_repo()
    ws = cf.Workspace(path=repo, pr=pr(), conflicted=[cls.ConflictFile("file.txt", 1, 2, cls.SOURCE)],
                      merge_failed=True)
    still_conflicted = (repo / "file.txt").read_text()
    assert cf.stage_resolved(ws) == [], "a file with markers must not be staged"
    assert "file.txt" in git(["diff", "--name-only", "--diff-filter=U"], cwd=repo).out
    (repo / "file.txt").write_text("resolved: both sides\n")
    assert cf.stage_resolved(ws) == ["file.txt"]
    assert git(["diff", "--name-only", "--diff-filter=U"], cwd=repo).out.strip() == ""
    assert "<<<<<<<" in still_conflicted, "the fixture must really be conflicted"


def test_a_hosted_tier_that_forgets_git_add_is_staged_too():
    """Run side by side on the local eval set, hosted Haiku also wrote a correct resolution and skipped
    `git add` (2026-11-30): the engine stages it after any model tier, not only the local one."""
    repo = conflicted_repo()
    ws = cf.Workspace(path=repo, pr=pr(), conflicted=[cls.ConflictFile("file.txt", 1, 2, cls.SOURCE)],
                      merge_failed=True)

    def fake(argv, cwd=None, env=None, timeout=900, stdin=None):
        if argv[1:] == ["--version"]:
            return Run(0, "2.1.308 (Claude Code)\n", "")
        (repo / "file.txt").write_text("resolved: both sides\n")  # the edit, without the `git add`
        return Run(0, '{"total_cost_usd": 0.002, "subtype": "success"}', "")

    ok, usd, _model, detail = cf.resolve_with_model(_model_cfg(), ws, cls.classify(ws.conflicted), "tier1",
                                                    runner=fake)
    assert ok and usd == 0.002
    assert detail == "success; staged by JEV: file.txt", detail
    assert git(["diff", "--name-only", "--diff-filter=U"], cwd=repo).out.strip() == ""


def test_the_trial_merge_reset_issues_only_git_commands_the_guard_allows():
    """The reset after a shadow called `git clean`, which JEV's own guard refuses: every shadow on the
    fleet's real PRs raised JevError (2026-11-30). A stub of the reset hid it; here each call it makes
    goes through the real assert_safe_git."""
    from tools.jev.common import assert_safe_git
    calls: list[list[str]] = []

    def guarded(args, cwd=None, **kw):
        assert_safe_git(args)
        calls.append(args)
        return Run(0, "", "")

    saved = (cf.git, cf.git_bytes)
    try:
        cf.git = guarded
        cf.git_bytes = lambda args, cwd=None, **kw: (assert_safe_git(args), b"")[1]
        ws = cf.Workspace(path=Path(tempfile.mkdtemp()), pr=pr(), conflicted=[], merge_failed=True)
        cf._reset_trial_merge(ws, pr(), clean=True)
    finally:
        cf.git, cf.git_bytes = saved
    assert [c[0] for c in calls] == ["merge", "checkout", "merge"], calls


def test_remove_untracked_takes_what_git_lists_and_nothing_else():
    repo = conflicted_repo()
    (repo / ".gitignore").write_text("ignored.log\n")
    (repo / "ignored.log").write_text("kept: git ignores it\n")
    (repo / "made-by-a-shadow.txt").write_text("x\n")
    (repo / "sub").mkdir()
    (repo / "sub" / "also.txt").write_text("y\n")
    outside = Path(tempfile.mkdtemp()) / "outside.txt"
    outside.write_text("never touched\n")
    (repo / "link").symlink_to(outside)
    removed = sorted(cf.remove_untracked(repo))
    assert removed == [".gitignore", "link", "made-by-a-shadow.txt", "sub/also.txt"], removed
    assert (repo / "ignored.log").exists() and (repo / "file.txt").exists()
    assert outside.read_text() == "never touched\n", "a link is unlinked, never followed"


def test_a_models_resolution_is_labelled_by_whose_gate_the_repo_keeps():
    saved, calls = cf.gh, []
    cf.gh = lambda args, *a, **k: calls.append(args)
    try:
        for own, label in ((False, "second-read"), (True, "needs-amr")):
            calls.clear()
            cf.gate_for_review(SimpleNamespace(repo="o/r", number=1), "tier1", own)
            added = [c[c.index("--add-label") + 1] for c in calls if "--add-label" in c]
            assert added == [label], added
    finally:
        cf.gh = saved


def test_a_failed_run_says_why_even_when_its_subtype_reads_success():
    """Five shadow rows read "shadow of tier1: success" and nothing more: the CLI can end a failed run
    with `subtype: success`. The detail now carries the exit code and what the CLI said."""
    ws, triage = _triaged()

    def fake(argv, cwd=None, env=None, timeout=900, stdin=None):
        if argv[1:] == ["--version"]:
            return Run(0, "2.1.308 (Claude Code)\n", "")
        return Run(1, '{"subtype": "success", "is_error": true, "result": "API Error: 500 model runner stopped"}', "")

    ok, _usd, _model, detail = cf.resolve_with_model(_model_cfg(), ws, triage, "tier1", runner=fake)
    assert not ok
    assert detail == "success (exit 1): API Error: 500 model runner stopped", detail


def test_the_hub_fleet_pins_the_local_tier_it_shadows_with():
    cfg = load_config()
    for shadow in cfg.shadow_tiers:
        assert cfg.tier(shadow).provider == "local" and cfg.pin(shadow) is not None, shadow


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
