# 项目总结（一页纸）

## 这是什么

`deepresearch_agent_harness` 是一个面向长时研究任务的多智能体系统：以可恢复的 Agent Harness 为底座，驱动 `Context → Plan → Execute → Report → Verify → Replan` 闭环，接入 GraphRAG 与 Web 检索，用证据台账 + 完成门禁保证结论可追溯。

- 上游：https://github.com/SichengLong26/deepresearch_agent_harness（205 star / 37 fork）
- 本地：`C:\Users\NaThan\Desktop\HW1\deepresearch_agent_harness`，分支 `study`
- 我的角色：**复现 + 二次开发**（非原作者）

## 我做了什么

### 1. 端到端跑通并修正环境
- 精简依赖（`requirements-web.txt`），去掉 PyTorch 强依赖（嵌入模型改为惰性导入）
- 加固启动脚本：venv 解释器、node 直跑 vite、日志重定向、`taskkill /T` 释放端口
- 后端因 8000 被其他项目占用，改用 8001 + `frontend/.env.local`

### 2. 复现并量化（4 组实验）
| 实验 | 方法 | 结果 |
|---|---|---|
| 预算耗尽 | `RUN_MAX_TAVILY_CALLS=1` | `budget_exhausted`，修复前证据 0 条、修复后 10 条 |
| 崩溃恢复 | 40s 时 `taskkill` → 等租约过期 → 重启 | 自动恢复；重放产生 2 次真实 provider 请求（`cache_hits=0`） |
| 上下文压缩 | `scripts/evaluate_context_redundancy.py` | 7 证据/5 章节：暴露量 ↓77.39%、单章最大 ↓70.89%、覆盖率 100% |
| 暂停恢复 | `/pause` → `/resume` | 状态 `paused` 保留 `current_stage=executing`，checkpoint 版本递增 |

### 3. 修复 3 个缺陷（均已提交 + 验证）
| 修复 | 问题 | 验证 |
|---|---|---|
| usage 单调合并 | checkpoint 是阶段级、usage 是秒级，恢复会退出旧快照 | 新增开关 `USAGE_MERGE_ON_RESUME`；崩溃实验 + 边界实验 |
| 执行阶段早检查点 | 研究完成但未落库时崩溃 → 整段重放 | 检查点 v3 携带 answer(15840 字符)/5 结果，恢复跳过研究 |
| 预算异常延迟抛出 | 证据入账排在记账之后，耗尽时证据全丢 | 证据 0 → 10 条 |

- 全量回归：**170 passed, 2 skipped**；前端构建通过
- 共 8 个提交（`3be3a68` … `f5c1d1a`），每个提交含“问题/改法/验证”

### 4. 发现 6 处文档与实现不一致
1. `.gitignore` 忽略 `docs/` → README 的文档链接与交付测试必然失效
2. 交付测试校验的 87 个需求 ID 在仓库中零引用 → 该测试对发布版不可能通过
3. README 称 8 项契约检查，`deep_research` 实际 7 项（第 8 项仅 `plan_execute_report` 有条件追加）
4. README 称三种工作流，`WorkflowMode` 只有两种（`fusion` 未接入 Harness）
5. `tavily_calls` 是逻辑计数，不等于真实请求数（provider 另有 24h 磁盘缓存）
6. 租约 90 秒不续租、写入无 fencing（单进程部署不触发，多实例不安全）

## 关键认知（面试可讲）

- **门禁不可绕过**：`COMPLETED` 只能由 `runtime.py:346` 在 `verdict.passed` 成立时以 `contract_passed=True` 进入，`_transition` 恒传 `False`
- **恢复粒度 = checkpoint 粒度**：`executing` 存档在研究结束后，所以研究中途崩溃必然重放
- **幂等只覆盖“记录”不覆盖“调用”**：`tool_call_id` 用 uuid 生成，跨进程无法复用，重放仍会真实请求
- **先测量再优化**：加 `provider_requests` 之前，“是否重复花钱”只能猜

## 技术栈（实际用到的部分）

Python 3.12 / FastAPI / SQLAlchemy(async)+SQLite / Pydantic v2 / LangChain+LangGraph / React 18+TS+Vite / Tavily / DeepSeek `deepseek-flash`

## 已知边界

研究中途崩溃仍会重放；恢复后可能更早触顶预算；77.39% 依赖样本量不可外推；Neo4j 未配置（仅 web 模式）。

## 产出物

`docs/repro/`：4 份实验记录 + 2 份修复说明 + 索引。备份：`D:\backups\deepresearch_agent_harness.git`（裸仓库）与 `.bundle`（完整历史，克隆演练通过）。
