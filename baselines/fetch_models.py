# -*- coding: utf-8 -*-
"""批量下载评测所需模型到 baselines/_models/。
来源: BAAI/* 走 ModelScope(单连接1.9MB/s, 分段16线程),
      pipizhao/*(SkillRouter) 走 hf-mirror, MiniLM 走 hf-mirror。
用法: baselines/_models_venv/Scripts/python.exe fetch_models.py <all|bge-m3|reranker|minilm|sr-emb|sr-rr>
"""
import json
import os
import sys
import threading
import time
from pathlib import Path

import requests

BASE = Path(__file__).parent / "_models"
CHUNK = 8 * 1024 * 1024
THREADS = 16

MODELS = {
    "bge-m3": {
        "src": "ms", "repo": "BAAI/bge-m3",
        "files": ["pytorch_model.bin", "config.json", "tokenizer.json",
                  "tokenizer_config.json", "special_tokens_map.json",
                  "sentencepiece.bpe.model", "1_Pooling/config.json",
                  "modules.json", "sentence_bert_config.json"],
    },
    "bge-reranker-v2-m3": {
        "src": "ms", "repo": "BAAI/bge-reranker-v2-m3",
        "files": ["model.safetensors", "config.json", "tokenizer.json",
                  "tokenizer_config.json", "special_tokens_map.json",
                  "sentencepiece.bpe.model"],
    },
    "minilm": {
        "src": "hfm", "repo": "cross-encoder/ms-marco-MiniLM-L-6-v2",
        "files": ["model.safetensors", "config.json", "tokenizer.json",
                  "tokenizer_config.json", "special_tokens_map.json"],
    },
    "sr-emb": {
        "src": "hfm", "repo": "pipizhao/SkillRouter-Embedding-0.6B",
        "files": ["model.safetensors", "config.json", "tokenizer.json",
                  "tokenizer_config.json", "special_tokens_map.json"],
    },
    "sr-rr": {
        "src": "hfm", "repo": "pipizhao/SkillRouter-Reranker-0.6B",
        "files": ["model.safetensors", "config.json", "tokenizer.json",
                  "tokenizer_config.json", "special_tokens_map.json"],
    },
}


def ms_size(repo, path):
    r = requests.get("https://modelscope.cn/api/v1/models/%s/repo/files?Revision=master&Root=%s"
                     % (repo, os.path.dirname(path)), timeout=20)
    root = os.path.dirname(path)
    prefix = (root + "/") if root else ""
    for f in r.json()["Data"]["Files"]:
        if f["Path"] == prefix + os.path.basename(path):
            return f["Size"]
    raise RuntimeError("not found: " + path)


def url_for(src, repo, path):
    if src == "ms":
        return ("https://modelscope.cn/api/v1/models/%s/repo?Revision=master&FilePath=%s"
                % (repo, path))
    return "https://hf-mirror.com/%s/resolve/main/%s" % (repo, path)


def seg_download(url, out, size):
    out.parent.mkdir(parents=True, exist_ok=True)
    n = (size + CHUNK - 1) // CHUNK
    todo = [i for i in range(n) if not (out.with_name(out.name + ".part%04d" % i).exists()
               and out.with_name(out.name + ".part%04d" % i).stat().st_size
               == min(CHUNK, size - i * CHUNK))]
    lock = threading.Lock()

    def work():
        while True:
            with lock:
                if not todo:
                    return
                i = todo.pop(0)
            part = out.with_name(out.name + ".part%04d" % i)
            want = min(CHUNK, size - i * CHUNK)
            for _ in range(6):
                have = part.stat().st_size if part.exists() else 0
                if have >= want:
                    break
                try:
                    r = requests.get(url, headers={"Range": "bytes=%d-%d" % (
                        i * CHUNK + have, i * CHUNK + want - 1)},
                        timeout=180, stream=True)
                    with open(part, "ab" if have else "wb") as f:
                        for blk in r.iter_content(512 * 1024):
                            f.write(blk)
                except requests.RequestException:
                    time.sleep(2)
    ts = [threading.Thread(target=work) for _ in range(THREADS)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    ok = all(out.with_name(out.name + ".part%04d" % i).exists()
             and out.with_name(out.name + ".part%04d" % i).stat().st_size
             == min(CHUNK, size - i * CHUNK) for i in range(n))
    if not ok:
        raise RuntimeError("incomplete: %s (rerun resumes)" % out.name)
    with open(out, "wb") as f:
        for i in range(n):
            p = out.with_name(out.name + ".part%04d" % i)
            f.write(p.read_bytes())
            p.unlink()


def fetch(key):
    m = MODELS[key]
    dst = BASE / key
    dst.mkdir(parents=True, exist_ok=True)
    for path in m["files"]:
        out = dst / path
        if out.exists():
            print("  skip %s" % path, flush=True)
            continue
        url = url_for(m["src"], m["repo"], path)
        if m["src"] == "ms":
            size = ms_size(m["repo"], path)
        else:
            try:  # HF API(直连可达)给出准确 blob 大小
                api = requests.get("https://huggingface.co/api/models/%s?blobs=true"
                                   % m["repo"], timeout=20).json()
                size = next(f["size"] for f in api["siblings"]
                            if f["rfilename"] == path)
            except Exception:
                r = requests.get(url, headers={"Range": "bytes=0-0"}, timeout=20)
                cr = r.headers.get("Content-Range", "")
                size = int(cr.split("/")[-1]) if "/" in cr else max(1, len(r.content))
        print("  %s (%.0fMB) ..." % (path, size / 1e6), flush=True)
        t0 = time.time()
        if size > 32 * 1024 * 1024:
            seg_download(url, out, size)
        else:
            out.parent.mkdir(parents=True, exist_ok=True)
            for _ in range(5):
                try:
                    r = requests.get(url, timeout=120)
                    if r.status_code == 200 and len(r.content) == size:
                        out.write_bytes(r.content)
                        break
                except requests.RequestException:
                    time.sleep(2)
            else:
                raise RuntimeError("small file failed: " + path)
        print("    done %.0fs" % (time.time() - t0), flush=True)
    (dst / "_source.json").write_text(json.dumps(m, ensure_ascii=False))


if __name__ == "__main__":
    which = sys.argv[1:] or ["all"]
    keys = list(MODELS) if which == ["all"] else which
    for k in keys:
        print("[%s]" % k, flush=True)
        fetch(k)
    print("ALL DONE")
