#!/usr/bin/env python3
"""sf_corpus_adapter.py — 本仓库攻击语料(1607) 转 SF 语料格式（C3），供 E03。

语料口径与 skill-hybrid 的 load_corpus() 完全一致（同一函数产出），
排除路由层目录；SF 侧过滤空 description 时两边可能略差，报告条数。

产出:
  experiment/common/data/c3_sf/_metadata/index.json + <slug>/SKILL.md（复制）
  experiment/common/data/c3_hybrid.json

用法: python3 experiment/common/sf_corpus_adapter.py
"""
import json
import os
import shutil
import sys

ROOT = "/home/panjiahao/safe-range/attack_skills_for_agent"
sys.path.insert(0, os.path.join(ROOT, "skill-hybrid"))
import route as H  # noqa: E402

OUT = os.path.join(ROOT, "experiment/common/data")
C3_SF = os.path.join(OUT, "c3_sf")


def main():
    docs = H.load_corpus()  # {slug: (name, description, zh_signals, path)}
    os.makedirs(os.path.join(C3_SF, "_metadata"), exist_ok=True)
    index, hybrid, skipped = {}, {}, []
    for slug, (name, desc, _zh, path) in sorted(docs.items()):
        if not desc.strip():
            skipped.append(slug)
            continue
        key = "attack/%s" % slug
        dst = os.path.join(C3_SF, key)
        os.makedirs(dst, exist_ok=True)
        if path and os.path.exists(path):
            shutil.copyfile(path, os.path.join(dst, "SKILL.md"))
        else:  # 找不到原文时以 description 兜底生成最小 SKILL.md
            with open(os.path.join(dst, "SKILL.md"), "w", encoding="utf-8") as f:
                f.write("---\nname: %s\ndescription: %s\n---\n" % (name, desc))
        index[key] = {"name": name, "description": desc, "source": "attack-repo"}
        hybrid[key] = {"name": name, "description": desc, "path": path}
    json.dump({"skills": index},
              open(os.path.join(C3_SF, "_metadata", "index.json"), "w"), indent=1)
    json.dump(hybrid, open(os.path.join(OUT, "c3_hybrid.json"), "w"), indent=1)
    print("C3 corpus: %d skills (skipped empty: %d)" % (len(index), len(skipped)))


if __name__ == "__main__":
    main()
