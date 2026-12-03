#!/usr/bin/env bash
# server-all.sh — 以全量语料启动 skill-hybrid 服务(安全库 ~1607 条 + SF 爬取库/bench
# 评测集等全部混入目录, 共 ~36k 条)。用于对照实验或需要社区技能覆盖的场景。
#
# 与 server-security.sh 的区别只在语料范围; 本脚本不设 SKILL_EXCLUDE_DIRS, 索引沿用
# 无 tag 的默认缓存(_retrieval_index.pkl / _index/), 即 36k 全量索引。
#
# 用法与 server.sh 完全相同(start/stop/status/logs/curl), 端口默认 8789
# (8788 留给 security 模式, 两模式可同时运行做 A/B 对照):
#   bash skill-hybrid/server-all.sh start
#   bash skill-hybrid/server-all.sh curl "Redis 未授权访问想拿 shell"
#
# 首次 start 前若无索引, 先建: bash skill-hybrid/server-all.sh build
set -euo pipefail

HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"

export HYBRID_PORT="${HYBRID_PORT:-8789}"

# build 子命令: 预建索引(等价于 route.py --build)
if [ "${1:-}" = "build" ]; then
  PY="${SKILL_PYTHON:-$(head -n1 "$HERE/../.python-path" 2>/dev/null || command -v python3)}"
  exec "$PY" "$HERE/route.py" --build
fi

exec bash "$HERE/server.sh" "$@"
