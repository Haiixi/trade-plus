# TradePulse P1：行情 / 分类 / 自选 API

**Status:** Living doc（随 [P1 设计](../specs/2026-08-02-p1-marketdata-watchlist-design.md) 演进）  
**Related:** [P1 设计](../specs/2026-08-02-p1-marketdata-watchlist-design.md)、[P1 计划](../plans/2026-08-03-p1-marketdata-watchlist.md)、[P0 API](2026-08-01-p0-engineering-skeleton-api.md)、[user-auth-api](2026-08-01-user-auth-api.md)  
**取代：** [旧 P1 加密-only 草稿](2026-08-01-p1-crypto-marketdata-api.md)（勿再实现）

全局约定：金额/价格字段 JSON 一律为 **字符串**；时间 ISO-8601；错误体 `{"code","message"}`；对外标的 ID 为 `instrumentId`（`{VENUE}:{PRODUCT}:{SYMBOL}`）。

控制器用 `ResponseEntity`；DTO 放 `com.tradepulse.marketdata.dto.*` / `com.tradepulse.watchlist.dto.*`，不与 `*.api` 混放。

---

## 接口清单

### Instruments

| 方法 | 路径 | 鉴权 | 请求要点 | 成功响应 |
| --- | --- | --- | --- | --- |
| GET | `/api/v1/marketdata/instruments` | Access | Query：`assetClass`（必填 `CN_STOCK`\|`CRYPTO`）、`q?`、`categoryId?`、`page?`（默认 0）、`size?`（默认 50，最大 200） | **200** 分页：`items[]`、`page`、`size`、`total` |
| GET | `/api/v1/marketdata/instruments/{instrumentId}` | Access | Path：`instrumentId` | **200** 标的 + `categories[]` 摘要 |

**Instrument 字段：** `instrumentId`, `assetClass`, `venue`, `symbol`, `name`, `baseCurrency?`, `quoteCurrency?`, `productType`, `status`；列表项可附 `lastPrice?`, `changePct?`, `volume?`, `asOf?`（来自最近 `1d` candle，无则 null）。

### Categories

| 方法 | 路径 | 鉴权 | 请求要点 | 成功响应 |
| --- | --- | --- | --- | --- |
| GET | `/api/v1/marketdata/categories` | Access | Query：`assetClass`（必填）、`scope?`（`SYSTEM`\|`USER`，缺省两者；USER 仅本人） | **200** `{ items: Category[] }` |
| POST | `/api/v1/marketdata/categories` | Access | Body：`scope`, `assetClass`, `name`, `slug`, `description?`, `sortOrder?` | **201** `Category` |
| PATCH | `/api/v1/marketdata/categories/{categoryId}` | Access | Body：可改 `name`, `description`, `sortOrder`（不可改 `scope`/`assetClass`/`slug`） | **200** `Category` |
| DELETE | `/api/v1/marketdata/categories/{categoryId}` | Access | — | **204**；级联删成员关联 |
| GET | `/api/v1/marketdata/categories/{categoryId}/instruments` | Access | 分页同 instruments | **200** 分页 Instrument |
| POST | `/api/v1/marketdata/categories/{categoryId}/instruments` | Access | Body：`{ "instrumentIds": ["…"] }` | **204**；`assetClass` 不一致 → 400 |
| DELETE | `/api/v1/marketdata/categories/{categoryId}/instruments/{instrumentId}` | Access | — | **204** |

**Category 字段：** `categoryId`, `scope`, `assetClass`, `name`, `slug`, `description`, `sortOrder`, `instrumentCount?`。

权限：USER 仅 owner；SYSTEM 的写操作 P1 允许任意登录用户（日后收紧）。

### Candles

| 方法 | 路径 | 鉴权 | 请求要点 | 成功响应 |
| --- | --- | --- | --- | --- |
| GET | `/api/v1/marketdata/candles` | Access | `instrumentId`, `interval`（`1d`\|`1w`\|`1M`\|`1y`）、`from?`、`to?`、`limit?`（默认 300，最大 2000） | **200** `{ items: Candle[], source?, asOf? }` |

**Candles 查询语义：**

- `from`+`to`：闭区间过滤；再按 `limit` 从尾部截断（若提供）。
- 仅 `to`+`limit`：返回 `open_time < to` 的最新 N 根（升序），供左滑加载更早历史。
- 仅 `limit`：最新 N 根。
- `1w` / `1M` / `1y`：若无足够原生行，由 `1d` 读时聚合。

**Candle：** `instrumentId`, `venue`, `interval`, `openTime`, `open`, `high`, `low`, `close`, `volume`, `source`, `asOf`（金额字符串）。

### Indicators

| 方法 | 路径 | 鉴权 | 请求要点 | 成功响应 |
| --- | --- | --- | --- | --- |
| GET | `/api/v1/marketdata/indicators` | Access | `instrumentId`, `interval`, `indicators`（逗号分隔：`MA,BOLL,MACD,KDJ`）、`from?`、`to?`、`limit?` | **200** 见下；按窗口 **内存计算**返回，**不写** `indicator_series` |
| POST | `/api/v1/marketdata/indicators/recompute` | Access | Body 见下 | **202** `{ "jobId": "…" }`；已有 RUNNING → **409** `RECOMPUTE_IN_PROGRESS` |
| GET | `/api/v1/marketdata/indicators/recompute/{jobId}` | Access | — | **200** Job 状态 |

**GET indicators 响应：**

```json
{
  "instrumentId": "CN:SPOT:600519.SH",
  "interval": "1d",
  "asOf": "2026-08-01T07:00:00Z",
  "series": {
    "MA": {
      "paramsHash": "MA_5_10_20",
      "points": [
        { "openTime": "2026-07-01T00:00:00Z", "values": { "ma5": "1700.12", "ma10": "1688.00", "ma20": "1650.50" } }
      ]
    },
    "MACD": {
      "paramsHash": "MACD_12_26_9",
      "points": [
        { "openTime": "2026-07-01T00:00:00Z", "values": { "dif": "1.2", "dea": "0.8", "hist": "0.4" } }
      ]
    }
  }
}
```

固定参数：`MA_5_10_20`、`BOLL_20_2`（`mid`/`upper`/`lower`）、`MACD_12_26_9`、`KDJ_9_3_3`（`k`/`d`/`j`）。

**POST recompute body：**

```json
{
  "assetClass": "CN_STOCK",
  "instrumentIds": null,
  "intervals": ["1d"],
  "indicators": ["MA", "BOLL", "MACD", "KDJ"]
}
```

缺省：`instrumentIds` null=该 `assetClass` 全部 ACTIVE；`intervals`/`indicators` 缺省为 P1 全量。

**Job 响应：** `jobId`, `status`（`PENDING`\|`RUNNING`\|`SUCCEEDED`\|`FAILED`\|`CANCELLED`）, `progressDone`, `progressTotal`, `errorMessage?`, `createdAt`, `startedAt?`, `finishedAt?`。

### Sync / Import

| 方法 | 路径 | 鉴权 | 请求要点 | 成功响应 |
| --- | --- | --- | --- | --- |
| POST | `/api/v1/marketdata/sync/crypto` | Access | Body：`venue`（`BINANCE`\|`OKX`）、`symbol`、`interval`（`5m|15m|1h|4h|1d|1w|1M`）、`productType?`（`SPOT`\|`SWAP`，默认 `SPOT`；BINANCE SWAP 走 `fapi`）、`limit?`（默认 500，OKX 钳 300） | **200** `{ instrumentId, upsertedBars }` |
| POST | `/api/v1/marketdata/sync/cn` | Access | Body：`instrumentId`（已有 A 股标的）、`interval`（`5m|15m|1h`）、`limit?`（默认 480，最大 1023） | **200** `{ instrumentId, upsertedBars }`；**优先东财** `EASTMONEY_KLINE`，失败/空则回退新浪 `SINA_KLINE`；`open_time` 按 Asia/Shanghai 解析；东财成交量按手×100 转股数 |
| GET | `/api/v1/marketdata/cn-trend` | Access | Query：`instrumentId`、`ndays?`（默认 1，最大 5） | **200** `{ instrumentId, source: EASTMONEY_TREND, preClose, asOf, points:[{ time, price, avgPrice, volume }] }`；券商式当日分时 |
| POST | `/api/v1/marketdata/import/csv` | Access | multipart：`instruments?` 文件、`candles?` 文件、`categories?`、`memberships?`（至少一种） | **200** `{ instrumentsUpserted, candlesUpserted, categoriesUpserted, membershipsUpserted }`；失败整单回滚 |

CSV 列约定（UTF-8，首行为头）：

- **instruments：** `instrument_id,asset_class,venue,symbol,name,base_currency,quote_currency,product_type,status`
- **candles：** `instrument_id,venue,interval,open_time,open,high,low,close,volume,source,as_of`
- **categories：** `category_id,scope,asset_class,name,slug,description,sort_order`（USER 行忽略或拒绝；P1 CSV 仅 SYSTEM）
- **memberships：** `category_id,instrument_id,source`

### Watchlists

| 方法 | 路径 | 鉴权 | 请求要点 | 成功响应 |
| --- | --- | --- | --- | --- |
| GET | `/api/v1/watchlists/groups` | Access | — | **200** `{ items: Group[] }`；无「默认」则创建后返回 |
| POST | `/api/v1/watchlists/groups` | Access | `{ "name", "sortOrder?" }` | **201** Group；重名 409 |
| PATCH | `/api/v1/watchlists/groups/{groupId}` | Access | `{ "name?", "sortOrder?" }`；默认组不可改名 | **200** |
| DELETE | `/api/v1/watchlists/groups/{groupId}` | Access | — | **204**；默认组 → **400** `DEFAULT_GROUP_IMMUTABLE` |
| GET | `/api/v1/watchlists/groups/{groupId}/items` | Access | — | **200** `{ items: Item[] }`（可带 lastPrice） |
| POST | `/api/v1/watchlists/groups/{groupId}/items` | Access | `{ "instrumentId" }` | **201**；已存在 204 或 200 幂等 |
| DELETE | `/api/v1/watchlists/groups/{groupId}/items/{instrumentId}` | Access | — | **204** |

`groupId` 对外用字符串化内部 id 或 UUID——实现统一为 **数字字符串**（与表 `id` 一致）。默认组 `name` 固定 **`默认`**。

### WebSocket

| 路径 | 鉴权 | 说明 |
| --- | --- | --- |
| `/ws/marketdata` | Access：查询参数 `access_token` 或首帧 auth（实现选一种，文档写死为 **`?access_token=`**） | 文本 JSON |

客户端 → 服务端：

```json
{ "action": "subscribe", "instrumentId": "BINANCE:SPOT:BTCUSDT", "interval": "1d" }
{ "action": "unsubscribe", "instrumentId": "BINANCE:SPOT:BTCUSDT", "interval": "1d" }
```

服务端 → 客户端：

```json
{
  "type": "candle",
  "payload": { "instrumentId": "…", "venue": "BINANCE", "interval": "1d", "openTime": "…", "open": "…", "high": "…", "low": "…", "close": "…", "volume": "…", "source": "BINANCE_REST", "asOf": "…" }
}
```

无 token / 无效 → 关闭连接（4401 或等价）。

---

## 错误码（P1 增补）

| HTTP | code | 场景 |
| --- | --- | --- |
| 400 | `VALIDATION_ERROR` | 参数/CSV/assetClass 不一致 |
| 400 | `DEFAULT_GROUP_IMMUTABLE` | 删除或改名默认自选组 |
| 401 | `UNAUTHORIZED` | Access 无效 |
| 404 | `NOT_FOUND` | 标的/分类/分组/job 不存在或不可见 |
| 409 | `CONFLICT` | 分类 slug / 分组名冲突 |
| 409 | `RECOMPUTE_IN_PROGRESS` | 已有 RUNNING recompute |
| 502 | `UPSTREAM_ERROR` | 交易所 API 失败 |

---

## 实现计划

- [P1 计划](../plans/2026-08-03-p1-marketdata-watchlist.md)
