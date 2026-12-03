#!/usr/bin/env python3
"""build_e08_data.py — E08 数据构建。

维度 A：解析 frontmatter distractor_skills → bench SKILL.md，构建
  C1' = C1 + 解析到的 distractor（key 加 ``distractor/`` 前缀）：
    data/c1p_sf/            SF 语料格式（_metadata/index.json + 目录）
    data/c1p_hybrid.json    HY 语料 JSON
    data/distractor_resolution.json  解析报告（含跳过清单）

维度 B：合成近重复扰动语料
    data/c1dup_sf/ / data/c1dup_hybrid.json
    = C1 + 指定 GT 技能的 5 份复制（key 加 ``#dup1..5`` 后缀）

用法:
  python3 build_e08_data.py distractor
  python3 build_e08_data.py dup --dup-src skillsbench/<task>/<skill>
"""
import argparse
import glob
import json
import os
import re
import shutil

ROOT = "/home/panjiahao/safe-range/attack_skills_for_agent"
E08 = os.path.join(ROOT, "experiment/E08-distractor-robustness")
COMMON = os.path.join(ROOT, "experiment/common/data")
BENCH = os.path.join(ROOT, "bench/skillsbench")


def bench_name_index():
    """bench 全库（tasks + tasks-extra）SKILL.md：目录名与 frontmatter name → 路径。"""
    idx = {}
    for p in glob.glob(os.path.join(BENCH, "tasks/*/environment/skills/*/SKILL.md")) + \
             glob.glob(os.path.join(BENCH, "tasks-extra/*/environment/skills/*/SKILL.md")):
        txt = open(p, encoding="utf-8", errors="replace").read()
        m = re.search(r"^name:\s*(.+)$", txt, re.M)
        nm = m.group(1).strip().strip('"').strip("'") if m else None
        dirn = p.split("/")[-2]
        for key in {nm, dirn} - {None}:
            idx.setdefault(key, p)
    return idx


def parse_skill_md(path):
    txt = open(path, encoding="utf-8", errors="replace").read()
    m = re.search(r'^description:\s*"(.*)"\s*$', txt, re.M) or \
        re.search(r"^description:\s*(.+)$", txt, re.M)
    desc = m.group(1).strip() if m else ""
    m = re.search(r"^name:\s*(.+)$", txt, re.M)
    nm = m.group(1).strip().strip('"').strip("'") if m else ""
    return nm, desc


def copy_sf_corpus(src, dst):
    """整树复制 SF 语料，返回可写 index dict 的路径。"""
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    return os.path.join(dst, "_metadata", "index.json")


def cmd_distractor():
    fm = json.load(open(os.path.join(COMMON, "frontmatter.json"), encoding="utf-8"))
    tasks = [t for t in fm if t.get("distractor_skills")]
    bidx = bench_name_index()

    resolved, skipped = {}, {}
    for t in tasks:
        for name in t["distractor_skills"]:
            if name in resolved or name in skipped:
                continue
            if name in bidx:
                resolved[name] = bidx[name]
            else:
                skipped[name] = t["task_id"]
    report = {
        "tasks_with_distractors": len(tasks),
        "distractor_names_total": sorted({n for t in tasks for n in t["distractor_skills"]}),
        "resolved": resolved,
        "skipped": skipped,
        "resolution_rate": len(resolved) / max(1, len(resolved) + len(skipped)),
        "task_map": {t["task_id"]: t["distractor_skills"] for t in tasks},
    }
    os.makedirs(os.path.join(E08, "data"), exist_ok=True)
    json.dump(report, open(os.path.join(E08, "data/distractor_resolution.json"), "w"),
              indent=1, ensure_ascii=False)
    print("resolved %d/%d" % (len(resolved), len(resolved) + len(skipped)))

    # HY: C1' = C1 + distractor/<name>
    c1h = json.load(open(os.path.join(COMMON, "c1_hybrid.json"), encoding="utf-8"))
    c1p = dict(c1h)
    # SF: 整树复制后追加
    idx_path = copy_sf_corpus(os.path.join(COMMON, "c1_sf"),
                              os.path.join(E08, "data/c1p_sf"))
    sidx = json.load(open(idx_path, encoding="utf-8"))
    for name, path in sorted(resolved.items()):
        key = "distractor/" + name
        nm, desc = parse_skill_md(path)
        if not desc:
            print("WARN empty description:", key)
        c1p[key] = {"name": nm or name, "description": desc, "path": path}
        sidx["skills"][key] = {"name": nm or name, "description": desc,
                               "source": "distractor"}
        ddir = os.path.join(E08, "data/c1p_sf", key)
        os.makedirs(ddir, exist_ok=True)
        shutil.copyfile(path, os.path.join(ddir, "SKILL.md"))
    json.dump(c1p, open(os.path.join(E08, "data/c1p_hybrid.json"), "w"),
              indent=1, ensure_ascii=False)
    json.dump(sidx, open(idx_path, "w"), indent=1, ensure_ascii=False)
    print("C1' = %d skills (C1 %d + %d distractor)" % (len(c1p), len(c1h), len(resolved)))


def cmd_dup(dup_src):
    c1h = json.load(open(os.path.join(COMMON, "c1_hybrid.json"), encoding="utf-8"))
    assert dup_src in c1h, "dup-src 不在 C1: " + dup_src
    entry = c1h[dup_src]
    out_h = dict(c1h)
    idx_path = copy_sf_corpus(os.path.join(COMMON, "c1_sf"),
                              os.path.join(E08, "data/c1dup_sf"))
    sidx = json.load(open(idx_path, encoding="utf-8"))
    for i in range(1, 6):
        key = "%s#dup%d" % (dup_src, i)
        out_h[key] = dict(entry)
        sidx["skills"][key] = {"name": entry["name"],
                               "description": entry["description"],
                               "source": "dup"}
        ddir = os.path.join(E08, "data/c1dup_sf", key)
        os.makedirs(ddir, exist_ok=True)
        shutil.copyfile(entry["path"], os.path.join(ddir, "SKILL.md"))
    json.dump(out_h, open(os.path.join(E08, "data/c1dup_hybrid.json"), "w"),
              indent=1, ensure_ascii=False)
    json.dump(sidx, open(idx_path, "w"), indent=1, ensure_ascii=False)
    print("C1_dup = %d skills (C1 %d + 5 dup of %s)" % (len(out_h), len(c1h), dup_src))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["distractor", "dup"])
    ap.add_argument("--dup-src", default=None)
    a = ap.parse_args()
    if a.mode == "distractor":
        cmd_distractor()
    else:
        cmd_dup(a.dup_src)
