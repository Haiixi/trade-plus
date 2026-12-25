# R9-0 改动前冻结 / 开启 / 恢复 / 关闭 / 解冻 / 计划开仓的事务与加锁顺序

- 记录时间（UTC）：2026-12-16T01:06:00Z
- 基线：HEAD `be198625602b82572dfd27949afd4f08a233f338`（分支 `features/261213-trend-smc-full-chain`，工作区保留此前 39 条未提交项）
- 记录对象：改动前的当前工作区源码（第 8 轮成果，未作第 9 轮修改）
- 读取约定：`@Transactional` 方法在返回时提交；`EntityManager.refresh(..., PESSIMISTIC_WRITE)` 会同时发出 `SELECT ... FOR UPDATE` 并刷新持久化上下文中的实体。

## 1. 冻结（`AccountManagementService.freeze`）

文件：`tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java`

| 步骤 | 行号 | 说明 |
|---|---|---|
| 事务边界 | 335 | `@Transactional`，方法返回时提交 |
| 读取账户（无锁） | 338 → 662–679 | `requireOwnedAccountStrict` 按 `publicId` 查询 `accounts`，未加锁、未刷新 |
| 重复冻结检查 | 339–345 | 仅读实体当前 `status`，命中已冻结直接 409 |
| 冻结清单查询 | 349–352 | `tradeTaskRepository.findByAccountIdAndEnabledTrue(account.getId())`（普通 SELECT，无锁）后按 id 升序排序 |
| 加锁点 | 353–355 → `TradeTaskLock.lock` | 逐个交易 `entityManager.refresh(task, PESSIMISTIC_WRITE)`，即 `SELECT ... FOR UPDATE` + 刷新实体；只锁定清单中的交易行 |
| 撤单查询与写入 | 360–370 | `orderRepository.findByAccountIdAndStatus(accountId, "NEW")` 以普通 SELECT 读取，PAPER 单在持久化上下文改 `CANCELLED`，提交时 flush 写 `orders` |
| 账户写入 | 372–375 | 改 `status=FROZEN`、`frozenAt`、`frozenReason`，提交时 flush 写 `accounts` |
| 暂停交易写入 | 385 → 398–414 | `suspendTradesOnFreeze(lockedTasks, now)`：遍历锁定后的实体但**不重新检查 `isEnabled()`**；`suspendedReason` 写入并 `tradeTaskRepository.save(task)`（407），同时写 `SUSPENDED` 日志（408–410） |
| 审计与返回 | 389–390 | 写 `FREEZE` 审计；返回响应前提交 |

锁与提交顺序：先按 id 升序取 `trade_tasks` 行锁（353–355），再写 `orders`（提交时 flush）、`accounts`、`trade_tasks` 暂停列与 `trade_task_logs`；`accounts` 行在冻结事务里**没有**被先锁定（仅普通读 + 提交时 UPDATE）。

## 2. 开启与显式恢复（`TradeTaskService.doEnable`）

文件：`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java`

| 步骤 | 行号 | 说明 |
|---|---|---|
| 事务边界 | `enable` 352–356；`resumeByReason` 703–733 | `enable` 为 `@Transactional`；`resumeByReason` 对每个暂停交易用 `transactionTemplate.execute`（719–720）调用 `doEnable`，每交易独立事务 |
| 读取交易（无锁） | 361 → `TradeTaskQueryService.requireOwned` 734–745 | 按 `publicId` 普通读取 `trade_tasks` |
| 加锁点 | 364 → `TradeTaskLock.lock` | 先 `refresh(task, PESSIMISTIC_WRITE)` 锁定并刷新**本交易**行；锁顺序中先于账户读取 |
| 读取账户（无锁） | 365 | `accountRepository.findById(task.getAccountId())` 普通 SELECT，不刷新其他事务已提交状态（若持久化上下文已有旧副本则用旧副本） |
| 读取策略/风控/连接等 | 366、374、385 | 普通读 |
| 账户冻结检查 | 370–372 | 仅按上述账户实体当前 `status` 判断，命中返回 `ACCOUNT_FROZEN` 失败项（422 响应体） |
| 写入 | 453–467 资金桶；477–482 订阅；491–500 执行模式；503–506 交易开关；507–510 日志 | 全部在返回后提交 |

锁与提交顺序：本交易行锁（364）→ 账户状态读（365，无锁）→ 下单前的其余读取 → 写资金桶 / 订阅 / 执行模式 / 交易 / 日志 → 提交。开启与恢复共用同一 `doEnable`。

## 3. 关闭（`TradeTaskService.disable`）

文件：同上

| 步骤 | 行号 | 说明 |
|---|---|---|
| 事务边界 | 519–520 | `@Transactional` |
| 读取交易（无锁） | 522 → `requireOwned` | 普通读取 |
| 加锁点 | 524 → `TradeTaskLock.lock` | 先锁定并刷新本交易行 |
| 读取账户/策略 | 525–526 | 普通读取（不检查账户状态） |
| 写入 | 548–554 订阅复位；557–558 执行模式复位 MANUAL；565–582 撤销本交易 / 同归因 NEW 模拟挂单；584–586 `enabled=false`、`suspendedReason=null`；591–609 可选平仓；611–614 DISABLED 日志 | 提交时 flush 写 `trade_tasks`、`orders` 等 |

锁与提交顺序：本交易行锁（524）→ 读取账户/策略 → 写订阅 / 执行模式 / 订单 / 交易 / 日志 → 提交。

## 4. 解冻（`AccountManagementService.unfreeze`）

| 步骤 | 行号 | 说明 |
|---|---|---|
| 事务边界 | 417 | `@Transactional` |
| 读取账户（无锁） | 419 → 662–679 | 普通读取，不锁行 |
| 校验 | 420–432 | 未冻结 409；实盘连接 ACTIVE 校验 |
| 写入 | 433–437 | `status=ACTIVE`、清空冻结字段、写 UNFREEZE 审计；提交时 flush |

锁与提交顺序：无行锁，仅普通读账户 → 写 `accounts` 与审计 → 提交。解冻不触碰任何交易，交易保持 `enabled=true` + `suspendedReason=ACCOUNT_FROZEN`，须用户显式恢复（调用 `doEnable`）。

## 5. 计划开仓 / 自动执行路径

### 5.1 执行守卫（`PositionPlanService.execute` / `autoExecute` → `TradePlanOpeningGuard`）

文件：`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java`、`.../TradePlanOpeningGuard.java`

| 步骤 | 行号 | 说明 |
|---|---|---|
| 事务边界 | `execute` 208；`autoExecute(Long, String)` 524–526；`autoExecute(AuthUserPrincipal, String)` 549 | `@Transactional` |
| 读取计划（无锁） | `doExecute` 219；`autoExecute` 551 | 普通读取 |
| 账户状态读取点 | `doExecute` 275；`autoExecute` 560 | `accountRepository.findById` 普通读；**不检查冻结状态**（冻结由下单闸门与守卫间接拦截） |
| 交易行锁点 | `doExecute` 282 / `autoExecute` 655 → `openingBlockReason` 36–75 | 先 `tradeTaskRepository.findById(plan.getTradeTaskId())`（40）普通读，再 `tradeTaskLock.lock(task)`（47）锁定并刷新交易行；随后检查 `isEnabled()`（51）、`suspendedReason`（54）、信号时效（62–72） |
| 下单与写入 | `doExecute` 298–319 `paperService.createOrder`（在 `PaperService.doCreateOrder` 367–376 读账户、455–462 调 `FrozenAccountOrderOpeningGate` 38–40 读账户状态、543 保存订单）；`doExecute` 342–344 计划置 EXECUTED；`autoExecute` 660–664 计划先置 APPROVED（在守卫之后）；提交时 flush | 顺序：取计划 → 反向只平仓分支（264–269，**不经过守卫**，直接建平仓单）→ 读账户 → 权限闸门 → 守卫锁交易行（再校验 enabled / suspendedReason / 生效时间）→ 创建订单 → 更新计划 → 提交 |

### 5.2 信号派发（`SignalPlanPoller.pollOnce` → `dispatch`）

文件：`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java`

| 步骤 | 行号 | 说明 |
|---|---|---|
| 轮询入口 | 172–199 | 游标查询、信号批处理；`handleSignal`（244）按信号建计划（`transactionTemplate` 345–347） |
| 账户状态读取点 | `dispatch` 981–986 | `accountRepository.findById(created.accountId())`，若 `FROZEN` 则写说明并记影子后返回（不自动执行），无锁 |
| 交易状态读取点 | `dispatch` 989–996 | `tradeTaskRepository.findById(plan.getTradeTaskId())`，未开启或有暂停原因则跳过，无锁 |
| 自动执行调用 | 1010 `markAutoAttempted`（独立事务）→ 1012 `planService.autoExecute(...)`（新事务，内部在 655 走守卫并锁交易行） | 交易行锁在 `autoExecute` 的守卫处获得，锁顺序同 5.1 |
| 直接下单闸门 | `PaperService.doCreateOrder` 455–462 → `FrozenAccountOrderOpeningGate.blockReason` 38–40 | 普通读账户状态，无锁；命中冻结且非减仓抛 422 |

## 6. 撮合引擎的锁 / 写入顺序依据

文件：`runtime/python/tradepulse_runtime/execution_engine/db.py`、`.../engine.py`

- `db.claim_one`（118–139）：`SELECT o.id FROM orders o ... FOR UPDATE SKIP LOCKED`（121–133），**先锁 orders 行**；`claim_public_id`（142–160）同样 `SELECT ... FROM orders ... FOR UPDATE`（145–155）。
- `db.load_account_position`（163–199）：在持有所领取订单行锁的同时执行 `SELECT cash FROM accounts WHERE id = %s FOR UPDATE`（172），**再锁 accounts 行**（`load_margin_position` 同理，214–216）。
- `db.apply_fill`（535–630）与 `db.apply_margin_fill`（633–767）在同一个事务里落账：`UPDATE accounts ...`（552 / 661）→ `UPDATE positions ...`（559 / 578 / 667）→ `UPDATE orders SET status='FILLED' ...`（612–623 / 740–760）→ `INSERT INTO fills`（624–630 / 761–767）；`engine.py` 在 `_execute_spot_paper_fill`（102–156）与 `_execute_margin_paper_fill`（159–238）调用后 `conn.commit()`（148 / 227）。在 `db.py` 512–531 还有 `set_order_margin`（512–518）与 `mark_submitted`（521–532）先 `UPDATE orders`，随后才在 552 / 661 写 `accounts`。
- 因此撮合事务的行锁顺序是「先 `orders` 行、后 `accounts` 行」（领取订单时先 `orders FOR UPDATE`，落账时先 `UPDATE accounts` 再 `UPDATE orders` 仍在已持有 orders 行锁之内；`UPDATE accounts` 会取得 accounts 行锁）。这正是不能把冻结改成「先锁 accounts 行、再撤单更新 orders」的原因：那会形成 `accounts → orders`，与撮合引擎的 `orders → accounts` 相反，引入死锁。
- 冻结事务当前先把 `trade_tasks` 行（353–355）作为第一把行锁，再撤单写 `orders`、写 `accounts`；计划开仓事务在守卫处锁 `trade_tasks` 行。因此第 8 轮保持的「交易行优先」顺序也不能被「账户行优先」替换；第 9 轮因此采用 PostgreSQL 事务级咨询锁做账户级协调，不改变任何行锁顺序。

（补充：`liquidation.py` 130 → 160 → 190 在锁定 accounts/position 后插入强平订单并调用 `apply_margin_fill`；这也是不在冻结里改锁 accounts 行的另一依据。）

## 7. 两类交错出错点

1. **冻结清单查询后开启 B**：冻结事务在 338 读账户背后、349–352 做普通 SELECT 清单；此时另一事务在 `doEnable` 364 锁 B 的交易行（B 不在冻结清单中），365 读账户仍为 ACTIVE，随后把 B 置 `enabled=true` 并提交。冻结继续执行 353–355（仅锁清单）、372–375 写账户 FROZEN、385→401–412 只暂停清单中的任务。B 既未被锁也未被暂停，冻结提交后 B 仍 `enabled=true, suspendedReason=null`；解冻后（不自动恢复）B 依然处于运行状态，新鲜信号即可建出 NEW 订单。新建交易（create + enable）同理：新建的交易行不在旧清单中。
2. **冻结清单查询后关闭 A**：冻结在 349–352 查到 A 为 enabled=true，到 353–355 准备锁 A 时，关闭事务先在 524 取得 A 的行锁，584–586 置 `enabled=false, suspendedReason=null` 并提交；冻结随后在 353–355 锁定 A 并从数据库刷新到 `enabled=false`，但 398–414 的 `suspendTradesOnFreeze` 不检查 `isEnabled()`，仍写入 `suspendedReason=ACCOUNT_FROZEN` 和 SUSPENDED 日志。解冻后 A 仍关闭但残留暂停原因，且冻结审计「暂停交易 N 个」会把已关闭的 A 计入。
