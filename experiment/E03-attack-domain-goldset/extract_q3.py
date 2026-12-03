#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""extract_q3.py — 从 scripts/eval_recall.py 的 QUERIES 导出 Q3 查询集与 GT（E03）。

做法与 skill-hybrid/eval_hybrid.py 的 load_queries() 一致：exec 截取源码中
QUERIES 定义（不复制内容，保持单一事实源）。

产出（本实验目录下）：
  data/q3.jsonl   {"query_id": "q001", "query": ..., "gold": [slug,...]}
  data/gt_c3.json {"q001": [slug, ...], ...}   （GT key 为裸 slug，不含 attack/ 前缀）

金标 slug 过滤口径与 eval_hybrid.py 一致：只保留在 C3 语料中存在的 slug，
过滤后无金标的查询整条剔除（报告剔除数）。
"""
import io
import json
import os

ROOT = '/home/panjiahao/safe-range/attack_skills_for_agent'
HERE = os.path.dirname(os.path.abspath(__file__))
C3 = os.path.join(ROOT, 'experiment/common/data/c3_hybrid.json')


def load_queries():
    src = io.open(os.path.join(ROOT, 'scripts', 'eval_recall.py'),
                  encoding='utf-8').read()
    mod = {'__file__': os.path.join(ROOT, 'scripts', 'eval_recall.py')}
    exec(src[:src.index('def evaluate(')], mod)
    return mod['QUERIES']


def main():
    queries = load_queries()
    corpus = set(json.load(open(C3, encoding='utf-8')))  # key = attack/<slug>
    corpus = {k.split('/', 1)[1] for k in corpus}
    os.makedirs(os.path.join(HERE, 'data'), exist_ok=True)
    n_skip = 0
    fq = open(os.path.join(HERE, 'data', 'q3.jsonl'), 'w', encoding='utf-8')
    gt = {}
    i = 0
    for q, gold in queries:
        gold = [g for g in gold if g in corpus]
        if not gold:
            n_skip += 1
            continue
        i += 1
        qid = 'q%03d' % i
        fq.write(json.dumps({'query_id': qid, 'query': q, 'gold': gold},
                            ensure_ascii=False) + '\n')
        gt[qid] = gold
    fq.close()
    json.dump(gt, open(os.path.join(HERE, 'data', 'gt_c3.json'), 'w',
                       encoding='utf-8'), ensure_ascii=False, indent=1)
    print('Q3 queries: %d (skipped no-gold: %d), corpus: %d'
          % (i, n_skip, len(corpus)))


if __name__ == '__main__':
    main()
