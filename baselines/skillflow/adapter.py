# -*- coding: utf-8 -*-
"""SkillFlow(论文官方实现) 的 /search 常驻服务 — golden_set_v2 评测用 baseline。

语料: 996 攻击技能(扁平库复制为 SF 语料格式), 与 AgentSkillOS/skill-hybrid 同底座。
赛道: no-LLM 主赛道 — selector 关闭、全部 query_gen 关闭(对比协议 experiment/README §5)。
管线: 复现 SF 官方 default_eval.json —— bge-base-en-v1.5 FAISS 召回 -> bge-reranker-v2-m3
      单级精排(max_content_chars=512, batch 32)。官方 retriever top_k=1000 是针对 36K 语料;
      本评测底座仅 996 条, 取 top_k=100(保留召回器筛序意义, 已在实验文档注明口径)。

依赖: baselines/_models_venv (torch-cpu + sentence-transformers + faiss-cpu)。
模型经 HF_ENDPOINT=https://hf-mirror.com 下载(直连 huggingface.co 在本机不可达)。

首次启动自动: 建语料 -> 建 FAISS 索引(996 技能, CPU 数分钟) -> 起服务。
用法:
  baselines/_models_venv/Scripts/python.exe baselines/skillflow/adapter.py --port 8792
"""
import argparse
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

HERE = Path(__file__).parent          # baselines/skillflow/
REPO = HERE.parent.parent             # 仓库根
SF_SRC = REPO / "SF"                  # SkillFlow 官方实现
FLAT = Path(os.environ.get("SKILLS_FLAT",
                           r"D:\研究\攻防演练实验\AgentSkillOS\data\attack_skills_flat"))
CORPUS = Path(os.environ.get("SF_CORPUS", str(HERE / "corpus_996")))
INDEX = Path(os.environ.get("SF_INDEX", str(HERE / "index_996")))

sys.path.insert(0, str(SF_SRC))

DEFAULT_PORT = 8792
KEY_PREFIX = "attack/"


def build_corpus():
    if (CORPUS / "_metadata" / "index.json").exists():
        return
    print("[sf] 构建语料目录 %s ..." % CORPUS, flush=True)
    index = {}
    for d in sorted(FLAT.iterdir()):
        if not d.is_dir():
            continue
        md = (d / "SKILL.md").read_text(encoding="utf-8", errors="ignore")
        name, desc = d.name, ""
        if md.startswith("---"):
            end = md.find("\n---", 3)
            for line in md[3:end].splitlines():
                if line.strip().startswith("description:"):
                    desc = line.split(":", 1)[1].strip().strip('"')[:500]
                elif line.strip().startswith("name:"):
                    name = line.split(":", 1)[1].strip().strip('"') or d.name
        key = KEY_PREFIX + d.name
        dst = CORPUS / key
        dst.mkdir(parents=True, exist_ok=True)
        (dst / "SKILL.md").write_text(md, encoding="utf-8")
        index[key] = {"name": name, "description": desc, "source": "attack-996"}
    (CORPUS / "_metadata").mkdir(parents=True, exist_ok=True)
    (CORPUS / "_metadata" / "index.json").write_text(
        json.dumps({"skills": index}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[sf] corpus: %d skills" % len(index), flush=True)


NO_LLM_CONFIG = {
    "index": {"input_corpus_path": str(CORPUS), "output_index_path": str(INDEX)},
    "models": {
        "retriever": {
            "top_k": 100,
            # 本地路径(离线): bge-base 用 HF 缓存快照, 其余在 baselines/_models
            "model_name": os.environ.get(
                "SF_BGE_BASE", r"C:\Users\songjiarui\.cache\huggingface\hub"
                              r"\models--BAAI--bge-base-en-v1.5\snapshots"
                              r"\a5beb1e3e68b9ab74eb54cfd186867f64f240e1a"),
            "query_prompt": "Represent this sentence for searching relevant passages: ",
            "batch_size": 64,
            "query_gen": {"enabled": False},
        },
        "reranker": {
            "enabled": True, "input_top_k": 100,
            # 官方 default_eval.json: bge-reranker-v2-m3, max_content_chars=512
            "model_name": str(REPO / "baselines" / "_models" / "bge-reranker-v2-m3"),
            "batch_size": 32, "max_content_chars": 512,
            "query_gen": {"enabled": False},
        },
        "deep_reranker": {
            "enabled": False, "input_top_k": 100,
            "model_name": str(REPO / "baselines" / "_models" / "bge-reranker-v2-m3"),
            "batch_size": 32, "max_content_chars": 512,
            "query_gen": {"enabled": False},
        },
        "selector": {"enabled": False, "input_top_k": 5, "model": "none"},
    },
}


def load_pipeline():
    from skill_flow.config import load_config
    from skill_flow.corpus.loader import load_corpus
    from skill_flow.index.builder import build_index
    from skill_flow.index.encoder import Encoder
    from skill_flow.models.core import SkillFlow
    from skill_flow.reranker.reranker import Reranker
    from skill_flow.retriever.retriever import IndexSearcher

    cfg_path = HERE / "config_nollm.json"
    cfg_path.write_text(json.dumps(NO_LLM_CONFIG, indent=1), encoding="utf-8")
    config = load_config(cfg_path)

    if not (INDEX / "faiss.index").exists():
        print("[sf] 建 FAISS 索引(996 技能, CPU 需数分钟) ...", flush=True)
        INDEX.mkdir(parents=True, exist_ok=True)
        skills = load_corpus(CORPUS)
        encoder = Encoder(config.models.retriever)
        build_index(skills, encoder, INDEX, batch_size=64, corpus_path=CORPUS)
        print("[sf] 索引完成 -> %s" % INDEX, flush=True)

    encoder = Encoder(config.models.retriever)
    searcher = IndexSearcher(INDEX, encoder, config.models.retriever)
    reranker = Reranker(config.models.reranker)
    deep = Reranker(config.models.deep_reranker)
    return SkillFlow(searcher, reranker, deep, selector=None), config


STATE = {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/health":
            return self._send(200, {"status": "ok", "backend": "skillflow",
                                    "n_skills": STATE.get("n_skills", 0),
                                    "track": "no-llm"})
        if u.path == "/search":
            q = parse_qs(u.query)
            return self._search(q.get("query", [""])[0],
                                int(q.get("top_k", ["10"])[0]))
        self._send(404, {"error": "use POST /search or GET /health"})

    def do_POST(self):
        if urlparse(self.path).path != "/search":
            return self._send(404, {"error": "use POST /search"})
        try:
            raw = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)))
                             or b"{}")
        except ValueError:
            return self._send(422, {"error": "bad json"})
        self._search(raw.get("query", ""), int(raw.get("top_k", 10) or 10))

    def _search(self, query, top_k):
        if not query:
            return self._send(422, {"error": "query required"})
        t0 = time.time()
        results = STATE["pipeline"].search(query, top_k=top_k)
        candidates = []
        for r in results[:top_k]:
            key = r.key
            slug = key[len(KEY_PREFIX):] if key.startswith(KEY_PREFIX) else key
            candidates.append({
                "slug": slug, "name": slug, "description": (r.description or "")[:60],
                "path": key, "score": round(float(r.score), 6),
                "routes": ["bge-base", "minilm", "bge-reranker-m3"],
            })
        self._send(200, {
            "backend": "skillflow", "query": query, "abstain": False,
            "hit_layer": "deep_reranker", "l1_entities": [],
            "candidates": candidates,
            "meta": {"llm_calls": 0, "latency_ms": round(1000 * (time.time() - t0), 1),
                     "track": "no-llm(官方default_eval: 召回+单级m3精排@512, 无LLM)"},
        })


def main():
    ap = argparse.ArgumentParser(description="SkillFlow baseline /search 服务")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = ap.parse_args()
    build_corpus()
    pipeline, config = load_pipeline()
    STATE["pipeline"] = pipeline
    skills = json.loads((CORPUS / "_metadata" / "index.json").read_text(
        encoding="utf-8"))["skills"]
    STATE["n_skills"] = len(skills)
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print("[sf] 监听 %s:%d, 语料 %d skills, no-LLM 赛道" %
          (args.host, args.port, STATE["n_skills"]), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
