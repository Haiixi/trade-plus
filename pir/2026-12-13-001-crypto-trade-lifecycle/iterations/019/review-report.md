# 第 19 轮独立评审报告：标签原地纠正、全量键集分页与告警持仓隔离

- 任务：`2026-12-13-001-crypto-trade-lifecycle`
- 分支：`features/261213-trend-smc-full-chain`
- 送审源码：`71eccfeb1f83a073b06ae6f2c8234667994f588c`（父提交 `d496f722089a896b6a0ed5f96918276685f55a64d`）
- 评审时间：2026-12-20 17:56–18:17 CST
- **结论：ROUND_ACCEPTED。R19-1（F-17、F-21）与 R19-2（F-20）全部通过；AC-4 首次 PASS，P0（AC-1 至 AC-4）全部通过。本轮无阻断项。整体任务尚未结案，AC-5 至 AC-7 仍待 P1 派工。**
- PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"PASS","AC-5":"UNVERIFIED","AC-6":"UNVERIFIED","AC-7":"UNVERIFIED"}
- 本轮执行者评分：**97/100**（从 100 逐笔扣分：原始风险设计/API 文档仍保留旧事件键与旧去重口径 −2；实施报告文件计数与提交清单不一致 −1）。

## 一、结论与进度

| 项 | 结果 | 依据 |
|---|---|---|
| R19-1 / F-17、F-21 / AC-4 | **PASS** | `PositionTagReconciler.reconcile()` 对已有标签的有归属持仓不再跳过，按本交易候选计划重算 `layer` / `period` / `risk_amount` / `risk_pct`；错标原地更新保留同一行 `id` 与 `created_at`；候选按主键键集每页 200 行遍历，不再截断在首批 200 行 |
| R19-2 / F-20 / AC-4 | **PASS** | 持久事件键改为 `sl-tp:<accountId>:<instrumentId>:<planPublicId>:<positionId>:<kind>`；两个无归属持仓共享同一 NULL 归属计划时分别落事件、payload 的 `positionId` 各自正确；同持仓同计划仍节流；无持仓 id 时拒绝发布；最坏长度 159 ≤ 160 |
| R18-2 回归 | PASS（保持） | 三处调用仍统一经 `PositionPlanRepository.findExecutedCandidatesFor` 先按交易归属过滤再 LIMIT 50；本轮未改动该查询 |
| R18-3 回归 | PASS（保持） | 本轮未改动 V66、Python 执行引擎和迁移路径；B 的迁移/写路径证据未被本轮修改破坏 |
| AC-1、AC-2、AC-3 | PASS（保持） | 本轮聚焦单元与 B 的相邻/全量证据未发现基础链路回归 |
| AC-5 至 AC-7 | UNVERIFIED | 实盘准入、对账及测试网成交尚未派工；按 P1 门禁需全部 P0 通过后另行立项 |
| 本轮执行者评分 | **97/100** | 见逐笔扣分；扣分均为非阻断文档/报告问题 |

- 整体验收进度：AC-1 至 AC-4 PASS，AC-5 至 AC-7 未验证，**4/7 = 57.1%**；P0 为 **4/4 = 100%**。
- 本轮目标进度：**2/2 = 100%**（R19-1、R19-2 通过）。本轮是缺陷修复轮，不计为计划内增量交付。
- 本轮关闭：F-17、F-20、F-21；当前开放 P1/P0 发现：无。
- **状态解释：** `ROUND_ACCEPTED` 只表示第 19 轮修复目标全部通过。由于 AC-5 至 AC-7 仍是 P1 且未派工，不能写 `APPROVED`；批次等待用户确定实盘首发范围后再规划 P1。

## 二、送审核验与评审方法

1. **基线与推送一致。** A 评审前快进并核对 `origin/features/261213-trend-smc-full-chain`：本地与远端 HEAD 均为 `a2ea232a0d5a18e439c52be4da101d983b889dcb`，等于送审文档提交；其父为源码提交 `71eccfe`。`d496f72..71eccfe` 共 **10 个文件、+1377/−74**：3 个主源码、5 个测试、2 份契约文档，均在授权路径内；未混入 `pir/` 或未授权文件。
2. **材料齐全。** `state.yaml`、活动提示词 `iterations/019/repair-prompt.md`、实施报告 `iterations/019/implementation-report.md`、源码证据和提交记录可读；B 已如实披露 Java 全量首次 1279 中 2 个本轮新测试健壮性失败及修复后重跑 1279 全绿，未将首次失败写成一次通过。
3. **独立静态复核。** A 逐行复核 `PositionTagReconciler.reconcile()`（49–126 行）、`PositionRiskMonitor.publishStopTakeProfit`/`stopTakeProfitEventKey`（380–423、608–615 行）、`PositionRepository.findTagReconcileCandidatesAfter` 及本轮新增用例；核对两个原始未修复缺陷的调用链确实被闭合，而不是只补断言。
4. **独立实跑。** A 复跑 `PositionRiskMonitorTest`（47 个）和 `PositionTagReconcilerTest`（15 个）：**62 passed，Failures 0，Errors 0，Skipped 0，BUILD SUCCESS**（[日志](evidence/review-r19-java-unit.txt)）。这是本轮可独立执行的纯单元子集，未修改任何源码。
5. **实施方证据核对。** B 报告 Java 全量最终 **1279 passed / 0 failures / 0 errors / 0 skipped**；聚焦 75、相邻 200、变异恢复后 75、组合干扰 24 均通过；三个变异分别被 5/18/3 个失败用例抓住并在恢复后核对主源码 SHA-256。真实 PostgreSQL/Spring 用例、三份变异和隔离 PAPER 栈 S8 的运行结果属于 B 自验，A 只核对源码与日志一致性，不冒充独立实跑。
6. **验证限制。** 本机无 Docker/可用 PostgreSQL，A 未独立重跑真实 PostgreSQL/Spring 集成与隔离栈 S8；A 的独立通过结论基于源码确定性逻辑、62 个可执行单测和 B 的完整落盘日志。该限制保留为最终合并前的外部环境复验边界，不阻止本轮 ROUND_ACCEPTED。

## 三、必达项逐项复核

### R19-1 / F-17：已有错标的交易持仓被原地纠正

- `PositionTagReconciler.reconcile()` 现在只对 `existing != null && tradeTaskId == null` 的无归属旧标签跳过；`trade_task_id` 非空的持仓即使已有标签，也先经 `PositionPlanRepository.findExecutedCandidatesFor(..., tradeTaskId)` 过滤再按方向和桶匹配本交易计划。
- 本交易无可匹配 `EXECUTED` 计划时 `continue`，不新写、不改写、不借用其他交易；仅有标签字段不一致时修改原 `PositionTag` 并 `save`，`position_tags.position_id` 唯一约束保证没有第二次插入，原行 id 与 `created_at` 保留；一致时不写入。
- 用例覆盖 `ownedMistaggedTagsAreCorrectedInPlacePerTrade`、`ownedPositionWithCorrectTagDoesNotCallSettersOrSave`、`riskPctMismatchIsCorrectedWithoutTouchingOtherFields`、`staleRiskPctIsClearedWhenPlanHasNoRiskPct`、`decimalScaleOnlyDifferenceIsNotTreatedAsMismatch`；B 的 S8 把持仓 107 故意改错，在第 18 轮 jar 上不动、切到第 19 轮 jar 后恢复为 `SATELLITE / SCALP / 5 / 0.5000` 且仍是原 id/created_at 的行。
- **结论：PASS。** 上一轮“永久保留错标”的缺陷已闭合。

### R19-1 / F-21：候选不再截断于第一页 200 行

- `PositionRepository.findTagReconcileCandidatesAfter(lastId, PageRequest.of(0, BATCH))` 按 `id` 键集过滤 `trade_task_id IS NOT NULL OR NOT EXISTS tag`，`ORDER BY id`；`reconcile()` 维护 `lastId = 本页最后一个 id`，满页继续、空页或不足页结束；游标不前进时防死循环。
- 测试 `reconcileTraversesAllCandidatesByKeysetAcrossPages`、`reconcileStopsAfterFullPageFollowedByEmptyPage` 覆盖 230 行跨页且目标位于第 201/202 行；B 的 S8 在 110 行惰性持仓之后放置第 217 行（错标）与第 218 行（未打标），验证第 19 轮分别纠正和补写。
- **结论：PASS。** `PageRequest(0, 200)` 单页遗漏已闭合。

### R19-2 / F-20：共享计划的不同持仓告警按持仓行隔离

- `PositionRiskMonitor.stopTakeProfitEventKey(...)` 现为 `"sl-tp:" + accountId + ":" + instrumentId + ":" + planPublicId + ":" + positionId + ":" + kind`；调用点在取得非空 `position.getId()` 后传入。`positionId == null` 在任何写入前记录 warn 并返回，不回退成缺少持仓身份的旧键。
- `activeAlerts` 的 `DedupKey` 继续包含 `positionId`，同持仓同计划同类型的反复轮询仍命中同一键；`AlertEventService` 未改。对不同持仓即使计划 publicId 相同，持久 `event_key` 不同，事件不再被合并。
- 最大长度计算：`sl-tp:` 6 + accountId 19 + 分隔符 1 + instrumentId 64 + 1 + planPublicId 36 + 1 + positionId 19 + 1 + `TAKE_PROFIT` 11 = **159**，不超过 `event_key VARCHAR(160)`；用例 `stopTakeProfitEventKeyWorstCaseLengthFitsColumnAndKeepsPositionIdentity` 断言 159，`positionWithoutIdSkipsPublishUntilIdPresent` 覆盖空 id。
- 用例覆盖 `unownedPositionsSharingPlanPublishSeparateAlertsByPositionId`、`samePositionSamePlanRepeatedStopLossPollingPublishesOnce`、`samePositionSamePlanRepeatedTakeProfitPollingPublishesOnce`。B 的 S8 控制组第 18 轮构建只落 1 条聚合 `n=2`，第 19 轮构建落 2 条各 `n=1`，键尾分别为 `:713:STOP_LOSS` 与 `:714:STOP_LOSS`；重启后同键聚合 `n` 从 1 到 2 且仍为两行。
- **结论：PASS。** 不同无归属持仓共享 NULL 计划被合并为一条的缺陷已闭合。

### 回归与范围核对

- R18-2：`findExecutedCandidatesFor` 仍是唯一计划候选入口，先按交易归属过滤再 LIMIT 50；本轮未改查询语义或三处调用方。
- R18-3：本轮无 Python、迁移或缓存确认代码改动；V66 跨进程迁移窗口的验证边界继续沿用第 18 轮结论，本轮无新增回归。
- F-16、F-18、F-19 保持关闭；本轮未发现新的 P0/P1 功能缺陷。

## 四、开放发现、非阻断观察与关闭条件

- **开放 P0/P1 发现：无。** F-17、F-20、F-21 均满足关闭条件，F-16、F-18、F-19 保持关闭。
- **非阻断观察 O-1（P2，文档一致性）：** 原始风险设计/API 仍保留第 19 轮已被替换的旧口径，虽不是本轮承诺修改的主文档，但会误导后续排障：
  - `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md:254,257` 仍写 `sl-tp:{accountId}:{instrumentId}:{kind}`，且第 257 行描述进程内按“账户、标的、scope、类型”成组去重，未包含 `positionId`。
  - `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md:417` 仍写旧三槽事件键，未列 `planPublicId`、`positionId`、`tradeTaskId` 及“同计划多持仓不合并”。
  - 本轮已更新 `2026-12-11-paper-margin-short-leverage-design.md:443-444` 与同名 API 的 `296-302`，与实现一致；建议下次文档同步一并修订上述两份原始文档，不阻断本轮通过。
- **非阻断观察 O-2（P2，报告准确性）：** `iterations/019/implementation-report.md:26,177` 写“3 个主源码、7 个测试、2 份契约文档”，并把“10 个文件”与 3+7+2 并列，实际提交为 10 个文件：3 个主源码、5 个测试、2 份文档。数值矛盾不影响代码、测试或验收结论，但后续报告应统一为实际清单。
- **验证边界（非缺陷）：** 真实 PostgreSQL/Spring、S8、变异测试仍只有 B 自验；A 复核了日志和代码，未独立重跑。合并前如环境可用，建议由第二位独立评审者重跑真实 PostgreSQL/S8 基线，作为最终交付担保。

## 五、证据索引

- 本轮实施：`iterations/019/implementation-report.md`
- 本轮修复提示词：`iterations/019/repair-prompt.md`
- A 独立纯单元测试：`iterations/019/evidence/review-r19-java-unit.txt`（47 + 15 = 62 passed）
- B 测试与 S8/变异原始证据：`iterations/019/evidence/r19-1-main-*.txt`（全量首次/修复后、聚焦/相邻、变异、S8 控制/修复/重启/清理、数据库迁移与构建信息）
- 关键源码：
  - `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionTagReconciler.java:49-126`
  - `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionRiskMonitor.java:380-423,608-615`
  - `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/repo/PositionRepository.java:72`
- 关键文档：`docs/superpowers/specs/2026-12-11-paper-margin-short-leverage-design.md:443-452`、`docs/superpowers/api/2026-12-11-paper-margin-short-leverage-api.md:296-302`

## 六、下一步

1. 本轮评审结论为 **ROUND_ACCEPTED**，历史记录 iteration 19 已完成；不新增修复轮，不生成第 20 轮修复提示词。
2. 批次暂停在 `REVIEWING / BLOCKED`，等待用户明确 AC-5 至 AC-7 的 P1 首发范围：首个实盘交易所及现货/永续选择、对应测试环境、测试授权与测试资产；同时保留 `chart_compute.py` 外部同步的既有待处置问题。
3. 用户选定后，A 按 P1 门禁重新核对已验收基线，生成下一轮计划内实施提示词并切换 `READY_FOR_IMPLEMENTATION / PLANNED`；在用户选择前不将 AC-5 至 AC-7 宣称为已验证。
