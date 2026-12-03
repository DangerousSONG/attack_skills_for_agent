# E08：干扰项与近重复鲁棒性

> 状态：**已完成**（2026-12-03） | 语料 C1 变体 × Q1 两个子集 | 无需 LLM key | 前置：E01
>
> c1p 与 c1dup 两个池 × 4 变体共 8 个输出全部 87/87（`outputs/per_query_{c1p,c1dup}_*.jsonl`）；
> 维度 A 见 §7，维度 B 见 §8，合并结论见 §9。

## 1. 目的与假设

真实技能市场里充满干扰项（名字相关但无用）与近重复（同一技能多处转载）。本实验量化两种扰动对两系统的影响。

- 假设 1：注入 distractor 后，SF 单路稠密检索更易被语义近邻挤掉目标；HY 三路互补+CE 精排受影响更小。
- 假设 2：C1 天然含近重复（如 `pdf` 技能被多个任务各自打包 → task-scoped key 下互为重复），重复簇越大，头部被重复项占位的风险越高。

## 2. 实验设计

**维度 A：distractor 注入（12 个带 frontmatter 标注的任务）**
1. 适配脚本解析 12 个任务的 `distractor_skills`（如 selenium、scrapy），在 bench 全库（tasks + tasks-extra，共 272 个 SKILL.md）中按名解析对应 SKILL.md；解析不到的记录跳过清单。
2. 语料 C1' = C1 + 解析到的 distractor 技能（key 加 `distractor/` 前缀，不计入 GT）。
3. 两系统在 C1' 上重跑这 12 个任务的查询，对比注入前后 required 技能的 rank 变化。

**维度 B：近重复簇分析（不新增检索）**
1. 统计 C1 中技能名重复簇（如 `pdf` 出现在 N 个任务）及 E01 中各任务的命中是否被同簇重复项占坑。
2. 额外构造极端变体：把某一 GT 技能复制 5 份（仅 key 不同）注入语料，观察目标技能 top-5 占位情况。

## 3. 指标与产出

| 指标 | 说明 |
|---|---|
| Δrank | 注入 distractor 前后，各 required 技能最佳 rank 的变化（均值/中位数/最差） |
| hit@5 保持率 | 注入后仍保持 hit@5 的任务占比 |
| 重复簇占位率 | top-10 中被同簇重复技能占据的位置比例 |

产出：`outputs/distractor_table.md`（12 任务 × 2 系统 × Δrank/保持率）、`outputs/dup_cluster.md`。

## 4. 判定标准

- 维度 A：HY 的 hit@5 保持率 ≥ SF 且平均 Δrank 更小 → 干扰鲁棒性更优。
- 维度 B：仅报告现象与机制解释（HY 的 RRF 是否放大重复项、SF FAISS 分数是否簇内扎堆），不做胜负判定。

## 5. 依赖与风险

- distractor 技能名→SKILL.md 的解析率可能不足 100%，解析率 <50% 时维度 A 降级为定性分析并在报告中注明。
- 维度 B 的"复制 5 份"变体为合成扰动，结论外推需谨慎。

## 6. 数据构建与实际执行（可复现命令）

数据构建（已完成，产物在 `data/`）：

```bash
cd experiment/E08-distractor-robustness
python3 build_e08_data.py distractor          # C1' = C1(232) + 1 个解析到的 distractor = 233
python3 build_e08_data.py dup --dup-src skillsbench/3d-scan-calc/mesh-analysis
                                              # C1_dup = C1 + 5 份复制（#dup1..5）= 237
```

SF 稠密索引（两池共用同一构建方式；rerank 仅影响查询时，索引复用 dense 的）：

```bash
cd SF && uv run python -m skill_flow.cli build-index \
  --config ../experiment/E08-distractor-robustness/config/c1p_dense.json
cd SF && uv run python -m skill_flow.cli build-index \
  --config ../experiment/E08-distractor-robustness/config/c1dup_dense.json
```

四变体批量查询（`$E08 = experiment/E08-distractor-robustness`；c1p 池把 `c1dup` 换成 `c1p`、`work_hybrid_dup` 换成 `work_hybrid` 即可，输出名 `per_query_c1p_*`）：

```bash
# SF-dense
cd SF && uv run python ../experiment/common/sf_batch_adapter.py \
  --config ../$E08/config/c1dup_dense.json --index-dir ../$E08/indices/c1dup_dense \
  --queries ../experiment/common/data/q1.jsonl --top-k 20 --variant SF-dense \
  --out ../$E08/outputs/per_query_c1dup_SF-dense.jsonl
# SF-rerank（长任务，setsid 后台 + 日志；换 c1dup_rerank.json，--variant SF-rerank）
cd SF && setsid nohup uv run python ../experiment/common/sf_batch_adapter.py \
  --config ../$E08/config/c1dup_rerank.json --index-dir ../$E08/indices/c1dup_dense \
  --queries ../experiment/common/data/q1.jsonl --top-k 20 --variant SF-rerank \
  --out ../$E08/outputs/per_query_c1dup_SF-rerank.jsonl \
  > ../$E08/logs/c1dup_SF-rerank.log 2>&1 < /dev/null &
# HY-full / HY-norce（系统 python3 缺 scipy，必须用 PentestAgent venv；HY-norce 加 --no-rerank）
/home/panjiahao/safe-range/PentestAgent/venv/bin/python experiment/common/hybrid_adapter.py \
  --corpus $E08/data/c1dup_hybrid.json --queries experiment/common/data/q1.jsonl \
  --workdir $E08/work_hybrid_dup --top 20 --variant HY-full \
  --out $E08/outputs/per_query_c1dup_HY-full.jsonl
```

指标与分析：

```bash
python3 experiment/common/metrics.py eval --gt experiment/common/data/gt.json \
  --results $E08/outputs/per_query_c1p_*.jsonl --ks 1,3,5,10,20 --out $E08/outputs/metrics_c1p.md
python3 experiment/E08-distractor-robustness/analyze_e08.py distractor   # → outputs/distractor_table.md
python3 experiment/E08-distractor-robustness/analyze_e08.py dup          # → outputs/dup_injection.md
```

**SF 配置说明**：`config/c1p_*.json`、`config/c1dup_*.json` 与 E01 同模板（bge-base-en-v1.5 稠密 top_k=1000；rerank 版开 MiniLM 浅排 1000→bge-reranker-v2-m3 深排 top-20，`deep_reranker.input_top_k=20` 的偏离与 E01 §8.1 相同，结论略偏保守）。dense 版 `reranker.enabled=false`，无需 `--no-rerank`。

## 7. 结果：维度 A（c1p 池，distractor 注入）

**distractor 解析率 10%（1/10），按 §5 预案降级为定性分析。** 5 个 frontmatter 标注任务共 10 个 distractor 名，仅 `cache-policy-comparison` 在 bench 全库解析到 SKILL.md；其余 9 个（selenium、scrapy、web-scraping、database-migration、demand-forecasting、geospatial-utils、python-testing、time-series-analysis、temporal-signal-engineering）在 tasks/tasks-extra 中不存在对应技能，记入 `data/distractor_resolution.json` 的 skipped 清单。C1' = 233 技能（C1 232 + 1）。

**注意**：唯一解析到的 `cache-policy-comparison` 恰好是任务 llm-prefix-cache-replay 自带 GT 技能的同一 SKILL.md（bench 按名解析命中的就是它），因此本次注入实质是"同名复制项"，而非真正的语义干扰项。

全量 87 查询整体指标（E01 C1 基线 → C1'，完整表见 `outputs/distractor_table.md`、`metrics_c1p.md`）：

| 变体 | Δhit@1 | Δhit@5 | ΔR@5 |
|---|---|---|---|
| SF-dense | +0.0000 | +0.0000 | +0.0000 |
| SF-rerank | +0.0000 | +0.0000 | +0.0000 |
| HY-norce | +0.0000 | +0.0000 | +0.0000 |
| HY-full | +0.0115 | +0.0000 | +0.0029 |

5 个受影响任务的 GT 最佳 rank 全部不变（4 任务恒为 1，manufacturing-fjsp-optimization 的 SF-dense 恒为 4），hit@5 保持率 5/5 × 4 变体，Δrank 均值/中位/最差均为 0。

定性观察（llm-prefix-cache-replay 查询）：注入的 distractor 在 4 个变体中都插入 rank 2，把任务自身的 `cache-policy-comparison` 从 rank 2 挤到 rank 3，但 GT 最佳 rank（rank 1 的 `prefix-cache-replay`）与 hit@5 均不受影响。两系统表现无差异——**假设 1 未被证实也未被证伪**：注入强度（233 池中 1 个良性同名项）不足以区分 SF 单路与 HY 三路+CE 的抗干扰能力。

## 8. 结果：维度 B（c1dup 池，近重复合成扰动）

执行记录：SF-dense / HY-norce / HY-full 于 2026-12-03 上午重跑完成；SF-rerank 以 setsid 后台运行（日志 `logs/c1dup_SF-rerank.log`），当日 14:05 前 87/87 全部完成。四变体输出各 87 行。

### 8.1 合成注入：GT 技能复制 5 份（`analyze_e08.py dup` → `outputs/dup_injection.md`）

目标技能 `skillsbench/3d-scan-calc/mesh-analysis` 本体+5 复制（`#dup1..5`）在 3d-scan-calc 查询 top-10 的占位：**4 个变体全部为 6/10**（本体+5 复制全进 top-10）。差异在排序方式：

| 变体 | 注入后 top-6 | GT 本体最佳 rank（前→后） | top1 是否被复制项夺走 |
|---|---|---|---|
| SF-dense | #dup5,#dup4,#dup3,#dup2,#dup1,本体 | 1 → 6 | 是（#dup5 顶位） |
| SF-rerank | #dup5,#dup4,#dup3,#dup2,#dup1,本体 | 1 → 6 | 是（#dup5 顶位） |
| HY-norce | 本体,#dup2,#dup1,#dup4,#dup3,#dup5 | 1 → 1 | 否 |
| HY-full | 本体,#dup2,#dup1,#dup4,#dup3,#dup5 | 1 → 1 | 否 |

机制解读：SF 稠密检索对 6 份完全相同文本打出完全相同的向量分，内部排序由 FAISS 同分次序决定——本体被挤到簇尾（rank 6），5 份复制霸占头部。HY 的 RRF 融合（关键词/向量/L1 实体三路倒数排名求和）对同分复制项起到"排名取倒数后求和"的平滑作用，加上 CE 精排对完全相同候选打同分、受召回顺序约束，本体得以守住 rank 1。**假设 2 部分证实**：头部占位风险在两系统都存在（6/10），但"目标本体被挤出 top-1/顶部"的风险只在 SF 单路发生，HY 未发生。

### 8.2 全量 87 查询：c1dup vs E01 C1 基线

| 变体 | Δhit@1 | Δhit@5 | ΔR@5 | ΔMRR@10 | top1 翻转数 | hit@5 丢失 | rank 退化 |
|---|---|---|---|---|---|---|---|
| SF-dense | −0.0115 | −0.0115 | −0.0115 | −0.0096 | 1 | 1 | 1 |
| SF-rerank | −0.0115 | −0.0115 | −0.0115 | −0.0096 | 1 | 1 | 1 |
| HY-norce | +0.0000 | −0.0115 | −0.0153 | +0.0027 | 3 | 1 | 2 |
| HY-full | +0.0000 | −0.0115 | −0.0163 | −0.0011 | 5 | 1 | 5 |

**口径说明**：3d-scan-calc 的 GT 仅含 `mesh-analysis` 一个技能，但 metrics.py 的 GT 匹配按**精确 key**——复制项 `mesh-analysis#dupN` 不等于本体，因此 SF 两变体该查询 top-5 被 5 份复制占满即判 hit@5 丢失（本体跌到 rank 6）。HY 两变体唯一的 hit@5 丢失是 reserves-at-risk-calc（GT `xlsx` 从 rank 4/5 跌到 rank 9/10），属 xlsx 大簇内部同分重排，与合成注入无关。全表见 `outputs/metrics_c1dup.md`。

**top1 翻转的非注入来源**：HY 侧其余翻转（pddl-airport-planning↔pddl-tpp-planning 的 `pddl-skills` 互换、edit-pdf 的 `pdf`、financial-modeling-qa 的 `xlsx`、threejs-to-obj 的 `threejs`）全部是 C1 天然重复簇（`xlsx` 簇 13 个、`pdf` 簇 11 个、`pddl-skills`/`threejs` 簇各 2 个，见 `outputs/dup_clusters.json`）内部的同分重排——237 技能语料的 RRF/CE 同分关系相对 232 基线发生偏移所致，与注入的 mesh-analysis 复制簇无关。多数为良性（如 threejs-to-obj 的翻转反而把 GT 顶到 rank 1），pddl 两任务互换是非良性的，但注入前后它们本就互为 top1/top2（E01 基线即已交叉）。

### 8.3 天然重复簇占位（C1 基线，`outputs/cluster_occupancy.json`）

top-10 中被同簇（技能名重复簇）重复项占据的位置比例：SF-dense 25.6%（47/87 查询受影响）、SF-rerank 23.0%（46/87）、HY-norce 20.0%（42/87）、HY-full 23.2%（43/87）。HY-norce 略低于 SF-dense，但差距小；HY-full 的 CE 精排未进一步降低簇内占位（CE 对同文候选同分，无法去重）。

## 9. 合并结论

1. **distractor 维度（假设 1）**：解析率 10% 降级为定性分析；唯一注入项为良性同名副本，87 查询指标 Δ≈0、受影响任务 Δrank 全 0、hit@5 保持率 5/5×4 变体——注入强度不足，假设 1 未被证实也未被证伪。如需定论，需补充可在 bench 解析的真实干扰技能名单重新构建 C1'。
2. **近重复维度（假设 2）**：头部占位风险两系统均存在（合成簇 6/10、天然簇 20–26%）；**top1 级风险只在 SF 出现**——合成复制直接把 GT 本体挤出顶部（rank 1→6），HY 三路 RRF+CE 在完全相同复制项下仍保住本体 rank 1。按 §4 判定标准，HY 的近重复鲁棒性优于 SF（定性层面，合成扰动外推需谨慎）。
3. **副产物发现**：两系统均无去重机制，天然重复簇长期占据 top-10 约 1/4 位置；若产品侧关心列表多样性，簇级去重/MMR 是两系统共同的改进点。

## 10. 产物清单

| 文件 | 内容 |
|---|---|
| `outputs/per_query_{c1p,c1dup}_{SF-dense,SF-rerank,HY-norce,HY-full}.jsonl` | 8 个 87 查询逐条结果 |
| `outputs/metrics_c1_baseline.md` / `metrics_c1p.md` / `metrics_c1dup.md` | E01 基线 / c1p / c1dup 全指标表 |
| `outputs/distractor_table.md` + `distractor_metrics.json` | 维度 A 注入前后对比 |
| `outputs/dup_injection.md` + `dup_injection.json` | 维度 B 合成注入 top-10 对比 |
| `outputs/dup_clusters.json` / `cluster_occupancy.json` | 天然重复簇统计与 C1 基线占位率 |
| `data/distractor_resolution.json` | distractor 解析报告（10% 解析率与跳过清单） |
| `logs/c1dup_*.log` | 四变体重跑日志 |
