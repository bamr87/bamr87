#!/usr/bin/env bash
#
# seed.sh — the lint kit's half of tools/fanout.sh, which sources this file (never run by itself).
# It uses fanout.sh's HUB, LINT_VERSION, BOT_NAME and BOT_EMAIL, and runs in the target's clone.
#
set -euo pipefail

seed_lint() {  # cwd = target clone; $1 repo name, $2 default branch
  "${PYTHON:-python3}" "$HUB/templates/lint/lint_kit.py" apply .
  # The shared gate runs the lint job itself. A repo with a CI of its own needs a caller of
  # standard-lint.yml, which joins the kit once v2 carries that file (docs/WORKFLOW-VERSIONING.md).
  if ! grep -rqsE '^[[:space:]]*(-[[:space:]]+)?uses:.*/standard-(ci|lint)\.yml@' .github/workflows; then
    echo "$1: its CI is not the shared gate, so nothing runs these checks there yet: add a caller of standard-lint.yml"
  fi
}

# The one-time format (--format): the kit's fixers over every tracked file, as a
# commit of its own that `git blame` skips. The linters are left out: they are
# judged on changed files, never swept.
format_once() {
  command -v pre-commit >/dev/null 2>&1 || { echo "--format needs pre-commit on PATH"; return 1; }
  local hook
  for hook in trailing-whitespace end-of-file-fixer mixed-line-ending ruff-format prettier; do
    pre-commit run "$hook" --all-files --color never >/dev/null 2>&1 || true   # exits 1 when it fixed something
  done
  if git diff --quiet; then echo "format: nothing to change"; return 0; fi
  git add -u
  git -c user.name="$BOT_NAME" -c user.email="$BOT_EMAIL" commit -m "style: format the whole repo once (lint kit v${LINT_VERSION})" >/dev/null
  echo "format: $(git show --stat --format= HEAD | tail -1)"
  { [[ -s .git-blame-ignore-revs ]] || echo "# Formatting-only commits, skipped by git blame (GitHub reads this file by itself)."
    git rev-parse HEAD; } >> .git-blame-ignore-revs
  git add .git-blame-ignore-revs
  git -c user.name="$BOT_NAME" -c user.email="$BOT_EMAIL" commit -m "chore: keep the formatting commit out of git blame" >/dev/null
}
