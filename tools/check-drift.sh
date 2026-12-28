#!/usr/bin/env bash
# ============================================================================
# tools/check-drift.sh — hard drift gate for the dash
#
# Checks ((a,b,d,e,h,j,m,n,o,p,q,r,s,t,u,v,w,x) gate the exit status unless --report; (c,f,g,i,k,q) and (s)'s name check warn only):
#   (a) registry <-> .gitmodules parity (paths, branches, AND urls) + no
#       stray/unregistered project dirs. The url leg is offline, so it gates on
#       every PR; the live GitHub side (renames/deletions) is (g) + `dash reconcile`.
#   (b) README.md AUTO:projects span is up to date (advisory when
#       JEV_SPANS_ADVISORY=1 — the span is regenerated on main after merge)
#   (c) broken internal links in the built dash        (warn; --links only; needs _site)
#   (d) every top-level module dir has a README, and the docs index lints
#       clean (tools/docs_index.py --lint)
#   (e) each submodule is on its declared branch
#   (f) submodule standardization conformance          (warn; see `dash audit`;
#       the conformance.yml `security:` block matching its Scorecard cache gates)
#   (g) registry <-> GitHub reality: renamed / deleted repos & branch drift
#       (warn; --remote / --ci only; needs gh + network). Catches the class the
#       set-vs-set parity check (a) cannot: registry and .gitmodules agreeing
#       with each other while both are stale vs GitHub (renames, org moves,
#       deletions). Advisory because the default CI token is repo-scoped, so a
#       private submodule can 404; self-skips if the API is unreachable.
#   (h) SCHEMA.md pyramid: the hub pyramid lints clean — errors AND warnings
#       gate (--werror posture: the hub practices the discipline it seeds;
#       gitignored ephemera are registered `generated`, so a clean checkout
#       and a working tree agree) — and the generated projects/SCHEMA.md
#       matches .gitmodules + the registry. Offline, submodule-content-agnostic,
#       so it runs in CI too. Mechanical drift: tools/schema_lint.py check . --fix
#   (j) always-latest dependency policy: no SHA-pinned `uses:`, no seed template
#       trailing the hub's action majors, no committed lockfiles, no exact or
#       ceiling pins in hub manifests, no versioned runner label (`ubuntu-24.04`)
#       without a `fleet-pin` comment (docs/DEPENDENCIES.md, `dependencies:` in
#       _data/fleet.yml). Offline and hub-scoped, so it gates on every PR.
#   (m) fleet dev-stack port allocation: _data/ports.yml has no collisions and
#       is in band, and compose/overrides/* are in sync
#       with it. Offline, so it gates every PR. Advisory half: submodules
#       still publishing a hardcoded port or setting a container_name.
#   (o) frontend registry: every submodule's `frontend:` block is valid (§ 18)
#   (p) the agent inventory: _data/agents.yml registers every agent the hub's
#       files define (AI workflows, JEV loop steps, conflict tiers, LaunchAgent
#       installers) and is current against _data/fleet.yml `harness:` (§ 29).
#       Offline, so it gates every PR; fleet-half drift and contract gaps warn
#       (the gaps until harness.efficacy.enforce is set after the shadow period).
#   (q) hub pins resolve (FF-0037): every `uses:` of a hub reusable workflow or
#       action in templates/ names a ref that carries it, read offline against
#       this clone's v* tags (drift-check.yml fetches them; a tag still missing
#       is unverified, never broken) — the kit would otherwise seed a caller
#       that fails at startup with no job. Warn only: a pin waiting on a release
#       must not turn the hub red; tools/fanout.sh refuses --apply on it
#       instead. Under --remote / --ci it also lists the broken fleet callers
#       the daily harness scan recorded (_data/harness_registry.yml `hub_refs`;
#       no API call), with its unread repos and files.
#   (r) the live expedite-sprint records (_data/sprints/*.yml, `sprint/v1`,
#       constitution § 27.7): at most one active sprint (WIP 1), the gates in
#       order and passed by the maintainer, the phase behind its gate, no
#       secret-looking value, every USD figure finite and labelled
#       API-equivalent (estimate), an active sprint declared in
#       _data/work_queue.yml and under its cap. Offline, so it gates every PR;
#       a finished time box with no stop recorded warns (tools/sprint_record.py).
#   (n) the Docker standard: the hub's OWN Dockerfiles/compose files match the
#       image registry (_data/fleet.yml `images:`) and the transformer's tests
#       pass. Advisory half: how much drift the checked-out submodules carry.
#   (k) the fleet half of (j): committed lockfiles, SHA-pinned `uses:` and
#       versioned runner labels in every registry repo (warn; --remote / --ci
#       only; needs gh + network).
#       Advisory for (g)'s reason — a repo-scoped token 404s on a private repo
#       exactly as on a deleted one — so unreadable repos are reported as
#       UNREAD rather than counted clean.
#   (s) the branch model (_data/fleet.yml `branches:`, docs/BRANCHING.md): the
#       policy loads and honours constitution § 12.2 (merge commits, no
#       linear history) and, where stage branches are declared, § 12.9 (a
#       chain git can hold, a release only the maintainer merges), which
#       gates; and the branch under test (the pull request's head in CI, the
#       checked-out branch locally) matches a declared prefix (UPS-QA-35),
#       which warns. Offline. Whether a pull request's BASE is right is
#       stage-gate.yml's question, which has the changed paths and labels.
#
#   (t) pending fragments compile into a valid index: `python3 -m tools.jev number
#       verify` runs what jev-number.yml's verification runs on main, in a scratch
#       copy, so a fragment that would block every later merge's numbering (a bad
#       `surface:`, an unknown field value) fails in its own pull request.
#   (u) the settings models (ADR 0021): schemas/settings/fleet.schema.json is what
#       tools/fleetcore/settings/models.py generates, and _data/fleet.yml holds no
#       value a model refuses. An unknown key only warns. Offline; needs pydantic.
#   (x) the demo (constitution § 39, docs/DEMO.md): docs/demo/demo.yml shows every
#       foundation and every implemented feature, _data/demo.json is a sandbox
#       recording of it, and the tour and every quoted scene are what it says. A
#       feature newer than the record, and an old record, only warn. Offline.
#   (v) the agent-skills mirror: .agents/skills, read by agent hosts that do not
#       read .claude/ (Codex, OpenCode-based hosts), holds the same tracked files
#       as .claude/skills, byte for byte. .claude/skills is the one skills root;
#       the mirror is copied from it, never edited (#1071). Offline.
# (e) is LOCAL-ONLY (skipped when submodules aren't checked out, e.g. CI).
# (c) the internal-link check needs a built _site + lychee, so it is NOT part of
#     the CI gate (which no longer builds the site) — run it locally with --links.
#
# Modes:
#   (default)   run gating checks (a,b,d, + e when checked out); non-zero on failure
#   --ci        gate + the fleet-wide checks (g, k), which read every registry repo:
#               the daily run and dispatch only, never a PR or push. (needs gh)
#               Also (q)'s fleet listing, read from the committed scan.
#   --links     also run the link check (needs a locally built _site + lychee)
#   --remote    also run the GitHub-reality check (g), (k) and (q)'s fleet listing
#   --report    print a summary, never fail (used by `dash status`)
# ============================================================================
set -uo pipefail

# bash 3.2 (stock macOS) misparses a quoted heredoc inside $( … ), which the
# checks below use: every composite action then shows a false ✗ and the run
# dies on a syntax error, on a tree CI calls green. Run again under a newer
# bash when one is installed; otherwise say why and stop, since any failure
# printed from here on would not be real.
if (( BASH_VERSINFO[0] < 4 )); then
  for newer_bash in /opt/homebrew/bin/bash /usr/local/bin/bash; do
    if [[ -x "$newer_bash" ]] && "$newer_bash" -c '(( BASH_VERSINFO[0] >= 4 ))' 2>/dev/null; then
      exec "$newer_bash" "${BASH_SOURCE[0]}" "$@"
    fi
  done
  echo "check-drift: needs bash 4 or newer (this is ${BASH_VERSION}). Install one (brew install bash) or run it in the devenv container; nothing was checked." >&2
  # --report never fails (`dash status` reads it), but it must not look like a pass either.
  [[ "${1:-}" == "--report" ]] && exit 0
  exit 2
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE="gate"
RUN_LINKS=0
RUN_REMOTE=0
case "${1:-}" in
  --report) MODE="report" ;;
  --ci)     MODE="gate"; RUN_REMOTE=1 ;;   # no link check: CI doesn't build _site
  --links)  RUN_LINKS=1 ;;
  --remote) RUN_REMOTE=1 ;;
esac

PY="${PYTHON:-python3}"
fail=0
ok()   { printf '  \033[32m✓\033[0m %s\n' "$1"; }
bad()  { printf '  \033[31m✗\033[0m %s\n' "$1"; fail=$((fail+1)); }
warn() { printf '  \033[33m!\033[0m %s\n' "$1"; }

echo "== Drift check =="

# --- (a) + (e): registry parity & submodule branches ----------------------
echo "(a) registry ↔ .gitmodules parity / (e) submodule branches"
"$PY" - "$ROOT" <<'PY'
import sys, subprocess, configparser, os, re
import yaml

root = sys.argv[1]
reg = yaml.safe_load(open(os.path.join(root, "_data/projects.yml"))) or []

# parse .gitmodules
gm_path = os.path.join(root, ".gitmodules")
mods = {}  # path -> {branch, url}
cur = None
for line in open(gm_path):
    line = line.strip()
    m = re.match(r'\[submodule "(.+)"\]', line)
    if m:
        cur = {"path": None, "branch": "main", "url": ""}
        continue
    if cur is not None and "=" in line:
        k, v = [x.strip() for x in line.split("=", 1)]
        if k == "path": cur["path"] = v; mods[v] = cur
        elif k == "branch": cur["branch"] = v
        elif k == "url": cur["url"] = v


def norm_url(u):
    """Compare urls without tripping on .git / trailing slash / case."""
    return (u or "").strip().rstrip("/").removesuffix(".git").lower()

reg_by_path = {p["submodule_path"]: p for p in reg if p.get("submodule_path")}
problems = []

# every submodule registered with matching branch
for path, info in mods.items():
    p = reg_by_path.get(path)
    if not p:
        problems.append(f"submodule '{path}' is not in projects.yml")
    elif p.get("branch") != info["branch"]:
        problems.append(f"submodule '{path}' branch mismatch: registry={p.get('branch')} .gitmodules={info['branch']}")
    # URL parity: the registry and .gitmodules can name DIFFERENT repos for the
    # same path and every other check still passes (paths and branches agree),
    # so the fleet silently fetches something other than what the dash
    # advertises. Offline, so it gates on every PR; the live GitHub side of this
    # (renames/deletions) is check (g) and `dash-gen reconcile`.
    if p and p.get("repo_url") and norm_url(p["repo_url"]) != norm_url(info["url"]):
        problems.append(
            f"submodule '{path}' url mismatch: registry={p.get('repo_url')} .gitmodules={info['url']}")

# every registry submodule_path exists in .gitmodules
for path in reg_by_path:
    if path not in mods:
        problems.append(f"registry submodule_path '{path}' not in .gitmodules")

# (e) current checked-out branch matches declared. LOCAL-ONLY: only runs for
# submodules actually checked out (a `.git` inside the dir). When a submodule is
# NOT checked out — e.g. CI, which is submodule-content-agnostic — `git -C` walks
# up to the PARENT repo and returns its branch ("main"), which false-positived the
# gate on every non-main submodule. Branch drift in CI is covered by (a) (static
# registry↔.gitmodules) and (g) (declared↔GitHub default). Detached HEAD at the
# recorded SHA (normal after `git submodule update`) is not drift.
for path, info in mods.items():
    if not os.path.exists(os.path.join(root, path, ".git")):
        continue  # not checked out here; can't (and shouldn't) infer its branch
    try:
        br = subprocess.run(["git","-C",os.path.join(root,path),"rev-parse","--abbrev-ref","HEAD"],
                            capture_output=True, text=True).stdout.strip()
    except Exception:
        br = "?"
    if br and br not in ("HEAD", "", info["branch"]):
        problems.append(f"submodule '{path}' on branch '{br}', declared '{info['branch']}'")

# stray/unregistered project dirs on disk. The parity loops above are set-vs-set
# and never look at the tree, so a project dropped into projects/ that is in
# neither the registry nor .gitmodules is otherwise invisible and CI stays green.
projects_dir = os.path.join(root, "projects")
if os.path.isdir(projects_dir):
    for entry in sorted(os.listdir(projects_dir)):
        full = os.path.join(projects_dir, entry)
        if not os.path.isdir(full):
            continue
        sp = f"projects/{entry}"
        if sp in reg_by_path or sp in mods:
            continue
        if os.path.exists(os.path.join(full, ".git")):
            problems.append(f"unregistered project dir '{sp}' contains a git repo — add it to .gitmodules + the registry (use /onboard-dir), or remove it")
        else:
            problems.append(f"stray dir '{sp}' is in neither the registry nor .gitmodules")

for p in problems:
    print("DRIFT:" + p)
sys.exit(1 if problems else 0)
PY
if [[ $? -eq 0 ]]; then ok "registry/submodule parity"; else bad "registry/submodule parity (see DRIFT lines above)"; fi

# --- (b): README AUTO:projects freshness ----------------------------------
# Generated SPANS in hand-written files are regenerated on main by the JEV
# post-merge job (.github/workflows/jev-number.yml). With JEV_SPANS_ADVISORY=1
# (drift-check.yml sets it) a stale span is a warning, not a failure, so a pull
# request is never asked to regenerate — and so conflict on — a span (docs/JEV.md).
span_bad() { if [[ "${JEV_SPANS_ADVISORY:-0}" == "1" ]]; then warn "$1 — advisory: regenerated on main after merge"; else bad "$1"; fi; }
echo "(b) README AUTO:projects + dash CLI reference freshness"
if "$ROOT/tools/dash-gen" readme --check >/dev/null 2>&1; then
  ok "README AUTO:projects up to date"
else
  rc=$?
  if [[ $rc -eq 1 ]]; then span_bad "README AUTO:projects is stale (run: tools/dash-gen readme)"; else warn "could not check README (dash-gen error)"; fi
fi
# The dash CLI reference in docs/DASH.md is generated from `tools/dash help`
# (docs/specs/DOCS.md UPS-DOC-05); a command added to the CLI must reach the doc.
if "$PY" "$ROOT/tools/gen-dash-cli-doc.py" --check >/dev/null 2>&1; then
  ok "docs/DASH.md dash CLI reference up to date"
else
  span_bad "docs/DASH.md dash CLI reference is stale (run: python3 tools/gen-dash-cli-doc.py)"
fi

# --- (d): missing READMEs --------------------------------------------------
# Checks code/module dirs only. Skips: dot-dirs (not matched by */), Jekyll
# underscore dirs (_site/_data/_includes/...), build artifacts, and content dirs.
echo "(d) README presence"
missing=()
for d in "$ROOT"/*/; do
  name="$(basename "$d")"
  case "$name" in
    _*|site|node_modules|assets|vendor|pages|lychee|.git) continue ;;
  esac
  [[ -f "${d}README.md" || -f "${d}readme.md" || -f "${d}README.rst" ]] || missing+=("$name")
done
if [[ ${#missing[@]} -eq 0 ]]; then ok "all module dirs have a README"; else bad "missing README in: ${missing[*]}"; fi
# The docs index lint (front matter, titles, dead index entries) was gated
# nowhere: it failed on main while every check stayed green (bamr87/bamr87#503).
# `--check` (index freshness) stays main-only (jev-number.yml); `--lint` reads
# the documents themselves, so a PR can and must keep it clean.
if [[ -f "$ROOT/tools/docs_index.py" ]]; then
  if lint_out="$("$PY" "$ROOT/tools/docs_index.py" --lint --root "$ROOT" 2>&1)"; then
    ok "docs index lint clean (tools/docs_index.py --lint)"
  else
    bad "docs index lint: $(printf '%s' "$lint_out" | tail -n 5 | tr '\n' ' ')"
  fi
fi

# --- (f): standardization conformance (artifact gaps warn; stale overrides gate)
# Filesystem-based via audit-standards.sh — most complete locally where the
# submodules are checked out; in a submodule-less CI checkout the artifact half
# self-skips. The override-hygiene half is offline and gates every PR: a
# `tier_overrides` key that is not a registry name silently no-ops (FF-0028),
# which is how a renamed repo loses its tier without anyone noticing.
echo "(f) standardization conformance"
if [[ -x "$ROOT/tools/audit-standards.sh" ]]; then
  summary="$("$ROOT/tools/audit-standards.sh" --json --no-color 2>/dev/null)"
  if [[ -n "$summary" ]]; then
    read -r audited failn stalen < <(printf '%s' "$summary" | "$PY" -c 'import sys,json; d=json.load(sys.stdin); s=d["summary"]; print(s["audited"], s["with_required_gaps"], len(d.get("stale_overrides", [])))' 2>/dev/null)
    if [[ "${stalen:-0}" != "0" ]]; then
      bad "_data/standards.yml tier_overrides: ${stalen} key(s) match no registry name or no declared tier — fix or drop: $(printf '%s' "$summary" | "$PY" -c 'import sys,json; print(", ".join(o["key"] for o in json.load(sys.stdin).get("stale_overrides", [])))' 2>/dev/null)"
    else
      ok "standards.yml tier_overrides all name registry projects"
    fi
    if [[ "${audited:-0}" == "0" ]]; then warn "standardization: skipped (no submodules checked out)"
    elif [[ "${failn:-0}" == "0" ]]; then ok "all ${audited} checked-out submodules meet their tier baseline"
    else warn "${failn}/${audited} submodules missing required artifacts (run: tools/dash audit)"; fi
  else
    warn "could not run standardization audit"
  fi
else
  warn "tools/audit-standards.sh not found"
fi
# The conformance snapshot's `security:` block (docs/SECURITY-POSTURE.md) is
# rendered from _data/scorecard.yml by the weekly sweep; a hand edit gates.
if "$PY" "$ROOT/tools/scorecard_snapshot.py" --check >/dev/null 2>&1; then
  ok "conformance.yml security: block matches its Scorecard cache"
else
  bad "conformance.yml security: block was hand-edited or not re-rendered (run: python3 tools/scorecard_snapshot.py --check)"
fi

# --- (h): SCHEMA.md pyramid (structural contracts) --------------------------
# The hub's own pyramid must lint clean: errors AND warnings gate (the hub is
# the flagship adopter — a warning that can sit is a contract that rots, which
# is the exact failure the framework exists to prevent). Ephemeral gitignored
# artifacts are registered `generated`, so clean checkouts and working trees
# agree. projects/SCHEMA.md must match the registry it is generated from.
# Offline, stdlib + PyYAML — same deps the gate already requires. Projects are
# terminal rows, so this never needs submodule content and is CI-safe.
echo "(h) SCHEMA.md pyramid"
if [[ -f "$ROOT/SCHEMA.md" ]]; then
  if lint_out="$("$PY" "$ROOT/tools/schema_lint.py" check "$ROOT" 2>&1)"; then
    nwarn="$(printf '%s' "$lint_out" | grep -c '^warning' || true)"
    if [[ "${nwarn:-0}" -gt 0 ]]; then
      bad "hub pyramid has ${nwarn} warning(s) — warnings gate here; mechanical drift (strays/stale rows) auto-fixes with: python3 tools/schema_lint.py check . --fix"
      printf '%s\n' "$lint_out" | grep '^warning' | sed 's/^/      /'
    else
      ok "hub pyramid lints clean (errors and warnings)"
    fi
  else
    bad "hub pyramid has schema errors (python3 tools/schema_lint.py check .)"
    printf '%s\n' "$lint_out" | grep '^ERROR\|^warning' | sed 's/^/      /'
  fi
  if "$PY" "$ROOT/tools/gen-projects-schema.py" --check >/dev/null 2>&1; then
    ok "projects/SCHEMA.md matches .gitmodules + registry"
  else
    bad "projects/SCHEMA.md is stale (regenerate: tools/gen-projects-schema.py)"
  fi
else
  warn "no root SCHEMA.md yet (hub pyramid not seeded)"
fi

# --- (l): composite action manifests carry no stray expressions -------------
# An action.yml is itself a TEMPLATE: GitHub evaluates `${{ … }}` wherever it
# appears, INCLUDING inside `description:` prose. A context named there purely
# as documentation is parsed as a real expression against a context that does
# not exist at manifest-load time, and the action then fails to load AT ALL —
# taking down every workflow that uses it, before a single step runs.
#
# That is not hypothetical: resolve-fleet-token documented its default as
# "normally ${'$'}{{ github.token }}" in a description, and the first scheduled
# token-rotation run died with "Unrecognized named-value: 'github'" in 34
# seconds. actionlint does not check action manifests, so nothing caught it
# until it ran in production. Descriptions name contexts in backticks instead.
echo "(l) composite action manifests"
if [[ -d "$ROOT/.github/actions" ]]; then
  manifest_hits=0
  while IFS= read -r manifest; do
    offenders="$("$PY" - "$manifest" <<'PYEOF'
import sys, yaml
path = sys.argv[1]
try:
    doc = yaml.safe_load(open(path)) or {}
except Exception as exc:                      # a manifest that will not parse
    print(f"unparseable: {exc}")              # is itself the finding
    sys.exit(0)
for section in ("inputs", "outputs"):
    for name, spec in (doc.get(section) or {}).items():
        if isinstance(spec, dict) and "${{" in str(spec.get("description", "")):
            print(f"{section}.{name}.description")
PYEOF
)"
    if [[ -n "$offenders" ]]; then
      manifest_hits=$((manifest_hits+1))
      bad "${manifest#"$ROOT"/} evaluates expressions in description prose — name contexts in backticks instead"
      printf '%s\n' "$offenders" | sed 's/^/      /'
    fi
  done < <(find "$ROOT/.github/actions" -name 'action.yml' -o -name 'action.yaml' | sort)
  [[ $manifest_hits -eq 0 ]] && ok "no action manifest evaluates expressions in its descriptions"
else
  warn "no .github/actions/ directory"
fi

# Every `scope: fleet` secret in the token contract must be handed to the
# rotation loop by name. GitHub gives a workflow no way to enumerate `secrets.*`
# and never returns a secret's value through the API, so the ONLY route from the
# hub's store to another repo is token-rotation.yml naming it explicitly. A
# contract secret that is not named there can never propagate — and nothing
# would say so: the contract looks right, `dash secrets` reports the repos as
# missing it forever, and every weekly run quietly writes nothing.
if [[ -f "$ROOT/.github/workflows/token-rotation.yml" ]]; then
  unwired="$("$PY" - "$ROOT" <<'PYEOF'
import sys, pathlib, yaml
root = pathlib.Path(sys.argv[1])
cfg = yaml.safe_load((root / "_data/fleet.yml").read_text()) or {}
wf = (root / ".github/workflows/token-rotation.yml").read_text()
for t in cfg.get("tokens") or []:
    if t.get("deprecated") or t.get("scope") != "fleet":
        continue
    if not ((t.get("rotation") or {}).get("enabled")):
        continue
    if f"secrets.{t['name']}" not in wf:
        print(t["name"])
PYEOF
)"
  if [[ -n "$unwired" ]]; then
    bad "fleet-scoped contract secret(s) never handed to token-rotation.yml — they can never propagate"
    printf '%s\n' "$unwired" | sed 's/^/      /'
  else
    ok "every rotating fleet secret is wired into token-rotation.yml"
  fi
fi

# --- (j): always-latest dependency policy ----------------------------------
# The policy (docs/DEPENDENCIES.md, `dependencies:` in _data/fleet.yml) was
# declared in three places and enforced in none, which is how four PRs
# proposing SHA-pinned `uses:` refs came to sit open against it at once. This
# gates the three ways currency actually gets lost:
#
#   1. a SHA-pinned `uses:` — frozen forever by design, the exact thing the
#      policy forbids (the Actions exception is `@vN` major tags, nothing else);
#   2. a seed template whose action major trails the hub's own — templates are
#      copied verbatim into ~40 repos, so a stale one DOWNGRADES every repo it
#      reaches. This already happened twice (see the prose kit's 0.2.0 and
#      agent-context's 0.3.1 changelogs, both written after the fact);
#   3. a committed lockfile or an exact/ceiling pin in a hub manifest;
#   4. a versioned runner label (`runs-on: ubuntu-24.04`, a matrix `os:` of
#      `macos-15`) where a `-latest` alias exists — the image never moves again
#      (tools/runner_pins.py; zer0-CMS#109 pinned one to keep a Python 3.9 leg
#      alive). A deliberate one carries `# fleet-pin: <reason>`.
#
# Offline and hub-scoped, so it gates on every PR. `archive/` templates are
# EXEMPT: those are deliberately frozen shapes that `fanout.sh --upgrade` uses
# to recognize machine-seeded copies — freezing them is the point. So are a
# kit's `fixtures/`: test data snapshotted from real fleet workflows, SHA pins
# and all, because the fleet-engines rulebook's `pin-sha` rule is tested on them.
echo "(j) always-latest dependency policy"
dep_out="$("$PY" - "$ROOT" <<'PY'
import os, re, sys

root = sys.argv[1]
problems = []

LOCKS = {"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock",
         "Gemfile.lock", "poetry.lock", "Pipfile.lock", "uv.lock", "composer.lock"}
SKIP_DIRS = {".git", "projects", "node_modules", "_site", "vendor", ".venv", "fixtures", "dist"}
USES = re.compile(r"^\s*-?\s*uses:\s*['\"]?([^'\"\s#]+)")

def walk(*subs):
    for sub in subs:
        base = os.path.join(root, sub)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fn in filenames:
                yield os.path.join(dirpath, fn)

# 1. no SHA-pinned `uses:` (40-hex ref) anywhere in hub YAML.
# 2. collect action majors so templates can be compared against the workflows.
majors = {}          # action -> {major: [rel paths]}
for path in walk(".github", "templates"):
    if not path.endswith((".yml", ".yaml")):
        continue
    rel = os.path.relpath(path, root)
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except (OSError, UnicodeDecodeError):
        continue
    for n, line in enumerate(lines, 1):
        m = USES.match(line)
        if not m:
            continue
        ref = m.group(1)
        if ref.startswith((".", "docker://")):
            continue
        name, _, rev = ref.partition("@")
        if re.fullmatch(r"[0-9a-f]{40}", rev):
            problems.append(f"{rel}:{n}: SHA-pinned action `{ref}` — policy is major tags (@vN); see docs/DEPENDENCIES.md")
            continue
        mv = re.fullmatch(r"v(\d+)(?:\.\d+)*", rev)
        if mv:
            if re.fullmatch(r"v\d+\.\d+.*", rev):
                problems.append(f"{rel}:{n}: `{ref}` pins a minor/patch — float it to @v{mv.group(1)}")
            majors.setdefault(name, {}).setdefault(int(mv.group(1)), []).append(f"{rel}:{n}")

# 2b. a live seed template must not trail the hub's own workflows for the same
# action: fan-out copies it verbatim, so trailing = a fleet-wide downgrade.
for action, by_major in majors.items():
    hub = [mj for mj, refs in by_major.items()
           if any(r.startswith(".github/") for r in refs)]
    if not hub:
        continue
    newest = max(hub)
    for mj, refs in by_major.items():
        if mj >= newest:
            continue
        for r in refs:
            if r.startswith("templates/") and "/archive/" not in r:
                problems.append(
                    f"{r}: seed template pins `{action}@v{mj}` but the hub runs @v{newest} "
                    f"— fan-out would downgrade every repo it reaches")

# 3. no committed lockfiles, no exact/ceiling pins in hub manifests.
# The hub-only exception of UPS-QA-40/41 and UPS-REPO-07 (the runtime of a hub
# reusable workflow, pinned exactly with a committed lockfile and moved by
# Dependabot) is declared once, in docs/specs/QUALITY.contract.yml, and parsed once,
# in tools/sanctioned_lockfiles.py (shared with conformance.py and
# unpin-deps.sh). drift_problems() reports an entry outside `.github/` or under
# `templates/`, a missing Dependabot entry, a loose pin in the manifest, a
# .gitignore block that differs from the list, and any malformed file, as one
# message each instead of a traceback.
sys.path.insert(0, os.path.join(root, "tools"))
try:
    import sanctioned_lockfiles as sl
    problems.extend(sl.drift_problems(root))
    try:
        LOCK_EXEMPT = sl.declared_lockfiles(root)
    except sl.ContractError:
        LOCK_EXEMPT = set()  # already reported by drift_problems()
except ImportError as exc:
    problems.append(f"tools/sanctioned_lockfiles.py: cannot load ({exc})")
    LOCK_EXEMPT = set()
for path in walk(".github", "templates", "tools", "_data", "pages"):
    if os.path.relpath(path, root) in LOCK_EXEMPT:
        continue
    if os.path.basename(path) in LOCKS:
        problems.append(f"{os.path.relpath(path, root)}: committed lockfile — never committed (gitignored fleet-wide)")
for fn in sorted(os.listdir(root)):
    if fn in LOCKS:
        problems.append(f"{fn}: committed lockfile — never committed (gitignored fleet-wide)")

for path in walk(".github", "tools"):
    base = os.path.basename(path)
    if not (base.startswith("requirements") and base.endswith(".txt")):
        continue
    rel = os.path.relpath(path, root)
    for n, line in enumerate(open(path, encoding="utf-8").read().splitlines(), 1):
        spec = line.split("#", 1)[0].strip()
        if not spec or spec.startswith("-"):
            continue
        if re.search(r"(==|~=|<=?)\s*\d", spec):
            problems.append(f"{rel}:{n}: `{spec}` pins or caps a version — floors (>=) only")

# 4. no versioned runner label (`runs-on: ubuntu-24.04`) without a `fleet-pin`
# comment, in the hub's workflows and the seed templates fan-out copies.
sys.path.insert(0, os.path.join(root, "tools"))
try:
    import runner_pins
    for path in walk(".github", "templates"):
        rel = os.path.relpath(path, root)
        if not path.endswith((".yml", ".yaml")) or "/archive/" in rel:
            continue
        try:
            text = open(path, encoding="utf-8").read()
        except (OSError, UnicodeDecodeError):
            continue
        for pin in runner_pins.scan(text):
            problems.append(f"{rel}:{pin.line}: `{pin.label}` is a versioned runner that never moves — "
                            f"use {pin.alias}, or mark a deliberate pin `# fleet-pin: <reason>`")
except ImportError as exc:
    problems.append(f"tools/runner_pins.py: cannot load ({exc})")

for x in problems:
    print(x)
PY
)"
dep_rc=$?
if [[ $dep_rc -ne 0 ]]; then
  bad "(j) checker exited $dep_rc before finishing (see the Python error above); the dependency policy is unchecked"
fi
if [[ -z "$dep_out" && $dep_rc -eq 0 ]]; then
  ok "no SHA pins, no stale seed templates, no lockfiles, version ceilings or versioned runners"
else
  while IFS= read -r line; do bad "$line"; done <<< "$dep_out"
fi

# --- (i): vendored-payload parity -------------------------------------------
# The hub VENDORS these payloads into the fleet: tools/unwrap-prose.py (the
# prose kit payload — it defines what the markdown-oneline gate actually
# enforces), tools/schema_lint.py (the schema kit's linter, itself vendored from
# bamr87/SCHEMA), and templates/feedback/fleet-feedback.js (the feedback kit's
# widget — it defines the ISSUE CONTRACT every repo files against). A vendored
# copy that drifts is worse than a missing one: the repo still passes a gate,
# just not the same gate as everyone else — and a drifted widget files issues
# the issue pipeline no longer recognises as structured.
#
# Nothing detected this before, and it happened three times: schema_lint.py
# exists in projects/README (independently rewritten, ~600 diff lines) and
# projects/zer0-pages (~110 diff lines) alongside the hub's canonical copy. The
# schema kit's own VERSION file already states the policy — improvements go
# upstream first, then re-vendor — it simply had no enforcement.
#
# tools/docs_index.py joins them because its output is a gate too: every repo's
# docs/README.md index is generated by it and `--check`ed, so a drifted copy
# renders a different index from everyone else's (docs/specs/DOCS.md UPS-DOC-03).
#
# filebeat.fleet.yml joins them for the same reason one step further out: it
# defines the SHAPE every repo ships logs in. A drifted copy still ships, into
# the same shared index, with different fields — which is not a broken repo but
# a quietly inconsistent dataset, and those are only noticed when a dashboard
# filter comes back empty for one repo and nobody can say since when.
#
# Advisory, never gating: a submodule may legitimately be mid-upgrade, and this
# reads working trees that CI does not check out. Local-only for that reason.
if [[ -d "$ROOT/projects" ]]; then
  echo "(i) vendored-payload parity"
  vend_checked=0 vend_drift=0
  # hub source | filename to hunt for | how deep it is buried. The widget sits
  # under a stack's static assets (assets/js, public, static/js, frontend/public)
  # — two to three levels deeper than a tools/ script, so one depth does not fit
  # all three payloads.
  for spec in \
    "tools/unwrap-prose.py|unwrap-prose.py|3" \
    "tools/schema_lint.py|schema_lint.py|3" \
    "tools/docs_index.py|docs_index.py|3" \
    "templates/feedback/fleet-feedback.js|fleet-feedback.js|5" \
    "templates/assistant/fleet-assist.js|fleet-assist.js|5" \
    "templates/elk/filebeat.fleet.yml|filebeat.fleet.yml|3"; do
    IFS='|' read -r vsrc vname vdepth <<< "$spec"
    [[ -f "$ROOT/$vsrc" ]] || continue
    while IFS= read -r copy; do
      [[ -f "$copy" ]] || continue
      vend_checked=$((vend_checked + 1))
      if ! cmp -s "$ROOT/$vsrc" "$copy"; then
        vend_drift=$((vend_drift + 1))
        warn "${copy#"$ROOT"/} differs from ${vsrc} ($(diff "$ROOT/$vsrc" "$copy" | grep -c '^[<>]' || true) changed line(s))"
      fi
    done < <(find "$ROOT/projects" -mindepth 2 -maxdepth "$vdepth" -name "$vname" \
               -not -path '*/node_modules/*' -not -path '*/_site/*' 2>/dev/null)
  done
  if [[ $vend_checked -eq 0 ]]; then
    warn "skipped (no submodule copies found — submodules not checked out?)"
  elif [[ $vend_drift -eq 0 ]]; then
    ok "all ${vend_checked} vendored copies match the hub"
  else
    # Three different remedies, because each payload rides a different kit:
    # unwrap-prose.py the prose fan-out, schema_lint.py a re-vendor from
    # bamr87/SCHEMA via the schema kit, fleet-feedback.js the feedback fan-out.
    warn "${vend_drift}/${vend_checked} vendored copies drifted"
    warn "  unwrap-prose.py   → tools/fanout.sh --kit prose --target <name> --upgrade"
    warn "  schema_lint.py    → upstream the change to bamr87/SCHEMA first, then re-vendor (templates/schema/VERSION)"
    warn "  docs_index.py     → copy tools/docs_index.py over the drifted copy (docs/specs/DOCS.md UPS-DOC-03)"
    warn "  fleet-feedback.js → tools/fanout.sh --kit feedback --target <name> --upgrade"
    warn "  fleet-assist.js   → tools/fanout.sh --kit assist --target <name> --upgrade"
    warn "  filebeat.fleet.yml → edit tools/observability/filebeat/filebeat.yml, re-vendor, then tools/fanout.sh --kit elk --target <name> --upgrade"
  fi
fi

# --- (g): registry <-> GitHub reality (renames / deletions / branch) -------
# Closes the class the set-vs-set parity check (a) is blind to: registry and
# .gitmodules can agree with each other while both are stale vs GitHub. Advisory
# (warn) — the default CI token is repo-scoped so a private submodule may 404,
# and a network blip should never fail the gate.
if [[ $RUN_REMOTE -eq 1 ]]; then
  echo "(g) registry ↔ GitHub reality"
  if command -v gh >/dev/null 2>&1; then
    g_out="$("$PY" - "$ROOT" <<'PY'
import sys, os, subprocess, json
try:
    import yaml
except ImportError:
    sys.exit(2)
root = sys.argv[1]
reg = yaml.safe_load(open(os.path.join(root, "_data/projects.yml"))) or []

def gh(path):
    r = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr

# canary: is the API reachable + authenticated?
if gh("rate_limit")[0] != 0:
    sys.exit(2)

def slug_of(url):
    if not url or "github.com/" not in url:
        return None
    tail = url.split("github.com/", 1)[1].strip().rstrip("/")
    if tail.endswith(".git"):
        tail = tail[:-4]
    parts = tail.split("/")
    return f"{parts[0]}/{parts[1]}" if len(parts) >= 2 else None

problems = []
for p in reg:
    slug = slug_of(p.get("repo_url", ""))
    if not slug:
        continue
    name = p.get("name")
    rc, out, err = gh(f"repos/{slug}")
    if rc != 0:
        if "Not Found" in err or "404" in err:
            problems.append(f"{name}: {slug} not found on GitHub (deleted / renamed-without-redirect / private) — reconcile repo_url or remove")
        else:
            problems.append(f"{name}: could not verify {slug}")
        continue
    try:
        data = json.loads(out)
    except Exception:
        continue
    full = data.get("full_name") or ""
    defbr = data.get("default_branch") or ""
    if full and full.lower() != slug.lower():
        problems.append(f"{name}: renamed on GitHub {slug} -> {full} — update repo_url + .gitmodules url")
    decl = p.get("branch")
    if p.get("submodule_path") and decl and defbr and decl != defbr:
        problems.append(f"{name}: declared branch '{decl}' but GitHub default is '{defbr}'")

for x in problems:
    print(x)
PY
)"
    g_rc=$?
    if [[ $g_rc -eq 2 ]]; then
      warn "skipped (GitHub API unreachable or gh not authenticated)"
    elif [[ -z "$g_out" ]]; then
      ok "registry matches GitHub (names, branches)"
    else
      while IFS= read -r line; do warn "$line"; done <<< "$g_out"
    fi
  else
    warn "skipped (gh not installed)"
  fi
fi

# --- (k): fleet-wide dependency policy -------------------------------------
# Check (j) is offline and hub-scoped: it proves the HUB is clean and that no
# seed template will downgrade anyone, but it cannot see the ~40 repos the
# policy actually governs. This is the other half — one git-tree read per repo,
# looking for the two violations that are visible without cloning: committed
# lockfiles and SHA-pinned `uses:` refs.
#
# Advisory and --remote/--ci only, for the same reason as (g): a repo-scoped
# token 404s on a private repo exactly as on a deleted one, so a miss here is
# not evidence of a clean repo. Unreadable repos are reported as unread rather
# than counted as passing — the distinction matters, since "0 violations" over
# 40 unread repos would otherwise read as a fleet-wide all-clear.
if [[ $RUN_REMOTE -eq 1 ]]; then
  echo "(k) fleet-wide dependency policy"
  if command -v gh >/dev/null 2>&1; then
    k_out="$("$PY" - "$ROOT" <<'PY'
import sys, os, subprocess, json, re, base64
try:
    import yaml
except ImportError:
    sys.exit(2)

root = sys.argv[1]
reg = yaml.safe_load(open(os.path.join(root, "_data/projects.yml"))) or []
if isinstance(reg, dict):
    reg = reg.get("projects", [])

def gh(path):
    r = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    return r.returncode, r.stdout

if gh("rate_limit")[0] != 0:
    sys.exit(2)

LOCKS = {"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock",
         "Gemfile.lock", "poetry.lock", "Pipfile.lock", "uv.lock", "composer.lock"}
SHA_USES = re.compile(r"^\s*-?\s*uses:\s*['\"]?([^'\"\s#]+@[0-9a-f]{40})")
PIN_USES = re.compile(r"^\s*-?\s*uses:\s*['\"]?([^'\"\s#]+@v\d+\.\d+[^'\"\s#]*)")
REQ_PIN = re.compile(r"(==|~=|<)")
sys.path.insert(0, os.path.join(root, "tools"))
try:
    import runner_pins
except ImportError:
    runner_pins = None

def slug_of(url):
    if not url or "github.com/" not in url:
        return None
    tail = url.split("github.com/", 1)[1].strip().rstrip("/")
    if tail.endswith(".git"):
        tail = tail[:-4]
    parts = tail.split("/")
    return f"{parts[0]}/{parts[1]}" if len(parts) >= 2 else None

problems, unread, scanned = [], [], 0
for p in reg:
    slug = slug_of(p.get("repo_url", ""))
    if not slug:
        continue
    branch = p.get("branch") or "main"
    rc, out = gh(f"repos/{slug}/git/trees/{branch}?recursive=1")
    if rc != 0:
        unread.append(slug)
        continue
    try:
        tree = json.loads(out).get("tree", [])
    except json.JSONDecodeError:
        unread.append(slug)
        continue
    scanned += 1
    paths = [e["path"] for e in tree if e.get("type") == "blob"]

    for path in paths:
        if os.path.basename(path) in LOCKS:
            problems.append(f"{slug}: committed lockfile {path}")

    # SHA pins live in workflow YAML; read only those, and only if present.
    for path in paths:
        if not re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path):
            continue
        rc, out = gh(f"repos/{slug}/contents/{path}?ref={branch}")
        if rc != 0:
            continue
        try:
            blob = json.loads(out)
            text = base64.b64decode(blob.get("content", "")).decode("utf-8", "replace")
        except Exception:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            m = SHA_USES.match(line)
            if m:
                problems.append(f"{slug}: SHA-pinned action {path}:{n} `{m.group(1)}`")
                continue
            m = PIN_USES.match(line)
            if m:
                problems.append(f"{slug}: minor/patch-pinned action {path}:{n} `{m.group(1)}`")
        for pin in (runner_pins.scan(text) if runner_pins else ()):
            problems.append(f"{slug}: versioned runner {path}:{pin.line} `{pin.label}` (use {pin.alias} or a `fleet-pin` comment)")

    # Manifest pins. Counted per file rather than per dependency: a repo with 71
    # pinned requirements is one conversion job, and 71 warning lines would bury
    # every other repo in the report.
    for path in paths:
        base = os.path.basename(path)
        if "node_modules" in path or "/vendor/" in path:
            continue
        if base.startswith("requirements") and base.endswith(".txt"):
            kind = "req"
        elif base == "package.json":
            kind = "npm"
        elif base == "Gemfile":
            kind = "gem"
        else:
            continue
        rc, out = gh(f"repos/{slug}/contents/{path}?ref={branch}")
        if rc != 0:
            continue
        try:
            text = base64.b64decode(json.loads(out).get("content", "")).decode("utf-8", "replace")
        except Exception:
            continue

        pinned = []
        if kind == "req":
            for line in text.splitlines():
                spec = line.split("#", 1)[0].strip()
                if spec and not spec.startswith("-") and REQ_PIN.search(spec):
                    pinned.append(spec)
        elif kind == "npm":
            try:
                d = json.loads(text)
            except Exception:
                continue
            for k in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
                for name, spec in (d.get(k) or {}).items():
                    # `*` and a bare floor are the compliant shapes; local/git/url
                    # specifiers name no version at all, so they cannot pin one.
                    if not isinstance(spec, str) or spec == "*" or spec.startswith(
                            (">=", "file:", "link:", "workspace:", "git", "http", "npm:")):
                        continue
                    pinned.append(f"{name}@{spec}")
        else:
            for line in text.splitlines():
                s = line.split("#", 1)[0].strip()
                m = re.match(r'gem\s+["\']([^"\']+)["\']\s*,\s*["\']([^"\']+)["\']', s)
                # A FLOOR IS NOT A PIN. Matching the version off the gem name and
                # then testing the whole remainder for `>=` is how a first pass at
                # this reported the hub's own compliant `github-pages ">= 228"`.
                if m and not m.group(2).strip().startswith(">="):
                    pinned.append(f"{m.group(1)} {m.group(2)}")

        if pinned:
            shown = ", ".join(pinned[:3])
            more = f" (+{len(pinned) - 3} more)" if len(pinned) > 3 else ""
            problems.append(f"{slug}: {len(pinned)} pinned in {path} — {shown}{more}")

print(f"__SCANNED__ {scanned}")
if unread:
    print(f"__UNREAD__ {len(unread)} {' '.join(sorted(unread)[:6])}")
for x in problems:
    print(x)
PY
)"
    k_rc=$?
    if [[ $k_rc -eq 2 ]]; then
      warn "skipped (GitHub API unreachable or gh not authenticated)"
    else
      k_scanned="$(printf '%s\n' "$k_out" | sed -n 's/^__SCANNED__ //p')"
      k_unread="$(printf '%s\n' "$k_out" | sed -n 's/^__UNREAD__ //p')"
      k_probs="$(printf '%s\n' "$k_out" | grep -v '^__' | grep -v '^$' || true)"
      if [[ "${k_scanned:-0}" == "0" ]]; then
        # Its rate_limit canary answers even when the quota is spent, so a scan
        # that read nothing lands here. Never report that as clean.
        warn "skipped (0 fleet repos readable: the API quota is spent, or the token cannot read them)"
      elif [[ -z "$k_probs" ]]; then
        ok "no lockfiles, SHA pins or versioned runners in ${k_scanned} readable fleet repo(s)"
      else
        while IFS= read -r line; do warn "$line"; done <<< "$k_probs"
        warn "  convert a repo with: tools/unpin-deps.sh <checkout>  (fleet-wide: fanout.yml (kit: deps-latest))"
      fi
      # Never let unread repos masquerade as clean ones.
      [[ -n "$k_unread" ]] && warn "${k_unread% *} unread (private or 404 under a repo-scoped token) — NOT verified clean"
    fi
  else
    warn "skipped (gh not installed)"
  fi
fi

# --- (m): fleet dev-stack port allocation ----------------------------------
# Offline and fast, so it gates. The fleet's 16 compose projects used to fight
# over the same numbers — six repos published 5432, six 3000, five 8000 and
# 8080, four 4000 — because UPS-REPO-30 mandated one fixed map for every repo.
# _data/ports.yml replaced that map with an allocation; this keeps it honest
# and keeps the generated overrides from drifting away from it.
echo "(m) fleet port allocation + generated compose overrides"
if [[ -f "$ROOT/_data/ports.yml" ]]; then
  m_out="$("$PY" "$ROOT/tools/fleet-compose.py" check 2>&1)"
  m_rc=$?
  if [[ $m_rc -eq 0 ]]; then
    ok "$(printf '%s' "$m_out" | sed -n 's/^  ✓ //p' | head -1)"
  elif grep -q 'PyYAML is required' <<<"$m_out"; then
    warn "skipped (PyYAML unavailable)"
  else
    while IFS= read -r line; do
      [[ -z "$line" ]] && continue
      bad "${line#  ✗ }"
    done <<< "$(printf '%s' "$m_out" | grep '✗' || true)"
    warn "  regenerate with: tools/fleet-compose.py sync"
  fi

  # Advisory: a submodule that still hardcodes a published port is fine inside
  # the fleet stack (the hub override neutralizes it) but collides for anyone
  # running that repo alongside another one standalone. Upstreaming the
  # parameterized form is what eventually deletes its override file.
  m_audit="$("$PY" "$ROOT/tools/fleet-compose.py" check --audit 2>/dev/null | grep '^  !' || true)"
  if [[ -n "$m_audit" ]]; then
    m_n="$(printf '%s\n' "$m_audit" | wc -l | tr -d ' ')"
    warn "${m_n} submodule service(s) still hardcode a published port or set a container_name"
    warn "  (fleet mode overrides them; standalone runs still collide — see docs/FLEET-COMPOSE.md)"
  fi
else
  warn "skipped (_data/ports.yml absent)"
fi

# --- (n): the Docker standard ------------------------------------------------
# The hub practices what it seeds: its own Dockerfiles and compose files must
# already be what tools/docker_harmonize.py would write — image versions from
# the registry (_data/fleet.yml `images:`), loopback env-overridable ports, no
# container_name. Offline and fast, so it gates. The submodules are the ADVISORY
# half: they converge through fanout.yml (kit: docker) PRs, not through this gate.
echo "(n) Docker standard (image registry, ports, healthchecks)"
if [[ -f "$ROOT/tools/docker_harmonize.py" ]]; then
  if ! "$PY" -c 'import yaml' >/dev/null 2>&1; then
    warn "skipped (PyYAML unavailable)"
  else
    if "$PY" "$ROOT/tools/test_docker_harmonize.py" >/dev/null 2>&1; then
      ok "harmonizer tests pass"
    else
      bad "tools/test_docker_harmonize.py fails (run it to see which rule regressed)"
    fi
    # The /docker/ view reads the same registries the transformer writes to, so
    # a change to one is exactly when the other's assumptions break.
    if [[ -f "$ROOT/tools/test_docker_view.py" ]]; then
      if "$PY" "$ROOT/tools/test_docker_view.py" >/dev/null 2>&1; then
        ok "docker view tests pass"
      else
        bad "tools/test_docker_view.py fails (run it to see which projection regressed)"
      fi
    fi
    n_out="$("$PY" "$ROOT/tools/docker_harmonize.py" check "$ROOT" --project bamr87 2>&1)"
    if [[ -z "$n_out" ]]; then
      ok "the hub's own Docker files match the standard"
    else
      while IFS= read -r line; do [[ -n "$line" ]] && bad "${line#  ✗ }"; done <<< "$n_out"
      warn "  fix with: tools/dash docker apply . --project bamr87"
    fi
    # The harmonizer rewrites a literal host port and nothing else; this judges
    # every form, so a 0.0.0.0 or an address-less ${PORT} cannot pass.
    if n_ports="$("$PY" "$ROOT/tools/check_compose_ports.py" 2>&1 >/dev/null)"; then
      ok "every published port is on loopback, or in a declared LAN overlay"
    else
      while IFS= read -r line; do [[ -n "$line" ]] && bad "${line#FAIL: }"; done <<< "$n_ports"
    fi
    # Advisory: submodule drift (local-only — CI does not check submodules out).
    n_sum="$("$PY" "$ROOT/tools/docker_harmonize.py" fleet --summary 2>/dev/null || echo "0 0")"
    n_changes="${n_sum% *}"; n_repos="${n_sum#* }"
    if [[ "${n_changes:-0}" -gt 0 ]]; then
      warn "${n_changes} pending Docker change(s) across ${n_repos} checked-out submodule(s)"
      warn "  (converge via fanout.yml kit=docker: tools/fanout.sh --kit docker --target all)"
    fi
  fi
else
  warn "skipped (tools/docker_harmonize.py absent)"
fi

# --- (o): fleet frontend registry (constitution § 18) ----------------------
echo "(o) frontend registry (_data/projects.yml frontend: blocks)"
if [[ -f "$ROOT/tools/frontend_registry.py" ]]; then
  if fe_out="$("$PY" "$ROOT/tools/frontend_registry.py" lint 2>&1)"; then ok "${fe_out##*$'\n'}"; else printf '%s\n' "$fe_out" | sed 's/^/    /'; bad "frontend registry (tools/frontend_registry.py lint)"; fi
else
  warn "skipped (tools/frontend_registry.py absent)"
fi

# --- (p): the agent inventory (constitution § 29) --------------------------
# Every agent — an AI workflow, a JEV loop step, a conflict tier, a LaunchAgent
# a tools/install-*.sh puts on the Mac — must be registered in _data/agents.yml
# (amendment `agentic-efficacy-contract`). The inventory is rebuilt offline from
# the hub's own files and compared with the committed one: an agent a PR adds
# without registering it, a removed or changed one, or a contract edit in
# _data/fleet.yml `harness:` not regenerated, gates. The FLEET half is read from
# the committed harness_registry.yml, which fleet-pulse.yml refreshes together
# with the inventory, so its drift only warns here and gates the daily --ci run.
# Contract gaps (no KPIs, a source with no writer, …) warn while
# harness.efficacy.enforce is false — the shadow period.
echo "(p) agent inventory (_data/agents.yml, efficacy contract)"
if [[ -f "$ROOT/.github/scripts/dash-gen/agent_inventory.py" ]]; then
  if ! "$PY" -c 'import yaml' >/dev/null 2>&1; then
    warn "skipped (PyYAML unavailable)"
  else
    p_args=(--check)
    [[ $RUN_REMOTE -eq 1 ]] && p_args+=(--strict-fleet)
    p_out="$("$PY" "$ROOT/.github/scripts/dash-gen/dash_gen.py" agents "${p_args[@]}" 2>&1)"
    p_rc=$?
    p_bad=0
    while IFS= read -r line; do
      case "$line" in
        "  ✓ "*) ok "${line#  ✓ }" ;;
        "  ✗ "*) bad "${line#  ✗ }"; p_bad=1 ;;
        "  ! "*) warn "${line#  ! }" ;;
      esac
    done <<< "$p_out"
    if [[ $p_rc -ne 0 && $p_bad -eq 0 ]]; then
      bad "tools/dash agents --check exited ${p_rc}: $(printf '%s' "$p_out" | tail -1)"
    fi
  fi
else
  warn "skipped (agent_inventory.py absent)"
fi

# --- (q): hub pins resolve (FF-0037) -----------------------------------------
# A caller that pins bamr87/bamr87/.github/workflows/<file>@<ref> (or an
# action) at a ref without <file> fails at startup with no job, and its own
# repo says nothing about why: law-ai's CI on main was red that way from
# 2026-10-30, and the spec-driven kit carried the same pin (spec-gate.yml@v2
# before v2.1.0). The template half reads templates/ against this clone's v*
# tags — offline, no API call — so it runs on every PR; a tag the clone lacks
# is unverified, never broken. Warn only, by design: a pin waiting on a release
# must not turn the hub red, and tools/fanout.sh is the hard stop (it refuses
# --apply). The fleet half (--remote/--ci) reads the callers the daily harness
# scan resolved (_data/harness_registry.yml `hub_refs`), unread ones counted.
echo "(q) hub pins resolve (templates/ against the hub's tags)"
if [[ -f "$ROOT/.github/scripts/dash-gen/hub_refs.py" ]]; then
  # hub_refs.py marks each line ✓ (resolves), ✗ (broken) or ! (unverified);
  # here every one of them is at most a warning.
  q_report() {  # $1 = the tool's output; echoes 1 when it printed a marked line
    local line seen=0
    while IFS= read -r line; do
      case "$line" in
        "  ✓ "*) ok "${line#  ✓ }"; seen=1 ;;
        "  ✗ "*) warn "${line#  ✗ }"; seen=1 ;;
        "  ! "*) warn "${line#  ! }"; seen=1 ;;
      esac
    done <<< "$1"
    return $((1 - seen))
  }
  q_out="$("$PY" "$ROOT/.github/scripts/dash-gen/hub_refs.py" check --root "$ROOT" templates 2>&1)"
  q_rc=$?
  q_report "$q_out" || warn "hub_refs.py check exited ${q_rc}: $(printf '%s' "$q_out" | tail -1)"
  case $q_rc in
    1) warn "  a broken pin fans out as a startup failure: cut the release and move the major, or repin (docs/WORKFLOW-VERSIONING.md)" ;;
    3) warn "  unverified is not clean: git fetch --no-tags --depth=1 origin '+refs/tags/v*:refs/tags/v*'" ;;
  esac
  if [[ $RUN_REMOTE -eq 1 ]]; then
    qf_out="$("$PY" "$ROOT/.github/scripts/dash-gen/hub_refs.py" fleet 2>&1)"
    qf_rc=$?
    q_report "$qf_out" || warn "hub_refs.py fleet exited ${qf_rc}: $(printf '%s' "$qf_out" | tail -1)"
  fi
else
  warn "skipped (hub_refs.py absent)"
fi

# --- (r): the live expedite-sprint records (constitution § 27.7) -----------
# One committed record per sprint (_data/sprints/<slug>.yml, `sprint/v1`); the
# console's /sprints page renders them and nothing writes them but a pull
# request, so the pull request is where they are held to the standard: WIP 1,
# gate order, no secrets, labelled money, the circuit breaker (README there).
echo "(r) expedite-sprint records (_data/sprints/, sprint/v1)"
if [[ -f "$ROOT/tools/sprint_record.py" ]]; then
  if ! "$PY" -c 'import yaml' >/dev/null 2>&1; then
    warn "skipped (PyYAML unavailable)"
  else
    q_out="$("$PY" "$ROOT/tools/sprint_record.py" lint 2>&1)"
    q_rc=$?
    q_bad=0
    while IFS= read -r line; do
      case "$line" in
        "  ✗ "*) bad "${line#  ✗ }"; q_bad=1 ;;
        "  ! "*) warn "${line#  ! }" ;;
      esac
    done <<< "$q_out"
    if [[ $q_rc -eq 0 ]]; then
      ok "${q_out##*$'\n'}"
    elif [[ $q_bad -eq 0 ]]; then
      bad "tools/sprint_record.py lint exited ${q_rc}: $(printf '%s' "$q_out" | tail -1)"
    fi
  fi
else
  warn "skipped (tools/sprint_record.py absent)"
fi

# --- (s): the branch model (docs/BRANCHING.md, ADR 0015) --------------------
# The policy is data every surface reads (dash protect, the PR queue's naming),
# so a policy that no longer loads, or that asks for linear history, gates. The
# branch's own name only warns: it is fixed once the pull request is open.
echo "(s) branch model (_data/fleet.yml branches:)"
if [[ -f "$ROOT/tools/branch_policy.py" ]] && "$PY" -c 'import yaml' >/dev/null 2>&1; then
  s_branch="${GITHUB_HEAD_REF:-}"
  [[ -n "$s_branch" ]] || s_branch="$(git -C "$ROOT" symbolic-ref --quiet --short HEAD 2>/dev/null || true)"
  s_args=(classify --strict "${s_branch:-main}")
  [[ "${GITHUB_ACTIONS:-}" == "true" ]] && s_args+=(--github)
  s_rc=0
  s_out="$("$PY" "$ROOT/tools/branch_policy.py" "${s_args[@]}" 2>&1)" || s_rc=$?
  if [[ $s_rc -eq 0 ]]; then
    s_stages="$("$PY" "$ROOT/tools/branch_policy.py" stages 2>/dev/null | head -1 || true)"
    ok "policy loads; ${s_branch:-a detached HEAD} is $(printf '%s' "$s_out" | head -1 | cut -f2)${s_stages:+; ${s_stages}}"
  elif [[ $s_rc -eq 1 ]]; then
    printf '%s\n' "$s_out" | grep '^::warning' || true
    warn "${s_branch} matches no declared branch prefix (UPS-QA-35): use a work prefix, or declare the loop's in _data/fleet.yml branches:"
  else
    bad "$(printf '%s' "$s_out" | tail -1)"
  fi
else
  warn "skipped (tools/branch_policy.py or PyYAML unavailable)"
fi

echo "(t) pending fragments compile into a valid index (jev number verify)"
if [[ -f "$ROOT/tools/jev/number.py" ]] && "$PY" -c 'import yaml' >/dev/null 2>&1; then
  t_rc=0
  t_out="$(cd "$ROOT" && "$PY" -m tools.jev number verify 2>&1)" || t_rc=$?
  if [[ $t_rc -eq 0 ]]; then
    ok "$(printf '%s' "$t_out" | tail -1)"
  else
    printf '%s\n' "$t_out" | grep '^  error:' | sed 's/^  error:/    /' || true
    bad "a pending fragment would fail jev-number.yml on main — fix it here (docs/JEV.md)"
  fi
else
  warn "skipped (tools/jev/number.py or PyYAML unavailable)"
fi

echo "(u) settings models (_data/fleet.yml, schemas/settings/)"
if "$PY" -c 'import pydantic, yaml' >/dev/null 2>&1; then
  for u_cmd in "schema --check" validate; do
    u_rc=0
    # shellcheck disable=SC2086  # a subcommand and its flag
    u_out="$(cd "$ROOT" && env -u FLEET_HOME PYTHONPATH="$ROOT/tools" "$PY" -m fleetcore.settings $u_cmd 2>&1)" || u_rc=$?
    if [[ $u_rc -eq 0 ]]; then
      ok "$(printf '%s' "$u_out" | tail -1)"
    else
      printf '%s\n' "$u_out" | sed 's/^/    /'
      bad "settings: tools/dash config $u_cmd"
    fi
  done
else
  warn "skipped (pydantic unavailable: pip install -r .github/scripts/dash-gen/requirements.txt)"
fi

# --- (v): the agent-skills mirror (.agents/skills == .claude/skills) --------
# .claude/skills is the one skills root. .agents/skills is its mirror for agent
# hosts that read that path instead. A host's own migration once rewrote the
# copy ("Claude Code" to "Codex", `.claude/` to a path that does not exist) and
# nothing noticed for weeks (#1071), so the copy is held equal here. Tracked
# files only: a local __pycache__ or .DS_Store never fails it.
echo "(v) agent skills mirror (.agents/skills ← .claude/skills)"
if [[ -d "$ROOT/.agents/skills" ]]; then
  v_checked=0 v_drift=0
  while IFS= read -r v_rel; do
    [[ -n "$v_rel" ]] || continue
    v_checked=$((v_checked + 1))
    if ! cmp -s "$ROOT/.claude/skills/$v_rel" "$ROOT/.agents/skills/$v_rel"; then
      v_drift=$((v_drift + 1))
      if [[ $v_drift -le 5 ]]; then warn ".agents/skills/$v_rel is missing or differs from .claude/skills/$v_rel"; fi
    fi
  done < <(git -C "$ROOT" ls-files -- .claude/skills | sed 's|^\.claude/skills/||')
  while IFS= read -r v_rel; do
    [[ -n "$v_rel" ]] || continue
    if [[ ! -e "$ROOT/.claude/skills/$v_rel" ]]; then
      v_drift=$((v_drift + 1))
      if [[ $v_drift -le 5 ]]; then warn ".agents/skills/$v_rel has no source in .claude/skills"; fi
    fi
  done < <(git -C "$ROOT" ls-files -- .agents/skills | sed 's|^\.agents/skills/||')
  if [[ $v_drift -eq 0 ]]; then
    ok "all ${v_checked} skill files match their source"
  else
    bad "${v_drift} skill file(s) differ: edit .claude/skills, then: rsync -a --checksum --delete .claude/skills/ .agents/skills/"
  fi
else
  ok "no .agents/skills mirror to hold equal"
fi

# --- (w): the sprint freeze (constitution § 36.4, amendment flow-first) -----
# While _data/fleet.yml flow.freeze.until is in the future, a change adds no
# amendment proposal, scheduled workflow or registered agent. Judged against
# the pull request's base (origin/main locally); with no base to diff it skips.
echo "(w) sprint freeze (_data/fleet.yml flow.freeze)"
if [[ -f "$ROOT/tools/flow.py" ]] && "$PY" -c 'import yaml' >/dev/null 2>&1; then
  w_base="origin/${GITHUB_BASE_REF:-main}"
  if git -C "$ROOT" rev-parse --verify --quiet "$w_base" >/dev/null; then
    w_rc=0
    w_out="$("$PY" "$ROOT/tools/flow.py" freeze --base "$w_base" 2>&1)" || w_rc=$?
    if [[ $w_rc -eq 0 ]]; then
      ok "$(printf '%s' "$w_out" | tail -1)"
    else
      printf '%s\n' "$w_out" | sed '$d'
      bad "$(printf '%s' "$w_out" | tail -1) (docs/FLOW.md)"
    fi
  else
    warn "skipped (no $w_base to diff against)"
  fi
else
  warn "skipped (tools/flow.py or PyYAML unavailable)"
fi

# --- (x): the demo (constitution § 39) --------------------------------------
# The hub is held to its own demo: the manifest shows every foundation and every
# implemented feature, the record is of that manifest and from the sandbox, and
# each document drawn from it is current. Offline, and it records nothing. A
# number assigned on main and a feature newer than the record are notes.
echo "(x) the demo (docs/demo/demo.yml)"
if [[ -f "$ROOT/tools/demo.py" ]] && "$PY" -c 'import yaml' >/dev/null 2>&1; then
  x_rc=0
  x_out="$("$PY" "$ROOT/tools/demo.py" check "$ROOT" 2>&1)" || x_rc=$?
  if [[ $x_rc -eq 0 ]]; then
    ok "$(printf '%s' "$x_out" | grep '^demo: ' | head -1)"
    while IFS= read -r x_note; do [[ -n "$x_note" ]] && warn "$x_note"; done <<<"$(printf '%s' "$x_out" | sed -n 's/^  ! //p')"
  else
    printf '%s\n' "$x_out" | sed '$d'
    bad "$(printf '%s' "$x_out" | tail -1) (docs/DEMO.md)"
  fi
else
  warn "skipped (tools/demo.py or PyYAML unavailable)"
fi

# --- (c): internal links ---------------------------------------------------
if [[ $RUN_LINKS -eq 1 ]]; then
  echo "(c) internal link check"
  if command -v lychee >/dev/null && [[ -d "$ROOT/_site" ]]; then
    # --root-dir lets lychee resolve root-relative (/foo/) links against the built
    # site offline; without it every internal link errors as "provide a root dir".
    # Non-gating (warn): surfaced for visibility, but broken internal links don't
    # block the registry/README drift gate (re-promote to `bad` once links are clean).
    if lychee --offline --root-dir "$ROOT/_site" "$ROOT/_site" >/dev/null 2>&1; then ok "no broken internal links"; else warn "broken internal links (run: lychee --offline --root-dir _site _site)"; fi
  else
    warn "skipped (need lychee + built _site)"
  fi
fi

echo
if [[ "$MODE" == "report" ]]; then
  [[ $fail -eq 0 ]] && echo "No drift." || echo "${fail} drift issue(s) — informational (run 'tools/check-drift.sh' to gate)."
  exit 0
fi
[[ $fail -eq 0 ]] && { echo "✅ No drift."; exit 0; } || { echo "❌ ${fail} drift issue(s)."; exit 1; }
