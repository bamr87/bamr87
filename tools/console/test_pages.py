#!/usr/bin/env python3
"""
test_pages — the console's PUBLIC face: the static snapshot published to
GitHub Pages (snapshot.py), the site documents both faces serve (site_docs.py),
and the door a public page uses to reach a running console (app.py,
remote_page).

What these hold, in order of how badly breaking them would hurt:

  * the snapshot never publishes the lake, a local path, a credential's
    presence, a local service's probe, or a draft;
  * a page on the Pages origin reaches a console only while the console
    requires its token;
  * every route the app declares gets a page of its own in the build (a deep
    link answers 200), and every retired Jekyll URL still lands somewhere;
  * a site build (CONSOLE_SITE) takes its identity and its front door from
    _data/profile.yml, and the default site is what it was without one.

Dependency-light like test_console.py: no pytest; run `python3
tools/console/test_pages.py`. The FastAPI checks skip without fastapi.
"""
from __future__ import annotations

import contextlib
import html
import json
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Never the live console's job dir: importing `app` builds its JobManager,
# which loads (and re-saves) the history it finds. Run inside the console
# container — the console's own Tests job does — that was the RUNNING
# console's index. core reads this at import, so it is set before any import.
os.environ["DASH_CONSOLE_JOBS"] = tempfile.mkdtemp(prefix="console-test-jobs-")
# Nor the checkout's page audit (.fleet/assist/): a test's page commands are not what a person did.
os.environ["DASH_CONSOLE_PAGE_AUDIT"] = str(Path(os.environ["DASH_CONSOLE_JOBS"]) / "assist" / "page-audit.jsonl")

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import snapshot  # noqa: E402  (first: it points core at an empty lake)
import site_docs  # noqa: E402
from demo_sandbox import WORK as SANDBOX  # noqa: E402

WEB = HERE / "web" / "src"
_DOCS: dict | None = None


def docs() -> dict:
    global _DOCS
    if _DOCS is None:
        _DOCS = snapshot.documents()
    return _DOCS


def _is_hub_doc(key: str) -> bool:
    """A document of the Docs page that is committed text, or derived from it whole (the index's summaries, a
    module's docstrings): the HTTP reference is generated here, so it stays under every check."""
    return key == "docs" or (key.startswith("docs/") and not key.startswith("docs/api/http"))


def test_the_snapshot_publishes_nothing_local():
    # The hub's documents are the committed text and nothing else
    # (test_the_hub_docs_are_the_committed_text), and that text may name a
    # maintainer's path on purpose (docs/FORGE-HOST.md), so the path checks
    # read every other document. The credential check reads all of them.
    root = str(snapshot.core.REPO_ROOT)
    # The demo's recording names the sandbox's own clone, and while it is being recorded this test runs in that
    # clone, so there "this machine's path" is not a leak. Anywhere else the recording is checked like the rest.
    own = {"data/demo"} if root == str(SANDBOX) else set()
    blob = json.dumps({k: v for k, v in docs().items() if not _is_hub_doc(k) and k not in own}, default=str)
    assert root not in blob, "an absolute path of the build machine is in the snapshot"
    assert str(Path.home()) not in blob, "the build machine's home directory is in the snapshot"
    everything = json.dumps(docs(), default=str)
    assert not re.search(r"\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-ant-[A-Za-z0-9\-_]{20,})", everything), \
        "something token-shaped is in the snapshot"
    # Credentials are a console's business: not even their presence is written.
    assert "auth" not in docs(), "the auth document must not be published"
    # The decision index is read with the operator's token and can hold a private repo's titles.
    assert "decisions" not in docs(), "the decision queue must not be published"
    # So are GitHub Projects (gh_projects.py): the page has a route, the snapshot no document.
    assert not [k for k in docs() if k.startswith("gh-projects")], "GitHub Projects must not be published"
    assert "gh-projects" in snapshot.STATIC_ROUTES and "localOnly('GitHub Projects')" in (WEB / "api" / "static.ts").read_text()
    # And the loop switches (switches.py): live variables read with the operator's token, flipped only on a console.
    assert not [k for k in docs() if k.startswith("switches")], "the loop switches must not be published"
    assert "switches" in snapshot.STATIC_ROUTES and "localOnly('Loop switches')" in (WEB / "api" / "static.ts").read_text()
    assert docs()["capabilities"]["env_tokens"] == {} and docs()["capabilities"]["mode"] == "snapshot"


def test_the_hub_docs_are_the_committed_text():
    """The Docs page publishes every piece of the hub's technical documentation:
    the index, then one document per address. A written one's Markdown is the
    file's own text (front matter dropped) and its other fields are the
    catalogue's, so the build adds nothing a checkout does not already hold; the
    API reference is generated, under api/, and says so."""
    import hub_docs

    d = docs()
    index = d["docs"]
    assert index["schema"] == "hub-docs/v1" and index["count"] >= 500
    listed = [m for g in index["groups"] for m in g["docs"]]
    assert len(listed) == index["count"] and len({m["address"] for m in listed}) == len(listed)
    addresses = {m["address"] for m in listed}
    assert {"AGENTS", "CONTRIBUTING", "docs/README", "docs/constitution", "docs/CONSOLE-PAGES", "docs/adr/README",
            "tools/console/README", "templates/verify/README", "_github/workflows/README", "_claude/README", "test/verify/README"} <= addresses
    assert not addresses & {"README", "CLAUDE"}, "the profile README and the CLAUDE.md import are not documents"
    assert not [a for a in addresses if a.startswith(("pages/", "_reports/", "projects/")) or a.endswith(".template")], \
        "the site's pages, the daily reports, a submodule or a kit's stub was listed"
    sections = [s["name"] for s in index["sections"]]
    assert sections == list(hub_docs.SECTIONS) and {g["section"] for g in index["groups"]} <= set(sections)
    assert all(s["count"] for s in index["sections"] if s["name"] != "API reference"), index["sections"]
    assert index["groups"][0]["dir"] == "" and index["groups"][1]["dir"] == "docs/"
    published = sorted(k[len("docs/"):] for k in d if k.startswith("docs/"))
    assert published == sorted(addresses), "a document of the index has no file of its own, or a file no row"
    written = 0
    for addr in sorted(addresses):
        doc = d[f"docs/{addr}"]
        if addr.startswith("api/"):
            assert doc["section"] == "API reference" and ("html" in doc) == (doc["format"] == "html")
            assert doc["format"] == "html" or doc["markdown"].startswith("<!-- GENERATED"), f"{addr}: a generated page that does not say so"
            continue
        written += 1
        path = snapshot.core.REPO_ROOT / doc["path"]
        assert doc["address"] == addr and hub_docs.address(doc["path"]) == addr and doc["path"].endswith(".md")
        assert set(doc) == {"schema", "repo", "path", "address", "dir", "title", "summary", "words", "markdown", "format", "section"}, sorted(doc)
        text = path.read_text(encoding="utf-8")
        assert doc["markdown"] in text and text.rstrip().endswith(doc["markdown"].rstrip()), f"{addr}: not the committed text"
    assert written >= 500
    ref = index["reference"]
    assert ref["python"]["present"] == any(a.startswith("api/python") for a in addresses), ref
    assert ref["http"]["present"] == ("api/http" in addresses), ref


def test_a_document_is_served_by_address_only():
    import hub_docs
    for bad in ("../fleet", "docs/../AGENTS", "/etc/passwd", "", "docs/a b"):
        try:
            hub_docs.document(bad)
        except ValueError:
            continue
        raise AssertionError(f"document({bad!r}) was not refused as an address")
    for absent in ("README", "CLAUDE", "docs/no-such-document", "_data/fleet", "pages/profile/about", "_reports/README",
                   "_github/ISSUE_TEMPLATE/custom", "templates/sdlc/AGENTS.template", "api/python/nope"):
        try:
            hub_docs.document(absent)
        except KeyError:
            continue
        raise AssertionError(f"document({absent!r}) is not in the catalogue and was served")
    assert hub_docs.document("docs/HARNESS-OPS.md")["address"] == "docs/HARNESS-OPS", "the .md spelling finds the same document"
    assert hub_docs.document(".github/workflows/README.md")["address"] == "_github/workflows/README", "the repository path finds it too"
    images = hub_docs.assets()
    assert images and all(p.rsplit(".", 1)[-1].lower() in {"png", "jpg", "jpeg", "gif", "svg", "webp"} for p in images)
    assert "tools/console/web/public/headshot.jpg" not in images, "an image no document shows is not served"
    assert hub_docs.asset_file(images[0]) is not None
    assert hub_docs.asset_file("docs/HARNESS-OPS.md") is None and hub_docs.asset_file("../README.md") is None
    assert hub_docs.asset_file("docs/../tools/console/web/public/favicon.svg") is None


def test_the_lake_and_local_planes_are_absent_whatever_this_machine_holds():
    d = docs()
    assert d["lake"]["present"] is False and d["lake/runs"] == [] and d["lake/lines"] == []
    assert d["lake/review"]["present"] is False
    assert d["observability"]["present"] is False and d["observability"]["planes"] == {}
    assert d["fleet/docker"]["containers"] == [] and d["index/coverage"]["projects"] == []
    assert d["tui/status"]["available"] is False
    # The Nodes page gets the committed placement model and nothing this machine
    # measured: no reachability, capacity, containers or drift, and it says so.
    nodes = d["nodes"]
    assert nodes["schema"] == "fleet-nodes/v1" and nodes["probed"] is False
    assert nodes["drift"] is None and nodes["drift_read"] == [], "drift is not read here, never a measured zero"
    assert nodes["nodes"] and {n["status"] for n in nodes["nodes"]} <= {"off", "unprobed"}, nodes["nodes"]
    assert all(n["reachable"] is None and n["capacity"] is None and n["containers"] is None and n["docker_error"] is None
               for n in nodes["nodes"])
    assert all(r["now"] == [] for r in nodes["services"]), "a running container leaked into the published plan"
    for key, doc in d.items():
        if key.startswith("project/"):
            assert doc["lake_runs"] == [] and doc["lake_lines"] == [], f"{key} carries lake rows"


def test_drafts_stay_out_of_the_public_build():
    every = site_docs.posts(include_drafts=True)
    public = {p["slug"] for p in docs()["site"]["posts"]}
    for p in every:
        if p["draft"]:
            assert p["slug"] not in public and f"site/post/{p['slug']}" not in docs(), p["slug"]
        else:
            assert p["slug"] in public, p["slug"]


def _post(title: str, day: str, *, draft: bool = False, **front: str) -> str:
    """A post the way the weekly routine writes one: description, no excerpt (§ 23.2)."""
    lines = [f"title: '{title}'", f"date: {day}", *(f"{k}: {v}" for k, v in front.items()), "categories: [chronicle]"]
    return "---\n" + "\n".join(lines + (["draft: true"] if draft else [])) + "\n---\n\nThe body of " + title + ".\n"


# Two days of the § 23 chronicle series, a draft third, the week's retro, a
# one-off post, and a bare slug two one-off posts share.
SERIES_FIXTURE = {
    "2026-11-05-chronicle.md": _post("Fleet chronicle: 2026-11-05", "2026-11-05", description="4 commits across 2 repos."),
    "2026-11-06-chronicle.md": _post("Fleet chronicle: 2026-11-06", "2026-11-06", description="9 commits across 3 repos."),
    "2026-11-07-chronicle.md": _post("Fleet chronicle: 2026-11-07", "2026-11-07", draft=True, description="1 commit."),
    "2026-11-08-weekly-retro.md": _post("Weekly retro", "2026-11-08", description="14 commits across 3 repos."),
    "2026-06-05-welcome.md": _post("Welcome", "2026-06-05", excerpt="The excerpt wins.", description="Not this."),
    "2026-01-02-notes.md": _post("Notes, January", "2026-01-02"),
    "2026-02-03-notes.md": _post("Notes, February", "2026-02-03"),
}


@contextlib.contextmanager
def posts_dir(files: dict[str, str]):
    """site_docs reading a scratch pages/ tree instead of the hub's."""
    saved = site_docs.PAGES
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "posts").mkdir()
        for name, text in files.items():
            (Path(tmp) / "posts" / name).write_text(text, encoding="utf-8")
        site_docs.PAGES = Path(tmp)
        try:
            yield
        finally:
            site_docs.PAGES = saved


def test_every_post_has_an_address_of_its_own():
    """A series repeats one slug every day, so it is addressed by its dated
    stem; a one-off post keeps its bare slug, unless another file shares it."""
    with posts_dir(SERIES_FIXTURE):
        every = site_docs.posts(include_drafts=True)
        slugs = [p["slug"] for p in every]
        assert len(slugs) == len(set(slugs)) == len(SERIES_FIXTURE), f"two posts share an address: {slugs}"
        assert set(slugs) == {"2026-11-05-chronicle", "2026-11-06-chronicle", "2026-11-07-chronicle",
                              "2026-11-08-weekly-retro", "welcome", "2026-01-02-notes", "2026-02-03-notes"}, slugs
        for meta in every:
            one = site_docs.post(meta["slug"], include_drafts=True)
            assert one["slug"] == meta["slug"] and one["title"] == meta["title"], meta["slug"]
            assert one["markdown"].startswith(f"The body of {meta['title']}."), meta["slug"]
        by = {p["slug"]: p for p in every}
        assert by["2026-11-06-chronicle"]["excerpt"] == "9 commits across 3 repos.", "description is the excerpt"
        assert by["welcome"]["excerpt"] == "The excerpt wins."
        assert by["2026-01-02-notes"]["excerpt"] == "The body of Notes, January.", "no front matter: the first paragraph"
        for gone in ("chronicle", "weekly-retro", "notes"):
            try:
                site_docs.post(gone, include_drafts=True)
            except KeyError:
                continue
            raise AssertionError(f"the bare slug {gone!r} still resolves to one of several posts")
        try:
            site_docs.post("2026-11-07-chronicle")
        except KeyError:
            pass
        else:
            raise AssertionError("a draft resolved without include_drafts")


def test_a_published_series_entry_is_built_once():
    """Each published entry: one snapshot document, one /blog/<slug> page,
    one feed entry. Under one shared slug they overwrote each other."""
    with posts_dir(SERIES_FIXTURE):
        site = snapshot.site_documents()
    public = [p["slug"] for p in site["site"]["posts"]]
    assert "2026-11-07-chronicle" not in public and "site/post/2026-11-07-chronicle" not in site, "a draft was built"
    assert sorted(k for k in site if k.startswith("site/post/")) == sorted(f"site/post/{s}" for s in public)
    assert len(public) == len(SERIES_FIXTURE) - 1
    base = {k: v for k, v in docs().items() if k != "site" and not k.startswith(("site/post/", "site/page/"))}
    routes = snapshot.routes(base | site)
    blog = sorted(k.removeprefix("blog/") for k in routes if k.startswith("blog/"))
    assert blog == sorted(public), f"routes {blog} ≠ published posts {public}"
    assert routes["blog/2026-11-06-chronicle"] == ("Fleet chronicle: 2026-11-06", "9 commits across 3 repos.")
    feed = snapshot._feed(site["site"]["posts"], {"title": "t", "url": "https://example.test", "feed": "f"}, "now")
    for slug in public:
        assert feed.count(f"<id>https://example.test/blog/{slug}</id>") == 1, f"{slug} is not in feed.xml exactly once"
    assert feed.count("<entry>") == len(public)


def test_the_hub_posts_have_one_address_each():
    every = site_docs.posts(include_drafts=True)
    slugs = [p["slug"] for p in every]
    assert len(slugs) == len(set(slugs)), f"two posts in pages/posts/ share an address: {slugs}"
    for meta in every:
        assert site_docs.post(meta["slug"], include_drafts=True)["slug"] == meta["slug"], meta["slug"]


def test_one_fleet_view_per_sort_each_row_searchable():
    from fleetcore import fleet as fl
    for sort in fl.SORTS:
        view = docs()[f"fleet/{sort}"]
        assert view["rows"], sort
        assert all(isinstance(r.get("haystack"), str) and r["haystack"] for r in view["rows"]), \
            f"fleet/{sort}: the page filters on `haystack` (fleetcore's own predicate) — it must be on every row"


def test_the_launcher_is_published_as_addresses_with_a_page_per_app():
    """The public page lists every frontend and frames the live ones. What it
    publishes is the two registries joined — never what a port on the build
    machine answered — and each app's deep link is a page of its own."""
    doc = docs()["apps"]
    assert doc["schema"] == "fleet-launcher/v1" and doc["apps"], "no launcher in the snapshot"
    keys = {k for a in doc["apps"] for t in a["targets"] for k in t}
    # `host` is the registry's `compose` or `devenv`, not anything observed here
    assert keys <= {"id", "kind", "label", "url", "service", "port", "band", "start", "project", "host"}, f"unexpected target fields: {sorted(keys)}"
    assert {t["host"] for a in doc["apps"] for t in a["targets"] if t["kind"] == "local"} <= {"compose", "devenv"}
    routes = snapshot.routes(docs())
    for a in doc["apps"]:
        assert f"apps/{a['id']}" in routes, f"/apps/{a['id']} would 404 on Pages"
    assert routes["apps"][0] == "Apps"
    # The desktop's Fleet window lists every repo with the component it is owed.
    assert routes["desktop"][0] == "Desktop"
    assert doc["repos"] and doc["summary"]["repos"] == len(doc["repos"])
    assert {r["component"]["kind"] for r in doc["repos"]} <= {"own", "preview", "terminal", "generated"}
    # Every repo is an app with a page of its own, and none publishes its README:
    # a private repo's, checked out on the build machine, must never reach Pages.
    for r in doc["repos"]:
        assert f"apps/{r['id']}" in routes, f"/apps/{r['id']} would 404 on Pages"
    # (one repo is itself named README: its project document is not a README)
    assert not [k for k in docs() if k.endswith("/readme")], "a README is in the public snapshot"
    assert not any("markdown" in d for k, d in docs().items() if k.startswith("project/") and isinstance(d, dict))


def test_the_shell_keeps_its_keyboard_and_failure_contract():
    """What a reader without a mouse, or a page that breaks, depends on. The
    scenarios drive these in a browser; this holds them where no browser runs."""
    shell = (WEB / "components" / "Shell.tsx").read_text()
    assert "Skip to content" in shell and 'id="main"' in shell, "the skip link or its target is gone"
    assert shell.count("<ErrorBoundary resetKey={pathname}><Outlet /></ErrorBoundary>") == 2, \
        "both shell layouts must contain a page that throws"
    # the docked assistant has a boundary of its own: a dock that throws must not take the page with it
    assert shell.count("<ErrorBoundary") == 3 and '<ErrorBoundary resetKey="assist"><AssistDock /></ErrorBoundary>' in shell
    table = (WEB / "components" / "DataTable.tsx").read_text()
    assert "aria-sort=" in table and "<UnstyledButton" in table, "a sortable header must be a button that reports its sort"
    keys = (WEB / "components" / "GlobalKeys.tsx").read_text()
    assert "t?.closest(INTERACTIVE)" in keys, "Enter must stay with the focused control"
    assert "prefers-reduced-motion" in (WEB / "styles.css").read_text()
    ui = (WEB / "components" / "ui.tsx").read_text()
    assert "<Title order={1}" in ui, "PageHeader is each page's h1"


def test_every_app_route_has_a_page_in_the_build():
    """main.tsx's <Route path> table ↔ STATIC_ROUTES: a route the build does
    not know about is a deep link that answers 404 on Pages."""
    main = (WEB / "main.tsx").read_text()
    nav = (WEB / "nav.ts").read_text()
    paths = set(re.findall(r'<Route path="([^"*:]+)"', main))
    paths |= set(re.findall(r"'([a-z-]+)'", re.search(r"PROFILE_PAGES = \[([^\]]*)\]", nav).group(1)))
    # /home exists only where the desktop is the front door: it has its own table.
    missing = sorted(p for p in paths if p not in snapshot.STATIC_ROUTES and p not in snapshot.FRONT_DOOR_ROUTES and p != "auth")
    assert not missing, f"routes with no page in the static build: {missing} — add them to snapshot.STATIC_ROUTES"
    assert set(snapshot.FRONT_DOOR_ROUTES) <= paths, "FRONT_DOOR_ROUTES names a route main.tsx does not declare"
    assert not set(snapshot.FRONT_DOOR_ROUTES) & set(snapshot.STATIC_ROUTES), "a front-door route is also a default route"
    legacy_ts = (WEB / "lib" / "legacy.ts").read_text()
    legacy = set(re.findall(r"^\s+'?([a-z-]+)'?: '/", legacy_ts, re.M))
    assert legacy == set(snapshot.LEGACY_ROUTES), \
        f"legacy.ts and snapshot.LEGACY_ROUTES disagree: {sorted(legacy ^ set(snapshot.LEGACY_ROUTES))}"


def test_build_writes_a_page_per_route_and_the_feeds():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        (out / "index.html").write_text("<!doctype html><html><head><title>x</title></head><body></body></html>")
        manifest = snapshot.build(out, "/bamr87/", "https://example.test/bamr87")
        assert manifest["schema"] == "console-snapshot/v1" and manifest["documents"] >= 40
        for path in ("about/index.html", "portfolio/index.html", "harnesses/health/index.html", "triage/index.html",
                     "404.html", "sitemap.xml", "feed.xml", "robots.txt", "theme.css", ".nojekyll",
                     "snapshot/state.json", "snapshot/manifest.json", "snapshot/github/fleet.json",
                     "documentation/index.html", "documentation/docs/CONSOLE-PAGES/index.html", "docs/index.html",
                     "snapshot/docs.json", "snapshot/docs/docs/CONSOLE-PAGES.json", "snapshot/docs/AGENTS.json"):
            assert (out / path).exists(), path
        # The Docs page: a page per document with its own title, and every image a document shows.
        import hub_docs
        doc_page = (out / "documentation" / "docs" / "CONSOLE-PAGES" / "index.html").read_text()
        assert f"<title>{html.escape(hub_docs.document('docs/CONSOLE-PAGES')['title'])} · " in doc_page
        assert manifest["doc_assets"] == len(hub_docs.assets()) > 0
        for rel in hub_docs.assets():
            copy = out / "doc-assets" / hub_docs.asset_url_path(rel)
            assert copy.read_bytes() == (snapshot.core.REPO_ROOT / rel).read_bytes(), rel
        name = next(p["name"] for p in snapshot.core.load_yaml(snapshot.core.DATA / "projects.yml"))
        page = (out / "projects" / name / "index.html").read_text()
        assert f"<title>{name} · " in page and 'rel="canonical" href="https://example.test/bamr87/projects/' in page
        sitemap = (out / "sitemap.xml").read_text()
        assert "https://example.test/bamr87/portfolio" in sitemap and "/bamr87/triage<" not in sitemap
        assert not (out / "snapshot" / "auth.json").exists()
        # The default site: no site key, no /home page, the console's own mark.
        assert "site" not in manifest and not (out / "home").exists() and "/bamr87/home<" not in sitemap
        # The link card: the image the profile names ships in web/public/, every
        # page's og:image points at it, and a wide image gets the large card.
        ident = site_docs.profile().get("site") or {}
        if ident.get("image"):
            assert (HERE / "web" / "public" / ident["image"]).is_file(), f"site.image {ident['image']} not in web/public/"
            home = (out / "index.html").read_text()
            assert f'og:image" content="https://example.test/bamr87/{ident["image"]}"' in home
            assert 'twitter:card" content="summary_large_image"' in home
            assert f'name="description" content="{html.escape(" ".join(ident["description"].split()))}"' in home


@contextlib.contextmanager
def profile_file(text: str):
    """site_docs reading a scratch _data/profile.yml instead of the hub's."""
    saved = site_docs.DATA
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "profile.yml").write_text(text, encoding="utf-8")
        site_docs.DATA = Path(tmp)
        try:
            yield
        finally:
            site_docs.DATA = saved


def test_the_default_site_is_untouched_by_the_sites_it_declares():
    """`sites:` is build configuration. Without CONSOLE_SITE the site document
    is profile.yml's own `site:` block and nothing of any other site."""
    raw = site_docs._load(site_docs.DATA / "profile.yml")
    assert isinstance(raw.get("sites"), dict) and raw["sites"], "profile.yml declares no other site"
    prof = site_docs.profile()
    assert "sites" not in prof and prof["site"] == site_docs._plain(raw["site"]) == site_docs.site_settings()
    assert not {"key", "front_door", "mark", "desktop", "name"} & set(prof["site"]), "a site build's setting leaked into the default site"
    published = docs()["site"]["profile"]
    assert published == prof, "the snapshot's site document is not the default profile"
    blob = json.dumps(docs()["site"])
    for key, entry in raw["sites"].items():
        assert str(entry.get("title")) != str(raw["site"].get("title")), f"sites.{key} has the default site's title"
        assert str(entry["url"]) not in blob, f"sites.{key}'s address is in the default site document"
    assert not set(snapshot.FRONT_DOOR_ROUTES) & set(snapshot.routes(docs())), "the default build has a front-door page"
    # ...and with no site named, the build script's defaults are the ones it always had.
    script = (HERE / "build-pages.sh").read_text()
    assert 'BASE="${CONSOLE_BASE:-${SITE_DEFAULT_BASE:-/bamr87/}}"' in script
    assert 'SITE_URL="${SITE_URL:-${SITE_DEFAULT_URL:-https://bamr87.github.io/bamr87}}"' in script
    assert '${SITE:+--site "$SITE"}' in script and 'if [[ -n "$SITE" ]]; then' in script


def test_every_declared_site_is_valid_and_a_bad_one_is_refused():
    raw = site_docs._load(site_docs.DATA / "profile.yml")
    known = {r["id"] for r in docs()["apps"]["repos"]} | {a["id"] for a in docs()["apps"]["apps"]}
    for key in raw["sites"]:
        s = site_docs.site_settings(key)
        assert s["key"] == key and s["front_door"] in site_docs.FRONT_DOORS and s.get("title") and s.get("url")
        env = site_docs.build_env(key)
        assert env["SITE_FRONT_DOOR"] == s["front_door"] and env["SITE_DEFAULT_URL"] == s["url"].rstrip("/")
        assert env["SITE_DEFAULT_BASE"].startswith("/") and env["SITE_DEFAULT_BASE"].endswith("/")
        if s.get("mark"):
            assert (HERE / "web" / "public" / s["mark"]).is_file() and env["SITE_MARK"] == s["mark"]
        # A pinned id is a registry id: the desktop drops any other, so a typo would pin nothing.
        unknown = sorted(set((s.get("desktop") or {}).get("pinned") or []) - known)
        assert not unknown, f"sites.{key}.desktop.pinned names ids the registry does not declare: {unknown}"
        assert site_docs.profile(key)["site"] == s and "sites" not in site_docs.profile(key)
    base = "site: { title: t, url: 'https://example.test/x' }\nsites:\n  a:\n"
    cases = {
        "nope": (base + "    title: A\n", KeyError),
        "A": (base + "    title: A\n", KeyError),  # a key is lower-case: it is typed into a shell
        "a": (base + "    front_door: lobby\n", ValueError),
    }
    for key, (text, error) in cases.items():
        with profile_file(text):
            try:
                site_docs.site_settings(key)
            except error:
                continue
            raise AssertionError(f"site {key!r} was not refused: {text!r}")
    for bad in ("../../secret.svg", "nope.svg", "favicon.svg onload=x", "headshot.jpg"):
        with profile_file(base + f"    mark: '{bad}'\n"):
            try:
                site_docs.site_settings("a")
            except ValueError:
                continue
            raise AssertionError(f"mark {bad!r} was not refused")
    for bad in ("desktop: nope", "desktop: { icons: everything }", "desktop: { pinned: bash }"):
        with profile_file(base + f"    {bad}\n"):
            try:
                site_docs.site_settings("a")
            except ValueError:
                continue
            raise AssertionError(f"{bad!r} was not refused")
    with profile_file(base + "    title: A\n    front_door: desktop\n"):
        s = site_docs.site_settings("a")
        assert s["title"] == "A" and s["url"] == "https://example.test/x", "an entry is laid over site:, it does not replace it"
        assert site_docs.build_env("a")["SITE_DEFAULT_BASE"] == "/x/", "the base is the path of the site's address"
        assert site_docs.main(["build-env", "a"]) == 0 and site_docs.main(["build-env", "b"]) == 2


def test_a_site_build_names_itself_and_moves_home_behind_the_desktop():
    """A site whose front door is the desktop: `/` and every page carry that
    site's title and mark, the profile Home gets a page at /home, and the
    documents are the default build's but for the site document."""
    raw = site_docs._load(site_docs.DATA / "profile.yml")
    key = next((k for k, v in raw["sites"].items() if v.get("front_door") == "desktop"), None)
    assert key, "no declared site has the desktop as its front door"
    want = site_docs.site_settings(key)
    built = snapshot.site_documents(key)
    assert built["site"]["profile"]["site"] == want and "sites" not in built["site"]["profile"]
    assert {k: v for k, v in built.items() if k != "site"} == {k: v for k, v in snapshot.site_documents().items() if k != "site"}
    base = {k: v for k, v in docs().items() if k != "site"}
    routes = snapshot.routes(base | built)
    assert set(routes) - set(snapshot.routes(docs())) == set(snapshot.FRONT_DOOR_ROUTES), "a site build adds only the front-door pages"
    assert routes["home"][0] == "Profile" and site_docs.profile()["name"] in routes["home"][1]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        (out / "index.html").write_text("<!doctype html><html><head><title>x</title></head><body></body></html>")
        manifest = snapshot.build(out, "/", "https://example.test", site=key)
        assert manifest["site"] == key
        front = (out / "index.html").read_text()
        by = want.get("name") or site_docs.profile()["name"]
        assert f"<title>{html.escape(want['title'])} — {html.escape(by)}</title>" in front
        assert f'name="description" content="{html.escape(" ".join(want["description"].split()))}"' in front
        card = want.get("image") or want.get("mark")
        if card:
            assert f'og:image" content="https://example.test/{card}"' in front
        home = (out / "home" / "index.html").read_text()
        assert f"<title>Profile · {html.escape(want['title'])}</title>" in home
        assert "https://example.test/home<" in (out / "sitemap.xml").read_text()
        doc = json.loads((out / "snapshot" / "site.json").read_text())
        assert doc["profile"]["site"]["front_door"] == "desktop" and "sites" not in doc["profile"]
    try:
        snapshot.documents("no-such-site")
    except KeyError:
        pass
    else:
        raise AssertionError("a site profile.yml does not declare was built")


def test_the_front_door_and_identity_are_settings_not_literals():
    """The page learns its front door and mark from the build, and its name
    from the site document. No site's name is written into the page, the
    build or the snapshot (ADR 0011: no new hard-coded identity)."""
    backend = (WEB / "api" / "backend.ts").read_text()
    assert "import.meta.env.VITE_FRONT_DOOR === 'desktop' ? 'desktop' : 'home'" in backend, "anything but `desktop` is the profile Home"
    assert "import.meta.env.VITE_SITE_MARK || 'favicon.svg'" in backend
    main = (WEB / "main.tsx").read_text()
    assert "{desktopFirst ? <Route index element={desktop} /> : null}" in main
    assert '{desktopFirst ? <Route path="home" element={<Home />} /> : <Route index element={<Home />} />}' in main
    assert '<Route path="desktop" element={desktop} />' in main, "/desktop answers in every build"
    links = (WEB / "lib" / "links.ts").read_text()
    assert "home: () => (DESKTOP_FIRST ? '/home' : '/')" in links and "desktop: () => (DESKTOP_FIRST ? '/' : '/desktop')" in links
    # The public page frames another origin only in a site build, and then only the launcher's.
    vite = (HERE / "web" / "vite.config.ts").read_text()
    assert """["frame-src 'self'", ...FRAME_SRC].join(' ')""" in vite and "process.env.CONSOLE_FRAME_SRC ?? ''" in vite
    # ...and of those, only https or http loopback (issue #978): the predicate is
    # src/lib/frameOrigin.ts, which its Vitest case pins; the build warns on a drop.
    assert "frameOrigins(process.env.CONSOLE_FRAME_SRC ?? '')" in vite and "console.warn(`frame-src: dropped" in vite
    script = (HERE / "build-pages.sh").read_text()
    assert "apps.target_origins(" in script and script.index("apps.target_origins(") > script.index('if [[ -n "$SITE" ]]; then')
    raw = site_docs._load(site_docs.DATA / "profile.yml")
    # What only a site's settings say: who it is by, its address, its mark...
    own = {str(v[k]) for v in raw["sites"].values() for k in ("name", "url", "mark") if v.get(k)}
    own |= {str(v["url"]).split("://", 1)[-1] for v in raw["sites"].values() if v.get("url")}
    everywhere = [*WEB.rglob("*.ts"), *WEB.rglob("*.tsx"), HERE / "web" / "vite.config.ts", HERE / "web" / "index.html",
                  HERE / "build-pages.sh", HERE / "snapshot.py", HERE / "site_docs.py"]
    # ...and its key and title, which may also be a GitHub owner's name on some
    # other page, so they are looked for in the files that build the front door.
    front_door = [WEB / "main.tsx", WEB / "nav.ts", WEB / "api" / "backend.ts", WEB / "lib" / "links.ts", WEB / "pages" / "Desktop.tsx",
                  WEB / "components" / "Shell.tsx", WEB / "components" / "CommandCenter.tsx", *everywhere[-5:]]
    keys = set(raw["sites"]) | {str(v["title"]) for v in raw["sites"].values() if v.get("title")}
    for path in everywhere:
        names = own | (keys if path in front_door else set())
        hit = sorted(n for n in names if n in path.read_text(encoding="utf-8"))
        assert not hit, f"{path.relative_to(HERE)} names a site ({hit}): a site's identity lives in _data/profile.yml"


def test_site_documents_are_json_and_refuse_what_is_not_listed():
    idx = site_docs.site_index(include_drafts=True)
    json.dumps(idx)
    assert idx["profile"].get("name"), "_data/profile.yml carries the site's identity"
    assert [p["slug"] for p in idx["pages"]][:4] == ["about", "experience", "services", "contact"]
    for bad in ("../fleet", "UPPER", ""):
        try:
            site_docs.page(bad)
        except ValueError:
            continue
        raise AssertionError(f"page({bad!r}) was not refused")
    try:
        site_docs.data("api_keys")
    except KeyError:
        pass
    else:
        raise AssertionError("a registry not in PUBLIC_DATA was served")


def test_a_remote_page_reaches_a_console_only_with_its_token():
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    import app as console_app

    origin = "https://bamr87.github.io"
    assert origin in console_app.REMOTE_ORIGINS
    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    saved = os.environ.pop("DASH_CONSOLE_TOKEN", None)
    try:
        # The preflight is answered (Chrome's Private Network Access included),
        # so the refusal that follows can be read by the page.
        pre = client.options("/api/state", headers={"Origin": origin, "Access-Control-Request-Method": "GET",
                                                     "Access-Control-Request-Private-Network": "true"})
        assert pre.status_code == 204 and pre.headers["access-control-allow-origin"] == origin
        assert pre.headers.get("access-control-allow-private-network") == "true"
        # No token configured: refused, with a reason, before any route runs.
        r = client.get("/api/state", headers={"Origin": origin})
        assert r.status_code == 403 and "DASH_CONSOLE_TOKEN" in r.json()["detail"]
        assert r.headers["access-control-allow-origin"] == origin
        assert client.post("/api/jobs", json={"op": "status"}, headers={"Origin": origin}).status_code == 403
        # The console's own page (no Origin, or its own) is untouched.
        assert client.get("/api/state").status_code == 200
        # An origin nobody listed gets no CORS at all.
        other = client.get("/api/health", headers={"Origin": "https://evil.example"})
        assert "access-control-allow-origin" not in other.headers

        os.environ["DASH_CONSOLE_TOKEN"] = "remote-test-token"
        assert client.get("/api/state", headers={"Origin": origin}).status_code == 401
        ok = client.get("/api/site", headers={"Origin": origin, "Authorization": "Bearer remote-test-token"})
        assert ok.status_code == 200 and ok.headers["access-control-allow-origin"] == origin
        assert ok.json()["profile"]["name"]
        # The terminal's WebSocket admits the same origin under the same rule.
        assert console_app.tui.refusal({"host": "127.0.0.1:4001", "origin": origin}) is None
        os.environ.pop("DASH_CONSOLE_TOKEN")
        assert console_app.tui.refusal({"host": "127.0.0.1:4001", "origin": origin}) is not None
    finally:
        if saved is None:
            os.environ.pop("DASH_CONSOLE_TOKEN", None)
        else:
            os.environ["DASH_CONSOLE_TOKEN"] = saved


def test_the_console_serves_the_site_documents_with_drafts():
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    import app as console_app

    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    saved = os.environ.pop("DASH_CONSOLE_TOKEN", None)
    try:
        assert client.get("/api/site/page/about").json()["markdown"]
        assert client.get("/api/site/page/nope").status_code == 404
        assert client.get("/api/data/projects").status_code == 200
        assert client.get("/api/data/api_keys").status_code == 404
        drafts = [p for p in site_docs.posts(include_drafts=True) if p["draft"]]
        if drafts:
            assert client.get(f"/api/site/post/{drafts[0]['slug']}").status_code == 200, "drafts show on a console"
        with posts_dir(SERIES_FIXTURE):
            listed = [p["slug"] for p in client.get("/api/site").json()["posts"]]
            assert "2026-11-07-chronicle" in listed and "chronicle" not in listed, listed
            r = client.get("/api/site/post/2026-11-07-chronicle")
            assert r.status_code == 200 and r.json()["draft"] is True, "a series draft shows on a console at its dated address"
            assert client.get("/api/site/post/chronicle").status_code == 404
        fleet = client.get("/api/github/fleet").json()
        assert fleet["dispatchable"] == console_app.core.dispatchable()
        assert set(fleet["dispatchable"]) == set(console_app.core.DISPATCH_WORKFLOWS)
        assert client.get("/api/capabilities").json()["mode"] == "console"
    finally:
        if saved is not None:
            os.environ["DASH_CONSOLE_TOKEN"] = saved


def test_an_internal_document_is_never_published():
    """Constitution § 14.2: front matter `site: exclude`, or a glob in the root
    `.siteignore`, keeps a document (or an image) out of the catalogue, so
    neither a console nor the public build serves it."""
    import hub_docs

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "docs" / "private").mkdir(parents=True)
        (root / "docs" / "img").mkdir()
        (root / "AGENTS.md").write_text("# Agents\n\n> How to work here.\n", encoding="utf-8")
        (root / "docs" / "OPEN.md").write_text("# Open\n\n> Public.\n\n![a](img/a.png) ![s](img/secret.png)\n", encoding="utf-8")
        (root / "docs" / "INTERNAL.md").write_text("---\nsite: exclude\n---\n# Internal\n", encoding="utf-8")
        (root / "docs" / "private" / "NOTES.md").write_text("# Notes\n", encoding="utf-8")
        (root / "docs" / "img" / "a.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x03")
        (root / "docs" / "img" / "secret.png").write_bytes(b"x")
        (root / ".siteignore").write_text("# internal\ndocs/private/\ndocs/img/secret.*\n", encoding="utf-8")
        none = root / "no-apidocs"  # the scratch tree's own: no API reference
        listed = {d["address"] for d in hub_docs.catalogue(root, apidir=none)}
        assert listed == {"AGENTS", "docs/OPEN"}, listed
        for hidden in ("docs/INTERNAL", "docs/private/NOTES"):
            try:
                hub_docs.document(hidden, root, apidir=none)
            except KeyError:
                continue
            raise AssertionError(f"{hidden} is internal and was served")
        assert hub_docs.assets(root) == ["docs/img/a.png"]
        assert hub_docs.index_doc(root, apidir=none)["image_sizes"] == {"docs/img/a.png": [2, 3]}
        assert hub_docs.asset_file("docs/img/secret.png", root) is None
        # A Python reference page whose source .siteignore matches is left out, whatever the build holds.
        apidir = root / "apidocs"
        (apidir / "pages-1/autoapi/tools/secret").mkdir(parents=True)
        (apidir / "pages-1/autoapi/tools/secret/index.fjson").write_text(json.dumps({"title": "tools.secret", "body": ""}))
        (apidir / "manifest.json").write_text(json.dumps({"schema": "apidocs/v1", "pages_dir": "pages-1", "modules": {},
            "pages": [{"docname": "autoapi/tools/secret/index", "title": "tools.secret", "summary": "", "words": 1,
                       "module": "tools.secret", "kind": "module", "source": "docs/private/secret.py"}]}))
        assert "api/python/tools/secret" not in {d["address"] for d in hub_docs.catalogue(root, apidir=apidir)}


def test_an_image_in_a_dot_folder_has_one_url_on_both_faces():
    """A document under .github/ that shows an image: the image is served at its spelled path (a leading dot as
    `_`, like a document's address, because the Pages upload drops hidden folders), by a console and in the copy."""
    import hub_docs

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / ".github" / "docs" / "img").mkdir(parents=True)
        (root / ".github" / "docs" / "guide.md").write_text("# Guide\n\n> How.\n\n![flow](img/flow.png)\n", encoding="utf-8")
        (root / ".github" / "docs" / "img" / "flow.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x04\x00\x00\x00\x05")
        import subprocess
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)  # list hidden folders as the hub does
        assert hub_docs.assets(root) == [".github/docs/img/flow.png"]
        assert hub_docs.asset_url_path(".github/docs/img/flow.png") == "_github/docs/img/flow.png"
        assert hub_docs.asset_file("_github/docs/img/flow.png", root) == (root / ".github/docs/img/flow.png").resolve()
        assert hub_docs.asset_file(".github/docs/img/flow.png", root) is None, "the unspelled path is not a URL"
        assert hub_docs.index_doc(root, apidir=root / "none")["image_sizes"] == {".github/docs/img/flow.png": [4, 5]}


def test_the_console_serves_the_docs_by_address():
    """/api/docs and /api/docs/<address> behind the token like every API
    route; /doc-assets/ without it (an <img> cannot send one) and only for the
    image files under docs/; /docs stays the API's Swagger UI."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        print("    (skipped: fastapi not installed)")
        return
    import app as console_app
    import hub_docs

    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    saved = os.environ.pop("DASH_CONSOLE_TOKEN", None)
    try:
        index = client.get("/api/docs").json()
        spec = console_app.app.openapi()
        assert index["schema"] == "hub-docs/v1" and index["count"] == len(hub_docs.catalogue(spec=spec))
        # The HTTP reference is this console's own OpenAPI document: the routes it serves, these included.
        assert index["reference"]["http"]["present"] is True
        http = client.get("/api/docs/api/http/docs").json()
        assert http["format"] == "markdown" and "GET /api/docs/{addr}" in http["markdown"]
        assert client.get("/api/docs/.github/workflows/README.md").json()["address"] == "_github/workflows/README"
        doc = client.get("/api/docs/docs/CONSOLE-PAGES")
        assert doc.status_code == 200 and doc.json()["path"] == "docs/CONSOLE-PAGES.md" and doc.json()["markdown"]
        assert client.get("/api/docs/AGENTS.md").json()["address"] == "AGENTS"
        assert client.get("/api/docs/docs/no-such-document").status_code == 404
        assert client.get("/api/docs/README").status_code == 404, "the profile README is not a document"
        assert client.get("/api/docs/tools/console/app").status_code == 404
        image = hub_docs.assets()[0]
        r = client.get(f"/doc-assets/{image}")
        assert r.status_code == 200 and r.content == (snapshot.core.REPO_ROOT / image).read_bytes()
        assert r.headers["content-security-policy"].startswith("default-src 'self'")
        for refused in ("/doc-assets/docs/CONSOLE-PAGES.md", "/doc-assets/tools/console/app.py", "/doc-assets/_data/fleet.yml"):
            assert client.get(refused).status_code == 404, refused
        assert "swagger" in client.get("/docs").text.lower(), "/docs is still the API's Swagger UI"
        os.environ["DASH_CONSOLE_TOKEN"] = "docs-test-token"
        assert client.get("/api/docs").status_code == 401, "the docs API is behind the console's token"
        assert client.get(f"/doc-assets/{image}").status_code == 200, "an <img> cannot send the token"
    finally:
        if saved is None:
            os.environ.pop("DASH_CONSOLE_TOKEN", None)
        else:
            os.environ["DASH_CONSOLE_TOKEN"] = saved


def test_every_embedded_diagram_exists_and_is_served_sandboxed():
    page = (WEB / "pages" / "HealthPage.tsx").read_text()
    names = re.findall(r"\['([a-z0-9-]+\.[a-z]+)', '", page)
    assert names, "HealthPage.tsx lists no diagrams"
    for n in names:
        assert (snapshot.core.REPO_ROOT / "docs" / "diagrams" / f"{n}.html").is_file(), f"docs/diagrams/{n}.html is missing"
    sandbox = re.findall(r'sandbox="([^"]*)"', page)
    assert sandbox == ["allow-scripts allow-popups allow-downloads"], f"the diagram frame must stay sandboxed without same-origin: {sandbox}"
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        return
    import app as console_app
    client = TestClient(console_app.app, base_url="http://127.0.0.1:4001")
    r = client.get(f"/diagrams/{names[0]}.html")
    assert r.status_code == 200 and r.headers["content-security-policy"].startswith("sandbox allow-scripts")
    assert client.get("/diagrams/README.md").status_code == 404  # only <name>.<type>.html
    assert client.get("/diagrams/nope.architecture.html").status_code == 404


def main() -> int:
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  ✓ {name}")
            except AssertionError as exc:
                failures += 1
                print(f"  ✗ {name}: {exc}")
    print(f"{'FAIL' if failures else 'OK'} — public site tests")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
