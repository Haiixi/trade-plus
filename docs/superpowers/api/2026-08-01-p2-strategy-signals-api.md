# TradePulse P2 策略与信号 API

**Status:** Approved（2026-08-07，对齐 [p2-strategy-signals-design](../specs/2026-08-05-p2-strategy-signals-design.md)）  
**Related:** [P2 设计](../specs/2026-08-05-p2-strategy-signals-design.md)、[P0 API 全局约定](2026-08-01-p0-engineering-skeleton-api.md)

全局约定（Base URL、错误体、`publicId`、禁止客户端传 `userId`）见 P0 API。本阶段均需 Access Token；用户身份仅从 JWT principal 解析。

**废弃（相对旧 Draft）：** Java→Python 的 `POST /v1/transpile`、`POST /v1/strategy/on-bar`。信号由 strategy runner 直写 PG；Java **只读** `signals`。

---

## C 端：策略

| 方法 | 路径 | 鉴权 | 请求要点 | 成功响应 |
| --- | --- | --- | --- | --- |
| POST | `/api/v1/strategies` | Access | Body 见下 | **201** 策略详情（含最新版本） |
| GET | `/api/v1/strategies` | Access | — | **200** `{ "items": [ StrategySummary, … ] }` |
| GET | `/api/v1/strategies/{publicId}` | Access | — | **200** StrategyDetail；他人 → **403** `FORBIDDEN` |
| POST | `/api/v1/strategies/{publicId}/pause` | Access | — | **200** 更新后详情；非 ACTIVE → **409** |
| POST | `/api/v1/strategies/{publicId}/resume` | Access | — | **200** 更新后详情；`errorCount` 清零；非 PAUSED/ERROR → **409** |
| POST | `/api/v1/strategies/{publicId}/versions` | Access | Body 仅 `sourceText` | **201** StrategyDetail；详见 [strategy-source-update-api](2026-08-09-strategy-source-update-api.md) |

### POST `/api/v1/strategies` body

```json
{
  "name": "up-bar-btc",
  "assetClass": "CRYPTO",
  "instrumentId": "BINANCE:SPOT:BTCUSDT",
  "interval": "1h",
  "dialect": "PYTHON",
  "sourceText": "def on_bar(ctx):\n    ..."
}
```

| 字段 | 规则 |
| --- | --- |
| `name` | 必填，≤128 |
| `assetClass` | `CN_STOCK` \| `CRYPTO`；须与 `instrumentId` 对应标的一致，否则 **400** |
| `instrumentId` | 必填；标的不存在 → **404** |
| `interval` | 必填；P2：`1d` \| `1w` \| `1M` \| `1y` \| `1h`（与 candles 已支持周期对齐） |
| `dialect` | `PYTHON` \| `PINE_LIKE`（及其他） |
| `sourceText` | 必填；PYTHON：服务端做语法校验（调 runner/本地 `ast.parse` 均可）；通过 → 版本 `transpileStatus=OK`、策略 `status=ACTIVE`；失败 → `transpileStatus=FAILED`、`status=ERROR`、`lastError` 填原因。`PINE_LIKE` 等 → 直接 `FAILED` + `ERROR`，文案含 `not implemented` |

**禁止** body/query 传 `userId`。

### StrategySummary / StrategyDetail（金额无；字符串时间 ISO-8601）

```json
{
  "publicId": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "name": "up-bar-btc",
  "assetClass": "CRYPTO",
  "instrumentId": "BINANCE:SPOT:BTCUSDT",
  "interval": "1h",
  "status": "ACTIVE",
  "errorCount": 0,
  "lastError": null,
  "latestVersion": {
    "versionNo": 1,
    "dialect": "PYTHON",
    "transpileStatus": "OK",
    "transpileError": null,
    "createdAt": "2026-08-07T12:00:00Z"
  },
  "createdAt": "2026-08-07T12:00:00Z",
  "updatedAt": "2026-08-07T12:00:00Z"
}
```

`StrategyDetail` 在 `latestVersion` 上额外包含 `sourceText`（列表接口可不返回源码以减负）。

`status`：`DRAFT` \| `ACTIVE` \| `PAUSED` \| `ERROR`（P2 创建路径不落长期 `DRAFT`：校验过直接 ACTIVE）。

---

## C 端：信号（只读）

| 方法 | 路径 | 鉴权 | 请求要点 | 成功响应 |
| --- | --- | --- | --- | --- |
| GET | `/api/v1/strategies/{publicId}/signals` | Access | `limit?`（默认 100，最大 500） | **200** `{ "items": [ Signal, … ] }` 按 `barTime` 倒序 |

```json
{
  "publicId": null,
  "strategyPublicId": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "instrumentId": "BINANCE:SPOT:BTCUSDT",
  "interval": "1h",
  "side": "BUY",
  "strength": "1.0",
  "barTime": "2026-08-07T11:00:00Z",
  "payload": { "reason": "up-bar" },
  "runnerId": "runner-1",
  "createdAt": "2026-08-07T11:00:01.234Z"
}
```

- `side`：`BUY` \| `SELL`（`FLAT` 不落库）
- `strength`：十进制字符串，语义 0..1
- 信号行无对外 `publicId` 时可不暴露；以 `(strategy, instrument, interval, barTime)` 幂等键为准
- 他人策略 → **403** `FORBIDDEN`

---

## 内部触发（非 HTTP API）

| 机制 | 说明 |
| --- | --- |
| `pg_notify('candle_updated', json)` | Java 在 candles upsert **提交后**发送；payload 含 `instrumentId`、`interval`、`openTime` |
| `pg_notify('strategy_changed', …)` | Java 在策略状态/版本变更后发送，供 runner 刷新 ACTIVE 缓存 |
| runner sweep | 每 30s 扫描落后标的补跑；幂等去重 |

SQL 直灌 candles 时运维可手动 `NOTIFY`，或依赖 sweep。

---

## 错误码（本阶段增量）

沿用 P0 错误体。常用：`FORBIDDEN`、`NOT_FOUND`、`VALIDATION_ERROR`、`CONFLICT`（pause/resume 非法状态）。
