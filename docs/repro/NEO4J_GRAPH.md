# 用真实 Neo4j 检查图谱引用

## 目标和做法

上游图谱检索工具有关键词抽取、向量检索、社区摘要等依赖。过去用替身验证路由时，即使建图关系方向写反，测试也能通过。这里增加可选的单跳查询，复用项目已有的 `(:__Chunk__)-[:MENTIONS]->(:__Entity__)` 结构。只要本地有 Community 版，就能分开验证关系、文本、报告和引用。

在已装 `requirements-web.txt` 和 JDK 17 的环境中，从仓库根目录运行。把路径换成解压后的 [Neo4j Community 5.22.0](https://neo4j.com/deployment-center/#community) 目录。Windows 可以用 `--java` 指定 java.exe。

```sh
python scripts/verify_neo4j_graph.py --distribution /path/to/neo4j-community-5.22.0
```

脚本只从安装目录读取依赖包和日志模板。每次在新临时目录中[初始化独立口令](https://neo4j.com/docs/operations-manual/5/configuration/set-initial-password/)，仅绑定本机随机 Bolt 端口，关闭 HTTP 和 HTTPS。脚本没有接收现有数据库地址的参数。结束或验证失败时关闭子进程、清理临时目录。只在该库里建两个实体、三段合成原文，并删除一条测试关系。

## 实测

Windows、JDK 17、Neo4j Community 5.22.0、Python 驱动 5.28.8。Windows 安装包 SHA-256 与发布值一致，为 `1eb4d616b86d2f5cf1e115c88ae9c1786b60aea311aec63de4f9d7c41143e644`。

| 操作 | 实际结果 |
|---|---|
| 搜索北岸图书馆闭馆时间 | 1 条。未连接的同名干扰段和南岸记录均未返回 |
| 搜索库里没有的西岸图书馆 | 0 条 |
| 删除北岸的关系，保留全部原文后重查 | 0 条 |
| 用删除前取出的原文登记本次证据、生成短报告并运行验收 | 周二闭馆，引用可追溯，验收通过 |
| 把同一报告中的周二改为周五，保留原引用 | `claim_support` 拒绝 |

## 接入已有服务

仅在已建好上述关系的库中使用。配置 `NEO4J_URI`、`NEO4J_USERNAME`、`NEO4J_PASSWORD`，建议给应用只读权限。设置 `GRAPHRAG_NATIVE_MENTIONS=true` 后重启，默认路由的 `local_search` 和 `hybrid_search` 都使用该单跳查询，元数据记录 `backend=neo4j_mentions` 和匹配实体。其他策略会明确失败。开关默认关闭，原有工具仍可用。

查询匹配问题中出现的完整实体名，至少两个字符，按命中的实体数、最长匹配名、原文 ID 和正文排序，最多返回 100 条。使用参数绑定，单次数据库查询限时 10 秒。没有同义词扩展或向量召回，扫描实体的成本可能随图规模上升。实验覆盖真实 Bolt 读取、应用路由、证据登记、短报告和规则校验，不覆盖建图、APOC、GDS、付费模型生成或大图性能。
