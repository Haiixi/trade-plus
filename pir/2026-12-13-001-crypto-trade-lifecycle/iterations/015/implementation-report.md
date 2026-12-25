# 实施报告

## 状态
COMPLETED

## 摘要

第 15 轮是 F-14 的缺陷修复（R15-1 → R14-1 / AC-4，交付优先级 P0，步骤 4 修复 1 项，计划新增 0 项）。要关闭的现象是：策略（ERROR 或 PAUSED）经 `resume` 恢复 ACTIVE 后、下一根 K 线收盘前，运行诊断仍把在策略未运行期间收盘、实际上没有被该策略评估的最新 K 线显示为 `SIGNAL INFO「行情正常：最新 K 线 … 已评估，未触发信号（无触发）」`，整体 HEALTHY；根因是 `TradeTaskDiagnosisService` 只依据「策略 ACTIVE、error_count=0、runner 进度游标已追平（进度行按标的不按策略记录）」判断已评估，没有任何按策略的评估事实。

- **修复（新增按策略评估事实，runner 写入、诊断只读）**：新增迁移 `V64__strategy_evaluations.sql` 与表 `strategy_evaluations(strategy_id, instrument_id, interval, last_bar_open_time, last_evaluated_at)`（主键 `(strategy_id, instrument_id, interval)`，`strategy_id` 外键 `ON DELETE CASCADE`），以及 Java 实体/复合键/仓库 `StrategyEvaluation`、`StrategyEvaluationId`、`StrategyEvaluationRepository`。Python runner 在 `handle_candle` 中对每个 ACTIVE 策略每次真正处理 K 线后（`on_bar` 成功含 FLAT，或 `on_bar` 报错）按 `(strategy, instrument, interval)` 以 `GREATEST` 单调 upsert `last_bar_open_time` / `last_evaluated_at`；非 ACTIVE 期间 `fetch_active_strategies` 不含该策略，不写事实；事实写入为 best-effort（异常只告警并 rollback，不影响评估/信号/错误计数/资金主路径）。`create_runtime_sandbox_role.sql` 增补 `strategy_evaluations` 的 `SELECT, INSERT, UPDATE` 授权。诊断服务保持 `@Transactional(readOnly = true)`，在 `runnerInPlace && !runnerSkippedStale` 分支保持既有三路：`strategyErrored`（ACTIVE 且 error_count>0）仍为「已处理：策略报错，未产生信号」；评估事实 `last_bar_open_time >= 最新已收盘 K 线 openTime` 时仍为「行情正常：最新 K 线 … 已评估，未触发信号（无触发）」；事实缺失或落后时新增 `SIGNAL INFO`「最新 K 线 `<openTime>` 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单」（hint「等待下一根 K 线收盘后自动评估；无需重复恢复策略，旧 K 线不会补开订单」，at 为 `openTime`），与 `STRATEGY OK「策略运行中」` 自洽、不误报「策略未在运行」、不引导重复恢复，整体保持 HEALTHY。其余分支（非 ACTIVE、RUNNER、CANDLE、STALE_SIGNAL、STRATEGY_ERROR、LAST_REJECTION、TODAY_ORDERS 等）与文案不变；不改评估、信号生成、开仓校验、资金路径，不补开陈旧订单；文档 `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` 与 `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` 的运行诊断段落同步追加第 15 轮补充，并修订段首「不新增表」旧措辞。
- **验证**：Java 聚焦 74 个用例全部通过（`TradeTaskDiagnosisServiceTest` 27 = 既有 23 + 新增 4；`TradeDiagnosisRuntimeStateApiTest` 11 = 既有 10 + 新增 1 个真实表 + 正式 pause/resume API 用例；`TradeTaskApiTest` 36）；Python 聚焦 96 passed / 2 skipped（含新增 7 个评估事实确定性用例），全量 827 passed / 20 skipped；一次性副本变异 m1（缺失事实退回旧口径）被 2 个新用例检出（DETECTED）。隔离栈重启 Java 应用迁移 V64 并重跑角色授权（`runtime_sandbox` 对 `strategy_evaluations` 三项权限均 true），重启 runner 加载新代码；3 根 5m K 线真实链路探测 62/62 PASS（K1 真实 runner 写入事实且诊断「已评估 / 无触发」；PAUSED 期间进度前进但事实不前进且非 ACTIVE 文案保持；resume 后立即诊断 SIGNAL INFO 精确为过渡期新文案、hint 精确、at=K2、无「已评估 / 无触发 / 策略未在运行」；K3 新 K 线真实评估并成交 1 张 FILLED，signals=plans=orders=fills=1，无 K2 陈旧单，事实前进到 K3，账务核对一致）。源码已提交并推送（`3b439d84d002257c50f2cca3aa6f9686d2b6bfb6`）。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`。
- 本地任务根目录：`/root/workspace/projects/trade-pulse`。
- 提示词基线版本：原始基线 `be198625602b82572dfd27949afd4f08a233f338`；本轮代码基线为第 14 轮送审源码提交 `7f81c12153eb58414798fcb06046b0f86e738341`（其上 `b11cdf0afe067b7e155f5f3a55cceadf768ab3b1` 为第 14 轮批次文档提交）。
- 开工前拉取：接手时本地 `HEAD=b11cdf0afe067b7e155f5f3a55cceadf768ab3b1`、`origin` 同名分支为 `378e1196c9dbd7d5c59f0c4cabfc915b0e132011`；`git fetch origin features/261213-trend-smc-full-chain && git merge --ff-only FETCH_HEAD` 快进到 `378e119`。新增提交仅含 A 第 14 轮评审交付（`iterations/014/review-report.md`、`iterations/014/evidence/review-014-*.txt`、`iterations/015/repair-prompt.md`、`state.yaml`），无源码变化，故代码基线保持 `7f81c12`。接手核验见 `evidence/r15-0-main-takeover.txt`。
- 当前版本：`3b439d84d002257c50f2cca3aa6f9686d2b6bfb6`（本轮 16 个源码 / 测试 / 文档文件）。已推送：`git push origin features/261213-trend-smc-full-chain` 为快进 `378e119..3b439d8`，`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` = `3b439d84d002257c50f2cca3aa6f9686d2b6bfb6`，见 `evidence/r15-1-main-post-commit.txt`。本报告、`state.yaml` 与 `iterations/015/evidence/` 全部证据在其上的批次文档提交里入库：提交无法包含自己的提交号，所以 `workspace.current_revision` 指向源码提交 `3b439d84d002257c50f2cca3aa6f9686d2b6bfb6`；送审时工作区没有未提交的源码文件，`current_dirty_files` 为空。
- 已有未提交文件：接手时工作区 clean（只有外部基线的 `gui-test-screenshots*/` 目录在 `baseline_dirty_files` 记录中、不属本任务）；本轮仅新增 `iterations/015/evidence/`。
- 本任务负责的修改文件：16 个代码 / 测试 / 文档文件（11 个修改 + 5 个新增），以及 `iterations/015/evidence/` 目录、`iterations/015/implementation-report.md` 与 `state.yaml`。`apps/web/`、`scripts/e2e/` 本轮无改动；`runtime/python/` 仅改 `strategy_runner/db.py`、`engine.py` 与 4 个测试文件；未触碰外部 `chart_compute.py`、`import_binance_swap_data.py`、`import_cn_stock_data.py`、`V63__drop_redundant_lookup_indexes.sql`、仓库 target jar、线上服务与 `/root/workspace/projects/trade-pulse-deploy`。
- 生成的 PIR 文档：`iterations/015/implementation-report.md`（本文件）、`iterations/015/evidence/`（文件清单与 SHA-256 见 `evidence/r15-1-main-evidence-digests.txt`）；`iterations/015/repair-prompt.md` 由 A 生成，未改。

## 修改文件

表中 SHA-256 为送审时文件内容的字节摘要（与源码提交 `3b439d8` 内内容一致；由 `evidence/r15-1-main-diffstat.txt` 与 `evidence/r15-1-main-post-commit.txt` 核对）。

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `tradepulse-bootstrap/src/main/resources/db/migration/V64__strategy_evaluations.sql` | B（Java/DB 实施者）：新增迁移，建 `strategy_evaluations` 表（主键 `(strategy_id, instrument_id, interval)`，`strategy_id` 级联外键，`last_bar_open_time` / `last_evaluated_at`）及中文 COMMENT；仅新增，未改既有迁移 | `f0e39525408713427a5b780a2a9c1d366d904331ceb2ebf80241122bc179b4cb` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/domain/StrategyEvaluation.java` | B：新增只读事实实体（`@EmbeddedId StrategyEvaluationId`，`Instant lastBarOpenTime/lastEvaluatedAt`） | `21970a59a04730ea7afbe9d4adc39486db83300704159ed82d3f23bfca3d6bc9` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/domain/StrategyEvaluationId.java` | B：新增 `@Embeddable` Serializable 复合键（strategyId / instrumentId / interval，Lombok equals/hashCode） | `716d4ae229a24080ea68cb5447aef376edc4fc5830884e46b1a8019a6f133322` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/repo/StrategyEvaluationRepository.java` | B：新增 Spring Data 仓库（`JpaRepository<StrategyEvaluation, StrategyEvaluationId>`） | `4f8048c93a27f34f01db52f5f34fe86ca09369a91ab2865cb7fca97365c1766c` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java` | B：注入 `StrategyEvaluationRepository`；读取按策略评估事实并计算 `strategyEvaluatedLatestBar = fact != null && lastBarOpenTime != null && openTime != null && !lastBarOpenTime.isBefore(openTime)`；`runnerInPlace && !runnerSkippedStale` 分支拆三路（策略报错原口径 / 事实到位原「已评估」/ 事实缺失或落后新过渡期 INFO 文案+hint+at）；保持只读与其他分支不变 | `9334a4d729c4f908bee967169e58e0549f7d046affbff0d5c8e7f86635f8a603` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/service/TradeTaskDiagnosisServiceTest.java` | B：注入 mock 仓库并更新构造；`stubBase` 默认事实为空、`stubRunnerCursor` 默认按进度 stub 对齐完整 `openTime` 的事实（保留既有 23 个用例语义并修复纳秒/秒截断比较）；新增 4 个确定性用例（事实缺失、事实落后、事实到位、事实到位+已触发信号），共 27 个 | `4912e2c45f1f3449005ea2aeb859e5ebfc7640dba2bb32f3ba27691dabf8970c` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradeDiagnosisRuntimeStateApiTest.java` | B：`saveCursor` 同步写入 `strategy_evaluations`（`INSERT … ON CONFLICT … GREATEST`），新增 `saveCursorWithoutEvaluation` / `saveEvaluation` / `seedStrategyVersion`；新增 `r15a_resumedStrategyBeforeNextBarExplainsPendingEvaluationUntilFactArrives`（正式 pause/resume API + 真实表：无事实 → 过渡期文案；写入事实 → 正常「已评估」），共 11 个；既有 10 个保留通过 | `1125b6471c25d85553580e8f82319d2754feef1866d072bc6a3149ea3dc5f5ca` |
| `runtime/python/tradepulse_runtime/strategy_runner/db.py` | B（Python 实施者）：新增 `record_strategy_evaluation`，单条 `INSERT INTO strategy_evaluations … ON CONFLICT … DO UPDATE`，`last_bar_open_time = GREATEST(...)`、`last_evaluated_at` 仅在前进时刷新，参数 `(int(strategy_id), instrument_id, interval, open_time)`，执行后 commit | `0b8f6d53554fd15388ee82d03031f5a005868190efbd07e1b724c3deba9f2c1e` |
| `runtime/python/tradepulse_runtime/strategy_runner/engine.py` | B：新增 `_record_evaluation` best-effort 包装（失败 warning + rollback，不影响主路径）；`handle_candle` 在 `on_bar` 成功（含 FLAT，`clear_error` 后）与报错（`bump_error` 后）分别写入该策略评估事实；非 ACTIVE 不在 `strategies` 列表，自然不写；未改评估/信号/错误计数/区域/事务/返回值 | `99ead98517f0730e938fd778b4adc885a69cd95e6a859a1e5098597bb2d6d1bf` |
| `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` | B：新增 `GRANT SELECT, INSERT, UPDATE ON TABLE strategy_evaluations TO runtime_sandbox;`（含注释；满足 ON CONFLICT 判定与最小写入授权） | `8735fc8db46e3b479c60f2e045f1bf304d9fe787d80590912898b584223dfd73` |
| `runtime/python/tests/test_strategy_runner_evaluation_fact.py` | B：新增 7 个确定性用例（ACTIVE 产生信号/FLAT/报错写入事实；非 ACTIVE 不写且返回 0；多策略隔离；写入失败 best-effort 告警+rollback 不影响信号；`db.record_strategy_evaluation` SQL/ON CONFLICT/GREATEST/参数/commit fake-conn 校验） | `ca5e6f7df665d6881be91169680636ff193fd3a6a68363610cdd2215b031f677` |
| `runtime/python/tests/test_strategy_runner_indicator_ctx.py` | B：`_Recorder` 增加 `evaluations` 记录；`_patch_db` monkeypatch `db.record_strategy_evaluation` 记录调用 | `55fec1e155db0cac9ffc2f5bdfbb8ab01f18ff0c0d501d35b98cee12c91207ed` |
| `runtime/python/tests/test_strategy_runner_tick_size.py` | B：自带 `_patch_db` 增加 `record_strategy_evaluation` no-op patch，避免 dummy conn 触发真实函数 | `f6cb649b10edce2c33757a73f04f72759b6f31076c52c58970e2bc77cd54d112` |
| `runtime/python/tests/test_strategy_runner_role_sql.py` | B：新增 `strategy_evaluations` 表级 SELECT/INSERT/UPDATE 授权回归断言 | `23f2f94906af12839ea7e95b11d9aed9a621464713e2d8b258e257535580ca94` |
| `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md` | B：运行诊断段落追加「（2026-12-18，第 15 轮补充）」（表结构、写入路径与单调语义、非 ACTIVE 不写、诊断三路判定与精确文案/hint/at、取代第 14 轮进度依据表述、诊断仍只读），并修订段首「不新增表」旧措辞 | `2afdf744f19e6df5fe355ae0595b661d7808d76c7e9a527571a8a105710696c4` |
| `docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` | B：诊断接口段落追加同款第 15 轮补充，并修订段首「不新增表」旧措辞 | `c28544d8258fdf13d5b58de9ee74dae1e45e0fd6f277bf3af922da8aaf3ee260` |
| `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/015/evidence/`（目录） | B（主会话与实施者）：接手核验、diff/受保护文件核对、Java/Python 聚焦与全量测试、变异检查、构建、部署、真实链路探测脚本与输出/JSON、隔离库终态、提交后核对等；逐文件 SHA-256 见 `r15-1-main-evidence-digests.txt` | 目录无单一摘要 |
| `pir/2026-12-13-001-crypto-trade-lifecycle/state.yaml` | B（主会话）：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`artifacts.implementation_report` 指向本轮报告、`workspace.current_revision: 3b439d84…`、`workspace.current_dirty_files: []`、`next_action` 指向独立 A | `227ac843a5a99a3dde73c2f27554e70e5a1fcb469d94d4c15cf06cc9566e10b7`（随本报告入库，位于源码提交之上） |

## 关键决策

- **新增按策略评估事实而不是复用进度行或策略时间戳。** runner 进度行 `execution_task_cursors(strategy_runner:<instrument>:<interval>)` 按标的记录、策略非 ACTIVE 时也照常推进；`strategies.updated_at` 会被 `bump_error` / `clear_error` 刷新，一个策略还可绑定多个订阅——都不能证明某策略评估过某根 K 线。因此新增最小事实表 `strategy_evaluations`（`strategy` × `instrument` × `interval` → 最近一次真正尝试评估的 K 线 `open_time`），策略删除级联清理；诊断只读查询，不写表。
- **事实写入覆盖「成功（含 FLAT）」与「报错处理」两种真实评估尝试，且非 ACTIVE 不写。** `handle_candle` 从 `fetch_active_strategies` 取 `ACTIVE` 策略，非 ACTIVE 在策略列表层面就不会进入循环，因此不会写事实；进入循环后 `on_bar` 返回（信号或 FLAT）与抛异常（`bump_error`）都说明该策略确实处理了这根 K 线，均写入事实。这样既保留既有 ACTIVE 且 `error_count>0` 的「已处理：策略报错，未产生信号」口径，也让「事实缺失/落后」如实对应「该策略没有评估这根 K 线」。写入失败仅 warning + rollback，作为诊断事实的 best-effort，不改变评估、信号、开仓校验、错误计数与资金主路径。
- **`GREATEST` 单调更新防止乱序重试把事实回退。** sweep 可重试迟到/落后的 K 线，runner 侧按 `(strategy, instrument, interval)` 以 `GREATEST` 前进，`last_evaluated_at` 仅当新 `open_time` 不早于旧值时刷新；同一策略在多个标的/周期的事实彼此独立。API 测试夹具的 `saveEvaluation` 使用相同 SQL 语义。
- **诊断只在既有 `runnerInPlace && !runnerSkippedStale` 分支内增加事实判定，且保留 `strategyErrored` 优先。** 事实到位（`last_bar_open_time >= 最新已收盘 K 线 openTime`）才给「行情正常：… 已评估，未触发信号（无触发）」；缺失或落后给 INFO「最新 K 线 … 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单」，hint 明确「无需重复恢复策略」避免诊断自身引导用户重复操作；level 用 INFO、整体 HEALTHY 与 STRATEGY OK「策略运行中」自洽。非 ACTIVE / RUNNER / CANDLE / STALE_SIGNAL / LAST_REJECTION / TODAY_ORDERS / STRATEGY_ERROR 等分支与文案保持第 14 轮口径；已触发信号分支优先于评估事实，保持有信号时正常显示「已触发信号（side）」。
- **既有测试保留且补齐夹具语义。** 服务单测既有 23 个与接口测试既有 10 个全部保留；夹具 `stubRunnerCursor` / `saveCursor` 默认同时写与该进度对应的评估事实（代表「进度到位且该 K 线被评估」的正常态），使既有测试聚焦的 CANDLE / RUNNER / STALE_SIGNAL / 策略非 ACTIVE 等断言不受新规则影响；新用例显式构造事实缺失/落后/到位/到位且有信号。服务单测修复中遇到测试 `Instant.now()` 带纳秒而进度只存 epoch 秒导致旧用例误判落后，`stubRunnerCursor` 在命中同一根 K 线时改用完整 `openTime` 作为事实时间，既有 23 个恢复全过。
- **文档同时修正旧口径冲突。** 两份文档第 13 轮段落开头原写「不新增表、不新增采集」，与新增 `strategy_evaluations` 冲突，改为「事实取自业务表与按策略评估事实表 `strategy_evaluations`（见第 15 轮补充）」，并在段末追加第 15 轮完整口径，明确取代第 14 轮「已评估结论只在策略 ACTIVE 时依据进度给出」的表述。
- **隔离栈部署按既有流程执行并被严格限定。** 部署 jar 在仓库外副本构建，按要求排除外部 `V63__drop_redundant_lookup_indexes.sql`、包含新 `V64`；只重启隔离 Java（新 pid 1847770，Flyway 应用 V64）并重跑 `create_runtime_sandbox_role.sql` 授 `strategy_evaluations` 的 SELECT/INSERT/UPDATE，随后重启隔离 runner（新 pid 1848165，加载新 Python 代码）；未触碰外部 Java 1551 与 `/root/workspace/projects/trade-pulse-deploy` runner 1560（部署前后 starttime 一致）。
- **真实链路探测采用 3 根 5m K 线的等价场景。** 提示词允许「复用第 14 轮脚本明确断言过渡期（约 45 分钟，5 根报错成 ERROR → 改名 → resume）或隔离库等价状态 + 正式诊断 API 读响应，任一等效证据」。本轮使用 3 根 5m 真实场景（约 23 分钟）：通过正式 API/签名行情/真实 runner 走 K1 ACTIVE 正常评估写事实、暂停 → K2 非 ACTIVE 不评估且事实不前进、正式 resume 后立即验证过渡期精确文案、K3 新鲜触发并成交 1 张 FILLED、事实前进到 K3 且无 K2 陈旧单；比静态写库更能证明真实 runner 写入路径与恢复过渡期的完整链路。ERROR 自动暂停场景沿用第 14 轮独立复跑证据，且本轮 Java 单测/接口测试覆盖 ERROR/PAUSED/DISABLED/策略不存在的文案与判定。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| F-14 修复前缺口复现（等效检查） | 第 14 轮 A 独立复跑证据；本轮在一次性副本把 `strategyEvaluatedLatestBar` 变异为「事实缺失时视为已评估」（旧口径），跑服务+接口聚焦 | A 第 14 轮已独立复现 resume 过渡期误称已评估（`review-014-r14-1-independent.txt` 136–141 行）；本轮变异 m1 被 2 个新用例检出（服务 `activeStrategyWithoutEvaluationFactExplainsPendingEvaluation`、接口 `r15a_...`），证明新用例可捕获原缺陷回归 | PASS（等效复现/检出） | `evidence/r15-1-main-mutation-check.txt`；第 14 轮评审证据未改 |
| R15-1 场景 1：策略 resume 后、下一根 K 线收盘前，最新 K 线为策略未运行期间收盘 | 隔离栈真实探测（`bash r15-1-evaluation-fact-probe.sh run`，B0=2026-12-18T08:15:00Z）；`TradeTaskDiagnosisServiceTest` 4 个新用例；`TradeDiagnosisRuntimeStateApiTest.r15a_*` | 真实链路：K1（08:15Z 收盘）被 ACTIVE runner 评估，`strategy_evaluations.lastBarOpenTime=2026-12-18T08:15:00Z`、`lastEvaluatedAt=08:20:02Z`，诊断 SIGNAL INFO「行情正常：最新 K 线 2026-12-18T08:15:00Z 已评估，未触发信号（无触发）」、HEALTHY；暂停后 PAUSED 诊断 BLOCKED、STRATEGY BLOCK PAUSED、SIGNAL WARN 含「策略未在运行」「状态 PAUSED」「未产生信号」且无「已评估 / 无触发」；K2（08:20Z 收盘，close 115 本应触发）策略 PAUSED 不评估，runner cursor 到 K2（`last_id=1797582000`）但评估事实仍为 K1，20 秒零新 signals/plans/orders/fills、cash 10000；正式 API resume（200 ACTIVE）后立即诊断整体 HEALTHY、STRATEGY OK「策略运行中」、CANDLE OK K2、SIGNAL level INFO，message 精确等于「最新 K 线 2026-12-18T08:20:00Z 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单」，hint 精确等于「等待下一根 K 线收盘后自动评估；无需重复恢复策略，旧 K 线不会补开订单」，at=K2 open，全部 checks message 不含「已评估」「无触发」「策略未在运行」，订单仍 0；单测事实缺失/落后两种情形均断言新文案且不含「已评估 / 无触发 / 策略未在运行」、STRATEGY OK、HEALTHY；接口用例经正式 pause→resume API + 真实表验证同一断言及事实补齐后恢复「已评估」 | PASS | `evidence/r15-1-evaluation-fact-probe.txt`、`r15-1-evaluation-fact-probe-20261218T080750Z.json`（62/62 PASS，RESULT PASS，WRAPPER_EXIT=0）；`r15-1-main-java-focused.txt` |
| R15-1 场景 2：恢复后下一根新鲜 K 线被真实评估（触发则成交） | 同上真实探测 K3；Java 服务用例 `activeStrategyWithEvaluationFactInPlaceReportsNoTrigger` / `...AndSignalReportsTriggered` | K3（08:25Z 收盘，close 120）在恢复后的下一根被真实评估：`strategy_evaluations.lastBarOpenTime=2026-12-18T08:25:00Z`、`lastEvaluatedAt=08:30:02Z`；恰好 1 条 BUY 信号（barTime K3，无 K2 信号）、signals=1 plans=1 orders=1 fills=1、1 张 FILLED；再等 30 秒仍为 1；诊断 SIGNAL INFO「最新 K 线 2026-12-18T08:25:00Z 已触发信号（BUY）」、STRATEGY OK、HEALTHY、无 STRATEGY_ERROR、无「策略未在运行」；账务：名义 71.42857080、费用 0、杠杆 2、cash 9964.2857146、持仓保证金 35.7142854、现金+保证金=10000、持仓数量=成交数量、资金桶统计归属一致；策略 ACTIVE、error_count=0、last_error 空；不补开 K2 陈旧订单 | PASS | 同上；`evidence/r15-1-main-db-final-state.txt` |
| R15-1 场景 3：同一判定不能只在 resume 分支打补丁，需按策略评估事实/等效可靠依据 | 代码审阅 + 新表单测 + API 真实表测试 + 真实探测 SQL | 诊断读取 `strategy_evaluations`（按 `task.strategyId + instrumentId + barInterval`），不依赖策略状态跳转或 `updated_at`/进度行；判定适用于策略恢复、指标/策略修改后重新激活、进程重启、新策略等任何「ACTIVE 且进度到位但无该策略评估事实」的入口；单测显式覆盖事实缺失、落后、到位、到位+信号；API 用例用真实表 + 正式 pause/resume 验证；runner 写入路径由 Python 7 个确定性用例与真实 runner 证明（成功含 FLAT/报错写入、非 ACTIVE 不写、多策略隔离、SQL 参数/单调/commit、失败 best-effort） | PASS | `evidence/r15-1-main-java-focused.txt`、`evidence/r15-1-main-python-focused.txt`、`evidence/r15-1-evaluation-fact-probe.txt` |
| 第 14 轮已通过行为与第 12/13 轮结论不回归 | 聚焦 74 个 Java 用例；真实探测 PAUSED 段落；Python 聚焦 96 passed / 2 skipped、全量 827 passed / 20 skipped | ERROR / PAUSED / DISABLED / 策略不存在的 `SIGNAL WARN` 与 `STRATEGY BLOCK`、`STRATEGY_ERROR WARN`、`RUNNER`（落后/缺失/已过窗口）、`STALE_SIGNAL`、`CANDLE WARN`、`LAST_REJECTION`、`TODAY_ORDERS` 等既有断言全部通过；真实探测 PAUSED 文案与零活动保持；`TradeTaskApiTest` 36 个通过；未改评估/信号/开仓/资金路径与既有 ACTIVE 口径；不补开陈旧订单 | PASS | `evidence/r15-1-main-java-focused.txt`、`r15-1-main-python-focused.txt`、`r15-1-main-python-full.txt`、`r15-1-evaluation-fact-probe.txt` |
| 诊断只读、不改引擎/调度/开仓/资金路径 | `git show --stat 3b439d8`、代码审阅 | 改动共 16 个文件；诊断方法仍 `@Transactional(readOnly = true)`，仅新增只读仓库查询，不写表；Python 只新增事实写入（best-effort）与测试，未改信号/错误计数/区域/事务/返回值；`apps/web`、`scripts/e2e` 无改动；外部 `chart_compute.py` 等零改动 | PASS | `evidence/r15-1-main-diffstat.txt`、`r15-1-main-post-commit.txt` |
| 迁移、角色授权与隔离栈部署 | `r15-1-main-build.txt`、`r15-1-main-stack-deploy.txt` | 仓库外副本构建 jar（sha256 `da7f91b7…`，66,662,493 bytes，排除外部 V63、包含 V64）；隔离 Java 重启后 Flyway 成功应用 `64 - strategy evaluations`、Hibernate validate 通过、health 200；`runtime_sandbox` 对 `strategy_evaluations` INSERT/SELECT/UPDATE 均 true；隔离 runner 重启并 LISTEN 就绪；外部 Java 1551 / deploy runner 1560 未触碰 | PASS | `evidence/r15-1-main-build.txt`、`r15-1-main-stack-deploy.txt` |
| 文档同步 | `git diff 378e119 3b439d8 -- docs/superpowers/...` | 设计文档与 API 文档运行诊断段落均追加第 15 轮补充（表结构、写入路径、单调、非 ACTIVE 不写、SIGNAL 三路判定与精确文案/hint/at、ACTIVE 报错口径保持、取代第 14 轮进度依据表述、诊断仍只读），并修订段首「不新增表」旧措辞；与实际实现/下发文案逐字一致 | PASS | `docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md`、`docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md` |
| 变异检查（仅一次性副本） | `/root/.cache/pir-acceptance/r15/mutcopy`，`r15-1-main-mutation-check.txt` | 变异 m1（缺失事实退回旧口径）→ `Tests run: 38, Failures: 2`，服务 `activeStrategyWithoutEvaluationFactExplainsPendingEvaluation` 与接口 `r15a_...` 均失败，判定 DETECTED；工作区源码 SHA-256 前后一致 | PASS | `evidence/r15-1-main-mutation-check.txt` |

补充受影响项的复验结果和外部阻塞的恢复条件：无外部阻塞。按提示词未重跑第 13 轮 R13-2 的 37 分钟全量探测与第 12 轮各探测（前轮证据保持）；本轮 Java 聚焦包含全部诊断相关用例并新增事实用例与接口用例，Python 全量通过；未运行完整 `mvn test`（提示词要求聚焦 69 个 + 本轮新增，共 74 个已验证）。真实探测对象归属见 `evidence/r15-1-main-db-final-state.txt`（本轮独立新建用户 114、账户 b7725ba7…、指标 25701301…、策略 bdcba1e2… / 内部 id 285、交易 66cde0e1… / 内部 id 305、标的 BINANCE:SPOT:PIRK7SX1USDT；finally 已关闭交易，策略 ACTIVE error_count=0；本轮订单仅 1 张 FILLED；隔离库其余历史对象未动）。隔离栈保持运行（Java 1847770 第 15 轮 jar，runner 1848165 新代码）供评审者复用。

## 阶段进度

本轮交付优先级 P0，步骤 4 修复派工 1 项（R15-1），原计划新增 0 项。首次实测通过的结果与证据（时间为 UTC，2026-12-18）：

- 07:33–08:04Z 接手拉取/核验与设计（本地 `b11cdf0` → 快进 `378e119`，代码基线 `7f81c12`；接手证据 08:04:31Z 生成）。
- 07:44–07:54Z Python 侧实现与测试（聚焦 96 passed / 2 skipped，全量 827 passed / 20 skipped）；Java 侧迁移/实体/诊断/测试/文档实现，聚焦 74/74 通过（07:52–07:54 两次运行，首次 2 个旧用例因纳秒夹具失败已修正）。
- 08:08Z 主会话复跑 Java 聚焦 74/74（MVN_EXIT=0）、Python 聚焦 96 passed / 2 skipped；08:10Z 变异 m1 被 2 个新用例检出；08:13Z 全量 Python 827 passed / 20 skipped。
- 07:59Z 构建部署 jar（`da7f91b7…`）并重启隔离 Java/runner，Flyway V64 应用成功、沙箱授权就绪；08:04Z 部署证据落盘。
- 08:07:50–08:30:38Z 真实链路探测（3 根 5m，B0=08:15:00Z）：K1 事实/正常文案、PAUSED、K2 事实不前进、resume 过渡期精确文案、K3 新鲜触发成交与账务核对全部 PASS，62 PASS / 0 FAIL，RESULT PASS，WRAPPER_EXIT=0。
- 08:32Z 源码提交 `3b439d8` 推送并核对远端，随后写本报告、更新 state 并提交推送批次文档。

同级待办与恢复条件：无阻塞。AC-4 整项仍缺异常诊断其他未覆盖原因与多订阅多桶反向隔离（D3 授权范围待产品对齐）；AC-5 至 AC-7 未到派工条件。本轮耗时约 1 小时 5 分钟（07:28Z 接手至 08:33Z 送审）。

## 相对于提示词的偏离

1. **接手状态与提示词写法不同。** 提示词写「从 ITERATING / CHANGES_REQUESTED 接手」，实际 `state.yaml` 为 `READY_FOR_IMPLEMENTATION / PLANNED`（A 提交第 14 轮评审与第 15 轮提示后的状态）；两者都是 B 可接手状态，核对任务、来源、轮次、首行 `Prompt status: READY`、`PIR-Required: ["R15-1"]` 与活动指针 `artifacts.repair_prompt: iterations/015/repair-prompt.md` 一致后切 `IMPLEMENTING / IMPLEMENTING`。
2. **真实链路探测采用 3 根 5m 等价场景（约 23 分钟）而非完整 45 分钟 9 根场景。** 提示词允许等价证据并在报告中写明；本轮用 PAUSED→resume 的完整过渡期 + K3 真实成交验证 F-14（ERROR 自动暂停→resume 路径在第 14 轮已独立验证，且本轮单测/接口覆盖 ERROR/PAUSED/DISABLED/策略不存在）；未重跑 K3–K7 连续 5 次报错的 45 分钟全量探测。
3. **未做页面回放。** 本轮无 Web 源码改动，诊断新分支沿用通用 `TradeDetail` 渲染（INFO level + message + hint + at），接口层与真实探测已核对精确响应；第 14 轮页面回放保持历史证据，本轮未重跑 Chrome 回放。
4. **既有测试夹具调整。** 保留既有 23 个服务用例与 10 个接口用例名称和断言目标不变，但夹具 `stubRunnerCursor` / `saveCursor` 默认同时写与进度对齐的评估事实，且服务测试用 `lastStubbedCandleOpen` 修复纳秒/秒截断导致的旧用例误判（第 1 次运行 2 个旧用例失败，修正夹具后全过，原始失败输出仅在 `/tmp/r15-implementer-mvn.log` 临时日志，未作为最终证据）。
5. **项目文档段首旧措辞修订。** 除追加第 15 轮补充外，按主会话要求把两份文档运行诊断段首「不新增表 / 不新增采集」改为「事实取自业务表与按策略评估事实表 `strategy_evaluations`」，避免与新增表自相矛盾；历史口径正文未改。
6. **探测脚本与实现分工。** 按本机规则实现委派给 implementer（Java/DB 与 Python/角色授权两个文件范围完全不重叠的任务并行；探测脚本另由实施者编写），主会话负责验收、复跑、部署与探测执行；Java 实施者曾因网络中断中断一次，恢复后完成剩余测试/文档并全过。
7. **未运行的入口/检查（如实记录）**：未运行完整 `mvn test`（仅聚焦 74 个）；未运行 Java 真实 ERROR 自动暂停 5 次探测（本轮用 PAUSED 真实链路 + 单测/接口覆盖）；未执行页面/浏览器回放；LIVE 路径未运行（约束要求 LIVE 关闭，探测为 PAPER）；第 12/13 轮旧探测与 R13-2 全量未重跑（提示词说明不需要）；外部 `chart_compute.py` 等外部文件未触碰。

## 未解决问题与风险

1. **既有环境的升级前置：需应用 V64 迁移并重跑角色授权脚本。** 新 runner 对 `strategy_evaluations` 执行 upsert 依赖 `runtime_sandbox` 的 SELECT/INSERT/UPDATE 权限；若只升级 runner 未重跑 `create_runtime_sandbox_role.sql`，事实写入会失败并被 best-effort 捕获（runner 日志警告），诊断会保守显示「尚未被本策略评估…」直到权限修复，不会再误称已评估。本轮隔离栈已应用迁移并重跑授权；正式合并/部署时需按 Flyway + 角色脚本顺序执行。
2. **迁移前已存在的策略在事实表为空。** 对历史 ACTIVE 策略，V64 上线后到下一根 K 线被评估前，评估事实缺失，诊断会显示过渡期文案「尚未被本策略评估…」而不是「已评估」；这是保守且不误导的口径，最长一个周期后自然恢复；本轮未回填历史评估事实（无可靠历史依据）。
3. **ACTIVE 且 `error_count>0` 仍先按策略报错口径显示，不强制依赖评估事实。** 与第 14 轮既有行为一致；runner 报错路径已同时写入评估事实，但若事实写入因权限等原因失败，仍保留「已处理：策略报错，未产生信号」的既有归因（由 `bump_error` 支撑）。
4. **同一标的多个排除 ACTIVE 的订阅/策略组合**：事实按 `(strategy, instrument, interval)` 隔离，诊断按交易策略 id 查询，不会受同标的其他策略影响；同策略多订阅在唯一约束下不存在同 `(strategy, instrument, interval)` 重复，多标的/多周期各自一行。
5. **D3 多订阅多桶反向授权、其他 AC-4 未覆盖异常原因、AC-5 至 AC-7 仍按既定派工留待后续；`open_questions` 中 `chart_compute.py` 外部同步处置未变。**
6. 隔离栈保持运行（第 15 轮 jar + 新 runner）供评审复用；外部进程/文件与 `/root/workspace/projects/trade-pulse-deploy` 未触碰。

## 建议评审重点

- `strategy_evaluations` 表设计与迁移 V64（主键/外键级联/列语义）；runner 在成功（含 FLAT）与报错两条路径写入事实、非 ACTIVE 不写、`GREATEST` 单调与 best-effort rollback 是否会影响主路径。
- 诊断分支顺序与语义：`strategyErrored` 优先保留既有 ACTIVE 报错口径；事实到位（`>= 最新 openTime`）才给「已评估 / 无触发」；缺失/落后给出新 INFO 文案/hint/at，level INFO + 整体 HEALTHY 与 STRATEGY OK 自洽；非 ACTIVE、`runnerSkippedStale`、已触发信号、RUNNER/CANDLE/STALE_SIGNAL 等分支未变。
- 既有 23 个服务与 10 个接口用例的夹具适配（默认进度对应事实、纳秒修复）是否仍保留原断言力度；新增 4 服务 + 1 接口 + 7 Python 用例与变异 m1 是否足以覆盖 F-14 同因入口（恢复/指标修改/重启/新策略）。
- 真实探测 62/62 输出与 JSON：K1 事实写到 K1（真实 runner）、PAUSED 期间 cursor 到 K2 但事实保持 K1、resume 后精确文案/hint/at、K3 成交与账务、无 K2 陈旧单；以及为何用 3 根 5m 等价场景而非 45 分钟全量。
- 部署与升级顺序（V64 + 角色授权脚本 + runner 重启）；`state.yaml` 指针与源码提交/证据摘要是否一致。

## 提交与推送

- 仓库 `/root/workspace/projects/trade-pulse`，分支 `features/261213-trend-smc-full-chain`，远端 `origin`。
- 源码提交 `3b439d84d002257c50f2cca3aa6f9686d2b6bfb6`：`fix(trade): 策略恢复 ACTIVE 后诊断按策略评估事实判定,过渡期不再称未评估 K 线已评估无触发(PIR 2026-12-13-001 r15 实施)`。只含本轮授权路径内 16 个源码/测试/文档文件；`pir/` 批次文档不混入。
- 推送命令 `git push origin features/261213-trend-smc-full-chain`（快进 `378e1196c9dbd7d5c59f0c4cabfc915b0e132011..3b439d84d002257c50f2cca3aa6f9686d2b6bfb6`，未使用 `--force`）。
- 核对：`git rev-parse HEAD` = `3b439d84d002257c50f2cca3aa6f9686d2b6bfb6`；`git status --short` 只剩 `pir/` 下批次文档；`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` = `3b439d84d002257c50f2cca3aa6f9686d2b6bfb6`（`evidence/r15-1-main-post-commit.txt`）。
- 批次文档提交（本报告、`state.yaml`、`iterations/015/evidence/`）在其后单独提交并推送，提交号无法写进它自己包含的本报告。
