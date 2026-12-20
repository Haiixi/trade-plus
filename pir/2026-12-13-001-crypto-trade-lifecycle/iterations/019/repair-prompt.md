# PIR 2026-12-13-001 第 19 轮修复提示词：纠正有归属持仓错标并隔离多持仓告警事件键

Prompt status: READY
PIR-Task: 2026-12-13-001-crypto-trade-lifecycle
PIR-Iteration: 19
PIR-Required: ["R19-1", "R19-2"]
目标交接状态: `READY_FOR_IMPLEMENTATION / PLANNED`

## 接手与范围

你是本轮的 B（实施者）。第 18 轮独立评审结论为 **CHANGES_REQUESTED**：R18-2（先按归属过滤再 LIMIT 50）和 R18-3（V66 未确认时带归属 PAPER 成交不回退旧四键）已通过；R18-1 仍未关闭，F-17 保留并新增 F-20、F-21。先完整阅读 [第 18 轮评审报告](../018/review-report.md) 与 [实施报告](../018/implementation-report.md)，再开始定位。

- 仓库根为当前工作区 `.`，分支 `features/261213-trend-smc-full-chain`，远端 `origin`。已评审源码基线为 `f256c84436285911973254a17cbe9364830b59bf`（父 `6934ae7f719848273d2c63f54f81662af5c81223`），已在远端的评审文档提交为 `243bbdde4bae34f398428566806ed8a1572fe20f`。开工前按 PIR 2.3.0 核对并快进到远端最新；有额外提交先核对归属与差异，不覆盖他人改动。
- 授权路径仍为 `apps/web/`、`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`。只修改与 R19-1、R19-2 直接相关的源码、测试与契约文档；不重写历史证据，不改旧迁移，不提交构建产物、临时文件或 `pir/` 之外的环境文件。
- D3 裁决不变：**仅本交易**。`trade_task_id` 是有归属 PAPER 的授权边界；无归属旧持仓不猜归属、不借用交易计划。不得回退 R18-2 的作用域先过滤/LIMIT、R18-3 的 schema 确认和 R17 已验收的持仓份额、反向/平仓、详情、停用、人工消歧行为。不改 LIVE、风控阈值或撮合规则，不新增数据库唯一约束。
- 第 18 轮通过的 F-16 核心（仓库按交易过滤、匹配器归属防御、内存键按持仓隔离）和 F-18、F-19 保持；R18-1-b 的“持久告警按持仓隔离”因 F-20 尚未完成，需要本轮补齐。

## 本轮必达结果

### R19-1（F-17、F-21）：有归属持仓的已有错误标签必须按本交易计划重算，对账遍历全部待核对持仓

**现状根因：** [`PositionTagReconciler.java:45-50`](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionTagReconciler.java#L45-L50) 既只取无排序的第一页 200 行，又在读取 `tradeTaskId` 和计算正确计划之前对任何已有标签行直接 `continue`。因此，第 17 轮同桶同方向多交易可能写入到有归属持仓上的错标永远不会改正；第 200 行之后的错标或未打标持仓也可能永远不被处理。不能在报告或设计里把“已有标签不改写”当作边界，[R18-1-c 明确要求不得继续掩盖错误](../018/repair-prompt.md#L32)。

**必达行为：**

1. 对 `trade_task_id != null` 的持仓，不因已有标签行就跳过。通过本交易作用域的唯一候选计划（继续使用 `PositionPlanRepository.findExecutedCandidatesFor` 和 `PositionPlanMatcher.latestFor`，SQL 内先过滤再 LIMIT 50）计算本交易的 `layer`、`period`、`riskAmount`；若标签持久化 `riskPct` 或其他计划派生字段，也从本交易计划重算，不得保留他计划写入的值。无本交易计划时不新写、不借用他计划。
2. 已有标签与计算结果一致：幂等、不更新、不新增。字段不一致：原地更新已有 `PositionTag`，保留其 `id/createdAt`，不新建第二行（`position_id` 唯一）。未打标且能确定本交易计划时按原逻辑新增。仅 `trade_task_id IS NULL` 的旧持仓无法判定归属，保留原标签并在报告明确这一边界，不因本交易修复猜测或回填。
3. 遍历数据库中所有需要核对的持仓，不能用无排序第一页 200 行作为上限。可采用按条件筛选后分页/键集循环（同时覆盖“未打标”和“已打标但有归属”的行）；不得每轮无界加载全部持仓，也不得因更新导致分页漏行/死循环。受影响查询继续走现有索引或等价可说明的执行路径；需要新增索引时只能新增下一版本迁移并写升级顺序。
4. 标签目前的生产写入入口是 `PositionTagReconciler` 与 `PositionPlanService` 按计划执行时写入，未见人工标签入口；不要新增“标签来源计划”列或迁移来回避本轮要求。报告说明可判定范围（有归属）与不可判定范围（NULL 归属旧持仓）。相应删除或更正 [设计文档:443](../../../../docs/superpowers/specs/2026-12-11-paper-margin-short-leverage-design.md#L443)、[API 文档:296](../../../../docs/superpowers/api/2026-12-11-paper-margin-short-leverage-api.md#L296) 及实施报告中的“不改写已有错误标签”表述。

**确定性测试至少覆盖：**

- 同账户/标的/同桶/同方向两笔有归属交易，各自已有上一轮错标、P1/P2 的层/周期/风险金额不同：对账后 T1 被改成本交易计划字段，T2 保持或改正为其本交易计划字段，互不影响；再次对账幂等且标签总行数不变。
- 有归属持仓已有正确标签：不重复写入/不新增；有归属但仅有 NULL 归属候选计划：不改写、不借用；有归属错误标签但不存在任何本交易 `EXECUTED` 计划时，不把未知标签伪改成猜测值。
- 构造超过 200 条持仓，目标在第二页/第 201 行以后（分别覆盖已有错标与未打标）；一轮或连续调度后目标被正确处理，前面的行不丢失、不重复。保留现有同桶两交易与 NULL 不借用测试。
- 若本机可运行 Spring/PG，补一条真实数据库持久化回归（标签更新保留原 id、无新行、多页）；不可运行则如实记录环境原因与已运行的 Mockito/单元证据，不把 skipped/环境错误计为通过。

### R19-2（F-20）：不同持仓的止损止盈告警事件不得被 `AlertEventService` 合并

**现状根因：** [`PositionRiskMonitor.java:410-411`](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionRiskMonitor.java#L410-L411) 的持久事件键只含账户、标的、计划 `publicId`、kind，不含持仓身份；进程内 `DedupKey` 已含 `positionId`。在兼容路径中，同账户/标的/同方向的两个 `trade_task_id=NULL` 持仓（不同资金桶）会匹配同一份 NULL 计划。两者各自调用 `alertEventService.publish`，但 [AlertEventService.java:55-63](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/alert/service/AlertEventService.java#L55-L63) 因 `eventKey` 相同，在静默窗口内只累加第一条事件的 `aggregatedCount`，只保留第一条的 `positionId` 与追溯信息，违反 R18-1-b“不同持仓不得合并”。

**必达行为：**

1. 使止损止盈持久事件键包含稳定持仓身份（如 `positionId`），确保属于不同持仓的告警不会因同计划而合并；同持仓同计划重复触发仍受原有静默窗口节流。不得通过取消/缩短 `AlertEventService` 的去重、每次强行新增同键事件或放宽“同计划不重复风暴”规避。强平/保证金相关键不属本项，不扩大修改。
2. 核算并验证最大长度：原键最坏 139 字符，加分隔符与 `positionId`（数据库 bigint 最多 19 位）为 159，小于 `event_key VARCHAR(160)`；在测试或报告写明实际最坏值，不能截断导致新碰撞。测试夹具若没有真实持仓 id，应显式赋 id 或避免制造不现实的 NULL 身份场景；不能把 `positionId=NULL` 当成多个不同持仓的安全身份。如有必要可在无法区分时拒绝误合并，但正常持久持仓必须有稳定键。
3. 同步更新 [设计文档:444](../../../../docs/superpowers/specs/2026-12-11-paper-margin-short-leverage-design.md#L444) 和 [API 文档:297](../../../../docs/superpowers/api/2026-12-11-paper-margin-short-leverage-api.md#L297) 的事件键格式、长度与“按持仓份额 × 计划隔离”的契约；`AlertEventService` 本身同一事件键仍可节流/聚合，变更的是生产者键。

**确定性测试至少覆盖：**

- 两个 `trade_task_id=NULL`、同账户/标的/方向、不同资金桶/不同 `positionId` 的持仓共享同一 NULL 执行计划并同时触及止损/止盈：生成的事件键不同，经实际 `AlertEventService` 或等价持久化/分发断言得到两条独立事件，各自 payload 的 `positionId` 正确、`aggregatedCount=1`；改回旧键时测试必须失败。
- 同一持仓同一计划连续轮询/重复触发：内存去重仍阻止重复发布；在静默窗口内即使直接经 `AlertEventService` 收相同键两次，也仍按原语义聚合为一条，不出现重复风暴。
- 保留现有同桶双交易独立告警、清键互不影响、关闭/换计划、无归属不借用交易计划与 50 条查询边界测试。事件键最长输入（长账户/标的名、UUID、kind、持仓 id）断言不超过 160；若可运行真实 PG，留一条 `alert_events` 持久化/查询证据，否则如实记录未运行。

## 回归、变异与证据

- **必须保留的回归：** R18-2 的三处先过滤后 LIMIT 与视图/告警/标签测试；R18-3 的 schema 未确认 claim 排除、写前拒写/回滚、重试与旧式兼容测试；R17/R18 的双交易同桶独立、F-16 核心、标签和告警单测。只改本项直接相关代码，运行受影响 Java 单元与可用的 Spring/PG 测试；Python 未改则说明未改，改了就重跑相关聚焦测试。报告写清实际命令、通过/失败/跳过数量与日志，不将 9 个无 Docker 环境错误或 skipped 计为通过。
- **变异检查：** 至少实施、运行并恢复两项：① 有归属已有标签恢复为直接跳过 → 标签错标重算/多页目标用例必须失败；② 事件键去掉 `positionId` → 两个无归属持仓共享计划的独立事件用例必须失败。若增加分页逻辑，再验证第一页上限回退能被 >200 行用例抓住。记录实际变动、命令、失败用例名、恢复后的通过结果，不得只描述。
- **真实证据：** 优先使用已有隔离 PostgreSQL（V66）运行标签持久化与 `AlertEventService` 事件持久化回归；若环境不具备，写明阻塞命令/原因，提供最小真实 SQL 或 Spring 测试证据计划，不虚构结果。无需重跑全部 1260 个 Java/879 个 Python 用例，但所有受影响回归必须实际通过。
- 发现报告/设计文档中与修复口径矛盾的地方一并更正；更新或新增事实以源码、测试、SQL 输出为准。无新 P0/P1 阻断项时完成本轮；若发现范围外阻断，记录复现与影响，不借机扩大改动。

## 交付与报告

1. 从 `f256c84` 核对并快进后实施；先提交并推送授权源码/测试/文档，再核对 `git rev-parse HEAD`、`git status --short`、`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain`。不把 `pir/` 文档混入源码提交。
2. 在 `iterations/019/implementation-report.md` 写结论、实际基线/提交 SHA、变更文件、F-17/F-20/F-21 关闭条件逐项证据、F-17 的 NULL 归属不可判定边界、实际命令与结果、跳过/未运行项、变异记录和剩余风险。证据放 `iterations/019/evidence/`，不要覆盖第 18 轮证据。
3. 所有必达项自验通过并推送后，由 B 更新 `state.yaml` 当前轮：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 19`（保持）、`workspace.current_revision` 为本轮源码 SHA、`artifacts.implementation_report: iterations/019/implementation-report.md`、`next_action` 指向独立 A。只改本轮实施指针/进度，不改 `history`、既有评审结论、`artifacts.review_report` 或下一轮由 A 维护的字段；不要写 `COMPLETED` 之外结论、不伪造评审。
4. 未达成则按实际 `PARTIAL`/`BLOCKED` 记录恢复条件；不派 AC-5 至 AC-7。
