#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""normalize_keys.py — 把 SF 结果 JSONL 的 key 归一化（去掉 attack/ 前缀）。

SF 语料 key 为 attack/<slug>，HY/GT 为裸 <slug>；指标计算前统一为裸 slug。

用法:
  python3 normalize_keys.py <in.jsonl> <out.jsonl> [...]
"""
import json
import sys


def norm(key):
    return key.split('/', 1)[1] if key.startswith('attack/') else key


def main(argv):
    for i in range(0, len(argv), 2):
        src, dst = argv[i], argv[i + 1]
        n = 0
        with open(src, encoding='utf-8') as f, \
                open(dst, 'w', encoding='utf-8') as g:
            for line in f:
                rec = json.loads(line)
                for r in rec['results']:
                    r['key'] = norm(r['key'])
                g.write(json.dumps(rec, ensure_ascii=False) + '\n')
                n += 1
        print('%s -> %s (%d records)' % (src, dst, n))


if __name__ == '__main__':
    main(sys.argv[1:])
