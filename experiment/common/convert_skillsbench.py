#!/usr/bin/env python3
"""convert_skillsbench.py — SkillsBench task.md 转换为评测用查询/GT/SF harness 目录。

产出（均写入 experiment/common/data/）：
  tasks_sf/<task>/instruction.md        SF harness 需要的指令文件（## Task 正文）
  tasks_sf/<task>/environment/skills    软链 -> bench 原目录
  q1.jsonl                              {"query_id", "query"} 87 条
  gt.json                               {task_id: ["skillsbench/<task>/<name>", ...]}
  frontmatter.json                      {task_id: {required_skills, distractor_skills, category, difficulty, tags}}

用法: python3 experiment/common/convert_skillsbench.py
"""
import json
import os
import re
import sys

import yaml

ROOT = "/home/panjiahao/safe-range/attack_skills_for_agent"
TASKS = os.path.join(ROOT, "bench/skillsbench/tasks")
OUT = os.path.join(ROOT, "experiment/common/data")
TASKS_SF = os.path.join(OUT, "tasks_sf")


def parse_task(md_path):
    """返回 (frontmatter_dict, body)。无 frontmatter 时 body 为全文。"""
    text = open(md_path, encoding="utf-8").read()
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            fm = yaml.safe_load(text[3:end]) or {}
            return fm, text[end + 4:]
    return {}, text


def extract_instruction(body):
    """取 '## Task' 一节正文；没有该节则退回全文。"""
    m = re.search(r"^##\s+Task\s*\n(.*?)(?=^##\s|\Z)", body, re.M | re.S)
    instr = (m.group(1) if m else body).strip()
    return instr


def main():
    os.makedirs(TASKS_SF, exist_ok=True)
    q1, gt, fms, skipped = [], {}, [], []
    for task in sorted(os.listdir(TASKS)):
        tdir = os.path.join(TASKS, task)
        md = os.path.join(tdir, "task.md")
        if not os.path.isdir(tdir) or not os.path.exists(md):
            skipped.append((task, "no task.md"))
            continue
        fm, body = parse_task(md)
        instr = extract_instruction(body)
        if not instr:
            skipped.append((task, "empty instruction"))
            continue
        sdir = os.path.join(tdir, "environment", "skills")
        skills = sorted(
            d for d in os.listdir(sdir)
            if os.path.exists(os.path.join(sdir, d, "SKILL.md"))
        ) if os.path.isdir(sdir) else []
        if not skills:
            skipped.append((task, "no skills"))
            continue

        # SF harness 目录
        out_t = os.path.join(TASKS_SF, task)
        os.makedirs(os.path.join(out_t, "environment"), exist_ok=True)
        with open(os.path.join(out_t, "instruction.md"), "w", encoding="utf-8") as f:
            f.write(instr + "\n")
        link = os.path.join(out_t, "environment", "skills")
        if not os.path.islink(link) and not os.path.exists(link):
            os.symlink(sdir, link)

        meta = fm.get("metadata", {}) or {}
        q1.append({"query_id": task, "query": instr})
        gt[task] = ["skillsbench/%s/%s" % (task, s) for s in skills]
        fms.append({
            "task_id": task,
            "required_skills": meta.get("required_skills") or [],
            "distractor_skills": meta.get("distractor_skills") or [],
            "category": meta.get("category", ""),
            "difficulty": meta.get("difficulty", ""),
            "tags": meta.get("tags") or [],
        })

    with open(os.path.join(OUT, "q1.jsonl"), "w", encoding="utf-8") as f:
        for r in q1:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    json.dump(gt, open(os.path.join(OUT, "gt.json"), "w"), indent=1)
    json.dump(fms, open(os.path.join(OUT, "frontmatter.json"), "w"), indent=1)

    n_req = sum(1 for x in fms if x["required_skills"])
    n_dis = sum(1 for x in fms if x["distractor_skills"])
    print("tasks: %d, gt skills: %d, with required_skills: %d, with distractors: %d"
          % (len(q1), sum(len(v) for v in gt.values()), n_req, n_dis))
    if skipped:
        print("skipped:", skipped, file=sys.stderr)


if __name__ == "__main__":
    main()
