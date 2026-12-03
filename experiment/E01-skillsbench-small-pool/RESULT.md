# E01 实验结果深度分析报告

> 分析日期：2026-12-03 ｜ 数据来源：`outputs/per_query_*.jsonl`、`outputs/per_task/*.json`、`outputs/table.md`、`experiment/common/data/{gt.json, c1_hybrid.json}`
> 本报告在 [README.md](README.md) 第 9–11 节的基础上，增加了对原始产物的独立复算与多项新分析（孪生技能内容级审计、分层指标、难召回案例归因等）。

---

## 1. 实验设计回顾

| 项 | 内容 |
|---|---|
| 语料 C1 | SkillsBench 232 个技能（SF 侧确认全部入库，无空 description 被过滤） |
| 查询 Q1 | 87 个任务指令（`task.md` 的 `## Task` 正文） |
| GT | 每任务 1–7 个技能，共 232 个 GT 实例（1×23, 2×23, 3×20, 4×9, 5×6, 6×5, 7×1） |
| 公平约束 | SF 的 LLM query_gen/selector 全部关闭，纯检索对比 |

| 配置 | 管线 |
|---|---|
| SF-dense | bge-base-en-v1.5 稠密检索（top_k=1000），无重排 |
| SF-rerank | 同上 + MiniLM 浅排（1000 候选，512 字符截断）+ bge-reranker-v2-m3 深排（top-20，4096 字符） |
| HY-norce | L1 实体 + L2 关键词融合（BM25/TF-IDF + dense），无 L3 |
| HY-full | L1+L2+L3 自适应 CE 精排 |

**口径注意事项**：
1. SF-rerank 的 `deep_reranker.input_top_k` 从默认 100 缩减为 20（本机 CPU 算力所限，否则需 18h+）。深排只能重排浅排 top-20 的内部次序，SF-rerank 结果**略偏保守**。
2. table.md 中的 p50/p95 延迟受测量期间机器高负载（15–67/20 核）严重污染，不可用于效率结论。
3. 指标口径：hit@k = top-k 至少含 1 个 GT；R@k = 按任务平均的集合召回；all-found@k = top-k 含全部 GT。

---

## 2. 总体指标与排名

87 查询完整表（按 hit@1 排序）：

| 排名 | system | hit@1 | hit@3 | hit@5 | hit@10 | hit@20 | MRR@10 | nDCG@10 | R@20 | all-found@20 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | SF-dense | **0.7356** | 0.8506 | 0.8736 | 0.8966 | **0.9770** | **0.7964** | **0.7182** | **0.8971** | **0.7701** |
| 2 | HY-norce | 0.7126 | 0.8391 | 0.8506 | **0.9080** | 0.9540 | 0.7762 | 0.6887 | 0.8550 | 0.7241 |
| 3 | HY-full | 0.7011 | **0.8736** | **0.8966** | **0.9080** | 0.9655 | 0.7931 | 0.6964 | 0.8722 | 0.7471 |
| 4 | SF-rerank | 0.7011 | 0.8276 | 0.8391 | 0.8736 | 0.9195 | 0.7645 | 0.6622 | 0.7734 | 0.6092 |

**首个 GT 命中位次分布**（本报告复算）：

| system | rank=1 | rank 2–3 | rank 4–10 | rank 11–20 | >20（漏召） |
|---|---|---|---|---|---|
| SF-dense | 64 | 10 | 4 | 7 | 2 |
| SF-rerank | 61 | 11 | 4 | 4 | **7** |
| HY-norce | 62 | 11 | 6 | 4 | 4 |
| HY-full | 61 | **15** | 3 | 5 | 3 |

要点：
- SF-dense 的召回底座最好（仅 2 条查询 top-20 完全无 GT），这解释了它 hit@20=0.977 的来源。
- SF-rerank 漏召从 2 条恶化到 7 条——**浅排把 GT 压出 top-20 的实锤证据**（详见 §4）。
- HY-full 的 L3 把"首个命中"从 rank 4–10 区间（6→3）提到 rank 2–3（11→15），即 CE 精排主要在**打磨 top-3 精度**，与 §5 消融结论一致。

---

## 3. 核心对照：HY-full vs SF-rerank

| 指标 | HY-full | SF-rerank | 差值 | 判定（±2pp） |
|---|---|---|---|---|
| hit@1 | 0.7011 | 0.7011 | 0 | 打平 |
| MRR@10 | 0.7931 | 0.7645 | +2.9pp | HY 胜 |
| nDCG@10 | 0.6964 | 0.6622 | +3.4pp | HY 胜 |
| hit@3 | 0.8736 | 0.8276 | +4.6pp | HY 胜 |
| hit@5 | 0.8966 | 0.8391 | +5.8pp | HY 胜 |
| hit@20 | 0.9655 | 0.9195 | +4.6pp | HY 胜 |
| R@20 | 0.8722 | 0.7734 | **+9.9pp** | HY 胜 |
| all-found@20 | 0.7471 | 0.6092 | +13.8pp | HY 胜 |

按判定标准，**HY-full 端到端胜 SF-rerank**，除 hit@1 打平外全面领先，召回类指标优势最大（R@20 +9.9pp、all-found@20 +13.8pp）。考虑到 SF-rerank 因 input_top_k=20 略偏保守，该结论方向可信、幅度可能略有夸大，但 hit@1 打平、其余领先的格局不依赖此偏离（偏离只影响深排，不改变浅排损失）。

**top1 一致性**（本报告复算）：HY-full 与 SF-rerank 的 top1 仅 40/87 一致；两系统 top1 分歧且一方命中的 20 例中各胜 10 例，高度对称——头部排序上两者各有所长，没有谁系统性碾压谁。

---

## 4. 关键发现①：SF 的重排栈在小池通用域是负增益

SF-rerank 在**全部指标**上差于自家 SF-dense：

| 指标 | SF-dense | SF-rerank | 差值 |
|---|---|---|---|
| hit@1 | 0.7356 | 0.7011 | −3.5pp |
| hit@20 | 0.9770 | 0.9195 | −5.8pp |
| R@20 | 0.8971 | 0.7734 | **−12.4pp** |
| all-found@20 | 0.7701 | 0.6092 | −16.1pp |
| MRR@10 | 0.7964 | 0.7645 | −3.2pp |

**机制分析**：
1. **浅排瓶颈**：MiniLM（cross-encoder/ms-marco-MiniLM-L-6-v2）是 web QA 域训练的模型，且 `max_content_chars=512` 截断丢弃了 SKILL.md 大部分正文。它从 1000 个稠密候选中选 top-20 时把 GT 压出去——漏召查询从 2 条增至 7 条（§2 位次分布）。
2. **深排无法救回**：深排 input_top_k=20，只能重排浅排 top-20 的内部次序，被浅排丢掉的 GT 永久丢失。R@20 的 12.4pp 跌幅几乎全部由此造成。
3. top1 翻转 21 例中 9 升 12 降，净损 3 例——与 hit@1 差值（−3.5pp ≈ 3 例）吻合。

**结论**：SF 论文报告的 4 级漏斗收益依赖 LLM query_gen/selector（本实验按公平约束关闭）；纯 CE 重排栈在技能检索域（文档短、术语专、与 web QA 分布差异大）反而引入噪声。**这对 E05 有直接含义：评价 SF 时必须区分"检索架构收益"与"LLM 增强收益"。**

---

## 5. 关键发现②：HY 消融分析（L3 与 L1）

### 5.1 L3 CE 精排的增益（HY-full vs HY-norce）

| 指标 | HY-norce | HY-full | 差值 |
|---|---|---|---|
| hit@1 | 0.7126 | 0.7011 | −1.1pp（62→61，噪声级） |
| hit@3 | 0.8391 | 0.8736 | **+3.5pp** |
| hit@5 | 0.8506 | 0.8966 | **+4.6pp** |
| hit@10 | 0.9080 | 0.9080 | 0 |
| MRR@10 | 0.7762 | 0.7931 | +1.7pp |
| R@20 | 0.8550 | 0.8722 | +1.7pp |

L3 的价值定位清晰：**不改善 top-1，但显著提升 top-3/5 精度**。从位次分布看，它把首个命中从 rank 4–10（6 例）上提到 rank 2–3（+4 例）。top1 翻转 21 例中 9 升 9 降 3 平移，hit@1 的 −1.1pp 纯属平局抖动。若下游是"给 agent 喂 top-5 技能"的场景，L3 有实际价值；若只看 top-1，L3 的算力开销换不到收益。

### 5.2 自适应深度与弃权闸门

87 查询中 75 条 strong-keyword-signal、12 条 weak-signal（触发 abstain）。abstain 查询的 top1 分数均值 0.019（vs strong 组 0.615），说明闸门标定合理。但 **12 条 abstain 中 7 条 top1 仍命中 GT、10 条 top-5 命中**——弃权标志不影响输出候选，仅作元数据，未损害结果；反过来也提示这些"弱信号"查询的分数绝对值低但相对排序仍有效。

abstain 查询明细（首个 GT 位次）：enterprise-information-search(1)、exam-block-sequencing(1)、exoplanet-detection-period(1)、financial-modeling-qa(1)、offer-letter-generator(1)、paratransit-routing(1)、travel-planning(1)、energy-ac-optimal-power-flow(2)、jpg-ocr-stat(4)、reserves-at-risk-calc(4)、court-form-filling(6)、flink-query(漏召)。

### 5.3 假设 2 验证（L1 在通用域不触发）✓

- 87 条查询 `hit_layer` 全部 = l2，L1 短路 0 触发，系统按预期退化为 L2+L3 正常工作。
- 附带发现一个真实缺陷：唯一非空的 `l1_entities` 是 `invoice-fraud-detection` 匹配到攻击域技能 `crackmapexec-smb`——注册表别名 "cme" 被查询文本 `"vendor_name": "acme corp"` 中的 "a**cme**" 子串命中，**缺词边界检查**。虽未改变路由层、未影响结果，但说明 L1 别名匹配存在子串误报风险，建议 E04 用 empty-registry 变体量化其影响。

---

## 6. 关键发现③（本报告新增）：孪生技能是 hit@1 差距的主因

### 6.1 语料审计：SkillsBench 含大量字节级重复技能

对 C1 全部 232 个 SKILL.md 做 MD5 去重，发现同名孪生簇 15 个，其中多数是**字节级完全相同**的副本：

| 簇 | 实例数 | 字节级去重后 | 说明 |
|---|---|---|---|
| pdf | 11 | **2 种** | 10 份完全相同（7068B），横跨 court-form-filling、flink-query、invoice-fraud-detection 等 10 个任务 |
| xlsx | 13 | **3 种** | 11 份完全相同（10631B），横跨 financial-modeling-qa、shock-analysis-supply 等 11 个任务 |
| pddl-skills | 2 | 1 种 | pddl-airport-planning 与 pddl-tpp-planning 完全相同 |
| threejs | 2 | 1 种 | 完全相同 |
| economic-dispatch | 2 | 1 种 | 完全相同 |
| obj-exporter | 2 | 2 种 | 同名但内容不同（4576B vs 2055B） |
| 其余（dc-power-flow、docx、pptx、react-best-practices、seisbench-*、browser-testing 等） | 各 2–3 | 混合 | — |

**28/87（32%）的查询至少有一个 GT 存在字节级相同的孪生副本**。对这些查询，"召回哪个副本"在功能上等价，但现行指标只认 GT key——top1 归谁纯由同分平局的排序稳定性决定（复算证实：HY CE 给 pddl 孪生打出 0.899/0.899、0.802/0.802 完全相同的分数，SF 深排同样如此）。

### 6.2 名称级修正（命中其他任务的同名技能视为命中）

| system | 原始 hit@1 | top1 未命中中属同名孪生 | 修正 hit@1 |
|---|---|---|---|
| SF-dense | 0.7356 | 7 | **0.8161** |
| SF-rerank | 0.7011 | 6 | 0.7701 |
| HY-norce | 0.7126 | 9 | **0.8161** |
| HY-full | 0.7011 | 10 | **0.8161** |

三个系统的修正 hit@1 **完全相同**（71/87）。SF-dense 对 HY-full 的 3.5pp 表观优势全部来自平局 tie-break 运气。

### 6.3 内容级修正（更严格：仅字节级相同的副本视为等价命中）

名称级修正对 obj-exporter 这类"同名不同内容"的簇过于宽松。改用 MD5 判定等价后：

| system | 内容级 hit@1 | 内容级 hit@3 | 内容级 MRR@10 |
|---|---|---|---|
| SF-dense | 0.7586 | 0.8736 | 0.8216 |
| SF-rerank | 0.7471 | 0.8621 | 0.8028 |
| HY-norce | 0.7586 | 0.8621 | 0.8135 |
| **HY-full** | **0.7816** | **0.8966** | **0.8507** |

**内容级修正后 HY-full 跃居全场第一**，hit@1 反超 SF-dense 2.3pp，MRR@10 领先 2.9pp。原因是 HY-full 的 top1 虽常落在"错误"的副本 key 上，但该副本与 GT 字节相同——功能上完全正确；而其 L3 精排的真实精度优势（§5.1）在剔除平局噪声后显现。

**解读建议**：README 中"假设 1 部分成立（hit@1 未追平 SF-dense）"的判定偏保守。考虑孪生噪声后，更准确的表述是：**HY-full 的有效 top-1 精度与 SF-dense 相当甚至略优，假设 1 可判为成立**。后续实验（E04/E07/E08/E09）建议在指标脚本中直接加入内容级等价判定，或在语料构建期去重，避免 32% 的查询被平局噪声主导。

---

## 7. 分层分析（按任务 GT 数）

### 7.1 hit@1

| GT 数 | n | SF-dense | SF-rerank | HY-norce | HY-full |
|---|---|---|---|---|---|
| 1 | 23 | 14/23 | 13/23 | 13/23 | 13/23 |
| 2 | 23 | 15/23 | 16/23 | 14/23 | 15/23 |
| 3 | 20 | 18/20 | 14/20 | 19/20 | 15/20 |
| ≥4 | 21 | 17/21 | 18/21 | 16/21 | 18/21 |

GT=1 的任务对四系统都最难（57–61%）——单 GT 任务没有"多 GT 任一命中即算"的兜底，且孪生平局影响集中于此（pdf/xlsx 副本多是单 GT 任务的唯一 GT）。GT≥3 的任务 hit@1 升至 70–95%，但此时 hit@1 变得宽松，区分度下降。

### 7.2 R@20（集合召回）

| GT 数 | SF-dense | SF-rerank | HY-norce | HY-full |
|---|---|---|---|---|
| 1 | 0.913 | 0.870 | 0.870 | **0.913** |
| 2 | **0.913** | 0.717 | 0.870 | 0.891 |
| 3 | **0.883** | 0.767 | 0.833 | 0.833 |
| ≥4 | **0.875** | 0.736 | 0.844 | 0.844 |

SF-dense 在各层召回均最好（稠密底座 + 无浅排损失）；SF-rerank 在多 GT 任务上召回崩得最厉害（GT=2 时 0.717，浅排把同任务的多个 GT 一起压出 top-20）；HY-full 在 GT=1 追平 SF-dense，多 GT 任务略低 1–5pp。

---

## 8. 难召回案例归因（4 系统 top-20 全部漏召的 11 个 GT 实例）

| 任务 | 漏召 GT | 归因 |
|---|---|---|
| financial-modeling-qa | pdf | 孪生噪声：10 份字节相同副本，top-20 被其他副本占满 |
| flink-query | pdf | 同上 |
| invoice-fraud-detection | pdf | 同上 |
| jpg-ocr-stat | pdf | 同上 |
| simpo-code-reproduction | pdf | 同上 |
| shock-analysis-supply | xlsx | 孪生噪声：11 份字节相同副本 |
| fix-build-agentops | temporal-python-testing | 真实难点 |
| hvac-control | scipy-curve-fit | 真实难点 |
| mario-coin-counting | image-editing | 真实难点 |
| mars-clouds-clustering | parallel-processing | 真实难点 |
| powerlifting-coef-calc | senior-data-scientist | 真实难点 |

**11 个"硬漏召"中 6 个是 pdf/xlsx 孪生副本的 key 级漏召**（功能等价副本已被召回，仅 key 不匹配）；真正四系统都找不到的技能只有 5 个，多为通用命名技能（senior-data-scientist、image-editing、parallel-processing）——这类技能描述宽泛，与特定任务指令的语义距离天然较远。也就是说，**该语料上纯检索的召回天花板（内容级）约为 R@20 ≈ 0.97**，SF-dense 的 0.897 与 HY-full 的 0.872 距天花板各有 5–7pp 的真实空间。

---

## 9. top1 分歧案例（HY-full vs SF-rerank，机制层面）

20 例 top1 分歧双方各胜 10 例，约半数是孪生平局随机化，真正体现机制差异的代表：

- **HY 关键词融合抗 CE 噪声**（`fix-druid-loophole-cve`）：HY 靠 BM25/TF-IDF 精确命中 Druid/Java/CVE 词项把 GT `senior-java` 排到 top1（0.986）；SF 深排被通用"repo/package 安装"文本带偏，且 SF-dense 原本的 top1 命中是被自家 MiniLM 浅排压掉的。
- **HY CE 弱信号误排**（`threejs-structure-parser`、`dialogue-parser`）：HY 对弱信号查询整体打分极低（0.262，接近弃权）时 CE 相对排序不可靠；L2 关键词通道过度偏好通用词项（"text parser" 压过 GT `dialogue-graph`）。
- **多技能任务**（`invoice-fraud-detection`，GT 3 个）：HY top1 命中 `fuzzy-match`；SF top1 明显跑题且 top-5 出现 4 个 0.522 四联平局的 xlsx 孪生——SF 深排对"任务实例"维度无区分力。

---

## 10. 综合结论

1. **端到端判定**：HY-full 与 SF-rerank hit@1 打平（0.7011），MRR@10 +2.9pp、R@20 +9.9pp、all-found@20 +13.8pp，召回与排序质量全面领先——按判定标准 HY-full 胜，幅度温和且方向稳健。
2. **SF 的最佳形态是 dense-only**（hit@1 0.7356 为 key 级指标全场最高）；其 CE 重排栈在无 LLM query_gen/selector 时全面负增益（R@20 −12.4pp），浅排域不适配是主因。
3. **HY 的 L3 精排改善 top-3/5 而非 top-1**；L1 实体层在通用域按预期零触发（假设 2 ✓），但暴露别名子串误报缺陷（"acme" 误中 "cme"）。
4. **（本报告新增）语料孪生噪声主导 hit@1 差距**：32% 的查询含字节级重复 GT；内容级修正后 HY-full hit@1 = 0.7816 反超 SF-dense（0.7586）成为全场最优，README 中"假设 1 部分成立"应修正为"**假设 1 成立**"。
5. **改进方向**（按预期收益排序）：
   - 指标/语料层面：metrics.py 增加内容级等价判定，或建池时对字节级副本去重——消除 32% 查询的平局噪声（优先级最高，影响后续所有实验的判定口径）；
   - HY 层面：平局时引入任务路径先验、L1 别名加词边界、弱信号查询的 CE 降权；
   - SF 层面（若后续启用完整漏斗）：替换域适配的浅排模型或提高 `max_content_chars`。

---

## 附录 A：top1 一致性矩阵（87 查询，本报告复算）

|  | SF-dense | SF-rerank | HY-norce | HY-full |
|---|---|---|---|---|
| SF-dense | — | 41 | 47 | 38 |
| SF-rerank | 41 | — | 36 | 40 |
| HY-norce | 47 | 36 | — | 43 |
| HY-full | 38 | 40 | 43 | — |

四系统 top1 两两一致率仅 41–54%——各系统的头部排序逻辑差异显著，融合（如倒数排名融合 RRF）或有互补空间，可作 E09 的探索方向。

## 附录 B：HY-full top1 独有胜负（vs SF-dense）

HY-full 独有命中 9 例，SF-dense 独有命中 12 例；剔除孪生平局后两者实质相当（§6）。

## 附录 C：复算脚本说明

本报告所有"复算"数据均可由以下输入重现：`outputs/per_query_*.jsonl`（top-20 排序与分数）、`experiment/common/data/gt.json`（GT）、`experiment/common/data/c1_hybrid.json`（语料，MD5 用于内容级等价判定）。孪生簇审计见 §6.1，修正指标算法见 §6.2/6.3 表注。
