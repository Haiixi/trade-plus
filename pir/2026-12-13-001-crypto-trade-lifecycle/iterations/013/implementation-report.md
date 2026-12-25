# 实施报告

## 状态
COMPLETED

## 摘要

第 13 轮是步骤 4 的第二组计划内交付（R13-1 停更行情、R13-2 指标引用失效、R13-3 通知中断与进程重启，均属 AC-4）。三项共同的通过条件是：异常期间零新开仓订单与成交、恢复后不补开陈旧订单、交易详情诊断能把「等待行情」「无触发」「执行错误」「尚未处理 / 已过新鲜窗口」「风控拒绝」区分开。先在隔离栈实测现状，再按实测缺口做最小修复。

- **修复前实测到的缺口**（`evidence/r13-0-repro-before.txt`）：行情已停更 370 秒，诊断仍显示 `CANDLE OK「K 线数据已就绪」`；指标改名后触发行情使 `strategies.error_count` 变为 1，诊断仍显示 `STRATEGY OK「策略运行中」` 与 `SIGNAL WARN「还没有产生信号」`；runner 每次冷启动都对全部标的从最旧 K 线整段回放（日志 32 行 `sweep catch-up … after None`），陈旧信号被轮询器静默丢弃、不留记录。
- **诊断读取口径（Java，只读）**：`TradeTaskDiagnosisService` 的 K 线检查改为带新旧判断（最新一根之后已满 2 个周期没有新 K 线即「K 线数据陈旧，策略在等待行情」）；新增 `RUNNER` 检查读取任务游标表里 runner 的进度行，区分「尚未被策略处理」与「处理时已过新鲜窗口」；新增 `STALE_SIGNAL` 检查，由「最近一条信号既无计划也无影子且收盘已过新鲜窗口或早于交易生效时间」推导；`STRATEGY` 在策略仍 ACTIVE 但最近一次收盘处理报错时追加 `STRATEGY_ERROR` 警告并带出报错文本；`SIGNAL` 只在 runner 进度到位时才断言「无触发」。
- **runner（Python）**：指标引用失效时抛 `IndicatorReferenceError`（仍是 `KeyError` 子类），报错写清指标名、指标状态（不存在即已删除或已改名 / 状态为 ERROR）与当次 K 线收盘事件；每根评估完成（以及冷启动按陈旧跳过）的 K 线把开盘时间写入现有 `execution_task_cursors`（`strategy_runner:<标的>:<周期>`），写入失败只告警；冷启动不再评估收盘超过 `RUNNER_COLD_START_MAX_AGE_SEC`（默认 300，与 Java 新鲜窗口同值）的 K 线，运行中行为不变。
- **验证**：隔离栈部署新 jar 与最终 runner 后，三项探测全部通过——R13-1 停更行情 44 项、R13-2 指标引用失效 57 项（改名与 ERROR 两条路径）、R13-3 通知中断与进程重启 74 项（写失败后恢复、停机后重启）；真实组件页面回放 26 项。Java 诊断聚焦 62 个用例、受影响 47 个测试类 461 个用例全部通过，一次性副本上的 8 组变异全部检出；runner 聚焦 88 passed / 2 skipped、全量 819 passed / 20 skipped，4 组变异全部检出。第 6–11 轮评审者脚本与第 12 轮四个隔离栈探测（267 + 183 + 266 + 82 项）复跑结果与第 12 轮基线一致；回归包九步全部通过。代码与证据已提交并推送（`76b9ec0`）。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：原始基线 `be198625602b82572dfd27949afd4f08a233f338`；本轮基线为第 12 轮送审提交 `63f74435aa23562f3fba27f32a409db41cfe2db7`（分支 `features/261213-trend-smc-full-chain`）。
- 当前版本：`76b9ec006502ab096e857765c9fc4d5a30d6bad4`（代码、测试、文档、角色脚本与全部证据的提交；父提交 `e0d5e0d`，即接手时的 HEAD）。已推送：`git push origin features/261213-trend-smc-full-chain` 为快进 `e0d5e0d..76b9ec0`，`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` = `76b9ec006502ab096e857765c9fc4d5a30d6bad4`，见 `evidence/r13-1-main-post-commit.txt`。本报告、`state.yaml` 与三份提交之后生成的收尾记录（`r13-1-main-post-commit.txt`、`r13-1-main-pir-check.txt`、`r13-1-main-secret-scan-final.txt`）在其上的提交里入库：提交无法包含自己的提交号，所以 `workspace.current_revision` 指向 `76b9ec006502ab096e857765c9fc4d5a30d6bad4`；送审时工作区 clean，`current_dirty_files` 为空。
- 已有未提交文件：接手时 `git status --porcelain` 为空（`pom.xml`、`.mvn/jvm.config` 的堆上限已随 63f7443 提交），无他人在途改动。
- 本任务负责的修改文件：12 个代码 / 测试 / 文档文件（11 个已跟踪文件的修改 + 1 个新增测试类）、`iterations/013/evidence/` 目录（提交 `76b9ec006502` 内 88 个文件，另有提交之后生成的 3 份收尾记录），以及 `state.yaml` 与本报告。`apps/web/`、`scripts/e2e/` 本轮无改动。
- 生成的 PIR 文档：`iterations/013/implementation-report.md`（本文件）、`iterations/013/evidence/`（文件清单与 SHA-256 见 `evidence/r13-1-main-evidence-digests.txt`）、`state.yaml`；`iterations/013/repair-prompt.md` 由 A 生成，未改。

## 修改文件

表中 SHA-256 为送审时文件内容的字节摘要。

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java` | B（Java 实施者）：诊断新增 `RUNNER`、`STALE_SIGNAL`、`STRATEGY_ERROR` 检查，`CANDLE` 带陈旧判断，`SIGNAL` 只在 runner 进度到位时断言「无触发」；只读，依赖游标表与交易日志仓储 | `4d07360df8d54c900d294feec9d31e528460f5de8d466f6ba3e2d4768b5bfd59`（已随提交 76b9ec006502 提交，工作区与该提交一致） |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/service/TradeTaskDiagnosisServiceTest.java` | B：诊断单元测试 17 个（7 个按新口径更新，10 个新增覆盖陈旧 K 线、进度落后 / 缺失 / 已过窗口、陈旧信号、策略报错） | `0f14b044980741553462110ea815a315e811efcea4bb08125fbb2a747a1b1a99`（已随提交 76b9ec006502 提交，工作区与该提交一致） |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeDiagnosisRuntimeStateApiTest.java` | B（新增文件）：MockMvc + Testcontainers 的诊断接口测试 9 个（`r13a_*`） | `e3f22b64416e32aa4568472219a58dcd7d85353fe49c26e918b6f0e16d17f9cc`（已随提交 76b9ec006502 提交，工作区与该提交一致） |
| `runtime/python/tradepulse_runtime/strategy_runner/app.py` | B（Python 实施者）：评估完成写 runner 进度行；冷启动跳过收盘超过 `RUNNER_COLD_START_MAX_AGE_SEC` 的 K 线（缺省值在 run() 生效）；通知先于首轮 sweep 时从新鲜窗口下界回补 | `00c8faaf2e2fc7f5062c51adc648f9d27263e740f4d71e208fb416987a8f8d12`（已随提交 76b9ec006502 提交，工作区与该提交一致） |
| `runtime/python/tradepulse_runtime/strategy_runner/db.py` | B：`fetch_indicator_statuses`、`runner_cursor_name`、`record_runner_progress`（`execution_task_cursors` 只前进更新） | `c220875b30275d45121cf9e2298e3a45d506340c2cb7793ab944a1002161db8e`（已随提交 76b9ec006502 提交，工作区与该提交一致） |
| `runtime/python/tradepulse_runtime/strategy_runner/engine.py` | B：`IndicatorReferenceError`（`KeyError` 子类）写清指标名、状态与当次 K 线收盘事件；`handle_candle` 报错文本带事件信息 | `5de2139436cfd0ac0702f2750044b91f33369783805ffc5875f5d4749115025e`（已随提交 76b9ec006502 提交，工作区与该提交一致） |
| `runtime/python/tests/test_strategy_runner_sweep.py` | B：runner 冷启动、进度写入、缺省值位置等测试（+314 行） | `69d4a407c7ee7d0930d6620929cac79c68163dae2e2a77074e4bb7d32754cf2e`（已随提交 76b9ec006502 提交，工作区与该提交一致） |
| `runtime/python/tests/test_strategy_runner_indicator_ctx.py` | B：指标引用失效三例（改名 / 删除 / ERROR） | `fa34b4e7a4128c4d9a06a9f6b601b5380aff110de6a352f363ed0e57915565a0`（已随提交 76b9ec006502 提交，工作区与该提交一致） |
| `runtime/python/tests/test_strategy_runner_role_sql.py` | B：角色脚本含游标表 GRANT | `7ea79aa308cd44eafe6a506649a17460296778b2e5620294840b4c6fee241db0`（已随提交 76b9ec006502 提交，工作区与该提交一致） |
| `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` | B：`runtime_sandbox` 对 `execution_task_cursors` 的 SELECT / INSERT / UPDATE | `6add50e304828edd93eb2892cf49cba390b5cd74d0f3ac0eaae6dd114253af64`（已随提交 76b9ec006502 提交，工作区与该提交一致） |
| `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` | B（主会话）：「交易运行诊断的运行态口径（2026-12-17，第 13 轮）」一段 | `07b7325e6cadece55093355a671761ffc97a596499a57df1ac610906aee24f35`（已随提交 76b9ec006502 提交，工作区与该提交一致） |
| `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` | B（主会话）：诊断接口返回的运行态检查说明一段 | `f709cd0e04a92f08146b4f222afc1065bfe1482054ff75f0829336d88e6fde53`（已随提交 76b9ec006502 提交，工作区与该提交一致） |
| `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/`（目录；提交 76b9ec006502 内 88 个文件，逐文件 SHA-256 见 `r13-1-main-evidence-digests.txt`） | B（主会话 / 探测脚本实施者）：修复前现状、Java / Python 验收、变异检查、构建与部署、评审者脚本复跑、回归包、三项探测脚本与输出、第 12 轮探测复跑、页面回放、收尾核对；提交之后另生成 `r13-1-main-post-commit.txt`、`r13-1-pir-check.txt` 与 `r13-1-main-secret-scan-final.txt`，随实施报告的提交入库 | 目录无单一摘要；`r13-1-main-evidence-digests.txt` 的 SHA-256 为 `1d92073caf945d70bbf2851b445214fe83e3ab4a968217b8772e5ffc645e4f33`（已随提交 76b9ec006502 提交） |
| `pir/2026-12-13-001-crypto-trade-lifecycle/state.yaml` | B（主会话）：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`artifacts.implementation_report`、A 向 `next_action`、`workspace.current_*` | `d02ec31d1963094216c6936c2a3c98bfbb6689df87986d85c9d702424fd5b150`（随实施报告的提交入库，位于提交 76b9ec006502 之上） |

## 关键决策

- **诊断只读、不加表、不新增采集**（需求 §5.8）。四种运行态全部从现有事实推导：K 线表的最大开盘时间、`execution_task_cursors` 的 runner 进度行、信号与计划 / 影子的存在性、`strategies.error_count / last_error`、交易运行日志里的生效时间。
- **runner 进度写进现有任务游标表，而不是新表。** `execution_task_cursors` 本来就是「任务已消费到哪」的事实表；runner 只写自己的一行（名称带 `strategy_runner:` 前缀，`last_id` = K 线开盘时间 epoch 秒，只在前进时更新 `updated_at`）。代价是 sandbox 角色多一张表的 SELECT / INSERT / UPDATE：它本来就能写 `signals` 与 `strategies`，这张表不会带来更大的权限面。
- **区分「无触发」与「尚未处理」必须有 runner 进度这个事实。** 没有它时诊断只能说「最新 K 线之后没有新信号」，无法判断是策略没触发还是 runner 停机；这正是「不把未下单误报为正常无触发」要解决的问题。
- **冷启动只跳过超过新鲜窗口的 K 线，运行中不变。** 停机期间收盘、重启时仍在 300 秒窗口内的 K 线照常评估（与 Java 轮询器对自身停机期间产生的新鲜信号的处理一致，不算陈旧）；超过窗口的不评估、不产生信号，只记进度。运行中迟到补发的 K 线保持原行为：照常评估并留下信号记录，陈旧信号由 Java 轮询器按既有 `SIGNAL_STALE` 口径不派发，诊断用 `STALE_SIGNAL` 说明。
- **冷启动缺省值只在正式进程入口生效。** `RunnerApp.__init__` 的缺省仍是 0（全量回放），`RunnerApp.run()` 在环境变量未设置时置为 300；直接构造 `RunnerApp` 的单元测试与历轮评审脚本行为不变，正式 runner 进程默认不回溯旧 K 线，`RUNNER_COLD_START_MAX_AGE_SEC=0` 可恢复全量回放。
- **开启检查不解析策略源码，本轮不在开启时拦截指标引用失效。** 策略对指标的引用是运行时按名称动态解析的，开启校验（§5.5）没有结构化的依赖信息；按提示词「若开启检查即可发现失效」的条件，本轮不新增静态解析。开启后的第一根收盘 K 线就会在诊断里报出指标名与状态。
- **诊断卡片文案由后端下发，前端通用渲染，本轮不改 Web 源码**；页面用真实组件回放捕获的真实响应核对（`evidence/r13-1-ui-diagnosis.txt`）。
- **故障注入方式**：R13-3 场景 a 用 `REVOKE INSERT ON signals FROM runtime_sandbox` 制造「已收到但写失败」，`finally` 里恢复并用 `has_table_privilege` 前后取证；这是本轮唯一一次不经正式 API 的库操作，只改隔离库里自建 runner 角色的权限，不写业务数据。
- **探测参数：交易显式单笔风险 0.5%。** 默认口径下 1000 资金桶每单名义 ≈ 142.86（1% 风险 / 7% 止损），而桶内卫星层上限 = 1000 × 0.8 × 30% = 240，同一交易第二张同向信号单必然被既有风控以 `LAYER_CAP_EXCEEDED` 拒绝（实测见 `evidence/r13-1-attempt3-layer-cap.txt`）。这是既有风控与资金桶口径，本轮不改；探测改用建交易的正式字段 `riskPct=0.5`（每单 ≈ 71.43，三单 214.29 ≤ 240），风控照常生效。
- **实施拆成三个范围更小的任务**（Java 诊断与测试文档、Python runner 与角色脚本、隔离栈探测脚本），文件范围互不重叠；探测脚本实施者首次因模型网络中断停止且未落盘，恢复后重写。反向检查、评审者脚本复跑、部署 jar 构建与隔离栈部署由主会话亲自执行。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| 三项修复前现状 | 隔离栈（第 12 轮 jar + 当前 runner）`r13-0-repro-before.py` | 停更 370 秒仍「K 线数据已就绪」；指标改名后 `error_count=1` 仍「策略运行中 / 还没有产生信号」；冷启动整段回放 32 行 | PASS（缺口成立） | `evidence/r13-0-repro-before.txt` |
| R13-1 停更行情 | 隔离栈新 jar + 新 runner，`bash r13-1-stale-market.sh run` | 44 项全部通过。① 基线：K1 收盘后 1 张 FILLED。② 停更 K3–K5（B0+16m、B0+24m 两次观察）：诊断 `CANDLE WARN「K 线数据陈旧，策略在等待行情：最近一根 K 线 …，之后已 N 分钟没有新 K 线」`、`SIGNAL INFO「行情停更，策略在等待新 K 线收盘后评估」`，状态 WARNING；期间计划 / 订单 / 成交保持 1 / 1 / 1，现金不变，K 线表最大开盘时间不变。③ 回补 K3=112（满足触发）/ K4=80 / K5=70：只新增 1 条 K3 的 BUY 信号且无计划、无订单（计划 / 订单 / 成交仍 1 / 1 / 1，现金不变）；诊断 `STALE_SIGNAL WARN「最近一次信号未自动执行：其 K 线 … 的收盘时间已超出新鲜窗口（300 秒）；停更、中断或暂停期间的旧信号不补单」`、`SIGNAL INFO「…已评估，未触发信号（无触发）」`，不出现 `RUNNER` WARN；runner 进度行到 K5。④ 新鲜触发 K6=115：恰好 1 张新 FILLED（订单 2、成交 2、计划 2、信号 3），新订单 ID 与基线不同，诊断回到 HEALTHY。⑤ 复投 K6：changed=0、unchanged=1，30 秒内计数不变；账务：两笔成交名义 142.857，现金 + 持仓保证金 == 10000，持仓数量 = 成交数量之和，桶统计 ordersCount=2、usedAmount=持仓名义额 | PASS | `evidence/r13-1-stale-market.txt`、`r13-1-stale-market-20261217T140801Z.json` |
| R13-2 指标引用失效 | 隔离栈，`bash r13-2-indicator-ref.sh run` | 57 项全部通过。路径 A（改名）：指标改名后送入触发 K 线，`strategies.error_count=1`，`last_error` 含「指标「<原名>」不存在（已删除或已改名）」与当次收盘事件；零信号 / 计划 / 订单 / 成交 / 持仓，现金仍 10000；诊断 `STRATEGY_ERROR WARN「策略在最近一次 K 线收盘处理时报错（连续 1 次）：策略引用的指标「…SMA3」不存在（已删除或已改名）；当前有效指标 1 个（K 线 … 的 5m 收盘事件，标的 …）」` 与 `SIGNAL INFO「最新 K 线 … 已处理：策略报错，未产生信号」`，不出现「无触发」；恢复原名后 K2 新鲜触发恰好 1 张 FILLED，`error_count` 回 0，`STRATEGY_ERROR` 消失。路径 B（ERROR）：PUT 非法 sourceText 使指标 status=ERROR（响应 200，lastError 为语法错误），触发 K 线后零新信号 / 计划 / 订单 / 成交，诊断 `STRATEGY_ERROR WARN「…状态为 ERROR，不可用（指标错误：syntax error …）…」`；恢复后复位 K5 无信号、`error_count` 回 0，K6 新鲜触发恰好 1 张新 FILLED（订单 2），账务与桶归属一致。路径 C（删除指标）为可选路径，未运行（未指定 `--with-delete`）；该路径的报错文案由单元测试覆盖 | PASS | `evidence/r13-2-indicator-ref.txt`、`r13-2-indicator-ref-20261217T140801Z.json` |
| R13-3 通知中断与进程重启 | 隔离栈，`bash r13-3-notify-restart.sh run` | 74 项全部通过（第 2 次运行；第 1 次运行 46 项通过后停在探测脚本自己的 Java 重启 helper 上，见偏离第 9 条）。① 基线：K1 收盘后 1 张 FILLED。② 场景 a（已收到但写失败）：K3 收盘前 4 秒在隔离库执行 `REVOKE INSERT ON signals FROM runtime_sandbox`（`has_table_privilege` true → false），K3=112 的收盘事件送达 runner 但写入失败：+7 秒诊断 `RUNNER WARN「最新已收盘 K 线 … 尚未被策略处理（策略运行器中断、启动中或写入失败后待重试）」`，订单仍 1、无 K3 信号；runner.log 留有 `handle_candle failed: permission denied for table signals` 与两次 `sweep failed` 重试行，无 giving up。收盘 +12 秒 `GRANT` 恢复（→ true），6 秒内订单恰好变为 2 且全部 FILLED（只补一次），30 秒内无第 3 张；账务与桶归属一致。③ 场景 b（停机时未接收的通知）：K5 收盘前 5 秒停 runner，K5=115 收盘投递时无人监听，30 秒内订单仍 2、无 K5 信号；停 execution 与隔离 Java，等到 K5 收盘已 5 分 40 秒后用新 jar 重启 Java（新 pid，外部 1551 的 starttime 前后一致）并启动 execution。runner 仍停机时诊断 `RUNNER WARN「…尚未被策略处理」`、订单仍 2；原样重发 K5（changed=0）后启动 runner（新 pid）：10 秒内进度行到 K5，诊断 `RUNNER WARN「K 线 … 在处理时已过新鲜窗口（策略运行器停机、行情停更或补发期间收盘），已按陈旧 K 线处理：不补单」`，runner.log 有 `cold start skip` 行，无 K5 信号、订单仍 2（停机期间的通知不回溯）。④ 回补 K6=70 时仍新鲜，被正常处理且无信号；K7=118 新鲜触发恰好 1 张新 FILLED（订单 3、成交 3、计划 3、信号 3）；复投 K7 changed=0，30 秒内计数不变；重启前后两张旧计划的状态 / 执行备注 / 订单关联不变（未补派发）；账务：三笔成交名义 214.29，现金 + 持仓保证金 == 10000，桶统计 ordersCount=3 | PASS | `evidence/r13-3-notify-restart.txt`、`r13-3-notify-restart-20261217T154043Z.json`、`r13-3-java-log-before-restart.txt` |
| 诊断八种运行态（Java） | `TradeTaskDiagnosisServiceTest`、`TradeDiagnosisRuntimeStateApiTest`（MockMvc + Testcontainers） | 聚焦 62 个用例通过（诊断服务 17 个、诊断接口 9 个、`TradeTaskApiTest` 36 个），0 失败 0 跳过 | PASS | `evidence/r13-1-main-java-focused-final.txt` |
| runner 冷启动、进度、指标错误（Python） | `pytest tests/test_strategy_runner_sweep.py tests/test_strategy_runner_indicator_ctx.py tests/test_strategy_runner_role_sql.py …` | 聚焦 88 passed / 2 skipped（2 个 skipped 为既有用例）；第 3、5 轮评审脚本在缺省环境下直接通过 | PASS | `evidence/r13-1-python-runner.txt` |
| 反向检查（仅一次性副本） | Java 8 组：M1 去掉 K 线陈旧判断、M2 runner 落后不告警、M3 已过窗口 / 冷启动跳过不告警、M4 去掉陈旧信号检查、M5 去掉 `STRATEGY_ERROR`、M6 进度行缺失当作已追平、M6b 进度行缺失仍断言无触发、M7 策略报错仍断言无触发；Python 4 组：M5 冷启动陈旧判断恒假、M6 报错不写指标名、M7 不写进度行、M8 冷启动通知不回补新鲜 K 线 | 12 组全部检出：Java 8 组分别使 3 / 2 / 2 / 4 / 2 / 6 / 2 / 3 个用例失败，Python 4 组均 pytest 退出 1；每组前后工作区 `git status` 一致 | PASS | `evidence/r13-1-main-mutation-check.txt`、`r13-1-main-mutation-python.txt` |
| 受影响回归 | 主会话在一次性副本复跑 47 个测试类 | 232 + 92 + 137 = 461 个用例全部通过（16 + 15 + 16 个测试类，含 `TradeTaskLegacyPlanOpeningApiTest` 16 个、真实 Python 执行引擎用例与六个受保护测试类） | PASS | `evidence/r13-1-main-java-affected-core.txt`、`r13-1-main-java-affected-rest.txt`、`r13-1-main-java-supplementary.txt` |
| 评审者第 6–11 轮脚本与 R12-1 / F-10 | 仓库根复跑 7 个脚本 | 与第 12 轮基线一致：第 11 轮 legacy-dispatch 16 / 0（两个原反例 `reviewLegacyDispatchWhileSuspended`、`reviewLegacyDispatchAfterResume` 通过）；第 10 轮 late-import 21 / 0；第 9 轮 resume-membership 退出 0；第 8 轮 freeze-membership 退出 1（`Tests run: 9, Errors: 1`，与第 12 轮相同的已知差异：脚本硬编码期望 200、实际 422）；第 7 轮 interleave 退出 0、flow 退出 0；第 6 轮 control 退出 0 | PASS（第 8 轮为已知差异） | `evidence/r13-1-main-review-*-rerun.txt` |
| AC-1、AC-2、AC-3 与回归包 | `bash r13-1-regress.sh` | 九步全部通过（`failed_steps=0`，14:08–14:30Z，最终代码 + 新 jar + 新 runner）：① Web 七个测试文件 128 / 128；② `tsc -b` 退出 0；③ Python 全量 819 passed / 20 skipped；④ 前五轮评审复现脚本 5 个全部退出 0；⑤ F-06 替身清理检查 107 / 0；⑥ 端到端链路检查 144 项 PASS（AC-1 创建、AC-2 无前视、AC-3 单笔上穿与复投幂等）；⑦ 隔离栈状态 healthy；⑧ 回归后只读查询；⑨ 敏感值扫描 CLEAN | PASS | `evidence/r13-1-regress.txt`、`r13-1-real-chain/` |
| 页面呈现 | `python3 -B r13-1-ui-diagnosis.py`（esbuild 离线打包 + headless Chrome，真实组件 `TradeDetail`；输入为三项探测保存的真实诊断 / 详情 / 列表响应） | 26 项全部通过：三种状态都渲染出「运行诊断」卡片，整体状态「有风险」，卡片条目数与接口 checks 数一致（8 / 9 / 9），每条 message 全文可见；停更状态含「K 线数据陈旧」「等待行情」，runner 未处理状态含「尚未被策略处理」，策略报错状态含「报错」「策略报错」；WARN 条目显示「注意」，INFO 条目显示「说明」 | PASS | `evidence/r13-1-ui-diagnosis.txt` |
| R6-1 至 R6-3 与第 12 轮四个隔离栈探测 | 第 12 轮脚本副本在新 jar + 新 runner 上复跑 | 四个探测全部通过，项数与第 12 轮基线逐项相同：存量冻结联动 S1–S6 为 183 / 0（14:18–14:25Z，与 R13-1 / R13-2 并行）；交易运行控制（R6-1 人工确认、冻结与显式恢复、关闭与再开启，F-07 / F-08 / F-09）267 / 0（16:21–17:01Z）；入口探测（存量导入、批量恢复、冻结与删除并发）266 / 0（17:01–17:10Z）；存量计划开启（含重启 Java 后补派发不补单）82 / 0（17:10–17:25Z）。后三个串行运行，因为它们各自会停 / 启 execution engine 或重启隔离 Java。 | PASS | `evidence/r13-1-r12-regress/` |

补充受影响项的复验结果和外部阻塞的恢复条件：无外部阻塞。受影响的诊断接口由第 12 轮四个隔离栈探测复跑覆盖，页面由真实组件回放核对。隔离库终态（`evidence/r13-1-main-db-final-state.txt`）：本轮探测的 12 个交易全部关闭；链路检查脚本按其既有行为保留 2 个开启的交易（行情不再推进，不会产生订单）；本轮新建账户没有冻结未解冻的，也没有 NEW 订单；`runtime_sandbox` 对 `signals` 的 INSERT 权限与对游标表的三项权限均为 true。可选检查单独说明：R13-2 路径 C（删除指标）未运行，验收标准「改名或删除之一」已由改名路径满足，删除路径的报错文案由单元测试覆盖；它与本轮验收标准的关系是补充而非必达。复用的证据：六个受保护测试类、`TradePlanOpeningGuard`、`SignalPlanPoller` 与历轮评审脚本本轮逐字节未改，其在一次性副本中的运行结果见受影响回归与评审者脚本复跑各文件。

## 阶段进度

本轮交付优先级 P0，步骤 4 原计划增量 3 项（R13-1 至 R13-3），修复派工 0 项。首次实测通过的结果与证据（时间为 UTC）：

- 11:51Z 修复前现状实测，三项缺口成立（`r13-0-repro-before.txt`）。
- 12:51–12:55Z Java 受影响 47 个测试类 461 个用例通过（`r13-1-main-java-affected-core.txt`、`-rest.txt`、`-supplementary.txt`）；12:59–13:05Z Java 反向检查 8 组全部检出（`r13-1-main-mutation-check.txt`）；13:11Z 诊断聚焦 62 个用例通过（`r13-1-main-java-focused-final.txt`）。
- 12:57Z 构建隔离 jar（SHA-256 `87dfe00c…`）并部署隔离栈（`r13-1-main-build.txt`、`r13-1-stack-deploy.txt`）；14:07Z runner 重启到最终代码（`r13-1-runner-redeploy.txt`）。
- 13:05–13:10Z 评审者第 6–11 轮脚本复跑，与第 12 轮基线一致（`r13-1-main-review-*-rerun.txt`）。
- 13:43Z runner 聚焦 88 passed / 2 skipped、Python 反向检查 4 组全部检出（`r13-1-python-runner.txt`、`r13-1-main-mutation-python.txt`）。
- 14:30Z 回归包九步全部通过，含 Python 全量 819 passed / 20 skipped 与端到端链路 144 项 PASS（`r13-1-regress.txt`）。
- 14:45Z R13-1 44 / 0、R13-2 57 / 0 通过（均为第 4 次运行；`r13-1-stale-market.txt`、`r13-2-indicator-ref.txt`）。
- 14:25Z 第 12 轮存量冻结联动探测 183 / 0（`r13-1-r12-regress/r12-1-legacy-freeze-chain.txt`，与 R13-1 / R13-2 并行）。
- 16:20Z R13-3 74 / 0 通过（第 2 次运行；`r13-3-notify-restart.txt`）；16:21Z 页面回放 26 / 0（`r13-1-ui-diagnosis.txt`）。
- 17:01Z 第 12 轮交易运行控制 267 / 0、17:10Z 入口探测 266 / 0、17:25Z 存量计划开启 82 / 0（`r13-1-r12-regress/` 下各自的 `.txt`，驱动记录 `driver-serial.txt`）。

同级待办与恢复条件：无阻塞。AC-4 整项仍缺「异常诊断中本轮未覆盖的原因」与「多订阅多桶反向隔离」（后者依赖 D3 授权范围对齐，留专项派工）。本轮约 6 个半小时（19:20 接手至次日 01:50 送审，本地时间）。耗时较长的三段：R13-1 / R13-2 前三次失败后的定位与第 4 次运行约 1 小时 45 分钟，R13-3 两次运行与中间的 helper 修复约 1 小时 35 分钟，第 12 轮四个隔离栈探测的复跑约 1 小时 10 分钟。

## 相对于提示词的偏离

1. **探测脚本三次失败后调整，失败输出全部保留。** 第 1 次：预热起点按 B0 推导，在 5 分钟块末启动时最后一根预热 K 线尚未收盘，摄入返回 400（`r13-1-stale-market-attempt-1.txt`、`r13-2-indicator-ref-attempt-1.txt`），改为按当前时刻推导预热起点。第 2 次：公共模块取错上下文键名（`taskPublicId` 应为 `tradeTaskPublicId`），K1 成交后脚本自身崩溃（各自的 `-attempt-2.txt`）。第 3 次：全部前置检查通过，但恢复后的新鲜触发未成交——先取 java.log、runner.log、计划与影子记录区分原因，确认信号已产生、计划已建，被既有风控以 `LAYER_CAP_EXCEEDED` 拒绝（`r13-1-attempt3-layer-cap.txt`、`r13-1-stale-market-attempt-3.txt`、`r13-2-indicator-ref-attempt-3.txt`），随后把建交易参数改为 `riskPct=0.5`，第 4 次通过。
2. **场景参数 `riskPct=0.5`**（见关键决策）。没有绕过风控：被拒的计划保持 DRAFT、影子记 `AUTO_REJECTED`，作为「风控拒绝」与其它运行态可区分的实例留档。
3. **冷启动缺省值的位置**。提示词未规定放哪里；为了让历轮评审脚本与单元测试保持全量回放语义，缺省值在 `run()` 生效而不是构造函数。首版放在构造函数时，回归包第 ④ 步的第 3、5 轮评审脚本在缺省环境下失败（`r13-1-regress-attempt-1.txt`）；调整后缺省环境直接通过（`r13-1-regress.txt`），原脚本未改。调整前的等效对照（关闭缺省即通过）保留在 `r13-1-main-review-r3-r5-cold-start-equivalence.txt`。
4. **故障注入**：R13-3 场景 a 在隔离库执行一次 `REVOKE` / `GRANT`（自建 runner 角色的权限），是本轮唯一不经正式 API 的库操作，`finally` 兜底恢复。
5. **角色权限**：`runtime_sandbox` 对 `execution_task_cursors` 多一条 GRANT；隔离库在部署时执行了同一条 DCL（前后 `has_table_privilege` 见 `r13-1-stack-deploy.txt`）。
6. **第 12 轮探测用副本复跑**。原脚本把输出目录写死为 `iterations/012/evidence`，为不改动旧轮目录，用只改三行路径常量的副本运行（`.py` 与原文件逐字节相同），对照见 `r13-1-r12-regress/r12-equivalence.txt`；`iterations/012` 的 git 状态为空。
7. **未运行的入口**（如实记录）：R13-2 可选路径 C（删除指标）未运行；受控时钟未使用（全部按真实 5 分钟周期等待）；人工浏览器操作未做（页面核对用真实组件 + headless Chrome 回放）；LIVE 路径未运行（约束要求 LIVE 关闭）。
8. **过程记录归位**：两份早期验收输出（Python 聚焦 86 passed、反向检查首轮）当时误落在仓库根目录，已原样移入证据目录（`r13-1-python-runner-attempt-1.txt`、`r13-1-main-mutation-python-early-run.txt`），最终结果以 `r13-1-python-runner.txt`、`r13-1-main-mutation-python.txt` 为准。
9. **R13-3 探测脚本自身的 helper 修复。** 第 1 次运行在场景 a 全部通过后停住：场景 b 先用 `__stop_java` 停了隔离 Java，随后调用的 `__restart_java` 却要求 Java 正在运行且归属吻合（`[ERROR] Java pid 不一致（pid文件=missing 记录=missing）`，`r13-3-notify-restart-attempt-1.txt`）；同一路径上 `__start_execution` 在 runner 有意停机时会调用要求 runner 存活的 `check_workers`。修复只涉及包装脚本 `r13-3-notify-restart.sh` 的这两个子命令（Java 已停止则跳过停止步骤直接启动；runner 停机时只等执行引擎自身的 LISTEN 行），不改共享 helper `scripts/e2e/paper_lifecycle_env.sh`，pid 文件或归属记录只要存在一项仍走严格核对。修复由实施者完成，主会话亲自复跑 helper 七步通过（`r13-3-helper-fix-verify-main.txt`；实施者自测见 `r13-3-helper-fix-verify.txt`），第 2 次运行 74 项通过。第 1 次运行保存的脱敏 java.log 已被后续 helper 验证覆盖，未保留。

## 未解决问题与风险

1. **同一资金桶内第二张同向信号单在默认口径下必被拒绝。** 每单名义 ≈ 桶 × 1% / 7% = 14.29%，而桶内卫星层上限 = 桶 × 0.8 × 30% = 24%，两单即超限。这是既有风控与资金桶口径，不在本轮范围，未改；本轮只取到计划 `execution_note`、影子 `AUTO_REJECTED` 与 java.log，未单独取证该状态下诊断接口的呈现（由既有 `LAST_REJECTION` 检查负责）。是否符合产品预期（策略连续两根触发时第二笔永远开不出）建议后续派工确认。
2. **两侧新鲜窗口是两个独立常量。** runner 冷启动窗口 `RUNNER_COLD_START_MAX_AGE_SEC` 缺省 300 写在代码里，Java 的 `tradepulse.execution.signal-plan-max-age-seconds` 缺省也是 300；只改其中一侧会让 runner 跳过 Java 仍认为新鲜的 K 线（或反之），调配置时需同步。
3. **进度行的语义边界。** 进度行只在评估成功或冷启动跳过时前进；策略报错时不前进，诊断表现为「最新 K 线已处理：策略报错」，依据是 `strategies.error_count`；连续 5 次报错策略自动暂停后由 `STRATEGY` 检查 BLOCK 接管。
4. **R13-3 的故障注入范围。** 场景 a 只覆盖「signals 表不可写」一种写失败；执行器不参与信号写入，只在场景 b 随 Java 一并停启。
5. 隔离栈保持运行供评审者复用，未执行 `down`；外部文件（`chart_compute.py` 等）、线上进程与在用 target jar 未触碰。

## 建议评审重点

- `TradeTaskDiagnosisService` 新增检查的推导条件：`RUNNER` 两种文案的判定边界（`last_id` 小于最新已收盘 K 线 vs. 进度时间晚于收盘 + 新鲜窗口），以及「无触发」只在进度到位时断言、进度行缺失时不误报。
- `app.py` 进度行的写入点（评估成功后、冷启动跳过时）与写失败只告警；缺省值在 `run()` 生效的取舍是否可接受。
- R13-3 的 `REVOKE` 注入与恢复取证；重启后 K5 不回溯的判定路径。
- 探测参数 `riskPct=0.5` 的合理性与第 3 次失败记录是否足以说明「不是链路问题」。
- 设计文档与 API 文档新增段落和实际下发文案是否一致。
