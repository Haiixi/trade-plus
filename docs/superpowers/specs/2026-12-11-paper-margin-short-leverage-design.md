# 模拟盘保证金、做空与杠杆设计

> 日期：2026-12-11
> 状态：规划稿。四项产品口径待用户确认，确认前不得按本文实施。
> 关联需求：风控需求 §6.3、§16.10；总清单 A12、B22
> 关联批次：`pir/2026-12-11-002-paper-short-leverage/`
> 关联文档：[API](../api/2026-12-11-paper-margin-short-leverage-api.md) · [实施计划](../plans/2026-12-11-paper-margin-short-leverage.md)

## 1. 背景与决策

需求 A12 的原文是「PAPER 不支持做空 / 杠杆」。风控需求 §6.3、§16.10 记录的模拟盘定位是现货口径：买入要全额现金，卖出必须有持仓，不能做空，手续费为 0。2026-12-08 的产品结论是模拟盘保留、合并，但继续沿用这一限制。

2026-12-11 用户决定让模拟盘**真正支持做空和杠杆**，推翻 2026-12-08 的产品结论。本设计把新口径落成可评审的目标模型；本批次只改 PAPER，LIVE 现货交易不在范围内。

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
| A2 | 杠杆范围 | 沿用 1 到 10 倍；仓位计算的默认杠杆是 2 倍；下单接口的 `leverage` 缺省 1，以兼容旧调用方；全部仓位名义合计不超过 2 倍权益的硬顶继续生效 |
| A3 | 止损止盈 | 止损、止盈仍然只告警不自动平仓；只有强平自动执行 |
| A4 | 强平用价 | 与限价单触发同源：取该标的 `open_time` 最新的一根已收盘 K 线，用它的最高价和最低价判断；不在本批统一 C32 的两套标记价 |
| A5 | 存量数据 | 1 倍多头与改动前完全一致；存量持仓回填为多头、1 倍、保证金等于持仓成本，不需要迁移语义 |
| A6 | 迁移编号 | 从 V58 起；V56、V57 已被账户费率与标的交易规则使用；V55 属于另一条线，V58 不得先于 V55 进入任何数据库 |

## 4. 统一保证金持仓模型

每个持仓一行，逻辑键是「账户、标的、资金桶、方向」：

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
| `liquidation_price` | 强平价；1 倍多头为 `NULL` |

数量不再用正负号表示方向。同一账户、同一标的、同一资金桶下，多头和空头各占一行；方向是独立字段。

### 4.1 1 倍做多与现货等价

1 倍多头必须与改动前逐笔一致：

- 开仓：名义 `q = 数量 × 价格`，杠杆 `L = 1`，保证金 `M = q`；现金扣 `M`，与现货买入扣全额成交额相同。
- 持仓：权益项为 `M + 浮动盈亏 = 数量 × 价格 + (标记价 − 均价) × 数量 = 数量 × 标记价`，与现货「数量 × 标记价」相同。
- 平仓：退回保证金 `M` 并结算盈亏 `(平仓价 − 均价) × 数量`；现金增加 `M + 盈亏 = 数量 × 平仓价`，与现货卖出相同。

因此 1 倍多头不需要单独的现货分支；存量持仓回填后自动落入同一模型。

### 4.2 逻辑唯一与数据库约束

- 引擎是成交、持仓、现金的唯一写入方，单线程认领订单（`db.claim_one` 的 `FOR UPDATE SKIP LOCKED`），按「先查后写」维护逻辑唯一。
- V49 已经删除了 `positions` 的 `(account_id, instrument_id)` 唯一约束，同账户同标的本就可以多行。本批不直接新增唯一约束，先建非唯一索引；实施时按第 9 节的查重 SQL 检查存量，确认没有重复后再决定是否补部分唯一索引。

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

这解决一个现存问题：`OrderDirection.reducing` 当前把「SELL 且数量不超过该账户该标的持有量」当作减仓；账户已有多头时，策略的空头计划会被映射成 SELL，于是被当成减仓放行，把多头卖掉。改为开平标记后，空头计划是 `SHORT` + `OPEN`，不会再被误判为减仓。

兼容旧订单时，没有 `positionEffect` 的行按 5.2 第 1 条推断：`BUY` 是开仓、`SELL` 是减仓。迁移会为所有历史行回填字段，正常不会走到推断分支。

### 5.4 杠杆

- 取值 1 到 10 的整数；非整数或越界返回 400。
- 下单接口缺省 1；仓位计算与计划沿用现有默认 2 倍；前端手工下单默认 2 倍，只提供 1、2、3、5 四档（需求 §4.3 的档位），接口本身接受 1 到 10 的任意整数。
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
- 保证金 `M = N / L`，按 18 位小数、`HALF_UP` 落库；中间计算保持高精度，不提前舍入；
- 可用现金小于 `M` 时拒单。保证金路径（V58/V59 就绪后）对所有开仓返回 `insufficient margin`；1 倍做多的扣款、持仓与平仓现金变化仍与旧现货逐笔一致，旧现货函数 `apply_buy` / `apply_sell` 与既有测试保留，供迁移未就绪的旧路径使用（该路径仍返回 `insufficient cash`）；
- 现金扣除 `M`；
- 同方向已有持仓时：数量相加、均价按加权平均、保证金相加；杠杆不同拒单 `position leverage mismatch`；强平价按新均价重算；
- 反方向没有持仓时新建一行；反方向已有持仓时按 P2 假设另起一行，不合并、不净额；
- A 股账户收到 `SHORT` 或 `L > 1` 时拒单 `short not supported`（接口层另有 400 文案）。

### 6.2 平仓

设平仓数量 `q`、平仓价 `p`、持仓数量 `H`、持仓保证金 `M`：

- 数量必须为正且不超过 `H`；数量超过持仓时保持旧拒单原因 `insufficient position`（持仓不足），旧引擎测试的断言不变；
- 多头盈亏 `pnl = (p − 均价) × q`；空头盈亏 `pnl = (均价 − p) × q`；
- 按比例退回保证金 `M × q / H`；
- 现金增加「退回保证金 + pnl」；
- 剩余保证金为 `M × (H − q) / H`；`q = H` 时删除持仓行；
- 平仓不改变均价和杠杆，因此强平价不变；
- 1 倍多头代入后现金增加 `q × p`，与改动前一致。

### 6.3 权益、已用名义与敞口

- **权益** = 现金 + Σ（持仓保证金 + 浮动盈亏）。多头浮动盈亏 = `(标记价 − 均价) × 数量`；空头 = `(均价 − 标记价) × 数量`。1 倍多头退化为 `现金 + 数量 × 标记价`，与改动前相同。
- **已用名义** = Σ（`quantity × avg_price`），按开仓名义计，不看方向、不看标记价。当前 `AccountValuationService.usedByLayer` / `usedByInstrument` 用标记价计算，与本口径不一致；本批统一为开仓名义，桶 SQL 的 `sum(quantity * avg_price)` 已经是这个口径。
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

1 倍多头不参与强平，`liquidation_price` 为 `NULL`。1 倍空头参与强平：`1 + 1 − 0.005 = 1.995` 倍开仓价，价格接近翻倍时亏掉几乎全部保证金。加仓时按新均价重算；部分平仓不改变均价与杠杆，强平价不变。

### 7.2 触发

引擎每轮循环扫描满足「`leverage > 1` 或 `direction = SHORT`」的持仓，取该标的 `open_time` 最新的一根已收盘 K 线：

- 多头：K 线最低价 `low <= 强平价` 即触发；
- 空头：K 线最高价 `high >= 强平价` 即触发。

取价口径与限价单触发同源：沿用 `db.load_latest_candle_close` 的 `ORDER BY open_time DESC, as_of DESC LIMIT 1`，新增一个返回开高低收的查询；不加周期过滤，不引入新的标记价口径。C32 的两套标记价统一不在本批。

### 7.3 执行

在同一事务内完成：

1. 锁定账户与持仓行；
2. 以强平价作为成交价，创建一笔 `orderSource = LIQUIDATION`、`positionEffect = CLOSE` 的订单，并直接置为 `FILLED`；
3. 写入一笔成交，带方向、开平、杠杆；
4. 计算强平价处的盈亏，`剩余保证金 = max(0, 保证金 + 强平价处盈亏)`，退回现金；
5. 删除持仓行。

强平不收强平费。按 7.1 的公式，强平价处亏损约为保证金的 `1 − m × L`，剩余保证金约为 `m × N`（名义的 0.5%），不会为负；如果以后引入滑点或全仓，这个结论要重算。

强平订单的字段：

- `mode = PAPER`；
- 多头平仓 `side = SELL`，空头平仓 `side = BUY`；
- `direction` 取持仓方向，`positionEffect = CLOSE`；
- `leverage`、`margin` 取持仓值；
- `strategy_id`、`allocation_id` 从持仓复制，保证统计与归因不丢；
- `auto_executed = false`；
- `client_order_id` 使用 `liq:{positionId}:{candleOpenTime}`，靠唯一约束保证同一持仓同一根 K 线只强平一次；持仓删除后扫描自然不再命中。

强平是风险降低动作，不经过熔断、冻结、限额矩阵和保证金预检；这些闸门只拦开仓。

### 7.4 提醒

| 事件类型 | 级别 | 生产者 | 触发条件 | 去重键 |
| --- | --- | --- | --- | --- |
| `POSITION_LIQUIDATED` | CRITICAL | Java `OrderAlertPoller` | 轮询到 `status = FILLED` 且 `order_source = LIQUIDATION` 的订单 | `liquidation:{orderId}` |
| `MARGIN_WARNING` | WARN | Java `PositionRiskMonitor` | PAPER 持仓满足 `leverage > 1` 或 `direction = SHORT`，且不利变动达到强平变动的 80% | `margin-warning:{accountId}:{instrumentId}:{direction}` |

`MARGIN_WARNING` 的阈值沿用现有 `PositionRiskMonitor.LIQUIDATION_BUFFER_RATIO = 0.8`：多头不利变动 `(均价 − 现价) / 均价`，空头 `(现价 − 均价) / 均价`，强平变动为 `1/L − 0.5%`；不利变动 ≥ 强平变动 × 80% 时告警，条件消失后清除去重状态，可再次告警。

`MARGIN_WARNING` 使用 Java 现有的 `AccountValuationService.latestClose`（5m/15m/1h/4h/1d 中 `open_time` 最新的一根收盘价）做近似判断；引擎强平用同一根最新 K 线的最高价 / 最低价。两者最多差一根 K 线的时点，属于已知限制，不在本批统一。

`POSITION_LIQUIDATED` 的正文示例：「标的 BTC-USDT（多头，杠杆 2 倍）已在强平价 50,500 被强平，成交价 50,500，数量 1，退回保证金 25 USDT」。`MARGIN_WARNING` 的正文示例：「标的 BTC-USDT（多头，杠杆 2 倍）现价 51,000，距强平价 50,500 只剩 1.0%，请减仓或追加保证金」。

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

同一资金桶、同一标的已有反向持仓时：

- 不新开仓、不自动反手；
- 以「计划数量与反向持仓数量取小」创建一笔 `positionEffect = CLOSE` 的平仓单，方向取现有持仓方向；平仓数量不超过持仓数量；
- 计划标记为 `EXECUTED`，在 `execution_note` 写入说明，例如「反向信号：仅平仓 X，不开新仓（B22）」；
- 计划数量大于反向持仓时，超出部分不开仓；计划数量小于持仓时，只平计划数量，剩余持仓保留。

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
| `positions` | `liquidation_price` | `NUMERIC(36,18)` | 是 | 1 倍多头为 `NULL` |
| `fills` | `direction` | `VARCHAR(8)` | 是 | 成交方向；历史成交为 `NULL` |
| `fills` | `position_effect` | `VARCHAR(8)` | 是 | 开 / 平；历史成交为 `NULL` |
| `fills` | `leverage` | `INTEGER` | 是 | 成交杠杆；历史成交为 `NULL` |

`orders.position_effect` 与 `orders.margin` 允许 `NULL`，是为了让旧订单与未传新字段的调用方在引擎侧仍有明确的「未提供」状态，可安全按 5.2 推断；新订单由 Java 显式写入 `direction` / `positionEffect` / `leverage` / `orderSource`，`margin` 由引擎在开仓成交时写入。`fills` 的三列对历史成交保持 `NULL`，只有新成交写入值。

检查约束：

- `direction IN ('LONG','SHORT')`；
- `position_effect IS NULL OR position_effect IN ('OPEN','CLOSE')`；
- `leverage BETWEEN 1 AND 10`；
- `margin IS NULL OR margin >= 0`（`positions.margin` 非空且 `>= 0`）；
- `order_source IN ('MANUAL','PLAN','LIQUIDATION')`。

### 9.2 存量回填

| 表 | 回填规则 |
| --- | --- |
| `orders` | `direction = 'LONG'`、`leverage = 1`、`order_source` 由列默认值覆盖（`MANUAL`），其中 `auto_executed = TRUE` 的历史自动执行单改为 `PLAN`；`position_effect` 与 `margin` 保持 `NULL`，由引擎按 5.2 推断（`BUY` = 开多、`SELL` = 平多），不强行回填，以免给历史平仓单编造保证金 |
| `positions` | `direction = 'LONG'`；`leverage = 1`；`margin = GREATEST(quantity, 0) × avg_price`；`liquidation_price = NULL` |
| `fills` | 不回填，`direction` / `position_effect` / `leverage` 保持 `NULL`，表示迁移前写入的历史成交 |

历史 `SELL` 订单在现货口径下只可能是平仓或试图平仓，引擎按 `CLOSE` 推断与历史语义一致；历史 `BUY` 都是开多。生产库模拟盘持仓目前全是 A 股多头，持仓回填安全。

迁移执行后建议补一条只读核对：`orders` 中 `position_effect IS NULL` 的行应全部早于本批次上线时间；`positions` 中 `margin = 0` 且 `quantity > 0` 的行应为 0。

### 9.3 索引与唯一性

- `orders (account_id, instrument_id, direction)`；
- `positions (account_id, instrument_id, direction)`；
- `positions (allocation_id, instrument_id, direction)`；
- 是否增加 `(account_id, instrument_id, COALESCE(allocation_id, 0), direction)` 的部分唯一索引，按实施时的查重结果决定：

```sql
SELECT account_id, instrument_id, COALESCE(allocation_id, 0) AS bucket, direction, count(*)
FROM positions
GROUP BY 1, 2, 3, 4
HAVING count(*) > 1;
```

有重复时先不建唯一约束，由引擎按单线程「先查后写」维护；没有重复再补。V49 已经移除了旧的 `(account_id, instrument_id)` 唯一约束，本批不恢复它。

### 9.4 迁移编号与顺序

- 本批次从 `V58` 起；`V56`、`V57` 已被账户费率与标的交易规则使用。
- `V55` 属于另一条线（`instruments.tick_size`）；Flyway 没有开启乱序执行，`V58` 不得先于 `V55` 进入任何数据库。
- 带迁移的改动只用 Testcontainers 或一次性测试库验证，不直接对运行中的本机实例执行。

## 10. 接口影响

接口字段级契约见 [API 文档](../api/2026-12-11-paper-margin-short-leverage-api.md)，这里只列影响面：

| 接口 | 变化 |
| --- | --- |
| `POST /api/v1/paper/orders` | 请求增加可选的 `direction`、`positionEffect`、`leverage`；响应增加 `direction`、`positionEffect`、`leverage`、`margin`、`orderSource` |
| `POST /api/v1/paper/accounts/{publicId}/positions/{instrumentId}/close` | 请求增加可选的 `direction`（缺省 `LONG`）与 `allocationPublicId`；响应沿用订单响应 |
| `GET /api/v1/paper/accounts/{publicId}` | `positions[]` 增加 `leverage`、`margin`、`liquidationPrice`，`side` 改为取自持仓方向；浮动盈亏按方向计算，并增加按保证金计算的收益率 |
| `GET /api/v1/paper/orders?accountPublicId=` | 订单项增加上述新字段 |
| `GET /api/v1/trade-tasks/{publicId}/positions` | 复用同一 `PositionResponse`，字段同步 |

现有路径不变，不新增端点。当前代码没有独立的「持仓列表 / 详情」端点，持仓列表来自账户详情的 `positions[]`，交易任务持仓来自 `GET /api/v1/trade-tasks/{publicId}/positions`。

## 11. 前端影响

- 下单表单从「买入 / 卖出」改为四个动作：开多、平多、开空、平空；提交时映射到 `direction` + `positionEffect` + `side`，并带 `leverage`。
- A 股账户只显示开多、平多，杠杆固定 1；选择开空或大于 1 的杠杆时前端先拦一道，后端仍是最终校验。
- 持仓面板增加杠杆、保证金、强平价、保证金收益率四列；方向继续用 `LONG` / `SHORT` 标签。
- 同一标的多行时，行 key 不能只用 `instrumentId`，要带上方向与资金桶；平仓按钮把方向与 `allocationPublicId` 传给平仓接口。
- 平仓弹窗按方向显示「平多 / 平空」，预计退回金额改为「按比例退回的保证金 + 本次盈亏」，不再用「数量 × 价格」。
- 提醒中心事件类型增加 `POSITION_LIQUIDATED`、`MARGIN_WARNING`；拒单原因增加 `insufficient margin`、`position leverage mismatch`、`short not supported`。
- 旧后端不返回新字段时前端要能降级：`leverage` 缺失按 1，`margin` 缺失按 `avgPrice × quantity`，`liquidationPrice` 缺失显示「—」，`side` 缺失按 `LONG`，`orderSource` 缺失按 `MANUAL`。

## 12. 顺带修正

### 12.1 6 处单条持仓查询

以下查询当前按「账户加标的」取单条持仓，多桶同标的或多空并存时会取错，或在多行时抛 `IncorrectResultSizeDataAccessException`：

| # | 位置 | 修正 |
| --- | --- | --- |
| 1 | `PaperPositionService.requirePosition`（平仓、强制删除） | 按账户、标的、资金桶、方向定位；平仓按请求方向，缺省 `LONG` |
| 2 | `PaperService.enforceRiskLimits`（LIVE 单标的持仓限额） | 按账户、标的、资金桶、方向定位；或改为汇总该标的全部方向与桶 |
| 3 | `FrozenAccountOrderOpeningGate.blockReason` | 减仓判定改用 `positionEffect`，不再查单条持仓 |
| 4 | `KillSwitchOrderOpeningGate.blockReason` | 同上 |
| 5 | `OrderRiskEvaluator.isReducing` | 减仓判定改用 `positionEffect`，不再查单条持仓 |
| 6 | `PositionPlanService.tagPosition` | 按计划资金桶与计划方向定位持仓行 |

`PositionRepository.findByAccountIdAndInstrumentId` 保留给确实只期望一行的兼容路径，但上述 6 处不再使用它。

### 12.2 先进先出盈亏

`ClosedTradeCalculator` 当前按标的维护「BUY 入队、SELL 平仓」的多头 FIFO。改为方向感知：

- 按「标的、方向」各自维护手数队列；
- `OPEN` 按方向入队，`CLOSE` 消耗同方向最早的手数；
- 多头盈亏 `(平仓价 − 开仓价) × 数量`，空头 `(开仓价 − 平仓价) × 数量`；
- 旧订单没有方向字段时按 `BUY` → `LONG` + `OPEN`、`SELL` → `LONG` + `CLOSE` 推断。

使用方共 5 处：`PaperService.computeStats`、`RiskBreachDetector`、`StrategyLadderCheckService`、`StrategyLadderStatsService`、`TradeTaskQueryService`。它们都通过同一个计算器得到方向感知结果，不需要各自再写一套。

### 12.3 多空并存时的止损止盈与去重

- `PositionRiskMonitor.checkStopTakeProfit` 取最近一次 `EXECUTED` 计划时，要匹配计划 `input.side` 与持仓方向；匹配不上不告警，避免空头持仓拿多头计划的止损。
- `PaperPositionViewService` 展示止损 / 止盈时同样按方向匹配计划。
- `PositionRiskMonitor` 的去重键当前只有「账户、标的、kind」，多空并存会互相覆盖；要加入方向（必要时加入资金桶）。
- 前端持仓行 key 与平仓弹窗同样要带方向与资金桶。

## 13. 验收口径

| AC | 内容 | 验证 |
| --- | --- | --- |
| AC-1 | 迁移为 `orders` / `positions` / `fills` 增加第 9.1 节的列并完成第 9.2 节回填；存量持仓是 `LONG`、1 倍、保证金等于持仓成本 | Testcontainers 迁移测试 + SQL 断言 |
| AC-2 | 1 倍做多的开仓、加仓、部分平仓、全部平仓，现金、持仓、成交与改动前逐笔一致；现有引擎测试断言不变并全过 | `runtime/python/tests/test_execution_*.py` |
| AC-3 | 加密货币账户以 L 倍开多时现金只扣 `名义 / L`，持仓记录方向、杠杆、保证金、强平价；保证金不足返回 `insufficient margin` | 引擎单测 + 接口测试 |
| AC-4 | 开空扣保证金并建立空头持仓；平空按「均价 − 平仓价」结算盈亏并退回保证金；浮动盈亏按方向计算 | 引擎单测 + 持仓接口测试 |
| AC-5 | 多头最低价 ≤ 强平价、空头最高价 ≥ 强平价时，引擎自动强平、退回剩余保证金并产生 `POSITION_LIQUIDATED`；1 倍多头不被强平 | 引擎测试 + 提醒测试 |
| AC-6 | 订单带方向与开平；减仓只依据开平；平仓单通过熔断与冷静期，开仓单照常被拦 | `PaperApiTest` 与闸门测试 |
| AC-7 | 空头计划开出空头持仓；同桶同标的已有反向持仓时只平不开，并在计划上留下说明 | 计划生命周期测试 |
| AC-8 | 权益、已用名义、敞口对多空与杠杆持仓计算正确；现金充足性用可用现金；2 倍权益硬顶仍生效 | 估值与仓位计算 Java 测试 |
| AC-9 | 战绩、连亏检测、资金桶盈亏、交易任务对空头与杠杆持仓给出正确的已实现 / 浮动盈亏 | 对应服务 Java 测试 |
| AC-10 | 平仓接口可以指定方向与资金桶；6 处查询按桶与方向定位，多桶同标的不再取错或报错 | `PaperPositionCleanupApiTest` 与多桶测试 |
| AC-11 | 下单表单可选开多、平多、开空、平空并设置杠杆；持仓显示方向、杠杆、保证金、强平价、保证金收益率；可以平空；强平提醒可读 | 前端单测、构建、浏览器脚本 |
| AC-12 | A 股账户开空或使用大于 1 的杠杆时，接口在下单前返回 400 中文提示 | `PaperApiTest` |
| AC-13 | 后端相关测试、引擎测试、前端单测与构建通过；design、api、plan 与实现一致 | 各验证命令与文档核对 |

1 倍做多的扣款、持仓与平仓现金变化与改动前逐笔一致，旧现货函数与旧测试保留；保证金路径下开仓资金不足统一返回 `insufficient margin`，旧路径保留 `insufficient cash`。这是 AC-2「现金与持仓逐笔一致」的一部分，不要求拒单原因码也相同。

## 14. 风险与已知限制

| 风险 / 限制 | 说明 | 缓解 |
| --- | --- | --- |
| 四项口径未确认 | P1 到 P4 的任何备选都会改变记账、强平或范围 | 确认前不派工；文档把默认值写成假设，不写成事实 |
| Java 与引擎必须一起升级 | 新引擎能处理旧订单；旧引擎不认识新字段，会把开空当卖出、把杠杆开多按全额现金处理 | 停后端与引擎 → 迁移 → 同时启动；不做滚动升级 |
| 迁移顺序 | V58 不得先于 V55 进入任何库 | 只在 Testcontainers / 一次性测试库验证；目标库确认 V55 后再执行 |
| 唯一约束未定 | 存量重复情况要到实施时才能查 | 先建非唯一索引；查重通过后再补部分唯一索引 |
| 强平无滑点 | 按强平价成交，极端跳空时结果偏乐观 | 本批接受；后续可加滑点与强平费 |
| 两套标记价未统一 | 强平用最新 K 线高低价，`MARGIN_WARNING` 用展示口径收盘价，最多差一根 K 线 | 本批接受；C32 不在范围 |
| 强制删除持仓接口未扩展 | 同标的多空并存时只按标的无法唯一定位 | 本批不扩展；同标的多行时返回 409，待主会话决定是否加方向 / 桶参数 |
| 止损止盈仍不自动平仓 | 与既有产品口径一致 | 只有强平自动执行 |
| 全仓、资金费率、借币费、真实手续费未做 | 明确的范围外 | 后续单独批次 |

## 15. 修订记录

- 2026-12-11：新建。依据用户 2026-12-11 的决定（模拟盘真正支持做空和杠杆）与 `pir/2026-12-11-002-paper-short-leverage/plan.md` 编写；四项产品口径待用户确认，本文状态为规划稿。
