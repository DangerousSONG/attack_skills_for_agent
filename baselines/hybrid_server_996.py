# -*- coding: utf-8 -*-
"""skill-hybrid 的 996 底座限定版常驻服务 — golden_set_v2 公平对比用。

背景: route.py 默认走全仓库 security 语料(1807 条), 而 AgentSkillOS/SkillFlow/
SkillRouter 三个 baseline 都在 996 攻击库上评测。为遵守 experiment/README
"语料完全统一"协议, 这里 monkeypatch route.load_corpus, 只保留 996 库 slug。

实现: import route 前设 SKILL_INDEX_TAG=sec996(独立关键词索引/embedding 缓存,
不覆盖 1807 全量索引), 再打补丁启动 server.py 的 main。
语料: 与 SF/SR/OS 相同的 996 底座(D:\\研究\\攻防演练实验\\AgentSkillOS\\data\\attack_skills_flat)。

用法:
  baselines/_models_venv/Scripts/python.exe baselines/hybrid_server_996.py --port 8788
"""
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))          # baselines/
REPO = os.path.dirname(BASE)                               # 仓库根
FLAT = os.environ.get("SKILLS_FLAT",
                      r"D:\研究\攻防演练实验\AgentSkillOS\data\attack_skills_flat")

os.environ["SKILL_INDEX_TAG"] = "sec996"
os.environ.setdefault("SKILL_EXCLUDE_DIRS", "SF,bench,SR")
os.environ.setdefault(
    "SKILL_EMB_MODEL",
    os.path.join(BASE, "_models", "bge-m3").replace("\\", "/"))
os.environ.setdefault(
    "SKILL_RERANK_MODEL",
    os.path.join(BASE, "_models", "bge-reranker-v2-m3").replace("\\", "/"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")

sys.path.insert(0, os.path.join(REPO, "skill-hybrid"))

import route  # noqa: E402  (INDEX_PKL/INDEX_DIR 在 import 时按 sec996 tag 定型)

_orig_load_corpus = route.load_corpus


def load_corpus_996():
    docs = _orig_load_corpus()
    flat = set(os.listdir(FLAT))
    kept = {s: d for s, d in docs.items() if s in flat}
    sys.stderr.write("[hybrid-996] 语料限定 996 底座: %d/%d 条\n"
                     % (len(kept), len(docs)))
    return kept


route.load_corpus = load_corpus_996

if __name__ == "__main__":
    import server
    sys.argv = [os.path.join(REPO, "skill-hybrid", "server.py")] + sys.argv[1:]
    server.main()
