# 实施报告

## 状态
COMPLETED

## 摘要

第 3 轮修复第 2 轮评审的 5 项缺陷（R3-1 / F-01 日历收盘边界、R3-2 / F-02 乱序多发、R3-3 / F-05 写失败漏发、R3-4 / F-03 成交验收、R3-5 / F-06 隔离栈清理归属），并回归 AC-1 与 F-04。

- **R3-1（P0）**：`SignalPlanPoller.barClosedAt` 改用仓库统一 UTC 日历时钟 `ChartBarClock.closeTime`（1M 走 plusMonths、1y 走 plusYears），删除固定 30/365 天近似；`bar_time` 空与未知周期仍回退 `createdAt`。新增 `Clock` 注入（仅作用于 `pollOnce`），用固定时钟覆盖「3 月 1 日 00:01 开启后补二月线」场景：零计划、零影子、零订单，游标前进；31 天月与闰年合法信号可通过。
- **R3-2（P0）**：`run_on_bar_window` 快路径新增前驱门：仅当 `previous_open_time`（事件在窗口内的前一根）与 `last_open_time` 一致时才增量执行，否则重建历史。1,2,3,5,4 通知不再以第 3 根状态处理第 5 根，只在第 4 根 SELL。
- **R3-3（P1）**：`engine.handle_candle` 在 `db.insert_signals` 失败时对本事件产出信号行的策略 `invalidate_live_state` 置脏并重抛；重试同事件重建并恰发一条，之后重复通知命中同时间早退，不重复累计。
- **R3-2 增量（同轮验收发现）**：`handle_candle` 本地把窗口截断到事件 bar（不再仅依赖 `fetch_bars(up_to=...)`）。即使调用方忽略 `up_to` 返回未来 bar，指标、区域、HTF 与 warmup 重放也不会读到事件之后的数据。
- **R3-4（P1）**：`paper_lifecycle_check.py` 增加阈值复位段 R（close=90 < SMA3≈103.667，零信号），使 F（close=112，SMA3≈104.333）成为复位后首次有效新鲜上穿；复投前后成对记录并逐项比较成交总量、订单 ID、计划 qty、持仓数量与桶归属、资金桶 `publicId/ordersCount/usedAmount`、现金；缺字段或归属不符即失败。新增订阅 ACTIVE / 执行模式 PAPER / 账户与桶归属断言。
- **R3-5（P1）**：`paper_lifecycle_env.sh` 引入 `ownership.env` 归属记录（容器名+ID+是否本脚本创建；进程 pid+starttime+cmdline 片段）。`down` 只在三项吻合时删除容器；`stop_pid` 在 starttime 或 cmdline 不符时判定 PID 复用/非本脚本进程，不发送信号。脚本末尾改为可 source（供替身测试），`main` 仅在直接执行时调用。

## 工作区与基线
- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`be198625602b82572dfd27949afd4f08a233f338`（分支 `features/261213-trend-smc-full-chain`）
- 当前版本：`be198625602b82572dfd27949afd4f08a233f338`（未提交；三轮改动均在工作区）
- 已有未提交文件：三个未跟踪截图目录 `gui-test-screenshots/`、`gui-test-screenshots-r2/`、`gui-test-screenshots-r11/`（归属未知，排除在本批范围外），以及本批次 PIR 文档；另有一处非本批外部改动 `runtime/python/tradepulse_runtime/chart_compute.py`（见「未解决问题与风险」，未纳入本批归属、未回退）
- 本任务负责的修改文件：见下表 15 个（第 1 轮 5 + 第 2 轮 10 个中，本轮续改 5 个；其余 8 个沿用前两轮字节未变）
- 生成的 PIR 文档：`plan.md`、`implementation-prompt.md`、`implementation-report.md`（第 1 轮）、`review-report.md`（第 1 轮评审）、`iterations/002/`（第 2 轮派工、报告、评审、证据）、`iterations/003/repair-prompt.md`（本轮派工）、`iterations/003/implementation-report.md`（本文件）、`iterations/003/evidence/`（本轮证据）、`state.yaml`

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `runtime/python/tradepulse_runtime/strategy_runner/engine.py` | 第 1 轮 `up_to`/warmup；第 2 轮 `run_on_bar_window`；本轮：事件下标截断窗口、前驱 `previous_open_time`、`insert_signals` 失败后 `invalidate_live_state` | `78e8373e3fba736037ce9585339bc80b21736a5de6581ef513e11fa83cf83acb` |
| `runtime/python/tradepulse_runtime/strategy_runner/executor.py` | 第 2 轮活状态；本轮：`previous_open_time` 前驱门、`invalidate_live_state`、脏重试安装条件 `>=`、三类 debug 原因 | `7ffc430abc2b0d5ae48e27b341b1529cd3008b8922b0b68b63bbad0eca494506` |
| `runtime/python/tests/test_strategy_runner_event_order.py` | 第 2 轮 8 用例；本轮 +7：跳过已入库 bar 重建、第 6 根一致、写失败重试恰一条、多策略重算、通知与补扫交错、前驱门原因、窗口截断防御（共 15） | `b15c5c78c246f74814d986ba1187f83e01f622bb8c4e2d7fb3eb5f67af1589dc` |
| `scripts/e2e/paper_lifecycle_check.py` | 第 2 轮 88 项；本轮：R 阈值复位段、复投前后成对快照（19 字段）、订阅 ACTIVE/PAPER/归属断言、时间线改为 B+15m、离线全流程模拟与 4 反例（1860 行） | `128ba15d9542f656335982277b6c2a3fe0cb53d54f19e4d6affebbc25202e0bc`（交付版；真实链路首次运行时为 `183ddc36…`，见自验表注） |
| `scripts/e2e/paper_lifecycle_env.sh` | 第 2 轮启停；本轮：`ownership.env` 归属记录、容器 ID 与 `created_by_script` 判定、进程 starttime+cmdline 判定、可 source | `9058fb7528acdb21fb9540560478d6e4cdd03cdc93168fa46469b3e2a0e80b30` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java` | 第 2 轮新鲜度/生效时间守卫；本轮：`barClosedAt` 改日历时钟、`Clock` 注入、删除 `intervalSeconds` | `c9e788ec147376a34e533fa9ea65be159042557de7b7dfb8db2f3821533dd0d6` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTradeBoundaryTest.java` | 第 2 轮 6 用例；本轮 +3：日历纯函数（28/31 天月、闰年、跨年、未知周期）、补二月线被拒、31 天月通过（共 9） | `625f215a90bc058649d140841ed4f87c00f6059bd85242eb13f582556b399487` |
| `runtime/python/tradepulse_runtime/strategy_runner/app.py` | 第 2 轮游标只前移；本轮未改 | `83957dd2f41fc52d9ba75139303187f91905bd731d882ed878e30076e33dfc2e` |
| `runtime/python/tradepulse_runtime/strategy_runner/db.py` | 第 1 轮 `fetch_bars(up_to=)`；本轮未改 | `8424e4654e012c20aab335295a863675eda552b9a37c6ab9188757766a37398a` |
| `runtime/python/tests/test_strategy_runner_indicator_ctx.py` | 第 1/2 轮前视用例与适配；本轮未改 | `37c3d482318d3e63e2ea55f95f158390680701e238aa25cd01ad79c5e78f3c2a` |
| `runtime/python/tests/test_strategy_runner_role_sql.py` | 第 2 轮列级权限 5 用例；本轮未改 | `f5a86cf929725c18bf680613f9dd022d6eb04ceeaf91555ea55eddd9f5c8e2ff` |
| `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` | 第 1/2 轮授权收窄；本轮未改 | `ac6c90f3a988c091b6fcb7b9cdf0cc27bd6086d4964e6f4cb86af74d166c0db8` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/repo/TradeTaskLogRepository.java` | 第 2 轮 `findLatestEnabledAt`；本轮未改 | `c97689ace7885624a59c6061b16b0fd1d6022eb450aec2369492e803daa9fdf8` |
| `tradepulse-bootstrap/src/main/resources/application.yml` | 第 2 轮注释；本轮未改 | `614d2a5ba678f85063f26401f6eeb0cad8a196de4e3c4385252e56abe5feee0d` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTest.java` | 第 2 轮夹具适配；本轮未改 | `a9da26a1f03138a70a2193a4446288871c35a40313e5e5f4cddaa60c4c32b86e` |

## 关键决策

- **日历时钟复用而非新增算法**：`barClosedAt` 直接调用 `ChartBarClock.closeTime`，与图表收盘（`plusMonths`/`plusYears`）同源，避免两处口径漂移。`bar_time` 空与未知周期回退 `createdAt` 保持旧行为。
- **用注入时钟而非 sleep 测边界**：`pollOnce` 的「现在」改为 `clock.instant()`，测试固定时钟即可复现「开启后补算已收盘旧 bar」，无需等待真实月份。
- **前驱门判据用「窗口内前一根」而非「上次处理时间小于事件」**：只有持久化前驱等于 `last_open_time` 才能证明策略看过所有中间 bar；时间比较无法发现「通知跳过已入库 bar」。
- **写失败置脏而非回滚状态**：`on_bar` 可能已有模块级副作用，batch 写失败后无法精确回滚；置脏让下次重试重建，语义安全且幂等。
- **本地截断窗口**：`fetch_bars(up_to)` 是取数优化，不是安全边界。引擎自己把 `bars` 截到事件，指标、区域、HTF、warmup 全部受益。
- **归属记录保守优先**：容器归属记录首次写入后不自动改写；ID 变化时「不接管」并保留记录，避免误删别人的容器。进程在 starttime 不符时清理记录（可判定复用），cmdline 不符时保留现场供人工核对。
- **构建在仓库外**：`/tmp/pir-r3-build` 构建新 jar（16:50:34；`src`、`pom.xml` 与工作区逐字节一致，交接前复核），本批未在仓库内执行打包、未写仓库 `target/*.jar`。仓库 jar 在本批执行期间被外部流程覆盖，已不是 12-12 21:21 那份，见「未解决问题与风险」。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R3-1 / F-01 / AC-3 日历收盘边界 | 修复前 `mvn -o -q -pl tradepulse-bootstrap -Dtest=SignalPlanPollerTradeBoundaryTest test` | 9 项中 3 项红：`1M 2026-02-01` 期望 `03-01` 实得 `03-03`；场景 A 旧实现建出 1 条计划；场景 B 旧实现 0 条计划 | 红已确认 | `evidence/r3-1-red.txt` |
| R3-1 / F-01 / AC-3 修复后日历口径与交易边界 | 同命令 + `SignalPlanPollerTest`/`DeriveStopTarget`/`TradeTaskApiTest` | 31+9+5+36 = **81 tests, 0 failures**；日历表 5m/28 天月/31 天月/闰年 2 月/跨年/闰年 1y/未知周期全部符合；3-01 补二月线零计划零影子零订单且游标前进；3-15 开启的 31 天月线恰 1 条计划 | PASS | `evidence/r3-1-java-focused.txt` |
| R3-1 回归：后端全量 | `mvn -o -pl tradepulse-bootstrap test` | **1025 tests, 0 failures, 0 errors, 0 skipped；BUILD SUCCESS** | PASS | `evidence/r3-1-java-full-suite.txt` |
| R3-1 独立复跑 | 主会话执行同一条定向命令 | exit 0；36+9+5+31 = 81 全绿 | PASS | 本报告记录（命令与 surefire 计数） |
| R3-2 / F-02 / AC-2 通知跳过已入库 bar 不得多发 | `runtime/python/.venv/bin/python -B pir/.../iterations/002/evidence/review-ordering.py`（修复前） | `delayed [(5,'SELL',13.0,10.333), (4,'SELL',13.0,11.667)] retry []`，AssertionError，exit 1 | 红已确认 | `evidence/r3-2-red.txt` |
| R3-2 / AC-2 顺序/乱序/重试三路一致 | 同命令（修复后） | `ordered/delayed/retry` 均为 `[(4,'SELL',13.0,11.6667)]`，exit 0 | PASS | `evidence/r3-2-green.txt` |
| R3-2 / AC-2 真实链路乱序与迟到 | 新 jar + 真实签名摄入 + 真实 runner：A 序列 0,1,2,4,5,3；B 序列 0,1,2,3,5,4 | A `got=[] 信号总数=0`；B `got=[(4,'SELL')]`；两标的计划/订单/成交/持仓/影子均 0；`RESULT: PASS` | PASS | `evidence/r3-2-real-chain-late.txt` |
| R3-2 增量：未来 bar 不得进入 warmup 与指标 | 新用例（`fetch_bars` 替身忽略 `up_to`） | 旧实现红：第 3 根 `n_bars=5, warmup_max_before=4, sma=12.0`；修复后：第 3 根 `n_bars=3, sma=13.0`，第 4 根 `n_bars=4, warmup_max_before=3`，第 5 根正常 | PASS | `evidence/r3-2-truncation-red.txt` |
| R3-3 / F-05 / AC-2 写失败重试恰一条 | `review-ordering.py` 的 `retry` 段 + 新用例 | 首次 insert 抛错后重试恰 1 条第 4 根 SELL；再重送不新增；两策略同事件各自恰 1 条 | PASS | `evidence/r3-2-green.txt`、`evidence/r3-2-r3-3-pytest-focused.txt` |
| R3-2/R3-3 回归：事件序测试 | `pytest -q runtime/python/tests/test_strategy_runner_event_order.py` | **15 passed** | PASS | `evidence/r3-2-r3-3-pytest-focused.txt` |
| R3-2/R3-3 回归：Python 全目录 | `cd runtime/python && env -u PG_DSN .venv/bin/python -B -m pytest -q -p no:cacheprovider tests` | **775 passed, 20 skipped**（主会话最终复跑同结果；含上述越界文件 `chart_compute.py` 再次确认 775 passed） | PASS | `evidence/r3-2-python-full.txt` |
| 回归：第 1 轮复现脚本 | `runtime/python/.venv/bin/python -B pir/.../evidence/review-r1-ordering.py` | `ordered [] delayed []`，exit 0 | PASS | `evidence/r3-2-r1-regression.txt` |
| R3-4 / F-03 / AC-3、AC-1 复位段与两侧快照 | 静态自检（替身）`python -B evidence/r3-4-selfcheck.py` | `RESULT: PASS (3/3)`；时间线 SMA P=103.667/S=107/R=103.667/F=104.333；订阅证据含 6 字段；快照 19 字段齐全；4 类缺字段/归属不符负例均失败 | PASS | `evidence/r3-4-selfcheck.py`、`evidence/r3-4-selfcheck.txt`（主会话对交付版脚本复跑：`RESULT: PASS (3/3 groups)`，`checks=19`） |
| R3-4 / AC-3 真实链路：零单 → 复位 → 唯一成交 → 复投 | 新 jar（仓库外构建）+ `source /tmp/tradepulse-paper-e2e/env.sh && python -B scripts/e2e/paper_lifecycle_check.py --out ...`，B=`2026-12-14T09:10:00Z` | **138 项检查 0 失败，RESULT: PASS，exit 0**；阶段表 signals 0→1→2→2→3→3、plans/orders/fills/positions 0→0→0→0→1→1、shadow 恒 0、cash 10000→9928.5714288（复投后不变）；P 零单且日志 `SIGNAL_BEFORE_TASK_ENABLED`（bar 收盘 09:10:00 早于生效 09:10:02）；S age=320s 零单且日志 `SIGNAL_STALE`；R 零信号零单（signals 保持 2、checkpoint latestOpenTime==R open）；F 唯一 FILLED，signal payload `sma=104.33333333333333`（≈(111+90+112)/3，证明含 R 且复位后首次上穿）；复投 `changed=0/unchanged=1`，复投前后 19 字段零差异（成交总量 1.2755102、桶 ordersCount 1、桶 usedAmount 142.8571424、现金 9928.5714288、持仓桶归属一致）。**注意：该次运行使用的是脚本 17:03 版本（1412 行，sha256 `183ddc36…`），交付版为 17:28 版本（1860 行，sha256 `128ba15d…`）** | PASS（对应 17:03 版脚本） | `evidence/r3-4-green-console.txt`、`evidence/r3-4-green/paper_lifecycle_20261214T090507Z.json` |
| R3-4 交付版脚本离线全流程模拟 | `evidence/r3-4-simulate.py`（替身后端，含 baseline + 4 反例） | baseline `exit 0, checks=142, failed=0`；4 个反例分别仅触发目标断言失败（去掉 R 段、复投重复成交、订阅保持 PAUSED、桶归属不符），`NEGATIVE-CHECK: PASS` | PASS | `evidence/r3-4-static.txt`、`evidence/r3-4-simulate.py` |
| R3-4 交付版脚本真实链路重跑 | 同一仓库外 jar 与隔离栈（Java pid 1724887），脚本 sha256 `128ba15d…`（运行前记录于 `/tmp/plc-version-at-run.txt`，运行后复核未变） | **144 项检查 0 失败，RESULT: PASS，exit 0**，`durationSec=1030.0`；阶段表 signals 0→1→2→2→3→3、plans/orders/fills/positions 0→0→0→0→1→1、shadow 恒 0、cash 10000→9928.5714288（复投后不变）；P 零单且日志 `SIGNAL_BEFORE_TASK_ENABLED`（17:35:05）；S age=320s 零单且日志 `SIGNAL_STALE`（17:45:21）；R 零信号零单（signals 仍为 2）；F 唯一 FILLED（signal id=7，payload `sma=104.33333333333333`）；复投 `changed=0/unchanged=1`，19 字段零差异（成交总量 1.2755102、名义额 142.8571424、桶 ordersCount=1、usedAmount=142.8571424）；方向 BUY/LONG、fee=0、margin=71.4285712=名义额/杠杆 2、`cash_after==cash_before−margin`、stop=104.16、target=135.52。比离线 142 项多出的 2 项是 `JAVA_LOG_PATH` 门控的日志原因码断言 | PASS | `evidence/r3-4-green-final-console.txt`、`evidence/r3-4-green-final/paper_lifecycle_20261214T093325Z.json` |
| R3-5 / F-06 / AC-3 隔离清理归属 | `bash evidence/r3-5-stub-test.sh`（主会话复跑） | 13 用例 `PASS=50 FAIL=0`；无记录/复用/ID 不符均不 rm；一致时恰一次 `rm -f`；陈旧 PID 与 cmdline 不符不 kill；完全匹配 TERM 生效；重复 down 幂等 | PASS | `evidence/r3-5-stub.txt` |
| R3-5 语法与帮助 | `bash -n` 与 `--help` | exit 0；帮助文案为新语义 | PASS | `evidence/r3-5-stub.txt` |
| 回归：Web | `cd apps/web && node --experimental-strip-types --test tests/...` | `# pass 33 / # fail 0`（三轮一致） | PASS | 本报告记录 |
| 回归 AC-1 | 同一真实链路脚本：正式 API 建账户/指标/策略/交易，enable 后核对 | 账户 `08ec6034…`（CRYPTO/PAPER/BINANCE/现金 10000）、指标 ACTIVE overlay/warmup=3、策略 v1 源码 sha256 一致、交易默认 OFF→RUNNING；订阅 `1a56d914…` 由 PAUSED/OFF 转 **ACTIVE/PAPER** 且 accountPublicId、allocationPublicId 指向本次对象；资金桶 `83bddb46…` ACTIVE；`GET /trade-tasks` 详情 RUNNING、桶一致、ordersCount=0 | PASS | `evidence/r3-4-green-console.txt`、`evidence/r3-4-green/paper_lifecycle_20261214T090507Z.json`；交付版重跑同样全部通过（账户 `6f4726e8…` CRYPTO/PAPER/ACTIVE、订阅 `a902b6e2…` PAUSED/OFF → ACTIVE/PAPER、资金桶 `5517243a…`、交易 `bcedf655…` OFF → RUNNING）：`evidence/r3-4-green-final-console.txt` |

## 阶段进度

- **交付优先级**：P0（R3-1、R3-2）+ P1（R3-3、R3-4、R3-5），回归步骤 1（AC-1）与 F-04。
- **首次实测通过**：
  - R3-1：红 3 项 → 修复 → 定向 81 项绿，1 轮通过。
  - R3-2/R3-3：红（复现脚本 exit 1）→ 修复 → 绿（exit 0、15 passed），1 轮通过；随后验收发现窗口截断缺口，同轮补防御与用例，1 轮通过。
  - R3-4：静态自检 1 轮通过；真实链路 1 轮通过（138/138，含 R 复位段与复投 19 字段零差异）；交付版脚本重跑 1 轮通过（144/144）。
  - R3-5：替身 13 用例 1 轮通过；真实 `up`/`down` 归属路径在隔离栈启动与后续清理中实际生效（容器记录 `created_by_script=1`、进程 starttime/cmdline 均记入 `ownership.env`）。
- **真实链路时间线（首次运行，17:03 版脚本）**：B=`09:10:00Z`；enable=`09:10:02Z`；P(110) 09:05–09:10 开盘、开启前收盘 → 被生效时间拦截；S(111) 09:10–09:15，17:20:24 投递时 age=320s → 陈旧拦截；R(90) 09:15–09:20，同一批投递 age=20s → 零信号（阈值复位）；F(112) 09:20–09:25，17:25:20 投递 age≈20s → 唯一 FILLED，sma=104.3333；复投 changed=0/unchanged=1，复投前后 19 字段零差异。总耗时 1231.5s。
- **交付版脚本重跑时间线（最终证据）**：B=`09:35:00Z`；enable=`09:35:02Z`；P 于 17:35:02 投递 → 被生效时间拦截（日志 17:35:05 `SIGNAL_BEFORE_TASK_ENABLED`）；S+R 于 17:45:20 投递（S age=320s → `SIGNAL_STALE`；R age=20s → 零信号）；F 于 17:50:20 投递 → 唯一 FILLED；复投 `changed=0/unchanged=1`。`durationSec=1030.0`。
- **同轮返工**：R3-2 的窗口截断属主会话验收提出的增量（非评审原缺陷），回派同一实施者修复后复验通过，计 1 次修复。
- **整批后续**：AC-4 运行控制与故障诊断待派工；AC-5–AC-7 实盘待全部 P0 通过后另派。
- **回归命令与结果**：Python 775 passed / 20 skipped；Java 1025 tests 0 失败；Web 33 passed。

## 相对于提示词的偏离

- 提示词 R3-1 要求「复用一致的日历时钟」；实现直接调用 `ChartBarClock.closeTime` 并删除 `intervalSeconds`，未保留近似映射，属收紧而非偏离。
- 提示词 R3-2 要求「比较事件查询窗口、已处理前驱与模块 previous_sma」；实现以「持久化前驱是否等于上次处理」作为唯一增量条件，并在引擎侧截断窗口，两处均在要求范围内。
- 提示词 R3-4 描述 F 为 `B+10m`；为容纳阈值复位段 R，时间线整体后移一个 bar（S/R 在 `B+10m+20s` 投递，F 在 `B+15m+20s` 投递），预计耗时相应增加至约 16–21 分钟。
- R3-5 额外把脚本改为可 source（末尾 `main` 受 `BASH_SOURCE` 保护），以满足替身测试；未改变直接执行行为。

## 未解决问题与风险

- **工作区出现一处非本批改动**：`runtime/python/tradepulse_runtime/chart_compute.py` 于 2026-12-14 17:24 被外部修改（新增可选参数 `record_object_history`/`recordObjectHistory` 与 `objectHistory` 输出，默认 `False`）。该文件不在本批 15 个负责文件、也不在派工范围，本批实施者未触碰；仓库内暂无其他代码消费该字段。已保留现场、未回退，建议评审确认其归属；若属他人并行工作，请勿以本批名义合并。来源已只读核实：该文件与独立克隆 `/root/workspace/projects/trade-pulse-deploy`（分支 `merge/track-ab-20261212`，HEAD `5476c80`）中的同名文件逐字节一致，写入时间 17:24:16.674。
- **同一次外部操作替换了仓库 jar 并启动了新的 Java 进程（非本批行为）**：`tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar` 于 17:24:16.671 被替换为 `trade-pulse-deploy` 克隆 17:23:31 构建的产物（66,640,603 字节）；一个外部 Java 进程（pid 1745453，`java -Xms1g -Xmx6g -jar <仓库 jar>`，工作目录为本仓库）于 17:24:15 启动，其打开的正是这份文件。该 jar 含该分支的 `recordObjectHistory` 相关类，不含本批第 2/3 轮的 Java 修复（`SignalPlanPoller` 无 `ChartBarClock`/`useClock`，`TradeTaskLogRepository` 无 `findLatestEnabledAt`），与本批改动尚未提交的现状相符。本批隔离栈使用独立端口、独立库和仓库外 jar（pid 1724887），证据不受影响。
- **重放成本不变**：迟到/脏状态重建仍按窗口重放（`BARS_WINDOW=300`），策略多时 30s 预算可能触顶；本轮未优化。
- **计划 createdAt 与注入时钟**：R3-1 场景 B 只断言计划存在，不断言自动执行，因为 `dispatchPendingPlans` 的年龄过滤使用真实时间；生产路径不受影响。
- **归属记录保守策略**：`up` 时容器 ID 变化不接管，`down` 因此跳过删除；需要人工确认后清理。这是有意为之。
- **隔离栈仍在运行**：`tradepulse-paper-e2e-pg`（55432）、Java 18080（`/tmp/pir-r3-build` 构建）、runtime 18091、runner、executor 均在运行，供评审复验；结案后应 `scripts/e2e/paper_lifecycle_env.sh down` 并清理 `/tmp/pir-r3-build`。
- **构建副本**：`/tmp/pir-r3-build` 的 `src`、`pom.xml` 与工作区逐字节一致（交接前复核）；评审如自行构建，请同样在仓库外进行，不要覆盖仓库 `target/*.jar`，也不要用该目录下的 jar 复验本批——该路径现由外部部署流程使用。

## 建议评审重点

1. 复核 `barClosedAt` 的日历换算与回退分支，确认未知周期/空 `bar_time` 不会重新引入 P0。
2. 复核前驱门：`previous_open_time` 取「截断后窗口倒数第二根」是否在所有通知/补扫路径上都成立，以及脏重试安装条件 `event_time >= last_open_time` 的幂等语义。
3. 复核 `invalidate_live_state` 的锁顺序与死锁风险（先 `_cache_lock` 收集 key，再逐 key 加锁）。
4. 复核 R3-4 的复投前后 19 字段比较是否覆盖评审要求的全部项，以及 R 复位段的「R 无信号」断言是否可被绕过。
5. 复核 R3-5 的归属判定是否在所有分支上都避免了误删/误停，尤其是 `up` 重复执行与容器 ID 变化的组合。
