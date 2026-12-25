# 趋势 + SMC 结构联动：信号、区域与以损定仓设计

> 日期：2026-12-09
> 状态：设计稿（待评审）
> 关联需求：`docs/references/requirements/2026-11-29-strategy-alert-position-risk-requirements.md` §4.9、§M5、§14
> 关联模块：`chart` / `strategy` / `position` / `alert` / `runtime/python`

## 1. 背景与问题

当前系统里「图表研究」和「交易执行」是两条互不相干的链路：

| 链路 | 现状 | 产出 |
| --- | --- | --- |
| 图表研究 | 趋势 / SMC 由 Python 图表脚本在 chart session 内计算，前端负责绘制 | 只画图，不落库、不产生信号 |
| 策略执行 | 策略源码 `on_bar(ctx)` → 信号 → 计划 → 风控 → 订单 | 与图表研究无关，指标自己算 |
| 仓位/风控 | 计划里给定 stop 后按「单笔风险 ÷ 止损距离」反推手数 | 数学已实现，但止损来源主要是手填/ATR |

由此产生三个具体问题：

1. **看到的不是执行的**：图上「超级趋势 + SMC」条件成立，不会产生信号，更不会下单。
2. **SMC 区域没有进入仓位计算**：需求 §4.9 要求「止损由结构区域决定」，但 SMC 输出的 `bands` 没有落成 `zones`，计划只能手填止损或退化为 ATR。
3. **两条链各算一套**：即使策略里再实现一遍趋势/SMC，也可能与图上结果不一致，形成“图上一个方向、策略另一个方向”的偏差。

## 2. 目标与非目标

### 目标

- 以**服务端计算**为唯一事实源：同一份 K 线、同一套规则，得到同一个趋势方向、同一个 SMC 区域、同一个信号。
- 打通「趋势 + SMC → 信号 → 区域止损 → 以损定仓 → 下单 → 提醒」完整链路。
- SMC 区域可持久化、可失效、可回放；图表展示的区域与执行使用的区域是同一份数据。
- 风险预算分层清晰：账户 → 策略资金桶 → 订阅子额度 → 单笔风险。

### 非目标（P0 不做）

- 不做自由裁量的形态识别、不做机器学习打分。
- 不做组合优化器、不做跨品种对冲。
- 不做盘中 tick 级信号；P0 只做**收盘确认**（bar close）。
- 不允许前端图表脚本直接触发下单。

## 3. 设计原则

1. **单一事实源**：区域、趋势状态、信号全部由服务端计算并持久化；前端只读。
2. **收盘确定性**：只使用已收盘 K 线，禁止未来函数；SMC 的摆动确认必须在收盘后。
3. **风险先行**：先有止损（结构失效点），再有手数；没有有效止损就不下单。
4. **可回放**：同一段历史 K 线重跑，信号、区域状态、手数必须一致。
5. **可解释**：每个信号携带 thesis（趋势方向、触发结构、区域 id、止损依据），提醒与计划页可展开查看。

## 4. 总体架构

```
K 线（已收盘）
   │
   ├─ 趋势引擎（Supertrend + HTF bias）──┐
   │                                      ├─ 规则引擎（同向才出信号）
   ├─ SMC 引擎（结构/BOS/CHoCH/OB/FVG）──┘
   │            │
   │            └─ zones 落库（状态机）
   │
   └─ 信号 signal（含 zone_id / stop / target / thesis）
            │
            ▼
      计划 plan（stop_source=ZONE，止损=区域外沿+缓冲）
            │
            ▼
      以损定仓（PositionSizer）
            │
            ▼
      风控（账户/桶/订阅子额度）→ 订单 → 成交 → 提醒
```

模块边界：

| 模块 | 职责 |
| --- | --- |
| `runtime/python/tradepulse_runtime/chart_scripts` | 趋势 / SMC 纯函数（无 IO），图表与策略共用 |
| `runtime/python/tradepulse_runtime/strategy_runner` | 按订阅周期在收盘时调用规则引擎，产出 signal |
| `tradepulse-bootstrap` `position` | 计划、止损来源、手数、风控、订单 |
| `tradepulse-bootstrap` `chart` | 区域/信号查询 API，供前端绘制 |
| `tradepulse-bootstrap` `alert` | 信号、订单、拒单、区域失效提醒 |

## 5. 信号模型

### 5.1 趋势判定

- 执行周期趋势：Supertrend(ATR 14, multiplier 3.0)，方向 `BULL` / `BEAR`。
- 高周期过滤（HTF bias）：取执行周期的 4 倍周期（5m→15m？否，按 15m→1h、1h→4h、4h→1d），方向一致才允许顺势入场。
- 可选模式：
  - `TREND_ONLY`：只在 HTF 与执行周期同向时入场（默认）。
  - `REVERSAL`：允许 SuperTrend 翻转作为反转信号，但要求 SMC 同步给出结构破坏（BOS/CHoCH）。
- 趋势状态写入信号 `trend_state`：`{exec: BULL, htf: BULL, flipped_at: ...}`。

### 5.2 SMC 结构判定

复用 `smc_structure.py` 的纯函数，输出：

- 摆动高低点（swing high/low）
- 内部/外部 BOS、CHoCH
- 订单块（OB）：最新有效需求/供给区
- FVG：未回补缺口
- 等高/等低、溢价/折价区

规则只使用**已确认**对象：摆动点需右侧 N 根确认（N=3，可配），OB 需至少一次位移确认。

### 5.3 入场规则（P0）

做多示例（做空镜像）：

1. `exec trend == BULL` 且 `htf bias == BULL`；
2. 最近 M 根内出现 **bullish BOS 或 CHoCH**，或价格回踩有效需求 OB/FVG 后收盘收回区域内；
3. 当前价未进入溢价区（可选过滤器，默认开启：不做溢价区追多）；
4. 满足冷却与去重规则（见 5.4）。

信号字段：

```json
{
  "side": "BUY",
  "strength": "0.8",
  "reason": "trend_bull+smc_bos",
  "stop": "1232.31",
  "target": "1884.71",
  "zone_id": "z_01H...",
  "thesis": {
    "trend": {"exec": "BULL", "htf": "BULL"},
    "trigger": {"type": "BOS", "anchor": "..."},
    "zone": {"type": "OB", "top": "...", "bottom": "...", "status": "ACTIVE"}
  }
}
```

### 5.4 去重、冷却与冲突

- 同一订阅同一根 K 线只允许一个信号（唯一键 subscription + bar_time）。
- 止损离场后冷却 3 根 K 线，冷却期内不反向开仓。
- 同一策略桶同一标的只允许一个方向持仓；反向信号先平后开（P0 默认只平不开，需人工确认）。2026-12-19 起（V66 / D3「仅本交易」）：B22 反向预平与计划只平仓只作用于本交易自己的反向份额（`trade_task_id == 交易 id`），同桶其他交易与归属未定（`trade_task_id IS NULL`）的存量持仓既不计入也不得被平；本交易没有反向份额时不走只平仓分支，按原有派发与风控规则生成计划。详见 [2026-12-19 持仓按交易归属设计](./2026-12-19-trade-position-ownership-design.md)。
- 单订阅每日信号上限 3 条（可配），超限只记 shadow，不落计划。
- 多周期冲突（5m 多、15m 空）默认**不交易**，并在提醒里标注 `MTF_CONFLICT`。

## 6. 区域（Zone）模型

### 6.1 类型与优先级

| 类型 | 说明 | 止损优先级 |
| --- | --- | --- |
| ORDER_BLOCK | 订单块 | 1（最高） |
| FVG | 公平价值缺口 | 2 |
| SWING | 摆动高低点 | 3 |
| STRUCTURE | 结构位（前高/前低） | 4 |
| PREMIUM_DISCOUNT | 溢价/折价区 | 只做过滤，不做止损 |

同一方向取**离入场价最近且在入场价后方**的有效区域；多个同优先级取锚点时间最新者。

### 6.2 状态机

```
PROVISIONAL ──收盘确认──▶ ACTIVE ──价格触及──▶ MITIGATED
                              │                    │
                              └──收盘穿越失效──▶ INVALIDATED
                              └──超过有效期────▶ EXPIRED
```

- 只有 `ACTIVE` / `MITIGATED` 可作为止损依据。
- `INVALIDATED` 后不得再用；已有持仓的止损**不自动移动**（由计划创建时固化）。
- 有效期：按周期，5m=144 根、15m=96 根、1h=72 根（可配）。

### 6.3 缓冲与止损价

做多止损：

```
stop = zone.bottom - buffer
buffer = max(0.25 × ATR(14), 0.10 × (zone.top - zone.bottom), 2 × tickSize)
```

做空镜像。若 buffer 导致止损距离超过「单笔风险可接受上限」，则该信号放弃。

### 6.4 MTF 权限闸门

- `MTF_PERMISSION`：执行周期与 HTF 方向一致 → 允许；不一致 → 只提醒不下单。
- 区域所在周期必须 ≤ 执行周期（用更大周期的区域做止损时，止损距离通常过宽）。

## 7. 以损定仓

### 7.1 止损选择顺序

1. 信号携带的有效 `zone_id`（SMC 主线）；
2. 手工区域（`zone_public_id` / 手填止损）；
3. ATR 回退：`stop = entry ∓ 1.5 × ATR(14)`（仅在没有区域时）。

计划必须记录 `stop_source ∈ {ZONE, MANUAL, ATR}`、`zone_id`、`risk_pct`。

### 7.2 手数公式

```
riskAmount = bucketEquity × riskPct
stopDistance = |entry - stop|
qtyRaw = riskAmount / stopDistance
qty = floor(qtyRaw / qtyStep) × qtyStep
```

约束（取最小）：

- 订阅子额度：`qty × entry ≤ maxNotional`
- 策略桶层额度：`qty × entry + 已有桶内名义 ≤ layerCap`
- 杠杆/保证金上限
- 最小名义与最小手数

若 `qty < minQty` 或 `qty × entry < minNotional` → 拒绝，提醒 `SIZE_TOO_SMALL`。

### 7.3 风险预算分层

| 层级 | 默认值 | 说明 |
| --- | --- | --- |
| 单笔风险 | 0.5%（5m）/ 0.75%（15m）/ 1.0%（1h+） | 上限 1% |
| 策略桶 | 用户分配金额 | 桶内已实现+浮动回撤不计入账户回撤 |
| 账户日亏损 | 2% | 触发熔断，只允许平仓 |
| 账户最大回撤 | 10% | 触发熔断 |

风险百分比按「账户生效风险等级」与「周期档」取较小值（沿用现有 `RiskLimitService`）。

## 8. 执行链

```
signal_created
  → SignalPlanPoller 生成计划（stop=区域止损，stop_source=ZONE）
  → 预检（账户/桶/订阅子额度/流动性/阶梯）
  → AUTO / MANUAL 派发
  → 执行引擎撮合
  → 成交/拒单提醒
```

要求：

- 计划里固化 `entry/stop/target/qty/zone_id`，事后区域失效不改变已下单计划。
- 拒单原因必须结构化（`LAYER_CAP_EXCEEDED` / `SIZE_TOO_SMALL` / `MTF_CONFLICT` / `ZONE_INVALIDATED`），前端可读。
- 同一根 K 线的信号、计划、订单可追溯（signal_id → plan_id → order_id）。

## 9. 提醒

| 事件 | 级别 | 内容 |
| --- | --- | --- |
| SIGNAL_CREATED | info | 方向、周期、趋势状态、触发结构、区域类型 |
| PLAN_REJECTED | warn | 拒绝原因 + 风险计算明细 |
| ORDER_FILLED | info | 成交价、数量、止损、R |
| ZONE_INVALIDATED | warn | 区域失效，是否影响现有持仓 |
| MTF_CONFLICT | warn | 多周期冲突，只提醒不下单 |

P0 复用现有站内 + 飞书渠道。

## 10. 数据模型（草案）

```sql
create table zones (
  id bigserial primary key,
  public_id uuid not null unique,
  instrument_id text not null,
  interval text not null,
  zone_type text not null,          -- ORDER_BLOCK / FVG / SWING / STRUCTURE
  direction text not null,          -- BULL / BEAR
  top_price numeric(28,12) not null,
  bottom_price numeric(28,12) not null,
  anchor_time timestamptz not null,
  confirmed_at timestamptz,
  status text not null,             -- PROVISIONAL/ACTIVE/MITIGATED/INVALIDATED/EXPIRED
  source text not null,             -- SMC / MANUAL
  source_version text,
  strength numeric(8,4),
  meta jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (instrument_id, interval, zone_type, anchor_time, source)
);

alter table signals add column zone_id bigint references zones(id);
alter table signals add column thesis jsonb;
alter table position_plans add column stop_source text;
alter table position_plans add column zone_id bigint references zones(id);
```

## 11. API 草案

```
GET  /api/v1/zones?instrumentId=&interval=&status=ACTIVE&direction=BULL
GET  /api/v1/zones/{publicId}
GET  /api/v1/strategies/{id}/signals?limit=   （已有）
POST /internal/zones/ingest                   （内部，SMC 计算落库）
```

信号 payload 扩展字段向后兼容：旧字段不变，新增 `zone_id` / `thesis` / `trend_state`。

## 12. 前端展示

- 图表区域：P0 仍画本地研究层；P1 改为优先读取后端 `zones`，本地研究层仅作预览。
- 信号标记：图上显示 signal 箭头，hover 展示 thesis（趋势、结构、区域）。
- 计划卡：显示 `stop_source`、止损价、风险金额、手数推导（equity × risk% ÷ 距离）。
- 区域面板：显示状态、锚点时间、有效期倒计时、失效价。

## 13. 回测与验证

- 回放：按 bar close 逐根重放，禁止使用未来数据。
- 指标：信号数、胜率、平均 R、期望值、最大回撤、拒单率。
- 对照实验：同一段数据分别用「纯趋势」「纯 SMC」「趋势+SMC」三组规则，验证组合是否真的有增量。
- 一致性测试：同一段 K 线重跑两次，zones/signals 必须完全一致（幂等）。

## 14. 里程碑

### P0（1 个迭代，先打通链路）

- `trend_smc_combo` 平台策略（on_bar）：
  - Supertrend 方向 + HTF bias
  - SMC BOS/CHoCH 触发
  - 输出 stop（最近有效区域外沿 + buffer）/ target（≥2R）
- 计划 `stop_source=ZONE`，以损定仓复用现有 `PositionSizer`
- 信号/计划/订单/提醒全链路可追踪
- 验收：同一根 15m K 线能稳定产出「趋势 + SMC」信号并按区域止损算出手数

### P1（2 个迭代）

- `zones` 落库 + 状态机 + 区域 API
- 图表读后端 zones（与研究层结果对齐）
- `MTF_PERMISSION` 权限闸门
- 区域失效提醒

### P2（后续）

- 多品种组合风险（相关性、总敞口）
- 回测重放与参数寻优
- 策略阶梯与区域质量评分联动

## 15. 验收标准（P0）

1. 同一段 15m K 线重跑，信号数量、方向、止损、手数完全一致。
2. 有有效区域时 `stop_source=ZONE`，止损价 = 区域外沿 − buffer；无区域时回退 ATR 并标注。
3. 手数与 `equity × risk% ÷ 止损距离` 一致（按 qtyStep 取整后误差 ≤ 1 step）。
4. 订阅子额度、桶层额度、账户熔断均生效，拒单原因结构化。
5. 图表信号标记与后端 signal 一一对应（P1 后区域同理）。
6. 飞书/站内提醒包含方向、周期、触发结构、区域、止损、手数。

## 16. 风险与开放问题

| 风险 | 说明 | 缓解 |
| --- | --- | --- |
| 摆动点重绘 | 未收盘确认的 swing 会变 | 只用 confirmed 对象；N 根确认 |
| 区域失效滞后 | 收盘才失效，盘中可能已破 | 缓冲 + 最大止损距离限制 |
| 多周期冲突 | 5m/15m 方向相反 | MTF 闸门，默认不交易 |
| 数据缺口 | K 线缺失导致指标跳变 | 缺口检测，缺数据不出信号 |
| 过拟合 | 参数过多 | 只暴露 4 个核心参数；先做对照回测 |

开放问题：

1. 趋势翻转与 SMC 结构破坏谁先谁后？P0 采用「同根或最近 M 根内」。
2. 区域失效后是否移动已有持仓止损？P0 不移动。
3. 反向信号是否自动反手？P0 只平不开，需人工确认。
4. 是否允许同一桶同标的多周期同时持仓？默认不允许，P1 再评估。

## 17. 明确不做的事

- 不让前端图表脚本直接下单（不可审计、不可回放）。
- 不在 P0 做 tick 级或盘中信号。
- 不用两套独立的趋势/SMC 实现（必须共用同一份纯函数）。

## 18. 2026-12-24 补充：R35-1 计划阶段按有效单笔最大名义收敛（F-98）

本节仅追加第 35 轮口径，不改上文既有结论。

- **适用范围**：仅 PAPER 渠道的普通信号开仓计划（`SignalPlanPoller.createPlanForSignal`）；REAL 渠道保持现状（仍走 `RealExecutionAdmissionService` 整单准入，不做计划阶段收敛）；反向信号已平旧仓后等待人工确认的开仓草稿（`reversal_pending_confirmation`）不做计划阶段收敛——平仓单成交前旧仓仍占用额度，若按剩余额度收敛会把草稿数量压到 0 或被拒，人工确认执行时仍由预检按权威额度校验。
- **有效单笔最大名义** = `min(层级剩余额度, 总池剩余额度, 交易 maxNotionalPerOrder（非空且 >0）, 订阅 execution_json.maxNotional（非空且 >0）)`。
  - 权益口径与自动执行预检 `OrderRiskEvaluator` 一致：绑定策略资金桶时 `equity = allocation.allocatedAmount`，否则 `AccountValuationService.equityOf(account)`。
  - 已用名义口径与预检一致：绑定资金桶时只计本桶 `positions.used_notional_by_allocation`（归到当前周期档所在层级），否则 `AccountValuationService.usedByLayer`；层级额度与总池（`min(equity×xCap, equity×2)`）剩余同时参与取小，覆盖 `AllocationCalculator.checkOpen` 的 `LAYER_CAP_EXCEEDED` / `POSITION_CAP_EXCEEDED` / `ABSOLUTE_CAP_EXCEEDED`。
- **收敛算法**：先按周期档风险 `Period.riskPct`、账户单笔风险上限、交易 `riskPct`（取小）与权限仓位乘数得到基础 `planRisk`；若基础计算结果名义（含 `PositionSizer` 的保证金上限 `MARGIN_CAP`）超过有效单笔最大名义，则把有效上限折算为隐含风险百分比 `effectiveMax × 止损距离 × 100 ÷ (equity × entry)`（8 位小数**向下取整**，只缩小不放大），再与基础 `planRisk` 取小后走同一 `PositionCalculator` 计算链。数量沿用 `PositionSizer` 的 8 位小数与 `qtyStep` 向下取整；计划内 `RISK_TIER_MATCH` / `MARGIN_CAP` / `RR_MIN` / `MIN_QTY` / `MIN_NOTIONAL` 等校验全部基于收敛后的数量。
- **可追溯**：`position_plans.computed` 追加 `convergence` 对象（`converged=true`、`reason` 如 `LAYER_CAP` / `MAX_NOTIONAL_PER_ORDER` / `SUBSCRIPTION_MAX_NOTIONAL` / `POSITION_CAP` 及组合、`layer`、`layerCap`、`layerRemaining`、`totalRemaining`、`effectiveMaxNotional`、`before/afterQty`、`before/afterNotional`、`before/afterRiskPct`）；顶层 `converged` 仍保持 `PositionSizer` 的 `MARGIN_CAP` 语义不变。`executionNote` 与 `trade_task_logs`（事件 `PLAN_CONVERGED`）写入包含层级、额度上限、收敛前名义、收敛后名义的可读说明。
- **收敛后仍不可行**：收敛后数量为 0、低于最小量 / 最小名义，或仍触发非额度类阻断检查时，在计划阶段拒绝（不落计划）并记 `PLAN_REJECTED` 影子；拒绝原因包含额度上限、收敛前后名义、失败检查码与两条可行调整（降低交易 `riskPct`、策略携带更宽止损）。
- **不变项**：成交 / 预检链路不变；`maxAutoOrdersPerDay` 只统计自动执行审计（`execution_audits`），与 B23 每日计划上限相互独立，语义不变。
- **测试**：`SignalPlanPollerQuotaConvergenceTest`（真实 Testcontainers PG + r12b2 真实 Python 执行引擎成交）：5m ATR 窄止损、30m INTRADAY 收敛成交、`maxNotionalPerOrder=200` 收敛成交、`riskPct=0.3` 既有行为回归、额度不足拒绝可操作原因、`maxAutoOrdersPerDay` 不放宽、REAL 渠道回归。
- **R36-1 口径更正（2026-12-24，F-103）**：订阅 `execution_json.maxNotional` 折算必须在权限 `sizeMultiplier` 之前执行（恢复基线顺序）：先 `planRisk = min(周期档风险, 账户单笔风险上限, 交易 riskPct, 订阅 maxNotional 折算风险)`，再乘 `sizeMultiplier`（0..1 半仓）；**之后**才以 `effectiveMaxNotional = min(层级剩余, 总池剩余, 生效 maxNotionalPerOrder, 订阅 maxNotional)` 收敛。收敛起点取 `min(基线口径 planRisk, effectiveMaxNotional 折算风险)`，最终 `planRisk ≤` 基线口径、最终计划名义 `≤ effectiveMaxNotional`，只可缩小、不得放大；收敛循环耗尽仍超限时按可操作原因拒绝。`sizeMultiplier=1` 时与 R35-1 既有行为等价；REAL 与反向待确认草稿仍不启用收敛。

## 19. 2026-12-24 补充：B23 每日上限口径与 R35-2 反向先平仓（F-99）

本节仅追加第 35 轮口径，不改上文既有结论。

- **PAPER 渠道闸门顺序**：权限闸门 → 结构化拒单 → 冷却期 → **本交易反向自有持仓平仓（D3：`trade_task_id` 仅本交易）** → **B23 每日开仓计划上限** → 建计划 / 反向草稿。原有「权限、结构化、冷却期在反向平仓之前」的顺序不变；`REVERSAL_CLOSE_FAILED` 行为不变（平仓失败即记 `PLAN_REJECTED` 影子并停止开新仓）。REAL 渠道本轮保持原有闸门顺序（每日上限 / 真实准入在前，反向平仓在后），不改 REAL 行为。
- **上限只作用于开新仓部分**：反向平仓先执行；若其后的开新仓部分触发每日上限，平仓单已创建（归因与 D3 不变），开新仓部分只记 `PLAN_REJECTED` 影子（`reason_detail` 含 `DAILY_SIGNAL_LIMIT`），归因仍为该交易。
- **计数口径（只计自动开仓计划）**：`position_plans.reversal_pending_confirmation BOOLEAN NOT NULL DEFAULT FALSE`（追加迁移 `V73__position_plan_reversal_pending.sql`）作为结构化标记；反向信号「已平旧仓、等待人工确认开新仓」的 DRAFT 计划置 `TRUE`，B23 每日计数排除 `TRUE` 的计划；普通开仓计划（含 MANUAL 执行模式生成的开仓计划）为 `FALSE` 仍计入。**不通过匹配 `execution_note` 文案判断**。既有行迁移后默认 `FALSE`，行为不变。
- **MANUAL 口径**：人工执行模式的普通开仓计划同样计入当日 3 条上限；反向等待人工确认草稿不计入。
- **测试**：`SignalPlanPollerDailyCapReversalTest`（真实 Testcontainers PG + 真实 Python 执行引擎成交）：当日 3 条计划 + 持多 + SELL（AUTO/MANUAL）→ 先平仓 FILLED、无新仓、影子 `DAILY_SIGNAL_LIMIT`；3 条反向草稿后第 4 个开仓信号仍可执行（AUTO/MANUAL）且结构化标记正确；D3 同账户同标的其它交易持仓不被平；REAL 渠道回归不变。
- **R36-2 口径更正（2026-12-24，F-104）**：B23 每日计数只排除「`reversal_pending_confirmation = TRUE` **且 `status = 'DRAFT'`**」的 PAPER 反向等待确认草稿；草稿一经离开 DRAFT（审批、执行、拒绝、过期、回退等）即清除标记并重新计入每日上限，不能再绕过 3/3 上限。REAL 渠道反向草稿不置该标记、继续按基线计入每日上限（REAL 闸门顺序不变）；普通开仓计划仍计入。

## 20. 2026-12-24 补充：计划/执行 maxNotionalPerOrder 生效来源统一（R36-3，F-105）

本节仅追加第 36 轮口径，不改上文既有结论。

- **同源上限**：计划阶段收敛使用的单笔名义上限与自动执行期 `AUTO_LIMITED` 检查使用同一生效来源。有交易归因的 PAPER 信号计划先通过 `ExecutionModeService.resolve(accountId, strategyId, instrumentId)`（账户 > 策略 > 标的回退）解析与自动执行相同的执行模式行，取该行 `maxNotionalPerOrder` 与 `trade_tasks.maxNotionalPerOrder` 的较小者（任一为空取另一、均为空则不限），并入 `effectiveMaxNotional`；收敛结果不得大于执行期实际检查上限。无交易归因的遗留订阅计划保持既有口径。REAL 渠道行为不变。
- **清除语义**：`PUT /api/v1/execution-modes` 的 `maxNotionalPerOrder` 区分「未提供」（key 缺省，保持旧值）与「显式 null/空串」（清空旧值）；交易开启/编辑同步执行模式行时，任务上限为空会显式清空共享行旧值，避免残留旧上限造成计划/执行不一致。`trade_tasks.maxNotionalPerOrder` 自身持久化语义与 `maxAutoOrdersPerDay` / `PositionPlanService` 的 `AUTO_LIMITED` 检查不变。
