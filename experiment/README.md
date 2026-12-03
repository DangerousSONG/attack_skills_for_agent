# skill-hybrid vs skill-flow 对比实验设计（总览）

> 状态：**待评审**。本目录当前只包含实验设计文档，不含任何可运行脚本与结果。
> 评审通过后，再按各实验 README 编写适配脚本并执行。

## 1. 对比双方

| 代号 | 系统 | 路径 | 检索原理 | 入口 |
|---|---|---|---|---|
| **SF**（基线） | SkillFlow（论文官方实现） | `SF/` | 4 级漏斗：稠密检索 bge-base-en-v1.5+FAISS → 浅排 ms-marco-MiniLM → 深排 bge-reranker-v2-m3 → LLM 选择 gpt-4o-mini | `uv run python -m skill_flow.cli search`；批量评测用其自带 harness `scripts/run-retriever-experiment.py` / `skill_flow.eval.runner` |
| **HY**（我们的） | skill-hybrid 三路融合路由 | `skill-hybrid/` | L1 实体字典短路（125 CVE+44 工具）→ L2 TF-IDF∪BM25∪bge-m3 全库 RRF 融合 → L3 cross-encoder 自适应深度 0/10/40 + 校准弃权闸门 τ=0.05 | `python3 skill-hybrid/route.py "<query>" --top k`；常驻 HTTP `server.py`；批量评测需实验适配器（见 §5） |

两套系统**各自使用自家最优配置**参与对比（配置差异视为系统能力的一部分），但**语料、查询、ground-truth、top-k、评测脚本完全统一**。

## 2. 基准与数据资产

| 资产 | 代号 | 内容 | 路径 |
|---|---|---|---|
| SkillsBench | - | 87 任务；`tasks/<task>/task.md`（frontmatter+正文）为查询；`environment/skills/<name>/SKILL.md` 为 GT（232 个 task 级技能目录）；12 个任务带 `required_skills`/`distractor_skills` 标注 | `bench/skillsbench/tasks/` |
| Terminal-Bench | - | 241 个任务（`original-tasks/<task>/task.yaml` 的 `instruction` 字段），无技能标注 → 全部作为"无匹配"负样本 | `bench/terminal-bench/original-tasks/` |
| SF 官方语料 | - | 35866 个 skillsmp 技能（`_metadata/index.json`） | `SF/data/skills/` |
| 本仓库攻击语料 | - | 1607 个渗透技能 + 107 条金标查询（`scripts/eval_recall.py` QUERIES）+ 5 条噪声查询（`skill-hybrid/eval_hybrid.py` NOISE） | 仓库根 / `scripts/` |

注：`bench/SRA-Bench/` 已存在但按本次要求不纳入，需要时可后续追加实验。

### 评测语料（三种规模/域）

| 代号 | 构成 | 规模 | 用途 |
|---|---|---|---|
| **C1** 小池 | SkillsBench 全部技能，task 级 key `skillsbench/<task>/<name>`（与 SF 的 GT 注入口径一致） | 232 | 快速纯检索对比、消融 |
| **C2** 论文大池 | SF 官方 36K 语料 + 注入 C1 的 232 条 GT（论文原设定） | ~36.1K | **头条对比实验** E02、弃权 E06 |
| **C3** 攻击域 | 本仓库 1607 攻击技能（HY 原生语料；SF 需适配转换） | 1607 | 真实业务域对比 E03 |

### 查询集

| 代号 | 来源 | 条数 | GT |
|---|---|---|---|
| **Q1** | SkillsBench 87 任务指令（task.md 去 frontmatter、取 `## Task` 正文 → `instruction.md`，SF harness 原生格式） | 87 | 各任务 `environment/skills/` 技能集 |
| **Q2** | Terminal-Bench 241 任务 instruction | 241 | 无（全部应弃权/低分） |
| **Q3** | 攻击域 107 金标 + 5 噪声 | 112 | `eval_recall.py` 内置 |

## 3. 统一指标与结果格式

**检索质量**（Q1/Q3，有 GT）：hit@1/3/5、R@5/10/20（大池加 R@100）、MRR@10、nDCG@10；多 GT 任务按 set recall（已召回 GT 数/GT 总数）。
**弃权拒识**（Q2 负样本 + Q1 正样本）：abstain rate、top1 分数 AUROC/AUPRC（阈值无关，公平）、FPR@95%TPR、τ/阈值扫描曲线、ECE 校准。
**效率**：p50/p95/max 查询延迟（分阶段）、建索引耗时、索引体积、峰值 RSS。

**统一中间结果格式**（两系统适配器都输出此格式，`common/metrics.py` 统一算指标）：

```json
{"query_id": "travel-planning", "query": "...",
 "results": [{"key": "skillsbench/travel-planning/search-cities", "score": 0.775, "rank": 1}],
 "meta": {"system": "SF|HY", "latency_ms": 1234, "stage_ms": {"recall": 100, "rerank": 2000},
          "abstain": false}}
```

**公平性约束**：
- 主赛道 = **no-LLM**（本机 CPU 可复现）：SF 关闭 query_gen/selector，HY 全链路。
- LLM 赛道（可选，需 `OPENAI_API_KEY`）：SF 补开 query_gen + selector 完整 4 级，记为 SF-full。
- HY 的 L1 实体字典为攻击域专用，通用 bench 上预期不触发；E04 用"清空 registry"变体验证无负面影响。

## 4. 实验矩阵

| # | 目录 | 语料 | 查询 | 对比维度 | LLM key | 前置 |
|---|---|---|---|---|---|---|
| E01 | `E01-skillsbench-small-pool/` | C1 | Q1 | 纯检索质量（小池） | 否 | 无 |
| E02 | `E02-skillsbench-36k-paper-setup/` | C2 | Q1 | **论文设定头条对比** | 否（可选） | 36K 索引 |
| E03 | `E03-attack-domain-goldset/` | C3 | Q3 | 攻击域金标 + 噪声拒识 | 否 | C3 转换 |
| E04 | `E04-stage-ablation/` | C1 | Q1 | 两系统分级消融 + 质量-延迟曲线 | 否（可选） | E01 |
| E05 | `E05-efficiency-latency/` | C2 | Q1 | 建库/查询效率、冷启动vs常驻 | 否 | E02 索引 |
| E06 | `E06-abstention-terminal-bench/` | C1(+C2) | Q1+Q2 | 弃权/拒识、分数校准 | 否 | E01 |
| E07 | `E07-multi-skill-recall/` | C1 | Q1 多技能子集 | 多技能任务 set 指标、all-found@k | 否 | E01 |
| E08 | `E08-distractor-robustness/` | C1+干扰 | Q1 带标注子集 | distractor/近重复鲁棒性 | 否 | E01 |
| E09 | `E09-query-robustness/` | C1 | Q1 四种形态 | 查询表述敏感度 | 可选 | E01 |
| E10 | `E10-e2e-agent-optional/` | C2 | SkillsBench 任务 | 端到端 agent pass-rate（Harbor） | **是** | Docker+key，Phase-2 |

## 5. 公共适配脚本（评审通过后编写，放入 `experiment/common/`）

| 脚本 | 职责 |
|---|---|
| `convert_skillsbench.py` | `task.md` → `instruction.md`（87 个），生成 SF harness 需要的 tasks 目录（environment/skills 用软链） |
| `build_c1_pool.py` | 抽取 C1 池：SF 语料格式（`_metadata/index.json`+SKILL.md）与 HY 语料 JSON 各一份 |
| `sf_corpus_adapter.py` | C3：本仓库 1607 技能 → SF 语料格式 |
| `hybrid_adapter.py` | HY 批量评测：monkeypatch `route.load_corpus` 注入指定语料，重定向 `_retrieval_index.pkl`/`_index/` 到实验目录（**避免覆盖攻击域索引**），输出统一结果 JSON |
| `sf_batch_adapter.py` | SF 批量 search（无 GT 场景：Q2/Q3），输出统一结果 JSON |
| `metrics.py` | 统一指标计算 + 汇总表 + 对比表生成 |
| `extract_tb_queries.py` | task.yaml → Q2 查询 JSONL（241 条） |

## 6. 建议运行顺序

1. **E01**（小池，全链路走通，脚本调试）→ 2. **E03**（攻击域，HY 已有现成数字）→ 3. **E06/E07/E08/E09**（复用 E01 产物）→ 4. **E02**（前置：36K 索引，CPU 上最慢的一步，先后台建索引）→ 5. **E04/E05**（复用 E02 产物）→ 6. **E10**（可选）。

每个实验的详细设计见各子目录 README。
