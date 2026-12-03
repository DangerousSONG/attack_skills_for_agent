# E04：两系统分级消融与质量-延迟曲线

> 状态：**已完成**（2026-12-03） | 语料 C1 × 查询 Q1 | 无需 LLM key（SF-D 跳过） | 前置：E01 数据

## 1. 目的与假设

把两个系统各自拆成"逐级加深"的变体，在同一批查询上同时记录**质量指标与平均延迟**，回答："每一级各带来多少增益、花多少延迟？"——这是两套设计哲学（漏斗 vs 融合+自适应深度）的直接对照。

- 假设 1：HY 的自适应深度（0/10/40）在质量持平固定深排的前提下，平均 CE 延迟显著低于 SF 固定两级重排。
- 假设 2：HY 的 L1 在通用域清空 registry 后指标不变（验证无负面影响）。

## 2. 变体定义

| 变体 | 构成 | 实现 |
|---|---|---|
| SF-A | 仅稠密检索 | E01 的 SF-dense 结果复用 |
| SF-B | +浅排 MiniLM | config 开 reranker、关 deep_reranker |
| SF-C | +深排 bge-reranker-v2-m3 | E01 的 SF-rerank 结果复用 |
| SF-D（可选） | +LLM selector gpt-4o-mini | 需 OPENAI_API_KEY |
| HY-A | 仅 L1 实体字典 | 适配器过滤：只保留 `routes` 含 l1 的候选 |
| HY-B | L1+L2（RRF 三路） | `--no-rerank`（E01 已跑） |
| HY-C | L1+L2+L3 自适应（默认） | E01 已跑 |
| HY-D | HY-C + 清空 entity_registry.json | 验证 L1 在通用域无负作用 |

## 3. 运行步骤（评审后执行）

- SF-B/SF-D 各补跑一次批量；HY-A/HY-D 由适配器产出；其余复用 E01 结果文件。
- 每个变体记录：每条查询的总延迟 + 阶段延迟（HY 从 `meta.recall_ms/ce_ms` 取；SF 由适配器分段计时）。

## 4. 指标与产出

- `outputs/ablation_table.md`：8 变体 × [hit@1, R@5, MRR@10, 平均延迟 ms, p95 延迟 ms]
- `outputs/tradeoff.md`：质量（MRR@10）- 延迟（均值）散点数据表，两系统各连成曲线
- HY 侧 `ce_depth_reason` 分布（l1-pinned / strong-keyword / weak-signal 占比）

## 5. 判定标准

- 同质量档比延迟、同延迟档比质量：HY-C vs SF-C 是核心对照。
- HY-A（纯 L1）在通用域应接近零命中——若异常高，说明 registry 有脏数据，回查。

## 6. 依赖与风险

- SF 的阶段延迟需适配器在 Python 层包装计时（CLI 冷启动时间必须剔除，只计 search 调用本身）。
- HY-A 由过滤实现，语义上=L1 短路结果，文档与图表中注明"模拟变体"。

---

# 实施细节（2026-12-03 执行）

## 7.1 分级矩阵与落位

| 变体 | 构成 | 结果文件 | 来源/状态 |
|---|---|---|---|
| SF-A | 仅稠密 bge-base | `E01.../outputs/per_query_SF-dense.jsonl`（variant=SF-dense） | 复用 E01 ✅ |
| SF-B | +浅排 MiniLM（关深排） | `outputs/per_query_SF-B.jsonl` ✅ | 完成：`config/c1_shallow.json`（reranker on / deep_reranker off，从 E01 c1_rerank.json 复制改）+ `--no-deep`，索引复用 `E01.../indices/c1_dense`；87/87，12:55–13:36 耗时 40min |
| SF-C | +深排 bge-reranker-v2-m3 | `E01.../outputs/per_query_SF-rerank.jsonl`（variant=SF-rerank） | 复用 E01 ✅ |
| SF-D | +LLM selector | — | **跳过**（无 OPENAI_API_KEY） |
| HY-A | 仅 L1 实体字典 | `outputs/per_query_HY-A.jsonl` ✅ | 模拟变体：`scripts/hy_a_l1_only.py` 直接调 `l1_dict_match`，不加载模型；score 无 CE 校准语义统一置 1.0 |
| HY-B | L1+L2（RRF 三路） | `E01.../outputs/per_query_HY-norce.jsonl`（variant=HY-norce） | 复用 E01 ✅ |
| HY-C | L1+L2+L3 自适应 | `E01.../outputs/per_query_HY-full.jsonl`（variant=HY-full） | 复用 E01 ✅ |
| HY-D | HY-C + 清空 registry | `outputs/per_query_HY-D.jsonl` ✅ | 完成：`hybrid_adapter.py --empty-registry`，workdir 复用 `E01.../work_hybrid`（索引未重建）；87/87，11:58–12:55 耗时 57min |

设计稿未定义 HY 固定 CE 深度档（0/10/40），本次不跑；自适应深度分布直接取 HY-C 的 `ce_depth_reason`。

## 7.2 命令

```bash
# SF-B（SF/ 下 uv；OMP/MKL 限线程）
cd SF && OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 uv run python ../experiment/common/sf_batch_adapter.py \
  --config ../experiment/E04-stage-ablation/config/c1_shallow.json \
  --index-dir <repo>/experiment/E01-skillsbench-small-pool/indices/c1_dense \
  --queries ../experiment/common/data/q1.jsonl \
  --out ../experiment/E04-stage-ablation/outputs/per_query_SF-B.jsonl \
  --top-k 20 --no-deep --variant SF-B
# HY-D（PentestAgent venv；复用 E01 索引）
<PentestAgent>/venv/bin/python experiment/common/hybrid_adapter.py \
  --corpus experiment/common/data/c1_hybrid.json --queries experiment/common/data/q1.jsonl \
  --workdir experiment/E01-skillsbench-small-pool/work_hybrid --top 20 \
  --empty-registry --variant HY-D --out experiment/E04-stage-ablation/outputs/per_query_HY-D.jsonl
# HY-A（无模型，秒级）
<PentestAgent>/venv/bin/python experiment/E04-stage-ablation/scripts/hy_a_l1_only.py \
  --corpus experiment/common/data/c1_hybrid.json --queries experiment/common/data/q1.jsonl \
  --out experiment/E04-stage-ablation/outputs/per_query_HY-A.jsonl
```

## 7.3 负载门控与延迟污染警告

执行时机器另有 5 组其他实验的重负载适配器进程在跑（`pgrep -fc "sf_batch_adapter.py|hybrid_adapter.py"` ≈ 13，含包装进程），load average 40+（20 核）。本实验所有新跑档位均遵守：启动前门控（计数 ≥6 则 sleep 300 重试）、setsid 后台、日志入 `logs/`、SF 进程前置 `OMP_NUM_THREADS=4 MKL_NUM_THREADS=4`。

> **延迟数据警告**：本实验 README/产出中的所有 latency/p50/p95 数字均在 load 40+ 的污染环境下测得，**只能定性参考，不得用于效率结论**；E05 将在安静机器上重测效率。HY-A 为纯字典匹配（毫秒级），其延迟数字不受 CE/模型影响，仍具参考性。

## 7.4 执行记录（2026-12-03，全部完成）

- HY-A：09:47 秒级完成，87/87 全零命中。
- 冒烟：SF-B / HY-D 各 2 条通过（SF-B top5 与 SF-dense 不同 ⇒ 浅排生效；HY-D l1_entities 全空、CE 正常 ⇒ 空 registry 生效）。
- 正式档位由 `scripts/run_formal.sh` 串行执行（门控：适配器进程计数 ≥6 则 sleep 300）：首次门控 09:53 计数 9 → 等待至 11:58 放行；**HY-D 11:58:45→12:55:57（57min，exit 0）**，二次门控计数 5 直接放行；**SF-B 12:55:57→13:36:00（40min，exit 0）**。日志：`logs/chain.log`、`logs/hy_d.log`、`logs/sf_b.log`。
- 指标汇总命令（已执行，输出 `outputs/table.md` + `outputs/per_task/`）：

```bash
python3 experiment/common/metrics.py eval --gt experiment/common/data/gt.json \
  --results experiment/E01-skillsbench-small-pool/outputs/per_query_SF-dense.jsonl \
            experiment/E04-stage-ablation/outputs/per_query_SF-B.jsonl \
            experiment/E01-skillsbench-small-pool/outputs/per_query_SF-rerank.jsonl \
            experiment/E04-stage-ablation/outputs/per_query_HY-A.jsonl \
            experiment/E01-skillsbench-small-pool/outputs/per_query_HY-norce.jsonl \
            experiment/E01-skillsbench-small-pool/outputs/per_query_HY-full.jsonl \
            experiment/E04-stage-ablation/outputs/per_query_HY-D.jsonl \
  --ks 1,3,5,10,20 --per-task-dir experiment/E04-stage-ablation/outputs/per_task \
  --out experiment/E04-stage-ablation/outputs/table.md
```

# 8. 实验结果与判定（2026-12-03）

完整数据见 `outputs/ablation_table.md`（7 档阶梯表 + 逐级增益分解）与 `outputs/tradeoff.md`（质量-延迟对照）。核心数字：

| 档位 | hit@1 | hit@5 | R@20 | MRR@10 | p50 ms（污染） |
|---|---|---|---|---|---|
| SF-A 稠密 | **0.7356** | 0.8736 | **0.8971** | **0.7964** | 3185 |
| SF-B +浅排 | 0.7011 | 0.8391 | 0.7734 | 0.7641 | 27253 |
| SF-C +深排 | 0.7011 | 0.8391 | 0.7734 | 0.7645 | 88291 |
| HY-A 仅L1 | 0.0 | 0.0 | 0.0 | 0.0 | 4 |
| HY-B L1+L2 | 0.7126 | 0.8506 | 0.8550 | 0.7762 | 6969 |
| HY-C L1+L2+L3 | 0.7011 | **0.8966** | 0.8722 | 0.7931 | 67576 |
| HY-D 空registry | 0.7011 | 0.8966 | 0.8722 | 0.7931 | 29690 |

## 8.1 §5 判定标准逐条结论

1. **同质量档比延迟、同延迟档比质量（HY-C vs SF-C 核心对照）**：hit@1 打平（0.7011），MRR@10 +2.9pp、hit@3 +4.6pp、hit@5 +5.8pp、R@20 +9.9pp，HY-C 全面胜 ⇒ 与 E01 端到端结论一致。**新发现**：SF 深排级相对浅排级质量零增益（MRR +0.04pp，hit@20/R@20 逐位相同），其负增益定位在 MiniLM 浅排级（SF-A→SF-B：MRR −3.2pp、hit@20 −5.8pp、R@20 −12.4pp）；而 HY 的 L3 自适应 CE 为正增益（MRR +1.7pp、hit@5 +4.6pp）——同为 CE 重排，"RRF 三路供候选 + 自适应深度 10/40"有效，"MiniLM 全量浅排压缩候选 + 固定深度 20 深排"无效。
2. **HY-A（纯 L1）在通用域接近零命中 ⇒ 成立**：87/87 查询零命中、零候选。唯一实体触发 `invoice-fraud-detection`（"acme" 子串误报，E01 已记录）的目标 slug 不在 C1 语料，未形成候选——registry 无脏数据泄漏，无需回查。

## 8.2 假设检验

- **假设 1（HY 自适应深度质量持平固定深排、CE 延迟更低）**：质量侧 HY-C ≥ SF-C 成立（§8.1.1）；HY 内部无固定深度对照档（设计稿未定义），无法直接验证"自适应 vs 固定 40"，但从 ce_depth_reason 分布（75/87 只走深度 10）推断自适应确实省下大量 CE 计算。**延迟侧无法判定**：环境污染使同计算的 HY-C/HY-D p50 相差 2.3 倍（67.6s vs 29.7s），留待 E05 安静机器定量。
- **假设 2（清空 registry 后指标不变）⇒ 强成立**：HY-D 与 HY-C 的 87/87 查询 top-20 次序与分数**逐位一致**，全部指标完全相同；l1_entities 全空、hit_layer 全 l2、深度分布不变（75 strong / 12 weak）。L1 在通用域严格零影响。

## 8.3 产物清单

- `outputs/table.md`（metrics.py 机器可读全表）、`outputs/per_task/`（7 档 × 87 任务明细）
- `outputs/ablation_table.md`（阶梯消融表 + 逐级增益分解）、`outputs/tradeoff.md`（质量-延迟对照与判定）
- `outputs/per_query_{HY-A,HY-D,SF-B}.jsonl`（新跑 3 档）；SF-A/SF-C/HY-B/HY-C 引用 `E01.../outputs/per_query_*.jsonl`
- `scripts/run_formal.sh`（门控串行执行器）、`scripts/hy_a_l1_only.py`（HY-A 模拟变体）、`config/c1_shallow.json`、`logs/`
- 延迟结论待 E05 安静机器重测后定量；本实验所有 latency 数字仅定性参考。
