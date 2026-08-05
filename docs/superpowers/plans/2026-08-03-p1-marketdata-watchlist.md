# P1 行情 / 分类 / K 线 / 自选 实现计划

> **给执行代理：** 必须使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans`，按任务逐步实现。步骤用复选框 `- [ ]` 跟踪。

**目标：** 按 [P1 设计](../specs/2026-08-02-p1-marketdata-watchlist-design.md) 与 [P1 API](../api/2026-08-03-p1-marketdata-watchlist-api.md) 落地统一 `marketdata`（instruments / categories / candles / indicators / recompute / sync / CSV）、自选分组、鉴权 WS，以及 `apps/web` 行情/分析/自选页（隐藏注册）。

**架构：** `tradepulse-bootstrap` 内 `com.tradepulse.marketdata` + `com.tradepulse.watchlist`；Flyway V3–V5；指标纯函数 + 懒计算缓存 + 异步 recompute（全站 RUNNING≤1）；前端 `features/markets` / `features/watchlists` 对齐 `ui/`。

**技术栈：** JDK 25、Spring Boot 4.1、JPA、Flyway、PG、Spring WebSocket、WebClient（交易所）、JUnit/MockMvc；Vite + React + TS；图表库可选 lightweight-charts 或与原型一致的 canvas 方案（实现时锁定一种并写进本计划 Task 12）。

**已确认设计：** [2026-08-02-p1-marketdata-watchlist-design](../specs/2026-08-02-p1-marketdata-watchlist-design.md)  
**API：** [2026-08-03-p1-marketdata-watchlist-api](../api/2026-08-03-p1-marketdata-watchlist-api.md)  
**取代：** [旧 P1 加密计划](2026-08-01-p1-crypto-marketdata.md) / [旧 API](../api/2026-08-01-p1-crypto-marketdata-api.md)

## 全局约束

- `instrumentId` = `{VENUE}:{PRODUCT}:{SYMBOL}`；周期仅 `1d|1w|1M|1y`
- 金额 JSON **字符串**；DB `NUMERIC(36,18)`
- 指标参数固定：`MA_5_10_20`、`BOLL_20_2`、`MACD_12_26_9`、`KDJ_9_3_3`
- 分类：`SYSTEM`\|`USER`；每分类绑定单一 `assetClass`；与 instruments 多对多
- 默认自选组名 **`默认`**，不可删/不可改名
- CSV / SQL 直灌只写主数据；指标靠懒计算或 recompute
- recompute 全站同时 `RUNNING` ≤ 1，否则 409 `RECOMPUTE_IN_PROGRESS`
- 前端隐藏注册：`/register` → `/login`；登录页无注册入口
- 不做 Agent、不做完整任务中心、不做分钟线
- 建表 SQL 必须带 `COMMENT ON`（以 design §4 为准）

---

## 文件结构

| 路径 | 职责 |
| --- | --- |
| `tradepulse-bootstrap/.../db/migration/V3__marketdata.sql` | instruments、categories、instrument_categories、candles、indicator_series |
| `.../V4__watchlist.sql` | watchlist_groups、watchlist_items |
| `.../V5__indicator_recompute_jobs.sql` | indicator_recompute_jobs |
| `.../marketdata/domain/*` | JPA 实体 |
| `.../marketdata/repo/*` | Spring Data |
| `.../marketdata/indicator/*` | 纯计算（无 Spring） |
| `.../marketdata/service/*` | Instrument/Candle/Category/Indicator/Import/Sync/Recompute |
| `.../marketdata/adapter/*` | Binance、Okx、CsvImport |
| `.../marketdata/api/*` | Controllers |
| `.../marketdata/dto/**` | 请求/响应 |
| `.../marketdata/ws/*` | WebSocket handler + config |
| `.../marketdata/job/CnPostMarketJob.java` | 盘后骨架 |
| `.../watchlist/**` | 自选域 |
| `.../web/ErrorCode.java` | 增补错误码 |
| `.../config/TradePulseProperties.java` | marketdata / cn-job / upstream URLs |
| `apps/web/src/features/markets/**` | 行情、分析、分类筛选、WS、chart |
| `apps/web/src/features/watchlists/**` | 自选页 |
| `apps/web/src/app/App.tsx` | 路由；隐藏 register |
| `apps/web/src/features/auth/pages/*` | 去注册链；账户页 CSV/recompute 入口 |

---

### Task 1: Flyway V3–V5

**涉及文件：**
- 创建：`tradepulse-bootstrap/src/main/resources/db/migration/V3__marketdata.sql`
- 创建：`.../V4__watchlist.sql`
- 创建：`.../V5__indicator_recompute_jobs.sql`

- [ ] **步骤 1：写入 V3**

将 design §4.1 全文（含全部 `COMMENT ON`）复制为 `V3__marketdata.sql`（instruments → categories → instrument_categories → candles → indicator_series）。

- [ ] **步骤 2：写入 V4**

将 design §4.2 全文复制为 `V4__watchlist.sql`。

- [ ] **步骤 3：写入 V5**

将 design §4.3 `indicator_recompute_jobs` 全文复制为 `V5__indicator_recompute_jobs.sql`。

- [ ] **步骤 4：本地迁移验证**

```bash
# 需已启动 PG 且 application.yml 指向可写库
mvn -pl tradepulse-bootstrap -am spring-boot:run
# 或 flyway 插件；确认 flyway_schema_history 含 V3 V4 V5
```

期望：应用启动无 migration 错误。

- [ ] **步骤 5：提交**

```bash
git add tradepulse-bootstrap/src/main/resources/db/migration/V3__marketdata.sql \
  tradepulse-bootstrap/src/main/resources/db/migration/V4__watchlist.sql \
  tradepulse-bootstrap/src/main/resources/db/migration/V5__indicator_recompute_jobs.sql
git commit -m "feat(db): add marketdata, watchlist, and recompute job migrations"
```

---

### Task 2: ErrorCode 与 marketdata 实体/仓库

**涉及文件：**
- 修改：`tradepulse-bootstrap/src/main/java/com/tradepulse/web/ErrorCode.java`
- 创建：`.../marketdata/domain/{Instrument,Category,InstrumentCategory,Candle,IndicatorSeries,IndicatorRecomputeJob}.java`
- 创建：`.../marketdata/repo/*Repository.java`

**Interfaces（产出）：**
- `InstrumentRepository.findByInstrumentId(String)`
- `CandleRepository.findByInstrumentIdAndIntervalOrderByOpenTimeAsc(...)` 及按时间窗查询
- `CategoryRepository` / `InstrumentCategoryRepository` / `IndicatorSeriesRepository` / `IndicatorRecomputeJobRepository`

- [ ] **步骤 1：扩展 ErrorCode**

```java
public enum ErrorCode {
    VALIDATION_ERROR,
    EMAIL_TAKEN,
    UNAUTHORIZED,
    TOKEN_VERSION_MISMATCH,
    REFRESH_REVOKED,
    REFRESH_EXPIRED,
    USER_DISABLED,
    NOT_FOUND,
    CONFLICT,
    DEFAULT_GROUP_IMMUTABLE,
    RECOMPUTE_IN_PROGRESS,
    UPSTREAM_ERROR
}
```

- [ ] **步骤 2：实体映射**

表名/列名与 SQL 一致（snake_case 列用 `@Column`）。`IndicatorSeries.valuesJson` 用 `@JdbcTypeCode(SqlTypes.JSON)` 或 `String` + ObjectMapper。金额用 `BigDecimal`。

- [ ] **步骤 3：仓库接口**

标准 `JpaRepository`；为 candles / indicator_series 增加按 `(instrumentId, interval, openTime range)` 查询方法。

- [ ] **步骤 4：提交**

```bash
git add tradepulse-bootstrap/src/main/java/com/tradepulse/web/ErrorCode.java \
  tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/
git commit -m "feat(marketdata): add entities, repos, and error codes"
```

---

### Task 3: Instruments + Candles 读 API

**涉及文件：**
- 创建：`.../marketdata/service/InstrumentService.java`、`CandleService.java`
- 创建：`.../marketdata/api/InstrumentController.java`、`CandleController.java`
- 创建：`.../marketdata/dto/**`
- 测试：`.../test/.../marketdata/InstrumentCandleApiTest.java`

**Interfaces：**
- `InstrumentService.list(assetClass, q, categoryId, page, size) → PageResult<InstrumentView>`
- `InstrumentService.get(instrumentId) → InstrumentDetail`
- `CandleService.list(instrumentId, interval, from, to, limit) → CandleListResponse`
- 金额出站：`BigDecimal` → `toPlainString()`

- [ ] **步骤 1：写失败测试**

MockMvc + `@SpringBootTest`：无 token → 401；有 token + 空库 `GET .../instruments?assetClass=CN_STOCK` → 200 空列表。

- [ ] **步骤 2：跑测试确认失败**

```bash
mvn -pl tradepulse-bootstrap -Dtest=InstrumentCandleApiTest test
```

期望：FAIL（缺 controller 或 404）。

- [ ] **步骤 3：实现 Service + Controller**

路径与 [API 文档](../api/2026-08-03-p1-marketdata-watchlist-api.md) 一致；列表 latest `1d` 价可选（左联子查询或二次查）。

- [ ] **步骤 4：测试通过并提交**

```bash
mvn -pl tradepulse-bootstrap -Dtest=InstrumentCandleApiTest test
git add tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/ \
  tradepulse-bootstrap/src/test/java/com/tradepulse/marketdata/
git commit -m "feat(marketdata): expose instruments and candles read APIs"
```

---

### Task 4: Categories API（含多对多）

**涉及文件：**
- 创建：`.../marketdata/service/CategoryService.java`
- 创建：`.../marketdata/api/CategoryController.java`
- 测试：`.../CategoryApiTest.java`

**Interfaces：**
- `create(principal, CreateCategoryRequest) → CategoryView`
- `list(principal, assetClass, scope?)`
- `addInstruments(categoryId, instrumentIds)` — 校验每标的 `assetClass` 与分类一致，否则 `ApiException(VALIDATION_ERROR, 400, ...)`
- `categoryId` 生成：SYSTEM → `SYS:{assetClass}:{slug}`；USER → `USR:{userPublicOrInternalId}:{slug}`（实现固定用 **内部 userId 数字** 写入 ID，与 design 示例一致即可）

- [ ] **步骤 1：测试** — 建 SYSTEM 分类、挂载同市场标的成功；挂 CRYPTO 到 CN_STOCK 分类 → 400；USER 分类仅本人 GET 可见。

- [ ] **步骤 2：实现并跑通**

```bash
mvn -pl tradepulse-bootstrap -Dtest=CategoryApiTest test
```

- [ ] **步骤 3：提交**

```bash
git commit -m "feat(marketdata): add category CRUD and membership APIs"
```

---

### Task 5: 指标纯计算 + 懒计算 GET

**涉及文件：**
- 创建：`.../marketdata/indicator/{MaCalculator,BollCalculator,MacdCalculator,KdjCalculator,IndicatorParams}.java`
- 创建：`.../marketdata/service/IndicatorService.java`
- 创建：`.../marketdata/api/IndicatorController.java`
- 测试：`.../indicator/MaCalculatorTest.java`、`.../IndicatorApiTest.java`

**Interfaces：**
- `IndicatorParams.MA_HASH = "MA_5_10_20"` 等常量
- `MaCalculator.compute(List<CandleBar> closesOrdered) → List<MaPoint>`
- `IndicatorService.getOrCompute(instrumentId, interval, Set<IndicatorType>, from, to, limit) → IndicatorsResponse`
- 失效条件：无缓存行，或 `max(candles.as_of) > max(indicator_series.as_of)`（同 instrument+interval+paramsHash）

- [ ] **步骤 1：单元测试 MA**

固定收盘价序列，断言 ma5 在第 5 根起有值、前 4 根可不输出或为 null（实现选定：**不足窗口不写点**）。

- [ ] **步骤 2：实现四个计算器**（EMA/MACD/KDJ 用标准递推；注释公式出处一行即可）

- [ ] **步骤 3：IndicatorService 懒计算落库 + GET API**

- [ ] **步骤 4：提交**

```bash
git commit -m "feat(marketdata): compute and cache MA/BOLL/MACD/KDJ on read"
```

---

### Task 6: 异步 Recompute

**涉及文件：**
- 创建：`.../marketdata/service/IndicatorRecomputeService.java`
- 创建：`.../marketdata/job/IndicatorRecomputeWorker.java`
- 修改：`IndicatorController`（或独立 `RecomputeController`）
- 测试：`.../RecomputeApiTest.java`

**Interfaces：**
- `enqueue(userId, RecomputeRequest) → String jobId` — 若存在 `status=RUNNING` → throw `RECOMPUTE_IN_PROGRESS`
- Worker：`@Async` 或 `@Scheduled` 捞 `PENDING`；逐标的调用 `IndicatorService.recomputeAll(...)`；更新 progress

- [ ] **步骤 1：测试** — POST 202 + jobId；第二次 POST 409；轮询至 SUCCEEDED。

- [ ] **步骤 2：实现（启用 `@EnableAsync`）**

- [ ] **步骤 3：提交**

```bash
git commit -m "feat(marketdata): async indicator recompute jobs"
```

---

### Task 7: Crypto Sync Adapters

**涉及文件：**
- 创建：`.../marketdata/adapter/{BinanceRestAdapter,OkxRestAdapter,MarketDataAdapter}.java`
- 创建：`.../marketdata/service/CryptoSyncService.java`
- 创建：`.../marketdata/api/SyncController.java`
- 配置：`TradePulseProperties` 增加 upstream baseUrl；测试用 WireMock 或 mock bean
- 测试：`.../CryptoSyncApiTest.java`

**Interfaces：**
- `sync(venue, symbol, interval, limit) → SyncResult` — upsert instrument + candles；`source=BINANCE_REST|OKX_REST`

- [ ] **步骤 1：Mock 上游 HTTP，断言 candles 行数与 instrumentId**

- [ ] **步骤 2：实现并提交**

```bash
git commit -m "feat(marketdata): sync crypto candles from Binance/OKX"
```

---

### Task 8: CSV Import

**涉及文件：**
- 创建：`.../marketdata/adapter/CsvImportAdapter.java`
- 创建：`.../marketdata/service/CsvImportService.java`
- 创建：`.../marketdata/api/ImportController.java`
- 测试：`.../CsvImportApiTest.java` + `src/test/resources/csv/*.csv`

**Interfaces：**
- `@Transactional` 整单导入；任一行失败 → rollback + `VALIDATION_ERROR`（message 含行号）

- [ ] **步骤 1：合法 CSV → 计数正确；坏行 → 库无部分写入**

- [ ] **步骤 2：实现并提交**

```bash
git commit -m "feat(marketdata): transactional CSV import for instruments/candles/categories"
```

---

### Task 9: CnPostMarketJob 骨架

**涉及文件：**
- 创建：`.../marketdata/job/CnPostMarketJob.java`
- 修改：`TradePulseProperties` + `application.yml`：`tradepulse.cn-post-market.enabled: false`

```java
@Scheduled(cron = "${tradepulse.cn-post-market.cron:0 0 16 * * MON-FRI}")
public void run() {
    if (!properties.cnPostMarket().enabled()) {
        return;
    }
    log.info("CnPostMarketJob: not implemented");
}
```

- [ ] **步骤 1：单元测试** — enabled=true 时不抛异常（可用 OutputCapture 断言日志可选）

- [ ] **步骤 2：提交**

```bash
git commit -m "feat(marketdata): add CN post-market job skeleton"
```

---

### Task 10: Watchlist API

**涉及文件：**
- 创建：`.../watchlist/domain/*`、`repo/*`、`service/WatchlistService.java`、`api/WatchlistController.java`、`dto/*`
- 测试：`.../watchlist/WatchlistApiTest.java`

**Interfaces：**
- `ensureDefaultGroup(userId)` — name=`默认`
- 删除默认组 → `DEFAULT_GROUP_IMMUTABLE`
- 所有操作校验 `group.userId == principal.userId`

- [ ] **步骤 1：TDD 覆盖默认组、隔离、删默认失败**

- [ ] **步骤 2：实现并提交**

```bash
git commit -m "feat(watchlist): user-scoped groups and items APIs"
```

---

### Task 11: WebSocket `/ws/marketdata`

**涉及文件：**
- 创建：`.../marketdata/ws/MarketdataWsConfig.java`、`MarketdataWsHandler.java`、`CandlePushService.java`
- 修改：Security 放行 WS 握手路径并由 handler 校验 `access_token`
- 测试：可选 STOMP/Java WebSocket 客户端烟测，或 handler 单测

**Interfaces：**
- `CandlePushService.publish(CandleView)` — sync crypto 写入最新 bar 后调用
- Handler：subscribe 注册 session→key；unsubscribe 移除

- [ ] **步骤 1：无 token 连接被拒；有 token subscribe 后 `publish` 能收到 JSON**

- [ ] **步骤 2：提交**

```bash
git commit -m "feat(marketdata): auth websocket for latest candle push"
```

---

### Task 12: 前端路由、隐藏注册、行情列表

**涉及文件：**
- 修改：`apps/web/src/app/App.tsx`
- 修改：`apps/web/src/features/auth/pages/LoginPage.tsx`（去注册链接）
- 修改：`RegisterPage` 路由改为 `<Navigate to="/login" />`
- 创建：`apps/web/src/features/markets/api.ts`、`types.ts`
- 创建：`.../markets/pages/MarketOverviewPage.tsx`（替换 placeholder）
- 修改：`AppShell` 启用自选导航

- [ ] **步骤 1：路由**

`/markets/:marketId` → Overview；`/markets/:marketId/:instrumentId` → Analysis 占位亦可先空壳；`/watchlists`、`/watchlists/:groupId`；`/register` → login。

- [ ] **步骤 2：Overview** — 调 instruments；市场切换改 `marketId`；分类下拉调 categories；星标 POST 默认组 item。

- [ ] **步骤 3：手动/浏览器验证登录后列表；直接访问 `/register` 进登录。

- [ ] **步骤 4：提交**

```bash
git commit -m "feat(web): market overview, category filter, hide registration"
```

---

### Task 13: 前端 K 线分析 + 指标 + WS

**涉及文件：**
- 创建：`.../markets/pages/MarketAnalysisPage.tsx`
- 创建：`.../markets/components/CandleChart.tsx`（锁定图表库并写入 package.json）
- 创建：`.../markets/ws.ts`
- 依赖：在 `apps/web/package.json` 增加所选图表库

行为：周期按钮 → candles + indicators；主图 MA/BOLL 开关；副图 MACD/KDJ/关；副标题 source/asOf；挂载 WS subscribe，卸载 unsubscribe。

- [ ] **步骤 1：有 fixture 数据时图表有蜡烛与指标线**

- [ ] **步骤 2：提交**

```bash
git commit -m "feat(web): candle analysis chart with backend indicators and ws"
```

---

### Task 14: 前端自选 + 账户页导入/重算

**涉及文件：**
- 创建：`.../watchlists/pages/WatchlistsPage.tsx`、`api.ts`
- 修改：`.../auth/pages/AccountPage.tsx` — 低调 CSV file input、recompute 表单与进度轮询

- [ ] **步骤 1：自选组 CRUD（禁删默认）、加删标的，对齐 `ui/watchlists.html` 信息架构**

- [ ] **步骤 2：账户页触发 import/recompute**

- [ ] **步骤 3：提交**

```bash
git commit -m "feat(web): watchlists page and account import/recompute entry"
```

---

### Task 15: 文档收尾

**涉及文件：**
- 修改：`docs/superpowers/specs/2026-08-02-p1-marketdata-watchlist-design.md` Related 链到本计划/API
- 修改：`docs/superpowers/plans/2026-08-01-tradepulse-implementation-roadmap.md` P1 描述对齐本范围
- 修改：旧 P1 文档顶部加 **Superseded** 指向新文档
- 修改：`README.md` 若需补充 P1 启动/导入说明（简短）

- [ ] **步骤 1：改文档并提交**

```bash
git commit -m "docs: point P1 roadmap and specs to marketdata-watchlist plan"
```

---

## 计划自检（相对 design）

| Design 要求 | 任务 |
| --- | --- |
| 统一 marketdata + Flyway COMMENT | T1–T3 |
| 分类 SYSTEM/USER 多对多、单市场 | T4 |
| 后端指标 + 懒计算 | T5 |
| 异步 recompute + RUNNING≤1 | T6 |
| Crypto sync / CSV / 盘后骨架 | T7–T9 |
| 自选默认组 | T10 |
| 鉴权 WS | T11 |
| 前端三页 + 隐藏注册 + 低调导入/重算 | T12–T14 |
| Agent 不做、仅 API 可编排 | 全局约束 / API 文档 |

无 TBD；金额字符串与默认组名已写死。
