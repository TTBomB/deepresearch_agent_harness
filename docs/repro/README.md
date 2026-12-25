# 复现与修复记录（索引）

本目录记录对 `deepresearch_agent_harness` 的复现实验与代码改动。每份文档都包含**可复现命令、原始数据、结论与边界**。

## 实验类

| 文档 | 答的问题 | 关键数据 |
|---|---|---|
| [BUDGET_EXPERIMENT.md](BUDGET_EXPERIMENT.md) | 预算耗尽时系统会怎样？ | 修复前 `evidence=0`；修复后 `evidence=10` |
| [RECOVERY_EXPERIMENT.md](RECOVERY_EXPERIMENT.md) | 崩溃恢复会不会重复执行？ | 崩溃前无任何落库；恢复后整段重放 |
| [CONTEXT_REDUNDANCY_REPORT.md](CONTEXT_REDUNDANCY_REPORT.md) | 上下文压缩机制能复现吗？ | 7 证据/5 章节：暴露量 ↓77.39%（README 声称 ↓93.58%，条件不同） |
| [PROVIDER_METRICS.md](PROVIDER_METRICS.md) | 重放到底有没有重复请求？ | 恢复后 `provider_requests=2`、`cache_hits=0` |

## 修复类

| 文档 | 改动 | 验证 |
|---|---|---|
| [CHECKPOINT_RECOVERY.md](CHECKPOINT_RECOVERY.md) | 保留调用 ID 和证据关联，修复早期少计、晚期重复计数及重规划恢复 | 7 组对照全部通过，另有 12 组扩展回归和 2 份历史快照重放 |
| [FIX_USAGE_MONOTONIC.md](FIX_USAGE_MONOTONIC.md) | 恢复时 usage 按字段取最大值（账本不回退），附开关 `USAGE_MERGE_ON_RESUME` | 163→170 tests；崩溃实验；预算边界实验 |
| [PROVIDER_METRICS.md](PROVIDER_METRICS.md) | 新增 `provider_requests` / `provider_cache_hits` 计量 | 相同 provider 调用 → `requests=1, cache_hits=1` |

## 代码改动一览（`git log`）

| 提交 | 内容 |
|---|---|
| `3be3a68` | 让 `docs/repro` 可被 git 跟踪（原 `.gitignore` 把 `docs/` 全忽略） |
| `ffee8cf` | 交付测试在 `docs/` 缺失时跳过，而不是必然失败 |
| `ddb05f0` | 恢复时 usage 单调合并（账本不回退） |
| `a14acf1` | provider 级计量（真实请求 / 缓存命中） |
| `99405ab` | 首次用新指标测量崩溃重放 |
| `b6a8547` | 执行阶段早检查点：研究完成即存档，恢复可跳过研究 |
| `e7baf18` | 预算耗尽前先把工具台账与证据落库 |
| `4d4fc37` | 复现执行检查点前后的 4 组计量偏差 |
| `2710753` | 按原始调用 ID 恢复证据和预算，补齐覆盖检查 |
| `0959e68` | 增加部分落库、重规划、混合工具和旧快照测试 |

## 已知边界（不要过度宣称）

| 边界 | 说明 |
|---|---|
| 研究**进行中**崩溃仍会重放 | `DeepResearchTool.thinking_stream` 是 `for iteration in range(...)` 的 LLM 循环，没有“从第 N 轮继续”的接口；要根治需改造循环 |
| 恢复后可能更早触顶预算 | `USAGE_MERGE_ON_RESUME` 让账本单调，代价是崩溃前的消耗也计入；可用 `.env` 关闭 |
| 77.39% 不是通用结论 | 强依赖证据条数与预算阈值；README 的 93.58% 对应 58 条证据且触发了递归摘要 |
| 交付测试的 87 个需求 ID 在仓库中零引用 | 即使补齐 `docs/acceptance/` 也无法自然通过 |
| 单进程部署 | `FASTAPI_WORKERS=1` + SQLite；租约/fencing 的多实例风险当前不触发 |

## 本地环境

- Python 3.12.6（`.venv`，见 `requirements-web.txt`）
- 后端 `127.0.0.1:8001`（8000 被其他项目占用，`frontend/.env.local` 指向 8001）
- 模型 `deepseek-flash`，检索 Tavily，Neo4j 未配置（web 模式）
