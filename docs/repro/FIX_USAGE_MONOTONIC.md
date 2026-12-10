# 修复说明：恢复时保持 usage 单调（PR 描述草稿）

- 分支：`study`（本地）
- 类型：行为修复 + 可观测性增强
- 影响面：**仅恢复路径**（`_load_context` 且存在 checkpoint 时）；新 Run、首次执行、前端、数据库 schema 均不受影响

## 问题

系统有两处记录“已消耗”：

| 数据 | 写入时机 | 崩溃时的新鲜度 |
|---|---|---|
| `checkpoints` | 阶段边界（每 Run 3~5 次） | 旧 |
| `runs.usage_json` | 心跳约每 1 秒 | 新 |

`_load_context` 恢复时**只读 checkpoint**，于是账本会退回旧快照：崩溃前已刷新的 token、工具调用数被丢弃。

## 修复

1. `budgets.merge_usage(base, persisted)`：按字段取最大值（纯函数，可单测）；
2. `runtime._merge_persisted_usage(context, run)`：从 `runs.usage_json` 取 `usage` 后合并；
3. `USAGE_MERGE_ON_RESUME`（默认 `true`）：关闭后退回旧行为，用于紧急回滚；
4. 账本 JSON 损坏 / 非 dict 时**不阻塞恢复**，退回 checkpoint 快照。

## 验证

| 项 | 结果 |
|---|---|
| 单元测试（`merge_usage` 5 例 + `_merge_persisted_usage` 4 例） | 9 passed |
| 后端全量回归 | **163 passed, 2 skipped** |
| 前端生产构建 | 通过（2.66s） |
| 崩溃恢复实跑（kill → 等 100s → 重启，自动恢复） | 3 次，均正常完成 |
| 机制证据 | 崩溃前 `elapsed=33.5s`，恢复后 `elapsed=78.5s`（≈33.5 + 45），说明合并生效 |

## 已知行为变化（重要）

恢复时账本起点更高，**可能使原本能完成的 Run 提前触发预算上限**。

实测（`RUN_MAX_LLM_TOKENS=60000`，崩溃前 `tokens=6853`）：

```
恢复后 status=budget_exhausted, tokens=61284（> 60000）
```

| | 有合并 | 无合并 |
|---|---|---|
| 恢复起点 | 6853 | 0 |
| 重放消耗 | ~54.4k | ~54.4k |
| 最终账本 | 61.3k → 超限失败 | 54.4k → 完成 |

判断：**这是更正确的行为**。真实消耗确实是 61.3k，若按 54.4k 记账，崩溃一次即可“免除”已花预算，反复崩溃可无限超支。因此保留该行为，并在文档中说明。

回滚方式：`.env` 设 `USAGE_MERGE_ON_RESUME=false` 并重启。

## 未覆盖／后续

- 该修复**不减少**重复的外部检索开销：崩溃后仍会重放整个执行阶段（checkpoint 是阶段级）。要降低真实花费，需要「记录真实 provider 请求数」（可观测性）+ 幂等复用，见 `RECOVERY_EXPERIMENT.md` 的后续章节。
- 账本回退对**最终数值**的影响此前被高估（重放会补上消耗），详见 `RECOVERY_EXPERIMENT.md` 的两处更正。
