# R8-0 修复前事务顺序记录（仅代码阅读）

基线：仓库 `/root/workspace/projects/trade-pulse`，HEAD `be198625602b82572dfd27949afd4f08a233f338`，当前工作树。以下行号均为当前工作树中的实际行号。

## 一、手动计划执行事务：`PositionPlanService.execute` → `doExecute`

1. 事务入口：`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java:208-211`，`@Transactional` 标注在 `public PlanViews.Plan execute(...)` 上，方法体直接调用 `doExecute(..., false)`（第 210 行）。事务提交边界是 `execute` 的代理方法返回时；`doExecute` 是同类私有方法，不产生新的 Spring 事务边界。
2. 读计划并校验状态/过期：`doExecute` 第 219 行 `require(principal.getUserId(), publicId)` 通过 `planRepository.findByPublicIdAndUserId`（第 1004-1008 行）读取 `PositionPlan`；第 220-227 行校验状态与过期（过期分支走独立事务 `planReconciler.expireImmediately`，第 225 行）。第 228 行消费预检令牌，第 233-246 行校验令牌与计划参数，第 247-254 行读取风控状态并校验计划结论。
3. 反向持仓只平仓分支：第 259-269 行先按资金桶查反向持仓（`positionOfBucket`，第 450-464 行）；若存在则直接进入 `executeReverseSignalCloseOnly`（第 361-416 行），不经过开仓守卫。开新仓路径继续向下。
4. 读账户并做权限校验：第 275-279 行 `accountRepository.findById`（第 275 行）与 `ensurePermissionAllows(plan)`（第 279 行）。
5. 守卫读取交易任务：第 282 行 `openingGuard.openingBlockReason(plan)` 调用 `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/TradePlanOpeningGuard.java:33-65`。其中：
   - 第 37 行 `tradeTaskRepository.findById(plan.getTradeTaskId())` 读取 `TradeTask`；
   - 第 41 行判断 `task.isEnabled()`；
   - 第 44-51 行判断 `task.getSuspendedReason()`；
   - 第 52-63 行按信号与交易生效时间判断（第 56 行 `tradeTaskLogRepository.findLatestEnabledAt`）。
   该读取为普通仓储查询，未加锁（见第三节）。若返回非空，第 285 行用独立事务（REQUIRES_NEW，`PositionPlanReconciler.java:211-212`）写 `executionNote` 后抛出 409（第 286 行），外层事务回滚。
6. 下单：第 298-319 行调用 `paperService.createOrder(principal, new CreateOrderRequest(...), ...)`。`PaperService` 的重载方法（`tradepulse-bootstrap/src/main/java/com/tradepulse/paper/service/PaperService.java:342-354`）标注 `@Transactional`（第 341 行），默认传播级别 REQUIRED，加入 `execute` 已开启的同一事务，不单独提交。其内部 `doCreateOrder`（第 356 行起）依次执行：客户单号幂等查询（第 389-400 行）、标的与账户校验（第 402-419 行）、请求参数解析与意向解析（第 421-453 行）、熔断/冷静期闸门（第 455-468 行）、限额矩阵评估（第 481-503 行）；随后在第 513-542 行构造 `Order`（状态 `NEW`），在第 543 行执行 `orderRepository.save(order)`，第 544 行发布订单创建通知，第 545 行返回。
7. 订单归因与计划置 EXECUTED：回到 `PositionPlanService.doExecute`，第 320 行按 `publicId` 重新查询订单；第 322-331 行检查幂等返回的既有订单是否已撤销/被拒（是则用独立事务 `rejectImmediately` 写说明并抛 409）；第 333-341 行回写资金桶与 `tradeTaskId` 并 `orderRepository.save(persistedOrder)`；第 342 行设置 `orderPublicId`，第 343 行 `plan.moveTo(PositionPlan.Status.EXECUTED)`，第 344 行 `planRepository.save(plan)`；第 346 行 `tagPosition`（第 698-730 行，第 729 行 `positionTagRepository.save(tag)`）。
8. 提交：`doExecute` 返回后 `execute`（第 208 行事务代理）结束，事务在此提交。上述所有 `save` 与脏检查产生的 SQL 均在该提交点落库并释放连接。

## 二、交易关闭事务：`TradeTaskService.disable`

1. 事务入口：`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java:512-513`，`@Transactional` 标注在 `public TradeTaskView disable(AuthUserPrincipal principal, String publicId, boolean closePositions)` 上；提交边界为 `disable` 返回时（第 606 行返回视图，事务代理随后提交）。
2. 读交易任务：第 515 行 `queryService.requireOwned(userId, publicId)`，实现在 `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskQueryService.java:733-745`：第 738 行 `taskRepository.findByPublicId(publicId)` 普通查询（该方法的 `@Transactional(readOnly = true)` 在第 733 行，默认 REQUIRED，加入 `disable` 的读写事务），未加锁。后续第 516-517 行读账户与策略。
3. 查询本交易持仓并校验平仓价格：第 521-526 行按账户×标的读出持仓并在内存过滤资金桶与数量，第 527-537 行决定是否同时平仓并校验最新收盘价。
4. 复位订阅与执行模式：第 539-544 行读订阅、复位执行 JSON、置 PAUSED 并 `subscriptionRepository.save(subscription)`（第 544 行）；第 548-549 行 `executionModeService.upsert(...)` 复位执行模式。
5. 查询并撤销未成交 NEW 订单：第 556-562 行按 `findByTradeTaskIdAndStatusAndMode(task.getId(), "NEW", "PAPER")` 查询该交易名下 NEW 模拟挂单，逐笔 `setStatus("CANCELLED")` 并 `orderRepository.save(order)`（第 560 行）；第 563-573 行再按 `findByAccountIdAndStatus(account.getId(), "NEW")` 查询账户下全部 NEW 订单，对 `tradeTaskId == null` 且模式/策略/标的匹配的存量模拟单同样置 CANCELLED 并保存（第 570 行）。此时若计划执行事务尚未插入订单，这里查不到该订单（`orders=0`）。
6. 修改交易状态：第 575 行 `task.setEnabled(false)`、第 576 行 `task.setSuspendedReason(null)`、第 577 行 `task.touch()`。这里只修改由第 515 行加载的受管实体内存状态，没有显式调用 `save`/`flush`；`enabled=false` 的 UPDATE 语句在 Hibernate flush 时（本事务提交前，实际通常在提交时的 flush 阶段）才到达数据库。
7. 同时平仓（可选）：第 581-600 行若 `willClosePosition` 为真，逐笔调用 `paperPositionService.closePosition`（第 589 行）并回写平仓单的 `tradeTaskId`（第 594-597 行）。
8. 写关闭日志并返回：第 602-605 行 `logRepository.save(TradeTaskLog.of(..., EVENT_DISABLED, ...))`；第 606 行返回视图；`disable` 事务代理提交，此前第 575-577 行的 `enabled` 变更与第 560/570 行的订单状态在同一事务中落库。

## 三、账户冻结事务：`AccountManagementService.freeze` 与 `suspendTradesOnFreeze`

1. 事务入口：`tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java:334-336`，`@Transactional` 标注在 `public FreezeAccountResponse freeze(...)` 上；提交边界为 `freeze` 返回时（第 379 行返回，事务代理随后提交）。
2. 读账户并校验状态：第 337 行 `requireOwnedAccountStrict(principal, publicId)`（实现见第 651-655 行 `accountRepository.findByPublicId(id)`）；第 338-344 行已冻结则抛 409。
3. 先撤销未成交模拟挂单：第 345 行确定是否撤单（默认 true），第 349-359 行按 `orderRepository.findByAccountIdAndStatus(account.getId(), "NEW")` 查询账户下 NEW 订单；PAPER 订单在第 352 行置 `CANCELLED` 并更新 `updatedAt`（未显式调用 `save`，依赖脏检查 flush），LIVE 订单只计数（第 356 行）。注意这一步发生在暂停交易之前。
4. 修改账户状态：第 360-364 行规范化原因并设置账户 `status=FROZEN`、`frozenAt`、`frozenReason`、`updatedAt`（由第 337 行加载的受管实体脏检查，未显式 `save`）。
5. 再暂停交易：第 374 行调用 `suspendTradesOnFreeze(account, now)`。该方法在第 387-403 行：第 390 行 `tradeTaskRepository.findByAccountIdAndEnabledTrue(account.getId())` 查询该账户下开启中的交易；第 391-393 行跳过已为 `ACCOUNT_FROZEN` 的；第 394-396 行 `task.setSuspendedReason("ACCOUNT_FROZEN")`、更新 `updatedAt` 并 `tradeTaskRepository.save(task)`；第 397-399 行保存 `TradeTaskLog`（`EVENT_SUSPENDED`）。顺序明确为：先查询并取消 NEW 订单（第 349-359 行），后标记交易暂停（第 374 行调用、第 394-399 行写入）。
6. 审计与返回：第 378 行 `auditService.record(...)`；第 379 行返回响应，事务代理提交，上述账户状态、挂单状态、交易暂停原因与日志一并落库。

## 四、`trade_tasks` 行锁与交错窗口

- 锁检查：在 `tradepulse-bootstrap/src/main/java` 全目录检索 `@Lock`、`PESSIMISTIC`、`for update`/`FOR UPDATE`、`LockModeType`、`@Version`，均无匹配。`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/domain/TradeTask.java:24-170` 实体类没有 `@Version` 字段；`TradeTaskRepository` 仅继承 `JpaRepository` 并声明普通查询方法，无 `@Lock`。`PositionPlan`、`Order`、`Account` 实体类中也未见 `@Version`。因此，上述三个事务在读取或更新 `trade_tasks` 时都没有获取数据库行锁（`SELECT ... FOR UPDATE` 或乐观锁版本检查）；`application.yml` 中检索 `isolation` 无配置，使用默认隔离级别，但具体数据库默认隔离级别未从代码确认。
- 交错窗口：`PositionPlanService.doExecute` 在第 282 行调用 `TradePlanOpeningGuard.openingBlockReason`，守卫在第 37 行通过普通 `findById` 读到 `TradeTask`（此时 `enabled=true`、`suspendedReason=null`）并返回空（放行）。此后、到同事务内 `PaperService.doCreateOrder` 在第 543 行 `orderRepository.save(order)` 并在 `execute` 返回时提交之前，存在时间窗口：并发的 `TradeTaskService.disable` 事务（第 512 行）可在第 515 行读取同一 `TradeTask`，在第 556/563 行查询 NEW 订单（此时计划订单尚未插入，查不到，`orders=0`），在第 575 行置 `enabled=false`，并于第 606 行返回时提交。账户冻结事务 `freeze` 同理：在第 350 行查询 NEW 订单时看不到尚未插入的计划订单，随后在第 374/394-399 行暂停交易并提交。计划执行事务恢复后继续执行第 298-344 行，此时它不再重新读取 `trade_tasks` 的 `enabled`/`suspendedReason`，仍向 `orders` 插入一笔 `NEW` 订单并把计划置为 `EXECUTED`，最终提交；提交时交易已是 `enabled=false`，但新订单仍为 `NEW`。由于三个事务均未对 `trade_tasks` 行加锁，也不存在版本冲突检测，两个事务都能成功提交。
- 第 1 步复现脚本捕获到的窗口证据（`r8-0-review-interleave-before.txt` 第 7-8 行）：

```
REVIEW disabled before insert enabled=false orders=0
REVIEW execute HTTP=200 final enabled=false orders=[NEW]
```

以上结论仅来自当前工作树代码阅读；未从代码确认的事项：数据库服务端实际默认隔离级别、以及并发测试中锁等待的具体时序（脚本观察到的结果已如实记录在证据文件中）。
