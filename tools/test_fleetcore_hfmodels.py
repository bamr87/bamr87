#!/usr/bin/env python3
"""Tests for tools/fleetcore/hfmodels.py — the Hugging Face model plane on a fleet
node (ADR 0033, docs/HUGGINGFACE.md): the catalog's rules and trust policy, the
store's cache layout, what a pull would fetch and what it writes, the status
document, llama.cpp's router preset, and the committed catalog. The profiles
(who uses what, and how it is measured) are tools/test_fleetcore_hfprofiles.py.
Offline, no download, no model, no pytest:  python3 tools/test_fleetcore_hfmodels.py"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fleetcore import hfmodels as hf  # noqa: E402
from fleetcore import hfprofiles as hfp  # noqa: E402

HUB = Path(__file__).resolve().parent.parent

BIG = b"weights" * 1000
SMALL = b'{"arch": "x"}'


def lfs(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()  # noqa: S324 - Git's blob id


REV = "a" * 40
# Made-up publishers, repos and models: the module must work from the catalog alone.
CATALOG = {
    "schema": hf.SCHEMA,
    "node": "box",
    "store": {"hf_home": "STORE", "manifest": "STORE/MANIFEST.md", "free_floor_gb": 0, "hf_cli": "/bin/true"},
    "gpu": {"vram_gb": 16, "headroom_gb": 2},
    "trust": {"formats": ["gguf", "safetensors"], "refuse": ["*.pt", "pytorch_model*.bin"], "licenses": ["apache-2.0"],
              "publishers": {"first_party": ["lab"], "quantizers": ["quant"]}},
    "runtimes": {
        "srv": {"status": "active", "kind": "server", "endpoint": "http://127.0.0.1:1", "fleet_url": "http://srv:1", "formats": ["gguf"]},
        "llama-server": {"status": "planned", "kind": "server", "endpoint": "http://127.0.0.1:2", "fleet_url": "http://llama:8080",
                         "formats": ["gguf"], "mount": "/hf", "preset": "infra/presets.ini"},
        "ollama": {"status": "active", "kind": "server", "endpoint": "http://127.0.0.1:3", "fleet_url": "http://ollama:3", "formats": ["gguf"]},
        "lib": {"status": "active", "kind": "library", "formats": ["safetensors"]},
    },
    "capabilities": {"chat": "", "embed": "", "ner": ""},
    "sets": {"core": "", "extra": ""},
    "models": {
        "chat-1": {"capability": "chat", "repo": "quant/Chat-1-GGUF", "revision": REV, "license": "apache-2.0", "format": "gguf",
                   "runtime": "llama-server", "preset": {"ctx-size": 4096, "jinja": True, "mmproj": "proj.gguf"},
                   "vram_gb": 6, "fit": "card", "sets": ["core"], "status": "candidate", "consumers": ["alpha"],
                   "files": [{"path": "chat-1.gguf", "bytes": len(BIG), "sha256": lfs(BIG)},
                             {"path": "proj.gguf", "bytes": len(SMALL), "git": git(SMALL)}]},
        "big-1": {"capability": "chat", "repo": "lab/Big-1-GGUF", "revision": REV, "license": "apache-2.0", "format": "gguf",
                  "runtime": "llama-server", "vram_gb": 13.5, "fit": "card", "sets": ["extra"], "status": "candidate", "consumers": ["hub"],
                  "files": [{"path": "big-00002-of-00002.gguf", "bytes": 5, "sha256": "b" * 64},
                            {"path": "big-00001-of-00002.gguf", "bytes": 5, "sha256": "c" * 64}]},
        "emb-1": {"capability": "embed", "repo": "lab/Emb-1-GGUF", "revision": REV, "license": "apache-2.0", "format": "gguf",
                  "runtime": "llama-server", "preset": {"embedding": True, "load-on-startup": True}, "vram_gb": 1, "fit": "card",
                  "sets": ["core"], "status": "candidate", "consumers": ["alpha"],
                  "files": [{"path": "emb.gguf", "bytes": 3, "sha256": "d" * 64}]},
        "ner-1": {"capability": "ner", "repo": "lab/Ner-1", "revision": REV, "license": "apache-2.0", "format": "safetensors",
                  "runtime": "lib", "vram_gb": 0, "fit": "cpu", "sets": ["extra"], "status": "candidate", "consumers": ["beta"],
                  "files": [{"path": "model.safetensors", "bytes": 4, "sha256": "e" * 64}]},
    },
    "ollama_library": {"tiny:latest": {"digest": "sha256:" + "f" * 64, "capability": "chat", "pin": "tiny", "consumers": ["hub"]}},
    "frameworks": {"lib-a": {"status": "adopted", "role": "r"}, "lib-b": {"status": "not-adopted", "why": "w"}},
}
CTX = {"repos": {"alpha", "beta", "hub"}, "hub": "hub", "pins": {"tiny"}}
# The smallest profiles the catalog's CLI and document read (the profiles' own
# rules are tools/test_fleetcore_hfprofiles.py).
PROFILES = {
    "schema": hfp.SCHEMA, "stacks": {}, "benchmarks": {},
    "specializations": {"general": {"title": "everything", "roles": {
        "chat": {"capability": "chat", "candidates": ["chat-1"]}, "ner": {"capability": "ner", "candidates": ["ner-1"]}}}},
    "profiles": {
        "alpha": {"state": "env", "specializations": ["general"],
                  "env": {"BASE": "{llama}/v1", "HOME_DIR": "{hf_home}", "FIXED": "x"}, "roles": {"chat": {"model": "chat-1"}}},
        "beta": {"state": "optional", "specializations": ["general"], "roles": {"ner": {"candidates": ["ner-1"]}}},
    },
}


def cat(**changes) -> dict:
    c = copy.deepcopy(CATALOG)
    for k, v in changes.items():
        c[k] = v
    return c


class Instance:
    """A temporary checkout: the catalog, a registry and settings, and a store."""

    def __init__(self, catalog: dict | None = None):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = self.root / "store"
        c = copy.deepcopy(catalog or CATALOG)
        c["store"]["hf_home"] = str(self.store)
        c["store"]["manifest"] = str(self.root / "MANIFEST.md")
        self.write("_data/hf_models.yml", yaml.safe_dump(c, sort_keys=False))
        self.write("_data/hf_profiles.yml", yaml.safe_dump(PROFILES, sort_keys=False))
        self.write("_data/projects.yml", yaml.safe_dump([{"name": "alpha", "slug": "alpha"}, {"name": "Beta", "slug": "beta"}]))
        self.write("_data/fleet.yml", yaml.safe_dump({"hub": {"repo": "me/hub"}, "ai_models": {"local": {"tiny": {}}}}))
        self.catalog = c

    def write(self, rel: str, text: str) -> Path:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def put(self, mid: str, path: str, data: bytes) -> Path:
        m = self.catalog["models"][mid]
        p = hf.snapshot_path(self.store, m["repo"], m["revision"], path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def close(self):
        self.tmp.cleanup()


class ValidateTests(unittest.TestCase):
    def problems(self, c: dict) -> list[str]:
        return hf.validate(c, CTX)

    def test_the_fixture_is_sound(self):
        self.assertEqual(self.problems(cat()), [])

    def test_a_branch_name_is_not_a_revision(self):
        c = cat()
        c["models"]["chat-1"]["revision"] = "main"
        self.assertTrue(any("40-hex commit" in p for p in self.problems(c)))

    def test_pickle_weights_are_refused(self):
        c = cat()
        c["models"]["ner-1"]["files"].append({"path": "sub/pytorch_model.bin", "bytes": 1, "sha256": "a" * 64})
        c["models"]["ner-1"]["files"].append({"path": "head.pt", "bytes": 1, "sha256": "a" * 64})
        found = [p for p in self.problems(c) if "pickle" in p]
        self.assertEqual(len(found), 2, found)

    def test_a_format_the_policy_or_the_runtime_does_not_admit(self):
        c = cat()
        c["models"]["ner-1"]["format"] = "onnx"
        self.assertTrue(any("trust policy admits" in p for p in self.problems(c)))
        c = cat()
        c["models"]["ner-1"]["runtime"] = "srv"
        self.assertTrue(any("does not serve safetensors" in p for p in self.problems(c)))

    def test_untrusted_publisher_and_refusal_stripping_fine_tunes(self):
        c = cat()
        c["models"]["chat-1"]["repo"] = "someone/Chat-1-GGUF"
        self.assertTrue(any("not a trusted publisher" in p for p in self.problems(c)))
        c["models"]["chat-1"]["repo"] = "quant/Chat-1-abliterated-GGUF"
        self.assertTrue(any("removes refusals" in p for p in self.problems(c)))

    def test_a_licence_outside_the_list_needs_its_reason(self):
        c = cat()
        c["models"]["ner-1"]["license"] = "none-stated"
        self.assertTrue(any("licence" in p for p in self.problems(c)))
        c["models"]["ner-1"]["license_exception"] = "the upstream's licence covers the repackaging"
        self.assertEqual(self.problems(c), [])

    def test_each_file_has_one_well_formed_digest(self):
        c = cat()
        c["models"]["emb-1"]["files"][0] = {"path": "emb.gguf", "bytes": 3}
        self.assertTrue(any("exactly one digest" in p for p in self.problems(c)))
        c["models"]["emb-1"]["files"][0] = {"path": "emb.gguf", "bytes": 3, "sha256": "x"}
        self.assertTrue(any("64 hex" in p for p in self.problems(c)))
        c["models"]["emb-1"]["files"][0] = {"path": "emb.gguf", "bytes": "3", "git": "a" * 40}
        self.assertTrue(any("size in bytes" in p for p in self.problems(c)))

    def test_a_card_model_must_fit_the_budget(self):
        c = cat()
        c["models"]["big-1"]["vram_gb"] = 15
        self.assertTrue(any("does not fit the card" in p for p in self.problems(c)))
        c["models"]["big-1"]["fit"] = "offload"
        self.assertEqual(self.problems(c), [])

    def test_names_must_resolve(self):
        c = cat()
        c["models"]["chat-1"]["capability"] = "dance"
        c["models"]["chat-1"]["sets"] = ["nope"]
        c["models"]["chat-1"]["consumers"] = ["stranger"]
        c["models"]["chat-1"]["runtime"] = "missing"
        c["frameworks"]["lib-a"]["status"] = "loved"
        c["ollama_library"]["tiny:latest"]["pin"] = "unpinned"
        text = "\n".join(self.problems(c))
        for needle in ("capability 'dance'", "set 'nope'", "consumer 'stranger'", "runtime 'missing'", "frameworks.lib-a",
                       "pin 'unpinned'"):
            self.assertIn(needle, text)

    def test_a_cut_flow_mapping_is_found(self):
        # `{ status: adopted, role: entities, labels and PII }` parses as a cut role and a key
        # with no value; the same row in block style, or quoted, is sound.
        c = cat()
        c["frameworks"]["lib-a"] = yaml.safe_load("{ status: adopted, role: entities, labels and PII }")
        c["models"]["ner-1"]["stray"] = None
        text = "\n".join(self.problems(c))
        self.assertIn("frameworks.lib-a: unknown key 'labels and PII'", text)
        self.assertIn("frameworks.lib-a: 'labels and PII' has no value", text)
        self.assertIn("models.ner-1: 'stray' has no value", text)
        c["frameworks"]["lib-a"] = yaml.safe_load("{ status: adopted, role: 'entities, labels and PII' }")
        c["frameworks"]["lib-b"] = {"status": "not-adopted"}
        text = "\n".join(self.problems(c))
        self.assertNotIn("frameworks.lib-a", text)
        self.assertIn("frameworks.lib-b: not-adopted needs a why", text)

    def test_a_preset_belongs_to_llama_server_and_names_its_own_files(self):
        c = cat()
        c["models"]["chat-1"]["preset"]["mmproj"] = "other.gguf"
        self.assertTrue(any("not one of its files" in p for p in self.problems(c)))
        c = cat()
        c["models"]["ner-1"]["preset"] = {"ctx-size": 1}
        self.assertTrue(any("preset is llama-server's" in p for p in self.problems(c)))

    def test_a_runtime_that_reads_the_model_card_gets_it_pinned(self):
        c = cat()
        c["runtimes"]["lib"]["needs_card"] = True
        self.assertTrue(any("pin README.md" in p for p in self.problems(c)))
        c["models"]["ner-1"]["files"].append({"path": "README.md", "bytes": 1, "git": "a" * 40})
        self.assertEqual(self.problems(c), [])

    def test_runtimes_and_the_schema(self):
        c = cat(schema="v0")
        c["runtimes"]["srv"]["kind"] = "daemon"
        c["runtimes"]["llama-server"].pop("fleet_url")
        text = "\n".join(self.problems(c))
        self.assertIn("schema must be", text)
        self.assertIn("runtimes.srv: kind", text)
        self.assertIn("names its endpoint and its fleet_url", text)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.i = Instance()

    def tearDown(self):
        self.i.close()

    def test_the_hubs_own_cache_layout(self):
        p = hf.snapshot_path("/h", "org/Name-GGUF", REV, "sub/f.gguf")
        self.assertEqual(p.as_posix(), f"/h/hub/models--org--Name-GGUF/snapshots/{REV}/sub/f.gguf")

    def test_file_states_size_and_digest(self):
        c = self.i.catalog
        f_big, f_small = c["models"]["chat-1"]["files"]
        self.assertEqual(hf.file_state(self.i.store, "quant/Chat-1-GGUF", REV, f_big), "missing")
        self.i.put("chat-1", "chat-1.gguf", BIG[:-1])
        self.assertEqual(hf.file_state(self.i.store, "quant/Chat-1-GGUF", REV, f_big), "size")
        self.i.put("chat-1", "chat-1.gguf", BIG[:-1] + b"X")
        self.assertEqual(hf.file_state(self.i.store, "quant/Chat-1-GGUF", REV, f_big), "ok")
        self.assertEqual(hf.file_state(self.i.store, "quant/Chat-1-GGUF", REV, f_big, deep=True), "digest")
        self.i.put("chat-1", "chat-1.gguf", BIG)
        self.i.put("chat-1", "proj.gguf", SMALL)
        self.assertEqual(hf.file_state(self.i.store, "quant/Chat-1-GGUF", REV, f_big, deep=True), "ok")
        self.assertEqual(hf.file_state(self.i.store, "quant/Chat-1-GGUF", REV, f_small, deep=True), "ok")  # the git blob id
        self.assertEqual(hf.disk_state(c, "chat-1")["state"], "present")
        self.assertEqual(hf.disk_state(c, "emb-1")["state"], "absent")

    def test_verify_reports_a_partial_model(self):
        self.i.put("chat-1", "chat-1.gguf", BIG)
        res = hf.verify(self.i.root, ids=["chat-1"])
        self.assertEqual(res["models"]["chat-1"]["state"], "partial")
        self.assertEqual(res["bad"], ["chat-1"])


class PlanAndPullTests(unittest.TestCase):
    def setUp(self):
        self.i = Instance()

    def tearDown(self):
        self.i.close()

    def test_a_set_plans_only_what_is_missing_with_pinned_commands(self):
        self.i.put("emb-1", "emb.gguf", b"abc")  # the right size: already there
        p = hf.plan(self.i.root, sets=["core"], free=10**12)
        self.assertEqual(p["models"], ["chat-1", "emb-1"])
        self.assertEqual([r["path"] for r in p["fetch"]], ["chat-1.gguf", "proj.gguf"])
        self.assertEqual(p["bytes"], len(BIG) + len(SMALL))
        self.assertIn(f"download quant/Chat-1-GGUF chat-1.gguf proj.gguf --revision {REV}", p["commands"][0])
        self.assertTrue(p["commands"][0].startswith(f"HF_HOME={self.i.store} "))
        self.assertIn("hf preset --write", p["commands"][-1])
        self.assertIsNone(p["refused"])

    def test_refused_under_the_floor_on_a_broken_catalog_or_without_the_cli(self):
        c = copy.deepcopy(CATALOG)
        c["store"]["free_floor_gb"] = 1
        i = Instance(c)
        try:
            self.assertIn("under the", hf.plan(i.root, ids=["ner-1"], free=10**8)["refused"])
        finally:
            i.close()
        c = copy.deepcopy(CATALOG)
        c["models"]["ner-1"]["revision"] = "main"
        i = Instance(c)
        try:
            self.assertIn("breaks", hf.plan(i.root, ids=["ner-1"], free=10**12)["refused"])
        finally:
            i.close()
        c = copy.deepcopy(CATALOG)
        c["store"]["hf_cli"] = "/no/such/hf"
        i = Instance(c)
        try:
            self.assertIn("hf CLI is not at", hf.plan(i.root, ids=["ner-1"], free=10**12)["refused"])
        finally:
            i.close()

    def test_unknown_names_and_an_empty_selection(self):
        with self.assertRaises(hf.CatalogError):
            hf.plan(self.i.root, ids=["nope"])
        with self.assertRaises(hf.CatalogError):
            hf.plan(self.i.root)

    def test_pull_checks_every_digest_and_writes_one_manifest_row_per_file(self):
        p = hf.plan(self.i.root, ids=["chat-1"], free=10**12)
        ran = []

        def fake_run(argv, check=False):
            ran.append(argv[-1])
            self.i.put("chat-1", "chat-1.gguf", BIG)
            self.i.put("chat-1", "proj.gguf", SMALL)
            return type("P", (), {"returncode": 0})()

        res = hf.pull(self.i.root, p, run=fake_run, today="2026-12-20")
        self.assertTrue(res["ok"], res)
        ref = hf.ref_path(self.i.store, "quant/Chat-1-GGUF")
        self.assertEqual(ref.read_text(), REV, "a lookup by name alone lands on the pin")
        self.assertEqual(res["refs"], ["chat-1"])
        self.assertEqual(hf.pull(self.i.root, hf.plan(self.i.root, ids=["chat-1"], free=10**12), run=fake_run)["refs"], [])
        self.assertEqual(hf.verify(self.i.root, ids=["chat-1"])["models"]["chat-1"]["ref"], "ok")
        ref.write_text("b" * 40)
        self.assertEqual(hf.verify(self.i.root, ids=["chat-1"])["bad"], ["chat-1"])
        self.assertEqual(len(ran), 1, "the preset step is printed, never run by pull")
        rows = (self.i.root / "MANIFEST.md").read_text().splitlines()
        self.assertEqual(len(rows), 2)
        self.assertIn(f"| chat-1 | https://huggingface.co/quant/Chat-1-GGUF | {REV} | chat-1.gguf | sha256:{lfs(BIG)} | 2026-12-20 |", rows)
        self.assertIn(f"git:{git(SMALL)}", rows[1])

    def test_pull_records_nothing_for_a_file_that_does_not_check(self):
        p = hf.plan(self.i.root, ids=["chat-1"], free=10**12)

        def corrupt(argv, check=False):
            self.i.put("chat-1", "chat-1.gguf", BIG[:-1] + b"X")
            self.i.put("chat-1", "proj.gguf", SMALL)
            return type("P", (), {"returncode": 0})()

        res = hf.pull(self.i.root, p, run=corrupt, today="2026-12-20")
        self.assertFalse(res["ok"])
        self.assertEqual([f["state"] for f in res["failed"]], ["digest"])
        self.assertEqual(res["manifest_rows"], 1)

    def test_pull_refuses_a_refused_plan(self):
        with self.assertRaises(hf.CatalogError):
            hf.pull(self.i.root, {"refused": "no", "commands": [], "fetch": []})


class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.i = Instance()

    def tearDown(self):
        self.i.close()

    def fetch(self, url):
        if url.startswith("http://127.0.0.1:3/api/tags"):
            return {"models": [{"name": "tiny:latest", "digest": "0" * 64}, {"name": "mystery:1", "digest": "1" * 64}]}
        if url.startswith("http://127.0.0.1:2/v1/models"):
            return {"data": [{"id": "emb-1"}]}
        raise OSError("connection refused")

    def test_the_document(self):
        self.i.put("emb-1", "emb.gguf", b"abc")
        doc = hf.status_doc(self.i.root, fetch=self.fetch)
        self.assertEqual(doc["schema"], hf.SCHEMA)
        rows = {r["id"]: r for r in doc["models"]}
        self.assertEqual((rows["emb-1"]["disk"], rows["emb-1"]["served"]), ("present", True))
        self.assertEqual((rows["chat-1"]["disk"], rows["chat-1"]["served"]), ("absent", False))
        self.assertIsNone(rows["ner-1"]["served"], "a library has no server to ask")
        self.assertFalse(doc["runtimes"]["srv"]["answering"])
        self.assertEqual(doc["gpu"]["resident_gb"], 1)
        self.assertEqual(doc["summary"]["by_set"]["core"], len(BIG) + len(SMALL) + 3)
        self.assertEqual(doc["summary"]["repos"]["env"], 1)
        rules = {f["rule"] for f in doc["findings"]}
        self.assertEqual(rules, {"unknown-served", "digest-drift", "card-alone"}, doc["findings"])
        self.assertTrue(any("big-1" in f["message"] for f in doc["findings"] if f["rule"] == "card-alone"))

    def test_listed_is_not_served_when_the_store_lacks_it_and_loaded_is_its_own_state(self):
        self.i.put("emb-1", "emb.gguf", b"abc")

        def router(url):
            if url.startswith("http://127.0.0.1:2/v1/models"):
                return {"data": [{"id": "emb-1", "status": {"value": "loaded"}}, {"id": "chat-1", "status": {"value": "unloaded"}}]}
            raise OSError("connection refused")

        rows = {r["id"]: r for r in hf.status_doc(self.i.root, fetch=router)["models"]}
        self.assertEqual((rows["emb-1"]["served"], rows["emb-1"]["loaded"]), (True, True))
        self.assertEqual((rows["chat-1"]["served"], rows["chat-1"]["loaded"]), (False, False),
                         "the router lists every preset entry, files or not")
        c = copy.deepcopy(self.i.catalog)
        c["runtimes"]["llama-server"]["lists_by"] = "repo"
        self.i.write("_data/hf_models.yml", yaml.safe_dump(c, sort_keys=False))
        repo = c["models"]["emb-1"]["repo"]
        rows = {r["id"]: r for r in hf.status_doc(self.i.root, fetch=lambda url: {"data": [{"id": repo}]})["models"]}
        self.assertTrue(rows["emb-1"]["served"], "a server that lists by repository is matched by it")
        c["runtimes"]["llama-server"]["lists_by"] = "name"
        self.assertTrue(any("lists_by" in p for p in hf.validate(c, CTX)))

    def test_offline_asks_no_server(self):
        doc = hf.status_doc(self.i.root, probe=False, fetch=lambda url: self.fail(f"asked {url}"))
        self.assertTrue(all(r["served"] is None for r in doc["models"]))

    def test_resolve_compares_with_the_hub_at_the_revision(self):
        def hub(url):
            if "/revision/" in url:
                return {"siblings": [{"rfilename": "model.safetensors", "size": 4, "lfs": {"sha256": "0" * 64}}]}
            return {"sha": "9" * 40}

        res = hf.resolve(self.i.root, ids=["ner-1"], fetch=hub)["ner-1"]
        self.assertEqual(res["newer"], "9" * 40)
        self.assertEqual(len(res["drift"]), 1)


class WiringTests(unittest.TestCase):
    def setUp(self):
        self.i = Instance()

    def tearDown(self):
        self.i.close()

    def test_the_router_preset(self):
        text = hf.preset_text(self.i.catalog)
        snap = f"/hf/hub/models--quant--Chat-1-GGUF/snapshots/{REV}"
        self.assertIn(f"[chat-1]\nmodel = {snap}/chat-1.gguf\nmmproj = {snap}/proj.gguf\nctx-size = 4096\njinja = true", text)
        self.assertIn("big-00001-of-00002.gguf", text, "a sharded model starts at its first shard")
        self.assertNotIn("[ner-1]", text, "only llama-server's models")
        self.assertIn("load-on-startup = true", text)

    def test_the_cli(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(hf.main(["--root", str(self.i.root), "check"]), 0)
            self.assertEqual(hf.main(["--root", str(self.i.root), "env", "alpha", "--from", "fleet"]), 0)
            self.assertEqual(hf.main(["--root", str(self.i.root), "json", "--offline"]), 0)
            self.assertEqual(hf.main(["--root", str(self.i.root), "preset", "--check"]), 1)
            self.assertEqual(hf.main(["--root", str(self.i.root), "preset", "--write"]), 0)
            self.assertEqual(hf.main(["--root", str(self.i.root), "preset", "--check"]), 0)
        self.assertIn("BASE=http://llama:8080/v1", out.getvalue())
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(hf.main(["--root", str(self.i.root), "plan", "--model", "nope"]), 2)


class CommittedTests(unittest.TestCase):
    """The catalog in the tree: sound against the registry and the settings, its
    preset regenerated, and its models named only in data."""

    def test_the_committed_catalog_is_sound(self):
        self.assertEqual(hf.validate(hf.load(HUB), hf.context(HUB)), [])

    def test_every_model_is_pinned_and_every_ai_repo_is_wired(self):
        c = hf.load(HUB)
        for mid, m in hf.models(c).items():
            self.assertTrue(m["files"], mid)
        self.assertTrue({"chat", "embed", "rerank", "asr", "docs"} <= {m["capability"] for m in hf.models(c).values()})

    def test_the_committed_preset_is_current(self):
        c = hf.load(HUB)
        rel = c["runtimes"]["llama-server"]["preset"]
        self.assertEqual((HUB / rel).read_text(encoding="utf-8"), hf.preset_text(c), f"stale: tools/dash hf preset --write")

    def test_the_ollama_library_pins_match_ai_models_local(self):
        c = hf.load(HUB)
        local = yaml.safe_load((HUB / "_data/fleet.yml").read_text())["ai_models"]["local"]
        for tag, row in c["ollama_library"].items():
            if row.get("pin"):
                self.assertEqual(local[row["pin"]]["digest"], row["digest"], tag)

    def test_the_module_names_no_model_and_no_publisher(self):
        src = (HUB / "tools/fleetcore/hfmodels.py").read_text(encoding="utf-8")
        c = hf.load(HUB)
        names = set(hf.models(c)) | {m["repo"].split("/")[0] for m in hf.models(c).values()} | set(c["ollama_library"])
        names |= {p for g in c["trust"]["publishers"].values() for p in g}
        hits = [n for n in names if re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", src)]
        self.assertEqual(hits, [], "a model or publisher belongs in _data/hf_models.yml, not in the module")

    def test_the_json_document_is_serialisable(self):
        json.dumps(hf.status_doc(HUB, probe=False))


if __name__ == "__main__":
    unittest.main()
