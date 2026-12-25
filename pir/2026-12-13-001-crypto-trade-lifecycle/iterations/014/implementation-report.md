# 实施报告

## 状态
COMPLETED

## 摘要

第 14 轮是 F-13 的缺陷修复（R14-1 → R13-2 / AC-4，交付优先级 P0，步骤 4 修复 1 项，计划新增 0 项）。要关闭的现象是：策略连续报错被 runner 自动暂停（`status=ERROR`、`error_count≥5`）之后，交易运行诊断仍称最新 K 线「已评估，未触发信号（无触发）」，与同一响应里的 `STRATEGY BLOCK「策略状态为 ERROR，不会产生新信号…」` 自相矛盾。

- **修复前实测到的缺口**（`evidence/r14-0-repro-before.txt`）：隔离栈（第 13 轮 jar）上，策略经正式 API 暂停为 PAUSED 后，以及把本脚本自建的策略在隔离库写成与 runner `bump_error` 第 5 次报错等价的状态（`status=ERROR`、`error_count=5`、`last_error`）后，`GET /api/v1/trade-tasks/{publicId}/diagnosis` 的 `SIGNAL` 都是 `INFO「行情正常：最新 K 线 … 已评估，未触发信号（无触发）」`，而同一响应的 `STRATEGY` 是 `BLOCK「策略状态为 PAUSED / ERROR，不会产生新信号…」`。同一脚本在同一标的、策略 ACTIVE 时给出的是正常文案（HEALTHY），说明问题只出在策略非 ACTIVE 的分支。
- **修复（Java，只读聚合内）**：`TradeTaskDiagnosisService.diagnose` 加载策略后计算 `strategyMissing`、`strategyNotRunning`、`strategyDownReason`（「交易关联的策略不存在」或「策略未在运行（状态 <status>）」）。`SIGNAL` 在「未收盘且无信号」之后、`runnerPending` 之前新增 WARN 分支「<strategyDownReason>，不会评估新的 K 线」，并按事实强弱追加三种后缀；`RUNNER` 的 `runnerPending` 分支与 `CANDLE` 的陈旧分支在策略非 ACTIVE 时改为归因到策略状态；`STRATEGY`、`STRATEGY_ERROR` 与全部 ACTIVE 分支不动。不加表、不加采集，不改引擎、策略调度、开仓校验或资金路径，不改 Web。
- **验证**：单元测试 23 个（新增 6 个）、接口层 10 个（新增 1 个，MockMvc + Testcontainers）、`TradeTaskApiTest` 36 个共 69 个全部通过，主会话在一次性副本复跑一致；一次性副本上的 9 组变异全部被预期用例检出。隔离栈部署新 jar 后，同一命令的修复后复测显示 PAUSED 与 ERROR 下 `SIGNAL` 为 `WARN「策略未在运行（状态 …），不会评估新的 K 线；最新 K 线 … 未产生信号」`；真实链路探测 128 项全部通过（指标改名后连续 5 根 5m K 线收盘报错，由 runner 自动暂停为 ERROR，诊断不再称「已评估 / 无触发」；PAUSED 同样；恢复后下一根新鲜 K 线正常评估并成交 1 张）；真实组件页面回放 34 项全部通过（两处非 ACTIVE 诊断在真实组件 `TradeDetail` 上显示「不会下单」状态卡片，`SIGNAL` 条为「注意」、`STRATEGY` 条为「阻断」，卡片内没有「已评估」「无触发」）。源码已提交并推送（7f81c12153eb58414798fcb06046b0f86e738341）。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：原始基线 `be198625602b82572dfd27949afd4f08a233f338`；本轮代码基线为第 13 轮送审源码提交 `76b9ec006502ab096e857765c9fc4d5a30d6bad4`。接手时 HEAD 为 `fcf22a73f8225dc29ea3749ebcb06a75612a95a3`（A 的第 13 轮评审提交；相对 `76b9ec0` 只多两个批次文档提交，无代码变化），与 `origin` 同名分支一致（`evidence/r14-0-main-takeover.txt`）。
- 当前版本：`7f81c12153eb58414798fcb06046b0f86e738341`（本轮 5 个源码 / 测试 / 文档文件）。已推送：`git push origin features/261213-trend-smc-full-chain` 为快进 `fcf22a7..7f81c12`，`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` = `7f81c12153eb58414798fcb06046b0f86e738341`，见 `evidence/r14-1-main-post-commit.txt`。本报告、`state.yaml` 与 `iterations/014/evidence/` 全部证据在其上的批次文档提交里入库：提交无法包含自己的提交号，所以 `workspace.current_revision` 指向源码提交 `7f81c12153eb58414798fcb06046b0f86e738341`；送审时工作区里没有未提交的源码文件，`current_dirty_files` 为空。
- 已有未提交文件：接手时 `git status --porcelain` 只有本轮证据目录（`iterations/014/evidence/`，接手核验自身写入），无他人在途改动。
- 本任务负责的修改文件：5 个代码 / 测试 / 文档文件（均为已跟踪文件的修改），`iterations/014/evidence/` 目录，以及 `state.yaml` 与本报告。`apps/web/`、`runtime/python/`、`scripts/e2e/`、`tradepulse-bootstrap/scripts/` 本轮无改动。
- 生成的 PIR 文档：`iterations/014/implementation-report.md`（本文件）、`iterations/014/evidence/`（文件清单与 SHA-256 见 `evidence/r14-1-main-evidence-digests.txt`）、`state.yaml`；`iterations/014/repair-prompt.md` 由 A 生成，未改。

## 修改文件

表中 SHA-256 为送审时文件内容的字节摘要（与源码提交内的内容一致）。

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java` | B（Java 实施者，+35 / −3）：`diagnose` 新增 `strategyMissing` / `strategyNotRunning` / `strategyDownReason`；`SIGNAL` 新增非 ACTIVE 的 WARN 分支；`RUNNER` 的 `runnerPending` 分支与 `CANDLE` 的陈旧分支在策略非 ACTIVE 时归因到策略状态；只读，不新增依赖 | `d6023cb290d55268a3790755c96c1887ceb0debabc14b88f5b8460111b1adb29` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/service/TradeTaskDiagnosisServiceTest.java` | B：新增 6 个用例（ERROR 自动暂停、PAUSED 与 DISABLED、进度落后归因、行情陈旧归因、策略不存在、恢复 ACTIVE 后正常文案），既有 17 个未改 | `3c45a619482f1d3b297fcfbfa8d37bc483993ae4507e58506faadb3aa703043b` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeDiagnosisRuntimeStateApiTest.java` | B：新增 `r14a_nonActiveStrategyDoesNotClaimEvaluation`（接口层：策略置 ERROR / `error_count=5` 后读诊断，再置 PAUSED 读诊断），既有 9 个未改 | `e5b9fef3469006c40c3b6fe5544b8c0295accc3bfffbb6fc987f22b7d1d8ab33` |
| `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` | B（Java 实施者 + 主会话）：「交易运行诊断的运行态口径」一段追加「（2026-12-18，第 14 轮补充）」，写明非 ACTIVE 时 `CANDLE` / `RUNNER` / `SIGNAL` 的分支、文案与顺序，并说明 runner 进度行按标的记录、`SIGNAL` 的「已评估」只在策略 ACTIVE 时依据进度给出 | `3a5c52f33981fe05fed45f829cbc6a1bac7d0d4e04b2205cfdd3ce44384313ad` |
| `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` | B（Java 实施者 + 主会话）：诊断接口一段追加同样的第 14 轮补充 | `e11d0eefc75612018b2794a6e48d746ed9dfda3d88783dac331610644e7befcd` |
| `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/014/evidence/`（目录） | B（主会话 / 探测脚本与页面回放脚本实施者）：接手核验、修复前现状与修复后复测、红绿测试、主会话复跑与变异检查、构建、部署、smoke、真实链路探测脚本与输出、页面回放、收尾核对；逐文件 SHA-256 见 `r14-1-main-evidence-digests.txt` | 目录无单一摘要 |
| `pir/2026-12-13-001-crypto-trade-lifecycle/state.yaml` | B（主会话）：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`artifacts.implementation_report`、A 向 `next_action`、`workspace.current_*` | `f65550c7ff53f621b16993432e5e30f9edab1dc6b28de1fcd83ad73619b27cf9`（随实施报告的提交入库，位于源码提交之上） |

## 关键决策

- **按「策略是否在运行」统一处理，而不是只给 ERROR 打补丁。** 让 `SIGNAL` 落入「已评估…（无触发）」的不是某个状态值，而是「`runnerInPlace` 且未按陈旧处理」这个条件不看策略是否还能评估。所以修复点是引入 `strategyNotRunning`（策略不存在或状态不是 ACTIVE），对 PAUSED、DISABLED、ERROR、不存在一视同仁；变异检查 m2（只把 ERROR 当作未运行）会让 PAUSED / DISABLED 的三个用例失败。
- **阻断原因只由 `STRATEGY` 承担，`SIGNAL` 用 WARN 解释「为什么最新 K 线没有信号」。** `STRATEGY` 已经是非 ACTIVE 时唯一的 BLOCK（带出 `last_error`）；`SIGNAL` 若也升为 BLOCK 会出现两条互相重复的阻断说明。WARN 加「处理原因并重新启用策略后，才会评估新收盘的 K 线」的提示，与 `STRATEGY` 的「到策略页处理报错或重新启用策略」一致。
- **`SIGNAL` 的后缀按事实强弱分三种，不在没有证据时断言「未被评估」。** 进度落后（`runnerPending`）时 runner 确实没处理这根 K 线，说「最新已收盘 K 线 … 未被评估」；进度已追平时只说明 runner 处理过这根 K 线——策略可能是在它停止前评估了这根 K 线（此时说「未被评估」是错的），也可能是停止之后由 runner 空处理推进的进度——所以只说「最新 K 线 … 未产生信号」（两种情况下都属实，且不含「已评估」「无触发」）；追平且该 K 线有信号时说「在策略停止前已触发信号（side）」。前缀「策略未在运行（状态 X），不会评估新的 K 线」在三种情况下都成立。
- **`RUNNER` 与 `CANDLE` 同步归因。** 策略非 ACTIVE 时，进度落后不再说「策略运行器中断、启动中或写入失败后待重试」（那是给 ACTIVE 策略的 runner 故障口径），改为「未被处理：<strategyDownReason>，策略运行器不会评估它」；行情陈旧不再说「策略在等待行情」。`runnerSkippedStale` 分支、「没有 K 线」分支与其余 ACTIVE 文案不变。
- **ACTIVE 的文案与判定未改。** `strategyErrored`（ACTIVE 且 `error_count > 0`）的 `STRATEGY_ERROR WARN` 与 `SIGNAL INFO「最新 K 线 … 已处理：策略报错，未产生信号」`、进度到位时的「已评估，未触发信号（无触发）」、`STALE_SIGNAL`、`LAST_REJECTION`、`TODAY_ORDERS` 都保持第 13 轮口径；变异检查 m5（ACTIVE 报错时退回「无触发」）与 m6（把 ACTIVE 但有报错计数的策略误报为未运行）各被 2 个用例检出（既有的 `activeStrategyWithErrorWarnsStrategyErrorAndSignalErrored` 与新增的 `reactivatedStrategyResumesNormalWording`）。
- **更正第 13 轮实施报告第 111 行。** 旧报告写「进度行只在评估成功或冷启动跳过时前进；策略报错时不前进」，与实测相反。正确口径：runner 的 `handle_candle` 只在事件被跳过（取数窗口里没有这根 K 线）时返回 `None`；策略 `on_bar` 报错时捕获异常、`bump_error` 后继续，仍返回已处理根数，`app.py` 因此照常调用 `record_runner_progress`，进度行在报错的 K 线上同样前进（第 13 轮证据 `r13-2` 的 pathA-error cursor=1797516900、pathB-error cursor=1797517800，以及本轮探测 K3–K7 的进度行 `last_id`）。所以诊断发现策略报错靠的不是「进度落后」，而是 `strategies.error_count / last_error`：策略仍 ACTIVE 时 `SIGNAL` 在进度到位的分支里给出「策略报错，未产生信号」；自动暂停为 ERROR 后，修复前同一分支给出「已评估…（无触发）」（即 F-13），修复后由 `STRATEGY BLOCK` 与新的 `SIGNAL WARN` 一致说明。另外，该标的没有 ACTIVE 策略时收盘事件处理完同样推进进度（`handle_candle` 返回 0）——进度行按标的而非按策略记录，进度到位不代表该策略评估过这根 K 线，这也是 `SIGNAL` 的「已评估」结论只在策略 ACTIVE 时依据进度给出的原因。按提示词要求，旧报告文件未改。
- **真实链路证据两种方式都用了。** 修复前的现状与修复后的同命令复测用提示词允许的第二种方式：对隔离库里本脚本自建的策略做一次与 `bump_error` 等价的状态写入（单条 `UPDATE strategies … WHERE public_id = … AND status = 'PAUSED'`，前后各一次只读查询留证，随后经正式 API 恢复并关闭交易）；修复后的主证据用第一种方式：真实链路上指标改名后连续 5 根 5m K 线收盘报错，由 runner 自己把策略置为 ERROR。
- **探测断言按实际进度状态自洽，不把「进度落后」写死。** 探测脚本实施者核对 runner 源码后指出：策略 PAUSED / ERROR 后投递的 K 线，runner 仍会推进进度行。脚本因此对每个非 ACTIVE 观察点读取只读 SQL 的进度行，落后时断言 `RUNNER WARN` + `SIGNAL「未被评估」`，追平时断言没有「策略运行器中断」的 `RUNNER` 条目 + `SIGNAL「未产生信号」`；两种情况都断言全部 message 不含「已评估」「无触发」、`SIGNAL WARN` 与 `STRATEGY BLOCK` 的状态一致、整体 BLOCKED、窗口内零新信号 / 计划 / 订单 / 成交。实际走的分支记录在输出里。
- **页面卡片不改 Web 源码。** `TradeDetail` 对诊断是通用渲染，新分支只用已有的 level（WARN / BLOCK）与字段；页面用真实组件 + headless Chrome 回放探测捕获的真实响应核对。
- **实施拆成三个范围更小的任务**（Java 诊断与测试文档、隔离栈探测脚本、页面回放脚本），文件范围互不重叠；复跑、变异检查、构建、部署、探测与页面回放的正式运行由主会话亲自执行。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| 修复前现状 | 隔离栈（第 13 轮 jar），`repro-before.py` | 标的 `PIRKMG3SUSDT`，交易 `5bc2ae69-abfc-47ff-a6fe-9c01d1a09455`。策略 ACTIVE 时 `SIGNAL INFO「行情正常：最新 K 线 … 已评估，未触发信号（无触发）」`、HEALTHY；经正式 API 暂停为 PAUSED 后 `STRATEGY BLOCK「策略状态为 PAUSED，不会产生新信号」` 而 `SIGNAL` 仍是同一句「已评估…（无触发）」；写入与 `bump_error` 等价的 ERROR 状态后 `STRATEGY BLOCK「策略状态为 ERROR，不会产生新信号：策略引用的指标「…SMA3」不存在（已删除或已改名）」` 而 `SIGNAL` 仍不变。13 项检查通过，`F13_REPRODUCED paused=True error=True` | PASS（缺口成立） | `evidence/r14-0-repro-before.txt`、`.json` |
| R14-1 场景 1：策略连续报错自动暂停（ERROR，`error_count=5`），有已收盘 K 线、行情正常 | 隔离栈新 jar，`bash r14-1-auto-pause-diagnosis.sh run` | 独立标的 `PIR3I26UUSDT`，交易 `71a7d620-f606-40dc-971e-3906698e2393`。恢复策略并给指标改名后，K3–K7（04:05–04:25Z）每根收盘都报错：只读 SQL `error_count` 依次 1、2、3、4、5，前 4 次策略仍 ACTIVE，诊断保持第 13 轮口径（`STRATEGY OK「策略运行中」`、`STRATEGY_ERROR WARN「策略在最近一次 K 线收盘处理时报错（连续 N 次）：策略引用的指标「PIR3I26UUSDT SMA3」不存在（已删除或已改名）…」`、`SIGNAL INFO「最新 K 线 … 已处理：策略报错，未产生信号」`，不含「无触发」）；第 5 次（04:25:03Z）`status=ERROR`、`error_count=5`（runner 自动暂停），此时诊断 `STRATEGY BLOCK「策略状态为 ERROR，不会产生新信号：策略引用的指标「PIR3I26UUSDT SMA3」不存在（已删除或已改名）…」`、`SIGNAL WARN「策略未在运行（状态 ERROR），不会评估新的 K 线；最新 K 线 2026-12-18T04:20:00Z 未产生信号」`、整体 BLOCKED，全部 message 不含「已评估」「无触发」。K8（04:30:02Z 收盘，close 112 本应触发）时策略仍 ERROR：20 秒内 signals / plans / orders / fills 均为 0、现金 10000；进度行被 runner 推进到 K8（`last_id=1797567900`），诊断 `SIGNAL WARN「策略未在运行（状态 ERROR），不会评估新的 K 线；最新 K 线 2026-12-18T04:25:00Z 未产生信号」` 加同一条 `STRATEGY BLOCK`，整体 BLOCKED | PASS | `evidence/r14-1-auto-pause-diagnosis.txt`、`r14-1-auto-pause-diagnosis-20261218T034404Z.json` |
| R14-1 场景 2：其他非 ACTIVE 状态（PAUSED；DISABLED 与策略不存在由单元测试覆盖） | 同上；`TradeTaskDiagnosisServiceTest` | K1（03:55:02Z 收盘，close 70 不触发）策略 ACTIVE：`SIGNAL INFO「行情正常：最新 K 线 … 已评估，未触发信号（无触发）」`、`STRATEGY OK「策略运行中」`、HEALTHY（正常态对照）。经正式 API 暂停（200，PAUSED）后立即读诊断：`STRATEGY BLOCK「策略状态为 PAUSED，不会产生新信号」`、`SIGNAL WARN「策略未在运行（状态 PAUSED），不会评估新的 K 线；最新 K 线 2026-12-18T03:50:00Z 未产生信号」`、整体 BLOCKED。K2（04:00:02Z 收盘，close 115 本应触发）期间策略 PAUSED：20 秒内 signals / plans / orders / fills 均为 0、现金 10000；进度行被 runner 推进到 K2（`last_id=1797566100`，没有 ACTIVE 策略时也推进），诊断 `SIGNAL WARN「策略未在运行（状态 PAUSED），不会评估新的 K 线；最新 K 线 2026-12-18T03:55:00Z 未产生信号」` 加同一条 `STRATEGY BLOCK`，全部 message 不含「已评估」「无触发」。单元：`nonActiveStrategyPausedAndDisabledDoNotClaimEvaluation`（PAUSED 与 DISABLED 逐一断言 `SIGNAL WARN` 含「策略未在运行」「状态 <status>」「未产生信号」、不含「已评估」「无触发」，整体 BLOCKED）、`missingStrategyDoesNotClaimEvaluation`（策略不存在）通过 | PASS | 同上、`evidence/r14-1-main-java-focused.txt` |
| R14-1 场景 3：恢复 ACTIVE 后下一根新鲜 K 线被正常评估 | 同上；`TradeTaskDiagnosisServiceTest.reactivatedStrategyResumesNormalWording` | 指标改回原名并 `resume`（200，ERROR→ACTIVE）后只读 SQL `status=ACTIVE`、`error_count=0`、`last_error` 清空；过渡期诊断见「未解决问题与风险」第 1 条。K9（04:35:02Z 收盘，close 120）新鲜触发：恰好 1 条 BUY 信号、1 张 FILLED（signals=plans=orders=fills=1），再等 30 秒仍为 1；诊断 `SIGNAL INFO「最新 K 线 2026-12-18T04:30:00Z 已触发信号（BUY）」`、`STRATEGY OK「策略运行中」`、HEALTHY、不再有 `STRATEGY_ERROR`，任何 message 不含「策略未在运行」；账务：成交名义 71.4286、杠杆 2，现金 + 持仓保证金 = 10000，持仓数量 = 成交数量之和。策略停止期间收盘的 K2–K8 没有任何补开的订单 | PASS | 同上 |
| `GET /api/v1/trade-tasks/{publicId}/diagnosis` 的实际响应 | 同一命令修复后复测 `repro-before.py r14-1-repro-after`；`TradeDiagnosisRuntimeStateApiTest.r14a_*` | 新 jar（`7bc0738c…`）上：ACTIVE 仍为 `INFO「…已评估，未触发信号（无触发）」`；PAUSED 为 `SIGNAL WARN「策略未在运行（状态 PAUSED），不会评估新的 K 线；最新 K 线 … 未产生信号」` + `STRATEGY BLOCK「策略状态为 PAUSED，不会产生新信号」`；ERROR 为 `SIGNAL WARN「策略未在运行（状态 ERROR），不会评估新的 K 线；最新 K 线 … 未产生信号」` + `STRATEGY BLOCK「策略状态为 ERROR，不会产生新信号：策略引用的指标「…SMA3」不存在（已删除或已改名）」`；整体 BLOCKED；13 项检查通过。接口层用例（MockMvc + Testcontainers）通过 | PASS | `evidence/r14-1-repro-after.txt`、`.json` |
| 同因范围自洽（SIGNAL / RUNNER / CANDLE / STRATEGY） | 单元测试 + 变异检查 m3 / m4 | `nonActiveStrategyRunnerBehindAttributesToStrategy`（进度落后：`RUNNER WARN` 含「策略未在运行」「状态 PAUSED」且不含「策略运行器中断」，`SIGNAL WARN` 含「未被评估」）、`nonActiveStrategyStaleCandleDoesNotSayStrategyWaiting`（`CANDLE WARN` 含「K 线数据陈旧」且不含「策略在等待行情」）通过；去掉任一处归因各被 1 个用例检出 | PASS | `evidence/r14-1-main-java-focused.txt`、`evidence/r14-1-main-mutation-check.txt` |
| 既有结论不回归 | 聚焦 69 个用例；变异检查 m5 / m6 | ACTIVE 且 `error_count>0` 的 `STRATEGY_ERROR WARN` 与 `SIGNAL「策略报错，未产生信号」`、runner 落后 / 已过窗口、`STALE_SIGNAL`、`CANDLE WARN`、`LAST_REJECTION`、`TODAY_ORDERS` 的既有用例全部通过；m5 / m6 各被 2 个用例检出 | PASS | 同上 |
| 诊断只读、不改引擎 / 调度 / 开仓 / 资金路径、不加表 | `git status` / `git diff --stat` | 改动只有诊断服务 1 个源文件、2 个测试文件、2 个文档；`runtime/python/`、`apps/web/`、`scripts/e2e/`、迁移目录无改动；诊断方法仍是 `@Transactional(readOnly = true)`，未新增仓储方法 | PASS | `evidence/r14-1-main-diffstat.txt` |
| 反向检查（仅一次性副本） | `/root/.cache/pir-acceptance/r14/run-mutations.py` | 9 组全部检出：m1 非 ACTIVE 分支整体禁用（6 个用例失败）、m1-api 同 m1 跑接口层用例（1 个）、m2 只修 ERROR（3 个）、m3 `RUNNER` 不归因（1 个）、m4 `CANDLE` 不归因（1 个）、m5 ACTIVE 报错退回「无触发」（2 个）、m6 把运行中的策略误报为未运行（2 个）、m7 去掉策略缺失的短路保护（1 个）、m8 `SIGNAL` 不带策略状态（3 个）；每组都正常编译，工作区源码前后 SHA-256 一致 | PASS | `evidence/r14-1-main-mutation-check.txt` |
| 页面呈现 | `python3 -B r14-1-ui-diagnosis.py`（esbuild 离线打包 + headless Chrome，真实组件 `TradeDetail`） | 两处捕获（暂停后的 K2、ERROR 后的 K8，均为 8 条 check）都渲染出「运行诊断」卡片，class 含 `is-blocked`，整体状态文案「不会下单」；卡片条目数与接口 checks 数一致（8 / 8），每条 message 全文可见；`SIGNAL` 条为「注意」标签，文本含「策略未在运行」与各自的状态词（PAUSED / ERROR）；`STRATEGY` 条为「阻断」标签，文本含「策略状态为」；卡片内没有任何条目含「已评估」「无触发」。输入是探测脚本捕获的真实诊断 / 详情 / 列表 / 页签 / options / accounts / strategies 响应，未编造 | PASS | `evidence/r14-1-ui-diagnosis.txt` |
| 第 13 轮实施报告第 111 行的更正 | 本报告「关键决策」第 6 条 | 写出正确口径（策略报错时进度继续前进；`SIGNAL` 在策略 ACTIVE 且报错时依据 `error_count` 给出「策略报错」），旧报告文件未改（SHA-256 与接手时一致） | PASS | 本报告；`evidence/r14-1-main-protected-check.txt`（第 13 轮实施报告文件摘要与接手时一致） |

补充受影响项的复验结果和外部阻塞的恢复条件：无外部阻塞。按提示词，R13-2 的 37 分钟全量探测未重跑，其主路径（改名一次报错、指标置 ERROR 后一次报错、恢复后成交）的第 13 轮证据保持成立；本轮探测在真实链路上重新走了「改名 → 报错 → 恢复 → 成交」的主路径并把报错连续推到 5 次。隔离库终态见 `evidence/r14-1-main-db-final-state.txt`：本轮 5 个交易（299–303）全部关闭，本轮新建的 5 个策略均为 ACTIVE、`error_count=0`，本轮订单只有 1 张 FILLED；没有冻结账户，没有 NEW 订单；`runtime_sandbox` 对 `signals` 的 INSERT 与对游标表的三项权限均为 true。全库仍有 26 个此前轮次遗留的开启交易（均早于本轮，id < 299），本轮未动。对象归属：用户 106、107（00:56:04Z、01:01:06Z）是 A 在第 13 轮评审期间于 `/tmp/r13-review` 副本独立复跑 R13-2 / R13-1 时新建的，不属本轮；用户 108 起为本轮（修复前现状实测、修复后复测、smoke、正式探测各 1 个）。

## 阶段进度

本轮交付优先级 P0，步骤 4 修复派工 1 项（R14-1），原计划新增 0 项。首次实测通过的结果与证据（时间为 UTC，2026-12-18）：

- 02:11Z 接手核验通过并切 `IMPLEMENTING / IMPLEMENTING`（`r14-0-main-takeover.txt`）。
- 02:19–02:20Z 修复前现状实测，缺口成立（`r14-0-repro-before.txt`）。
- 02:25Z 新用例先红（`Tests run: 33, Failures: 7`，`r14-1-java-red.txt`）；02:26Z 修复后实施者聚焦 69 个用例通过（`r14-1-java-focused.txt`）。
- 02:43–02:45Z 主会话在一次性副本复跑聚焦 69 个用例通过（`r14-1-main-java-focused.txt`）；02:51–02:55Z 变异检查 9 组全部检出（`r14-1-main-mutation-check.txt`）。
- 03:02Z 构建部署 jar（SHA-256 `7bc0738c…`，`r14-1-main-build.txt`）。
- 03:24–03:35Z 探测脚本 smoke 18 项通过（旧 jar，`r14-1-auto-pause-diagnosis-smoke.txt`）。
- 03:42Z 部署隔离栈，只重启隔离 Java（新 pid 1543413；外部 Java 1551 的启动时间前后一致，`r14-1-stack-deploy.txt`）。
- 03:43Z 同一命令的修复后复测（`r14-1-repro-after.txt`）。
- 03:44–04:35Z 真实链路探测（`r14-1-auto-pause-diagnosis.txt`）；04:37Z 页面回放（`r14-1-ui-diagnosis.txt`）。

同级待办与恢复条件：无阻塞。AC-4 整项仍缺「异常诊断中本轮未覆盖的原因」与「多订阅多桶反向隔离」（后者依赖 D3 授权范围对齐，留专项派工）；AC-5 至 AC-7 未到派工条件。本轮约 2 小时 40 分钟（02:11Z 接手至 04:50Z 送审）。

## 相对于提示词的偏离

1. **接手状态与提示词写法不同。** 提示词写「从 ITERATING / CHANGES_REQUESTED 接手」，实际 `state.yaml` 为 `READY_FOR_IMPLEMENTATION / PLANNED`（A 提交第 13 轮评审与第 14 轮提示后的状态）。两者都是 B 可接手的状态；核对任务、来源、轮次、首行 `Prompt status: READY`、`PIR-Required: ["R14-1"]` 与活动指针 `artifacts.repair_prompt: iterations/014/repair-prompt.md` 一致后切 `IMPLEMENTING / IMPLEMENTING`。
2. **修复前现状实测第 1 次因脚本自身失败。** 脚本断言 psql 输出里的 `UPDATE 1` 命令标签，而只读包装用的 `-q -tA` 不回显命令标签；改为检查返回码并用只读查询确认写入结果。第 1 次输出保留为 `r14-0-repro-before-attempt-1.txt`，它在写入前的观察已经显示 PAUSED 下的矛盾文案。
3. **主会话复跑聚焦用例第 1 次作废。** 调用辅助脚本时输出文件给了相对路径，脚本先切到副本目录导致摘要追加失败（Maven 实际通过，`Tests run: 69, Failures: 0`）；文件保留为 `r14-1-main-java-focused-attempt-1.txt` 并在文末注明，以绝对路径重跑的 `r14-1-main-java-focused.txt` 为准。
4. **文档多补一句。** 实施者按设计补了第 14 轮分支与文案；主会话在其后追加一句「runner 的进度行按标的记录……`SIGNAL` 的『已评估』结论只在策略 ACTIVE 时依据进度给出」（两个文档各 1 处，主会话直接编辑），因为探测脚本实施者核对的 runner 行为让「进度到位」的含义必须写清。
5. **探测包装脚本补写退出码。** `WRAPPER_EXIT` 行原本只打到控制台（与第 13 轮 `r13-2-indicator-ref.sh` 相同），主会话直接改 2 行让它同时写进证据文件；smoke 输出文件里因此没有这一行，smoke 的退出码 0 见脚本实施者的运行记录，正式探测的输出文件里有。
6. **探测断言没有把「进度落后」写死**（见关键决策）。提示词场景写「runner 进度已到该 K 线」，真实链路上非 ACTIVE 策略的常态正是进度追平。
7. **两份收尾记录的第 1 次输出作废。** `r14-1-main-diffstat-attempt-1.txt` 的逐份比对段落循环变量未解包，把预期会变化的 `state.yaml` 计成意外；`r14-1-main-protected-check-attempt-1.txt` 把第 13 轮实施报告的换行符归一化方向写反。两份都保留并在文末注明，以重跑的文件为准（结论：第 13 轮文件表 13 行里 7 个未改、5 个本轮续改、`state.yaml` 预期变化；受保护文件与评审者文件 33 项摘要全部一致）。
8. **未运行的入口**（如实记录）：DISABLED 状态与「策略不存在」只有单元测试（接口层与真实链路覆盖 PAUSED 与 ERROR）；受控时钟未使用（全部按真实 5 分钟周期等待）；人工浏览器操作未做（页面核对用真实组件 + headless Chrome 回放）；LIVE 路径未运行（约束要求 LIVE 关闭）；R13-2 的 37 分钟全量探测未重跑（提示词说明不需要）；第 13 轮 R13-1 / R13-3 探测与第 12 轮四个探测未重跑（本轮只改诊断文案的分支选择，ACTIVE 策略的文案逐字节未变）。

## 未解决问题与风险

1. **恢复 ACTIVE 后到下一根 K 线收盘之间（最长一个周期）的过渡期，最新那根在策略停止期间收盘的 K 线仍按 ACTIVE 口径显示。** 此时策略已 ACTIVE、`error_count` 为 0、进度行已在那根 K 线上（runner 在没有 ACTIVE 策略时也推进进度），诊断没有可用事实区分「恢复后尚未评估」与「已评估」，`SIGNAL` 显示「行情正常：最新 K 线 … 已评估，未触发信号（无触发）」。本轮真实链路探测在 `resume` 之后、K9 收盘之前把这一刻的诊断原样留证（04:30:22Z：`STRATEGY OK「策略运行中」`、`SIGNAL INFO「行情正常：最新 K 线 2026-12-18T04:25:00Z 已评估，未触发信号（无触发）」`——04:25 这根 K 线是在策略 ERROR 期间收盘的，实际没有被评估；04:35Z K9 收盘后变为「已触发信号（BUY）」）。这不是 F-13 的矛盾形态（没有「策略未运行」与「已评估」并存），提示词第三行的关闭条件（下一根新鲜 K 线正常评估、正常文案保持、不误报为未运行、不补开陈旧订单）均满足；但要彻底消除需要一个按策略的评估事实（例如策略最近一次成功评估的 K 线），属于 runner / 表结构改动，超出本轮「只读、不加表或采集」的范围，未改。基于 `strategies.updated_at` 与进度行时间的推断不可靠（一个策略可以绑定多个订阅，`clear_error` 也会刷新 `updated_at`），所以没有采用。是否单独派工请 A 定。
2. **runner 进度行按标的而非按策略记录。** 这是上一条的根因，也是本轮修复后 `SIGNAL` 只在策略 ACTIVE 时依据进度下「已评估」结论的原因。同一标的上多个策略（其中部分非 ACTIVE）时，诊断无法从进度行判断是哪一个策略评估了这根 K 线。
3. **同一资金桶内第二张同向信号单在默认口径下必被拒绝**（第 13 轮遗留，本轮未改）：每单名义 ≈ 桶 × 1% / 7%，桶内卫星层上限 = 桶 × 0.8 × 30%。本轮探测沿用 `riskPct=0.5` 且全程只有 1 张订单，不触及该上限。
4. **两侧新鲜窗口是两个独立常量**（第 13 轮遗留，本轮未改）。
5. 隔离栈保持运行供评审者复用（隔离 Java 已是第 14 轮 jar），未执行 `down`；外部文件（`chart_compute.py` 等）、线上进程、`/root/workspace/projects/trade-pulse-deploy` 与仓库 `target` jar 未触碰。

## 建议评审重点

- `SIGNAL` 非 ACTIVE 分支的位置（在「未收盘且无信号」之后、`runnerPending` 之前）与三种后缀的取舍：进度追平且无信号时用「未产生信号」而不是「未被评估」的理由是否成立。
- `RUNNER` / `CANDLE` 文案改动的范围（只改 `runnerPending` 与陈旧分支；`runnerSkippedStale` 与「没有 K 线」分支未动）。
- 真实链路上非 ACTIVE 观察点实际走的进度分支（追平 / 落后）与对应文案；`bump_error` 自动暂停那根 K 线（K7）的诊断。
- 恢复过渡期的已知边界（未解决问题第 1 条）是否需要单独派工。
- 设计文档与 API 文档新增段落和实际下发文案是否一致。

## 提交与推送

- 仓库 `/root/workspace/projects/trade-pulse`，分支 `features/261213-trend-smc-full-chain`，远端 `origin`。
- 源码提交 `7f81c12153eb58414798fcb06046b0f86e738341`：`fix(trade): 策略非 ACTIVE(自动暂停/暂停/停用/不存在)时运行诊断不再称最新 K 线已评估无触发(PIR 2026-12-13-001 r14 实施)`。只含本轮提示词允许路径内的 5 个文件；`pir/` 批次文档不混入。
- 推送命令 `git push origin features/261213-trend-smc-full-chain`（快进 `fcf22a73f8225dc29ea3749ebcb06a75612a95a3..7f81c12153eb58414798fcb06046b0f86e738341`，未使用 `--force`）。
- 核对：`git rev-parse HEAD` = `7f81c12153eb58414798fcb06046b0f86e738341`；`git status --short` 只剩 `pir/` 下的批次文档；`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` = `7f81c12153eb58414798fcb06046b0f86e738341`（`evidence/r14-1-main-post-commit.txt`）。
- 批次文档提交（本报告、`state.yaml`、`iterations/014/evidence/`）在其后单独提交并推送，提交号无法写进它自己包含的本报告。
