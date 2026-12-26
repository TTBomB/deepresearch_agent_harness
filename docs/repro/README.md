# 复现与修复记录（索引）

从[项目导读](PROJECT_WALKTHROUGH.md)追踪一次研究的证据、预算与失败恢复。分支顺序、上游贡献说明和面试追问也在其中。日常验证见[自动化检查](QUALITY_GATES.md)。

本目录记录对 `deepresearch_agent_harness` 的复现实验与代码改动，包括复现命令、结果与适用边界。涉及本地报告的实验仅公开汇总数据。

## 实验类

| 文档 | 答的问题 | 关键数据 |
|---|---|---|
| [ANSWERABILITY.md](ANSWERABILITY.md) | 删掉唯一正确来源后还会答错吗？ | 48 组对照，最后新增的 16 组有 14 组同时做到有据能答、无据拒答 |
| [NEO4J_GRAPH.md](NEO4J_GRAPH.md) | 图关系决定召回吗？ | 真实 Neo4j 返回 1 条，断开关系后 0 条，改错日期未通过验证 |
| [EVIDENCE_FIRST_REPORTS.md](EVIDENCE_FIRST_REPORTS.md) | 有出处的句子是否真正回答问题？ | 留出集完整回答从 0/10 增至 9/10，当时缺少答案仍有误答，后续改进见 ANSWERABILITY |
| [CONTEXTUAL_EVIDENCE.md](CONTEXTUAL_EVIDENCE.md) | 上下句共同核验能找回多少引用？ | 跨句开发集通过数从 0/24 增至 14/24，独立留出集仍为 0/16，默认关闭 |
| [SEMANTIC_RECALL.md](SEMANTIC_RECALL.md) | 换一种语言或说法后还能找到原文吗？ | 留出集前三命中从 13/20 增至 20/20，正确引用且复核通过从 10/20 增至 12/20 |
| [BUDGET_EXPERIMENT.md](BUDGET_EXPERIMENT.md) | 预算耗尽时系统会怎样？ | 修复前 `evidence=0`；修复后 `evidence=10` |
| [RECOVERY_EXPERIMENT.md](RECOVERY_EXPERIMENT.md) | 崩溃恢复会不会重复执行？ | 崩溃前无任何落库；恢复后整段重放 |
| [CONTEXT_REDUNDANCY_REPORT.md](CONTEXT_REDUNDANCY_REPORT.md) | 上下文压缩机制能复现吗？ | 7 证据/5 章节：暴露量 ↓77.39%（README 声称 ↓93.58%，条件不同） |
| [PROVIDER_METRICS.md](PROVIDER_METRICS.md) | 重放到底有没有重复请求？ | 恢复后 `provider_requests=2`、`cache_hits=0` |

## 修复类

| 文档 | 改动 | 验证 |
|---|---|---|
| [MEMORY_LEARNING.md](MEMORY_LEARNING.md) | 来源精确匹配、完整记忆和技能版本保护 | 9 个故障用例均修复，另测并发重试和晋级前复查 |
| [PARALLEL_EXECUTION.md](PARALLEL_EXECUTION.md) | 并发上限、派发预算、用量归属和状态合并 | 四项回归由失败转为通过 |
| [COST_MONITORING.md](COST_MONITORING.md) | 按模型保存 Token 与估算费用，区分总计和小计 | 重复恢复、流式响应、缺失单价和前端构建 |
| [CLAIM_VERIFICATION.md](CLAIM_VERIFICATION.md) | 逐条核对引用、可选本地推断、修正与重新检索 | 32 条中英文开发样例，另有 18 份旧报告的只读回放 |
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
| `93b25f9` → `8e85c48` | 先复现 7 个错误放行，再接入逐条核验 |
| `ead2a46` → `0b1d23f` | 引入可选本地模型，按经过核对的原文补充引用 |
| `b510bd7` → `d4a531b` | 更新恢复演练样本，加入局部修正、复验和重新检索 |
| `3cb0372` → `6474c4c` | 比较四种检查方法，修复旧运行兼容性、主体和范围误判 |
| `2d3cfef` → `60d6712` | 简报和预算保护模式按句引用，增加只读历史回放 |
| `e2652c7` → `5a641f0` | 固定多来源评测样例，加入离线 E5 编码器和校验脚本 |
| `d9fbd15` → `6597fdb` | 只补查原先证据不足的主张，增加独立留出集和引用复核统计 |
| `dffd8ff` → `f12aee3` | 固定跨句样例，保留网页行边界和多来源摘要中的各自编号 |
| `c087959` → `af8a002` | 可选的相邻句核验、来源追踪和低分蕴含统计 |
| `d5239c1` → `3012582` | 防止旧网页跨段拼接和遗漏相邻例外，增加本地原始响应回放 |
| `2f8cf84` → `6447f45` | 冻结报告问题和标注，按证据选句，比较事实覆盖和干扰句 |
| `356b0f6` → `c96e7a6` | 持久化按模型的用量并展示可计价金额 |
| `21502e8` → `f296385` | 限制并发派发，保留线程的用量归属和实际改动 |
| `5b141a1` → `aba9fa0` | 增加原生实体关系读取，用临时 Neo4j 验证引用 |
| `64910f0` → `5e969a7` | 精确处理记忆来源，防止技能被覆盖，复查晋级条件 |
| `d812044` → `cfe525f` | 加入自动化评测，按需加载向量客户端，复现并修复未设置密钥时的测试失败 |
| `327b9fe` → `9f3c8ec` | 成对删除答案，改进单事实简报、数字前缀与拒答处理，扩展至 10 组评测 |

## 已知边界（不要过度宣称）

| 边界 | 说明 |
|---|---|
| 研究**进行中**崩溃仍会重放 | `DeepResearchTool.thinking_stream` 是 `for iteration in range(...)` 的 LLM 循环，没有“从第 N 轮继续”的接口；要根治需改造循环 |
| 恢复后可能更早触顶预算 | `USAGE_MERGE_ON_RESUME` 让账本单调，代价是崩溃前的消耗也计入；可用 `.env` 关闭 |
| 77.39% 不是通用结论 | 强依赖证据条数与预算阈值；README 的 93.58% 对应 58 条证据且触发了递归摘要 |
| 交付测试的 87 个需求 ID 在仓库中零引用 | 即使补齐 `docs/acceptance/` 也无法自然通过 |
| 单进程部署 | `FASTAPI_WORKERS=1` + SQLite；租约/fencing 的多实例风险当前不触发 |

## 早期 study 分支的本地环境

- Python 3.12.6（`.venv`，见 `requirements-web.txt`）
- 后端 `127.0.0.1:8001`（8000 被其他项目占用，`frontend/.env.local` 指向 8001）
- 模型 `deepseek-flash`，检索 Tavily，Neo4j 未配置（web 模式）
