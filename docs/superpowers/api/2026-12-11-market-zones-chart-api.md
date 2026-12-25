# 行情后端区域与区域面板 API（2026-12-11）

> 对齐设计：[2026-12-11-market-zones-chart-design.md](../specs/2026-12-11-market-zones-chart-design.md)
> 关联需求：B10、B36、B38；关联批次：`pir/2026-12-11-001-track-b-round1/`

本文记录前端为「K 线图优先读后端区域 + 区域面板」消费的后端接口、刷新时机、失败处理与本地约定。接口本身由后端已有能力提供，本轮不改 Java。

## 1. 区域列表

```
GET /api/v1/zones
```

需要登录；未认证返回 401。前端每次请求 `size=200`，只取第一页。

### 1.1 查询参数

| 参数 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `instrumentId` | string | 是 | 标的标识，例如 `BINANCE:SWAP:BTC-USDT` |
| `interval` | string | 是 | K 线周期，与图表当前周期一致 |
| `status` | string | 否 | 状态过滤，单值：`PROVISIONAL`、`ACTIVE`、`MITIGATED`、`INVALIDATED`、`EXPIRED` |
| `direction` | string | 否 | 方向过滤：`BULL`、`BEAR` |
| `zoneType` | string | 否 | 类型过滤：`ORDER_BLOCK`、`FVG`、`SWING`、`STRUCTURE` |
| `page` | number | 否 | 页码，默认 `0` |
| `size` | number | 否 | 每页条数，后端默认 `100`，夹在 1 到 200；前端固定传 `200` |

前端不传 `status`、`direction`、`zoneType`，一次取回当前标的与周期的全部状态区域，由前端按「有效区域」定义过滤显示。

### 1.2 响应

```json
{
  "items": [
    {
      "publicId": "6f1c2a9e-3b7d-5c41-9a2e-0d8f4b7c1e55",
      "instrumentId": "BINANCE:SWAP:BTC-USDT",
      "interval": "15m",
      "zoneType": "ORDER_BLOCK",
      "direction": "BULL",
      "top": "96450.5",
      "bottom": "95820",
      "anchorTime": "2026-12-11T06:15:00Z",
      "confirmedAt": "2026-12-11T06:30:00Z",
      "status": "ACTIVE",
      "source": "SMC",
      "strength": "0.8",
      "meta": {},
      "anchorIndex": 15420,
      "confirmIndex": 15421,
      "expiresAt": "2026-12-12T06:15:00Z",
      "invalidatedAt": null,
      "createdAt": "2026-12-11T06:31:02Z",
      "updatedAt": "2026-12-11T06:31:02Z"
    }
  ],
  "page": 0,
  "size": 200,
  "total": 1
}
```

响应字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `items` | array | 区域列表，按确认时间倒序 |
| `page` | number | 当前页码 |
| `size` | number | 当前页大小 |
| `total` | number | 满足条件的总数 |

`items` 中每条区域的字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `publicId` | string | 区域公开标识 |
| `instrumentId` | string | 标的 |
| `interval` | string | 周期 |
| `zoneType` | string | `ORDER_BLOCK`、`FVG`、`SWING`、`STRUCTURE` |
| `direction` | string | `BULL`、`BEAR` |
| `top` | string | 上沿价格（字符串数字） |
| `bottom` | string | 下沿价格（字符串数字） |
| `anchorTime` | string | 锚点时间（ISO） |
| `confirmedAt` | string | 确认时间（ISO） |
| `status` | string | `PROVISIONAL`、`ACTIVE`、`MITIGATED`、`INVALIDATED`、`EXPIRED` |
| `source` | string | 区域来源 |
| `strength` | string | 强度（字符串数字） |
| `meta` | object | 扩展信息 |
| `anchorIndex` | number \| null | 锚点 K 线下标 |
| `confirmIndex` | number \| null | 确认 K 线下标 |
| `expiresAt` | string \| null | 有效期截止（ISO）；月线与年线为 `null` |
| `invalidatedAt` | string \| null | 失效时间（ISO） |
| `createdAt` | string | 创建时间（ISO） |
| `updatedAt` | string | 更新时间（ISO） |

除 `meta`（对象）与 `anchorIndex`、`confirmIndex`（数字或 `null`）外，字段均为字符串；数值比较与格式化由前端解析。

### 1.3 前端客户端

- 文件：`apps/web/src/features/markets/marketZonesApi.ts`
- 类型：`MarketZone`、`MarketZoneList`
- 方法：`fetchMarketZones({ instrumentId, interval, page = 0, size = 200 })`
- 请求走 `apps/web/src/shared/http/client.ts` 的 `apiFetch`，与其他业务接口一致。

## 2. 刷新时机

| 时机 | 行为 |
| --- | --- |
| 切换标的或周期 | 立即请求；先清空已有区域，避免把上一个标的的区域画到新图上 |
| 最新一根已收盘 K 线的开盘时间变化 | 防抖 1.5 秒后在后台重新请求；期间保留已有区域，成功后整体替换 |
| 请求失败后 | 不自动重试；面板提供重试按钮，点击立即重新请求 |
| 分时周期 | 不请求，也不渲染区域面板 |

`refreshKey` 取最新一根已收盘 K 线的开盘时间。标的或周期已经变化时，之前发出的请求即使返回也丢弃，不写入状态。

## 3. 失败处理

- 非成功响应（包括 4xx、5xx）或网络失败时，取数 hook 置为 `error`，区域清空，面板来源显示「后端不可用」。
- 图表回退到本地研究层，传给图表的视图与改动前是同一个对象引用。
- 失败时面板展开后出现重试按钮。
- 认证失败按 `apps/web/src/shared/http/client.ts` 的现有实现处理，本功能不额外拦截：
  - 已注册鉴权绑定时，请求携带内存中的访问令牌；
  - 遇到 `401` 且未设置 `skipAuth` 时，先调用已注册的 `tryRefresh()` 刷新一次令牌，刷新成功后重发原请求；
  - 刷新失败或重发仍返回 `401` 时，`apiFetch` 按普通非成功响应抛出 `ApiError`：`status` 为 401；`code` 取响应体，缺失回退 `HTTP_ERROR`；`message` 取响应体，缺失回退状态文本或 `HTTP 401`；`messageZh` 取响应体，缺失为 `null`；
  - 本功能把它归入「后端不可用」并回退本地显示，不在此处做登录跳转或全局登出。

## 4. 本地存储键

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `tradepulse.marketZones.show` | 开 | 是否把后端区域合并到图表 |
| `tradepulse.marketZones.localPreview` | 关 | 后端区域为主时，是否把本地四类对象以预览样式叠加 |
| `tradepulse.marketZones.expanded` | 关 | 区域面板是否展开 |

## 5. `data-testid` 清单

| `data-testid` | 位置 |
| --- | --- |
| `market-zone-panel` | 区域面板容器 |
| `market-zone-toggle` | 展开/折叠按钮 |
| `market-zone-source` | 数据来源徽标 |
| `market-zone-show` | 「显示后端区域」开关 |
| `market-zone-local-preview` | 「本地预览」开关 |
| `market-zone-retry` | 重试按钮 |
| `market-zone-empty` | 空态 |
| `market-zone-row` | 区域行，带 `data-zone-id` |
| `market-zone-type` | 行内类型 |
| `market-zone-direction` | 行内方向 |
| `market-zone-status` | 行内状态 |
| `market-zone-range` | 行内价格区间 |
| `market-zone-anchor` | 行内锚点时间 |
| `market-zone-countdown` | 行内有效期倒计时 |
| `market-zone-invalidation` | 行内失效价 |

## 6. 枚举与文案

枚举标签在 `apps/web/src/shared/enumLabels.ts` 新增三张映射，并加入 `apps/web/tests/enumLabels.test.ts` 的映射清单：

| 映射名 | 覆盖的码值 |
| --- | --- |
| `ZONE_STATUS_LABELS` | `PROVISIONAL`、`ACTIVE`、`MITIGATED`、`INVALIDATED`、`EXPIRED` |
| `ZONE_TYPE_LABELS` | `ORDER_BLOCK`、`FVG`、`SWING`、`STRUCTURE` |
| `ZONE_DIRECTION_LABELS` | `BULL`、`BEAR` |

界面文案以 `market_zone_` 前缀定义在 `apps/web/src/shared/i18n.tsx` 的 `DICT`，中英各一条，具体 key 以代码实现为准，本文不逐条罗列。未知码值由 `enumLabel` 回退原码。

## 7. 信号查询接口

第 2 轮补充。B37 的后端信号箭头与悬停依据会引入信号查询接口（`GET /api/v1/signals` 等），本轮不消费，本文暂不约定。
