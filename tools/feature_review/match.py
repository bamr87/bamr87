"""The matcher: features compared across the fleet, libraries compared with features. Deterministic, $0.

  clusters(repos, cfg)            features of different repos that describe the same capability (tf-idf
                                  cosine over title, description and tags; connected components of the pairs
                                  above `match.min_similarity`), each with the terms they share
  nearest(repos, clusters)        per repo: its features' closest features elsewhere (what the critic sees)
  capability_table(repos, cfg)    per capability and ecosystem: which declared library each repo uses
  divergence_findings(table)      a capability one ecosystem serves with several libraries: a `harmonize` finding
  library_candidates(repos, radar, cfg)
                                  (feature, library) pairs from the open-source radar whose texts share
                                  distinctive terms: what the librarian judges
  fallback_findings(...)          with the agents off: the largest clusters and the radar's adopt verdicts as
                                  findings, so the $0 pass still reports them

Docs: docs/FEATURE-REVIEW.md#the-matcher.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict

from .gather import RepoFacts

STOP = frozenset("""
a an and are as at be by can each every for from has have in into is it its of on one or that the their them
this to with without via per use uses using used user users new all any more most not no only own when where
which who will would also how what why than then there these those through over under up out off our your
feature features support supports page pages site sites repo repos repository project projects fleet tool tools
file files data docs doc documentation readme run runs running make makes made get gets set sets list lists show
shows view views local based like default option options mode modes work works thing things way ways about
""".split())
WORD_RX = re.compile(r"[a-z][a-z0-9+#.]*[a-z0-9+#]|[a-z]")


def terms(text: str) -> list[str]:
    out = []
    for w in WORD_RX.findall(str(text or "").lower().replace("_", "-")):
        for part in [w] + (w.split("-") if "-" in w else []):
            part = part.strip(".")
            if len(part) >= 3 and part not in STOP and not part.isdigit():
                out.append(part)
    return out


def feature_text(f: dict) -> str:
    tags = f.get("tags") if isinstance(f.get("tags"), list) else []
    return " ".join([str(f.get("title") or ""), str(f.get("description") or ""), " ".join(map(str, tags))])


class Corpus:
    """tf-idf vectors over every feature in the fleet; one document per (repo, feature)."""

    def __init__(self, repos: list[RepoFacts]):
        self.docs: list[tuple[str, dict]] = [(r.name, f) for r in repos for f in r.features]
        tfs = [Counter(terms(feature_text(f))) for _, f in self.docs]
        df: Counter = Counter()
        for tf in tfs:
            df.update(tf.keys())
        n = max(1, len(tfs))
        self.idf = {t: math.log((1 + n) / (1 + c)) + 1.0 for t, c in df.items()}
        self.vecs: list[dict[str, float]] = []
        for tf in tfs:
            v = {t: (1 + math.log(c)) * self.idf[t] for t, c in tf.items()}
            norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
            self.vecs.append({t: x / norm for t, x in v.items()})
        self.index: dict[str, list[int]] = defaultdict(list)
        for i, v in enumerate(self.vecs):
            for t in v:
                self.index[t].append(i)

    def pairs(self, min_sim: float, max_df: float = 0.08) -> list[tuple[int, int, float]]:
        """Every cross-repo pair at or above `min_sim`. A term in more than `max_df` of all features is too common
        to nominate a pair (it still counts in the cosine)."""
        limit = max(8, int(max_df * len(self.vecs)))
        cand: dict[tuple[int, int], float] = defaultdict(float)
        for t, ids in self.index.items():
            if len(ids) > limit:
                continue
            for a_pos, a in enumerate(ids):
                for b in ids[a_pos + 1:]:
                    if self.docs[a][0] != self.docs[b][0]:
                        cand[(a, b)] = 1.0
        out = []
        for a, b in cand:
            va, vb = self.vecs[a], self.vecs[b]
            if len(va) > len(vb):
                va, vb = vb, va
            sim = sum(x * vb.get(t, 0.0) for t, x in va.items())
            if sim >= min_sim:
                out.append((a, b, round(sim, 3)))
        return sorted(out, key=lambda p: -p[2])

    def shared_terms(self, ids: list[int], n: int = 6) -> list[str]:
        count: Counter = Counter()
        for i in ids:
            count.update(self.vecs[i].keys())
        common = [(t, c) for t, c in count.items() if c >= 2]
        common.sort(key=lambda tc: (-tc[1], -self.idf.get(tc[0], 0.0), tc[0]))
        return [t for t, _ in common[:n]]


def _components(nodes: list[int], pairs: list[tuple[int, int, float]], threshold: float,
                max_size: int) -> list[list[int]]:
    """Connected components of the pairs at or above `threshold`; a component larger than `max_size` (a chain of
    loosely related features) is split again at a higher threshold, so one cluster is one capability."""
    parent = {i: i for i in nodes}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, b, sim in pairs:
        if sim >= threshold and a in parent and b in parent:
            parent[find(a)] = find(b)
    groups: dict[int, list[int]] = defaultdict(list)
    for i in nodes:
        groups[find(i)].append(i)
    out: list[list[int]] = []
    for ids in groups.values():
        if len(ids) > max_size and threshold < 0.95:
            members = set(ids)
            out += _components(ids, [p for p in pairs if p[0] in members and p[1] in members],
                               round(threshold + 0.08, 3), max_size)
        else:
            out.append(ids)
    return out


def _norm_title(text: str) -> str:
    return " ".join(terms(text))


def clusters(repos: list[RepoFacts], cfg: dict) -> tuple[list[dict], list[tuple[str, str, str, str, float]]]:
    """→ (clusters spanning two or more repos, the raw pairs as (repo_a, id_a, repo_b, id_b, sim)).

    A cluster whose members nearly all carry the same title is a kit the hub already seeded everywhere (`kit`):
    it is listed, but the harmonizer is not asked about it unless its members' titles diverge."""
    corpus = Corpus(repos)
    pairs = corpus.pairs(float(cfg["match"]["min_similarity"]))
    best: dict[int, float] = defaultdict(float)
    for a, b, sim in pairs:
        best[a], best[b] = max(best[a], sim), max(best[b], sim)
    nodes = sorted(best)
    out = []
    for ids in _components(nodes, pairs, float(cfg["match"]["min_similarity"]), int(cfg["match"].get("max_size") or 14)):
        repos_in = sorted({corpus.docs[i][0] for i in ids})
        if len(repos_in) < 2:
            continue
        members = [{"repo": corpus.docs[i][0], "id": str(corpus.docs[i][1]["id"]),
                    "title": str(corpus.docs[i][1].get("title") or "")[:120],
                    "status": str(corpus.docs[i][1].get("status") or ""), "sim": best[i]} for i in ids]
        members.sort(key=lambda m: (m["repo"], m["id"]))
        sig = "|".join(f"{m['repo']}:{m['id']}" for m in members)
        top = Counter(_norm_title(m["title"]) for m in members).most_common(1)[0][1]
        out.append({"id": "c-" + hashlib.sha1(sig.encode()).hexdigest()[:8], "repos": repos_in,
                    "terms": corpus.shared_terms(ids), "members": members[:16], "size": len(members),
                    "kit": top / len(members) >= 0.8})
    out.sort(key=lambda c: (c["kit"], -len(c["repos"]), -c["size"], c["id"]))
    raw = [(corpus.docs[a][0], str(corpus.docs[a][1]["id"]), corpus.docs[b][0], str(corpus.docs[b][1]["id"]), s)
           for a, b, s in pairs]
    return out[: int(cfg["match"]["max_clusters"])], raw


def nearest(raw_pairs: list[tuple[str, str, str, str, float]], per_repo: int = 12) -> dict[str, list[dict]]:
    """repo → its features' closest features in other repos, best first: what the critic is shown of its siblings."""
    out: dict[str, list[dict]] = defaultdict(list)
    for ra, ia, rb, ib, sim in raw_pairs:
        out[ra].append({"feature": ia, "other_repo": rb, "other_id": ib, "sim": sim})
        out[rb].append({"feature": ib, "other_repo": ra, "other_id": ia, "sim": sim})
    return {r: sorted(v, key=lambda x: -x["sim"])[:per_repo] for r, v in out.items()}


def capability_table(repos: list[RepoFacts], cfg: dict) -> list[dict]:
    """[{capability, ecosystem, libraries: {lib: [repos]}}] for every capability some repo declares a library for."""
    caps = {c: {str(x).lower() for x in libs} for c, libs in (cfg.get("capabilities") or {}).items()}
    rows: dict[tuple[str, str], dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for r in repos:
        for dep in r.deps:
            eco, _, name = dep.partition(":")
            for cap, libs in caps.items():
                if name in libs:
                    rows[(cap, eco)][name].add(r.name)
    out = [{"capability": c, "ecosystem": e, "libraries": {lib: sorted(rs) for lib, rs in sorted(libs.items())}}
           for (c, e), libs in rows.items()]
    return sorted(out, key=lambda x: (x["capability"], x["ecosystem"]))


def divergence_findings(table: list[dict]) -> list[dict]:
    out = []
    for row in table:
        libs = row["libraries"]
        if len(libs) < 2:
            continue
        repos = sorted({r for rs in libs.values() for r in rs})
        spread = ", ".join(f"{lib} ({len(rs)}: {', '.join(rs[:5])}{'…' if len(rs) > 5 else ''})" for lib, rs in libs.items())
        top = max(libs.items(), key=lambda kv: (len(kv[1]), kv[0]))[0]
        out.append({
            "kind": "harmonize", "role": "matcher", "rule": f"capability:{row['capability']}:{row['ecosystem']}",
            "repo": "bamr87", "nwo": None,
            "title": f"{len(libs)} {row['ecosystem']} libraries for {row['capability']} across {len(repos)} repos",
            "detail": spread,
            "proposal": (f"Choose one {row['capability']} library for {row['ecosystem']} work (the most used is {top}), "
                         "record it in docs/specs/STACKS.md, and move the others to it as each repo is touched; "
                         "keep a second only where the repo states why."),
            "subject": {"repos": repos, "libraries": sorted(libs)}, "items": [
                {"id": lib, "detail": ", ".join(rs)} for lib, rs in libs.items()],
            "evidence": ["package manifests on each repo's default branch"],
            "severity": "low", "priority": "P3", "effort": "M",
            "acceptance": [f"docs/specs/STACKS.md names the {row['ecosystem']} {row['capability']} library",
                           "every repo that uses another one says why, or has moved"],
        })
    return out


def library_candidates(repos: list[RepoFacts], radar: dict[str, dict], cfg: dict) -> list[dict]:
    """(feature, library) pairs worth a librarian's look: the radar's libraries for the repo whose description and
    topics share `library_min_overlap` distinctive terms with the feature; best `library_per_repo` per repo."""
    corpus = Corpus(repos)
    min_overlap = int(cfg["match"]["library_min_overlap"])
    per_repo = int(cfg["match"]["library_per_repo"])
    out = []
    for r in repos:
        libs = (radar.get(r.name) or {}).get("libraries") or []
        if not libs or not r.features:
            continue
        project_terms = set(terms(" ".join((radar.get(r.name) or {}).get("terms") or [])))
        scored = []
        for lib in libs:
            if lib.get("verdict") == "skip":
                continue
            lt = set(terms(" ".join([lib.get("description") or "", " ".join(lib.get("topics") or []),
                                     lib["nwo"].split("/")[-1]])))
            for f in r.features:
                if str(f.get("status") or "") == "deprecated":
                    continue
                ft = set(terms(feature_text(f)))
                shared = (ft & lt) - project_terms     # terms the project as a whole carries say nothing per feature
                if len(shared) < min_overlap:
                    continue
                score = sum(corpus.idf.get(t, 1.0) for t in shared)
                score *= {"adopt": 1.5, "borrow": 1.25}.get(str(lib.get("verdict") or ""), 1.0)
                scored.append((round(score, 2), f, lib, sorted(shared)))
        scored.sort(key=lambda x: -x[0])
        seen_f: set[str] = set()
        picked = 0
        for score, f, lib, shared in scored:
            if picked >= per_repo or str(f["id"]) in seen_f:
                continue
            seen_f.add(str(f["id"]))
            picked += 1
            out.append({"repo": r.name, "nwo": r.nwo, "feature": str(f["id"]),
                        "feature_title": str(f.get("title") or "")[:120],
                        "feature_description": str(f.get("description") or "")[:240],
                        "feature_status": str(f.get("status") or ""), "library": lib["nwo"],
                        "library_description": lib.get("description") or "", "library_topics": lib.get("topics") or [],
                        "library_stars": lib.get("stars"), "radar_verdict": lib.get("verdict"),
                        "radar_idea": lib.get("idea") or "", "shared": shared, "score": score})
    return out


def pair_key(c: dict) -> str:
    return hashlib.sha1(f"{c['repo']}|{c['feature']}|{c['library']}".encode()).hexdigest()[:12]


def fallback_findings(cluster_list: list[dict], candidates: list[dict]) -> list[dict]:
    """With the agents off, the matcher's own view: clusters across three or more repos, and radar `adopt`
    verdicts that line up with a feature. Low severity: no judgment has been applied."""
    out = []
    for c in cluster_list:
        if len(c["repos"]) < 3:
            continue
        out.append({
            "kind": "harmonize", "role": "matcher", "rule": f"cluster:{c['id']}", "repo": "bamr87", "nwo": None,
            "title": f"{len(c['repos'])} repos describe a similar capability ({', '.join(c['terms'][:3])})",
            "detail": "; ".join(f"{m['repo']}:{m['id']} {m['title']}" for m in c["members"][:8]),
            "proposal": "Decide whether this is one capability: if so, name the repo that owns it and have the others "
                        "adopt it (or share it through a kit); if not, dismiss this.",
            "subject": {"repos": c["repos"], "features": [f"{m['repo']}:{m['id']}" for m in c["members"]]},
            "items": [{"id": f"{m['repo']}:{m['id']}", "detail": m["title"]} for m in c["members"]],
            "evidence": ["features/features.yml in each repo"], "severity": "low", "priority": "P3", "effort": "M",
            "acceptance": ["one owner named for the capability, or the cluster dismissed"],
        })
    for c in candidates:
        if c.get("radar_verdict") != "adopt":
            continue
        out.append({
            "kind": "library", "role": "matcher", "rule": f"radar:{pair_key(c)}", "repo": c["repo"], "nwo": c["nwo"],
            "title": f"{c['library']} may already do {c['repo']}'s {c['feature']} ({c['feature_title'][:60]})",
            "detail": f"shared terms: {', '.join(c['shared'])}; the radar's verdict: adopt. {c['radar_idea']}".strip(),
            "proposal": f"Read {c['library']} against {c['feature']}; adopt it if it covers the feature, else dismiss.",
            "subject": {"features": [c["feature"]], "libraries": [c["library"]]},
            "evidence": ["_data/stars.json"], "severity": "low", "priority": "P3", "effort": "S",
            "acceptance": [f"{c['repo']} records whether it adopts {c['library']} for {c['feature']}"],
        })
    return out
