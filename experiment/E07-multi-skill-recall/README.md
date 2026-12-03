# E07：多技能任务集合召回对比

> 状态：已完成 | 语料 C1 × Q1 全量 87 任务按 GT 数量分组 | 无需 LLM key | 前置：E01

## 1. 目的与假设

SkillsBench 多数任务需要**多个技能协同**（如 travel-planning 需 5 个搜索类技能）。单条查询找回"一整套"技能比找回"一个"难得多，正是 SF selector（10→≤5）与 HY top-k 返回的设计动机。

- 假设 1：多技能任务上，HY 的 RRF 融合召回面更宽（词面+语义互补），R@10 set recall 更高。
- 假设 2：hit@1 相近时，HY 的 all-found@10 仍可能落后/领先——该指标对头部排序质量极敏感，是最严苛的区分器。

## 2. 数据准备

1. 复用 E01 的 `gt.json`，按 GT 数量分组：1 个 / 2-3 个 / ≥4 个，统计各组任务数（适配脚本先打印分布再跑）。
2. 复用 E01 全部 per-query 结果文件（SF-dense / SF-rerank / HY-norce / HY-full），无需重新检索。

## 3. 指标与产出

按分组 × 系统计算：

| 指标 | 定义 |
|---|---|
| set R@k | 单任务：top-k 中命中的 GT 数 / 该任务 GT 总数；组内取均值（k=5,10,20） |
| F1@k | top-k 命中率与召回率的调和均值（惩罚"多塞无关技能"） |
| all-found@k | 该任务**全部** GT 进入 top-k 才算 1（k=5,10） |
| first-miss 分析 | 每个任务列出排名最靠后的漏检 GT 及其 rank |

产出：`outputs/multi_skill_table.md`（3 组 × 4 系统 × 上列指标）+ 漏检案例分析 ≥5 条。

## 4. 判定标准

- ≥4 GT 组的 all-found@10 与 set R@10 为主判据。
- 若 HY 的 set R@10 高但 F1@10 低 → 说明 HY 倾向多召回，需在结论中区分"召回面"与"精确度"两个维度。

## 5. 依赖与风险

- 纯指标复算实验，零检索成本；依赖 E01 结果文件齐全。
- GT 数量以磁盘 `environment/skills/` 目录为准（12 个任务的 frontmatter required_skills 与目录名有个别不一致，已记录为 E08 素材）。

## 6. 实施细节

- 分析脚本：`experiment/E07-multi-skill-recall/analyze.py`（纯标准库），直接 import `experiment/common/metrics.py` 的 `load_jsonl` / `ranked_keys`（未改动 common/ 源文件），读取 E01 的 4 个 per-query 结果文件与 `gt.json`，一次性输出全部分组指标与 first-miss 明细。
- 运行：`python3 experiment/E07-multi-skill-recall/analyze.py`，产出 `outputs/multi_skill_table.md` 与 `outputs/multi_skill_raw.json`（含每任务每系统最靠后漏检 GT 的 rank，漏出 top-20 记为 >20）。
- 指标口径：set R@k = top-k 命中 GT 数 / 该任务 GT 总数（组内均值）；F1@k 中 precision = 命中数 / k；all-found@k 要求该任务全部 GT 进 top-k。

## 7. GT 数量分布（87 任务 / 232 技能）

| 分组 | 任务数 | 占比 |
|---|---|---|
| 1 个 GT | 23 | 26.4% |
| 2-3 个 GT | 43 | 49.4% |
| ≥4 个 GT | 21 | 24.1% |

多技能任务（GT≥2）共 64 个，占 73.6%，分组分析有足够样本量。

## 8. 完整结果

| 分组 | 系统 | R@5 | R@10 | R@20 | F1@5 | F1@10 | all-found@5 | all-found@10 |
|---|---|---|---|---|---|---|---|---|
| 1 个 (n=23) | SF-dense | 0.7826 | 0.8261 | 0.9130 | 0.2609 | 0.1502 | 0.7826 | 0.8261 |
| 1 个 (n=23) | SF-rerank | 0.7391 | 0.7826 | 0.8696 | 0.2464 | 0.1423 | 0.7391 | 0.7826 |
| 1 个 (n=23) | HY-norce | 0.7826 | 0.7826 | 0.8696 | 0.2609 | 0.1423 | 0.7826 | 0.7826 |
| 1 个 (n=23) | HY-full | 0.7391 | 0.7826 | 0.9130 | 0.2464 | 0.1423 | 0.7391 | 0.7826 |
| 2-3 个 (n=43) | SF-dense | 0.6705 | 0.7364 | 0.8992 | 0.4427 | 0.2952 | 0.4884 | 0.5581 |
| 2-3 个 (n=43) | SF-rerank | 0.6473 | 0.6938 | 0.7403 | 0.4252 | 0.2740 | 0.4419 | 0.5116 |
| 2-3 个 (n=43) | HY-norce | 0.6628 | 0.7171 | 0.8527 | 0.4410 | 0.2877 | 0.4186 | 0.4651 |
| 2-3 个 (n=43) | HY-full | 0.6822 | 0.7171 | 0.8643 | 0.4535 | 0.2877 | 0.3953 | 0.4651 |
| ≥4 个 (n=21) | SF-dense | 0.6002 | 0.7551 | 0.8754 | 0.5901 | 0.4982 | 0.0476 | 0.2857 |
| ≥4 个 (n=21) | SF-rerank | 0.4978 | 0.6023 | 0.7357 | 0.4922 | 0.4017 | 0.0476 | 0.2381 |
| ≥4 个 (n=21) | HY-norce | 0.5435 | 0.7222 | 0.8437 | 0.5384 | 0.4740 | 0.0476 | 0.3333 |
| ≥4 个 (n=21) | HY-full | 0.5971 | 0.7460 | 0.8437 | 0.5888 | 0.4876 | 0.0476 | 0.3810 |

## 9. First-miss 漏检案例分析

每个任务、每个系统取"排名最靠后的 GT"作为 first-miss 对象（rank >20 表示未进结果列表前 20，即彻底漏检；单元格格式为 `技能名#rank`）。挑选 8 个典型案例，含 HY 与 SF 表现相反的双向证据：

| query_id | n_gt | SF-dense | SF-rerank | HY-norce | HY-full | 结论方向 |
|---|---|---|---|---|---|---|
| energy-unit-commitment | 3 | milp-solver-workflow#>20 | milp-solver-workflow#>20 | milp-solver-workflow#8 | milp-solver-workflow#7 | HY 全胜，SF 两路全漏同一 GT |
| lake-warming-attribution | 4 | contribution-analysis#>20 | contribution-analysis#>20 | pca-decomposition#9 | pca-decomposition#8 | HY 全套进 top-10，SF 各漏 1 个 |
| energy-market-pricing | 4 | dc-power-flow#12 | economic-dispatch#>20 | economic-dispatch#18 | economic-dispatch#7 | HY-full 把它拉回 top-10，SF-rerank 压出 |
| drone-planning-control | 6 | motor-model-dynamics#6 | motor-model-dynamics#>20 | motor-model-dynamics#7 | motor-model-dynamics#8 | SF-rerank 把 dense 已命中项压出 |
| crystallographic-wyckoff-position-analysis | 2 | sympy#14 | sympy#>20 | sympy#2 | sympy#6 | HY 显著更好 |
| sec-financial-report | 2 | fuzzy-name-search#2 | fuzzy-name-search#>20 | fuzzy-name-search#2 | fuzzy-name-search#2 | 仅 SF-rerank 翻车（rerank 反噬） |
| suricata-custom-exfil | 3 | suricata-rules-basics#3 | pcap-triage-tshark#3 | pcap-triage-tshark#>20 | pcap-triage-tshark#>20 | SF 胜：HY 两路彻底漏同一 GT |
| fix-erlang-ssh-cve | 6 | find-bugs#8 | senior-security#7 | senior-security#>20 | senior-security#>20 | SF 胜：HY 两路彻底漏 senior-security |

观察：SF-rerank 是漏检重灾区（8 例中 4 例把 SF-dense 已命中项压出 top-20），重排倾向把"与 query 词面相似度高"的同族技能堆在头部、挤掉套装中词面不典型的成员；HY 的 RRF 融合在多数案例中能保住这类成员，但 suricata / erlang 两例说明 HY 对安全/运维类术语特化的技能名也有盲区。

## 10. 结论（对照假设与判定标准）

- **假设 1（HY 召回面更宽）未证实**：三个分组里 SF-dense 的 set R@k 在 k=10/20 均不低于 HY（≥4 组 R@10：SF-dense 0.7551 vs HY-full 0.7460；R@20：0.8754 vs 0.8437）。RRF 融合并未带来更宽的平均召回面。
- **假设 2（all-found 是最严苛区分器）证实，且方向有利于 HY-full**：≥4 组 all-found@10 HY-full 0.3810 为全场最高（SF-dense 0.2857、SF-rerank 0.2381）。即 HY-full 平均召回略低，但"整套全部进 top-10"的完整命中能力最强——它把 GT 更集中地排在头部，漏检时则漏得更整。召回面（R@k）与精确度/完整度（F1、all-found）两个维度确实分离。
- **SF-rerank 在多技能任务上是有害的**：相比 SF-dense，2-3 组 R@10 降 4.3pt、R@20 降 15.9pt；≥4 组 R@10 降 15.3pt、all-found@10 降 4.8pt。重排器破坏技能集合的多样性，是 SF 侧最大失分来源。
- **F1 维度**：HY-full 在 2-3 组 F1@5 最高（0.4535），≥4 组 F1@5/F1@10 与 SF-dense 基本持平（0.5888/0.4876 vs 0.5901/0.4982），不存在"HY 多召回导致 F1 崩塌"的现象；各系统返回数相同，precision 端公平。
- **总判**：单技能任务四家基本持平（SF-dense 略优）；多技能任务上，要"平均召回面"选 SF-dense，要"整套一次拿全"（主判据 all-found@10）选 HY-full；SF-rerank 不适合多技能场景。
