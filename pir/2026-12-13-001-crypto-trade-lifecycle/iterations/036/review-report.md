# PIR 2026-12-13-001 第 36 轮独立评审报告

- 结论：**ROUND_ACCEPTED**（本轮缺陷返修全部关闭；原方案仍有计划内交付 F-102 待派发，批次继续）
- 评审：A（独立评审）；日期：2026-12-24/25（Asia/Shanghai）；PIR 版本：2.3.0（旧批次，`pir_check.py` 返回 `{"valid": false, "legacy": true}`，按原协议人工复核）
- 送审实施报告：`iterations/036/implementation-report.md`（B，`COMPLETED`）；报告/证据/state 提交 `a273bc7a76a0123d549d1f6f242aa83ccc5b494b`（R1），随后 `0a06be92f4b429e84aea11d935c7e7ba413060d7`（R2）仅补记 R1 SHA（当前 HEAD）
- 送审源码：`a3949e67e166f1a64d3da06ec7eab0b916f18a62`（S_new；父提交 `94e40477c1eaa64e99f5f654ced54b8bf777d2f8` 即 A 第 35 轮评审/第 36 轮派工提交；评审基线 `31616888c656fac0b4fedf55336762441eb3c442`）
- 送审源码范围：`3161688..a3949e6` **10 files changed, +798 / −55**，全部在 `allowed_paths` 内（`tradepulse-bootstrap/`、`docs/superpowers/specs/`、`docs/superpowers/api/`）；无 `pir/` 进入源码提交，无迁移改动（V73 未改，无 V74）
- 评审前状态：`phase: READY_FOR_REVIEW` / `status: IMPLEMENTING`（A 置 `REVIEWING / REVIEWING` 后拉取并独立复核；`git pull --ff-only` 返回 `Already up to date.`）
- 本轮终态：`phase: READY_FOR_IMPLEMENTATION` / `status: PLANNED`，`iteration: 37`，整体 **6/7**（AC-1..AC-6 PASS，AC-7 UNVERIFIED）

## 结论

- **ROUND_ACCEPTED**。第 36 轮必达项 R36-1..R36-4 全部 PASS，第 35 轮评审新增的三项缺陷全部关闭：**F-103（S1，R35-1 权限半仓乘数/订阅上限顺序回归）**、**F-104（S1，R35-2 标记永不清理/计数不判 DRAFT/REAL 行为放宽）**、**F-105（S2，计划/执行 `maxNotionalPerOrder` 来源不一致）**；对应原发现 **F-98、F-99 关闭**。
- 主路径独立复核：A 亲自读码确认——（1）R36-1 恢复基线顺序 `applyMaxNotionalToRisk` → `sizeMultiplier` → 上限收敛（`SignalPlanPoller.java:1041-1046` 先订阅折算再乘乘数，`:834` 收敛起点 `capRiskPct.min(planRiskPct)` 只缩小不放大，`:1263-1282` `convergenceRejection` 新增 `LIMIT_NOT_MET` 后置校验）；（2）R36-2 仅 PAPER 反向等待确认草稿置标记（`:897-900`），`PositionPlan.moveTo` 离开 DRAFT 清除（`PositionPlan.java:199-207`），计数查询 `not (reversal_pending_confirmation = true and status = 'DRAFT')`（`PositionPlanRepository.java:63-73`），REAL 反向草稿不置标并恢复计入；（3）R36-3 计划侧解析与执行相同的生效行（`SignalPlanPoller.java:1030-1035,1106-1112` `executionModeService.resolve`），与任务上限取较小者，`ExecutionModeService.upsert` 支持显式清空（`:96-134`），PUT 区分缺省与显式 null/空白（`ExecutionModeController.java:71-82`），`TradeTaskService` 开启/编辑同步清空共享行残留（`:774-785`、`:1819-1831`）；（4）REAL 渠道行为保持基线、既有断言未删除/弱化（A 核对 `3161688..a3949e6` 测试 diff 无既有断言行被删）。
- A 亲自复跑（串行 offline Maven，记录 `iterations/036/evidence/review-036-a-java-r36-tests.txt`）：`SignalPlanPollerQuotaConvergenceTest` + `SignalPlanPollerDailyCapReversalTest` **26 tests, 0 failures, 0 errors, 0 skipped，BUILD SUCCESS，EXIT=0**（与 B 报告 15+11=26 一致）。
- 独立核对 B 证据：S_new `a3949e6` 干净树最终日志 HEAD 均为 `a3949e6...`、porcelain 前后 `[]`、EXIT=0；Java 定向 **742/0/0/0**、Java 全量 **1641/0/0/0**（较第 35 轮 1628 +13 = 本轮新增用例）、PG 迁移 **73/73、66 表**、R34 带 PG **21 passed**、Python 全量 **1519 passed/14 skipped**、web **471/470/0/1**、`tsc -b` EXIT=0、`r36-final-summary.txt` 全 0；基线 `3161688` 三份先失败日志均为业务断言失败（R36-1：3 用例 1 失败 `halfSizePermissionWithSubscriptionMaxNotionalNeverEnlargesPlan:498`；R36-2：5 用例 5 失败 `:450/:462/:479/:512`；R36-3：5 用例 4 失败含 `超出 AUTO_LIMITED 单笔名义上限 200`）；证据扫描无真实凭据/无未脱敏连接串，仅工具链提示 URL（javadoc.io 等）与 127.0.0.1。
- 用户 2026-12-24 指示「AC-7 本次先不做，记录一下，等其他全部完成后再做」已核对写入 `state.yaml` 的 `constraints` 与 `open_questions` 及实施报告 §七；AC-7 保持 `UNVERIFIED`，本轮及后续计划内轮次不派工 AC-7，原外部前提不变。
- `PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"PASS","AC-5":"PASS","AC-6":"PASS","AC-7":"UNVERIFIED"}`
- `PIR-Inflight: []`
- 整体批次进度：**6/7（86%）**（AC-1..AC-6 PASS 沿用历轮回归与本轮复核；AC-7 UNVERIFIED）。本轮进度：第 36 轮 4/4 PASS（R36-1..R36-4）。本轮返工次数：0（缺陷修复轮，一次送审通过）。本轮实际耗时约 79 分钟（A 预估 180 分钟/120–270，落区间内）。首次验过的原目标增量：F-103/F-104/F-105 三项缺陷修复首次通过。
- 执行者评分：**96 / 100**。扣分：实施报告 §三/§五将 `SignalPlanPoller.java` 若干行号端点写偏 1–3 行（如 R36-1 写 `:1039-1045` 实际 `:1041-1046`、R36-2 写 `:893-901` 实际 `:897-900`、`PositionPlanRepository` 写 `:60-74` 实际 `:63-73`、`ExecutionModeController` 写 `:71-82` 实际 `:71-84`；行为/证据核对不受影响，−2）；`r36-final-00-worktree.txt` 未如第 35 轮附工具链 ignored 目录明细是新增说明但首行未列 `runtime/python/.venv` 准备来源（报告 §1.1/§四 有说明），以及 R36-3 遗留边界（无交易归因遗留订阅计划 `tradeTask==null` 不纳入执行模式行上限）仅在报告 §七声明但未在源码注释与规格 §20 明确写出条件差异（实际有注释 :1028-1030，规格 §20 写了「无交易归因的遗留订阅计划保持既有口径」，影响可接受，−2）。保留得分：三项阻断缺陷全部正确修复并有先失败后通过与核心断言证据，干净树全量回归真实合规，测试覆盖 13 个新用例（7→15、6→11），报告结构完整、时间与 Git 时间自洽。
- 下一步：本轮为缺陷修复轮且无新增必达项；计划内剩余交付为 **F-102**（MACD 金叉/死叉策略模板、runner 级测试与「MACD 模拟盘操作指南」），按 `iterations/036/review-report.md` 派发第 37 轮（`iterations/037/repair-prompt.md`，`READY_FOR_IMPLEMENTATION / PLANNED`）。F-100（交易方向约束）仍待用户裁决；AC-7 按用户 2026-12-24 指示暂缓，保持 UNVERIFIED；真实执行与保护开关默认关闭，不授权真实使用。

## 一、已检查的任务包与证据

- 任务包 `pir/2026-12-13-001-crypto-trade-lifecycle/`：`state.yaml`（评审前 `READY_FOR_REVIEW / IMPLEMENTING`、`iteration: 36`、`current_revision: a3949e6...`）、`plan.md`、`iterations/036/repair-prompt.md`（R36-1..R36-4）、`iterations/036/implementation-report.md`（207 行）、`iterations/036/evidence/` 15 份 B 证据 + A 复核新增 `review-036-a-java-r36-tests.txt`。
- 提交链核对：`94e4047`（A 第 35 轮评审/第 36 轮派工，2026-12-24 18:58 +0800）→ `a3949e6`（B 第 36 轮源码 S_new，22:52:09 +0800，`fix(r36): restore subscription cap before size multiplier, DRAFT-only reversal exclusion, unify plan/exec max notional source`）→ `a273bc7`（B 报告/证据/state R1，23:42:21 +0800，16 files）→ `0a06be9`（B 补记 R1 SHA R2，23:42:54 +0800，2 files）。`git merge-base --is-ancestor a3949e6 HEAD` 成立；本地 HEAD 与 `git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 均为 `0a06be92f4b429e84aea11d935c7e7ba413060d7`；评审前 `git pull --ff-only` 返回 `Already up to date.`。
- 范围与历史保护：源码提交 `a3949e6` 仅 10 文件（6 个 Java 生产文件、2 个 Java 测试、2 个 spec/API 文档），全部在 `allowed_paths` 内，不含 `pir/`、`plan.md`、`history`、`iterations/035/` 及更早文档、`scripts/e2e/`、`apps/web/`、`runtime/python/`、任意迁移；B 两次文档提交仅新增 `iterations/036/`（报告 + 15 份证据）并更新 `state.yaml` 的 B 负责字段（`phase/status/iteration/current_revision/current_dirty_files/artifacts.implementation_report/next_action` 与 AC-7 用户指示文字），`history` 仍 35 条（B 未加）；未跟踪用户文件 `docs/issues/2026-12-24-pir-2026-12-13-001-regression-audit.md` 与 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt` 保持未跟踪、未触碰、未提交。`git worktree list` 仅主检出；`docker ps` 仅既有 `tradepulse-paper-e2e-pg`（未复用禁端口）；`/tmp` 仅残留 B 的开发期日志（`r36-dev-*.log` 等，不在仓库、不影响工作区），临时 `/tmp/r36-clean`、`/tmp/r36-baseline` 容器已回收（`r36-final-cleanup*.txt`）。
- 干净树证据独立核对（A 亲自 grep 每份日志头/尾与计数）：`r36-final-00-worktree.txt`（HEAD `a3949e6`、porcelain before/after `[]`、ignored 软链说明、迁移尾 V73、EXIT=0）、`r36-final-java-targeted.txt`（**742/0/0/0**，含 `SignalPlanPollerDailyCapReversalTest` 11/11、`SignalPlanPollerQuotaConvergenceTest` 15/15）、`r36-final-java-full.txt`（**1641/0/0/0**）、`r36-final-pg-migrate.txt`（**73/73 applied、66 tables**）、`r36-final-r34-tests-pg.txt`（**21 passed**）、`r36-final-python-full.txt`（**1519 passed/14 skipped**）、`r36-final-web-tests.txt`（**471/470/0/1**）、`r36-final-web-tsc.txt`（EXIT=0）、`r36-final-summary.txt`（`SUMMARY targeted=0 java_full=0 r34=0 py_full=0 web_test=0 tsc=0`）、`r36-final-cleanup*.txt`（容器与 worktree 已回收）：全部日志头 HEAD=`a3949e6...`、前后 porcelain `[]`、EXIT=0。
- 先失败基线证据独立核对：三份日志 `HEAD=3161688...`、`EXPECTED_S_NEW=a3949e6...`、`WORKTREE=/tmp/r36-baseline`、`PORCELAIN_BEFORE` 仅 overlaid 两个测试文件（生产代码未改，报告 §1.1 称「仅复制本轮两个测试文件、生产代码未改」）；`r36-baseline-fail-r36-1.txt` Tests run 3 / Failures 1（`halfSizePermissionWithSubscriptionMaxNotionalNeverEnlargesPlan:498 [半仓 × 订阅上限 200：基线口径 100.00，不得放大到 200.00]`，另 2 个半仓层级/交易用例基线本就满足，报告如实披露）；`r36-baseline-fail-r36-2.txt` Tests run 5 / Failures 5（`:450`×2、`:462`、`:479`、`:512`）；`r36-baseline-fail-r36-3.txt` Tests run 5 / Failures 4（`:619` 共享行 200/任务 500 被 `AUTO_LIMITED` 拒绝、`:649`、`:684`、`:716`；`sharedExecutionModeRowLowerThenHigher` 基线本就成立，报告披露）。均为业务断言失败，非编译/环境失败。
- 文件 SHA-256 抽核（A 亲自 `sha256sum`）：`SignalPlanPoller.java` `e3747332...`、`PositionPlan.java` `425174a0...`、`SignalPlanPollerQuotaConvergenceTest.java` `62484df9...`、`trend-smc-signal-risk-design.md` `b0522bce...` 与报告 §五一致。
- 测试源码核对：新增 13 用例（QuotaConvergence 7→15、DailyCapReversal 6→11）覆盖 R36-1 三组半仓组合（`:482/:511/:542`）、R36-3 共享行双向顺序/API 改小/API 显式 null/任务清空（`:574/:581/:636/:669/:705`）、R36-2 AUTO/MANUAL 执行/reject/EXPIRED/REAL 反向草稿（`:434/:439/:455/:467/:487`）；既有断言无删除（测试 diff 删除行仅注释/导入调整；`SignalPlanPollerTest:742` 遗留路径断言未改）；R36-2 REAL 用例使用 `@MockitoSpyBean` 仅在该用例内临时返回 allowed 并在 `finally`/`@AfterEach` reset，未开启真实提交开关、未触网；断言对计划状态（EXECUTED/FILLED）、`computed.notional`、`convergence` 字段、DB 标记（jdbc 查询）、每日上限影子 `DAILY_SIGNAL_LIMIT` 有直接断言。
- 零外网/凭据扫描（A 亲自）：全部日志 URL 主机仅 `127.0.0.1`（112）、`javadoc.io`（5）、`cwiki.apache.org`（3）、`docs.pytest.org`（1），无 Deepcoin/Feishu 域名；grep `password|secret|passwd|api_key` 仅命中测试类名 `SecretCryptoTest` 与 MCP 产品说明/工具文本，`PG_DSN` 已 `<redacted>`；未启动隔离栈故无连接采样（B 已在报告 §四/§七如实说明）。
- 时间核对：A 派工预估约 180 分钟（120–270）；B 开工确认同区间；B 报告开工 2026-12-24T22:26:20+08:00 → 结束 23:45:00+08:00，有效约 79 分钟；Git 时间 `a3949e6` 22:52:09、`a273bc7` 23:42:21、`0a06be9` 23:42:54，首末挂钟约 76.5 分钟与报告 79 分钟基本自洽、未超上界 270，无超时预警缺口；时间偏差不扣分。
- 评审方式与限制：A 亲自核对提交链、diff、全部日志头尾/计数、SHA-256、测试源码与关键生产代码，并亲自复跑两个 R36 测试类 26/26（`mvn -o -B -pl tradepulse-bootstrap -Dtest=SignalPlanPollerQuotaConvergenceTest,SignalPlanPollerDailyCapReversalTest test`；证据 `review-036-a-java-r36-tests.txt`）；未自行复跑 Java 全量/Python 全量/web/tsc 或隔离栈 E2E，这些依赖 B 干净树日志（已核对 HEAD/porcelain/EXIT/计数/时间）。未使用真实凭据/真实交易所或测试网/真实资金。本轮未派发审查子智能体，A 亲自完成评审（用户本次仅授权 `native_subagents` 模式由主会话审查、子代理实施，未另行要求子智能体参与审查）。

## 二、本轮必达项与批次进度

| 范围（第 36 轮必达项 / 发现） | 结果 | 证据或未达条件 |
|---|---|---|
| R36-1 F-103（S1）恢复订阅 `maxNotional` 折算先于权限 `sizeMultiplier`，收敛只缩小不放大 | **PASS** | `SignalPlanPoller.java:1041` 先 `applyMaxNotionalToRisk` 再乘乘数；`:834` 收敛起点 `capRiskPct.min(build.planRiskPct())`；`:1263-1282` `LIMIT_NOT_MET` 后置校验。半仓×订阅 200 名义 `100.00`（基线 200→100）、半仓×层级 240 收敛 `240.00`（≤ 基线 250）、半仓×交易 200 收敛 `200.00`；先失败 `r36-baseline-fail-r36-1.txt`（`:498` 断言失败）；`SignalPlanPollerQuotaConvergenceTest` 15/15、A 复跑 26/26 通过；规格 §18 追加更正（`:375`） |
| R36-2 F-104（S1）反向草稿标记仅 PAPER + 仅 DRAFT 排除，离开 DRAFT 清除重新计入；REAL 恢复基线 | **PASS** | 仅 PAPER 置标（`:897-900`）；`PositionPlan.moveTo` 离开 DRAFT 清除（`PositionPlan.java:199-207`）；查询 `not (reversal_pending_confirmation = true and status = 'DRAFT')`（`PositionPlanRepository.java:63-73`）；全主代码状态迁移均走 `moveTo`。AUTO/MANUAL 确认执行后、reject 后、EXPIRED 后重新计入每日上限（第 4 个开仓被 `DAILY_SIGNAL_LIMIT` 拒）；REAL 3 条反向草稿 `flag=false` 且计入、第 4 个开仓被每日上限拦截；先失败 5/5（`:450/:462/:479/:512`）；`SignalPlanPollerDailyCapReversalTest` 11/11、A 复跑通过；规格 §19 追加更正（`:387`） |
| R36-3 F-105（S2）统一计划侧/执行侧 `maxNotionalPerOrder` 生效来源并补清除语义 | **PASS** | 计划侧 `resolvedExecutionModeMaxNotional` 解析 `ExecutionModeService.resolve` 与执行相同行（`SignalPlanPoller.java:1030-1035,1106-1112`），与任务上限取小；`ExecutionModeService.upsert` 8 参重载显式清空（`:96-134`，7 参委托保持兼容）；`ExecutionModeController` PUT 区分 key 缺省与显式 null/空白（`:71-82`）；`TradeTaskService` 开启/编辑同步清空共享行残留（`:774-785`、`:1819-1831`）；`computed.convergence` 增记 `executionModeMaxNotionalPerOrder`/`effectiveMaxNotionalPerOrder`（`:1227-1235`）。同账户同策略同标的 5m/15m 200/500 双向顺序、API 改小、API 显式 null 清空、任务修改/清空均通过；基线 4/5 失败（含 `超出 AUTO_LIMITED 单笔名义上限 200`，`:619/:649/:684/:716`）；15/15 与既有 AUTO_LIMITED 断言不回归；规格 §20 追加（`:389`）、API 文档更新（`:442`） |
| R36-4 回归、干净树证据与报告 | **PASS** | 先失败三份业务断言日志；S_new `a3949e6` 干净 worktree 串行全量：Java 定向 742/0/0/0、Java 全量 1641/0/0/0（+13 新用例）、PG 73/73+66 表、R34 带 PG 21 passed、Python 1519 passed/14 skipped、web 471/470/0/1、`tsc -b` EXIT=0、summary 全 0；未重跑 E2E 理由合规（未改 `scripts/e2e/`，6 组固定断言对应单测在定向/全量中通过，且不把第 35 轮证据冒充第 36 轮新证据）；报告 §一..§八完整；`PIR-Inflight: []`；无真实凭据/外网 |

旧发现状态：**F-98 关闭**（R35-1 的 F-103/F-105 已修，主路径与边界组合均通过）；**F-99 关闭**（R35-2 的 F-104 已修）；F-100 待用户裁决（保持开放）；F-101 已于第 35 轮关闭；F-102 计划内下一轮（本轮派发第 37 轮）；F-103/F-104/F-105 **关闭**。

批次 AC 进度：AC-1 PASS、AC-2 PASS、AC-3 PASS、**AC-4 PASS**（F-98/F-99/F-103/F-104/F-105 全部关闭，R35-4 目标场景证据保留；沿用历轮及本轮回归）、AC-5 PASS、AC-6 PASS、AC-7 UNVERIFIED；整体 **6/7（86%）**。

## 三、阶段进度与执行质量

| 口径 | 上次（第 35 轮） | 本次（第 36 轮） | 证据与剩余条件 |
|---|---|---|---|
| 本轮必达项 | 2/4 PASS（R35-3/R35-4） | **4/4 PASS**（R36-1..R36-4） | R36-1..R36-3 关闭 F-103/F-104/F-105 |
| 批次 AC | 5/7（AC-4 FAIL） | **6/7（AC-7 UNVERIFIED）** | AC-4 恢复 PASS；仅 AC-7 外部前提 |
| 派工预估 vs 实际 | A 240（170–330）；B 237 分钟 | A 180（120–270）；B 79 分钟 | 落区间内，未超时；Git 时间自洽 |
| 执行者评分 | 78 | **96** | 见 §结论扣分 |
| 本轮返工次数 | 0（缺陷修复轮） | 0 | 一次送审通过 |
| 首次验过的原目标 | R35-3/R35-4 | F-103/F-104/F-105 修复通过 | — |
| 计划内剩余交付 | F-102、F-100 待裁决、AC-7 待外部前提 | **F-102**（第 37 轮派发）；F-100 待裁决；AC-7 暂缓（用户 2026-12-24） | `iterations/037/repair-prompt.md` |

## 四、发现的问题

本轮无新增阻断缺陷（S0/S1/S2 = 0）。以下为 A 复核确认的**非阻断观察**（不扣分或已计入小幅扣分，见 §结论）：

- **O-36-1（非阻断，报告行号端点偏移）**：实施报告多处行号端点与 `a3949e6` 实际相差 1–3 行（如 `SignalPlanPoller.java:1039-1045` 实际 `:1041-1046`、`:893-901` 实际 `:897-900`、`PositionPlanRepository.java:60-74` 实际 `:63-73`、`ExecutionModeController.java:71-82` 实际 `:71-84`、`TradeTaskService.java:774-787` 实际 `:774-785`）。行为、测试与日志证据均正确，已在评分中扣 2 分。
- **O-36-2（非阻断，遗留订阅计划边界）**：R36-3 对无交易归因的遗留订阅计划（`tradeTask == null`）不纳入执行模式行上限，以保留既有 `SignalPlanPollerTest.rejectedAutoExecutionIsAttemptedExactlyOnce` 断言；源码注释（`:1028-1030`）、规格 §20 与报告 §七均已写明该边界，但未在测试中显式新增「有交易归因但 task 上限为空 + 共享行有值」的反向用例（API 显式 null/任务清空用例已覆盖核心路径）。建议后续增强，不影响本轮关闭。已在评分中扣 2 分（文档/报告完整性）。
- **O-36-3（非阻断，E2E 未重跑）**：本轮未改 `scripts/e2e/`，按提示词 §六.4 未重跑隔离栈 E2E，仅用 6 组固定断言对应的单测在干净树定向/全量通过；第 35 轮 R35-4 证据保留但不冒充第 36 轮新证据（报告合规披露）。若需复核端到端，可在第 37 轮或收尾验收时按需重跑。
- **O-36-4（非阻断，持续观察）**：`PositionPlan.moveTo` 清标记与查询按 `status='DRAFT'` 双保险已核对一致；`ExecutionModeService.resolve` 的账户>策略>标的回退与执行侧 `PositionPlanService.autoExecute:895` 同源（A 读码确认 `resolve` 返回无行时新建 `ExecutionMode.of(accountId,null,null)` 默认 MANUAL 且 `maxNotionalPerOrder=null`，此时计划侧 `modeMaxNotional=null`、`orderMaxNotional=taskMaxNotional`，与执行侧无共享行上限一致）。
- **O-36-5（非阻断，F-100/F-102/AC-7 边界）**：F-100（交易方向约束）仍待用户裁决；F-102 已派第 37 轮；AC-7 按用户指示暂缓；真实执行与保护开关默认关闭，不授权真实使用；`reversalManual` 草稿确认后额度重算等第 35 轮 §五建议仍为后续候选，不在本轮。

## 五、建议（不阻断）

- 第 37 轮实施 F-102 时：在所有新增模板/文档中避免依赖 `ctx["indicator"]` 名称写死的隐式前提（要么模板在注释与指南中清晰说明「需先在指标页把内置 MACD 复制为自定义指标，且策略内引用的名称与自定义指标名一致」；要么让模板对指示器缺失/名称不匹配给出可读的失败信息，或提供不依赖自定义指标名称的内联 MACD 计算），并给出可运行的 runner 级测试与「MACD 模拟盘操作指南」；不要触碰 REAL 渠道与既有通过断言。
- 第 37 轮不要顺带扩大范围到 F-100（方向约束）或 AC-7；若用户后续裁决 F-100，再单独派工。
- 收尾验收时：可考虑在计划内交付完成后对 R35-4 的 `macd_eth_paper_cross_check.py` 用最终代码重跑一次隔离栈 E2E（或由 A 在收尾轮做只读核对），确认 F-102 模板与指南与实际行为一致。
- `r36-final-00-worktree.txt` 等工具链准备说明可在后续报告中保留为固定块，减少评审时核对成本。

## 六、核验限制

- A 未自行重跑 Java 全量（1641）、Python 全量（1519）、web/tsc 或隔离栈 E2E；这些结论基于 B 在 S_new `a3949e6` 干净 worktree 的原始日志（A 已核对 HEAD/porcelain/EXIT/计数/时间/SHA-256/扫描与关键断言）及 A 亲自复跑的 R36 两个测试类 26/26。
- A 未对全部新增 13 个测试逐个单独执行；已通过 A 复跑整套两个测试类（26 用例，含全部新增）验证通过。
- 未连接任何真实交易所/测试网、未使用或回显真实凭据/真实资金；AC-7 保持 UNVERIFIED；真实执行与保护开关默认关闭。
- 未派发审查子智能体：用户本次授权为主会话审查、子智能体实施（B），未另行要求审查子智能体；A 亲自完成评审。
- `state.yaml` 为旧版 2.3.0，结构校验器返回 legacy，字段变化由 A 人工复核（已做 YAML 解析校验与 diff 核对）。

## 七、并行审查分工与采纳

- **用户授权**：2026-12-24 用户要求「授权你，使用 navite_subagents 模式，主会话审查，开启子代理实施，直至所有任务完成」。本批次为 `pir_version: 2.3.0`（旧协议），协作方式为 `native_subagents`：主会话担任 A（独立评审），`implementer` 子智能体担任 B（实施、自验、提交推送）。本批次首次正式评审（第 35 轮）时用户已授权子智能体参与审查并已记录于第 35 轮评审报告 §七；本轮 A 按需决定不另行派发审查子智能体，亲自完成评审与复跑，符合「允许后是否实际派发仍由 A 按需决定」。
- 无审查子智能体分工（本轮 0 个）；B 为角色交接（非 A 辅助任务），B 的台账在其实施报告 §六（B-01..B-04、W-01，均已收口，`PIR-Inflight: []`）。

## 八、后台任务与子代理

| 编号 | 类型（审查子智能体／排查子代理／后台任务） | 目的及写入范围 | 启动时间 | 预计耗时 | 状态 | 结果核对与证据位置 |
|---|---|---|---|---|---|---|
| A-01 | 前台验证命令（A 亲自，非后台） | 复跑 `SignalPlanPollerQuotaConvergenceTest` + `SignalPlanPollerDailyCapReversalTest`（本地 offline Maven + Testcontainers/本地执行引擎）；不改源码 | 2026-12-24 23:52 | 约 1 分钟 | 已完成 | `iterations/036/evidence/review-036-a-java-r36-tests.txt`：26 tests, 0 failures, 0 errors, 0 skipped, BUILD SUCCESS, EXIT=0 |
| — | 审查子智能体 | 本轮未派发（A 亲自评审） | — | — | 无 | 见 §七 |

- B 的台账（实施报告 §六）：B-01 前台开发期定向、B-02 基线先失败、B-03 首次干净树（已停止）、W-01 等待（已停止）、B-04 最终干净树（已完成）；均已收口，`PIR-Inflight: []`。

## 九、下一步行动

- 结论 `ROUND_ACCEPTED`；F-98、F-99、F-101、F-103、F-104、F-105 关闭；当前无未关闭 S0/S1/S2；批次 AC 6/7（AC-7 UNVERIFIED）。
- 已派发第 37 轮计划内交付 **F-102**（`iterations/037/repair-prompt.md`，R37-1..R37-4：MACD 金叉/死叉策略模板、runner 级测试、MACD 模拟盘操作指南与回归证据），`state.yaml` 置 `READY_FOR_IMPLEMENTATION / PLANNED`、`iteration: 37`、`artifacts.repair_prompt: iterations/037/repair-prompt.md`、`artifacts.implementation_report: null`、`artifacts.review_report: iterations/036/review-report.md`，`history` 追加第 36 轮 `ROUND_ACCEPTED`（passed_criteria AC-1..AC-6、failed_criteria []、passed_round_items R36-1..R36-4、closed_findings F-98/F-99/F-103/F-104/F-105、open_findings F-100/F-102、executor_score 96）。
- F-100（交易方向约束）仍待用户裁决，未裁决前不派工；AC-7 按用户 2026-12-24 指示「本次先不做，等其他全部完成后再做」暂缓，保持 UNVERIFIED，不派工。
- 真实执行与保护开关默认关闭，不授权真实使用；AC-5、AC-6 通过不等于可上线。
- 第 37 轮交付完成后，计划内任务（除 F-100 待裁决与 AC-7 暂缓外）完成，由 A 做最终评审与批次收尾说明。
