# E10：端到端 Agent pass-rate 对比（可选，Phase-2）

> 状态：待评审（默认不启动）| SkillsBench 87 任务端到端 | **需要 Docker + OPENAI_API_KEY，资源消耗大**

## 1. 目的

检索指标的终局验证：把"检索到的技能"真正注入 agent 执行环境，跑 SkillsBench 官方 verifier（pytest → 0/1 reward），比较 pass-rate。回答："检索优势能否转化为任务成功率优势？"

## 2. 实验臂（复用 SF 自带 Harbor 框架，`SF/benchmark/`）

| 臂 | 配置 | 说明 |
|---|---|---|
| B0 无技能 | `benchmark/config/default.json` | 基线 |
| B1 注入 GT | `skillsbench/2-inject-golden.json` | 上界（oracle） |
| B2 注入 SF 检索 | `skillsbench/3-inject-skillflow.json` | SF 端到端 |
| B3 注入 HY 检索 | 需新写 | `SkillFlowCodexAgent` 的 skill 解析处适配：调 HY HTTP API（`server.py`，top_k=5）取回 SKILL.md 注入容器 |

B3 适配点：`benchmark/agents/skill_injection_mixin.py` 的技能发现逻辑替换为对 HY `/search` 的调用（HY 已返回绝对路径与全文，注入格式与 SKILL.md 目录一致）。

## 3. 运行方式（评审且资源确认后执行）

```bash
cd SF
uv run python -m benchmark.scripts.cli run --config benchmark/config/default.json                    # B0
uv run python -m benchmark.scripts.cli run --config benchmark/config/skillsbench/2-inject-golden.json # B1
uv run python -m benchmark.scripts.cli run --config benchmark/config/skillsbench/3-inject-skillflow.json # B2
uv run python -m benchmark.scripts.cli run --config benchmark/config/skillsbench/6-inject-hybrid.json  # B3（新写）
```

注意：默认 config 中 `use_daytona: true` 需 Daytona 账号；改本地 Docker 需确认 harbor 后端配置。先用 `tasks.include_tasks` 限 10 个任务冒烟，再全量 87。

## 4. 指标与产出

- 各臂 pass-rate（reward=1 的任务占比）+ 每任务 verifier 日志
- 关键对比：B2 vs B3（检索系统差异的端到端传导）、B1 vs B2/B3（检索质量距 oracle 的差距）

## 5. 判定标准

- B3 ≥ B2 且接近 B1 → HY 检索优势成立且可传导到端到端。

## 6. 依赖与风险

- 依赖：Docker 守护进程、LLM key（agent 本身要调模型，费用与耗时均为全部实验之最）、Harbor 环境可用性。
- 单任务 agent 超时 600s，87 任务 × 4 臂为重负载运行，必须先 10 任务冒烟验证链路。
- 本实验不影响 E01-E09 的结论闭环，纯增量验证。
