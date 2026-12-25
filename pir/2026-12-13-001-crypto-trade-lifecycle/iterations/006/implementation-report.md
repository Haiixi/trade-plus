# 实施报告

## 状态
COMPLETED

## 摘要

第 6 轮交付 P0 的 AC-4 第一组：人工确认（R6-1）、账户冻结与显式恢复（R6-2）、关闭与再开启（R6-3）。三项都在隔离环境的真实链路上实测通过：最终一次完整运行 226 项检查 0 失败，隔离库只读复核与接口输出逐条一致，受影响回归全部通过。

- **本轮没有修改任何产品代码、测试或脚本。** 动手前读代码确认三条路径已有实现和单测；实测没有发现与派工通过条件不符的缺口。新增的只有本轮证据目录下的实测脚本与证据文件。
- **实测中发现四处需要评审裁决的既有行为**（关闭撤单后计划回退为待执行、冻结账户预检仍放行、冻结期自动交易的诊断文案、同令牌重执返回 409），均只记录未改动，见「未解决问题与风险」。
- **界面核实只做到代码映射和标签单测**，没有做真实渲染：本会话没有可用的浏览器工具，仓库也没有安装浏览器自动化依赖。没有界面改动，因此未触发「界面改动需验证实际渲染与交互」。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`be198625602b82572dfd27949afd4f08a233f338`（分支 `features/261213-trend-smc-full-chain`）
- 当前版本：`be198625602b82572dfd27949afd4f08a233f338`（未提交，暂存区为空）
- 已有未提交文件：三个未跟踪截图目录 `gui-test-screenshots/`、`gui-test-screenshots-r2/`、`gui-test-screenshots-r11/`（排除）；外部改动 `runtime/python/tradepulse_runtime/chart_compute.py`（`3625d1854029fc42…`，本轮未触碰，字节未变）
- 本任务负责的修改文件：下表 16 个，**本轮全部未改**。接手时逐项与第 5 轮报告比对一致，送审前再次比对一致。本轮新增文件全部位于 `iterations/006/evidence/`，属 PIR 证据，不在 `allowed_paths` 的源码范围内。
- 生成的 PIR 文档：`iterations/006/implementation-report.md`（本文件）、`iterations/006/evidence/`（24 个文件）、`state.yaml`；`iterations/006/repair-prompt.md` 由 A 生成

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `runtime/python/tradepulse_runtime/strategy_runner/app.py` | 第 2、4、5 轮；第 6 轮未改 | `269b691eae447e917e5bec8e9ccfceb00f976053f80a32903533496b7d029688` |
| `runtime/python/tests/test_strategy_runner_sweep.py` | 第 4、5 轮，29 用例；第 6 轮未改 | `ddc7238f61e521f43ec618332a3afc18fcae92f670bdab3139e5462e73b25b56` |
| `scripts/e2e/paper_lifecycle_env.sh` | 第 2、3、4 轮；第 6 轮未改，仅作为撮合 worker 归属启停与状态查询的入口 | `e08122120e2726bb122d7e614cd72e490b1ba35a1d14569e2572a1fbad68780d` |
| `runtime/python/tradepulse_runtime/strategy_runner/engine.py` | 第 1–3 轮；第 6 轮未改 | `78e8373e3fba736037ce9585339bc80b21736a5de6581ef513e11fa83cf83acb` |
| `runtime/python/tradepulse_runtime/strategy_runner/executor.py` | 第 2、3 轮；第 6 轮未改 | `7ffc430abc2b0d5ae48e27b341b1529cd3008b8922b0b68b63bbad0eca494506` |
| `runtime/python/tradepulse_runtime/strategy_runner/db.py` | 第 1 轮；第 6 轮未改 | `8424e4654e012c20aab335295a863675eda552b9a37c6ab9188757766a37398a` |
| `runtime/python/tests/test_strategy_runner_event_order.py` | 第 2、3 轮，15 用例；第 6 轮未改 | `b15c5c78c246f74814d986ba1187f83e01f622bb8c4e2d7fb3eb5f67af1589dc` |
| `runtime/python/tests/test_strategy_runner_indicator_ctx.py` | 第 1、2 轮；第 6 轮未改 | `37c3d482318d3e63e2ea55f95f158390680701e238aa25cd01ad79c5e78f3c2a` |
| `runtime/python/tests/test_strategy_runner_role_sql.py` | 第 2 轮；第 6 轮未改 | `f5a86cf929725c18bf680613f9dd022d6eb04ceeaf91555ea55eddd9f5c8e2ff` |
| `scripts/e2e/paper_lifecycle_check.py` | 第 2、3 轮；第 6 轮未改，仅作为 AC-1、AC-3 回归入口复跑 | `128ba15d9542f656335982277b6c2a3fe0cb53d54f19e4d6affebbc25202e0bc` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java` | 第 2、3 轮；第 6 轮未改 | `c9e788ec147376a34e533fa9ea65be159042557de7b7dfb8db2f3821533dd0d6` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTradeBoundaryTest.java` | 第 2、3 轮，9 用例；第 6 轮未改 | `625f215a90bc058649d140841ed4f87c00f6059bd85242eb13f582556b399487` |
| `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` | 第 1、2 轮；第 6 轮未改 | `ac6c90f3a988c091b6fcb7b9cdf0cc27bd6086d4964e6f4cb86af74d166c0db8` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/repo/TradeTaskLogRepository.java` | 第 2 轮；第 6 轮未改 | `c97689ace7885624a59c6061b16b0fd1d6022eb450aec2369492e803daa9fdf8` |
| `tradepulse-bootstrap/src/main/resources/application.yml` | 第 2 轮注释；第 6 轮未改 | `614d2a5ba678f85063f26401f6eeb0cad8a196de4e3c4385252e56abe5feee0d` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTest.java` | 第 2、3 轮；第 6 轮未改 | `a9da26a1f03138a70a2193a4446288871c35a40313e5e5f4cddaa60c4c32b86e` |

上表 16 行由命令生成并比对。本轮证据（`iterations/006/evidence/`，SHA-256 前 16 位）：

- 实测脚本：`r6-1-trade-control.sh` 95bc96c489772a16、`r6-1-trade-control.py` 2e595f18c75ba117
- 最终完整运行（第 3 次）：`r6-1-trade-control.txt` da65cd7eeda6df8e、`r6-1-trade-control-20261215T042754Z.json` 6a637a739c19f395、`r6-1-execution-log-before-stop.txt` 85ce380fef30b4c2
- 保留的前次尝试：`r6-1-trade-control-attempt-1.txt` 30b17dd81bcaa097、`r6-1-trade-control-20261215T024309Z.json` 5b035b7908bb3274、`r6-1-trade-control-attempt-2.txt` ce63bebd69341ba3、`r6-1-trade-control-20261215T034514Z.json` a46f4d5618fee294
- 预检与冒烟：`r6-1-preflight.txt` 6db11b38f3aae0f2、`r6-1-smoke.txt` b234b036492c2d94、`r6-1-smoke-attempt-1.txt` 99936506596b7cd5、`r6-1-smoke-attempt-2.txt` 5d2d07cbcca28c4c、`r6-1-smoke-attempt-3.txt` a6ac2c63d69becc6
- 回归：`r6-1-regress.txt` 45a3c39514c3009a、`r6-1-python-full.txt` 2edc51b8b2f3e346、`r6-1-real-chain-console.txt` cff5fa0f222ba064、`r6-1-real-chain/paper_lifecycle_20261215T001857Z.json` f7da94768cb56b82、`r6-1-real-chain/paper_lifecycle_20261215T002007Z.json` 08a1ea4e970f91d5、`r6-1-stack-status-before.txt` a535e0e21df2e31c、`r6-1-stack-status-after.txt` a535e0e21df2e31c
- 主会话验收：`r6-1-db-final-state.txt` 4e9fe9f3f75c179a、`r6-1-process-check.txt` a465a937d6a5a3e2、`r6-1-main-rerun.txt` 40ef7a3e67bc64e2

## 关键决策

- **先实测，按实测缺口决定是否修复。** 动手前把三条路径的后端语义逐项读清（接口、状态字面量、日志事件、守卫条件），确认都已有实现和单测，于是把本轮做成「用真实链路取证」。实测结论是与通过条件一致，所以没有产品改动。
- **三个场景并行跑在同一条时间线上。** 每个场景用独立的新账户、策略和标的，因此订阅互相独立。这样安排是为了避开「单订阅每日最多 3 条计划」的规则，也让约 36 分钟的时间线同时覆盖三项，而不是串行的 70 分钟以上。
- **为了让「未成交挂单」可取证，短暂停止撮合 worker。** 模拟市价单在 worker 运行时约 1–2 秒成交，关闭交易时不会有未成交单。脚本在人工确认的成交完成之后停 worker（第 13 分钟），让关闭场景的第二笔订单停在 `NEW`，关闭交易时核对撤单，再恢复 worker 并确认它不补成交。停启只通过 `scripts/e2e/paper_lifecycle_env.sh` 里带归属校验的 `stop_pid`、`start_execution`、`check_workers`，包装脚本设了退出陷阱保证 worker 被恢复。
- **测试账户的卫星层比例设为 40%。** 新建账户默认卫星层 30%，1000 的资金桶对应上限 240；同一桶的第二笔订单（约 143 名义）会被 `LAYER_CAP_EXCEEDED` 拒绝，关闭场景就产生不了第二笔订单。脚本在开启交易前，经正式接口 `PUT /api/v1/positions/allocation` 把本次自建的三个人工测试账户从核心 60 / 卫星 30 / 储备 10 调为核心 50 / 卫星 40 / 储备 10。这是测试数据的配置，风险规则、默认值和产品代码都没有改。调整前后的值记在最终输出第 12、14、16 行；修复前建的账户没有分配行，可作默认值对照。
- **所有尝试的输出都保留。** 完整运行做了 3 次、冒烟 4 次，前次的失败原因和证据没有被覆盖，便于评审判断哪些是脚本问题、哪些是产品行为。
- **发现的既有行为只记录不修改。** 实测中看到的四处行为都不在本轮通过条件内，且改动它们会扩大范围或改变产品语义，所以写进风险交评审裁决。
- **界面证据按能做到的程度如实标注。** 代码映射的行号由主会话逐条核对，标签映射由 Web 单测覆盖；没有做的渲染验证明确写为未做。

## 本轮必达结果自验

最终证据取自第 3 次完整运行（2026-12-15 04:27:54Z 启动，T0 为 04:35:00Z，05:11:10Z 结束，2595.6 秒，`226 PASS / 0 FAIL`，`RESULT: PASS`）。三个场景的对象：账户 A1、A2、A3（各 10000 现金）、策略 S1、S2、S3、标的 `PIR6IMYS3USDT`、`PIR6CSS2LUSDT`、`PIR6XVYS4USDT`、交易 T1（人工确认）、T2、T3（自动执行），均为本轮新建。下表行号指 `evidence/r6-1-trade-control.txt`。

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R6-1 / AC-4 人工确认 | 建 `MANUAL` 交易并开启；送一根新鲜有效上穿（收盘 112）；等 ≥ 2 个轮询周期；按仓位页的批准 → 风险预检 → 携 `orderToken` 执行流程确认 | 第 1 根触发 bar 产生 `DRAFT` 计划和 `MANUAL` 影子；等待 15 秒以上计划仍为 `DRAFT`，订单、成交、持仓为 0，现金 10000；诊断给出「执行方式为人工确认，信号生成计划后等待人工执行」。批准后计划变 `APPROVED`，预检返回允许和令牌，执行返回 200，订单 `FILLED` 且恰好 1 笔成交；订单 `autoExecuted=false`、来源为计划；计划、订单、成交、持仓数量一致（1.2755102），归属本交易和资金桶，现金 9928.5714288 加保证金 71.4285712 等于 10000。同令牌重复执行返回 409，新令牌执行也返回 409；重投该 bar 返回 `changed=0, unchanged=1`；订单、成交、持仓、现金均不变。第 2 根触发 bar 只产生第 2 份 `DRAFT` 计划，订单仍为 1 | PASS | 第 67、89–115、129 行；`evidence/r6-1-db-final-state.txt`「订单按任务」「计划」 |
| R6-2 / AC-4 冻结与显式恢复 | 自动交易开启后经 `accounts/{id}/freeze` 冻结账户；冻结期送触发行情并尝试开启、手动执行；解冻；显式恢复；补发冻结期行情与恢复前收盘的 bar；再送一根新鲜有效行情 | 冻结响应 `FROZEN`、撤销挂单 0 笔；交易变 `PAUSED`、原因 `ACCOUNT_FROZEN`、仍为已开启；日志有 `SUSPENDED`（WARN）「账户已冻结，交易暂停（原因 ACCOUNT_FROZEN）」；诊断的暂停项和账户项均为阻断；冻结期开启返回 422 `ACCOUNT_FROZEN`，提示「先解冻账户」。冻结期两根触发 bar 各产生一份 `DRAFT` 计划，备注「账户已冻结，未自动执行」，订单为 0；对其中一份批准后执行返回 422，原因「账户已冻结：…，只允许减仓；请先解冻」，未建订单。解冻后账户 `ACTIVE`，交易仍 `PAUSED`，诊断暂停项仍阻断，没有恢复日志。显式恢复（`POST /trade-tasks/{id}/enable`）后交易 `RUNNING`，日志有 `RESUMED`「恢复交易运行」。恢复后补发的冻结期 bar（收盘早于恢复）被 `SIGNAL_BEFORE_TASK_ENABLED` 跳过，原样重投冻结期 bar 无变化，订单为 0。恢复后的新鲜 bar（收盘 115）产生计划并自动成交，归属本交易和资金桶，数量 1.24223602，现金加持仓保证金等于 10000 | PASS | 第 46–49、70–76、139–142、173–183、191–200 行；`evidence/r6-1-db-final-state.txt`「交易日志」「影子单」 |
| R6-3 / AC-4 关闭与再开启 | 自动交易先成交一笔建立持仓；停撮合 worker 后送触发 bar 产生未成交订单；走默认 `disable`（`closePositions=false`）；恢复 worker；关闭期间投递行情；重新开启后补送开启前收盘和陈旧的 bar；再送新鲜有效行情并重投 | 关闭返回 `OFF`、未开启；持仓 1 条且数量不变，现金不变；订阅 `PAUSED`、执行方式 `OFF`；执行模式行复位为 `MANUAL`；日志 `DISABLED`「关闭交易：订阅停用、执行模式复位，撤销未成交模拟挂单 1 笔」；原 `NEW` 订单变 `CANCELLED`；诊断「交易未开启」为阻断。worker 恢复 20 秒后该订单仍为 `CANCELLED`，成交仍为 1。关闭期间投递触发 bar 后信号数、订单、成交、持仓均不变。重新开启后交易 `RUNNING`，有新的 `ENABLED` 日志。补送的两根 bar 分别被 `SIGNAL_STALE` 和 `SIGNAL_BEFORE_TASK_ENABLED` 跳过，没有新计划、订单或成交。新鲜 bar（收盘 117）正常成交：订单 2 笔成交加 1 笔撤销，持仓数量等于两笔成交之和（2.49651142），均价等于加权成交均价，现金 9857.14285743 加保证金 142.85714257 等于 10000。重投该 bar 返回 `changed=0, unchanged=1`，复投前后快照逐项一致 | PASS | 第 119、133、145–151、156、166、185、208、213–216、221–233、236、255、274–292 行；`evidence/r6-1-db-final-state.txt`「订单按任务」「计划」「交易日志」 |
| 界面能看到对应状态与操作（代码映射，未做渲染） | 核对前端渲染代码：`apps/web/src/shared/enumLabels.ts` 第 123、131、147、153 行；`features/trades/components/TradeStatusBadge.tsx` 第 27–32 行；`features/trades/components/TradeDetail.tsx` 第 139、270、444–484 行；`features/trades/pages/TradesPage.tsx` 第 322、352–365、368–372、447、1163 行；`features/position/pages/PositionPage.tsx` 第 376、496–528、1098、1107、1128 行；`features/accounts/components/AccountFreezeDialog.tsx` 第 43、62、74 行 | 状态标签含未开启、运行中、已暂停；`ACCOUNT_FROZEN` 显示为「账户冻结」；执行方式 `MANUAL` 显示为「人工确认」；日志事件有关闭、恢复、暂停；已暂停且已开启时开关文案为恢复并调用开启接口；有暂停交易时显示批量恢复入口；诊断卡渲染整体状态、逐项级别和提示；仓位页对待批准计划显示批准、对已批准计划显示执行，自动执行按钮只在非人工模式出现；冻结对话框默认勾选撤销挂单 | PASS（代码映射） | 行号为主会话核对；标签单测见下一行 |
| 回归：Web | `node --experimental-strip-types --test` 六个文件：`tradeFilters`、`tradeFormat`、`accountFilters`、`enumLabels`、`shadowOrders`、`positionMath` | 122 通过，0 失败（其中前三个文件 33 项与规划基线一致） | PASS | `evidence/r6-1-regress.txt`、`evidence/r6-1-main-rerun.txt` |
| 回归 AC-1（创建与开启） | 实测脚本经正式 API 建账户、指标、策略和三个交易并开启 | 三个交易创建后均为未开启、订单数 0；开启后 `RUNNING`，订阅 `ACTIVE`，资金桶一致；端到端链路检查同样通过 | PASS | 第 20–39 行；`evidence/r6-1-real-chain-console.txt` |
| 回归 AC-2（无前视与写失败重试） | 前五轮评审复现脚本 5 个；`test_strategy_runner_indicator_ctx.py`；Python 全量套件 | 5 个脚本均 exit 0；定向 52 通过；全量 804 通过、20 跳过 | PASS | `evidence/r6-1-regress.txt`、`evidence/r6-1-python-full.txt`、`evidence/r6-1-main-rerun.txt` |
| 回归 AC-3（单笔上穿与复投幂等） | `paper_lifecycle_check.py` 复跑；关闭场景第 6 根 bar 的重投对比 | 链路检查 144 项 0 失败；重投前后 19 个字段一致 | PASS | `evidence/r6-1-real-chain-console.txt`、`evidence/r6-1-real-chain/paper_lifecycle_20261215T002007Z.json`；最终输出第 255、274–292 行 |
| 回归：同一轮询器的 MANUAL 与 AUTO 分支 | 实测：人工交易只建计划并记 `MANUAL` 影子；自动交易自动执行。单测：`SignalPlanPollerTest`、`SignalPlanPollerTradeBoundaryTest`、`TradeTaskApiTest`、`PositionPlanLifecycleApiTest`、`AccountManagementApiTest`、`OrderTokenStoreTest`、`TradeTaskDiagnosisServiceTest`、`FrozenAccountOrderOpeningGateTest` | 库中人工交易的成交订单 `auto_executed` 为假，自动交易的为真。Java 8 个类共 128 项，0 失败、0 错误（31、9、36、7、27、7、3、8） | PASS | `evidence/r6-1-db-final-state.txt`「订单按任务」；`evidence/r6-1-regress.txt` |
| 回归 F-06（清理负例，仅替身） | `bash iterations/004/evidence/r4-2-stub-test.sh`、`bash iterations/003/evidence/review-container.sh` | 107 项 0 失败；评审脚本 exit 0 | PASS | `evidence/r6-1-regress.txt`、`evidence/r6-1-main-rerun.txt` |
| 附加观察：风控拒绝可识别（不计入本轮必达） | 第 1 次完整运行使用默认分配（卫星层 30%） | 同桶第二笔订单被拒：计划停在 `DRAFT`，备注「自动执行被拒：分仓额度 分仓硬顶拦截：LAYER_CAP_EXCEEDED（层级 SATELLITE 额度不足）」，影子 `AUTO_REJECTED`，诊断「最近一次自动执行被拦截」 | 记录 | `evidence/r6-1-trade-control-attempt-1.txt` 第 123、140、218–219 行；`evidence/r6-1-db-final-state.txt`「第一次完整运行被风控拒绝的计划」 |

主会话验收：改动范围以 git 为准（21 条既有未提交项，暂存区为空，16 份归属文件摘要与第 5 轮一致）；实测脚本里动进程、做清理和脱敏的部分由主会话逐段读过；最终输出、隔离库终态（`evidence/r6-1-db-final-state.txt`）、进程与容器现状（`evidence/r6-1-process-check.txt`）由主会话独立核对；评审复现脚本、定向测试、Web 测试和替身检查由主会话重跑（`evidence/r6-1-main-rerun.txt`）。

补充说明：
- 可选检查（不在本轮验收标准内）：真实渲染验证未做，原因见「相对于提示词的偏离」；Java 定向测试本轮在隔离构建目录 `/tmp/pir-r3-build` 重新运行，没有沿用第 5 轮结果，运行前确认其 `src` 与 `pom.xml` 与工作区逐字节一致。
- 未运行：shellcheck（环境未安装）；Python lint（仓库无配置）；PIR 3.0 检查器（运行环境缺 PyYAML，本批次为 2.3.0 旧协议，沿用人工核对）。
- 凭据扫描：对本轮 23 个文本证据按摄入密钥、内部令牌的值，以及 Bearer 串、订单令牌、JWT、连接串口令、未脱敏邮箱六类模式扫描，0 命中。

## 阶段进度

- 交付优先级 P0，涉及步骤 4 的第一组。本轮为计划内交付 3 项（R6-1、R6-2、R6-3），修复派工 0 项，产品代码改动 0 项。
- 首次实测通过：
  - R6-1 在第 1 次完整运行即全部通过（T0 为 02:50:00Z），证据 `evidence/r6-1-trade-control-attempt-1.txt`。
  - R6-2、R6-3 在第 2 次完整运行首次全部通过（T0 为 03:50:00Z），证据 `evidence/r6-1-trade-control-attempt-2.txt`。
  - 第 3 次完整运行（T0 为 04:35:00Z）三项同时通过并补全资金分配调整的记录，作为最终证据。
  - 第 1 次完整运行的 12 项失败都不是产品缺陷：2 类根因分别是脚本在准备阶段误提前解冻账户，以及默认卫星层上限拒绝第二笔订单（见关键决策）。
- 同级待办与恢复条件：AC-4 余下条件（停更行情、指标改名或失效、通知中断与进程重启、异常诊断、多订阅与多桶反向保护）待 A 派工；重启需区分进程内已收到但写失败的事件与停机时未接收的通知；反向信号范围仍受 D3 待决项约束。AC-5 至 AC-7 待全部 P0 通过后另派。
- 耗时与依据：本轮 08:00 接手，13:30 送审，约 5.5 小时。回归取证约 26 分钟（00:13Z–00:41Z，含 20 分 29 秒的端到端链路检查）；实测脚本从编写到最终运行结束约 5 小时，其中三次完整运行各约 43 分钟、冒烟与预检数分钟。写脚本的子智能体第一次运行约 2 小时 10 分钟后因网络连接中断失败且没有保存文件，这段时间没有产出，是本轮超出预估的主要原因。没有产品修复用时。

## 相对于提示词的偏离

- **没有做真实渲染验证。** 派工要求「另核实用户在界面能看到对应状态与操作」。本会话没有可用的浏览器工具，仓库没有安装 Playwright 或 Chromium；唯一在运行的前端开发服务器是用户自己的进程、指向主服务，不能借用。界面证据因此是「渲染代码映射 + 标签单测」，不能证明实际渲染与交互。没有界面改动。
- **测试账户的卫星层比例由 30% 调为 40%。** 派工没有要求调整分配。不调整时关闭场景无法产生第二笔订单，未成交挂单的撤销就无法取证。调整只作用于本轮自建账户，经正式接口完成，风险规则未改。
- **撮合 worker 被停启了 4 次。** 派工没有点名这项操作：1 次是完整运行前的预检，3 次分别在三次完整运行里。每次都经归属校验，结束时 worker 在运行（pid 2455110）。隔离 Java、Python runtime 和 runner 没有动过。
- **完整运行做了 3 次、冒烟 4 次。** 第 1 次完整运行的失败来自脚本缺陷和测试配置；第 2 次通过但缺少资金分配调整的记录；第 3 次补全记录后作为最终证据。冒烟的第 1 次重跑有 3 项失败，是脚本对层上限口径的断言写错。
- **端到端链路检查第 1 次启动失败后重跑。** 脚本在距 5 分钟边界约 63 秒时启动，把时间线顺延一根 bar，最后一根预热 K 线在投递时还没收盘，被接口以 400 拒绝。这是取证脚本自身的时间窗边界，不是产品行为；失败尝试在注册用户前中止，没有留下对象。该脚本字节未变，本轮没有修改它。
- **回归日志做过一次事后脱敏。** 子智能体在回归日志第 106 行原样引用了一个未脱敏的测试邮箱，主会话验收时改为掩码，该文件摘要相应变化。证据目录里还混进过一个 Python 字节码缓存目录（写脚本时的副产物），已删除。
- **Java 定向测试是重新运行而不是沿用。** 第 5 轮因源码未变沿用了第 4 轮结果；本轮 AC-4 依赖这些测试覆盖的开启、关闭、恢复、冻结和审批路径，所以在隔离构建目录重跑。
- **派工和任务说明里的一处预期与实际不符。** 说明写「同令牌重复执行返回 400」，实测返回 409「计划未审批，当前 EXECUTED」：后端先检查计划状态，之后才校验令牌。脚本如实记录了实际响应，两种码都表示没有新建订单。

## 未解决问题与风险

- **关闭交易撤销订单后，对应计划被回退为「已批准」。** 订单被撤销后，计划对账把它从已执行改回 `APPROVED`，备注「订单被拒：订单已取消；已回退为待执行，需重新预检」。实测中它没有造成自动补单：再开启后约 15 分钟内订单数不变，直到新鲜行情才新增一笔。但这意味着一份基于关闭前旧 bar 的计划停留在可执行状态（24 小时后过期），用户可以重新预检并手动执行；而手动执行的路径不检查交易当前是否开启或暂停。这是既有行为，与本轮「再开启不会补开旧单」的自动语义不冲突，但与「不得补开陈旧订单」的意图相关，需要产品裁决。证据：`evidence/r6-1-db-final-state.txt`「计划」中任务 73 的备注。
- **冻结账户的风险预检仍然放行。** 冻结期调用 `POST /api/v1/risk/precheck` 返回 200、`allowed=true` 并签发令牌；冻结要到执行时的开仓闸门才拦下（422，原因可读，未建订单）。新开仓确实被拒，但预检阶段没有提示冻结。被拒的那份计划留在 `APPROVED`。证据：最终输出第 71–76 行。
- **冻结期的自动交易在诊断里显示为「人工确认」。** 冻结期计划的影子原因枚举只有 `MANUAL`，说明文字才是「账户已冻结，未自动执行」。解冻后诊断的「最近一次未执行原因」因此显示「执行方式为人工确认，信号生成计划后等待人工执行」，而这是一笔自动执行的交易；暂停项本身仍然正确显示「交易已暂停：账户已冻结」。
- **同令牌重复执行返回 409 而不是 400。** 后端先检查计划状态（已执行 → 409），之后才校验令牌（`ORDER_TOKEN_INVALID` 为 400）。不会多建订单，但与令牌错误的接口语义不一致。
- **冻结期的计划不会自动派发。** 冻结期产生的 `DRAFT` 计划都带 `MANUAL` 影子，补派发扫描会跳过它们；它们会保持待批准直到 24 小时后过期。本轮实测的冻结期行情因此零补单。
- **冻结时撤销挂单这条没有被验证。** 冻结场景在冻结时没有未成交挂单（撤销 0 笔）。需求文档规定冻结默认撤销账户全部挂单，但派工对 R6-2 的通过条件没有要求，本轮只在关闭场景验证了撤单。
- **预检令牌是进程内存储。** `OrderTokenStore` 是单实例内存实现，有效期 5 分钟；多实例部署或进程重启会丢失令牌。
- **每日计划上限会约束后续场景。** 单订阅每个自然日最多 3 条计划，第 4 条起只记拒绝影子。本轮每个场景的计划数都在 3 条以内，后续 AC-4 场景设计时需要考虑。
- **取证脚本的时间窗边界。** `paper_lifecycle_check.py` 在距 5 分钟边界约 90 秒内启动时，预热 K 线可能尚未收盘而失败。需要等过了边界再启动。本轮没有修改它。
- **隔离环境现状。** 隔离栈仍在运行供评审复验：撮合 worker 为 pid 2455110，`status` 结论 healthy。本轮新建 21 个交易（任务 53–73）全部已停用，对应账户均为 `ACTIVE`；仍启用的只有此前的 1–6、32、51 和本轮回归链路检查的任务 52。任务 52 无法经接口停用，因为链路检查用的随机用户口令不保存，与前几轮的 51 情况相同。第 4 轮遗留的任务 5、6 仍开启。结案后应执行 `scripts/e2e/paper_lifecycle_env.sh down` 并清理 `/tmp/pir-r3-build`。
- **外部改动仍在工作区。** `runtime/python/tradepulse_runtime/chart_compute.py`、外部 Java 进程（pid 1745453）、外部前端开发服务器（pid 1820717）和仓库 `target` jar 均未触碰。
- **实盘相关待定事项不变。** 目标交易所与产品、测试授权与测试资产、AC-4 反向平仓在多订阅或多资金桶下的授权范围，仍见 `state.yaml` 的 `open_questions`。

## 建议评审重点

1. 裁决「关闭撤单后计划回退为已批准」是否可接受：是否需要在关闭或再开启时让这类计划失效，以及手动执行是否应检查交易状态。
2. 裁决冻结账户的预检是否应当直接拒绝，以及冻结期自动交易的诊断文案是否需要与人工确认区分。
3. 复核测试账户卫星层调为 40% 这一处理是否恰当，以及它对「沿用原风险和资金规则」的符合性。
4. 复核关闭场景的撤单证据链：撮合 worker 停启的归属核对、`NEW` → `CANCELLED`、恢复后不补成交。
5. 复核恢复与再开启的时间边界：补发的 bar 分别命中 `SIGNAL_BEFORE_TASK_ENABLED` 和 `SIGNAL_STALE`，没有新计划或订单。
6. 评估界面证据的限度：本轮只有代码映射和标签单测，是否需要补一轮真实渲染验证。
7. 复核隔离库中本轮新增的 21 个已停用交易、任务 52 保持开启，以及第 4 轮遗留的任务 5、6 是否需要处置。
