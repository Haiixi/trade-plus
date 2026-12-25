Prompt status: READY
PIR-Task: 2026-12-13-001-crypto-trade-lifecycle 16
PIR-Required: ["R16-1","R16-2"]

# 第 16 轮 · F-15：恢复动作之后，诊断不得把「评估报错的 K 线」说成「已评估 / 无触发」；补验指标删除路径

你是任务 2026-12-13-001-crypto-trade-lifecycle 第 16 轮实施者 B。根目录为当前仓库 `.`，批次为 `pir/2026-12-13-001-crypto-trade-lifecycle/`，PIR 自行规划，沿用 2.3.0 人工交接。来源为第 15 轮 iterations/015/review-report.md，结论 CHANGES_REQUESTED。原目标是从账户、指标、策略和新建交易的正常入口启停数字货币交易，验证模拟成交并接通经对账验证的实盘。AC-1 至 AC-3 通过，整体 3/7，P0 3/4。AC-4 的 F-13（第 14 轮）、F-14（第 15 轮）已关闭；本轮关闭第 15 轮评审新发现的 F-15（恢复入口对「评估报错的 K 线」诊断失实），并补验第 13 轮评审记录为未覆盖的指标删除路径（R13-2 路径 C）。

## 接手与范围

编辑前读适用项目规则及批次 state.yaml、plan.md、首轮提示词、第 13 至 15 轮相关提示词、实施与评审报告。核对任务、来源、轮次、首行 READY、提示词正文和活动指针 `artifacts.repair_prompt: iterations/016/repair-prompt.md`。分支 features/261213-trend-smc-full-chain，上游 origin 同名分支，原始基线 be198625602b82572dfd27949afd4f08a233f338。第 15 轮送审源码提交 3b439d84d002257c50f2cca3aa6f9686d2b6bfb6；其上 d359e7f6de619367b46032dd6a0a3bf68701b986（第 15 轮批次文档）与 A 的第 15 轮评审文档提交只含 `pir/` 批次文档，代码基线为 3b439d8。接手时先拉取并核对当前 HEAD 与来源提交；按第 15 轮实施报告复核文件归属与 SHA-256，保留前序成果并区分本轮续改。旧版校验器兼容提示 legacy 时按原派工人工核验，沿用未提交工作区文件摘要交接规则。

从 ITERATING / CHANGES_REQUESTED 接手，核验通过后先写 IMPLEMENTING / IMPLEMENTING。同轮按 next_action 和检查点接续。旧轮、错批、已替换、已送审、评审中或已批准的来件只读返回当前进度。无法解释的基线或归属差异保留阶段、轮次与报告指针，记录 BLOCKED、原因和恢复动作。未开工时实施报告指针保持 null。仅在指定 B 恢复且核实解除条件后接续。

范围为 tradepulse-bootstrap/、runtime/python/ 及直接相关的回归，必要时包括 apps/web/、scripts/e2e/，契约与实现同步 docs/superpowers/specs/、docs/superpowers/api/。排除 gui-test-screenshots/、gui-test-screenshots-r2/、gui-test-screenshots-r11/、外部 runtime/python/tradepulse_runtime/chart_compute.py、外部 runtime/python/scripts/import_binance_swap_data.py、runtime/python/scripts/import_cn_stock_data.py、tradepulse-bootstrap/src/main/resources/db/migration/V63__drop_redundant_lookup_indexes.sql、其他批次、在用的仓库 target jar 和线上服务。数据库迁移只用新增：`V64__strategy_evaluations.sql` 已随第 15 轮提交并在隔离库应用（Flyway 校验和已记录），不得修改其字节，需要列变更时新增 V65。`pir/…/iterations/015/evidence/review-015-*` 是第 15 轮评审证据，保持原字节；需要改造探测时复制到 `iterations/016/evidence/` 再改。使用隔离构建、独立测试库、正式 API、签名行情、默认计划路由、真实 runner 与 PAPER 资产。保留既有任务、服务和用户改动。清理限于已确认归属的本轮资源。凭据环境注入，证据脱敏。遵守现有风控、资金桶、最小权限及影子运行规则。

## 本轮必达结果

交付优先级 P0，步骤 4：缺陷修复 1 项（R16-1），计划内补验 1 项（R16-2），原计划新增派工 0 项。两项互不依赖，任一受阻不影响另一项的自验与证据；均须 PASS 才写 COMPLETED。计数单位：R16-1 = 关闭条件行为表 4 行 + 入口 (a)–(e)；R16-2 = 路径 C 的收盘报错、同名重建后新鲜成交两段。

| 必达项 | 来源 | 关闭条件 |
|---|---|---|
| R16-1 / F-15（缺陷严重性 P1）→ R15-1 / AC-4 | 第 15 轮评审：真实链路与确定性探针均复现「恢复动作之后，对实际评估报错的最新已收盘 K 线显示 `SIGNAL INFO「行情正常：最新 K 线 … 已评估，未触发信号（无触发）」`、整体 HEALTHY」，实测见下文 | 下文「关闭条件」的行为表 4 行全部成立，入口 (a)–(e) 均有确定性用例，其中 (a) 另有真实链路证据；第 14、15 轮已通过的行为不回归 |
| R16-2 / R13-2 路径 C → AC-4 | 第 13 轮评审：`iterations/013/evidence/r13-2-indicator-ref.sh` 未带 `--with-delete`，删除指标路径从未运行，属送审与独立复跑共同的未覆盖范围 | `bash …/iterations/013/evidence/r13-2-indicator-ref.sh run --with-delete` 全过（路径 A 改名、B 源码非法、C 删除并同名重建）；若发现缺陷，在本轮修复后复跑全过，并在报告逐项列出 |

## F-15 实测与根因

依据 docs/references/requirements/2026-12-09-account-trade-management-requirements.md 的运行诊断与异常解释要求及 plan.md 的 AC-4「运行故障、停用和恢复有正确动作、归因和诊断」，详情诊断必须如实说明未下单的原因。第 15 轮派工同因范围写明「任何让『已评估 / 未评估』失真的来源都应回到同一事实基础」，并点名「策略或指标修改后恢复」入口。第 15 轮实现后：

真实链路（隔离栈，第 15 轮 jar 与 runner；A 的独立探测 `iterations/015/evidence/review-015-error-resume-probe.py`，B0=2026-12-18T09:10:00Z）：指标在 B0 前改名，K1–K5 连续 5 次收盘报错，每根报错 K 线都写入 `strategy_evaluations`（K1：`lastBarOpenTime=2026-12-18T09:10:00Z`、`lastEvaluatedAt=09:15:02Z`，诊断 `WARNING`、`SIGNAL INFO「最新 K 线 … 已处理：策略报错，未产生信号」`），K5 后 `status=ERROR`；改回指标原名并 `resume`：

K5 收盘（09:35:00Z）后 3.7 秒、K6 收盘前 296.3 秒执行，两步均返回 200，SQL 为 ACTIVE / `error_count=0` / `last_error` 空，runner 进度与评估事实都停在 K5（`lastBarOpenTime=2026-12-18T09:30:00Z`，即报错的那根）。同一秒的 `GET /api/v1/trade-tasks/{publicId}/diagnosis`：整体 `HEALTHY`；`STRATEGY OK「策略运行中」`；`CANDLE OK「K 线数据正常：最近一根 K 线 2026-12-18T09:30:00Z」`；`SIGNAL INFO「行情正常：最新 K 线 2026-12-18T09:30:00Z 已评估，未触发信号（无触发）」`（`at` 为 K5 开盘，`hint` 为空）；`STRATEGY_ERROR` 检查消失，全部 `message` 不含「报错」。恢复前同一根 K 线的诊断是 `BLOCKED`、`STRATEGY BLOCK「策略状态为 ERROR，不会产生新信号：…」`、`SIGNAL WARN「策略未在运行（状态 ERROR），不会评估新的 K 线；最新 K 线 2026-12-18T09:30:00Z 未产生信号」`。记录见 `iterations/015/evidence/review-015-error-resume-probe.txt`。

确定性（一次性副本，真实表 + 正式 API；用例原文与输出见 `iterations/015/evidence/review-015-errored-bar-probe-source.txt`、`review-015-errored-bar-probe.txt`）：

```
PROBE015_A BEFORE status=BLOCKED STRATEGY=策略状态为 ERROR，不会产生新信号：… SIGNAL=策略未在运行（状态 ERROR），不会评估新的 K 线；最新 K 线 … 未产生信号
PROBE015_A RESUME → status=ACTIVE errorCount=0 lastError=null
PROBE015_A AFTER  status=HEALTHY STRATEGY=策略运行中 SIGNAL=行情正常：最新 K 线 2026-12-18T09:05:41Z 已评估，未触发信号（无触发） STRATEGY_ERROR=无
PROBE015_B BEFORE status=WARNING STRATEGY=策略运行中 SIGNAL=最新 K 线 2026-12-18T09:05:42Z 已处理：策略报错，未产生信号 STRATEGY_ERROR=…（连续 3 次）…
PROBE015_B ADD_VERSION status=ACTIVE errorCount=3 lastError=null
PROBE015_B AFTER  status=HEALTHY STRATEGY=策略运行中 SIGNAL=行情正常：最新 K 线 2026-12-18T09:05:42Z 已评估，未触发信号（无触发） STRATEGY_ERROR=无
```

两个用例里最新已收盘 K 线 T 的评估事实都来自 `on_bar` 报错路径（`runtime/python/tradepulse_runtime/strategy_runner/engine.py:431-434` 在 `bump_error` 之后调用 `_record_evaluation`），即该策略对 T 的评估是失败的。`StrategyService.resume`（`tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/service/StrategyService.java:301-303`）把 `status` 置 ACTIVE、`errorCount=0`、`lastError=null`；`StrategyService.addVersion`（同文件 `:319-347`）在转译成功时清空 `lastError`，仅当原状态为 ERROR 才另外清零 `errorCount` 并转 ACTIVE。`TradeTaskDiagnosisService`（`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java:342-366`）的 `strategyErrored` 要求 `last_error` 非空，恢复后变 false，于是落到 `strategyEvaluatedLatestBar`（只比较 `last_bar_open_time >= 最新已收盘 K 线 openTime`），给出「行情正常 … 已评估，未触发信号（无触发）」。周期越长（15m / 1h / 4h / 1d）「报错当根即恢复」越是常见时序；5m 下用户在同一根 K 线内完成修复与恢复时同样落入。

根因：按策略评估事实只记录「最近一次处理到哪根 K 线」，不记录这次处理的结果；而 SIGNAL 文案又借助会被恢复动作清空的 `error_count` / `last_error` 推断这根 K 线的评估结果。F-13（非 ACTIVE）、F-14（未评估 K 线）各修好一种状态，同一家族的「评估报错」仍失实。

## R16-1 关闭条件：SIGNAL 判定的完整行为表

前提：策略运行中（`STRATEGY OK「策略运行中」`），最新已收盘 K 线为 T，runner 进度到位且未按陈旧处理（即第 15 轮的 `runnerInPlace && !runnerSkippedStale` 分支）。T 上有信号时维持「已触发信号（side）」优先，不在表内。其余按「本策略 × 标的 × 周期」的评估事实（须含最近一次评估的结果）判定：

| 评估事实 | 现状（第 15 轮） | 关闭条件 |
|---|---|---|
| 无事实，或落后于 T，或结果未知（升级前的既有行） | 过渡期 INFO「最新 K 线 T 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单」 | 保持 |
| 到 T，最近一次评估成功，T 上无信号 | 「行情正常：最新 K 线 T 已评估，未触发信号（无触发）」 | 保持 |
| 到 T，最近一次评估报错；策略仍 ACTIVE、`error_count>0`、`last_error` 非空（未做恢复动作） | 「最新 K 线 T 已处理：策略报错，未产生信号」+ `STRATEGY_ERROR WARN` | 保持（第 14 轮口径） |
| 到 T，最近一次评估报错；报错状态已被恢复动作清除（`resume` 后 ACTIVE / `error_count=0` / `last_error` 空；或 `addVersion` 后 `last_error` 空而 `error_count` 任意） | **「行情正常：最新 K 线 T 已评估，未触发信号（无触发）」，整体 HEALTHY —— F-15** | 全部 `message` 不得出现「行情正常」「已评估」「无触发」；须说明这根 K 线评估报错、未产生信号，策略已恢复运行，下一根 K 线收盘后才会重新评估，这根 K 线不会补单；`level INFO`、整体 `HEALTHY`、与 `STRATEGY OK` 自洽、不误报「策略未在运行」；`hint` 不引导重复恢复；`at` 为 T |

参考文案（可微调，但代码、测试、文档、真实响应须逐字一致）：「最新 K 线 T 在策略报错时处理，未产生信号；策略已恢复运行，等待下一根 K 线收盘后才会重新评估，这根 K 线不会补单」，hint「无需重复恢复策略；旧 K 线不会补开订单」。

必须覆盖的入口（每项至少一条确定性用例；口径按上表）：

- (a) `resume`（ERROR→ACTIVE）发生在报错当根 K 线的同一周期内——另需真实链路证据；
- (b) `addVersion`（转译成功）时策略 ACTIVE 且 `error_count>0`；
- (c) `addVersion`（转译成功）时策略 ERROR（转 ACTIVE、清零）；
- (d) 报错当根之后又有 K 线在 ERROR / PAUSED 期间收盘，再恢复——第 15 轮过渡期文案保持；
- (e) 指标修好但未对策略做恢复动作（ACTIVE、`error_count>0`、`last_error` 非空）——下一根成功评估前仍「已处理：策略报错」。

事实写入的约束：runner 只在策略 ACTIVE 且真正执行 `on_bar` 后写入；成功（含 FLAT）记成功，报错记报错；`GREATEST` 单调语义保持，乱序 / 重放旧 K 线不得改写更新 K 线的时间与结果，同一根重放以最近一次结果为准；非 ACTIVE 不写；写入失败仍为 best-effort，不影响评估 / 信号 / 错误计数 / 资金主路径；迁移只用新增 V65（既有行按「结果未知」处理，走过渡期文案，最长一个周期后自然更新）。诊断保持只读，不改评估、信号生成、开仓校验或资金路径，不补开陈旧订单。`STRATEGY_ERROR`、`RUNNER`、`CANDLE`、`STALE_SIGNAL`、`LAST_REJECTION`、`TODAY_ORDERS` 及非 ACTIVE（ERROR / PAUSED / DISABLED / 策略不存在）的 `SIGNAL WARN` 与 `STRATEGY BLOCK` 文案不变。

## 连续返修：已试办法、新假设与最小定位检查

运行诊断的 SIGNAL 判定已连续两轮返修（第 14 轮 F-13、第 15 轮 F-14），本轮不得照搬「再加一个状态条件」的做法。

- 已试过并证明不够的办法：① 用策略当前状态做条件（第 14 轮）——非 ACTIVE 已如实，但 ACTIVE + 进度到位仍被推断为已评估；② 只记录「最近处理到哪根 K 线」（第 15 轮）——未评估的 K 线已如实，但报错的 K 线仍被当作已评估。两轮的实现都对各自点名的场景成立（A 均独立复跑确认），环境与工具无差异；缺口在于每轮的验证只覆盖点名的时序，没有任何用例枚举「恢复动作清空状态后」的组合，`addVersion` 入口从未被测试触达。
- 新假设：问题不在某一个入口，而在事实不含「结果」，文案又依赖会被清空的状态。只要事实带结果、SIGNAL 四个分支只依赖（策略是否运行、事实时间、事实结果、T 上是否有信号），这一入口就没有剩余组合。
- 最小定位检查（先做，再改代码）：在一次性副本里给 `TradeTaskDiagnosisServiceTest` 加参数化用例——固定 T，用例名标明「T 的真实评估结果是成功还是报错」，遍历 `status` × `error_count` × `last_error` × 事实时间（无 / 落后 / 到 T），对当前代码跑一遍并在报告贴出失实的组合。预期恰好是「事实到 T、T 的真实结果为报错」且策略 ACTIVE、`last_error` 为空（`error_count` 为 0 或大于 0）的组合，对应行为表第 4 行的入口 (a)(b)(c)；其余组合应如实。若还有其它组合失实，逐项列入报告并一并修复；若上述组合在当前代码上意外如实，先对齐版本与夹具再继续，不得据此跳过。
- 不同结果的修复方向：行为表全部成立后，按上表实现；若实现后仍有一行失败，说明事实写入与诊断判定不同源，先修写入路径。

## 所需修改与测试

1. 迁移 V65：给 `strategy_evaluations` 增加最近一次评估结果列（含默认「未知」与注释），只新增；实体、仓库同步，Hibernate validate 通过。`create_runtime_sandbox_role.sql` 的授权范围核对后保持或补充（同一张表，预期无需新增）。
2. Python runner：`db.record_strategy_evaluation` 与 `engine._record_evaluation` 带结果写入，成功与报错两条路径各自写入对应结果；`test_strategy_runner_evaluation_fact.py` 更新并补充（成功记成功、报错记报错、非 ACTIVE 不写、乱序 / 同根重放不改写更新 K 线的结果、best-effort 回滚不影响信号、SQL 参数与 commit）。
3. 诊断：`TradeTaskDiagnosisService` 按行为表改造 SIGNAL 分支；`TradeTaskDiagnosisServiceTest` 把最小定位检查的参数化用例留作回归，并补入口 (a)–(e)；`TradeDiagnosisRuntimeStateApiTest` 把 `review-015-errored-bar-probe-source.txt` 的两个探针用例改写为回归用例（真实表 + 正式 `resume` 与 `POST /api/v1/strategies/{publicId}/versions`），断言新文案。既有 27 + 11 + 36 个用例全部保留并通过。
4. 变异检查：把新分支退回第 15 轮口径（事实到位即「已评估 / 无触发」），确认新增用例失败；在一次性副本做，记录命令与结果。
5. 文档：`docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` 与 `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` 的运行诊断段落追加第 16 轮补充，修订第 15 轮补充中「`on_bar` 报错后同样写入」与「事实到位即已评估」的表述，使文档与新行为表逐字一致。
6. 复跑：Java 聚焦三个类（含新增）全部通过；Python 聚焦 10 个 runner 文件与全量通过。

## 真实链路与回归

隔离栈按第 15 轮流程部署本轮 jar（含 V65，Flyway 应用后重跑角色脚本）并重启隔离 runner；不触碰外部 Java 与线上服务。以下探测各自新建对象并在 `finally` 关闭交易，可并行：

- R16-1：把 `iterations/015/evidence/review-015-error-resume-probe.py` 与 `.sh` 复制为 `iterations/016/evidence/r16-1-error-resume-probe.py` 与 `.sh`，把 `[OBSERVE]` 块改成对恢复后诊断的精确断言（SIGNAL 等于实现文案、`level INFO`、整体 HEALTHY、全部 `message` 不含「行情正常」「已评估」「无触发」「策略未在运行」、无 `STRATEGY_ERROR`、订单仍 0），其余断言保留；运行全过。预期 K1–K5 报错、K5 后 ERROR、同周期修复并 `resume` 后为新文案、K6 新鲜评估成交 1 张 FILLED 且事实为 K6 / 成功。
- R16-1 回归：第 15 轮 `r15-1-evaluation-fact-probe.sh run` 原样重跑全过（PAUSED 期间收盘的 K 线在恢复后仍为过渡期文案；K3 新鲜成交；事实前进）。
- R16-1 回归（建议）：第 14 轮 `r14-1-auto-pause-diagnosis.sh run` 原样重跑，确认 ERROR 期间收盘的 K 线在恢复后为过渡期文案、K9 成交；未跑则在报告写明并引用第 15 轮评审的独立复跑证据。
- R16-2：`bash …/iterations/013/evidence/r13-2-indicator-ref.sh run --with-delete` 全过；若任一段失败，先对齐版本与夹具，再按本批口径修复并复跑。

## 送审与报告

独立可验项一次核完。记录全部命令、输入、实测、未执行项和证据限制。PARTIAL、有修改的 BLOCKED 和送审时记录未提交文件相对路径、归属、SHA-256 或 DELETED，更新 workspace.current_*。仅余外部阻塞时记录原因、解除条件及恢复角色。R16-1、R16-2 及受影响回归全 PASS 后写 COMPLETED，切 READY_FOR_REVIEW / IMPLEMENTING，next_action 交独立 A；本轮改动提交并推送，报告记录提交号与推送核实结果。B 只维护本轮 phase、status、next_action、blocker、workspace.current_* 和实施报告指针。历史、轮次、结论与派工由 A 维护。D3 多订阅多桶反向授权仍待产品对齐，不在本轮；AC-4 其余（多订阅多桶反向隔离）及 AC-5 至 AC-7 等后续派工。
