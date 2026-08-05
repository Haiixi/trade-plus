# TradePulse P2 策略与信号 API

**Status:** Draft（待对应 design 确认后同步）  
**Related:** [P2 实现计划](../plans/2026-08-01-p2-strategy-signals.md)、[P0 API 全局约定](2026-08-01-p0-engineering-skeleton-api.md)

## C 端

| 方法 | 路径 | 鉴权 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/v1/strategies` | Access | 创建策略：`name`, `assetClass`, `dialect`, `sourceText`；服务端转译 |
| GET | `/api/v1/strategies` | Access | 当前用户策略列表 |
| GET | `/api/v1/strategies/{publicId}` | Access | 详情 + 最新版本转译状态 |
| GET | `/api/v1/strategies/{publicId}/signals` | Access | 该策略最近信号 |

**创建成功：** 返回 `publicId`, `status`（`ACTIVE`/`ERROR`）, `transpileStatus`。  
**归属：** 仅能读写自己的策略；越权 → `403` + `FORBIDDEN`。

## Python 内网（仅 Java 调用）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/v1/transpile` | DSL/Python 转译 |
| POST | `/v1/strategy/on-bar` | 沙箱跑 `on_bar` |

请求/响应带 `contractVersion`（当前 `"1"`）。
