#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hy_batch_dump.py — HY 批量路由，输出统一结果 JSONL（E03）。

与 skill-hybrid/eval_hybrid.py 同一代码路径（HybridRouter.route），
但保留每条查询的完整 top-k 候选与 hit_layer/ce_depth_reason/abstain，
供与 SF 结果做逐查询对比与统一指标计算。

用法（仓库根目录，venv python）:
  SKILL_EXCLUDE_DIRS=SF,experiment,bench,SR \
    /home/panjiahao/safe-range/PentestAgent/venv/bin/python \
    experiment/E03-attack-domain-goldset/hy_batch_dump.py \
    --queries experiment/E03-attack-domain-goldset/data/q3.jsonl \
    --out experiment/E03-attack-domain-goldset/outputs/hy_c3.jsonl --top-k 20
"""
import argparse
import json
import os
import sys
import time

ROOT = '/home/panjiahao/safe-range/attack_skills_for_agent'
sys.path.insert(0, os.path.join(ROOT, 'skill-hybrid'))
import route as H  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--queries', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--top-k', type=int, default=20)
    a = ap.parse_args()

    router = H.HybridRouter()
    queries = [json.loads(l) for l in open(a.queries, encoding='utf-8')]
    with open(a.out, 'w', encoding='utf-8') as f:
        for i, q in enumerate(queries, 1):
            t0 = time.time()
            r = router.route(q['query'], top=a.top_k)
            lat = (time.time() - t0) * 1000
            rec = {
                'query_id': q['query_id'],
                'query': q['query'],
                'results': [{'key': c['slug'], 'score': float(c['score']),
                             'rank': i2}
                            for i2, c in enumerate(r['candidates'], 1)],
                'meta': {'system': 'HY', 'variant': 'HY-full',
                         'latency_ms': round(lat, 1),
                         'abstain': r['abstain'],
                         'hit_layer': r['hit_layer'],
                         'ce_depth': r['meta']['ce_depth'],
                         'ce_depth_reason': r['meta']['ce_depth_reason'],
                         'l1_entities': r['l1_entities']},
            }
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
            f.flush()
            if i % 10 == 0:
                sys.stderr.write('[hy-dump] %d/%d\n' % (i, len(queries)))
    sys.stderr.write('[hy-dump] done -> %s\n' % a.out)


if __name__ == '__main__':
    main()
