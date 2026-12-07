#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""adapter.py — 把 AgentSkillOS 的能力树检索封装成常驻 HTTP 服务（baseline A 组）。

复现对象: AgentSkillOS（能力树组织 + LLM 树检索）
上游仓库: https://github.com/ynulihao/AgentSkillOS
上游 commit: c3cfae10ea34a13973c461273ad9c5cc4aa907fe
本地副本: D:\\研究\\攻防演练实验\\AgentSkillOS（独立 venv, 未动用户 main 仓库外任何代码;
         副本内仅两处 LOCAL EXTENSION: constants.py 注册 attack_1000 组,
         manager/tree/builder.py 调试落盘补丁）

语料: 996 个攻击 skill, 以 junction 只读引用 D:\\研究\\网安工具\\1000攻击skills;
      能力树 data\\capability_trees\\tree_attack_1000.yaml
      (gpt-5.4-azure 建树, 299 节点/深度 4/996 全覆盖, 详见副本 REPRODUCE-LOCAL.md)

返回契约与 skill-hybrid/server.py 的 /search 对齐(消费方无感切换 baseline):
    {backend, query, abstain, hit_layer, l1_entities, candidates[{slug, name,
     description, path, score, routes}], meta}
差异: score 为名次分 1/(rank+1)(树检索不产出可比分数, 如实标注 routes=['tree']);
      abstain 恒 False(上游检索器无弃权机制)。

端点(全部无鉴权, 与兄弟服务一致的安全取舍):
    GET  /health                 就绪探针
    GET  /tree_search?query=...  参数走查询串
    POST /tree_search            参数走 JSON 体
    GET  /                       用法说明

参数: query(必填) top_k(1-50, 默认5)

运行依赖: litellm / yaml / rich / python-dotenv。当前解释器缺依赖时自动 re-exec
到 AgentSkillOS 副本的 venv python(可用 AGENTSKILLOS_VENV 覆盖)。

环境变量:
    AGENTSKILLOS_ROOT   AgentSkillOS 副本根(默认 D:\\研究\\攻防演练实验\\AgentSkillOS)
    AGENTSKILLOS_TREE   能力树 yaml 相对/绝对路径(默认 data/capability_trees/tree_attack_1000.yaml)
    AGENTSKILLOS_VENV   副本 venv python 路径(默认 <root>/.venv/Scripts/python.exe)
    LLM_MODEL / LLM_BASE_URL / LLM_API_KEY  缺省时从副本 .env 读取(攻击语料必须
                        用不被网关内容过滤的模型, 实测 gpt-5.4-azure 可用, Claude 全系列被拦)

用法:
    python baselines/agent_skill_os/adapter.py --port 8791
    curl -s -G --data-urlencode 'query=从内存抓取Windows登录凭据' \\
         http://127.0.0.1:8791/tree_search

退出码: 0=正常关闭, 2=参数/环境错误(端口被占、副本缺失)。
"""
import argparse
import json
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DEFAULT_PORT = 8791            # 8787=rag, 8788=skill-hybrid(security语料), 8789=skill-hybrid(all语料)
DEFAULT_HOST = '0.0.0.0'
UPSTREAM_COMMIT = 'c3cfae10ea34a13973c461273ad9c5cc4aa907fe'
DEFAULT_ASO_ROOT = os.environ.get('AGENTSKILLOS_ROOT', r'D:\研究\攻防演练实验\AgentSkillOS')
DEFAULT_TREE = os.environ.get('AGENTSKILLOS_TREE', 'data/capability_trees/tree_attack_1000.yaml')
MAX_BODY = 64 * 1024
MAX_QUERY_LEN = 2000
LIMITS_TOP_K = (1, 50, 5)


def _reexec_into_aso_venv():
    """缺依赖时切到 AgentSkillOS 副本的 venv python 重启自身。"""
    venv_py = os.environ.get(
        'AGENTSKILLOS_VENV',
        str(Path(DEFAULT_ASO_ROOT) / '.venv' / 'Scripts' / 'python.exe'))
    if not Path(venv_py).exists():
        sys.stderr.write('[agent_skill_os] 缺依赖且找不到副本 venv: %s\n' % venv_py)
        sys.stderr.write('[agent_skill_os] 先装依赖或设 AGENTSKILLOS_VENV\n')
        sys.exit(2)
    if Path(sys.executable).resolve() == Path(venv_py).resolve():
        return  # 已在 venv 里还缺依赖, 真缺, 让 ImportError 自然抛出
    sys.stderr.write('[agent_skill_os] 当前解释器缺依赖, 切换到 %s\n' % venv_py)
    os.execv(venv_py, [venv_py, os.path.abspath(__file__)] + sys.argv[1:])


try:
    import litellm  # noqa: F401
    import yaml  # noqa: F401
    import rich  # noqa: F401
    import dotenv  # noqa: F401
except ImportError:
    _reexec_into_aso_venv()

import litellm  # noqa: E402
# gpt-5.4-azure 等 reasoning 模型不接受上游默认 temperature=0.3, 丢弃不兼容参数
litellm.drop_params = True

from dotenv import load_dotenv  # noqa: E402
load_dotenv(Path(DEFAULT_ASO_ROOT) / '.env')

ASO_SRC = str(Path(DEFAULT_ASO_ROOT) / 'src')
if ASO_SRC not in sys.path:
    sys.path.insert(0, ASO_SRC)

from manager.tree.searcher import Searcher  # noqa: E402


def log(msg):
    sys.stderr.write('[agent_skill_os] %s\n' % msg)
    sys.stderr.flush()


class BadRequest(Exception):
    """参数不合法 -> 422。"""


def _top_k(raw):
    lo, hi, dflt = LIMITS_TOP_K
    if raw is None or raw == '' or raw == []:
        return dflt
    if isinstance(raw, bool):
        raise BadRequest('top_k 不能是布尔值')
    try:
        v = int(raw)
    except (TypeError, ValueError):
        raise BadRequest('top_k 必须是整数, 收到 %r' % (raw,))
    if not lo <= v <= hi:
        raise BadRequest('top_k 超出范围 [%d, %d], 收到 %d' % (lo, hi, v))
    return v


def parse_params(raw):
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
        raise BadRequest('query 过长(%d > %d), 请压缩成一句话任务描述'
                         % (len(query), MAX_QUERY_LEN))
    return {'query': query, 'top_k': _top_k(one('top_k'))}


def tree_stats(tree_path):
    with open(tree_path, encoding='utf-8') as f:
        root = yaml.safe_load(f)
    n_skills = n_leaves = max_depth = 0

    def walk(n, depth):
        nonlocal n_skills, n_leaves, max_depth
        max_depth = max(max_depth, depth)
        sk = n.get('skills') or []
        n_skills += len(sk)
        ch = n.get('children') or []
        if not ch:
            n_leaves += 1
        for c in ch:
            walk(c, depth + 1)

    walk(root, 0)
    return {'n_skills': n_skills, 'n_nodes': 'n/a', 'max_depth': max_depth,
            'n_leaves': n_leaves}


class Handler(BaseHTTPRequestHandler):
    server_version = 'agent_skill_os-baseline'
    sys_version = ''
    searcher = None
    tree_path = None
    stats = {}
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
        elif path == '/tree_search':
            self._search(parse_qs(urlparse(self.path).query), t0)
        else:
            self._err(404, '未知路径 %s' % path, t0, '可用: /health /tree_search')

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        t0 = time.time()
        if urlparse(self.path).path.rstrip('/') != '/tree_search':
            return self._err(404, 'POST 只支持 /tree_search', t0)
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
        body = {'status': 'ok', 'backend': 'agent_skill_os',
                'upstream_commit': UPSTREAM_COMMIT,
                'aso_root': DEFAULT_ASO_ROOT,
                'tree': str(self.tree_path),
                'llm_model': os.environ.get('LLM_MODEL', '(副本 .env 默认)'),
                'stats': self.stats,
                'uptime_s': round(time.time() - self.t_boot, 1),
                'pid': os.getpid()}
        if usage:
            port = self.server.server_address[1]
            body['usage'] = {
                'GET /tree_search': 'query(必填) top_k(1-50, 默认5)',
                'POST /tree_search': '同上, 走 JSON 体',
                'score 口径': '名次分 1/(rank+1), 树检索不产出模型分数',
                'auth': '无 —— 与兄弟服务一致; 收窄暴露面用 --host 127.0.0.1',
                'example': 'curl -s -G --data-urlencode "query=从内存抓取Windows登录凭据" '
                           'http://127.0.0.1:%d/tree_search' % port,
            }
        self._send(200, body)
        self._access(200, t0)

    def _search(self, raw, t0):
        try:
            p = parse_params(raw)
        except BadRequest as e:
            return self._err(422, str(e), t0)
        query, top_k = p['query'], p['top_k']
        try:
            result = self.searcher.search(query)
        except Exception as e:
            return self._err(500, '检索失败: %s: %s' % (type(e).__name__, e), t0)
        # 契约对齐 skill-hybrid: candidates[{slug,name,description,path,score,routes}]
        candidates = []
        for rank, h in enumerate(result.selected_skills[:top_k]):
            candidates.append({
                'slug': h.get('id', ''),
                'name': h.get('name', h.get('id', '')),
                'description': (h.get('description') or '')[:60],
                'path': h.get('skill_path', ''),
                'score': round(1.0 / (rank + 1), 6),   # 名次分, 非模型分
                'routes': ['tree'],
            })
        body = {
            'backend': 'agent_skill_os',
            'query': query,
            'abstain': False,
            'hit_layer': 'tree',
            'l1_entities': [],
            'candidates': candidates,
            'meta': {
                'upstream_commit': UPSTREAM_COMMIT,
                'n_skills': self.stats.get('n_skills', 0),
                'llm_calls': result.llm_calls,
                'explored_nodes': len(result.explored_nodes),
                'latency_ms': round(1000 * (time.time() - t0), 1),
                'score_note': 'score 为名次分 1/(rank+1)',
            },
        }
        self._send(200, body)
        self._access(200, t0, 'llm_calls=%d hits=%d q=%r'
                     % (result.llm_calls, len(candidates), query[:60]))

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True


def main():
    ap = argparse.ArgumentParser(description='AgentSkillOS 能力树检索 baseline 的常驻 HTTP 服务(无鉴权)。')
    ap.add_argument('--host', default=DEFAULT_HOST,
                    help='监听地址(默认 %s)。无鉴权, 收窄用 127.0.0.1' % DEFAULT_HOST)
    ap.add_argument('--port', type=int, default=DEFAULT_PORT,
                    help='监听端口(默认 %d; 8787=rag, 8788=skill-hybrid安全语料, 8789=skill-hybrid全量)' % DEFAULT_PORT)
    args = ap.parse_args()

    aso_root = Path(DEFAULT_ASO_ROOT)
    tree_path = Path(DEFAULT_TREE)
    if not tree_path.is_absolute():
        tree_path = aso_root / tree_path
    if not tree_path.exists():
        log('能力树不存在: %s' % tree_path)
        log('→ 先跑 AgentSkillOS 副本的 run_build.cmd(见副本 REPRODUCE-LOCAL.md)')
        return 2

    try:
        httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as e:
        log('无法监听 %s:%d — %s' % (args.host, args.port, e))
        return 2

    log('加载能力树 %s ...' % tree_path)
    try:
        searcher = Searcher(tree_path=tree_path)
        Handler.stats = tree_stats(tree_path)
    except Exception as e:
        log('Searcher 初始化失败: %s: %s' % (type(e).__name__, e))
        httpd.server_close()
        return 2

    Handler.searcher = searcher
    Handler.tree_path = tree_path
    Handler.t_boot = time.time()
    log('监听 %s:%d, 语料 %d skills, 深度 %d — AgentSkillOS baseline 就绪'
        % (args.host, args.port, Handler.stats['n_skills'], Handler.stats['max_depth']))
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
