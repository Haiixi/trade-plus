# TradePulse：本地 API 冒烟脚本

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** README 运维  
**API：** 无新接口（调用既有）

## Goals

- `scripts/smoke-api.sh`：对可配置 `BASE_URL` 做登录 → 列策略/books/tasks 相关只读 → 可选跳过写操作。
- 环境变量：`BASE_URL`（默认 http://localhost:8080）、`SMOKE_EMAIL`/`SMOKE_PASSWORD`（或注册一次性）。
- 失败非零退出；成功打印 OK 步骤。

## Non-goals

- 真交易所 LIVE、完整 Playwright UI、CI 强制门禁（可后续接入）

## Acceptance

- [ ] 脚本可在本地对已启动 Java 跑通（需有效账号或自注册）
- [ ] README 运维节链到脚本
