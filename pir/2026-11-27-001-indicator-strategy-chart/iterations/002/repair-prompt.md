Prompt status: READY

# 第 2 轮修复提示词 · 超级趋势收盘上图

你是代理 B。任务 ID 为 `2026-11-27-001-indicator-strategy-chart`，批次相对路径为 `pir/2026-11-27-001-indicator-strategy-chart`。本轮为交付优先级 P0 的缺陷修复，来源为本批次第 1 轮独立 `review-report.md`，结论 CHANGES_REQUESTED。目的为恢复 AC-01（收盘信号上图）与 AC-02（图表计算与交易隔离），并达到首轮交接的脱敏要求。五项必达结果全部通过才送审。

## 接手、范围与基线

- 规划来源为 PIR。原 `plan.md`、`implementation-prompt.md`、`implementation-report.md`、独立 `review-report.md` 和本轮活动提示词都在同一批次。阅读仓库规则和 `.cursor/rules/superpowers-docs.mdc`。源参考是 `docs/references/strategy/超级趋势特殊形态策略.txt` 及 `docs/superpowers/` 中本批次对应设计、原计划、API 和评审。
- 在当前会话的工作根 `.` 打开批次的 `state.yaml`。核对任务、批次、iteration=2、来源评审、活动指针 `artifacts.repair_prompt=iterations/002/repair-prompt.md`、提示词实际字节及 READY 首行。新接手为 `ITERATING / CHANGES_REQUESTED`。错误身份、旧轮或已替换来件只读返回当前派工。已送审、在审、已批准时只返回已有报告和状态。同轮实施中按 next_action、文件摘要和证据恢复。BLOCKED 仅在 B 是恢复方且解除条件经核验后继续。活动派工或基线自身冲突时保留阶段、轮次、报告和文件，记录阻塞及恢复动作。
- 原始 `ae7ce499c592692303375f4d938ceedac4f4977d`，原始材料 `7e36ee3c9029866b49acc31df2250848ca367bb3`，本轮预期 HEAD `85dbcab0a9df1445bcd8bf5ffa6c318de4e3d568`。源头初始 README 与六份参考材料共 7 项见 evidence/baseline.json。首轮 B 留有 56 个产品/测试/API 文件（8 改、48 增）。清单 `evidence/final/workspace-files.sha256` 固定原字节，本轮开始前核验这些文件与 Git 的基线至 HEAD、暂存、未暂存和未跟踪四部分。活动状态和 A 评审产物属于 PIR 阶段变更。对既有修改按内容归属接续；不得回退或误认成新写的文件。
- 可改 `runtime/python/tradepulse_runtime` 的图表/指标计算适配及对应 `runtime/python/tests`，`tradepulse-bootstrap/src/main/java/com/tradepulse` 中相关 chart/indicator 接线、对应 `tradepulse-bootstrap/src/test`，`apps/web/src/features/markets`、`apps/web/tests` 以及 `docs/superpowers/api/2026-11-27-indicator-strategy-chart-api.md` 中受影响的协议。本轮证据及报告放入当前批次。排除 .git、deploy、execution_engine、原稿/归档、敏感配置及无关模块。采用一名写者，不自行提交、不访问实盘或传出用户源码。保留 CRUD、原 v1 输出和既有交易订阅。
- 核验完毕才设置 `IMPLEMENTING / IMPLEMENTING`。先从本地处置 E1，其他修复可继续使用本地脱敏材料。旧证据的原始 URL 不得写入聊天、报告、日志或新的副本。

## 本轮五项必达结果

| 编号及依据 | 输入、验证入口与通过条件 |
|---|---|
| E1 证据脱敏（首轮交接要求） | 浏览器驱动目前把完整 WS URL 写入 wsConnections[].url。在采集时仅保留验收所需地址字段，使用合成查询令牌测试落盘。就地清理 evidence/r2/final-run/evidence.json、evidence/r2/implementer-final-runs/out-final-1.evidence.json、out-final-2.evidence.json 的 33 次令牌出现，保留其余验收事实，检查新旧证据均无凭据，扫描只报告位置和计数。保留首轮历史摘要，本轮记录脱敏后摘要。 |
| E2 全部图表计算入口隔离（R4 / AC-02） | 同一会话挂既有指标及手工策略。覆盖建会话、收盘、改参、回放及退出，验证两种来源实际执行的进程/服务都有所需限制，不继承数据库与交易配置，计算可终止。原 v1 本地分支在 IndicatorRuntimeClient.java:255 直接继承环境，快照、收盘分别由 ChartStudyService.java:968、ChartIncrementService.java:511 调用。用仅含合成标志的受控启动探针验证 PG_DSN、SPRING_DATASOURCE_PASSWORD 及交易命名空间不进入两个图表 worker，覆盖有通用 Runtime 配置与本地计算路径。正常 v1 样本数值、OFF/PAPER/模拟 LIVE 交易写入/调用零增量和已有阳性对照仍通过。 |
| E3 Pine 逐根计算（R1 / AC-01） | 默认参数喂入 10 根相同 (100,101,99,100,100)，上轨预期 [0,na×8,112]。按下方 129 根反例重放，原稿使用前根 newHigh/newLow；预期 10:25 UTC reversalUp、openLong，10:40 closeLong、long_count=0。补对称的前低分支、缺值及 checkpoint 恢复。以独立期望核验，再生成修正后的固定 1,500 根序列/摘要，标明相对首轮的差异。复验同根顺序、96.4% 空头止盈、TD 盈利条件和整段/逐根一致。 |
| E4 真实主图断线及缩放（R2 / AC-01） | 从正常行情页挂既有指标和私有超级趋势。受控七根值 [10,10,null,null,null,10,10] 中两段应当可见，中间三根对应列无跨越缺口的趋势线像素。原实现中三列各有 2 个错误像素。补同类取值分段检查；用真实组件及产品入口验证断线、两组填色、隐藏 HL2、两种形态和四种开平、同根顺序。强制有效滚轮或等效真实缩放，前后可见时间跨度有实质变化，线/标记仍与目标蜡烛对齐。复验移除、切换标的、切周期及无残留。仅提交脱敏证据。 |
| E5 收盘增量与重算同终态（R3 / AC-01） | 已有 2 根、limit=2、同一批新增 3 根；已有 2,000 根、limit=2,000、同一批新增 2,001 根。通过正常通知/WS 或等效的真实增量服务接前端 reducer，预期终态分别严格为最后 2/2,000 根，与固定起点服务端重算对齐。预热用 limit=125、已有 120 根、再收 1 根，前端面板、补发后的状态和服务端快照应都变为 ready。覆盖真实同根事件时间、ID 与序号、重复/重连/asOf；以归档 420+26、limit=300 对照防回归，按修正的 Pine 结果核对。 |

**E3 的 129 根反例** 从 2026-01-01 00:00 UTC 起每 5 分钟一根，factor=0.5，其余默认。用 tests/chart_testkit.py 的 make_bar 和 run_reference。前 120 根 OHLCV 都是 (100,100.3,99.7,100,100)。追加以下九根。预热、仓位与事件时间分别比较。

```text
100,100.1,98.5,100,100
100,100.8,99.9,100.6,100
100.6,100.9,100.4,100.8,100
100.8,100.9,100.4,100.7,100
100.7,100.9,100.4,100.7,100
100.7,100.9,100.4,100.7,100
100.7,101.8,100.6,101.7,100
101.7,102.9,101.6,102.8,100
102.8,102.85,101.9,102.35,300
```

本轮修复分母 5，原目标整项增量按 AC-01、AC-02 各自全部退出条件统计。新计划内交付为 0 项。其余 P0 为 AC-03 渲染预算、AC-04 模板语义。其余 P1 为 AC-05 至 AC-12，待 A 独立验过全部 P0 后派发。G6 为用户另选的 P2。

## 自验、验证入口及交接

- 先复现各缺陷或确认合成标志结果，修后逐项重跑并附最小输入、预期/实测、版本及证据。若新增协议字段，同步契约、重连处理与回归。
- 在 runtime/python 用仓库解释器、Windows PYTHONUTF8=1，运行 `python -m pytest -q tests/test_chart_compute.py tests/test_chart_supertrend_reference.py tests/test_chart_studies_no_trade_side_effects.py tests/test_indicator_compute.py tests/test_indicator_transpile.py tests/test_indicator_transpile_corpus.py tests/test_transpile.py` 及新反例。
- JDK 25 与本地隔离 PostgreSQL，仓库根运行 `mvn -pl tradepulse-bootstrap "-Dtest=Chart*Test,CandleNotifyListenerApiTest,MarketdataWsHandshakeInterceptorTest,CustomIndicatorApiTest,StrategyApiTest" test` 及新增回归。保存脱敏汇总；只在隔离环境使用合成标志、模拟 LIVE。
- 在 apps/web 跑 lint/build，仓库根用 `node --experimental-strip-types --test apps/web/tests/trendMacd.test.ts apps/web/tests/crosshairSync.test.ts apps/web/tests/chartStudyState.test.ts apps/web/tests/chartStudyRender.test.ts apps/web/tests/wsSubscriptionTracker.test.ts` 及新增用例。真实本地后端和浏览器运行修复后的 `node apps/web/tests/browser/chart-studies.e2e.mjs --out <本轮证据目录>`，复核实际缩放、缺口像素、凭据零残留与清理。首轮存在既有 lint 与全量 Python 失败，按实际结果说明影响。
- 同轮修复可恢复的问题。若剩余事项确受外部环境阻塞，先做可独立推进的工作，再将报告记为 PARTIAL 或 BLOCKED 并写明恢复条件。保存时刷新 workspace.current_revision、workspace.current_dirty_files 和本轮报告指针，对本轮相关未提交文件逐个记录路径、归属、SHA-256 或 DELETED。五项均有 PASS 才写 COMPLETED，设为 READY_FOR_REVIEW / IMPLEMENTING，交独立 A 评审。B 不改变 iteration、history 和后续派工。报告写 `iterations/002/implementation-report.md`，记录未跑项目及原因。

## 实施报告格式

```markdown
# 实施报告

## 状态
COMPLETED | PARTIAL | BLOCKED

## 摘要

## 工作区与基线
- 任务 ID 和相对批次路径：
- 本地任务根目录：
- 提示词基线版本：
- 当前版本：
- 已有未提交文件：
- 本任务负责的修改文件：
- 生成的 PIR 文档：

## 修改文件
| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `<path>` | | |

## 关键决策
-

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| | | | PASS / FAIL / SKIPPED / ENV_BLOCKED | |

补充受影响项的复验结果和外部阻塞的恢复条件。可选检查单独标明，说明其与本轮验收标准的关系。报告与附件中的证据均应脱敏。

## 阶段进度
记录本轮交付优先级（如适用）、涉及的步骤、首次实测通过的结果及证据、同级待办与恢复条件。同轮包含修复和原目标增量时分别统计。能从工作记录区分修复用时的，附实际耗时和依据，供评审汇总。

## 相对于提示词的偏离
- 无，或逐项描述偏离及其原因。

## 未解决问题与风险
-

## 建议评审重点
-
```
