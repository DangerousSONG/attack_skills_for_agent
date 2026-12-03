#!/usr/bin/env python3
"""analyze.py — E09 指标汇总：F0/F1/F2 × {SF-dense, SF-rerank, HY-full}。

产出 outputs/query_robustness_table.md，含:
  - 各形态 hit@1 / R@5 / MRR@10 及相对 F0 的 Δ
  - top1 翻转率（F0 vs F1、F0 vs F2，同任务 top1 key 是否变化）
  - Spearman 相关（同任务 F0 vs F2 的 per-task 首个命中倒数排名）
"""
import json
import os
import sys

ROOT = "/home/panjiahao/safe-range/attack_skills_for_agent"
sys.path.insert(0, os.path.join(ROOT, "experiment", "common"))
import metrics as M  # noqa: E402

E01 = os.path.join(ROOT, "experiment/E01-skillsbench-small-pool/outputs")
E09 = os.path.join(ROOT, "experiment/E09-query-robustness/outputs")
GT = json.load(open(os.path.join(ROOT, "experiment/common/data/gt.json"), encoding="utf-8"))

CONFIGS = ["SF-dense", "SF-rerank", "HY-full"]
FORMS = ["f0", "f1", "f2"]


def path_of(form, cfg):
    if form == "f0":
        return os.path.join(E01, "per_query_%s.jsonl" % cfg)
    return os.path.join(E09, "%s_%s.jsonl" % (form, cfg))


def top1_map(path):
    m = {}
    for rec in M.load_jsonl(path):
        keys = M.ranked_keys(rec)
        m[rec["query_id"]] = keys[0] if keys else None
    return m


def rr_map(path):
    """per-task 首个 GT 命中的倒数排名（未命中记 0）。"""
    m = {}
    for rec in M.load_jsonl(path):
        gold = set(GT.get(rec["query_id"], []))
        keys = M.ranked_keys(rec)
        rr = 0.0
        for i, k in enumerate(keys[:10], 1):
            if k in gold:
                rr = 1.0 / i
                break
        m[rec["query_id"]] = rr
    return m


def spearman(x, y):
    n = len(x)
    def ranks(v):
        order = sorted(range(n), key=lambda i: v[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2.0 + 1
            i = j + 1
        return r
    rx, ry = ranks(x), ranks(y)
    mx, my = sum(rx) / n, sum(ry) / n
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx = sum((a - mx) ** 2 for a in rx)
    vy = sum((b - my) ** 2 for b in ry)
    return cov / (vx * vy) ** 0.5 if vx and vy else float("nan")


def main():
    rows = {}
    for cfg in CONFIGS:
        for form in FORMS:
            r, _ = M.eval_quality([path_of(form, cfg)], GT, [1, 5, 10])[0]
            rows[(cfg, form)] = r

    lines = ["## 指标总表（C1 × Q1，n=87）", ""]
    hdr = ["配置", "形态", "hit@1", "R@5", "MRR@10", "Δhit@1", "ΔR@5", "ΔMRR@10"]
    lines.append("| " + " | ".join(hdr) + " |")
    lines.append("|" + "---|" * len(hdr))
    for cfg in CONFIGS:
        for form in FORMS:
            r = rows[(cfg, form)]
            b = rows[(cfg, "f0")]
            d = lambda k: ("+%.4f" % (r[k] - b[k])) if r[k] - b[k] >= 0 else ("%.4f" % (r[k] - b[k]))  # noqa: E731
            ds = ["-", "-", "-"] if form == "f0" else [d("hit@1"), d("R@5"), d("mrr@10")]
            lines.append("| %s | %s | %.4f | %.4f | %.4f | %s | %s | %s |" % (
                cfg, form.upper(), r["hit@1"], r["R@5"], r["mrr@10"], ds[0], ds[1], ds[2]))
    lines.append("")

    lines += ["## top1 翻转率（相对 F0）", ""]
    lines.append("| 配置 | F0→F1 | F0→F2 |")
    lines.append("|---|---|---|")
    t0 = {cfg: top1_map(path_of("f0", cfg)) for cfg in CONFIGS}
    for cfg in CONFIGS:
        cells = []
        for form in ("f1", "f2"):
            t1 = top1_map(path_of(form, cfg))
            common = [q for q in t0[cfg] if q in t1]
            flip = sum(1 for q in common if t0[cfg][q] != t1[q])
            cells.append("%d/%d = %.1f%%" % (flip, len(common), 100.0 * flip / len(common)))
        lines.append("| %s | %s | %s |" % (cfg, cells[0], cells[1]))
    lines.append("")

    lines += ["## Spearman 相关（per-task 首个命中倒数排名，F0 vs F2）", ""]
    lines.append("| 配置 | Spearman ρ |")
    lines.append("|---|---|")
    for cfg in CONFIGS:
        a, b = rr_map(path_of("f0", cfg)), rr_map(path_of("f2", cfg))
        qs = [q for q in a if q in b]
        rho = spearman([a[q] for q in qs], [b[q] for q in qs])
        lines.append("| %s | %.4f |" % (cfg, rho))
    lines.append("")

    out = os.path.join(E09, "query_robustness_table.md")
    open(out, "w", encoding="utf-8").write("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
