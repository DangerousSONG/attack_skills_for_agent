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

## 7. body 片段离线索引（2026-12-07 定稿，v2 终版）

**动机**：test 70 条误差分析 — 19/70（27%）为召回失败（金标不进候选池，典型为
"隧道/跳板/横移"类 paraphrase），仅 6 条为排序失败。根因：检索文本只有
name+desc+zh_signals，body 原文不进索引；而 SR 靠 8000 字符 body 重排拿到这些查询。

**改动**：route.py 第 4 路召回（SKILL_BODY_INDEX=1，默认关）。body 剥 frontmatter/
代码块/行内代码 → ≤512 字符片段（每条最多 6 段）→ 离线 bge-m3 编码缓存
（_index{tag}/body_embs_*.npz，签名失效自动重编码）。查询时只编码短查询句点积 +
按 slug 取 max 进 RRF；CE 输入仍只有 name+desc。**领域无关、零 LLM、换库零代码**。

**建库成本实测**：996 技能 → 3523 段，**1344s（22 min）**，对照 SR 同口径 9035s。

**test 终版（70/70，0 错误）**：
| 指标 | body-off | body-on 无升档 | body-on 升档（定稿） | SR |
|---|---|---|---|---|
| Hit@1 | 0.543 | 0.500 | 0.529 | 0.443 |
| Hit@5 | 0.686 | 0.714 | **0.743** | 0.743 |
| NDCG@10 | 0.405 | 0.428 | 0.463 | 0.471 |
| MRR | 0.604 | 0.587 | **0.622** | 0.567 |
| oracle_cover | 0.114 | 0.229 | **0.229** | 0.214 |
| recall@5 | 0.314 | 0.347 | 0.371 | 0.390 |
| p50 延迟 | 5.8s | 6.0s | 6.7s | 190.4s |

**误差归因（body-on 无升档时 Hit@1 回落 0.543→0.500，5 丢 2 得）**：
- A 类 4/5：body 语义近邻（initial-access/offensive-initial-access/frp-tunnel 等
  泛化或 sibling 技能）翻牌 CE 头部，原 top1 被挤到 #2 —— 深排已覆盖，属 CE 校准问题；
- B 类 2/5：原 top1 跌到 11/12 位，跌出浅排头部（CE 深度 10）未被精排。
- w=0.5 降权方案 dev 验证无效（增益全丢）弃用；**升深档规则**（keyword 强信号且
  body 通道有候选进浅排头部 → CE 10→40）dev 30 条全面最优，定为终版。
- 消融文件：hybrid_v2test.json（off）、hybrid_v2test_bodyon.json（on 无升档）、
  hybrid_v2test_bodyon_bump.json（终版）；dev 对应 *_dev_* 三份。

## 附：实验口径备忘（攻击域 A 组）

| 项 | 口径 |
|---|---|
| 语料 | 996 攻击技能库（四方法统一底座，hybrid 经 hybrid_server_996.py 限定） |
| 查询 | golden_set_v2 test 切分 70 条，相关性 3/2/1 分档 graded gain |
| SkillFlow | 官方 default_eval.json no-LLM；retriever top_k=100（官方 1000 针对 36K 池） |
| SkillRouter | 官方 run_open_model_eval.py；encoder/reranker 截断 512（官方 4096 的 CPU 适配） |
| AgentSkillOS | LLM 赛道，gpt-5.4-azure 经 Tensoris 网关，均值 15 次 LLM 调用/查询 |
| 指标 | Hit@K / Recall@5 / NDCG@10 / MRR，bootstrap CI95 (n=2000)；延迟=服务端 meta.latency_ms |
