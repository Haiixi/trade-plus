# 模拟盘保证金、做空与杠杆实施计划（2026-12-11）

> 设计：[2026-12-11-paper-margin-short-leverage-design.md](../specs/2026-12-11-paper-margin-short-leverage-design.md) · 接口：[2026-12-11-paper-margin-short-leverage-api.md](../api/2026-12-11-paper-margin-short-leverage-api.md)
> 批次：`pir/2026-12-11-002-paper-short-leverage/`（PIR 2.3.0）· 分支：`features/261211-track-b-platform`
> 需求：风控需求 §6.3、§16.10；总清单 A12、B22

## 0. 前置条件

1. **四项产品口径待用户确认**：保证金模式、多空并存、强平规则、适用范围（设计 §3 的 P1 到 P4）。用户确认前不派工；确认结果与本计划默认值不同时，先改设计与接口文档，再改本计划。默认取值是**规划假设**，不是已确认事实：

| 编号 | 主题 | 规划假设（默认） | 备选 |
| --- | --- | --- | --- |
| P1 | 保证金模式 | 逐仓，每个持仓单独占用保证金与计算强平价 | 全仓；或两种都支持 |
| P2 | 多空并存 | 同桶同标的允许多空两行，各自记账与强平；反向信号只平不开（B22） | 单向持仓并自动反手 |
| P3 | 强平规则 | 按强平价成交、不收强平费、剩余保证金退回现金 | 收强平费；或只告警不强平 |
| P4 | 适用范围 | 仅加密货币账户可开空与用杠杆；A 股保持做多、1 倍 | A 股也开放 |

2. **上一轮评审通过才能开始下一轮**。每轮结束时提交代码与验证证据，由独立评审者验收；未通过不进入下一轮。
3. **本机迁移现状**：迁移目录中已有未跟踪的 `V58__orders_direction_margin.sql`（orders + fills）与 `V59__positions_margin.sql`（positions），`V55` 属于 A 线且尚未进入本工作区。V58 及以后只在 Testcontainers 或一次性测试库执行，目标库确认已执行 V55 后再上。
4. **Java 与引擎一起升级**：第 1 轮完成后代码即要求新列存在，部署时必须停后端与引擎 → 迁移 → 同时启动，不做滚动升级。
5. 本计划只覆盖 PAPER；LIVE 现货链路保持原样。

## 1. 目标

- 模拟盘支持开多、平多、开空、平空和 1 到 10 倍杠杆，开仓只占用保证金，平仓退回保证金并结算方向感知盈亏。
- 亏损触及强平价时自动强平，剩余保证金退回现金，并产生「已强平」与「逼近强平」两类提醒。
- 空头策略计划真正开出空头；同桶同标的已有反向持仓时只平不开（B22），不误卖多头。
- 1 倍做多与改动前逐笔一致；存量持仓回填为多头、1 倍、保证金等于持仓成本。
- 多桶同标的多空并存时，平仓、风控减仓、两个闸门、计划打标都按桶与方向定位，不再取错或报错。

## 2. 涉及模块

| 层 | 路径 | 本轮涉及 |
| --- | --- | --- |
| 迁移 | `tradepulse-bootstrap/src/main/resources/db/migration/` | V58 起：`orders`、`positions`、`fills` 新列、回填、索引 |
| Java 实体 / DTO | `paper/domain/Order.java`、`Position.java`、`Fill.java`；`paper/dto/request/CreateOrderRequest.java`、`ClosePositionRequest.java`；`paper/dto/response/OrderResponse.java`、`PositionResponse.java` | 新字段与兼容构造 |
| Java 服务 | `paper/service/PaperService.java`、`PaperPositionService.java`、`PaperPositionViewService.java`；`position/service/PositionPlanService.java`、`OrderRiskEvaluator.java`、`AccountValuationService.java`、`PositionRiskMonitor.java`；`paper/support/*Gate`；`position/domain/OrderDirection.java`、`ClosedTradeCalculator.java` | 订单语义、预检、估值、计划链路、6 处查询、FIFO |
| Java 提醒 | `alert/service/OrderAlertPoller.java`、`PositionRiskMonitor.java`、`alert/support/AlertTexts.java` | 强平与保证金预警事件、中文文案 |
| 撮合引擎 | `runtime/python/tradepulse_runtime/execution_engine/matching.py`、`engine.py`、`db.py`、`main.py` | 保证金记账、空头、强平扫描 |
| 引擎测试 | `runtime/python/tests/test_execution_*.py` | 新用例与既有断言不变 |
| 前端 | `apps/web/src/features/paper/`（`api.ts`、`types.ts`、`positionMath.ts`、`pages/PaperPage.tsx`、`components/LivePositionsPanel.tsx`、`components/ClosePositionModal.tsx`）；`apps/web/src/shared/enumLabels.ts`、`i18n.tsx`；`apps/web/src/features/alerts/pages/AlertsPage.tsx` | 表单、持仓、平仓、提醒、文案 |
| 脚本 / 文档 | `scripts/e2e/paper_chain_check.py`、`docs/references/requirements/progress-track-b.md`、`README.md` | 链路自检与入口 |

约束：

- 撮合引擎是成交、持仓、现金的唯一写入方；Java 不直接改 `accounts.cash` 或 `positions`。
- 不新增 Java 与 Python 的同步回调；仍靠轮询与异步撮合。
- 不改 LIVE 行为的语义；`LEVERAGE` / `SHORT` 校验只对 PAPER 与 A 股账户生效。

## 3. 分轮步骤

### 第 1 轮：数据迁移与实体

先通过第 0 步的产品口径确认与三份文档评审。本轮只做数据模型与字段贯通，**不改变任何撮合、风控或展示行为**。

| 任务 | 文件 | 验收 |
| --- | --- | --- |
| 迁移 1：`orders` 增加 `direction`、`position_effect`、`leverage`、`margin`、`order_source`，`fills` 增加 `direction`、`position_effect`、`leverage`，回填后加检查约束 | `V58__orders_direction_margin.sql` | 迁移在 Testcontainers 从 V57 升级成功；SQL 断言回填正确 |
| 迁移 2：`positions` 增加 `direction`、`leverage`、`margin`、`liquidation_price`，回填后加约束 | `V59__positions_margin.sql` | 同上；`margin = quantity × avg_price`、`liquidation_price IS NULL` |
| 索引：`orders (account_id, instrument_id, direction)`、`positions (account_id, instrument_id, direction)`、`positions (allocation_id, instrument_id, direction)` | 同上 | 索引存在；不新增唯一约束 |
| 唯一性查重 | 设计 §9.3 的 SQL | 记录重复行数；有重复则不建唯一索引，留到评审决定 |
| Java 实体字段 | `Order`、`Position`、`Fill` | 编译通过；JPA 映射与列名一致 |
| Python 行读取与写入 | `db.py` 的 `_ORDER_COLUMNS`、`load_account_position`、`apply_fill`、`insert_signal_order` | 查询返回新列；写入按旧语义填 `LONG` / `OPEN` / `CLOSE` / `1` / `quantity × avg_price` / `MANUAL` |
| Java 构造点填默认 | `PaperService.doCreateOrder`、`PaperPositionService.closePosition`、`PositionPlanService.doExecute`、`AgentToolService` | 老调用方不传新字段也能建单；`SELL` 落 `CLOSE`、`BUY` 落 `OPEN` |
| DTO 骨架 | `CreateOrderRequest`、`ClosePositionRequest`、`OrderResponse`、`PositionResponse` 加字段但暂不改变行为 | 旧请求仍可解析；响应字段取默认值 |

验证：

```bash
MAVEN_OPTS=-Xmx768m mvn -pl tradepulse-bootstrap -Dtest='PaperMarginMigrationTest,PaperApiTest,PaperPositionCleanupApiTest,PositionPlanLifecycleApiTest' \
  -Dsurefire.failIfNoSpecifiedTests=false \
  -DargLine="-Xmx2g -XX:MaxMetaspaceSize=640m -Dspring.test.context.cache.maxSize=3" test
cd runtime/python && python -m pytest -q tests/test_execution_*.py
```

`PaperMarginMigrationTest` 为本轮新增的迁移断言测试（当前仓库没有专门的迁移测试类）；其余三个类已存在。

预期：迁移测试全过；`PaperApiTest` 的既有用例不改断言全过；引擎现有测试全过；`positions` / `orders` / `fills` 的旧数据回填后字段非空。

### 第 2 轮：撮合引擎的保证金与空头记账

先通过第 1 轮评审。本轮只改引擎与引擎测试，不改 Java 业务逻辑与前端。

| 任务 | 文件 | 验收 |
| --- | --- | --- |
| 统一保证金持仓模型 | `matching.py` | 新增 `PositionState(quantity, avg_price, direction, leverage, margin)`；`apply_open` / `apply_close` 纯函数 |
| 开仓 | `matching.py`、`engine.py` | 名义 / 杠杆扣保证金；现金不足返回 `insufficient margin`（1 倍多头保留 `insufficient cash`）；同方向加权、保证金累加、杠杆不一致返回 `position leverage mismatch` |
| 平仓 | `matching.py`、`engine.py` | 方向感知盈亏；按比例退保证金；数量归零删除持仓行；1 倍多头现金变化与旧 `apply_sell` 一致 |
| 持仓定位 | `db.py` | `load_account_position` 增加方向参数；按「账户、标的、桶、方向」锁定一行 |
| 写入 | `db.py` | `apply_fill` 写方向、开平、杠杆、保证金、`liquidation_price`；强平价按设计 §7.1 计算 |
| A 股范围 | `engine.py` | A 股只接受 `LONG` + 1 倍；否则拒单 `short not supported` |
| 强平价重算 | `matching.py` | 加仓按新均价与杠杆重算；部分平仓不变；1 倍多头为 `NULL` |
| 既有测试 | `runtime/python/tests/test_execution_*.py` | 既有断言不改，全部通过 |

验证：

```bash
cd runtime/python && python -m pytest -q tests/test_execution_*.py
```

预期：0 失败；新增用例覆盖 2 倍开多、开空、平空、部分平仓、加仓杠杆不一致、保证金不足、A 股拒绝空头、1 倍多头与旧结果逐笔一致。

### 第 3 轮：Java 的订单语义、估值与计划链路

先通过第 2 轮评审。本轮只改 Java 侧语义、预检、估值、统计、平仓与计划链路，不改前端、不做强平。

| 任务 | 文件 | 验收 |
| --- | --- | --- |
| 订单请求新字段与校验 | `CreateOrderRequest`、`PaperService.doCreateOrder`（`POST /api/v1/paper/orders`） | 兼容推断、组合校验、A 股范围、杠杆范围、保证金预检；错误返回 400 中文 |
| 订单响应与列表 | `OrderResponse`、`PaperService.toOrderResponse` | 新字段齐全；`orderSource` 由调用链传入 |
| 减仓判定 | `OrderDirection`、`OrderRiskEvaluator.isReducing`、两个闸门 | 只依据 `positionEffect`；旧订单按买卖推断；平仓单不再被开仓闸门拦 |
| 平仓接口 | `PaperPositionService`、`ClosePositionRequest`（`POST /api/v1/paper/accounts/{publicId}/positions/{instrumentId}/close`） | 支持 `direction` 与 `allocationPublicId`；多行时按桶与方向定位，未指定桶命中多条返回 409 |
| 6 处查询修正 | `PaperPositionService`、`PaperService.enforceRiskLimits`、`FrozenAccountOrderOpeningGate`、`KillSwitchOrderOpeningGate`、`OrderRiskEvaluator`、`PositionPlanService.tagPosition` | 多桶同标的多空并存不再取错或抛 `IncorrectResultSizeDataAccessException` |
| 估值 | `AccountValuationService` | 权益 = 现金 + Σ(保证金 + 浮动盈亏)；已用名义按开仓名义、取绝对值；2 倍硬顶不变 |
| 现金充足性 | `OrderRiskEvaluator`、`PositionChecks` | 用可用现金判断；桶单用桶预算 |
| 先进先出 | `ClosedTradeCalculator` | 按方向配对；5 个使用方编译与测试通过 |
| 计划链路 | `PositionPlanService` | 空头计划建 `SHORT` + `OPEN`；反向持仓只平不开并写 `execution_note`；订单 `orderSource = PLAN` |
| 组合与工具 | `AgentToolService` | `CreateOrderRequest` 构造同步；不传新字段时行为不变 |

验证：

```bash
MAVEN_OPTS=-Xmx768m mvn -pl tradepulse-bootstrap \
  -Dtest='PaperApiTest,PaperPositionCleanupApiTest,PaperStatsTest,PositionPlanLifecycleApiTest,PositionPlanServiceTest,PositionOrderRiskEvaluatorTest,PositionRiskMonitorTest,AccountValuationServiceTest,FrozenAccountOrderOpeningGateTest,KillSwitchOrderOpeningGateTest' \
  -Dsurefire.failIfNoSpecifiedTests=false \
  -DargLine="-Xmx2g -XX:MaxMetaspaceSize=640m -Dspring.test.context.cache.maxSize=3" test
```

预期：0 失败；新增用例覆盖空头计划、反向只平不开、多桶平仓定位、方向感知 FIFO、权益与已用名义。

### 第 4 轮：强平与提醒

先通过第 3 轮评审。本轮只做强平执行与两类提醒。

| 任务 | 文件 | 验收 |
| --- | --- | --- |
| K 线高低价查询 | `db.py` | 新增按 `open_time` 倒序取一根的 OHLC 查询，与 `load_latest_candle_close` 同源 |
| 强平扫描 | `main.py`、`engine.py`、`db.py` | 每轮循环扫描 `leverage > 1` 或 `SHORT` 的持仓；触发条件按设计 §7.2；1 倍多头跳过 |
| 强平执行 | `db.py` | 同一事务写强平订单（`LIQUIDATION`）、成交、退回剩余保证金、删除持仓；`client_order_id = liq:{positionId}:{openTime}` 幂等 |
| 强平提醒 | `OrderAlertPoller` | 识别 `LIQUIDATION` 订单发 `POSITION_LIQUIDATED`，不再重复发 `ORDER_FILLED` |
| 逼近强平预警 | `PositionRiskMonitor` | PAPER 杠杆或空头持仓达到 80% 缓冲发 `MARGIN_WARNING`；去重键带方向；条件消失后可再次告警 |
| 文案 | `AlertTexts`、前端 `enumLabels` | 事件类型与拒单原因中文标签齐全 |
| 止损止盈方向匹配 | `PositionRiskMonitor`、`PaperPositionViewService` | 计划 `side` 与持仓方向匹配；多空并存不互相串用 |

验证：

```bash
cd runtime/python && python -m pytest -q tests/test_execution_*.py
MAVEN_OPTS=-Xmx768m mvn -pl tradepulse-bootstrap \
  -Dtest='PositionRiskMonitorTest,AlertEventFilterApiTest,OrderAlertPollerTest,PaperApiTest' \
  -Dsurefire.failIfNoSpecifiedTests=false \
  -DargLine="-Xmx2g -XX:MaxMetaspaceSize=640m -Dspring.test.context.cache.maxSize=3" test
```

预期：0 失败；新增用例覆盖多空触发、1 倍多头不触发、剩余保证金退回、幂等键、两类提醒与去重。`OrderAlertPollerTest` 为本轮新增（当前仓库没有该测试类），其余类已存在。

### 第 5 轮：前端

先通过第 4 轮评审。本轮只改 `apps/web`。

| 任务 | 文件 | 验收 |
| --- | --- | --- |
| 类型与请求 | `paper/types.ts`、`paper/api.ts` | `CreateOrderBody` 增加三个可选字段；`ClosePositionBody` 增加 `direction`、`allocationPublicId`；订单与持仓新字段可选 |
| 盈亏与收益率 | `positionMath.ts` | 浮动盈亏按方向；`marginReturnPct` 计算；旧字段缺失时降级 |
| 下单表单 | `PaperPage.tsx` | 四个动作、杠杆下拉（1/2/3/5，默认 2）；A 股只显示开多平多、杠杆固定 1 |
| 持仓面板 | `LivePositionsPanel.tsx` | 增加杠杆、保证金、强平价（`liquidationPrice`）、保证金收益率列；行 key 带方向与桶；平仓传方向与桶 |
| 平仓弹窗 | `ClosePositionModal.tsx` | 按方向显示平多 / 平空；预计退回改为「按比例保证金 + 盈亏」 |
| 提醒 | `AlertsPage.tsx`、`enumLabels.ts`、`i18n.tsx` | 两类事件类型、三条拒单原因、表单与列标题中英文案 |
| 单测 | `apps/web/tests/positionMath.test.ts`、`enumLabels.test.ts` 及新增用例 | 方向盈亏、保证金收益率、降级、标签 |

验证：

```bash
cd apps/web && npm run build
cd apps/web && npm run lint
cd apps/web && node --experimental-strip-types --test tests/*.test.ts
```

预期：构建退出 0；lint 0 个 error；单测 0 失败。

### 第 6 轮：脚本与回归

先通过第 5 轮评审。本轮只做自检脚本、文档同步与全量回归。

| 任务 | 文件 | 验收 |
| --- | --- | --- |
| 链路自检 | `scripts/e2e/paper_chain_check.py` | 增加保证金、开空、平空、强平、两类提醒、反向只平不开的只读断言；全 PASS 退出 0 |
| 运维脚本 | `tradepulse-bootstrap/scripts/` 中受影响脚本 | 清理、孤儿检查、导出脚本能处理新列；不删数据 |
| 文档 | 本设计、接口、计划；`README.md` 第 7 节；`progress-track-b.md` | 与实现一致；四项口径仍标为假设，用户确认后改为定稿 |
| 全量回归 | 仓库根 | 后端相关测试、引擎测试、前端测试与构建全过 |

验证：

```bash
cd runtime/python && python -m pytest -q tests/test_execution_*.py
cd apps/web && node --experimental-strip-types --test tests/*.test.ts && npm run build && npm run lint
MAVEN_OPTS=-Xmx768m mvn -pl tradepulse-bootstrap test \
  -DargLine="-Xmx2g -XX:MaxMetaspaceSize=640m -Dspring.test.context.cache.maxSize=3"
PG_DSN='…' python scripts/e2e/paper_chain_check.py
```

预期：全部 0 失败；链路脚本全 PASS；`file README.md` 与两份需求文档的行尾与改前一致。

## 4. 每轮验收对照

| 轮次 | 覆盖 AC | 核心证据 |
| --- | --- | --- |
| 1 | AC-1 | 迁移测试与 SQL 断言；旧测试全过 |
| 2 | AC-2、AC-3、AC-4、AC-12（引擎部分） | 引擎单测；旧断言不变 |
| 3 | AC-6、AC-7、AC-8、AC-9、AC-10、AC-12（接口部分） | Java 测试 |
| 4 | AC-5 | 引擎强平测试与提醒测试 |
| 5 | AC-11 | 前端单测、构建、lint |
| 6 | AC-13 | 全量回归与文档核对 |

## 5. 回归与回滚

- 回归命令见第 6 轮；后端测试必须限堆，不能并行跑多个 Maven 进程。
- 回滚：旧后端与旧引擎可以直接跑在新库上（新列可空读），不需要回退数据库；如果要回退引擎行为，先停引擎、换回旧包、保持 Java 不发送新字段。
- V58 至 V59 只加列、回填、加索引，不删除既有数据；回滚不删列。
- 强平会产生真实订单与成交记录，回滚后这些记录仍可追溯，审计不删除。

## 6. 风险

| 风险 | 缓解 |
| --- | --- |
| 四项口径未确认 | 第 0 步阻塞；确认后先改设计再派工 |
| 迁移先于 V55 | 只在 Testcontainers / 一次性测试库验证；目标库确认 V55 |
| Java 与引擎版本错配 | 停服迁移后同时启动；旧引擎不认识新字段，禁止只升级一侧 |
| 多空并存导致查询取错 | 第 3 轮 6 处查询统一按桶与方向定位；第 6 轮链路脚本覆盖 |
| 强平扫 K 线性能 | 只扫有杠杆或空头的持仓，按标的批量取最新 K 线；单轮不阻塞普通订单认领 |
| 前端旧后端降级 | 新字段全部可选，缺失按接口文档 §8 的默认值渲染 |

## 7. 后续

- 全仓保证金、资金费率、借币费、真实手续费扣除、止损止盈自动平仓、权限矩阵、实盘合约、标记价统一，均为范围外，另行立项。
- 本计划完成并验收后，再更新总清单 A12 / B22 的状态。
