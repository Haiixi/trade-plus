# 实施报告

## 状态
COMPLETED

## 摘要

第 4 轮修复第 3 轮评审的 3 个未关闭问题（R4-1 / F-02、F-05 通知先到时补扫漏发，R4-2 / F-06 容器核验与删除之间的同名替换），并回归 AC-1、AC-3 与 F-04。

- **R4-1（P0，AC-2）**：`RunnerApp` 的游标由「最新已处理 bar 的水位线」改为**连续完成进度**，只跨越真正完成的 bar。通知到达时若游标落后，先按升序补走游标与事件之间已入库的 bar，再处理事件本身；处理失败的事件留在游标之前，由通知前的补走或周期补扫重试；重试有上限（`SWEEP_MAX_ATTEMPTS`，默认 10），避免单根持续失败的 bar 卡死游标。补扫中单个标的的失败不再中止其他标的。预热与正式事件保持区分：重建中的预热仍丢弃输出，只有正式事件（通知或补走）写信号。
- **R4-2（P0，AC-3 隔离约束）**：`paper_lifecycle_env.sh` 创建容器时以 `docker run -d` 返回的完整 64 位 ID 作为唯一归属依据，不再按名称反查；一次 `up` 内的后续操作固定到已核对的容器；`down` 按记录的不可变 ID 查询，仍存在且仍使用配置名称时才删除，删除目标是该 ID 而不是名称。
- 评审的两个复现脚本修复前均失败、修复后均 exit 0。R4-1 另在隔离库以签名行情、正式 API 和 `runtime_sandbox` 角色实测，并用新代码重启隔离 runner 后复跑端到端检查（144 项 0 失败）。R4-2 另以真实 Docker 做了一次隔离的正向探针。
- 主会话验收 R4-1 首次交付时发现一处跨 `await` 的记账竞态和一处放弃日志缺口，已发回原实施者修复并补红→绿用例。

## 工作区与基线
- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`be198625602b82572dfd27949afd4f08a233f338`（分支 `features/261213-trend-smc-full-chain`）
- 当前版本：`be198625602b82572dfd27949afd4f08a233f338`（未提交；四轮改动均在工作区，暂存区为空）
- 已有未提交文件：三个未跟踪截图目录 `gui-test-screenshots/`、`gui-test-screenshots-r2/`、`gui-test-screenshots-r11/`（归属未知，排除）；外部改动 `runtime/python/tradepulse_runtime/chart_compute.py`（非本批，本轮未触碰，字节未变，见「未解决问题与风险」）
- 本任务负责的修改文件：见下表 16 个（本轮续改 `app.py`、`paper_lifecycle_env.sh`，新增 `test_strategy_runner_sweep.py`；其余 13 个沿用前三轮字节未变）
- 生成的 PIR 文档：`iterations/004/implementation-report.md`（本文件）、`iterations/004/evidence/`（本轮证据，另列）、`state.yaml`；`iterations/004/repair-prompt.md` 由 A 生成

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `runtime/python/tradepulse_runtime/strategy_runner/app.py` | 第 2 轮游标只前移；本轮：连续完成游标、通知前补走缺口（`_open_times_after` / `_process` / `_advance`）、失败记账与重试上限、截页栅栏、补扫按标的隔离失败 | `08a4aa5e26cf23e58f10cfc1996381de30b236354833a46ceb3ac537b57a88cb` |
| `runtime/python/tests/test_strategy_runner_sweep.py` | 本轮新增 16 用例：评审三组到达次序、立即重试与重送、双策略批写、首次重建/增量失败、第 6 根、及时路径、重试上限、迟到通知、截页栅栏、标的隔离、已放弃不执行、记账竞态、消失 bar 的放弃日志 | `e2ecd6045f939be24b6ac464bb0f3026d49acc277be5f0fe6e4ad19538fb49b2` |
| `scripts/e2e/paper_lifecycle_env.sh` | 第 2 轮启停、第 3 轮归属记录；本轮：`container_id_valid` / `pg_ref`、创建时保留 `docker run` 返回的完整 ID、`PG_REF` 固定本次调用目标、`cmd_down` 按不可变 ID 核对并删除、头部说明与 `--help` | `e08122120e2726bb122d7e614cd72e490b1ba35a1d14569e2572a1fbad68780d` |
| `runtime/python/tradepulse_runtime/strategy_runner/engine.py` | 第 1 轮 `up_to`/warmup；第 2、3 轮窗口与前驱门；本轮未改 | `78e8373e3fba736037ce9585339bc80b21736a5de6581ef513e11fa83cf83acb` |
| `runtime/python/tradepulse_runtime/strategy_runner/executor.py` | 第 2、3 轮活状态、前驱门、`invalidate_live_state`；本轮未改 | `7ffc430abc2b0d5ae48e27b341b1529cd3008b8922b0b68b63bbad0eca494506` |
| `runtime/python/tradepulse_runtime/strategy_runner/db.py` | 第 1 轮 `fetch_bars(up_to=)`；本轮未改（补走复用现有 `fetch_open_times_after`，未新增 SQL 或参数） | `8424e4654e012c20aab335295a863675eda552b9a37c6ab9188757766a37398a` |
| `runtime/python/tests/test_strategy_runner_event_order.py` | 第 2、3 轮 15 用例；本轮未改 | `b15c5c78c246f74814d986ba1187f83e01f622bb8c4e2d7fb3eb5f67af1589dc` |
| `runtime/python/tests/test_strategy_runner_indicator_ctx.py` | 第 1、2 轮前视用例；本轮未改 | `37c3d482318d3e63e2ea55f95f158390680701e238aa25cd01ad79c5e78f3c2a` |
| `runtime/python/tests/test_strategy_runner_role_sql.py` | 第 2 轮列级权限；本轮未改 | `f5a86cf929725c18bf680613f9dd022d6eb04ceeaf91555ea55eddd9f5c8e2ff` |
| `scripts/e2e/paper_lifecycle_check.py` | 第 2、3 轮；本轮未改 | `128ba15d9522f656335982277b6c2a3fe0cb53d54f19e4d6affebbc25202e0bc` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java` | 第 2、3 轮；本轮未改 | `c9e788ec147376a34e533fa9ea65be159042557de7b7dfb8db2f3821533dd0d6` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTradeBoundaryTest.java` | 第 2、3 轮 9 用例；本轮未改 | `625f215a90bc058649d140841ed4f87c00f6059bd85242eb13f582556b399487` |
| `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` | 第 1、2 轮；本轮未改 | `ac6c90f3a988c091b6fcb7b9cdf0cc27bd6086d4964e6f4cb86af74d166c0db8` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/repo/TradeTaskLogRepository.java` | 第 2 轮；本轮未改 | `c97689ace7885624a59c6061b16b0fd1d6022eb450aec2369492e803daa9fdf8` |
| `tradepulse-bootstrap/src/main/resources/application.yml` | 第 2 轮注释；本轮未改 | `614d2a5ba678f85063f26401f6eeb0cad8a196de4e3c4385252e56abe5feee0d` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTest.java` | 第 2、3 轮；本轮未改 | `a9da26a1f03138a70a2193a4446288871c35a40313e5e5f4cddaa60c4c32b86e` |

本轮证据（`iterations/004/evidence/`，SHA-256 前 16 位）：`r4-1-review-sweep-before.txt` 8f32aee04edcb40c、`r4-1-review-sweep-after.txt` 6ac41331af0b8edc、`r4-1-sweep-cases.py` 420a9fce13ba34f3、`r4-1-sweep-cases.txt` 435e30efbe2d11d3、`r4-1-race-red.txt` 75a9c110a8615d6e、`r4-1-vanish-red.txt` 1928db24de3923d7、`r4-1-pytest-focused.txt` 692cceed0afdbecf、`r4-1-python-full.txt` 2712e045ab051722、`r4-1-real-pg.sh` dc2743951c18e5ec、`r4-1-real-pg.py` 838a40248d2e3ecb、`r4-1-real-pg.txt` 003f713cdfd62ac6、`r4-1-runner-log-before-restart.txt` 34140b68ea5498b9、`r4-1-real-chain-console.txt` 601049e120e1f4d5（已含主会话的一行掩码）、`r4-1-real-chain/paper_lifecycle_20261214T130629Z.json` ad09114a602270b3、`r4-1-regress.txt` d54976de425284ad、`r4-1-stack-status.txt` 257548874981482b、`r4-2-review-container-before.txt` d55c44e84fb8cea5、`r4-2-review-container-after.txt` 9fa92323c61d813a、`r4-2-stub-test.sh` 8d129c30a36078f1、`r4-2-stub.txt` 9ad802d1690b1355、`r4-2-old-stub-after-change.txt` bc9785b8a74d95cc、`r4-2-real-docker-probe.sh` 2f2b461888a95b47、`r4-2-real-docker-probe.txt` 78856f06e05f5e5a、`r4-2-syntax.txt` eb824fd06bb6bd92。

## 关键决策

- **游标取「连续完成进度」而不是高水位**。原实现把「最新已处理」当作「此前全部完成」，补扫下界因此越过漏通知或写失败的 bar。现在通知先补走 `(游标, 事件)` 之间已入库的 bar，周期补扫沿用同一下界，谁先到就由谁找回。
- **从预热回收输出不可取**。第 5 根重建时第 4 根只作为前驱出现，其输出按设计丢弃。找回必须让第 4 根作为正式事件重新处理，否则会把整段历史的预热结果都写成信号。
- **失败事件记账并设重试上限**。只做连续游标会引入新的卡死点：原先「下一条通知把游标跳过去」的缺陷恰好让持续失败的 bar 不至于堵住后续 bar。现在失败次数达到 `SWEEP_MAX_ATTEMPTS` 后放弃并输出 ERROR 日志，游标方可越过。
- **冷启动语义保持不变**。游标为空时首条通知仍直接把游标设为该 bar；重启后停机期间的行情只在首条通知之前的补扫周期里被补走。这属于 AC-4 的重启与断线恢复范围，本轮未改。
- **迟到与重复通知不记账**。事件不高于游标时沿用旧行为，其失败不会阻塞后续推进，否则一个旧事件的失败会永久挡住游标。
- **记账在 `await` 之后重新取引用**（验收发现）。补扫与监听并发处理同一标的时，另一协程的成功可能把空字典从 `_attempts` 摘掉；若把失败写进旧引用，这根失败的事件不会被重试。
- **容器归属只认完整 64 位 ID**。`docker run` 输出不是完整 ID 时直接停止且不登记归属，不回退为按名称继续，因为无法确认后续操作不会触达替换者。`down` 还要求该 ID 仍使用配置名称，被改名时保留供人工核对。
- **真实 Docker 探针与在用栈隔离**。探针使用独立的容器名、端口与运行目录，只调用 `start_postgres` 与 `cmd_down`，结束后清理自身匿名卷。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R4-1 / F-02、F-05 / AC-2 复现 | 仓库根 `runtime/python/.venv/bin/python -B .../iterations/003/evidence/review-sweep.py`（修复前） | sweep-first `[(4,'SELL')]`；notify-first 与 skipped 的两次补扫均为 `(5, [])`、零信号；exit 1 | 红已确认 | `evidence/r4-1-review-sweep-before.txt` |
| R4-1 / AC-2 评审脚本（修复后） | 同命令 | 三组均 `[(4, 'SELL')]`，exit 0；notify-first 与 skipped 在第 5 根通知时各多一次下界为 3、返回 `[4,5]` 的缺口查询 | PASS | `evidence/r4-1-review-sweep-after.txt` |
| R4-1 / AC-2 逐步骤记录 | `r4-1-sweep-cases.py`：每步打印已入库时间、接收顺序、查询下界与返回值、处理结果或异常、写入、游标、持久化行 | 7 组（sweep-first、notify-first、skipped、双策略、首次重建失败、增量失败、第 6 根）全部与预期一致，exit 0 | PASS | `evidence/r4-1-sweep-cases.txt` |
| R4-1 / AC-2 新增回归用例 | `pytest tests/test_strategy_runner_sweep.py`（16 例）连同 `test_strategy_runner_event_order.py`（15）、`test_strategy_runner_indicator_ctx.py`（8） | 39 passed，exit 0 | PASS | `evidence/r4-1-pytest-focused.txt` |
| R4-1 记账竞态（验收发现） | `test_failure_bookkeeping_survives_concurrent_cursor_advance` | 旧实现 `assert None == 1`；修复后通过，补扫重试第 5 根恰一条 SELL | PASS | `evidence/r4-1-race-red.txt` |
| R4-1 放弃日志（验收发现） | `test_vanishing_listed_bar_is_given_up_after_max_attempts` | 去掉日志分支时 `assert 'giving up on' in ''`；恢复后通过 | PASS | `evidence/r4-1-vanish-red.txt` |
| R4-1 回归：Python 全量 | `cd runtime/python && env -u PG_DSN .venv/bin/python -B -m pytest -q -p no:cacheprovider tests` | 791 passed, 20 skipped（第 3 轮基线 775 加本轮 16），exit 0 | PASS | `evidence/r4-1-python-full.txt` |
| R4-1 / AC-2 真实 PG 复验 | `bash evidence/r4-1-real-pg.sh`：隔离库、签名行情、正式 API、进程内 `RunnerApp` 以 `runtime_sandbox` 角色连接 | 162 PASS / 0 FAIL，`RESULT: PASS`，`WRAPPER_EXIT=0`。五个用例最终行均恰为第 4、6 根 SELL（`two` 每根每策略各一条，共 12 行）。缺口查询下界均为第 3 根、返回 `[4,5]`，补扫下界为第 5 根、返回空。`uq_signals_strategy` 为四列部分唯一索引，以真实角色重放已存在行后行数 2→2。F-04：`signals` 整表 SELECT=false、INSERT=true，可读列仅四个冲突键。`java.log` 中 `SIGNAL_STALE` 12 次，六个任务计划/订单/成交/持仓/影子均为 0 | PASS | `evidence/r4-1-real-pg.txt` |
| 回归 AC-1（创建与启用） | 同上脚本经正式 API 建账户、指标、两个策略、六个交易 | 账户 201 且 CRYPTO/PAPER/BINANCE；交易 201 且 OFF，enable 后 200 且 RUNNING、资金桶一致、ordersCount=0；订阅唯一且 ACTIVE/PAPER，账户与资金桶归属指向本次对象。主会话另只读核对隔离库中此前轮次的任务 1–4 仍为开启 | PASS | `evidence/r4-1-real-pg.txt` |
| R4-1 重启隔离 runner | 被测脚本的 `stop_pid` / `start_runner` / `check_workers` | 旧 pid 1960535 经归属核对后停止；新 pid 1970162，21:26:16 注册 LISTEN，加载的 `app.py` 为 `08a4aa5e…` | PASS | `evidence/r4-1-real-pg.txt` 第 13–16、552–568 行 |
| 回归 AC-1、AC-3（真实链路，新代码 runner） | `source /tmp/tradepulse-paper-e2e/env.sh && python -B scripts/e2e/paper_lifecycle_check.py --out evidence/r4-1-real-chain` | 144 项检查 0 失败，`RESULT: PASS`，exit 0，耗时 1146.3s。阶段计数 signals 0→1→2→2→3→3，plans/orders/fills/positions 0→0→0→0→1→1，shadow 恒 0，现金 10000→9928.5714288。P 零单且日志 `SIGNAL_BEFORE_TASK_ENABLED`，S 零单且日志 `SIGNAL_STALE`，R 零信号，F 唯一成交，复投 `changed=0 / unchanged=1` | PASS | `evidence/r4-1-real-chain-console.txt`、`evidence/r4-1-real-chain/paper_lifecycle_20261214T130629Z.json` |
| R4-2 / F-06 / AC-3 隔离约束 复现 | `bash .../iterations/003/evidence/review-container.sh`（修复前） | `mock rm target=replacement-id`，exit 1 | 红已确认 | `evidence/r4-2-review-container-before.txt` |
| R4-2 / AC-3 隔离约束（修复后） | 同命令 | exit 0，无任何 rm。脚本输出「归属记录的 ID 不是完整的不可变容器 ID，不按名称删除」 | PASS | `evidence/r4-2-review-container-after.txt` |
| R4-2 当轮替身测试 | `bash evidence/r4-2-stub-test.sh`（64 位十六进制 ID，三个替换注入时机） | PASS=107 FAIL=0，exit 0。正常清理时创建 ID、检查 ID、rm 目标三者相等；创建后替换登记的是创建返回的 A 而不是替换者 B，`up` 后续 exec 目标全为 A；删除前替换的 rm 目标仍是原 ID；`run` 输出非法时非零退出且之后无按名称操作 | PASS | `evidence/r4-2-stub.txt` |
| R4-2 真实 Docker 正向探针 | `bash evidence/r4-2-real-docker-probe.sh`（独立容器名、端口 55433、独立运行目录） | PASS=25 FAIL=0。`docker run -d` 原始输出为 64 位十六进制且与登记 ID 逐字符相等；`inspect` 返回「记录ID /容器名」；`cmd_down` 恰一条 `rm -f <ID>`、无按名称 rm；探针容器与匿名卷已清除，探针前后 `docker ps -a` 一致 | PASS | `evidence/r4-2-real-docker-probe.txt` |
| R4-2 旧替身（历史证据，未修改） | `bash .../iterations/003/evidence/r3-5-stub-test.sh`（修复后） | PASS=20 FAIL=4，exit 1：第 4、8 例共 4 条断言失败，第 9 例起中止。差异均属预期，见「偏离」 | 预期差异 | `evidence/r4-2-old-stub-after-change.txt` |
| R4-2 语法与帮助 | `bash -n scripts/e2e/paper_lifecycle_env.sh`、`--help` | 均 exit 0，帮助含不可变 ID 语义 | PASS | `evidence/r4-2-syntax.txt` |
| 回归：第 1、2 轮复现 | `review-r1-ordering.py`、`iterations/002/evidence/review-ordering.py` | `ordered [] delayed []`；三路均 `[(4,'SELL',13.0,11.667)]`；均 exit 0 | PASS | `evidence/r4-1-regress.txt` |
| 回归：策略时点与角色 | `test_strategy_runner_indicator_ctx.py`（SMA 第 3、5 根为 11/13、迟到正例、无未来数据）、`test_strategy_runner_role_sql.py` | 含于上述 39 passed 与全量 791 passed；主会话另单独复跑角色 SQL 与注册表共 6 passed | PASS | `evidence/r4-1-pytest-focused.txt`、`evidence/r4-1-python-full.txt` |
| 回归：Web | `node --experimental-strip-types --test tests/tradeFilters.test.ts tests/tradeFormat.test.ts tests/accountFilters.test.ts` | 33 pass / 0 fail，exit 0 | PASS | `evidence/r4-1-regress.txt` |
| 回归：Java 定向（可选） | 主会话于 19:56 在仓库外 `/tmp/pir-r3-build` 运行 `mvn -o -q -pl tradepulse-bootstrap -Dtest=SignalPlanPollerTest,SignalPlanPollerTradeBoundaryTest,SignalPlanPollerDeriveStopTargetTest,TradeTaskApiTest test` | 31+9+5+36=81 项 0 失败，exit 0。Java 源码本轮未改，`/tmp/pir-r3-build` 的 `src` 与 `pom.xml` 仍与工作区一致 | PASS | `evidence/r4-1-regress.txt` |

以上各行主会话均已亲自复跑或独立核对：评审脚本、定向与全量测试、新替身与旧替身、语法检查、第 1、2 轮复现、Web、Java 定向由主会话重跑；真实 PG 与真实链路的结论由主会话以只读 SQL 复核隔离库（五个标的共 12 行信号，全部 `PIRQ` 标的零计划、零订单，任务 1–4 仍开启），并核对四个隔离进程、外部 Java 进程与两个容器均未受影响。

补充说明：
- 可选检查（不在本轮验收标准内）：真实 Docker 正向探针与 Java 定向复跑。前者用于确认替身无法证明的真机输出格式，后者用于确认 Java 侧未受本轮影响。
- 未运行：shellcheck（环境未安装，以 `bash -n` 替代）；Python lint（仓库无配置）；PIR 3.0 检查器（运行环境缺 PyYAML，本批次为 2.3.0 旧协议，沿用人工核对）。

## 阶段进度

- 交付优先级 P0，涉及步骤 2（R4-1）与步骤 3 的隔离约束（R4-2）。本轮为缺陷修复 2 项，计划内新交付 0 项。
- 首次实测通过：
  - R4-2：替身 107 项与真实 Docker 探针 25 项各 1 次通过，无返修。
  - R4-1：评审脚本与新用例 1 次通过；主会话验收发现记账竞态与放弃日志缺口后返修 1 次，红→绿；真实 PG 复验 162 项与真实链路 144 项通过。
- 同级待办与恢复条件：AC-4（人工确认、风控拒绝、停用恢复、断线诊断、多桶隔离）依赖本轮建立的补扫基线，待 A 独立验收通过后派工；AC-5 至 AC-7 仍待全部 P0 通过后另派。
- 耗时（依据子智能体任务时长）：R4-2 实施 34.2 分钟、真机探针 6.0 分钟；R4-1 首次实施 67.0 分钟（与 R4-2 并行，含等待主会话验收）、验收后返修 19.5 分钟、隔离环境复验 72.7 分钟（其中端到端检查 19.1 分钟）。可明确归属缺陷修复的返工用时为 19.5 分钟；复验脚本自身的修正耗时无法从 72.7 分钟中精确拆分。

## 相对于提示词的偏离

- **找回缺口的是「补走」这一机制，不一定等到周期补扫**。提示词的关闭条件写「由正常补扫找回」。实现中通知前的补走与周期补扫共用同一个连续游标和同一个查询，谁先到就由谁找回：sweep-first 由周期补扫找回，notify-first 与 skipped 在第 5 根通知到达时即被补走，随后的周期补扫下界为 5、返回空。若此后再无通知，周期补扫同样能从下界 3 找回。
- **评审的容器复现脚本通过的原因**：脚本预设的记录 ID `owned-id` 不是完整的不可变 ID，新实现在格式校验处跳过而不删除，未走到按 ID 删除的路径。按 ID 删除的行为由当轮替身（64 位 ID）与真实 Docker 探针覆盖。
- **旧替身不再通过的用例多于提示词点名的第 4 例**：第 8 例同因（记录 ID 非完整十六进制，不再回退按名称删除）；第 9 例起中止，因为旧替身的 `run` 不输出 ID，新实现按要求停止且不回退为按名称继续。
- **新增了提示词未点名的三处行为**：重试上限 `SWEEP_MAX_ATTEMPTS`、补扫按标的隔离失败、每条及时通知多一次 `fetch_open_times_after` 查询。三者都是连续游标的必要配套，理由见「关键决策」。
- **真实 PG 复验脚本经过三次自身修正**（`active_keys` 未按用例限定、小表上的 EXPLAIN 断言、同账户同策略第二个交易触发 422），均属证据脚本缺陷而非产品缺陷。只保留了最终一次的证据，失败尝试的输出未保存。
- **隔离库留有失败尝试的对象**：任务 5–31 及对应账户、策略、标的、行情、信号。其中任务 5、6（`PIRQGGCORDEREDUSDT`、`PIRQGGCSKIPPEDUSDT`）仍为开启状态，归属那次尝试的随机用户，口令已不可得，无法经正式 API 停用。它们是隔离栈中的 PAPER 任务，标的只有 1 根行情、零信号，主会话只读核对全部 `PIRQ` 标的零计划、零订单。最终一次创建的任务 33–38 均已停用。
- **原始 runner 日志未保留**：`start_runner` 会清空 `runner.log`，17:04 启动的原 runner 的日志在复验脚本的第一次重启时被覆盖。`evidence/r4-1-runner-log-before-restart.txt` 是 21:06 启动的那个 runner 在最终一次重启前的日志，其中包含本轮端到端检查的行情通知记录。
- **端到端检查先于最终一次真实 PG 复验**：检查于 21:06–21:25 运行，最终复验于 21:26 运行，二者都在 20:11 定稿的 `app.py`（`08a4aa5e…`）上执行，期间源码未再改动。
- **主会话对证据做了一行掩码**：`evidence/r4-1-real-chain-console.txt` 第 9 行的一次性测试邮箱局部部分改为 `****`，与同文件 JSON 部分的掩码形式一致。
- **证据中的一处标题文案与实际不符**：`evidence/r4-1-real-pg.txt` 第 490 行写「默认，小表规划器选 Seq Scan」，但其下打印的默认计划已是 `Index Only Scan Backward using idx_candles_instrument_interval_time`；第 503 行的 note 以布尔值给出正确结论（默认计划使用 Seq Scan = False）。以计划输出与该 note 为准。
- **Java 定向复跑由主会话执行**：提示词的回归清单未点名 Java，本轮也未改 Java；复跑用于确认未受影响，结果抄录进证据。

## 未解决问题与风险

- **冷启动语义未改**：游标为空时首条通知直接把游标设为该 bar。runner 重启后，若首条通知先于补扫周期到达，停机期间的行情不会被补走。AC-4 的重启与断线恢复需要先确定这里的预期。
- **迟到重送仍会重新计算并再次尝试写入**：事件早于游标时执行器按设计重建并重发，行级去重依靠 `uq_signals_strategy`（真实 PG 实测重送两遍后行数不变），但会重复发出 `signal_created` 通知，不产生重复行或重复订单。
- **重试上限是信号丢失的另一个出口**：持续失败的 bar 在第 `SWEEP_MAX_ATTEMPTS` 次失败后被放弃，其信号丢失并有 ERROR 日志。默认 10 次在 30 秒补扫间隔下约 5 分钟，与 300 秒的信号新鲜度窗口相当；隔离栈使用 3 秒间隔，约 30 秒。
- **通知路径的成本变化**：每条比游标新的通知多一次 `fetch_open_times_after` 查询（命中 `idx_candles_instrument_interval_time`）。及时路径下每根 bar 仍只执行一次 `handle_candle`。
- **`status` 仍按名称展示归属**：`cmd_status` / `report_container_ownership` 是只读展示，未改为按 ID，输出在名称被替换时会显示 ID 不一致，但不影响 `down` 的判定。
- **隔离环境现状**：隔离栈仍在运行供评审复验，runner 已是修复后代码（pid 1970162），`status` 结论 healthy。隔离库中留有上文所述的失败尝试对象，另有第 1 轮遗留的已停止容器 `pir-r1-pg-round1` 与宿主上既有的 25 个悬空卷，本轮均未触碰。结案后应执行 `scripts/e2e/paper_lifecycle_env.sh down`（届时按不可变 ID 删除容器）并清理 `/tmp/pir-r3-build`。
- **外部改动仍在工作区**：`runtime/python/tradepulse_runtime/chart_compute.py` 与外部 Java 进程（pid 1745453，使用仓库 `target` 下的 jar）沿用第 3 轮记录，本轮未触碰。本轮未在仓库内执行打包，仓库 `target/*.jar` 的时间戳仍为 17:24:16。
- **实盘相关待定事项不变**：目标交易所与产品、测试授权与测试资产、AC-4 反向平仓在多订阅或多资金桶下的授权范围，仍见 `state.yaml` 的 `open_questions`。

## 建议评审重点

1. 复核 `app.py` 中 `_process` 与 `_advance` 的记账规则在补扫与监听并发时是否保持「游标只跨越已完成的 bar」这一不变量，以及 `test_failure_bookkeeping_survives_concurrent_cursor_advance` 所构造的交错是否足以代表真实并发。
2. 复核重试上限的取舍：默认值、`n is None` 也计入次数、放弃后不再重试且仅在游标越过前留有记账。进程重启后记账不保留。
3. 复核冷启动跳转语义与 AC-4 重启恢复的关系，确认是否需要在派 AC-4 前先定义预期。
4. 复核 `paper_lifecycle_env.sh` 中三处保守取舍：`docker run` 输出不是完整 ID 即停止、原容器被改名时不删除、`PG_REF` 为空时退回名称。
5. 复核隔离库中残留的开启任务 5、6 是否需要在评审前处置，以及原 runner 日志被覆盖对第 3 轮证据的可复核性有无影响。
