# 加密现货下单量元数据 API（2026-12-11）

> 对齐设计：[2026-12-11-instrument-trading-filters-design.md](../specs/2026-12-11-instrument-trading-filters-design.md)
> 关联需求：A08；关联工作流 B 第 3 轮

本项**没有新增对外接口**。本文记录：表结构、配置项、刷新触发点，以及它对既有仓位计算接口入参优先级的实际影响。

## 1. 表结构

迁移 `V57__instrument_trading_filters.sql`：

```sql
CREATE TABLE instrument_trading_filters (
    id            BIGSERIAL PRIMARY KEY,
    instrument_id VARCHAR(64)    NOT NULL UNIQUE
        REFERENCES instruments (instrument_id) ON DELETE CASCADE,
    min_qty       NUMERIC(36, 18) NOT NULL,
    qty_step      NUMERIC(36, 18) NOT NULL,
    min_notional  NUMERIC(28, 8),
    source        VARCHAR(64)    NOT NULL,
    synced_at     TIMESTAMPTZ    NOT NULL DEFAULT NOW()
);
```

| 列 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | `BIGSERIAL` | 主键 | 内部 id |
| `instrument_id` | `VARCHAR(64)` | `NOT NULL UNIQUE`，外键 `instruments.instrument_id` `ON DELETE CASCADE` | 标的标识；随标的删除级联清理 |
| `min_qty` | `NUMERIC(36, 18)` | `NOT NULL` | 最小下单数量（Binance `LOT_SIZE.minQty` / OKX `minSz`） |
| `qty_step` | `NUMERIC(36, 18)` | `NOT NULL` | 数量步长（Binance `LOT_SIZE.stepSize` / OKX `lotSz`） |
| `min_notional` | `NUMERIC(28, 8)` | 可空 | 最小名义金额（Binance `NOTIONAL` / `MIN_NOTIONAL`）；OKX 为 `NULL` |
| `source` | `VARCHAR(64)` | `NOT NULL` | `BINANCE_EXCHANGE_INFO` 或 `OKX_INSTRUMENTS` |
| `synced_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 最近一次刷新时间 |

不含 `tick_size`：最小变动价位属于迁移 `V55`（另一条线），本表不存。

实体 `InstrumentTradingFilter` 与列的对应（字段名 → 列名）：`id` → `id`、`instrumentId` → `instrument_id`、`minQty` → `min_qty`、`qtyStep` → `qty_step`、`minNotional` → `min_notional`、`source` → `source`、`syncedAt` → `synced_at`。交易所客户端返回的记录 `CryptoExchangeInfoClient.FetchedTradingFilter` 字段为 `instrumentId`、`minQty`、`qtyStep`、`minNotional`，落库前由服务层补 `source` 与 `syncedAt`。

## 2. 配置项

| 配置键 | 默认值 | 作用 |
| --- | --- | --- |
| `tradepulse.marketdata.trading-filter-refresh-enabled` | `true` | 每日全量刷新开关；`false` 时 `refreshDaily()` 直接返回 |
| `tradepulse.marketdata.trading-filter-refresh-cron` | `0 20 3 * * *`（UTC） | 每日全量刷新的 cron |

测试上下文（`tradepulse-bootstrap/src/test/resources/application.properties`）设置 `tradepulse.marketdata.trading-filter-refresh-enabled=false`，保证测试不访问外网。

Binance / OKX 的 HTTP 地址沿用既有 `tradepulse.marketdata.binance-rest-base-url` / `okx-rest-base-url`；交易规则客户端自己叠加 5 秒连接 / 10 秒读取超时。

## 3. 数据来源

| 交易所 | 请求 | 解析字段 |
| --- | --- | --- |
| Binance 现货 | `GET /api/v3/exchangeInfo` | `symbols[].filters[]`：`LOT_SIZE.minQty` / `LOT_SIZE.stepSize`；`NOTIONAL.minNotional`（需 `applyMinToMarket=true`）或 `MIN_NOTIONAL.minNotional`（需 `applyToMarket=true` 或 `applyMinToMarket=true`） |
| OKX 现货 | `GET /api/v5/public/instruments?instType=SPOT` | `data[].minSz` / `data[].lotSz`；无最小名义 |

落库 `instrument_id`：

- Binance：`BINANCE:SPOT:` + `symbol` 大写；
- OKX：`OKX:SPOT:` + `instId` 大写。

不产出规则行的情形：缺 `LOT_SIZE`（Binance）或 `minQty` / `stepSize`（`minSz` / `lotSz`）缺失 / 非正数 / 无法解析。OKX 响应 `code != "0"` 时抛错，由服务层记日志并跳过。

## 4. 刷新触发点

| 触发 | 时机 | 行为 |
| --- | --- | --- |
| 行情同步兜底 | `CryptoSyncService.sync` 中 `productType = SPOT` 且标的 upsert 之后 | 事务提交后调用 `ensureForInstrumentAfterCommit`：该标的没有规则行、且所在交易所 10 分钟内未尝试过，才批量刷新该交易所 |
| 每日全量 | 默认 UTC 03:20（配置项可改 / 可关） | `refreshDaily()` 依次 `refreshVenue("BINANCE")`、`refreshVenue("OKX")` |

批量刷新规则：

- 一次请求拿全量规则，只与库里「`assetClass = CRYPTO` + `productType = SPOT` + 该交易所」的标的匹配后 upsert；
- 使用 `INSERT … ON CONFLICT (instrument_id) DO UPDATE`，重复刷新更新同一行；
- 规则写入在 `REQUIRES_NEW` 独立事务里；
- 任何异常都只记 `warn` 日志并返回 0，不向调用方抛出；同一交易所 10 分钟内不重复兜底刷新（内存态，单实例）。

## 5. 对仓位计算接口的影响

接口路径与请求 / 响应结构不变：

```
POST /api/v1/position-plans/calculate
```

`CalculatePositionPlanRequest` 的既有字段 `minQty`、`qtyStep`、`minNotional` 语义不变，取值优先级改为（按代码执行顺序）：

1. 请求显式传值；
2. A 股账户在 `minQty` 与 `qtyStep` 都未传时套用 100 / 100 的整手默认；
3. 仍为空的字段用该标的的规则行补；
4. 没有规则行时三项都不生效。

| 请求字段 | 不传时（加密现货，有规则行） | 不传时（无规则行） |
| --- | --- | --- |
| `minQty` | 规则行 `min_qty` | 不检查 `MIN_QTY`（A 股账户除外，见下） |
| `qtyStep` | 规则行 `qty_step` | 不取整（A 股账户除外） |
| `minNotional` | 规则行 `min_notional`；为 `NULL` 时不检查 | 不检查 `MIN_NOTIONAL` |

A 股账户（`assetClass = CN_STOCK`）且 `minQty`、`qtyStep` 都未传时，仍按 100 股整手：`minQty = 100`、`qtyStep = 100`。账户查不到 / `accountPublicId` 非法时不套 A 股默认，也不报错。

### 5.1 检查码

沿用现有检查码，不新增：

| 检查码 | 触发条件 | 说明 |
| --- | --- | --- |
| `MIN_QTY` | `minQty` 非空且 `> 0`，且结果数量 `< minQty` | 数量不达标 |
| `MIN_NOTIONAL` | `minNotional` 非空且 `> 0`，且结果名义 `< minNotional` | 名义不达标；OKX 规则行为 `NULL` 时不生成该项 |

`computed.qty` 会按 `qtyStep` 向下取整；`computed.theoreticalQty` 保留取整前的值，便于解释「为什么取整后小于最小下单量」。

### 5.2 保存计划与自动建单

`POST /api/v1/position-plans` 保存计划、信号自动建单（`SignalPlanPoller`）走同一个 `PositionPlanService`，因此同样按规则行补参、按步长取整并生成 `MIN_QTY` / `MIN_NOTIONAL` 检查。

## 6. 与其它模块的边界

- 不改变 `instruments` 表结构与写入点（4 个 JPA 写入点、离线导入脚本均不受影响）。
- 不改变执行引擎（`runtime/python`）的校验；本项只影响后端仓位计算。
- 拉取或落库失败不影响行情同步：`CryptoSyncService` 的标的与 K 线写入不因规则刷新失败而回滚（兜底刷新在事务提交后执行，且自身捕获异常）。
- 规则行随标的删除级联清理（外键 `ON DELETE CASCADE`）。

## 7. 运维提示

- 每日刷新日志：`交易规则刷新完成：venue=…, matched=…`；失败日志：`交易规则批量刷新失败（已跳过）` / `交易规则兜底刷新失败（已跳过）`。
- 新上线一个交易所现货标的后，若规则行缺失，可等待下一次行情同步（10 分钟冷却后）或每日全量刷新；测试环境可关闭每日刷新。
- 表行数应约等于库里 Binance / OKX 现货标的数；出现大量缺失时优先检查交易所接口可达性与响应格式。
