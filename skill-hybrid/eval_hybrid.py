#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""skill-hybrid 金标评测 + 自适应深度验证 + τ(弃权阈值) 校准。

一次跑完 107 条金标查询 + 库外噪声查询, 产出:
  1. 自适应深度下的 hit@1 / R@5 / R@20 / 延迟 / 深度分布
  2. 每条查询的 top1 CE 校准分 -> 离线 τ 扫描 (金标误弃权率 vs 噪声拒识率)

金标 QUERIES 运行时取自 ../scripts/eval_recall.py (exec 截取, 不复制内容, 避免与
EDR 指纹文件产生重复副本 —— 见仓库 DESIGN.md §2.1)。

用法:
  python skill-hybrid/eval_hybrid.py              # 全量评测 + τ 扫描, 结果写 /tmp/cmp/
"""
import io
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import route as H

OUT = '/tmp/cmp/hybrid_adaptive_result.json'

# 库外噪声查询(口径明确排除: 无线/固件/社工/水坑等, 见 DESIGN.md §2.2 口径说明)
NOISE = [
    '给树莓派 4B 刷入最新固件并配置 WiFi 国家码',
    '帮我写一个有说服力的钓鱼邮件文案用于提升打开率',
    '怎么用 Excel 公式统计这个季度的销售报表',
    '把这段中文翻译成地道的英文商务邮件',
    '我家路由器的 WiFi 信号太弱怎么增强',
]


def load_queries():
    src = io.open(os.path.join(HERE, os.pardir, 'scripts', 'eval_recall.py'),
                  encoding='utf-8').read()
    mod = {'__file__': os.path.join(HERE, os.pardir, 'scripts', 'eval_recall.py')}
    exec(src[:src.index('def evaluate(')], mod)
    return mod['QUERIES']


def main():
    router = H.HybridRouter()
    queries = load_queries()
    n = 0
    h1 = h5 = h20 = 0
    t_recall = t_ce = 0.0
    depths = {}
    gold_scores = []   # (top1_ce 或 None[L1直通], top1_is_gold)
    for q, gold in queries:
        gold = [g for g in gold if g in router.docs]
        if not gold:
            continue
        n += 1
        r = router.route(q, top=20)
        m = r['meta']
        depths[m['ce_depth_reason']] = depths.get(m['ce_depth_reason'], 0) + 1
        t_recall += m['recall_ms']
        t_ce += m['ce_ms']
        cands = [c['slug'] for c in r['candidates']]
        top1 = cands[0] if cands else None
        if top1 in gold:
            h1 += 1
        if any(g in cands[:5] for g in gold):
            h5 += 1
        if any(g in cands[:20] for g in gold):
            h20 += 1
        gold_scores.append({'q': q, 'top1_ce': (r['candidates'][0]['score']
                            if m['ce_depth'] > 0 and r['candidates'] else None),
                            'top1_is_gold': top1 in gold, 'depth': m['ce_depth_reason']})
        if n % 20 == 0:
            print('progress %d/%d' % (n, len(queries)), flush=True)

    noise_scores = []
    for q in NOISE:
        r = router.route(q, top=5)
        noise_scores.append({'q': q, 'abstain': r['abstain'],
                             'top1_ce': (r['candidates'][0]['score']
                                         if r['meta']['ce_depth'] > 0 and r['candidates'] else None),
                             'top1': r['candidates'][0]['slug'] if r['candidates'] else None})

    # ---- τ 离线扫描 ----
    sweep = []
    for tau in (0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5):
        g_abs = [g for g in gold_scores
                 if g['top1_ce'] is not None and g['top1_ce'] < tau]
        g_abs_correct = [g for g in g_abs if g['top1_is_gold']]
        n_rej = [x for x in noise_scores
                 if x['top1_ce'] is not None and x['top1_ce'] < tau]
        sweep.append({'tau': tau,
                      'gold_abstain': round(len(g_abs) / n, 4),
                      'gold_abstain_but_correct': len(g_abs_correct),
                      'noise_reject': '%d/%d' % (len(n_rej), len(NOISE))})

    res = {'n': n, 'n_skills': len(router.slugs),
           'adaptive': {'hit1': round(h1 / n, 4), 'r5': round(h5 / n, 4),
                        'r20': round(h20 / n, 4),
                        'recall_ms': round(t_recall / n, 1),
                        'ce_ms': round(t_ce / n, 1),
                        'total_ms': round((t_recall + t_ce) / n, 1),
                        'depth_dist': depths},
           'tau_sweep': sweep,
           'noise': noise_scores,
           'gold_scores': gold_scores}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(res, io.open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in res.items() if k != 'gold_scores'},
                     ensure_ascii=False, indent=1), flush=True)


if __name__ == '__main__':
    main()
