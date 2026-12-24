# 数字货币交易从新建到成交 · 初始计划

**交易可以新建并开启，完整运行尚未完备。** 用户可以在交易管理中选择账户、策略、标的和周期并开启任务。模拟盘已经有信号、计划、撮合和持仓记账，但历史行情补算能读到未来指标，本次也没有取得从新建四个业务对象到成交的当次端到端证据。实盘交易任务当前只做影子运行，独立的交易所下单通道还存在成交回写错误。

**2026-12-18 范围更新：** 用户已对 D3 作出裁决「仅本交易」。AC-4 的该项验收按下文「D3 裁决」执行；初始计划中「待对齐」「无法派工」的表述不再适用。

**2026-12-20 范围更新：** 用户已确定首个实盘目标为**深币（Deepcoin）USDT 永续**，并选择「暂不做真实下单」。AC-5、AC-6 先以 Deepcoin 永续的准入合同和离线协议证据推进；AC-7 保持 `UNVERIFIED`。见文末「P1 范围裁决」。

## 当前分支能走到哪里

以下链接指向本批次基线。判断以 Web 的“新建交易”及其默认后端路径为准。

| 环节 | 已接通的行为 | 影响运行的边界或缺口 |
|---|---|---|
| 账户 | 可创建 CRYPTO 模拟或实盘账户。模拟账户有初始资金，实盘账户可绑定加密保存的交易所授权。 | 实盘余额可手工录入。Binance 的连接校验至多走公共 ping，ACTIVE 无法证明私有交易权限与可用余额。OKX 走签名验证，Deepcoin 账号录入后仍缺执行适配。[账户服务](../../tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java#L141) · [连接验证](../../tradepulse-bootstrap/src/main/java/com/tradepulse/exchange/service/ExchangeConnectionService.java#L195) |
| 指标 | 在指标页试跑、保存自定义指标。策略用 `ctx["indicator"]("名称", 参数)` 读取本人 ACTIVE 指标，runner 合并默认参数并实际计算。 | 加载图表指标不会自动改变交易决策。按名称引用，指标被改名、删除或变为 ERROR 后，交易开启检查仍可能成功，到收盘时才报告策略错误。[指标页](../../apps/web/src/features/indicators/pages/IndicatorsPage.tsx#L383) · [保存与修改](../../tradepulse-bootstrap/src/main/java/com/tradepulse/indicator/service/CustomIndicatorService.java#L97) · [指标计算](../../runtime/python/tradepulse_runtime/strategy_runner/engine.py#L124) |
| 策略 | 用户可创建、复制、保存新版本。向导筛选同市场、本人、ACTIVE 且最新版本转译成功的策略。runner 按 ACTIVE 订阅的标的和周期选最新策略版本运行 `on_bar`。 | Python 语法检查与实际运行分开。每次事件给策略的 `ctx["params"]` 当前为空，脚本显式传给指标的参数有效。内置策略的参数面板、图表效果或回测结果不能单独证明用户实际采用的策略版本发出信号。[策略页](../../apps/web/src/features/strategies/pages/StrategiesPage.tsx#L391) · [向导](../../apps/web/src/features/trades/components/TradeCreateModal.tsx#L152) · [runner 查询](../../runtime/python/tradepulse_runtime/strategy_runner/db.py#L120) · [事件上下文](../../runtime/python/tradepulse_runtime/strategy_runner/engine.py#L288) |
| 新建、开启 | `POST /api/v1/trade-tasks` 默认关闭。单独 enable 后检查冻结、熔断、策略、行情、可分配资金等，在事务内启用订阅、绑定资金桶并写执行模式。MANUAL 留待确认，AUTO/AUTO_LIMITED 才进入自动派发。 | 有一根历史 K 线就能通过行情存在性校验。RUNNING 不能说明行情仍在推进或已有成交。详情有诊断及信号、计划、订单、成交、持仓、日志入口。[交易控制器](../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/api/TradeTaskController.java#L100) · [开启编排](../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java#L355) · [诊断](../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java#L150) |
| 模拟运行 | 5m 收盘行情写入后发通知，runner 写信号，Java 轮询器生成带任务归因的风控计划并按执行模式派发。Python 的默认 plan 路由认领订单、撮合、记账。已有按订阅运行的历史成交证据。 | 历史事件取最新窗口，指标可能使用事件之后的 K 线。runner 冷启动游标仅在内存，停机补算还需验证。仓库提供的 runner 角色脚本缺少当前读取指标、维护 zones 的授权，具体部署是否补授待核验。[行情入库](../../tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/ingest/CryptoIngestService.java#L121) · [行情补扫](../../runtime/python/tradepulse_runtime/strategy_runner/app.py#L164) · [计划归因](../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java#L289) · [撮合入口](../../runtime/python/tradepulse_runtime/execution_engine/main.py#L115) · [角色脚本](../../tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql#L28) |
| 实盘运行 | 启用 LIVE 任务会返回影子提示，符合现有账户与交易需求。下层另有 Binance、OKX 的现货市价单代码，执行器有实盘和主网开关。 | 任务订阅省略连接 ID，计划轮询器写入 `LIVE_NOT_SUPPORTED` 后返回，成交回写函数还引用未定义的 `allocation_id`。默认开启或只打开 worker 开关都不能跑通此路径。永续、开空、杠杆也超出现货适配器能力。[订阅配置](../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java#L863) · [影子分支](../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java#L290) · [交易所执行器](../../runtime/python/tradepulse_runtime/execution_engine/engine.py#L378) · [回写错误](../../runtime/python/tradepulse_runtime/execution_engine/engine.py#L322) |

## 证据与限度

- **已复现模拟盘前视。** 复用 `test_strategy_runner_indicator_ctx.py` 的五根 bar（收盘 10、11、12、13、14）、三期均线和内存数据库替身。把第 3 根的 open time 交给真实 `handle_candle`，策略取指标尾点。事件为 08-03，得到的尾点却为 08-05、均线 13。该事件的正确结果是 08-03、均线 11。正常跟随最新 bar 与补处理历史 bar 需要分别验收。[取数窗口](../../runtime/python/tradepulse_runtime/strategy_runner/db.py#L69) · [事件处理](../../runtime/python/tradepulse_runtime/strategy_runner/engine.py#L231) · [现有测试夹具](../../runtime/python/tests/test_strategy_runner_indicator_ctx.py#L122)
- **已复现实盘回写失败。** 用含账户、标的、方向和资金桶的测试订单及构造的 `MarketFill` 调用真实 `apply_live_fill`，在发出数据库读取前即报 `NameError: name 'allocation_id' is not defined`。提交路径先提交外部单号，再调用此函数。对账用例替换了该函数。[提交顺序](../../runtime/python/tradepulse_runtime/execution_engine/engine.py#L473) · [对账测试](../../runtime/python/tests/test_live_reconcile.py#L84)
- **本次实际复跑。** Java 用 Testcontainers 通过 4 个 `TradeTaskApiTest` 用例（默认关闭、启用编排、实盘影子、信号到订单归因）。Python 通过 125 个组件用例（指标上下文、注册表、执行路由、模拟撮合和保证金、实盘对账、OKX、交易开关）。Web 的账户筛选、交易筛选及格式化测试通过 33 项。Python 无交易所联网，Web 用例没有操作浏览器。精确命令见[首轮派工](implementation-prompt.md)。
- **已有端到端证据的边界。** 12 月 8 日报告记录了从订阅到模拟成交、持仓及提醒。当前 Java 归因用例直接插入信号，现有自检在无开启任务、无信号或无已执行计划时可以零退出，也接受实盘影子。本轮未用真实资金、交易所测试网或正在运行的业务账户做验证。[历史报告](../../docs/e2e/2026-12-08-paper-chain-acceptance.md#L60) · [Java 用例](../../tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskApiTest.java#L1422) · [只读自检](../../scripts/e2e/trade_chain_check.py#L128)

## 交付顺序与验收

批次目标是用户在 Web 选择一组有效的数字货币账户、指标驱动的策略和交易参数后，能够开启交易、看到成交或具体阻断原因，并能停止交易。以下均为拟实施和验收的工作。首轮只派 AC-1 至 AC-3。

| 步骤 / 交付优先级 | 验收项 | 实施动作与独立验收入口 |
|---|---|---|
| 1 · P0 首轮 | AC-1 业务对象真实关联 | 在隔离库用正常页面或同一组正式 API 建 CRYPTO/PAPER 账户、本人自定义三期均线、调用该均线的私有策略和 AUTO 交易。新建时为 OFF，开启后查到所选账户、标的、周期、ACTIVE 订阅、资金桶和执行模式。保留四个对象的关联以及可重做的 Web 操作步骤。 |
| 2 · P0 首轮 | AC-2 收盘事件只用当时可知数据 | 先复现上述五根 bar 的偏差，再按事件时间获取 warmup 窗口。策略的 bar、bars、指标、由此计算的高周期输入和结构区域都遵守同一截止时间。第 3 根 SMA=11，第 5 根 SMA=13，跨阈值才发出信号。用仓库角色脚本初始化的工作进程验证真实读写，补齐经证实缺失的最小表或序列权限。 |
| 3 · P0 首轮 | AC-3 一笔可归因的模拟成交 | 通过签名的行情摄入接口逐根送入对齐、已收盘的 5m 行情。由 runner、Java 计划轮询器、撮合 worker 生成绑定该任务的信号、计划、FILLED 订单和成交。核对资金变化、资金桶及持仓数量与成交一致。重复投递同一根 K 线后无额外成交。严格验收按本次任务 ID 限定，缺任一步均失败。 |
| 4 · P0 后续 | AC-4 运行、停用和异常可解释 | 从交易详情核验 MANUAL 的待确认与主动确认、AUTO 的限额或冻结拒绝、关闭及恢复。分别制造停更行情、指标改名或失效、断开通知及重启，能区分等待行情、无触发、执行错误及风控拒绝。停用期间与恢复时均不得补开陈旧订单。按 D3「仅本交易」验收：反向信号只能读取并平掉本交易自己的持仓；同账户、同标的、同桶的其它交易持仓及待成交平仓单不得被用作判断、复用或关闭；核对交易详情持仓、停用并平仓的边界与账务。 |
| 5 · P1 | AC-5 实盘准入和路由一致 | 确认首个目标交易所与产品后，在向导、enable、订阅、计划、建单和提交前校验同属主连接、环境、签名授权、可用余额、产品能力和风控。区分影子、人工和自动。缺授权、账户冻结、风险开关关闭、交易对或方向不支持时均给出原因，外部下单请求数为零。已存在的影子任务和既有订阅不得因升级自动转真。 |
| 6 · P1 | AC-6 成交、对账与恢复 | 用所选交易所的离线协议回执经过正常计划和执行路径，覆盖成功受理尚未成交、部分成交、最终成交、可确认的拒绝、超时结果未知、重启、重复推送和撤单。使用稳定客户单号及成交去重，检查手续费、现金、持仓、桶归因和订单状态；同一交易意图最多一张外部单，记账与外部累计成交一致。核实停止新单和处置在途单语义。 |
| 7 · P1 | AC-7 外部测试环境成交可核对 | 在所选交易所的 Testnet/Demo 环境，用有对应交易权限的测试账户和测试资产，从同一交易向导开启，收盘信号驱动一笔真实测试网成交。用外部单号、成交量、价格、手续费、余额/持仓变化对照本地明细，停用后新信号不再提交。保留脱敏证据。模拟回执通过只计入 AC-6。 |

首轮以一笔可反查的 PAPER 成交尽早验证四个业务模块及行情时点。A 独立验收所有 P0 后再派发 P1。若运行分支本来就满足某项，只需补足正常入口的证据。PIR 评审以七项必达结果为分母，本次完成初始规划，尚无实施评分。

## 依赖、决策和运行边界

- 首轮以 Binance 现货标识、5m 周期和可控收盘价格作为 PAPER 验证样例，覆盖现有公开 API 与默认 plan 路由。需要隔离 PostgreSQL、Java API、指标试跑所需的 Python HTTP runtime、strategy runner、execution engine。隔离行情可复用正式摄入接口，根 Compose 的 workers profile 只包含部分进程。[Compose](../../docker-compose.yml) · [市场数据入口](../../tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/ingest/CryptoIngestController.java#L50)
- 冷启动补扫的游标保存在内存，旧记录可能反复落在窗口以外。历史反向信号路径在派发模式检查前按账户与标的枚举持仓；D3 已于 2026-12-18 对齐为「仅本交易」，由第 17 轮落实持仓归属及动作边界，首轮空仓买入的验证仍有效。[runner 游标](../../runtime/python/tradepulse_runtime/strategy_runner/app.py#L52) · [反向平仓](../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java#L346)
- **实盘范围待定。** 建议首个演练选 Binance Spot Testnet 的市价买入与卖出现有持仓，以复用现货适配器。若用户实际要运行分支中的永续趋势/SMC 策略，则 P1 要先明确交易所、合约、杠杆、开平仓及保护单规则，按该市场验收。现货演练不能替代永续验收。测试网访问和测试凭据是 AC-7 的外部依赖，主网资金操作需要单独的上线安排。上述选择均不影响首轮。[分支既有审查与待决事项](../../docs/references/requirements/2026-12-13-trend-smc-fullchain-review-and-plan.md) · [原影子运行约定](../../docs/references/requirements/2026-12-09-account-trade-management-requirements.md#L523)
- 实盘部署前还须对齐在途订单处置、断线重连、最低数量/精度、保护性止损及账实差异处置。执行器遇到提交异常会标本地拒绝，现有对账跳过无外部单号记录。撤回新增功能时先停止新单并对账仍在途的单，保持查询和成交回写可用，再退回影子运行。[执行器](../../runtime/python/tradepulse_runtime/execution_engine/engine.py#L438) · [对账](../../runtime/python/tradepulse_runtime/execution_engine/reconcile.py#L61)
- 本批围绕一条可验证的数字货币交易生命周期。既有分支文档中的策略寻优、全量 SMC 概念、回测报表和多周期图表布局可单独推进。策略表现或盈利率不作为此功能的验收项。

### D3 裁决（2026-12-18）

- 用户选择：**仅本交易**。反向信号只能作用于本交易自身持有的反向持仓；不得因为同账户、同标的、同资金桶或同一策略而读取并平掉其他交易的持仓，也不得复用、改写或关闭其他交易的待成交平仓单。
- 交易任务（`trade_task_id`）是授权边界。账户和个人所有权仍用于访问控制，资金桶仍是共享额度与统计口径；同桶的多个交易分别保有自己的持仓归属，关闭其中一个只释放该交易的占用。
- 该边界同样适用于以交易为作用域的持仓展示和「停用并平仓」：只展示、只平本交易自己的部分。账户级人工平仓是用户显式操作，仍保留；候选不唯一时必须有明确消歧，不得任意挑一笔。升级前无法确定归属的存量持仓不追认给某笔交易，自动反向不得平掉它们。
- 第 17 轮在 AC-4 下交付这一范围；第 16 轮已通过的 AC-1 至 AC-3 与 F-15 修复不得回归。AC-5 至 AC-7 的外部前提和实盘能力不因本裁决改变。

### P1 范围裁决（2026-12-20）

- **首发市场和交易所：** 深币（Deepcoin）USDT 本位永续，首期支持 BTC、ETH 两个品种（Binance 行情/策略标的 `BINANCE:SWAP:BTC-USDT`、`BINANCE:SWAP:ETH-USDT` 映射到 Deepcoin 的 `BTC-USDT-SWAP`、`ETH-USDT-SWAP`）。行情和策略计算仍在 Binance 永续标的，Deepcoin 只承担交易执行；不伪造 Deepcoin K 线，也不把 Deepcoin 符号当成新的行情订阅。交易所的 `ctVal`、`lotSz`、`minSz`、`tickSz` 等必须以实际合约接口结果为准，不按 1 张等于 1 枚币假设。
- **用户授权边界：** 用户于 2026-12-20 对「AC-7 测试环境」选择「暂不做真实下单」，明确先推进 AC-5、AC-6，AC-7 保持未验证。任何阶段都不测试真实资金下单；可编程测试网不存在已核实入口，因此 AC-6 的验收证据是经过真实适配器和隔离网络替身的离线协议回执，不能写成交易所实盘或测试网成交。真实凭据不写入仓库、PIR 文档、证据或日志。
- **产品设置：** 本轮只支持全仓（`cross`）和 `mrgPosition=merge`；不调用设置杠杆、保证金模式、持仓模式、划转、条件单或平仓等写接口。真实提交前只读核对账户现有设置与交易意图一致，不一致时给出原因并拒绝。现有风险口径的杠杆上限 1–10 不变。
- **真实执行与影子分离：** 旧任务和既有订阅默认仍是影子运行，不因升级自动转真。真实提交必须有用户显式选择、显式连接绑定和默认关闭的运行开关，并由界面、开启、计划、建单、提交前共同检查。AC-5、AC-6 通过不等于获准真实下单；真实启用仍须用户另行授权，且须在后续补足保护性止损、两腿互斥、裸仓兜底和异常处置。此前的在途单处置、断线恢复、最低数量/精度、账实差异原则仍适用。
- **D3（仅本交易）不因接入实盘而放宽：** 交易所账户可能已有非本应用建立的持仓，或有多笔本应用交易共用同一账户/标的。无法把交易所净持仓和挂单唯一归到本交易时，真实提交必须拒绝，不得推定归属、平掉或撤掉其他来源的仓位/订单。首期采用显式、可验证的单交易占用约束（同一 Deepcoin 账户与合约同时只允许一笔活动真实交易，且不存在来源不明的同合约持仓/挂单），并在停用、平仓及恢复时继续按本地交易归属处理。

## 工作区与交接

- 任务根目录为当前仓库 `.`，批次为 `pir/2026-12-13-001-crypto-trade-lifecycle/`，使用 PIR 2.3.0 自行规划。用户未提供 ACP 方案。
- 分支 `features/261213-trend-smc-full-chain`，基线 `be198625602b82572dfd27949afd4f08a233f338`。与既有审查基线 `8606b75` 比较，仅新增审查文档。规划开始时 Git 仅列出三个已有未跟踪截图目录 `gui-test-screenshots/`、`gui-test-screenshots-r2/`、`gui-test-screenshots-r11/`，归属未核实，排除在本批修改之外。
- 本次产物为本计划、[首轮实施提示词](implementation-prompt.md)及[状态索引](state.yaml)。后续按派工触及 `apps/web/`、`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/` 及对应阶段 spec/API。接口行为变更遵循仓库的同 slug 约定。首轮没有待用户回答的阻塞问题。

### 第 28 轮说明（2026-12-22，仅追加；上文已裁决结论未改动）

- 用户于 2026-12-22 选择 C：先补齐 AC-7 前置能力（保护性止损、两腿互斥、裸仓兜底与异常处置），再准备 AC-7 验收。第 28 轮据此交付 `V71__position_protection.sql` 与 Java/Python 两侧实现，详见 [持仓保护设计](../../docs/superpowers/specs/2026-12-22-position-protection-design.md)、[保护 API](../../docs/superpowers/api/2026-12-22-position-protection-api.md) 与 [AC-7 验收清单](../../docs/superpowers/specs/2026-12-22-ac7-acceptance-checklist.md)。
- 触发单字段以重新核对的 CCXT 源码（提交 `e6fea731`）为准；真实 Deepcoin 触发单行为在真实环境验证前不视为已验证。本节不改变「P1 范围裁决」中的任何授权边界：真实启用仍须用户另行授权，AC-7 仍 `UNVERIFIED`，真实执行开关默认关闭。
- 保护仅覆盖 REAL 任务经计划开仓且 input 带 `stop`/`target` 的路径；两者皆空保持既有行为。REAL 开仓带方向非法的 `stop`/`target` 时在零写入阶段 fail-closed 拒绝。

### 第 33 轮说明（2026-12-23，仅追加；上文已裁决结论未改动）

- 用户于 2026-12-23 明确指示「明确推进 AC-7」。第 33 轮据此推进 AC-7 的离线执行准备：AC-7 脱敏证据导出器（R33-1）、真实 PostgreSQL + 本地回环替身全链路证据闭环演练（R33-2）、文档与干净树证据（R33-3），派工见 `iterations/033/repair-prompt.md`。
- 本轮不执行真实 Testnet/Demo 下单，不访问真实交易所/测试网，不使用或回显真实凭据，零外网；不改变上方「P1 范围裁决」的授权边界。真实 AC-7 仍为 `UNVERIFIED`，整体 6/7；待用户提供已确认的 Testnet/Demo 环境、测试账户/测试资产、凭据注入方式并另行书面授权（环境、账户、标的、最大张数/名义、时间窗、执行人、`TRADEPULSE_ALLOW_MAINNET` 是否允许及是否允许触发保护并平仓）后另行派工。

### 第 35 轮说明（2026-12-24，仅追加；上文已裁决结论未改动）

- 用户于 2026-12-24 在评审请求中明确最终目标：「实现 macd 默认参数的金叉买、死叉卖下单开启交易，也就是使用 macd 金叉死叉构建策略，开启模拟账户交易，应用到 eth 上」。该目标属于 PAPER 路径（AC-1..AC-4），不依赖 AC-7 的真实测试环境。
- A 据此在 HEAD `b9cdf31` 上用隔离栈（HEAD jar、独立 PostgreSQL、正式 API、零外网）做了目标导向复核，见 `iterations/034/review-supplement-001.md` 与证据 `iterations/034/evidence/review-034s1-*`。结论：信号层正确（默认参数 12/26/9、金叉买/死叉卖、不读未来数据，独立复算逐位一致）；自动执行层有两处阻断缺陷 F-98（分仓层级额度整单拒绝 AUTO 信号计划；交易级「单笔名义上限」同样只拒不收敛）与 F-99（每日计划上限拦截本交易反向平仓），另有既有缺陷 F-101（自有账户新建向导死路）。HEAD 上已实测可行的两条绕行：策略信号自带 4.17%–8% 止损，或把交易「单笔风险比例」降到 0.3%（金叉买、死叉卖均成交）；建交易时设「单笔名义上限」不可行（零成交）。**AC-4 改判 FAIL**，AC-1..AC-3、AC-5、AC-6 维持 PASS，AC-7 仍 UNVERIFIED，整体 5/7。
- 第 35 轮据此派发缺陷修复 R35-1（F-98）、R35-2（F-99）、R35-3（F-101）与目标场景回归证据 R35-4，见 `iterations/035/repair-prompt.md`。
- **不在第 35 轮范围**：交易方向约束（只做多/只做空，F-100：空仓时的死叉在 AUTO 下会自动开空，是否新增按交易限定方向的能力待用户裁决）、MACD 策略模板（F-102，计划内下一轮候选）、真实 Testnet/Demo（AC-7 的外部前提与授权要求不变）。
- 本节不改变「P1 范围裁决」的任何授权边界：不授权真实使用，真实执行与保护开关默认关闭；AC-5、AC-6 通过不等于可上线。
