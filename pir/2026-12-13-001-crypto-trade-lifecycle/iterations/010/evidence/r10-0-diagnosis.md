# 第 10 轮开工诊断（R10-1 / R10-2 / R10-3）

本文件在改任何源码之前写成。复现代码与输出见同目录：

- `r10-0-review-resume-membership-before.txt`：改前运行评审者脚本（退出码 1，`Tests run: 10, Failures: 2, Errors: 1`）。
- `r10-0-hibernate-javap.txt`：Hibernate 7.4.1 字节码存证（`ExceptionConverterImpl`、`AbstractSharedSessionContract.markForRollbackOnly`、`SessionImpl.fireRefresh` / `convertIfJpaBootstrap`、`DefaultRefreshEventListener`、`PostgreSQLDialect.getForUpdateString`）。
- `r10-0-rollback-only-diagnostic.txt`（及 `attempt-1..4`）：一次性副本里的诊断用例；修复前 `refresh(task, PESSIMISTIC_WRITE)` 抛 `EntityNotFoundException` 后 `springTransactionRollbackOnly=true`、`entityTransactionRollbackOnly=true`。
- `r10-0-enable-entries-grep.txt`：入口与锁调用点的 grep 原始输出。

## 1. 进入开启状态的入口清单（5 个）

写入 `enabled=true` 的主代码只有两处：`TradeTaskService.java` 第 509 行（`doEnable`）与第 844 行（`importSubscription`）。grep（`r10-0-enable-entries-grep.txt`）显示：

| # | 入口 | 到达方式 | 事务与协调 | 改前问题 |
| --- | --- | --- | --- | --- |
| 1 | `POST /api/v1/trade-tasks/{id}/enable` | `TradeTaskController.enable` 197 → `TradeTaskService.enable` → `doEnable` | `@Transactional`；账户咨询锁 → 交易行锁 → 刷新账户 | 正常（R9-1 已覆盖） |
| 2 | `POST /api/v1/trade-tasks/enable-batch` | `TradeTaskBatchService.enableBatch` 76 → `enable` → `doEnable`（类明确不做事务，逐条独立事务） | 同 1，逐条事务 | 正常 |
| 3 | 定时开启 | `TradeTaskScheduleJob.autoStart` 86 → `enable` → `doEnable`（无 `@Transactional`，依赖 `enable` 的代理事务） | 同 1 | 正常 |
| 4 | `POST /api/v1/trade-tasks/resume-by-reason` | `TradeTaskController.resumeByReason` 245 → `TradeTaskService.resumeByReason` → `transactionTemplate.execute(... doEnable ...)` | 逐笔事务；账户咨询锁 → 交易行锁 | F-11：候选清单在逐笔事务之前选取，锁内没有复核资格 |
| 5 | `GET /api/v1/trade-tasks`（存量懒迁移） | `TradeTaskController.list` 93 → `importExistingSafely` → `transactionTemplate.execute(... importSubscription ...)` | 逐条独立事务；改前**没有**账户咨询锁、**没有**刷新账户、**没有**检查冻结 | F-10 遗漏：冻结期间导入直接 RUNNING |

`importSubscription` 的 Javadoc 原先把导入描述为幂等迁移，没有把它当作「进入开启状态」的入口；本轮补齐账户协调锁并按账户冻结状态继承 `suspendedReason=ACCOUNT_FROZEN`。

## 2. 三个问题逐项分析（选取 / 锁前 / 锁后 / 提交 / 独立读回）

### R10-1 · F-10 · 冻结期间首次导入绕过显式恢复

- **选取**：`GET /api/v1/trade-tasks` 的 `list` 只做普通查询；`importExistingSafely` 遍历当前用户全部订阅，逐条开独立事务。冻结线程选取的是 `findByAccountIdAndEnabledTrue`，导入产生的交易在冻结提交前/后都可能不在清单里。
- **锁前**：`importSubscription` 在锁前只做 `existsBySubscriptionId`、订阅读取、`execution_json` 解析、账户读取（全部普通 SELECT），没有取任何锁，也没有检查账户状态。
- **锁后**：原实现直接解析金额 / 桶 / 执行模式并 `task.setEnabled(true)`，既不刷新账户，也不写 `suspendedReason`；`importSubscription` 不取账户咨询锁，因此与同账户的冻结、开启、恢复都不串行。
- **提交**：冻结已提交时导入直接落 `enabled=true, suspended_reason=null`；提交后独立读回 `account.status=FROZEN`、`task.enabled=true`、`pause=null`，状态推导器因为 `enabled` 且账户冻结显示 PAUSED / ACCOUNT_FROZEN，但 `suspendedReason` 为空；解冻后立刻变 RUNNING，未要求显式恢复。
- **独立读回**（`r10-0-review-resume-membership-before.txt` 第 12–13 行）：`REVIEW imported=IMPORTED account=FROZEN enabled=true pause=null mode=AUTO`，解冻未恢复后 `status=RUNNING events=[IMPORTED] orders=[NEW]`。违反「冻结后必须显式恢复、恢复前零新单」。
- **修复位置**：`importSubscription` 在解析账户后、写任何数据前取 `accountMembershipLock.lock(account.getId())`，`refresh(account)` 读到最新已提交状态，再复核 `existsBySubscriptionId`，按账户冻结状态写 `ACCOUNT_FROZEN` 与 `SUSPENDED` 日志；锁前快速检查保留。

### R10-2 · F-11 · 过期的批量恢复清单重新开启已关闭交易

- **选取**：`resumeByReason` 在逐笔事务**之前**查询 `findByAccountIdAndEnabledTrue` 并按 `suspendedReason == ACCOUNT_FROZEN` 过滤，得到候选列表 `suspended`；此后到逐笔事务之间没有任何锁保护。
- **锁前**：候选清单可能已过期：另一请求可以在这段时间 `disable` 交易（`enabled=false, suspended_reason=null`，订阅 PAUSED、模式 MANUAL），或已删除交易，或已完成一次恢复。
- **锁后**：`doEnable` 取账户咨询锁与交易行锁后 `entityManager.refresh(task)` 已把实体刷新为最新状态（关闭后 `isEnabled()==false`、`suspendedReason==null`），但代码没有查看这两个字段，直接进入通用开启逻辑，重新写订阅 ACTIVE、执行模式 AUTO、`enabled=true`、写 `ENABLED` 日志。
- **提交**：恢复事务正常提交，把已关闭交易重新打开；关闭事务已先提交并写入 DISABLED 日志，恢复后追加 ENABLED 日志。
- **独立读回**（`r10-0-review-resume-membership-before.txt` 第 17–19 行）：`REVIEW delete=false disable=200 enabled=false pause=null sub=PAUSED mode=MANUAL`，随后 `REVIEW batch=200 resumed=1 enabled=true pause=null sub=ACTIVE mode=AUTO logs=[ENABLED, DISABLED, SUSPENDED, ENABLED, CREATED]`（时间倒序，最新是第二个 ENABLED），再送新鲜信号 `orders=[NEW]`。
- **修复位置**：`doEnable` 增加 `resumeOnlyIfReason` 参数；批量恢复传 `request.reason()`，在行锁并刷新账户后复核 `task.isEnabled() && reason.equals(task.getSuspendedReason())`，不满足返回 `Optional.empty()`（跳过，不计成功、不记失败、不写日志）；行锁时行已不存在也返回 `Optional.empty()`。用户主动开启（单笔 enable / enable-batch / 定时开启）传 `null`，行为不变。

### R10-3 · F-12 · 冻结选中交易后并发删除导致整笔冻结回滚

- **选取**：`AccountManagementService.freeze` 取账户咨询锁、刷新账户后，查询 `findByAccountIdAndEnabledTrue` 得到按 id 升序的清单 `lockedTasks` 候选。
- **锁前**：并发 `disable`（200）与 `delete`（204）可以在冻结线程与候选行之间完成；删除在 `delete` 的事务里持有交易行锁并删除 `trade_tasks` 行（`trade_task_logs` 级联删除）。
- **锁后**：冻结线程对候选逐个 `tradeTaskLock.lock(task)`，原实现是 `entityManager.refresh(task, LockModeType.PESSIMISTIC_WRITE)`。行已被删除时，`DefaultRefreshEventListener.refresh` 经 `UnresolvableObjectException.throwIfNull` 抛出 `UnresolvableObjectException`；`SessionImpl.fireRefresh` 捕获后交给 `convertIfJpaBootstrap` → `ExceptionConverterImpl.convert(HibernateException, LockOptions)` 的 `UnresolvableObjectException` 分支构造 `EntityNotFoundException` 并调用 `rollbackIfNecessary`；`EntityNotFoundException` 不属于 `isNonRollbackException` 白名单，于是 `session.markForRollbackOnly()` 被调用（`AbstractSharedSessionContract.markForRollbackOnly` → `Transaction.markRollbackOnly`）。旧实现在 `freeze` 的 `catch (jakarta.persistence.EntityNotFoundException)` 里跳过了这一行，但事务已经被标记只能回滚。
- **提交**：冻结事务的其余写入（账户 FROZEN、撤单、暂停其他交易、审计）执行完后，Spring 提交时 `JpaTransactionManager.JpaTransactionObject.isRollbackOnly()` 读到 `EntityManager.getTransaction().getRollbackOnly()==true`，抛 `UnexpectedRollbackException: Transaction silently rolled back because it has been marked as rollback-only`，整笔冻结回滚。
- **独立读回**（`r10-0-review-resume-membership-before.txt` 第 6–10 行）：`REVIEW delete=204` 后 `REVIEW delete=true account=ACTIVE`，随后 `UnexpectedRollbackException`；新事务读回账户仍 ACTIVE。诊断用例（`r10-0-rollback-only-diagnostic.txt`）进一步确认：行删除后 `refresh(task, PESSIMISTIC_WRITE)` 抛 `EntityNotFoundException` 时 `springTransactionRollbackOnly=true` / `entityTransactionRollbackOnly=true`。
- **修复位置**：`TradeTaskLock.lock(task)` 改为原生 `select id from trade_tasks where id = :id for no key update`（与 Hibernate `PostgreSQLDialect.getForUpdateString()` 返回的 `for no key update` 同强度），结果为空时由本类直接 `throw new EntityNotFoundException(...)`（不经过 Hibernate 异常转换，不标记 rollback-only）；行存在时再 `entityManager.refresh(task)` 刷新为最新已提交状态（已持有行锁，事务结束前行不会消失）。`freeze` 现有的 catch、`TradePlanOpeningGuard` 现有的 catch 保持不变。

## 3. `TradeTaskLock.lock` 调用方与行消失时的提交结果

grep 结果见 `r10-0-enable-entries-grep.txt`：生产代码共 **6 处调用点**（派工说明写「7 个调用方」；逐文件 grep 未找到第 7 处，可能把 `doEnable` 的多个入口拆开计数或以 `enable`/`enable-batch`/定时开启分别计数；此处按实际调用点列表，不扩大范围）。

| 调用方（文件:行） | 是否捕获 `EntityNotFoundException` | 事务是否回滚 | 行消失时的对外表现 | 本轮是否改动 |
| --- | --- | --- | --- | --- |
| `TradeTaskService.patch` :192 | 否 | 是（异常上抛触发 `@Transactional` 回滚） | 未映射运行时异常（既有行为，通常 500），无任何写入 | 否（遗留，记录） |
| `TradeTaskService.doEnable` :367（单笔 `enable`、`enable-batch`、定时开启，`resumeOnlyIfReason == null`） | 否 | 是 | 异常上抛，无写入 | 仅传 `null` 参数与返回 `Optional`，行为不变（遗留，记录） |
| `TradeTaskService.doEnable` :367（`resumeByReason`，`resumeOnlyIfReason != null`） | 是（捕获后返回 `Optional.empty()`） | 否（空事务提交） | 候选跳过：不计 `resumed`、不进 `failed`、不写日志 | 是（R10-2） |
| `TradeTaskService.disable` :529 | 否 | 是 | 异常上抛，无写入（既有行为，通常 500） | 否（遗留，记录） |
| `TradeTaskService.delete` :658 | 否 | 是 | 异常上抛，无写入（既有行为，通常 500） | 否（遗留，记录） |
| `TradePlanOpeningGuard.openingBlockReason` :47 | 是（返回 `Optional.of("关联交易不存在，未执行计划")`） | 否（修复后异常不再标 rollback-only；调用方继续按 409 返回并让独立事务写 execution_note） | 409 `CONFLICT`「关联交易不存在，未执行计划」 | 否（catch 保持） |
| `AccountManagementService.freeze` :368 | 是（从待处理清单移除并跳过） | 否（修复后不再标 rollback-only） | 冻结正常提交，跳过已删除项，对其余开启交易继续暂停与撤单 | 否（catch 保持，F-12 由 `TradeTaskLock` 修复） |

注：表中 7 行是因为 `doEnable` 的两种语义分行列出，对应代码调用点仍为 6 处。

## 4. 本轮改前受保护测试类摘要核对

- `TradeTaskFreezeMembershipInterleaveApiTest.java`：`8f7dc2082e830826`（完整 SHA-256 前 16 位一致）
- `TradeTaskOpeningInterleaveApiTest.java`：`7b8e3e8afe203ecd`
- `TradePlanOpeningGuardApiTest.java`：`b3e6eb2333a85b80`

改前快照位于 `/tmp/pir-r10-test-build/before/`（4 个待改文件）。
