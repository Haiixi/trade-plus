# 持仓按交易归属（PAPER 交易边界）设计

> 日期：2026-12-19
> 状态：定稿（按用户 2026-12-18 对 D3 的裁决「仅本交易」落地）
> 关联：PIR `2026-12-13-001-crypto-trade-lifecycle` 第 17 轮（AC-4 / D3）
> 关联文档：[API](../api/2026-12-19-trade-position-ownership-api.md)

## 1. 背景与裁决

第 16 轮结束时，PAPER 持仓的可操作身份只有「账户、标的、资金桶、方向」四键。共享同一资金桶的多笔交易（`trade_task_id` 不同）和升级前无法确定归属的存量行混在一起，自动反向、交易详情、停用并平仓都可能越过交易边界：

- 反向信号预平与计划「只平不开」只按账户 + 标的 + 桶选择平仓对象；
- 待成交平仓单判重、复用不限交易；
- 平仓与强制删除按 4 键定位，同桶多行只能 409 或误伤；
- 交易详情的持仓页签按资金桶展示、统计也按整桶计入；
- 停用并平仓按桶选择，且「兼容旧单」的兜底会把同账户 × 同策略 × 同标的的无归属挂单一并撤销。

**D3 裁决（2026-12-18）：「仅本交易」。** 账户与用户所有权仍是访问控制；资金桶仍是共享的额度与统计容器；交易任务 `trade_task_id` 是自动动作的授权与归因边界。不得以同账户、同标的、同策略、同订阅历史、同桶推定为本交易。资金桶可被多个交易共用，同一资金桶不等于同一交易。

## 2. 持仓归属模型与 V66

新增迁移 `V66__positions_trade_task.sql`：

- `positions.trade_task_id BIGINT NULL REFERENCES trade_tasks(id) ON DELETE SET NULL`；
- 索引 `ix_positions_trade_task (trade_task_id)`；
- **不回填**。`NULL` 表示「归属未定」——升级前已存在的存量行，或由没有交易归属的订单（旧信号路由、人工单）形成的行。不得按桶、策略、订阅或历史订单猜测回填。

### 2.1 份额键与执行引擎语义

每个持仓行是一个**份额（share）**，由五键定位：

`(account_id, instrument_id, allocation_id, direction, trade_task_id)`

其中 `allocation_id` 与 `trade_task_id` 都允许 `NULL`，比较一律 NULL 安全（`Objects.equals` / SQL `IS NOT DISTINCT FROM`）。执行引擎（`runtime/python/tradepulse_runtime/execution_engine`）从正在成交的订单读取 `trade_task_id` 并据此定位份额：

- 带 `trade_task_id = X` 的开仓单只写入 X 的份额；带 X 的平仓单只减少 X 的份额，X 份额不足时订单被拒（`insufficient position`），不碰别的份额；
- 不带 `trade_task_id` 的订单只作用于 `trade_task_id IS NULL` 的份额；没有无归属份额的平仓单会被拒；
- 强平单带上被强平行自己的 `trade_task_id`；
- 同一交易、同方向、同桶的加仓仍按加权成本合并到该交易自己的份额行。

因此 Java 侧有一条硬规则：**任何平仓单要平哪个份额，就必须在下单落库时带上那个份额的 `allocation_id` 和 `trade_task_id`，且数量不得超过该份额。** 归属必须在订单**首次落库前**写全，不能依赖调用方事后补写——市价单在补写前就可能被引擎认领。

## 3. 各入口规则

| 入口 | 选份额规则 | 订单归属时机 |
| --- | --- | --- |
| 信号反向预平 `SignalPlanPoller.closeOppositeLong` | 只取 `tradeTaskId == ctx.tradeTaskId()` 的同账户、同标的、反向、数量 > 0 的份额（不限桶）；本交易没有份额 → 不预平，按原有规则生成计划 | 逐份额调用内部入口，落库即带该份额的桶与 `ctx.tradeTaskId()` |
| 计划执行 `PositionPlanService` | 开仓恒按计划开仓；反向只平仓只取计划 `tradeTaskId` 且同桶（NULL 安全相等）的反向份额，`closeQty = min(计划数量, 本份额数量)`；同桶同交易出现多行属于数据异常，记日志并失败关闭，绝不在多行里任选 | 开仓单与只平仓单都在首次落库前写入桶与 `plan.tradeTaskId` |
| 待成交平仓单复用 | `pendingCloseOrder` 只匹配同账户、标的、方向、NEW、开平为 CLOSE（旧单 `side = SELL`）且订单的桶与 `trade_task_id` 都与计划 NULL 安全相等的单；计划无桶时只匹配无桶单。复用不改写既有订单任何归属 | 命中直接复用；未命中新建 |
| 人工平仓 `PaperPositionService.closePosition` | 按第 4 节消歧解析目标份额；订单落库即带该份额的桶与 `trade_task_id` | 落库即写全 |
| 内部按份额平仓 `closePositionShare` | 调用方已持有本交易份额行（预平、计划只平仓、停用并平仓） | 落库即写全 |
| 待成交判重 `hasPendingCloseOrder` | 同账户、标的、方向、NEW、CLOSE（旧单 side=SELL），且订单的桶与 `trade_task_id` 都与份额 NULL 安全相等 | — |
| 停用并平仓 `TradeTaskService.disable` | 本交易持仓 = 账户 × 本交易标的 × `tradeTaskId == task.getId()` 且数量 > 0（多空都算），不再按桶；只撤销 `trade_task_id == task.getId()` 的 NEW 模拟单，**删除**按账户 × 策略 × 标的猜测撤销无归属挂单的兜底 | 逐份额调用内部入口，落库即带归属 |
| 交易详情 `TradeTaskQueryService.positions` | 只返回 `tradeTaskId == task.getId()` 且标的等于本交易标的的份额行；不再按 `allocationPublicId` 过滤 | — |
| 交易详情统计 `usedAmount` / `unrealizedPnl` | 只统计本交易份额行（占用 = Σ 数量 × 均价）；资金桶自身统计接口保持整桶口径不动 | — |
| 通用下单 `PaperService.doCreateOrder` | 推断或显式为 CLOSE 且未指定份额：恰好 1 个候选 → 订单带该行的桶与 `trade_task_id`；多于 1 个 → 409；0 个 → 保持旧行为（订单不带归属，由引擎拒单，不新增 404） | 落库即写全；`clientOrderId` 幂等命中既有订单时不改写既有归属 |
| 持仓视图 `PaperPositionViewService` | 有归属行的止损止盈计划与成交来源统计只取同一交易；无归属行保持现有取法；归属交易 publicId / 名称按批解析 | — |

本交易在同账户同标的有反向份额时，至多按 `min(计划数量, 本交易可用数量)` 只平仓，不把别交易数量计入；本交易没有反向份额时不平、也不走错只平仓分支，后续按原有派发与风控规则处理。

## 4. 人工消歧与无归属存量

`PaperService.requireCloseTarget`（`PaperPositionService` 与通用下单共用）：

- **指定 `positionId`**：取该行；不存在 / 不属于本账户 / 数量为 0 → 404；标的、方向或（若给定）资金桶与请求不一致 → 400。
- **未指定 `positionId`**：候选 = 该账户、标的、方向、数量 > 0 的行，给了资金桶时再按桶过滤。恰好 1 行 → 用它；0 行 → 404；多于 1 行 → 409，中文提示「该标的该方向存在多笔持仓（分属不同交易或归属未定），请指定持仓 positionId」。
- 通用下单的 CLOSE 分支多候选 → 409，不得任选一行；0 候选保持旧行为（不新增 404）。
- 强制删除（仅测试账户）同步支持可选 `positionId`，多候选 409、只删选中行。

无归属存量行保持 `trade_task_id = NULL`：有交易归属的反向信号与计划只平仓不会选择或关闭它们；有交易归属的平仓单不会触碰它们；用户显式人工平仓在只有一个候选时仍可用，多候选时用 `positionId` 指定。无归属行不出现任何交易的持仓页签，也不被任何交易的停用并平仓关闭。旧式无交易 / 无桶订单的兼容口径不能反过来让自动交易越过交易边界。

没有交易归属的信号（旧式订阅）与手动计划（`trade_task_id` 为空）只作用于无归属份额，与升级前行为一致；它们同样不触碰任何有交易归属的份额。

## 5. 接口字段与前端

- `PositionResponse` 末尾追加：`positionId`（持仓行 id）、`tradeTaskPublicId`、`tradeTaskName`（无归属时后两者为 null）；字段只增不改。
- `ClosePositionRequest` 末尾追加可空 `positionId`，保留 2 参 / 4 参兼容构造；强制删除接口新增可选查询参数 `positionId`。
- 通用下单 `CLOSE` 解析到单一候选时，订单落库带该份额的桶与 `trade_task_id`。
- 前端：`Position` 类型追加三个可空字段；`positionRowKey` 优先使用 `positionId`（缺失回退旧键）；同标的同方向同桶多行显示归属交易名或「未归属」；平仓弹窗与强制删除在持仓带 `positionId` 时一并提交；交易详情持仓页签复用同一响应类型。
- `PaperService.resolveOrderIntent` 对 CLOSE 按目标份额行取杠杆，定位不到才用请求值；`maxPositionValuePerInstrument` 对默认桶该方向的多行求和；`PositionRepository` 的 4 键 `Optional` 查询改为 List，确保编译期暴露所有调用点。

## 6. 部署顺序与兼容边界

1. **先部署 V66 迁移与 Java 服务**（Java 侧按五键读写、选择份额，并在订单落库前写全归属）；
2. **再升级 Python 执行引擎**（按 `trade_task_id` 定位份额并支持强平单携带归属）；
3. **重跑执行引擎角色脚本** `tradepulse-bootstrap/scripts/create_runtime_executor_role.sql`：新增 `positions` 的 `DELETE`。引擎在份额全部平掉或强平时删除持仓行，原脚本只授了 `SELECT / INSERT / UPDATE`；按原脚本初始化的引擎在平仓成交时被拒并持续重试，这一缺口与本轮改动无关，由本轮的真实链路探测发现并补齐。

升级前（V66 已执行但引擎未升级）的持仓保持 `trade_task_id = NULL`（归属未定），升级后不会自动归属给任何交易；升级瞬间在途的平仓单可能因份额不足被拒（`insufficient position`），需要重新发起。旧式无交易归属的订单与持仓继续按 NULL 份额语义工作，但不会被自动交易关闭。

## 7. 非目标与剩余风险

- 不改造资金桶的额度 / 统计模型（仍按整桶口径）；不新增持仓唯一约束，沿用引擎单线程认领「先查后写」的约定，只加 `trade_task_id` 索引。
- 不改变 LIVE 影子路径、风控阈值、熔断 / 冷静期规则。
- 升级前存量持仓不回填归属；如需迁移只能由用户显式确认，不在本轮范围。
