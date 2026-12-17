# 第 11 轮开工诊断（R11-1 / F-10）

本文件在改任何仓库源码之前写成。复现与冲突验证证据见同目录：

- `r11-0-repro-before.txt`：改动前运行 `review-late-import.py`，`Tests run: 21, Failures: 3, Errors: 0`，与 `iterations/010/evidence/review-late-import.txt` 一致。
- `r11-0-observation-probe.txt`：一次性只读副本里的观察探针，记录三例冻结前/冻结后/解冻后/首次列表前后/信号后的账户、订阅、交易与日志。
- `r11-0-subscription-writers.txt`：主代码写 `strategy_subscriptions` 的 status / execution_json 的全部位置与锁内/锁外归类。
- `r11-0-conflict-protected-r10c-attempt-1.txt`、`r11-0-conflict-protected-r10-attempt-1.txt`：在 `/tmp/pir-r11-conflict-clean` 一次性副本里仅应用方案第 1 部分（及第 1+2 部分）后运行受保护类 `TradeTaskImportResumeRemovalInterleaveApiTest` 的结果：`Tests run: 17, Failures: 1`，唯一失败为 `r10c_freezeCommitsFirstThenWaitingImportBecomesPaused:426`。

## 1. 复现结果

从仓库根执行：

```bash
python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/010/evidence/review-late-import.py
```

输出 `Tests run: 21, Failures: 3, Errors: 0`：

| 用例 | 关键输出 |
| --- | --- |
| reviewNoListAtAll | `REVIEW noList orders=[{status=NEW, trade_task_id=null, auto_executed=true}]` |
| reviewListOnlyAfterUnfreeze | `REVIEW overlap=false status=RUNNING pause=null events=[IMPORTED] mode=AUTO orders=[NEW]` |
| reviewUnfreezeDuringImport | `REVIEW overlap=true status=RUNNING pause=null events=[IMPORTED] mode=AUTO orders=[NEW]` |

其余 18 项（含 `reviewFreezeLocksBeforeDelete`、第 10 轮 r10a–r10r）全部通过。

## 2. 复现中「冻结提交时该账户下所有相关 ACTIVE 订阅、对应交易和实际暂停对象」对照表

共用输入：同一用户、同一 PAPER 账户（现金 10000、资金桶 1000）、正式 API 创建并绑定的 5m ACTIVE 存量订阅（`execution_json.mode=PAPER`、`accountPublicId` 指向该账户、账户执行模式 AUTO），测试进程尚未打开过交易列表（无交易行）。

| 场景 | 时点 | 账户 | 订阅（状态 / mode / 账户） | 交易（origin / enabled / suspendedReason / 日志） | 冻结审计 | 结果 |
| --- | --- | --- | --- | --- | --- | --- |
| reviewNoListAtAll | 冻结前 | ACTIVE | 1 条：ACTIVE / PAPER / 本账户 | 无 | — | — |
| | 冻结提交后 | FROZEN | 同上 | 无（无任何暂停对象） | 冻结账户：原因 r10冻结；撤销模拟挂单 0 笔 | 冻结只遍历 `findByAccountIdAndEnabledTrue`，无交易行即跳过 |
| | 解冻后 | ACTIVE | 同上 | 无 | — | — |
| | 信号 + 轮询后 | ACTIVE | 同上 | 无交易行 | — | 新增订单 `NEW, trade_task_id=null, auto_executed=true` |
| reviewListOnlyAfterUnfreeze | 冻结提交后 | FROZEN | 同上 | 无 | 同上（无暂停交易文案） | 同因 |
| | 解冻后首次列表 | ACTIVE | 同上 | 新增 IMPORTED：enabled=true / suspendedReason=null / 日志 `[IMPORTED]`；列表展示 `RUNNING`、`pauseReason=null` | — | 懒导入按当时（已解冻）账户状态建单 |
| | 信号 + 轮询后 | ACTIVE | 同上 | 同上 | — | 新增订单 `NEW, trade_task_id=该交易, auto_executed=true` |
| reviewUnfreezeDuringImport | 冻结 + 列表线程暂停在 `accountMembershipLock.lock` 之前 | FROZEN | 同上 | 无 | 同上 | 导入尚未开始，无任务/无暂停对象 |
| | 解冻成功后 | ACTIVE | 同上 | 无 | — | — |
| | 放行列表请求后 | ACTIVE | 同上 | 新增 IMPORTED：enabled=true / suspendedReason=null / 日志 `[IMPORTED]`；列表展示 `RUNNING` | — | 导入取锁后刷新读到已解冻账户 |
| | 信号 + 轮询后 | ACTIVE | 同上 | 同上 | — | 新增订单 `NEW, trade_task_id=该交易, auto_executed=true` |

对照结论：冻结提交时该账户下共有 1 条「正在自动运行但尚无交易行」的存量订阅；`AccountManagementService.freeze` 的待暂停集合来自 `tradeTaskRepository.findByAccountIdAndEnabledTrue(account.getId())`（`AccountManagementService.java:363-377`），该订阅不在集合内，冻结提交后没有任何持久记录保留「它曾受冻结约束」。解冻把 `accounts.status` 改回 ACTIVE（`AccountManagementService.java:455`）。三例共同根源即此。

## 3. 根因链

1. 冻结只遍历已存在的开启交易：`AccountManagementService.freeze` L362-377 查询 `findByAccountIdAndEnabledTrue`，锁行后按 `isEnabled` 过滤，再在 `suspendTradesOnFreeze`（L420-436）写 `ACCOUNT_FROZEN` 与 `SUSPENDED` 日志；无交易行的存量运行订阅未进入任何持久暂停状态。
2. 懒导入只在 `GET /api/v1/trade-tasks` 时执行：`TradeTaskController.list` → `TradeTaskService.importExistingSafely`（L794）→ `importSubscription`（L820-927）。冻结与解冻都不触发它。解冻后才首次列表时，`importSubscription` 取锁后读到 `account.status=ACTIVE`，`frozen=false`，生成 `enabled=true`、`suspendedReason=null` 的 RUNNING 交易（L894-925）。
3. 无交易行时轮询器仍可派发：`SignalPlanPoller.resolveContext`（L599-628）按 ACTIVE 订阅解析执行上下文，`tradeTaskRepository.findBySubscriptionId(subscription.getId())` 为空时 `tradeTaskId=null`（L619-624）；`dispatch`（L968-1018）先查账户冻结（此时已解冻，不命中），交易守卫只在 `plan.getTradeTaskId() != null` 时才查交易状态（L988-995），随后按 AUTO 模式调用 `planService.autoExecute`，建出 `trade_task_id=null`、`auto_executed=true` 的 NEW 订单。

## 4. 三部分方案与锁顺序分析

### 第 1 部分：冻结事务内纳入存量运行订阅

- `TradeTaskService.importRunningSubscriptionsOnFreeze(Long userId, Account account)`（`@Transactional(propagation = MANDATORY)`）遍历 `findByUserIdOrderByUpdatedAtDesc(userId)`，复用懒导入完全相同的过滤（ACTIVE、mode PAPER/LIVE、`accountPublicId` 可解析且 `findByPublicIdAndUserId` 命中、仅本账户、`!existsBySubscriptionId`），按同样的 `resolveImportAllocation` / 金额回退 / `executionModeService.resolve` / 名称 / `ORIGIN_IMPORTED` 建单，置 `enabled=true`、`suspendedReason=ACCOUNT_FROZEN`，写 `IMPORTED` 日志后追加 `SUSPENDED`（「账户已冻结，交易暂停（原因 ACCOUNT_FROZEN）」）。不取咨询锁、不 `refresh(account)`、不建桶；异常上抛使整笔冻结回滚。
- `AccountManagementService.freeze` 在 `accountMembershipLock.lock` + `refresh` + 复核冻结（L350-358）、锁既有开启交易行并按 `isEnabled` 过滤（L362-377）之后、撤单循环（L382-392）之前调用，记导入数 M。此时刷新只含新插入的 `trade_tasks` / `trade_task_logs`，`account.setStatus(FROZEN)` 尚未执行（L394），`orders` 与 `accounts` 的行锁顺序保持第 9/10 轮结论不变（撮合引擎先 orders 后 accounts；冻结仍先锁交易行，再按 orders→accounts 顺序写）。
- 审计：保留 `；暂停交易 N 个（解冻后不自动恢复）`，M>0 时追加 `；冻结时导入存量订阅 M 个`。`FreezeAccountResponse` 不变。
- 更新 `suspendTradesOnFreeze` 过时注释（旧注释称避免循环依赖；实际既有交易暂停继续直接用仓储以保持第 8 轮行锁顺序，存量导入经 `TradeTaskService`，其不依赖账户服务）。
- 锁顺序：`AccountMembershipLock` 咨询锁（事务第一把锁）→ 既有开启交易行锁（id 升序）→ 新插入 trade_tasks / trade_task_logs（无既有行争用）→ 撤单（orders）→ 账户状态更新（accounts）。既有交易行锁仍先于 orders/accounts。

### 第 2 部分：懒导入锁优先

- `importSubscription` 拆为「只读解析候选」与「取锁后建单」：先只读订阅/状态/模式/账户，再 `accountMembershipLock.lock(account.getId())` → `refresh(account)` → `existsBySubscriptionId` → 按当前账户 FROZEN 建单。
- 删除取锁前的 `existsBySubscriptionId` 快路径：修复后评审者 `reviewUnfreezeDuringImport` 在冻结时已由第 1 部分导入任务，若保留快路径，列表请求会在取锁前直接返回、评审者停在 `accountMembershipLock.lock` 前的探针不再触发；删除后，已导入订阅的列表请求仍进入账户锁，探针可触发，并在锁内看到已导入而幂等跳过，保留「解冻先完成仍暂停」的结果。
- 账户咨询锁仍是该独立事务的第一把锁；锁前只读查询不写数据。

### 第 3 部分：旧入口冻结期间拒绝置为运行

- `StrategySubscriptionService.patch` / `updateExecution` 先算出写入后的状态（status + execution_json），若为「ACTIVE 且 mode ∈ {PAPER,LIVE} 且带 accountPublicId」，对目标账户 `accountMembershipLock.lock` → `refresh(account)`，账户 FROZEN 时返回 HTTP 422 + 错误码 `ACCOUNT_FROZEN` + 中文提示（「账户已冻结，暂不能开启自动交易，请先解冻账户」）；非运行状态写入（mode=OFF、status=PAUSED）与未冻结目标照旧允许。`ExecutionConfigFactory.fromRequest` 不改。
- 写入方核对（`r11-0-subscription-writers.txt`）：主代码能写出「ACTIVE + PAPER/LIVE + accountPublicId」的入口只有 `StrategySubscriptionService.patch`、`updateExecution` 和已在账户咨询锁+交易行锁内校验冻结的 `TradeTaskService.doEnable`；其余写入方写 PAUSED/OFF 或仅同步已开启交易。

## 5. 与现有代码/受保护测试的冲突（需要主会话决定）

### 冲突 1（阻塞 R11-1）：方案第 1 部分与受保护测试 `r10c` 的 L426 断言不兼容

受保护文件 `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskImportResumeRemovalInterleaveApiTest.java`（sha256 `1e4ad1bec535828e...`）第 423-426 行：

```java
MvcResult freezeResult = freezeRequest(ctx.token(), accountPublicId);
assertThat(freezeResult.getResponse().getStatus()).isEqualTo(200);
assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");
assertThat(tradeTaskRepository.findByUserId(ctx.userId())).isEmpty();
```

该用例在冻结前用 `setUpLegacySubscription` 建了同一账户的 ACTIVE PAPER 存量订阅，并在冻结期间让列表导入线程停在 `accountMembershipLock.lock` 之前。第 10 轮写此断言时冻结不会导入订阅，因此冻结提交时交易表为空。按第 11 轮方案第 1 部分，冻结事务本身会创建该订阅的 IMPORTED 暂停交易，L426 必然读到 1 条交易并失败。

一次性副本实测（未改仓库源码，受保护文件未动）：

- `/tmp/pir-r11-conflict-clean`（仅应用第 1 部分）：`mvn -o -B -pl tradepulse-bootstrap -Dtest=TradeTaskImportResumeRemovalInterleaveApiTest#r10c_freezeCommitsFirstThenWaitingImportBecomesPaused test` → `Tests run: 1, Failures: 1`，
  `Expecting empty but was: [com.tradepulse.trade.domain.TradeTask@...] at ...:426`；
- `/tmp/pir-r11-conflict`（第 1+2 部分，全类 17 项）：`Tests run: 17, Failures: 1, Errors: 0`，唯一失败同上；另外 3 个受保护类（`TradePlanOpeningGuardApiTest` 12、`TradeTaskOpeningInterleaveApiTest` 7、`TradeTaskFreezeMembershipInterleaveApiTest` 7）全部通过（26/26），其余 16 个 r10 用例全部通过。

证据：`r11-0-conflict-protected-r10c-attempt-1.txt`、`r11-0-conflict-protected-r10-attempt-1.txt`。

方案要求「受保护文件逐字节不变且 4 个受保护类全部通过」，又要求冻结事务内建出带 IMPORTED + SUSPENDED 日志的暂停交易；两者在现有 `r10c` 断言下无法同时满足。可选处理（由主会话决定）：

- **选项 A（改受保护测试 r10c 的中间断言，改动最小）**：将 L426 改为允许冻结导入产生的 1 条暂停交易（例如断言交易数恰 1 且 `enabled=true`、`suspendedReason=ACCOUNT_FROZEN`、日志 `[IMPORTED, SUSPENDED]`），再放行列表导入线程。影响：4 个受保护文件的 sha256 将变化（当前要求逐字节不变），需评审方同意并更新受保护摘要清单；其余 16 个 r10 用例与 3 个受保护类已实测通过。新测试 r11a–r11k 与第 2、3 部分可按原方案实施。
- **选项 B（不改受保护测试，改实现为等效持久暂停，不改交易表）**：冻结时不建 `trade_tasks` 行，只在别处持久记录「该订阅受冻结暂停」（如新增表/列或标识），在导入或轮询时读取。影响：需要扩展范围外文件（迁移脚本、`SignalPlanPoller` 等）或复用 `execution_json` 标志，且会偏离方案已定的「冻结时导入并落 IMPORTED 交易」「审计 M 个」以及 r11f 要求的冻结后即可见暂停交易；工作量与回归面更大，需重新设计。
- **选项 C（先只修第 2/3 部分，第 1 部分另议）**：仅删除取锁前快路径与旧入口冻结校验无法解决无列表/解冻后列表两例（信号仍会建 `trade_task_id=null` 的 NEW 单），R11-1 仍为 FAIL，不能满足验收标准。

### 冲突 2：第 3 部分所需错误码 `ACCOUNT_FROZEN` 在 `ErrorCode` 枚举中不存在，且 `ErrorCode.java` 不在允许改动范围

`ApiException` 的 `code` 字段类型是 `com.tradepulse.web.ErrorCode` 枚举（`ApiException.java:10`），`GlobalExceptionHandler` 用 `ex.getCode().name()` 序列化错误体 `code` 字段（`GlobalExceptionHandler.java:33`）。`ErrorCode` 当前只有 `VALIDATION_ERROR`、`CONFLICT`、`RISK_LIMIT_BREACH` 等 25 个常量，没有 `ACCOUNT_FROZEN`；`ACCOUNT_FROZEN` 目前只作为 `EnableTradeTaskResponse.Failure.code` 字符串与 `TradeTask.suspendedReason` 使用。允许改动清单只含 `AccountManagementService.java`、`TradeTaskService.java`、`StrategySubscriptionService.java`、新增测试类、两份文档、`iterations/011/`，不含 `ErrorCode.java`（也不含 `StrategySubscriptionController.java` / `GlobalExceptionHandler.java`）。在不改这些文件的前提下，无法通过标准错误体返回 JSON `"code":"ACCOUNT_FROZEN"`；只能返回 `VALIDATION_ERROR` 并在 message/messageZh 文本里带 `ACCOUNT_FROZEN`，或改 `ErrorCode.java` 增加枚举常量。

可选处理（由主会话决定）：

- **选项 A**：放宽范围，在 `ErrorCode.java` 增加 `ACCOUNT_FROZEN` 枚举常量（1 行），`StrategySubscriptionService` 抛 `new ApiException(ErrorCode.ACCOUNT_FROZEN, HttpStatus.UNPROCESSABLE_ENTITY, "ACCOUNT_FROZEN").withMessageZh("账户已冻结，暂不能开启自动交易，请先解冻账户")`；响应体 `{"code":"ACCOUNT_FROZEN","message":"...","messageZh":"..."}`，与「错误码 ACCOUNT_FROZEN」一致。影响：改动范围多出 `ErrorCode.java` 一行，需同步更新允许范围与文件清单。
- **选项 B**：不扩大范围，仍用 `ErrorCode.VALIDATION_ERROR` + `HttpStatus.UNPROCESSABLE_ENTITY`，并在 `message` / `messageZh` 中写明 `ACCOUNT_FROZEN`（如 message `"ACCOUNT_FROZEN: 账户已冻结"`）；响应状态 422、文本含 ACCOUNT_FROZEN，但 JSON `code` 是 `VALIDATION_ERROR`，与方案字面「错误码 ACCOUNT_FROZEN」及 API 文档需按实际调整。

（第 3 部分本身尚未实施，因为第 1 部分阻塞导致整体方案停在该冲突处。）

## 6. 当前仓库状态

本轮未修改任何仓库源码或受保护文件；仓库内仅新增 `iterations/011/evidence/` 下的证据文件（以及本诊断）。所有实验补丁均在 `/tmp/pir-r11-conflict*` 一次性副本中执行。受保护文件 sha256 仍为：

- `TradeTaskImportResumeRemovalInterleaveApiTest.java` `1e4ad1bec535828e22bd5d1afae33c17e8d48ec37a1b45e03b3c2513f326f15f`
- `TradePlanOpeningGuardApiTest.java` `b3e6eb2333a85b800b57a57f76f989927d5028864d1081ecd79a8a25af0c7b56`
- `TradeTaskOpeningInterleaveApiTest.java` `7b8e3e8afe203ecdb6e38e8b99d8b4420d225c64ec48f538fbcf21545220d1c0`
- `TradeTaskFreezeMembershipInterleaveApiTest.java` `8f7dc2082e830826b363a881b48c22a3617907a1906a48248d0b9a777b358b4b`
