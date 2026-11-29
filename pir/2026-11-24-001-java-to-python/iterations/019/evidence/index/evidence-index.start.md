# Java HTTP 映射证据索引（起点快照 as-of 18）

- 总计 **100** 个映射（19 个控制器；/api/v1 96、/internal/v1 4）
- 状态：measured 2、partial 88、pending 10
- Python 已注册 31/100（backlog 69）；dual_verified 2
- 清单 SHA-256 `09c6c5db3f633b06f1363ef9813e0b3877c867dda8fe5fd2a9dfca8d952f89e4`
- Java 源树摘要 `c63938e82a4bcd70…`
- tradepulse_runtime `runtime/python/tradepulse_runtime/__init__.py`

状态判定（由登记库派生，校验器独立重算）：measured=存在 record_status=PASS 的 replay 证据（声明通过标记与结果文件一一对应，java-baseline 另需指针 PASS+双克隆步骤/断言）；partial=有 direct/indirect Java 测试或有覆盖该映射的 probe/test-run 类证据；pending=两者皆无。字段含义与规则见同目录 README.md。

| 方法 | 路径 | 控制器 | 处理方法 | 响应 DTO | 身份 | 状态 | Python 已注册 | 双端已对照 | 证据 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| POST | `/api/v1/agent/chat/completions` | AgentController | chatCompletions | ChatCompletionResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/agent/chat/completions/stream` | AgentController | chatCompletionsStream | SseEmitter | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/agent/prompt-presets` | AgentController | listPromptPresets | PromptPresetListResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/agent/sessions` | AgentController | listSessions | AgentSessionListResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/agent/sessions` | AgentController | createSession | AgentSessionResponse | jwt | **partial** | 否 | 否 | — |
| DELETE | `/api/v1/agent/sessions/{publicId}` | AgentController | deleteSession | 无响应体 | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/agent/sessions/{publicId}/messages` | AgentController | listMessages | AgentMessageListResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/agent/sessions/{publicId}/messages` | AgentController | appendMessage | AgentMessageResponse | jwt | **pending** | 否 | 否 | — |
| GET | `/api/v1/agent/settings` | AgentController | getSettings | AgentSettingsResponse | jwt | **partial** | 否 | 否 | — |
| PUT | `/api/v1/agent/settings` | AgentController | putSettings | AgentSettingsResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/agent/tools` | AgentController | listTools | ToolListResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/agent/tools/{name}` | AgentController | invokeTool | Object | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/auth/change-password` | AuthController | changePassword | 无响应体 | jwt | **partial** | 是 | 否 | ev-018-java-baseline、ev-019-java-baseline |
| POST | `/api/v1/auth/login` | AuthController | login | TokenResponse | anonymous | **partial** | 是 | 否 | ev-018-java-baseline、ev-019-java-baseline |
| POST | `/api/v1/auth/logout` | AuthController | logout | 无响应体 | jwt | **partial** | 是 | 否 | ev-018-java-baseline、ev-019-java-baseline |
| POST | `/api/v1/auth/logout-all` | AuthController | logoutAll | 无响应体 | jwt | **partial** | 是 | 否 | ev-018-java-baseline、ev-019-java-baseline |
| GET | `/api/v1/auth/me` | AuthController | me | UserResponse | jwt | **partial** | 是 | 否 | ev-004-local-pg16、ev-018-java-baseline、ev-019-java-baseline |
| POST | `/api/v1/auth/refresh` | AuthController | refresh | TokenResponse | anonymous | **partial** | 是 | 否 | ev-004-local-pg16、ev-018-java-baseline、ev-019-java-baseline |
| POST | `/api/v1/auth/register` | AuthController | register | TokenResponse | anonymous | **partial** | 是 | 否 | ev-004-local-pg16、ev-018-java-baseline、ev-019-java-baseline |
| GET | `/api/v1/backtests` | BacktestController | list | BacktestJobListResponse | jwt | **partial** | 是 | 否 | — |
| POST | `/api/v1/backtests` | BacktestController | create | BacktestJobResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/backtests/{publicId}` | BacktestController | get | BacktestJobResponse | jwt | **pending** | 是 | 否 | — |
| POST | `/api/v1/backtests/{publicId}/cancel` | BacktestController | cancel | BacktestJobResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/backtests/{publicId}/equity` | BacktestController | equity | EquityListResponse | jwt | **pending** | 否 | 否 | — |
| GET | `/api/v1/backtests/{publicId}/result` | BacktestController | result | BacktestResultResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/custom-indicators` | CustomIndicatorController | list | List<CustomIndicatorResponse> | jwt | **pending** | 是 | 否 | — |
| POST | `/api/v1/custom-indicators` | CustomIndicatorController | create | CustomIndicatorResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/custom-indicators/builtins` | CustomIndicatorController | builtins | List<BuiltinIndicatorCatalog.BuiltinIndicator> | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/custom-indicators/builtins/{key}/template` | CustomIndicatorController | cloneTemplate | Map<String, Object> | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/custom-indicators/transpile` | CustomIndicatorController | transpile | Map<String, Object> | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/custom-indicators/validate` | CustomIndicatorController | validate | Map<String, Object> | jwt | **partial** | 否 | 否 | — |
| DELETE | `/api/v1/custom-indicators/{publicId}` | CustomIndicatorController | delete | 无响应体 | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/custom-indicators/{publicId}` | CustomIndicatorController | get | CustomIndicatorResponse | jwt | **partial** | 是 | 否 | ev-007-java-indicator-uuid、ev-006-java-watchlist-media |
| PUT | `/api/v1/custom-indicators/{publicId}` | CustomIndicatorController | update | CustomIndicatorResponse | jwt | **partial** | 否 | 否 | ev-007-java-indicator-uuid |
| GET | `/api/v1/custom-indicators/{publicId}/series` | CustomIndicatorController | series | CustomIndicatorSeriesResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/exchange/connections` | ExchangeConnectionController | list | ConnectionListResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/exchange/connections` | ExchangeConnectionController | create | ConnectionResponse | jwt | **partial** | 否 | 否 | — |
| DELETE | `/api/v1/exchange/connections/{publicId}` | ExchangeConnectionController | delete | 无响应体 | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/exchange/connections/{publicId}` | ExchangeConnectionController | get | ConnectionResponse | jwt | **pending** | 否 | 否 | — |
| POST | `/api/v1/exchange/connections/{publicId}/verify` | ExchangeConnectionController | verify | ConnectionResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/marketdata/candles` | CandleController | list | CandleListResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/marketdata/categories` | CategoryController | list | CategoryListResponse | jwt | **partial** | 是 | 否 | — |
| POST | `/api/v1/marketdata/categories` | CategoryController | create | CategoryResponse | jwt | **partial** | 是 | 否 | ev-007-java-category-binding |
| DELETE | `/api/v1/marketdata/categories/{categoryId}` | CategoryController | delete | 无响应体 | jwt | **partial** | 是 | 否 | — |
| PATCH | `/api/v1/marketdata/categories/{categoryId}` | CategoryController | update | CategoryResponse | jwt | **partial** | 是 | 否 | — |
| GET | `/api/v1/marketdata/categories/{categoryId}/instruments` | CategoryController | listInstruments | PageResponse<InstrumentResponse> | jwt | **partial** | 是 | 否 | — |
| POST | `/api/v1/marketdata/categories/{categoryId}/instruments` | CategoryController | addInstruments | 无响应体 | jwt | **partial** | 是 | 否 | ev-007-java-category-binding |
| DELETE | `/api/v1/marketdata/categories/{categoryId}/instruments/{instrumentId}` | CategoryController | removeInstrument | 无响应体 | jwt | **pending** | 是 | 否 | — |
| GET | `/api/v1/marketdata/cn-trend` | CnTrendController | getTrend | CnTrendResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/marketdata/import/csv` | ImportController | importCsv | CsvImportResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/marketdata/indicators` | IndicatorController | get | IndicatorsResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/marketdata/indicators/recompute` | IndicatorController | listRecomputeJobs | RecomputeJobListResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/marketdata/indicators/recompute` | IndicatorController | recompute | RecomputeAcceptedResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/marketdata/indicators/recompute/{jobId}` | IndicatorController | getRecomputeJob | RecomputeJobResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/marketdata/indicators/recompute/{jobId}/cancel` | IndicatorController | cancelRecompute | RecomputeJobResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/marketdata/instruments` | InstrumentController | list | PageResponse<InstrumentResponse> | jwt | **partial** | 是 | 否 | ev-004-local-pg16、ev-005-java-binding-page、ev-006-java-long-filters |
| GET | `/api/v1/marketdata/instruments/{instrumentId}` | InstrumentController | get | InstrumentResponse | jwt | **pending** | 是 | 否 | — |
| POST | `/api/v1/marketdata/sync/cn` | SyncController | syncCn | CryptoSyncResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/marketdata/sync/crypto` | SyncController | syncCrypto | CryptoSyncResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/paper/accounts` | PaperController | listAccounts | AccountListResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/paper/accounts` | PaperController | createAccount | AccountDetailResponse | jwt | **partial** | 否 | 否 | — |
| DELETE | `/api/v1/paper/accounts/{publicId}` | PaperController | deleteAccount | 无响应体 | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/paper/accounts/{publicId}` | PaperController | getAccount | AccountDetailResponse | jwt | **partial** | 否 | 否 | — |
| PATCH | `/api/v1/paper/accounts/{publicId}` | PaperController | updateAccount | AccountDetailResponse | jwt | **partial** | 否 | 否 | — |
| PUT | `/api/v1/paper/accounts/{publicId}/risk` | PaperController | updateRisk | RiskRuleResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/paper/accounts/{publicId}/stats` | PaperController | getAccountStats | AccountStatsResponse | jwt | **pending** | 否 | 否 | — |
| GET | `/api/v1/paper/orders` | PaperController | listOrders | OrderListResponse | jwt | **pending** | 否 | 否 | — |
| POST | `/api/v1/paper/orders` | PaperController | createOrder | OrderResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/paper/orders/{publicId}/cancel` | PaperController | cancelOrder | OrderResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/strategies` | StrategyController | list | StrategyListResponse | jwt | **partial** | 是 | 否 | — |
| POST | `/api/v1/strategies` | StrategyController | create | StrategyDetailResponse | jwt | **partial** | 否 | 否 | ev-005-java-binding-uuid-long |
| GET | `/api/v1/strategies/{publicId}` | StrategyController | get | StrategyDetailResponse | jwt | **partial** | 是 | 否 | ev-005-java-binding-uuid-long |
| PUT | `/api/v1/strategies/{publicId}/execution` | StrategyController | updateExecution | StrategyDetailResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/strategies/{publicId}/pause` | StrategyController | pause | StrategyDetailResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/strategies/{publicId}/resume` | StrategyController | resume | StrategyDetailResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/strategies/{publicId}/signals` | StrategyController | listSignals | SignalListResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/strategies/{publicId}/versions` | StrategyController | addVersion | StrategyDetailResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/strategy-books` | StrategyBookController | list | BookListResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/strategy-books` | StrategyBookController | create | BookDetailResponse | jwt | **partial** | 否 | 否 | — |
| DELETE | `/api/v1/strategy-books/{publicId}` | StrategyBookController | delete | 无响应体 | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/strategy-books/{publicId}` | StrategyBookController | get | BookDetailResponse | jwt | **partial** | 否 | 否 | — |
| PATCH | `/api/v1/strategy-books/{publicId}` | StrategyBookController | update | BookDetailResponse | jwt | **partial** | 否 | 否 | — |
| PUT | `/api/v1/strategy-books/{publicId}/members` | StrategyBookController | replaceMembers | BookDetailResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/strategy-books/{publicId}/signals` | StrategyBookController | listSignals | BookSignalListResponse | jwt | **pending** | 否 | 否 | — |
| GET | `/api/v1/strategy-subscriptions` | StrategySubscriptionController | list | SubscriptionListResponse | jwt | **partial** | 否 | 否 | — |
| POST | `/api/v1/strategy-subscriptions` | StrategySubscriptionController | create | SubscriptionResponse | jwt | **partial** | 否 | 否 | — |
| DELETE | `/api/v1/strategy-subscriptions/{publicId}` | StrategySubscriptionController | delete | 无响应体 | jwt | **partial** | 否 | 否 | — |
| PATCH | `/api/v1/strategy-subscriptions/{publicId}` | StrategySubscriptionController | patch | SubscriptionResponse | jwt | **partial** | 否 | 否 | — |
| PUT | `/api/v1/strategy-subscriptions/{publicId}/execution` | StrategySubscriptionController | updateExecution | SubscriptionResponse | jwt | **partial** | 否 | 否 | — |
| GET | `/api/v1/watchlists/groups` | WatchlistController | listGroups | WatchlistGroupListResponse | jwt | **partial** | 是 | 否 | ev-005-local-pg16 |
| POST | `/api/v1/watchlists/groups` | WatchlistController | createGroup | WatchlistGroupResponse | jwt | **partial** | 是 | 否 | ev-006-java-watchlist-media、ev-005-local-pg16 |
| DELETE | `/api/v1/watchlists/groups/{groupId}` | WatchlistController | deleteGroup | 无响应体 | jwt | **partial** | 是 | 否 | — |
| PATCH | `/api/v1/watchlists/groups/{groupId}` | WatchlistController | updateGroup | WatchlistGroupResponse | jwt | **partial** | 是 | 否 | ev-005-java-binding-uuid-long、ev-006-java-long-filters |
| GET | `/api/v1/watchlists/groups/{groupId}/items` | WatchlistController | listItems | WatchlistItemListResponse | jwt | **partial** | 是 | 否 | ev-005-java-binding-uuid-long、ev-006-java-long-filters |
| POST | `/api/v1/watchlists/groups/{groupId}/items` | WatchlistController | addItem | mixed | jwt | **partial** | 是 | 否 | ev-005-local-pg16 |
| DELETE | `/api/v1/watchlists/groups/{groupId}/items/{instrumentId}` | WatchlistController | removeItem | 无响应体 | jwt | **partial** | 是 | 否 | — |
| POST | `/internal/v1/marketdata/binance-futures/candles` | BinanceFuturesIngestController | ingest | BinanceFuturesIngestResponse | hmac-ingest | **partial** | 否 | 否 | ev-018-java-baseline、ev-019-java-baseline、ev-019-java-service-tests |
| GET | `/internal/v1/marketdata/binance-futures/checkpoints` | BinanceFuturesIngestController | checkpoints | BinanceFuturesCheckpointResponse | hmac-ingest | **partial** | 否 | 否 | ev-018-java-baseline、ev-019-java-baseline、ev-019-java-service-tests |
| POST | `/internal/v1/marketdata/crypto/candles` | CryptoIngestController | ingest | CryptoIngestResponse | hmac-ingest | **measured** | 是 | 是 | ev-008-compare-java、ev-009-ingest-suite、ev-015-checkpoints-suite、ev-018-java-baseline、ev-019-java-baseline、ev-019-java-service-tests、ev-017-rerun-ingest-suite |
| POST | `/internal/v1/marketdata/crypto/checkpoints` | CryptoIngestController | checkpoints | CryptoCheckpointResponse | hmac-ingest | **measured** | 是 | 是 | ev-015-checkpoints-suite、ev-016-probe-checkpoints、ev-016-reviewer-checkpoints、ev-017-probe-duplicates、ev-018-java-baseline、ev-019-java-baseline、ev-019-java-service-tests、ev-017-rerun-checkpoints-suite |

## 按控制器分组的状态

| 分组 | measured | partial | pending | 合计 |
| --- | ---: | ---: | ---: | ---: |
| agent | 0 | 11 | 1 | 12 |
| auth | 0 | 7 | 0 | 7 |
| custom-indicator | 0 | 9 | 1 | 10 |
| ingest | 2 | 2 | 0 | 4 |
| marketdata | 0 | 24 | 2 | 26 |
| paper-exchange | 0 | 12 | 3 | 15 |
| strategy | 0 | 23 | 3 | 26 |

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
| POST /api/v1/agent/sessions/{publicId}/messages | pending | 缺可定位的 Java HTTP 级行为样本：无直接/间接发出该请求的测试，也无 probe/test-run/sql-sample/python-unit 类证据 |
| GET /api/v1/agent/settings | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| PUT /api/v1/agent/settings | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/agent/tools | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/agent/tools/{name} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/auth/change-password | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/auth/login | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/auth/logout | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/auth/logout-all | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/auth/me | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/auth/refresh | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/auth/register | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/backtests | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/backtests | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/backtests/{publicId} | pending | 缺可定位的 Java HTTP 级行为样本：无直接/间接发出该请求的测试，也无 probe/test-run/sql-sample/python-unit 类证据 |
| POST /api/v1/backtests/{publicId}/cancel | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/backtests/{publicId}/equity | pending | 缺可定位的 Java HTTP 级行为样本：无直接/间接发出该请求的测试，也无 probe/test-run/sql-sample/python-unit 类证据 |
| GET /api/v1/backtests/{publicId}/result | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/custom-indicators | pending | 缺可定位的 Java HTTP 级行为样本：无直接/间接发出该请求的测试，也无 probe/test-run/sql-sample/python-unit 类证据 |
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
| GET /api/v1/exchange/connections/{publicId} | pending | 缺可定位的 Java HTTP 级行为样本：无直接/间接发出该请求的测试，也无 probe/test-run/sql-sample/python-unit 类证据 |
| POST /api/v1/exchange/connections/{publicId}/verify | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/candles | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/categories | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/marketdata/categories | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| DELETE /api/v1/marketdata/categories/{categoryId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| PATCH /api/v1/marketdata/categories/{categoryId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/categories/{categoryId}/instruments | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/marketdata/categories/{categoryId}/instruments | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| DELETE /api/v1/marketdata/categories/{categoryId}/instruments/{instrumentId} | pending | 缺可定位的 Java HTTP 级行为样本：无直接/间接发出该请求的测试，也无 probe/test-run/sql-sample/python-unit 类证据 |
| GET /api/v1/marketdata/cn-trend | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/marketdata/import/csv | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/indicators | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/indicators/recompute | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/marketdata/indicators/recompute | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/indicators/recompute/{jobId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/marketdata/indicators/recompute/{jobId}/cancel | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/instruments | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/marketdata/instruments/{instrumentId} | pending | 缺可定位的 Java HTTP 级行为样本：无直接/间接发出该请求的测试，也无 probe/test-run/sql-sample/python-unit 类证据 |
| POST /api/v1/marketdata/sync/cn | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/marketdata/sync/crypto | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/paper/accounts | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| POST /api/v1/paper/accounts | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| DELETE /api/v1/paper/accounts/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/paper/accounts/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| PATCH /api/v1/paper/accounts/{publicId} | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| PUT /api/v1/paper/accounts/{publicId}/risk | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /api/v1/paper/accounts/{publicId}/stats | pending | 缺可定位的 Java HTTP 级行为样本：无直接/间接发出该请求的测试，也无 probe/test-run/sql-sample/python-unit 类证据 |
| GET /api/v1/paper/orders | pending | 缺可定位的 Java HTTP 级行为样本：无直接/间接发出该请求的测试，也无 probe/test-run/sql-sample/python-unit 类证据 |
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
| GET /api/v1/strategy-books/{publicId}/signals | pending | 缺可定位的 Java HTTP 级行为样本：无直接/间接发出该请求的测试，也无 probe/test-run/sql-sample/python-unit 类证据 |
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
| POST /internal/v1/marketdata/binance-futures/candles | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
| GET /internal/v1/marketdata/binance-futures/checkpoints | partial | 缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录） |
