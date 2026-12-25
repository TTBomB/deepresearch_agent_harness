# 相邻两句能补足引用依据吗？

**跨句核验保持默认关闭。** 在专门构造的开发集上，开启后有 14 条正例通过复核。独立留出集的 16 条正例都找到了正确来源，却仍然没有一条通过。现有数据无法证明它能稳定改善新报告。

## 先看一个例子

> 北岸图书馆开放新馆。该馆每周提供编程课。

单看第二句，无法确定“该馆”是哪家图书馆。开启跨句核验后，[匹配器](../../src/deepresearch_agent/harness/grounding.py)可以用这两句一起核对“北岸图书馆每周提供编程课”。如果两句来自不同网页或分处不同行，系统不会拼接它们。

限制条件也可能跟在后面。例句“本活动面向成人和儿童。现场提供免费午餐。儿童除外。”中，本地模型只看前两句时，给“儿童可以获得免费午餐”打出了 0.822 的蕴含分。现在检测到紧邻的例外条款会放弃这次跨句补引。相关[回归测试](../../tests/harness/test_contextual_evidence.py)也覆盖日期、不同主体和数值归属。

## 对照结果

两组跨句样例在实现前分别固定。每组内的来源共同参与检索，输入主张不带引用。每条正例都配有一条反例。两轮使用相同的本地 NLI 和多语言 E5，只切换跨句核验。通过要求自动补引只选中正确来源，且加入该引用后再核验仍然通过。

| 样例 | 正例前三命中 | 关闭时通过 | 开启时通过 | 反例误放（关 → 开） |
|---|---:|---:|---:|---:|
| [跨句开发集](../../evals/system/contextual_evidence.jsonl) | 24/24 | 0/24 | 14/24 | 1 → 0 |
| [跨句留出集](../../evals/system/contextual_evidence_holdout.jsonl) | 16/16 | 0/16 | 0/16 | 0 → 0 |
| [原语义开发集](../../evals/system/semantic_recall.jsonl) | 23/24 | 12/24 | 13/24 | 0 → 0 |
| [原语义留出集](../../evals/system/semantic_recall_holdout.jsonl) | 20/20 | 12/20 | 12/20 | 0 → 0 |

前三命中只衡量检索排序，在两轮中相同。四组正例都没有附带错误来源。样本量小，零误放不能推导出线上误放率为零。

[评测脚本](../../scripts/evaluate_semantic_recall.py)的 `context` 字段统计自动补引时配对来源的处理结果，每条只记一次，排除其他候选和第二次复核。跨句留出集的分布如下。

| 主张 | 无完整相邻句 | 有相邻句但未送入模型 | 蕴含分低于 0.80 | 中立 | 矛盾 | 跨句支持 |
|---|---:|---:|---:|---:|---:|---:|
| 正例 | 3 | 3 | 8 | 2 | 0 | 0 |
| 反例 | 3 | 4 | 4 | 2 | 3 | 0 |

模型把 8 条正例和 4 条反例都判为低分蕴含。仅凭这次结果无法选出能安全区分两类的阈值，本阶段没有按留出集调低门槛。后续应在新的独立样本上检验主体、条件和数值归属。

## 哪些行为发生了变化

- **报告写作**。普通研究回答和分章节报告共用写作要求，保留时间、主体、单位、范围和不确定性。[证据卡](../../src/deepresearch_agent/agents/multi_agent/reporter/evidence_cards.py)压缩多条材料时保留每条的来源编号。摘要容器单独编号，避免把整组结论都归给第一份材料。写作改动通过[离线替身测试](../../tests/harness/test_grounded_writing.py)验证，未调用在线生成模型或 GraphRAG 服务。
- **证据边界**。新抓取的网页保留服务返回的换行。旧网页即使能核对正文哈希，也可能早已丢失换行，故缺少保留标记时只做单句核验。最终核验只对与账本校验一致的原文片段开放跨句匹配。预览摘要不参与跨句推断。上游已合并的段落无法自动还原。
- **匹配限制**。[跨句逻辑](../../src/deepresearch_agent/harness/contextual.py)只考虑同一来源、同一行内相邻的完整句子。在已选来源中每个最多额外推断一对，不增加来源数量。明确冲突优先。数字和单位必须一起出现在后句，跨句组合还有指代、方向、日期与范围检查。两句合计上限 900 字符，模型输入超过 512 个分词单元时不截断放行。单句蕴含门槛仍为 0.65，跨句为 0.80。部分单句推断遇到缺失的日期或相邻限制时也会复查。这些规则无法覆盖所有指代和例外表达。
- **诊断信息**。`claim_support.context_supported` 表示最终采用相邻句支持的主张数，可能与净增通过数不同。`context_matches` 最多记录 20 项，包含主张索引、报告行号、来源编号和从 1 开始的两个片段序号，不复制原文。流式事件仅增加开关状态和计数。

## 历史报告回放

只读回放 18 份已完成的 DeepResearch 报告。删除旧引用后，两轮都识别出 982 条主张。旧账本中的 151 条网页材料均缺少保留换行的标记，因此直接回放不会启用跨句配对，仍有 111 条主张获得支持。

另一次对照从本地保存的检索响应重新生成了 151 条网页摘录，其中 148 条含换行。两轮使用相同的新版摘录和本地模型，唯一变化是是否启用跨句核验。

| 输入 | 跨句核验 | 支持的主张 | 整篇通过 |
|---|---|---:|---:|
| 旧检查点与账本 | 关闭 | 111/982 | 0/18 |
| 本地响应重建的摘录 | 关闭 | 191/982 | 0/18 |
| 本地响应重建的摘录 | 开启 | 193/982 | 0/18 |

**重建摘录增加了 80 条匹配，跨句核验又增加了 2 条。** 直接回放时，88 条材料可以展开到比账本预览更长的正文。重建后有 147 条。重建同时改变了可见正文长度和分行方式，无法进一步拆分两个因素的贡献。

在两轮重建回放中，按报告、主张文本和同一文本的出现顺序逐条配对，所有报告的分句均保持一致。开启跨句核验后保留了原有的 191 条，另有两份报告各增加一条，最终 18 份报告均有至少一条主张获支持。历史主张没有逐条人工标注，匹配数不能用来估计事实正确率。整个过程没有重新生成报告，也没有改写本地记录。

## 在本地复现

使用已安装项目依赖的 Python 3.12 环境，在项目根目录运行以下 PowerShell 命令。准备模型时需要联网，脚本会校验固定版本和文件哈希。核验阶段只读取本地模型。

~~~powershell
python -m pip install -r requirements-nli.txt
./scripts/prepare-claim-nli.ps1
./scripts/prepare-claim-nli.ps1 -Model Retrieval
$env:CLAIM_NLI_MODEL_DIR = (Resolve-Path ./cache/claim-nli).Path
$env:CLAIM_RETRIEVAL_MODEL_DIR = (Resolve-Path ./cache/claim-e5).Path
$models = @("--model-dir", $env:CLAIM_NLI_MODEL_DIR, "--retrieval-dir", $env:CLAIM_RETRIEVAL_MODEL_DIR)
foreach ($set in "contextual_evidence", "contextual_evidence_holdout", "semantic_recall", "semantic_recall_holdout") {
    $cases = "./evals/system/$set.jsonl"
    python scripts/evaluate_semantic_recall.py @models --cases $cases
    python scripts/evaluate_semantic_recall.py @models --cases $cases --context
}
~~~

样例比较由 `--context` 控制。服务和[回放脚本](../../scripts/replay_claim_grounding.py)读取 `CLAIM_CONTEXT_ENABLED`。启用跨句检查需要本地 NLI，E5 为可选项。修改服务配置后需重启。将开关恢复为 `false` 即可关闭跨句核验，清空两项模型路径可恢复默认规则。

有自己的 SQLite 数据和本地检索响应时，可以进行以下只读对照。仓库不附带历史数据。未传 `--artifact-root` 时仅读取检查点及账本。指定目录后，脚本按运行和工具调用定位 Tavily 响应，核对规范化网址和正文哈希。匹配不唯一、文件缺失、越界或大于 20 MB 时沿用原有记录。`reconstructed` 统计成功重建的材料数。

~~~powershell
foreach ($enabled in "false", "true") {
    $env:CLAIM_CONTEXT_ENABLED = $enabled
    python scripts/replay_claim_grounding.py ./data/app.db --mode excerpt
    python scripts/replay_claim_grounding.py ./data/app.db --mode excerpt --artifact-root ./data/artifacts
}
python -m pytest -q tests
$env:CLAIM_CONTEXT_ENABLED = "false"
~~~

在 Windows 上串行跑了两轮完整测试。默认配置 269 项通过、4 项跳过。启用 NLI、E5 和跨句核验后 271 项通过、2 项跳过。两轮都缺少两份内部验收材料，默认配置还跳过了两个真实模型用例。
