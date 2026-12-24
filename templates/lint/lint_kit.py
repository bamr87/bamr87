#!/usr/bin/env python3
"""Put the fleet's lint kit in a repo, the same way in every repo.

`apply` writes .pre-commit-config.yaml and .prettierrc (always the hub's, never merged
with an old one), removes other Prettier and markdownlint settings, and makes AGENTS.md
agree with the standard. It adds ruff.toml where the repo has no ruff settings: a
pyproject.toml also holds a project's own facts, such as its Python version, so it is never
rewritten, and UPS-QA-02 reports one that differs. A VS Code extension's .vscodeignore gets
the kit's files, so they are not shipped in the package. Safe to run again: a repo that is
current is left as it is.

`check` says whether a repo's .pre-commit-config.yaml is the hub's copy.

Usage: python3 lint_kit.py apply REPO | check REPO
"""
from __future__ import annotations

import re
import subprocess
import sys
import textwrap
from pathlib import Path

KIT = Path(__file__).resolve().parent
HUB = KIT.parents[1]
CONFIG = ".pre-commit-config.yaml"
EXCLUDE = ".github/lint-exclude"
MARKER = "    # repo:\n"
STAMP = re.compile(r"^# kit: lint v(\d+\.\d+\.\d+)", re.M)

SQUASH = re.compile(r"(?P<sep>[.;]) [Tt]he PR title is the squash subject\.")
MERGE = "Pull requests land with a merge commit, so every commit on the branch follows this."
CHECKS = (
    "- **Checks:** `.pre-commit-config.yaml` is the one list of lint and format checks, the same in every fleet repo. "
    "Set it up once per clone with `pipx install pre-commit && pre-commit install`; the shared CI gate runs the same hooks "
    "on the files a pull request changes. Fix what a hook reports: never commit with `--no-verify`, and never edit the "
    "file to get past a rule.\n"
)


def version() -> str:
    return re.search(r"(?m)^version: (\S+)", (KIT / "VERSION").read_text(encoding="utf-8")).group(1)


def excludes(repo: Path) -> list[str]:
    """The repo's own patterns: one regular expression per line, matching the whole path."""
    path = repo / EXCLUDE
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    patterns = [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]
    for pattern in patterns:
        re.compile(pattern)
        if re.search(r"\s|#", pattern):
            raise ValueError(f"{EXCLUDE}: {pattern!r} has a blank or a #; the pattern is read in verbose mode")
        if re.fullmatch(r"[.*+^$()?]*", pattern):
            raise ValueError(f"{EXCLUDE}: {pattern!r} would exclude the whole repo")
    return patterns


def render(patterns: list[str]) -> str:
    text = (KIT / "pre-commit-config.yaml").read_text(encoding="utf-8").replace("__KIT_VERSION__", version())
    if text.count(MARKER) != 1:
        raise ValueError("the kit's exclude block lost its `# repo:` marker")
    # (?x) ignores the blanks and the comment, so the added alternatives read as part of the pattern.
    return text.replace(MARKER, MARKER + "".join(f"    |{p}\n" for p in patterns)) if patterns else text


def align(text: str) -> str:
    """AGENTS.md with the squash sentence corrected and § Conventions naming the checks."""
    text = SQUASH.sub(lambda m: f". {MERGE}", text)
    if "pre-commit" in text:
        return text
    section = re.search(r"(?mi)^##\s+Conventions\b.*\n", text)
    if not section:
        return text.rstrip("\n") + f"\n\n## Conventions\n\n{CHECKS}"
    following = re.search(r"(?m)^#{1,2} ", text[section.end():])
    end = section.end() + (following.start() if following else len(text) - section.end())
    body = text[section.end():end]
    commits = re.search(r"(?m)^- \*\*Commits:?\*\*.*\n", body)
    if commits:
        at = section.end() + commits.end()
        return text[:at] + CHECKS + text[at:]
    kept = body.rstrip("\n")
    last = kept.rsplit("\n", 1)[-1]
    gap = "\n" if re.match(r"\s*- ", last) else "\n\n"
    return text[:section.end()] + kept + gap + CHECKS + body[len(kept):].replace("\n", "", 1) + text[end:]


def tracked(repo: Path, *globs: str) -> list[str]:
    out = subprocess.run(["git", "-C", str(repo), "ls-files", "--", *globs], capture_output=True, text=True, check=True)
    return out.stdout.splitlines()


def apply(repo: Path) -> list[str]:
    done: list[str] = []

    def write(name: str, text: str) -> None:
        path = repo / name
        if not path.is_file() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8")
            done.append(name)

    patterns = excludes(repo)
    write(CONFIG, render(patterns))
    for other in sorted({*repo.glob(".prettierrc.*"), *repo.glob("prettier.config.*"), *repo.glob(".markdownlint.*"),
                         *repo.glob(".markdownlint-cli2.*")}):
        other.unlink()  # one style: each of these would change what a hook reports in this repo only
        done.append(f"{other.name} removed")
    write(".prettierrc", (HUB / ".prettierrc").read_text(encoding="utf-8"))
    pyproject = repo / "pyproject.toml"
    own_ruff = (repo / "ruff.toml").is_file() or (repo / ".ruff.toml").is_file() or (
        pyproject.is_file() and re.search(r"(?m)^\[tool\.ruff", pyproject.read_text(encoding="utf-8")))
    if not own_ruff:
        config = re.compile(textwrap.dedent(re.search(r"exclude: \|\n(.*?)\n\nrepos:", render(patterns), re.S).group(1)))
        if any(not config.search(f) for f in tracked(repo, "*.py")):
            write("ruff.toml", (KIT / "ruff.toml").read_text(encoding="utf-8").replace("__KIT_VERSION__", version()))
    ignore = repo / ".vscodeignore"
    if ignore.is_file():
        listed = ignore.read_text(encoding="utf-8")
        missing = [f for f in (CONFIG, "ruff.toml") if (repo / f).is_file() and f not in listed.splitlines()]
        if missing:
            write(ignore.name, listed.rstrip("\n") + "\n" + "\n".join(missing) + "\n")
    agents = repo / "AGENTS.md"
    if agents.is_file():
        write("AGENTS.md", align(agents.read_text(encoding="utf-8")))
    return done


def check(repo: Path) -> tuple[bool, str]:
    path = repo / CONFIG
    if not path.is_file():
        return False, f"no {CONFIG} (tools/fanout.sh --kit lint)"
    text = path.read_text(encoding="utf-8")
    stamp = STAMP.search(text)
    if not stamp:
        return False, f"{CONFIG} is the repo's own, not the fleet's (tools/fanout.sh --kit lint)"
    if stamp.group(1) != version():
        return True, f"lint kit v{stamp.group(1)}; the hub has v{version()}"
    try:
        same = text == render(excludes(repo))
    except (ValueError, re.error) as error:
        return False, str(error)
    return (True, "") if same else (False, f"{CONFIG} was edited by hand (paths go in {EXCLUDE}; rules change in the hub's kit)")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("apply", "check"):
        sys.exit(__doc__)
    target = Path(sys.argv[2])
    if sys.argv[1] == "apply":
        print("lint kit: " + (", ".join(apply(target)) or "already current"))
    else:
        ok, detail = check(target)
        print(detail or "the hub's copy")
        sys.exit(0 if ok else 1)
