# 实施报告

## 状态
COMPLETED

## 摘要

第 16 轮是 F-15 的缺陷修复（R16-1 → R15-1 / AC-4，交付优先级 P0，步骤 4），外加一项计划内补验（R16-2 → AC-4，第 13 轮评审记录为未覆盖的「删除指标」路径）；缺陷修复 1 项、计划内补验 1 项、原计划新增派工 0 项。要关闭的现象是：最新已收盘 K 线 T 的评估实际报错（`on_bar` 抛错后 `bump_error`），随后 `resume`（ERROR→ACTIVE）或 `addVersion`（转译成功）清除了策略的报错状态，运行诊断仍把 T 显示为 `SIGNAL INFO「行情正常：最新 K 线 T 已评估，未触发信号（无触发）」`、整体 HEALTHY。根因是按策略评估事实只记录「最近处理到哪根 K 线」而不含结果，SIGNAL 文案又依赖会被恢复动作清空的 `error_count` / `last_error`。

- **最小定位检查（先于改码）**：在一次性副本（`git archive HEAD` + 临时参数化用例，不改仓库源码）用第 15 轮代码跑 72 组合矩阵——T 的真实结果 `SUCCESS` / `ERROR` × 状态 `ACTIVE` / `ERROR` / `PAUSED` × `error_count` 0 / 3 × `last_error` 空 / 非空 × 事实 无 / 落后 / 到 T——恰好 3 个组合失实：其中 2 个是「事实到 T、T 的真实结果为报错、策略 ACTIVE、`last_error` 为空」（`error_count` 为 0 或大于 0，即入口 (a)(b)(c)）；另 1 个是额外发现的「`error_count=0` 且 `last_error` 非空」，在第 15 轮代码上同样误称已评估（第 14 轮口径要求两者同时成立才显示报错）；其余 69 个组合如实。结果与新假设一致，按行为表实现，并把该额外组合一并纳入矩阵回归。
- **修复（事实带结果，文案只依赖事实）**：新增迁移 `V65__strategy_evaluation_result.sql` 给 `strategy_evaluations` 增加 `last_result VARCHAR(16) NOT NULL DEFAULT 'UNKNOWN'`（`CHECK` 限定 `UNKNOWN` / `SUCCESS` / `ERROR`，既有行按结果未知处理），实体 `StrategyEvaluation` 同步；Python runner 的 `db.record_strategy_evaluation` / `engine._record_evaluation` 带结果写入——`on_bar` 成功（含 FLAT）记 `SUCCESS`、报错记 `ERROR`，`GREATEST` 单调语义保持，更新 K 线才覆盖结果，同一根重放取最近一次结果，乱序旧 K 线不回写；非 ACTIVE 不写，写入失败仍是 best-effort。诊断 `TradeTaskDiagnosisService` 的 SIGNAL 分支改为四行行为表，只依赖「策略是否运行、事实时间、事实结果、T 上是否有信号」：事实缺失 / 落后 / 结果未知 → 过渡期文案（保持）；到 T 且成功 → 「行情正常：… 已评估，未触发信号（无触发）」（保持）；到 T 且报错、策略仍带报错状态 → 「已处理：策略报错，未产生信号」+ `STRATEGY_ERROR WARN`（保持）；到 T 且报错、报错状态已被恢复动作清除 → 新文案「最新 K 线 T 在策略报错时处理，未产生信号；策略已恢复运行，等待下一根 K 线收盘后才会重新评估，这根 K 线不会补单」（hint「无需重复恢复策略；旧 K 线不会补开订单」，`level INFO`、整体 HEALTHY、`at` 为 T）。两份文档的运行诊断段落追加第 16 轮补充并修订第 15 轮表述。
- **验证**：Java 聚焦 154 个用例全部通过（`TradeTaskDiagnosisServiceTest` 105 = 既有 27 + 新增 78（72 组合矩阵 + 入口 (a)–(e) 5 个 + `UNKNOWN` 结果 1 个）；`TradeDiagnosisRuntimeStateApiTest` 13 = 既有 11 + 新增 2 个真实表 + 正式 `resume` / `POST /api/v1/strategies/{publicId}/versions` 用例；`TradeTaskApiTest` 36）；Python 聚焦 99 passed / 2 skipped、全量 830 passed / 20 skipped；一次性副本变异（SIGNAL 分支退回第 15 轮口径）被 14 个用例检出（DETECTED）；真实库 upsert 语义验证通过。隔离栈部署本轮 jar（Flyway 应用 V65、Hibernate validate 通过、`runtime_sandbox` 对该表三项权限均为 true）。真实链路（B0=2026-12-18T11:45:00Z）：R16-1 报错当根同周期恢复探测 102 PASS / 0 FAIL；第 15 轮 `r15-1` 回归 62 / 0；第 14 轮 `r14-1` 回归 128 / 0；R16-2 `r13-2-indicator-ref.sh run --with-delete` 81 / 0（路径 A 改名、B 源码非法、C 删除并同名重建全过，未发现缺陷）。源码已提交并推送（`b8dedbf1f92b709780b2c3159d10f4484a6e656a`）。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`。
- 本地任务根目录：`/root/workspace/projects/trade-pulse`。
- 提示词基线版本：原始基线 `be198625602b82572dfd27949afd4f08a233f338`；本轮代码基线为第 15 轮送审源码提交 `3b439d84d002257c50f2cca3aa6f9686d2b6bfb6`（其上 `d359e7f6de619367b46032dd6a0a3bf68701b986` 为第 15 轮批次文档提交，`2f9b5cce71bcd7a8d4b89223be669b4ca84b836c` 为 A 的第 15 轮评审交付，均只含 `pir/` 批次文档）。
- 开工前拉取：首次接手（2026-12-18T09:54:35Z）本地与远端同为 `2f9b5cc`，`git pull --ff-only` 为 Already up to date（`evidence/r16-0-main-takeover.txt`）。同轮恢复（2026-12-18T12:04:48Z）`git fetch origin` 后 `git merge --ff-only origin/features/261213-trend-smc-full-chain` 为 Already up to date，HEAD 仍为 `2f9b5cc`，新增提交 0（`evidence/r16-0-main-resume-takeover.txt`）。
- 当前版本：`b8dedbf1f92b709780b2c3159d10f4484a6e656a`（本轮 11 个源码 / 测试 / 文档文件）。已推送：`git push origin features/261213-trend-smc-full-chain` 为快进 `2f9b5cc..b8dedbf`，`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` = `b8dedbf1f92b709780b2c3159d10f4484a6e656a`，见 `evidence/r16-1-main-post-commit.txt`。提交无法包含自己的提交号，所以 `workspace.current_revision` 指向源码提交；送审时工作区没有未提交的源码文件，`current_dirty_files` 为空。
- 已有未提交文件：首次接手时工作区除 `baseline_dirty_files` 记录的外部目录外 clean。同轮恢复时，上一会话段已留下本轮未提交的 11 个源码文件（字节最后修改不晚于 2026-12-18 18:02:50+08:00，早于部署 jar 的构建时间 18:07:21）与 `iterations/016/evidence/`，没有实施报告或检查点；恢复后逐一对照提示词核对了全部差异，并重新复跑 Java / Python 验证后才沿用此前证据。`iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt` 是第 13 轮评审期间遗留的未跟踪文件（与已跟踪的 `r13-2-indicator-ref.txt` 原字节相同），不属本轮，未动、不入本轮提交。
- 本任务负责的修改文件：11 个代码 / 测试 / 文档文件（10 个修改 + 1 个新增），以及 `iterations/016/evidence/` 目录、`iterations/016/implementation-report.md` 与 `state.yaml`。`apps/web/`、`scripts/e2e/` 本轮无改动；`tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` 未改（同一张表，第 15 轮已授 `SELECT, INSERT, UPDATE`）；未触碰外部 `chart_compute.py`、`import_binance_swap_data.py`、`import_cn_stock_data.py`、`V63__drop_redundant_lookup_indexes.sql`、`V64__strategy_evaluations.sql`（字节未改）、仓库 target jar、线上服务与 `/root/workspace/projects/trade-pulse-deploy`。
- 生成的 PIR 文档：`iterations/016/implementation-report.md`（本文件）、`iterations/016/evidence/`（文件清单与 SHA-256 见 `evidence/r16-1-main-evidence-digests.txt`）。本轮复跑旧脚本时由脚本默认输出位置落在历史目录的新文件（其中既有文件一个字节未动）：`iterations/013/evidence/r13-2-indicator-ref-attempt-5.txt` 与 `-attempt-6.txt`（该脚本轮转保留的两次中断输出）、`iterations/013/evidence/r13-2-indicator-ref-20261218T114107Z.json`、`iterations/014/evidence/r14-1-auto-pause-diagnosis-20261218T114107Z.json`、`iterations/015/evidence/r15-1-evaluation-fact-probe-20261218T114107Z.json`（R16-2、R14-1、R15-1 的 JSON 快照；控制台输出里引用了这些路径，故未移动）。`iterations/013/evidence/r13-2-indicator-ref.txt` 被 R16-2 脚本的默认输出覆盖，运行结束后已恢复为第 13 轮原字节（SHA-256 `ad3003edf76cce2442a258cf9ddc5ab55deb205567b051a83655c4e3ad4f3ba3`，与 HEAD 一致），本轮输出另存为 `evidence/r16-2-indicator-ref-with-delete.txt`。`iterations/016/repair-prompt.md` 由 A 生成，未改。

## 修改文件

表中 SHA-256 为送审时文件内容的字节摘要（与源码提交 `b8dedbf` 内内容一致；由 `evidence/r16-1-main-post-commit.txt` 逐个核对）。

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `tradepulse-bootstrap/src/main/resources/db/migration/V65__strategy_evaluation_result.sql` | B：新增迁移，`strategy_evaluations` 增加 `last_result VARCHAR(16) NOT NULL DEFAULT 'UNKNOWN'`、`CHECK (last_result IN ('UNKNOWN', 'SUCCESS', 'ERROR'))` 与列注释；只新增，未改 V64 | `ff727bad470f2b23398a8ac96845ac27da6d50ca936c5598e7a9cfe2cfd1dc01` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/domain/StrategyEvaluation.java` | B：实体增加 `lastResult` 列映射（`last_result`，非空，长度 16）；保留三参构造（默认 `UNKNOWN`）并新增带结果的四参构造 | `70cea9cbe41676538396f17803c034015acc6623d1399bd811574b41c234109f` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java` | B：`runnerInPlace && !runnerSkippedStale` 分支的 SIGNAL 改为四行行为表（事实缺失 / 落后 / 结果未知 → 过渡期文案；结果 `ERROR` 且策略仍带报错状态 → 「已处理：策略报错」；结果 `ERROR` 且报错状态已清除 → 恢复文案 + hint + at；结果 `SUCCESS` → 「行情正常 … 已评估」；其余取值兜底为过渡期文案）；保持只读，其他检查与文案不变 | `9f4fe09be41157ae7ef820842d828937b309be346bbf3f594639c4f2d60e501a` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/service/TradeTaskDiagnosisServiceTest.java` | B：新增 72 组合参数化矩阵 `erroredBarMatrixFollowsEvaluationResult`（最小定位检查留作回归）与入口 (a)–(e)、`UNKNOWN` 结果共 6 个确定性用例；两个既有「策略报错」用例的事实夹具补 `ERROR` 结果；`stubEvaluation` 增加带结果重载；共 105 个，既有 27 个保留通过 | `97c8a56726f441e4d861b65d9b3ad547fa528b5adc4916e2fcdc8f18422334a1` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeDiagnosisRuntimeStateApiTest.java` | B：新增 `r16a_resumedSameBarErroredEvaluationExplainsRecoveredError`（正式 `resume`，ERROR→ACTIVE）与 `r16b_addVersionClearsLastErrorAndExplainsRecoveredErroredBar`（正式 `POST /api/v1/strategies/{publicId}/versions`，转译成功后 `last_error` 清空、`error_count` 保留），真实表 + 新文案断言；`saveEvaluation` 增加带结果重载；一个既有报错用例的事实夹具补 `ERROR`；共 13 个，既有 11 个保留通过 | `ee226d63cd1de676e650e9bc2db1a2c25b95e2f79de65e57e6b7d1516795ab9a` |
| `runtime/python/tradepulse_runtime/strategy_runner/db.py` | B：`record_strategy_evaluation` 增加 `result` 参数（仅 `SUCCESS` / `ERROR`，非法值在访问数据库前拒绝）；upsert 增加 `last_result` 列与 `CASE`（`EXCLUDED.last_bar_open_time >=` 旧值时覆盖，否则保留），`GREATEST` 与 `last_evaluated_at` 语义不变 | `f0542a53afa9a5960009052f73eb293878f2ac7e0c2184354c0ed633549cba64` |
| `runtime/python/tradepulse_runtime/strategy_runner/engine.py` | B：`_record_evaluation` 透传结果；`handle_candle` 在 `bump_error` 后写 `ERROR`、在 `clear_error` 后写 `SUCCESS`；未改评估 / 信号 / 错误计数 / 事务 / 返回值 | `7e24f4d5e75fc40f6fda7a4a065bbcff8a8fcdaa03f73adc00e6b01650fb3b70` |
| `runtime/python/tests/test_strategy_runner_evaluation_fact.py` | B：既有断言补结果；新增 `test_record_strategy_evaluation_error_result_params_and_commit`、`test_monotonic_upsert_keeps_newer_bar_and_last_same_bar_result`、`test_record_strategy_evaluation_rejects_invalid_result` | `7b207480a437d1ae5c1923d75f90322a8d7cd2c5c5d0e26eb5199ed7f82d1c3c` |
| `runtime/python/tests/test_strategy_runner_indicator_ctx.py` | B：`_Recorder.evaluations` 与 `_patch_db` 的 monkeypatch 适配带结果的签名 | `a97e0006bf7cb5a1327114c061e4a1f863b23919f3938268e72e8af8d23d6c8a` |
| `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` | B：运行诊断段落追加「（2026-12-18，第 16 轮补充）」（V65、写入结果语义、四行行为表与精确文案 / hint / at、其余检查不变），并修订第 15 轮补充中「`on_bar` 报错后同样写入」与「事实到位即已评估」的表述 | `5844292e2bc44fb3fe49d8ccbd5f9404f3895c8fa271dbb675312c7ca06a948d` |
| `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` | B：诊断接口段落追加同款第 16 轮补充，并修订第 15 轮表述 | `c0b0ee9165184f7e4254f83e36ecf5eeef188e34b4d1e554a22e0c0cdf408def` |
| `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/016/evidence/`（目录） | B（主会话与实施者）：接手与同轮恢复核验、最小定位检查、变异检查、Java / Python 聚焦与全量、真实库 upsert 语义、构建与部署、真实链路探测脚本与输出 / JSON、隔离库终态、提交后核对、敏感信息扫描与摘要清单；逐文件 SHA-256 见 `r16-1-main-evidence-digests.txt` | 目录无单一摘要 |
| `pir/2026-12-13-001-crypto-trade-lifecycle/state.yaml` | B：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`artifacts.implementation_report` 指向本轮报告、`workspace.current_revision: b8dedbf…`、`workspace.current_dirty_files: []`、`next_action` 指向独立 A | `2a10d25ee1ff7256e30cccfd2a9cc4568a96532f3aefd61f25bab12c3f146b69`（随本报告入库，位于源码提交之上） |

## 关键决策

- **事实带结果，文案不再借策略状态推断。** SIGNAL 四个分支只依赖（策略是否运行、事实时间、事实结果、T 上是否有信号）。`resume`、`addVersion`、指标修复等任何入口清除了报错状态之后都落到同一行判定，不再按入口逐个打补丁——这是第 14、15 轮连续返修的共同缺口。
- **判定顺序与兜底。** 事实缺失、落后于 T 或结果为 `UNKNOWN`（空值也按未知）→ 过渡期文案；到 T 且结果 `ERROR` → 按策略是否仍带报错状态分「已处理：策略报错」与「已恢复运行」两路；到 T 且结果 `SUCCESS` → 「行情正常」；`last_result` 出现其他取值时兜底为过渡期文案，任何路径都不会对报错 K 线输出「行情正常 / 已评估 / 无触发」。
- **第 14 轮口径保留。** 到 T 且报错、策略仍 ACTIVE、`error_count>0`、`last_error` 非空时仍显示「已处理：策略报错，未产生信号」并保留 `STRATEGY_ERROR WARN`（入口 (e)）；`STRATEGY_ERROR` 检查本身未改。
- **恢复文案的口径。** `level INFO`、整体 HEALTHY，与 `STRATEGY OK「策略运行中」` 自洽，不误报「策略未在运行」；hint「无需重复恢复策略；旧 K 线不会补开订单」避免引导重复恢复；`at` 为 T。代码、单测、接口测试、两份文档与真实响应逐字一致。
- **结果列只新增。** V65 `ADD COLUMN … NOT NULL DEFAULT 'UNKNOWN'` 加 `CHECK`；V64 字节未改。既有行以及旧 runner 写入的行（不带该列）都是 `UNKNOWN`，诊断走过渡期文案，最长一个周期后由 runner 自然更新。
- **写入语义与 best-effort 不变。** `last_result` 与 `last_evaluated_at` 用同一条件覆盖，`last_bar_open_time` 仍 `GREATEST`：更新 K 线写新结果，同一根重放取最近一次结果，乱序旧 K 线不改写更新 K 线的时间与结果。非法 `result` 在访问数据库前即拒绝；`_record_evaluation` 失败仍只 warning + rollback。该 upsert 语义另在隔离库用真实表逐步验证（`evidence/r16-1-main-db-result-semantics.txt`），不只靠 SQL 文本断言。
- **角色授权无需新增。** 同一张表，第 15 轮已授 `runtime_sandbox` 的 `SELECT, INSERT, UPDATE`；部署后实测三项均为 true，`create_runtime_sandbox_role.sql` 未改。
- **测试保留与补强。** 最小定位检查的 72 组合矩阵改名留作回归，断言补齐到文案逐字、hint、at、禁用词、整体状态与 `STRATEGY_ERROR` 有无；既有 27 个服务用例与 11 个接口用例的名称和断言目标不变，只在「策略报错」用例的事实夹具上补 `ERROR` 结果；接口用例用真实表走正式 `resume` 与 `POST /api/v1/strategies/{publicId}/versions`。
- **隔离栈部署严格限定。** 部署 jar 在仓库外副本构建（排除外部 V63、包含 V65），只重启隔离 Java 与 runner；外部 Java 1551、部署克隆 runner 1560、runtime 93411 未触碰。第三次启动改用 systemd 瞬态单元（`r16-java.service` / `r16-runner.service`），使隔离栈不再随会话结束被带走。
- **R16-2 按派工原样执行。** 脚本默认输出会覆盖第 13 轮已跟踪的证据文件；运行结束后把本轮输出另存到 `iterations/016/evidence/`，并把该文件恢复为原字节，历史证据不变。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| F-15 修复前缺口复现（最小定位检查，先于改码） | 一次性副本 `/root/.cache/pir-acceptance/r16/mincopy`（第 15 轮代码 + 临时参数化用例），`mvn -o -B -pl tradepulse-bootstrap -Dtest=TradeTaskDiagnosisServiceTest#erroredBarMatrixDoesNotMisreportErroredBar test` | 72 组合运行，Failures 3：其中 2 个是「事实到 T、真实结果报错、策略 ACTIVE、`last_error` 空」（`error_count` 0 或 3），另 1 个是「`error_count=0` 且 `last_error` 非空」，同样误称「行情正常 … 已评估」；其余 69 组合如实。与新假设一致，按行为表实现并把该额外组合一并纳入矩阵 | PASS（复现并定位） | `evidence/r16-0-minimal-localization-check.txt` |
| R16-1 行为表第 1 行：无事实 / 落后于 T / 结果未知 | `TradeTaskDiagnosisServiceTest.erroredBarMatrixFollowsEvaluationResult`（事实 NONE / LAG 全组合）、`existingEvaluationRowWithUnknownResultUsesPendingTransition`、既有第 15 轮 4 个事实用例；真实链路 R15-1、R14-1 的恢复过渡期 | SIGNAL INFO 精确为「最新 K 线 T 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单」，hint 与 at 精确，不含「行情正常 / 已评估 / 无触发」；真实链路见下方回归行 | PASS | `evidence/r16-1-main-java-focused-rerun.txt` |
| R16-1 行为表第 2 行：到 T 且最近一次评估成功 | 同上矩阵（结果 SUCCESS、事实 AT_T 全组合）；真实链路 R14-1 K1、R15-1 K1 | 「行情正常：最新 K 线 T 已评估，未触发信号（无触发）」，整体 HEALTHY，与第 15 轮一致 | PASS | `evidence/r16-1-main-java-focused-rerun.txt`、`evidence/r16-1-regress-r14-1.txt`、`evidence/r16-1-regress-r15-1.txt` |
| R16-1 行为表第 3 行：到 T 且报错、未做恢复动作 | `activeStrategyWithErrorStillReportsErroredBarUntilNextSuccessfulEvaluation`（入口 (e)）、矩阵（结果 ERROR、事实 AT_T、`error_count>0` 且 `last_error` 非空）；真实链路 R16-1 K1–K4、R14-1 K3–K6、R16-2 路径 A K1 / B K4 / C K7 | 「最新 K 线 T 已处理：策略报错，未产生信号」+ `STRATEGY_ERROR WARN`，不含「无触发」；真实链路 R16-1 K1–K4 每根写入评估事实 `lastResult=ERROR`、`error_count` 1→4、零信号 / 订单 | PASS | `evidence/r16-1-main-java-focused-rerun.txt`、`evidence/r16-1-error-resume-probe.txt`、`evidence/r16-1-regress-r14-1.txt`、`evidence/r16-2-indicator-ref-with-delete.txt` |
| R16-1 行为表第 4 行：到 T 且报错、报错状态已被恢复动作清除（F-15 关闭条件） | 单测入口 (a)(b)(c) 与矩阵（结果 ERROR、事实 AT_T、`last_error` 空）；接口 `r16a_*`（正式 `resume`，ERROR→ACTIVE、`error_count=0`）、`r16b_*`（正式 `POST /versions`，ACTIVE、`error_count=3` 保留、`last_error` 清空）；真实链路 R16-1 恢复段 | SIGNAL INFO 精确为「最新 K 线 T 在策略报错时处理，未产生信号；策略已恢复运行，等待下一根 K 线收盘后才会重新评估，这根 K 线不会补单」，hint「无需重复恢复策略；旧 K 线不会补开订单」，at 为 T；全部 message 不含「行情正常」「已评估」「无触发」「策略未在运行」，无 `STRATEGY_ERROR`，`STRATEGY OK「策略运行中」`，整体 HEALTHY；订单 0 | PASS | `evidence/r16-1-main-java-focused-rerun.txt`、`evidence/r16-1-error-resume-probe.txt` |
| R16-1 入口 (a)：`resume`（ERROR→ACTIVE）发生在报错当根 K 线同一周期（另需真实链路） | 真实链路 `bash evidence/r16-1-error-resume-probe.sh run`（B0=2026-12-18T11:45:00Z；隔离栈、正式 API、签名行情、真实 runner、PAPER） | K5 收盘后策略 `status=ERROR`、`error_count=5`，诊断 BLOCKED、`STRATEGY BLOCK「策略状态为 ERROR…」`、`SIGNAL WARN「策略未在运行（状态 ERROR）…」`；12:10:03Z（K5 收盘后 3.8 秒、K6 收盘前 296.2 秒）改回指标原名并 `resume`（200，ACTIVE / 0 / null）；12:10:04Z 诊断整体 HEALTHY、`STRATEGY OK「策略运行中」`、无 `STRATEGY_ERROR`、SIGNAL 新文案与 hint 逐字一致、at=2026-12-18T12:05:00Z、全部 message 无禁用词，signals / plans / orders / fills 均 0，cash 10000 | PASS | `evidence/r16-1-error-resume-probe.txt`（102 PASS / 0 FAIL，RESULT PASS，WRAPPER_EXIT=0）、`evidence/r16-1-error-resume-probe-20261218T114107Z.json` |
| R16-1 入口 (b)(c)：`addVersion`（转译成功）时策略 ACTIVE 且 `error_count>0` / 策略 ERROR | `addVersionWhileActiveWithErrorsClearedLastErrorExplainsRecoveredEvaluation`（ACTIVE、`error_count=3`、`last_error` 空）、`addVersionFromErrorToActiveExplainsRecoveredEvaluation`（转 ACTIVE、清零）、矩阵对应组合；接口 `r16b_*` 走真实 `POST /api/v1/strategies/{publicId}/versions`，断言响应 ACTIVE、`errorCount=3`、`lastError` 空，库内一致，随后诊断新文案 | 新文案、hint、at、整体 HEALTHY、无 `STRATEGY_ERROR`、无禁用词 | PASS | `evidence/r16-1-main-java-focused-rerun.txt` |
| R16-1 入口 (d)：报错当根之后又有 K 线在 ERROR / PAUSED 期间收盘，再恢复 | `resumedAfterLaterBarClosedDuringErrorKeepsPendingTransitionWording`（事实落后、结果 ERROR）；真实链路 R15-1（K2 在 PAUSED 期间收盘）与 R14-1（K8 在 ERROR 期间收盘） | 第 15 轮过渡期文案保持，不含「策略报错时处理 / 已评估 / 无触发」；真实链路恢复后立即诊断为过渡期文案、STRATEGY OK、HEALTHY、订单不变 | PASS | `evidence/r16-1-main-java-focused-rerun.txt`、`evidence/r16-1-regress-r15-1.txt`（62 / 0）、`evidence/r16-1-regress-r14-1.txt`（128 / 0） |
| R16-1 入口 (e)：指标修好但未做恢复动作 | `activeStrategyWithErrorStillReportsErroredBarUntilNextSuccessfulEvaluation`；真实链路 R16-2 路径 C（指标删除后策略 ACTIVE、`error_count=1`） | 下一根成功评估前仍「已处理：策略报错，未产生信号」+ `STRATEGY_ERROR WARN`，不含「无触发」 | PASS | `evidence/r16-1-main-java-focused-rerun.txt`、`evidence/r16-2-indicator-ref-with-delete.txt` |
| R16-1：恢复后下一根新鲜 K 线被真实评估 | 真实链路 R16-1 K6（12:10Z 开盘、12:15:00Z 收盘，close 120） | 恰好 1 条 BUY 信号（barTime=K6），signals=plans=orders=fills=1，1 张 FILLED；评估事实前进到 K6 且 `lastResult=SUCCESS`；策略 ACTIVE / 0 / 空；诊断 SIGNAL INFO「最新 K 线 … 已触发信号（BUY）」、HEALTHY、无 `STRATEGY_ERROR`；再等 30 秒仍 1；名义 71.42857080、费用 0、杠杆 2、cash 9964.2857146、保证金 35.7142854、资金桶统计一致；finally 关闭交易 | PASS | `evidence/r16-1-error-resume-probe.txt`、`evidence/r16-1-main-db-final-state.txt` |
| R16-2：R13-2 路径 C（删除指标并同名重建） | `bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref.sh run --with-delete`（B0=2026-12-18T11:45:00Z） | 81 PASS / 0 FAIL，RESULT PASS。路径 A（改名）：K1 报错、零活动、`STRATEGY_ERROR WARN` 与「已处理：策略报错」，恢复原名后 K2 成交 1 张；路径 B（源码非法）：K4 `last_error` 含「状态为 ERROR」、`error_count=1`，恢复后 K5 复位、K6 再成交 1 张；路径 C：`DELETE` 指标 204，K7 收盘 `last_error` 含「不存在（已删除或已改名）」与「收盘事件」、无新信号 / 订单、诊断同报错口径，同名重建 201 且 publicId 为新的，K8 复位（`error_count` 回 0），K9 恰好 1 张新 FILLED（signals / plans / orders / fills=3），账务核对一致，finally 关闭。未发现缺陷，无源码修复 | PASS | `evidence/r16-2-indicator-ref-with-delete.txt`、`iterations/013/evidence/r13-2-indicator-ref-20261218T114107Z.json` |
| 第 14、15 轮已通过行为不回归 | R15-1 与 R14-1 探测原样重跑；Java 聚焦三类；Python 聚焦与全量 | R15-1：K1 正常评估、PAUSED 期间事实不前进且非 ACTIVE 文案保持、resume 后过渡期文案精确、K3 成交 1 张 FILLED、事实前进（62 / 0）。R14-1：K1 正常、暂停期间不评估、K3–K7 报错至 ERROR、K8 期间非 ACTIVE 文案保持、恢复后过渡期文案、K9 成交 1 张（128 / 0）。Java 154 个全过；Python 99 passed / 2 skipped、830 passed / 20 skipped | PASS | `evidence/r16-1-regress-r15-1.txt`、`evidence/r16-1-regress-r14-1.txt`、`evidence/r16-1-main-java-focused-rerun.txt`、`evidence/r16-1-main-python-focused-rerun.txt`、`evidence/r16-1-main-python-full-rerun.txt` |
| 事实写入约束 | `test_strategy_runner_evaluation_fact.py`、`test_strategy_runner_indicator_ctx.py`；隔离库真实表逐步验证；真实链路评估事实 | 成功记 `SUCCESS`、报错记 `ERROR`、非 ACTIVE 不写、同一根重放取最近结果、乱序旧 K 线不回写、best-effort 回滚不影响信号、SQL 参数与 commit、非法结果拒绝；隔离库四步（新 K 线写 ERROR → 旧 K 线不回写 → 同根重放改 SUCCESS → 更新 K 线前进并写 ERROR）全符合；真实链路 K1–K5 事实 `ERROR`、K6 `SUCCESS`，PAUSED / ERROR 期间事实不前进 | PASS | `evidence/r16-1-main-python-focused-rerun.txt`、`evidence/r16-1-main-db-result-semantics.txt`、探测输出 |
| 诊断只读、不改评估 / 信号 / 开仓 / 资金路径 | 代码审阅与提交差异（`git show --stat b8dedbf`） | 改动共 11 个文件；诊断方法仍 `@Transactional(readOnly = true)`，只读实体新增一列；Python 只改事实写入与其测试，未改信号 / 错误计数 / 区域 / 事务 / 返回值；`apps/web`、`scripts/e2e` 无改动；外部文件零改动；不补开陈旧订单（恢复后订单 0，K6 / K9 成交来自新鲜 K 线） | PASS | `evidence/r16-1-main-diffstat.txt`、`evidence/r16-1-main-post-commit.txt` |
| 迁移、角色授权与隔离栈部署 | `evidence/r16-1-main-stack-deploy.txt`、`evidence/r16-1-main-stack-redeploy.txt`、`evidence/r16-1-main-db-final-state.txt` | 仓库外副本构建 jar（sha256 `6248236b…`，66,663,734 bytes，排除外部 V63、包含 V64 与 V65）；隔离 Java 启动后 Flyway 成功应用 `65 - strategy evaluation result`、Hibernate validate 通过、health 200；`last_result varchar(16) NOT NULL DEFAULT 'UNKNOWN'` 与 CHECK 约束存在；`runtime_sandbox` 对 `strategy_evaluations` SELECT / INSERT / UPDATE 均 true；隔离 runner 重启并就绪；外部进程未触碰 | PASS | 同左 |
| 文档同步 | `git diff 2f9b5cc b8dedbf -- docs/superpowers/...` | 设计文档与 API 文档运行诊断段落均追加第 16 轮补充（V65、写入结果语义、四行行为表与精确文案 / hint / at、其余检查不变），并修订第 15 轮补充中「`on_bar` 报错后同样写入」与「事实到位即已评估」的表述；与实现 / 测试 / 真实响应逐字一致 | PASS | `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md`、`docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` |
| 变异检查（仅一次性副本） | `/root/.cache/pir-acceptance/r16/mutcopy`，`mvn -o -B -pl tradepulse-bootstrap -Dtest=TradeTaskDiagnosisServiceTest,TradeDiagnosisRuntimeStateApiTest test` | SIGNAL 分支退回第 15 轮口径（事实到位即「已评估 / 无触发」）→ `Tests run: 118, Failures: 14`（接口 13 中 2、服务 105 中 12：矩阵 8 例 + 入口 (a)(b)(c) 与 `UNKNOWN`），判定 DETECTED；第 15 轮既有用例保持通过；工作区源码未被副本改动 | PASS | `evidence/r16-1-main-mutation-check.txt` |

补充受影响项的复验结果和外部阻塞的恢复条件：无外部阻塞。未运行完整 `mvn test`（提示词要求聚焦三个类，共 154 个已验证，同轮恢复后由主会话复跑一遍结果相同）；未执行页面 / 浏览器回放（无 Web 源码改动，诊断沿用通用 `TradeDetail` 渲染）；LIVE 路径未运行（约束要求 LIVE 关闭，探测为 PAPER）；第 12 轮及更早的旧探测未重跑（不在本轮派工内）。本轮真实探测对象归属见 `evidence/r16-1-main-db-final-state.txt`：四条完成的探测各自独立新建用户（id 126–129）、账户、指标、策略（内部 id 298–301）与交易，finally 均已关闭，策略 ACTIVE、`error_count=0`，评估事实均为 `SUCCESS`；订单数 1 / 1 / 1 / 3 张 FILLED。隔离栈保持运行供评审者复用。

## 阶段进度

本轮交付优先级 P0，步骤 4：缺陷修复 1 项（R16-1），计划内补验 1 项（R16-2），原计划新增 0 项。R16-1 计数单位为行为表 4 行 + 入口 (a)–(e)，本轮通过 9 / 9；R16-2 计数单位为「收盘报错」「同名重建后新鲜成交」两段，通过 2 / 2。首次实测通过的时间（UTC，2026-12-18）：

- 09:54:35Z 首次接手、拉取与核验；09:56–09:57Z 最小定位检查（72 组合，3 个失实组合）。
- 09:58–10:03Z 实现（迁移、实体、runner、诊断、测试、文档）；10:05–10:06Z 变异检查 DETECTED。
- 10:07:47Z 构建部署 jar，10:08Z 部署隔离栈（Flyway V65、角色、runner）。
- 10:09:48Z 真实链路第一次启动；10:49:32Z 重新部署后 10:50:10Z 第二次启动；10:50–10:54Z Python 聚焦 / 全量、真实库 upsert 语义、Java 聚焦 154 / 154 通过。这两次真实链路都在首个等待期内中断，没有产出可用的链路证据。
- 11:40:35Z 隔离栈改以 systemd 瞬态单元重启，11:41:06Z 第三次启动：R15-1 于 12:00:35Z 通过（62 / 0），R16-1 于 12:15:34Z 通过（102 / 0），R16-2 于 12:30:04Z 通过（81 / 0），R14-1 于 12:30:35Z 通过（128 / 0）。
- 12:04:48Z 同轮恢复：拉取已是最新，核对全部差异与遗留进程；12:32:59–12:36:14Z 主会话复跑 Java 聚焦 154 / 154、Python 聚焦 99 passed / 2 skipped、全量 830 passed / 20 skipped；12:36:49Z 提交并推送源码 `b8dedbf`。

这是运行诊断 SIGNAL 判定连续第三轮返修（第 14 轮 F-13、第 15 轮 F-14、本轮 F-15）。本轮按派工改变了方法：先用一次性副本的 72 组合矩阵在旧代码上定位全部失实组合，再让事实携带结果、让判定只依赖事实，并用矩阵与入口 (a)–(e) 把「恢复动作清空状态后」的组合一次枚举完。同级待办与恢复条件：无阻塞。AC-4 整项仍缺多订阅多桶反向隔离（D3 授权范围待产品对齐）；AC-5 至 AC-7 未到派工条件。本轮从首次接手到送审约 3 小时，其中 10:09:48Z 到 11:41:06Z 约 90 分钟被两次真实链路中断与会话重启占用（其间完成了 Java / Python 与真实库语义验证，但没有产出可用的链路证据）。

## 相对于提示词的偏离

1. **同轮分三段会话完成，且没有中途检查点。** 前两段会话在真实链路探测期间结束，未写 PARTIAL 报告，`state.yaml` 停在 `IMPLEMENTING / IMPLEMENTING`。第三段（12:04:48Z 起）按同轮恢复处理：重新拉取，确认 11 个源码文件自 10:02:50Z 起字节未变、部署 jar 构建于其后，逐项对照提示词核对差异，并亲自复跑 Java / Python 验证后才沿用前两段留下的证据。
2. **真实链路探测启动了三次。** 前两次（10:09:48Z、10:50:10Z）的输出都止于首个等待行，没有任何 FAIL 或 ERROR 行，进程也未存活到下一段会话；推测是随当时的会话段结束被带走，确切原因无法复核。第三次改用脱离会话的方式启动后全部跑完，报告只采用第三次的输出，前两次的残留输出保留在 `evidence/r16-1-regress-r14-1-interrupted-1010Z.txt`、`-interrupted-1050Z.txt`、`evidence/r16-1-regress-r15-1-interrupted-1010Z.txt`、`-interrupted-1050Z.txt`、`evidence/r16-1-error-resume-probe-attempt-1.txt`、`-attempt-2.txt` 与 `iterations/013/evidence/r13-2-indicator-ref-attempt-5.txt`、`-attempt-6.txt`。
3. **隔离栈改以 systemd 瞬态单元运行**（`r16-java.service` / `r16-runner.service`），与此前各轮的裸进程方式不同，目的是不再随会话结束被带走；如需停止用 `systemctl stop r16-java.service r16-runner.service`。
4. **R16-2 的输出位置。** 派工命令原样执行，脚本默认输出覆盖了第 13 轮已跟踪的 `iterations/013/evidence/r13-2-indicator-ref.txt`；运行结束后另存本轮输出到 `evidence/r16-2-indicator-ref-with-delete.txt`，并用 `git checkout --` 把该文件恢复为原字节。复跑产生的 JSON 快照与脚本轮转文件留在脚本默认位置（见「工作区与基线」），历史目录内既有文件一个字节未动。
5. **最小定位检查的用例改名。** 一次性副本里的 `erroredBarMatrixDoesNotMisreportErroredBar` 留作回归时改名为 `erroredBarMatrixFollowsEvaluationResult`，并把断言从「不得含行情正常」补齐为逐字文案、hint、at 与整体状态。
6. **中断探测遗留对象未清理。** 两次中断的探测没走到 finally，隔离库留下 8 个用户（id 118–125）的 8 笔仍处于开启状态的纸面交易，策略 ACTIVE、无评估事实、零活动，其标的只有预热 K 线、没有后续行情；清单见 `evidence/r16-1-main-db-final-state.txt`。这些对象不参与任何断言，本轮未改动。
7. **未运行的入口 / 检查（如实记录）**：未运行完整 `mvn test`；未执行页面 / 浏览器回放；LIVE 路径未运行；第 12 轮及更早的旧探测未重跑；外部 `chart_compute.py` 等外部文件未触碰。

## 未解决问题与风险

1. **升级顺序：先由 Java 启动时应用 V65，再升级 runner。** 新 runner 写事实时带 `last_result` 列。若只升级 runner 而未应用 V65，事实写入会失败并被 best-effort 捕获（runner 日志告警），诊断退回过渡期文案，不会误称已评估；若先升级 Java 而未升级 runner，旧 runner 写入的行结果为 `UNKNOWN`，诊断同样显示过渡期文案。两者都升级后恢复正常。
2. **既有行结果为 `UNKNOWN`。** V65 上线后到下一根 K 线被评估前，既有策略的评估事实结果未知，诊断显示过渡期文案而不是「已评估」；这是保守且不误导的口径，最长一个周期后自然恢复。本轮未回填历史结果（无可靠历史依据）。
3. **「`error_count=0` 且 `last_error` 非空」组合。** 现有写入路径（成功清零、`resume` 清空、`addVersion` 只在 ERROR 时清零）不会产生该状态；若出现，事实为报错时显示恢复文案，仍如实说明该 K 线报错、未产生信号。
4. **同一根 K 线重放会改写结果。** 重放成功则结果变为 `SUCCESS`（设计约定「同一根以最近一次结果为准」）；是否补单仍由既有信号计划新鲜度规则决定，本轮未改。
5. **中断探测遗留的 8 笔开启状态纸面交易**留在隔离库（见偏离 6），不影响本轮证据；评审者如需可在隔离库自行关闭。
6. **D3 多订阅多桶反向授权、其他 AC-4 未覆盖异常原因、AC-5 至 AC-7 仍按既定派工留待后续；`open_questions` 中 `chart_compute.py` 外部同步处置未变。**
7. 隔离栈保持运行（第 16 轮 jar + 新 runner，systemd 瞬态单元）供评审复用；外部进程 / 文件与 `/root/workspace/projects/trade-pulse-deploy` 未触碰。

## 建议评审重点

- 行为表四行与代码、单测矩阵、接口用例、两份文档、真实响应是否逐字一致；判定是否只依赖（策略是否运行、事实时间、事实结果、T 上是否有信号），有无仍借 `error_count` / `last_error` 推断 T 结果的路径。
- 最小定位检查找到的 3 个失实组合（含额外的「`error_count=0` 且 `last_error` 非空」）是否全部被矩阵回归覆盖；变异检查 14 个失败是否足以证明新用例能捕获回退。
- V65 只新增、upsert 的 `last_result` 覆盖条件、best-effort 回滚是否影响主路径；隔离库四步语义验证与真实链路事实（K1–K5 `ERROR`、K6 `SUCCESS`）。
- 真实链路 102 条输出：K5 后 ERROR、同周期修复并 `resume` 后的新文案 / hint / at / HEALTHY / 无 `STRATEGY_ERROR` / 订单 0，K6 新鲜成交且事实为 `SUCCESS`。
- R16-2 的 81 条输出与路径 C「删除 → 报错 → 同名重建 → 新鲜成交」；第 13 轮证据原件是否恢复为原字节。
- 部署与升级顺序（先 V65 后 runner）；`state.yaml` 指针与源码提交 / 证据摘要是否一致；两次中断探测的遗留对象是否需要处置。

## 提交与推送

- 仓库 `/root/workspace/projects/trade-pulse`，分支 `features/261213-trend-smc-full-chain`，远端 `origin`。
- 源码提交 `b8dedbf1f92b709780b2c3159d10f4484a6e656a`：`fix(trade): 评估事实记录最近结果,恢复动作后报错 K 线诊断不再称已评估无触发(PIR 2026-12-13-001 r16 实施)`。只含本轮授权路径内 11 个源码 / 测试 / 文档文件；`pir/` 批次文档不混入。
- 推送命令 `git push origin features/261213-trend-smc-full-chain`（快进 `2f9b5cce71bcd7a8d4b89223be669b4ca84b836c..b8dedbf1f92b709780b2c3159d10f4484a6e656a`，未使用 `--force`）。
- 核对：`git rev-parse HEAD` = `b8dedbf1f92b709780b2c3159d10f4484a6e656a`；`git status --short` 只剩 `pir/` 下批次文档；`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` = `b8dedbf1f92b709780b2c3159d10f4484a6e656a`（`evidence/r16-1-main-post-commit.txt`）。
- 批次文档提交（本报告、`state.yaml`、`iterations/016/evidence/` 及本轮落在历史目录的新文件）在其后单独提交并推送，提交号无法写进它自己包含的本报告。
