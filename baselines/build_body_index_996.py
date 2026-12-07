# -*- coding: utf-8 -*-
"""996 底座限定下构建 skill-hybrid 的 body 片段离线索引（一次性，缓存复用）。

环境与语料限定与 hybrid_server_996.py 完全一致（sec996 tag + 996 扁平库过滤），
产物写入 skill-hybrid/_index_sec996/body_embs_*.npz，查询服务启动时缓存命中即秒加载。

用法:
  baselines/_models_venv/Scripts/python.exe baselines/build_body_index_996.py
"""
import importlib.util
import os
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))          # baselines/
REPO = os.path.dirname(BASE)                               # 仓库根

# ---- 与 hybrid_server_996.py 相同的环境设定（须在 import route 之前）----
os.environ["SKILL_INDEX_TAG"] = "sec996"
os.environ.setdefault("SKILL_EXCLUDE_DIRS", "SF,bench,SR")
os.environ.setdefault(
    "SKILL_EMB_MODEL",
    os.path.join(BASE, "_models", "bge-m3").replace("\\", "/"))
os.environ.setdefault(
    "SKILL_RERANK_MODEL",
    os.path.join(BASE, "_models", "bge-reranker-v2-m3").replace("\\", "/"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ["SKILL_BODY_INDEX"] = "1"
os.environ.setdefault("TOKENIZERS_PARALLELISM", "true")

# 打 996 语料补丁（module 级 import，不启动 server）
spec = importlib.util.spec_from_file_location(
    "hybrid_server_996", os.path.join(BASE, "hybrid_server_996.py"))
h996 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h996)

sys.path.insert(0, os.path.join(REPO, "skill-hybrid"))
import route  # noqa: E402


def main():
    t0 = time.time()
    docs = route.load_corpus()          # 已被 patch 为 996 底座
    from sentence_transformers import SentenceTransformer
    enc = SentenceTransformer(route.model_path(route.EMB_MODEL))
    _, frags, rows = route.load_body_index(docs, enc)
    print('BUILD-DONE skills_with_body=%d frags=%d elapsed=%.0fs'
          % (len(rows), len(frags), time.time() - t0))


if __name__ == '__main__':
    main()
