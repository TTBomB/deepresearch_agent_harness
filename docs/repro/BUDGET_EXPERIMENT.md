# 预算耗尽实验（诚实失败）

- 日期：2026-12-03
- 环境：Windows / Python 3.12.6 (.venv) / DeepSeek `deepseek-flash` / Tavily
- 改动：`RUN_MAX_TAVILY_CALLS` 20 → 1（仅此一项，实验后已恢复）

## 操作

1. 修改 `.env:66` 为 `RUN_MAX_TAVILY_CALLS = 1`
2. 重启后端（配置在应用启动时读取一次）
3. 前端提问：`对比 Tavily 和 SerpAPI 在定价、限流、数据新鲜度上的差异`

## 结果

| 观察点 | 实际值 |
|---|---|
| `status` | `budget_exhausted` |
| `error_code` | `BUDGET_EXHAUSTED` |
| `error_message` | `预算耗尽: tavily_calls=2 超过上限 1` |
| `usage.tavily_calls` | 2 |
| `usage.tool_calls` | 2 |
| `usage.llm_tokens` | 30832 |
| `usage.elapsed_seconds` | 45.92 |
| 契约检查记录 | 0 条（验证阶段未执行） |
| 证据台账 | 0 条 |
| 前端表现 | 「执行研究」卡片红色 `budget_exhausted` 徽标；报告卡片为空；白板出现 `run.budget_exhausted` |

## 关键发现 1：预算检查是「事后式」

`BudgetManager.consume_tool()` 是**先累加、后校验**（`budgets.py:78-82`）：

```python
self.usage.tool_calls += count
if tavily:
    self.usage.tavily_calls += count
self.assert_available()      # 此时已 +1，故错误的 observed 会超上限 1
```

而且它是在**工具已经执行完之后**才被调用（`runtime.py:597` 位于 `_persist_execution` 里，driver 已产出 `execution_records`）。
所以上限 1 的实际语义是「允许执行 2 次，第 3 次才会被拦」——超支的那一次已经产生了真实费用。

## 关键发现 2：预算异常会丢掉已完成的证据

`_persist_execution` 的执行顺序是：

```
L587-609  遍历 tool_calls → budget.consume_tool(...)  ← 抛出 BudgetExceeded
L611-...  driver.evidence_results() → evidence_ledger.record_results(...)  ← 永远没执行到
```

于是那次 run 出现了这种状态：**2 次搜索真的发生了、10 条结果真的抓回来了、费用真的扣了，但证据台账是 0 条**。
前端「迭代过程」显示「2 次搜索 · 10 条结果」，而「证据采集」显示「尚未采集到证据」——两者并不矛盾，是记账顺序造成的。

## 改进建议（可作为二次开发选题）

1. 把证据入账（`evidence_ledger.record_results`）移到 `consume_tool` 之前，或用 `try/finally` 保证「已执行完的工具调用一定落台账」；
2. 预算检查改为**事前预留**（执行前 `assert` + 预留额度），避免超支一次调用；
3. `consume_tool` 内部改为「先检查 `usage + count > limit` 再累加」，让 `observed` 不再超上限，日志更准确。

## 自测

1. 为什么 `observed=2` 而不是 `1`？
   → 先加后检：第 2 次调用先把计数加到 2，再与上限 1 比较，故报错信息里记录的是 2。
2. 为什么验证阶段一项都没跑？
   → run 在执行阶段就进入终态 `budget_exhausted`，状态机不会再迁移到 `verifying`。

## 修复后复测（2026-12-11）

改动：`_persist_execution` 里把 `budget.consume_tool()` 的 `BudgetExceeded` **先捕获挂起**，等工具台账与证据全部落库后再抛出（`runtime.py`）。

同样的实验条件（`RUN_MAX_TAVILY_CALLS=1`）：

| 指标 | 修复前 | 修复后 |
|---|---:|---:|
| `status` | `budget_exhausted` | `budget_exhausted` |
| `error_code` | `BUDGET_EXHAUSTED` | `BUDGET_EXHAUSTED` |
| **`evidence` 条数** | **0** | **10** |
| `tool_calls` 条数 | 0 | 2 |
| `provider_requests` | — | 2 |
| checkpoints | `…, budget_exhausted` | `context_building, planning, executing, budget_exhausted` |

结论：预算耗尽不再导致“已抓到的证据全部丢失”。这次 run 的花费现在可以审计——`evidence`、`tool_calls`、`provider_requests` 三者都在，且 `checkpoints` 里保留了执行阶段的快照（第 8 课 9A 的早检查点）。

行为边界：预算异常仍会让 run 进入 `budget_exhausted`（不改变失败语义），只是失败前把已经产生的事实写下来。
