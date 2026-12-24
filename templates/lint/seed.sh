#!/usr/bin/env bash
#
# seed.sh — the lint kit's half of tools/fanout.sh, which sources this file (never run by itself).
# It uses fanout.sh's HUB, LINT_VERSION, BOT_NAME, BOT_EMAIL, render_kit_template and
# seed_workflow_artifact, and runs in the target's clone.
#
set -euo pipefail

seed_lint() {  # cwd = target clone; $1 repo name, $2 default branch
  local name="$1" def="$2" kit="$HUB/templates/lint"
  seed_workflow_artifact ".pre-commit-config.yaml" .pre-commit-config.yaml \
    "$kit/pre-commit-config.yaml" "$name" "$def" "$LINT_VERSION"
  if ! compgen -G ".prettierrc*" >/dev/null && ! compgen -G "prettier.config.*" >/dev/null \
     && ! grep -qs '"prettier": *{' package.json; then
    cp "$HUB/.prettierrc" .prettierrc; echo ".prettierrc: seeded"
  fi
  if [[ -n "$(git ls-files '*.py' ':!tools/unwrap-prose.py' ':!tools/docs_index.py' ':!tools/schema_lint.py' | head -1)" \
        && ! -f ruff.toml && ! -f .ruff.toml ]] && ! grep -qs '^\[tool\.ruff' pyproject.toml; then
    render_kit_template "$kit/ruff.toml" "$name" "$def" "$LINT_VERSION" > ruff.toml; echo "ruff.toml: seeded"
  fi
  if [[ -f AGENTS.md ]]; then "${PYTHON:-python3}" "$kit/align_agents.py" AGENTS.md; fi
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
