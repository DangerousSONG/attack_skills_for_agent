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

## 5. 核心论文论点

- 全文/长文重排流派（SkillRouter、SkillFlow）在攻击域金标上质量不错（Hit@5 0.78 / 0.57），
  但 CPU 延迟比 hybrid 高 **1–2 个数量级**；
- 端到端 agent 场景里 190s/次的检索频率基本不可用（10 步任务光检索就要半小时）；
- hybrid 用「短文本多路召回 + 浅层精排 + 实体短路」在质量接近
  （Hit@5 0.686 vs 0.778）的同时把延迟压低 30 倍、LLM 调用归零。

## 6. 写论文的提醒

- SR 的 63 条暂值 Hit@5 = 0.778 高于 hybrid，但 CI 高度重叠
  （[0.667, 0.873] vs [0.571, 0.800]）；
- SR 有 7 条超时在重评；其 512-token 截断口径（官方 4096 的 CPU 适配）损失的是它自己的质量侧；
- 最终结论等 70 条齐再下；即便 SR 质量略占优，「30 倍延迟 + 0 LLM 成本」的性价比论点依然成立。

## 附：实验口径备忘（攻击域 A 组）

| 项 | 口径 |
|---|---|
| 语料 | 996 攻击技能库（四方法统一底座，hybrid 经 hybrid_server_996.py 限定） |
| 查询 | golden_set_v2 test 切分 70 条，相关性 3/2/1 分档 graded gain |
| SkillFlow | 官方 default_eval.json no-LLM；retriever top_k=100（官方 1000 针对 36K 池） |
| SkillRouter | 官方 run_open_model_eval.py；encoder/reranker 截断 512（官方 4096 的 CPU 适配） |
| AgentSkillOS | LLM 赛道，gpt-5.4-azure 经 Tensoris 网关，均值 15 次 LLM 调用/查询 |
| 指标 | Hit@K / Recall@5 / NDCG@10 / MRR，bootstrap CI95 (n=2000)；延迟=服务端 meta.latency_ms |
