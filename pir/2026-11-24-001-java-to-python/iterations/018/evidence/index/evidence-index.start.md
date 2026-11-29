# Java HTTP 映射证据索引（起点快照 as-of 17）

- 总计 **100** 个映射（19 个控制器；/api/v1 96、/internal/v1 4）
- 状态：measured 2、partial 93、pending 5
- Python 已注册 31/100（backlog 69）；dual_verified 2
- 清单 SHA-256 `09c6c5db3f633b06f1363ef9813e0b3877c867dda8fe5fd2a9dfca8d952f89e4`
- Java 源树摘要 `c63938e82a4bcd70…`

状态判定：measured=存在可复跑 replay 证据（脚本与结果记录均真实存在，java-baseline 需 PASS+双克隆）；partial=有 Java 测试或 probe/test-run 类证据但无可复跑记录；pending=两者皆无。字段含义见同目录 README.md。

| 方法 | 路径 | 控制器 | 处理方法 | 身份 | 状态 | Python 已注册 | 双端已对照 | 证据 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| POST | `/api/v1/agent/chat/completions` | AgentController | chatCompletions | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/agent/chat/completions/stream` | AgentController | chatCompletionsStream | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/agent/prompt-presets` | AgentController | listPromptPresets | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/agent/sessions` | AgentController | listSessions | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/agent/sessions` | AgentController | createSession | jwt | **partial** | 否 | 否 | — |
| DELETE | `/api/v1/agent/sessions/{publicId}` | AgentController | deleteSession | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/agent/sessions/{publicId}/messages` | AgentController | listMessages | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/agent/sessions/{publicId}/messages` | AgentController | appendMessage | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/agent/settings` | AgentController | getSettings | jwt | **partial** | 否 | 否 | — |
| PUT | `/api/v1/agent/settings` | AgentController | putSettings | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/agent/tools` | AgentController | listTools | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/agent/tools/{name}` | AgentController | invokeTool | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/auth/change-password` | AuthController | changePassword | jwt | **pending** | 是 | 否 | ev-018-java-baseline |
| POST | `/api/v1/auth/login` | AuthController | login | anonymous | **partial** | 是 | 否 | ev-018-java-baseline |
| POST | `/api/v1/auth/logout` | AuthController | logout | jwt | **partial** | 是 | 否 | ev-018-java-baseline |
| POST | `/api/v1/auth/logout-all` | AuthController | logoutAll | jwt | **partial** | 是 | 否 | ev-018-java-baseline |
| GET | `/api/v1/auth/me` | AuthController | me | jwt | **partial** | 是 | 否 | ev-004-local-pg16、ev-018-java-baseline |
| POST | `/api/v1/auth/refresh` | AuthController | refresh | anonymous | **partial** | 是 | 否 | ev-004-local-pg16、ev-018-java-baseline |
| POST | `/api/v1/auth/register` | AuthController | register | anonymous | **partial** | 是 | 否 | ev-004-local-pg16、ev-018-java-baseline |
| GET | `/api/v1/backtests` | BacktestController | list | jwt | **partial** | 是 | 否 | — |
| POST | `/api/v1/backtests` | BacktestController | create | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/backtests/{publicId}` | BacktestController | get | jwt | **partial** | 是 | 否 | — |
| POST | `/api/v1/backtests/{publicId}/cancel` | BacktestController | cancel | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/backtests/{publicId}/equity` | BacktestController | equity | jwt | **pending** | 否 | 否 | — |
| GET | `/api/v1/backtests/{publicId}/result` | BacktestController | result | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/custom-indicators` | CustomIndicatorController | list | jwt | **partial** | 是 | 否 | — |
| POST | `/api/v1/custom-indicators` | CustomIndicatorController | create | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/custom-indicators/builtins` | CustomIndicatorController | builtins | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/custom-indicators/builtins/{key}/template` | CustomIndicatorController | cloneTemplate | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/custom-indicators/transpile` | CustomIndicatorController | transpile | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/custom-indicators/validate` | CustomIndicatorController | validate | jwt | **partial** | 否 | 否 | — |
| DELETE | `/api/v1/custom-indicators/{publicId}` | CustomIndicatorController | delete | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/custom-indicators/{publicId}` | CustomIndicatorController | get | jwt | **partial** | 是 | 否 | ev-007-java-indicator-uuid、ev-006-java-watchlist-media |
| PUT | `/api/v1/custom-indicators/{publicId}` | CustomIndicatorController | update | jwt | **partial** | 否 | 否 | ev-007-java-indicator-uuid |
| GET | `/api/v1/custom-indicators/{publicId}/series` | CustomIndicatorController | series | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/exchange/connections` | ExchangeConnectionController | list | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/exchange/connections` | ExchangeConnectionController | create | jwt | **partial** | 否 | 否 | — |
| DELETE | `/api/v1/exchange/connections/{publicId}` | ExchangeConnectionController | delete | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/exchange/connections/{publicId}` | ExchangeConnectionController | get | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/exchange/connections/{publicId}/verify` | ExchangeConnectionController | verify | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/marketdata/candles` | CandleController | list | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/marketdata/categories` | CategoryController | list | jwt | **partial** | 是 | 否 | — |
| POST | `/api/v1/marketdata/categories` | CategoryController | create | jwt | **partial** | 是 | 否 | ev-007-java-category-binding |
| DELETE | `/api/v1/marketdata/categories/{categoryId}` | CategoryController | delete | jwt | **partial** | 是 | 否 | — |
| PATCH | `/api/v1/marketdata/categories/{categoryId}` | CategoryController | update | jwt | **partial** | 是 | 否 | — |
| GET | `/api/v1/marketdata/categories/{categoryId}/instruments` | CategoryController | listInstruments | jwt | **partial** | 是 | 否 | — |
| POST | `/api/v1/marketdata/categories/{categoryId}/instruments` | CategoryController | addInstruments | jwt | **partial** | 是 | 否 | ev-007-java-category-binding |
| DELETE | `/api/v1/marketdata/categories/{categoryId}/instruments/{instrumentId}` | CategoryController | removeInstrument | jwt | **partial** | 是 | 否 | — |
| GET | `/api/v1/marketdata/cn-trend` | CnTrendController | getTrend | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/marketdata/import/csv` | ImportController | importCsv | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/marketdata/indicators` | IndicatorController | get | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/marketdata/indicators/recompute` | IndicatorController | listRecomputeJobs | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/marketdata/indicators/recompute` | IndicatorController | recompute | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/marketdata/indicators/recompute/{jobId}` | IndicatorController | getRecomputeJob | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/marketdata/indicators/recompute/{jobId}/cancel` | IndicatorController | cancelRecompute | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/marketdata/instruments` | InstrumentController | list | jwt | **partial** | 是 | 否 | ev-004-local-pg16、ev-005-java-binding-page、ev-006-java-long-filters |
| GET | `/api/v1/marketdata/instruments/{instrumentId}` | InstrumentController | get | jwt | **partial** | 是 | 否 | — |
| POST | `/api/v1/marketdata/sync/cn` | SyncController | syncCn | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/marketdata/sync/crypto` | SyncController | syncCrypto | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/paper/accounts` | PaperController | listAccounts | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/paper/accounts` | PaperController | createAccount | jwt | **partial** | 否 | 否 | — |
| DELETE | `/api/v1/paper/accounts/{publicId}` | PaperController | deleteAccount | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/paper/accounts/{publicId}` | PaperController | getAccount | jwt | **partial** | 否 | 否 | — |
| PATCH | `/api/v1/paper/accounts/{publicId}` | PaperController | updateAccount | jwt | **partial** | 否 | 否 | — |
| PUT | `/api/v1/paper/accounts/{publicId}/risk` | PaperController | updateRisk | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/paper/accounts/{publicId}/stats` | PaperController | getAccountStats | jwt | **pending** | 否 | 否 | — |
| GET | `/api/v1/paper/orders` | PaperController | listOrders | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/paper/orders` | PaperController | createOrder | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/paper/orders/{publicId}/cancel` | PaperController | cancelOrder | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/strategies` | StrategyController | list | jwt | **partial** | 是 | 否 | — |
| POST | `/api/v1/strategies` | StrategyController | create | jwt | **partial** | 否 | 否 | ev-005-java-binding-uuid-long |
| GET | `/api/v1/strategies/{publicId}` | StrategyController | get | jwt | **partial** | 是 | 否 | ev-005-java-binding-uuid-long |
| PUT | `/api/v1/strategies/{publicId}/execution` | StrategyController | updateExecution | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/strategies/{publicId}/pause` | StrategyController | pause | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/strategies/{publicId}/resume` | StrategyController | resume | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/strategies/{publicId}/signals` | StrategyController | listSignals | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/strategies/{publicId}/versions` | StrategyController | addVersion | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/strategy-books` | StrategyBookController | list | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/strategy-books` | StrategyBookController | create | jwt | **partial** | 否 | 否 | — |
| DELETE | `/api/v1/strategy-books/{publicId}` | StrategyBookController | delete | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/strategy-books/{publicId}` | StrategyBookController | get | jwt | **partial** | 否 | 否 | — |
| PATCH | `/api/v1/strategy-books/{publicId}` | StrategyBookController | update | jwt | **partial** | 否 | 否 | — |
| PUT | `/api/v1/strategy-books/{publicId}/members` | StrategyBookController | replaceMembers | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/strategy-books/{publicId}/signals` | StrategyBookController | listSignals | jwt | **pending** | 否 | 否 | — |
| GET | `/api/v1/strategy-subscriptions` | StrategySubscriptionController | list | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/strategy-subscriptions` | StrategySubscriptionController | create | jwt | **partial** | 否 | 否 | — |
| DELETE | `/api/v1/strategy-subscriptions/{publicId}` | StrategySubscriptionController | delete | jwt | **partial** | 否 | 否 | — |
| PATCH | `/api/v1/strategy-subscriptions/{publicId}` | StrategySubscriptionController | patch | jwt | **partial** | 否 | 否 | — |
| PUT | `/api/v1/strategy-subscriptions/{publicId}/execution` | StrategySubscriptionController | updateExecution | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/watchlists/groups` | WatchlistController | listGroups | jwt | **partial** | 是 | 否 | ev-005-local-pg16 |
| POST | `/api/v1/watchlists/groups` | WatchlistController | createGroup | jwt | **partial** | 是 | 否 | ev-006-java-watchlist-media、ev-005-local-pg16 |
| DELETE | `/api/v1/watchlists/groups/{groupId}` | WatchlistController | deleteGroup | jwt | **partial** | 是 | 否 | — |
| PATCH | `/api/v1/watchlists/groups/{groupId}` | WatchlistController | updateGroup | jwt | **partial** | 是 | 否 | ev-005-java-binding-uuid-long、ev-006-java-long-filters |
| GET | `/api/v1/watchlists/groups/{groupId}/items` | WatchlistController | listItems | jwt | **partial** | 是 | 否 | ev-005-java-binding-uuid-long、ev-006-java-long-filters |
| POST | `/api/v1/watchlists/groups/{groupId}/items` | WatchlistController | addItem | jwt | **partial** | 是 | 否 | ev-005-local-pg16 |
| DELETE | `/api/v1/watchlists/groups/{groupId}/items/{instrumentId}` | WatchlistController | removeItem | jwt | **partial** | 是 | 否 | — |
| POST | `/internal/v1/marketdata/binance-futures/candles` | BinanceFuturesIngestController | ingest | hmac-ingest | **partial** | 否 | 否 | ev-018-java-baseline |
| GET | `/internal/v1/marketdata/binance-futures/checkpoints` | BinanceFuturesIngestController | checkpoints | hmac-ingest | **pending** | 否 | 否 | ev-018-java-baseline |
| POST | `/internal/v1/marketdata/crypto/candles` | CryptoIngestController | ingest | hmac-ingest | **measured** | 是 | 是 | ev-008-compare-java、ev-009-ingest-suite、ev-015-checkpoints-suite、ev-018-java-baseline |
| POST | `/internal/v1/marketdata/crypto/checkpoints` | CryptoIngestController | checkpoints | hmac-ingest | **measured** | 是 | 是 | ev-015-checkpoints-suite、ev-016-probe-checkpoints、ev-016-reviewer-checkpoints、ev-017-probe-duplicates、ev-018-java-baseline |

## 按控制器分组的状态

| 分组 | measured | partial | pending | 合计 |
| --- | ---: | ---: | ---: | ---: |
| agent | 0 | 12 | 0 | 12 |
| auth | 0 | 6 | 1 | 7 |
| custom-indicator | 0 | 10 | 0 | 10 |
| ingest | 2 | 1 | 1 | 4 |
| marketdata | 0 | 26 | 0 | 26 |
| paper-exchange | 0 | 14 | 1 | 15 |
| strategy | 0 | 24 | 2 | 26 |

## 缺口明细（partial/pending）

| 映射 | 状态 | 缺口 |
| --- | --- | --- |
| POST /api/v1/agent/chat/completions | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/agent/chat/completions/stream | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/agent/prompt-presets | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/agent/sessions | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/agent/sessions | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| DELETE /api/v1/agent/sessions/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/agent/sessions/{publicId}/messages | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/agent/sessions/{publicId}/messages | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/agent/settings | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| PUT /api/v1/agent/settings | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/agent/tools | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/agent/tools/{name} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/auth/change-password | pending | 缺可复放的 Java 行为样本：待第 18 轮 Java 基线回放（ev-018-java-baseline）落地，且当前无 Java HTTP 级测试 |
| POST /api/v1/auth/login | partial | 缺可复放的 Java 行为样本：待第 18 轮 Java 基线回放（ev-018-java-baseline）落地 |
| POST /api/v1/auth/logout | partial | 缺可复放的 Java 行为样本：待第 18 轮 Java 基线回放（ev-018-java-baseline）落地 |
| POST /api/v1/auth/logout-all | partial | 缺可复放的 Java 行为样本：待第 18 轮 Java 基线回放（ev-018-java-baseline）落地 |
| GET /api/v1/auth/me | partial | 缺可复放的 Java 行为样本：待第 18 轮 Java 基线回放（ev-018-java-baseline）落地 |
| POST /api/v1/auth/refresh | partial | 缺可复放的 Java 行为样本：待第 18 轮 Java 基线回放（ev-018-java-baseline）落地 |
| POST /api/v1/auth/register | partial | 缺可复放的 Java 行为样本：待第 18 轮 Java 基线回放（ev-018-java-baseline）落地 |
| GET /api/v1/backtests | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/backtests | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/backtests/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/backtests/{publicId}/cancel | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/backtests/{publicId}/equity | pending | 缺可定位的 Java 行为样本：无 Java HTTP 级测试，也无 probe/test-run/sql-sample/python-unit 类证据 |
| GET /api/v1/backtests/{publicId}/result | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/custom-indicators | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/custom-indicators | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/custom-indicators/builtins | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/custom-indicators/builtins/{key}/template | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/custom-indicators/transpile | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/custom-indicators/validate | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| DELETE /api/v1/custom-indicators/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/custom-indicators/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| PUT /api/v1/custom-indicators/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/custom-indicators/{publicId}/series | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/exchange/connections | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/exchange/connections | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| DELETE /api/v1/exchange/connections/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/exchange/connections/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/exchange/connections/{publicId}/verify | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/candles | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/categories | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/marketdata/categories | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| DELETE /api/v1/marketdata/categories/{categoryId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| PATCH /api/v1/marketdata/categories/{categoryId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/categories/{categoryId}/instruments | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/marketdata/categories/{categoryId}/instruments | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| DELETE /api/v1/marketdata/categories/{categoryId}/instruments/{instrumentId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/cn-trend | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/marketdata/import/csv | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/indicators | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/indicators/recompute | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/marketdata/indicators/recompute | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/indicators/recompute/{jobId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/marketdata/indicators/recompute/{jobId}/cancel | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/instruments | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/instruments/{instrumentId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/marketdata/sync/cn | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/marketdata/sync/crypto | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/paper/accounts | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/paper/accounts | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| DELETE /api/v1/paper/accounts/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/paper/accounts/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| PATCH /api/v1/paper/accounts/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| PUT /api/v1/paper/accounts/{publicId}/risk | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/paper/accounts/{publicId}/stats | pending | 缺可定位的 Java 行为样本：无 Java HTTP 级测试，也无 probe/test-run/sql-sample/python-unit 类证据 |
| GET /api/v1/paper/orders | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/paper/orders | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/paper/orders/{publicId}/cancel | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/strategies | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/strategies | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/strategies/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| PUT /api/v1/strategies/{publicId}/execution | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/strategies/{publicId}/pause | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/strategies/{publicId}/resume | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/strategies/{publicId}/signals | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/strategies/{publicId}/versions | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/strategy-books | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/strategy-books | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| DELETE /api/v1/strategy-books/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/strategy-books/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| PATCH /api/v1/strategy-books/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| PUT /api/v1/strategy-books/{publicId}/members | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/strategy-books/{publicId}/signals | pending | 缺可定位的 Java 行为样本：无 Java HTTP 级测试，也无 probe/test-run/sql-sample/python-unit 类证据 |
| GET /api/v1/strategy-subscriptions | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/strategy-subscriptions | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| DELETE /api/v1/strategy-subscriptions/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| PATCH /api/v1/strategy-subscriptions/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| PUT /api/v1/strategy-subscriptions/{publicId}/execution | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/watchlists/groups | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/watchlists/groups | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| DELETE /api/v1/watchlists/groups/{groupId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| PATCH /api/v1/watchlists/groups/{groupId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/watchlists/groups/{groupId}/items | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/watchlists/groups/{groupId}/items | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| DELETE /api/v1/watchlists/groups/{groupId}/items/{instrumentId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /internal/v1/marketdata/binance-futures/candles | partial | 缺可复放的 Java 行为样本：待第 18 轮 Java 基线回放（ev-018-java-baseline）落地 |
| GET /internal/v1/marketdata/binance-futures/checkpoints | pending | 缺可复放的 Java 行为样本：待第 18 轮 Java 基线回放（ev-018-java-baseline）落地，且当前无 Java HTTP 级测试 |
