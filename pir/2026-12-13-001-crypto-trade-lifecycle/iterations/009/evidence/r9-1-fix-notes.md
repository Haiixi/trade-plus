# R9-1 修复说明（F-10）

## 做了什么

- 新增 `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/AccountMembershipLock.java`：`@Component`，用注入的 `EntityManager` 执行 `select pg_advisory_xact_lock(:key)`（键 = 固定命名空间常量 + accountId，该键空间仅用于账户成员协调），并在 `refresh(Account)` 中调用 `entityManager.refresh(account)` 读取最新已提交状态。锁在事务结束时自动释放。
- `AccountManagementService.freeze`（335–413 行）：
  - 保留开头「已冻结则 409」检查；
  - 紧随其后 `accountMembershipLock.lock(account.getId())`，`accountMembershipLock.refresh(account)`，再次复核已冻结（并发冻结等待期间提交则 409）；
  - 再做清单查询（按 id 升序），逐个 `tradeTaskLock.lock(task)`；锁行遇到 `EntityNotFoundException` 时从清单移除该条，不让冻结失败；
  - 锁完按刷新后的 `isEnabled()` 过滤，只对仍开启的交易调用 `suspendTradesOnFreeze`；审计「暂停交易 N 个」使用实际暂停数。撤单、标记冻结逻辑不变，只处理本账户订单。
  - `suspendTradesOnFreeze` 仍按 `lockedTasks` 循环写 `suspendedReason=ACCOUNT_FROZEN` 与 `SUSPENDED` 日志。
- `TradeTaskService.doEnable`（359–377 行）：`requireOwned` 之后、`tradeTaskLock.lock(task)` 之前调用 `accountMembershipLock.lock(task.getAccountId())`；加载账户之后调用 `accountMembershipLock.refresh(account)`，使「账户冻结」检查 (375 行) 读取最新值。该处同时覆盖 `enable` 与 `resumeByReason`。
- 未给 disable、unfreeze、patch、delete、archive、计划开仓加协调锁（按方案）。
- 文档同步：`docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` §6.4（第 272 行末尾追加「账户级协调（2026-12-16，F-10）」段）、`docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md`（第 116 行末尾追加「账户级串行（2026-12-16，F-10）」句）。
- 新增测试类 `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskFreezeMembershipInterleaveApiTest.java`：7 个场景（R9a–R9g），`@MockitoSpyBean AccountMembershipLock` 与 `@MockitoSpyBean TradeTaskLock` 仅存在于本类；测试类不含任何受保护文件的改动。
- 验收补充（仅测试类）：R9a 断言冻结后 A、B 的订阅状态与执行模式一致（均为 ACTIVE / AUTO）、解冻未恢复时二者不变、恢复前 B 资金桶无持仓、显式恢复后订阅 ACTIVE 且执行模式 AUTO；R9b 在开启请求前记录订阅 PAUSED / 执行模式 MANUAL，断言 422 后与之前相同；R9d 关闭返回后记录订阅 PAUSED / 执行模式 MANUAL，断言冻结完成后不变且与 R9e 终态一致；R9e 断言终态订阅 PAUSED、执行模式 MANUAL。`R9 ` 输出行同步补充实测值。

## 为什么选咨询锁而不是账户行锁

撮合引擎在同一事务中先领取 / 更新 `orders` 行再更新 `accounts` 行（`execution_engine/db.py` 121–133 `claim_one` 对 `orders` 加 `FOR UPDATE`；172 对 `accounts` 加行锁；`apply_fill` 552/614、`apply_margin_fill` 661/742 先写 `accounts` / `positions` 再写 `orders`；`engine.py` 135/148、211/227、351/366 提交）。若冻结一开始锁 `accounts` 行再撤单（更新 `orders`），行锁顺序变为 `accounts → orders`，与撮合引擎的 `orders → accounts` 相反，会引入新的死锁。PostgreSQL 事务级咨询锁只与同键咨询锁互斥，不参与行锁顺序，因此能串行化「冻结 ↔ 开启 / 恢复」而不改变第 8 轮的「交易行优先」顺序；咨询锁在冻结 / 开启事务中都是第一把锁，之后再获取交易行锁。

## 锁顺序

- 冻结：`pg_advisory_xact_lock(namespace+accountId)` → `accounts` 普通读 + `refresh` → 清单查询 → 交易行锁（按 id 升序，`SELECT ... FOR UPDATE` + refresh）→ 撤单 `orders` 更新 / `accounts` FROZEN / `trade_tasks` 暂停列 / 日志 → 提交。
- 开启 / 恢复：咨询锁 → 交易行锁（refresh PESSIMISTIC_WRITE）→ 账户读取 + refresh → 校验 → 资金桶 / 订阅 / 执行模式 / 交易开关 / 日志 → 提交。
- 关闭：交易行锁 → 账户 / 策略普通读 → 订阅 / 执行模式 / 订单撤销 / `enabled=false, suspendedReason=null` / 日志 → 提交。
- 解冻：账户普通读 → 写 ACTIVE + 审计 → 提交（不触碰交易）。
- 计划开仓：读计划 → 反向只平仓分支（不经过守卫）→ 读账户 → 权限闸门 → 守卫内交易行锁并刷新 → enabled / suspendedReason / 信号时效校验 → 下单 → 计划 EXECUTED → 提交。

## 各场景实测值（最终一次 14 类运行，UTC 2026-12-16T03:05:23Z–03:07:01Z，副本 `/tmp/pir-r9-test-build`）

```text
R9f account1=FROZEN Xaccount=ACTIVE Xorder=NEW Xtask(enabled=true,pause=null) Xevents=[ENABLED, CREATED] account1TaskPause=ACCOUNT_FROZEN
R9a enableOk=true freezeHTTP=200 A(enabled=true,pause=ACCOUNT_FROZEN,sub=ACTIVE,mode=AUTO) B(enabled=true,pause=ACCOUNT_FROZEN,sub=ACTIVE,mode=AUTO) bEvents=[SUSPENDED, ENABLED, CREATED] unfrozenB(enabled=true,pause=ACCOUNT_FROZEN,sub=ACTIVE,mode=AUTO) beforeResumeOrders=0 beforeResumeFills=0 beforeResumePositions=0 beforeResumeSub=ACTIVE beforeResumeMode=AUTO cash=10000 resumeHTTP=200 resumeStatus=RUNNING resumedSub=ACTIVE resumedMode=AUTO afterResumeOrders=[NEW]
R9c freezeHTTP=200 enableHTTP=422 failures=[ACCOUNT_FROZEN] C(enabled=false,pause=null) cEvents=[CREATED]
R9e freezeHTTP=200 disableHTTP=200 A(enabled=false,pause=null,sub=PAUSED,mode=MANUAL) events=[DISABLED, SUSPENDED, ENABLED, CREATED]
R9d disableHTTP=200 freezeHTTP=200 A(enabled=false,pause=null,sub=PAUSED,mode=MANUAL) disabledSub=PAUSED disabledMode=MANUAL events=[DISABLED, ENABLED, CREATED] auditHasSuspendCount=false unfrozenA(enabled=false,pause=null)
R9b freezeHTTP=200 enableHTTP=422 failures=[ACCOUNT_FROZEN] beforeEnable(sub=PAUSED,mode=MANUAL) afterReject(sub=PAUSED,mode=MANUAL) B(enabled=false,pause=null) bEvents=[CREATED] unfrozenB(enabled=false,pause=null) laterEnableHTTP=200 enabledAfter=true
R9g firstHTTP=200 secondHTTP=409 secondMessageZh=账户已处于冻结状态，无需重复冻结 account=FROZEN
```

## 关键验证结论

- 14 个受影响测试类共 206 个测试全过（`BUILD SUCCESS`，exit 0，副本 `/tmp/pir-r9-test-build`）。
- 反向检查 1（去掉 `doEnable` 的协调锁）：R9b、R9c 失败（`Tests run: 7, Failures: 2`）；反向检查 2（去掉冻结锁后 `isEnabled` 过滤）：R9d 失败（`Tests run: 7, Failures: 1`）；均在 `/tmp/pir-r9-test-build` 执行。
- 评审者原脚本修复前 exit 1（`Tests run: 9, Failures: 2`），修复后 exit 1：`reviewFreezeAndDisable` 通过输出 `REVIEW frozen: enabled=false pause=null` / `REVIEW unfrozen without resume: enabled=false pause=null`；`reviewFreezeAndEnable` 按预期出现 `REVIEW switch waiting`，随后原脚本的 enableTask 200 断言因冻结先完成返回 422 失败（`Status expected:<200> but was:<422>`），脚本未改动且第一例行为已由 R9a/R9b 双线程用例覆盖。
