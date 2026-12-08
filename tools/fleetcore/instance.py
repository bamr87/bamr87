"""Two roots: where the framework is read from, and whose data it shows (ADR 0011 decision 1).

The **framework root** is this checkout: the tools, the standard, the kits.
The **instance root** is the control plane that owns a set of repos: its
registry, its settings overlay, its identity and its snapshots. `FLEET_HOME`
names it (identity.home()); with none, the instance is this checkout and
nothing changes.

A surface that shows an instance reads its data through `data_path()` /
`load()`:

  instance data     everything under `_data/` that is not framework data —
                    `projects.yml`, `profile.yml`, the committed snapshots.
                    Read from the instance ONLY: a file the instance does not
                    have is absent, never borrowed from this checkout, so one
                    owner's console cannot show another owner's fleet.
  framework data    the standard and the catalogs the framework ships
                    (FRAMEWORK_DATA): read from this checkout.
  settings          `_data/fleet.yml`: the framework's defaults with the
                    instance blocks removed, then the instance's own file laid
                    over them (decision 3, defaults plus an overlay). Until
                    phase P3 splits the file, the defaults are this checkout's
                    fleet.yml.

`check()` is how an instance and the framework stay aligned: it reports every
way the instance has drifted from the framework it pins — settings the
framework does not know, a registry row that is malformed or disagrees with the
framework's own row for the same repository, an identity that names no owner,
and a skeleton older than the framework's instance kit (`tools/dash upgrade`).
The instance runs it on a schedule through the reusable instance-check.yml, and
the framework's own tests run it on a freshly generated instance, so a change on
either side that breaks the other fails where it was made.

    python3 -m fleetcore.instance [show|check|json] [--instance DIR] [--strict]

Standard library + PyYAML. Read-only.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from . import identity as fid

FRAMEWORK = Path(__file__).resolve().parents[2]

# What the framework ships under _data/: read from this checkout whichever
# instance is shown. Anything not listed is the instance's.
FRAMEWORK_DATA = frozenset({
    "specs.yml", "standards.yml", "checks.yml", "health_thresholds.yml", "architecture.yml",
    "literal_owners.yml", "skills.yml", "scripts.yml", "templates.yml", "voices",
})

# The settings blocks that belong to an instance (decision 3: the hub, per-repo
# switches, nodes, content sites, API-key workspaces). Under another instance
# they come from its overlay only, never from this checkout's defaults.
OVERLAY_KEYS = ("hub", "switches", "nodes", "content", "api_keys", "variable_overrides", "image_overrides",
                "framework")   # `framework:` is the instance's pin (decision 4): never a default


def root(env: dict | None = None) -> Path:
    """The instance root: FLEET_HOME, else this checkout."""
    return fid.home(env if env is not None else os.environ).resolve()


def is_framework(inst: Path | None = None) -> bool:
    """True when the instance shown is this checkout itself (today's layout)."""
    return (inst or root()).resolve() == FRAMEWORK


def data_path(name: str, inst: Path | None = None) -> Path:
    """Where `_data/<name>` is read from for the instance shown."""
    inst = (inst or root()).resolve()
    first = name.split("/", 1)[0]
    base = FRAMEWORK if first in FRAMEWORK_DATA else inst
    return base / "_data" / name


def _yaml(path: Path) -> Any:
    if not path.is_file():
        return None
    import yaml
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None


def framework_defaults(fleet: Any) -> dict:
    """The half of the framework's fleet.yml that is a default: everything but the instance blocks."""
    return {k: v for k, v in fleet.items() if k not in OVERLAY_KEYS} if isinstance(fleet, dict) else {}


def merge(base: Any, over: Any) -> Any:
    """`over` laid on `base`, map by map. An empty key in `over` keeps what is under it."""
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for k, v in over.items():
            out[k] = merge(base.get(k), v) if k in base else v
        return out
    return over if over is not None else base


def settings(inst: Path | None = None) -> dict:
    """`_data/fleet.yml` as the instance sees it: defaults, then its overlay."""
    inst = (inst or root()).resolve()
    own = _yaml(inst / "_data" / "fleet.yml")
    own = own if isinstance(own, dict) else {}
    if is_framework(inst):
        return own
    return merge(framework_defaults(_yaml(FRAMEWORK / "_data" / "fleet.yml")), own)


def settings_for(data: Path, inst: Path) -> dict:
    """fleet.yml for a surface reading `data` while showing `inst`: merged when `data`
    is that instance's own `_data/`, the file as it is otherwise (this checkout, or
    a test that points a surface at a fixture directory)."""
    data, inst = Path(data), Path(inst).resolve()
    if is_framework(inst) or data.resolve() != inst / "_data":
        doc = _yaml(data / "fleet.yml")
        return doc if isinstance(doc, dict) else {}
    return settings(inst)


def load(name: str, inst: Path | None = None) -> Any:
    """One `_data/` document for the instance shown (fleet.yml merged)."""
    if name == "fleet.yml":
        return settings(inst)
    return _yaml(data_path(name, inst))


def identity(inst: Path | None = None) -> fid.Identity:
    """The instance's identity, from its merged settings (no environment fallback:
    a console shows the same answer wherever it runs, like graph.py)."""
    return fid.from_settings(settings(inst))


def describe(inst: Path | None = None) -> dict:
    """What a surface says about the instance it shows (`/api/instance`)."""
    inst = (inst or root()).resolve()
    ident = identity(inst)
    return {"schema": "fleet-instance/v1", "root": str(inst), "framework": str(FRAMEWORK),
            "is_framework": is_framework(inst), "identity": ident.as_dict(),
            "title": f"{ident.owner or 'fleet'} Harness Console"}


class OtherInstance(PermissionError):
    """An operation that would act on this checkout's fleet while a surface shows another instance."""


# The console operations (tools/console OPS ids) that act on the instance shown.
# One joins when the tool it runs honours FLEET_HOME / --instance (ADR 0011 P2);
# any other would read or write this checkout's fleet from another owner's console.
INSTANCE_OPS: frozenset[str] = frozenset()


def check_operation(op_id: str, inst: Path | None = None, allowed: frozenset[str] = INSTANCE_OPS) -> None:
    """Refuse `op_id` under another instance unless it acts on that instance."""
    inst = (inst or root()).resolve()
    if not is_framework(inst) and op_id not in allowed:
        raise OtherInstance(
            f"'{op_id}' runs tools that read this checkout's fleet, not the instance this console shows "
            f"({inst}); it joins once its tool honours FLEET_HOME (ADR 0011 P2)")


# --------------------------------------------------------------------------- #
# Alignment: how an instance has drifted from the framework it pins
# --------------------------------------------------------------------------- #
KIT_VERSION_FILE = Path("templates") / "instance" / "VERSION"
REGISTRY_REQUIRED = ("name", "repo_url", "category", "status")
# Fields compared between the instance's row and the framework's row for the
# same repository while both list it (a tenant moving to its own instance).
SHARED_FIELDS = ("description", "category", "status", "live_url", "branch")
LEVELS = ("error", "warn", "info")


def kit_version(framework: Path = FRAMEWORK) -> str:
    """The framework's instance kit version (`templates/instance/VERSION`), or ''."""
    doc = _yaml(framework / KIT_VERSION_FILE)
    return str((doc or {}).get("version") or "") if isinstance(doc, dict) else ""


def _semver(v: str) -> tuple[int, ...]:
    out = []
    for part in str(v).lstrip("v").split("."):
        try:
            out.append(int(part))
        except ValueError:
            break
    return tuple(out)


def _finding(level: str, code: str, message: str, path: str = "") -> dict:
    return {"level": level, "code": code, "message": message, "path": path}


def check(inst: Path | None = None, framework: Path = FRAMEWORK) -> list[dict]:
    """Every way the instance at `inst` has drifted from `framework`, most severe first.

    error  the instance is broken or ambiguous (no identity, a malformed row,
           a setting the framework does not know — a typo or a retired key)
    warn   it works but has drifted (an old skeleton, a row that disagrees with
           the framework's row for the same repository, no pin, no identity file)
    info   facts worth seeing in a review (repos listed but not owned)
    """
    inst = (inst or root()).resolve()
    framework = Path(framework).resolve()
    out: list[dict] = []
    own = _yaml(inst / "_data" / "fleet.yml")
    if not isinstance(own, dict):
        return [_finding("error", "settings-missing", "no _data/fleet.yml overlay (run `tools/dash init`)",
                         "_data/fleet.yml")]
    defaults = _yaml(framework / "_data" / "fleet.yml")
    known = set(defaults) if isinstance(defaults, dict) else set()
    for key in own:
        if key not in known and key not in OVERLAY_KEYS:
            out.append(_finding("error", "settings-unknown-key",
                                f"`{key}:` is not a setting the framework declares (a typo, or a key it retired)",
                                "_data/fleet.yml"))

    ident = fid.from_settings(settings(inst) if not is_framework(inst) else own)
    if not ident.repo:
        out.append(_finding("error", "identity-repo", "`hub.repo` is not set: the instance names no repository",
                            "_data/fleet.yml"))
    if not (own.get("hub") or {}).get("owners"):
        out.append(_finding("warn", "identity-owners",
                            "`hub.owners` is not set: only the owner of `hub.repo` is owned", "_data/fleet.yml"))
    if not (inst / "_data" / "profile.yml").is_file():
        out.append(_finding("warn", "identity-profile", "no _data/profile.yml: the console shows no name or links",
                            "_data/profile.yml"))

    pin = own.get("framework") if isinstance(own.get("framework"), dict) else {}
    if not is_framework(inst):
        if not pin.get("repo") or not pin.get("ref"):
            out.append(_finding("warn", "framework-pin", "`framework: {repo, ref}` is not set: the instance does "
                                "not say which framework version it is built for", "_data/fleet.yml"))
        have, want = str(pin.get("kit") or ""), kit_version(framework)
        if want and _semver(have) < _semver(want):
            out.append(_finding("warn", "kit-behind", f"skeleton from instance kit {have or 'none'}, the framework "
                                f"ships {want}: run `tools/dash upgrade --instance {inst}`", "_data/fleet.yml"))
        elif want and _semver(have) > _semver(want):
            out.append(_finding("warn", "kit-ahead", f"skeleton from instance kit {have}, newer than this framework's "
                                f"{want}: the framework checkout is behind the instance's pin", "_data/fleet.yml"))

    rows = _yaml(inst / "_data" / "projects.yml")
    if rows is None:
        out.append(_finding("error", "registry-missing", "no _data/projects.yml registry", "_data/projects.yml"))
        rows = []
    elif not isinstance(rows, list):
        out.append(_finding("error", "registry-shape", "_data/projects.yml is not a list", "_data/projects.yml"))
        rows = []
    seen: set[str] = set()
    theirs = {}
    if not is_framework(inst):
        fw_rows = _yaml(framework / "_data" / "projects.yml")
        for r in fw_rows if isinstance(fw_rows, list) else []:
            slug = _slug(r.get("repo_url")) if isinstance(r, dict) else ""
            if slug:
                theirs[slug] = r
    for i, row in enumerate(rows):
        where = f"_data/projects.yml[{i}]"
        if not isinstance(row, dict):
            out.append(_finding("error", "registry-shape", "a row is not a mapping", where))
            continue
        name = str(row.get("name") or "")
        missing = [k for k in REGISTRY_REQUIRED if not row.get(k)]
        if missing:
            out.append(_finding("error", "registry-row", f"{name or 'row'}: missing {', '.join(missing)}", where))
        if name in seen:
            out.append(_finding("error", "registry-duplicate", f"{name}: listed twice", where))
        seen.add(name)
        slug = _slug(row.get("repo_url"))
        if slug and not ident.owned(slug):
            out.append(_finding("info", "registry-external", f"{name}: {slug} is listed but not owned "
                                "(read-only to this instance)", where))
        other = theirs.get(slug)
        if other:
            diff = [f for f in SHARED_FIELDS if (row.get(f) or None) != (other.get(f) or None)]
            if diff:
                out.append(_finding("warn", "registry-diverged", f"{name}: {', '.join(diff)} differ from the "
                                    "framework's row for the same repository", where))
    return sorted(out, key=lambda f: (LEVELS.index(f["level"]), f["code"], f["path"]))


def _slug(url) -> str:
    """`owner/name` (lower-cased) of a GitHub address, or ''."""
    s = str(url or "").strip().rstrip("/").removesuffix(".git")
    for prefix in ("https://github.com/", "http://github.com/", "git@github.com:"):
        if s.lower().startswith(prefix):
            parts = s[len(prefix):].split("/")
            return f"{parts[0]}/{parts[1]}".lower() if len(parts) >= 2 and parts[0] and parts[1] else ""
    return ""


def main(argv: list[str] | None = None) -> int:
    import argparse
    import json
    ap = argparse.ArgumentParser(prog="dash instance", description="Which instance a surface shows, and how it has "
                                 "drifted from the framework (ADR 0011).")
    ap.add_argument("cmd", nargs="?", default="show", choices=("show", "check", "json"))
    ap.add_argument("--instance", default=None, help="the instance root (default: FLEET_HOME, else this checkout)")
    ap.add_argument("--strict", action="store_true", help="check: warnings fail too (exit 1)")
    a = ap.parse_args(argv)
    inst = Path(a.instance).expanduser().resolve() if a.instance else root()
    if a.cmd == "show":
        d = describe(inst)
        for k in ("title", "root", "framework", "is_framework"):
            print(f"{k}={d[k]}")
        for k, v in d["identity"].items():
            print(f"identity.{k}={' '.join(v) if isinstance(v, list) else v}")
        print(f"kit={(settings(inst).get('framework') or {}).get('kit', '')} (framework ships {kit_version()})")
        return 0
    findings = check(inst)
    if a.cmd == "json":
        print(json.dumps({"schema": "fleet-instance-check/v1", **describe(inst), "findings": findings}, indent=2))
    else:
        for f in findings:
            print(f"{f['level']:5}  {f['code']:22} {f['message']}" + (f"  ({f['path']})" if f["path"] else ""))
        counts = {lv: sum(f["level"] == lv for f in findings) for lv in LEVELS}
        print(f"instance check: {inst} — {counts['error']} error(s), {counts['warn']} warning(s), "
              f"{counts['info']} note(s)")
    failing = ("error", "warn") if a.strict else ("error",)
    return 1 if any(f["level"] in failing for f in findings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
