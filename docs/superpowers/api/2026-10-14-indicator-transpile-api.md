# 指标转译 API

Base：`/api/v1/custom-indicators`（Bearer JWT）

| 方法 路径 | 说明 | 请求体 | 成功 | 错误 |
| --- | --- | --- | --- | --- |
| POST `/transpile` | 方言源码 → 自定义指标 Python 源码（**不落库**，产物已过沙箱试跑） | `{dialect:"PINE_V5"|"AUTO", sourceText≤256KB, name?}` | 200 `{status:"OK", sourceText, warnings:[…], meta:{overlay,warmup,params,series}}` 或 `{status:"FAILED", error, warnings?}` | 400 空 sourceText/非法 dialect；401 |

- `warnings`：降级/跳过项（如 `input.source 固定为 close`、`plot.style_area 降级为 line`），行号尽量标注；
- 保存：把 `sourceText`（可先人工修改）交给 `POST /api/v1/custom-indicators`，走三层校验。

## Python Runtime 内部契约

- `POST /v1/indicators/transpile` `{sourceText, dialect, contractVersion}` → 同构响应（需 `X-Runtime-Token`）
- CLI：`python3 -m tradepulse_runtime.indicator_compute`，`{"mode":"transpile","sourceText","dialect"}`
