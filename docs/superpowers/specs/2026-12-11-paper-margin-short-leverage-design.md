# 模拟盘保证金、做空与杠杆设计

> 日期：2026-12-11（2026-12-12 按已落地实现对齐）
> 状态：实施后对齐稿。四项产品口径仍待用户确认，文中按规划假设编写；实现已按这些假设落地，用户改选任一备选时对应章节需要重写。
> 关联需求：风控需求 §6.3、§16.10；总清单 A12、B22
> 历史批次：`pir/2026-12-11-002-paper-short-leverage/`（PIR 目录仅作历史记录，不再更新；当前流程为主会话规划、子智能体实施、主会话评审）
> 关联文档：[API](../api/2026-12-11-paper-margin-short-leverage-api.md) · [实施记录](../plans/2026-12-11-paper-margin-short-leverage.md)

## 1. 背景与决策

需求 A12 的原文是「PAPER 不支持做空 / 杠杆」。风控需求 §6.3、§16.10 记录的模拟盘定位是现货口径：买入要全额现金，卖出必须有持仓，不能做空，手续费为 0。2026-12-08 的产品结论是模拟盘保留、合并，但继续沿用这一限制。

2026-12-11 用户决定让模拟盘**真正支持做空和杠杆**，推翻 2026-12-08 的产品结论。本设计把这个新口径落成统一模型；本批次只改 PAPER，LIVE 现货交易不在范围内。

用户可见的结果：

- 加密货币模拟账户可以开多、平多、开空、平空，下单时可以设置杠杆；
- 带杠杆下单只占用保证金，不用全额现金；
- 持仓面板显示方向、杠杆、保证金、强平价和按保证金计算的收益率；
- 空头策略计划在模拟盘上真正开出空头并按方向结算盈亏，不再被拒，也不会误卖已有的多头；
- 保证金不足时下单被拒，并给出中文原因；
- 亏损触及强平价时自动平仓，并收到提醒；
- 不带杠杆的做多（1 倍多头）行为与改动前完全一致。

## 2. 目标与非目标

### 2.1 目标

1. 把每个持仓统一成「保证金持仓」：开仓占用保证金，平仓退回保证金并结算盈亏；1 倍做多退化为现货记账。
2. 订单具备方向（`LONG` / `SHORT`）与开平（`OPEN` / `CLOSE`）语义，减仓判定只依据开平标记。
3. 撮合引擎支持保证金开仓、方向感知平仓、开空与平空、保证金不足拒单、持仓杠杆一致性检查。
4. 引擎按最新已收盘 K 线的最高价 / 最低价执行强平，并退回剩余保证金。
5. Java 侧支持新订单字段、范围校验、保证金预检、方向感知估值与盈亏统计、计划到订单的空头映射、B22 反向信号只平不开。
6. 新增 `POSITION_LIQUIDATED`（已强平）与 `MARGIN_WARNING`（逼近强平）两类提醒。
7. 前端支持下单动作、杠杆、持仓新字段、平空、提醒与拒单原因文案。
8. 修正按「账户加标的」取单条持仓的 6 处查询，使其在多桶同标的、多空并存时按桶与方向定位。
9. 修正先进先出盈亏计算，使其按方向配对。

### 2.2 非目标

- 全仓保证金模式；
- 资金费率、借币费、真实手续费扣除；
- 止损、止盈自动平仓（C17）；
- 收盘前强制平高杠杆仓位（C07）；
- 权限矩阵（B27 到 B35）；
- 实盘合约交易；
- 两套标记价口径的统一（C32）；
- 按交易所分档的维持保证金率；
- 多实例部署、分布式锁。

## 3. 待用户确认的规划假设

以下四项是产品口径，2026-12-11 已向用户提问，**用户尚未答复**。本文按每项的第一个取值推进，但它们**不是已确认事实**；用户选择备选时，相应章节需要重写。

| 编号 | 主题 | 规划假设（默认取值） | 备选 | 选备选时的影响 |
| --- | --- | --- | --- | --- |
| P1 | 保证金模式 | **逐仓**。每个持仓单独占用保证金，最多亏掉该持仓的保证金，强平价按持仓计算 | 全仓；或逐仓、全仓都支持 | 全仓要按账户整体权益判断强平，强平价不再是单持仓公式，记账与提醒都要重写 |
| P2 | 多空并存 | **同一资金桶、同一标的允许多头和空头持仓同时存在**，各自独立记账与强平；策略计划的反向信号按 B22「默认只平不开」处理，不自动反手 | 单向持仓：同一标的只保留一个净方向，开空遇到多头时先平多、超出部分开空 | 单向持仓要增加净额撮合与自动反手，持仓唯一键、平仓接口、计划链路都要改 |
| P3 | 强平规则 | **按强平价成交，不收强平费，剩余保证金退回现金**。多头强平价 = 开仓价 × `1 − 1/L + 0.5%`，空头强平价 = 开仓价 × `1 + 1/L − 0.5%`（L 为杠杆，0.5% 为维持保证金率）。新 K 线的最高价或最低价触及强平价即强平 | 收强平费（剩余保证金作为清算费扣除）；或只告警不强平 | 收强平费要改强平结算与文案；只告警不强平会让亏损可能超过保证金，且不需要强平订单 |
| P4 | 适用范围 | **仅加密货币账户可以开空和使用杠杆**；A 股账户保持现货口径，只能做多、1 倍 | A 股账户也开放，仅作模拟 | A 股开放后 A 股整手、跌停、T+1 等口径都要重新讨论 |

按默认处理、也需要在实现中写明的其他口径：

| 编号 | 口径 | 取值 |
| --- | --- | --- |
| A1 | 费用 | PAPER 不收手续费、资金费率和借币费，与用户已确认的 A02「费率只用于估算」一致 |
| A2 | 杠杆范围 | 沿用 1 到 10 倍；仓位计算与策略计划的默认杠杆是 2 倍；**前端手工下单默认 1 倍**，下拉提供 1、2、3、5、10 五档（接口接受 1 到 10 的任意整数）。默认 1 倍避免用户以为开的是现货却实际用了杠杆。下单接口的 `leverage` 缺省 1，以兼容旧调用方；全部仓位名义合计不超过 2 倍权益的硬顶继续生效 |
| A3 | 止损止盈 | 止损、止盈仍然只告警不自动平仓；只有强平自动执行 |
| A4 | 强平用价 | 与限价单触发同源：取该标的 `open_time` 最新的一根已收盘 K 线，用它的最高价和最低价判断；不在本批统一 C32 的两套标记价 |
| A5 | 存量数据 | 1 倍多头与改动前完全一致；存量持仓回填为多头、1 倍、保证金等于持仓成本，不需要迁移语义 |
| A6 | 迁移编号 | 从 V58 起；V56、V57 已被账户费率与标的交易规则使用；V55 属于另一条线，V58 不得先于 V55 进入任何数据库 |

## 4. 统一保证金持仓模型

每个持仓一行，逻辑键是「账户、标的、资金桶、方向」；V66 起按交易归属拆份额，完整份额键为「账户、标的、资金桶、方向、`trade_task_id`（可空）」——同一资金桶、同一标的、同一方向下，不同交易各有自己的份额行（`trade_task_id` 为 NULL 表示归属未定，见 [2026-12-19 持仓按交易归属设计](./2026-12-19-trade-position-ownership-design.md)）。

| 字段 | 含义 |
| --- | --- |
| `account_id` | 账户 |
| `instrument_id` | 标的 |
| `allocation_id` | 资金桶；账户级持仓为 `NULL` |
| `direction` | `LONG` / `SHORT` |
| `quantity` | 数量，恒为正数 |
| `avg_price` | 同方向加仓后的加权开仓均价 |
| `leverage` | 该持仓的杠杆，1 到 10 的整数；逐仓持仓只有一个杠杆 |
| `margin` | 该持仓当前占用的保证金 |
| `liquidation_price` | 强平价；引擎对**所有**保证金持仓都会计算并写入（含 1 倍多头），但 1 倍多头不参与强平扫描；持仓接口对 1 倍多头返回 `null` |

数量不再用正负号表示方向。同一账户、同一标的、同一资金桶下，多头和空头各占一行；方向是独立字段。V66 起「多空并存」扩为按交易归属的份额：同一桶同方向允许多个交易各占一行，动作（反向预平、计划只平仓、交易详情、停用并平仓）只选择 `trade_task_id` 与本交易相等的份额；无交易归属的动作只作用于 `trade_task_id IS NULL` 的份额（见 [2026-12-19 持仓按交易归属设计](./2026-12-19-trade-position-ownership-design.md)）。

### 4.1 1 倍做多与现货等价

1 倍多头必须与改动前逐笔一致：

- 开仓：名义 `q = 数量 × 价格`，杠杆 `L = 1`，保证金 `M = q`；现金扣 `M`，与现货买入扣全额成交额相同。
- 持仓：权益项为 `M + 浮动盈亏 = 数量 × 价格 + (标记价 − 均价) × 数量 = 数量 × 标记价`，与现货「数量 × 标记价」相同。
- 平仓：退回保证金 `M` 并结算盈亏 `(平仓价 − 均价) × 数量`；现金增加 `M + 盈亏 = 数量 × 平仓价`，与现货卖出相同。

因此 1 倍多头不需要单独的现货分支；存量持仓回填后自动落入同一模型。

### 4.2 逻辑唯一与数据库约束

- 引擎是成交、持仓、现金的唯一写入方，单线程认领订单（`db.claim_one` 的 `FOR UPDATE SKIP LOCKED`），按「先查后写」维护逻辑唯一。
- V49 已经删除了 `positions` 的 `(account_id, instrument_id)` 唯一约束，同账户同标的本就可以多行。本批**不新增任何索引或唯一约束**（V58 / V59 只有加列、回填、检查约束），逻辑唯一由引擎单线程按「先查后写」保证；后续如需部分唯一索引，按第 9 节的查重 SQL 确认存量没有重复后另立批次。

## 5. 订单语义

### 5.1 三个字段与买卖的对应

订单增加 `direction`、`positionEffect`、`leverage`；原有 `side` 保留。四组合法组合：

| 动作 | `direction` | `positionEffect` | `side` |
| --- | --- | --- | --- |
| 开多 | `LONG` | `OPEN` | `BUY` |
| 平多 | `LONG` | `CLOSE` | `SELL` |
| 开空 | `SHORT` | `OPEN` | `SELL` |
| 平空 | `SHORT` | `CLOSE` | `BUY` |

### 5.2 兼容推断

不传新字段的旧调用方必须保持旧行为：

1. `direction` 与 `positionEffect` 都不传：`BUY` 按「开多」处理，`SELL` 按「平多」处理。**不会隐式开空。**
2. 只传 `direction`：若 `side` 是该方向的开仓方向（`LONG` + `BUY`、`SHORT` + `SELL`）则 `positionEffect = OPEN`；否则 `positionEffect = CLOSE`。
3. 只传 `positionEffect`：`side` 与开平组合唯一确定方向——`BUY` + `OPEN` 是 `LONG`，`SELL` + `OPEN` 是 `SHORT`，`SELL` + `CLOSE` 是 `LONG`，`BUY` + `CLOSE` 是 `SHORT`。
4. 三个字段都给但组合不在 5.1 的表里：400，中文提示「方向与买卖方向不一致」。
5. `direction`、`positionEffect` 的非法取值：400。

第 2、3 条是本文补充的推断顺序，在 Java 接口层完成后再落库；引擎侧对未落库的字段只做防御性推断（`direction` 缺失默认 `LONG`，`positionEffect` 缺失按买卖推断），不负责由 `positionEffect` 反推方向。

### 5.3 减仓判定只依据开平标记

`positionEffect = CLOSE` 就是减仓，`OPEN` 就是开仓。不再用「买卖方向 + 持仓数量」去猜。

这解决一个现存问题：改造前 `OrderDirection.reducing` 把「SELL 且数量不超过该账户该标的持有量」当作减仓；账户已有多头时，策略的空头计划会被映射成 SELL，于是被当成减仓放行，把多头卖掉。改为开平标记后，空头计划是 `SHORT` + `OPEN`，不会再被误判为减仓。

兼容旧订单时，没有 `positionEffect` 的行按 5.2 第 1 条推断：`BUY` 是开仓、`SELL` 是减仓。迁移 V58 **不回填** `orders.position_effect`，历史行为空，引擎对空值走推断（`BUY` = 开多、`SELL` = 平多）；只有新建的订单才由 Java 层补全 `direction` / `positionEffect` / `leverage` 三元组后落库。`orders.direction`、`leverage`、`order_source` 由列默认值覆盖，其中 `auto_executed = TRUE` 的历史订单标为 `PLAN`。见 `V58__orders_direction_margin.sql`、`V59__positions_margin.sql`。

### 5.4 杠杆

- 取值 1 到 10 的整数；非整数或越界返回 400。
- 下单接口缺省 1；仓位计算与策略计划沿用默认 2 倍；**前端手工下单默认 1 倍，只提供 1、2、3、5、10 五档**，接口本身接受 1 到 10 的任意整数。默认 1 倍是为了避免用户以为开的是现货却实际用了杠杆（`apps/web/src/features/paper/positionMath.ts` 的 `LEVERAGE_OPTIONS`、`DEFAULT_LEVERAGE`）。
- A 股账户只允许 1 倍；开空或杠杆大于 1 在接口层返回 400。
- `OPEN` 使用请求杠杆；`CLOSE` 使用持仓杠杆，请求里的 `leverage` 只做格式校验，落库取持仓值，避免平仓单把杠杆改掉。
- 同方向加仓时，请求杠杆必须等于持仓杠杆，否则引擎拒单 `position leverage mismatch`；不同方向各自一行，互不校验。

### 5.5 订单来源

`orderSource` 取 `MANUAL`、`PLAN`、`LIQUIDATION`：

- `MANUAL`：用户在页面、Agent 工具或其他直接调用方创建的手工单，包括手工平仓单；
- `PLAN`：仓位计划执行链路创建的单，人工确认与自动执行都算；
- `LIQUIDATION`：执行引擎强平创建的单。

现有的 `autoExecuted` 保留，继续表示是否由 AUTO / AUTO_LIMITED 自动执行；`orderSource` 回答「谁发起」，两者不互相替代。

## 6. 记账

撮合引擎仍然是成交、持仓、现金的唯一写入方。Java 只做预检和展示，不直接改现金或持仓。

### 6.1 开仓

设数量 `q`、成交价 `p`、杠杆 `L`：

- 名义 `N = q × p`；
- 保证金 `M = N / L`，保留 18 位小数、**向下取整**（除不尽时，`matching._divide_down`）；**杠杆为 1 时不做除法，直接取名义**（`matching._required_margin`），保证与旧现货记账完全相同；
- 可用现金小于 `M` 时拒单。保证金路径（V58/V59 就绪后）对所有开仓返回 `insufficient margin`；1 倍做多的扣款、持仓与平仓现金变化仍与旧现货逐笔一致，旧现货函数 `apply_buy` / `apply_sell` 与既有测试保留，供迁移未就绪的旧路径使用（该路径仍返回 `insufficient cash`）。Java 预检 `PaperService.requireSufficientMargin` 用同一口径（18 位小数、`RoundingMode.DOWN`，杠杆 1 直接取名义）；
- 现金扣除 `M`；
- 同方向已有持仓时：数量相加、均价按加权平均、保证金相加；杠杆不同拒单 `position leverage mismatch`；强平价按新均价重算；
- 反方向没有持仓时新建一行；反方向已有持仓时按 P2 假设另起一行，不合并、不净额；
- A 股账户收到 `SHORT` 或 `L > 1` 时拒单 `short not supported`（接口层另有 400 文案）。

### 6.2 平仓

设平仓数量 `q`、平仓价 `p`、持仓数量 `H`、持仓保证金 `M`：

- 数量必须为正且不超过 `H`；数量超过持仓时保持旧拒单原因 `insufficient position`（持仓不足），旧引擎测试的断言不变；
- 多头盈亏 `pnl = (p − 均价) × q`；空头盈亏 `pnl = (均价 − p) × q`；
- 按比例退回保证金 `M × q / H`（除不尽时向下取整到 18 位小数，全部平仓直接退回全部有效保证金）；有效保证金为持仓 `margin`，`leverage = 1` 且 `margin = 0` 的存量行按 `数量 × 均价` 兜底（`matching.position_margin`）；
- 现金增加「退回保证金 + pnl」；
- 剩余保证金为 `M × (H − q) / H`（实现上是 `有效保证金 − 退回`）；`q = H` 时删除持仓行；
- 平仓不改变均价和杠杆，因此强平价不变；
- 1 倍多头代入后现金增加 `q × p`，与改动前一致。

### 6.3 权益、已用名义与敞口

- **权益** = 现金 + Σ（有效保证金 + 浮动盈亏），有效保证金口径同上（`AccountValuationService.effectiveMargin`：`margin > 0` 取它，否则取 `数量 × 均价`）。多头浮动盈亏 = `(标记价 − 均价) × 数量`；空头 = `(均价 − 标记价) × 数量`。1 倍多头退化为 `现金 + 数量 × 标记价`，与改动前相同。
- **已用名义**存在两套并存口径，本批**不统一**：
  - 资金桶预算 SQL（`PositionRepository.usedNotionalByAllocation`、`usedNotionalByAllocationAndInstrument`）按开仓名义 `sum(quantity * avg_price)`，不看方向、不看标记价；
  - `AccountValuationService.usedByLayer` / `usedByInstrument` 继续按**标记价**计算（`quantity × markPrice`），与改动前一致。
  两者口径不同是已知差异，并入 C32 的两套标记价/口径统一，留待后续批次处理。
- **敞口** = 已用名义 / 权益；全部仓位名义合计不超过 2 倍权益的硬顶继续由 `AllocationCalculator` 执行，常量与检查顺序不变。
- **资金桶**：现金仍然记在账户上，桶是预算与归因；引擎扣的是账户现金，Java 预检在带 `allocationId` 时继续按桶预算判断。桶之间不共享保证金不是本批目标。

### 6.4 记账示例（2 倍多头）

初始现金 1000，2 倍开多 1 个、价格 100：

| 事件 | 现金 | 持仓 | 权益 |
| --- | --- | --- | --- |
| 开仓 | 950 | 数量 1、均价 100、保证金 50 | 950 + 50 = 1000 |
| 标记价 110 | 950 | 保证金 50、浮盈 10 | 950 + 50 + 10 = 1010 |
| 全部平仓 @ 110 | 950 + 50 + 10 = 1010 | 删除 | 1010 |

空头对称：2 倍开空 1 个、价格 100，保证金 50；标记价 90 时浮盈 10，权益 1010；平仓 @ 90 退回 50 + 10 = 60，现金 1010。

## 7. 强平

### 7.1 强平价

维持保证金率 `m = 0.005`，与 `SizingInput.DEFAULT_MAINTENANCE_MARGIN_RATE` 同值：

- 多头：`强平价 = 开仓均价 × (1 − 1/L + m)`；
- 空头：`强平价 = 开仓均价 × (1 + 1/L − m)`。

1 倍多头不在强平范围内：引擎在 `matching.liquidation_price` 里对所有保证金持仓都计算并写入 `liquidation_price`（1 倍多头为 `开仓均价 × (1 − 1 + 0.5%) = 开仓均价 × 0.5%`），但 `liquidation.participates_in_liquidation` 明确把 1 倍多头排除在扫描之外；持仓接口（`PaperPositionViewService`）对 1 倍多头返回 `null`，不展示这一列。1 倍空头参与强平：`1 + 1 − 0.005 = 1.995` 倍开仓价，价格接近翻倍时亏掉几乎全部保证金。加仓时按新均价重算；部分平仓不改变均价与杠杆，强平价不变。

### 7.2 触发

引擎主循环在**每轮订单处理完之后**执行一次强平扫描，用单调时钟节流：默认每 5 秒最多一次，环境变量 `LIQUIDATION_SCAN_SEC` 可调整（非法值回落 5 秒并记警告）。扫描范围是 `accounts.mode = 'PAPER'` 的账户里「`leverage > 1` 或 `direction = 'SHORT'`」、`liquidation_price` 不为空且 `quantity > 0` 的持仓（`db.list_liquidation_candidates`）；实盘账户的真实持仓不参与。每一轮取该标的 `open_time` 最新的一根已收盘 K 线：

- 多头：K 线最低价 `low <= 强平价` 即触发；
- 空头：K 线最高价 `high >= 强平价` 即触发。

代码在 `main.py`（`_liquidation_scan_interval`、`_maybe_run_liquidation_scan`）与 `liquidation.py`（`participates_in_liquidation`、`liquidation_triggered`）。

取价口径与限价单触发同源：沿用 `db.load_latest_candle_close` 的 `ORDER BY open_time DESC, as_of DESC LIMIT 1`，新增 `db.load_latest_candle_high_low` 返回开高低收；不加周期过滤，不引入新的标记价口径。C32 的两套标记价统一不在本批。

### 7.3 执行

在同一事务内完成：

1. 锁定账户与持仓行；
2. 以强平价作为成交价，创建一笔 `orderSource = LIQUIDATION`、`positionEffect = CLOSE` 的订单，并直接置为 `FILLED`；
3. 写入一笔成交，带方向、开平、杠杆；
4. 计算强平价处的盈亏并按 `apply_close` 的公式退回现金：`退回 = 有效保证金 + 强平价处盈亏`（实现不额外 `max(0, …)`；按 §7.1 的公式该值约为名义的 0.5%，为正），退回金额同时写入订单 `margin` 列；
5. 删除持仓行。

强平不收强平费。按 7.1 的公式，强平价处亏损约为保证金的 `1 − m × L`，剩余保证金约为 `m × N`（名义的 0.5%），不会为负；如果以后引入滑点或全仓，这个结论要重算。`refund` 实际取「成交后现金 − 成交前现金」，包含退回保证金与强平价处的盈亏。

强平订单的字段：

- `mode = PAPER`；
- 多头平仓 `side = SELL`，空头平仓 `side = BUY`；
- `direction` 取持仓方向，`positionEffect = CLOSE`；
- `leverage` 取持仓杠杆；**`margin` 写入的是「退回现金的金额」**（成交后现金 − 成交前现金，`liquidation.py` 的 `refund` 经 `db.set_order_margin` 落库），即强平订单上这一列表示退回的保证金，与普通开仓单「本单占用的保证金」含义不同；
- `strategy_id`、`allocation_id` 从持仓复制，保证统计与归因不丢；
- `auto_executed = false`；
- `client_order_id` 形如 `liq:{positionId}:{K 线 open_time 的毫秒时间戳}`，靠 `orders.client_order_id` 唯一约束保证同一持仓同一根 K 线只强平一次；持仓删除后扫描自然不再命中。`db.insert_liquidation_order` 插入冲突时返回 `None`，调用方回滚并跳过。

每个持仓一个独立事务：扫描循环逐个候选执行，单个持仓失败只回滚该持仓的事务并记日志，不影响其它持仓（`run_liquidation_scan`）。

强平是风险降低动作，不经过熔断、冻结、限额矩阵和保证金预检；这些闸门只拦开仓。

### 7.4 提醒

| 事件类型 | 级别 | 生产者 | 触发条件 | 去重键 |
| --- | --- | --- | --- | --- |
| `POSITION_LIQUIDATED` | CRITICAL | Java `OrderAlertPoller` | 轮询到 `status = FILLED` 且 `order_source = LIQUIDATION` 的订单 | `liquidation:{orderId}` |
| `MARGIN_WARNING` | WARN | Java `PositionRiskMonitor` | `mode = PAPER` 的持仓满足 `leverage > 1` 或 `direction = SHORT`，且不利变动达到强平变动的 80% | `margin-warning:{accountId}:{instrumentId}:{direction}` |

`MARGIN_WARNING` 的阈值沿用现有 `PositionRiskMonitor.LIQUIDATION_BUFFER_RATIO = 0.8`：多头不利变动 `(均价 − 现价) / 均价`，空头 `(现价 − 均价) / 均价`，强平变动为 `1/L − 0.5%`；不利变动 ≥ 强平变动 × 80% 时告警，条件消失后清除去重状态，可再次告警。去重键在进程内缓存，scope 为 `margin-warning:{方向}`，同一标的多空并存时各自独立；持仓清零后按「标的 + 方向」清理。LIVE 账户不产生 `MARGIN_WARNING`，仍走原有的 `RISK_LIMIT_BREACH` 强平缓冲告警。

`MARGIN_WARNING` 使用 Java 现有的 `AccountValuationService.latestClose`（5m/15m/1h/4h/1d 中 `open_time` 最新的一根收盘价）做近似判断；强平价优先读持仓的 `liquidation_price` 列，为空时按 §7.1 公式现算。引擎强平用同一根最新 K 线的最高价 / 最低价。两者最多差一根 K 线的时点，属于已知限制，不在本批统一。

`POSITION_LIQUIDATED` 正文（`OrderAlertPoller.publishLiquidation`）：「做多/做空，杠杆 N 倍，强平价 P，数量 Q，退回保证金 M」；`payload` 为 `orderId`、`accountId`、`instrumentId`、`direction`、`leverage`、`liquidationPrice`、`fillPrice`、`quantity`、`returnedMargin`（其中 `liquidationPrice` / `fillPrice` 都取订单价，`returnedMargin` 取订单 `margin` 列）。`MARGIN_WARNING` 正文（`PositionRiskMonitor.checkMarginWarning`）：「标的 X（做多/做空，杠杆 N 倍）现价 P，强平价 L，剩余缓冲 B%，请减仓或追加保证金」；`payload` 为 `accountId`、`instrumentId`、`direction`、`leverage`、`markPrice`、`liquidationPrice`、`adversePct`、`thresholdPct`。两者的中文文案与事件类型映射在 `AlertTexts`（`eventTypeZh`、`directionZh`）。

止损、止盈仍只告警不自动平仓；`SL_TP_TRIGGERED` 的语义不变。

## 8. 策略计划链路

### 8.1 计划执行

计划 `input` 里已经有 `side`（`LONG` / `SHORT`）与 `leverage`（仓位计算默认 2）。执行时：

- `direction = input.side`；
- `positionEffect = OPEN`；
- `leverage = input.leverage`（缺失时按 2）；
- `side` 按 5.1 映射：`LONG` → `BUY`，`SHORT` → `SELL`；
- 订单 `orderSource = PLAN`。

空头计划不再被映射成一笔普通的 SELL 减仓单，而是真正开出空头持仓。

### 8.2 B22 反向信号只平不开

本交易份额（`trade_task_id` 相等，NULL 安全）在同一资金桶、同一标的已有反向持仓时：

- 不新开仓、不自动反手；只取本交易自己的反向份额，不把其他交易份额计入；
- 以「计划数量与本交易反向份额数量取小」创建一笔 `positionEffect = CLOSE` 的平仓单，方向取现有持仓方向；平仓数量不超过该份额数量；
- 平仓单通过内部按份额平仓入口创建（`PaperPositionService.closePositionShare`，订单落库即带该份额的桶与 `trade_task_id`），**订单来源是 `MANUAL`**（走 `PaperService.createCloseOrder` 的直接下单入口，不是 `PLAN`）；旧的 B22 说明里「计划单来源 PLAN」不适用于这笔反向平仓单，其来源由平仓链路决定；
- 如果信号链路已经为本交易同方向同资金桶挂了一笔待成交的平仓单（`PositionPlanService.pendingCloseOrder`，订单的桶与 `trade_task_id` 都与计划 NULL 安全相等；`side = SELL` 且 `position_effect` 为空也算平多），直接复用那笔，不重复下单；
- 自动执行遇到反向持仓时不做预检、不受熔断与冷静期拦截，直接走 `PositionPlanService.autoExecute` → `doExecute` 的只平仓分支；
- 计划标记为 `EXECUTED`，在 `execution_note` 写入说明，例如「反向信号：仅平仓 X，不开新仓」；
- 计划数量大于本交易反向份额数量时，超出部分不开仓；计划数量小于份额数量时，只平计划数量，剩余份额保留。

「取小」是本设计对 B22 的落地解释：需求只写了「默认只平不开」，没有规定平多少；取小可以保持信号的数量语义，也避免一个小反向信号平掉整个大仓位。若产品要求反向信号平掉全部持仓，只需改这一处。

### 8.3 预检与拒单

- 计划执行前的预检按 `OPEN` / `CLOSE` 走对应分支：开仓走完整限额评估，平仓放行；
- 空头开仓不再因为「SELL 且数量不超过持有多头」被当作减仓；
- 计划单被引擎拒绝时，`PositionPlanReconciler` 仍按现有逻辑回退为待执行，`execution_note` 记录原因；
- 计划单的 `direction` / `positionEffect` / `leverage` 必须随 `CreateOrderRequest` 传入，不能只作为风控上下文。

## 9. 数据模型与迁移

### 9.1 新增列

| 表 | 列 | 类型 | 空值 | 说明 |
| --- | --- | --- | --- | --- |
| `orders` | `direction` | `VARCHAR(8)` | 否，默认 `'LONG'` | `LONG` / `SHORT` |
| `orders` | `position_effect` | `VARCHAR(8)` | 是 | `OPEN` / `CLOSE`；`NULL` 表示旧订单或调用方未传，引擎按「买入开多、卖出平多」推断 |
| `orders` | `leverage` | `INTEGER` | 否，默认 `1` | 1 到 10 |
| `orders` | `margin` | `NUMERIC(36,18)` | 是 | 订单对应保证金；`NULL` 表示未成交或平仓单 |
| `orders` | `order_source` | `VARCHAR(16)` | 否，默认 `'MANUAL'` | `MANUAL` / `PLAN` / `LIQUIDATION` |
| `positions` | `direction` | `VARCHAR(8)` | 否，默认 `'LONG'` | `LONG` / `SHORT` |
| `positions` | `leverage` | `INTEGER` | 否，默认 `1` | 1 到 10 |
| `positions` | `margin` | `NUMERIC(36,18)` | 否，默认 `0` | 当前占用保证金 |
| `positions` | `liquidation_price` | `NUMERIC(36,18)` | 是 | 强平价；引擎对所有保证金持仓写入，1 倍多头不参与强平、持仓接口返回 `null` |
| `positions` | `trade_task_id` | `BIGINT` | 是 | V66（第 17 轮）：`REFERENCES trade_tasks(id) ON DELETE SET NULL`；`NULL` = 归属未定，不回填 |
| `fills` | `direction` | `VARCHAR(8)` | 是 | 成交方向；历史成交为 `NULL` |
| `fills` | `position_effect` | `VARCHAR(8)` | 是 | 开 / 平；历史成交为 `NULL` |
| `fills` | `leverage` | `INTEGER` | 是 | 成交杠杆；历史成交为 `NULL` |

`orders.position_effect` 与 `orders.margin` 允许 `NULL`，是为了让旧订单与未传新字段的调用方在引擎侧仍有明确的「未提供」状态，可安全按 5.2 推断；新订单由 Java 显式写入 `direction` / `positionEffect` / `leverage` / `orderSource`，`margin` 由引擎在开仓成交时写入。`fills` 的三列对历史成交保持 `NULL`，只有新成交写入值。

检查约束：

- `orders.direction IN ('LONG','SHORT')`；
- `orders.position_effect IS NULL OR position_effect IN ('OPEN','CLOSE')`；
- `orders.leverage BETWEEN 1 AND 10`；
- `orders.margin IS NULL OR margin >= 0`；
- `positions.margin >= 0`（非空）；
- `orders.order_source IN ('MANUAL','PLAN','LIQUIDATION')`；
- `positions.direction` / `positions.leverage` / `positions.margin` 的检查同上。

`fills` 的三个新列**没有 CHECK 约束**，且都可空（V58 只对 `orders` 与 `fills` 加列，检查约束只加在 `orders` 与 `positions` 上）；历史成交为 `NULL`，新成交写值。

### 9.2 存量回填

| 表 | 回填规则 |
| --- | --- |
| `orders` | `direction = 'LONG'`、`leverage = 1`、`order_source` 由列默认值覆盖（`MANUAL`），其中 `auto_executed = TRUE` 的历史自动执行单改为 `PLAN`；`position_effect` 与 `margin` 保持 `NULL`，由引擎按 5.2 推断（`BUY` = 开多、`SELL` = 平多），不强行回填，以免给历史平仓单编造保证金 |
| `positions` | `direction = 'LONG'`、`leverage = 1` 由列默认值覆盖；`margin = GREATEST(quantity, 0) × avg_price`（V59 唯一的回填语句）；`liquidation_price` 保持 `NULL`（新列可空，不回填，等引擎下次写入）；V66 的 `trade_task_id` 保持 `NULL`（归属未定），不回填 |
| `fills` | 不回填，`direction` / `position_effect` / `leverage` 保持 `NULL`，表示迁移前写入的历史成交 |

历史 `SELL` 订单在现货口径下只可能是平仓或试图平仓，引擎按 `CLOSE` 推断与历史语义一致；历史 `BUY` 都是开多。生产库模拟盘持仓目前全是 A 股多头，持仓回填安全。

迁移执行后建议补一条只读核对：`orders` 中 `position_effect IS NULL` 的行应全部早于本批次上线时间；`positions` 中 `margin = 0` 且 `quantity > 0` 的行应为 0。

### 9.3 索引与唯一性

V58 / V59 **不新增任何索引**（只加列、回填、加检查约束，没有 `CREATE INDEX`）；V66 仅新增普通索引 `ix_positions_trade_task (trade_task_id)`，同样不新增唯一约束。逻辑唯一性仍由执行引擎单线程认领订单（`FOR UPDATE SKIP LOCKED`）并按五键「先查后写」保证，V49 已移除的 `(account_id, instrument_id)` 唯一约束本批不恢复。

### 9.4 迁移编号与顺序

- 本批次从 `V58` 起；`V56`、`V57` 已被账户费率与标的交易规则使用。
- `V55` 属于另一条线（`instruments.tick_size`）；Flyway 没有开启乱序执行，`V58` 不得先于 `V55` 进入任何数据库。
- 带迁移的改动只用 Testcontainers 或一次性测试库验证，不直接对运行中的本机实例执行。

### 9.5 兼容未迁移的数据库

撮合引擎启动后、处理 PAPER 订单前探测 V58/V59 的列是否存在（`engine._probe_margin_schema` → `db.margin_schema_ready`，按 `information_schema.columns` 检查 `_MARGIN_SCHEMA_COLUMNS` 中的 10 个列：`orders` 五个、`positions` 四个、`fills.direction`）：

- 不存在：走改动前的现货路径（`matching.apply_buy` / `apply_sell`，资金不足返回 `insufficient cash`），`claim_one` 使用的 `_ORDER_COLUMNS` 也不含新列，因此未迁移的库上引擎仍可正常撮合旧订单；
- 存在：走保证金路径（`matching.apply_open` / `apply_close`）。
- 探测结果按进程缓存：确认就绪后一直有效；未就绪时每 60 秒重查一次。后端完成迁移后引擎无需重启即可切换到保证金路径。
- 探测本身抛异常时按「未就绪」处理，同样 60 秒后重试，不会让引擎退出。
- V66（第 18 轮）：带非空 `trade_task_id` 的 PAPER 成交在落持仓前必须确认 `positions.trade_task_id` 可写；`load_account_position` / `load_margin_position` / `apply_fill` / `apply_margin_fill` / `insert_liquidation_order` 在第一条语句前经 `_require_trade_scope_schema` 校验，未确认（确认不存在、缓存假阴性、探测异常）即抛 `TradeScopeSchemaNotReady`，`engine._process_paper_order` 捕获后回滚、按订单限频记 WARNING 并返回，订单保持 `NEW` 等待重试。`load_order_trade_task_id` 在 `orders.trade_task_id` 存在时始终读出真实归属，列确认不存在才返回 `None`，探测异常抛 `TradeScopeSchemaNotReady`。`claim_one` 仅在缓存未确认就绪时绕过 60 秒 TTL 新鲜探测：确认 `positions.trade_task_id` 不存在而 `orders.trade_task_id` 存在时，认领 SQL 追加 `AND (o.mode <> 'PAPER' OR o.trade_task_id IS NULL)`，带归属 PAPER 订单保持 `NEW`，不带归属 PAPER 订单与 LIVE 订单照常认领；探测异常抛 `TradeScopeSchemaNotReady` 交主循环外层记日志、等待 `CLAIM_POLL_SEC`、重连后重试；V66 确认就绪后认领不加谓词。不带交易归属的旧式路径在 V66 确认不存在时保持旧四键兼容；LIVE 路径未改；`list_liquidation_candidates` 在缓存未确认时新鲜确认，确认不存在按 NULL 归属扫描旧式持仓、探测异常抛出并由 `run_liquidation_scan` 既有 `except` 回滚跳过本轮。后端与执行引擎应同批升级，详见 §12.3。

### 9.6 跨语言契约测试

`PaperMarginEngineContractTest` 用 Testcontainers 起临时 PostgreSQL，用 Flyway Java API 把 `classpath:db/migration` 迁到最新（同时验证 V58/V59 能在全新库干净执行），再把 `PG_DSN` 指向该库，以 `runtime/python` 为工作目录运行 `tests/test_execution_margin_integration.py` 与 `tests/test_execution_liquidation_integration.py`，保证引擎 SQL 与迁移出的表结构对得上（开仓 / 平仓记账与强平扫描）。解释器默认取仓库内的 `runtime/python/.venv/bin/python`；仓库另外检出一份、里面没有虚拟环境时，可用环境变量 `PAPER_ENGINE_PYTHON` 指向任意一个装好依赖的解释器。解释器不存在或不可执行时，该测试按 JUnit 假设跳过（skip），不算通过。没有 Docker 时起不了临时库，Docker 是后端整段测试的前置条件（见 `README.md` 的「统一检查脚本」）。

## 10. 接口影响

接口字段级契约见 [API 文档](../api/2026-12-11-paper-margin-short-leverage-api.md)，这里只列影响面：

| 接口 | 变化 |
| --- | --- |
| `POST /api/v1/paper/orders` | 请求增加可选的 `direction`、`positionEffect`、`leverage`；响应增加 `direction`、`positionEffect`、`leverage`、`margin`、`orderSource` |
| `POST /api/v1/paper/accounts/{publicId}/positions/{instrumentId}/close` | 请求增加可选的 `direction`（缺省 `LONG`）、`allocationPublicId` 与 V66 起追加的 `positionId`（多候选时精确消歧）；响应沿用订单响应 |
| `GET /api/v1/paper/accounts/{publicId}` | `positions[]` 增加 `leverage`、`margin`、`liquidationPrice`、`marginReturnPct`、`allocationPublicId`，V66 起再追加 `positionId`、`tradeTaskPublicId`、`tradeTaskName`，`side` 改为取自持仓方向；浮动盈亏按方向计算；响应末尾增加 `marginTrading` 布尔（PAPER + CRYPTO 为 true） |
| `GET /api/v1/paper/orders?accountPublicId=` | 订单项增加上述新字段 |
| `GET /api/v1/trade-tasks/{publicId}/positions` | 复用同一 `PositionResponse`，字段同步；V66 起只返回本交易归属的份额行 |
| `DELETE /api/v1/paper/accounts/{publicId}/positions/{instrumentId}` | 增加可选查询参数 `direction`（缺省 `LONG`）、`allocationPublicId` 与 V66 起追加的 `positionId`，定位规则与平仓一致 |

现有路径不变，不新增端点。当前代码没有独立的「持仓列表 / 详情」端点，持仓列表来自账户详情的 `positions[]`，交易任务持仓来自 `GET /api/v1/trade-tasks/{publicId}/positions`。

## 11. 前端影响

- 下单表单从「买入 / 卖出」改为方向 + 杠杆两个控件：做多 / 开空（`paper-direction`）与杠杆下拉（`paper-leverage`），提交时映射到 `direction` + `positionEffect` + `side`，并带 `leverage`。平仓走独立的平仓接口，不在下单表单里选。
- 控件只在账户详情返回 `marginTrading === true` 且下单环境为模拟（PAPER）时显示；A 股账户 `marginTrading = false`，只显示原来的买入 / 卖出，杠杆固定 1。
- 手工下单默认 1 倍，杠杆下拉提供 1、2、3、5、10 五档（`positionMath.ts` 的 `LEVERAGE_OPTIONS` / `DEFAULT_LEVERAGE`）；接口接受 1 到 10 的任意整数。
- 持仓面板增加杠杆、保证金、强平价、保证金收益率四列（任一持仓带新字段才显示）；方向继续用 `LONG` / `SHORT` 标签。
- 同一标的多行时，行 key 与 `data-testid` 带上方向；V66 起持仓带 `positionId` 时 `positionRowKey` 优先产出 `{instrumentId}-{LONG|SHORT}-pos-{positionId}`（`positionId` 缺失时回退旧的 `{instrumentId}-{LONG|SHORT}` 或 `{instrumentId}-{LONG|SHORT}-{allocationPublicId}`），行、操作按钮与归属副标题的 `data-testid` 分别以 `live-position-`、`position-close-`、`position-force-delete-`、`live-position-owner-` 为前缀；同标的同方向同桶多行显示归属交易名（无交易名为 publicId，无归属显示「未归属」，`positionOwnerLabel`，旧后端三个字段都没有时不显示）。
- 平仓弹窗标题仍是「平仓」（不按方向改名），预计回收金额按「数量 × 成交价」展示，并同时给出方向感知的本次盈亏；提交时通过 `closePositionBodyFor` 传该行的方向与 `allocationPublicId`，V66 起持仓带 `positionId` 时一并提交；强制删除通过 `forceDeletePositionQuery` 同样附带 `positionId`。
- 提醒中心事件类型增加 `POSITION_LIQUIDATED`、`MARGIN_WARNING`；拒单原因增加 `insufficient margin`、`position leverage mismatch`、`short not supported`、`invalid leverage`、`side does not match direction`。
- 旧后端不返回新字段时前端降级：`leverage` 缺失按 1，`margin` 缺失显示「—」（不按 `avgPrice × quantity` 伪造），`liquidationPrice` / `marginReturnPct` 缺失显示「—」，`side` 缺失按 `LONG`；`orderSource` 目前在 `Order` 类型上可选、订单列表不展示这一列，缺失不影响界面。

## 12. 顺带修正

### 12.1 6 处单条持仓查询

以下查询原来按「账户加标的」取单条持仓，多桶同标的或多空并存时会取错，或在多行时抛 `IncorrectResultSizeDataAccessException`。现状：

| # | 位置 | 实际处理 |
| --- | --- | --- |
| 1 | `PaperService.requireCloseTarget` / `resolveCloseTarget`（人工平仓、强制删除与通用下单 CLOSE 共用） | 传了 `positionId` 时取该行并校验属于本账户、数量 > 0（404）及标的 / 方向 / 给定桶一致（400）；未指定时用 `PositionRepository.findByAccountIdAndInstrumentIdAndDirection` 取同方向全部行，再按数量 > 0 与可选资金桶过滤；0 行 404、多行 409「该标的该方向存在多笔持仓（分属不同交易或归属未定），请指定持仓 positionId」 |
| 2 | `PaperService.enforceRiskLimits`（LIVE 单标的持仓限额） | 改用 `findAllByAccountIdAndInstrumentIdAndAllocationIdIsNullAndDirection(…, LONG)` 汇总默认桶多头；LIVE 仅现货多头，语义不变 |
| 3 | `FrozenAccountOrderOpeningGate.blockReason` | 减仓判定改用 `OrderDirection.reducing`；旧式请求的持有量取 `findAllByAccountIdAndInstrumentId` 的多头合计，不再要求单行 |
| 4 | `KillSwitchOrderOpeningGate.blockReason` | 同上 |
| 5 | `OrderRiskEvaluator.isReducing` | 同上（`OrderDirection.heldLongQuantity`） |
| 6 | `PositionPlanService.tagPosition` | 按计划资金桶与计划方向用 `findAllByAccountIdAndInstrumentIdAndAllocationIdIsNullAndDirection` / `…AndAllocationIdAndDirection` 取多行，再按计划 `trade_task_id` 过滤；同桶同交易多行记日志并跳过 |

`PositionRepository.findByAccountIdAndInstrumentId` **已删除**，仓储不再提供只按账户 + 标的返回单个 `Optional` 的方法，也不提供按 4 键取单条的 `Optional`；需要多行时用 `findAllByAccountIdAndInstrumentId`，按方向 / 桶取多行用 `findAll…`，交易份额行用 `findByAccountIdAndInstrumentIdAndTradeTaskIdOrderByIdAsc`。

强制删除持仓接口（`DELETE /api/v1/paper/accounts/{publicId}/positions/{instrumentId}`）支持三个可选查询参数：`direction`（缺省 `LONG`）、`allocationPublicId` 与 V66 起追加的 `positionId`；定位规则与平仓完全一致（`PaperService.requireCloseTarget`），指定 `positionId` 时只删该行（不存在 / 非本账户 / 数量 0 为 404，标的 / 方向 / 桶不一致为 400），未指定时唯一候选可用、0 行 404、多行 409。

### 12.2 先进先出盈亏

`ClosedTradeCalculator` 原来按标的维护「BUY 入队、SELL 平仓」的多头 FIFO，已改为方向感知：

- 按「标的、方向」各自维护手数队列；
- `OPEN` 按方向入队，`CLOSE` 消耗同方向最早的手数；
- 多头盈亏 `(平仓价 − 开仓价) × 数量`，空头 `(开仓价 − 平仓价) × 数量`；
- 旧订单没有方向字段时按 `BUY` → `LONG` + `OPEN`、`SELL` → `LONG` + `CLOSE` 推断。

使用方：`PaperService.computeStats`、`RiskBreachDetector`、`StrategyLadderCheckService`、`StrategyLadderStatsService`、`TradeTaskQueryService`、`DailyReportJob`，以及 `StrategyAllocationService`（复用 `directionOf` / `positionEffectOf`）。它们都通过同一个计算器得到方向感知结果，不需要各自再写一套。

### 12.3 多空并存时的止损止盈与去重

- `PositionRiskMonitor.checkStopTakeProfit` 取最近一次 `EXECUTED` 计划时匹配计划 `input.side` 与持仓方向（`isLong` 优先读持仓 `direction` 列，为空再退回计划 `side`、最后按数量符号）；匹配不上不告警，避免空头持仓拿多头计划的止损。
- `PaperPositionViewService` 展示止损 / 止盈时同样按方向匹配计划（`latestExecutedPlanOfDirection`，经 `PositionPlanRepository.findExecutedCandidatesFor` 先按交易归属过滤后取最近 50 条，再按 `PositionPlanMatcher` 匹配；V66 起有归属行只取同一交易的计划，见本节「第 18 轮」）。
- `PositionRiskMonitor` 的去重键 `DedupKey` 为结构化 record `(accountId, instrumentId, positionId, scope, kind)`；止损止盈 scope 绑计划 publicId（换计划重新计数），`MARGIN_WARNING` scope 为 `margin-warning:{方向}`，多空并存各自独立、互不覆盖。
- 前端持仓行 key（`positionRowKey`）与平仓弹窗同样带方向与资金桶；V66 起带 `positionId` 时按 `-pos-{positionId}` 消歧，详见 §11。

#### 第 18 轮：止损止盈告警的计划归属与份额隔离

第 17 轮 V66 把 PAPER 持仓拆成交易归属份额后，`PositionRiskMonitor.checkStopTakeProfit`、`PositionTagReconciler` 与 `PaperPositionViewService.latestExecutedPlanOfDirection` 仍按账户 + 标的取最近 50 条 `EXECUTED` 计划、交给只比较方向和桶的 `PositionPlanMatcher`。第 18 轮按以下口径补齐：

- **先按归属过滤再 LIMIT。** 三处计划候选查询共用 `PositionPlanRepository.findExecutedCandidatesFor(repository, accountId, instrumentId, tradeTaskId)` 静态方法：`trade_task_id` 非空走 `findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc`，为空走 `findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc`，均在 SQL 内做 NULL 安全过滤后再按 `created_at DESC` 取前 50 条（固定 `PageRequest.of(0, 50)`）；旧的全局方法 `findByAccountIdAndInstrumentIdAndStatusOrderByCreatedAtDesc` 已删除。不新增迁移和索引（沿用 V51 `ix_position_plans_trade_task`、V30 `idx_position_plans_account`）。`PositionPlanMatcher.latestFor` 另做运行时归属防御：持仓与计划的 `trade_task_id` 必须相等（NULL 安全），方向一致、优先同桶的既有规则不变。
- **有归属与无归属的计划匹配。** 有归属持仓只匹配同一交易的计划；无归属旧持仓（`trade_task_id IS NULL`）只匹配同样无交易归属的计划（手工计划或原交易已删除的计划），不借用任何交易计划。代价：升级前由交易开出、升级后仍为 `NULL` 的持仓不再从该交易计划获得止损止盈告警、详情止损止盈和标签补写；`position_tags` 不记录来源计划，但归属可由持仓的 `trade_task_id` 判定（第 19 轮更正）：标签对账对 `trade_task_id` 非空的持仓一律按本交易计划重算 `layer` / `period` / `risk_amount` / `risk_pct`——没有标签则新增，已有标签与重算结果一致则不写，不一致则原地更新同一行（保留 `id` 与 `created_at`，不新建第二行）；本交易没有可匹配的 `EXECUTED` 计划时不新写也不改写。对账不再只取第一页 200 行：候选持仓（`trade_task_id` 非空，或尚无标签）按 `id` 键集分页遍历，每页 200 行，沿主键键集扫描，标签存在性判断走 `position_tags.position_id` 唯一索引（小表时为每页一次的哈希子计划），不新增迁移。仅 `trade_task_id IS NULL` 的旧持仓无法判定归属，保留原标签、不猜测、不回填。
- **告警按持仓份额 × 计划隔离。** 进程内去重键 `DedupKey` 为 `(accountId, instrumentId, positionId, scope, kind)`，加入持仓行 id（份额身份），「换计划重新计数」「条件消失」「平仓清理」只作用于同一持仓份额，不再按账户 × 标的整组清除；持久事件键为 `sl-tp:<accountId>:<instrumentId>:<planPublicId>:<positionId>:<kind>`（第 19 轮起含持仓行 id：无归属旧持仓可共用同一份 `trade_task_id IS NULL` 的计划，键只含计划时不同持仓的告警会在 `AlertEventService` 被合并成一条），最坏长度 159 字符（`sl-tp:` 6 + 账户 id 最多 19 位 + 冒号 + 标的最长 64 + 冒号 + 计划 publicId 36 + 冒号 + 持仓 id 最多 19 位 + 冒号 + `TAKE_PROFIT` 11），小于 `alert_events.event_key` 的 160；持仓行没有 id（未持久化）时拒绝发布而不是落一把可能与别的持仓相同的键。payload 增加 `tradeTaskId`（取计划归属）、`positionId`，正文引用本交易计划。同一计划重复触发仍受原有静默窗口节流；`AlertEventService` 本身不改。
- **V66 未确认可写时的带归属成交。** 带非空 `trade_task_id` 的 PAPER 成交在落持仓前必须确认 V66（`positions.trade_task_id`）可写：`load_account_position` / `load_margin_position` / `apply_fill` / `apply_margin_fill` / `insert_liquidation_order` 在第一条语句之前经 `_require_trade_scope_schema` 校验，未确认（确认不存在、迁移前已缓存的 `ready=False` 假阴性、探测异常）即抛 `TradeScopeSchemaNotReady`，不写现金、持仓、成交；`engine._process_paper_order` 捕获后 `conn.rollback()`、按订单限频记一条 WARNING 并正常返回，订单保持 `NEW` 等待重试，确认可写后重试只写本交易份额。`load_order_trade_task_id` 只要 `orders.trade_task_id` 列存在就读出订单真实归属，列确认不存在才返回 `None`，探测异常时抛 `TradeScopeSchemaNotReady`。`claim_one` 仅在缓存未确认就绪时绕过 60 秒 TTL 立即做一次新鲜探测（`_fresh_trade_task_schema_columns`）：探测成功且确认 `positions.trade_task_id` 不存在而 `orders.trade_task_id` 存在时，认领 SQL 追加 `AND (o.mode <> 'PAPER' OR o.trade_task_id IS NULL)`，带归属的 PAPER 订单保持 `NEW`，不带归属的 PAPER 订单与 LIVE 订单照常认领；探测本身抛异常时 `claim_one` 抛 `TradeScopeSchemaNotReady`，由主循环外层处理（记日志、等待 `CLAIM_POLL_SEC`、重连后重试），并非静默跳过；V66 已确认就绪后认领 SQL 不加任何谓词。不带交易归属的旧式路径在 V66 确认不存在时保持旧四键兼容；LIVE 路径未改；`list_liquidation_candidates` 在缓存未确认时做新鲜确认，确认 `positions.trade_task_id` 不存在按 NULL 归属扫描旧式持仓，探测异常抛出并由 `run_liquidation_scan` 既有 `except` 回滚跳过本轮。后端与执行引擎应同批升级（后端未升级到 V66 时带归属的 PAPER 订单保持 `NEW` 等待，不会按旧口径成交）。

#### 第 19 轮：标签按本交易计划重算与告警事件键的持仓身份

- **有归属标签按本交易计划重算（可判定范围）。** 第 18 轮在读取归属前对已有标签直接跳过，导致同桶同方向多交易错写到有归属持仓上的旧标签永久保留；第 19 轮更正：`PositionTagReconciler` 对 `trade_task_id` 非空的持仓不再因已有标签跳过，一律经本交易作用域候选计划（`PositionPlanRepository.findExecutedCandidatesFor` + `PositionPlanMatcher.latestFor`）重算 `layer` / `period` / `risk_amount` / `risk_pct`。无标签时新增；已有标签与重算结果一致时幂等不写；不一致时原地更新同一行，保留 `id` 与 `created_at`，不新建第二行。本交易没有可匹配的 `EXECUTED` 计划时不新写、不改写、不借用其他交易计划。
- **对账遍历全部候选持仓。** 不再取无排序的第一页 200 行：`PositionRepository.findTagReconcileCandidatesAfter` 按 `id` 键集分页（每页 200 行）遍历 `trade_task_id` 非空或尚无标签的持仓，沿主键键集扫描，标签存在性判断走 `position_tags.position_id` 唯一索引（小表时为每页一次的哈希子计划），不新增迁移；一轮对账处理全部符合条件的持仓，再次对账幂等。
- **不可判定范围。** 仅 `trade_task_id IS NULL` 的旧持仓无法判定归属：无论已有标签还是未打标都不猜测、不回填，已有标签原样保留，未打标只匹配同样无归属的计划（无则不写）。
- **止损止盈事件键含持仓行 id。** 持久事件键改为 `sl-tp:<accountId>:<instrumentId>:<planPublicId>:<positionId>:<kind>`，最坏 159 字符（`sl-tp:` 6 + 账户 id 19 + 冒号 + 标的最长 64 + 冒号 + 计划 publicId 36 + 冒号 + 持仓 id 19 + 冒号 + `TAKE_PROFIT` 11），小于 `alert_events.event_key` 的 160；无归属旧持仓共用同一 NULL 计划时不同持仓不再被 `AlertEventService` 合并成一条；持仓行没有 id（未持久化）时拒绝发布并记 warn，不回退成不含持仓身份的旧键。`AlertEventService` 本身不改，同持仓同计划重复触发仍由进程内去重与静默窗口节流。

## 13. 验收口径

| AC | 内容 | 验证方式 |
| --- | --- | --- |
| AC-1 | 迁移为 `orders` / `positions` / `fills` 增加第 9.1 节的列；`positions.margin` 按 `GREATEST(quantity, 0) × avg_price` 回填，`orders.position_effect` 与 `fills` 三列不回填 | `PaperMarginEngineContractTest`（Testcontainers + Flyway 从空库迁到最新，证明迁移可干净执行）与 `test_execution_margin_integration.py`（迁移后的读写路径）。回填值本身没有独立 SQL 断言测试 |
| AC-2 | 1 倍做多的开仓、加仓、部分平仓、全部平仓，现金、持仓、成交与改动前逐笔一致；现有引擎测试断言不变并全过 | `runtime/python/tests/test_execution_matching.py`（旧 `apply_buy` / `apply_sell` 断言）与 `test_execution_margin.py`（杠杆 1 与现货逐笔相等） |
| AC-3 | 加密货币账户以 L 倍开多时现金只扣 `名义 / L`，持仓记录方向、杠杆、保证金、强平价；保证金不足返回 `insufficient margin` | `test_execution_margin.py`、`test_execution_margin_integration.py`、`PaperOrderSemanticsApiTest` 的 `explicitOpenInsufficientMargin_returns400` |
| AC-4 | 开空扣保证金并建立空头持仓；平空按「均价 − 平仓价」结算盈亏并退回保证金；浮动盈亏按方向计算 | `test_execution_margin.py`、`test_execution_margin_integration.py`、`PaperPositionDirectionApiTest`、`AccountValuationServiceTest` |
| AC-5 | 多头最低价 ≤ 强平价、空头最高价 ≥ 强平价时，引擎自动强平、退回剩余保证金；1 倍多头不被强平 | `test_execution_liquidation.py`（`test_long_triggers_when_low_at_or_below_liquidation_price`、`test_short_triggers_when_high_at_or_above_liquidation_price`、`test_participation_requires_leverage_above_one_or_short`）；`test_execution_liquidation_integration.py`（`test_long_2x_liquidated_at_liquidation_price`、`test_short_3x_liquidated_when_high_touches`、`test_leverage_1_long_is_never_liquidated`、`test_live_account_position_is_not_scanned`） |
| AC-6 | 订单带方向与开平；减仓只依据开平；平仓单通过熔断与冷静期，开仓单照常被拦 | `PaperOrderSemanticsApiTest`、`KillSwitchOrderOpeningGateTest`、`FrozenAccountOrderOpeningGateTest`、`PositionOrderRiskEvaluatorTest` |
| AC-7 | 空头计划开出空头持仓；同桶同标的已有反向持仓时只平不开，并在计划上留下说明 | `PositionPlanServiceTest`（`executeShortPlanCreatesSellShortOpenWithPlanLeverage`、`executeReverseSignalClosesOnlyAndStillExecutes`、`executeReverseSignalStillWorksWhenKilled`）、`PositionPlanLifecycleApiTest` |
| AC-8 | 权益、已用名义、敞口对多空与杠杆持仓计算正确；现金充足性用可用现金；2 倍权益硬顶仍生效 | `AccountValuationServiceTest`（`equityOf_twoXLongIsCashPlusMarginPlusUnrealized`、`equityOf_shortUsesReversedUnrealized`、`equityOf_legacyLongWithoutMarginMatchesOldFormula`）、`StrategyAllocationFeeRateTest` |
| AC-9 | 战绩、连亏检测、资金桶盈亏、交易任务对空头与杠杆持仓给出正确的已实现 / 浮动盈亏 | `ClosedTradeCalculatorTest`（`shortRoundTrip_pnlIsReversed`、`longAndShortLotsArePairedIndependently`、`legacyOrdersWithoutEffectKeepOldLongPairing`）、`StrategyAllocationFeeRateTest`（`shortRoundTrip_realizedPnlIsDirectionAware`、`shortPositionUnrealizedPnlIsDirectionAware`）；`PaperStatsTest` 仍覆盖战绩口径（无空头专用用例）；`TradeTaskQueryService` 复用同一计算器，当前没有空头专用测试（未运行） |
| AC-10 | 平仓接口可以指定方向、资金桶与 V66 起的 `positionId`；6 处查询按桶与方向定位，多桶同标的不再取错或报错；强制删除持仓支持 `direction` / `allocationPublicId` / `positionId`，多候选 409、`positionId` 只删该行 | `PaperPositionCleanupApiTest`、`PaperPositionDirectionApiTest`（`forceDeleteWithDirection_deletesOnlyThatRow`、`forceDeleteDefaultsToLong`、`forceDeleteWithPositionId_deletesOnlyThatShare`、`closeWithPositionId_closesOnlySpecifiedShare`） |
| AC-11 | 下单表单可选做多 / 开空并设置杠杆；持仓显示方向、杠杆、保证金、强平价、保证金收益率；可以平空 | `apps/web/tests/positionMath.test.ts`、`apps/web/tests/browser/paper-margin.e2e.mjs` |
| AC-12 | A 股账户开空或使用大于 1 的杠杆时，接口在下单前返回 400 中文提示；实盘订单收到 `SHORT` 或 `leverage > 1` 同样 400 | `PaperOrderSemanticsApiTest`（`cnStockShortOrLeverage_returns400WithChinese`、`liveShortOrLeverage_returns400WithChinese`） |
| AC-13 | 未迁移的库上引擎仍走现货路径，迁移完成后 60 秒内自动切到保证金路径 | `test_execution_margin.py`（`test_dispatch_not_ready_uses_spot_functions_and_no_new_columns`、`test_dispatch_ready_uses_margin_functions`、`test_not_ready_cache_reprobes_after_ttl_and_keeps_ready_forever`） |
| AC-14 | 引擎 SQL 与 Flyway 迁移出的表结构对得上 | `PaperMarginEngineContractTest` |
| AC-15 | 账户详情返回 `marginTrading`：`mode = PAPER` 且 `assetClass = CRYPTO` 为 true，A 股与实盘为 false | `PaperOrderSemanticsApiTest` 的 `marginTradingTrueOnlyForPaperCrypto` |
| AC-16 | 两类提醒：`MARGIN_WARNING` 按方向去重、1 倍多头不告警、LIVE 不发；`POSITION_LIQUIDATED` 只发一条、不再重复发 `ORDER_FILLED` | `PositionRiskMonitorTest`（`paperLongLeveragedPositionNearLiquidationPublishesMarginWarning`、`paperLeverageOneLongNeverPublishesMarginWarning`、`liveAccountNeverPublishesMarginWarningAndKeepsLiquidationBufferAlert` 等）；`OrderAlertPollerTest`（`liquidationOrderPublishesSinglePositionLiquidated`、`ordinaryFilledOrderStillPublishesOrderFilled` 等 4 个用例）已验收 |
| AC-17 | design、api、plan 与实现一致 | 本次文档对齐核对 |

1 倍做多的扣款、持仓与平仓现金变化与改动前逐笔一致，旧现货函数与旧测试保留；保证金路径下开仓资金不足统一返回 `insufficient margin`，旧路径保留 `insufficient cash`。这是 AC-2「现金与持仓逐笔一致」的一部分，不要求拒单原因码也相同。

## 14. 风险与已知限制

| 风险 / 限制 | 说明 | 缓解 |
| --- | --- | --- |
| 四项口径未确认 | P1 到 P4 的任何备选都会改变记账、强平或范围 | 实现已按默认假设落地；用户改选时先改文档再改代码，文档把默认值写成假设，不写成事实 |
| Java 与引擎必须一起升级 | 新引擎能处理旧订单；旧引擎不认识新字段，会把开空当卖出、把杠杆开多按全额现金处理 | 引擎自带未迁移兼容探测（§9.5），但旧引擎仍不认新字段；部署仍是停后端与引擎 → 迁移 → 同时启动，不做滚动升级 |
| 迁移顺序 | V58 不得先于 V55 进入任何库 | 只在 Testcontainers / 一次性测试库验证；目标库确认 V55 后再执行 |
| 唯一约束未定 | 本批没有新增索引或唯一约束，逻辑唯一靠引擎单线程「先查后写」 | 后续如查重通过再补部分唯一索引，需另立批次 |
| 强平无滑点 | 按强平价成交，极端跳空时结果偏乐观 | 本批接受；后续可加滑点与强平费 |
| 两套标记价未统一 | 强平用最新 K 线高低价，`MARGIN_WARNING` 用展示口径收盘价，最多差一根 K 线；`usedByLayer` / `usedByInstrument` 仍按标记价，桶预算 SQL 按开仓名义 | 本批接受；并入 C32 |
| 止损止盈仍不自动平仓 | 与既有产品口径一致 | 只有强平自动执行 |
| 全仓、资金费率、借币费、真实手续费未做 | 明确的范围外 | 后续单独批次 |

## 15. 修订记录

- 2026-12-11：新建。依据用户 2026-12-11 的决定（模拟盘真正支持做空和杠杆）编写；四项产品口径待用户确认。
- 2026-12-12：按已落地实现对齐：保证金舍入改为向下取整且杠杆 1 直取名义；V58 不回填 `position_effect`；1 倍多头引擎写强平价、接口返回 `null`；已用名义保留两套口径；补强平扫描节流、强平订单 `margin` 语义、手工下单默认 1 倍与五档、B22 落地方式、未迁移兼容、契约测试；§12 按实际仓储方法更新；强制删除持仓改为支持方向与资金桶参数；验收口径按测试类名重写。
- 2026-12-20（第 18 轮）：按第 17 轮已落地的 V66 持仓交易归属同步契约，并补齐第 18 轮交易作用域隔离：持仓定位改为 `PaperService.requireCloseTarget` 的 `positionId` 优先规则与多候选 409 中文提示；补充 `positionId` / `tradeTaskPublicId` / `tradeTaskName` 字段、行键 `-pos-{positionId}` 与归属标签、平仓弹窗 / 强删携带 `positionId`；补充止损止盈告警按持仓份额 × 计划隔离（`DedupKey` 含 `positionId`、`sl-tp:` 事件键含计划 publicId）、计划查询经 `PositionPlanRepository.findExecutedCandidatesFor` 按 `trade_task_id` 先过滤后 LIMIT 50、无归属旧持仓不借用交易计划；`claim_one` 在缓存未确认 V66 就绪时新鲜探测，确认 `positions.trade_task_id` 不存在而 `orders.trade_task_id` 存在时只让带归属的 PAPER 订单等待 `NEW`、探测异常交主循环重试；`load_order_trade_task_id` 在有列时读出真实归属、探测异常抛 `TradeScopeSchemaNotReady`；带归属成交经 `_require_trade_scope_schema` 校验、未确认时回滚等待；后端与执行引擎同批升级。
- 2026-12-20（第 19 轮）：标签对账对 `trade_task_id` 非空的持仓按本交易计划重算并原地纠正旧错标（保留原行 id / `created_at`），无归属旧持仓保留原标签、不猜测不回填；候选持仓按 `id` 键集分页遍历（每页 200 行）替代第一页 200 行，不新增迁移；止损止盈持久事件键加入持仓行 id（`sl-tp:<accountId>:<instrumentId>:<planPublicId>:<positionId>:<kind>`，最坏 159 字符，列宽 160），不同持仓共享同一 NULL 计划不再合并，无持仓 id 时拒绝发布。
