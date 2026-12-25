# 语义检索能找回哪些证据？

报告里说“公众仍然可以参观博物馆的常设展览”，原文可能只写了 “The permanent collection remains open to the public.”。依赖词面重合时，真正的出处容易排在几份碰巧含有“博物馆”的材料之后。

第三阶段给[逐条核验](CLAIM_VERIFICATION.md)增加了一次可选的本地检索。原有核验仍然决定是否引用，默认配置不加载新模型。

后续的[跨句核验实验](CONTEXTUAL_EVIDENCE.md)进一步检查找到了来源却无法通过核验的情况，并单独报告独立留出集的结果。

## 独立验证结果

[留出集](../../evals/system/semantic_recall_holdout.jsonl)在检索代码提交后加入。它包含 20 个新来源、20 条有依据的主张和 20 条反例。每次匹配都能看到全部 20 个来源，主张中没有答案 ID。两个版本使用同一份本地 NLI 模型。

| 留出集指标 | 仅词面检索 | 加入语义补查 |
|---|---:|---:|
| 正确来源排在前三 | 13 / 20 | 20 / 20 |
| 仅引用正确来源且复核通过 | 10 / 20 | 12 / 20 |
| 正例中附带了错误来源 | 0 / 20 | 0 / 20 |
| 为反例补上引用 | 0 / 20 | 0 / 20 |
| 跨语言正例中正确来源排在前三 | 1 / 8 | 8 / 8 |
| 跨语言正例中正确引用获放行 | 0 / 8 | 2 / 8 |

**检索命中与最终放行要分开看。** 留出集的 8 条跨语言正例都能在语义候选中找到出处，但其中 6 条仍被核验器拒绝。部分材料需要相邻句子提供上下文，单句也可能不足以支撑完整转述。这里没有降低蕴含阈值，或把相似度当作真实性得分。

[开发集](../../evals/system/semantic_recall.jsonl)的 24 个正例中，前三命中从 16 条增至 23 条，正确引用且复核通过从 8 条增至 12 条。两个版本均未放行 24 个反例。上一阶段的 [32 条核验样例](../../evals/system/claim_grounding.jsonl)也保持了 9 / 12 条正例通过、0 / 20 条反例误放的结果。这些是小规模人工构造样例，不能据此估算真实误放率。

## 如何选择证据

1. [匹配器](../../src/deepresearch_agent/harness/grounding.py)先运行原有词面检索与核验。自动补引已有明确支持或冲突时就停止。对显式引用，补查范围始终限定在该主张所引的材料中。一份材料已获支持时，仍可核查另一份未确定的材料是否有冲突。
2. 如果证据不足且存在其他候选片段，[本地编码器](../../src/deepresearch_agent/harness/local_retrieval.py)用多语言 E5 将主张和原文编码。排序采用余弦相似度加上 0.05 倍的词面重合度。同一来源每轮最多选一个片段。对于汉字和拉丁字母混合的来源池，当前三项与主张使用相同文字时，可用另一种文字的首选材料替换第三项。
3. 自动补引每轮最多核验三个来源，补查最多再看三个。相同来源的相同片段沿用首次判断。核验仍逐段检查数值、单位、方向、否定和蕴含关系。只有被支持且没有检测到冲突的主张才会补引，最多附两个来源。
4. 编码器按文本长度分批，每批最多 16 条。检索输入最多 512 个分词单元。核验仍接收原始片段，并沿用过长输入的保守处理。进程仅共享模型，每个证据索引单独缓存原文向量。运行事件的 `claim_support.retrieval` 记录配置的检索方式，并不表示每条主张都触发了补查。

评测时先在不调用核验器的条件下测量各检索器的前三命中，再运行完整的自动补引和复核。新版在词面匹配失败时可能增加计算量，不能把完整流程的提升全部归因于排序算法。

## 历史回放

使用同一批 18 份本地 DeepResearch 报告和 151 条有效证据。移除旧引用后重新匹配，共识别出 982 条主张。回放只读取 SQLite，未调用外部搜索或生成服务。

| 方案 | 能匹配的主张 | 至少匹配一条的报告 | 整篇通过 |
|---|---:|---:|---:|
| 上一阶段的词面检索和 NLI | 94 / 982 | 16 / 18 | 0 / 18 |
| 实验中直接改用向量排序 | 84 / 982 | 16 / 18 | 0 / 18 |
| 保留原有结论，仅补查证据不足的主张 | 111 / 982 | 17 / 18 | 0 / 18 |

直接替换原排序时匹配数下降，所以最终采用补查方案。另一次逐条对照按同一份报告内的主张文本和出现次序配对，两个版本的分句全部一致。旧版匹配的 94 条全部保留，另有 9 份报告合计新增 17 条。历史报告没有逐条人工标签，匹配量增加不代表事实正确率提高。整篇通过仍为零，暂不建议直接将这套核验设为线上发布条件。

## 复现

在 Windows 与 Python 3.12 上串行执行两轮全量测试。默认配置通过 241 项，跳过 4 项。启用 E5 和 NLI 后通过 243 项，跳过 2 项。两种配置都因缺少内部验收材料跳过两个交付用例，默认配置还跳过两个真实模型加载用例。

在仓库根目录使用已安装项目依赖的 Python 环境。需要同时复现两种模型时，可执行以下 PowerShell 命令。文件准备阶段需要联网，脚本会核对两组模型的版本和 SHA-256。E5 新增约 135 MB 本地文件，两种模型应放在不同目录。

~~~powershell
python -m pip install -r requirements-nli.txt
./scripts/prepare-claim-nli.ps1
./scripts/prepare-claim-nli.ps1 -Model Retrieval
$nli = (Resolve-Path ./cache/claim-nli).Path
$e5 = (Resolve-Path ./cache/claim-e5).Path
$holdout = "./evals/system/semantic_recall_holdout.jsonl"
python scripts/evaluate_semantic_recall.py --cases $holdout --model-dir $nli
python scripts/evaluate_semantic_recall.py --cases $holdout --model-dir $nli --retrieval-dir $e5
python scripts/evaluate_semantic_recall.py --model-dir $nli
python scripts/evaluate_semantic_recall.py --model-dir $nli --retrieval-dir $e5
python scripts/evaluate_claim_grounding.py --model-dir $nli --retrieval-dir $e5
~~~

服务和历史回放脚本读取环境变量。以下命令在当前 PowerShell 会话中启用本地模型。数据库路径可替换为自己的 SQLite 文件。仓库不包含历史报告。

~~~powershell
$env:CLAIM_NLI_MODEL_DIR = $nli
$env:CLAIM_RETRIEVAL_MODEL_DIR = ""
python scripts/replay_claim_grounding.py ./data/app.db --mode excerpt
$env:CLAIM_RETRIEVAL_MODEL_DIR = $e5
python scripts/replay_claim_grounding.py ./data/app.db --mode excerpt
python -m pytest -q tests
~~~

清空 `CLAIM_RETRIEVAL_MODEL_DIR` 并重启服务即可关闭语义补查，同时清空 `CLAIM_NLI_MODEL_DIR` 则使用默认规则。推断过程只读取本地文件。检索使用[作者发布的 multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small) 和[固定版本的量化 ONNX 文件](https://huggingface.co/intfloat/multilingual-e5-small/tree/614241f622f53c4eeff9890bdc4f31cfecc418b3/onnx)，沿用作者推荐的查询与片段前缀、掩码平均池化和向量归一化。
