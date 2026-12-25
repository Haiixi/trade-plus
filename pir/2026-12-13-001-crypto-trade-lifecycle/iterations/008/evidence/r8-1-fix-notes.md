# R8-1 修复记录（F-07：计划开仓与交易关闭 / 开启 / 账户冻结串行化）

仓库 `/root/workspace/projects/trade-pulse`，分支 `features/261213-trend-smc-full-chain`，HEAD `be198625602b82572dfd27949afd4f08a233f338`（工作树改动，未提交）。

## 一、改了什么与为什么（file:line）

### 1. 新增 `TradeTaskLock`（交易行悲观锁）
- `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskLock.java`（新文件，1-30 行）
  - `@Component`，字段 `@PersistenceContext private EntityManager entityManager;`（第 20-21 行，参照 `AlertEventQueryService`）。
  - `lock(TradeTask task)`（第 27-29 行）：`entityManager.refresh(task, LockModeType.PESSIMISTIC_WRITE)`，锁定 `trade_tasks` 行并把实体刷新为数据库最新状态，锁保持到事务结束。
  - 说明：初版误加了 `@RequiredArgsConstructor`（对非 final 的 EntityManager 无构造参数，但会生成无参构造以外的无意义构造），编译前已移除，最终类无 Lombok 构造注解。

### 2. `TradePlanOpeningGuard`：守卫先锁交易行再读状态
- `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/TradePlanOpeningGuard.java`
  - 第 14、33 行：构造注入 `TradeTaskLock`。
  - 第 44-50 行：`findById` 与空检查之后、读取 `isEnabled()` / `getSuspendedReason()` 之前调用 `tradeTaskLock.lock(task)`；捕获 `EntityNotFoundException`（行已消失）返回 `Optional.of("关联交易不存在，未执行计划")`。
  - 其余逻辑、签名、全部文案与信号时效规则保持不变。锁保持到执行事务提交（下单与计划更新之后），同时刷新掉持久化上下文中可能已存在的旧交易副本（对应测试 b/e 的「守卫前」探针）。

### 3. `TradeTaskService`
- `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java`
  - 第 117 行：新增字段 `private final TradeTaskLock tradeTaskLock;`。
  - `disable(...)`：第 521 行在 `queryService.requireOwned(...)` 之后立即 `tradeTaskLock.lock(task)`（早于账户 / 策略读取与所有撤单查询），使先提交的执行所建订单在此后的撤单查询中可见并被撤销。
  - `doEnable(...)`：第 361 行在 `queryService.requireOwned(...)` 之后立即 `tradeTaskLock.lock(task)`。开启会先写资金桶 / 订阅 / 执行模式行；不先锁交易行会与持有交易行且需要这些行的执行事务形成环路等待（测试 f 验证关闭与开启同时等待不死锁）。
  - 归档 / 取消归档 / 删除 / 定时任务未加锁（仅操作关闭中的交易或只碰交易行本身）。

### 4. `AccountManagementService.freeze`
- `tradepulse-bootstrap/src/main/java/com/tradepulse/account/service/AccountManagementService.java`
  - 第 98 行：新增字段 `TradeTaskLock tradeTaskLock`。
  - 第 346-355 行：在「已冻结」检查之后、撤单循环之前，用 `tradeTaskRepository.findByAccountIdAndEnabledTrue(account.getId())` 取该账户开启中的交易，按 `id` 升序排序，逐个 `tradeTaskLock.lock`，得到 `lockedTasks`。
  - 第 385 行及第 398-414 行：`suspendTradesOnFreeze` 签名改为接收已锁定的交易列表，不再重复查询，暂停逻辑使用锁定的实体；撤单、账户状态变更与交易暂停都在持有交易行锁之后执行。`unfreeze` 未改。

### 5. 文档
- `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` 第 272 行：在「开仓入场守卫（2026-12-15，F-07）」条目末尾追加事务顺序（执行在守卫处持交易行悲观锁到事务结束；关闭 / 开启 / 冻结先锁交易行，冻结锁该账户全部开启中的交易按 id 升序；开启也先锁的原因；统一「交易行优先」，两种提交先后的结果）。
- `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` 第 116 行：修正被拦截计划状态表述为「`execute` 拦截保持计划 APPROVED，`auto-execute` 预检拦截保持 DRAFT 计划为 DRAFT」，并在同段追加相同的事务顺序说明；无 HTTP 状态码变化。

### 6. 新增测试 `TradeTaskOpeningInterleaveApiTest`
- `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskOpeningInterleaveApiTest.java`（新文件）
  - `@SpringBootTest @AutoConfigureMockMvc`，`@MockitoSpyBean private TradePlanOpeningGuard guard`，从 `TradePlanOpeningGuardApiTest` 复制所需私有夹具方法；未修改 `TradePlanOpeningGuardApiTest.java`。
  - 两个探针：守卫后暂停（真实守卫返回后停在锁上）与守卫前暂停（先在执行事务持久化上下文加载 enabled=true 旧副本再暂停）。
  - 六个用例对应任务 a–f，断言并打印 `R8 ` 开头的观测行（详见 `r8-1-java-focused.txt`）。
  - 未运行全量 `mvn test`；按要求只跑了 13 个聚焦类。

## 二、测试清单

新增测试类（6 个用例）：
1. `interleaveManualExecuteAfterGuardDisableWaitsThenCancelsOrder`（a）
2. `interleaveManualExecuteBeforeGuardDisableCommitsRejectsExecution`（b）
3. `interleaveAutoExecuteAfterGuardDisableWaitsThenCancelsOrder`（c）
4. `interleaveManualExecuteAfterGuardFreezeWaitsThenCancelsOrder`（d）
5. `interleaveManualExecuteBeforeGuardFreezeCommitsRejectsExecution`（e）
6. `interleaveDisableAndEnableBothWaitForExecutionWithoutDeadlock`（f）

聚焦集合 13 类（全部通过，共 198 个测试：原有 12 类 192 个 + 新增 6 个）：
`TradeTaskOpeningInterleaveApiTest`(6)、`TradePlanOpeningGuardApiTest`(12)、`PositionPlanReconcilerTest`(13)、`TradeTaskDiagnosisServiceTest`(7)、`TradeTaskApiTest`(36)、`PositionPlanServiceTest`(30)、`AccountManagementApiTest`(27)、`SignalPlanPollerTest`(31)、`SignalPlanPollerTradeBoundaryTest`(9)、`PositionPlanLifecycleApiTest`(7)、`ExecutionModeLinkageApiTest`(5)、`OrderTokenStoreTest`(7)、`FrozenAccountOrderOpeningGateTest`(8)。

## 三、命令、结果与耗时

所有 Maven 均在隔离副本 `/tmp/pir-r8-build` 运行（每次编辑后 rsync 当前字节；未复制仅存在于工作区的额外文件，测试集不需要）。

1. `cd /tmp/pir-r8-build && mvn -o -q -pl tradepulse-bootstrap -Dtest=TradeTaskOpeningInterleaveApiTest test`
   - UTC 起 2026-12-15T16:11:11Z，退出码 0，6 个用例全部通过（见 `r8-1-java-focused.txt` 第一节，`R8 ` 行齐全）。
2. 13 类聚焦集合（命令见 `r8-1-java-focused.txt` 第二节）
   - UTC 2026-12-15T16:12:15Z – 16:13:23Z，退出码 0，13 类全部 0 失败（192 个旧测试 + 6 个新测试 = 198）。
3. `cd /tmp/pir-r8-build && mvn -o -q -pl tradepulse-bootstrap -DskipTests package`
   - 退出码 0；jar `tradepulse-bootstrap-0.1.0-SNAPSHOT.jar` SHA-256 `65e644f016269832f58ad721fbb3a227d5a1c3291653047641084f25e3d3ffcd`。
4. 评审脚本复跑（仓库根目录）：`python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/007/evidence/review-interleave.py`
   - UTC 起 2026-12-15T16:14:08Z，输出见 `r8-1-review-interleave-after.txt`：`REVIEW disable waiting for execution`、`REVIEW execute HTTP=200 final enabled=false orders=[CANCELLED]`，退出码 0。

## 四、异常见闻与说明

- `TradePlanOpeningGuardApiTest` 在隔离副本中仍是原始字节（评审脚本在临时目录复制后自行注入 spy），12 个用例通过。
- 修复后评审脚本的两个 REVIEW 行符合预期：关闭先提交被锁阻挡等待，执行先建单则关闭随后把订单撤销为 CANCELLED。
- 场景 c 需要 AUTO 交易上的 DRAFT 计划：用「先冻结 → 轮询生成 DRAFT（不自动执行）→ 解冻 → 再开启交易 → 回拨 ENABLED/RESUMED 日志」构造，确保 auto-execute 走预检 + DRAFT→APPROVED 路径且信号仍新鲜。
- 场景 f 中关闭与开启都可能先拿到锁（本次实际最后完成的是 enable，最终 enabled=true、订单 CANCELLED）；两种完成顺序都满足断言。
- 未运行全量测试套件、前端检查或服务重启（按任务约束）。未触碰 `TradePlanOpeningGuardApiTest.java`、`PositionPlanService.java`、`SignalPlanPoller.java`、`apps/web/`、`runtime/python/`、`scripts/e2e/`、`state.yaml`、`iterations/006`、`iterations/007` 或任何外部进程。
- 无「需要主会话决定」事项。

## 五、验收修正（2026-12-15T16:25Z）

按主会话验收反馈，仅改测试类 `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeTaskOpeningInterleaveApiTest.java` 两处（未改任何主代码，jar 未重打）：

1. 场景 b（`interleaveManualExecuteBeforeGuardDisableCommitsRejectsExecution`，约 258–275 行）：先 `assertThat(execStatus).as("执行应被守卫以 409 拦截").isEqualTo(409)`，再解析响应体；`message` 读取改为 `body.hasNonNull("message") ? body.get("message").asString() : null`，后续 `contains` 断言不变。`R8 b:` 观测行照常打印。
2. 场景 e（`interleaveManualExecuteBeforeGuardFreezeCommitsRejectsExecution`，约 491–508 行）：同样先断言 409 再做空值保护读取 `message`，后续断言不变。`R8 e:` 观测行照常打印。

验证：rsync 后 `cd /tmp/pir-r8-build && mvn -o -pl tradepulse-bootstrap -Dtest=TradeTaskOpeningInterleaveApiTest test`，UTC 2026-12-15T16:24:31Z–16:25:23Z，退出码 0，`Tests run: 6, Failures: 0, Errors: 0, Skipped: 0`，全部 13 行 `R8 ` 输出与修正前一致。已重新生成 `r8-1-diff.patch`（含上述两处）。未重跑 13 类集合与评审脚本（主代码未变）；`TradePlanOpeningGuardApiTest.java` 未触碰。

## 六、锁顺序补充（2026-12-15T16:42Z）

复查发现关闭 / 开启已先锁交易行，但编辑与删除事务仍会先写其他行、提交时才写交易行，与持有交易行的关闭 / 开启 / 执行并发时可能互相等待死锁。补齐「交易行优先」：

1. `TradeTaskService.patch`（第 188–191 行）：在 `queryService.requireOwned(...)` 之后立即 `tradeTaskLock.lock(task)`——开启中改金额会先写订阅 / 执行模式行、提交时才写交易行。
2. `TradeTaskService.delete`（第 649–653 行）：在 `requireOwned(...)` 之后立即 `tradeTaskLock.lock(task)`——删除先写订阅、删资金桶再删交易行，与开启按同一锁顺序排队。
3. 测试场景 g：`TradeTaskOpeningInterleaveApiTest.interleavePatchWaitsForExecutionAndBothSucceed`（第 609 行起，辅助 `patchRequest` 第 726 行）：执行线程守卫后持锁时对开启中的 MANUAL 交易发 `PATCH /api/v1/trade-tasks/{publicId}` `{"amount":"900"}`，3 秒内未完成；放行后执行 200、PATCH 200，最终交易仍开启、amount=900、计划 EXECUTED、恰好一笔 NEW 订单、0 成交。
4. 文档同步：设计文档 §6.4 与 API 文档事务顺序句补充「编辑（patch）与删除（delete）同样先锁交易行」。

### 新构建副本（/tmp/pir-r8-final-build）
- 未在 `/tmp/pir-r8-build` 运行 package、未改写其 target；测试与打包均在新一次性副本 `/tmp/pir-r8-final-build`（`rsync -a --exclude target`）完成。
- 7 项单跑（UTC 2026-12-15T16:38:53Z–16:39:53Z，EXIT=0）：`Tests run: 7, Failures: 0, Errors: 0, Skipped: 0`。
- 13 类聚焦集合（UTC 16:40:00Z–16:41:12Z，EXIT=0）：`Tests run: 199, Failures: 0, Errors: 0, Skipped: 0`（旧 12 类 192 + 新增 7）。
- 打包：EXIT=0；JAR `/tmp/pir-r8-final-build/tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar`，SHA-256 `869c4ae0e5776bd4f6eb1e7ab038372abb3d9b80b257b4c5c8f6da8cdf2e465a`。
- 评审脚本复跑（UTC_START=2026-12-15T16:41:32Z，EXIT=0）：`REVIEW disable waiting for execution`、`REVIEW execute HTTP=200 final enabled=false orders=[CANCELLED]`。
