# 实施报告

## 状态
COMPLETED
PIR-Checks: {"R22-1":"PASS","R22-2":"PASS"}
PIR-Inflight: []

- 任务：`2026-12-13-001-crypto-trade-lifecycle`，第 22 轮（R22-1 / AC-5、R22-2 / AC-6）
- 执行者：B（ZCode 主会话负责设计、派工、执行验收与关键复跑；`implementer` 子智能体按文件范围实施）
- 派工提示词：`iterations/022/repair-prompt.md`（`Prompt status: READY`，`PIR-Iteration: 22`）
- 来源评审：`iterations/021/review-report.md`（`CHANGES_REQUESTED`，76/100；F-29 至 F-33、F-26 残余、O-3 至 O-6）

## 摘要

第 22 轮修复第 21 轮独立评审的四项阻断问题和一项恢复效率问题：F-29（评估与签发是两次独立决定，签发把未经评估的新门禁写进快照）、F-30（分仓配置既不进入许可也不使旧令牌失效）、F-31（30 秒许可可越过行情新鲜期）、F-32（consume 超时后订单 REJECTED 而意图永久停在 SENDING/UNKNOWN）、F-33（UNKNOWN 恢复每轮全量重扫、读失败无退避、对账可长期占用 worker），并处理 O-3 至 O-6。

核心是两处协议收紧。**Java 侧**：内部准入改为同一请求内的两阶段——先做与原来完全一致的无锁评估（交易所只读与写副作用都在这一步），并录制读到的交易所事实；随后在**与消费完全相同的锁序**下锁定全部门禁行，用锁定行重跑同一评估函数（纯校验、不重跑写副作用、交易所事实只回放不发 HTTP），只对重评通过且行情仍新鲜的结果签发 gate v3 短期授权，令牌到期时间取「30 秒」与「签发时 K 线新鲜截止」的较小者。分仓配置进入锁序和 gate，更新接口先锁账户行；补齐评估会读而 gate 原先不覆盖的同类输入。**Python 侧**：拒绝改为「意图条件更新在前、订单写入在同一事务、影响 0 行即整体回滚」；consume 结果不确定时，只有原子确认意图仍 PENDING 才把订单与意图一起置为拒绝，发现 Java 已消费则在同一认领内继续发送（发送前复核许可未过期），后续认领遇到「已消费但从未发送」则本地收敛为一致终态，不再进入 UNKNOWN。UNKNOWN 恢复改为可续扫（游标持久化、每轮页数预算），读失败按阶梯退避，对账有每轮意图数、时间预算和轮转。

验收中 B 对自己最初设计里的两处问题做了收紧并发回返工（见「返工记录」）：「本交易意图」分段过严且锁集无界，改为只锁非终态兄弟意图并只关心待核对状态；分仓配置比较连行 id 与更新时间一起比，改为只比较生效值。

B 串行复跑结果：Java 聚焦（含跨语言契约测试）189 例全部通过，全量 1486 例全部通过（0 失败 / 0 错误 / 0 跳过）；Python 聚焦 198、隔离库集成 36、全量 1153 通过（3 个既有环境跳过）；Web `node --test` 465 tests：464 pass / 0 fail / 1 skip，`tsc`、eslint、`npm run build` 均通过；离线全链 13 个场景 215 项检查全部通过（账务独立核对 37 项全部一致）。新增的关键测试都已在 `ef0c451` 旧实现上验证会失败（Java 黑盒交错类 25 例中 20 例失败，Python 新集成用例 14 例中 9 例失败）。本轮未触碰 AC-7，未连接真实交易所，未使用真实凭据，未发送真实订单；部署级真实提交开关保持默认关闭。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle` / `pir/2026-12-13-001-crypto-trade-lifecycle`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`318c2abc8d92c2ea95e438e1770018e7c8aecc1e`（第 21 轮送审源码提交；修复提示词成文时远端为 A 的评审文档提交 `ef0c451`）
- 开工前拉取后版本：本地 `8ea987020633b2441a2096600f2a31997efd9e21` → 远端 `ef0c4517040d1d7d018231c96e32a27ef3055d98`（快进，新增 1 个提交：A 的第 21 轮评审报告、评审证据、第 22 轮修复提示词与 `state.yaml` 的 A 字段；均为批次文档，未改源码）。拉取后本地与远端一致（0 ahead / 0 behind）。
- 当前版本：`d9543760720dea51150e557558f281e76dc7656d`（本轮源码提交，已推送；其后的 PIR 文档提交不改源码）。
- 已有未提交文件：仅既有未跟踪文件 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`，未触碰、未提交。
- 本任务负责的修改文件：33 个，全部在授权路径内，见「修改文件」。
- 生成的 PIR 文档：本报告；`iterations/022/evidence/` 下 15 个证据文件（文件名见「实际命令与结果」）；`state.yaml` 的 B 字段。
- O-3 核对：B 的 Linux 工作区内 `tradepulse-bootstrap/%SystemDrive%/` 不存在（`git status --short --untracked-files=all` 无该目录）；A 评审机器（Windows）上存在 4 个未跟踪 `.db` 缓存。本轮处理见「非阻断观察的处理」。
- 环境：本机 4 vCPU / 16 GB，与常驻服务共用，重型命令串行；仓库 `target/` 下的 jar 正被常驻 JVM（pid 1985701）使用，本轮在 `/tmp` 的源码快照中打包，不在仓库内执行 `mvn package`。B 另起隔离 PostgreSQL 容器 `tradepulse-r22-b-pg`（`postgres:16-alpine`，仅绑定 `127.0.0.1`，一次性口令，已迁移 `V1`..`V69`），不触碰其它项目的容器。源码推送核对后已删除该容器与 `/tmp` 下的源码快照、旧实现快照和全链输出目录；本轮 jar 保留在 `/root/.cache/pir-acceptance/r22/deploy/`（sha256 见「实际命令与结果」第 13 条）。

## 提交与推送

- 拉取与提交的仓库：`/root/workspace/projects/trade-pulse`，分支 `features/261213-trend-smc-full-chain`，远端 `origin`，上游 `origin/features/261213-trend-smc-full-chain`。源码与批次文档同仓库、同分支，分两次提交。
- 开工前拉取：`git pull --ff-only`（2026-12-21 09:13 CST 前后）：`8ea9870` → `ef0c451`，快进成功，新增 1 个提交（A 的第 21 轮评审交付，仅批次文档），不影响本轮范围与基线，无需动作。同轮恢复（见「时间」）后未再拉取：恢复发生在收尾阶段，远端是否变化在推送前用 `git fetch` + 快进判断再提交。
- 本轮提交 SHA：源码提交 `d9543760720dea51150e557558f281e76dc7656d`（2026-12-21 12:33:47 +08:00，33 个文件，+5435/−495）；PIR 文档提交（本报告、15 个证据文件与 `state.yaml` 的 B 字段）在其后单独提交，SHA 见 `git log`（报告无法写入自己所在的提交）。
- 源码推送命令与结果：提交前 `git fetch origin` 后本地与远端同为 `ef0c451`（0 ahead / 0 behind）；`git add` 逐个暂存 33 个文件（`git diff --cached --name-only` 为 33 个，无 `pir/`）；`git push origin features/261213-trend-smc-full-chain` → `ef0c451..d954376`，快进推送成功（未用强制、未绕过钩子）。核对：`git rev-parse HEAD` = `d9543760720dea51150e557558f281e76dc7656d`；`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` = `d9543760720dea51150e557558f281e76dc7656d`；`git rev-list --left-right --count HEAD...@{u}` = `0 0`；`git status --short --untracked-files=all` 只剩批次文档与既有未跟踪文件。
- 仍未提交的源码文件及归属：无（33 个源码文件全部进入上述提交；`workspace.current_dirty_files` 为 `[]`）。
- 批次文档的提交情况：按本轮生效提示词「交付、提交与报告」第 3 条，由 B 把 PIR 文档提交并推送到同一远端分支。这与 PIR 3.3.0 的默认规则（批次文档由 A 在评审结束后提交）不同，原因与处理见「相对于提示词的偏离」第 7 点。

## 修改文件

共 33 个文件，全部在授权路径内；SHA-256 为送审时工作区字节的摘要。

| 相对路径 | 修改归属及内容（增/删） | 文件 SHA-256 |
|---|---|---|
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RealExecutionPermitService.java` | T-01，+748/−185：F-29 锁定重评后签发（`issue`），F-30/F-31 与同类补全进入 gate v3 与 consume 比较，注入时钟 | `6c5b89b84261f6ae157a956fdfe9d1139e474ea41f0b9ac90733eec3584e8b32` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/RealExecutionAdmissionService.java` | T-01，+378/−113：`evaluate(request, context)`——阶段 A 录制交易所事实与执行模式，阶段 B 用锁定行重评、交易所只回放；`bucketUsedMarginLocked`；注入时钟 | `3089c3ca0245e5ace8e7ae8df66f7156bd6b0d9a188295c57c0f26f748451eb3` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/AdmissionEvalContext.java` | T-01，新增：两阶段上下文（`LockedInputs`、交易所事实录制/回放、执行模式快照） | `32dc9b9c1077751a9e94efb1805379e61732590b31efec0ce23f529316451e40` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/PriceInfo.java` | T-01，新增：行情新鲜度口径，`freshUntil = openTime + max(3×周期, 5 分钟)` | `cd02172c1c2d8569ea9c366ed804cedbc82d4c213f50afe760b4a2cbdf3422af` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/PermitIssueResult.java` | T-01，+8/−0：`ADMISSION_ISSUE_BUSY` 可重试结果 | `61eecb4f62127007cb49b84b429b33fb0f44b3fb101cd27942b429b77b719a48` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/api/InternalExecutionAdmissionController.java` | T-01，+23/−3：阶段 A 录制 + 阶段 B 签发；签发行锁冲突返回 `ADMISSION_ISSUE_BUSY` | `c52e78786e50556cb6ee2f1c6cd1c57a235d6e9304efe0ec5d8bb34e62e64aa4` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/execution/repo/OrderSubmitIntentRepository.java` | T-01，+17/−2：身份查询带资金桶 id；本交易非终态意图 id；按 clOrdId 批量取意图 id | `7dbbec6b6b890312667ab63357652f34ec04f20495bf84bc62ae760667bb2621` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/repo/AccountRepository.java` | T-01，+5/−0：`findByIdForUpdate`（分仓更新协议） | `5165a2f5acc07c0e8e76302de7f91b2ff9f5234947bebfd039aad070b110e97a` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/repo/PositionRepository.java` | T-01，+15/−0：`findGatePositionsForShare`——账户×标的与资金桶持仓合并一条 `FOR SHARE` | `9a693bc4b99657b4122d9ffcdff7941213dacf6b997315eb859b433307c5dfe0` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/repo/PositionAllocationRepository.java` | T-01，+10/−0：`findByAccountIdForShare` | `12be2fa7c94f64d1c651544d7aa0eaeacd563b1347d00935ea1de04c7eee5941` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/repo/StrategyAllocationRepository.java` | T-01，+11/−0：`findByIdInForShare`、`findByAccountIdAndStrategyIdForShare` | `8af4022c1ef4d4220f3f05e7204d71199c335e9f793bbb8970a23624d731c8e1` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/OrderRiskEvaluator.java` | T-01，+69/−11：纯模式重载 `evaluateCoreWithBasis(..., RiskInputs)`；旧签名行为不变 | `d314769d76e1f649396c22c575cb9002b5d60a94801c6a196fd772b8112825af` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionAllocationService.java` | T-01，+7/−2：`update` 先对账户行 `FOR UPDATE` 再读写分仓配置 | `eb087db36f749b7078e4a821411bb6092a41370fb6d0599921c900eb5899580d` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/RiskLimitService.java` | T-01，+47/−0：纯函数 `effectiveFromRows`（与 `effective` 同合并规则） | `805bad7495b770ad309b8d8c89eddf67c07904abbefc0083880ba26d970ae78c` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/execution/RealExecutionPermitInterleavingIntegrationTest.java` | T-01，新增：黑盒交错矩阵（评估后签发前 12 个场景）、F-30 数值与加锁协议；只依赖旧公开接口 | `18d667d0d82dada2665b841608a477a4c111d7ef70a3024677f18412321a7942` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/execution/RealExecutionPermitFreshnessIntegrationTest.java` | T-01，新增：冻结时钟下的新鲜期与令牌截断（OPEN/CLOSE） | `f8c6cf22508d653c61b969288781416925924bb5797e2c0e2d77bba75d611771` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/execution/DeepcoinRealExecutionIntegrationTest.java` | T-01，+138/−16：gate v3 断言、兄弟意图与当日订单数用例、并发两单改码 | `50aeca69975855a6fdc7570b71c1e99b55affbb2ce7314a8066c57977d4adb7b` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/execution/support/DeepcoinTestServer.java` | T-01，+54/−0：确定性交错屏障 `PauseOnPath` | `1291d364867ca92697da051ac014964c21bbf2e98117c09d7edd9285c4e19764` |
| `tradepulse-bootstrap/.gitignore` | T-01，新增：O-3，忽略 `%SystemDrive%/` | `b9e456503c66814ffdc49674b46bb927df64ea44d49eff75cdb6b822738ec887` |
| `docs/superpowers/specs/2026-12-20-deepcoin-perpetual-real-execution-design.md` | T-01，+46/−0：§17 两阶段准入、gate v3、分仓加锁协议、新鲜期与 CLOSE 策略 | `a6b9d6ed3351f20ebd93cd81533ada453ffa7a5d008a034f644ae5805c7ebf17` |
| `docs/superpowers/api/2026-12-20-deepcoin-perpetual-real-execution-api.md` | T-01，+49/−0：§11 契约变更、gate v3 分段、consume 新拒绝码、PUT 加锁协议 | `4523924a6aa7f7bdef0abd2fb645212ad42b5ffeef7b200db84441a79ae6f600` |
| `runtime/python/tradepulse_runtime/execution_engine/real_execution.py` | T-02，+660/−77：F-32 原子拒绝/本地收敛/发送前许可复核/`ADMISSION_ISSUE_BUSY`；F-33 可续扫、读失败退避、对账预算与轮转 | `39666f42e9d80bd28a3f08ff41ad965eb0003db2540e1f320268e563279ac8d0` |
| `runtime/python/tradepulse_runtime/execution_engine/db.py` | T-02，+49/−7：`reject_unsent_sending_intent`（本地收敛 CAS）；`list_reconcile_intents(after_id=…)` | `8d9b2af4b3001537416e3fe2789d885a0e517f224845c821067ce7a2d6a2fcb0` |
| `runtime/python/tradepulse_runtime/execution_engine/admission_api.py` | T-02，+19/−0：`ISSUE_BUSY` 与 `AdmissionVerdict.issue_busy`；consume 超时未改 | `cbe92d2766c5486380027c6faf8795f1ecb9211748da0d04ae04b86c035834a9` |
| `runtime/python/tradepulse_runtime/execution_engine/deepcoin.py` | T-02，+122/−62：页级原语 `pending_page`/`fills_window_page`/`history_page`；完整分页函数改为其包装，语义不变 | `97404d5b9db82e8f1f79f6c7a769dbbf980c46c612e368e355ec417c3da462bd` |
| `runtime/python/tests/test_real_execution_integration.py` | T-02，+795/−6：F-32 故障注入 10 例、F-33 大历史/轮转、两个旧用例按新协议更新 | `5817c48b3ef18416430621fe8fec08228702da98d765eb5ba2ca501a1b526923` |
| `runtime/python/tests/test_real_execution_state_machine.py` | T-02，+475/−4：F-32/F-33 状态机用例、读失败退避阶梯、时间预算轮转 | `3c67306c13ac73602523391de6faba7e120d8a99fae5e72dac47dab6f7b4bc81` |
| `runtime/python/tests/test_admission_api.py` | T-02，+39/−0：`ADMISSION_ISSUE_BUSY` 识别 | `d9339f6a1587eeedf272b497bab9f885b3a029783a07dc4496d0475143b9223` |
| `runtime/python/tests/test_deepcoin_adapter.py` | T-02，+125/−0：页级原语与既有 `ReadFailed` 原因保持 | `e8cc15844a4d38f67f36f47aa03f7b81639de297a3ecd1149bc4a9dbf07057d3` |
| `runtime/python/tests/support/fakes.py` | T-02，+9/−5：假准入服务吞掉故障注入后的断连写回 | `d939dbf77622d88238326e4909dfa9814713805f6e96c35708db2cba09c9f2d9` |
| `apps/web/src/shared/enumLabels.ts` | T-03，+24/−1：O-4，14 个许可/拒绝码中英文映射；订单拒绝原因表复用并覆盖 `ADMISSION_DENIED:` 前缀 | `2c68487d4376b8ffff1827e4a1b2bf8bf28fad899e1e1ba8300ca8198bbe8255` |
| `apps/web/src/features/trades/components/TradeDetail.tsx` | T-03，+3/−1：意图 `lastReason` 走映射展示（一行，无逻辑变化） | `800ef629441481ce5602a2bc195fdca2e8cc37339f6c8408e97236d40e8cad92` |
| `apps/web/tests/realExecution.test.ts` | T-03，+55/−0：新增码纳入「全部有映射」断言 | `56ada6a22f3bcb672e1a633020ac670a9478994c3735253b7e9db04f8b2105e7` |

未改动：`runtime/python/uv.lock`、`scripts/e2e/`、任何历史迁移、`tradepulse-bootstrap/scripts/create_runtime_executor_role.sql`、`runtime/python/tradepulse_runtime/execution_engine/main.py`（对账节拍与调用方式不变）。

## 关键决策

1. **F-29：评估与签发基于同一受保护的准入决定。** `RealExecutionAdmissionService.evaluate` 带副作用（风险水位 `observe`、熔断/冷静期触发、快照写入均为 `REQUIRES_NEW` 独立事务），整段评估包进行锁事务时，熔断写入会与外层持有的 `risk_states FOR SHARE` 互相等待。因此采用修复提示词允许的第二种方式——由 `issue` 在锁住必要条件后重新执行完整评估：
   - **阶段 A**（`InternalExecutionAdmissionController` → `evaluate(request, recording())`）：行为与原来一致（交易所只读、副作用、checks/snapshot），并录制读到的交易所事实（凭据、规格、杠杆信息、余额/持仓/挂单风控快照、持仓、未成交单）与执行模式。
   - **阶段 B**（`RealExecutionPermitService.issue(orderId, phaseA, ctx)`，事务内）：`SET LOCAL lock_timeout='3s'` → `trade_tasks FOR SHARE` → 本意图 + 占用/资金桶/本交易非终态兄弟/挂单归属候选意图一条 `FOR UPDATE … ORDER BY id` → `accounts` → `exchange_connections` → `strategy_subscriptions` → `strategies` → `risk_states` → `risk_limits`(+items) → `strategy_allocations` → `position_allocations` → `execution_modes` → `positions`（均 `FOR SHARE`），与 `consume` 完全同序。随后用锁定行重跑同一评估函数：数据库读取全部来自锁定实体，交易所读取只回放阶段 A 录制（缺失即按 `VENUE_READ_FAILED` 失败），风控评估走纯模式（`OrderRiskEvaluator.RiskInputs`：使用锁定的分仓配置/生效限额/风控状态，跳过三项写副作用）。订单行只按 id 普通读取——Python 的认领事务正持有 `orders` 行锁，不得对其加锁。
   - **只对重评通过的真实结果签发**：重评失败按其首个失败码返回 `allowed=false`，不写令牌、意图保持 PENDING。签发遇行锁超时/死锁返回 HTTP 200 + `ADMISSION_ISSUE_BUSY`，Python 视为可重试（回滚认领、不拒绝订单）。
2. **F-30：分仓配置进入许可。** `position_allocations` 进入锁序（`strategy_allocations` 之后）与 gate 新分段 `positionAllocation`（`effective` 即交给风险评估器的 `AllocationConfig`，无行时为默认值）；OPEN 在 consume 只比较 `effective`，CLOSE 不比较（合法减仓不被新配置误杀）；`PositionAllocationService.update` 先 `accounts FOR UPDATE` 再读写配置，与 issue/consume 串行。同时补齐评估会读但 gate 原先不覆盖的同类输入：`bucket.usedMargin` 改为与 `checkBucket` 同口径（含桶内 REAL 持仓 margin）、`unknownPendingIntents`（本交易其它 SENDING/UNKNOWN/BOOKING_HELD 意图）、`ordersToday`（同一 UTC 日内计数增加才拒绝，跨日不比较）、无 `allocationId` 时回退桶 `allocation.strategyBucketId`。
3. **F-31：许可不超过行情新鲜期。** gate `price` 段保存 `allowedAgeMillis` 与 `freshUntilMicros`；`admission_expires_at = min(签发时刻 + 30 秒, freshUntil)`，`freshUntil <= 签发时刻` 时不签发（`PRICE_STALE`）；consume 除令牌到期外再按实时最新 K 线校验新鲜截止。**CLOSE 策略**：平仓同样要求行情新鲜（准入与 consume 都要求），但 consume 不再要求 K 线与签发时相同（新 K 线到达不误拒减仓）；OPEN 保持 K 线相等比较（`PRICE_CHANGED`）。gate 版本升为 3，consume 只接受版本 3。
4. **F-32：consume 不确定结果可恢复。** 根因是 `_reject_real_intent` 先写 `orders=REJECTED`、再以 `expected_state=PENDING` 更新意图且不检查影响行数。改为：
   - **原子拒绝**：意图 CAS `PENDING→REJECTED` 在前，影响 1 行才在同一事务写订单并提交；影响 0 行即回滚、绝不写订单。CAS 在意图行锁上会等待正在进行的 Java consume 结束：Java 已提交 → 0 行；Java 尚未持锁 → Python 先赢，随后到达的迟到请求只会被拒。
   - **`ADMISSION_CONSUME_UNAVAILABLE`**：先尝试原子拒绝；CAS 0 行则重读，若为「已消费的 SENDING 且令牌就是本次令牌」，在同一认领内走单一路径「继续发送」；否则回滚返回。
   - **发送前许可有效期复核**：所有即将发送的路径在 `mark_submitted` 之前确认 `admission_expires_at` 仍晚于当前时间，否则不发送并本地收敛。
   - **本地收敛**：`claim_one` 只认领 `NEW` 订单，`mark_submitted` 在发送 POST 之前提交，因此「意图 SENDING 且订单仍是 NEW」可以本地证明许可已消费但从未发送，且不会再有别的认领者发送（行锁保证前一个认领事务已结束且未标记 SUBMITTED）。此时把意图与订单在同一事务一起置为 REJECTED，零外写，不进入 SENDING 超时→UNKNOWN。
5. **F-33：恢复查询与退避。** 适配器新增页级原语，`list_pending`/`list_fills`/`list_history` 改为原语之上的完整包装（分页语义与 `ReadFailed` 原因不变）。`_recover_unknown` 可续扫：扫描进度（阶段、pending 页码、history 游标、fills 窗口栈）持久化在 `raw_last_response.unknown_scan`，每个意图每轮最多 4 页（`TRADEPULSE_UNKNOWN_SCAN_PAGE_BUDGET`），命中即止，history 页内最老订单早于意图创建时间时提前终止；读失败按 5/15/60/300/900/3600 秒阶梯退避并持久化失败次数，成功一页后清零。`reconcile_real_intents` 每轮最多 20 个意图（`TRADEPULSE_REAL_RECONCILE_INTENT_LIMIT`）、时间预算 10 秒（`TRADEPULSE_REAL_RECONCILE_TIME_BUDGET_SEC`，到预算不再开始新意图），按模块级游标轮转，游标停在本轮实际处理过的最后一个意图。只用适配器已在用的查询参数，不依赖未经真实交易所验证的新参数。
6. **无新迁移。** 全部信息落在既有列（`admission_snapshot` JSONB、`admission_expires_at`、`raw_last_response`），当前最高迁移仍为 `V69`。
7. **PIR 3.3.0 切换决定（用户 2026-12-21 约 12:05 CST 指示「接下来正式按 3.3.0 走」）。** 本批次为 `pir_version: "2.3.0"` 旧批次，**不能原位升级**：校验器对旧批次返回 `legacy batch: use original manual checks` 并禁止旧批次使用版本化绑定；3.3.0 的每次状态更新须经候选校验，而候选校验要求新旧状态版本相同且旧状态已有 `bindings`；3.3.0 还要求 `history` 每轮都有 `verdict` 与完整 `bindings`，本批次 21 轮旧格式历史无法补出，skill 也禁止用新摘要补签旧结果。因此本轮仍以旧批次送审，但报告骨架、时间记录与后台任务台账按 3.3.0 模板执行，并写 `PIR-Inflight` 行。正式切换需要 A 在本轮评审后**新建 `pir_version: "3.3.0"` 的批次接续**（沿用本批次的原始目标、验收标准、约束与基线，引用本批次），派工提示词按 3.3.0 模板带时间预估并绑定派工。本轮做不到的项如实标注在「相对于提示词的偏离」第 7、8 点。

## 授权与排除范围

- **AC-7 保持 UNVERIFIED**：按用户 2026-12-20 的决定「暂不做真实下单」，本轮未访问真实交易所或测试网，未读取、写入或回显用户提供的真实凭据，未使用真实资金，未发送真实订单；部署级真实提交开关在非测试配置保持默认关闭。离线回执与本地协议测试不等于真实成交，本报告不作「可上线」结论。
- 所有运行只使用测试凭据、回环假服务（Java MockWebServer、Python 假 Deepcoin 与假准入服务、离线全链的回环假交易所）和隔离 PostgreSQL / Testcontainers。
- 源码改动只在授权路径内（`tradepulse-bootstrap/`、`runtime/python/`、`apps/web/`、`docs/superpowers/specs|api/`）；`scripts/e2e/` 本轮无需改动。未改历史迁移，未改运行时数据库角色脚本（权限刻意不变）。
- 未改 `plan.md` 历史、旧轮报告/提示词/证据与 `state.yaml` 中 A 的字段；未触碰既有未跟踪文件 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`。
- 证据只含假凭据与本地回环地址；隔离库口令在证据中打码为 `***`，Java 全量日志中的 Webhook 路径打码为 `***MASKED***`。

## 本轮必达结果自验

以下均为 B 自验（B 亲自读取输出并复跑），不是 A 实跑；离线全链是回环假交易所上的协议与账务检查，不是真实成交。

### R22-1（AC-5）：许可从一次受保护的准入决定产生，覆盖全部门禁且不超过行情新鲜期

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R22-1.1 / AC-5（修 F-29） | 代码：`InternalExecutionAdmissionController:87-102`、`RealExecutionPermitService.issue:181-488`、`RealExecutionAdmissionService.evaluate(request, context):255`、`VenueAccess:1498`、`OrderRiskEvaluator.RiskInputs:173`。测试：`RealExecutionPermitInterleavingIntegrationTest`（25 例）。命令：「实际命令与结果」第 6、7 条 | 预期：阶段 A 的交易所读取处暂停，独立已提交事务改变门禁后放行 → `allowed=false`、失败码正确、意图无令牌保持 PENDING、交易所写请求 0。实测：账户冻结、熔断、冷静期、限额收紧、连接失效、执行模式变更、停用、D3 占用、桶预算、策略/订阅、分仓配置（经 PUT）、新 K 线共 12 个场景全部符合。同一测试类放到 `ef0c451` 旧实现上：25 例中 20 例失败，失败场景的响应是 `{"allowed":true…}`（旧实现照常签发） | PASS | `evidence/r22-main-java-focused.txt`、`evidence/r22-main-java-oldcheck.txt` |
| R22-1.2 / AC-5（修 F-30） | 代码：`RealExecutionPermitService`（`position_allocations FOR SHARE`、gate `positionAllocation`、consume 比较）；`PositionAllocationService.update:62,78`；`AccountRepository.findByIdForUpdate`；`PositionAllocationRepository.findByAccountIdForShare`。测试：交错类的 `positionAllocationChange_*`、`putUpdateWaitsForAccountRowLock_*`、`issueWaitsForAccountLock_*`、`consumeWaitsForAccountLock_*`、`issue_positionAllocationRowLockTimeout_*`、`fallbackStrategyBucket_*`。文档：设计 §17.3、API §11.4 | 预期：签发后配置变更 → 旧令牌 consume 拒绝且零交易所写；更新与 issue/consume 串行。实测：签发后经 PUT 分别改 core/satellite/reserve、leverage、riskTier → 旧令牌 consume 返回 `POSITION_ALLOCATION_CHANGED`、意图保持 PENDING、零写请求；重新准入按新配置计算（数值断言）；CLOSE 许可在配置变更后仍可消费；重存相同配置、以默认值建行仍允许（只比较生效值）；持锁事务期间 PUT / issue / consume 在账户行上等待，释放后后者看到新配置；行锁超时返回可重试 `ADMISSION_ISSUE_BUSY` | PASS | `evidence/r22-main-java-focused.txt` |
| R22-1.3 / AC-5（修 F-31） | 代码：`PriceInfo.freshUntil/stale`；`issue:416-430`（不晚于新鲜截止）；`consume`（实时新鲜度）；`useClock` 注入。测试：`RealExecutionPermitFreshnessIntegrationTest`（12 例，冻结时钟）。文档：设计 §17.4。命令：第 7 条 | 预期：令牌到期不晚于 K 线新鲜截止，过期稳定码、零外写。实测：剩余新鲜期 40 秒 → `expiresAt = issuedAt + 30s`；剩余 10 秒 → `expiresAt = freshUntil`；剩余 0 或为负 → 准入 `PRICE_STALE` 且无令牌；consume 在截止前 1ms 允许、恰在截止时刻拒绝；无新 K 线随时间推移被拒；人为延长令牌但实时 K 线已过期 → `PRICE_STALE`；OPEN 新 K 线 `PRICE_CHANGED` 后重新准入成功；CLOSE 新鲜 K 线仍可消费、令牌不晚于新鲜截止、越过截止被拒。拒绝场景交易所写请求均为 0 | PASS | `evidence/r22-main-java-focused.txt` |
| R22-1.4 / AC-5（补足 F-26 原有矩阵） | 同上 + `consume` 的 `compareGate`。测试：交错类 12 个「评估后签发前」场景；`DeepcoinRealExecutionIntegrationTest.rest_consumePermit_*`（签发后消费前的逐项门禁变化与合法 CLOSE）、`rest_consumePermit_partialSiblingOrder_allowsConsume`、`rest_consumePermit_rejectsUnknownSiblingIntent`、并发两单 XOR。命令：第 7、8、14 条 | 预期：评估/签发之间或签发/消费之前门禁变化 → 零新开仓发送；合法 CLOSE 不被误杀；P0 与已关闭能力不回归。实测：停用、冻结、熔断/冷却、限额收紧、连接失效、执行模式变更、D3 占用、桶预算、持仓归属、K 线变化全部拒绝且零发送；兄弟挂单部分成交不误拒，兄弟进入待核对状态返回 `UNKNOWN_ORDER_PENDING`；合法 CLOSE 与「停用并平仓」只作用于本交易归属资产的既有用例保持通过 | PASS | `evidence/r22-main-java-focused.txt`、`evidence/r22-main-java-full.txt`、`evidence/r22-main-chain-console.txt` |
| R22-1.5 / AC-5（O-4 / O-3） | 代码：`apps/web/src/shared/enumLabels.ts`、`TradeDetail.tsx:769`；`tradepulse-bootstrap/.gitignore`。测试：`apps/web/tests/realExecution.test.ts`。命令：第 9–12、15 条 | 预期：许可相关码有中英文映射；缓存不进提交。实测：14 个码有映射并纳入「全部有映射」断言；订单拒绝原因表自动覆盖 `ADMISSION_DENIED:<code>` 前缀；`git check-ignore` 命中忽略规则 | PASS | `evidence/r22-main-web-node-test.txt`、`r22-main-web-tsc.txt`、`r22-main-web-eslint.txt`、`r22-main-web-build.txt` |

### R22-2（AC-6）：consume 不确定结果可恢复，订单与意图不能永久分叉

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R22-2.1 / AC-6（修 F-32） | 代码：`real_execution.py` 的 `_reject_real_intent:188`、`_converge_consumed_not_sent:219`、`_converge_if_consumed_sending:246`、`_reject_or_converge:267`、`_permit_expired:917`、`process_real_order:931`（入口 `:948`、`issue_busy` `:978`、UNAVAILABLE `:1101`、发送前复核 `:1147`）；`db.reject_unsent_sending_intent:1723`；`admission_api.ISSUE_BUSY:32`。测试：`test_real_execution_integration.py` 第 10 节 10 例、`test_real_execution_state_machine.py` F-32 用例。命令：第 1–4 条 | 预期：订单与意图只通过一个原子数据库结果改变；不确定结果与确定拒绝分开；已消费时不写拒绝、不二次发送。实测：状态机、提交顺序与失败恢复见「关键决策」第 4 点；拒绝只在意图 CAS 影响 1 行时与订单一起提交；许可已消费/SENDING 时不写拒绝、不二次发送，按单一路径继续发送或本地收敛 | PASS | `evidence/r22-main-python-integration.txt`、`evidence/r22-main-python-focused.txt`、`evidence/r22-main-python-oldcheck.txt` |
| R22-2.2 / AC-6（交错与故障注入） | 同上；隔离 PostgreSQL + 可插拔假 consume（真实 SQL 模拟 Java：先 `FOR UPDATE` 锁意图行再 CAS）。命令：第 1、3 条 | 预期：每个交错最终 `(orders.status, intent.state)` 一致，交易所写请求数可控。实测：**超时但 Java 持锁后提交**：Python 的 CAS 等待后 0 行 → 同一认领继续发送，恰好 1 次 POST，终态 `(SUBMITTED, OPEN)`；**Python CAS 先赢、迟到提交**：`(REJECTED, REJECTED)`、0 次 POST、迟到提交被拒；**响应丢失但已提交**：1 次 POST；**超时且 Java 未执行**：`(REJECTED, REJECTED)`、0 次 POST；**超时后重试同一令牌 / 重新处理**：不改变终态；**迟到 Java 请求在继续发送之后到达**：被拒、不重发；**迟到提交但从未发送的后续认领**：本地收敛 `(REJECTED, REJECTED)`、原因 `PERMIT_CONSUMED_NOT_SENT`、0 次 POST、不进入 UNKNOWN；**6 线程极限并发**：恰好一次 CAS 成功、`send_attempts=1`、POST ≤ 1；**发送前许可已过期**：不发送、本地收敛、0 次 POST；**准入 `ADMISSION_ISSUE_BUSY`**：订单保持 NEW、不拒绝，恢复后恰好 1 次 POST。同一组用例放到 `ef0c451` 旧实现上：14 例中 9 例失败（旧实现意图卡在 SENDING、订单被映射成 SUBMITTED、过期仍发送、`ISSUE_BUSY` 被当成拒绝等） | PASS | `evidence/r22-main-python-integration.txt`、`evidence/r22-main-python-oldcheck.txt` |
| R22-2.3 / AC-6（修 F-33） | 代码：`deepcoin.py` 的 `pending_page:706`、`fills_window_page:758`、`history_page:871`；`real_execution.py` 的 `_recover_unknown:1864`、`_save_unknown_scan:1745`、`_record_unknown_read_failure:1766`、`reconcile_real_intents:2471`、`_reconcile_time_budget:2445`；`db.list_reconcile_intents:1640`。测试：`test_unknown_scan_big_history_budgeted_resumable_no_rescan`、`test_reconcile_rotation_bounded_per_round_and_processes_later_intents`、`test_unknown_read_failure_backoff_ladder_bounded_in_one_hour`、`test_unknown_scan_same_millisecond_full_page_fails_closed`、`test_unknown_scan_history_stops_early_when_older_than_created_at`、`test_unknown_scan_budget_resumes_pending_page_without_rescan`、`test_reconcile_time_budget_*`。命令：第 3、4 条 | 预期：不全量重扫、读失败有界退避、对账不饿死领单/平仓，F-25 原语义保持。实测：数字见「隔离并发、故障注入与数值证据」；F-25 原有分页完整性、同毫秒满页 fail-closed、迟到成交吸收与不重发用例保持通过（`test_unknown_recovers_with_over_100_fills_pg` 按每轮预算改为 3 轮完成，101 笔成交仍逐笔只入账一次、终态在成交完整后才设定） | PASS | `evidence/r22-main-python-integration.txt`、`evidence/r22-main-python-focused.txt` |
| R22-2.4 / AC-6（O-5 / O-6 的记录） | 报告与 `state.yaml` 摘要 | 预期：计数四项如实；O-6 有核查结论。实测：见「非阻断观察的处理」 | PASS | 本报告 |
| R22-2.5 / AC-6（不回归） | 离线全链 13 场景；Java 全量；Python 全量；Web 单测、`tsc`、eslint、构建。命令：第 4、8–12、14 条 | 预期：既有行为不回归。实测：离线全链 13 个场景 215 项检查：215 pass / 0 fail / exit=0，账务独立核对 37 项全部一致；Java 全量 1486 run / 0 fail / 0 error / 0 skip；Python 全量 1156 例：1153 passed / 0 failed / 3 skipped；Web 465 tests：464 pass / 0 fail / 1 skip，`tsc`、eslint exit 0，`npm run build` exit 0 | PASS | `evidence/r22-main-chain-console.txt`、`r22-main-chain-report.txt`、`r22-main-chain-accounting.txt`、`r22-main-java-full.txt`、`r22-main-python-full.txt`、`r22-main-web-node-test.txt`、`r22-main-web-build.txt` |

## F-26 / F-29 至 F-33 / O-3 至 O-6 逐项证据

- **F-29 关闭**：同一受保护的准入决定。代码与测试见 R22-1.1；旧实现上 12 个交错场景全部失败的证据 `evidence/r22-main-java-oldcheck.txt`。
- **F-30 关闭**：分仓配置（core/satellite/reserve、leverage、riskTier 与默认生效值）进入 gate 与锁序，更新走同一账户锁协议，CLOSE 不被误杀。证据见 R22-1.2。
- **F-31 关闭**：令牌到期不晚于签发时 K 线的新鲜截止，consume 再校验实时新鲜度；CLOSE 策略已明确写入文档并测试。证据见 R22-1.3。
- **F-26 残余关闭**：评估/签发之间与签发/消费之前的全部门禁变化零新开仓发送；同类补全（桶已用保证金含持仓 margin、待核对兄弟意图、当日订单数、回退桶 id）。证据见 R22-1.4。
- **F-32 关闭**：订单与意图只通过一个原子数据库结果改变；不确定结果与确定拒绝分开；已消费时不写拒绝、不二次发送；迟到请求只会被拒。证据见 R22-2.1、R22-2.2。
- **F-33 处理**：可续扫、每轮页数预算、读失败阶梯退避、对账意图数/时间预算与轮转；证据见 R22-2.3 与下文数字。
- **O-3 / O-4 / O-5 / O-6**：见「非阻断观察的处理」。

## 非阻断观察的处理

- **O-3（`%SystemDrive%` 缓存）**：第 21 轮报告写「磁盘上不存在」，对 B 的 Linux 工作区属实（`git status --short --untracked-files=all` 无该目录）；A 评审时在其 Windows 工作区看到 `tradepulse-bootstrap/%SystemDrive%/ProgramData/Microsoft/Windows/Caches/` 下 4 个未跟踪 `.db`（Windows 上环境变量未展开时由系统进程生成的缓存，未进入任何提交）。本轮处理：新增 `tradepulse-bootstrap/.gitignore` 忽略 `%SystemDrive%/`，使这类缓存在任何机器上都不会被提交；并在此更正第 21 轮报告的表述。验证：`git check-ignore -v "tradepulse-bootstrap/%SystemDrive%/x.db"` 命中 `tradepulse-bootstrap/.gitignore:1:%SystemDrive%/`。A 机器上已有的 4 个文件在拉取后即被忽略，可由 A 自行删除。
- **O-4（许可相关错误码映射）**：补齐 Web 中英文映射并扩展「全部有映射」断言，详见 R22-1.5。
- **O-5（状态摘要计数）**：自本轮起，本报告与 `state.yaml` 的 `next_action` 摘要按「tests 数 / pass / fail / skip」四项如实记录；第 21 轮 Web 实际为 464 tests：463 pass / 0 fail / 1 skip（1 个 skip 为既有环境跳过）。
- **O-6（Playwright 加载断言）**：经 B 独立复核，本仓库不存在 Playwright 规格或 `assertPageLoaded`——`apps/web/package.json` 无 Playwright 依赖，全仓库及全部分支历史中该标识符只出现在 A 的评审文档提交 `ef0c451` 与本轮派工（`git log --all -S assertPageLoaded` 仅命中 `ef0c451`）；`apps/web/tests/browser/*.e2e.mjs` 是 Node + Chrome DevTools Protocol 脚本而非 Playwright，也不含 `setup` / `assertPageLoaded`。第 21 轮与本轮都**没有**把浏览器 e2e 作为证据，Web 证据边界是 `node --test` 单测、`tsc --noEmit`、eslint 与 `npm run build`，不代表浏览器真实交互已验证。按派工「否则在报告明确非本轮主证及其边界」处理，未修改浏览器脚本。

## 实际命令与结果

全部由 B 在最终工作区（33 个文件定稿后）执行；Maven、npm build、打包与离线全链串行，同一时刻只跑一个重型命令。Maven 均带 `-o`（离线），`PG_DSN` 指向 B 的隔离库（口令在证据中打码）。

| # | 时间（CST） | 命令 | 结果 | 证据 |
|---|---|---|---|---|
| 1 | 10:24 | 旧实现对照（Python）：`git archive ef0c451 runtime/python scripts/e2e` 解到 `/tmp/r22-oldpy`，覆盖本轮新的 `tests/`，`PYTHONPATH=/tmp/r22-oldpy/runtime/python`；隔离库上 `.venv/bin/python -m pytest -q -rf --tb=line -m integration tests/test_real_execution_integration.py -k "<F-32/F-33 选择>"` | 14 例：9 failed / 5 passed / 22 deselected，exit=1（旧实现上应当失败） | `evidence/r22-main-python-oldcheck.txt` |
| 2 | 10:34 | Python 聚焦（无数据库）：`.venv/bin/python -m pytest -q -rs tests/test_admission_api.py tests/test_deepcoin_adapter.py tests/test_real_execution_state_machine.py tests/test_deepcoin_fake_server.py tests/test_real_execution_legacy_isolation.py` | 198 passed（25.71s），0 failed，exit=0 | `evidence/r22-main-python-focused.txt` |
| 3 | 10:34 | Python 隔离库集成：`PG_DSN=<隔离库> .venv/bin/python -m pytest -q -rs tests/test_real_execution_integration.py -m integration` | 36 passed（40.70s），0 failed，exit=0 | `evidence/r22-main-python-integration.txt` |
| 4 | 11:02:06–11:05:39 | Python 全量（后台任务 B-02）：`PG_DSN=<隔离库> .venv/bin/python -m pytest -q -rs` | 1156 例：1153 passed / 0 failed / 3 skipped（3:31），exit=0；3 个 skip 为既有环境跳过 | `evidence/r22-main-python-full.txt` |
| 5 | 约 10:58–11:00:48 | 旧实现对照（Java，黑盒交错类首版；后台任务 B-01）：`git archive ef0c451 pom.xml .mvn tradepulse-bootstrap` 解到 `/tmp/r22-oldjava`，`mvn -o -B -pl tradepulse-bootstrap -Dtest=RealExecutionPermitInterleavingIntegrationTest test` | 23 例：21 例失败。该类随后按返工调整，本次输出未归档，以第 6 条的最终版为准 | — |
| 6 | 11:43:24–11:44:15 | 旧实现对照（Java，最终黑盒类；后台任务 B-03）：同一快照，覆盖最终的 `RealExecutionPermitInterleavingIntegrationTest.java` 与测试支撑 `support/DeepcoinTestServer.java`（只依赖旧公开接口），命令同第 5 条 | 25 例：18 failures + 2 errors（共 20 失败）/ 5 通过，exit=1（旧实现上应当失败） | `evidence/r22-main-java-oldcheck.txt` |
| 7 | 11:45:23–11:47:38 | Java 聚焦（含跨语言契约测试）：`PG_DSN=<隔离库> mvn -o -B -pl tradepulse-bootstrap -Dtest=DeepcoinRealExecutionIntegrationTest,RealExecutionPermitInterleavingIntegrationTest,RealExecutionPermitFreshnessIntegrationTest,DeepcoinConnectionVerifyApiTest,StrategyAllocationFeeRateTest,DeepcoinClientTest,DeepcoinRealExecutionDisarmedTest,RealExecutionStructureGuardTest,DeepcoinRealExecutionContractTest test` | 189 run / 0 fail / 0 error / 0 skip，BUILD SUCCESS（02:15）；其中契约测试由 Java 启动 Python 集成用例，36 passed | `evidence/r22-main-java-focused.txt` |
| 8 | 11:48:09–12:20:25 | Java 全量（后台任务 B-04）：`PG_DSN=<隔离库> mvn -o -B -pl tradepulse-bootstrap test` | 1486 run / 0 fail / 0 error / 0 skip，BUILD SUCCESS（32:16）；日志中 35 处 Webhook 路径存档前打码 | `evidence/r22-main-java-full.txt` |
| 9 | 11:43:38 | Web 单测（`apps/web`）：`node --experimental-strip-types --test tests/*.test.ts` | 465 tests：464 pass / 0 fail / 1 skipped，exit=0 | `evidence/r22-main-web-node-test.txt` |
| 10 | 11:43:53 | `npx tsc --noEmit` | exit=0 | `evidence/r22-main-web-tsc.txt` |
| 11 | 11:43:54 | `npx eslint src/shared/enumLabels.ts src/features/trades/components/TradeDetail.tsx tests/realExecution.test.ts` | exit=0 | `evidence/r22-main-web-eslint.txt` |
| 12 | 12:20:56–12:21:31 | Web 构建：`npm run build`（`tsc -b && vite build`） | exit=0；仅既有的 chunk 体积提示 | `evidence/r22-main-web-build.txt` |
| 13 | 12:21:31–12:21:56 | 打包（`/tmp/r22-build` 源码快照；`tradepulse-bootstrap/src` 已用 `diff -rq` 核对与工作区逐文件相同）：`mvn -o -B -pl tradepulse-bootstrap -DskipTests package` | BUILD SUCCESS（24.65s）；jar sha256 `de80b69c61b7e8f6b3662258d53264cae6c5498d1dc1e7a77a1f8b23f21f27d7` | `evidence/r22-main-chain-build.txt` |
| 14 | 12:22:10–12:30:15 | 离线全链（后台任务 B-05，单独运行，期间无其它重型命令）：`runtime/python/.venv/bin/python scripts/e2e/deepcoin_real_chain_check.py --jar /root/.cache/pir-acceptance/r22/deploy/tradepulse-bootstrap-r22.jar --out /tmp/r22-chain-out` | 13 个场景：`SUMMARY total=215 pass=215 fail=0 exit=0`；账务独立核对 37 行：37 PASS / 0 FAIL；零外部写聚合审计通过（每个 clOrdId 恰好 1 次下单、`send_attempts` 无 >1、Deepcoin 基址全部回环、进程日志无 `api.deepcoin.com` 连接尝试、日志不含凭据）；脚本结束即删除隔离容器 | `evidence/r22-main-chain-console.txt`、`r22-main-chain-report.txt`、`r22-main-chain-accounting.txt` |
| 15 | — | O-3：`git check-ignore -v "tradepulse-bootstrap/%SystemDrive%/x.db"` | 命中 `tradepulse-bootstrap/.gitignore:1:%SystemDrive%/` | 本报告 |

## 返工记录（如实）

1. **B 自身设计的收紧（Java，发回 T-01）。** 首次交付按 B 的原设计实现了 `taskPendingIntents`（本交易其它全部非终态意图及其 state）并每次 issue/consume 锁定本交易全部意图、加锁前后复核集合相等。B 验收时发现两点问题并发回修正：(a) 全部意图含终态，锁集随任务运行无界增长，且与 Python 近 24 小时终态意图的迟到成交入账互相等锁；(b) 集合相等复核在行锁等待期间遇到兄弟意图状态迁移会误拒，而安全性并不依赖它；(c) 兄弟挂单 `OPEN→PARTIAL` 这类与评估结论无关的变化会让新单被拒。修正为只锁非终态兄弟意图、去掉该复核，gate 分段改为 `unknownPendingIntents`，消费时用既有码 `UNKNOWN_ORDER_PENDING`；同时把分仓配置比较改为只比较生效值（原实现连 `rowId`、`updatedAtMicros` 一起比较，重存相同配置会被拒），并删除未用常量。Web 侧相应移除 `TASK_INTENTS_CHANGED` 映射。
2. **Python 补充（发回 T-02）。** 首次交付的对账每轮只有意图数与页数上限；B 要求补每轮时间预算（默认 10 秒，`TRADEPULSE_REAL_RECONCILE_TIME_BUDGET_SEC`），到预算不再开始新意图，轮转游标不丢意图，并补轮转不丢意图的测试。

## 隔离并发、故障注入与数值证据

- **F-32 故障注入**（真实 PostgreSQL，假 consume 用真实 SQL 先 `FOR UPDATE` 锁意图行再 CAS）：各交错的最终 `(orders.status, intent.state)`、POST 次数见 R22-2.2。测试里用 `monkeypatch` 把 consume 的 HTTP 超时临时缩到 0.4 秒以便快速复跑；生产默认 5 秒未改，也没有以加长超时的方式掩盖竞态。
- **F-33 大历史**（假交易所内 2400 条其它成交 + 250 条历史订单 + 目标订单）：每轮请求数 ≤ 4；共 17 轮完成（16 轮满额 4 页 + 1 轮 1 页），总请求 65 = pending 1 + fills 61 + history 3；pending 只请求 `index=1`；61 个 fills 窗口互不重复；history 游标依次 `None → 9151 → 9051`，无重扫。
- **F-33 持续读失败**：1 小时内只在 +0、+5、+20、+80、+380、+1280 秒发出 6 次页请求（下一次退避到 +4880 秒），旧实现每 5 秒重试约 720 次；页面成功后失败计数清零。
- **F-33 对账轮转与时间预算**：3 个意图、意图预算 1 时每轮 3 个请求（≤4）并依次轮转；时间预算为 0 时四轮依次只处理 10 → 11 → 12 → 10，三意图均不丢不跳。
- **F-31 时钟**：冻结时钟下的边界数值见 R22-1.3。
- **旧实现对照**：Java `evidence/r22-main-java-oldcheck.txt`（25 例：18 failures + 2 errors = 20 失败，5 通过；通过的 5 例是不依赖新行为的回归护栏）；Python `evidence/r22-main-python-oldcheck.txt`（14 例：9 失败，5 通过；通过的 5 例在旧实现上结果相同，属回归护栏）。

## 迁移与回滚

无新迁移、无数据库角色变更。回滚即回退本轮源码提交。注意 gate 版本升为 3 后，回滚到旧版或从旧版升级时，部署瞬间在途的短期授权（最长 30 秒）会被 consume 拒绝（`ADMISSION_PERMIT_INVALID`），Python 按拒绝处理，不会发送。

## 时间

- A 的派工预估（抄自提示词）：无。`iterations/022/repair-prompt.md` 是 2.3.0 旧格式，没有「时间预估」一节；同批次此前轮次也没有预估记录。
- 开工预估（写入第一个源码文件前填写）：约 300–480 分钟（5–8 小时），按有效工作时间计。理由：Java 两阶段准入与锁序、Python 不确定结果恢复、Web 映射三路实施并行，外加 B 的验收复跑——Java 全量约 32 分钟、Python 全量约 3.5 分钟、Web 构建与打包、离线全链 13 场景约 15–20 分钟，且本机重型命令必须串行。
- 与 A 预估的差距是否已告知用户：不适用（A 无预估）。
- 开工时间、各次恢复时间、结束时间（ISO 8601 带时区；开工时间为分钟级近似）：开工 `2026-12-21T09:13:00+08:00`（拉取与接手核验完成）；恢复 `2026-12-21T12:24:00+08:00`（上下文压缩后接续，后台全链任务 B-05 由宿主继续跟踪，未中断）；结束 `2026-12-21T12:34:30+08:00`（源码提交 `d954376` 于 12:33:47 推送并核对远端完成的时刻；本报告与其后的 PIR 文档提交在数分钟内完成，PIR 文档提交的 Git 时间应晚于该时刻）。用户约 12:05 的两次来件（询问 skill 版本、指示按 3.3.0 走）到达时 B 正在等 Java 全量，未产生等待用户的时间。
- 有效工作时间（分钟，不含等待用户输入和会话中断的间隔）及计算依据：约 200 分钟 = 开工到结束约 202 分钟（09:13:00 → 12:34:30）− 等待用户 0 − 会话中断 0（上下文压缩后的接续不足 1 分钟）。
- 其中等待子代理或后台任务的时间（分钟）：约 100 分钟（估计值，按命令起止时间与子代理返回时间推算，未逐分钟记录）：等待子代理约 80 分钟（T-01 首次实施期间约 25 分钟、T-01 返工 11:00–11:41 约 40 分钟、T-02 返工 10:26–10:33 约 7 分钟、T-03 两次补交约 8 分钟；等待期间 B 并行做隔离库准备与对其它子代理的验收）；等待后台任务约 20 分钟（Java 全量 32 分钟与离线全链 8 分钟期间 B 并行写报告与核对，只计纯等待部分；两次旧实现对照约 3 分钟）。
- 超时预警记录：无。实际有效工作时间低于开工预估下界（300 分钟），未触发预警。
- 主要耗时去向：B 设计与定稿约 27 分钟（09:13–09:40）；子代理实施与两次返工约 120 分钟墙钟（09:41 前后–11:41）；B 的串行自验命令合计约 50 分钟（Java 全量 32、离线全链 8、聚焦与对照约 6、其余约 4），大部分与写报告、核对并行；环境问题约 2 分钟（旧实现快照首次缺 `scripts/e2e`，补入后重跑）；等待用户 0。

## 后台任务与子代理

本轮启动的全部后台任务和子代理逐项登记如下。子代理输出只作为声明，B 均用 `git status`、`git diff --stat` 核对实际改动范围，并亲自复跑关键验证后才记为 PASS。三个子代理在设计定稿后同时段派发（T-03 的启动时间为 09:41 CST；T-01、T-02 的精确派发时刻未单独留存）。

| 编号 | 类型（子代理／后台任务） | 目的及写入范围 | 启动时间 | 预计耗时 | 状态 | 结果核验与证据位置 |
|---|---|---|---|---|---|---|
| T-01 | implementer 子代理（Java） | R22-1：F-29 锁定纯重评签发、F-30 分仓入 gate、F-31 新鲜截止、同类补全、交错/冻结时钟测试、文档、O-3；写入 `tradepulse-bootstrap/src/**`、`tradepulse-bootstrap/.gitignore`、两份 deepcoin 设计/API 文档。本轮唯一允许运行 Maven 的实施任务 | 2026-12-21 09:41 CST 前后 | 约 2–3 小时 | 已回收 | 首次交付 10:53 返回：改动范围与主代码 diff 符合设计；B 把黑盒交错类首版放到 `ef0c451` 旧实现上运行（23 例中 21 例失败）。11:00 发回 B 自身设计的收紧（「返工记录」第 1 点），约 11:41 再次返回。B 在最终代码上复跑：Java 聚焦 189/0/0/0、全量 1486/0/0/0，最终黑盒类在旧实现上 25 例中 20 例失败。`evidence/r22-main-java-focused.txt`、`r22-main-java-full.txt`、`r22-main-java-oldcheck.txt` |
| T-02 | implementer 子代理（Python） | R22-2：F-32 意图 CAS 先行的原子拒绝与本地收敛、F-33 可续扫恢复/读失败退避/对账预算、隔离库故障注入测试；写入 `runtime/python/**`（实际 9 个文件，`scripts/e2e` 未动）。未运行 Maven/npm/vite/chrome | 2026-12-21 09:41 CST 前后 | 约 2–3 小时 | 已回收 | 首次交付 10:17 返回：范围与 diff 符合设计，B 复跑聚焦 196 passed、隔离库集成 36 passed，新用例在旧实现上 9 失败 / 5 通过。10:26 发回对账每轮时间预算（「返工记录」第 2 点），10:33 再次返回。B 复跑聚焦 198 passed、集成 36 passed、全量 1153 passed / 3 skipped。`evidence/r22-main-python-focused.txt`、`r22-main-python-integration.txt`、`r22-main-python-full.txt`、`r22-main-python-oldcheck.txt` |
| T-03 | implementer 子代理（Web） | O-4 许可码中文映射与测试、O-6 核查；写入 `apps/web/**`（实际改动 `src/shared/enumLabels.ts`、`src/features/trades/components/TradeDetail.tsx` 一行展示映射、`tests/realExecution.test.ts`）。未运行 Maven/npm build/vite/chrome/tsc | 2026-12-21 09:41 CST | 约 20–40 分钟 | 已回收 | 09:56 首次返回；10:04 补 `ADMISSION_PERMIT_MISSING` 映射后再次返回；11:01 按 Java 取消 `TASK_INTENTS_CHANGED` 的决定移除该映射后第三次返回，最终新增 14 个码的映射。B 复跑 `node --test` 465 tests：464 pass / 0 fail / 1 skip，`tsc`、eslint、`npm run build` 均 exit 0。`evidence/r22-main-web-node-test.txt`、`r22-main-web-tsc.txt`、`r22-main-web-eslint.txt`、`r22-main-web-build.txt` |
| B-01 | 后台任务（B） | 旧实现对照：黑盒交错类首版在 `/tmp/r22-oldjava`（`ef0c451` 快照）上运行 | 约 10:58 CST | 约 3 分钟 | 已回收 | 11:00:48 结束，23 例中 21 例失败；输出未归档（测试类随后按返工调整，以 B-03 的最终版为准） |
| B-02 | 后台任务（B） | Python 全量，B 的隔离库 | 11:02:06 CST | 约 5 分钟 | 已回收 | 11:05:39 结束，1153 passed / 3 skipped，exit=0；`evidence/r22-main-python-full.txt` |
| B-03 | 后台任务（B） | 旧实现对照：最终黑盒交错类 + 测试支撑在 `/tmp/r22-oldjava` 上运行 | 11:43:24 CST | 约 4 分钟 | 已回收 | 11:44:15 结束，25 例：20 失败 / 5 通过，exit=1（预期）；`evidence/r22-main-java-oldcheck.txt` |
| B-04 | 后台任务（B） | Java 全量（含跨语言契约测试，`PG_DSN` 指向 B 的隔离库） | 11:48:09 CST | 约 35 分钟 | 已回收 | 12:20:25 结束，1486/0/0/0，BUILD SUCCESS，exit=0；B 读取 surefire 汇总行与退出码；`evidence/r22-main-java-full.txt` |
| B-05 | 后台任务（B） | 离线全链 13 场景（隔离栈 + 回环假 Deepcoin + 测试凭据），单独运行 | 12:22 CST | 约 15–20 分钟 | 已回收 | 宿主通知退出码 0；B 读取控制台汇总 `SUMMARY total=215 pass=215 fail=0 exit=0`、`report.json` 的 summary 与账务文件（37/37），确认隔离容器与端口已由脚本清理、jar 哈希未变；输出扫描无凭据、无非回环地址后归档。`evidence/r22-main-chain-console.txt`、`r22-main-chain-report.txt`、`r22-main-chain-accounting.txt` |

送审前全部子代理与后台任务均已回收，无运行中条目。

## 阶段进度

- 本轮目标（修复项）：R22-1、R22-2 均有 PASS 证据，2/2。
- 必达项修复使待核实项首次通过：F-29、F-30、F-31、F-32（4 项，仅计一次）；F-33 与 O-3 至 O-6 已处理。
- 整体验收仍为 4/7（AC-1 至 AC-4 PASS）；AC-5、AC-6 待独立 A 评审；AC-7 按用户决定 UNVERIFIED。
- 修复用时（墙钟，含返工，供复盘汇总）：Java（R22-1）子代理 09:41 前后至约 11:41；Python（R22-2）子代理 09:41 前后至 10:33；Web（O-4）子代理 09:41 至 11:01（中间等待 Java 的码变更决定）；B 的设计定稿 09:13–09:40；B 的自验与复跑自 09:56 起与上述并行，至结束。

## 相对于提示词的偏离

1. **纯模式不重跑三项副作用检查**：阶段 B 重评跳过 `riskTracker.observe`、`breachDetector.detect`（日亏损/回撤/连亏检测，会写库并可能触发熔断）和 `writeSnapshot`，因为它们在持有 `risk_states FOR SHARE` 的事务内会自锁。这三项在阶段 A（同一请求、毫秒之前）已执行；阶段 B 通过锁定的 `risk_states` 复核是否已熔断/冷静，权益变化由 Python 发送前的交易所快照容差（0.5%）约束。残余窗口极小，但不能声称阶段 B 独立重跑了这三项。
2. **持仓/意图归属的其它交易行未加锁**：锁定模式下 `checkBucket` 与 D3 归属判断读取其它交易的 `executionChannel` 时仍用普通读（在 intents 之后再批量锁其它任务行会与 `TradeTaskService.disable` 的「任务 → 意图」锁序相反）。`executionChannel` 只在新建/编辑交易时写入，窗口为阶段 B 剩余的几毫秒；当前交易本身已在最前 `FOR SHARE` 加锁。
3. **consume 不可用时选择「原子拒绝」而非「回滚重试」**：与准入不可用时的既有 fail-closed 语义一致（提示词允许两种之一）；可重试的只有 `ADMISSION_ISSUE_BUSY` 与 `ADMISSION_CONSUME_BUSY`。
4. **同类补全超出 F-30 字面范围**：桶已用保证金口径、`unknownPendingIntents`、`ordersToday`、回退桶 id 是 B 判定的同类缺口（评估会读而 gate 未覆盖），不是新增产品范围。
5. **CLOSE 不再要求 K 线与签发时相同**：评估对平仓只用行情做新鲜度判断与快照，新 K 线到达不应误拒减仓；这是有意的策略决定，已写入文档。
6. **O-6 未改测试**：仓库不存在所指的 Playwright 规格，按派工的另一种处理方式在报告说明。
7. **批次文档由 B 提交并推送**：本轮生效提示词要求「提交并推送源码、PIR 文档到 `origin/features/261213-trend-smc-full-chain`」，与 PIR 3.3.0 的默认规则（批次文档由 A 在评审结束后提交，B 不提交批次文档）不同。本轮按生效提示词执行，原因是 A 在另一台机器评审，需要从远端取得报告与证据；切换到 3.3.0 新批次后按新规则执行，届时由 A 在规划时写明批次文档的提交约定。
8. **3.3.0 的两项本轮无法补做**：没有 A 的派工预估可比对（提示词为旧格式）；没有 `bindings.submission`（旧批次没有版本化绑定，校验器对旧批次不校验绑定）。状态行、`PIR-Checks`、`PIR-Inflight`、「时间」与「后台任务与子代理」两节已按 3.3.0 模板填写。

## 未解决问题与风险

- **AC-7 UNVERIFIED**；真实执行部署开关默认关闭；本轮通过不等于可上线。
- **BUSY 重试无上限**（沿用第 21 轮）：`ADMISSION_ISSUE_BUSY` / `ADMISSION_CONSUME_BUSY` 时 Python 回滚认领后下一轮立即重试；每次尝试在 Java 的行锁上至少等 3 秒，持续冲突期间每约 3 秒重做一次含交易所只读的评估。持锁方结束后即恢复。
- **Python 拒绝 CAS 的等待无显式上限**：它等待正在进行的 Java consume 释放意图行锁；Java 每条加锁语句有 3 秒 `lock_timeout`，实际有界，但 JVM 长时间停顿会让 worker 等待。
- **UNKNOWN 找不到时仍保持 UNKNOWN**（沿用 F-25 语义）：完整扫描无匹配按阶梯退避到每小时一次，不自动判死；F-32 的各交错已不再产生这种状态（「已消费但从未发送」本地收敛）。`mark_submitted` 已提交后、POST 之前进程崩溃的窗口仍走 SENDING 超时 → UNKNOWN → 扫描路径。
- **交易所分页语义只在假盘验证**：F-33 只用适配器已在用的查询参数；history 提前终止依赖行内毫秒 `cTime`，字段缺失时不提前终止但仍受页数预算约束。
- **gate v3**：部署瞬间在途的旧版令牌会被拒绝（最长 30 秒），Python 按拒绝处理，不发送。
- **Java 测试会访问飞书 Webhook 地址**（沿用第 21 轮的既有现象）：B 的 Java 全量日志中出现若干 Webhook URL，存入证据前已打码。
- **常驻 JVM 使用仓库 `target/` 下的 jar**：本轮未在仓库内执行 `mvn package`。
- A 机器上的 4 个 `%SystemDrive%` 缓存文件需 A 自行删除（拉取后已被忽略）。
- **PIR 版本切换待 A 执行**：按用户 2026-12-21 的决定此后按 3.3.0 走，但本批次不能原位升级，需 A 新建 3.3.0 批次（「关键决策」第 7 点）。在此之前，本批次的校验器结果仍是 `legacy`。

## 建议评审重点

1. `RealExecutionPermitService.issue` 与 `consume` 的锁序是否逐行一致，以及阶段 B 是否仍有任何数据库读取绕过锁定实体（`RealExecutionAdmissionService` 中 `locked == null` 分支之外）。
2. 纯模式跳过三项副作用检查的取舍（「相对于提示词的偏离」第 1 点）是否可接受。
3. F-32 的「同一认领内继续发送」与「后续认领本地收敛」两条路径的进入条件，以及 `claim_one`/`mark_submitted` 支撑「已消费但从未发送」证明的前提。
4. 在旧实现上运行新增测试的对照证据（两份 `r22-main-*-oldcheck.txt`）。
5. `unknownPendingIntents`、`ordersToday`、桶已用保证金口径这三项同类补全是否恰当。
6. PIR 3.3.0 的接续方式：请 A 在本轮评审并提交评审文档后，新建 `pir_version` 为 3.3.0 的批次接续，并在规划时写明批次文档的提交约定。
