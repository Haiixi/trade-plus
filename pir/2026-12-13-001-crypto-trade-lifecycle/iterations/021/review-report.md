# 第 21 轮独立评审报告：深币永续真实准入短许可、成交级账务与恢复

- 任务：`2026-12-13-001-crypto-trade-lifecycle`
- 分支：`features/261213-trend-smc-full-chain`
- 送审源码：`318c2abc8d92c2ea95e438e1770018e7c8aecc1e`（父提交 `9a5cd55538ea7e65acbc7a21594ba06730756185`）
- 送审文档/评审起点远端 HEAD：`8ea987020633b2441a2096600f2a31997efd9e21`
- 评审时间：2026-12-21 08:31–09:10 CST
- **结论：CHANGES_REQUESTED。R21-1（AC-5）与 R21-2（AC-6）均未通过。F-22、F-23、F-24、F-25、F-27、F-28 的核心已达到原关闭条件；新增短期授权仍有三条可行使过期/缺失门禁通过的路径，consume 超时还存在订单与意图永久分叉。**
- PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"PASS","AC-5":"FAIL","AC-6":"FAIL","AC-7":"UNVERIFIED"}
- 本轮执行者评分：**76/100**（从 100 逐笔扣分：evaluate 与 issue 不是同一原子决策且不重新校验 −8；分仓配置变化不进入许可 −6；30 秒许可可跨过价格新鲜截止 −4；consume 响应超时与 Java 迟提交使订单/意图永久不一致 −5；报告/界面/测试证据的精度与非阻断恢复效率 −1）。

## 一、结论与进度

| 项 | 结果 | 依据 |
|---|---|---|
| R21-1 / AC-5 | **FAIL** | 真实权益口径 F-23 已修；短期授权、停用与回执行锁、verified 读回等已交付。但 Java evaluate 与 issue 之间不原子（F-29）、分仓配置不进入许可（F-30）、许可有效期可越过行情新鲜期（F-31），准入与实际发送仍可不一致 |
| R21-2 / AC-6 | **FAIL** | F-22、F-24、F-25 的核心、F-27 已交付；但 consume 超时/丢响应后，Java 可稍晚提交 SENDING 而 Python 已把 order 写为 REJECTED，意图和订单永不再一致（F-32）。恢复路径另有效率问题（F-33，P2） |
| AC-1 至 AC-4 | PASS（保持） | 本轮不改写 P0 闭环；B 的 Java 全量与离线链证据未显示 P0 回归。A 无 Docker，未独立重跑 P0 集成子集 |
| AC-7 | UNVERIFIED | 按用户 2026-12-20 决定暂不做真实下单；本轮未使用真实凭据/真实资金，也不声称真实成交 |
| 本轮目标 | **0/2** | R21-1、R21-2 均交 CHANGES_REQUESTED，进入第 22 轮修复 |
| 本轮执行者评分 | **76/100** | 见逐笔扣分 |

- 整体验收进度：**4/7 = 57.1%**；P0 **4/4 = 100%**；P1 仍 **0/3** 通过（AC-7 按用户决定暂不验证）。
- 本轮达到关闭条件：**F-22、F-23、F-24、F-25、F-27、F-28**。仍开放：**F-26**（原阻断项的残余路径，拆成 F-29/F-30/F-31）及新 **F-29、F-30、F-31、F-32**（P1）、**F-33**（P2）。非阻断观察见 O-3 至 O-6。
- 这不是 P0 回归或范围扩张：F-29 至 F-31 直接违反第 21 轮提示词的“所有可能改变门禁的写入点都要使旧授权失效”，F-32 直接违反 AC-6 的“一致的订单及账务状态”。保留 AC-7 暂停、真实开关默认关闭，不要求也不授权真实下单。

## 二、送审核验与评审方法

1. **基线与范围。** A 评审起点本地与远端均为 `8ea9870`；`9a5cd55..318c2ab` 共 **53 个文件、+7687/−479**，源码提交先于实施文档提交。改动均在状态文件允许路径内，未把 `pir/` 或环境缓存混入源码提交。
2. **材料齐全。** 已核对 [state.yaml](../../state.yaml)、[第 21 轮修复提示词](../021/repair-prompt.md)、[实施报告](../021/implementation-report.md)、证据目录与 Git 记录。B 自报 R21-1/R21-2 均 PASS，披露未使用真实凭据/未真实成交，AC-7 未验证。
3. **只读独立复核。** A 主审逐条核对 Java 准入/许可/风控、Python 消费与恢复、账务、Web 枚举与测试；三路只读子审分别覆盖 Java 并发与风控、Python 协议/账务/恢复、账务和 Web 合同。子审均未改业务源码、未访问真实交易所；A 对关键发现重新沿调用链核对后才写入本报告。
4. **A 独立实跑。** A 在隔离 uv 环境运行 Python focused 测试集：**184 passed in 387.56s**，exit 0。A 在本机 JDK 25 运行 Java 全量：**1397 run / 8 failures / 737 errors**，BUILD FAILURE；errors 主要为本机无 Docker、Testcontainers 无法启动，failures 为未修改的 Chart worker 环境问题。该失败不能证明全绿，也不是本轮 diff 的回归证据，见 [A 验证摘要](evidence/review-r21-verification.txt)。
5. **未独立执行。** A 本机无 Docker/PostgreSQL，未独立重跑 B 的 Java 全量/带库 Python 集成/全链/Web e2e/真实 Spring，不把 B 的 1443/0/0/0、24 passed、1127 passed、215/215、463 pass 冒充 A 实跑。A 已读源码/日志并据此判定下列问题。
6. **评审深度。** 新阻断项由确定的事务边界、写入顺序和参数可比对性直接证明；A 不声称已经用真实数据库复现这些交错。B 在下一轮须用确定性交错或真实隔离 PostgreSQL 测试证明修复，不能只增加正常路径单测。

## 三、已确认通过与本轮已关闭部分

- **F-23 关闭（P1，AC-5）。** [RealExecutionAdmissionService.java](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RealExecutionAdmissionService.java) 的 REAL 准入改为读取交易所永续余额/持仓/挂单，以交易所权益作为风险基础；[OrderRiskEvaluator.java](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/OrderRiskEvaluator.java) 的 `evaluateCoreWithBasis` 使用传入的交易所 basis，不再把手工 cash 或静态 allocation 金额当权益。B 证据含 `riskBasis_*` 和离线场景 8（权益下降触发 `RISK_LIMIT_BREACH`，余额读取失败拒绝）。
- **F-24 关闭（P1，AC-6）。** 真实资金桶归因改按实际 `fills.fee`、`fills.realized_pnl` 和**真实成交**汇总；CLOSE 订单按订单去重，部分成交后撤单、重复成交、迟到成交、非 USDT 费用挂起均有对应测试与日志。未发现按计划 qty/price/feeRate 估算的旧口径继续决定桶 P&L。
- **F-25 核心关闭（P1，AC-6）。** Deepcoin pending/fills/history 与 Java client 已实现分页/游标；成交完整后才置终态，UNKNOWN 支持多轮恢复与退避，超页 fail-closed；交易身份已核对。B 的 >100 条、首页空、三阶段无结果等用例和离线全链支持关闭条件。剩余扫描成本/read-failure 退避问题单列 F-33（P2），不再把 F-25 作为阻断。
- **F-22 关闭（P1，AC-6）。** Java `TradeTaskService.disable` 与 `RealExecutionPermitService.consume` 共用 trading task/意图行锁序列；Python 回执带 expected_state；终态不被迟到回执降级，CANCEL_PENDING 不被未确认受理覆盖；撤单 CAS 不重发。A 读取的源码与 B 的单测/隔离库并发日志支持关闭条件。剩余跨超时的状态分叉是新的 F-32，不再重复计为 F-22。
- **F-27 关闭（P2）。** 绑定/恢复时对 ordId/clOrdId、合约、方向、开平、类型和成交量身份校验；身份不一致不绑定、不记账、不转终态。
- **F-28 关闭（P2）。** `ExchangeConnectionService` 的读回已统一为 `ACTIVE && statusReason == null && lastVerifiedAt != null`；网络失败后 GET 为 false、成功重试后为 true；内部文档成功码已修正，Web 61 个资格码有中文映射，确认按钮在 loading/error/disallowed 时禁用。新增许可失败码未映射属新的非阻断 O-4。
- **测试投入与基础仍成立。** B 日志可核对：Java focused 146/0/0/0、Java full 1443/0/0/0；Python focused 184 pass、integration 24 pass、full 1127 pass/3 skip；离线全链 13 场景 215/215；Web 464 tests/463 pass/1 skip。它们支持基础能力，但不能抵消下面由源码顺序直接证明的阻断缺口。

## 四、必达项逐项复核

### R21-1（AC-5）— FAIL

**已通过的部分：** F-23 的真实风控口径、F-28 的 verified 读回与主要 UI 合同已交付；短期许可的 token 签发/过期/撤销/消费状态、锁定意图和逐段比较门禁已实现；冻结、连接失效、限额、风控 kill/cooldown、D3 占用、桶预算等多数单独变化能在 consume 被拒绝，平仓的合法减仓路径也保留了。问题在于许可并非从“评估”到“签发”的同一事实快照，且没有覆盖所有会改变风险/行情有效性的写入。

#### F-29（P1，阻断 AC-5）：准入 evaluate 与许可 issue 是两次独立决策，签发会把未评估的新门禁写进快照并放行

- `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/api/InternalExecutionAdmissionController.java:85-91` 先在无外层事务的控制器中调用 `admissionService.evaluate(...)`，再单独调用 `permitService.issue(order, task, result)`。`RealExecutionAdmissionService` 没有 `@Transactional`；`RealExecutionPermitService` 类上有 `@Transactional`（`:68-69`），所以 `issue` 在另一个事务里运行。
- `RealExecutionPermitService.java:141-219` 的 `issue` 在锁住 intent 后，**重新从各仓储读取**账户（`:160-162`）、连接、订阅、策略、风险状态（`:184`）、风险限额、资金桶（`:188-194`）、执行模式、本地持仓、占用集合和最新 candle（`:172-177`），并直接用这些新值构造 `gate` 保存（`:215-219`）；它没有把新值与 `result` 比较，也没有重新执行 `result.allowed()` 对应的门禁判断。`consume` 只把实时表与**这份新快照**比较（`:396-410`），因此只要签发后不再变化就通过。
- 具体交错：T0 `evaluate` 读取时账户 ACTIVE、无 kill、限额通过；T1 账户被冻结/熔断/风控限额或连接状态被修改并提交；T2 `issue` 重新读取到的是新值，仍签发 token/保存新快照；T3 `consume` 重算得到同一新值，比较成功并置 SENDING。T0 得到的“允许”从未对这个新状态成立，但许可却被发出。新 K 线/新价格或新占用若在 T1 进入并被 issue 读入，也同理绕开 `evaluate` 对该事实的校验。
- 原 F-26 要求“准入要有可撤销/带版本的短期授权，所有可能改变门禁的写入点都要使旧授权失效”。本实现把失效依赖于“签发后改变”，遗漏了“评估后、签发前改变”。结果违反 AC-5：停用/冻结/限额等不允许状态下仍可能发出新开仓请求。
- **关闭条件：** 准入评估与许可签发必须基于同一受保护的快照或同一事务：在同一锁序下读取/校验所有门禁并签发，或 `issue` 重新执行完整校验并拒绝任一已不允许的状态；不得把“新读到的未校验状态”直接当已允许快照。用确定性交错覆盖 evaluate 后 issue 前账户冻结、kill/cooldown、限额收紧、连接失效、价格/K 线变化、占用变化；均应签发失败、零外部写。保留合法的 CLOSE 减仓语义。

#### F-30（P1，阻断 AC-5）：分仓配置变化既不进入许可快照，也不使旧许可失效

- `OrderRiskEvaluator.java:186-195,225-229` 的真实风险评估仍然使用 `allocationService.configFor(account)` 的 `corePct/satellitePct/reservePct/leverage/riskTier` 决定层上限、杠杆和有效风险等级。配置来自独立的 `position_allocations` 表（`PositionAllocationService.java:57-78,127-135`），不是 `strategy_allocations`。
- `PositionAllocationService.update` 可在已签发短期许可后由认证用户通过 `PositionAllocationController.java:65-71` 的 `PUT /api/v1/positions/allocation` 更新；`RealExecutionPermitService` 的 gate 构建只含 `strategy_allocations` 的 `allocation`/`bucket`（`:756-782`）和风控限额，没有分仓配置字段，`compareGate` 也不比较该表。全仓搜索未发现签发/消费/更新路径读取 `positionAllocations` 或在配置 update 时撤销许可。
- 结果：T0 按宽松分仓配置评估通过并签发；T1 用户收紧层比例、降低允许杠杆或收紧风险等级（或反之放宽）并提交；T2 consume 仍只比较旧字段，许可继续发送。后续 `OrderRiskEvaluator` 本应使用的新分仓约束从未参与本次允许结论。
- **关闭条件：** 将影响真实风险的分仓配置（至少 core/satellite/reserve 比例、杠杆、riskTier、相应默认值/更新时间）纳入 gate 快照并逐项比较，或在同一事务中更新分仓配置并撤销/失效该账户全部待消费许可；分仓控制器的写入点必须使用相同锁/版本协议。新增测试：签发后分别修改上述字段，consume 拒绝且零外部写；CLOSE 合法减仓不被错误阻断。更新设计/API 文档说明该行为。

#### F-31（P1，阻断 AC-5）：30 秒许可可以跨越价格新鲜期，consume 只比较价格相等

- `RealExecutionAdmissionService.java:971-994` 以最新 candle 的 `openTime` 计算 `allowedAge = max(3×barInterval, 5 分钟)`，`:499-512` 仅在 evaluate 当下执行 `priceInfo.stale(Instant.now())`，过期即 `PRICE_STALE`。
- `RealExecutionPermitService.issue` 将 candle 的 openTime/close 写入 gate（`:803-810`），TTL 固定 30 秒（`:211-212`），没有把 admission 允许的截止时刻作为独立硬约束。`consume` 只在 `:455-459` 判断 30 秒 token 是否到期，在 `:365-370` 重新读取同一条 candle，`:408-410` 只逐字段比较相等，不重新检查 `openTime + allowedAge` 是否已过。Python 的本地 guard 和 `_verify_exchange_snapshot` 也不读取行情新鲜度，只读取交易所余额/持仓/挂单并比快照。
- 具体交错：T0 在一根已存在接近 5 分钟（或 3×周期、取大者）的 K 线仍新鲜时准入，签发 30 秒许可；T1 尚无新 K 线且已超过该 K 线允许年龄；T2 consume 时 token 未过期、价格/开平字段与快照相同，于是通过，Python 不重验行情便发送。合法新鲜期比 token 期限更短，当前实现把“签发时新鲜”错误地延长到 TTL 末尾。
- **关闭条件：** 在 gate 中保存该价格的明确过期时刻（`openTime + allowedAge`）或原始允许年龄并在 consume 重新检查；审批/签发/消费的 TTL 不得超过剩余新鲜时间；如已过期则返回稳定错误码并零外部写。补测：准入通过后不产生新 K 线而跨越新鲜截止、边界前后数毫秒、TTL 剩余时间小于新鲜期等；同时确认 CLOSE 路径是否需要价格新鲜度要明确写入合同，不能偶然漏检。

### R21-2（AC-6）— FAIL

**已通过的部分：** 停用/回执的行锁与状态保护、实际成交级归因、分页与迟到成交、身份校验、verified 读回均达到原关闭条件。剩余阻断是客户端调用 Java 的结果不确定时，Python 将本地订单提前判死，而 Java 稍后仍提交许可，产生无法自动收敛的订单/意图分叉。

#### F-32（P1，阻断 AC-6）：consume 的 HTTP 超时/丢响应与 Java 迟提交竞争，orders 被提前置 REJECTED 而 intent 永久保持 SENDING/UNKNOWN

- `runtime/python/tradepulse_runtime/execution_engine/admission_api.py:35,207-234` 的 consume 超时下限为 5 秒；任何 `httpx.HTTPError`（含读超时/断连）都返回 `CONSUME_UNAVAILABLE`，没有区分“请求未到 Java”“Java 已提交但响应丢失”“Java 尚未提交”。
- `real_execution.py:967-987` 收到 UNAVAILABLE 时读一次 intent；若当时不是已消费的 SENDING，就直接调用 `_reject_real_intent(...)` 并返回。`_reject_real_intent`（`:176-195`）先 `db.reject_order(conn, order_id, ...)` 把订单写 REJECTED，再用 `expected_state="PENDING"` 条件更新 intent 为 REJECTED，最后 `conn.commit()`。订单更新没有和 intent 的条件更新共享同一个可失败回滚的原子结果；`reject_order` 成功、intent CAS 影响 0 行时也不抛错回滚。
- 具体交错：T0 Python claim 后 HTTP 调 consume；T1 Java 客户端/网络或调度延迟，Python 5 秒超时；T2 Python 读 intent 仍 PENDING，调用 `_reject_real_intent`；T3 Java consume 稍晚执行（或已开始但在 5 秒后才提交），按已落库的门禁/许可把同一条 PENDING intent CAS 为 SENDING 并消费 token；T4 Python 的订单已 REJECTED，而 intent 的条件更新因已是 SENDING 影响 0 行；最终 intent 留在 SENDING，随后按恢复路径可能转 UNKNOWN，但订单仍是 REJECTED，且不会有任何发往交易所的请求与该订单对应。反之 Java 若先提交、Python 后读到已消费 SENDING 则继续发单，这条竞态只是在“读时尚未提交”发生。
- 这违反 AC-6“正常受理、部分成交、超时、重复回报、撤单和恢复得到一致的订单及账务状态”。虽未证明资金损失或重复下单，但会产生永久不一致、需要人工修复的本地状态，且恢复无法将其收敛；按阻断 AC-6 的缺陷记 P1。B 的测试只覆盖“读时已见 SENDING”或“consume 先返回 BUY”，没有覆盖“客户端先超时、Java 随后提交”的窗口。
- **关闭条件：** 让订单与意图在失败/拒绝时只通过一个原子数据库结果改变，并把不确定结果与确定拒绝分开。超时/断连后不得先写 orders=REJECTED：至少回滚认领、保留可重试的 PENDING（或引入可重试的取消/拒绝意图），在确认 token 未被消费且 intent 仍 PENDING 后，以同一事务/行锁把 intent 和 order 一起置 REJECTED；若发现 Java 已消费为 SENDING，只能按既存 permit 走“继续发送或安全撤销”的单一路径，不得发送两次。提交顺序须消除“order 已拒绝而 intent 仍可被 Java 消费”。新增故障注入/隔离库测试：Java 延迟提交超过 HTTP 超时、响应丢失但已提交、超时后未提交、重试同一 token、迟到请求；断言最终只存在一致状态组合且无重复外部下单。

#### F-33（P2，非阻断，但应在本轮修复恢复效率与退避边界）

- `runtime/python/tradepulse_runtime/execution_engine/real_execution.py:1532-1548` 的 `_recover_unknown` 每轮从 `created_at` 起按 `begin_ms` 拉目标合约全部 fills，不按本订单 ordId/clOrdId 精确过滤；适配器每页 100 条/约 1.1s，遇到 100k 以上或同毫秒满页会 `PAGINATION_INCOMPLETE`。`ReadFailed` 分支也不设置退避。`runtime/python/tradepulse_runtime/main.py:169-179` 的 reconcile 与领单/强平在同一个 worker 循环中串行执行。
- 影响：历史成交很多或交易所读失败时，恢复可能长期占用 worker、延迟其他阶段；现有 184 focused 与 24 integration 用例覆盖功能正确性，但没有量化大历史/持续 ReadFailed 下的可用性。它不否定 F-25 的分页功能关闭，但列为 P2，建议精准查询 ordId/clOrdId、持久游标、对所有可重试读取失败加退避并限制单轮成本。

## 五、非阻断观察与验证边界

- **O-3（报告与实际工作区不符，需更正）：** 实施报告 `iterations/021/implementation-report.md:152` 写 `tradepulse-bootstrap/%SystemDrive%/` “磁盘上不存在”，但评审时 `git status --short --untracked-files=all` 显示其下仍有 4 个未跟踪的 `.db` 缓存文件；它们不在 `8ea9870` 提交中。不得提交这些文件，应清理/忽略并更正报告；不影响交易代码。
- **O-4（界面映射缺新许可失败码）：** `apps/web/src/shared/enumLabels.ts:164-228` 的 61 项与资格枚举一致，但 `RealExecutionPermitService.java:72-79` 还定义 `INTENT_MISSING`、`INTENT_NOT_PENDING`、`ADMISSION_CONTEXT_MISSING`、`ADMISSION_PERMIT_INVALID/REVOKED/CONSUMED/EXPIRED`，`InternalExecutionAdmissionController.java:92-97` 会把这些签发失败码作为 `passed=false` 的检查项返回；`PermitConsumeResult.java:6` 另有 `ADMISSION_CONSUME_BUSY`。这 8 个码在 Web 无中文映射，若进入用户可见错误会显示英文原始码。补齐映射或明确仅内部消费并调整界面。当前 61 个资格码本身无缺项。
- **O-5（状态摘要计数精度）：** `state.yaml:298` 写 Web “463 通过”，实际日志 `r21-web-node-test.txt:2791-2796` 是 464 tests / 463 pass / 0 fail / **1 skipped**；实施报告正文已正确写出 1 skip。仅交接摘要精度，不是测试失败。
- **O-6（回归测试可信度）：** Web 三条 Playwright 规格在首次调用 setup 前未等待 `assertPageLoaded`，浏览器若仍服务上一页缓存，first-call setup 可能未真正执行而仍判通过；B 本轮报告/证据未将这 3 个 Playwright 结果作为 R21-1.3 主证，故列非阻断。若后续改用它作为门禁，应先补加载断言并重跑；不要将 node 测试/构建通过扩大解释为浏览器真实交互已验证。
- **测试覆盖缺口（关联 F-29 至 F-32）：** 未见 evaluate→issue 在门禁变更后的确定性交错、分仓配置 update 后的 consume 用例、价格跨新鲜期的 TTL 用例、consume HTTP 超时后 Java 迟提交的故障注入。此前声称的全量通过是在这些路径未被覆盖的前提下，不构成反证。
- **A 验证边界：** A 只独立跑了 Python focused 184 项；Java 全量在本机因 Docker/Testcontainers 环境阻塞，未形成有效通过；未运行真实 PostgreSQL/Spring/Web e2e，未使用真实交易所。B 的相应自验证据已读但未冒充 A 实跑。F-29 至 F-32 的判定来自确定的源码调用顺序，不依赖对真实交易所行为的假设；B 修复后须以可复跑交错/隔离库测试补齐动态证据。

## 六、证据索引

- 源码与提交：`318c2abc8d92c2ea95e438e1770018e7c8aecc1e`（父 `9a5cd55`）；送审文档起点/远端 HEAD `8ea9870`；`git diff --shortstat 9a5cd55..318c2ab` = 53 files, +7687/−479。
- A 本轮可执行核验摘要：[review-r21-verification.txt](evidence/review-r21-verification.txt)（Python focused 184 passed；Java 本机 1397 run/8 failures/737 errors 的环境边界；源码判定索引）。
- B 自验日志：`evidence/r21-main-java-focused.txt`、`r21-main-java-full.txt`、`r21-main-python-focused.txt`、`r21-main-python-integration.txt`、`r21-main-python-full-pg.txt`、`r21-main-chain-console.txt`、`r21-web-node-test.txt`、`r21-web-tsc.txt`、`r21-main-web-eslint.txt`、`r21-main-web-build.txt`（均为 B 报告所列；A 已核对末尾/关键计数，未在本机重跑）。
- 关键实现文件：`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/api/InternalExecutionAdmissionController.java`、`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RealExecutionAdmissionService.java`、`tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RealExecutionPermitService.java`、`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/OrderRiskEvaluator.java`、`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionAllocationService.java`、`runtime/python/tradepulse_runtime/execution_engine/admission_api.py`、`runtime/python/tradepulse_runtime/execution_engine/real_execution.py`、`runtime/python/tradepulse_runtime/main.py`。
- 历史依据：[第 21 轮修复提示词](../021/repair-prompt.md)、[第 21 轮实施报告](../021/implementation-report.md)、[第 20 轮评审](../020/review-report.md)、[state.yaml](../../state.yaml)。

## 七、下一步

1. **B（第 22 轮修复实施者）：** 按 [第 22 轮修复提示词](../022/repair-prompt.md) 修复 F-29、F-30、F-31、F-32，并处理 F-33/O-3 至 O-6。重点是让评估/签发成为同一受保护的准入决定、承诺所有真实风险变化都会失效旧许可、限制许可不超过价格新鲜期，以及消除超时后订单与意图分叉。
2. **B 交付：** 先提交源码与测试，再写 `iterations/022/implementation-report.md` 和证据，更新 state 的 B 字段，推送后交独立 A 复评；不得改旧报告/提示词，不把自验写成真实成交，不开启真实开关，不使用或写入真实凭据。
3. **A（下一轮独立评审）：** 只接受确定性交错/隔离库并发证据、独立性复跑以及实际源码调用链均符合；若仍有任一 P1 则继续 CHANGES_REQUESTED。AC-7 保持 UNVERIFIED，直至用户另行授权真实测试环境/资金。
