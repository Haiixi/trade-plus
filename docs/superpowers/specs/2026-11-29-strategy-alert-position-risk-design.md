# 策略提醒与仓位风控设计

**状态**：已实现至 M4（部分），2026-12-04 评审修订；2026-12-05 同步批次 A（三项限额、信号拦截告警）与批次 B（持仓中监控、每日报告、计划生命周期）
**日期**：2026-12-05（2026-12-04 评审修订；原稿 2026-11-29）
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
6. **实盘可原子**：深币下单随单带止盈止损；无法确认时走裸仓兜底，绝不裸奔过夜。（2026-12-04 更正：官方下单接口无随单 TP/SL 参数，目标改为「开仓后立即设置持仓止盈止损 + 裸仓兜底」，见 §9。）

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
| D14 | 交易通道 | **深币下实盘**，币安仅行情；深币支持随单 TP/SL 但不支持 OCO（2026-12-04 更正：官方下单接口无随单 TP/SL 参数，见 §9） |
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

等级（低/中/高）→ 限额矩阵 → 预检结果。限额来源优先级：账户级配置 > 用户级 > 系统默认。

**实现的等级口径（2026-12-04 修订）**：等级按「本单成交后」的账户状态计算——成交后敞口 =（已用名义 + 本单名义）/ 权益；成交后保证金占用 =（已用名义 / 账户分仓配置杠杆 + 本单保证金）/ 权益；本单风险占比（未提供 `stop` 时视为不构成约束）。生效等级 = 计算等级、请求 `riskLevel`、账户分仓配置 `riskTier`（上限）三者取最严，所有限额按生效等级取值。请求 `riskLevel` 可省略；给了就必须不比计算等级更宽，否则 400。

**覆盖只能更严（2026-12-04 修订）**：`PUT /risk/limits` 的 USER 覆盖以上级为系统默认、ACCOUNT 覆盖以上级为「系统默认 ← 用户覆盖」合并结果；三档值都不得大于上级同档，`low ≤ medium ≤ high` 且为正数，action 必须与上级相同，未知键拒绝；违反返回 422 `RISK_LIMIT_BREACH`。整体替换语义不变。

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

杠杆对止损幅度的隐含上限（2026-12-04 更正）：实现里维持保证金率固定取 **0.5%**（`SizingInput.DEFAULT_MAINTENANCE_MARGIN_RATE`，无分档配置，待按交易所分档表核实的假设），`LIQ_BUFFER` 上限 =（1/L − 0.5%）× 0.6，即 `L=2` → **29.7%**、`L=5` → **11.7%**、`L=10` → **5.7%**（超过即硬拦截）。原稿的「约 30% / 10% / 4.5%」后两个不准。

分层纪律：卫星层连续亏损 N 笔暂停 **4 小时**（不影响底仓）；若 **100 笔**后卫星层 EV < 0，直接砍掉卫星层——"以长线为主"要用账本数据验证。

#### 5.3.1 新策略额度阶梯

| 阶段 | 准入 | 单笔名义上限 | 日自动笔数 | 层敞口 | 日亏上限 |
| --- | --- | --- | --- | --- | --- |
| L0 纸面 | 新建 | 不限 | 不限 | — | — |
| L1 孵化 | 人工确认进入（不以 PAPER 笔数为门槛，2026-12-04 决策） | 100 U（1%） | 3 | ≤1% | 1% |
| L2 试运行 | L1 满 60 笔且 EV > 0 | 500 U（5%） | 10 | ≤5% | 2% |
| L3 生产 | L2 满 120 笔且 Sharpe ≥ 1、回撤 ≤ 10% | 2,000 U（20%） | 20 | 按等级 | 4% |

降级条件：连亏 3/4/5 笔、日亏超限、滑点 > **0.3%**（L1）→ 降一档；连续两次降级回 `MANUAL`。晋升需 95% 置信下 EV > 0；样本量按 `n ≈ (1.96 × σ_R / EV)²`（σ_R ≈ 1R）：EV=0.30R → ~43 笔、0.20R → ~96 笔、0.10R → ~384 笔。分数 Kelly 需 ≥200 笔样本，本设计不默认启用。

**实现状态（2026-12-05 批次 C）**：已实现，见 §6.6；准入口径按 2026-12-04 决策（需求 §6.3）——晋升样本只认实盘成交。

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

**实现状态（2026-12-04）**：`volMultiplier` 未实现——代码里没有波动率乘数的对应入参，风险预算实际为 `r_final = min(r_period, r_tier)`。R:R 下限按周期档已实现（SCALP 2.5 / INTRADAY 2.0 / SWING 1.5 / POSITION 1.5），上表 `AUTO` 列与实现一致：仅长线档（POSITION）禁止自动执行，**波段档允许**。

## 6. 风控矩阵与联动

限额矩阵（默认值，可按账户覆盖；「执行点」为 2026-12-04 实现状态）：

| 限额 | 低 | 中 | 高 | 超限 | 执行点 |
| --- | --- | --- | --- | --- | --- |
| 单笔风险 % | 2 | 3 | 5 | 拒绝 | 预检 |
| 单笔名义/权益 | 0.5x | 1.0x | 2.0x | 拒绝 | 预检 |
| 单标的敞口/权益 | 0.5x | 1.0x | 2.0x | 警告→拒绝 | 预检（2026-12-04 新增 `INSTRUMENT_EXPOSURE_LIMIT`） |
| 总敞口/权益 | 1.0x | 2.0x | 4.0x | 拒绝 | 预检（2026-12-04 新增 `TOTAL_EXPOSURE_LIMIT`） |
| 日亏损 | 2% | 4% | 8% | 熔断 | 预检/直接下单/内部评估 + 持仓中监控（2026-12-05 起，见 §6.5；严格超过上限才触发，自动熔断需人工 RESET） |
| 最大回撤 | 10% | 20% | 30% | 熔断 + 只平仓 | 预检/直接下单/内部评估 + 持仓中监控（2026-12-05 起，见 §6.5；自权益峰值回撤严格超过上限才触发） |
| 单日下单次数 | 5 | 20 | 50 | 拒绝 | 预检 |
| 连亏次数 | 2 | 3 | 5 | 冷静期 4h | 预检/直接下单/内部评估 + 持仓中监控（2026-12-05 起，见 §6.5；连亏 ≥ 上限自动触发冷静期，从最近一笔亏损起算，默认 240 分钟可配） |

联动（实现状态，2026-12-04）：仓位计算 → 预检（按「本单成交后」口径模拟账户状态，等级与限额按生效等级取值）→ 通过发 `orderToken`（绑定标的、方向、数量、入场价；5 分钟、原子消费、一次有效）→ 计划执行时重新读取风控状态并逐项核对令牌绑定项；计划保存的结论 `allowed` 不为 true 时审批 409、执行/自动执行 422。预检失败给出逐条原因与建议值。**熔断自动降级为 `MANUAL` 未实现**；熔断与冷静期在计划执行链路阻断（422），并由直接下单闸门与信号链路闸门（均 2026-12-04 修订）覆盖直接下单与信号链路（见 §6.1）。

#### 6.1 熔断/冷静期的三条执行链路覆盖（2026-12-04）

| 链路 | 覆盖 | 行为 |
| --- | --- | --- |
| 计划执行（审批/执行/自动执行） | 完整预检 | 已实现的 5 项限额检查 + 分仓硬顶 + 时段闸门 + 熔断/冷静期阻断（422 `RISK_LIMIT_BREACH`） |
| 直接下单（`POST /api/v1/paper/orders` 及所有经 `PaperService.createOrder` 的路径，2026-12-04 修订） | 熔断/冷静期 + 完整限额矩阵（开仓单） | 幂等命中先于一切风控；熔断/冷静期闸门保持原样（消息不变）；开仓单执行与预检同一检查序列（source = DIRECT），不通过 422 `RISK_LIMIT_BREACH`（message 为各失败项 `code detail`，用「; 」连接）；减仓单不评估直接放行；缺省口径：无止损价跳过单笔风险、杠杆取账户分仓配置、周期档缺省按卫星层；被拒时快照以独立事务落库；同一 `clientOrderId` 幂等重放返回已有订单 |
| 信号链路（Python `signal_flow`，普通信号与 book 信号，2026-12-04 修订） | 熔断/冷静期 + 完整限额矩阵（经内部评估接口） | 数据库熔断/冷静期闸门之后调用 `POST /internal/v1/risk/evaluate`（`X-Internal-Token`）；不通过或评估不可用（未配置、连接失败、超时、401/404/5xx、响应不合法）→ 不生成订单，信号记录不变，不向外抛异常（失败即不下单）；PAPER 与 LIVE 都适用；被拦结论按 client_order_id 缓存 60 秒节流日志；`risk_states` 表缺失视为未熔断并告警一次 |

**唯一检查实现（2026-12-04 起）**：预检、直接下单、内部评估接口三处共用同一检查序列（`position/service/OrderRiskEvaluator`）；开仓/减仓判定只有 `position/domain/OrderDirection` 一份（BUY 开仓；SELL 数量 ≤ 持有量视为减仓，否则开仓）。日亏损、最大回撤、连亏三项自 2026-12-05 起在该检查序列生效（`ORDERS_PER_DAY` 之后执行，见 §6.5）。

#### 6.2 持仓中监控（2026-12-05 批次 B）

`position/service/PositionRiskMonitor`（`@Scheduled`，`tradepulse.position.monitor-millis` 默认 30000，环境变量 `TRADEPULSE_POSITION_MONITOR_MILLIS`）：定时遍历有持仓的账户，单个账户出错只记日志、不影响其它账户。单账户检查顺序：等级 → 权益水位（复用 `AccountRiskTracker.observe`）→ 三项限额（复用 `RiskBreachDetector`）→ 等级变化 → 逐持仓的止损止盈与距强平缓冲。

| 检查 | 事件 | 级别 | eventKey | 说明 |
| --- | --- | --- | --- | --- |
| 风险等级变化 | `RISK_LEVEL_CHANGED` | 升到 HIGH 为 CRITICAL，其余 WARN | `risk-level:{accountId}:{from}:{to}:{yyyyMMdd}`（UTC） | 当前等级按成交后口径（已用名义、本单名义 0）与账户等级上限取严；与上次观察值（`risk_states.last_risk_tier`）不同才算变化，首次观察不算 |
| 日亏损 / 回撤超限 | `DRAWDOWN_ALERT` | CRITICAL | `drawdown:{accountId}:{检查码}:{yyyyMMddHH}`（UTC 小时桶） | 三项限额走与评估链路同一个 `RiskBreachDetector`；**只在熔断新触发（fresh）时发一次**，熔断已存在时不重复发；连亏走 `RiskStateService` 既有的 WARN 冷静期事件 |
| 止损 / 止盈触发 | `SL_TP_TRIGGERED` | WARN | `sl-tp:<accountId>:<instrumentId>:<planPublicId>:<positionId>:<kind>`（`STOP_LOSS` / `TAKE_PROFIT`） | 取该账户该标的最近一次 EXECUTED 计划 `input` 里的 `stop` / `target` / `side` 与标记价比较（多头：现价 ≤ 止损 / ≥ 止盈，空头对称）；正文明确「本系统不会自动平仓，请及时处理」；payload 带 `instrumentId`、`interval`（计划周期 SCALP→5m、INTRADAY→1h、SWING→4h、POSITION→1d，取不到按 1h）、`planPublicId`、`kind`。**只告警，不自动平仓** |
| 距强平缓冲 | `RISK_LIMIT_BREACH` | CRITICAL | `liq-buffer:{accountId}:{instrumentId}` | 仅 LIVE 账户且分仓配置杠杆 > 1：不利变动 ≥ 80% ×（1/杠杆 − 维持保证金率 0.5%）时告警，提示减仓或追加保证金 |

事件级去重：进程内缓存按持仓行隔离——止损止盈键绑定最近一次 EXECUTED 计划 publicId 与持仓行 positionId（同计划多持仓不合并，换计划重新计数），强平键 scope 固定；条件持续期间同一持仓同一类型只报一次，条件消失 / 换计划 / 持仓清空后清除（持仓平掉、重挂仓可再次告警）。

标记价来自 K 线最新收盘（`AccountValuationService.markPrice`，先取 1d、取不到再取 1h），两根 K 线之间的变动看不到。

#### 6.3 每日报告（2026-12-05 批次 B）

`position/service/DailyReportJob`（`@Scheduled` cron `tradepulse.position.daily-report-cron` 默认 `0 10 0 * * *`，时区显式 UTC，环境变量 `TRADEPULSE_POSITION_DAILY_REPORT_CRON`）：对昨日（UTC）创建过订单的账户各发一条 `DAILY_REPORT`（INFO，eventKey `daily-report:{accountId}:{yyyy-MM-dd}`）。内容：昨日平仓笔数 / 胜 / 负 / 已实现盈亏（`ClosedTradeCalculator` FIFO 口径，按平仓时间 `closedAt` 落在昨日过滤）、昨日订单数、当前权益、当前持仓数。昨日没有任何订单的账户不发；单账户失败不影响其它账户。

#### 6.4 计划生命周期（2026-12-05 批次 B，迁移 V39；2026-12-15 第 7 轮修订开仓守卫与撤单终态）

- **字段**：`position_plans` 新增 `approved_by`、`approved_at`、`execution_note`；计划响应（`PlanViews.Plan`）新增 `expiresAt`、`approvedBy`、`approvedAt`、`executionNote`。
- **审批与 TTL**：`approve` 与 `auto-execute` 把 DRAFT 升为 APPROVED 时记录审批人与审批时间，并写 `expires_at = 审批时间 + tradepulse.position.plan-ttl-hours`（默认 24，环境变量 `TRADEPULSE_POSITION_PLAN_TTL_HOURS`）。存量计划 `expires_at` 为空视为不过期。
- **过期**：`execute` 遇到已过期的 APPROVED 计划——先用独立事务把状态置为 EXPIRED（外层事务因 409 回滚也不丢），再返回 409 `CONFLICT`「计划已过期（审批后 24 小时内有效），请重新计算并审批」。过期扫描 `PositionPlanReconciler.expirePlans`（`tradepulse.position.plan-expire-scan-millis` 默认 300000，每批 200）把已过期的 APPROVED 置为 EXPIRED。
- **订单被拒回退**：`PositionPlanReconciler.reconcileOrders`（`tradepulse.position.plan-order-reconcile-millis` 默认 30000）扫描最近 7 天的 EXECUTED 计划（按 id 键集分页翻全量、订单按 publicId 批量查询），订单状态 REJECTED → 写 `execution_note`「订单被拒：<原因>；已回退为待执行，需重新预检」，状态回退为 APPROVED（已过期则直接 EXPIRED）。计划离开 EXECUTED 后不再命中，幂等。
- **订单被撤销终止（2026-12-15）**：订单状态 CANCELLED 不再回退 APPROVED，而是置为终态 REJECTED（已过期则 EXPIRED）并写 `execution_note`「订单已撤销：<取消原因或 订单已取消>；计划不再执行，不会补单」；同时清理最近 7 天仍指向 CANCELLED 订单的存量 APPROVED 计划（同终态与文案），两趟均键集分页、幂等。执行路径遇到 `clientOrderId` 幂等返回的既有订单为 CANCELLED / REJECTED 时，写 `execution_note`「原订单已<撤销|被拒>，未重复下单；计划不再执行」并把计划置为终态 REJECTED，返回 409 `CONFLICT`「原订单已<撤销|被拒>，未重复下单：请等待新的信号计划或重新计算」。
- **开仓入场守卫（2026-12-15，F-07）**：`execute` / `auto-execute` 在建立开仓单前（反向只平仓分支返回之后、权限复核之后）核验计划关联的交易：交易不存在 → 409「关联交易不存在，未执行计划」；交易已关闭 → 409「交易已关闭，未执行计划：关闭前的信号计划不再开仓」；交易已暂停 → 409「交易已暂停（原因 <reason>），未执行计划：请先恢复交易，恢复前的信号计划不再开仓」（`ACCOUNT_FROZEN` 时为「交易已暂停（原因 ACCOUNT_FROZEN），未执行计划：请先解冻账户并恢复交易，恢复前的信号计划不再开仓」）；信号 bar 收盘时间早于交易本次生效时间（最近一次 ENABLED / RESUMED 日志，缺省回退交易创建时间）→ 409「信号早于交易本次生效时间（<effectiveAt>），未执行计划：请等待新的信号计划」。被拦截时先以独立事务把原因写入 `execution_note`（状态不变），再抛出 409 `CONFLICT`；无 `trade_task_id` 的手动计划与只平仓分支不受影响，`approve` 不校验交易状态（计划保持 APPROVED 并带说明）。事务顺序：执行事务在守卫处对交易行加悲观行锁（`TradeTaskLock`，`SELECT ... FOR UPDATE` 并刷新实体）并保持到执行事务结束（下单与计划更新之后）；关闭、开启、编辑（patch）与删除（delete）与账户冻结同样先锁交易行再改状态或撤单（冻结锁该账户全部开启中的交易，按 id 升序；开启 / 编辑 / 删除也先锁是因为它们随后要写订阅 / 资金桶 / 执行模式行，不先锁会与持有交易行的事务互相争用而死锁）。锁顺序统一为「交易行优先」，因此关闭 / 冻结先提交则执行被 409 拒绝，执行先建单则等待中的关闭 / 冻结能看到并撤销该订单。账户级协调（2026-12-16，F-10）：冻结与开启 / 恢复（含按原因批量恢复）按账户串行，两路径在事务首部先取同一 PostgreSQL 事务级咨询锁（`AccountMembershipLock`，命名空间 + accountId）再按「交易行优先」加锁；开启 / 恢复先提交则冻结清单包含该交易并联动暂停，冻结先提交则开启等待后返回 422 `ACCOUNT_FROZEN`。冻结在取锁后刷新账户、锁行后按最新 `enabled` 状态确定暂停名单与审计暂停数（已关闭交易不再写入 `ACCOUNT_FROZEN`，已删除交易行跳过）。采用咨询锁而非 `accounts` 行锁，是因为撮合引擎同一事务先锁 / 更新 `orders` 再更新 `accounts`，冻结若先锁 `accounts` 再撤单会形成反向行锁顺序而死锁；咨询锁只与同键咨询锁互斥，不改变行锁顺序。入口全覆盖与候选失效（2026-12-16，第 10 轮）：进入开启状态共 5 个入口——单笔 `POST /api/v1/trade-tasks/{id}/enable`、批量开启 `POST /api/v1/trade-tasks/enable-batch`、定时开启 `TradeTaskScheduleJob.autoStart`、按原因批量恢复 `POST /api/v1/trade-tasks/resume-by-reason`、以及由 `GET /api/v1/trade-tasks` 触发的存量懒迁移导入；前四个均经 `TradeTaskService.doEnable`（`@Transactional enable` 或其逐笔 `TransactionTemplate`），导入经 `importSubscription` 独立事务。五者进入开启状态前都按账户取同一把事务级咨询锁（`AccountMembershipLock`）再取交易行锁（「交易行优先」），导入的咨询锁同样是本事务第一把锁，取锁后刷新账户。冻结期间首次导入的存量订阅生成 `enabled=true` 且 `suspendedReason=ACCOUNT_FROZEN` 的暂停交易，日志先记 `IMPORTED` 再追加 `SUSPENDED`（「账户已冻结，交易暂停（原因 ACCOUNT_FROZEN）」），订阅、执行模式、资金桶与金额保持不变；解冻后仍需用户显式恢复（`resume-by-reason`）才会运行。按原因批量恢复在逐笔事务的行锁内、实体刷新后按最新状态复核候选资格：只有交易仍 `enabled=true` 且 `suspendedReason` 等于请求的原因才继续，选取后已被关闭、已恢复或已删除的候选直接跳过，不计入 `resumed`、不进 `failed`、不写任何状态或日志；用户主动开启不做该复核。交易行锁（`TradeTaskLock.lock`）改为允许行不存在的原生加锁查询 `select id from trade_tasks where id = :id for no key update`（与 `PESSIMISTIC_WRITE` 在 PostgreSQL 上的 `for no key update` 同强度），查询为空时由锁类直接抛 `EntityNotFoundException`、不再对实体执行 `refresh(task, PESSIMISTIC_WRITE)`；原因是 Hibernate 7 对缺失行刷新抛 `UnresolvableObjectException` 并经 `ExceptionConverterImpl.convert(HibernateException, LockOptions)` 转成 `EntityNotFoundException` 时调用 `rollbackIfNecessary`，该异常不在非回滚白名单内，会把 Hibernate 事务标记为只回滚，导致冻结等调用方即使捕获并跳过该行，提交时仍抛 `UnexpectedRollbackException` 整体回滚。改为允许空结果的加锁查询后，冻结跳过已被删除的交易并正常提交，其余开启交易照常暂停撤单。

**冻结时纳入存量订阅（2026-12-16，第 11 轮）**：此前冻结只遍历该账户已有的开启交易，尚未进入交易列表、无 `trade_tasks` 行的存量运行订阅（订阅 `ACTIVE`、`execution_json.mode ∈ {PAPER, LIVE}`、`accountPublicId` 指向该账户）不进入暂停集合；解冻后轮询器仍可建出 `trade_task_id=null` 的新订单，或首次列表懒导入为 `RUNNING`。第 11 轮起，冻结事务在账户咨询锁内、锁完既有开启交易行并按最新 `enabled` 过滤之后、撤单循环之前，调用 `TradeTaskService.importRunningSubscriptionsOnFreeze(userId, account)`（`@Transactional(propagation = MANDATORY)`）把绑定到该账户的存量运行订阅按与懒导入完全相同的过滤和金额 / 占额 / 执行方式口径导入：每个订阅生成一条 `origin=IMPORTED`、`enabled=true`、`suspendedReason=ACCOUNT_FROZEN` 的交易，日志先记 `IMPORTED` 再追加 `SUSPENDED`（「账户已冻结，交易暂停（原因 ACCOUNT_FROZEN）」）；不取咨询锁、不刷新账户、不新建资金桶。导入与冻结其余写入同一事务，任一订阅导入抛异常都使整笔冻结回滚（账户保持 `ACTIVE`，不留下交易、日志或冻结审计）；并发为同一订阅创建交易撞唯一键 `uq_trade_tasks_subscription` 时转成 409 `CONFLICT`「交易正在被并发创建，请刷新后重试冻结」并整笔回滚。审计的暂停交易总数包含冻结时导入的存量订阅（`total = 既有开启交易暂停数 N + 导入数 M`）：`total > 0` 时输出「；暂停交易 {total} 个（解冻后不自动恢复）」，`M > 0` 时再追加「；其中冻结时导入存量订阅 {M} 个」；任何情况下不输出「暂停交易 0 个」，`M = 0` 时文案与第 10 轮完全一致。冻结后解冻不自动恢复，须用户显式触发 `resume-by-reason`；恢复前新鲜信号生成计划但不自动执行（计划写明未自动执行），旧信号不补单，恢复后新信号按正常链路成交且复投不重复。并发与入口：懒导入 `importSubscription` 保持锁优先——先只读解析候选，再取账户咨询锁、刷新账户、在锁内复核 `existsBySubscriptionId` 后按最新账户状态建单，不保留取锁前是否存在交易的快路径（冻结期间列表请求停在锁前、期间完成解冻，放行后仍因交易已由冻结事务导入而保持 `PAUSED`）；旧订阅入口 `PATCH /api/v1/strategy-subscriptions/{id}` 与 `PUT /api/v1/strategy-subscriptions/{id}/execution` 在写入后的状态为运行态（`status=ACTIVE` 且 `execution_json.mode ∈ {PAPER, LIVE}` 且带 `accountPublicId`）时先对目标账户取同一把账户咨询锁并刷新，账户 `FROZEN` 则拒绝写入并返回 422 `ACCOUNT_FROZEN`（见 API 文档）；`mode=OFF`、`status=PAUSED` 等非运行态写入与绑定到未冻结账户照旧允许。由此旧入口写入与冻结按账户咨询锁串行：旧写先提交则冻结随后把该订阅导入为暂停，冻结先提交则等待中的旧写刷新后得到 422。

**无交易归因的存量信号计划（2026-12-17，第 12 轮）**：冻结前由轮询器生成的信号计划 `trade_task_id` 为空、只带 `subscription_id`，此前 `TradePlanOpeningGuard` 直接按「无归因」放行，导致冻结事务导入的 `IMPORTED` 交易在解冻后、甚至显式恢复后仍会为该旧计划开仓。第 12 轮起，`TradePlanOpeningGuard.currentTradeTask(PositionPlan)` 统一解析计划当前对应的交易：计划自带 `trade_task_id` 时按 ID 查；否则若计划带 `subscription_id`，取该订阅当前的交易，且只认领与计划同 `userId`、同 `accountId` 的那一笔；其余（独立手动计划、融合组合 / 遗留策略路径、从未导入交易的存量订阅、查不到或跨账户）返回空。`openingBlockReason(plan)` 对认领到的交易执行与自带归因完全相同的检查：先 `TradeTaskLock.lock` 行锁并刷新，再依次判定已关闭「交易已关闭，未执行计划：关闭前的信号计划不再开仓」、已暂停「交易已暂停（原因 ACCOUNT_FROZEN），未执行计划：请先解冻账户并恢复交易，恢复前的信号计划不再开仓」/ 通用「交易已暂停（原因 X），未执行计划：请先恢复交易，恢复前的信号计划不再开仓」、信号收盘早于最近一次 `ENABLED` / `RESUMED` 日志时「信号早于交易本次生效时间（…），未执行计划：请等待新的信号计划」。按订阅认领的路径在没有 `ENABLED` / `RESUMED` 日志时不按交易创建时间拦截（懒导入后从未重新开启的运行中交易保留原行为）。`SignalPlanPoller.dispatch` 预检同样使用认领结果：计划自带交易 ID 或能按订阅认领到当前交易时，若交易不存在 / 未开启 / 已暂停，写计划 `execution_note`「交易未开启或已暂停，未自动执行」并记 `MANUAL` 影子（`detail` 同文案，影子的 `trade_task_id` 为认领到的交易），不调用 `autoExecute`；交易运行中（含已恢复）时照常进入 `autoExecute`，由守卫按信号时效拦截，自动执行被守卫 409 拒绝后写 `execution_note`「自动执行被拒：<文案>」、记 `AUTO_REJECTED` 影子并发布「自动执行被拒」告警。守卫在所有开仓事务内锁交易行后刷新，因此「恢复 / 关闭 / 再次冻结先提交、执行停在守卫前」仍按最新状态拦截。既有独立手动计划、从未冻结的存量订阅、其他账户与已正确归因计划的原有行为不变。

**交易运行诊断的运行态口径（2026-12-17，第 13 轮）**：`TradeTaskDiagnosisService` 仍是只读聚合（`@Transactional(readOnly = true)`），响应结构 `TradeTaskDiagnosisResponse` 与 `recentFlow` 不变，事实取自业务表与按策略评估事实表 `strategy_evaluations`（见第 15 轮补充）。`CANDLE`：取 `CandleRepository.findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc` 的最新一根；陈旧判定 `now - openTime >= 2 × 周期秒数`（固定周期 1m/5m/15m/30m/1h/4h/1d/1w，`1M`/`1y` 与未知周期不做新旧判断），陈旧 WARN 文案与 hint 见接口文档，at 为 openTime。`RUNNER`：仅在交易开启、有 K 线、最近一根已收盘（`ChartBarClock.closeTime(openTime, interval) <= now`）且周期时长可判断时，读取 `ExecutionTaskCursorRepository.findById("strategy_runner:" + instrumentId + ":" + barInterval)`（Python runner 在每次评估完成或冷启动按陈旧跳过一根 K 线后写入，`last_id` 为最近一根已有结论 K 线的开盘 epoch 秒，`updated_at` 为得出结论时刻）；`last_id` 落后最新开盘 epoch 秒 → WARN「尚未被策略处理」；进度已到位但 `updated_at > 该 K 线收盘时间 + tradepulse.execution.signal-plan-max-age-seconds`（默认 300）且该 K 线无信号 → WARN「处理时已过新鲜窗口…已按陈旧 K 线处理：不补单」；查不到进度行视为未知，不断言「无触发」。`SIGNAL` 用同一套状态按序给一条结论：未收盘且无信号保持原 WARN；未处理 →「尚未处理完成」；K 线陈旧 →「调整等待新 K 线收盘后评估」；最近一根已收盘 K 线有信号（`SignalRepository.findBySubscriptionId` 最近 100 条比对 `barTime`）→「已触发信号（side）」；进度到位且非按陈旧处理 → 策略 ACTIVE 且报错时「策略报错，未产生信号」，否则「已评估，未触发信号（无触发）」；其余保持原「最近一次信号已产生」/「还没有产生信号」。`STALE_SIGNAL`：最近一条信号无计划（`existsBySignalId`）也无影子（`findBySignalId`）且其 K 线收盘早于 `now - maxAgeSeconds`，WARN 区分「早于交易本次生效时间」（`TradeTaskLogRepository.findLatestEnabledAt`）与「已超出新鲜窗口（N 秒）」。`STRATEGY`：非 ACTIVE 的 BLOCK 文案追加 `last_error`（截断 160 字）；ACTIVE 且 `error_count > 0`、`last_error` 非空时保留 `STRATEGY` OK 并追加 `STRATEGY_ERROR` WARN（含连续次数与截断 200 字的 `last_error`，at 为策略 `updated_at`）。单元测试 `TradeTaskDiagnosisServiceTest` 与 MockMvc + Testcontainers 集成测试 `TradeDiagnosisRuntimeStateApiTest`（`r13a_*`）覆盖上述八种状态。 runner 侧：`IndicatorReferenceError` 让指标引用失效的 `last_error` 写清指标名、指标状态（不存在即已删除或已改名 / 状态为 ERROR）与当次 K 线收盘事件；冷启动跳过对正式 runner 进程（`strategy_runner.main` → `RunnerApp.run()`）默认开启，窗口 300 秒，可用环境变量 `RUNNER_COLD_START_MAX_AGE_SEC` 覆盖（0 为关闭、恢复全量回放），直接构造 `RunnerApp` 的测试与评审脚本不经过 `run()`，保持全量回放。（2026-12-18，第 14 轮补充）策略不存在或非 ACTIVE 时（`strategyMissing = strategy == null`，`strategyNotRunning = strategyMissing || !"ACTIVE".equals(strategy.getStatus())`，`strategyDownReason` 为「交易关联的策略不存在」或「策略未在运行（状态 <status>）」），`CANDLE` 陈旧分支文案改为「K 线数据陈旧：最近一根 K 线 <openTime>，之后已 <N> 分钟没有新 K 线」（hint 不变），`RUNNER` 的 `runnerPending` 分支文案改为「最新已收盘 K 线 <openTime> 未被处理：<strategyDownReason>，策略运行器不会评估它」（hint 与 at 不变，`runnerSkippedStale` 分支不变），`SIGNAL` 在「未收盘且无信号」原 WARN 之后、`runnerPending` 分支之前新增 WARN 分支：message 为「<strategyDownReason>，不会评估新的 K 线」并按序追加「；最新已收盘 K 线 <openTime> 未被评估」（`runnerPending`）或「；最新 K 线 <openTime> 在策略停止前已触发信号（<side>）」（已收盘且有信号）或「；最新 K 线 <openTime> 未产生信号」（已收盘且无信号），hint 为「重新创建交易并选择有效策略」（策略不存在）或「处理原因并重新启用策略后，才会评估新收盘的 K 线」，at 为 `openTime`；上述文案不得出现「已评估」「无触发」。策略 ACTIVE 时以上分支文案与顺序保持第 13 轮口径不变，`STRATEGY` 检查不变。runner 的进度行按标的记录：该标的没有 ACTIVE 策略、或策略在当根 K 线报错时，收盘事件处理完同样推进进度，所以进度到位不代表该策略评估过这根 K 线；`SIGNAL` 的「已评估」结论只在策略 ACTIVE 时依据进度给出。（2026-12-18，第 15 轮补充）新增按策略评估事实表 `strategy_evaluations`（字段 `strategy_id BIGINT NOT NULL REFERENCES strategies(id) ON DELETE CASCADE`、`instrument_id VARCHAR(64) NOT NULL`、`interval VARCHAR(16) NOT NULL`、`last_bar_open_time TIMESTAMPTZ NOT NULL`、`last_evaluated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`，主键 `(strategy_id, instrument_id, interval)`，策略删除时级联清理），仅由 `strategy_runner` 写入：runner 对 ACTIVE 策略每次真正处理一根 K 线后按 `(strategy, instrument, interval)` 以 `GREATEST` 单调写入 `last_bar_open_time` / `last_evaluated_at`：`on_bar` 成功（含 FLAT）记结果 `SUCCESS`，`on_bar` 报错记结果 `ERROR`（结果列见第 16 轮补充），非 ACTIVE 期间不写。诊断在 `runnerInPlace` 且非按陈旧处理时按第 16 轮行为表判定（事实含最近一次评估结果，见第 16 轮补充）；第 15 轮「事实到位即已评估」的旧口径已被第 16 轮补充取代，同时第 14 轮末尾「`SIGNAL` 的『已评估』结论只在策略 ACTIVE 时依据进度给出」的表述已被第 15 轮补充取代。诊断仍只读（`@Transactional(readOnly = true)`）、不写任何表，其他分支与文案不变。（2026-12-18，第 16 轮补充）按策略评估事实表经新增迁移 `V65__strategy_evaluation_result.sql` 增加 `last_result VARCHAR(16) NOT NULL DEFAULT 'UNKNOWN'`（`CHECK (last_result IN ('UNKNOWN', 'SUCCESS', 'ERROR'))`；升级前既有行按 `UNKNOWN` 结果未知处理，走过渡期文案，最长一个周期后由 runner 自然更新）。runner 仍仅在策略 ACTIVE 且真正执行 `on_bar` 后写入：成功（含 FLAT）写 `SUCCESS`，报错写 `ERROR`；`GREATEST` 保持 `last_bar_open_time` 单调，`last_result` 仅在 `EXCLUDED.last_bar_open_time >= strategy_evaluations.last_bar_open_time` 时覆盖（更新 K 线写新结果，同一根重放取最近一次结果，乱序旧 K 线不回写结果）；非 ACTIVE 不写；写入失败仍为 best-effort，不影响评估 / 信号 / 错误计数 / 资金主路径。诊断保持只读，`SIGNAL` 在 `runnerInPlace && !runnerSkippedStale` 分支按「策略运行中（`STRATEGY OK`）、最新已收盘 K 线 T、T 上无信号」的四行行为表判定：① 无事实，或事实落后于 T，或结果未知（`UNKNOWN`）→ INFO「最新 K 线 `<openTime>` 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单」（hint「等待下一根 K 线收盘后自动评估；无需重复恢复策略，旧 K 线不会补开订单」，at 为 `openTime`）；② 事实到 T 且结果 `SUCCESS` → INFO「行情正常：最新 K 线 `<openTime>` 已评估，未触发信号（无触发）」（at 为 `openTime`）；③ 事实到 T 且结果 `ERROR`，策略仍 ACTIVE、`error_count > 0`、`last_error` 非空（未做恢复动作）→ INFO「最新 K 线 `<openTime>` 已处理：策略报错，未产生信号」+ `STRATEGY_ERROR WARN`（at 为 `openTime`，保持第 14 轮口径）；④ 事实到 T 且结果 `ERROR`，报错状态已被恢复动作清除（`resume` 后 ACTIVE / `error_count=0` / `last_error` 为空；或 `addVersion` 转译成功清空 `last_error` 后 `error_count` 任意，含 ERROR→ACTIVE 清零）→ INFO「最新 K 线 `<openTime>` 在策略报错时处理，未产生信号；策略已恢复运行，等待下一根 K 线收盘后才会重新评估，这根 K 线不会补单」（hint「无需重复恢复策略；旧 K 线不会补开订单」，at 为 `openTime`；整体 `HEALTHY`、与 `STRATEGY OK` 自洽、不误报「策略未在运行」）。T 上已有信号时仍优先「最新 K 线 `<openTime>` 已触发信号（`<side>`）」；`STRATEGY_ERROR`、`RUNNER`、`CANDLE`、`STALE_SIGNAL`、`LAST_REJECTION`、`TODAY_ORDERS` 及非 ACTIVE（ERROR / PAUSED / DISABLED / 策略不存在）的 `SIGNAL WARN` 与 `STRATEGY BLOCK` 文案不变；诊断不改评估、信号生成、开仓校验或资金路径，不补开陈旧订单。

状态流转：`DRAFT → APPROVED →（TTL 内）EXECUTED →（订单被拒）回退 APPROVED`；`EXECUTED / APPROVED →（订单被撤销）REJECTED`；`APPROVED --超过 TTL--> EXPIRED`；`EXECUTED（已过期后回退）→ EXPIRED`；`APPROVED（交易关闭 / 暂停 / 信号早于生效时间被拒）保持 APPROVED 并写 execution_note`。

#### 6.5 三项账户级限额的执行点与告警口径（2026-12-05 批次 A）

- **执行点**：下单评估唯一入口 `OrderRiskEvaluator.evaluateCore`，在 `ORDERS_PER_DAY` 之后：先 `AccountRiskTracker.observe` 更新 `risk_states` 水位（权益峰值 / 当日基线 / `last_risk_tier`；UTC 新的一天把当日基线重置为当前权益），再 `RiskBreachDetector.detect` 产出三条 blocking 检查（`DAILY_LOSS_LIMIT` / `DRAWDOWN_LIMIT` / `CONSECUTIVE_LOSSES`）。评估链路（预检 / 直接下单 / 内部评估接口）与监控链路（§6.2）共用同一实现。
- **触发口径**：日亏损（自当日基线）与最大回撤（自权益峰值）**严格超过**上限（等于不触发）→ 自动熔断（只允许减仓，需人工 RESET）；连亏笔数 **≥** 上限（只统计 `streak_reset_at` 之后的平仓，FIFO 口径 `ClosedTradeCalculator`，0 盈亏打断）且「最近一笔亏损 + 冷静时长」晚于当前、现有冷静期没有覆盖到 → 强制冷静期至「最近一笔亏损时间 + 冷静时长」。亏损只用**已实现盈亏**（FIFO 平仓记录），不含浮动亏损；PAPER 手续费为 0、`fills` 表没有已实现盈亏字段。
- **告警**：日亏损 / 回撤统一发 `DRAWDOWN_ALERT`（CRITICAL），**只在熔断新触发时发一次**（`RiskStateService.TriggerOutcome.fresh()`），超限持续期间不重复发。水位写入与风控动作均为独立事务（REQUIRES_NEW）：下单因被拒回滚时，水位与触发的熔断 / 冷静期不丢。
- **RESET 对齐水位**：人工 RESET 除解除熔断外，同时把权益峰值、当日基线对齐当前权益、连亏起点置为当前时间——否则恢复后下一次评估会立刻复触。
- **信号订单被拦告警**：内部评估接口（source = SIGNAL）被拒时由 `SignalBlockAlertService` 发一条告警事件——失败项含 `LIQUIDITY_GATE` → `LIQUIDITY_GATE_TRIGGERED`（WARN），否则 `RISK_LIMIT_BREACH`（WARN）；eventKey `risk-block:{accountId}:{clientOrderId；为空时 instrumentId@UTC分钟}:{失败项指纹}`（失败项 `code:detail` 拼 SHA-256 前 16 位十六进制），同一 eventKey 60 分钟进程内节流。直接下单 / 计划单被拒不发事件（调用方当场拿到 422）。

**本轮新增配置项**（均可用对应环境变量覆盖；`position.*` / `ladder.*` 各键未写入 `application.yml`，默认值在代码注解中，环境变量经 Spring 宽松绑定生效；部署用环境变量示例见 `deploy/tradepulse.env.example`，各 systemd 单元读取 `/etc/tradepulse/tradepulse.env`）：

| 配置键 | 默认值 | 环境变量 | 用途 |
| --- | --- | --- | --- |
| `tradepulse.position.monitor-millis` | 30000 | `TRADEPULSE_POSITION_MONITOR_MILLIS` | 持仓中监控轮询间隔 |
| `tradepulse.position.daily-report-cron` | `0 10 0 * * *`（UTC） | `TRADEPULSE_POSITION_DAILY_REPORT_CRON` | 每日报告触发时间 |
| `tradepulse.position.plan-ttl-hours` | 24 | `TRADEPULSE_POSITION_PLAN_TTL_HOURS` | 计划审批有效期 |
| `tradepulse.position.plan-expire-scan-millis` | 300000 | `TRADEPULSE_POSITION_PLAN_EXPIRE_SCAN_MILLIS` | 计划过期扫描间隔 |
| `tradepulse.position.plan-order-reconcile-millis` | 30000 | `TRADEPULSE_POSITION_PLAN_ORDER_RECONCILE_MILLIS` | 订单被拒回退核对间隔 |
| `tradepulse.risk.cooldown-minutes` | 240 | `TRADEPULSE_RISK_COOLDOWN_MINUTES`（已写入 `application.yml`） | 连亏强制冷静时长 |
| `tradepulse.ladder.evaluate-millis` | 600000 | `TRADEPULSE_LADDER_EVALUATE_MILLIS` | 阶梯定时晋级 / 降级评估间隔 |
| `tradepulse.ladder.allow-book-live` | false | `TRADEPULSE_LADDER_ALLOW_BOOK_LIVE` | 组合（book）信号实盘下单放行开关 |
| `tradepulse.ladder.max-consecutive-blocks` | 3 | `TRADEPULSE_LADDER_MAX_CONSECUTIVE_BLOCKS` | 连续被阶梯限额拦截多少次自动降级 |
| `tradepulse.ladder.min-stage-days` | 28 | `TRADEPULSE_LADDER_MIN_STAGE_DAYS` | 晋级所需最短阶段自然日数 |
| `tradepulse.execution.auto-max-consecutive-rejections` | 3 | `TRADEPULSE_EXECUTION_AUTO_MAX_CONSECUTIVE_REJECTIONS`（已写入 `application.yml`） | 连续多少次自动单被风控拒绝后自动降级为 MANUAL（§6.7 第 6 条） |

**已知局限（2026-12-05 批次 A / 批次 B 后仍存在，汇总见 §14）**：止损止盈只告警不自动平仓，且只有「由计划执行建出的持仓」才有止损 / 止盈可监控（持仓表没有止损字段；信号建仓且没有 EXECUTED 计划的持仓不在监控范围）；日亏损 / 回撤基于已实现盈亏 + 当前标记价权益，标记价取 K 线收盘、监控周期 30 秒，存在检测延迟，没有权益历史表；没有手续费 / 滑点数据，盈亏口径不含费用；定时任务按单实例设计（没有分布式锁），不要多实例部署。

#### 6.6 策略额度阶梯（2026-12-05 批次 C，迁移 V40）

需求 §6.2 的五档阶梯落地：`L0 纸面 / L1 孵化 / L2 试运行 / L3 生产 / HALTED`。代码在 `strategy/ladder` 包（控制器 `strategy/api/StrategyLadderController`），`LadderLevel` 是五档限额与阈值的单一事实源，全部按**下单账户权益的百分比**（可等比缩放）：L1 = 单笔 1% / 日 3 笔 / 敞口 1% / 日亏 1%；L2 = 5% / 10 / 5% / 2%；L3 = 20% / 20 / 敞口按账户风险等级（不设策略级上限）/ 4%。

**存储（V40）**：`strategy_ladder_states`（`strategy_id` 主键 → `strategies(id)` ON DELETE CASCADE，一行一策略、惰性创建默认 L0；`level` CHECK L0/L1/L2/L3/HALTED、`entered_at`、`consecutive_demotions`、`consecutive_blocks`、`attempts`、`blocks`、`last_demoted_at`、`confirmed_by` → `users(id)`、`confirmed_at`、`note`、`updated_at`）与 `strategy_ladder_events`（from / to / reason / detail JSONB / created_at）；另建索引 `idx_orders_strategy_mode_created`。

**下单校验**（`StrategyLadderCheckService`，接入 `OrderRiskEvaluator.evaluateCore`，在 `LIQUIDITY_GATE` 之后，全部 blocking）：只在 `source = SIGNAL` 且 `mode = LIVE` 时评估（判定在评估入口；直接下单 / 计划单 / 预检 / PAPER 信号一律不进阶梯、不写状态；网页直接下单与计划单不带策略号，不受阶梯约束。`InternalRiskController` 把 `strategyId` / `mode` 透传，`OrderRiskEvaluationRequest` 由 8 分量扩为 10 分量、保留 8 分量兼容构造）。检查序列：`LADDER_LIVE_GATE`（组合信号无 `strategyId` 默认失败、`tradepulse.ladder.allow-book-live=true` 放行；策略不存在 / L0 / HALTED 失败，HALTED 附 `note` 原因；L1–L3 通过）→ `LADDER_NOTIONAL`（本单名义 / 权益 ≤ 阶段上限，等于通过）→ `LADDER_ORDERS_PER_DAY`（今日 UTC 该策略 LIVE 订单 `status <> REJECTED` 严格小于上限）→ `LADDER_EXPOSURE`（本账户内该策略 LIVE 成交订单按标的净数量（ΣBUY − ΣSELL）的绝对值 × 价格（标记价，取不到用最近成交价）汇总 / 权益 ≤ 上限；L3 直接通过）→ `LADDER_DAILY_LOSS`（该策略今日 UTC 按平仓时间的 LIVE 已实现盈亏，按账户分别 FIFO 后汇总，亏损 % ≤ 上限）。任一限额失败附建议（如「策略处于 L1 孵化期：单笔名义 ≤ 1% 权益、每日 ≤ 3 笔；可在策略页查看阶梯进度」）。计数只对 L1–L3：`attempts + 1`；被阶梯限额拦截（除闸门外任一 `LADDER_*` 失败）→ `blocks` 与 `consecutive_blocks + 1`，放行归零；计数写入为 REQUIRES_NEW，失败只记日志、不影响评估结果。超限订单**被拦截而非裁剪**（执行引擎没有改量重提机制）。执行引擎（Python）无改动：评估请求早已带 `strategyId` / `mode`。

**定时晋级 / 降级**（`StrategyLadderEvaluator`，`@Scheduled` 默认每 10 分钟）：对每个 L1–L3 策略单策略一个事务、单独 try / catch，一个出错不影响其它；**先判降级、未降级再判晋级**。样本为 `entered_at` 之后的 LIVE 平仓记录（按账户分组 FIFO，`StrategyLadderStatsService` 为唯一统计口径，每笔收益率 r = pnl / 平仓名义）。降级任一命中降一档：连亏 ≥ 3 / 4 / 5 笔；今日亏损 % > 阶段上限（实现统一作为 L1–L3 的降级条件，需求表中 L2 / L3 行未单列）；回撤 > 6%（L2）/ > 15%（L3），L1 按需求表不设回撤降级；`consecutive_blocks ≥ tradepulse.ladder.max-consecutive-blocks`（默认 3）。连续两次降级 → HALTED 并把该计数归零；降级后 `entered_at` 重置、三个计数归零、`note` 记原因。晋级全部满足：样本 ≥ 60（L1→L2）/ 120（L2→L3）；阶段 ≥ `tradepulse.ladder.min-stage-days`（默认 28）天；平均收益 > 0 且 t > 1.96；回撤 ≤ 6%（L1→L2）/ ≤ 10%（L2→L3）；L2→L3 另需年化夏普 ≥ 1.0（按日盈亏序列年化）；`attempts > 0` 时拒绝率 `blocks / attempts < 5%`。晋级后连续降级计数归零；人工确认进入 L1 **不清零**该计数（否则「L1 降级 → 人工确认 → 再降级」凑不满连续两次；进入 HALTED 时已归零）。

**事务与告警时机**：状态迁移（含事件行）在单策略事务内提交；告警在事务**提交之后**才由 `AlertEventService.publish` 发送，发布失败只记日志、不回滚迁移（事务内发布失败会把外层事务标记 rollback-only 导致迁移丢失）。`LADDER_DEMOTED`（WARN；目标为 HALTED 时 CRITICAL）与 `LADDER_PROMOTED`（INFO）发给策略属主，eventKey `ladder:{strategyId}:{toLevel}:{yyyyMMdd'T'HHmm}`（UTC 分钟，同一迁移只发一次），正文带原因与迁移后限额；平台内置策略（无属主）不发。

**接口**（`GET /api/v1/strategies/{publicId}/ladder`、`POST /api/v1/strategies/{publicId}/ladder/confirm`；属主限定，非属主 / 平台策略 / 不存在一律 404）：GET 在状态行缺失时按 L0 惰性创建；返回当前状态、该阶段限额与 `progress`（`StrategyLadderConditions` 与定时评估共用同一晋级判据与文案，`promotable` / `unmet` 口径一致）与最近 20 条迁移事件（契约示例见 API 文档 §5.4）。confirm 请求体 `{"acknowledgedRisk": true}`：未勾选 → 400 `VALIDATION_ERROR`「进入 L1 前必须勾选风险确认（acknowledgedRisk=true）」；当前不是 L0 / HALTED → 409 `CONFLICT`「策略已在阶梯中（当前 Lx）」；成功进入 L1（写一条迁移事件，原因「人工确认进入 L1」）并返回与 GET 相同结构。策略列表与详情响应新增 `ladderLevel`（无状态行 / 平台策略为 `"L0"`）。前端策略页列表行与详情头部显示阶梯徽标（L0 纸面 / L1 孵化 / L2 试运行 / L3 生产 / 已暂停），详情新增「策略阶梯」页签（当前等级与限额、距下一级进度、未满足项、最近迁移事件；L0 / HALTED 显示「确认风险，进入 L1」，弹窗内必须勾选风险说明才能确认）。

**近似口径与缺口**（汇总见 §14 第 16 条）：没有权益历史——回撤 % 与日亏损 % 的分母取「评估时主账户权益」（最近一笔实盘平仓所在账户的当前权益），主账户缺失时 `drawdownPct = null`，回撤 / 日亏类降级跳过、晋级记为未满足；多账户时累计盈亏曲线按平仓时间合并。`LADDER_DAILY_LOSS` 用该策略跨账户的今日盈亏总和除以本单账户权益。`attempts` / `blocks` 按评估调用次数计：执行引擎对同一被拦信号按重查间隔重复评估，计数与拒绝率被放大，「连续 3 次被拦降级」也可能由同一信号的重复评估触发。条件⑤（滑点 / 手续费占毛利 < 30%）与「滑点 > 0.3% 降级」未执行（无滑点与手续费数据来源）。定时任务单实例设计。

#### 6.7 执行模式联动（2026-12-05 批次 D，迁移 V41）

需求 §6.1 第 4 / 5 / 6 条落地（验收：后端全量 618 个测试通过，前端 tsc 0 错误、lint 0 错误 / 13 条既有警告）。涉及代码：`paper/domain/Order`（`autoExecuted`）、`paper/service/PaperService`（`createOrder` 新增带 `autoExecuted` 的重载，既有重载传 false）、`position/service/PositionPlanService`（`execute` 委托私有 `doExecute(..., autoExecuted=false)`，`autoExecute` 走 `doExecute(..., true)`）、`position/service/RiskStateService`（发布触发事件）、`position/service/KillSwitchTriggeredEvent` + `KillSwitchExecutionModeListener`（事件与提交后监听）、`position/service/ExecutionModeGuard`（强制降级 + 告警）、`position/service/AutoExecuteRejectionTracker`（连拒计数）。

**第 4 条 · `autoExecuted` 标记**：迁移 `V41__orders_auto_executed.sql` 给 `orders` 加 `auto_executed BOOLEAN NOT NULL DEFAULT FALSE`（列注释：TRUE = 由 auto-execute（AUTO / AUTO_LIMITED）自动下单）。只有计划 auto-execute 链路写 TRUE，人工确认执行与直接下单为 FALSE；`OrderResponse` 新增 `autoExecuted`（boolean），前端订单列表（`PaperPage.tsx`）对自动执行的订单显示「自动执行」标记。预检快照沿用既有流程（预检一条、执行时按 source = PLAN 再评估一条）；`AUTO_EXECUTE` 审计明细追加 `;autoExecuted=true`。Python 信号链路的 `execution_json.mode` 与执行模式表同名异义（需求 §1.1 / §6.1 已说明），不在本条范围。

**第 5 条 · 熔断强制降级为 MANUAL**：`RiskStateService.trigger` 在熔断「从无到有」（fresh）时发布 `KillSwitchTriggeredEvent(accountId, reason, triggeredAt)`——人工 TRIGGER（`RiskController`）与日亏损 / 回撤自动触发（`RiskBreachDetector`）都经过这里；冷静期走独立的 `cooldown` 方法，不触发；已熔断账户重复 TRIGGER 不再发布。`KillSwitchExecutionModeListener` 以 `@TransactionalEventListener(AFTER_COMMIT)` 在熔断状态事务提交后调用 `ExecutionModeGuard.forceManualForAccount`（REQUIRES_NEW）：把该账户下所有 `mode <> MANUAL` 的 `execution_modes` 行改为 MANUAL（更新 `updated_at`），每改一行写一条 `FORCE_MANUAL` 审计，detail 形如 `reason=<原因>;from=<原 mode>;strategy=<id 或 ->;instrument=<id 或 ->`；没有需要改的行不写审计，已是熔断状态时重复 TRIGGER 不再降级、不新增审计。人工 RESET **不恢复**原来的模式（安全方向，用户需自行重新开启）；降级失败只记 ERROR 日志，不影响熔断本身；「只允许减仓」由熔断闸门保证（§6.1）。

**第 6 条 · 连续被拒降级**：`AutoExecuteRejectionTracker` 为进程内计数（结构化键 = 账户 + 标的，计划无策略号），记录连续被拒次数与最近失败时间 / 原因；条目 24 小时过期，缓存有界（超过 1 万条先清过期、再丢最旧一半）；**进程重启后计数从零开始**，多实例部署各算各的。`PositionPlanService.autoExecute` 在模式检查通过（确为 AUTO / AUTO_LIMITED）之后，凡 `ErrorCode.RISK_LIMIT_BREACH` 的拒绝——AUTO_LIMITED 额度超限（单笔名义上限 / 当日笔数上限）、预检不通过、执行时被熔断 / 冷静期拦截——记一次；「计划结论不允许」的检查发生在模式检查之前，不计数；计划不存在、令牌无效、409 过期、`AUTO_NOT_ALLOWED` 等不计。连续次数 ≥ `tradepulse.execution.auto-max-consecutive-rejections`（默认 3，已写入 `application.yml`）时调用 `ExecutionModeGuard.forceManualForScope`（REQUIRES_NEW，外层事务随后回滚也不影响降级与审计），之后**照常向外抛出原 422**（接口对调用方的响应不变）。降级范围：优先「账户 + 标的」行（存在且非 MANUAL），否则账户默认行（存在且非 MANUAL）；都已是 MANUAL 或都不存在则不做任何事；每改一行写一条 `FORCE_MANUAL` 审计。一次成功的自动下单清零该（账户, 标的）的计数。告警 `RISK_LIMIT_BREACH`（WARN）发给账户属主：标题「自动执行已降级为 MANUAL：{instrumentId}」，正文含连续次数、阈值与最近一次原因；payload `{"accountId":…,"instrumentId":"…","consecutiveRejections":N,"lastReason":"…"}`；eventKey `auto-exec-manual:{accountId}:{instrumentId}:{yyyyMMdd'T'HHmm}`（UTC）。告警发布在自己的独立事务里（`TransactionTemplate` REQUIRES_NEW）——`AlertEventService.publish` 是 REQUIRED，直接在被拒的外层事务里发布失败会把事务标记 rollback-only、连累降级与审计并顶掉原 422；独立事务下告警失败只回滚告警本身，降级与审计保留。

**已知口径与缺口**（汇总见 §14 第 5 条）：强制降为 MANUAL 会**覆盖用户配置的 AUTO / AUTO_LIMITED**，RESET 后不恢复——这是需求原文的要求（第 3 条「切回 MANUAL 立即生效」的安全方向），但对用户是可感知的行为变化；连拒计数只在进程内存，重启清零、多实例各算各的；`FORCE_MANUAL` 审计只落库，没有查询接口，前端不展示；执行模式与策略额度阶梯（§6.6）仍无联动——阶梯只管实盘信号单，执行模式只管计划 auto-execute。

流动性/时段闸门（代币化股票 5×23，每周 5 天 × 每天 23 小时，剩 1 小时结算/维护窗口）：时段外与维护窗口内禁止开新仓（只许减仓）；成交额 < 20 日均值 30%、价差 > 3× 中位、盘口 1% 深度 < 3× 单笔名义 → 拒绝开仓；1 分钟涨跌 > 3σ → 冷却 **15 分钟**。开盘/收盘前后 **15 分钟**敞口上限降到 **25%**，收盘前 **5 分钟**强平高杠杆仓位。数据缺失时按最严（拒绝开仓，只允许 PAPER）。

**实现状态（2026-12-04）**：只实现了 UTC 时段窗口（`instrument_gates.trading_windows`，`LIQUIDITY_GATE` 预检阻断）。成交额/价差/深度三列（`min_turnover_ratio`/`max_spread_ratio`/`min_depth_multiple`）已建但无任何代码读取；无星期或日历字段，表达不了「每周 5 天」；3σ 冷却与开收盘降敞口未实现。

**校验规则全集**（含未通过时的建议；实现为 2026-12-04 状态）：

| 规则码 | 判定 | 不通过 |
| --- | --- | --- |
| `RISK_TIER_MATCH` | 单笔风险与敞口均 ≤ 等级上限 | 给建议仓位 |
| `RR_MIN` | R:R ≥ 等级下限 | 提示移止盈/止损 |
| `LIQ_BUFFER` | 止损幅度 < 强平距离 × 0.6 | **硬拦截** |
| `MIN_NOTIONAL` / `MIN_QTY` | 满足交易所最小单位 | 提高仓位或换标的 |
| `CASH_SUFFICIENT` | 保证金 ≤ 可用余额 | 提示减仓 |
| `CONCENTRATION` | 单标的/单策略敞口 ≤ 上限 | 提示分散 |
| `CORRELATION` | 与现有持仓相关性过高（BTC/ETH 视为高相关；代币化股票按"正股板块 + 加密大盘"双维度） | 警告 |
| `STOP_DISTANCE_DEVIATION` | 止损距离偏离周期档基准（如短线档放 8%） | 警告并要求确认（实现只产警告，二次确认机制未实现） |
| `ENTRY_OUTSIDE_ZONE` | 入场价偏离区域 > 30% 区域高度 | 警告（追价提示） |
| `MARGIN_CAP` | 收敛后占用率 ≤ `u_cap` | 已收敛，回填 `converged` |

> 实现备注（2026-12-04）：RR_MIN、MIN_QTY、MIN_NOTIONAL、CASH_SUFFICIENT、RISK_TIER_MATCH、LIQ_BUFFER 为阻断；其中 MIN_QTY / MIN_NOTIONAL 只有请求传了 `minQty`/`minNotional` 才检查，CONCENTRATION / CORRELATION 只有请求传了 `existingInstrumentNotional`/`correlatedNotional` 才评估——前端页面不传这些字段，故这几项在实际页面流程不生效。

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
        │  （实现：数据库轮询，30 秒一轮，非 pg_notify）
        ▼
  AlertEventService ──去重(event_key)──► alert_events
        │                                     │
        │ 规则匹配(alert_rules)               │ 站内信(必发)
        ▼                                     ▼
  OutboundDispatcher ──令牌桶──► FeishuAdapter / WeComAdapter / ...
        │  失败退避 1s/3s/9s（9s 封顶），最多 5 次（2026-12-05 起与需求对齐，AlertDispatcher.MAX_ATTEMPTS=5）
        ▼
  死信 + 站内信兜底
```

**实现状态（2026-12-05 更新）**：事件来源为数据库轮询（`SignalAlertPoller`/`OrderAlertPoller`，默认 30 秒），**达不到需求 §3.5 的 P95 ≤ 5 秒**；`OrderAlertPoller` 每个订单只观察一次，之后的状态变化不再触发订单告警。实际产生的事件类型：`SIGNAL_CREATED`、`ORDER_FILLED`、`ORDER_REJECTED`、`RISK_LIMIT_BREACH`（熔断触发与距强平缓冲）、`SL_TP_TRIGGERED`、`RISK_LEVEL_CHANGED`、`DRAWDOWN_ALERT`、`DAILY_REPORT`、`LIQUIDITY_GATE_TRIGGERED`（信号被拦时，§6.5）、`LADDER_PROMOTED` / `LADDER_DEMOTED`（策略阶梯晋级 / 降级，§6.6）；`ORDER_SUBMITTED`、`POSITION_CAP_REACHED`、`PERMISSION_CHANGED`、`DIRECTION_VETOED`、`REVERSAL_WATCH` 无产生点。渠道配置密钥自 2026-12-04 起用 `SecretCrypto`（AES-GCM）加密入库，仅在投递与渠道客户端使用时解密（需求 §3.5「全天候加密存储」落实）。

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

**实现状态（2026-12-05 批次 D 更新）**：「熔断期间强制 `MANUAL`」与「连续 3 次被拒自动降级」已实现（事件 → 提交后监听 → 独立事务降级 + 审计 + 告警，详见 §6.7）；熔断 / 冷静期在执行时阻断（422）保持不变。长线档（POSITION）的限制在**自动执行时生效**（422 `AUTO_NOT_ALLOWED_FOR_PERIOD`），而不是切换时拒绝。「策略」维度（`strategyPublicId`）未被使用：`AUTO` 不是信号驱动，只是页面上的自动执行按钮。

**原子下单（按深币官方文档改写，2026-12-04，依据官方「下单」页，未实测）**：官方下单接口 `POST /deepcoin/trade/order` 的请求参数（`instId`、`tdMode`、`clOrdId`、`side`、`posSide`、`ordType`、`sz`、`px` 等）**没有随开仓单附加止盈止损的参数**；止盈止损通过侧栏的独立接口设置（条件单下单/撤单/修改、设置/修改/取消持仓止盈止损等）。因此 M6 主路径不按「一次请求原子完成」设计，改为：

1. 开仓 → 立即调用「设置持仓止盈止损」→ 失败则裸仓兜底（重试 3 次 → `FULL_CLOSE`/`ALERT_ONLY`）；
2. `reduceOnly` 存在，但官方注明仅适用于币币杠杆以及买卖模式下的交割/永续、仅适用于单币种与跨币种保证金模式——平台账户是买卖模式还是开平仓模式**待确认**，这决定它是否可用；无 `closePosition` 参数；
3. 触发价类型有最新价 / 指数价 / 标记价三种（`tpTriggerPxType`/`slTriggerPxType`），不是固定标记价；默认值与能否在下单时指定待确认；
4. OCO：侧栏无对应接口，按「不支持」设计（两腿互斥由平台管理），待实测确认；
5. `clOrdId` 要求 1–20 位字母数字；平台当前用 `plan-<publicId>`（41 位、含连字符）作 `clientOrderId`，接深币时不能直接用，需另建不超过 20 位的映射。

接针单（`NO_STOP`）不依赖止损单，但必须开 watchdog（§5.4）。（未实现：当前 `NO_STOP` 直接返回 400，`WITH_STOP` 被当作普通 `PRICE` 处理，watchdog 无代码。）

## 10. 与现有系统的集成

**复用**：`signals`（提醒源）、`orders/positions/accounts`（账本）、`strategies/strategy_subscriptions`（角色与周期绑定）、`SecretCrypto`（自 2026-12-04 起用于告警渠道密钥加密）。**`risk_rules` 未扩展**——旧的四个字段限额在 LIVE 提交阶段继续生效，与本轮新增的限额矩阵是两套并存（Python 信号链路与 `execution_modes` 表也无关联）。

**新增表**（Flyway V30–V41，实际落地）：

| 迁移 | 表 | 说明 |
| --- | --- | --- |
| V30 | `position_allocations`、`position_tags`、`position_plans` | 分仓配置、持仓标签、仓位计划 |
| V31 | `risk_limits`、`risk_limit_items`、`risk_states`、`risk_snapshots` | 限额矩阵（SYSTEM/USER/ACCOUNT）、熔断/冷静期状态、风控快照 |
| V32 | `alert_channels`、`alert_rules`、`alert_events`、`alert_cursors` | 提醒渠道（V36 补飞书自建应用列）、规则、事件、轮询游标 |
| V33 | `position_plans.order_public_id` | 计划 → 订单关联 |
| V34 | `instrument_gates` | 标的时段与流动性闸门配置（仅时段窗口有代码读取） |
| V35 | `execution_modes`、`execution_audits` | 执行模式与审计 |
| V38 | `risk_states` 跟踪列 | 权益峰值 `peak_equity`/`peak_at`、当日基线 `day_start_equity`/`equity_day`、连亏起点 `streak_reset_at`、`last_risk_tier`（2026-12-05 批次 A，§6.5） |
| V39 | `position_plans` 生命周期列 | `approved_by`、`approved_at`、`execution_note`（2026-12-05 批次 B，§6.4） |
| V40 | `strategy_ladder_states`、`strategy_ladder_events` | 策略额度阶梯当前状态（一行一策略）与迁移历史；另建 `idx_orders_strategy_mode_created` 索引（2026-12-05 批次 C，§6.6） |
| V41 | `orders.auto_executed` | 订单自动执行标记：`BOOLEAN NOT NULL DEFAULT FALSE`，仅计划 auto-execute 链路为 TRUE（2026-12-05 批次 D，§6.7） |
| 未建 | `zones`、`permission_states`、`regime_snapshots` | **未实现**（M5 范围） |

**后端包（实际）**：`com.tradepulse.position`（计算/计划/分仓/等级/限额/预检/熔断/闸门/执行模式，含 `RiskLevelEvaluator`、`RiskPrecheckService`、`ExecutionModeService` 等）、`com.tradepulse.alert`（事件/渠道/渲染/轮询）。原设计的 `com.tradepulse.risk`、`com.tradepulse.execution.deepcoin`、`com.tradepulse.permission` 包未创建。

**前端（实际）**：`apps/web/src/features/position`（计算器 + 计划 + 分仓 + 限额 + 执行模式面板）、`features/alerts`（站内信 + 渠道配置）。`features/risk` 未创建。

## 11. 里程碑与验收

| 里程碑 | 内容 | 验收 | 状态（2026-12-05，与实施计划 §14/§16 一致） |
| --- | --- | --- | --- |
| M1 | 仓位计算（PRICE/ZONE 两模式）+ 规则校验 + 前端表单 | 8 组用例与手算一致；`LIQ_BUFFER` 拦截；窄/宽区域收敛与拒绝 | 完成（手算对照表未入库；4 项校验依赖前端未传的可选入参） |
| M1.5 | 最大安全仓位、三层额度、锁仓、加仓 | 到顶拒绝并提示差额；卫星不抢底仓；合计不破 2.0x | 部分完成（分层额度自 2026-12-04 起才在预检生效；账本只冒烟空仓，同一标的两层不可区分） |
| M2 | 风险等级、限额矩阵、预检、熔断、流动性/时段闸门 | 超限拒单；时段外/低流动性拒绝开仓；熔断只许减仓 | 大部分完成（限额 8 行全部有执行点：2026-12-05 起日亏损/回撤/连亏自动触发熔断与冷静期，评估与监控共用 `RiskBreachDetector`；闸门只有时段） |
| M2.5 | 额度阶梯 L1/L2/L3 升降级 | 连亏自动降级；达标晋升 | 完成（2026-12-05 批次 C，§6.6；滑点 / 手续费类条件未执行，近似口径见 §14） |
| M3 | 站内信 + 飞书自定义机器人（文字） | 三类事件 5 分钟内到达；限流不丢消息 | 代码完成，未按退出条件验收（30 秒轮询达不到 P95 ≤ 5 秒；重试 2026-12-05 起为 5 次；真实飞书只验证失败路径） |
| M3.5 | 服务端图表快照 + 飞书自建应用发图 | 图与页面同源；单图 ≤500 KB | 代码完成（真实飞书应用发图未验证） |
| M4 | 联动闭环 + MANUAL/AUTO 切换 | 端到端演练：开仓→越级→熔断→平仓→日报 | 大部分完成（2026-12-05 批次 B 补齐持仓中监控、止损止盈告警、日报与计划生命周期；批次 D 补齐熔断强制降级、连拒降级与 `autoExecuted` 标记，§6.7；端到端脚本不存在） |
| M5 | 区域自动落库（SMC → zones）、权限闸门 `MTF_PERMISSION` | 区域状态机可重放；否决规则生效 | 未开始 |
| M6 | 深币下单适配器 + 随单 TP/SL + 裸仓兜底 | 小额实盘：带止损下单→部分成交→撤余→止损触发→对账 | 未开始（外部前置结论已按官方文档更新，见 §9/§12） |

## 12. 风险与开放问题

| 风险 | 影响 | 缓解 |
| --- | --- | --- |
| 深币 `reduceOnly` 仅适用于买卖模式 | 平仓单可能变成反向开仓 | 官方文档（2026-12-04，未实测）已确认参数存在但适用面有限；平台账户模式待确认；无该语义则改为严格数量平仓 + 成交核对 |
| 深币触发价类型（最新/指数/标记）默认值未知 | 止损点与币安图表价格有基差 | M6 前置实测确认；文档与提醒中明示；必要时改用平台侧触发 |
| 深币 `clOrdId` 限 1–20 位字母数字 | 现有 `plan-<publicId>`（41 位、含连字符）不可直接用 | 接深币时另建 ≤20 位映射 |
| 无 testnet（是否存在未知） | 实盘验证有真实资金风险 | 小额（≤100 U）+ 只读模式先跑通 |
| 区域自动落库未实现 | M1 需手工输入 | 先手工/Agent，M5 补自动 |
| 飞书自建应用需管理员 | 发图能力延后 | M3 先自定义机器人，M3.5 升级 |
| 代币化股票时段数据 | 流动性闸门无法量化 | 无数据时按最严（拒绝开仓） |
| 授权 | SMC 原稿 CC BY-NC-SA 禁商用；超级趋势权属未核实 | 不预置、仅用户自持；商用前需授权 |

**开放问题**：① 权益基准取值；② 升降级是否全自动；③ 告警群结构（总群/分群）；④ 无止损接针的最坏亏损上限；⑤ 保护止损走深币条件单还是平台侧兜底（建议两者都做，交易所为主）。

## 13. 术语

| 术语 | 含义 |
| --- | --- |
| 纸面盘（PAPER） | 虚拟资金、真实行情、系统内撮合，不向交易所下真单。2026-12-04 更正其口径局限：撮合为**现货口径**——买入须全额现金、卖出须有持仓（不能做空）、手续费为 0；市价单按订单自带价格成交（不取行情）、限价单按最新 K 线收盘价触发并成交；撮合由独立的 execution-engine 进程异步认领 |
| 有效敞口 X | `名义 / 权益`，真正衡量风险敞口的量 |
| 单笔风险 r | 止损触发时损失占权益比例 |
| R 倍数 | 以止损距离为 1 单位，止盈距离的相对倍数 |
| 强平缓冲 | 现价到强平价距离，杠杆越高越窄 |
| 区域（Zone） | SMC 结构区间（OB/FVG/结构位/流动性池），其边界即结构失效点 |
| 熔断 | 触发后禁开新仓、只允许减仓，需人工恢复 |
| watchdog | 平台侧浮亏监控，达阈值强制市价平仓（软件止损兜底） |
| 裸仓 | 已成交但止损未确认挂上的仓位 |

## 14. 与实现的已知差距（2026-12-05 更新）

以下为本文档设计与当前实现的主要差距（全表见实施计划 §15.2）：

1. **风控覆盖链路**：完整预检（限额矩阵、分仓硬顶、时段闸门）2026-12-04 起在三条链路生效——计划预检、直接下单（开仓单）、信号链路（经内部评估接口，见 §6.1）；日亏损、最大回撤、连亏三项自 2026-12-05 起生效（§6.5），权益口径的局限见第 6 条。
2. **接针（§5.4）整体未实现**：`NO_STOP` 返回 400，`WITH_STOP` 按普通 `PRICE` 处理，watchdog、48 小时有效期、同区域 1 笔、额度预占均无代码。
3. **PAPER 引擎现货口径**（§13「纸面盘」条目）：不能验证带杠杆仓位表现、做空策略、滑点与手续费；市价单按订单自带价格成交。
4. **告警时延与重试**：30 秒数据库轮询达不到需求 P95 ≤ 5 秒；重试 2026-12-05 起为 5 次（1s/3s/9s 封顶，已对齐需求）；`ORDER_SUBMITTED`、`POSITION_CAP_REACHED`、`PERMISSION_CHANGED`、`DIRECTION_VETOED`、`REVERSAL_WATCH` 无产生点（§8）。
5. **执行模式**：熔断强制 `MANUAL`、连拒降级、`autoExecuted=true` 标记已于 2026-12-05 批次 D 实现（§6.7）；仍存缺口——强制降级覆盖用户配置且 RESET 后不恢复、连拒计数进程内存（重启清零、多实例各算各的）、`FORCE_MANUAL` 审计无查询接口与展示；`AUTO` 非信号驱动；`execution_modes` 的「策略」维度未使用；策略/订阅的 `execution_json.mode`（OFF/PAPER/LIVE）与 book 的 `execution_mode`（PAPER/LIVE）——两者与 `execution_modes` 表同名异义。
6. **持仓监控与盈亏口径的局限**：止损止盈只告警不自动平仓，且只有「由计划执行建出的持仓」才有止损 / 止盈可监控（持仓表没有止损字段；信号建仓且没有 EXECUTED 计划的持仓不在监控范围）；日亏损 / 回撤基于已实现盈亏 + 当前标记价权益，标记价取 K 线最新收盘（1d → 1h），监控周期 30 秒，存在检测延迟；没有权益历史表；没有手续费 / 滑点数据，盈亏口径不含费用（PAPER 手续费为 0、`fills` 表没有已实现盈亏字段，亏损只用 FIFO 已实现盈亏、不含浮动亏损）。
7. **分仓账本粒度**：`position_tags` 按 `position_id` 唯一、持仓按账户 × 标的聚合，同一标的上底仓与卫星合并为一个持仓一个标签；储备层从未被分配；对账器每轮只扫前 200 条持仓。
8. **等级口径与数字**：等级按成交后口径计算（§4.5）；单笔风险上限 2%/3%/5%、保证金占用 25%/50%/100%、敞口 0.5x/1.0x/2.0x；维持保证金率固定 0.5%；R:R 按周期档 SCALP 2.5 / INTRADAY 2.0 / SWING 1.5 / POSITION 1.5；`volMultiplier` 未实现；波段档允许 AUTO。
9. **波动率/流动性闸门**：§5.5 波动率类乘数与 §6 流动性/3σ/开收盘规则未实现；`instrument_gates` 三列流动性阈值无代码读取；无星期/日历字段。
10. **深币（§9）**：官方下单接口无随单 TP/SL 参数，M6 改为「开仓 → 独立接口设置持仓止盈止损 → 失败裸仓兜底」；`reduceOnly` 适用性取决于账户模式（待确认）；`clOrdId` 1–20 位与现有 `plan-<publicId>`（41 位）不兼容。
11. **API 契约**：`zones`、`permissions` 两组接口未实现；`Idempotency-Key` 未实现；风控快照响应的 `id` 与账本行的 `positionId` 暴露数据库 Long id；已实现但原契约未写的接口见 API 文档 §1.2/§2/§5/§7。
12. **四项可选校验**：MIN_QTY / MIN_NOTIONAL / CONCENTRATION / CORRELATION 依赖前端未传的可选入参，实际页面流程不生效。
13. **信号订单按缺省口径评估**：信号订单没有止损价与周期档——跳过单笔风险校验、归卫星层（SATELLITE），默认配置下卫星层额度约相当于权益 24% 的名义值。
14. **定时任务单实例设计**：`PositionRiskMonitor` / `DailyReportJob` / `PositionPlanReconciler` / `StrategyLadderEvaluator` 均无分布式锁，多实例部署会重复触发，按单实例部署。
15. **风控服务不可用时信号下单暂停**：执行引擎未配置 `TRADEPULSE_INTERNAL_TOKEN` 或内部评估接口不可用（连接失败/超时/401/404/5xx/响应不合法）时不生成订单——失败即不下单。
16. **策略额度阶梯（§6.6）的近似与缺口**：没有权益历史——回撤 % 与日亏损 % 的分母取「评估时主账户权益」（最近一笔实盘平仓所在账户的当前权益），主账户缺失时 `drawdownPct = null`、回撤 / 日亏类降级跳过、晋级记为未满足；`LADDER_DAILY_LOSS` 用该策略跨账户的今日盈亏总和除以本单账户权益；`attempts` / `blocks` 按评估调用次数计（执行引擎按重查间隔重复评估同一被拦信号，计数与拒绝率被放大、连拦降级可由同一信号重复触发）；超限订单被拦截而非裁剪；条件⑤（滑点 / 手续费占毛利 < 30%）与「滑点 > 0.3% 降级」未执行（无滑点与手续费数据来源）；阶梯的「L1」与执行模式 `AUTO_LIMITED` 同名异义、没有联动（§6.1 实现状态；执行模式第 4 / 5 / 6 条已于批次 D 实现，仍无联动，见 §6.7）。

## 15. 模拟盘持仓清理与测试账户（2026-12-07 新增，需求 §16.4 / §16.6；接口契约见 API 文档 §13）

- **持仓的来源与写入方不变**：`positions` 是存储表（账户 × 标的聚合，数量 / 建仓均价），唯一写入方
  是 Python 执行引擎——成交时 upsert、数量回零删行；现货口径（卖出须有持仓、不能做空）。§16.4 的
  「下单后实时持仓」因此不新增存储，只在读取侧补一个**增强视图**（`PaperPositionViewService`）：
  现价复用 `AccountValuationService.markPrice`（candles 最新收盘 1d → 1h，取不到回退建仓均价）、
  市值 / 浮动盈亏用 BigDecimal 精确计算、止损止盈与持仓中监控同源（同账户同标的最近一次 EXECUTED
  计划 input 的 stop / target）、来源以成交统计区分 `FILLS` / `LEGACY`。增强只作用于账户详情类
  接口；`GET /accounts` 列表不做增强（行情图账户下拉频繁调用，不为它多付 K 线与成交统计的查询）。
- **平仓 = 减仓卖单**，不引入新的撮合路径：`PaperPositionService.closePosition` 做前置校验
  （归属、持仓存在、数量不超持仓、A 股 100 股整数倍、现价回退、同标的单笔 NEW 平仓单防重）后
  走既有 `createOrder` 流程（PAPER + MARKET、`autoExecuted=false`），由执行引擎成交后持仓自动
  消失。熔断 / 冷静期与限额矩阵对减仓放行的既有语义使平仓不受账户熔断影响。不选「直接删持仓 +
  结算现金」的原因：会绕过撮合与成交记录，破坏 `positions` / `fills` / 统计口径的一致性。
- **强制删除仅限测试账户且不结算现金**：`DELETE positions/{instrumentId}` 与
  `DELETE accounts/{publicId}?force=true` 直接删行（后者跳过「仍有持仓」检查但不跳过 NEW 订单
  检查），现金不做任何调整——这些持仓多为历史 / 导入遗留数据，强行按「现价平仓」结算反而会
  篡改账户现金语义；审计 detail 记录删除前快照（数量 / 均价 / 现金）供回溯。
  系统没有管理员角色（`UserRole` 只有 USER），因此用**显式测试账户标记**（`accounts.test_account`）
  代替管理员权限：V45 按名称规则回填存量测试账户（测试前缀 / 含「测试」/ `agent-paper` / 未命名），
  用户也可自助标记 / 取消，标记本身写审计。
- **审计用独立表 `paper_audits`**：`execution_audits` 对账户 `ON DELETE CASCADE`，账户删除后
  无法回溯——与「清理动作恰在账户删除前后最需要审计」矛盾。新表以 `account_public_id` 快照引用
  账户、无外键，账户（乃至用户）删除后行保留；`account_name` 为操作时快照，账户改名 / 删除不失真。
  系统无管理员角色，查询只开放当前用户自己的审计（分页 + 按账户过滤 + size 上限 100）。
- **依赖方向**：`PaperService` → `PaperPositionViewService` / `PaperAuditService`；
  `PaperPositionService`（平仓 / 强删）→ `PaperService`（下单）+ 审计；paper → position 只读复用
  （`AccountValuationService` / `PositionPlanRepository`），不产生 Bean 循环
  （`PositionPlanService` → `PaperService` 的既有方向不受影响）。既有公共方法签名不变
  （`deleteAccount` 保留两参重载转发）。

## 16. 提醒事件的筛选与解释（2026-12-07 新增，需求 §16.7；接口契约见 API 文档 §14）

提醒中心面向普通用户开放（§16.0），列表页要做「分类查询 + 全中文 + 理由详情」。设计取舍：

- **标的 / 资产类别落列以便索引筛选**：`alert_events` 新增 `instrument_id`、`asset_class` 两列
  （迁移 `V46__alert_events_filters.sql`，幂等回填）。此前这两个维度只藏在 payload 文本里，
  无法用索引过滤、更无法做分面计数；落列后 `(user_id, instrument_id, created_at DESC)` 与
  `(user_id, event_type, created_at DESC)` 两个索引覆盖分类查询的主路径。事件写入仍只有
  `AlertEventService.publish` 一个公共入口，补全逻辑集中在这条路径上（payload 带
  `instrumentId` 直接取；只有 `orderId` 的订单类事件查 `orders.instrument_id`；
  `asset_class` 优先按标的查 `instruments`，查不到再经 payload 的 `accountId` 取
  `accounts.asset_class`；解析失败不影响事件写入）。历史行靠迁移回填，回填对非法
  payload 安全（正则取值，不做无保护的 `::jsonb` 强转，可重复执行）。
- **分面在服务端算**：级别 / 类型 / 市场 / 标的四个分面按标准分面语义（除该维度自身的
  筛选外其余条件都生效）在服务端用 Criteria API 分组计数，与列表 / total / unreadCount
  复用同一组 Predicate。前端自己聚合需要拉全量数据，不符合分页语义；服务端一次请求
  返回全部筛选所需的计数，页大小上限 200、单请求最多 9 次受索引支持的聚合查询。
  `instruments` 分面取计数前 50 并带 `instruments.name` 作中文标签（查不到用代码本身）。
- **`detail` 读取时组装、不改历史事件**：每条提醒的「触发条件 / 关键数值 / 来源 /
  建议动作 / 深链」不落库，读取列表时由 `AlertEventDetailService` 按 payload + 关联
  实体（订单 / 账户 / 信号 / 策略 / 标的）现算——历史事件无需迁移即可获得解释，事件
  行保持不可变事实源语义。页内对同一 id 的关联实体查询做缓存，200 条一页不产生
  N×M 次重复查询。已知 payload 键收录在一张「键 → 中文标签」字典里，未知键直接跳过
  （不把英文字段名输出给用户，§16.0）；`planPublicId` / `signalId` 这类对用户无意义的
  内部 ID 同样不输出（账户入口由 `accountId` 的深链提供）；数字去尾零、金额带币种、
  倍数用「倍」不用 `x`、已知英文拒绝原因映射为中文；`failedChecks` 句子里残留的原始
  记号（`LOW/MEDIUM/HIGH`、周期档、`R:R`、`1.5x`）按前端 `humanizeDetail` 的同一套
  规则人话化；类型未知或数据查不到时兜底（trigger = 事件标题、facts 用同一字典渲染
  payload、source = 事件类型中文名，叫法与前端事件类型标签一致、未知「系统提醒」，
  不输出事件码）。时刻类事实（信号时间）给 ISO-8601 `time` 字段、`value` 为 null，
  由前端按浏览器本地时区格式化——与列表「时间」列同一时区口径，避免同页两种时区。
- **标题全中文：新事件改写落库、历史行读取时改写**：标题是列表最显眼的一列，新事件的
  标题直接用中文方向 + 标的短码（`CN:SPOT:000019.SZ` → `000019.SZ`，内部编码的场所 /
  产品段对用户无意义）落库；历史标题是落库文本不能回改，读取时只认两种已知的历史格式
  （`BUY · <标的> <周期>` 与 `<已成交|订单被拒> <BUY|SELL> <标的>`）按同一规则改写，
  其余原样返回——「只认已知格式」是为了不误伤自由文本标题。
- **`total` 与分页同口径**：`total` 按「全部筛选条件（含 `unread`）+ 不含分页」计数，
  保证前端按它算总页数、点「下一页」不会点出空页；`unreadCount` 保持「除 `unread` 外
  其它筛选 + 未读」的筛选器口径，不受 `unread` 参数影响。
- **回填 SQL 对任何数据都安全**：订单 / 账户类回填的提取串先校验 `^[0-9]{1,18}$` 再经
  CASE 转 bigint（超长纯数字串、非数字串安全跳过）——这是 Flyway 启动迁移，无保护的
  `::bigint` 一旦在某行上报错就是部署失败。
- **深链语义化交给前端拼路由**：后端只返回 `links[]` 的语义元素（`kind` + 标的 / 周期 /
  账户 publicId / 策略 publicId + 中文 label），不拼具体前端路由——路由是前端关注点，
  写死在后端会让两端发布顺序耦合。
- **越权不变**：列表、计数与分面全部先按 `user_id` 过滤，另一用户的事件既进不了
  `items` 也不进任何分面计数。

## 17. 仓位计算的结构化调整建议与校验口径（2026-12-07 新增，需求 §16.0 / §16.3 / §16.5；接口契约见 API 文档 §15）

「按当前策略生成」的结果解释（§16.5）：不通过时除了指出卡点，还要给出可选调整（调杠杆 /
换点位 / 放弃）。设计取舍：

- **结构化建议与文字建议二选一**：`Verdict` 追加 `adjustments`（`{kind, check, value}`，
  kind = `LEVERAGE` / `STOP` / `TARGET`）；每条未通过的阻断检查要么给一条结构化建议、
  要么给一条文字建议——前端把两者并列展示，重复会给用户两条同义提示。每种 kind 至多一条
  （前端只取第一条），多条检查产出同 kind 时按「套回后剩余阻断条数最少、其次与当前值差最小」
  择优，`check` 字段保留产生它的检查码供追溯。
- **候选必须模拟验证，且建议生成不递归**：`PositionChecks` 拆成「只算检查项」的
  `runChecks`（纯函数，不产生建议）与「生成建议」两步，`evaluate` 仍是唯一入口。每个候选
  （换杠杆 / 收止损 / 移止盈）都套回整条计算链（`ZoneStopResolver.resolve → PositionSizer.compute
  → runChecks`）重跑，只有「未通过的阻断检查条数」比原来严格减少才输出；抛异常的候选直接丢弃。
  模拟只调用 `runChecks`、绝不递归进入建议生成——否则候选数量不可控，最坏指数展开。没有
  可行候选时回退一句文字建议（把止损收近，或减少这笔的仓位）。
- **杠杆候选穷举而不是公式反推**：旧实现 `floor(60 / 止损幅度)` 的反推没考虑维持保证金率、
  也没处理「严格小于」，杠杆 10、维持保证金率 0.005、止损 6% 时会建议「降到 10x」（与当前
  相同）。改为 1–10 穷举 + 模拟验证（每档计算是 O(1) BigDecimal 运算，代价可忽略），从根上
  消除「建议值不解决问题」。`RISK_TIER_MATCH` 只有「敞口超限」的一半给杠杆候选——「单笔风险
  超限」那一半降杠杆救不了（风险占比与杠杆无关），给文字建议；`MIN_QTY` / `MIN_NOTIONAL`
  同理只给文字。区域止损模式永不给 `STOP` 建议：止损价由区域边界推导，前端没有可直接替换的
  止损输入。
- **盈亏比按显示精度比较**：后端返回的盈亏比本来就是 4 位小数，校验却用全精度，于是出现
  「界面显示 2.5 与 2.5 一致、后端按 2.49999995 < 2.5 拦截」的走查实测问题（需求 §16.5 的
  直接动因）。调整为盈亏比与周期下限都取 4 位小数（HALF_UP）后比较，说明句显示的就是参与
  比较的两个值（不会出现「X < X」）；前端本地判断已按同一口径实现
  （`positionZone.ts` 的 `meetsMinRr`），两端一致。这是校验口径的刻意放宽：1e-4 以内的
  差异是取整噪声，不是真实风险。
- **A 股默认整手**：执行引擎要求数量是 100 股的正整数倍，但计算入口此前只认请求显式传的
  `qtyStep` / `minQty`，前端不传 → 67.62 股这类仓位通过全部校验、下单才被引擎拒绝（需求
  §16.5 的「小于最小手数」卡点在实际流程里根本触发不了）。现在请求未显式传这两个参数且
  账户是 `CN_STOCK` 时默认 `qtyStep = minQty = 100`：不足一手的仓位被 `MIN_QTY` 拦下并给
  文字建议，167.62 股自动取整成 100 股。显式传了以请求为准；账户查不到不套默认值、不抛异常
  （计算接口保持宽松，`PositionPlanServiceTest` 直连构造 + mock 仓储可验证）。信号计划走同一
  `toInput` 入口自动受益。
- **信号计划止盈取整方向**：轮询器此前用未取整的止损距离推止盈、再把入场 / 止损 / 止盈各自
  四舍五入到 8 位——取整后重新计算的盈亏比有一半概率略低于周期下限，计划被 `RR_MIN` 拦成
  影子单，端到端自动下单时灵时不灵。改为先把入场价、止损价取整到 8 位、再从取整后的两者推
  止盈，且止盈按远离入场价的方向取整（做多 `UP` / 做空 `DOWN`）：盈利距离只增不减，取整后
  盈亏比恒达下限。payload 自带且在盈利一侧的止盈保持原样（低于下限是信号本身的问题，照旧
  由 `RR_MIN` 拦）；LIVE 影子单共用同一纯函数（`deriveStopTargetPure`，ATR 惰性查库），
  推导规则不漂移。
- **文案说人话**：等级与周期档在说明句里用中文标签（枚举新增 `labelZh()`，与前端
  `RISK_LEVEL_LABELS` / `PERIOD_TIER_LABELS` 一致），倍数写「倍」、`R:R` 写「盈亏比」、
  `MIN_QTY` 不通过时说明句展开成「算出来的数量 X，取整后 Y，小于最小下单量 Z」（A 股默认
  整手会把不足一手向下取整成 0，必须解释 0 是怎么来的；2026-12-08 补充），`MARGIN_CAP`
  收敛句统一叫「数量」不说「手」；覆盖仓位校验、下单风控 / 预检、熔断检测、加仓检查与持仓
  监控产生的提醒。历史事件落库文本（含标题 / 正文）里的旧格式记号由提醒侧读取时人话化兜底
  （§16），不改历史行。
