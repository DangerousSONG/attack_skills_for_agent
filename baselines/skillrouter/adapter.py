# -*- coding: utf-8 -*-
"""SkillRouter(论文开源 0.6B 双模型管线) 的 /search 常驻服务 — golden_set_v2 评测用。

管线(复现论文 retrieve-and-rerank):
  SkillRouter-Embedding-0.6B 全文本编码(name+desc+body) -> 余弦 top-20
  -> SkillRouter-Reranker-0.6B (yes/no logit diff, full skill text) 重排
语料: 996 攻击技能(与 AgentSkillOS/SkillFlow/skill-hybrid 同底座), key=slug。
模型经 HF_ENDPOINT=https://hf-mirror.com 下载。

CPU 说明: 本机无 GPU, 池向量启动时一次性预编码; 单查询延迟约 10-40s(0.6B reranker×20)。
依赖: baselines/_models_venv, 另需将 SR/SkillRouter 加入 sys.path(其脚本以 src.* 导入)。

用法:
  baselines/_models_venv/Scripts/python.exe baselines/skillrouter/adapter.py --port 8793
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

import torch  # noqa: E402

HERE = Path(__file__).parent          # baselines/skillrouter/
REPO = HERE.parent.parent
SR_DIR = REPO / "SR" / "SkillRouter"
FLAT = Path(os.environ.get("SKILLS_FLAT",
                           r"D:\研究\攻防演练实验\AgentSkillOS\data\attack_skills_flat"))

sys.path.insert(0, str(SR_DIR))       # src.* 包导入
from src.common import (  # noqa: E402
    encode_texts, format_query, format_rerank_prompt, format_skill,
    get_device, get_reranker_template_tokens, load_embedding_model,
    load_reranker_model, tokenize_reranker_text,
)

DEFAULT_PORT = 8793
RETRIEVAL_TOP_K = 20
# 官方 run_open_model_eval.py 默认 encoder_max_length=4096(GPU 口径)。
# CPU 实测 4096 注意力不可行(996 条需数十小时), 本文档评测统一降到 512 tokens
# (检索型 encoder 的常规截断), 其余超参与官方一致 —— 已在实验文档注明口径。
ENCODER_MAX_LEN = 512
RERANKER_MAX_LEN = 512
ENC_BATCH = 32          # CPU 降级
RR_BATCH = 8            # CPU 降级
PROMPT_FORMAT = "flat-full"

STATE = {}


def build_pool():
    pool = []
    for d in sorted(FLAT.iterdir()):
        if not d.is_dir():
            continue
        body = (d / "SKILL.md").read_text(encoding="utf-8", errors="ignore")
        desc = ""
        if body.startswith("---"):
            end = body.find("\n---", 3)
            for line in body[3:end].splitlines():
                if line.strip().startswith("description:"):
                    desc = line.split(":", 1)[1].strip().strip('"')
                    break
        pool.append({"skill_id": d.name, "name": d.name,
                     "description": desc, "body": body})
    return pool


def rerank(query_text, candidates):
    model, tokenizer = STATE["rr_model"], STATE["rr_tokenizer"]
    device = STATE["device"]
    prefix_tokens, suffix_tokens = get_reranker_template_tokens(tokenizer)
    t_yes = tokenizer.convert_tokens_to_ids("yes")
    t_no = tokenizer.convert_tokens_to_ids("no")
    texts = [format_rerank_prompt(c["name"], c.get("description", ""),
                                  c["body"], query_text,
                                  prompt_format=PROMPT_FORMAT)
             for c in candidates]
    tokenized = [tokenize_reranker_text(t, tokenizer, prefix_tokens,
                                      suffix_tokens, RERANKER_MAX_LEN)
                 for t in texts]
    pad_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else 0
    scores = []
    for i in range(0, len(tokenized), RR_BATCH):
        batch = tokenized[i:i + RR_BATCH]
        max_len = max(len(x) for x in batch)
        padded = [[pad_id] * (max_len - len(x)) + x for x in batch]
        masks = [[0] * (max_len - len(x)) + [1] * len(x) for x in batch]
        with torch.no_grad():
            logits = model(
                input_ids=torch.tensor(padded, dtype=torch.long, device=device),
                attention_mask=torch.tensor(masks, dtype=torch.long, device=device),
            ).logits[:, -1, :]
            scores.extend((logits[:, t_yes] - logits[:, t_no]).float().cpu().tolist())
    return scores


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
            return self._send(200, {"status": "ok", "backend": "skillrouter",
                                    "n_skills": STATE.get("n_skills", 0)})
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
        q_emb = encode_texts(STATE["emb_model"], STATE["emb_tokenizer"],
                             [format_query(query, max_len=2000)],
                             ENCODER_MAX_LEN, 1, STATE["device"])
        sims = (q_emb @ STATE["pool_embs"].T)[0]
        k = min(RETRIEVAL_TOP_K, STATE["n_skills"])
        topk_idx = torch.topk(sims, k).indices.tolist()
        candidates = [STATE["pool"][i] for i in topk_idx]
        rr_scores = rerank(query, candidates)
        ranked = sorted(zip(topk_idx, rr_scores), key=lambda x: x[1], reverse=True)
        candidates_out = []
        for rank, (pi, sc) in enumerate(ranked[:top_k]):
            c = STATE["pool"][pi]
            candidates_out.append({
                "slug": c["skill_id"], "name": c["name"],
                "description": (c.get("description") or "")[:60],
                "path": c["skill_id"], "score": round(float(sc), 6),
                "routes": ["sr-embedding-0.6B", "sr-reranker-0.6B"],
            })
        self._send(200, {
            "backend": "skillrouter", "query": query, "abstain": False,
            "hit_layer": "reranker", "l1_entities": [],
            "candidates": candidates_out,
            "meta": {"llm_calls": 0,
                     "latency_ms": round(1000 * (time.time() - t0), 1),
                     "track": "retrieve-and-rerank(0.6B×2, 无LLM)"},
        })


def main():
    ap = argparse.ArgumentParser(description="SkillRouter baseline /search 服务")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = ap.parse_args()

    device = get_device()
    print("[sr] device=%s, 加载 SkillRouter-Embedding-0.6B ..." % device, flush=True)
    emb_model, emb_tokenizer = load_embedding_model(str(REPO / "baselines" / "_models" / "sr-emb"))
    emb_model.to(device).eval()
    print("[sr] 加载 SkillRouter-Reranker-0.6B ...", flush=True)
    rr_model, rr_tokenizer = load_reranker_model(str(REPO / "baselines" / "_models" / "sr-rr"))
    rr_model.to(device).eval()

    pool = build_pool()
    print("[sr] 预编码 %d 技能(COLN CPU 需数分钟) ..." % len(pool), flush=True)
    t0 = time.time()
    pool_embs = encode_texts(
        emb_model, emb_tokenizer,
        [format_skill(x, desc_max=500, body_max=8000) for x in pool],
        ENCODER_MAX_LEN, ENC_BATCH, device)
    STATE.update({"emb_model": emb_model, "emb_tokenizer": emb_tokenizer,
                  "rr_model": rr_model, "rr_tokenizer": rr_tokenizer,
                  "device": device, "pool": pool, "pool_embs": pool_embs,
                  "n_skills": len(pool)})
    print("[sr] 池编码完成 %.0fs" % (time.time() - t0), flush=True)

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print("[sr] 监听 %s:%d, 语料 %d skills" % (args.host, args.port, len(pool)),
          flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
