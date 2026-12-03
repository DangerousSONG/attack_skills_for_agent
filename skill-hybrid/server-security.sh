#!/usr/bin/env bash
# server-security.sh — 仅以安全技能语料(~1607 条)启动 skill-hybrid 服务。
#
# 背景: 仓库根目录混入了 SF/(SkillFlow 爬取的 ~36k 社区技能)、bench/(skillsbench/
# SRA-Bench/terminal-bench 评测集)、SR/(SkillRouter) 三个非安全技能目录, load_corpus
# 会把它们一并检索, 语料从 1607 膨胀到 ~36k, 稀释安全技能命中。本脚本通过
# SKILL_EXCLUDE_DIRS 排除这三个目录, 恢复评测时使用的 1607 条安全语料。
#
# 与 server-all.sh 的区别只在语料范围; 两脚本用不同 SKILL_INDEX_TAG 缓存索引
# (security 用 _retrieval_index_security.pkl / _index_security/), 切换语料不触发全量重建。
#
# 用法与 server.sh 完全相同(start/stop/status/logs/curl), 端口默认 8788:
#   bash skill-hybrid/server-security.sh start
#   bash skill-hybrid/server-security.sh curl "Redis 未授权访问想拿 shell"
#
# 首次 start 前若无索引, 先建: bash skill-hybrid/server-security.sh build
set -euo pipefail

HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"

# 显式设过 SKILL_EXCLUDE_DIRS 则尊重调用方; 默认排除混入目录
export SKILL_EXCLUDE_DIRS="${SKILL_EXCLUDE_DIRS:-SF,bench,SR}"
export SKILL_INDEX_TAG="${SKILL_INDEX_TAG:-security}"
export HYBRID_PORT="${HYBRID_PORT:-8788}"

# build 子命令: 预建索引(等价于 route.py --build, 带上本脚本的语料环境)
if [ "${1:-}" = "build" ]; then
  PY="${SKILL_PYTHON:-$(head -n1 "$HERE/../.python-path" 2>/dev/null || command -v python3)}"
  exec "$PY" "$HERE/route.py" --build
fi

exec bash "$HERE/server.sh" "$@"
