# E07 多技能任务集合召回对比 — 实验结果分析

> 数据来源：`outputs/multi_skill_table.md` / `outputs/multi_skill_raw.json`（复用 E01 的 per-query 检索结果，纯指标复算，87 任务 / 232 GT 技能）

## 1. 实验背景与目的

SkillsBench 中多数任务需要**多个技能协同完成**。E07 将 87 个任务按 GT（ground-truth）技能数量分三组，考察 4 个检索系统"一次找回一整套技能"的能力：

| 系统 | 说明 |
|---|---|
| SF-dense | 稠密向量检索（无重排） |
| SF-rerank | 稠密检索 + 重排 |
| HY-norce | 混合检索（RRF 融合，无 cross-encoder） |
| HY-full | 混合检索完整管线（RRF + cross-encoder） |

核心指标：**set R@k**（召回面）、**F1@k**（精确度）、**all-found@k**（整套完整性，最严苛）。

### GT 数量分布

| 分组 | 任务数 | 占比 |
|---|---|---|
| 1 个 GT | 23 | 26.4% |
| 2-3 个 GT | 43 | 49.4% |
| ≥4 个 GT | 21 | 24.1% |

多技能任务（GT≥2）共 64 个，占 **73.6%**——多技能召回是主流场景，样本量充足。

## 2. 完整结果

| 分组 | 系统 | R@5 | R@10 | R@20 | F1@5 | F1@10 | all-found@5 | all-found@10 |
|---|---|---|---|---|---|---|---|---|
| 1 个 (n=23) | SF-dense | 0.7826 | **0.8261** | **0.9130** | 0.2609 | 0.1502 | 0.7826 | **0.8261** |
| 1 个 (n=23) | SF-rerank | 0.7391 | 0.7826 | 0.8696 | 0.2464 | 0.1423 | 0.7391 | 0.7826 |
| 1 个 (n=23) | HY-norce | 0.7826 | 0.7826 | 0.8696 | 0.2609 | 0.1423 | 0.7826 | 0.7826 |
| 1 个 (n=23) | HY-full | 0.7391 | 0.7826 | **0.9130** | 0.2464 | 0.1423 | 0.7391 | 0.7826 |
| 2-3 个 (n=43) | SF-dense | 0.6705 | **0.7364** | **0.8992** | 0.4427 | 0.2952 | **0.4884** | **0.5581** |
| 2-3 个 (n=43) | SF-rerank | 0.6473 | 0.6938 | 0.7403 | 0.4252 | 0.2740 | 0.4419 | 0.5116 |
| 2-3 个 (n=43) | HY-norce | 0.6628 | 0.7171 | 0.8527 | 0.4410 | 0.2877 | 0.4186 | 0.4651 |
| 2-3 个 (n=43) | HY-full | **0.6822** | 0.7171 | 0.8643 | **0.4535** | 0.2877 | 0.3953 | 0.4651 |
| ≥4 个 (n=21) | SF-dense | **0.6002** | **0.7551** | **0.8754** | **0.5901** | **0.4982** | 0.0476 | 0.2857 |
| ≥4 个 (n=21) | SF-rerank | 0.4978 | 0.6023 | 0.7357 | 0.4922 | 0.4017 | 0.0476 | 0.2381 |
| ≥4 个 (n=21) | HY-norce | 0.5435 | 0.7222 | 0.8437 | 0.5384 | 0.4740 | 0.0476 | 0.3333 |
| ≥4 个 (n=21) | HY-full | 0.5971 | 0.7460 | 0.8437 | 0.5888 | 0.4876 | 0.0476 | **0.3810** |

## 3. 关键发现

### 3.1 单技能任务（n=23）：四家基本持平

- R@10 区间仅 0.78–0.83，差异 ≤4.4pt，无实质区分度。
- SF-dense 略优（R@10 0.8261、R@20 0.9130），重排与混合检索均无收益。
- 单技能场景下"召回即命中"，all-found@k 与 R@k 数值完全相同，不构成区分。

### 3.2 多技能任务：召回面 vs 完整度两个维度分离

**(a) 平均召回面（set R@k）：SF-dense 全场最强，假设 1（HY 召回面更宽）未证实。**

- ≥4 组 R@10：SF-dense 0.7551 > HY-full 0.7460 > HY-norce 0.7222。
- ≥4 组 R@20：SF-dense 0.8754 vs HY 两路 0.8437。
- RRF 融合并未带来更宽的平均召回面。

**(b) 整套完整命中（all-found@10）：HY-full 在大集合上反超，假设 2 证实且方向利于 HY-full。**

- ≥4 组 all-found@10：**HY-full 0.3810 全场最高**，领先 SF-dense（0.2857）9.5pt、SF-rerank（0.2381）14.3pt。
- 即 HY-full 平均召回略低，但 GT 排布更集中靠前——"要么整套拿全，要么整漏"；SF-dense 召回面宽但集合成员分散在 top-10 之外。
- 2-3 组例外：SF-dense all-found@10 0.5581 领先 HY-full 0.4651，HY 的优势集中在 ≥4 的大集合场景。

### 3.3 SF-rerank 在多技能任务上明确有害

相比 SF-dense：

| 分组 | R@10 Δ | R@20 Δ | all-found@10 Δ |
|---|---|---|---|
| 2-3 个 | −4.3pt | **−15.9pt** | −4.7pt |
| ≥4 个 | **−15.3pt** | −14.0pt | −4.8pt |

重排器倾向把与 query 词面相似度高的同族技能堆在头部，挤掉套装中"词面不典型"的成员，破坏集合多样性，是 SF 侧最大失分来源。first-miss 案例中有 4/8 例是 SF-rerank 把 SF-dense 已命中的 GT 压出 top-20。

### 3.4 F1 维度：HY 不存在"多召回导致精确度崩塌"

- HY-full 在 2-3 组 F1@5 最高（0.4535）。
- ≥4 组 F1@5/F1@10 与 SF-dense 基本持平（0.5888/0.4876 vs 0.5901/0.4982）。
- 各系统返回数相同，precision 端公平，"HY 倾向多召回"的担忧不成立。

## 4. First-miss 漏检案例分析

每个任务/系统取排名最靠后的 GT（rank >20 表示彻底漏检），8 个典型案例：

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

**观察：**

- **SF-rerank 是漏检重灾区**：8 例中 4 例把 SF-dense 已命中项压出 top-20（energy-market-pricing、drone-planning-control、crystallographic、sec-financial-report），rerank 反噬是稳定现象而非偶发。
- **HY 的 RRF 融合在多数案例中能保住"词面不典型"的套装成员**（如 milp-solver-workflow、sympy）。
- **HY 也有盲区**：suricata / erlang 两例中 HY 两路彻底漏掉安全/运维类术语特化的技能名（pcap-triage-tshark、senior-security），而 SF 至少一路能保住——词面匹配对领域术语技能名仍有价值。
- 两方向证据都存在，说明 HY 与 SF 的漏检模式互补，不存在一家全包。

## 5. 结论（对照假设与判定标准）

| 假设 | 判定 | 证据 |
|---|---|---|
| 假设 1：HY 的 RRF 融合召回面更宽 | **未证实** | 三个分组中 SF-dense 的 set R@10/R@20 均不低于 HY（≥4 组 R@10：0.7551 vs 0.7460） |
| 假设 2：all-found 是最严苛区分器 | **证实，方向利于 HY-full** | ≥4 组 all-found@10：HY-full 0.3810 全场最高（SF-dense 0.2857、SF-rerank 0.2381） |

**总判：**

1. **单技能任务**：四家基本持平，SF-dense 略优，无需混合检索。
2. **多技能任务**："召回面"与"完整度"两维度分离——
   - 追求**平均召回面**（set R@k）→ 选 **SF-dense**；
   - 追求**整套一次拿全**（主判据 all-found@10，尤其 ≥4 个 GT 的大集合）→ 选 **HY-full**。
3. **SF-rerank 不适合多技能场景**：重排破坏集合多样性，各指标全面劣于 SF-dense，应避免在多技能召回链路中使用。
4. **HY 盲区提示**：安全/运维类术语特化技能名召回存在漏洞，可作为后续混合检索词面通道增强（如领域同义词、技能名归一化）的改进方向。
