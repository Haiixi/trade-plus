# TradePulse P3.6：信号驱动 PAPER + 现网加固 设计

**Status:** Approved（对话确认 2026-08-10）  
**Date:** 2026-08-10  
**Related:** [p3-paper-design](2026-08-09-p3-paper-design.md)、[p2-strategy-signals-design](2026-08-05-p2-strategy-signals-design.md)、[web-strategy-workspace-design](2026-08-08-web-strategy-workspace-design.md)、[愿景稿 §3.6](2026-08-05-p3-backtest-paper-design.md)  
**API：** [2026-08-10-p3-paper-signal-api](../api/2026-08-10-p3-paper-signal-api.md)  
**对话锁定：** 单阶段（加固=plan Task 0）；全自动；固定 qty；账户在 `execution_json`；配置在策略说明 Tab；engine 短轮询 sweep 未消费信号写单。

---

## 1. Goals

- 策略开启 `execution_json.mode=PAPER` 后：新信号自动生成 PAPER 意向单并撮合（价=该 bar 收盘价）。
- 用户在策略工作区「说明」Tab 配置 `mode` / `accountPublicId` / `qty`。
- 同阶段 **Task 0 现网加固**：worker/角色/冒烟/versions 403 缺口。
- 前后端同阶段交付。

## 2. Non-goals

- LIVE、密钥、交易所客户端
- 半自动确认意向、notional/全仓翻转
- 手续费/滑点/T+1/涨跌停（仍仅 CN_STOCK 100 股倍数）
- 改手动单「客户端必传 price」规则
- 断点续算信号游标表（可用 sweep 扫未消费信号；幂等靠 `client_order_id`）

---

## 3. Architecture

```text
strategy_runner → INSERT signals + NOTIFY signal_created
                         ↓
execution_engine（扩展）
  · 短轮询/sweep 扫未消费信号
  · （本刀 MVP：短轮询/sweep；LISTEN signal_created 可选后续）
  · 读 strategies.execution_json
  · mode=PAPER → 查账户归属/assetClass、candle close
  · INSERT orders(NEW, strategy_id, price=close, qty, client_order_id=…)
  · 既有 process_order：SKIP LOCKED → FILLED|REJECTED

C 端：
  PUT /api/v1/strategies/{id}/execution  → 写 execution_json
  说明 Tab 表单；/paper 展示 strategy 归因订单
```

手动下单路径不变：Java → `orders(NEW)` → 同一 engine 撮合。

---

## 4. Data model（Flyway **V11**）

```sql
ALTER TABLE strategies
  ADD COLUMN execution_json JSONB NOT NULL DEFAULT '{"mode":"OFF"}';

COMMENT ON COLUMN strategies.execution_json IS
  '{"mode":"OFF|PAPER","accountPublicId":"<uuid>","qty":"<decimal>"}；engine 信号下单；P4 再扩 LIVE';
```

说明：远程库已有无关的 `V10__candles_intraday_intervals_comment`；本刀 `execution_json` 使用 **V11**。仓库补齐 V10 脚本以对齐 Flyway 历史。
`orders.price` **保持 NOT NULL**：信号单在 INSERT 时写入收盘价。  
`orders.strategy_id`：信号单非空；手动单仍可 NULL。  
幂等：`client_order_id` UNIQUE；信号单建议  
`sig:{strategyPublicId}:{barTimeIso}`（或内部 id 等价稳定串，实现锁定一种并测）。

Ops：确认 `runtime_executor` 对 `signals` / `strategies` / `candles` 有 SELECT（`create_runtime_executor_role.sql` 已含 GRANT；**升级后重跑脚本**为既有角色补齐权限，GRANT 幂等）。

---

## 5. 执行语义

| 条件 | 行为 |
| --- | --- |
| `mode=OFF` 或缺配置 | 忽略信号 |
| `mode=PAPER` 缺 `accountPublicId`/`qty` | 跳过 + 日志（不建单） |
| 账户不存在 / 非策略 owner / assetClass 不匹配 | 跳过 + 日志 |
| 策略非 ACTIVE | 跳过（仅 ACTIVE 应由 runner 产信号；仍防御） |
| 无对应 candle close | 跳过 + 日志 |
| `qty` 非法 | 跳过 + 日志（不建单）；CN_STOCK 非 100 倍在 **PUT execution** 时 **400**（保存校验）；撮合层仍保留 100 倍 REJECTED 作为防御 |
| BUY 现金不足 / SELL 持仓不足 | REJECTED |
| 重复同一 `client_order_id` | 不产生第二单 |

仅处理已落库的 `BUY`/`SELL`（`FLAT` 不入库）。

成交：fee=0；立即 FILLED；持仓 `strategy_id` 填信号策略（与账户仓位唯一键对齐现有 V9）。

---

## 6. API / Frontend（摘要）

见同 slug API 文档。

- `PUT .../execution`；StrategyDetail 增加 `execution`  
- 说明 Tab：mode 选择、本人 PAPER 账户下拉、qty、保存  
- `/paper` 订单行展示策略 publicId（可选 name）

---

## 7. Task 0 加固（同阶段）

- [x] README/ops：四进程启动（collector、strategy_runner、backtest、execution_engine）与 DSN 角色说明  
- [ ] 核对 `create_runtime_sandbox_role.sql` 与现表权限  
- [x] `create_runtime_executor_role.sql`：signals/strategies SELECT + orders INSERT（P3.6 GRANT 已写入脚本；升级后重跑）  
- [x] `StrategyApiTest`：`addVersion` 他人 → 403  
- [x] 冒烟：`smoke_p2_signal`、`smoke_p3_backtest`、`smoke_p3_paper`；新增信号→成交冒烟（本刀主验收）

---

## 8. Acceptance

- [x] V11 迁移；`execution_json` 默认 OFF  
- [x] 配置 PAPER + ACTIVE 策略 → 新信号 → 订单 FILLED/REJECTED 且归因 strategy  
- [x] 幂等：同一信号不重复成交  
- [x] OFF / 错误账户 → 无单  
- [x] 说明 Tab 可保存配置；`/paper` 可见策略单  
- [ ] Task 0 清单项完成  

---

## 9. Locked decisions

| 项 | 决定 |
| --- | --- |
| 打包 | 单 slug；加固=Task 0 |
| 自动化 | 全自动 |
| 仓位 | 固定 qty |
| 账户 | `execution_json.accountPublicId` |
| UI | 策略说明 Tab |
| 写单 | execution_engine |
| 价格 | candle close；orders.price 仍 NOT NULL |
| 迁移 | V11（V10 为既有 candles interval COMMENT） |
