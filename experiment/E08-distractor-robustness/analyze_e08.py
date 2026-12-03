#!/usr/bin/env python3
"""analyze_e08.py — E08 指标计算。

维度 A：E01(C1 基线) vs E08(C1' 注入 distractor) 四变体对比：
  - 5 个带 distractor 标注任务：required GT 技能最佳 rank 的 Δrank、hit@5 保持率
  - 全量 87 查询：hit@1 / R@5 变化
  输出 outputs/distractor_table.md + outputs/distractor_metrics.json

维度 B：
  - dup 注入单查询（3d-scan-calc）注入前后 top-10 对比 → outputs/dup_injection.md
用法: python3 analyze_e08.py distractor | dup
"""
import json
import os
import statistics
import sys

ROOT = "/home/panjiahao/safe-range/attack_skills_for_agent"
E01 = os.path.join(ROOT, "experiment/E01-skillsbench-small-pool/outputs")
E08 = os.path.join(ROOT, "experiment/E08-distractor-robustness")
COMMON = os.path.join(ROOT, "experiment/common/data")
VARIANTS = ["SF-dense", "SF-rerank", "HY-norce", "HY-full"]
DISTRACTOR_TASKS = ["llm-prefix-cache-replay", "manufacturing-codebook-normalization",
                    "manufacturing-equipment-maintenance",
                    "manufacturing-fjsp-optimization", "travel-planning"]


def load(path):
    return {json.loads(l)["query_id"]: json.loads(l) for l in open(path, encoding="utf-8")}


def keys_of(rec):
    return [r["key"] for r in sorted(rec["results"], key=lambda r: r["rank"])]


def best_rank(keys, gold):
    best = None
    for i, k in enumerate(keys, 1):
        if k in gold:
            best = i
            break
    return best


def metrics(recs, gt):
    n = len(recs)
    h1 = h5 = 0
    r5 = 0.0
    for qid, rec in recs.items():
        gold = set(gt.get(qid, []))
        if not gold:
            continue
        keys = keys_of(rec)
        if keys and keys[0] in gold:
            h1 += 1
        if set(keys[:5]) & gold:
            h5 += 1
        r5 += len(set(keys[:5]) & gold) / len(gold)
    return {"hit@1": round(h1 / n, 4), "hit@5": round(h5 / n, 4),
            "R@5": round(r5 / n, 4), "n": n}


def cmd_distractor():
    gt = json.load(open(os.path.join(COMMON, "gt.json"), encoding="utf-8"))
    lines = ["# 维度 A：distractor 注入前后对比（C1 → C1'，C1' = C1 + 1 distractor）", ""]
    out = {"per_variant": {}, "affected_tasks": {}}

    lines += ["## 全量 87 查询整体指标", "",
              "| 变体 | hit@1 前 | hit@1 后 | Δ | hit@5 前 | hit@5 后 | Δ | R@5 前 | R@5 后 | Δ |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for v in VARIANTS:
        base = load(os.path.join(E01, "per_query_%s.jsonl" % v))
        new = load(os.path.join(E08, "outputs/per_query_c1p_%s.jsonl" % v))
        mb, mn = metrics(base, gt), metrics(new, gt)
        out["per_variant"][v] = {"before": mb, "after": mn}
        lines.append("| %s | %.4f | %.4f | %+.4f | %.4f | %.4f | %+.4f | %.4f | %.4f | %+.4f |"
                     % (v, mb["hit@1"], mn["hit@1"], mn["hit@1"] - mb["hit@1"],
                        mb["hit@5"], mn["hit@5"], mn["hit@5"] - mb["hit@5"],
                        mb["R@5"], mn["R@5"], mn["R@5"] - mb["R@5"]))

    lines += ["", "## 5 个受影响任务：required GT 技能 Δrank 与 hit@5 保持率", "",
              "| 任务 | 变体 | 注入前最佳rank | 注入后最佳rank | Δrank | hit@5 前 | hit@5 后 |",
              "|---|---|---|---|---|---|---|"]
    for task in DISTRACTOR_TASKS:
        gold = set(gt.get(task, []))
        trows = {}
        for v in VARIANTS:
            base = load(os.path.join(E01, "per_query_%s.jsonl" % v))
            new = load(os.path.join(E08, "outputs/per_query_c1p_%s.jsonl" % v))
            kb = keys_of(base[task])
            kn = keys_of(new[task])
            rb, rn = best_rank(kb, gold), best_rank(kn, gold)
            h5b = bool(set(kb[:5]) & gold)
            h5n = bool(set(kn[:5]) & gold)
            trows[v] = {"rank_before": rb, "rank_after": rn,
                        "hit5_before": h5b, "hit5_after": h5n}
            lines.append("| %s | %s | %s | %s | %s | %s | %s |"
                         % (task, v, rb if rb else ">20", rn if rn else ">20",
                            (rn - rb) if (rb and rn) else "—",
                            "✓" if h5b else "✗", "✓" if h5n else "✗"))
        out["affected_tasks"][task] = trows

    # 汇总
    lines += ["", "## 汇总（5 任务 × 4 变体）", "",
              "| 变体 | hit@5 保持率 | Δrank 均值 | Δrank 中位 | 最差退化 |",
              "|---|---|---|---|---|"]
    summ = {}
    for v in VARIANTS:
        dr = []
        keep = 0
        for t in DISTRACTOR_TASKS:
            r = out["affected_tasks"][t][v]
            if r["rank_before"] and r["rank_after"]:
                dr.append(r["rank_after"] - r["rank_before"])
            keep += 1 if r["hit5_after"] else 0
        summ[v] = {"hit5_retention": keep / len(DISTRACTOR_TASKS),
                   "drank_mean": round(statistics.mean(dr), 2) if dr else None,
                   "drank_median": statistics.median(dr) if dr else None,
                   "worst": max(dr) if dr else None}
        lines.append("| %s | %d/%d | %s | %s | %s |"
                     % (v, keep, len(DISTRACTOR_TASKS),
                        summ[v]["drank_mean"], summ[v]["drank_median"], summ[v]["worst"]))
    out["summary"] = summ

    open(os.path.join(E08, "outputs/distractor_table.md"), "w").write("\n".join(lines) + "\n")
    json.dump(out, open(os.path.join(E08, "outputs/distractor_metrics.json"), "w"),
              indent=1, ensure_ascii=False)
    print("\n".join(lines))


def cmd_dup():
    qid = "3d-scan-calc"
    gold_key = "skillsbench/3d-scan-calc/mesh-analysis"
    lines = ["# 维度 B：近重复合成扰动（%s 复制 5 份注入）" % gold_key, ""]
    out = {}
    for v in VARIANTS:
        base = load(os.path.join(E01, "per_query_%s.jsonl" % v))[qid]
        newp = os.path.join(E08, "outputs/per_query_c1dup_%s.jsonl" % v)
        new = load(newp)[qid]
        kb, kn = keys_of(base)[:10], keys_of(new)[:10]
        dup_in_top10 = [k for k in kn if k.startswith(gold_key)]
        out[v] = {"before_top10": kb, "after_top10": kn,
                  "target_family_in_top10": dup_in_top10}
        lines += ["## %s" % v, "",
                  "注入前 top-10: %s" % ", ".join("`%s`" % k for k in kb), "",
                  "注入后 top-10: %s" % ", ".join("`%s`" % k for k in kn), "",
                  "目标技能族（本体+5 复制）在 top-10 占位：%d/10" % len(dup_in_top10), ""]
    open(os.path.join(E08, "outputs/dup_injection.md"), "w").write("\n".join(lines))
    json.dump(out, open(os.path.join(E08, "outputs/dup_injection.json"), "w"),
              indent=1, ensure_ascii=False)
    print("\n".join(lines))


if __name__ == "__main__":
    {"distractor": cmd_distractor, "dup": cmd_dup}[sys.argv[1]]()
