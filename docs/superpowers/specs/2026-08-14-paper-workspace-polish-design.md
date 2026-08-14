# TradePulse：模拟盘工作台打磨 设计

**Status:** Approved（对话确认 2026-08-14；开工）  
**Date:** 2026-08-14  
**Related:** [p3-paper-design](2026-08-09-p3-paper-design.md)、[p3-paper-signal-design](2026-08-10-p3-paper-signal-design.md)、[web-shell / AppShell 市场 Tab](2026-08-01-web-shell-design.md)  
**API：** [2026-08-14-paper-workspace-polish-api](../api/2026-08-14-paper-workspace-polish-api.md)  
**对话锁定：** 前端 UX + 改名/硬删 API；删户可级联历史单；`accounts.name` V12。

---

## 1. Goals

- 让 `/paper` 可用、可读：按 A股/加密过滤账户、可辨认列表、安全下单（标的搜索 + assetClass 一致）。
- 账户可 **改名**、可 **硬删除**（清测试脏数据）。
- 前后端同阶段交付；不改 PAPER 撮合语义。

## 2. Non-goals

- 软归档 / 恢复
- 交易台大改版、K 线盘口
- LIVE、手续费、改手动单价规则
- 批量删户 API（UI 可循环调单删）

---

## 3. Architecture

```text
apps/web /paper
  · 市场 Tab / 页内过滤 → 账户列表
  · Instrument 搜索（P1 GET instruments）
  · PATCH name / DELETE account
    → Java PaperController
    → PG accounts (+ name) / 级联清 orders+fills
```

撮合仍走既有 execution_engine；本刀不改 Python worker。

---

## 4. Data model（Flyway **V12**）

```sql
ALTER TABLE accounts
  ADD COLUMN IF NOT EXISTS name VARCHAR(64) NOT NULL DEFAULT '';

COMMENT ON COLUMN accounts.name IS '用户可见账户名；空串则前端回退 assetClass+现金';
```

删除：`positions` 已 `ON DELETE CASCADE`。`orders.account_id` **无** CASCADE → 服务层事务内：

1. 校验无持仓（`quantity != 0` 的 position 行）  
2. 校验无 `status=NEW` 订单  
3. `DELETE fills WHERE order_id IN (SELECT id FROM orders WHERE account_id=?)`  
4. `DELETE orders WHERE account_id=?`  
5. `DELETE accounts WHERE id=?`

---

## 5. API（摘要）

见同 slug API。要点：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| PATCH | `/api/v1/paper/accounts/{publicId}` | `{ "name" }` |
| DELETE | `/api/v1/paper/accounts/{publicId}` | 204；冲突 409 |
| POST 创建 | 可选 `name` | |
| GET 列表/详情 | 增加 `name`、`createdAt` | |

---

## 6. Frontend

- **过滤：** AppShell `marketId`（cn-stock / crypto）过滤 `assetClass`；或页内 A股/加密 Tab（实现锁定一种：**跟 AppShell marketId**）。
- **列表项：** `name` 非空用之，否则 `A 股|加密 · {cash}`；副行短 `publicId`（前 8）+ `createdAt` 日期。
- **改名：** 行内或详情编辑；调 PATCH。
- **删除：** 确认对话框；409 展示原因。
- **下单：** `fetchInstruments({ assetClass })` 搜索选中写入 `instrumentId`；placeholder 随账户：`CN:SPOT:…` / `BINANCE:…`；CN_STOCK 数量旁提示「100 股整数倍」。
- **切换账户：** 重置下单表单（避免 A股账户残留 BTC id）。
- 订单「策略」列保持。

---

## 7. Acceptance

- [ ] V12 `name`；创建/PATCH/列表可见  
- [ ] 无持仓无 NEW 可删；有持仓或 NEW → 409；有历史单可删且订单/成交消失  
- [ ] `/paper` 按市场过滤；列表可读；标的搜索下单  
- [ ] 切换账户不串标的；`npm run build`  
- [ ] PaperApiTest 覆盖 rename/delete  

---

## 8. Locked decisions

| 项 | 决定 |
| --- | --- |
| 范围 | 前端 UX + name/DELETE |
| 删除 | 硬删；级联历史 orders/fills；禁持仓与 NEW |
| 名称 | `accounts.name` V12 |
| 实现 | 单页打磨，复用 fetchInstruments |
| 市场过滤 | 跟 AppShell marketId |
