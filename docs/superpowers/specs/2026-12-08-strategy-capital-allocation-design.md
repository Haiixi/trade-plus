# 策略资金桶（Strategy Allocation）设计

> 日期：2026-12-08 · 状态：定稿（决策由 Agent 代定，后续可调整）· 关联：需求 §15.2、PAPER 全链路验收

## 1. 问题

当前模型把「跑什么」与「用多少钱」混在一起：

- 执行配置挂在**订阅**（策略 × 标的 × 周期）上，订阅只回答「跑什么」；
- 仓位计划按**账户总权益**计算风险，所有策略共用同一账户与同一套层额度（CORE/SATELLITE/RESERVE）；
- `positions` 唯一键是 `(account_id, instrument_id)`，同一标的上的两个策略会**合并成一个持仓**，`strategy_id` 只保留其一 → 无法按策略统计。

结果：策略之间互相挤占资金和额度，无法回答「每个策略赚了多少、占用了多少钱」。

## 2. 目标模型

```
Account（资金池：现金 + 账户级总风控）
  └─ StrategyAllocation（策略资金桶：account + strategy，分配金额 / 风险参数 / 状态）
       ├─ Subscription（跑什么：标的 + 周期）—— 执行时绑定到桶
       └─ Execution（计划 / 订单 / 持仓 / 成交）—— 携带 allocation_id
```

一句话：**订阅回答「跑什么」，资金桶回答「用多少钱」，账户回答「钱从哪来、总风险多大」。**

## 3. 五项决策（已定）

| # | 决策 | 选择 | 理由 |
| --- | --- | --- | --- |
| D1 | 同标的跨策略的持仓 | **账本隔离**：每个桶独立持仓；V66 起（2026-12-19）桶是共享额度与统计容器，同一桶同标的同方向按交易归属拆份额行（`trade_task_id`），不再是「桶内唯一一行」，见 [2026-12-19 持仓按交易归属设计](./2026-12-19-trade-position-ownership-design.md) | 用户要的是「互不影响 + 分策略统计」；净额合并只能做弱归因 |
| D2 | 分配方式 | **固定金额（USDT）**，页面显示占账户权益百分比；可手动调整/释放 | 金额直观、可校验；百分比随盈亏漂移，先不做 |
| D3 | 一个策略几个桶 | 同一账户同一策略**唯一**；不同账户可各自建桶 | 避免同账户重复扣减与统计歧义 |
| D4 | 再平衡 | P0/P1 **仅手动**调整/释放；自动再平衡放 P2 | 降低首期风险 |
| D5 | 存量数据 | **懒迁移**：首次访问分配页/首次执行时，为已有 `(account, strategy)` 建默认桶（金额=当时账户权益，标记 DEFAULT）；历史计划/订单/持仓回填默认桶 | 不阻塞现有数据，可回滚 |

## 4. 资金语义

- `allocated_amount` 是**预算上限**，不是冻结现金；现金仍记在账户上。
- 校验：`Σ allocated_amount ≤ 账户现金`（创建/调整时校验，允许浮点误差）。
- 桶可用资金 = `allocated_amount − 桶内持仓成本`（按标记价口径的保证金占用由风控另行计算）。
- 桶权益 = `allocated_amount + 桶内已实现盈亏 + 桶内浮动盈亏`（P0 先用分配额 + 已实现，浮动在 P1 接入）。

## 5. 两级风控

| 层级 | 内容 |
| --- | --- |
| 桶级 | 单笔风险 `riskPct`（默认与账户 LOW 限额取小）、单桶最大持仓名义、单桶日下单次数、桶内日亏损/回撤 |
| 账户级 | `Σ桶分配 ≤ 现金`、`Σ桶敞口 ≤ 账户总敞口上限`、账户熔断/冷静期对全部桶生效 |

桶级拒绝只影响该桶；账户级拒绝影响全部桶。

## 6. 数据模型

```sql
create table strategy_allocations (
  id                bigserial primary key,
  public_id         uuid not null unique,
  user_id           bigint not null,
  account_id        bigint not null references accounts(id),
  strategy_id       bigint not null references strategies(id),
  allocated_amount  numeric(36,18) not null check (allocated_amount >= 0),
  risk_pct          numeric(10,4),          -- null = 按账户限额
  max_position_notional numeric(36,18),     -- null = 不限制
  status            varchar(16) not null default 'ACTIVE',  -- ACTIVE / PAUSED / CLOSED
  origin            varchar(16) not null default 'MANUAL',   -- MANUAL / DEFAULT（懒迁移）
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  unique (account_id, strategy_id)
);
```

增量列（P0 一并加，允许 null 兼容历史）：

| 表 | 新列 |
| --- | --- |
| `orders` | `allocation_id bigint null` + 索引 |
| `position_plans` | `allocation_id bigint null` + 索引 |
| `positions` | `allocation_id bigint null`；原计划改为 `(allocation_id, instrument_id)` 唯一键，但 V49 已删除旧唯一约束、本批未新增唯一约束，V66（2026-12-19）改为按交易归属拆份额（`trade_task_id`，NULL = 归属未定），同一桶同标的同方向允许多行；见 [2026-12-19 持仓按交易归属设计](./2026-12-19-trade-position-ownership-design.md) |

`strategy_subscriptions.execution_json` 新增 `allocationPublicId`；旧数据只带 `accountPublicId` 时按 D5 懒迁移。

## 7. 计算与执行链路

1. 订阅绑定桶：`execution_json = {mode, allocationPublicId, qty}`；
2. 信号 → `SignalPlanPoller` 解析桶 → `equity = 桶权益`（P0：`allocated_amount + 已实现盈亏`）；
3. 计划/订单/持仓写 `allocation_id`；
4. 预检：先桶级（风险/名义/单数），再账户级（总敞口/总保证金/熔断）；
5. 下单：PAPER 按桶扣现金（桶级现金账），LIVE 仍走账户但在订单上记桶；
6. 统计：按桶聚合已实现/浮动/费用/胜率/回撤，账户汇总所有桶。

## 8. UI

| 页面 | 改动 |
| --- | --- |
| 模拟盘账户详情 | 新增「资金分配」卡片：账户现金 / 已分配 / 未分配；每桶一行（策略、分配额、已用、可用、浮盈、已实现、胜率）+ 调整/释放 |
| 策略详情执行账户面板 | 订阅执行从「选账户」改为「选资金桶」；无桶时给「去分配资金」入口 |
| 仓位风控 | 桶级限额（单桶风险/名义/单数） |
| 提醒中心 | 拒绝原因带上桶名，便于定位是哪个策略被拒 |

## 9. 验收（P0）

1. 一个账户建两个桶（策略 A/B），`Σ分配 ≤ 现金` 校验生效；
2. 两个策略各自产生计划/订单/持仓，**持仓互不合并**；
3. 每个桶的已实现盈亏/费用/胜率独立统计，账户汇总 = 两桶之和（±浮点）；
4. 策略 A 用满自己的预算时，策略 B 仍可正常下单；
5. 旧数据（无桶）自动归默认桶，历史计划/订单/持仓不丢；
6. 脚本：`scripts/e2e/allocation_chain_check.py` 全 PASS。

## 10. 非目标（本期）

- 自动再平衡、跨账户资金调拨；
- 桶间资金借贷/共享保证金；
- 实盘桶级净额对冲（交易所层面仍是账户净额，桶只做账本与归因）。

## 11. 风险

| 风险 | 缓解 |
| --- | --- |
| 桶太小触发最小下单金额 | 分配时提示最低建议金额（按标的 min notional × 杠杆） |
| 实盘保证金共享 | 账户级「总保证金/总敞口」硬上限不放宽 |
| 同标的对冲在实盘是净额 | 统计按 `allocation_id` 订单归因，不按持仓 |
| 迁移期数据错乱 | 懒迁移 + 默认桶标记 + 可回滚脚本 |

## 12. 2026-12-24 补充：R35-1 层级额度纳入计划阶段收敛（F-98）

本节仅追加第 35 轮口径，不改上文既有结论。

- PAPER 渠道信号计划在 `SignalPlanPoller` 计划阶段把「本交易所在层级剩余额度」（`AllocationCalculator.snapshot` 的层级剩余与总池剩余取小）纳入**有效单笔最大名义**，与交易 `maxNotionalPerOrder`、订阅执行配置 `maxNotional` 三者取小；权益与已用名义口径与自动执行预检 `OrderRiskEvaluator` 一致：绑定策略资金桶时 `equity=allocation.allocatedAmount`、`used=positions.used_notional_by_allocation(allocationId)`（记入当前周期档层级），否则用账户估值 `equityOf(account)` 与 `usedByLayer(account)`。
- 有效上限折算为隐含风险百分比（8 位小数向下取整）后与基础 `planRisk` 取小，只缩小不放大；数量沿用 `PositionSizer` 的 8 位 / `qtyStep` 向下取整，计划内风险 / 保证金 / 盈亏比 / 最小量等校验全部基于收敛后的数量。收敛前/后数量与名义、原因码写入 `plan.computed.convergence`，并同步 `executionNote` 与 `trade_task_logs`（`PLAN_CONVERGED`）。
- 收敛后仍不可行（数量 0、低于最小量/最小名义或非额度类阻断）在计划阶段拒绝并给出额度上限、本单名义与可行调整（降低交易 `riskPct`、策略携带更宽止损）；REAL 渠道、反向等待人工确认草稿及 `maxAutoOrdersPerDay` 语义不变。详见 [2026-12-09 信号风控设计 §18](./2026-12-09-trend-smc-signal-risk-design.md#18-2026-12-24-补充r35-1-计划阶段按有效单笔最大名义收敛f-98)。
