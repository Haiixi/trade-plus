# PIR 2026-12-13-001 第 26 轮修复提示词：收口单门边界的计划执行、账户总额与撤单竞态

Prompt status: READY
PIR-Task: 2026-12-13-001-crypto-trade-lifecycle
PIR-Iteration: 26
PIR-Required: ["R26-1", "R26-2", "R26-3"]
目标交接状态: `READY_FOR_IMPLEMENTATION / PLANNED`
acp_source: null

## 接手与范围

你是本轮 B（修复实施者）。第 25 轮 A 评审为 `CHANGES_REQUESTED`（70/100，整体 4/7，P0 4/4，P1 1/3）：R25-2 通过，F-40 关闭；R25-1 失败。F-34 原始快照反例已修复（issue/consume/主下单入口），但“先门后任何业务行锁、全部金额入口同一边界”的要求未闭合，A 新登记三项 P1：F-41（计划执行先持交易行锁、后在 `createRealOrder` 取门，与 enable/disable 形成锁环）、F-42（不同策略桶只取各自门，却共同读取并更新账户总额校验，可同时超配现金）、F-43（撤单不取执行门且无 @Version/CAS，可与真实提交互覆状态）。

先读 [第 25 轮评审报告](../025/review-report.md)、[第 25 轮实施报告](../025/implementation-report.md)、[当前状态](../../state.yaml)、[计划](../../plan.md)。仓库根为当前工作区，分支为 `features/261213-trend-smc-full-chain`。被评审源码为 `5807a3e183e9ab613f560db3c560a359572d1cd0`（父 `af63e61a125c5c84eea478840dbb9ff5a9c5ca9f`）；A 的送审报告提交为 `7955e524d2fd2cefd487dc5ab46cf328cf7576b4`。开工先按 PIR 2.3.0 fetch，核对本地 HEAD、远端分支和干净工作区。

- 本轮**只修 F-41、F-42、F-43 三个 P1 与必要回归**，不扩展产品范围，不修改 AC-5/AC-6 的验收口径，不转入 AC-7。
- 授权路径延续：`apps/web/`、`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`，以及必要的新迁移（用下一个未占用编号，不改历史迁移）。
- **AC-7 保持 UNVERIFIED，不访问真实交易所/测试网，不读取或使用真实凭据/资金，不发送真实订单，不开启真实执行开关。** 只用离线 fake、隔离 PostgreSQL、本地回环和测试凭据。
- 保留 P0 与 D3“仅本交易”，保留已关闭 F-29/F-33/F-35/F-36/F-37/F-38/F-39/F-40 的既有证据，不得改验收标准、删断言或回退既有能力。
- `iterations/026/implementation-report.md`、`iterations/026/evidence/` 与必要设计/API 文档是 B 写域；不要改 A 的 025 评审、026 修复提示词或 A 的 state 历史。源码先提交并推送，再写实施报告与 state。报告须有 `# 实施报告`、`## 状态`（真实终态）、`PIR-Checks: {"R26-1":"PASS","R26-2":"PASS","R26-3":"PASS"}`（未达成则如实写 FAIL/BLOCKED，不能照抄）。

## 必须关闭的发现

### R26-1（AC-5/AC-6）：F-41（P1）——计划执行的第一个业务行锁之前取得全部门键

**问题复述（以 `5807a3e` 为准）**：`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java:284` 调用 `openingGuard.openingBlockReason(plan)`，`TradePlanOpeningGuard.java:49` 的 `tradeTaskLock.lock(task)` 对 `trade_task` 行加 `FOR NO KEY UPDATE`；到 `PositionPlanService.java:300` 调用 `paperService.createOrder`，后者才在 `PaperService.java:791` 调用 `bucketGate.lockAll(gateKeys)`。但 `TradeTaskService.java:915` 的 disable（和 `enable` 路径）都是先 `bucketGate.lockAll`、后 `tradeTaskLock.lock`（`:924`）。T1 计划执行持交易行锁等门，T2 停用/启用持门等交易行锁，形成留到事务结束的锁环；门内 3 秒锁超时使正常执行失败。

**必须做到**：

1. **全入口固定锁序。** 让正常开仓/加仓计划执行先按规范桶键取得完整门集，再进入任何可能获取 `trade_task` 等业务行锁的判定（包括 `TradePlanOpeningGuard.openingBlockReason`、权限/信号/风险读取后的实际锁定路径）。门前只能做无行锁、无写的参数/键准备；不得在 `tradeTaskLock.lock(task)` 后补取门。只平仓分支（`PositionPlanService.java:260-270` 一带）不得被额外门/任务锁阻塞。
2. **门后重读。** 取得门后清一级缓存并重新读取最新计划、交易任务、分配桶、账户和风险状态，再做 `openingBlockReason`、风险校验与 `createOrder`；不得让门前的旧任务/旧 plan 决定是否放行。门必须持有到该执行事务 commit/rollback。
3. **重入与多键。** 计划执行调用 `paperService.createOrder`、`TradeTaskService.disable/enable` 内部调用其他方法时，同一事务再次请求门只可复用已持有键，不可在持锁后增量扩键；多桶/预检门键必须排序去重。若计划可在等待期间改变交易归属或桶，门后必须按同一规范键集校验，变化则失败关闭。保留 `ExecutionBucketGate` 现有测试屏障与失败关闭语义。
4. **查全同类入口。** 盘点所有 `openingBlockReason`、`tradeTaskLock.lock`、`bucketGate.lockAll` 调用者（至少包含自动计划执行、手动执行、定时/恢复执行、`TradeTaskService.enable/disable/import/resume`、`PaperService.createOrder`），报告中列出“入口—先取的门键—首个业务行锁—门后重读—写入”清单，确认没有第二个先行业务锁后门的路径。把仍存在的入口/锁序写进设计或 API 文档，不把“主要入口已改”当作全入口。
5. **确定性并发证据（真实 PostgreSQL，不得 Thread.sleep/固定延时）。** 至少用真实 `PositionPlanService.doExecute`（或走同一业务入口的静止计划）与真实 `TradeTaskService.disable`/`enable` 并发，通过屏障卡在“已持交易锁、等待门”与“已持门、等待交易锁”的时点，验证旧 `5807a3e` 出现锁超时/死锁或明确失败、新代码线性化完成且无部分状态。还要覆盖门后任务已关闭/桶归属已变化时必须拒绝且不发送真实单；测试需能证明没有绕过 `openingGuard` 直接伪造调用。
6. 更新设计/API 中关于“计划执行先检查交易状态再下单”的锁序/门顺序说明，明确 `openingGuard` 的行锁必须位于门内且晚于取门、门后重读边界；不要把外部联网 I/O 放入门内。

### R26-2（AC-5/AC-6）：F-42（P1）——账户分配总额校验必须账户级串行化

**问题复述（以 `5807a3e` 为准）**：`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/StrategyAllocationService.java:106-131` 的 `create` 只对 `(accountId, strategyId)` 单桶取门，却在门后调用 `sumAllocatedByAccount` 校验整个账户的已分配合计；`update` 在同文件 `:143-175` 同样只取本桶门后计算总额。不同 `strategyId` 的 key 不互斥，账户行和在途合计没有被账户级锁串行化，两个不同桶可同时通过 100 元现金下的 80+80 校验并都提交，最终分配合计 160。

**必须做到**：

1. **建立账户级规范门/等价强一致串行化。** 对所有会改变 `sumAllocatedByAccount` 结果的分配创建、金额/状态变更、关闭/删除等路径，在读取全账户合计前取得同一账户级规范互斥门（可与 `ExecutionBucketGate` 合并成支持 account/bucket 两类键的单一全序门，或复用同一 `pg_advisory_xact_lock` 体系、固定清晰键空间）。不能只在各策略桶加锁；不能依赖 READ COMMITTED 下各桶各自求和。若选择数据库唯一/约束/锁行方案，须证明对创建与更新的所有并发实际有效并覆盖已关闭/删除状态。
2. **覆盖共享同一账户现金口径的所有写者。** 盘点并纳入账户现金/状态变更（冻结、解冻、人工调整等）与分配写、以及真实执行中依赖账户总额的路径；保证它们按同一账户级键和同一全局顺序取门，避免与单桶门、任务/账户行锁互相反向。多键请求先排序去重、先门后任何业务行锁，门内不调用外部 I/O，等待超时沿用失败关闭语义。
3. **门后重读与键校验。** 取得账户级门后清缓存，重新读取最新账户现金、账户/策略归属、账户全部有效分配合计与目标桶，再计算 `current+amount≤cash`；不得复用门前 `Account`/`sumAllocatedByAccount` 旧值。等待期间账户/桶被删除或归属变化必须失败关闭。分配关闭/删除若影响合计，其门+条件更新语义要与创建/更新一致，不能绕过总额与状态约束。
4. **确定性并发证据（真实 PostgreSQL，不得 Thread.sleep/固定延时）。** 至少：同账户不同策略桶两笔 create 各 80、现金 100（屏障让二者都在门后读合计前相遇）时，旧 `5807a3e` 两边都提交且合计 160，新实现恰有一方拒绝或两者按规则排序且合计≤100；一个 create 与另一个不同桶的 update 并发、现金边界 80+20 与 80+21 均需断言；分配关闭/删除与 create/update 并发不得出现过期合计。报告给出实际并发结果值，而非仅测试数。
5. 更新设计/API 中账户与策略分配总额、门键和锁顺序说明，标明桶门与账户门的全序；如果新增迁移或约束，交代其适用数据库行为与旧数据兼容方式。

### R26-3（AC-6）：F-43（P1）——撤单必须与真实提交串行，且状态更新必须条件化

**问题复述（以 `5807a3e` 为准）**：`tradepulse-bootstrap/src/main/java/com/tradepulse/paper/service/PaperService.java:1114-1156` 的 `cancelOrder` 无执行桶门、无乐观锁：`:1118-1121` 读订单无行锁，`:1145` 按内存状态判断 `NEW`，`:1153` 直接 `setStatus("CANCELLED")`，直到事务提交由 Hibernate 发出按 id 的无版本 `UPDATE orders`；`Order` 无 `@Version`。Python 真实提交在 `runtime/python/tradepulse_runtime/execution_engine/real_execution.py:1199-1208` 先 `db.mark_submitted` CAS `NEW→SUBMITTED`（`execution_engine/db.py:931-942`），再发单，接受后在 `real_execution.py:771-820` 将意图从 `UNKNOWN` 置为 `OPEN` 并绑定 `venue_order_id`。撤单事务可在读 NEW 后、提交前与 `SUBMITTED`/`OPEN` 及交易所接受回报交错，提交时把订单覆盖回 `CANCELLED`，出现本地已撤销但交易所仍有效/已受理的订单。

**必须做到**：

1. **撤单进入真实执行同一规范门。** 对存在真实提交意图/交易归因的订单，`cancelOrder` 需按该订单（或其意图/任务/分配）解析规范桶键，在读取用于决定的交易/订单状态前取得同一执行门，门后清缓存重读最新订单、意图、任务和账户；等待期间已进入真实提交或终态则返回冲突/安全失败，不得仅凭门前 NEW 决定撤销。纸面订单可不取真实执行门，但必须保留其合法取消语义。
2. **状态写必须 CAS（或等价乐观锁）。** 将直接 dirty check 的 `setStatus("CANCELLED")` 改为数据库条件更新（至少 `WHERE id=? AND status='NEW'`）或在真实并发写中有效的显式乐观锁；影响 0 行必须回滚/冲突，不得把 `SUBMITTED`、`UNKNOWN`、`OPEN`、`FILLED`、`REJECTED` 或人工终态覆盖成 CANCELLED。若采用 `@Version`，需核对 Python 原生 SQL 是否同步递增版本（否则不可用）。保留 `NEW` 之外原状态拒绝行为与授权检查。
3. **与 Python 提交合同闭合。** 证明取消与 `mark_submitted`、提交确认、Python `mark_submit_started` 的任意先后下：取消先得门时 Python CAS 不得发单；提交先得到 SUBMITTED/UNKNOWN 时撤单不得提交 CANCELLED；已发出在途/已接受 OPEN 的撤单只能按明确交易所撤销协议处理（本轮可为安全拒绝/冲突），不能仅改本地状态。不能通过取消 Python CAS 或在门内做外部 HTTP 解决。门只覆盖决定与写入，不在门内等待交易所网络。
4. **确定性并发证据（真实 PostgreSQL，不得 Thread.sleep/固定延时）。** 至少构造：T_cancel 读 NEW 后阻塞、T_worker `mark_submitted` 先提交并得到接受（意图 OPEN），再放行 T_cancel，断言最终订单状态不为 CANCELLED、意图仍 OPEN 且绑定一致；T_cancel 先成功提交，T_worker 的 `mark_submitted` 返回 false 且没有发单；以及通过真实业务入口并发的 `cancelOrder` 与提交线程，旧 `5807a3e` 出现“订单 CANCELLED + 意图 OPEN/外部接受”或至少能被屏障稳定复现，新实现不能出现。报告中写出最终订单/意图/外部调用计数与断言行号。
5. 更新设计/API 中撤单状态机、真实提交竞态与条件写说明，列明真实 vs 纸面订单边界。

## 交付与验证

- 运行相关 Java focused、隔离 PostgreSQL 并发测试、Java 全量、Python focused/集成/全量、Web 回归（若触及 Web/共享合同），保存原始命令和日志到 `iterations/026/evidence/`。并发测试必须是真实隔离数据库/真实事务时序和业务入口，不得只用手写调用或固定延迟；提供旧 `5807a3e` 上关键失败证据与修复后输出以及最终桶/账户/订单/意图的实际值。若某项无法证明，如实 FAIL/BLOCKED 并指出缺口，不得降标准。
- 源码提交并推送到 `features/261213-trend-smc-full-chain` 后再写 `iterations/026/implementation-report.md` 与证据，更新 `state.yaml` 的 B 字段：保持 `iteration: 26`，设 `phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`，将 `workspace.current_revision` 指向本轮送审源码提交，`artifacts.repair_prompt` 保持 `iterations/026/repair-prompt.md`，`artifacts.implementation_report` 指向 `iterations/026/implementation-report.md`（`artifacts.review_report` 仍指 `iterations/025/review-report.md`），并在 `next_action` 说明等待 A 复核；不要改 `history` 长度或 A 的评审结论。
- 保持真实执行默认关闭、无真实凭据/真实订单，交回 A。本轮不以“再补一个锁/再补一层测试”交回；完成后请同步说明三项各自的门键全序、门后重读、条件写、旧实现反例和最终数值。
