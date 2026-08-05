# TradePulse P0 工程骨架 API

**Status:** Living doc（随 [P0 工程骨架设计](../specs/2026-08-01-p0-engineering-skeleton-design.md) 演进）  
**Related:** [P0 工程骨架设计](../specs/2026-08-01-p0-engineering-skeleton-design.md)、[P0 实现计划](../plans/2026-08-01-p0-engineering-skeleton.md)

> 命名与对应 spec 对齐：`{与 design 相同前缀}-api.md`。各阶段 API 分文件维护，变更先改 spec，再同步本目录。

## 全局约定（自 P0 起）

- Base URL（本地）：`http://localhost:8080`
- 除特别标明「公开」外，一律需要：`Authorization: Bearer <access_jwt>`（自 P0.5 起生效；P0 无业务 API）
- 成功响应默认 JSON；错误体形如：`{"code":"EMAIL_TAKEN","message":"..."}`
- 对外用户标识用 `publicId`（UUID），不用内部 Long id
- Python Runtime（`:8091`）为 **内网接口**，不对 C 端开放

**禁止（自 P0.5 起）：** 客户端自行传 `userId` 指定归属；一律从 JWT 解析当前用户。

## 本阶段接口

| 方法 | 路径 | 鉴权 | 说明 |
| --- | --- | --- | --- |
| GET | `/actuator/health` | 公开 | Java 健康；依赖 PG 时需库已启动 |
| GET | `http://localhost:8091/health` | 公开（内网） | Python：`{"status":"UP","contractVersion":"1"}` |

**本阶段无业务 API。**

## 同系列 API 文档

| 阶段 | 文件 |
| --- | --- |
| P0 | 本文 |
| P0.5 | [user-auth-api](2026-08-01-user-auth-api.md) |
| P1 | [p1-crypto-marketdata-api](2026-08-01-p1-crypto-marketdata-api.md) |
| P2 | [p2-strategy-signals-api](2026-08-01-p2-strategy-signals-api.md) |
| P3 | [p3-backtest-paper-api](2026-08-01-p3-backtest-paper-api.md) |
| P4 | [p4-exchange-live-agent-api](2026-08-01-p4-exchange-live-agent-api.md) |
