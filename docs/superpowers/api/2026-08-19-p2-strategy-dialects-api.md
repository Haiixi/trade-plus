# TradePulse：P2 策略方言 API

**Status:** Approved（2026-08-19）  
**Related:** [design](../specs/2026-08-19-p2-strategy-dialects-design.md)、[P2 策略 API](2026-08-01-p2-strategy-signals-api.md)

## 创建 `POST /api/v1/strategies`

`dialect`：`PYTHON` | `PINE_LIKE` | `PINE_SCRIPT` | `AISCRIPT`。

成功转译 / PYTHON 语法 OK → `status=ACTIVE`，`latestVersion.transpileStatus=OK`，`executableSource` 有值（PYTHON 等于 sourceText）。  
失败 → `ERROR` + `transpileError`。

详情 `latestVersion` 增加可选字段 `executableSource`。

## Resume

`POST .../resume`：要求最新版 `transpileStatus=OK`（不限 PYTHON）。

## Runtime（内网）

`POST {python-runtime}/v1/transpile`

```json
{ "dialect": "PINE_SCRIPT", "sourceText": "...", "contractVersion": "1" }
```

**200** `{ "executableSource": "def on_bar(ctx):\\n...", "contractVersion": "1" }`  
失败 **400** `{ "message": "unsupported: ..." }`（或等价错误体）。
