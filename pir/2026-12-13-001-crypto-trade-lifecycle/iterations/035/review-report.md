# PIR 2026-12-13-001 第 35 轮独立评审报告

- 评审：A（独立评审）；日期：2026-12-24（Asia/Shanghai）；PIR 版本：2.3.0（旧批次，`pir_check.py` 返回 `{"valid": false, "legacy": true}`，按原协议人工复核）
- 送审实施报告：`iterations/035/implementation-report.md`（B，`COMPLETED`）；B 报告/证据/state 提交 `7c395b328b7e73836f0c3fc6288b8af0fe93e433`，随后 `bf6f3fede41ae8822de2ecf78597b6566cc90354` 仅补记 R1 SHA（当前 HEAD）
- 送审源码：`31616888c656fac0b4fedf55336762441eb3c442`（S_new；提交链 `3db5512` → `c293675` → `a6c384b` → `3161688`，父提交/评审基线 `7e42d13387c5f1dcee4de7f9328c70ee2d6154da`）
- 送审源码范围：`7e42d13..3161688` **14 files changed, +4095 / −73**，全部在 `allowed_paths` 内；`3db5512` 之后三次提交仅改 `scripts/e2e/macd_eth_paper_cross_check.py`（+177/−59）
- 评审前状态：`phase: READY_FOR_REVIEW` / `status: IMPLEMENTING`（A 保存 `REVIEWING / REVIEWING` 后拉取并独立复核）
- 本轮终态：`phase: ITERATING` / `status: CHANGES_REQUESTED`，`iteration: 36`，整体 **5/7（71%）**

## 结论

- **CHANGES_REQUESTED**。R35-1 与 R35-2 的**主路径**已实现并自验：默认配置下 ATR 回退止损的最小信号策略按层级额度/交易单笔上限收敛并 FILLED（`LAYER_CAP 744.67→240.00`、`MAX_NOTIONAL_PER_ORDER 744.67→200.00`）；同日第 3 条开仓计划后反向信号先平本交易多仓、开仓部分记 `DAILY_SIGNAL_LIMIT: 3/3` 影子；R35-3 账户向导与 R35-4 E2E 脚本/证据成立（A 独立复跑 R35 新增 Java 测试 13/13、web 流程测试 6/6，并核对干净树日志与 E2E 264 项断言）。
- 但 A 独立读码与数值复算确认 **3 项新缺陷**：
  1. **F-103 [S1，阻断]** R35-1 破坏了「订阅 `maxNotional` 先折算、B32 权限仓位乘数后应用」的既有口径：PAPER 非反向草稿跳过 `applyMaxNotionalToRisk`，随后把包含订阅上限的 `effectiveMaxNotional` 折算成 `capRiskPct` 直接覆盖 `planRisk` 而未乘 `sizeMultiplier`。半仓权限（`sizeMultiplier=0.5`）且订阅上限生效时，计划名义可相对基线**放大 2 倍**（数值复算：权益 1000、entry 100、stop 98、SCALP 1%、订阅 maxNotional=200、0.5 半仓：基线名义 100，当前 200），违背「只缩小不放大」与既有 B32 口径；测试未覆盖 `sizeMultiplier` 与订阅上限组合。
  2. **F-104 [S1，阻断]** R35-2 `reversal_pending_confirmation` 只在创建草稿时置 `true`，主代码无任何清除逻辑；`countBySubscriptionIdAndCreatedAtBetweenAndReversalPendingConfirmationFalse` 仅按标记排除、不判状态。反向草稿被确认执行（APPROVED/EXECUTED）、拒绝（REJECTED）或过期（EXPIRED）后仍永久排除在 B23 每日上限之外（同日内可反复绕过 3 条上限），违背派工「排除因反向信号已平旧仓、等待人工确认开新仓而**停在 DRAFT** 的计划」；同时 **REAL 渠道**的反向草稿也被 `SignalPlanPoller.java:893-898` 打标并被每日计数排除，REAL 渠道每日上限行为被放宽，违背「本轮不改 REAL 渠道行为」与 R35-2 的 REAL 回归要求。
  3. **F-105 [S2，阻断]** R35-1 计划侧读取 `trade_tasks.maxNotionalPerOrder`（`SignalPlanPoller.java:1023`），而自动执行侧检查的是 `ExecutionModeService.resolve(account, strategy, instrument)` 返回的共享 `execution_modes` 行（`PositionPlanService.java:895,911-916`）。该行键为「账户 × 策略 × 标的」**不含周期**（`ExecutionMode.java:17,47-48`、V35 唯一索引），`upsert` 对 `maxNotionalPerOrder` 不清空旧值（`ExecutionModeService.java:106-112`），且 `/api/v1/execution-modes` PUT 可独立设置（`ExecutionModeController.java:71-80`）。同账户同策略同标的的 5m/15m 两个交易上限不同、或经 execution-modes API 改动时，计划收敛到的上限与执行期实际检查的上限可能不一致，计划仍会被 `超出 AUTO_LIMITED 单笔名义上限` 整单拒绝（F-98 的该组合未真正关闭）。
- 结果：**R35-1 FAIL（F-103、F-105）、R35-2 FAIL（F-104）、R35-3 PASS（F-101 关闭）、R35-4 PASS**，本轮 2/4 PASS（50%）。AC-4 保持 **FAIL**（`PIR-Failures` 归因为 PRODUCT）；AC-1、AC-2、AC-3、AC-5、AC-6 维持 PASS；AC-7 仍 `UNVERIFIED`；整体 **5/7（71%）**。
- `PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"FAIL","AC-5":"PASS","AC-6":"PASS","AC-7":"UNVERIFIED"}`
- `PIR-Inflight: []`
- `PIR-Failures: {"AC-4":"PRODUCT"}`
- 执行者评分：**78 / 100**。扣分：F-103 R35-1 权限半仓乘数/订阅上限顺序回归（−10，基础行为回归，证据：基线 `SignalPlanPoller.java:932-947` 对比当前 `:1030-1038`、`:826-854`、`:1074-1078` 及 A 数值复算）；F-104 R35-2 标记永不清理、计数不判 DRAFT 与 REAL 范围变化（−10，B23 可绕且 REAL 行为改变，证据：`:893-898`、`PositionPlanRepository.java:59-64`、`:199-202` 与 A 读码）；F-105 计划侧/执行侧上限来源不一致（−2，S2 边界组合缺陷，证据：`:1023`、`PositionPlanService.java:895,911-916`、`ExecutionModeService.java:106-112`）；证据/报告细节小瑕疵（−0 计分，见 §五）。保留得分：核心层级收敛与反向平仓顺序实现有效，R35-3/R35-4 交付完整，E2E 264 项与干净树回归日志真实可核对、零外网采样合规。
- 下一步：第 36 轮返修提示词 `iterations/036/repair-prompt.md` 已就绪（R36-1 F-103、R36-2 F-104、R36-3 F-105、R36-4 回归与证据，A 预估约 180 分钟 / 120–270）。F-100（空仓死叉自动开空）仍待用户裁决，F-102 留待计划内下一轮，AC-7 外部前提与授权要求不变；真实执行与保护开关默认关闭，不授权真实使用。

## 一、已检查的任务包与证据

- 任务包 `pir/2026-12-13-001-crypto-trade-lifecycle/`：`state.yaml`（A 评审前 `READY_FOR_REVIEW / IMPLEMENTING`、`iteration: 35`、`current_revision: 3161688...`）、`plan.md`、`iterations/035/repair-prompt.md`（R35-1..R35-4）、`iterations/035/implementation-report.md`（215 行）、`iterations/035/evidence/` 归档（含 `r35-final-*`、`r35-clean-*`、`r35-baseline-fail-*`、`e2e-final/*`、`e2e-run3-failed-bar5/*`、`r35-4-dry-run*`、`r35-dev-*`、`r35-main-verify-new-tests.txt`）与 A 本轮新增的 `review-035-a-*.txt`。
- 提交链核对：`7e42d13`（A 第 34 轮补充评审/第 35 轮派工）→ `3db5512`（14 files +3977/−73，R35 主体）→ `c293675`、`a6c384b`、`3161688`（仅 `scripts/e2e/macd_eth_paper_cross_check.py`，累计 +177/−59）→ `7c395b3`（B 报告/证据/state，50 files +46801/−7）→ `bf6f3fe`（B 仅补记 R1 SHA，1 line）。`git merge-base --is-ancestor 3161688 HEAD` 成功；`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 与本地 HEAD 均为 `bf6f3fede41ae8822de2ecf78597b6566cc90354`；评审前拉取 `git pull --ff-only` 返回 `Already up to date.`。
- 范围与历史保护：源码提交 14 文件全部在 `allowed_paths`（`apps/web/`、`tradepulse-bootstrap/`、`docs/superpowers/specs/`、`scripts/e2e/`），无 `pir/`、无 `plan.md`/`history`/`iterations/034/` 及更早文档改动，无 V72 及更早迁移改动（仅追加 V73）；`iterations/035/evidence` 与报告仅由 B 报告提交写入。工作区未跟踪文件 `docs/issues/2026-12-24-pir-2026-12-13-001-regression-audit.md`（非本轮送审材料，未触碰、未提交）与既有 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`（未触碰）保持未跟踪；`git status --short --untracked-files=all` 与报告一致（除 A 本轮评审文档/证据外无新增源码脏文件）。`git worktree list` 仅主检出；`docker ps` 仅既有 `tradepulse-paper-e2e-pg`（本轮 A 未启动隔离栈/容器）。
- 实施报告与干净树证据独立核对（A 亲自读日志/核对头尾，并复跑关键测试）：
  - `r35-final-00-worktree.txt`、`r35-final-java-targeted.txt`（**527/0/0/0**，含 `SignalPlanPollerDailyCapReversalTest` 6/6、`SignalPlanPollerQuotaConvergenceTest` 7/7）、`r35-final-java-full.txt`（**1628/0/0/0**）、`r35-final-pg-migrate.txt`（**73/73**、66 表、`reversal_pending_confirmation:boolean:NO:false`）、`r35-final-r34-tests-pg.txt`（**21 passed**）、`r35-final-python-full.txt`（**1519 passed / 14 skipped**）、`r35-final-web-tests.txt`（**tests 471 / pass 470 / fail 0 / skipped 1**）、`r35-final-web-tsc.txt`（EXIT=0）、`r35-final-summary.txt`（`SUMMARY targeted=0 java_full=0 r34=0 py_full=0 web_test=0 tsc=0`）：所有日志头 `HEAD=3161688...`、前后 `porcelain=[]`、EXIT=0，计数与报告 §四一致。
  - `r35-baseline-fail-r35-1.txt`：`HEAD=7e42d13`，`Tests run: 7, Failures: 4`（`quotaTooSmall...` 期望无计划实际 DRAFT 计划；其余 3 个期望 EXECUTED 实际 DRAFT）；`r35-baseline-fail-r35-2.txt`：`HEAD=7e42d13`，`Tests run: 6, Failures: 5`（反向平仓单 `Expected size: 1 but was: 0` 等），均为业务断言失败而非编译/环境失败。
  - A 复跑：`mvn -o -B -pl tradepulse-bootstrap -Dtest=SignalPlanPollerQuotaConvergenceTest,SignalPlanPollerDailyCapReversalTest test` → **13 tests, 0 failures**（`evidence/review-035-a-java-r35-tests.txt`）；`node --experimental-strip-types --test tests/accountCreateFlow.test.ts` → **6 pass**（`evidence/review-035-a-web-flow.txt`）。
  - E2E 证据：`evidence/e2e-final/evidence.json` 独立解析：`exitCode=0`、`durationSec=2142.0`、`startedAt=2026-12-24T07:59:29Z`、`finishedAt=2026-12-24T08:35:11Z`、**264 checks 全 ok**、6 组固定断言全 PASS（54/48/24/24/15/24）、`riskResets=9`（均 status=200、killed=false）；`connections-observed.txt`：`samples=1055 loopback_connections=13756 non_loopback_connections=0 peers={}`；`env-up.txt` 容器 `tradepulse-r35-e2e-pg` 端口 55435、Java 18108、runtime 18109（未复用禁端口）；`env-down.txt` 显示进程与容器已回收；时间线合理（S_new 15:58:38 → 隔离 jar 15:58:52 → E2E 15:59:29–16:35:11 → final clean 16:35:59–16:59:23 → 报告 17:17）。B 报告 §四也如实列出 3 次失败试跑（`e2e-run3-failed-bar5` 等）与 RESET 规避既有连亏冷静期的处理。
- 时间核对：A 第 35 轮派工预估约 240 分钟（170–330）；B 开工确认同区间；B 报告开工 2026-12-24T13:20:00+08:00 → 结束 17:17:00+08:00，有效约 237 分钟。Git 时间：首个源码提交 `3db5512` 14:33:11、最终源码 `3161688` 15:58:38、B 报告提交 `7c395b3` 17:17:57；与报告时间顺序自洽，未超上界 330 分钟，无超时预警缺口；时间偏差本身不扣分。
- 评审独立读码范围：`SignalPlanPoller.java`、`PositionPlanService.java`、`PositionPlanRepository.java`、`PositionPlan.java`、`OrderRiskEvaluator.java`、`AllocationCalculator.java`、`PositionSizer.java`、`ExecutionModeService.java`、`ExecutionMode.java`、`ExecutionModeController.java`、`TradeTaskService.java`、`V73__position_plan_reversal_pending.sql`、`scripts/e2e/macd_eth_paper_cross_check.py`、新测试与 web 走查/测试；A 另派 4 个只读 Explore 审查子智能体并行复核（见 §七）。
- 未使用真实凭据/真实交易所或测试网/真实资金；A 未启动隔离栈，未访问任何外部网络（仅本地只读命令与 Maven offline/本地 Testcontainers/本地 node 测试）。

## 二、本轮必达项与批次进度

| 范围（第 35 轮必达项） | 结果 | 证据或未达条件 |
|---|---|---|
| R35-1（F-98）PAPER 计划阶段按有效单笔最大名义收敛 | **FAIL** | 主路径成立：层级/交易上限收敛、FILLED、可追溯字段、可操作拒绝、REAL 不收敛均有测试与 E2E 证据（`r35-final-java-targeted.txt` 7/7、E2E bar#1/3/5）。但 F-103（S1）：`SignalPlanPoller.java:1030-1038` 在 `applyConvergence` 为真时跳过订阅 `maxNotional` 折算并在 `:826-854` 用未乘 `sizeMultiplier` 的 `capRiskPct` 覆盖，0.5 半仓 + 订阅上限 200 时相对基线放大 2 倍（100→200）；F-105（S2）：计划侧读 `tradeTask.maxNotionalPerOrder`（`:1023`）与执行侧 `execution_modes` 共享行（`PositionPlanService.java:895,911-916`）来源不一致，边界组合仍可能被 AUTO_LIMITED 拒绝 |
| R35-2（F-99）反向平仓先于每日上限、草稿结构化排除 | **FAIL** | 主路径成立：PAPER 先 `closeOppositeLong`（`SignalPlanPoller.java:324-333`）再 `dailySignalCapRejection`（`:334-339`）；AUTO/MANUAL 当日 3 计划持多先平仓 FILLED、`PLAN_REJECTED` 影子 `DAILY_SIGNAL_LIMIT`、3 草稿后第 4 开仓可执行、D3 仅平本交易、REAL 闸门顺序不变（`SignalPlanPollerDailyCapReversalTest` 6/6、E2E bar#6）。但 F-104（S1）：标记 `reversal_pending_confirmation` 仅置 true 无清除（`:893-898`；`PositionPlan.java:199-202` 状态迁移不清），计数查询 `PositionPlanRepository.java:63-64` 只按标记排除不判 `DRAFT`——确认/拒绝/过期后长期不占 B23 上限，可绕 3/3；且 REAL 反向草稿同样打标排除，REAL 每日上限行为被放宽，违反「不改 REAL 渠道行为」 |
| R35-3（F-101）自有账户新建向导死路 | **PASS** | `accountCreateFlow.ts:20-56` 纯函数 6 用例、`AccountCreateFlow.test.ts` 6/6（A 亲自复跑 6 pass）、`AccountCreateModal.tsx` 接线与既有未提交行为一致；web 471/470/0/1、`tsc -b` EXIT=0（`r35-final-web-tests.txt`、`r35-final-web-tsc.txt`）。F-101 关闭 |
| R35-4（AC-3/AC-4）MACD 金叉买/死叉卖 × ETH 永续 × PAPER 端到端 | **PASS** | `evidence/e2e-final/evidence.json`：exit 0、264/264 checks ok、6 组固定断言 PASS、6 根 K 线各任务信号/计划/订单/成交/持仓/影子逐项符合、`riskResets=9`、连接采样 non-loopback=0；脚本全部走正式 HTTP API（无 DB/代填信号），参数化与失败退出码已核对；结果不覆盖 F-103（无 permission block）与 F-105（单任务/独立账户）边界组合 |

批次 AC 进度：AC-1 PASS（R35-3 验证向导），AC-2 PASS（历轮回归 + 本轮无指标计算改动），AC-3 PASS（R35-4 E2E 金叉成交/平仓/无重复），**AC-4 FAIL**（F-103/F-104 风控语义回归与上限绕过；F-105 边界仍可能整单拒绝），AC-5 PASS（历轮回归，REAL 开关默认关闭），AC-6 PASS（历轮回归），AC-7 UNVERIFIED（外部前提/授权不变）。整体 **5/7 = 71%**。

旧发现状态：F-98 未关闭（F-103/F-105）；F-99 未关闭（F-104）；F-100 待用户裁决（不在本轮范围，保持开放）；F-101 **关闭**（R35-3 PASS）；F-102 留待计划内下一轮（保持开放）。

## 三、阶段进度与执行质量

| 口径 | 上次（第 34 轮补充/第 35 轮前） | 本次（第 35 轮） | 证据与剩余条件 |
|---|---|---|---|
| 本轮必达项 | R35-1..R35-4 全部待实施 | **2/4 PASS**（R35-3、R35-4） | R35-1 FAIL（F-103/F-105）、R35-2 FAIL（F-104） |
| 批次 AC | 5/7（AC-4 FAIL） | **5/7（AC-4 FAIL）** | AC-4 仍被 R35 回归/边界缺陷阻断 |
| 派工预估 vs 实际 | A 预估约 240 分钟（170–330） | 开工确认 240 分钟；报告有效约 237 分钟 | 未超时；Git 时间顺序自洽 |
| 执行者评分 | 第 34 轮 96 | **78** | 见 §结论扣分明细 |
| 本轮返工/验证 | - | B 自验返工 3 次 E2E 试跑（失败留存），A 独立复跑 Java 13/13、web 6/6 | 原始证据 `e2e-run3-failed-bar5/*`、`r35-baseline-fail-*`、`r35-clean-*`、`r35-final-*` |

## 四、发现的问题

### F-103 [S1] R35-1 破坏 B32 权限仓位乘数与订阅 `maxNotional` 的既有运算顺序，半仓权限下计划名义可放大至基线 2 倍

- **对应 AC / 约束**：AC-4（风控正确动作）；R35-1「沿用既有风控口径」「只可缩小、不可放大」；R35 约束不得放宽既有标准/不得删除既有断言。
- **位置与事实**：
  - 基线 `7e42d13` `SignalPlanPoller.java:932-947`：先按 `min(periodRisk, riskCap, tradeRiskCap)`，再用订阅 `maxNotional` 折算风险并取小，**最后**乘 `sizeMultiplier`（B32 半仓乘数）。
  - 当前 `3161688` `SignalPlanPoller.java:1030-1038`：`applyConvergence=true`（PAPER 非反向草稿）时跳过 `applyMaxNotionalToRisk`，只做 `planRisk *= sizeMultiplier`；随后 `:817-854` 计算 `effectiveMaxNotional = min(layerRemaining, totalRemaining, tradeMaxNotional, subMaxNotional)`（`:1070-1078`），若基础名义 > 上限则把 `effectiveMaxNotional` 折算为 `capRiskPct`（`:826-829`）并直接作为新 `planRisk`（`:834-854`），**未再乘 `sizeMultiplier`**。
- **复现输入与结果（A 用 Decimal 按代码公式复算）**：权益 1000、entry=100、stop=98（止损 2%）、SCALP 风险 1%、杠杆 2/中风险（卫星层额度 240）、订阅 `maxNotional=200`、策略 permission `BOTH_REDUCED`（`sizeMultiplier=0.5`）。
  - 基线：`min(1%, 200×2%/1000×100=0.4%) × 0.5 = 0.2%` → 风险预算 2.0 → 数量 1 → 名义 **100.00**。
  - 当前：基础 `1% × 0.5 = 0.5%` → 名义 250 > effectiveMax 200 → `capRiskPct=0.4%` → 数量 2 → 名义 **200.00**（为基线的 2 倍，半仓乘数被订阅上限吞掉）。
  - 一般式：当前 ≈ `min(base × m, min(quota, trade, sub))`，基线为 `min(base, sub) × m`；当 `m < 1` 且订阅上限成为有效上限时，当前可放大 `1/m` 倍（`m=0.5` 时 2 倍）。
- **触发条件与影响**：PAPER 非反向信号计划，permission 带半仓（`BOTH_REDUCED`/`RANGE_BOUND`，`runtime/python/tradepulse_runtime/analysis/permission_core.py:300-330` 可产生 0.5），且订阅执行配置 `maxNotional` 生效（子额度型交易/被改过金额的共享桶等）或收敛由订阅上限触发。半仓风险约束失效，仓位可超意图放大；属于相对基线的行为回归。
- **测试缺口**：`SignalPlanPollerQuotaConvergenceTest` 7 个用例均未设置 permission/`sizeMultiplier` 与订阅 `execution_json.maxNotional`；`SignalPlanPollerTest` 无相关组合覆盖。
- **修复步骤 / 关闭条件**：
  - 恢复基线顺序：先以 `min(baseRisk, subscription capRisk)` 得到折算后的风险，再乘 `sizeMultiplier`（订阅上限折算不因 `applyConvergence` 跳过）；之后再以 `effectiveMaxNotional = min(layerRemaining, totalRemaining, tradeMaxNotional, subMaxNotional)` 收敛，保证最终计划名义 **≤ 基线同输入名义** 且 **≤ 各有效上限**（含 `sizeMultiplier` 效果）；`m=1` 时与现有 R35-1 行为等价；REAL 不变。
  - 补测试（真实 PG + Python 执行引擎）：`sizeMultiplier=0.5` + 订阅 `maxNotional=200`（断言名义 100 而非 200，且不触发放大）；`sizeMultiplier=0.5` + 层级额度 240（断言收敛后名义 ≤ 基线未收敛名义 ≤ 240）；`sizeMultiplier=0.5` + 交易 `maxNotionalPerOrder`；以及 `m=1` 既有 7 用例不回归。新用例需在 `3161688` 基线上先失败并留存日志。
  - 更新 spec §12/§18 的收敛算法口径（先乘数再收敛不改变订阅上限折算顺序；仅追加补充，不改历史结论）。

### F-104 [S1] R35-2 `reversal_pending_confirmation` 永不清理、计数不判状态，B23 每日上限可被绕过；REAL 反向草稿同样被排除，REAL 行为被改变

- **对应 AC / 约束**：AC-4（风控拒绝/每日上限正确动作）；R35-2「排除停在 DRAFT 的反向草稿」「REAL 渠道回归不变」。
- **位置与事实**：
  - `SignalPlanPoller.java:893-898` 在 `if (reversalManual)` 中无条件 `plan.setReversalPendingConfirmation(true)`（不分 PAPER/REAL）；全主代码检索 `setReversalPendingConfirmation\|reversal_pending_confirmation` 仅此 1 处赋值，无任何清除。
  - 状态迁移不清除：`PositionPlan.java:199-202` `moveTo` 仅改 status；`PositionPlanService.java:184-195`（approve→APPROVED）、`:209-218`（reject→REJECTED）、`:489/:728`（EXECUTED）、`SignalPlanPoller.java:1395-1407`（DRAFT 过期→EXPIRED）、`PositionPlanReconciler.java:61,170-185,201,234`（EXPIRED/REJECTED/APPROVED 回退）均未清标记。
  - 每日计数 `SignalPlanPoller.java:455-471` → `PositionPlanRepository.java:59-64` `countBySubscriptionIdAndCreatedAtBetweenAndReversalPendingConfirmationFalse` 只统计 `reversal_pending_confirmation = false` 的计划，不限定 `status='DRAFT'`。
- **用例与影响**：
  - 用例 A（PAPER，AUTO/MANUAL）：同日反向草稿被人工确认并 EXECUTED（或 REJECTED/EXPIRED）后，标记仍为 true，该已执行/已终结开仓计划永远不占 B23 3/3 上限；MANUAL 下可反复「反向草稿→人工确认开仓→再反向」绕过每日 3 条开仓上限，AUTO 下确认后的开仓也长期不计数。与派工「只排除停在 DRAFT 的等待确认计划」不符。
  - 用例 B（REAL）：LIVE+REAL 交易经 `SignalPlanPoller.java:372-380` 反向平仓后进入 `createPlanForSignal`，`:893-898` 同样打标并排除每日计数；基线 `7e42d13` `dailySignalCapRejection` 统计全部计划（含反向草稿），当前 REAL 每日上限被放宽，违反「本轮不改 REAL 渠道行为」与 R35-2 要求 4「REAL 渠道回归不变」。
- **测试缺口**：`SignalPlanPollerDailyCapReversalTest` 6 用例只测了 3 条仍为 DRAFT 的草稿不计入、REAL 闸门顺序；未测确认/执行/拒绝/过期后重新计入，未测 REAL 反向草稿的每日计数。
- **修复步骤 / 关闭条件**：
  - 计数口径改为只排除「`reversal_pending_confirmation = TRUE` 且 `status = DRAFT`」的等待确认草稿（或在任何离开 DRAFT 的状态迁移时清标记；二选一或并用，且不得用 `execution_note` 文案匹配）；`REVERSAL_CLOSE_FAILED` 行为、权限/冷却顺序、`PLAN_REJECTED` 影子 `DAILY_SIGNAL_LIMIT` 不变。
  - REAL 渠道保持基线：仅 PAPER 反向草稿可打标/排除（或查询限定 PAPER），REAL 反向草稿继续计入每日上限；不得改变 REAL 闸门顺序。
  - 补测试（真实 PG）：反向草稿 `approve`+`execute` 后重新计入（AUTO 与 MANUAL）；`reject` 后计入；`EXPIRED` 后计入；REAL 反向草稿后第 4 个开仓仍 `DAILY_SIGNAL_LIMIT`（或按基线对照）；既有 3 条 DRAFT 草稿不计入、D3、REAL 闸门顺序用例保持通过。新用例在 `3161688` 基线上先失败并留存日志。
  - 更新 spec §19/B23 说明（仅追加口径：仅 DRAFT 排除、REAL 不变）。

### F-105 [S2] R35-1 计划侧交易上限与自动执行侧生效上限来源不一致：同账户×策略×标的不同周期共享行/execution-modes API 改动会导致计划仍被 AUTO_LIMITED 拒绝

- **对应 AC / 约束**：AC-4（R35-1「交易设 `maxNotionalPerOrder` 时计划收敛到上限内并 FILLED」）。
- **位置与事实**：
  - 计划阶段 `SignalPlanPoller.java:1023` 读 `tradeTask.getMaxNotionalPerOrder()` 并把它并入 `effectiveMaxNotional`（`:1070-1073`）。
  - 自动执行 `PositionPlanService.java:895-916` 用 `ExecutionModeService.resolve(account.getId(), plan.getStrategyId(), plan.getInstrumentId())` 的 `mode.getMaxNotionalPerOrder()` 做 `AUTO_LIMITED` 检查并拒绝超限。
  - `ExecutionMode` 行键是「账户 × 策略 × 标的」不含 interval（`ExecutionMode.java:17,47-48`；`V35__execution_modes.sql:20-21` 唯一索引 `(account_id, COALESCE(strategy_id,0), COALESCE(instrument_id,''))`）；`TradeTaskService.enable`（`:768-783`）与 `syncExecutionModeWhileEnabled`（`:1807-1826`）在开启/编辑时把 task 的上限 upsert 到该共享行，`ExecutionModeService.upsert` 对 `maxNotionalPerOrder` 仅在非空时写入（`:106-112`，传 null 不会清除旧值）；`/api/v1/execution-modes` PUT 可独立设置该行（`ExecutionModeController.java:71-80`）。
- **复现/影响**：同账户同策略同标的的 5m 与 15m 两个交易（`TradeTask` 唯一约束是订阅=策略×标的×周期，允许并存）分别设 `maxNotionalPerOrder=200` 与 `500`。因共享一行，后开启/编辑者覆盖前者的上限：若最终行值为 200 而 15m 交易 task 值为 500，则 15m 计划按 task 收敛到 500（如权益/层级允许），自动执行按行值 200 拒绝「超出 AUTO_LIMITED 单笔名义上限 200」→ 计划 DRAFT 零成交，F-98 在该组合仍复现；反之若行值 500 而 task 200，则计划过度收敛到 200（非致命）。经 execution-modes API 直接设置上限（如把行值改小）同样造成计划侧未按实际执行上限收敛。`upsert` 传 null 不清除旧值还可令「清空交易上限」后的行残留旧值，与 plan 侧 task=null 不一致（行切换回 AUTO 时暂不检查，但后续再设 AUTO_LIMITED 时可能受影响）。
- **修复步骤 / 关闭条件**：
  - 统一权威上限来源：计划阶段解析与自动执行相同的生效 `ExecutionMode`（含 `resolve` 的账户>策略>标的回退）并取与 task `maxNotionalPerOrder` 的较小者（或让执行期检查同时使用 plan 的 task 上限；任何方案须保证计划收敛上限 ≤ 执行期实际上限，且不放宽既有约束）；`upsert` 支持显式清空旧值；不改变 REAL 渠道行为与其他风控口径。
  - 补测试（真实 PG）：同账户同策略同标的的 5m/15m 两交易设不同 `maxNotionalPerOrder`，无论开启顺序，两边计划均收敛到各自实际生效上限且 AUTO 执行 FILLED/不因 AUTO_LIMITED 拒绝；经 execution-modes API 单独设置上限后计划跟随生效上限；任务上限清空/修改组合；既有单任务 `maxNotionalPerOrder=200` 用例保持通过。新用例在 `3161688` 基线上能复现失败（或明确先失败断言）并留存日志。
  - 如涉及 spec 说明，仅追加口径，不改历史结论。

## 五、建议（不阻断）

- R35-1 `convergenceRejection`（`SignalPlanPoller.java:1229-1255`）在 `after.verdict().allowed()` 为 true 时直接返回 null，未显式校验 `after.result().notional() <= effectiveMaxNotional`；16 次 1e-8 递减保护（`:834-843`）耗尽后若仍 > 上限仍会落计划。建议补显式后置断言：不满足上限时给可操作拒绝原因（`QTY_ZERO`/`LIMIT_NOT_MET`），避免边缘取整留下超限计划。
- R35-1 `applyConvergence = PAPER && !reversalManual`（`:812`）跳过反向待确认草稿；草稿被人工确认执行时仍按原额度预检，可能被额度类检查拒绝。若产品希望草稿确认后可执行，可在确认时重新计算/收敛并在文档说明当前限制。
- R35-4 脚本与证据小项（不影响本轮 PASS）：`--scenario full` 若叠加覆盖参数，某些固定断言标签可为 `SKIPPED` 而仍退出 0（默认 full+AUTO 才覆盖全部 6 组；建议 full 模式禁止 SKIPPED 或文档写明）；`riskResets` 共 9 次（bar#6 后一次多余），且 `RiskStateService.reset` 会重置 `peakEquity/dayStartEquity`，建议脚本去掉多余调用并在说明写明副作用；`r35-final-00-worktree.txt:1` 标签仍写 `S=a6c384b` 而实际 HEAD 字段与报告为 `3161688`；`env-up.txt`/`env-down.txt` 未保存 `UP_RC/DOWN_RC` 原文（`run-e2e.sh` 只 echo 到 stdout）；`r35-clean-04-build-jar-final-Snew.txt` 无 HEAD/porcelain 头。
- R35-3 纯函数 `selectAccountMode` 未校验 `step/category`（直接调用可构造 OWN+LIVE 或 step1→3，UI 路径不可达）；项目现有测试均为 node:test 纯函数风格，无组件渲染夹具，可保持；若后续增强可补参数防御与用例。
- R35-2 未新增 `REVERSAL_CLOSE_FAILED` 专门回归；权限闸门/冷却期与反向平仓顺序本轮未改（仅读码确认 `SignalPlanPoller.java:298-320` 仍在 `:324` 之前）。
- 工作区未跟踪 `docs/issues/2026-12-24-pir-2026-12-13-001-regression-audit.md` 非本轮送审材料、未触碰；其提及的两项 R35 问题经 A 独立读码与数值复算确认与本报告 F-103/F-104 一致（A 未将其作为证据，仅记录线索来源）。

## 六、核验限制

- A 未自行重跑全量 Maven/Testcontainers、Python 全量、隔离栈 E2E 或全量 web 测试；这些结论基于 B 在 S_new 干净 worktree 的原始日志（A 已核对 HEAD/porcelain/EXIT/计数/时间/内容摘要）及 A 亲自复跑的 R35 Java 新增测试 13/13、web 流程测试 6/6。
- A 未在目标数据库/隔离栈上运行 `sizeMultiplier=0.5` 与订阅 `maxNotional` 组合的实跑复现；F-103 基于基线/当前源码逐行核对与按代码公式的 Decimal 复算（示例数值已列出）；F-104/F-105 基于完整主代码检索与读写路径核对。
- 未连接任何真实交易所/测试网、未使用或回显真实凭据/真实资金；AC-7 保持 UNVERIFIED；真实执行与保护开关默认关闭，不授权真实使用。
- 本轮 A 未启动隔离栈/容器；E2E 零外网结论来自 B 的采样日志（A 核对了采样计数与端口/进程清单），A 自身只运行了本地回环只读/测试命令。

## 七、并行审查分工与采纳

- **用户授权**：2026-12-24 用户明确要求「要求你使用 pir skill，使用 navite_subagent 模式进行，首先开始审查」；本批次为 `pir_version: 2.3.0`（旧协议），仍登记授权、分工、独立结论与采纳。4 个审查子智能体均由 A 创建（Explore，只读），未修改源码/测试/批次文档，未提交/推送；正式结论、`PIR-AC`、评分与评审报告由 A 亲自核对、裁决并撰写。
- **分工、独立结论与采纳**：

| 编号 | 分工范围 | 独立结论 | 证据位置 | A 核对与采纳 |
|---|---|---|---|---|
| T-01 | R35-1 收敛逻辑与基线对比（F-98/PAPER 配额收敛） | **需修复**（S1 F-103：`sizeMultiplier` 与订阅 `maxNotional` 顺序回归；S2 F-105：计划/执行上限来源不一致；另有测试缺口 S3） | `SignalPlanPoller.java` 基线 `7e42d13:920-948` vs 当前 `:812-856,1027-1038,1070-1078,1229-1255`；`ExecutionModeService.java:101-112`；`ExecutionMode.java:17,47-48`；`PositionPlanService.java:895,911-916`；`SignalPlanPollerQuotaConvergenceTest.java:185-457` | A 亲自核对基线/当前行、重算 0.5 半仓 + 订阅 200 示例（100→200），确认 F-103/F-105 成立；采纳并列入 §四，测试缺口列入关闭条件 |
| T-02 | R35-2 反向平仓先于上限、结构化标记、REAL 闸门 | **需修复**（S1 F-104：标记永不清理/无 DRAFT 过滤导致 B23 可绕，REAL 反向草稿被排除改变 REAL 行为；S3 无 REVERSAL_CLOSE_FAILED 专门回归） | `SignalPlanPoller.java:321-380,455-471,893-898`；`PositionPlanRepository.java:59-64`；`PositionPlan.java:155-160,199-202`；`PositionPlanService.java:184-218,489,728`；`SignalPlanPoller.java:1395-1407`；`PositionPlanReconciler.java`；`SignalPlanPollerDailyCapReversalTest.java` | A 亲自 grep 全主代码仅 1 处 set 无 clear，确认查询无 status 条件、REAL 路径同样进入 `:893-898`，确认 F-104 成立；采纳 |
| T-03 | R35-3 自有账户向导死路、纯函数与 web 测试/证据 | **PASS**（F-101 关闭；非阻断观察：`selectAccountMode` 无参数防御、无组件渲染测试） | `accountCreateFlow.ts:12-56`、`AccountCreateFlow.test.ts:15-67`、`AccountCreateModal.tsx:59-60,116-135,592-623`；`r35-final-web-tests.txt` 471/470/0/1、`r35-final-web-tsc.txt` EXIT=0 | A 亲自读组件接线并复跑 `accountCreateFlow.test.ts` 6/6，核对计数与基线 465/464/0/1（+6 新用例），确认 PASS；采纳 |
| T-04 | R35-4 脚本质量与干净树/E2E 证据一致性 | **PASS**（脚本无放宽/跳过/吞错；证据计数与时间线自洽；非阻断：`--scenario full` 覆盖、9 次 RESET 副作用、worktree 头标签等） | `scripts/e2e/macd_eth_paper_cross_check.py:93-99,792-1105,1151-1186,1514,1755-1770,1849-1871`；`evidence/e2e-final/evidence.json`（264 checks、6 组恒断言、exit 0、9 resets）；`connections-observed.txt` 1055/13756/0；`r35-final-*`；`r35-baseline-fail-*` | A 亲自解析 evidence.json 核对 264/6 组/9 resets、核对 final 日志头与计数、确认无密码/外网凭据泄漏，确认 R35-4 PASS；非阻断项列入 §五 |

- **分歧与裁决**：子智能体之间与 A 复核之间无核心分歧；T-01/T-02 分别发现 F-103/F-104，A 亲自复算/读码确认后全部采纳为阻断项；T-03/T-04 的 PASS 结论经 A 亲自复跑/证据核对后采纳。4 个审查子智能体均已回收，无运行中任务；`PIR-Inflight: []`。

## 八、后台任务与子代理

| 编号 | 类型（审查子智能体／排查子代理／后台任务） | 目的及写入范围 | 启动时间 | 预计耗时 | 状态 | 结果核对与证据位置 |
|---|---|---|---|---|---|---|
| T-01 | 审查子智能体（Explore，只读） | 审查 R35-1 收敛逻辑、基线对比、测试覆盖；仅读取，不写文件 | 2026-12-24 17:52 | 约 10 分钟 | 已回收 | 见 §七 T-01；A 复算确认 F-103/F-105 |
| T-02 | 审查子智能体（Explore，只读） | 审查 R35-2 闸门顺序、V73 标记生命周期、REAL 范围；仅读取，不写文件 | 2026-12-24 17:52 | 约 10 分钟 | 已回收 | 见 §七 T-02；A 读码确认 F-104 |
| T-03 | 审查子智能体（Explore，只读） | 审查 R35-3 web 纯函数/组件/测试/证据；仅读取，不写文件 | 2026-12-24 17:52 | 约 8 分钟 | 已回收 | 见 §七 T-03；A 复跑 6/6 |
| T-04 | 审查子智能体（Explore，只读） | 审查 R35-4 E2E 脚本/证据一致性与泄漏扫描；仅读取，不写文件 | 2026-12-24 17:52 | 约 12 分钟 | 已回收 | 见 §七 T-04；A 解析 evidence.json 核对 |
| A-01 | 前台验证命令（A 亲自，非后台） | 复跑 `SignalPlanPollerQuotaConvergenceTest`、`SignalPlanPollerDailyCapReversalTest`（本地 offline Maven/本地 Testcontainers）；不改源码 | 2026-12-24 18:37 | 约 1 分钟 | 已完成 | `evidence/review-035-a-java-r35-tests.txt`：13 tests, 0 failures, EXIT=0 |
| A-02 | 前台验证命令（A 亲自，非后台） | 复跑 `accountCreateFlow.test.ts`（node:test）；不改源码 | 2026-12-24 18:37 | <1 分钟 | 已完成 | `evidence/review-035-a-web-flow.txt`：6 pass, EXIT=0 |

## 九、下一步行动

- 结论 `CHANGES_REQUESTED`；R35-3（F-101）关闭，R35-1/R35-2 未关闭，新增 F-103（S1）、F-104（S1）、F-105（S2）待第 36 轮修复。F-98、F-99 保持未关闭；F-100 待用户裁决，F-102 留待计划内下一轮；AC-7 仍 UNVERIFIED（外部前提不变）。
- 第 36 轮返修提示词 `iterations/036/repair-prompt.md` 已就绪（R36-1 F-103、R36-2 F-104、R36-3 F-105、R36-4 回归与证据；A 预估约 180 分钟 / 120–270）。
- 已更新 `state.yaml`：`phase: ITERATING`、`status: CHANGES_REQUESTED`、`iteration: 36`、`workspace.current_revision: 31616888c656fac0b4fedf55336762441eb3c442`（保持 B 送审提交）、`workspace.current_dirty_files: []`、`artifacts.repair_prompt: iterations/036/repair-prompt.md`、`artifacts.implementation_report: null`、`artifacts.review_report: iterations/035/review-report.md`、`history` 追加第 35 轮记录（CHANGES_REQUESTED、passed R35-3/R35-4、failed R35-1/R35-2、closed F-101、open F-98/F-99/F-100/F-102/F-103/F-104/F-105、score 78）；不新增第 36 轮 history。
