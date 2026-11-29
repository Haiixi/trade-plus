# 策略提醒与仓位风控 API 草案

**状态**：草案（待评审）
**日期**：2026-11-29
**相关**：[设计](../specs/2026-11-29-strategy-alert-position-risk-design.md) · [实施计划](../plans/2026-11-29-strategy-alert-position-risk.md) · [P0 全局约定](2026-08-01-p0-engineering-skeleton-api.md)

---

## 0. 全局约定

| 项 | 约定 |
| --- | --- |
| Base URL | `http://localhost:8080`，前缀 `/api/v1` |
| 鉴权 | `Authorization: Bearer <jwt>`；用户身份从 token 取，**禁止客户端传 `userId`** |
| 对外标识 | 一律 `publicId`（UUID 字符串），不暴露数据库 Long id |
| 数值 | **所有价格、数量、金额、比例均序列化为十进制字符串**（如 `"1900.0"`），避免浮点误差 |
| 错误体 | `{"code":"ZONE_NOT_FOUND","message":"..."}`，HTTP 状态与 `code` 同时表达语义 |
| 分页 | `?page=0&size=50`，响应 `{items:[], page, size, total}`；默认 `size=50`，上限 200 |
| 幂等 | 写操作支持 `Idempotency-Key` 请求头；执行下单另需 `orderToken`（预检签发，5 分钟有效，一次有效） |
| 时间 | 请求/响应统一 ISO-8601 UTC（`2026-11-27T04:00:00Z`） |

## 1. 仓位计划

### 1.0 止损模式与风险口径

| `stopMode` | 止损来源 | 风险计量 | 关键约束 |
| --- | --- | --- | --- |
| `PRICE` | 请求显式 `stop` | 止损距离 × 数量 | 常规校验 |
| `ZONE` | 区域推导（`zone.bottom/top ∓ buffer`） | 止损距离 × 数量 | 入场容差 30% 区域高度 |
| `WITH_STOP` | 接针单 + 随单止损 | 止损距离 × 数量 ≤ **1%** 权益 | 名义 ≤ 卫星额度 / 2 |
| `NO_STOP` | 接针单不挂止损 | **保证金** ≤ **2%** 权益 | 杠杆 ≤ 2x、watchdog 80%、`expiresAt=+48h` |

风险预算 `r` 按周期档取 `SCALP 1.0% / INTRADAY 2.0% / SWING 3.0% / POSITION 4.0%`，再与风险等级上限取更严。

### 1.1 计算（不落库）

`POST /api/v1/position-plans/calculate`

```json
{
  "accountPublicId": "acc_...",
  "instrumentId": "ETH-USDT",
  "leverage": 2,
  "side": "LONG",
  "stopMode": "ZONE",
  "stopTriggerMode": "FULL_CLOSE",
  "slippageBufferPct": "0.003",
  "zonePublicId": "8f21c0de-...",
  "entry": "1895.0",
  "target": "1960.0",
  "period": "INTRADAY",
  "riskLevel": "MEDIUM",
  "equity": "10000",
  "feeRate": "0.0005"
}
```

`stopMode=PRICE` 时用 `stop` 字段；`stopMode=ZONE` 时用 `zonePublicId`（服务端推导止损与 buffer）；接针单用 `stopMode=NO_STOP`（按保证金限额，服务端强制 `leverage ≤ 2`、`watchdog=80%`、`expiresAt=+48h`）。`stopTriggerMode` 取 `FULL_CLOSE|HALF_CLOSE|TRAIL_TO_BREAKEVEN`；`slippageBufferPct` 为限价止损的滑点缓冲（0.002–0.005）。`riskLevel` 可省略，由服务端按 §5 计算后回填。

响应：

```json
{
  "input": { "...": "回填后的完整输入" },
  "computed": {
    "riskBudget": "200", "stopDistance": "23.0", "stopPct": "1.21",
    "qty": "4.22", "notional": "7996.9", "margin": "3998.45",
    "marginUsage": "39.98", "exposureMultiple": "0.80",
    "rr": "2.83", "expectedProfit": "266.3", "expectedLoss": "105.06",
    "fees": "8.0", "converged": true, "convergeReason": "MARGIN_CAP",
    "theoreticalQty": "8.7", "actualRiskPct": "0.97"
  },
  "verdict": {
    "allowed": true,
    "checks": [
      {"code": "RISK_TIER_MATCH", "pass": true, "detail": "中风险：敞口 0.80x ≤ 1.0x，风险 0.97% ≤ 3%"},
      {"code": "MARGIN_CAP",      "pass": true, "detail": "理论 8.70 ETH 需 82.5% 占用，已按 40% 上限收敛到 4.22 ETH"},
      {"code": "LIQ_BUFFER",      "pass": true, "detail": "止损幅度 1.21% < 强平缓冲 30%"},
      {"code": "RR_MIN",          "pass": true, "detail": "R:R 2.83 ≥ 2.0"},
      {"code": "ENTRY_OUTSIDE_ZONE","pass": true,"detail": "入场 1895 在区域 [1880,1900] 内"}
    ],
    "suggestions": ["若想用满 2% 风险预算，可降到 1x 杠杆"]
  }
}
```

### 1.2 保存 / 查询 / 审批 / 执行

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/position-plans` | 保存为 `DRAFT`（请求体同 1.1，另可带 `note`） |
| `GET` | `/position-plans?status=DRAFT&page=0&size=50` | 列表（倒序） |
| `GET` | `/position-plans/{publicId}` | 详情（含计算快照与 checks） |
| `POST` | `/position-plans/{publicId}/approve` | `DRAFT → APPROVED`，记录审批人与时间 |
| `POST` | `/position-plans/{publicId}/execute` | `APPROVED → EXECUTED`；需 `orderToken`；返回 `orderPublicId` |
| `POST` | `/position-plans/{publicId}/reject` | `DRAFT → REJECTED`，需 `reason` |
| `DELETE` | `/position-plans/{publicId}` | 仅 `DRAFT/REJECTED/EXPIRED` 可删 |

执行请求：

```json
{"orderToken": "ot_...", "mode": "MANUAL", "clientRequestId": "req-..."}
```

执行响应：

```json
{"planPublicId": "...", "orderPublicId": "...", "status": "EXECUTED",
 "protectionStatus": "ATTACHED", "warnings": []}
```

`protectionStatus`：`ATTACHED`（止损/止盈已确认）/`PENDING_ATTACH`（成交后补挂中）/`FAILED`（已按兜底处理）。`fallback` 取值 `FULL_CLOSE`（默认，立即市价平仓）/`ALERT_ONLY`（仅 CRITICAL 告警），并附 `fallbackReason`。

## 2. 分仓与最大安全仓位

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/positions/allocation?accountPublicId=` | 当前各层额度、已用、剩余、是否锁仓 |
| `PUT` | `/positions/allocation` | 配置比例（`core/satellite/reserve` 之和 = 100，底仓 ≥50、卫星 ≤40） |
| `GET` | `/positions/ledger?layer=CORE&page=` | 分仓账本（持仓 + 标签 + 盈亏归因） |
| `GET` | `/positions/capacity?accountPublicId=&leverage=2` | 最大安全仓位核算（`u_cap`、`X_cap`、各层名义上限） |

`GET /positions/allocation` 响应：

```json
{
  "accountPublicId": "...",
  "equity": "10000",
  "leverage": 2,
  "caps": {"uCap": "40.00", "exposureCap": "0.80", "absoluteCap": "2.00"},
  "layers": {
    "CORE":      {"pct": "60", "notionalCap": "4800", "usedNotional": "3000", "remaining": "1800"},
    "SATELLITE": {"pct": "30", "notionalCap": "2400", "usedNotional": "1200", "remaining": "1200"},
    "RESERVE":   {"pct": "10", "notionalCap": "800",  "usedNotional": "0",    "remaining": "800"}
  },
  "locked": false,
  "lockedReason": null
}
```

## 3. 区域（Zones）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/zones` | 新建（手工框选/Agent）；`status` 初始 `ACTIVE` |
| `GET` | `/zones?instrumentId=&interval=&status=ACTIVE&page=` | 列表 |
| `GET` | `/zones/{publicId}` | 详情（含状态迁移时间线） |
| `PATCH` | `/zones/{publicId}` | 调整上下沿/强度/状态（状态机校验） |
| `DELETE` | `/zones/{publicId}` | 仅 `source=MANUAL` 可删 |

创建请求：

```json
{"instrumentId": "ETH-USDT", "interval": "1h", "type": "ORDER_BLOCK", "side": "BULLISH",
 "top": "1900.0", "bottom": "1880.0", "startTime": "2026-11-27T04:00:00Z",
 "endTime": null, "strength": "0.8", "source": "MANUAL"}
```

状态迁移约束：`ACTIVE → MITIGATED → BROKEN` 单调；`BROKEN` 不可回退（需新建区域）；`INDICATOR` 来源的区域不可手工改状态。

错误：`ZONE_STATE_INVALID`（非法迁移）、`ZONE_NOT_FOUND`、`ZONE_NOT_EDITABLE`（非本人或指标来源）。

## 4. 入场权限

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/permissions/{instrumentId}` | 当前权限状态与依据（趋势/结构输入、命中规则） |
| `GET` | `/permissions/{instrumentId}/history?from=&to=` | 状态迁移历史 |

响应：

```json
{
  "instrumentId": "ETH-USDT",
  "state": "VETO_LONG",
  "reason": "HTF 看跌订单块生效（zone 8f21c0de）",
  "inputs": {"trendRegime": "BULL", "trendStrength": "0.62",
             "htfStructureBias": "BEARISH", "atStructurePoint": "BEARISH_POINT"},
  "allowed": {"long": false, "short": true},
  "since": "2026-11-29T06:12:00Z",
  "updatedAt": "2026-11-29T06:12:00Z"
}
```

## 5. 风控

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/risk/level?accountPublicId=` | 当前风险等级与计算输入 |
| `GET` | `/risk/limits?accountPublicId=` | 生效限额（账户覆盖 > 用户 > 系统） |
| `PUT` | `/risk/limits` | 用户级覆盖（只能更严，不能放宽系统上限） |
| `POST` | `/risk/precheck` | 预检；通过返回 `orderToken`，失败返回 checks |
| `GET` | `/risk/snapshots?accountPublicId=&page=` | 历史风控快照 |
| `POST` | `/risk/kill-switch` | `{"action":"TRIGGER|RESET","reason":"..."}` |
| `GET` | `/risk/gates?instrumentId=` | 当前时段/流动性闸门状态 |

预检请求（可复用于任意下单前）：

```json
{"accountPublicId": "...", "instrumentId": "ETH-USDT", "side": "LONG",
 "qty": "5.0", "entry": "1895.0", "leverage": 2, "zonePublicId": "..."}
```

预检响应：

```json
{"allowed": false, "orderToken": null,
 "checks": [{"code":"ABSOLUTE_CAP_EXCEEDED","pass":false,
             "detail":"新单名义 9,475 + 已用 12,000 = 21,475 > 20,000"}],
 "suggestions": ["减仓 ETH 至 2 ETH 后重试"]}
```

## 6. 提醒

### 6.1 渠道

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/alert-channels` | 列表（配置脱敏，仅返回是否已配置） |
| `POST` | `/alert-channels` | 新建（`FEISHU_APP`/`FEISHU_WEBHOOK`/`WECOM_GROUP`/`EMAIL`/`SMS`） |
| `PATCH` | `/alert-channels/{publicId}` | 修改配置/启停 |
| `DELETE` | `/alert-channels/{publicId}` | 删除 |
| `POST` | `/alert-channels/{publicId}/test` | 测试发送（返回 `delivered`/`errorCode`） |

创建（飞书自建应用）：

```json
{"kind": "FEISHU_APP", "name": "策略告警群",
 "config": {"appId": "cli_xxx", "appSecret": "***", "chatId": "oc_xxx"},
 "enabled": true}
```

### 6.2 规则

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/alert-rules` | 当前规则 |
| `PUT` | `/alert-rules` | 批量替换 |

```json
{"rules": [
  {"eventType": "SIGNAL_CREATED",   "level": "INFO",  "channelPublicIds": ["..."], "silenceSeconds": 300, "aggregateSeconds": 600},
  {"eventType": "RISK_LIMIT_BREACH","level": "CRITICAL","channelPublicIds": ["..."], "silenceSeconds": 0,   "aggregateSeconds": 0}
]}
```

### 6.3 事件（站内信）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/alert-events?level=&unread=true&page=` | 列表 |
| `POST` | `/alert-events/{publicId}/read` | 标记已读 |
| `POST` | `/alert-events/read-all` | 全部已读 |
| `GET` | `/alert-events/{publicId}` | 详情（含送达明细与图表快照 URL） |

事件类型首批：`SIGNAL_CREATED`、`ORDER_SUBMITTED`、`ORDER_FILLED`、`ORDER_REJECTED`、`SL_TP_TRIGGERED`、`RISK_LEVEL_CHANGED`、`RISK_LIMIT_BREACH`、`DRAWDOWN_ALERT`、`POSITION_CAP_REACHED`、`PERMISSION_CHANGED`、`DIRECTION_VETOED`、`REVERSAL_WATCH`、`LIQUIDITY_GATE_TRIGGERED`、`DAILY_REPORT`。

## 7. 执行模式

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/execution-modes?accountPublicId=` | 当前各维度配置 |
| `PUT` | `/execution-modes` | 切换（`MANUAL/AUTO/AUTO_LIMITED`） |

```json
{"accountPublicId": "...", "strategyPublicId": null, "instrumentId": null,
 "mode": "AUTO_LIMITED", "limits": {"maxNotionalPerOrder": "500", "maxAutoOrdersPerDay": 10},
 "acknowledgedRisk": true}
```

约束：切到 `AUTO*` 需 `acknowledgedRisk=true` 且写审计；熔断期间强制 `MANUAL`；长线档（`POSITION`）切 `AUTO` 返回 `AUTO_NOT_ALLOWED_FOR_PERIOD`。

## 8. 事件总线与推送

- 内部通道（`pg_notify`）：`alert_event_created`、`permission_changed`、`risk_limit_breach`。
- 前端先用轮询（30s）读 `/alert-events?unread=true`；后续可加 `/ws/alerts`（本阶段不实现）。
- 告警快照图：`GET /alert-events/{publicId}/snapshot.png`（服务端渲染，鉴权后返回 PNG）。

## 9. 错误码

| code | HTTP | 含义 |
| --- | --- | --- |
| `ZONE_NOT_FOUND` | 404 | 区域不存在 |
| `ZONE_STATE_INVALID` | 409 | 区域状态迁移非法 |
| `ZONE_NOT_EDITABLE` | 403 | 指标来源或非本人区域不可改 |
| `ENTRY_OUTSIDE_ZONE` | 200（警告） | 入场价偏离区域，`verdict.warnings` 返回 |
| `STOP_DISTANCE_DEVIATION` | 200（警告） | 止损距离偏离周期档基准，需二次确认 |
| `CONCENTRATION` | 200（警告） | 单标的/单策略敞口接近上限 |
| `CORRELATION` | 200（警告） | 与现有持仓相关性过高 |
| `MARGIN_CAP` | 200（已收敛） | 保证金超 `u_cap`，已收敛并回填 `converged=true` |
| `CASH_SUFFICIENT` | 422 | 保证金 > 可用余额 |
| `MIN_NOTIONAL` / `MIN_QTY` | 422 | 低于交易所最小名义/数量 |
| `LIMIT_LIVE_NOT_ENABLED` | 400 | LIVE 限价单未开放（M6 解除） |
| `PLAN_NOT_APPROVED` | 409 | 未审批即执行 |
| `ORDER_TOKEN_INVALID` | 400 | 预检令牌失效/已用/过期 |
| `RISK_LIMIT_BREACH` | 422 | 预检不通过 |
| `ABSOLUTE_CAP_EXCEEDED` | 422 | 突破 2 × 权益硬顶 |
| `POSITION_CAP_REACHED` | 422 | 已达最大安全仓位 |
| `DIRECTION_VETOED` | 422 | 权限闸门否决该方向 |
| `LIQUIDITY_GATE_BLOCKED` | 422 | 时段/流动性闸门拒绝开仓 |
| `AUTO_NOT_ALLOWED_FOR_PERIOD` | 422 | 长线档不允许 AUTO |
| `PROTECTION_FAILED` | 502 | 止损未挂上且兜底失败（已告警） |
| `CHANNEL_TEST_FAILED` | 502 | 渠道测试发送失败（附上游错误码） |

## 10. 兼容与迁移

- 新增接口不改变现有 `/api/v1/signals`、`/orders`、`/paper`、`/risk-rules` 的语义；`risk_rules` 四个字段保留，扩表后作为"子集视图"。
- 纸面盘（PAPER）与 LIVE 走同一套预检与限额；仅执行通道不同。
- 图表分支的 `chart-studies` 接口不变；区域自动落库（M5）通过内部端口送入 `zones`，不改既有 API。
