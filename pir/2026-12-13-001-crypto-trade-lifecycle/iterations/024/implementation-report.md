# 实施报告

## 状态
COMPLETED
PIR-Checks: {"R24-1":"PASS","R24-2":"PASS"}
PIR-Inflight: []

- 任务：`2026-12-13-001-crypto-trade-lifecycle`，第 24 轮（R24-1 / AC-6、R24-2 / AC-5、AC-6）
- 执行者：B（ZCode 主会话负责设计、派工、执行验收与关键复跑；`implementer` 子智能体按文件范围实施）
- 派工提示词：`iterations/024/repair-prompt.md`（`Prompt status: READY`，`PIR-Iteration: 24`，`PIR-Required: ["R24-1","R24-2"]`）
- 来源评审：`iterations/023/review-report.md`（`CHANGES_REQUESTED`，86/100；AC-5 通过，AC-6 因 F-38 FAIL；本轮修复 F-38、F-34 残余与 F-39）

## 摘要

第 24 轮关闭第 23 轮评审的阻断项 F-38 与同链路 P2 项 F-34 残余、F-39：

- **R24-1（AC-6）F-38**：删除 `history` 扫描中基于 `cTime` 的提前停止及其 helper/常量。`GET /deepcoin/trade/orders-history` 的 `after` 是上一页最后一条 `ordId`、接口按 `ordId` 倒序返回，页内/跨页 `cTime` 不能推定下一页无目标；现满页一律沿 `after` 持久化游标继续翻页，直到非满页（含空页）正常无匹配、或达到 `MAX_HISTORY_PAGES`/单轮页预算（保存 `history_after/history_pages` 续扫）；`next_after` 缺失/相同转 `PAGINATION_INCOMPLETE` 退避。同步修正设计/API，删除第 23 轮“页内有效有序 `cTime` 足够安全早停”的旧结论，并明确第 23 轮 B 报告中该自验结论不成立。
- **R24-2（AC-5/AC-6）F-34 残余**：回退桶与显式桶的新意图/持仓写者与 `issue`/`consume` 共用既有 `strategy_allocations` 桶行锁（无新迁移）：Java `PaperService.createRealSubmitIntent` 在保存新意图前按 `order.allocationId → task.allocationId → (accountId, strategyId)` 解析并 `FOR UPDATE` 锁桶；Python `db.apply_perp_fill` 在写 REAL 持仓前按 `intent.allocationId → task.allocationId → (task.accountId, task.strategyId)` 解析并 `FOR UPDATE` 锁同一桶行（锁序 `intents→accounts→orders→strategy_allocations→positions`）；`issue`/`consume` 对目标桶行 `FOR SHARE`。覆盖 NULL allocation、显式分仓与跨合约共享回退桶，目标等待写者提交后重新加载候选/持仓重算。同步给 `runtime_executor` 补齐 `strategy_allocations` 的 `SELECT, UPDATE` 权限（角色脚本、隔离链路补授与权限探针，设计/API 部署说明）。
- **R24-2（AC-5/AC-6）F-39**：`_bind_venue_order` 的 `UniqueViolation` fallback 改为 `UNKNOWN → BOOKING_HELD` 条件 CAS（`expected_state="UNKNOWN"`）；仅命中 1 行才提交，0 行则回滚返回失败，不覆盖并发推进的 `MANUAL_REVIEW`/`REJECTED`/已绑定 `OPEN` 等状态、绑定或原因。

主会话串行复跑结果（B 自验）：Java 聚焦 186 例通过；Python 聚焦 240 例通过；隔离 V70 PostgreSQL 集成 58 例通过（新增 F-34 桶锁等待 3 例/F-39 等；既有 F-37/F-35/F-29 保持通过）；Python 全量 1208 passed / 3 skipped / 0 failed；Web `node --test` 465（464 pass / 0 fail / 1 skip）、`tsc`、`eslint`、生产构建通过；Java 全量 1513 run / 0 fail / 0 error / 0 skip，BUILD SUCCESS（32:45）；离线全链 215/215 PASS，账务 37/37 PASS，exit=0（详见「实际命令与结果」）。新增关键用例在旧实现 `c43528f` 上失败：Python 单元 6 failed、集成 3 failed；Java 54 例中 3 failures + 1 error（3 个生产写者锁用例 + 角色授权冒烟）。本轮未触碰 AC-7，未连接真实交易所/测试网，未使用真实凭据或发送真实订单，真实执行开关保持默认关闭；AC-7 保持 `UNVERIFIED`。

## 工作区与基线

- 任务 ID / 批次路径：`2026-12-13-001-crypto-trade-lifecycle` / `pir/2026-12-13-001-crypto-trade-lifecycle`
- 仓库根：`/root/workspace/projects/trade-pulse`；分支 `features/261213-trend-smc-full-chain`；远端 `origin`；上游 `origin/features/261213-trend-smc-full-chain`
- 提示词基线/开工前拉取：本地 `73e8c8ddcd76989e8e48b68ac3e372f434330080` → 远端 `8de3d2900b88e4313dc6fc54715e921263ff2205`（`git pull --ff-only` 快进；新增第 23 轮评审报告/独立证据、第 24 轮修复提示词与 `state.yaml` A 字段，均为批次文档，未改源码）。拉取后本地与远端一致（0 ahead / 0 behind）。送审源码基线为 `c43528f1002ea0f11b16b4eb4c2e3a1b00a5ccdd`。
- 当前版本：源码提交 `9efd8dc25b5e3825a03ecff0a24174f32eebe988`（本轮提交并推送；其后的 PIR 文档提交不改源码）。
- 已有未提交文件：既有未跟踪 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`，未触碰、未提交；`state.yaml` 仅更新 B 字段。
- 本轮负责源码修改：12 个文件，全部在授权路径 `apps/web/`、`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/` 内；未修改 `apps/web/`（本轮无 Web 契约新增）、未新增 Flyway 迁移（最高仍 V70）、未改动历史迁移与既有 P0 行为。
- 生成的 PIR 文档：本报告；`iterations/024/evidence/` 下证据文件（见「实际命令与结果」）；`state.yaml` B 字段。
- 环境：本机 4 vCPU / 16 GB，与常驻服务共用，重型命令串行。隔离 PostgreSQL 容器 `tradepulse-r24-b-pg`（`postgres:16-alpine`，仅 `127.0.0.1:55435`，一次性测试口令），以 psql 按版本顺序应用 `V1..V70`（70 个迁移，另建 `tradepulse_r24old` 克隆库用于旧实现对照）；Java 测试使用 Testcontainers；全部测试凭据为一次性假值、加密替身/回环 HTTP 假服务，不访问真实交易所，不使用真实凭据。

## 提交与推送

- 仓库/分支/远端/上游：`trade-pulse` / `features/261213-trend-smc-full-chain` / `origin` / `origin/features/261213-trend-smc-full-chain`。
- 开工前拉取：`git pull --ff-only`：`73e8c8d` → `8de3d29`，快进成功，仅新增第 23 轮评审与第 24 轮派工文档，无源码冲突。
- 源码提交：`9efd8dc25b5e3825a03ecff0a24174f32eebe988`（`2026-12-22 00:16:06 CST`，12 个文件，`+877/-147`）；提交前 `git fetch origin` 本地/远端同为 `8de3d29`。
- 推送与核对：`git push origin features/261213-trend-smc-full-chain`（快进，未强制/未绕过钩子）→ `8de3d29..9efd8dc`；`git rev-parse HEAD` = `9efd8dc25b5e3825a03ecff0a24174f32eebe988`；`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` = `9efd8dc25b5e3825a03ecff0a24174f32eebe988`；`git rev-list --left-right --count HEAD...@{u}` = `0 0`；`git status --short --untracked-files=all` 仅剩批次文档与既有未跟踪 `r13` 证据。
- 剩余未提交源码：无（`workspace.current_dirty_files: []`）。
- 批次文档提交：按本轮交接需要与第 22/23 轮既有方式，由 B 将本报告、证据与 `state.yaml` B 字段提交并推送到同一远端分支，便于独立 A 拉取评审；其 SHA 见 `git log`（报告无法写入自身提交 SHA），不改源码。

## 修改文件

共 12 个文件（全部在授权路径内；SHA-256 为提交时工作区字节摘要）：

| 相对路径 | 归属与内容（增/删） | SHA-256 |
|---|---|---|
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/repo/StrategyAllocationRepository.java` | T-01，+20：`findByIdForUpdate` / `findByAccountIdAndStrategyIdForUpdate` 桶行排他锁 | `03e60278baebae7ac09f263ebf54a63216fc23b1c8f01284e61a7c0f0e4622ac` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/service/PaperService.java` | T-01，+32：`createRealSubmitIntent` 保存前 `lockBucketForRealIntent`（order→task→回退桶 FOR UPDATE） | `b4831776dbb52a5560af83ff5c9d8bc3cf24d48d29fdbf430684d9591d6ebda0` |
| `tradepulse-bootstrap/scripts/create_runtime_executor_role.sql` | T-01，+4：`runtime_executor` 补 `strategy_allocations` `SELECT, UPDATE` 授权 | `22d08ccaef2611d80bef0d230903a4c37e4e11e5d77e0e058b4339017dc27f28` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/exchange/deepcoin/DeepcoinMigrationSmokeTest.java` | T-01，+15：`runtime_executor` 角色下 `strategy_allocations FOR UPDATE` 权限冒烟 | `c1fd209ca758337d26299d18ae9e25e009c9a6f8e7cb8259dd5449aa908c411e` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/execution/RealExecutionPermitInterleavingIntegrationTest.java` | T-01，+201：生产意图写者（NULL/显式桶/订单显式桶）持桶锁等待重算 + 跨合约持仓写者锁等待 | `a7ffdbfb338094a22a6ea81fa08d728d90d74d7b34668f9b122c7fc920cdea11` |
| `runtime/python/tradepulse_runtime/execution_engine/real_execution.py` | T-02，+21/−65：删除 history cTime 提前停止/helper；`_bind_venue_order` UniqueViolation fallback 条件 CAS | `fcb93f06cf6ff8cbebce1c094a27d24e8585d6f0488cf05cd7973d3edcc5f7a6` |
| `runtime/python/tradepulse_runtime/execution_engine/db.py` | T-02，+80：`_lock_intent_bucket` 统一桶归属解析与 FOR UPDATE；`apply_perp_fill` 写持仓前锁桶；legacy 路径审计注释 | `8290b3131c60779d31b8015fe8f4049fe21b15047839b6d2b491b824043f3e21` |
| `runtime/python/tests/test_real_execution_state_machine.py` | T-02，+167/−36：history 满页继续/目标恢复用例与坏 cTime/乱序保留；F-39 并发状态参数化测试；FakeConn rollback hook | `fd2223ee1ae7d36ab977d23ac4102afac45d2b9df79492068f9da30a3381f4ef` |
| `runtime/python/tests/test_real_execution_integration.py` | T-02，+237/−12：真实 PG 桶锁等待（显式/回退跨合约）、无桶不锁、F-38 history 下一页恢复；既有坏 cTime 用例更新 | `2d60a02eef35d9194d479b030519fa9c86f14d6f40733eeee1b5c8ba822a683b` |
| `scripts/e2e/deepcoin_real_chain_check.py` | T-03，+8/−4：隔离链路补授 `strategy_allocations` `SELECT, UPDATE` 及权限探针 | `477d73b203fbc7814a8d3454e8214c25222ca1945f165e34f46734a737949287` |
| `docs/superpowers/specs/2026-12-20-deepcoin-perpetual-real-execution-design.md` | T-03，+49/−18：history ordId 分页修正、桶级写者锁、F-39 条件 CAS、角色授权与新增 §19 | `1dfe1bb6c2f5e29076570feeaa1442098c55cb30dbc2ee3bef89ac01c9caf559` |
| `docs/superpowers/api/2026-12-20-deepcoin-perpetual-real-execution-api.md` | T-03，+43/−12：§4/§6/§8/§11/§12 同步与新增 §13 契约修正 | `0c059127ec3bddef99c53cf8bf17061cebce01714a5e7a65d2b2c14162089673` |

未改动：`apps/web/`、Java 历史迁移（最高仍 V70）、`tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql`、`state.yaml` 以外 PIR 历史文件、既有未跟踪 `r13-2...` 文件。

## 关键决策

1. **F-38：完全移除 cTime 早停，只按 ordId 游标翻页。** `history_page(inst_id, after)` 契约是 `after` 为上一页最后 ordId、按 ordId 倒序；没有可核对外部跨页排序契约，因此页内 `cTime` 有效/有序/很旧均不能作为停止依据。删除 `HISTORY_EARLY_STOP_SKEW_MS`、`_history_oldest_c_time_ms`、`_history_can_stop_early` 及调用分支；`history` 满页必请求下一页，非满页/空页正常无匹配，`next_after` 缺失/相同转 `PAGINATION_INCOMPLETE` 读失败退避；轮页预算耗尽保存 `history_after/history_pages` 下轮续扫，`MAX_HISTORY_PAGES` 仍 fail-closed。保留 F-35 唯一成交计量/旧 scan/退避/人工期限优先级与 F-37 故障注入。设计/API 删除误导性早停表述并标记录第 23 轮旧结论被取代。
2. **F-34 残余：使用既有 `strategy_allocations` 桶行的排他锁做跨语言桶级串行化。** Java 写者 `PaperService.createRealSubmitIntent` 在保存意图前按 `order.allocationId → task.allocationId → (task.accountId, task.strategyId)` 解析并 `FOR UPDATE`；Python 写者 `db.apply_perp_fill` 在 `intents FOR UPDATE → accounts FOR UPDATE → orders FOR UPDATE` 后、positions 读写前按 `intent.allocationId → task.allocationId → (task.accountId, task.strategyId)` 解析并 `FOR UPDATE`；`issue`/`consume` 既有目标桶行 `FOR SHARE` 与写者互斥。只锁已存在桶行，不建桶、无需迁移；覆盖 NULL allocation、显式分仓、跨合约共享回退桶。写者持锁时目标等待，提交后重新加载候选/持仓重算；目标持锁时写者等待其提交，消除旧快照窗口。`db.apply_fill`/`apply_margin_fill` 经审计仅服务 legacy 非 DEEPCOIN 路径（DEEPCOIN 订单在 `engine.process_order` 优先路由 `real_execution`→`apply_perp_fill`；F-34 仅计 `trade_task_id` 非空且任务为 REAL 的持仓），不会写 REAL 任务持仓。
3. **F-34 残余部署权限：** `runtime_executor` 原先对 `strategy_allocations` 无权限；PostgreSQL `SELECT ... FOR UPDATE` 需要 `SELECT + UPDATE`。已在 `create_runtime_executor_role.sql` 仅补该表 `GRANT SELECT, UPDATE`（不授予 `risk_limits`/`execution_modes` 等其他门禁表权限），并在 `DeepcoinMigrationSmokeTest` 与 `scripts/e2e/deepcoin_real_chain_check.py` 权限探针中验证。部署顺序须先重跑角色脚本再启用新 Python 引擎；无需 Flyway 迁移。
4. **F-39：唯一约束 fallback 条件 CAS。** `_bind_venue_order` 捕获 `UniqueViolation` 回滚后仅执行 `db.update_submit_intent(... state="BOOKING_HELD", ..., expected_state="UNKNOWN")`；命中 0 行（意图已被并发推进为 `MANUAL_REVIEW`/`REJECTED`/已绑定 `OPEN` 等）则回滚返回 False，绝不覆盖人工终态、绑定或原因。正常仍为 `UNKNOWN` 时保持既有 `BOOKING_HELD/VENUE_ORDER_ID_CONFLICT` 语义；`_persist_place_result` 既有分支已带 `expected_state="UNKNOWN"`，复核无同类缺口。
5. **回归与契约：** 未新增 Web 状态/原因码，`apps/web/` 不改；设计与 API 明确第 24 轮修正并以新增 §19/§13 总结，旧历史记录保留并标注取代；未触碰 AC-7。

## 授权与排除范围

- 全部源码改动处于提示词授权路径内且归属清楚；未修改历史迁移、P0 逻辑、其他产品代码；未删除/覆盖既有未跟踪 `r13-2-indicator-ref-attempt-4.txt`。
- 未触碰 AC-7：未连接真实交易所/测试网，未使用真实凭据/真实资金，未发送真实订单；真实提交总开关（Java/Python）保持默认关闭。所有证据来自测试凭据、加密替身、回环 HTTP 假服务、MockWebServer 与隔离 PostgreSQL。
- 未修改 `state.yaml` 的 A 字段/历史；仅更新 B 字段。

## 本轮必达结果自验

### R24-1（AC-6）：F-38 history 翻页与目标恢复

| 项 | 代码/文档位置 | 测试与实测 | 结果 | 证据 |
|---|---|---|---|---|
| R24-1.1 删除 cTime 早停并沿 ordId 游标翻页 | `real_execution.py:2110-2300`（尤其 2270-2295）；设计 §3.2/§12/§16.3/§18.5/§19.1；API §8/§12.8/§13.1 | 删除 `HISTORY_EARLY_STOP_SKEW_MS` 与两个 helper；单测 `test_unknown_history_old_ordered_full_page_requests_next_and_recovers_target:3881`（第一页旧有序满页、第二页 `later-target` 必须请求并绑定 CANCELED/订单 CANCELLED/0 POST）、`test_unknown_history_old_ordered_full_page_continues_until_empty_page:2887`（继续到空页，history 2 次）、`test_unknown_history_old_ordered_full_pages_follow_after_cursor_until_non_full:3739`（两轮续扫，保存游标）；坏 cTime/乱序/偏差用例 `test_unknown_history_bad_c_time_or_skew_does_not_stop_early:3810` 仍通过 | PASS | `r24-main-python-focused.txt`、`r24-main-python-full.txt`、`r24-main-python-oldcheck-unit.txt` |
| R24-1.2 真实 PG 历史目标恢复 | `test_real_execution_integration.py:3994,4061`；fake orders-history ordId 倒序分页 | 集成 `test_r24_history_old_ordered_full_page_continues_and_recovers_target_pg:4061` 断言 2 次 history 请求、绑定 `1500`、意图 CANCELED、订单 CANCELLED、POST=0；`test_r23_history_bad_c_time_or_skew_continues_to_next_page_pg:3994` 4 参数保持通过；旧实现上 `test_r24...` 仅请求 1 次保持 UNKNOWN 失败（`assert 0 == 1`） | PASS | `r24-main-python-integration.txt`、`r24-main-python-oldcheck-int.txt` |
| R24-1.3 保留 F-35/F-37 与回归 | `real_execution.py` fills 唯一计量、scan_version、两阶段提交/人工处置保留 | Python focused 240 通过；集成 58 通过；全量 1208 passed / 3 skipped；离线全链 215/215 PASS，账务 37/37 PASS，exit=0 | PASS | `r24-main-python-*.txt`、`r24-main-chain-*.txt` |

### R24-2（AC-5/AC-6）：F-34 残余桶级写者串行化与 F-39 条件 CAS

| 项 | 代码/文档位置 | 测试与实测 | 结果 | 证据 |
|---|---|---|---|---|
| R24-2.1 F-34 Java 意图写者桶锁 | `StrategyAllocationRepository.java:41,51`；`PaperService.java:687,741-754`；`create_runtime_executor_role.sql:48-51`；设计 §4.3/§8.2/§18.3/§19.2；API §4.1/§6.1/§12/§13.2 | 真库交错 `RealExecutionPermitInterleavingIntegrationTest`：`fallbackBucket_realOrderWriter_holdsBucketLock_consumeWaitsThenRejects:1326`（NULL 回退桶）、`explicitTaskBucket_realOrderWriter_holdsBucketLock_consumeWaitsThenRejects:1355`（task allocation）、`explicitOrderBucket_realOrderWriter_holdsBucketLock_consumeWaitsThenRejects:1384`（order allocation）、`fallbackBucket_crossContractPositionWriter_holdsBucketLock_consumeWaitsThenRejects:1413`（跨合约 ETH 持仓 + 回退桶）；均断言目标 consume 在写者提交前阻塞、提交后拒绝 `BUCKET_BUDGET_EXCEEDED`、意图仍 PENDING、零消费/外写；旧实现上 3 个生产写者用例失败（consume 提前完成） | PASS | `r24-main-java-focused.txt`、`r24-main-java-oldcheck.txt`、`r24-main-java-full.txt` |
| R24-2.2 F-34 Python 持仓写者桶锁 | `db.py:2085-2145,2209-2215`；legacy 审计注释 `db.py:870-875,985-990`；设计 §10/§14/§16.1/§19.2；API §4/§12/§13.2 | 真实 PG 集成 `test_apply_perp_fill_waits_for_bucket_lock_and_books_cross_contract_pg:1507`（参数 `explicit`/`null_fallback`，跨合约共享桶：持锁阻塞，释放后 APPLIED、成交/持仓/现金正确、重复推送 DUPLICATE）、`test_apply_perp_fill_without_allocation_or_task_skips_bucket_lock_pg:1687`；旧实现上 2 参数失败（未进入 `strategy_allocations` 锁等待）；`runtime_executor` 角色下既有 `test_runtime_executor_role_can_claim_process_and_reconcile` 通过（首次因缺授权失败，补授权后重跑通过） | PASS | `r24-main-python-focused.txt`、`r24-main-python-integration.txt`、`r24-main-python-full.txt`、`r24-main-python-oldcheck-int.txt` |
| R24-2.3 F-34 部署权限与链路 | `create_runtime_executor_role.sql:48-51`；`DeepcoinMigrationSmokeTest.java:202-206,257-266`；`scripts/e2e/deepcoin_real_chain_check.py:825-826,840-845` | Java 迁移冒烟 `r20_executorRoleGrantsAllowRealExecutionStatements` 6/6 通过并在 `SET LOCAL ROLE runtime_executor` 下实测 `SELECT ... FOR UPDATE`；旧实现角色脚本下该测试 error `permission denied for table strategy_allocations`；离线全链 215/215 PASS，账务 37/37 PASS，exit=0（含角色权限探针） | PASS | `r24-main-java-focused.txt`、`r24-main-java-oldcheck.txt`、`r24-main-chain-*.txt` |
| R24-2.4 F-39 条件 CAS | `real_execution.py:1316-1368`；设计 §4.3/§4.4/§19.3；API §12.5/§12.6/§13.3 | 单测 `test_venue_order_id_conflict_fallback_does_not_overwrite_concurrent_state:1427` 参数 `MANUAL_REVIEW`/`REJECTED`/已绑定 `OPEN`：回滚后并发推进状态不被 `BOOKING_HELD` 覆盖、原因/绑定/订单保持、无重发；既有 `test_submit_venue_order_id_conflict_books_held` 保持通过；旧实现上 3 参数均失败（`BOOKING_HELD != MANUAL_REVIEW/REJECTED/OPEN`） | PASS | `r24-main-python-focused.txt`、`r24-main-python-full.txt`、`r24-main-python-oldcheck-unit.txt` |
| R24-2.5 不回归 P0/F-29/F-33/F-35/F-36/F-37/O-7 | 既有两阶段许可、执行模式咨询锁、fills 唯一计量/旧 scan、锁后时钟、人工处置与 Web 映射保留 | Java focused 186 通过、Java 全量 1513 run / 0 fail / 0 error / 0 skip，BUILD SUCCESS（32:45）；Python focused 240、集成 58、全量 1208 pass/3 skip；Web 465 测试（464 pass/1 skip）、`tsc`、`eslint`、生产构建通过 | PASS | 见「实际命令与结果」全部证据 |

## 实际命令与结果

全部由 B 在最终工作区（12 个源码文件定稿后）串行执行；Maven、npm build、打包与离线全链不同时运行，`PG_DSN` 指向隔离库（证据中口令打码为 `***`）。Java 测试使用 Testcontainers PostgreSQL；Alpine 镜像与回环假服务。

| # | 时间（CST） | 命令/说明 | 结果 | 证据 |
|---|---|---|---|---|
| 1 | 23:23:06–23:24:45 | `PG_DSN=postgresql://postgres:***@127.0.0.1:55435/tradepulse_r24b mvn -o -B -pl tradepulse-bootstrap -Dtest=ExecutionModeAndTagTest,ExecutionModeGuardTest,RealExecutionPermitFreshnessIntegrationTest,RealExecutionPermitInterleavingIntegrationTest,DeepcoinRealExecutionIntegrationTest,DeepcoinMigrationSmokeTest test` | 186 run / 0 fail / 0 error / 0 skip，BUILD SUCCESS（01:38），exit=0 | `r24-main-java-focused.txt` |
| 2 | 23:31:23–23:32:38 | 旧实现对照（Java）：`/tmp/r24-oldjava`（`git archive c43528f` 的旧生产代码/旧角色脚本 + 覆盖本轮新测试文件）；`mvn -o -B -pl tradepulse-bootstrap -Dtest=RealExecutionPermitInterleavingIntegrationTest,DeepcoinMigrationSmokeTest test` | 54 run / 3 failures / 1 error（旧实现上应失败：3 个生产写者锁用例 + 角色授权冒烟），BUILD FAILURE（01:13），exit=1 | `r24-main-java-oldcheck.txt` |
| 3 | 23:24:55–23:25:23 | `.venv/bin/python -m pytest -q -rs tests/test_real_execution_state_machine.py tests/test_deepcoin_adapter.py tests/test_admission_api.py tests/test_deepcoin_fake_server.py tests/test_real_execution_legacy_isolation.py tests/test_perp_ledger.py` | 240 passed in 27.14s，0 failed，exit=0 | `r24-main-python-focused.txt` |
| 4 | 23:25:23–23:26:34 | `PG_DSN=postgresql://postgres:***@127.0.0.1:55435/tradepulse_r24b .venv/bin/python -m pytest -q -rs tests/test_real_execution_integration.py -m integration` | 58 passed in 59.48s，0 failed，exit=0 | `r24-main-python-integration.txt` |
| 5 | 23:26:34–23:30:26 | `PG_DSN=postgresql://postgres:***@127.0.0.1:55435/tradepulse_r24b .venv/bin/python -m pytest -q -rs` | 1208 passed / 3 skipped / 0 failed（230.06s），exit=0；3 个 skip 为既有环境跳过（chart 真实数据、runtime_sandbox 角色、ACTIVE up-bar 策略） | `r24-main-python-full.txt` |
| 6 | 23:32–23:33 | 旧实现对照（Python 单元）：`/tmp/r24-oldpy`（`git archive c43528f` 旧运行时代码 + 覆盖本轮新测试）；`PYTHONPATH=/tmp/r24-oldpy/runtime/python .venv/bin/python -m pytest -q -rf --tb=line tests/test_real_execution_state_machine.py -k 'old_ordered_full_page or venue_order_id_conflict_fallback'` | 6 failed / 132 deselected（旧实现上应失败：F-38 3 个 history 用例 + F-39 3 个并发状态参数），exit=1 | `r24-main-python-oldcheck-unit.txt` |
| 7 | 23:32–23:33 | 旧实现对照（Python 集成）：克隆隔离库 `tradepulse_r24old`（V1..V70）；`PG_DSN=postgresql://postgres:***@127.0.0.1:55435/tradepulse_r24old PYTHONPATH=/tmp/r24-oldpy/runtime/python .venv/bin/python -m pytest -q -rf --tb=line tests/test_real_execution_integration.py -m integration -k 'r24_history_old_ordered or apply_perp_fill_waits_for_bucket_lock'` | 3 failed / 55 deselected（F-38 history 1 个 + F-34 桶锁 2 参数），exit=1 | `r24-main-python-oldcheck-int.txt` |
| 8 | 23:33 | `cd apps/web && node --experimental-strip-types --test tests/*.test.ts` | 465 tests：464 pass / 0 fail / 1 skipped（1 个既有环境跳过），exit=0 | `r24-main-web-node-test.txt` |
| 9 | 23:33 | `cd apps/web && npx tsc --noEmit` | exit=0 | `r24-main-web-tsc.txt` |
| 10 | 23:33 | `cd apps/web && npx eslint src/features/trades/executionFormat.ts src/features/trades/types.ts src/shared/enumLabels.ts tests/realExecution.test.ts` | exit=0 | `r24-main-web-eslint.txt` |
| 11 | 23:33 | `cd apps/web && npm run build` | exit=0；vite 构建成功（208 modules，仅有既有 chunk 体积提示） | `r24-main-web-build.txt` |
| 12 | 13 | 23:33:54–00:06:41 | `PG_DSN=postgresql://postgres:***@127.0.0.1:55435/tradepulse_r24b mvn -o -B -pl tradepulse-bootstrap test`（后台任务 B-01，期间无其它重型命令） | 1513 run / 0 fail / 0 error / 0 skip，BUILD SUCCESS（32:45），exit=0 | `r24-main-java-full.txt` |
| 13 | 14 | 00:07:10–00:07:36 | 在 `/tmp/r24-build` 源码快照（`git ls-files` 工作树最终源码，`diff -rq` 与工作区一致）执行 `mvn -o -B -pl tradepulse-bootstrap -DskipTests package` | BUILD SUCCESS（24.56s）；jar sha256 `81ff9466f14c9920d119ef0befbef094b9bd6cbce609f06e2dd309db3ece3558`，复制到 `/root/.cache/pir-acceptance/r24/deploy/tradepulse-bootstrap-r24.jar` | `r24-main-chain-build.txt` |
| 14 | 15 | 00:07:46–00:15:16 | 后台任务 B-02：`runtime/python/.venv/bin/python scripts/e2e/deepcoin_real_chain_check.py --jar ... --out /tmp/r24-chain-out`（单独运行，期间无其它重型命令；等待 UTC 5m 边界 1/2） | 215/215 PASS，fail=0，exit=0；独立账务 37/37 PASS，0 FAIL；角色权限探针通过（含 `strategy_allocations` SELECT/UPDATE）；全部回环假交易所、零外部写 | `r24-main-chain-console.txt`、`r24-main-chain-report.txt`、`r24-main-chain-accounting.txt` |

## 隔离并发、故障注入与数值证据

- **F-38 history 翻页**：单元与真实 PG 用例覆盖旧有序满页仍请求下一页并绑定第二页目标（旧代码失败：只调用 1 次 history、保持 UNKNOWN）；坏 cTime 缺失/0/负数/布尔/非数字/乱序/时钟偏差均继续翻页；两满页场景验证页预算耗尽保存 `history_after=4801`、`history_pages=2`，下轮续扫 `after=4801` 到空页结束无重复/无丢失；保留 `MAX_HISTORY_PAGES`、`next_after` 缺失/相同 `PAGINATION_INCOMPLETE` 与 F-35 全部 fills 计量/旧 scan/大历史/退避用例。
- **F-34 真库桶锁与交错**：Java 生产写者 3 条分支（NULL 回退桶、task allocation、order allocation）通过外层事务在 `paperService.createOrder` 返回后、提交前暂停，证明真实生产写者持有 `strategy_allocations` 行锁；并发 `consume` 在写者提交前未完成（等待桶行 `FOR SHARE`），提交后重算拒绝 `BUCKET_BUDGET_EXCEEDED`，目标意图 PENDING/未消费/0 外写。跨合约 ETH NULL allocation 正数量持仓（margin=59900 + 目标 estMargin=200 > 桶 60000）由持桶锁事务插入，`consume` 等待后按持仓重算拒绝。Python 真实 PG 测试用独立 blocker 连接 `SELECT ... FOR UPDATE` 锁桶，worker 线程调用 `db.apply_perp_fill` 在 `pg_stat_activity` 观测到 `strategy_allocations` Lock wait（`statement_timeout=15s` 防永久等待）；释放后 APPLIED，成交/持仓/现金正确，重复 tradeId 返回 DUPLICATE；`explicit` 与 `null_fallback` 两种归属均覆盖跨合约共享桶；无 allocation/无 task 意图跳过桶锁正常入账。`runtime_executor` 角色回归在原授权脚本下首次失败（permission denied），补 `SELECT, UPDATE` 后全量集成 58 通过。
- **F-39 并发回退**：FakeDb 在 `UniqueViolation` 的 `conn.rollback()` 后触发钩子模拟另一事务并发推进意图为 `MANUAL_REVIEW`/`REJECTED`/已绑定 `OPEN`；随后 fallback 条件 CAS `expected_state="UNKNOWN"` 0 行命中并回滚，意图状态/原因/`venue_order_id`/订单绑定均保留、无重发；原 UNKNOWN 正常冲突路径仍置 `BOOKING_HELD/VENUE_ORDER_ID_CONFLICT`。
- **旧实现对照边界**：Java 旧快照 54 例中 3 failures + 1 error；跨合约持仓写者等待用例在旧代码上也通过，因为旧 issue/consume 已有桶行 `FOR SHARE`，该用例验证目标侧等待/重算契约，生产侧新锁由 Python 写者用例与生产意图写者用例红验覆盖。Python 旧快照 6 单测 failed、3 集成 failed；失败断言与预期根因一致（见证据）。

## 返工记录

- T-03 文档复核发现 `runtime_executor` 原无 `strategy_allocations` 权限，`db.apply_perp_fill` 的 `FOR UPDATE` 在生产角色会 `permission denied`；主会话确认后发回 T-01 补角色授权与冒烟测试，并让 T-03 同步隔离链路补授/权限探针。T-02 首次集成出现的唯一失败 `test_runtime_executor_role_can_claim_process_and_reconcile`（permission denied）在授权落盘后重跑 58/58 通过。
- T-02 在实现 F-38/F-39 时更新了既有测试夹具（FakeConn rollback hook、history 旧用例改名/语义纠正），主会话复跑 focused/integration/full 均通过。

## 迁移与回滚

- 无新增 Flyway 迁移（最高仍 V70）；桶级串行化使用既有 `strategy_allocations` 行锁，不改变表结构。
- 部署顺序：先重跑 `tradepulse-bootstrap/scripts/create_runtime_executor_role.sql`（幂等）为 `runtime_executor` 补 `strategy_allocations` 的 `SELECT, UPDATE`，再部署新 Python 引擎；隔离链路脚本已同步补授与权限探针。若未补授权直接部署新引擎，`apply_perp_fill` 会因 `permission denied` 无法入账真实成交（fail-closed，不会静默错账）。
- 回滚：旧 Python 引擎不需要该表权限，可在保留额外 GRANT 的情况下回滚代码；Java 写者锁为运行时行锁无模式变更。无需数据回滚。

## 时间

- 声明：PIR 2.3.0 旧格式派工未写时间预估；B 开工前自估「约 90 分钟（下界 60 – 上界 120 分钟）」，依据为 Java 全量约 33 分钟 + 并行实施约 20 分钟 + 串行 focused/旧实现对照/Web/报告与提交约 25 分钟、离线全链约 8 分钟。
- 开工：2026-12-21 23:05 CST（开工前拉取与核验 23:05–23:06；T-01 Java 约 23:05–23:21；T-02 Python 约 23:05–23:22；T-03 文档约 23:05–23:15，并 23:17–23:18 补链路脚本；主会话并行验收、准备旧快照/隔离库与证据）。
- 结束：00:18 CST。有效墙钟约 73 分钟（等待子代理时间与主会话准备/验收重叠并行；JAVA 全量 32 分 47 秒；离线全链 7 分 30 秒）。
- 超时预警记录：无（按 B 自估 120 分钟上界，实际未超过）。

## 后台任务与子代理

| 编号 | 类型 | 目的与写入范围 | 启动/完成时间（CST） | 预计/实际耗时 | 状态与证据 |
|---|---|---|---|---|---|
| T-01 | implementer 子代理 | R24-2 F-34 Java 桶级写者锁、角色授权与真库交错测试；写 `tradepulse-bootstrap/**` | 23:05–23:21 | 约 16 分 | 已回收；主会话核对 5 文件 diff、复跑 Java focused/oldcheck/full；证据 `r24-main-java-*.txt` |
| T-02 | implementer 子代理 | R24-1 F-38 移除 history 早停与 R24-2 F-39 条件 CAS、F-34 Python 持仓写者桶锁；写 `runtime/python/**` 4 文件 | 23:05–23:22 | 约 17 分 | 已回收；主会话核对 4 文件、复跑 Python focused/integration/full/oldcheck；证据 `r24-main-python-*.txt` |
| T-03 | implementer 子代理 | 设计/API 同步与隔离链路角色脚本；写 `docs/superpowers/{specs,api}/**`、`scripts/e2e/deepcoin_real_chain_check.py` | 23:05–23:15、23:17–23:18 | 约 11 分 | 已回收；主会话核对文档 diff、旧表述 grep 与 `py_compile` |
| B-01 | 后台任务（B） | Java 全量（Testcontainers + 隔离库） | 23:33:54–00:06:41（跨日） | 32 分 47 秒 | 已回收；1513 run / 0 fail / 0 error / 0 skip，BUILD SUCCESS（32:45），exit=0；证据 `r24-main-java-full.txt` |
| B-02 | 后台任务（B） | `/tmp` 快照打包 jar 与离线全链（回环假交易所） | 00:07:10–00:15:16（跨日） | 8 分 6 秒 | 已回收；jar BUILD SUCCESS（24.56s，sha256 81ff...）；离线全链 215/215 PASS，账务 37/37 PASS，exit=0；证据 `r24-main-chain-*.txt` |

送审前全部子代理与后台任务已结束，`PIR-Inflight: []`。

## 阶段进度

- 第 24 轮 B 自验：R24-1 PASS（F-38 已修，AC-6 待 A 复核）、R24-2 PASS（F-34 残余与 F-39 已收口；AC-5 已通过、AC-6 待 A 复核）；批次验收结论待独立 A 评审。
- 批次既有结论保持：P0 AC-1 至 AC-4 PASS（4/4）；AC-5 第 23 轮 A 已通过（5/7 中已计）；AC-6 待 A 新一轮确认；AC-7 保持 `UNVERIFIED`（按用户决定暂不做真实下单），整体仍以 A 评审为准。

## 相对于提示词的偏离

1. **PIR 文档提交方式**：按本轮交接需要及第 22/23 轮既有方式，由 B 在源码推送后提交并推送 `iterations/024/implementation-report.md`、`iterations/024/evidence/` 与 `state.yaml` B 字段到同一远端分支，供独立 A 拉取；默认 PIR 角色中批次文档由 A 收尾提交，但若 B 不提交则跨会话 A 无法取得报告/状态。未改 A 的历史字段/文件。
2. **范围细项**：为实现 F-34 Python 写者桶锁，必须同步补齐 `runtime_executor` 对既有 `strategy_allocations` 的 `SELECT, UPDATE` 授权并更新隔离链路补授/探针；这是该修复可部署所必需，均在授权路径内，未扩大产品范围。
3. **无 Web 源码改动**：本轮原因码/状态机未引入新码，Web 仅做回归验证，未改 `apps/web/`。

## 未解决问题与风险

- AC-7 继续保持 `UNVERIFIED`：无真实交易所/测试网验证、无真实成交/资金结果；真实提交开关默认关闭，本轮通过不代表可上线。
- 删除 history 提前停止后，大历史场景会按 `after` 游标翻更多页；现有单轮页预算（默认 4 页）、时间预算（默认 10 秒）、持久化续扫与 `MAX_HISTORY_PAGES` 限制仍在，但第 24 轮未重新测量延迟数值（文档已标注第 23 轮旧口径），无超时回归断言失败。
- 桶级写者锁依赖部署时重跑角色脚本补齐 `strategy_allocations` SELECT/UPDATE；若漏跑会导致新 Python 引擎 `apply_perp_fill` fail-closed permission denied，需按设计 §14/§16.1 部署顺序执行。角色脚本仍沿用既有 `GRANT CONNECT ON DATABASE tradepulse` 写死库名/隔离链路补授方式，本轮未改该历史约定。
- 工作区既有未跟踪 `r13-2-indicator-ref-attempt-4.txt` 保持未提交，合并前仍需用户确认（见 `state.yaml` 既有 open_questions）。

## 证据边界与 A/B 区分

- 第 23 轮 A 独立评审的 Python focused 证据为 `iterations/023/evidence/review-r23-independent-python.txt`（237 passed in 35.43s）与 Web Node 证据 `review-r23-independent-web.txt`（465 tests / 464 pass / 0 fail / 1 skip）；A 未独立跑 Java/PG/全量/离线全链。本轮上述全部命令与结果均为 B 自验，不冒充 A 独立验证；A 第 24 轮评审应以自己拉取后的独立核验为准。
- 旧实现对照：Python 旧快照为 `c43528f` + 新测试文件，克隆隔离库 `tradepulse_r24old`；Java 旧快照为 `c43528f` 生产代码/旧角色脚本 + 新测试。旧实现上的失败输出见 `r24-main-*-oldcheck-*.txt` 与 `r24-main-java-oldcheck.txt`。
- 本机 4 vCPU / 16 GB 与常驻服务共用，重型验证全部串行；全部证据来自测试凭据、加密替身、回环假服务与隔离 PostgreSQL，未访问真实交易所/测试网，未使用真实凭据或真实资金；AC-7 保持 `UNVERIFIED`。

## 建议评审重点

1. F-38：确认 history 满页分支只依赖 `after` 游标与非满页/页上限结束，坏 cTime/乱序不再触发早停；确认第 23 轮旧测试已改为必须请求下一页并绑定目标，设计/API 旧表述已清除或标为历史。
2. F-34：核对 Java `PaperService.createRealSubmitIntent` 的桶解析优先级与 issue/consume 一致，桶行 `FOR UPDATE` 与 `FOR SHARE` 互斥且无环等待；核对 Python `apply_perp_fill` 的解析/锁序与 legacy 路径审计；核对角色脚本与隔离链条授权可部署。
3. F-39：核对 UniqueViolation fallback 条件 CAS 无覆盖人工终态/绑定/原因，且正常 UNKNOWN 路径保持 `BOOKING_HELD`。
4. 旧实现对照证据与验证范围：确认新增关键测试在旧实现上失败的输出，以及 Java/Python/Web 回归与离线全链结果。
