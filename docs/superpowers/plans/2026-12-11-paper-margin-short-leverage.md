# 模拟盘保证金、做空与杠杆实施记录（2026-12-11 起，2026-12-12 更新）

> 设计：[2026-12-11-paper-margin-short-leverage-design.md](../specs/2026-12-11-paper-margin-short-leverage-design.md) · 接口：[2026-12-11-paper-margin-short-leverage-api.md](../api/2026-12-11-paper-margin-short-leverage-api.md)
> 分支：`features/261211-track-b-platform`（2026-12-12 并入 Track A / Track B 合并分支 `merge/track-ab-20261212`）
> 历史批次：`pir/2026-12-11-002-paper-short-leverage/`（PIR 目录仅作历史记录，不再更新；当前流程为主会话规划、子智能体实施、主会话评审）
> 需求：风控需求 §6.3、§16.10；总清单 A12、B22

本文原为实施前的分轮计划，现已按真实实施顺序改写为完成记录。**四项产品口径（保证金模式、多空并存、强平规则、适用范围）仍是待用户确认的规划假设**（设计 §3 的 P1 到 P4），实现按默认取值落地，不表示用户已确认：

| 编号 | 主题 | 规划假设（默认） | 备选 |
| --- | --- | --- | --- |
| P1 | 保证金模式 | 逐仓，每个持仓单独占用保证金与计算强平价 | 全仓；或两种都支持 |
| P2 | 多空并存 | 同桶同标的允许多空两行，各自记账与强平；反向信号只平不开（B22） | 单向持仓并自动反手 |
| P3 | 强平规则 | 按强平价成交、不收强平费、剩余保证金退回现金 | 收强平费；或只告警不强平 |
| P4 | 适用范围 | 仅加密货币账户可开空与用杠杆；A 股保持做多、1 倍 | A 股也开放 |

## 1. 目标（已完成项按实现结果描述）

- 模拟盘支持开多、开空和 1 到 10 倍杠杆，开仓只占用保证金，平仓退回保证金并结算方向感知盈亏；1 倍做多与改动前逐笔一致。前端手工下单默认 1 倍，档位 1、2、3、5、10。
- 亏损触及强平价时引擎自动强平，剩余保证金退回现金；强平扫描在每轮订单处理后执行，默认 5 秒节流（`LIQUIDATION_SCAN_SEC`）。
- 空头策略计划真正开出空头；同桶同标的已有反向持仓时只平不开（B22），不误卖多头。
- 多桶同标的多空并存时，平仓、强制删除、风控减仓、两个闸门、计划打标都按桶与方向定位，不再取错或报错。
- 账户详情返回 `marginTrading`，前端据此决定是否显示方向与杠杆控件；旧后端不返回该字段时界面完全降级为原来的买入 / 卖出。
- `POSITION_LIQUIDATED`（已强平）与 `MARGIN_WARNING`（逼近强平）两类提醒：`MARGIN_WARNING` 已实现并有测试；`POSITION_LIQUIDATED` 的轮询分支已实现，测试类 `OrderAlertPollerTest` 覆盖并已验收（见第 3 节第 5 轮）。

## 2. 涉及模块

| 层 | 路径 | 本轮涉及 |
| --- | --- | --- |
| 迁移 | `tradepulse-bootstrap/src/main/resources/db/migration/V58__orders_direction_margin.sql`、`V59__positions_margin.sql` | `orders`、`fills`、`positions` 新列、回填、检查约束；**不新增索引** |
| Java 实体 / DTO | `paper/domain/Order.java`、`Position.java`、`Fill.java`；`paper/dto/request/CreateOrderRequest.java`、`ClosePositionRequest.java`；`paper/dto/response/OrderResponse.java`、`PositionResponse.java`、`AccountDetailResponse.java` | 新字段与兼容构造；`marginTrading` |
| Java 服务 | `paper/service/PaperService.java`、`PaperPositionService.java`、`PaperPositionViewService.java`；`position/service/PositionPlanService.java`、`OrderRiskEvaluator.java`、`AccountValuationService.java`、`PositionRiskMonitor.java`；`paper/support/FrozenAccountOrderOpeningGate.java`、`position/service/KillSwitchOrderOpeningGate.java`；`position/domain/OrderDirection.java`、`ClosedTradeCalculator.java` | 订单语义、预检、估值、计划链路、按方向定位、FIFO |
| Java 提醒 | `alert/service/OrderAlertPoller.java`、`position/service/PositionRiskMonitor.java`、`alert/support/AlertTexts.java` | 强平与逼近强平事件、中文文案 |
| 撮合引擎 | `runtime/python/tradepulse_runtime/execution_engine/matching.py`、`engine.py`、`db.py`、`main.py`、`liquidation.py` | 保证金记账、空头、未迁移兼容、强平扫描与执行 |
| 引擎测试 | `runtime/python/tests/test_execution_margin.py`、`test_execution_margin_integration.py`、`test_execution_liquidation.py`、`test_execution_liquidation_integration.py`、`test_execution_matching.py` | 新用例与既有断言不变 |
| Java 契约测试 | `tradepulse-bootstrap/src/test/java/com/tradepulse/paper/PaperMarginEngineContractTest.java` | Testcontainers + Flyway + Python 集成测试 |
| 前端 | `apps/web/src/features/paper/`（`types.ts`、`positionMath.ts`、`pages/PaperPage.tsx`、`components/LivePositionsPanel.tsx`、`components/ClosePositionModal.tsx`）；`apps/web/src/shared/enumLabels.ts`、`i18n.tsx`；`apps/web/src/features/alerts/pages/AlertsPage.tsx` | 下单方向与杠杆、持仓展示、平仓、订单列表、拒单与提醒标签、旧后端降级 |
| 前端测试 | `apps/web/tests/positionMath.test.ts`、`apps/web/tests/browser/paper-margin.e2e.mjs` | 方向盈亏、保证金收益率、行 key、拒单标签、浏览器验收 |

约束（实施时遵守）：

- 撮合引擎是成交、持仓、现金的唯一写入方；Java 不直接改 `accounts.cash` 或 `positions`。
- 不新增 Java 与 Python 的同步回调；仍靠轮询与异步撮合。
- 不改 LIVE 的现货语义；`SHORT` 与杠杆只在 PAPER 生效，但实盘账户的订单收到 `SHORT` 或 `leverage > 1` 时接口直接返回 400「实盘暂不支持做空与杠杆」，不会进入撮合。

## 3. 实施顺序与验证方式

### 第 1 轮：迁移、实体、撮合引擎保证金与空头记账、未迁移兼容

已完成并验收。实际内容：

| 任务 | 文件 | 结果 |
| --- | --- | --- |
| 迁移：`orders` 增加 `direction`、`position_effect`、`leverage`、`margin`、`order_source`；`fills` 增加 `direction`、`position_effect`、`leverage`；`auto_executed = TRUE` 的历史订单标为 `PLAN`；`orders.position_effect` 不回填 | `V58__orders_direction_margin.sql` | 已新增；检查约束已加；`fills` 三列可空且无 CHECK |
| 迁移：`positions` 增加 `direction`、`leverage`、`margin`、`liquidation_price`，回填 `margin = GREATEST(quantity, 0) × avg_price`（`liquidation_price` 保持 `NULL`） | `V59__positions_margin.sql` | 已新增；检查约束已加 |
| 引擎保证金记账：`PositionState`、`apply_open` / `apply_close`；保证金 = 名义 ÷ 杠杆，18 位小数向下取整；杠杆 1 直接取名义 | `matching.py` | 已实现 |
| 引擎订单语义：`resolve_intent` 兼容推断与 `side does not match direction` / `invalid leverage` / `short not supported` 拒单 | `matching.py`、`engine.py` | 已实现 |
| 持仓定位：`load_margin_position` 按「账户、标的、桶、方向」锁定一行；`apply_margin_fill` 写方向、开平、杠杆、保证金、强平价 | `db.py` | 已实现 |
| 未迁移兼容：探测 V58/V59 列，未就绪走现货路径，每 60 秒重查 | `engine.py`（`_probe_margin_schema`）、`db.py`（`margin_schema_ready`） | 已实现 |
| Python 单测与集成测试 | `test_execution_margin.py`、`test_execution_margin_integration.py` | 已实现；旧 `test_execution_matching.py` 断言未改 |
| Java 跨语言契约测试 | `PaperMarginEngineContractTest` | 已实现：Testcontainers + Flyway 迁到最新，再跑 Python 集成测试 |

验证：

```bash
cd runtime/python && python -m pytest -q tests/test_execution_matching.py tests/test_execution_margin.py
cd runtime/python && PG_DSN='…' python -m pytest -q -m integration tests/test_execution_margin_integration.py
MAVEN_OPTS=-Xmx768m mvn -pl tradepulse-bootstrap -Dtest='PaperMarginEngineContractTest' \
  -Dsurefire.failIfNoSpecifiedTests=false \
  -DargLine="-Xmx2g -XX:MaxMetaspaceSize=640m -Dspring.test.context.cache.maxSize=3" test
```

### 第 2 轮：引擎强平扫描与执行

已完成并验收。

| 任务 | 文件 | 结果 |
| --- | --- | --- |
| 最新 K 线高低价查询 | `db.py`（`load_latest_candle_high_low`） | 已实现，与 `load_latest_candle_close` 同序（`open_time DESC, as_of DESC`） |
| 强平候选：`mode = PAPER` 且（`leverage > 1` 或 `SHORT`）、强平价非空、数量 > 0 | `db.py`（`list_liquidation_candidates`）、`liquidation.py`（`participates_in_liquidation`） | 已实现；1 倍多头不参与，LIVE 持仓不参与 |
| 触发：多头 `low <= 强平价`、空头 `high >= 强平价` | `liquidation.py`（`liquidation_triggered`） | 已实现 |
| 执行：一个持仓一个事务，按强平价平仓（复用 `apply_close`，退回 = 有效保证金 + 强平价处盈亏），删除持仓；`margin` 列写退回现金；`client_order_id = liq:{positionId}:{openTime毫秒}`；单持仓失败不影响其它 | `liquidation.py`、`db.py`（`insert_liquidation_order`、`set_order_margin`、`apply_margin_fill`） | 已实现 |
| 扫描节流：每轮订单处理完后扫描，默认 5 秒，`LIQUIDATION_SCAN_SEC` 可调 | `main.py` | 已实现 |
| 引擎测试 | `test_execution_liquidation.py`、`test_execution_liquidation_integration.py` | 已实现；契约测试会一并运行集成测试 |

验证：

```bash
cd runtime/python && python -m pytest -q tests/test_execution_liquidation.py
cd runtime/python && PG_DSN='…' python -m pytest -q -m integration tests/test_execution_liquidation_integration.py
```

### 第 3 轮：Java 订单语义、估值、平仓与计划链路

已完成并验收通过。

| 任务 | 文件 | 结果 |
| --- | --- | --- |
| 订单请求新字段与校验：兼容推断、四组合法组合、A 股范围、实盘范围、杠杆范围、保证金预检 `requireSufficientMargin` | `CreateOrderRequest`、`PaperService.resolveOrderIntent` / `requireSufficientMargin` | 已实现；预检只对「直接下单 + 显式带新字段 + OPEN」生效，口径为账户现金 |
| 订单响应与列表：`direction`、`positionEffect`、`leverage`、`margin`、`orderSource`；`orderSource` 由调用链传入（直接下单 `MANUAL`、计划 `PLAN`） | `OrderResponse`、`PaperService.toOrderResponse` | 已实现 |
| 减仓判定只依据开平：`OrderDirection.reducing` 显式 `positionEffect` 优先，旧式请求退回多头合计 | `OrderDirection`、`OrderRiskEvaluator.isReducing`、`FrozenAccountOrderOpeningGate`、`KillSwitchOrderOpeningGate` | 已实现 |
| 平仓接口支持 `direction` 与 `allocationPublicId`，按方向 + 桶定位，0 行 404、多行 409；待成交平仓单按方向与开平判重 | `PaperPositionService`、`ClosePositionRequest` | 已实现 |
| 强制删除持仓增加可选查询参数 `direction`（缺省 `LONG`）与 `allocationPublicId`，定位规则与平仓一致 | `PaperController`、`PaperPositionService.forceDeletePosition` | 已实现 |
| 单条持仓查询改为按桶与方向：`PositionRepository.findByAccountIdAndInstrumentId` 已删除，改用 `findByAccountIdAndInstrumentIdAndAllocationIdIsNullAndDirection` / `…AndAllocationIdAndDirection` / `findAllByAccountIdAndInstrumentId` | `PositionRepository`、`PaperPositionService`、`PaperService.enforceRiskLimits`、`PositionPlanService.tagPosition` | 已实现 |
| 估值与盈亏：权益 = 现金 + Σ(有效保证金 + 浮动盈亏)，空头反向 | `AccountValuationService` | 已实现；`usedByLayer` / `usedByInstrument` 仍按标记价（本批不统一） |
| 先进先出按方向配对 | `ClosedTradeCalculator` | 已实现；使用方 `PaperService.computeStats`、`RiskBreachDetector`、`StrategyLadderCheckService`、`StrategyLadderStatsService`、`TradeTaskQueryService`、`DailyReportJob`、`StrategyAllocationService` |
| 持仓响应新字段：`leverage`、`margin`、`liquidationPrice`、`marginReturnPct`、`allocationPublicId`；1 倍多头 `liquidationPrice` 返回 `null`；止损止盈按方向匹配计划 | `PaperPositionViewService`、`PositionResponse` | 已实现 |
| 账户详情 `marginTrading` | `AccountDetailResponse`、`PaperService.toDetailResponse` | 已实现 |
| 计划链路：空头计划建 `SHORT` + `OPEN`；计划杠杆缺失按 2、A 股强制 1；B22 反向只平不开、复用待成交平仓单、自动执行不受熔断 / 冷静期拦截 | `PositionPlanService`（`doExecute`、`executeReverseSignalCloseOnly`、`pendingCloseOrder`、`autoExecute`） | 已实现并验收 |
| 测试 | `PaperOrderSemanticsApiTest`、`PaperPositionDirectionApiTest`、`PaperPositionCleanupApiTest`、`PositionPlanServiceTest`、`PositionOrderRiskEvaluatorTest`、`AccountValuationServiceTest`、`KillSwitchOrderOpeningGateTest`、`FrozenAccountOrderOpeningGateTest`、`ClosedTradeCalculatorTest`、`StrategyAllocationFeeRateTest`（`PaperStatsTest` 为既有战绩口径测试，本轮未加空头用例） | 已实现 |

验证：

```bash
MAVEN_OPTS=-Xmx768m mvn -pl tradepulse-bootstrap \
  -Dtest='PaperOrderSemanticsApiTest,PaperPositionDirectionApiTest,PaperPositionCleanupApiTest,PositionPlanServiceTest,PositionOrderRiskEvaluatorTest,AccountValuationServiceTest,KillSwitchOrderOpeningGateTest,FrozenAccountOrderOpeningGateTest,ClosedTradeCalculatorTest,StrategyAllocationFeeRateTest' \
  -Dsurefire.failIfNoSpecifiedTests=false \
  -DargLine="-Xmx2g -XX:MaxMetaspaceSize=640m -Dspring.test.context.cache.maxSize=3" test
```

### 第 4 轮：前端

已完成并验收。

| 任务 | 文件 | 结果 |
| --- | --- | --- |
| 类型与请求：`CreateOrderBody` 增加三个可选字段；`ClosePositionBody` 增加 `direction`、`allocationPublicId`；持仓与订单新字段可选 | `paper/types.ts`、`paper/api.ts` | 已实现 |
| 方向盈亏、保证金收益率、行 key、杠杆档位与动作映射 | `paper/positionMath.ts`（`LEVERAGE_OPTIONS = [1,2,3,5,10]`、`DEFAULT_LEVERAGE = 1`、`orderFieldsForAction`、`positionRowKey`） | 已实现 |
| 下单表单：`marginTrading === true` 且 PAPER 时显示 `paper-direction` / `paper-leverage`，做多 / 开空两个动作；A 股与旧后端保持买入 / 卖出 | `PaperPage.tsx` | 已实现 |
| 持仓面板：杠杆、保证金、强平价、保证金收益率列（有数据才显示）；行与按钮 testid 带方向 | `LivePositionsPanel.tsx` | 已实现 |
| 平仓弹窗：标题沿用「平仓」，显示方向感知的本次盈亏，提交时传 `direction` 与 `allocationPublicId` | `ClosePositionModal.tsx` | 已实现 |
| 订单列表方向列、拒单原因与提醒标签 | `PaperPage.tsx`、`enumLabels.ts`、`i18n.tsx`、`AlertsPage.tsx` | 已实现 |
| 旧后端降级：新字段缺失时按文档 §8 的默认值渲染 | 同上 | 已实现 |
| 单测与浏览器脚本 | `apps/web/tests/positionMath.test.ts`、`apps/web/tests/browser/paper-margin.e2e.mjs` | 已实现 |

验证：

```bash
cd apps/web && node --experimental-strip-types --test tests/positionMath.test.ts
cd apps/web && npm run build
cd apps/web && npm run lint
CHROME_BIN=/opt/chrome-testing/chrome-linux64/chrome node apps/web/tests/browser/paper-margin.e2e.mjs --out <dir>
```

### 第 5 轮：两类提醒与契约测试扩展

已完成并验收通过。

| 任务 | 文件 | 状态 |
| --- | --- | --- |
| `MARGIN_WARNING`：PAPER 持仓（`leverage > 1` 或 `SHORT`）不利变动达到强平变动的 80%，按「账户 + 标的 + 方向」去重；1 倍多头不告警；LIVE 不发 | `PositionRiskMonitor.checkMarginWarning`、`AlertTexts.directionZh` | 已实现；`PositionRiskMonitorTest` 已覆盖 |
| `POSITION_LIQUIDATED`：轮询到 `FILLED` 且 `order_source = LIQUIDATION` 的订单，发一条 CRITICAL，不再发 `ORDER_FILLED`；`margin` 列作为退回保证金 | `OrderAlertPoller.publishLiquidation` | 已实现并验收；`OrderAlertPollerTest`（4 个用例）覆盖 |
| 事件类型中文映射 | `AlertTexts.eventTypeZh`、前端 `enumLabels.ts`、`AlertsPage.tsx` | 已实现 |
| 契约测试扩展 | `PaperMarginEngineContractTest` | 已包含 `test_execution_margin_integration.py` 与 `test_execution_liquidation_integration.py` |

验证：

```bash
MAVEN_OPTS=-Xmx768m mvn -pl tradepulse-bootstrap \
  -Dtest='PositionRiskMonitorTest,AlertEventFilterApiTest,PaperMarginEngineContractTest' \
  -Dsurefire.failIfNoSpecifiedTests=false \
  -DargLine="-Xmx2g -XX:MaxMetaspaceSize=640m -Dspring.test.context.cache.maxSize=3" test
```

### 文档对齐（不在实施轮次内）

design、api、本实施记录三份文档已按已落地实现对齐（2026-12-12），对应设计 AC-17。全量回归的具体运行结果由主会话的运行记录给出，本文不记录通过数量；`scripts/e2e/paper_chain_check.py` 本轮未扩展保证金断言，不能作为本批的验收证据。

## 4. 覆盖对照

| 轮次 | 覆盖 AC（设计 §13） |
| --- | --- |
| 1 | AC-1、AC-2、AC-3、AC-4、AC-13、AC-14 |
| 2 | AC-5 |
| 3 | AC-6、AC-7、AC-8、AC-9、AC-10、AC-12、AC-15 |
| 4 | AC-11 |
| 5 | AC-16 |

## 5. 回归与回滚

- 后端测试必须限堆，不能并行跑多个 Maven 进程。
- 回滚：引擎自带未迁移兼容（探测 V58/V59，未就绪走现货路径），所以旧库上引擎可直接运行；但如果要回退引擎行为，先停引擎、换回旧包，并让 Java 不再发送新字段。旧引擎不认识新字段，禁止只升级一侧。
- V58 至 V59 只加列、回填、加检查约束，不删除既有数据；回滚不删列。
- 强平会产生真实订单与成交记录，回滚后这些记录仍可追溯，审计不删除。

## 6. 风险与遗留

| 风险 / 遗留 | 缓解 / 说明 |
| --- | --- |
| 四项口径未确认 | 实现按默认假设落地；用户改选时先改设计再改代码 |
| 已用名义两套口径 | `usedByLayer` / `usedByInstrument` 仍按标记价，桶预算 SQL 按开仓名义；本批不统一，并入 C32 |
| 迁移先于 V55 | 合并分支已同时包含 V55 与 V56–V59，编号连续，不再有先后问题；本批仍不对运行中的实例直接执行迁移 |
| Java 与引擎版本错配 | 停服迁移后同时启动；旧引擎不认识新字段 |
| 强平扫 K 线性能 | 只扫 PAPER 的杠杆 / 空头持仓，按标的取最新一根 K 线，默认 5 秒一次 |
| 前端旧后端降级 | 新字段全部可选，缺失按接口文档 §8 的默认值渲染 |

## 7. 后续

- 全仓保证金、资金费率、借币费、真实手续费扣除、止损止盈自动平仓、权限矩阵、实盘合约、标记价与已用名义口径统一，均为范围外，另行立项。
- 本批次完成后，再更新总清单 A12 / B22 的状态。
