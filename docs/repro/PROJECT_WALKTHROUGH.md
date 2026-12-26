# 从一次中断读懂 DeepResearch Agent

[上游项目](https://github.com/SichengLong26/deepresearch_agent_harness)已经提供研究工作流、工具执行、报告、验证、记忆和技能管理。本仓库在这个基础上复现实验并修复问题。`main` 保留展示基线，`study` 保存早期复现记录。沿下面的表格向下读，每个功能分支都包含上一行成果。想一次看完整实现，可直接看 [feature/answerability](https://github.com/TTBomB/deepresearch_agent_harness/tree/feature/answerability)。

## 先沿一次请求追踪状态

假设用户问“北岸图书馆每周哪天闭馆”。研究开始后，系统确定信息源和预算，随后派发检索任务。假设任务已经得到了“北岸图书馆每周二全天闭馆”，机器恰好重启。

1. [工作流](../../src/deepresearch_agent/harness/workflow.py)需要知道哪次调用拿到了这段原文，哪些数据已经落库。恢复时读出调用 ID、查询和结果下标，补齐缺失记录。
2. [证据账本](../../src/deepresearch_agent/harness/evidence.py)根据本轮 ID、来源类型、来源 ID 和内容摘要计算引用编号。同一轮恢复时可重算这个编号。
3. [选句器](../../src/deepresearch_agent/harness/report_evidence.py)取与问题相关的完整原句。[核验器](../../src/deepresearch_agent/harness/grounding.py)再检查结论和所引材料。改成周五，引用仍存在，结论已失去支持。
4. [验收流程](../../src/deepresearch_agent/harness/contracts.py)还要检查来源、章节和其他要求。失败时可以修正、在预算内重查或停止。记忆和技能只帮助理解问题、决定做法，不能替代本轮证据。

这个例子将两项实验串起来便于理解。[恢复实验](CHECKPOINT_RECOVERY.md)用模拟检索控制中断位置，[图谱实验](NEO4J_GRAPH.md)用真实 Neo4j 验证关系和引用，两项可以分别复现。

## 分支、问题与实测

| 分支 | 原行为与问题 | 本仓库的改动与实测 |
|---|---|---|
| `feature/checkpoint-recovery` | 只存平铺结果会丢失调用边界，重启后多计或少计 | [按调用记录恢复](CHECKPOINT_RECOVERY.md)，7 组对照从 4 组异常到全部一致 |
| `feature/evidence-verifier` | 引用有效时，数值或否定词仍可能写反 | [逐条验证](CLAIM_VERIFICATION.md)，32 个开发样例中，规则加本地推断接受 9/12 条正例，拒绝 20/20 条反例 |
| `feature/semantic-recall` | 跨语言转述很难靠共同词匹配 | [本地 E5 补查](SEMANTIC_RECALL.md)，留出集前三命中从 13/20 升到 20/20，正确引用并复核通过从 10/20 到 12/20 |
| `feature/contextual-evidence` | 单句可能缺少主语或例外条件 | [尝试相邻句核验](CONTEXTUAL_EVIDENCE.md)，开发集 14/24 通过，独立留出集 0/16，保持默认关闭 |
| `feature/evidence-first-reports` | 开头几句通常有出处，可能完全答非所问 | [先选原文再写简报](EVIDENCE_FIRST_REPORTS.md)，留出集有答案题完整答对从 0/10 到 9/10。该阶段两道无答案题均误答，后续修复见下方 |
| `feature/cost-monitoring` | 只记总量，重启后各模型用量难以还原 | [保存按模型拆分的用量](COST_MONITORING.md)，重复加载同一快照不重复累计已记录用量，单价不全时只显示可计价小计 |
| `feature/parallel-execution` | 线程池容量超过运行上限，结果可能互相覆盖 | [限制派发并合并增量](PARALLEL_EXECUTION.md)，上限为 2 时实际峰值从 4 降到 2，4 个回归用例均通过 |
| `feature/graphrag` | 用模拟对象无法判断关系方向是否写对 | [可选的实体关系检索](NEO4J_GRAPH.md)，真实库删除测试关系后命中从 1 变成 0，错误日期被拒绝 |
| `feature/memory-learning` | 来源前缀误匹配，技能同版本写入可能覆盖旧内容 | [按完整来源 ID 匹配、预留版本并复查](MEMORY_LEARNING.md)，9 项复现均修复，4 次并发重试共用一个候选 |
| `feature/quality-gates` | 评测脚本只打印数字，回归容易漏看 | [自动化检查](QUALITY_GATES.md)最初对 7 组数据设置下限和上限，结合后端、真实图谱、前端构建判定结果 |
| `feature/answerability` | 原文真实但对象、时期或指标不符也可能被引用 | [提问范围检查](ANSWERABILITY.md)修复原有两道无答案题。新增 3 组评测，最后 16 组成对问题有 14 组两次都做对 |

## 面试时怎样回答追问

**“工具只执行一次，你能保证吗？”** 首先说明中断发生在哪里。结果快照落盘后，可按调用 ID 补记和去重。外部服务已收到请求、快照还没写下时仍可能重试。若要保证外部副作用也去重，需要服务端支持幂等键或提供查询执行状态的接口。

**“为什么找对 20 个来源却只通过 12 个？”** 排名前三只要求把正确材料找回来。引用还要选对来源并通过蕴含核验。把候选生成和最终放行分开计分，就能定位剩下的误拒。跨句留出集的失败也是保留开关的原因。

**“少说几句话，正确率就能升高吗？”** 有这种风险。对照简报同时记录目标事实覆盖、干扰句、完整答对和拒答。还要区分受控小样本、历史材料回放和在线完整报告，三者的结论不能互相代替。

**“预算到了，为什么还可能超支？”** 并发任务可能已发出请求。停止派发后仍要回收在途结果并记录用量。费用由当前配置单价和可观察的响应计算，搜索等费用可能另计。

**“如何证明查的是图关系？”** 创建正文含同一名称但没有边的干扰段，再删掉命中段的边，保留所有文字。两次控制都能排除全文命中带来的假象。实验只覆盖单跳检索。

**“学习了一个新技能，怎样避免它自动改变生产行为？”** 从候选版本、成对评测、人工批准、影子阶段、小流量、正式启用和可回滚版本逐步解释。刻意修改评测后的文件或补上一轮失败评测，观察晋级被阻止。

**“为什么测试全绿，仍不能说没有幻觉？”** 自动化检查只覆盖当前样例和已知退化。规则、可选本地模型和在线生成依赖的输入不同。用无答案题的失败说明剩余风险，再解释如何收集新问题并单独验证。

**“怎样复核个人贡献？”** 在仓库执行下列命令。第一条查看完整改动历史，第二条只看图谱这一步。按相邻分支做差异比较，可以分清上游、早期复现与本轮修改。

~~~sh
git log --reverse --oneline study..feature/answerability
git diff --stat feature/parallel-execution..feature/graphrag
~~~

如果是新克隆的仓库，分支名使用本地远端前缀，例如 `origin/study..origin/feature/answerability`。
