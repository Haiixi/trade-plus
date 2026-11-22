# 指标输出契约扩展与多周期取数 API

Base：`/api/v1/custom-indicators`（Bearer JWT）

关联设计：[indicator-output-contract-mtf-design](2026-11-22-indicator-output-contract-mtf-design.md)

## 1. 变更摘要

| 端点 | 变化 |
| --- | --- |
| `GET /builtins` | 不变 |
| `POST /`（创建） | 请求体新增可选 `outputs`；响应回显 |
| `PUT /{publicId}` | 同上；`sourceText` 变化时重新四层校验 |
| `POST /validate` | 响应新增 `outputs` 结构回显与点数统计 |
| `GET /{publicId}/series` | 响应新增 `markers` / `bands` / `levels`；query 新增 `lookahead` |
| `POST /transpile` | 不变（仅产出 `series`；markers/bands 在 P2 阶段再扩展） |

## 2. 数据结构

### 2.1 outputs（META 声明部分）

```json
{
  "markers": [{"key": "bos", "shape": "label_up", "text": "BOS", "color": "#089981", "location": "below"}],
  "bands":   [{"key": "ob", "color": "#2157f3", "opacity": 0.15}],
  "levels":  [{"key": "pivot", "style": "solid", "color": "#F23645"}]
}
```

- `shape ∈ {label_up, label_down, circle, cross}`；`location ∈ {above, below, at}`
- `style ∈ {solid, dashed, dotted}`
- 每个数组 ≤ 6 项；`key` 全局唯一（跨 series/markers/bands/levels）
- 缺省 `{}` 表示 v1 行为

### 2.2 创建/更新请求

```json
{
  "name": "BOS 结构",
  "description": "",
  "overlay": true,
  "warmup": 250,
  "paramsSchema": [{"key": "len", "type": "int", "default": 20, "min": 2, "max": 200}],
  "series": [{"key": "basis", "type": "line", "color": "#878b94"}],
  "outputs": {
    "markers": [{"key": "bos", "shape": "label_up", "text": "BOS", "color": "#089981"}]
  },
  "sourceText": "META = {...}\ndef compute(ctx): ..."
}
```

响应 `201` 同构；`status` 为 `ACTIVE`/`ERROR`（沿用）。

### 2.3 序列查询

`GET /{publicId}/series?instrumentId=...&interval=1d&limit=300&lookahead=strict&<params...>`

新增 query：

| 参数 | 取值 | 默认 | 说明 |
| --- | --- | --- | --- |
| `lookahead` | `strict` \| `tv` | `strict` | 高周期数据是否暴露进行中的 bar；`tv` 仅用于图表对照 |

响应（在既有 `points` 基础上扩展）：

```json
{
  "instrumentId": "BINANCE:SPOT:BTCUSDT",
  "interval": "1h",
  "asOf": "2026-11-21T23:00:00Z",
  "indicator": {"publicId": "...", "name": "BOS 结构", "overlay": true},
  "series": [{"key": "basis", "type": "line", "color": "#878b94"}],
  "points": [{"openTime": "2026-11-20T00:00:00Z", "values": {"basis": "101.23"}}],
  "markers": [{"openTime": "2026-11-20T04:00:00Z", "key": "bos", "text": "BOS"}],
  "bands": [{"from": "2026-11-20T00:00:00Z", "to": "2026-11-20T08:00:00Z",
             "key": "ob", "top": "102.5", "bottom": "100.1"}],
  "levels": [{"openTime": "2026-11-20T00:00:00Z", "key": "pivot", "value": "101.0"}],
  "warnings": []
}
```

- 数值一律**字符串**（沿用 `MoneyFormats`）；`bands` 的 `from/to` 为 bar 的 `openTime`。
- 未声明的输出返回空数组，字段始终存在（便于前端判断）。
- 高周期数据不足时：`warnings` 追加 `{"code":"MTF_INSUFFICIENT_BARS","interval":"1d"}`，不返回 5xx。

## 3. 错误

| 场景 | HTTP | code |
| --- | --- | --- |
| `outputs` 结构非法 / key 重复 / 超出上限 | 400 | `INVALID_OUTPUTS` |
| `lookahead` 非枚举值 | 400 | `INVALID_LOOKAHEAD` |
| 计算超时 | 504 | `UPSTREAM_TIMEOUT` |
| Runtime 不可用（HTTP + 子进程均失败） | 502 | `UPSTREAM_ERROR` |
| 指标 `status=ERROR` | 409 | `INDICATOR_NOT_ACTIVE` |

## 4. Python Runtime 内部契约

`POST /v1/indicators/compute`（需 `X-Runtime-Token`）请求体扩展：

```json
{
  "mode": "compute",
  "contractVersion": "2",
  "sourceText": "...",
  "params": {"len": 20},
  "bars": [...],
  "mtf": {"1d": [...], "1w": [...]},
  "lookahead": "strict",
  "limit": 300
}
```

响应新增 `markers` / `bands` / `levels` / `warnings`；`contractVersion` 由 `1` 升为 `2`，Java 侧按版本兼容（缺失即视为 v1）。

CLI 兜底：`python3 -m tradepulse_runtime.indicator_compute`，`{"mode":"compute", ...}` 同上，额外支持 `"mtf"`。

## 5. 兼容

- `contractVersion=1` 的旧请求/响应仍被接受（无 `mtf`、无新输出）。
- 前端未升级时忽略新增字段。
