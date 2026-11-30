# -*- coding: utf-8 -*-
"""skill-hybrid 部署脚本：注册层(3 skill, 路由槽位用 hybrid 实现) + 文件库(扁平化) + hybrid 路由工具

与 scripts/deploy.py 的差异(其余语义一致, 幂等/覆盖复制/--dry-run/--clean 同):
  - 注册层 attack-skill-router 槽位部署的是 skill-hybrid/SKILL.md(hybrid 三路融合路由文档),
    而不是 attack-skill-router/ 目录(funnel/static 实现) —— 两个实现共用一个注册名, 部署哪个用哪个
  - 文件库排除 skill-hybrid 自身(它是路由实现, 不是攻击 skill)
  - 路由工具部署到 <library>/_hybrid/(route.py/server.py/server.sh/entity_registry.json),
    预建索引产物(_retrieval_index.pkl / _index/*.npz)存在则一并带上, 目标机免重建
  - HTTP 服务的两个模型(bge-m3 + reranker, 约 4.5G)不随库部署: 服务约定跑在宿主,
    模型由宿主 demo/models/ 提供, 容器内 Agent 只需能发 HTTP(见 SKILL.md 路径 A)

用法:
  python skill-hybrid/deploy.py                 # 实际部署(默认 /root/.claude/skills + /home/panjiahao/safe-range/attack-skill-library)
  python skill-hybrid/deploy.py --dry-run       # 只打印计划不动盘
  python skill-hybrid/deploy.py --skills-dir X --library-dir Y   # 自定义目标路径(本地调试)
"""
import os, sys, shutil, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REGISTERED = ['attack-skill-router', 'engagement-discipline', 'java-deserialization-gadget-selector']
# 路由槽位实现: (仓库内目录, 注册槽位名)。本脚本固定为 hybrid 实现
ROUTER_IMPL = ('skill-hybrid', 'attack-skill-router')
# 库根索引: (仓库内路径, 库内文件名)，存在才拷
ROOT_FILES = [('INDEX.md', 'INDEX.md'), ('attack-skill-router/MERGES.md', 'MERGES.md')]
# hybrid 路由工具: 随库部署到 _hybrid/; eval_hybrid.py 是开发期评测工具, 不部署
HYBRID_FILES = ['route.py', 'server.py', 'server.sh', 'entity_registry.json']
# 索引产物(预建则带上, 目标机免 rebuild): (源, 目标相对路径)
HYBRID_ARTIFACTS = [('_retrieval_index.pkl', '_retrieval_index.pkl'),
                    ('_index/l1_embs_BAAI__bge-m3.npz', '_index/l1_embs_BAAI__bge-m3.npz')]

def find_skills(base, exclude=()):
    """返回 {slug: abs_dir}，校验重名；exclude=要跳过的顶层目录名"""
    out, dup = {}, []
    for dp, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d not in exclude]
        if 'SKILL.md' not in files:
            continue
        rel = os.path.relpath(dp, base)
        if rel.startswith('.git') or 'quarantine' in rel.split(os.sep):
            continue
        slug = os.path.basename(dp)
        if slug in out:
            dup.append(slug)
        out[slug] = dp
    return out, dup

def copy_skill(src, dst):
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns('__pycache__', '.git'))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--skills-dir', default='/root/.claude/skills', help='注册层目标目录')
    ap.add_argument('--library-dir', default='/home/panjiahao/safe-range/attack-skill-library',
                    help='文件库目标目录(本机无 root, 不用默认的 /opt; 服务端 --lib-prefix 仍按 '
                         '/opt/attack-skill-library 改写时, 建个软链即可: '
                         'sudo ln -sfn <本目录> /opt/attack-skill-library)')
    ap.add_argument('--dry-run', action='store_true', help='只打印计划')
    ap.add_argument('--clean', action='store_true', help='部署前清空目标目录(危险,仅限重建)')
    ap.add_argument('--exclude-dirs', default='',
                    help='逗号分隔的顶层目录不进文件库, 如 "extra-skill" 即回退原996底座(默认全量)')
    a = ap.parse_args()

    exclude = {s.strip() for s in a.exclude_dirs.split(',') if s.strip()}
    exclude.add('skill-hybrid')          # 路由实现自身不进文件库
    skills, dup = find_skills(ROOT, exclude)
    if exclude - {'skill-hybrid'}:
        print('排除目录:', sorted(exclude - {'skill-hybrid'}))
    if dup:
        print('!! slug 重名, 拒绝部署:', dup); sys.exit(1)
    for r in ('engagement-discipline', 'java-deserialization-gadget-selector'):
        if r not in skills:
            print('!! 注册层 skill 在仓库中不存在:', r); sys.exit(1)
    router_md = os.path.join(HERE, 'SKILL.md')
    if not os.path.exists(router_md):
        print('!! 路由实现缺失:', router_md); sys.exit(1)

    lib = {s: p for s, p in skills.items() if s not in REGISTERED}
    plan = []
    # 注册层: 路由槽位只拷 SKILL.md(工具在 _hybrid/), 其余两个整目录拷
    plan.append((router_md, os.path.join(a.skills_dir, ROUTER_IMPL[1], 'SKILL.md'),
                 '注册层(hybrid路由)'))
    for r in ('engagement-discipline', 'java-deserialization-gadget-selector'):
        plan.append((skills[r], os.path.join(a.skills_dir, r), '注册层'))
    for s, p in sorted(lib.items()):
        plan.append((p, os.path.join(a.library_dir, s), '文件库'))
    for f_src, f_dst in ROOT_FILES:
        fp = os.path.join(ROOT, f_src)
        if os.path.exists(fp):
            plan.append((fp, os.path.join(a.library_dir, f_dst), '库根索引'))
    for f in HYBRID_FILES:
        fp = os.path.join(HERE, f)
        if os.path.exists(fp):
            plan.append((fp, os.path.join(a.library_dir, '_hybrid', f), 'hybrid路由工具'))
    for f_src, f_dst in HYBRID_ARTIFACTS:
        fp = os.path.join(HERE, f_src)
        if os.path.exists(fp):
            plan.append((fp, os.path.join(a.library_dir, '_hybrid', f_dst), 'hybrid索引'))

    print('注册层 %d 个(路由槽位=hybrid实现), 文件库 %d 个' % (len(REGISTERED), len(lib)))
    if a.dry_run:
        for src, dst, kind in plan[:8]:
            print('  [%s] %s -> %s' % (kind, os.path.relpath(src, ROOT), dst))
        print('  ... 共 %d 项' % len(plan))
        return

    if a.clean:
        for d in (a.skills_dir, a.library_dir):
            if os.path.exists(d):
                shutil.rmtree(d)
    for src, dst, kind in plan:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.isdir(src):
            copy_skill(src, dst)
        else:
            shutil.copy2(src, dst)
    print('部署完成 -> %s (注册层) + %s (文件库)' % (a.skills_dir, a.library_dir))
    print('路由工具: %s' % os.path.join(a.library_dir, '_hybrid'))
    print('提示: hybrid HTTP 服务跑在宿主(模型在宿主 demo/models/):')
    print('  bash %s start   (默认 127.0.0.1:8788, 容器经 docker 网桥网关访问)'
          % os.path.join(a.library_dir, '_hybrid', 'server.sh'))
    print('  宿主侧需软链或拷贝 _hybrid 回仓库 skill-hybrid/ 以获得相对路径语料,')
    print('  或直接在仓库内 bash skill-hybrid/server.sh start 起服务后再部署库。')

if __name__ == '__main__':
    main()
