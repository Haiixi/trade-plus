# 第 15 轮独立评审 · 按策略评估事实的恢复过渡期诊断

## 结论

CHANGES_REQUESTED
PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"FAIL","AC-5":"UNVERIFIED","AC-6":"UNVERIFIED","AC-7":"UNVERIFIED"}

- **整体批次进度 42.9%（3/7）**，P0 为 75%（3/4）。AC-4 已通过 R6-1 人工确认、R6-2 冻结与显式恢复、R6-3 关闭与再开启、R13-1 停更行情、R13-3 通知中断与重启；F-13、F-14 已关闭。尚余本轮新发现的恢复入口对「评估报错的 K 线」诊断失实（F-15）、第 13 轮未运行的指标删除路径（R13-2 路径 C）、多订阅多桶反向隔离（D3 授权范围待产品对齐）。AC-5 至 AC-7 实盘准入、对账和测试环境成交未到派工条件。
- **第 15 轮进度 0%（0/1）**。A 在仓库外副本上独立复跑 Java 诊断聚焦 74 个用例、Python runner 聚焦 96 passed / 2 skipped 与全量 827 passed / 20 skipped、变异 m1，并在隔离栈独立复跑 B 的真实链路探测（62/62）、第 14 轮 ERROR 自动暂停探测（128/128，在 r15 代码上恢复后的过渡期文案已如实）。场景 1（未评估 K 线的过渡期）、场景 2（下一根新鲜 K 线正常评估成交）通过，F-14 的关闭条件全部成立。场景 3 的同因范围未关闭：恢复动作（`resume` 或 `addVersion`）之后，对最新一根评估报错的 K 线，诊断显示 `SIGNAL INFO「行情正常：最新 K 线 … 已评估，未触发信号（无触发）」`、整体 HEALTHY，真实链路与确定性探针均复现（F-15），R15-1 未关闭。
- **执行者评分 90/100**。扣 10 分：F-15（P1，R15-1 / AC-4）——评估事实把 `on_bar` 报错与评估成功记成同一种事实，诊断又在 `resume` / `addVersion` 清空 `error_count` / `last_error` 之后据此判「已评估 / 无触发」。派工同因范围点名的「策略修改后恢复」入口（`addVersion`）没有任何用例触达；真实链路验证把第 14 轮的 ERROR 流程换成 PAUSED 流程，未在「报错当根即恢复」的时序上取过证据。B 如实记录了报错路径写入事实的设计，并在「建议评审重点」请 A 裁决分支语义，未另扣分。证据见[真实链路 F-15](evidence/review-015-error-resume-probe.txt)、[确定性探针](evidence/review-015-errored-bar-probe.txt)、[独立复跑 R15-1](evidence/review-015-r15-1-independent.txt)、[独立复跑 R14-1](evidence/review-015-r14-1-independent.txt)。

## R15-1 场景 1、2 通过；恢复入口对「评估报错的 K 线」仍称「已评估 / 无触发」

评审开始：`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 与本地 HEAD 均为 `d359e7f6de619367b46032dd6a0a3bf68701b986`，`git pull --ff-only` 已是最新，工作区 clean（评审改动前）。送审源码提交 `3b439d84d002257c50f2cca3aa6f9686d2b6bfb6` 是 HEAD 的祖先；`d359e7f` 在其上只新增批次文档（`iterations/015/evidence/`、实施报告、`state.yaml`，19 文件 +2618/−5）；`7f81c12..3b439d8` 之间的 `b11cdf0`、`378e119` 在 `pir/` 之外无差异。送审提交 16 个文件全部在允许路径，提交内每个文件的 SHA-256 与工作区、与实施报告「修改文件」表逐一吻合；外部 `chart_compute.py`、两个导入脚本、`V63` 零改动。原始基线 `be198625602b82572dfd27949afd4f08a233f338` 未变。隔离栈沿用 B 留下的进程（Java 1847770，第 15 轮 jar；runner 1848165，第 15 轮代码；库 55432），评审未重启隔离栈、未触碰外部 Java 1551 与线上 runner。Java 与变异在仓库外副本 `/tmp/r15-review/java`（`git archive 3b439d8` 的 pom、`.mvn`、`tradepulse-bootstrap/src`）执行，探测在仓库外副本 `/tmp/r15-review`（只含探测脚本与公共模块，Python 虚拟环境链接到工作区）执行，输出不落入 B 的证据目录：

```bash
cd /tmp/r15-review/java
mvn -o -B -pl tradepulse-bootstrap -Dtest=TradeTaskDiagnosisServiceTest,TradeDiagnosisRuntimeStateApiTest,TradeTaskApiTest test
cd /tmp/r15-review
bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/015/evidence/r15-1-evaluation-fact-probe.sh run
bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/014/evidence/r14-1-auto-pause-diagnosis.sh run
bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/015/evidence/review-015-error-resume-probe.sh run
```

- **R15-1 真实链路独立复跑**：62 PASS / 0 FAIL，`RESULT: PASS`，`WRAPPER_EXIT=0`，09:00:50Z–09:20:34Z，独立新建账户 / 指标 / 策略 / 交易，标的 `PIRASM4QUSDT`。K1 被 ACTIVE runner 评估后 `strategy_evaluations.lastBarOpenTime=09:05:00Z`，诊断 HEALTHY 与「已评估 / 无触发」；暂停为 PAUSED 后诊断 BLOCKED、`STRATEGY BLOCK`、`SIGNAL WARN「策略未在运行（状态 PAUSED）…」`；K2（09:10:00Z）在 PAUSED 期间收盘，runner 进度到 K2 而评估事实停在 K1，20 秒零新单；正式 API `resume` 后立即诊断为 HEALTHY、`STRATEGY OK「策略运行中」`、`CANDLE OK` 指向 K2，`SIGNAL INFO` 精确等于「最新 K 线 2026-12-18T09:10:00Z 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单」，hint 与 at（K2 开盘）精确，全部 message 不含「已评估」「无触发」「策略未在运行」，订单仍 0；K3（09:15:00Z，收盘 120）恰好 1 条 BUY 信号、1 张 FILLED（1/1/1/1，无 K2 陈旧单），事实前进到 K3，诊断「已触发信号（BUY）」，再等 30 秒仍 1/1/1/1，账务恒等式与资金桶归属一致，`finally` 关闭交易。[记录](evidence/review-015-r15-1-independent.txt)。与 B 的送审结论一致。
- **第 14 轮 ERROR 自动暂停探测在 r15 代码上的独立复跑**：128 PASS / 0 FAIL，`RESULT: PASS`，`WRAPPER_EXIT=0`，09:00:50Z–09:50:35Z，独立新建标的 `PIRX0R9AUSDT`，脚本是第 14 轮的 `r14-1-auto-pause-diagnosis.sh`，未改动。K1 正常态、PAUSED 期间收盘的 K2、指标改名后 K3–K7 连续 5 次报错（09:40:03Z 自动暂停为 ERROR）、ERROR 期间收盘的 K8（09:40:00Z）逐项通过，非 ACTIVE 的 `STRATEGY BLOCK` / `SIGNAL WARN` 不含「已评估」「无触发」。09:45:22Z 改回指标原名并 `resume`，在第 14 轮独立复跑出现 F-14 的同一时刻（当时是「行情正常：最新 K 线 … 已评估，未触发信号（无触发）」），诊断现在是 HEALTHY、`STRATEGY OK「策略运行中」`、`CANDLE OK` 指向 K8、`SIGNAL INFO「最新 K 线 2026-12-18T09:40:00Z 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单」`，全部 message 不含「策略未在运行」，订单仍 0；K9（09:45:00Z，收盘 120）恰好 1 条 BUY 信号、1 张 FILLED（1/1/1/1，无 K8 陈旧单），诊断「已触发信号（BUY）」、HEALTHY，账务一致。[记录](evidence/review-015-r14-1-independent.txt)。B 本轮没有在真实链路上重跑 ERROR 流程，这一条补上了 F-14 字面场景的真实链路证据。
- **Java 诊断聚焦（独立重跑）**：`Tests run: 74, Failures: 0, Errors: 0, Skipped: 0`（`TradeTaskDiagnosisServiceTest` 27 = 既有 23 + 新增 4，`TradeDiagnosisRuntimeStateApiTest` 11 = 既有 10 + 新增 1，`TradeTaskApiTest` 36），BUILD SUCCESS，76 s，[记录](evidence/review-015-java-focused.txt)。既有用例的名称与断言未改，只调整夹具默认写入与进度对齐的评估事实。**Python（独立重跑）**：runner 聚焦 96 passed / 2 skipped，全量 827 passed / 20 skipped（144.70 s），[记录](evidence/review-015-python-tests.txt)。**变异 m1（独立重做）**：事实缺失时退回旧口径 → `Tests run: 38, Failures: 2`，恰好是两个新用例失败，[记录](evidence/review-015-mutation-m1.txt)。
- **文档与授权**：两份文档的改动只有运行诊断段落的段首措辞与「第 15 轮补充」，表结构、写入路径、三路判定与三条文案与实现逐字一致。runner 使用 `runtime_sandbox`（`scripts/e2e/paper_lifecycle_env.sh`、集成测试），第 13 轮起 runner 授权只维护在 `create_runtime_sandbox_role.sql`，本轮授权加在正确位置。`V64` 与 `origin/master`、`features/261211-track-b-platform`、`merge/track-ab-20261212` 等分支的最高版本（V28 / V59 / V62）无冲突。
- **F-15 真实链路**：评审专用探测（[脚本](evidence/review-015-error-resume-probe.py)，B0=09:10:00Z，独立新建标的 `PIRDGMGUUSDT`）在隔离栈上复现入口 1。指标在 B0 前改名，K1–K5 连续 5 次收盘报错，每根报错 K 线都写入评估事实；K5（09:30:00Z）在 09:35:02Z 第 5 次报错后策略为 ERROR，诊断 BLOCKED、`STRATEGY BLOCK「策略状态为 ERROR，不会产生新信号：…」`、`SIGNAL WARN「策略未在运行（状态 ERROR）…」`。09:35:03Z 改回指标原名并 `resume`（K5 收盘后 3.7 秒、K6 收盘前 296.3 秒），SQL 为 ACTIVE / `error_count=0` / `last_error` 空，进度与评估事实都停在 K5。同一秒的诊断整体 HEALTHY、`STRATEGY OK「策略运行中」`、`CANDLE OK` 指向 K5，`SIGNAL INFO「行情正常：最新 K 线 2026-12-18T09:30:00Z 已评估，未触发信号（无触发）」`，`STRATEGY_ERROR` 检查消失，全部 message 不含「报错」。下一根 K6（09:35:00Z，收盘 120）被正常评估：恰好 1 条 BUY 信号、1 张 FILLED（1/1/1/1，K1–K5 零信号），事实前进到 K6，诊断「已触发信号（BUY）」、HEALTHY，账务一致；探测 105 PASS / 0 FAIL（含仅作记录的 `[OBSERVE]` 行），`RESULT: PASS`，`WRAPPER_EXIT=0`，09:05:19Z–09:40:37Z，`finally` 关闭交易。[记录](evidence/review-015-error-resume-probe.txt)、[脚本](evidence/review-015-error-resume-probe.py)。
- **F-15 确定性探针**：两个一次性用例（真实表 + 正式 API，[输出](evidence/review-015-errored-bar-probe.txt)、[用例原文](evidence/review-015-errored-bar-probe-source.txt)）都复现同一结果：

```
PROBE015_A BEFORE status=BLOCKED … SIGNAL=策略未在运行（状态 ERROR），不会评估新的 K 线；最新 K 线 … 未产生信号
PROBE015_A RESUME → status=ACTIVE errorCount=0 lastError=null
PROBE015_A AFTER  status=HEALTHY STRATEGY=策略运行中 SIGNAL=行情正常：最新 K 线 2026-12-18T09:05:41Z 已评估，未触发信号（无触发） STRATEGY_ERROR=无
PROBE015_B BEFORE status=WARNING … SIGNAL=最新 K 线 2026-12-18T09:05:42Z 已处理：策略报错，未产生信号 STRATEGY_ERROR=…（连续 3 次）…
PROBE015_B ADD_VERSION status=ACTIVE errorCount=3 lastError=null
PROBE015_B AFTER  status=HEALTHY STRATEGY=策略运行中 SIGNAL=行情正常：最新 K 线 2026-12-18T09:05:42Z 已评估，未触发信号（无触发） STRATEGY_ERROR=无
```

### F-15 [缺陷严重性 P1] 恢复动作之后，运行诊断把评估报错的最新 K 线说成「行情正常 … 已评估，未触发信号（无触发）」

R16-1 → R15-1 / AC-4。第 15 轮派工的同因范围写明「任何让『已评估 / 未评估』失真的来源都应回到同一事实基础」，并把「策略或指标修改后恢复」列为须核对的入口。第 15 轮新增的 `strategy_evaluations` 只记录最近一次处理到哪根 K 线；runner 在 `on_bar` 报错之后也写这条事实（[engine.py](../../../../runtime/python/tradepulse_runtime/strategy_runner/engine.py) `:431-434`，`bump_error` 之后调用 `_record_evaluation`，B 的 Python 用例 `test_active_strategy_error_records_evaluation_fact` 把它固化为预期）。`StrategyService.resume`（[StrategyService.java](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/service/StrategyService.java) `:301-303`）把策略置 ACTIVE 并清空 `error_count` / `last_error`；`addVersion`（同文件 `:319-347`）在转译成功时清空 `last_error`，仅当原状态是 ERROR 才另外清零 `error_count` 并转 ACTIVE。[TradeTaskDiagnosisService.java](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java) `:342-366` 的 `strategyErrored` 要求 `last_error` 非空，恢复之后变为 false，判定落到 `strategyEvaluatedLatestBar`（只比较 `last_bar_open_time >= 最新已收盘 K 线 openTime`），对一根评估失败的 K 线输出「行情正常 … 已评估，未触发信号（无触发）」。

受损行为有两个入口、三个用例：
- 入口 1 `resume`（ERROR→ACTIVE），恢复发生在报错当根 K 线的同一周期内：真实链路上 K5 的第 5 次报错写入了评估事实，3.7 秒后 `resume`，同一秒的诊断对这根报错的 K5 给出「行情正常：最新 K 线 2026-12-18T09:30:00Z 已评估，未触发信号（无触发）」、整体 HEALTHY；确定性用例 A 同样结果。
- 入口 2 `addVersion`（转译成功）时策略 ACTIVE 且有报错：`error_count` 保留、`last_error` 清空，恢复前的「已处理：策略报错」与 `STRATEGY_ERROR WARN` 立刻变成 HEALTHY 的「已评估 / 无触发」（确定性用例 B）。原状态为 ERROR 时 `addVersion` 走同一分支。

这与 F-14 是同一家族的问题：诊断自己引导用户做的恢复动作（`STRATEGY BLOCK` 的 hint）之后，用户看到的第一屏把一根没有有效评估结论的 K 线说成正常无触发。5m 周期下落入该时序需要用户在一根 K 线内完成修复与恢复；15m / 1h / 4h / 1d 周期下「报错当根即恢复」是常态而不是例外，对长周期策略第 15 轮的修复基本不改变恢复后的第一屏。

关闭条件、必须覆盖的入口 (a)–(e) 与连续返修的定位办法见[第 16 轮修复提示](../016/repair-prompt.md)（`PIR-Required: ["R16-1","R16-2"]`）。

### F-14 关闭

F-14 的关闭条件逐条核对：策略经 `resume` 恢复后、下一根 K 线收盘并被真实评估前，最新已收盘 K 线在策略未运行期间收盘时，诊断不再显示「已评估」「无触发」，给出过渡期文案并与 `STRATEGY OK` 自洽（PAUSED 路径：独立复跑 R15-1；ERROR 路径：独立复跑 R14-1 的恢复后过渡期）；下一根新鲜 K 线被真正评估后恢复正常文案并成交，不补开陈旧订单（三次独立复跑各恰好 1 张 FILLED）；判定落在按策略评估事实上而不是只在 `resume` 路径打补丁（事实表 + 四个新服务用例 + 一个接口用例，变异 m1 被检出）；第 14 轮已通过的行为保持（74 个聚焦用例与 R14-1 的 128 项断言）。F-14 关闭。

## 送审证据抽查

- 实施报告 `iterations/015/implementation-report.md` 自报：Java 聚焦 74、Python 聚焦 96 / 2 与全量 827 / 20、变异 m1 检出、真实链路 62/62。A 独立重跑的数字全部一致；抽查 `r15-1-evaluation-fact-probe.txt` 的 `checksSummary: total=62 pass=62 fail=0` 与 `RESULT: PASS`、`WRAPPER_EXIT=0`，与报告一致；未逐份复核其余证据。
- 送审提交与归属：见上文。工作区在评审改动前 clean，`git ls-files --others` 为空，暂存区为空；B 的文档提交 `d359e7f` 只含 `pir/`。
- 既有边界与遗留：B 报告如实列出升级前置（既有库需应用 V64 并重跑角色脚本）、迁移前已有策略在一个周期内显示过渡期文案、未运行完整 `mvn test`、未做页面回放、未重跑 R13-2 全量探测。隔离库仍有此前轮次遗留的开启交易与测试账户；本轮三个独立探测各自新建账户 / 交易并在 `finally` 关闭交易（策略按脚本恢复为 ACTIVE 后保留）。`chart_compute.py` 等外部文件不属本批。
- 本轮评审写入的证据：`review-015-java-focused.txt`、`review-015-python-tests.txt`、`review-015-mutation-m1.txt`、`review-015-errored-bar-probe.txt` 与 `-source.txt`、`review-015-error-resume-probe.{sh,py,txt}`、`review-015-r15-1-independent.txt`、`review-015-r14-1-independent.txt`，探测输出均经包装脚本的残留凭据扫描。

## 任务包与阶段

2026-12-18，PIR 自行规划，批次 `pir/2026-12-13-001-crypto-trade-lifecycle`。3.x 校验器对本批（`pir_version: 2.3.0`）返回 `legacy`，沿用 2.3.0 人工协议。[首轮派工](../../implementation-prompt.md) · [原方案](../../plan.md) · [来源评审](../014/review-report.md) · [本轮修复提示](repair-prompt.md) · [本轮实施报告](implementation-report.md)

| 范围 | 结果 | 证据与缺口 |
|---|---|---|
| R15-1 场景 1（未评估 K 线的过渡期） | PASS | 独立复跑 R15-1；R14-1 在 r15 代码上的恢复后过渡期 |
| R15-1 场景 2（下一根新鲜 K 线评估成交） | PASS | 三次独立复跑各恰好 1 张 FILLED，无陈旧单，账务一致 |
| R15-1 场景 3（同因范围 / 其他入口） | FAIL | F-15：`resume` 同周期、`addVersion` 两个入口 |
| F-14 | 已关闭 | 四条关闭条件见上文 |
| AC-1 | PASS | 正常创建、启用与资金归属，沿用[首轮验收](../005/review-report.md)及本轮探测围绕真实入口的回归 |
| AC-2 | PASS | 本轮未改时点口径；Python 聚焦 96 / 2、全量 827 / 20（独立复跑） |
| AC-3 | PASS | 独立复跑三笔唯一成交，复投幂等，现金、持仓、桶一致 |
| AC-4 | FAIL | F-15 待修；另缺 R13-2 路径 C（删除指标）补验、多订阅多桶反向隔离（D3 待产品对齐） |
| AC-5 | UNVERIFIED | 实盘准入与影子兼容 |
| AC-6 | UNVERIFIED | 外部回报、记账与对账 |
| AC-7 | UNVERIFIED | 目标交易所测试环境成交 |

上轮修复 0/1 → 本轮修复 0/1（F-14 关闭，新增未关闭的 F-15）。步骤 4 第二组 3/3（R13-1、R13-2、R13-3）保持，P0 3/4，整体 3/7。历史累计计划交付 3 轮、修复 12 轮。本轮执行者报告耗时约 1 小时 5 分钟。

## 建议（不阻断）

- 第 15 轮送审时 `state.yaml` 的 `artifacts.review_report` 仍指向第 14 轮报告（该指针由 A 维护，B 无权改）；本轮改指本轮报告，派发后保留为最近一次评审。
- 既有环境的升级前置（先应用 V64、再重跑 `create_runtime_sandbox_role.sql`、最后换 runner）目前只记在实施报告，建议在正式部署清单里落一条；第 16 轮新增 V65 后同样适用。

## 核验限制

- 未独立重跑：完整 `mvn test` 与 Java 受影响 47 类、页面 / 浏览器回放（本轮无 Web 改动）、R13-3 通知中断与重启探测（需重启共享隔离栈）、R13-1 / R13-2 探测。
- F-15 的 `addVersion` 入口只有确定性证据（真实表 + 正式 API），未在真实链路重跑；`resume` 入口有真实链路证据。PAUSED→`resume` 且暂停前最新 K 线已被成功评估的情形未单独探测（事实为成功评估，「已评估 / 无触发」如实）。
- 评审探测的 `[OBSERVE]` 行只记录不断言，105 PASS 说明其余事实成立，不代表 F-15 行为正确。
- 探测的 JSON 结果未入库，只保留控制台记录；三个探测的控制台记录均通过包装脚本的残留凭据扫描。

## 下一步

第 16 轮合并派发：缺陷修复 R16-1（F-15，连续第三轮修同一入口，提示词给出已试办法、新假设、先做的最小定位检查与完整行为表）与计划内补验 R16-2（R13-2 路径 C，删除被引用指标后同名重建），见[第 16 轮修复提示](../016/repair-prompt.md)。D3 多订阅多桶反向平仓的授权范围需要用户与既有产品规则对齐后另派，不阻塞第 16 轮。AC-4 整项在上述全部验过后才计入批次；全部 P0 通过后再派 AC-5 至 AC-7。B 修复后按既定流程自验、提交并推送，报告记录提交号与推送核实结果，state 交给独立 A 评审。A 本轮已提交评审报告、证据、state 与第 16 轮提示。
