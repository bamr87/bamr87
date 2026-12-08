"""
core_config — the console's editor for _data/fleet.yml: a section of core's
logic, in its own file.

  CONFIG     a comment-preserving editor for _data/fleet.yml (ruamel
             round-trip), limited to the declared knobs of CONFIG_SECTIONS and
             spliced back one top-level block at a time so the diff covers only
             what the form touched. It edits the working tree and shows the git
             diff; the commit stays with the human — git is the database and
             the review gate, here as everywhere else in the dash.

core.py loads this module at its end and re-exports every name in it, so callers
keep writing `core.<name>`. What core owns (its paths, constants and helpers, the
OPS table, and every name a test or tools/evals.py rebinds) is read here as
`core.<name>` at the moment of the call, never copied, so rebinding one on core
reaches this code as it did when this was a section of core.py. To replace a
name DEFINED here, patch it on this module: this file calls its own names directly.
"""
from __future__ import annotations

import io
import math
import re
import sys
from pathlib import Path

if "core" not in sys.modules:  # the order is a rule, not luck: core loads this module at its end
    raise ImportError("core_config is a section of core: import core, which loads it and re-exports its names")
import core  # noqa: E402
from fleetcore import settings  # noqa: E402  (core put tools/ on the path)


# --------------------------------------------------------------------------- #
# CONFIG — comment-preserving edits to _data/fleet.yml
# --------------------------------------------------------------------------- #
# The contract is the control plane's own settings, so the console edits it the
# way the fleet edits anything else: an ALLOWLIST of declared knobs, validated
# by type, written back through a round trip that keeps every comment, and
# spliced so the diff covers only the blocks the form touched. Anything not
# listed here (structure, comments, the token contract, policy keys the file
# itself calls non-negotiable) stays a text-editor-and-PR change.
#
# The knobs are declared once, in tools/fleetcore/settings/models.py: a field is
# editable here only when its model marks it `x-edit: console` (ADR 0021). The
# list is read from the committed schema, so core still loads without pydantic.
CRON_RX, VERSION_RX, VALUE_RX = (re.compile(settings.PATTERNS[kind]) for kind in ("cron", "version", "value"))
SLUG_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/\-]{0,63}$")

# Sections of _data/fleet.yml the console may edit, in file order. Each field's
# path is relative to its section; the fully qualified key (`section.a.b`) is
# what the API accepts.
CONFIG_SECTIONS: list[dict] = settings.sections()

# fully qualified key → field spec
CONFIG_FIELDS: dict[str, dict] = {
    f"{section['key']}.{path}": spec
    for section in CONFIG_SECTIONS for path, spec in section["fields"].items()
}

# Back-compat: the harnesses-relative knobs the Contract API has always taken.
EDITABLE = {path: spec["kind"] for path, spec in
            next(s for s in CONFIG_SECTIONS if s["key"] == "harnesses")["fields"].items()}


def _dig(node, parts: list[str]):
    """Walk a dotted path, returning (parent, leaf, present)."""
    for part in parts[:-1]:
        if not isinstance(node, dict) or part not in node:
            return None, parts[-1], False
        node = node[part]
    if not isinstance(node, dict) or parts[-1] not in node:
        return None, parts[-1], False
    return node, parts[-1], True


def read_config(fleet_path: Path = core.DATA / "fleet.yml") -> dict:
    """Every editable knob with its current value — the Config tab's document.

    It reads the one file the editor writes, with no defaults laid under it."""
    fleet = settings.load(path=fleet_path).values
    sections = []
    for section in CONFIG_SECTIONS:
        block = fleet.get(section["key"])
        fields = []
        for path, spec in section["fields"].items():
            parent, leaf, present = _dig(block, path.split("."))
            fields.append({
                "path": path, "key": f"{section['key']}.{path}", "kind": spec["kind"],
                "help": spec["help"], "choices": spec["choices"],
                "value": parent[leaf] if present else None, "present": present,
            })
        sections.append({k: section[k] for k in ("key", "title", "blurb", "doc")} |
                        {"present": isinstance(block, dict), "fields": fields})
    return {"path": str(fleet_path.relative_to(core.REPO_ROOT)) if fleet_path.is_relative_to(core.REPO_ROOT)
            else str(fleet_path),
            "sections": sections, "editable": sorted(CONFIG_FIELDS)}


def read_contract(fleet_path: Path = core.DATA / "fleet.yml") -> dict:
    """The harnesses: block alone, in the shape the Contract API has always returned."""
    fleet = settings.load(path=fleet_path).values
    return {"harnesses": fleet.get("harnesses") or {}, "editable": sorted(EDITABLE)}


def _coerce(key: str, value):
    """Validate one value against its declared kind. `key` is fully qualified,
    or harnesses-relative (the Contract API's older shape)."""
    spec = CONFIG_FIELDS.get(key) or CONFIG_FIELDS.get(f"harnesses.{key}")
    if spec is None:
        raise ValueError(key)
    kind = spec["kind"]
    if kind == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true"
        raise ValueError(f"{key} must be true/false")
    if kind == "int":
        try:
            n = int(value)
        except (TypeError, ValueError):
            raise ValueError(f"{key} must be an integer")
        if n < 0:
            raise ValueError(f"{key} must be >= 0")
        return n
    if kind == "float":
        try:
            f = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{key} must be a number")
        if not math.isfinite(f):     # "inf" and "nan" parse; a .inf ceiling bounds nothing
            raise ValueError(f"{key} must be a finite number")
        if f < 0:
            raise ValueError(f"{key} must be >= 0")
        return int(f) if f.is_integer() else f
    if kind == "list":
        if isinstance(value, str):
            value = [v.strip() for v in value.split(",") if v.strip()]
        if not isinstance(value, list) or not all(isinstance(v, str) and core.NAME_RX.match(v) for v in value):
            raise ValueError(f"{key} must be a list of repo names")
        return _flow_seq(value)
    if kind == "choice":
        v = str(value).strip()
        if v not in (spec["choices"] or []):
            raise ValueError(f"{key} must be one of {spec['choices']}")
        return v
    if kind in ("cron", "version", "value", "slug"):
        v = str(value).strip()
        rx = {"cron": CRON_RX, "version": VERSION_RX, "value": VALUE_RX, "slug": SLUG_RX}[kind]
        if not rx.match(v):
            raise ValueError(f"{key} must match {rx.pattern}")
        return v
    raise ValueError(key)


def _flow_seq(items: list):
    """A list written inline (`exempt: [a, b]`), matching fleet.yml's own style.

    Not cosmetic: these keys carry a trailing `# comment`, and ruamel emits a
    BLOCK sequence's items after the comment paragraph that follows the key —
    so `exempt:` and its entries end up separated by the next section's
    comment. Still valid YAML, but it reads as though the comment owns the
    list. A flow sequence cannot be split from its key.
    """
    try:
        from ruamel.yaml.comments import CommentedSeq
    except ImportError:                       # pragma: no cover - plain list still works
        return items
    seq = CommentedSeq(items)
    seq.fa.set_flow_style()
    return seq


_AMBIGUOUS_SCALAR_RX = re.compile(
    r"^(-?\d+(\.\d+)?|true|false|yes|no|on|off|null|~)$", re.IGNORECASE)


def _styled(old, value: str):
    """Write a string back in the quoting style the file already used.

    `node: "20"` must not come back as `node: '20'` (a needless diff line) and a
    plain `FLEET_HUB: bamr87/bamr87` must not gain quotes it never had. A value
    YAML would read back as a number or a bool is quoted whatever the old style
    was — that is correctness, not cosmetics.
    """
    try:
        from ruamel.yaml.scalarstring import DoubleQuotedScalarString as DQ
        from ruamel.yaml.scalarstring import SingleQuotedScalarString as SQ
    except ImportError:                       # pragma: no cover
        return value
    if isinstance(old, DQ):
        return DQ(value)
    if isinstance(old, SQ):
        return SQ(value)
    return DQ(value) if _AMBIGUOUS_SCALAR_RX.match(value) else value


def update_config(changes: dict, fleet_path: Path = core.DATA / "fleet.yml") -> dict:
    """Apply validated changes to fleet.yml, preserving every comment (ruamel
    round-trip) and splicing back only the top-level blocks that changed.

    Keys are fully qualified (`remediation.max_candidates`); a bare key is read
    as harnesses-relative, which is what the older Contract API sends.
    """
    try:
        from ruamel.yaml import YAML
    except ImportError:
        raise RuntimeError("config editing needs ruamel.yaml (pip install ruamel.yaml)")
    resolved: dict[str, str] = {}
    for key in changes:
        if key in CONFIG_FIELDS:
            resolved[key] = key
        elif f"harnesses.{key}" in CONFIG_FIELDS:
            resolved[key] = f"harnesses.{key}"
        else:
            raise ValueError(f"not editable from the console: {key}")
    yml = YAML(typ="rt")
    yml.preserve_quotes = True
    yml.width = 4096
    # Match fleet.yml's own layout, or the round trip "fixes" the whole file:
    # ruamel's default puts a block sequence's dash at the parent's indent,
    # while this file indents it (`tokens:` / `  - name:`), so a one-field edit
    # came back as a 188-line reindent of every list in the document.
    yml.indent(mapping=2, sequence=4, offset=2)
    original = fleet_path.read_text()
    doc = yml.load(original)
    applied: dict[str, object] = {}
    touched: list[str] = []
    for key, full in resolved.items():
        coerced = _coerce(full, changes[key])
        parts = full.split(".")
        if parts[0] not in doc:
            raise ValueError(f"fleet.yml has no {parts[0]}: block")
        parent, leaf, present = _dig(doc[parts[0]], parts[1:])
        if not present:
            raise ValueError(f"fleet.yml {full} is not declared; add it by hand first")
        if isinstance(coerced, str):
            coerced = _styled(parent[leaf], coerced)
        if parent[leaf] != coerced:
            parent[leaf] = coerced
            applied[key] = str(coerced) if isinstance(coerced, str) else coerced
            if parts[0] not in touched:
                touched.append(parts[0])
    if applied:
        buf = io.StringIO()
        yml.dump(doc, buf)
        rewritten = buf.getvalue()
        text = original
        for block_key in touched:
            spliced = _splice_block(text, rewritten, block_key)
            if spliced is None:               # a shape we don't recognise
                text = rewritten
                break
            text = spliced
        fleet_path.write_text(text)
    rc, diff = core.run_quiet(["git", "diff", "--no-color", "--", str(fleet_path)])
    return {"applied": applied, "sections": touched, "diff": diff if rc == 0 else ""}


def update_contract(changes: dict, fleet_path: Path = core.DATA / "fleet.yml") -> dict:
    """The harnesses-scoped half of update_config (the Contract API's shape)."""
    unknown = sorted(k for k in changes if f"harnesses.{k}" not in CONFIG_FIELDS)
    if unknown:
        raise ValueError(f"not editable from the console: {', '.join(unknown)}")
    result = update_config({f"harnesses.{k}": v for k, v in changes.items()}, fleet_path)
    return {"applied": {k.split(".", 1)[1]: v for k, v in result["applied"].items()},
            "diff": result["diff"]}


def _top_level_block(text: str, key: str) -> tuple[int, int] | None:
    """Line span [start, end) of a top-level `key:` block, its comments included."""
    lines = text.splitlines(keepends=True)
    start = next((i for i, ln in enumerate(lines) if ln.startswith(f"{key}:")), None)
    if start is None:
        return None
    for i in range(start + 1, len(lines)):
        # the next top-level key ends the block; blanks and indented lines don't
        if lines[i][:1] not in (" ", "\t", "\n", "#") and lines[i].strip():
            return start, i
    return start, len(lines)


def _splice_block(original: str, rewritten: str, key: str) -> str | None:
    """Put only `key:`'s block from the rewritten document back into the original.

    Even correctly configured, a ruamel round trip renormalises things it was
    never asked to touch — here it re-joined two hand-wrapped `used_by:` flow
    lists in the read-only `tokens:` block. The console's promise is that saving
    shows you a diff you can read and commit, so the write is confined to the
    blocks the form edited; everything else stays byte-identical. Returns None
    when either document's shape isn't recognisable, so the caller can fall
    back to the whole round trip rather than guess.
    """
    a, b = _top_level_block(original, key), _top_level_block(rewritten, key)
    if not a or not b:
        return None
    src, dst = original.splitlines(keepends=True), rewritten.splitlines(keepends=True)
    return "".join(src[:a[0]] + dst[b[0]:b[1]] + src[a[1]:])
