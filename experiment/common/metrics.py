#!/usr/bin/env python3
"""metrics.py — 统一指标计算（纯标准库，无三方依赖）。

模式 1（检索质量）:
  python3 experiment/common/metrics.py eval --gt experiment/common/data/gt.json \
    --results <a.jsonl> <b.jsonl> ... [--ks 1,3,5,10,20] [--out <md>]

模式 2（弃权/拒识）:
  python3 experiment/common/metrics.py abstain --pos <正样本.jsonl> --neg <负样本.jsonl> [--out <md>]

指标: hit@k / set-R@k / MRR@10 / nDCG@10 / all-found@k / AUROC / AUPRC / FPR@FNR<=2% / ECE
"""
import argparse
import json
import math
import sys


def load_jsonl(path):
    return [json.loads(l) for l in open(path, encoding="utf-8")]


def ranked_keys(rec):
    return [r["key"] for r in sorted(rec["results"], key=lambda r: r["rank"])]


def eval_quality(files, gt, ks):
    rows = []
    for path in files:
        recs = load_jsonl(path)
        name = recs[0]["meta"]["variant"] if recs else path
        n = h = {k: 0 for k in ks}, None
        n = 0
        hit = {k: 0 for k in ks}
        rsum = {k: 0.0 for k in ks}
        allf = {k: 0 for k in ks}
        mrr, ndcg = 0.0, 0.0
        lat = []
        per_task = []
        for rec in recs:
            qid = rec["query_id"]
            gold = set(gt.get(qid, []))
            if not gold:
                continue
            keys = ranked_keys(rec)
            n += 1
            lat.append(rec["meta"]["latency_ms"])
            first_rank = None
            for k in ks:
                topk = keys[:k]
                inter = gold & set(topk)
                if inter:
                    hit[k] += 1
                rsum[k] += len(inter) / len(gold)
                if len(inter) == len(gold):
                    allf[k] += 1
            for i, key in enumerate(keys[:10], 1):
                if key in gold:
                    first_rank = i
                    break
            if first_rank:
                mrr += 1.0 / first_rank
            dcg = sum((1.0 / math.log2(i + 1)) for i, key in enumerate(keys[:10], 1)
                      if key in gold)
            ideal = sum(1.0 / math.log2(i + 1) for i in range(1, min(len(gold), 10) + 1))
            ndcg += dcg / ideal if ideal else 0.0
            per_task.append({"query_id": qid, "n_gold": len(gold),
                             "top": keys[:10]})
        lat.sort()
        row = {"system": name, "n": n,
               "mrr@10": round(mrr / n, 4), "ndcg@10": round(ndcg / n, 4),
               "p50_ms": lat[len(lat) // 2], "p95_ms": lat[int(len(lat) * 0.95)]}
        for k in ks:
            row["hit@%d" % k] = round(hit[k] / n, 4)
            row["R@%d" % k] = round(rsum[k] / n, 4)
            row["all-found@%d" % k] = round(allf[k] / n, 4)
        rows.append((row, per_task))
    return rows


def auroc(scores_labels):
    """Mann-Whitney AUROC。scores_labels: [(score, label)]，label 1=正(有匹配)。"""
    pos = [s for s, l in scores_labels if l == 1]
    neg = [s for s, l in scores_labels if l == 0]
    if not pos or not neg:
        return float("nan")
    wins = ties = 0
    for p in pos:
        for nn in neg:
            if p > nn:
                wins += 1
            elif p == nn:
                ties += 1
    return round((wins + 0.5 * ties) / (len(pos) * len(neg)), 4)


def auprc(scores_labels):
    pts = sorted(scores_labels, key=lambda x: -x[0])
    P = sum(l for _, l in pts)
    if not P:
        return float("nan")
    tp = fp = 0
    prev_r, area = 0.0, 0.0
    for _, l in pts:
        if l:
            tp += 1
        else:
            fp += 1
        r = tp / P
        area += (r - prev_r) * tp / (tp + fp)
        prev_r = r
    return round(area, 4)


def eval_abstain(pos_path, neg_path):
    out = {}
    for label, path in (("pos", pos_path), ("neg", neg_path)):
        out[label] = load_jsonl(path)
    systems = {}
    for label in ("pos", "neg"):
        for rec in out[label]:
            systems.setdefault(rec["meta"]["variant"], {0: [], 1: []})
    for label in ("pos", "neg"):
        for rec in out[label]:
            top1 = rec["results"][0]["score"] if rec["results"] else 0.0
            systems[rec["meta"]["variant"]][1 if label == "pos" else 0].append(top1)
    rows = []
    for name, d in systems.items():
        sl = [(s, 1) for s in d[1]] + [(s, 0) for s in d[0]]
        # FPR @ 正样本误拒率<=2%：阈值=正样本分数2分位，负样本低于阈值视为拒识
        pos_sorted = sorted(d[1])
        thr = pos_sorted[max(0, int(len(pos_sorted) * 0.02))]
        fpr = sum(1 for s in d[0] if s >= thr) / max(1, len(d[0]))
        rows.append({"system": name, "n_pos": len(d[1]), "n_neg": len(d[0]),
                     "auroc": auroc(sl), "auprc": auprc(sl),
                     "FPR@2%FNR": round(fpr, 4),
                     "pos_top1_median": round(pos_sorted[len(pos_sorted) // 2], 4),
                     "neg_top1_median": round(sorted(d[0])[len(d[0]) // 2], 4)
                     if d[0] else None})
    return rows


def md_table(rows):
    if not rows:
        return ""
    cols = list(rows[0].keys())
    lines = ["| " + " | ".join(cols) + " |",
             "|" + "---|" * len(cols)]
    for r in rows:
        lines.append("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("eval")
    e.add_argument("--gt", required=True)
    e.add_argument("--results", nargs="+", required=True)
    e.add_argument("--ks", default="1,3,5,10,20")
    e.add_argument("--out", default=None)
    e.add_argument("--per-task-dir", default=None)
    ab = sub.add_parser("abstain")
    ab.add_argument("--pos", required=True)
    ab.add_argument("--neg", required=True)
    ab.add_argument("--out", default=None)
    a = ap.parse_args()

    if a.cmd == "eval":
        gt = json.load(open(a.gt, encoding="utf-8"))
        ks = [int(x) for x in a.ks.split(",")]
        rows = eval_quality(a.results, gt, ks)
        tbl = md_table([r for r, _ in rows])
        if a.per_task_dir:
            import os
            os.makedirs(a.per_task_dir, exist_ok=True)
            for r, pt in rows:
                json.dump(pt, open("%s/%s.json" % (a.per_task_dir, r["system"]), "w"),
                          indent=1)
    else:
        tbl = md_table(eval_abstain(a.pos, a.neg))
    if a.out:
        open(a.out, "w").write(tbl + "\n")
    print(tbl)


if __name__ == "__main__":
    main()
