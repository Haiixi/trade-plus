# 行情信号上图 API（2026-12-11）

> 对齐设计：[2026-12-11-market-signals-chart-design.md](../specs/2026-12-11-market-signals-chart-design.md)
> 关联需求：B37；关联工作流 B 第 2 轮

本文记录 B37 新增的信号查询接口与前端消费约定（取数、刷新、降级、`data-testid`、文案键）。

## 1. 信号查询

```
GET /api/v1/signals
```

需要登录；未认证返回 `401`，错误体 `code` 为 `UNAUTHORIZED`。

### 1.1 查询参数

| 参数 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `instrumentId` | string | 是 | 标的标识，例如 `BINANCE:SWAP:BTC-USDT` |
| `interval` | string | 是 | K 线周期，与图表当前周期一致 |
| `from` | string（ISO-8601） | 否 | `bar_time` 起始时间（含）；缺省不限制 |
| `to` | string（ISO-8601） | 否 | `bar_time` 结束时间（含）；缺省不限制 |
| `limit` | number | 否 | 返回条数上限；缺省 200，服务端夹在 1 到 200 |

时间参数由 Spring 直接绑定为 `Instant`；带时区偏移的写法可用（例如 `2026-12-11T01:30:00Z`）。前端当前只传 `instrumentId`、`interval`、`limit`，不传时间范围。

### 1.2 响应

```json
{
  "items": [
    {
      "id": 123,
      "strategyPublicId": "11111111-2222-3333-4444-555555555555",
      "bookPublicId": null,
      "sourceName": "趋势 SMC 组合",
      "instrumentId": "BINANCE:SWAP:BTC-USDT",
      "interval": "15m",
      "side": "BUY",
      "strength": "0.8",
      "barTime": "2026-12-11T01:45:00Z",
      "payload": {
        "thesis": {
          "trend": { "exec": "BULL", "htf": "BEAR" },
          "trigger": { "type": "BOS", "anchor": "2026-12-11T01:30:00Z", "level": "90000.00000000" },
          "zone": { "type": "ORDER_BLOCK", "status": "ACTIVE", "top": "90100", "bottom": "89900" }
        }
      },
      "createdAt": "2026-12-11T01:46:02Z"
    }
  ]
}
```

响应字段（`UserSignalListResponse`）：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `items` | array | 信号列表，按 `bar_time` 倒序、`id` 倒序 |

`items` 中每条信号（`UserSignalResponse`）的字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | number | 信号内部自增 id（图表标记 `ms:<id>` 用它） |
| `strategyPublicId` | string（UUID） \| null | 策略信号的策略公开标识；组合信号为 `null` |
| `bookPublicId` | string（UUID） \| null | 组合信号的组合公开标识；策略信号为 `null` |
| `sourceName` | string \| null | 产生信号的策略或组合名称（`COALESCE(st.name, b.name)`） |
| `instrumentId` | string | 标的 |
| `interval` | string | 周期 |
| `side` | string | 方向，如 `BUY` / `SELL` |
| `strength` | string \| null | 强度，`MoneyFormats.toPlain` 口径（去尾零十进制字符串） |
| `barTime` | string（ISO） | K 线开盘时间 |
| `payload` | object \| null | 信号 payload 原样返回；数据库为 `NULL` 或非法 JSON 时为 `null` |
| `createdAt` | string（ISO） | 创建时间 |

补充：

- `strategyPublicId` 与 `bookPublicId` 二选一（数据库 `chk_signals_source` 保证）。
- 只返回当前用户自己的策略（`strategies.user_id`）或策略组合（`strategy_books.user_id`）产生的信号。平台内置策略 `user_id` 为 `NULL`，不会命中。
- 列表不分页，只按 `limit` 截断；`limit` 缺省 200，超过 200 按 200，小于 1 按 1。

### 1.3 错误

| 状态 | 触发条件 | 错误体 |
| --- | --- | --- |
| `401` | 未登录 / 令牌无效 | `code` = `UNAUTHORIZED` |
| `400` | 缺少 `instrumentId` 或 `interval`（空串同样视为缺失） | `code` 为 `VALIDATION_ERROR`，`message` 为 `<参数名> is required`，`messageZh` 为 `<参数名> 不能为空` |
| `400` | `from` / `to` 不是合法的 ISO-8601 时间 | `code` 为 `VALIDATION_ERROR`，`message` 为 `parameter '<参数名>' has an invalid value`，`messageZh` 为 `参数「<参数名>」的取值无效`（全局异常处理统一格式） |

### 1.4 前端客户端

- 文件：`apps/web/src/features/markets/marketSignalsApi.ts`
- 类型：`MarketSignal`、`MarketSignalList`
- 方法：`fetchMarketSignals({ instrumentId, interval, limit = 200 })`
- 请求走 `apps/web/src/shared/http` 的 `apiFetch`，与其它业务接口一致。
- `MarketSignal` 前端类型与后端记录逐字段对应：`id`、`strategyPublicId`、`bookPublicId`、`sourceName`、`instrumentId`、`interval`、`side`、`strength`、`barTime`、`payload`、`createdAt`；`side` 在前端声明为 `'BUY' | 'SELL' | string`，未知方向按卖出样式绘制。

## 2. 图表映射约定

| 信号 | 标记 position | 标记 shape | 颜色 | 标记 id |
| --- | --- | --- | --- | --- |
| `side = 'BUY'` | `belowBar` | `arrowUp` | `chartPalette.up`（`#2e7d5b`） | `ms:<id>` |
| 其它（含 `SELL`） | `aboveBar` | `arrowDown` | `chartPalette.down`（`#b42318`） | `ms:<id>` |

- 标记大小固定 `1.5`，不写 `text`。
- `barTime` 解析后向下取整到秒；无法解析的信号在分组时丢弃。
- 只保留时间命中已加载 K 线集合的标记（`filterMarkersToBars`），与本地研究层标记合并后按时间升序。
- 信号标记不受「显示标签」开关与渲染预算降级影响。

## 3. 刷新时机

| 时机 | 行为 |
| --- | --- |
| 进入页面 / 切换标的或周期 | 清空信号并立即请求（状态 `loading`） |
| 最新一根已收盘 K 线开盘时间变化 | 防抖 1.5 秒后后台重取，期间保留已有信号 |
| 分时周期 | 不请求，状态 `idle` |
| 请求失败 | 信号清空，状态 `error`，不弹错误、不自动重试 |
| 标的或周期已变化的过期响应 | 按请求代次丢弃，不写入状态 |

刷新键与区域刷新键一致：最新一根已收盘 K 线的开盘时间。

## 4. 失败处理

- 非成功响应（含 4xx、5xx）或网络失败：取数 hook 置为 `error`，信号清空。
- 图表不画箭头、不显示 thesis 图例，K 线与其它绘制保持原样；页面不报错。
- 认证失败按 `apps/web/src/shared/http/client.ts` 的既有实现处理，本功能不额外拦截或跳转登录。

## 5. thesis 行与文案

thesis 行由图例渲染，标签键：

| 行 key | i18n key | 中文 | 英文 |
| --- | --- | --- | --- |
| `trend.exec` | `market_signal_thesis_trend_exec` | 执行周期趋势 | Exec trend |
| `trend.htf` | `market_signal_thesis_trend_htf` | 高周期趋势 | HTF trend |
| `trigger.type` | `market_signal_thesis_trigger` | 触发结构 | Trigger |
| `zone.type` | `market_signal_thesis_zone_type` | 区域类型 | Zone type |
| `zone.status` | `market_signal_thesis_zone_status` | 区域状态 | Zone status |

值本地化用到的键：

| i18n key | 中文 | 英文 | 用途 |
| --- | --- | --- | --- |
| `market_signal_source_unknown` | 未知来源 | Unknown source | `sourceName` 为空时的兜底 |
| `market_signal_trend_bull` | 看涨 | Bullish | 趋势值 `BULL` |
| `market_signal_trend_bear` | 看跌 | Bearish | 趋势值 `BEAR` |
| `market_signal_trigger_bos` | 突破 | BOS | 触发结构 `bos` |
| `market_signal_trigger_choch` | 结构反转 | CHoCH | 触发结构 `choch` |

- 方向用 `SIDE_LABELS`（`BUY` / `SELL`）。
- 区域类型与状态用 `apps/web/src/shared/enumLabels.ts` 的 `ZONE_TYPE_LABELS`、`ZONE_STATUS_LABELS`。
- 没有 thesis 的信号只显示「方向 · 来源」；未知码值原样显示。

## 6. `data-testid` 清单

| `data-testid` | 位置 |
| --- | --- |
| `chart-signal-thesis` | 悬停信号图例容器 |
| `chart-signal-thesis-line` | thesis 行，带 `data-key` |
| `chart-signal-markers` | `sr-only` 箭头镜像容器 |
| `chart-signal-legend` | 本地研究层事件图例容器（既有；信号图例据此决定纵向位置） |

`chart-signal-thesis` 内每条信号一个 `[data-signal-id]` 元素（`ms:<id>`），带 `data-side`；`chart-signal-markers` 内每个 `[data-signal-id]` 元素文本为 `ms:<id>|side|position|sec`。
