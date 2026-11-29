# 策略提醒与仓位风控设计

**状态**：草案（待评审）
**日期**：2026-11-29
**范围**：策略提醒（多渠道告警）、仓位管理（区域止损 + 分仓）、风控管理（等级/限额/熔断）、执行模式（人工/自动）、深币实盘下单与保护止损

**相关文档**：[API 契约](../api/2026-11-29-strategy-alert-position-risk-api.md) · [实施计划](../plans/2026-11-29-strategy-alert-position-risk.md) · [指标与信号策略上图设计](2026-11-27-indicator-strategy-chart-design.md)

---

## 1. 背景与问题

平台已经具备"信号产生"的能力（策略订阅 → `signals` 落库）与"下单"的能力（PAPER 即时撮合、LIVE 币安/OKX 市价单），但**从信号到真实持仓之间缺三层**：

| 缺口 | 现状 | 后果 |
| --- | --- | --- |
| **提醒** | 无任何外部通知（只有站内页面） | 信号产生时用户不在电脑前就错过 |
| **仓位** | 用户自己拍手数 | 风险不可控，无法回答"这笔该开多少" |
| **风控** | `risk_rules` 只有 4 个金额/频率上限 | 挡不住"高杠杆小仓位绕过限额""连亏加仓"等真实风险 |

同时，图表分支（`features/261127_indicator-strategy-optimization`）已经能产出 SMC 结构与区域，为"**按结构失效点定止损**"提供了数据基础——这是本设计的主线。

## 2. 目标与非目标

### 2.1 目标

1. **提醒闭环**：信号/成交/风控/权限变化 → 事件入库 → 多渠道推送（飞书为主）→ 失败重试与站内兜底，带图表快照。
2. **仓位闭环**：结构区域 → 止损价 → 风险预算反推手数 → 保证金/敞口校验 → 建议单。
3. **风控闭环**：风险等级（由状态计算，不由用户自填）→ 限额矩阵 → 下单前预检 → 持仓中监控 → 熔断/冷静期。
4. **分仓硬顶**：底仓/卫星/储备三层额度，合计名义永不超 `2 × 权益`（2 倍满仓）。
5. **执行可切换**：`MANUAL` / `AUTO` / `AUTO_LIMITED` 按账户+策略+标的维度切换，带熔断降级与额度阶梯。
6. **实盘可原子**：深币下单随单带止盈止损；无法确认时走裸仓兜底，绝不裸奔过夜。

### 2.2 非目标（本期）

- 不做通用 SMC 自动转译（沿用图表分支的确定性实现）。
- 不做多交易所统一路由（深币为主通道，行情仍用币安）。
- 不做组合级优化（Kelly、风险平价）——留作进阶。
- 不改动现有策略执行链路（`on_bar`、`StrategyBook` 融合语义）。

## 3. 产品决策（已确认）

| # | 决策 | 结论 |
| --- | --- | --- |
| D1 | 提醒渠道 | **飞书**为主；企业微信可选；个人微信自动化不用于生产 |
| D2 | 飞书接入形态 | **自建应用**（需发图）；自定义机器人仅 P0 打通链路 |
| D3 | 风险阈值 | 按**交易周期档**分档，再与等级上限取严 |
| D4 | 杠杆 | 可配 1–10x，默认 2x，本期开放 1/2/3/5x |
| D5 | 品种范围 | 多合约 + 代币化美股/港股；按波动率类与交易时段差异化 |
| D6 | 执行模式 | 本期默认 `MANUAL`，支持切换 `AUTO`；长线默认不允许 AUTO |
| D7 | 告警内容 | 必须带图表快照（服务端渲染 PNG） |
| D8 | 纸面盘 | 与 LIVE 同一套风控（保证行为一致） |
| D9 | 区域驱动 | 止损由结构区域推导（SMC 主线），无区域时回退 ATR/价格 |
| D10 | 分仓比例 | 底仓 60% / 卫星 30% / 储备 10%（可随回测调整） |
| D11 | 最大安全仓位 | `safety_factor = 0.8`，`D_safe = 50%`，绝对硬顶 `2.0x` |
| D12 | 接针 | 允许无止损（`NO_STOP`），按保证金计量风险，watchdog 80% 强平 |
| D13 | 止盈止损类型 | 限价单 + 滑点缓冲 + watchdog 兜底 |
| D14 | 交易通道 | **深币下实盘**，币安仅行情；深币支持随单 TP/SL 但不支持 OCO |
| D15 | 锁仓时信号 | 只记录入库、不生成建议单 |

## 4. 领域模型

### 4.1 区域 `Zone`

```json
{
  "zoneId": "8f21c0de-...",
  "instrumentId": "ETH-USDT",
  "interval": "1h",
  "type": "ORDER_BLOCK | FVG | STRUCTURE | LIQUIDITY | SUPPLY_DEMAND",
  "side": "BULLISH | BEARISH",
  "top": "1900.0",
  "bottom": "1880.0",
  "startTime": "2026-11-27T04:00:00Z",
  "endTime": null,
  "status": "ACTIVE | MITIGATED | BROKEN",
  "strength": "0.8",
  "source": "INDICATOR | MANUAL | AGENT",
  "indicatorPublicId": null
}
```

状态机：`ACTIVE → MITIGATED`（回踩）`→ BROKEN`（收盘价击穿下沿/上沿 + 缓冲豁免规则）。只有 `ACTIVE` 可作入场依据；`MITIGATED` 仍可作止损参考；`BROKEN` 一律不可再用于新单。状态迁移落时间戳，供回测重放。

> 现有图表分支的 SMC 计算只产出"会话内显示对象"，**不落库**。本设计新增持久化 `zones`，是仓位与风控的输入；图表分支的自动落库作为后续增量（M5），M1 阶段支持手工/Agent 录入。

### 4.2 仓位计划 `PositionPlan`

一次"算仓位"的完整快照：输入（含止损方式 `PRICE`/`ZONE`、接针模式 `WITH_STOP`/`NO_STOP`、`stopTriggerMode`）→ 计算结果 → 校验明细 → 状态（`DRAFT/APPROVED/EXECUTED/EXPIRED/REJECTED`）。执行时把 `zoneId`、`permissionState`、`riskSnapshot` 一并写入，保证事后可复盘。手续费默认 taker **0.05%**（可配），双边计入预期盈亏。

### 4.3 分仓额度 `PositionAllocation`

按层记账：`CORE`（底仓）/`SATELLITE`（卫星）/`RESERVE`（储备）。实时计算 `used_u`、剩余额度、是否锁仓；每笔持仓带 `layer / strategy_role / period / zone_id / risk_amount` 标签。

### 4.4 入场权限 `PermissionState`

按标的维护的派生状态：`LONG_ONLY / SHORT_ONLY / BOTH_REDUCED / VETO_LONG / VETO_SHORT / OBSERVE_REVERSAL / RANGE_BOUND / NEUTRAL`，由趋势（HTF）+ 结构（HTF/MTF/LTF）输入按优先级裁决，每次变化产生事件。它是**否决权**，不是"再投一票"——因此不能复用现有 `StrategyBook` 的融合策略，需独立闸门（见 §7）。

### 4.5 风险限额 `RiskLimits`

等级（低/中/高）→ 限额矩阵 → 预检结果。限额来源优先级：账户级配置 > 用户级 > 系统默认。等级由状态计算（保证金占用、敞口、单笔风险、止损距离），用户只能选"更严"的等级。

### 4.6 告警 `AlertChannel / AlertRule / AlertEvent`

`AlertEvent` 是唯一事实源（事件键去重），`AlertRule` 决定"哪个事件发到哪个渠道、静默/聚合窗口"，`AlertChannel` 存加密配置（飞书 app_id/secret 或 webhook）。发送走异步队列 + 令牌桶，失败指数退避，最终落站内信。

## 5. 计算模型

### 5.1 仓位（风险预算驱动）

```
d  = |p0 − ps|                 止损距离
sp = d / p0                    止损幅度
R  = E × r                     风险预算（r 由周期档与等级取严）
q  = R / d                     理论数量
N  = q × p0                    名义价值
M  = N / L                     所需保证金
u  = M / E                     保证金占用率
X  = N / E = L × u             有效敞口倍数
k  = |pt − p0| / d             止盈 R 倍数
```

约束：`q` 按交易所步长向下取整；`q ≥ minQty`、`N ≥ minNotional`；若 `u > u_cap` 则按 `q = E × u_cap × L / p0` 二次收敛（宁可少开）。

### 5.2 区域止损

```
LONG :  stop = zone.bottom − buffer
SHORT:  stop = zone.top    + buffer
buffer = max(0.25 × ATR(14), 0.10 × zoneHeight, 2 × tickSize)
```

入场容差：`|entry − 边界| ≤ 0.30 × zoneHeight`，超出报 `ENTRY_OUTSIDE_ZONE` 警告。失效判定默认"收盘价击穿 + 深度插针豁免（> 2 × buffer 才触发）"。

触发动作（`stopTriggerMode`）：

| 模式 | 行为 | 适用 |
| --- | --- | --- |
| `FULL_CLOSE` | 全平（默认） | 通用 |
| `HALF_CLOSE` | 减半，等二次确认后再决定 | 区域边界不确定时 |
| `TRAIL_TO_BREAKEVEN` | 先移保本，再观察 | 已有浮盈、想博延续 |

止损/止盈用**限价单 + 滑点缓冲**（触发价与限价差 `0.2%–0.5%`，配置项 `slippageBufferPct`），并配 watchdog：价格越过限价 `2 × buffer` 仍未成交 → 判定"止损失效"→ 立即市价平仓 + CRITICAL 告警。也可整体切换为市价止损（`stopOrderType: LIMIT|MARKET`，默认 `LIMIT`）。

### 5.3 最大安全仓位与分仓

```
u_cap   = min(u_tier, 1 / (L × D_safe)) × safety_factor
X_cap   = L × u_cap
D_safe  = 0.50,  safety_factor = 0.80
X_abs   = 2.0            # 绝对硬顶：Σ名义 ≤ 2 × 权益
```

| 杠杆 | `u_cap`（×0.8 后） | 名义上限（1 万 U） | 敞口 |
| --- | --- | --- | --- |
| 2x | 80% | 16,000 | 1.6x |
| 3x | 53% | 16,000 | 1.6x |
| 5x | 32% | 16,000 | 1.6x |

三层额度按 `X_cap` 切分：底仓 60%、卫星 30%、储备 10%（底仓 ≥50%、卫星 ≤40% 为硬约束）。锁仓条件：`used_u + 新单保证金 > u_cap` → 拒绝并提示差额；`Σ名义 + 新单名义 > X_abs` → `ABSOLUTE_CAP_EXCEEDED`（任何层都不能突破）。

加仓：浮盈 ≥ 1R 且结构再确认，最多 2 次，量递减 1/2，止损整体上移保本。

杠杆对止损幅度的隐含上限：`L=2` 时约 30%、`L=5` 约 10%、`L=10` 约 4.5%（超过即 `LIQ_BUFFER` 硬拦截）。

分层纪律：卫星层连续亏损 N 笔暂停 **4 小时**（不影响底仓）；若 **100 笔**后卫星层 EV < 0，直接砍掉卫星层——"以长线为主"要用账本数据验证。

#### 5.3.1 新策略额度阶梯

| 阶段 | 准入 | 单笔名义上限 | 日自动笔数 | 层敞口 | 日亏上限 |
| --- | --- | --- | --- | --- | --- |
| L0 纸面 | 新建 | 不限 | 不限 | — | — |
| L1 孵化 | PAPER 满 30 笔或 4 周 | 100 U（1%） | 3 | ≤1% | 1% |
| L2 试运行 | L1 满 60 笔且 EV > 0 | 500 U（5%） | 10 | ≤5% | 2% |
| L3 生产 | L2 满 120 笔且 Sharpe ≥ 1、回撤 ≤ 10% | 2,000 U（20%） | 20 | 按等级 | 4% |

降级条件：连亏 3/4/5 笔、日亏超限、滑点 > **0.3%**（L1）→ 降一档；连续两次降级回 `MANUAL`。晋升需 95% 置信下 EV > 0；样本量按 `n ≈ (1.96 × σ_R / EV)²`（σ_R ≈ 1R）：EV=0.30R → ~43 笔、0.20R → ~96 笔、0.10R → ~384 笔。分数 Kelly 需 ≥200 笔样本，本设计不默认启用。

### 5.4 深结构接针

在**更高级别**的结构区下沿/上沿挂限价单埋伏（15m 进场用 1h/4h 区域），成交后按 §5.2 处理。两种止损模式：

| 模式 | 止损 | 单笔风险口径 | 额度 |
| --- | --- | --- | --- |
| `WITH_STOP`（默认） | 随单挂止损/止盈 | 止损距离 × 数量 ≤ **1%** 权益 | 名义 ≤ 卫星额度 × 1/2 |
| `NO_STOP`（允许） | 不挂止损 | **保证金** ≤ **2%** 权益（见下） | 名义 ≤ 卫星额度 × 1/3 |

共同约束：挂单有效期 **48 小时**（超时自动撤）；**同区域最多 1 笔、被套不补单**；区域 `status=BROKEN` 时**自动撤未成交挂单**；挂单即预占额度；受 §7 权限闸门约束（`VETO_LONG` 时不得挂多单接针）。

`NO_STOP` 的风险按**保证金**计量（爆仓亏光保证金，而非名义）：

```
保证金 ≤ R（默认 2% 权益）
杠杆 ≤ 2x
名义 = 保证金 × 杠杆 ≤ 卫星额度 / 3，且 Σ名义 ≤ 2 × 权益
同时最多 1 笔，同区域禁止补单
watchdog：浮亏 ≥ 保证金 × 80% → 市价强平
```

### 5.5 周期档与波动率

| 档 | 止损基准 | `r` | R:R 下限 | AUTO |
| --- | --- | --- | --- | --- |
| SCALP | 0.5–1.0 ATR | 1.0% | ≥2.5 | 允许 |
| INTRADAY | 1.0–1.5 ATR | 2.0% | ≥2.0 | 允许（默认档） |
| SWING | 1.5–2.5 ATR | 3.0% | ≥1.5 | 允许 |
| POSITION | 2.5–4.0 ATR | 4.0% | ≥1.5 | 默认禁止 |

波动率类 `CRYPTO_MAJOR ×1.0 / CRYPTO_ALT ×0.6 / TOKENIZED_EQUITY ×0.7 / CN_STOCK ×1.0`，与周期档取更严。最终风险预算 `r_final = min(r_period, r_tier) × volMultiplier`。

## 6. 风控矩阵与联动

限额矩阵（默认值，可按账户覆盖）：

| 限额 | 低 | 中 | 高 | 超限 |
| --- | --- | --- | --- | --- |
| 单笔风险 % | 2 | 3 | 5 | 拒绝 |
| 单笔名义/权益 | 0.5x | 1.0x | 2.0x | 拒绝 |
| 单标的敞口/权益 | 0.5x | 1.0x | 2.0x | 警告→拒绝 |
| 总敞口/权益 | 1.0x | 2.0x | 4.0x | 拒绝 |
| 日亏损 | 2% | 4% | 8% | 熔断 |
| 最大回撤 | 10% | 20% | 30% | 熔断 + 只平仓 |
| 单日下单次数 | 5 | 20 | 50 | 拒绝 |
| 连亏次数 | 2 | 3 | 5 | 冷静期 4h |

联动：仓位计算 → 预检（模拟成交后的账户状态）→ 通过发 `orderToken` → 下单；预检失败给出逐条原因与建议值。熔断后只允许减仓，`AUTO` 自动降级为 `MANUAL`。

流动性/时段闸门（代币化股票 5×23，每周 5 天 × 每天 23 小时，剩 1 小时结算/维护窗口）：时段外与维护窗口内禁止开新仓（只许减仓）；成交额 < 20 日均值 30%、价差 > 3× 中位、盘口 1% 深度 < 3× 单笔名义 → 拒绝开仓；1 分钟涨跌 > 3σ → 冷却 **15 分钟**。开盘/收盘前后 **15 分钟**敞口上限降到 **25%**，收盘前 **5 分钟**强平高杠杆仓位。数据缺失时按最严（拒绝开仓，只允许 PAPER）。

**校验规则全集**（含未通过时的建议）：

| 规则码 | 判定 | 不通过 |
| --- | --- | --- |
| `RISK_TIER_MATCH` | 单笔风险与敞口均 ≤ 等级上限 | 给建议仓位 |
| `RR_MIN` | R:R ≥ 等级下限 | 提示移止盈/止损 |
| `LIQ_BUFFER` | 止损幅度 < 强平距离 × 0.6 | **硬拦截** |
| `MIN_NOTIONAL` / `MIN_QTY` | 满足交易所最小单位 | 提高仓位或换标的 |
| `CASH_SUFFICIENT` | 保证金 ≤ 可用余额 | 提示减仓 |
| `CONCENTRATION` | 单标的/单策略敞口 ≤ 上限 | 提示分散 |
| `CORRELATION` | 与现有持仓相关性过高（BTC/ETH 视为高相关；代币化股票按"正股板块 + 加密大盘"双维度） | 警告 |
| `STOP_DISTANCE_DEVIATION` | 止损距离偏离周期档基准（如短线档放 8%） | 警告并要求确认 |
| `ENTRY_OUTSIDE_ZONE` | 入场价偏离区域 > 30% 区域高度 | 警告（追价提示） |
| `MARGIN_CAP` | 收敛后占用率 ≤ `u_cap` | 已收敛，回填 `converged` |

## 7. 入场权限闸门

优先级：**大级别结构 > 大级别趋势 > 中级别结构 > 小级别触发**。核心规则：

| # | 条件 | 做多 | 做空 | 状态 |
| --- | --- | --- | --- | --- |
| R1 | 处于 HTF 空结构点 | ❌ | ✅需 LTF 确认 | `VETO_LONG` |
| R2 | 处于 HTF 多结构点 | ✅需确认 | ❌ | `VETO_SHORT` |
| R3 | 趋势 BULL + 结构 BULLISH | ✅ | ❌ | `LONG_ONLY` |
| R4 | 趋势 BEAR + 结构 BEARISH | ❌ | ✅ | `SHORT_ONLY` |
| R5/R6 | 趋势与结构冲突 | ⚠️ 仅观察 | ⚠️ 仅观察 | `OBSERVE` |
| R7 | 趋势 RANGE | ⚠️ 半仓 | ⚠️ 半仓 | `BOTH_REDUCED` |
| R8 | 夹在两侧结构之间 | ⚠️ 仅区间下沿 | ⚠️ 仅区间上沿 | `RANGE_BOUND` |

"大级别空结构点"定义（任一满足）：进入 HTF 供给区/看跌 OB；触及 HTF 前高/流动性池并被拒绝；HTF 出现看跌 CHoCH；HTF 结构 LH+LL 且跌破前低。

状态变化必须发事件（`PERMISSION_CHANGED` / `DIRECTION_VETOED` / `REVERSAL_WATCH`），持反向仓时 `DIRECTION_VETOED` 升为 CRITICAL。

实现上新增融合策略 `MTF_PERMISSION`（否决语义）与 `permission_states` 表，不复用 `StrategyBook` 的加权/投票。

## 8. 提醒架构

```
signals / orders / risk / permission
        │  (pg_notify 或轮询)
        ▼
  AlertEventService ──去重(event_key)──► alert_events
        │                                     │
        │ 规则匹配(alert_rules)               │ 站内信(必发)
        ▼                                     ▼
  OutboundDispatcher ──令牌桶──► FeishuAdapter / WeComAdapter / ...
        │  失败退避 1s/3s/9s，最多 5 次
        ▼
  死信 + 站内信兜底
```

- 级别：`INFO`（可静默）/`WARN`（关注）/`CRITICAL`（立即行动，多渠道 + 升级）。
- 限流：飞书 100 条/分钟、5 条/秒（双桶）；超限排队，CRITICAL 走紧急通道。
- 去重：事件键 `strategy+instrument+barTime`、`orderId`、`accountId+ruleCode` 等。
- 聚合：同键在窗口内合并（默认 `aggregateSeconds=60`；可配到 10 分钟，如"10 分钟内 5 次信号合成 1 条摘要"），摘要保留原事件 id 列表便于下钻。
- 静默：`silenceSeconds` 内同键不重复推送；CRITICAL 不受静默限制。
- 图表快照：服务端渲染 PNG（120 根 K + 指标 + 入场/止损/止盈线 + 触发标注），上传飞书拿 `image_key` 后发卡片；渲染失败降级为"深链 + 文字摘要"。
- 飞书接入：自建应用（`im:message`、`im:resource`、`im:chat:readonly`），`tenant_access_token` 缓存 2h，单图 ≤500 KB。

## 9. 执行模式与原子下单

| 模式 | 行为 |
| --- | --- |
| `MANUAL` | 生成建议单 → 用户确认 → 预检 → 下单 |
| `AUTO` | 预检通过即下单，事后通知（需二次确认 + 风险声明 + 审计） |
| `AUTO_LIMITED` | 额度内自动（单笔名义、日笔数），超出降级人工 |

切换按 账户 × 策略 × 标的；熔断期间强制 `MANUAL`；连续 3 次被风控拒绝自动降级。

**原子下单**：深币支持下单随带 TP/SL，因此主路径为一次请求完成；但不支持 OCO（止盈止损是两笔独立条件单），必须：

1. 校验 `reduceOnly`/`closePosition` 语义，防止另一腿变成反向开仓；
2. 一腿成交后立即撤另一腿；
3. 提交后核对 `positionAmt` 与两腿是否存在；
4. `protectionStatus != ATTACHED` → 重试 3 次 → 仍失败则 `FULL_CLOSE`（默认）或 `ALERT_ONLY`；
5. 全程写 `risk_snapshot` 与审计。

接针单（`NO_STOP`）不依赖止损单，但必须开 watchdog（§5.4）。

## 10. 与现有系统的集成

**复用**：`signals`（提醒源）、`orders/positions/accounts`（账本）、`risk_rules`（限额子集，扩字段）、`strategies/strategy_subscriptions`（角色与时周期绑定）、`chart_artifacts`（区域来源之一的编译产物）、`pg_notify` 总线、`SecretCrypto`（渠道密钥加密）。

**新增表**（Flyway V30 起）：

| 表 | 关键字段 |
| --- | --- |
| `zones` | `public_id`、`user_id`、`instrument_id`、`interval`、`type`、`side`、`top`、`bottom`、`start_time`、`end_time`、`status`、`strength`、`source`、`indicator_public_id` |
| `position_plans` | `public_id`、`user_id`、`account_id`、`stop_mode`、`zone_id`、输入/结果 JSONB、`verdict`、`status`、`order_token`、`expires_at` |
| `position_tags` | `position_id`、`layer`、`strategy_role`、`period`、`zone_id`、`permission_state`、`risk_amount`、`risk_pct` |
| `position_allocations` | `account_id`、`core_pct`、`satellite_pct`、`reserve_pct`、`used_core`、`used_satellite`、`locked_at` |
| `permission_states` | `instrument_id`、`htf_interval`、`state`、`reason`、`zone_id`、`since`、`updated_at` |
| `regime_snapshots` | `instrument_id`、`interval`、`trend_regime`、`trend_strength`、`structure_bias`、`at_structure_point`、`ts` |
| `risk_limits` | `scope`（SYSTEM/USER/ACCOUNT）、`owner_id`、限额类型、低/中/高阈值、动作 |
| `risk_snapshots` | `order_id`/`position_id`、权益、保证金占用、敞口、等级、`zone_id`、`ts` |
| `alert_channels` | `user_id`、`kind`（FEISHU_APP/FEISHU_WEBHOOK/WECOM/EMAIL/SMS）、加密配置、启用 |
| `alert_rules` | 事件类型、级别、渠道、静默窗口、聚合窗口、启停 |
| `alert_events` | `event_key`、载荷、级别、状态、重试次数、送达明细、`read_at` |

**新增后端包**：`com.tradepulse.position`（计算/计划/分仓）、`com.tradepulse.risk`（等级/限额/预检/熔断）、`com.tradepulse.alert`（事件/渠道/渲染）、`com.tradepulse.execution.deepcoin`（下单适配器）、`com.tradepulse.permission`（闸门）。

**前端**：`apps/web/src/features/position`（计算器 + 分仓面板）、`features/alerts`（站内信中心 + 渠道配置）、`features/risk`（等级与限额）。

## 11. 里程碑与验收

| 里程碑 | 内容 | 验收 |
| --- | --- | --- |
| M1 | 仓位计算（PRICE/ZONE 两模式）+ 规则校验 + 前端表单 | 8 组用例与手算一致；`LIQ_BUFFER` 拦截；窄/宽区域收敛与拒绝 |
| M1.5 | 最大安全仓位、三层额度、锁仓、加仓 | 到顶拒绝并提示差额；卫星不抢底仓；合计不破 2.0x |
| M2 | 风险等级、限额矩阵、预检、熔断、流动性/时段闸门 | 超限拒单；时段外/低流动性拒绝开仓；熔断只许减仓 |
| M2.5 | 额度阶梯 L1/L2/L3 升降级 | 连亏自动降级；达标晋升 |
| M3 | 站内信 + 飞书自定义机器人（文字） | 三类事件 5 分钟内到达；限流不丢消息 |
| M3.5 | 服务端图表快照 + 飞书自建应用发图 | 图与页面同源；单图 ≤500 KB |
| M4 | 联动闭环 + MANUAL/AUTO 切换 | 端到端演练：开仓→越级→熔断→平仓→日报 |
| M5 | 区域自动落库（SMC → zones）、权限闸门 `MTF_PERMISSION` | 区域状态机可重放；否决规则生效 |
| M6 | 深币下单适配器 + 随单 TP/SL + 裸仓兜底 | 小额实盘：带止损下单→部分成交→撤余→止损触发→对账 |

## 12. 风险与开放问题

| 风险 | 影响 | 缓解 |
| --- | --- | --- |
| 深币不支持 `reduceOnly` | 两腿互斥失败可能导致反向开仓 | M6 前置核实；无该语义则改为严格数量平仓 + 成交核对 |
| 深币用标记价触发 | 止损点与币安图表价格有基差 | 文档与提醒中明示；必要时改用平台侧触发 |
| 无 testnet | 实盘验证有真实资金风险 | 小额（≤100 U）+ 只读模式先跑通 |
| 区域自动落库未实现 | M1 需手工输入 | 先手工/Agent，M5 补自动 |
| 飞书自建应用需管理员 | 发图能力延后 | M3 先自定义机器人，M3.5 升级 |
| 代币化股票时段数据 | 流动性闸门无法量化 | 无数据时按最严（拒绝开仓） |
| 授权 | SMC 原稿 CC BY-NC-SA 禁商用；超级趋势权属未核实 | 不预置、仅用户自持；商用前需授权 |

**开放问题**：① 权益基准取值；② 升降级是否全自动；③ 告警群结构（总群/分群）；④ 无止损接针的最坏亏损上限；⑤ 保护止损走深币条件单还是平台侧兜底（建议两者都做，交易所为主）。

## 13. 术语

| 术语 | 含义 |
| --- | --- |
| 纸面盘（PAPER） | 虚拟资金、真实行情、系统内撮合，不向交易所下真单 |
| 有效敞口 X | `名义 / 权益`，真正衡量风险敞口的量 |
| 单笔风险 r | 止损触发时损失占权益比例 |
| R 倍数 | 以止损距离为 1 单位，止盈距离的相对倍数 |
| 强平缓冲 | 现价到强平价距离，杠杆越高越窄 |
| 区域（Zone） | SMC 结构区间（OB/FVG/结构位/流动性池），其边界即结构失效点 |
| 熔断 | 触发后禁开新仓、只允许减仓，需人工恢复 |
| watchdog | 平台侧浮亏监控，达阈值强制市价平仓（软件止损兜底） |
| 裸仓 | 已成交但止损未确认挂上的仓位 |
