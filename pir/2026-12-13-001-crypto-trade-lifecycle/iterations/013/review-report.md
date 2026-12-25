# 第 13 轮独立评审 · 行情停更、指标引用失效、通知中断与重启的运行诊断与 runner 进度

## 结论

CHANGES_REQUESTED
PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"FAIL","AC-5":"UNVERIFIED","AC-6":"UNVERIFIED","AC-7":"UNVERIFIED"}

- **整体批次进度 42.9%（3/7）**，P0 为 75%（3/4）。AC-4 已通过 R6-1 人工确认、R6-2 冻结与显式恢复、R6-3 关闭与再开启、R13-1 停更行情、R13-3 通知中断与重启；尚余 R13-2 的自动暂停后诊断（F-13）、异常诊断的其他原因、多订阅多桶反向隔离。AC-5 至 AC-7 实盘准入、对账和测试环境成交未到派工条件。
- **第 13 轮进度 67%（2/3）**。A 在送审源码的一次性副本上独立复跑 R13-1（44/44）与 R13-2（57/57），并重跑 Java 诊断聚焦 62 个用例、Python runner 聚焦 88 passed / 2 skipped。R13-1、R13-3 通过；R13-2 的脚本与独立复跑只覆盖策略仍 ACTIVE 时的一次报错，策略连续报错 5 次被自动暂停（ERROR）后，诊断仍称最新 K 线「已评估」「无触发」，F-13 待修。步骤 4 第二组 2/3。
- **执行者评分 86/100**。扣 12 分：F-13（P1，R13-2 / AC-4）——「无触发」判定只看 runner 进度是否追平最新已收盘 K 线，不看策略是否仍在运行；自动暂停是同一失效场景的自然延续，B 的单元、接口、探测均未覆盖非 ACTIVE 策略。扣 2 分：实施报告第 111 行「策略报错时不前进」与实测相反（P2 文档失实；报错 K 线仍写 runner 进度）。证据见[独立复跑 R13-1](evidence/review-013-r13-1-independent.txt)、[独立复跑 R13-2](evidence/review-013-r13-2-independent.txt)、[F-13 独立探针](evidence/review-013-error-strategy-probe.txt)。

## R13-1 / R13-3 通过，R13-2 自动暂停后诊断失实

评审开始：`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 与本地 HEAD 均为 `6de3fdacdfe391f3d0aa8d03f6b023495d9f0db0`，工作区 clean；`6de3fda` 的实施报告、state 与两份收尾证据收束了前一提交 `76b9ec006502ab096e857765c9fc4d5a30d6bad4`（第 13 轮业务改动，100 文件 +65259/-41）。原始基线 `be198625602b82572dfd27949afd4f08a233f338` 未变。评审在 dev 主机的仓库副本 `/tmp/r13-review`（`cp -a`，与 HEAD 一致，不改工作区）上执行下列命令，隔离栈沿用 B 留下的进程（Java 18080 / runner 18091 / 库 55432），探测使用各自新建的独立账户与交易，结束时脚本自行关闭交易：

```bash
cd /tmp/r13-review
bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-1-stale-market.sh run
bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref.sh run
```

- **R13-1 停更行情**：44 PASS / 0 FAIL，`RESULT: PASS`，`WRAPPER_EXIT=0`，01:01:06Z–01:35:34Z，独立新建标的 `PIRYJ1MFUSDT` 与配套账户 / 交易。K1 基线 1 张 FILLED；停更两处观察（B0+16m、B0+24m）`CANDLE WARN「K 线数据陈旧，策略在等待行情」`，只读 SQL 确认 `max(open_time)` 未前进、零新计划 / 订单 / 成交、现金不变；01:30:05Z 一次性回补 K3–K5 后 K3 新增一条 BUY 信号（K4/K5 无），`STALE_SIGNAL WARN` 说明「未自动执行」「新鲜窗口」，计划 / 订单 / 成交 / 现金仍与基线一致，runner 进度到 K5；随后 K6 新鲜信号被正常评估并按既有口径复投，账户、订阅、桶、成交、持仓与账务恒等式 10000 一致，运算全部通过，最后 finally 关闭交易。[独立复跑记录](evidence/review-013-r13-1-independent.txt) 与送审 [r13-1-stale-market.txt](evidence/r13-1-stale-market.txt) 结论一致。
- **R13-2 指标引用失效**：57 PASS / 0 FAIL，`RESULT: PASS`，`WRAPPER_EXIT=0`，00:56:04Z–01:30:08Z，独立新建标的 `PIRWZSOHUSDT`。路径 A 指标改名 → 收盘报错 `error_count=1`、`last_error` 含指标名与状态，零新单，`STRATEGY_ERROR WARN`、`SIGNAL INFO「策略报错」`且不含「无触发」；恢复原名后新鲜 BUY 成交 1 张 FILLED，账户与桶归属、资金恒等式一致。路径 B 指标源码非法（`status=ERROR`，`last_error` 含语法错误）→ 同样 `error_count=1`、零新单、诊断带 STRATEGY_ERROR WARN 与「策略报错」；恢复源码后 K5 成功处理 `error_count` 回 0、`last_error` 清空；K6 新鲜信号成交 1 张，账务一致。脚本未带 `--with-delete`，路径 C（删除指标）未运行，属送审与本轮复跑共同的未覆盖范围。[独立复跑记录](evidence/review-013-r13-2-independent.txt)。
- **Java 诊断聚焦**：在副本上重跑 `TradeTaskDiagnosisServiceTest`（17）、`TradeDiagnosisRuntimeStateApiTest`（9）、`TradeTaskApiTest`（36），`Tests run: 62, Failures: 0, Errors: 0, Skipped: 0`，BUILD SUCCESS。**Python runner 聚焦**：副本 `runtime/python` 下 9 个 `test_strategy_runner_*` 文件 88 passed / 2 skipped（5.40 s）。B 送审的 Java 受影响 47 类 461 用例（232 + 92 + 137）、Java / Python 12 组变异、Python 全量 819 passed / 20 skipped、页面回放 26 项、第 12 轮四项隔离栈探测复跑只读了摘要证据，未独立重跑；R13-3（74 项）需重启共享隔离 Java / runner，未独立重跑，结论依赖 B 的 [r13-3-notify-restart.txt](evidence/r13-3-notify-restart.txt) 及报告。本轮未重复部署、未重启隔离栈。

### F-13 [缺陷严重性 P1] 策略连续报错自动暂停后，运行诊断仍称最新 K 线已评估、无触发

R14-1 → R13-2 / AC-4。第 13 轮要求「详情诊断显示策略或执行异常，而不是『无触发』或正常等待」。策略连续报错 5 次后，runner `bump_error` 将 `strategies.status` 置 `ERROR`（`_ERROR_THRESHOLD = 5`），此后 `fetch_active_strategies` 只取 ACTIVE，该策略不再被调度、最新 K 线不会被评估；但 `TradeTaskDiagnosisService.java` 的 `strategyErrored` 要求 `"ACTIVE".equals(strategy.getStatus())`，非 ACTIVE 时 `SIGNAL` 走 `runnerInPlace && !runnerSkippedStale` 分支，输出「行情正常：最新 K 线 … 已评估，未触发信号（无触发）」，同响应的 `STRATEGY` 却是 `BLOCK「策略状态为 ERROR，不会产生新信号：指标不存在」`。这不仅是文案矛盾：它把「策略没有运行、K 线未被评估」误报为「已评估、无触发」，与「不把未下单误报为正常无触发」这一本轮核心目标相反。ERROR 是第 13 轮自己引入的自动暂停（同一指标失效场景连续 5 根 5m K 线报错即触发，约 25 分钟可达），不是外部假设；PAUSED 等其他非 ACTIVE 状态走同一分支，同样受影响。

独立复现（[探针与用例](evidence/review-013-error-strategy-probe.txt)）：一次性副本给 `TradeTaskDiagnosisServiceTest` 加 `errorStrategyAutoPausedProbe`，`stubCandle` + `stubRunnerCursor`（进度已到最新已收盘 K 线，`updatedAt=now-60s`），策略 `status=ERROR`、`errorCount=5`、`lastError=指标不存在`，调用 `diagnose` 打印响应，断言 `SIGNAL` 文案含「无触发」——通过（`Tests run: 1, Failures: 0, Errors: 0`，2.181 s）。实测片段：

```
PROBE_STATUS=BLOCKED
PROBE_CHECK STRATEGY BLOCK | 策略状态为 ERROR，不会产生新信号：指标不存在
PROBE_CHECK SIGNAL INFO | 行情正常：最新 K 线 2026-12-18T00:53:13.533503466Z 已评估，未触发信号（无触发）
```

根因位置：[诊断服务](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java) 的 `strategyErrored` / `SIGNAL` 分支；[runner 的 bump_error 与只取 ACTIVE](../../../../runtime/python/tradepulse_runtime/strategy_runner/engine.py)。R13-2 的 B 证据（pathA-error、pathB-error）`error_count` 只到 1，策略仍 ACTIVE，所以 57 项未触达该状态；实现报告第 111 行还称自动暂停后「由 STRATEGY 检查 BLOCK 接管」，实际 SIGNAL 同时输出矛盾文案。

关闭条件：`status=ERROR`（自动暂停）时诊断不得出现「已评估」「无触发」等暗示最新 K 线被评估的文字，须说明策略未运行 / 该 K 线未被评估且与 STRATEGY 阻断一致；至少再覆盖一个非 ACTIVE 状态（PAUSED 或 DISABLED）；恢复 ACTIVE 后正常文案与行为保持；`GET /api/v1/trade-tasks/{publicId}/diagnosis` 实际响应同样成立；保留 ACTIVE 且 error_count>0 的 `STRATEGY_ERROR WARN`、runner 落后 / 缺失 / 已过窗口、`STALE_SIGNAL`、`CANDLE WARN` 等既有结论；诊断只读，不改引擎、调度或开仓路径。顺带在本轮报告更正第 13 轮报告「策略报错时进度不前进」的错误描述（证据 r13-2 pathA-error cursor=1797516900、pathB-error cursor=1797517800 显示报错 K 线也写进度；`handle_candle` 返回已处理根数，`record_runner_progress` 被调用）。详见[第 14 轮修复提示](../014/repair-prompt.md)（`PIR-Required: ["R14-1"]`）。

## 送审证据抽查

- 实施报告 `iterations/013/implementation-report.md`（SHA-256 `EBF82384C99E16E4C9C48CAEDA407B8F16A0EFB6C4F918C81E9FD536939AFECD`）自报：三项探测 44 / 57 / 74 全过，页面 26 项全过，Java 聚焦 62、受影响 47 类 461，变异的 12 组全部检出，runner 聚焦 88 passed / 2 skipped、全量 819 passed / 20 skipped、第 12 轮四项探测复跑（183 / 267 / 266 / 82）与基线持平、回归包 9 步通过。抽查 `r13-1-stale-market.txt` 44 / `r13-2-indicator-ref.txt` 57 / `r13-3-notify-restart.txt` 74 / `r13-1-ui-diagnosis.txt` 26 的 `checksSummary` 与 `RESULT: PASS`，与报告一致；抽查 Java 聚焦 62、受影响 232+92+137=461、Python 聚焦 88/2、全量 819/20、变异检查 8 组 Java 失败命中摘要，与报告一致。未逐份复核全部证据与每条断言。
- 送审提交与归属：`git diff --stat 76b9ec0 6de3fda` 仅 5 个批次文档文件（实施报告、state、3 份收尾记录），无代码变化；评审时本地与 `origin` 同名分支一致，工作区 clean（评审者改动前），`git diff` / 暂存区为空；报告自报 39 份归属文件 SHA-256 匹配、11 跟踪修改 + 1 新增测试类，A 读到 `TradeTaskDiagnosisService.java`、`strategy_runner` 的 engine / db / app 与测试清单，与提案的功能点一致。
- 既有边界与遗留：R13-2 脚本路径 C（删除指标）未运行；第 13 轮证据中隔离库遗留此前轮次的开启交易与测试账户；`chart_compute.py` 等外部文件不被本批提交；B 报告中「同一资金桶内第二张同向信号在默认口径下必被拒」的既有风控口径仍待后续确认（本轮未改）。
- 本轮评审另写入 3 份证据：[review-013-error-strategy-probe.txt](evidence/review-013-error-strategy-probe.txt)、[review-013-r13-1-independent.txt](evidence/review-013-r13-1-independent.txt)、[review-013-r13-2-independent.txt](evidence/review-013-r13-2-independent.txt)。

## 任务包与阶段

2026-12-18，PIR 自行规划，批次 `pir/2026-12-13-001-crypto-trade-lifecycle`。3.1.0 检查器返回 legacy，沿用 2.3.0 人工协议。[首轮派工](../../implementation-prompt.md) · [原方案](../../plan.md) · [来源评审](../012/review-report.md) · [本轮修复提示](repair-prompt.md) · [本轮实施报告](implementation-report.md)

| 范围 | 结果 | 证据与缺口 |
|---|---|---|
| R13-1 | PASS | 独立复跑 44/44；停更诊断、回补不补单、新鲜成交 |
| R13-2 | FAIL | 送审 57/57 与独立复跑 57/57 只覆盖 ACTIVE；自动暂停后诊断称「已评估 / 无触发」 |
| R13-3 | PASS | B 74/74 证据，摘要核对；需重启共享隔离栈，未独立重跑 |
| AC-1 | PASS | 正常创建、启用与资金归属，沿用[首轮验收](../005/review-report.md)及本轮探测围绕真实入口的回归 |
| AC-2 | PASS | runner 聚焦 88 passed / 2 skipped、全量 819 passed / 20 skipped（送审证据）；本轮未改时点口径 |
| AC-3 | PASS | 独立复跑 R13-1 / R13-2 各一笔唯一成交，复投幂等，现金、持仓、桶一致 |
| AC-4 | FAIL | R13-2 的 F-13 待修；另缺异常诊断其他原因、多订阅多桶反向隔离 |
| AC-5 | UNVERIFIED | 实盘准入与影子兼容 |
| AC-6 | UNVERIFIED | 外部回报、记账与对账 |
| AC-7 | UNVERIFIED | 目标交易所测试环境成交 |

上轮修复 1/1 → 本轮计划内新增通过 2/3。步骤 4 第二组 2/3，P0 3/4，整体 3/7。历史累计计划交付 3 轮、修复 10 轮。本轮执行者报告耗时约 6 个半小时；本轮新增一个未关闭 finding F-13。

## 下一步

第 14 轮派发缺陷修复 F-13，见[第 14 轮修复提示](../014/repair-prompt.md)。AC-4 整项在剩余条件全部验过后才计入批次：R13-2 修复通过后，仍缺异常诊断中本轮未覆盖的原因与多订阅多桶反向隔离（D3 授权范围待产品对齐，留专项）；全部 P0 通过后再派 AC-5 至 AC-7。B 修复后按既定流程自验、提交并推送，报告记录提交号与推送核实结果，state 交给独立 A 评审。A 本轮已提交评审报告、state 与第 14 轮提示；本轮评审新增的三份证据与报告一同提交。
