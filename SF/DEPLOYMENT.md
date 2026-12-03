# SkillFlow 部署与使用文档

本文档基于本机（Ubuntu，无 GPU，CPU 运行）实际部署验证整理。

## 1. 环境要求

| 依赖 | 版本 | 说明 |
|---|---|---|
| Python | ≥ 3.12 | 本机验证 3.12.3 |
| uv | ≥ 0.12 | 依赖管理工具 |
| GPU | 可选 | CUDA 可加速建索引；CPU 可正常运行，仅速度慢 |
| OPENAI_API_KEY | 可选 | 仅完整 4 级流水线（query 生成 + LLM 选择）需要 |

磁盘：完整语料约 2.9GB，模型权重约 0.5GB，请预留 ≥ 5GB。

## 2. 部署步骤

### 2.1 克隆与安装

```bash
git clone https://github.com/IBPA/skill-flow SF
cd SF
uv sync        # 安装全部依赖（含 dev/eval 组，CPU 环境自动装 CPU 版 torch）
```

### 2.2 准备语料（二选一）

**Option A — 下载官方预爬语料（约 2.9GB，复现论文结果）：**

```bash
cd data && bash scripts/setup-data.sh && cd ..
# 完成后语料位于 data/skills/，约 36K 个技能
```

**Option B — 自建/小型语料（冒烟测试推荐）：**

语料目录结构要求如下，`load_corpus` 只读取 `_metadata/index.json`：

```
data/skills/
├── _metadata/
│   └── index.json          # {"skills": {"<key>": {"name":..., "description":..., "source":...}}}
└── skillsmp/<skill_name>/
    └── SKILL.md            # key 即技能目录的相对路径，如 "skillsmp/foo"
```

注意：`description` 为空的技能会被过滤掉（无法向量化）。

### 2.3 （可选）配置 OpenAI API Key

```bash
echo "OPENAI_API_KEY=sk-..." > .env
```

仅当启用 query_gen（查询生成）和 selector（LLM 选择）时需要。

## 3. 配置说明

配置文件为 JSON，入口 `skill_flow/config/default.json`，所有字段可省略（走默认值）。

最小冒烟配置（本仓库已提供 [skill_flow/config/smoke.json](skill_flow/config/smoke.json)，无需 API key，只跑稠密检索）：

```json
{
  "index": {
    "input_corpus_path": "data/skills/",
    "output_index_path": "outputs/indices/smoke/"
  },
  "models": {
    "retriever": {
      "top_k": 10,
      "model_name": "BAAI/bge-base-en-v1.5",
      "batch_size": 32,
      "query_gen": { "enabled": false }
    },
    "reranker": { "enabled": false },
    "deep_reranker": { "enabled": false },
    "selector": { "enabled": false }
  }
}
```

完整 4 级流水线（需 `OPENAI_API_KEY`）直接使用 `default.json`：

| 阶段 | 模型 | 候选数 |
|---|---|---|
| 1 稠密检索 | BAAI/bge-base-en-v1.5 + FAISS | 36K → 1000 |
| 2 浅重排 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 1000 → 100 |
| 3 深重排 | BAAI/bge-reranker-v2-m3 | 100 → 10 |
| 4 LLM 选择 | gpt-4o-mini | 10 → ≤5 |

## 4. 启动与使用

所有命令在 `SF/` 目录下执行。

### 4.1 构建索引

```bash
uv run python -m skill_flow.cli build-index --config skill_flow/config/smoke.json
```

首次运行会从 HuggingFace 下载模型权重。产物写入 `output_index_path`：

```
outputs/indices/smoke/
├── faiss.index              # FAISS 向量索引
├── embeddings.npy           # 向量矩阵
├── skill_ids.json           # 技能 key 列表
├── skill_descriptions.json  # 描述文本
└── skill_contents.json      # SKILL.md 全文（供重排阶段使用）
```

### 4.2 检索

```bash
uv run python -m skill_flow.cli search \
  --config skill_flow/config/smoke.json \
  --query "audit HTTP/2 CONTINUATION frame header flood vulnerability" \
  --top-k 5
```

输出格式（序号、相关度分数、技能 key）：

```
  1. [0.7754] skillsmp/rfc9113-continuation-header-limit
  2. [0.7194] skillsmp/rfc9113-content-length-data-mismatch
  ...
```

可选参数：`--rerank / --no-rerank` 临时覆盖配置中的重排开关；`--index-dir` 指定索引目录。

### 4.3 批量任务流水线

```bash
uv run python -m skill_flow.cli pipeline \
  --config <config.json> \
  --tasks-dir <含 instruction.md 的任务目录> \
  --output-dir outputs/pipeline/run1 \
  --max-tasks 10
```

## 5. 已验证的冒烟测试结果（CPU，13 技能迷你语料）

| 查询 | Top-1 | 分数 |
|---|---|---|
| audit HTTP/2 CONTINUATION frame header flood | rfc9113-continuation-header-limit | 0.775 |
| RSA lattice attack crypto CTF challenge | ctf-crypto | 0.741 |
| long multi-day penetration test discipline | engagement-discipline | 0.696 |

三条查询 Top-1 全部命中预期技能，检索链路（加载语料 → 向量化 → FAISS → 检索）验证通过。

## 6. 常见问题

1. **HF 下载报错 `RuntimeError: Cannot send a request, as the client has been closed.`**
   huggingface_hub 重定向处理的偶发问题，直接重试同一命令即可（已下载文件会复用/续传）。
2. **网络不可达 `[Errno 101] Network is unreachable`**
   偶发，huggingface_hub 会自动重试 5 次；若持续失败请检查代理。
3. **语料加载为 0 条**
   检查 `data/skills/_metadata/index.json` 是否存在，且每条技能的 `description` 非空。
4. **CPU 建索引慢**
   完整 36K 语料在 CPU 上建索引需要较长时间（GPU 约 90s），可先用子集验证再全量构建。
5. **`No sentence-transformers model found ... Creating a new one with mean pooling`**
   网络问题导致未读到 ST 配置时的兜底警告，不影响 bge-base 这类 mean-pooling 模型的正确性，但建议保证首次加载时网络通畅。

---

## 附录：SkillFlow 论文主要内容总结

> 来源：*SkillFlow: Scalable and Efficient Agent Skill Retrieval System*（Fangzhou Li, Pagkratios Tagkopoulos, Ilias Tagkopoulos，UC Davis）。代码即本仓库（https://github.com/IBPA/skill-flow）。

### 1. 研究问题

AI Agent 可在推理时通过加载可复用技能（Anthropic 提出的 SKILL.md 开放格式）扩展能力，但给 Agent 塞入过多技能——尤其是不相关的——会同时降低准确率与效率。随着 GitHub 上社区贡献的技能库快速增长，如何从大规模技能库中**按需检索最相关的少量技能**成为关键问题。SkillFlow 是首个将 Agent Skill 发现形式化为**信息检索（IR）问题**的工作（此前工作多针对原子工具/API 签名检索）。

### 2. 方法：四阶段渐进式检索流水线

给定任务描述，流水线逐步收窄候选集（k1 ≫ k2 ≫ k3 ≥ 最终输出），每级在召回与精度之间取平衡：

| 阶段 | 组件 | 模型 | 候选数 |
|---|---|---|---|
| 0 查询生成 | LLM 将任务分解为多个查询（覆盖问题域、语言/框架、库、工具等抽象层） | gpt-4o-mini | 检索阶段 M=5 个查询，重排阶段 M=1 |
| 1 稠密检索 | bi-encoder + 余弦相似度（FAISS） | BAAI/bge-base-en-v1.5 | 36K → 1000 |
| 2 浅重排 | 轻量 cross-encoder，截断 512 token | cross-encoder/ms-marco-MiniLM-L-6-v2 | 1000 → 100 |
| 3 深重排 | 重型 cross-encoder，截断 4096 token，可看全文 | BAAI/bge-reranker-v2-m3 | 100 → 10 |
| 4 LLM 选择 | 相关性过滤，输出可变数量（≤5） | gpt-4o-mini | 10 → ≤5 |

设计要点：检索阶段用多查询（M=5）最大化召回（+3.0%），重排阶段用单查询（M=1）避免引入噪声、保证排序质量。端到端延迟中位数约 35s/任务（其中深重排约占 26s），属于任务开始前的一次性开销。

### 3. 数据与评测

- **技能库**：从 SkillsMP 市场爬取 GitHub 仓库，仅保留含合法 SKILL.md 的，共 **35,866** 个社区技能。
- **SkillsBench**：87 个任务 + 229 个人工标注的 oracle 技能（作为检索 ground truth）。
- **Terminal-Bench**：89 个终端任务，无 oracle 技能，仅用于端到端评测。
- 底层 Agent：Codex CLI + gpt-5-mini（medium reasoning）。

### 4. 主要实验结果

**端到端效果（Pass@1）**：

| Benchmark | 无技能 | Vercel API | SkillFlow | Oracle 上限 |
|---|---|---|---|---|
| SkillsBench | 9.2% | 9.7%（不显著） | **16.4%**（+78.3%，p<0.05） | 19.5%（SkillFlow 达其 84.1%） |
| Terminal-Bench | 34.8% | 32.6% | 31.8%（均不显著） | — |

**检索与使用率**：SkillFlow 从 36K 库中召回 61.8% 的 oracle 技能；Agent 对 SkillFlow 检索结果的使用率约 68.8%（SkillsBench）/ 70.1%（Terminal-Bench），显著高于 Vercel（40.6% / 22.3%），接近 oracle 使用率（69.2%）。

**分阶段检索质量**：稠密检索 R@1000 = 0.905；浅重排将 MRR 从 0.487 提升到 0.587；深重排 MRR 0.634、Hit@10 0.793；选择器 P@1 最高（0.563），最终 top-5 中保留 45.5% 的 oracle 技能。消融实验表明稠密检索 + 两级重排的完整流水线优于 BM25 或混合检索方案。

### 5. 核心结论

1. **检索有效但不是瓶颈**：在技能库有覆盖的 SkillsBench 上提升显著；在缺乏覆盖的 Terminal-Bench 上，尽管 Agent 使用率高达 70.1%，性能却无提升——**瓶颈在于技能库的质量与覆盖度，而非检索算法**。
2. **什么样的技能算"好"**：oracle 技能与社区技能在长度、文档量上无显著差异，但 oracle 技能的**可执行代码占比显著更高**（0.39 vs 0.24，p≈2.8×10⁻¹²），**捆绑可运行脚本的比例约为 3 倍**（33.2% vs 13.4%，p≈2.8×10⁻¹⁷）。有效技能的关键是可运行代码与配套产物的密度——这直接给出了技能编写规范。
3. **额外的 LLM 特异性过滤收益甚微**：到达选择器的候选已基本"非黑即白"，质量差距是结构性的，LLM 过滤器难以捕捉。

### 6. 局限与伦理

- 仅用单一 Agent 模型与两个 benchmark 验证；质量差距分析基于结构化代理指标而非人工判断；技能库为固定时间点快照。
- 与 Vercel 的对比仅作参考（其私有索引不含 oracle 技能，非同语料公平对比）。
- 伦理上需注意：社区技能的许可证合规（爬取未强制许可证约束），以及集中式技能库可能成为**技能投毒**（skill poisoning）的攻击面，未来需做来源验证与内容安全过滤。

---

## 附录：SkillFlow 论文正文中文翻译

> 以下为论文正文（摘要至伦理声明）的中文翻译；附录中的超参数细节与统计方法从略。

### 摘要

AI Agent 可以在推理时将可复用技能加载到上下文中以扩展自身能力，但为 Agent 配备过多技能——尤其是不相关的技能——会降低性能。随着社区驱动的技能仓库不断增长，Agent 需要一种从大型技能库中选择性检索最相关技能的机制。我们提出 SkillFlow，这是首个面向 Agent Skills（Anthropic 提出的开放格式，将可复用的过程性知识打包为自包含的 SKILL.md 文件）的检索流水线，将技能发现形式化为对约 3.6 万个来自 GitHub 的社区技能定义的信息检索问题。该流水线通过四个阶段——稠密检索、两轮 cross-encoder 重排、基于 LLM 的选择——逐步收窄大规模候选集，在每级平衡召回率与精确率。我们在两个编程基准上评测：SkillsBench（87 个任务、229 个匹配技能）与 Terminal-Bench（89 个任务、无匹配技能）。在 SkillsBench 上，SkillFlow 检索的技能将 Pass@1 从 9.2% 提升至 16.4%（+78.3%，p_adj=3.64×10⁻²），达到 oracle 上限的 84.1%；而在 Terminal-Bench 上，Agent 虽然积极使用检索到的技能（70.1% 使用率）却无性能提升——这表明当语料缺乏目标领域的高质量可执行技能时，仅靠检索是不够的。SkillFlow 证明了将 Agent 技能发现视为信息检索任务是有效的，且技能增强 Agent 的实际效果取决于语料覆盖度与技能质量——尤其是可运行代码与捆绑产物的密度。

### 1 引言

LLM 极大扩展了 Agent 的能力，使其能推理复杂环境、生成并执行代码、解决多步骤任务。但如今 Agent 的能力集合通常是固定的，如何获取并整合新能力仍是开放问题。Anthropic 提出的 Agent Skills 通过标准化格式（SKILL.md）编码可复用的过程性知识，已被开源社区广泛采用，GitHub 上的技能定义数量迅速增长。

然而，Agent 必须在推理时将技能加载到上下文中，配备过多（尤其不相关的）技能会同时降低准确率和效率，因此预加载全部技能不可行。我们需要一种能从庞大且不断增长的库中选择性检索最相关技能的机制。

本文提出 SkillFlow：给定任务描述，从大型社区技能库中高效识别并检索相关技能的多阶段流水线。贡献如下：

1. 首次将 Agent Skill 的检索形式化为信息检索问题（区别于以往检索原子工具/API 签名的工作），并将成熟的检索组件组合成可在结构化技能包上大规模运行的多阶段流水线；
2. 构建了开放的技能库：从 GitHub 索引约 3.6 万个社区 SKILL.md 文件；
3. 通过 Terminal-Bench 上的对照性零结果证明：技能库质量（而非检索）是技能增强 Agent 的主要瓶颈。对 229 个 oracle 技能与 3.5 万社区技能的结构化对比精确指出了差距：oracle 技能含显著更多可执行代码，捆绑可运行脚本的概率是社区技能的 3 倍，而长度与文档量无差异。

### 2 相关工作

- **技能获取与工具发现**：VOYAGER 通过嵌入相似度合成并检索技能，但其库是自我生成而非共享语料；Toolformer、Gorilla、ToolLLM 等检索原子 API 签名；AnyTool、ToolRerank、ToolRet 将工具检索视为 IR 问题，但都作用于原子函数签名。SkillFlow 检索的是更高层次的过程性知识：可能包含多步骤指令、可执行脚本与上下文引用的结构化 SKILL.md 包。
- **多阶段检索与重排**：RAG 已从 BM25 等稀疏方法演进到稠密 bi-encoder，cross-encoder 重排以吞吐换精度。SkillFlow 采用这种多阶段架构，但面向混合了自然语言描述、YAML 元数据与嵌入代码的结构化技能文档，并使用两级 cross-encoder 级联以保证交互式 Agent 场景下的延迟可用。

### 3 SkillFlow 方法

给定任务 t 和含 N 个技能的库 S，目标是在满足交互式延迟预算的前提下返回最相关的小子集 S*。流水线四个阶段逐步收窄候选集，k1 ≫ k2 ≫ k3 ≥ |S*|：

- **查询生成**：用 LLM 把任务分解为多个自然语言查询，分别面向不同抽象层——核心问题域、编程语言/框架、具体库、支撑工具。每个阶段独立配置查询数量 M_l，多查询时用 mean/max/倒数排名融合等策略聚合分数。
- **阶段 1 稠密检索**：用 bi-encoder 将技能描述预计算为向量，查询与技能向量做余弦相似度，优先保召回。各查询结果聚合去重，得到至多 k1 个候选。
- **阶段 2 浅重排**：轻量 cross-encoder 对查询与截断到 L_shallow 的技能内容拼接打分，保留 top-k2。
- **阶段 3 深重排**：对缩小后的候选集用重型 cross-encoder 在更大的截断长度 L_deep ≫ L_shallow 下做全文级精细打分，保留 top-k3。
- **阶段 4 最终选择**：LLM 过滤器逐个判断候选与任务的相关性，输出可变数量技能（|S*| ≤ 5）；可选再级联一个"特异性"过滤器，筛掉那些 Agent 凭训练数据就能自行推导、不提供可操作领域指导的技能。

### 4 实验与结果

**配置**：查询生成与最终选择用 gpt-4o-mini；稠密检索 M1=5 个查询、BAAI/bge-base-en-v1.5、top k1=1000；浅重排 cross-encoder/ms-marco-MiniLM-L-6-v2（512 token，M2=1）保留 100；深重排 BAAI/bge-reranker-v2-m3（4096 token，M3=1）保留 10；选择最多 5 个。端到端评测用 Codex CLI + gpt-5-mini。每个条件跑 3 次，报告 95% bootstrap 置信区间与 Holm-Bonferroni 校正后的显著性。

**实验 1（端到端基准）**：SkillsBench 上 SkillFlow 将 Pass@1 从 9.2% 提升至 16.4%（+78.3%，显著），达 oracle 上限（19.5%）的 84.1%；Vercel（9.7%）无显著提升。各条件的步数与成本相当，说明收益来自技能质量而非更多计算。Terminal-Bench 上无技能基线已很强（34.8%），任何条件均无显著差异。这正说明：**有 oracle 覆盖处收益显著，缺乏覆盖处无收益——瓶颈是技能质量而非检索**。

**质量差距刻画**：229 个 oracle 技能 vs 35,866 个社区技能的结构化对比（Mann-Whitney U，Holm-Bonferroni 校正）：oracle 技能并非更长，但围栏代码块占比更高（0.39 vs 0.24），捆绑可执行脚本的可能性是 3 倍（33.2% vs 13.4%）；社区技能更偏有序列表和参考文档式的"重文本"风格。**区分有效技能的不是长度或文档量，而是可运行代码与捆绑产物的密度**。

**实验 2（检索与使用率）**：SkillsBench 上 SkillFlow 从 36K 库中召回 61.8% 的 oracle 技能，Agent 使用率 68.8%（接近 oracle 的 69.2%，显著高于 Vercel 的 40.6%）；Terminal-Bench 上使用率 70.1% vs Vercel 22.3%。即使只取 top-1，SkillFlow 使用率仍显著更高，证明优势源于检索质量。

**实验 3（分阶段检索质量）**：稠密检索 R@1000=0.905；浅重排压缩到 100 候选并把 R@1 提升 48.9%、MRR 从 0.487 提到 0.587；深重排收窄到 10，MRR 0.634；选择器 P@1 最高（0.563），最终 top-5 保留 45.5% 的 oracle 技能。消融显示完整流水线优于 BM25（MRR 0.266）与混合检索（0.522）。

**查询数量的影响**：多查询（M=5）使检索阶段召回 +3.0%（撒网更广），但会损害重排阶段表现（深重排 −10.7%）——在小而精的候选集上多余查询只引入噪声。因此设计为：检索 M=5 保召回，重排 M=1 保排序质量。

### 5 讨论

- **可扩展性**：流水线逐阶段以广度换精度，每任务中位延迟约 35 秒（深重排占约 26s），属任务开始前的一次性开销，在典型 Agent 任务时长内完全可接受。
- **检索收益受限于库的内容**：Terminal-Bench 上无显著差异（Cohen's h < 0.07）确认瓶颈在库里有什么，而非怎么搜。
- **过滤低质量技能**：级联特异性过滤的变体在两个基准上都无显著效果——候选到达选择器时已"非黑即白"，剩余质量差距（代码密度、捆绑产物）是结构性的，LLM 过滤器难以捕捉。
- **未来方向**：从仓库或 Agent 交互日志自动抽取技能扩充语料、点对点技能共享、任务执行过程中动态交错检索。
- **局限**：单一 Agent 模型与两个基准；质量差距基于结构化代理指标；技能库是固定时间点快照；与 Vercel 的对比仅作参考（非同语料）；35s 延迟为单机 GPU 测量，未表征并发吞吐与长尾延迟。

### 伦理声明

大规模聚合社区技能涉及署名与许可证问题：技能来自各种开源许可证的公开 GitHub 仓库，爬取流水线保留仓库元数据但未强制许可证约束，部署者应自行实施许可证过滤。此外，集中式技能库可能成为**技能投毒**（构造恶意技能诱导 Agent 产生有害行为）的攻击载体，需在未来研究中解决技能来源验证与内容安全过滤问题。
