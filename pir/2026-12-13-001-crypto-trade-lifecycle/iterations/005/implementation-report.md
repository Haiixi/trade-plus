# 实施报告

## 状态
COMPLETED

## 摘要

第 5 轮修复第 4 轮评审留下的唯一未关闭问题 R5-1 / F-05（已接收的信号写入失败后失去重试机会），并回归 AC-1、AC-3、F-04 与 F-06。

- **R5-1（P0，AC-2）**：`RunnerApp._process` 现在把**所有实际接收过且处理时抛错的正式事件**登记为待重试记录，不论它相对游标的位置。位置只决定重试方式：在游标之后的仍由补扫游走列出并重试（第 4 轮行为）；落在游标之前、或游标为空时被后续通知越过的，由周期补扫新增的「待重试遍」独立重试，不再依赖查询下界，也不阻塞游标推进。成功即清除记录，仍受 `SWEEP_MAX_ATTEMPTS` 约束。预热输出照旧不写成信号。
- 评审复现脚本的四组到达次序修复前两组零行、修复后均恢复唯一一条第 4 根 SELL。隔离库以签名行情、正式 API 和 `runtime_sandbox` 角色实测同样恢复，并用本轮代码重启隔离 runner 后复跑端到端检查（144 项 0 失败）。
- 主会话验收未发现需要返修的问题。

## 工作区与基线
- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`be198625602b82572dfd27949afd4f08a233f338`（分支 `features/261213-trend-smc-full-chain`）
- 当前版本：`be198625602b82572dfd27949afd4f08a233f338`（未提交；五轮改动均在工作区，暂存区为空）
- 已有未提交文件：三个未跟踪截图目录 `gui-test-screenshots/`、`gui-test-screenshots-r2/`、`gui-test-screenshots-r11/`（归属未知，排除）；外部改动 `runtime/python/tradepulse_runtime/chart_compute.py`（非本批，本轮未触碰，字节未变）
- 本任务负责的修改文件：见下表 16 个（本轮续改 `app.py` 与 `test_strategy_runner_sweep.py`，其余 14 个沿用前四轮字节未变）。接手时已按派工要求以 A 的勘误核对：`scripts/e2e/paper_lifecycle_check.py` 的摘要为 `128ba15d9542…`，16 份全部一致
- 生成的 PIR 文档：`iterations/005/implementation-report.md`（本文件）、`iterations/005/evidence/`（本轮证据）、`state.yaml`；`iterations/005/repair-prompt.md` 由 A 生成

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `runtime/python/tradepulse_runtime/strategy_runner/app.py` | 第 2 轮游标只前移；第 4 轮连续完成游标与失败记账；本轮：已接收且失败的正式事件一律登记，滞后条目由补扫的待重试遍独立重试且不阻塞游标，补扫的两个遍互相隔离 | `269b691eae447e917e5bec8e9ccfceb00f976053f80a32903533496b7d029688` |
| `runtime/python/tests/test_strategy_runner_sweep.py` | 第 4 轮 16 用例；本轮新增 13 用例（评审四组到达次序、双策略、同一失败重复发生与重送、第 6 根、预热不写信号、待重试遍独立运行、标的隔离、滞后条目的重试上限、冷启动欠账变为栅栏、冷启动下列出的 bar 找不到时计数），并按本轮语义调整迟到通知用例 1 个（共 29） | `ddc7238f61e521f43ec618332a3afc18fcae92f670bdab3139e5462e73b25b56` |
| `scripts/e2e/paper_lifecycle_env.sh` | 第 2 轮启停、第 3 轮归属记录、第 4 轮不可变 ID 归属与清理；本轮未改 | `e08122120e2726bb122d7e614cd72e490b1ba35a1d14569e2572a1fbad68780d` |
| `runtime/python/tradepulse_runtime/strategy_runner/engine.py` | 第 1–3 轮；本轮未改 | `78e8373e3fba736037ce9585339bc80b21736a5de6581ef513e11fa83cf83acb` |
| `runtime/python/tradepulse_runtime/strategy_runner/executor.py` | 第 2、3 轮；本轮未改 | `7ffc430abc2b0d5ae48e27b341b1529cd3008b8922b0b68b63bbad0eca494506` |
| `runtime/python/tradepulse_runtime/strategy_runner/db.py` | 第 1 轮；本轮未改（未新增 SQL 或参数） | `8424e4654e012c20aab335295a863675eda552b9a37c6ab9188757766a37398a` |
| `runtime/python/tests/test_strategy_runner_event_order.py` | 第 2、3 轮 15 用例；本轮未改 | `b15c5c78c246f74814d986ba1187f83e01f622bb8c4e2d7fb3eb5f67af1589dc` |
| `runtime/python/tests/test_strategy_runner_indicator_ctx.py` | 第 1、2 轮；本轮未改 | `37c3d482318d3e63e2ea55f95f158390680701e238aa25cd01ad79c5e78f3c2a` |
| `runtime/python/tests/test_strategy_runner_role_sql.py` | 第 2 轮；本轮未改 | `f5a86cf929725c18bf680613f9dd022d6eb04ceeaf91555ea55eddd9f5c8e2ff` |
| `scripts/e2e/paper_lifecycle_check.py` | 第 2、3 轮；本轮未改（第 4 轮报告此处摘要抄录有误，以本行为准，与 A 第 4 轮实测一致） | `128ba15d9542f656335982277b6c2a3fe0cb53d54f19e4d6affebbc25202e0bc` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java` | 第 2、3 轮；本轮未改 | `c9e788ec147376a34e533fa9ea65be159042557de7b7dfb8db2f3821533dd0d6` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTradeBoundaryTest.java` | 第 2、3 轮 9 用例；本轮未改 | `625f215a90bc058649d140841ed4f87c00f6059bd85242eb13f582556b399487` |
| `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` | 第 1、2 轮；本轮未改 | `ac6c90f3a988c091b6fcb7b9cdf0cc27bd6086d4964e6f4cb86af74d166c0db8` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/repo/TradeTaskLogRepository.java` | 第 2 轮；本轮未改 | `c97689ace7885624a59c6061b16b0fd1d6022eb450aec2369492e803daa9fdf8` |
| `tradepulse-bootstrap/src/main/resources/application.yml` | 第 2 轮注释；本轮未改 | `614d2a5ba678f85063f26401f6eeb0cad8a196de4e3c4385252e56abe5feee0d` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTest.java` | 第 2、3 轮；本轮未改 | `a9da26a1f03138a70a2193a4446288871c35a40313e5e5f4cddaa60c4c32b86e` |

上表 16 行由命令输出直接生成。本轮证据（`iterations/005/evidence/`，SHA-256 前 16 位）：
`r5-1-review-first-write-before.txt` 80ddbf547fd47858、`r5-1-review-first-write-after.txt` 3f9cb026e37dbf22、`r5-1-review-sweep-after.txt` 6ac41331af0b8edc、`r5-1-sweep-cases.py` 08b24ece669174d2、`r5-1-sweep-cases.txt` 9b401f0b12e0caaf、`r5-1-pytest-focused.txt` e5561fdf4c5a9113、`r5-1-python-full.txt` c86506fd1c602f4d、`r5-1-real-pg.sh` e6b2faf1d96a0284、`r5-1-real-pg.py` c9f42e7803508a82、`r5-1-real-pg-attempt-1.txt` feb5e7f037ca69da、`r5-1-real-pg.txt` bbaf2bb731306127、`r5-1-runner-log-before-restart.txt` 1fe0329d3dda682b、`r5-1-real-chain-console.txt` e6e2311ab48ea8ea、`r5-1-real-chain/paper_lifecycle_20261214T153140Z.json` 742ee2e7f6064e09、`r5-1-regress.txt` 51d3246f0097c26f、`r5-1-stack-status.txt` 5b0b441242e9cebe、`r5-1-db-final-state.txt` 02f5cf857a7b654f、`r5-1-process-check.txt` bbbf1b3809a5b248。

## 关键决策

- **失败登记不再看位置，位置只决定怎么重试**。第 4 轮只给「游标之后的前向事件」记账，于是空游标下的首次失败会被下一条通知越过，迟到事件的失败则已经落在查询下界之前，两者都连第二次写入都不再发生。现在只要事件被正式接收过（通知到达，或被补走、补扫列出）且处理时抛错，就登记。
- **滞后条目独立重试，不阻塞游标**。它们由周期补扫新增的待重试遍按时间升序处理。游标代表连续完成进度，一个迟到事件的欠账不应挡住后续 bar 推进。游标跳转（含冷启动首条通知）时保留次数未达上限的滞后条目，只清除已完成的那一条和墓碑。
- **游标为空时不跑待重试遍**。从空游标开始的补扫游走会列出全部已入库 bar，本身就会重试失败的那根；多跑一遍只会让同一根在一个周期内被尝试两次。
- **补扫的两个遍互相隔离**。待重试遍与游走各有独立的异常处理，任一失败只记日志，不跳过另一个，也不影响其他标的。游走没有任何新 bar 时待重试遍照常执行，这正是迟到与空游标失败得以恢复的入口。
- **放弃后的清理按位置区分**。滞后条目达到上限后立即删除，因为不会再有游走列出它；前向条目保留墓碑直到游标越过，供游走跳过。
- **通知路径不变**。通知前的缺口补走、截页栅栏与第 4 轮相同，本轮没有增加通知路径上的查询。
- **迟到重试的信号属于迟到重算**，仍受自动交易生效时间和 300 秒新鲜度保护，Java 侧未改。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R5-1 / F-05 / AC-2 复现 | 仓库根 `runtime/python/.venv/bin/python -B .../iterations/004/evidence/review-first-write.py`（修复前） | exit 1：`{'incremental': True, 'sweep-first': True, 'notify-first': False, 'late': False}`。空游标下首次失败后被第 5 根越过、迟到事件失败两组零行，第 4 根只执行 1 次 | 红已确认 | `evidence/r5-1-review-first-write-before.txt` |
| R5-1 / AC-2 评审脚本（修复后） | 同命令 | exit 0，四组均 True。四组失败后的待重试记录均为 `{4: 1}`，第 4 根各执行 2 次，最终各恰一条第 4 根 SELL | PASS | `evidence/r5-1-review-first-write-after.txt` |
| R5-1 / AC-2 第 3 轮补扫脚本回归 | `.../iterations/003/evidence/review-sweep.py` | 三组均 `[(4, 'SELL')]`，exit 0 | PASS | `evidence/r5-1-review-sweep-after.txt` |
| R5-1 / AC-2 逐步骤记录 | `evidence/r5-1-sweep-cases.py` | 评审四组、双策略（冷启动与迟到）、同一失败重复发生、通知与补扫交错两组、第 6 根、预热不写信号，共 33 项检查全部一致，exit 0。每组失败后记录出现、恢复后清空，游标推进到 5 或 6 | PASS | `evidence/r5-1-sweep-cases.txt` |
| R5-1 / AC-2 回归用例 | `pytest tests/test_strategy_runner_sweep.py`（29）连同 `test_strategy_runner_event_order.py`（15）、`test_strategy_runner_indicator_ctx.py`（8） | 52 passed，exit 0。其中第 4 轮的 16 个用例除迟到通知用例按本轮语义调整断言外均未改动 | PASS | `evidence/r5-1-pytest-focused.txt` |
| R5-1 回归：Python 全量 | `cd runtime/python && env -u PG_DSN .venv/bin/python -B -m pytest -q -p no:cacheprovider tests` | 804 passed, 20 skipped（第 4 轮基线 791 加本轮 13），exit 0 | PASS | `evidence/r5-1-python-full.txt` |
| R5-1 / AC-2 真实 PG 复验 | `bash evidence/r5-1-real-pg.sh`：隔离库、签名行情、正式 API、进程内 `RunnerApp` 以 `runtime_sandbox` 角色连接 | 第 2 次尝试 179 PASS / 0 FAIL，`RESULT: PASS`，`WRAPPER_EXIT=0`。`first-then-later`：首写失败后游标为空、记录 `{4: 1}`；第 5 根通知后游标 5、记录保留；两次补扫查询下界均为 5 且返回空，第 4 根由待重试遍写出，记录清空。`late-failure`：迟到第 4 根失败后游标仍 5、记录 `{4: 1}`，补扫后恢复并清空。`repeated-failure`：记录 `{4: 1}` 到 `{4: 2}`，第三次成功；重送 1..6 各两遍后行不变。`two-late` 每策略第 4、6 根各一条。唯一索引与权限同第 4 轮，`SIGNAL_STALE` 12 次，6 个任务计划/订单/成交/持仓/影子均为 0 | PASS | `evidence/r5-1-real-pg.txt` |
| 回归 AC-1（创建与启用） | 同上脚本经正式 API 建账户、指标、策略与六个交易 | 账户 201 且 CRYPTO/PAPER/BINANCE；交易 201 且 OFF；enable 后 200 且 RUNNING、资金桶一致；订阅唯一且 ACTIVE/PAPER 且归属本次对象。本轮新建的 12 个交易（两次尝试）均已停用，此前轮次仍开启的任务 1–6、32 未被触碰 | PASS | `evidence/r5-1-real-pg.txt`、`evidence/r5-1-real-pg-attempt-1.txt` |
| 回归 F-04（列权限） | 同上脚本以超级用户查询 `has_table_privilege` / `has_column_privilege`，并以真实角色完成读写 | `signals` 整表 SELECT=false、INSERT=true，可读列仅四个冲突键，payload 不可读；进程内 runner 以该角色完成全部查询与写入 | PASS | `evidence/r5-1-real-pg.txt` |
| R5-1 重启隔离 runner | 被测脚本的 `stop_pid` / `start_runner` / `check_workers` | 两次尝试各停启一次，均经归属核对：1970162 → 2074405 → 2075975；23:29:18 与 23:31:20 注册 LISTEN；加载的 `app.py` 为 `269b691e…` | PASS | `evidence/r5-1-real-pg-attempt-1.txt` 第 14–16、592–605 行；`evidence/r5-1-real-pg.txt` 第 14–16、592–605 行 |
| 回归 AC-1、AC-3（真实链路，新代码 runner） | `source /tmp/tradepulse-paper-e2e/env.sh && python -B scripts/e2e/paper_lifecycle_check.py --out evidence/r5-1-real-chain` | 144 项检查 0 失败，`RESULT: PASS`，exit 0，耗时 1137.5s。阶段计数 signals 0→1→2→2→3→3，plans/orders/fills/positions 0→0→0→0→1→1，shadow 恒 0，现金 10000→9928.5714288。P 零单且日志 `SIGNAL_BEFORE_TASK_ENABLED`，S 零单且日志 `SIGNAL_STALE`，R 零信号，F 唯一成交，复投 `changed=0 / unchanged=1` | PASS | `evidence/r5-1-real-chain-console.txt`、`evidence/r5-1-real-chain/paper_lifecycle_20261214T153140Z.json` |
| 回归 F-06（清理负例，仅替身） | `bash .../iterations/004/evidence/r4-2-stub-test.sh`、`bash .../iterations/003/evidence/review-container.sh` | 107 项 0 失败，exit 0；评审脚本 exit 0，无任何 rm。被测脚本字节未变 | PASS | `evidence/r5-1-regress.txt` |
| 回归：第 1–4 轮复现 | `review-r1-ordering.py`、`iterations/002/evidence/review-ordering.py`、`review-sweep.py`、`review-first-write.py` | 均 exit 0 | PASS | `evidence/r5-1-regress.txt` |
| 回归：策略时点与角色 | `test_strategy_runner_indicator_ctx.py`（SMA 第 3、5 根为 11/13、无前视、迟到正例）、`test_strategy_runner_role_sql.py` | 含于 52 passed 与全量 804 passed | PASS | `evidence/r5-1-pytest-focused.txt`、`evidence/r5-1-python-full.txt` |
| 回归：Web | `node --experimental-strip-types --test tests/tradeFilters.test.ts tests/tradeFormat.test.ts tests/accountFilters.test.ts` | 33 pass / 0 fail，exit 0 | PASS | `evidence/r5-1-regress.txt` |
| 回归：Java 定向（可选，沿用） | 未重跑。`/tmp/pir-r3-build` 的 `src` 与 `pom.xml` 仍与工作区一致，六份 Java 相关文件摘要与第 4 轮相同 | 沿用第 4 轮 19:56 的 81 项 0 失败（抄录于证据） | PASS（复用） | `evidence/r5-1-regress.txt`、`../004/evidence/r4-1-regress.txt` |

以上各行主会话均已亲自复跑或独立核对：两个评审脚本、定向与全量测试、逐步骤脚本、容器替身与评审脚本、第 1、2 轮复现、Web 由主会话重跑；真实 PG 与真实链路的结论由主会话以只读 SQL 复核隔离库并留存 `evidence/r5-1-db-final-state.txt`：两次尝试各 5 个标的、6 个交易，各 12 行信号且恰为第 4、6 根，计划、订单、成交、持仓、影子均为 0；任务 39–50 均已停用，仍开启的只有此前的 1–6、32 与本轮端到端检查的 51；全库订单仍只有任务 1、4、32、51 各 1 笔 FILLED。另以 `evidence/r5-1-process-check.txt` 核对隔离 java-api、python-runtime、execution-engine 与外部 Java 进程的启动时间均未变，两个容器状态未变，仓库 `target` jar 的修改时间仍为外部同步时的 17:24。

补充说明：
- 可选检查（不在本轮验收标准内）：Java 定向结果为复用，依据是源码与被测构建逐字节一致；本轮未再做真实 Docker 探针，F-06 负例按派工仅用替身。
- 未运行：shellcheck（环境未安装，以 `bash -n` 替代）；Python lint（仓库无配置）；PIR 3.0 检查器（运行环境缺 PyYAML，本批次为 2.3.0 旧协议，沿用人工核对）。

## 阶段进度

- 交付优先级 P0，涉及步骤 2。本轮为缺陷修复 1 项（R5-1），计划内新交付 0 项。
- 首次实测通过：
  - R5-1 代码与新用例 1 次通过，主会话验收未发现需要返修的问题；评审脚本、全量套件各复跑 1 次通过。
  - 真实 PG 复验第 2 次尝试通过（179 项）。第 1 次尝试有 1 项失败，原因是证据脚本把布尔值传给了做相等比较的断言函数，业务行为本身全部正确，输出已保留。
  - 真实链路 144 项 1 次通过。
- 同级待办与恢复条件：AC-4（人工确认、风控拒绝、停用恢复、断线诊断、多桶隔离）依赖同一补扫入口，待 A 独立验收本轮后派工；AC-5 至 AC-7 仍待全部 P0 通过后另派。
- 耗时（依据子智能体任务时长）：代码与离线证据 62.5 分钟；隔离环境复验 31.4 分钟，其中端到端检查 19.0 分钟。本轮全部用时都属缺陷修复及其复验，没有计划内交付。

## 相对于提示词的偏离

- **真实 PG 复验首次尝试失败后重跑了一次**。失败项是证据脚本自身的断言写法，不是产品缺陷；两次尝试的输出都保留（`r5-1-real-pg-attempt-1.txt` 与 `r5-1-real-pg.txt`），runner 因此停启两次。
- **隔离库留有两次尝试的对象**：任务 39–50 及对应账户、策略、标的、行情、信号，分别位于 `PIR5RIQ…`（第 1 次尝试，任务 39–44）与 `PIR5IR9…`（第 2 次尝试，任务 45–50）标的。两次创建的 12 个交易均已停用。端到端检查的交易（任务 51）按前几轮惯例保持开启。
- **调整了一个第 4 轮用例的断言**：`test_late_notification_does_not_rewind_or_block` 原先断言迟到失败不登记，本轮语义要求登记为待重试但不阻塞游标，断言随之更新。其余 15 个第 4 轮用例未改。
- **被列出的 bar 找不到时的计数扩大到冷启动**。提示词未点名这一点；为了让滞后的欠账和冷启动下的异常 bar 都有界，`listed=True` 且返回 `None` 时一律计数并在上限后放弃，通知的 bar 找不到时仍不计数。
- **未做真实 Docker 探针**。第 4 轮做过一次，本轮被测脚本字节未变，派工要求 F-06 清理负例仅用替身。
- **Java 定向未重跑**，沿用第 4 轮结果，依据见自验表。

## 未解决问题与风险

- **冷启动语义仍未改**：游标为空时首条通知直接把游标设为该 bar。本轮保证「已收到且失败」的事件会被重试，但进程重启后停机期间从未收到的通知仍只能靠首条通知之前的补扫周期找回，这一点留给 AC-4。
- **迟到重试会重新计算并再次尝试写入**：事件早于游标时执行器按设计重建并重发，行级去重依靠 `uq_signals_strategy`（真实 PG 实测重送后行数不变），但会重复发出 `signal_created` 通知，不产生重复行或重复订单。重送的迟到通知若再次失败，会被重新登记并重试。
- **滞后条目的重试信号属于迟到重算**，可能因超过 300 秒被新鲜度保护拦下而不成交，这是预期行为。
- **重试上限是信号丢失的另一个出口**：持续失败的事件在第 `SWEEP_MAX_ATTEMPTS` 次失败后被放弃并记日志（处理抛错为 ERROR，列出的 bar 找不到为 WARNING）。放弃后的滞后条目若再次被通知，会重新开始计数。
- **`status` 仍按名称展示归属**：只读展示未改为按 ID，不影响 `down` 的判定。
- **隔离环境现状**：隔离栈仍在运行供评审复验，runner 为本轮代码（pid 2075975），`status` 结论 healthy。隔离库中另有第 4 轮失败尝试遗留且仍开启的任务 5、6，以及第 1 轮遗留的已停止容器 `pir-r1-pg-round1`，本轮均未触碰。结案后应执行 `scripts/e2e/paper_lifecycle_env.sh down` 并清理 `/tmp/pir-r3-build`。
- **外部改动仍在工作区**：`runtime/python/tradepulse_runtime/chart_compute.py` 与外部 Java 进程（pid 1745453）沿用此前记录，本轮未触碰，未在仓库内执行打包。
- **实盘相关待定事项不变**：目标交易所与产品、测试授权与测试资产、AC-4 反向平仓在多订阅或多资金桶下的授权范围，仍见 `state.yaml` 的 `open_questions`。

## 建议评审重点

1. 复核 `_process` 的登记规则与 `_advance` 的清理规则：位置是否只影响重试方式，滞后条目是否确实不阻塞游标，游标跳转时欠账是否被保留。
2. 复核 `_sweep_once` 中待重试遍与游走的次序和隔离：游标为空时跳过待重试遍的理由是否成立，两个遍各自失败时另一个是否仍执行。
3. 复核放弃后的清理：滞后条目立即删除与前向条目保留墓碑的区分，以及被放弃的事件再次被通知时重新计数是否可接受。
4. 复核冷启动语义与 AC-4 重启恢复的边界，确认派 AC-4 前是否需要先定义预期。
5. 复核隔离库中两次尝试留下的对象与第 4 轮遗留的开启任务 5、6 是否需要在评审前处置。
