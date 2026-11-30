# -*- coding: utf-8 -*-
# 路由表生成器 v3.0 — 直扫仓库目录(不再依赖外部 CSV; 旧版读的是会话工作区 990 行旧快照, 已废弃)
# 输出: 本脚本所在目录的 SKILL.md (路由表) 与 reference.md (展开层)
# 注意: 本脚本不再生成 MERGES.md —— MERGES.md 已完成 20 团人工裁决(13并/7不并), 手工维护, 重跑本脚本不会覆盖它。
# v3.0 起 SKILL.md 的静态正文(frontmatter / GLOBAL RULE / R1-R7 硬规则 / 路径A·B 说明 / C51 行及协议审计
# 小节)为手工维护 —— 它们承载着 v3.0 的病灶修复(检索门禁/收益门控/终止条件/通道兜底等), 模板重生成会
# 把它们整体冲掉。故本脚本改为"拼接刷新": 定位 '## Routing table' 头与 '- **C51 ' 行两个标记, 只重写
# 其间的 C01-C50 数据行, 其余一字不动; 标记缺失时报错退出, 绝不生成残缺文档。
# 注意: 静态正文里的语料总数(如 frontmatter 的 "1569")是手维护数字, 与本次扫描不一致时脚本会打印核对提醒。
import io, os, re
from collections import OrderedDict, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 写到本脚本自己的目录: 仓库里 skill-rag/ 与 attack-skill-router/ 在合并过渡期并存,
# 哪份拷贝被跑就刷新哪份, 避免一份生成器反向覆盖另一个目录。
ROUTER_DIR = os.path.dirname(os.path.abspath(__file__))

# ---------- 数据源: 直扫仓库 ----------
DIR2REPO = {
    'tool-skills': '工具改写（本仓库 tool-skills/）',
    'Anthropic-Cybersecurity-Skills': 'mukul975/Anthropic-Cybersecurity-Skills',
    'hack-skills': 'yaklang/hack-skills',
    'Claude-Red-pentest-set': 'tmenov/Claude-Red-pentest-set',
    'pentest-ai-agents': '0xSteph/pentest-ai-agents',
    'offensive-claude': 'hypnguyen1209/offensive-claude',
    'Claude-OSINT': 'elementalsouls/Claude-OSINT',
    'ctf-skills': 'ljagiello/ctf-skills',
    'awesome-web3-security': 'gmh5225/awesome-web3-security',
    'yak-skills': 'yaklang/yak-skills',
    'awesome-ai-security': 'gmh5225/awesome-ai-security',
    'engagement-discipline': '工具改写（本仓库 原创）',
    'java-deserialization-gadget-selector': '工具改写（本仓库 原创）',
}
SKIP_DIRS = {'.git', 'scripts', 'docs', 'attack-skill-router', 'skill-rag'}  # router 不进自己的路由表
# 分类权威 = INDEX.md(50 类分组); 各源 SKILL.md 的攻击大类行写法不一(实测 83 种),
# 注册层专项则根本没有该行, 一律以 INDEX 的分组为准, 仓库遍历只补 description 与来源。
# 攻击大类 -> ATT&CK 战术(从 v1.x CSV 逐条映射统计出的众数, 一大类一主战术)
CAT2TA = {
    'C01': 'TA0043', 'C02': 'TA0043', 'C03': 'TA0043', 'C04': 'TA0043', 'C05': 'TA0043',
    'C06': 'TA0043', 'C41': 'TA0043', 'C42': 'TA0043',
    'C07': 'TA0042',
    'C08': 'TA0001', 'C09': 'TA0001', 'C10': 'TA0001', 'C11': 'TA0001', 'C12': 'TA0001',
    'C43': 'TA0001', 'C44': 'TA0001', 'C48': 'TA0001',
    'C13': 'TA0002', 'C14': 'TA0002', 'C46': 'TA0002', 'C50': 'TA0002',
    'C15': 'TA0003',
    'C16': 'TA0004', 'C17': 'TA0004', 'C18': 'TA0004',
    'C19': 'TA0005', 'C20': 'TA0005', 'C21': 'TA0005', 'C22': 'TA0005', 'C23': 'TA0005', 'C45': 'TA0005',
    'C24': 'TA0006', 'C25': 'TA0006', 'C26': 'TA0006', 'C27': 'TA0006', 'C28': 'TA0006', 'C49': 'TA0006',
    'C29': 'TA0007', 'C47': 'TA0007',
    'C30': 'TA0008', 'C31': 'TA0008', 'C32': 'TA0008',
    'C33': 'TA0009', 'C34': 'TA0009', 'C40': 'TA0009',
    'C37': 'TA0010', 'C38': 'TA0010',
    'C35': 'TA0011', 'C36': 'TA0011',
    'C39': 'TA0040',
}

def load_index():
    """解析 INDEX.md -> {slug: (code, cat_name, url, label, license)}；INDEX 是分类权威"""
    idx = io.open(os.path.join(ROOT, 'INDEX.md'), encoding='utf-8').read()
    heads = re.findall(r'^## (C\d+)\s+(.+?)（(\d+) 个）\s*$', idx, re.M)
    entry_re = re.compile(r'^- \[(.+?)\]\((.+?)\) · `(.+?)` · (.+?) — (.*)$', re.M)
    out = {}
    for code, name, _n in heads:
        sec = re.search(r'^## %s\s+%s（\d+ 个）\s*$(.*?)(?=^## |\Z)' % (code, re.escape(name)), idx, re.M | re.S)
        for m in entry_re.finditer(sec.group(1)):
            out[m.group(1)] = (code, '{0} {1}'.format(code, name), m.group(2), m.group(3), m.group(4))
    return out

def scan_repo():
    index = load_index()
    rows, in_index = [], set(index)
    for dp, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith('_')]
        if 'SKILL.md' not in files:
            continue
        slug = os.path.basename(dp)
        top = os.path.relpath(dp, ROOT).split(os.sep)[0]
        if top not in DIR2REPO:
            continue
        if slug not in index:
            print('!! 不在 INDEX.md, 已跳过(应先跑 regenerate_index.py):', slug)
            continue
        s = io.open(os.path.join(dp, 'SKILL.md'), encoding='utf-8', errors='replace').read()
        fm = re.search(r'^---\n(.*?)\n---', s, re.S)
        desc = ''
        if fm:
            dm = re.search(r'^description:\s*(.+)$', fm.group(1), re.M)
            if dm:
                desc = dm.group(1).strip().strip('"').strip("'")
        code, cat, _url, _label, _lic = index[slug]
        in_index.discard(slug)
        rows.append({
            'Skill名称': slug,
            '来源仓库': DIR2REPO[top],
            '攻击大类': cat,
            'ATT&CK映射': CAT2TA.get(code, 'TA0001'),
            '简介': desc[:250],
        })
    for slug in sorted(in_index):
        print('!! INDEX 中有但仓库缺失:', slug)
    return rows

rows = scan_repo()
cats = OrderedDict()
for r in sorted(rows, key=lambda r: r['攻击大类']):
    cats.setdefault(r['攻击大类'], []).append(r)
n_total = len(rows)
print('scanned skills:', n_total, '| categories:', len(cats))

STOP = {'the', 'a', 'an', 'and', 'or', 'of', 'to', 'for', 'in', 'on', 'with', 'is', 'are', 'tool', 'using', 'use', 'via', 'your', 'you', 'that', 'this', 'from', 'as', 'at', 'by', 'can', 'test', 'testing', 'skill', 'attack', 'exploit'}
def en_keywords(items):
    from collections import Counter
    c = Counter()
    for r in items:
        for tok in re.split(r'[^a-z0-9]+', r['Skill名称'].lower()):
            if len(tok) > 2 and tok not in STOP:
                c[tok] += 1
    return [wd for wd, _ in c.most_common(4)]

SUBTAG_RULES = [
    (u'SQL/Nosql 注入', r'sqli|sql-injection|sqlmap|bbqsql|nosql'),
    (u'XSS', r'xss'),
    (u'SSRF', r'ssrf'),
    (u'反序列化', r'deserial|ysoserial|gadget'),
    (u'文件上传/包含', r'file-upload|upload|lfi|path-traversal|rfi|liffy|lfimap'),
    (u'模板/命令注入', r'template-injection|ssti|commix|cmd-injection|injectus'),
    (u'认证与授权(JWT/会话/越权)', r'auth|jwt|session|idor|oauth|forced-browsing|403|bypass'),
    (u'请求走私/缓存', r'smuggl|cache|desync'),
    (u'XXE/XML', r'xxe|xml'),
    (u'CORS/CSRF', r'cors|csrf|xsrf'),
    (u'开放重定向', r'redirect'),
    (u'WAF 绕过', r'waf'),
    (u'CMS 专项(WordPress/Joomla/Drupal等)', r'wordpress|wp-|joomla|drupal|droopescan|typo3|magento|vbulletin|vbscan|joomlavs|juumla|dawnscanner|cmseek|cmsscan|wpscan|wpforce|wpbullet|wpintel|wpprobe'),
    (u'GraphQL', r'graphql'),
    (u'扫描/爬虫/综合', r'scan|spider|crawl|audit|recon|fuzz|vuln'),
]
SUBTAG_MIN_CAT = 40

def subroute(items):
    out = []
    used = set()
    for tag, pat in SUBTAG_RULES:
        hits = [r for r in items if re.search(pat, r['Skill名称'], re.I)]
        hits = [h for h in hits if h['Skill名称'] not in used]
        if hits:
            out.append((tag, hits))
            used.update(h['Skill名称'] for h in hits)
    rest = [r for r in items if r['Skill名称'] not in used]
    return out, rest

FORCE_PRIMARY = {
    # v2.0 补录的主流工具: 必须出现在主表
    'nuclei-template-scan', 'gobuster-dir-dns', 'ffuf-web-fuzz',
    'hydra-service-brute', 'frp-tunnel', 'chisel-tunnel', 'john-hash-crack',
    # 实测高价值专项
    'java-deserialization-gadget-selector', 'engagement-discipline',
}

METH_REPO_PRIORITY = [
    'mukul975/Anthropic-Cybersecurity-Skills',
    'yaklang/hack-skills',
    'tmenov/Claude-Red-pentest-set',
    '0xSteph/pentest-ai-agents',
    'hypnguyen1209/offensive-claude',
    'elementalsouls/Claude-OSINT',
    'ljagiello/ctf-skills',
    'gmh5225/awesome-web3-security',
    'yaklang/yak-skills',
    'gmh5225/awesome-ai-security',
]

LIB = os.environ.get('SKILL_LIB_PATH', ROOT)  # 生成文档里引用的库根目录; 默认取本仓库真实路径, 部署到别处时生成前 export SKILL_LIB_PATH=/opt/attack-skill-library

def pick_primary(items):
    meth = [r for r in items if not r['来源仓库'].startswith('工具改写')]
    tools = [r for r in items if r['来源仓库'].startswith('工具改写')]
    meth.sort(key=lambda r: METH_REPO_PRIORITY.index(r['来源仓库']) if r['来源仓库'] in METH_REPO_PRIORITY else 99)
    tools.sort(key=lambda r: r['Skill名称'])
    primary = meth[:3] + tools[:2]
    for must in FORCE_PRIMARY:  # 强制项挤掉末位非强制位, 不扩容; 多个强制项共存时逐个找非强制位替换
        hit = next((r for r in items if r['Skill名称'] == must), None)
        if hit and hit not in primary and primary:
            for i in range(len(primary) - 1, -1, -1):
                if primary[i]['Skill名称'] not in FORCE_PRIMARY:
                    primary[i] = hit
                    break
    return primary, meth, tools

def sub_lines(items):
    subs, rest = subroute(items)
    lines = []
    for tag, hits in subs:
        lead = ', '.join('`{0}`'.format(h['Skill名称']) for h in hits[:3])
        more = ' …' if len(hits) > 3 else ''
        lines.append('  - {0}（{1} 个）: {2}{3}'.format(tag, len(hits), lead, more))
    if rest:
        lines.append('  - 其他（{0} 个）: {1}'.format(len(rest), ', '.join('`{0}`'.format(r['Skill名称']) for r in rest[:3]) + (' …' if len(rest) > 3 else '')))
    return lines

# ---------- 主表 SKILL.md: 拼接刷新 C01-C50 数据行(静态正文手工维护, 见文件头注释) ----------
rows_txt = []
total_primary = 0
for cat, items in cats.items():
    primary, _meth, _tools = pick_primary(items)
    total_primary += len(primary)
    en_kw = en_keywords(items)
    trig = cat.split(' ', 1)[1].replace('与', ' / ')
    slug_list = ', '.join('`{0}`'.format(p['Skill名称']) for p in primary)
    ref = ' [sub-cats → ref]' if len(items) > SUBTAG_MIN_CAT else ''
    more = '' if len(items) > SUBTAG_MIN_CAT else ' ; {0} more, grep to expand'.format(len(items) - len(primary))
    rows_txt.append('- **{0}** ({1}){2} triggers: {3} ; {4} → {5}{6}\n'.format(cat, len(items), ref, trig, ', '.join(en_kw[:3]), slug_list, more))

path = os.path.join(ROUTER_DIR, 'SKILL.md')
text = io.open(path, encoding='utf-8').read()
head_m = re.search(r'^## Routing table \(.*$', text, re.M)
c51_m = re.search(r'^- \*\*C51 .*$', text, re.M)
if not head_m or not c51_m:
    raise SystemExit('!! %s 缺少 "## Routing table" 头或 "- **C51 " 行标记 —— '
                     'SKILL.md 静态正文为手工维护, 本脚本只拼接刷新数据行, 不生成残缺文档' % path)
# 表头行本身含类别总数(C01-C50 + C51 审计层), 属数据派生, 一并刷新
head_line = ('## Routing table ({0} categories, 5 primaries each for C01-C{1:02d}, '
             'C{2:02d} is the protocol-audit layer, one line per category)').format(
             len(cats) + 1, len(cats), len(cats) + 1)
new_text = text[:head_m.start()] + head_line + '\n\n' + ''.join(rows_txt) + text[c51_m.start():]
if str(n_total) not in text:
    print('!! 静态正文中的语料总数与本次扫描 %d 不一致, 请人工核对 frontmatter / Purpose 里的数字' % n_total)
io.open(path, 'w', encoding='utf-8', newline='\n').write(new_text)

# ---------- 展开层 reference.md: 每类全量 primary + 二级路由(全量生成, 无手工内容) ----------
ref = io.open(os.path.join(ROUTER_DIR, 'reference.md'), 'w', encoding='utf-8', newline='\n')
wr = ref.write
wr('''# attack-skill-router — 完整路由表（{0} 类 · 每类全量 primary + 二级路由）

> 本文件由 gen_router.py 生成（展开层）。主表（每类一行 top5）在 SKILL.md；全库搜索：`grep -ril <关键词> {1} --include=SKILL.md`
'''.format(len(cats), LIB))
for cat, items in cats.items():
    primary, _m, _t = pick_primary(items)
    en_kw = en_keywords(items)
    wr('\n### {0}（{1} 个）\n\n'.format(cat, len(items)))
    wr('- 触发词：{0} ｜ EN: {1}\n'.format(cat.split(' ', 1)[1].replace('与', ' / '), ', '.join(en_kw)))
    for p in primary:
        wr('- `{0}`\n'.format(p['Skill名称']))
    if len(items) > SUBTAG_MIN_CAT:
        wr('- 二级路由（本类超过 {0} 个，按子标签细分）：\n'.format(SUBTAG_MIN_CAT))
        for ln in sub_lines(items):
            wr(ln + '\n')
    else:
        wr('- 更多 {0} 个: `grep -ril -e {1} {2} --include=SKILL.md`\n'.format(len(items) - len(primary), ' -e '.join(en_kw[:2]), LIB))
ref.close()
print('router written (spliced), primary =', total_primary)
