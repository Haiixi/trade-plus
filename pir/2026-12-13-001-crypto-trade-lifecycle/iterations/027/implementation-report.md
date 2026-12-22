# 实施报告

## 状态
COMPLETED
PIR-Checks: {"R27-1":"PASS","R27-2":"PASS"}
PIR-Inflight: []

- PIR-Iteration: 27
- 真实终态：COMPLETED（第 27 轮 B 实施与自验完成，`READY_FOR_REVIEW / IMPLEMENTING`，等待 A 独立复核；不是 A 已验收，不是可上线）。
- 任务：`2026-12-13-001-crypto-trade-lifecycle`，第 27 轮（R27-1 / F-41、R27-2 / F-42）。
- 执行者：B。
- 派工提示词：`iterations/027/repair-prompt.md`（`Prompt status: READY`，`PIR-Iteration: 27`，`PIR-Required: ["R27-1","R27-2"]`）。
- 来源评审：`iterations/026/review-report.md`（`CHANGES_REQUESTED`，90/100；R26-3 PASS/F-43 关闭；R26-1/R26-2 仅因强制并发证据缺口 FAIL，源码静态复核未发现残留生产缺陷）。
- 本报告中的源码行号均以送审源码提交 `b71a9906adb88d329df28540afafb7d04192db7c` 为准；证据文件位于 `iterations/027/evidence/`。

## 一、送审范围、Git 拉取与基线

- 仓库：`/root/workspace/projects/trade-pulse`；分支 `features/261213-trend-smc-full-chain`；远端 `origin`。
- 开工前拉取：拉取前 HEAD 为 `48885e22ee07c4fac1103fec9e4773c9c30374e8`，按 `git pull --ff-only`（reflog 显示 Fast-forward merge `origin/features/261213-trend-smc-full-chain`）快进到 `f3486665b4bfd98f40682f0cdac250cdabaa541c`；新增 1 个提交，内容为 A 第 26 轮评审报告、第 27 轮修复提示词与 `state.yaml` 更新，仅 `pir/` 文档。工作区保留既有未跟踪文件 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`，未触碰。拉取后 `git status` 无源码脏文件。
- 送审源码提交：`b71a9906adb88d329df28540afafb7d04192db7c`，父提交 `f3486665b4bfd98f40682f0cdac250cdabaa541c`，提交信息 `test(execution): 补齐 enable 双向并发与分配 close/delete 矩阵证据(PIR 2026-12-13-001 r27 实施)`；提交时间 2026-12-22 17:42:03 +0800。
- 送审源码范围：`git diff --stat f348666..b71a990` 为 **2 files changed, +726 / −2**（2 个 Java 测试文件）；已推送到 `origin/features/261213-trend-smc-full-chain`，本地 HEAD 与 `git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 均为 `b71a9906adb88d329df28540afafb7d04192db7c`。
- 相对于上一源码基线 `0251f5f`，本轮只改 2 个 Java 测试文件（`git diff --stat 0251f5f..b71a990 -- . ':(exclude)pir/'` 同为 2 files, +726 / −2），未改任何生产代码；无新 Flyway 迁移（最高仍 `V70__real_execution_submit_phase_manual_review.sql`）；未改 `apps/web/`、未改 `runtime/python/`、未改 docs（`git diff --name-only 0251f5f..HEAD -- runtime/python apps/web` 输出为空）。
- 报告提交 SHA：报告无法写入自身提交 SHA；按既往轮次惯例，PIR 文档提交（本报告、5 个证据文件与 `state.yaml`）紧随源码提交单独提交，提交 SHA 见 `git log`（报告无法写入自己所在提交）；源码提交 SHA 为 `b71a9906adb88d329df28540afafb7d04192db7c`。不编造未验证的文档提交 SHA。

### 1.1 修改文件

| 文件 | 改动 | 行数/差异 | SHA-256（b71a990 版本） |
|---|---|---|---|
| `tradepulse-bootstrap/src/test/java/com/tradepulse/execution/F41PlanGateConcurrencyIntegrationTest.java` | 仅新增 imports（`AtomicInteger`、`EnableTradeTaskRequest`、`EnableTradeTaskResponse`）与 3 个 R27 测试方法；既有 4 个测试未改 | +416 / −0；现文件 910 行 | `ae2027556ecdc475aca5bcb7627c3f419c78f8621c3b14ec9547bf14c641d9a4` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/execution/F42AccountAllocationConcurrencyIntegrationTest.java` | `bucketGate` 由 `@Autowired` 改 `@MockitoSpyBean`；`resetSpy` 同时 reset `bucketGate`；新增 `pauseGateAfterAcquire` helper 与 3 个 R27 测试方法；既有 7 个测试未改 | +312 / −2；现文件 1035 行 | `447eff509165739780d824bd0264e08c18284b5448a17bc6cc9dd5b7c6e26bb2` |

### 1.2 时间与约束

- 开工时间：2026-12-22 16:37 +0800；B 自定开工预估 70–100 分钟（依据：两套并发测试编写 + 定向新/旧 + Java focused 3–4 分钟 + Java 全量约 36 分钟 + 报告/提交；无 A 预设区间，提示词要求自定）。
- 结束时间：2026-12-22 17:45 +0800；有效工作约 68 分钟（从 16:37 起算），接近预估下界、未超过上界 100 分钟，无超时预警。全量日志 `Finished at: 2026-12-22T17:41:39+08:00`，随后源码提交于 17:42:03。
- 约束遵守：AC-7 保持 `UNVERIFIED`；本轮未使用真实凭据/真实 token/真实订单/未访问真实交易所或测试网；所有测试使用隔离/Testcontainers PostgreSQL、测试凭据与本地回环 HTTP 替身；真实执行开关默认关闭，不授权真实使用，不构成可上线；D3 裁决保留；未删改既有断言、未降低标准；未改 A 评审、`history` 长度、`open_findings`、`open_questions`、`acceptance_criteria`、`allowed_paths`。

## 二、R27-1 / F-41：真实 `enable` 与计划执行双向并发证据

### 2.1 新增测试、真实入口与确定性屏障

- 修改 `F41PlanGateConcurrencyIntegrationTest.java`：仅新增 imports 与 3 个测试，既有 4 个测试（disable 并发、门前任务关闭拒绝、门前桶归属变化拒绝、反向只平仓零门/零外写）未改并继续通过。
- 三个新增测试均使用真实业务入口 `positionPlanService.execute` 与 `tradeTaskService.enable`，真实 PostgreSQL（Testcontainers）与 SpringBootTest；通过 MockitoSpy、`CountDownLatch`、`pg_stat_activity` 咨询锁等待轮询（`hasPgLockWait("%pg_advisory_xact_lock%")`）构造确定性时点，无 `Thread.sleep` 固定延时。

| 用例 | 测试方法（b71a990 行号） | 顺序与屏障 | 断言行 |
|---|---|---|---|
| R27 F41 T1 | `enableHoldsGateFirst_planWaitsAtGateThenExecutes`（502–625） | spy `bucketGate.lockAll` 在 `"r27-enable"` 线程 callRealMethod 后暂停；`tradeTaskLock.lock` 统计 `"r27-plan"` 线程调用；计划线程等待门时由 `pg_stat_activity` 检测 `pg_advisory_lock_wait` | 588–619 |
| R27 F41 T2 | `planHoldsGateFirst_enableWaitsAtGateThenSucceeds`（631–759） | spy `tradeTaskLock.lock` 在 `"r27-plan"` 线程 callRealMethod 后暂停（计划已持门并持交易行锁）；`"r27-enable"` 进入 `tradeTaskLock.lock` 前计数；检测 enable 在咨询门等待而非进入任务行锁 | 722–753 |
| R27 F41 T3 | `enableHoldsGateFirst_planWaitsAndObservesFreshEnabledTask`（765–909） | 同 T1 的 enable 持门暂停；`newRealFixture(..., false, true)` 后用 JDBC 将账号置 `mode='PAPER'`、任务置 `execution_channel='SHADOW'`、`execution_connection_id=null`，避免任务禁用状态在 REAL preflight 门外提前 fail-closed；验证计划在门后重读新启用状态 | 869–903 |

- **T3 的 SHADOW/PAPER 说明**：测试先以真实夹具建对象，再把账号改为 `PAPER`、任务改为 `SHADOW` 并清空执行连接；这样任务在门前处于禁用/非实盘状态时，真实执行预检不会在门外提前拒绝，计划必须到达账户/桶门等待；随后 enable 在门内把 disabled 任务启用并写 subscription/bucket/mode，计划门后重读最新状态后按 PAPER 执行（无执行意图、零真实外写）。
- 断言均检查：计划/enable 的失败为 `null` 且无锁超时/死锁、计划 `EXECUTED`、enable 返回 `ok=true/enabled=true`、任务 `enabled=true` 且 `suspendedReason=null`、分配 `ACTIVE` 且额度 `60000`、订单仅 1 笔 `NEW` 且 `clientOrderId=plan-<planPublicId>`、真实执行意图数量/状态（T1/T2 为 1 笔 `PENDING`，T3 为 0）、`DEEPCOIN.tradeWriteRequests()==0`（T3 另断 `nonGetRequests==0`）、门前不取得任务行锁（`planTaskLockCallsBeforeRelease==0`）或 enable 门前不进入任务行锁（`enableEnteredTaskLockCountBeforeRelease==0`）。

### 2.2 旧 `5807a3e` 与新实现实际值

- 旧基线证据：`r27-main-java-old-5807a3e.txt`（旧 SHA `5807a3e183e9ab613f560db3c560a359572d1cd0`，独立 worktree `/tmp/r27-oldjava`，旧生产代码未修改，仅把最终两份测试文件复制到旧树运行；元数据见 `r27-old-baseline-meta.txt`）。
- 新实现实际值：`r27-main-java-new-targeted.txt`（最终源码定向新测试）。

| 用例 | 旧 `5807a3e` 实际结果与旧失败断言行 | 新实现实际最终值与断言 |
|---|---|---|
| F41 T1 enable 先持门 → 计划等待门后执行 | `r27-main-java-old-5807a3e.txt:337,343`：`detection=pg_advisory_lock_wait planTaskLockCallsBeforeRelease=1 planTaskLockCallsFinal=1 ... enableOutcome=OK enableOk=true enableEnabled=true planStatus=FAIL planFailure=org.springframework.dao.DeadlockLoserDataAccessException: 资金桶串行门获取失败（key=tradepulse:execution-bucket:v1:12:35, sqlState=40P01） <- ... deadlock detected ... orders=[] orderCount=0 intents=[] intentCount=0 tradeWrites=0`；旧失败断言 `F41PlanGateConcurrencyIntegrationTest.java:594`（计划失败非 null） | `r27-main-java-new-targeted.txt:268-269`：`detection=pg_advisory_lock_wait planTaskLockCallsBeforeRelease=0 planTaskLockCallsFinal=1 planDoneWhileEnablePaused=false enableOutcome=OK enableFailure=none enableOk=true enableEnabled=true enableFailures=[] planStatus=EXECUTED planFailure=none taskEnabled=true taskSuspendedReason=null allocationStatus=ACTIVE allocationAmount=60000.000000000000000000 orders=[NEW:plan-5e73fc52-04b7-407e-b68f-4bd0d6d8278f] orderCount=1 intents=[PENDING] intentCount=1 tradeWrites=0`；断言行 588–619 |
| F41 T2 计划先持门并持任务行锁 → enable 等待门 | `r27-main-java-old-5807a3e.txt:347,354`：`detection=enable_entered_task_lock enableEnteredTaskLockCountBeforeRelease=1 enableEnteredTaskLockCountFinal=1 ... planStatus=EXECUTED planFailure=none enableOutcome=FAIL enableFailure=jakarta.persistence.PessimisticLockException ... deadlock detected ... taskEnabled=true allocationStatus=ACTIVE orders=[NEW:plan-76b1148a-bc32-4f6e-91fe-60eeb01c7ab9] orderCount=1 intents=[PENDING] intentCount=1 tradeWrites=0`；旧失败断言 `F41PlanGateConcurrencyIntegrationTest.java:724`（期望 `pg_advisory_lock_wait`，实际 `enable_entered_task_lock`） | `r27-main-java-new-targeted.txt:270-271`：`detection=pg_advisory_lock_wait enableEnteredTaskLockCountBeforeRelease=0 enableEnteredTaskLockCountFinal=1 enableDoneWhilePlanPaused=false planDoneWhilePaused=false planStatus=EXECUTED planFailure=none enableOutcome=OK enableFailure=none enableOk=true enableEnabled=true enableFailures=[] taskEnabled=true taskSuspendedReason=null allocationStatus=ACTIVE allocationAmount=60000.000000000000000000 orders=[NEW:plan-aa2fbd71-0695-4eaa-ba08-1b41400f0d3b] orderCount=1 intents=[PENDING] intentCount=1 tradeWrites=0`；断言行 722–753 |
| F41 T3 门前禁用 → enable 持门启用 → 计划门后重读新状态 | `r27-main-java-old-5807a3e.txt:360-361`：`detection=plan_done_early planTaskLockCallsBeforeRelease=1 planTaskLockCallsFinal=1 planDoneWhileEnablePaused=true planStatus=FAIL planFailure=com.tradepulse.web.ApiException: 交易已关闭，未执行计划：关闭前的信号计划不再开仓 planOrderPublicId=null enableOutcome=OK ... taskEnabled=true subscriptionStatus=ACTIVE allocationStatus=ACTIVE orders=[] orderCount=0 intents=[] intentCount=0 tradeWrites=0 nonGetRequests=0`；旧失败断言 `F41PlanGateConcurrencyIntegrationTest.java:871`（期望 `pg_advisory_lock_wait`，实际 `plan_done_early`） | `r27-main-java-new-targeted.txt:273-274`：`detection=pg_advisory_lock_wait planTaskLockCallsBeforeRelease=0 planTaskLockCallsFinal=1 planDoneWhileEnablePaused=false planStatus=EXECUTED planFailure=none planOrderPublicId=127fb7d2-8601-49d3-af2b-99c1c6bec39f enableOutcome=OK enableFailure=none enableOk=true enableEnabled=true enableFailures=[] taskEnabled=true taskSuspendedReason=null subscriptionStatus=ACTIVE allocationStatus=ACTIVE allocationAmount=60000.000000000000000000 orders=[NEW:PAPER:plan-f13123a1-1371-4a2b-90d8-5bc3571c09a2] orderCount=1 intents=[] intentCount=0 tradeWrites=0 nonGetRequests=0`；断言行 869–903 |

- 回归：既有 F41 4 个测试未改且在新实现下全部通过（定向日志 F41 `Tests run: 7, Failures: 0`；focused 393/0/0/0；full 1551/0/0/0）。

## 三、R27-2 / F-42：分配 close/delete 与 create/update 并发矩阵

### 3.1 改动与新增测试

- 修改 `F42AccountAllocationConcurrencyIntegrationTest.java`：
  - `bucketGate` 由 `@Autowired` 改为 `@MockitoSpyBean`（66–67 行），`resetSpy` 同时 `Mockito.reset(allocationRepository, bucketGate)`（72–75 行）；
  - 新增 helper `pauseGateAfterAcquire`（1006–1017 行），在指定线程 `bucketGate.lockAll` 真实取得账户/桶门后暂停；
  - 新增 3 个真实 PostgreSQL 并发测试（真实 `StrategyAllocationService.create/update/delete` 与真实事务），既有 7 个测试未改并继续通过。
- 所有场景使用 latch/spy 与 `pg_stat_activity` 咨询锁等待轮询（`hasPgLockWait("%pg_advisory_xact_lock%")`），无 `Thread.sleep` 固定延时；断言包括账户最终现金、账户状态、存活/关闭分配行状态与金额、`sumAllocatedByAccount` 口径最终合计（`effectiveSum` 直接 JDBC 查询）、行数、结果与无锁异常。

| 用例 | 测试方法（b71a990 行号） | 场景与屏障 | 断言行 |
|---|---|---|---|
| R27 F42 T1 | `closeActiveBucketVsCreate_waitsOnAccountGate_noStaleSum`（715–813） | 账户现金 100，桶 A ACTIVE 80；close A 线程持账户门暂停，另一桶 B create 80 等待门 | 781–805 |
| R27 F42 T2 | `closeActiveBucketVsUpdate21_waitsOnAccountGate_boundary`（816–908） | 账户现金 100，桶 A ACTIVE 80、桶 B ACTIVE 20；close A 线程持门暂停，桶 B update 20→21 等待门（覆盖 80+20 与 80+21 边界） | 877–900 |
| R27 F42 T3 | `deleteBucketVsUpdate_waitsOnAccountGate_latestValidSet`（911–1004） | 账户现金 100，桶 A ACTIVE 80、桶 B ACTIVE 20；delete A 线程持门暂停，桶 B update 20→80 等待门，验证 update 见最新有效分配集合 | 974–996 |

- 说明：旧 `5807a3e` 在 close/delete 场景是“旧合计导致错误拒绝/过期判断”（close/delete 减少合计不会造成超配，故不编造旧超配）；新实现门后重读最新集合，结果均在现金 100 内且账户现金/状态未变。T3 说明新实现 delete 持账户门（update 等待）；既有 T4（delete 与 create 并发）仍保留并通过。

### 3.2 旧 `5807a3e` 与新实现实际值

| 用例 | 旧 `5807a3e` 实际结果与旧失败断言行 | 新实现实际最终值与断言 |
|---|---|---|
| F42 T1 close A vs create B | `r27-main-java-old-5807a3e.txt:210-211`：`detection=create_done createDoneWhileClosePaused=true close=OK(...status=CLOSED...) create=FAIL(ApiException: 分配总额超出账户现金：已分配 80.00000000，账户现金 100.00000000 [status=400]) finalSum=0 finalCash=100.000000000000000000 accountStatus=ACTIVE rowCount=1 A=CLOSED:80.000000000000000000 B=ABSENT Aexists=1`；旧失败断言 `F42AccountAllocationConcurrencyIntegrationTest.java:783`（期望 `pg_advisory_lock_wait`，实际 `create_done`） | `r27-main-java-new-targeted.txt:213-214`：`detection=pg_advisory_lock_wait createDoneWhileClosePaused=false close=OK(...status=CLOSED...) create=OK(...status=ACTIVE...) finalSum=80.000000000000000000 finalCash=100.000000000000000000 accountStatus=ACTIVE rowCount=2 A=CLOSED:80.000000000000000000 B=ACTIVE:80.000000000000000000 Aexists=1`；断言行 781–805 |
| F42 T2 close A vs update B 20→21 | `r27-main-java-old-5807a3e.txt:201-202`：`detection=update_done updateDoneWhileClosePaused=true close=OK(...status=CLOSED...) update=FAIL(ApiException: 分配总额超出账户现金：调整后 101.00000000，账户现金 100.00000000 [status=400]) finalSum=20.000000000000000000 finalCash=100.000000000000000000 accountStatus=ACTIVE rowCount=2 A=CLOSED:80.000000000000000000 B=ACTIVE:20.000000000000000000`；旧失败断言 `F42AccountAllocationConcurrencyIntegrationTest.java:879`（期望 `pg_advisory_lock_wait`，实际 `update_done`） | `r27-main-java-new-targeted.txt:201-202`：`detection=pg_advisory_lock_wait updateDoneWhileClosePaused=false close=OK(...status=CLOSED, allocatedAmount=80.00000000...) update=OK(...allocatedAmount=21.00000000, status=ACTIVE...) finalSum=21.000000000000000000 finalCash=100.000000000000000000 accountStatus=ACTIVE rowCount=2 A=CLOSED:80.000000000000000000 B=ACTIVE:21.000000000000000000`；断言行 877–900 |
| F42 T3 delete A vs update B 20→80 | `r27-main-java-old-5807a3e.txt:212-213`：`detection=update_done updateDoneWhileDeletePaused=true delete=OK(null) update=FAIL(ApiException: 分配总额超出账户现金：调整后 160.00000000，账户现金 100.00000000 [status=400]) finalSum=20.000000000000000000 finalCash=100.000000000000000000 accountStatus=ACTIVE rowCount=1 Aexists=0 B=ACTIVE:20.000000000000000000`；旧失败断言 `F42AccountAllocationConcurrencyIntegrationTest.java:976`（期望 `pg_advisory_lock_wait`，实际 `update_done`） | `r27-main-java-new-targeted.txt:215-216`：`detection=pg_advisory_lock_wait updateDoneWhileDeletePaused=false delete=OK(null) update=OK(...allocatedAmount=80.00000000, status=ACTIVE...) finalSum=80.000000000000000000 finalCash=100.000000000000000000 accountStatus=ACTIVE rowCount=1 Aexists=0 B=ACTIVE:80.000000000000000000`；断言行 974–996 |

- 回归：既有 F42 7 个测试在新实现下全部通过（定向日志 F42 `Tests run: 10, Failures: 0`；focused 393/0/0/0；full 1551/0/0/0），`@MockitoSpyBean bucketGate` 改造未影响既有 7 项。

## 四、测试矩阵、证据文件与命令

### 4.1 证据文件与结果

> 全部 Java 命令由 B 在最终源码 `b71a990` 对应工作区串行执行（旧基线在独立 `/tmp/r27-oldjava` 工作树）。Java 使用 Testcontainers PostgreSQL；F41/F42 的外部交互全部为本地回环 `DeepcoinTestServer`（MockWebServer），无真实网络、无真实凭据。证据日志未记录全部原始 argv，下表命令为按日志工作目录、运行类清单与任务给定说明还原的等价命令。

| 证据文件（`iterations/027/evidence/`） | 等价命令/说明 | 结果 |
|---|---|---|
| `r27-main-java-new-targeted.txt` | `mvn -o -B -pl tradepulse-bootstrap -Dtest='F41PlanGateConcurrencyIntegrationTest,F42AccountAllocationConcurrencyIntegrationTest' test`（最终源码） | **17 tests, Failures 0, Errors 0, Skipped 0**，BUILD SUCCESS，Total time **47.985 s**（F41 7 + F42 10）；日志含 `R27 F41 T1/T2/T3`、`R27 F42 T1/T2/T3` 实际值（行 201–216、268–274） |
| `r27-main-java-old-5807a3e.txt` | 旧 `5807a3e` 工作树 `/tmp/r27-oldjava` 应用最终两份测试文件后运行同一 command：`mvn -o -B -pl tradepulse-bootstrap -Dtest='F41PlanGateConcurrencyIntegrationTest,F42AccountAllocationConcurrencyIntegrationTest' test`；旧生产代码未修改 | **17 tests, Failures 15, Errors 0, Skipped 0**，BUILD FAILURE，Total time **01:23 min**；本轮 6 个新增场景 6/6 全失败；既有 11 项中 9 失败、2 通过（F41 close-only T4 与 F42 80+20 仍通过；日志中既有/新增逐项可核对） |
| `r27-old-baseline-meta.txt` | 记录旧树路径 `/tmp/r27-oldjava`、旧 HEAD `5807a3e183e9ab613f560db3c560a359572d1cd0`、命令、复制测试说明（4 行） | 与旧日志一致 |
| `r27-main-java-focused.txt` | `mvn -o -B -pl tradepulse-bootstrap -Dtest='<24 类>' test`；24 类：`AccountManagementApiTest,DeepcoinMigrationSmokeTest,DeepcoinRealExecutionIntegrationTest,ExecutionBucketGateIntegrationTest,F34ReverseRaceLegacyCompatTest,F41PlanGateConcurrencyIntegrationTest,F42AccountAllocationConcurrencyIntegrationTest,F43CancelSubmitConcurrencyIntegrationTest,RealExecutionPermitFreshnessIntegrationTest,RealExecutionPermitInterleavingIntegrationTest,PaperAccountDeletionApiTest,PaperApiTest,PaperMarginEngineContractTest,PaperOrderSemanticsApiTest,FrozenAccountOrderOpeningGateTest,ExecutionModeAndTagTest,ExecutionModeGuardTest,PositionPlanServiceTest,StrategyAllocationFeeRateTest,TradeTaskFreezeLegacyImportCoverageApiTest,TradeTaskFreezeMembershipInterleaveApiTest,TradeTaskImportResumeRemovalInterleaveApiTest,TradeTaskOpeningInterleaveApiTest,TradeTaskSharedBucketBackfillTest`（含 ExecutionBucketGateIntegrationTest、F41/F42/F43、受控 gate/许可/任务/冻结/计划交错类） | **393 tests, Failures 0, Errors 0, Skipped 0**，BUILD SUCCESS，Total time **3:10 min**；F41 7、F42 10、ExecutionBucketGate 17、PermitInterleaving 48、PermitFreshness 15、DeepcoinReal 106 等全 0 fail |
| `r27-main-java-full.txt` | `mvn -o -B -pl tradepulse-bootstrap test`（最终全量回归；完成于 2026-12-22T17:41:39+08:00，exit 0） | **1551 tests, Failures 0, Errors 0, Skipped 0**，BUILD SUCCESS，Total time **35:58 min**；日志末尾有 Surefire 在 `System.exit(0)` 后 30s kill self fork 的警告，但最终结果为 1551/0/0/0 且 BUILD SUCCESS |

### 4.2 Python / Web：未重跑，沿用第 26 轮证据

- **未重跑，沿用第 26 轮证据，原因：自 `0251f5f` 起 Python/Web 源码与测试零改动**（`git diff --name-only 0251f5f..HEAD -- runtime/python apps/web` 输出为空；本轮仅改 2 个 Java 测试文件）。以下均为 `iterations/026/evidence/` 中的既有结果，不是本轮重跑结果：

| 范围 | 第 26 轮证据文件（`iterations/026/evidence/`） | 既有结果 |
|---|---|---|
| Python focused | `r26-main-python-focused.txt` | 518 passed in 27.91s |
| Python integration | `r26-main-python-integration.txt` | 85 passed in 88.00s |
| Python full | `r26-main-python-full.txt` | 1262 passed, 3 skipped in 262.51s（3 skipped 为既有本地环境/数据原因，非本轮失败） |
| Web node test | `r26-main-web-node-test.txt` | tests 465, pass 464, fail 0, skipped 1 |
| Web tsc | `r26-main-web-tsc.txt` | `tsc -b --pretty false`，EXIT=0 |
| Web build | `r26-main-web-build.txt` | 成功（exit 0），vite v6.4.3，built in 4.98s |

### 4.3 测试矩阵摘要

| 方向/场景 | 测试类与源码位置（b71a990） | 确定性屏障/断言方式 | 实际值（详见 §二/§三） |
|---|---|---|---|
| F41 enable 先得门 vs 计划执行 | `F41PlanGateConcurrencyIntegrationTest.java:502-625`（T1）、`:765-909`（T3） | spy `bucketGate.lockAll` 持门暂停 + `tradeTaskLock.lock` 计数 + `pg_stat_activity` 轮询；断言行 588–619、869–903 | T1：计划/ enable 均成功，plan EXECUTED，task enabled，订单 1 NEW，意图 1 PENDING，tradeWrites=0；T3：门后重读新状态，PAPER 订单 1，意图 0，tradeWrites=0/nonGetRequests=0 |
| F41 计划先得门 vs enable | `F41PlanGateConcurrencyIntegrationTest.java:631-759`（T2） | spy `tradeTaskLock.lock` 在计划线程持行锁后暂停 + enable 进入任务锁前计数 + `pg_stat_activity` 轮询；断言行 722–753 | enable 门前任务锁计数 0、最终 1；plan EXECUTED；enable OK；task enabled；订单 1 NEW、意图 1 PENDING；tradeWrites=0 |
| F42 close ACTIVE→CLOSED vs create/update | `F42AccountAllocationConcurrencyIntegrationTest.java:715-813`（T1）、`:816-908`（T2） | spy `bucketGate.lockAll` 在 close 线程持门后暂停 + `pg_stat_activity` 轮询；断言行 781–805、877–900 | T1：close OK + create OK；finalSum 80、finalCash 100、rowCount 2；T2：close OK + update 20→21 OK；finalSum 21、finalCash 100、rowCount 2 |
| F42 delete vs update | `F42AccountAllocationConcurrencyIntegrationTest.java:911-1004`（T3） | spy `bucketGate.lockAll` 在 delete 线程持门后暂停 + `pg_stat_activity` 轮询；断言行 974–996 | delete OK + update 20→80 OK；finalSum 80、finalCash 100、rowCount 1、Aexists=0、B ACTIVE:80 |
| F41/F42 既有回归 | F41 既有 4 项、F42 既有 7 项；以及 focused 24 类/全量 1551 | 真实 PostgreSQL + SpringBootTest；既有断言未改 | 定向 17/0/0/0；focused 393/0/0/0；full 1551/0/0/0 |

### 4.4 后台任务与子代理

| 编号 | 类型（子代理／后台任务） | 目的及写入范围 | 启动时间 | 预计耗时 | 状态 | 结果核对与证据位置 |
|---|---|---|---|---|---|---|
| T-01 | implementer 子代理 | R27-2 F42 测试编写/补齐账户断言；写入仅 F42 测试文件 | 2026-12-22 约 16:37 +0800 | 10–15 分钟 | 已回收（约 16:40；16:59 再补齐现金/状态断言并回收） | F42 新 3 测试与断言最终落入 `b71a990`；定向/F42 10 项/旧基线/focused/full 证据见 §四 |
| T-02 | implementer 子代理 | R27-1 F41 真实 enable 并发测试编写；写入仅 F41 测试文件 | 2026-12-22 约 16:37 +0800 | 10–15 分钟 | 已回收（约 16:45） | F41 新 3 测试最终落入 `b71a990`；定向/F41 7 项/旧基线/focused/full 证据见 §四 |
| T-03 | 后台任务 | Java 全量首次试跑 | 约 16:57 +0800 | 36–40 分钟 | 已停止（主动） | 发现 F42 新用例缺少显式账户现金/状态断言后停止，未作为证据；最终全量以 T-04 为准 |
| T-04 | 后台任务 | Java 全量最终运行 | 约 17:05 +0800 | 36–40 分钟 | 已回收（17:41:39 完成，exit 0，1551 passed） | `iterations/027/evidence/r27-main-java-full.txt`；1551/0/0/0，BUILD SUCCESS，35:58 |

- 交接前无运行中的后台任务或子代理。

## 五、自测修正记录（如实）

1. 初版 F42 新用例只断言了分配总额（`effectiveSum`）等，复核提示词发现缺少账户最终现金/冻结状态等必须断言；发回同一实现代理在三组用例补充 `accounts.cash=100`、`accounts.status=ACTIVE`、分配行数 2/2/1 断言及对应打印（T1 断言 `finalCash`/`accountStatus`/`rowCount`，T2 同，T3 额外断言 `Aexists=0` 与 `rowCount=1`）。随后重跑定向、旧基线、focused 和全量，所有引用证据均以最终代码为准。
2. 初版 F41/F42 定向与旧基线运行后，也因同一断言补齐重跑至最终代码；T-03 首次全量试跑在发现该缺失后主动停止，最终全量 T-04 在最终代码上完成。
3. 全程未删既有断言、未弱化标准、未改生产代码；新增用例均为真实业务入口 + 真实 PostgreSQL 事务 + latch/spy/`pg_stat_activity` 轮询，未用固定 sleep 伪造顺序。

## 六、边界、未直接覆盖项与复核重点

- **未直接覆盖的场景（如实）**：本轮只补证据，不重做已复核的实现。R27-2 仍无 Java/Python 混合写者或任务导入释放桶的新增并发用例（非本轮必达，不宣称直接覆盖）；旧 `5807a3e` 新测试结果见 §四（6 个新增场景全失败、既有 9 失败/2 通过）；无真实网络/真实凭据/真实订单/真实资金。
- **旧 close/delete 语义说明**：旧 `5807a3e` 在 close/delete 场景是过期合计造成错误拒绝（如 create/update 仍在旧合计上校验而失败），close/delete 本身减少合计不会造成超配；新实现门后重读最新有效集合，三组结果均不超现金 100 且账户现金/状态未变。
- **AC 与部署边界**：AC-7 保持 `UNVERIFIED`；真实执行开关默认关闭；本轮不授权真实使用，不构成 A 已验收或可上线。`state.yaml` 的 `phase: READY_FOR_REVIEW`、`status: IMPLEMENTING` 表示等待 A 独立复核。
- **建议 A 复核重点**：
  1. 新增测试方法/断言行与旧/新实际值：F41 T1/T2/T3（`F41PlanGateConcurrencyIntegrationTest.java:502-909`，断言行 588–619/722–753/869–903）与 F42 T1/T2/T3（`F42AccountAllocationConcurrencyIntegrationTest.java:715-1004`，断言行 781–805/877–900/974–996），对照 `r27-main-java-old-5807a3e.txt` 与 `r27-main-java-new-targeted.txt`。
  2. F41 T3 的 SHADOW/PAPER 夹具解释（`F41PlanGateConcurrencyIntegrationTest.java:765-778`），确认其用于证明门后重读新启用状态而非绕过真实校验。
  3. F42 `@MockitoSpyBean bucketGate` 改造与 `resetSpy`（`:66-75`）对既有 7 项无影响（focused 393/full 1551 全绿）。
  4. 证据文件名、测试类、测试数与报告一致；旧基线 meta 的 SHA/路径/命令一致。
  5. Python/Web 沿用第 26 轮证据且未重跑说明（§4.2）与零改动依据；`iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt` 未触碰；无未提交源码。

## 七、状态文件与交付说明

- 本报告写入 `iterations/027/implementation-report.md`（新建），`state.yaml` 仅更新 B 字段：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 27`、`workspace.current_revision: b71a9906adb88d329df28540afafb7d04192db7c`、`workspace.current_dirty_files: []`、`artifacts.repair_prompt: iterations/027/repair-prompt.md`、`artifacts.implementation_report: iterations/027/implementation-report.md`、`artifacts.review_report: iterations/026/review-report.md`（保持）、`next_action` 指向第 27 轮 B 实施完成、源码已推送、报告/证据就绪、等待 A 独立复核；`history` 长度与 A 第 26 轮结论、`open_findings`、`open_questions`、`acceptance_criteria`、`allowed_paths` 均保持不变。
- 源码提交 `b71a9906adb88d329df28540afafb7d04192db7c` 已提交并推送；按 PIR git-delivery 规则，本报告、5 个证据文件与 `state.yaml` 将由主会话随后单独提交并推送（文档提交 SHA 见 `git log`，报告无法写入自己所在提交）。
- 整理本报告与更新 `state.yaml` 阶段仅做只读核对与 `git diff --check` 空白检查，未改任何源码/测试/文档/A 评审/提示词，未运行 mvn/pytest/构建；本轮测试结果全部来自 §四所列已归档日志，复核与独立验证由 A 执行。
