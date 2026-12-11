# provider 级计量（8.2）

- 日期：2026-12-10
- 目的：区分「逻辑工具调用」与「真实检索请求 / 缓存命中」，让“崩溃后是否重复花钱”可被测量

## 背景

之前只有 `usage.tool_calls` 与 `usage.tavily_calls`，二者都是**逻辑计数**：

- 一次 `deep_research` 工具调用内部可能发出多次 provider 请求；
- Tavily provider 自带 24 小时磁盘缓存（`cache/tavily/`），命中时不产生网络请求与费用。

因此“崩溃后重跑是否重复付费”无法用现有数字回答。

## 改动

| 文件 | 改动 |
|---|---|
| `retrieval/tavily_provider.py` | 新增 `stats = {"requests", "cache_hits"}`，在 `search()` 的命中/未命中分支累加 |
| `retrieval/base.py` | 新增 `provider_counters()`：递归解包 `_LazyProvider → TimeoutBoundProvider → 具体 provider`，取最内层计数 |
| `harness/workflow.py` | `DeepResearchDriver` 创建时快照计数，`provider_stats()` 返回本 Run 的差值 |
| `harness/budgets.py` | `BudgetUsage` 新增 `provider_requests` / `provider_cache_hits`；`observe_provider_stats()` 用 `max` 幂等写入 |
| `harness/runtime.py` | `_persist_execution` 末尾把差值并入 usage |

## 验证

### 1. 单元测试（5 个）

`tests/harness/test_provider_stats.py`

- 计数器单调（只增不减）
- driver 差值计算正确
- 无 provider 时返回空
- 计数被重置时不出现负数
- `BudgetUsage` 新字段默认 0

### 2. 直接对 provider 连打两次相同参数

```python
call 1: results=3 counters={'requests': 1, 'cache_hits': 0}
call 2: results=3 counters={'requests': 1, 'cache_hits': 1}
```

证明缓存与计数器都生效。

### 3. 端到端（REST API）

```
新问题   : status=completed requests=2 cache_hits=0 tool_calls=2
同一问题 : status=completed requests=2 cache_hits=0 tool_calls=2
```

**注意**：同一句用户问题第二次仍然 `cache_hits=0`，原因是 `deep_research` 工具会**改写底层检索 query**（两次 run 实际发出的 query 不同），而不是缓存失效。要测缓存命中，必须保证 provider 级参数完全一致。

## 结论与意义

1. `tool_calls`/`tavily_calls` 不能代表真实请求数，新字段才是；
2. 崩溃恢复实验从此可以回答“重放是否真的打了外部 API”，而不是只能看到“逻辑调用”；
3. 同样的分析也说明：**用户视角的“同一问题”不等于 provider 视角的“同一请求”**，缓存能否命中取决于工具生成的 query。

## 后续

- 用新字段重做一次崩溃实验，对比 `provider_requests` 在崩溃前后是否翻倍（需要先把 `tool_calls` 与 `provider_requests` 分开看）；
- 若要减少重复付费，需要在 driver 层缓存“任务 → 结果”，而不是依赖 provider 的 query 级缓存。

## 崩溃实验（2026-12-11，使用新指标）

流程：发起 run → 40 秒后 `taskkill` → 等 100 秒（租约过期）→ 重启（自动恢复）→ 等待完成。

| 观测点 | 崩溃前 | 恢复后 |
|---|---:|---:|
| 阶段 | `executing` | `completed` |
| `tokens` | 21302 | 59544 |
| `provider_requests` | **0**（未落库） | **2** |
| `provider_cache_hits` | 0 | **0** |
| `tool_calls` | 0 | 2 |
| `evidence` 行数 | 0 | 10 |

事件：`run.interrupted` → `run.resumed` → 2×`tool.completed` → 10×`evidence.added` → `run.completed`。

**结论（首次被直接测量）**：

1. 恢复后 `provider_requests=2` 且 `cache_hits=0` —— **重放确实重新打了 2 次真实网络请求**，不是“逻辑调用”也不是“命中缓存”。此前“崩溃导致重复外部请求”只能靠推断，现在有直接数字；
2. 崩溃前那一次执行的请求数仍为 0（`_persist_execution` 未执行），**外部花费对系统不可见**这一缺陷依旧存在；
3. `cache_hits=0` 说明重放没有命中缓存，原因可能是：工具改写 query（两次请求参数不同），或崩溃前的搜索尚未完成、缓存未写入。

## 9A：执行阶段早检查点（2026-12-11）

### 问题

`executing` 的 checkpoint 原本在「落库 + 证据覆盖检查」之后才写。若进程在**研究已完成、但尚未落库**的窗口崩溃，恢复时会从 `planning` 重放，导致整段研究重跑、provider 请求重复。

### 改动

`runtime.py` EXECUTING 分支：`driver.execute()` 返回后**立即**保存一次 checkpoint，再做 `_persist_execution`。

```python
await self._assert_not_cancelled(context)
context.workflow_state = driver.snapshot()      # 含 answer / results
context.budget_usage = budget.usage
await self.checkpoints.save(context, "executing")   # ← 新增：先存档
await self._persist_execution(context, driver, budget)
```

### 验证

- 一次正常 run 的检查点序列：`context_building → planning → executing(v3) → executing(v4) → reporting → verifying → completed`
- **v3 的 `workflow_state` 中 `answer` 长度 15840、`results` 5 条**
- 单测 `tests/harness/test_answered_run_skips_research.py`：答案已存在时 `execute()` 不触碰研究工具（2 passed）

### 效果边界（必须写清）

| 崩溃位置 | 修复前 | 修复后 |
|---|---|---|
| 研究已完成、落库/覆盖检查中 | 从 `planning` 重放，重跑研究 | 从 v3 恢复，**跳过研究，0 次 provider 请求** |
| 研究进行中 | 从 `planning` 重放 | **不变，仍会重跑** |

研究进行中的重放无法通过“加缓存”解决：`DeepResearchTool.thinking_stream` 内部是 `for iteration in range(max_iterations)` 的 LLM 驱动循环（`deep_research_tool.py:890`），没有“从第 N 轮继续”的接口。要做到真正的断点续研，必须改造该循环（持久化每一轮的查询与结果，并支持按轮恢复）——属于架构级改动，未包含在本次范围内。

### 代价

每个 run 多一条 checkpoint（`executing` 出现两次），单条约数十 KB；相对其带来的重放避免，成本可忽略。


## 备份（同日）

- 本地裸仓库：`D:\backups\deepresearch_agent_harness.git`（`study` / `main` 两个分支）
- 单文件备份：`D:\backups\deepresearch_2026-12-11.bundle`（1.75MB，完整历史，已用 `git clone` 演练恢复成功）
- 说明：原克隆为 shallow，已执行 `git fetch --unshallow` 补齐历史；`origin` 是上游作者的仓库，不可推送，故使用 `backup` 远程。
