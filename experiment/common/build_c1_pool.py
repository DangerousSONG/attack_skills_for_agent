#!/usr/bin/env python3
"""build_c1_pool.py — 从 SkillsBench 构建 C1 小池（SF 语料格式 + HY 语料 JSON）。

产出（experiment/common/data/）：
  c1_sf/_metadata/index.json                    SF 语料索引（key = skillsbench/<task>/<name>）
  c1_sf/skillsbench/<task>/<name>/SKILL.md      技能全文（复制）
  c1_hybrid.json                                {key: {name, description, path}}

用法: python3 experiment/common/build_c1_pool.py
"""
import json
import os
import shutil

import yaml

ROOT = "/home/panjiahao/safe-range/attack_skills_for_agent"
TASKS = os.path.join(ROOT, "bench/skillsbench/tasks")
OUT = os.path.join(ROOT, "experiment/common/data")
C1_SF = os.path.join(OUT, "c1_sf")


def parse_skill_md(path):
    """从 SKILL.md frontmatter 取 (name, description)。"""
    text = open(path, encoding="utf-8", errors="replace").read()
    if not text.startswith("---"):
        return "", ""
    end = text.find("\n---", 3)
    if end == -1:
        return "", ""
    try:
        meta = yaml.safe_load(text[3:end]) or {}
    except yaml.YAMLError:
        return "", ""
    return str(meta.get("name", "")), str(meta.get("description", "")).strip()


def main():
    os.makedirs(os.path.join(C1_SF, "_metadata"), exist_ok=True)
    index, hybrid, skipped = {}, {}, []
    for task in sorted(os.listdir(TASKS)):
        sdir = os.path.join(TASKS, task, "environment", "skills")
        if not os.path.isdir(sdir):
            continue
        for sname in sorted(os.listdir(sdir)):
            md = os.path.join(sdir, sname, "SKILL.md")
            if not os.path.exists(md):
                continue
            key = "skillsbench/%s/%s" % (task, sname)
            name, desc = parse_skill_md(md)
            if not desc:  # SF loader 会过滤空 description，两侧口径一致跳过
                skipped.append(key)
                continue
            dst = os.path.join(C1_SF, key)
            os.makedirs(dst, exist_ok=True)
            shutil.copyfile(md, os.path.join(dst, "SKILL.md"))
            index[key] = {"name": name or sname, "description": desc,
                          "source": "skillsbench"}
            hybrid[key] = {"name": name or sname, "description": desc, "path": md}

    json.dump({"skills": index},
              open(os.path.join(C1_SF, "_metadata", "index.json"), "w"), indent=1)
    json.dump(hybrid, open(os.path.join(OUT, "c1_hybrid.json"), "w"), indent=1)
    print("C1 pool: %d skills (skipped empty-description: %d)"
          % (len(index), len(skipped)))
    if skipped:
        print("skipped:", skipped)


if __name__ == "__main__":
    main()
