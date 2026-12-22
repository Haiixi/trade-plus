# PIR 2026-12-13-001 第 27 轮独立评审报告

- 结论：**ROUND_ACCEPTED**
- 评审：A（独立评审）
- 日期：2026-12-22
- PIR 版本：2.3.0
- 送审实施报告：`iterations/027/implementation-report.md`，报告提交 `ea9017569763ab5ce92ca22caf5e659c6ccf5f2e`
- 送审源码：`b71a9906adb88d329df28540afafb7d04192db7c`（父提交 `f3486665b4bfd98f40682f0cdac250cdabaa541c`）
- 送审源码范围：`git diff f3486665b4bfd98f40682f0cdac250cdabaa541c..b71a9906adb88d329df28540afafb7d04192db7c` 共 2 个测试文件、+726 / −2；无生产代码、无迁移、无 `apps/web/` 与 `runtime/python/` 改动
- 当前状态：**REVIEWING / BLOCKED**，AC-1 至 AC-6 已通过；仅 AC-7 按用户 2026-12-20 决定暂停，等待用户决定是否恢复

## 结论

ROUND_ACCEPTED

PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"PASS","AC-5":"PASS","AC-6":"PASS","AC-7":"UNVERIFIED"}
PIR-Inflight: []

- **整体批次进度**：**6 / 7 = 85.7%**；P0 **4 / 4**；P1 **2 / 3**（AC-5、AC-6 本轮转 PASS；AC-7 UNVERIFIED，按用户 2026-12-20「暂不做真实下单」决定保持暂停）。剩余交付：仅 AC-7「外部测试环境成交可核对」，需用户另行授权并恢复。
- **第 27 轮进度**：**2 / 2 = 100%**；R27-1 PASS（F-41 关闭）、R27-2 PASS（F-42 关闭）。
- **本轮执行者评分**：**98 / 100**。全部必达测试、旧实现反例、日志与时间记录均已交付并与报告一致；扣 2 分：提示词 §五要求单列「报告提交 SHA」，实施报告 §七 只写「见 `git log`」，未在报告或证据中单独记录该字段（形式性），其余不扣分。
- **总体判断**：本轮只新增测试与证据、未改生产代码，两条第 26 轮遗留的强制验收证据缺口已闭合。真实 PostgreSQL 下，`enable` 与计划执行的双向确定性并发（含门前禁用→门后重读）和分配 `close`/`delete` 对 `create`/`update` 的并发矩阵均有「旧 `5807a3e` 失败、新实现线性化」的原始日志佐证；既有 F41/F42 用例全部保留通过，focused 393 / full 1551 全绿。R27-1、R27-2 判 PASS，F-41、F-42 关闭，AC-5、AC-6 判 PASS，结论 `ROUND_ACCEPTED`。AC-7 保持 UNVERIFIED；AC-5/AC-6 通过不等于可上线，也不授权真实使用。

## 一、已检查的任务包与证据

- 任务与范围：`pir/2026-12-13-001-crypto-trade-lifecycle/iterations/027/`；派工 `repair-prompt.md`（PIR-Iteration 27，PIR-Required R27-1/R27-2），实施报告 `implementation-report.md`，证据目录 `evidence/`（5 个文件）。
- 方案与本轮目标：仅补齐第 26 轮指出的两个**强制验收证据缺口**——R27-1 用真实 `TradeTaskService.enable` 与真实 `PositionPlanService.doExecute` 补 F-41 的 `enable` 并发验收；R27-2 补 F-42 的 ACTIVE→CLOSED close 对 create/update、delete 对 update 并发矩阵。R26-3/F-43 已关闭，不重开。
- A 评审前状态：先把工作区 `state.yaml` 置为 `REVIEWING / REVIEWING`（相对 `ea90175` 的唯一未提交改动）；核对仓库分支 `features/261213-trend-smc-full-chain`，本地 `HEAD=ea9017569763ab5ce92ca22caf5e659c6ccf5f2e`，`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 返回同值；送审后无额外提交。
- B 的提交与推送：源码 `b71a990`（2026-12-22 17:42:03 +0800）、实施报告 `ea90175`（2026-12-22 17:47:56 +0800）；`git merge-base --is-ancestor b71a990 HEAD` 成功；两者均已包含在远端分支历史中，与实施报告 §一/§七一致；`git status --short --untracked-files=all` 仅显示 A 自己的 `state.yaml`，无未提交源码或未跟踪源码文件。
- 实际差异：`git show --stat b71a990` 为 2 个文件、+726 / −2：`F41PlanGateConcurrencyIntegrationTest.java` +416 / −0（仅新增 imports 与 3 个测试方法，既有 4 项未改）；`F42AccountAllocationConcurrencyIntegrationTest.java` +312 / −2（`bucketGate` 由 `@Autowired` 改 `@MockitoSpyBean`、`resetSpy` 同步 reset gate、新增 `pauseGateAfterAcquire` helper 与 3 个测试方法，既有 7 项未改）。无生产代码、无迁移、无 Web/Python 改动，未混入真实凭据或真实订单。`ea90175` 仅含实施报告、5 个证据文件与 `state.yaml`（B 负责字段）。
- 验证输出（已对照原始日志核实计数与关键实际值，与报告一致）：
  - 新实现定向（`r27-main-java-new-targeted.txt`）：F41 `Tests run: 7, Failures: 0`（L277）、F42 `Tests run: 10, Failures: 0`；合计 `Tests run: 17, Failures: 0, Errors: 0, Skipped: 0`（L281），BUILD SUCCESS，Total time 47.985 s（L286），Finished at 2026-12-22T17:00:39+08:00（L287）；日志含 `R27 F41 T1/T2/T3`（L268–274）与 `R27 F42 T1/T2/T3`（L201–216）实际值。
  - 旧实现 `5807a3e`（`r27-main-java-old-5807a3e.txt`）：F42 `Tests run: 10, Failures: 9`（21.53 s，L218）、F41 `Tests run: 7, Failures: 6`（43.72 s，L364），合计 `Tests run: 17, Failures: 15, Errors: 0, Skipped: 0`（L510）；本轮 6 个新增场景 6/6 失败，既有 11 项中 9 失败、2 通过（F41 T4 只平仓、F42 80+20）。元数据 `r27-old-baseline-meta.txt`：旧树 `/tmp/r27-oldjava`、旧 HEAD `5807a3e183e9ab613f560db3c560a359572d1cd0`、同一 Maven 命令、仅复制最终测试文件且旧生产代码未改。
  - focused（`r27-main-java-focused.txt`，24 类）：F42 10/0（L946）、F41 7/0（L1005），总计 `Tests run: 393, Failures: 0, Errors: 0, Skipped: 0`（L1317），BUILD SUCCESS，Total time 3:10 min（L1322）。
  - full（`r27-main-java-full.txt`）：`Tests run: 1551, Failures: 0, Errors: 0, Skipped: 0`（L8995）。
  - Python / Web：本轮零改动、未重跑，沿用第 26 轮证据（Python focused 518、integration 85、full 1262 passed / 3 skipped；Web 465 项，464 passed / 1 skipped、tsc 与 build 通过）；实施报告 §4.2 明确写「未重跑」，没有把沿用写成重跑。
- 时间核对：派工要求 B 自定开工预估；实施报告 §1.2 记开工 2026-12-22 16:37 +0800、自估 70–100 分钟、结束 17:45、有效 68 分钟（低于自估下界 2 分钟、未超过上界，不触发超时检查点）；源码提交 17:42:03、文档提交 17:47:56，与报告一致。A 评审约 19:22–19:40（+0800）。
- 评审方式与限制：A 独立阅读当前测试源码、生产锁/门相关代码、派工/实施报告、断言行与原始输出日志；本机环境无可用 Docker（WSL Ubuntu 的 vhdx 缺失），A **未自行重跑** Maven/pytest/Web，也未另建独立 PostgreSQL，结论基于静态复核 + 对 B 归档原始日志的交叉核对；未验证真实交易所/测试网/凭据/资金（AC-7 不授权）。

## 二、本轮必达项与批次进度

| 范围 | 必达项及批次 AC | 结果 | 证据或待验证条件 |
|---|---|---|---|
| 本轮 | R27-1（F-41 → AC-5/AC-6） | **PASS** | 新增 F41 T1/T2/T3 驱动真实 `TradeTaskService.enable` 与真实 `PositionPlanService.execute`，真实 PostgreSQL + latch/spy/`pg_stat_activity` 确定性屏障；新 3/3 通过、旧 `5807a3e` 3/3 失败；既有 4 项回归通过；F-41 关闭 |
| 本轮 | R27-2（F-42 → AC-5/AC-6） | **PASS** | 新增 F42 T1（close vs create）、T2（close vs update 20→21 边界）、T3（delete vs update 20→80），真实 PostgreSQL 账户门 + 最新有效集合断言；新 3/3 通过、旧 `5807a3e` 3/3 失败；既有 7 项回归通过；F-42 关闭 |
| 批次 | AC-1（P0） | PASS | 历史验收保留，本轮仅改测试代码，未影响相关链路 |
| 批次 | AC-2（P0） | PASS | 历史验收保留，未改指标/收盘时点 |
| 批次 | AC-3（P0） | PASS | 历史验收保留，未改模拟成交可追溯性 |
| 批次 | AC-4（P0） | PASS | 历史验收保留，未改门/锁/状态机生产语义 |
| 批次 | AC-5（P1） | **PASS** | R27-1、R27-2 通过并关闭 F-41/F-42；第 26 轮已通过静态复核的两处生产实现本轮零改动，验收证据由本轮补齐 |
| 批次 | AC-6（P1） | **PASS** | 同上；R26-3/F-43 已通过并保持关闭；既有 F41/F42 并发回归全过 |
| 批次 | AC-7（P1） | UNVERIFIED | 用户 2026-12-20 明确暂停真实下单；真实执行开关保持默认关闭，不纳入本轮判断 |

### R27-1：通过并关闭 F-41

已独立确认（`tradepulse-bootstrap/src/test/java/com/tradepulse/execution/F41PlanGateConcurrencyIntegrationTest.java` 与生产 `TradeTaskService.java`、`PositionPlanService.java`、`ExecutionBucketGate.java`）：

- 三个新增用例都调用真实业务入口 `tradeTaskService.enable(principal, taskPublicId, new EnableTradeTaskRequest(true))` 与 `positionPlanService.execute(principal, planPublicId, token)`，数据库为 Testcontainers 真实 PostgreSQL，外部交互仅本地回环 `DeepcoinTestServer`；既有 4 个 F41 用例未改。
- **F41 T1 `enableHoldsGateFirst_planWaitsAtGateThenExecutes`（L502–625）**：spy `bucketGate.lockAll` 在 `r27-enable` 线程真实取门后暂停（事务未提交、持有 account+bucket 咨询锁）；另一位 `r27-plan` 线程提交计划；计划线程的等待以 `pg_stat_activity`（`wait_event_type='Lock'` 且查询含 `pg_advisory_xact_lock`）判定，并统计 `tradeTaskLock.lock` 调用次数。新日志（`r27-main-java-new-targeted.txt:268-269`）：`detection=pg_advisory_lock_wait planTaskLockCallsBeforeRelease=0 ... planStatus=EXECUTED planFailure=none enableOutcome=OK enableOk=true enableEnabled=true taskEnabled=true taskSuspendedReason=null allocationStatus=ACTIVE allocationAmount=60000 orders=[NEW:plan-…] orderCount=1 intents=[PENDING] intentCount=1 tradeWrites=0`。旧日志（`r27-main-java-old-5807a3e.txt:337,343`）：`detection=pg_advisory_lock_wait planTaskLockCallsBeforeRelease=1 ... planStatus=FAIL planFailure=org.springframework.dao.DeadlockLoserDataAccessException: 资金桶串行门获取失败（key=tradepulse:execution-bucket:v1:12:35, sqlState=40P01） <- … deadlock detected … orders=0 intents=0 tradeWrites=0`。证明旧实现先持任务行锁再取门产生死锁，新实现真实等待门、门后重读并完整执行，无部分写。
- **F41 T2 `planHoldsGateFirst_enableWaitsAtGateThenSucceeds`（L631–759）**：spy `tradeTaskLock.lock` 在 `r27-plan` 线程真实加锁后暂停（计划已持门并持任务行锁）；`r27-enable` 线程提交后观察其是否在咨询锁等待、并在进入 `tradeTaskLock.lock` 前计数。新日志（`:270-271`）：`detection=pg_advisory_lock_wait enableEnteredTaskLockCountBeforeRelease=0 enableEnteredTaskLockCountFinal=1 ... planStatus=EXECUTED enableOutcome=OK enableOk=true enableEnabled=true taskEnabled=true allocationStatus=ACTIVE allocationAmount=60000 orders=[NEW:plan-…] orderCount=1 intents=[PENDING] intentCount=1 tradeWrites=0`。旧日志（`:347,354`）：`detection=enable_entered_task_lock enableEnteredTaskLockCountBeforeRelease=1 ... enableOutcome=FAIL enableFailure=jakarta.persistence.PessimisticLockException … deadlock detected …`。证明 enable 先等待同一门、未取反向业务行锁，计划提交后 enable 门后重读并成功。
- **F41 T3 `enableHoldsGateFirst_planWaitsAndObservesFreshEnabledTask`（L765–909）**：先以 `newRealFixture(..., false, true)` 建 REAL 任务并用 JDBC 置 `accounts.mode='PAPER'`、`trade_tasks.execution_channel='SHADOW'`、`execution_connection_id=null`（避免任务禁用状态在 REAL preflight 阶段提前 fail-closed，从而让「门前禁用」状态到达门前）；再由 `r27-enable` 持门启用，计划等待门后重读新启用状态。新日志（`:273-274`）：`detection=pg_advisory_lock_wait planTaskLockCallsBeforeRelease=0 ... planStatus=EXECUTED planFailure=none planOrderPublicId=… enableOutcome=OK enableOk=true enableEnabled=true taskEnabled=true subscriptionStatus=ACTIVE allocationStatus=ACTIVE allocationAmount=60000 orders=[NEW:PAPER:plan-…] orderCount=1 intents=[] tradeWrites=0 nonGetRequests=0`。旧日志（`:360-361`）：`detection=plan_done_early planTaskLockCallsBeforeRelease=1 planDoneWhileEnablePaused=true planStatus=FAIL planFailure=com.tradepulse.web.ApiException: 交易已关闭，未执行计划：关闭前的信号计划不再开仓 orderCount=0`。证明新实现门后重读使启用对等待中的计划生效，旧实现用门前旧状态提前失败。
- 断言覆盖派工 §三第 3 点的全部要求：计划终态与无部分写、任务 `enabled` 与 `suspendedReason`、分配 `ACTIVE`/60000、订单与意图最终状态、外部下单计数 `tradeWrites=0`、`nonGetRequests=0`、无锁超时/未处理异常；断言行与报告 §2.2 一致。既有 F41 4 项回归在定向（`:277` `Tests run: 7, Failures: 0`）、focused 393 与 full 1551 中全部通过。
- 结论：旧证据缺口已闭合，未发现残留生产缺陷；**R27-1 PASS，F-41 关闭**。

### R27-2：通过并关闭 F-42

已独立确认（`tradepulse-bootstrap/src/test/java/com/tradepulse/execution/F42AccountAllocationConcurrencyIntegrationTest.java`）：

- 该测试类共 10 项（既有 7 项 + 新增 3 项），均为真实 PostgreSQL 事务 + 真实 `StrategyAllocationService.create/update/delete` 业务入口；`pauseGateAfterAcquire(threadName, held, release)` 在 `bucketGate.lockAll` 真取门后暂停线程，以 `pg_stat_activity` 咨询锁等待判定另一线程在门处等待；`effectiveSum` 用原始 SQL 计算 `status <> 'CLOSED'` 的已分配合计。`@MockitoSpyBean bucketGate` 与 `resetSpy` 的调整未改既有断言（diff −2 行为注解替换与 reset 补充）。
- **F42 T1 `closeActiveBucketVsCreate_waitsOnAccountGate_noStaleSum`（L715–813）**：账户现金 100、桶 A ACTIVE 80；`r27-close` 提交 ACTIVE→CLOSED 并持账户门暂停，另一桶 B create 80。新日志（`:213-214`）：`detection=pg_advisory_lock_wait createDoneWhileClosePaused=false close=OK(status=CLOSED) create=OK(status=ACTIVE) finalSum=80 finalCash=100 accountStatus=ACTIVE rowCount=2 A=CLOSED:80 B=ACTIVE:80`。旧日志（`:210-211`）：`detection=create_done createDoneWhileClosePaused=true close=OK(CLOSED) create=FAIL(ApiException: 分配总额超出账户现金：已分配 80.00000000，账户现金 100.00000000 [status=400]) finalSum=0 rowCount=1 B=ABSENT`。即旧实现读旧合计（80）错误拒绝合法的 create 80，新实现等待门后重读有效合计 0 并成功，最终合计 80、现金 100、行数 2。
- **F42 T2 `closeActiveBucketVsUpdate21_waitsOnAccountGate_boundary`（L816–908）**：现金 100、A ACTIVE 80、B ACTIVE 20；`r27-close` 持门暂停，B update 20→21。新日志（`:201-202`）：`detection=pg_advisory_lock_wait updateDoneWhileClosePaused=false close=OK(CLOSED,80) update=OK(amount=21,ACTIVE) finalSum=21 finalCash=100 accountStatus=ACTIVE rowCount=2 A=CLOSED:80 B=ACTIVE:21`。旧日志（`:201-202`）：`detection=update_done updateDoneWhileClosePaused=true update=FAIL(ApiException: 分配总额超出账户现金：调整后 101.00000000，账户现金 100.00000000 [status=400]) finalSum=20 rowCount=2`。覆盖 80+20 与 80+21 边界：旧实现过期合计误判 101 超限，新实现按 21 放行。
- **F42 T3 `deleteBucketVsUpdate_waitsOnAccountGate_latestValidSet`（L911–1004）**：现金 100、A ACTIVE 80、B ACTIVE 20；`r27-delete` 删除 A 并持门暂停，B update 20→80。新日志（`:215-216`）：`detection=pg_advisory_lock_wait updateDoneWhileDeletePaused=false delete=OK(null) update=OK(amount=80,ACTIVE) finalSum=80 finalCash=100 accountStatus=ACTIVE rowCount=1 Aexists=0 B=ACTIVE:80`。旧日志（`:212-213`）：`detection=update_done updateDoneWhileDeletePaused=true delete=OK(null) update=FAIL(ApiException: 分配总额超出账户现金：调整后 160.00000000，账户现金 100.00000000 [status=400]) finalSum=20 rowCount=1 Aexists=0 B=ACTIVE:20`。旧实现把已删 A 的 80 仍计入（80+80=160）误拒，新实现见最新有效集合 80 范围内放行。
- 与派工 §四的对应：三组场景均同时断言了账户最终现金/状态、分配行状态与金额、行数/存在性、`effectiveSum`、业务响应与无锁异常；旧 close/delete 为减少合计的操作，故旧实现表现为「过期合计导致错误拒绝」而非超配，报告 §3.2/§六如实说明了这一点，没有把旧结果包装成超配，反例仍清晰区分旧/新门等待行为；新增断言均非固定 sleep 伪造顺序。既有 7 项 F42 用例保留并在新实现全部通过（定向 `:277` F42 10/0；focused 393；full 1551）。
- 结论：旧证据缺口已闭合，未发现残留生产缺陷；**R27-2 PASS，F-42 关闭**。

### R26-3 / F-43 与历史验收

- F-43 已于第 26 轮通过并关闭，本轮未重开、未发现回退；AC-1 至 AC-4 历史验收在本轮仅改测试代码的前提下保持有效，全量 Java 1551 项通过支持未回归判断。

## 三、阶段进度与执行质量

| 口径 | 上次 → 本次 | 证据与剩余条件 |
|---|---|---|
| 本轮耗时：派工要求自定预估 / 开工预估 → 实际有效工作时间 | 自估 70–100 分钟 → 实际 68 分钟（16:37–17:45 +0800） | 低于下界 2 分钟、未超上界；源码提交 17:42:03、报告提交 17:47:56 与报告一致；A 评审约 19:22–19:40 |
| 本轮通过 / 必达项 | 第 26 轮 1/3（33.3%）→ 第 27 轮 **2/2 = 100%** | R27-1、R27-2 均由证据缺口 FAIL 转为 PASS；本轮无新增返工轮 |
| 涉及步骤的退出条件 / 可核实指标 | R27-1：新增 3 场景新 3/3、旧 3/3；R27-2：新增 3 场景新 3/3、旧 3/3 | 旧 `5807a3e` 定向 17 tests / 15 failures（新增 6/6 失败，既有 9 败 2 过）；新实现定向 17/0、focused 393/0、full 1551/0 |
| 批次通过 / 总项 | 4/7（57.1%）→ **6/7（85.7%）**：P0 4/4；P1 2/3 | 仅 AC-7 UNVERIFIED（用户暂停）；无 FAIL |
| 实测新增、回归、解除的验证障碍 | 新增 6 个确定性并发场景；既有 F41/F42 共 11 项回归通过；A 侧无 Docker 的复跑障碍未解除 | 以 B 在真实 Testcontainers PostgreSQL 上归档的原始日志 + 测试源码/断言行静态复核作为等效证据，限制记入 §六 |
| 执行者评分 | 上次 90 → **98 / 100** | 扣 2 分：提示词 §五要求单列报告提交 SHA，实施报告 §七仅写「见 `git log`」；其余（测试、旧反例、日志、范围、时间、自测修正如实披露）不扣分 |

本轮 B 在自测中主动披露了一次同轮修正：初版 F42 断言缺账户现金/状态与行数，补齐后重跑定向、旧基线与全量，所有引用证据均为最终代码（实施报告 §五）；未发现用降低标准、删除既有断言或固定 sleep 换取通过的情况。第 25 轮改路线后的连续返修计数在第 27 轮随本轮通过而清零/不再触发停派；本轮全部必达项一次送审通过。

## 四、发现的问题

本轮无新增必修问题。F-41、F-42 于本轮关闭，F-43 已关闭，当前无开放 F 编号；未发现残留生产代码缺陷（本轮生产代码零改动）。

## 五、建议（不阻断）

- **沿用 R26-PY-01 / R26-PY-02**（P2/P3，非阻断）：Python 侧 `runtime/python/tradepulse_runtime/execution_engine/real_execution.py` 若干遗留状态回写建议后续加条件 CAS；桶键解析并入 `allocation_id` 的遗留数据边界可在后续批次加固。不新开 F，不影响本轮结论。
- **报告字段**：B 后续可在交接回复或收尾清单单列报告提交 SHA（或报告正文留「提交后回填」空位），以完全满足提示词 §五；本轮已按 −2 分记录，不阻断。
- **恢复 AC-7 的前置**：如需推进 AC-7，须由用户明确授权并确认可访问的测试环境与测试凭据（凭据不写入仓库、报告、证据或日志）；恢复前真实执行保持默认关闭，AC-7 保持 UNVERIFIED。

## 六、核验限制

- A 只读复核源码、diff、测试方法/断言、实施报告与原始证据日志；本机 Docker 不可用（WSL Ubuntu 的 vhdx 缺失），A **未独立复跑** Maven/pytest/Web，也未另建独立 PostgreSQL，未将 B 的日志存在等同于 A 实跑。对日志的采用以「原始输出中的类级/总计计数、R27 实际值、失败异常行与报告及测试断言行逐项交叉一致」为前提；未发现矛盾。
- 未验证任何真实交易所/测试网、真实凭据、真实成交或真实资金；AC-7 保持 UNVERIFIED。真实执行运行开关默认关闭；AC-5、AC-6 通过不等于可上线或获准真实使用。
- 未发现缺失提交、分支漂移、源码未推送、越界路径修改或真实凭据泄露；未解决项仅为已暂停的 AC-7。

## 七、后台任务与子代理

本轮 A 未启动子代理或后台任务。

| 编号 | 类型（子代理／后台任务） | 目的及写入范围 | 启动时间 | 预计耗时 | 状态 | 结果核对与证据位置 |
|---|---|---|---|---|---|---|
| — | 无 | — | — | — | — | — |

## 八、下一步行动

- 结论 `ROUND_ACCEPTED`：第 27 轮必达项全部通过，F-41、F-42 关闭，AC-5、AC-6 转 PASS，批次累计 6/7（P0 4/4、P1 2/3）。
- 原方案内已无可派工的下一项交付：仅剩 AC-7「外部测试环境成交可核对」，按用户 2026-12-20「暂不做真实下单」决定保持暂停（未登记为正式延期 `scope_decisions`，保持 `UNVERIFIED`）。因此状态记 `REVIEWING / BLOCKED`，**不新增第 28 轮、不生成 repair-prompt**。
- 恢复条件：用户明确决定恢复 AC-7，并确认可用的 Testnet/Demo 环境与具备交易权限的测试账户/测试资产；届时 A 以当时代码基线重新核对 P1 范围并生成 AC-7 专项派工（另建或恢复对应轮次），恢复前不测试真实资金、不使用真实凭据。
- AC-5、AC-6 通过仅表示离线协议、门/对账与证据验收完成，不授权真实下单、不改变真实开关默认关闭；上线前仍须用户另行授权并补齐保护性止损、两腿互斥、裸仓兜底与异常处置等（见 `plan.md` P1 范围裁决）。
- 本轮 A 文档交付：新建 `iterations/027/review-report.md`、更新 `state.yaml`（`phase: REVIEWING`、`status: BLOCKED`、`history` 追加第 27 轮、`artifacts.review_report` 指向本报告）；实际提交 SHA 与 `git ls-remote` 核对结果见交接回复。
