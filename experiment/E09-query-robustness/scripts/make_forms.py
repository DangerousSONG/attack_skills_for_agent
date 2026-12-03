#!/usr/bin/env python3
"""make_forms.py — 从 q1.jsonl 生成查询形态文件 F1（截断）与 F2（首段）。

用法:
  python3 scripts/make_forms.py \
    --in ../common/data/q1.jsonl --outdir ../data

形态规则（与 F0 共用 query_id）:
  F1 截断: query 原文前 500 个字符（按 Python 字符计）。
  F2 首段: 按空行切分后，第一个"非纯标题"段落（整段每行都以 # 开头视为标题段并跳过，
           模拟"一句话需求"）；若全为标题段则退化为第一段。
"""
import argparse
import json
import os
import re


def is_heading_block(block):
    lines = [l for l in block.strip().splitlines() if l.strip()]
    return bool(lines) and all(re.match(r"^#+\s", l) for l in lines)


def first_paragraph(text):
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    for b in blocks:
        if not is_heading_block(b):
            return b
    return blocks[0] if blocks else ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--trunc", type=int, default=500)
    a = ap.parse_args()

    recs = [json.loads(l) for l in open(a.src, encoding="utf-8")]
    os.makedirs(a.outdir, exist_ok=True)
    outs = {
        "f1": open(os.path.join(a.outdir, "q1_f1.jsonl"), "w", encoding="utf-8"),
        "f2": open(os.path.join(a.outdir, "q1_f2.jsonl"), "w", encoding="utf-8"),
    }
    n_fallback = 0
    for r in recs:
        q = r["query"]
        f1 = q[: a.trunc]
        f2 = first_paragraph(q)
        if f2 == (re.split(r"\n\s*\n", q)[0].strip()) and is_heading_block(f2):
            n_fallback += 1
        outs["f1"].write(json.dumps({"query_id": r["query_id"], "query": f1},
                                    ensure_ascii=False) + "\n")
        outs["f2"].write(json.dumps({"query_id": r["query_id"], "query": f2},
                                    ensure_ascii=False) + "\n")
    for f in outs.values():
        f.close()
    print("n=%d, F2 标题段回退=%d" % (len(recs), n_fallback))
    lens1 = sorted(len(json.loads(l)["query"]) for l in open(outs["f1"].name))
    lens2 = sorted(len(json.loads(l)["query"]) for l in open(outs["f2"].name))
    print("F1 长度 min/med/max: %d/%d/%d" % (lens1[0], lens1[len(lens1)//2], lens1[-1]))
    print("F2 长度 min/med/max: %d/%d/%d" % (lens2[0], lens2[len(lens2)//2], lens2[-1]))


if __name__ == "__main__":
    main()
