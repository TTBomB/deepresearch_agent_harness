# 面试工具包

## 一、简历三条（中文版）

> **多智能体研究系统复现与二次开发**　Python / FastAPI / LangGraph / React　（开源项目，205 star）
>
> - 复现可恢复 Agent Harness 的持久化执行协议（16 态状态机、阶段级 checkpoint、租约、8 项完成门禁），并通过 `pause/resume` 与 `kill -9` 崩溃实验验证恢复链路。
> - 定位并修复 3 个可靠性缺陷：恢复时 usage 账本回退（改为按字段取最大值 + 开关回滚）、研究完成未落库即崩溃导致整段重放（前移 checkpoint，恢复后 0 次重复检索）、预算耗尽时证据全丢（延迟抛出异常，证据 0 → 10 条）。
> - 复现上下文压缩评测（7 证据 / 5 章节）：上下文暴露量 ↓77.39%、单章最大上下文 ↓70.89%、证据覆盖率 100%；并指出 README 的 ↓93.58% 强依赖样本量，不可外推。
> - 新增 provider 级计量（`provider_requests` / `cache_hits`），首次以数据证明崩溃重放会重复请求外部 API；全量回归 170 passed。

## 二、英文版（如需）

> **Multi-agent research system — reproduction & hardening** (open source, 205★)
> - Reproduced the durable Agent Harness protocol (16-state machine, stage-level checkpoints, leases, 8-check completion gate) and validated recovery via pause/resume and kill-and-resume experiments.
> - Fixed 3 reliability defects: usage rollback on resume (monotonic per-field merge + rollback flag), replay of a finished research stage (checkpoint moved before side-effect persistence → 0 duplicate retrieval), and evidence loss on budget exhaustion (deferred raise → evidence 0 → 10 rows).
> - Reproduced the context-compression benchmark (7 evidence, 5 sections): context exposure ↓77.39%, max per-section ↓70.89%, 100% evidence coverage; showed the README's ↓93.58% is sample-size dependent.
> - Added provider-level metrics proving crash replay re-issues real API calls; 170 tests passing.

## 三、白板 8 问（不看代码作答）

1. 画出 Run 的 16 个状态，标出 4 个终态与 `COMPLETED` 的守卫条件。
2. 主循环 `while not is_terminal` 的四个分支各做什么？顶部三道闸门是什么？
3. 为什么 `_transition()` 永远进不了 `COMPLETED`？
4. 8 项契约检查分别属于“报告缺陷”还是“证据缺口”？分别走哪条恢复路径？
5. checkpoint 存在哪几个阶段？为什么崩溃后恢复粒度是“阶段”而不是“任务”？
6. `evidence_id` 为什么用哈希而不是 uuid？它和幂等是什么关系？
7. `tavily_calls` 与 `provider_requests` 有什么区别？各自能回答什么问题？
8. 租约为什么必须配续租？单进程部署下它还重要吗？

## 四、5 分钟 demo 分镜

| 时间 | 画面 | 旁白要点 |
|---|---|---|
| 0:00–0:30 | 打开 5173，展示四阶段卡片 | “这是一个闭环：上下文→规划→执行→报告→验证，每阶段都有 checkpoint” |
| 0:30–1:30 | 发一个问题，等它跑完 | “17k tokens、2 次检索、7 项契约检查全过；报告里每句都带 `[ev_xxx]`” |
| 1:30–2:30 | 打开报告工作区 → 证据台账 | “从 evidence_id 能反查到 tool_call_id、task_id，再到 Tavily 原文，四跳可追” |
| 2:30–3:30 | 打开白板时间线 | “这是 durable 事件流，重启后还能 replay 补齐前端进度” |
| 3:30–4:30 | 终端 `git log --oneline` + `git show --stat` | “三个修复，每个都有实测数据：证据 0→10、重放 0 次检索、账本不回退” |
| 4:30–5:00 | 打开 `docs/repro/README.md` | “以及 6 处文档与实现不一致，和它们的证据” |

## 五、高频追问与答法

| 问题 | 怎么答 |
|---|---|
| 这是你写的吗？ | 明确说：上游是 SichengLong26 的开源项目，我做的是复现 + 二次开发，8 个提交都在 `study` 分支，可逐条看 diff |
| 最大的难点？ | 不是写功能，而是“判断哪句结论站得住”。我三次用实测推翻自己的判断（费用翻倍→无法确认；账本低估 25%→影响被高估），最后把修复重新分级 |
| 为什么不做任务级 checkpoint？ | 研究循环是 LLM 驱动的 `for iteration in range(...)`，没有“从第 N 轮继续”的接口；要做必须改造循环，属于架构级改动，我把它写进已知边界而不是假装解决 |
| 怎么保证没改坏？ | 每步都跑全量回归（170 passed / 2 skipped）+ 前端构建 + 真实崩溃实验；提交前用 `git show --stat` 核对文件数（曾靠这个发现测试文件被 `.gitignore` 吞掉） |
| 这个系统有什么风险？ | 单进程 + SQLite 的并发上限；租约不续租且写入无 fencing；`tavily_calls` 口径不清；文档与实现有 6 处不一致 |

## 六、提交地图（讲 diff 时按这个顺序）

```
f5c1d1a docs(repro): index
e7baf18 fix: 预算耗尽前先落库（证据 0→10）
b6a8547 feat: 执行阶段早检查点（恢复跳过研究）
99405ab docs: 首次测量崩溃重放
a14acf1 feat: provider 级计量
ddb05f0 feat: usage 单调合并
ffee8cf test: 交付测试在 docs 缺失时跳过
3be3a68 chore: 让 docs/repro 可被跟踪
```
