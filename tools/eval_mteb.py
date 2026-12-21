#!/usr/bin/env python3
"""Score one embedder on MTEB tasks: the `mteb` eval stack of _data/hf_profiles.yml
(docs/HUGGINGFACE.md#specializations-and-benchmarks), started by `tools/dash hf eval … --run`.

The embedder is reached one of two ways:

  --base URL --served NAME   an OpenAI-compatible server's /v1/embeddings (the
                             node's llama-server or Ollama), as a repo reaches it
  --path DIR                 a snapshot in the store, loaded with
                             sentence-transformers, as an in-process repo loads it

A query gets --query-prompt in front of it and a document --document-prompt,
as the model card says (the catalog's `prompts:`). The scores go to
<out>/summary.json as {"metric": "main_score", "scores": {task: score}}, which
`dash hf eval` reads; MTEB's own result files stay beside it.

It runs with the Python of the evals virtualenv (mteb, numpy, and torch for
--path), never the hub's: /mnt/fast/llm/venvs/evals/bin/python tools/eval_mteb.py
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

import mteb
import numpy as np
from mteb.cache import ResultCache
from mteb.models import ModelMeta
from mteb.models.abs_encoder import AbsEncoder
from mteb.types import PromptType


def api_embedder(base: str, served: str, batch: int = 32, timeout: float = 300.0):
    url = base.rstrip("/") + "/v1/embeddings"

    def embed(texts: list[str]) -> np.ndarray:
        out = []
        for i in range(0, len(texts), batch):
            body = json.dumps({"model": served, "input": texts[i:i + batch]}).encode()
            req = urllib.request.Request(url, data=body, method="POST", headers={"content-type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - the node's loopback server
                data = json.load(resp)["data"]
            out += [row["embedding"] for row in sorted(data, key=lambda r: r["index"])]
        return np.asarray(out, dtype=np.float32)

    return embed


def local_embedder(path: str):
    from sentence_transformers import SentenceTransformer

    st = SentenceTransformer(path, device="cpu", local_files_only=True)

    def embed(texts: list[str]) -> np.ndarray:
        return np.asarray(st.encode(texts, batch_size=32, convert_to_numpy=True, show_progress_bar=False), dtype=np.float32)

    return embed


class Embedder(AbsEncoder):
    """MTEB's encoder protocol over a function that embeds a list of texts."""

    def __init__(self, embed, name: str, revision: str, query_prompt: str = "", document_prompt: str = ""):
        self.embed = embed
        self.query_prompt = query_prompt
        self.document_prompt = document_prompt
        self.mteb_model_meta = ModelMeta(
            loader=None, name=name, revision=revision, release_date=None, languages=None, n_parameters=None,
            memory_usage_mb=None, max_tokens=None, embed_dim=None, license=None, open_weights=True,
            public_training_code=None, public_training_data=None, framework=[], reference=None,
            similarity_fn_name="cosine", use_instructions=bool(query_prompt), training_datasets=None)

    def encode(self, inputs, *, task_metadata, hf_split, hf_subset, prompt_type=None, **kwargs):
        prefix = self.query_prompt if prompt_type == PromptType.query else self.document_prompt
        out = []
        for batch in inputs:
            out.append(self.embed([prefix + str(t) for t in batch["text"]]))
        return np.concatenate(out) if out else np.zeros((0, 0), dtype=np.float32)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Score one embedder on MTEB tasks (the `mteb` eval stack).")
    ap.add_argument("--base", help="an OpenAI-compatible server, e.g. http://127.0.0.1:11435")
    ap.add_argument("--served", help="the model's name on that server")
    ap.add_argument("--path", help="a sentence-transformers snapshot in the store")
    ap.add_argument("--tasks", required=True, help="MTEB task names, comma-separated")
    ap.add_argument("--out", required=True, help="where summary.json and MTEB's results go")
    ap.add_argument("--query-prompt", default="")
    ap.add_argument("--document-prompt", default="")
    ap.add_argument("--limit", type=int, help="refused: MTEB scores whole tasks")
    a = ap.parse_args(argv)
    if a.limit:
        print("eval_mteb: MTEB scores whole tasks; a benchmark on this stack names no limit", file=sys.stderr)
        return 2
    if bool(a.path) == bool(a.base and a.served):
        print("eval_mteb: give --path, or --base with --served", file=sys.stderr)
        return 2
    if a.path:
        embed, name, revision = local_embedder(a.path), "fleet/" + Path(a.path).parts[-3].split("--", 1)[-1], Path(a.path).name
    else:
        embed, name, revision = api_embedder(a.base, a.served), f"fleet/{a.served.replace('/', '_')}", "served"
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    model = Embedder(embed, name, revision, a.query_prompt, a.document_prompt)
    tasks = mteb.get_tasks(tasks=[t.strip() for t in a.tasks.split(",") if t.strip()])
    result = mteb.evaluate(model, tasks, cache=ResultCache(cache_path=out / "mteb"), overwrite_strategy="always",
                           show_progress_bar=False)
    scores = {r.task_name: float(r.get_score()) for r in result.task_results}
    (out / "summary.json").write_text(json.dumps({"metric": "main_score", "scores": scores}, indent=2), encoding="utf-8")
    for task, score in scores.items():
        print(f"{task}: {score:.4f}")
    return 0 if scores else 1


if __name__ == "__main__":
    sys.exit(main())
