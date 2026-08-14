# TradePulse：P4 LIVE 下单路径（骨架）设计

**Status:** Approved（连续交付锁定 2026-08-14）  
**Date:** 2026-08-14  
**Related:** [p4 full draft](2026-08-05-p4-exchange-live-agent-design.md)、[exchange connections](2026-08-14-p4-exchange-connections-design.md)、[p3-paper-signal](2026-08-10-p3-paper-signal-design.md)  
**API：** [2026-08-14-p4-live-orders-api](../api/2026-08-14-p4-live-orders-api.md)

---

## 1. Goals

- `strategies.execution_json.mode` 允许 `LIVE`（在已有 OFF|PAPER 上扩展）。
- LIVE 意向单：须绑定 **ACTIVE** `exchange_connections.publicId`（字段 `connectionPublicId`）。
- execution engine：`mode=LIVE` 时走 LiveBroker 骨架——**本刀默认 dry-run**：将订单标 `REJECTED` 并写明 `LIVE_BROKER_NOT_ENABLED`，除非 `TRADEPULSE_LIVE_TRADING=1` 且实现了最小 Binance TESTNET market 下单。
- 前端策略 About：执行模式可选 LIVE + 连接选择器（读 connections 列表）。

## 2. Non-goals

- 完整状态机 / WS 对账 / OKX / 合约
- Fusion Book / Agent
- MAINNET 默认开启（MAINNET 仅当显式 env 允许）

## 3. Locked

| 项 | 决定 |
| --- | --- |
| 安全默认 | LIVE trading **默认关闭**（env 门闩） |
| 连接 | 必须 ACTIVE；否则 Java 创建 execution 配置 **409** |
| 本刀 | 配置面 + engine 门闩 + 可选 TESTNET market stub |
