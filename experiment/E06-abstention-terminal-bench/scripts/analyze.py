#!/usr/bin/env python3
"""E06 弃权/拒识离线分析。

输入:
  正样本(Q1, 87): E01 的 per_query_{SF-dense,SF-rerank,HY-full,HY-norce}.jsonl
  负样本(Q2, 241): 本实验 outputs/q2_{...}.jsonl
产出(写 outputs/):
  abstention_table.md   阈值无关指标 + 固定工作点对比
  tau_scan.md           HY top1 校准分 τ 离线扫描
  score_dist.md         正负样本 top1 分数分位数表 + security 子集
纯标准库。
"""
import json
import os

ROOT = "/home/panjiahao/safe-range/attack_skills_for_agent"
E01 = os.path.join(ROOT, "experiment/E01-skillsbench-small-pool/outputs")
E06 = os.path.join(ROOT, "experiment/E06-abstention-terminal-bench")
OUT = os.path.join(E06, "outputs")
VARIANTS = ["SF-dense", "SF-rerank", "HY-full", "HY-norce"]
TAU_GRID = [0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5]


def load(path):
    return [json.loads(l) for l in open(path, encoding="utf-8")]


def top1_scores(recs):
    return {r["query_id"]: (r["results"][0]["score"] if r["results"] else 0.0)
            for r in recs}


def auroc(pos, neg):
    wins = ties = 0
    for p in pos:
        for n in neg:
            if p > n:
                wins += 1
            elif p == n:
                ties += 1
    return (wins + 0.5 * ties) / (len(pos) * len(neg))


def auprc(pos, neg):
    pts = sorted([(s, 1) for s in pos] + [(s, 0) for s in neg], key=lambda x: -x[0])
    tp = fp = 0
    prev_r, area = 0.0, 0.0
    for _, l in pts:
        if l:
            tp += 1
        else:
            fp += 1
        r = tp / len(pos)
        area += (r - prev_r) * tp / (tp + fp)
        prev_r = r
    return area


def quantiles(xs):
    xs = sorted(xs)
    n = len(xs)

    def q(p):
        return xs[min(n - 1, int(n * p))]
    return {"min": xs[0], "p25": q(0.25), "p50": q(0.5), "p75": q(0.75),
            "p90": q(0.9), "p99": q(0.99), "max": xs[-1]}


def md(rows, cols):
    for r in rows[1:]:  # 部分行有专属列(如 HY-full 弃权率), 列取并集
        for c in r:
            if c not in cols:
                cols.append(c)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        lines.append("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")
    return "\n".join(lines) + "\n"


def main():
    q2 = load(os.path.join(ROOT, "experiment/common/data/q2.jsonl"))
    sec_ids = {q["query_id"] for q in q2 if q.get("category") == "security"}
    pos, neg, abstain_flag = {}, {}, {}
    skipped = []
    for v in VARIANTS:
        npath = os.path.join(OUT, "q2_%s.jsonl" % v)
        if not os.path.exists(npath):
            skipped.append((v, "missing"))
            continue
        n = load(npath)
        if len(n) != 241:  # 变体仍在运行, 中期分析时跳过
            skipped.append((v, "incomplete %d/241" % len(n)))
            continue
        pos[v] = load(os.path.join(E01, "per_query_%s.jsonl" % v))
        neg[v] = n
        assert len(pos[v]) == 87, v
        abstain_flag[v] = {r["query_id"]: bool(r["meta"].get("abstain"))
                           for r in neg[v]}
    variants = [v for v in VARIANTS if v in neg]
    if skipped:
        print("# 跳过未完成变体: %s" % ", ".join("%s(%s)" % s for s in skipped))

    # ---------- 1. 主表: AUROC/AUPRC/FPR@2%FNR + 固定工作点 ----------
    rows = []
    for v in variants:
        ps = top1_scores(pos[v])
        ns = top1_scores(neg[v])
        pvals, nvals = list(ps.values()), list(ns.values())
        sec = [ns[q] for q in sec_ids]
        # 与 metrics.py abstain 完全一致的 FPR@2%FNR 口径
        thr2 = sorted(pvals)[max(0, int(len(pvals) * 0.02))]
        fpr = sum(1 for s in nvals if s >= thr2) / len(nvals)
        fpr_sec = sum(1 for s in sec if s >= thr2) / len(sec)
        row = {"system": v, "AUROC": round(auroc(pvals, nvals), 4),
               "AUPRC": round(auprc(pvals, nvals), 4),
               "FPR@2%FNR": round(fpr, 4),
               "FPR@2%FNR(security)": round(fpr_sec, 4),
               "thr@2%FNR": round(thr2, 4),
               "pos_p50": round(quantiles(pvals)["p50"], 4),
               "neg_p50": round(quantiles(nvals)["p50"], 4)}
        if v == "HY-full":
            row["Q2弃权率@τ=.05"] = round(
                sum(abstain_flag[v].values()) / len(neg[v]), 4)
            q1_abs = sum(1 for r in pos[v] if r["meta"].get("abstain"))
            row["Q1误弃权率@τ=.05"] = round(q1_abs / len(pos[v]), 4)
        rows.append(row)
    open(os.path.join(OUT, "abstention_table.md"), "w").write(
        md(rows, list(rows[0].keys())))

    # ---------- 2. HY τ 离线扫描(top1 校准分重判) ----------
    ps, ns = top1_scores(pos["HY-full"]), top1_scores(neg["HY-full"])
    pvals, nvals = list(ps.values()), list(ns.values())
    sec = [ns[q] for q in sec_ids]
    rows = []
    for t in TAU_GRID:
        rows.append({"τ": t,
                     "Q2拒识率": round(sum(1 for s in nvals if s < t) / len(nvals), 4),
                     "Q2拒识率(security)": round(sum(1 for s in sec if s < t) / len(sec), 4),
                     "Q1误弃权率": round(sum(1 for s in pvals if s < t) / len(pvals), 4)})
    open(os.path.join(OUT, "tau_scan.md"), "w").write(
        md(rows, list(rows[0].keys())))

    # ---------- 3. 同等拒识率下 SF 的代价 ----------
    # HY@τ=.05 的 Q2 拒识率 R; SF 取阈值使 neg 拒识率>=R, 看其正样本误拒率
    r_hy = sum(1 for s in nvals if s < 0.05) / len(nvals)
    rows = []
    for v in [x for x in ["SF-dense", "SF-rerank", "HY-norce"] if x in neg]:
        p2 = list(top1_scores(pos[v]).values())
        n2 = list(top1_scores(neg[v]).values())
        # 阈值 = neg 分数的 R 分位(使拒识率恰达 R), 再看正样本低于该阈值的比例
        thr = sorted(n2)[min(len(n2) - 1, int(len(n2) * r_hy))]
        fnr = sum(1 for s in p2 if s < thr) / len(p2)
        rows.append({"system": v, "目标Q2拒识率": round(r_hy, 4),
                     "所需阈值": round(thr, 4),
                     "Q1误拒率": round(fnr, 4)})
    open(os.path.join(OUT, "matched_rejection.md"), "w").write(
        md(rows, list(rows[0].keys())))

    # ---------- 4. 分数分布分位数表 ----------
    rows = []
    for v in variants:
        pvals = list(top1_scores(pos[v]).values())
        ns = top1_scores(neg[v])
        nvals = list(ns.values())
        sec = [ns[q] for q in sec_ids]
        for name, xs in (("Q1正样本", pvals), ("Q2负样本", nvals),
                         ("Q2-security", sec)):
            qq = quantiles(xs)
            qq = {k: round(x, 4) for k, x in qq.items()}
            rows.append(dict({"system": v, "set": name, "n": len(xs)}, **qq))
    open(os.path.join(OUT, "score_dist.md"), "w").write(
        md(rows, list(rows[0].keys())))

    print(open(os.path.join(OUT, "abstention_table.md")).read())
    print(open(os.path.join(OUT, "tau_scan.md")).read())
    print(open(os.path.join(OUT, "matched_rejection.md")).read())


if __name__ == "__main__":
    main()
