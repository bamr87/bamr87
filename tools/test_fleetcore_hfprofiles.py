#!/usr/bin/env python3
"""Tests for tools/fleetcore/hfprofiles.py — the model profiles of the Hugging Face
model plane (ADR 0033, docs/HUGGINGFACE.md#profiles): the rules of stacks,
benchmarks, specializations and profiles; a model reference and the name each
runtime knows it by; a repo's variables; the eval plan, its readers and the
recorded runs; the load plan, the Ollama import and the warm-up; and the
committed profiles. Offline, no model, no pytest:
    python3 tools/test_fleetcore_hfprofiles.py"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import re
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fleetcore import hfmodels as hf  # noqa: E402
from fleetcore import hfprofiles as hfp  # noqa: E402
from test_fleetcore_hfmodels import BIG, CATALOG, CTX, Instance, lfs  # noqa: E402

HUB = Path(__file__).resolve().parent.parent

# Made-up stacks, benchmarks and domains over the catalog fixture's made-up models.
PROFILES = {
    "schema": hfp.SCHEMA,
    "stacks": {
        "lm": {"status": "active", "title": "a chat harness", "measures": ["chat"], "venv": "/v", "reads": "results-json",
               "env": {"HF_HOME": "{runs_dir}/cache"},
               "command": {"openai": "{venv}/bin/lm --model {served} --base {base} --tasks {tasks} --out {out}{limit}"}},
        "mt": {"status": "active", "title": "an embedding harness", "measures": ["embed"], "venv": "/v", "reads": "summary-json",
               "command": {"openai": "{venv}/bin/python {hub}/mt.py --base {base} --served {served} --tasks {tasks} --out {out}{prompts}",
                           "in-process": "{venv}/bin/python {hub}/mt.py --path {snapshot} --tasks {tasks} --out {out}{prompts}"}},
        "fe": {"status": "active", "title": "the hub's sets", "measures": ["chat"], "reads": "evals-json",
               "command": {"pinned": "python3 {hub}/evals.py run {tasks} --model {pin} --json"}},
        "own": {"status": "active", "title": "a repo's harness", "measures": "any", "reads": "report-rows"},
        "later": {"status": "planned", "title": "not yet", "measures": ["ner"]},
    },
    "benchmarks": {
        "b-chat": {"stack": "lm", "what": "chat tasks", "tasks": ["t1", "t2"], "metric": "acc", "limit": 5},
        "b-embed": {"stack": "mt", "what": "retrieval", "tasks": ["R1"], "metric": "ndcg_at_10"},
        "b-hub": {"stack": "fe", "what": "the hub's set", "tasks": ["set-a"], "metric": "passed"},
        "b-repo": {"stack": "own", "repo": "alpha", "what": "alpha's own", "metric": "accuracy",
                   "command": "make bench MODEL={served} REPORT=out/{slug}.json", "report": "{repo_dir}/out/{slug}.json",
                   "rows": "subsets", "key": "subset", "value": "accuracy"},
        "b-later": {"stack": "later", "status": "planned", "what": "entities"},
    },
    "specializations": {
        "general": {"title": "everything", "roles": {
            "chat": {"capability": "chat", "candidates": ["chat-1", "tiny"], "benchmarks": ["b-chat", "b-hub"]},
            "embed": {"capability": "embed", "candidates": ["emb-1"], "benchmarks": ["b-embed"]},
            "ner": {"capability": "ner", "candidates": ["ner-1"], "benchmarks": ["b-later"]}},
            "considered": {"someone/Domain-7B": "outside trust.publishers"}},
    },
    "profiles": {
        "alpha": {"state": "env", "specializations": ["general"], "env": {"BASE": "{ollama}"},
                  "roles": {"chat": {"model": "tiny", "via": "ollama", "candidates": ["chat-1"], "env": {"MODEL": "{served}"},
                                     "gate": "b-repo"},
                            "embed": {"model": "emb-1", "env": {"EMBED": "{served}@{base}"}},
                            "ner": {"candidates": ["ner-1"], "blocked": "no extractor yet"}}},
        "beta": {"state": "optional", "specializations": ["general"], "roles": {"chat": {"candidates": ["chat-1"]}}},
    },
}


def profiles(**changes) -> dict:
    p = copy.deepcopy(PROFILES)
    for k, v in changes.items():
        p[k] = v
    return p


class ProfileInstance(Instance):
    """A temporary checkout whose profiles are this file's."""

    def __init__(self, prof: dict | None = None):
        super().__init__()
        self.write("_data/hf_profiles.yml", yaml.safe_dump(prof or PROFILES, sort_keys=False))


class ValidateTests(unittest.TestCase):
    def problems(self, p: dict) -> list[str]:
        return hfp.validate(p, CATALOG, CTX)

    def test_the_fixture_is_sound(self):
        self.assertEqual(self.problems(profiles()), [])

    def test_names_must_resolve(self):
        p = profiles()
        p["profiles"]["alpha"]["roles"]["chat"]["candidates"] = ["ghost"]
        p["profiles"]["alpha"]["roles"]["chat"]["gate"] = "nope"
        p["profiles"]["gamma"] = {"state": "env", "specializations": ["nowhere"], "roles": {}}
        p["specializations"]["general"]["roles"]["chat"]["benchmarks"].append("missing")
        p["benchmarks"]["b-chat"]["stack"] = "absent"
        text = "\n".join(self.problems(p))
        for needle in ("'ghost' is neither a catalog model nor an Ollama library tag", "benchmark 'nope'",
                       "profiles.gamma: not a registry repo", "specialization 'nowhere'", "benchmark 'missing'",
                       "stack 'absent' is not in stacks"):
            self.assertIn(needle, text)

    def test_a_model_must_have_the_roles_capability(self):
        p = profiles()
        p["specializations"]["general"]["roles"]["embed"]["candidates"].append("chat-1")
        p["profiles"]["alpha"]["roles"]["ner"]["candidates"] = ["emb-1"]
        text = "\n".join(self.problems(p))
        self.assertIn("chat-1 is chat, not embed", text)
        self.assertIn("emb-1 is embed, not ner", text)

    def test_a_runtime_must_be_able_to_serve_the_format(self):
        p = profiles()
        p["profiles"]["alpha"]["roles"]["ner"]["via"] = "llama-server"
        p["profiles"]["beta"]["roles"]["chat"]["via"] = "lib"
        text = "\n".join(self.problems(p))
        self.assertIn("ner-1 cannot be served through llama-server", text)
        self.assertIn("chat-1 cannot be served through lib", text)

    def test_a_benchmark_must_measure_the_role(self):
        p = profiles()
        p["specializations"]["general"]["roles"]["embed"]["benchmarks"] = ["b-chat"]
        self.assertIn("b-chat runs on lm, which does not measure embed", "\n".join(self.problems(p)))

    def test_templates_and_variables_use_known_placeholders(self):
        p = profiles()
        p["stacks"]["lm"]["command"]["openai"] += " {secret}"
        p["profiles"]["alpha"]["env"]["X"] = "{served}"
        p["profiles"]["alpha"]["roles"]["embed"]["env"]["Y"] = "{nowhere}"
        p["profiles"]["alpha"]["roles"]["ner"]["env"] = {"Z": "{served}"}
        text = "\n".join(self.problems(p))
        self.assertIn("{secret}", text)
        self.assertIn("env X uses {served}; a profile-wide variable", text)
        self.assertIn("env Y uses {nowhere}", text)
        self.assertIn("roles.ner: env without a model to fill it", text)

    def test_roles_must_come_from_a_specialization_and_name_something(self):
        p = profiles()
        p["profiles"]["beta"]["roles"]["dance"] = {"candidates": ["chat-1"]}
        p["profiles"]["beta"]["roles"]["chat"] = {}
        text = "\n".join(self.problems(p))
        self.assertIn("no specialization of beta has a dance role", text)
        self.assertIn("profiles.beta.roles.chat: names neither a model nor candidates", text)

    def test_active_benchmarks_and_stacks_are_complete(self):
        p = profiles()
        p["benchmarks"]["b-chat"]["tasks"] = []
        p["benchmarks"]["b-repo"].pop("report")
        p["benchmarks"]["b-later"]["status"] = "active"
        p["stacks"]["lm"]["reads"] = "tea-leaves"
        text = "\n".join(self.problems(p))
        self.assertIn("benchmarks.b-chat: names no tasks", text)
        self.assertIn("a repo's harness names its report", text)
        self.assertIn("benchmarks.b-later: active, on the planned stack later", text)
        self.assertIn("stacks.lm: reads must be one of", text)

    def test_a_cut_flow_mapping_is_found(self):
        p = profiles()
        p["profiles"]["alpha"]["roles"]["ner"] = yaml.safe_load("{ candidates: [ner-1], blocked: spaCy, eyecite and more }")
        self.assertIn("profiles.alpha.roles.ner: 'eyecite and more' has no value", "\n".join(self.problems(p)))

    def test_recorded_runs_must_name_what_exists(self):
        runs = [{"date": "2026-12-20", "benchmark": "b-chat", "model": "chat-1", "score": 0.5},
                {"date": "yesterday", "benchmark": "b-none", "model": "ghost", "score": "high"}]
        text = "\n".join(hfp.validate_runs(runs, profiles(), CATALOG))
        for needle in ("runs[1]: benchmark 'b-none'", "runs[1]: model 'ghost'", "runs[1]: score", "runs[1]: date"):
            self.assertIn(needle, text)
        self.assertNotIn("runs[0]", text)


class ReferenceTests(unittest.TestCase):
    def test_a_catalog_model_and_an_ollama_tag(self):
        r = hfp.ref(CATALOG, "chat-1")
        self.assertEqual((r["kind"], r["runtime"], r["format"]), ("hub", "llama-server", "gguf"))
        t = hfp.ref(CATALOG, "tiny")
        self.assertEqual((t["kind"], t["name"], t["capability"]), ("ollama", "tiny:latest", "chat"))
        self.assertIsNone(hfp.ref(CATALOG, "ghost"))

    def test_the_name_each_runtime_knows_a_model_by(self):
        c = copy.deepcopy(CATALOG)
        c["runtimes"]["ollama"]["import_prefix"] = "fleet/"
        chat, tiny, ner = hfp.ref(c, "chat-1"), hfp.ref(c, "tiny"), hfp.ref(c, "ner-1")
        self.assertEqual(hfp.served_name(c, chat, "llama-server"), "chat-1")
        self.assertEqual(hfp.served_name(c, chat, "ollama"), "fleet/chat-1", "a Hub GGUF imported into Ollama")
        self.assertEqual(hfp.served_name(c, tiny, "ollama"), "tiny:latest")
        self.assertEqual(hfp.served_name(c, ner, "lib"), "lab/Ner-1", "a library loads it by its repository")
        self.assertEqual(hfp.vias(chat), ("llama-server", "ollama"))
        self.assertEqual(hfp.vias(tiny), ("ollama",))


class WiringTests(unittest.TestCase):
    def setUp(self):
        self.i = ProfileInstance()

    def tearDown(self):
        self.i.close()

    def test_env_fills_the_profile_and_each_roles_model(self):
        self.assertEqual(hfp.env(self.i.root, "alpha"), {"BASE": "http://127.0.0.1:3", "MODEL": "tiny:latest",
                                                         "EMBED": "emb-1@http://127.0.0.1:2"})
        self.assertEqual(hfp.env(self.i.root, "alpha", where="fleet")["EMBED"], "emb-1@http://llama:8080")
        with self.assertRaises(hfp.ProfileError):
            hfp.env(self.i.root, "nobody")

    def test_a_server_with_no_address_from_there_is_refused_not_left_empty(self):
        with self.assertRaisesRegex(hfp.ProfileError, r"BASE needs ollama, which has no address from fleet-net"):
            hfp.env(self.i.root, "alpha", where="fleet-net")
        c = copy.deepcopy(self.i.catalog)
        for rt in ("ollama", "llama-server"):
            c["runtimes"][rt]["fleet_net_url"] = f"http://fleet-{rt}:1"
        self.i.write("_data/hf_models.yml", yaml.safe_dump(c, sort_keys=False))
        self.assertEqual(hfp.env(self.i.root, "alpha", where="fleet-net")["EMBED"], "emb-1@http://fleet-llama-server:1")

    def test_hub_ids_are_what_a_profile_pulls(self):
        self.assertEqual(hfp.hub_ids(self.i.root, "alpha"), ["emb-1"], "an Ollama library model is not pulled from the Hub")
        self.assertEqual(hfp.hub_ids(self.i.root, "alpha", candidates=True), ["chat-1", "emb-1", "ner-1"])
        self.assertEqual(hfp.hub_ids(self.i.root, "alpha", candidates=True, roles=["ner"]), ["ner-1"])


class EvalTests(unittest.TestCase):
    def setUp(self):
        self.i = ProfileInstance()

    def tearDown(self):
        self.i.close()

    def plan(self, *args, **kw):
        return hfp.eval_plan(self.i.root, *args, stamp="T", **kw)

    def test_a_profile_role_is_measured_on_its_gate_and_its_specializations_benchmarks(self):
        p = self.plan("alpha", "chat")
        pairs = [(r["model"], r["benchmark"]) for r in p["runs"]]
        self.assertEqual(pairs, [("tiny:latest", "b-repo"), ("tiny:latest", "b-chat"), ("tiny:latest", "b-hub"),
                                 ("chat-1", "b-repo"), ("chat-1", "b-chat"), ("chat-1", "b-hub")])
        by = {(r["model"], r["benchmark"]): r for r in p["runs"]}
        lm = by[("chat-1", "b-chat")]
        self.assertEqual(lm["command"], f"/v/bin/lm --model fleet/chat-1 --base http://127.0.0.1:3 --tasks t1,t2 "
                                        f"--out {lm['out']} --limit 5")
        self.assertTrue(lm["out"].endswith("/b-chat/chat-1/T"))
        self.assertEqual(lm["env"]["HF_HOME"].split("/")[-1], "cache")
        repo = by[("tiny:latest", "b-repo")]
        self.assertEqual(repo["command"], "make bench MODEL=tiny:latest REPORT=out/tiny_latest.json")
        self.assertTrue(repo["report"].endswith("/projects/alpha/out/tiny_latest.json"))
        self.assertTrue(by[("chat-1", "b-repo")]["report"].endswith("/out/fleet_chat-1.json"), "an import's slash is no directory")
        self.assertEqual(repo["cwd"], str(self.i.root / "projects" / "alpha"))
        self.assertIsNone(by[("tiny:latest", "b-hub")]["skip"], "tiny is pinned: the hub's sets run on it")
        self.assertIn("python3 ", by[("tiny:latest", "b-hub")]["command"])
        self.assertIn("not pinned", by[("chat-1", "b-hub")]["skip"])

    def test_limits_full_and_planned(self):
        self.assertEqual(self.plan("alpha", "chat", models=["chat-1"], benchmarks=["b-chat"], full=True)["runs"][0]["limit"], 0)
        self.assertEqual(self.plan("alpha", "chat", models=["chat-1"], benchmarks=["b-chat"], limit=9)["runs"][0]["limit"], 9)
        later = self.plan("general", "ner")["runs"][0]
        self.assertIn("b-later is planned", later["skip"])
        self.assertIsNone(later["command"])

    def test_an_embedder_through_a_server_or_from_the_store_with_its_prompts(self):
        c = copy.deepcopy(self.i.catalog)
        c["models"]["emb-1"]["prompts"] = {"query": "Instruct: find it\nQuery: "}
        self.i.write("_data/hf_models.yml", yaml.safe_dump(c, sort_keys=False))
        served = self.plan("alpha", "embed")["runs"][0]
        self.assertIn("--base http://127.0.0.1:2 --served emb-1", served["command"])
        self.assertIn("--query-prompt 'Instruct: find it\nQuery: '", served["command"])
        p = copy.deepcopy(PROFILES)
        p["profiles"]["alpha"]["roles"]["embed"]["via"] = "lib"
        p["stacks"]["mt"]["command"].pop("in-process")
        self.i.write("_data/hf_profiles.yml", yaml.safe_dump(p, sort_keys=False))
        self.assertIn("no way to reach a model served through lib", self.plan("alpha", "embed")["runs"][0]["skip"])

    def test_unknown_targets_roles_and_benchmarks(self):
        for args, kw in ((("nobody", "chat"), {}), (("alpha", "dance"), {}), (("alpha", "chat"), {"benchmarks": ["nope"]})):
            with self.assertRaises(hfp.ProfileError):
                self.plan(*args, **kw)

    def test_readers(self):
        out = self.i.root / "lm-out"
        (out / "model").mkdir(parents=True)
        (out / "model" / "results_2026.json").write_text(json.dumps({"results": {
            "t1": {"alias": "t1", "acc,none": 0.5, "acc_stderr,none": 0.1}, "t2": {"acc,none": 0.25}, "t3": {"acc,none": 1.0}}}))
        bench = PROFILES["benchmarks"]["b-chat"]
        self.assertEqual(hfp.read_scores({"reads": "results-json", "out": str(out)}, bench), {"t1": 0.5, "t2": 0.25})
        (out / "summary.json").write_text(json.dumps({"metric": "main_score", "scores": {"R1": 0.7}}))
        self.assertEqual(hfp.read_scores({"reads": "summary-json", "out": str(out)}, {}), {"R1": 0.7})
        report = self.i.write("rep.json", json.dumps({"subsets": [{"subset": "core", "accuracy": 0.6}, {"subset": "x"}]}))
        self.assertEqual(hfp.read_scores({"reads": "report-rows", "report": str(report)}, PROFILES["benchmarks"]["b-repo"]), {"core": 0.6})
        stdout = json.dumps([{"role": "set-a", "passed": 3, "failed": 1}])
        self.assertEqual(hfp.read_scores({"reads": "evals-json"}, {}, stdout), {"set-a": 0.75})

    def test_a_run_its_record_and_the_profile_that_shows_it(self):
        p = self.plan("alpha", "chat", models=["chat-1"], benchmarks=["b-chat"])
        for r in p["runs"]:
            r["out"] = str(self.i.root / "runs" / r["benchmark"])

        def fake_run(argv, cwd=None, env=None, capture_output=True, text=True, check=False):
            out = Path(env and p["runs"][0]["out"])
            (out / "m").mkdir(parents=True, exist_ok=True)
            (out / "m" / "results_1.json").write_text(json.dumps({"results": {"t1": {"acc,none": 0.8}, "t2": {"acc,none": 0.6}}}))
            return type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        results = hfp.eval_run(self.i.root, p, run=fake_run, today="2026-12-20")
        self.assertTrue(results[0]["ok"], results[0])
        self.assertEqual(results[0]["score"], 0.7)
        self.assertEqual(hfp.record(self.i.root, hfp.run_rows(results, self.i.catalog)), 1)
        self.assertEqual(hfp.record(self.i.root, hfp.run_rows(results, self.i.catalog)), 1)
        runs = hfp.load_runs(self.i.root)
        self.assertEqual(len(runs), 2)
        self.assertEqual(runs[0]["scores"], {"t1": 0.8, "t2": 0.6})
        self.assertEqual(runs[0]["revision"], "a" * 19)
        self.assertEqual(hfp.validate_runs(runs, PROFILES, self.i.catalog), [])
        doc = hfp.profile_doc(self.i.root, "alpha", probe=False)
        chat = next(r for r in doc["roles"] if r["role"] == "chat")
        row = next(m for m in chat["models"] if m["name"] == "chat-1")
        self.assertEqual(row["scores"]["b-chat"], 0.7)
        self.assertIsNone(row["scores"]["b-repo"])
        self.assertIn("0.700", hfp.profile_text(doc))

    def test_a_failed_run_keeps_no_score(self):
        p = self.plan("alpha", "chat", models=["chat-1"], benchmarks=["b-chat"])
        p["runs"][0]["out"] = str(self.i.root / "runs" / "x")

        def failing(argv, **kw):
            return type("P", (), {"returncode": 3, "stdout": "", "stderr": "boom\nreal reason"})()

        results = hfp.eval_run(self.i.root, p, run=failing, today="2026-12-20")
        self.assertFalse(results[0]["ok"])
        self.assertEqual(results[0]["error"], "real reason")
        self.assertEqual(hfp.run_rows(results, self.i.catalog), [])


class LoadTests(unittest.TestCase):
    def setUp(self):
        self.i = ProfileInstance()

    def tearDown(self):
        self.i.close()

    def fetch(self, served_ollama=(), llama_up=True):
        def get(url):
            if url.startswith("http://127.0.0.1:3/api/tags"):
                return {"models": [{"name": n, "digest": "0" * 64} for n in ("tiny:latest", *served_ollama)]}
            if url.startswith("http://127.0.0.1:2/v1/models") and llama_up:
                return {"data": [{"id": "emb-1"}, {"id": "chat-1"}]}
            raise OSError("connection refused")
        return get

    def test_each_model_gets_the_step_it_needs(self):
        self.i.put("chat-1", "chat-1.gguf", BIG)
        self.i.put("chat-1", "proj.gguf", b'{"arch": "x"}')
        self.i.put("emb-1", "emb.gguf", b"abc")
        p = hfp.load_plan(self.i.root, "alpha", candidates=True, fetch=self.fetch())
        steps = {s["model"]: s for s in p["steps"]}
        self.assertEqual(steps["tiny:latest"]["action"], "warm")
        self.assertEqual(steps["chat-1"]["action"], "import", "a Hub GGUF the repo reaches through Ollama")
        self.assertEqual(steps["chat-1"]["served_as"], "fleet/chat-1")
        self.assertEqual(steps["emb-1"]["action"], "warm")
        self.assertEqual(steps["ner-1"]["action"], "pull", "not in the store yet")
        self.assertEqual([s["model"] for s in p["blocked"]], ["ner-1"])
        p = hfp.load_plan(self.i.root, "alpha", fetch=self.fetch(llama_up=False))
        self.assertEqual({s["model"]: s["action"] for s in p["steps"]}["emb-1"], "down")

    def test_apply_imports_then_warms_and_reports_what_failed(self):
        self.i.put("chat-1", "chat-1.gguf", BIG)
        self.i.put("chat-1", "proj.gguf", b'{"arch": "x"}')
        self.i.put("emb-1", "emb.gguf", b"abc")
        p = hfp.load_plan(self.i.root, "alpha", candidates=True, fetch=self.fetch())
        posted, imported = [], []

        def post(url, body):
            posted.append((url, body))
            if body.get("model") == "tiny:latest":
                raise OSError("Ollama went away")
            return {}

        def importer(base, name, path, digest):
            imported.append((base, name, path.name, digest))
            return {"created": name}

        done = {d["model"]: d for d in hfp.load_apply(self.i.root, p, post=post, importer=importer)}
        self.assertEqual(imported, [("http://127.0.0.1:3", "fleet/chat-1", "chat-1.gguf", lfs(BIG))],
                         "the projector is not imported: Ollama takes one GGUF")
        self.assertIn(("http://127.0.0.1:3/api/generate", {"model": "fleet/chat-1", "prompt": "", "stream": False}), posted)
        self.assertIn(("http://127.0.0.1:2/models/load", {"model": "emb-1"}), posted)
        self.assertTrue(done["chat-1"]["ok"])
        self.assertFalse(done["tiny:latest"]["ok"])
        self.assertIn("went away", done["tiny:latest"]["result"])
        self.assertFalse(done["ner-1"]["ok"], "a pull step is reported, never forced")

    def test_the_ollama_import_over_http(self):
        seen = []

        class Ollama(BaseHTTPRequestHandler):
            blobs: set = set()

            def log_message(self, *a):
                pass

            def do_HEAD(self):
                seen.append(("HEAD", self.path))
                self.send_response(200 if self.path in self.blobs else 404)
                self.end_headers()

            def do_POST(self):
                body = self.rfile.read(int(self.headers["content-length"]))
                seen.append(("POST", self.path, len(body)))
                if self.path.startswith("/api/blobs/"):
                    self.blobs.add(self.path)
                    self.send_response(201)
                    self.end_headers()
                    return
                reply = json.dumps({"status": "success"}).encode()
                self.send_response(200)
                self.send_header("content-length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

        srv = HTTPServer(("127.0.0.1", 0), Ollama)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            path = self.i.put("chat-1", "chat-1.gguf", BIG)
            base = f"http://127.0.0.1:{srv.server_port}"
            self.assertEqual(hfp.ollama_import(base, "fleet/chat-1", path, lfs(BIG)), {"pushed": True, "created": "fleet/chat-1"})
            self.assertEqual(hfp.ollama_import(base, "fleet/chat-1", path, lfs(BIG))["pushed"], False, "a blob it has is not sent again")
        finally:
            srv.shutdown()
        self.assertIn(("POST", f"/api/blobs/sha256:{lfs(BIG)}", len(BIG)), seen)
        self.assertEqual(sum(1 for s in seen if s[0] == "POST" and s[1] == "/api/create"), 2)


class CliTests(unittest.TestCase):
    def test_the_cli(self):
        i = ProfileInstance()
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                for argv in (["profile"], ["profile", "alpha", "--offline"], ["specialization", "general", "--offline"],
                             ["eval", "alpha", "--role", "chat"], ["env", "alpha", "--from", "fleet"], ["check"],
                             ["plan", "--profile", "alpha", "--candidates", "--json"]):
                    self.assertEqual(hf.main(["--root", str(i.root), *argv]), 0, argv)
            text = out.getvalue()
            self.assertIn("considered and not taken", text)
            self.assertIn("MODEL=tiny:latest", text)
            self.assertIn("dry run. `--run` runs each command", text)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(hf.main(["--root", str(i.root), "eval", "alpha", "--role", "chat", "--record"]), 2)
                self.assertEqual(hf.main(["--root", str(i.root), "profile", "nobody"]), 2)
        finally:
            i.close()


class CommittedTests(unittest.TestCase):
    """The profiles in the tree: sound against the catalog, the registry and the
    settings; every repo the catalog serves has one; the module names no model,
    benchmark or stack."""

    def test_the_committed_profiles_are_sound(self):
        cat, ctx = hf.load(HUB), hf.context(HUB)
        prof = hfp.load(HUB)
        self.assertEqual(hfp.validate(prof, cat, ctx), [])
        self.assertEqual(hfp.validate_runs(hfp.load_runs(HUB), prof, cat), [])

    def test_every_consumer_in_the_catalog_has_a_profile(self):
        cat, prof = hf.load(HUB), hfp.load(HUB)
        consumers = {c for m in hf.models(cat).values() for c in m.get("consumers") or []}
        self.assertEqual(sorted(consumers - set(prof["profiles"])), [])

    def test_every_active_benchmark_names_tasks_its_stack_knows_how_to_run(self):
        prof = hfp.load(HUB)
        for bid, b in prof["benchmarks"].items():
            st = prof["stacks"][b["stack"]]
            if b.get("status", "active") == "active" and st["reads"] != "report-rows":
                self.assertTrue(st.get("command"), bid)

    def test_the_module_names_no_model_benchmark_or_stack(self):
        src = (HUB / "tools/fleetcore/hfprofiles.py").read_text(encoding="utf-8")
        cat, prof = hf.load(HUB), hfp.load(HUB)
        names = set(hf.models(cat)) | set(cat["ollama_library"]) | set(prof["benchmarks"]) | set(prof["specializations"])
        names |= {s for s in prof["stacks"] if s not in ("repo",)}
        hits = [n for n in names if re.search(r"[\"']" + re.escape(n) + r"[\"']", src)]
        self.assertEqual(hits, [], "a model, benchmark or stack belongs in the data files, not in the module")

    def test_the_documents_are_serialisable(self):
        prof = hfp.load(HUB)
        for repo in prof["profiles"]:
            json.dumps(hfp.profile_doc(HUB, repo, probe=False))
        for name in prof["specializations"]:
            json.dumps(hfp.specialization_doc(HUB, name, probe=False))


if __name__ == "__main__":
    unittest.main()
