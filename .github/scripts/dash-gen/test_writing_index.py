#!/usr/bin/env python3
"""
Fixture tests for writing_index.py — the reference index behind /blog.

Guards what makes the index a set of links a reader can trust:

  * addresses are Jekyll's: a collection's permalink, a post's style with its
    categories, the front matter's permalink, a page's pretty path, and an
    aware time filed under the site's timezone (UTC when it names none);
  * a nested site (a network member) is linked under its own url + baseurl
    only on the source's host, a site published nowhere on GitHub, and
    `canonical_url` wins over both;
  * drafts, index pages, ALL-CAPS repository documents, stubs, future posts
    and a Liquid page named _config.yml never become articles or site roots;
  * one entry per article: the same address, or the same title on the same
    date in another source, collapses into the first source's entry;
  * the featured pick honours a pin, then the author's flag, then the newest
    substantial piece, and a network's sample reaches every member;
  * a source that cannot be read keeps the committed index's entries;
  * the real _data/fleet.yml `content.writing` resolves without the network.

No network, no git, no pytest — PyYAML only:

    python3 .github/scripts/dash-gen/test_writing_index.py
"""
from __future__ import annotations

import datetime as dt
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import yaml  # noqa: E402

import content_atlas as ca  # noqa: E402
import writing_index as wi  # noqa: E402

TODAY = dt.date(2026, 12, 16)
BODY = "\n\n" + " ".join(["word"] * 420) + "\n"


def _write(root: Path, rel: str, front: str, body: str = BODY) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{front.strip()}\n---\n{body}", encoding="utf-8")


def _cfg(**over) -> dict:
    base = {"url": "https://example.com", "baseurl": "", "collections_dir": "pages", "permalink": "pretty",
            "timezone": None, "future": False, "title": "",
            "collections": {"posts": {"output": True, "permalink": "/:collection/:year/:month/:day/:slug/"},
                            "wargames": {"output": True, "permalink": "/wargames/:path/"}, "drafts": {}}}
    base.update(over)
    return base


def _source(**over) -> dict:
    contract = ca.load_contract(Path("/nonexistent/fleet.yml"), Path("/nonexistent/projects.yml"))
    src = {"id": "s", "label": "S", "owner": "owner", "kind": "blog", "blurb": "", "name": "s", "repo": "owner/s",
           "branch": "main", "roots": [], "exclude": [],
           "quality": contract["quality"], "home": "https://example.com/", "collections": ["posts"],
           "dates": "frontmatter", "min_words": 150, "feature_min_words": 400, "excerpt": 240,
           "sample": 2, "featured_pin": None}
    src.update(over)
    return src


# --------------------------------------------------------------------------- #
# Jekyll's addresses
# --------------------------------------------------------------------------- #
def test_member_title_prefers_a_real_title():
    assert wi.member_title("2011", "The Year 2011") == "The Year 2011"
    assert wi.member_title("north-korea", "north-korea") == "North Korea", "a slug used as a title"
    assert wi.member_title("2012", None) == "2012"


def test_slugify_matches_jekyll_modes():
    assert wi.slugify("Hello, World! 2026") == "hello-world-2026"
    assert wi.slugify("snake_case name") == "snake-case-name", "default mode replaces underscores"
    assert wi.slugify("Keep.this~(ok)", "pretty", cased=True) == "Keep.this~(ok)"


def test_post_address_from_the_collection_permalink():
    cfg = _cfg()
    where = wi.place(cfg, "pages/_posts/muses/2026-11-20-when-change-is-the-enemy.md")
    assert where["collection"] == "posts" and where["categories"] == [], "a directory inside _posts is not a category"
    when = wi.doc_date(None, "2026-11-20-when-change-is-the-enemy.md", None)
    assert wi.jekyll_path(cfg, where, {}, when) == "/posts/2026/11/20/when-change-is-the-enemy/"


def test_post_address_from_the_pretty_style_with_categories():
    cfg = _cfg(collections_dir="", collections={"posts": {}})
    where = wi.place(cfg, "blog/_posts/2011-03-24-book-of-mormon.md")
    assert where["categories"] == ["blog"], "a directory above _posts is a category"
    fm = {"categories": ["Arts & Culture"]}
    path = wi.jekyll_path(cfg, where, fm, dt.date(2011, 3, 24))
    assert path == "/arts%20&%20culture/blog/2011/03/24/book-of-mormon/", path


def test_front_matter_permalink_wins():
    cfg = _cfg(collections_dir="")
    where = wi.place(cfg, "_posts/arts-culture/2011-03-24-book-of-mormon-musical.md")
    fm = {"permalink": "/news/arts-culture/book-of-mormon-musical/"}
    assert wi.jekyll_path(cfg, where, fm, dt.date(2011, 3, 24)) == "/news/arts-culture/book-of-mormon-musical/"


def test_collection_document_and_page_addresses():
    cfg = _cfg()
    assert wi.jekyll_path(cfg, wi.place(cfg, "pages/_wargames/bandit/bandit0.md"), {}, None) == "/wargames/bandit/bandit0/"
    plain = _cfg(collections_dir="", collections={"posts": {}})
    page = wi.place(plain, "history/cultural-revolution.md")
    assert wi.jekyll_path(plain, page, {}, None) == "/history/cultural-revolution/"
    assert wi.jekyll_path(plain, wi.place(plain, "history/index.md"), {}, None) == "/history/"
    assert wi.place(cfg, "pages/_drafts/x.md") is not None, "a declared collection"
    assert wi.jekyll_path(cfg, wi.place(cfg, "pages/_drafts/x.md"), {}, None) is None, "output false: not built"
    assert wi.place(cfg, "_includes/x.md") is None, "an undeclared _directory is not built"


def test_aware_time_is_filed_under_the_site_timezone():
    late = dt.datetime(2026, 11, 20, 21, 45, tzinfo=dt.timezone(dt.timedelta(hours=-7)))
    assert wi.doc_date(late, "x.md", None) == dt.date(2026, 11, 21), "UTC on a Pages build"
    assert wi.doc_date(late, "x.md", "America/Denver") == dt.date(2026, 11, 20)
    assert wi.doc_date("2026-08-15", "x.md", None) == dt.date(2026, 8, 15)
    assert wi.doc_date(None, "2026-06-18-x.md", None) == dt.date(2026, 6, 18)


# --------------------------------------------------------------------------- #
# Reading a tree
# --------------------------------------------------------------------------- #
def _tree() -> Path:
    t = Path(tempfile.mkdtemp())
    (t / "_config.yml").write_text("url: https://example.com\ncollections_dir: pages\npermalink: pretty\n"
                                   "collections:\n  posts:\n    output: true\n"
                                   "    permalink: /:collection/:year/:month/:day/:slug/\n")
    _write(t, "pages/_posts/2026-11-20-alpha.md", "title: Alpha\ndescription: The alpha piece.\nfeatured: true")
    _write(t, "pages/_posts/2026-11-21-beta.md", "title: Beta\ncanonical_url: https://elsewhere.example/beta/")
    _write(t, "pages/_posts/2026-11-22-draft.md", "title: Draft\ndraft: true")
    _write(t, "pages/_posts/2099-01-01-future.md", "title: Future")
    _write(t, "pages/_posts/2026-11-23-stub.md", "title: Stub", body="\n\ntoo short\n")
    _write(t, "pages/_posts/index.md", "title: Posts")
    _write(t, "pages/_posts/ROADMAP.md", "title: Roadmap")
    # zer0 themes keep a Liquid page named _config.yml; it is not a site.
    (t / "pages/_about/settings").mkdir(parents=True)
    (t / "pages/_about/settings/_config.yml").write_text("{% raw %}\n{{ site | jsonify }}\n")
    _write(t, "pages/_about/settings/_posts/2026-11-24-inside.md", "title: Inside")
    # A network: one member on the home's host, one elsewhere.
    (t / "net/2011").mkdir(parents=True)
    (t / "net/2011/_config.yml").write_text('url: "https://example.com"\nbaseurl: "/2011"\npermalink: pretty\n')
    _write(t, "net/2011/_posts/2011-03-24-event.md", "title: Event\npermalink: /news/event/")
    (t / "net/other").mkdir(parents=True)
    (t / "net/other/_config.yml").write_text('url: "https://other.example"\npermalink: pretty\n')
    _write(t, "net/other/_posts/2012-01-19-kodak.md", "title: Kodak")
    return t


def test_articles_of_a_site_links_live_and_skips_what_is_not_an_article():
    t = _tree()
    try:
        arts = wi.articles_of(_source(), t, ca.DEFAULTS, TODAY)
        by = {a["title"]: a for a in arts}
        assert sorted(by) == ["Alpha", "Beta"], sorted(by)
        assert by["Alpha"]["url"] == "https://example.com/posts/2026/11/20/alpha/" and by["Alpha"]["live"]
        assert by["Alpha"]["excerpt"] == "The alpha piece." and by["Alpha"]["featured_flag"]
        assert by["Beta"]["url"] == "https://elsewhere.example/beta/", "canonical_url wins"
        assert by["Beta"]["also"] == ["https://example.com/posts/2026/11/21/beta/"]
        assert [a["title"] for a in arts] == ["Beta", "Alpha"], "newest first"
    finally:
        shutil.rmtree(t)


def test_a_network_links_each_member_on_the_home_host_and_github_elsewhere():
    t = _tree()
    try:
        arts = wi.articles_of(_source(roots=["net"], home="https://example.com/"), t, ca.DEFAULTS, TODAY)
        by = {a["title"]: a for a in arts}
        assert by["Event"]["url"] == "https://example.com/2011/news/event/" and by["Event"]["member"] == "2011"
        assert by["Kodak"]["live"] is False and by["Kodak"]["url"].startswith("https://github.com/owner/s/blob/main/net/other/")
        nowhere = wi.articles_of(_source(roots=["net"], home=None), t, ca.DEFAULTS, TODAY)
        assert not any(a["live"] for a in nowhere), "a source published nowhere is linked on GitHub"
    finally:
        shutil.rmtree(t)


# --------------------------------------------------------------------------- #
# Dedupe, feature, sample, build
# --------------------------------------------------------------------------- #
def _art(source: str, title: str, date: str | None, url: str, **over) -> dict:
    a = {"id": f"{source}:{title}", "source": source, "member": None, "member_title": None, "title": title,
         "date": date, "url": url, "live": True, "also": [], "excerpt": f"{title} excerpt", "tags": [],
         "words": 500, "path": f"{title}.md", "featured_flag": False}
    a.update(over)
    return a


def test_dedupe_collapses_a_cross_post_into_the_first_source():
    first = _art("a", "AquaAid's Desert Mission", "2024-06-18", "https://a.example/aquaaid/")
    copy = _art("b", "AquaAid’s desert mission", "2024-06-18", "https://b.example/aquaaid/")
    same_url = _art("c", "Other title", "2020-01-01", "https://a.example/aquaaid/")
    series = [_art("d", "Level 1", "2026-04-07", "https://d.example/1/"), _art("d", "Level 1", "2026-04-07", "https://d.example/2/")]
    kept = wi.dedupe([first, copy, same_url, *series])
    assert [k["id"] for k in kept] == ["a:AquaAid's Desert Mission", "d:Level 1", "d:Level 1"], [k["id"] for k in kept]
    assert first["also"] == ["https://b.example/aquaaid/"]


def test_featured_pick_and_network_sample():
    newest_short = _art("s", "Newest", "2026-12-01", "u1", words=200)
    flagged = _art("s", "Flagged", "2026-01-01", "u2", featured_flag=True)
    long_one = _art("s", "Long", "2026-11-01", "u3", words=900)
    src = _source()
    assert wi.pick_featured(src, [newest_short, long_one, flagged])["title"] == "Flagged"
    assert wi.pick_featured(src, [newest_short, long_one])["title"] == "Long", "the newest substantial piece"
    assert wi.pick_featured({**src, "featured_pin": "Newest"}, [newest_short, long_one])["title"] == "Newest"
    members = [_art("n", f"{m}-{i}", f"{m}-01-0{i}", f"u{m}{i}", member=str(m)) for m in (2014, 2013, 1776) for i in (1, 2)]
    picked = wi.sample({**src, "sample": 2}, members, members[0])
    assert picked[0] is members[0] and {p["member"] for p in picked} == {"2014", "2013", "1776"}, \
        "a network shows every member"


def test_build_index_keeps_a_failed_source_from_the_previous_index():
    srcs = [_source(id="ok", label="OK", owner="bamr87"), _source(id="down", label="Down", owner="bash-365")]
    found = {"ok": [_art("ok", "One", "2026-12-01", "https://ok/1/")]}
    previous = {"sources": [{"id": "down", "label": "Down", "articles": 7, "featured": "down:x"}],
                "articles": [{"id": "down:x", "source": "down", "title": "Kept", "url": "https://down/x/", "live": True,
                              "words": 600, "path": "x.md"}]}
    doc = wi.build_index(srcs, found, {"down": "clone failed"}, "2026-12-16", previous)
    assert doc["schema"] == wi.SCHEMA and [s["id"] for s in doc["sources"]] == ["ok", "down"]
    down = doc["sources"][1]
    assert down["articles"] == 7 and down["error"] == "clone failed"
    assert {a["title"] for a in doc["articles"]} == {"One", "Kept"}
    assert "featured_flag" not in doc["articles"][0] and "member" not in doc["articles"][0], "only the kept fields"
    assert doc["sources"][0]["featured"] == "ok:One" and doc["duplicates"] == []


def test_render_is_the_document_with_a_generated_header():
    doc = {"schema": wi.SCHEMA, "generated": "2026-12-16", "sources": [{"id": "x", "members": [{"key": "2011"}]}],
           "articles": [], "duplicates": []}
    text = wi.render(doc)
    assert text.startswith("# GENERATED by `tools/dash content writing`")
    assert yaml.safe_load(text) == doc
    assert "\n  - id: x\n" in text, "sequences are indented under their key, as Prettier writes them"


# --------------------------------------------------------------------------- #
# The real contract
# --------------------------------------------------------------------------- #
def test_load_sources_validates_and_inherits():
    contract = {"quality": ca.DEFAULTS["quality"], "sites": [
        {"name": "lifehacker.dev", "repo": "bamr87/lifehacker.dev", "registry": "lifehacker.dev",
         "live_url": "https://lifehacker.dev", "roots": [], "exclude": ["x"], "branch": "main"}],
        "writing": {"sample": 3, "sources": [
            {"id": "wargames", "site": "lifehacker.dev", "collections": ["wargames"]},
            {"id": "1987", "registry": "lifehacker.dev", "roots": ["agencies/1987"], "home": False},
        ]}}
    registry = {"lifehacker.dev": {"name": "lifehacker.dev", "repo_url": "https://github.com/bamr87/lifehacker.dev",
                                   "live_url": "https://lifehacker.dev"}}
    war, kb = wi.load_sources(contract, registry)
    assert war["home"] == "https://lifehacker.dev" and war["exclude"] == ["x"] and war["sample"] == 3
    assert kb["home"] is None and kb["repo"] == "bamr87/lifehacker.dev" and kb["name"] == "lifehacker.dev", \
        "home: false is published nowhere; sources of one repo share its clone"
    for bad in ([{"id": "a", "site": "missing"}], [{"id": "a", "repo": "o/a"}, {"id": "a", "repo": "o/b"}]):
        try:
            wi.load_sources({**contract, "writing": {"sources": bad}}, registry)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")


def test_the_committed_contract_resolves_every_source():
    contract = ca.load_contract()
    registry = {p.get("name"): p for p in ca.load_yaml(ca.REGISTRY_DEFAULT) or [] if isinstance(p, dict)}
    sources = wi.load_sources(contract, registry)
    ids = [s["id"] for s in sources]
    # a set test, not `"bash-365.com" in ids`: CodeQL reads that as URL substring sanitization
    assert {"bash-365.com"} <= set(ids) and len(ids) >= 8, ids
    for s in sources:
        assert s["repo"] and "/" in s["repo"], s["id"]
        assert s["home"] is None or s["home"].startswith("https://"), s["id"]
    owners = {s["owner"] for s in sources}
    assert {"bamr87", "bash-365"} <= owners, "writing from inside and outside the bamr87 account"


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
    print(f"{'FAIL' if failures else 'OK'} — writing_index fixture tests")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
