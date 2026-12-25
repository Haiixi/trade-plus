# 实施报告

## 状态
COMPLETED

## 摘要

第 7 轮修复第 6 轮评审留下的三项 P0 缺陷：交易停用、暂停、恢复后旧信号计划仍能开仓（F-07），订单已撤销的计划被执行接口报告为成功（F-08），冻结拦截在诊断里显示成人工确认（F-09）。三项都改在后端 Java，并在隔离环境的真实链路上实测通过：完整时间线 261 项检查 0 失败，端到端链路检查 144 项 0 失败，受影响的 Java 测试 192 项 0 失败，其余回归全部通过。

- **F-07**：新增 `TradePlanOpeningGuard`，在实际建单前核对计划关联交易的状态和信号时效。评审定位工具的 7 个场景修复前全部返回 200（其中 5 个新增了订单），修复后全部返回 409，没有新增订单。
- **F-08**：订单被撤销后，计划不再回退为待执行，而是转为终态 REJECTED 并写明不会补单；再次执行返回 409。重启后对账任务把库里两份存量计划（19、27）也收口为终态。
- **F-09**：诊断按影子单的说明文字区分「冻结拦截」「交易未开启或已暂停」和「真实人工等待」，提示写明下一步该做什么。详情页用真实组件离线渲染，10 项 0 失败。
- **两处需要评审裁决**：被拒订单回退后的说明仍写「需重新预检」，但现在重新执行会得到 409；被守卫拦截的计划保持 APPROVED，直到 24 小时后过期。详见「未解决问题与风险」。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`be198625602b82572dfd27949afd4f08a233f338`（分支 `features/261213-trend-smc-full-chain`）
- 当前版本：`be198625602b82572dfd27949afd4f08a233f338`（未提交，暂存区为空）
- 已有未提交文件：三个未跟踪截图目录 `gui-test-screenshots/`、`gui-test-screenshots-r2/`、`gui-test-screenshots-r11/`（排除）；外部改动 `runtime/python/tradepulse_runtime/chart_compute.py`（`3625d1854029fc42…`，本轮未触碰，字节未变）；第 1–6 轮留下的 16 份归属文件，接手时和送审前都与第 6 轮报告的摘要逐项一致（16/16），本轮未改。
- 本任务负责的修改文件：下表 26 个，其中本轮新增或修改 10 个（4 个主代码、4 个测试、2 份文档），其余 16 个本轮未改。本轮新增的证据全部位于 `iterations/007/evidence/`，不在 `allowed_paths` 的源码范围内。
- 生成的 PIR 文档：`iterations/007/implementation-report.md`（本文件）、`iterations/007/evidence/`（32 个文件）、`state.yaml`；`iterations/007/repair-prompt.md` 由 A 生成。

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/TradePlanOpeningGuard.java` | 第 7 轮新增（66 行）：开仓前的交易状态与信号时效守卫，计划带 `trade_task_id` 时核对交易存在、已开启、未暂停，且信号 bar 收盘不早于交易本次生效时间；返回拦截原因或放行 | `138f730af68c9d4757a90507e9332c9c300485bcd1745645218d7ea5f344a689` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java` | 第 7 轮（35 增 10 删）：`doExecute` 在建单前调用守卫，拦截时先写计划说明再返回 409（第 282–287 行）；建单后核对幂等返回的既有订单，已撤销或被拒时不标记 EXECUTED，改置终态 REJECTED 并返回 409（第 320–331 行）；`autoExecute` 在把 DRAFT 升为 APPROVED 之前先调用一次守卫（第 655–659 行） | `56c05df9d7b1c634c30802a5b2c4ea22a3374ccbb204c9446584473c47ba51ed` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanReconciler.java` | 第 7 轮（124 增 23 删）：订单 CANCELLED 时计划转终态 REJECTED（已过期则 EXPIRED）并写「订单已撤销：…；计划不再执行，不会补单」；同一对账任务增加第二趟，清理最近 7 天仍指向已撤销订单的存量 APPROVED 计划；REJECTED 订单的回退行为不变；新增独立事务方法 `noteImmediately`、`rejectImmediately` | `5d126b574e847997f1670dd25fce2cbd59af46441bff795183db2641a3d2f144` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java` | 第 7 轮（36 增 5 删）：MANUAL 影子的诊断项按说明文字区分。含「账户已冻结」时提示解冻后点恢复，或账户已解冻时提示点恢复；含「交易未开启或已暂停」时提示开启或恢复后只处理之后的信号；说明为空的真实人工等待文案不变（第 321–347 行） | `b4a39c2470e2cab792ed2479ef6d5e139a4dcfe27559b90327108fd315b7a6cc` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradePlanOpeningGuardApiTest.java` | 第 7 轮新增（830 行），12 个接口级用例（MockMvc 加 Testcontainers）：F-07 9 个、F-08 3 个 | `b3e6eb2333a85b800b57a57f76f989927d5028864d1081ecd79a8a25af0c7b56` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionPlanReconcilerTest.java` | 第 7 轮（81 增 2 删）：共 13 个用例。新增 5 个，其中 1 个替换原先「撤销订单回退为待执行」的断言；被拒订单回退的既有用例保留 | `8057ad05ed13fd7589de81d70944efae1773cc3cc0889e0213e52b2dbce52fb7` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/PositionPlanServiceTest.java` | 第 7 轮（3 增 1 删）：只在构造器接入守卫的 mock，30 个用例的行为断言未改 | `2ef656c92f88806109ad70e75a939f07ae3950343486aea19170d432007175f0` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/service/TradeTaskDiagnosisServiceTest.java` | 第 7 轮（103 增）：新增 4 个用例，覆盖冻结期、解冻后仍暂停、真实人工等待、交易未开启四种诊断文案，共 7 个用例 | `61f7cec2667de8b9755062ab5a0dfcf68208a2c9a08e8090d85f215086fe3320` |
| `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` | 第 7 轮（5 增 3 删）：§6.4 计划生命周期补开仓入场守卫、订单被撤销终止，更新状态流转（第 265–274 行） | `01444fc31759e56f57ef32ff559043b13405e7c5dcc2b81ca8f2baffe10ae688` |
| `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` | 第 7 轮（6 增 4 删）：`execute`、`auto-execute` 的 409 语义，撤单终态与存量清理，错误码表（第 95、98、114–116、455 行） | `840db73df95a1479110a8c1c3ab3e20b98ed58c51508662ba447952e1f697b21` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java` | 第 2、3 轮；第 7 轮未改（新守卫复用其 `barClosedAt`） | `c9e788ec147376a34e533fa9ea65be159042557de7b7dfb8db2f3821533dd0d6` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/repo/TradeTaskLogRepository.java` | 第 2 轮；第 7 轮未改（新守卫复用其 `findLatestEnabledAt`） | `c97689ace7885624a59c6061b16b0fd1d6022eb450aec2369492e803daa9fdf8` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTest.java` | 第 2、3 轮；第 7 轮未改 | `a9da26a1f03138a70a2193a4446288871c35a40313e5e5f4cddaa60c4c32b86e` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTradeBoundaryTest.java` | 第 2、3 轮，9 用例；第 7 轮未改 | `625f215a90bc058649d140841ed4f87c00f6059bd85242eb13f582556b399487` |
| `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` | 第 1、2 轮；第 7 轮未改 | `ac6c90f3a988c091b6fcb7b9cdf0cc27bd6086d4964e6f4cb86af74d166c0db8` |
| `tradepulse-bootstrap/src/main/resources/application.yml` | 第 2 轮注释；第 7 轮未改 | `614d2a5ba678f85063f26401f6eeb0cad8a196de4e3c4385252e56abe5feee0d` |
| `runtime/python/tradepulse_runtime/strategy_runner/app.py` | 第 2、4、5 轮；第 7 轮未改 | `269b691eae447e917e5bec8e9ccfceb00f976053f80a32903533496b7d029688` |
| `runtime/python/tradepulse_runtime/strategy_runner/engine.py` | 第 1–3 轮；第 7 轮未改 | `78e8373e3fba736037ce9585339bc80b21736a5de6581ef513e11fa83cf83acb` |
| `runtime/python/tradepulse_runtime/strategy_runner/executor.py` | 第 2、3 轮；第 7 轮未改 | `7ffc430abc2b0d5ae48e27b341b1529cd3008b8922b0b68b63bbad0eca494506` |
| `runtime/python/tradepulse_runtime/strategy_runner/db.py` | 第 1 轮；第 7 轮未改 | `8424e4654e012c20aab335295a863675eda552b9a37c6ab9188757766a37398a` |
| `runtime/python/tests/test_strategy_runner_indicator_ctx.py` | 第 1、2 轮；第 7 轮未改 | `37c3d482318d3e63e2ea55f95f158390680701e238aa25cd01ad79c5e78f3c2a` |
| `runtime/python/tests/test_strategy_runner_event_order.py` | 第 2、3 轮，15 用例；第 7 轮未改 | `b15c5c78c246f74814d986ba1187f83e01f622bb8c4e2d7fb3eb5f67af1589dc` |
| `runtime/python/tests/test_strategy_runner_role_sql.py` | 第 2 轮；第 7 轮未改 | `f5a86cf929725c18bf680613f9dd022d6eb04ceeaf91555ea55eddd9f5c8e2ff` |
| `runtime/python/tests/test_strategy_runner_sweep.py` | 第 4、5 轮，29 用例；第 7 轮未改 | `ddc7238f61e521f43ec618332a3afc18fcae92f670bdab3139e5462e73b25b56` |
| `scripts/e2e/paper_lifecycle_env.sh` | 第 2、3、4 轮；第 7 轮未改，仅作为隔离进程归属启停与状态查询的入口 | `e08122120e2726bb122d7e614cd72e490b1ba35a1d14569e2572a1fbad68780d` |
| `scripts/e2e/paper_lifecycle_check.py` | 第 2、3 轮；第 7 轮未改，仅作为 AC-1、AC-3 回归入口复跑 | `128ba15d9542f656335982277b6c2a3fe0cb53d54f19e4d6affebbc25202e0bc` |

上表 26 行的摘要由命令生成并原样粘贴，送审前再次生成比对。第 7 轮改动的 10 个文件里，8 个已跟踪文件的工作区差异与 `evidence/r7-1-diff.patch` 一致（用 `git apply --check -R` 只读校验通过），2 个新增文件以摘要为准。

本轮证据（`iterations/007/evidence/`，SHA-256 前 16 位）：

- 修复前对照：`r7-0-repro-notes.txt` 9bdddbe136eb9f0a、`r7-0-review-control-before.txt` 1e35f3ec59866723、`r7-0-review-ui-before.txt` fa1c35907889400e
- 修复与 Java 测试：`r7-1-diff.patch` 8df0547eece770a8、`r7-1-fix-notes.md` fb477e3aaecccb5a、`r7-1-java-focused-after.txt` b3a6945fe2ca4eda、`r7-1-main-java-focused.txt` da2fdf614e2007ef
- 重启与存量清理：`r7-1-java-log-before-restart.txt` cf9855cc223c114d、`r7-1-restart-java.sh` d2907a2c2db26ff7、`r7-1-restart-java.txt` 4cbae69b51f2cd4d、`r7-1-legacy-sweep.txt` 24eccd5f6d97098c、`r7-1-review-control-after.txt` d2f64fc8ce3db781
- 时间线：`r7-1-trade-control.sh` f7f37d204fc119f6、`r7-1-trade-control.py` 135885b3efbe767d、`r7-1-smoke.txt` a2f169571c8b0bac、`r7-1-trade-control.txt` a10ffb53e639f4b1、`r7-1-trade-control-20261215T123219Z.json` 4896263cdd52efe1、`r7-1-execution-log-before-stop.txt` 62b27fa46825f6fc
- 界面回放：`r7-1-review-ui-after.py` 55babb88928369ea、`r7-1-review-ui-after.txt` 4417c20311bc57b3
- 回归：`r7-1-regress.txt` dab131fe741b1ef8、`r7-1-python-full.txt` a20e632edabc8068、`r7-1-real-chain-console.txt` 6fd237ce9063cd45、`r7-1-real-chain/paper_lifecycle_20261215T131548Z.json` 06876837f2a062c9、`r7-1-stack-status-after.txt` b4fcbf19b86c1e29、`r7-1-trade-tasks-after.txt` 841f29352a12ae84
- 主会话验收：`r7-1-db-final-state.txt` 689c65ca729334b5、`r7-1-process-check.txt` 40e7034f9780ef80、`r7-1-main-rerun.txt` 58f35554b49705cf、`r7-1-main-review-control-rerun.txt` 6794059e0191c7db、`r7-1-main-review-ui-rerun.txt` 9e8c6e0f3c1e4eca
- 凭据扫描：`r7-1-secret-scan.txt`。本报告和 `state.yaml` 写完后扫描会再跑一次以覆盖它们，所以这里不列它的摘要。

## 关键决策

- **守卫放在实际建单的那一处。** 计划驱动的开仓只有一个建单点，即 `PositionPlanService.doExecute`：手动 `execute`、`auto-execute` 的普通分支和反向平仓分支、轮询器派发都经过它。守卫放在权限复核之后、调用建单之前，所以三个入口一次覆盖；反向只平仓分支在守卫之前已经返回，不带 `trade_task_id` 的独立手动计划直接放行。直接下单接口（`POST /api/v1/paper/orders`、Agent 建单工具）不是计划，不归交易，不在这次修复范围内。
- **`autoExecute` 在升级审批之前先调用一次守卫。** 这是在派工字面之外加的一处。拦截时要先把原因写进计划说明，写说明用的是独立事务；如果外层事务刚把同一份计划从 DRAFT 升为 APPROVED 还没提交，独立事务更新同一行会等锁。提前检查还保证返回的是 409 `CONFLICT` 而不是 422 `RISK_LIMIT_BREACH`，不会被计入连续被拒的降级计数。`doExecute` 里的守卫仍然保留，作为权威边界。
- **被守卫拦截的计划保持 APPROVED，只写说明。** 派工要求「返回可理解原因，重复请求不改变账务」。保持状态不变对账务扰动最小，每次重试都得到同一个 409。带信号的旧计划在交易恢复或重新开启后也会被信号时效规则拦住，不会因为状态还是 APPROVED 而成交。这是否应该改成终态，留给评审裁决。
- **交易的本次生效时间取最近一次 ENABLED 或 RESUMED 日志。** 这和轮询器跳过旧信号用的是同一个来源（`TradeTaskLogRepository.findLatestEnabledAt`），缺省回退到交易创建时间，两处口径一致。
- **撤销的订单转终态，被拒的订单维持原样。** 只改了 CANCELLED 的处理；REJECTED 仍回退为 APPROVED 并写「需重新预检」，既有单测保留。存量数据用同一个 30 秒对账任务清理，范围是最近 7 天，与原扫描范围一致，不另加一次性脚本。
- **执行路径补一次状态核对。** 建单接口按 `clientOrderId` 幂等，同一份计划第二次执行会拿回原来的订单。现在会核对拿回的订单状态，已撤销或被拒就不把计划标成 EXECUTED。`clientOrderId` 的约定本身没有改。
- **诊断按影子单的说明文字区分，不新增枚举。** 影子单的原因仍是 `MANUAL`，历史数据不用迁移；只有说明文字含「账户已冻结」或「交易未开启或已暂停」时才换文案，真实人工等待的文案不变。前端没有改动。
- **修复前先用评审工具取对照，修复后用同一个工具复验。** `review-control.py` 和 `review-ui.py` 没有改动。界面证据沿用评审者的方法：离线 Chrome 加 esbuild 渲染真实的 `TradeDetail` 组件，输入换成本轮时间线记录的新诊断快照。
- **沿用第 6 轮时间线，只加断言。** 脚本从第 6 轮复制，保留资金分配调整、撮合引擎停启、清理和脱敏逻辑，新增本轮的 409 断言、计划说明断言和四个时点的诊断快照。
- **不在仓库里构建。** 修复在 `/tmp/pir-r7-build` 构建和跑测试，其 `src` 与 `pom.xml` 与工作区逐字节一致；隔离 Java 重启一次换成新 jar（SHA-256 `71e3236c…`）。仓库 `target` 下的 jar 和外部 Java 进程没有碰。

## 本轮必达结果自验

最终证据取自完整时间线（2026-12-15 12:32:19Z 启动，T0 为 12:35:00Z，13:11:12Z 结束，38 分 53 秒，`261 PASS / 0 FAIL`，`RESULT: PASS`）。三个场景的对象：账户 A1、A2、A3（各 10000 现金）、策略 S1、S2、S3、标的 `PIR626GMRUSDT`、`PIR6HK3FDUSDT`、`PIR60QRCUSDT`、交易 T1（人工确认，任务 77）、T2（自动，任务 78）、T3（自动，任务 79），均为本轮新建；对象名称沿用脚本里的「R6」前缀。下表行号指 `evidence/r7-1-trade-control.txt`。

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R7-1 / F-07 / AC-4 旧计划不得开仓 | 评审定位工具 `review-control.py` 修复前、修复后各运行一次，主会话再复跑一次；`TradePlanOpeningGuardApiTest` 的 9 个 F-07 用例；完整时间线 | 修复前 7 个场景都返回 200：5 个新增了 NEW 订单，2 个把计划标为 EXECUTED 而订单仍是 CANCELLED。修复后 7 个场景都返回 409：五个旧计划场景订单为空，两个撤销场景执行前后都是 REJECTED，订单仍只有原来那笔 CANCELLED。真实链路上，冻结期已批准的计划执行返回 409「交易已暂停（原因 ACCOUNT_FROZEN），未执行计划：请先解冻账户并恢复交易，恢复前的信号计划不再开仓」，计划仍 APPROVED 且说明为该原因，订单 0、成交 0、现金 10000；解冻后仍暂停时，执行和自动执行都返回 409，计划数、订单、成交、持仓、现金不变；显式恢复后批准冻结期的计划返回 200，执行返回 409「信号早于交易本次生效时间（2026-12-15T12:55:50.014195Z），未执行计划：请等待新的信号计划」，没有新订单；人工交易 T1 关闭后批准第二份计划返回 200，执行返回 409「交易已关闭，未执行计划：关闭前的信号计划不再开仓」，订单仍 1、成交 1、现金不变。新鲜有效的信号照常执行：T1 人工确认成交，T3 自动成交，T2 恢复后的新鲜行情自动成交，T3 重新开启后的新鲜行情自动成交。独立手动计划、只平仓分支、预检签发令牌后才关闭交易这三种情况由接口级用例覆盖，结果分别是仍可执行、仍可执行、执行被拒 | PASS | 修复前 `evidence/r7-0-review-control-before.txt` 第 5、7、9、11、13、15、17 行；修复后 `evidence/r7-1-review-control-after.txt` 同行号，`evidence/r7-1-main-review-control-rerun.txt` 第 2–14 行；时间线第 76–78、149–155、196–199、321–327 行，正常成交第 79–89、95–111、214–224、248–257 行；`evidence/r7-1-main-java-focused.txt` |
| R7-2 / F-08 / AC-4 撤销事实与幂等 | 同一评审工具的关闭、重开两个场景；`TradePlanOpeningGuardApiTest` 的 3 个 F-08 用例；`PositionPlanReconcilerTest` 13 个用例；时间线里 T3 关闭撤单；隔离 Java 重启后的存量清理；隔离库只读复核 | 修复前两个场景执行都返回 200 并把计划标为 EXECUTED，订单只有原来的 CANCELLED。修复后都返回 409，计划执行前后都是 REJECTED，订单不变。真实链路上，T3 关闭时撤销 1 笔挂单，对应计划在 120 秒内变为 REJECTED，说明「订单已撤销：订单已取消；计划不再执行，不会补单」；执行返回 409「计划未审批，当前 REJECTED」，自动执行返回 409「计划状态不允许自动执行：REJECTED」；订单仍是 2 笔（1 笔 FILLED、1 笔 CANCELLED），成交 1 笔，现金不变。撮合引擎重启 20 秒后那笔订单仍是 CANCELLED；交易重新开启后两种重试仍然 409，计数不变。对账任务每 30 秒运行一次，整条时间线里这份计划的说明没有被改写。重新开启后的新鲜行情正常成交，订单变为 2 笔 FILLED 加 1 笔 CANCELLED。存量数据：重启后计划 19（任务 67）和 27（任务 73）从 APPROVED 变为 REJECTED，写同一句说明。全库指向已撤销订单的计划共 3 份（19、27、36），全部是 REJECTED，没有 APPROVED 或 EXECUTED。幂等约定没变，订单的 `client_order_id` 仍是 `plan-` 加计划的 publicId。被拒订单的回退路径保持原行为，既有单测保留并通过；真实链路上本轮没有制造出被拒订单，这条路径只有单测证据 | PASS | 修复前后评审工具输出同行号；时间线第 164、167–171、184、229–235、248–257 行；`evidence/r7-1-legacy-sweep.txt`；`evidence/r7-1-db-final-state.txt` 的「撤单终态」「旧数据收口对象」「幂等约定」三节 |
| R7-3 / F-09 / AC-4 诊断与页面区分 | 时间线脚本在四个时点记录诊断接口的响应；`TradeTaskDiagnosisServiceTest` 7 个用例；`r7-1-review-ui-after.py` 用离线 Chrome 渲染真实 `TradeDetail`，输入是新快照 | 修复前回放第 6 轮快照，T2 页面同时出现「恢复」按钮和「执行方式为人工确认，信号生成计划后等待人工执行」。修复后，T2 冻结期的「最近一次未执行原因」为 WARN「账户冻结，信号计划未自动执行：账户已冻结，未自动执行」，提示「解冻账户后点「恢复」；冻结期间的信号不会补单」；解冻后仍暂停，提示变为「账户已解冻，点「恢复」后交易继续运行；冻结期间的信号不会补单」；显式恢复后交易为 RUNNING，暂停项和账户项恢复正常，历史原因保留并提示「查看「运行日志」页签了解详情」。恢复动作本身：开启接口返回 200，出现 RESUMED 日志「恢复交易运行」，订阅恢复 ACTIVE。真实人工等待的 T1 仍是 INFO「执行方式为人工确认，信号生成计划后等待人工执行」。T3 关闭后「交易未开启」为阻断。页面渲染四个新快照共 10 项检查 0 失败：T2 的两种状态按钮是「恢复」，最近拦截显示「注意」和冻结文案，页面文本不含「执行方式为人工确认」；T1 按钮是「关闭」，保留人工确认文案；T3 按钮是「开启」 | PASS | 修复前 `evidence/r7-0-review-ui-before.txt` 第 41、60 行；时间线第 72–73、92–93、147–148、165–166、190–195 行；`evidence/r7-1-review-ui-after.txt` 第 26–38 行；`evidence/r7-1-main-review-ui-rerun.txt` |
| 复验 R6-1 人工确认 | 人工交易收到触发行情后等待，再走批准、预检、执行；同令牌和新令牌各重复执行一次；重投该 bar | 等待 15 秒以上计划仍是 DRAFT，订单、成交、持仓为 0；批准并执行后订单 FILLED，恰好 1 笔成交，订单 `autoExecuted=false`，计划、订单、成交、持仓数量一致（1.2755102），现金加保证金等于 10000。两次重复执行都返回 409「计划未审批，当前 EXECUTED」，重投返回 `changed=0, unchanged=1`，计数和现金不变 | PASS | 时间线第 66–68、91、95–118 行；`evidence/r7-1-db-final-state.txt` 的「本轮订单」「本轮成交」两节 |
| 复验 R6-2 冻结与显式恢复 | 冻结账户，冻结期投行情并尝试开启，解冻，显式恢复，补发冻结期行情，再投新鲜行情 | 冻结后交易 PAUSED、原因 ACCOUNT_FROZEN、仍为已开启，日志有 SUSPENDED；冻结期开启返回 422；冻结期计划停在 DRAFT 并写「账户已冻结，未自动执行」，订单 0；解冻后仍 PAUSED，没有 RESUMED 日志；显式恢复后 RUNNING；补发的冻结期 bar 被 `SIGNAL_BEFORE_TASK_ENABLED` 跳过，复投无变化；新鲜 bar（收盘 115）自动成交，现金加保证金等于 10000 | PASS | 时间线第 44–49、69–71、143–146、190–193、203–207、214–224 行 |
| 复验 R6-3 关闭与再开启 | 自动交易成交后停撮合引擎制造挂单，默认关闭，恢复引擎，关闭期间投行情，重新开启后补送旧 bar，再投新鲜行情并重投 | 关闭返回 OFF，持仓和现金不变，撤销未成交挂单 1 笔，原 NEW 订单变 CANCELLED；引擎恢复后不补成交；关闭期间信号、订单、成交、持仓不变；重新开启后补送的两根 bar 分别被 `SIGNAL_STALE` 和 `SIGNAL_BEFORE_TASK_ENABLED` 跳过；新鲜 bar（收盘 117）成交后持仓 2.49651142 等于两笔成交量之和，均价等于加权均价，现金加保证金等于 10000；重投前后 19 个字段一致 | PASS | 时间线第 158–165、184、209、229–232、240–243、248–260、282–319 行 |
| 回归 AC-1（创建与开启） | 时间线脚本经正式接口建账户、指标、策略和三个交易并开启；端到端链路检查 | 三个交易创建后都是未开启、订单 0，开启后 RUNNING、订阅 ACTIVE、资金桶一致；链路检查 144 项 0 失败，结果 JSON `ok=true` | PASS | 时间线第 17–39 行；`evidence/r7-1-real-chain-console.txt`、`evidence/r7-1-real-chain/paper_lifecycle_20261215T131548Z.json` |
| 回归 AC-2（无前视与写失败重试） | 前五轮评审复现脚本 5 个；Python 全量套件；主会话复跑运行器四个测试文件 | 5 个脚本都 exit 0；全量 804 通过、20 跳过；主会话复跑 57 项全部通过 | PASS | `evidence/r7-1-regress.txt`、`evidence/r7-1-python-full.txt`、`evidence/r7-1-main-rerun.txt` |
| 回归 AC-3（单笔上穿与复投幂等） | `paper_lifecycle_check.py` 在新 jar 上复跑；时间线里 T3 的重投对比 | 链路检查 144 项 0 失败，复投后仍只有一单；T3 复投前后 19 个字段一致 | PASS | 同上一行的链路检查文件；时间线第 301–319 行 |
| 回归：交易、计划、账户、风控、撮合 | Java 12 个测试类在隔离构建目录运行；Web 六个测试文件 | 主会话复跑 192 项，0 失败、0 错误（12、7、7、7、5、36、31、30、27、13、9、8）；Web 122 项 0 失败 | PASS | `evidence/r7-1-main-java-focused.txt`、`evidence/r7-1-java-focused-after.txt`、`evidence/r7-1-main-rerun.txt` |
| 回归 F-06（清理负例，仅替身） | `r4-2-stub-test.sh`、`review-container.sh` | 107 项 0 失败；评审脚本 exit 0 | PASS | `evidence/r7-1-regress.txt`、`evidence/r7-1-main-rerun.txt` |

主会话验收：改动范围以 git 为准（31 条未提交项，暂存区为空，26 份归属文件的摘要见上表，此前 16 份与第 6 轮一致）；三个主代码文件的差异和两份文档的差异由主会话读过；隔离库终态（`evidence/r7-1-db-final-state.txt`）与进程、容器现状（`evidence/r7-1-process-check.txt`）由主会话独立查询；评审定位工具、详情页回放、Web 测试、运行器测试、评审复现脚本和替身检查由主会话重跑（`evidence/r7-1-main-rerun.txt`）。

补充说明：

- 可选检查（不在本轮验收标准内）：无。
- 未运行：Java 全量测试套件（只跑了受影响的 12 个类，沿用此前各轮做法）；shellcheck（环境未安装）；Python lint（仓库无配置）；PIR 3.0 检查器（运行环境缺 PyYAML，本批次为 2.3.0 旧协议，沿用人工核对）。
- 端到端链路检查由取证子智能体在新 jar 上运行了一次（144 项 0 失败），主会话核对了结果 JSON 和控制台输出，没有再跑第二次。
- 凭据扫描：`evidence/r7-1-secret-scan.txt`。比对隔离环境的摄入密钥、内部令牌、完整连接串和连接串口令，以及两个隔离进程运行环境里的运行角色口令；另按上下文模式扫 Bearer 令牌、JWT、带口令的连接串、口令赋值、订单令牌和未脱敏邮箱。报告写成前的扫描覆盖 33 个文件 16146 行，模式命中 6 处，逐条看过，都是仓库已跟踪源码的注释、实测脚本里生成随机口令的代码行或脚本自带的脱敏正则文本，未解释的命中 0。

## 阶段进度

- 交付优先级 P0，涉及步骤 4 的第一组。本轮为修复派工 3 项（R7-1、R7-2、R7-3），计划内新交付 0 项，产品代码改动 4 个主代码文件加 4 个测试文件和 2 份文档。
- 首次实测通过：
  - 修复后的 Java 定向测试第一次完整运行就是 192 项 0 失败。修复过程中有一次中间运行失败，原因是给过期处理方法加的空值保护让一个 mock 返回空，撤掉这处改动后恢复，记录在 `evidence/r7-1-java-focused-after.txt` 第 44–45 行。
  - 评审定位工具修复后一次通过，7 个场景全部 409。
  - 时间线冒烟一次通过（59 项 0 失败），完整运行一次通过（261 项 0 失败）。
  - 详情页回放一次通过（10 项 0 失败）。端到端链路检查一次通过（144 项 0 失败）。
- 同级待办与恢复条件：AC-4 余下条件（停更行情、指标改名或失效、通知中断与进程重启、异常诊断、多订阅与多桶反向保护）待 A 派工；反向信号范围仍受 D3 待决项约束。AC-5 至 AC-7 待全部 P0 通过后另派。
- 耗时与依据（北京时间）：本轮 15:52 接手，约 22:10 送审，约 6 小时 20 分。修复前对照约 15 分钟。修复用时约 2 小时（16:06–18:05，依据修复子智能体的起止时间，包含测试、文档和隔离构建）。主会话验收修复、隔离 Java 重启、存量清理和评审工具复验合计约 10 分钟。时间线脚本改造与冒烟约 2 小时 15 分钟（18:15–20:30），是本轮用时第二长的部分。完整时间线 39 分钟，界面回放与回归约 25 分钟，终态验收与写报告约 30 分钟。

## 相对于提示词的偏离

- **`autoExecute` 多了一处前置守卫。** 派工写的是「在实际建单边界校验」。除了建单边界的守卫，`autoExecute` 在把 DRAFT 升为 APPROVED 之前也先调用了一次，原因见「关键决策」第二条。
- **冻结期执行接口的响应从 422 变成 409。** 新守卫先于「账户已冻结」的闸门命中，冻结期执行现在返回 409「交易已暂停（原因 ACCOUNT_FROZEN）…」。冻结期的风险预检仍然放行并签发令牌（时间线第 75 行），这一点与第 6 轮相同。
- **审批接口没有加交易状态校验。** 交易关闭、暂停、恢复之后批准旧计划都返回 200，拦截发生在执行这一步。派工允许在这种情况记录实际拒绝阶段，实际阶段是执行。
- **界面证据是离线回放，不是对着实时后端的真实页面。** 真实的 `TradeDetail` 组件在离线 Chrome 里渲染，接口用时间线记录的诊断响应替代。「恢复」动作本身在接口层验证，页面上只验证了按钮文字和点击回调被触发。
- **测试账户的卫星层比例由 30% 调为 40%。** 沿用第 6 轮的处理，评审已接受。调整前后的值记在时间线输出第 12、14、16 行。
- **进程操作。** 隔离 Java 重启 1 次（换成新 jar）；撮合引擎停启 1 次（完整时间线里为了让关闭场景留下一笔未成交挂单），经归属校验。冒烟运行没有停启引擎。Python runtime 和 strategy runner 没有动过。
- **诊断接口没有对应的阶段文档。** `docs/superpowers/` 下没有描述交易诊断接口的文档，诊断文案的变化只记录在本报告和 `evidence/r7-1-fix-notes.md`，没有新建文档。
- **时间线对象名称沿用「R6」前缀。** 脚本从第 6 轮复制，账户、策略、交易名称和标的代码的前缀没有改，只有测试邮箱前缀是 `pir-r7`。
- **存量清理改写了隔离库里两份历史计划的状态。** 计划 19 和 27 是第 6 轮留下的数据，重启后由对账任务改为 REJECTED。这是修复的预期效果，但它是对既有数据的改写，上线后会对最近 7 天的同类计划生效。
- **主会话复跑记录重做过两次。** 前两次因为验收脚本自身的问题作废（一次相对路径写错，一次按字节截断了多字节字符），最终记录是第三次的结果，前两次没有保留。

## 未解决问题与风险

- **被拒订单回退后的说明文字与现在的行为不一致。** 订单被拒时计划仍回退为 APPROVED，说明写「订单被拒：…；已回退为待执行，需重新预检」。但同一份计划重新执行时，按 `clientOrderId` 幂等拿回的还是那笔被拒的订单，现在会得到 409「原订单已被拒，未重复下单…」并转为终态 REJECTED。说明文字会让用户以为重新预检就能执行。需要裁决：被拒订单是否也应当像撤销一样直接转终态，或者允许换新的 `clientOrderId` 重新下单。这条路径本轮只有单测证据。
- **被守卫拦截的计划保持 APPROVED，直到 24 小时后过期。** 每次重试都返回同一个 409，账务不变。它们会一直出现在待执行的列表里，说明文字解释了原因。是否改成终态需要裁决。
- **守卫是先检查、后建单，中间没有对交易状态加锁。** 预检之后才关闭或暂停交易的情况已经覆盖（关闭后执行被拒）。但关闭交易和建单真正同时发生时，仍有一个很小的窗口可能建出订单。本轮没有做并发验证。
- **「关联交易不存在」这个分支没有自动化测试。** 需要一份 `trade_task_id` 指向已不存在交易的计划才能触发，本轮没有构造。
- **冻结账户的风险预检仍然放行。** 第 6 轮评审已列为建议项，本轮未改。
- **冻结期的计划不会自动派发。** 冻结期产生的 DRAFT 计划都带 MANUAL 影子，补派发扫描会跳过它们；本轮实测冻结期零补单。关闭或暂停期间由轮询器产生的计划，说明文字是「交易未开启或已暂停，未自动执行」，诊断会给出对应提示。
- **冻结时撤销挂单这条没有被验证。** 冻结场景在冻结时没有未成交挂单，只在关闭场景验证了撤单。
- **预检令牌是进程内存储。** `OrderTokenStore` 是单实例内存实现，有效期 5 分钟，多实例部署或进程重启会丢失令牌。
- **每日计划上限会约束后续场景。** 单订阅每个自然日最多 3 条计划，后续 AC-4 场景设计时需要考虑。
- **取证脚本的时间窗边界。** `paper_lifecycle_check.py` 在距 5 分钟边界约 90 秒内启动时可能失败，本轮没有修改它。
- **隔离环境现状。** 隔离栈仍在运行供评审复验：Java 为 pid 2612228（新 jar），撮合引擎为 pid 2679014，`status` 结论 healthy。本轮新建 7 个交易（任务 74–80）：74–76 是冒烟，77–79 是完整时间线，都已停用，账户均为 ACTIVE；80 是链路检查建的，仍然开启，原因和此前的 52 相同（脚本不停用自己的交易，随机口令不保存）。仍启用的还有 1–6、32、51、52。结案后应执行 `scripts/e2e/paper_lifecycle_env.sh down`，并清理 `/tmp/pir-r7-build` 和 `/tmp/pir-r3-build`。
- **证据补丁里有本地开发默认口令的注释。** `evidence/r7-1-diff.patch` 是工作区差异，其中包含仓库已跟踪脚本 `create_runtime_sandbox_role.sql` 在 HEAD 就有的本地开发默认值注释。隔离库只监听 127.0.0.1。这不是本轮新增的凭据，评审如认为不该留在证据里，可以删掉这份补丁，摘要表里有记录。
- **外部改动仍在工作区。** `runtime/python/tradepulse_runtime/chart_compute.py`、外部 Java 进程（pid 1745453）、外部前端开发服务器（pid 1820717）和仓库 `target` jar 均未触碰。
- **实盘相关待定事项不变。** 目标交易所与产品、测试授权与测试资产、AC-4 反向平仓在多订阅或多资金桶下的授权范围，仍见 `state.yaml` 的 `open_questions`。

## 建议评审重点

1. 裁决被守卫拦截的计划是否应当转为终态，还是保持 APPROVED 并带说明。
2. 裁决被拒订单的回退路径：说明文字「需重新预检」与重新执行得到 409 不一致，是否改为与撤销一致的终态处理。
3. 复核 `autoExecute` 前置守卫的必要性，以及「守卫拦截不计入连拒降级计数」这个口径。
4. 复核冻结期执行接口由 422 变为 409 的接口语义变化，以及两份文档的描述是否准确。
5. 评估守卫先检查、后建单之间没有加锁的风险是否可以接受，是否需要补并发验证。
6. 复核存量清理的范围（最近 7 天）和上线后对存量计划的影响。
7. 评估界面证据的限度：离线回放记录的诊断响应，没有对着实时后端操作真实页面。
8. 复核隔离库中本轮新增的 7 个交易、任务 80 保持开启，以及结案后的清理事项。
