# TradePulse：P4 LIVE 起步（交易所连接 / 密钥）设计

**Status:** Approved（用户授权连续交付 2026-08-14；自行锁定）  
**Date:** 2026-08-14  
**Related:** [p4-exchange-live-agent-design](2026-08-05-p4-exchange-live-agent-design.md)（全量 Draft；本刀为其 **起步切片**）  
**API：** [2026-08-14-p4-exchange-connections-api](../api/2026-08-14-p4-exchange-connections-api.md)

---

## 1. Goals

- 用户可绑定交易所连接：元数据 + AES-GCM 密文密钥（`exchange_connections` / `exchange_secrets`）。
- 支持 `BINANCE|OKX` × `TESTNET|MAINNET`；列表/详情**永不**回显明文密钥。
- **校验（verify）**：拒绝声明含提现类权限；密文可解密；可选真实 TESTNET ping（配置开关，默认关以便离线测）。
- 账户页可管理连接；为后续 LIVE 下单铺底座。

## 2. Non-goals

- LIVE 下单、订单状态机、ccxt LiveBroker、StrategyBook / fusion、Agent
- 执行器内网 `/internal/verify-connection`（下刀；本刀 Java 侧本地校验 + 可选 REST ping）
- 提币、合约保证金、多 Key 轮换 UI

## 3. Architecture

```text
apps/web AccountPage
  → POST/GET/DELETE /api/v1/exchange/connections
  → POST .../{id}/verify
Java exchange 包
  · SecretCrypto（AES-GCM）
  · 加密落库；verify 更新 status
```

Master key：`tradepulse.secrets.aes-key`（缺省仅限本地/测试；生产必须环境变量覆盖）。

## 4. Data（Flyway **V13**）

同 P4 design §4 的 `exchange_connections` + `exchange_secrets`（本仓当前最新为 V12，故用 **V13**）。

## 5. Acceptance

- [x] V13 迁移；CRUD + verify；响应无明文密钥
- [x] SecretCrypto 单测 roundtrip
- [x] 账户页可添加/列表/删除/校验连接
- [x] `npm run build`；相关 Java 测试通过

## 6. Locked

| 项 | 决定 |
| --- | --- |
| 范围 | 连接+密钥+verify 底座，不做 LIVE 下单 |
| 迁移 | V13 |
| 真交易所 ping | 配置可选，默认关 |
