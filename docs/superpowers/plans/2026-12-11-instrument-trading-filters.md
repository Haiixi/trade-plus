# 加密现货下单量元数据实施计划（2026-12-11）

> 设计：[2026-12-11-instrument-trading-filters-design.md](../specs/2026-12-11-instrument-trading-filters-design.md) · 接口：[2026-12-11-instrument-trading-filters-api.md](../api/2026-12-11-instrument-trading-filters-api.md)
> 工作流：B（第 3 轮）· 分支：`features/261211-track-b-platform` · 状态：已实现并验收通过

## 1. 目标

- 新建 `instrument_trading_filters` 表，存加密现货标的的最小下单量、数量步长、最小名义。
- 规则来自 Binance 现货 `exchangeInfo` 与 OKX 现货 `public/instruments`。
- 行情同步在现货标的入库后做兜底刷新；另有每日定时全量刷新。
- 仓位计算：请求显式传了 `minQty` / `qtyStep` / `minNotional` 时以请求为准，缺的才用规则行补；A 股 100 股整手逻辑不变；没有规则行时行为与改动前一致。
- 任何拉取或落库失败只记日志、不影响行情同步；规则写入在独立事务里。
- 标的不在 Binance / OKX 范围时没有元数据，跳过检查；不达标沿用 `MIN_QTY`、`MIN_NOTIONAL` 检查码。

## 2. 涉及模块

| 动作 | 路径 | 内容 |
| --- | --- | --- |
| 新增 | `tradepulse-bootstrap/src/main/resources/db/migration/V57__instrument_trading_filters.sql` | 新表、注释、级联外键 |
| 新增 | `tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/domain/InstrumentTradingFilter.java` | 实体 |
| 新增 | `tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/repo/InstrumentTradingFilterRepository.java` | 按标的查询 + 原生 upsert |
| 新增 | `tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/adapter/CryptoExchangeInfoClient.java` | 拉取与解析 Binance / OKX 规则 |
| 新增 | `tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/service/InstrumentTradingFilterService.java` | 兜底刷新、批量刷新、每日定时 |
| 修改 | `tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/service/CryptoSyncService.java` | 现货标的 upsert 后注册 afterCommit 兜底刷新 |
| 修改 | `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java` | `toInput` 用规则行补缺失的 `minQty` / `qtyStep` / `minNotional` |
| 新增 | `tradepulse-bootstrap/src/test/java/com/tradepulse/marketdata/adapter/CryptoExchangeInfoClientTest.java` | 解析单测 |
| 新增 | `tradepulse-bootstrap/src/test/java/com/tradepulse/marketdata/service/InstrumentTradingFilterServiceTest.java` | 服务单测（mock 仓储与客户端） |
| 新增 | `tradepulse-bootstrap/src/test/java/com/tradepulse/marketdata/InstrumentTradingFilterServiceIntegrationTest.java` | Testcontainers 落库测试 |
| 修改 | `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionPlanServiceTest.java` | 规则行补参 / 请求优先 / 无规则行三条用例 |
| 修改 | `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTest.java` | 自动建单按规则步长取整用例 |
| 修改 | `tradepulse-bootstrap/src/test/java/com/tradepulse/marketdata/CryptoSyncApiTest.java` | mock `CryptoExchangeInfoClient`，阻断测试期间的兜底刷新 |
| 修改 | `tradepulse-bootstrap/src/test/resources/application.properties` | `tradepulse.marketdata.trading-filter-refresh-enabled=false` |
| 新增 | `docs/superpowers/specs/2026-12-11-instrument-trading-filters-design.md` | 设计 |
| 新增 | `docs/superpowers/api/2026-12-11-instrument-trading-filters-api.md` | 表结构、配置与对计算接口的影响 |
| 新增 | `docs/superpowers/plans/2026-12-11-instrument-trading-filters.md` | 本计划 |

前端不改：本项没有对外接口，也不改变仓位计算请求 / 响应结构。

## 3. 实际实施步骤

### 步骤 1：迁移与实体

- `V57__instrument_trading_filters.sql`：建表（列见 API 文档第 1 节），`instrument_id` 唯一并外键引用 `instruments`，`ON DELETE CASCADE`；注释写明来源与 OKX 无最小名义。
- 实体、仓储：`findByInstrumentId` + 原生 `upsert`，用 `ON CONFLICT (instrument_id) DO UPDATE` 处理并发写同一标的。

### 步骤 2：交易所客户端

- `CryptoExchangeInfoClient`：
  - 从既有 `binanceRestClient` / `okxRestClient` 派生带 5 秒连接 / 10 秒读取超时的客户端；
  - `fetchBinanceSpotFilters()` 请求 `/api/v3/exchangeInfo`；`fetchOkxSpotFilters()` 请求 `/api/v5/public/instruments?instType=SPOT`；
  - `parseBinanceExchangeInfo`：`LOT_SIZE` 取最小量与步长；`NOTIONAL`（`applyMinToMarket`）与 `MIN_NOTIONAL`（`applyToMarket` / `applyMinToMarket`）取最小名义；
  - `parseOkxInstruments`：`minSz` / `lotSz`，`code != "0"` 抛错；最小名义恒 `null`；
  - 缺字段 / 非正数 / 无法解析的标的不产出规则。
- 验证：`mvn -pl tradepulse-bootstrap -Dtest=CryptoExchangeInfoClientTest test`。

### 步骤 3：刷新服务

- `InstrumentTradingFilterService`：
  - `ensureForInstrumentAfterCommit`：有活动事务注册 `afterCommit`，否则直接执行；
  - `ensureForInstrument`：已有规则行直接返回；10 分钟冷却内返回；否则按交易所批量刷新；
  - `refreshVenue`：规整交易所名，`synchronized` 按交易所串行，异常捕获记日志返回 0；
  - `refreshVenueInternal`：一次拉全量，只匹配库里 `CRYPTO` + `SPOT` + 该交易所的标的，`REQUIRES_NEW` 事务里逐条 upsert；
  - `refreshDaily`：默认 UTC 03:20，配置开关可关。
- 验证：`mvn -pl tradepulse-bootstrap -Dtest=InstrumentTradingFilterServiceTest,InstrumentTradingFilterServiceIntegrationTest test`。

### 步骤 4：行情同步接线

- `CryptoSyncService` 注入 `InstrumentTradingFilterService`；标的 upsert 且 `productType = SPOT` 时调用 `ensureForInstrumentAfterCommit(instrumentId, venue.name())`。
- 测试上下文关闭每日刷新，`CryptoSyncApiTest` mock 交易所客户端，保证同步测试不访问外网。
- 验证：`mvn -pl tradepulse-bootstrap -Dtest=CryptoSyncApiTest test`。

### 步骤 5：仓位计算补参

- `PositionPlanService` 注入 `InstrumentTradingFilterRepository`；`toInput` 在原有 A 股整手逻辑之后：
  - 若 `minQty` / `qtyStep` / `minNotional` 有缺失且 `instrumentId` 非空，查规则行；
  - 只补 `null` 的字段，请求显式值不覆盖；
  - 无规则行时三项保持原状。
- 验证：`mvn -pl tradepulse-bootstrap -Dtest=PositionPlanServiceTest,SignalPlanPollerTest test`。

### 步骤 6：文档与入口

- 写 design、api、本 plan 三份同 slug 文档；`README.md` 第 7 节三个清单各加一条。
- 验证：`ls -l` 三份文档；`git diff --stat -- README.md` 只有预期新增行。

## 4. 验证方式与结果

| 验证 | 命令 | 结果 |
| --- | --- | --- |
| 交易所解析 | `mvn -pl tradepulse-bootstrap -Dtest=CryptoExchangeInfoClientTest test` | 4 个用例全部通过 |
| 刷新服务单测 | `mvn -pl tradepulse-bootstrap -Dtest=InstrumentTradingFilterServiceTest test` | 6 个用例全部通过 |
| 落库集成测试 | `mvn -pl tradepulse-bootstrap -Dtest=InstrumentTradingFilterServiceIntegrationTest test` | 3 个用例全部通过 |
| 行情同步 | `mvn -pl tradepulse-bootstrap -Dtest=CryptoSyncApiTest test` | 4 个用例全部通过 |
| 仓位计算与自动建单 | `mvn -pl tradepulse-bootstrap -Dtest=PositionPlanServiceTest,SignalPlanPollerTest test` | 22 + 28 个用例全部通过 |
| 全量后端 | `mvn -pl tradepulse-bootstrap test` | 914 个用例全部通过（0 失败 0 错误，构建成功） |

> 上述结果来自实施与验收阶段的 Maven 运行记录；本次文档补齐按任务约束不运行 Maven。

## 5. 验收标准对照

| AC | 内容 | 证据 |
| --- | --- | --- |
| AC-1 | 新表只对加密现货生效，一个标的至多一行 | `V57` 唯一约束；`InstrumentTradingFilterServiceIntegrationTest` 断言 SWAP 不写行 |
| AC-2 | Binance / OKX 规则解析正确，OKX 无最小名义 | `CryptoExchangeInfoClientTest` 四个用例 |
| AC-3 | 兜底刷新只在无规则行时触发，10 分钟内不重复，提交后执行，失败不影响同步 | `InstrumentTradingFilterServiceTest` 的冷却 / 已存在 / 失败不抛用例；`InstrumentTradingFilterServiceIntegrationTest` 的失败用例 |
| AC-4 | 每日全量刷新默认 UTC 03:20，可配置关闭 | `InstrumentTradingFilterService.refreshDaily` 与测试配置 |
| AC-5 | 仓位计算请求显式值优先，缺的用规则行补；无规则行行为不变 | `PositionPlanServiceTest` 三条用例 |
| AC-6 | 不达标沿用 `MIN_QTY` / `MIN_NOTIONAL`，A 股 100 股逻辑不变 | `PositionPlanServiceTest` 检查码断言；A 股整手用例未改动 |
| AC-7 | 自动建单同样按规则步长取整 | `SignalPlanPollerTest.signalPlanQtyRoundsByTradingFilterStep` |
| AC-8 | 不新增对外接口，不改变请求 / 响应结构 | 本项无 Controller 改动；仓位计算接口字段不变 |

## 6. 遗留与后续

- 规则更新依赖每日全量刷新；如需更及时，可缩短周期或增加按需刷新入口。
- 10 分钟冷却与交易所锁是单实例内存态，多实例部署时各自独立。
- 合约（SWAP）与其它交易所没有规则行，检查跳过；如需覆盖，需要扩展数据源与表结构。
- 执行引擎（`runtime/python`）不消费规则行，本项不改变下单链路校验。
