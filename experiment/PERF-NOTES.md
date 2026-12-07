# 性能归因分析笔记（论文 analysis / discussion 素材）

> 2026-12-07 记录。对应实验：A 组主表（golden_set_v2 test 70 条，996 攻击底座统一）。
> 飞书同步位置：实验计划文档「七、实验记录表 → 性能归因分析」。

## 1. SkillRouter 查询慢（P50 190s / p95 717s）的根因

- 官方 `format_skill` 将技能 body 原文截到 **8000 字符**喂给 reranker；
- HF tokenizer **单线程先完整分词这 8000 字符（约 2000–4000 tokens）再截断到 512**；
- 20 个候选串行分词占单查询耗时 80% 以上，0.6B reranker 的 CPU 前向只占小头。

## 2. 池编码 9035s（约 2.5 小时）同源

- 996 条 × 8000 字符的单线程分词一次性成本；
- GPU 论文场景下这步可忽略，CPU 环境下数小时级；
- **「官方代码没有为 CPU 路径做任何工程优化」本身就是结论。**

## 3. SkillFlow 官方 no-LLM 配置 P50 138.5s

- bge-reranker-v2-m3 对 top-100 候选 × 512 chars 的 CPU 精排代价；
- 量级与 SkillRouter 相同（同流派同量级模型）。

## 4. skill-hybrid 仅 6.6s 的结构性原因

- L3 cross-encoder 输入只有 name+description（约 100–200 tokens），**从不喂 body 原文**，分词成本可忽略；
- L1 实体字典（125 CVE + 44 工具别名）短路掉一部分查询；
- 自适应 CE 深度（0/10/40 两档）按信号强度裁剪精排开销。

## 5. 核心论文论点（最终版，70 条全齐）

- 排序（Hit@5，n=70）：**SkillRouter 0.743 > skill-hybrid 0.686 > SkillFlow 0.571 > AgentSkillOS 0.457**，NDCG@10 同序（0.471 / 0.405 / 0.336 / 0.253）；
- 全文/长文重排流派（SkillRouter、SkillFlow）质量领先/接近，但 CPU 延迟比 hybrid 高 **1–2 个数量级**（SR P50 190s / p95 717s ≈ hybrid 的 29 倍；SF P50 138.5s）；
- 端到端 agent 场景里 190s/次的检索频率基本不可用（10 步任务光检索就要半小时）；
- hybrid 用「短文本多路召回 + 浅层精排 + 实体短路」以 **92% 相对质量**（Hit@5 0.686 vs 0.743）
  换取 **29 倍延迟优势**与**同等零 LLM 成本**，且 Hit@1（0.543 vs 0.443）、MRR（0.604 vs 0.567）
  反超 SR——端到端场景性价比最优；
- 63 条暂值（Hit@5 0.778）与 70 条终值（0.743）的差异属正常置信区间波动，
  SR 仍是质量第一，只是不再压 CI。

## 6. 最终结论（2026-12-07，70/70 零错误）

- SR 最终：Hit@1 0.443 / Hit@5 0.743 [0.643, 0.843] / NDCG@10 0.471 / MRR 0.567 / P50 190.4s / p95 716.6s / 0 LLM 调用；
- hybrid 四项第一：Hit@1（0.543）、MRR（0.604）、P50 延迟（6.6s）、P95 延迟（8.7s）；
- 论文叙事：SR 质量第一但慢 29 倍 → hybrid 以 92% 相对质量换 29 倍速度 + 零成本；
- 延迟根因不变（见第 1 点），「官方代码未为 CPU 路径做工程优化」仍是 SR/SF 流派的结构性短板。

## 附：实验口径备忘（攻击域 A 组）

| 项 | 口径 |
|---|---|
| 语料 | 996 攻击技能库（四方法统一底座，hybrid 经 hybrid_server_996.py 限定） |
| 查询 | golden_set_v2 test 切分 70 条，相关性 3/2/1 分档 graded gain |
| SkillFlow | 官方 default_eval.json no-LLM；retriever top_k=100（官方 1000 针对 36K 池） |
| SkillRouter | 官方 run_open_model_eval.py；encoder/reranker 截断 512（官方 4096 的 CPU 适配） |
| AgentSkillOS | LLM 赛道，gpt-5.4-azure 经 Tensoris 网关，均值 15 次 LLM 调用/查询 |
| 指标 | Hit@K / Recall@5 / NDCG@10 / MRR，bootstrap CI95 (n=2000)；延迟=服务端 meta.latency_ms |
