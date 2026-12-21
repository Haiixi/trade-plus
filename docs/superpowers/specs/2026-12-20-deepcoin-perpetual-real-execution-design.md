# Deepcoin USDT 永续真实执行准入与离线协议执行设计

> 日期：2026-12-20（第 20 轮，PIR `2026-12-13-001-crypto-trade-lifecycle`）
> 状态：契约与设计稿；本批目标为 AC-5（真实执行意图与 Deepcoin 永续准入）与 AC-6（离线协议路径订单生命周期）。真实下单尚未开启，AC-7（真实网络验证）仍为未验证。
> 范围：`tradepulse-bootstrap`（Java）、`runtime/python/tradepulse_runtime/execution_engine`、`scripts/e2e/deepcoin_fake_server.py`、`apps/web`。
> 关联文档：[API](./2026-12-20-deepcoin-perpetual-real-execution-api.md) · [持仓按交易归属设计](./2026-12-19-trade-position-ownership-design.md)
> 实现状态：J-A（基础）已落地迁移 V67/V68、实体与仓储、`DeepcoinSigner`/`DeepcoinClient`、Deepcoin 连接校验、交易保存时的 REAL 路由结构校验与视图字段；J-B 已落地统一准入服务 `RealExecutionAdmissionService`、路由服务 `RealExecutionRouteService`、enable 的 REAL 分支、订单落库钩子、信号计划轮询器、停用 REAL 语义与新增 REST 接口；Python 执行器/假服务与 Web 真实执行界面由各自实施者同步落地。

## 1. 背景与决策

第 19 轮结束时，LIVE 账户仍然是“影子”：`SignalPlanPoller` 对 LIVE 写 `LIVE_NOT_SUPPORTED` 影子单，`PaperService` 的 LIVE 分支只支持 BINANCE/OKX 现货且拒绝限价/做空/杠杆。2026-12-20 用户确定首个真实执行场所为 **Deepcoin（深币）USDT 永续**，但明确选择“暂不做真实下单”，因此本轮只交付准入资格与离线协议执行，不开启真实提交。

本轮的核心是把原本混在一起的概念拆成三个独立维度，任何一层不满足都不产生交易所写请求：

| 维度 | 字段 | 取值 | 含义 |
| --- | --- | --- | --- |
| 账户模式 | `accounts.mode` | `PAPER` / `LIVE` | 账本与账户类型；`LIVE` **不等于**真实下单 |
| 执行方式 | `trade_tasks.execution_mode` | `AUTO` / `MANUAL` | 自动执行还是人工确认 |
| 真实执行意图 | `trade_tasks.execution_channel` | `NULL`（存量，一律影子）/ `SHADOW` / `REAL` | 是否显式声明向交易所发送真实订单 |
| 执行路由 | `trade_tasks.execution_connection_id` | 连接 id（仅 REAL） | 真实执行使用的 Deepcoin 连接；须属主、同账户、DEEPCOIN、MAINNET、ACTIVE |
| 部署开关 | `tradepulse.deepcoin.real-submit-armed` | 默认 `false` | 总闸门；只由部署环境变量打开，任何请求体/用户输入不能改变 |

重要口径：

- 旧任务（V67 之前）`execution_channel` 为 `NULL`，视图归一返回 `SHADOW`，升级不改变任何已有任务的运行方式。
- 只选 `LIVE` 账户但没有显式 `REAL` 意图/连接，一律影子；不得由客户端单方面声称 `mode=REAL` 绕过服务端校验。
- 轮询、重试和进程重启沿用已持久化路由，不退回影子也不误选其他账户的连接。
- 真实提交总开关默认关闭；通过 AC-5/AC-6 只是允许进入后续真实授权前的补缺。

### 1.1 目标

1. 显式真实意图与 Deepcoin 连接路由持久化；保存时做结构校验并返回稳定原因码。
2. Deepcoin 连接校验使用签名只读私有请求确认身份与永续账户可读；错误分类写 `status_reason`，网络不可达不改状态。
3. 统一准入判定（资格展示、enable、计划生成/派单、建单、Python 提交前一致），覆盖连接、账户、风控、策略/订阅、品种映射、合约规格、杠杆、价格、保证金与 D3 占用。
4. 耐久提交意图 `order_submit_intents` 与交易所成交去重；Python 仅一次外部下单/撤单，未知状态只读恢复、不重发。
5. 永续账务口径（保证金、已实现盈亏、手续费、成交去重）与独立数值例子。
6. 停用/在途单/D3 语义明确，不撤其他交易或来源不明订单，不自动全平。

### 1.2 非目标

- 保护性止损、条件单两腿互斥、裸仓兜底；
- 非 USDT 手续费币种的自动换算；
- 真实 Deepcoin 测试网或主网写请求、真实资金结果、AC-7 验证；
- OKX/BINANCE 现有连接校验与订单路径行为改动；
- 全仓之外的保证金模式（首发固定 `cross` + `mrgPosition=merge`）；
- Deepcoin 私有 WebSocket 频道（全部走 REST 只读轮询对账）。

## 2. 配置开关

Java `application.yml`：

```yaml
tradepulse:
  deepcoin:
    base-url: ${TRADEPULSE_DEEPCOIN_BASE_URL:https://api.deepcoin.com}
    real-submit-armed: ${TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED:false}
    read-timeout-ms: 5000
```

- `base-url`：只读客户端基址，默认生产基址 `https://api.deepcoin.com`。
- `real-submit-armed`：部署级真实提交武装开关，默认 `false`。只有部署环境变量能打开；任何请求体/用户输入都不能改变。测试中只有显式设为 `true` 且 `base-url` 指向回环假服务的测试类才能让 REAL 准入通过。
- `read-timeout-ms`：连接/读取超时（毫秒），默认 5000。

Python 执行引擎环境变量：

- `TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED`：空/`false`=关。
- `TRADEPULSE_DEEPCOIN_BASE_URL`：默认 `https://api.deepcoin.com`。
- 真实下单/撤单发送条件 = 武装开关开 **且**（基址主机是回环地址 `127.0.0.1`/`localhost`/`::1` **或** 同时显式设置 `TRADEPULSE_ALLOW_MAINNET`），否则一律 `DEEPCOIN_SUBMIT_DISABLED` 拒绝且零外写。只读查询/对账不受开关影响。

Python 调 Java 准入复用 `TRADEPULSE_RISK_API_BASE_URL`、`TRADEPULSE_INTERNAL_TOKEN`、`TRADEPULSE_RISK_API_TIMEOUT_SEC`。

## 3. Deepcoin 官方事实（核对日期 2026-12-20）

来源：官方文档 `https://www.deepcoin.com/docs/<slug>`（英文当前版）与 `https://www.deepcoin.com/docs/zh/<slug>`（中文版）；官方 SDK `https://github.com/deepcoinapi/openapi_python_example`、`https://github.com/deepcoinapi/openapi_java_example`、`https://github.com/deepcoinapi/openapi_golang_example`；官方 CLI `https://github.com/deepcoinapi/agent-cli`。

### 3.1 签名与请求头

- 生产基址 `https://api.deepcoin.com`；**没有已核实的测试网**。
- 请求头：`DC-ACCESS-KEY`、`DC-ACCESS-SIGN`、`DC-ACCESS-TIMESTAMP`、`DC-ACCESS-PASSPHRASE`；POST 另加 `Content-Type: application/json`。
- `DC-ACCESS-SIGN = Base64(HMAC-SHA256(secret, timestamp + METHOD + requestPath + rawBody))`；METHOD 大写；GET 的 `rawBody` 为空串；POST 的 `rawBody` 是**实际发送的同一字节串**。
- `DC-ACCESS-TIMESTAMP`：ISO8601 毫秒 UTC，形如 `2026-12-20T12:00:00.123Z`。
- `requestPath` = 路径 +（有参数时）`?` + 查询串。查询串口径（本项目固定）：参数名按字节序升序、`k=v` 用 `&` 连接、值不转义；**值只允许 `^[A-Za-z0-9._~-]*$`**，否则拒绝（`UNSUPPORTED_QUERY_VALUE`），不做转义猜测。
- 响应信封：`{"code":"0","msg":"","data":...}`；`code`（字符串或数字）≠ `"0"` 即失败。官方错误码：50100 API 被冻结(400)、50101 APIKey 与当前环境不匹配(401)、50102 时间戳过期(401)、50103 KEY 头为空(401)、50104 PASSPHRASE 头为空(401)、50105 PASSPHRASE 错误(401)、50106 SIGN 头为空(401)、50107 TIMESTAMP 头为空(401)、50108 券商 ID 不存在(401)、50109 券商域名不存在(401)、50110 无效 IP(401)、50111 无效签名(401)、50112 无效时间戳(401)、50113 无效 KEY(401)、50114 无效授权(401)、50115 无效请求类型(405)。
- 限频：下单/撤单/成交明细/未成交列表/查单/持仓/余额等多数接口 1 次/秒。

### 3.2 接口与字段

| 用途 | 方法与路径 | 请求参数 | 响应 `data` |
| --- | --- | --- | --- |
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

### 3.3 未核实项（一律 fail-closed，不猜）

1. 英文当前版文档另写「查单」为 `GET /deepcoin/trade/order?instId&ordId|clOrdId`（支持客户单号），但中文文档与四种语言官方 SDK 都是 `orderByID` 且只收 `ordId`。**本项目只实现 SDK 口径的 `orderByID`**；未知单恢复不依赖 `GET /deepcoin/trade/order`，改用行内带 `clOrdId` 的三个已核实接口（未成交列表 / 成交明细 / 历史订单）。
2. 平仓是否应带 `reduceOnly` 在 merge 模式下的行为未核实 → **平仓请求不带 `reduceOnly`**，与官方示例逐字段一致；平仓安全靠「本地归属 + 交易所持仓数量证明」，不做任何未核实组合。
3. 合约 `sz` 单位：持仓 `pos`/成交 `fillSz` 文档写明「张」，下单 `sz` 文档未明写但示例与之一致 → 本项目 `sz` 一律按张数（整数）发送，并在测试里固定该口径；遇到交易所回执 `sz`/`fillSz` 与本地张数不一致时进入 `BOOKING_HELD`。
4. 手续费币种：成交明细带 `feeCcy`；只支持 `feeCcy == "USDT"`，其它币种进入 `BOOKING_HELD`（保留原始回执，不静默换算）。
5. 订单状态只认上列四个；其它状态值按未终态处理且不记账，标记 `last_reason=UNRECOGNIZED_STATE`，禁止新开仓。
6. 不调用 WebSocket 私有频道；状态与成交全部走 REST 轮询对账。

### 3.4 Java 侧签名实现与测试向量

`com.tradepulse.exchange.deepcoin.DeepcoinSigner`（J-A 已落地）：

- `timestamp(Instant)` → `yyyy-MM-dd'T'HH:mm:ss.SSS'Z'`（UTC，截断到毫秒）。
- `sign(secret, timestamp, method, requestPathWithQuery, rawBody)` → Base64(HMAC-SHA256)。
- `canonicalQuery(Map<String,String>)` → 键按 UTF-8 字节序升序，值校验 `^[A-Za-z0-9._~-]*$`，不合法抛 `IllegalArgumentException`（`UNSUPPORTED_QUERY_VALUE`）。

固定测试向量（secret=`r20-test-secret-key`，ts=`2026-12-20T12:00:00.123Z`）：

| 请求 | 待签名字符串（rawBody） | 期望签名 |
| --- | --- | --- |
| `GET /deepcoin/account/uid` | 空 | `gfewUSG3mMPAJxb7pGAuKAfh27E7ESPRCN70w+DlpC4=` |
| `GET /deepcoin/account/positions?instId=BTC-USDT-SWAP&instType=SWAP` | 空 | `opoj3qtfqvd8q3wGxOJAH+6OubaPSoip6N9k9m6ZhxU=` |
| `POST /deepcoin/trade/order` | `{"clOrdId":"TP000000123ABC000000456","instId":"BTC-USDT-SWAP","mrgPosition":"merge","ordType":"market","posSide":"long","side":"buy","sz":"3","tdMode":"cross"}` | `QaKyJThLECTdvHYevV52hR2qP7F7IoxK4gMoFqnVxMo=` |

`DeepcoinClient`（J-A/J-B）只实现只读方法 `getUid`、`getBalances`、`getPositions`、`getLeverageInfo`、`getInstruments`（公开、不签名）与 `listPendingOrders(creds, instId)`（签名 GET `/deepcoin/trade/v2/orders-pending?index=1&instId=…&limit=100`，用于交易所未成交单归属校验），不实现任何下单/撤单/改设置/划转方法。凭据用一次性 record `DeepcoinCredentials(apiKey, apiSecret, passphrase)` 传递，`toString()` 输出 `DeepcoinCredentials[REDACTED]`，不得进入日志/异常消息/证据。信封 `code` 归一为字符串，≠`"0"` 抛 `DeepcoinException(code,msg,httpStatus)`；超时/连接失败/5xx/非 JSON 抛 `DeepcoinUnavailableException`。

## 4. 数据模型与状态机

### 4.1 迁移 V67__real_execution_route.sql

```sql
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

ALTER TABLE exchange_connections ADD COLUMN status_reason VARCHAR(64);
```

- `execution_channel`：`NULL` = 升级前存量交易，一律影子；只有显式选择 REAL 且服务端校验通过才写 `'REAL'`。
- `execution_connection_id`：REAL 交易的执行连接；约束保证 REAL 必须有连接、连接只允许出现在 REAL 交易。
- `exchange_connections.status_reason`：最近一次校验结果码（`INVALID_API_KEY`/`INVALID_SECRET`/`INVALID_PASSPHRASE`/`KEY_ENV_MISMATCH`/`PERMISSION_DENIED`/`API_FROZEN`/`TIMESTAMP_REJECTED`/`IP_NOT_ALLOWED`/`VENUE_NETWORK_UNSUPPORTED`/`CREDENTIALS_INCOMPLETE`/`NETWORK_UNREACHABLE`/`VENUE_REJECTED` 等）；ACTIVE 时清空。

### 4.2 迁移 V68__order_submit_intents.sql

`order_submit_intents`（一个 `orders` 行至多一条）主要列：

- 关联：`order_id UNIQUE REFERENCES orders(id)`、`client_order_id VARCHAR(20) UNIQUE`、`account_id`、`trade_task_id`（ON DELETE SET NULL）、`allocation_id`、`connection_id`；
- 意图与规格：`venue`、`inst_id`、`market_instrument_id`、`direction`、`position_effect`、`order_type`、`leverage`、`contracts`、`contract_value`、`planned_base_qty`、`limit_price`、`ref_price NUMERIC(36,18)`、`est_margin NUMERIC(36,18)`、`spec_json JSONB`；
  - `ref_price` COMMENT：建单准入时使用的参考价（行情标的最新收盘价，不用计划入场价）；
  - `est_margin` COMMENT：建单时估算的初始保证金（`contracts×ctVal×ref_price/leverage`）；
- 状态与回执：`state`、`venue_order_id`、`filled_contracts`、`avg_fill_px`、`fee_total`、`fee_ccy`、`realized_pnl`、`send_attempts`、`last_submitted_at`、`cancel_requested_at`、`cancel_sent_at`、`last_reason`、`last_detail`、`raw_last_response JSONB`、`created_at`、`updated_at`；
- 约束：`client_order_id ~ '^[A-Z0-9]{1,20}$'`、`state IN (PENDING, SENDING, UNKNOWN, OPEN, PARTIAL, FILLED, CANCELED, REJECTED, CANCEL_PENDING, CANCEL_SENDING, BOOKING_HELD)`、`contracts > 0 AND contracts = trunc(contracts)`、`leverage BETWEEN 1 AND 10`；
- 索引：`(venue, venue_order_id) WHERE venue_order_id IS NOT NULL` 唯一；`(account_id, inst_id, state)`、`(connection_id, state)`、`(trade_task_id) WHERE NOT NULL`。

`fills` 新增 `venue`、`venue_trade_id`、`fee_ccy`、`contracts`、`realized_pnl`；唯一索引 `uq_fills_venue_trade_id (venue, venue_trade_id) WHERE venue_trade_id IS NOT NULL`，保证重复轮询/推送不重复入账。

`spec_json` 为建单时的合约规格快照（JSONB），键为 `ctVal,ctValCcy,lotSz,minSz,tickSz,maxMktSz,maxLmtSz,lever,state,quoteCcy,ctType`，值取自 `GET /deepcoin/market/instruments` 对应行原始字符串。

客户单号格式：`TP` + base36(毫秒时间戳,补零 9 位) + base36(orders.id,补零 9 位)，共 20 位大写字母数字，匹配 `^TP[A-Z0-9]{18}$`；在发外部请求之前落库。

### 4.3 意图状态机

```
PENDING ──(发送前 CAS SENDING)──> SENDING ──Accepted──> OPEN ──部分──> PARTIAL ──全部──> FILLED
                                     │                    │                 │
                                     ├──Rejected──> REJECTED                 ├──canceled──> CANCELED
                                     └──Unknown──> UNKNOWN（永不自动重发，只读恢复）
OPEN/PARTIAL ──停用申请撤单──> CANCEL_PENDING ──CAS──> CANCEL_SENDING ──确认──> CANCELED
任意成交无法正确入账（费用币种不支持/数量不一致等）──> BOOKING_HELD（保留原始回执，阻止新开仓）
```

- `PENDING` 已落库未发送（可安全发送）；`SENDING` 已提交“即将发送”标记（崩溃窗口，**永不重发**）；`UNKNOWN` 已发但结果不明（**永不重发**，只读恢复）；`OPEN` 交易所已受理未成交；`PARTIAL` 部分成交；`FILLED` 全部成交；`CANCELED` 已撤（可含部分成交）；`REJECTED` 明确被拒（交易所或本地准入，均未成交）；`CANCEL_PENDING` 已请求撤单未发送；`CANCEL_SENDING` 撤单请求已发未确认（**不重发撤单**，只读查询确认）；`BOOKING_HELD` 收到无法正确入账的成交，保留原始回执，等待人工处理，并阻止新开仓。
- `orders.status` 保持既有五值：`NEW`(PENDING) / `SUBMITTED`(SENDING、UNKNOWN、OPEN、PARTIAL、CANCEL_PENDING、CANCEL_SENDING、BOOKING_HELD) / `FILLED` / `CANCELED` / `REJECTED`。细粒度状态只在意图表。

## 5. 品种映射、订单组合与张数换算

品种映射（首发仅两条，其它一律 `INSTRUMENT_NOT_MAPPED`；Java 准入服务与 Python 适配器各有一份同表副本，测试互证）：

- `BINANCE:SWAP:BTC-USDT` → `BTC-USDT-SWAP`
- `BINANCE:SWAP:ETH-USDT` → `ETH-USDT-SWAP`

行情标的仍是 Binance 永续 K 线；不伪造 Deepcoin K 线。

开平映射：`(LONG,OPEN)→(buy,long)`、`(LONG,CLOSE)→(sell,long)`、`(SHORT,OPEN)→(sell,short)`、`(SHORT,CLOSE)→(buy,short)`；其它组合、`posSide`/`tdMode`/`mrgPosition` 的任何其它取值一律 `ORDER_COMBO_UNSUPPORTED`。请求体固定字段：`instId, tdMode="cross", side, posSide, mrgPosition="merge", ordType, sz, clOrdId`（限价加 `px`）。不带 `reduceOnly`、`ccy`、`tgtCcy`、`tag`、止盈止损字段。

张数换算：`contracts = floor(baseQty / ctVal / lotSz) * lotSz`（Decimal，禁止四舍五入；`contracts < minSz` → `SIZE_BELOW_MIN`；`> maxMktSz`(市价) 或 `> maxLmtSz`(限价) → `SIZE_ABOVE_MAX`；规格缺失/非正数/`state != live`/`quoteCcy != USDT`/`ctType` 非空且非 `linear` → `INSTRUMENT_SPEC_INVALID`）。

限价：`px` 按 `tickSz` 取整，买入向下、卖出向上（不改善价格），`px <= 0` 拒绝。REAL 路径限价单必须带 `limit_price`。

## 6. Deepcoin 连接校验

`ExchangeConnectionService.verifyConnection` 的 DEEPCOIN 分支（J-A 已落地）：

1. `network != MAINNET` → `INVALID`，`status_reason=VENUE_NETWORK_UNSUPPORTED`（没有已核实测试网，不拿生产基址去校验 TESTNET 连接，零网络请求）。
2. 缺 Key/Secret/Passphrase 任一（含密文缺失/解密失败）→ `INVALID`，`status_reason=CREDENTIALS_INCOMPLETE`（零网络请求）。
3. 解密后调 `getUid`（签名私有只读）→ 成功再调 `getBalances(SWAP, USDT)` 确认合约账户可读 → `status=ACTIVE`、`status_reason=NULL`、`last_verified_at=now`、`last_error=NULL`。
4. 失败分类（`INVALID` + `status_reason`）：50113→`INVALID_API_KEY`；50111→`INVALID_SECRET`；50105→`INVALID_PASSPHRASE`；50101→`KEY_ENV_MISMATCH`；50114→`PERMISSION_DENIED`；50100→`API_FROZEN`；50102/50112→`TIMESTAMP_REJECTED`；50110→`IP_NOT_ALLOWED`；其它业务码→`VENUE_REJECTED`；`DeepcoinUnavailableException`（超时/连接失败/5xx/非 JSON）→ **状态不变**（PENDING 仍是 PENDING，ACTIVE 仍是 ACTIVE），`status_reason=NETWORK_UNREACHABLE`，只写 `last_error`。
5. 校验接口响应带 `status`、`statusReason`、`verified: boolean`（仅本次校验成功为 true；网络不可达或凭据错误不得表示成成功）；列表/详情响应同样返回 `statusReason` 与 `verified`。账户授权校验与账户详情返回的 `AccountView` 同步增加 `statusReason` 与 `verified`（`authStatus`/`authError` 保持既有语义）。
6. 重新录入授权时清空 `status_reason`/`last_error`/`last_verified_at`，状态回 `PENDING`。

OKX/BINANCE 分支与现有行为保持不变。

## 7. 交易保存时的 REAL 路由结构校验

`TradeTaskService.create/patch` 接受 `executionChannel`（`SHADOW`|`REAL`，缺省 `SHADOW`）与 `executionConnectionPublicId`：

- REAL 时保存即做结构校验：连接存在、`user_id` = 交易属主、连接绑定的 `account_id` = 交易账户、`venue=DEEPCOIN`、`network=MAINNET`、`status=ACTIVE`；任一不满足返回 **422**（`code=VALIDATION_ERROR`，`message` 为以下稳定原因码之一）：

| 原因码 | 含义 |
| --- | --- |
| `ROUTE_CONNECTION_MISSING` | 未提供连接 publicId、非法 UUID 或连接不存在 |
| `ROUTE_CONNECTION_NOT_OWNED` | 连接不属于当前交易属主 |
| `ROUTE_CONNECTION_ACCOUNT_MISMATCH` | 连接绑定的账户与交易账户不一致（含连接未绑定账户） |
| `ROUTE_CONNECTION_VENUE` | 连接交易所不是 DEEPCOIN |
| `ROUTE_CONNECTION_NETWORK` | 连接网络不是 MAINNET |
| `ROUTE_CONNECTION_NOT_ACTIVE` | 连接状态不是 ACTIVE |

- SHADOW 或 NULL 意图时清空 `execution_connection_id`。
- 开启中修改执行方式（REAL↔SHADOW）或更换/清空执行连接要求交易未开启（400，与账户/策略变更同样的“先关闭”规则）；同值提交不算变更。开启中的 REAL 交易对账户/策略/标的/周期变更同样受既有“先关闭”规则约束；开启后若连接失效导致保存校验失败，返回 422。
- `TradeTaskView` 增加 `executionChannel`（存量 NULL 归一返回 `SHADOW`）、`executionConnection{publicId,venue,network,label,status,statusReason}|null` 与 `realSubmitArmed`（部署级真实提交开关，来自 `tradepulse.deepcoin.real-submit-armed`，默认 `false`）。不返回任何密钥/密文。

## 8. 统一准入检查表与原因码

`com.tradepulse.execution.RealExecutionAdmissionService`（配合 `RealExecutionRouteService`、`AdmissionRequest`/`AdmissionResult`/`AdmissionCheck`/`AdmissionSnapshot`）输入 `AdmissionRequest{taskId, accountId, strategyId, ownerUserId, connectionId, instrumentId(行情标的), allocationId, direction, positionEffect, orderType, leverage, baseQty, limitPrice, orderId, eligibilityMode, skipTaskChecks, skipTaskDisabled, skipStrategyAndSubscription}`；输出 `AdmissionResult{allowed, checks: [{code, passed, messageZh}], snapshot, specJson}`。**固定顺序、稳定原因码**，任一失败即 `allowed=false` 且短路（未执行的检查不列出）。

两种口径共用同一实现：

- **订单口径**（订单落库钩子、内部准入接口）：使用订单真实方向/开平/类型/杠杆/数量/限价；杠杆必须 1–10 且与交易所 `leverage-info(cross, merge)` 数值一致。
- **资格/开启/计划口径**（`GET eligibility`、enable、`SignalPlanPoller` 计划生成前检查）：没有具体订单，方向按调用方（任务/账户资格默认 `LONG`，计划用信号方向）、开平固定 `OPEN`、类型固定 `MARKET`、`baseQty=minSz×ctVal` 最小量；不报 `LEVERAGE_OUT_OF_RANGE`、不比较数值 `LEVERAGE_MISMATCH`，只要求杠杆信息可读且回显 `mgnMode=cross`、`mrgPosition=merge`；保证金/资金桶按最小量与 1 倍杠杆估算（因此不会因订单杠杆不同误拦）。
- 账户级资格（`accountPublicId + instrumentId`）跳过 `TASK_*` 与策略/订阅检查；enable 口径跳过 `TASK_DISABLED` 与订阅一致性（订阅此时尚未启用），仍检查归档、策略、路由、账户、风控、映射、规格、杠杆回显、数量、价格、保证金、桶预算与 D3。
- 平仓（`position_effect=CLOSE`）除豁免 `TASK_DISABLED`、`RISK_KILL_SWITCH`、`RISK_COOLDOWN`、D3 四项外，实现上还跳过订阅一致性、保证金预检与桶预算（只减仓不应被保证金/桶额度拦住），仍执行路由/账户/策略/映射/规格/杠杆/组合/数量/价格/`POSITION_NOT_OWNED`/`VENUE_POSITION_INSUFFICIENT` 检查。

| # | 原因码 | 触发条件 / 口径 |
| --- | --- | --- |
| 1 | `REAL_SUBMIT_DISARMED` | 部署级真实提交开关关闭（UI 用它展示「本轮未开启真实下单」） |
| 2 | `TASK_NOT_REAL` | 交易无显式 REAL 意图 → 影子（仅用于资格展示，不算失败拒绝） |
| 2 | `TASK_DISABLED` | 仅开仓：交易未开启或被暂停 |
| 2 | `TASK_ARCHIVED` | 交易已归档 |
| 3 | `ROUTE_CONNECTION_MISSING` | REAL 交易缺少执行连接或连接不存在 |
| 3 | `ROUTE_CONNECTION_NOT_OWNED` | 连接 `user_id` ≠ 交易属主 |
| 3 | `ROUTE_CONNECTION_ACCOUNT_MISMATCH` | 连接绑定的 `account_id` ≠ 交易账户 |
| 3 | `ROUTE_CONNECTION_VENUE` | 非 DEEPCOIN |
| 3 | `ROUTE_CONNECTION_NETWORK` | 非 MAINNET |
| 3 | `ROUTE_CONNECTION_NOT_ACTIVE` | 连接状态不是 ACTIVE |
| 4 | `ACCOUNT_FROZEN` | 账户冻结 |
| 4 | `ACCOUNT_NOT_LIVE` | 账户 mode ≠ LIVE 或 asset_class ≠ CRYPTO |
| 5 | `RISK_KILL_SWITCH` | 既有风控熔断 |
| 5 | `RISK_COOLDOWN` | 既有风控冷静期（仅开仓） |
| 5 | `RISK_LIMIT_BREACH` | 现有 `OrderRiskEvaluator.evaluateCore(mode=LIVE)` 被拦；`messageZh` 用现有 `blockedMessage()` |
| 6 | `STRATEGY_MISMATCH` | 策略非 ACTIVE、非属主或 asset_class 不一致 |
| 6 | `SUBSCRIPTION_MISMATCH` | 订阅非 ACTIVE，或 `execution_json` 的账户/资金桶与交易不一致 |
| 7 | `INSTRUMENT_NOT_MAPPED` | 行情标的不在映射表（仅 `BINANCE:SWAP:BTC-USDT`、`ETH-USDT`） |
| 8 | `VENUE_READ_FAILED` | 交易所只读预检任一读失败（fail-closed） |
| 8 | `INSTRUMENT_SPEC_INVALID` | 规格缺失/非正数/`state != live`/`quoteCcy != USDT`/`ctType` 非空且非 `linear` |
| 8 | `LEVERAGE_OUT_OF_RANGE` | 杠杆不在 1–10 |
| 8 | `LEVERAGE_MISMATCH` | `leverage-info(cross, merge)` 返回的 `lever` ≠ 订单杠杆，或回显 `mgnMode/mrgPosition` ≠ cross/merge；**绝不调设杠杆** |
| 8 | `ORDER_COMBO_UNSUPPORTED` | 方向/开平/posSide/tdMode/mrgPosition 组合不在固定表 |
| 8 | `SIZE_BELOW_MIN` / `SIZE_ABOVE_MAX` | 换算张数低于 `minSz` / 高于市价或限价最大张数 |
| 8 | `PRICE_MISSING` / `PRICE_STALE` | 最新收盘价缺失或超过 max(3×周期, 5 分钟) |
| 8 | `MARGIN_INSUFFICIENT` | 估算初始保证金 + 手续费缓冲 + 安全余量 > 交易所 `availBal(USDT)` |
| 8 | `BUCKET_BUDGET_EXCEEDED` | 本地资金桶预算不足（按桶口径） |
| 9 | `D3_TRADE_OCCUPIED` | 仅开仓：同账户同合约上存在其它交易的非终态意图或 REAL 持仓 |
| 9 | `UNKNOWN_ORDER_PENDING` | 仅开仓：本交易存在 SENDING/UNKNOWN/BOOKING_HELD 意图 |
| 9 | `VENUE_POSITION_UNATTRIBUTED` | 交易所该合约有持仓，且不能逐笔证明等于本交易本地归属持仓（方向、张数完全一致） |
| 9 | `VENUE_ORDER_UNATTRIBUTED` | 交易所未成交单中存在 `clOrdId` 不属于本账户连接下本地意图的订单 |
| 10 | `POSITION_NOT_OWNED` | 平仓：本地无 `trade_task_id == taskId` 且数量 > 0 的持仓行 |
| 10 | `VENUE_POSITION_INSUFFICIENT` | 平仓：交易所对应 `instId/posSide` 持仓张数 < 平仓张数 |

- 平仓不受 `TASK_DISABLED`、`RISK_KILL_SWITCH`、`RISK_COOLDOWN`、D3 限制（只减仓）；同时按上一节口径跳过订阅一致性、保证金与桶预算检查（停用并平仓/手动平仓不会因订阅已停用或额度不足无法减仓）。
- 保证金估算：`notional = contracts × ctVal × refPrice`；`initialMargin = notional / leverage`；`feeBuffer = notional × 0.001`；`safety = initialMargin × 0.05`；`required = initialMargin + feeBuffer + safety`。`refPrice` 取行情标的最新收盘价（不用计划入场价）。本地资金桶口径：本应用在该桶上的 REAL 持仓保证金占用 + 非终态开仓意图的估算保证金 + 本次 `initialMargin` ≤ 桶金额。
- `snapshot`（通过内部接口给 Python）：`{instId, ctVal, ctValCcy, lotSz, minSz, tickSz, maxMktSz, maxLmtSz, contracts, leverage, refPrice, initialMargin, feeBuffer, safety, required}`。

### 8.1 enable 的 REAL 分支

实现位置：`com.tradepulse.trade.service.TradeTaskService#doEnable`（准入调用 `RealExecutionAdmissionService#evaluateTaskEligibility(task, "LONG", true)`），响应 `EnableTradeTaskResponse#realSuccess`。

- REAL 交易在既有开启校验之后追加资格/开启口径准入（最小量 `minSz×ctVal`，按 1 倍杠杆估算保证金，不比较数值杠杆；跳过尚未满足的订阅一致性）；失败项以既有 `Failure(code,messageZh,hintZh)` 结构并入同一列表返回 422（`TradeTaskService#admissionHint` 提供中文 hint）。
- 影子交易行为不变（继续返回 `LIVE_SHADOW_NOTICE_ZH`）。
- REAL 交易开启成功时 `noticeZh=null`，返回 `realNoticeZh`：「真实执行已开启：订单将发送到 Deepcoin USDT 永续（全仓/合并仓位）」，`task.realSubmitArmed` 来自部署配置。
- REAL 交易开启后状态为 `RUNNING`（`pauseReason=null`），仍受前 7 条暂停规则约束（账户冻结、策略/授权/订阅/执行模式等异常会先呈现 `PAUSED`）；只有影子交易在实盘账户上显示 `SHADOW`。
- 部署开关关闭时 enable 必然失败于 `REAL_SUBMIT_DISARMED`。

### 8.2 订单落库钩子与信号轮询

实现位置：订单钩子 `com.tradepulse.paper.service.PaperService#doCreateOrder` / `createRealSubmitIntent` / `resolveHintedTask`；轮询器 `com.tradepulse.position.service.SignalPlanPoller#handleSignal` / `isRealExecution`。

- 订单落库钩子（**唯一 REAL 下单入口**）：`PaperService` 在订单实体首次落库前按 `tradeTaskId`（或平仓目标份额行 `targetPositionId`）解析交易；交易为 REAL 时强制 `order.mode=LIVE`、`order.connection_id=task.execution_connection_id`、`order.venue="DEEPCOIN"`，绕过旧版 LIVE 现货限制（`requireLiveSpotInstrument`、`requireLiveConnection`、legacy `enforceRiskLimits`、LIVE 限价/做空/杠杆拒绝、LIVE 地址/订单现货语义）以及旧公共闸门（`orderOpeningGate`、保证金预检、`orderRiskGate.evaluate`），统一改由订单口径准入（方向/开平/类型/杠杆/数量/限价）裁决。
- 准入通过后在同一事务落库订单并创建 `OrderSubmitIntent`（状态 `PENDING`，`client_order_id = "TP" + pad9(base36(nowMs)) + pad9(base36(order.id))`，`contracts` 按 §5 计算，`spec_json` 为规格快照，`ref_price` 为最新收盘价，`est_margin` 为估算初始保证金，`limit_price` 仅限价单有值）；重复调用按 `orders.client_order_id` 幂等返回既有订单，创建意图前另按 `order_id` 防重复。
- 准入失败抛 422：`ErrorCode.VALIDATION_ERROR`，`message="REAL_ADMISSION_FAILED: <code>"`，`messageZh` 用该检查的 `messageZh`；订单与意图均不落库、零交易所写请求。非 REAL 交易订单路径逐字节不变（含 LIVE 账户直接下单与旧影子行为）。
- `SignalPlanPoller.handleSignal`：LIVE 上下文且交易为 REAL 时不再写 `LIVE_NOT_SUPPORTED` 影子；计划生成前先跑资格口径准入，失败则 `savePlanRejectedShadow(..., "REAL_ADMISSION:" + code)` 并返回（不建计划、不建订单）；通过后走与 PAPER 相同的计划推导与数量计算，新建计划并进入现有 `dispatch → autoExecute`，自动执行产生的订单再经上述钩子做订单口径复核。影子交易（NULL/SHADOW）保持现有 `LIVE_NOT_SUPPORTED` 行为。

## 9. D3 与停用语义

`disable(principal, publicId, closePositions)` 对 REAL 交易的额外处理（实现位置 `com.tradepulse.trade.service.TradeTaskService#disable`，同时平仓经 `PaperPositionService#closePositionShare` 回到订单钩子）：

- 本交易 `PENDING` 意图：本地取消（`orders.status=CANCELLED`、`state=CANCELED`、`last_reason=TASK_DISABLED`），零外写。
- 本交易 `OPEN/PARTIAL`（挂单中）意图：只有部署开关开且连接可用时才置 `CANCEL_PENDING`+`cancel_requested_at`（由 Python 发一次撤单）；否则保持原状并在交易日志写明「真实撤单未开启，挂单仍在交易所」。
- `SENDING/UNKNOWN/BOOKING_HELD`：不动（由对账恢复），日志写明。
- `closePositions=true`：先于其它校验统计本交易 `OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING` 意图，数量 > 0 → 抛 409 `RESTING_ORDER_PENDING`（`messageZh`：「本交易仍有 N 笔挂单或撤单处理中的真实执行订单，请先停用（不勾平仓）并等待撤单确认后再平仓（RESTING_ORDER_PENDING）」），整体不生效；若本交易存在 SENDING/UNKNOWN/BOOKING_HELD 意图 → 抛 409 `UNKNOWN_ORDER_PENDING`；对每个本交易 REAL 持仓行，读交易所持仓，要求 `instId/posSide` 存在且张数与本地持仓张数完全一致，否则 409 `VENUE_POSITION_MISMATCH`（不自动全平）；通过后为每行创建市价平仓单 + 意图（`position_effect=CLOSE`，张数=本地张数），由 Python 执行。校验失败时 disable 整体不生效（保持现有「先校验再变更」语义）。
- 不得撤销其它交易或来源不明的订单；不调用任何全局撤单接口。

D3（「仅本交易」）延续第 19 轮口径：同账户同合约存在其它交易非终态意图/REAL 持仓、本交易存在未知订单、交易所持仓/挂单无法逐笔归属到本交易时，仅阻止新开仓；不自动平仓、不撤销来源不明订单。停用并平仓时，本交易仍挂着或撤单尚未确认的订单（`OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING`）一律 409 `RESTING_ORDER_PENDING` 拒绝，避免挂单成交后仓位变大而平仓数量不足；`closePositions=false` 的停用语义不变。

## 10. 永续账务口径与数值例子

每笔交易所成交（`tradeId` 去重）一个事务：先 `SELECT … FROM order_submit_intents WHERE id=? FOR UPDATE`，再 `INSERT INTO fills (…, venue, venue_trade_id …) VALUES … ON CONFLICT (venue, venue_trade_id) WHERE venue_trade_id IS NOT NULL DO NOTHING`；影响 0 行 = 重复推送，直接回滚跳过，不重复记账。入账前校验：`feeCcy == "USDT"`、`fillSz` 为整数张且 ≤ 剩余未成交张数、`clOrdId/ordId` 与意图一致、方向与意图一致；不满足 → 回滚该笔，意图置 `BOOKING_HELD`（保留原始回执到 `raw_last_response`，`last_detail` 写原因），不静默算错。

记账规则（`base = contracts × ctVal`；`L` = 意图杠杆；`f` = 该笔手续费；全部 Decimal）：

- 开仓（OPEN，多或空）：`notional = base × px`；`marginAdd = notional / L`；持仓 `qty += base`，`avg = (qty_old×avg_old + base×px)/(qty_old+base)`，`margin += marginAdd`；`accounts.cash -= (marginAdd + f)`；`realized_pnl = 0`；`orders.margin`（OPEN 时）累加 `marginAdd`。
- 平仓（CLOSE）：`closedQty = min(base, 持仓 qty)`；`marginRelease = 持仓.margin × closedQty / 持仓.qty`；多头 `pnl = (px − avg) × closedQty`，空头 `pnl = (avg − px) × closedQty`；`accounts.cash += marginRelease + pnl − f`；持仓 `qty -= closedQty`、`margin -= marginRelease`；`qty == 0` 删除持仓行。
- 持仓行键沿用 V66 五键 `(account_id, instrument_id=行情标的, allocation_id, direction, trade_task_id)`，带 `leverage`；`trade_task_id` 非空时沿用 `_require_trade_scope_schema` 约定。
- `fills` 行：`quantity=base, price=px, fee=f, fee_ccy, contracts, realized_pnl, direction, position_effect, leverage, venue='DEEPCOIN', venue_trade_id=tradeId`。
- 意图累计：`filled_contracts += contracts`；`avg_fill_px = Σ(contracts×px)/filled_contracts`；`fee_total += f`；`fee_ccy='USDT'`；`realized_pnl` 仅平仓累加。
- 订单终态只在 §12 对账判定时写（`orders.status` 与 `reject_reason`），成交入账不改订单状态。

### 10.1 数值例子

参数：`ctVal=0.001`（BTC/张）、`L=5`。

| 步骤 | 成交 | 计算 | 结果 |
| --- | --- | --- | --- |
| 开多 3 张 @100000 | 费 `0.09` | `base=3×0.001=0.003`；`notional=0.003×100000=300`；`margin=300/5=60` | 现金 `−60.09`；持仓 `qty=0.003`、`avg=100000`、`margin=60` |
| 部分平多 1 张 @110000 | 费 `0.033` | 释放 `60×0.001/0.003=20`；盈亏 `(110000−100000)×0.001=10` | 现金 `+20+10−0.033=+29.967`；持仓 `qty=0.002`、`margin=40` |
| 全平剩余 2 张 @110000 | 费 `0.066` | 释放 `40×0.002/0.002=40`；盈亏 `(110000−100000)×0.002=20` | 现金 `+40+20−0.066=+59.934`；持仓删除 |

三步现金净变动 `−60.09 + 29.967 + 59.934 = +29.811 = 盈亏 30 − 手续费 0.189`。

## 11. REST 契约

新增与变更接口的完整请求/响应字段见 [API 契约](./2026-12-20-deepcoin-perpetual-real-execution-api.md)，摘要：

| 方法与路径 | 认证 | 说明 |
| --- | --- | --- |
| `POST /api/v1/exchange/connections/{id}/verify` | 登录用户 | 响应增加 `statusReason`、`verified`；DEEPCOIN 走签名只读校验 |
| `POST /api/v1/trade-tasks` / `PATCH /api/v1/trade-tasks/{publicId}` | 登录用户 | 请求新增 `executionChannel`、`executionConnectionPublicId`；REAL 结构校验失败 422 + `ROUTE_CONNECTION_*` |
| `GET /api/v1/trade-tasks`、`/{publicId}` 等交易视图 | 登录用户 | 响应增加 `executionChannel`、`executionConnection{...}|null` |
| `GET /api/v1/execution/eligibility` | 登录用户 | 参数二选一：`tradeTaskPublicId`；或 `accountPublicId`+`instrumentId`+可选 `connectionPublicId`（新建前预估，跳过 TASK_* 检查） |
| `POST /internal/v1/execution/admission` | `X-Internal-Token`（常量时间比较；未配置令牌时 404） | 请求 `{"orderId": <orders.id>}`；响应 `{allowed, checks, snapshot, authorization}`；订单不存在 404、非 REAL 订单 422 |
| `POST /internal/v1/execution/admission/consume` | `X-Internal-Token`（同上） | 请求 `{"orderId", "token"}`；Java 在固定锁序下重算 gate v2、逐段复核并做 `PENDING→SENDING` CAS；响应 `{allowed}` 或 `{allowed:false, code, messageZh}` |
| `GET /api/v1/trade-tasks/{publicId}/submit-intents` | 登录用户 | 本交易意图列表（按 id 倒序），不返回 `raw_last_response` |

资格接口响应示例：

```json
{"executionChannel":"REAL","realSubmitArmed":false,"allowed":false,
 "connection":{"publicId":"…","venue":"DEEPCOIN","network":"MAINNET","label":"…","status":"ACTIVE","statusReason":null},
 "checks":[{"code":"REAL_SUBMIT_DISARMED","passed":false,"messageZh":"本轮未开启真实下单：部署级真实提交开关处于关闭状态"}],
 "blockedCodes":["REAL_SUBMIT_DISARMED"]}
```

影子交易返回 `executionChannel="SHADOW"`、`connection=null`、`checks=[]`、`allowed=false`。`GET /api/v1/trade-tasks/{publicId}/submit-intents` 字段：`orderPublicId, clientOrderId, venueOrderId, instId, marketInstrumentId, direction, positionEffect, orderType, contracts, filledContracts, avgFillPx, feeTotal, feeCcy, realizedPnl, state, lastReason, lastDetail, createdAt, updatedAt`。

## 12. Python 执行器与对账

- 适配器 `deepcoin.py`：签名请求、下单/查单/未成交/成交/历史/撤单，统一分类 `Accepted`/`Rejected`/`Unknown`/`ReadResult`/`ReadFailed`，进程内每端点 ≥1.1 秒节流。
- 提交路径 `real_execution.py`：加载意图（缺失 → `INTENT_MISSING` 零外写）→ 意图非 PENDING 只修正 `orders.status` 不发送 → 调 Java 准入（失败/超时/非 200 → 不允许，意图 REJECTED，零外写）→ Python 本地守卫（开关/回环或 ALLOW_MAINNET、连接/路由/交易状态、D3/平仓归属、张数复核；不对门禁表加锁）→ 调 Java `POST /internal/v1/execution/admission/consume`（Java 在行锁下重算 gate v2、逐段复核并 CAS `PENDING→SENDING`；`allowed=false` 零外写）→ **不可逆点后**：Python 将 `orders NEW→SUBMITTED`、提交事务后，唯一一次 `place_order`；`SENDING/UNKNOWN` 永不重发。
- 对账 `reconcile_real_intents(conn)`：`SENDING` 超 60 秒 → `UNKNOWN`；`UNKNOWN` 通过未成交列表/成交明细/历史订单按 `clOrdId` 恢复并绑定 `ordId`，三接口都未找到保持 `UNKNOWN`；`OPEN/PARTIAL` 按 `orderByID` 与成交明细更新状态并入账；`FILLED/CANCELED` 先入账再置终态，未识别状态不改状态记 `UNRECOGNIZED_STATE`；`CANCEL_PENDING` 仅在开关允许且已有 `ordId` 时 CAS 为 `CANCEL_SENDING` 后发唯一一次撤单；读失败本轮跳过、不改状态。
- 重启后 `NEW + PENDING` 可被重新认领并按提交路径发送（此前必然未发）；`SUBMITTED` 只走对账；`SENDING/UNKNOWN` 永不重发。旧影子/现货路径不回归：`list_submitted_live_orders` 排除 `venue='DEEPCOIN'`，Binance/OKX 用户流不处理 DEEPCOIN 订单，PAPER 强平扫描排除 REAL 持仓。
- 修复 `apply_live_fill` 的未定义 `allocation_id`（改用 `order.get("allocation_id")` 并传 `trade_task_id`），现货口径不变。
- 假 Deepcoin 服务 `scripts/e2e/deepcoin_fake_server.py`：只绑定回环地址，逐项校验方法/路径/四个头/时间戳/HMAC/Passphrase，按脚本返回受理/拒绝/超时/断连/500/部分成交/全部成交/撤单等；不记录请求头与密钥。

## 13. 实现位置

| 组件 | 位置 | 状态 |
| --- | --- | --- |
| 签名与只读客户端 | `tradepulse-bootstrap/src/main/java/com/tradepulse/exchange/deepcoin/`（`DeepcoinSigner`、`DeepcoinClient`、`DeepcoinCredentials`、`DeepcoinException`、`DeepcoinUnavailableException`） | J-A 已落地（只读；无下单/撤单方法） |
| 配置 | `com.tradepulse.config.DeepcoinProperties` + `application.yml` | J-A 已落地 |
| Deepcoin 连接校验 | `com.tradepulse.exchange.service.ExchangeConnectionService#verifyConnection` | J-A 已落地 |
| 迁移与实体 | `V67__real_execution_route.sql`、`V68__order_submit_intents.sql`、`TradeTask`/`Connection` 新列、`com.tradepulse.execution.domain.OrderSubmitIntent`、`OrderSubmitIntentRepository` | J-A 已落地 |
| 交易保存路由结构校验与视图 | `TradeTaskService#create/patch`、`TradeTaskQueryService#viewOf`、`TradeTaskView` | J-A 已落地 |
| 统一准入服务与路由 | `com.tradepulse.execution.RealExecutionAdmissionService`、`RealExecutionRouteService`、`AdmissionRequest`/`AdmissionResult`/`AdmissionCheck`/`AdmissionSnapshot` | J-B 已落地 |
| enable REAL、订单落库钩子、`SignalPlanPoller`、disable REAL 语义 | `com.tradepulse.trade.service.TradeTaskService#doEnable/disable`、`com.tradepulse.paper.service.PaperService#doCreateOrder/createRealSubmitIntent`、`com.tradepulse.position.service.SignalPlanPoller#handleSignal/isRealExecution` | J-B 已落地 |
| 资格/内部准入/意图列表 REST 接口 | `com.tradepulse.execution.api.ExecutionEligibilityController/Service`、`InternalExecutionAdmissionController`、`SubmitIntentQueryService`、`TradeTaskController#submitIntents`、`SecurityConfig` | J-B 已落地 |
| 只读客户端扩展 `listPendingOrders` | `com.tradepulse.exchange.deepcoin.DeepcoinClient#listPendingOrders` | J-B 已落地 |
| Python 执行器、对账、账务、假服务 | `runtime/python/tradepulse_runtime/execution_engine/{deepcoin,real_execution,reconcile,perp_ledger,admission_api}.py`、`scripts/e2e/deepcoin_fake_server.py`、`runtime/python/tests/test_real_execution_*.py` | Python 实施者已落地 |
| Web 真实执行选择/资格/意图区块 | `apps/web/src/features/trades/{api.ts,types.ts,executionFormat.ts,RealEligibilityPanel.tsx,useRealSubmitArmed.ts}` 等 | Web 实施者已落地 |

## 14. 迁移与回滚

- 新迁移只从 `V67` 起，不改任何历史迁移；`V67` 仅加列/约束/索引/注释，不删除或回填存量数据（存量 `execution_channel` 保持 `NULL` = 影子）。
- `V68` 新建 `order_submit_intents` 与 `fills` 新列/部分唯一索引；不修改历史成交数据（新列保持 `NULL`）。
- 部署升级时必须在 Flyway 迁移之后以有 `CREATEROLE` 权限账号重跑 `tradepulse-bootstrap/scripts/create_runtime_executor_role.sql`（幂等）：R20 新增 `trade_tasks` SELECT、`order_submit_intents` SELECT/UPDATE 与 `order_submit_intents_id_seq` USAGE/SELECT、`risk_states` SELECT；否则 `runtime_executor` 无法锁行/推进意图，也无法读取路由与账户风控状态。`create_runtime_sandbox_role.sql` 无需变更（runner 不读写这些新表）。
- 回滚（人工执行，按部署流程）：
  1. 先将所有 `execution_channel='REAL'` 的交易切回 `SHADOW`（清空 `execution_connection_id`），停止所有 REAL 交易与执行引擎对账；
  2. 备份 `order_submit_intents` 与 `fills` 新增列数据（若需审计留存）；
  3. `DROP TABLE IF EXISTS order_submit_intents;`；`DROP INDEX IF EXISTS uq_fills_venue_trade_id;` 并删除 `fills.venue/venue_trade_id/fee_ccy/contracts/realized_pnl`；
  4. 删除 `trade_tasks` 的 `ix_trade_tasks_execution_connection`、三个 CHECK 约束与 `execution_channel`/`execution_connection_id` 列；删除 `exchange_connections.status_reason`；
  5. 回滚前必须确认没有 REAL 交易依赖已删除列，否则任务只能回到影子，不能保留真实路由。

## 15. 本轮未实施 / 未验证

- **保护性止损**（开仓后自动挂止损/止盈单）未实施；
- **REAL 限价单没有正式入口，仅适配器层与引擎测试覆盖**：当前正式链路（信号自动执行、手工平仓、停用并平仓、反向信号只平仓）都只产生 MARKET 单；订单落库钩子支持 LIMIT（必须带 `limit_price`），但没有对外 REST 入口创建 REAL 限价单；
- **条件单两腿互斥**未实施；
- **裸仓兜底**（程序异常/断连后的自动补保护）未实施；
- **非 USDT 手续费**场景不自动换算：遇到 `feeCcy != "USDT"` 进入 `BOOKING_HELD`，保留原始回执等待人工处理；
- **真实提交总开关保持关闭**：默认配置 `tradepulse.deepcoin.real-submit-armed=false`，本轮不向真实 Deepcoin 账户开通真实提交；
- **AC-7 未验证**：没有真实网络写请求、没有真实成交、没有真实资金结果；离线回执仅证明 AC-6，不代表 Deepcoin 测试网或主网成交；
- 真实 Deepcoin 凭据不进入仓库、测试、日志或证据；所有验证使用测试凭据与本地回环替身（MockWebServer / 假服务）。

## 16. 第 21 轮评审补缺（F-22/F-23/F-24/F-25/F-26/F-28）

### 16.1 迁移 V69 与短期授权（F-26/F-22）

- `V69__real_execution_admission_permit.sql` 只对 `order_submit_intents` 新增列：`admission_token VARCHAR(64)`、`admission_issued_at`、`admission_expires_at`、`admission_consumed_at`、`admission_revoked_at TIMESTAMPTZ`、`admission_revoked_reason VARCHAR(64)`、`admission_snapshot JSONB`；不改历史迁移。
- 内部准入（`POST /internal/v1/execution/admission`）在 `allowed=true` 时由 `RealExecutionPermitService` 在同一事务内 `findByOrderIdForUpdate(orderId)` 锁定意图行并签发授权：缺失→`INTENT_MISSING`、非 `PENDING`→`INTENT_NOT_PENDING`、缺风控快照/上下文→`ADMISSION_CONTEXT_MISSING`；成功则 token=`UUID` 去连字符大写（32 位 hex）、`issuedAt=now`、`expiresAt=now+30s`，完整 gate v2 JSON 落库到 `admission_snapshot`，清空 `admission_consumed_at/admission_revoked_at/admission_revoked_reason`。重复调用覆盖 token，旧 token 失效。
- gate v2 顶层固定键：`version=2, taskId, userId, accountId, connectionId, subscriptionId, strategyId, allocationId, instrumentId, interval, amount, issuedAtMicros, expiresAtMicros, task, account, connection, subscription, strategy, riskState, riskLimits, allocation, bucket, executionMode, price, localPositions, occupancy, exchange`；**全部删除 `updatedAtMicros` 及其它无业务语义时间戳**，按语义字段精确比较：
  - `task` 含 `id,userId,accountId,strategyId,subscriptionId,instrumentId,interval,amount,executionMode,enabled,suspendedReason,archived,executionChannel,executionConnectionId,allocationId,origin,sharedBucket,riskPct,maxNotionalPerOrder,maxAutoOrdersPerDay`（排除 `public_id/name/notes/created_at/updated_at` 与计划时间列）；`account` 仅 `id,status,mode,assetClass`（不含本地 cash）；`connection` 含 `id,userId,accountId,venue,network,status,statusReason,lastVerifiedAtMicros`；`subscription`=`id,status,executionJson`；`strategy`=`id,userId,status,assetClass`。
  - `riskState` 为 `null` 或 `{killTriggeredAtMicros,cooldownUntilMicros}`；`riskLimits` 为 `SYSTEM` + 本用户 `USER` + 本账户 `ACCOUNT` 适用集合，每项 `{scope,ownerId,values}`；因 `risk_limits` 头只有 `scope/owner_id/updated_at`，数值实际在 `risk_limit_items`，`values` 按 `limit_key` 收录全部 `{lowValue,mediumValue,highValue,action}`（即使不改头 `updated_at`，数值变化也能发现）。`allocation` 含 `id,status,allocatedAmount,riskPct,maxPositionNotional,values`（`values` 为 `publicId,userId,accountId,strategyId,origin`）；`bucket` 含 `allocationId,allocatedAmount,status,usedMargin`（同 `allocation_id` 下非终态 `OPEN` 意图、不含本意图的 `est_margin` 合计）；`executionMode` 含 `mode,maxNotionalPerOrder,maxAutoOrdersPerDay,acknowledgedRisk,values`（`values` 为 `id,accountId,strategyId,instrumentId`）。
  - `price` 取 `findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc`（`instrumentId,interval,openTimeMicros,close`）；`localPositions` 仅本交易 `quantity>0` 持仓（`id,direction,quantity`，id 升序）；`occupancy` 含 `otherTradePositions`（同账户+市场标的 `quantity>0` 的其它交易持仓，`{tradeTaskId,direction,quantity}`）与 `otherActiveIntents`（同账户+`instId`、非终态、**其它交易**的意图，`{id,tradeTaskId,state,direction,positionEffect}`；本交易自己的其它意图不计入）；`exchange` 来自 F-23 只读快照，Java consume 不重建/不比较，仅 Python 做容忍比较；缺失 `riskState/allocation/executionMode/bucket/price` 等按实际写 `null`。
- **发单前原子复核与 CAS 迁到 Java**：新增 `POST /internal/v1/execution/admission/consume`（`RealExecutionPermitService.consume(orderId, token)`，与准入接口同一 `X-Internal-Token` 鉴权）。Python 本地守卫之后只调用该接口；Java 在固定锁序下重算 gate v2 并逐段精确比较，全部一致才做不可逆 CAS：`state='SENDING'`、`send_attempts+1`、`last_submitted_at=now`、`admission_consumed_at=now`、`updated_at=now`（`WHERE state='PENDING' AND admission_consumed_at IS NULL AND admission_revoked_at IS NULL`），**不修改 `orders` 表、事务内不发起任何交易所 HTTP 请求**；`allowed=true` 后 Python 自行推进 `orders NEW→SUBMITTED` 并发送。
  - 锁等待与可重试 BUSY：consume 事务开始处执行 `SET LOCAL lock_timeout = '3s'`（事务级，随事务结束失效），任何门禁行锁等待最多 3 秒；控制器在事务代理之外捕获 `PessimisticLockingFailureException`（含 `CannotAcquireLockException`，对应 PostgreSQL 55P03 `lock_timeout` / 40P01 `deadlock_detected`）与 `ConcurrencyFailureException`，此时事务已回滚，返回 HTTP 200 `{"allowed":false,"code":"ADMISSION_CONSUME_BUSY","messageZh":"门禁行锁忙，请稍后重试"}`。该码可重试，Python 不得拒绝或取消订单，稍后重试 consume；拒绝时意图仍 `PENDING`、`admission_consumed_at` 为空、零交易所写。其它异常保持 500，由 Python fail-closed。**约束：调用方在 consume 期间不得持有任何门禁表行锁**（旧实现引擎 claim 事务先对 `accounts`/`positions` 行 `FOR UPDATE` 再调 consume，会与 consume 的 `FOR SHARE`/意图行锁形成死锁；Python 侧改为调用 consume 前不持有任何行锁）。
  - 固定锁序：`trade_tasks FOR SHARE` → 本意图 + `occupancy.otherActiveIntents` + `bucket.usedMargin` 候选意图**合并为一条按 id 升序的 `FOR UPDATE` 语句**（候选 id 先用普通查询确定，加锁后复核集合未变；集合变化时 occupancy 返回 `D3_TRADE_OCCUPIED`、bucket 返回 `BUCKET_BUDGET_EXCEEDED`）→ `accounts` → `exchange_connections` → `strategy_subscriptions` → `strategies` → `risk_states` → `risk_limits`（含 `risk_limit_items`）→ `strategy_allocations` → `execution_modes` → `positions`（本交易 localPositions 行 + occupancy 其它交易持仓行）均 `FOR SHARE`。合并按 id 加锁使同资金桶两笔并发 consume 不会形成“各持本意图等对方意图”的环。
  - 拒绝码（OPEN 全部分段）：`ADMISSION_PERMIT_INVALID` / `ADMISSION_PERMIT_REVOKED` / `ADMISSION_PERMIT_CONSUMED` / `ADMISSION_PERMIT_EXPIRED`（令牌校验：token 等于 `admission_token`、未撤销、未消费、PENDING、未过期）；分段变化：`task`→`TASK_CHANGED`（仅 OPEN 且 enabled 变化→`TASK_DISABLED`，archived 变 true→`TASK_ARCHIVED`）、`account`→`ACCOUNT_FROZEN`、`connection`→`ROUTE_INVALID`、`subscription`→`SUBSCRIPTION_MISMATCH`、`strategy`→`STRATEGY_MISMATCH`、`riskState`→`RISK_KILL_SWITCH`/`RISK_COOLDOWN`/`RISK_STATE_CHANGED`、`riskLimits`→`RISK_LIMIT_CHANGED`、`allocation`→`ALLOCATION_CHANGED`、`bucket`→`BUCKET_BUDGET_EXCEEDED`、`executionMode`→`EXECUTION_MODE_CHANGED`、`price`→`PRICE_CHANGED`、`localPositions`→`LOCAL_POSITION_CHANGED`、`occupancy`→`D3_TRADE_OCCUPIED`。
  - **CLOSE 减仓豁免（按 `intent.position_effect` 区分）**：CLOSE 只比较 `task`、`account`、`connection`、`price`、`localPositions`；跳过 `subscription`、`strategy`、`riskState`、`riskLimits`、`allocation`、`bucket`、`executionMode`、`occupancy`。`task` 比较对 CLOSE 忽略 `enabled` 与 `suspendedReason`（停用/暂停不阻止平仓），`archived` 由 false 变 true 仍返回 `TASK_ARCHIVED`，其它任务字段变化仍返回 `TASK_CHANGED`；`account` 变化→`ACCOUNT_FROZEN`，`connection` 变化→`ROUTE_INVALID`，`price` 变化→`PRICE_CHANGED`，`localPositions` 变化→`LOCAL_POSITION_CHANGED`。因此签发后触发熔断、任务停用、桶超预算或出现其它交易同标的持仓/意图均不阻止 CLOSE 发送，与准入时「平仓只减仓不受限」一致。
  - `bucket` 比较不做 `usedMargin` 精确相等（签发后同桶正常新增意图会使 usedMargin 合法变化）：`allocationId/allocatedAmount/status` 精确相等；`usedMargin` 在锁内重算后校验 `usedMargin + 本意图 est_margin ≤ allocatedAmount`（与准入 `checkBucket` 同口径，排除终态/非 OPEN/本意图），不满足才 `BUCKET_BUDGET_EXCEEDED`。
- **根因与设计原因（角色最小权限不变）**：`runtime_executor` 对 `trade_tasks`/`risk_states` 只有 SELECT，对 `risk_limits`/`strategy_allocations`/`execution_modes` 无任何权限；PostgreSQL 的 `SELECT … FOR SHARE` 需要 UPDATE 权限，因此旧方案由 Python 在 CAS 前 `FOR SHARE` 锁门禁表在生产角色下会 `permission denied`，拒绝所有真实订单（集成测试用超级用户才未暴露）。现把原子复核与 CAS 整体交给拥有门禁表权限的 Java 应用角色，Python 不再对门禁表加锁或读取这些表；不向 `runtime_executor` 补授 UPDATE/SELECT，角色脚本与最小权限不变。
- Java 侧停用 `TradeTaskService.disable`（F-22）在持有 `trade_tasks` 行锁后以 `findByTradeTaskIdForUpdate` 锁定本交易全部意图行并复核状态：`PENDING` 本地取消、`OPEN/PARTIAL` 按既有规则置 `CANCEL_PENDING`、`SENDING/UNKNOWN/BOOKING_HELD` 状态不动；对所有绑定令牌的意图先写 `admission_revoked_at=now` 与 `admission_revoked_reason=TASK_DISABLED`；不触碰其它交易/来源不明订单。`trade_tasks` 行锁使停用与 Java consume 串行：停用先提交则 consume 读到撤销/状态变化返回 `ADMISSION_PERMIT_REVOKED`/`TASK_DISABLED` 且不改库；consume 先提交 SENDING 则停用行锁后读到 SENDING，不再本地取消但仍撤销令牌，条件更新 `WHERE state='PENDING'` 影响 0 行。

### 16.2 F-23 真实风控基准（只使用交易所只读数据）

- `RealRiskSnapshot` 由 `VenueAccess.riskSnapshot()` 单次评估内缓存生成：余额 `getBalances(creds,"SWAP","USDT")` 必须恰好一条 `ccy=USDT`，解析 `equity>0`、`availBal>=0`（缺失/非法/非有限→`VENUE_READ_FAILED`）；持仓 `getPositions(creds,"SWAP",null)` 全部持仓，每行 `instId/pos/posSide` 必填，名义优先 `useMargin×lever`，缺字段回退 `|pos|×ctVal×markPrice`（`ctVal` 取合约规格，`markPrice` 取 `resolvePrice`，拿不到即 fail-closed）；挂单 `listPendingOrders(creds,null)` 全部未成交单，每行 `instId/clOrdId/sz` 必填，价格 `px>0?px:markPrice`，名义 `sz×ctVal×price`。按行情标的反向映射累计 `usedByInstrument`；持仓/挂单总名义分别计入 `totalPositionNotional/totalPendingNotional`；零仓持仓与零名义挂单行不入快照（与 Python 口径一致）。
- `OrderRiskEvaluator.evaluateCoreWithBasis(...)`：`basis != null` 时 `equity/accountEquity` 均取 `basis.equity()`（交易所权益），`usedByLayer/usedByInstrument` 取交易所暴露（全部交易所名义放入 `Layer.UNCLASSIFIED`），不再用 `allocation.allocatedAmount` 或本地 `positionRepository` 覆盖；`riskTracker.observe` 与 `breachDetector.detect` 同样使用交易所权益；其它限额/阶梯/快照逻辑不变。`evaluateCore(...)` 委托 `basis=null`，PAPER/DIRECT/SIGNAL 语义不变。REAL 准入在 `!isClose` 风控分支先取 `riskSnapshot()`，失败返回 `VENUE_READ_FAILED`；后续 `MARGIN_INSUFFICIENT` 复用 `risk.available()`；平仓在通过平仓专属检查后同样读取交易所快照填充 `gate.exchange`（仍跳过限额检查）；`AdmissionResult` 新增 `riskSnapshot` 组件，成功/失败结果均带出（失败时可为 null）。本地 LIVE `cash`、手工 RESET、静态 `allocation` 金额均不再影响 REAL 风控阈值；本地资金桶预算检查 `checkBucket` 保留。

### 16.3 F-25 完整分页与 UNKNOWN 退避

- `DeepcoinClient.listPendingOrders(creds, instId)` 按官方 `index=1..N`、`limit=100` 翻页，页长 `<100` 停止（单页时仅发一次请求），`instId` 可选（`putOptional`）；达到安全页数上限仍满页抛 `DeepcoinUnavailableException`，准入映射为 `VENUE_READ_FAILED`，不使用截断结果。风险快照与 `pendingOrdersAttributed` 均使用完整分页列表。
- Python 对账对 `UNKNOWN` 意图只做只读恢复并采用退避轮询，不自动重发订单或撤单。

### 16.4 F-24 资金桶按实际成交归因

- `fills` 实体映射 V68 新增列 `venue`、`venue_trade_id`、`fee_ccy`、`contracts`、`realized_pnl`。
- `StrategyAllocationService.realizedFor` 将订单分为 REAL（`venue=DEEPCOIN && mode=LIVE`）与 PAPER：PAPER 保持原 FIFO + `feeRate` 估算；REAL 只读 `fillRepository.findByOrderIdIn(realOrderIds)`，按 `fills.fee` 累加实际手续费、`fills.realized_pnl` 累加已实现盈亏（净额 = 已实现 − 手续费），`closedTrades` 为有成交的去重 `CLOSE` 订单数、`wins` 为该 `CLOSE` 订单 `realized_pnl` 合计 `>0`；部分成交后撤单的订单同样按实际成交计入；无 fills 的 REAL 订单按 0 处理，绝不用订单 `qty/price/feeRate` 估算。两类合并后返回 `Pnl`。

### 16.5 F-28 verified 读回语义

- `ExchangeConnectionService.toResponse(connection)` 的 `verified` 统一为 `STATUS_ACTIVE.equals(status) && statusReason == null && lastVerifiedAt != null`。DEEPCOIN 网络不可达时保留连接原状态、写 `statusReason=NETWORK_UNREACHABLE` 与 `lastError`，GET 读回必须 `verified=false`；恢复后重新校验成功（`status=ACTIVE`、`statusReason=null`、`lastVerifiedAt` 非空）则读回 `verified=true`。校验接口与创建/列表/详情读回口径一致。

## 17. 第 22 轮修复：受保护的准入决定、分仓配置与行情新鲜期（F-29/F-30/F-31）

第 21 轮评审指出的三条许可缺口在本轮以两阶段准入、gate v3 与新鲜期硬约束封闭；不新增迁移，信息全部落在既有列（`admission_snapshot` JSONB、`admission_expires_at`）。

### 17.1 两阶段准入与签发（F-29）

内部准入 `POST /internal/v1/execution/admission` 拆成同一请求内的两阶段：

- **阶段 A（无锁评估 + 录制）**：控制器创建 `AdmissionEvalContext.recording()`，调用 `RealExecutionAdmissionService.evaluate(request, ctx)`。行为与 R20 逐字节一致（交易所只读、副作用检查、checks/snapshot），同时把读到的交易所事实按「方法 + instId」录制：`creds`（凭据对象，仅在请求栈内存，不写日志）、`spec`（SpecOutcome）、`leverageInfo`、`riskSnapshot`（按 includePendingOrders 区分，含余额/持仓/挂单）、`positions`、`pendingOrders`；另录制执行模式语义快照（`executionMode`）与解析到的最新行情（`PriceInfo`）。`evaluate(request)` 旧入口仍走无上下文路径，不录制。
- **阶段 B（`RealExecutionPermitService.issue(orderId, phaseAResult, ctx)`）**：在与 consume 完全相同的固定锁序下锁定全部门禁行，然后**重新执行完整评估**，只对重评通过且行情仍新鲜的真实结果签发。锁序：
  1. `SET LOCAL lock_timeout = '3s'`；
  2. `trade_tasks FOR SHARE`（当前交易）；
  3. `order_submit_intents FOR UPDATE`：本意图 + occupancy 候选（同账户同 instId 其它交易非终态）+ bucket 候选（同资金桶非终态 OPEN，排除本意图）+ 本交易非终态兄弟意图（`state NOT IN ('FILLED','CANCELED','REJECTED')`；终态意图不锁）+ 阶段 A 录制未成交单 `clOrdId` 对应意图，合并一条 `SELECT … WHERE id IN (…) ORDER BY id FOR UPDATE`，加锁后只复核 occupancy/bucket 候选集合未变（变化分别返回 `D3_TRADE_OCCUPIED` / `BUCKET_BUDGET_EXCEEDED`；本交易意图集合不做加锁前后相等复核，重评读取锁定后状态，签发后的待核对意图变化由 consume gate 兜底）；意图必须仍为 `PENDING`，否则 `INTENT_NOT_PENDING`；
  4. `accounts` → `exchange_connections` → `strategy_subscriptions` → `strategies` → `risk_states` → `risk_limits`（含 `risk_limit_items`）→ `strategy_allocations`（按 id 升序；任务无 `allocationId` 时按 account+strategy 回退桶）→ **`position_allocations`（新增）** → `execution_modes` → `positions`（账户×标的全部正数量交易持仓 **与** 资金桶下全部持仓行合并为一条按 id 升序的 `FOR SHARE` 语句），全部 `FOR SHARE`。
- **锁定重评**：`evaluate(request, ctx)` 在 `ctx.replayMode()` 时不再发起任何交易所 HTTP，所有交易所读取只回放阶段 A 录制；任一录制缺失即 `VenueReadFailure`（`VENUE_READ_FAILED`，fail-closed）。数据库读取全部来自上述锁定实体（任务/连接/账户/策略/订阅/风控状态/适用限额/策略与回退资金桶/分仓配置/执行模式/持仓/占用与桶候选意图/本交易非终态意图/未成交单归属意图）；最新 K 线在 issue 事务内读取（K 线表只追加）。`RouteOutcome` 由 `routeService.validate(锁定Connection, ownerUserId, accountId)` 产生。
- **纯模式风险评估**：`OrderRiskEvaluator.evaluateCoreWithBasis(..., RiskInputs)` 新增重载；`inputs != null` 时以锁定的 `StrategyAllocation allocation`、`AllocationConfig config`（来自锁定 `position_allocations` 行，无行时 `AllocationConfig.defaults(2, MEDIUM)`；与 gate `positionAllocation.effective` 为同一对象）、`RiskLimits limits`（`RiskLimitService.effectiveFromRows` 纯函数按 defaults←USER←ACCOUNT 合并锁定行）、`RiskState state`（锁定行，不存在按未熔断/无冷静期初始状态）运行。纯模式下跳过三项写副作用：`riskTracker.observe`、`breachDetector.detect`（含自动熔断/冷静期写入与告警）、`writeSnapshot`；理由：这三项在阶段 A 已按 `REQUIRES_NEW` 独立事务执行并提交，阶段 B 持有 `risk_states FOR SHARE` 等门禁行锁，重跑会与独立事务互相等待，并重复落快照/重复触发风控动作与告警。其余纯读取检查（KILL_SWITCH、COOLDOWN、RISK_LIMIT_BREACH、EXPOSURE_LIMIT、INSTRUMENT_EXPOSURE_LIMIT、TOTAL_EXPOSURE_LIMIT、POSITION_CAP、ORDERS_PER_DAY、LIQUIDITY_GATE）照常执行；`InstrumentGateService.evaluate` 已确认为只读，保持不变。
- **订单行重读**：构造阶段 B `AdmissionRequest` 的订单行在 issue 事务内按 id 重新读取且**不加锁**（Python 认领事务可能正持有 `orders` 行锁；不得对 `orders` 行加 `FOR SHARE/FOR UPDATE`，PostgreSQL MVCC 读取已提交版本即可）。
- **失败语义**：重评 `allowed=false` → `PermitIssueResult.failed(首个失败检查的 code, messageZh)`，不写令牌、意图保持 PENDING、事务不留下任何写入；重评通过但 `freshUntil <= issuedAt` → `PRICE_STALE` 不签发。阶段 A 与签发之间 `execution_modes` 变化由阶段 A 录制的执行模式快照与锁定行比较，发现变化返回 `EXECUTION_MODE_CHANGED`（`evaluate` 本身不校验执行模式）。
- **签发锁冲突**：issue 的行锁超时/死锁（`PessimisticLockingFailureException` / `ConcurrencyFailureException`）由控制器在事务代理外捕获，返回 HTTP 200 `{"allowed":false,"checks":[…,{"code":"ADMISSION_ISSUE_BUSY","passed":false,"messageZh":"短期授权签发遇到行锁冲突，请重试"}],"snapshot":…,"authorization":null}`；该码可重试，Python 不据此拒绝订单。
- **gate 版本**：版本升为 **3**，consume 只接受 `version == 3`，其它一律 `ADMISSION_PERMIT_INVALID`。

### 17.2 gate v3 分段与字段（相对 gate v2 的增量）

保持 gate v2 全部语义字段与「无业务语义时间戳不参与」原则，新增/调整：

- `positionAllocation`：`{rowId (无行 null), updatedAtMicros, effective:{corePct, satellitePct, reservePct, leverage, riskTier}}`；`effective` 即传给风险评估器的 `AllocationConfig` 同值（来自锁定 `position_allocations` 行或 `defaults(2, MEDIUM)`）；`rowId`/`updatedAtMicros` 仅作信息字段，consume 只比较 `effective`，重存相同配置或用默认值建行不误拒。
- `allocation`：原有字段外新增 `strategyBucketId`（实际生效资金桶 id；任务无 `allocationId` 且回退命中 `findByAccountIdAndStrategyId` 时记录该桶 id；均无时为 `null`，此时 `allocation` 与 `bucket` 仍为 `null`；仅有回退桶时 `allocation={strategyBucketId:…}`、`bucket` 按回退桶字段输出）。
- `bucket.usedMargin`：改为与准入 `checkBucket` 同一口径——桶内 REAL 交易持仓 `position.margin` 之和 + 桶内非终态 OPEN 意图 `est_margin` 之和（排除本意图，排除终态与 CLOSE）；consume 的不等式判断沿用 `usedMargin + 本意图 est_margin ≤ allocatedAmount`。
- `unknownPendingIntents`：本交易除本意图外处于 `SENDING`/`UNKNOWN`/`BOOKING_HELD` 的意图 id 列表（按 id 升序）。只反映评估器 `hasUnknownPendingIntent` 真正依赖的事实；兄弟挂单 `OPEN→PARTIAL` 等无关变化不进入该段。
- `ordersToday`：`{dayStartMicros, count}`，与评估器 `ORDERS_PER_DAY` 相同的当日订单计数查询及 UTC 日起点。
- `price`：原有 `instrumentId, interval, openTimeMicros, close` 外新增 `allowedAgeMillis`、`freshUntilMicros`。

### 17.3 F-30 分仓配置与 PUT 加锁协议

- 账户级分仓配置（core/satellite/reserve 比例、leverage、riskTier）进入 gate `positionAllocation.effective` 并锁定重评；行 id 与 updatedAt 仅作为信息字段保留在 gate 中；OPEN consume 只比较 `effective` 五个值，不一致返回 `POSITION_ALLOCATION_CHANGED`；**CLOSE 不比较**（合法减仓不得被新配置误杀）。
- `PositionAllocationService.update`（`PUT /api/v1/positions/allocation`）先以 `AccountRepository.findByIdForUpdate` 对账户行加排他锁，再以 `PositionAllocationRepository.findByAccountIdForShare` 读/写账户分仓行；锁序「accounts（X）→ position_allocations」与 issue/consume 的「accounts（S）→ … → position_allocations（S）」一致，PUT 与签发/消费互相串行；响应不变。其它调用方 `configFor` 行为不变。
- 同类缺口补全：`bucket.usedMargin` 含持仓（C.1）；`unknownPendingIntents` OPEN 实时集合非空且与签发时不一致 → 既有准入码 `UNKNOWN_ORDER_PENDING`（C.2）；`ordersToday` OPEN 在同一 UTC 日内实时计数大于签发值 → `ORDERS_PER_DAY_CHANGED`，跨日不比较（C.3）；无 `allocationId` 的回退桶 id 记入 `allocation.strategyBucketId` 并在 OPEN consume 复核（C.4）。

### 17.4 F-31 行情新鲜期与 CLOSE 策略

- `PriceInfo` 暴露 `freshUntil() = openTime + allowedAgeMillis`，其中 `allowedAgeMillis = max(3×交易周期, 5 分钟)`；`stale(now)` 语义保持不变（`now` 严格晚于 `freshUntil` 才算陈旧）。
- `RealExecutionAdmissionService` 与 `RealExecutionPermitService` 注入 `java.time.Clock`（包级 `useClock` 模式，生产默认 `Clock.systemUTC()`）；这两个类的许可时序、价格新鲜度、冷静期判断的 `Instant.now()` 全部走时钟。
- 签发：`freshUntil <= issuedAt` → `PRICE_STALE`（不签发）；`expiresAt = min(issuedAt + 30s, freshUntil)`，落库 `admission_expires_at` 即该值；gate `price` 同时记录 `allowedAgeMillis` 与 `freshUntilMicros`。
- consume：除令牌到期校验外，再按实时最新 K 线计算 `freshUntil`，`now` 晚于它 → `PRICE_STALE`（零外写、意图保持 PENDING）。
- **CLOSE 策略**：平仓同样要求行情新鲜（准入与 consume 都要求），但 consume 对 CLOSE **不再要求 K 线与签发时相同**（新 K 线到达不误拒减仓），只要求实时行情仍新鲜且令牌未过期；令牌到期时间同样不超过签发时那根 K 线的新鲜截止。OPEN 保持 K 线相等比较（`PRICE_CHANGED`）。
