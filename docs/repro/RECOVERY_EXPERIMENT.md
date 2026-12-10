# 崩溃恢复实验（实验 B）

- 日期：2026-12-07
- 环境：本地后端 :8001（SQLite），`AUTO_RESUME_RUNS=true`，`lease_seconds=90`（默认）
- 手法：run 进入 `executing` 约 20 秒后 `taskkill /F` 杀掉后端进程，等 100 秒（租约过期），再重启后端，**不手工调用 resume**

## 事件时间线

| 时间（UTC） | 事件 |
|---|---|
| 16:39:54 | `run.queued` |
| 16:40:05 | `run.stage_changed` → `executing` |
| 16:40:06 / 16:40:18 | `agent.progress`（执行阶段进行中） |
| 16:40:20 左右 | **进程被杀**。此时 `tokens=16824`、`tavily=0`、`evidence=0`、`tool_calls=0` |
| 16:42:15 | `run.interrupted`（`startup_recovery` 标记，租约已过期） |
| 16:42:15 | `run.resumed`（`AUTO_RESUME_RUNS=true` 自动调度） |
| 16:43:37 | 两条 `tool_calls` 落库（恢复后重新执行） |
| 16:44 左右 | `completed` |

## 最终数据

| 指标 | 值 |
|---|---|
| `status` | `completed` |
| `usage.tavily_calls` | 2 |
| `usage.tool_calls` | 2 |
| `usage.llm_tokens` | 50387 |
| `usage.elapsed_seconds` | 72.7 |
| `evidence` 行数 | 7（无重复） |
| `tool_calls` 行数 | 2（时间戳全部在 16:43:37，即恢复之后） |

## 结论 1：自动恢复链路成立

杀掉进程后无需人工干预：租约过期 → `startup_recovery` 标记 `interrupted` → 自动重新调度 → 从最新 checkpoint（`planning`）继续执行，最终完成。

## 结论 2：崩溃前的检索被重复执行（费用翻倍）

崩溃时 `tavily=0 / tool_calls=0 / evidence=0`，因为：

- `_persist_execution`（写 tool_calls、evidence）只在 `driver.execute()` **整个阶段结束后**调用（`runtime.py:197`）；
- `consume_tool` 也在这个函数里（L597）。

所以崩溃前已经发出的 Tavily 调用（从 `agent.progress` 两次、`tokens=16824` 可推断至少完成了一次检索）**在数据库里没有任何痕迹**。恢复后整个执行阶段重跑，又做了 2 次检索。

真实费用 ≈ 崩溃前 N 次 + 恢复后 2 次；系统只记录 2 次。

> **2026-12-10 更正**：上述"费用翻倍"的表述证据不足，需降级为"无法确认"。
> 原因有三：
> 1. `usage.tavily_calls` 是**逻辑调用计数**（每次 `_persist_execution` 里 `consume_tool(tavily=True)` +1），
>    而一次 `deep_research` 工具调用内部可能发出多次 provider 请求，二者不是一回事；
> 2. Tavily provider 自带磁盘缓存（`cache/tavily/`，TTL 86400 秒），缓存的命中情况未记录；
> 3. 崩溃前那次执行没有任何持久化痕迹，因此**既不能证明它发出过请求，也不能证明它没有**。
>
> 可以确定的只有一条：**崩溃前的执行对系统完全不可见**——这本身就是缺陷（缺少可观测性），
> 但在补上 provider 级计量之前，不应断言"钱花了两遍"。


## 结论 3（新发现）：token 账本会回退，统计低估实际消耗

- 崩溃前心跳已经把 `tokens=16824` 写进 `runs.usage_json`（`_run_with_heartbeat` 每秒刷新）；
- 但恢复时 `_load_context` **只从 checkpoint 恢复**（`runtime.py:450-462`），而最新 checkpoint 是 `planning`，其中 `budget_usage.llm_tokens = 0`；
- 因此恢复后从 0 重新累计，最终记录 50387。

实际消耗 ≈ 16824 + 50387 ≈ 67k，系统账本记录 50k，**低估约 25%**。

> **2026-12-10 更正（更根本）**：这个"低估 25%"的归因不成立。
> 恢复时 checkpoint 停在 `planning`，因此**整个执行阶段会被重放**，重放本身又花掉接近一整轮 token（实测 ~55k）。
> 也就是说：账本虽然从 0 重算，但重算出来的数已经接近"重放这一轮"的真实消耗，
> 与"崩溃前那 16.8k"相比并非简单相加关系。
>
> 实测验证（2026-12-10，`run_7cfb6abf…`）：崩溃前 `tokens=36869`，恢复后最终 `55748`；
> 由于重放消耗（~55k）远大于崩溃前消耗（36.9k），**无论是否合并 usage，最终账本都接近 55k**。
> 因此该场景无法用 token 数区分"修复是否生效"。
>
> 修正后的结论：
> 1. **账本回退的影响被高估**：账本数值大致仍能落在正确量级（因为重放补上了消耗）；
> 2. 真正的损失是**重复的外部花费**（同一批检索付两次钱），而这部分**在系统里完全不可见**；
> 3. 因此优先级应调整为：先补可观测性（记录真实 provider 请求数），再做幂等复用；
>    `merge_usage` 保留为"账本单调性"的防御性修复，不宣称显著业务收益。


## 可做的修复（第 8 课候选，均可量化验收）

1. **执行阶段内细粒度 checkpoint**：每完成一个 Task 就保存一次，崩溃后只重跑未完成的任务；
2. **工具调用即时落库**：把 `prepare_tool_call` 提到调用之前，恢复时按 `tool_call_id` 直接复用结果，避免重复计费；
3. **恢复时合并 usage**：`_load_context` 用 `max(checkpoint.usage, run.usage_json)` 修正账本，保证账实相符；
4. 顺带：`_persist_execution` 里证据入账放在预算记账之前（对应 `BUDGET_EXPERIMENT.md` 的发现）。

验收标准：同一个问题崩溃一次后，`tavily_calls` 增量 ≤ 1，且 `tokens` 记录值 ≥ 崩溃前记录值。
