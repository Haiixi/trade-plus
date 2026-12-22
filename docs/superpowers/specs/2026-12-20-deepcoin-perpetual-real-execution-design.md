# Deepcoin USDT 永续真实执行准入与离线协议执行设计

> 日期：2026-12-20（第 20 轮，PIR `2026-12-13-001-crypto-trade-lifecycle`）
> 状态：契约与设计稿；本批目标为 AC-5（真实执行意图与 Deepcoin 永续准入）与 AC-6（离线协议路径订单生命周期）。第 21/22/23 轮增量见 §16/§17/§18，第 24 轮修正见 §19（其中 §19.2 桶级写者串行化已由第 25 轮 §20 撤销并取代），第 25 轮修正见 §20（单一资金桶串行门、F-40 条件 CAS），第 26 轮修正见 §21（统一账户/桶串行门、计划执行先门后锁与撤单条件状态机，F-41/F-42/F-43）；真实下单尚未开启，AC-7（真实网络验证）仍为未验证。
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

历史订单分页契约（第 24 轮 F-38 核实）：`GET /deepcoin/trade/orders-history` 的 `after` 是上一页最后一条 `ordId`，接口按 **`ordId` 倒序**返回；Python 客户端 `deepcoin.history_page(inst_id, after)` 以此游标请求并返回本页行、是否满页与末条 `ordId`（`next_after`）。接口不保证按 `cTime` 排序，不能用页内或跨页 `cTime` 推定下一页安全/不会含目标订单。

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
任意成交无法正确入账（费用币种不支持/数量不一致等）──> BOOKING_HELD（仅允许来源状态条件 CAS，保留原始回执，阻止新开仓）
```

- `PENDING` 已落库未发送（可安全发送）；`SENDING` 已提交“即将发送”标记（第 23 轮先写 `submit_prepared_at` 本地准备、再 CAS `submit_started_at` 转 `UNKNOWN`，见 §4.4；已开始外部提交的 SENDING/UNKNOWN **永不重发**）；`UNKNOWN` 已发但结果不明（**永不重发**，只读恢复；超过人工处置期限转 `MANUAL_REVIEW`）；`MANUAL_REVIEW` 确定性人工终态（自动对账不处理，须人工 `not_submitted`/`bind` 闭环，见 §4.4）；`OPEN` 交易所已受理未成交；`PARTIAL` 部分成交；`FILLED` 全部成交；`CANCELED` 已撤（可含部分成交）；`REJECTED` 明确被拒（交易所或本地准入，均未成交）；`CANCEL_PENDING` 已请求撤单未发送；`CANCEL_SENDING` 撤单请求已发未确认（**不重发撤单**，只读查询确认）；`BOOKING_HELD` 收到无法正确入账的成交，保留原始回执，等待人工处理，并阻止新开仓（任何写入 `BOOKING_HELD` 的分支都使用明确允许来源状态的条件 CAS，排除 `MANUAL_REVIEW`/`BOOKING_HELD`/`FILLED`/`CANCELED`/`REJECTED` 等人工终态/已绑定结果，0 行回滚/失败且不覆盖，见 §4.4/§20.2）。
- 第 23 轮（V70）扩展 `MANUAL_REVIEW` 并拆分提交阶段标记 `submit_prepared_at` / `submit_started_at`；完整状态语义、两阶段提交顺序、故障点收敛矩阵与人工处置契约见 §4.4。
- `orders.status` 保持既有五值：`NEW`(PENDING) / `SUBMITTED`(SENDING、UNKNOWN、MANUAL_REVIEW、OPEN、PARTIAL、CANCEL_PENDING、CANCEL_SENDING、BOOKING_HELD) / `FILLED` / `CANCELED` / `REJECTED`。细粒度状态只在意图表。
- 资金桶单一串行门（第 25 轮 F-34，见 §20.1）：所有资金桶预算评估/最终复核、放行/拒绝决定和桶占用写入（含新意图/持仓、签发/消费、人工处置、终态/超时恢复、桶行与任务映射变更等）在同一事务内先按规范键 `(account_id, strategy_id)` 取得事务级 advisory 门（`pg_advisory_xact_lock(hashtextextended('tradepulse:execution-bucket:v1:<accountId>:<strategyId>', 0))`），门后重读权威预算输入并持有到事务提交/回滚；第 24 轮“写者补 `strategy_allocations FOR UPDATE`、issue/consume 桶行 `FOR SHARE`”方案已撤销（§19.2 仅作历史记录）。

### 4.4 第 23 轮 V70 迁移、提交阶段与人工处置状态机（F-37）

`V70__real_execution_submit_phase_manual_review.sql`（不改历史迁移）：

- `ck_osi_state` 增加 `MANUAL_REVIEW`（完整集合：`PENDING, SENDING, UNKNOWN, OPEN, PARTIAL, FILLED, CANCELED, REJECTED, CANCEL_PENDING, CANCEL_SENDING, BOOKING_HELD, MANUAL_REVIEW`）。
- `order_submit_intents` 新增 `submit_prepared_at TIMESTAMPTZ`（本地准备提交时间：订单/意图已完成发送前准备，尚未证明已开始外部 POST）与 `submit_started_at TIMESTAMPTZ`（开始外部 POST 的持久标记：非空表示交易所可能已受理）。
- 兼容回填（旧代码未持久化外部提交标记）：旧 `UNKNOWN` 行以及订单状态非 `NEW` 的旧 `SENDING` 行，`submit_prepared_at` 与 `submit_started_at` 均回填为 `COALESCE(last_submitted_at, updated_at)`，视为已开始外部提交（保持「永不重发、只读恢复」）；旧 `SENDING` 且订单仍为 `NEW`（F-32 可证明未发送路径）保留两列 `NULL`。不修改其它表或历史数据。

#### 4.4.1 状态语义与 orders 映射

- `PENDING`：未授权、未发送；仅可被准入签发/消费与本地上报。
- `SENDING` 且 `submit_started_at IS NULL`：区分两种路径。
  - 新路径 `submit_prepared_at` 非空：仅本地已准备，外部 POST 尚未开始；恢复在准备时间满 60 秒后以 `reject_prepared_sending_intent` 本地 CAS 为 `REJECTED`、`last_reason=SUBMIT_NOT_STARTED`（订单同步 `REJECTED`），零外部写；发送方 `mark_submit_started` 与恢复的 `reject_prepared_sending_intent` 在同一意图行上条件互斥（仅 `state='SENDING' AND venue_order_id IS NULL` 可推进）。
  - 旧路径 `submit_prepared_at IS NULL` 且 `submit_started_at IS NULL`（兼容旧代码）：沿用既有 60 秒超时 → `UNKNOWN` / `SENDING_TIMEOUT`。
  - 兼容回填或旧数据 `submit_started_at` 非空：视为已开始外部提交，60 秒超时 → `UNKNOWN` / `SENDING_TIMEOUT`，不本地拒绝、永不自动重发。
- `UNKNOWN` 且 `submit_started_at` 非空：外部 POST 可能已开始（交易所可能已受理），**永不自动重发**；仅按 `list_pending → list_fills(begin=created_at) → list_history` 只读恢复；读失败只退避并保存游标，不改状态；超过人工处置期限转 `MANUAL_REVIEW`。
- `MANUAL_REVIEW`：`UNKNOWN` 超过 `TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC`（默认 3600 秒）仍无法判定的确定性人工终态。
  - 自动对账不再带出/扫描/推进（`list_reconcile_intents` 不含该状态，`_reconcile_one` 遇到直接返回 false）；`process_real_order` 遇到时仅允许订单 `NEW→SUBMITTED` 条件推进后跳过，绝不覆盖订单终态。
  - 参与 D3（`db.real_intent_conflict` 的状态集合含 `MANUAL_REVIEW`）、准入/签发/consume 的 `UNKNOWN_ORDER_PENDING` 状态集合（`SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW`），以及停用并平仓阻挡（`TradeTaskService` 的 `UNKNOWN_INTENT_STATES` 含 `MANUAL_REVIEW`：`closePositions=true` 返回 409 `UNKNOWN_ORDER_PENDING`；`closePositions=false` 停用时状态不动并撤销令牌）。
  - `orders.status` 映射为 `SUBMITTED`（`_ORDER_STATUS_BY_INTENT`）；转入时条件 `mark_submitted`（仅 `NEW→SUBMITTED`），不覆盖既有 `FILLED/REJECTED/CANCELED`。
- 第 23 轮新增原因码（写入意图 `last_reason`，需要时同时写订单 `reject_reason`；Web 标签已同步）：`SUBMIT_IN_FLIGHT`（正在确认外部提交结果，`mark_submit_started` 写入）、`SUBMIT_NOT_STARTED`（未开始外部提交，已本地拒绝）、`SUBMIT_UNCERTAIN_MANUAL_REVIEW`（提交结果不明，转人工处置）、`MANUAL_REVIEW_NOT_SUBMITTED`（人工确认未提交）。

#### 4.4.2 两阶段提交顺序与故障点收敛矩阵

发送顺序（`real_execution.process_real_order`）：

1. 认领事务内依次 `mark_submitted`（orders `NEW→SUBMITTED`）与 `mark_submit_prepared`（意图 `SENDING` 且未准备/未开始 → 写 `submit_prepared_at`），同一事务提交；任一影响 0 行即回滚且零外部 POST。
2. 独立事务 `mark_submit_started`：唯一 CAS `SENDING（已准备）→ UNKNOWN`，写 `submit_started_at=NOW()`、`last_reason=SUBMIT_IN_FLIGHT`、`last_detail='external POST about to start; never resend'`，提交。
3. 仅第 2 步影响 1 行后才发起唯一一次 `place_order` POST。
4. 结果落库 `_persist_place_result` 全部要求 `expected_state='UNKNOWN'`：Accepted→`OPEN`（绑定 ordId；若 ordId 与其它意图唯一冲突→回滚后仅执行 `UNKNOWN → BOOKING_HELD` 条件 CAS、`last_reason=VENUE_ORDER_ID_CONFLICT`，若并发已推进为 `MANUAL_REVIEW`/`REJECTED`/已绑定 `OPEN` 等则 0 行命中、回滚返回失败，不覆盖人工终态/绑定/原因）、Rejected→`REJECTED`、Unknown→保持 `UNKNOWN` 并记录原始回执；若意图已不是 `UNKNOWN`（恢复已推进）则回滚忽略，不覆盖、不重复绑定。所有 `BOOKING_HELD` 写入（含唯一冲突 fallback 与成交入账异常路径）均遵循 §20.2 的允许来源状态条件 CAS 与不覆盖原则。

| 故障点 | 持久状态 | 恢复与收敛 | 外部 POST / 成交 |
| --- | --- | --- | --- |
| `mark_submit_started` 前崩溃（prepared 后） | 订单 `SUBMITTED`；意图 `SENDING` + `submit_prepared_at`，`submit_started_at=NULL` | 未满 60 秒保持且零请求；满 60 秒恢复 CAS `REJECTED/SUBMIT_NOT_STARTED`，订单 `REJECTED`；若发送方仍存活则 `mark_submit_started` 与恢复 CAS 在意图行互斥，只有一方成功 | POST 0 或 1，永不重复 |
| `mark_submit_started` 后、POST 前崩溃 | 订单 `SUBMITTED`；意图 `UNKNOWN` + `submit_started_at`，`SUBMIT_IN_FLIGHT` | 只读扫描无匹配 → 退避至期限 → `MANUAL_REVIEW`；人工核实后 `not_submitted` 或 `bind` 闭环 | POST 0/1，无永久 UNKNOWN |
| POST 超时且交易所已受理 | 意图 `UNKNOWN` + `submit_started_at` | 只读恢复在 pending/fills/history 找到 `clOrdId` 并绑定 `ordId` → `OPEN`，后续同步成交/终态；迟到结果仅在仍 `UNKNOWN` 时落库 | POST 1；成交按唯一 `tradeId` 至多入账一次 |
| POST 断连且交易所未受理 | 意图 `UNKNOWN` + `submit_started_at` | 三接口只读扫描无匹配，按 5/15/60/300/900/3600 秒退避；期限到 → `MANUAL_REVIEW`，人工确认未提交后 `REJECTED` | POST 1 且零受理，不自动重发 |
| 收到 Accepted、落库前崩溃 | 意图 `UNKNOWN` + `submit_started_at`，未绑定 ordId | 重启后只读扫描绑定 `ordId→OPEN`，成交同步至 `FILLED` | POST 1；成交不重复 |
| 收到 Accepted、落库后崩溃 | 意图 `OPEN`，已绑定 ordId；订单 `SUBMITTED` | 重启走 `OPEN` 同步成交；无重复 POST/入账 | POST 1；成交不重复 |
| Rejected/Unknown 结果落库竞争失败 | 意图已被恢复推进（非 `UNKNOWN`） | 回滚忽略迟到 Accepted/Rejected/Unknown，不覆盖恢复结果 | POST 1；不重复 |

补充：若 Java consume 已成功（意图 `SENDING`）但 prepared 前崩溃，订单仍为 `NEW`；认领路径发现 `SENDING + 订单 NEW` 时以 `PERMIT_CONSUMED_NOT_SENT` 本地原子收敛订单与意图为 `REJECTED`，零外部写（见 §18.6）。任何普通崩溃/超时/丢响应路径均不会留下永久 `UNKNOWN`，也不会自动重发或重复外部提交。

唯一约束冲突 fallback（F-39，第 24 轮）：`_bind_venue_order`（对账/恢复绑定 `venue_order_id` 时）捕获唯一约束冲突（`UniqueViolation`）并回滚后，仅执行 `UNKNOWN → BOOKING_HELD` 条件 CAS（`expected_state='UNKNOWN'`）；正常路径意图仍为 `UNKNOWN` 时置 `BOOKING_HELD`、`last_reason=VENUE_ORDER_ID_CONFLICT`；若并发已将意图推进为 `MANUAL_REVIEW`/`REJECTED`/已绑定 `OPEN` 等（0 行命中），回滚返回失败，绝不覆盖人工终态、既有绑定或原因。`_persist_place_result` 的 Accepted 唯一冲突分支同此语义（见 §19.3）。第 25 轮 F-40 将条件 CAS 原则扩展到全部 `BOOKING_HELD` 写入（排除 `MANUAL_REVIEW`/`BOOKING_HELD`/`FILLED`/`CANCELED`/`REJECTED` 等人工终态/已绑定结果，0 行回滚且不覆盖），见 §20.2。

#### 4.4.3 人工处置 `resolve_manual_review_intent` 契约（零外部写）

Python 执行器公开函数（不是新增 REST 接口；运维/受控脚本通过 Python 调用）：

`resolve_manual_review_intent(conn, intent_id, *, decision, venue_order_id=None, detail=None, http_client=None) -> str`

- 入口先解析规范桶键并取得资金桶串行门（§20.1；门先于首个业务行锁，同键幂等、多键升序、持门到提交/回滚），门内以 `FOR UPDATE` 重新读取意图；bind 的外部只读查单在取得门/行锁之前完成（门内不做 HTTP），门内只做本地重读、身份/状态复核与 CAS 写库。不支持的 decision、意图不存在、状态不是 `MANUAL_REVIEW`、绑定/未成交前置条件不满足 → 回滚并抛 `ValueError`（状态不变、零外部写）。
- `decision="not_submitted"`：要求 `venue_order_id IS NULL` 且 `filled_contracts == 0`（否则 `ValueError`）；门内 CAS `MANUAL_REVIEW → REJECTED`（`last_reason=MANUAL_REVIEW_NOT_SUBMITTED`，写 `detail`）影响 1 行，订单置 `REJECTED`（`reject_reason=MANUAL_REVIEW_NOT_SUBMITTED`），提交；返回 `"REJECTED"`。并发 CAS 影响 0 行或取门超时/失败抛 `RuntimeError` 且回滚。
- `decision="bind"`：要求非空 `venue_order_id`（否则 `ValueError`）；先在门外解析意图/凭据并调用只读 `get_order(instId, ordId)`。无可用凭据、读失败、交易所不存在该单、`ordId` 回显不一致、或订单身份不匹配（`clOrdId`、`instId`、`side/posSide`、`ordType`、`sz`）→ 回滚抛 `RuntimeError`（此时尚未取得门/未改本地状态）。取得门并在门内重读意图后复核状态仍为 `MANUAL_REVIEW` 且身份一致，再 CAS `MANUAL_REVIEW → OPEN` 并绑定 `venue_order_id`、`raw_last_response=交易所订单行`（清空 `last_reason/last_detail`），同时写订单 `venue_order_id`/`venue` 并条件推进 `NEW→SUBMITTED`；并发 CAS 影响 0 行、取门超时或唯一约束冲突 → 回滚抛 `RuntimeError`（人工路径不触发 `_bind_venue_order` 的 `UNKNOWN→BOOKING_HELD` fallback，不覆盖人工终态/绑定/原因）；成功返回 `"OPEN"`，后续由正常对账吸收成交。
- 两条路径均零外部写（bind 只发只读查单）；任何异常均回滚且不改变状态。

#### 4.4.4 人工处置证据、期限与环境变量

- 转入 `MANUAL_REVIEW` 时写 `last_reason=SUBMIT_UNCERTAIN_MANUAL_REVIEW`、`last_detail='UNKNOWN not resolved within <threshold>s (base=<iso>); manual review required'`；`raw_last_response` 保留既有原始字段（移除 `unknown_scan`/`unknown_next_retry_at`）并新增 `manual_review` 字段：

```json
{
  "reason": "SUBMIT_UNCERTAIN",
  "clOrdId": "TP000000000000000000",
  "instId": "BTC-USDT-SWAP",
  "submit_started_at": "2026-12-20T12:00:00.000Z",
  "last_submitted_at": "2026-12-20T12:00:00.000Z",
  "created_at": "2026-12-20T11:59:59.000Z",
  "send_attempts": 1,
  "unknown_scan": {
    "stage": "fills", "pending_index": 1, "windows": [[1766200000000, 1766200000500]],
    "history": {"after": null, "pages": 0},
    "rows_scanned": 5, "read_failures": 1, "last_read_failure": "TIMEOUT"
  },
  "exchange_match_found": false,
  "next_actions": [
    "verify_exchange_order_by_cl_ord_id",
    "resolve_manual_review_intent(decision='not_submitted')",
    "resolve_manual_review_intent(decision='bind', venue_order_id=...)"
  ]
}
```

（以上为测试/占位值，不含任何凭据或真实交易所访问。）

- 环境变量 `TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC`：默认 `3600` 秒；空/非数字/非有限/`<=0` 回退默认值。期限基准时间按 `submit_started_at → last_submitted_at → created_at` 顺序取第一个可解析 UTC 时间；`now - base >= threshold` 即到期。期限检查在 `_recover_unknown` 最前面执行，**先于**退避门（`unknown_next_retry_at`）与只读扫描：即使持续读失败或退避未到期也转人工终态。`raw_last_response` 不出现在提交意图列表 REST 响应中（见 API §5），仅内部对账/人工处置使用。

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
| 9 | `UNKNOWN_ORDER_PENDING` | 仅开仓：本交易存在 SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW 意图 |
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
- 准入与写入均在同一事务、同一资金桶串行门内完成（§20.1）：真实订单入口先按 §20.1 规范键规则取得事务级 advisory 门（始终同时纳入任务身份/回退键 `(task.accountId, task.strategyId)` 与全部显式 `allocationId`（订单/任务）对应桶键，有效桶与身份桶不同时按全序同时取门；显式 allocation 行不存在或账户归属不一致按既有准入规则拒绝，无桶行同样用规范键、不建桶），门先于最终评估和任何业务行锁；门后 flush/clear 并重新解析键集合校验未出现未持新键，再重新读取任务/归属/桶 `allocated_amount`/桶状态/REAL 持仓 `margin`/非终态 OPEN 意图 `est_margin` 等权威输入并执行订单口径准入，不得复用门前 `AdmissionResult.snapshot()`、旧候选或缓存实体，也不得以 `strategy_allocations` 行锁替代门。准入通过后在同一事务、同一门内落库订单并创建 `OrderSubmitIntent`（状态 `PENDING`，`client_order_id = "TP" + pad9(base36(nowMs)) + pad9(base36(order.id))`，`contracts` 按 §5 计算，`spec_json` 为规格快照，`ref_price` 为最新收盘价，`est_margin` 为估算初始保证金，`limit_price` 仅限价单有值），持门到提交/回滚；重复调用按 `orders.client_order_id` 幂等返回既有订单，创建意图前另按 `order_id` 防重复。
- 准入失败抛 422：`ErrorCode.VALIDATION_ERROR`，`message="REAL_ADMISSION_FAILED: <code>"`，`messageZh` 用该检查的 `messageZh`；订单与意图均不落库、零交易所写请求。非 REAL 交易订单路径逐字节不变（含 LIVE 账户直接下单与旧影子行为）。
- `SignalPlanPoller.handleSignal`：LIVE 上下文且交易为 REAL 时不再写 `LIVE_NOT_SUPPORTED` 影子；计划生成前先跑资格口径准入，失败则 `savePlanRejectedShadow(..., "REAL_ADMISSION:" + code)` 并返回（不建计划、不建订单）；通过后走与 PAPER 相同的计划推导与数量计算，新建计划并进入现有 `dispatch → autoExecute`，自动执行产生的订单再经上述钩子做订单口径复核。影子交易（NULL/SHADOW）保持现有 `LIVE_NOT_SUPPORTED` 行为。

## 9. D3 与停用语义

`disable(principal, publicId, closePositions)` 对 REAL 交易的额外处理（实现位置 `com.tradepulse.trade.service.TradeTaskService#disable`，同时平仓经 `PaperPositionService#closePositionShare` 回到订单钩子）：

- 本交易 `PENDING` 意图：本地取消（`orders.status=CANCELLED`、`state=CANCELED`、`last_reason=TASK_DISABLED`），零外写。
- 本交易 `OPEN/PARTIAL`（挂单中）意图：只有部署开关开且连接可用时才置 `CANCEL_PENDING`+`cancel_requested_at`（由 Python 发一次撤单）；否则保持原状并在交易日志写明「真实撤单未开启，挂单仍在交易所」。
- `SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW`：状态不动（由对账恢复/人工处置），日志写明已撤销令牌。
- `closePositions=true`：先于其它校验统计本交易 `OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING` 意图，数量 > 0 → 抛 409 `RESTING_ORDER_PENDING`（`messageZh`：「本交易仍有 N 笔挂单或撤单处理中的真实执行订单，请先停用（不勾平仓）并等待撤单确认后再平仓（RESTING_ORDER_PENDING）」），整体不生效；若本交易存在 SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW 意图 → 抛 409 `UNKNOWN_ORDER_PENDING`；对每个本交易 REAL 持仓行，读交易所持仓，要求 `instId/posSide` 存在且张数与本地持仓张数完全一致，否则 409 `VENUE_POSITION_MISMATCH`（不自动全平）；通过后为每行创建市价平仓单 + 意图（`position_effect=CLOSE`，张数=本地张数），由 Python 执行。校验失败时 disable 整体不生效（保持现有「先校验再变更」语义）。
- 不得撤销其它交易或来源不明的订单；不调用任何全局撤单接口。

D3（「仅本交易」）延续第 19 轮口径：同账户同合约存在其它交易非终态意图/REAL 持仓、本交易存在未知订单、交易所持仓/挂单无法逐笔归属到本交易时，仅阻止新开仓；不自动平仓、不撤销来源不明订单。停用并平仓时，本交易仍挂着或撤单尚未确认的订单（`OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING`）一律 409 `RESTING_ORDER_PENDING` 拒绝，避免挂单成交后仓位变大而平仓数量不足；`closePositions=false` 的停用语义不变。

## 10. 永续账务口径与数值例子

每笔交易所成交（`tradeId` 去重）一个事务：先按 §20.1 规范键规则解析规范桶键（始终同时纳入任务身份/回退键 `(task.accountId, task.strategyId)` 与全部显式 `allocationId` 对应桶键，有效桶与身份桶不同时按全序同时取门；显式桶行缺失/账户归属不一致失败关闭；无桶行同样用该规范键、不建桶；无任务归属且无显式 allocation 的非贡献行按既有 D3 口径不计入桶，不猜键）并取得事务级资金桶串行门，门后重新读取归属/任务/桶与最新已提交持仓/意图事实，再按 `intents → accounts → orders → positions` 顺序锁定并重算（门内不再以 `strategy_allocations` 行 `FOR UPDATE` 作为门；第 24 轮旧锁序已撤销，§19.2 仅作历史记录），持有门到提交/回滚。再 `INSERT INTO fills (…, venue, venue_trade_id …) VALUES … ON CONFLICT (venue, venue_trade_id) WHERE venue_trade_id IS NOT NULL DO NOTHING`；影响 0 行 = 重复推送，直接回滚跳过，不重复记账。入账前校验：`feeCcy == "USDT"`、`fillSz` 为整数张且 ≤ 剩余未成交张数、`clOrdId/ordId` 与意图一致、方向与意图一致；不满足 → 回滚该笔，`BOOKING_HELD` 写入仅按 §20.2 允许来源状态条件 CAS，保留原始回执到 `raw_last_response`，`last_detail` 写原因，不静默算错。

记账规则（`base = contracts × ctVal`；`L` = 意图杠杆；`f` = 该笔手续费；全部 Decimal）：

- 开仓（OPEN，多或空）：`notional = base × px`；`marginAdd = notional / L`；持仓 `qty += base`，`avg = (qty_old×avg_old + base×px)/(qty_old+base)`，`margin += marginAdd`；`accounts.cash -= (marginAdd + f)`；`realized_pnl = 0`；`orders.margin`（OPEN 时）累加 `marginAdd`。
- 平仓（CLOSE）：`closedQty = min(base, 持仓 qty)`；`marginRelease = 持仓.margin × closedQty / 持仓.qty`；多头 `pnl = (px − avg) × closedQty`，空头 `pnl = (avg − px) × closedQty`；`accounts.cash += marginRelease + pnl − f`；持仓 `qty -= closedQty`、`margin -= marginRelease`；`qty == 0` 删除持仓行。
- 持仓行键沿用 V66 五键 `(account_id, instrument_id=行情标的, allocation_id, direction, trade_task_id)`，带 `leverage`；`trade_task_id` 非空时沿用 `_require_trade_scope_schema` 约定。
- `fills` 行：`quantity=base, price=px, fee=f, fee_ccy, contracts, realized_pnl, direction, position_effect, leverage, venue='DEEPCOIN', venue_trade_id=tradeId`。
- 意图累计：`filled_contracts += contracts`；`avg_fill_px = Σ(contracts×px)/filled_contracts`；`fee_total += f`；`fee_ccy='USDT'`；`realized_pnl` 仅平仓累加。
- 订单终态只在 §12 对账判定时写（`orders.status` 与 `reject_reason`），成交入账不改订单状态；`MANUAL_REVIEW` 对应 `orders.status=SUBMITTED`（§4.4）。UNKNOWN 恢复扫描的唯一成交计量见 §12/§16.3（F-35）。AC-7 仍未验证，真实开关默认关闭；本轮证据均为 B 自验，不代表可上线或 A 独立验证。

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
| `POST /internal/v1/execution/admission` | `X-Internal-Token`（常量时间比较；未配置令牌时 404） | 请求 `{"orderId": <orders.id>}`；响应 `{allowed, checks, snapshot, authorization}`；订单不存在 404、非 REAL 订单 422。阶段 A 可提前拒绝，阶段 B 取得资金桶串行门后在门内重放重评并签发，签发与决定同事务同门 |
| `POST /internal/v1/execution/admission/consume` | `X-Internal-Token`（同上） | 请求 `{"orderId", "token"}`；Java 先取得资金桶串行门，门后按固定锁序重算 gate v3、逐段复核并做 `PENDING→SENDING` CAS（与决定同事务同门）；响应 `{allowed}` 或 `{allowed:false, code, messageZh}`；取门/行锁超时返回可重试 BUSY 且事务回滚无副作用 |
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
- 提交路径 `real_execution.py`：加载意图（缺失 → `INTENT_MISSING` 零外写）→ 意图非 PENDING：`SENDING` 且订单仍 `NEW` 时本地原子收敛 `REJECTED/PERMIT_CONSUMED_NOT_SENT`（零外写，取门后条件 CAS，见 §20.1）；`MANUAL_REVIEW` 仅条件推进订单 `NEW→SUBMITTED` 后跳过；其它只修正 `orders.status` 不发送 → 调 Java 准入（阶段 A 评估可提前拒绝；失败/超时/非 200 → 不允许，意图 REJECTED，零外写）→ Python 本地守卫（开关/回环或 ALLOW_MAINNET、连接/路由/交易状态、D3/平仓归属、张数复核；不对门禁表加行锁）→ 调 Java `POST /internal/v1/execution/admission/consume`（Java 先取得资金桶串行门，门后按固定锁序重算 gate v3、逐段复核并 CAS `PENDING→SENDING`，签发/消费与决定同事务同门；`allowed=false` 零外写；`ADMISSION_CONSUME_BUSY` 回滚等重试；`ADMISSION_CONSUME_UNAVAILABLE` 先原子拒绝，仅在意图仍为自己令牌的已消费 SENDING 时同认领继续发送，否则回滚不发送，详见 §18.6）→ 发送前复核许可有效期（过期本地收敛 `REJECTED/ADMISSION_PERMIT_EXPIRED`，零外写）→ **两阶段持久化**（同事务 `orders NEW→SUBMITTED` + `submit_prepared_at` 提交 → 独立事务 CAS `SENDING（已准备）→ UNKNOWN` + `submit_started_at`、`SUBMIT_IN_FLIGHT` 提交）→ 仅 CAS 成功才发唯一一次 `place_order`；结果仅在意图仍为 `UNKNOWN` 时落库（Accepted→`OPEN` 绑定 ordId、Rejected→`REJECTED`、Unknown 保留原始回执）。两阶段顺序、故障点收敛矩阵与人工处置契约见 §4.4；`SENDING/UNKNOWN/MANUAL_REVIEW` 永不重发。
- 对账 `reconcile_real_intents(conn)`：`SENDING` 区分两种含义——新路径 `submit_prepared_at` 非空且 `submit_started_at` 为空时，准备满 60 秒由 `reject_prepared_sending_intent` 本地 CAS 收敛 `REJECTED/SUBMIT_NOT_STARTED`（订单同步 `REJECTED`），未满 60 秒保持且零请求，与发送方 `mark_submit_started` 在意图行条件互斥；旧版/已开始 `SENDING`（含兼容回填 `submit_started_at`）保持 60 秒超时 → `UNKNOWN/SENDING_TIMEOUT`。`UNKNOWN` 通过未成交列表/成交明细/历史订单按 `clOrdId` 恢复并绑定 `ordId`，三接口都未找到保持 `UNKNOWN` 并按 5/15/60/300/900/3600 秒退避；超过 `TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC`（默认 3600 秒，非法/<=0 回退默认；基准 `submit_started_at→last_submitted_at→created_at`；检查先于退避/扫描）转确定性人工终态 `MANUAL_REVIEW`（不再自动处理，须 `resolve_manual_review_intent`，见 §4.4）；`MANUAL_REVIEW` 不参与自动对账。`OPEN/PARTIAL` 按 `orderByID` 与成交明细更新状态并入账（`db.apply_perp_fill` 入账前按 §20.1 先取规范资金桶串行门、门后重读归属与持仓/保证金后写入；终态/恢复/撤单等改变桶贡献或映射的写入同样先门后写，外部只读查询在门外完成）；`FILLED/CANCELED` 先入账再置终态，未识别状态不改状态记 `UNRECOGNIZED_STATE`；`CANCEL_PENDING` 仅在开关允许且已有 `ordId` 时 CAS 为 `CANCEL_SENDING` 后发唯一一次撤单；读失败本轮跳过/退避、不改状态。
- `UNKNOWN` 只读扫描（F-35/F-38，详见 §16.3/§19.1）：`list_pending` 按 `index` 翻页、`list_fills` 按 `[created_at, 首次超时时刻]` 时间窗二分、`list_history` 按 `after` 游标分页；`unknown_scan.scan_version=2`，满页父窗只拆分不再计数，叶子窗口按 `tradeId` 去重（缺 `tradeId` 用确定性行键）累计唯一成交，超过 `MAX_FILL_ROWS` 仍 fail-closed；旧版 scan 读取时清零 `rows_scanned` 并保留游标/窗口续扫。`GET /deepcoin/trade/orders-history`（客户端 `deepcoin.history_page(inst_id, after)`）的 `after` 是上一页最后一条 `ordId`，接口按 **`ordId` 倒序**返回，不能用页内或跨页 `cTime` 推定下一页安全/不会含目标；第 24 轮 F-38 已删除 `cTime` 提前停止，history 满页一律沿 `after` 持久化游标继续请求下一页，直到非满页（含空页）正常结束、或达到 `MAX_HISTORY_PAGES`/单轮页预算（保存 `history_after/history_pages` 续扫）；`next_after` 缺失或与当前 `after` 相同（无进展）转 `PAGINATION_INCOMPLETE` 读失败并退避；`cTime` 缺失/0/负数/非数字/布尔/乱序/时钟偏差均不影响翻页决策（不是停止条件）。每轮受 `limit`、单意图页预算（默认 4 页）与时间预算（默认 10 秒）约束。延迟实测（B 自验确定性慢客户端单次测量，非生产 SLO；第 23 轮旧行为口径，第 24 轮取消 cTime 提前停止后未重新测量）：单测 `0.0967s/4 请求`、真实隔离 PostgreSQL 集成 `0.0909s/4 请求`、`limit=4` 满轮 `0.3297s/16 请求`；持续 `ReadFailed` 退避 `5/15/60/300/900/3600s`，`TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC` 期限检查先于退避/扫描并优先转人工。
- 唯一冲突 fallback（F-39，第 24 轮，详见 §19.3）：`_bind_venue_order` 捕获唯一约束冲突并回滚后，仅执行 `UNKNOWN → BOOKING_HELD` 条件 CAS（`expected_state='UNKNOWN'`）；意图仍 `UNKNOWN` 时置 `BOOKING_HELD`、`last_reason=VENUE_ORDER_ID_CONFLICT`；若并发已推进为 `MANUAL_REVIEW`/`REJECTED`/已绑定 `OPEN` 等（0 行命中），回滚返回失败，不覆盖人工终态/绑定/原因。第 25 轮 F-40 进一步要求全部 `BOOKING_HELD` 写入均为明确允许来源状态的条件 CAS，见 §20.2。
- 人工处置 `resolve_manual_review_intent(conn, intent_id, *, decision, venue_order_id=None, detail=None, http_client=None)`：公开 Python 函数（非 REST 接口），`not_submitted → "REJECTED"` 或 `bind → "OPEN"`，零外部写；入口先解析规范桶键并取得资金桶串行门（§20.1；门先于首个业务行锁），bind 的只读 `get_order` 在门外完成，门内重读意图并复核状态/身份后 CAS。参数/状态/绑定前置不满足抛 `ValueError`，读失败/交易所无单/身份不匹配/并发 CAS/唯一冲突/取门失败抛 `RuntimeError`（人工 bind 路径不触发 `_bind_venue_order` 的 `UNKNOWN→BOOKING_HELD` fallback），异常均回滚不改状态。证据 JSON（`raw_last_response.manual_review`）与细节见 §4.4.3/§4.4.4。
- 重启后 `NEW + PENDING` 可被重新认领并按提交路径发送（此前必然未发）；`SUBMITTED` 只走对账；`SENDING/UNKNOWN/MANUAL_REVIEW` 永不重发（prepared SENDING 只做本地收敛或由发送方 CAS 转 UNKNOWN）。旧影子/现货路径不回归：`list_submitted_live_orders` 排除 `venue='DEEPCOIN'`，Binance/OKX 用户流不处理 DEEPCOIN 订单，PAPER 强平扫描排除 REAL 持仓。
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
- `V70__real_execution_submit_phase_manual_review.sql`（第 23 轮）：`ck_osi_state` 增加 `MANUAL_REVIEW`，新增 `submit_prepared_at`/`submit_started_at` 并按 §4.4 回填旧 `UNKNOWN` 与非 `NEW` 订单的旧 `SENDING`；不改历史迁移。回滚需先人工处置全部 `MANUAL_REVIEW` 与在途 `SENDING/UNKNOWN` 意图，再删除新列并恢复旧状态约束（人工按部署流程执行）。
- 部署升级时必须在 Flyway 迁移之后以有 `CREATEROLE` 权限账号重跑 `tradepulse-bootstrap/scripts/create_runtime_executor_role.sql`（幂等）：R20 新增 `trade_tasks` SELECT、`order_submit_intents` SELECT/UPDATE 与 `order_submit_intents_id_seq` USAGE/SELECT、`risk_states` SELECT；否则 `runtime_executor` 无法锁行/推进意图，也无法读取路由与账户风控状态。第 25 轮 F-34 改为事务级 advisory 资金桶串行门（§20.1），不再以 `strategy_allocations` 目标桶行 `FOR UPDATE` 作为门。角色脚本最终仅保留 `strategy_allocations` 的 `SELECT` 权限，用于读取显式 `allocation_id` 对应桶行的 `(account_id, strategy_id)` 规范桶键；不授予 `UPDATE`，第 24 轮因桶行 `FOR UPDATE` 临时授予的 `UPDATE` 已撤销。`risk_limits`/`execution_modes` 仍不授予任何权限；不新增 Flyway 迁移。`create_runtime_sandbox_role.sql` 无需变更（runner 不读写这些新表）。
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
- **第 23 轮验证边界**：AC-7 保持 `UNVERIFIED`，真实提交总开关默认关闭；Java/Python/Web 单测、隔离 PostgreSQL 与回环假服务证据均为 B 自验，不构成 A 独立验证，不声明可上线或真实成交；未访问真实交易所/测试网，未使用真实凭据或真实资金。

## 16. 第 21 轮评审补缺（F-22/F-23/F-24/F-25/F-26/F-28）

### 16.1 迁移 V69 与短期授权（F-26/F-22）

> 本节记录第 21 轮时点的 gate v2 契约；第 22 轮已升为 gate v3（§17），第 23 轮更新了 `executionMode` 形状、锁序与 `MANUAL_REVIEW` 状态集合（§18、§4.4）。**第 25 轮起资金桶串行门取代历史桶行 `FOR SHARE`/`FOR UPDATE` 锁序（§20.1）；下文涉及 `strategy_allocations` 行锁作为桶门及旧锁序的描述均为历史记录，不再生效。**

- `V69__real_execution_admission_permit.sql` 只对 `order_submit_intents` 新增列：`admission_token VARCHAR(64)`、`admission_issued_at`、`admission_expires_at`、`admission_consumed_at`、`admission_revoked_at TIMESTAMPTZ`、`admission_revoked_reason VARCHAR(64)`、`admission_snapshot JSONB`；不改历史迁移。
- 内部准入（`POST /internal/v1/execution/admission`）在 `allowed=true` 时由 `RealExecutionPermitService` 在同一事务内 `findByOrderIdForUpdate(orderId)` 锁定意图行并签发授权：缺失→`INTENT_MISSING`、非 `PENDING`→`INTENT_NOT_PENDING`、缺风控快照/上下文→`ADMISSION_CONTEXT_MISSING`；成功则 token=`UUID` 去连字符大写（32 位 hex）、`issuedAt=now`、`expiresAt=now+30s`，完整 gate v2 JSON 落库到 `admission_snapshot`，清空 `admission_consumed_at/admission_revoked_at/admission_revoked_reason`。重复调用覆盖 token，旧 token 失效。
- gate v2 顶层固定键：`version=2, taskId, userId, accountId, connectionId, subscriptionId, strategyId, allocationId, instrumentId, interval, amount, issuedAtMicros, expiresAtMicros, task, account, connection, subscription, strategy, riskState, riskLimits, allocation, bucket, executionMode, price, localPositions, occupancy, exchange`；**全部删除 `updatedAtMicros` 及其它无业务语义时间戳**，按语义字段精确比较：
  - `task` 含 `id,userId,accountId,strategyId,subscriptionId,instrumentId,interval,amount,executionMode,enabled,suspendedReason,archived,executionChannel,executionConnectionId,allocationId,origin,sharedBucket,riskPct,maxNotionalPerOrder,maxAutoOrdersPerDay`（排除 `public_id/name/notes/created_at/updated_at` 与计划时间列）；`account` 仅 `id,status,mode,assetClass`（不含本地 cash）；`connection` 含 `id,userId,accountId,venue,network,status,statusReason,lastVerifiedAtMicros`；`subscription`=`id,status,executionJson`；`strategy`=`id,userId,status,assetClass`。
  - `riskState` 为 `null` 或 `{killTriggeredAtMicros,cooldownUntilMicros}`；`riskLimits` 为 `SYSTEM` + 本用户 `USER` + 本账户 `ACCOUNT` 适用集合，每项 `{scope,ownerId,values}`；因 `risk_limits` 头只有 `scope/owner_id/updated_at`，数值实际在 `risk_limit_items`，`values` 按 `limit_key` 收录全部 `{lowValue,mediumValue,highValue,action}`（即使不改头 `updated_at`，数值变化也能发现）。`allocation` 含 `id,status,allocatedAmount,riskPct,maxPositionNotional,values`（`values` 为 `publicId,userId,accountId,strategyId,origin`）；`bucket` 含 `allocationId,allocatedAmount,status,usedMargin`（同 `allocation_id` 下非终态 `OPEN` 意图、不含本意图的 `est_margin` 合计）；`executionMode` 含 `mode,maxNotionalPerOrder,maxAutoOrdersPerDay,acknowledgedRisk,values`（`values` 为 `id,accountId,strategyId,instrumentId`；**第 23 轮已改为 `{effective,chain}`，见 §18.2，以下为第 21 轮时点描述**）。
  - `price` 取 `findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc`（`instrumentId,interval,openTimeMicros,close`）；`localPositions` 仅本交易 `quantity>0` 持仓（`id,direction,quantity`，id 升序）；`occupancy` 含 `otherTradePositions`（同账户+市场标的 `quantity>0` 的其它交易持仓，`{tradeTaskId,direction,quantity}`）与 `otherActiveIntents`（同账户+`instId`、非终态、**其它交易**的意图，`{id,tradeTaskId,state,direction,positionEffect}`；本交易自己的其它意图不计入）；`exchange` 来自 F-23 只读快照，Java consume 不重建/不比较，仅 Python 做容忍比较；缺失 `riskState/allocation/executionMode/bucket/price` 等按实际写 `null`。
- **发单前原子复核与 CAS 迁到 Java**：新增 `POST /internal/v1/execution/admission/consume`（`RealExecutionPermitService.consume(orderId, token)`，与准入接口同一 `X-Internal-Token` 鉴权）。Python 本地守卫之后只调用该接口；Java 在固定锁序下重算 gate v2 并逐段精确比较，全部一致才做不可逆 CAS：`state='SENDING'`、`send_attempts+1`、`last_submitted_at=now`、`admission_consumed_at=now`、`updated_at=now`（`WHERE state='PENDING' AND admission_consumed_at IS NULL AND admission_revoked_at IS NULL`），**不修改 `orders` 表、事务内不发起任何交易所 HTTP 请求**；`allowed=true` 后 Python 自行推进 `orders NEW→SUBMITTED` 并发送。
  - 锁等待与可重试 BUSY：consume 事务开始处执行 `SET LOCAL lock_timeout = '3s'`（事务级，随事务结束失效），任何门禁行锁等待最多 3 秒；控制器在事务代理之外捕获 `PessimisticLockingFailureException`（含 `CannotAcquireLockException`，对应 PostgreSQL 55P03 `lock_timeout` / 40P01 `deadlock_detected`）与 `ConcurrencyFailureException`，此时事务已回滚，返回 HTTP 200 `{"allowed":false,"code":"ADMISSION_CONSUME_BUSY","messageZh":"门禁行锁忙，请稍后重试"}`。该码可重试，Python 不得拒绝或取消订单，稍后重试 consume；拒绝时意图仍 `PENDING`、`admission_consumed_at` 为空、零交易所写。其它异常保持 500，由 Python fail-closed。**约束：调用方在 consume 期间不得持有任何门禁表行锁**（旧实现引擎 claim 事务先对 `accounts`/`positions` 行 `FOR UPDATE` 再调 consume，会与 consume 的 `FOR SHARE`/意图行锁形成死锁；Python 侧改为调用 consume 前不持有任何行锁）。
  - 固定锁序（第 21 轮历史记录；桶行锁序已由第 25 轮 §20.1 取代，见本节开头说明）：`trade_tasks FOR SHARE` → 本意图 + `occupancy.otherActiveIntents` + `bucket.usedMargin` 候选意图**合并为一条按 id 升序的 `FOR UPDATE` 语句**（候选 id 先用普通查询确定，加锁后复核集合未变；集合变化时 occupancy 返回 `D3_TRADE_OCCUPIED`、bucket 返回 `BUCKET_BUDGET_EXCEEDED`）→ `accounts` → `exchange_connections` → `strategy_subscriptions` → `strategies` → `risk_states` → `risk_limits`（含 `risk_limit_items`）→ `strategy_allocations` → `execution_modes` → `positions`（本交易 localPositions 行 + occupancy 其它交易持仓行）均 `FOR SHARE`。合并按 id 加锁使同资金桶两笔并发 consume 不会形成“各持本意图等对方意图”的环。
  - 拒绝码（OPEN 全部分段）：`ADMISSION_PERMIT_INVALID` / `ADMISSION_PERMIT_REVOKED` / `ADMISSION_PERMIT_CONSUMED` / `ADMISSION_PERMIT_EXPIRED`（令牌校验：token 等于 `admission_token`、未撤销、未消费、PENDING、未过期）；分段变化：`task`→`TASK_CHANGED`（仅 OPEN 且 enabled 变化→`TASK_DISABLED`，archived 变 true→`TASK_ARCHIVED`）、`account`→`ACCOUNT_FROZEN`、`connection`→`ROUTE_INVALID`、`subscription`→`SUBSCRIPTION_MISMATCH`、`strategy`→`STRATEGY_MISMATCH`、`riskState`→`RISK_KILL_SWITCH`/`RISK_COOLDOWN`/`RISK_STATE_CHANGED`、`riskLimits`→`RISK_LIMIT_CHANGED`、`allocation`→`ALLOCATION_CHANGED`、`bucket`→`BUCKET_BUDGET_EXCEEDED`、`executionMode`→`EXECUTION_MODE_CHANGED`、`price`→`PRICE_CHANGED`、`localPositions`→`LOCAL_POSITION_CHANGED`、`occupancy`→`D3_TRADE_OCCUPIED`。
  - **CLOSE 减仓豁免（按 `intent.position_effect` 区分）**：CLOSE 只比较 `task`、`account`、`connection`、`price`、`localPositions`；跳过 `subscription`、`strategy`、`riskState`、`riskLimits`、`allocation`、`bucket`、`executionMode`、`occupancy`。`task` 比较对 CLOSE 忽略 `enabled` 与 `suspendedReason`（停用/暂停不阻止平仓），`archived` 由 false 变 true 仍返回 `TASK_ARCHIVED`，其它任务字段变化仍返回 `TASK_CHANGED`；`account` 变化→`ACCOUNT_FROZEN`，`connection` 变化→`ROUTE_INVALID`，`price` 变化→`PRICE_CHANGED`，`localPositions` 变化→`LOCAL_POSITION_CHANGED`。因此签发后触发熔断、任务停用、桶超预算或出现其它交易同标的持仓/意图均不阻止 CLOSE 发送，与准入时「平仓只减仓不受限」一致。
  - `bucket` 比较不做 `usedMargin` 精确相等（签发后同桶正常新增意图会使 usedMargin 合法变化）：`allocationId/allocatedAmount/status` 精确相等；`usedMargin` 在锁内重算后校验 `usedMargin + 本意图 est_margin ≤ allocatedAmount`（与准入 `checkBucket` 同口径，排除终态/非 OPEN/本意图），不满足才 `BUCKET_BUDGET_EXCEEDED`。
- **根因与设计原因（角色最小权限原则不变）**：第 21 轮时点 `runtime_executor` 仅对 `trade_tasks`/`risk_states` 有 SELECT，对 `risk_limits`/`strategy_allocations`/`execution_modes` 无任何权限；PostgreSQL 的 `SELECT … FOR SHARE` 需要 UPDATE 权限，因此旧方案由 Python 在 CAS 前 `FOR SHARE` 锁门禁表在生产角色下会 `permission denied`，拒绝所有真实订单（集成测试用超级用户才未暴露）。现把原子复核与 CAS 整体交给拥有门禁表权限的 Java 应用角色，Python 不再对门禁表加 `FOR SHARE` 锁，也不读取 `risk_limits`/`execution_modes`。**第 24 轮 F-34 残余方案及临时授权已撤销（§20.1）**：第 24 轮曾因 `db.apply_perp_fill` 对 `strategy_allocations` 目标桶行 `FOR UPDATE` 而临时为该表补授 `SELECT, UPDATE`；第 25 轮改为事务级 advisory 资金桶串行门后不再依赖桶行锁，该 `UPDATE` 授权已撤销。角色脚本最终仅保留 `strategy_allocations` 的 `SELECT` 权限，用于 Python 解析显式 `allocation_id` 对应桶行的 `(account_id, strategy_id)` 规范桶键；不授予 `UPDATE`。Python 解析规范键并在同一事务内先取门、门后重读核对键未变化再执行桶贡献写入；`risk_limits`/`execution_modes` 仍不授予任何权限，不新增 Flyway 迁移。
- Java 侧停用 `TradeTaskService.disable`（F-22）在持有 `trade_tasks` 行锁后以 `findByTradeTaskIdForUpdate` 锁定本交易全部意图行并复核状态：`PENDING` 本地取消、`OPEN/PARTIAL` 按既有规则置 `CANCEL_PENDING`、`SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW` 状态不动；对所有绑定令牌的意图先写 `admission_revoked_at=now` 与 `admission_revoked_reason=TASK_DISABLED`；不触碰其它交易/来源不明订单。`closePositions=true` 的 `UNKNOWN_ORDER_PENDING` 阻挡集合同样包含 `MANUAL_REVIEW`。`trade_tasks` 行锁使停用与 Java consume 串行：停用先提交则 consume 读到撤销/状态变化返回 `ADMISSION_PERMIT_REVOKED`/`TASK_DISABLED` 且不改库；consume 先提交 SENDING 则停用行锁后读到 SENDING，不再本地取消但仍撤销令牌，条件更新 `WHERE state='PENDING'` 影响 0 行。

### 16.2 F-23 真实风控基准（只使用交易所只读数据）

- `RealRiskSnapshot` 由 `VenueAccess.riskSnapshot()` 单次评估内缓存生成：余额 `getBalances(creds,"SWAP","USDT")` 必须恰好一条 `ccy=USDT`，解析 `equity>0`、`availBal>=0`（缺失/非法/非有限→`VENUE_READ_FAILED`）；持仓 `getPositions(creds,"SWAP",null)` 全部持仓，每行 `instId/pos/posSide` 必填，名义优先 `useMargin×lever`，缺字段回退 `|pos|×ctVal×markPrice`（`ctVal` 取合约规格，`markPrice` 取 `resolvePrice`，拿不到即 fail-closed）；挂单 `listPendingOrders(creds,null)` 全部未成交单，每行 `instId/clOrdId/sz` 必填，价格 `px>0?px:markPrice`，名义 `sz×ctVal×price`。按行情标的反向映射累计 `usedByInstrument`；持仓/挂单总名义分别计入 `totalPositionNotional/totalPendingNotional`；零仓持仓与零名义挂单行不入快照（与 Python 口径一致）。
- `OrderRiskEvaluator.evaluateCoreWithBasis(...)`：`basis != null` 时 `equity/accountEquity` 均取 `basis.equity()`（交易所权益），`usedByLayer/usedByInstrument` 取交易所暴露（全部交易所名义放入 `Layer.UNCLASSIFIED`），不再用 `allocation.allocatedAmount` 或本地 `positionRepository` 覆盖；`riskTracker.observe` 与 `breachDetector.detect` 同样使用交易所权益；其它限额/阶梯/快照逻辑不变。`evaluateCore(...)` 委托 `basis=null`，PAPER/DIRECT/SIGNAL 语义不变。REAL 准入在 `!isClose` 风控分支先取 `riskSnapshot()`，失败返回 `VENUE_READ_FAILED`；后续 `MARGIN_INSUFFICIENT` 复用 `risk.available()`；平仓在通过平仓专属检查后同样读取交易所快照填充 `gate.exchange`（仍跳过限额检查）；`AdmissionResult` 新增 `riskSnapshot` 组件，成功/失败结果均带出（失败时可为 null）。本地 LIVE `cash`、手工 RESET、静态 `allocation` 金额均不再影响 REAL 风控阈值；本地资金桶预算检查 `checkBucket` 保留。

### 16.3 F-25 完整分页与 UNKNOWN 退避

- `DeepcoinClient.listPendingOrders(creds, instId)` 按官方 `index=1..N`、`limit=100` 翻页，页长 `<100` 停止（单页时仅发一次请求），`instId` 可选（`putOptional`）；达到安全页数上限仍满页抛 `DeepcoinUnavailableException`，准入映射为 `VENUE_READ_FAILED`，不使用截断结果。风险快照与 `pendingOrdersAttributed` 均使用完整分页列表。
- Python 对账对 `UNKNOWN` 意图只做只读恢复并采用退避轮询，不自动重发订单或撤单。
- **F-35 唯一成交计量与 history 翻页（第 23 轮；history 提前停止已被第 24 轮 F-38 取消）**：
  - UNKNOWN 恢复扫描的 `unknown_scan` 增加 `scan_version=2`。fills 阶段满页父窗口只拆分（`mid=(begin+end)//2`，子窗 `[begin,mid]`、`[mid+1,end]`，互不相交）且不计入 `rows_scanned`；只有非满页叶子窗口计数，计数按 `tradeId` 去重（缺失/空 `tradeId` 时用整行确定性键 `json.dumps(row, sort_keys=True, ensure_ascii=False, default=str)`），同一行重复跨窗出现不重复计。真实唯一成交累计超过 `deepcoin.MAX_FILL_ROWS`（100000，测试可缩小）仍 fail-closed 记录 `PAGINATION_INCOMPLETE` 并退避，不继续无限扫描；同毫秒无法再拆的满页保持该失败语义。
  - 兼容旧持久化 scan：读取时 `scan_version < 2`（缺失或旧版）将 `rows_scanned` 清零，保留窗口栈、`pending_index`、`history_after/history_pages`、`read_failures` 等游标/进度并升级为 `scan_version=2`，避免旧版重复计页导致的虚高阈值永久失败。
  - history 翻页边界（第 24 轮 F-38 修正，详见 §19.1）：第 23 轮曾以「满页、全部 dict、`cTime` 有效正整数且新→旧非递减、最老 `cTime < created_at - 300000ms`」作为提前停止条件；核实 `GET /deepcoin/trade/orders-history` 按 `ordId` 倒序返回、`after` 为上一页最后一条 `ordId`，`cTime` 不能保证与 `ordId` 同序或未来页不含目标，该旧结论已证明不安全并被取代。现行行为：删除 `cTime` 提前停止；满页一律沿 `after` 持久化游标继续请求下一页，直到非满页（含空页）正常结束，或达到 `MAX_HISTORY_PAGES`/单轮页预算（保存 `history_after/history_pages` 续扫）；`next_after` 缺失或与当前 `after` 相同（无进展）转 `PAGINATION_INCOMPLETE` 读失败并退避；`cTime` 缺失/0/负数/非数字/布尔/乱序/时钟偏差均不影响翻页决策（不是停止条件）。
  - 延迟实测口径与数字（第 23 轮 B 自验确定性慢客户端单次测量，非生产 SLO；第 24 轮取消 cTime 提前停止后未重新测量，页预算/时间预算约束不变）：单意图慢满页单测 `0.0967s/4 请求`；真实隔离 PostgreSQL 集成 `0.0909s/4 请求`；`limit=4` 满轮（4 意图×4 页）`0.3297s/16 请求`；时间预算到达后不再开始新意图，单意图页预算默认 4 页，游标保存续扫。持续 `ReadFailed` 退避阶梯 `5/15/60/300/900/3600s`（成功一页后 `read_failures` 清零、从 5s 重新起算），1 小时窗口内单意图最多 6 次只读请求；`TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC` 期限检查先于退避/扫描，到期即转 `MANUAL_REVIEW`（见 §4.4）。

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
- **阶段 B（`RealExecutionPermitService.issue(orderId, phaseAResult, ctx)`）**：先按 §20.1 取得资金桶串行门（规范键 `(account_id, strategy_id)`；多键按固定升序；同键幂等；门必须先于首个业务行锁），再在与 consume 完全相同的固定锁序下锁定全部门禁行，然后**重新执行完整评估**（阶段 A 仅可提前拒绝，成功结果不得作为最终放行依据），只对重评通过且行情仍新鲜的真实结果签发；签发与决定同事务同门，持门到提交/回滚。锁序：
  1. `SET LOCAL lock_timeout = '3s'`；
  2. 取得资金桶串行门（事务级 `pg_advisory_xact_lock(hashtextextended('tradepulse:execution-bucket:v1:<accountId>:<strategyId>', 0))`；规范键与无桶行边界见 §20.1；门内不得调用外部 HTTP）；
  3. `trade_tasks FOR SHARE`（当前交易）→ 账户级执行模式共享咨询锁（§18.1）；
  4. `order_submit_intents FOR UPDATE`：本意图 + occupancy 候选（同账户同 instId 其它交易非终态）+ bucket 候选（同资金桶非终态 OPEN，排除本意图）+ 本交易非终态兄弟意图（`state NOT IN ('FILLED','CANCELED','REJECTED')`；终态意图不锁）+ 阶段 A 录制未成交单 `clOrdId` 对应意图，合并一条 `SELECT … WHERE id IN (…) ORDER BY id FOR UPDATE`，加锁后只复核 occupancy/bucket 候选集合未变（变化分别返回 `D3_TRADE_OCCUPIED` / `BUCKET_BUDGET_EXCEEDED`；本交易意图集合不做加锁前后相等复核，重评读取锁定后状态，签发后的待核对意图变化由 consume gate 兜底）；意图必须仍为 `PENDING`，否则 `INTENT_NOT_PENDING`；
  5. `accounts` → `exchange_connections` → `strategy_subscriptions` → `strategies` → `risk_states` → `risk_limits`（含 `risk_limit_items`）→ `strategy_allocations`（门内读取最新桶行；桶行不再承担串行门职责，不以 `FOR SHARE`/`FOR UPDATE` 作为桶门；任务无 `allocationId` 时按 account+strategy 回退桶）→ **`position_allocations`（新增）** → `execution_modes` → `positions`（账户×标的全部正数量交易持仓 **与** 资金桶下全部持仓行合并为一条按 id 升序的 `FOR SHARE` 语句），除合并意图外均 `FOR SHARE`。
- **锁定重评**：`evaluate(request, ctx)` 在 `ctx.replayMode()` 时不再发起任何交易所 HTTP，所有交易所读取只回放阶段 A 录制；任一录制缺失即 `VenueReadFailure`（`VENUE_READ_FAILED`，fail-closed）。门后从权威表重读最新已提交的预算相关事实（任务/连接/账户/策略/订阅/风控状态/适用限额/策略与回退资金桶/分仓配置/执行模式/持仓/占用与桶候选意图/本交易非终态意图/未成交单归属意图），不得复用阶段 A 的 `AdmissionResult.snapshot()`、旧候选集合或缓存实体；最新 K 线在 issue 事务内读取（K 线表只追加）。`RouteOutcome` 由 `routeService.validate(锁定Connection, ownerUserId, accountId)` 产生。
- **纯模式风险评估**：`OrderRiskEvaluator.evaluateCoreWithBasis(..., RiskInputs)` 新增重载；`inputs != null` 时以锁定的 `StrategyAllocation allocation`、`AllocationConfig config`（来自锁定 `position_allocations` 行，无行时 `AllocationConfig.defaults(2, MEDIUM)`；与 gate `positionAllocation.effective` 为同一对象）、`RiskLimits limits`（`RiskLimitService.effectiveFromRows` 纯函数按 defaults←USER←ACCOUNT 合并锁定行）、`RiskState state`（锁定行，不存在按未熔断/无冷静期初始状态）运行。纯模式下跳过三项写副作用：`riskTracker.observe`、`breachDetector.detect`（含自动熔断/冷静期写入与告警）、`writeSnapshot`；理由：这三项在阶段 A 已按 `REQUIRES_NEW` 独立事务执行并提交，阶段 B 持有 `risk_states FOR SHARE` 等门禁行锁，重跑会与独立事务互相等待，并重复落快照/重复触发风控动作与告警。其余纯读取检查（KILL_SWITCH、COOLDOWN、RISK_LIMIT_BREACH、EXPOSURE_LIMIT、INSTRUMENT_EXPOSURE_LIMIT、TOTAL_EXPOSURE_LIMIT、POSITION_CAP、ORDERS_PER_DAY、LIQUIDITY_GATE）照常执行；`InstrumentGateService.evaluate` 已确认为只读，保持不变。
- **订单行重读**：构造阶段 B `AdmissionRequest` 的订单行在 issue 事务内按 id 重新读取且**不加锁**（Python 认领事务可能正持有 `orders` 行锁；不得对 `orders` 行加 `FOR SHARE/FOR UPDATE`，PostgreSQL MVCC 读取已提交版本即可）。
- **失败语义**：重评 `allowed=false` → `PermitIssueResult.failed(首个失败检查的 code, messageZh)`，不写令牌、意图保持 PENDING、事务不留下任何写入；重评通过但 `freshUntil <= issuedAt` → `PRICE_STALE` 不签发。阶段 A 与签发之间 `execution_modes` 变化由阶段 A 录制的执行模式解析结果与锁定行比较，发现变化返回 `EXECUTION_MODE_CHANGED`（`evaluate` 本身不校验执行模式）；第 23 轮已扩展为整条解析链并加账户级咨询锁，见 §18.1/§18.2。
- **签发锁冲突**：issue 的资金桶门取得超时/死锁或门禁行锁超时/死锁（`PessimisticLockingFailureException` / `ConcurrencyFailureException`，含 PostgreSQL 55P03/40P01）由控制器在事务代理外捕获，事务已回滚、无许可写入/意图状态变更/交易所写请求；返回 HTTP 200 `{"allowed":false,"checks":[…,{"code":"ADMISSION_ISSUE_BUSY","passed":false,"messageZh":"短期授权签发遇到行锁冲突，请重试"}],"snapshot":…,"authorization":null}`；该码可重试，Python 不据此拒绝订单。
- **gate 版本**：版本升为 **3**，consume 只接受 `version == 3`，其它一律 `ADMISSION_PERMIT_INVALID`。

### 17.2 gate v3 分段与字段（相对 gate v2 的增量）

保持 gate v2 全部语义字段与「无业务语义时间戳不参与」原则，新增/调整：

- `positionAllocation`：`{rowId (无行 null), updatedAtMicros, effective:{corePct, satellitePct, reservePct, leverage, riskTier}}`；`effective` 即传给风险评估器的 `AllocationConfig` 同值（来自锁定 `position_allocations` 行或 `defaults(2, MEDIUM)`）；`rowId`/`updatedAtMicros` 仅作信息字段，consume 只比较 `effective`，重存相同配置或用默认值建行不误拒。
- `allocation`：原有字段外新增 `strategyBucketId`（实际生效资金桶 id；任务无 `allocationId` 且回退命中 `findByAccountIdAndStrategyId` 时记录该桶 id；均无时为 `null`，此时 `allocation` 与 `bucket` 仍为 `null`；仅有回退桶时 `allocation={strategyBucketId:…}`、`bucket` 按回退桶字段输出）。
- `bucket.usedMargin`：改为与准入 `checkBucket` 同一口径——桶内 REAL 交易持仓 `position.margin` 之和 + 桶内非终态 OPEN 意图 `est_margin` 之和（排除本意图，排除终态与 CLOSE）；consume 的不等式判断沿用 `usedMargin + 本意图 est_margin ≤ allocatedAmount`。
- `unknownPendingIntents`：本交易除本意图外处于 `SENDING`/`UNKNOWN`/`BOOKING_HELD`/`MANUAL_REVIEW` 的意图 id 列表（按 id 升序；`MANUAL_REVIEW` 为第 23 轮加入）。只反映评估器 `hasUnknownPendingIntent` 真正依赖的事实；兄弟挂单 `OPEN→PARTIAL` 等无关变化不进入该段。
- `ordersToday`：`{dayStartMicros, count}`，与评估器 `ORDERS_PER_DAY` 相同的当日订单计数查询及 UTC 日起点。
- `price`：原有 `instrumentId, interval, openTimeMicros, close` 外新增 `allowedAgeMillis`、`freshUntilMicros`。

### 17.3 F-30 分仓配置与 PUT 加锁协议

- 账户级分仓配置（core/satellite/reserve 比例、leverage、riskTier）进入 gate `positionAllocation.effective` 并锁定重评；行 id 与 updatedAt 仅作为信息字段保留在 gate 中；OPEN consume 只比较 `effective` 五个值，不一致返回 `POSITION_ALLOCATION_CHANGED`；**CLOSE 不比较**（合法减仓不得被新配置误杀）。
- `PositionAllocationService.update`（`PUT /api/v1/positions/allocation`）先以 `AccountRepository.findByIdForUpdate` 对账户行加排他锁，再以 `PositionAllocationRepository.findByAccountIdForShare` 读/写账户分仓行；锁序「accounts（X）→ position_allocations」与 issue/consume 在资金桶串行门（§20.1）之后的「accounts（S）→ … → position_allocations（S）」一致，PUT 与签发/消费互相串行；响应不变。其它调用方 `configFor` 行为不变。
- 同类缺口补全：`bucket.usedMargin` 含持仓（C.1）；`unknownPendingIntents` OPEN 实时集合非空且与签发时不一致 → 既有准入码 `UNKNOWN_ORDER_PENDING`（C.2）；`ordersToday` OPEN 在同一 UTC 日内实时计数大于签发值 → `ORDERS_PER_DAY_CHANGED`，跨日不比较（C.3）；无 `allocationId` 的回退桶 id 记入 `allocation.strategyBucketId` 并在 OPEN consume 复核（C.4）。

### 17.4 F-31 行情新鲜期与 CLOSE 策略

- `PriceInfo` 暴露 `freshUntil() = openTime + allowedAgeMillis`，其中 `allowedAgeMillis = max(3×交易周期, 5 分钟)`；`stale(now)` 语义保持不变（`now` 严格晚于 `freshUntil` 才算陈旧）。
- `RealExecutionAdmissionService` 与 `RealExecutionPermitService` 注入 `java.time.Clock`（包级 `useClock` 模式，生产默认 `Clock.systemUTC()`）；这两个类的许可时序、价格新鲜度、冷静期判断的 `Instant.now()` 全部走时钟。
- 签发：`freshUntil <= issuedAt` → `PRICE_STALE`（不签发）；`expiresAt = min(issuedAt + 30s, freshUntil)`，落库 `admission_expires_at` 即该值；gate `price` 同时记录 `allowedAgeMillis` 与 `freshUntilMicros`。
- consume：除令牌到期校验外，再按实时最新 K 线计算 `freshUntil`，`now` 晚于它 → `PRICE_STALE`（零外写、意图保持 PENDING）。
- **CLOSE 策略**：平仓同样要求行情新鲜（准入与 consume 都要求），但 consume 对 CLOSE **不再要求 K 线与签发时相同**（新 K 线到达不误拒减仓），只要求实时行情仍新鲜且令牌未过期；令牌到期时间同样不超过签发时那根 K 线的新鲜截止。OPEN 保持 K 线相等比较（`PRICE_CHANGED`）。

## 18. 第 23 轮修复：执行模式解析链锁域、回退桶 NULL 归属、锁后时钟、提交恢复闭环（F-29 残余/F-34/F-35/F-36/F-37/O-7）

第 22 轮独立评审 `CHANGES_REQUESTED` 的问题在本轮修复；不扩大范围。AC-7 保持 `UNVERIFIED`，真实提交总开关默认关闭；以下均为 B 自验结果，待 A 独立评审，不代表可上线或真实成交。

### 18.1 F-29 残余：执行模式解析链与账户级咨询锁

- 咨询锁：`com.tradepulse.execution.ExecutionModeLock`，独立命名空间 key = `0x545045584D4F0000 + accountId`（`pg_advisory_xact_lock` / `pg_advisory_xact_lock_shared`，事务提交/回滚自动释放；`accountId` 为空不加锁）。
- 写者排他：`ExecutionModeService.upsert`、`ExecutionModeGuard.forceManualForAccount`、`ExecutionModeGuard.forceManualForScope` 在各自事务最前面取排他锁；`issue`/`consume` 在取得资金桶串行门（§20.1，先于首个业务行锁）与 `trade_tasks FOR SHARE` 之后、锁定意图及其它门禁行之前取账户级共享锁。写者与读者共用同一账户键空间，保证解析链（exact 与全部实际参与的回退层）与签发/消费基于同一份已提交事实。锁序保持 `资金桶门 → trade_tasks → 账户级执行模式咨询锁 → 意图/其余门禁行`，不形成反向等待。
- 解析链：`AdmissionEvalContext.ExecutionModeResolution.resolve` 与 `ExecutionModeService.resolve` 同优先级 `EXACT(strategy+instrument) → STRATEGY(strategy) → INSTRUMENT(instrument) → ACCOUNT_DEFAULT(account) → DEFAULT`；DEFAULT 为无行时的隐式默认 `MANUAL / maxNotionalPerOrder=null / maxAutoOrdersPerDay=3 / acknowledgedRisk=false`。
  - `chain` 只记录实际参与解析的层：从最高优先适用层起逐个记录未命中层（`present=false`），直到首个命中层（`present=true`，带模式语义值）；更高层命中后，未参与的下层不进入 `chain`，因此修改无影响层/无关行不会使旧许可失效。
  - 适用层缺失（如 `strategyId`/`instrumentId` 为空）时该层不参与也不写入 `chain`；`accountId` 为空时无 `ACCOUNT_DEFAULT` 层；全部适用层缺席时追加一条 `DEFAULT`（present=true，上述默认值）。
- 阶段 A 录制与阶段 B 重评使用同一完整 `ExecutionModeResolution`：`RealExecutionAdmissionService.evaluate` 阶段 A 读取账户全部 `execution_modes` 行并解析；`RealExecutionPermitService.issue`/`consume` 在锁内以 `executionModeRepository.findByAccountIdForShare(accountId)` 按 id 升序锁定账户全部行后重建解析结果。
- 许可比较：issue 阶段 A 与签发之间比较整条 resolution（OPEN 不一致返回 `EXECUTION_MODE_CHANGED`，意图保持 PENDING、不签发）；consume 比较 gate v3 `executionMode` 整段（`effective` 与 `chain`），任一层变化返回 `EXECUTION_MODE_CHANGED`；CLOSE 跳过 `executionMode` 比较（合法减仓不被执行模式变化误杀）。

### 18.2 gate v3 的 executionMode 形状与兼容性

- `GATE_VERSION` 仍为 **3**（第 23 轮未升版本号）；`executionMode` 从旧平铺形状改为：

```json
{
  "effective": {
    "scope": "INSTRUMENT",
    "mode": "AUTO",
    "maxNotionalPerOrder": "123.45",
    "maxAutoOrdersPerDay": 3,
    "acknowledgedRisk": true
  },
  "chain": [
    {"scope": "EXACT", "present": false},
    {"scope": "STRATEGY", "present": false},
    {"scope": "INSTRUMENT", "present": true, "mode": "AUTO",
     "maxNotionalPerOrder": "123.45", "maxAutoOrdersPerDay": 3, "acknowledgedRisk": true}
  ]
}
```

- `scope` 取值 `EXACT/STRATEGY/INSTRUMENT/ACCOUNT_DEFAULT/DEFAULT`；`effective` 为最终命中层语义值，`maxNotionalPerOrder` 统一为 `BigDecimal.stripTrailingZeros().toPlainString()`（去尾零 plain string，如 `123.4500 → "123.45"`，无值 `null`）。`chain` 中 `present=false` 的层只输出 `{scope,present}`，`present=true` 的层输出 `{scope,present,mode,maxNotionalPerOrder,maxAutoOrdersPerDay,acknowledgedRisk}`。
- **旧快照兼容性（fail-closed）**：旧版本落库的 v3 `admission_snapshot` 中 `executionMode` 仍为旧平铺形状 `{mode,maxNotionalPerOrder,maxAutoOrdersPerDay,acknowledgedRisk,values}`；新版 consume 按新形状重建 gate 并精确比较，与旧快照不一致即拒绝（`EXECUTION_MODE_CHANGED`；若 `version != 3` 或缺少分段则为 `ADMISSION_PERMIT_INVALID`），意图保持 `PENDING`、零外写，必须重新准入签发新许可；不会因形状变化放行旧令牌。

### 18.3 F-34：回退资金桶的 NULL allocation 归属（第 25 轮改为单一资金桶串行门，见 §20.1；第 24 轮残余结论已撤销）

- 统一归属口径（`RealExecutionAdmissionService` 的 `taskResolvesToBucket` / `positionBelongsToBucket` / `intentBelongsToBucket` 与仓储查询一致）：
  - 意图/持仓行必须 `trade_task_id IS NOT NULL` 才计入（无任务归属不猜、不计入）。
  - 显式 `allocation_id = bucket.id` 直接计入。
  - `allocation_id IS NULL` 时，仅当其 task 归属于该桶才计入：`task.accountId == bucket.accountId` 且（`task.allocationId == bucket.id` 或（`task.allocationId IS NULL` 且 `task.strategyId == bucket.strategyId`））；非本桶/非本任务/无任务不猜、不计入，不会重复计数。
  - 桶内占用 = 符合上述归属的 REAL 交易正数量持仓 `position.margin` 之和 + 非终态 `OPEN` 意图（排除本意图；排除 `FILLED/CANCELED/REJECTED`）`est_margin` 之和。NULL 归属 OPEN 意图与 REAL 持仓（含不同合约共享同一回退桶）计入；CLOSE 意图不计入 OPEN 占用。
- 加锁与复核对齐：签发/消费加锁前候选集合（`findOpenBudgetIntentIds`）与 `positions FOR SHARE`（`findGatePositionsForShareWithBucket`）均包含 NULL 归属行（跨合约共享同一回退桶也要锁到）；锁内重算（`bucketUsedMarginLocked`）使用同一归属判定并加载所需任务（`locked.task` + 锁定意图归属任务 + 剩余按 id 补齐）；阶段 A 未锁路径 `checkBucket` 改用 `findOpenBudgetIntentsByBucket` / `findByBucketAttribution` 同一口径。
- 加锁前后候选集合复核不变（变化分别返回 `D3_TRADE_OCCUPIED` / `BUCKET_BUDGET_EXCEEDED`）；`bucket` gate 分段形状保持不变（`allocationId,allocatedAmount,status,usedMargin`），仅 `usedMargin` 数值口径包含 NULL 归属；consume 继续按 `usedMargin + 本意图 est_margin ≤ allocatedAmount` 判定。
- 第 24 轮 F-34 残余未闭合，其“写者在持久化前补桶行排他锁、issue/consume 持桶行共享锁”的方案已撤销（原因与历史见 §19.2）：它未覆盖目标先持锁、写者先按旧快照评估再等锁的反向时序，不能作为关闭依据。第 25 轮改为单一资金桶串行门（§20.1）：所有资金桶评估/最终复核、放行/拒绝决定与桶占用写入（`PaperService.createOrder` 真实建单、`issue`/`consume`、`TradeTaskService.enable/disable/patch/delete`、`StrategyAllocationService.create/update/delete`、Python `db.apply_perp_fill` 及人工处置/终态/超时恢复/撤单/对账/清理等）先按规范键 `(account_id, strategy_id)` 取得事务级 advisory 门，门后重读权威预算输入并持有到提交/回滚；归属口径与 `bucketUsedMarginLocked` 不变，无桶行不建桶仍用同键互斥。

### 18.4 F-36：consume 锁后取最新时钟

- `RealExecutionPermitService.consume` 在取门/门禁行锁前/意图行锁后只做与时间无关的结构校验（`validatePermitStructure`：令牌匹配、未撤销、未消费、状态 `PENDING`），保持既有拒绝码优先级；先按 §20.1 取得资金桶串行门（先于首个业务行锁，多键升序、同键幂等、持门到提交/回滚），再按固定锁序取齐 `trade_tasks FOR SHARE` → 账户级执行模式共享咨询锁 → 合并意图 `FOR UPDATE` → `accounts` → `exchange_connections` → `strategy_subscriptions` → `strategies` → `risk_states` → `risk_limits`（含明细）→ `strategy_allocations`（门内读取最新桶行；不再以 `FOR SHARE`/`FOR UPDATE` 作为桶门）→ `position_allocations` → `execution_modes`（账户全部行）→ `positions`（账户×标的正数量交易持仓与按桶持仓合并）全部行锁（除合并意图外 `FOR SHARE`），门后重读权威预算输入且不复用门前 `AdmissionResult.snapshot()`/旧候选/缓存实体。
- 资金桶门与全部门禁行锁取完后，**统一获取一次最新 `now = Instant.now(clock)`**；随后 `validatePermit(intent, token, now)`（`expires_at <= now` 即 `ADMISSION_PERMIT_EXPIRED`）、实时行情新鲜度（`freshUntil`）、`ordersDayStart(now)`、当日订单计数与 `claimPermitForSending(intentId, now)` CAS 全部使用同一 `now`，不再使用锁前捕获的时间。
- 临界到期：许可恰好在 `expires_at` 时刻或之后被消费判定为过期（`admission_expires_at.isAfter(now)` 才有效）；锁等待期间到期的旧许可不会放行。测试可注入时钟（包级 `useClock`）覆盖临界过期与锁等待场景。

### 18.5 F-37 / F-35 交叉引用

- F-37 提交阶段拆分、两阶段持久化顺序、故障点收敛矩阵、`MANUAL_REVIEW` 状态语义与 `resolve_manual_review_intent` 人工处置契约见 §4.4；对账路径变化见 §12。
- F-35 唯一成交计量、`scan_version=2`、旧 scan 兼容、退避/期限优先级与延迟实测见 §12 与 §16.3；第 23 轮「安全有序页 cTime 提前停止」的旧结论已被第 24 轮 F-38 纠正并取代（`orders-history` 按 `ordId` 倒序，改为 `after` 游标翻页至非满页/页预算，见 §19.1）。
- 第 23 轮对外契约（gate v3 `executionMode` 形状、V70 字段/回填、新原因码、人工处置函数、AC-7 边界）见 API 文档 §12。
- 第 25 轮单一资金桶串行门、F-40 条件 CAS 与 history 游标精度修正见 §20。

### 18.6 O-7：`ADMISSION_CONSUME_UNAVAILABLE` 与 `PERMIT_CONSUMED_NOT_SENT` 语义

- `ADMISSION_CONSUME_UNAVAILABLE`：Python 调用 Java consume 遇到服务暂不可用/5xx/超时/网络异常（结果不确定）。Python 先以原子条件更新尝试把意图 `PENDING → REJECTED`（订单同时 `REJECTED`，`last_reason/reject_reason=ADMISSION_CONSUME_UNAVAILABLE`），零外部写；若拒绝 CAS 影响 0 行，则重读意图：仅当意图已是 `SENDING`、`admission_consumed_at` 非空且 `admission_token` 等于本次令牌时，视为 Java 已消费同一令牌，同一认领继续走发送前许可有效期复核与两阶段发送（唯一 POST、不重复）；否则回滚，不发送、不重复、不误改状态。客户端/Web 显示「短期授权服务暂不可用」，不误标成功；该原因码不表示订单已发送，同一已拒绝订单不应直接重试，应重新发起准入/订单流程。
- `PERMIT_CONSUMED_NOT_SENT`：短期授权已被消费但订单仍 `NEW`（从未发送，例如发送前复核发现许可过期、认领路径发现 `SENDING + 订单 NEW`、或消费响应丢失后无法证明发送）。Python 在同一事务内以 `reject_unsent_sending_intent` 条件更新（仅 `state='SENDING' AND venue_order_id IS NULL`）把意图与订单原子收敛为 `REJECTED`，`last_reason/reject_reason=PERMIT_CONSUMED_NOT_SENT`，零外部写，不进入 `UNKNOWN`、不自动重发；客户端刷新看到「已拒绝」，不应重试该意图（需重新建单/重新准入）。
- Web 映射同步：`apps/web/src/shared/enumLabels.ts` 的 `REAL_ADMISSION_REASON_LABELS` 已包含 `ADMISSION_CONSUME_UNAVAILABLE`（zh「短期授权服务暂不可用」/en `Admission permit service unavailable`）与 `PERMIT_CONSUMED_NOT_SENT`（zh「授权已消费但订单未发送」/en `Permit consumed but order not sent`），经 `ORDER_REJECT_REASON_LABELS` 展开同时覆盖意图 `lastReason` 与 `ADMISSION_DENIED:` 前缀。第 23 轮新增 `SUBMIT_IN_FLIGHT`（正在确认外部提交结果）、`SUBMIT_NOT_STARTED`（未开始外部提交，已本地拒绝）、`SUBMIT_UNCERTAIN_MANUAL_REVIEW`（提交结果不明，转人工处置）、`MANUAL_REVIEW_NOT_SUBMITTED`（人工确认未提交）及 `MANUAL_REVIEW` 状态标签（zh「待人工处置」/en `Manual review required`，色调 danger）均已同步，测试见 `apps/web/tests/realExecution.test.ts`。

### 18.7 验证边界

- 本批 Java/Python/Web 测试、隔离 PostgreSQL 与回环假服务证据均为 B 自验，不构成 A 独立验证；AC-7 保持 `UNVERIFIED`，真实提交总开关默认关闭；未访问真实交易所/测试网，未使用真实凭据或真实资金；不声明可上线或真实成交。

## 19. 第 24 轮修正：history 游标翻页、桶级写者串行化、唯一冲突条件 CAS（F-38/F-34 残余/F-39）

第 24 轮闭合三项残余；不扩大范围。AC-7 保持 `UNVERIFIED`，真实提交总开关默认关闭；以下为契约修正与 B 自验口径，待 A 独立评审，不代表可上线或真实成交。

> 第 25 轮说明：§19.2 的“桶级写者串行化（写者桶行排他锁 + 目标桶行共享锁）”方案已被第 25 轮 §20.1 单一资金桶串行门撤销，仅作为历史记录保留；现行实现与契约以 §20 为准。

### 19.1 F-38：UNKNOWN 只读扫描 history 分页契约修正（取代第 23 轮提前停止）

- `GET /deepcoin/trade/orders-history` 的 `after` 是上一页最后一条 `ordId`，接口按 **`ordId` 倒序**返回；客户端 `deepcoin.history_page(inst_id, after)` 以此游标请求并返回本页行、是否满页与末条 `ordId`（`next_after`）。页内或跨页 `cTime` 既不能保证与 `ordId` 同序，也不能保证未来页不含目标订单，不能用于推定下一页安全。
- 第 23 轮关于「满页且 `cTime` 严格有效、新→旧非递减、最老 `cTime < created_at - 300000ms` 可提前停止、无需请求下一页」的结论已证明不安全，本轮删除该提前停止条件（`HISTORY_EARLY_STOP_SKEW_MS` 及相关判定不再参与翻页决策）；历史事实保留在 §16.3/§18.5 并标注已被取代。
- 现行 history 扫描：满页一律沿持久化 `after` 游标继续请求下一页，直到非满页（含空页）正常结束（无匹配），或达到 `MAX_HISTORY_PAGES`/单轮页预算（保存 `history_after/history_pages` 续扫）；`next_after` 缺失或与当前 `after` 相同（无进展）转 `PAGINATION_INCOMPLETE` 读失败并退避；`cTime` 缺失/0/负数/非数字/布尔/乱序/时钟偏差均不影响翻页决策（不是停止条件）。
- F-35 其余契约不变：fills 唯一 `tradeId` 计量（缺 `tradeId` 用确定性行键）、`scan_version=2`、旧 scan 兼容（清零 `rows_scanned` 保留游标/窗口）、满页父窗不计数、`MAX_FILL_ROWS` fail-closed、退避阶梯 `5/15/60/300/900/3600s`、`TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC` 期限检查先于退避/扫描。

### 19.2 F-34 残余：桶级写者串行化（已撤销，仅历史记录）

> 本小节方案已撤销，不得作为现行契约或关闭依据。第 24 轮曾尝试仅给新意图/持仓写者在持久化前补 `strategy_allocations` 目标桶行排他锁，并与 `issue`/`consume` 的桶行共享锁配合；该方案未覆盖“目标（`issue`/`consume`）先持共享锁、写者先按旧快照完成评估再等排他锁”的反向时序，第 24 轮评审因此重开 F-34（P1）并指出不能沿用。现行方案见 §20.1：所有桶评估/最终复核、决定与桶占用写入在同一事务先取得规范键 `(account_id, strategy_id)` 的事务级 advisory 门，门后重读权威预算输入，持门到提交/回滚；F-34 归属规则（`trade_task_id` 非空、task/account/strategy 判定）保持不变（§18.3）。

### 19.3 F-39：`_bind_venue_order` 唯一冲突 fallback 条件 CAS

- `_bind_venue_order` 捕获 `UniqueViolation`（`venue_order_id` 与其它意图唯一索引冲突）并回滚后，仅执行 `UNKNOWN → BOOKING_HELD` 条件 CAS（`expected_state='UNKNOWN'`，`last_reason=VENUE_ORDER_ID_CONFLICT`）：正常路径意图仍为 `UNKNOWN` 时置 `BOOKING_HELD`/`VENUE_ORDER_ID_CONFLICT`；若并发已将意图推进为 `MANUAL_REVIEW`/`REJECTED`/已绑定 `OPEN` 等（0 行命中），回滚返回失败，绝不覆盖人工终态、既有绑定或原因。
- `_persist_place_result` 的 `Accepted` 唯一冲突分支沿用同一语义（`expected_state='UNKNOWN'`；0 行命中即回滚忽略）；人工处置 `resolve_manual_review_intent(decision='bind')` 的唯一约束冲突仍回滚抛 `RuntimeError`、不改状态（§4.4.3）。

## 20. 第 25 轮修正：单一资金桶串行门与 BOOKING_HELD 条件 CAS（F-34/F-40）

本节为第 25 轮契约与设计修正，取代 §4.3 旧桶级写者串行化说明、§18.3/§18.4 中的旧桶行锁序以及 §19.2（已撤销）。不扩大范围；AC-7 保持 `UNVERIFIED`，真实提交总开关默认关闭；本节只定义设计/合同，不声明测试通过或本轮完成。

> 第 26 轮说明：§20.1 的单一资金桶门已升级为账户+桶统一执行门（新增账户级规范门、`lockAll` 隐式先取账户门、`lockAccount`、全局先账户后桶锁序，并纳入计划执行/撤单/账户现金状态写者）；与 §21 冲突处以 §21 为准，§20.2 F-40 条件 CAS 保持有效。

### 20.1 F-34：单一资金桶串行门协议

**规范键与门 SQL**

- 门的规范键固定为资金桶的 `(account_id, strategy_id)`，不使用会因“桶行是否存在”而改变身份的行号或行地址作为唯一门键：
  - **统一解析规则（Java `ExecutionBucketKeyResolver.resolveKeys` 与 Python 对应解析 `resolve_intent_bucket_keys`）**：始终同时纳入任务身份/回退键 `(task.accountId, task.strategyId)`（任务有归属时）与全部显式 `allocationId`（`order.allocationId`、`task.allocationId`、`intent.allocation_id` 等）对应桶行的 `(account_id, strategy_id)`；有效桶与身份桶不同时，按 `(accountId, strategyId)` 固定全序在同一事务同时取得全部门键。
  - 显式 allocation 行不存在或账户归属与任务不一致时失败关闭，不猜键、不改用回退桶（关闭状态等仍按既有准入规则拒绝）；策略不同但账户归属一致的显式桶作为独立门键与身份键并存。
  - `allocation_id` 为 NULL 时按任务的 `(account_id, strategy_id)` 解析；同账户同策略没有桶行时仍使用同一规范键表达，不凭空创建桶行。
  - 跨合约共享同一回退桶、有效桶与身份桶并存等路径均按上述规则取得全部相关门键；无法解析规范键且不属于桶贡献者的路径（无任务归属且无显式 allocation）按既有 D3/归属规则处理，不猜键、不计入桶。
- 门是单一互斥事务级 PostgreSQL advisory lock（排他，不使用共享门），推荐 SQL：
  `SELECT pg_advisory_xact_lock(hashtextextended('tradepulse:execution-bucket:v1:' || :accountId || ':' || :strategyId, 0))`
  （`:accountId`/`:strategyId` 以规范十进制字符串拼接；固定前缀 `tradepulse:execution-bucket:v1:` 与分隔符不得随实现变化）。Java 与 Python 必须使用同一个门键空间、同一规范化方式与参数类型，允许通过共享 SQL/常量实现等价形式；哈希碰撞只能导致额外串行，不能导致漏串行。
- 资金桶门只使用事务级门（`pg_advisory_xact_lock`），不得使用会话级锁作为桶门造成跨事务泄漏；事务提交/回滚时数据库自动释放，同事务内同键重复取得幂等；不得在已持门或已持业务行锁后增量请求未持有的新键（失败关闭）。Python worker 的订单认领租约使用独立命名空间的会话级 advisory lock，不属于桶门，见下文入口清单。
- 多桶事务（如停用并平仓跨多个份额桶、任务账户/策略映射变更同时涉及旧键与新键）必须在取得任何业务行锁之前按 `(accountId, strategyId)` 固定升序取得全部所需门键；不得反向取得，不得共享锁升级为排他锁，不得在已持有业务行锁后取门。
- 资金桶门取得时临时执行 `SET LOCAL lock_timeout = '3s'`，仅覆盖本次门获取（多键循环）；成功取得本次全部新门键后恢复事务原有的 `lock_timeout` 设置，不改变后续业务行锁超时。`RealExecutionPermitService.issue`/`consume` 自身仍在事务开始设置 `SET LOCAL lock_timeout = '3s'`，覆盖其门与后续门禁行锁（见 §17/§18）。取门超时、死锁、门后重新解析/重评失败仍失败关闭：事务回滚，不留下订单、意图、许可、持仓、成交、桶行变更等任何副作用。内部准入/消费返回可重试 BUSY（`ADMISSION_ISSUE_BUSY` / `ADMISSION_CONSUME_BUSY`），其它入口按既有错误语义失败且不落半截状态。

**先门后读、门后重读**

- 门前只允许参数校验、只读的桶键候选解析、外部只读预检/阶段 A 录制（独立事务）等可丢弃预检。阶段 A `evaluate` 可以提前拒绝，但其通过结果不得作为最终放行依据；门前不得产出最终准入/许可决定，不得插入或更新订单、意图、持仓、成交或桶行。
- 取得门后必须从权威行重新解析有效桶键与归属；若与取得门时解析的键不一致，失败关闭回滚，不得持旧门继续写入。随后在同一事务从权威表重读最新已提交的预算相关事实：`strategy_allocations.allocated_amount`、桶状态与行是否存在、桶内 REAL 持仓 `margin`（含 `trade_task_id`/归属）、桶内非终态 `position_effect=OPEN` 意图的 `est_margin`/状态/归属、任务 `allocation_id`/`account_id`/`strategy_id` 映射及相关持仓/意图/任务集合。
- 禁止复用门前的 `AdmissionResult.snapshot()`、门前候选集合、JPA 一级缓存/Cache 或其他缓存旧实体作为最终依据；事务隔离级别与缓存不得使门后仍按旧快照决定。最终评估/复核、放行/拒绝决定、许可签发/消费与全部写入都使用门后同一组事实；发现输入、归属或状态变化即按门后事实重算或失败关闭，不得沿用门前结果。门从取得起持有到事务 commit/rollback。
- 门内只做纯数据库决定与短写入，不得在门内调用交易所 HTTP、LLM 等外部阻塞 I/O：内部准入的阶段 A 录制/预检在门外独立事务完成，阶段 B 只回放阶段 A 录制并在门内重评/签发（零 HTTP，见 §17.1）；对账、人工处置 bind、停用并平仓等所需的交易所只读查询在取得门之前完成，门内只做本地重读、身份/状态复核与 CAS 写库。若门后仍需外部查询，先回滚/释放门，完成查询后重新取门并按门后最新状态重验，不得持门等待外部请求。

**入口清单与锁边界**

| 入口 | 规范键与门前 | 门内重读/决定 | 写入与锁边界 |
| --- | --- | --- | --- |
| Java `PaperService.createOrder`（REAL 订单钩子）/ `createRealSubmitIntent` | `resolveKeys` 始终同时纳入任务身份/回退键 `(task.accountId, task.strategyId)` 与全部显式 `allocationId`（订单/任务）对应桶键，按全序取全部门；显式桶行缺失/账户归属不一致失败关闭；门外仅只读解析/预检/键候选，不产出最终准入 | 门后 flush/clear 重读任务/归属/桶/持仓/非终态 OPEN 意图并重新解析键；校验门后新键集合均已由已持门覆盖（`已持门集合.containsAll(门后键集合)`，出现未持新键返回 `BUCKET_BUDGET_EXCEEDED` 失败关闭），执行订单口径最终准入；不复用门前 `AdmissionResult.snapshot()` | 门先于最终评估、订单保存和意图写入；订单 + `PENDING` 意图同事务同门，持门到提交/回滚；重复调用幂等防重与既有语义不变；不得再以 `strategy_allocations` 行锁替代门 |
| Java `RealExecutionPermitService.issue` | 按 §20.1 统一规则解析（任务身份/回退键与全部显式 `allocationId` 桶键）；阶段 A 在门外独立事务录制并可提前拒绝 | 门先于首个业务行锁；门后锁定门禁行并回放阶段 A、重做完整评估/整条执行模式解析链，只对通过且行情新鲜的结果签发 | 签发许可、gate JSON 落库与决定同事务同门，持门到提交/回滚；门/行锁超时或死锁回滚并返回可重试 `ADMISSION_ISSUE_BUSY`，无许可/状态/交易所副作用 |
| Java `RealExecutionPermitService.consume` | 同上；先做时间无关结构校验 | 门先于 `trade_tasks FOR SHARE`；门后重读预算/门禁输入并重算 gate v3、逐段复核；F-36 在门与全部门禁行锁取完后统一取最新 `now` | `PENDING→SENDING` CAS、消费许可与决定同事务同门，持门到提交/回滚；门/行锁超时/死锁回滚返回可重试 `ADMISSION_CONSUME_BUSY`，意图仍 `PENDING`、零交易所写、无副作用 |
| Java `TradeTaskService.enable` / `disable` / `patch` / `delete` | 任务身份/回退键与全部显式 `allocationId` 桶键；映射变更涉及旧/新键时按升序取全部门；门外仅只读解析/校验 | 门先于 `tradeTaskLock`/`accountMembershipLock`/订阅/执行模式/意图行锁；门后重读任务、映射、桶状态与额度 | 启用、停用本地取消/置 `CANCEL_PENDING`、停用并平仓创建平仓单+意图、编辑金额/映射、删除并释放桶等写入同事务同门，持门到提交/回滚；停用并平仓多份额/多桶先按全序取全部门 |
| Java `StrategyAllocationService.create` / `update` / `delete` | `(accountId, strategyId)`（create 取请求账户/策略；update/delete 取目标桶行当前账户/策略）；门外只做只读定位 | 门后 flush/clear 重读最新桶行（update/delete 按 id 重读目标 allocation）/账户/策略/状态/暴露，复核 `accountId`/`strategyId` 未变化，变化返回 409 `BUCKET_CHANGED` 失败关闭；再校验额度与删除/关闭前置条件 | 新增/修改 `allocated_amount`/status/映射或删除桶行均在门内事务完成，持门到提交/回滚，消除“无行评估后建桶”“删桶后写意图”竞态 |
| Python `db.apply_perp_fill`（原 `_lock_intent_bucket` 键解析改为规范键门） | `resolve_intent_bucket_keys` 同时纳入任务身份/回退键 `(task.accountId, task.strategyId)` 与全部显式 `allocationId` 对应桶键（缺失/账户归属不一致失败关闭）；无桶行仍用该键不建桶；无任务归属且无显式 allocation 的非贡献行按 D3 不计入 | 门先于 `order_submit_intents FOR UPDATE`、`accounts`、`orders`、`positions` 等业务行锁；门后 `FOR UPDATE` 重读意图/归属/任务并重新解析键，键集合变化回滚失败关闭；重读持仓 `margin` 与重复成交去重 | 成交 `fills` 唯一去重、REAL 持仓 `margin`、现金、订单 `margin`、意图累计等写入同事务同门，持门到提交/回滚；异常回滚后 `BOOKING_HELD` 仅按 §20.2 条件 CAS，不重复入账 |
| Python worker 认领与发送（`db.claim_one` / `claim_public_id`、`real_execution.process_real_order`） | `claim_one`/`claim_public_id` 已移除 `orders FOR UPDATE SKIP LOCKED`，改用独立命名空间会话级认领租约 `tradepulse:execution-order-claim:v1:<orderId>`（`pg_try_advisory_lock`）串行化同一 `NEW` 订单；租约不属于桶门，认领只读候选且不持 `orders` 行锁。`process_real_order` 的交易所快照/下单 HTTP 与 Java 准入/consume 均在门外 | `process_real_order` 写阶段 block d 在 `mark_submitted`/任何订单或意图写锁前按 §20.1 规范解析桶键并取得事务级桶门，门后重读权威状态；后续 `mark_submit_started` 等意图写路径同样先取同门再更新 | 桶门先于 `mark_submitted`（`orders NEW→SUBMITTED`）、`mark_submit_prepared` 等写入并持到提交/回滚；`main.py` 在每次处理结束（含异常回滚）的 `finally` 中释放会话级认领租约。消除“先持 `orders` 行锁再等桶门”的锁序缺陷 |
| Python 人工处置 `resolve_manual_review_intent` | 按 §20.1 规范解析（任务身份/回退键与全部显式 `allocationId` 桶键）；bind 的只读 `get_order` 在门外完成 | 门先于意图 `FOR UPDATE`；门内重读意图，复核 `MANUAL_REVIEW` 状态及绑定身份 | `MANUAL_REVIEW→REJECTED/OPEN` 与订单绑定/状态更新同事务同门，持门到提交/回滚；并发 0 行/唯一冲突/取门失败回滚，不覆盖人工终态/绑定/原因 |
| Python 对账/恢复/终态/撤单/清理（`reconcile_real_intents`、`_reconcile_one`、`process_real_order` 收敛路径、`_set_terminal_state`、`reject_prepared_sending_intent`、`reject_unsent_sending_intent`、`_mark_intent_booking_held` 等） | 按 §20.1 规范解析（任务身份/回退键与全部显式 `allocationId` 桶键）；交易所只读查询/扫描在门外完成 | 任何改变桶贡献或映射的写入（非终态 OPEN 意图状态/归属/`est_margin`、进入/离开 `FILLED/CANCELED/REJECTED` 终态、`MANUAL_REVIEW`/`BOOKING_HELD` 迁移、REAL 持仓 `margin`、桶金额/状态/映射）均门先于首个业务行锁；门后重读当前权威状态/归属/持仓 | 状态迁移、终态/重开、超时/异常恢复、撤单/清理、人工相关写入与门同事务，持门到提交/回滚；仅同贡献非桶写入（如纯订单状态/审计字段）沿既有短事务，但不得先持业务行锁再进入桶域；CAS 失败/0 行回滚不覆盖 |

**锁序摘要与边界**

- 规范门键解析（Java `ExecutionBucketKeyResolver.resolveKeys` 与 Python 对应解析）始终同时纳入任务身份/回退键 `(task.accountId, task.strategyId)` 与全部显式 `allocationId` 对应桶键；有效桶与身份桶不同时按 `(accountId, strategyId)` 固定全序同时取门；显式桶行缺失/账户归属不一致失败关闭。
- 桶域事务统一锁序：`资金桶门（可多键，按 (accountId, strategyId) 固定升序；先于首个业务行锁；同键幂等）→ trade_tasks FOR SHARE/行锁 → 账户级执行模式咨询锁（仅相关路径按既有协议）→ 合并意图/订单等业务行 → accounts → exchange_connections → strategy_subscriptions → strategies → risk_states → risk_limits(+items) → strategy_allocations（门内读取最新桶行，不再作为桶门取 FOR SHARE/FOR UPDATE）→ position_allocations → execution_modes → positions`；具体行锁集合按入口写入范围裁剪，但门必须先于该入口的第一个业务行锁，持门到提交/回滚。
- 不得存在“先持 `trade_tasks`/`accounts`/`positions`/意图/订单行锁后再等门”的路径，也不得在门内再等待另一把未按全序取得的门。只读列表/展示查询不写桶占用，可走既有只读路径；用于许可、撤销、预算细节决定且可能驱动写入的查询属于上述目标路径。
- Python worker 认领锁边界：`db.claim_one`/`claim_public_id` 已移除 `orders FOR UPDATE SKIP LOCKED`，改用独立命名空间的会话级认领租约 `tradepulse:execution-order-claim:v1:<orderId>`（`pg_try_advisory_lock`）；该租约不属于桶门，认领只读候选且不持 `orders` 行锁。`process_real_order` 的交易所快照/下单 HTTP 与 Java 准入/consume 在门外完成，写阶段 block d 在 `mark_submitted`/任何订单或意图写锁前取得事务级桶门并持到提交/回滚；`main.py` 在每次处理结束（含异常回滚）释放租约，消除“先持 `orders` 行锁再等桶门”的锁序缺陷。
- 不涉及桶贡献/映射的配置路径保持既有锁协议且不得替代桶门：`ExecutionModeService.upsert`/`ExecutionModeGuard` 继续使用账户级执行模式咨询锁；`PositionAllocationService.update` 继续 `accounts（X）→ position_allocations`（其行锁顺序与 issue/consume 在门后的 `accounts（S）→ … → position_allocations（S）` 一致）。任何外层入口（如 `TradeTaskService.disable` 或人工/运维脚本）若最终会写桶贡献或作桶决定，门必须上移到外层首个业务行锁之前，不能只在被调内部方法补门。

**无桶行边界与桶占用口径**

- 无桶行时不凭空创建桶行、也不因无行可锁而跳过串行域：仍按规范键 `(account_id, strategy_id)` 取得 advisory 门；新增/修改/删除桶行与任务映射（`StrategyAllocationService.create/update/delete`、`TradeTaskService.patch/delete/enable` 等）也取同一门，消除“无行评估后桶行才创建”或“桶行删除后仍按旧评估写意图”的竞态。显式 allocation 行不存在或归属不一致按既有准入规则拒绝；无桶行的预算判定沿用既有任务金额/无桶语义，不改变规则。
- 桶占用口径不变（`RealExecutionAdmissionService.bucketUsedMarginLocked`）：桶内 REAL 交易正数量持仓 `position.margin` 之和 + 桶内非终态（排除 `FILLED/CANCELED/REJECTED`）且 `position_effect=OPEN` 意图的 `est_margin` 之和；归属要求 `trade_task_id` 非空且显式 `allocation_id = bucketId` 或 NULL allocation 时任务归属本桶；D3 仅本交易、不扩大归因、不改变 `bucketUsedMarginLocked` 口径与 `usedMargin + 本次 est_margin ≤ allocatedAmount` 判断。

### 20.2 F-40：所有 BOOKING_HELD 写入的允许来源状态条件 CAS

- 问题与背景（第 24 轮评审登记）：`runtime/python/tradepulse_runtime/execution_engine/db.py` 的 `_mark_intent_booking_held` 在唯一约束冲突导致回滚后，以回滚前读到的 `current_state` 判断分支；非终态分支调用 `update_submit_intent(... state="BOOKING_HELD", ...)` 未带预期状态。回滚释放行锁后到更新之间，另一事务可把意图推进为 `MANUAL_REVIEW` 或 `REJECTED`，该更新会覆盖人工终态；`MANUAL_REVIEW` 也不得被自动降级逻辑当作普通非终态覆盖。
- 修复契约：所有会写入 `BOOKING_HELD` 的分支——至少包括 `_mark_intent_booking_held`、`_persist_place_result` 的 Accepted 唯一冲突分支、`_bind_venue_order` 唯一冲突 fallback、`_sync_bound_intent`/`_reconcile_one` 的 `FILLS_INCOMPLETE` 分支，以及其它成交/对账/恢复/人工路径——必须使用带明确允许来源状态的条件 CAS（`expected_state` 或 `expected_states`）；影响 0 行即回滚或返回失败，不写入、不覆盖：
  - 各分支显式列出允许来源状态（由门/锁内读取且仍有效的普通非人工、非终态状态；并发已推进或绑定与预期不符的结果由条件 CAS 0 行拒绝；例如按分支允许 `UNKNOWN` 或 `PENDING/SENDING/UNKNOWN/OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING` 中的相应集合）；不得使用“只要不是终态就允许”的宽泛判断。
  - 排除 `MANUAL_REVIEW`、`BOOKING_HELD`、`FILLED`、`CANCELED`、`REJECTED` 等人工终态/已绑定结果；并发已推进状态或绑定与预期不符时条件 CAS 影响 0 行，不得降级为 `BOOKING_HELD`，不得覆盖其状态、绑定、原因或原始回执。
  - 唯一约束冲突回滚后不得沿用回滚前缓存的 `current_state` 做分支/无条件覆盖；分支判断与更新必须是同一条条件 CAS（或门/行锁内重读权威状态后以该状态作为明确预期状态），合法普通非终态仍按设计进入 `BOOKING_HELD` 并保留原始回执与审计信息。
  - 终态/人工态（`BOOKING_HELD`、`MANUAL_REVIEW`、`FILLED`、`CANCELED`、`REJECTED` 等）的审计字段更新（`last_reason`、`last_detail`、`raw_last_response` 等）也必须按当前权威状态条件 CAS；影响 0 行不得覆盖，也不得借审计更新改变终态/绑定。
- 保留既有行为：F-39 `_bind_venue_order` 的 `UNKNOWN → BOOKING_HELD` 条件 CAS（`expected_state='UNKNOWN'`）与 `_persist_place_result` Accepted 唯一冲突同语义保留；人工处置 `resolve_manual_review_intent(decision='bind')` 的唯一冲突仍回滚抛 `RuntimeError`、不触发该 fallback。
- 不自动重发、不重复入账、不丢原始回执：条件 CAS 失败不得回退为发送、重提或重复入账；`venue_trade_id` 唯一索引与 `fills` 去重语义不变；成功写入 `BOOKING_HELD` 保留本次原始回执与原因；并发结果按先提交者生效，后到 0 行忽略/失败并保留先到证据。写 `BOOKING_HELD` 的路径如改变桶贡献或映射，按 §20.1 先门后写；仅更新审计字段不改变桶占用时也必须条件 CAS，且不得持业务行锁后再进入桶域。

### 20.3 既有合同保持与文档精度修正

- **F-29 全解析链与两阶段准入**：阶段 A 在门外独立事务完成只读评估与录制（可提前拒绝，通过结果不作最终授权）；阶段 B 在资金桶门内仅回放录制，不发起任何交易所 HTTP，并重做完整评估与整条执行模式解析链（`EXACT → STRATEGY → INSTRUMENT → ACCOUNT_DEFAULT → DEFAULT`，gate v3 形状与比较规则不变）；签发/消费与决定同事务同门，许可 TTL/价格新鲜度规则与既有失败语义不变。
- **F-35 唯一成交计量**：`venue_trade_id` 唯一去重、`scan_version=2`、满页父窗不计数、`MAX_FILL_ROWS` fail-closed、旧 scan 兼容与退避/人工处置期限优先级保持不变。
- **F-36 锁/门后时钟与 TTL/价格新鲜度**：consume 在取得资金桶门与全部门禁行锁后统一获取一次最新 `now`，用于许可过期（`expires_at <= now`）、实时行情新鲜度、当日订单计数与 `PENDING→SENDING` CAS；锁/门前时间不参与过期判定；许可 TTL 与 `freshUntil` 规则不变。
- **F-38 history 按 `ordId` 游标翻页**：`after` 为上一页最后一条 `ordId`、接口按 `ordId` 倒序；满页沿持久化 `after` 继续直到非满页（含空页）或达到页预算/`MAX_HISTORY_PAGES`，`cTime` 早停已撤销且不参与翻页决策。现行失败判定按实现表述：`next_after` 缺失或与当前 `after` 相同（无进展）转 `PAGINATION_INCOMPLETE` 并退避。
- **F-39 条件 CAS 与内部准入/consume 契约**：F-39 `_bind_venue_order` 与 `_persist_place_result` 的行为保留；F-40 覆盖其余 `BOOKING_HELD` 写入（§20.2）。内部准入/consume 的 HTTP/JSON 契约字段不变；阶段 A 仍可提前拒绝，阶段 B 门内重放重评；过载或门/行锁超时返回可重试 BUSY 且事务回滚无副作用（意图仍 `PENDING`、无许可/桶/交易所写入）；不改变权限/角色最小权限之外的范围，不暗示已授权真实下单或完成 AC-7。

### 20.4 验证与文档边界

- 本节仅定义第 25 轮设计/合同，不声明测试通过、不声明本轮已完成或可上线；验证矩阵、旧实现失败证据与测试结果由实施报告与独立评审记录，必须有真实 PostgreSQL 与确定性屏障/钩子覆盖双向时序、同桶写者、全部归属路径、Java/Python 混合写者及 F-40 并发，不以固定延时或测试顺序替代。
- AC-7 保持 `UNVERIFIED`；真实提交总开关默认关闭；不访问真实交易所/测试网，不使用真实凭据或真实资金；不将离线/隔离测试表述为真实成交验证。

## 21. 第 26 轮修正：统一账户/桶串行门、计划执行先门后锁与撤单条件状态机（F-41/F-42/F-43）

本节为第 26 轮设计/契约修正，只定义设计与跨模块合同，不声明测试通过、本轮已完成、可上线或 A 已接受（不构成独立评审结论）。本轮修复三项 P1：

- **F-41**：计划执行先取得完整账户/桶门，再进入 `TradePlanOpeningGuard` 的 `trade_task` 行锁；门后清持久化上下文重读计划/任务/账户/风险再决策，消除与 `TradeTaskService.enable/disable` 的锁环与门内超时。
- **F-42**：同一账户现金/分配总额口径由账户级规范门串行化，覆盖不同策略桶分配写者、`accounts` 现金/状态写者、任务导入/删除与 Java/Python 成交入账写者；不得只依赖各策略桶门互斥。
- **F-43**：撤单进入统一执行门并使用条件 CAS 状态迁移；真实执行域只有意图仍 `PENDING` 才允许本地 `PENDING→CANCELED` + 订单 `NEW→CANCELLED`，与 Python `mark_submitted`/提交确认/接受绑定闭合；纸面/非真实订单不取门但同样条件 CAS，不覆盖并发状态。

**冲突与取代**：与 §20.1 的单一资金桶门（仅桶键、`lockAll` 不取账户门、旧入口清单与锁序）、§18.3/§18.4/§20.3 的旧锁序摘要，以及早前关于撤单/计划执行直接改状态或不取门的描述冲突处，以本节为准；§20.2（F-40 全部 `BOOKING_HELD` 写入条件 CAS）与其他既有已关闭结论保持有效。**边界与状态**：AC-7 保持 `UNVERIFIED`；真实提交总开关默认关闭；不访问真实交易所/测试网，不使用真实凭据或真实资金；不发送真实订单；不新增 Flyway 迁移（当前最高仍为 `V70__real_execution_submit_phase_manual_review.sql`，无新表/列/约束/回填）；不改变 D3「仅本交易」、P0 项、已关闭发现（F-29/F-33/F-35/F-36/F-37/F-38/F-39/F-40）的既有证据与验收标准；F-34 原始快照缺陷关闭结论保留，R25-1 仍按 F-41/F-42/F-43 的闭合情况由 A 另行评审。

### 21.1 统一账户 + 资金桶 advisory 串行门（F-41/F-42/F-43 共用基础）

**规范键、SQL 与全局固定锁序**

- **账户门规范键**：`tradepulse:execution-account:v1:<accountId>`；**资金桶门规范键**保持：`tradepulse:execution-bucket:v1:<accountId>:<strategyId>`。`accountId`/`strategyId` 使用无空格规范十进制字符串；Java `ExecutionBucketGate.ACCOUNT_KEY_PREFIX`/`KEY_PREFIX`、`accountKeyString(long)`/`keyString(long, long)` 与 Python `execution_engine.db.ACCOUNT_GATE_PREFIX`/`BUCKET_GATE_PREFIX`、`account_gate_key(account_id)`/`bucket_gate_key(account_id, strategy_id)` 必须逐字一致，使用同一门键空间与同一规范化方式；固定前缀与分隔符不得随实现变化。
- **取门 SQL**：Java `SELECT pg_advisory_xact_lock(hashtextextended(CAST(:key AS text), 0))`；Python 等价 `SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 0))`。账户门与桶门均为事务级排他 advisory lock（`pg_advisory_xact_lock`），事务提交/回滚自动释放，不得以会话级锁作为账户/桶门；哈希碰撞只能导致额外串行，不能导致漏串行。
- **全局固定取得顺序**：**全部账户门键（按 `accountId` 升序）→ 全部桶门键（按 `(accountId, strategyId)` 升序）→ 既有业务行锁**（`AccountMembershipLock`、`ExecutionModeLock` 账户级执行模式咨询锁、`trade_tasks FOR SHARE` 或 `TradeTaskLock` 的 `FOR NO KEY UPDATE`、intents/orders/accounts/positions 等行锁）。任何入口不得反向取得，不得在已持业务行锁后再取门，不得共享锁升级为排他锁；门内不得调用交易所 HTTP/LLM 等外部阻塞 I/O，只做短数据库读写。若门后仍需外部查询，先回滚释放门、外部查询完成后重取门并按最新状态重验。
- **多键、幂等与超时**：多键请求先排序去重；同一事务重复请求已持有键的子集幂等；同事务持有门后出现未持有的新键（账户键或桶键）一律失败关闭，禁止增量扩展门集合（避免持业务锁后扩键形成锁环）。取新门时先读取当前 `lock_timeout`（`current_setting('lock_timeout')`），执行 `SET LOCAL lock_timeout = '3s'` 仅覆盖本次全部新门键获取；成功取得后通过 `set_config('lock_timeout', previous, true)` 恢复事务原值（Java 使用等价原生查询参数），不把 3 秒超时泄漏给后续业务行锁。取门超时、死锁、锁获取失败一律失败关闭并回滚；事务中止后不尝试恢复超时设置/不继续写入。内部准入/消费将 `CannotAcquireLockException`/`DeadlockLoserDataAccessException` 等锁异常映射为可重试 BUSY（`ADMISSION_ISSUE_BUSY`/`ADMISSION_CONSUME_BUSY`）；其他入口保持既有失败语义且不留下半截状态。

**Java `ExecutionBucketGate`**

- 新增 `AccountKey` record（正整数 `accountId`，按 `accountId` 可比）、`ACCOUNT_KEY_PREFIX`、`accountKeyString(long)`、`lockAccount(long)`；保留 `BucketKey` record、`KEY_PREFIX`、`keyString(long, long)`、`lockAll(Collection<BucketKey>)`、`assertHeld(Collection<BucketKey>)`。内部 `HeldState(accounts, buckets)` 分别记录已持有账户门与桶门集合，同事务资源通过 `TransactionSynchronizationManager` 绑定并在事务完成解绑。
- **`lockAll(Collection<BucketKey>)` 自动派生账户门**：实现从请求桶键隐式派生去重并按 `accountId` 升序的账户门，先取得全部账户门，再按 `(accountId, strategyId)` 升序取得全部桶门。空桶键集合直接 no-op（不取任何门，也不取账户门）。因此所有既有桶域调用方（`RealExecutionPermitService.issue`/`consume`、`PaperService.createRealOrder`、`TradeTaskService.patch`/`doEnable`/`disable`/`delete`/`importSubscription`/`createImportedTask`/`lockImportGatesForFreeze`、`StrategyAllocationService.create`/`update`/`delete`、`StrategyService.delete`、`PaperService.deleteAccount`、`PaperPositionService.forceDeletePosition`）自动先取得账户门；零桶账户状态/现金写者（`AccountManagementService.freeze` 无导入候选、`unfreeze`、`cash`、`PaperService.deleteAccount` 零桶、`TradeTaskService.lockImportGatesForFreeze` 空候选）显式调用 `lockAccount(accountId)`。
- **同事务重入/防扩键**：同事务已持有门状态时，`lockAll` 只接受请求桶键与其派生账户键均为已持键子集，否则抛 `IllegalStateException` 失败关闭；`lockAccount` 只接受已持有同一账户键。`assertHeld` 断言当前事务已持有指定桶门（用于外层统一取门后的内部子步骤防漏门；账户门由统一门取得保证）。`createOrder`/`createRealOrder` 在计划执行事务内重入 `lockAll` 时只能复用同一任务/分配门键子集，不得扩键。
- **测试钩子**：仅测试使用的静态 `testHook` 保留 `GatePhase.BEFORE_ACQUIRE`/`AFTER_ACQUIRE`，生产为 `null` 无副作用。`lockAll` 在取得任何账户/桶咨询锁之前先对所有请求桶键触发 `BEFORE_ACQUIRE`，每个桶门取得后触发 `AFTER_ACQUIRE`（账户门取得位于 BEFORE 之后、桶门之前）；这样既有 `TradeTaskOpeningInterleaveApiTest`/gate 交错测试仍可在取门前稳定卡住并观察确定性屏障。
- **锁异常翻译**：取门捕获运行时异常时，SQLState `40P01`/消息含 deadlock 翻译为 `DeadlockLoserDataAccessException`，SQLState `55P03`/消息含 lock timeout 或锁类异常翻译为 `CannotAcquireLockException`；不吞异常、不带病继续。内部准入控制器在事务代理外捕获这些锁异常与 `ConcurrencyFailureException` 返回既有 BUSY 契约。

**Python 对应实现（`runtime/python/tradepulse_runtime/execution_engine/db.py`）**

- 常量/函数：`ACCOUNT_GATE_PREFIX`、`account_gate_key(account_id)`、`_lock_execution_gates(conn, account_ids, bucket_keys)`（合并显式账户与桶键派生账户，按升序去重取账户门再取桶门，返回归一化 `(accounts, buckets)`）、`lock_execution_buckets(conn, keys)`（自动派生账户门，返回归一化桶键元组）、`lock_execution_accounts(conn, account_ids)`（仅取账户门，返回归一化账户元组）。空集合不执行 SQL（返回 `()`/`((), ())`）；取门同样保存/设置 3s/恢复 `lock_timeout`；校验或取门失败经 `_safe_gate_rollback` 回滚后抛 `BucketGateError`，异常后不恢复 timeout、不继续写入。
- `apply_perp_fill`：门前无锁读取意图 hint，校验 hint `account_id` 为原始正整数并解析规范桶键；即使无桶键也通过 `_lock_execution_gates(conn, {hint_account_id} ∪ 桶键派生账户, initial_keys)` 先取 hint 账户门与派生账户门再取桶门，随后才 `SELECT ... FOR UPDATE` 重读意图；门后校验最新 `account_id` 与门前 hint 一致、桶键集合与门前完全一致，否则回滚抛 `BucketGateError` 失败关闭（观测消息分别为 `account changed under gate`/`bucket keys changed under gate`）。去重/持仓/现金/订单/意图写入同事务同门，持门到提交/回滚。
- **legacy 无桶意图 metadata helpers**：`resolve_intent_bucket_keys` 对既无 `allocation_id` 也无 `trade_task_id` 的非贡献意图返回空；`acquire_intent_bucket_gate` 对空键安全退化返回空且不取门（不抛异常）；`update_submit_intent`、`mark_submit_prepared`/`mark_submit_started`/终态恢复等元数据写入经同 helper 在有桶键时自动取账户门、无桶键时不取门；因为此类 legacy 写入不改账户现金/桶归属/桶占用，保持既有状态条件 CAS 与失败关闭语义。
- `apply_fill`/`apply_margin_fill`：在仅查元数据的 schema readiness（`position_trade_task_schema_ready`/`_require_trade_scope_schema`）之后、第一条业务 SQL/写入之前调用 `lock_execution_accounts(conn, [account_id])`；它们更新 `accounts.cash`，与 REAL 入账共享账户现金口径，但不是 REAL 桶贡献者，因此不取桶门。
- 调用方 `engine._execute_spot_paper_fill`、`_execute_margin_paper_fill`、`_process_paper_order`、`apply_live_fill` 与 `liquidation._liquidate_position` 在 `load_account_position`/`load_margin_position` 的 `FOR UPDATE` 行锁与首批业务 SQL 之前调用 `lock_execution_accounts`：`_execute_margin_paper_fill` 在 `load_margin_fields` 前取门，`_process_paper_order` 在 `load_order_trade_task_id`/账户读取前取门，`_liquidate_position` 的门前 trigger 判断仅无锁读取不触现金。同事务内被调 `apply_fill`/`apply_margin_fill` 再次取同一账户门幂等（可重入）。`real_execution` 只读预检调用 `load_margin_position(..., for_update=False)` 不取门、不持有账户/持仓行锁。
- Python worker 订单认领租约 `tradepulse:execution-order-claim:v1:<orderId>`（会话级 `pg_try_advisory_lock`）继续使用独立命名空间，不属于账户/桶门；准入/交易所快照/下单 HTTP 仍在门外完成。

### 21.2 F-41：计划执行先门后锁与门后重读

- **旧实现问题（送审提交 `5807a3e`）**：`PositionPlanService.doExecute` 先调用 `openingGuard.openingBlockReason(plan)`，`TradePlanOpeningGuard` 内部调 `TradeTaskLock.lock(task)` 对 `trade_tasks` 行取 `FOR NO KEY UPDATE`；之后才经 `paperService.createOrder`→`createRealOrder` 调 `bucketGate.lockAll`。而 `TradeTaskService.disable`/`doEnable`（`enable`）均为先 `bucketGate.lockAll` 后 `tradeTaskLock.lock(task)`。并发时 T1 计划执行持交易行锁等门、T2 停用/启用持门等交易行锁，形成持续到事务结束的锁环；门内 `lock_timeout='3s'` 使正常执行失败（也可能被 PostgreSQL 死锁检测中止一方）。
- **新 `PositionPlanService.doExecute` 流程（开仓路径）**：
  - **门前**仅允许无业务行锁、无写库的读取与准备：读取计划、状态允许检查、判断计划是否已过期、正常未过期路径的 `OrderTokenStore.consume` 令牌消费与令牌参数匹配、`verdictAllowed`、只读 `positionOfBucket` 判断反向持仓；不调用 `openingGuard.openingBlockReason`，不获取 `trade_task`/账户/订单/持仓行锁，不写数据库。过期判定优先于令牌消费：**若门前读取已过期，先按规范键取门并清缓存重读，确认仍过期后在门内落 `EXPIRED` 并 409，不消费令牌；不再过期/归属变化则 409 `PLAN_CHANGED` 失败关闭**。
  - **只平仓分支**：同桶同标的已有反向持仓时返回 `executeReverseSignalCloseOnly`，不取得新增账户/桶门、不调用开仓守卫/任务行锁，保持既有待平单复用、`closePositionShare` 平本交易份额与计划置 `EXECUTED` 语义；过期计划在该分支仍保留既有行为，先调用 `planReconciler.expireImmediately(plan.getId())` 标记 `EXPIRED`，再 409 拒绝，仍不取新增账户/桶门、不调用开仓守卫/任务行锁。`autoExecute` 的反向持仓路径保留既有 DRAFT→APPROVED 审批与只平不开语义。
  - **开仓键解析**：经只读 `openingGuard.currentTradeTask(plan)`（计划自带 `tradeTaskId` 直接查；无归因但带订阅 ID 时按订阅认领同用户同账户交易；均为无锁读取）与 `ExecutionBucketKeyResolver` 解析规范键。有任务时按 `TaskScope` 严格调用 `resolveKeys`（始终纳入任务身份/回退键 `(task.accountId, task.strategyId)` 与任务 `allocationId`、计划 `allocationId`；显式桶行缺失/账户归属不一致/任务或桶缺失失败关闭，返回 409 `PLAN_BUCKET_CHANGED`）；无任务的手动计划若带显式 `allocationId`，经 `findAllocationOwner` 校验桶存在且账户与计划账户一致后加入该桶键，再按 `(plan.accountId, plan.strategyId)` 加入回退键（全无归属时返回空集合）。
  - **取门与清上下文**：调用 `bucketGate.lockAll(gateKeys)`（隐式先取账户门），随后 `entityManager.flush(); entityManager.clear()`；门持有到该执行事务提交/回滚。
  - **门后重读与复核**：用 `require` 重读最新计划并逐项校验：归属字段（`accountId/instrumentId/strategyId/subscriptionId/allocationId/tradeTaskId`）未变化（否则 409 `PLAN_CHANGED`）；状态仍允许执行（人工仅 `APPROVED`；自动 `DRAFT`/`APPROVED`）；未过期（正常未过期路径仍在门后重读校验过期；若过期则在门内用独立事务 `planReconciler.expireImmediately` 落 `EXPIRED` 后 409，门前不写库；门前已过期路径确认仍过期后同样门内落 `EXPIRED` 并 409、不消费令牌，重读不再过期或归属变化则 409 `PLAN_CHANGED` 失败关闭）；按最新计划参数重新匹配已消费令牌（不匹配 400 `ORDER_TOKEN_INVALID`；过期判定优先于令牌校验，过期计划不消费令牌）；重新解析门键并断言为已持门键子集（否则 409 `PLAN_BUCKET_CHANGED`）；重读反向持仓必须不存在/数量为 0（否则 409 `PLAN_POSITION_CHANGED`）；重读 `riskStateService.stateOf` 与 `verdictAllowed`（熔断/冷静期/拦截项仍 422 `RISK_LIMIT_BREACH`）；重读账户与权限 `ensurePermissionAllows`。
  - **守卫在门内、晚于取门**：完成上述复核后才调用 `openingGuard.openingBlockReason(freshPlan)`；内部 `tradeTaskLock.lock(task)` 对 `trade_tasks` 行取 `FOR NO KEY UPDATE`，顺序固定为门 → 交易行锁。若守卫返回拦截原因（如交易已关闭/已暂停 `ACCOUNT_FROZEN`/关联交易不存在/信号早于生效时间），经独立事务 `planReconciler.noteImmediately` 写执行说明并 409，不创建订单。
  - **门内审批与下单**：`autoExecuted=true` 且计划仍 `DRAFT` 时，DRAFT→APPROVED 审批（`freshPlan.moveTo(APPROVED)` + `markApproved` + `planRepository.save`）发生在门内、`openingGuard` 通过之后，不再门前预审批；随后用最新计划字段调用 `paperService.createOrder`。`createOrder`/`createRealOrder` 在同事务重入 `bucketGate.lockAll` 时只可请求已持有同任务/分配门键子集，不得扩键；门内只做最终重评与短数据库读写，不在持门期间发起外部只读预检/HTTP（如需外部查询按 §21.1 在门前完成，或回滚释放门后重取门并按最新状态重验）。订单、`PENDING` 意图、计划 `ORDER_PUBLIC_ID` 回写与 `EXECUTED` 状态同事务同门落库。
  - **幂等分支保持**：既有 `clientOrderId` 幂等返回订单若已撤销/被拒，仍按原语义 `planReconciler.rejectImmediately` 写说明并 409，不重复下单、不把计划置 `EXECUTED`。

**计划执行/锁序入口清单**

| 入口 | 门前（仅无锁读取/键准备/可丢弃预检） | 规范门键与取得 | 门后重读、决策与写入边界 |
| --- | --- | --- | --- |
| `PositionPlanService.execute` / `autoExecute` → `doExecute`（人工/自动/定时；开仓 vs 只平仓） | 读取计划/状态/令牌/结论；只读判断反向持仓；开仓路径经只读 `openingGuard.currentTradeTask` + `ExecutionBucketKeyResolver` 解析 `PLAN_BUCKET_CHANGED` 严格键（任务身份+任务/计划显式桶；缺失/跨账户失败关闭）或无任务手动计划显式桶 owner 校验+`(accountId,strategyId)` 回退/空键；只平仓分支不取额外门/任务锁 | `bucketGate.lockAll(gateKeys)`（隐式先账户门；空键 no-op） | `flush/clear` 重读计划/任务/账户/风险/权限，校验归属/状态/过期/令牌/新键子集/反向持仓；`openingGuard.openingBlockReason` 在门内锁 `trade_task`；DRAFT→APPROVED 审批在守卫后门内；`paperService.createOrder`→`createRealOrder` 重入同门子集不扩键；计划回写与订单/意图同门事务，持门到提交/回滚；只平仓分支走 `executeReverseSignalCloseOnly` |
| `SignalPlanPoller` 派发（`dispatch`） | 只读 `openingGuard.currentTradeTask`、账户/模式与执行模式解析；不持业务行锁 | 本类不直接取门；`autoExecute` → `doExecute` 在开仓路径取统一门，反向只平仓路径不取新增门 | 自动执行、影子/说明记录与 `doExecute` 决策保持既有语义；门/行锁与写入边界完全由 `doExecute` 负责，不在轮询器外层补锁 |
| `TradeTaskService.patch` | 只读定位旧任务与 body 中新账户/策略；`findTaskScope` + `resolveTaskConcernKeys` 纳入旧/新账户策略键，不锁行不写库 | `bucketGate.lockAll(gateKeys)` | `flush/clear` 重读任务并 `tradeTaskLock.lock(task)`（`FOR NO KEY UPDATE`）；后续账户/策略/订阅/执行模式写入同门同事务；不得先锁任务行 |
| `TradeTaskService.doEnable`（含 `enable`/批量恢复） | 只读任务/资格；`findTaskScope` + `resolveTaskConcernKeys`；REAL 资格预检/交易所只读评估在门外独立 `REQUIRES_NEW` 事务完成，失败不门内重发 HTTP | `bucketGate.lockAll(gateKeys)` | `flush/clear` 重读任务复核执行方式/键；先 `AccountMembershipLock`，再 `tradeTaskLock.lock`；校验金额/分配合计与桶额；启用/订阅/桶/执行模式写入同门事务 |
| `TradeTaskService.disable` | 只读任务/意图/持仓与交易所持仓证明/平仓预检（外部只读在门外完成） | `bucketGate.lockAll(gateKeys)`（`resolveDisableOrDeleteKeys`） | `flush/clear` 重读任务并 `tradeTaskLock.lock`；锁定本交易意图 `FOR UPDATE`；模拟单与 PENDING 真实意图订单用 `cancelNewOrder` 条件 CAS；`OPEN/PARTIAL` 仅置 `CANCEL_PENDING`；写入同门事务 |
| `TradeTaskService.delete` | 只读任务与 `resolveDisableOrDeleteKeys` | `bucketGate.lockAll(gateKeys)` | `flush/clear` 重读并 `tradeTaskLock.lock`；复核新键子集（`BUCKET_CHANGED`）；删除任务、释放策略订阅引用、条件删除无引用的分配桶 `allocationRepository.delete` 均在已持门内 |
| `TradeTaskService.importSubscription` / `createImportedTask` | `resolveImportCandidate` 无锁只读；`importSubscription` 用 `importKeysForCandidate` + `lockAll`；`createImportedTask` 只验已持门（`assertHeld`）不自行扩键 | `lockAll(importKeysForCandidate(...))`（`importSubscription` 或冻结外层）；`createImportedTask` 要求已持键包含本次候选键 | 懒导入：`flush/clear` 重读订阅/候选/账户并核键子集，再 `AccountMembershipLock` + 刷新账户 + 幂等检查；冻结导入：冻结事务已持 `lockImportGatesForFreeze` 取得的门/账户门，`createImportedTask` 写 `task.allocation_id` 与导入日志同门；不建桶、不门内 HTTP |
| `TradeTaskService.lockImportGatesForFreeze` | `scanImportKeysForFreeze` 无锁标量扫描用户待导入订阅与账户候选键 | 候选桶门非空：`bucketGate.lockAll(gates)`（隐式账户门）；空：`bucketGate.lockAccount(account.getId())` 覆盖零桶账户 | 立即 `scanImportKeysForFreeze` 复核新键集合为已持门子集，变化 409；返回后调用方（冻结）才取 `AccountMembershipLock`/`tradeTaskLock`；门内无 HTTP |
| `AccountManagementService.freeze` | 读账户并在 `lockImportGatesForFreeze` 取门/账户门；无写库 | 由 `lockImportGatesForFreeze` 统一取得账户+候选桶门（零候选取 `lockAccount`） | `flush/clear` 重读最新账户并复核未冻结；随后 `AccountMembershipLock`、按 id 升序 `tradeTaskLock` 锁开启交易；导入候选（`createImportedTask` 使用已持门）、模拟 NEW 单 `cancelNewOrder` CAS、置账户 `FROZEN`、审计同门事务；LIVE 单不撤销 |
| `PaperService.createRealOrder`（`createOrder` REAL 钩子 / `createRealSubmitIntent`） | 门前只解析任务/显式桶键与外部只读预检（独立 `REQUIRES_NEW`），不产出最终准入；不取业务行锁 | `bucketGate.lockAll(gateKeys)`（任务身份+全部显式桶键） | `flush/clear` 重读任务/平仓目标/键子集（未持新键 `BUCKET_BUDGET_EXCEEDED` 失败关闭）；随后按固定锁序 `trade_tasks FOR SHARE → ExecutionModeLock → 合并意图 FOR UPDATE → accounts/... → positions` 装载并最终重评（无 HTTP）；订单 + `PENDING` 意图同门事务，持门到提交/回滚，重入只接受已持子集 |
| `PaperService.deleteAccount`（含 `force`） | 只读账户与 `resolveAccountKeys` 桶键集合 | 键非空：`bucketGate.lockAll(gateKeys)`；零桶：`bucketGate.lockAccount(account.getId())` | `flush/clear` 重读账户及最新键集合，出现未持新键 409 `ACCOUNT_BUCKET_CHANGED`；再执行启停/持仓/订单检查、级联删除与审计；同门事务 |
| `RealExecutionPermitService.issue` / `consume` | `issue`：阶段 A 在门外独立事务只读评估/录制（交易所事实），可提前拒绝但通过结果不作最终授权；`consume`：先做时间无关结构校验；再按任务/订单/意图显式桶键无锁解析规范键 | 第一处业务行锁前 `bucketGate.lockAll(gateKeys)`（隐式先账户门）；门内 `flush/clear` 并重读 | `issue` 回放阶段 A、重做完整评估/执行模式链，仅通过且新鲜才签发；`consume` 按固定锁序锁 `trade_tasks FOR SHARE` → `ExecutionModeLock` → 合并意图 `FOR UPDATE` → accounts/positions 等，门与行锁取完后统一取最新 `now`，校验过期/新鲜度/金额并在门内 `PENDING→SENDING` CAS；两者门内零 HTTP，超时/死锁映射 BUSY，持门到提交/回滚 |
| `AccountManagementService.unfreeze` / `cash` | 只读账户定位；无写库 | `bucketGate.lockAccount(account.getId())` | `flush/clear` 重读最新账户/连接/现金/分配合计；未冻结/冻结、授权、出金/重置不低于已分配合计等既有校验在门内重做；账户状态/现金/流水/审计同门事务 |
| `StrategyAllocationService.create` / `update` / `delete` | 只读定位账户/策略/目标桶与当前归属；不锁行不写库 | `bucketGate.lockAll(BucketKey(accountId, strategyId))`（隐式先账户门） | `flush/clear` 重读最新账户/策略/桶（update/delete 按 id 重读并核 `accountId`/`strategyId` 未变，变化 409 `BUCKET_CHANGED`）；重读最新现金与 `sumAllocatedByAccount` 后校验总额/暴露/唯一性；写入同门事务，持门到提交/回滚 |
| `StrategyService.delete` | 只读策略与 `allocationRepository.findByStrategyId` 定位绑定桶键 | 有绑定桶时 `bucketGate.lockAll(全部桶键)`（含各账户门）；无桶时不额外取门 | `flush/clear` 重读策略并重查桶键集合，出现未持新键 409 `BUCKET_CHANGED`；随后执行既有回测/信号/订阅/订单解绑/持仓与策略级联清理，同门事务 |
| `PaperPositionService.forceDeletePosition` | 只读账户/持仓并 `resolvePositionKeys`（按持仓桶+任务解析规范键） | `bucketGate.lockAll(gateKeys)`（隐式先账户门；零键 no-op） | `flush/clear` 重读账户/持仓并复核新键子集（`BUCKET_CHANGED`）；写审计并删除持仓同门事务 |

- 仅剩无任务且无资金桶归属的手动计划（及无桶键的 legacy 路径）取得空键集合（`lockAll` 空集 no-op）；不再存在“先持 `trade_task`/账户/订单/持仓业务行锁再取门”的路径。多键入口按全序去重取门且门后复核未出现未持新键。

### 21.3 F-42：账户分配总额口径账户级串行化

- **为什么仅桶键不足**：`StrategyAllocationService.create/update` 校验的是全账户 `sumAllocatedByAccount(accountId) <= account.cash`，而只取 `(accountId, strategyId)` 桶门时同账户不同策略桶互不互斥。反例：账户现金 100、合计 0；策略 A 与策略 B 并发 `create` 各 80，两个事务各自取得不同桶门并读到旧合计 0，均通过 `0+80≤100` 后提交，最终合计 160 超过现金 100。账户门把同账户全部总额/现金写者（分配 create/update/关闭/delete、任务启用/导入/删除释放桶、策略删除级联、账户冻结/解冻/现金调整/删账户、真实执行相关写者与 Python 成交入账）在同一账户键上串行化；`lockAll` 隐式派生账户门使桶域写者自动纳入，`lockAccount` 覆盖零桶账户状态/现金写者；Java/Python 共用同一账户键空间，跨语言变更 `accounts.cash` 的写者也串行。
- **无需新迁移/约束**：不新增表、列、唯一约束或 Flyway 迁移（最高仍 V70）；既有 FK/唯一约束与合法存量数据保持有效，不回填/不改历史数据；总额不变量 `sumAllocatedByAccount <= accounts.cash` 由事务内账户门 + 门后重读最新账户/桶/合计 + 同事务写入保证。`sumAllocatedByAccount` 口径不变：排除 `CLOSED`，`PAUSED` 与 `ACTIVE` 计入合计。
- **Java 写者**：
  - `StrategyAllocationService.create`：先 `lockAll(accountId, strategyId)`（隐式账户门）→ `flush/clear` → 重读账户/策略并核对门控 id（变化 409 `BUCKET_CHANGED`）→ 唯一性检查 → 读取最新 `sumAllocatedByAccount + amount <= cash`（超限保持既有 400 文案「分配总额超出账户现金：已分配 ...，账户现金 ...」）→ 保存分配。门后不复用门前账户/桶/合计旧实体。
  - `StrategyAllocationService.update`：先按目标桶当前账户/策略 `lockAll` → `flush/clear` → 按 id 重读分配并核对 `accountId`/`strategyId` 未变（变化 409 `BUCKET_CHANGED`）→ 重读账户；统一按「最终状态 + 最终金额」计算：`finalAmount` 取请求金额（若提供则校验 >0）否则当前金额；`finalStatus` 取归一化请求状态（若提供）否则当前状态，最终 `CLOSED` 时调用 `requireNoExposure`（有持仓或在途计划不可关闭）；当请求提供金额 **或** 贡献状态变化（含 `CLOSED→ACTIVE/PAUSED` 无金额重开）时重算 `nextTotal = current - previous + newContribution`（`CLOSED` 贡献为 0，非 `CLOSED` 贡献为最终金额），只要最终状态非 `CLOSED` 且 `nextTotal > cash` 即拒绝并保持既有错误文案「分配总额超出账户现金：调整后 ...，账户现金 ...」；`CLOSED→非 CLOSED` 无金额重开按原金额参与总额校验；保存更新。
  - `StrategyAllocationService.delete`：先 `lockAll` → `flush/clear` → 重读并核对归属（`BUCKET_CHANGED`）→ `requireNoExposure`（有持仓或在途计划不可删除）→ 删除；关闭与删除均在同门事务内完成，避免删除/关闭并发 create/update 读出过期合计。
  - `TradeTaskService.doEnable`/`importSubscription`/`createImportedTask`：金额与分配合计校验、`resolveImportAllocation`/`sumAllocatedByAccount` 均在已持账户+桶门内执行；`createImportedTask` 以 `bucketGate.assertHeld(importKeysForCandidate(...))` 防漏门；`delete` 的 `releaseAllocation` 删除桶行与任务删除同门事务；`patch`/`disable` 等任务映射写者不绕过统一账户门。
  - `StrategyService.delete`：若策略绑定资金桶（`findByStrategyId`），先按全部桶键 `lockAll`（含各账户门）→ `flush/clear` → 重读策略与桶键集合，出现未持新键 409 `BUCKET_CHANGED`，再执行既有级联清理；无桶时不额外取门。
  - `AccountManagementService.freeze`：`lockImportGatesForFreeze` 先取候选桶门（`lockAll` 隐式账户门）或零候选时 `lockAccount`；`flush/clear` 重读最新账户并复核未冻结；随后才取 `AccountMembershipLock` 与按 id 升序 `tradeTaskLock`，导入候选、条件撤销 PAPER NEW 单、置账户 `FROZEN`、写审计同门事务。`unfreeze`/`cash` 先 `lockAccount` → `flush/clear` 重读最新账户/连接/分配合计 → 重做未冻结/授权/出金与重置不低于已分配合计等校验后写入。
  - `@DynamicUpdate` 加在 `Account` 实体：使名称/备注/测试账户标记/授权时间等 metadata-only 写者（如账户 `patch`、`test-account`、`authorization` 更新、`updated_at` 等）只更新实际变更列，不会用旧实体把并发修改后的 `cash`/`status` 整行覆盖回去；涉及现金/状态决策的写者仍必须按上述账户门协议执行。
  - `PaperService.deleteAccount`：按 `resolveAccountKeys` 取 `lockAll`，零桶时 `lockAccount`；`flush/clear` 重读并校验 `ACCOUNT_BUCKET_CHANGED` 后级联删除，删除账户/桶/持仓不得绕过账户门。
  - Python：`apply_fill`/`apply_margin_fill` 通过 `lock_execution_accounts` 取账户门后更新 `accounts.cash`；`apply_perp_fill` 通过 `_lock_execution_gates` 先取 hint/派生账户门；`engine`/`liquidation` 各写者在 `load_account_position`/`load_margin_position` 行锁前取账户门（§21.1）。因此 Java 分配/账户写者与 Python 现金/成交写者共享同一账户键串行，不出现跨语言现金与归集合计竞态。

### 21.4 F-43：撤单状态机、条件写与 Python 提交合同

- **旧实现问题（送审提交 `5807a3e`）**：`PaperService.cancelOrder` 无执行门、无行锁，读取订单后仅按内存状态判断 `NEW` 并直接 `setStatus("CANCELLED")`，Hibernate 提交时按 id 发出无版本 `UPDATE orders`；`Order` 无 `@Version`。Python 真实提交在 `mark_submitted` 以 `UPDATE orders SET status='SUBMITTED' ... WHERE id=? AND status='NEW'` CAS `NEW→SUBMITTED` 后才发唯一一次 POST，接受回报再使意图 `UNKNOWN→OPEN` 并绑定 `venue_order_id`。撤单读 `NEW` 后若提交/接受先提交状态，撤单提交会把 `SUBMITTED`/`UNKNOWN`/`OPEN` 覆盖成 `CANCELLED`，出现本地已撤销但交易所已受理/可能成交。
- **新的 `PaperService.cancelOrder` 状态机**：
  - 入口保留订单/账户存在性、归属与授权校验（404/403 语义不变）。
  - 判定 `realDomain = 存在 order_submit_intent || (order.tradeTaskId != null && order.mode 非 PAPER)`。
  - **纸面/非真实域**：不取执行门，直接调用 `OrderRepository.cancelNewOrder(orderId, now)` 条件 CAS（JPQL `update Order set status='CANCELLED', updatedAt=:now where id=:id and status='NEW'`）；影响 0 行即 409（既有「Only NEW orders can be cancelled」/「只有 NEW 状态的订单可以取消」），不覆盖任何并发推进状态；成功后 `flush/clear` 重读并返回最新 `OrderResponse`。
  - **真实域门前键解析**：优先取 `intent.tradeTaskId`，否则 `order.tradeTaskId`；任务 ID 缺失/任务不存在/订单账户与任务归属不一致/意图账户与订单不一致/显式 allocation 缺失或归属不一致一律 409 `ORDER_BUCKET_CHANGED` 失败关闭；以 `explicitAllocationIds(order.allocationId, intent.allocationId, task.allocationId)` 调 `ExecutionBucketKeyResolver.resolveKeys` 解析完整桶键，无锁不写。
  - **取门与门后重读**：`bucketGate.lockAll(gateKeys)`（隐式先账户门）→ `flush/clear` → 重读订单/账户/意图；校验订单归属字段（`accountId/tradeTaskId/strategyId/allocationId`）、意图存在性与身份（id/accountId/tradeTaskId/allocationId）、账户所有权、重解析新键为已持门键子集（归属/意图/键变化分别 409 `ORDER_CHANGED`/`ORDER_BUCKET_CHANGED`）。
  - **门后权威决策与 CAS**：订单必须仍为 `NEW`（否则 409 既有文案）；若存在意图，必须仍为 `PENDING`（否则 409 `INTENT_NOT_CANCELLABLE`，覆盖 `SENDING/UNKNOWN/OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING/BOOKING_HELD/MANUAL_REVIEW/FILLED/REJECTED/CANCELED`）。仅当意图 `PENDING` 时执行 `OrderSubmitIntentRepository.cancelPendingIntent` 条件 CAS `PENDING→CANCELED`（写 `lastReason=USER_CANCELLED`、`updatedAt`，`WHERE id=:id AND state='PENDING'`），随后执行 `OrderRepository.cancelNewOrder` 条件 CAS `NEW→CANCELLED`。任一 CAS 返回 0 行抛出冲突并使整个事务回滚（不留下意图 `CANCELED` 而订单未取消等半截状态，也不回退已先提交者）。成功后 `flush/clear` 重读最新订单/账户返回 `OrderResponse`。
  - **门内无外部 I/O**：不调用交易所 HTTP/撤单接口；在途/已受理真实订单只返回安全冲突，本轮不实现交易所撤单协议；门持有到事务提交/回滚。**不使用 `@Version`**：Python 原生 SQL 不维护版本列，两语言统一使用显式状态谓词条件 CAS。
- **其他 Java 订单状态写者条件化**：
  - `TradeTaskService.disable`：PAPER `NEW` 订单循环改用 `cancelNewOrder` CAS，仅命中时计数；真实任务 `PENDING` 意图对应订单同样用 `cancelNewOrder` CAS，影响 0 行时重读订单——订单仍存在且状态非 `CANCELLED` 则抛 409 `REAL_ORDER_STATE_CHANGED` 使停用事务整体回滚；订单已 `CANCELLED`（并发撤单已生效）或不存在时保持幂等语义；`OPEN/PARTIAL` 意图仍仅按既有流程置 `CANCEL_PENDING`/撤销令牌，不改订单状态；`SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW` 不动。
  - `AccountManagementService.freeze`：`cancelOpenOrders` 对 `PAPER` 且仍 `NEW` 的订单使用 `cancelNewOrder` CAS，仅统计实际命中数；`LIVE` 订单不撤销、继续计入 `liveOpenOrders` 提示。
- **Python 提交合同保持不变**：
  - `db.mark_submitted` 仍以 `UPDATE orders SET status='SUBMITTED', updated_at=NOW() WHERE id=%s AND status='NEW'` 条件 CAS 作为发送前最终门；`real_execution.process_real_order` 写阶段 block d 在 `mark_submitted`/任何订单或意图写锁前调用 `db.acquire_intent_bucket_gate(conn, intent_id)`（非空桶键经 `lock_execution_buckets` 自动先取账户门），门后重读并仅在命中 1 行时继续，否则回滚不发送。
  - `db.mark_submit_prepared`（`SENDING` 且未准备/未开始 → 写 `submit_prepared_at`）与 `db.mark_submit_started`（`SENDING` 已准备 → `UNKNOWN` + `submit_started_at`）各自在更新前取同一规范门（自动含账户门）；Java `RealExecutionPermitService.consume` 在独立事务取统一门做 `PENDING→SENDING` CAS 并消费许可；`_persist_place_result` 接受回报仅在意图仍 `UNKNOWN` 时 CAS `UNKNOWN→OPEN` 并绑定 `venue_order_id`，迟到/拒绝/唯一冲突/人工路径的条件 CAS 保持不变；禁止移除 Python CAS 或把交易所 HTTP 移入门内。
  - **交错矩阵**：

| 时序 | 结果 |
| --- | --- |
| (a) 撤单先取得统一门并提交 `NEW+PENDING → CANCELLED+CANCELED` | 随后 Python `mark_submitted`（先取门等待撤单提交）条件 CAS 对已 `CANCELLED` 返回 0 行并回滚，不发送、零 POST；Java issue/consume 也不能为已 `CANCELED` 意图签发/消费，最终订单 `CANCELLED`、意图 `CANCELED`、交易所无新单 |
| (b) worker 先提交 Java consume `PENDING→SENDING`、或 Python `mark_submitted` 提交 `NEW→SUBMITTED`/`mark_submit_started` 到 `UNKNOWN`、或接受回报 `UNKNOWN→OPEN` 并绑定 | 撤单取得门后重读发现意图非 `PENDING` → 409 `INTENT_NOT_CANCELLABLE`（或订单非 `NEW` → 既有 409）；撤单不提交，最终订单不为 `CANCELLED`，意图与交易所绑定保持一致；已受理在途订单只安全冲突，不本地伪撤销 |
| (c) 纸面/非真实订单并发撤单或其它状态写者 | 不取真实执行门；`cancelNewOrder` CAS 仅订单仍 `NEW` 的一方成功（200 `CANCELLED`），另一方 0 行 409，不覆盖 `SUBMITTED`/`FILLED`/`REJECTED` 等状态 |
| (d) 无意图且无真实任务归属的旧实盘/遗留订单 | 按非真实域只走条件 CAS（不取门），`cancelNewOrder` 只命中 `NEW`，并发已 `SUBMITTED`/其它状态不被覆盖；带非 `PAPER` 交易归属则进入真实域统一门路径 |

- `RealExecutionPermitService.issue`/`consume` 不读取或修改 `orders.status`，只管理意图/许可状态；撤单先提交 `CANCELED` 后 issue/consume 因意图非 `PENDING` 失败关闭，Python `mark_submitted` 条件 CAS 仍是实际外部 POST 前的最终发送门。

### 21.5 验证与边界

- 本轮计划以真实 PostgreSQL + 确定性并发测试覆盖（不使用 `Thread.sleep`/固定延时，使用 `CountDownLatch`、spy/测试钩子、`pg_stat_activity` 等待条件与显式门内/门前屏障）：
  - **F-41**：本轮新增 `F41PlanGateConcurrencyIntegrationTest`，以真实 `PositionPlanService.doExecute` 与 `TradeTaskService.disable`/`enable` 双向交错；覆盖旧 `5807a3e` 的锁环失败证据（锁超时/死锁或明确失败）与新实现线性化完成、无部分状态；覆盖门后任务关闭/暂停/桶归属变化拒绝且零订单/零真实外写；覆盖反向只平仓不取门、不调用开仓守卫、真实下单被阻断。Java 侧保留/更新 `TradeTaskOpeningInterleaveApiTest` 的 gate spy 屏障与 `PositionPlanServiceTest`。
  - **F-42**：本轮新增 `F42AccountAllocationConcurrencyIntegrationTest`，实际覆盖同账户不同策略桶两笔 `create` 各 80/现金 100（恰一方拒绝或按序结果且合计 ≤100）、`create` 与不同桶 `update` 边界 80+20 与 80+21、`CLOSED` 桶无金额 reopen 与 `create` 并发、`delete` 与 `create` 并发、现金 `RESET`/账户 freeze 等待账户门；断言最终 `sumAllocatedByAccount <= cash`、实际并发结果值与无过期合计。该新增类未直接覆盖关闭（close）与 `create`/`update` 并发、任务导入/删除释放桶、Java/Python 混合写者的新并发用例；这些由既有 gate/任务测试与 Python 账户门聚焦/集成测试覆盖，具体统计与结果见第 26 轮实施报告与证据。
  - **F-43**：本轮新增 `F43CancelSubmitConcurrencyIntegrationTest`，覆盖撤单读后被 `mark_submitted`/接受绑定抢先、撤单先成功后 worker CAS 失败零发送、真实 POST 在途时安全 409、纸面条件 CAS、`TradeTaskService.disable`/`AccountManagementService.freeze` 条件 CAS 及旧 `5807a3e` 反例；断言最终订单/意图状态、venue 绑定与外部 POST 计数。
- 旧实现反例（`5807a3e`）失败证据、新实现日志、Java focused/full、Python focused/integration/full 与 Web 回归（若共享合同/前端文案）均在隔离 PostgreSQL、本地回环假服务与测试凭据下执行；本节不声明测试通过数、本轮已完成、可上线或 A 接受，实际测试覆盖与结果见第 26 轮实施报告与 `iterations/026/evidence/`（不构成 A 独立验证）。
- AC-7 保持 `UNVERIFIED`；真实提交总开关默认关闭；不访问真实交易所/测试网，不使用真实凭据或真实资金；不新增迁移（最高 V70）；不改变 D3「仅本交易」、P0 结论或既有已关闭发现的证据与验收标准。
