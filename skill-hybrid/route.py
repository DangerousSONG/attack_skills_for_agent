#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""skill-hybrid — hybrid 三路融合路由（自包含版，不 import scripts/ 下任何模块）。

设计（107 条金标 × 1607 skills 实测, 2026-11-30, 同语料对照）:
  funnel L1+L2        hit@1 44.9% / R@5 85.0% / R@20 98.1%   —— 召回下限高, 无语义路
  rag 全链路          hit@1 57.9% / R@5 86.9% / R@20 94.4%   —— 语义强, 但 L1 top-50 截断成天花板
  hybrid 固定深度40   hit@1 66.4% / R@5 96.3% / R@20 100%, CE 均耗 15.4s
  hybrid 自适应深度   hit@1 69.2% / R@5 95.3% / R@20 100%, CE 均耗 7.4s
                       —— L1 直通避免 CE 误降精确命中, 浅排避免深池干扰项上头, 更快且更准

流水线:
  L1 实体字典短路:      CVE 正则/俗名别名/工具别名精确命中置顶 (复制自 funnel skill_route.py)
  L2 三路召回 RRF 融合: TF-IDF 全库 ∪ BM25 全库 ∪ bge-m3 余弦全库, fused = Σ 1/(60+rank),
                        不做 embedding 硬截断 (修 rag 的 R@20 天花板)
  L3 cross-encoder:    bge-reranker-v2-m3 全量模型 sigmoid 校准分, **自适应深度**:
                          L1 实体命中        -> 深度 0  (精确命中无需 CE 确认, 省全部 CE 延迟)
                          L2 top1 词面强信号  -> 深度 10 (>= LOW_SIM_TAU, 沿用 funnel 标定值)
                          其余(弱信号/语义改写) -> 深度 40 (深排修头部)
  弃权闸门:             CE 运行且 top1 校准分 < TAU -> abstain=true (funnel 诚实性 × rag 校准分);
                        L1 实体命中的查询不弃权 (精确命中即信任)

自包含约定: 依赖函数全部复制在本文件与 entity_registry.json 中; scripts/ 下 funnel/rag
的后续修改不影响本方案。索引产物 (_retrieval_index.pkl / _index/) 为本文件夹私有, 已 gitignore。

用法:
  python skill-hybrid/route.py --build                      # 建索引 (pkl ~10s; embedding 缓存复用 _index/)
  python skill-hybrid/route.py "WebLogic CVE-2017-10271 反序列化" --top 5
  python skill-hybrid/route.py "SSRF 带外验证" --no-rerank   # 只跑 L1+L2, 亚秒级
  python scripts/route.py --backend hybrid "..." --top 5     # 仓库统一入口

延迟参考 (CPU, 进程常驻): 召回 ~150ms; CE 深度 10 ~4s / 深度 40 ~15s; L1 命中走 0 深度。
CLI 形态每次冷启动加载模型 ~5s, 高频调用应常驻化 (参考 scripts/router_server.py)。

依赖: numpy, scikit-learn, scipy, rank_bm25, sentence-transformers
"""
import argparse
import io
import json
import os
import pickle
import re
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# SKILL_INDEX_TAG: 语料分模式缓存索引(如 security=仅安全库 / all=全量含SF/bench),
# 两模式各占一份 pkl/_index, 切换语料不再互相触发全量重建
_TAG = os.environ.get('SKILL_INDEX_TAG', '')
INDEX_PKL = os.path.join(HERE, '_retrieval_index%s.pkl' % ('_' + _TAG if _TAG else ''))
INDEX_DIR = os.path.join(HERE, '_index%s' % ('_' + _TAG if _TAG else ''))
REGISTRY = os.path.join(HERE, 'entity_registry.json')
REGISTERED = {'attack-skill-router', 'engagement-discipline', 'java-deserialization-gadget-selector'}

EMB_MODEL = os.environ.get('SKILL_EMB_MODEL', 'BAAI/bge-m3')   # 多语言 1024 维 (语料 description 中英混排)
RERANK_MODEL = os.environ.get('SKILL_RERANK_MODEL', 'BAAI/bge-reranker-v2-m3')
K0 = 60                                  # RRF 平滑常数, 与 rag 一致
POOL = 40                                # RRF 融合候选池
CE_DEEP, CE_SHALLOW = 40, 10             # 自适应深度两档
LOW_SIM_TAU = 0.30                       # 词面强信号阈值 (沿用 funnel skill_route.py 标定)
TAU = 0.05  # 弃权阈值, eval_hybrid.py 扫描标定: 金标误弃权 1.9%, 噪声拒识 5/5
CVE_RE = re.compile(r'CVE-\d{4}-\d{4,7}', re.I)

# ---- body 片段离线索引 (第4路召回; 默认关闭, 领域无关, 纯架构扩展) ----
# 动机: golden_set_v2 误差分析(2026-12-07) 70 条 test 中 19 条为召回失败——
# 金标技能因 name+desc 无语义匹配而根本不进候选池(典型: 隧道/跳板/横移 paraphrase)。
# 本改动把技能正文切片离线编码进索引, 查询时只编码短查询句做点积, 不增加 CE 输入长度,
# 因此对查询延迟的影响是 "+候选多排几个 CE" 而非 SR 式的长文重排。
BODY_INDEX = os.environ.get('SKILL_BODY_INDEX', '') not in ('', '0', 'false')
BODY_FRAG_CHARS = int(os.environ.get('SKILL_BODY_FRAG_CHARS', '512'))   # 片段目标长度
BODY_MAX_FRAGS = int(os.environ.get('SKILL_BODY_MAX_FRAGS', '6'))       # 每条技能最多片段数
# 第4路 RRF 权重: body 通道的职责是"把 paraphrase 金标救回候选池"(进 pool 即可),
# 不负责推头部——等权会把语义近邻抬进 CE 头部造成翻牌(2026-12-07 test 误差分析:
# 5 条 Hit@1 丢失中 4 条是 off-top1 被挤到第 2 位)。降权后 recall 增益保留、头部噪音减少。
BODY_RRF_WEIGHT = float(os.environ.get('SKILL_BODY_RRF_WEIGHT', '1'))
BODY_FENCE_RE = re.compile(r'```.*?```', re.S)      # 剥代码块 (攻击技能 body 大量 payload)
BODY_INLINE_RE = re.compile(r'`[^`\n]*`')          # 剥行内代码


def err(msg):
    sys.stderr.write('[skill-hybrid] %s\n' % msg)


# ---------------------------------------------------------------- 语料
# 复制自 scripts/skill_retrieval.py::load_corpus, 改动: 增加 path 保留; 布局无关化 ——
# 仓库内语料是 <category>/<slug>/SKILL.md(两层), 部署后的扁平库是 <slug>/SKILL.md(一层),
# 两种布局都接受(len(parts)>=1), 靠 ROUTER_DIRS 显式排除路由层目录(注册 skill + 路由实现
# 变体 + 工具目录), 保证仓库内与部署后的检索语料完全一致(均为 1607 条)。
ROUTER_DIRS = REGISTERED | {'scripts', '_router', '_hybrid', 'skill-rag', 'skill-hybrid'}


def load_corpus():
    """{slug: (name, description, zh_signals, path)}"""
    env_excl = {s.strip() for s in os.environ.get('SKILL_EXCLUDE_DIRS', '').split(',') if s.strip()}
    docs = {}
    for dp, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in ('.git', '_before_tmp', 'quarantine', 'demo')
                   and d not in env_excl]
        if 'SKILL.md' not in files:
            continue
        parts = os.path.relpath(dp, ROOT).replace(os.sep, '/').split('/')
        if parts[0] in ROUTER_DIRS:
            continue
        s = io.open(os.path.join(dp, 'SKILL.md'), encoding='utf-8', errors='replace').read()
        fm = re.search(r'^---\n(.*?)\n---', s, re.S)
        if not fm:
            continue
        dm = re.search(r'^description:\s*(.+)$', fm.group(1), re.M)
        nm = re.search(r'^name:\s*(.+)$', fm.group(1), re.M)
        zm = re.search(r'^zh-signals:\s*(.+)$', fm.group(1), re.M)
        if not dm:
            continue
        slug = parts[-1]
        docs[slug] = (nm.group(1).strip() if nm else slug, dm.group(1).strip(),
                      zm.group(1).strip().strip('"').strip("'") if zm else '',
                      os.path.join(dp, 'SKILL.md'))
    return docs


def corpus_text(t):
    """检索语料 = name×3 + 英文 description + 中文信号词 (复制自 skill_retrieval.py)"""
    return '{0} {0} {0} {1} {2}'.format(t[0], t[1], t[2])


# ---------------------------------------------------------------- funnel 关键词索引 (复制自 skill_retrieval.py)
def build_index(docs):
    from scipy.sparse import hstack
    from sklearn.feature_extraction.text import TfidfVectorizer
    from rank_bm25 import BM25Okapi
    slugs = sorted(docs)
    corpus = [corpus_text(docs[s]) for s in slugs]
    vec_w = TfidfVectorizer(ngram_range=(1, 2), min_df=1)
    vec_c = TfidfVectorizer(analyzer='char_wb', ngram_range=(3, 5), min_df=1)
    X = hstack([vec_w.fit_transform(corpus), vec_c.fit_transform(corpus)]).tocsr()
    ana_w, ana_c = vec_w.build_analyzer(), vec_c.build_analyzer()
    bm25 = BM25Okapi([ana_w(c) + ana_c(c) for c in corpus])
    with open(INDEX_PKL, 'wb') as f:
        pickle.dump({'slugs': slugs, 'vec_w': vec_w, 'vec_c': vec_c, 'X': X, 'bm25': bm25}, f)
    err('关键词索引完成: %d 个 skill -> %s' % (len(slugs), INDEX_PKL))


# ---------------------------------------------------------------- L1 实体字典 (复制自 skill_route.py)
def l1_dict_match(text, slugs):
    """CVE 正则/俗名别名 + 工具别名命中, 返回 (hit_slugs, matched_entities)"""
    if not os.path.exists(REGISTRY):
        return [], []
    reg = json.load(io.open(REGISTRY, encoding='utf-8'))
    low = text.lower()
    hits, ents = [], []
    for e in reg['entities']:
        if e['type'] == 'cve':
            cve_hit = any(m.upper() == e['value'] for m in CVE_RE.findall(text))
            alias_hit = any(a.lower() in low for a in e.get('aliases', []))
            if cve_hit or alias_hit:
                hits += e['skills']
                ents.append(e['value'])
        elif e['type'] == 'tool':
            names = [e['value']] + e.get('aliases', [])
            if any(n.lower() in low for n in names):
                hits += e['skills']
                ents.append(e['value'])
    seen = set()
    uniq = [s for s in hits if not (s in seen or seen.add(s))]
    eseen = set()
    uents = [s for s in ents if not (s in eseen or eseen.add(s))]
    return [s for s in uniq if s in set(slugs)], uents


# ---------------------------------------------------------------- embedding / CE (复制自 search_skills.py)
def model_path(hub_id):
    """优先用 demo/models/ 下的本地副本, 否则回落到 hub id。"""
    local = os.path.join(ROOT, 'demo', 'models', *hub_id.split('/'))
    return local if os.path.isdir(local) else hub_id


def _emb_cache_name():
    """EMB_MODEL 可能是 hub id 或本地路径, 统一转成 Windows 安全文件名。"""
    import hashlib
    tag = re.sub(r'[^A-Za-z0-9._-]', '_', EMB_MODEL.replace('\\', '/').replace('/', '__'))
    if len(tag) > 48:
        tag = tag[:32] + '-' + hashlib.md5(EMB_MODEL.encode('utf-8')).hexdigest()[:8]
    return tag


def load_embeddings(slugs, texts, rebuild=False):
    """全库 embedding 按模型名缓存在本文件夹 _index/。"""
    from sentence_transformers import SentenceTransformer
    os.makedirs(INDEX_DIR, exist_ok=True)
    path = os.path.join(INDEX_DIR, 'l1_embs_%s.npz' % _emb_cache_name())
    model = SentenceTransformer(model_path(EMB_MODEL))
    if not rebuild and os.path.exists(path):
        z = np.load(path)
        if list(z['slugs']) == slugs:
            err('embedding 索引命中缓存: %s %s' % (EMB_MODEL, z['emb'].shape))
            return z['emb'], model
        err('embedding 索引已过期(slug 不对齐), 重新编码')
    err('编码全库 %d 条 (model=%s) ...' % (len(slugs), EMB_MODEL))
    emb = model.encode(texts, batch_size=64, normalize_embeddings=True,
                       show_progress_bar=False).astype('float32')
    np.savez_compressed(path, slugs=np.array(slugs), emb=emb)
    err('embedding 索引已写入: %s %s' % (path, emb.shape))
    return emb, model


# ---------------------------------------------------------------- body 片段离线索引
def body_fragments(md_text):
    """SKILL.md 正文 -> 散文片段列表。

    剥 frontmatter / 代码块 / 行内代码 (攻击技能 body 大量 payload, 直接编码会稀释语义),
    段落按 <=BODY_FRAG_CHARS 打包, 超长段落硬切, 每条技能最多 BODY_MAX_FRAGS 段。
    只依赖 "技能库有正文" 这一前提, 对任意领域技能库适用。
    """
    fm = re.search(r'^---\n.*?\n---\n?', md_text, re.S)
    body = md_text[fm.end():] if fm else md_text
    body = BODY_FENCE_RE.sub(' ', body)
    body = BODY_INLINE_RE.sub(' ', body)
    paras = [p.strip() for p in re.split(r'\n\s*\n', body) if p.strip()]
    frags, cur = [], ''
    for p in paras:
        p = re.sub(r'\s+', ' ', p)
        if len(p) > BODY_FRAG_CHARS:
            if cur:
                frags.append(cur)
                cur = ''
            frags.extend(p[i:i + BODY_FRAG_CHARS]
                         for i in range(0, len(p), BODY_FRAG_CHARS))
            continue
        if cur and len(cur) + len(p) + 1 > BODY_FRAG_CHARS:
            frags.append(cur)
            cur = p
        else:
            cur = (cur + ' ' + p).strip()
    if cur:
        frags.append(cur)
    return [f for f in frags if len(f) >= 20][:BODY_MAX_FRAGS]


def build_body_frags(docs):
    """docs -> (frag_texts, frag_slugs), 按 slug 排序保证缓存签名稳定。"""
    frags, frag_slugs = [], []
    for s in sorted(docs):
        try:
            text = io.open(docs[s][3], encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        for f in body_fragments(text):
            frags.append(f)
            frag_slugs.append(s)
    return frags, frag_slugs


def load_body_index(docs, enc, rebuild=False):
    """body 片段 embedding: 离线一次性编码, 缓存在 _index{tag}/body_embs_*.npz。

    缓存签名 = md5(frag_slugs + 片段文本 + 片段参数), 语料/参数变动自动重编码;
    查询期永不重建 (除非签名不匹配, 说明语料真的变了)。
    返回 (emb[n_frag, dim], frag_slugs list, slug -> row indices)。
    """
    import hashlib
    frags, frag_slugs = build_body_frags(docs)
    sig = hashlib.md5(('\n'.join(frag_slugs) + '\n@@\n' + '\n'.join(frags)
                       + '\n@@%d,%d' % (BODY_FRAG_CHARS, BODY_MAX_FRAGS)
                       ).encode('utf-8')).hexdigest()
    os.makedirs(INDEX_DIR, exist_ok=True)
    path = os.path.join(INDEX_DIR, 'body_embs_%s.npz' % _emb_cache_name())
    if not rebuild and os.path.exists(path):
        z = np.load(path)
        if str(z['sig']) == sig:
            err('body 片段索引命中缓存: %d 段 %s' % (len(z['frag_slugs']), z['emb'].shape))
            return z['emb'], list(z['frag_slugs']), _frag_rows(z['frag_slugs'])
        err('body 片段索引已过期(语料或参数变动), 重新编码')
    err('编码 body 片段 %d 段 (%d skills, model=%s) ...'
        % (len(frags), len(set(frag_slugs)), EMB_MODEL))
    emb = enc.encode(frags, batch_size=64, normalize_embeddings=True,
                     show_progress_bar=False).astype('float32')
    np.savez_compressed(path, sig=np.array(sig), frag_slugs=np.array(frag_slugs), emb=emb)
    err('body 片段索引已写入: %s %s' % (path, emb.shape))
    return emb, frag_slugs, _frag_rows(np.array(frag_slugs))


def _frag_rows(frag_slugs):
    rows = {}
    for i, s in enumerate(frag_slugs):
        rows.setdefault(str(s), []).append(i)
    return rows


def load_reranker():
    try:
        from sentence_transformers import CrossEncoder
    except ImportError:  # pragma: no cover
        from sentence_transformers.cross_encoder import CrossEncoder
    return CrossEncoder(model_path(RERANK_MODEL))


# ---------------------------------------------------------------- hybrid 流水线
class HybridRouter(object):
    """常驻态封装: 语料/关键词索引/embedding/CE 只在构造时加载一次。"""

    def __init__(self, rebuild_index=False):
        t0 = time.time()
        self.docs = load_corpus()
        self.slugs = sorted(self.docs)
        if not os.path.exists(INDEX_PKL):
            err('关键词索引不存在, 自动构建 (或先运行 route.py --build)')
            build_index(self.docs)
        with open(INDEX_PKL, 'rb') as f:
            idx = pickle.load(f)
        if idx['slugs'] != self.slugs:
            err('关键词索引 slug 不对齐, 重新 build')
            build_index(self.docs)
            with open(INDEX_PKL, 'rb') as f:
                idx = pickle.load(f)
        self.vec_w, self.vec_c, self.X, self.bm25 = (idx['vec_w'], idx['vec_c'],
                                                     idx['X'], idx['bm25'])
        l1_texts = ['%s %s' % (self.docs[s][0], self.docs[s][1]) for s in self.slugs]
        self.emb, self.enc = load_embeddings(self.slugs, l1_texts, rebuild_index)
        self.body = None                       # {'emb', 'frag_slugs', 'rows'} or None
        if BODY_INDEX:
            bemb, fslugs, rows = load_body_index(self.docs, self.enc, rebuild_index)
            self.body = {'emb': bemb, 'frag_slugs': fslugs, 'rows': rows}
            err('body 片段召回通道已启用: %d 条技能有正文片段' % len(rows))
        self._reranker = None
        self.ready_ms = (time.time() - t0) * 1000
        err('HybridRouter 就绪: %d 条语料, 一次性加载 %.0fms' % (len(self.slugs), self.ready_ms))

    @property
    def reranker(self):
        if self._reranker is None:
            err('L3 首次调用, 加载 cross-encoder %s ...' % RERANK_MODEL)
            self._reranker = load_reranker()
        return self._reranker

    @staticmethod
    def _rank_map(scores, slugs_order):
        order = np.argsort(-scores)
        return {slugs_order[i]: r + 1 for r, i in enumerate(order)}

    def route(self, query, top=5, pool=POOL, ce_depth='auto', tau=TAU,
              rerank=True, desc_chars=60):
        from scipy.sparse import hstack
        t_start = time.time()
        docs, slugs = self.docs, self.slugs

        # ---- L1: 实体字典短路
        pinned, l1_ents = l1_dict_match(query, slugs)

        # ---- L2: 三路召回 + RRF 融合
        ana_w, ana_c = self.vec_w.build_analyzer(), self.vec_c.build_analyzer()
        qv = hstack([self.vec_w.transform([query]), self.vec_c.transform([query])])
        sim_t = (qv @ self.X.T).toarray()[0]
        rm_t = self._rank_map(sim_t, slugs)
        sim_b = np.asarray(self.bm25.get_scores(ana_w(query) + ana_c(query)),
                           dtype=np.float64)
        rm_b = self._rank_map(sim_b, slugs)
        q_emb = self.enc.encode([query], normalize_embeddings=True,
                                show_progress_bar=False)
        rm_e = self._rank_map((q_emb @ self.emb.T)[0], slugs)
        # ---- L2.5: body 片段召回 (离线索引, 查询时仅短查询句编码 + 点积)
        rm_be = {}
        if self.body is not None:
            sim_frag = (q_emb @ self.body['emb'].T)[0]
            slug_best = {s: max(float(sim_frag[r]) for r in rows)
                         for s, rows in self.body['rows'].items()}
            rm_be = self._rank_map(np.array([slug_best.get(s, -1.0) for s in slugs]),
                                   slugs)
        fused = {s: (1.0 / (K0 + rm_t[s]) + 1.0 / (K0 + rm_b[s]) + 1.0 / (K0 + rm_e[s])
                     + (BODY_RRF_WEIGHT / (K0 + rm_be[s]) if rm_be else 0.0))
                 for s in slugs}
        cands = sorted(slugs, key=lambda s: -fused[s])[:pool]
        for s in pinned:
            if s in cands:
                cands.remove(s)
        cands = (pinned + cands)[:pool]
        l2_top_sim = float(sim_t.max())
        t_recall = time.time() - t_start

        # ---- L3: 自适应深度 cross-encoder 精排
        if not rerank:
            depth = 0
            why = 'disabled'
        elif ce_depth != 'auto':
            depth = ce_depth
            why = 'forced'
        elif pinned:
            depth = 0
            why = 'l1-pinned'                     # 实体精确命中, 无需 CE 确认
        elif l2_top_sim >= LOW_SIM_TAU:
            # body 通道激活时升深档: 它会把语义近邻塞进头部, 浅排深度(10)可能让
            # keyword 强候选被挤出头部队列而漏排 (2026-12-07 test 误差分析 B 类:
            # q032/q050 原 top1 跌到 11/12 位未被 CE 覆盖)。仅 body 参与头部时触发,
            # 纯 keyword 查询保持浅排延迟。
            body_in_head = bool(rm_be and any(rm_be.get(s, 10 ** 9) <= CE_SHALLOW
                                              for s in cands[:CE_SHALLOW]))
            if body_in_head:
                depth = CE_DEEP
                why = 'strong-keyword+body-channel'
            else:
                depth = CE_SHALLOW
                why = 'strong-keyword-signal'         # 词面强信号, 浅排即可
        else:
            depth = CE_DEEP
            why = 'weak-signal'                   # 弱信号/语义改写, 深排修头部

        ce_scores = {}
        t_ce = 0.0
        if depth > 0 and cands:
            t0 = time.time()
            head = cands[:depth]
            pairs = [(query, docs[s][0] + ' ' + docs[s][1]) for s in head]
            sc = self.reranker.predict(pairs, batch_size=32, show_progress_bar=False)
            order = np.argsort(-np.asarray(sc, dtype=np.float64))
            ce_scores = {head[i]: float(sc[i]) for i in range(len(head))}
            cands = [head[i] for i in order] + cands[depth:]
            t_ce = time.time() - t0

        top_cands = cands[:top]
        # L1 实体命中即信任, 不参与弃权; 其余以 CE 校准分判定
        abstain = bool(depth > 0 and not pinned and top_cands
                       and ce_scores.get(top_cands[0], 1.0) < tau)

        out = []
        for s in top_cands:
            d = docs[s]
            desc = d[1] if len(d[1]) <= desc_chars else d[1][:desc_chars] + '…'
            chan = [('tfidf', rm_t), ('bm25', rm_b), ('emb', rm_e)]
            if rm_be:
                chan.append(('body-emb', rm_be))
            routes = [name for name, rm in chan if rm.get(s, 10 ** 9) <= pool]
            if s in pinned:
                routes.insert(0, 'l1')
            out.append({'slug': s, 'name': d[0], 'description': desc, 'path': d[3],
                        'score': ce_scores.get(s, round(float(fused[s]), 6)),
                        'routes': routes})
        return {
            'backend': 'hybrid',
            'query': query,
            'abstain': abstain,
            'hit_layer': 'l1' if pinned else 'l2',
            'l1_entities': l1_ents,
            'candidates': out,
            'meta': {'n_skills': len(slugs), 'pool': pool, 'ce_depth': depth,
                     'ce_depth_reason': why, 'tau': tau, 'rerank': rerank,
                     'l2_top_sim': round(l2_top_sim, 4),
                     'low_confidence': (not pinned) and l2_top_sim < LOW_SIM_TAU,
                     'emb_model': EMB_MODEL,
                     'body_index': self.body is not None,
                     'body_rrf_weight': BODY_RRF_WEIGHT if self.body is not None else 0,
                     'recall_ms': round(1000 * t_recall, 1),
                     'ce_ms': round(1000 * t_ce, 1)},
        }


def main():
    ap = argparse.ArgumentParser(description='skill-hybrid: 三路融合路由 (自包含)')
    ap.add_argument('query', nargs='?', help='任务描述（一句话）')
    ap.add_argument('--build', action='store_true', help='构建本文件夹私有索引后退出')
    ap.add_argument('--top', type=int, default=5, help='返回条数 (默认 5)')
    ap.add_argument('--pool', type=int, default=POOL, help='RRF 融合候选池 (默认 40)')
    ap.add_argument('--ce-depth', default='auto',
                    help='CE 精排深度: auto(默认, 0/10/40 自适应) 或整数')
    ap.add_argument('--tau', type=float, default=TAU, help='弃权阈值 (默认 %.2f)' % TAU)
    ap.add_argument('--no-rerank', action='store_true', help='只跑 L1+L2, 不做 CE 精排')
    ap.add_argument('--desc-chars', type=int, default=60)
    a = ap.parse_args()
    if a.build:
        docs = load_corpus()
        build_index(docs)
        slugs = sorted(docs)
        _, enc = load_embeddings(slugs, ['%s %s' % (docs[s][0], docs[s][1]) for s in slugs])
        if BODY_INDEX:
            load_body_index(docs, enc, rebuild=True)
        return 0
    if not a.query:
        ap.error('缺少 query (或 --build)')
    depth = 'auto' if a.ce_depth == 'auto' else int(a.ce_depth)
    out = HybridRouter().route(a.query, top=a.top, pool=a.pool, ce_depth=depth,
                               tau=a.tau, rerank=not a.no_rerank, desc_chars=a.desc_chars)
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write('\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
