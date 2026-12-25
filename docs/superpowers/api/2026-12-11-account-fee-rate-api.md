# 账户手续费率 API（2026-12-11）

> 对齐设计：[2026-12-11-account-fee-rate-design.md](../specs/2026-12-11-account-fee-rate-design.md)
> 关联需求：A02；关联工作流 B 第 3 轮

本文记录账户级每边手续费率的接口契约：创建 / 修改 / 读取账户时的 `feeRate` 字段，以及它对仓位计算接口与资金桶响应的实际影响。费率只用于估算，不是资金流水，也不改变订单与持仓。

## 1. 创建账户

```
POST /api/v1/accounts
```

请求体（`CreateManagedAccountRequest`）新增可选字段：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `feeRate` | string | 否 | 每边手续费率，十进制字符串，`0 ≤ feeRate < 1`，最多 8 位小数；不传 = 未设置 |

`feeRate` 与其它字段并列，不区分账户类别与模式（OWN / CRYPTO / PAPER / LIVE 都可带）。示例：

```json
{
  "category": "CRYPTO",
  "venue": "BINANCE",
  "name": "费率账户",
  "cash": "10000",
  "feeRate": "0.001"
}
```

成功 `201`，响应为账户视图（`AccountView`），其中 `feeRate` 回显设置值；未设置时为 `null`。

### 1.1 校验错误

非法 `feeRate` 返回 `400`，`code` 为 `VALIDATION_ERROR`，`messageZh` 按原因区分：

| 输入 | 错误码（`message`） | `messageZh` |
| --- | --- | --- |
| 非十进制字符串 | `FEE_RATE_INVALID` | `feeRate 必须是十进制数字字符串` |
| 小于 0 | `FEE_RATE_INVALID` | `feeRate 必须大于等于 0` |
| 大于等于 1 | `FEE_RATE_INVALID` | `feeRate 必须小于 1` |
| 去尾零后超过 8 位小数 | `FEE_RATE_TOO_MANY_DECIMALS` | `feeRate 最多 8 位小数` |

## 2. 修改账户

```
PATCH /api/v1/accounts/{publicId}
```

请求体字段：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `name` | string | 否 | 账户名；出现且为空返回 `400` |
| `notes` | string \| null | 否 | 备注；出现且为 `null` / 空白 = 清除 |
| `feeRate` | string \| null | 否 | 费率；不出现 = 不修改，`null` / 空串 = 清除，其它 = 设置 |

语义细则：

- 至少出现一项；三项都未出现返回 `400`（`NOTHING_TO_UPDATE`，「至少提供 name、notes 或 feeRate 一项」）。
- `feeRate` 字段是否出现由 Controller 从原始 JSON 判定（`body.containsKey("feeRate")`）；字符串按原样校验，数字等其它类型先转文本再走同一校验。
- 冻结中的账户也允许修改。
- 响应为更新后的账户视图。

示例：

```json
{ "feeRate": "0.0012" }
```

```json
{ "feeRate": null }
```

### 2.1 错误

| 状态 | 条件 | `code` | `message` | `messageZh` |
| --- | --- | --- | --- | --- |
| `400` | 三项都未出现 | `VALIDATION_ERROR` | `NOTHING_TO_UPDATE` | 至少提供 name、notes 或 feeRate 一项 |
| `400` | 非法 `feeRate` | `VALIDATION_ERROR` | `FEE_RATE_INVALID` / `FEE_RATE_TOO_MANY_DECIMALS` | 见 1.1 节 |
| `403` | 账户非本人 | `FORBIDDEN` | `Account access denied` | 无权访问该账户 |
| `404` | 账户不存在 | `NOT_FOUND` | `Account not found` | 账户不存在 |

## 3. 账户视图中的 `feeRate`

以下响应记录末尾都新增 `feeRate`（`String`，可空）：

| 记录 | 对应接口 | 说明 |
| --- | --- | --- |
| `AccountView` | `POST /api/v1/accounts`、`GET /api/v1/accounts/{publicId}`、`PATCH /api/v1/accounts/{publicId}`、冻结 / 解冻 / 资金调整 / 授权等返回账户的接口 | 账户管理统一视图 |
| `AccountSummaryResponse` | `GET /api/v1/paper/accounts` | 旧账户列表（前端列表页在用） |
| `AccountDetailResponse` | `GET /api/v1/paper/accounts/{publicId}` | 旧账户详情 |

- 值：去尾零的十进制字符串（`BigDecimal.stripTrailingZeros().toPlainString()`）；未设置为 `null`。
- `AccountView` 字段（按记录顺序）：`publicId`、`name`、`category`、`mode`、`status`、`assetClass`、`currency`、`cash`、`venue`、`balanceSource`、`notes`、`testAccount`、`frozenAt`、`frozenReason`、`authStatus`、`authVerifiedAt`、`authError`、`allocatedAmount`、`createdAt`、`updatedAt`、`feeRate`。
- `AccountSummaryResponse` 在既有字段之后追加 `equity`、`available`、`feeRate`；`AccountDetailResponse` 在既有字段之后追加 `feeRate`。

## 4. 仓位计算接口

费率影响现有接口，不新增端点：

```
POST /api/v1/position-plans/calculate
```

请求体（`CalculatePositionPlanRequest`）的 `feeRate` 字段保持兼容，取值顺序：

1. 请求体显式 `feeRate`；
2. 否则用 `accountPublicId` 对应账户的 `feeRate`；
3. 都为 `null` 时用默认 `0.0005`。

补充：

- `accountPublicId` 缺省、非法或查不到时按 `null` 账户处理，回退默认费率（与 A 股默认整手的宽松口径一致）。
- 请求 `feeRate` 非法（非十进制）返回 `400`，`messageZh` 为「feeRate 不是合法十进制数：…」。

### 4.1 响应回显

响应 `input.feeRate` 为**实际使用的费率**（请求 → 账户 → 默认），去尾零的十进制字符串：

```json
{
  "input": {
    "instrumentId": "BINANCE:SPOT:BTCUSDT",
    "equity": "10000.00",
    "leverage": 2,
    "riskLevel": "MEDIUM",
    "period": "INTRADAY",
    "side": "LONG",
    "stopMode": "PRICE",
    "entry": "100.00",
    "stop": "90.00",
    "target": null,
    "zoneTop": null,
    "zoneBottom": null,
    "buffer": "0.00",
    "feeRate": "0.001"
  }
}
```

`PositionPlanCalculationResponse.InputEcho` 字段顺序：`instrumentId`、`equity`、`leverage`、`riskLevel`、`period`、`side`、`stopMode`、`entry`、`stop`、`target`、`zoneTop`、`zoneBottom`、`buffer`、`feeRate`。

### 4.2 费用计算口径

由 `PositionSizer` 使用 `feeRateOr()`：

| 场景 | `computed.fees` |
| --- | --- |
| 有 `target` | `(入场名义 + 离场名义) × feeRate` |
| 无 `target` | `入场名义 × feeRate × 2` |

`expectedProfit = 数量 × 目标距离 − fees`；`expectedLoss = 数量 × 止损距离 + fees`。

### 4.3 保存计划与自动建单

`POST /api/v1/position-plans`（保存计划）与信号自动建单走同一 `PositionPlanService`：

- 计划快照的 `input` JSON 追加 `feeRate` 键，值为实际使用的费率；
- `computed` 里的 `fees` 按该费率计算。

## 5. 资金桶响应

`GET /api/v1/strategy-allocations?accountPublicId=…` 与 `GET /api/v1/strategy-allocations/{publicId}/stats` 的 `fees`、`realizedPnl`（以及依赖已实现盈亏的汇总值）按桶所属账户的当前费率估算：

- 账户未设置费率或账户查不到时回退 `0.0005`；
- 每笔已成交订单的估算费用为 `数量 × 成交价 × feeRate`。

不新增字段、不改变响应结构。

## 6. 前端约定

- 输入框按百分数填写，提交前换算为小数费率字符串（十进制移位，无浮点噪声）。
- `POST /api/v1/accounts` 只在输入非空时带 `feeRate`。
- `PATCH /api/v1/accounts/{publicId}` 只在费率被改动时带 `feeRate` 键：清除传 `null`，未改动不传。
- 展示用 `formatFeeRate`：`"0.0008"` → `"0.08%"`，空值显示「默认费率」。
- 文案键：`account_fee_rate_label`、`account_fee_rate_placeholder`、`account_fee_rate_hint`、`account_fee_rate_invalid`、`account_fee_rate_range`、`account_fee_rate_precision`、`account_fee_rate_default`、`account_fee_rate_row_label`。
- `data-testid`：`account-fee-rate-row`（列表行）、`account-fee-rate-detail`（详情头部）、`account-fee-rate-input`（编辑输入框）、`account-fee-rate-error`（编辑错误）、`acct-create-fee-rate-error`（创建弹窗错误）、`account-rename-save`（保存按钮，既有）。

## 7. 边界与不变量

- 费率不写资金流水、不改账户 `cash`、不改订单 / 成交 / 持仓的任何费用字段。
- 修改费率只影响之后的估算结果；历史成交不回溯写入费率快照。
- 数据库约束保证存量与直接 SQL 写入也不会出现 `fee_rate < 0` 或 `>= 1`。
- 旧后端（`GET /api/v1/accounts/options` 返回 404）下，前端不显示费率输入、不发 `feeRate` 字段；旧响应缺 `feeRate` 时按未设置处理。
