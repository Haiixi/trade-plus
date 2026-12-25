# 实施报告

## 状态

- 状态：COMPLETED
- PIR-Checks: {"R20-1":"PASS","R20-2":"PASS"}
- 任务：`2026-12-13-001-crypto-trade-lifecycle`，第 20 轮（R20-1 / AC-5、R20-2 / AC-6）
- 执行者：B（ZCode 主会话负责设计、派工与验收；五个 `implementer` 子智能体分步实施）
- 送审源码：`e150cba0d20c6d46a14cd9ae812ed52313d69750`（父提交 `30645da4f0322f683ad4ef5f3978cbd380edba1a`）
- 评审输入：A 的提示词 `iterations/020/repair-prompt.md`、第 19 轮评审 `iterations/019/review-report.md`

## 摘要

本轮交付 Deepcoin USDT 永续的**真实执行准入**（AC-5）与**离线协议执行闭环**（AC-6）。没有连接任何真实交易所，没有使用真实凭据，真实提交开关保持关闭。

- **显式真实意图与连接路由**：交易新增 `execution_channel`（NULL/SHADOW/REAL）与 `execution_connection_id`。旧交易一律影子；只有属主本人、同账户、DEEPCOIN、MAINNET、ACTIVE 的连接可以用于真实请求，保存时由服务端校验，轮询与引擎沿用已落库的路由。
- **Deepcoin 连接校验**改为签名的只读私有请求（先 `GET /deepcoin/account/uid`，再读永续账户余额），失败按官方错误码给出明确原因；网络不可达不改变连接状态。
- **统一准入**（Java `RealExecutionAdmissionService`，固定顺序，35 个稳定原因码）同时用于界面资格、交易开启、计划生成、订单落库钩子和 Python 提交前（经内部接口）。任何一项不过即零外部写请求。
- **耐久提交意图**（`order_submit_intents`）：20 位客户单号在外部请求之前落库；`PENDING→SENDING` 的条件更新并提交是唯一不可逆点，之后每个意图至多发送一次下单；超时、断连、5xx、不可解析的回执进入 `UNKNOWN`，只读恢复、永不重发；撤单同样只发一次。
- **永续账务**：按「张数 × 合约面值」换算，保证金占用与释放、按方向计算已实现盈亏、按实际币种记手续费；交易所成交编号去重；无法正确入账的成交进入 `BOOKING_HELD` 并保留原始回执。顺带修复了 `apply_live_fill` 引用未定义变量的问题。
- **部署级真实提交武装开关**默认关闭，只能由部署环境变量打开；Java 侧不实现任何交易写接口（有结构守卫测试）。
- **离线真实链路**：Java（本轮 jar）+ Python 引擎 + 策略 runner + 假 Deepcoin（逐请求校验方法、路径、四个请求头与 HMAC）+ 一次性 PostgreSQL，从正式入口驱动 13 个场景，实施者与主会话各跑一轮，均为 213 项检查全部通过。假交易所共收到 273 个请求，其中写请求 11 个（10 次下单、1 次撤单），其余均为只读查询。
- **回归**：Java 全量 1403 项、Python 全量带库 1055 项（3 项既有环境依赖跳过）、Web 462 项与生产构建，全部通过。

AC-7 仍为 `UNVERIFIED`：本轮没有真实网络写请求，没有真实成交或资金结果；保护性止损、条件单、裸仓兜底不在本轮范围。

## 工作区与基线

- 开工前按 PIR 2.3.0 `git fetch` 并快进：本地 `a2ea232` → `30645da`（远端新增 `b349913` 第 19 轮评审、`30645da` 第 20 轮规划，均为文档）；源码基线 `71eccfeb1f83a073b06ae6f2c8234667994f588c` 的代码内容未变。记录见 `evidence/r20-0-main-takeover.txt`。
- 分支 `features/261213-trend-smc-full-chain`；远端 `origin`；未强推、未改写他人提交。
- 开工时工作区只有本会话的 `state.yaml` 改动，以及一个非本任务文件 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`（未触碰、未提交）。
- 设计依据：主会话先核对 Deepcoin 官方文档与官方 SDK/CLI（`evidence/r20-0-main-deepcoin-facts.md`），写出统一规格（`evidence/r20-0-main-design-spec.md`）；三位并行实施者与后续两步按同一份规格实施，派工后的 9 条设计修订附在规格末尾（§9）。

## 用户授权与排除范围

- **AC-7 未验证**。本轮没有联系 Deepcoin 测试网或主网（包括只读），没有读取或使用用户提供的真实凭据，没有发送任何真实订单、撤单、设杠杆、改保证金/持仓模式、划转或条件单请求。所有验收使用测试常量、回环假服务与一次性数据库。
- **真实提交开关保持关闭**：`tradepulse.deepcoin.real-submit-armed` 默认 `false`，只能由部署环境变量打开，用户输入无法打开；本轮没有给任何真实账户开通真实提交。Python 引擎另有独立的武装开关，且非回环基址还需要显式的 `TRADEPULSE_ALLOW_MAINNET`。
- **本轮未实施**：保护性止损、条件单两腿互斥、裸仓兜底；非 USDT 手续费场景（进入 `BOOKING_HELD`，保留原始回执）；私有 WebSocket（状态与成交全部走 REST 轮询）；通过正式入口创建 REAL 限价单（限价映射与 tick 取整只在适配器层与引擎测试中覆盖）。
- **既有行为不回归**：影子交易仍写 `LIVE_NOT_SUPPORTED` 影子单；AC-1 至 AC-4 的 D3「仅本交易」、未归属持仓不猜、停用语义、账务与提示行为保持。
- 不改历史迁移（新迁移从 V67 起）；未修改 `pir/` 中的旧报告、旧提示词、旧证据与 `plan.md`。

## 关键决策与数据模型

1. **三个维度分开**：账户 `mode`（PAPER/LIVE）保持不变；「自动/人工」是 `execution_mode`；「是否真正向交易所发单」是新的 `trade_tasks.execution_channel`。NULL 与 SHADOW 都是影子，只有显式 REAL 且服务端校验通过才可能产生外部写请求。
2. **数据模型**：`V67` 给 `trade_tasks` 加两列与三条 CHECK，给 `exchange_connections` 加 `status_reason`；`V68` 新建 `order_submit_intents`（一个订单至多一条，`order_id` 与 `client_order_id` 各自唯一，`(venue, venue_order_id)` 部分唯一，状态 CHECK，张数与杠杆 CHECK，`ref_price`、`est_margin`），并给 `fills` 加 `venue`、`venue_trade_id`、`fee_ccy`、`contracts`、`realized_pnl` 与 `(venue, venue_trade_id)` 部分唯一索引。
3. **意图状态机**：`PENDING → SENDING → {OPEN | PARTIAL → FILLED | CANCELED, UNKNOWN, REJECTED}`；`CANCEL_PENDING → CANCEL_SENDING → CANCELED`；`BOOKING_HELD`。订单主表 `orders.status` 仍是既有的 PENDING/SUBMITTED/FILLED/CANCELED/REJECTED，细粒度状态只在意图表。
4. **客户单号**：`TP` + 9 位 base36(毫秒时间戳) + 9 位 base36(orders.id)，共 20 位大写字母数字，满足官方 `^[A-Za-z0-9]{1,20}$`。`orders.client_order_id` 原有的内部幂等键（`plan-<计划 publicId>`）不改。
5. **只发一次**：引擎先把意图从 `PENDING` 条件更新为 `SENDING` 并提交，提交之后才发唯一一次下单；提交前后崩溃都不会导致第二次发送。`SENDING` 超过 60 秒收敛为 `UNKNOWN`，用未成交列表、成交明细、历史订单三个接口按 `clOrdId` 恢复并绑定 `ordId`，已查过的阶段记在回执里；三个接口各查一次仍未找到则保持 `UNKNOWN`（待核对），不伪造终态。同账户同合约存在 `SENDING/UNKNOWN/BOOKING_HELD` 意图时，Java 准入与 Python 本地守卫都会拒绝新开仓（`UNKNOWN_ORDER_PENDING`）。
6. **Deepcoin 事实与 fail-closed**：只实现官方 SDK 口径的 `orderByID`（仅 `ordId`）；平仓请求不带 `reduceOnly`（与官方四个开平示例逐字段一致），平仓安全靠本地归属与交易所持仓张数证明；`sz` 一律整数张；手续费只支持 `feeCcy = USDT`；订单状态只认 `live/partially_filled/filled/canceled`。英文新版文档里支持按 `clOrdId` 查单的接口未在官方 SDK 中出现，本轮不依赖。
7. **统一准入的两种口径**：订单口径（下单钩子、内部接口）用订单真实的方向、开平、类型、杠杆、数量、限价，全部检查生效；资格/开启口径用最小可下单量（`minSz × ctVal`），不比较订单杠杆数值，只校验 `leverage-info(cross, merge)` 可读且回示一致。杠杆不一致只拒绝，绝不自动修改。
8. **REAL 订单不再经过旧版实盘现货限制**：`PaperService` 的 REAL 钩子绕过「仅现货、禁限价、禁做空、禁杠杆、模拟保证金预检、旧版 LIVE 限额」这些闸门，改由统一准入裁决；熔断、冷静期、冻结、限额矩阵调用同一个 `OrderRiskEvaluator.evaluateCore`。非 REAL 订单的路径未改。
9. **停用语义**：`PENDING` 意图本地取消（零外写）；`OPEN/PARTIAL` 仅在武装且连接可用时置 `CANCEL_PENDING`；`SENDING/UNKNOWN/BOOKING_HELD` 不动、交对账恢复。「停用并平仓」依次拒绝：仍有挂单或撤单处理中（409 `RESTING_ORDER_PENDING`，验收时发现并补上）、存在待核对意图（409 `UNKNOWN_ORDER_PENDING`）、交易所持仓无法证明属于本交易（409 `VENUE_POSITION_MISMATCH`）。绝不撤销其它交易或来源不明的订单。
10. **状态推导**：实盘账户上只有影子交易显示 SHADOW；REAL 交易开启且无暂停时为 RUNNING（验收时发现原逻辑对 REAL 也返回影子，已修）。
11. **部署配套**：`create_runtime_executor_role.sql` 追加 `trade_tasks`、`order_submit_intents`（含序列）、`risk_states` 的可重复授权；真实 PostgreSQL 测试以 `runtime_executor` 角色验证了引擎用到的每条语句。
12. **测试不访问外网**：主配置里 `tradepulse.exchange.live-verify` 默认为 `true`，此前 Java 测试会对 Binance 发起真实的外网 ping（既有行为，非本轮引入）。本轮在测试配置中关闭它，生产配置未改。
13. **Python 本地守卫与 Java 同场景**：开关、路由、交易仍为 REAL 且连接未被替换、交易开启、D3 冲突、待核对意图、平仓归属，任何一项不过即拒绝且零外写；Java 准入不可达时按不允许处理。
14. **账务守卫**：平仓成交到达时本地无持仓、成交数量超过本地持仓或方向不符，一律 `BOOKING_HELD`（验收时发现原实现会静默只记手续费或只平本地那部分，已修）。

## 修改文件完整清单

源码提交共 103 个文件（修改 48、新增 55），由 git 实际状态生成：

| 分类 | 修改 | 新增 | 文件 |
|---|---|---|---|
| Java 主源码 | 17 |  | `tradepulse-bootstrap/src/main/java/com/tradepulse/account/dto/response/AccountView.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/auth/security/SecurityConfig.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/exchange/domain/Connection.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/exchange/dto/response/ConnectionResponse.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/exchange/service/ExchangeConnectionService.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/paper/service/PaperService.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/api/TradeTaskController.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/domain/TradeTask.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/dto/request/CreateTradeTaskRequest.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/dto/response/EnableTradeTaskResponse.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/dto/response/TradeTaskView.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskCopyService.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskQueryService.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskStatusResolver.java` |
| Java 主源码 |  | 21 | `tradepulse-bootstrap/src/main/java/com/tradepulse/config/DeepcoinProperties.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/exchange/deepcoin/DeepcoinClient.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/exchange/deepcoin/DeepcoinCredentials.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/exchange/deepcoin/DeepcoinException.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/exchange/deepcoin/DeepcoinSigner.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/exchange/deepcoin/DeepcoinUnavailableException.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/AdmissionCheck.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/AdmissionRequest.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/AdmissionResult.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/AdmissionSnapshot.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RealExecutionAdmissionService.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RealExecutionRouteService.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RouteOutcome.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/api/ExecutionEligibilityController.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/api/ExecutionEligibilityResponse.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/api/ExecutionEligibilityService.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/api/InternalExecutionAdmissionController.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/api/SubmitIntentQueryService.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/api/SubmitIntentView.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/domain/OrderSubmitIntent.java`<br>`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/repo/OrderSubmitIntentRepository.java` |
| Java 测试 | 6 |  | `tradepulse-bootstrap/src/test/java/com/tradepulse/account/AccountManagementApiTest.java`<br>`tradepulse-bootstrap/src/test/java/com/tradepulse/exchange/ExchangeConnectionApiTest.java`<br>`tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTradeBoundaryTest.java`<br>`tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskApiTest.java`<br>`tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskStatusResolverTest.java`<br>`tradepulse-bootstrap/src/test/resources/application.properties` |
| Java 测试 |  | 10 | `tradepulse-bootstrap/src/test/java/com/tradepulse/exchange/DeepcoinConnectionVerifyApiTest.java`<br>`tradepulse-bootstrap/src/test/java/com/tradepulse/exchange/deepcoin/DeepcoinClientTest.java`<br>`tradepulse-bootstrap/src/test/java/com/tradepulse/exchange/deepcoin/DeepcoinMigrationSmokeTest.java`<br>`tradepulse-bootstrap/src/test/java/com/tradepulse/exchange/deepcoin/DeepcoinSignerTest.java`<br>`tradepulse-bootstrap/src/test/java/com/tradepulse/execution/DeepcoinRealExecutionContractTest.java`<br>`tradepulse-bootstrap/src/test/java/com/tradepulse/execution/DeepcoinRealExecutionDisarmedTest.java`<br>`tradepulse-bootstrap/src/test/java/com/tradepulse/execution/DeepcoinRealExecutionIntegrationTest.java`<br>`tradepulse-bootstrap/src/test/java/com/tradepulse/execution/RealExecutionStructureGuardTest.java`<br>`tradepulse-bootstrap/src/test/java/com/tradepulse/execution/support/DeepcoinTestServer.java`<br>`tradepulse-bootstrap/src/test/java/com/tradepulse/execution/support/RealExecutionFixtureService.java` |
| Java 迁移 |  | 2 | `tradepulse-bootstrap/src/main/resources/db/migration/V67__real_execution_route.sql`<br>`tradepulse-bootstrap/src/main/resources/db/migration/V68__order_submit_intents.sql` |
| Java 部署脚本 | 1 |  | `tradepulse-bootstrap/scripts/create_runtime_executor_role.sql` |
| Java 配置 | 1 |  | `tradepulse-bootstrap/src/main/resources/application.yml` |
| Python 引擎源码 | 5 |  | `runtime/python/tradepulse_runtime/execution_engine/db.py`<br>`runtime/python/tradepulse_runtime/execution_engine/engine.py`<br>`runtime/python/tradepulse_runtime/execution_engine/main.py`<br>`runtime/python/tradepulse_runtime/execution_engine/okx_user_stream.py`<br>`runtime/python/tradepulse_runtime/execution_engine/user_stream.py` |
| Python 引擎源码 |  | 4 | `runtime/python/tradepulse_runtime/execution_engine/admission_api.py`<br>`runtime/python/tradepulse_runtime/execution_engine/deepcoin.py`<br>`runtime/python/tradepulse_runtime/execution_engine/perp_ledger.py`<br>`runtime/python/tradepulse_runtime/execution_engine/real_execution.py` |
| Python 测试 |  | 9 | `runtime/python/tests/support/__init__.py`<br>`runtime/python/tests/support/fakes.py`<br>`runtime/python/tests/test_admission_api.py`<br>`runtime/python/tests/test_deepcoin_adapter.py`<br>`runtime/python/tests/test_deepcoin_fake_server.py`<br>`runtime/python/tests/test_perp_ledger.py`<br>`runtime/python/tests/test_real_execution_integration.py`<br>`runtime/python/tests/test_real_execution_legacy_isolation.py`<br>`runtime/python/tests/test_real_execution_state_machine.py` |
| Web 测试 | 1 |  | `apps/web/tests/enumLabels.test.ts` |
| Web 测试 |  | 1 | `apps/web/tests/realExecution.test.ts` |
| Web 源码 | 15 |  | `apps/web/src/features/accounts/components/AccountAuthorizationPanel.tsx`<br>`apps/web/src/features/accounts/types.ts`<br>`apps/web/src/features/auth/pages/AccountPage.tsx`<br>`apps/web/src/features/exchange/types.ts`<br>`apps/web/src/features/paper/types.ts`<br>`apps/web/src/features/trades/api.ts`<br>`apps/web/src/features/trades/components/AccountTradesPanel.tsx`<br>`apps/web/src/features/trades/components/TradeCreateModal.tsx`<br>`apps/web/src/features/trades/components/TradeDetail.tsx`<br>`apps/web/src/features/trades/components/TradeEnableDialog.tsx`<br>`apps/web/src/features/trades/pages/TradesPage.tsx`<br>`apps/web/src/features/trades/trades.css`<br>`apps/web/src/features/trades/types.ts`<br>`apps/web/src/shared/enumLabels.ts`<br>`apps/web/src/shared/i18n.tsx` |
| Web 源码 |  | 4 | `apps/web/src/features/trades/components/RealEligibilityPanel.tsx`<br>`apps/web/src/features/trades/components/TradeExecutionBadge.tsx`<br>`apps/web/src/features/trades/executionFormat.ts`<br>`apps/web/src/features/trades/useRealSubmitArmed.ts` |
| 契约文档（API） | 1 |  | `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` |
| 契约文档（API） |  | 1 | `docs/superpowers/api/2026-12-20-deepcoin-perpetual-real-execution-api.md` |
| 契约文档（设计） | 1 |  | `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` |
| 契约文档（设计） |  | 1 | `docs/superpowers/specs/2026-12-20-deepcoin-perpetual-real-execution-design.md` |
| 离线取证脚本与假交易所 |  | 2 | `scripts/e2e/deepcoin_fake_server.py`<br>`scripts/e2e/deepcoin_real_chain_check.py` |

合计：修改 48 + 新增 55 = 103 个文件。其中 `2026-11-29-strategy-alert-position-risk-{design,api}.md` 两处各 1 行，是顺带修订第 19 轮评审 O-1 指出的旧事件键口径；其余均属本轮范围。

## R20-1 逐条验收映射（AC-5）

| 条目 | 实现位置 | 测试与证据 | 结果 |
|---|---|---|---|
| 1 显式真实意图和连接路由 | `TradeTask.executionChannel/executionConnectionId`（V67）；`TradeTaskService.create/patch` 的结构校验；`RealExecutionRouteService`；`TradeTaskView.executionChannel/executionConnection/realSubmitArmed`；Web `TradeCreateModal`（SHADOW/REAL 单选、连接下拉、资格面板） | `TradeTaskApiTest`：`create_realWithValidDeepcoinRoute_persistsAndReturnsConnection`、`create_shadowDefaultsAndExplicitShadowClearsConnection`、`create_realRouteValidation_returns422WithStableCodes`、`patch_realRouteSwitchesAndValidatesConnection`、`patch_realTaskAccountChange_requiresMatchingRouteConnection`、`patch_enabledTask_rejectsRealChannelOrConnectionChanges`；`DeepcoinRealExecutionIntegrationTest` 的 `routeMissing/routeNotOwned/routeAccountMismatch/routeVenue/routeNetwork/routeNotActive_blocked`；Web `tests/realExecution.test.ts`（连接过滤与徽标） | PASS |
| 2 签名的只读授权校验 | `ExchangeConnectionService.verifyDeepcoin`；`DeepcoinClient`（只有只读方法）；`Connection.statusReason` | `DeepcoinConnectionVerifyApiTest` 8 个：成功、错 Key、错 Secret、错 Passphrase、权限不足、网络不可达时状态不变、TESTNET 拒绝、缺 Passphrase；`DeepcoinClientTest` 20 个（MockWebServer 重算并比对请求头与签名）；`RealExecutionStructureGuardTest` 2 个（Java 主源码不含任何 Deepcoin 交易写或设置接口） | PASS |
| 3 统一准入判定 | `RealExecutionAdmissionService.evaluate`；入口：`ExecutionEligibilityService`（界面）、`TradeTaskService` 开启、`SignalPlanPoller`、`PaperService` 订单钩子、`InternalExecutionAdmissionController`（Python 提交前） | `DeepcoinRealExecutionIntegrationTest` 38 个被拒场景用例（`taskNotReal_*`、`taskDisabled/taskArchived_blocked`、6 个 `route*_blocked`、`accountFrozen/accountNotLive_blocked`、3 个 `risk*_blocked`、`strategyMismatch/subscriptionMismatch/instrumentNotMapped_blocked`、2 个 `venueReadFailed_*`、`instrumentSpecInvalid/leverageOutOfRange/leverageMismatch_numeric/leverageMismatch_marginModeEcho/orderComboUnsupported_blocked`、`sizeBelowMin/sizeAboveMax/priceMissing/priceStale_blocked`、`marginInsufficient/bucketBudgetExceeded_blocked`、`d3TradeOccupied_byOtherTradeIntent_blocked`、2 个 `unknownOrderPending_*`、`venuePositionUnattributed/venueOrderUnattributed/positionNotOwned/venuePositionInsufficient_blocked`），全部经 `assertBlocked` 断言假交易所收到的交易写请求与非 GET 请求均为 0；另有 3 个 `rest_*` 用例覆盖三个 REST 入口的鉴权与字段；Python `test_admission_api.py` 6 个与 `test_admission_failure_matrix_rejects_zero_external_writes` | PASS |
| 4 余额与风险不用模拟口径 | 准入第 8 组：交易所可用 USDT、杠杆、规格、张数、参考价新鲜度、保证金估算（初始保证金 + 0.1% 手续费缓冲 + 5% 安全余量）、本地资金桶占用 | `marginInsufficient_blocked`、`bucketBudgetExceeded_blocked`、`priceStale_blocked`、`priceMissing_blocked`、`sizeBelowMin_blocked`、`sizeAboveMax_blocked`、`leverageMismatch_numeric_blocked`、`leverageMismatch_marginModeEcho_blocked`、`venueReadFailed_*`；`success_orderScopeProducesSnapshot_specJsonContract_andZeroWrites`（快照字段与规格快照契约） | PASS |
| 5 真实提交总开关与影子隔离 | `tradepulse.deepcoin.real-submit-armed`（默认 false）；Python `send_allowed`；`TradeTaskStatusResolver` | `DeepcoinRealExecutionDisarmedTest` 7 个（开关关闭时准入在任何交易所读取之前短路；资格、开启、钩子、轮询器、停用、内部接口；其中 6 个并断言假交易所零写请求、零非 GET 请求）；`poller_shadowTaskStillWritesLiveNotSupportedShadow`；Python `test_switch_off_zero_exchange_requests`、`test_submit_non_loopback_without_allow_mainnet_is_disabled`；全链路场景 9（未发送意图被本地拒绝、零写请求、只读对账继续）与场景 11（影子交易仍写 `LIVE_NOT_SUPPORTED`） | PASS |
| 6 可观察性与诚实展示 | `GET /api/v1/execution/eligibility`、`GET /api/v1/trade-tasks/{id}/submit-intents`；Web 徽标、开启弹窗、详情「真实执行订单」区块 | Web `tests/realExecution.test.ts` 6 个：连接过滤只保留 DEEPCOIN + MAINNET + ACTIVE 并说明其余原因；35 个原因码中文标签齐全；LIVE + SHADOW 的徽标是影子且不出现真实下单；意图状态标签完整且未知态不映射为成功或失败；连接失败原因标签齐全；状态原因解析。`TradeTaskStatusResolverTest` 新增 REAL 用例；主会话在 Web 源码中检索「正在真实下单」「已实盘下单」无命中 | PASS |

## R20-2 逐条验收映射（AC-6）

| 条目 | 实现位置 | 测试与证据 | 结果 |
|---|---|---|---|
| 1 Deepcoin 永续适配器 | `runtime/python/tradepulse_runtime/execution_engine/deepcoin.py`（签名、规范化查询串、限频、`build_order_payload`、`contracts_from_base_qty`、`round_price`、下单/查单/未成交/成交明细/历史/撤单）；Java `DeepcoinSigner` | `test_deepcoin_adapter.py` 21 个（三条跨语言签名向量、四个开平组合的请求体逐字段断言、张数向下取整与最小/最大量、tick 取整方向、Accepted/Rejected/Unknown 分类、限频、日志脱敏）；Java `DeepcoinSignerTest` 7 个，其中 3 个断言同一组向量 | PASS |
| 2 稳定客户单号与耐久意图 | `PaperService.createRealSubmitIntent`（订单与意图同一事务）；`db.claim_submit_intent_sending` | `hook_realLimitShortLeverageOrderCreatesOrderAndIntent`；`poller_realTaskCreatesPlanOrderAndIntentViaAutoExecute`；`DeepcoinMigrationSmokeTest` 6 个（客户单号正则与唯一约束、意图状态与杠杆 CHECK、成交编号部分唯一索引、执行角色授权）；Python `test_cas_failure_never_sends`、`test_submit_intent_missing_rejects_zero_write`；全链路场景 13（双引擎并发：下单请求恰好 1 次、`send_attempts=1`；重复驱动同一计划不新增订单与意图） | PASS |
| 3 订单状态与未知结果 | `real_execution.py`（`process_real_order`、`_recover_unknown`）；意图状态 CHECK | Python `test_timeout_keeps_unknown_never_resends_and_recovers_on_new_connection`、`test_disconnect_unknown_stays_unknown_without_resend`、`test_sending_older_than_60s_becomes_unknown_and_never_resends`、`test_unknown_recovers_via_pending_and_binds_ord_id`、`test_unknown_recovers_via_fills_books_and_fills`、`test_unknown_three_misses_keeps_unknown_and_stops_querying`、`test_unknown_history_canceled_recovery`；全链路场景 3（假服务超时后杀掉并重启引擎：下单 POST 计数始终为 1，恢复后绑定 `ordId`；断连变体保持 UNKNOWN、零重发） | PASS |
| 4 成交、撤单与终态 | `db.apply_perp_fill`（`(venue, venue_trade_id)` 去重）、`_sync_bound_intent`、`_handle_cancel_pending` | `test_duplicate_fill_push_does_not_double_book`、`test_cancel_open_order_sends_once_and_marks_canceled`、`test_partial_fill_then_cancel_preserves_filled_part`、`test_cancel_timeout_keeps_cancel_sending_without_resend`、`test_cancel_pending_rejected_returns_to_query_state`、`test_unrecognized_state_keeps_state_and_does_not_book`；全链路场景 4、5 | PASS |
| 5 永续账务与资金桶 | `perp_ledger.py`（`compute_perp_fill`、`parse_fill`）、`db.apply_perp_fill`；`engine.apply_live_fill` 修复 | `test_perp_ledger.py` 9 个（多/空开平数值例子逐项相等、非 USDT 手续费与超量进入 `BOOKING_HELD`、重复 `tradeId` 跳过、平仓缺本地持仓/超量/方向不符拒绝）；`test_open_then_partial_close_and_full_close_accounting`、`test_close_fill_without_local_position_marks_booking_held`、`test_apply_perp_fill_books_held_for_non_usdt_and_overfill`；全链路独立数值对账 37 行全部相等 | PASS |
| 6 停止、在途单与 D3 | `TradeTaskService.disable` 的 REAL 语义；Python 本地守卫 | `disable_pendingIntentCancelledLocally_zeroWrites`、`disable_openAndPartialIntentsMarkCancelPendingWhenArmedAndRouteUsable`、`disable_openIntentLeftWhenRouteNotUsable_logsExactPhrase`、`disable_unknownStatesUntouched_logged`、`disable_doesNotCancelOtherTaskOrUnattributedOrders`、`disable_closePositions_*` 六个（含 `withOpenIntent`/`withCancelSendingIntent` 两个 409 `RESTING_ORDER_PENDING`、`succeedsAfterRestingIntentsTerminal`）、`reverseSignalAutoExecute_withRealLongPosition_createsOnlyMarketCloseOrderAndIntent`、`manualCloseShareRowViaApiCreatesRealCloseOrderAndIntent`；Python `test_d3_conflict_zero_exchange_requests`、`test_disabled_task_does_not_send_new_order`、`test_local_guard_*` 七个；全链路场景 5、6、10 | PASS |
| 7 真实路径验证（离线） | `scripts/e2e/deepcoin_real_chain_check.py` + `scripts/e2e/deepcoin_fake_server.py` | 见下一节：13 个场景 213 项检查，实施者与主会话各跑一轮，全部通过；假服务自身 11 个单测（四请求头与 HMAC 逐请求重算、重复客户单号、拒绝/500/断连/超时脚本、部分成交、撤单、只记录方法+路径+请求体） | PASS |
| 8 不宣称 AC-7 | 本报告「用户授权与排除范围」 | 假回执即本轮证据；无真实网络写请求、无真实资金结果；真实开关关闭 | PASS |

## 测试命令与结果

说明：「实施者自验」指 `implementer` 子智能体运行并留存日志；「主会话复跑」指 B 在验收时用相同命令重新运行。本轮没有独立评审者的实跑，独立实跑留给 A。

| 层 | 命令 | 结果 | 运行者 | 证据 |
|---|---|---|---|---|
| Java 基础聚焦 | `mvn -o -B -pl tradepulse-bootstrap -Dtest='Deepcoin*Test,ExchangeConnectionApiTest,TradeTaskApiTest,OkxVerifyClientTest,OkxConnectionVerifyApiTest' test` | 97 / 0 / 0 / 0，BUILD SUCCESS | 实施者自验 | `r20-1-impl-java-foundation-focused.txt` |
| Java 基础相邻 | `-Dtest='TradeTask*Test,ExchangeConnection*,PaperApiTest,PaperOrderSemanticsApiTest,StrategyBookApiTest,SignalPlanPoller*'` | 356 / 0 / 0 / 0 | 实施者自验 | `r20-1-impl-java-foundation-adjacent.txt` |
| Java 账户管理 | `-Dtest='AccountManagementApiTest'` | 27 / 0 / 0 / 0 | 实施者自验 | `r20-1-impl-java-foundation-account.txt` |
| Java 准入聚焦 | `-Dtest='TradeTaskStatusResolverTest,DeepcoinMigrationSmokeTest,DeepcoinRealExecutionIntegrationTest,DeepcoinRealExecutionDisarmedTest,RealExecutionStructureGuardTest'` | 87 / 0 / 0 / 0（当时集成测试类为 60 个用例） | 实施者自验 | `r20-1-impl-java-admission-focused.txt` |
| Java 全量（修复前） | `mvn -o -B -pl tradepulse-bootstrap test` | 1399 / 0 / 0 / 0，30:23 | 实施者自验 | `r20-1-impl-java-full-attempt-1-summary.txt`（摘要） |
| Java 修复聚焦 | `-Dtest='DeepcoinRealExecutionIntegrationTest,DeepcoinRealExecutionDisarmedTest,TradeTaskApiTest,TradeTaskStatusResolverTest'` | 129 / 0 / 0 / 0 | 实施者自验 | `r20-1-impl-java-fix-focused.txt` |
| Java 全量（最终代码） | `mvn -o -B -pl tradepulse-bootstrap test` | **1403 / 0 / 0 / 0**，30:41，2026-12-21 01:27 结束；其中 `DeepcoinRealExecutionContractTest` 带库运行 pytest 集成 `[pytest real-execution] 18 passed` | 实施者自验 | `r20-1-impl-java-full.txt` |
| Java 全量复跑 | 同上 | **1403 / 0 / 0 / 0**，BUILD SUCCESS，30:23，2026-12-21 02:48 结束，`mvn exit=0`；其中 `DeepcoinRealExecutionContractTest` 同样带库运行 pytest 集成 `[pytest real-execution] 18 passed` | 主会话复跑 | `r20-1-main-java-full.txt` |
| Python 聚焦（单测） | pytest，本轮新增的单测文件与相邻既有测试（日志只保留了进度与结果行，命令行未留存） | 217 passed（修复前，实施者）；127 passed（主会话，六个新增单测文件加相邻既有测试） | 实施者自验 / 主会话复跑 | `r20-2-impl-python-focused-unit.txt`、`r20-2-main-python-focused.txt` |
| Python 集成（真实 PostgreSQL + 回环假服务，从 `claim_one → process_order` 驱动） | `PG_DSN=<一次性库> pytest -q tests/test_real_execution_integration.py -m integration` | 16 → 17 → 17 → 18 passed（用例数随开发递增，每轮全过；日志只保留结果行） | 实施者自验 | `r20-2-impl-python-integration*.txt`、`r20-2-impl-python-fix1-integration.txt`、`r20-2-impl-python-migrations.txt` |
| Python 修复聚焦 | `pytest -q tests/test_perp_ledger.py tests/test_real_execution_state_machine.py tests/test_deepcoin_adapter.py`；`… tests/test_real_execution_state_machine.py tests/test_real_execution_legacy_isolation.py` | 97 passed；69 passed | 实施者自验 | `r20-2-impl-python-fix1-unit.txt`、`r20-2-impl-python-fix2-unit.txt` |
| Python 全量（无库） | `env -u PG_DSN .venv/bin/python -m pytest -q` | 修复前 999 passed / 50 skipped；修复后 **1007 passed / 51 skipped / 0 failed**（跳过项全部是需要数据库的集成测试） | 实施者自验 / 主会话复跑 | `r20-2-impl-python-full*.txt`、`r20-2-main-python-full-no-pg.txt`、`r20-2-main-python-full-after-fix.txt` |
| Python 全量（带库） | 一次性 PostgreSQL 容器（68 个迁移文件按序灌入，`migrations ok=68 failed=0`）+ `PG_DSN=<一次性库> .venv/bin/python -m pytest -q -rs` | **1055 passed / 3 skipped / 0 failed**，172 秒。3 项跳过均为与本轮无关的既有环境依赖测试：`test_chart_smc_realdata.py:181`（需要本地真实行情数据）、`test_strategy_runner_integration.py:34`（需要 `runtime_sandbox` 角色）、`:123`（需要种子策略数据）。本轮相关的 50 项集成测试全部实际运行并通过 | 主会话复跑 | `r20-2-main-python-full-pg.txt` |
| Web 单元测试 | `node --experimental-strip-types --test tests/*.test.ts` | **462：461 通过、0 失败、1 跳过**（既有跳过项） | 实施者自验 / 主会话复跑 | `r20-1-impl-web-node-test.txt`、`r20-1-main-web-node-test.txt` |
| Web 类型检查 | `npx tsc -b --noEmit` | 退出码 0 | 实施者自验 / 主会话复跑 | `r20-1-impl-web-tsc.txt`、`r20-1-main-web-tsc.txt` |
| Web lint | `npx eslint src tests` | 实施者：0 errors，12 warnings；主会话复跑：0 errors，12 warnings（与实施者日志逐条一致），`eslint exit=0`。12 条 warning 都是 `react-refresh/only-export-components` 与 `react-hooks/exhaustive-deps` 类既有警告，位于本轮未改动的 7 个文件和 `i18n.tsx` 的既有导出结构（第 25、30、2160 行），不是本轮引入 | 实施者自验 / 主会话复跑 | `r20-1-impl-web-eslint.txt`、`r20-1-main-web-eslint.txt` |
| Web 构建 | `npm run build`（`tsc -b && vite build`） | 成功：`vite build` 5.31 秒，`build exit=0`；只有既有的「分包大于 500 kB」提示，构建未在工作区留下受版本管理的文件 | 主会话复跑 | `r20-1-main-web-build.txt` |
| 离线全链路 | `runtime/python/.venv/bin/python scripts/e2e/deepcoin_real_chain_check.py --out <dir>` | 两轮各 **213 / 213 / 0**，退出码 0 | 实施者自验 / 主会话复跑 | `r20-2-impl-chain-run-notes.txt`、`r20-2-main-chain-console.txt` |

没有把 skipped 或环境失败记为通过：现存的跳过项只有上面逐条列出的 3 个 Python 既有测试与 1 个 Web 既有测试。

## 离线协议路径与故障注入结果

**栈**（全部回环、一次性、用后清理）：空库的一次性 PostgreSQL 容器（Java 启动时 Flyway 完成 V1..V68 的真实迁移）；本轮 jar（在仓库外的副本构建，SHA-256 `bc21c24c48ca93bf7d87c99a51dceed00e7d9bd828ee1796063d8d5d24a12cc3`，内含 V67/V68 与 `com/tradepulse/execution/` 下 23 个类）；Python Runtime、策略 runner、执行引擎直接从工作区运行；假 Deepcoin 对每个私有请求校验方法、路径、四个请求头、测试 Key/Passphrase，并用测试 Secret 重算 HMAC（常量时间比较）。

**业务路径**：注册用户 → LIVE 加密账户 → Deepcoin MAINNET 连接 → 连接校验（签名只读）→ 资格接口 → 策略与 REAL 交易 → 开启 → 签名摄入 K 线触发信号 → `SignalPlanPoller` 建计划 → `autoExecute` 落订单与意图 → 执行引擎认领 → 假交易所收到通过 HMAC 校验的下单请求。没有直接写订单表或意图表。

| 场景 | 检查数 | 结果 | 要点 |
|---|---|---|---|
| SETUP | 82 | 全过 | 迁移、角色授权、四个账户（A1/A2/A3/A5）的连接签名校验（假服务的 uid/balances 计数逐次增加）、预热行情、T1/T5 计划开仓、影子交易资格返回 SHADOW |
| 1 开仓受理未成 → 查询 → 部分成交 → 最终成交 | 25 | 全过 | 订单 `LIVE/DEEPCOIN`、客户单号格式、意图状态推进、独立数值对账 |
| 2 明确拒绝 | 3 | 全过 | 订单与意图 `REJECTED`，`VENUE_REJECTED:51008`，零成交 |
| 3 超时未知不重发 + 重启恢复 | 13 | 全过 | 杀掉并重启引擎后下单 POST 计数仍为 1；恢复后绑定 `ordId`；断连变体保持 UNKNOWN（`TRANSPORT_ERROR`） |
| 4 重复成交推送 | 3 | 全过 | 同一 `tradeId` 只入账一次 |
| 5 挂单/部分成交撤单 + 停用并平仓 | 37 | 全过 | 正式平仓入口的市价单；撤单请求恰好 1 次；挂单未终态时停用并平仓被 409 `RESTING_ORDER_PENDING` 拒绝；全部成交后持仓清零 |
| 6 D3 冲突 | 4 | 全过 | 第二个同合约 REAL 交易被拒，零写请求 |
| 7 来源不明持仓/挂单 | 7 | 全过 | `VENUE_POSITION_UNATTRIBUTED`、`VENUE_ORDER_UNATTRIBUTED`，零写请求；清理后开启成功 |
| 8 杠杆不符 / 余额不足 | 4 | 全过 | `LEVERAGE_MISMATCH`、`MARGIN_INSUFFICIENT`，零写请求 |
| 9 开关关闭 | 7 | 全过 | `REAL_SUBMIT_DISARMED`；未发送意图被本地拒绝（`send_attempts=0`）；只读对账继续 |
| 10 停用后不新发 | 5 | 全过 | 未发送意图本地取消（`TASK_DISABLED`），再启动引擎零新增下单 |
| 11 旧影子路径 | 4 | 全过 | 只落 `LIVE_NOT_SUPPORTED` 影子单，状态为 SHADOW；REAL 交易状态为 RUNNING |
| 12 零外写总断言 | 11 | 全过 | 每个下单请求都能对应到预期订单且每个 `clOrdId` 恰好 1 次；撤单只作用于场景 5 的挂单且仅 1 次；无预期外的非 GET 写请求（无改杠杆/保证金/划转/条件单）；12 条意图的 `send_attempts` 已发为 1、零写场景为 0、绝无大于 1；Java/Runtime/runner/各引擎的启动环境基址全部为回环地址，日志无 `api.deepcoin.com` 连接尝试、无测试凭据与签名请求头原文 |
| 13 并发 worker + 重复驱动 | 8 | 全过 | 双引擎同时启动，下单请求恰好 1 次 |

**12 条意图的最终状态**：FILLED 4、REJECTED 2（交易所拒绝、开关关闭）、CANCELED 2（交易所撤单且保留已成交部分、停用本地取消）、UNKNOWN 1（断连变体，保持待核对）、OPEN 3（恢复后绑定的挂单）。PARTIAL 只在场景 5 里作为中间状态出现。

**假交易所收到的请求**（主会话复跑一轮，`r20-2-main-chain-fake-requests.json`）：共 273 个。写请求 11 个（`POST /deepcoin/trade/order` 10 个、`POST /deepcoin/trade/cancel-order` 1 个）；只读 262 个（成交明细 71、规格 39、杠杆 38、持仓 35、余额 26、查单 24、未成交列表 20、历史订单 1、`finishOrderByID` 4、uid 4）。下单请求体与官方示例逐字段一致：`{"clOrdId","instId","tdMode":"cross","side","posSide","mrgPosition":"merge","ordType":"market","sz"}`，`sz` 为整数张，不带 `reduceOnly`、`ccy`、`tgtCcy`。

**如实标注的局限**：
- 真实链路里的订单都是开多（`buy/long`）与平多（`sell/long`）——策略在这两轮里只产生了做多信号。开空/平空的字段映射由 `test_deepcoin_adapter.py`（四个组合的请求体逐字段断言）与 `test_perp_ledger.py`（空头的账务数值例子）覆盖，Java 侧 `hook_realLimitShortLeverageOrderCreatesOrderAndIntent` 覆盖做空订单落库，但全链路没有跑到做空。
- 「挂单态」由假交易所保持订单未成交来模拟；本轮没有正式入口会创建 REAL 限价单。
- 假交易所的成交价与手续费是脚本给定的数值，不是真实费率。
- 假交易所是按官方文档与 SDK 写的替身，不是真实交易所；字段或行为若与线上不一致，只能在联网核对或测试环境联调时发现。

## 数值账务例子

规则：`base = 张数 × ctVal`；开仓 `保证金增量 = base × 价格 / 杠杆`，`现金 −= 保证金增量 + 手续费`；平仓按比例释放保证金，多头 `盈亏 = (成交价 − 均价) × 平仓量`、空头 `盈亏 = (均价 − 成交价) × 平仓量`，`现金 += 释放保证金 + 盈亏 − 手续费`。

单元测试例子（`test_long_open_partial_close_full_close_numeric_example`，`ctVal=0.001`、5 倍）：开多 3 张 @100000、费 0.09 → 现金 −60.09，持仓 0.003 / 均价 100000 / 保证金 60；平多 1 张 @110000、费 0.033 → 释放 20、盈亏 10、现金 +29.967；平多 2 张 @110000、费 0.066 → 释放 40、盈亏 20、现金 +59.934。现金净变动 +29.811 = 盈亏 30 − 手续费 0.189。

全链路例子（真实链路，独立重算与数据库实际值逐项相等，见 `r20-2-main-chain-accounting.txt`；手续费为假服务脚本给定）：
- 场景 1（BTC，2 倍）：开多 14 张分两笔成交（4 张 @101000、费 0.10；10 张 @102000、费 0.25）。保证金增量 202 与 510，合计 712；均价 (4×101000 + 10×102000) / 14 = 101714.285714…；持仓 0.014 BTC；手续费合计 0.35；现金 100000 − 712 − 0.35 = 99287.65。
- 场景 3（同一账户）：平多 1 张 @102500、费 0.05。释放 712 × 0.001 / 0.014 = 50.857142…；盈亏 (102500 − 101714.2857…) × 0.001 = 0.785714…；现金 99287.65 + 50.857142… + 0.785714… − 0.05 = 99339.242857…；持仓余 0.013 BTC、保证金 661.142857…。
- 场景 5（ETH，`ctVal=0.1`，2 倍，独立账户初始资金 100000）：开多 4 张 @3000、费 0.10 → 保证金 600、现金 99399.90；平多 1 张 @3030、费 0.05 → 释放 150、盈亏 3、现金 99552.85；随后的 2 张平多单成交 1 张后撤单，已成交部分保留；剩余 3 张 @3060 全平、费 0.20 → 释放 450、盈亏 18；最终持仓 0，现金 99552.85 + 450 + 18 − 0.20 = 100020.65。

## 迁移与回滚

- **升级**：Flyway 自动执行 `V67__real_execution_route.sql`、`V68__order_submit_intents.sql`。两份迁移只加列、加约束、加表与索引，不改写存量数据；存量交易的 `execution_channel` 为 NULL，即影子。部署本轮版本后需要重跑 `tradepulse-bootstrap/scripts/create_runtime_executor_role.sql`（追加的授权可重复执行）。
- **约束**：`trade_tasks` 的 REAL 必须带连接、连接只能属于 REAL；意图的客户单号正则、状态枚举、张数为正整数、杠杆 1–10；`fills` 的 `(venue, venue_trade_id)` 部分唯一索引保证同一交易所成交只入账一次。真实 PostgreSQL 冒烟测试覆盖这些约束。
- **回滚**：先把 REAL 交易改回 SHADOW（保存接口即可，不需要外部请求），确认没有非终态意图（有的话先停用并等待对账收敛），再按相反顺序删除：`fills` 新增列与部分唯一索引、`order_submit_intents` 表、`trade_tasks` 两列与三条约束、`exchange_connections.status_reason`。回滚不调用任何交易所接口；已在交易所存在的订单与持仓不会被回滚撤销，需要人工核对。
- **迁移与引擎的先后**：引擎读取意图、对账列表、冲突检查这几个入口在意图表未迁移时按「无意图」处理，订单没有意图行就不会发送（有测试），所以未迁移时不会真实下单；强平扫描对 `trade_tasks` 新列缺失用 `to_jsonb` 兼容。要执行真实下单，必须先完成迁移并重启引擎。

## 未运行 / 限制 / 偏离

1. **未运行**：任何真实 Deepcoin 请求（含只读）；真实成交与资金验证（AC-7）；独立评审者的实跑。
2. **带库 Python 全量有 3 项跳过**（均为与本轮无关的既有环境依赖测试，原因见测试表）；Web 有 1 项既有跳过。
3. **真实链路未覆盖做空**（见上一节局限）。
4. **REAL 限价单没有正式入口**：计划执行、手工平仓、停用并平仓、反向信号只平仓都只产生市价单；限价映射与 tick 取整由适配器单测与引擎集成测试覆盖。
5. **与提示词设计输入的差异**：平仓不带 `reduceOnly`（与官方示例一致，merge 模式下带该参数的行为未核实）；查询只实现官方 SDK 口径的 `orderByID`，未知单恢复不依赖英文新版文档里支持客户单号查单的接口。
6. **杠杆需人工在交易所设置**：订单杠杆与交易所 `cross/merge` 杠杆不一致时拒绝，不自动修改。接口未传杠杆时按 1 倍；全链路里策略配置为 2 倍，交易所侧需与之一致。
7. **撤单被交易所明确拒绝时不自动重试**：意图回到 `OPEN`/`PARTIAL`（以查询为准）并记录 `CANCEL_REJECTED:<code>`，引擎不会自行再次请求撤单；需要再次调用停用或人工处理。撤单请求结果未知时保持 `CANCEL_SENDING`，同样不重发。
8. **运行开销**：每笔 REAL 订单在 Java 侧（计划生成、订单落库、Python 提交前）各做一轮交易所只读预检（规格、杠杆、余额、持仓、未成交），属于设计取舍；本轮未做缓存。链路里 10 次下单对应 262 次只读查询。
9. **既有测试曾访问外网**：主配置 `live-verify` 默认开启导致 Java 测试对 Binance 发真实 ping，本轮在测试配置中关闭；生产配置未改。
10. **场景 5 使用独立的 ETH 交易**而非复用 BTC 持仓：BTC 持仓后续场景仍要用，且假交易所的持仓状态按合约共享，第二个 BTC 交易会与归属检查冲突。
11. **取证脚本的前四轮失败**都是脚本自身问题（断言写错、端口残留占用、变量未定义、读到引擎提交瞬间的混合快照），已修；后端与引擎未因此改动。记录见 `r20-2-impl-chain-run-notes.txt`。
12. **`db-snapshot.json`（约 495 KB）未入库**：内容为各场景结束时订单、意图、成交、持仓行的快照，原件保存在本机 `/tmp/pir-r20/main-chain/`；检查项级结果已由 `r20-2-main-chain-console.txt` 覆盖。
13. **实施者的两份 Python 聚焦/集成日志只有结果行**，没有保留命令行；可复核的完整命令与输出以主会话复跑的全量日志为准。
14. **环境说明（与本轮改动无关）**：常驻服务 `tradepulse-bootstrap.service` 使用的仓库内 jar（`tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar`）修改时间为 2026-12-21 00:57:19，服务在 00:57:42 重启过一次。这不是本会话做的：该 jar 只含 V1..V62 共 62 个迁移，不含本轮的 V67/V68 与 `execution` 包，不是本工作区的代码；本会话的 jar 都在仓库外构建，没有执行过仓库内打包，也没有重启过常驻服务。主会话在全链路取证 jar 构建（01:32）前后比对的就是这次替换之后的文件，SHA-256 与修改时间一致。

## 提交与推送

- 源码、测试、迁移、契约文档提交：`e150cba0d20c6d46a14cd9ae812ed52313d69750`（103 个文件）。
- 实施报告、证据与 `state.yaml`：随后单独一个文档提交并推送，命令相同、不使用强推；文档提交的 SHA 不写入本文件（避免自引用），评审时以 `git log` 为准。
- 推送：`git push origin HEAD:features/261213-trend-smc-full-chain`，源码提交 `30645da..e150cba` 已推送（`push exit=0`），推送后 `git ls-remote` 读到的远端引用与本地一致。核对记录见 `evidence/r20-2-main-push.txt`。
- `state.yaml`：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 20`、`workspace.current_revision` 为源码提交 SHA、`artifacts.implementation_report: iterations/020/implementation-report.md`、`next_action` 指向独立评审。
