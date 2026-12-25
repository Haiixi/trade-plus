# PIR 2026-12-13-001 第 25 轮独立评审报告

- 结论：**CHANGES_REQUESTED**
- 评审：A（独立评审）
- 日期：2026-12-22
- PIR 版本：2.3.0
- 送审实施报告：`iterations/025/implementation-report.md`，报告提交 `7955e524d2fd2cefd487dc5ab46cf328cf7576b4`
- 送审源码：`5807a3e183e9ab613f560db3c560a359572d1cd0`（父提交 `af63e61a125c5c84eea478840dbb9ff5a9c5ca9f`）
- 送审代码范围：`git diff af63e61..5807a3e` 共 30 个文件、+7706 / −902；未触及 AC-7 真实交易开关
- 当前状态：**CHANGES_REQUESTED / ITERATING**，第 26 轮修复提示词已准备

## 结论

CHANGES_REQUESTED

PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"PASS","AC-5":"FAIL","AC-6":"FAIL","AC-7":"UNVERIFIED"}
PIR-Inflight: []

- **整体批次进度**：**4 / 7 = 57.1%**；P0 **4 / 4**；P1 **1 / 3**（AC-5、AC-6 FAIL，AC-7 UNVERIFIED）。
- **第 25 轮任务项**：**1 / 2 = 50.0%**；R25-1 FAIL、R25-2 PASS。
- **执行者评分**：**70 / 100**（F-41 −10、F-42 −10、F-43 −10）。

> 本轮 R25-1 的原始 F-34 反例已修复：`RealExecutionPermitService.issue`/`consume`、`PaperService.createRealOrder` 和 `TradeTaskService` 主路径均先取规范桶门再读业务状态。但 R25-1 同时要求**所有**金额/风险写入口和所有交易行锁纳入同一门序；本轮独立检查发现门仍未覆盖正常计划执行入口（F-41）、跨桶共享账户总额校验（F-42）和撤单/真实提交竞态（F-43）。F-34 原问题关闭，但 R25-1 作为“全入口单门边界”未通过。

## 一、验收结论

| 验收项 | 结论 | 本轮依据 |
|---|---|---|
| AC-1 业务对象真实关联（P0） | PASS | 既有通过结论保留；本轮仅执行锁门与恢复状态机改动，无回退证据 |
| AC-2 收盘事件只用当时可知数据（P0） | PASS | 既有通过结论保留；本轮未改指标/时点链路 |
| AC-3 一笔可归因的模拟成交（P0） | PASS | 既有通过结论保留；本轮未改模拟成交主路径 |
| AC-4 运行、停用和异常可解释（P0） | PASS | 既有通过结论保留；未发现本轮改动导致回退 |
| AC-5 实盘准入和路由一致（P1） | **FAIL** | F-41：正常开仓计划先锁 `trade_task`，后到 `createRealOrder` 取桶门；与 `TradeTaskService.disable` 的“先门后交易行锁”构成锁环。F-42：两个不同桶可同时通过同一账户的总额校验，分配总额突破现金。F-43：撤单路径不取门且与真实提交无公共串行化，可出现本地 CANCELLED 而交易所仍受理。 |
| AC-6 成交、对账与恢复（P1） | **FAIL** | R25-1 未通过：F-41 可令计划执行在停用并发下死锁/超时；F-43 可在 `SUBMITTED/UNKNOWN/OPEN` 之间覆盖订单终态并留下场外已受理单；F-42 破坏账户级资金上限。原始 F-34 快照反例已修复，不改变以上结论。 |
| AC-7 外部测试环境成交可核对（P1） | UNVERIFIED | 按用户 2026-12-20 决定暂停；本轮不使用真实凭据、不访问测试网、不发送真实订单 |

汇总：

- 整体 **4 / 7 = 57.1%**；P0 **4 / 4**；P1 **1 / 3**。
- 本轮任务项 **1 / 2 = 50.0%**：R25-2（F-40）PASS，R25-1（F-34 单门与全入口边界）FAIL。
- 执行者评分 **70 / 100**：三项 P1 并发/状态一致性缺陷各 −10；F-34 原快照问题和 F-40 条件 CAS 已经修复、测试与证据有效，计入正向事实，不重复扣分。

## 二、评审范围与独立核验

- 核对本地与远端分支 `features/261213-trend-smc-full-chain`：A 评审前 HEAD 为 `7955e524d2fd2cefd487dc5ab46cf328cf7576b4`，与推送的送审报告提交一致；送审源码为其父 `5807a3e183e9ab613f560db3c560a359572d1cd0`，父提交 `af63e61a125c5c84eea478840dbb9ff5a9c5ca9f`。
- 逐项核对 `git diff af63e61..5807a3e`：30 个文件、+7706 / −902；改动集中在 Java 资金桶门/执行许可/下单与任务启停、Python 提交与恢复状态机、测试及设计/API 文档；工作树在 A 评审前仅 `state.yaml` 为评审状态变更，无 B 的未提交文件。
- 独立运行 Python 聚焦状态机测试：`runtime/python/.venv/Scripts/python.exe -m pytest -q tests/test_real_execution_state_machine.py`，**142 passed in 3.00s**，退出码 0；证据见 `iterations/025/evidence/review-r25-independent-python-state-machine.txt`。该测试通过不覆盖下文 Java 锁序/跨桶事务/撤单竞态。
- 核对 B 的实施报告、命令与测试证据：Java focused 249、Java 全量 1531、Python focused 369、Python 集成 85、Python 全量 1254 passed / 3 skipped、Web 464 passed / 1 skipped、离线链等；这些是 B 的声明与日志，A 未将其表述为独立运行结果。
- A 没有独立启动 PostgreSQL 或执行真实交易所网络请求；F-41、F-42、F-43 由 A 独立回读送审源码、调用链、锁模式和事务边界确认，属于静态并发反例，不等同于在本机动态复现。
- 本轮 A 使用了只读子代理 `r25-java`、`r25-python`、`r25-evidence`、`r25-adversary` 作线索核查，评审结束前均已回收（`list_agents`：全部 inactive，running=0）；正式结论、严重性和扣分由 A 独立判定，未把子代理意见直接当作结论。

## 三、逐项结论

### 3.1 R25-1（AC-5 / AC-6）F-34 单门与全入口边界：FAIL

**已确认修复的部分：** `ExecutionBucketGate` 已提供规范 `(accountId, strategyId)` 键、排序去重、事务级 `pg_advisory_xact_lock` 和测试屏障；`RealExecutionPermitService.issue`/`consume` 先取门再读取/复核桶状态；`PaperService.createRealOrder` 先取门、清持久化上下文后重读账户/桶/风险/余额再创建真实意图；`TradeTaskService.enable/disable` 主要在无业务行锁前取门并在门后清缓存重读。上述路径已关闭上一轮 F-34 的“目标先读、写者锁后仍用旧快照”原始反例。

但 R25-1 的必达条件不是只修一个入口，而是“先取门、后做任何业务行锁/写，所有金额或风险一致性的读写入口都进入同一串行域”。以下三项仍未满足，因而 R25-1 FAIL，F-34 原始实现问题记关闭但本轮任务项不通过。

#### F-41 [S1 / P1] 正常计划执行仍在取门前持有交易行锁，与停用/启用的门序构成环

- 对应 AC-5、AC-6，来源：R25-1 必达的全入口锁序核查（既有路径，本轮新增单门外围未闭合）。
- 事实链：`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java:284` 调 `openingGuard.openingBlockReason(plan)`；`TradePlanOpeningGuard.java:49` 执行 `tradeTaskLock.lock(task)`，对 `trade_task` 行取 `FOR NO KEY UPDATE`（`TradeTaskLock.java`）。随后 `PositionPlanService.java:300` 才调用 `paperService.createOrder(...)`；`PaperService.java:717` 的 `createRealOrder` 到 `:791` 才 `bucketGate.lockAll(...)`。
- 与此同时 `TradeTaskService.java:915` 的 `disable` 在取得桶门之后才在 `:924` 调 `tradeTaskLock.lock(task)`（`enable` 同样先门后锁）。并发时：T1 正常开仓计划持 `trade_task` 行锁并等待桶门；T2 `disable` 持桶门并等待同一交易行锁。两者互等；门内设置 `lock_timeout=3s`，T1 会在门处失败（通常表现为事务中止/锁超时，PostgreSQL 也可能死锁检测中止一方），停用/启用与计划执行无法线性化。
- 影响：这是确定性的锁序反例，不需要真实交易所参与；失败会中止正常计划执行，不是“用户看到停用成功但后台仍可下单”的已证实资金损失，因此按 R25-1 阻断性并发正确性缺陷记 **S1/P1**，不夸大为 P0。已有 `TradeTaskOpeningInterleaveApiTest` 只覆盖 enable/disable 之间，不覆盖 `doExecute` 经 `openingGuard` 进入 `createRealOrder` 的路径。
- 关闭条件：将计划执行路径的桶门取得前移到 `openingGuard.openingBlockReason` 的 `tradeTaskLock.lock` 之前（先由 plan/task/allocation 解析规范键并取门），门后清缓存重读任务与计划再做权限、时效、风险校验；只平仓分支不得因无真实下单而额外获取不需要的门；重入 `PaperService.createOrder` 时必须复用同事务已持有的门，不得在持有业务锁后增量扩键。补真实 PostgreSQL 确定性屏障测试覆盖 T1 `doExecute` 与 T2 `disable`/`enable`，旧 `5807a3e` 应失败、新提交应全部完成或按策略明确失败且无锁超时/部分状态。

#### F-42 [S1 / P1] 账户分配总额校验没有账户级串行化，不同策略桶可同时超配现金

- 对应 AC-5、AC-6，来源：A 对“金额一致性全部入口”核查发现的既有并发缺口（非本轮新引入）。
- 事实链：`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/StrategyAllocationService.java:106-131` 的 `create` 仅对 `(accountId, strategyId)` 单桶取门，门后 `sumAllocatedByAccount(account.getId())` 校验账户全部桶的已分配合计；`update` 在同文件 `:143-175` 同样只取本桶门后重算全账户合计。两个不同策略桶的 key 不同，`ExecutionBucketGate.lockAll` 不会互斥；账户行在两次校验/写入间未被锁定，`create/update` 也没有账户级唯一约束替代串行化。
- 并发反例：同一账户现金 100、已分配合计 0；T1 为策略 A 创建/更新 80，T2 为策略 B 创建/更新 80。二者各自取得不同桶门并读到合计 0（或都读旧合计），都校验 `0+80≤100` 后提交；已分配合计变为 160，超过现金 100。两条语句都通过业务入口且无数据库约束拦截。
- 影响：违反本轮“余额、风险、限额和占用一致”的账户级上限，为资金分配/风控敞口错误提供前置条件；未证明会直接发出超出现金订单，故定 **S1/P1**。B 的测试矩阵只覆盖同桶串行化，没有覆盖跨桶共享账户总额。
- 关闭条件：对任何会改变 `sumAllocatedByAccount` 结果的 create/update/关闭/删除路径，在读取合计前使用同一账户级规范互斥门（或等价数据库强一致串行化），并明确其与桶门、冻结/解冻、账户现金变更及 `PaperService` 真实执行门的固定全序，禁止反向取门；门后清缓存重读账户、桶和已分配合计。测试至少覆盖两不同策略桶并发成功/失败、现金边界=100 时 80+20 与 80+21、旧码失败且新码不超配。

#### F-43 [S1 / P1] `cancelOrder` 不经过执行门且与真实提交没有条件状态写，可撤销已提交的本地订单

- 对应 AC-6，来源：A 对撤单/真实提交交叉路径的核查（既有竞态，非本轮新引入）。
- 事实链：`tradepulse-bootstrap/src/main/java/com/tradepulse/paper/service/PaperService.java:1114-1156` 的 `cancelOrder` 读订单（`findByPublicId`，无行锁）、在 `:1145` 仅按读到的内存状态判断 `NEW`，随后 `:1153` 直接 `order.setStatus("CANCELLED")`，直到事务提交才由 Hibernate dirty checking 发出无版本条件的 `UPDATE orders`。`Order` 实体（`paper/domain/Order.java:23`）无 `@Version`，代码中没有与 `ExecutionBucketGate` 互斥。Python 真实提交路径在 `runtime/python/tradepulse_runtime/execution_engine/real_execution.py:1199-1208` 先由 `db.mark_submitted` CAS `orders.status NEW→SUBMITTED`（`execution_engine/db.py:931-942`）再发送交易所；接受回报在 `real_execution.py:771-820` 把意图从 `UNKNOWN` 置为 `OPEN` 并绑定 `venue_order_id`。
- 并发反例：撤单事务 T1 先读到 `NEW` 并通过 `:1145`；真实提交事务 T2 随后把订单改为 `SUBMITTED`、发出交易所请求并收到 `Accepted`，意图变为 `OPEN` 且绑定交易所订单号；T1 最后在提交时按旧实体把订单写回 `CANCELLED`。或者 T2 先以 `SUBMITTED` 提交、T1 的读发生在提交前而写发生在后，结果相同。本地状态是 `CANCELLED`，但交易所存在已受理/可能成交的订单；若 T1 在 T2 发请求前提交，T2 的 `mark_submitted` CAS 失败可防发单，但不能排除前一种顺序，因此该路径不是安全串行化。
- 影响：可能产生场外已受理单、意图 `OPEN` 与本地订单 `CANCELLED` 不一致，后续成交/恢复对账会被错误抑制；未证明会自动重发，按 AC-6 状态一致性缺陷定 **S1/P1**。
- 关闭条件：真实订单（存在提交意图/真实任务的订单）的撤单路径必须与真实提交/提交确认共用同一规范执行门；订单状态迁移改为带期望旧状态的条件更新/CAS（至少 `NEW→CANCELLED` 必须仅影响 `NEW`，不得覆盖 `SUBMITTED`/`UNKNOWN`/`OPEN`/终态），并在提交前检查意图是否已进入真实提交。需补确定性交错测试：撤单读后真实提交、真实提交 CAS 后撤单、交易所已接受后撤单；断言不出现本地 CANCELLED 而意图/交易所已受理的组合。纸面单不要求取真实执行门，但同样应采用条件状态写防止与其它状态写互覆。

### 3.2 R25-2（AC-5 / AC-6）F-40 `BOOKING_HELD` 条件 CAS：PASS，关闭 F-40

- `runtime/python/tradepulse_runtime/execution_engine/real_execution.py:1347-1368` 的唯一约束 fallback 已改为 `expected_state="UNKNOWN"`，且只在 `update_submit_intent` 返回成功后提交；0 行更新则回滚，不覆盖并发已推进的 `MANUAL_REVIEW`、`REJECTED` 或已绑定 `OPEN`。
- A 独立运行 Python 聚焦测试（`tests/test_real_execution_state_machine.py`，142 passed）与回读源码一致；B 报告中的隔离库用例日志作为辅助证据核对，未冒充 A 独立复现。
- 该关闭项在原触发点成立；未发现新引入的回退。

## 四、已关闭、重开与新增项汇总

| 编号 | 级别 | 状态 | 说明 |
|---|---|---|---|
| F-34 | P1 | **原缺陷关闭；R25-1 任务项失败** | issue/consume 与主下单快照反例已修复；但全入口锁序仍有 F-41、F-42、F-43，不能把 R25-1 记为通过 |
| F-40 | P2 | **关闭** | `_mark_intent_booking_held` 已用 `expected_state="UNKNOWN"` 条件 CAS，并补并发测试 |
| F-41 | **S1 / P1** | **新登记** | 计划执行 `openingGuard` 先持 `trade_task` 行锁、后在 `createRealOrder` 取桶门，与 `TradeTaskService.disable/enable` 形成锁环 |
| F-42 | **S1 / P1** | **新登记（既有）** | 不同策略桶只取各自门，但共享账户总分配校验未串行化，两个并发分配可突破账户现金上限 |
| F-43 | **S1 / P1** | **新登记（既有）** | `cancelOrder` 无门、无 `@Version`/CAS，可与真实提交的 `NEW→SUBMITTED→OPEN` 竞争并保留本地 CANCELLED |

本轮没有重开 F-34 的原始快照问题，也没有把 F-41/42/43 归作同一根因：F-41 是交易行锁与门的顺序，F-42 是账户级聚合竞态，F-43 是撤单状态机缺门与缺条件写。

## 五、非阻断观察与证据限制

- `.dsh/skills/pir/references/review.md` 的后台任务记录要求已核对：本轮 `r25-*` 只读子代理全部 inactive，未留下后台任务；A 未创建持久 task id（仅使用会话子代理，不参与交付）。正式证据是 A 回读的源码、`git diff`、A 独立 Python 聚焦测试日志及 B 公开证据日志。
- B 报告未列 025 提示词要求的开工/耗时；025 提示词本身也未给时间预估。`5807a3e` 到 `7955e52` 的提交时间间隔为 14m04s（10:25:56 → 10:40:00 +08:00），这不是实际有效工时，无法据此核验是否按时；作为过程观察记录，不单独扣分。
- B 的测试矩阵没有覆盖 F-41/F-42/F-43；这不否定已通过的 Python 聚焦集或 B 的其它有效回归，但“全入口 lock gate”不能由同桶测试全绿推出。
- 本机无 Docker/PostgreSQL，A 未独立复现数据库级并发交错，F-41/F-42/F-43 是源码静态证据；没有真实交易所网络请求、真实凭据读取/使用、真实订单或 AC-7 测试。AC-7 继续 UNVERIFIED，真实执行开关保持关闭，不授权上线。

## 六、执行者评分

- 起始 100 分。
- F-41 计划执行入口锁序闭环缺失，**−10**（P1，R25-1 必达关闭路径）。
- F-42 账户级总额校验跨桶竞态，**−10**（P1，R25-1“全部金额入口”范围）。
- F-43 撤单与真实提交的状态覆盖路径，**−10**（P1，AC-6 状态一致性）。
- R25-2 F-40 条件 CAS 与测试有效，原始 F-34 快照反例已修复，计入正向事实；不因测试项数量多而抵消核心并发缺口。
- **执行者评分：70 / 100。**

## 七、交付与下一步

- A 交付：本报告、`iterations/025/evidence/review-r25-independent-python-state-machine.txt`、更新后的 `state.yaml` 与第 26 轮修复提示词 `iterations/026/repair-prompt.md`。
- 第 26 轮派工：R26-1 关闭 F-41（先门后锁的计划执行顺序与真实 PostgreSQL 交错测试），R26-2 关闭 F-42（账户级总额校验串行化），R26-3 关闭 F-43（撤单门与条件状态写）；三项均为 P1。
- 总体结论保持 CHANGES_REQUESTED；下一轮仍不得使用真实凭据或发送真实订单，AC-7 不进入本轮验收。
