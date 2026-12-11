# 账户手续费率设计（A02，仅用于估算）

> 日期：2026-12-11
> 状态：已实现，主会话验收通过
> 关联需求：`docs/references/requirements/2026-12-11-master-unfinished-requirements.md` A02
> 关联工作流：`docs/references/requirements/2026-12-11-parallel-workstreams.md` 工作流 B 第 3 轮
> 关联文档：[API](../api/2026-12-11-account-fee-rate-api.md) · [实施计划](../plans/2026-12-11-account-fee-rate.md)

## 1. 目标与口径

给账户增加一个「每边手续费率」，用于仓位计算与资金桶盈亏的**估算**。

用户 2026-12-11 已确认的口径：

- 费率是**账户级**的，每边一个单一费率，不按交易所、标的或方向区分。
- 只用于**仓位计算**和**资金桶盈亏估算**。
- **不真实扣现金**，不写资金流水，**不回填历史成交**，不改变任何已成交订单或持仓的费用字段。
- 未设置时按默认 `0.0005`（0.05%/边）估算。
- 取值必须是十进制、`0 ≤ feeRate < 1`、最多 8 位小数。

## 2. 数据模型

- 迁移 `V56__account_fee_rate.sql`：`accounts` 增加 `fee_rate NUMERIC(12, 8)`，可空；`NULL` 表示未设置。
- 数据库约束 `chk_accounts_fee_rate`：`fee_rate IS NULL OR (fee_rate >= 0 AND fee_rate < 1)`。
- 实体 `Account.feeRate`（`BigDecimal`），不加默认值；存量账户迁移后为 `NULL`。

费率列单独加在 `accounts`，不新建表：费率是账户属性，且现有账户视图、列表、详情都从同一实体读取。

## 3. 后端 API 行为

### 3.1 创建账户

`POST /api/v1/accounts` 新增可选字段 `feeRate`（字符串）。

- 不传、传 `null` 或空串：账户 `feeRate` 为 `NULL`，按默认费率估算。
- 传值：按第 5 节规则校验；非法返回 `400` + 中文文案。
- 创建响应与后续查询都回显账户的 `feeRate`（`null` 或去尾零的十进制字符串）。

### 3.2 修改账户

`PATCH /api/v1/accounts/{publicId}` 请求体为 `{name?, notes?, feeRate?}`，语义：

| 请求体中的 `feeRate` | 行为 |
| --- | --- |
| 字段不出现 | 不修改 |
| 显式 `null` | 清除（回到未设置，估算用默认 0.0005） |
| 空串 / 纯空白 | 清除 |
| 合法十进制字符串 | 设置为该值 |
| 数字类型（如 `0.001`） | 转成文本后按同一规则校验 |

- 三个字段都未出现时返回 `400`（`NOTHING_TO_UPDATE`，「至少提供 name、notes 或 feeRate 一项」）。
- 修改费率在冻结中的账户上同样允许（与改名称 / 备注一致）。
- 非本人账户返回 `403`；账户不存在返回 `404`。

### 3.3 读取账户

三个视图都带 `feeRate`：

| 接口 | 响应记录 | 字段位置 |
| --- | --- | --- |
| `GET /api/v1/accounts/{publicId}` 及所有新接口返回的账户视图 | `AccountView` | 末尾 `feeRate` |
| `GET /api/v1/paper/accounts`（旧列表） | `AccountSummaryResponse` | 末尾 `feeRate` |
| `GET /api/v1/paper/accounts/{publicId}`（旧详情） | `AccountDetailResponse` | 末尾 `feeRate` |

值一律是去尾零的十进制字符串；未设置为 `null`。前端列表页目前走旧的 `/api/v1/paper/accounts`，因此旧接口也补了该字段。

## 4. 费率的使用位置

### 4.1 仓位计算

`PositionPlanService.toInput` 解析费率，优先级：

1. 请求显式传了 `feeRate`；
2. 否则用账户的 `feeRate`（账户来自 `accountPublicId`，查不到 / 非法 / 缺省时为 `null`）；
3. 都为 `null` 时由 `SizingInput.feeRateOr()` 回退 `DEFAULT_FEE_RATE = 0.0005`。

结果写入 `SizingInput.feeRate`，由 `PositionSizer` 计算：

- 有 `target`：`fees = (入场名义 + 离场名义) × feeRate`，`expectedProfit = 数量 × 目标距离 − fees`；
- 无 `target`：`fees = 入场名义 × feeRate × 2`（按双边估算）；
- `expectedLoss = 数量 × 止损距离 + fees`。

计算响应的 `input.feeRate` 回显**实际使用的费率**（不是请求原值）；保存计划时计划快照的 `input` JSON 也写入同一个值。

这条链路同时覆盖手工计算、保存计划与信号自动建单（`SignalPlanPoller` 走同一服务）。

### 4.2 资金桶盈亏估算

`StrategyAllocationService` 在计算资金桶的已实现盈亏与手续费合计时：

- 按桶所属账户读取 `feeRate`；
- 账户查不到或未设置时回退 `SizingInput.DEFAULT_FEE_RATE`；
- 每笔已成交订单的估算费用为 `数量 × 成交价 × feeRate`，累加进 `fees`，已实现盈亏为 `FIFO 毛盈亏 − fees`。

这里只读账户当前费率，不落库到订单；修改费率后，同一批历史成交的**估算**结果会变化。这是「仅用于估算」口径的直接结果，符合用户确认的「不回填历史成交」。

## 5. 校验规则

统一在 `AccountManagementService.parseOptionalFeeRate`：

| 输入 | 结果 | `message`（业务码） | 中文文案 |
| --- | --- | --- | --- |
| `null` / 空白 | `null`（未设置 / 清除） | — | — |
| 非十进制（如 `abc`） | 拒绝 | `FEE_RATE_INVALID` | `feeRate 必须是十进制数字字符串` |
| 小于 0 | 拒绝 | `FEE_RATE_INVALID` | `feeRate 必须大于等于 0` |
| 大于等于 1 | 拒绝 | `FEE_RATE_INVALID` | `feeRate 必须小于 1` |
| 去掉尾零后小数位超过 8 | 拒绝 | `FEE_RATE_TOO_MANY_DECIMALS` | `feeRate 最多 8 位小数` |

- 用 `new BigDecimal(raw.trim())` 解析：按 Java `BigDecimal` 语法，接受正负号、小数与科学计数法；解析失败按非十进制拒绝。
- 小数位按 `stripTrailingZeros().scale()` 判断：`0.1234567800` 视为 8 位，允许。
- 所有失败都返回 `400`，`code` 固定为 `VALIDATION_ERROR`，`message` 为业务码（`FEE_RATE_INVALID` / `FEE_RATE_TOO_MANY_DECIMALS`），`messageZh` 为对应中文。

## 6. 前端行为

### 6.1 输入与换算

- 界面按**百分数**输入（例如 `0.05` 表示 0.05%）。
- 换算全部用十进制字符串移位，不经过 `Number` 乘法，避免 `0.1 * 0.01` 一类浮点噪声：
  - `rateToPercentInput("0.0005")` → `"0.05"`；
  - `percentInputToRate("0.05")` → `{ ok: true, rate: "0.0005" }`；
  - 空串 → `{ ok: true, rate: null }`（清除）。
- 百分数最多 4 位小数（对应费率 6 位小数）；范围 `[0, 100)`；非数字、多个小数点、指数、逗号等判为非法。
- 范围检查先于精度检查（`100.12345` 报范围错误）。

### 6.2 校验文案

| 原因 | i18n key | 中文 |
| --- | --- | --- |
| 非数字 | `account_fee_rate_invalid` | 不是数字 |
| 超出范围 | `account_fee_rate_range` | 超出范围：须大于等于 0 且小于 100% |
| 小数位过多 | `account_fee_rate_precision` | 小数位过多：最多 4 位小数 |

输入旁常驻提示「留空使用默认费率；只用于仓位计算与盈亏估算，不会实际扣费。」（`account_fee_rate_hint`）。

### 6.3 展示

- 账户列表行与详情头部显示「费率 0.08%」；未设置显示「费率 默认费率」。
- 编辑表单打开时把后端费率换算成百分数回填（`0.0008` → `0.08`）。

### 6.4 保存语义

- 编辑表单里费率只有**被改动**才进入 PATCH 请求体：
  - 改成新值 → 传设置值；
  - 清空 → 传 `null`（请求体含 `feeRate` 键）；
  - 未改动 → 不传 `feeRate` 键（只改名称 / 备注时不受影响）。
- 比较是否改动前先 `normalizeFeeRate` 规范化，`0.00080` 与 `0.0008` 视为相同。
- 历史高精度费率换算成百分数可能超过 4 位输入上限：字段未被用户改动时不拦截精度，避免「只改名称」失败；一旦用户改动则按 4 位规则校验。
- 非法输入时保存按钮禁用、字段标 `aria-invalid`、不发请求。
- 后端返回 `400` 时展示 `messageZh`，表单保持打开便于修正。

## 7. 已知限制

- **不真实扣费。** 费率只参与估算；资金流水、账户现金、订单与持仓都不因费率变化。
- **不回填历史成交。** 修改费率后，资金桶的历史费用按新费率重新估算，不保留当时的费率快照。
- **账户级单一费率。** 不支持按交易所 / 标的 / maker-taker / 方向分别配置。
- **前端百分数最多 4 位。** 后端允许 8 位小数，但界面只能输入 4 位百分数小数（费率 6 位）；更高精度的值可通过 API 设置，界面回填后若不改动不会丢精度。
- **旧后端降级。** 前端以 `GET /api/v1/accounts/options` 是否 404 判断后端是否升级；旧后端下不显示费率输入，也不发 `feeRate` 字段。

## 8. 后续

- 如需精确对账，应把成交时的实际费率快照写入订单 / 成交，而不是读账户当前值。
- 如需按交易所或标的区分费率，需要独立的费率表与匹配规则，不在本轮范围。
