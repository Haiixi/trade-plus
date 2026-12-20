# R20 主会话：Deepcoin 官方事实核对记录（2026-12-20）

本文件记录 B 在设计前对 Deepcoin 接口事实的核对过程与结论，供评审复核「凭官方文档与 SDK、不凭常识猜」这一约束。核对时间 2026-12-20 20:40–21:55 CST。**全程只读公开资料；没有用任何真实凭据发起请求，没有访问任何交易写接口。**

## 1. 资料来源与可达性

| 来源 | 地址 | 可达方式 | 用途 |
|---|---|---|---|
| 官方文档（英文当前版，页头标 Docs V2） | `https://www.deepcoin.com/docs/<slug>` | 本机直连超时（`curl` 25 s 超时 × 9 页、WebFetch ETIMEDOUT）；经网页阅读器中转可读 | 接口参数、响应字段、状态值、错误码 |
| 官方文档（中文版） | `https://www.deepcoin.com/docs/zh/<slug>` | 同上 | 与英文版交叉核对差异 |
| 官方 SDK（Python） | `github.com/deepcoinapi/openapi_python_example`（默认分支 main，最近推送 2026-06-16） | GitHub 公共 API + raw | 签名实现、路径与参数示例 |
| 官方 SDK（Java） | `github.com/deepcoinapi/openapi_java_example`（2026-06-11） | 同上 | 签名实现交叉核对 |
| 官方 SDK（Go） | `github.com/deepcoinapi/openapi_golang_example`（2026-05-15） | 同上 | 同上 |
| 官方 CLI | `github.com/deepcoinapi/agent-cli`（dcli，Go 源码） | 同上 | 请求构造、信封解析、响应字段名 |
| 官方技能文档 | `github.com/deepcoinapi/agent-skills`（`skills/deepcoin-trade`、`deepcoin-portfolio`） | 同上 | 参数名与读写分类 |
| 官方示例（量化/做市） | `github.com/deepcoinapi/quantTrade`、`deepcoinapi/marketMaker` | 同上 | 持仓响应结构体、按 `clOrdId` 撤单的用法 |
| 官方 hummingbot 镜像 | `github.com/deepcoinapi/hummingbot` | 文件树检索 | 无 Deepcoin 连接器（1884 个文件里 0 命中），未采用 |

已读页面 slug：`DeepCoinTrade/{order,orderByID,finishOrderByID,ordersPendingV2,tradeFills,ordersHistory,cancelOrder}`、`DeepCoinAccount/{accountLeverageInfo,accountPositions,getAccountBalance,getUID}`、`DeepCoinMarket/getBaseInfo`、`errorCode`（en 与 zh 各一遍）。未能读到：鉴权指南正文页（两次网络错误）与限频规则页——签名口径改由三份官方 SDK + dcli 四处实现互相印证。

## 2. 已核实的事实

### 2.1 签名与请求头（Python/Java/Go 三份 SDK + dcli 一致）
- `DC-ACCESS-SIGN = Base64(HMAC-SHA256(secret, timestamp + METHOD + requestPath + rawBody))`；GET 的 `rawBody` 为空；POST 的 `rawBody` 是实际发送的同一字节串（Java SDK `doSign`、Go `auth.Sign`、Python `Util.encode`、dcli 一致）。
- `DC-ACCESS-TIMESTAMP`：ISO8601 毫秒 UTC，Java SDK 格式串 `yyyy-MM-dd'T'HH:mm:ss.SSS'Z'`，Go `2006-01-02T15:04:05.000Z`。
- 头：`DC-ACCESS-KEY`、`DC-ACCESS-SIGN`、`DC-ACCESS-TIMESTAMP`、`DC-ACCESS-PASSPHRASE`；POST 另加 `Content-Type: application/json`。
- 生产基址 `https://api.deepcoin.com`；官方资料里没有测试网或 Demo 入口。
- 查询串：Python SDK 用字典插入顺序、不转义；dcli 用 `url.Values.Encode()`（按键排序）。本项目固定「键按字节序升序、值不转义、值只允许 `^[A-Za-z0-9._~-]*$`」，签名与实际 URL 用同一字符串，两种口径下结果相同。
- 响应信封 `{"code","msg","data"}`，`code` 文档示例为字符串 `"0"`；dcli 用 `fmt.Sprintf("%v", code) != "0"` 判断，兼容数字。

### 2.2 接口（路径、参数、响应）
| 接口 | 事实 | 出处 |
|---|---|---|
| `GET /deepcoin/account/uid` | 无参数；`data` 为对象 `{uid}` | 文档 getUID（en）；dcli `account uid` 作为凭据检查 |
| `GET /deepcoin/account/balances` | `instType` 必填（`SPOT`/`SWAP`）、`ccy` 可选；行 `{ccy,bal,frozenBal,availBal,unrealizedProfit,equity}`，`equity = bal + unrealizedProfit` | 文档 getAccountBalance（en/zh）；dcli |
| `GET /deepcoin/account/positions` | `instType` 必填、`instId` 可选（Python SDK 示例写成 `istId`，是笔误；dcli 与 Go SDK 用 `instId`）；行 `{instType,mgnMode,instId,posId,posSide,pos,avgPx,lever,liqPx,useMargin,mrgPosition,ccy,uTime,cTime}`，`pos` 单位为张 | 文档 accountPositions（zh）；quantTrade `Position` 结构体 |
| `GET /deepcoin/account/leverage-info` | `instId`、`mgnMode`、`mrgPosition` 全必填；`data` 为对象 `{instId,lever,mgnMode,mrgPosition}` | 文档 accountLeverageInfo（zh）；Python SDK |
| `GET /deepcoin/market/instruments` | 公开接口；`instType` 必填、`instId`/`uly` 可选；行含 `ctVal,ctValCcy,lever,tickSz,lotSz,minSz,ctType,state,maxLmtSz,maxMktSz,baseCcy,quoteCcy`；示例 BTC-USDT-SWAP：`ctVal 0.001`、`lotSz 1`、`minSz 1`、`tickSz 0.1`、`lever 125`、`maxLmtSz/maxMktSz 200000` | 文档 getBaseInfo（zh）；dcli |
| `POST /deepcoin/trade/order` | 必填 `instId,tdMode,side,ordType,sz`；SWAP 必填 `posSide`(long/short)、`mrgPosition`(merge/split)；`clOrdId` 字母（区分大小写）+数字 1–20 位；`px` 仅 limit/post_only；`reduceOnly` boolean 默认 false，仅适用于合约/永续多空模式；`tgtCcy` 仅现货；`ccy` 仅单币种保证金全仓。响应 `data` 为对象 `{ordId,clOrdId,tag,sCode,sMsg}`，`sCode` `"0"` 成功 | 文档 order（en/zh） |
| 官方下单示例四个组合 | 全部 `tdMode=cross`、`mrgPosition=merge`、**不带 reduceOnly**：开多 `buy/long`、平多 `sell/long`、开空 `sell/short`、平空 `buy/short` | 文档 order（en/zh） |
| `GET /deepcoin/trade/orderByID` | `instId`、`ordId` 全必填；`data` 为数组（至多 1 个订单对象） | 文档 orderByID（en/zh）；三份 SDK；dcli |
| `GET /deepcoin/trade/finishOrderByID` | 同上，查历史单 | 文档 finishOrderByID（zh）；SDK |
| `GET /deepcoin/trade/v2/orders-pending` | `index` 必填、`limit` ≤100 默认 30、`ordId` 可选；`instId` 中文版必填、英文版可省；行含 `clOrdId` | 文档 ordersPendingV2（en/zh）；SDK |
| `GET /deepcoin/trade/fills` | `instType` 必填；`instId,ordId,after,before,begin,end,limit` 可选；行 `{instType,instId,tradeId,ordId,clOrdId,billId,tag,fillPx,fillSz,side,posSide,execType,feeCcy,fee,ts}`；`fillSz` 单位为张；**没有盈亏字段** | 文档 tradeFills（en/zh）；dcli |
| `GET /deepcoin/trade/orders-history` | `instType` 必填；`state` 取值 `canceled`/`filled`；行含 `clOrdId` | 文档 ordersHistory（zh）；dcli |
| `POST /deepcoin/trade/cancel-order` | `instId` 必填；`ordId`/`clOrdId` 二选一，同时给优先 `ordId`；`clOrdId` 需 `^[A-Za-z0-9]{1,20}$`；响应 `{ordId,clOrdId,sCode,sMsg}` | 文档 cancelOrder（en/zh）；quantTrade 用 `clOrdId` 撤单 |
| 订单状态 | `live`（等待成交）、`partially_filled`（部分成交）、`filled`（完全成交）、`canceled`（撤单成功） | 文档 order（en）、ordersHistory（zh） |
| 订单对象字段 | `ordId,clOrdId,px,sz,pnl,ordType,side,posSide,tdMode,accFillSz,fillPx,tradeId,fillSz,fillTime,avgPx,state,lever,feeCcy,fee,rebateCcy,rebate,category,uTime,cTime` 等 | 文档 orderByID / ordersHistory |
| 限频 | 下单、撤单、成交明细、未成交列表、查单、持仓、余额均 1 次/秒 | 各页「Request frequency limit: 1/1s」 |

### 2.3 错误码（文档 `errorCode`，en 与 zh 一致）
| 码 | HTTP | 含义 |
|---|---|---|
| 50100 | 400 | API 已被冻结 |
| 50101 | 401 | APIKey 与当前环境不匹配 |
| 50102 | 401 | 请求时间戳过期 |
| 50103 | 401 | `DC-ACCESS-KEY` 头为空 |
| 50104 | 401 | `DC-ACCESS-PASSPHRASE` 头为空 |
| 50105 | 401 | `DC-ACCESS-PASSPHRASE` 错误 |
| 50106 | 401 | `DC-ACCESS-SIGN` 头为空 |
| 50107 | 401 | `DC-ACCESS-TIMESTAMP` 头为空 |
| 50108 / 50109 | 401 | 券商 ID / 域名不存在 |
| 50110 | 401 | 无效的 IP |
| 50111 | 401 | 无效的签名 |
| 50112 | 401 | 无效的 `DC-ACCESS-TIMESTAMP` |
| 50113 | 401 | 无效的 `DC-ACCESS-KEY` |
| 50114 | 401 | 无效的授权 |
| 50115 | 405 | 无效的请求类型 |

### 2.4 跨语言签名测试向量（测试用假密钥 `r20-test-secret-key`，不是真实凭据）
时间戳 `2026-12-20T12:00:00.123Z`：
- GET `/deepcoin/account/uid` → `gfewUSG3mMPAJxb7pGAuKAfh27E7ESPRCN70w+DlpC4=`
- GET `/deepcoin/account/positions?instId=BTC-USDT-SWAP&instType=SWAP` → `opoj3qtfqvd8q3wGxOJAH+6OubaPSoip6N9k9m6ZhxU=`
- POST `/deepcoin/trade/order`，body `{"clOrdId":"TP000000123ABC000000456","instId":"BTC-USDT-SWAP","mrgPosition":"merge","ordType":"market","posSide":"long","side":"buy","sz":"3","tdMode":"cross"}` → `QaKyJThLECTdvHYevV52hR2qP7F7IoxK4gMoFqnVxMo=`

Java 与 Python 两侧的签名实现都断言这组向量（跨语言一致性的证据之一）。

## 3. 核对中发现的不一致、未核实项与处理

| 事项 | 现状 | 本轮处理 |
|---|---|---|
| 按客户单号查单 | 英文当前版文档写 `GET /deepcoin/trade/order?instId&ordId|clOrdId`（支持 `clOrdId`，历史优先）；中文文档与四种官方 SDK 都是 `orderByID` 且只收 `ordId` | 只实现 SDK 口径的 `orderByID`；未知单恢复改用行内带 `clOrdId` 的三个接口（未成交列表、成交明细、历史订单）。不依赖未在 SDK 中出现的接口 |
| 平仓是否带 `reduceOnly` | 官方四个开平示例都不带；merge 模式下的行为未核实 | 平仓请求不带 `reduceOnly`，与官方示例逐字段一致；平仓前核对交易所持仓张数 |
| 下单 `sz` 的单位 | 文档未明写，但持仓 `pos` 与成交 `fillSz` 都写明「张」，下单示例与之一致 | `sz` 一律按整数张发送；回执张数与本地不一致时暂停入账 |
| 手续费币种与盈亏 | 成交明细有 `feeCcy`，没有盈亏字段 | 只支持 `feeCcy = USDT`，其它币种暂停入账并保留原始回执；已实现盈亏按方向与均价差本地计算 |
| ETH-USDT-SWAP 规格 | 提示词说明未由 A 联网核对；本轮也没有单独取到 | 生产代码按 `instruments` 返回解析，不硬编码；测试夹具用合理值 |
| 测试网 | 官方资料无测试网或 Demo 入口 | 非 MAINNET 的 Deepcoin 连接校验直接判 `VENUE_NETWORK_UNSUPPORTED`，不拿生产基址去校验 TESTNET 连接 |
| 时间戳有效窗口 | 未取到 | 不影响实现（始终取当前时间）；`50102/50112` 归类为 `TIMESTAMP_REJECTED` |
| 私有 WebSocket | 文档建议用它获得更快的状态变化 | 本轮不接；状态与成交全部走 REST 轮询对账，遵守 1 次/秒限频 |

## 4. 没有做的事（如实列出）

- 没有对 `api.deepcoin.com` 发起任何请求（包括只读）；没有使用用户提供的真实凭据。
- 没有读取到鉴权指南正文页与限频规则页；签名口径靠四处官方实现互证。
- 上述事实来自公开文档与官方示例代码，**没有在真实交易所上验证**；字段或行为若与线上不一致，只能在下一次联网核对或测试环境联调时发现，这也是 AC-7 仍为未验证的原因之一。
