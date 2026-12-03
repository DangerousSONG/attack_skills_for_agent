#!/usr/bin/env python3
"""下载 SRA-Bench 数据集到 ../data 目录。

数据来源（两处内容一致，互为镜像）：
  1. HuggingFace（主源）: https://huggingface.co/datasets/WeihangSu/SRA-Bench
       corpus/corpus.json + instances/{dataset}.json
  2. GitHub 官方仓库（备用）: https://github.com/oneal2000/SR-Agents
       data/bench/corpus/corpus.json.zip + data/bench/instances/{dataset}.json

用法：
  python3 download_data.py                # 自动：先试 HuggingFace，失败回退 GitHub
  python3 download_data.py --source hf    # 只用 HuggingFace（可用 HF_ENDPOINT 指定镜像）
  python3 download_data.py --source github
  python3 download_data.py --force        # 覆盖已存在的文件

环境变量：
  HF_ENDPOINT   HuggingFace 端点，国内可设为 https://hf-mirror.com
"""
import argparse
import json
import os
import shutil
import socket
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
DATA_DIR = SCRIPT_DIR.parent / "data"

DATASETS = ["theoremqa", "logicbench", "toolqa", "champ", "medcalcbench", "bigcodebench"]

HF_REPO = "https://huggingface.co/datasets/WeihangSu/SRA-Bench/resolve/main"
GH_REPO = "https://raw.githubusercontent.com/oneal2000/SR-Agents/main/data/bench"

CONNECT_TIMEOUT = 15  # 秒；HF 在国内不通时快速失败以便回退
READ_CHUNK = 1 << 20  # 1 MiB


def hf_base() -> str:
    endpoint = os.environ.get("HF_ENDPOINT", "").rstrip("/")
    if endpoint:
        return f"{endpoint}/datasets/WeihangSu/SRA-Bench/resolve/main"
    return HF_REPO


def download(url: str, dest: Path, desc: str) -> None:
    """流式下载 url 到 dest（先写临时文件再改名，避免半截文件）。"""
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "sra-bench-fetch/1.0"})
    with urllib.request.urlopen(req, timeout=CONNECT_TIMEOUT) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        got = 0
        with open(tmp, "wb") as f:
            while True:
                chunk = resp.read(READ_CHUNK)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if total:
                    pct = got * 100 // total
                    print(f"\r    {desc}: {got / 2**20:.1f}/{total / 2**20:.1f} MiB ({pct}%)",
                          end="", flush=True)
    tmp.replace(dest)
    print(f"\r    {desc}: 完成 -> {dest} ({got / 2**20:.1f} MiB)          ")


def fetch_from_hf(force: bool) -> None:
    """从 HuggingFace 拉取：corpus 为未压缩的 corpus.json。"""
    base = hf_base()
    # corpus
    corpus_out = DATA_DIR / "corpus" / "corpus.json"
    if corpus_out.exists() and not force:
        print(f"  [跳过] {corpus_out} 已存在")
    else:
        corpus_out.parent.mkdir(parents=True, exist_ok=True)
        download(f"{base}/corpus/corpus.json", corpus_out, "corpus.json")
    # instances
    inst_dir = DATA_DIR / "instances"
    inst_dir.mkdir(parents=True, exist_ok=True)
    for name in DATASETS:
        out = inst_dir / f"{name}.json"
        if out.exists() and not force:
            print(f"  [跳过] {out} 已存在")
            continue
        download(f"{base}/instances/{name}.json", out, f"instances/{name}.json")


def fetch_from_github(force: bool) -> None:
    """从 GitHub 官方仓库拉取：corpus 是 zip 包，下载后解压成 corpus.json。"""
    # corpus (zip -> 解压)
    corpus_out = DATA_DIR / "corpus" / "corpus.json"
    if corpus_out.exists() and not force:
        print(f"  [跳过] {corpus_out} 已存在")
    else:
        corpus_out.parent.mkdir(parents=True, exist_ok=True)
        zip_path = DATA_DIR / "corpus" / "corpus.json.zip"
        download(f"{GH_REPO}/corpus/corpus.json.zip", zip_path, "corpus.json.zip")
        print("    解压 corpus.json.zip ...")
        with zipfile.ZipFile(zip_path) as z:
            with z.open("corpus.json") as src, open(corpus_out, "wb") as dst:
                shutil.copyfileobj(src, dst, READ_CHUNK)
        zip_path.unlink()
        print(f"    解压完成 -> {corpus_out}")
    # instances
    inst_dir = DATA_DIR / "instances"
    inst_dir.mkdir(parents=True, exist_ok=True)
    for name in DATASETS:
        out = inst_dir / f"{name}.json"
        if out.exists() and not force:
            print(f"  [跳过] {out} 已存在")
            continue
        download(f"{GH_REPO}/instances/{name}.json", out, f"instances/{name}.json")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=["auto", "hf", "github"], default="auto",
                    help="数据源，默认 auto（hf 失败后自动回退 github）")
    ap.add_argument("--force", action="store_true", help="重新下载已存在的文件")
    args = ap.parse_args()

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    socket.setdefaulttimeout(CONNECT_TIMEOUT)

    order = ["hf", "github"] if args.source == "auto" else [args.source]
    for src in order:
        print(f"== 数据源: {'HuggingFace (' + hf_base() + ')' if src == 'hf' else 'GitHub (oneal2000/SR-Agents)'} ==")
        try:
            if src == "hf":
                fetch_from_hf(args.force)
            else:
                fetch_from_github(args.force)
        except (urllib.error.URLError, OSError, zipfile.BadZipFile) as e:
            print(f"  [失败] {type(e).__name__}: {e}")
            if src != order[-1]:
                print("  回退到下一个数据源 ...")
                continue
            return 1
        break

    # 简单完整性检查：都是合法 JSON 且非空
    ok = True
    corpus = DATA_DIR / "corpus" / "corpus.json"
    files = [corpus] + [DATA_DIR / "instances" / f"{n}.json" for n in DATASETS]
    for f in files:
        try:
            with open(f, encoding="utf-8") as fp:
                n = len(json.load(fp))
            print(f"  {f.relative_to(DATA_DIR)}: {n} 条记录")
        except Exception as e:  # noqa: BLE001 - 汇总所有错误后统一退出
            print(f"  [损坏] {f}: {e}")
            ok = False
    if not ok:
        return 1
    print(f"\n下载完成，数据位于 {DATA_DIR}")
    print("运行 'python3 scripts/verify_data.py' 做完整校验。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
