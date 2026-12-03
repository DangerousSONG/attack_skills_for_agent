# E03：攻击域金标对比（真实业务场景）

> 状态：**已完成**（2026-12-02）| 语料 C3（1607 攻击技能）× 查询 Q3（107 金标 + 5 噪声）| 无需 LLM key
>
> **结论一句话：HY-full hit@1 69.2% / hit@5 95.3% / hit@20 100%，全面大幅领先 SF-rerank（49.5% / 71.0% / 73.8%）与 SF-dense（31.8% / 57.9% / 69.2%），且噪声 5/5 拒识；判定标准达成（领先 19.6pp ≥ 5pp）。**

## 1. 目的与假设

两个系统在我们**真实要用的攻击侧语料**上对比。HY 的已知数字（同语料 107 金标）：hit@1 69.2% / R@5 95.3% / R@20 100% / 噪声拒识 5/5。本实验给出 SF 在同一语料、同一查询、同一指标口径下的数字。

- 假设 1：HY 的 L1 实体字典（125 CVE+44 工具）在攻击域显著受益，hit@1 明显领先 SF。
- 假设 2：SF 的 bge-base-en 英文模型对中英混排金标查询处于劣势。

## 2. 数据准备

1. `common/sf_corpus_adapter.py`：把仓库攻击语料转换为 SF 格式 `data/c3_sf/`（`_metadata/index.json` + SKILL.md 布局）。语料口径与 HY 的 `load_corpus()` 完全一致：排除路由层目录（REGISTERED + scripts/_router/_hybrid/skill-rag/skill-hybrid），共 1607 条，key=slug。
2. 查询：HY 侧 `eval_hybrid.py` 已内置加载 `scripts/eval_recall.py` QUERIES；SF 侧由 `common/sf_batch_adapter.py` 读同一来源（exec 截取，保持单一事实源）。
3. GT：`eval_recall.py` 每条查询的金标 slug 列表。

## 3. 被测系统与配置

| 配置 | 说明 |
|---|---|
| HY-full | `python3 skill-hybrid/eval_hybrid.py`（现成脚本，含 τ 扫描） |
| SF-dense | C3 索引 + smoke 式配置（dense-only） |
| SF-rerank | C3 索引 + 浅排 + 深排 |

## 4. 运行步骤（评审后执行）

```bash
python3 skill-hybrid/eval_hybrid.py                      # HY 侧，结果 /tmp/cmp/
cd SF && uv run python -m skill_flow.cli build-index --config <c3_config>
# SF 批量查询 + 统一格式输出
python3 experiment/common/sf_batch_adapter.py --config <c3_config> --queries q3.jsonl --out outputs/sf_c3.jsonl
```

## 5. 指标与产出

- 主表：3 配置 × [hit@1, R@5, R@20, 噪声拒识率]（口径与 SKILL.md 已报告数字对齐）
- HY 各查询 `hit_layer` 分布（L1 短路占比）→ 量化实体字典在攻击域的贡献
- SF 的 5 条噪声查询 top1 分数（无弃权闸门，供 E06 对比参考）

## 6. 判定标准

- HY 在攻击域 hit@1 领先 SF-rerank ≥5 个百分点 → 证实"域内实体字典+三路融合"的域适配价值。
- 若 SF 反超，需逐条分析失败查询（L1 误伤 or CE 误判）。

## 7. 依赖与风险

- C3 转换必须复用 HY `load_corpus` 的目录排除逻辑，否则语料条数对不上（≠1607）则实验作废重跑。
- SF 索引建在 `experiment/E03.../outputs/`，不污染 SF 官方 outputs 目录。

---

## 8. 实施细节（执行记录）

### 8.1 语料 C3（1607 条）

```bash
SKILL_EXCLUDE_DIRS=SF,experiment,bench,SR python3 experiment/common/sf_corpus_adapter.py
# 产出: experiment/common/data/c3_sf/（attack/<slug>/SKILL.md + _metadata/index.json）
#       experiment/common/data/c3_hybrid.json
```

- 实测 **1607 条（skipped empty: 0）**，与 HY `load_corpus()` 口径一致。
- **偏差说明**：仓库现有 `SF/data/skills`（36K）、`bench/`、`experiment/`、`SR/` 等新目录不在 HY 默认排除表内，必须经 `SKILL_EXCLUDE_DIRS=SF,experiment,bench,SR` 排除才能回到 1607；HY 侧 `eval_hybrid.py` 与 `hy_batch_dump.py` 均用同一环境变量运行。未修改 `skill-hybrid/`、`SF/` 任何源文件。

### 8.2 查询 Q3 与 GT

`extract_q3.py` 用 exec 截取 `scripts/eval_recall.py` 的 QUERIES（与 `eval_hybrid.py:load_queries()` 同一做法，单一事实源）：
- `data/q3.jsonl`：107 条（q001–q107，金标全部命中语料，0 条剔除）；
- `data/gt_c3.json`：`{query_id: [裸 slug]}`；
- `data/noise_q3.jsonl`：5 条噪声（n001–n005，取自 `eval_hybrid.py` NOISE）。
- **key 归一化**：SF 结果 key 为 `attack/<slug>`，比对前用 `normalize_keys.py` 统一为裸 slug。

### 8.3 被测配置（config/ 全文）

- `config/c3_dense.json`：bge-base-en-v1.5 稠密检索，retriever top_k=1000，reranker/deep_reranker/selector/query_gen 全关。索引产出 `indices/c3_dense/`（1607 向量，dim=768）。
- `config/c3_rerank.json`：同一索引 + 浅排 `cross-encoder/ms-marco-MiniLM-L-6-v2`（input_top_k=100，max_content_chars=512）+ 深排 `BAAI/bge-reranker-v2-m3`（input_top_k=20）。
  - **偏差说明**：深排 `max_content_chars` 由默认 32000 降为 **2048**。原因：bge-reranker-v2-m3 在 sentence-transformers 下 max_length=8192，对 20 个长文档候选/查询在本机 CPU（负载 60+，无 GPU）需 >4 min/查询（107 条 >7 小时），不可行；2048 字符已覆盖绝大多数 SKILL.md 正文前段。浅排输入限定 top-100、深排 top-20 为标准漏斗（不影响 hit@20 口径）。

### 8.4 运行命令

```bash
# HY（权威数字，结果 /tmp/cmp/，已留存 outputs/hybrid_adaptive_result.json）
SKILL_EXCLUDE_DIRS=SF,experiment,bench,SR \
  /home/panjiahao/safe-range/PentestAgent/venv/bin/python skill-hybrid/eval_hybrid.py
# HY 逐查询候选转储（统一格式，供案例分析；复现 hit@1=0.6916/hit@5=0.9533/hit@20=1.0）
SKILL_EXCLUDE_DIRS=SF,experiment,bench,SR \
  /home/panjiahao/safe-range/PentestAgent/venv/bin/python \
  experiment/E03-attack-domain-goldset/hy_batch_dump.py --queries .../q3.jsonl --out outputs/hy_c3.jsonl --top-k 20
# SF 建索引 + 批量检索（cd SF && uv run python -m skill_flow.cli build-index --config ...）
cd SF && uv run python ../experiment/common/sf_batch_adapter.py --config <cfg> \
  --index-dir ../experiment/E03-attack-domain-goldset/indices/c3_dense \
  --queries ../experiment/E03-attack-domain-goldset/data/q3.jsonl \
  --out ../experiment/E03-attack-domain-goldset/outputs/<out>.jsonl --top-k 20 [--no-rerank] --variant <名>
# 指标
python3 experiment/common/metrics.py eval --gt data/gt_c3.json --results hy_c3.jsonl sf_dense_c3_norm.jsonl sf_rerank_c3_norm.jsonl --ks 1,5,20
python3 experiment/common/metrics.py abstain --pos <正样本合并> --neg <噪声合并>
```

注：HY 运行解释器为仓库 `.python-path` 指定的 `PentestAgent/venv/bin/python`（系统 python3 缺 sklearn）。

## 9. 实验结果

### 9.1 主表（C3 × Q3，n=107，hit@k=任一金标命中占比，R@k=集合召回）

| 系统 | hit@1 | hit@5 | hit@20 | R@5 | R@20 | MRR@10 | nDCG@10 | p50 延迟 |
|---|---|---|---|---|---|---|---|---|
| **HY-full** | **0.6916** | **0.9533** | **1.0000** | **0.6667** | **0.8343** | **0.7885** | **0.6892** | 35.7s |
| SF-rerank | 0.4953 | 0.7103 | 0.7383 | 0.4817 | 0.5621 | 0.5944 | 0.4914 | 63.8s |
| SF-dense | 0.3178 | 0.5794 | 0.6916 | 0.3447 | 0.5370 | 0.4224 | 0.3683 | 2.4s |

（完整表 `outputs/metrics_table.md`；逐查询 top-10 `outputs/per_query/`；HY 与 SKILL.md 已报告数字完全一致。延迟为 CPU 高负载下实测，仅供相对参考。）

### 9.2 HY hit_layer / ce_depth 分布

| 项 | 分布 | hit@1 |
|---|---|---|
| hit_layer=l1（实体字典短路） | 5/107（4.7%） | **5/5（100%）** |
| hit_layer=l2（融合+精排） | 102/107 | 67.6% |
| ce_depth_reason | weak-signal(CE40) 52 / strong-keyword(CE10) 50 / l1-pinned(CE0) 5 | — |

L1 命中的 5 条：nmap 扫描、BloodHound、NetExec、impacket、sliver/havoc C2——均为工具名直给型查询，字典精确短路且全部命中。

### 9.3 噪声拒识（5 条库外查询 top1 分数）

| 系统 | 噪声 top1 中位 | 金标 top1 中位 | AUROC | FPR@2%FNR | 拒识行为 |
|---|---|---|---|---|---|
| HY-full | 0.0022 | 0.8024 | 1.0000 | 0.0 | **5/5 主动弃权**（τ=0.05） |
| SF-rerank | 0.0037 | 0.9163 | 0.9701 | 0.4 | 无弃权机制（若加阈值 0.05 可 5/5） |
| SF-dense | 0.5325 | 0.5894 | 0.8561 | 1.0 | 无弃权机制，分数与金标近乎不可分 |

HY τ 扫描：τ=0.05 时金标误弃权 1.9%（2/107，且这 2 条 top1 本就答错）、噪声拒识 5/5（详见 `outputs/hybrid_adaptive_result.json`）。

### 9.4 案例分析（`outputs/case_analysis.md`）

- **HY hit@1 且 SF-rerank top20 全漏：21 条**；反向（SF 找到 HY top20 全漏）：**0 条**（HY R@20=100%）。
- hit@1 层面：HY 命中而 SF-rerank 未命中 30 条；SF-rerank 命中而 HY 未命中仅 9 条。
- HY 独有命中典型（q016 端口扫描/q028 域提权摸底/q032 浏览器凭据/q036 加密隧道/q012 API 限流）：SF 的 bge-base-en 英文向量对纯中文攻击语义漂移严重，top1 常落到 `pentest-expert`、`opsec-discipline` 等泛语义技能，深排也救不回召回缺失；HY 靠中文信号词三路融合+CE 深排（这 5 条均触发 ce_depth=40 weak-signal）精确命中。
- HY hit@1 漏的 9 条（如 q005 路径遍历、q035 SOCKS 代理、q033 DPAPI）：金标均在 HY top-2/3，属 CE 近邻排序抖动，非召回失败。

### 9.5 结论

假设 1、2 均成立。HY 在攻击域 hit@1 领先 SF-rerank **19.6 个百分点**（≥5pp 判定线），领先来自：(1) L2 中文信号词融合召回——SF 21 条查询 top20 颗粒无收而 HY 全部召回；(2) L1 实体字典对工具名查询 100% 精确短路（占 4.7%）；(3) L3 CE 深排把多金标 R@5 拉开 18.5pp。弃权侧：HY 校准分数对库外噪声完美可分（AUROC=1.0）并主动拒识 5/5；SF 无任何闸门，dense 分数甚至不可分（0.856），工程上无法直接上线。SF 的相对优势仅在纯 dense 延迟（2.4s vs 35.7s，高负载 CPU 口径）。综合：攻击域应使用 HY-full；SF-dense 仅适合作为低延迟粗排参考。
