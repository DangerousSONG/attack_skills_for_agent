#!/usr/bin/env bash
# server.sh — skill-hybrid HTTP 服务的进程托管(start/stop/status/logs/curl)。
#
# 为什么是手动脚本而不是 systemd: 本库跑在渗透测试机上, 未必有 root / systemd 用户实例,
# 且服务只在需要路由时开着更省心。nohup + pidfile 是最小可用集, 依赖只有 bash 和 curl。
#
# 用法:
#   bash skill-hybrid/server.sh start          # 后台起服务(默认 0.0.0.0:8788), 等到 /health 通才返回
#   bash skill-hybrid/server.sh status         # 进程 + /health 实况
#   bash skill-hybrid/server.sh logs 100       # 看最近 N 行日志(默认 50)
#   bash skill-hybrid/server.sh stop           # SIGTERM, 10s 不退再 SIGKILL
#   bash skill-hybrid/server.sh restart
#   bash skill-hybrid/server.sh curl "Redis 未授权访问想拿 shell" [top_k=5] [rerank=0] [ce_depth=10] ...
#
# 环境变量:
#   HYBRID_PORT        监听端口(默认 8788; 8787 是 rag 的 router_server)
#   HYBRID_HOST        监听地址(默认 0.0.0.0 = 所有网卡)。服务**无鉴权**, 绑 0.0.0.0 意味着同网段
#                      任何人都能无凭据查询全库 skill 名称/描述; 收窄用 127.0.0.1(仅本机,
#                      容器需 --network host)或 docker 网桥地址(仅容器, LAN 连不上)
#   HYBRID_LIB_PREFIX  返回体 candidates[].path 的前缀(默认 /opt/attack-skill-library, 即 deploy.py
#                      部署到容器里的扁平文件库)。设成空串(HYBRID_LIB_PREFIX= 而非 unset)则不改写,
#                      返回宿主真实路径(服务与消费方同机时用)
#   SKILL_PYTHON       指定解释器(默认读 <repo>/.python-path, 再退化到 python3)
#
# 退出码: 0=成功 / 2=用法错误 / 3=环境未就绪 / 4=启动失败 / 5=停止失败
set -euo pipefail

SELF="$(readlink -f "${BASH_SOURCE[0]}")"
HERE="$(dirname "$SELF")"
ROOT="$(cd "$HERE/.." && pwd)"
SERVER="$HERE/server.py"
RUN_DIR="$HERE/.run"
PORT="${HYBRID_PORT:-8788}"
# pidfile/日志按端口区分: security(8788) 与 all(8789) 两模式可同时运行
PIDFILE="$RUN_DIR/hybrid-$PORT.pid"
LOGFILE="$RUN_DIR/hybrid-$PORT.log"
HOST="${HYBRID_HOST:-0.0.0.0}"
# 用 ${VAR-default} 而非 ${VAR:-default}: 显式设成空串是"关闭改写"的有效取值, 不能被当成未设
LIB_PREFIX="${HYBRID_LIB_PREFIX-/opt/attack-skill-library}"
HEALTH="http://127.0.0.1:$PORT/health"

die()  { printf '[skill-hybrid] %s\n' "$*" >&2; exit "${2:-2}"; }
info() { printf '[skill-hybrid] %s\n' "$*"; }

# pidfile 里的 pid 必须确实是本服务 —— pid 会被系统回收复用, 光看进程活着不够
alive_pid() {
  local p
  [ -f "$PIDFILE" ] || return 1
  p="$(head -n1 "$PIDFILE" 2>/dev/null || true)"
  [ -n "$p" ] || return 1
  [ -d "/proc/$p" ] || return 1
  tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null | grep -q 'skill-hybrid/server\.py' || return 1
  printf '%s' "$p"
}

need_curl() { command -v curl >/dev/null 2>&1 || die "缺 curl, 无法探活/调用服务" 3; }

# 必须确认响应真的来自本服务: 端口被别的进程占着时也会返回 200, 光看退出码会误判
health() { curl -fsS --max-time 3 "$HEALTH" 2>/dev/null | grep -q '"backend": "hybrid"'; }

resolve_py() {
  if [ -n "${SKILL_PYTHON:-}" ]; then printf '%s' "$SKILL_PYTHON"; return 0; fi
  if [ -f "$ROOT/.python-path" ]; then
    local p; p="$(head -n1 "$ROOT/.python-path")"
    [ -x "$p" ] && { printf '%s' "$p"; return 0; }
  fi
  command -v python3 >/dev/null 2>&1 || die "找不到可用解释器: 设 SKILL_PYTHON 或写 $ROOT/.python-path" 3
  printf '%s' "$(command -v python3)"
}

cmd_start() {
  need_curl
  local p
  if p="$(alive_pid)"; then
    info "已在运行 (pid=$p, port=$PORT)"
    health && info "$(curl -fsS --max-time 3 "$HEALTH")"
    return 0
  fi
  rm -f "$PIDFILE"
  [ -f "$SERVER" ] || die "找不到 $SERVER" 3
  # 与 route.py 的 SKILL_INDEX_TAG 约定一致: tagged 语料模式用独立索引文件
  local idx="$HERE/_retrieval_index${SKILL_INDEX_TAG:+_$SKILL_INDEX_TAG}.pkl"
  [ -f "$idx" ] || die "缺关键词索引 $idx → 先跑: SKILL_INDEX_TAG=${SKILL_INDEX_TAG:-} $(resolve_py) $HERE/route.py --build" 3
  [ -d "$ROOT/demo/models/BAAI/bge-m3" ] || die "缺 L1 模型权重 → 先跑: bash $ROOT/demo/fetch_models.sh" 3

  local py; py="$(resolve_py)"
  mkdir -p "$RUN_DIR"
  info "启动中: $py $SERVER --host $HOST --port $PORT --lib-prefix '$LIB_PREFIX'"
  case "$HOST" in
    0.0.0.0|::|"")
      info "警告: 绑所有网卡且服务无鉴权 —— 同网段任何人都能无凭据查到全库 skill 清单。"
      info "      要收窄: HYBRID_HOST=127.0.0.1(仅本机) 或 HYBRID_HOST=<docker 网桥地址>(仅容器)"
      ;;
  esac
  [ -n "$LIB_PREFIX" ] || info "注意: HYBRID_LIB_PREFIX 为空 → 不改写 path, 返回宿主机真实路径"
  info "日志: $LOGFILE"
  # setsid + nohup + 重定向: 另起会话脱离进程组(防止调用方 shell 退出时按组清理),
  # nohup 防 SIGHUP; 日志追加而非覆盖, 便于回看上一次崩溃原因
  setsid nohup "$py" "$SERVER" --host "$HOST" --port "$PORT" --lib-prefix "$LIB_PREFIX" </dev/null >>"$LOGFILE" 2>&1 &
  local pid=$!
  printf '%s\n' "$pid" > "$PIDFILE"

  # 轮询就绪: 索引命中缓存 + CE 预热约 10s; 若 _index/ 缺失需现场编码全库(CPU 约 2 分钟), 上限给足
  local i=0
  while [ "$i" -lt 240 ]; do
    if ! kill -0 "$pid" 2>/dev/null; then
      rm -f "$PIDFILE"
      printf '[skill-hybrid] 进程已退出, 最近日志:\n' >&2
      tail -n 25 "$LOGFILE" >&2 || true
      exit 4
    fi
    if health; then
      info "就绪 (pid=$pid, 用时 ${i}s)"
      local h
      h="$(curl -fsS --max-time 3 "$HEALTH")" && printf '%s\n' "$h" | sed 's/^/[skill-hybrid]   /'
      info "调用: bash $SELF curl \"一句话任务描述\""
      return 0
    fi
    if [ $((i % 15)) -eq 14 ]; then info "仍在加载模型/语料 ... ${i}s"; fi
    i=$((i + 1)); sleep 1
  done
  printf '[skill-hybrid] 240s 内未就绪, 最近日志:\n' >&2
  tail -n 25 "$LOGFILE" >&2 || true
  info "服务可能仍在编码全库, 可用 status 复查; 需要放弃就 stop"
  exit 4
}

cmd_stop() {
  local p
  if ! p="$(alive_pid)"; then
    info "未在运行"; rm -f "$PIDFILE"; return 0
  fi
  info "停止 pid=$p (SIGTERM)"
  kill "$p" 2>/dev/null || true
  local i=0
  while [ "$i" -lt 10 ]; do
    kill -0 "$p" 2>/dev/null || { rm -f "$PIDFILE"; info "已停止"; return 0; }
    i=$((i + 1)); sleep 1
  done
  info "10s 未退出, SIGKILL"
  kill -9 "$p" 2>/dev/null || true
  sleep 1
  kill -0 "$p" 2>/dev/null && die "无法停止 pid=$p" 5
  rm -f "$PIDFILE"; info "已强制停止"
}

cmd_status() {
  local p h
  if p="$(alive_pid)"; then
    info "运行中 pid=$p port=$PORT host=$HOST"
    if h="$(curl -fsS --max-time 3 "$HEALTH" 2>/dev/null)"; then
      printf '%s\n' "$h" | sed 's/^/[skill-hybrid]   /'
    else
      info "警告: 进程在但 /health 无响应(仍在加载? 看 logs)"
    fi
    return 0
  fi
  info "未运行 (port=$PORT)"
  [ -f "$PIDFILE" ] && info "存在残留 pidfile: $(head -n1 "$PIDFILE")" || true
  return 1
}

cmd_logs() { tail -n "${1:-50}" "$LOGFILE" 2>/dev/null || die "还没有日志: $LOGFILE" 2; }

# curl "<query>" [k=v ...] —— 人工/脚本调用的便捷入口; Agent 侧 SKILL.md 用的是裸 curl
cmd_curl() {
  need_curl
  local q="${1:-}"; [ -n "$q" ] || die '用法: server.sh curl "一句话任务描述" [top_k=5] [rerank=0] [ce_depth=10]' 2
  shift || true
  local args=(-sS -G "http://127.0.0.1:$PORT/search" --data-urlencode "query=$q")
  local kv
  for kv in "$@"; do
    case "$kv" in *=*) args+=(--data-urlencode "$kv") ;; *) die "额外参数必须是 k=v 形式, 收到: $kv" 2 ;; esac
  done
  curl "${args[@]}"
}

usage() { sed -n '2,30p' "$SELF"; }

case "${1:-}" in
  start)   cmd_start ;;
  stop)    cmd_stop ;;
  restart) cmd_stop; cmd_start ;;
  status)  cmd_status ;;
  logs)    shift; cmd_logs "${1:-50}" ;;
  curl)    shift; cmd_curl "$@" ;;
  ''|-h|--help|help) usage ;;
  *)       printf '[skill-hybrid] 未知子命令: %s\n\n' "$1" >&2; usage >&2; exit 2 ;;
esac
