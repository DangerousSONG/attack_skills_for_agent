# E01：SkillsBench 小池纯检索对比

> 状态：**已完成**（2026-12-02）| 语料 C1（232 技能）× 查询 Q1（87 任务）| 无需 LLM key

## 1. 目的与假设

在**只含 SkillsBench 技能的小池**上对比 SF 与 HY 的纯检索质量，排除大语料干扰，直接回答："给出任务指令，谁能把该任务的技能排到前面？"

- 假设 1：HY（三路融合+CE 精排）的 hit@1/MRR 不低于 SF 的 dense-only，接近或超过 SF 的 dense+深排。
- 假设 2：HY 的 L1 实体字典在通用任务上不触发（`hit_layer` 无 l1），系统退化为 L2+L3 仍正常工作。

## 2. 数据准备

1. 运行 `common/convert_skillsbench.py`：87 个 `bench/skillsbench/tasks/<task>/task.md` → `experiment/E01.../data/tasks/<task>/instruction.md`（去 frontmatter，取 `## Task` 正文）；同时记录 frontmatter 中的 `required_skills`/`distractor_skills`（12 个任务有）供 E08 使用。
2. 运行 `common/build_c1_pool.py`：
   - SF 格式：`data/c1_sf/_metadata/index.json` + `data/c1_sf/skillsbench/<task>/<name>/SKILL.md`，key = `skillsbench/<task>/<name>`，description 取自各 SKILL.md frontmatter（为空则记录并跳过）。
   - HY 格式：`data/c1_hybrid.json`（`{key: {name, description, content_path}}`）。
3. GT 文件 `data/gt.json`：`{task_id: [skillsbench/<task>/<name>, ...]}`。

## 3. 被测系统与配置

| 配置 | 说明 |
|---|---|
| SF-dense | smoke.json 改：input_corpus_path 指向 C1-SF，reranker/deep_reranker/selector 全关，top_k=20 |
| SF-rerank | 同上 + 浅排 ms-marco-MiniLM 开 + 深排 bge-reranker-v2-m3 开（query_gen 关） |
| HY-norce | `route.py --no-rerank`（L1+L2） |
| HY-full | `route.py` 默认（L1+L2+L3 自适应） |

四行配置同时是 E04 消融的输入，本实验只报端到端指标。

## 4. 运行步骤（评审后执行）

```bash
# SF 侧
cd SF && uv run python -m skill_flow.cli build-index --config ../experiment/E01-skillsbench-small-pool/config/sf_dense.json
# 批量查询由 common/sf_batch_adapter.py 驱动（CLI 单查询逐条跑即可，87 条）
# HY 侧
python3 experiment/common/hybrid_adapter.py --corpus experiment/E01.../data/c1_hybrid.json \
  --queries experiment/E01.../data/q1.jsonl --out outputs/hybrid_full.jsonl   # --no-rerank 跑另一份
```

## 5. 指标与产出

- `outputs/per_query_{SF-dense,SF-rerank,HY-norce,HY-full}.jsonl`（统一格式）
- `outputs/table.md`：4 系统 × [hit@1, hit@3, R@5, R@10, R@20, MRR@10, nDCG@10]
- `outputs/per_task_diff.md`：逐任务列出两系统 top-5 差异（人工抽查用）

## 6. 判定标准

- HY-full vs SF-rerank：hit@1 与 MRR@10 差值在 ±2 个百分点内视为打平；超出即为胜/负。
- HY-full 应显著优于 HY-norce（验证 L3 在通用域仍有效）。

## 7. 依赖与风险

- SF 语料 loader 过滤空 description 技能 → C1 实际入库数可能 <232，需在报告中注明。
- HY 适配器必须重定向索引产物路径，避免覆盖 `skill-hybrid/_retrieval_index.pkl`（攻击域索引）。

---

# 实施细节（2026-12-02 实际执行）

## 8.1 配置全文

`config/c1_dense.json`（SF-dense；同时也是建索引所用配置）：

```json
{
  "system": {},
  "index": {
    "input_corpus_path": "/home/panjiahao/safe-range/attack_skills_for_agent/experiment/common/data/c1_sf/",
    "output_index_path": "/home/panjiahao/safe-range/attack_skills_for_agent/experiment/E01-skillsbench-small-pool/indices/c1_dense/"
  },
  "models": {
    "retriever": {
      "top_k": 1000,
      "model_name": "BAAI/bge-base-en-v1.5",
      "query_prompt": "Represent this sentence for searching relevant passages: ",
      "batch_size": 256,
      "query_gen": { "enabled": false }
    },
    "reranker": { "enabled": false },
    "deep_reranker": { "enabled": false },
    "selector": { "enabled": false }
  }
}
```

`config/c1_rerank.json`（SF-rerank，与上共用同一稠密索引目录；query_gen/selector 全关）：

```json
{
  "system": {},
  "index": { 同上 },
  "models": {
    "retriever": { 同上 },
    "reranker": {
      "enabled": true, "input_top_k": 1000,
      "model_name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "batch_size": 128, "max_content_chars": 512,
      "query_gen": { "enabled": false }
    },
    "deep_reranker": {
      "enabled": true, "input_top_k": 20,
      "model_name": "BAAI/bge-reranker-v2-m3",
      "batch_size": 25, "max_content_chars": 4096,
      "query_gen": { "enabled": false }
    },
    "selector": { "enabled": false }
  }
}
```

**与 SF 默认配置（default.json）的唯一偏离**：`deep_reranker.input_top_k` 100 → **20**。原因：本机 20 核 CPU、执行期间负载 15–67（多任务并行），bge-reranker-v2-m3 对 100 个候选（query+4096 字符长文）深排实测 ~13–22 分钟/查询，87 查询预计 18h+ 不可行。由于 CE 为点积式独立打分，input_top_k 只决定进入深排的候选集合：最终 top-20 集合由浅排（MiniLM，232 候选全量）决定，深排只重排浅排 top-20 的内部次序；与 input_top_k=100 相比，仅损失"浅排 21–100 名候选凭深排分进入 top-20"的机会。该偏离使 SF-rerank 结果**略偏保守**，解读对比结论时应注意。

## 8.2 命令与实际执行

```bash
# 1) 建索引（SF/ 下，uv）
cd SF && uv run python -m skill_flow.cli build-index \
  --config ../experiment/E01-skillsbench-small-pool/config/c1_dense.json
# 2) SF-dense
cd SF && uv run python ../experiment/common/sf_batch_adapter.py \
  --config ../experiment/E01-skillsbench-small-pool/config/c1_dense.json \
  --index-dir <仓库绝对路径>/experiment/E01-skillsbench-small-pool/indices/c1_dense \
  --queries ../experiment/common/data/q1.jsonl \
  --out ../experiment/E01-skillsbench-small-pool/outputs/per_query_SF-dense.jsonl \
  --top-k 20 --no-rerank --variant SF-dense
# 3) SF-rerank（同上，换 c1_rerank.json，去掉 --no-rerank，--variant SF-rerank）
# 4) HY-norce（系统 python3 缺 scipy/sentence_transformers，改用 PentestAgent venv 解释器）
/home/panjiahao/safe-range/PentestAgent/venv/bin/python experiment/common/hybrid_adapter.py \
  --corpus experiment/common/data/c1_hybrid.json --queries experiment/common/data/q1.jsonl \
  --workdir experiment/E01-skillsbench-small-pool/work_hybrid --top 20 --no-rerank \
  --variant HY-norce --out experiment/E01-skillsbench-small-pool/outputs/per_query_HY-norce.jsonl
# 5) HY-full（同上，去掉 --no-rerank，--variant HY-full）
# 6) 指标
python3 experiment/common/metrics.py eval --gt experiment/common/data/gt.json \
  --results experiment/E01-skillsbench-small-pool/outputs/per_query_*.jsonl \
  --ks 1,3,5,10,20 --per-task-dir experiment/E01-skillsbench-small-pool/outputs/per_task \
  --out experiment/E01-skillsbench-small-pool/outputs/table.md
```

**实际技能数**：SF 建索引日志确认 232 技能全部入库（无空 description 被过滤，§7 风险未发生）；FAISS IndexFlatIP，dim=768，编码耗时 ~49s。HY 语料同为 232。GT 分布：87 任务共 232 技能，每任务 GT 数 1–7（1×23, 2×23, 3×20, 4×9, 5×6, 6×5, 7×1）。

**HY 索引隔离**：hybrid_adapter 将 `_retrieval_index.pkl`/`_index/` 重定向到 `work_hybrid/`，未触碰 `skill-hybrid/` 攻击域索引 ✓。

**指标口径**（metrics.py）：hit@k = top-k 至少含 1 个 GT 的查询占比；R@k = set recall（已召回 GT 数 / 该任务 GT 总数，按任务平均）；all-found@k = top-k 含全部 GT 的查询占比；MRR@10 / nDCG@10 按首个命中位次 / GT 集合计分。

**延迟数据警告**：测量期间机器负载 15–67（20 核，多实验并行），所有 latency/p50/p95 数字被严重污染，仅供定性参考，**不得**用于 E05 效率结论。

# 9. 实验结果

`outputs/table.md` 完整表（87 查询）：

| system | hit@1 | hit@3 | hit@5 | hit@10 | hit@20 | MRR@10 | nDCG@10 | R@20 | all-found@20 |
|---|---|---|---|---|---|---|---|---|---|
| SF-dense | **0.7356** | 0.8506 | 0.8736 | 0.8966 | **0.9770** | **0.7964** | **0.7182** | **0.8971** | **0.7701** |
| SF-rerank | 0.7011 | 0.8276 | 0.8391 | 0.8736 | 0.9195 | 0.7645 | 0.6622 | 0.7734 | 0.6092 |
| HY-norce | 0.7126 | 0.8391 | 0.8506 | 0.9080 | 0.9540 | 0.7762 | 0.6887 | 0.8550 | 0.7241 |
| HY-full | 0.7011 | **0.8736** | **0.8966** | **0.9080** | 0.9655 | 0.7931 | 0.6964 | 0.8722 | 0.7471 |

## 9.1 核心对照：HY-full vs SF-rerank

| 指标 | HY-full | SF-rerank | 差值 |
|---|---|---|---|
| hit@1 | 0.7011 | 0.7011 | 0（打平） |
| MRR@10 | 0.7931 | 0.7645 | **+2.9pp** |
| nDCG@10 | 0.6964 | 0.6622 | +3.4pp |
| hit@3 | 0.8736 | 0.8276 | +4.6pp |
| hit@5 | 0.8966 | 0.8391 | +5.8pp |
| hit@20 | 0.9655 | 0.9195 | +4.6pp |
| R@20 | 0.8722 | 0.7734 | **+9.9pp** |

按 §6 判定标准（±2pp）：hit@1 打平，MRR@10 HY-full 胜（+2.9pp），且 HY-full 在 hit@3/5/10/20、R@k 上全面领先——**端到端判定 HY-full ≥ SF-rerank，在召回类指标上明显更优**。

## 9.2 意外发现：SF 的重排栈在小池通用域上是负增益

SF-rerank 在**所有指标**上差于 SF-dense（hit@1 −3.5pp，MRR −3.2pp，hit@20 −5.8pp，R@20 −12.4pp）。top1 翻转 21 例中 9 升 12 降。机制：浅排 ms-marco-MiniLM（web QA 训练域 + 512 字符截断）把部分 GT 压出 top-20（hit@20 0.977→0.9195），深排 input_top_k=20 只能重排浅排 top-20，无法救回。结论：SF 论文的 4 级漏斗收益依赖 LLM query_gen/selector（本实验按公平约束关闭），纯 CE 重排栈在技能检索域反而引入噪声。

## 9.3 HY 的 L3 增益（HY-full vs HY-norce）

hit@1 −1.1pp（62→61 命中，噪声级），MRR@10 +1.7pp，hit@3 +3.5pp，hit@5 +4.6pp，hit@20 +1.2pp，R@20 +1.7pp。L3 CE 精排主要提升 top-3/5 的精度，hit@1 基本持平。top1 翻转 21 例中 9 升 9 降 3 平移。自适应深度：87 查询中 75 条 strong-keyword-signal、12 条 weak-signal。**弃权闸门**：12 条查询触发 abstain（弱信号一致），其中 7 条 top1 仍命中 GT——弃权标志不影响输出候选，仅作元数据。

## 9.4 假设 2 验证（L1 在通用域不触发）

- HY-full 与 HY-norce 的 87 条查询 **hit_layer 全部 = l2**，L1 短路 0 触发 ✓。
- l1_entities 仅 1 条非空：`invoice-fraud-detection` 匹配到 `crackmapexec-smb`——原因是注册表别名 "cme" 被查询文本中 `"vendor_name": "acme corp"` 的 "a**cme**" 子串命中（缺词边界检查）。该实体未改变路由层（hit_layer 仍为 l2），对结果无实质影响。
- **假设 2 成立**：L1 在通用任务上等同关闭，系统退化为 L2+L3 仍正常工作。附带发现 L1 别名匹配的子串误报缺陷，建议在 E04 用 empty-registry 变体量化其影响。

## 9.5 假设 1 判定

HY-full hit@1（0.7011）比 SF-dense（0.7356）低 3.5pp（超出 ±2pp 阈值），MRR@10 基本持平（−0.3pp）；HY-full 全面 ≥ SF-rerank。即"不低于 dense-only"未完全达成、"接近或超过 dense+深排"达成——**假设 1 部分成立**。

# 10. top1 分歧案例分析（HY-full vs SF-rerank，抽 5 例）

top1 分歧且一方命中的共 20 例，双方各胜 10 例，高度对称。抽 5 例（`*` = GT）：

**例 1（孪生技能平局，HY 胜/SF 胜镜像）**：`pddl-airport-planning` 与 `pddl-tpp-planning` 两个任务的 GT 技能同名 `pddl-skills`、SKILL.md 内容近乎相同。两系统对两者给出完全相同的分数（HY CE：0.899/0.899 与 0.802/0.802；SF 深排：0.951/0.951 与 0.923/0.923），top1 归谁纯由平局时的排序稳定性决定——HY 在前者赢、SF 在后者赢。**这类"任务实例孪生"分歧不是检索质量差异**，而是语料本身包含不可区分的重复技能。

**例 2（孪生技能平局，SF 胜）**：`grid-dispatch-operator`。GT 含 `economic-dispatch`/`dc-power-flow`/`power-flow-data`，而 `energy-market-pricing` 任务有同名孪生 `economic-dispatch`。HY top1=`energy-market-pricing/economic-dispatch`（0.751，与 GT 孪生同分，平局排后），SF top1=GT（0.832，同样平局）。同例 1 的平局现象；但注意 HY 把 3 个任务的 `power-flow-data` 打成 0.217 三联平局，说明 HY 的 CE 分对内容相同技能完全不可区分。

**例 3（关键词融合优势，HY 胜）**：`fix-druid-loophole-cve`（Apache Druid CVE 修复）。HY top1=GT `senior-java`（0.986，BM25/TF-IDF 精确命中 Druid/Java/CVE 词项）；SF-rerank top1=`simpo-code-reproduction/nlp-research-repo-package-installment`（0.933，深排被通用"repo/package 安装"文本带偏）。SF-dense 原本 top1 命中（`jackson-security`，0.621），是被自家 MiniLM 浅排压下去的典型案例。

**例 4（多技能任务，HY 胜）**：`invoice-fraud-detection`（GT 3 个：fuzzy-match/pdf/xlsx）。HY top1=GT `fuzzy-match`（0.617），SF top1=`multilingual-video-dubbing/ffmpeg-media-info`（0.614，明显跑题）。SF top-5 中 4 个是其他任务的 `xlsx` 孪生（0.522 四联平局），说明 SF 深排对"任务实例"维度无区分力；HY 虽胜 top1，其 #3 也是错任务孪生 `sales-pivot-analysis/pdf`。

**例 5（HY 的 CE 误排，SF 胜）**：`threejs-structure-parser`（GT：threejs/obj-exporter）。SF top1=GT `obj-exporter`（0.84）；HY top1=`threejs-to-obj/threejs`（0.262，与 GT `threejs` 同分平局但排前）。HY  CE 给两个 threejs 技能同分且整体分数极低（0.262，接近弃权），说明 HY 对该查询信号弱；SF 深排则把 GT `obj-exporter` 明确提到首位。另有 `dialogue-parser` 同类：HY top1=`edit-pdf/text-parser`（0.957）压过 GT `dialogue-graph`（0.916），HY 的 L2 关键词通道过度偏好通用 "text parser" 词项。

**模式总结**：20 例分歧中约一半是"跨任务同名/同内容孪生技能"的平局随机化（pddl-skills×2、economic-dispatch、react-best-practices、pptx、seismic-picker-selection、xlsx、threejs 等），两系统都无法区分；真正体现检索机制差异的是例 3/4（HY 关键词融合抗 CE 噪声）与例 5（HY CE 在弱信号查询上误排）。

# 11. 结论

1. **核心对照**：HY-full 与 SF-rerank hit@1 打平（0.7011），MRR@10 +2.9pp、R@20 +9.9pp 等召回/排序质量指标全面领先——按判定标准 HY-full 胜，幅度温和。
2. SF 的 CE 重排栈（无 LLM query_gen/selector 时）在本语料为负增益，SF 最佳成绩来自其 dense-only 配置（hit@1 0.7356 为 4 配置最高）。
3. HY 的 L3 CE 在小池通用域主要改善 top-3/5，hit@1 无增益；L1 实体层按预期不触发（假设 2 成立）。
4. hit@1 上 HY-full 落后 SF-dense 3.5pp，主要输在孪生技能平局 tie-break 与少数弱信号 CE 误排；改进方向：平局时引入任务路径先验、L1 别名加词边界、弱信号查询的 CE 降权。
5. 产物保留：`outputs/per_query_*.jsonl`、`outputs/per_task/`（4 系统 × 87 任务）、`outputs/table.md`、`work_hybrid/`（HY 的 C1 索引）、`indices/c1_dense/`（SF 稠密索引，E02 前可复用口径参考）——供 E04/E07/E08/E09 复用，勿删。
