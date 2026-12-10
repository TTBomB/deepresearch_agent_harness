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
