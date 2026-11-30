#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_cards — 从全库 SKILL.md 确定性提取「可执行卡片」, 输出 _index/cards.json。

为什么要有它(对应 DESIGN_SKILL_RAG.md 病灶#7「加载≠会用」): 检索只返回 slug + description 时,
Agent 还要把候选全文读进上下文才知道怎么动手, 且常常 3 个全读。卡片把「适用前置条件 +
命令骨架 + 验证步骤」压缩成 ~300 字符随检索结果直接返回(top-3), Agent 看卡片即可初选并
立刻获得 payload 骨架, 只有最终选定的 1 个 slug 才需要 Read 全文(分层返回, 保护 prompt
cache 前缀)。

提取规则(纯确定性, 零依赖, 可复现; 结构不规整的 SKILL.md 自动降级为 description 兜底):
    [适用]  frontmatter when-to-use(缺则 zh-signals, 再缺则 description), ≤100 字符
    [骨架]  正文前 2 个 bash/sh 类代码块的前几行命令(去注释/空行), ≤180 字符
    [验证]  标题含 verify/validat/confirm/detect/check/验证/检测 的小节首段, ≤80 字符
三段拼接后总长 ≤300 字符; 三段全空时退化为 [简介] description 截断。

用法: python scripts/build_cards.py            # 写 _index/cards.json 并打印覆盖率报告
"""
import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import search_skills as ss  # noqa: E402  (复用 load_skills 的语料口径)

FENCE_RE = re.compile(r'```([a-zA-Z0-9_-]*)\n(.*?)```', re.S)
HEAD_RE = re.compile(r'^#{2,4}\s+(.+?)\s*$', re.M)
VERIFY_HEAD = re.compile(r'verif|validat|confirm|detect|check|验证|校验|确认|检测', re.I)
CMD_LANGS = ('bash', 'sh', 'zsh', 'shell', 'console', '')
SKIP_LANGS = ('text', 'markdown', 'json', 'yaml', 'yml', 'output', 'csv', 'xml', 'html')

CAP_USE, CAP_CMD, CAP_VERIFY, CAP_TOTAL = 100, 180, 80, 300


def _cap(s, n):
    s = re.sub(r'\s+', ' ', s or '').strip()
    return s if len(s) <= n else s[:n - 1] + '…'


def _folded(fm, key):
    """frontmatter 标量提取; 支持 'key: value' 与 'key: >-' 折叠块两种写法。"""
    m = re.search(r'^%s:[ \t]*(.*)$' % re.escape(key), fm, re.M)
    if not m:
        return ''
    v = m.group(1).strip().strip('"').strip("'")
    if v not in ('>-', '>', '|', '|-'):
        return v
    out = []
    for line in fm[m.end():].split('\n')[1:]:
        if line.strip() and line.startswith((' ', '\t')):
            out.append(line.strip())
        elif line.strip():
            break
    return ' '.join(out)


def _code_blocks(body):
    """正文代码块, 命令类语言(bash/sh/...)排前; 每块只留非注释非空行。"""
    blocks = []
    for lang, code in FENCE_RE.findall(body):
        lang = (lang or '').lower()
        if lang in SKIP_LANGS:
            continue
        lines = [l.strip() for l in code.strip().splitlines()
                 if l.strip() and not l.strip().startswith('#')]
        if lines:
            blocks.append((0 if lang in CMD_LANGS else 1, lines))
    blocks.sort(key=lambda b: b[0])
    return [lines for _, lines in blocks]


def _skeleton(blocks):
    out = []
    for lines in blocks[:2]:
        out += lines[:4]
    return _cap(' ; '.join(out), CAP_CMD)


def _verify(body):
    """标题含验证/检测语义的小节: 优先节内首个代码块, 否则前两行正文。"""
    for m in HEAD_RE.finditer(body):
        if not VERIFY_HEAD.search(m.group(1)):
            continue
        seg = body[m.end():m.end() + 1200]
        nxt = HEAD_RE.search(seg)
        if nxt:
            seg = seg[:nxt.start()]
        cb = FENCE_RE.search(seg)
        if cb:
            lines = [l.strip() for l in cb.group(2).strip().splitlines() if l.strip()][:3]
            return _cap(' ; '.join(lines), CAP_VERIFY)
        lines = [l.strip(' -*') for l in seg.strip().splitlines() if l.strip()][:2]
        return _cap(' / '.join(lines), CAP_VERIFY)
    return ''


def make_card(text):
    """单个 SKILL.md 全文 -> (card 字符串, has_code, has_verify)。"""
    fm = re.search(r'^---\n(.*?)\n---', text, re.S)
    fm_text = fm.group(1) if fm else ''
    body = text[fm.end():] if fm else text
    use = _cap(_folded(fm_text, 'when-to-use') or _folded(fm_text, 'zh-signals')
               or _folded(fm_text, 'description'), CAP_USE)
    blocks = _code_blocks(body)
    skel = _skeleton(blocks)
    ver = _verify(body)
    parts = []
    if use:
        parts.append('[适用] ' + use)
    if skel:
        parts.append('[骨架] ' + skel)
    if ver:
        parts.append('[验证] ' + ver)
    card = ' | '.join(parts)
    if not card:
        card = '[简介] ' + _cap(_folded(fm_text, 'description') or body, 160)
    return _cap(card, CAP_TOTAL), bool(skel), bool(ver)


def main():
    docs = ss.load_skills()
    if not docs:
        print('未加载到任何 skill, 请在仓库根目录下运行', file=sys.stderr)
        return 2
    cards = {}
    n_code = n_ver = n_fallback = 0
    for slug in sorted(docs):
        text = io.open(docs[slug]['path'], encoding='utf-8', errors='replace').read()
        card, has_code, has_ver = make_card(text)
        cards[slug] = {'card': card, 'has_code': has_code}
        n_code += has_code
        n_ver += has_ver
        n_fallback += card.startswith('[简介]')
    os.makedirs(ss.INDEX_DIR, exist_ok=True)
    with io.open(ss.CARDS_FILE, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(cards, f, ensure_ascii=False, indent=1)
    total = len(cards)
    print('卡片已写入 %s' % ss.CARDS_FILE)
    print('覆盖率: 总数 %d | 含命令骨架 %d (%.0f%%) | 含验证步骤 %d (%.0f%%) | 简介兜底 %d (%.0f%%)'
          % (total, n_code, 100.0 * n_code / total, n_ver, 100.0 * n_ver / total,
             n_fallback, 100.0 * n_fallback / total))
    avg = sum(len(c['card']) for c in cards.values()) / total
    print('平均长度 %.0f 字符 (上限 %d)' % (avg, CAP_TOTAL))
    return 0


if __name__ == '__main__':
    sys.exit(main())
