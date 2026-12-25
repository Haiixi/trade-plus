# 实施报告

## 状态
COMPLETED
PIR-Checks: {"R19-1":"PASS","R19-2":"PASS"}

第 19 轮（2026-12-20 17:44 CST 收尾）：R19-1（F-17、F-21）与 R19-2（F-20）全部完成，关闭条件都有确定性测试与真实链路证据。源码已提交并推送（`71eccfeb1f83a073b06ae6f2c8234667994f588c`），批次切到 `READY_FOR_REVIEW / IMPLEMENTING`，交独立评审。

## 摘要

- **R19-1 / F-17（有归属持仓的已有错标）**：`PositionTagReconciler` 不再因已有标签跳过。`trade_task_id` 非空的持仓一律经本交易作用域候选计划（`PositionPlanRepository.findExecutedCandidatesFor` + `PositionPlanMatcher.latestFor`，未改）重算 `layer` / `period` / `risk_amount` / `risk_pct`：无标签则新增；已有标签与重算结果一致则不写；不一致则原地更新同一行（保留 `id` 与 `created_at`）。本交易没有可匹配的 `EXECUTED` 计划时不新写、不改写、不借用。
- **R19-1 / F-21（只扫前 200 行）**：候选持仓（`trade_task_id` 非空，或尚无标签）改为 `PositionRepository.findTagReconcileCandidatesAfter` 按 `id` 键集分页遍历，每页 200 行；走主键与 `position_tags.position_id` 唯一索引，不新增迁移、索引或列。
- **可判定与不可判定范围**：可判定 = `trade_task_id` 非空（归属已知，按本交易计划重算）；不可判定 = `trade_task_id IS NULL` 的升级前旧持仓——已有标签原样保留，未打标的只匹配同样无归属的计划（没有则不写），不猜测、不回填。
- **R19-2 / F-20（告警事件被合并）**：止损止盈持久事件键改为 `sl-tp:<accountId>:<instrumentId>:<planPublicId>:<positionId>:<kind>`（抽成 `PositionRiskMonitor.stopTakeProfitEventKey`），最坏 159 字符，小于 `alert_events.event_key` 的 160。持仓行没有 id（未持久化）时在写去重键之前拒绝发布。`AlertEventService`、强平与保证金告警键均未改。
- **验证**：主会话复跑 Java 聚焦 75（含 3 个真实 PostgreSQL 的 Spring 类）、相邻 200、变异恢复后 75、「干扰条件组合运行」24，全部通过；Java 全量首次 1279 个里 1277 通过（2 个失败是本轮新建持久化用例在共享上下文下的健壮性问题，已修复），修复后重跑 1279 个全部通过、一次全绿（含出网相关用例）。三项变异全部被测试抓住（失败用例 5 / 18 / 3 个），恢复后三份主源码字节与验收态一致。Python 与前端未改、未跑。
- **真实链路（隔离 PAPER 栈）**：同一种子数据在第 18 轮构建上原样复现三个缺陷（错标不动、第 217 / 218 行不被处理、两个无归属持仓合并成一条 `aggregated_count=2` 的事件），切到第 19 轮构建后由真实调度器改正（错标原地重算且标签行 id / `created_at` 不变、第 217 行纠正、第 218 行补写、两个持仓两条独立事件）；静默窗口内重启后同键只累加、不新增行；种子已清理。基线 11、种子提交 8 与只读复核 8、对照 9、修复 13、重启聚合 5、清理 7，全过。

## 工作区与基线

- 任务 ID 与相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle`（第 19 轮，`iterations/019/`）。
- 本地任务根目录：`/root/workspace/projects/trade-pulse`（分支 `features/261213-trend-smc-full-chain`，远端 `origin`，上游 `origin/features/261213-trend-smc-full-chain`）。
- 提示词基线版本：已评审源码基线 `f256c84436285911973254a17cbe9364830b59bf`（父 `6934ae7`）；评审文档提交 `243bbdde4bae34f398428566806ed8a1572fe20f`。
- 开工前拉取后版本：`d496f72089a896b6a0ed5f96918276685f55a64d`，见下节。
- 当前版本：`71eccfeb1f83a073b06ae6f2c8234667994f588c`（父 `d496f72`）。
- 已有未提交文件：`pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`（未跟踪，非本任务，未触碰）；三个截图目录为批次排除路径。接手时已跟踪文件无修改。
- 本任务负责的修改文件：见「修改文件」（3 个主源码、7 个测试、2 份契约文档）。
- 生成的 PIR 文档：本报告、`iterations/019/evidence/`、`state.yaml`（B 所有字段）；另对 `iterations/018/implementation-report.md` 的 4 处过时表述追加了「第 19 轮更正」标注（原文保留，见「偏离」第 5 条）。

### 开工前拉取（2026-12-20 07:45 UTC）

| 项 | 记录 |
|---|---|
| 拉取前 | `git status`：已跟踪文件 0 处修改，仅上述未跟踪文件；HEAD `243bbdde4bae34f398428566806ed8a1572fe20f` |
| 命令 | `git fetch origin features/261213-trend-smc-full-chain` → `git merge --ff-only FETCH_HEAD`；`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 核对 |
| 结果 | `243bbdd..d496f72`，`0 ahead / 1 behind`，快进成功；拉取后本地 HEAD = 远端引用 = `d496f72089a896b6a0ed5f96918276685f55a64d`；工作区仍无已跟踪修改 |
| 新增提交 | `d496f72`「docs(pir): 第18轮评审 CHANGES_REQUESTED，派工第19轮修复」，5 个文件（+184 / −9），全部在 `pir/2026-12-13-001-crypto-trade-lifecycle/` 下：`state.yaml`、`iterations/018/review-report.md`、`iterations/018/evidence/review-r18-{java-focused,python-focused}.txt`、`iterations/019/repair-prompt.md` |
| 对源码基线的影响 | `git merge-base --is-ancestor f256c844 HEAD` 成立；`git diff f256c844 HEAD -- . ':!pir'` 为空（基线之后只有 2 个纯文档提交） |
| 对派工的影响 | 活动派工由「第 18 轮已送审」变为「第 19 轮修复」：`state.yaml` 为 `ITERATING / CHANGES_REQUESTED`、`iteration: 19`，`artifacts.repair_prompt: iterations/019/repair-prompt.md`。采用最新有效派工 |
| 接手核验 | 提示词首块 `Prompt status: READY`、`PIR-Task` / `PIR-Iteration: 19` / `PIR-Required: ["R19-1","R19-2"]` 与状态一致；`acp_source: null`，ACP 来源核验不适用。核验通过后把 `phase` / `status` 切为 `IMPLEMENTING / IMPLEMENTING`（`iteration` 与 `history` 未动） |

## 关键决策

1. **候选持仓用一条 JPQL、按主键键集分页。** `PositionRepository.findTagReconcileCandidatesAfter(lastId, pageable)`：`p.id > :lastId and (p.tradeTaskId is not null or not exists (select t.id from PositionTag t where t.positionId = p.id)) order by p.id`。游标取本页最后一行 id；空页、不足一页、游标未前进（防御）即结束。只改 `position_tags` 不影响 `positions` 的 id 顺序，所以不会因更新漏行或死循环。执行路径在隔离 PostgreSQL 上实测（`r19-1-main-candidate-query-explain.txt`）：每页都走 `positions` 主键范围扫描（`Index Scan using positions_pkey`，`id > lastId`，不排序、不回头）；「是否已有标签」一侧，小表时是每页一次对 `position_tags` 的哈希子计划（约 1 万行标签：每页 3.3 ms），大表时是逐行 `Index Only Scan using position_tags_position_id_key`（100 万行持仓 / 50 万行标签：每页 0.6–0.7 ms、约 1300 个缓冲）。每页代价与表规模无关，所以没有新增迁移或索引。候选很稀疏时，一页需要沿主键向后扫更多行才能凑满 200 行，仍是有序索引范围扫描。
2. **每页一次取标签。** 用已有的 `PositionTagRepository.findByPositionIdIn` 批量取本页已有标签，不再每行一次 `findByPositionId`。
3. **逐行规则。** 已有标签且 `trade_task_id IS NULL`：保留、跳过、不查计划。其余行：取本交易计划；没有匹配计划则不动。有匹配计划：无标签 → 新增；有标签且四个派生字段一致 → 不调用 setter、不 `save`；不一致 → 只对不一致字段调用 setter 后 `save` 同一实体。
4. **`risk_pct` 纳入重算。** `PositionTag` 持久化 `risk_pct`，且 `PositionPlanService.tagPosition` 在执行计划时会写它。因此对账新增标签与纠正错标都从计划 `computed` 的 `riskPct` 取值（`riskPctOf`），计划里没有该字段时按 null 写回，不保留别的计划写入的值。`computed.riskPct` 由 `Decimals.pct`（2 位小数）生成，能被 `numeric(9,4)` 精确表示，不会因列标度舍入而每轮误判不一致。
5. **数值比较忽略标度。** `BigDecimal` 用 `compareTo`（库中 `numeric(36,18)` 的 `5.000…` 与计划里的 `5.0` 视为一致），null 与 null 一致。
6. **事件键把持仓 id 放在计划之后。** `sl-tp:<accountId>:<instrumentId>:<planPublicId>:<positionId>:<kind>`。最坏长度核算：`sl-tp:` 6 + 账户 id 最多 19 位 + 冒号 + 标的最长 64（`positions.instrument_id` 与 `alert_events.instrument_id` 列宽）+ 冒号 + UUID 36 + 冒号 + 持仓 id 最多 19 位 + 冒号 + `TAKE_PROFIT` 11 = 159 < 160。不截断。标的 id 自带冒号，键本来就不按位置解析，仓库内也没有其他地方解析 `sl-tp:` 键（`rg` 核对过 Java 主源码、前端与 Python）。
7. **持仓行没有 id 时拒绝发布。** 未持久化的行无法与同计划的其他持仓区分，回退成不含持仓身份的键等于重新引入合并，所以 `publishStopTakeProfit` 在 `activeAlerts.putIfAbsent` 之前返回并记 warn，不留去重键。生产路径的持仓都来自仓库查询，必然有 id；单测夹具改为显式 `setId`。
8. **`AlertEventService` 不改。** 同一键在静默窗口内仍聚合为一条并累加 `aggregated_count`，变更的只是生产者键。`cleanupDedupState` 里「夹具中无 id 的持仓行退回按标的判断」的分支因止损止盈键必然带 `positionId` 而不可达，简化为只按 `openPositionIds` 判断。
9. **真实链路的遗留数据用 SQL 构造。** V66 与第 18 轮之后，正式业务入口已不可能再造出「无归属持仓共享旧计划」这类升级前遗留数据；对账与告警链路本身仍是隔离栈里真实运行的调度器和 `AlertEventService`。
10. **全量 Java 与构建都在仓库的 `target/` 上只做 `test`，jar 在仓库外副本构建。** 常驻服务正在使用 `tradepulse-bootstrap/target/*.jar`，全程未执行 `clean` / `package` / `install`（仓库内），构建前后常驻 jar 的修改时间、大小与 SHA-256 一致（`r19-1-main-stack-build.txt`）。
11. **新建的告警持久化用例每个用例注册全新用户。** Java 全量首次运行暴露出共享测试上下文的干扰：别的测试给种子用户留下了飞书渠道，使 `AlertEventService.publish` 变慢（见「全量回归首次运行暴露的测试健壮性问题与修复」）。三个用例改为各自注册全新用户，并加了有上限的等待；生产代码未改。

## 修改文件

| 相对路径 | 修改归属及内容 | 行数变化 | 文件 SHA-256 |
|---|---|---|---|
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/repo/PositionRepository.java` | R19-1：新增 `findTagReconcileCandidatesAfter`（JPQL，键集分页候选查询） | +13 / −0 | `58f35ef851df89d2f4eb791ab6d1156170a369ccd6104c8aee22d0c41ec7f70b` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionTagReconciler.java` | R19-1：`reconcile()` 重写为键集分页 + 逐行重算 / 原地更新；新增 `riskPctOf`、`sameTag`、`decimalEquals`、`computedDecimalOf`；类注释同步 | +100 / −28 | `816c121619f455d9c6d02c698de279edf8a92f2fc67360e742a14d864a71087a` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionRiskMonitor.java` | R19-2：新增 `stopTakeProfitEventKey`；无持仓 id 拒绝发布；`cleanupDedupState` 去掉不可达回退；类注释同步 | +26 / −9 | `83d13963a75380d53d3fb5a2b38e9fa023d95e395b3e41bc04abc9cdaa9f99f1` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionTagReconcilerTest.java` | R19-1：原有 5 个用例迁到新查询；新增 10 个 | +470 / −20 | `80a160e0b464523bb1fb99eca218671a0b1486562934cc1dc29f76e210989121` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionTagReconcilePersistenceTest.java` | R19-1（新建）：真实 PostgreSQL 持久化回归 | 新建 284 行 | `728efe1dfd9c4022a8706adb6d3dd76dcb916e42fa82d7df594c02a74d3c0d4f` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionRiskMonitorTest.java` | R19-2：夹具显式赋持仓 id；9 个既有用例的事件键断言改为新格式；新增 5 个 | +159 / −11 | `21ee4595a635760e173e68e566b7a6aced46c054208361e491ade996f022e342` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/StopTakeProfitAlertEventPersistenceTest.java` | R19-2（新建）：真实 `AlertEventService` + PostgreSQL；每个用例注册全新用户（全量首次运行后补强） | 新建 305 行 | `0a10b4e5a684ccca94377593012d6f7793b7f9a8b1cc40247462fd166c1232cc` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/api/PositionPlanLifecycleApiTest.java` | R19-2：2 个既有用例的事件键断言加入持仓 id | +2 / −2 | `53627d1c520ca0607c67612e8bd578bf42d6a92f1199972d7b51b1d4e7cfafdd` |
| `docs/superpowers/specs/2026-12-11-paper-margin-short-leverage-design.md` | 更正第 443 / 444 行口径；新增「第 19 轮」小节与修订记录 | +10 / −2 | `adbe58f76bf7411668b069206199929647e9a8c692af177b9d7a980cdebe3aae` |
| `docs/superpowers/api/2026-12-11-paper-margin-short-leverage-api.md` | 更正第 296 / 297 行口径；新增 6.2 小节 | +8 / −2 | `fb529510af92f273c73e4e46b9a4b82c6e71c2b5b7f4b2f668bdfebab5082019` |

未改动：`AlertEventService.java`、`PositionPlanRepository.java`、`PositionPlanMatcher.java`、`PositionPlanService.java`、任何迁移、`runtime/python/`、`apps/web/`、`scripts/e2e/`。

## 完成情况：F-17 / F-20 / F-21 对照关闭条件

| 发现 | 关闭条件 | 实现 | 确定性证据 | 真实链路证据 |
|---|---|---|---|---|
| F-17 | 1. 有归属持仓不因已有标签跳过；按本交易计划重算四个派生字段；一致不写、不一致原地更新并保留 `id` / `createdAt`；无本交易计划不写不改 | `PositionTagReconciler.reconcile()` 第 65–112 行 | `ownedMistaggedTagsAreCorrectedInPlacePerTrade`（同桶同向两交易各有错标，各自改回本交易计划，二次对账零写入）、`ownedPositionWithCorrectTagDoesNotCallSettersOrSave`、`riskPctMismatchIsCorrectedWithoutTouchingOtherFields`、`staleRiskPctIsClearedWhenPlanHasNoRiskPct`、`decimalScaleOnlyDifferenceIsNotTreatedAsMismatch`；真实库 `reconcileCorrectsAndBackfillsBeyondFirstPageWithoutDuplicatingRows` | S8：持仓 107 的标签被改错后在第 18 轮构建上不动；切到第 19 轮后回到 `SATELLITE / SCALP / 5 / 0.5000`，仍是 id 107、`created_at` 不变的那一行 |
| F-17 | 2. 「已有错标的有归属持仓 + 同桶同向两笔交易」各自改正、互不影响、再对账幂等、不新增行；已正确标签不无谓写入 | 同上 | `ownedMistaggedTagsAreCorrectedInPlacePerTrade`；真实库用例二次 `reconcile()` 后所有行 id 与字段不变、行数不变 | S8：持仓 107 与第 217 行的 T2（同归交易 333、不同资金桶）同时被纠正，标签行数不增 |
| F-17 | 3. 同步删除或更正报告、设计、API 中相冲突的表述 | 两份契约文档第 443 / 444、296 / 297 行改写并新增小节；第 18 轮实施报告 4 处加「第 19 轮更正」 | 两份文档 `rg '已有标签不自动改写|行不自动改写|已有错误标签不改写'` 0 命中 | — |
| F-21 | 改为遍历全部需要核对的持仓（筛选后分页或键集循环），不遗漏已打标但有归属的行；补「>200 行且目标不在首页」用例 | `findTagReconcileCandidatesAfter` + 键集循环 | `reconcileTraversesAllCandidatesByKeysetAcrossPages`（230 行、游标 0 → 200、第 201 / 202 行目标被处理、第 1 页每行一次）、`reconcileStopsAfterFullPageFollowedByEmptyPage`；真实库 205 条候选之后的两个目标 | S8：110 行惰性持仓之后的第 217 行（错标）与第 218 行（未打标）在第 18 轮构建上不被处理，第 19 轮构建上分别纠正、补写 |
| F-20 | 1. 事件键含稳定持仓身份；不同持仓不因同计划合并；同持仓同计划仍受静默窗口节流 | `stopTakeProfitEventKey` | `unownedPositionsSharingPlanPublishSeparateAlertsByPositionId`、`samePositionSamePlanRepeatedStopLossPollingPublishesOnce`、`samePositionSamePlanRepeatedTakeProfitPollingPublishesOnce`；真实库 `unownedPositionsSharingPlanPersistSeparateEventsByIdentity`、`alertEventServiceAggregatesSamePositionKeyAndSeparatesDifferentPositionKeys` | S8：同账户 / 标的 / 方向、不同资金桶的两个无归属持仓共享计划 289——第 18 轮构建落 1 条 `n=2`；第 19 轮构建落 2 条各 `n=1`，键为 `sl-tp:204:BINANCE:SPOT:PIRPCJ8QDUSDT:<计划>:713:STOP_LOSS` 与 `…:714:STOP_LOSS`；重启后同键 `n` 1 → 2、仍 2 行 |
| F-20 | 2. 核算最大长度并验证不超过 160；处理 `positionId == null` 的夹具 | 最坏 159；无 id 拒绝发布 | `stopTakeProfitEventKeyWorstCaseLengthFitsColumnAndKeepsPositionIdentity`（恰为 159）、`positionWithoutIdSkipsPublishUntilIdPresent`；真实库 `longestStopTakeProfitEventKeyPersistsWithinRealColumnWidth`（159 字符的键写入真实列并读回，列宽 160） | S8 中库内新键实际最长 87 字符 |
| F-20 | 3. 同步更新设计与 API 文档的事件键格式、长度、「按持仓份额 × 计划隔离」契约 | 第 444 / 297 行与新增小节 | — | — |

R18-2（先过滤再 LIMIT 50）与 R18-3（schema 确认）的代码未动，相邻回归 `PositionPlanLifecycleApiTest`（含 `scopedPlanQueryFiltersTradeTaskBeforeLimit50`）、`PaperPositionViewServiceTest`、`PositionPlanMatcherTest` 全部通过。Python 未改。

## 因行为变更而修改的既有断言

- `PositionRiskMonitorTest`：`longStopLossTriggersWhenMarkDropsBelowStop`、`longTakeProfitTriggersWhenMarkRisesAboveTarget`、`shortStopLossTriggersWhenMarkRisesAboveStop`、`shortTakeProfitTriggersWhenMarkDropsBelowTarget`、`multiDirectionUsesPlanOfMatchingDirection`、`sameDirectionDifferentBucketsUseOwnPlan`、`twoTradesSameBucketTriggerIndependently`、`twoTradesSameBucketPublishSeparateAlerts`、`unownedPositionMatchesUnownedPlan`——事件键断言加入持仓 id（夹具显式赋 id 2001 / 2101 / 2102 / 2201 / 2202 等）；多空与多桶用例同时补了键与 payload `positionId` 断言。
- `PositionPlanLifecycleApiTest`：`scopedPlanQueryFiltersTradeTaskBeforeLimit50`、`monitorPersistsScopedStopLossEventForTriggeredTradeOnly`——事件键断言加入持仓 id。
- `PositionTagReconcilerTest` 原有 5 个用例：夹具由 `findAll(Pageable)` 迁到 `findTagReconcileCandidatesAfter` 与 `findByPositionIdIn`，断言口径不变。

## 自验命令与结果

全部由主会话在仓库根串行执行（同一时刻只有一个重型命令），命令形如 `mvn -o -B -pl tradepulse-bootstrap -Dtest=<类列表> test`；每次运行的头尾都记录了三份主源码字节的 SHA-256。时间均为 UTC。

| 项 | 命令 / 时间 | 结果 | 证据 |
|---|---|---|---|
| Java 聚焦 | `-Dtest=PositionTagReconcilerTest,PositionTagReconcilePersistenceTest,PositionRiskMonitorTest,StopTakeProfitAlertEventPersistenceTest,PositionPlanLifecycleApiTest`（最终字节 09:09:23 → 09:09:54） | **75 通过**（15 + 1 + 47 + 3 + 9），Failures 0 / Errors 0 / Skipped 0 | `r19-1-main-java-focused.txt` |
| 变异 ① | `-Dtest=PositionTagReconcilerTest,PositionTagReconcilePersistenceTest`（08:20:03 → 08:20:46） | 16 个里 **5 个失败**（预期） | `r19-1-main-mutation-1-skip-tagged-java.txt` |
| 变异 ③ | 同上（08:21:27 → 08:22:10） | 16 个里 **3 个失败**（预期） | `r19-1-main-mutation-3-first-page-only-java.txt` |
| 变异 ② | `-Dtest=PositionRiskMonitorTest,StopTakeProfitAlertEventPersistenceTest,PositionPlanLifecycleApiTest`（最终测试字节 09:10:55 → 09:11:48） | 59 个里 **18 个失败**（预期） | `r19-1-main-mutation-2-no-position-id-java.txt` |
| 变异恢复后 | 与聚焦同一用例集（最终字节 09:12:09 → 09:13:01） | **75 通过**；三份主源码 SHA-256 回到 `58f35ef8…` / `816c1216…` / `83d13963…` | `r19-1-main-java-mutation-restored.txt` |
| Java 相邻 | 18 个引用 `PositionRiskMonitor` / `AlertEventService` / `PositionRepository` / 标签的测试类（最终字节 09:09:54 → 09:10:35） | **200 通过**（`PositionPlanServiceTest` 34、`PaperPositionCleanupApiTest` 25、`PositionOrderRiskEvaluatorTest` 19、`PaperPositionDirectionApiTest` 18、`RiskBreachDetectorTest` 16、`StrategyLadderCheckServiceTest` 16、`StrategyLadderEvaluatorTest` 15、`PositionPlanMatcherTest` 9、`RiskPrecheckServiceTest` 8、`RiskStateServiceCooldownTest` 6、`ExecutionModeGuardTest` 6、`ExecutionModeAndTagTest` 5、`ExecutionModeLinkageApiTest` 5、`PermissionStateServiceTest` 4、`OrderAlertPollerTest` 4、`PositionOwnershipAttributionTimingTest` 4、`DailyReportJobTest` 3、`PaperPositionViewServiceTest` 3），Failures 0 / Errors 0 / Skipped 0 | `r19-1-main-java-adjacent.txt` |
| 干扰条件组合运行 | `-Dtest=AlertChannelConfigEncryptionApiTest,AlertChannelCryptoTest,AlertChannelKindApiTest,RateAndFeishuTest,StopTakeProfitAlertEventPersistenceTest`（09:13:01 → 09:13:27；前四类先在共享上下文里给种子用户留下飞书渠道） | **24 通过**，持久化类 3 个在干扰条件下 1.9 秒 | `r19-1-main-persistence-interference.txt` |
| Java 全量（首次） | `mvn -o -B -pl tradepulse-bootstrap test`（08:35:33 → 09:06:59，31 分 25 秒） | **1279 个里 1277 通过，2 个失败**——都是本轮新建持久化用例在共享上下文下的健壮性问题（见下节），其余含出网相关用例全部通过；Errors 0 / Skipped 0 | `r19-1-main-java-full-attempt-1.txt` |
| Java 全量（修复后重跑） | `mvn -o -B -pl tradepulse-bootstrap test`（09:13:42 → 09:42:46 UTC，29 分 03 秒） | **1279 通过**，Failures 0 / Errors 0 / Skipped 0，一次全绿（含出网相关用例）；本轮新增的 19 个用例都在内，持久化类 1.6 秒 | `r19-1-main-java-full.txt` |
| Python | 未改、未运行 | — | — |
| Web | 未改、未运行 | — | — |

### 全量回归首次运行暴露的测试健壮性问题与修复

Java 全量首次运行（`r19-1-main-java-full-attempt-1.txt`）里，本轮新建的 `StopTakeProfitAlertEventPersistenceTest` 有 2 个用例失败（聚焦运行三次全过）：

- `alertEventServiceAggregatesSamePositionKeyAndSeparatesDifferentPositionKeys`：`Expected size: 1 but was: 0`，耗时 88.69 秒。
- `unownedPositionsSharingPlanPersistSeparateEventsByIdentity`：`Expected size: 2 but was: 1`，耗时 44.44 秒。

**根因（已核实，是测试在共享上下文下不够健壮，不是产品缺陷）**：三个用例都用共享的种子用户。全量里先跑的 `AlertChannelConfigEncryptionApiTest`、`AlertChannelKindApiTest`、`AlertChannelCryptoTest`、`RateAndFeishuTest` 给种子用户留下了已启用的飞书 Webhook 渠道，`AlertEventService.publish` 会经 `AlertDispatcher` 向它分发（最多 5 次重试、退避最长 9 秒），于是每次 `publish` 要 9–29 秒。聚合用例按「查询时刻回看 60 秒」取近期事件，三次 `publish` 共 88 秒后第一行已落在窗口之外；共享计划用例里，测试线程发布第一个持仓的事件期间，同一单例 `PositionRiskMonitor` 被后台调度线程并发调用，第二个持仓的去重键被后台线程占用，其发布事务尚未提交时用例就查询了。聚焦运行时种子用户没有渠道，`publish` 立即返回 `INBOX_ONLY`，所以全过。

**修复（只改这一个测试文件，发回原实施者）**：三个用例改为各自经 `/api/v1/auth/register` 注册全新用户（没有任何渠道与规则，发布立即 `INBOX_ONLY`，不再依赖别的测试留下什么）；聚合用例在第一次 `publish` 之前取时间基准、回看 5 秒；共享计划用例对「恰好 2 条」做最多 5 秒的有上限等待，第二次 `monitor.monitor()` 后在 1 秒窗口内确认行数与聚合计数不再增长。生产代码未改。

**修复后的验证**：原实施者跑聚焦 59 与干扰条件组合运行 24，均通过；主会话按最终字节复跑：聚焦 75、相邻 200、变异 ②（仍被 18 个用例抓住）、恢复后 75、干扰条件组合运行 24（持久化类 1.9 秒），全部通过；随后重跑 Java 全量：1279 个全部通过，一次全绿。

两位实施者各自在委派范围内跑过聚焦与相邻（A：16 与 57；B：59 与 39，并自跑了变异 ② 后恢复重跑 59）；主会话没有沿用其结论，上表全部为主会话自己的运行。

## 真实链路证据（S8，隔离 PAPER 栈）

编排脚本 `r19-1-main-s8-run.sh`，探测与断言 `r19-1-main-s8-probe.sh`，两份运行日志 `r19-1-main-s8-run-attempt-{1,2}.txt`。

### 被测栈（`r19-1-main-stack-build.txt`、`r19-1-main-stack-switch.txt`）

- 第 19 轮 jar 在仓库外副本 `/root/.cache/pir-acceptance/r19/jarbuild` 构建（660 个源码文件与仓库一致；`mvn -o -B -pl tradepulse-bootstrap -Dmaven.test.skip=true package`，BUILD SUCCESS），产物 `tradepulse-bootstrap-r19.jar`，SHA-256 `90ac1f3f94157e295be795a8bc68479b7c3bba9371ccd888f270c94701443815`。jar 内 `PositionRepository.class` / `PositionTagReconciler.class` / `PositionRiskMonitor.class` 含三个新符号，66 个迁移与仓库一致，没有高于 V66 的迁移。构建时三份主源码字节的 SHA-256 为 `58f35ef8…` / `816c1216…` / `83d13963…`，与提交内容一致（之后只改过测试文件与文档，主源码未再变动）。
- 本轮未改 Python，`r18-runner` / `r18-engine` 保持运行；只把 Java 临时单元从 `r18-java`（jar `ccac4a2f…`）换成 `r19-java`（MainPID 1311409，08:30:42Z 启动，15 秒后健康检查 UP）。Flyway 校验 66 个迁移、库版本 66、未执行任何迁移。五个常驻服务（`tradepulse-bootstrap` 等）的 pid 与启动时间在切换、重启前后完全一致；仓库内常驻 jar 未被触碰。

### 种子数据（`r19-1-main-s8-baseline.txt`、`r19-1-main-s8-seed.txt`、`r19-1-main-s8-seed-verify.txt`）

隔离库接手时 105 行持仓、105 行标签、285 份计划。基线 11 项断言全过后，单事务写入：

- **F-17**：唯一的有归属持仓 107（账户 297、标的 `BINANCE:SPOT:PIR7MDL3USDT`、资金桶 327、归属交易 333）的标签 107 由 `SATELLITE / SCALP / 5 / 空` 改成 `CORE / POSITION / 500 / 5.0000`。
- **F-21**：110 行惰性持仓（数量 0、无归属、无标签、专用标的）之后插入 T2（id 711，第 217 行，归属交易 333，预置错标，标签 id 145）与 T3（id 712，第 218 行，归属交易 333，未打标）。交易 333 的本交易 `EXECUTED` 计划 236：`SCALP`、风险预算 `5.0`、`riskPct` `0.5`。
- **F-20**：升级前遗留的 PAPER 账户 204（已有无归属持仓 61 与无归属计划 161，止损 93）下，补一根已收盘 1h K 线作标记价（收盘 100），新建一个策略及其资金桶 351（资金桶有 `(account_id, strategy_id)` 唯一约束）、一份无归属 `EXECUTED` 计划 289（落在既有资金桶 241，止损 150、止盈 1000）、两行数量为 1 的无归属持仓 713（资金桶 241）与 714（资金桶 351）。持仓 713 与 714 都匹配计划 289；既有持仓 61 仍匹配同桶的计划 161（不触发）。
- 写入前先做了回滚试跑（`r19-1-main-s8-seed-dryrun.txt`：整段种子 SQL 执行后回滚，库内无残留）。提交后的 8 项校验全过（`seed-verify`）。

### 对照：第 18 轮构建（`r19-1-main-s8-control.txt`，9 项全过）

种子提交约 3 分钟后，`r18-java` 仍在运行：持仓 107 与 T2 的标签仍是 `CORE / POSITION / 500 / 5.0000`，T3 仍无标签；账户 204 只有 1 条 `SL_TP_TRIGGERED`，键 `sl-tp:204:BINANCE:SPOT:PIRPCJ8QDUSDT:<计划 289>:STOP_LOSS`（不含持仓身份），`aggregated_count = 2`，payload 只保留第一个持仓 713 的 `positionId`。

### 修复：第 19 轮构建（`r19-1-main-s8-fixed.txt`，13 项全过）

切换后 130 秒：持仓 107 的标签为 `107 | SATELLITE | SCALP | 5 | 0.5000 | 2026-12-19 15:35:28.866077+00`——同一行、同 id、同 `created_at`，`risk_pct` 由空补成计划 236 的值。第 217 行 T2 的标签仍是 id 145，值改为 `SATELLITE / SCALP / 5 / 0.5000`；第 218 行 T3 新增恰好一行标签，值相同。账户 204 共 3 条事件：对照那 1 条旧格式键不再增加，另有 `…:<计划 289>:713:STOP_LOSS`（`n=1`，payload `positionId` 713）与 `…:<计划 289>:714:STOP_LOSS`（`n=1`，payload `positionId` 714）。

### 静默窗口内重启（`r19-1-main-stack-restart.txt`、`r19-1-main-s8-aggregated.txt`、`r19-1-main-stack-verify.txt`）

首次发布后约 2 分钟重启 `r19-java`（08:33:09Z，新 MainPID 1315074）。重启 80 秒后：713 与 714 两行各 `n=2`，账户 204 仍是 3 条事件——进程内去重随重启清空后，同一把键再次发布，`AlertEventService` 按原语义只累加、不新增行，也没有出现重复事件。

### 清理（`r19-1-main-s8-cleanup.txt`，7 项全过）

只删除种子行：库回到 105 行持仓、105 行标签、285 份计划；探测产生的 3 条 `alert_events` 保留作证据；既有持仓 61 / 计划 161 / 资金桶 241 未受影响；持仓 107 的标签保留修复后的值。

### 编排首次中止说明

首次编排在「种子提交后的校验」处中止（`r19-1-main-s8-run-attempt-1.txt`，退出码 11）：其中一条断言把说明文字拼进了「实际值」而误判为 FAIL，种子本身正确。修正断言格式并以只读的 `seed-verify` 续跑（`attempt-2`），对照步骤之前种子已在库中停留约 3 分钟。另有一次预期值修正：事件 payload 的 `interval` 由计划周期推导（`SCALP` → `5m`），不是取计划 input 里的 `interval`。

## 变异结果

| 变异 | 实际改动（单文件、临时） | 命令 | 失败用例 | 恢复 |
|---|---|---|---|---|
| ① 有归属已有标签恢复为直接跳过 | `PositionTagReconciler.java` 第 68 行条件由 `existing != null && position.getTradeTaskId() == null` 改为 `existing != null` | `-Dtest=PositionTagReconcilerTest,PositionTagReconcilePersistenceTest` | `ownedMistaggedTagsAreCorrectedInPlacePerTrade`、`riskPctMismatchIsCorrectedWithoutTouchingOtherFields`、`staleRiskPctIsClearedWhenPlanHasNoRiskPct`、`reconcileTraversesAllCandidatesByKeysetAcrossPages`、真实库 `reconcileCorrectsAndBackfillsBeyondFirstPageWithoutDuplicatingRows`（共 5 个） | 改回；SHA-256 回到 `816c1216…` |
| ③ 分页回退为只处理第一页 | `PositionTagReconciler.java` 第 119 行结束条件由 `< BATCH` 改为 `<= BATCH`（任何一页之后都结束） | 同上 | `reconcileTraversesAllCandidatesByKeysetAcrossPages`、`reconcileStopsAfterFullPageFollowedByEmptyPage`、真实库 `reconcileCorrectsAndBackfillsBeyondFirstPageWithoutDuplicatingRows`（共 3 个） | 改回；SHA-256 回到 `816c1216…` |
| ② 事件键去掉持仓 id | `PositionRiskMonitor.java` 第 614 行返回值去掉 `":" + positionId`（回到第 18 轮旧键） | `-Dtest=PositionRiskMonitorTest,StopTakeProfitAlertEventPersistenceTest,PositionPlanLifecycleApiTest` | 评审指定的 `unownedPositionsSharingPlanPublishSeparateAlertsByPositionId` 与真实库 `unownedPositionsSharingPlanPersistSeparateEventsByIdentity`，另有 16 个含完整键 / 聚合 / 长度断言的用例（共 18 个） | 改回；SHA-256 回到 `83d13963…` |

三项变异的完整 Maven 输出与运行前后源码 SHA-256 都在对应的 `r19-1-main-mutation-*.txt`。变异 ① 与 ③ 跑的是标签对账的测试类（本轮后半段未再改动）；变异 ② 在持久化测试文件补强后按最终测试字节重做了一次（结果相同：18 个失败）。最后一次恢复后 `rg MUTATION tradepulse-bootstrap/src` 0 命中，聚焦复跑 75 项全过。

## 提交与推送

- 仓库：源码与批次文档同一个仓库 `origin`（`features/261213-trend-smc-full-chain`，上游 `origin/features/261213-trend-smc-full-chain`）。
- 开工前拉取：见「开工前拉取」。
- 本轮源码提交：`71eccfeb1f83a073b06ae6f2c8234667994f588c`（父 `d496f722089a896b6a0ed5f96918276685f55a64d`；10 个文件：3 个主源码、7 个测试、2 份契约文档，+1377 / −74；不含 `pir/`）。提交信息：`fix(trade): 标签对账按本交易计划原地重算并键集分页,止损止盈事件键加入持仓id(PIR 2026-12-13-001 r19 实施)`。暂存区里三份主源码的字节与验收、构建 jar 时一致（`58f35ef8…` / `816c1216…` / `83d13963…`）。
- 源码推送命令与结果：`git push origin features/261213-trend-smc-full-chain` → `d496f72..71eccfe`，成功；推送后本地 HEAD、`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 与上游均为 `71eccfeb…`，ahead / behind 0 / 0；未使用强制推送、变基或跳过钩子。推送前再次 `git fetch` 核对远端仍是 `d496f72`。
- 仍未提交的源码文件及归属：无。
- 批次文档：本报告、`state.yaml`、`iterations/019/evidence/` 与第 18 轮实施报告的 4 处更正标注，在源码推送之后单独提交并推送到同一分支（提交信息以 `docs(pir): 第 19 轮实施报告 COMPLETED` 开头，紧随 `71eccfe`），不含源码。

## 相对于提示词的偏离

1. **新建标签时也写 `risk_pct`。** 原对账只补未打标持仓且不写 `risk_pct`；本轮新增与纠正两条路径统一从本交易计划取值（关键决策 4）。这是修复「不得保留他计划写入的值」的直接结果，不是范围扩张。
2. **`cleanupDedupState` 的小幅简化。** 删除了因新不变量（止损止盈键必带 `positionId`）而不可达的无 id 回退分支，属本项直接相关代码。
3. **真实链路的遗留数据用 SQL 构造，并补了一根 1h K 线作标记价。** 原因见关键决策 9；被测的调度器、`AlertEventService` 与数据库都是隔离栈上真实运行的。
4. **未跑 Python 与 Web 用例。** 两处均未改动（`git status` 为空）。
5. **第 18 轮实施报告的过时表述以追加标注的方式更正**（4 处「第 19 轮更正」，原文保留、未改写证据文件），对应 F-17 关闭条件 3。
6. **S8 编排首次中止后以续跑方式完成**，见「编排首次中止说明」。
7. 实施者 B 在委派范围内自行做了一次变异 ② 并恢复；主会话随后独立重做了三项变异，以后者为准。
8. **全量首次运行后补强了一个本轮新建的测试文件**（`StopTakeProfitAlertEventPersistenceTest`：每个用例注册全新用户、有上限的等待），没有改生产代码。因此聚焦、相邻、变异 ② 与恢复后复跑都按最终字节重跑了一遍；变异 ① 与 ③ 只涉及未再改动的标签对账测试类，沿用其首次运行的结果。

## 未解决问题与风险

- **不可判定范围**：`trade_task_id IS NULL` 的升级前旧持仓，标签一律保留；若其标签确有错误，本轮不处理，需要时只能人工核对。
- **每轮的工作量**：对账每次运行都会对每个「有归属且已打标」的持仓做一次计划候选查询（每页 200 行、单事务遍历全部候选）。当前规模下开销很小；持仓行数很大时单次事务会变长，本轮未加每轮页数上限或游标持久化。
- **`PositionPlanService.tagPosition` 仍会在执行计划时直接覆盖标签**（写入的是本交易计划，口径与对账一致），本轮未改。
- **事件键格式的过渡**：升级前已落库的旧格式键不会被新键命中。升级后 5 分钟静默窗口内，同一持仓同一计划若再次触发，会以新键再落一条，之后恢复节流。
- **既有非阻断观察未处理**（评审报告「非阻断观察」，不在本轮必达）：计划消失时该持仓的旧内存键不清理；「一份计划对应一条有效持仓」仍靠业务不变量保证，V66 无唯一约束。
- **证据边界**：S8 只覆盖了第 18 轮构建 → 第 19 轮构建的同库对照与修复，没有重跑第 17 轮的六个场景与第 18 轮的 S7（本轮未改 Python 与持仓归属逻辑）。Java 全量的结果见自验表，出网相关用例按实际运行记录。
- **共享测试库的测试卫生（既有现象，本轮未处理）**：渠道类测试会给种子用户留下已启用的飞书 Webhook 渠道，之后凡是经 `AlertEventService.publish` 发布的用例都要等分发重试，全量因此变慢（31 分钟里有一部分耗在这里）。本轮新建的用例已改为全新用户；既有用例仍用种子用户。
- **隔离验收库的遗留状态**：第 18 轮以乱序方式补装过 V63（本轮切换时 Flyway 校验通过、无失败迁移）；持仓 107 的标签 `risk_pct` 现为 `0.5000`（比原先的空值更准确）；S8 的 3 条告警事件保留在账户 204 名下。

## 建议评审重点

1. `PositionTagReconciler.reconcile()` 的逐行规则与不可判定边界（第 65–112 行），特别是「无本交易计划时不改写」与「字段不一致才写」。
2. `findTagReconcileCandidatesAfter` 的 JPQL 与键集循环的结束条件（空页 / 不足一页 / 游标未前进）。
3. `stopTakeProfitEventKey` 的最坏长度核算与「无持仓 id 拒绝发布」的取舍。
4. S8 的 SQL 种子是否足以代表升级前遗留数据；`r19-1-main-s8-control.txt` 与 `r19-1-main-s8-fixed.txt` 的同库前后对照。

## 下一步

等待独立评审（代理 A）复核 R19-1 / R19-2 与 F-17 / F-20 / F-21 的关闭；在此之前不处理 AC-5 至 AC-7，不改 D3「仅本交易」边界与 LIVE 路径。

## 证据索引（`iterations/019/evidence/`）

| 文件 | 内容 |
|---|---|
| `r19-1-main-run-java.sh` | Java 测试取证包装（同一时刻一个 Maven；输出脱敏；头尾记录主源码 SHA-256） |
| `r19-1-main-java-focused.txt` | 主会话聚焦复跑 75 项全过（含 3 个真实 PostgreSQL 的 Spring 类） |
| `r19-1-main-java-adjacent.txt` | 主会话相邻回归 200 项全过 |
| `r19-1-main-java-full-attempt-1.txt` | Java 全量首次运行：新建持久化用例在共享上下文下 2 个失败（根因见上文），其余结果按实际记录 |
| `r19-1-main-java-full.txt` | 修复后主会话 Java 全量重跑（已脱敏） |
| `r19-1-main-persistence-interference.txt` | 修复后「干扰条件组合运行」：四个渠道类测试先给种子用户留下飞书渠道，再跑持久化用例 |
| `r19-1-main-mutation-{1-skip-tagged,3-first-page-only,2-no-position-id}-java.txt` | 三项变异的完整输出与失败用例 |
| `r19-1-main-java-mutation-restored.txt` | 变异恢复后的聚焦复跑 75 项全过 |
| `r19-1-main-candidate-query-explain.txt` | 候选查询的 `EXPLAIN (ANALYZE, BUFFERS)`：隔离库回滚事务垫 2 万行，以及临时库 100 万行两种规模（临时库用完即删） |
| `r19-1-main-stack-build.sh`、`r19-1-main-stack-build.txt` | 仓库外构建第 19 轮 jar、内容校验、常驻 jar 未变 |
| `r19-1-main-stack-switch.sh`、`r19-1-main-stack-switch.txt` | `r18-java` → `r19-java` 切换与校验（Flyway、迁移历史、常驻服务对照） |
| `r19-1-main-stack-restart.txt`、`r19-1-main-stack-verify.txt` | 静默窗口内重启 `r19-java` 与重启后的栈校验 |
| `r19-1-main-s8-probe.sh` | S8 探测与断言（baseline / seed / seed-verify / status / assert-control / assert-fixed / assert-aggregated / cleanup） |
| `r19-1-main-s8-run.sh` | S8 编排脚本 |
| `r19-1-main-s8-run-attempt-{1,2}.txt` | 两次编排的运行日志（首次在种子校验处中止，第二次续跑完成） |
| `r19-1-main-s8-baseline.txt`、`r19-1-main-s8-seed.txt`、`r19-1-main-s8-seed-dryrun.txt`、`r19-1-main-s8-seed-verify.txt` | 基线、种子提交、回滚试跑、种子复核 |
| `r19-1-main-s8-control.txt` | 第 18 轮构建上的对照：三个缺陷原样复现（9 项） |
| `r19-1-main-s8-fixed.txt` | 第 19 轮构建上的修复（13 项） |
| `r19-1-main-s8-aggregated.txt` | 静默窗口内重启后同键只累加（5 项） |
| `r19-1-main-s8-cleanup.txt` | 种子清理与残留核对（7 项） |
