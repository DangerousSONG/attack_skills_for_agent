# E05：效率与延迟对比

> 状态：待评审 | 语料 C2（36K，压力场景）| 查询 Q1 | 无需 LLM key | 前置：E02 索引已建

## 1. 目的与假设

在论文规模的 36K 语料上对比两套系统的工程效率：建库成本、查询延迟分布、常驻化收益。

- 假设 1：HY 查询延迟呈自适应分布（L1 命中亚秒、弱信号 13s 上限）；SF 固定三级延迟更均匀但均值高。
- 假设 2：HY 常驻服务（server.py）相比 CLI 冷启动避免每次 ~5s 的模型加载，批量场景优势明显；SF 以 python API 常驻为对照。

## 2. 测量项

| 项 | SF | HY |
|---|---|---|
| 建索引耗时 / 产物体积 / 峰值 RSS | FAISS+bge-base emb（36K） | TF-IDF+BM25 pkl + bge-m3 emb（36K） |
| 单查询延迟 p50/p95/max（87 条） | 分段：dense / 浅排 / 深排 | 分段：recall_ms / ce_ms（meta 自带） |
| 冷启动 vs 常驻 | CLI 单次 vs 进程内循环 | CLI 单次 vs `server.sh start` + curl |
| 串行吞吐 QPS | 进程内循环 87 条计时 | 常驻服务 87 条计时 |

## 3. 运行步骤（评审后执行）

```bash
# 建库计时：/usr/bin/time -v 包裹两侧 build 命令，记录 wall time / max RSS / du -sh
# 查询延迟：复用 E02 的批量适配器，逐查询写 latency 字段
# 常驻对比：bash skill-hybrid/server.sh start 后循环 curl；SF 用其 python API 循环调用
```

测量纪律：同一台机器、同一负载时段；每配置先 warmup 3 条再计时；嵌入模型差异（bge-base 768d vs bge-m3 1024d）属于系统固有设计，在报告中注明，不做归一化。

## 4. 指标与产出

- `outputs/efficiency_table.md`：上表全部数字
- `outputs/latency_cdf.md`：两系统查询延迟分位数表（p10/p50/p90/p95/p99/max）
- HY 的 `ce_depth_reason` 分布与延迟的关系（自适应分档是否生效）

## 5. 判定标准

- 以"达到各自最佳质量配置"为前提比较 p50 与 p95：HY p95 ≤ SF 三级链路 p95 即视为效率达标。
- 建库成本仅报告、不做胜负判定（一次性成本）。

## 6. 依赖与风险

- 依赖 E02 的 36K 索引（两侧）；若 E02 尚未跑，本实验顺延。
- 本机其他负载会污染延迟数据 → 跑前记录 `uptime`，异常值用中位数口径兜底说明。
