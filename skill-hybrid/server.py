#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""server.py — 把 skill-hybrid 的 HybridRouter 封装成常驻 HTTP 服务。

为什么: CLI(route.py) 是一次性进程, 每次调用要重付 ~6s 模型冷启动; 常驻服务只在启动期
付一次, 之后 L1 命中查询 ~110ms、自适应 CE 平均 ~7.4s 纯推理。容器里的 Agent 也不必挂
venv, 只要能发 HTTP(走 docker 网桥网关)就能用。

实现模式与 scripts/router_server.py 一致(同 stdlib http.server / 无端鉴权 / path 前缀改写),
但检索逻辑只依赖本文件夹的 route.py, 与 scripts/ 下 rag 服务互不影响。

端点(全部无鉴权):
    GET  /health            就绪探针
    GET  /search?query=...  参数走查询串
    POST /search            参数走 JSON 体
    GET  /                  用法说明

参数: query(必填) top_k pool ce_depth(auto|0-200) tau(0-1) rerank(0/1) desc_chars

**无鉴权是刻意的取舍**: 默认绑 0.0.0.0, 同网段任何人都能无凭据查询到 1607 个 skill 的
名称/描述(等于公示本机攻击工具清单)。只在可信隔离网段这么用; 收窄暴露面用 --host
127.0.0.1 或 docker 网桥地址, 而不是加 token。

用法(建议经 server.sh 托管):
    python skill-hybrid/server.py --port 8788
    curl -s -G --data-urlencode 'query=Redis 未授权访问想拿 shell' \\
         http://127.0.0.1:8788/search

退出码: 0=正常关闭, 2=参数/环境错误(端口被占、索引缺失)。
"""
import argparse
import json
import os
import signal
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import route as hy  # noqa: E402  (本文件夹自包含实现, 不依赖 scripts/)

DEFAULT_HOST = '0.0.0.0'
DEFAULT_PORT = 8788            # 8787 已被 rag 的 router_server 占用
DEFAULT_LIB_PREFIX = '/opt/attack-skill-library'
MAX_BODY = 64 * 1024
MAX_QUERY_LEN = 2000
LIMITS = {'top_k': (1, 50, 5), 'pool': (5, 200, hy.POOL), 'desc_chars': (0, 2000, 60)}

REGISTERED_HINT = ' / '.join(sorted(hy.REGISTERED))


def log(msg):
    sys.stderr.write('[skill-hybrid-server] %s\n' % msg)
    sys.stderr.flush()


def _iface_addrs():
    """枚举各网卡 IPv4(走 ioctl; gethostbyname 会被 /etc/hosts 的 127.0.1.1 误导)。"""
    try:
        import fcntl                      # Unix only; Windows 无此模块
        import struct
    except ImportError:
        return []                         # Windows 下退化为仅 127.0.0.1
    out = []
    try:
        lines = open('/proc/net/dev', encoding='utf-8').readlines()[2:]
    except OSError:
        return out
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for line in lines:
            name = line.split(':')[0].strip()
            if not name:
                continue
            try:
                res = fcntl.ioctl(s.fileno(), 0x8915, struct.pack('256s', name[:15].encode()))
            except OSError:
                continue
            out.append(socket.inet_ntoa(res[20:24]))
    finally:
        s.close()
    return out


def listen_addresses(host, port):
    if host not in ('0.0.0.0', '::', ''):
        return ['%s:%d' % (host, port)]
    ips = ['127.0.0.1'] + [a for a in _iface_addrs() if a != '127.0.0.1']
    seen, uniq = set(), []
    for ip in ips:
        if ip not in seen:
            seen.add(ip)
            uniq.append('%s:%d' % (ip, port))
    return uniq


class BadRequest(Exception):
    """参数不合法 -> 422, 不让 Router 抛栈变成 500。"""


def _int(name, raw):
    lo, hi, dflt = LIMITS[name]
    if raw is None or raw == '' or raw == []:
        return dflt
    if isinstance(raw, bool):
        raise BadRequest('%s 不能是布尔值' % name)
    try:
        v = int(raw)
    except (TypeError, ValueError):
        raise BadRequest('%s 必须是整数, 收到 %r' % (name, raw))
    if not lo <= v <= hi:
        raise BadRequest('%s 超出范围 [%d, %d], 收到 %d' % (name, lo, hi, v))
    return v


def _bool(name, raw, default):
    if raw is None or raw == '' or raw == []:
        return default
    if isinstance(raw, bool):
        return raw
    s = str(raw).strip().lower()
    if s in ('1', 'true', 'yes', 'y', 'on'):
        return True
    if s in ('0', 'false', 'no', 'n', 'off'):
        return False
    raise BadRequest('%s 必须是布尔值, 收到 %r' % (name, raw))


def _ce_depth(raw):
    if raw is None or raw == '' or raw == []:
        return 'auto'
    if str(raw).strip().lower() == 'auto':
        return 'auto'
    if isinstance(raw, bool):
        raise BadRequest('ce_depth 不能是布尔值')
    try:
        v = int(raw)
    except (TypeError, ValueError):
        raise BadRequest('ce_depth 必须是 auto 或整数, 收到 %r' % (raw,))
    if not 0 <= v <= 200:
        raise BadRequest('ce_depth 超出范围 [0, 200], 收到 %d' % v)
    return v


def _tau(raw):
    if raw is None or raw == '' or raw == []:
        return hy.TAU
    try:
        v = float(raw)
    except (TypeError, ValueError):
        raise BadRequest('tau 必须是浮点数, 收到 %r' % (raw,))
    if not 0.0 <= v <= 1.0:
        raise BadRequest('tau 超出范围 [0, 1], 收到 %s' % v)
    return v


def parse_params(raw):
    """GET 查询串(值为 list[str])或 POST JSON 体 -> route() 的 kwargs。"""
    def one(k):
        v = raw.get(k)
        if isinstance(v, list):
            return v[0] if v else None
        return v

    query = one('query')
    if isinstance(query, bytes):
        query = query.decode('utf-8', 'replace')
    query = (query or '').strip() if isinstance(query, str) else ''
    if not query:
        raise BadRequest('缺少非空的 query 参数')
    if len(query) > MAX_QUERY_LEN:
        raise BadRequest('query 过长(%d > %d), 请压缩成一句话任务描述' % (len(query), MAX_QUERY_LEN))
    return {'query': query,
            'top': _int('top_k', one('top_k')),
            'pool': _int('pool', one('pool')),
            'ce_depth': _ce_depth(one('ce_depth')),
            'tau': _tau(one('tau')),
            'rerank': _bool('rerank', one('rerank'), True),
            'desc_chars': _int('desc_chars', one('desc_chars'))}


def rewrite_paths(result, lib_prefix):
    """candidates[].path 改写成消费方(容器/靶机)扁平库路径 <prefix>/<slug>/SKILL.md。

    宿主语料是 <category>/<slug>/SKILL.md, deploy.py 部署出来的消费方库是扁平的; 消费方
    与宿主不同 FS, 故刻意不做存在性校验(校验会把正确路径"修正"成消费方 Read 不到的宿主
    路径, 逼 Agent 去误调 Skill 工具)。lib_prefix 为空串则保留宿主真实路径(同机调用时用)。
    理由与 scripts/router_server.py::rewrite_paths 相同。
    """
    prefix = (lib_prefix or '').rstrip('/')
    for c in result.get('candidates', []):
        if prefix:
            c['path'] = '%s/%s/SKILL.md' % (prefix, c['slug'])
        c['load'] = ('Read the "path" field above. This is NOT a registered Claude skill - '
                     'the Skill tool only knows %s' % REGISTERED_HINT)
    result.setdefault('meta', {})['consume'] = (
        'Load each candidate with the Read tool on its absolute "path" field. Only %s are '
        'registered skills; every other library skill is a plain file, so Skill(<slug>) '
        'returns "Unknown skill".' % REGISTERED_HINT)
    return result


class Handler(BaseHTTPRequestHandler):
    # 默认 HTTP/1.0: 每请求关连接, 免 keep-alive 记账, 环回上握手开销可忽略
    server_version = 'skill-hybrid'
    sys_version = ''
    router = None
    lib_prefix = DEFAULT_LIB_PREFIX
    t_boot = 0.0

    def log_message(self, fmt, *args):
        pass

    def _access(self, code, t0, note=''):
        log('%s %s %s -> %d %.1fms %s' % (self.client_address[0], self.command,
                                          urlparse(self.path).path, code,
                                          1000 * (time.time() - t0), note))

    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False, indent=1)
        data = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _err(self, code, msg, t0, hint=None):
        body = {'error': {'code': code, 'message': msg}}
        if hint:
            body['error']['hint'] = hint
        try:
            self._send(code, body)
        except (BrokenPipeError, ConnectionResetError):
            pass
        self._access(code, t0, msg)

    def _read_body(self):
        n = self.headers.get('Content-Length')
        if n is None:
            return b''
        try:
            n = int(n)
        except ValueError:
            raise BadRequest('Content-Length 不是整数')
        if n < 0 or n > MAX_BODY:
            raise BadRequest('请求体超出上限 %d 字节' % MAX_BODY)
        return self.rfile.read(n) if n else b''

    def do_GET(self):
        t0 = time.time()
        path = urlparse(self.path).path.rstrip('/') or '/'
        if path in ('/', '/health'):
            self._health(t0, usage=(path == '/'))
        elif path == '/search':
            self._search(parse_qs(urlparse(self.path).query), t0)
        else:
            self._err(404, '未知路径 %s' % path, t0, '可用: /health /search')

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        t0 = time.time()
        if urlparse(self.path).path.rstrip('/') != '/search':
            return self._err(404, 'POST 只支持 /search', t0)
        try:
            body = self._read_body()
        except BadRequest as e:
            return self._err(413, str(e), t0)
        if not body.strip():
            return self._err(400, '请求体为空', t0, '示例: {"query": "...", "top_k": 5}')
        try:
            raw = json.loads(body.decode('utf-8', 'replace'))
        except (ValueError, UnicodeDecodeError) as e:
            return self._err(400, '请求体不是合法 JSON: %s' % e, t0)
        if not isinstance(raw, dict):
            return self._err(400, '请求体必须是 JSON 对象', t0)
        self._search(raw, t0)

    def _health(self, t0, usage=False):
        r = self.router
        body = {'status': 'ok', 'backend': 'hybrid', 'n_skills': len(r.slugs),
                'emb_model': hy.EMB_MODEL, 'rerank_model': hy.RERANK_MODEL,
                'ready_ms': round(r.ready_ms, 1),
                'uptime_s': round(time.time() - self.t_boot, 1),
                'reranker_loaded': r._reranker is not None,
                'tau': hy.TAU, 'lib_prefix': self.lib_prefix or '(宿主真实路径)',
                'pid': os.getpid()}
        if usage:
            port = self.server.server_address[1]
            body['usage'] = {
                'GET /search': 'query(必填) top_k pool ce_depth tau rerank desc_chars',
                'POST /search': '同上, 走 JSON 体',
                'ce_depth': '默认 auto: L1 实体命中直通(0) / 词面强信号浅排(10) / 弱信号深排(40)',
                'rerank': '默认开; 传 rerank=0 退回 L1+L2, 约 0.11s/查询',
                'auth': '无 —— 能连到端口就能查询; 收窄暴露面用 --host 指定绑定地址',
                'example': 'curl -s -G --data-urlencode "query=Redis 未授权访问想拿 shell" '
                           'http://127.0.0.1:%d/search' % port,
            }
        self._send(200, body)
        self._access(200, t0)

    def _search(self, raw, t0):
        try:
            p = parse_params(raw)
        except BadRequest as e:
            return self._err(422, str(e), t0)
        query = p.pop('query')
        try:
            result = self.router.route(query, **p)
        except Exception as e:
            return self._err(500, '检索失败: %s: %s' % (type(e).__name__, e), t0)
        rewrite_paths(result, self.lib_prefix)
        self._send(200, result)
        self._access(200, t0, 'depth=%s abstain=%s q=%r'
                     % (result['meta']['ce_depth_reason'], result['abstain'], query[:60]))

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True


def main():
    ap = argparse.ArgumentParser(description='skill-hybrid 三路融合路由的常驻 HTTP 服务(无鉴权)。')
    ap.add_argument('--host', default=DEFAULT_HOST,
                    help='监听地址(默认 %s = 所有网卡)。无鉴权, 收窄用 127.0.0.1 或网桥地址'
                         % DEFAULT_HOST)
    ap.add_argument('--port', type=int, default=DEFAULT_PORT,
                    help='监听端口(默认 %d, 8787 是 rag 服务)' % DEFAULT_PORT)
    ap.add_argument('--lib-prefix', default=DEFAULT_LIB_PREFIX,
                    help='返回体 path 前缀(默认 %s; 传空串返回宿主真实路径)' % DEFAULT_LIB_PREFIX)
    ap.add_argument('--rebuild-index', action='store_true', help='强制重新编码全库 embedding')
    ap.add_argument('--lazy-reranker', action='store_true',
                    help='启动期不预热 L3 cross-encoder(默认预热, 否则首个查询多等数秒)')
    args = ap.parse_args()

    # 先绑端口再加载模型: 端口被占这类错误不值得先等 6s 冷启动才发现
    try:
        httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as e:
        log('无法监听 %s:%d — %s' % (args.host, args.port, e))
        log('→ 先看是否已在跑: bash skill-hybrid/server.sh status')
        return 2

    try:
        router = hy.HybridRouter(rebuild_index=args.rebuild_index)
    except Exception as e:
        log('HybridRouter 初始化失败: %s: %s' % (type(e).__name__, e))
        httpd.server_close()
        return 2
    if not args.lazy_reranker:
        log('预热 L3 cross-encoder(%s) ...' % hy.RERANK_MODEL)
        t_pw = time.time()
        router.reranker
        log('预热完成, 耗时 %dms' % round((time.time() - t_pw) * 1000))

    Handler.router = router
    Handler.lib_prefix = args.lib_prefix
    Handler.t_boot = time.time()

    addrs = listen_addresses(args.host, args.port)
    if len(addrs) <= 4:
        log('监听 %s' % ' '.join(addrs))
    else:
        log('监听 %s ... (共 %d 个 IPv4 地址)' % (' '.join(addrs[:4]), len(addrs)))
    if args.host in ('0.0.0.0', '::', ''):
        log('警告: 已绑定所有网卡且无鉴权 —— 上面任一地址可达者都能无凭据查询本服务,')
        log('      拿到 %d 个 skill 的名称与描述(等于公示本机的攻击工具清单)。'
            % len(router.slugs))
        log('      只在可信隔离网段这么用。收窄: --host 127.0.0.1 或 --host <docker 网桥地址>。')
    log('语料 %d 条, 冷启动 %.0fms, tau=%.2f, 自适应深度 0/10/40'
        % (len(router.slugs), router.ready_ms, hy.TAU))
    log('健康检查: curl -s http://127.0.0.1:%d/health' % args.port)

    def _bye(signum, _frame):
        log('收到信号 %d, 关闭中 ...' % signum)
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _bye)
    signal.signal(signal.SIGINT, _bye)
    try:
        httpd.serve_forever(poll_interval=0.2)
    finally:
        httpd.server_close()
        log('已退出 (存活 %.1fs)' % (time.time() - Handler.t_boot))
    return 0


if __name__ == '__main__':
    sys.exit(main())
