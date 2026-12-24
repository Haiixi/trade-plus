# 实施报告

## 状态
COMPLETED
PIR-Iteration: 36
PIR-Checks: {"R36-1":"PASS","R36-2":"PASS","R36-3":"PASS","R36-4":"PASS"}
PIR-Inflight: []
PIR-Evidence: {"R36-1":"evidence/r36-final-java-targeted.txt","R36-2":"evidence/r36-final-java-targeted.txt","R36-3":"evidence/r36-final-java-targeted.txt","R36-4":"evidence/r36-final-summary.txt"}

- 真实终态：COMPLETED（第 36 轮缺陷返修 R36-1 F-103、R36-2 F-104、R36-3 F-105 与 R36-4 回归/证据已完成并自验，`READY_FOR_REVIEW / IMPLEMENTING`，等待 A 独立复核；不是 A 已验收，不是可上线）。
- 任务：`2026-12-13-001-crypto-trade-lifecycle`，第 36 轮（针对第 35 轮 A 独立评审 `iterations/035/review-report.md` 的 F-103/F-104/F-105）。
- 执行者：B（实施者）；本报告由 B 撰写，源码/测试/文档/证据均已完成自验。
- 派工提示词：`iterations/036/repair-prompt.md`（`Prompt status: READY`，`PIR-Iteration: 36`，`PIR-Required: ["R36-1","R36-2","R36-3","R36-4"]`）。
- 来源评审：`iterations/035/review-report.md`（结论 `CHANGES_REQUESTED`，F-103/F-104/F-105，执行者评分 78/100，整体 5/7）。
- 送审源码：`a3949e67e166f1a64d3da06ec7eab0b916f18a62`（S_new；见 §一）；报告/证据/state 提交：`a273bc7a76a0123d549d1f6f242aa83ccc5b494b`（R1；随后 R2 仅更新本行/state 以记录 R1 提交 SHA，当前 HEAD 为 R2，见交付说明）。
- **本轮不解锁真实交易**：AC-7 保持 `UNVERIFIED`；真实执行开关与保护开关默认关闭，不授权真实使用；本轮全部测试与回归零真实凭据、零真实交易所/测试网、零其它外网。
- **用户 2026-12-24 新指示**：用户明确指示「AC-7 本次先不做，记录一下，等其他全部完成后再做」。本轮及后续计划内轮次均不派工 AC-7，AC-7 保持 `UNVERIFIED`（不改变验收标准，也不构成批准或降级）；原 AC-7 外部前提（已确认 Testnet/Demo 环境、测试账户/资产、凭据注入方式与另行书面授权）在真正执行 AC-7 前仍需全部满足。已同步写入 `state.yaml` 的 `constraints` 与 `open_questions`。

## 一、送审范围、Git 与时间

### 1.1 Git 与工作区

- 仓库：`/root/workspace/projects/trade-pulse`；分支 `features/261213-trend-smc-full-chain`；远端 `origin`（`git@gitee.com:tp_6/trade-pulse.git`）。
- 开工前拉取（2026-12-24T22:26:20+08:00）：`git pull --ff-only` 返回 `Already up to date.`；拉取前/后 HEAD 均为 `94e40477c1eaa64e99f5f654ced54b8bf777d2f8`（A 第 35 轮评审 + 第 36 轮派工提交），与 `git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 一致。
- 本轮在 `94e4047` 之上提交并推送源码提交 **S_new**：
  - `a3949e67e166f1a64d3da06ec7eab0b916f18a62`（2026-12-24T22:52:09+08:00）`fix(r36): restore subscription cap before size multiplier, DRAFT-only reversal exclusion, unify plan/exec max notional source (PIR 2026-12-13-001)` — **10 files changed, 798 insertions(+), 55 deletions(-)**，全部在 `allowed_paths` 内（`tradepulse-bootstrap/`、`docs/superpowers/specs/`、`docs/superpowers/api/`），不含 `pir/`、不含 `history`、不含 `plan.md`、不含任何迁移修改（V73 未改，无 V74）。
  - 推送核对：`git push origin features/261213-trend-smc-full-chain` 成功（`94e4047..a3949e6`），`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 返回 `a3949e67e166f1a64d3da06ec7eab0b916f18a62`，与本地 HEAD 一致。
- 被审源码基线：`31616888c656fac0b4fedf55336762441eb3c442`（父提交 `7e42d13`）；`git merge-base --is-ancestor 3161688 HEAD` 成立。
- 先失败基线证据：`/tmp/r36-baseline`（`HEAD=3161688` 独立 detached worktree，仅复制本轮两个测试文件、生产代码未改）运行本轮新增用例，保存 `evidence/r36-baseline-fail-r36-1.txt`、`r36-baseline-fail-r36-2.txt`、`r36-baseline-fail-r36-3.txt`（业务断言失败，非编译/环境失败）；日志头含 HEAD=3161688、EXPECTED_S_NEW=a3949e6、worktree、前后 porcelain、完整命令与起止时间。该 worktree 已回收。
- 干净树证据：`/tmp/r36-clean` 为 S_new 的独立 detached worktree（`git rev-parse HEAD` = `a3949e67e166f1a64d3da06ec7eab0b916f18a62`，`git status --porcelain` 运行前后均为 `[]`；工具链准备仅为被 `.gitignore` 忽略的 `apps/web/node_modules` 软链、被忽略的 `runtime/python/.venv/` 目录（内部软链主工作区 venv 的 `bin/include/lib/lib64/pyvenv.cfg`，满足 F43 等测试的固定路径，不改变任何跟踪文件）与 `PAPER_ENGINE_PYTHON`）；全部日志见 `evidence/r36-final-*`。运行结束后临时 worktree 与容器已回收（见 §四/§六）。
- 未触碰：`iterations/035/` 及更早文档/证据、`history`、`plan.md` 已裁决结论、V73 及更早迁移、REAL 渠道开关/保护/闸门实现（除 F-104/F-105 明确要求的计划侧/执行模式行口径外）、未跟踪用户文件 `docs/issues/2026-12-24-pir-2026-12-13-001-regression-audit.md` 与 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`（保持未跟踪未提交）、主栈（8080/8091/5432 及 worker）、旧隔离栈（18080/18091/55432）、部署克隆 `/root/workspace/projects/trade-pulse-deploy`。

### 1.2 时间与预估

- A 派工预估：约 **180 分钟（120–270 分钟）** 有效工作。
- B 开工：**2026-12-24T22:26:20+08:00**（`state.yaml` 更新为 `phase: IMPLEMENTING` / `status: IMPLEMENTING` / `iteration: 36`）；B 确认 A 区间：**约 180 分钟（120–270 分钟）**，未修正上界。
- 主要节点（+08:00）：
  - 22:26–22:44 读码/测试/规格，实施 R36-1/R36-2/R36-3 生产代码与新增测试，编译通过。
  - 22:44–22:52 开发期定向测试（本轮两测试类 26 用例；既有定向回归 391 用例）全部通过；更新规格/API 文档；源码提交推送 **S_new `a3949e6`**（22:52:09）。
  - 22:52–22:54 基线 `3161688` 独立 worktree 先失败取证（3 份日志）。
  - 22:56–23:13 首次 S_new 干净树串行回归；定向运行在 23:03 结束，其中 `F43CancelSubmitConcurrencyIntegrationTest` 3 个用例因 worktree 内固定路径 `runtime/python/.venv/bin/python` 缺失而报工具链错误（非业务断言失败）；23:13 主动停止首次脚本。
  - 23:13–23:14 补齐被 `.gitignore` 忽略的 `runtime/python/.venv/` 目录内软链（不改变 porcelain），单独复跑 F43 3/3 PASS（23:14:33），23:14:43 重启最终干净树回归。
  - 23:14:43–23:39 S_new 干净树串行回归（Java 定向、Java 全量、新 PG V1..V73、R34 带 PG、Python 全量、web 测试、`tsc -b`）与容器/worktree 回收。
  - 23:39–23:45 证据归档、报告撰写、state 更新与提交。
- 结束：**2026-12-24T23:45:00+08:00**（本报告落盘时间；随后 R1 提交、R2 补记 R1 SHA）。
- 有效工作：**约 79 分钟**（22:26 → 23:45，含读码/实施、开发期定向回归、基线先失败取证、干净树全量回归、证据归档与报告；其中干净树回归阶段约 43 分钟（含首次工具链修正与 F43 单类复验约 1 分钟），期间并行进行只读核对/文档整理）。
- 预估 vs 实际：实际约 79 分钟，落在 A 的 120–270 分钟区间内，无需超时预警；比 A 中值 180 分钟少约 101 分钟。主要耗时去向：读码与实现约 20 分钟、开发期定向回归（391 用例）约 3 分钟、基线先失败取证约 2 分钟、干净树全量回归约 43 分钟、收尾/报告约 6 分钟。

## 二、是否触及真实凭据 / 真实交易所 / 其它外网（逐项如实）

1. **真实凭据：否。** 未使用、读取或回显任何真实 Deepcoin 凭据或用户凭据；本轮测试仅使用仓库既有假值/夹具与临时注册的测试用户；隔离 PostgreSQL 使用随机 throwaway 口令（`openssl rand -hex 12`，仅存在于运行时环境变量与进程内，证据 `PG_DSN` 已 `<redacted>`，未写入日志/报告）。
2. **真实交易所或测试网：否。** 未向 Deepcoin 或任何交易所真实/测试网端点发起请求；未发送真实下单/撤单/触发单/设置杠杆/保证金/持仓模式/划转请求；未读取真实资金；REAL 行为测试仅使用本地回环替身/测试夹具（本轮未启动隔离栈，未做任何真实交易所连通）。
3. **其它外网：测试与回归期间零外网。**
   - Maven 全部以 `-o` 离线运行；测试数据库为本地 Testcontainers PostgreSQL（`jdbc:tc:postgresql:16-alpine`，本地 Docker）与本地临时容器 `tradepulse-r36-final-pg`（`--pull=never`，仅绑定 `127.0.0.1` 随机端口）；Python 测试使用同一本地 PG；web 测试与 `tsc -b` 为本地 node 进程。未启动隔离栈，因此未做第 35 轮式连接采样（按提示词 §六.5 如实说明）。
   - 证据日志中可能出现的 `https://javadoc.io`、`https://docs.pytest.org`、`https://github.com`、`http://cwiki.apache.org` 等均为工具链提示/警告文本，不是测试进程发起的网络请求。
   - 为交付要求执行了 `git pull/push`（Gitee 远端，交付操作，不属于测试/回归进程，不涉及真实 Deepcoin 凭据）。

## 三、本轮必达项自验结果

| 本轮必达项 / 对应发现 | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R36-1（F-103，S1）恢复订阅 `maxNotional` 折算先于 `sizeMultiplier`，收敛只缩小不放大 | 干净树 `mvn -o -B -pl tradepulse-bootstrap -Dtest=SignalPlanPollerQuotaConvergenceTest test`（真实 PG + 真实 Python 执行引擎）；基线 `3161688` 同新用例 | **PASS**：新增 3 用例（半仓×订阅 200、半仓×层级 240、半仓×交易 200）全过；半仓+订阅 200 计划名义 `100.00`（基线口径，非 200.00）、`qty=1`、`FILLED`、现金/保证金一致；半仓+层级 240 收敛 `240.00`（≤ 基线未收敛 250.00）；`m=1` 既有 7 用例不回归；REAL 不变用例通过。基线 `3161688` 上 3 用例 1 失败（半仓×订阅 200 断言失败），修复后 15/15 通过 | PASS | `evidence/r36-final-java-targeted.txt`（`SignalPlanPollerQuotaConvergenceTest` 15/15）；`evidence/r36-baseline-fail-r36-1.txt` |
| R36-2（F-104，S1）反向草稿标记仅 `DRAFT` 等待确认且仅 PAPER 生效，离开 DRAFT 清除并重新计入；REAL 每日上限恢复基线 | 干净树 `mvn -o -B -pl tradepulse-bootstrap -Dtest=SignalPlanPollerDailyCapReversalTest test`；基线 `3161688` 同新用例 | **PASS**：新增 5 用例全过（AUTO/MANUAL approve+execute 后、reject 后、DRAFT 过期 EXPIRED 后均重新计入每日上限，BUY 信号被 `DAILY_SIGNAL_LIMIT` 拒绝；离开 DRAFT 后 DB 标记 false；3 条仍在 DRAFT 的 PAPER 草稿仍不计入；REAL 3 条反向草稿 `reversal_pending_confirmation=false` 且计入每日上限，第 4 个开仓仍被 `DAILY_SIGNAL_LIMIT` 拦截）；既有 6 用例（含 D3、REAL 闸门顺序）不回归，共 11/11 通过；基线 3161688 上 5 个新用例 5/5 失败，修复后 11/11 通过 | PASS | `evidence/r36-final-java-targeted.txt`（`SignalPlanPollerDailyCapReversalTest` 11/11）；`evidence/r36-baseline-fail-r36-2.txt` |
| R36-3（F-105，S2）统一计划侧与自动执行侧 `maxNotionalPerOrder` 生效来源并补显式清空语义 | 干净树 `mvn -o -B -pl tradepulse-bootstrap -Dtest=SignalPlanPollerQuotaConvergenceTest test`（真实 PG + Python 执行引擎 + MockMvc 正式 API）；基线 `3161688` 同新用例 | **PASS**：新增 5 用例全过（同账户同策略同标的 5m/15m 两交易上限 200/500，两种开启顺序：每边计划收敛上限均等于实际生效上限（任务与共享行较小者）、自动执行 `FILLED` 不被 AUTO_LIMITED 拒绝；`PUT /api/v1/execution-modes` 改小 200 后计划收敛 200 并 `FILLED`；`PUT` 显式 `maxNotionalPerOrder:null` 清空共享行并 `FILLED`；任务上限 500→300 修改及 PATCH null 清空组合清除共享行残留并 `FILLED`）；既有单任务 200 用例、其余 7 用例与 `PositionPlanService` AUTO_LIMITED 断言保持通过（15/15）；基线 3161688 上 5 新用例 4 失败（含共享行 200/任务 500 被判 `超出 AUTO_LIMITED 单笔名义上限 200`），修复后 15/15 通过 | PASS | `evidence/r36-final-java-targeted.txt`（`SignalPlanPollerQuotaConvergenceTest` 15/15）；`evidence/r36-baseline-fail-r36-3.txt` |
| R36-4 回归、干净树证据与报告 | 干净树全量串行回归 + 基线先失败 + 报告/证据/state | **PASS**：Java 定向 742/0/0/0（BUILD SUCCESS，EXIT=0）、Java 全量 1641/0/0/0（BUILD SUCCESS，EXIT=0）、新 PG V1..V73 73/73（66 表，EXIT=0）、R34 定向带 PG 21 passed（EXIT=0）、Python 全量 1519 passed/14 skipped（EXIT=0）、web 471 tests/470 pass/0 fail/1 skipped（EXIT=0）、`tsc -b` EXIT=0；基线先失败日志 3 份；干净树 worktree porcelain 前后 `[]`；E2E 未重跑理由见 §四 | PASS | `evidence/r36-final-*.txt`、`evidence/r36-baseline-fail-r36-*.txt` |

### R36-1 修复要点（F-103，S1）

- **缺陷根因**：`SignalPlanPoller.java` 在 `applyConvergence=true`（PAPER 非反向草稿）时跳过 `applyMaxNotionalToRisk`，随后若基础名义超限，把含订阅上限的 `effectiveMaxNotional` 折算为 `capRiskPct` 并直接覆盖 `planRisk` 且**未再乘 `sizeMultiplier`**；半仓 `m=0.5` + 订阅 `maxNotional=200`（权益 1000、entry 100、stop 98）时基线名义 `100.00` 被放大为 `200.00`。
- **修改位置**：
  - `SignalPlanPoller.java:1039-1045`：恢复基线顺序——`planRisk = applyMaxNotionalToRisk(planRisk, subMaxNotional, ...)` 不再因 `applyConvergence` 跳过；随后乘 `sizeMultiplier`（0..1）。
  - `SignalPlanPoller.java:826-855`：收敛起点改为 `effectiveRiskPct = capRiskPct.min(build.planRiskPct())`（绝不高于基线口径，只缩小不放大）；若取整仍略超 `effectiveMaxNotional`，按既有 16 次 `1e-8` 递减直至满足上限；随后 `convergenceRejection` 判定。
  - `SignalPlanPoller.java:1267-1282`：`convergenceRejection` 新增显式后置校验 `after.result().notional() <= effectiveMaxNotional`，不满足时以 `LIMIT_NOT_MET ... 仍超过有效单笔上限 ...` 走可操作拒绝（连同既有 `QTY_ZERO` 与阻断检查说明），避免边缘取整留下超限计划。
  - REAL 渠道与反向待确认草稿仍不启用收敛（`applyConvergence = PAPER && !reversalManual`，未改）。
- **测试**（`SignalPlanPollerQuotaConvergenceTest.java`，真实 PG + 真实 Python 执行引擎）：
  - `halfSizePermissionWithSubscriptionMaxNotionalNeverEnlargesPlan`（:482）：权限 `BOTH_REDUCED sizeMultiplier=0.5` + 订阅 `maxNotional=200`，entry 100 / stop 98 / target 106 → `computed.notional=100.00`、`qty=1`、`convergence=null`、`FILLED`、现金/保证金一致（断言在 :496-510）。
  - `halfSizePermissionWithLayerQuotaConvergesBelowBaselineAndFills`（:511）：半仓 + 层级额度 240 → `convergence.reason` 含 `LAYER_CAP`、`effectiveMaxNotional=240.00`、最终名义 `240.00`（≤ 240 且 ≤ 半仓未收敛基线 250.00）、`FILLED`（:525-541）。
  - `halfSizePermissionWithTradeMaxNotionalConvergesAndFills`（:542）：半仓 + 交易 `maxNotionalPerOrder=200` → 收敛 200.00、`FILLED`（:556-572）。
  - 既有 7 用例全部保持通过（`m=1` 行为等价）；REAL 渠道不变用例通过。
- **先失败后通过基线**：`evidence/r36-baseline-fail-r36-1.txt`（HEAD=3161688，`Tests run: 3, Failures: 1`，`halfSizePermissionWithSubscriptionMaxNotionalNeverEnlargesPlan:498 [半仓 × 订阅上限 200：基线口径 100.00，不得放大到 200.00]`；半仓×层级/交易两个覆盖用例基线本就满足，作为回归覆盖保留）；修复后同 3 用例及全类 15/15 通过。
- **规格更新**：`docs/superpowers/specs/2026-12-09-trend-smc-signal-risk-design.md:375`（§18 追加 R36-1 口径更正，不改 R35 历史结论）。

### R36-2 修复要点（F-104，S1）

- **缺陷根因**：`reversal_pending_confirmation` 只在创建时置 `true` 无清除路径；每日计数查询只按 `false` 过滤而不判 `status='DRAFT'`，且 REAL 反向草稿同样打标，导致 PAPER 确认/拒绝/过期后永久不占 B23 3/3、REAL 每日上限被放宽。
- **修改位置**：
  - `SignalPlanPoller.java:893-901`：仅 `ctx.mode() == ExecutionChannel.PAPER` 时将反向等待确认草稿 `setReversalPendingConfirmation(true)`；REAL 反向草稿不置标记（保持基线），REAL 闸门顺序（每日上限/准入在前、反向平仓在后）不变。
  - `PositionPlan.java:199-207`：`moveTo(Status next)` 在 `next != DRAFT` 时清除 `reversalPendingConfirmation`，覆盖 approve / reject / execute / EXPIRED / reconciler 回退等所有状态迁移路径（全主代码状态迁移均走 `moveTo`）。
  - `PositionPlanRepository.java:60-74`：计数查询改为原生 SQL `countBySubscriptionIdAndCreatedAtBetweenExcludingDraftReversal`：`subscription_id = ? and created_at between ? and ? and not (reversal_pending_confirmation = true and status = 'DRAFT')`——只排除「`flag=TRUE` 且 `DRAFT`」的反向等待确认草稿；离开 DRAFT 后（即使迁移路径未清标记）也会被计入；不使用 `execution_note` 文案。REAL 草稿 flag=false 故继续计入。
  - `SignalPlanPoller.java:465-467`：`dailySignalCapRejection` 调用新查询。
  - V73 迁移与 `reversal_pending_confirmation` 字段保持不动（历史兼容）。
- **测试**（`SignalPlanPollerDailyCapReversalTest.java`，真实 PG + 真实 Python 执行引擎）：
  - `executedReversalDraftCountsTowardDailyCapInAutoMode`（:434）/ `...ManualMode`（:439）：2 条已有当日计划 + SELL 反向（先真实平旧仓 FILLED）生成草稿；`approve`+`execute` 后状态 EXECUTED、DB 标记 false，下一个 BUY 信号被 `PLAN_REJECTED` 影子 `DAILY_SIGNAL_LIMIT` 拦截（`runExecutedDraftRecheck` :443-452）。
  - `rejectedReversalDraftCountsTowardDailyCap`（:455）：`reject` 后状态 REJECTED、标记 false，同日第 4 个开仓被 `DAILY_SIGNAL_LIMIT` 拒绝（:458-463）。
  - `expiredReversalDraftCountsTowardDailyCap`（:467）：通过 `poller.useClock` 将时钟推进 25h 触发真实 `expireStaleSignalDrafts` → 状态 EXPIRED、说明含「过期」、标记 false，同日第 4 个开仓被 `DAILY_SIGNAL_LIMIT` 拒绝（:472-482）。
  - `realReversalDraftContinuesToCountTowardDailyCap`（:487）：REAL 交易 3 条反向草稿 DB 标记均为 false，按口径 SQL 计数为 3；恢复真实准入后第 4 个 BUY 信号在每日上限处被拦截（`PLAN_REJECTED` `DAILY_SIGNAL_LIMIT`），不进入真实准入（:487-540）。为使该用例在不开启真实提交开关、不触网的前提下覆盖 REAL 反向草稿分支，仅在该用例内用 `@MockitoSpyBean` 将 `RealExecutionAdmissionService.evaluatePlan` 临时返回 allowed、`PaperPositionService.closePositionShare` 临时无副作用返回；`finally` 与 `@AfterEach` 均 `Mockito.reset` 恢复真实实现（第 4 个 BUY 前已恢复；生产代码路径与真实 PG 均为真实实现，无真实交易所/测试网调用）。
  - 既有 6 用例（AUTO/MANUAL 3 计划先平旧仓后开仓 `DAILY_SIGNAL_LIMIT`、3 条 DRAFT 草稿不计入、D3 仅平本交易、REAL 闸门顺序）保持通过，共 11/11。
- **先失败后通过基线**：`evidence/r36-baseline-fail-r36-2.txt`（HEAD=3161688，`Tests run: 5, Failures: 5`；断言失败行：离开 DRAFT 标记应清除 :450×2、EXPIRED 断言 :479、REAL 草稿不应置标记 :512、REJECTED 断言 :462）；修复后 5/5 通过、全类 11/11 通过。
- **规格更新**：`docs/superpowers/specs/2026-12-09-trend-smc-signal-risk-design.md:387`（§19 追加 R36-2 口径更正，不改 R35 历史结论）。

### R36-3 修复要点（F-105，S2）

- **缺陷根因**：计划侧只读 `trade_tasks.maxNotionalPerOrder`，自动执行侧读 `execution_modes` 共享行（账户×策略×标的，不含周期）；`ExecutionModeService.upsert` 对 null/空白不清旧值，且 `/api/v1/execution-modes` PUT 可独立设置，导致计划/执行上限不一致仍被 `AUTO_LIMITED` 拒绝或过度收敛。
- **修改位置**：
  - `SignalPlanPoller.java:1026-1038`：有交易归因的 PAPER 信号计划解析与自动执行相同的生效模式行 `executionModeService.resolve(account.getId(), ctx.strategyId(), signal.getInstrumentId())`（账户 > 策略 > 标的回退，调用点 :1105-1111），取该行 `maxNotionalPerOrder` 与 `tradeTask.getMaxNotionalPerOrder()` 的较小者（任一为空取另一；均空不限）作为 `orderMaxNotional`，并入 `effectiveMaxNotional`（:1078-1080）；`computed.convergence` 追加记录 `tradeMaxNotionalPerOrder` / `executionModeMaxNotionalPerOrder` / `effectiveMaxNotionalPerOrder`（:1229-1235），便于追溯同源取值。
  - `ExecutionModeService.java:78-103,131-134`：新增 8 参数 `upsert(..., boolean clearMaxNotionalPerOrder, ...)` 重载；显式清空（true 且传入 null/空白）将 `maxNotionalPerOrder` 置空，false 保持旧语义；原 7 参数入口委托 `clear=false` 保持兼容。
  - `ExecutionModeController.java:71-82`：PUT 区分「key 缺省」（未提供，保持旧值）与「显式 null/空串」（清空旧值），传递 clear 标志；数值来源不变。
  - `TradeTaskService.java:774-787`（开启）与 `:1819-1833`（开启中编辑同步）：任务 `maxNotionalPerOrder` 为空时显式清空共享执行模式行旧值（`clear=true`），非空时写入任务上限并保持 `AUTO_LIMITED/AUTO/MANUAL` 与 `maxAutoOrdersPerDay` 解析语义不变；`disable` 路径与 `trade_tasks.maxNotionalPerOrder` 持久化语义未改。
  - `PositionPlanService.java:895-922` 的 `AUTO_LIMITED` 检查与既有断言未改；REAL 渠道行为不变。
  - **边界说明**：无交易归因的遗留订阅计划（`tradeTask == null`）保持既有 R35 口径（不纳入执行模式行上限），以保留既有 `SignalPlanPollerTest.rejectedAutoExecutionIsAttemptedExactlyOnce`（账户级 `AUTO_LIMITED max=1` 期望计划 DRAFT + `AUTO_REJECTED`）不回归；有交易归因的计划（含订阅导入交易）全部使用同源上限。
- **测试**（`SignalPlanPollerQuotaConvergenceTest.java`，真实 PG + 真实 Python 执行引擎 + 正式 HTTP API）：
  - `sharedExecutionModeRowHigherThenLowerLimitConvergesBothTasksToRowLimitAndFills`（:574）：同账户同策略同标的 15m(max 500) 先开启 → 5m(max 200) 后开启（共享行 200）；15m 计划按 min(500,200)=200 收敛并 `FILLED`，5m 计划 200 收敛并 `FILLED`（`runSharedRowOrder`/`assertSharedTaskPlanAndFill` :587-633）。
  - `sharedExecutionModeRowLowerThenHigherLimitConvergesBothTasksToEffectiveLimitsAndFills`（:581）：5m(200) 先开启 → 15m(500) 后开启（共享行 500）；5m 计划 min(200,500)=200 `FILLED`，15m 计划 min(500,500)=500 `FILLED`。
  - `executionModeApiLoweredLimitDrivesPlanConvergenceAndFills`（:636）：任务 max 500 开启后经 `PUT /api/v1/execution-modes` 把生效行改小为 200（`AUTO_LIMITED`, acknowledgedRisk=true）→ 计划 `effectiveMaxNotional=200`、`computed.convergence.executionModeMaxNotionalPerOrder=200.00`、`tradeMaxNotionalPerOrder=500.00`、名义 200.00、`FILLED`。
  - `executionModeApiExplicitNullClearsMaxNotionalAndPlanMatchesExecution`（:669）：API 设 200 后再次 PUT 显式 `"maxNotionalPerOrder":null` → 共享行上限为 null；计划按层级额度 1200 计算名义 1000.00、无收敛、`AUTO_LIMITED` 执行 `FILLED`。
  - `clearingTradeTaskMaxNotionalClearsSharedModeRowAndFills`（:705）：任务 max 500 + maxAutoOrdersPerDay=3 开启；PATCH 任务上限 500→300 后共享行同步 300；PATCH 任务上限为 null 后共享行清空为 null（无残留）；计划名义 1000.00、无收敛、`FILLED`。
  - 既有单任务 `tradeMaxNotionalPerOrderConvergesPlanAndFills`、其余 7 用例、`PositionPlanServiceTest` 34 用例与 `ExecutionMode*` 测试保持通过。
- **先失败后通过基线**：`evidence/r36-baseline-fail-r36-3.txt`（HEAD=3161688，`Tests run: 5, Failures: 4`；失败断言：`sharedExecutionModeRowHigherThenLowerLimit...:619` 共享行 200/任务 500 被 `AUTO_LIMITED` 拒绝「超出 AUTO_LIMITED 单笔名义上限 200.000...」、`executionModeApiLoweredLimit...:649`、`executionModeApiExplicitNull...:684`、`clearingTradeTaskMaxNotional...:716`；`sharedExecutionModeRowLowerThenHigher...` 基线按共享行 500 本就成立，作为覆盖保留）；修复后 5/5 及全类 15/15 通过。
- **规格/API 更新**：`docs/superpowers/specs/2026-12-09-trend-smc-signal-risk-design.md:389`（新增 §20 同源上限与清除语义）、`docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md:442`（PUT 清除语义与同源口径）。

## 四、干净树回归与验证证据（S_new=`a3949e6`，串行执行）

先失败基线证据（`/tmp/r36-baseline`，HEAD=`3161688`，生产代码未改，仅测试文件与 S_new 同内容）：

| 日志 | 命令（摘要） | 结果 | 关键断言行 |
|---|---|---|---|
| `evidence/r36-baseline-fail-r36-1.txt` | `PAPER_ENGINE_PYTHON=... mvn -o -B -pl tradepulse-bootstrap -Dtest=SignalPlanPollerQuotaConvergenceTest#halfSizePermissionWithSubscriptionMaxNotionalNeverEnlargesPlan+... test` | **Tests run: 3, Failures: 1**（业务断言；无编译/环境失败），EXIT=1 | `SignalPlanPollerQuotaConvergenceTest.java:498 [半仓 × 订阅上限 200：基线口径 100.00，不得放大到 200.00]` |
| `evidence/r36-baseline-fail-r36-2.txt` | `... -Dtest=SignalPlanPollerDailyCapReversalTest#executedReversalDraft... 等 5 个新方法 test` | **Tests run: 5, Failures: 5**，EXIT=1 | `:450 [离开 DRAFT 后反向等待确认标记应清除]`（AUTO/MANUAL）、`:462` reject、`:479` expire、`:512 [REAL 反向草稿不应置 PAPER 等待确认标记]` |
| `evidence/r36-baseline-fail-r36-3.txt` | `... -Dtest=SignalPlanPollerQuotaConvergenceTest#sharedExecutionModeRow... 等 5 个新方法 test` | **Tests run: 5, Failures: 4**，EXIT=1 | `:606->:619 [共享行 200 / 任务 500 的计划应自动成交而非被 AUTO_LIMITED 拒绝：自动执行被拒：超出 AUTO_LIMITED 单笔名义上限 200.000000000000000000]`、`:649`、`:684 [显式 null 应清空共享执行模式行旧上限]`、`:716 [清空任务上限应清除共享行残留值]` |

最终干净树 `/tmp/r36-clean`（detached `S_new=a3949e67e166f1a64d3da06ec7eab0b916f18a62`，`git status --porcelain` 每份日志运行前后均为 `[]`，仅在 `.gitignore` 忽略范围内准备 `apps/web/node_modules` 软链、`runtime/python/.venv/` 目录内 venv 条目软链（`00-worktree` 含 ignored 验证）与 `PAPER_ENGINE_PYTHON`；最终重跑开始于 23:14:43，详见 §六 B-03/B-04）全部日志归档于 `iterations/036/evidence/`，串行执行（同一时刻仅 1 个重型命令）：

| 日志 | 实际命令（摘要） | 结果 |
|---|---|---|
| `r36-final-00-worktree.txt` | `git rev-parse HEAD; git status --porcelain; git log -1; migration tail; toolchain check` | HEAD=`a3949e6...`、父=`94e4047...`、`is-ancestor` yes、迁移 73/73（尾 V73，无 V74）、`tradepulse_runtime` 来自 `/tmp/r36-clean/runtime/python`、`.venv` ignored=yes 且 worktree venv python 导入 clean 源码、porcelain before/after `[]`、EXIT=0 |
| `r36-final-java-targeted.txt` | `mvn -o -B -pl tradepulse-bootstrap -Dtest='SignalPlanPoller*,PositionPlanService*,PositionOrderRiskEvaluatorTest,RiskPrecheckServiceTest,ExecutionMode*,TradeTask*,AllocationCalculatorTest,PositionPlanLifecycleApiTest,保护/真实/迁移/paper/策略/告警等 29+ 类' test` | **Tests run: 742, Failures: 0, Errors: 0, Skipped: 0；BUILD SUCCESS；EXIT=0**（23:14:44–23:20:28，含 F43 3/3） |
| `r36-final-java-full.txt` | `mvn -o -B -pl tradepulse-bootstrap test` | **Tests run: 1641, Failures: 0, Errors: 0, Skipped: 0；BUILD SUCCESS；EXIT=0**（23:20:28–23:31:03；较第 35 轮 1628 +13 = 本轮新增用例） |
| `r36-final-pg-migrate.txt` | 临时容器 `tradepulse-r36-final-pg`（`--pull=never`，127.0.0.1 随机端口）逐条应用迁移 + 计数 + V73 列检查 | **migrations applied: 73 of 73；tables: 66；v73 column: `reversal_pending_confirmation:boolean:NO:false`；EXIT=0**（23:31:03–23:31:14） |
| `r36-final-r34-tests-pg.txt` | `PG_DSN=... pytest -q -rs -p no:cacheprovider tests/test_r33_ac7_evidence_export.py` | **21 passed in 29.46s；EXIT=0**（23:31:14–23:31:44） |
| `r36-final-python-full.txt` | `PG_DSN=... pytest -q -rs -p no:cacheprovider`（全量） | **1519 passed, 14 skipped, 35 warnings in 428.04s (0:07:08)；EXIT=0**（23:31:44–23:38:54） |
| `r36-final-web-tests.txt` | `node --experimental-strip-types --test tests/*.test.ts` | **tests 471 / pass 470 / fail 0 / skipped 1；EXIT=0**（23:38:54–23:38:57） |
| `r36-final-web-tsc.txt` | `./node_modules/.bin/tsc -b` | **EXIT=0**（无错误输出，23:38:57–23:39:13） |
| `r36-final-cleanup.txt` | `docker rm -f tradepulse-r36-final-pg` + `docker ps` + worktree porcelain | **docker rm EXIT=0；docker ps 仅剩既有 `tradepulse-paper-e2e-pg`；worktree porcelain `[]`**（23:39:13） |
| `r36-final-cleanup-worktree.txt` | `git worktree remove --force /tmp/r36-clean` + `git worktree list` + `docker ps -a --filter name=r36` | **remove EXIT=0；worktree list 仅主工作树；/tmp/r36-clean 不存在；r36 容器空；/tmp/r36-baseline 不存在**（23:39:44–23:39:45） |
| `r36-final-summary.txt` | 汇总行 | **SUMMARY targeted=0 java_full=0 r34=0 py_full=0 web_test=0 tsc=0**（EXIT 全部 0） |

### E2E 回归说明（未重跑）

- 本轮未修改 `scripts/e2e/macd_eth_paper_cross_check.py` 或 `scripts/e2e/` 下任何文件（S_new 10 文件不包含 scripts/e2e）；仅修改 `SignalPlanPoller`、`PositionPlan`/Repository、`ExecutionModeService`/Controller、`TradeTaskService` 与对应测试/规格，故按提示词 §六.4 不重跑完整 R35-4 E2E 隔离栈，沿用第 35 轮 R35-4 证据（`iterations/035/evidence/e2e-final/`，**不作为第 36 轮新 E2E 证据**）。
- 本轮 `3161688` 后改动仅影响 F-103（订阅上限/乘数/收敛）、F-104（反向草稿标记/每日计数）、F-105（执行模式行上限来源/清空）所指路径；E2E 6 个固定断言相关单测在 S_new 干净树定向回归中全部通过：
  1. `TAG_GOLDEN`（金叉 BUY→FILLED→多仓）：`SignalPlanPollerQuotaConvergenceTest#fiveMinuteAtrSignalConvergesToLayerQuotaAndFills`、`TradeTaskLegacyPlanOpeningApiTest#r12b2_freshOrderAfterResumeFillsByRealEngine` PASS；
  2. `TAG_DEAD`（持多死叉→平多 FILLED、不自动开空、反向草稿 DRAFT）：`SignalPlanPollerDailyCapReversalTest#autoReversalDraftsDoNotCountTowardDailyCap`、`manualReversalDraftsDoNotCountTowardDailyCap`、`SignalPlanPollerTest#closeOppositeLongOnlyClosesOwnTradeShare` PASS；
  3. `TAG_LAYER`（最小信号默认 ATR 止损按层级额度收敛并 FILLED）：`SignalPlanPollerQuotaConvergenceTest#fiveMinuteAtrSignalConvergesToLayerQuotaAndFills` PASS；
  4. `TAG_MAX`（`maxNotionalPerOrder=200` 收敛 ≤200 并 FILLED）：`SignalPlanPollerQuotaConvergenceTest#tradeMaxNotionalPerOrderConvergesPlanAndFills` 与 `halfSizePermissionWithTradeMaxNotionalConvergesAndFills` PASS；
  5. `TAG_DAILY`（同日第 3 条开仓计划后反向先平多、开仓影子 `DAILY_SIGNAL_LIMIT`）：`SignalPlanPollerDailyCapReversalTest#autoReversalClosePrecedesDailyCapAndOpeningPartIsRejected`、`manualReversalClosePrecedesDailyCapAndOpeningPartIsRejected`、`reversalClosesOnlyOwnTradeShareWhenDailyCapIntervenes` PASS；
  6. `TAG_FRESH`（信号新鲜度 ≤300s）：`SignalPlanPollerTest#staleSignalIsSkipped`、`staleSignalDraftExpiresButManualPlanSurvives` PASS（`SignalPlanPollerTest` 34/34）。
- 本轮未启动隔离栈，因此无新的 `ss` 连接采样（未启动则按提示词 §六.5 如实说明）；测试与回归期间零外网见 §二。

## 五、修改文件（S_new `a3949e6`，10 files）

| 文件（绝对路径以仓库根为基准） | 说明 | SHA-256 |
|---|---|---|
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java` | R36-1 顺序/收敛/后置校验；R36-2 仅 PAPER 标记 + 新计数查询；R36-3 同源上限解析 | `e37473322ccd22dc4daa96e6994a73ddc7f60b2ad11398c7115805d851f95e28` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/domain/PositionPlan.java` | R36-2 `moveTo` 离开 DRAFT 清除标记 | `425174a09a7b403db778b161f83c89df4d1a3433d475682285767fb3ca52162f` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/repo/PositionPlanRepository.java` | R36-2 新计数查询 `ExcludingDraftReversal`（原生 PG SQL） | `f3c73328b39860ab342b598dfa3246fd8997acbec71c81ad6659eb8c5da266fa` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/ExecutionModeService.java` | R36-3 `upsert` 显式清空重载 | `8fa996d97ff3b446f56e57f31819e84a5e68a207102b7bf9492ce4d529dde708` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/api/ExecutionModeController.java` | R36-3 PUT 区分未提供与显式 null/空串 | `26f67d20b0db044f834d260aaa6418b0b5c2d5dae10b54f734b2e7ab1dfb5ec6` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java` | R36-3 开启/编辑同步显式清空空任务上限 | `435492c8c1c5c0829acb48da889f4f940f3ba2da031ae8a9deea13e4a6488446` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerQuotaConvergenceTest.java` | R36-1 3 用例 + R36-3 5 用例 + MockMvc/辅助（7→15 用例） | `62484df9a1895a1fe7e5fbdeff5bc09886befbd778d6dd505f1911e87969364b` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerDailyCapReversalTest.java` | R36-2 5 用例 + 真实 PG/REAL 夹具（6→11 用例） | `06962a48c92ee302b2bed793384f651eb3f00f3701808a85c0d3e633d86fd013` |
| `docs/superpowers/specs/2026-12-09-trend-smc-signal-risk-design.md` | §18 R36-1 更正、§19 R36-2 更正、新增 §20 R36-3 口径（仅追加） | `b0522bce9ae46b28cd1e0e1468f426942e0f33442ccede049d872eac1ac45903` |
| `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` | PUT `maxNotionalPerOrder` 清除语义与计划/执行同源说明 | `5fba263aee5a08072b275a9db0c033bb7548f0e90d504d0717b4ae79d1decda7` |

- 批次文档（随 R1 报告提交推送）：`iterations/036/implementation-report.md`、`iterations/036/evidence/*`、`state.yaml`。
- 未触碰：`iterations/035/` 及更早文档/证据、`history`、`plan.md`、V73 及更早迁移；未跟踪用户文件 `docs/issues/2026-12-24-pir-2026-12-13-001-regression-audit.md` 与 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt` 保持未跟踪未提交。

## 六、后台任务与子代理台账

| 编号 | 类型 | 目的及写入范围 | 启动时间 | 预计耗时 | 状态 | 结果核对与证据位置 |
|---|---|---|---|---|---|---|
| B-01 | 前台验证（无子代理） | 实现/编译/开发期定向测试（主工作区，仅临时 target 与 /tmp 日志） | 22:26 | 约 25 分钟 | 已完成 | 定向 26/26 + 391/391 PASS；`/tmp/r36-dev-*.log` |
| B-02 | 前台验证（无子代理） | 基线 `3161688` 独立 worktree `/tmp/r36-baseline` 先失败取证 | 22:52 | 约 2 分钟 | 已完成，worktree 已回收 | `evidence/r36-baseline-fail-r36-{1,2,3}.txt` |
| B-03 | 后台命令（无子代理） | 首次 S_new 干净 worktree `/tmp/r36-clean` 串行回归（Java 定向/全量、PG 迁移、R34 带 PG、Python 全量、web+tsc、清理）；定向运行 23:03 结束，F43 3 用例因 worktree 内固定 `.venv` 路径缺失报工具链错误（非业务断言失败），23:13 主动停止 | 22:56 | 约 17 分钟 | 已停止（TaskStop，23:13）；输出已被 B-04 覆盖 | TaskStop 确认；F43 单类复验 23:14:33 3/3 PASS（`/tmp/r36-f43-check.log`） |
| W-01 | 后台等待（只读） | 等待首次 `r36-final-summary.txt` 出现并输出汇总；不写业务文件 | 22:58 | 至回归结束 | 已停止（TaskStop，23:13，随 B-03 收口） | 无遗留 |
| B-04 | 后台命令（无子代理） | 最终 S_new 干净 worktree `/tmp/r36-clean` 串行全量回归（Java 定向/全量、PG 迁移、R34 带 PG、Python 全量、web+tsc、清理） | 23:14:43 | 约 25 分钟 | 已完成（exit 0，23:39:45） | `evidence/r36-final-*.txt`、`r36-final-summary.txt`、`r36-final-cleanup-worktree.txt` |

- 本轮未创建子智能体（无 implementer/Explore 分发）；无遗留后台任务或临时容器/worktree（B-03/W-01 已于 23:13 停止，B-04 已退出，隔离 PG 容器与 `/tmp/r36-clean` 已回收）。`PIR-Inflight: []`。

## 七、未运行项、限制与未验证项

- **未运行完整 R35-4 E2E 隔离栈**：理由见 §四（本轮未改 `scripts/e2e/`，仅后端 F-103/F-104/F-105 路径；沿用第 35 轮证据且不冒充第 36 轮新证据）；未启动隔离栈故无新的连接采样。
- **AC-7 仍 UNVERIFIED**：真实 Testnet/Demo 外部前提与另行书面授权不变；用户 2026-12-24 指示「AC-7 本次先不做，记录一下，等其他全部完成后再做」，本轮及后续计划内轮次不派工 AC-7；本批整体 AC 状态不由本轮改变（仍为 AC-1/2/3/5/6 PASS、AC-4 FAIL、AC-7 UNVERIFIED，整体 5/7，待 A 复核）。
- **真实凭据 / 真实交易所或测试网**：均未触及（见 §二); 真实执行开关与保护开关保持默认关闭，不授权真实使用；未读取真实资金。
- **F-100（交易方向约束）** 仍待用户裁决；**F-102（MACD 策略模板）** 留待计划内下一轮；本轮不涉及。
- **R36-3 边界说明**：无交易归因遗留订阅计划（`tradeTask == null`）保持既有 R35 口径不纳入执行模式行上限，以保留既有 `SignalPlanPollerTest.rejectedAutoExecutionIsAttemptedExactlyOnce` 断言（计划 DRAFT + `AUTO_REJECTED`）；有交易归因的计划（含订阅导入的交易）均使用同源上限。未修改 REAL 渠道任何闸门/计数/收敛/反向草稿行为（F-104 恢复 REAL 反向草稿计数至基线；F-105 仅在 PAPER 计划收敛生效）。
- **数值/并发限制**：R36-1 收敛循环沿用 16 次 1e-8 递减并新增显式 `LIMIT_NOT_MET` 拒绝；F-105 计划侧解析执行模式行与执行期检查之间仍存在配置并发修改窗口（若期间 API 改小上限，执行期仍会按既有 `AUTO_LIMITED` 检查拒绝，未在计划阶段预知未来变更），不改变既有风控口径。
- **R35-4 既有脚本小项**（`--scenario full` SKIPPED 语义、9 次 RESET 副作用、worktree 头标签等）不在本轮范围，未处理。
- **A 第 35 轮 §五 其他建议**（`reversalManual` 草稿确认后额度重算等）不在本轮范围，未处理。
- 未运行项：无其它未运行检查；所有必跑项见 §四（web 测试与 `tsc -b` 亦在 S_new 干净树实跑）。

## 八、需主会话 A 复核/裁决事项

- 无超出派工范围、需要主会话拍板的冲突或公共接口决策；请重点复核：
  1. R36-1 半仓×订阅上限/层级/交易三组测试与基线对比数值（`100.00` vs 基线 `200.00`；层级 `240.00` ≤ `250.00`）；
  2. R36-2 新查询 `not (reversal_pending_confirmation = true and status = 'DRAFT')` 与 `moveTo` 清标记双重保证、REAL 反向草稿计数恢复基线；
  3. R36-3 计划/执行同源上限（任务 × 生效执行模式行取小）、`upsert` 显式清空与 TradeTask 开启/编辑同步清除语义，以及无交易归因遗留路径边界；
  4. 干净树日志头/计数与 `r36-final-summary.txt`、基线先失败日志均为业务断言失败。
