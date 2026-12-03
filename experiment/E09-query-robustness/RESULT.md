# E09 查询表述鲁棒性实验结果分析

> 实验目录：`experiment/E09-query-robustness`
> 语料/查询集：C1 × Q1（n=87），GT：`experiment/common/data/gt.json`
> 状态：已完成（F3 因无 OPENAI_API_KEY 按设计跳过，不影响主结论）

---

## 1. 实验概览

### 1.1 目的

真实用户输入的查询质量参差不齐：有人粘贴整页任务书，有人只写一句短语。本实验量化**查询形态变化**对两套检索系统的影响：

- **HY（混合检索）**：词面路由（TF-IDF/BM25）占比高，文档推荐"任务+信号词"写法；
- **SF（纯语义）**：稠密向量检索，文档用 LLM query_gen 改写查询。

### 1.2 查询形态（同一任务的 3 个变体 + 1 个跳过）

| 形态 | 构造规则 | 长度 min/med/max（字符） |
|---|---|---|
| F0 全文 | instruction.md 原文（复用 E01 结果） | 274 / 1114 / 9459 |
| F1 截断 | 原文前 500 字符（模拟"只看了开头"） | 274 / 500 / 500 |
| F2 首段 | `## Task` 正文第一个非标题段落（模拟"一句话需求"） | 46 / 234 / 1661 |
| F3 LLM 改写 | 需 OPENAI_API_KEY，**本次按设计跳过** | - |

构造脚本：[make_forms.py](file:///home/panjiahao/safe-range/attack_skills_for_agent/experiment/E09-query-robustness/scripts/make_forms.py)；输入数据：`data/q1_f1.jsonl`、`data/q1_f2.jsonl`（各 87 条，query_id 与 F0 对齐）。

### 1.3 被测配置与产出文件

| 配置 | F0（复用 E01） | F1 | F2 |
|---|---|---|---|
| SF-dense | `E01/outputs/per_query_SF-dense.jsonl` | `outputs/f1_SF-dense.jsonl` | `outputs/f2_SF-dense.jsonl` |
| SF-rerank | `E01/outputs/per_query_SF-rerank.jsonl` | `outputs/f1_SF-rerank.jsonl` | `outputs/f2_SF-rerank.jsonl` |
| HY-full | `E01/outputs/per_query_HY-full.jsonl` | `outputs/f1_HY-full.jsonl` | `outputs/f2_HY-full.jsonl` |

6 个结果文件均为 87 行，已逐条核对 query_id 对齐。汇总脚本：[analyze.py](file:///home/panjiahao/safe-range/attack_skills_for_agent/experiment/E09-query-robustness/scripts/analyze.py)；汇总表：[query_robustness_table.md](file:///home/panjiahao/safe-range/attack_skills_for_agent/experiment/E09-query-robustness/outputs/query_robustness_table.md)；对比图：[query_robustness.png](file:///home/panjiahao/safe-range/attack_skills_for_agent/experiment/E09-query-robustness/outputs/query_robustness.png)。

---

## 2. 核心结果

### 2.1 指标总表（hit@1 / R@5 / MRR@10，Δ 为相对 F0 的变化）

| 配置 | 形态 | hit@1 | R@5 | MRR@10 | Δhit@1 | ΔR@5 | ΔMRR@10 |
|---|---|---|---|---|---|---|---|
| SF-dense | F0 | 0.7356 | 0.6832 | 0.7964 | - | - | - |
| SF-dense | F1 | **0.7701** | 0.6688 | **0.8133** | +0.0345 | -0.0144 | +0.0169 |
| SF-dense | F2 | 0.7126 | 0.6404 | 0.7862 | -0.0230 | -0.0428 | -0.0102 |
| SF-rerank | F0 | 0.7011 | 0.6355 | 0.7645 | - | - | - |
| SF-rerank | F1 | 0.7241 | 0.6806 | 0.7971 | +0.0230 | +0.0451 | +0.0326 |
| SF-rerank | F2 | **0.7356** | 0.6635 | **0.7950** | **+0.0345** | **+0.0280** | **+0.0305** |
| HY-full | F0 | 0.7011 | 0.6767 | 0.7931 | - | - | - |
| HY-full | F1 | 0.6897 | 0.6388 | 0.7775 | -0.0114 | -0.0379 | -0.0156 |
| HY-full | F2 | 0.7011 | 0.6528 | 0.7707 | +0.0000 | -0.0239 | -0.0224 |

关键观察：

1. **F1（截断 500 字符）**：SF 两配置 hit@1 均提升（+0.023 ~ +0.034），HY-full 三项指标全面小降。去掉后半部分的格式/环境噪声对纯语义检索有利，对词面路由反而有害。
2. **F2（首段短查询）**：SF-rerank 三项指标**不衰反升**（+0.028 ~ +0.035），SF-dense 与 HY-full 均有衰减。
3. **系统间胜负易位**：F0 时 HY-full MRR@10（0.7931）高于 SF-rerank（0.7645）；F2 时 SF-rerank（0.7950）反超 HY-full（0.7707）。查询越短、越贴近真实用户输入，SF-rerank 优势越明显。

### 2.2 排序稳定性（top1 翻转率与 Spearman 相关）

| 配置 | F0→F1 top1 翻转 | F0→F2 top1 翻转 | Spearman ρ（F0 vs F2） |
|---|---|---|---|
| SF-dense | 16/87 = 18.4% | 23/87 = 26.4% | **0.8148** |
| SF-rerank | 28/87 = 32.2% | 28/87 = 32.2% | 0.6280 |
| HY-full | 28/87 = 32.2% | **40/87 = 46.0%** | **0.3977** |

关键观察：

- **HY-full 的逐任务排序在短查询下剧烈重排**：F0→F2 近一半任务（46.0%）的 top1 结果发生变化，Spearman ρ 仅 0.3977，三者最差。
- **SF-dense 排序结构最稳定**（ρ=0.8148、翻转率最低），但稳定的方向是"略变差"而非"变好"。
- SF-rerank 翻转率不低（32.2%），但其指标 Δ 几乎全为正向——它的"变"是**越短越好**的良性重排，不是失控波动。

### 2.3 稳定性对比的正确读法：mean |Δ| 会说谎

mean |Δ|（F1/F2 × 3 项指标共 6 项，越小越"稳"）：

| 配置 | mean |Δ| | 解读 |
|---|---|---|---|
| HY-full | 0.0185 | 聚合指标最稳，但是**升降相消的表象** |
| SF-dense | 0.0236 | 排序稳定（ρ=0.81），小幅衰减 |
| SF-rerank | 0.0323 | 波动最大，但方向几乎全为正 |

HY-full 聚合 |Δ| 最小，但结合 §2.2 的 46% 翻转率和 ρ=0.398 可知：它只是**对错任务恰好互相抵消**。逐任务看，HY-full 在短查询下并不稳定。

### 2.4 逐任务拆解（本次补充分析，基于 per-query 原始文件）

**F0→F2 hit@1 逐任务得失（n=87）：**

| 配置 | 丢失（F0 中 F2 丢） | 新命中（F0 丢 F2 中） | 净变化 |
|---|---|---|---|
| SF-dense | 5 | 3 | -2 |
| SF-rerank | 6 | 9 | **+3** |
| HY-full | 11 | 11 | **0**（大进大出） |

- HY-full 的 hit@1 持平（+0.0000）是 11 个任务丢失、11 个任务新命中的对冲结果，涉及约 1/4 的任务集——对单个用户而言体验是"不可预测的洗牌"。
- HY-full F0→F2 丢失的任务例：`energy-market-pricing`、`financial-modeling-qa`、`fix-build-agentops`、`fix-build-google-auto`、`fix-druid-loophole-cve`；新命中例：`court-form-filling`、`dapt-intrusion-detection`、`edit-pdf`、`exceltable-in-ppt` 等。

**F0→F2 per-task MRR Δ 分布（恶化/改善/不变）：**

| 配置 | 恶化 | 改善 | 不变 |
|---|---|---|---|
| SF-dense | 10 | 6 | 71 |
| SF-rerank | 6 | 12 | 69 |
| HY-full | 12 | 14 | 61 |

SF-rerank 是唯一"改善数 > 恶化数"且恶化数最少的配置；HY-full 变动面最大（26/87 任务发生变化）。

**F2 形态下 SF-rerank vs HY-full hit@1 头对头（n=87）：**

| 双中 | 仅 SF-rerank 中 | 仅 HY-full 中 | 双失 |
|---|---|---|---|
| 52 | **12** | 9 | 14 |

（F0 形态下为 51 / 10 / 10 / 16，两者打平。）短查询形态下 SF-rerank 取得净优势。

---

## 3. 对实验假设的验证

**假设 1：全文指令含大量噪声，截断/提炼后两系统都应受益，只是幅度不同。**
→ **证伪。** F1 截断仅 SF 两配置受益（hit@1 +0.023 ~ +0.034），HY-full 反而全面小降；F2 下只有 SF-rerank 一致提升，HY-full 与 SF-dense 均有衰减。"去噪即受益"不成立，**方向取决于检索路线**：词面路由依赖全文的信号词密度，截掉后半段等于抽掉它的匹配材料。

**假设 2：HY 因词面路由对"信号词是否出现"更敏感，SF 纯语义对改写更鲁棒。**
→ **支持。** F2 短查询下：

- HY-full：MRR@10 -0.0224，top1 翻转率 46.0%，Spearman ρ 0.398——三项稳定性证据全部为三者最差；
- SF-rerank：hit@1 +0.0345、R@5 +0.0280、MRR@10 +0.0305——不衰反升，且在 F2 形态取得三者最优的 hit@1（0.7356）与 MRR@10（0.7950）。

---

## 4. 结论与建议

1. **纯语义 + 重排（SF-rerank）是对查询写法变化最鲁棒的路线**，且在短查询这一最贴近真实用户输入的形态下绝对性能最优。面向真实用户（短查询为主）的场景应优先选 SF-rerank。
2. **HY-full 的"聚合指标稳定"是假象**：短查询下逐任务排序剧烈重排（46% 翻转、ρ=0.398），单个用户会感知到结果不可预测。若使用 HY，应在查询侧做改写/提炼（如 LLM query_gen）以稳定其词面路由。
3. **SF-dense 排序最稳但略有衰减**，适合作为"行为可预期"的保守基线；要榨取短查询性能需加重排。
4. **截断≠提炼**：F1（机械截断 500 字符）对 SF 有利、对 HY 有害，说明查询预处理的收益与检索路线强耦合，不能脱离系统谈"查询清洗"。

### 局限性

- F3（LLM 改写形态）因无 OPENAI_API_KEY 未跑，"SF 用 query_gen 改写"这一文档推荐路径未直接验证；补上后可进一步检验 HY 经改写后的稳定性是否追平 SF。
- 截断点（500 字符/首段）为启发式规则，已在 §1.2 注明构造方式，可复现。
- 单一语料（C1 × Q1，n=87），结论外推到更大规模技能库前建议在更多语料上复验。
