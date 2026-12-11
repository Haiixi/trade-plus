# 加密现货下单量元数据设计（A08）

> 日期：2026-12-11
> 状态：已实现，主会话验收通过
> 关联需求：`docs/references/requirements/2026-12-11-master-unfinished-requirements.md` A08
> 关联工作流：`docs/references/requirements/2026-12-11-parallel-workstreams.md` 工作流 B 第 3 轮
> 关联文档：[API](../api/2026-12-11-instrument-trading-filters-api.md) · [实施计划](../plans/2026-12-11-instrument-trading-filters.md)

## 1. 目标与口径

给加密现货标的补一份「交易规则元数据」：最小下单量、数量步长、最小名义金额，供仓位计算使用，避免算出的数量 / 名义低于交易所要求。

用户 2026-12-11 已确认的口径：

- **只对加密现货标的生效。**
- 标的不在 Binance、OKX 两个交易所的范围内时没有元数据，**跳过检查**。
- 数量或名义不达标时沿用现有的 `MIN_QTY`、`MIN_NOTIONAL` 检查码，不新增检查码。
- 规则取不到、拉取失败或落库失败时只记日志，不影响行情同步。

本项**不新增对外接口**；改动落在行情同步的兜底刷新、每日定时刷新，以及仓位计算接口的入参优先级。

## 2. 数据模型

迁移 `V57__instrument_trading_filters.sql` 新建 `instrument_trading_filters`，一个标的至多一行：

| 列 | 类型 | 约束 | 含义 |
| --- | --- | --- | --- |
| `id` | `BIGSERIAL` | 主键 | 内部 id |
| `instrument_id` | `VARCHAR(64)` | `NOT NULL UNIQUE`，外键 `instruments(instrument_id) ON DELETE CASCADE` | 标的标识 |
| `min_qty` | `NUMERIC(36, 18)` | `NOT NULL` | 最小下单数量（Binance `LOT_SIZE.minQty` / OKX `minSz`） |
| `qty_step` | `NUMERIC(36, 18)` | `NOT NULL` | 数量步长（Binance `LOT_SIZE.stepSize` / OKX `lotSz`） |
| `min_notional` | `NUMERIC(28, 8)` | 可空 | 最小名义金额（Binance `NOTIONAL` / `MIN_NOTIONAL`）；OKX 不提供时为 `NULL` |
| `source` | `VARCHAR(64)` | `NOT NULL` | `BINANCE_EXCHANGE_INFO` 或 `OKX_INSTRUMENTS` |
| `synced_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 最近一次刷新时间 |

- 不包含 `tick_size`：最小变动价位属于另一条线（迁移 `V55`），本表不重复存。
- 独立建表而不是给 `instruments` 加列：避免给 4 个 JPA 写入点与离线导入脚本增加列，也避免规则缺失时污染主数据。
- 实体 `InstrumentTradingFilter`（`@Entity`，`@Getter`/`@Setter`，受保护无参构造 + 公开构造器）。
- 仓储 `InstrumentTradingFilterRepository`：`findByInstrumentId` + 原生 `upsert`（`INSERT … ON CONFLICT (instrument_id) DO UPDATE`），并发写入同一标的时由数据库去重。

## 3. 数据来源与解析

| 交易所 | 接口 | 最小数量 | 步长 | 最小名义 |
| --- | --- | --- | --- | --- |
| Binance 现货 | `GET /api/v3/exchangeInfo` | `LOT_SIZE.minQty` | `LOT_SIZE.stepSize` | `NOTIONAL.minNotional`（`applyMinToMarket=true`），否则 `MIN_NOTIONAL.minNotional`（`applyToMarket=true` 或 `applyMinToMarket=true`） |
| OKX 现货 | `GET /api/v5/public/instruments?instType=SPOT` | `minSz` | `lotSz` | 接口不提供，恒为 `NULL` |

解析规则：

- Binance：缺 `LOT_SIZE`，或 `minQty` / `stepSize` 缺失、非正数的标的不产出规则；`NOTIONAL` 未打开 `applyMinToMarket`、`MIN_NOTIONAL` 未打开 apply 开关时，`minNotional` 留空。
- OKX：响应 `code` 不是 `"0"` 时抛 `IllegalStateException`，由服务层记日志并跳过；`minSz` / `lotSz` 缺失或非正数的标的不产出规则。
- 落库标的形态：Binance 为 `BINANCE:SPOT:<SYMBOL大写>`，OKX 为 `OKX:SPOT:<instId大写>`。
- 空 payload 返回空列表；网络 / 超时 / 解析异常原样上抛给服务层统一处理。
- 请求走带超时的 `RestClient`：连接 5 秒、读取 10 秒。

## 4. 刷新触发与安全口径

### 4.1 行情同步后的兜底刷新

`CryptoSyncService.sync` 在现货标的 upsert 之后调用 `InstrumentTradingFilterService.ensureForInstrumentAfterCommit(instrumentId, venue)`：

- 只有 `productType = SPOT` 才调用；SWAP 不触发。
- 有活动事务时注册 `afterCommit` 回调，保证新标的已提交、批量刷新能查到它；无活动事务时直接执行。
- `ensureForInstrument` 的行为：
  1. 该标的已有规则行 → 直接返回；
  2. 同一交易所在 10 分钟冷却内已尝试过 → 直接返回（成功失败都计数，避免故障时反复打交易所）；
  3. 否则标记尝试时间，按交易所批量刷新。

### 4.2 每日全量刷新

`InstrumentTradingFilterService.refreshDaily()`：

- `@Scheduled(cron = "${tradepulse.marketdata.trading-filter-refresh-cron:0 20 3 * * *}", zone = "UTC")`，默认每天 UTC 03:20。
- 开关 `tradepulse.marketdata.trading-filter-refresh-enabled`（默认 `true`）：为 `false` 时直接返回。
- Binance 与 OKX 各自独立刷新，任一失败不影响另一个。

### 4.3 批量刷新与落库

`refreshVenue(venue)` 与内部 `refreshVenueInternal`：

- 只接受 `BINANCE` / `OKX`（大小写不敏感）；其它交易所返回 0。
- 一次请求拿全量规则，与库里该交易所的「加密货币 + `SPOT`」标的匹配后 upsert；交易所返回但库里没有的标的、以及 SWAP 标的不写行。
- 规则写入在独立事务（`REQUIRES_NEW`）里执行：失败不会污染调用方的行情同步事务。
- 任何网络 / 解析 / 落库异常都在服务层捕获并记 `warn` 日志，返回 0，不向调用方抛出。
- 同一交易所的刷新用内存锁串行化，避免并发批量刷新。

### 4.4 测试上下文

`tradepulse-bootstrap/src/test/resources/application.properties` 设置 `tradepulse.marketdata.trading-filter-refresh-enabled=false`，测试不访问外网；需要时直接调 `refreshVenue`。`CryptoSyncApiTest` 用 `@MockitoBean CryptoExchangeInfoClient` 阻断同步后的兜底刷新。

## 5. 仓位计算中的使用

`PositionPlanService.toInput` 的取值顺序（以代码实际执行顺序为准）：

1. 请求显式传了 `minQty` / `qtyStep` / `minNotional` 的字段，以请求为准；
2. A 股 100 股整手的默认逻辑不变：仅当 `minQty` 与 `qtyStep` 都未传、且账户 `assetClass = CN_STOCK` 时套用 `100 / 100`；
3. 仍为空的字段用 `instrument_trading_filters` 对应标的的规则行补；
4. 没有规则行时，三项都不生效，行为与改动前一致。

补充：

- 规则查询在 `instrumentId` 非空且至少有一项参数缺失时执行；账户查不到 / `accountPublicId` 非法时不报错，保持宽松行为。
- 规则行只由加密现货标的产生，因此实际上只影响加密现货；A 股等其它标的不会命中规则行。
- `minQty` / `qtyStep` / `minNotional` 只影响数量取整与两项检查，不改变风险预算、杠杆、止损距离等其它计算。
- 检查沿用 `PositionChecks` 的既有检查码：`MIN_QTY`（数量小于最小下单量）、`MIN_NOTIONAL`（名义小于最小名义）；`minNotional` 为 `NULL`（OKX）时该项检查不生成。

### 5.1 对请求字段的影响

`POST /api/v1/position-plans/calculate` 与保存计划使用同一个 `CalculatePositionPlanRequest`，字段 `minQty`、`qtyStep`、`minNotional` 语义不变，只是「不传」时可能由规则行补值：

| 字段 | 不传时 |
| --- | --- |
| `minQty` | 有规则行取规则值；A 股账户且 `qtyStep` 也未传时取 100；否则不检查 |
| `qtyStep` | 有规则行取规则值；A 股账户且 `minQty` 也未传时取 100；否则不取整 |
| `minNotional` | 有规则行且规则值非空时取规则值；否则不检查 |

显式传值时不会与规则行合并或取大：请求值直接覆盖对应字段。

## 6. 已知限制

- **只覆盖 Binance / OKX 现货。** 其它交易所、合约（SWAP）、A 股没有规则行，检查跳过。
- **OKX 没有最小名义。** `min_notional` 恒为 `NULL`，`MIN_NOTIONAL` 检查不生成。
- **规则不是实时。** 兜底刷新只在标的首次入库后触发一次；之后依赖每日全量刷新把规则更新到最新。
- **内存态节流。** 10 分钟冷却与交易所锁是单实例内存态；多实例部署时各自独立节流。
- **不参与下单校验。** 本项只影响仓位计算的数量与检查；执行引擎的下单链路不在本轮改动范围。
- **拉取失败静默。** 失败只记日志，没有告警或重试队列；下一次行情同步（10 分钟后）或每日定时会再次尝试。

## 7. 后续

- 如需更及时更新规则，可缩短每日刷新周期或增加按需刷新接口。
- 如需覆盖合约，需要在数据源与表结构上区分产品类型，另行设计。
