# -*- coding: utf-8 -*-
"""离线检索评测: 对任意检索端点打 golden set, 产出 Hit@K / Recall@K / NDCG@10 / MRR / 延迟。

契约对齐 baselines/*/adapter 的 /search|/tree_search:
    POST {query, top_k} -> {candidates[{slug,...}], meta{latency_ms,...}}
    (POST 404/405 时回退 GET ?query=&top_k=)

graded gain: tier1(Skill 工具加载)=2, tier2(Read SKILL.md)=1, tier3 不计。
binary 口径: relevant_skills 全员平等(兼容旧 golden set)。

用法:
    python baselines/eval_retrieval.py --golden-set golden_set.json \
        --endpoint http://127.0.0.1:8791/tree_search --out results/a5.json

增量缓存: 每条查询的原始响应存 --cache-dir(默认 <out>.cache/), 重跑跳过已完成,
被 timeout 杀掉后直接重跑即可续跑。v1 golden set 查询是整段任务描述(5k-17k 字),
超出检索端点 query 长度上限, 默认截断到 --max-query-len(默认 1500, 冒烟口径;
v2 golden set 会是短自然语言查询, 不受此限)。
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

import requests

HIT_KS = (1, 3, 5)
RECALL_K = 5
NDCG_K = 10
# 扩展指标集 (与通用域 3.1 节协议对齐, 2026-12-07): 多记论文时取舍
NDCG_KS = (1, 3, 10)          # nDCG@1/3/10 (graded gain)
PREC_KS = (3, 5)              # Precision@3/5 (binary)
RECALL_KS = (5, 10, 20, 50)   # Recall@K; 受候选列表长度限制时按实际截断
FULLCOV_KS = (3, 5, 10)       # FullCoverage@K: 全部相关技能(graded>0)落入 top-K
MRR_K = 10                    # MRR 截断位 (同事协议 MRR@10)


def load_golden(path):
    d = json.load(open(path, encoding='utf-8'))
    return d['queries'] if isinstance(d, dict) and 'queries' in d else d


def truncate(q, n):
    q = ' '.join(q.split())
    return q if len(q) <= n else q[:n]


def call_endpoint(endpoint, query, top_k, timeout):
    t0 = time.time()
    try:
        r = requests.post(endpoint, json={'query': query, 'top_k': top_k},
                          timeout=timeout)
        if r.status_code in (404, 405):
            r = requests.get(endpoint, params={'query': query, 'top_k': top_k},
                             timeout=timeout)
    except requests.exceptions.Timeout:
        return None, time.time() - t0, 'timeout'
    except requests.exceptions.ConnectionError as e:
        return None, time.time() - t0, 'conn_error: %s' % e
    wall = time.time() - t0
    if r.status_code != 200:
        return None, wall, 'http %d: %s' % (r.status_code, r.text[:200])
    try:
        return r.json(), wall, None
    except ValueError:
        return None, wall, 'bad json'


def dcg(gains):
    return sum(g / math.log2(i + 2) for i, g in enumerate(gains))


def eval_query(resp, qdef):
    cands = [c.get('slug', '') for c in (resp or {}).get('candidates', [])]
    if 'grades' in qdef:
        # v2 格式: {grades: {slug: 3|2|1}}, gain 即分档
        gain_of = {s: int(g) for s, g in qdef['grades'].items() if int(g) > 0}
        rel_bin = set(gain_of)
    else:
        # v1 兼容: relevant_skills + detail.tier(tier1->gain2, tier2->gain1)
        detail = qdef.get('detail', {})
        rel_bin = set(qdef.get('relevant_skills', []))
        gain_of = {}
        for s in rel_bin:
            tier = detail.get(s, {}).get('tier', 2)
            gain_of[s] = 2 if tier == 1 else 1
    out = {'n_rel': len(rel_bin), 'n_cands': len(cands)}
    # nDCG@K (graded gain)
    for k in NDCG_KS:
        gains = [gain_of.get(s, 0) for s in cands[:k]]
        ideal = sorted(gain_of.values(), reverse=True)[:k]
        out['ndcg@%d' % k] = dcg(gains) / (dcg(ideal) or 1.0)
    # 兼容旧键名
    out['ndcg@10_bin'] = dcg([1 if s in rel_bin else 0 for s in cands[:NDCG_K]]) / (
        dcg([1] * min(len(rel_bin), NDCG_K)) or 1.0)
    # Hit@K / Recall@K / Precision@K / FullCoverage@K (binary)
    for k in HIT_KS:
        out['hit@%d' % k] = 1 if any(s in rel_bin for s in cands[:k]) else 0
    for k in RECALL_KS:
        out['recall@%d' % k] = (len(rel_bin & set(cands[:k])) / len(rel_bin)
                                if rel_bin else 0.0)
    for k in PREC_KS:
        out['precision@%d' % k] = (len(rel_bin & set(cands[:k])) / k
                                   if rel_bin else 0.0)
    for k in FULLCOV_KS:
        out['fullcov@%d' % k] = 1 if rel_bin and rel_bin.issubset(set(cands[:k])) else 0
    # MRR@MRR_K
    rr = 0.0
    for i, s in enumerate(cands[:MRR_K]):
        if s in rel_bin:
            rr = 1.0 / (i + 1)
            break
    out['mrr'] = rr
    out['oracle_cover'] = 1 if rel_bin and rel_bin.issubset(set(cands)) else 0
    return out


def bootstrap_ci(vals, n_iter=2000, seed=42):
    import random
    rng = random.Random(seed)
    n = len(vals)
    if n < 2:
        return (0.0, 0.0)
    means = []
    for _ in range(n_iter):
        sample = [vals[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    return (means[int(0.025 * n_iter)], means[min(n_iter - 1, int(0.975 * n_iter) + 1)])


def main():
    ap = argparse.ArgumentParser(description='golden set 离线检索评测')
    ap.add_argument('--golden-set', required=True)
    ap.add_argument('--endpoint', required=True)
    ap.add_argument('--top-k', type=int, default=NDCG_K)
    ap.add_argument('--out', required=True)
    ap.add_argument('--cache-dir', default=None)
    ap.add_argument('--limit', type=int, default=0, help='只跑前 N 条(调试用)')
    ap.add_argument('--max-query-len', type=int, default=1500)
    ap.add_argument('--timeout', type=int, default=280, help='单查询超时(秒)')
    ap.add_argument('--split', default=None, choices=['dev', 'test'],
                    help='v2 golden set 只跑 dev/test 切分片')
    ap.add_argument('--recompute', action='store_true',
                    help='只从既有缓存重算指标(不回放端点), 用于指标协议升级后回填')
    args = ap.parse_args()

    queries = load_golden(args.golden_set)
    if args.split:
        gs = json.load(open(args.golden_set, encoding='utf-8'))
        ids = set(gs.get('split', {}).get(args.split, []))
        if not ids:
            raise SystemExit('该 golden set 没有 %s 切分' % args.split)
        queries = [q for q in queries if q.get('query_id') in ids]
        print('split=%s: %d queries' % (args.split, len(queries)))
    if args.limit:
        queries = queries[:args.limit]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cache = Path(args.cache_dir) if args.cache_dir else Path(str(out) + '.cache')
    cache.mkdir(parents=True, exist_ok=True)

    rows, errors = [], []
    for idx, qdef in enumerate(queries):
        key = qdef.get('query_id') or qdef.get('task_checksum') \
            or qdef.get('task_name') or str(idx)
        cpath = cache / ('%02d_%s.json' % (idx, key[:24]))
        if cpath.exists():
            payload = json.load(open(cpath, encoding='utf-8'))
        elif args.recompute:
            errors.append({'idx': idx, 'key': key, 'err': 'cache missing'})
            continue
        else:
            query = truncate(qdef['query'], args.max_query_len)
            resp, wall, err = call_endpoint(args.endpoint, query, args.top_k,
                                            args.timeout)
            payload = {'resp': resp, 'wall_s': wall, 'err': err,
                       'query_sent': query}
            with open(cpath, 'w', encoding='utf-8') as f:
                json.dump(payload, f, ensure_ascii=False)
        if payload['err']:
            errors.append({'idx': idx, 'key': key, 'err': payload['err']})
            continue
        m = eval_query(payload['resp'], qdef)
        m['latency_ms'] = (payload['resp'].get('meta') or {}).get(
            'latency_ms', round(payload['wall_s'] * 1000, 1))
        m['llm_calls'] = (payload['resp'].get('meta') or {}).get('llm_calls', 0)
        m['key'] = qdef.get('query_id') or qdef.get('task_name', key)
        rows.append(m)

    metric_keys = (['hit@%d' % k for k in HIT_KS]
                   + ['ndcg@%d' % k for k in NDCG_KS] + ['ndcg@10_bin']
                   + ['precision@%d' % k for k in PREC_KS]
                   + ['recall@%d' % k for k in RECALL_KS]
                   + ['fullcov@%d' % k for k in FULLCOV_KS]
                   + ['mrr', 'oracle_cover'])
    agg = {}
    for mk in metric_keys:
        vals = [r[mk] for r in rows]
        lo, hi = bootstrap_ci(vals)
        agg[mk] = {'mean': round(sum(vals) / len(vals), 4) if vals else 0.0,
                   'ci95': [round(lo, 4), round(hi, 4)]}
    lats = sorted(r['latency_ms'] for r in rows)
    p95 = lats[min(len(lats) - 1, int(0.95 * len(lats)))] if lats else 0
    agg['latency_ms'] = {'p50': lats[len(lats) // 2] if lats else 0,
                         'p95': p95}
    calls = sorted(r.get('llm_calls', 0) for r in rows)
    agg['llm_calls'] = {
        'mean': round(sum(calls) / len(calls), 1) if calls else 0,
        'p95': calls[min(len(calls) - 1, int(0.95 * len(calls)))] if calls else 0}
    agg['oracle_ratio'] = round(sum(r['oracle_cover'] for r in rows) / len(rows), 4) if rows else 0.0

    result = {'endpoint': args.endpoint, 'golden_set': str(args.golden_set),
              'n_queries_total': len(queries), 'n_evaluated': len(rows),
              'n_errors': len(errors), 'errors': errors,
              'max_query_len': args.max_query_len, 'metrics': agg,
              'per_query': rows}
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=1)

    print('== %s ==' % args.endpoint)
    print('evaluated %d/%d queries, %d errors' % (len(rows), len(queries), len(errors)))
    for e in errors[:5]:
        print('  ERR [%s] %s' % (e['key'], e['err']))
    for mk in metric_keys + ['oracle_ratio']:
        a = agg[mk]
        if isinstance(a, dict) and 'mean' in a:
            print('  %-14s %.4f  CI95 [%.4f, %.4f]' % (mk, a['mean'], *a['ci95']))
        else:
            print('  %-14s %.4f' % (mk, a))
    print('  latency p50/p95 = %d/%d ms' % (agg['latency_ms']['p50'],
                                            agg['latency_ms']['p95']))
    print('  llm_calls mean/p95 = %.1f/%d' % (agg['llm_calls']['mean'],
                                              agg['llm_calls']['p95']))
    print('saved -> %s' % out)
    return 0 if not errors else 1


if __name__ == '__main__':
    sys.exit(main())
