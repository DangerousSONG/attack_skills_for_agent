#!/bin/bash
# E04 正式档位串行执行器：门控 -> HY-D(87q) -> 门控 -> SF-B(87q)
# 门控：pgrep 计数 >=6 则 sleep 300 重试（脚本文件名不含适配器名，避免自匹配）
set -u
E04=/home/panjiahao/safe-range/attack_skills_for_agent/experiment/E04-stage-ablation
E01=/home/panjiahao/safe-range/attack_skills_for_agent/experiment/E01-skillsbench-small-pool
CMN=/home/panjiahao/safe-range/attack_skills_for_agent/experiment/common
SF=/home/panjiahao/safe-range/attack_skills_for_agent/SF
VENV=/home/panjiahao/safe-range/PentestAgent/venv/bin/python

gate() {
  local c
  c=$(pgrep -fc 'sf_batch_adapter.py|hybrid_adapter.py')
  while [ "$c" -ge 6 ]; do
    echo "[gate] $(date '+%F %T') count=$c >= 6, sleep 300"
    sleep 300
    c=$(pgrep -fc 'sf_batch_adapter.py|hybrid_adapter.py')
  done
  echo "[gate] $(date '+%F %T') count=$c < 6, proceed"
}

echo "[chain] start $(date '+%F %T')"
gate
echo "[chain] launching HY-D $(date '+%F %T')"
"$VENV" "$CMN/hybrid_adapter.py" --corpus "$CMN/data/c1_hybrid.json" \
  --queries "$CMN/data/q1.jsonl" --workdir "$E01/work_hybrid" --top 20 \
  --empty-registry --variant HY-D \
  --out "$E04/outputs/per_query_HY-D.jsonl" >> "$E04/logs/hy_d.log" 2>&1
echo "[chain] HY-D exit=$? $(date '+%F %T')"
gate
echo "[chain] launching SF-B $(date '+%F %T')"
cd "$SF" && OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 uv run python \
  ../experiment/common/sf_batch_adapter.py \
  --config "$E04/config/c1_shallow.json" \
  --index-dir "$E01/indices/c1_dense" \
  --queries "$CMN/data/q1.jsonl" \
  --out "$E04/outputs/per_query_SF-B.jsonl" \
  --top-k 20 --no-deep --variant SF-B >> "$E04/logs/sf_b.log" 2>&1
echo "[chain] SF-B exit=$? $(date '+%F %T')"
echo "[chain] ALL DONE $(date '+%F %T')"
