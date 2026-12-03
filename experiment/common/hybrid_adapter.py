#!/usr/bin/env python3
"""hybrid_adapter.py — skill-hybrid 批量评测适配器。

monkeypatch route.load_corpus 注入指定语料，重定向索引产物到 --workdir
（避免覆盖 skill-hybrid/ 下攻击域私有索引），输出统一结果 JSONL。

用法:
  python3 experiment/common/hybrid_adapter.py \
    --corpus experiment/common/data/c1_hybrid.json \
    --queries experiment/common/data/q1.jsonl \
    --workdir experiment/E01-skillsbench-small-pool/work_hybrid \
    --top 20 --out <out.jsonl> [--no-rerank] [--ce-depth auto|N] [--tau 0.05] \
    [--pool 40] [--empty-registry]

输出行: {"query_id","query","results":[{"key","score","rank"}],
         "meta":{"system":"HY","variant","latency_ms","stage_ms":{"recall","ce"},
                 "abstain","hit_layer","ce_depth_reason","l1_entities"}}
"""
import argparse
import json
import os
import sys
import time

ROOT = "/home/panjiahao/safe-range/attack_skills_for_agent"
sys.path.insert(0, os.path.join(ROOT, "skill-hybrid"))
import route as H  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True, help="HY 语料 JSON: {key:{name,description,path}}")
    ap.add_argument("--queries", required=True, help="JSONL: {query_id, query}")
    ap.add_argument("--workdir", required=True, help="索引产物目录（每语料独立）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--pool", type=int, default=H.POOL)
    ap.add_argument("--ce-depth", default="auto")
    ap.add_argument("--tau", type=float, default=H.TAU)
    ap.add_argument("--no-rerank", action="store_true")
    ap.add_argument("--empty-registry", action="store_true")
    ap.add_argument("--variant", default="HY-full")
    a = ap.parse_args()

    os.makedirs(a.workdir, exist_ok=True)
    H.INDEX_PKL = os.path.join(a.workdir, "_retrieval_index.pkl")
    H.INDEX_DIR = os.path.join(a.workdir, "_index")
    if a.empty_registry:
        reg = os.path.join(a.workdir, "empty_registry.json")
        json.dump({"entities": []}, open(reg, "w"))
        H.REGISTRY = reg

    corpus = json.load(open(a.corpus, encoding="utf-8"))
    docs = {k: (v["name"], v["description"], "", v.get("path", ""))
            for k, v in corpus.items()}
    H.load_corpus = lambda: docs
    sys.stderr.write("[adapter] corpus: %d skills\n" % len(docs))

    router = H.HybridRouter()
    depth = "auto" if a.ce_depth == "auto" else int(a.ce_depth)
    queries = [json.loads(l) for l in open(a.queries, encoding="utf-8")]
    with open(a.out, "w", encoding="utf-8") as f:
        for i, q in enumerate(queries, 1):
            t0 = time.time()
            r = router.route(q["query"], top=a.top, pool=a.pool, ce_depth=depth,
                             tau=a.tau, rerank=not a.no_rerank)
            lat = (time.time() - t0) * 1000
            rec = {
                "query_id": q["query_id"],
                "query": q["query"],
                "results": [{"key": c["slug"], "score": c["score"], "rank": i2}
                            for i2, c in enumerate(r["candidates"], 1)],
                "meta": {"system": "HY", "variant": a.variant,
                         "latency_ms": round(lat, 1),
                         "stage_ms": {"recall": r["meta"]["recall_ms"],
                                      "ce": r["meta"]["ce_ms"]},
                         "abstain": r["abstain"], "hit_layer": r["hit_layer"],
                         "ce_depth_reason": r["meta"]["ce_depth_reason"],
                         "l1_entities": r["l1_entities"]},
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if i % 10 == 0:
                sys.stderr.write("[adapter] %d/%d\n" % (i, len(queries)))
    sys.stderr.write("[adapter] done -> %s\n" % a.out)


if __name__ == "__main__":
    main()
