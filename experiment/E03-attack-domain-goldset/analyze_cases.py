#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""analyze_cases.py — E03 逐查询对比分析。

输入（均已归一化为裸 slug）:
  outputs/hy_c3.jsonl           HY-full top-20 + meta(hit_layer/ce_depth_reason)
  outputs/sf_dense_c3_norm.jsonl
  outputs/sf_rerank_c3_norm.jsonl
  data/gt_c3.json

输出:
  outputs/case_analysis.md  — HY 命中但 SF-rerank 漏掉（hit@20 为假）的案例与反向案例，
                              各取最多 5 条，附两边 top-5 与命中情况。
  终端打印汇总统计。
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'outputs')


def load(name):
    return {json.loads(l)['query_id']: json.loads(l)
            for l in open(os.path.join(OUT, name), encoding='utf-8')}


def keys(rec, k):
    return [r['key'] for r in sorted(rec['results'], key=lambda r: r['rank'])][:k]


def hit(rec, gold, k):
    return bool(set(keys(rec, k)) & set(gold))


def case_block(qid, hy, sf, gt):
    g = gt[qid]
    lines = ['#### %s: %s' % (qid, hy[qid]['query']),
             '',
             '- 金标: `%s`' % '`, `'.join(g),
             '- HY meta: hit_layer=%s, ce_depth=%s(%s)' % (
                 hy[qid]['meta']['hit_layer'], hy[qid]['meta']['ce_depth'],
                 hy[qid]['meta']['ce_depth_reason']),
             '',
             '| rank | HY-full | SF-rerank |',
             '|---|---|---|']
    hk, sk = keys(hy[qid], 5), keys(sf[qid], 5)
    for i in range(5):
        h = ('`%s`%s' % (hk[i], ' ✅' if hk[i] in g else '')) if i < len(hk) else ''
        s = ('`%s`%s' % (sk[i], ' ✅' if sk[i] in g else '')) if i < len(sk) else ''
        lines.append('| %d | %s | %s |' % (i + 1, h, s))
    lines.append('')
    return '\n'.join(lines)


def main():
    gt = json.load(open(os.path.join(HERE, 'data', 'gt_c3.json'), encoding='utf-8'))
    hy, sfd, sfr = load('hy_c3.jsonl'), load('sf_dense_c3_norm.jsonl'), \
        load('sf_rerank_c3_norm.jsonl')

    stats = {'n': len(gt)}
    for name, d in (('HY-full', hy), ('SF-dense', sfd), ('SF-rerank', sfr)):
        stats[name] = {'hit@1': sum(hit(d[q], gt[q], 1) for q in gt),
                       'hit@5': sum(hit(d[q], gt[q], 5) for q in gt),
                       'hit@20': sum(hit(d[q], gt[q], 20) for q in gt)}

    # HY hit@1 且 SF-rerank hit@20 都漏 = HY 独有命中; 反向 = SF 独有命中(hit@20)
    hy_only = [q for q in gt
               if hit(hy[q], gt[q], 1) and not hit(sfr[q], gt[q], 20)]
    sf_only = [q for q in gt
               if not hit(hy[q], gt[q], 20) and hit(sfr[q], gt[q], 20)]
    hy_top1_sf_miss20 = hy_only
    # 另一口径: HY hit@1 vs SF-rerank hit@1 差异
    hy_h1_sf_h1_miss = [q for q in gt
                        if hit(hy[q], gt[q], 1) and not hit(sfr[q], gt[q], 1)]
    sf_h1_hy_h1_miss = [q for q in gt
                        if not hit(hy[q], gt[q], 1) and hit(sfr[q], gt[q], 1)]

    md = ['# E03 案例分析（自动生成）', '',
          '汇总: ' + json.dumps(stats, ensure_ascii=False), '',
          'HY hit@1 且 SF-rerank top20 全漏: %d 条 %s' % (
              len(hy_only), hy_only),
          'SF-rerank hit@20 且 HY top20 全漏: %d 条 %s' % (
              len(sf_only), sf_only),
          'HY hit@1 且 SF-rerank hit@1 漏: %d 条' % len(hy_h1_sf_h1_miss),
          'SF-rerank hit@1 且 HY hit@1 漏: %d 条 %s' % (
              len(sf_h1_hy_h1_miss), sf_h1_hy_h1_miss),
          '',
          '## HY 命中(hit@1) 但 SF-rerank 漏掉(top20 无金标) 的案例', '']
    for q in hy_top1_sf_miss20[:5]:
        md.append(case_block(q, hy, sfr, gt))
    md += ['', '## SF-rerank 命中 但 HY 漏掉(top20 无金标) 的案例', '']
    for q in sf_only[:5]:
        md.append(case_block(q, hy, sfr, gt))
    if not sf_only:
        md.append('（无：HY R@20=100%，SF 不存在 HY 漏掉的查询。')
        md.append('改用 "SF-rerank hit@1 且 HY hit@1 漏" 的案例：')
        for q in sf_h1_hy_h1_miss[:5]:
            md.append(case_block(q, hy, sfr, gt))
    open(os.path.join(OUT, 'case_analysis.md'), 'w',
         encoding='utf-8').write('\n'.join(md) + '\n')
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    print('hy_only(SF top20 全漏):', len(hy_only), hy_only)
    print('sf_only(HY top20 全漏):', len(sf_only), sf_only)
    print('hy hit@1 & sf miss@1:', len(hy_h1_sf_h1_miss))
    print('sf hit@1 & hy miss@1:', len(sf_h1_hy_h1_miss), sf_h1_hy_h1_miss)


if __name__ == '__main__':
    main()
