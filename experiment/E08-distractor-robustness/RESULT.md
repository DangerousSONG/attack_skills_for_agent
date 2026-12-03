# E08 干扰项与近重复鲁棒性 —— 实验结果分析报告

> 分析日期：2026-12-03 | 数据基线：E01（C1 池，232 技能）| 查询集：Q1（87 条）
> 本报告基于 `outputs/` 下 8 组逐查询结果（2 池 × 4 变体，各 87/87 行完整）与配套统计文件撰写，所有关键数字均经二次核验。

## 0. 实验概览

真实技能市场中存在两类常见噪声：**干扰项**（名字相关但无用的技能）与**近重复**（同一技能被多处转载/打包）。本实验在两个语料池上量化这两类扰动对两套检索系统的影响：

| 维度 | 语料 | 规模 | 扰动方式 |
|---|---|---|---|
| A：distractor 注入 | C1'（c1p） | 233 = C1(232) + 1 | 解析任务 frontmatter 标注的 distractor 技能并注入 |
| B：近重复注入 | C1_dup（c1dup） | 237 = C1(232) + 5 | 将 GT 技能 `mesh-analysis` 原样复制 5 份（`#dup1..5`） |

被测系统四变体：**SF-dense**（SkillFlow 单路稠密检索）、**SF-rerank**（稠密 + MiniLM 浅排 + bge-reranker 深排）、**HY-norce**（三路混合召回 + RRF，无精排）、**HY-full**（三路 + RRF + CE 精排）。

假设 1：注入 distractor 后 SF 更易被语义近邻挤掉目标，HY 受影响更小。
假设 2：重复簇越大，头部被重复项占位的风险越高。

## 1. 数据完整性核验

- 8 组输出 `per_query_{c1p,c1dup}_{SF-dense,SF-rerank,HY-norce,HY-full}.jsonl` 均为 87/87 行，日志确认四个 c1dup 变体全部正常跑完（`done` 收尾）。
- distractor 解析报告：5 个标注任务共 10 个 distractor 名，仅 1 个解析成功（解析率 10%）。
- GT 匹配口径：精确 key 匹配，复制项 `mesh-analysis#dupN` ≠ 本体（该口径直接影响 §3.2 的判定）。

## 2. 维度 A：distractor 注入（C1 → C1'）

### 2.1 注入强度：按预案降级为定性分析

10 个 distractor 名中仅 `cache-policy-comparison` 在 bench 全库（272 个 SKILL.md）解析成功，其余 9 个（selenium、scrapy、web-scraping、database-migration、demand-forecasting、geospatial-utils、python-testing、time-series-analysis、temporal-signal-engineering）无对应技能，记入跳过清单。**解析率 10% < 50%，按实验预案降级为定性分析。**

更关键的是：唯一解析到的 `cache-policy-comparison` 恰好是任务 llm-prefix-cache-replay 自带 GT 技能的同一 SKILL.md——本次"注入"实质是加了一个**良性同名副本**，并非真正的语义干扰项。

### 2.2 全量 87 查询指标：几乎零扰动

| 变体 | Δhit@1 | Δhit@5 | ΔR@5 |
|---|---|---|---|
| SF-dense | +0.0000 | +0.0000 | +0.0000 |
| SF-rerank | +0.0000 | +0.0000 | +0.0000 |
| HY-norce | +0.0000 | +0.0000 | +0.0000 |
| HY-full | **+0.0115** | +0.0000 | +0.0029 |

HY-full 的 hit@1 +0.0115 来源于 3 个查询的 top1 翻转（核验确认）：pddl-airport-planning 丢失、pddl-tpp-planning 与 threejs-to-obj 获得——全部是 `pddl-skills`、`threejs` 等同名簇内部的同分重排，与注入的 distractor 无关，属于 233 技能语料下 CE 精排同分关系的自然漂移。

### 2.3 受影响任务：5 任务 × 4 变体全部无退化

5 个标注任务的 GT 最佳 rank 注入前后全部不变（4 个任务恒为 rank 1，manufacturing-fjsp-optimization 在 SF-dense 下恒为 rank 4），**hit@5 保持率 5/5 × 4 变体，Δrank 均值/中位/最差均为 0**。

个案观察（llm-prefix-cache-replay，已核验全 key）：注入的 `distractor/cache-policy-comparison` 在 4 个变体中一致插入 **rank 2**，把任务自身的 `cache-policy-comparison` 从 rank 2 挤到 rank 3；但 GT 最佳 rank（rank 1 的 `prefix-cache-replay`）与 hit@5 均不受影响。SF 与 HY 表现完全一致。

**结论：假设 1 未被证实也未被证伪。** 233 池中 1 个良性同名项的注入强度，不足以区分 SF 单路与 HY 三路+CE 的抗干扰能力。如需定论，需补充可在 bench 中解析的真实干扰技能名单重新构建 C1'。

## 3. 维度 B：近重复扰动（C1 → C1_dup）

### 3.1 合成注入：5 份完全相同复制把 SF 的 GT 本体挤出顶部

目标技能 `skillsbench/3d-scan-calc/mesh-analysis`（本体 + 5 复制）在 3d-scan-calc 查询 top-10 的占位：**4 个变体全部为 6/10**（本体 + 5 复制全进 top-10）。真正的差异在**排序**：

| 变体 | 注入后 top-6 | GT 本体最佳 rank | top1 是否失守 |
|---|---|---|---|
| SF-dense | #dup5,#dup4,#dup3,#dup2,#dup1,本体 | **1 → 6** | 是（#dup5 顶位） |
| SF-rerank | #dup5,#dup4,#dup3,#dup2,#dup1,本体 | **1 → 6** | 是（#dup5 顶位） |
| HY-norce | 本体,#dup2,#dup1,#dup4,#dup3,#dup5 | 1 → 1 | 否 |
| HY-full | 本体,#dup2,#dup1,#dup4,#dup3,#dup5 | 1 → 1 | 否 |

机制解读：

- **SF**：稠密检索对 6 份完全相同的文本打出完全相同的向量分，头部次序由 FAISS 同分内部顺序决定——本体被挤到簇尾 rank 6，5 份复制霸占 rank 1–5。rerank 级联对此无能为力（完全相同文本，重排器同样打同分）。
- **HY**：RRF 融合对三路召回的同分复制项起"倒数排名求和"的平滑作用；CE 精排对完全相同候选打同分、受召回顺序约束，本体得以守住 rank 1。

### 3.2 全量 87 查询：c1dup vs E01 基线

| 变体 | Δhit@1 | Δhit@5 | ΔR@5 | ΔMRR@10 | top1 翻转数 | hit@5 丢失 | rank 退化查询数 |
|---|---|---|---|---|---|---|---|
| SF-dense | −0.0115 | −0.0115 | −0.0115 | −0.0096 | 1 | 1 | 1 |
| SF-rerank | −0.0115 | −0.0115 | −0.0115 | −0.0096 | 1 | 1 | 1 |
| HY-norce | +0.0000 | −0.0115 | −0.0153 | +0.0027 | 3 | 1 | 2 |
| HY-full | +0.0000 | −0.0115 | −0.0163 | −0.0011 | 5 | 1 | 5 |

逐项核验结果：

- **SF 两变体的唯一直接损失**就是 3d-scan-calc：top-5 被 5 份复制占满，本体跌到 rank 6。由于 GT 精确 key 匹配（复制项 ≠ 本体），判 hit@5 丢失、top1 翻转。
- **HY 两变体唯一的 hit@5 丢失**是 reserves-at-risk-calc（GT `xlsx` 从 rank 4/5 跌到 rank 9/10），属 `xlsx` 大簇（13 个实例）内部同分重排，与合成注入无关。
- **HY 的 top1 翻转更多（3/5 个 vs SF 的 1 个），但全部来自 C1 天然重复簇**（`pddl-skills` ×2、`pdf` ×11、`xlsx` ×13、`threejs` ×2）内部的同分重排——237 技能语料下 RRF/CE 同分关系相对 232 基线发生偏移，并非注入的 mesh-analysis 复制簇所致。且多数为良性翻转（如 threejs-to-obj 反而把 GT 顶到 rank 1）；pddl 两任务的互换是非良性的，但注入前后它们本就互为 top1/top2（E01 基线已交叉）。

### 3.3 天然重复簇占位（C1 基线，无注入）

C1 中技能名重复簇共 15 个、52 个实例，最大的两个簇为 `xlsx`（13）与 `pdf`（11）。top-10 中被同簇重复项占据的位置比例：

| 变体 | 占位率 | 受影响查询数 |
|---|---|---|
| SF-dense | 25.6% (223/870) | 47/87 |
| SF-rerank | 23.0% (200/870) | 46/87 |
| HY-norce | **20.0%** (174/870) | 42/87 |
| HY-full | 23.2% (202/870) | 43/87 |

HY-norce 占位率最低，但差距不大；HY-full 的 CE 精排未进一步降低簇内占位——CE 对同文候选打同分，天然无法去重。

## 4. 合并结论

1. **维度 A（假设 1）：无法判定。** distractor 解析率仅 10%，且唯一注入项为良性同名副本；87 查询指标 Δ≈0、5 个受影响任务 Δrank 全 0、hit@5 保持率 5/5×4 变体。注入强度不足以区分两系统。
2. **维度 B（假设 2）：部分证实，HY 定性优于 SF。** 头部占位风险两系统均存在（合成簇 6/10、天然簇 20–26%），但 **top1 级风险只在 SF 出现**——合成复制直接把 GT 本体挤出顶部（rank 1→6），HY 三路 RRF + CE 在完全相同复制项下仍保住本体 rank 1。
3. **副产物发现：两系统均无去重机制。** 天然重复簇长期占据 top-10 约 1/4 的位置；若产品侧关心候选列表多样性，簇级去重 / MMR 是两系统共同的改进点。

## 5. 局限与后续建议

- 维度 A 结论缺失：需要一份能在 bench 全库解析到真实 SKILL.md 的干扰技能名单，重建 C1' 后重跑。
- 维度 B 的"复制 5 份"为极端合成扰动，向"内容近似但不完全相同"的真实转载场景外推需谨慎；可补充改写式近重复（如同源不同版本）实验。
- 指标的 top1 翻转计数对同名簇同分重排敏感，评估时建议区分"簇内良性重排"与"目标真正丢失"。
- 附注：rerank 变体延迟显著高于无精排变体（p50 相差约一个数量级），但各轮运行环境噪声较大，本实验不以延迟为判定依据。

## 6. 产物索引

| 文件 | 内容 |
|---|---|
| [per_query_c1p_*.jsonl / per_query_c1dup_*.jsonl](outputs/) | 2 池 × 4 变体逐查询结果（各 87 行） |
| [metrics_c1_baseline.md](outputs/metrics_c1_baseline.md) / [metrics_c1p.md](outputs/metrics_c1p.md) / [metrics_c1dup.md](outputs/metrics_c1dup.md) | E01 基线 / c1p / c1dup 全指标表 |
| [distractor_table.md](outputs/distractor_table.md) + [distractor_metrics.json](outputs/distractor_metrics.json) | 维度 A 注入前后对比 |
| [dup_injection.md](outputs/dup_injection.md) + [dup_injection.json](outputs/dup_injection.json) | 维度 B 合成注入 top-10 对比 |
| [dup_clusters.json](outputs/dup_clusters.json) / [cluster_occupancy.json](outputs/cluster_occupancy.json) | 天然重复簇统计与占位率 |
| [distractor_resolution.json](data/distractor_resolution.json) | distractor 解析报告（10% 解析率 + 跳过清单） |
