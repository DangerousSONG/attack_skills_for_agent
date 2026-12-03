# E02：36K 大池论文设定对比（头条实验）

> 状态：待评审 | 语料 C2（36K+232 注入）× 查询 Q1（87 任务）| 主赛道无需 LLM key | **复现论文设定，是本轮最核心的对比**

## 1. 目的与假设

完全按 SkillFlow 论文的评测设定：检索池 = 36K skillsmp 官方语料 + 任务级注入 GT 技能（key = `skillsbench/<task>/<name>`），87 个任务指令为查询。回答："在真实大规模技能市场上，谁的检索质量更高？"

- 假设 1：SF stage-1（dense top1000）在大池上召回受嵌入硬截断限制；HY 的三路全库 RRF 无截断，R@20/R@100 更高。
- 假设 2：HY 的 CE 精排（深度 40 上限）在大池头部质量（hit@1/MRR）上与 SF 四级漏斗（不开 LLM 档）相当或更优。

## 2. 数据准备

1. SF 侧 GT 注入由其 harness 原生完成：`skill_flow/eval/utils/ground_truth.py::load_ground_truth` 读 `tasks/<task>/instruction.md` + `environment/skills/`，自动注入索引。因此先用 `common/convert_skillsbench.py` 生成 `SF/integration/skillsbench/tasks/`（instruction.md + environment/skills 软链到 bench）。
2. HY 侧：`common/hybrid_adapter.py` 加载 `SF/data/skills/_metadata/index.json`（35866 条 name+description，content 取 SKILL.md 全文供 CE）+ 注入与 SF 完全相同的 232 条 GT。
3. 前置（最慢一步，先后台跑）：
   - SF：`uv run python -m skill_flow.cli build-index --config skill_flow/config/default_eval.json`（36K，bge-base，CPU）
   - HY：适配器首次加载时自动构建 TF-IDF/BM25/bge-m3 索引（36K 条 embedding 一次性计算，缓存在实验目录下）

## 3. 被测系统与配置

| 配置 | 说明 |
|---|---|
| SF-dense | `scripts/run-retriever-experiment.py` + RetrieverExperimentConfig（dense bge-base top_k=1000；可附 bm25 行作参考） |
| SF-rerank | `skill_flow.eval.runner.run_evaluation`：dense → 浅排 → 深排（query_gen/selector 关） |
| SF-full（可选 LLM 赛道） | 上者 + query_gen gpt-4o-mini + selector，完整论文 4 级 |
| HY-full | 适配器默认（L1+L2+L3，pool=40，CE 深度自适应） |

## 4. 运行步骤（评审后执行）

```bash
cd SF
uv run python scripts/run-retriever-experiment.py --config ../experiment/E02.../config/sf_retriever_36k.json
# SF-rerank 走 eval runner（编写 15 行驱动脚本调 run_evaluation，配置指向上述索引）
python3 experiment/common/hybrid_adapter.py --corpus c2 --queries data/q1.jsonl --top 100 --out outputs/hybrid_36k.jsonl
```

## 5. 指标与产出

- 主表：SF-dense / SF-rerank / (SF-full) / HY-full × [hit@1, hit@5, R@5, R@10, R@20, R@100, MRR@10]
- HY 的 R@100 说明：CE 精排深度 ≤40，40 名以后按 RRF 序——在表格脚注注明。
- 逐任务 per-query JSON + 头部差异案例 5 条（两边 top1 不同且一方命中）。

## 6. 判定标准

- 头条结论以 R@20 / hit@1 / MRR@10 三个指标为准：HY 两项以上不劣于 SF-rerank 即视为达成"大规模语料下更优或持平"。
- 若 SF-full（LLM 赛道）显著反超，单独记录为"LLM 查询生成带来的增益"，不与 no-LLM 赛道混比。

## 7. 依赖与风险

- CPU 上 36K 建索引是全部实验中最慢的前置步骤（两侧各一次），安排后台/过夜执行。
- HY 的 bge-m3 对 36K 全文 CE 不可行——CE 只吃 name+description+content 前 N 字符，与 HY 现行实现一致，不做特殊处理。
- SF harness 对 instruction.md 缺失的任务会 skip，转换后需核对 evaluable=87。

---

# 8. 实施细节（2026-12-03 实际执行）

## 8.1 语料与索引（均已预建，本实验复用）

- 查询：`experiment/common/data/q1.jsonl`（87 条 SkillsBench 指令，字段 query_id/query）。
- GT：`experiment/common/data/gt.json`（87 任务共 232 个 GT，key 形如 `skillsbench/<task>/<name>`，每任务 1–7 个）。
- HY 语料：`experiment/common/data/c2_hybrid.json`（36098 条 = 35866 skillsmp + 232 GT），索引已预建于 `work_hybrid_c2/`（`_retrieval_index.pkl` 384MB + `_index/l1_embs_BAAI__bge-m3.npz` 127MB，slug 对齐校验通过则复用，不重建）。
- SF 语料：36K 稠密索引已预建于 `SF/outputs/indices/`（35866 条，bge-base-en-v1.5，FAISS IndexFlatIP dim=768）；232 条 GT 由 `common/sf_batch_adapter.py --inject experiment/common/data/c1_hybrid.json` 在评测进程内动态注入（等价 SF 官方 harness 的 augment），注入日志 `[sf-adapter] injected 232 GT skills`。

## 8.2 被测配置（4 变体）

| 变体 | 配置 | 说明 |
|---|---|---|
| SF-dense | `config/c2_dense.json` + `--no-rerank` | 纯稠密 bge-base top_k=1000 → 直接取 top-100 输出 |
| SF-rerank | `config/c2_rerank.json` | dense top-1000 → 浅排 MiniLM（input_top_k=1000, 512 字符）→ 深排 bge-reranker-v2-m3（**input_top_k=20**, 4096 字符）→ top-100 输出 |
| HY-norce | `hybrid_adapter --no-rerank --top 100 --pool 100` | L1+L2 三路 RRF（池 100），无 CE |
| HY-full | `hybrid_adapter --top 100 --pool 100` | L1+L2+L3 自适应 CE（τ=0.05，深度 10/40 两档自适应） |

**配置要点（与 E01 一致的偏离）**：`deep_reranker.input_top_k=20`（非论文默认 100），原因同 E01 §8.1——CPU 上 input_top_k=100 深排 ~13–22 分钟/查询不可行；CE 点积式独立打分，该截断只影响"浅排 21–100 名凭深排分进入 top-20"的机会，结果略偏保守。

**SF-rerank 的 R@k>k_max 口径（重要）**：SF 链路中深排先把候选截到 input_top_k=20 再重排，`SkillFlow.search(top_k=100)` 最终只返回深排后的 20 条（依据 `reranker.py::rerank` 截断逻辑：候选先 `[:input_top_k]` 再 `[:top_k]`；正式运行首行产出后已/待复核行数）。因此 SF-rerank 的 hit@100/R@100 等同 hit@20/R@20，与 SF-dense/HY 的"真 100 条"口径不同；解读 R@100 时以 SF-dense 为 SF 侧代表，SF-rerank 只看 ≤20 的档位。

**HY 的 R@100 口径**：HY pool=100 输出完整 100 条，但 CE 精排深度 ≤40（自适应两档 10/40），40 名以后按 RRF 融合序排列。

## 8.3 运行命令

统一包装脚本 `scripts/run.sh <variant> [queries] [out] [log]`（内部前置 `OMP_NUM_THREADS=4 MKL_NUM_THREADS=4`，默认全量 q1 + E02 outputs/logs 路径）：

```bash
E02=experiment/E02-skillsbench-36k-paper-setup
# SF-dense（实际等价命令）
cd SF && OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 uv run python ../experiment/common/sf_batch_adapter.py \
  --config ../$E02/config/c2_dense.json --index-dir /home/panjiahao/safe-range/attack_skills_for_agent/SF/outputs/indices \
  --queries ../experiment/common/data/q1.jsonl --out ../$E02/outputs/per_query_SF-dense.jsonl \
  --top-k 100 --no-rerank --inject ../experiment/common/data/c1_hybrid.json --variant SF-dense
# SF-rerank：换 config/c2_rerank.json、去掉 --no-rerank、--variant SF-rerank
# HY-norce
/home/panjiahao/safe-range/PentestAgent/venv/bin/python experiment/common/hybrid_adapter.py \
  --corpus experiment/common/data/c2_hybrid.json --queries experiment/common/data/q1.jsonl \
  --workdir $E02/work_hybrid_c2 --top 100 --pool 100 --no-rerank \
  --variant HY-norce --out $E02/outputs/per_query_HY-norce.jsonl
# HY-full：去掉 --no-rerank、--variant HY-full
# 指标
python3 experiment/common/metrics.py eval --gt experiment/common/data/gt.json \
  --results $E02/outputs/per_query_*.jsonl --ks 1,3,5,10,20,100 \
  --per-task-dir $E02/outputs/per_task --out $E02/outputs/table.md
```

## 8.4 冒烟结论（2026-12-03，q1 前 2 条）

- **HY 索引复用成功**：日志 `embedding 索引命中缓存: BAAI/bge-m3 (36098, 1024)`、`HybridRouter 就绪: 36098 条语料`，未触发重建 ✓。
- **SF GT 注入成功**：两侧日志 `injected 232 GT skills` ✓。
- **输出格式正确**：两变体均输出 100 条/查询，`results[].key` 含 `skillsbench/<task>/<name>` 前缀；冒烟 2 条查询 GT 全部命中（SF-dense：rank 1 与 rank 1/2/3；HY-norce：rank 1）。
- SF-rerank 冒烟完成模型加载/注入/索引挂载后终止（为正式运行让出 CPU），其"最终输出 20 条"的结论依据代码路径（见 §8.2 口径说明），待正式运行首行产出后复核。
- 负载背景：执行期间机器 load ~48（20 核，E06/E08/E09 等 4 个重负载进程并行），所有 latency 数字仅供定性参考。

## 8.5 正式运行（2026-12-03 07:36 启动，setsid 后台，日志在 `logs/`）

| 变体 | PID（包装/实际） | 日志 | 启动时状态 | 预计时长 |
|---|---|---|---|---|
| SF-dense | 3220431 / 3220440 | `logs/SF-dense.log` | injected 232 ✓ ready ✓ | <1h |
| SF-rerank | 3220432 / 3220441 | `logs/SF-rerank.log` | injected 232 ✓ ready ✓ | 8–9h |
| HY-full | 3220433 | `logs/HY-full.log` | 索引命中缓存 ✓ 36098 条 ✓ | 3–6h |
| HY-norce | 3220434 | `logs/HY-norce.log` | 索引命中缓存 ✓ 36098 条 ✓ | ~2h |

启动时机器 load ~52（20 核，另有 E06/E08/E09 共 4 个重负载进程 + 2 个冒烟收尾进程）。

# 9. 实验结果（进行中，先填已完成变体）

## 9.0 进度快照（2026-12-03 13:15 更新）

| 变体 | PID | 进度 | 状态 |
|---|---|---|---|
| SF-dense | 3220440 | **87/87 完成** | ✅ |
| HY-norce | 3220434 | **87/87 完成** | ✅ |
| HY-full | 3220433 | **87/87 完成** | ✅ |
| SF-rerank | 3220441 | 30/87 | 🔄 运行中（健康，~5h 剩余） |

负载背景：运行期间机器 load 峰值 ~57（20 核，另有 E06/E08/E09 重负载进程并行），**所有 latency/p50/p95 数字被严重污染，仅供定性参考，不得用于效率结论**。

## 9.1 中期三变体指标（SF-dense / HY-full / HY-norce，87 查询，36K 大池）

> ⚠️ **中期结果：SF-rerank 仍在运行（30/87），未纳入本表。** 输出见 `outputs/table_mid.md`，per-task 明细 `outputs/per_task/`。

| system | hit@1 | hit@3 | hit@5 | hit@10 | hit@20 | hit@100 | R@1 | R@5 | R@10 | R@20 | R@100 | all-found@20 | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| SF-dense | **0.5287** | 0.6552 | 0.7011 | 0.7356 | 0.7701 | 0.8391 | 0.2499 | 0.4758 | 0.5370 | 0.5981 | 0.6807 | 0.4253 | **0.6031** | 0.4949 |
| HY-full | 0.3678 | 0.6207 | 0.7011 | **0.7471** | **0.7701** | **0.9080** | 0.1690 | 0.4617 | **0.5482** | 0.5963 | **0.7600** | 0.4138 | 0.5066 | 0.4499 |
| HY-norce | 0.4598 | **0.6437** | 0.6667 | **0.7471** | 0.7586 | **0.9080** | 0.2126 | 0.4572 | 0.5540 | 0.5820 | **0.7600** | 0.4023 | 0.5614 | **0.4828** |

### 9.1.1 HY-full vs SF-dense（核心对照）

| 指标 | HY-full | SF-dense | 差值 | 判读 |
|---|---|---|---|---|
| hit@1 | 0.3678 | 0.5287 | **−16.1pp** | SF-dense 头部精度明显占优 |
| R@5 | 0.4617 | 0.4758 | −1.4pp | 基本持平 |
| R@20 | 0.5963 | 0.5981 | −0.2pp | 打平 |
| **R@100** | **0.7600** | 0.6807 | **+7.9pp** | HY 全库召回显著更全 |
| hit@100 | 0.9080 | 0.8391 | +6.9pp | 同上 |
| MRR@10 | 0.5066 | 0.6031 | −9.7pp | SF 首命中位次更靠前 |

**关键发现：HY 与 SF 在 36K 大池呈现"深度 vs 头部"的非对称画像**——
- **召回完整性（R@100/hit@100）HY 显著领先**（+7.9pp/+6.9pp）。9 个查询 HY top100 有 GT 而 SF top100 完全没有。**假设 1 成立**：SF stage-1 稠密 top_k=1000 的嵌入截断使 ~32% GT 永远进不了后续漏斗（R@100=0.68 是其天花板），而 HY 三路全库 RRF（TF-IDF 词面 + BM25 + bge-m3 稠密，无 top-k 截断）把 R@100 推到 0.76、hit@100 到 0.91。
- **头部精度（hit@1/MRR）SF-dense 明显占优**（+16.1pp/+9.7pp）。GT 在 SF 稠密 top-k 内时 bge-base 语义排序很准；HY 的 RRF 融合把关键词分高的干扰技能顶到了头部（见 9.1.3）。

### 9.1.2 HY 的 L3 CE 在 36K 池是负增益（HY-full vs HY-norce）

| 指标 | HY-norce | HY-full | 差值 |
|---|---|---|---|
| hit@1 | **0.4598** | 0.3678 | **−9.2pp（CE 后更差）** |
| hit@3 | **0.6437** | 0.6207 | −2.3pp |
| MRR@10 | **0.5614** | 0.5066 | −5.5pp |
| nDCG@10 | **0.4828** | 0.4499 | −3.3pp |
| R@100 | 0.7600 | 0.7600 | 0（CE 只重排头部，不动召回集） |

- top1 翻转 56 例中 **5 升 13 降**（CE 把 13 个原本正确的 top1 排错、只修正 5 个）——在 36K 大池上 HY 的 CE（ms-marco-MiniLM 类）对头部是净伤害，与 E01 小池"L3 提升 top-3/5"的结论**相反**。
- 自适应深度分布：87 查询中 75 条 strong-keyword-signal（浅排深度 10）、12 条 weak-signal（深排深度 40），与 E01 几乎一致；弃权 8/87。
- **机制**：大池下 RRF top-10/40 内混入大量关键词相近的干扰技能，CE 在这种"高分干扰"上区分能力不足，反而把 RRF 原本正确的 top1 压下去（典型如 `3d-scan-calc`：HY-norce top1=GT `mesh-analysis`，HY-full CE 后被 `skillsmp/materials`（0.855）等"material"关键词技能顶到第 6）。**E04 消融应重点量化"CE 在大池的负增益边界"。**

### 9.1.3 top1 分歧画像（HY-full vs SF-dense）

top1 分歧 66 例：**HY 胜 5、SF 胜 19、双方皆不中 33**。SF 胜的案例（如 `3d-scan-calc`、`dialogue-parser`）多为 HY 的 L2 关键词通道偏好通用词项（"materials"、"text-parser"类）压过语义正确的 GT；HY 胜的 5 例（如 `exam-block-sequencing`、`pddl-airport-planning`）则是关键词精确命中（MIP/sequencing 等专业术语）救回。双方皆不中的 33 例是大池下两系统共同的硬骨头。

### 9.1.4 延迟（仅供定性，负载污染）

| system | p50 | p95 | max |
|---|---|---|---|
| SF-dense | 3.5s | 5.8s | 7.2s |
| HY-norce | 84.4s | 209.2s | 873.7s |
| HY-full | 140.4s | 367.5s | 1214.0s |

HY 单查询召回（三路全库 RRF + bge-m3 query 编码 + 36098×1024 矩阵乘）在 CPU 上 ~80–140s，比 SF-dense（单次 FAISS 查 3.5s）慢 1–2 个数量级；但该数字被多实验并行负载严重放大，仅说明"HY 召回开销 ≫ SF 单次稠密查"的定性事实，**不得**用于 E05 效率结论。

## 9.2 中期初步结论（待 SF-rerank 补全后复核）

1. **假设 1（HY 召回完整性优势）成立**：R@100 HY 0.76 vs SF 0.68（+7.9pp）、hit@100 +6.9pp；SF 的 stage-1 稠密截断是其在 36K 大池召回的天花板，HY 三路全库 RRF 无此限制。
2. **假设 2（HY 头部质量相当或更优）中期不成立**：hit@1 HY-full 0.368 vs SF-dense 0.529（−16.1pp）、MRR@10 −9.7pp。即使对召回更全的 HY-norce（hit@1 0.460），仍落后 SF-dense 7pp。
3. **HY 的 L3 CE 在 36K 大池为负增益**（top1 翻转 5 升 13 降，hit@1 −9.2pp），与小池 E01 结论相反——大池高分干扰技能超出 CE 区分能力。HY 在 36K 的最优形态是 **HY-norce**（hit@1 0.460、R@100 0.760），它在召回完整性上仍领先 SF-dense 8pp 且头部差距缩小到 7pp。
4. SF-rerank（浅排 MiniLM + 深排 bge-reranker-v2-m3@top20）完成后将补入"SF 侧最佳头部精度"对照——E01 已显示 SF 重排栈是负增益，若 36K 上同样成立，则 SF 侧最优即 SF-dense，HY-norce vs SF-dense 的"召回 +8pp / 头部 −7pp"将成为头条对比的核心张力。
