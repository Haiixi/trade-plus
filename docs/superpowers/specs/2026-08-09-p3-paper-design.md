# TradePulse P3.5：模拟盘 PAPER（手动下单）设计

**Status:** Approved（对话确认 2026-08-09）  
**Date:** 2026-08-09  
**Related:** [p3-backtest-design](2026-08-08-p3-backtest-design.md)、[web-strategy-workspace-design](2026-08-08-web-strategy-workspace-design.md)  
**API：** [2026-08-09-p3-paper-api](../api/2026-08-09-p3-paper-api.md)  
**愿景参考（部分 superseded）：** [2026-08-05-p3-backtest-paper-design](2026-08-05-p3-backtest-paper-design.md)

---

## 1. Goals

- PAPER 账户：创建、列表、详情（现金 + 持仓）。
- 手动下单：Java 写 `orders(NEW)`；Python execution engine 认领并立即 FILLED/REJECTED。
- Web `/paper` 账户工作台（前后端同阶段交付）。
- 成交价 **必须由客户端传入**；fee=0。

## 2. Non-goals

- 信号驱动下单、`strategies.execution_json`（见 [p3-paper-signal-design](2026-08-10-p3-paper-signal-design.md)）
- LIVE、密钥、交易所客户端
- 策略源码 update / 选股（见 [strategy-source-update-design](2026-08-09-strategy-source-update-design.md)）
- 手续费/滑点/T+1/涨跌停（仅 CN_STOCK 100 股整数倍）
- 模拟盘工作台 UX / 账户改名删除：见 [paper-workspace-polish-design](2026-08-14-paper-workspace-polish-design.md)

---

## 3. Architecture

```text
apps/web /paper
    → Java PaperController（薄门面）
    → PG accounts / positions / orders / fills
    → Python execution_engine（SKIP LOCKED 认领 NEW）
```

创建订单后可选 `NOTIFY order_created`；engine 亦短轮询。

---

## 4. Data model（Flyway **V9**）

表结构对齐愿景稿 `accounts` / `positions` / `orders` / `fills`（见旧 design §4），要点：

- `accounts.mode` 本阶段恒 `PAPER`
- `positions.strategy_id` 手动单为 NULL；唯一 `(account_id, instrument_id, strategy_id)`（PG 中 NULL 唯一性按标准处理：可用 `COALESCE(strategy_id,0)` 表达式唯一索引）
- `orders.price` **NOT NULL**（本刀手动单必填）
- `orders.client_order_id` UNIQUE 幂等
- `orders.status`：`NEW` \| `FILLED` \| `REJECTED` \| `CANCELLED`
- **不** `ALTER strategies ADD execution_json`

Ops：`create_runtime_executor_role.sql`（读 candles/instruments/signals 可选；读写 accounts/positions/orders；写 fills）。

---

## 5. Matching rules

- BUY：`cash >= qty * price` → 扣现金、增持仓（加权均价）
- SELL：持仓 qty 足够 → 减仓、加现金；清仓删/置零持仓行
- CN_STOCK：`quantity` 须为 100 的正整数倍，否则 REJECTED
- CRYPTO：无手数限制；quantity > 0
- fee=0；无滑点

---

## 6. Frontend

- 路由 `/paper`（需登录）；AppShell 启用「模拟盘」导航（或运行区入口）
- 左：账户列表 + 创建（assetClass + cash）
- 右：现金/持仓表、下单表单、订单列表（对 NEW 轮询）

---

## 7. Acceptance

- [ ] V9 + COMMENT
- [ ] 建账户 → 下单 FILLED → 现金/持仓正确
- [ ] CN_STOCK qty=50 → REJECTED
- [ ] 重复 clientOrderId 返回原单
- [ ] cancel NEW → CANCELLED
- [ ] `/paper` 可用；`npm run build`；smoke 脚本

---

## 8. Locked decisions

| 项 | 决定 |
| --- | --- |
| 范围 | 手动 PAPER only |
| 价格 | 客户端必传 |
| 前端 | `/paper` 独立页 |
| 迁移 | V9 |
| 信号驱动 | 另阶段：[p3-paper-signal-design](2026-08-10-p3-paper-signal-design.md) |
