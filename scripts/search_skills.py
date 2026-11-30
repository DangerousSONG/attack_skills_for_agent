#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""search_skills — 攻击 skill 库三层漏斗路由 CLI（供 Claude Code 等 Agent 通过 Bash 调用）。

流水线(v3.0): L0 实体字典(CVE/工具别名命中置顶) -> L1 embedding top-k 粗筛
-> L2 RRF(余弦名次 + TF-IDF 名次 + BM25 名次)融合排序 -> L3 cross-encoder 精排(默认启用, --no-rerank 关)。
expand 开启(默认)时 query 先确定性结构化为 {CVE, 服务, 攻击阶段} 信号并多路扩展(≤3 条),
各子查询按通道 max 汇聚后走同一漏斗, L3 仍只对原 query 跑一次, 延迟不放大。
设计与评测数据见仓库根目录 DESIGN.md; 离线评测与选点标定用 demo/router_demo.py。

用法:
    python scripts/search_skills.py "一句话任务描述" --top-k 5
    python scripts/search_skills.py "一句话任务描述" --no-rerank --top-k 5   # 退回 L1+L2, 省约 1.4s
    echo "一句话任务描述" | python scripts/search_skills.py - --format text

约定:
    - 结果 JSON 走 stdout, 诊断/计时信息走 stderr, 便于 Agent 直接解析;
    - query 传 "-" 表示从 stdin 读取;
    - 退出码 0=正常, 2=参数或索引错误。
"""
import argparse
import collections
import io
import json
import os
import re
import sys
import threading
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX_DIR = os.path.join(ROOT, '_index')
# 与 demo/router_demo.py 及评测 harness 保持一致的语料口径
REGISTERED = {'attack-skill-router', 'engagement-discipline', 'java-deserialization-gadget-selector'}

EMB_MODEL = 'BAAI/bge-m3'  # 多语言 1024 维: 语料 description 100% 中英混排(每条带中文「信号:」标签), 纯英文模型会漏召回
RERANK_MODEL = 'BAAI/bge-reranker-v2-m3'
# 选点标定结果(见 demo/logs 与 DESIGN.md §2.2): top-k 是与语料规模解耦的成本预算, k=50 时本语料金标零丢失
L1_TOPK = 50
RRF_K0 = 60  # reciprocal rank fusion 平滑常数, 与 demo/router_demo.py 保持一致
# v3.0 融合权重标定(107 条金标查询, rerank=0, 2026-11-26 消融实测):
#   多子查询若按通道 max 汇聚, "提权/枚举"类通用英文信号会压过具体 query 词面(R@5 68.2%→56.1%);
#   改为每子查询各自三路 RRF 再按名次加权融合(扩展子查询权重 EXPAND_W),
#   BM25 以低权重 BM25_W 掺入, 得 R@5 75.7% / R@20 90.7%(基线 68.2%/92.5%)。
EXPAND_W = 0.5
BM25_W = 0.3
# L3 精排默认开启: 只靠 L1+L2 的 RRF 融合分排头部, 会把"语义相关但不对症"的 skill 顶到 top1
# (实测 query "Redis 未授权访问想拿 shell" 关 L3 时 top1=gopherus-ssrf, 开 L3 才修正成
# unauthorized-access-common-services)。代价是延迟约 0.09s → 热态约 1.4s(本机 CPU 无 GPU),
# 所以 L2_TOPN 从 20 收到 10, 把 L3 成本砍半。两条调用路径(CLI 与 router_server)都引用这两个
# 常量, 而不是各写各的字面量 —— 否则改了这里仍会被调用方的旧默认值覆盖掉。
RERANK_DEFAULT = True
L2_TOPN = 10

# ---- v3.0 新增开关的缺省值(均可被单次请求覆盖, 便于消融与回滚) ----
EXPAND_DEFAULT = True       # 查询结构化 + 多路扩展(确定性规则, 不引入 LLM)
CARDS_DEFAULT = True        # 对 top_cards 个候选附可执行卡片(_index/cards.json)
TOP_CARDS = 3
USE_BM25_DEFAULT = True     # L2 第三路 BM25 召回(自足实现, 零新依赖)
USE_L0_DEFAULT = True       # L0 实体字典命中置顶(scripts/entity_registry.json)
CACHE_MAX = 256             # 常驻进程内检索缓存容量(LRU); CLI 一次性进程无收益
CACHE_SIM = 0.92            # 相似复用阈值: 新 query 与缓存 query 的 embedding 余弦 >= 该值即复用
REGISTRY_FILE = os.path.join(ROOT, 'scripts', 'entity_registry.json')
CARDS_FILE = os.path.join(INDEX_DIR, 'cards.json')
CVE_RE = re.compile(r'CVE-\d{4}-\d{4,7}', re.I)

# 服务指纹词表(词界匹配): 查询里出现即为强检索信号; 只收稳定通用名, 不收易歧义短词
SERVICE_LEXICON = (
    'redis mysql postgresql postgres mssql sqlserver oracle mongodb memcached elasticsearch '
    'opensearch ssh rdp smb ldap kerberos winrm vnc ftp sftp telnet snmp nfs rsync smtp pop3 imap '
    'activemq rabbitmq kafka zookeeper modbus jdwp jmx rmi weblogic jboss tomcat websphere jenkins '
    'gitlab confluence jira docker kubernetes k8s etcd nginx apache wordpress drupal joomla '
    'phpmyadmin hadoop yarn spark solr couchdb cassandra neo4j graphql grpc consul vault nacos '
    'minio clickhouse influxdb rocketmq dubbo shiro fastjson log4j struts2'
).split()

# 攻击阶段触发词 -> 英文信号词(语料 description 以英文为主, 补英文信号可显著提高向量/词面两路命中)
PHASE_LEXICON = [
    (r'侦察|信息收集|信息搜集|枚举|指纹|测绘|recon|enum|fingerprint', 'reconnaissance enumeration'),
    (r'爆破|弱口令|喷洒|brute|spray|字典', 'password brute force spraying'),
    (r'注入|inject', 'injection exploitation'),
    (r'反序列化|deserial', 'deserialization exploitation'),
    (r'未授权|未认证|unauth', 'unauthenticated access exploitation'),
    (r'提权|privesc|privilege', 'privilege escalation'),
    (r'横向|lateral|pivot|穿透|跳板', 'lateral movement pivoting'),
    (r'隧道|tunnel|socks|代理.*内网', 'tunneling socks proxy'),
    (r'持久化|权限维持|persistence|后门|backdoor', 'persistence backdoor'),
    (r'免杀|edr|杀软|evasion', 'evasion edr bypass'),
    (r'外传|exfil|渗漏', 'data exfiltration'),
    (r'破解|crack|哈希', 'password hash cracking'),
    (r'钓鱼|phish', 'phishing social engineering'),
    (r'\bc2\b|远控|beacon|反弹|reverse shell', 'c2 reverse shell'),
    (r'webshell|web shell', 'webshell upload rce'),
    (r'命令执行|\brce\b|code execution|getshell', 'remote code execution'),
]


def expand_query(query, ents):
    """query -> ≤3 条子查询(原句恒为首条): 确定性抽取 {CVE, 服务, 工具别名, 攻击阶段} 信号,
    拼一条信号稠密句; 长叙述句再补一条"服务+阶段"紧凑句。无信号时原样返回 [query]。
    多路扩展的意图是消解"召回错位"(黑盒range3 17 次检索零产出): 同一障碍换一组信号词重查,
    由各通道 max 汇聚, 不需要 Agent 自己反复改写措辞。"""
    low = query.lower()
    cves = [m.upper() for m in CVE_RE.findall(query)]
    svcs = [s for s in SERVICE_LEXICON
            if re.search(r'(?<![a-z0-9])%s(?![a-z0-9])' % re.escape(s), low)]
    phases = [en for pat, en in PHASE_LEXICON if re.search(pat, low)]
    sigs = list(dict.fromkeys(cves + list(ents) + svcs + phases))
    if not sigs:
        return [query]
    subs = [query, ' '.join(sigs)]
    core = list(dict.fromkeys(cves + svcs + phases))
    if len(query) >= 24 and core and ' '.join(core) != subs[1]:
        subs.append(' '.join(core))
    return subs


def err(msg):
    sys.stderr.write('[search_skills] %s\n' % msg)


def model_path(hub_id):
    """优先用 demo/models/ 下的本地副本(见 demo/fetch_models.sh), 否则回落到 hub id。"""
    local = os.path.join(ROOT, 'demo', 'models', *hub_id.split('/'))
    return local if os.path.isdir(local) else hub_id


# ---------------------------------------------------------------- 语料
def load_skills():
    """遍历仓库 SKILL.md, 返回 {slug: {'name','desc','path'}}。"""
    docs = {}
    for dp, dirs, files in os.walk(ROOT):
        # quarantine 与 main 的 deploy.py 惯例一致: 任何深度下名为 quarantine 的目录
        # 都不进语料(高重复/纯防御/无线硬件/spam 隔离区, 见 quarantine/README.md)
        dirs[:] = [d for d in dirs if d not in ('.git', 'demo', 'quarantine') and not d.startswith('_')]
        if 'SKILL.md' not in files:
            continue
        rel = os.path.relpath(dp, ROOT).replace(os.sep, '/')
        parts = rel.split('/')
        if parts[0] in REGISTERED or len(parts) < 2 or parts[0] == 'scripts':
            continue
        text = io.open(os.path.join(dp, 'SKILL.md'), encoding='utf-8', errors='replace').read()
        fm = re.search(r'^---\n(.*?)\n---', text, re.S)
        if not fm:
            continue
        dm = re.search(r'^description:\s*(.+)$', fm.group(1), re.M)
        nm = re.search(r'^name:\s*(.+)$', fm.group(1), re.M)
        if not dm:
            continue
        slug = parts[-1]
        docs[slug] = {'name': (nm.group(1).strip() if nm else slug),
                      'desc': dm.group(1).strip().strip('"'),
                      # 绝对路径: 调用方(Agent)的 cwd 通常是目标项目而非本库, 相对路径还得再拼根目录
                      'path': os.path.join(dp, 'SKILL.md')}
    return docs


# ---------------------------------------------------------------- L1
def load_embeddings(slugs, texts, emb_model, rebuild):
    """返回 (emb 矩阵, SentenceTransformer 模型); 全库向量按模型名缓存在 _index/。"""
    from sentence_transformers import SentenceTransformer
    os.makedirs(INDEX_DIR, exist_ok=True)
    path = os.path.join(INDEX_DIR, 'l1_embs_%s.npz' % emb_model.replace('/', '__'))
    model = SentenceTransformer(model_path(emb_model))
    if not rebuild and os.path.exists(path):
        z = np.load(path)
        if list(z['slugs']) == slugs:
            err('L1 索引命中缓存: %s %s' % (emb_model, z['emb'].shape))
            return z['emb'], model
        err('L1 索引已过期(slug 不对齐), 重新编码')
    err('L1 编码全库 %d 条 (model=%s) ...' % (len(slugs), emb_model))
    emb = model.encode(texts, batch_size=64, normalize_embeddings=True,
                       show_progress_bar=False).astype('float32')
    np.savez_compressed(path, slugs=np.array(slugs), emb=emb)
    err('L1 索引已写入: %s %s' % (path, emb.shape))
    return emb, model


# ---------------------------------------------------------------- L2
def rank_vector(scores):
    """分数向量 -> 名次向量 (0 = 最高分), 供 RRF 融合使用; 与 demo/router_demo.py 的 rank_matrix 同构。"""
    order = np.argsort(-scores)
    rank = np.empty_like(order)
    rank[order] = np.arange(len(order))
    return rank


class _BM25(object):
    """Okapi BM25 自足实现(rank_bm25 不在宿主 venv, 保持零新依赖)。

    语料规模 ~10^3, 用倒排表按需打分即可: 每查询只遍历命中词项的 posting 列表,
    不构建稠密矩阵。分词与 TF-IDF 双通道同口径(word 1-2gram + char_wb 3-5gram),
    与 song 臂 skill_route.py 的 L2 行为对齐 —— 该通道在 song 的 107 查询评测里
    把并集召回抬到 R@20=100%, 是本臂吸收的核心确定性信号。
    """

    def __init__(self, corpus_tokens, k1=1.5, b=0.75):
        self.k1, self.b = float(k1), float(b)
        self.n = len(corpus_tokens)
        self.dl = np.array([max(len(t), 1) for t in corpus_tokens], dtype=np.float64)
        self.avgdl = max(float(self.dl.mean()), 1e-9)
        df = collections.Counter()
        tfs = []
        for toks in corpus_tokens:
            c = collections.Counter(toks)
            tfs.append(c)
            for t in c:
                df[t] += 1
        # term -> (doc_idx 数组, tf 数组)
        self.postings = {}
        for t, d in df.items():
            idx = [i for i in range(self.n) if t in tfs[i]]
            self.postings[t] = (np.array(idx, dtype=np.int64),
                                np.array([tfs[i][t] for i in idx], dtype=np.float64))
        self.idf = {t: np.log(1.0 + (self.n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def get_scores(self, query_tokens):
        scores = np.zeros(self.n, dtype=np.float64)
        k1, b = self.k1, self.b
        for t in dict.fromkeys(query_tokens):
            post = self.postings.get(t)
            if post is None:
                continue
            idx, tf = post
            denom = tf + k1 * (1.0 - b + b * self.dl[idx] / self.avgdl)
            scores[idx] += self.idf[t] * (tf * (k1 + 1.0)) / denom
        return scores


def load_registry(path=REGISTRY_FILE):
    """L0 实体字典(scripts/build_entity_registry.py 生成)。缺失不致命: 返回 None, 该层自动关闭。"""
    if not os.path.exists(path):
        err('L0 实体字典缺失: %s (可运行 scripts/build_entity_registry.py 生成, 缺失时 L0 层自动关闭)' % path)
        return None
    with io.open(path, encoding='utf-8') as f:
        return json.load(f)


def load_cards(path=CARDS_FILE):
    """可执行卡片(scripts/build_cards.py 生成)。缺失时 cards 参数静默退化为不附卡片。"""
    if not os.path.exists(path):
        return {}
    with io.open(path, encoding='utf-8') as f:
        return json.load(f)


# ---------------------------------------------------------------- L3
def load_reranker():
    try:
        from sentence_transformers import CrossEncoder
    except ImportError:  # pragma: no cover
        from sentence_transformers.cross_encoder import CrossEncoder
    return CrossEncoder(model_path(RERANK_MODEL))


# ---------------------------------------------------------------- 检索
class Router(object):
    """三层漏斗的常驻态封装: 语料 / 全库 embedding / TF-IDF 向量器 / 模型只在构造时加载一次。

    为什么要这个类: 原来每次查询都要重做三件昂贵的事 —— 走全库读 994 个 SKILL.md、构造
    SentenceTransformer(约 5.7s)、对全库语料 fit 两个 TfidfVectorizer(约 0.28s)。CLI 是一次性
    进程, 这三笔每次都付(所以单次调用约 6s); HTTP 服务(scripts/router_server.py)只在启动时付
    一次, L1+L2 的单次查询降到约 0.09s(默认还叠加 L3 精排, 那部分另需约 1.4s)。

    两条路径共用这一份实现, 排序逻辑不分叉: 数值与重构前逐位一致(TF-IDF 只是把 fit 从每查询
    提前到构造期, 同语料同参数, 结果不变)。
    """

    def __init__(self, emb_model=EMB_MODEL, rebuild_index=False, restrict_lib=None):
        t0 = time.time()
        self.emb_model = emb_model
        self.docs = load_skills()
        if not self.docs:
            raise RuntimeError('未加载到任何 skill, 请确认在仓库根目录下运行')
        if restrict_lib:
            # 推荐域与可加载域对齐: 只检索目标库目录里真实存在 SKILL.md 的 slug。
            # 仓库语料(2210)与挂载给 Agent 的文件库可能是不同快照(如 996), 不约束就会出现
            # "检索返回的 path 在库里 Read 不到"的错配(router 臂 Unknown skill 同类病灶)。
            allowed = {d for d in os.listdir(restrict_lib)
                       if os.path.isfile(os.path.join(restrict_lib, d, 'SKILL.md'))}
            before = len(self.docs)
            self.docs = {s: v for s, v in self.docs.items() if s in allowed}
            err('restrict-lib %s: 语料 %d -> %d (丢弃 %d 个库外 slug)'
                % (restrict_lib, before, len(self.docs), before - len(self.docs)))
        self.slugs = sorted(self.docs)
        l1_texts = ['%s %s' % (self.docs[s]['name'], self.docs[s]['desc']) for s in self.slugs]
        corpus = ['%s %s %s %s' % (self.docs[s]['name'], self.docs[s]['name'],
                                   self.docs[s]['name'], self.docs[s]['desc']) for s in self.slugs]
        self.emb, self.enc = load_embeddings(self.slugs, l1_texts, emb_model, rebuild_index)
        # L2 的 TF-IDF 双通道(与 demo/router_demo.py 同构: word 1-2gram + char_wb 3-5gram)只 fit 一次
        from scipy.sparse import hstack
        from sklearn.feature_extraction.text import TfidfVectorizer
        self.vec_w = TfidfVectorizer(ngram_range=(1, 2), min_df=1)
        self.vec_c = TfidfVectorizer(analyzer='char_wb', ngram_range=(3, 5), min_df=1)
        self.X = hstack([self.vec_w.fit_transform(corpus), self.vec_c.fit_transform(corpus)])
        # BM25 与 TF-IDF 同分词口径, 语料 token 化只在构造期付一次
        self.ana_w = self.vec_w.build_analyzer()
        self.ana_c = self.vec_c.build_analyzer()
        self.bm25 = _BM25([self.ana_w(c) + self.ana_c(c) for c in corpus])
        self.registry = load_registry()
        self.cards = load_cards()
        self._cache = collections.OrderedDict()   # 参数指纹 -> {'q_emb', 'payload'}
        self._cache_lock = threading.Lock()
        self._reranker = None
        # torch 推理串行化: CPU 上并发只会互相抢核并抬高内存峰值, 排队反而更快更稳
        self._lock = threading.Lock()
        self.ready_ms = round(1000 * (time.time() - t0), 1)
        err('Router 就绪: %d 条语料, L0字典=%s, 卡片=%d, 一次性加载 %sms'
            % (len(self.slugs), '关' if not self.registry else '开(%d实体)' % len(self.registry['entities']),
               len(self.cards), self.ready_ms))

    @property
    def reranker(self):
        """L3 cross-encoder 懒加载: 只有真收到 rerank 请求才付这笔加载成本。"""
        if self._reranker is None:
            err('L3 首次调用, 加载 cross-encoder %s ...' % RERANK_MODEL)
            self._reranker = load_reranker()
        return self._reranker

    def tfidf_scores(self, query):
        """query 对全库的 TF-IDF 相似度向量; 向量器与 X 已在构造期 fit 好。"""
        from scipy.sparse import hstack
        Q = hstack([self.vec_w.transform([query]), self.vec_c.transform([query])])
        return (Q @ self.X.T).toarray()[0]

    def _embed(self, texts):
        with self._lock:
            return self.enc.encode(texts, normalize_embeddings=True,
                                   show_progress_bar=False).astype('float32')

    # ---------------------------------------------------------------- L0 实体字典
    def l0_dict_match(self, query):
        """CVE 正则/工具别名命中, 返回 (hit_slugs, matched_entities); 字典缺失时恒空。

        移植自 song 臂 skill_route.l1_dict_match: 命名实体是词面检索的盲区克星
        (如 "tunneling-and-pivoting" 之于内网穿透), 命中即置顶, 由 L3 做最终裁决。
        """
        if not self.registry:
            return [], []
        low = query.lower()
        hits, ents = [], []
        for e in self.registry.get('entities', []):
            if e['type'] == 'cve':
                if any(m.upper() == e['value'] for m in CVE_RE.findall(query)) or \
                   any(a.lower() in low for a in e.get('aliases', [])):
                    hits += e['skills']
                    ents.append(e['value'])
            elif e['type'] == 'tool':
                names = [e['value']] + e.get('aliases', [])
                if any(n.lower() in low for n in names):
                    hits += e['skills']
                    ents.append(e['value'])
        seen, slug_set = set(), set(self.slugs)
        uniq = [s for s in hits if s in slug_set and not (s in seen or seen.add(s))]
        return uniq, list(dict.fromkeys(ents))

    # ---------------------------------------------------------------- 缓存
    def _cache_lookup(self, key, q_emb):
        """精确命中直接复用; 否则与同参数指纹条目的 query embedding 比余弦, >= CACHE_SIM 复用。
        返回 (payload 或 None, 命中相似度或 None)。"""
        with self._cache_lock:
            ent = self._cache.get(key)
            if ent is not None:
                self._cache.move_to_end(key)
                return ent['payload'], 1.0
            best, best_sim = None, CACHE_SIM
            for k, ent in self._cache.items():
                if k[1:] != key[1:]:            # 参数指纹不同不复用(排序结构可能不同)
                    continue
                sim = float(q_emb @ ent['q_emb'])
                if sim >= best_sim:
                    best, best_sim = ent, sim
            return (best['payload'], best_sim) if best is not None else (None, None)

    def _cache_store(self, key, q_emb, payload):
        with self._cache_lock:
            self._cache[key] = {'q_emb': q_emb, 'payload': payload}
            self._cache.move_to_end(key)
            while len(self._cache) > CACHE_MAX:
                self._cache.popitem(last=False)

    # ---------------------------------------------------------------- 漏斗本体
    def _funnel(self, query, q_emb, l1_topk, rerank, l2_topn, expand, use_bm25, use_l0):
        """L0 字典 -> L1 余弦 top-k -> L2 三路 RRF -> L3 精排, 返回可装配任意 top_k 的 payload。

        expand 时多路子查询在每个通道内按 max 汇聚成一条分数向量, 再进同一份 RRF/L3:
        召回面变宽但 L3 仍只对原 query 跑一次, 延迟与单查询一致(热态约 1.4s)。
        """
        slugs, docs = self.slugs, self.docs
        ts = {}

        # ---- L0: 实体字典(命名实体命中, 不受后续粗筛剔除影响)
        l0_hits, ents = self.l0_dict_match(query) if use_l0 else ([], [])

        # ---- L1: 余弦 top-k 粗筛 (k 是与语料规模 N 解耦的成本预算, 直接等于 L2/L3 的候选量上限)
        t0 = time.time()
        subs = expand_query(query, ents) if expand else [query]
        q_embs = np.vstack([q_emb, self._embed(subs[1:])]) if len(subs) > 1 else q_emb[None, :]
        sims_all = q_embs @ self.emb.T          # (n_subs, N) 每子查询各自的余弦向量
        sims = np.max(sims_all, axis=0)         # 存活集按通道 max 汇聚(召回面最宽)
        topk = min(l1_topk, len(slugs))
        survivors = np.argsort(-sims)[:topk]
        # L0 命中必须存活进 L2(字典精度高于粗筛; 解决静态表缺 slug 类盲区)
        keep = set(survivors.tolist())
        extra = [self.slugs.index(s) for s in l0_hits if self.slugs.index(s) not in keep]
        if extra:
            survivors = np.concatenate([survivors, np.array(extra, dtype=np.int64)])
        # top-k 模式下不存在"零候选"; degraded 表示粗筛未起剔除作用(k >= 语料规模), 等价于全库进 L2
        degraded = topk >= len(slugs)
        if degraded:
            err('L1 top-k=%d 不小于语料规模 %d, 粗筛未剔除任何候选' % (l1_topk, len(slugs)))
        ts['l1'] = time.time() - t0

        # ---- L2: 每子查询各自做 RRF(余弦 + TF-IDF [+ BM25*BM25_W]), 再按名次加权融合(策略B)
        # 单用 TF-IDF 会丢掉 embedding 的语义信号 (bge-m3 实测 baseline @5 84.1% -> L2 @5 94.4%, 见 demo/router_demo.py);
        # BM25 低权重补词面饱和信号(song 臂实测并集 R@20=100%); 扩展子查询以 EXPAND_W 降权,
        # 保证原 query 的头部质量不被通用信号稀释(权重标定见文件头常量注释)
        t0 = time.time()
        fused = np.zeros(len(slugs))
        for i, s in enumerate(subs):
            f_i = (1.0 / (RRF_K0 + rank_vector(sims_all[i]))
                   + 1.0 / (RRF_K0 + rank_vector(self.tfidf_scores(s))))
            if use_bm25:
                f_i = f_i + BM25_W * (1.0 / (RRF_K0 + rank_vector(
                    self.bm25.get_scores(self.ana_w(s) + self.ana_c(s)))))
            fused += (1.0 if i == 0 else EXPAND_W) * (1.0 / (RRF_K0 + rank_vector(f_i)))
        ranked = survivors[np.argsort(-fused[survivors])]
        # L0 命中置顶(保持其 fused 相对序); 若 L3 开启, 最终次序仍由 cross-encoder 裁决
        if l0_hits:
            idx0 = set(self.slugs.index(s) for s in l0_hits)
            head0 = [j for j in ranked if j in idx0]
            ranked = np.array(head0 + [j for j in ranked if j not in idx0], dtype=np.int64)
        ts['l2'] = time.time() - t0

        # ---- L3(可选): cross-encoder 对 L2 头部精排(只用原 query, 扩展查询不进 L3)
        rerank_scores = {}
        ts['l3'] = 0.0
        if rerank:
            t0 = time.time()
            head = ranked[:l2_topn]
            pairs = [(query, docs[slugs[j]]['name'] + ' ' + docs[slugs[j]]['desc']) for j in head]
            with self._lock:
                sc = self.reranker.predict(pairs, batch_size=32, show_progress_bar=False)
            head = head[np.argsort(-sc)]
            ranked = np.concatenate([head, ranked[l2_topn:]])
            rerank_scores = {int(j): float(s) for j, s in zip(head, np.sort(sc)[::-1])}
            ts['l3'] = time.time() - t0
            # L0 实体字典命中在 L3 后重新置顶: 裸 CVE/工具别名查询时, cross-encoder 对"一串编号"
            # 无语义可判, 会把字典置顶压掉(实测 CVE-2023-46604 的 offensive-deserialization 被压成 0.009,
            # 而"CVE"词面堆出的 wp-plugin-cve-hunt 拿 0.494)。实体精确匹配的精度高于 L3 猜测,
            # 这正是设计 L0 的本意(移植注释 "命中即置顶, 由 L3 做最终裁决" 只对非实体查询成立)。
            if l0_hits:
                idx0 = set(self.slugs.index(s) for s in l0_hits)
                head0 = [j for j in ranked if j in idx0]
                ranked = np.array(head0 + [j for j in ranked if j not in idx0], dtype=np.int64)

        return {'ranked': ranked, 'sims': sims, 'fused': fused, 'rerank_scores': rerank_scores,
                'l0_hits': l0_hits, 'l0_entities': ents, 'subs': subs, 'degraded': degraded,
                'n_survivors': int(survivors.size), 'rerank': bool(rerank), 'l1_topk': int(topk),
                'ts': ts}

    def _assemble(self, query, p, top_k, desc_chars, cards, top_cards, cache_hit, cache_sim, t_start):
        """payload -> 返回体。top_k/desc_chars/cards 只是装配参数, 不进缓存指纹。"""
        slugs, docs = self.slugs, self.docs
        candidates = []
        for rank_i, j in enumerate(p['ranked'][:top_k]):
            slug = slugs[j]
            d = docs[slug]
            desc = d['desc'] if len(d['desc']) <= desc_chars else d['desc'][:desc_chars] + '…'
            item = {'slug': slug, 'name': d['name'], 'description': desc, 'path': d['path'],
                    'score': float(p['fused'][j]), 'l1_sim': float(p['sims'][j])}
            if p['rerank']:
                item['rerank_score'] = p['rerank_scores'].get(int(j))
                if item['rerank_score'] is not None:
                    item['score'] = item['rerank_score']
            if slug in p['l0_hits']:
                item['l0_hit'] = True
            if cards and rank_i < top_cards:
                c = self.cards.get(slug)
                if c:
                    item['card'] = c['card']
            candidates.append(item)

        ts = p.get('ts') or {}
        meta = {'l1_kept': p['n_survivors'], 'n_skills': len(slugs),
                'l1_topk': p['l1_topk'], 'rrf_k0': RRF_K0,
                'emb_model': self.emb_model, 'rerank': p['rerank'], 'degraded': p['degraded'],
                'bm25': bool(p.get('use_bm25')), 'l0_entities': p['l0_entities'],
                'subs': p['subs'], 'cache_hit': cache_hit,
                'ready_ms': self.ready_ms,
                'latency_ms': {'l1': round(1000 * ts.get('l1', 0.0), 1),
                               'l2': round(1000 * ts.get('l2', 0.0), 1),
                               'l3': round(1000 * ts.get('l3', 0.0), 1),
                               'total': round(1000 * (time.time() - t_start), 1)}}
        if cache_sim is not None and cache_sim < 1.0:
            meta['cache_sim'] = round(cache_sim, 4)
        if p['subs'] != [query]:
            meta['expanded_queries'] = p['subs'][1:]
        return {'query': query, 'candidates': candidates, 'meta': meta}

    def search(self, query, top_k=20, l1_topk=L1_TOPK, rerank=RERANK_DEFAULT, l2_topn=L2_TOPN,
               desc_chars=200, expand=EXPAND_DEFAULT, cards=CARDS_DEFAULT, top_cards=TOP_CARDS,
               use_bm25=USE_BM25_DEFAULT, use_l0=USE_L0_DEFAULT, use_cache=True):
        """单查询漏斗入口(带检索缓存)。

        latency_ms 计的是流水线本身: L1/L2 的一次性加载在构造期就付掉了(见 meta.ready_ms),
        但 L3 的 cross-encoder 是**懒加载**的 —— 常驻服务靠启动预热避开它,
        CLI 一次性进程避不开(每次调用都是首次)。缓存命中时各段计时为 0, total 即装配耗时。
        """
        t_start = time.time()
        q_emb = self._embed([query])[0]
        # 缓存指纹 = 归一化 query + 影响排序结构的参数; top_k/desc_chars/cards 是装配参数, 不入指纹
        key = (' '.join(query.lower().split()), bool(rerank), bool(expand),
               bool(use_bm25), bool(use_l0), int(l1_topk), int(l2_topn))
        payload, cache_hit, cache_sim = None, False, None
        if use_cache:
            payload, cache_sim = self._cache_lookup(key, q_emb)
            cache_hit = payload is not None
        if payload is None:
            payload = self._funnel(query, q_emb, l1_topk, rerank, l2_topn, expand, use_bm25, use_l0)
            payload['use_bm25'] = use_bm25
            if use_cache:
                self._cache_store(key, q_emb, payload)
        return self._assemble(query, payload, top_k, desc_chars, cards, top_cards,
                              cache_hit, cache_sim, t_start)


def search(query, top_k=20, emb_model=EMB_MODEL, l1_topk=L1_TOPK, rerank=RERANK_DEFAULT,
           l2_topn=L2_TOPN, desc_chars=200, rebuild_index=False, expand=EXPAND_DEFAULT,
           cards=CARDS_DEFAULT, top_cards=TOP_CARDS, use_bm25=USE_BM25_DEFAULT,
           use_l0=USE_L0_DEFAULT):
    """一次性进程语义(CLI 用): 新建 Router 查一次即退出。常驻服务请直接复用 Router 实例。
    一次性进程里缓存无收益(进程退出即失效), 故 use_cache 不暴露给该路径。"""
    return Router(emb_model=emb_model, rebuild_index=rebuild_index).search(
        query, top_k=top_k, l1_topk=l1_topk, rerank=rerank, l2_topn=l2_topn, desc_chars=desc_chars,
        expand=expand, cards=cards, top_cards=top_cards, use_bm25=use_bm25, use_l0=use_l0,
        use_cache=False)


def format_text(result):
    m = result['meta']
    lines = ['query: %s' % result['query'],
             'meta : l1_kept=%(l1_kept)d/%(n_skills)d l1_topk=%(l1_topk)d model=%(emb_model)s '
             'rerank=%(rerank)s degraded=%(degraded)s total=%(latency_ms)s' % m,
             'v3   : bm25=%s l0_entities=%s subs=%d cache_hit=%s%s'
             % (m.get('bm25'), m.get('l0_entities'), len(m.get('subs') or []),
                m.get('cache_hit'),
                (' cache_sim=%.3f' % m['cache_sim']) if m.get('cache_sim') else '')]
    for i, c in enumerate(result['candidates'], 1):
        lines.append('%2d. %-52s score=%.5f l1_sim=%.3f%s'
                     % (i, c['slug'], c['score'], c['l1_sim'], ' [L0]' if c.get('l0_hit') else ''))
        lines.append('    %s' % c['description'])
        if c.get('card'):
            lines.append('    card: %s' % c['card'])
        lines.append('    %s' % c['path'])
    return '\n'.join(lines)


def main():
    ap = argparse.ArgumentParser(
        description='三层漏斗 skill 路由: 输入一句话任务描述, 输出最匹配的 skill 候选。')
    ap.add_argument('query', help='自然语言任务描述; 传 "-" 从 stdin 读取')
    ap.add_argument('--top-k', type=int, default=20,
                    help='返回候选数 (默认 20; 精排只重排头部 --l2-topn 条, 其余仍按 L2 名次跟在后面)')
    ap.add_argument('--emb-model', default=EMB_MODEL, help='L1 embedding 模型 (hub id 或本地目录名)')
    ap.add_argument('--l1-topk', type=int, default=L1_TOPK,
                    help='L1 保留的候选条数; 与语料规模解耦的成本预算 (默认 50, 本语料金标零丢失)')
    ap.add_argument('--no-rerank', action='store_false', dest='rerank',
                    help='关掉默认的 L3 cross-encoder 精排, 退回 L1+L2 的 RRF 排序 '
                         '(一次性进程能省约 2.7s: 权重加载 + 推理; 但头部排序会明显变差)')
    ap.add_argument('--l2-topn', type=int, default=L2_TOPN,
                    help='精排时送进 L3 的条数 (默认 %d; L3 耗时与之成正比, 20 条约 3.0s)' % L2_TOPN)
    ap.add_argument('--desc-chars', type=int, default=200, help='返回体中 description 截断长度')
    ap.add_argument('--no-expand', action='store_false', dest='expand',
                    help='关掉查询结构化与多路扩展(v3.0 默认开: {CVE,服务,攻击阶段} 信号 ≤3 路子查询)')
    ap.add_argument('--no-bm25', action='store_false', dest='use_bm25',
                    help='关掉 L2 的 BM25 第三路召回, 退回 v2.2 的余弦+TF-IDF 两路 RRF(消融/回滚用)')
    ap.add_argument('--no-l0', action='store_false', dest='use_l0',
                    help='关掉 L0 实体字典命中置顶(消融/回滚用)')
    ap.add_argument('--no-cards', action='store_false', dest='cards',
                    help='返回体不附可执行卡片(默认对 top-3 候选附 card 字段)')
    ap.add_argument('--top-cards', type=int, default=TOP_CARDS, help='附卡片的头部候选数 (默认 3)')
    ap.add_argument('--format', choices=('json', 'text'), default='json')
    ap.add_argument('--rebuild-index', action='store_true', help='强制重新编码全库 embedding')
    args = ap.parse_args()

    query = sys.stdin.read().strip() if args.query == '-' else args.query.strip()
    if not query:
        err('query 为空')
        return 2

    try:
        result = search(query, top_k=args.top_k, emb_model=args.emb_model, l1_topk=args.l1_topk,
                        rerank=args.rerank, l2_topn=args.l2_topn, desc_chars=args.desc_chars,
                        rebuild_index=args.rebuild_index, expand=args.expand, cards=args.cards,
                        top_cards=args.top_cards, use_bm25=args.use_bm25, use_l0=args.use_l0)
    except Exception as e:
        err('检索失败: %s: %s' % (type(e).__name__, e))
        return 2

    out = format_text(result) if args.format == 'text' else json.dumps(result, ensure_ascii=False, indent=1)
    sys.stdout.write(out + '\n')
    err('完成: %d 个候选, 耗时 %sms' % (len(result['candidates']), result['meta']['latency_ms']['total']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
