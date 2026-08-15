# P4 OKX 连接验证（不下真单）实现计划

> 连续交付。本刀只做连接 verify，不启用 OKX LIVE broker。

**Goal:** 可创建 `OKX` / `OKX_DEMO` 连接；verify 用签名只读探测；LIVE 下单路径明确拒绝。

**相关：** [design](../specs/2026-08-15-p4-okx-verify-design.md) · [api](../api/2026-08-15-p4-okx-verify-api.md)

## 范围

1. Java：`OkxSigner` + `OkxVerifyClient`（`GET /api/v5/account/balance`）；`passphrase_enc` 已在 V13，无需 V18。
2. Python：`venue` 以 `OKX` 开头 → `REJECTED` `OKX_BROKER_NOT_ENABLED`，不调用交易 API。
3. 前端：venue 含 OKX / OKX DEMO；选中 OKX* 才显示 passphrase。
4. 测试：签名向量、MockWebServer、pytest reject、`npm run build`。
