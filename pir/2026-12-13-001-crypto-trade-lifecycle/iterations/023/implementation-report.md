# 实施报告

## 状态
COMPLETED
PIR-Checks: {"R23-1":"PASS","R23-2":"PASS"}
PIR-Inflight: []

- 任务：`2026-12-13-001-crypto-trade-lifecycle`，第 23 轮（R23-1 / AC-5、R23-2 / AC-6）
- 执行者：B（ZCode 主会话负责设计、派工、执行验收与关键复跑；`implementer` 子智能体按文件范围实施）
- 派工提示词：`iterations/023/repair-prompt.md`（`Prompt status: READY`，`PIR-Iteration: 23`）
- 来源评审：`iterations/022/review-report.md`（`CHANGES_REQUESTED`，80/100；F-29 残余、F-34、F-37 阻断，F-35、F-36、O-7 同链路修复）

## 摘要

第 23 轮关闭第 22 轮独立评审的全部阻断与同链路发现：

- **R23-1（AC-5）**：F-29 残余——新增账户级执行模式事务咨询锁 `ExecutionModeLock`（key=`0x545045584D4F0000+accountId`），写者 `ExecutionModeService.upsert` / `ExecutionModeGuard.forceManualForAccount` / `forceManualForScope` 排他，issue/consume 在 `trade_tasks FOR SHARE` 后、意图/其它门禁行前共享；阶段 A、签发、消费统一使用完整解析链 `EXACT→STRATEGY→INSTRUMENT→ACCOUNT_DEFAULT→DEFAULT`，gate v3 `executionMode` 改为 `{effective,chain}`，OPEN 比较整段、CLOSE 跳过。F-34——回退资金桶统一按 `task.accountId/task.allocationId/task.strategyId` 归属统计，纳入 `trade_task_id IS NOT NULL` 的 NULL allocation OPEN 意图与 REAL 持仓（含跨合约共享回退桶），签发/消费锁序与候选集合复核包含这些行，非本桶/无任务不猜。F-36——consume 先做时间无关结构校验，取齐所有门禁行锁后统一取最新 `now` 再判定许可过期/行情新鲜度/`ordersDayStart`/claim。O-7——设计/API/Web 补齐 `ADMISSION_CONSUME_UNAVAILABLE`、`PERMIT_CONSUMED_NOT_SENT` 语义、客户端行为与映射同步说明。
- **R23-2（AC-6）**：F-37——V70 迁移增加 `MANUAL_REVIEW`、`submit_prepared_at`、`submit_started_at` 与兼容回填；提交改为两阶段持久化（同事务 `orders NEW→SUBMITTED` + `submit_prepared_at` 提交 → 独立 CAS `SENDING→UNKNOWN` + `submit_started_at` 提交 → 唯一 POST），prepared 后 60 秒未启动本地收敛 `REJECTED/SUBMIT_NOT_STARTED`，UNKNOWN 超过 `TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC`（默认 3600 秒）转确定性人工终态 `MANUAL_REVIEW` 并写入可核验证据，提供公开函数 `resolve_manual_review_intent(not_submitted|bind)` 零外部写闭环，不自动重发、不再有永久 UNKNOWN。F-35——fills 满页父窗只拆分不计页，叶子窗口按 `tradeId`（缺失用确定性行键）唯一计量，`scan_version=2` 兼容旧 scan 清零虚高计数；history 提前停止要求页非空/全 dict/cTime 非 bool 正整数/新→旧非递增且最老 `< created_at - 300000ms`，否则继续翻页；记录真实隔离库慢满页延迟实测。

主会话串行复跑结果（B 自验）：Java focused 70 例全通过；Python focused 237 例通过；隔离 V70 PostgreSQL 集成 55 例全通过（既有 F-32/F-25/F-33 共 36 例保持通过，新增 R23 19 例）；Python 全量 1202 passed / 3 skipped / 0 failed；Web `node --test` 465 tests（464 pass / 0 fail / 1 skip），`tsc`、`eslint`、生产构建通过；Java 全量 1509 run / 0 fail / 0 error / 0 skip，BUILD SUCCESS（32:45），exit=0；离线全链 13 场景 215 项检查通过（详见「实际命令与结果」）。新增关键测试均在旧实现快照上失败：Python R23 集成 19 例中 15 failed / 4 passed；Java 旧快照 165 例中 14 failures + 6 errors（覆盖 F-29/F-34/F-36/V70/MANUAL_REVIEW）。本轮未触碰 AC-7，未连接真实交易所/测试网，未使用真实凭据或发送真实订单，真实提交开关保持默认关闭；AC-7 保持 `UNVERIFIED`。

## 工作区与基线

- 任务 ID / 批次路径：`2026-12-13-001-crypto-trade-lifecycle` / `pir/2026-12-13-001-crypto-trade-lifecycle`
- 仓库根：`/root/workspace/projects/trade-pulse`；分支 `features/261213-trend-smc-full-chain`；远端 `origin`；上游 `origin/features/261213-trend-smc-full-chain`
- 提示词基线/开工前拉取：本地 `69d510b66f2071d066f1fd76da43ab9fd766ca35` → 远端 `f42ae4530eb6330b411572e48416623155e6bf20`（`git pull --ff-only` 快进；新增 A 第 22 轮评审报告、独立证据、第 23 轮修复提示词与 `state.yaml` A 字段，均为批次文档，未改源码）。拉取后本地与远端一致（0 ahead / 0 behind）。
- 当前版本：源码提交 `c43528f1002ea0f11b16b4eb4c2e3a1b00a5ccdd`（本轮提交并推送；其后的 PIR 文档提交不改源码）。
- 已有未提交文件：既有未跟踪 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`，未触碰、未提交；`state.yaml` 仅更新 B 字段。
- 本轮负责源码修改：28 个文件，全部在授权路径 `apps/web/`、`tradepulse-bootstrap/`、`runtime/python/`、`docs/superpowers/specs/`、`docs/superpowers/api/` 内；未改动 `scripts/e2e/`、历史迁移、既有 P0 行为。
- 生成的 PIR 文档：本报告；`iterations/023/evidence/` 下证据文件（见「实际命令与结果」）；`state.yaml` B 字段。
- 环境：本机 4 vCPU / 16 GB，与常驻服务共用，重型命令串行。隔离 PostgreSQL 容器 `tradepulse-r23-b-pg`（`postgres:16-alpine`，仅 `127.0.0.1:55433`，一次性测试口令），以 psql 按版本顺序应用 `V1..V70`（70 个迁移，含旧实现核对用克隆库 `tradepulse_r23old`）；Java 测试使用 Testcontainers；全部测试凭据为一次性假值、加密替身/回环 HTTP 假服务，不访问真实交易所，不使用真实凭据。

## 提交与推送

- 仓库/分支/远端/上游：`trade-pulse` / `features/261213-trend-smc-full-chain` / `origin` / `origin/features/261213-trend-smc-full-chain`。
- 开工前拉取：`git pull --ff-only`：`69d510b` → `f42ae45`，快进成功，仅新增第 22 轮评审与第 23 轮派工文档，无源码冲突。
- 源码提交：`c43528f1002ea0f11b16b4eb4c2e3a1b00a5ccdd`（`2026-12-21 20:16:34 CST`，28 个文件，`+4966/-316`）；提交前 `git fetch origin` 本地/远端同为 `f42ae45`。
- 推送与核对：`git push origin features/261213-trend-smc-full-chain`（快进，未强制/未绕过钩子）→ `f42ae45..c43528f`；`git rev-parse HEAD` = `c43528f1002ea0f11b16b4eb4c2e3a1b00a5ccdd`；`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` = `c43528f1002ea0f11b16b4eb4c2e3a1b00a5ccdd`；`git rev-list --left-right --count HEAD...@{u}` = `0 0`；`git status --short --untracked-files=all` 仅剩批次文档与既有未跟踪 `r13` 证据。
- 剩余未提交源码：无（`workspace.current_dirty_files: []`）。
- 批次文档提交：按本轮交接需要与第 22 轮既有方式，由 B 将本报告、证据与 `state.yaml` B 字段提交并推送到同一远端分支，便于独立 A 拉取评审；其 SHA 见 `git log`（报告无法写入自身提交 SHA），不改源码。

## 修改文件

共 28 个文件（全部在授权路径内；SHA-256 为提交时工作区字节摘要）：

| 相对路径 | 归属与内容（增/删） | SHA-256 |
|---|---|---|
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/ExecutionModeLock.java` | T-01，新增 49 行：账户级执行模式咨询锁（排他/共享，`pg_advisory_xact_lock*`） | `ae0c1d875da9e994a9cee941e25176679da49012481a417d058f640cfabf0014` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/ExecutionModeService.java` | T-01，+4：`upsert` 事务最前面取排他锁 | `8c3f2afcf3784a134c18a419a70071181241acd2f96c9366476a9f0c1ef5217d` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/ExecutionModeGuard.java` | T-01，+8：`forceManualForAccount` / `forceManualForScope` 取排他锁 | `9e6969d80c418cc28c29a25c8c783e4f01d7a090b1761fc30936e073053d4476` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/repo/ExecutionModeRepository.java` | T-01，+5：`findByAccountIdForShare` 按 id 锁定账户全部执行模式行 | `63229259627e44029dbcff2de6f8b06f4a861c14b432ce5a68431e3cf89a889a` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/AdmissionEvalContext.java` | T-01，+182/−26：`ExecutionModeResolution/Layer` 解析链；`LockedInputs` 携带 resolution；归一化十进制字符串 | `ca416c72eb6c0803a12414c9d9b3f718d99fcb42ee6a9a9ad7fca9d196794a9b` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RealExecutionAdmissionService.java` | T-01，+145/−61：F-34 桶归属统一（未锁/锁内/查询）；阶段 A 录制解析链；`MANUAL_REVIEW` 待核对集合 | `2f6cf3953694b504b4ee94dc79add6c3ef30a4ab80bb9a3984b52c5ddcc3ca3e` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RealExecutionPermitService.java` | T-01，+156/−105：issue/consume 咨询锁、全行解析链/gate 比较、F-34 候选/持仓锁与复核、F-36 锁后 `now`、`MANUAL_REVIEW` 集合 | `fdf79f629c38b42f74930aa7705bde6e291a66524e64ae12bb37cfbfafdae1b3` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/domain/OrderSubmitIntent.java` | T-01，+2：`STATE_MANUAL_REVIEW` | `9780ad45a787a779093935223cecbea9457067d1164fa49ba4241deee16f4783` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/repo/OrderSubmitIntentRepository.java` | T-01，+61/−8：`findOpenBudgetIntentIds` 纳入 NULL allocation 归属；`findOpenBudgetIntentsByBucket` | `7fcf2f45b994e329e7f687c3d092ff36daaeb65ffbef34b68b33aeab25912f66` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/repo/PositionRepository.java` | T-01，+42：`findGatePositionsForShareWithBucket` / `findByBucketAttribution` | `4fb81e7d2253968e3c3ff7eff6099d3807968bb60f0064e8dc7f73b47a62baf2` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java` | T-01，+5/−4：`MANUAL_REVIEW` 纳入停用并平仓阻挡与日志/令牌撤销 | `d07210dea690326b3e9021be70c93679d753aa23521cb6262d20bacf5b6c45c5` |
| `tradepulse-bootstrap/src/main/resources/db/migration/V70__real_execution_submit_phase_manual_review.sql` | T-01，新增 24 行：状态约束加 `MANUAL_REVIEW`、新增提交阶段列、兼容回填 | `ea9fc627e2b91ca4e74e5e524e501461bd86c2d25ed2e3b1cf2e2456395a3d2f` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/execution/RealExecutionPermitInterleavingIntegrationTest.java` | T-01，+494：F-29/F-34 真库确定性交错与咨询锁测试 | `21d65b7c3b9b4a92e9ca736b957ec994115f9681d4dbe50d9141db948c22a82e` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/execution/RealExecutionPermitFreshnessIntegrationTest.java` | T-01，+155：F-36 临界到期与锁等待时钟测试 | `01a8d31e3b89baaf4cf346ae4345664ccf4b63399924e5eb9016c233f79f384e` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/execution/DeepcoinRealExecutionIntegrationTest.java` | T-01，+31/−8：`MANUAL_REVIEW` 待核对/停用及 gate v3 新形状断言 | `479d639feec97368a93d515a102203ad3327afb3afbc9553b67b02d4e1ba5150` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/execution/support/RealExecutionFixtureService.java` | T-01，+133：跨合约同策略/新策略桶任务、任意任务意图/持仓夹具 | `bc66cec19a7916e61907ede05c694f08c30e05279e3c197a447cfed4f2b22032` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/ExecutionModeAndTagTest.java` | T-01，+7/−3：构造器注入锁更新 | `a540b6f39b7e7c9e49fa01512454f384647b4cf2e61477defcd459bc23e51f07` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/ExecutionModeGuardTest.java` | T-01，+4/−1：构造器注入锁更新 | `1dbdb4a6b39562940496d6819549b85d804e1bb285a47d06190220f89b297f6b` |
| `runtime/python/tradepulse_runtime/execution_engine/db.py` | T-02，+172/−1：提交阶段/人工处置 CAS 辅助、MANUAL_REVIEW 冲突阻挡、列扩展 | `f2040c71d9814a053eb835d2d23632ef62f62f250083fe369731cbeb95e88ce0` |
| `runtime/python/tradepulse_runtime/execution_engine/real_execution.py` | T-02，+491/−47：两阶段提交、prepared 收敛、MANUAL_REVIEW 证据/人工动作、F-35 唯一计量/scan_version/history 边界、延迟 | `112d91893cf064d5c9216cb7e09ea04968df3e838400d2937fb08135fb7d068d` |
| `runtime/python/tests/test_real_execution_state_machine.py` | T-02，+1195/−11：F-37/F-35 状态机单测与既有用例适配 | `d38c7647d6f20556cf26e662d744d6ac4181029a23ce4526527e58fae0fb104d` |
| `runtime/python/tests/test_real_execution_integration.py` | T-02，+1257/−1：F-37 故障注入/人工处置、F-35 计量/history/延迟集成，保留既有 F-32/F-25/F-33 | `61f66f6ca2a99580727c86489d4855832652d5bfc3ff25c390828eab27923c01` |
| `apps/web/src/features/trades/types.ts` | T-03，+1：`SubmitIntentState` 增加 `MANUAL_REVIEW` | `c51e6fd3ae0f17ac86c95d6f24820ab52dddcbc9509cab9d6c604f78ff3c341a` |
| `apps/web/src/features/trades/executionFormat.ts` | T-03，+7/−1：状态文案注释与 `MANUAL_REVIEW` tone=danger | `7879fdaebc994a879c6f579451c6ddda342b421b15b0308b71459ec1afabd66c` |
| `apps/web/src/shared/enumLabels.ts` | T-03，+6：4 个新原因码与 `MANUAL_REVIEW` 中英标签 | `3dbfa6976462397af842d0896ce78f944dbefe8b8ae5b8b0fe285554ae031744` |
| `apps/web/tests/realExecution.test.ts` | T-03，+21：覆盖新状态/新原因码中英文与 tone | `1549209a7814d3da2e4e187d94bbaab698c8682db817bc1d57bd2e20a9e0f785` |
| `docs/superpowers/specs/2026-12-20-deepcoin-perpetual-real-execution-design.md` | T-03，+183/−15：§4.3/§4.4 V70/状态机/故障矩阵/人工动作、§8/§9/§12/§14/§16/§17 同步、§18 第 23 轮修复与 O-7 | `7f0cb21b816fc612549026eca3f9a33c96b2d451ac4b97241470b05a48a4172d` |
| `docs/superpowers/api/2026-12-20-deepcoin-perpetual-real-execution-api.md` | T-03，+126/−24：§2.4/§4/§4.1/§5/§6/§7/§10/§11 更新、§11.5 O-7、§12 第 23 轮契约 | `980c4afa420827bf83c304195af4925a854b0a1569e947641ee695465e9a45bb` |

未改动：`scripts/e2e/`、`runtime/python/tradepulse_runtime/execution_engine/admission_api.py`、Java 迁移历史（最高新增 V70）、`tradepulse-bootstrap/scripts/create_runtime_executor_role.sql`、`state.yaml` 以外 PIR 历史文件、既有未跟踪 `r13-2...` 文件。

## 关键决策

1. **F-29 残余：全解析链纳入同一锁域与 gate 比较。** 新增 `ExecutionModeLock`，命名空间 `0x545045584D4F0000+accountId`；写者（`ExecutionModeService.upsert`、`ExecutionModeGuard.forceManualForAccount` / `forceManualForScope`）在事务最前面取排他 `pg_advisory_xact_lock`；issue/consume 在 `trade_tasks FOR SHARE` 之后、意图/其它门禁行之前取共享 `pg_advisory_xact_lock_shared`，锁序保持 `trade_tasks → 咨询锁 → 意图/门禁行`，无反向等待。`AdmissionEvalContext.ExecutionModeResolution` 按 `EXACT→STRATEGY→INSTRUMENT→ACCOUNT_DEFAULT→DEFAULT` 解析，`chain` 只记录实际参与层直到首个命中（全缺席追加 `DEFAULT` MANUAL/3/false）；阶段 A 录制、issue 锁定账户全部 `execution_modes` 行重建并比较、consume 比较 gate v3 `executionMode` 整段（OPEN）；无影响下层/无关行变化不使旧许可失效；CLOSE 跳过 `executionMode` 比较。gate v3 形状改为 `{effective:{scope,mode,maxNotionalPerOrder,maxAutoOrdersPerDay,acknowledgedRisk},chain:[...]}`，maxNotionalPerOrder 为去尾零 plain string；旧平铺 v3 快照 fail-closed。
2. **F-34：回退桶 NULL allocation 归属统一。** 桶内占用统一口径：意图/持仓必须 `trade_task_id IS NOT NULL`；显式 `allocation_id=bucketId` 计入；`allocation_id IS NULL` 仅当 task 与桶同 `accountId` 且（`task.allocationId=bucketId` 或 `task.allocationId IS NULL && task.strategyId=bucket.strategyId`）计入。未锁准入（`bucketUsedMarginUnlocked`）、阶段 B/签发/消费（`bucketUsedMarginLocked`）、候选查询（`findOpenBudgetIntentIds`/`findOpenBudgetIntentsByBucket`）、持仓锁查询（`findGatePositionsForShareWithBucket`）同口径；含跨合约共享同一回退桶的 NULL 归属 OPEN 意图与 REAL 持仓（仅 `margin` 求和），非本桶/非本任务/无任务不猜不重复；签发/消费对 bucket 候选集合加锁前后及锁桶行后复核 `BUCKET_BUDGET_EXCEEDED`；`bucket` gate 形状不变。
3. **F-36：锁后统一取时钟。** consume 先做时间无关结构校验（token/撤销/已消费/PENDING），再把全部门禁行锁（`accounts→…→execution_modes→positions`）取齐，随后统一取 `Instant now = Instant.now(clock)`；`validatePermit` 过期判定（`expires_at <= now` 即过期）、行情新鲜度、`ordersDayStart(now)`、当日订单计数与 `claimPermitForSending(intentId, now)` 全部使用同一最新 `now`。锁前捕获时钟不再用于过期判定。
4. **F-37：两阶段提交与有界人工终态。** V70 增加 `MANUAL_REVIEW`、`submit_prepared_at`、`submit_started_at`；旧 `UNKNOWN` 及非 `NEW` 订单旧 `SENDING` 两列回填 `COALESCE(..., last_submitted_at, updated_at)`，旧 `SENDING+NEW` 保留空。发送顺序：同一事务 `mark_submitted`（orders NEW→SUBMITTED）+ `mark_submit_prepared` 提交 → 独立事务 CAS `mark_submit_started`（SENDING 且已准备且未开始 → UNKNOWN + `submit_started_at` + `SUBMIT_IN_FLIGHT`）提交 → 仅 CAS 成功才唯一 POST → Accepted/Rejected/Unknown 仅在意图仍 `UNKNOWN` 时落库。prepared SENDING 满 60 秒由 `reject_prepared_sending_intent` 与订单同事务收敛 `REJECTED/SUBMIT_NOT_STARTED`，零 POST；旧/已开始 SENDING 保留 60 秒超时→UNKNOWN。UNKNOWN 期限检查先于退避与扫描，超过 `TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC`（默认 3600 秒，非法/<=0 回退默认；基准 `submit_started_at→last_submitted_at→created_at`）CAS 为 `MANUAL_REVIEW`，写 `last_reason=SUBMIT_UNCERTAIN_MANUAL_REVIEW` 与 `raw_last_response.manual_review` 证据（clOrdId/instId/三个时间/send_attempts/unknown_scan 快照/exchange_match_found=false/next_actions），订单条件推进 `NEW→SUBMITTED` 不覆盖终态；自动对账不再处理。人工闭环 `resolve_manual_review_intent`（公开 Python 函数，非新增 REST）：
   - `not_submitted`：校验 `MANUAL_REVIEW`、无 `venue_order_id`、`filled_contracts=0`，CAS REJECTED + 订单 REJECTED（`MANUAL_REVIEW_NOT_SUBMITTED`），零外写；
   - `bind`：只读 `get_order` 校验 `ordId`/clOrdId/instId/side/posSide/ordType/sz 身份后 CAS OPEN 并绑定 `venue_order_id`，订单条件推进 SUBMITTED，后续正常对账吸收成交；
   - 输入/状态/前置条件错误抛 `ValueError`；凭据不可用/读失败/无单/身份不匹配/并发 CAS 0 行/唯一约束冲突抛 `RuntimeError`，全部回滚零外写。
5. **F-35：唯一成交计量与 history 边界。** `unknown_scan.scan_version=2`；fills 满页父窗只拆分不计入 `rows_scanned`，只在叶子窗口（非满页）按唯一 `tradeId` 计数（缺失/空用整行确定性 JSON 键），同一窗口重复 tradeId 去重；真实唯一成交超过 `MAX_FILL_ROWS` 仍 fail-closed `PAGINATION_INCOMPLETE` 并退避。旧 scan（无版本/<2）载入清零 `rows_scanned`、保留窗口栈/游标/页码/失败计数并升级 v2。history 提前停止仅在满页且页非空、全 dict、每行 `cTime` 存在非 bool 可解析为正整数、新→旧非递增（相等允许）、最老 `< created_at - 300000ms` 时允许，否则继续 `after` 翻页直到非满/游标耗尽/页上限。
6. **O-7 与 Web 同步。** 设计/API 明确 `ADMISSION_CONSUME_UNAVAILABLE`（consume 结果不确定；Python 先原子拒绝，若 CAS 0 行且同一 token 已消费 SENDING 则同认领继续发送，否则回滚不发送；客户端不得展示成功，同一已拒绝订单不直接重试）与 `PERMIT_CONSUMED_NOT_SENT`（许可已消费但订单仍 NEW/从未发送，本地原子收敛 REJECTED，零外写，不重试该意图）的语义、客户端行为与既有映射；Web 新增 `MANUAL_REVIEW` 状态（zh 待人工处置/en Manual review required，tone=danger）与 4 个新原因码映射。

## 授权与排除范围

- 全部源码改动处于提示词授权路径内；未修改历史迁移、`scripts/e2e/`、`runtime_executor` 角色权限脚本、无关产品代码；未删除/覆盖既有未跟踪 `r13-2-indicator-ref-attempt-4.txt`。
- 未触碰 AC-7：未连接真实交易所/测试网，未使用真实凭据/真实资金，未发送真实订单；真实提交总开关（Java/Python）保持默认关闭。所有证据来自测试凭据、加密替身、回环 HTTP 假服务、MockWebServer 与隔离 PostgreSQL。
- 未修改 `state.yaml` 的 A 字段/历史；仅更新 B 字段。

## 本轮必达结果自验

### R23-1（AC-5）：执行模式回退层同锁保护、NULL 回退桶归属、锁后时钟与 O-7 契约

| 项 | 代码/文档位置 | 测试与实测 | 结果 | 证据 |
|---|---|---|---|---|
| R23-1.1 修 F-29 残余 | `ExecutionModeLock.java:20-47`；`ExecutionModeService.java:88`；`ExecutionModeGuard.java:78,116`；`ExecutionModeRepository.java:29-30`；`AdmissionEvalContext.java:78-170`；`RealExecutionPermitService.java:225,543,366-370,682-686,406-413,923,1378-1405`；`RealExecutionAdmissionService.java:306-315`；设计 §4.3/§18.1/§18.2；API §4.1/§11/§12.1/§12.2 | Java focused 70 例；新测试 `RealExecutionPermitInterleavingIntegrationTest#fallbackInstrumentMode_invalidatesIssuedPermit_andReAdmissionReflectsNewMode:841`、`#fallbackAccountDefaultMode_invalidatesIssuedPermit_andReAdmissionReflectsNewMode:878`、`#phaseA_fallbackModeChanged_issueRejected:919`、`#exactModePresent_lowerFallbackLayerChanges_doNotInvalidatePermit:930`、`#unrelatedExecutionModeRows_doNotInvalidatePermit:953`、`#closePermit_afterModeChange_consumeStillAllowed:976`、`#closePhaseA_modeChanged_issueAndConsumeStillAllowed:993`、`#upsertWaitsForPermitSharedModeLock_thenCommitsNewMode:1013`、`#consumeWaitsForExclusiveModeLock_andRejectsChangedMode:1049`；旧实现上关键“回退层变更拒绝”断言失败（gate 新形状/行为不符） | PASS | `r23-main-java-focused.txt`、`r23-main-java-full.txt`、`r23-main-java-oldcheck.txt` |
| R23-1.2 修 F-34 | `RealExecutionAdmissionService.java:1012-1240`；`OrderSubmitIntentRepository.java:88-149`；`PositionRepository.java:66-113`；`RealExecutionPermitService.java:240-254,287-296,345-352,552-566,600-606,662-670,1099-1140`；设计 §18.3；API §4.1/§6/§12.3 | 新测试 `RealExecutionPermitInterleavingIntegrationTest#fallbackBucket_nullAllocationIntent_reservesBudget_forNextAdmission:1096`、`#fallbackBucket_nullAllocationPositionMargin_reservesBudget:1108`、`#fallbackBucket_crossContractNullPosition_reservesBudget:1119`、`#fallbackBucket_nullAndExplicitAllocation_mixedCountsOnce:1136`、`#fallbackBucket_otherBucketIntents_notCounted:1159`、`#fallbackBucket_nullIntentInsertedAfterIssue_rejectsConsume:1179`、`#fallbackBucket_nullPositionInsertedAfterIssue_otherContract_rejectsConsume:1191`、`#fallbackBucket_bucketLockWait_committedNullIntent_rejectsConsume:1204`、`#fallbackBucket_closePermit_allowed_evenWhenNullIntentOverBudget:1248`、`#phaseA_nullIntentInserted_issueRejected:1265`；外部写计数均断言 0 | PASS | 同上 |
| R23-1.3 修 F-36 | `RealExecutionPermitService.java:816-843,590,700-705,756-758,801`；设计 §18.4；API §4.1/§12.4 | 新测试 `RealExecutionPermitFreshnessIntegrationTest#consume_atExactExpiry_rejected:450`、`#consume_waitingOnAccountLock_clockPassesExpiry_returnsExpired:462`、`#consume_waitingOnExecutionModeLock_clockAdvancesPastExpiry_returnsExpired:506`；旧实现上两个锁等待时钟推进用例失败，精确到期用例旧实现本就能拒绝（回归保留） | PASS | `r23-main-java-focused.txt`、`r23-main-java-oldcheck.txt` |
| R23-1.4 O-7 | 设计 §18.6；API §11.5；`apps/web/src/shared/enumLabels.ts:239-247`、`apps/web/tests/realExecution.test.ts:243-244` | 文档明确两码触发/行为/重试建议；Web 既有两码映射覆盖经 `ORDER_REJECT_REASON_LABELS` 展开；node 测试断言通过 | PASS | `r23-main-web-node-test.txt`；文档 diff |

### R23-2（AC-6）：F-37 提交恢复闭环与 F-35 计量/history/延迟

| 项 | 代码/迁移位置 | 测试与实测 | 结果 | 证据 |
|---|---|---|---|---|
| R23-2.1 修 F-37（两阶段/人工闭环） | `V70__real_execution_submit_phase_manual_review.sql`；`db.py:1756-1920,2031`；`real_execution.py:774-860,959-1235,2066-2175,2356-2485,2765-2860`；设计 §4.4；API §12.5/§12.6 | 新增单测 2861-3448 与集成 16 函数/19 例（`test_r23_prepared_commit_crash_before_start_converges_rejected_zero_post_pg:2879`、`test_r23_start_crash_before_post_escalates_manual_review_and_not_submitted_pg:2941`、`test_r23_post_timeout_accepted_then_filled_recovers_once_pg:3038`、`test_r23_post_disconnect_unaccepted_manual_review_blocks_new_open_pg:3084`、`test_r23_accepted_crash_before_persist_recovers_via_scan_once_pg:3147`、`test_r23_accepted_crash_after_persist_syncs_fill_once_pg:3198`、`test_r23_manual_review_bind_success_reconcile_fills_no_new_post_pg:3241`、`test_r23_manual_review_actions_failures_conflicts_and_exclusion_pg:3303` 等）；故障点均断言无永久 UNKNOWN、无重复 POST/成交、订单与意图一致、重启新连接可继续；旧实现上 19 例中 15 failed / 4 passed | PASS | `r23-main-python-focused.txt`、`r23-main-python-integration.txt`、`r23-main-python-full.txt`、`r23-main-python-oldcheck.txt` |
| R23-2.2 修 F-35（唯一计量/history/延迟） | `real_execution.py:1899-1965,2240-2350`；`db.py` 列/scan 支持；设计 §4.3/§12/§16.3/§18.5；API §12.8 | 新增单测 3449-3923（唯一计数、旧 scan、父页重复、跨边界、真实超限、cTime/乱序/时钟余量、延迟）与集成 `test_r23_legacy_scan_version_resets_rows_scanned_and_recovers_pg:3474`、`test_r23_duplicate_parent_fills_not_counted_toward_limit_pg:3530`、`test_r23_fills_cross_page_boundary_both_target_fills_booked_pg:3605`、`test_r23_large_fills_budgeted_resumable_bounded_pg:3698`、`test_r23_history_bad_c_time_or_skew_continues_to_next_page_pg:3771`、`test_r23_history_safe_old_ordered_page_stops_early_pg:3838`、`test_r23_unknown_read_failures_backoff_then_deadline_manual_review_pg:3892`、`test_r23_reconcile_round_latency_bounded_slow_full_pages_pg:3995`；旧实现 2 个 history 坏 cTime/乱序/时钟用例失败（零/乱序/余量），大 fills 用例 `950 != 350` 失败 | PASS | `r23-main-python-integration.txt`、`r23-main-python-focused.txt`、`r23-main-python-oldcheck.txt` |
| R23-2.3 不回归 P0/F-32/F-25/F-33 | 既有两阶段许可、原子拒绝、分页完整性、迟到成交、对账预算/轮转代码保留；`TradeTaskService` 仅追加 `MANUAL_REVIEW` 状态集合 | Java focused 70 例全过；Python 集成 55 例全过（含既有 36 例）；Python focused 237 例、全量 1202 passed / 3 skipped；Web 全量 464 pass / 1 skip；离线全链 215/215 | PASS | 见「实际命令与结果」及离线全链证据 |

## 实际命令与结果

全部由 B 在最终工作区（28 个源码文件定稿后）串行执行；Maven、npm build、打包与离线全链不同时运行，`PG_DSN` 指向隔离库（证据中口令打码为 `***`）。Java 测试使用 Testcontainers PostgreSQL；Alpine 镜像与回环假服务。

| # | 时间（CST） | 命令/说明 | 结果 | 证据 |
|---|---|---|---|---|
| 1 | 19:21–19:22 | `mvn -o -B -pl tradepulse-bootstrap -Dtest=ExecutionModeAndTagTest,ExecutionModeGuardTest,RealExecutionPermitFreshnessIntegrationTest,RealExecutionPermitInterleavingIntegrationTest test` | 70 run / 0 fail / 0 error / 0 skip，BUILD SUCCESS（56.08s），exit=0 | `r23-main-java-focused.txt` |
| 2 | 19:32–19:34 | 旧实现对照（Java）：`git archive d954376 pom.xml .mvn tradepulse-bootstrap` 到 `/tmp/r23-oldjava`，覆盖新 `ExecutionModeLock.java`、`OrderSubmitIntent` 常量、新测试/fixture 文件；`mvn -o -B -pl tradepulse-bootstrap -Dtest=RealExecutionPermitInterleavingIntegrationTest,RealExecutionPermitFreshnessIntegrationTest,DeepcoinRealExecutionIntegrationTest test` | 165 run / 14 failures / 6 errors（旧实现上应失败：F-29/F-34/F-36 关键行为、gate 形状、MANUAL_REVIEW/V70 状态约束）；exit=1 | `r23-main-java-oldcheck.txt` |
| 3 | 19:24–19:25 | `runtime/python/.venv/bin/python -m pytest -q -rs tests/test_real_execution_state_machine.py tests/test_deepcoin_adapter.py tests/test_admission_api.py tests/test_deepcoin_fake_server.py tests/test_real_execution_legacy_isolation.py tests/test_perp_ledger.py` | 237 passed（26.93s），0 failed，exit=0 | `r23-main-python-focused.txt` |
| 4 | 19:25–19:26 | `PG_DSN=postgresql://postgres:***@127.0.0.1:55433/tradepulse_r23b .venv/bin/python -m pytest -q -rs tests/test_real_execution_integration.py -m integration -s` | 55 passed（56.57s），0 failed，exit=0；打印延迟实测 `single-intent budget round=0.0909s calls=4; limit=4 round=0.3297s calls=16` | `r23-main-python-integration.txt` |
| 4b | 19:47 | 延迟补充测量：`PG_DSN=postgresql://postgres:***@127.0.0.1:55433/tradepulse_r23b .venv/bin/python -m pytest -q -s --durations=0 tests/test_real_execution_integration.py -m integration -k "r23_unknown_read_failures_backoff_then_deadline_manual_review_pg or r23_reconcile_round_latency_bounded_slow_full_pages_pg"` | 2 passed（2.72s 总时长）；打印 `single-intent budget round=0.0857s calls=4; limit=4 round=0.3225s calls=16`；pytest call 耗时 slow full pages=0.45s、sustained ReadFailed=0.14s（后者内部期限轮 elapsed<1.0s 断言） | `r23-main-python-latency.txt` |
| 5 | 19:26–19:30 | `PG_DSN=postgresql://postgres:***@127.0.0.1:55433/tradepulse_r23b .venv/bin/python -m pytest -q -rs` | 1202 passed / 3 skipped / 0 failed（227.83s），exit=0；3 个 skip 为既有环境跳过（chart 真实数据、runtime_sandbox 角色、ACTIVE up-bar 策略） | `r23-main-python-full.txt` |
| 6 | 19:30–19:31 | 旧实现对照（Python）：`git archive d954376 runtime/python scripts/e2e` 到 `/tmp/r23-oldpy`，覆盖本轮新测试文件；克隆隔离库 `tradepulse_r23old`；`PYTHONPATH=/tmp/r23-oldpy/runtime/python .venv/bin/python -m pytest -q -rf --tb=line -m integration tests/test_real_execution_integration.py -k r23_` | 19 例：15 failed / 4 passed（15.85s），exit=1（旧实现上应失败） | `r23-main-python-oldcheck.txt` |
| 7 | 19:34:21–20:07:06 | `PG_DSN=postgresql://postgres:***@127.0.0.1:55433/tradepulse_r23b mvn -o -B -pl tradepulse-bootstrap test`（后台任务 B-01，期间未运行其它重型命令） | 1509 run / 0 fail / 0 error / 0 skip，BUILD SUCCESS（32:45），exit=0 | `r23-main-java-full.txt` |
| 8 | 19:39–19:40 | `cd apps/web && node --experimental-strip-types --test tests/*.test.ts` | 465 tests：464 pass / 0 fail / 1 skipped（1 个既有环境跳过），exit=0 | `r23-main-web-node-test.txt` |
| 9 | 19:40 | `cd apps/web && npx tsc --noEmit` | exit=0 | `r23-main-web-tsc.txt` |
| 10 | 19:40 | `cd apps/web && npx eslint src/features/trades/executionFormat.ts src/features/trades/types.ts src/shared/enumLabels.ts tests/realExecution.test.ts` | exit=0 | `r23-main-web-eslint.txt` |
| 11 | 20:07–20:08 | `cd apps/web && npm run build` | exit=0；vite 构建成功（208 modules，仅有既有 chunk 体积提示） | `r23-main-web-build.txt` |
| 12 | 20:08:11–20:08:34 | 在 `/tmp/r23-build` 源码快照（`git ls-files` + 新增源码文件，排除 PIR；`diff -rq` 核对源码与工作区一致）执行 `mvn -o -B -pl tradepulse-bootstrap -DskipTests package` | BUILD SUCCESS（23.51s）；jar sha256 `b8900d786efe7b8faedbacb186f28fc52406419041c26cd2b6e66f3b6408361f`，复制到 `/root/.cache/pir-acceptance/r23/deploy/tradepulse-bootstrap-r23.jar` | `r23-main-chain-build.txt` |
| 13 | 20:08:54–20:15:16 | 后台任务 B-02：`runtime/python/.venv/bin/python scripts/e2e/deepcoin_real_chain_check.py --jar ... --out /tmp/r23-chain-out`（单独运行，期间无其它重型命令） | 215/215 PASS，fail=0，exit=0；独立账务 37/37 PASS，0 FAIL | `r23-main-chain-console.txt`、`r23-main-chain-report.txt`、`r23-main-chain-accounting.txt` |

## 隔离并发、故障注入与数值证据

- **Java F-29/F-34 真库交错**：覆盖回退 instrument/account default 模式变更后旧 token consume 返回 `EXECUTION_MODE_CHANGED`、重新准入反映新模式；无影响下层/无关行变更仍允许；CLOSE 签发与消费在模式变更后仍允许；写者 `upsert` 等待共享锁、consume 等待排他锁并拒绝模式变化；外部写请求计数为 0。F-34 覆盖 NULL allocation 意图占额、NULL 持仓 margin 占额、两个不同合约共享同一回退桶、NULL+显式混合只计一次、其它桶不误伤、签发后插入 NULL 意图/跨合约持仓后 consume 拒绝、持桶行锁期间提交 NULL 意图后 consume 等待并拒绝、CLOSE 不受超预算阻挡、阶段 A 插入 NULL 意图后 issue 拒绝。
- **Java F-36**：精确 `expires_at` 边界拒绝；consume 阻塞在 `accounts FOR UPDATE` 与 `execution_modes FOR UPDATE` 时推进可注入时钟过期后返回 `ADMISSION_PERMIT_EXPIRED`，意图仍 PENDING、令牌保留、`admission_consumed_at` 为空、`send_attempts=0`、无外部请求。
- **Python F-37 故障注入与人工处置**：`mark_submitted+prepared` 提交后 start/POST 前崩溃 → SENDING prepared，60 秒后本地收敛订单/意图 REJECTED `SUBMIT_NOT_STARTED`、0 POST、重启新连接；start CAS 提交后 POST 前崩溃 → UNKNOWN + `submit_started_at`、`SUBMIT_IN_FLIGHT`，0 POST，期限后 `MANUAL_REVIEW`、订单保持 SUBMITTED、证据含 clOrdId/instId/时间/send_attempts/scan 快照、人工 `not_submitted` 后 REJECTED/REJECTED、总 POST 0；POST 超时但交易所已受理并成交 → UNKNOWN 只读 fills 恢复、终态 FILLED、成交/持仓/现金一致、POST 恰 1、重复对账不重复入账；POST disconnect 未受理 → 期限后 MANUAL_REVIEW 阻挡同任务新开仓（`UNKNOWN_ORDER_PENDING`）、人工 not_submitted 后闭环、总 POST 1；Accepted 落库前/后崩溃分别经只读扫描恢复或 OPEN 同步成交，不重复 POST（共 1）；`resolve_manual_review_intent` bind 成功并随后对账吸收成交且不再发新单，错误 decision/状态/已有 venue_order_id/有成交/无 ordId/读失败/无单/ordId 或身份不匹配/唯一冲突/并发 CAS 均回滚抛错、状态不变；MANUAL_REVIEW 不被自动对账带出或再扫描，却阻挡新开仓。
- **Python F-35**：父页满页只拆分不计 `rows_scanned`；叶子唯一计数去重；跨页边界 `ts=mid` / `mid+1` 不丢不重；350 唯一成交跨轮预算续扫完成且每轮有界；旧版 scan `rows_scanned` 清零并保留窗口栈/游标/读失败后恢复；真实唯一成交超过缩小后的 `MAX_FILL_ROWS` 仍 fail-closed `PAGINATION_INCOMPLETE` 并退避；history 坏 cTime（缺失/0/负/布尔/非数字）、乱序、时钟偏差余量内均继续翻页并找到目标，安全有序且足够旧页才提前停止且不请求下一页；持续 ReadFailed 退避 5/15/60/300/900/3600s、每轮请求有界、期限到达先于退避转 MANUAL_REVIEW。
- **延迟实测**：单测（`test_reconcile_round_latency_bounded_with_slow_full_pages`，每页 10ms 延迟）`single-intent budget round=0.0967s calls=4; limit=4 full round=0.2783s calls=16`；真实隔离 PostgreSQL 集成首次 `single-intent budget round=0.0909s calls=4; limit=4 round=0.3297s calls=16`，补充测量 `0.0857s/4` 与 `0.3225s/16`；持续 ReadFailed 真实 PG 用例 call 0.14s、内部期限轮 `elapsed < 1.0s` 断言通过（pytest durations 0.45s/0.14s，见 `r23-main-python-latency.txt`）。口径为确定性慢客户端单次测量（非生产 SLO）；单轮意图数受 limit、单意图页预算与时间预算约束，时间预算在开始下一个意图前检查，避免单意图长扫描饿死领单/平仓。
- **旧实现对照边界**：Python 19 个新增/参数化 R23 集成用例中 15 个在 `d954376` 旧实现上失败，4 个通过（部分用例覆盖既有已正确行为的路径或为正向回归断言）；Java 旧快照 165 例中 14 failures + 6 errors，关键阻断行为与 gate 形状/状态约束均失败；精确到期用例在旧实现上也通过（旧代码在无锁等待时以锁前时间可正确拒绝）。旧快照为编译新测试覆盖了新 helper/常量文件，仅生产逻辑保持旧实现。

## 返工记录

- T-01 首次聚焦验证后自行调整并复跑通过；主会话在最终工作区复跑 70 例通过。
- T-02 自验期间按新语义调整两个既有状态机测试夹具（退避阶梯循环避免 1 小时默认人工期限边界误触发；history 提前停止夹具改为严格新→旧有序且早于 `created_at - 300s`），并补充 `resolve_manual_review_intent` 写事务包装；主会话复跑 focused/integration/full 均通过。
- T-03 首次交付后主会话文档复核发现 API/设计 gate 示例 `effective.scope/maxNotionalPerOrder` 与 `chain` 命中层不一致，已发回同一实施者修正并复验通过（`effective.scope=INSTRUMENT`、`"123.45"` 与 `chain` 一致）。

## 迁移与回滚

- 新增 `V70__real_execution_submit_phase_manual_review.sql`（未改历史迁移）：重建 `ck_osi_state` 加入 `MANUAL_REVIEW`；新增 `submit_prepared_at`、`submit_started_at` 及注释；旧 `UNKNOWN` 与非 `NEW` 订单旧 `SENDING` 回填两列为 `COALESCE(current, last_submitted_at, updated_at)`，旧 `SENDING+NEW` 保留空。隔离空库 `V1..V70` 干净应用，Java Flyway（Testcontainers）验证 70 个迁移成功。
- 回滚：需先人工处置/收敛全部 `MANUAL_REVIEW` 与在途 `SENDING/UNKNOWN` 意图，再按部署流程恢复旧约束并删除新列；不自动回滚数据。

## 时间

- 声明：PIR 2.3.0 派工未写时间预估区间；以下为 B 记录的实际时间。
- 开工：2026-12-21 18:42 CST（延续会话记录；设计/派工准备与 Java/Python 实施并行开始）；T-01 Java 约 18:42–19:16 CST；T-02 Python 约 18:42–19:21 CST；T-03 Web/文档约 19:28–19:38 CST；主会话验收与串行复跑约 19:20 起。
- 结束：20:19 CST。有效墙钟约 97 分钟（含等待 Java 全量约 33 分钟、离线全链约 6 分钟）。等待子代理时间与主会话验收重叠并行，已在上文台账列出。
- 超时预警记录：无（PIR 2.3.0 旧格式无 A 预估上界；实际墙钟在当日工作时段内完成，未触发检查点暂停）。
- 主要耗时去向：T-01/T-02 并行实施约 39 分钟；T-03 文档/Web 约 10 分钟（期间主会话做 Python/Java 聚焦与旧实现对照）；Java 全量约 33 分钟（与报告草稿整理并行）；Web 构建/打包/离线全链约 9 分钟；其余为核对 diff、证据脱敏与提交推送。

## 后台任务与子代理

| 编号 | 类型 | 目的与写入范围 | 启动/完成时间（CST） | 预计/实际耗时 | 状态与证据 |
|---|---|---|---|---|---|
| T-01 | implementer 子代理 | R23-1 Java（F-29/F-34/F-36、V70 与 MANUAL_REVIEW 兼容）；写 `tradepulse-bootstrap/**`（未改文档/Web/Python/脚本） | 18:42–19:16 | 约 34 分 | 已回收；B 核对 diff、复跑 Java focused 70 例；证据 `r23-main-java-focused.txt` |
| T-02 | implementer 子代理 | R23-2 Python（F-37/F-35、状态机、手动闭环与测试）；写 `runtime/python/**` 4 文件 | 18:42–19:21 | 约 39 分 | 已回收；B 核对 4 文件、复跑 focused 237、集成 55、全量 1202 pass/3 skip；证据 `r23-main-python-*.txt` |
| T-03 | implementer 子代理 | Web 状态/原因码映射与设计/API 同步；写 `apps/web/**` 与 `docs/superpowers/{specs,api}/**` | 19:28–19:38 | 约 10 分 | 已回收；B 复核 diff、复跑 node 465/tsc/eslint；证据 `r23-main-web-*.txt` |
| B-01 | 后台任务（B） | Java 全量（Testcontainers + 隔离库） | 19:34:21–20:07:06 | 32 分 45 秒 | 已回收；1509 run / 0 fail / 0 error / 0 skip，BUILD SUCCESS（32:45），exit=0；证据 `r23-main-java-full.txt` |
| B-02 | 后台任务（B） | 离线全链（回环假交易所，`/tmp` 打包 jar） | 20:08:54–20:15:16 | 6 分 22 秒 | 已回收；215/215 PASS，fail=0，exit=0；独立账务 37/37 PASS，0 FAIL；证据 `r23-main-chain-*.txt` |

送审前全部子代理与后台任务已结束，`PIR-Inflight: []`。

## 阶段进度

- 第 23 轮 B 自验：R23-1 PASS（AC-5 B 自验通过）、R23-2 PASS（AC-6 B 自验通过）；批次验收结论待独立 A 评审。
- 批次既有结论保持：P0 AC-1 至 AC-4 PASS（4/4）；P1 AC-5/AC-6 B 本轮均已提供修复与验证证据，待 A 独立核验；AC-7 保持 `UNVERIFIED`（按用户决定暂不做真实下单），整体仍以 A 评审为准。

## 相对于提示词的偏离

1. **PIR 文档提交方式**：按本轮交接需要及第 22 轮既有方式，由 B 在源码推送后提交并推送 `iterations/023/implementation-report.md`、`iterations/023/evidence/` 与 `state.yaml` B 字段到同一远端分支，供独立 A 拉取；默认 PIR 角色中批次文档由 A 收尾提交，但若 B 不提交则跨会话 A 无法取得报告/状态。未改 A 的历史字段/文件。
2. **人工处置入口**：F-37 的人工闭环实现为 Python 执行器公开函数 `resolve_manual_review_intent`（带只读查单、CAS、证据与测试），未新增 REST 管理接口或 Web 操作按钮；提示词要求“提供确定性证据/动作”，未要求新 HTTP 接口；设计/API 已明确其非 REST 性质与调用方式。
3. **旧实现对照快照**：Java 旧快照为让新测试编译，覆盖了新 `ExecutionModeLock` helper 与 `OrderSubmitIntent` 常量（不改变旧版本行为），并覆盖新测试/fixture；旧生产逻辑保持 `d954376`。Python 旧快照覆盖新测试文件，旧运行时保持 `d954376`。

## 未解决问题与风险

- AC-7 继续保持 `UNVERIFIED`：无真实交易所/测试网验证、无真实成交/资金结果；真实提交开关默认关闭，本轮通过不代表可上线。
- `MANUAL_REVIEW` 为保守的人工终态：需运维按文档调用 `resolve_manual_review_intent` 显式闭环，当前没有管理后台/CLI 封装；在人工处置前会持续阻挡该交易新开仓与停用并平仓（`UNKNOWN_ORDER_PENDING`），这是有意的 fail-closed 设计。
- 旧实现对照中 Python 4/19 新集成用例通过、Java 部分正向/不受影响层用例通过，属预期（旧实现已有部分正确行为或这些用例用于回归/正向保护）；关键阻断行为在旧实现上失败，未逐条修改旧代码以区分每条断言。
- Java 全量日志中出现的既有 `FeishuWebhookClient` 告警发送失败、测试结束后 `Surefire is going to kill self fork JVM` 提示为仓库既有测试定时器行为（第 22 轮全量日志同样存在，非本轮引入、非交易所访问）；日志中 20 处测试 Webhook 路径已在证据中打码为 `***MASKED***`，未含真实凭据。
- V70 回填 SQL 已在空库/克隆库上验证迁移可执行，但未建立专门构造历史 UNKNOWN/SENDING 行再执行迁移的自动化回填夹具；回填规则已由设计/API 与代码评审覆盖，A 可独立复核 SQL。
- 工作区既有未跟踪 `r13-2-indicator-ref-attempt-4.txt` 保持未提交，合并前仍需用户确认（见 `state.yaml` 既有 open_questions）。

## 证据边界与 A/B 区分

- 第 22 轮 A 独立评审的 Python focused 证据为 `iterations/022/evidence/review-r22-independent-python.txt`（139 passed in 31.84s，A 在独立虚拟环境复跑；A 未独立跑 Java 交错/PG 集成/离线全链）。本轮上述全部命令与结果均为 B 自验，不冒充 A 独立验证；A 第 23 轮评审应以自己拉取后的独立核验为准。
- 本机 4 vCPU / 16 GB 与常驻服务共用，重型验证全部串行；Java 测试使用 Testcontainers PostgreSQL 与 MockWebServer，Python 集成/全量使用 B 自建隔离 PostgreSQL `tradepulse-r23-b-pg`（仅 `127.0.0.1:55433`，V1..V70 全新应用）与回环假 Deepcoin/假 Java 准入，离线全链使用隔离容器 `tradepulse-r20-chain`（仅回环）与 `/tmp` 快照打包 jar。未访问真实交易所/测试网，未使用真实凭据或真实资金，真实提交开关保持默认关闭；AC-7 保持 `UNVERIFIED`。
- 旧实现对照的边界：Python 旧快照为 `d954376` + 新测试文件（克隆隔离库 `tradepulse_r23old`），Java 旧快照为 `d954376` + 新 helper 类/常量与新测试/fixture（确保测试可编译，旧生产逻辑不变）；旧实现上的通过用例属回归护栏或旧代码已覆盖的路径，未逐条改写旧实现来让所有新用例失败。

## 建议评审重点

1. F-29：核对咨询锁与现有 `trade_tasks` / 账户行锁序无死锁；确认解析链 `chain` 截断语义与“无影响层变化不失效旧 token”和“实际参与回退层变化必拒”均满足，CLOSE 豁免不误伤。
2. F-34：核对 NULL allocation 归属规则在未锁准入与锁内路径完全一致，跨合约共享回退桶、显式/NULL 混合不重不漏，`bucket` gate 形状未变。
3. F-36：核对结构校验与锁后时钟拆分后拒绝码优先级与所有 `now` 用法一致。
4. F-37：核对两阶段提交各崩溃点、prepared 60s 收敛与 start CAS 互斥、UNKNOWN 期限优先转 `MANUAL_REVIEW`、人工 `not_submitted`/`bind` 契约与证据 JSON；确认没有自动重发路径且无未覆盖的永久 UNKNOWN 分支。
5. F-35：核对叶子窗口唯一计量、旧 scan 兼容、history 提前停止严格条件与延迟实测口径。
6. 范围/安全：确认未触碰 AC-7、未使用真实凭据/真实交易所、真实开关默认关闭；核对源码提交与 PIR 文档提交范围及远端引用。
