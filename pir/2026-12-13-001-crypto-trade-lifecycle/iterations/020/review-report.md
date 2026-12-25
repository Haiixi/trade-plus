# 第 20 轮独立评审报告：深币永续真实准入与离线协议执行的并发、风控和成交恢复

- 任务：`2026-12-13-001-crypto-trade-lifecycle`
- 分支：`features/261213-trend-smc-full-chain`
- 送审源码：`e150cba0d20c6d46a14cd9ae812ed52313d69750`（父提交 `30645da4f0322f683ad4ef5f3978cbd380edba1a`）
- 送审文档/评审起点远端 HEAD：`71f295ea6deb90167366859d8236ab7d1e3911a2`
- 评审时间：2026-12-21 03:50–04:20 CST
- **结论：CHANGES_REQUESTED。R20-1（AC-5）与 R20-2（AC-6）均未通过。真实入口、读回、路由和部分协议能力已实现，但实盘资金/风险口径、停用与引擎回执的并发安全、成交级资金桶归因及多页恢复仍有阻断缺陷。**
- PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"PASS","AC-5":"FAIL","AC-6":"FAIL","AC-7":"UNVERIFIED"}
- 本轮执行者评分：**64/100**（从 100 逐笔扣分：停用/回执无版本竞争 −10；实盘风控仍取手工权益或静态分配额 −9；资金桶按计划订单而非实际成交计算 −6；单页查询与单次恢复制造漏成交/永久待核对 −6；准入与发单不原子、本地守卫不完整 −3；回执身份核验不足 −1；读回/文档/界面一致性及报告计数 −1）。

## 一、结论与进度

| 项 | 结果 | 依据 |
|---|---|---|
| R20-1 / AC-5 | **FAIL** | 真实执行路由和只读授权校验已接入，但真实风险仍用本地手工权益/静态资金桶（F-23）；Java 准入后到引擎发单前无原子失效保护（F-26）；另有 F-28 读回与界面一致性问题 |
| R20-2 / AC-6 | **FAIL** | 客户单号、幂等键、持久意图、协议映射等基础已交付，但 Java 停用与 Python 回执存在无版本竞争（F-22）；资金桶按订单估算而非实际成交（F-24）；单页读取、过早终态与一次性恢复会漏成交或永不恢复（F-25）；F-27 身份核验不足 |
| AC-1 至 AC-4 | PASS（保持） | 本轮不改写此前 P0 闭环；B 的 Java 1403/0/0/0 证据未显示 P0 回归。A 因无 Docker，未独立重跑 P0 集成子集 |
| AC-7 | UNVERIFIED | 按用户 2026-12-20 决定暂不做真实下单；A 本轮未使用真实凭据或真实资金账户进行验收 |
| 本轮目标 | **0/2** | R20-1、R20-2 均交 CHANGES_REQUESTED，进入第 21 轮修复 |
| 本轮执行者评分 | **64/100** | 见逐笔扣分 |

- 整体验收进度：**4/7 = 57.1%**；P0 **4/4 = 100%**；P1 仍 **0/3** 通过（AC-7 按用户决定暂不验证）。
- 本轮关闭的阻断发现：无。新增开放：F-22、F-23、F-24、F-25、F-26；非阻断 F-27、F-28、O-1、O-2。
- **这不是 P0 回归，也不是扩大范围。** 第 20 轮是第一次验收第 19 轮后新增的 P1 LIVE 执行增量。以下缺陷均直接落在 R20-1 的 #2/#3/#4/#6 或 R20-2 的 #2/#3/#4/#5/#6/#7 上；未把 AC-7、保护性止损或真实下单纳入本轮。

## 二、送审核验与评审方法

1. **基线与范围。** 评审时本地与 `origin/features/261213-trend-smc-full-chain` 均为 `71f295e`（送审文档提交）；送审源码 `e150cba` 的父提交为 `30645da`，`30645da4..e150cba` 共 **103 个文件、+22563/−151**，均在状态文件允许路径内；没有把 `pir/` 或未授权源码混入送审源码提交。
2. **材料齐全。** 已核对 `state.yaml`、`iterations/020/repair-prompt.md`、`iterations/020/implementation-report.md`、对应 evidence 与 Git 记录。报告自报 R20-1 PASS、R20-2 PASS，并披露未使用真实凭据、未联真实交易所、AC-7 未验证；交付证据的来源与边界是清楚的。
3. **独立只读复核。** A 主审逐条检查本轮实际代码，并并行开展三路只读复核：Python 协议/对账与本地守卫、Java 准入/风控/停用/Web 合同、Web 显示与测试。三路均未修改业务源码、未调用真实网络写接口；A 对关键发现重新沿调用链核对源码后写入本报告。
4. **A 独立 Java 实跑。** 用本机 JDK 25、Maven 3.9.5 执行 `mvn -o -B -pl tradepulse-bootstrap test`（输出至工作区外临时文件），结果 **1357 run / 8 failures / 700 errors / 0 skipped，BUILD FAILURE**。700 个 errors 是 Testcontainers 无法连接 Docker/PostgreSQL；8 个 failures 是未修改的 Java Chart worker 退出/隔离既有用例（日志含 WorkerExit(9009)）。这不能证明全量通过，也没有证据表明是本轮 diff 造成；详见 [A 独立验证摘要](evidence/review-r20-java-focused.txt)。
5. **未独立执行。** 本机无 Docker、无可用 PostgreSQL/WSL，A 未独立重跑 B 的 Python 带库集成、Web 测试、全量 Java integration、真实 PostgreSQL/Spring 启动；也没有真实交易所或测试环境成交证据。B 的 1403/0/0/0（Java）、1055 pass/3 skip（Python 带库）、462 中 461 pass/1 skip（Web）是 B 自验记录，A 核对日志与代码但未冒充独立实跑。
6. **评审深度。** 本次结论结合 B 的测试证据、A 的独立静态调用链核对、A 可运行的 Java 全量遇到的真实限制，以及代码中可直接判定的状态竞态/查询边界。对需要真实数据库并发和真实交易所的时序，报告列为必须由 B 在下一轮补证；不会因“B 单测全绿”而判定满足。

## 三、已确认通过的部分

- **R20-1 的入口与只读授权基础成立。** 新增了显式 REAL 交易开关/授权和 Deepcoin USDT 永续准入检查；错误路由、无效账户/连接、未开启、被停用等路径在 HTTP 准入及 Python 本地守卫中均有拒绝逻辑；Deepcoin 只读签名与合约/账户/持仓/挂单读取有对应实现与测试。Web 默认不显示为可真实下单，未发现客户端能直接设置 `armed`/`enabled` 绕过后端授权的证据。
- **R20-2 的持久协议基础成立。** 客户单号在发单前持久化，本地 intent 绑定外部 `ordId`，具备 DB 唯一约束和状态查询/撤单接口；回执映射区分 ACCEPTED、PARTIALLY_FILLED、FILLED、CANCELLED、REJECTED、UNKNOWN 等，并覆盖了正常下单、拒单、超时、部分成交、撤单、重启等离线场景。真实路径以显式 REAL 执行与模拟/影子路径隔离，本轮没有发现把模拟成交冒充真实成交的路径。
- **测试投入与证据记录是真实的。** B 的 Java/Python/Web 证据文件、测试数量、脚本与场景对应关系可读，A 检查的 8 个 Java failures 不在本轮修改文件内；这些不抵消下面阻断缺陷，但也不应以虚构理由否定已交付的基础。

## 四、必达项逐项复核

### R20-1（AC-5）— FAIL

**已通过的部分：** Deepcoin 只读授权签名、路由绑定、显式开关、真实账户/连接/交易校验和基础风控有实现；默认影子路径未被错误切到 REAL。问题不在“完全没有真实入口”，而在真实风控依据不成立、以及准入之后状态可能立刻失效。

#### F-23（P1，阻断 AC-5）：REAL 风控仍以本地手工权益或静态资金桶分配额计算

- `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RealExecutionAdmissionService.java:330-342` 调用 `orderRiskEvaluator.evaluateCore(account, ..., MODE_LIVE, allocationId)`，传入的是本地 `Account` 和分配额。
- `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/OrderRiskEvaluator.java:139-146` 取 `valuation.equityOf(account)`；存在资金桶分配时改取 `allocation.getAllocatedAmount()` 作为权益/预算基准。
- `tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java:156-157,210-217` 允许创建 LIVE 账户时由用户填写初始 `cash`；`:483-533` 的 RESET 可再次用人工输入覆盖现金。交易所只读 `availableUsdt` 查询用于保证金/资格路径，但不能把本地手工 `cash` 或静态分配额变成交易所真实权益。
- 结果：用户手工调低/调高本地现金或分配额即可改变 REAL 的单笔限额、仓位规模、回撤阈值等风控结论；真实交易所保证金/权益不是这些阈值的依据。这直接违反 R20-1 #4“真实余额与风险只能使用真实交易所只读余额/真实账户/有效规格，不得把模拟或手工可编辑余额当作实盘风险限额依据”。
- **关闭条件：** REAL 风险路径必须明确使用交易所只读返回并经验证/对账的权益、可用保证金、持仓/挂单暴露及有效合约规格；本地手工 cash 与静态分配额不得作为实盘风险分母。若交易所读失败、数据过期或无法确认，必须零外部写并给出明确错误，不能回退到本地数字。必须增加一组纯/集成测试：仅修改手工 cash、执行 RESET 或改变静态桶分配额，不改变 REAL 风控门槛；同时覆盖真实权益降低后立即限制开仓、以及无有效权益快照时拒绝发单。

#### F-26（P1，阻断 AC-5）：Java 准入结论与 Python 发单之间不是原子预占，执行前本地守卫不完整

- `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RealExecutionAdmissionService.java` 的 HTTP 准入会读取账户、连接、风控、价格/资金桶状态并返回允许；Python `runtime/python/tradepulse_runtime/real_execution.py:551-560` 到发单才把 intent 从 PENDING 经 CAS 抢到 SENDING 并提交事务，随后才 POST。准入到 POST 之间没有与停用/冻结/熔断/风控状态变更共享的锁、版本或一次性许可校验。
- Python `real_execution.py:193-280` 的本地守卫覆盖路径、连接 ACTIVE、误单账户/连接、D3 归属等，但没有在发单前重验账户冻结、风控 kill/cooldown、最新风控限额/价格新鲜度、资金桶预算、交易所保证金及持仓归属变化。`closed` 分支只对 `is_open` 检查 enabled/suspended/archived，平仓分支因此可跳过归档/停用状态；即使这是有意允许“平仓减仓”，也必须与“用户停用后不得发起新单”分开，不能无差别放行。
- 结果：准入通过后，用户停用交易、冻结账户、熔断、风险限额收紧或价格陈旧，引擎仍可在旧准入下向交易所发真实委托。R20-1 #3/#6 明确要求停用/无效状态即时零外部写，R20-2 #3/#6 也要求超时、未知、停用后不可再发新单；“JVM 内最后检查过一次”不足以关闭此竞态。
- **关闭条件：** 给出跨 Java 准入与 Python 发单的一致协议：准入要有可撤销/带版本的短期授权，发单前在持久层原子地复核仍有效；任一门禁变化要使旧准入失效。所有非减仓的发单（含用户未显式授权的平仓）在停用/冻结/熔断/限额/数据陈旧等不允许状态下必须拒绝。合法的“停用并平仓”或减仓应有单独、可审计且受 D3 归属限制的通道，不能靠跳过守卫实现。必须用并发测试/故障注入证明：HTTP 准入后收到停用、冻结、限额收紧、kill switch、归档、连接断开、价格过期时，**不会产生新的交易所下单请求**；已经存在且合法归属的减仓请求不受误杀。

#### F-28（P2，非阻断但本轮不能留作“完成”）：连接校验失败可被 GET 读回为 verified=true，且内部文档/界面与合同不一致

- `tradepulse-bootstrap/src/main/java/com/tradepulse/exchange/service/ExchangeConnectionService.java:314-316` 的本次 verify 网络不可达路径传 `verified=false`，但 `:402-404` 的 `toResponse(connection)` 按连接状态重算 `ACTIVE -> verified=true`；`:119/:125/:133` 的列表/详情 GET 使用该重载。于是“校验失败”的即时响应与随后 GET 读回可能矛盾，API 文档 `docs/superpowers/api/2026-12-20-deepcoin-perpetual-real-execution-api.md:28,55` 的“网络错误 verified=false”没有在持久/读回语义上成立。
- 新内部准入文档 `.../2026-12-20-deepcoin-perpetual-real-execution-admission-design.md:173` 把失败码 `REAL_SUBMIT_DISARMED` 标在 `passed=true` 示例；实际通过码是 `REAL_SUBMIT_ARMED`（`RealExecutionAdmissionService.java:233`）。
- Web `AccountAuthorizationPanel.tsx:109-112` 使用本次响应，A **未证实**当前页面会立即显示绿色；但 `RealEligibilityPanel.tsx:93` 不区分 `passed`，`executionFormat.ts:121-125` 与 `enumLabels.ts:164-200` 缺失部分通过码中文映射；`TradeEnableDialog.tsx:121-127` 的确认按钮只按 ack 禁用，loading/error/disallowed 仍可点击，虽然后端会再拒绝，未形成授权绕过。
- 另有 O-1：实施报告声称旧设计文档两处各改 1 行，实际 diff 为 2 行；O-2：工作区存在未跟踪 `tradepulse-bootstrap/%SystemDrive%/`，不是本轮授权交付，应清理或说明来源，不得提交进修复轮。
- **关闭条件：** GET 必须返回与最近一次真实校验一致的 `verified/reason`（无法确认时不得按 ACTIVE 推断为真）；修正准入文档示例、前端错误/通过码映射和不可用按钮；补 GET 读回/错误重试测试。此项不单独阻断 AC-5，但在本轮报告的状态为 FAIL 时不能写成“全部已解决”；若 B 选择修复，应与 R21-1 一并交付。

### R20-2（AC-6）— FAIL

**已通过的部分：** 意图持久化、客户单号、外部单号绑定、基础状态机、离线响应解析和若干回执/撤单路径已实现，测试场景数量真实。问题在并发写、实际成交归因和多页/迟到成交的恢复完整度。

#### F-22（P1，阻断 AC-6，同时影响 AC-5）：Java 停用与 Python 回执互相覆盖，存在幽灵新单和终态丢失

- `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java:670-805` 的 `disable` 持有的是 `trade_task` 锁；`:702-704` 读取 `orderSubmitIntents` 后对 PENDING 直接置订单 CANCELLED、intent CANCELED 并 save（`:778-790`），对 OPEN/PARTIAL 直接置 CANCEL_PENDING（`:791-798`），没有 intent 行锁/版本检查。
- `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/domain/OrderSubmitIntent.java:25-30` 无 `@Version`；`runtime/python/tradepulse_runtime/db.py:1694-1708` 的 `claim_submit_intent_sending` 只在 PENDING→SENDING 做 CAS，但 `real_execution.py:374-441` 的 `_persist_place_result` 与后续回执/恢复在更新 intent 时**没有传 `expected_state`/`expected_states`**（db 的 `update_submit_intent:1648-1691` 本已支持条件更新，额度可用却未使用）。
- 典型坏序列：A 在 Java 读到 PENDING 后准备取消 → B 的引擎已 CAS SENDING 并向交易所 POST 成功 → A 把它写 CANCELED → B 的 Accepted 回执无条件把状态覆盖回 OPEN；或 A 已置 CANCEL_PENDING → B 的迟到 Rejected/Unknown/PARTIAL 回执无条件覆盖，导致取消/终态丢失。反过来，若 Java 先把 intent 写入终态，Python 仍认为 SENDING 或再次恢复，可能重复处理回执或错过撤单。
- 结果：停用后交易所仍出现未由用户意图允许的新单，或本地撤销/终态被迟到回执覆盖；这同时违反 R20-2 #2/#3/#4 和 R20-1 #6。
- **关闭条件：** Java 与 Python 对同一 intent 的并发写入必须通过同一持久化协议串行化（行锁、版本列或带 `WHERE state IN (...)` 的 CAS 均可，但需覆盖所有写入点）。终态（FILLED/CANCELLED/REJECTED）不可被迟到回执降级为非终态；CANCEL_PENDING 不可被未确认的 Accepted/Unknown 覆盖；无法判定的晚到回执必须保留为可核对异常并触发查单，不得重发。必须有真实数据库并发测试或等价的确定性交错：Java 停用与 Python CAS/发单同时发生、迟到 Accepted/Rejected/Unknown 在 CANCEL_PENDING 与 FILLED 后到达、部分成交后停用/撤单、重启恢复与人工撤单并行。验证每个交错中交易所实际新单数、intent 最终状态、ordId 绑定和账务一致。

#### F-24（P1，阻断 AC-6）：真实资金桶归因按计划订单数量/价格和费率估算，未以实际成交为准

- `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/StrategyAllocationService.java:222-281` 的 `realizedFor` 只遍历 `findByAllocationIdOrderByCreatedAtAsc` 中 `FILLED` 的订单，用订单 `qty/price` 与 `feeRate` 计算已实现盈亏和手续费；不读取 `fills` 的实际成交量/成交均价 `avg_fill_px`/实际 `fee_total`，也忽略部分成交后撤单的订单。
- 结果：部分成交/多笔成交/实际费率与计划不同/迟到成交时，真实资金桶的 P&L、费用和可用额度会偏高或偏低；`AC-6` 的验收要求是核对交易所侧成交、手续费、现金、持仓、资金桶一致，而非按策略计划估算。B 的“资金桶归因”测试若只用全部成交订单的简单数据不能发现该问题。
- **关闭条件：** REAL 归因以经过核对的实际 fill/账务记录（成交量、成交均价、实际手续费/已实现盈亏，经统一账本/对账）为准，并幂等去重；不得按订单计划数量或费率估算；部分成交后撤单、多笔成交、补推回执、重启重放都要得出与成交账本一致的桶 P&L、费用、占用。必须与交易所只读成交/余额/持仓核对或测试替身中的实际回执一致。

#### F-25（P1，阻断 AC-6）：固定单页查询、以不完整页面推断终态、恢复只查一次，导致漏成交和永久待核对

- `runtime/python/tradepulse_runtime/deepcoin.py:657-699` 的 `list_pending/list_fills/list_history` 固定 `limit=100` 且没有分页参数/游标；`fulfillment`/`reconcile` 也沿用单页。
- `real_execution.py:938-1030` 的 `_sync_bound_intent` 只读一页 fills；一旦订单原始状态为 FILLED 或本地累计成交量已达 `total`，就调用 `_set_terminal_state` 置终态并停止再同步。缺少第 101 笔以后的成交时，订单被过早终结，剩余成交永远不会进入账本/资金桶/持仓核对。
- `real_execution.py:868-921` 的 `_recover_unknown` 对 pending/fills/history 三个阶段各只查询一次；空结果被记为 attempted，后续恢复路径不再查询。交易所真实成交稍晚可见、或记录不在第一页时，真实存在的订单可永久停留在 UNKNOWN/未核对状态；这不是“保持未知、等核对”，因为没有任何后续自动恢复路径。
- **关闭条件：** 所有会影响完整性的 list 接口都必须按交易所官方分页契约翻完或明确判定穷尽（不得凭一页空/一页 FILLED 推断全局）。终态仅在全部相关成交已完成且已账务核对后设置；有后续迟到成交/补推时，终态订单仍可吸收增量成交并幂等入账，不能因“已终态”停止。UNKNOWN 恢复需有可重试/退避的查单路径，直到确认无单、确认终态或明确人工待核对；不能一次空结果永久停止。必须覆盖：成交/挂单总数 >100 且目标在第二页、首页为空后下一轮出现、FILLED 后迟到补推、部分成交后撤单、重启重复查询不重复入账/不重发。

#### F-27（P2，非阻断但建议与 R21-2 同修）：回执恢复首行未做本地身份核验

- `real_execution.py:705-725` 的 `_recover_from_fills` 取 `list_fills` 返回第一行 `ordId` 就绑定到当前 intent，未再次核对返回的 `instId`、`side`、`posSide`、订单类型等是否与请求/本地 intent 一致。官方 API 按 `instId` 和客户单号查询的正常语义下不当然构成错误归属，但协议层应为防串单/异常响应做 fail-closed 核验。
- **关闭条件：** 绑定前核对本次账户/场所/产品/合约/方向/开平/类型与 intent，任一不一致不得绑定或转终态；异常响应保持可核对并告警，补异常响应测试。

## 五、非阻断观察与验证边界

- **O-1（报告准确性）**：`iterations/020/implementation-report.md` 关于旧设计文档修改行数的自述与实际 diff 不一致（两处各 1 行 vs 实际 2 行）；不影响代码结果，但下一轮报告应如实列实际文件/行数。
- **O-2（工作区卫生）**：评审期间工作区有未跟踪 `tradepulse-bootstrap/%SystemDrive%/`（以及 A 的 PIR 评审状态/报告），不应进入 B 的修复提交；B 下一轮提交前请清理本轮生成的未跟踪临时产物，或说明来源。
- **A 独立实跑边界**：本机 700 个 Testcontainers errors、8 个既有 Java worker failures，不能作为“全量通过”的证据；B 自述 1403/0/0/0 以及 Python/Web 通过结果未被 A 冒充为独立通过。真正 PostgreSQL 并发（F-22/F-25）和真实交易环路没有在 A 侧执行。
- **AC-7 边界**：用户当前选择“暂不做真实下单”，A 未用真实凭据/真实资金发送任何委托；本报告不要求为了 AC-5/AC-6 使用真实账户或测试网下单。AC-7 保持 UNVERIFIED，待用户另行授权。

## 六、证据索引

- 本轮实施：[implementation-report.md](implementation-report.md)
- 本轮实施方提示词：[repair-prompt.md](repair-prompt.md)
- A 独立验证摘要：[evidence/review-r20-java-focused.txt](evidence/review-r20-java-focused.txt)
- 下一轮修复提示词：[../021/repair-prompt.md](../021/repair-prompt.md)
- 关键源码：`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RealExecutionAdmissionService.java:330-342`；`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/OrderRiskEvaluator.java:139-146`；`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java:670-805`；`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/StrategyAllocationService.java:222-281`；`runtime/python/tradepulse_runtime/real_execution.py:374-441,551-560,705-725,868-921,938-1030`；`runtime/python/tradepulse_runtime/deepcoin.py:657-699`；`runtime/python/tradepulse_runtime/db.py:1648-1708`。

## 七、下一步

1. **B（修复执行者）** 读取 `iterations/021/repair-prompt.md`，只修 F-22 至 F-28 及必要的回归，不改 AC-7 范围，不使用真实凭据或真实下单。
2. **A（下一轮独立评审）** 验证 R21-1（AC-5）与 R21-2（AC-6）的关闭条件；特别要求 B 提供并发交错、多页、部分成交归因、真实风险口径的独立可执行证据。若仍存在任一 P1 失败，继续 CHANGES_REQUESTED，不写成整体通过。
3. **用户** 无需为常规修复做决定；AC-7 的真实测试环境/真实下单授权仍保持暂停，待 AC-5/AC-6 稳定后再决定是否恢复。
