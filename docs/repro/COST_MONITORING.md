# 模型用量与费用估算

旧版只保留总 Token 和前缀缓存计数，服务重启后会丢失按模型拆分的内存数据。现在每次运行把各模型的输入、缓存命中、输出和缺失用量的请求数存入 `usage.usage.llm_by_model`。恢复时加载已持久化的计数，再累加新响应。进程总量只计本进程实际记录的请求。运行详情和 `GET /api/v1/cache/stats` 都提供 `cost_estimate`。聊天执行卡显示用量和可计价金额。

## 复现

下例是测试用的虚构单价。部署时按自己的供应商合同填写模型名、币种和每百万 Token 单价。修改后重启后端。

~~~dotenv
LLM_PRICING_JSON='{"currency":"CNY","models":{"demo":{"input":2,"cached_input":0.2,"output":8}}}'
~~~

~~~powershell
python -m pytest -q tests/models/test_llm_costs.py tests/models/test_prefix_cache.py
npm run build --prefix frontend
~~~

对于 1,000 个输入 Token，其中 400 个命中缓存，另有 100 个输出 Token，费用为 `(600 × 2 + 400 × 0.2 + 100 × 8) / 1000000 = 0.00208` 元。重复恢复同一快照、再记一次同样的调用，总量是 2,200 个 Token，估计费用为 0.00416 元。相关模型、恢复和评测测试共通过 87 项。前端类型检查和生产构建通过。

## 边界与面试追问

没有价格表时只计用量。省略 `cached_input` 时按普通输入单价计算。遇到未配置模型、缺失用量或未归属 Token 时返回 `partial`，仅展示可计价小计，`total` 为空。价格表由本地环境提供，重新估算时使用当前配置。历史运行原先未保存的分项无法准确补齐。

为什么估计费用和账单会不同？这里只统计已观测的聊天模型响应。搜索、向量化、失败调用、服务端重试和提前中断的流可能另行收费。费用估算不替代供应商账单，也不改变原有 Token 预算。
