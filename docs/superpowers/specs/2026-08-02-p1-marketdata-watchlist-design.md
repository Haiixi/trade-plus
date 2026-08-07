# TradePulse P1：行情 / K 线 / 自选分组 设计

**Status:** Approved（2026-08-03）；As-built 修订 2026-08-07（指标 GET 窗口计算不写库；高周期聚合与 `to`+`limit` 翻页；Flyway V6 candles 索引）  
**Date:** 2026-08-02  
**Related:** [web-shell-design](2026-08-01-web-shell-design.md)、[user-auth-design](2026-08-01-user-auth-design.md)、[`ui/quant-platform-plan.md`](../../../ui/quant-platform-plan.md)  
**UI 原型：** [`ui/market-overview.html`](../../../ui/market-overview.html)、[`ui/market-analysis.html`](../../../ui/market-analysis.html)、[`ui/watchlists.html`](../../../ui/watchlists.html)  
**Plan：** [2026-08-03-p1-marketdata-watchlist](../plans/2026-08-03-p1-marketdata-watchlist.md)  
**API：** [2026-08-03-p1-marketdata-watchlist-api](../api/2026-08-03-p1-marketdata-watchlist-api.md)

---

## 1. Goals

- 在鉴权与 Quant Studio Web Shell 之上，交付 **市场列表 + K 线分析 + 自选分组 + 标的分类**。
- A 股与加密现货共用同一 `marketdata` 域模型（`assetClass=CN_STOCK|CRYPTO`），对外统一 `instrumentId`。
- **分类**与标的多对多：含全站 **系统分类** 与用户 **私有分类**；每个分类绑定单一 `assetClass`。API 形态便于后期 Agent 调整分类并按分类查询行情/指标（P1 不做 Agent 本体）。
- K 线指标（MA / BOLL / MACD / KDJ）由 **后端计算并缓存**，前端只渲染。
- 加密：Binance / OKX Adapter 主动拉取；A 股：以 **CSV 自助导入** 为主路径；盘后定时任务仅 **骨架**。
- 分析页：HTTP 查历史 + **鉴权 WebSocket** 推最新一根 K 线。

## 2. Non-goals（P1）

- 分钟 / 分时 K、逐笔、深度盘口
- 前端本地计算技术指标
- 策略、回测、AI 工作台、任务中心真实业务
- A 股官方/付费行情实时接入（非 CSV）
- 盘后全市场自动灌数实现（仅空 job + 开关 + 日志）
- 对普通用户开放注册入口（见 §6.4；后端注册 API 可保留）
- Agent / Codex 自动改分类、自动研报流水线（后期复用本设计 API；P1 只保证人机与脚本可调）

---

## 3. Architecture

### 3.1 推荐方案：统一 `marketdata` 域

```text
apps/web  ──HTTP/WS──►  tradepulse-bootstrap (Spring)
                              │
                              ├─ MarketdataController / WatchlistController / CategoryController
                              ├─ InstrumentService / CandleService / IndicatorService
                              ├─ CategoryService（SYSTEM 全站 / USER 按 JWT 隔离）
                              ├─ WatchlistService（按 JWT userId 隔离）
                              ├─ Adapters: BinanceRest | OkxRest | CsvImport
                              └─ CnPostMarketJob（@Scheduled 空壳）
                              │
                              ▼
                         PostgreSQL (Flyway V3+)
```

- 一张 `instruments` / `candles` / `indicator_series` 模型覆盖两市场。
- `categories` ↔ `instrument_categories` ↔ `instruments` 多对多；分类与自选分组正交（分组=关注池，分类=主题/行业标签）。
- Adapter 只负责「外部 → 规范 candle/instrument」；计算与缓存在领域服务内。
- 自选独立表，FK 到 `users`，`instrument_id` 为对外字符串 ID。

### 3.1.1 分类语义

| 维度 | 规则 |
| --- | --- |
| 范围 `scope` | `SYSTEM`：全站共享（行业/板块/主题）；`USER`：仅创建用户可见可改 |
| 市场绑定 | 创建时 **必填** `asset_class`（`CN_STOCK` 或 `CRYPTO`）；成员标的的 `asset_class` 必须一致，否则 400 |
| 多对多 | 一标的可属多分类；一分类含多标的 |
| 与自选 | 不同表；星标进 watchlist，不自动建分类 |
| 后期 Agent | 优先改 `SYSTEM`（服务账号/权限日后加）；读路径：`GET categories` → `GET instruments?categoryId=` → candles/indicators；P1 不实现 Agent |

P1 写权限：登录用户可维护自己的 `USER` 分类及成员；`SYSTEM` 分类的创建/改名/删/挂成员开放给 **已登录用户**（单用户/内测足够；日后收紧为 admin/agent role，不改表结构）。

### 3.2 固定指标参数（MVP）

| 指标 | 参数 |
| --- | --- |
| MA | 5 / 10 / 20 |
| BOLL | period 20（标准差倍数按业界默认 2，写入 params_hash） |
| MACD | 12 / 26 / 9 |
| KDJ | 9 / 3 / 3 |

`params_hash` 示例：`MA_5_10_20`、`BOLL_20_2`、`MACD_12_26_9`、`KDJ_9_3_3`。参数变更必须换 hash，避免脏缓存。

### 3.3 指标计算触发（读时窗口计算 + 异步重算落库）

| 路径 | 行为 |
| --- | --- |
| **读时窗口计算（默认）** | `GET .../indicators`：按 `limit`（及可选 `from`/`to`）加载所需 candles（含 warmup 余量），**内存计算**后返回；**不写** `indicator_series`。分析页切换指标/翻页不触发全历史落库，避免大表写放大 |
| **异步重算（预热缓存）** | `POST .../indicators/recompute`：立刻创建 job 并返回 `jobId`；后台按范围**全量重算并 upsert** `indicator_series`。适用于 SQL 直灌、CSV 大批量导入后的预热；后续若读路径要命中缓存可再演进，P1 GET 不以缓存为必经 |
| **写路径** | CSV import / crypto sync **只写** instruments/candles，**不**同步算完全量指标；需要预热时再调 recompute |

SQL 直灌流程示例：`COPY`/`INSERT` → `instruments` + `candles` →（可选）`POST /indicators/recompute` → 轮询 job 至 `SUCCEEDED`/`FAILED`。未跑 recompute 时，打开单标的分析页仍可靠 **GET 窗口计算**出图。

同一用户（或全站）同时只允许 **有限个** `RUNNING` recompute job（P1 建议全站并发 1，其余请求 `409`）；避免打满 DB。

### 3.3.1 高周期 K 线与历史翻页（实现锁定）

| 项 | 规则 |
| --- | --- |
| 原生周期 | DB 中已有该 `interval` 行则直接查（常见 `1d` / `1h`） |
| 派生周期 | `1w` / `1M` / `1y` 若无足够原生行，则由 `1d` **读时聚合**（`CandleAggregator`） |
| 分页 | `GET .../candles` 支持 `limit`（默认 300，上限 2000）；仅 `to`+`limit` 时返回 **严格早于 `to`** 的最新 N 根（分析页左滑 prepend） |
| 索引 | Flyway `V6__candles_lookup_by_instrument_interval.sql`：`(instrument_id, interval, open_time DESC)` |

### 3.4 Adapter 与定时 Job

| 组件 | 行为 |
| --- | --- |
| Binance / OKX | `POST .../sync/crypto` 触发；REST 拉 K 线 upsert；`source` 如 `BINANCE_REST` / `OKX_REST` |
| CsvImportAdapter | multipart CSV → instruments 与/或 candles；`source=CSV_IMPORT` |
| CnPostMarketJob | 配置开关；开启时打日志 `not implemented`，不抛未捕获异常 |
| IndicatorRecomputeWorker | 消费 `indicator_recompute_jobs`；按标的+周期调用 `IndicatorService` **全量重算并落库**（与 GET 窗口计算路径分离） |

---

## 4. Data model & Flyway SQL

建议迁移：`V3__marketdata.sql`（含 categories）、`V4__watchlist.sql`（`V2` 已为 auth；recompute job 可放 V3 末或 `V5__indicator_jobs.sql`）。金额用 `NUMERIC`；API JSON 金额用 **字符串**。

### 4.1 `V3__marketdata.sql`

```sql
CREATE TABLE instruments (
    id              BIGSERIAL PRIMARY KEY,
    instrument_id   VARCHAR(64)  NOT NULL UNIQUE,
    asset_class     VARCHAR(32)  NOT NULL,
    venue           VARCHAR(32)  NOT NULL,
    symbol          VARCHAR(64)  NOT NULL,
    name            VARCHAR(128) NOT NULL DEFAULT '',
    base_currency   VARCHAR(32),
    quote_currency  VARCHAR(32),
    product_type    VARCHAR(32)  NOT NULL DEFAULT 'SPOT',
    status          VARCHAR(32)  NOT NULL DEFAULT 'ACTIVE',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE instruments IS '可交易/可研究标的主数据（A 股与加密现货共用）';
COMMENT ON COLUMN instruments.id IS '内部自增主键；仅服务端 FK 使用';
COMMENT ON COLUMN instruments.instrument_id IS '对外稳定 ID，格式 {VENUE}:{PRODUCT}:{SYMBOL}，如 BINANCE:SPOT:BTCUSDT、CN:SPOT:600519.SH';
COMMENT ON COLUMN instruments.asset_class IS '资产类别：CN_STOCK | CRYPTO';
COMMENT ON COLUMN instruments.venue IS '数据/交易场所：BINANCE | OKX | CN 等';
COMMENT ON COLUMN instruments.symbol IS '场所内符号：BTCUSDT、600519.SH 等';
COMMENT ON COLUMN instruments.name IS '展示名称：贵州茅台、Bitcoin 等';
COMMENT ON COLUMN instruments.base_currency IS '基础币/标的侧；A 股可空或由 symbol 承担语义';
COMMENT ON COLUMN instruments.quote_currency IS '计价币：USDT、CNY 等；A 股可为 CNY';
COMMENT ON COLUMN instruments.product_type IS '产品类型；P1 固定 SPOT';
COMMENT ON COLUMN instruments.status IS 'ACTIVE | DELISTED | HIDDEN';
COMMENT ON COLUMN instruments.created_at IS '创建时间';
COMMENT ON COLUMN instruments.updated_at IS '最后更新时间';

CREATE INDEX idx_instruments_asset_class ON instruments (asset_class);
CREATE INDEX idx_instruments_symbol ON instruments (symbol);

CREATE TABLE categories (
    id              BIGSERIAL PRIMARY KEY,
    category_id     VARCHAR(64)  NOT NULL UNIQUE,
    scope           VARCHAR(16)  NOT NULL,
    asset_class     VARCHAR(32)  NOT NULL,
    owner_user_id   BIGINT       REFERENCES users(id),
    name            VARCHAR(64)  NOT NULL,
    slug            VARCHAR(64)  NOT NULL,
    description     VARCHAR(256) NOT NULL DEFAULT '',
    sort_order      INT          NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_categories_scope_owner CHECK (
        (scope = 'SYSTEM' AND owner_user_id IS NULL)
        OR (scope = 'USER' AND owner_user_id IS NOT NULL)
    )
);

COMMENT ON TABLE categories IS '标的分类（系统/用户）；与 instruments 多对多；每个分类绑定单一 asset_class';
COMMENT ON COLUMN categories.category_id IS '对外稳定 ID，如 SYS:CN_STOCK:baijiu、USR:{userId}:watch-theme-1';
COMMENT ON COLUMN categories.scope IS 'SYSTEM | USER';
COMMENT ON COLUMN categories.asset_class IS 'CN_STOCK | CRYPTO；成员标的必须同属该市场';
COMMENT ON COLUMN categories.owner_user_id IS 'USER 分类归属用户；SYSTEM 必须为空';
COMMENT ON COLUMN categories.name IS '展示名：白酒、半导体、DeFi 等';
COMMENT ON COLUMN categories.slug IS '同 scope+asset_class(+owner) 下唯一短名，便于 Agent/导入引用';
COMMENT ON COLUMN categories.description IS '可选说明，供 Agent/UI 展示';
COMMENT ON COLUMN categories.sort_order IS '列表排序，越小越靠前';

CREATE UNIQUE INDEX uq_categories_system_slug
    ON categories (asset_class, slug) WHERE scope = 'SYSTEM';
CREATE UNIQUE INDEX uq_categories_user_slug
    ON categories (owner_user_id, asset_class, slug) WHERE scope = 'USER';
CREATE INDEX idx_categories_asset_scope ON categories (asset_class, scope);

CREATE TABLE instrument_categories (
    id              BIGSERIAL PRIMARY KEY,
    category_id     VARCHAR(64)  NOT NULL REFERENCES categories(category_id) ON DELETE CASCADE,
    instrument_id   VARCHAR(64)  NOT NULL,
    source          VARCHAR(64)  NOT NULL DEFAULT 'MANUAL',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (category_id, instrument_id)
);

COMMENT ON TABLE instrument_categories IS '分类与标的多对多关联';
COMMENT ON COLUMN instrument_categories.category_id IS '对应 categories.category_id';
COMMENT ON COLUMN instrument_categories.instrument_id IS '对应 instruments.instrument_id；应用层校验 asset_class 一致';
COMMENT ON COLUMN instrument_categories.source IS '关联来源：MANUAL | CSV_IMPORT | SQL_IMPORT | AGENT（后期）';
COMMENT ON COLUMN instrument_categories.created_at IS '加入分类时间';

CREATE INDEX idx_instrument_categories_instrument
    ON instrument_categories (instrument_id);

CREATE TABLE candles (
    id              BIGSERIAL PRIMARY KEY,
    instrument_id   VARCHAR(64)  NOT NULL,
    venue           VARCHAR(32)  NOT NULL,
    interval        VARCHAR(16)  NOT NULL,
    open_time       TIMESTAMPTZ  NOT NULL,
    open            NUMERIC(36, 18) NOT NULL,
    high            NUMERIC(36, 18) NOT NULL,
    low             NUMERIC(36, 18) NOT NULL,
    close           NUMERIC(36, 18) NOT NULL,
    volume          NUMERIC(36, 18) NOT NULL,
    source          VARCHAR(64)  NOT NULL,
    as_of           TIMESTAMPTZ  NOT NULL,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (instrument_id, venue, interval, open_time)
);

COMMENT ON TABLE candles IS 'K 线 OHLCV；金额用 NUMERIC 避免浮点误差';
COMMENT ON COLUMN candles.instrument_id IS '对应 instruments.instrument_id';
COMMENT ON COLUMN candles.venue IS '该根 K 线来源场所（可与 instrument.venue 一致）';
COMMENT ON COLUMN candles.interval IS '周期：1d | 1w | 1M | 1y（P1 不含分钟/分时）';
COMMENT ON COLUMN candles.open_time IS 'K 线开盘时间（UTC 存储，展示按市场解释）';
COMMENT ON COLUMN candles.open IS '开盘价';
COMMENT ON COLUMN candles.high IS '最高价';
COMMENT ON COLUMN candles.low IS '最低价';
COMMENT ON COLUMN candles.close IS '收盘价';
COMMENT ON COLUMN candles.volume IS '成交量（股/张/币数量，单位随市场约定）';
COMMENT ON COLUMN candles.source IS '数据来源标识：BINANCE_REST | OKX_REST | CSV_IMPORT | …';
COMMENT ON COLUMN candles.as_of IS '该数据在源侧的生效/采集时间，供 UI「更新于」展示';
COMMENT ON COLUMN candles.created_at IS '写入本库时间';

CREATE INDEX idx_candles_lookup
    ON candles (instrument_id, venue, interval, open_time DESC);

CREATE TABLE indicator_series (
    id              BIGSERIAL PRIMARY KEY,
    instrument_id   VARCHAR(64)  NOT NULL,
    interval        VARCHAR(16)  NOT NULL,
    indicator       VARCHAR(32)  NOT NULL,
    params_hash     VARCHAR(64)  NOT NULL,
    open_time       TIMESTAMPTZ  NOT NULL,
    values_json     JSONB        NOT NULL,
    source          VARCHAR(64)  NOT NULL DEFAULT 'COMPUTED',
    as_of           TIMESTAMPTZ  NOT NULL,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (instrument_id, interval, indicator, params_hash, open_time)
);

COMMENT ON TABLE indicator_series IS '后端计算的指标点位缓存（按 bar）';
COMMENT ON COLUMN indicator_series.instrument_id IS '对应 instruments.instrument_id';
COMMENT ON COLUMN indicator_series.interval IS '与 candles.interval 一致';
COMMENT ON COLUMN indicator_series.indicator IS '指标名：MA | BOLL | MACD | KDJ';
COMMENT ON COLUMN indicator_series.params_hash IS '参数指纹，如 MA_5_10_20 / MACD_12_26_9';
COMMENT ON COLUMN indicator_series.open_time IS '与对应 K 线 open_time 对齐';
COMMENT ON COLUMN indicator_series.values_json IS '该时刻指标值，如 {"ma5":..} 或 {"dif":..,"dea":..,"hist":..}';
COMMENT ON COLUMN indicator_series.source IS '固定 COMPUTED，或带算法版本前缀';
COMMENT ON COLUMN indicator_series.as_of IS '基于所用 candles 计算出的时间戳（通常取所用最后一根 as_of）';
COMMENT ON COLUMN indicator_series.created_at IS '写入本库时间';

CREATE INDEX idx_indicator_lookup
    ON indicator_series (instrument_id, interval, indicator, params_hash, open_time DESC);
```

### 4.2 `V4__watchlist.sql`

```sql
CREATE TABLE watchlist_groups (
    id              BIGSERIAL PRIMARY KEY,
    user_id         BIGINT       NOT NULL REFERENCES users(id),
    name            VARCHAR(64)  NOT NULL,
    sort_order      INT          NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, name)
);

COMMENT ON TABLE watchlist_groups IS '用户自选分组';
COMMENT ON COLUMN watchlist_groups.user_id IS '归属用户内部 id（来自 JWT principal，禁止客户端指定他人）';
COMMENT ON COLUMN watchlist_groups.name IS '分组名；每用户含系统创建的「默认」';
COMMENT ON COLUMN watchlist_groups.sort_order IS '侧栏/页内排序，越小越靠前';
COMMENT ON COLUMN watchlist_groups.created_at IS '创建时间';
COMMENT ON COLUMN watchlist_groups.updated_at IS '最后更新时间';

CREATE TABLE watchlist_items (
    id              BIGSERIAL PRIMARY KEY,
    group_id        BIGINT       NOT NULL REFERENCES watchlist_groups(id) ON DELETE CASCADE,
    instrument_id   VARCHAR(64)  NOT NULL,
    added_at        TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (group_id, instrument_id)
);

COMMENT ON TABLE watchlist_items IS '自选分组成员';
COMMENT ON COLUMN watchlist_items.group_id IS '所属分组';
COMMENT ON COLUMN watchlist_items.instrument_id IS '标的对外 ID，应存在于 instruments';
COMMENT ON COLUMN watchlist_items.added_at IS '加入分组时间';

CREATE INDEX idx_watchlist_items_instrument ON watchlist_items (instrument_id);
```

### 4.3 指标重算任务表（建议并入 V3 或独立 V5）

```sql
CREATE TABLE indicator_recompute_jobs (
    id              BIGSERIAL PRIMARY KEY,
    job_id          VARCHAR(64)  NOT NULL UNIQUE,
    requested_by    BIGINT       NOT NULL REFERENCES users(id),
    scope_json      JSONB        NOT NULL,
    status          VARCHAR(32)  NOT NULL DEFAULT 'PENDING',
    progress_done   INT          NOT NULL DEFAULT 0,
    progress_total  INT          NOT NULL DEFAULT 0,
    error_message   TEXT,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    started_at      TIMESTAMPTZ,
    finished_at     TIMESTAMPTZ
);

COMMENT ON TABLE indicator_recompute_jobs IS '指标异步重算任务（P1 极简；非完整任务中心）';
COMMENT ON COLUMN indicator_recompute_jobs.job_id IS '对外任务 ID（UUID）';
COMMENT ON COLUMN indicator_recompute_jobs.requested_by IS '发起用户内部 id';
COMMENT ON COLUMN indicator_recompute_jobs.scope_json IS '重算范围，如 {"assetClass":"CN_STOCK","intervals":["1d"],"indicators":["MA","BOLL","MACD","KDJ"],"instrumentIds":["CN:SPOT:600519.SH"]}；缺省字段表示该维全选';
COMMENT ON COLUMN indicator_recompute_jobs.status IS 'PENDING | RUNNING | SUCCEEDED | FAILED | CANCELLED';
COMMENT ON COLUMN indicator_recompute_jobs.progress_done IS '已完成标的×周期（或等价工作单元）数';
COMMENT ON COLUMN indicator_recompute_jobs.progress_total IS '计划工作单元总数；入队后尽快估算写入';
COMMENT ON COLUMN indicator_recompute_jobs.error_message IS '失败时的简要原因';
```

### 4.4 约定

- **默认分组：** 名称固定为 **`默认`**；用户首次访问自选 API 时若不存在则创建；**不可删除**（可清空 items）。
- **CSV 导入事务：** 单次请求内 instruments/candles 写入要么全部成功，要么整单回滚；校验失败返回可诊断错误（行号 + 原因），不半成功落库。
- **SQL 直灌：** 允许运维直接写 `instruments`/`candles`（及可选 `categories` / `instrument_categories`）；不经过应用校验时需自行保证 ID 格式、UNIQUE 与 **分类–标的 asset_class 一致**；指标靠 GET 窗口计算或 recompute job 预热。
- **分类唯一：** SYSTEM 在同 `asset_class` 下 `slug` 唯一；USER 在同用户+`asset_class` 下 `slug` 唯一。

---

## 5. API / WebSocket

均需 Access Token（除未来明确公开的健康检查）。错误体沿用 `code` / `message`。金额字段 JSON 为字符串。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/marketdata/instruments` | Query：`assetClass`、`q`、`categoryId`、分页排序；`categoryId` 时只返回该分类成员 |
| GET | `/api/v1/marketdata/instruments/{instrumentId}` | 标的详情；可带所属 `categories` 摘要 |
| GET/POST/PATCH/DELETE | `/api/v1/marketdata/categories`… | 列表/创建/改名/删除；Query：`assetClass`、`scope`；USER 仅本人；SYSTEM 见 §3.1.1 写权限 |
| GET/POST/DELETE | `/api/v1/marketdata/categories/{categoryId}/instruments`… | 分类成员列表 / 批量挂载 / 移除；校验 asset_class |
| GET | `/api/v1/marketdata/candles` | `instrumentId`,`interval`；可选 `from`/`to`/`limit`；响应含 `source`/`asOf` |
| GET | `/api/v1/marketdata/indicators` | `instrumentId`,`interval`,`indicators=…`；窗口计算后返回（不写库） |
| POST | `/api/v1/marketdata/indicators/recompute` | Body：`assetClass?`、`instrumentIds?`、`intervals?`、`indicators?`；**202** + `{ jobId }`；已有 RUNNING 则 **409** |
| GET | `/api/v1/marketdata/indicators/recompute/{jobId}` | 查询 `status` / `progressDone` / `progressTotal` / `errorMessage` |
| POST | `/api/v1/marketdata/sync/crypto` | Body：`venue`,`symbol`,`interval`,`limit` |
| POST | `/api/v1/marketdata/import/csv` | multipart：instruments 与/或 candles；可选 categories / 成员映射 CSV |
| GET/POST/PATCH/DELETE | `/api/v1/watchlists/groups`… | 分组 CRUD；保证「默认」组 |
| GET/POST/DELETE | `/api/v1/watchlists/groups/{id}/items`… | 加删标的；列表可联表最新价 |
| WS | `/ws/marketdata` | 连接带 token；subscribe `instrumentId` + `interval`；推最新 candle |

**后期 Agent 典型编排（不在 P1 实现）：** 鉴权 → 调整 `SYSTEM` 分类成员 → `GET instruments?categoryId=` → 拉 candles/indicators → 产出结论。P1 保证上述 HTTP 稳定、ID/`slug` 可脚本化即可。

字段级请求/响应形状在批准后写入 `docs/superpowers/api/`，不在此展开。

P1 **不做**完整任务中心 UI；recompute 状态以 API（及账户页低调轮询/展示）为准。

---

## 6. Frontend

视觉与交互以 `ui/` 为准；在 `apps/web` 现有 AppShell / 鉴权上落地。

### 6.1 路由

| 路径 | 原型 | 职责 |
| --- | --- | --- |
| `/markets/:marketId` | `market-overview.html` | `cn-stock` \| `crypto`；列表、搜索、星标、进分析 |
| `/markets/:marketId/:instrumentId` | `market-analysis.html` | K 线 + 主/副图指标 + source/asOf |
| `/watchlists`、`/watchlists/:groupId` | `watchlists.html` | 分组与组内标的 |
| `/account` | 已有 | 会话；**CSV 导入**放账户页或账户菜单的低调入口 |
| `/login` | 已有 | 登录；**不展示注册链接** |
| `/register` | — | **隐藏**：不挂公开导航；直接访问重定向到 `/login` |

顶栏市场切换与 `:marketId` 同步；侧栏高亮行情 / 自选。

### 6.2 页面行为

- **行情总览：** `GET instruments?assetClass=`；工具栏支持按 **分类** 筛选（`categoryId`，对齐原型「行业/类型」）；最新价/涨跌优先用最近 `1d` candle；缺数据展示「—」并可引导导入/同步。星标写入「默认」组。
- **K 线分析：** 周期日/周/月/年 → `1d|1w|1M|1y`；主图 **MA 与 BOLL 可各自开关**（可同时叠加）；副图 **MACD / KDJ / 关三选一**。图表库只渲染后端 OHLCV + `values_json`。副标题展示 `source` / `asOf`；侧栏或信息区可展示所属分类。
- **分类管理（轻量）：** P1 不在侧栏单开重型页面；行情筛选用系统+本人用户分类；创建/编辑 USER 分类与挂成员可用简易弹层或账户页低调入口；SYSTEM 维护同入口或 CSV/SQL。
- **自选：** 建组、删非默认组、加删标的；「全部市场」为前端按 `assetClass` 过滤；与分类互不替代。
- **加密同步：** 分析页或工具条「拉取」→ `POST .../sync/crypto`。
- **CSV：** 隐藏入口 → `POST .../import/csv`；成功 toast，可选跳转标的。
- **指标重算：** 与 CSV 同级的低调入口（账户页）；提交后展示 `jobId` 与简单进度（轮询 GET）；非主站导航。SQL 直灌用户也可用同一入口或 curl。
- **WS：** 仅分析页连接 `/ws/marketdata`，subscribe 当前标的+周期；离页断开。列表页 P1 不订阅。

### 6.3 模块建议

`features/markets`（instruments / categories / candles / indicators / chart / ws）、`features/watchlists`；复用 `shared/http`；金额按字符串解析展示。

### 6.4 注册隐藏（P1 产品决策）

覆盖 [web-shell-design](2026-08-01-web-shell-design.md) 中「登录页提供注册入口」的 P0.5 描述：

- 登录页移除「去注册」等入口。
- 路由：`/register` → 重定向 `/login`（可不挂 Register 页面组件）。
- 后端 `POST /api/v1/auth/register` **可不删除**，供运维/后续再开；前端不调用。

---

## 7. Testing & acceptance

### 7.1 后端

- Flyway V3/V4 可重复应用；列 COMMENT 存在。
- 指标 GET：窗口计算返回正确点位（fixture 下 MA/MACD）；**不**要求写出 `indicator_series`。
- 指标 recompute：创建 job → RUNNING → SUCCEEDED；进度字段递增；并发第二单 409；SUCCEEDED 后 `indicator_series` 有对应行。
- 高周期：无原生 `1w`/`1M`/`1y` 时可由 `1d` 聚合得到非空序列；`to`+`limit` 仅返回早于 `to` 的 bars。
- Crypto sync：Adapter mock，验证 upsert 与 `source`/`as_of`。
- CSV：合法入库计数与样例行可断言；非法整单回滚 + 行级错误信息。（对接共享远程库时避免对已有全历史标的做 `hasSize(1)` 类脆弱断言。）
- Watchlist：用户隔离；默认组首访创建且不可删；items 含 `name`/`symbol`。
- Category：SYSTEM/USER 可见性；挂载跨 `asset_class` 被拒；USER 不能改他人分类；`instruments?categoryId=` 过滤正确。
- WS：无 `access_token` 拒握手；subscribe 后可收到推送（测试 publisher 即可）。
- CnPostMarketJob：开关开启仅日志，无未捕获异常。

### 7.2 前端 / E2E

- 未登录 → 登录；登录后进行情。
- **无注册入口**；`/register` → `/login`。
- 市场切换更新列表与 URL。
- 行情页按分类筛选有效。
- 有数据标的：切周期/指标有图，副标题有更新时间。
- 自选：建组、加标的、删非默认组；星标进默认组。
- CSV：隐藏入口上传样例成功（或至少 API + 单元覆盖）。

### 7.3 产品验收清单

1. A 股与加密共用行情壳，统一 `instrumentId`。
2. 四周期 K 线 + 后端 MA/BOLL/MACD/KDJ。
3. 自选分组可用且按用户隔离。
4. 系统/用户分类与标的多对多；分类绑定单一市场；列表可按分类筛。
5. 加密可 sync；A 股可 CSV；盘后 job 仅为骨架。
6. SQL/CSV 灌数后可通过异步 recompute 预热指标缓存；未预热时单标的 GET 窗口计算仍可用。
7. 分析页 WS 推最新 candle。
8. 注册对普通用户不可见。
9. 分类与标的查询 API 稳定，可供后期 Agent 编排（本阶段无人值守 Agent）。

---

## 8. Out of scope reminders

完整任务中心、Agent 自动调分类、分钟线、前端算指标、A 股实时源、盘后灌数实现 —— 均属后续阶段。P1 仅含 **指标重算** 极简异步 job，以及人机/脚本可用的分类 API。

---

## 9. Open decisions（已锁定，备查）

| 项 | 决定 |
| --- | --- |
| 范围 | 行情列表 + K 线 + 自选分组 + 分类（非仅加密） |
| A 股数据 | CSV 自助导入为主；亦支持 SQL 直灌 + recompute；盘后 job 骨架 |
| 指标 | 后端计算；GET 窗口计算（不写库）+ 异步 recompute 落库预热（jobId） |
| 高周期 / 翻页 | `1w`/`1M`/`1y` 可由 `1d` 聚合；`to`+`limit` 左滑历史 |
| 刷新 | HTTP + 鉴权 WS 推最新 candle |
| 架构 | 统一 marketdata 域 |
| 分类 | SYSTEM + USER；与 instruments 多对多；**每分类绑定单一 assetClass** |
| 分类写权限（P1） | 登录用户可写 SYSTEM 与本人 USER；日后收紧 role，不改表 |
| Agent | 后期复用同一 API；P1 不做 |
| 注册 | 前端隐藏 |
| 建表 SQL | 必须带 `COMMENT ON` 字段说明 |
| 默认组名 | `默认`；不可删除 |
| CSV 失败 | 整单事务回滚 |
| recompute 并发 | 全站同时 RUNNING ≤ 1，其余 409 |
