#!/usr/bin/env python3
"""extract_tb_queries.py — Terminal-Bench original-tasks 提取 Q2 查询集（241 条负样本）。

产出: experiment/common/data/q2.jsonl
  {"query_id", "query", "category", "difficulty", "tags"}

用法: python3 experiment/common/extract_tb_queries.py
"""
import json
import os

import yaml

ROOT = "/home/panjiahao/safe-range/attack_skills_for_agent"
TASKS = os.path.join(ROOT, "bench/terminal-bench/original-tasks")
OUT = os.path.join(ROOT, "experiment/common/data")


def main():
    rows, skipped = [], []
    for task in sorted(os.listdir(TASKS)):
        yf = os.path.join(TASKS, task, "task.yaml")
        if not os.path.exists(yf):
            skipped.append(task)
            continue
        try:
            d = yaml.safe_load(open(yf, encoding="utf-8"))
        except yaml.YAMLError:
            skipped.append(task)
            continue
        instr = (d.get("instruction") or "").strip()
        if not instr:
            skipped.append(task)
            continue
        rows.append({
            "query_id": task,
            "query": instr,
            "category": d.get("category", ""),
            "difficulty": d.get("difficulty", ""),
            "tags": d.get("tags") or [],
        })
    with open(os.path.join(OUT, "q2.jsonl"), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    n_sec = sum(1 for r in rows if r["category"] == "security")
    print("Q2 queries: %d (security: %d), skipped: %d" % (len(rows), n_sec, len(skipped)))


if __name__ == "__main__":
    main()
