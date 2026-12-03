#!/usr/bin/env python3
"""校验 SRA-Bench 本地数据完整性，并打印结构摘要（也可作为加载示例）。

校验内容：
  - corpus/corpus.json 与 instances/*.json 均为合法 JSON
  - 记录数与论文公布口径核对：26,262 条技能语料、5,400 条测试实例、636 条 gold 技能
  - 每条实例的 skill_annotations 都能在语料中找到（引用完整性）
  - 字段完整性：corpus 需有 skill_id/name/description/content；
    instance 需有 instance_id/dataset/question/skill_annotations/eval_data

用法：python3 verify_data.py [--data-dir ../data]
退出码：全部通过为 0，否则为 1。
"""
import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent

DATASETS = ["theoremqa", "logicbench", "toolqa", "champ", "medcalcbench", "bigcodebench"]

# 论文 (arXiv:2604.24594) 公布的规模
EXPECTED = {
    "corpus_total": 26262,
    "gold_skills": 636,
    "instances_total": 5400,
    "per_dataset": {
        "theoremqa": 747, "logicbench": 760, "toolqa": 1430,
        "champ": 223, "medcalcbench": 1100, "bigcodebench": 1140,
    },
}

CORPUS_FIELDS = {"skill_id", "name", "description", "content"}
INSTANCE_FIELDS = {"instance_id", "dataset", "question", "skill_annotations", "eval_data"}


def load_json(path: Path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", type=Path, default=SCRIPT_DIR.parent / "data")
    args = ap.parse_args()
    data_dir: Path = args.data_dir

    errors, warns = [], []

    # ---------- corpus ----------
    corpus_path = data_dir / "corpus" / "corpus.json"
    print(f"[corpus] {corpus_path}")
    corpus = load_json(corpus_path)
    print(f"  技能总数: {len(corpus)}（论文口径 {EXPECTED['corpus_total']}）")
    if len(corpus) != EXPECTED["corpus_total"]:
        warns.append(f"corpus 总数 {len(corpus)} != {EXPECTED['corpus_total']}")
    ids = [s.get("skill_id") for s in corpus]
    if len(ids) != len(set(ids)):
        errors.append("corpus 存在重复 skill_id")
    missing_fields = sum(1 for s in corpus if not CORPUS_FIELDS <= set(s))
    if missing_fields:
        errors.append(f"corpus 有 {missing_fields} 条缺少必备字段 {sorted(CORPUS_FIELDS)}")
    n_with_tools = sum(1 for s in corpus if s.get("tools"))
    print(f"  带 tools 定义的技能: {n_with_tools}")
    corpus_ids = set(ids)

    # ---------- instances ----------
    print("\n[instances]")
    gold_ids, total = set(), 0
    header = f"  {'dataset':<14}{'count':>7}  {'expected':>8}  fields_ok  refs_ok"
    print(header)
    for name in DATASETS:
        path = data_dir / "instances" / f"{name}.json"
        inst = load_json(path)
        total += len(inst)
        exp = EXPECTED["per_dataset"][name]
        fields_ok = all(INSTANCE_FIELDS <= set(i) for i in inst)
        refs_ok = True
        for i in inst:
            for sid in i["skill_annotations"]:
                gold_ids.add(sid)
                if sid not in corpus_ids:
                    refs_ok = False
        if len(inst) != exp:
            warns.append(f"{name} 数量 {len(inst)} != {exp}")
        if not fields_ok:
            errors.append(f"{name} 有实例缺少必备字段 {sorted(INSTANCE_FIELDS)}")
        if not refs_ok:
            errors.append(f"{name} 存在无法在 corpus 中解析的 skill 引用")
        print(f"  {name:<14}{len(inst):>7}  {exp:>8}  {str(fields_ok):>9}  {str(refs_ok):>7}")

    print(f"\n  实例总数: {total}（论文口径 {EXPECTED['instances_total']}）")
    if total != EXPECTED["instances_total"]:
        warns.append(f"实例总数 {total} != {EXPECTED['instances_total']}")
    print(f"  gold 技能数（实例引用去重）: {len(gold_ids)}（论文口径 {EXPECTED['gold_skills']}）")
    if len(gold_ids) != EXPECTED["gold_skills"]:
        warns.append(f"gold 技能数 {len(gold_ids)} != {EXPECTED['gold_skills']}")

    # ---------- 样例 ----------
    print("\n[样例] corpus[0] 字段:")
    s0 = corpus[0]
    for k, v in s0.items():
        preview = str(v).replace("\n", " ")[:80]
        print(f"  {k}: {preview}")
    inst0 = load_json(data_dir / "instances" / "theoremqa.json")[0]
    print("\n[样例] theoremqa 实例:")
    print("  " + json.dumps(inst0, ensure_ascii=False)[:300])

    # ---------- 结论 ----------
    print()
    for w in warns:
        print(f"WARN: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    if errors:
        print("\n校验失败 ❌")
        return 1
    print("\n校验通过 ✅" + ("（存在与论文口径不一致的 WARN，见上）" if warns else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
