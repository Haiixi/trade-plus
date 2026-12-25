Prompt status: READY
PIR-Task: 2026-12-13-001-crypto-trade-lifecycle 15
PIR-Required: ["R15-1"]

# 第 15 轮缺陷修复 · 策略恢复 ACTIVE 后的过渡期，运行诊断仍把没被评估的 K 线说成「已评估 / 无触发」

你是任务 2026-12-13-001-crypto-trade-lifecycle 第 15 轮实施者 B。根目录为当前仓库 `.`，批次为 `pir/2026-12-13-001-crypto-trade-lifecycle/`，PIR 自行规划，沿用 2.3.0 人工交接。来源为第 14 轮 iterations/014/review-report.md，结论 CHANGES_REQUESTED。原目标是从账户、指标、策略和新建交易的正常入口启停数字货币交易，验证模拟成交并接通经对账验证的实盘。AC-1 至 AC-3 通过，整体 3/7，P0 3/4。AC-4 的 R13-2 自动暂停后诊断矛盾（F-13）已由第 14 轮修复并经独立复跑确认关闭；但策略 resume 后到下一根 K 线收盘前，诊断对一根在策略 ERROR 期间收盘、从未被评估的 K 线仍显示「已评估，未触发信号（无触发）」，作为本轮须关闭的 F-14。

## 接手与范围

编辑前读适用项目规则及批次 state.yaml、plan.md、首轮提示词、第 6 至 14 轮相关提示词、实施与评审报告。核对任务、来源、轮次、首行 READY、提示词正文和活动指针 `artifacts.repair_prompt: iterations/015/repair-prompt.md`。分支 features/261213-trend-smc-full-chain，上游 origin 同名分支，原始基线 be198625602b82572dfd27949afd4f08a233f338。第 14 轮送审源码提交 7f81c12153eb58414798fcb06046b0f86e738341，其上的 b11cdf0afe067b7e155f5f3a55cceadf768ab3b1 是批次文档收尾提交；A 已核对送审源码与报告一致，代码基线为 7f81c12。接手时先拉取并核对当前 HEAD 与来源提交；按第 14 轮实施报告复核文件归属与 SHA-256，保留前序成果并区分本轮续改。旧版校验器兼容提示 legacy 时按原派工人工核验，沿用未提交工作区文件摘要交接规则。

从 ITERATING / CHANGES_REQUESTED 接手，核验通过后先写 IMPLEMENTING / IMPLEMENTING。同轮按 next_action 和检查点接续。旧轮、错批、已替换、已送审、评审中或已批准的来件只读返回当前进度。无法解释的基线或归属差异保留阶段、轮次与报告指针，记录 BLOCKED、原因和恢复动作。未开工时实施报告指针保持 null。仅在指定 B 恢复且核实解除条件后接续。

范围为 tradepulse-bootstrap/、runtime/python/ 及直接相关的回归，必要时包括 apps/web/、scripts/e2e/，契约与实现同步 docs/superpowers/specs/、docs/superpowers/api/。排除 gui-test-screenshots/、gui-test-screenshots-r2/、gui-test-screenshots-r11/、外部 runtime/python/tradepulse_runtime/chart_compute.py、外部 runtime/python/scripts/import_binance_swap_data.py、runtime/python/scripts/import_cn_stock_data.py、tradepulse-bootstrap/src/main/resources/db/migration/V63__drop_redundant_lookup_indexes.sql、其他批次、在用的仓库 target jar 和线上服务。使用隔离构建、独立测试库、正式 API、签名行情、默认计划路由、真实 runner 与 PAPER 资产。保留既有任务、服务和用户改动。清理限于已确认归属的本轮资源。凭据环境注入，证据脱敏。遵守现有风控、资金桶、最小权限及影子运行规则。

## 本轮必达结果

交付优先级 P0，步骤 4 修复 1 项，原计划新增派工 0 项。R15-1 / F-14（缺陷严重性 P1）→ R14-1 / AC-4。依据 docs/references/requirements/2026-12-09-account-trade-management-requirements.md 的运行诊断与异常解释要求及 plan.md 的 AC-4「运行故障有正确诊断」，详情诊断必须如实说明未下单的原因，不能把没有被评估的 K 线说成「已评估 / 无触发」。

第 14 轮实测（A 在送审源码一次性副本上的独立复跑，2026-12-18 UTC；独立新建账户 f0514c07-…、指标 61f154d7-…、策略 74d240db-…、交易 b78e66fb-…、标的 PIR3YUN2USDT，[评审证据](../014/evidence/review-014-r14-1-independent.txt) 第 136–141 行）：

```
2026-12-18T07:10:22Z [PASS] R14-1 正式 API 恢复策略（ERROR→ACTIVE）返回 200 且 status=ACTIVE…
2026-12-18T07:10:22Z [TRANSITION] 恢复后 / 下一根收盘前诊断采集 status=HEALTHY
2026-12-18T07:10:22Z [TRANSITION] STRATEGY OK | 策略运行中
2026-12-18T07:10:22Z [TRANSITION] SIGNAL INFO | 行情正常：最新 K 线 2026-12-18T07:05:00Z 已评估，未触发信号（无触发）
2026-12-18T07:10:22Z [TRANSITION] CANDLE OK | K 线数据正常：最近一根 K 线 2026-12-18T07:05:00Z
```

07:05:00Z 的 K8 是在 `status=ERROR、error_count=5` 期间收盘的（07:10:22Z 只读 SQL 已确认 ERROR / error_count=5），runner 只取 ACTIVE 策略，该策略没有评估它；但 runner 的进度行 `strategy_runner:BINANCE:SPOT:PIR3YUN2USDT:5m last_id=1797577500` 已追平（非 ACTIVE 期间照常推进）。07:10:22Z `resume` 把 strategy 置 `ACTIVE`、`error_count=0`、`last_error=null`；同一秒的诊断便落入「已评估 / 无触发」。B 自己的探测在 04:30:22Z 有同一文案（[r14-1-auto-pause-diagnosis.txt](../014/evidence/r14-1-auto-pause-diagnosis.txt) 第 135–141 行），实施报告「未解决问题与风险」第 1 条及「建议评审重点」第 4 条也提到这一点。

| R15-1 场景 | 第 14 轮实测 | 关闭条件 |
|---|---|---|
| 策略（ERROR 或 PAUSED）经 resume 恢复 ACTIVE，下一根 K 线收盘前，最新已收盘 K 线是在策略未运行期间收盘的 | 整体 HEALTHY，`STRATEGY OK「策略运行中」`，`SIGNAL INFO「行情正常：最新 K 线 2026-12-18T07:05:00Z 已评估，未触发信号（无触发）」` | 不得对这根未被评估的 K 线显示「已评估」「无触发」；须说明该 K 线在策略未运行 / 未被评估、下一根新收盘 K 线才会评估；与 STRATEGY OK 自洽，不误报「策略未在运行」 |
| 恢复后下一根新鲜 K 线被真实评估（触发则成交） | K9 07:15:04Z 触发 BUY，signals=1 plans=1 orders=1 fills=1，`SIGNAL INFO「最新 K 线 2026-12-18T07:10:00Z 已触发信号（BUY）」` | 正常文案保持（已评估 / 已触发信号）；不补开策略停止期间的陈旧订单 |
| 同因范围：同一判定在「ACTIVE 且 error_count=0、runner 进度已追平、但没有该策略的评估事实」的其他入口（例如策略或指标修改后恢复、进程重启后） | 同一路径，靠 runner 进度与策略状态推断「已评估」 | 不能只在 resume 分支或某一个状态打补丁；以可核验的按策略评估事实（或等效可靠依据）判定。runner 进度行按标的不按策略，`strategies.updated_at` 会被 `bump_error` / `clear_error` 刷新，均不能作为「该策略评估过这根 K 线」的依据 |

同因范围一起关闭：任何让「已评估 / 未评估」失真的来源都应回到同一事实基础。第 14 轮已经通过的行为保持：ERROR / PAUSED / DISABLED / 策略不存在的 `SIGNAL WARN` 与 `STRATEGY BLOCK`、`STRATEGY_ERROR WARN`、`RUNNER`（落后 / 进度缺失 / 已过新鲜窗口）、`STALE_SIGNAL`、`CANDLE WARN`、`LAST_REJECTION`、`TODAY_ORDERS` 等不回归。保留第 12 轮、第 13 轮结论，勿改前轮报告与证据文件。不改变策略评估、信号生成、开仓校验或资金路径与既有 ACTIVE 口径；不补开陈旧订单；诊断接口本身保持只读。

## 连续返修定位与回归

F-14 位于 `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java` 的 `diagnose`：本轮后 `SIGNAL` 只依据 `strategyErrored = ACTIVE && error_count > 0`、`runnerInPlace`、`runnerSkippedStale` 判断。`StrategyService.resume`（`tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/service/StrategyService.java:283-308`）把 `status` 置 ACTIVE、`errorCount=0`、`lastError=null`、`updatedAt=now`；runner 的 `execution_task_cursors`（`strategy_runner:<instrument>:<interval>`）按标的记录、非 ACTIVE 期间也会前进。恢复后不存在任何「这根 K 线被该策略评估过」的按策略事实，诊断却按「状态 ACTIVE + 进度已追平」给出「已评估」。

需要设计并实现一个最小、可核验的按策略评估事实（或等效可靠依据）：例如 runner 每次真正评估一根 K 线后，按 `(strategy, instrument, interval)` 记录最近一次评估的 K 线 open_time / 评估时间（允许新增最小表、字段或迁移，或修改 `runtime/python/tradepulse_runtime/strategy_runner/` 写入它）；诊断据此区分「恢复后尚未评估」与「已评估」，并调整 `SIGNAL` 的判定与文案。`TradeTaskDiagnosisResponse.Check` 的 level / code / message / action 与前端通用渲染的呈现要语义一致；提示动作不应再引导用户在过渡期重复恢复。若改表结构 / 写入路径，需评估既有 runner 冷启动、重启、策略新建 / 启用 / 恢复、指标修改等路径，以及并发 / 多策略共享同一标的与周期时的隔离；迁移只用新增（不得改 V63 等既有迁移）。诊断之外的最小持久化改动可接受，但不得改变评估 / 信号 / 开仓逻辑与既有结果。

确定性用例加到 `TradeTaskDiagnosisServiceTest`：策略 ACTIVE、error_count=0、runner 进度已到最新已收盘 K 线，但按策略评估事实缺失或落后于该 K 线 → SIGNAL 不含「已评估」「无触发」且说明未评估 / 等下一根；按策略评估事实到位 → 正常「已评估」（或「已触发信号」）；再加一条 runner / 存储写入路径的测试，证明评估成功会写入事实、非 ACTIVE 期间不写；既有 23 个服务用例全过。`TradeDiagnosisRuntimeStateApiTest`（10 个）与 `TradeTaskApiTest`（36 个）复跑；如有 runner 改动，另跑其聚焦单测。可用隔离栈核对真实响应，给出命令、任务 publicId 与响应片段；可复用第 14 轮探测脚本，把「resume 后到下一根收盘前」的断言从当前无断言的 `[TRANSITION]` 改为明确断言（约 45 分钟，5 根 5m 报错成 ERROR → 改回原名 → resume），或在隔离库按第 14 轮报告的方式写入等价状态后经正式诊断 API 读响应；任一等效证据均可并在报告中写明。变更文案 / 行为影响 spec / API 文档口径时同步 `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` 与 `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` 中运行诊断一段。

回归范围以本缺陷直接相关为限：诊断聚焦 69 个用例及本轮新增；第 14 轮 R14-1 场景 1、2（ERROR / PAUSED 文案）与场景 3 的 K9 成交保持，不必重跑 37 分钟全量 R13-2 探测；若用隔离栈，注意评审期间 A 在 dev 的 /tmp/r14-review 副本另起过 R14-1 探测（独立新建账户与交易，与 /root/workspace/projects/trade-pulse 工作区互不影响），报告需核清对象归属。D3 多订阅多桶反向授权仍待产品对齐；AC-4 剩余（异常诊断其他未覆盖原因、反向多桶隔离）及 AC-5 至 AC-7 等后续派工。

## 送审与报告

独立可验项一次核完。记录全部命令、输入、实测、未执行项和证据限制。PARTIAL、有修改的 BLOCKED 和送审时记录未提交文件相对路径、归属、SHA-256 或 DELETED，更新 workspace.current_*。仅余外部阻塞时记录原因、解除条件及恢复角色。R15-1 及受影响回归全 PASS 后写 COMPLETED，切 READY_FOR_REVIEW / IMPLEMENTING，next_action 交独立 A；本轮改动提交并推送，报告记录提交号与推送核实结果。B 只维护本轮 phase、status、next_action、blocker、workspace.current_* 和实施报告指针。历史、轮次、结论与派工由 A 维护。
