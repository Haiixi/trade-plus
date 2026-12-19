# 持仓按交易归属（PAPER 交易边界）接口变更

> 日期：2026-12-19
> 关联设计：[持仓按交易归属设计](../specs/2026-12-19-trade-position-ownership-design.md)
> 关联迁移：`V66__positions_trade_task.sql`

## 1. 总览

本批不新增端点，只追加字段与消歧参数，并收紧自动动作的作用域：

- 持仓响应末尾追加 `positionId`、`tradeTaskPublicId`、`tradeTaskName`（字段只增不改，旧客户端忽略即可）；
- 人工平仓请求体末尾追加可空 `positionId`；强制删除持仓接口追加可选查询参数 `positionId`；
- 多候选（同账户、同标的、同方向、数量 > 0，给了桶则再按桶过滤）未指定 `positionId` 时统一 409，中文提示「该标的该方向存在多笔持仓（分属不同交易或归属未定），请指定持仓 positionId」；
- 交易详情持仓页签只返回本交易归属的份额行；交易详情 `usedAmount` / `unrealizedPnl` 只计本交易份额；资金桶统计接口保持整桶口径；
- 停用交易只撤销 `trade_task_id == 本交易` 的 NEW 模拟挂单，不再撤销同账户 × 策略 × 标的的无归属挂单；
- 没有交易归属的信号与手动计划（`trade_task_id` 为空）只作用于无归属份额，与升级前一致，不触碰任何有交易归属的份额。

## 2. 持仓响应 `PositionResponse`

用于 `GET/PATCH /api/v1/paper/accounts/{publicId}`、`PUT /api/v1/paper/accounts/{publicId}/test-account` 的 `positions[]`，以及 `GET /api/v1/trade-tasks/{publicId}/positions` 的分页 `items[]`。

在现有字段（含 `allocationPublicId`）之后追加：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `positionId` | number | 持仓行 id；人工平仓 / 强制删除消歧用 |
| `tradeTaskPublicId` | string \| null | 归属交易 publicId；无归属（`trade_task_id` 为 NULL）为 `null` |
| `tradeTaskName` | string \| null | 归属交易名称；无归属为 `null` |

计算口径补充：

- 有归属行的 `stopPrice` / `targetPrice` 取同一交易在账户 + 标的 + 方向、优先同桶的最近一次 EXECUTED 计划；无归属行保持现有取法；
- 有归属行的 `sourceFillCount` / `firstFillAt` / `lastFillAt` 只统计同一交易订单的成交；无归属行保持现有取法；
- 归属交易 publicId / 名称批量解析，不按行逐次查询。

## 3. 平仓接口

```
POST /api/v1/paper/accounts/{publicId}/positions/{instrumentId}/close
```

请求体可省略。在 `price`、`quantity`、`direction`、`allocationPublicId` 之后追加：

| 字段 | 类型 | 必填 | 取值 | 说明 |
| --- | --- | --- | --- | --- |
| `positionId` | number | 否 | 正整数 | 目标持仓行 id；多候选时用于显式消歧 |

定位规则：

1. 传了 `positionId`：取该行；不存在 / 不属于该账户 / 数量为 0 → 404「该账户没有这个标的的持仓」；标的、方向或给定资金桶与请求不一致 → 400；
2. 未传 `positionId`：候选 = 该账户、标的、方向、数量 > 0 的行，给了 `allocationPublicId` 再按桶过滤；
3. 唯一候选 → 使用该行；0 候选 → 404「该账户没有这个标的的持仓」；多候选 → 409「该标的该方向存在多笔持仓（分属不同交易或归属未定），请指定持仓 positionId」。

响应与错误：

- 成功 201 与 `OrderResponse`；订单在落库前即带目标份额的 `allocation_id` 与 `trade_task_id`（无归属份额则为 `null`）；落库杠杆取目标份额行的杠杆；
- 数量、价格、A 股整手校验不变；
- 待成交平仓单判重按份额：同账户、标的、方向、NEW、CLOSE（旧单 side=SELL），且订单的桶与 `trade_task_id` 都与目标份额 NULL 安全相等；本交易自己的待成交单仍 409「已有一笔平仓单在等待成交，请稍候」，别的交易或无归属的待成交单不挡本份额。

### 3.1 通用下单 `POST /api/v1/paper/orders` 的 CLOSE 行为

- 推断或显式为 `CLOSE` 且未指定份额：恰好 1 个候选 → 订单带该份额的桶与 `trade_task_id`；多候选 → 409（不任选一行）；0 候选保持旧行为（订单不带归属，由引擎按 `insufficient position` 拒单，不新增 404）；
- `clientOrderId` 幂等命中既有订单时返回既有订单，不改写其桶或交易归属。

## 4. 强制删除持仓

```
DELETE /api/v1/paper/accounts/{publicId}/positions/{instrumentId}?direction=LONG&allocationPublicId=...&positionId=123
```

新增可选查询参数 `positionId`（正整数）。定位规则与平仓一致：指定 `positionId` 时只删该行（404 / 400 规则同步）；未指定时唯一候选可用、多候选 409，不再按桶任意选择。仅测试账户可用。

## 5. 交易详情持仓页签

`GET /api/v1/trade-tasks/{publicId}/positions`

- 只返回 `trade_task_id == 本交易` 且标的等于本交易标的的持仓行（多空都算）；
- 同桶其他交易的份额与归属未定（`trade_task_id` 为 NULL）的存量行都不返回；
- `items[]` 沿用 `PositionResponse`，每行带 `positionId`、`tradeTaskPublicId`、`tradeTaskName`。

## 6. 交易停用 `POST /api/v1/trade-tasks/{publicId}/disable`

- `closePositions = true` 时，只对本交易自己的份额行（账户 × 本交易标的 × `trade_task_id == task.getId()` 且数量 > 0）逐行平仓；每笔平仓单落库即带该份额的桶与 `trade_task_id`；
- 只撤销 `trade_task_id == task.getId()` 的 NEW 模拟挂单；同账户 × 策略 × 标的但无交易归属的 NEW 挂单保持 `NEW`，别的交易 / 标的也不受影响；
- 共享桶的其他交易持仓与交易状态不受影响；桶的 `usedAmount` 在成交后只按实际释放的份额减少。

## 7. 前端字段与行键

- `Position` 增加可选 `positionId`、`tradeTaskPublicId`、`tradeTaskName`；
- `positionRowKey` 优先输出 `{instrumentId}-{LONG|SHORT}-pos-{positionId}`（`positionId` 缺失时回退旧的 `{instrumentId}-{direction}[-{allocationPublicId}]`）；
- 同标的同方向同桶的多行显示归属交易名（无交易名为 publicId，无归属显示「未归属」）；
- 平仓弹窗与强制删除在持仓带 `positionId` 时一并提交该字段。

## 8. 部署与兼容

1. 先执行 V66 并部署 Java；
2. 再升级 Python 执行引擎（按 `trade_task_id` 定位份额、强平单带归属）；
3. 重跑执行引擎角色脚本 `tradepulse-bootstrap/scripts/create_runtime_executor_role.sql`：补上 `positions` 的 `DELETE`。引擎在份额全部平掉或强平时删除持仓行，原脚本只授了 `SELECT / INSERT / UPDATE`，按原脚本初始化的引擎会在平仓成交时报 `permission denied for table positions` 并持续重试。

V66 不回填存量：升级前的持仓保持 `trade_task_id = NULL`（归属未定），不会被任何自动动作关闭或计入交易详情；升级瞬间在途的平仓单可能因份额不足被拒，需要重新发起。
