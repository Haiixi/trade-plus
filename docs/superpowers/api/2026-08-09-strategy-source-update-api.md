# TradePulse：策略源码版本更新 API

**Status:** Approved（对话确认 2026-08-09）  
**Related:** [design](../specs/2026-08-09-strategy-source-update-design.md)、[P2 策略 API](2026-08-01-p2-strategy-signals-api.md)、[P0 全局约定](2026-08-01-p0-engineering-skeleton-api.md)、[P1 instruments](2026-08-03-p1-marketdata-watchlist-api.md)、[web-strategy-workspace-api](2026-08-08-web-strategy-workspace-api.md)

全局：Base URL、错误体、`publicId`、禁止客户端传 `userId` — 见 P0。均需 Access Token。

本文件为 P2 策略 API 的**增量**；未列出的端点仍以 P2 为准。

---

## 追加版本

| 方法 | 路径 | 鉴权 | 成功 |
| --- | --- | --- | --- |
| POST | `/api/v1/strategies/{publicId}/versions` | Access | **201** StrategyDetail（含最新版 `sourceText`） |

### Body

```json
{
  "sourceText": "def on_bar(ctx):\n    return {'side': 'FLAT'}\n"
}
```

| 字段 | 规则 |
| --- | --- |
| `sourceText` | 必填；非空白 |

**禁止** body 传 `userId` / `dialect` / `instrumentId` / `interval` / `name` / `versionNo`。  
`dialect` 服务端从当前最新版本拷贝。

### 行为摘要

- 他人 → **403** `FORBIDDEN`；不存在 → **404**
- 空/缺 `sourceText` → **400** `VALIDATION_ERROR`
- PYTHON：语法校验同 create  
  - OK：新版 `transpileStatus=OK`；策略 `ERROR`→`ACTIVE`（`errorCount=0`）；`PAUSED` 保持；`ACTIVE` 保持  
  - 失败：新版 `FAILED`；策略 → `ERROR`，`lastError` / `transpileError` 填原因  
- 非 PYTHON：新版 FAILED，策略 ERROR（`not implemented`）
- 创建后 `versionNo = 原最新 + 1`；可选/沿用现有策略 NOTIFY

响应形状同 P2 `StrategyDetail`。

---

## 选股（复用 P1，无新后端）

前端选股 Tab：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/marketdata/instruments?assetClass=&q=&page=&size=` | 见 P1；点选结果仅用于新建策略预填 |

---

## 错误码

沿用 P0 / P2：`VALIDATION_ERROR`、`NOT_FOUND`、`FORBIDDEN`、`UNAUTHORIZED`。本端点**不**用 409 表示语法失败（语法失败仍 **201** + 策略/版本进入 ERROR/FAILED，与 create 一致）。

---

## 本刀不做

- `PATCH` 策略行字段
- 版本列表 / 按 `versionNo` 回滚
- 改绑定标的的 API
