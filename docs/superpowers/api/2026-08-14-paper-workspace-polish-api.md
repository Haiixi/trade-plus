# TradePulse：模拟盘工作台打磨 API

**Status:** Approved（对话确认 2026-08-14；开工）  
**Related:** [design](../specs/2026-08-14-paper-workspace-polish-design.md)、[p3-paper-api](2026-08-09-p3-paper-api.md)、[P0 全局约定](2026-08-01-p0-engineering-skeleton-api.md)、[P1 instruments](2026-08-03-p1-marketdata-watchlist-api.md)

本文件为 PAPER API **增量**；未列出端点仍以 p3-paper-api 为准。金额字符串、禁止传 `userId` — 见 P0。

---

## 账户字段增量

AccountSummary / AccountDetail 增加：

| 字段 | 说明 |
| --- | --- |
| `name` | 字符串；可为空串 |
| `createdAt` | ISO-8601（若旧响应已有则保持） |

### POST `/api/v1/paper/accounts` body 增量

```json
{ "assetClass": "CN_STOCK", "cash": "10000", "name": "测试户-平安" }
```

| 字段 | 规则 |
| --- | --- |
| `name` | 可选；≤64；默认 `""` |

---

## 改名

| 方法 | 路径 | 成功 |
| --- | --- | --- |
| PATCH | `/api/v1/paper/accounts/{publicId}` | **200** AccountDetail |

```json
{ "name": "主账户" }
```

| 字段 | 规则 |
| --- | --- |
| `name` | 必填键；可为 `""`；≤64 |

他人 → **403**；不存在 → **404**。

---

## 删除

| 方法 | 路径 | 成功 |
| --- | --- | --- |
| DELETE | `/api/v1/paper/accounts/{publicId}` | **204** 无 body |

| 场景 | 响应 |
| --- | --- |
| 存在 qty≠0 持仓 | **409** `CONFLICT` |
| 存在 `NEW` 订单 | **409** |
| 仅有 FILLED/CANCELLED/REJECTED 历史 | **204**；级联删除该账户 orders 及对应 fills，再删账户 |
| 他人账户 | **403** |
| 不存在 | **404** |

---

## 前端依赖的既有只读 API

| 用途 | 路径 |
| --- | --- |
| 标的搜索 | `GET /api/v1/marketdata/instruments?assetClass=&q=` |

---

## 本刀不做

- 归档字段、批量删除
- 改订单/撮合字段
