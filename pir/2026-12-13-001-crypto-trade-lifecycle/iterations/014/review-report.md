# 第 14 轮独立评审 · 非 ACTIVE 运行诊断修复与策略恢复后的过渡期

## 结论

CHANGES_REQUESTED
PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"FAIL","AC-5":"UNVERIFIED","AC-6":"UNVERIFIED","AC-7":"UNVERIFIED"}

- **整体批次进度 42.9%（3/7）**，P0 为 75%（3/4）。AC-4 已通过 R6-1、R6-2、R6-3、R13-1、R13-3；F-13 经本轮修复关闭，R13-2 相关结论保持；尚余本轮新发现的恢复过渡期诊断失实（F-14）、异常诊断的其他原因、多订阅多桶反向隔离。AC-5 至 AC-7 实盘准入、对账和测试环境成交未到派工条件。
- **第 14 轮 0/1（R14-1 未通过）**。A 在送审源码的一次性副本上独立复跑 R14-1 真实链路探测 128/128、独立重跑 Java 诊断聚焦 69 个用例全过。场景 1（连续 5 次报错自动暂停为 ERROR）、场景 2（PAUSED）与 `GET diagnosis` 实际响应通过，F-13 关闭；场景 3 的下一根新鲜 K 线正常评估并成交也通过。但在 `resume` 之后、下一根 K 线收盘前，探测记录到诊断把一根在 ERROR 期间收盘、从未被评估的 K 线显示为 `SIGNAL INFO「行情正常：最新 K 线 … 已评估，未触发信号（无触发）」`、整体 HEALTHY。本轮派工要求「不能把没有被评估的 K 线说成『已评估 / 无触发』」，场景 3 要求「正常文案与真实评估保持」，故记 F-14（P1），R14-1 未关闭。
- **执行者评分 90/100**。扣 10 分：F-14（P1，R14-1 / AC-4）——`resume` 把 `error_count` 清零后，`SIGNAL` 只看 `runnerInPlace` / `runnerSkippedStale` 就判「已评估」，没有按策略的评估事实；这是诊断自己引导的恢复动作后第一眼看到的错误信息。B 在[实施报告](implementation-report.md)「未解决问题与风险」第 1 条主动披露了该边界，并在「建议评审重点」第 4 条请 A 裁决，未另扣分。证据见[独立复跑 R14-1](evidence/review-014-r14-1-independent.txt)、[独立 Java 聚焦](evidence/review-014-java-focused.txt)。

## R14-1 场景 1、2 通过；恢复后的过渡期仍称「已评估 / 无触发」

评审开始：`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 与本地 HEAD 均为 `b11cdf0afe067b7e155f5f3a55cceadf768ab3b1`，工作区 clean（评审改动前）。送审源码提交 `7f81c12153eb58414798fcb06046b0f86e738341`；`b11cdf0` 在其上只新增批次文档（`git diff --stat 7f81c12 b11cdf0`：33 文件 +8908/−5，全部在 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/014/` 与 `state.yaml`），无代码变化。原始基线 `be198625602b82572dfd27949afd4f08a233f338` 未变。评审在 dev 主机的仓库副本 `/tmp/r14-review`（`cp -a`，与 HEAD 一致，不改工作区）上执行：

```bash
cd /tmp/r14-review
bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/014/evidence/r14-1-auto-pause-diagnosis.sh run
# Java 聚焦：TradeTaskDiagnosisServiceTest 23 + TradeDiagnosisRuntimeStateApiTest 10 + TradeTaskApiTest 36
```

- **R14-1 真实链路独立复跑**：128 PASS / 0 FAIL，`RESULT: PASS`，`WRAPPER_EXIT=0`，06:26:42Z–07:15:35Z，独立新建账户 `f0514c07-…`、指标 `61f154d7-…`、策略 `74d240db-…`、交易 `b78e66fb-…`、标的 `PIR3YUN2USDT`。K1 ACTIVE 正常态证「已评估 / 无触发」与 HEALTHY；暂停为 PAUSED 后诊断 `STRATEGY BLOCK「策略状态为 PAUSED…」` + `SIGNAL WARN「策略未在运行（状态 PAUSED），不会评估新的 K 线；…未产生信号」`，K2 收盘期间零新信号 / 计划 / 订单 / 成交；指标改名后 K3–K7 连续 5 根收盘报错（error_count 1→5），07:10:02Z 第 5 次后 `status=ERROR`；K8（07:05:00Z 收盘）仍 ERROR 时零新单，`STRATEGY BLOCK「策略状态为 ERROR，不会产生新信号：…」`、`SIGNAL WARN「策略未在运行（状态 ERROR），不会评估新的 K 线；最新 K 线 2026-12-18T07:05:00Z 未产生信号」`，全部 message 不含「已评估」「无触发」——F-13 的原矛盾不再出现。07:15:04Z K9（07:10:00Z 收盘，close 120）恰好 1 条 BUY 信号、1 张 FILLED（signals=plans=orders=fills=1），`SIGNAL INFO「最新 K 线 2026-12-18T07:10:00Z 已触发信号（BUY）」`。
- **F-14 独立复现（同一份日志，第 136–141 行）**：07:10:22Z 指标改回原名与 `POST /strategies/{publicId}/resume` 均 200，只读 SQL `status=ACTIVE`、`error_count=0`、`last_error` 清空；同一秒的诊断整体 `status=HEALTHY`，`STRATEGY OK「策略运行中」`、`CANDLE OK「K 线数据正常：最近一根 K 线 2026-12-18T07:05:00Z」`、**`SIGNAL INFO「行情正常：最新 K 线 2026-12-18T07:05:00Z 已评估，未触发信号（无触发）」`**。07:05:00Z 的 K8 在 `status=ERROR、error_count=5` 状态下收盘，当时 runner 只取 ACTIVE 策略、该策略没有评估它；runner 进度行按标的记录且已追平（`last_id=1797577500`，ERROR 期间照常推进）。B 自己的探测在 04:30:22Z 也记录了同一文案（[r14-1-auto-pause-diagnosis.txt](evidence/r14-1-auto-pause-diagnosis.txt) 第 135–141 行），并在实施报告披露了该边界。
- **Java 诊断聚焦（独立重跑）**：`Tests run: 69, Failures: 0, Errors: 0, Skipped: 0`（TradeTaskDiagnosisServiceTest 23、TradeDiagnosisRuntimeStateApiTest 10、TradeTaskApiTest 36），BUILD SUCCESS，58.1 s，[记录](evidence/review-014-java-focused.txt)。本轮未改 `runtime/python/`、`apps/web/`、`scripts/e2e/`；未独立重跑 Python runner 聚焦（88 passed / 2 skipped）与页面回放 34 项，沿用 B 的证据（摘要核对一致）。

### F-14 [缺陷严重性 P1] 策略恢复 ACTIVE 后到下一根 K 线收盘前，运行诊断仍把策略停止期间收盘的 K 线说成「已评估，未触发信号（无触发）」

R15-1 → R14-1 / AC-4。

本轮派工写明「详情诊断必须如实说明未下单的原因，不能把没有被评估的 K 线说成『已评估 / 无触发』」，场景 3 的关闭条件为「『已评估 / 已触发或未触发』的正常文案与真实评估、成交行为保持；不把已恢复的正常态误报为策略未运行，不补开陈旧订单」。第 14 轮修复把非 ACTIVE 的状态（ERROR / PAUSED / DISABLED / 策略不存在）处理好之后，ACTIVE 判定恢复为只看 `strategyErrored`（`ACTIVE && error_count > 0`）、`runnerInPlace`、`runnerSkippedStale`。`StrategyService.resume`（`tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/service/StrategyService.java:283-308`）把 `status` 置 ACTIVE、`errorCount=0`、`lastError=null`、`updatedAt=now`；而 runner 的进度行 `execution_task_cursors(strategy_runner:<instrument>:<interval>)` 按标的不按策略记录、策略非 ACTIVE 时也继续前进。于是恢复的瞬间，SIGNAL 依据「进度已到最新已收盘 K 线 + 策略 ACTIVE、error_count=0」给出「已评估，未触发信号（无触发）」——而该 K 线是在策略 ERROR 期间收盘的，策略从未评估它。诊断没有任何按策略的评估事实来区分「恢复后尚未评估」与「已评估」。

这不是文案瑕疵：`resume` 正是诊断自己引导用户做的恢复动作（`STRATEGY BLOCK` 的 hint 让用户到策略页处理并重新启用），用户操作后看到的第一屏显示 HEALTHY 与「已评估 / 无触发」；在下一根新鲜 K 线收盘（最长一个 5m 周期）前，诊断一直在把未评估说成正常无触发。B 报告指出 `strategies.updated_at` 与进度行时间不能作为判定依据（一个策略可绑多个订阅，`clear_error` 也刷新 updated_at），这一点成立；需要的是新的按策略评估事实，或等价的可靠依据。

关闭条件：
- 策略经 resume（ERROR 或 PAUSED→ACTIVE）后、下一根 K 线收盘并被真实评估前，最新已收盘 K 线如为策略未运行期间所收盘，诊断不得显示「已评估」「无触发」；须说明该 K 线未被评估 / 等下一根新收盘 K 线才会评估，且与 `STRATEGY OK「策略运行中」` 自洽、不误报「策略未在运行」。
- 下一根新鲜 K 线被真正评估（触发则成交）后恢复「已评估 / 已触发信号」的正常文案，不补开策略停止期间的陈旧订单。
- 判定要落在可核验的按策略评估事实（或等效可靠依据）上，不能只在 `resume` 路径或某一状态打补丁；允许为此对 runner / 表结构做最小、受控的改动，但不得改变评估、信号、开仓校验或资金路径与既有 ACTIVE / ERROR / PAUSED 口径。
- 第 14 轮已通过的行为保持：ERROR / PAUSED / DISABLED / 策略不存在的 `SIGNAL WARN` 与 `STRATEGY BLOCK`、`RUNNER` / `CANDLE` 归因、ACTIVE 且 `error_count>0` 的 `STRATEGY_ERROR WARN`、`runnerPending` / `runnerSkippedStale`、`STALE_SIGNAL` 等。

详见[第 15 轮修复提示](../015/repair-prompt.md)（`PIR-Required: ["R15-1"]`）。

## 送审证据抽查

- 实施报告 `iterations/014/implementation-report.md`（本地 LF 归一的 SHA-256 `2869398C…`）自报：真实链路探测 128/128、页面 34、修复前现状 13、修复后复测 13、smoke 18；Java 聚焦 69（新增 6 + 1）、一次性副本 69、变异 9 组全检出；Python runner 与全量没有代码改动未重跑；R13-2 37 分钟全量探测未重跑。抽查 `r14-1-auto-pause-diagnosis.txt` 128 PASS / 0 FAIL（`checksSummary: total=128 pass=128 fail=0 skipped=0`）、`r14-1-main-mutation-check.txt` 9 组 `DETECTED`，与报告一致；未逐份复核全部证据与每条断言。
- 送审提交与归属：`git diff --stat 7f81c12 b11cdf0` 只含批次文档与 state（33 文件，全部在 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/014/` 与 `state.yaml`），`git diff 7f81c12 b11cdf0 -- runtime/python apps/web scripts/e2e` 为空。评审时本地与 `origin` 同名分支一致，工作区 clean（评审者改动前）。实施报告自报 5 个源码 / 测试 / 文档文件与 `r14-1-main-evidence-digests.txt` 的 28 个文件摘要；本轮独立重跑确认 69 个用例与 128 项探测。
- 既有边界与遗留：B 报告第 98–102 行的过渡期、进度行按标的、同桶同向第二单必拒、新鲜窗口两常量；隔离库仍有此前轮次遗留的开启交易（本轮 5 个交易 299–303 已关闭，本轮订单只有 1 张 FILLED）；本轮独立探测新建了独立账户 / 交易对象，未改工作区。`chart_compute.py` 等外部文件不属本批。
- 本轮评审写入 2 份证据：[review-014-r14-1-independent.txt](evidence/review-014-r14-1-independent.txt)、[review-014-java-focused.txt](evidence/review-014-java-focused.txt)。

## 任务包与阶段

2026-12-18，PIR 自行规划，批次 `pir/2026-12-13-001-crypto-trade-lifecycle`。3.1.0 检查器返回 legacy，沿用 2.3.0 人工协议。[首轮派工](../../implementation-prompt.md) · [原方案](../../plan.md) · [来源评审](../013/review-report.md) · [本轮修复提示](repair-prompt.md) · [本轮实施报告](implementation-report.md)

| 范围 | 结果 | 证据与缺口 |
|---|---|---|
| R14-1 场景 1（ERROR 自动暂停） | PASS | 独立复跑 128/128 中的 k8-error 检查；SIGNAL WARN 不含「已评估」「无触发」 |
| R14-1 场景 2（PAUSED；DISABLED / 策略不存在由单测覆盖） | PASS | 同上 |
| R14-1 场景 3（恢复后） | FAIL | 下一根 K9 正常评估成交；但 resume 后到 K9 收盘前仍称「已评估 / 无触发」（F-14） |
| AC-1 | PASS | 正常创建、启用与资金归属，沿用[首轮验收](../005/review-report.md)及本批探测围绕真实入口的回归 |
| AC-2 | PASS | 本轮未改时点口径；上一轮 runner 聚焦 88 passed / 2 skipped、全量 819 passed / 20 skipped（送审证据） |
| AC-3 | PASS | 独立复跑 K9 一笔唯一成交，复投幂等，现金、持仓、桶一致 |
| AC-4 | FAIL | F-14 待修；另缺异常诊断其他原因、多订阅多桶反向隔离 |
| AC-5 | UNVERIFIED | 实盘准入与影子兼容 |
| AC-6 | UNVERIFIED | 外部回报、记账与对账 |
| AC-7 | UNVERIFIED | 目标交易所测试环境成交 |

上轮修复 1/1（F-13 关闭）→ 本轮计划内新增通过 0/1（R14-1 未通过）。步骤 4 第二组 3/3（R13-1、R13-2、R13-3 均通过），P0 3/4，整体 3/7。历史累计计划交付 3 轮、修复 11 轮。本轮执行者报告耗时约 2 小时 40 分钟；本轮关闭 F-13、新增一个未关闭 finding F-14。

## 下一步

第 15 轮派发缺陷修复 F-14，见[第 15 轮修复提示](../015/repair-prompt.md)。AC-4 整项在剩余条件全部验过后才计入批次：R13-2 已通过后，仍缺异常诊断中本轮未覆盖的原因与多订阅多桶反向隔离（D3 授权范围待产品对齐，留专项）；全部 P0 通过后再派 AC-5 至 AC-7。B 修复后按既定流程自验、提交并推送，报告记录提交号与推送核实结果，state 交给独立 A 评审。A 本轮已提交评审报告、state 与第 15 轮提示；本轮评审新增的两份证据与报告一同提交。
