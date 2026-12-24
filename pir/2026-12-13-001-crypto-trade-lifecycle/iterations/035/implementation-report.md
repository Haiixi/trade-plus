# 实施报告

## 状态
COMPLETED
PIR-Iteration: 35
PIR-Checks: {"R35-1":"PASS","R35-2":"PASS","R35-3":"PASS","R35-4":"PASS"}
PIR-Inflight: []
PIR-Evidence: {"R35-1":"evidence/r35-final-java-targeted.txt","R35-2":"evidence/r35-final-java-targeted.txt","R35-3":"evidence/r35-final-web-tests.txt","R35-4":"evidence/e2e-final/evidence.json"}

- 真实终态：COMPLETED（第 35 轮缺陷修复 R35-1..R35-3 与目标场景回归 R35-4 已完成并自验，`READY_FOR_REVIEW / IMPLEMENTING`，等待 A 独立复核；不是 A 已验收，不是可上线）。
- 任务：`2026-12-13-001-crypto-trade-lifecycle`，第 35 轮（针对第 34 轮评审补充报告 `iterations/034/review-supplement-001.md` 的 F-98/F-99/F-101 与目标场景复核）。
- 执行者：B（实施者）；本报告由 B 撰写，源码/测试/文档/证据均已完成自验。
- 派工提示词：`iterations/035/repair-prompt.md`（`Prompt status: READY`，`PIR-Iteration: 35`，`PIR-Required: ["R35-1","R35-2","R35-3","R35-4"]`）。
- 来源评审：A 第 34 轮评审补充报告 `iterations/034/review-supplement-001.md`（结论 `CHANGES_REQUESTED`，AC-4 改判 FAIL，F-98/F-99 阻断，F-101 随本轮修复，F-100 待用户裁决，F-102 留待计划内下一轮）。
- 送审源码：`31616888c656fac0b4fedf55336762441eb3c442`（S_new；见 §一）；报告/证据/state 提交：`7c395b328b7e73836f0c3fc6288b8af0fe93e433`（R1；随后 R2 仅更新本行以记录 R1 的提交 SHA，当前 HEAD 为 R2，见交付说明）。
- **本轮不解锁真实交易**：AC-7 保持 `UNVERIFIED`；真实执行开关与保护开关默认关闭，不授权真实使用；本轮全部测试与隔离栈实跑零外网、零真实凭据。

## 一、送审范围、Git 与时间

### 1.1 Git 与工作区

- 仓库：`/root/workspace/projects/trade-pulse`；分支 `features/261213-trend-smc-full-chain`；远端 `origin`（`git@gitee.com:tp_6/trade-pulse.git`）。
- 开工前拉取（2026-12-24T13:18:50+08:00 左右）：`git pull --ff-only` 返回 `Already up to date.`；拉取前/后 HEAD 均为 `7e42d13387c5f1dcee4de7f9328c70ee2d6154da`（A 第 34 轮评审补充 + 第 35 轮派工提交），与远端 `refs/heads/features/261213-trend-smc-full-chain` 一致。
- 本轮在 `7e42d13` 之上提交并推送 4 个源码提交（全部推送至 `origin/features/261213-trend-smc-full-chain`，无强推、无变基）：
  1. `3db5512be40c6a989ddea9557d630c897d310729`（2026-12-24T14:33:11+08:00）`fix(r35): PAPER quota convergence, reversal close before daily cap, account wizard flow (R35)` — 14 files +3977/−73（R35-1/R35-2 生产代码与测试、V73 迁移、R35-3 web、spec 文档、R35-4 脚本初版）。
  2. `c293675763cebc6d36a01ea13298613e175eed40`（2026-12-24T15:08:15+08:00）`fix(r35): ingest warmup candles before creating trade task in E2E script` — E2E 脚本顺序修正（预热先于建交易）。
  3. `a6c384b62da063bff83cda5b228675760201bf88`（2026-12-24T15:13:03+08:00）`fix(r35): choose boundary window so warmup candles are closed before ingest` — E2E 脚本合法边界窗口。
  4. `31616888c656fac0b4fedf55336762441eb3c442`（2026-12-24T15:58:38+08:00，**S_new**）`fix(r35): reset account risk state via formal kill-switch API after reversal close in E2E` — E2E 脚本在反向平仓后经正式业务入口 RESET 账户风险状态。
- 推送核对：`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 返回 `31616888c656fac0b4fedf55336762441eb3c442`，与本地 HEAD 一致。
- 源码提交范围（`git diff --numstat 7e42d13..3161688`）：**14 files changed, 4095 insertions(+), 73 deletions(-)**，全部在 `allowed_paths` 内、无 `pir/` 进入源码提交。`3db5512` 之后三次提交只改 `scripts/e2e/macd_eth_paper_cross_check.py`（累计 +177/−59）；生产 Java/迁移/测试/web 代码自 `3db5512` 起未变。
- 被审源码基线（父提交）：`7e42d13387c5f1dcee4de7f9328c70ee2d6154da`；`git merge-base --is-ancestor 7e42d13 HEAD` 成立。
- 干净树证据：`/tmp/r35-clean` 为 S_new 的独立 detached worktree，最终回归日志 `git rev-parse HEAD` = `31616888c656fac0b4fedf55336762441eb3c442`、`git status --porcelain` 运行前后均为 `[]`；临时 worktree 已删除（`git worktree list` 仅主检出）；临时容器 `tradepulse-r35-final-pg`、`tradepulse-r35-e2e-pg` 均删除，`docker ps` 仅剩既有 `tradepulse-paper-e2e-pg`（未触碰）；主栈 jar 未触碰（mtime 仍 12-24 00:40）。
- 未触碰：`iterations/034/` 及更早历史文档、`history`、`plan.md` 已裁决结论、`iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`（保持未跟踪未提交）、主栈（8080/8091/5432）、旧隔离栈（18080/18091/55432）、部署克隆 `/root/workspace/projects/trade-pulse-deploy`。

### 1.2 时间与预估

- A 派工预估：约 **240 分钟（170–330 分钟）** 有效工作。
- B 开工：**2026-12-24T13:20:00+08:00**（`state.yaml` 更新为 `phase: IMPLEMENTING` / `status: IMPLEMENTING` / `iteration: 35`）；开工预估确认 A 区间：**约 240 分钟（170–330 分钟）**（含实时 5m K 线隔离栈验证与干净树全量回归）。
- 主要节点（+08:00）：
  - 13:20–14:33 实施实现、开发期自验与基线先失败取证（T-01 implementer 13:22–14:20；主会话 14:21–14:33 复跑新测试与定向回归；源码 `3db5512` 14:33 提交推送）。
  - 14:35–15:00 干净树 `3db5512` 串行全量回归（Java 定向 527、Java 全量 1628、PG V1..V73 73/73、R34 带 PG 21、Python 全量 1519/14skip、web 470+1skip、tsc EXIT=0）。
  - 15:01–15:13 隔离栈 E2E 试跑 1–2 轮（脚本时序/边界窗口问题提前结束）并修正提交 `c293675`、`a6c384b`。
  - 15:13–15:42 隔离栈 E2E 第 3 轮（bar#1–bar#4 全 PASS，bar#5 被既有「连亏 2 笔冷静期」拦截）→ 脚本改用正式 RESET 入口，提交 `3161688`（S_new）。
  - 15:59–16:35 隔离栈 E2E 第 4 轮（`S_new=3161688`）**全部 264 项断言 PASS**，连接采样 1055 次/loopback 13756/non-loopback 0，隔离栈 down 回收。
  - 16:35–16:59 最终 `S_new=3161688` 干净树串行回归（全部 EXIT=0）。
  - 16:59–17:17 证据归档、报告撰写、state 更新与提交。
- 结束：**2026-12-24T17:17:00+08:00**（本报告落盘时间；随后 R1 提交、R2 补记 R1 SHA）。
- 有效工作：**约 237 分钟**（13:20 → 17:17，含实施、开发期自验、多轮隔离栈 E2E 调试与实跑、两次干净树串行回归、证据归档与报告）；其中等待子代理/后台任务约 95 分钟（T-01 实施 13:22–14:20 主会话并行只读核对约 58 分钟；E2E 实时 5m 节奏等待约 75 分钟；串行回归前台/后台等待约 25 分钟，部分与文档工作重叠）。
- 预估 vs 实际：实际约 237 分钟，落在 A 的 170–330 分钟区间内，无需超时预警；比 A 中值 240 分钟少约 3 分钟。主要耗时去向：实现与开发期测试约 70 分钟、E2E 脚本三轮返工 + 四轮隔离栈实跑约 70 分钟、干净树回归约 45 分钟、证据/报告/收尾约 20 分钟。

## 二、是否触及真实凭据 / 真实交易所 / 其它外网（逐项如实）

1. **真实凭据：否。** 未使用、读取或回显任何真实 Deepcoin 凭据或用户凭据。测试仅使用仓库既有假值/夹具；隔离 PostgreSQL 使用随机 throwaway 口令（`openssl rand -hex 12`，仅存在于运行时环境变量，未写入任何日志/证据；证据中 `PG_DSN` 已 `<redacted>`，扫描 `password|token|secret|Authorization|Bearer` 在 `e2e-final/evidence.json` 中 0 命中，`e2e-run.txt` 0 命中）；E2E 使用脚本随机生成的注册用户邮箱/口令（仅测试账号，非真实凭据）。
2. **真实交易所或测试网：否。** 未向 Deepcoin 或任何交易所真实/测试网端点发起请求；未发送任何真实下单/撤单/触发单/设置杠杆/保证金/持仓模式/划转请求；未读取真实资金。全部 HTTP 仅指向 `127.0.0.1` 隔离栈（18108/18109 与本地 PostgreSQL 55435），交易所相关回归测试仅使用本地回环 `FakeDeepcoinServer`/`FakeAdmissionServer` 替身。
3. **其它外网：证据运行期间 0 次（隔离栈进程）。**
   - `evidence/e2e-final/connections-observed.txt`：对隔离栈 4 个进程（Java 809533、runtime 810071、strategy runner 810354、execution engine 810373）做 **1055 次**连接采样（每 2 秒 `ss -tnpH state established`，`r35-conn-sampler.py`）：`loopback_connections=13756`、`non_loopback_connections=0`、`peers={}`。
   - 开发期/干净树 Java 与 Python 测试也仅连 `127.0.0.1` 假服务与本地 PG 容器；证据日志中出现的 `https://javadoc.io`（Mockito 警告文本）、`https://docs.pytest.org`（pytest 警告页脚）、`https://github.com`（npm 更新提示）、`http://cwiki.apache.org`（Maven 日志）均为工具链提示文本，未作为网络请求访问（本轮测试/脚本进程无对应外连）。
   - 为交付要求执行了 `git push origin features/261213-trend-smc-full-chain`（Gitee 远端，交付操作，不属于测试/脚本进程，不涉及真实 Deepcoin 凭据）。

## 三、本轮必达项自验结果

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R35-1（F-98，AC-4）PAPER 计划阶段按有效单笔最大名义收敛 | `mvn -o -B -pl tradepulse-bootstrap -Dtest=SignalPlanPollerQuotaConvergenceTest test`（真实 Testcontainers PG + r12b2 真实 Python 执行引擎）；E2E T1/T2/T3 | **PASS**：7 用例全过（5m/30m 层级额度收敛 FILLED；`maxNotionalPerOrder=200` 收敛 FILLED；`riskPct=0.3` 不回归；额度不足拒绝含上限+建议；`maxAutoOrdersPerDay` 不放宽；REAL 渠道整单拒绝不走收敛）；E2E 实测 t1 `LAYER_CAP 744.67→240.00`、t3 `MAX_NOTIONAL_PER_ORDER 744.67→200.00` 均 FILLED，持仓名义 ≤ 额度 | PASS | `evidence/r35-final-java-targeted.txt:820`（7/7）；`evidence/r35-dev-pass-r35-1.txt`；`evidence/e2e-final/e2e-run.txt:58,84,309-312` |
| R35-2（F-99，AC-4）反向平仓先于每日上限，草稿结构化排除 | `mvn -o -B -pl tradepulse-bootstrap -Dtest=SignalPlanPollerDailyCapReversalTest test`；E2E bar#6 | **PASS**：6 用例全过（AUTO/MANUAL 当日 3 计划+持多→先平仓 FILLED、开仓部分 `PLAN_REJECTED` `DAILY_SIGNAL_LIMIT`；3 条反向草稿后第 4 个开仓信号可执行；D3 仅平本交易；REAL 闸门顺序不变）；E2E 同日第 3 条开仓计划后 bar#6 反向信号先平多 FILLED、无新计划、影子 `DAILY_SIGNAL_LIMIT: 3/3` | PASS | `evidence/r35-final-java-targeted.txt:811`（6/6）；`evidence/r35-dev-pass-r35-2.txt`；`evidence/e2e-final/e2e-run.txt:284,313` |
| R35-3（F-101，AC-1 相关）自有账户新建向导死路 | `node --experimental-strip-types --test tests/*.test.ts` + `tsc -b`（干净树）；新纯函数 6 用例 | **PASS**：纯函数 `accountCreateFlow.ts` 6 用例全过；既有未提交弹窗改动纳入版本控制并由纯函数驱动；web 全量 `470 pass / 0 fail / 1 skipped`（471 总数，较基线 +6 新用例）；`tsc -b` EXIT=0 | PASS | `evidence/r35-final-web-tests.txt:2836-2841`；`evidence/r35-final-web-tsc.txt`；`evidence/r35-dev-web-tests.txt` |
| R35-4（AC-3/AC-4）MACD 金叉买/死叉卖 × ETH 永续 × 模拟账户端到端 | 干净树隔离栈：`paper_lifecycle_env.sh up` + `python3 scripts/e2e/macd_eth_paper_cross_check.py --scenario full --execution-mode AUTO --bars 6` | **PASS**：264 项断言全过、0 失败；固定断言 6 组全 PASS（金叉 BUY→FILLED→多仓；持多死叉→平多 FILLED、不自动开空、反向草稿 DRAFT；最小信号默认 ATR 止损按层级收敛并 FILLED；`maxNotionalPerOrder=200` 收敛 ≤200 并 FILLED；同日第 3 条开仓计划后反向信号先平多、开仓部分 `DAILY_SIGNAL_LIMIT` 影子；信号新鲜度 ≤300s）；零外网采样 non-loopback=0 | PASS | `evidence/e2e-final/e2e-run.txt:308-317`；`evidence/e2e-final/evidence.json`；`evidence/e2e-final/connections-observed.txt` |

### R35-1 修复要点（F-98）
- 修改位置：
  - `SignalPlanPoller.java:812-854`：PAPER 渠道（非反向待人工确认草稿）计算收敛前后 `Calculation`，把有效单笔最大名义折算为隐含风险百分比（8 位向下取整，只缩小不放大），复用 `PositionPlanService.computeForPoller`（`PositionPlanService.java:132-138`）走同一 `PositionCalculator` 计算链，最多 16 次 1e-8 收紧直到名义 ≤ 上限；计划内 RISK/MARGIN/RR/MIN 校验基于收敛后的数量。
  - `SignalPlanPoller.java:1001-1095`：`buildPlanRequest` 在 `applyConvergence` 时以与预检 `OrderRiskEvaluator`→`AllocationCalculator.checkOpen` 一致的口径计算 `equity`、`used`（绑定资金桶：`equity=allocatedAmount`、`used=usedNotionalByAllocation` 归当前周期档层级；无桶：`equityOf(account)`/`usedByLayer(account)`），用 `AllocationCalculator.snapshot` 取 `layerRemaining` 与 `totalRemaining` 的较小者，与交易 `maxNotionalPerOrder`、订阅执行配置 `maxNotional` 三者取小为 `effectiveMaxNotional`，原因码 `LAYER_CAP`/`POSITION_CAP`/`MAX_NOTIONAL_PER_ORDER`/`SUBSCRIPTION_MAX_NOTIONAL`。
  - `SignalPlanPoller.java:877-891`：`computed.convergence` 记录 `converged=true, reason(s), layer, layerCap, layerRemaining, totalRemaining, effectiveMaxNotional, beforeQty, afterQty, beforeNotional, afterNotional, beforeRiskPct, afterRiskPct`；`executionNote` 写入含层级、剩余额度、上限、收敛前后名义的说明；`trade_task_logs` 写入 `EVENT_PLAN_CONVERGED`（`TradeTaskLog.java:42`）。
  - `SignalPlanPoller.java:1179-1255`：`ConvergenceInfo` 与 `convergenceRejection`；无法收敛（数量 0 / 低于最小量 / 非额度类阻断）时计划阶段拒绝，`PLAN_REJECTED` 影子原因写明上限、本单名义与可行调整（降低交易 `riskPct`、策略携带更宽止损；`:1254`）。实测拒绝示例：`LAYER_CAP: 有效单笔名义上限 40.00（层级 SATELLITE 剩余额度 40.00）；收敛前名义 800.00 → 收敛后名义 40.00（数量 0.4）；QTY_ZERO 收敛后数量为 0...；建议降低交易 riskPct 或让策略携带更宽止损`。
  - REAL 渠道不适用收敛（`applyConvergence = PAPER && !reversalManual`，`:812`），仍整单走既有准入；`maxAutoOrdersPerDay` 语义不变。
  - 反向待人工确认草稿不做计划阶段收敛（`reversalManual` 时跳过）：平仓单建了但旧仓未成交释放额度，若按当前剩余额度收敛会把草稿打成拒绝；人工确认执行时仍走预检权威额度校验。
  - 文档：`docs/superpowers/specs/2026-12-09-trend-smc-signal-risk-design.md:362`（§18）、`docs/superpowers/specs/2026-12-08-strategy-capital-allocation-design.md:124`（§12，仅追加）。
- 测试（`SignalPlanPollerQuotaConvergenceTest.java`，真实 PG + 真实 Python 执行引擎，7 用例）：
  - `fiveMinuteAtrSignalConvergesToLayerQuotaAndFills`（:192）：计划 `computed.convergence.reason=LAYER_CAP`、上限 240.00、`layerRemaining=240.00`、收敛前 744.67 → 收敛后 240.00（`:208`、`:465-480`）；订单 `FILLED`（`:216`）；持仓名义 ≤ 240（`:223`）；现金/保证金一致（`:494`）。
  - `thirtyMinuteAtrSignalConvergesToLayerQuotaAndFills`（:231）：INTRADAY 2% 风险同样收敛并 `FILLED`、持仓名义 ≤ 240（`:246`、`:256`、`:260`）。
  - `tradeMaxNotionalPerOrderConvergesPlanAndFills`（:268）：交易 `maxNotionalPerOrder=200` → `reason` 含 `MAX_NOTIONAL_PER_ORDER`、计划名义 ≤ 200 且 `FILLED`（`:282`、`:291`）。
  - `riskPctPointThreeKeepsLegacySizingAndFills`（:299）：`riskPct=0.3` 不触发收敛（`convergence` 为 null，`:320`）、风险预算 3.0、名义 72.00、`FILLED`（`:326`）。
  - `quotaTooSmallForMinPositionRejectsWithActionableReason`（:334）：额度 40.00 不足最小仓位 → 无计划、影子 `PLAN_REJECTED`，原因含 `LAYER_CAP`、上限 `40.00`、`800.00`、`MIN_QTY`、`riskPct`、`更宽止损`（`:365-366`）。
  - `maxAutoOrdersPerDayStillLimitsAutoExecution`（:373）：每日自动执行上限语义不变。
  - `realChannelStillRejectedByAdmissionWithoutConvergence`（:411）：REAL 渠道整单拒绝，不写收敛记录。

### R35-2 修复要点（F-99）
- 修改位置：
  - `SignalPlanPoller.java:321-381`：PAPER 闸门顺序改为 权限 → 结构化 → 冷却期 → **本交易反向自有持仓平仓**（`closeOppositeLong`，`:327`；D3 `trade_task_id` 仅本交易）→ **每日开仓上限**（`:334`）→ 建计划/草稿；`REVERSAL_CLOSE_FAILED` 仍记 `PLAN_REJECTED` 影子并停止开新仓（`:328-332`）。REAL 渠道保持旧顺序（每日上限/准入在前、反向平仓在后，`:372-380`），不改 REAL 行为。
  - `SignalPlanPoller.java:455-470` 与 `PositionPlanRepository.java:59-64`：每日上限计数改用 `countBySubscriptionIdAndCreatedAtBetweenAndReversalPendingConfirmationFalse`（仅计 `reversal_pending_confirmation = FALSE` 的计划），不使用 `execution_note` 文案匹配。
  - `PositionPlan.java:154-160`：新增 `@Column(name="reversal_pending_confirmation", nullable=false) private boolean reversalPendingConfirmation = false;`。
  - `SignalPlanPoller.java:893-898`：反向草稿设置 `setReversalPendingConfirmation(true)` 与说明「反向信号：已平旧仓，等待人工确认开新仓（P0 只平不开）」。
  - `V73__position_plan_reversal_pending.sql`：追加 `ALTER TABLE position_plans ADD COLUMN reversal_pending_confirmation BOOLEAN NOT NULL DEFAULT FALSE`、部分索引 `ix_position_plans_subscription_created_open` 与列注释；不改 V72 及更早迁移，存量行默认 FALSE。
  - 文档：`docs/superpowers/specs/2026-12-09-trend-smc-signal-risk-design.md:376`（§19 B23 口径，仅追加）。
- 测试（`SignalPlanPollerDailyCapReversalTest.java`，真实 PG + 真实 Python 执行引擎，6 用例）：
  - `autoReversalClosePrecedesDailyCapAndOpeningPartIsRejected` / `manualReversalClosePrecedesDailyCapAndOpeningPartIsRejected`（:175/:180，共用 `runCapReversalScenario` :184）：当日已有 3 条开仓计划且本交易持多 → SELL 信号 → 平仓单先创建（`closeOrdersOfTask(...).hasSize(1)`，`:197`）、数量 2、`CLOSE`（`:199-203`）；无新开仓计划（`:205`）；影子 `PLAN_REJECTED` 且 `reasonDetail` 含 `DAILY_SIGNAL_LIMIT`（`:208-209`）；真实执行引擎成交 `FILLED`（`:214`）、持仓与未成交单清零（`:215-217`）。
  - `autoReversalDraftsDoNotCountTowardDailyCap` / `manualReversalDraftsDoNotCountTowardDailyCap`（:224/:229，共用 `runDraftExclusionScenario` :233）：3 条反向草稿后第 4 个开仓信号仍进入计划（`:270`）；AUTO 下 `EXECUTED`、订单成交、建立 1 笔持仓（`:273-279`）；MANUAL 下 `DRAFT` + `MANUAL` 影子（`:281-284`）；并查库断言 3 条草稿 `reversal_pending_confirmation=true`、普通开仓计划为 `false`（`:288-297`）。
  - `reversalClosesOnlyOwnTradeShareWhenDailyCapIntervenes`（:304）：D3 回归，同账户同标的另一交易的持仓不被平（`:330-333`），开新仓仍受每日上限约束。
  - `realChannelKeepsExistingGateOrder`（:341）：REAL 渠道闸门顺序不变，上限先于反向平仓，不生成平仓单、持仓不动，影子 `DAILY_SIGNAL_LIMIT`（`:392-398`）。
  - 合法 `reversal_pending_confirmation` 迁移列由 V73 提供（干净树全新 PG 73/73 已验，见 §四）。

### R35-3 修复要点（F-101）
- 修改位置：
  - 新增 `apps/web/src/features/accounts/accountCreateFlow.ts`（:12-56）：`AccountCreateStep`/`AccountCreateFlowState`、`initialAccountCreateFlow`（:20）、`selectAccountCategory`（:25）、`selectAccountMode`（:34）、`canGoNextAccountCreate`（:42，`step===2 && category==='OWN'`）、`goNextAccountCreate`（:46，OWN 第 2 步 → `PAPER` 第 3 步）、`goBackAccountCreate`（:52，第 3 步统一回第 2 步、第 2 步回第 1 步）。
  - `apps/web/src/features/accounts/components/AccountCreateModal.tsx:20-27,59,116-135,617-621`：改为引用纯函数并用 `flow` 状态驱动；第 2 步渲染「上一步」，OWN 渲染「下一步」，第 3 步「上一步」回第 2 步；保留原工作区未提交改动的行为（未重写）。
  - 新增 `apps/web/tests/accountCreateFlow.test.ts`（6 用例，`:15-66`）：初始流程；OWN 第 2 步可前进到第 3 步且模式 `PAPER`（`:19-28`）；CRYPTO 选 `PAPER`/`LIVE` 进入第 3 步（`:30-42`）；第 2 步「上一步」回第 1 步并保留类别（`:44-49`）；第 3 步「上一步」回第 2 步（`:51-62`）；`A_SHARE` 选择被忽略（`:64-67`）。

### R35-4 脚本与实跑
- 新增 `scripts/e2e/macd_eth_paper_cross_check.py`（1938 行）：只走正式 HTTP API（注册 → 两类模拟账户 → `GET /api/v1/custom-indicators/builtins/MACD/template` 复制内置 MACD 为自定义指标（名称取 `suggestedName`）→ MACD 金叉买/死叉卖 PYTHON 策略（不向 `ctx["indicator"]` 传参，使用默认 12/26/9）→ 在 `BINANCE:SWAP:ETH-USDT` 5m 建交易并开启 → 签名 HMAC 投递构造 K 线），不读写数据库、不代填信号。参数化 `--strategy-mode {minimal,explicit-stop}` / `--risk-pct` / `--max-notional-per-order` / `--execution-mode {AUTO,MANUAL}` / `--scenario {full,single}` / `--bars` / `--strategy-source` / `--out` / `--dry-run` / `--min-lead-sec`（:1151-1186）。`--dry-run` 离线复算交叉/ATR/收敛前提（`evidence/r35-4-dry-run.txt`，`DRY-RUN OK`）。
- 默认 full/AUTO 三任务：T1 `OWN/PAPER/CRYPTO` + 最小信号（ATR 回退止损，默认交易参数）；T2 `CRYPTO/PAPER/BINANCE` + 显式 5% 止损/15% 止盈；T3 `OWN/PAPER/CRYPTO`（独立账户 own2，避免同账户 `ORDERS_PER_DAY` 低风险 5 笔限制）+ 最小信号 + `maxNotionalPerOrder=200`。319 根预热 + 基准 K 线（close 3000）+ 6 根 5m 锯齿（3060/2940 交替）。
- 脚本三处时序/风控细节在隔离栈实跑中逐轮修正（均为脚本问题，非生产代码缺陷）：
  1. 预热 K 线须先入库创建标的、再建交易（`c293675`，修复 `POST /api/v1/trade-tasks 404 标的不存在`）。
  2. 边界选择须满足 `min_lead_sec ≤ lead ≤ BAR-5s`（295s），保证最后一根预热 K 线已收盘（`a6c384b`，`choose_boundary_window` :183；修复 `candles[118] is not a closed 5m candle`）。
  3. 既有「LOW 连亏 2 笔→4 小时冷静期」会在两次亏损平仓后拦截下一次开仓（bar#5 失败，见 `evidence/e2e-run3-failed-bar5/e2e-run.txt`），脚本在每根反向平仓后调用正式业务入口 `POST /api/v1/risk/kill-switch?accountPublicId=<uuid>` `{"action":"RESET"}` 重置连亏起点/冷静期（`3161688`，`:1755-1770`；共 9 次 RESET，均 status=200 killed=false cooldownUntil=null；不改任何限额、不读写数据库）。
- 第四轮 E2E 结果（`S_new=3161688`，2026-12-24T15:59:03–16:35:13 +08:00，B=2026-12-24T08:05:00Z）：exitCode 0，durationSec 2142.0，**264 项断言 0 失败**，6 项固定断言全 PASS（`evidence/e2e-final/e2e-run.txt:308-317`；`evidence/e2e-final/evidence.json`）：
  - bar#1 GOLDEN(3060)：t1/t2/t3 BUY LONG OPEN FILLED；t1 收敛 `LAYER_CAP 744.67→240.00`（qty 0.07843137），t3 收敛 `MAX_NOTIONAL_PER_ORDER 744.67→200.00`（qty 0.06535947），t2 显式止损名义 200 无收敛（qty 0.06535947）。
  - bar#2 DEAD(2940)：三任务 SELL LONG CLOSE FILLED；反向开仓 DRAFT 待人工确认（`reversal_plan_waits_manual` :105，`reversal_draft_computed` :106）；无影子；RESET ×3。
  - bar#3 GOLDEN(3060)：三任务 BUY LONG OPEN FILLED（t1 557.21→240.00，t3 557.21→200.00，t2 200）。
  - bar#4 DEAD(2940)：三任务 SELL LONG CLOSE FILLED + 反向草稿；RESET ×3。
  - bar#5 GOLDEN(3060)：三任务 BUY LONG OPEN FILLED（t1 445.15→240.00，t3 445.15→200.00；第 3 条开仓计划）。
  - bar#6 DEAD(2940)：三任务 SELL LONG CLOSE FILLED；开新仓部分无计划，影子 `PLAN_REJECTED` `DAILY_SIGNAL_LIMIT: 3/3`（`:284`）；RESET ×3。
  - 终态：现金 own 9971.7647068（t1）、crypto 9976.4705908（t2）、own2 9976.4705908（t3）；任务均 RUNNING enabled=true ordersCount=6 blockedCount=1；counts signals 6 / plans 5 / orders 6 / fills 6 / positions 0 / shadow-orders 1。
- **先失败后通过基线证据**：新增 `SignalPlanPollerQuotaConvergenceTest`（7 用例）在未改生产代码的 `7e42d13` 基线上 `Tests run: 7, Failures: 4`（`fiveMinuteAtr...`、`thirtyMinuteAtr...`、`tradeMaxNotionalPerOrder...` 期望 `EXECUTED` 实际 `DRAFT`；`quotaTooSmall...` 期望拒绝实际落计划），证据 `evidence/r35-baseline-fail-r35-1.txt`；新增 `SignalPlanPollerDailyCapReversalTest`（6 用例）在基线上 `Tests run: 6, Failures: 5`（AUTO/MANUAL 平仓单 `Expected size: 1 but was: 0`、草稿排除、D3 平仓单 0；`realChannelKeepsExistingGateOrder` 通过），证据 `evidence/r35-baseline-fail-r35-2.txt`。修复后同命令分别 `Tests run: 7, Failures: 0`、`Tests run: 6, Failures: 0`（`evidence/r35-dev-pass-r35-1.txt`、`evidence/r35-dev-pass-r35-2.txt`、`evidence/r35-main-verify-new-tests.txt` 13/13）。

## 四、干净树回归与验证证据（S_new=3161688，串行执行）

最终干净树 `/tmp/r35-clean`（detached `S_new=3161688`，`git status --porcelain` 每份日志运行前后均为 `[]`，隔离 jar 在干净树内构建，04 号构建日志 `BUILD SUCCESS`）全部日志与脚本归档于 `iterations/035/evidence/`：

| 日志 | 实际命令（摘要） | 结果 |
| --- | --- | --- |
| `r35-final-00-worktree.txt` | worktree/HEAD/迁移证明（S=3161688） | HEAD=`31616888...`，73 个迁移，`V73 present: yes`，porcelain 空，EXIT=0 |
| `r35-clean-04-build-jar-final-Snew.txt` | 干净树 `mvn -o -B -pl tradepulse-bootstrap -DskipTests package` | `BUILD SUCCESS`（隔离 jar 在 `/tmp/r35-clean/.../target/`，主栈 jar 未触碰） |
| `r35-final-java-targeted.txt` | `mvn -o -B -pl tradepulse-bootstrap -Dtest=<29 个定向类> test`（R35 新类 + poller/plan/risk/task/paper/real/保护/迁移/告警） | **527 passed, 0 failed, 0 skipped**，`BUILD SUCCESS`，EXIT=0；其中 `SignalPlanPollerDailyCapReversalTest` 6/6、`SignalPlanPollerQuotaConvergenceTest` 7/7（:811/:820） |
| `r35-final-java-full.txt` | `mvn -o -B -pl tradepulse-bootstrap test` | **1628 passed, 0 failed, 0 skipped**（基线 1615 + 13 新用例），`BUILD SUCCESS`，EXIT=0 |
| `r35-final-pg-migrate.txt` | 一次性 `postgres:16-alpine` + 全部迁移 psql | **73/73 applied**（含 V73），66 tables，`v73 column: reversal_pending_confirmation:boolean:NO:false`，EXIT=0；容器已删 |
| `r35-final-r34-tests-pg.txt` | `PG_DSN=... pytest -q -rs tests/test_r33_ac7_evidence_export.py` | **21 passed in 26.92s**，EXIT=0 |
| `r35-final-python-full.txt` | `PG_DSN=... pytest -q -rs -p no:cacheprovider`（全量） | **1519 passed, 14 skipped, 35 warnings in 423.96s**，EXIT=0；14 skipped 与第 34 轮同集合（11 跨语言驱动 + 2 策略跑者 + 1 chart_smc_realdata） |
| `r35-final-web-tests.txt` | `node --experimental-strip-types --test tests/*.test.ts` | **tests 471 / pass 470 / fail 0 / skipped 1**（基线 465/464/0/1 + 6 新用例），EXIT=0 |
| `r35-final-web-tsc.txt` | `./node_modules/.bin/tsc -b` | EXIT=0 |
| `r35-final-summary.txt` | 汇总行 | `SUMMARY targeted=0 java_full=0 r34=0 py_full=0 web_test=0 tsc=0` |
| `r35-final-run-clean.sh` | 上述串行回归脚本原件（含 `set -u`、日志头/尾、`PG_PASSWORD=$(openssl rand -hex 12)`） | 已归档 |
| `e2e-final/e2e-run.txt`、`e2e-final/evidence.json` | 隔离栈 `paper_lifecycle_env.sh up` + `macd_eth_paper_cross_check.py`（full/AUTO/6 bars） | **RESULT: PASS**，264 断言 0 失败，6 固定断言 PASS，EXIT=0（`:315-317`） |
| `e2e-final/connections-observed.txt` | 隔离栈 4 进程连接采样（2s 间隔） | samples=1055，loopback_connections=13756，**non_loopback_connections=0**，peers={} |
| `e2e-final/env-up.txt` / `env-down.txt` | 隔离栈拉起与回收（独立容器 55435、Java 18108、runtime 18109） | UP_RC=0 / DOWN_RC=0；容器删除、端口释放 |
| `e2e-final/run-e2e.sh`、`r35-conn-sampler.py`、`sampler.txt` | E2E 运行器与采样器原件 | 已归档 |
| `e2e-run3-failed-bar5/*` | 第 3 轮 E2E 失败现场（bar#5 被既有连亏冷静期拦截） | 中间尝试，非 PASS |
| `r35-clean-*`（00–03、targeted/full/pg/python/r34/web/tsc） | 首轮干净树 `3db5512` 回归（生产代码与 S_new 相同，仅 E2E 脚本后续修改） | 同为 527/1628/73/21/1519+14skip/470+1skip/tsc EXIT=0 |
| `r35-dev-*`、`r35-main-verify-new-tests.txt`、`r35-baseline-fail-*` | 开发期自验、主会话复跑、基线先失败证据 | 见 §三 |

- **未运行项及原因**：
  - 真实 Deepcoin Testnet/Demo 下单/真实网络：本轮明确禁止，AC-7 外部前提与授权要求不变，保持 UNVERIFIED。
  - `--execution-mode MANUAL` 的隔离栈 E2E 实跑：仅 Java 单测覆盖 MANUAL 场景（R35-2 `manualReversalClosePrecedesDailyCap...`、`manualReversalDraftsDoNotCount...`）；脚本支持该参数但本轮未实跑。
  - `vite build`、eslint：本轮未改动构建配置，未运行。
  - 30m/1h/4h/1d 的隔离栈实跑：仅有 Java 单测覆盖 30m（INTRADAY 风险 2%）收敛成交；更高周期未实跑。
  - 真实行情下的策略收益/回撤：不在本轮（仅为机制与记账正确性回归）。
- **限制/未验证项**：
  - E2E 用按 MACD 公式构造的 K 线验证机制与记账正确性；真实行情下成交频率、滑点与盈亏不在本轮范围；PAPER 成交按信号 K 线收盘价、手续费 0，结果偏乐观（既有行为）。
  - 脚本在每根反向平仓后调用正式 `kill-switch RESET` 仅为规避既有「LOW 连亏 2 笔→冷静期」规则（同一脚本内多次往返必亏），不是生产行为变更；该规则本身行为未改。
  - 既有观察（非本轮缺陷）：自动执行被拒/每日上限拒绝仅在计划备注、任务日志与影子页签展示，交易列表仍 RUNNING；F-100（空仓死叉自动开空）待用户裁决；F-102（无 MACD 策略模板）留待计划内下一轮。

## 五、修改文件

| 相对路径 | 修改归属及内容 | 文件 SHA-256（S_new=3161688） |
|---|---|---|
| `apps/web/src/features/accounts/accountCreateFlow.ts` | 新增：新建账户向导步骤流转纯函数（R35-3） | `12b12c3de97eb53e7bcda7855f62df98ce837b095fa5385bc81b621b68480f8e` |
| `apps/web/src/features/accounts/components/AccountCreateModal.tsx` | 改为调用纯函数，保留原未提交行为（R35-3） | `f3583ea03110ee279ce670be09bc8403a7b91bc09975e9ef522cf21d82ebd833` |
| `apps/web/tests/accountCreateFlow.test.ts` | 新增：6 用例覆盖 OWN/CRYPTO/回退/忽略 A_SHARE（R35-3） | `ad9745d030affd8a9b43354502de0d4a434afae159b74b1f809489a37540b7da` |
| `docs/superpowers/specs/2026-12-08-strategy-capital-allocation-design.md` | 追加 §12 R35-1 层级额度收敛口径 | `56fdcb82a9046315e476b2dccf9c3c092bdb1e5dca33cd8e76d68c2702c197f5` |
| `docs/superpowers/specs/2026-12-09-trend-smc-signal-risk-design.md` | 追加 §18 R35-1、§19 R35-2/B23 口径 | `0914bf1f7dcb4325c97ab95459cf9d0c6f75b99655e3b9f69b0b05b5954e3cec` |
| `scripts/e2e/macd_eth_paper_cross_check.py` | 新增：MACD 金叉买/死叉卖 × ETH 永续 × PAPER 端到端脚本（R35-4） | `4cf0dca58cd787632a0b48146049631586a5920b44c7a43d69a32a3965ad6aac` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/domain/PositionPlan.java` | 新增 `reversalPendingConfirmation` 字段（R35-2） | `9cdbc71f2b7f060259d644a01b19328ee44ce17bbbd488e3a9e4d62953940ebd` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/repo/PositionPlanRepository.java` | 新增排除反向草稿的每日计数查询（R35-2） | `28e18140a13a1c2ba70b344e934efed479c7ef748af953cddb71505b042e050e` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java` | 新增 `computeForPoller`（R35-1） | `b3523dc24f8b39531649052311fd7b1835e0ec85a5605b80e1a6a93dabff8226` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java` | R35-1 收敛与有效上限、R35-2 闸门顺序与结构化标记（+338/−62） | `f8676a11ac3e653601d85fe5b4c69e0b600f17827d755897e24334572b6c598c` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/domain/TradeTaskLog.java` | 新增 `EVENT_PLAN_CONVERGED` | `27ad46deb66f2a78887b5dee0d56297daf81fe842863589a3f7288ee86fa60d3` |
| `tradepulse-bootstrap/src/main/resources/db/migration/V73__position_plan_reversal_pending.sql` | 新增 V73：`position_plans.reversal_pending_confirmation` + 索引 | `00ba4421f3074f7eb9d597c59108b73685cf07a100c93e6f5ac4dc50a50a43f6` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerDailyCapReversalTest.java` | 新增：R35-2 真实 PG + 真实 Python 执行引擎测试（6 用例） | `54a84d4c4958e9b1c75ad9a4527793a0b0c0f4e1dff407f965f141361a571a40` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerQuotaConvergenceTest.java` | 新增：R35-1 真实 PG + 真实 Python 执行引擎测试（7 用例） | `35518a42ba3c11389dc3c9622dd5b3ea6c38d42f8320e122755021271fa1ee53` |

- 批次文档（随本轮报告提交推送）：`iterations/035/implementation-report.md`、`iterations/035/evidence/*`、`state.yaml`。
- 未触碰：`iterations/034/` 及更早历史文档、`history`、`plan.md` 已裁决结论、`iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`（保持未跟踪）。

## 六、后台任务与子代理台账

| 编号 | 类型 | 目的及写入范围 | 启动时间（+08:00） | 预计耗时 | 状态 | 结果核验与证据 |
|---|---|---|---|---|---|---|
| T-01 | 子代理（implementer） | 实现 R35-1/2/3/4 源码与测试；写入 `tradepulse-bootstrap/`、`apps/web/`、`docs/superpowers/specs/`、`scripts/e2e/`，基线证据写 `/tmp/r35-evidence/` | 13:22 | 60–120 分钟 | 已回收（14:20） | 主会话核对 `git diff --numstat`（14 files +3977/−73）与 diff；复跑新测试 13/13 PASS；主栈 jar mtime 未变 |
| T-02 | 子代理（implementer） | 修复 E2E 脚本顺序（预热先于建交易）、边界窗口、平仓后正式 RESET；只写 `scripts/e2e/macd_eth_paper_cross_check.py` | 15:05 / 15:13 / 15:55 等轮次 | 5–10 分钟/次 | 已回收 | 主会话审阅 diff 并跑 `--dry-run`/`--help`/`py_compile`；三轮修复已分别提交 `c293675`、`a6c384b`、`3161688` |
| B-01 | 后台命令（主会话） | 干净树 `3db5512` 串行回归（Java 定向/全量、PG 迁移、R34 带 PG、Python 全量、web+tsc） | 14:35 | 约 25 分钟 | 已回收（14:58 exit 0） | `evidence/r35-clean-*.txt` |
| B-02 | 后台命令（主会话） | 隔离栈 E2E 试跑 1–3 轮与最终第 4 轮（`S_new=3161688`）+ 连接采样 + `down` 回收 | 15:01 / 15:09 / 15:13 / 15:59 | 1–40 分钟/轮 | 已回收（第 4 轮 16:35 exit 0；隔离栈已 down） | `evidence/e2e-final/*`；失败轮次留存 `evidence/e2e-run3-failed-bar5/*` |
| B-03 | 后台命令（主会话） | 最终 `S_new=3161688` 干净树串行回归 | 16:35 | 约 25 分钟 | 已回收（16:59 exit 0） | `evidence/r35-final-*.txt`、`r35-final-summary.txt` |
| W-01/W-02 | 等待轮询（后台 until grep） | 只读等待 E2E/回归输出，不写业务文件 | 15:14 / 15:20 等 | - | 已回收/已停止 | 无遗留 |

交接时无运行中的后台任务或子代理；临时容器/worktree 已清理；`PIR-Inflight: []`。

## 七、相对于提示词的偏离

- 无范围或验收标准偏离。脚本侧为实现 R35-4 实跑所做的三处时序/风控细节修正（预热先于建交易、合法边界窗口、平仓后调用正式 `kill-switch RESET` 规避既有连亏冷静期）均在 `scripts/e2e/` 允许路径内，已分别提交并在 §三说明；未改任何生产风控规则、限额或 REAL 渠道行为。
- 未新增数据库迁移之外的 schema 变更：仅追加 V73（符合「如需迁移仅追加 V73+」）。
- 脚本 T3 使用独立自有账户 own2（而非与 T1 共用同一账户）：同一低风险账户 `ORDERS_PER_DAY=5` 会限制第 6 笔订单，故按任务隔离账户；不改变断言口径。

## 八、未解决问题与风险

- AC-7（真实 Testnet/Demo）仍 `UNVERIFIED`：外部环境、测试账户/资产、凭据注入与书面授权前提不变，不授权真实使用。
- F-100（空仓死叉在 AUTO 下自动开空）待用户裁决，本轮不处理，不新增交易方向约束。
- F-102（无 MACD 策略模板 / runner 无内置 MACD）留待计划内下一轮候选。
- 既有规则「LOW 连亏 2 笔→4 小时冷静期」在脚本多次往返场景中会拦截后续开仓；本轮仅用官方 RESET 入口在测试脚本中重置，未改该规则。若产品上希望「金叉买、死叉卖」在连续亏损后仍能继续交易，需要用户/产品另行裁决（与 F-100 同类的产品语义问题）。
- 自动执行被拒、每日上限拒绝等「不会成交」的原因仍只在计划备注/任务日志/影子页签展示（非阻断建议，见第 34 轮补充报告 §六）。

## 九、建议评审重点

- R35-1 收敛口径是否与 `OrderRiskEvaluator`→`AllocationCalculator.checkOpen`（含 `POSITION_CAP`/`ABSOLUTE_CAP`）完全一致；三处上限（层级/总池、交易 `maxNotionalPerOrder`、订阅 `maxNotional`）取小与只缩小不放大；负向拒绝文案是否可操作；REAL 渠道是否保持原行为。
- R35-2 闸门顺序（PAPER 先平后上限、REAL 不变）与 V73 结构化标记（`reversal_pending_confirmation`）的迁移安全性与计数口径（MANUAL/AUTO 普通计划仍计入、反向草稿排除）。
- R35-4 脚本的时序处理（319 预热、合法边界窗口、RESET 仅用于避免既有连亏冷静期）与 264 项断言、零外网采样结果；脚本 `--dry-run` 与 `--help`。
- R35-3 纯函数抽取与组件接入是否保持原未提交改动行为、是否有回归测试覆盖。
