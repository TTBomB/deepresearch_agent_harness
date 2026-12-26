# 如何验证一次修改

[GitHub Actions](../../.github/workflows/research-checks.yml)在包含该工作流的分支收到推送或拉取请求时执行。后端在 Ubuntu 上安装 Python 3.12 依赖，运行测试、固定样本评测和[临时 Neo4j 实验](NEO4J_GRAPH.md)。前端使用 Node.js 22，按锁文件安装依赖并检查 TypeScript、构建生产版本。工作流只申请仓库内容读取权限，不需要模型或检索服务的 API 密钥。

## 本地复现

在仓库根目录和独立 Python 环境运行。首次安装、获取分词数据和准备 Neo4j 发行包需要联网。评测只读仓库内的 JSONL，不使用个人历史记录。

~~~sh
python -m pip install -r requirements-web.txt
python -m pip check
python -m pytest -q -rs
python scripts/check_quality.py
npm ci --ignore-scripts --prefix frontend
npm run build --prefix frontend
~~~

本机在未设置 API 密钥时的全量验证如下。

| 模式 | 通过 | 跳过 | 原因 |
|---|---:|---:|---|
| 默认，使用规则 | 376 | 4 | 两项依赖上游内部验收材料，两项依赖本地模型 |
| 开启证据优先写作 | 376 | 4 | 同上，写作调用使用测试替身 |

设置 `REPORT_EVIDENCE_FIRST=true` 再运行测试即可复现第二行。本轮没有加载本地 NLI 和 E5 权重。可选模型准备方法见[引用核验](CLAIM_VERIFICATION.md)和[语义检索](SEMANTIC_RECALL.md)。

## 十组评测看什么

[检查脚本](../../scripts/check_quality.py)对 10 个文件的 192 行样本逐组计分。固定的是解析后的 JSON 值与样本顺序，换行符和缩进不影响结果。以下均为默认规则模式，语义和跨句集在这里用于检查基础候选检索和错误放行。可选模型的效果在对应实验中另行统计。

| 样本 | 最低要求 | 错误上限 |
|---|---|---|
| 主张核验 | 12 条正例放行至少 8 条，20 条反例全部拒绝 | 误放 0 |
| 语义检索开发集 | 前三命中至少 16/24，正确引用并复核至少 1 条 | 错引、误放均为 0 |
| 语义检索留出集 | 前三命中至少 13/20 | 错引、误放均为 0 |
| 跨句开发集 | 前三命中至少 20/24 | 错引、误放均为 0 |
| 跨句留出集 | 前三命中至少 16/16 | 错引、误放均为 0 |
| 简报开发集 | 完整答对至少 12/14，目标事实 20/20，正确拒答 2/2 | 干扰句最多 2 条，无支持陈述 0 条 |
| 简报留出集 | 完整答对至少 9/10，目标事实至少 13/14，正确拒答 2/2 | 干扰句、无支持陈述均为 0 |
| 首批成对题 | 完整答对、命中事实、正确拒答、两次均对各 16/16 | 干扰句、无支持陈述均为 0 |
| 第二批成对题 | 完整答对、命中事实、两次均对各至少 15/16，正确拒答 16/16 | 干扰句、无支持陈述均为 0 |
| 最后新增的成对题 | 完整答对、命中事实、正确拒答各至少 15/16，两次均对至少 14/16 | 干扰句最多 2 条，无支持陈述 0 条 |

[成对评测](ANSWERABILITY.md)每行运行两次。`abstained` 记录删去答案后的正确拒答数，`both_correct` 要求同一题在两种情况下都做对。样例已经公开并用于持续检查，后续若凭它们调参，应再用独立新样本评估泛化。

## 失败时怎么查

1. 若提示样本或标签已变，先看 `git diff -- evals/system`，人工复核数据、标签和指标分母的变化。不要把更新基线当成修复。
2. 若出现 `report_evidence_holdout.clean_answers` 下降，在 `python scripts/evaluate_report_evidence.py --cases evals/system/report_evidence_holdout.jsonl` 的 `errors` 里查看具体题号、漏掉的事实和多出的陈述。引用核验和候选检索分别使用 `scripts/evaluate_claim_grounding.py` 和 `scripts/evaluate_semantic_recall.py`。
3. 若是单元测试失败，保留失败的测试名，在相同环境单独重跑。比如[首次远端运行](https://github.com/TTBomB/deepresearch_agent_harness/actions/runs/51864492303)有一项 Web 测试在缺少密钥时无法初始化。在本地移除环境变量后复现，发现构造函数还会提前加载向量客户端。`cfe525f` 改成只在访问时加载，测试单独替换聊天客户端，并检查 Web 模式没有请求任何向量客户端。[下一次远端运行](https://github.com/TTBomB/deepresearch_agent_harness/actions/runs/51865419707)通过。
