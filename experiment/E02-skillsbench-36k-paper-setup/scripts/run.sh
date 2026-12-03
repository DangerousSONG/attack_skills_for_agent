#!/usr/bin/env bash
# run.sh <SF-dense|SF-rerank|HY-full|HY-norce> [queries.jsonl] [out.jsonl] [log]
# E02 36K 大池正式运行包装：默认全量 q1(87 查询)，输出/日志默认 E02 outputs/logs。
# 线程限制缓解多实验并行的过订阅。
set -u
ROOT=/home/panjiahao/safe-range/attack_skills_for_agent
E02=$ROOT/experiment/E02-skillsbench-36k-paper-setup
V="$1"
Q="${2:-$ROOT/experiment/common/data/q1.jsonl}"
OUT="${3:-$E02/outputs/per_query_$V.jsonl}"
LOG="${4:-$E02/logs/$V.log}"
# cd 之前把相对路径转成绝对路径（相对当前调用目录）
for p in Q OUT LOG; do
  eval "v=\$$p"
  case "$v" in /*) ;; *) eval "$p=\"$PWD/\$v\"" ;; esac
done
export OMP_NUM_THREADS=4 MKL_NUM_THREADS=4
case "$V" in
  SF-dense)
    cd "$ROOT/SF" && exec uv run python "$ROOT/experiment/common/sf_batch_adapter.py" \
      --config "$E02/config/c2_dense.json" \
      --index-dir "$ROOT/SF/outputs/indices" \
      --queries "$Q" --out "$OUT" --top-k 100 --no-rerank \
      --inject "$ROOT/experiment/common/data/c1_hybrid.json" --variant SF-dense \
      >>"$LOG" 2>&1 ;;
  SF-rerank)
    cd "$ROOT/SF" && exec uv run python "$ROOT/experiment/common/sf_batch_adapter.py" \
      --config "$E02/config/c2_rerank.json" \
      --index-dir "$ROOT/SF/outputs/indices" \
      --queries "$Q" --out "$OUT" --top-k 100 \
      --inject "$ROOT/experiment/common/data/c1_hybrid.json" --variant SF-rerank \
      >>"$LOG" 2>&1 ;;
  HY-full)
    cd "$ROOT" && exec /home/panjiahao/safe-range/PentestAgent/venv/bin/python \
      "$ROOT/experiment/common/hybrid_adapter.py" \
      --corpus "$ROOT/experiment/common/data/c2_hybrid.json" \
      --queries "$Q" --workdir "$E02/work_hybrid_c2" \
      --top 100 --pool 100 --variant HY-full --out "$OUT" >>"$LOG" 2>&1 ;;
  HY-norce)
    cd "$ROOT" && exec /home/panjiahao/safe-range/PentestAgent/venv/bin/python \
      "$ROOT/experiment/common/hybrid_adapter.py" \
      --corpus "$ROOT/experiment/common/data/c2_hybrid.json" \
      --queries "$Q" --workdir "$E02/work_hybrid_c2" \
      --top 100 --pool 100 --no-rerank --variant HY-norce --out "$OUT" >>"$LOG" 2>&1 ;;
  *) echo "unknown variant $V" >&2; exit 2 ;;
esac
