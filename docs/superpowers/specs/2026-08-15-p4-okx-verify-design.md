# TradePulse：OKX 连接验证（起步）

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [exchange connections](2026-08-14-p4-exchange-connections-design.md)  
**API：** [2026-08-15-p4-okx-verify-api](../api/2026-08-15-p4-okx-verify-api.md)

## Goals

- Exchange connection `venue=OKX`（及 `OKX_DEMO` / test 标识按现有枚举扩展）可创建并 **verify**：REST 鉴权探测成功 → ACTIVE。
- LIVE 下单路径：若 connection 为 OKX → 明确 `REJECTED` reason `OKX_BROKER_NOT_ENABLED`（本刀不下真单）。
- 前端连接表单可选 OKX / OKX DEMO。

## Non-goals

- OKX 真市价单、WS、统一账户复杂权限

## Acceptance

- [x] Java verify OKX（RestClient 签名 GET `/api/v5/account/balance`）
- [x] Engine LIVE OKX → REJECTED `OKX_BROKER_NOT_ENABLED`（不调用交易 API）
- [x] 相关测通过
