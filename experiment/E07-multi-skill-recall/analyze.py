#!/usr/bin/env python3
"""E07 多技能任务集合召回对比：按 GT 数量分组 × 4 系统复算 set R@k / F1@k / all-found@k，
并做 first-miss 漏检案例分析。纯指标复算，不重新检索。

用法：
  python3 experiment/E07-multi-skill-recall/analyze.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
# 复用 common/metrics.py 的加载与排序函数（不改动源文件）
from experiment.common.metrics import load_jsonl, ranked_keys  # noqa: E402

GT_PATH = os.path.join(ROOT, "experiment/common/data/gt.json")
E01_OUT = os.path.join(ROOT, "experiment/E01-skillsbench-small-pool/outputs")
SYSTEMS = ["SF-dense", "SF-rerank", "HY-norce", "HY-full"]
OUT_DIR = os.path.join(ROOT, "experiment/E07-multi-skill-recall/outputs")


def group_of(n):
    if n == 1:
        return "1 个"
    if n <= 3:
        return "2-3 个"
    return "≥4 个"


def per_task_hits(keys, gold, k):
    inter = gold & set(keys[:k])
    return len(inter)


def main():
    gt = json.load(open(GT_PATH, encoding="utf-8"))
    groups = {"1 个": [], "2-3 个": [], "≥4 个": []}
    for qid, skills in gt.items():
        groups[group_of(len(skills))].append(qid)
    print("GT 分布：", {g: len(v) for g, v in groups.items()},
          "（共 %d 任务 / %d 技能）" % (len(gt), sum(len(v) for v in gt.values())))

    # 预加载各系统 ranked keys
    ranked = {}   # system -> {qid: [key,...]}
    for s in SYSTEMS:
        recs = load_jsonl(os.path.join(E01_OUT, "per_query_%s.jsonl" % s))
        ranked[s] = {r["query_id"]: ranked_keys(r) for r in recs}

    # ---- 分组 × 系统 指标 ----
    KS_R = [5, 10, 20]
    KS_F1 = [5, 10]
    KS_AF = [5, 10]
    rows = []
    for gname in ("1 个", "2-3 个", "≥4 个"):
        qids = groups[gname]
        n = len(qids)
        for s in SYSTEMS:
            rsum = {k: 0.0 for k in KS_R}
            f1sum = {k: 0.0 for k in KS_F1}
            afcnt = {k: 0 for k in KS_AF}
            for qid in qids:
                gold = set(gt[qid])
                keys = ranked[s].get(qid, [])
                for k in KS_R:
                    h = per_task_hits(keys, gold, k)
                    rsum[k] += h / len(gold)
                for k in KS_F1:
                    h = per_task_hits(keys, gold, k)
                    p = h / k
                    r = h / len(gold)
                    f1sum[k] += (2 * p * r / (p + r)) if (p + r) else 0.0
                for k in KS_AF:
                    if per_task_hits(keys, gold, k) == len(gold):
                        afcnt[k] += 1
            row = {"分组": "%s (n=%d)" % (gname, n), "系统": s}
            for k in KS_R:
                row["R@%d" % k] = round(rsum[k] / n, 4)
            for k in KS_F1:
                row["F1@%d" % k] = round(f1sum[k] / n, 4)
            for k in KS_AF:
                row["all-found@%d" % k] = round(afcnt[k] / n, 4)
            rows.append(row)

    # ---- first-miss 分析：每任务最靠后的漏检 GT ----
    # miss[qid][system] = {"skill": ..., "rank": ...}（漏检=未进 top-20 时 rank=21+ 记为 None）
    misses = {}
    for qid, skills in gt.items():
        gold = set(skills)
        misses[qid] = {}
        for s in SYSTEMS:
            keys = ranked[s].get(qid, [])
            pos = {key: i + 1 for i, key in enumerate(keys)}
            worst_skill, worst_rank = None, -1
            for gskill in gold:
                r = pos.get(gskill)  # None 表示未出现在结果列表
                rv = r if r is not None else 10 ** 9
                if rv > worst_rank:
                    worst_rank, worst_skill = rv, gskill
            misses[qid][s] = {"skill": worst_skill,
                              "rank": pos.get(worst_skill)}
    # 汇总每任务各系统漏检 rank，挑 HY 与 SF 表现相反的典型
    case_rows = []
    for qid, skills in gt.items():
        if len(skills) < 2:
            continue
        entry = {"query_id": qid, "n_gt": len(skills)}
        for s in SYSTEMS:
            entry[s] = misses[qid][s]
        case_rows.append(entry)

    os.makedirs(OUT_DIR, exist_ok=True)
    json.dump({"groups": {g: len(v) for g, v in groups.items()},
               "table": rows,
               "first_miss": case_rows},
              open(os.path.join(OUT_DIR, "multi_skill_raw.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    # ---- 写 md ----
    def md_table(rows, cols):
        lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        for r in rows:
            lines.append("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")
        return "\n".join(lines)

    cols = ["分组", "系统", "R@5", "R@10", "R@20", "F1@5", "F1@10",
            "all-found@5", "all-found@10"]
    out = ["# E07 多技能任务集合召回对比结果",
           "",
           "GT 分组分布：1 个 GT %d 任务；2-3 个 GT %d 任务；≥4 个 GT %d 任务（共 87 任务 / 232 技能）。"
           % tuple(len(groups[g]) for g in ("1 个", "2-3 个", "≥4 个")),
           "",
           md_table(rows, cols), ""]
    open(os.path.join(OUT_DIR, "multi_skill_table.md"), "w",
         encoding="utf-8").write("\n".join(out))
    print("\n".join(out))

    # 打印 first-miss 候选（供人工挑典型案例）
    print("\n=== first-miss 汇总（多技能任务，按 HY-full 与 SF-rerank 最差 rank 差排序）===")
    def gap(e):
        def rv(m):
            return m["rank"] if m["rank"] is not None else 99
        return abs(rv(e["HY-full"]) - rv(e["SF-rerank"]))
    for e in sorted(case_rows, key=gap, reverse=True)[:15]:
        def fmt(s):
            r = e[s]["rank"]
            return "%s#%s" % (e[s]["skill"].split("/")[-1],
                              r if r is not None else ">20")
        print(e["query_id"], "(n_gt=%d)" % e["n_gt"],
              "| SF-dense:", fmt("SF-dense"), "| SF-rerank:", fmt("SF-rerank"),
              "| HY-norce:", fmt("HY-norce"), "| HY-full:", fmt("HY-full"))


if __name__ == "__main__":
    main()
