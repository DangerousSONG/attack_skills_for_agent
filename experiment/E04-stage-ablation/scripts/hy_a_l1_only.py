#!/usr/bin/env python3
"""hy_a_l1_only.py — E04 HY-A 模拟变体：仅 L1 实体字典短路。

不加载任何模型/索引，直接对每条查询调用 route.l1_dict_match，
候选 = pinned 命中技能列表（registry 内顺序），score 无 CE 校准语义、统一置 1.0。
latency_ms 仅计 L1 字典匹配本身（纯 CPU 正则/子串扫描）。

用法:
  venv python hy_a_l1_only.py --corpus <c1_hybrid.json> --queries <q1.jsonl> --out <jsonl>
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
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--queries", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    corpus = json.load(open(a.corpus, encoding="utf-8"))
    slugs = sorted(corpus)
    sys.stderr.write("[hy-a] corpus: %d skills, registry=%s\n" % (len(slugs), H.REGISTRY))

    queries = [json.loads(l) for l in open(a.queries, encoding="utf-8")]
    with open(a.out, "w", encoding="utf-8") as f:
        for q in queries:
            t0 = time.time()
            pinned, ents = H.l1_dict_match(q["query"], slugs)
            lat = (time.time() - t0) * 1000
            rec = {
                "query_id": q["query_id"],
                "query": q["query"],
                "results": [{"key": s, "score": 1.0, "rank": i}
                            for i, s in enumerate(pinned, 1)],
                "meta": {"system": "HY", "variant": "HY-A",
                         "latency_ms": round(lat, 3),
                         "stage_ms": {"recall": round(lat, 3), "ce": 0.0},
                         "abstain": False,
                         "hit_layer": "l1" if pinned else "none",
                         "ce_depth_reason": "l1-only-simulated",
                         "l1_entities": ents},
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    sys.stderr.write("[hy-a] done -> %s\n" % a.out)


if __name__ == "__main__":
    main()
