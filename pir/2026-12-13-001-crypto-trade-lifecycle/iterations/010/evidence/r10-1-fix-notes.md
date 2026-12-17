# 第 10 轮修复说明（R10-1 / R10-2 / R10-3）

## 做了什么

### F-12 · `TradeTaskLock.lock` 改为允许行不存在的加锁查询（4.1）

- 文件：`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskLock.java` 第 13–54 行（类 Javadoc 与实现）。
- 原实现 `entityManager.refresh(task, LockModeType.PESSIMISTIC_WRITE)` 在行已被并发删除时，Hibernate 经 `DefaultRefreshEventListener` → `UnresolvableObjectException.throwIfNull` → `SessionImpl.fireRefresh` → `ExceptionConverterImpl.convert(HibernateException, LockOptions)` 抛出 `jakarta.persistence.EntityNotFoundException`，并在该分支调用 `rollbackIfNecessary`；`EntityNotFoundException` 不在非回滚白名单内，会执行 `session.markForRollbackOnly()`，调用方即使捕获并跳过该行，Spring 提交时仍抛 `UnexpectedRollbackException` 整体回滚。
- 现实现：原生查询 `select id from trade_tasks where id = :id for no key update`（与 `PostgreSQLDialect.getForUpdateString()` 的 `for no key update` 同强度），结果为空时由锁类自己抛 `EntityNotFoundException`（不经过 Hibernate 异常转换，不标记 rollback-only）；行存在时再 `entityManager.refresh(task)`。方法签名 `public void lock(TradeTask task)` 与所有调用点保持不变。
- `AccountManagementService.freeze` 与 `TradePlanOpeningGuard` 的现有 `catch (EntityNotFoundException)` 保持不变；`patch` / `disable` / `delete` / 单笔 `enable` 的异常行为不变（行消失仍抛错回滚），记录为遗留项。
- 机制存证：`r10-0-hibernate-javap.txt`；修复前诊断 `r10-0-rollback-only-diagnostic.txt`（`refresh(task, PESSIMISTIC_WRITE)` 后 Spring/Hibernate 均 `true/true`）；修复后诊断 `r10-1-rollback-only-diagnostic-after.txt`（`TradeTaskLock.lock` 抛 `EntityNotFoundException` 且为 `false/false`，对照组 `refresh` 仍为 `true/true`）。

### F-11 · 批量恢复在行锁内复核资格（4.2）

- 文件：`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java`
  - 第 13 行导入 `java.util.Optional`；第 348–358 行 `enable` 改为调用四参 `doEnable(..., null).orElseThrow(...)`；
  - 第 360–401 行 `doEnable(AuthUserPrincipal, String, Boolean, String resumeOnlyIfReason)` 返回 `Optional<EnableTradeTaskResponse>`（包级可见）：`resumeOnlyIfReason == null` 行为与原来一致；非空时在账户咨询锁 → `tradeTaskLock.lock` → 加载/刷新账户后复核 `task.isEnabled() && resumeOnlyIfReason.equals(task.getSuspendedReason())`，不满足返回 `Optional.empty()`；`tradeTaskLock.lock` 抛 `EntityNotFoundException` 且处于批量恢复模式时同样返回 `Optional.empty()`；其余校验失败与成功分别包装为 `Optional.of(failure(...))`（第 477 行）与 `Optional.of(success(...))`（第 546 行）。
  - 第 731–804 行 `resumeByReason`：逐笔 `doEnable(..., request.reason())`；`empty` 跳过（不计 `resumed`、不进 `failed`、不写日志）；`ok()` 计入 `resumed`，否则进 `failed`；`requireOwned` 在事务开头因交易已删除抛 `ApiException(NOT_FOUND)` 且 `findByPublicId` 为空时按跳过处理；其他异常照旧进 `failed`。更新了 `enable` / `doEnable` / `resumeByReason` 的 Javadoc。

### F-10 遗漏 · 存量导入走账户协调锁并按冻结继承暂停（4.3）

- 文件：`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java` 第 810–931 行（`importSubscription` 及 Javadoc）。
- 解析出账户之后：`accountMembershipLock.lock(account.getId())`（本事务第一把锁，此前只有普通 SELECT）→ `accountMembershipLock.refresh(account)` → 复核 `taskRepository.existsBySubscriptionId(subscriptionId)`（并发首次导入幂等，锁前快速检查保留）→ `boolean frozen = Account.STATUS_FROZEN.equals(account.getStatus())`（第 856 行）。
- 创建交易仍 `task.setEnabled(true)`；`frozen` 时追加 `task.setSuspendedReason(TradeTask.REASON_ACCOUNT_FROZEN)`；日志照旧 `EVENT_IMPORTED`，`frozen` 时追加 `TradeTaskLog.warn(..., EVENT_SUSPENDED, "账户已冻结，交易暂停（原因 ACCOUNT_FROZEN）")`（第 923 行附近）。订阅、执行模式、资金桶与金额解析未改。

### 文档同步（4.4）

- `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` 第 272 行末尾追加「入口全覆盖与候选失效（2026-12-16，第 10 轮）」段（5 个开启入口与协调方式、导入暂停语义、批量恢复锁内复核、行锁改为允许行不存在的查询及 Hibernate 只回滚原因）。
- `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` 第 116 行末尾追加「入口与候选语义（2026-12-16，第 10 轮）」段（导入暂停、列表可能等待、`resumed` 计数语义、冻结并发删除提交语义）。

### 新测试类（4.5）

- `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskImportResumeRemovalInterleaveApiTest.java`：1723 行，`@SpringBootTest @AutoConfigureMockMvc` + Testcontainers，复制第 9 轮夹具与两个 `@MockitoSpyBean`（`AccountMembershipLock`、`TradeTaskLock`），17 个用例（r10a–r10r），每个用例输出 `R10 ` 状态行。未改动任何受保护测试类（开工与收工摘要均一致：`8f7dc2082e830826` / `7b8e3e8afe203ecd` / `b3e6eb2333a85b80`）。

## 用例与必达项对应表

| 必达项 | 用例 | 覆盖顺序/要点 | 结果 |
| --- | --- | --- | --- |
| R10-1 / F-10 | `r10a_importDuringFreezeIsPausedUntilExplicitResume` | 串行（评审者场景）：冻结→首次列表导入 PAUSED/ACCOUNT_FROZEN、日志 `[IMPORTED, SUSPENDED]`、金额 1000、原桶、ACTIVE/AUTO；解冻仍暂停、新鲜信号零单/零成交/零持仓；resume 后 `resumed=1`、RUNNING、追加 RESUMED、新鲜信号出单；重复列表幂等 1 项 | PASS |
| R10-1 / F-10 | `r10b_importCommitsFirstThenFreezeSuspends` | 导入先提交、冻结等待（冻结线程停在账户咨询锁之前，主线程先 GET 列表完成导入）；放行后冻结 200、账户 FROZEN、交易 ACCOUNT_FROZEN + SUSPENDED、审计暂停 1 个；解冻未恢复零单；恢复后出单 | PASS |
| R10-1 / F-10 | `r10c_freezeCommitsFirstThenWaitingImportBecomesPaused` | 冻结先提交、导入等待后为暂停；列表 200，状态与日志同 r10a | PASS |
| R10-1 / F-10 | `r10d_importHoldsAdvisoryLockThenFreezeWaits` | 导入取得咨询锁后暂停，冻结进入咨询锁调用且至少 1 秒未返回；放行导入 RUNNING 后冻结 200 并暂停该交易 | PASS |
| R10-1 / F-10 | `r10e_concurrentFirstImportsCreateOnlyOneTask` | 两次并发首次导入都 200，订阅下只有 1 个交易、IMPORTED 日志 1 条 | PASS |
| R10-1 / F-10 | `r10f_normalAccountImportStaysRunning` | 正常账户导入 RUNNING、无暂停原因、新鲜信号出单 | PASS |
| R10-2 / F-11 | `r10g_disableAfterResumeSelectionKeepsTaskOff` | 清单选取后关闭（评审者时序）：`resumed=0`、`failed=[]`，交易保持 OFF/原因空/PAUSED/MANUAL，日志 `CREATED, ENABLED, SUSPENDED, DISABLED`（无 RESUMED/第二个 ENABLED），新鲜信号零订单 | PASS |
| R10-2 / F-11 | `r10h_resumeCommitsFirstThenDisableStillWins` | 恢复取得行锁、关闭等待（1 秒未返回 + 进入锁调用）；放行后恢复 `resumed=1`，关闭 200，终态 OFF，日志 `... RESUMED, DISABLED` | PASS |
| R10-2 / F-11 | `r10i_otherValidCandidateInSameBatchStillResumes` | 同批 A/B，恢复停在第一候选行锁，关闭另一候选后放行：`resumed=1`、`failed=[]`；被关闭者 OFF 无 RESUMED，另一候选 RUNNING 有 RESUMED | PASS |
| R10-2 / F-11 | `r10j_repeatedResumeIsIdempotent` | 第一次 `resumed=1`，第二次 `resumed=0`、`failed=[]`，RESUMED 日志 1 条 | PASS |
| R10-2 / F-11 | `r10k_userInitiatedEnableIsNotAffected` | 暂停中单笔 enable 200、RUNNING、RESUMED；关闭后再 enable 200 记 ENABLED | PASS |
| R10-2 / F-11 | `r10l_resumeWhileAccountStillFrozenIsRejected` | 冻结未解冻时恢复：`resumed=0`，`failed` 含该交易且失败项含 ACCOUNT_FROZEN，无新 ENABLED/RESUMED | PASS |
| R10-2 / F-11 | `r10m_deletedCandidateAfterSelectionIsSkipped` | 选取后 disable+delete 204，放行后 `resumed=0`、`failed=[]`、无异常、交易不存在 | PASS |
| R10-3 / F-12 | `r10n_freezeSkipsDeletedTaskAndCommits` | 冻结停在第一次行锁前，关闭 200 + 删除 204；放行后冻结 200 无异常，新事务 SQL 读回账户 FROZEN，审计不含「暂停交易」 | PASS |
| R10-3 / F-12 | `r10r_freezeSkipsDeletedAndSuspendsRemainingTask` | 账户下 A（id 小、将被删）与 B（开启且 NEW 挂单）：冻结删 A 后 200，B enabled+ACCOUNT_FROZEN、SUSPENDED 日志、挂单 CANCELLED，审计「暂停交易 1 个」 | PASS |
| R10-3 / F-12 | `r10p_deleteHoldsRowLockThenWaitingFreezeSkipsAndCommits` | 反向顺序：删除取得行锁后暂停，主线程关闭；冻结进入真实行锁调用并阻塞至少 1 秒（删除仍持锁）；放行删除 204 后冻结跳过已删除行 200 提交，账户 FROZEN | PASS |
| R10-3 / F-12 | `r10q_freezeRemovalOnOneAccountDoesNotTouchAnotherAccount` | 账户 X 的 NEW 挂单、ACTIVE 账户、开启交易不受账户 Y 的 r10n 流程影响 | PASS |

## 命令与结果

| 命令 | 退出码 | 结果 | 证据 |
| --- | --- | --- | --- |
| `python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/009/evidence/review-resume-membership.py`（改前） | 1 | `Tests run: 10, Failures: 2, Errors: 1`，与第 9 轮评审输出一致 | `r10-0-review-resume-membership-before.txt`（40 行） |
| 一次性副本诊断 `R10RollbackOnlyDiagnosticTest`（改前，5 次尝试，前 4 次为诊断类自身修正） | 0（第 5 次） | `refresh(task, PESSIMISTIC_WRITE)` → `EntityNotFoundException`，`spring=true`、`entity=true`；`tradeTaskLock.lock` 当时同实现也为 true/true | `r10-0-rollback-only-diagnostic.txt`（11 行）+ `attempt-1..4` |
| 新测试类单跑（一次性副本，2 次：第一次后只调整 r10a 打印快照与 r10g 轮询前回拨，未改生产代码） | 0 | 两次均 `Tests run: 17, Failures: 0, Errors: 0` | attempt-2 保留输出（未单独入证据，最终版见定向集合） |
| 定向 20 个测试类（14 个第 9 轮类 + 新类 + `TradeTaskBatchServiceTest`、`TradeTaskScheduleJobTest`、`TradeTaskStatusResolverTest`、`TradeTaskSharedBucketBackfillTest`、`TradeTaskQueryServiceListCacheTest`），一次性副本 `/tmp/pir-r10-test-build/focused-copy`，`mvn -o -pl tradepulse-bootstrap -Dtest=... test` | 0 | `Tests run: 241, Failures: 0, Errors: 0, Skipped: 0`，`BUILD SUCCESS`；包含 17 条 `R10 ` 状态行 | `r10-1-java-focused.txt`（46 行）、`r10-1-java-focused-console.txt`（5 行，包装脚本控制台） |
| 诊断类修复后复跑（副本 `/tmp/pir-r10-test-build/diag-after`） | 0 | `refresh` 仍 true/true；`tradeTaskLock.lock` 抛 `EntityNotFoundException` 且 `spring=false`、`entity=false` | `r10-1-rollback-only-diagnostic-after.txt`（10 行） |
| 评审者脚本（改后） | 0 | `Tests run: 10, Failures: 0, Errors: 0`；关键行 `REVIEW imported=IMPORTED account=FROZEN enabled=true pause=ACCOUNT_FROZEN mode=AUTO`、`REVIEW imported without resume status=PAUSED events=[SUSPENDED, IMPORTED] orders=[]`、`REVIEW batch=200 resumed=0 enabled=false pause=null sub=PAUSED mode=MANUAL ...`、`REVIEW freeze=200 account=FROZEN exception=null`、`REVIEW after disable and pending batch resume orders=[]` | `r10-1-review-resume-membership-after.txt`（19 行） |
| 三次反向检查（各自一次性副本 `mut-a/b/c`） | 均 mvn exit=1 | 变异 A（去掉 `accountMembershipLock.refresh(account)`）：r10c 失败（`Tests run: 17, Failures: 1`）；变异 B（去掉锁内资格复核）：r10g、r10i 失败（`Failures: 2`）；变异 C（改回 `refresh(task, PESSIMISTIC_WRITE)`）：r10n、r10p、r10q、r10r 报 `UnexpectedRollbackException`、r10m 失败（`Failures: 1, Errors: 4`） | `r10-1-mutation-check.txt`（101 行） |
| `git apply --check -R .../r10-1-diff.patch` | 0 | 通过（4 个已有文件 + 新测试类） | `r10-1-diff.patch`（1994 行） |
| 打包 `mvn -o -pl tradepulse-bootstrap -DskipTests package`（`/tmp/pir-r10-build`） | 0 | `BUILD SUCCESS`，jar 路径 `/tmp/pir-r10-build/tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar`，SHA-256 `01cdd562b893e865712f87e92974fe9a0ed24eacbbed4b60c3be6979e173ba39`；`jar tf` 含 `BOOT-INF/classes/com/tradepulse/trade/service/AccountMembershipLock.class` 与 `BOOT-INF/classes/com/tradepulse/trade/service/TradeTaskLock.class`；副本与工作区 `src/main`、`src/test` 差异 0 条 | `r10-1-jar-build.txt`（26 行） |
| 复跑第 8 轮 `review-freeze-membership.py` 与第 7 轮 `review-interleave.py` | 第 8 轮 1（既有预期：第一例开启等待冻结后得到 422，旧脚本断言 200）；第 7 轮 0 | 第 8 轮第二例 `REVIEW frozen: enabled=false pause=null` / `REVIEW unfrozen without resume: enabled=false pause=null`；第 7 轮全部通过 | `r10-1-review-regression-scripts.txt`（30 行） |
| 受保护测试类摘要（开工、收工各一次） | 0 | `8f7dc2082e830826`、`7b8e3e8afe203ecd`、`b3e6eb2333a85b80` 均未变 | 本文件与 `r10-0-diagnosis.md` |

## 已知遗留（只记录，未修，范围外）

1. `patch` / `disable` / `delete` / 单笔 `enable`（含 `enable-batch`、定时开启）在交易行已被并发删除时，`TradeTaskLock.lock` 抛出 `EntityNotFoundException`，异常未映射为 404，事务回滚且无写入（既有行为，本轮按要求不改成 404）。
2. `TradeTaskLock.lock` 的生产调用点为 6 处（派工说明写「7 个调用方」；若把 `doEnable` 的主动开启与批量恢复两种语义分别计数则为 7 行，已在 `r10-0-diagnosis.md` 表格中说明）。
3. 第 8 轮 `review-freeze-membership.py` 第一例在冻结先行后对开启返回 422（旧脚本断言 200），属第 9 轮已确认的预期行为，未修改旧脚本。
4. 诊断用例中 Spring 7 已移除 `TransactionSynchronizationManager.isCurrentTransactionRollbackOnly()`；改用事务切面管理的 `TransactionAspectSupport.currentTransactionStatus().isRollbackOnly()` 与绑定 `EntityManagerHolder` 里的 `EntityTransaction.getRollbackOnly()` 两项读数，等价覆盖原要求（前 4 次尝试保留为 `attempt-1..4`）。

## 与派工的偏离

- 无生产代码偏离。测试类中 r10a 的打印在首次运行后补记冻结态快照（原打印读取了解冻后状态，会误导证据行），r10g 在轮询前增加 `backdateEnabledLogs`（沿用第 9 轮做法确保新鲜信号晚于生效时间），两次调整只改测试类且重跑全绿。
- 新测试类单跑（attempt-1/2）与诊断用例的 Maven 原始日志全文留在 `/tmp/pir-r10-test-build/` 未入仓库证据，证据目录只保存过滤后的关键行、用例名、退出码与断言行；`r10-1-java-focused-console.txt` 为包装脚本控制台输出。
