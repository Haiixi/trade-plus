# PIR 2026-12-13-001 第 25 轮修复提示词：按资金桶串行门重写 F-34 并收口 F-40

Prompt status: READY
PIR-Task: 2026-12-13-001-crypto-trade-lifecycle
PIR-Iteration: 25
PIR-Required: ["R25-1", "R25-2"]
目标交接状态: `READY_FOR_IMPLEMENTATION / PLANNED`
acp_source: null

## 接手与范围

你是本轮 B（修复实施者）。第 24 轮 A 评审为 `CHANGES_REQUESTED`（88/100，整体 4/7，P0 4/4，P1 0/3）：R24-1 通过（F-38、F-39 关闭），R24-2 因 F-34 桶级串行化仍未覆盖“目标先持锁、写者先评估再等锁”的反向时序而失败（F-34 重开 P1），并新登记 F-40（P2）。用户已于 2026-12-22 选择“改变路线继续修复”。A 已完成短锁边界设计评审：先读 [第 24 轮评审报告](../024/review-report.md)、[第 25 轮锁边界设计评审](lock-boundary-design-review.md)、[实施报告](../024/implementation-report.md)、[当前状态](../../state.yaml)、[计划](../../plan.md)。

仓库根为当前工作区，分支 `features/261213-trend-smc-full-chain`。本轮 A 派工所基于的文档提交为 `63eeba987c9af95e0a1e77c4e36c5b5080b121aa`，被评审源码为 `9efd8dc25b5e3825a03ecff0a24174f32eebe988`。开工先按 PIR 2.3.0 fetch，核对本地/远端/干净工作区。

- 本轮**只做路线改变后的 F-34 关闭与 F-40 收口**，不扩展产品范围、不改 AC-5/AC-6 的验收口径，不转入 AC-7。
- 授权路径延续：`apps/web/`、`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`，以及必要的新迁移（最高 V70；若确需新迁移，用下一个未占用编号且不得改历史迁移）。
- **AC-7 保持 UNVERIFIED，不访问真实交易所/测试网，不读取或使用真实凭据/资金，不发送真实订单，不开启真实执行开关。** 用户 2026-12-20 的“暂不做真实下单”决定继续有效；只用离线 fake、隔离 PostgreSQL、本地回环和测试凭据。
- 保留 P0 与 D3“仅本交易”，保留已关闭 F-29/F-33/F-35/F-36/F-37/F-38/F-39；不得通过改验收标准、删断言或回退既有能力通过本轮。
- `iterations/025/implementation-report.md`、`iterations/025/evidence/` 与 README/设计/API 是 B 写域；不要改 A 的 024 评审、025 设计评审/修复提示词、A 的 state 历史。源码先提交并推送，再写实施报告与 state。报告须有 `# 实施报告`、`## 状态`（真实终态）、`PIR-Checks: {"R25-1":"PASS","R25-2":"PASS"}`（未达成则如实写 FAIL/BLOCKED，不能照抄上轮）。

## 必须关闭的发现

### R25-1（AC-5/AC-6）：F-34（P1）——把资金桶准入评估、决定与写入纳入同一串行域

**问题复述（以 `9efd8dc` 为准）**：`PaperService.java:642` 先在锁外 `evaluate`，`:655-656` 才保存真实订单/创建意图，`:687` 才通过 `lockBucketForRealIntent` 取桶行 `FOR UPDATE`，并复用锁前 `AdmissionResult.snapshot()`。`RealExecutionPermitService.issue/consume` 可先持桶行 `FOR SHARE` 做最终复核；写者随后拿着旧快照在排他锁处等待，目标提交后写者仍照旧落新意图。第 24 轮单加写者锁的方案不成立，**不得沿用**。

**必须做到**：

1. **建立单一桶串行门。** 按 [锁边界设计评审](lock-boundary-design-review.md) 第 1–5 节，把有效的资金桶评估/最终复核、放行/拒绝决定和所有桶占用写入放在同一个互斥域内，门持有到事务 commit/rollback。推荐事务级 advisory lock；若用桶行锁，则所有参与者统一排他、先取门、无共享锁升级、处理无桶行与 FK `FOR KEY SHARE` 交互。不得只把 `createRealSubmitIntent` 的锁往前挪一点或在锁后再补一次查询。
2. **先门后读、门后重读，不沿用旧快照。** 门前只可用于解析桶键/参数或作为可丢弃的预检；门后必须按有效桶 `(account_id, strategy_id)` 复核键并从权威表读取最新预算相关状态：`allocated_amount`、桶状态、REAL 持仓 `margin`、非终态 `position_effect=OPEN` 意图的 `est_margin`、归属集合及相关任务/持仓。最终评估/复核、放行或拒绝与写入均基于门后事实；禁止使用门前的 `AdmissionResult.snapshot()`、旧候选集合或缓存实体作为最终依据。事务隔离级别/缓存不得使门后仍读旧快照。
3. **所有入口和跨语言写者纳入同一门。** 至少重做并逐一核验：`PaperService.createOrder` 的真实订单/意图写入；`RealExecutionPermitService.issue` 与 `consume`；Python `db.py:_lock_intent_bucket/apply_perp_fill` 的成交、REAL 持仓/保证金/意图更新；以及会经 `TradeTaskService.disable` 或其他外层入口间接进入桶写入/决定的路径、人工处置、超时恢复、终态/重开、桶金额/状态/映射变更等全部实际贡献者。门必须在这些入口的第一个业务行锁之前取得；不能只在内部方法补锁而外层已持任务/账户/意图行锁。报告中给出完整“入口—桶键—门—门后重读—写入”清单，不能只列已知的 `createOrder`。
4. **规范键与锁序。** 显式 `order.allocationId`、显式 `task.allocationId`、NULL 归属回退桶、跨合约共享桶都必须解析到同一规范桶键并经同一门；无桶行时不凭空建桶，也不能留下“无行评估后桶行才创建”的竞态。多桶事务先按固定全序取得全部门键；取得门前不得持可能成环的业务行锁；门内不得调用外部 HTTP 等阻塞 I/O。死锁或取门超时须失败关闭、无副作用，并保持现有 `LOCK_TIMEOUT_SQL` 等超时语义。
5. **确定性并发证据。** 用真实 PostgreSQL 隔离库和屏障/钩子（不得用 `Thread.sleep` 或固定延时）覆盖：
   - 目标 `issue`/`consume` 先持门、`createOrder` 写者后到：写者先在门前等待，目标提交后写者重读最新占用，桶满则拒绝、仍有余额则放行；包含桶满拒绝和余额尚可放行两种结果，证明不会按旧快照继续落意图。
   - 写者先持门、目标后到：写者提交后目标读到新占用并重算拒绝/放行。
   - 两个同桶并发写者（至少两个真实 `createOrder`，及 REAL 持仓写入）：最终桶内 `sum(margin)+sum(est_margin)` 不超过 `allocated_amount`，不得两笔都通过旧占用。
   - 显式订单桶、显式任务桶、NULL 回退桶、跨合约同桶、有效桶与身份桶并存、无桶行边界分别验证同一门/锁边界。
   - Java 写者与 Python `apply_perp_fill` 混合、Java `issue`/`consume` 与 Python 写者并发：证明门跨 Java/Python 生效。覆盖新开持仓、增加已有持仓保证金、终态/重开等实际贡献变化。
   - 至少一个针对本轮原始 F-34 反例的确定性用例须在旧实现 `9efd8dc` 上失败、修复后通过；只覆盖“写者先持锁”方向的旧测试不算。报告给出门后重读/无旧快照的源码行级说明和锁边界表。
6. **文档与回归。** 更新设计/API 中仍描述旧锁序、桶共享锁或“评估后加锁即可”的段落，写清门、规范键、锁序、所有入口及无桶行/重开边界。保持 `F-29` 全解析链许可、`F-35` 唯一成交计量、`F-36` 锁后时钟、`F-38` history 游标和 `F-39` 条件 CAS 的既有通过证据；保留 D3 仅本交易、不扩大归属、不改桶预算口径。不得把未真实下单写成 AC-7 或真实成交验证。

### R25-2（AC-5/AC-6）：F-40（P2）——唯一约束 fallback 的 `BOOKING_HELD` 仍可覆盖人工终态

- **问题**：`runtime/python/tradepulse_runtime/execution_engine/db.py:2053-2082` 的 `_mark_intent_booking_held` 在唯一约束冲突导致 `conn.rollback()` 后，以回滚前读到的 `current_state` 判断分支，非终态分支调用 `update_submit_intent(... state="BOOKING_HELD", ...)` 却没有预期状态。回滚释放行锁后，另一事务可把该意图推进到 `MANUAL_REVIEW` 或 `REJECTED`；该更新会覆盖人工终态。`MANUAL_REVIEW` 等人工决定状态也不得被该自动降级逻辑当成普通非终态覆盖。
- **必须做到**：
  1. 所有会写入 `BOOKING_HELD` 的分支改为明确允许来源状态的条件更新（例如只允许从锁内读取且仍有效的普通非人工非终态迁移），影响 0 行则回滚/返回失败且不覆盖；必须覆盖 `db.py:2250-2267` 的唯一约束 fallback 路径，不能继续用回滚前缓存的 `current_state` 做无条件覆盖。
  2. 任何分支都不得把 `MANUAL_REVIEW`、`REJECTED`、`FILLED`、`CANCELED` 或其他人工终态/已绑定结果降级为 `BOOKING_HELD`，也不得自动重发、重复入账或丢失原始回执（允许的审计字段更新仍须条件 CAS）。
  3. 补真实 PostgreSQL 并发时序测试：回滚与另一事务写入人工终态交错，旧实现覆盖新实现 0 行不改；合法普通非终态仍能按预期进入待人工处置并保留相关审计信息。报告给出旧实现失败证据与修复后通过日志。保留 R24-2 已通过的 F-39 `_bind_venue_order` 条件 CAS 行为。

## 交付与验证

- 运行相关 Java focused 与必要的全量/隔离 PostgreSQL、Python focused/集成/全量、Web 回归（若触及 Web/共享合同），保存原始命令和日志到 `iterations/025/evidence/`。新增并发测试须是真实数据库/真实事务时序，给出旧 `9efd8dc` 上关键失败断言、修复后输出以及最终桶占用的实际数值。不得只凭全绿或测试数掩盖未证明的锁边界。
- 源码提交并推送到 `features/261213-trend-smc-full-chain` 后再写 `iterations/025/implementation-report.md` 与证据，更新 `state.yaml` 的 B 字段：保持 `iteration: 25`，设 `phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`，将 `workspace.current_revision` 指向本轮送审源码提交，`artifacts.repair_prompt` 保持 `iterations/025/repair-prompt.md`，`artifacts.implementation_report` 指向 `iterations/025/implementation-report.md`（`artifacts.review_report` 仍指 `iterations/024/review-report.md`），并在 `next_action` 说明等待 A 复核；不要改 `history` 长度或 A 的评审结论。
- 保持所有真实执行默认关闭、无真实凭据/真实订单，交回 A。第 25 轮不以“再补一个锁/再补一层测试”交回；若无法在当前实现上证明 I1–I5 与 R25-1 验收矩阵，须如实 FAIL/BLOCKED 并说明具体缺口，不得降标准或把未完成项写成通过。
