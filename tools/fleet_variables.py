"""
fleet_variables — the pure half of the canonical repository variables.

`_data/fleet.yml` `variables:` declares which repository variables are canonical
and carries a fallback value for each; the hub's live variables hold the
authoritative value, and the weekly rotation carries the hub's value to the
fleet (docs/TOKEN-ROTATION.md). tools/fleet-config.py does the reading and the
writing through `gh`; this module holds what needs neither: the per-repo
exceptions (`variable_overrides:`), the comparison of the hub's live values with
the declared ones, and the text `sync`, `rotate` and the tracking issue print
about it. fleet-config.py re-exports every name here, so callers and tests keep
using `fleet_config.<name>`.

Moved out of fleet-config.py along this seam when the file reached its number in
_data/architecture.yml (docs/ARCHITECTURE.md). No network, no subprocess.
"""
from __future__ import annotations

UNKNOWN = "❔"  # the same mark fleet-config.py prints for "cannot see"


def variable_overrides(cfg: dict, repos: list[dict]) -> tuple[dict[str, dict[str, str]], list[str]]:
    """({nwo: {VAR: value}}, errors) from `variable_overrides:` in _data/fleet.yml.

    A per-repo exception to the canonical `variables:` block: the repo that keeps a fleet-wide
    switch off. Keys are a registry name or owner/name. An override may name only a canonical
    variable and a fleet repo, so a typo is an error the sync stops on, never a silent no-op, and
    a sync never writes a variable the contract does not declare. Both writers apply it: `sync`
    and the weekly rotation, which would otherwise put the canonical value back."""
    raw = cfg.get("variable_overrides") or {}
    canonical = cfg.get("variables") or {}
    if not isinstance(raw, dict):
        return {}, ["variable_overrides: must be a mapping of repo -> {VARIABLE: value}"]
    by_key = {}
    for r in repos:
        by_key[r["name"]] = r["nwo"]
        by_key[r["nwo"]] = r["nwo"]
    out: dict[str, dict[str, str]] = {}
    errors: list[str] = []
    for key, values in raw.items():
        nwo = by_key.get(str(key))
        if nwo is None:
            errors.append(f"variable_overrides: {key!r} is not a fleet repo")
            continue
        if not isinstance(values, dict) or not values:
            errors.append(f"variable_overrides.{key}: must map at least one VARIABLE to a value")
            continue
        unknown = sorted(str(k) for k in values if k not in canonical)
        if unknown:
            errors.append(f"variable_overrides.{key}: {', '.join(unknown)} not declared in variables:")
            continue
        out.setdefault(nwo, {}).update({str(k): str(v) for k, v in values.items()})
    return out, errors


def hub_disagreements(canonical: dict, live: dict | None,
                      hub_overrides: dict | None = None) -> dict[str, dict[str, str]]:
    """{NAME: {hub, declared}} for each canonical variable the hub holds at a value
    other than the one `variables:` declares.

    The hub's live value wins (`resolve_hub_variables`), and that rule stays. What
    it hid: a value changed in `variables:` changes nothing while the hub still
    holds the old one, and the weekly pass carries the hub's copy to the fleet.
    PR #971 declared the three PR review switches "true" on 2026-11-23, and five
    days later pr-ai-review.yml was still skipped on the hub's variable.

    A name the hub lacks is not a disagreement: the run already reports it as a
    fallback, and the weekly pass writes the declared value. An unreadable hub
    (`live` is None) reports nothing, because nothing is known. A name the hub's
    own `variable_overrides:` entry sets carries `hub_override`, so a report can
    say why the hub differs instead of naming a fix that cannot hold.
    """
    if live is None:
        return {}
    out: dict[str, dict[str, str]] = {}
    for name, declared in canonical.items():
        if name not in live or str(live[name]) == str(declared):
            continue
        row = {"hub": str(live[name]), "declared": str(declared)}
        if hub_overrides and name in hub_overrides:
            row["hub_override"] = str(hub_overrides[name])
        out[name] = row
    return out


def disagreement_lines(disagree: dict[str, dict[str, str]], hub_nwo: str) -> list[str]:
    """Plain-text lines naming each hub-vs-declared disagreement and the two ways out.
    `rotate` and `sync` print the same lines; the tracking issue uses `attention_lines`."""
    if not disagree:
        return []
    lines = [(f"{hub_nwo} holds {len(disagree)} canonical variable(s) at a value _data/fleet.yml "
              f"does not declare. The hub's value wins, so the weekly pass carries the hub's "
              f"value to the fleet:")]
    width = max(len(n) for n in disagree)
    for name in sorted(disagree):
        d = disagree[name]
        line = f"  {name:{width}}  hub {d['hub']!r}  declared {d['declared']!r}"
        if "hub_override" in d:
            line += "  (the hub's own variable_overrides: entry)"
        lines.append(line)
    if any("hub_override" not in d for d in disagree.values()):
        lines.append(f"To adopt the declared value: tools/dash config sync --repo {hub_nwo} --apply")
        lines.append("To keep the hub's value: change variables: in _data/fleet.yml to match it")
    if any("hub_override" in d for d in disagree.values()):
        lines.append("A hub override is carried to every repo by the weekly pass: drop it, or "
                     "declare its value fleet-wide")
    return [f"≠ {lines[0]}", *(f"  {line}" for line in lines[1:])]


def sync_hub_lines(canonical: dict, hub_live: dict | None, hub_overrides: dict | None,
                   hub_nwo: str, *, hub_in_run: bool, apply: bool) -> list[str]:
    """What `sync` says about the hub before it writes: the names the hub lacks,
    the names it holds at another value, and what this run does about them.

    `sync` writes the declared values, but the weekly rotation (`rotate_variables`)
    writes the hub's, so the hub decides what the fleet ends up with."""
    if hub_live is None:
        return [(f"{UNKNOWN} could not read {hub_nwo}'s variables, so this cannot tell whether the "
                 f"weekly rotation keeps these values: it carries the hub's value, not the declared one")]
    lines = []
    absent = sorted(k for k in canonical if k not in hub_live)
    if absent:
        lines.append(f"not yet on {hub_nwo}: {', '.join(absent)}. Workflows there read each as "
                     f"empty until the weekly rotation writes the declared value"
                     + ("" if hub_in_run else
                        f", or tools/dash config sync --repo {hub_nwo} --apply does it now"))
    disagree = hub_disagreements(canonical, hub_live, hub_overrides)
    lines += disagreement_lines(disagree, hub_nwo)
    fixable = sorted(k for k, d in disagree.items() if "hub_override" not in d)
    if fixable and hub_in_run:
        lines.append(f"This run {'writes' if apply else 'would write'} the declared "
                     f"{', '.join(fixable)} to {hub_nwo}, so the weekly rotation keeps "
                     f"{'it' if len(fixable) == 1 else 'them'}")
    elif fixable:
        lines.append(f"{hub_nwo} is not in this run: a repo set here to the declared "
                     f"{', '.join(fixable)} is set back to the hub's value by the next "
                     f"weekly rotation")
    return lines


def attention_lines(variables: dict | None) -> list[str]:
    """The tracking issue's Markdown section for a hub-vs-declared disagreement, from the
    ledger's `variables` entry; [] when there is none. Variables are not secret, so both
    values are shown."""
    disagree = (variables or {}).get("hub_disagrees_with_declared") or {}
    if not disagree:
        return []
    hub_nwo = str((variables or {}).get("source", "")).removeprefix("hub:") or "the hub"
    L = ["### Repository variables: the hub disagrees with `_data/fleet.yml`", "",
         ("The hub's live value wins, so the weekly pass brings the fleet into line with "
          "the hub, not with the declaration. A changed `variables:` value does nothing "
          "until the hub holds it. Decide which one is right:"), "",
         "| Variable | Hub | Declared |", "| --- | --- | --- |"]
    for name in sorted(disagree):
        d = disagree[name]
        note = " (the hub's own `variable_overrides:` entry)" if "hub_override" in d else ""
        L.append(f"| `{name}` | `{d['hub']}`{note} | `{d['declared']}` |")
    L += ["",
          (f"- **The declaration is right:** `tools/dash config sync --repo {hub_nwo} "
           f"--apply`, then `tools/dash config sync --apply` (or the next weekly run) "
           f"carries it to the fleet."),
          "- **The hub is right:** change `variables:` in `_data/fleet.yml` to match it.", ""]
    return L
