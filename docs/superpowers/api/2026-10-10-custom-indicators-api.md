# 自定义指标 API

Base：`/api/v1/custom-indicators`（全部需 Bearer JWT；实体仅属主可见）

## 实体响应

```json
{
  "publicId": "3f0c…",
  "name": "我的VOL均线",
  "description": "成交量均线",
  "overlay": false,
  "warmup": 50,
  "params": [{"key":"n","type":"int","default":9,"min":2,"max":100}],
  "series": [{"key":"volMa","type":"line","color":"#f0b90b"}],
  "status": "ACTIVE",
  "lastError": null,
  "sourceText": "META = {…}\n\ndef compute(ctx): …",
  "createdAt": "…", "updatedAt": "…"
}
```

`status`：`ACTIVE`（校验+试跑通过）/ `ERROR`（失败，看 `lastError`）。

## 端点

| 方法 路径 | 说明 | 请求体 | 成功 | 错误 |
| --- | --- | --- | --- | --- |
| GET `/builtins` | **基础指标目录**（只读）：6 个内置指标，含 `type:"BASIC"`、`overlay`（主/副图）、参数展示、**`paramSpecs`（复制表单可编辑参数）**与序列描述 | — | 200 `[{key,label,type,overlay,params,paramSpecs,series}]` | — |
| GET `/builtins/{key}/template` | **复制模板**：按参数覆盖渲染参数化 Python 源码（MA/EMA: fast/mid/slow；BOLL: period/mult；MACD: fast/slow/signal；KDJ: period/smooth；RSI: period） | query：模板参数同名覆盖（缺省用默认；int 校验/越界 400） | 200 `{key, suggestedName, sourceText}` | 400 未知 key/非法参数 |
| POST `/` | 新建（同步校验+试跑；失败仍持久化为 ERROR） | `{name≤128, description≤512?, sourceText≤256KB}` | 201 实体 | 400 缺 name/超长 |
| GET `/` | 我的指标列表 | — | 200 `[实体]`（裸数组） | — |
| GET `/{publicId}` | 详情 | — | 200 实体 | 404（含跨用户，不泄露存在性）/ 400 非法 UUID |
| PUT `/{publicId}` | 更新；`sourceText` 出现则重新校验并刷新 META 派生列 | `{name?, description?, sourceText?}` | 200 实体 | 404 / 403 / 400 |
| DELETE `/{publicId}` | 删除 | — | 204 | 404 / 403 |
| POST `/validate` | 编辑器试跑（不落库） | `{sourceText}` | 200 `{status:"OK", meta:{overlay,warmup,params,series}}` 或 `{status:"FAILED", error}` | — |
| GET `/{publicId}/series` | 计算序列 | query：`instrumentId`、`interval`、`limit?（默认300，≤2000）`、META 每个参数一个同名 query（缺省用 default；int 参数须整数；非有限数 400） | 200 序列响应 | 404（标的/指标不存在）；409 `CONFLICT`（status=ERROR）；400 参数非法/用户代码运行错误；502 `UPSTREAM_ERROR`（Runtime 不可达/超时） |

## 序列响应

```json
{
  "instrumentId": "BINANCE:SWAP:BTC-USDT",
  "interval": "15m",
  "asOf": "2026-10-10T09:45:00Z",
  "indicator": {"publicId": "3f0c…", "name": "我的VOL均线", "overlay": false},
  "series": [{"key":"volMa","type":"line","color":"#f0b90b"}],
  "points": [{"openTime":"2026-10-10T09:30:00Z","values":{"volMa":"1234.5"}}]
}
```

- `points` 截尾到 `limit` 根、与 candles 相同的 openTime（ISO 字符串）；values 全字符串、可稀疏。
- 前端按 openTime 对齐蜡烛时间轴；`overlay=true` 主图叠加（共享价格轴），否则副图独立窗格。

## Python Runtime 内部契约（Java↔FastAPI，非公开 API）

- `POST /v1/indicators/validate` `{sourceText, contractVersion}` → `200 {status:"OK"|"FAILED", error?, meta?{overlay,warmup,params,series}}`
- `POST /v1/indicators/compute` `{sourceText, bars:[{openTime,open,high,low,close,volume}](≤50000, 字段≤64字符), params:{}（int 保持 int）, seriesKeys:[], limit?, timeout?(0.1..10 服务端钳制), contractVersion}` → `200 {series:[…], points:[…]}`；用户代码失败/超时 → `400 {detail}`
- 两端点要求 `X-Runtime-Token` 头与 `TRADEPULSE_RUNTIME_TOKEN` 环境变量一致（未配置时不设防，本地开发模式）；`/v1/transpile` 维持无鉴权（纯文本变换）
- 子进程兜底：`python3 -m tradepulse_runtime.indicator_compute`，stdin JSON `{"mode":"validate"|"compute", …同上}`，stdout 同构 JSON，非零退出 stderr 为 `{"message":…}`
- 沙箱静态防护（validate 与 compute 路径均生效）：禁 import、禁双下划线属性/名字访问（阻断对象图逃逸）、`__builtins__` 白名单 + math、墙钟超时、输出点数 ≤ bars 数、单值字符串 ≤64 字符

## Agent / MCP（Phase II，规划）

`create_indicator` / `update_indicator` / `list_indicators`（与 `create_strategy` 同款工具注册）。
