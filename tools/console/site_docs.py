#!/usr/bin/env python3
"""
site_docs — the public site's own documents: who the site is about, its
long-form pages, its posts, and the committed registries its portfolio pages
render.

One module, two consumers, so the two can never disagree: app.py serves these
documents live under /api/site and /api/data (the console's page shows the same
Home, Portfolio and Writing pages locally), and snapshot.py writes them as
static JSON for GitHub Pages.

Inputs, all committed:
  _data/profile.yml        identity (name, title, links, avatar), and under
                           `sites:` the other public builds of this console:
                           each entry is laid over `site:` for that build only
                           (site_settings; docs/CONSOLE-PAGES.md "Site builds")
  pages/profile/*.md       long-form pages — front matter: title, description,
                           order, icon; the body is Markdown, rendered by the page
  pages/posts/*.md         dated writing, YYYY-MM-DD-slug.md — front matter: title,
                           date, excerpt (or description), categories, tags,
                           draft, featured; `draft: true` is left out of the public
                           build, and `featured: true` makes a post the site's own
                           card among the featured writing on /blog.
                           A post is served at its bare slug, except a SERIES
                           entry and a slug two files share: those are served at
                           their dated stem (see _post_slugs)
  _data/<name>.yml|json    the registries named in PUBLIC_DATA, nothing else
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "tools") not in sys.path:  # tools/fleetcore, the core every surface shares
    sys.path.insert(0, str(REPO_ROOT / "tools"))
from fleetcore import instance as finstance  # noqa: E402
from fleetcore import yamlio  # noqa: E402

# The instance's identity, pages and registries (ADR 0011): FLEET_HOME, else
# this checkout. An instance without pages/ simply has no long-form pages.
INSTANCE = finstance.root()
DATA = INSTANCE / "_data"
PAGES = INSTANCE / "pages"

SLUG_RX = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")
POST_RX = re.compile(r"^(\d{4}-\d{2}-\d{2})-([a-z0-9][a-z0-9-]{0,80})\.md$")
# A post's slug may be its dated stem, YYYY-MM-DD-<slug>: eleven characters longer.
POST_SLUG_RX = re.compile(r"^[a-z0-9][a-z0-9-]{0,91}$")
# The series that repeat one slug by design: the weekly routine drafts a
# YYYY-MM-DD-chronicle.md for every active day (constitution § 23.2) and a
# YYYY-MM-DD-weekly-retro.md every week. Each entry is addressed by its dated
# stem from the first one on, so no entry's address moves when the next lands.
SERIES = frozenset({"chronicle", "weekly-retro"})
_FRONT_RX = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.S)

# The committed registries a page may read through /api/data/<name>. A name not
# listed here is refused: _data/ is public, but a page should depend on a
# registry on purpose, and the list is what the static build exports.
PUBLIC_DATA = {
    "projects": "projects.yml",
    "project_health": "project_health.yml",
    "roadmap": "roadmap.yml",
    "engagements": "engagements.yml",
    "features_index": "features_index.yml",
    "scripts": "scripts.yml",
    "skills": "skills.yml",
    "templates": "templates.yml",
    "docker": "docker.yml",
    "cv_portfolio": "cv_portfolio.json",
    "issue_pipeline": "issue_pipeline.yml",
    "deep_dive": "deep_dive.json",
    "actions_usage": "actions_usage.yml",
    "ai_usage": "ai_usage.yml",
    "conformance": "conformance.yml",
    # The writing index beside the posts on /blog (dash-gen writing_index.py).
    "writing": "writing.yml",
    # Roles, skills, services and FAQ behind the interactive profile pages.
    "career": "career.yml",
    # The hub's end-to-end demo, recorded in a sandbox (tools/demo.py, docs/DEMO.md).
    "demo": "demo.json",
}


def _load(path: Path):
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8")) if path.suffix == ".json" else yamlio.load(path)


def _plain(value):
    """YAML dates → ISO strings, so every document is JSON as-is."""
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _split(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    m = _FRONT_RX.match(text)
    if not m:
        return {}, text
    front = yamlio.parse(m.group(1)) or {}
    return (front if isinstance(front, dict) else {}), m.group(2).lstrip("\n")


# What `/` may be, and what the desktop may show an icon for.
FRONT_DOORS = ("home", "desktop")
DESKTOP_ICONS = ("apps", "repos")
SITE_KEY_RX = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
# A mark is a file of web/public/ named in an HTML attribute: a plain name only.
MARK_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.(svg|png)$")
PUBLIC = REPO_ROOT / "tools" / "console" / "web" / "public"


def site_settings(site: str | None = None) -> dict:
    """The `site:` block one build renders. With no key it is profile.yml's
    own `site:`, untouched. With a key it is that block with `sites.<key>` laid
    over it, checked: an unknown key, a front door or icon set that does not
    exist and a mark that is not a file of web/public/ are refused here, at
    build time, instead of becoming a page that half works."""
    raw = _load(DATA / "profile.yml") or {}
    base = dict(raw.get("site") or {})
    if not site:
        return _plain(base)
    sites = raw.get("sites") if isinstance(raw.get("sites"), dict) else {}
    if not SITE_KEY_RX.match(site) or not isinstance(sites.get(site), dict):
        raise KeyError(f"_data/profile.yml declares no site {site!r} (sites: {', '.join(sorted(sites)) or 'none'})")
    out = base | sites[site]
    out["key"] = site
    door = out.setdefault("front_door", "home")
    if door not in FRONT_DOORS:
        raise ValueError(f"sites.{site}.front_door is {door!r}; it is one of {', '.join(FRONT_DOORS)}")
    mark = out.get("mark")
    if mark is not None and not (isinstance(mark, str) and MARK_RX.match(mark) and (PUBLIC / mark).is_file()):
        raise ValueError(f"sites.{site}.mark {mark!r} is not an .svg or .png file in tools/console/web/public/")
    desk = out.get("desktop")
    if desk is not None:
        if not isinstance(desk, dict):
            raise ValueError(f"sites.{site}.desktop is a mapping (icons, pinned, welcome)")
        if desk.get("icons", "apps") not in DESKTOP_ICONS:
            raise ValueError(f"sites.{site}.desktop.icons is {desk.get('icons')!r}; it is one of {', '.join(DESKTOP_ICONS)}")
        pinned = desk.get("pinned", [])
        if not (isinstance(pinned, list) and all(isinstance(x, str) and x for x in pinned)):
            raise ValueError(f"sites.{site}.desktop.pinned is a list of registry ids")
    return _plain(out)


def profile(site: str | None = None) -> dict:
    """Who the site is about. `sites:` is build configuration, never part of
    the document: a build publishes its own `site:` block and no other's."""
    doc = dict(_load(DATA / "profile.yml") or {})
    doc.pop("sites", None)
    if site:
        doc["site"] = site_settings(site)
    return _plain(doc)


def build_env(site: str) -> dict[str, str]:
    """What build-pages.sh needs to know about a site before it builds the
    page: the front door and the mark are compiled into the page (the routes
    and the tab icon exist before any document is read); the address is the
    default SITE_URL, and the path it is served under is that address's path."""
    from urllib.parse import urlsplit

    s = site_settings(site)
    url = str(s.get("url") or "").rstrip("/")
    path = urlsplit(url).path.strip("/")
    return {"SITE_FRONT_DOOR": s["front_door"], "SITE_MARK": str(s.get("mark") or ""),
            "SITE_DEFAULT_URL": url, "SITE_DEFAULT_BASE": f"/{path}/" if path else "/"}


def _page_meta(path: Path, front: dict) -> dict:
    return {"slug": path.stem, "title": str(front.get("title") or path.stem.title()),
            "description": str(front.get("description") or ""), "order": int(front.get("order") or 99),
            "icon": str(front.get("icon") or "file-text")}


def pages() -> list[dict]:
    out = []
    for path in sorted((PAGES / "profile").glob("*.md")):
        if SLUG_RX.match(path.stem):
            out.append(_page_meta(path, _split(path)[0]))
    return sorted(out, key=lambda p: (p["order"], p["slug"]))


def page(slug: str) -> dict:
    if not SLUG_RX.match(slug or ""):
        raise ValueError("invalid page slug")
    path = PAGES / "profile" / f"{slug}.md"
    if not path.is_file():
        raise KeyError(slug)
    front, body = _split(path)
    return _page_meta(path, front) | {"markdown": body}


def _post_meta(path: Path, slug: str, front: dict, body: str) -> dict:
    m = POST_RX.match(path.name)
    date = str(_plain(front.get("date")) or m.group(1))[:10]
    # The weekly routine's posts carry `description:` (§ 23.2); `excerpt:` wins when both are set.
    excerpt = str(front.get("excerpt") or front.get("description") or "").strip()
    if not excerpt:
        para = next((p for p in body.split("\n\n") if p.strip() and not p.lstrip().startswith(("#", "```", "<"))), "")
        excerpt = re.sub(r"\s+", " ", re.sub(r"[*_`\[\]]|\(http[^)]*\)", "", para)).strip()[:280]
    return {"slug": slug, "date": date, "title": str(front.get("title") or m.group(2)),
            "excerpt": excerpt, "categories": [str(c) for c in front.get("categories") or []],
            "tags": [str(t) for t in front.get("tags") or []], "draft": bool(front.get("draft")),
            "featured": front.get("featured") is True, "words": len(body.split())}


def _post_files():
    for path in sorted((PAGES / "posts").glob("*.md"), reverse=True):
        if POST_RX.match(path.name):
            yield path


def _post_slugs() -> list[tuple[Path, str]]:
    """Each post file, newest first, with the slug it is served at.

    A one-off post keeps its bare slug (/blog/welcome). A SERIES entry, and
    every file of a bare slug that two files share, is served at its dated
    stem (/blog/2026-11-06-chronicle), so no post hides another. Drafts count
    here too, so a post has the same address on a console and on Pages."""
    files = [(path, POST_RX.match(path.name).group(2)) for path in _post_files()]
    shared: dict[str, int] = {}
    for _, name in files:
        shared[name] = shared.get(name, 0) + 1
    return [(path, path.stem if name in SERIES or shared[name] > 1 else name) for path, name in files]


def posts(include_drafts: bool = False) -> list[dict]:
    out = []
    for path, slug in _post_slugs():
        front, body = _split(path)
        meta = _post_meta(path, slug, front, body)
        if include_drafts or not meta["draft"]:
            out.append(meta)
    return out


def post(slug: str, include_drafts: bool = False) -> dict:
    if not POST_SLUG_RX.match(slug or ""):
        raise ValueError("invalid post slug")
    for path, served in _post_slugs():
        if served == slug:
            front, body = _split(path)
            meta = _post_meta(path, slug, front, body)
            if meta["draft"] and not include_drafts:
                break
            return meta | {"markdown": body}
    raise KeyError(slug)


def site_index(include_drafts: bool = False, site: str | None = None) -> dict:
    """Everything the shell needs to draw the Profile section and the Home page."""
    return {"profile": profile(site), "pages": pages(), "posts": posts(include_drafts)}


def data(name: str):
    if name not in PUBLIC_DATA:
        raise KeyError(name)
    return _plain(_load(DATA / PUBLIC_DATA[name]))


def main(argv: list[str] | None = None) -> int:
    """`site_docs.py build-env <site>`: that site's build settings as shell
    assignments, for build-pages.sh to eval. Values are quoted for the shell."""
    import shlex

    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2 or args[0] != "build-env":
        print("usage: site_docs.py build-env <site>", file=sys.stderr)
        return 2
    try:
        env = build_env(args[1])
    except (KeyError, ValueError) as exc:
        print(f"site_docs: {exc.args[0] if exc.args else exc}", file=sys.stderr)
        return 2
    for key, value in env.items():
        print(f"{key}={shlex.quote(value)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
