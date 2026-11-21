#!/usr/bin/env python3
"""
The fleet app shell the console's chrome runs on is bamr87.github.io's own copy.

tools/console/web/src/vendor/fleet-shell/ holds the stamped files of
<fleet-shell> (bamr87/bamr87.github.io assets/shell/) and the zer0 token file
they are styled with, byte for byte. Held here:

  * every file matches the SHA-256 its manifest (shell) or lock (tokens)
    records, and the manifest and lock are the ones recorded below, so an edit
    to a file and to its manifest together still fails;
  * every stamped file's first line names its kit and version and a checksum
    of the rest of the file, as `zer0-design check` reads it;
  * where the projects/bamr87.github.io submodule carries assets/shell/, the
    copy has not fallen behind it — change the shell there, then re-vendor;
  * the page uses it the way the shell's README asks: the pre-paint snippet as
    the first script in <head> (a file, never inline: script-src 'self'), the
    bashos skin, one <main id="main-content"> behind the skip link, and the
    console's colour mode kept under the shell's key.

Offline, no pytest:  python3 tools/console/test_fleet_shell.py
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
HUB = HERE.parent.parent
WEB = HERE / "web"
VENDOR = WEB / "src" / "vendor" / "fleet-shell"
UPSTREAM = HUB / "projects" / "bamr87.github.io" / "assets" / "shell"
# Re-vendoring is one change: copy the files, then record these two hashes (vendor/fleet-shell/README.md).
MANIFEST_SHA256 = "e1a251ce9c50e1822babb20a1fab7558d26a45a35279ed2ab593ae9df5f6ee5b"  # fleet-shell v0.1.0
LOCK_SHA256 = "409f86b4ee10140b022eb2ef63aded10d145dd8aaa4176b43f2eeaad15868ef2"  # zer0-tokens v0.2.0
FILES = ("fleet-shell.css", "fleet-shell.js", "fleet-shell-mode.js", "fleet-shell.d.ts", "zer0-tokens.css",
         "manifest.json", "zer0-design.lock.json")
STAMP = re.compile(rb"^/\*! (fleet-shell|zer0-tokens) v(\d+\.\d+\.\d+) \| ([\w.-]+) \| sha256:([0-9a-f]{64}) \|")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _json(name: str) -> dict:
    return json.loads((VENDOR / name).read_text(encoding="utf-8"))


def test_the_manifest_and_the_lock_are_the_recorded_ones():
    assert _sha(VENDOR / "manifest.json") == MANIFEST_SHA256, \
        "vendor/fleet-shell/manifest.json is not the recorded one — re-vendor from bamr87.github.io and update MANIFEST_SHA256"
    assert _sha(VENDOR / "zer0-design.lock.json") == LOCK_SHA256, \
        "vendor/fleet-shell/zer0-design.lock.json is not the recorded one — re-vendor and update LOCK_SHA256"


def test_every_file_matches_its_manifest_or_lock():
    manifest, lock = _json("manifest.json"), _json("zer0-design.lock.json")
    assert manifest["name"] == "fleet-shell" and lock["kit"] == "zer0-tokens"
    recorded = {**manifest["files"], **lock["files"]}
    assert set(recorded) == {"fleet-shell.css", "fleet-shell.js", "fleet-shell-mode.js", "fleet-shell.d.ts", "zer0-tokens.css"}, recorded
    for name, want in recorded.items():
        assert _sha(VENDOR / name) == want, \
            f"vendor/fleet-shell/{name} differs from its published copy — change it in bamr87.github.io shell/ (or zer0-mistakes packages/tokens), then re-vendor"
    extra = sorted(p.name for p in VENDOR.iterdir() if p.name not in FILES and p.name != "README.md")
    assert not extra, f"vendor/fleet-shell/ holds files the shell does not publish: {extra}"


def test_every_stamped_file_carries_its_kit_version_and_checksum():
    manifest, lock = _json("manifest.json"), _json("zer0-design.lock.json")
    for name in ("fleet-shell.css", "fleet-shell.js", "fleet-shell-mode.js", "fleet-shell.d.ts", "zer0-tokens.css"):
        first, _, rest = (VENDOR / name).read_bytes().partition(b"\n")
        m = STAMP.match(first)
        assert m, f"{name} has no kit stamp on its first line"
        kit, version, stamped_name, digest = (g.decode() for g in m.groups())
        assert stamped_name == name, f"{name} is stamped as {stamped_name}"
        assert version == (manifest["version"] if kit == "fleet-shell" else lock["version"]), f"{name} is {kit} v{version}"
        assert hashlib.sha256(rest).hexdigest() == digest, f"{name}: the body no longer matches its stamp — it was edited"


def test_the_copy_matches_the_submodule_when_it_is_checked_out():
    if not (UPSTREAM / "manifest.json").is_file():
        print("    (skipped: projects/bamr87.github.io is not checked out, or has no assets/shell/ yet)")
        return
    behind = [n for n in FILES if not (UPSTREAM / n).is_file() or _sha(UPSTREAM / n) != _sha(VENDOR / n)]
    assert not behind, f"bamr87.github.io assets/shell/ has moved on: {behind} — re-vendor (vendor/fleet-shell/README.md)"


def test_the_page_loads_the_shell_as_its_readme_asks():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    head = index[index.index("<head>"):index.index("</head>")]
    scripts = re.findall(r"<script\b[^>]*>", head)
    assert scripts and all("src=" in s for s in scripts), "no inline script in <head>: the policy is script-src 'self'"
    assert "color-mode-migrate.js" in scripts[0] and "fleet-shell-mode.js" in scripts[1], \
        "the old key is carried over, then the shell's pre-paint snippet runs, before any stylesheet"
    assert head.index("fleet-shell-mode.js") < head.index("theme.css"), "the mode is set before the first stylesheet"
    html = re.search(r"<html\b[^>]*>", index).group(0)
    assert 'data-theme-skin="bashos"' in html and 'data-color-mode-default="auto"' in html, html
    assert "data-color-mode-key" not in html, "the console keeps its colour mode under the shell's own key (theme)"
    vite = (WEB / "vite.config.ts").read_text(encoding="utf-8")
    assert "vendor/fleet-shell/fleet-shell-mode.js" in vite and "fileName: 'fleet-shell-mode.js'" in vite, \
        "the build writes the vendored pre-paint snippet beside the page, byte for byte"
    migrate = (WEB / "public" / "color-mode-migrate.js").read_text(encoding="utf-8")
    assert "'console_theme'" in migrate and "'theme'" in migrate and "try" in migrate
    main = (WEB / "src" / "main.tsx").read_text(encoding="utf-8")
    tokens, shell_css = main.index("vendor/fleet-shell/zer0-tokens.css"), main.index("vendor/fleet-shell/fleet-shell.css")
    assert main.index("@mantine/core/styles.css") < tokens < shell_css < main.index("./styles.css"), \
        "the tokens, then the shell's stylesheet, after Mantine's and before the console's base rules"
    assert "localStorageColorSchemeManager" not in main and "shellColorSchemeManager()" in main, \
        "Mantine follows the shell's colour mode; it keeps none of its own"


def test_the_console_mounts_one_shell_with_one_main():
    src = WEB / "src"
    wrapper = (src / "components" / "FleetShell.tsx").read_text(encoding="utf-8")
    assert "<fleet-shell" in wrapper and "vendor/fleet-shell/fleet-shell.js" in wrapper
    for cls in ("fleet-shell__skip", "fleet-shell__header", "fleet-shell__brand", "fleet-shell__nav", "fleet-shell__launcher",
                "fleet-shell__mode", "fleet-shell__menu", "fleet-shell__body", "fleet-shell__main", "fleet-shell__footer"):
        assert re.search(rf'["`]{cls}\b', wrapper), f"the wrapper renders no {cls}"
    assert 'href="#main-content"' in wrapper and 'id="main-content"' in wrapper
    assert "fleet-shell:launch" in wrapper and "launcherData" in wrapper, "the launcher reads the console's own document and opens apps in the portal"
    mains = [p for p in src.rglob("*.tsx") if "vendor" not in p.parts and re.search(r'id="main-content"', p.read_text(encoding="utf-8"))]
    assert {p.name for p in mains} <= {"FleetShell.tsx", "Shell.tsx"}, mains
    for path in src.rglob("*.tsx"):
        text = path.read_text(encoding="utf-8")
        assert "useMantineColorScheme" not in text or path.name == "FleetShell.tsx", \
            f"{path.name} sets the colour mode itself — the shell's switch is the one control"
        assert "ThemeToggle" not in text, f"{path.name} still renders the console's own toggle"
    bridge = (src / "assist" / "pageBridge.ts").read_text(encoding="utf-8")
    assert "'#main-content'" in bridge and "'#main'" not in bridge


def main() -> int:
    failures = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  ✓ {name}")
            except AssertionError as exc:
                failures += 1
                print(f"  ✗ {name}: {exc}")
    print(f"{'FAIL' if failures else 'OK'} — vendored fleet shell tests")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
