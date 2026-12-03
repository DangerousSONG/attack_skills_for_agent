#!/usr/bin/env python3
"""build_c2_pool.py — 构建 C2 论文大池的 HY 语料：SF 36K skillsmp + 注入 C1 的 232 GT。

产出: experiment/common/data/c2_hybrid.json  {key: {name, description, path}}

用法: python3 experiment/common/build_c2_pool.py
"""
import json
import os

ROOT = "/home/panjiahao/safe-range/attack_skills_for_agent"
DATA = os.path.join(ROOT, "experiment/common/data")
SF_SKILLS = os.path.join(ROOT, "SF/data/skills")


def main():
    sf_index = json.load(open(os.path.join(SF_SKILLS, "_metadata/index.json"),
                              encoding="utf-8"))["skills"]
    c2 = {}
    skipped = 0
    for key, entry in sf_index.items():
        desc = (entry.get("description") or "").strip()
        if not desc:
            skipped += 1
            continue
        path = os.path.join(SF_SKILLS, key, "SKILL.md")
        c2[key] = {"name": entry.get("name", ""), "description": desc,
                   "path": path if os.path.exists(path) else ""}
    c1 = json.load(open(os.path.join(DATA, "c1_hybrid.json"), encoding="utf-8"))
    c2.update(c1)  # 注入 232 条 GT（key = skillsbench/<task>/<name>）
    json.dump(c2, open(os.path.join(DATA, "c2_hybrid.json"), "w"), indent=1)
    print("C2 pool: %d skills (36K skipped empty: %d, GT injected: %d)"
          % (len(c2), skipped, len(c1)))


if __name__ == "__main__":
    main()
