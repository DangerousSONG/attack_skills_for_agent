#!/usr/bin/env python3
"""sf_batch_adapter.py — SkillFlow 批量评测适配器（进程内常驻，只加载一次模型）。

必须在 SF 目录下用 uv 运行:
  cd SF && uv run python ../experiment/common/sf_batch_adapter.py \
    --config <config.json> --index-dir <索引目录> \
    --queries ../experiment/common/data/q1.jsonl --out <out.jsonl> \
    [--top-k 20] [--no-rerank] [--no-deep] [--variant 名字]

输出行: {"query_id","query","results":[{"key","score","rank"}],
         "meta":{"system":"SF","variant","latency_ms"}}
"""
import argparse
import json
import sys
import time
from pathlib import Path

from skill_flow.config import load_config
from skill_flow.index.encoder import Encoder
from skill_flow.models.core import SkillFlow
from skill_flow.reranker.reranker import Reranker
from skill_flow.retriever.retriever import IndexSearcher


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--index-dir", default=None)
    ap.add_argument("--queries", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--top-k", type=int, default=20)
    ap.add_argument("--no-rerank", action="store_true")
    ap.add_argument("--no-deep", action="store_true")
    ap.add_argument("--variant", default="SF")
    ap.add_argument("--inject", default=None,
                    help="GT 注入 JSON: {key:{name,description,path}}，"
                         "评测时动态注入索引（等价 SF harness 的 augment）")
    a = ap.parse_args()

    config = load_config(Path(a.config))
    index_dir = Path(a.index_dir or config.index.output_index_path)
    encoder = Encoder(config.models.retriever)
    searcher = IndexSearcher(index_dir, encoder, config.models.retriever)
    if a.inject:
        corpus = json.load(open(a.inject, encoding="utf-8"))
        keys = list(corpus)
        searcher.augment(keys, [corpus[k]["description"] for k in keys])
        searcher.add_descriptions({k: corpus[k]["description"] for k in keys})
        contents = {}
        for k in keys:
            p = corpus[k].get("path") or ""
            if p and Path(p).exists():
                contents[k] = Path(p).read_text(encoding="utf-8", errors="replace")
        searcher.add_contents(contents)
        sys.stderr.write("[sf-adapter] injected %d GT skills\n" % len(keys))
    reranker = None if a.no_rerank else (
        Reranker(config.models.reranker) if config.models.reranker.enabled else None)
    deep = None
    if reranker and not a.no_deep and config.models.deep_reranker.enabled:
        deep = Reranker(config.models.deep_reranker)
    sf = SkillFlow(searcher, reranker, deep, None)
    sys.stderr.write("[sf-adapter] ready: %s variant=%s\n" % (index_dir, a.variant))

    queries = [json.loads(l) for l in open(a.queries, encoding="utf-8")]
    with open(a.out, "w", encoding="utf-8") as f:
        for i, q in enumerate(queries, 1):
            t0 = time.time()
            results = sf.search(q["query"], top_k=a.top_k)
            lat = (time.time() - t0) * 1000
            rec = {
                "query_id": q["query_id"],
                "query": q["query"],
                "results": [{"key": r.key, "score": float(r.score), "rank": i2}
                            for i2, r in enumerate(results, 1)],
                "meta": {"system": "SF", "variant": a.variant,
                         "latency_ms": round(lat, 1)},
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if i % 10 == 0:
                sys.stderr.write("[sf-adapter] %d/%d\n" % (i, len(queries)))
    sys.stderr.write("[sf-adapter] done -> %s\n" % a.out)


if __name__ == "__main__":
    main()
