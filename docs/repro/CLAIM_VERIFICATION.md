# 报告里的引用能支持结论吗？

本文记录第二阶段的词面检索与本地核验。后续增加的可选补查、留出集表现和新版历史回放见[多语言语义检索](SEMANTIC_RECALL.md)。

如果报告说“本季度营收增长 8%”，而所引材料写的是“本季度营收下降 8%”，引用编号再完整也要拦下。这个例子和其他六个反例来自 [首批回归测试](../../tests/harness/test_claim_grounding.py)。在上一个阶段的代码上，七个反例全部误放，唯一的正例通过。

## 从报告到核验结果

1. [分句](../../src/deepresearch_agent/harness/claims.py)保留行号、句末位置和相邻引用。中文和英文标点、含小数的句子、并列数值、列表、表格及脚注有单独处理。标题、代码块、方法、参考资料和局限等章节不进入正文匹配。
2. [证据台账](../../src/deepresearch_agent/harness/evidence.py)保留原来的证据 ID 和 1,200 字摘要。新记录额外保存检索片段的 SHA-256。只有 ID、来源、模式与片段摘要值匹配时，才从本次运行的检索结果读取最多 12,000 个字符。旧记录尝试原有内容摘要值，无法核对就退回台账摘要。
3. [自动补引](../../src/deepresearch_agent/harness/report_safety.py)只处理缺引用的主张。每个来源选一段最相关文字，最多检查三个候选来源，出现冲突时不自动选边。已有引用保持原样，便于发现错引。
4. [逐条核验](../../src/deepresearch_agent/harness/grounding.py)只看该主张实际引用的材料。数值、单位、方向、否定和时间范围参与判断。至少一条证据支持且没有检测到冲突才算通过。保留的来源数量检查单独执行，两个引用不能证明两份材料都支持同一事实。
5. [运行时](../../src/deepresearch_agent/harness/runtime.py)会记录 `supported`、`contradicted` 和 `insufficient` 三类计数。`verification.completed` 事件只新增计数和模式。`claim_support` 检查结果最多记录 20 个失败样例，包括行号、截短的主张、引用和原因。复验会更新检查结果，可按事件顺序查看首次和末次计数。

没有明确依据时，系统可能会拒绝一条真实结论。材料本身的真实性、因果关系、跨段推理和多实体身份仍需要人工判断。中文分词、复合句、跨语言转述和 Markdown 结构也都可能造成漏检或误拒。

## 失败后会发生什么

- 主张支持检查失败，其他问题只涉及引用完整性或来源多样性时，如果至少一半主张通过、失败明细完整、没有指定必需章节，就可以生成标明“部分结论”的修正稿。修正稿只保留已通过的主张，并说明删去的冲突数和证据不足数。它还要重新通过全部检查。
- 如果主张支持检查失败且无法局部修正，系统会在预算内重新规划和检索，要求核查原始材料、时间、数值与单位。重试或重规划次数用完后，运行失败。请在开启真实检索前核对预算，重新检索可能产生额外费用。
- 保存待提交的修正稿时同步保存已用重试次数。进程重启会继续提交修正稿，避免再次核验旧稿、重复消耗重试次数。

## 离线复现

在项目根目录和已经安装项目依赖的 Python 环境执行。默认使用规则，不需要模型文件。

~~~powershell
python scripts/evaluate_claim_grounding.py
python -m pytest -q tests
~~~

要试用本地多语言自然语言推断模型，在独立虚拟环境中安装[可选依赖](../../requirements-nli.txt)。首次准备文件需要联网。下载脚本固定了[模型版本](https://huggingface.co/onnx-community/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7-ONNX/tree/cdc8277b4682665e2f2e87cd83da7da07b153d75)，分别核对配置、分词器和量化权重的 SHA-256。遇到同名但内容不符的文件会停止。三个文件共约 355 MB。

~~~powershell
python -m pip install -r requirements-nli.txt
./scripts/prepare-claim-nli.ps1
$env:CLAIM_NLI_MODEL_DIR = (Resolve-Path ./cache/claim-nli).Path
python scripts/evaluate_claim_grounding.py --model-dir $env:CLAIM_NLI_MODEL_DIR
python -m pytest -q tests
~~~

服务从环境或 `.env` 读取 `CLAIM_NLI_MODEL_DIR`，改动后要重启。清空该配置即可回到规则模式。评测脚本用 `--model-dir` 显式选择模型。核验阶段使用 [ONNX Runtime](https://onnxruntime.ai/docs/api/python/api_summary.html) 在本地 CPU 上推断，不会自动下载文件或将报告发给模型服务。显式配置无效时会报错。正常研究流程中的外部检索和生成服务仍由项目配置决定。

数值等硬性检查优先。需要模型判断时，蕴含概率至少为 0.65 才接受，矛盾概率至少为 0.55 才判冲突。超过模型长度限制的文本对会判证据不足，最多处理 512 个分词单元。这些阈值是工程选择，未经业务样本校准。

## 同一组 32 条中英文开发样例

[样例文件](../../evals/system/claim_grounding.jsonl)包含 12 个正例、12 个矛盾样例和 8 个证据不足样例。每条都给了一个有效引用。下表衡量能否放行该主张，将矛盾和证据不足合并为不应放行的样例。

| 检查方式 | 放行正例 / 12 | 误放反例 / 20 | 误拒正例 / 12 |
|---|---:|---:|---:|
| 仅检查 ID 有效 | 12 | 20 | 0 |
| 规则 | 8 | 0 | 4 |
| 仅本地模型 | 8 | 2 | 4 |
| 规则和本地模型 | 9 | 0 | 3 |

仅用模型时误放了 `c07` 和 `c12`，分别涉及数量级和跨句借用数值。组合模式仍误拒 `s06`、`s10`、`s11` 三条转述。最初的规则在这批样例中误放了 5 条，随后根据这些反例修正了主体和范围检查。因此这组数字适合回归对比，不能推算生产准确率。

## 只读回放已完成的报告

[回放脚本](../../scripts/replay_claim_grounding.py)以 SQLite 只读方式打开指定数据库。每个运行只取最近一个已完成的 DeepResearch 检查点，排除已失效证据，输出聚合计数。它不会调用检索、生成新报告、触发重试或修改原记录。可用自己的本地数据复验，统计结果随数据库内容而变。

~~~powershell
$env:CLAIM_NLI_MODEL_DIR = ""
python scripts/replay_claim_grounding.py ./data/app.db --mode existing
python scripts/replay_claim_grounding.py ./data/app.db --mode summary
python scripts/replay_claim_grounding.py ./data/app.db --mode excerpt
$env:CLAIM_NLI_MODEL_DIR = (Resolve-Path ./cache/claim-nli).Path
python scripts/replay_claim_grounding.py ./data/app.db --mode excerpt
~~~

本次回放覆盖 18 份历史报告和 151 条证据，其中 88 条可以取得比摘要更长且内容一致的原文。数据库、原始报告和权重不随仓库发布。

| 回放方式 | 匹配主张 / 识别主张 | 至少一条匹配的报告 / 18 | 整篇主张均通过 / 18 |
|---|---:|---:|---:|
| 保留旧引用，规则核验 | 3 / 993 | 2 | 0 |
| 移除旧引用，按摘要重新匹配 | 20 / 982 | 8 | 0 |
| 移除旧引用，按核对后的原文重新匹配 | 60 / 982 | 12 | 0 |
| 使用原文和本地模型重新匹配 | 94 / 982 | 16 | 0 |

旧引用的位置会影响分句，所以第一行的分母和其余三行不同。重新匹配的三行使用相同的无引用草稿，没有给未引证的主张自动判真。历史样本没有人工逐条标签，匹配数只反映系统能找到多少支持片段。整篇通过数为零，现阶段不宜直接把该分支用作生产发布门槛。下一步应给未匹配样例做人工标注，分别统计切分错误、检索缺失、转述误拒和真正的矛盾。

## 回归与恢复验证

在 Windows、Python 3.12 环境下对同一份代码执行完整测试。默认规则下通过 227 项，跳过 3 项。启用上述本地模型后通过 228 项，跳过 2 项。两个配置都因缺少内部验收材料跳过两个交付测试，默认配置另跳过真实模型加载测试。并行跑两套测试时 Windows 曾拒绝一次临时文件替换，单独重跑启用模型的完整测试通过。

~~~powershell
python scripts/evaluate_recovery_e2e.py --repetitions 1
~~~

在规划、执行、报告、核验四个阶段各强制退出一次，四次均恢复成功，未观察到重复执行外部操作。另有运行时测试在修正稿检查点写入后中断，恢复后只消耗一次重试。演练使用离线测试驱动，不覆盖真实提供商调用中的进程退出。
