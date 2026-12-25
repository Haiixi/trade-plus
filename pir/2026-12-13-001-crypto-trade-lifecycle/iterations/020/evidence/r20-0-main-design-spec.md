> 派工规格原文副本。仅把三位假测试常量（Key/Secret/Passphrase，与仓库测试代码中的常量相同，不是真实凭据）替换为占位符；其余逐字保留。

# R20 统一设计规格（Deepcoin USDT 永续：真实执行准入 AC-5 + 离线协议执行 AC-6）

本文件是第 20 轮三位实施者共用的契约。冲突时优先级：`pir/2026-12-13-001-crypto-trade-lifecycle/iterations/020/repair-prompt.md`（A 的提示词）> 本规格 > 实施者自行判断（拿不准的按 fail-closed 处理并在返回报告里列出）。

## 0. 对所有实施者的硬约束

- 仓库 `/root/workspace/projects/trade-pulse`，分支 `features/261213-trend-smc-full-chain`，基线 `30645da`（源码基线 `71eccfe`）。只改分配给你的文件范围；不要 `git commit`/`git push`/`git stash`/`git checkout -- .`；不要动 `pir/`、`target/` 之外的非分配文件。工作区里已存在的他人改动（`state.yaml`、`iterations/020/evidence/*`）一律不碰。
- **绝不访问真实网络**：测试进程不得访问 `api.deepcoin.com` 或任何真实交易所。所有 HTTP 走回环（MockWebServer / 本地假服务）。测试凭据只用下列假值：API Key `<测试常量·假Key>`、Secret `<测试常量·假Secret>`、Passphrase `<测试常量·假Passphrase>`。真实凭据不存在于仓库，也不要去找。
- 凭据、签名原文、Passphrase、完整请求头不得出现在日志、异常消息、证据、测试快照中。日志里不得打印 `DC-ACCESS-*` 头、待签名字符串、密钥明文。
- 不得调用（哪怕在测试里被注释掉）Deepcoin 的设杠杆、改保证金/持仓模式、划转、条件单、一键撤单、批量撤单接口。Java 侧**不实现任何交易写接口**（没有下单/撤单客户端），从结构上保证 Java 不可能发订单。
- 真实提交总开关默认关闭（见 §3），用户输入不能打开它。
- **重型命令串行**：同一时刻全机只允许 1 个 `mvn *` / vite build / esbuild / npm build 在跑。只有 Java 实施者可以跑 Maven；Python 实施者只跑 pytest；Web 实施者只跑 `node --test`、`npx tsc -b --noEmit`（或等价类型检查）与 eslint，**不要跑 `npm run build`/vite**（主会话验收时统一跑）。不要调 `MAVEN_OPTS`/`-DargLine`。不要在仓库里跑 `mvn clean/package/install`（常驻服务用的是仓库 `target/` 里的 jar）。
- 不修改历史迁移；新迁移只从 `V67` 起。不提交构建产物、`.env`、`runtime/python/uv.lock`。
- 代码风格跟随周边代码（注释密度、命名、中文注释习惯）。

## 1. Deepcoin 官方事实（已核对，2026-12-20）

来源：官方文档 `https://www.deepcoin.com/docs/<slug>`（英文当前版）与 `https://www.deepcoin.com/docs/zh/<slug>`（中文版）；官方 SDK `github.com/deepcoinapi/openapi_python_example`、`openapi_java_example`、`openapi_golang_example`；官方 CLI `github.com/deepcoinapi/agent-cli`。

### 1.1 签名与请求头（三份 SDK + dcli + 文档一致）
- 生产基址 `https://api.deepcoin.com`；**没有已核实的测试网**。
- 头：`DC-ACCESS-KEY`、`DC-ACCESS-SIGN`、`DC-ACCESS-TIMESTAMP`、`DC-ACCESS-PASSPHRASE`；POST 另加 `Content-Type: application/json`。
- `DC-ACCESS-SIGN = Base64(HMAC-SHA256(secret, timestamp + METHOD + requestPath + rawBody))`；METHOD 大写；GET 的 `rawBody` 为空串；POST 的 `rawBody` 是**实际发送的同一字节串**。
- `DC-ACCESS-TIMESTAMP`：ISO8601 毫秒 UTC，形如 `2026-12-20T12:00:00.123Z`。
- `requestPath` = 路径 +（有参数时）`?` + 查询串。查询串口径（本项目固定）：参数名按字节序升序、`k=v` 用 `&` 连接、值不转义；**值只允许 `^[A-Za-z0-9._~-]*$`**，否则拒绝（`UNSUPPORTED_QUERY_VALUE`），不做转义猜测。
- 响应信封：`{"code":"0","msg":"","data":...}`；`code`（字符串或数字）≠ `"0"` 即失败。`code`/HTTP 状态对应（官方错误码页 `/docs/errorCode`）：50100 API 被冻结(400)、50101 APIKey 与当前环境不匹配(401)、50102 时间戳过期(401)、50103 KEY 头为空(401)、50104 PASSPHRASE 头为空(401)、50105 PASSPHRASE 错误(401)、50106 SIGN 头为空(401)、50107 TIMESTAMP 头为空(401)、50108 券商 ID 不存在(401)、50109 券商域名不存在(401)、50110 无效 IP(401)、50111 无效签名(401)、50112 无效时间戳(401)、50113 无效 KEY(401)、50114 无效授权(401)、50115 无效请求类型(405)。
- 限频：下单/撤单/成交明细/未成交列表/查单/持仓/余额等多数接口 1 次/秒。

### 1.2 接口与字段（已核对）
| 用途 | 方法与路径 | 请求参数 | 响应 `data` |
|---|---|---|---|
| 身份校验 | `GET /deepcoin/account/uid` | 无 | 对象 `{uid}` |
| 永续账户余额 | `GET /deepcoin/account/balances` | `instType`(必填 `SWAP`)、`ccy`(可选) | 数组 `[{ccy,bal,frozenBal,availBal,unrealizedProfit,equity}]`，`equity = bal + unrealizedProfit` |
| 持仓 | `GET /deepcoin/account/positions` | `instType`(必填 `SWAP`)、`instId`(可选) | 数组 `[{instType,mgnMode,instId,posId,posSide,pos,avgPx,lever,liqPx,useMargin,mrgPosition,ccy,uTime,cTime}]`；`pos` 单位=张 |
| 杠杆 | `GET /deepcoin/account/leverage-info` | `instId`、`mgnMode`(`cross`)、`mrgPosition`(`merge`) 全必填 | 对象 `{instId,lever,mgnMode,mrgPosition}` |
| 合约规格(公开) | `GET /deepcoin/market/instruments` | `instType`(必填 `SWAP`)、`instId`(可选)、`uly`(可选) | 数组 `[{instType,instId,uly,baseCcy,quoteCcy,ctVal,ctValCcy,listTime,lever,tickSz,lotSz,minSz,ctType,alias,state,maxLmtSz,maxMktSz}]`；`state`: live/suspend/preopen/settlement |
| 下单 | `POST /deepcoin/trade/order` | `instId,tdMode,side,ordType,sz` 必填；SWAP 必填 `posSide`(long/short)、`mrgPosition`(merge/split)；`clOrdId` 可选（字母区分大小写+数字，1–20 位）；`px` 仅 limit/post_only；`reduceOnly` boolean 仅适用于合约/永续多空模式；`tgtCcy` 仅现货；`ccy` 仅单币种保证金全仓 | 对象 `{ordId,clOrdId,tag,sCode,sMsg}`；`sCode` `"0"` 成功 |
| 按单号查单 | `GET /deepcoin/trade/orderByID` | `instId`、`ordId` 全必填（**不支持 clOrdId**） | 数组（至多 1 个订单对象） |
| 查历史单 | `GET /deepcoin/trade/finishOrderByID` | `instId`、`ordId` | 数组（至多 1 个订单对象） |
| 未成交列表 | `GET /deepcoin/trade/v2/orders-pending` | `instId`(中文版必填，英文版可省)、`index`(必填，页码从 1)、`limit`(≤100，默认 30)、`ordId`(可选) | 数组（订单对象，含 `clOrdId`） |
| 成交明细 | `GET /deepcoin/trade/fills` | `instType`(必填 `SWAP`)、`instId`、`ordId`、`after`、`before`、`begin`、`end`(毫秒时间戳)、`limit`(≤100 默认 100) | 数组 `[{instType,instId,tradeId,ordId,clOrdId,billId,tag,fillPx,fillSz,side,posSide,execType,feeCcy,fee,ts}]`；`fillSz` 单位=张；**无盈亏字段** |
| 历史订单 | `GET /deepcoin/trade/orders-history` | `instType`(必填)、`instId`、`ordType`、`state`(canceled/filled)、`after`、`before`、`limit`、`ordId` | 数组（订单对象，含 `clOrdId`） |
| 撤单 | `POST /deepcoin/trade/cancel-order` | `instId` 必填；`ordId`/`clOrdId` 二选一（同时给优先 `ordId`；`clOrdId` 需 `^[A-Za-z0-9]{1,20}$`） | 对象 `{ordId,clOrdId,sCode,sMsg}` |

订单对象字段：`instType,instId,tgtCcy,ccy,ordId,clOrdId,tag,px,sz,pnl,ordType,side,posSide,tdMode,accFillSz,fillPx,tradeId,fillSz,fillTime,avgPx,state,lever,tpTriggerPx,tpTriggerPxType,tpOrdPx,slTriggerPx,slTriggerPxType,slOrdPx,feeCcy,fee,rebateCcy,source,rebate,category,uTime,cTime`（个别版本含 `reduceOnly`、`rebate`）。订单状态：`live`(等待成交)、`partially_filled`(部分成交)、`filled`(完全成交)、`canceled`(撤单成功)。

官方下单示例中的四个固定组合（全部 `tdMode=cross`、`mrgPosition=merge`，**不含 reduceOnly**）：
- 开多 `side=buy, posSide=long`；平多 `side=sell, posSide=long`；开空 `side=sell, posSide=short`；平空 `side=buy, posSide=short`。

### 1.3 已知不一致与未核实项（一律 fail-closed，不猜）
1. 英文当前版文档另写「查单」为 `GET /deepcoin/trade/order?instId&ordId|clOrdId`（支持客户单号），但中文文档与四种语言官方 SDK 都是 `orderByID` 且只收 `ordId`。**本项目只实现 SDK 口径的 `orderByID`**；未知单恢复不依赖 `GET /deepcoin/trade/order`，改用行内带 `clOrdId` 的三个已核实接口（未成交列表 / 成交明细 / 历史订单）。
2. 平仓是否应带 `reduceOnly` 在 merge 模式下的行为未核实 → **平仓请求不带 `reduceOnly`**，与官方示例逐字段一致；平仓安全靠「本地归属 + 交易所持仓数量证明」（§5.4），不做任何未核实组合。
3. 合约 `sz` 单位：持仓 `pos`/成交 `fillSz` 文档写明「张」，下单 `sz` 文档未明写但示例与之一致 → 本项目 `sz` 一律按张数（整数）发送，并在测试里固定该口径；遇到交易所回执 `sz`/`fillSz` 与本地张数不一致时进入 `BOOKING_HELD`。
4. 手续费币种：成交明细带 `feeCcy`；只支持 `feeCcy == "USDT"`，其它币种进入 `BOOKING_HELD`（保留原始回执，不静默换算）。
5. 订单状态只认 1.2 列出的四个；其它状态值按未终态处理且不记账，标记 `last_reason=UNRECOGNIZED_STATE`，禁止新开仓。
6. 不调用 WebSocket 私有频道；状态与成交全部走 REST 轮询对账。

## 2. 数据库迁移（Java 实施者创建，Python/Web 按此契约编码）

### V67__real_execution_route.sql
```sql
-- 第 20 轮（AC-5）：交易的真实执行意图与 Deepcoin 执行连接路由。
-- NULL = 升级前的存量交易，一律影子；只有显式选择 REAL 且服务端校验通过才写 'REAL'。
ALTER TABLE trade_tasks
    ADD COLUMN execution_channel       VARCHAR(16),
    ADD COLUMN execution_connection_id BIGINT REFERENCES exchange_connections (id);

ALTER TABLE trade_tasks
    ADD CONSTRAINT ck_trade_tasks_execution_channel
        CHECK (execution_channel IS NULL OR execution_channel IN ('SHADOW', 'REAL')),
    ADD CONSTRAINT ck_trade_tasks_real_requires_connection
        CHECK (execution_channel <> 'REAL' OR execution_connection_id IS NOT NULL),
    ADD CONSTRAINT ck_trade_tasks_connection_only_for_real
        CHECK (execution_connection_id IS NULL OR execution_channel = 'REAL');

CREATE INDEX ix_trade_tasks_execution_connection
    ON trade_tasks (execution_connection_id) WHERE execution_connection_id IS NOT NULL;

COMMENT ON COLUMN trade_tasks.execution_channel IS '真实执行意图：NULL|SHADOW 影子（不发真实订单）|REAL 真实执行（需 execution_connection_id，且受部署级总开关约束）';
COMMENT ON COLUMN trade_tasks.execution_connection_id IS 'REAL 交易的执行连接 exchange_connections.id（须属主、同账户、DEEPCOIN、MAINNET、ACTIVE）';

ALTER TABLE exchange_connections ADD COLUMN status_reason VARCHAR(64);
COMMENT ON COLUMN exchange_connections.status_reason IS '最近一次校验结果码（INVALID_API_KEY/INVALID_SECRET/INVALID_PASSPHRASE/KEY_ENV_MISMATCH/PERMISSION_DENIED/API_FROZEN/TIMESTAMP_REJECTED/IP_NOT_ALLOWED/NETWORK_UNREACHABLE 等）';
```

### V68__order_submit_intents.sql
```sql
-- 第 20 轮（AC-6）：真实执行订单的耐久提交意图（一个 orders 行至多一条），以及交易所成交去重列。
-- 客户单号在发外部请求之前落库；SENDING/UNKNOWN 状态永不自动重发。
CREATE TABLE order_submit_intents (
    id                   BIGSERIAL PRIMARY KEY,
    order_id             BIGINT        NOT NULL UNIQUE REFERENCES orders (id),
    client_order_id      VARCHAR(20)   NOT NULL UNIQUE,
    account_id           BIGINT        NOT NULL REFERENCES accounts (id),
    trade_task_id        BIGINT        REFERENCES trade_tasks (id) ON DELETE SET NULL,
    allocation_id        BIGINT,
    connection_id        BIGINT        NOT NULL REFERENCES exchange_connections (id),
    venue                VARCHAR(16)   NOT NULL,
    inst_id              VARCHAR(32)   NOT NULL,
    market_instrument_id VARCHAR(64)   NOT NULL,
    direction            VARCHAR(8)    NOT NULL,
    position_effect      VARCHAR(8)    NOT NULL,
    order_type           VARCHAR(16)   NOT NULL,
    leverage             INTEGER       NOT NULL,
    contracts            NUMERIC(36, 18) NOT NULL,
    contract_value       NUMERIC(36, 18) NOT NULL,
    planned_base_qty     NUMERIC(36, 18) NOT NULL,
    limit_price          NUMERIC(36, 18),
    spec_json            JSONB         NOT NULL,
    state                VARCHAR(24)   NOT NULL,
    venue_order_id       VARCHAR(64),
    filled_contracts     NUMERIC(36, 18) NOT NULL DEFAULT 0,
    avg_fill_px          NUMERIC(36, 18),
    fee_total            NUMERIC(36, 18) NOT NULL DEFAULT 0,
    fee_ccy              VARCHAR(16),
    realized_pnl         NUMERIC(36, 18) NOT NULL DEFAULT 0,
    send_attempts        INTEGER       NOT NULL DEFAULT 0,
    last_submitted_at    TIMESTAMPTZ,
    cancel_requested_at  TIMESTAMPTZ,
    cancel_sent_at       TIMESTAMPTZ,
    last_reason          VARCHAR(64),
    last_detail          TEXT,
    raw_last_response    JSONB,
    created_at           TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_osi_client_order_id CHECK (client_order_id ~ '^[A-Z0-9]{1,20}$'),
    CONSTRAINT ck_osi_state CHECK (state IN (
        'PENDING', 'SENDING', 'UNKNOWN', 'OPEN', 'PARTIAL', 'FILLED', 'CANCELED',
        'REJECTED', 'CANCEL_PENDING', 'CANCEL_SENDING', 'BOOKING_HELD')),
    CONSTRAINT ck_osi_contracts CHECK (contracts > 0 AND contracts = trunc(contracts)),
    CONSTRAINT ck_osi_leverage CHECK (leverage BETWEEN 1 AND 10)
);

CREATE UNIQUE INDEX uq_osi_venue_order_id
    ON order_submit_intents (venue, venue_order_id) WHERE venue_order_id IS NOT NULL;
CREATE INDEX ix_osi_account_inst_state
    ON order_submit_intents (account_id, inst_id, state);
CREATE INDEX ix_osi_connection_state
    ON order_submit_intents (connection_id, state);
CREATE INDEX ix_osi_trade_task
    ON order_submit_intents (trade_task_id) WHERE trade_task_id IS NOT NULL;

COMMENT ON TABLE order_submit_intents IS '真实执行提交意图：状态机 PENDING→SENDING→{OPEN|PARTIAL→FILLED|CANCELED, UNKNOWN, REJECTED}；CANCEL_PENDING→CANCEL_SENDING→CANCELED；SENDING/UNKNOWN 永不自动重发';
COMMENT ON COLUMN order_submit_intents.client_order_id IS '交易所客户单号：TP + base36(毫秒时间戳,补零 9 位) + base36(orders.id,补零 9 位)，共 20 位大写字母数字；外部请求前落库';
COMMENT ON COLUMN order_submit_intents.spec_json IS '建单时的合约规格快照 {ctVal,ctValCcy,lotSz,minSz,tickSz,maxMktSz,maxLmtSz,lever,state,quoteCcy,ctType}';

ALTER TABLE fills
    ADD COLUMN venue          VARCHAR(16),
    ADD COLUMN venue_trade_id VARCHAR(64),
    ADD COLUMN fee_ccy        VARCHAR(16),
    ADD COLUMN contracts      NUMERIC(36, 18),
    ADD COLUMN realized_pnl   NUMERIC(36, 18);

CREATE UNIQUE INDEX uq_fills_venue_trade_id
    ON fills (venue, venue_trade_id) WHERE venue_trade_id IS NOT NULL;

COMMENT ON COLUMN fills.venue_trade_id IS '交易所成交编号（Deepcoin tradeId）；与 venue 组成部分唯一索引，重复轮询/推送不重复入账';
```

意图状态语义（Python 状态机，Java 只创建与本地取消）：
- `PENDING` 已落库未发送（可安全发送）；`SENDING` 已提交「即将发送」标记（崩溃窗口，**永不重发**）；`UNKNOWN` 已发但结果不明（**永不重发**，只读恢复）；`OPEN` 交易所已受理未成交；`PARTIAL` 部分成交；`FILLED` 全部成交；`CANCELED` 已撤（可含部分成交）；`REJECTED` 明确被拒（交易所或本地准入，均未成交）；`CANCEL_PENDING` 已请求撤单未发送；`CANCEL_SENDING` 撤单请求已发未确认（**不重发撤单**，只读查询确认）；`BOOKING_HELD` 收到无法正确入账的成交（费用币种不支持、数量不一致等），保留原始回执，等待人工处理，并阻止新开仓。
- `orders.status` 保持既有五值：`NEW`(PENDING) / `SUBMITTED`(SENDING、UNKNOWN、OPEN、PARTIAL、CANCEL_PENDING、CANCEL_SENDING、BOOKING_HELD) / `FILLED` / `CANCELED` / `REJECTED`。细粒度状态只在意图表。

## 3. 配置与环境变量

Java `application.yml`（默认值必须是关闭/生产基址）：
```yaml
tradepulse:
  deepcoin:
    base-url: ${TRADEPULSE_DEEPCOIN_BASE_URL:https://api.deepcoin.com}
    real-submit-armed: ${TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED:false}
    read-timeout-ms: 5000
```
- `tradepulse.deepcoin.real-submit-armed`（部署级真实提交武装开关，默认 `false`）：只有部署环境变量能打开；任何请求体/用户输入都不能改变它。测试里只有显式设为 `true` 且 `base-url` 指向回环假服务的测试类才能让 REAL 准入通过。
- Python 执行引擎环境变量（默认关闭）：`TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED`（空/false=关）、`TRADEPULSE_DEEPCOIN_BASE_URL`（默认 `https://api.deepcoin.com`）。Python 侧真实下单/撤单发送条件 = 武装开关开 **且** （基址主机是回环地址 `127.0.0.1`/`localhost`/`::1` **或** 同时显式设置 `TRADEPULSE_ALLOW_MAINNET`），否则一律 `DEEPCOIN_SUBMIT_DISABLED` 拒绝且零外写。只读查询/对账不受开关影响。
- Python 调 Java 准入：复用 `TRADEPULSE_RISK_API_BASE_URL`、`TRADEPULSE_INTERNAL_TOKEN`、`TRADEPULSE_RISK_API_TIMEOUT_SEC`。

## 4. Java 侧设计（tradepulse-bootstrap）

### 4.1 签名与客户端（包 `com.tradepulse.exchange.deepcoin`）
- `DeepcoinSigner`：`static String timestamp(Instant)` → `yyyy-MM-dd'T'HH:mm:ss.SSS'Z'`（UTC）；`static String sign(String secret, String timestamp, String method, String requestPathWithQuery, String rawBody)`；`static String canonicalQuery(Map<String,String>)`（键排序，值校验 `^[A-Za-z0-9._~-]*$`，不合法抛 `IllegalArgumentException`）。
- 测试向量（secret=`<测试常量·假Secret>`，ts=`2026-12-20T12:00:00.123Z`）：
  - GET `/deepcoin/account/uid` → `gfewUSG3mMPAJxb7pGAuKAfh27E7ESPRCN70w+DlpC4=`
  - GET `/deepcoin/account/positions?instId=BTC-USDT-SWAP&instType=SWAP` → `opoj3qtfqvd8q3wGxOJAH+6OubaPSoip6N9k9m6ZhxU=`
  - POST `/deepcoin/trade/order`，body=`{"clOrdId":"TP000000123ABC000000456","instId":"BTC-USDT-SWAP","mrgPosition":"merge","ordType":"market","posSide":"long","side":"buy","sz":"3","tdMode":"cross"}` → `QaKyJThLECTdvHYevV52hR2qP7F7IoxK4gMoFqnVxMo=`
- `DeepcoinClient`（`RestClient` + `SimpleClientHttpRequestFactory` 超时，跟随 `OkxVerifyClient` 模式）：只读方法 `getUid(creds)`、`getBalances(creds, instType, ccy)`、`getPositions(creds, instType, instId)`、`getLeverageInfo(creds, instId, mgnMode, mrgPosition)`、`getInstruments(instType, instId)`（公开，不签名）。`creds` = 一次性对象 `(apiKey, apiSecret, passphrase)`，只在调用栈内存在，禁止 `toString()` 输出、禁止日志。统一解析信封：`code` 归一为字符串；≠`"0"` 抛 `DeepcoinException(code, msg, httpStatus)`；网络/超时/非 JSON 抛 `DeepcoinUnavailableException`。**不实现** order/cancel。
- 连接校验接入 `ExchangeConnectionService.verifyConnection`：DEEPCOIN 分支改为：
  1. `network != MAINNET` → INVALID，`status_reason=VENUE_NETWORK_UNSUPPORTED`（没有已核实测试网，不拿生产基址去校验 TESTNET 连接）。
  2. 缺 Key/Secret/Passphrase 任一 → INVALID，`status_reason=CREDENTIALS_INCOMPLETE`。
  3. 解密后调 `getUid`（签名私有只读）→ 成功再调 `getBalances(SWAP, USDT)` 确认合约账户可读 → `status=ACTIVE`、`status_reason=NULL`、`last_verified_at=now`。
  4. 失败分类（INVALID + `status_reason`）：50113→`INVALID_API_KEY`；50111→`INVALID_SECRET`；50105→`INVALID_PASSPHRASE`；50101→`KEY_ENV_MISMATCH`；50114→`PERMISSION_DENIED`；50100→`API_FROZEN`；50102/50112→`TIMESTAMP_REJECTED`；50110→`IP_NOT_ALLOWED`；其它业务码→`VENUE_REJECTED`；`DeepcoinUnavailableException`（超时/连接失败/5xx/非 JSON）→ **状态不变**（PENDING 仍是 PENDING，ACTIVE 仍是 ACTIVE），`status_reason=NETWORK_UNREACHABLE`，只写 `last_error`。
  5. 校验接口的响应要带 `status`、`statusReason`、`verified: boolean`，不得把网络不可达或凭据错误表示成成功。
  - `Connection` 实体/视图增加 `statusReason`；现有 OKX/BINANCE 分支行为不变。

### 4.2 品种映射与订单组合（单一事实来源，Python 有同表副本，测试互证）
- 映射表（首发仅两条，其它一律 `INSTRUMENT_NOT_MAPPED`）：`BINANCE:SWAP:BTC-USDT` → `BTC-USDT-SWAP`；`BINANCE:SWAP:ETH-USDT` → `ETH-USDT-SWAP`。行情标的仍是 Binance 永续 K 线；不伪造 Deepcoin K 线。
- 开平映射：`(LONG,OPEN)→(buy,long)`、`(LONG,CLOSE)→(sell,long)`、`(SHORT,OPEN)→(sell,short)`、`(SHORT,CLOSE)→(buy,short)`；其它组合、`posSide`/`tdMode`/`mrgPosition` 的任何其它取值一律 `ORDER_COMBO_UNSUPPORTED`。请求体固定字段：`instId, tdMode="cross", side, posSide, mrgPosition="merge", ordType, sz, clOrdId`（限价加 `px`）。不带 `reduceOnly`、`ccy`、`tgtCcy`、`tag`、止盈止损字段。
- 张数换算：`contracts = floor(baseQty / ctVal / lotSz) * lotSz`（Decimal，禁止四舍五入；`contracts < minSz` → `SIZE_BELOW_MIN`；`> maxMktSz`(市价) 或 `> maxLmtSz`(限价) → `SIZE_ABOVE_MAX`；规格缺失/非正数/`state != live`/`quoteCcy != USDT`/`ctType` 非空且非 `linear` → `INSTRUMENT_SPEC_INVALID`）。
- 限价：`px` 按 `tickSz` 取整，买入向下、卖出向上（不改善价格），`px <= 0` 拒绝。REAL 路径限价单必须带 `limit_price`。

### 4.3 统一准入 `RealExecutionAdmissionService`（包 `com.tradepulse.execution`）
输入 `AdmissionRequest{taskId, accountId, strategyId, instrumentId(行情标的), allocationId, direction, positionEffect, orderType, leverage, baseQty, limitPrice}`；输出 `AdmissionResult{allowed, checks: [{code, passed, messageZh}], snapshot}`。**固定顺序、稳定原因码**，任一失败即 `allowed=false` 且短路（未执行的检查不列出）：
1. `REAL_SUBMIT_DISARMED`（部署开关关；UI 用它展示「本轮未开启真实下单」）
2. `TASK_NOT_REAL`（交易无显式 REAL 意图 → 影子，仅用于资格展示，不算失败拒绝）、`TASK_DISABLED`（仅开仓：交易未开启或被暂停）、`TASK_ARCHIVED`
3. 路由：`ROUTE_CONNECTION_MISSING` / `ROUTE_CONNECTION_NOT_OWNED`（连接 `user_id` ≠ 交易属主）/ `ROUTE_CONNECTION_ACCOUNT_MISMATCH`（连接绑定的 `account_id` ≠ 交易账户）/ `ROUTE_CONNECTION_VENUE`（非 DEEPCOIN）/ `ROUTE_CONNECTION_NETWORK`（非 MAINNET）/ `ROUTE_CONNECTION_NOT_ACTIVE`
4. `ACCOUNT_FROZEN`、`ACCOUNT_NOT_LIVE`（账户 mode ≠ LIVE 或 asset_class ≠ CRYPTO）
5. 既有风控：`RISK_KILL_SWITCH`、`RISK_COOLDOWN`（仅开仓），以及调用现有 `OrderRiskEvaluator.evaluateCore`（mode=LIVE）被拦时映射为 `RISK_LIMIT_BREACH`，`messageZh` 用现有 `blockedMessage()`
6. `STRATEGY_MISMATCH`（策略非 ACTIVE/非属主/asset_class 不一致）、`SUBSCRIPTION_MISMATCH`（订阅非 ACTIVE，或 `execution_json` 的账户/资金桶与交易不一致）
7. `INSTRUMENT_NOT_MAPPED`
8. 交易所只读预检（任一读失败 → `VENUE_READ_FAILED`，fail-closed）：`INSTRUMENT_SPEC_INVALID`、`LEVERAGE_OUT_OF_RANGE`（不在 1–10）、`LEVERAGE_MISMATCH`（`leverage-info(cross, merge)` 返回的 `lever` ≠ 订单杠杆，或回显的 `mgnMode/mrgPosition` ≠ cross/merge；**绝不调设杠杆**）、`ORDER_COMBO_UNSUPPORTED`、`SIZE_BELOW_MIN` / `SIZE_ABOVE_MAX`、`PRICE_MISSING` / `PRICE_STALE`（最新收盘价缺失或超过 max(3×周期, 5 分钟)）、`MARGIN_INSUFFICIENT`（估算初始保证金 + 手续费缓冲 + 安全余量 > 交易所 `availBal(USDT)`）、`BUCKET_BUDGET_EXCEEDED`（本地资金桶预算不足，按桶口径）
9. D3 与来源不明（仅开仓）：`D3_TRADE_OCCUPIED`（同账户同合约上存在其它交易的非终态意图或 REAL 持仓）、`UNKNOWN_ORDER_PENDING`（本交易存在 SENDING/UNKNOWN/BOOKING_HELD 意图）、`VENUE_POSITION_UNATTRIBUTED`（交易所在该合约上有持仓，且不能逐笔证明等于本交易本地归属持仓：方向、张数完全一致）、`VENUE_ORDER_UNATTRIBUTED`（交易所未成交单中存在 `clOrdId` 不属于本账户连接下本地意图的订单）
10. 平仓专属：`POSITION_NOT_OWNED`（本地无 `trade_task_id == taskId` 且数量 > 0 的持仓行）、`VENUE_POSITION_INSUFFICIENT`（交易所对应 `instId/posSide` 持仓张数 < 平仓张数）。平仓不受 `TASK_DISABLED`、`RISK_KILL_SWITCH`、`RISK_COOLDOWN`、D3 限制（只减仓）。
- 保证金估算：`notional = contracts × ctVal × refPrice`；`initialMargin = notional / leverage`；`feeBuffer = notional × 0.001`；`safety = initialMargin × 0.05`；`required = initialMargin + feeBuffer + safety`。`refPrice` 取行情标的最新收盘价（不用计划入场价）。本地资金桶口径：本应用在该桶上的 REAL 持仓保证金占用 + 非终态开仓意图的估算保证金 + 本次 `initialMargin` ≤ 桶金额。
- `snapshot`（通过内部接口给 Python）：`{instId, ctVal, ctValCcy, lotSz, minSz, tickSz, maxMktSz, maxLmtSz, contracts, leverage, refPrice, initialMargin, feeBuffer, safety, required}`。

### 4.4 路由、意图创建与入口接入
- `RealExecutionRouteService`：`routeOf(task)` 校验并返回可用连接；`TradeTaskService.create/patch` 接受 `executionChannel`(`SHADOW`|`REAL`，缺省 SHADOW) 与 `executionConnectionPublicId`；REAL 时在保存即做结构校验（属主/同账户/DEEPCOIN/MAINNET/ACTIVE，失败返回 422 稳定原因码）；SHADOW 或 NULL 时清空连接。`TradeTaskView` 增加 `executionChannel`、`executionConnection{publicId,venue,network,label,status,statusReason}|null`。
- `enable`：REAL 交易在现有校验之后追加完整准入（开仓口径，`baseQty` 取按计划口径估算的一笔数量：`amount` 全额按 1 倍杠杆折算的基础币数量上限；若无法估算则用 `minSz×ctVal` 的最小量只为跑通非数量类检查），失败项以同一 `Failure(code,messageZh,hintZh)` 结构返回 422；影子交易行为不变（继续返回 `LIVE_SHADOW_NOTICE_ZH`）。REAL 交易开启成功时不返回影子提示，而是返回新的提示 `realNoticeZh`：「真实执行已开启：订单将发送到 Deepcoin USDT 永续（全仓/合并仓位）」；若部署开关关闭则 enable 必然失败于 `REAL_SUBMIT_DISARMED`。
- 订单落库钩子（**唯一 REAL 下单入口**）：`PaperService` 在订单实体首次落库前，按 `order.tradeTaskId` 取交易；交易为 REAL 时：校验 `order.mode=LIVE`、`connection_id=交易的 execution_connection_id`、`venue=DEEPCOIN`；跑完整准入（按订单的方向/开平/类型/杠杆/数量/限价）；通过后与订单**同一事务**创建 `OrderSubmitIntent`（状态 `PENDING`，`client_order_id = "TP" + pad9(base36(nowMs)) + pad9(base36(order.id))`，`spec_json` 为规格快照，`contracts` 按 §4.2 计算）。准入失败抛 422：`ErrorCode.VALIDATION_ERROR`，message=`REAL_ADMISSION_FAILED: <code>`，`messageZh` 用该检查的 `messageZh`。非 REAL 交易的订单路径逐字节不变。
- `SignalPlanPoller.handleSignal`：LIVE 上下文且交易为 REAL 时不再写 `LIVE_NOT_SUPPORTED` 影子，而是走与 PAPER 相同的计划推导与数量计算，新建计划并进入现有 `dispatch → autoExecute`；在计划生成前先跑准入，失败则 `savePlanRejectedShadow(..., "REAL_ADMISSION:" + code)` 并返回（不建计划、不建订单）。影子交易（NULL/SHADOW）保持现有 `LIVE_NOT_SUPPORTED` 行为。
- `disable(principal, publicId, closePositions)`：REAL 交易额外处理——
  - 本交易 `PENDING` 意图：本地取消（`orders.status=CANCELLED`、`state=CANCELED`、`last_reason=TASK_DISABLED`），零外写。
  - 本交易 `OPEN/PARTIAL`（挂单中）意图：只有部署开关开且连接可用时才置 `CANCEL_PENDING`+`cancel_requested_at`（由 Python 发一次撤单）；否则保持原状并在交易日志写明「真实撤单未开启，挂单仍在交易所」。
  - `SENDING/UNKNOWN/BOOKING_HELD`：不动（由对账恢复），日志写明。
  - `closePositions=true`：若本交易存在 SENDING/UNKNOWN/BOOKING_HELD 意图 → 抛 409 `UNKNOWN_ORDER_PENDING`；对每个本交易 REAL 持仓行，读交易所持仓，要求 `instId/posSide` 存在且张数与本地持仓张数完全一致，否则 409 `VENUE_POSITION_MISMATCH`（不自动全平）；通过后为每行创建市价平仓单 + 意图（`position_effect=CLOSE`，张数=本地张数），由 Python 执行。校验失败时 disable 整体不生效（保持现有「先校验再变更」语义）。
  - 不得撤销其它交易或来源不明的订单；不调用任何全局撤单接口。

### 4.5 REST 契约（Java 实现，Web/Python 消费）
- `GET /api/v1/execution/eligibility`（登录用户）参数二选一：`tradeTaskPublicId`；或 `accountPublicId` + `instrumentId` + 可选 `connectionPublicId`（新建交易前的预估，此时跳过 TASK_* 检查）。响应：
  ```json
  {"executionChannel":"REAL","realSubmitArmed":false,"allowed":false,
   "connection":{"publicId":"…","venue":"DEEPCOIN","network":"MAINNET","label":"…","status":"ACTIVE","statusReason":null},
   "checks":[{"code":"REAL_SUBMIT_DISARMED","passed":false,"messageZh":"本轮未开启真实下单：部署级真实提交开关处于关闭状态"}],
   "blockedCodes":["REAL_SUBMIT_DISARMED"]}
  ```
  影子交易返回 `executionChannel="SHADOW"`、`connection=null`、`checks=[]`、`allowed=false`。
- `POST /internal/v1/execution/admission`（`X-Internal-Token`，常量时间比较，未配置令牌时 404，沿用 `InternalRiskController` 模式）：请求 `{"orderId": <orders.id>}`；响应 `{"allowed":true,"checks":[…],"snapshot":{…}|null}`。订单不存在 404；非 REAL 订单 422。
- `GET /api/v1/trade-tasks/{publicId}/submit-intents`：本交易意图列表（按 id 倒序），字段 `orderPublicId, clientOrderId, venueOrderId, instId, marketInstrumentId, direction, positionEffect, orderType, contracts, filledContracts, avgFillPx, feeTotal, feeCcy, realizedPnl, state, lastReason, lastDetail, createdAt, updatedAt`。不返回 `raw_last_response`。
- 现有 `POST /api/v1/exchange/connections/{id}/verify` 响应增加 `statusReason`、`verified`。

### 4.6 文档（Java 实施者负责）
- 新增 `docs/superpowers/specs/2026-12-20-deepcoin-perpetual-real-execution-design.md` 与 `docs/superpowers/api/2026-12-20-deepcoin-perpetual-real-execution-api.md`：写清维度拆分（账户 LIVE / 自动人工 / REAL 意图）、数据模型与状态机、统一准入检查表与原因码、REST 契约、配置开关、官方事实表（§1，带来源 URL 与「未核实项」小节）、永续账务口径与数值例子（§5.5）、D3 与停用语义、回滚（down：删意图表与新增列/约束；存量 REAL 交易需先切回 SHADOW）、以及「本轮未实施：保护性止损、条件单两腿互斥、裸仓兜底、手续费非 USDT 场景；真实开关保持关闭；AC-7 未验证」。
- 顺手修订第 19 轮评审 O-1：`docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` 第 254、257 行与 `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` 第 417 行，把旧事件键口径同步为 `sl-tp:<accountId>:<instrumentId>:<planPublicId>:<positionId>:<kind>`（同计划多持仓不合并）。

## 5. Python 侧设计（runtime/python/tradepulse_runtime/execution_engine）

### 5.1 适配器 `deepcoin.py`
- `iso_timestamp(dt: datetime) -> str`；`sign(secret, timestamp, method, request_path, raw_body) -> str`；`canonical_query(params) -> str`（§1.1 口径）。使用 §4.1 的同一组测试向量断言。
- `DeepcoinClient(client: httpx.Client, base_url, creds)`，方法：`place_order(payload) -> PlaceResult`、`get_order(inst_id, ord_id)`（`orderByID`，查不到再试 `finishOrderByID`）、`list_pending(inst_id)`（`index=1`、`limit=100`）、`list_fills(inst_id, ord_id=None, begin_ms=None)`（`instType=SWAP`、`limit=100`）、`list_history(inst_id)`、`cancel_order(inst_id, ord_id)`。每个端点两次调用间隔 ≥1.1 秒（进程内节流）。
- 结果分类（写请求）：`Accepted(venue_order_id, raw)`（HTTP 2xx、信封 `code=="0"`、`sCode=="0"`、`ordId` 非空）；`Rejected(code, msg, http_status)`（信封可解析且 `code!="0"` 或 `sCode!="0"`）；`Unknown(reason)`（超时/连接断开/5xx/响应不可解析/2xx 但缺字段）。读请求：`ReadResult(data)` 或 `ReadFailed(reason)`。信封 `code` 兼容字符串与数字。
- `build_order_payload(...)`（§4.2 映射与字段，非法组合抛 `UnsupportedOrderCombo`）、`contracts_from_base_qty(base_qty, ct_val, lot_sz, min_sz, max_sz)`、`round_price(px, tick_sz, direction)`。全部 Decimal 精确运算，`sz`/`px` 以无多余小数的十进制字符串发送（整数张数不带小数点）。
- 日志只写方法、路径、订单号与结果分类，不写头、签名、密钥。

### 5.2 提交路径 `real_execution.py`（由 `engine.process_order` 在 `order.venue == "DEEPCOIN"` 时调用）
```
intent = db.load_submit_intent(order_id)        # 必须存在；缺失 → reject_order("INTENT_MISSING")，零外写
若 intent.state != PENDING：按意图状态修正 orders.status 后返回（绝不发送）
admission = admission_api.evaluate_order(order_id)   # POST /internal/v1/execution/admission，失败/超时/非 200 → 不允许
若不允许：reject_order(f"ADMISSION_DENIED:{code}")；intent → REJECTED（last_reason=code）；commit；零外写
Python 本地守卫（与 Java 同场景，任何一项不过 → REJECTED，零外写）：
  开关未开或基址非回环且未 ALLOW_MAINNET → DEEPCOIN_SUBMIT_DISABLED
  连接 venue != DEEPCOIN / network != MAINNET / status != ACTIVE → ROUTE_INVALID
  intent.venue != DEEPCOIN / order.mode != LIVE / order.connection_id != intent.connection_id → ROUTE_MISMATCH
  交易未开启或被暂停（trade_task_id 非空时）→ TASK_DISABLED
  同账户同合约存在其它交易的非终态意图，或本交易存在 SENDING/UNKNOWN/BOOKING_HELD → D3_TRADE_OCCUPIED / UNKNOWN_ORDER_PENDING（仅开仓）
  平仓：本地持仓归属与数量不足 → POSITION_NOT_OWNED
张数复核：contracts_from_base_qty(planned_base_qty, contract_value, lotSz, minSz) 必须等于 intent.contracts，否则 REJECTED SIZE_MISMATCH
# —— 不可逆点 ——
UPDATE order_submit_intents SET state='SENDING', send_attempts=send_attempts+1, last_submitted_at=NOW()
  WHERE id=? AND state='PENDING'            # 影响行数必须为 1，否则放弃（不发送）
UPDATE orders SET status='SUBMITTED' WHERE id=? AND status='NEW'
COMMIT                                       # 提交之后，任何进程都不得再为该意图发第二张单
result = client.place_order(payload)         # 唯一一次外部下单写请求
Accepted → intent OPEN（venue_order_id 绑定，唯一索引冲突视为异常进入 BOOKING_HELD）
Rejected → intent REJECTED；orders REJECTED，reject_reason=f"VENUE_REJECTED:{code}:{msg}"
Unknown  → intent UNKNOWN（venue_order_id 留空）
```
LIMIT 订单：`process_order` 现有的「LIMIT+LIVE 一律拒绝」对 `venue == "DEEPCOIN"` 的订单放行到真实路径（真实路径自己校验限价与 tick）。

### 5.3 对账与恢复 `reconcile_real_intents(conn)`（主循环每 `REAL_RECONCILE_SEC`，默认 5 秒）
对每条非终态意图（`SENDING/UNKNOWN/OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING/BOOKING_HELD`）以及近 10 分钟内进入终态但仍有未入账成交的意图：
1. `SENDING` 且 `last_submitted_at` 早于 60 秒前 → 置 `UNKNOWN`（崩溃窗口收敛），永不重发。
2. `UNKNOWN`：依次（每轮每个意图最多一个请求，遵守限频）用 `list_pending(inst_id)`、`list_fills(inst_id, begin_ms=created_at)`、`list_history(inst_id)` 找 `clOrdId == client_order_id` 的行；找到则绑定 `venue_order_id` 并按其状态落到 OPEN/PARTIAL/FILLED/CANCELED；三轮（三个接口各查过一次）都没有 → 保持 `UNKNOWN`（待核对，阻止新开仓），不得伪造终态。
3. 有 `venue_order_id` 的 `OPEN/PARTIAL`：`get_order` → 按 `state` 与 `accFillSz` 更新意图；`list_fills(inst_id, ord_id)` → 新成交入账（§5.4）。
4. `FILLED`/`CANCELED` 判定：交易所状态为 `filled` 或累计成交张数 == 意图张数 → `FILLED`；交易所状态 `canceled` → 先把成交明细全部入账再置 `CANCELED`（保留已成交部分）；未识别状态 → 不改状态，记 `last_reason=UNRECOGNIZED_STATE`。
5. `CANCEL_PENDING`：仅当开关允许写且订单有 `venue_order_id` → 先 `UPDATE … SET state='CANCEL_SENDING', cancel_sent_at=NOW() WHERE id=? AND state='CANCEL_PENDING'` 并提交（影响 1 行才继续），再发**唯一一次** `cancel_order`；`sCode=="0"` → 等后续查询确认 `canceled`；明确失败（如已成交/订单不存在）→ 回到按查询为准的状态，`last_reason=CANCEL_REJECTED:<sCode>`；超时/不可解析 → 保持 `CANCEL_SENDING`，只靠查询确认，不重发撤单。开关关闭 → 保持 `CANCEL_PENDING`，`last_reason=DEEPCOIN_SUBMIT_DISABLED`。
6. 任何一步读失败（限频、网络、5xx）→ 本轮跳过该意图，下一轮重试；读失败不改变状态。
- 重启后：`NEW + PENDING` 的订单会被重新认领并按 §5.2 发送（此前必然未发）；`SUBMITTED` 的订单不会被 `claim_one` 认领，只走对账；`SENDING/UNKNOWN` 永不重发。
- 旧影子/现货路径不回归：`db.list_submitted_live_orders` 排除 `venue='DEEPCOIN'`；Binance/OKX 用户流处理器不得处理 DEEPCOIN 订单；PAPER 强平扫描必须排除 REAL 持仓（加测试：REAL 持仓不会被强平引擎生成订单）。

### 5.4 永续账务 `perp_ledger.py` + `db.apply_perp_fill`
每笔交易所成交（`tradeId` 去重）一个事务：先 `SELECT … FROM order_submit_intents WHERE id=? FOR UPDATE`，再 `INSERT INTO fills (…, venue, venue_trade_id …) VALUES … ON CONFLICT (venue, venue_trade_id) WHERE venue_trade_id IS NOT NULL DO NOTHING`；影响 0 行 = 重复推送，直接回滚跳过，不重复记账。入账前校验：`feeCcy == "USDT"`、`fillSz` 为整数张且 ≤ 剩余未成交张数、`clOrdId/ordId` 与意图一致、方向与意图一致；不满足 → 回滚该笔，意图置 `BOOKING_HELD`（保留原始回执到 `raw_last_response`，`last_detail` 写原因），不静默算错。
记账规则（`base = contracts × ctVal`；`L` = 意图杠杆；`f` = 该笔手续费；全部 Decimal）：
- 开仓（OPEN，多或空）：`notional = base × px`；`marginAdd = notional / L`；持仓 `qty += base`，`avg = (qty_old×avg_old + base×px)/(qty_old+base)`，`margin += marginAdd`；`accounts.cash -= (marginAdd + f)`；`realized_pnl = 0`；`orders.margin`（OPEN 时）累加 `marginAdd`。
- 平仓（CLOSE）：`closedQty = min(base, 持仓 qty)`；`marginRelease = 持仓.margin × closedQty / 持仓.qty`；多头 `pnl = (px − avg) × closedQty`，空头 `pnl = (avg − px) × closedQty`；`accounts.cash += marginRelease + pnl − f`；持仓 `qty -= closedQty`、`margin -= marginRelease`；`qty == 0` 删除持仓行。
- 持仓行键沿用 V66 五键 `(account_id, instrument_id=行情标的, allocation_id, direction, trade_task_id)`，带 `leverage`；`trade_task_id` 非空时沿用 `_require_trade_scope_schema` 约定。
- `fills` 行：`quantity=base, price=px, fee=f, fee_ccy, contracts, realized_pnl, direction, position_effect, leverage, venue='DEEPCOIN', venue_trade_id=tradeId`。
- 意图累计：`filled_contracts += contracts`；`avg_fill_px = Σ(contracts×px)/filled_contracts`；`fee_total += f`；`fee_ccy='USDT'`；`realized_pnl` 仅平仓累加。
- 订单终态只在 §5.3 第 4 步写（`orders.status` 与 `reject_reason`），成交入账不改订单状态。
- 数值例子（写进测试与文档）：`ctVal=0.001`、`L=5`。开多 3 张 @100000，费 0.09：base 0.003 BTC，名义 300，保证金 60，现金 −60.09，持仓 qty 0.003 / avg 100000 / margin 60。部分平多 1 张 @110000，费 0.033：释放 20，盈亏 (110000−100000)×0.001=10，现金 +29.967，持仓 qty 0.002 / margin 40。平多 2 张 @110000，费 0.066：释放 40，盈亏 20，现金 +59.934，持仓删除。现金净变动 +29.811 = 盈亏 30 − 手续费 0.189。
- 修复 `apply_live_fill` 的 `allocation_id` 未定义（`engine.py:362`）：改为使用 `order.get("allocation_id")` 并传入 `trade_task_id`；现货口径保持不变（旧 Binance/OKX 现货路径不回归）。

### 5.5 `admission_api.py`
`evaluate_order(order_id) -> AdmissionVerdict{allowed, checks, snapshot}`：POST `{TRADEPULSE_RISK_API_BASE_URL}/internal/v1/execution/admission`，头 `X-Internal-Token`，超时 `TRADEPULSE_RISK_API_TIMEOUT_SEC`；传输失败、非 200、不可解析、`allowed` 缺失 → `allowed=False`，`checks=[{"code":"ADMISSION_UNAVAILABLE"}]`（fail-closed）。

### 5.6 假 Deepcoin 服务 `scripts/e2e/deepcoin_fake_server.py`（Python 实施者负责，可导入也可命令行启动）
- `http.server.ThreadingHTTPServer` 绑定 `127.0.0.1` 随机端口（或指定端口），线程启动；`base_url` 属性；`shutdown()`。
- 对 `/deepcoin/account/*`、`/deepcoin/trade/*` 私有路径**逐项校验**：方法、路径、四个头是否齐全、`DC-ACCESS-KEY` 是否等于测试 Key、时间戳格式、用测试 Secret 重算 HMAC（常量时间比较）、PASSPHRASE 是否等于测试值；任一不符按官方错误码返回（50103/50104/50105/50106/50107/50111/50113，HTTP 401，信封 `{"code":"50111","msg":"Invalid signature"}` 等）。`/deepcoin/market/instruments` 为公开接口，不校验签名（但校验方法与路径）。
- 状态：`balances`、`positions`、`leverage`、`instruments`（BTC-USDT-SWAP：ctVal 0.001、lotSz 1、minSz 1、tickSz 0.1、maxMktSz 200000；ETH-USDT-SWAP：ctVal 0.1、lotSz 1、minSz 1、tickSz 0.01、maxMktSz 100000）、`uid`。下单：校验 `clOrdId` 格式且未被使用（重复 → `sCode="52001"`, `sMsg="duplicate clOrdId"`），按脚本返回：`accept`（`live`，返回 `ordId`）、`reject`（`sCode="51008"`, `sMsg="Insufficient balance"`）、`timeout`（不响应，超时后断开）、`disconnect`（连接直接关闭）、`http500`（非 JSON 的 500）、`accept_then_partial`、`accept_then_fill` 等；维护内部订单簿（state/accFillSz/avgPx/fills 列表）。提供控制方法：`fill_order(cl_ord_id, contracts, px, fee)`（可多次，部分成交）、`cancel_order(ord_id)`、`set_positions(...)`、`set_leverage(...)`、`requests_seen`（仅记录方法+路径+去敏后的 body，不记录请求头）。
- 不访问任何外网；只绑定回环地址。

### 5.7 Python 测试清单（pytest；`integration` 标记 + 无 `PG_DSN` 时跳过）
单元（无数据库，`httpx.MockTransport` 或直接起假服务）：
- 签名向量三条、`canonicalQuery` 排序与非法值拒绝、时间戳格式。
- 适配器：四个开平组合的请求体逐字段断言（不带 reduceOnly/ccy/tgtCcy）；张数向下取整、`minSz`/最大张数、限价 tick 取整方向；`sz`/`px` 字符串无多余小数。
- 客户端分类：Accepted / Rejected（`code≠0`、`sCode≠0`）/ Unknown（超时、断连、500、非 JSON、缺字段）/ ReadFailed；信封 `code` 数字与字符串兼容；限频节流。
- 账务数值例子（开多→部分平→全平的现金、持仓、保证金、盈亏、手续费逐项等于 §5.4）；开空/平空；重复 `tradeId` 不重复入账；非 USDT 手续费 → `BOOKING_HELD`；超量成交 → `BOOKING_HELD`。
- 状态机（patch 掉 HTTP 与 DB 的纯逻辑测试）：PENDING→SENDING 的 CAS 失败时不发送；准入不允许 → REJECTED 零外写；Accepted/Rejected/Unknown 三种落库；`SENDING` 超 60 秒 → `UNKNOWN`；`UNKNOWN` 经三个接口恢复并绑定 `ordId`；未找到保持 `UNKNOWN`；`CANCEL_PENDING` 只发一次撤单，超时保持 `CANCEL_SENDING`；部分成交后撤单保留成交；未识别状态不改状态。
- 旧路径回归：`list_submitted_live_orders` 排除 DEEPCOIN；LIMIT+LIVE 对非 DEEPCOIN 仍拒绝；REAL 持仓不进入强平扫描；`apply_live_fill` 不再 `NameError`。
集成（真实 PostgreSQL + 假服务，从引擎正常入口 `claim_one → process_order` 驱动，而不是直接调适配器）：受理未成 → 查询 → 部分成交 → 最终成交；明确拒绝；超时/断连保持 UNKNOWN 且不重发；重启（新进程/新连接重新运行对账）恢复且不重复；重复成交推送不重复入账；挂单/部分成交撤单；D3 冲突零写请求；开关关闭零写请求；停用后不新发。

## 6. Web 侧设计（apps/web）

- 交易新建/编辑弹窗：新增「执行方式」单选——`SHADOW`（影子，默认选中，文案说明「只记录假设订单，不真实下单」）与 `REAL`（真实执行到 Deepcoin USDT 永续）。选 REAL 时出现：执行连接下拉（只列出该账户可用连接：`venue === 'DEEPCOIN'`、`network === 'MAINNET'`、`status === 'ACTIVE'`；不可用的连接不列出或置灰并显示原因）、资格面板（调用 `GET /api/v1/execution/eligibility`，逐条显示检查项通过/未通过与 `messageZh`）。创建/编辑请求体带 `executionChannel` 与 `executionConnectionPublicId`。
- 交易列表/详情：显示执行通道徽标——SHADOW（或字段为空）显示「影子」；REAL 显示「真实执行 · Deepcoin 永续」；当 `realSubmitArmed === false` 时在旁边显示「本轮未开启真实下单」。**任何地方都不得仅因账户是 LIVE 就显示「正在真实下单」「已实盘下单」之类文案**；审计现有 `EXEC_ENV_LABELS`、`TRADE_STATUS_LABELS`、交易卡片/弹窗文案，LIVE 账户 + 影子交易必须显示为影子。
- 开启弹窗：REAL 交易展示资格检查与失败项（原因码 → 中文标签映射 `REAL_ADMISSION_REASON_LABELS`，覆盖 §4.3 全部码，未知码回退显示原码）；失败项来自 enable 接口 422 的 `failures`。
- 交易详情新增「真实执行订单」区块：`GET /api/v1/trade-tasks/{publicId}/submit-intents`，展示客户单号、交易所单号、张数/已成交、均价、手续费、状态。状态标签必须诚实：`UNKNOWN`/`SENDING` →「待核对」、`BOOKING_HELD` →「入账暂停，待人工处理」、`CANCEL_PENDING`/`CANCEL_SENDING` →「撤单处理中」，不得把未知显示成成功或失败。
- API/类型：`src/features/trades/api.ts` 增加 `fetchRealExecutionEligibility`、`fetchSubmitIntents`；`types.ts` 增加 `executionChannel`、`executionConnection`、`RealExecutionEligibility`、`SubmitIntent`；创建/编辑 body 类型扩展。
- i18n：`DICT` 同时补 zh/en，`tests/i18n.test.ts` 必须通过。
- 测试（Node 内置测试运行器，纯函数）：连接过滤、准入原因码标签映射（全部码都有中文）、执行通道徽标文案判定（LIVE+SHADOW 不得出现「真实下单」字样）、意图状态标签。

## 7. 跨语言一致性（必须各有测试互证）
- Java 与 Python 的签名实现用 §4.1 同一组向量断言相同结果。
- 品种映射表与开平映射表在 Java（`RealExecutionAdmissionService`）与 Python（`deepcoin.build_order_payload` / `real_execution`）各有一份，测试断言两边的表内容一致（把表以相同字面量写进两边的测试里）。
- 准入失败场景矩阵（未授权/停用/错账户/错产品/开关关闭/跨交易冲突/杠杆不符/余额不足/来源不明持仓）在 Java 测试与 Python 测试中各覆盖一遍，断言零外写。
- 客户单号格式：`^TP[A-Z0-9]{18}$`（总长 20），Java 生成、Python 只读取并校验格式（不合法 → REJECTED `CLIENT_ORDER_ID_INVALID`，零外写）。

## 8. 文件归属
- Java 实施者：`tradepulse-bootstrap/**`（主源码、测试、迁移 V67/V68、`application.yml`）、`docs/superpowers/specs/**`、`docs/superpowers/api/**`。
- Python 实施者：`runtime/python/tradepulse_runtime/execution_engine/**`、`runtime/python/tests/**`、`scripts/e2e/deepcoin_fake_server.py`。
- Web 实施者：`apps/web/**`。

## 9. 派工后的设计修订（主会话，2026-12-21）

以下修订在三位并行实施者返回后追加，均为验收审阅或全链路脚本实施者发现的问题：

1. **V68 增列**：`order_submit_intents` 增加 `ref_price NUMERIC(36,18)`（建单准入时的参考价）与 `est_margin NUMERIC(36,18)`（估算初始保证金）；用于本地资金桶占用统计。`spec_json` 的键统一用官方字段名：`ctVal, ctValCcy, lotSz, minSz, tickSz, maxMktSz, maxLmtSz, lever, state, quoteCcy, ctType`。
2. **准入分两种口径**：(i) 订单口径——下单钩子与内部接口，用订单的真实方向/开平/类型/杠杆/数量/限价，全部检查生效；(ii) 资格/开启口径——`GET /api/v1/execution/eligibility` 与 `enable`，此时没有具体订单，用最小可下单量（`minSz × ctVal`、LONG/OPEN/MARKET）跑检查，不做 `LEVERAGE_OUT_OF_RANGE/LEVERAGE_MISMATCH` 的数值比较，只校验 `leverage-info(cross, merge)` 可读且回显 `cross`/`merge`。
3. **交易状态推导**：`TradeTaskStatusResolver` 对「实盘账户且非 REAL」才返回 SHADOW；REAL 交易开启且无暂停时为 RUNNING（否则真实下单中的交易会被显示成影子，是反方向的误导）。
4. **执行引擎数据库角色**：`tradepulse-bootstrap/scripts/create_runtime_executor_role.sql` 追加 `trade_tasks` 读、`order_submit_intents` 读写（含序列）、`risk_states` 读的授权（可重复执行）；部署本轮版本需重跑该脚本。
5. **Java 只读客户端补充**：`DeepcoinClient.listPendingOrders(creds, instId)`（`GET /deepcoin/trade/v2/orders-pending?instId=…&index=1&limit=100`），供准入检查「来源不明的挂单」。
6. **平仓成交的账务守卫**：平仓成交到达时本地无对应持仓（`POSITION_MISSING`）、成交数量超过本地持仓（`OVERCLOSE`）、方向不符 → 回滚该笔并置 `BOOKING_HELD`，不得静默只记手续费或只平本地那部分。
7. **Python 本地守卫补路由一致性**：REAL 订单必须属于某个 `execution_channel='REAL'` 的交易，且交易的 `execution_connection_id` 与意图一致，否则 `ROUTE_MISMATCH` 零外写（开仓与平仓都校验）。
8. **REAL 限价单没有正式入口**：计划执行只建市价单、直接下单接口不带交易归属、平仓写死市价。限价映射与 tick 取整在 Python 适配器层实现并由引擎集成测试覆盖；全链路取证里的「挂单态」由假服务保持订单未成交来模拟。
9. **带归属平仓都会生成 REAL 平仓单与意图**（市价）：手工平仓份额行、停用并平仓、反向信号只平仓三条路径都经过 `PaperService` 的订单落库钩子。
