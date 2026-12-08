"""`tools/dash config validate | schema | explain <key>` (ADR 0021, docs/SETTINGS.md).

  validate [--instance DIR | --file F] [--json]   every invalid value by its field path, and
                                                  every key no model knows (a warning)
  schema   [--check | --write]                    the JSON Schema the models describe: printed,
                                                  compared with the committed file, or written to it
  explain  <key> [--instance DIR] [--json]        one setting: value, where it came from, default,
                                                  what it accepts, where it is edited

Exit 0 ok, 1 a problem was found, 2 it could not run. Only `schema --write`
writes, and only schemas/settings/fleet.schema.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import schema
from .load import ABSENT, dig, load


def _validate(args) -> int:
    found = load(Path(args.instance).expanduser() if args.instance else None,
                 path=Path(args.file) if args.file else None).problems()
    errors = [p for p in found if p.level == "error"]
    if args.json:
        print(json.dumps({"ok": not errors, "problems": [vars(p) for p in found]}, indent=2))
        return 1 if errors else 0
    for p in found:
        print(f"  {'✗' if p.level == 'error' else '!'} {p}")
    warnings = f", {len(found) - len(errors)} unknown key(s)" if len(found) > len(errors) else ""
    print(f"settings: {len(errors)} problem(s){warnings}" if errors else f"settings: ok{warnings}")
    return 1 if errors else 0


def _schema(args) -> int:
    text = schema.render(schema.generate())
    rel = schema.SCHEMA_PATH.relative_to(schema.HUB)
    if args.write:
        schema.SCHEMA_PATH.write_text(text, encoding="utf-8")
        print(f"wrote {rel}")
    elif args.check:
        held = schema.SCHEMA_PATH.read_text(encoding="utf-8") if schema.SCHEMA_PATH.is_file() else ""
        if held != text:
            print(f"{rel} is stale: run tools/dash config schema --write")
            return 1
        print(f"{rel} matches the models")
    else:
        print(text, end="")
    return 0


def _accepts(node: dict) -> str:
    if node.get("enum"):
        return "one of " + ", ".join(map(str, node["enum"]))
    parts = [node.get("x-kind") or node.get("type") or "any value"]
    if "minimum" in node:
        parts.append(f"at least {node['minimum']}")
    if node.get("pattern"):
        parts.append(f"matching {node['pattern']}")
    return ", ".join(parts)


def _explain(args) -> int:
    s = load(Path(args.instance).expanduser() if args.instance else None)
    node, value = schema.find(args.key), dig(s.values, args.key)
    if node is None and value is ABSENT:
        print(f"{args.key}: fleet.yml does not set it and no model declares it", file=sys.stderr)
        return 1
    section = schema.find(args.key.split(".")[0]) or {}
    doc = {"key": args.key, "value": s.get(args.key), "source": s.source(args.key), "modelled": node is not None}
    if node is not None:
        doc |= {"default": node.get("default"), "accepts": _accepts(node), "help": node.get("description", ""),
                "edited_in": "the console or _data/fleet.yml" if node.get("x-edit") == "console" else "_data/fleet.yml",
                "docs": section.get("x-docs"), "fields": list(node.get("properties") or {})}
    if args.json:
        print(json.dumps(doc, indent=2, ensure_ascii=False, default=str))
        return 0
    if doc.get("help"):
        print(doc["help"])
    if doc.get("fields"):
        print(f"  fields     {', '.join(doc['fields'])}")
    else:
        print(f"  value      {json.dumps(doc['value'], ensure_ascii=False, default=str)}")
    print(f"  from       {doc['source'] or 'nothing sets it'}")
    if node is None:
        print("  model      none yet: this part of fleet.yml is not validated (docs/SETTINGS.md)")
        return 0
    if not doc["fields"]:
        print(f"  default    {json.dumps(doc['default'], ensure_ascii=False)}")
        print(f"  accepts    {doc['accepts']}")
    print(f"  edited in  {doc['edited_in']}")
    if doc["docs"]:
        print(f"  docs       {doc['docs']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dash config", description="The settings models of _data/fleet.yml (ADR 0021).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("validate", help="every invalid value, by its field path")
    where = p.add_mutually_exclusive_group()
    where.add_argument("--instance", help="an instance root (default: FLEET_HOME, else this checkout)")
    where.add_argument("--file", help="one fleet.yml, read as it is")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=_validate)
    p = sub.add_parser("schema", help="the JSON Schema the models describe")
    how = p.add_mutually_exclusive_group()
    how.add_argument("--check", action="store_true", help="fail when the committed schema is stale")
    how.add_argument("--write", action="store_true", help="write the committed schema")
    p.set_defaults(run=_schema)
    p = sub.add_parser("explain", help="one setting: value, source, default, what it accepts")
    p.add_argument("key", help="a dotted key, such as remediation.max_candidates")
    p.add_argument("--instance", help="an instance root (default: FLEET_HOME, else this checkout)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=_explain)
    args = ap.parse_args(argv)
    try:
        return args.run(args)
    except ModuleNotFoundError as e:
        if (e.name or "").split(".")[0] != "pydantic":
            raise
        print(f"dash config {args.cmd} needs pydantic: pip install -r .github/scripts/dash-gen/requirements.txt", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
