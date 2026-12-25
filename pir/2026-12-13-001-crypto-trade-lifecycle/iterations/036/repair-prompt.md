# PIR 2026-12-13-001 第 36 轮派工提示词（R35 评审缺陷返修 + 回归证据）

Prompt status: READY
PIR-Iteration: 36
PIR-Required: ["R36-1", "R36-2", "R36-3", "R36-4"]
接收方：B（实施）
来源：A 第 35 轮独立评审报告 `iterations/035/review-report.md`（结论 **CHANGES_REQUESTED**，执行者评分 78/100，5/7：R35-1 FAIL、R35-2 FAIL、R35-3 PASS、R35-4 PASS；AC-4 仍 FAIL，AC-1/2/3/5/6 PASS，AC-7 UNVERIFIED）。本文件是第 36 轮**缺陷返修**派工（R36-1 F-103、R36-2 F-104、R36-3 F-105）加**回归/证据**（R36-4），不改变 REAL 渠道行为，不新增交易方向约束（F-100 待用户裁决），不做 MACD 策略模板（F-102 留待计划内下一轮），不涉及真实 Testnet/Demo（AC-7 外部前提与授权不变）。

## 一、任务与不可变约束

- 任务 `2026-12-13-001-crypto-trade-lifecycle`，批次 `pir/2026-12-13-001-crypto-trade-lifecycle/`，第 36 轮。分支 `features/261213-trend-smc-full-chain`。开工前 `git pull --ff-only` 取到 A 第 35 轮评审与第 36 轮派工提交；被审源码仍为第 35 轮送审提交 `S=31616888c656fac0b4fedf55336762441eb3c442`（在远端历史中），直接在其上返修；以下行号以 `3161688` 为准（基线对比为 `7e42d13387c5f1dcee4de7f9328c70ee2d6154da`）。
- 只允许在现有分支推进；允许路径以 `state.yaml` 为准：`apps/web/`、`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`。**禁止**改 `iterations/035/` 及更早文档/证据（含 `review-report.md`、`evidence/*`、`implementation-report.md`）、禁止改 `history`、禁止改 `plan.md` 已裁决结论。本轮**原则上无需数据库迁移**（F-104 不应新增迁移；如确需，仅在 V73 之后追加 V74+，不得改已合入迁移）。如需更新规格说明（`docs/superpowers/specs/`），只追加本轮补充口径，不改历史结论。
- **工作区现状（开工前核对，必须保持不触碰、不提交）**：未跟踪用户文件 `docs/issues/2026-12-24-pir-2026-12-13-001-regression-audit.md` 和 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt` 均不得修改、不得删除、不得纳入提交；A 本轮新增的 `iterations/035/evidence/review-035-a-*.txt` 与第 36 轮派工文档属 A 评审材料，不触碰。开工前工作区应除上述未跟踪文件外干净；如有偏差先按规则报告。
- **不要触碰部署克隆** `/root/workspace/projects/trade-pulse-deploy`（用户现场）；本机主栈（8080/8091/5432 及其 worker）与旧隔离栈（18080/18091/55432）不要停、不要改。验证只用你自行拉起的隔离环境（见 §五第 4 条）。
- **禁止**使用或回显真实 Deepcoin 凭据，禁止真实下单、访问真实交易所/测试网、读取真实资金。**测试与回归期间必须零外网访问**；不得把未运行检查写成 PASS。
- D3「仅本交易」约束不放宽；REAL 渠道的准入（`RealExecutionAdmissionService`）、保护单、`ExecutionBucketGate` 锁序与账本 Decimal 口径不变；**本轮不改 REAL 渠道的任何行为**（含每日上限计数、收敛、闸门顺序、反向草稿）。
- 不得降低标准；既有通过断言不得删除/弱化；不得为让测试通过而放宽生产校验。不得把 B 自述当 A 独立证据。
- 本机资源约束：4 vCPU / 16GB，同一时刻最多运行 1 个重型命令（`mvn test` / `mvn verify` / 调用 Maven 的脚本 / `/opt/chrome-testing/chrome-wrapper.sh` / esbuild、vite、npm build、`tsc -b`）；不要用 `MAVEN_OPTS` 或 `-DargLine` 调高堆上限。
- 本轮**明确不做**：交易方向约束（只做多/只做空，F-100 待用户裁决）、`reversalManual` 草稿确认后的额度重算（A 评审 §五建议，不阻断）、MACD 策略模板（F-102）、真实 Testnet/Demo/AC-7、Web 新功能、代码风格重构、非本轮范围的 `docs/issues` 审计文件 §2.2 组合缺口（A 评审 §五已列为后续观察）。

## 二、接手条件与交付步骤

1. **先拉取再动手**：`git pull --ff-only` 取到 A 的评审/派工提交，记录前后 SHA；读 `state.yaml`、`iterations/035/review-report.md`（§四 F-103/F-104/F-105 与 §九）、`iterations/035/implementation-report.md` 与 `iterations/036/repair-prompt.md`。拉取失败/分叉按规则记 `BLOCKED`，不得绕过。
2. 开工前把 `state.yaml` 更新为 `phase: IMPLEMENTING` / `status: IMPLEMENTING` / `iteration: 36`，保留 `workspace.current_revision` 为 `31616888c656fac0b4fedf55336762441eb3c442`（源码完成后再改），写本轮 `next_action`；只改 B 负责的进度字段，不动 A 的约束/历史/AC/plan。
3. 按 §三～§五返修与取证；§六为交接回复必须包含。
4. 全部完成后**先提交并推送本轮源码/测试/文档**，得到源码提交 SHA（S_new）；再在**该提交的独立干净 worktree**（`git status --porcelain` 为空）重跑 §五第 5 条要求的回归并保存原始日志（日志头含 HEAD/预期 S_new/工作树/运行前后 git status/完整命令/起止时间）；随后写 `iterations/036/implementation-report.md`（`COMPLETED` 或如实 `PARTIAL`/`BLOCKED`），更新 `state.yaml`：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 36`、`artifacts.repair_prompt: iterations/036/repair-prompt.md`、`artifacts.implementation_report: iterations/036/implementation-report.md`、`artifacts.review_report: iterations/035/review-report.md`、`workspace.current_revision`: S_new、`current_dirty_files` 如实（应为空）、`next_action` 指向 A 独立复核；**不要**自行往 `history` 加条目；提交并推送报告、证据、state。回复 A「执行完成，等待评审」（或如实 PARTIAL/BLOCKED），不要自动开始下一轮。

## 三、R36-1 F-103（S1，阻断）恢复 B32 权限仓位乘数与订阅 `maxNotional` 的既有运算顺序，收敛只可缩小不可放大

- **缺陷事实（A 评审 F-103）**：基线 `7e42d13` `SignalPlanPoller.java:932-947` 的顺序是「先 `min(periodRisk, riskCap, tradeRiskCap, 订阅 maxNotional 折算风险)`，**最后**乘 `sizeMultiplier`（B32 半仓乘数）」。当前 `3161688`：
  - `SignalPlanPoller.java:1030-1038`：`if (!applyConvergence) planRisk = applyMaxNotionalToRisk(...)`——PAPER 非反向草稿（`applyConvergence=true`，`:812`）**跳过**订阅 `maxNotional` 折算，然后只做 `planRisk = planRisk.multiply(sizeMultiplier)`；
  - `:817-856`：`effectiveMaxNotional = min(layerRemaining, totalRemaining, tradeMaxNotional, subMaxNotional)`（`:1068-1078`）含订阅 `subMaxNotional`；若基础名义超限，则计算 `capRiskPct = effectiveMaxNotional × stopDistance × 100 ÷ (equity × entry)`（`:826-829`），`if (capRiskPct <= build.planRiskPct())` 后直接以 `capRiskPct` 作为新 `planRisk` 调 `computeForPoller`（`:834-854`），**未再乘 `sizeMultiplier`**。
  - **数值反例（A 用 Decimal 按代码公式复算）**：权益 1000、entry=100、stop=98（止损 2%）、SCALP 1%、订阅 `maxNotional=200`、权限 `BOTH_REDUCED`（`sizeMultiplier=0.5`）。基线：`min(1%, 200×2%/1000×100=0.4%)×0.5=0.2%` → 名义 **100.00**；当前：`1%×0.5=0.5%` → 名义 250 > effectiveMax 200 → `capRiskPct=0.4%` → 名义 **200.00**（放大 2 倍；一般式 `min(base×m, min(quota,trade,sub))` 对比基线 `min(base,sub)×m`，`m=0.5` 时可放大 2 倍）。违反 R35-1「沿用既有风控口径、只可缩小、不可放大」与 B32 半仓语义。
- **要求**：
  1. **恢复基线顺序**：订阅 `maxNotional` 折算（`applyMaxNotionalToRisk`）**不得因 `applyConvergence` 跳过**，即始终先按 `min(baseRisk, subscriptionCapRisk)` 得到折算后的风险，再乘 `sizeMultiplier`（0<m<1 时）；然后以 `effectiveMaxNotional = min(layerRemaining, totalRemaining, tradeMaxNotional, subMaxNotional)` 继续收敛。
  2. **收敛结果不得大于基线口径**：最终 `planRisk` 必须 ≤ 「同输入基线风险（先订阅折算再乘 `sizeMultiplier`）」且最终计划名义 ≤ `effectiveMaxNotional` 与各有效上限；`m=1` 时行为与 `3161688` 现有 R35-1 等价（既有 7 个 `SignalPlanPollerQuotaConvergenceTest` 用例保持通过）。不要以放宽现有校验或删除断言的方式修复。
  3. 收敛循环仍需保证最终数量/名义满足上限（见 A 评审 §五建议：`convergenceRejection` 后续校 `after.result().notional() <= effectiveMaxNotional`，不满足时走可操作拒绝；不强制新增字段）。
  4. REAL 渠道与 `reversalManual` 反向草稿行为保持现状（不启用 PAPER 收敛、不加快其他改动）。
  5. **测试（真实 PG + 真实 Python 执行引擎，沿用 `SignalPlanPollerQuotaConvergenceTest` 与 `TradeTaskLegacyPlanOpeningApiTest` r12b2 风格）**：
     - `sizeMultiplier=0.5` + 订阅 `maxNotional=200`（上述数值输入）：断言计划名义为 100（或 ≤ 基线 100），不得出现 200；订单 FILLED，现金/持仓/保证金一致；
     - `sizeMultiplier=0.5` + 层级额度 240（无订阅上限）：断言收敛后名义 ≤ 基线未收敛名义且 ≤ 240；
     - `sizeMultiplier=0.5` + 交易 `maxNotionalPerOrder`；
     - `m=1` 既有 7 用例不回归；REAL 渠道不变用例保持通过。
     - **先失败后通过基线证据**：新增用例必须在 `3161688` 基线上先失败并保存日志（如 `r36-baseline-fail-r36-1.txt`）。
  6. 追加更新 `docs/superpowers/specs/` 对应口径：`2026-12-09-trend-smc-signal-risk-design.md` §18（A 评审指出 §18 把错误顺序写成了口径，需更正为「订阅 `maxNotional` 先折算、乘 `sizeMultiplier` 后，再按层级/总池/交易/订阅有效上限收敛，只可缩小」；只补充修订本轮口径，不改历史结论）。

## 四、R36-2 F-104（S1，阻断）反向草稿标记限定为 DRAFT 等待确认且仅 PAPER 生效，REAL 每日上限计数恢复基线

- **缺陷事实（A 评审 F-104）**：
  - `SignalPlanPoller.java:893-898` 在 `if (reversalManual)` 中无条件 `plan.setReversalPendingConfirmation(true)`（不分 PAPER/REAL）；全主代码仅此 1 处赋值，无任何清除路径：`PositionPlan.java:199-202` `moveTo` 仅改 status；`PositionPlanService` 的 approve/reject/execute 与 `SignalPlanPoller:1395-1407` 的 DRAFT 过期、`PositionPlanReconciler` 的 EXPIRED/REJECTED/APPROVED 回退均不清标记。
  - 每日计数 `SignalPlanPoller.java:455-471` → `PositionPlanRepository.java:59-64` `countBySubscriptionIdAndCreatedAtBetweenAndReversalPendingConfirmationFalse` 只按 `reversal_pending_confirmation=false` 统计，**不限定 `status='DRAFT'`**。
  - 后果 A（PAPER）：反向草稿被人工确认执行（APPROVED/EXECUTED）、拒绝（REJECTED）或过期（EXPIRED）后标记仍 true，永远不占 B23 3/3 上限；MANUAL 可反复「反向草稿→确认开仓→再反向」绕过每日 3 条开仓上限（AUTO 下确认后的开仓也长期不计数），违背派工「只排除因反向信号已平旧仓、等待人工确认开新仓而**停在 DRAFT** 的等待确认计划」。
  - 后果 B（REAL）：`SignalPlanPoller.java:372-380` 的 REAL 反向平仓后同样走 `createPlanForSignal` → `:893-898` 打标并排除每日计数；基线 `7e42d13` `dailySignalCapRejection` 统计全部计划（含反向草稿）；当前 REAL 每日上限被放宽，违反「本轮不改 REAL 渠道行为」及 R35-2 要求 4「REAL 渠道回归不变」。
- **要求**：
  1. **计数口径**：只排除「`reversal_pending_confirmation = TRUE` **且** `status = DRAFT`」的 PAPER 反向等待确认草稿。实现可二选一或并用：把仓储查询改为只统计「普通计划 + 非 DRAFT 的反向草稿」（例如 `countBySubscriptionIdAndCreatedAtBetween` 中排除 `flag=true && status=DRAFT` 的子集，或 `NOT (reversal_pending_confirmation = true AND status = 'DRAFT')`；须在真实 PG 正确执行且不依赖 `execution_note` 文案），并在任何离开 DRAFT 的状态迁移（approve/reject/EXPIRED/回退等）时清除标记（或查询按状态兜底，二者至少其一保证正确；两处一致不矛盾）。不得删 `reversal_pending_confirmation` 字段或 V73 迁移（历史兼容）。
  2. **REAL 渠道恢复基线**：仅 PAPER 反向草稿允许打标/排除每日计数；REAL 反向草稿不置标记（或查询限定仅 PAPER），继续计入每日上限。REAL 闸门顺序（每日上限/准入在前、反向平仓在后，`:372-380`）与其他行为不变。
  3. PAPER 既有主路径不变：权限闸门/结构化/冷却（`:298-320`）→ `closeOppositeLong`（`:324-333`，`REVERSAL_CLOSE_FAILED` 既有行为不变）→ `dailySignalCapRejection`（`:334-339`）→ 建计划；被上限拒绝的开仓仍记 `PLAN_REJECTED` 影子 `DAILY_SIGNAL_LIMIT`；3 条仍在 DRAFT 的等待确认草稿不计入；AUTO/MANUAL 两种执行模式。
  4. **测试（真实 PG，`SignalPlanPollerDailyCapReversalTest` 风格）**：
     - 反向草稿 `approve`+`execute`（AUTO 与 MANUAL）后重新计入每日上限（同日第 4 个开仓被 `DAILY_SIGNAL_LIMIT` 拒绝）；
     - 反向草稿 `reject` 后重新计入；DRAFT 过期（EXPIRED）后重新计入；
     - 仍在 DRAFT 的等待确认草稿不计入（既有用例保持通过）；
     - REAL 反向草稿继续计入每日上限（对照基线行为，同日第 4 个开仓仍被每日上限拦截）；REAL 闸门顺序既有用例保持通过；
     - D3 仅平本交易、`REVERSAL_CLOSE_FAILED` 既有行为不回归；
     - **先失败后通过基线证据**：新增用例在 `3161688` 基线上先失败并保存日志（如 `r36-baseline-fail-r36-2.txt`）。
  5. 追加更新 `docs/superpowers/specs/` 的 B23 每日上限说明（仅补充：只排除仍停在 DRAFT 的 PAPER 反向等待确认草稿，离开 DRAFT 后重新计入；REAL 不计入排除）。

## 五、R36-3 F-105（S2，阻断）统一计划侧与自动执行侧的 `maxNotionalPerOrder` 生效来源

- **缺陷事实（A 评审 F-105）**：
  - 计划侧 `SignalPlanPoller.java:1023` 读 `tradeTask.getMaxNotionalPerOrder()` 并并入 `effectiveMaxNotional`（`:1070-1073`）。
  - 自动执行侧 `PositionPlanService.java:895-916` 用 `ExecutionModeService.resolve(account.getId(), plan.getStrategyId(), plan.getInstrumentId())` 的 `mode.getMaxNotionalPerOrder()` 做 `AUTO_LIMITED` 检查，超限抛「超出 AUTO_LIMITED 单笔名义上限 …」。
  - `ExecutionMode` 键为「账户 × 策略 × 标的」不含周期（`ExecutionMode.java:17,47-48`；`V35__execution_modes.sql` 唯一索引）；`TradeTaskService` enable/sync 把任务上限 upsert 到该共享行；`ExecutionModeService.upsert`（`:106-112`）在参数 null/blank 时**不清除旧值**；`/api/v1/execution-modes` PUT（`ExecutionModeController.java:71-80`）可独立设置该行。
  - 触发：同账户同策略同标的不同周期两交易（5m/15m）分别设不同 `maxNotionalPerOrder`，后开启/编辑者覆盖共享行；或经 execution-modes API 设置/清空上限。计划可能按 task 值收敛到 500 而执行按共享行值 200 拒绝（F-98 仍复现、计划 DRAFT 零成交），或 task 200/行值 500 时计划过度收敛。
- **要求**：
  1. **统一权威来源**：计划阶段收敛使用的 `maxNotionalPerOrder` 必须与自动执行期实际检查的有效上限一致。建议：计划侧通过 `ExecutionModeService.resolve(accountId, strategyId, instrumentId)` 解析与执行相同的生效模式行，取其 `maxNotionalPerOrder` 与 `tradeTask.getMaxNotionalPerOrder()` 的较小者（任一为空取另一；均空则不限；注意 `resolve` 的账户→策略→标的回退）。须保证计划收敛后的名义 ≤ 执行期实际检查上限，且不放宽既有约束、不改变 REAL 渠道行为与其他风控口径。
  2. **清除语义**：`ExecutionModeService.upsert` 应支持显式清空旧的 `maxNotionalPerOrder`（区分「未提供」与「显式 null/空串清空」，按现有 API 契约谨慎实现；若 `ExecutionModeController` 已有「显式 null 清空」意图需覆盖，若契约是「null 不清除」则在报告中如实说明并按 `resolve` 取较小者兜底——但计划与执行必须一致）。不要以隐藏字段/文案绕行。
  3. 不改变 `tradeTask.maxNotionalPerOrder` 本身的持久化语义与既有单任务行为；不删除/弱化 `PositionPlanService` 的 AUTO_LIMITED 检查或现有断言；`maxAutoOrdersPerDay` 每日笔数语义不变。
  4. **测试（真实 PG + Python 执行引擎）**：
     - 同账户同策略同标的的 5m 与 15m 两交易分别设 `maxNotionalPerOrder=200` 与 `500`，按两种开启顺序：两边计划收敛上限均等于其实际生效上限（≤ 执行检查上限），自动执行 FILLED/不因 AUTO_LIMITED 拒绝（或按共享行语义一致收敛，不出现「计划按 500 被 200 拒绝」）；
     - 经 `/api/v1/execution-modes` PUT 单独设置上限（如改小）后，计划阶段跟随生效上限收敛并 FILLED（或给出与执行一致的拒绝）；
     - 任务上限修改/清空组合：清空后若有共享行残留值，计划与执行取同一口径；不得出现旧值残留导致计划/执行不一致；
     - 既有单任务 `maxNotionalPerOrder=200` 用例、`SignalPlanPollerQuotaConvergenceTest` 其余用例与 `PositionPlanService` 现有 AUTO_LIMITED 断言保持通过；
     - **先失败后通过基线证据**：新增用例在 `3161688` 基线上先失败（至少复现计划/执行不一致）并保存日志（如 `r36-baseline-fail-r36-3.txt`）。
  5. 如涉及规格说明，仅追加本轮口径（plan/exec 同源），不改历史结论。

## 六、R36-4 回归、干净树证据与报告

1. **先失败后通过基线**：第 36 轮新增测试用例（R36-1/R36-2/R36-3）必须在未修改基线 `3161688` 的独立 worktree 上运行并保存失败原始日志（业务断言失败，不得是编译/环境失败），再在 S_new 干净树跑通；日志头含 HEAD=3161688 / 预期 S_new / 前后 porcelain / 完整命令 / 起止时间。
2. **涉及测试**：第 36 轮改动直接覆盖 `SignalPlanPollerQuotaConvergenceTest`、`SignalPlanPollerDailyCapReversalTest` 与新增用例；并确认 `SignalPlanPollerTest`、`PositionPlanService*`、`TradeTask*`、`OrderRiskEvaluator*`、`ExecutionMode*` 定向回归无回归（不得因 `upsert` 清空语义改动破坏既有 `ExecutionMode*` 测试）。
3. **干净树全量回归（S_new 独立干净 worktree）**：Java 定向 + Java 全量（上一轮基线 1628/0/0/0）、新 PG 迁移 V1..V73（73/73、66 表，V74 如新增也须通过）、R34 定向带 PG（21 passed）、Python 全量（上一轮 1519 passed/14 skipped）、web 测试（471/470/0/1）与 `tsc -b` EXIT=0；若改动仅后端（预计），web 可沿用只读核对并如实说明；重型命令串行执行。
4. **E2E 回归**：本轮不要求重跑完整 R35-4 E2E 隔离栈，但如改动了 `scripts/e2e/macd_eth_paper_cross_check.py` 则须重跑并保存证据；否则在报告说明沿用第 35 轮 R35-4 证据且本轮的 `3161688` 后改动仅影响 F-103/F-104/F-105 所指路径，并给出 6 个固定断言相关单测的回归。不得将第 35 轮结果冒充第 36 轮新证据。
5. **零外网**：测试与回归期间零外网访问；如启动隔离栈按第 35 轮方式做连接采样（non-loopback 必须为 0）；未启动则在报告如实说明。
6. **报告 `iterations/036/implementation-report.md`**：顶部 `PIR-Iteration: 36`、状态（COMPLETED/PARTIAL/BLOCKED）、执行者 B、派工提示词路径与来源（`iterations/035/review-report.md`）；Git 拉取前后 SHA、源码/报告提交 SHA、远端核对、工作区剩余改动；开工/结束时间（带时区）与有效工作分钟、预估 vs 实际偏差；修改文件（含路径、SHA-256）；**R36-1/R36-2/R36-3 对应 F-103/F-104/F-105 的 PASS/FAIL、修改位置、关闭条件、测试与关键断言行**；R36-4 回归结果；先失败后通过证据；未运行项与原因；限制/未验证项（真实 Testnet/Demo、真实凭据/网络、AC-7 仍 UNVERIFIED、整体 5/7）；后台任务与子代理台账（`COMPLETED` 时 `PIR-Inflight: []`）；「是否触及真实凭据 / 真实交易所或测试网 / 其它外网」逐项如实。**PIR-Checks** 逐条列 R36-1..R36-4 PASS/FAIL 及关键断言/命令；**PIR-Evidence** 逐项对应；不得用第 35 轮结果充数。
7. 时间预估（A 基线）：约 **180 分钟（120–270 分钟）** 有效工作。依据：R36-1 顺序恢复+数值/层级/交易组合测试约 45–70；R36-2 计数/状态清理+生命周期测试约 40–70；R36-3 来源统一+多周期/API/清空测试约 40–70；R36-4 基线失败取证、干净树回归与证据约 40–70。若开工复核需修正上界，写明依据；上界超过 A 上界 2 倍（540 分钟）先向用户说明并保存检查点。
8. 后台任务与子代理按 PIR 规则登记、对账，交接前全部回收/停止；等待评审时不得私自继续下一轮。
9. 清理：只提交本轮源码/测试/文档与批次报告/证据/state；不提交未跟踪用户文件 `docs/issues/2026-12-24-pir-2026-12-13-001-regression-audit.md` 与 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`；不使用 `git add -A`，暂存后核对 `git diff --cached --name-only`；回收你创建的隔离容器/进程/worktree。

## 七、交接回复必须包含

拉取前/后 SHA、源码与报告提交 SHA、远端核对；开工/结束时间与有效工作分钟；实际修改文件；每条 `R36-1..R36-4` 的 PASS/FAIL 与命令、原始日志路径、关键断言行；F-103/F-104/F-105 的修正与测试（含先失败后通过基线）；干净树回归计数与证据；E2E 是否重跑及理由；未运行项与原因；已知限制/未验证项（真实 Testnet/Demo、真实凭据/网络、AC-7 仍 UNVERIFIED、整体 5/7）；**是否触及真实凭据 / 真实交易所或测试网 / 其它外网三类分别如实回答**；工作区剩余改动（仅未跟踪用户文件）；只完成部分则 `PARTIAL`/`BLOCKED` 如实，不写 COMPLETED。
