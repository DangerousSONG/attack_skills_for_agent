# -*- coding: utf-8 -*-
"""分段多线程断点续传下载(单连接限速场景的应急工具)。
用法: python download_seg.py <url> <out> [总大小]
分块文件 <out>.partNN 持久化, 重跑自动续传; 全部下完拼接并校验大小。
"""
import os
import sys
import threading
import time

import requests

CHUNK = 4 * 1024 * 1024
THREADS = 16

url, out = sys.argv[1], sys.argv[2]
size = int(sys.argv[3]) if len(sys.argv) > 3 else int(
    requests.head(url, timeout=20).headers["Content-Length"])
n_chunks = (size + CHUNK - 1) // CHUNK
lock = threading.Lock()
todo = [i for i in range(n_chunks)
        if not (os.path.exists(out + ".part%04d" % i)
                and os.path.getsize(out + ".part%04d" % i)
                == min(CHUNK, size - i * CHUNK))]
print("total %.0fMB, %d chunks, %d remaining" % (size / 1e6, n_chunks, len(todo)))

def work():
    while True:
        with lock:
            if not todo:
                return
            i = todo.pop(0)
        path = out + ".part%04d" % i
        want = min(CHUNK, size - i * CHUNK)
        have = os.path.getsize(path) if os.path.exists(path) else 0
        headers = {"Range": "bytes=%d-%d" % (i * CHUNK + have, i * CHUNK + want - 1)}
        for attempt in range(5):
            try:
                r = requests.get(url, headers=headers, timeout=120, stream=True)
                mode = "ab" if have else "wb"
                with open(path, mode) as f:
                    for blk in r.iter_content(256 * 1024):
                        f.write(blk)
                if os.path.getsize(path) == want:
                    break
            except requests.RequestException:
                time.sleep(2)
            have = os.path.getsize(path) if os.path.exists(path) else 0
            headers = {"Range": "bytes=%d-%d" % (i * CHUNK + have, i * CHUNK + want - 1)}

threads = [threading.Thread(target=work) for _ in range(THREADS)]
[t.start() for t in threads]
[t.join() for t in threads]

done = all(os.path.exists(out + ".part%04d" % i)
           and os.path.getsize(out + ".part%04d" % i) == min(CHUNK, size - i * CHUNK)
           for i in range(n_chunks))
if done:
    with open(out, "wb") as f:
        for i in range(n_chunks):
            with open(out + ".part%04d" % i, "rb") as p:
                f.write(p.read())
            os.remove(out + ".part%04d" % i)
    print("DONE -> %s (%.0fMB)" % (out, os.path.getsize(out) / 1e6))
else:
    print("INCOMPLETE, rerun to resume")
