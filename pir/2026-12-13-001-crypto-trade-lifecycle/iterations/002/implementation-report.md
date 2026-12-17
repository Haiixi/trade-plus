# 实施报告

## 状态
COMPLETED

## 摘要

第 2 轮修复评审指出的 3 项必达缺陷（R2-1/AC-3、R2-2/AC-2、R2-3/AC-3），并处理评审补充项 F-04；全部在隔离环境用新构建（仓库外 jar）与真实业务入口取得当次实测证据，AC-1 回归通过。

- **R2-1 开启后的自动下单边界（P0）**：`SignalPlanPoller` 改按 **bar 收盘时点** 判定新鲜度（此前用 `createdAt`，runner 补算历史行情时写库时间永远是「刚刚」，导致开启前收盘的旧 bar 通过），并新增 **交易生效时间边界**：最近一次 `ENABLED`/`RESUMED` 日志时间（无则回退交易 `createdAt`），晚于该时刻收盘的 bar 才允许建计划 / 记影子 / 反向平仓。真实链路验证：开启前 2 秒收盘且完全新鲜的行情触发 `SIGNAL_BEFORE_TASK_ENABLED` 拦截（零单），陈旧行情触发 `SIGNAL_STALE`（零单），新鲜行情恰好一单。
- **R2-2 乱序和重复下的策略状态（P1）**：`executor.py` 新增 `run_on_bar_window`，按 `(strategy, digest, instrument, interval)` 维护事件有序的活状态：clean 重复通知直接跳过（不重复累计）、顺势按时通知走增量快路径、迟到/脏状态在 scratch 命名空间重放历史后安装，保持策略语义（模块级 `on_bar` 状态、`run_on_bar` 契约不变）；`app.py` 游标只前移。评审复现脚本在第 1 轮状态 `exit=1`、当前 `exit=0`；真实签名摄入 + 真实 runner 下评审场景零信号、迟到正例恰好 1 条 SELL。
- **R2-3 可复做的一次跨阈值成交（P1）**：新增 `scripts/e2e/paper_lifecycle_check.py`（仅走 HTTP，88 项断言）与 `paper_lifecycle_env.sh`（一键启停隔离栈）。在旧未修复栈实跑 **红灯复现**（`零单：plans=1 orders=1`）；换新 jar 后 **绿灯 88/88 通过**：P 零单 → S 零单 → F 恰好一单 FILLED → 复投 `changed=0/unchanged=1` 且计数、持仓、现金完全不变；金额核对（entry/qty/stop/target、fill 数量价格费用、持仓均价与数量、保证金、现金 = 初始 − 保证金、资金桶 usedAmount = 持仓名义额）全部通过。
- **F-04（P1，评审补充）**：`runtime_sandbox` 对 `signals` 收窄为 `INSERT` + **冲突键列级 SELECT**，脚本先 `REVOKE` 旧整表 SELECT 再授权（幂等）；真实库验证全新安装、遗留宽授权、重跑收窄三态均正确，`payload`/`SELECT *` 被拒。
- **AC-1 回归**：库内直证交易 `enabled=t`/`AUTO`、订阅 `ACTIVE`、资金桶 1000 `ACTIVE`、执行模式 `AUTO` 且 `acknowledged_risk=t`；计划 / 订单 / 持仓的 `allocation_id` 与 `trade_task_id` 全部指向本交易。

## 工作区与基线
- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`be198625602b82572dfd27949afd4f08a233f338`（分支 `features/261213-trend-smc-full-chain`，与第 2 轮派工 HEAD 一致）
- 当前版本：`be198625602b82572dfd27949afd4f08a233f338`（未提交；两轮改动均在工作区）
- 已有未提交文件：三个未跟踪截图目录 `gui-test-screenshots/`、`gui-test-screenshots-r2/`、`gui-test-screenshots-r11/`（归属未知，排除在本批范围外），以及本批次 PIR 文档
- 本任务负责的修改文件：见下表 15 个（第 1 轮 5 个 + 本轮 10 个）
- 生成的 PIR 文档：`plan.md`（既有）、`implementation-prompt.md`（既有）、`implementation-report.md`（第 1 轮）、`review-report.md`（A）、`iterations/002/repair-prompt.md`（A）、`state.yaml`（更新）、`iterations/002/implementation-report.md`（本文件）、`iterations/002/evidence/`（16 份）

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `runtime/python/tradepulse_runtime/strategy_runner/db.py` | 第 1 轮：`fetch_bars` 新增 `up_to` 截止（本轮未改） | `8424e4654e012c20aab335295a863675eda552b9a37c6ab9188757766a37398a` |
| `runtime/python/tradepulse_runtime/strategy_runner/engine.py` | 第 1 轮 `up_to=event_ot`；本轮改为 `run_on_bar_window(...)` + 惰性逐前缀 `_warmup_ctxs`（每步独立 `make_indicator_fn` 与 `core_resample_bars`） | `1e0ad4bb070363129ad6cf1e581662db58fae83b5a8e67ef3fa0635c4cf4f0f1` |
| `runtime/python/tradepulse_runtime/strategy_runner/executor.py` | 本轮新增 `_LiveState`/`_live_states`/`_live_locks`、`_run_timed`、`_parse_event_open_time`、`_event_key`、`_rebuild_namespace`（单 pool、exec 前导 + 源码、逐步超时、总预算 `STATE_REBUILD_TIMEOUT_SEC`=30）与 `run_on_bar_window`；`clear_module_cache()` 同时清状态缓存 | `22655e4a4a8ebf1a84eefce7c9040644c804081ab18b01c10b06147050efd156` |
| `runtime/python/tradepulse_runtime/strategy_runner/app.py` | 本轮游标只前移（`ot > current`），datetime 输入归一为 UTC | `83957dd2f41fc52d9ba75139303187f91905bd731d882ed878e30076e33dfc2e` |
| `runtime/python/tests/test_strategy_runner_indicator_ctx.py` | 第 1 轮 4 个前视用例；本轮两处适配（独立回放第 5 根前 `clear_module_cache()`；memo 用例只统计 `len(bars)==5` 的调用） | `37c3d482318d3e63e2ea55f95f158390680701e238aa25cd01ad79c5e78f3c2a` |
| `runtime/python/tests/test_strategy_runner_role_sql.py` | 第 1 轮授权断言；本轮重写为「signals 无表级 SELECT、列级 SELECT 恰好等于 `db.py` 的 `ON CONFLICT` 冲突键、REVOKE 先于授权、`db_name` 默认」5 个用例 | `f5a86cf929725c18bf680613f9dd022d6eb04ceeaf91555ea55eddd9f5c8e2ff` |
| `runtime/python/tests/test_strategy_runner_event_order.py` | 本轮新增 8 个用例：评审场景、迟到正例、重复不累计、迟到不污染后续、快/慢路径调用次数、双标的状态隔离、游标单调、重建超时 | `67078e40563b1389438852d426def9595b75b38e6ca0a0bfde7ed67e52768b60` |
| `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` | 第 1 轮补 `custom_indicators`/`zones`/`signals` 授权；本轮 `signals` 收窄为 `INSERT` + 冲突键列级 SELECT，加 `REVOKE`，`db_name` psql 变量化 | `ac6c90f3a988c091b6fcb7b9cdf0cc27bd6086d4964e6f4cb86af74d166c0db8` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java` | 本轮：注入 `TradeTaskLogRepository`；`handleSignal` 先算 `barClosedAt` 判陈旧（`SIGNAL_STALE`），再在 resolveContext 后判交易生效时间（`SIGNAL_BEFORE_TASK_ENABLED`），两条守卫都在任何副作用之前 return；新增 `resolveTaskEffectiveAt`、`static barClosedAt`、`intervalSeconds` | `3430208d10546c1339c170a6988448cf71d39069b0a5cbc1e28da975d101392a` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/repo/TradeTaskLogRepository.java` | 本轮新增 `@Query` `findLatestEnabledAt`（MAX(createdAt)，event ∈ ENABLED/RESUMED） | `c97689ace7885624a59c6061b16b0fd1d6022eb450aec2369492e803daa9fdf8` |
| `tradepulse-bootstrap/src/main/resources/application.yml` | 本轮仅改 `signal-plan-max-age-seconds` 注释为「按 bar 收盘时点计」，值 300 不变 | `614d2a5ba678f85063f26401f6eeb0cad8a196de4e3c4385252e56abe5feee0d` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTest.java` | 本轮两处夹具适配（日上限用例 bar 移到「最近 4 分钟」；陈旧用例用 1d bar open = now−86400−600、`createdAt=now`），断言未改 | `a9da26a1f03138a70a2193a4446288871c35a40313e5e5f4cddaa60c4c32b86e` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/position/service/SignalPlanPollerTradeBoundaryTest.java` | 本轮新增 6 个用例：开启前已收盘即使新鲜也跳过且游标前移、刚写入但陈旧跳过、开启后新鲜成交并带归因、反向平仓只对开启后收盘生效、`barClosedAt` 周期换算、周期未知回退 `createdAt` | `5e965c2d3e8ded9556438f1eea2b217ccf12f60396bfec9157956436ea8cb02f` |
| `scripts/e2e/paper_lifecycle_check.py` | 本轮新增 1412 行：签名自检、预热与新对象、零单/陈旧/一单/复投/金额核对 88 项断言，证据 JSON 邮箱打码 | `183ddc36a5ab3af585ad5bbe4157895ea9485f6bc6439b6f8d0ed975a230908d` |
| `scripts/e2e/paper_lifecycle_env.sh` | 本轮新增 522 行：`up|down|status`，只停自己 pid 文件里的进程，端口被占直接报错；sandbox 角色脚本严格模式（`ON_ERROR_STOP=1` + `-v db_name`），不额外放宽任何授权 | `a28d6e597170b6bf35dffea85000c9e3ad31a742e98221c2544ca1a7bb92de0a` |

## 关键决策

- **新鲜度按 bar 收盘时点计**：`barClosedAt = barTime + intervalSeconds`（周期未知或 `bar_time` 为空回退 `createdAt`）。根因是补写历史 bar 时 `createdAt` 永远是「刚刚」，用它判断会让开启前收盘的旧 bar 通过并真实下单。`1M`/`1y` 取 30/365 天近似值，对本批 5m/1h 场景无影响。
- **生效时间取日志而非新增字段**：`findLatestEnabledAt`（ENABLED/RESUMED 的最大 `createdAt`）覆盖手动开启、`resumeByReason`、定时开启三条路径（都经 `TradeTaskService.doEnable`），无开启日志的存量交易回退 `TradeTask.createdAt`；无交易归因返回 null 不约束。避免为边界判定引入 schema 迁移。
- **两条守卫都前置到副作用之前**：陈旧判定在 `parseSide`/`resolveContext` 之前；生效时间判定在 `permissionStateService.observe`（会写库）之前。短路实验确认每个用例都绑定到具体守卫。
- **重放而非丢弃迟到 bar**：DSL 策略的 `on_bar` 可能带模块级状态，迟到 bar 直接丢弃会静默丢失合法信号（正例 B 即此场景）。方案为每步独立 `make_indicator_fn` + 每步重采样的历史重放，逐步超时 + 总预算 30s；`TimeoutError` 不被吞。
- **脏状态后不安装重放结果**：迟到事件在 scratch 命名空间重放并返回该事件的结果，但活状态标记 dirty；下一个按时事件再完整重放后安装，避免迟到事件把后续决策带到错误分支（`test_late_bar_does_not_pollute_later_decision` 覆盖）。
- **验收脚本只走 HTTP**：不读库、不代填信号，避免「只依赖临时目录 / 旧任务 / 直接插数据」的伪验收；红灯对照用同一脚本在旧栈复现 P0，说明断言不是空转。
- **启停脚本不额外扩权**：删除 executor 的 `risk_states` 补授——计划路由下 `drain_signals` 直接 return 0，不读该表；隔离环境的权限必须等于仓库角色脚本的授权。
- **构建在仓库外**：用户 8080 服务从仓库 `target/*.jar` 运行，`mvn package` 会覆盖正在运行的文件，故在 `/tmp/pir-r2-build` 副本构建新 jar（源码与 pom 与工作区逐字节一致），全程未触碰仓库 jar（时间戳仍为 2026-12-12 21:21）。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| R2-1 / AC-3 开启前已收盘的行情不得自动建单 | 隔离库新 jar（仓库外构建）+ 真实签名摄入 + 真实 runner/executor：预热 6 根 → 建账户/指标/策略/AUTO 任务 → 开启（晚于 P 收盘 2 秒）→ 投递 P | P 信号补算 1 条、零计划零订单零影子；Java 日志 `信号 #1 跳过自动交易 SIGNAL_BEFORE_TASK_ENABLED: bar 收盘 05:05:00Z 早于交易 1 生效时间 05:05:02Z`；现金不变 | PASS | `evidence/r2-3-green-console.txt`、`evidence/r2-3-green.json` |
| R2-1 / AC-3 刚写入但陈旧的行情不得建单 | 同上，F 收盘后 320s 投递 S | 信号写入但零单；日志 `SIGNAL_STALE: bar 收盘 05:10:00Z 距今 324 秒 > 300`；现金不变 | PASS | 同上 |
| R2-1 / AC-3 开启后新鲜合法信号仍能成交 | 同上，F 收盘 33s 时投递 | signals=3 plans=1 orders=1 fills=1 positions=1 shadow-orders=0；订单 FILLED 且 `order.signal.barTime == F open`；现金 10000 → 9928.5714288 | PASS | 同上、`evidence/r2-3-db-direct.txt` |
| R2-1 守卫生效顺序 / AUTO 与反向副作用 | 逐条短路守卫后跑 `SignalPlanPollerTradeBoundaryTest,SignalPlanPollerTest`，再恢复重跑 | 关 `BEFORE_TASK_ENABLED` → 恰 2 红（`barClosedBeforeEnableIsSkippedEvenIfStillFreshAndCursorAdvances`、`reversalCloseOnlyRunsForBarsClosedAfterTaskEnabled`）；关 `STALE` → 恰 2 红（`staleBarWrittenJustNowIsSkipped`、`staleSignalIsSkipped`）；恢复后 SHA `3430208d…` 与原文件一致、`mvn exit=0`、37 项全绿 | PASS | `evidence/r2-1-java-gate-red.txt` |
| R2-1 回归：受影响 Java 用例 | `mvn -o -q -pl tradepulse-bootstrap -Dtest=SignalPlanPollerTest,SignalPlanPollerTradeBoundaryTest,SignalPlanPollerDeriveStopTargetTest,TradeTaskApiTest test` | Tests run: 78, Failures: 0, Errors: 0, Skipped: 0；仓库 jar 时间戳未变 | PASS | `evidence/r2-1-java-focused.txt` |
| R2-1 回归：后端全量 | 本轮验收时 `mvn test` 全量（按运行标记统计 58 份报告） | tests=524 failures=0 errors=0 skipped=0 | PASS | `evidence/r2-1-java-full-suite.txt` |
| R2-2 / AC-2 乱序下载荷一致 | 评审复现脚本（未改动）在第 1 轮状态（临时目录重建）与当前工作区各跑一次 | 第 1 轮：`ordered [] delayed [(3,'SELL',13.0,11.0)]`、`exit=1`；当前：`ordered [] delayed []`、`exit=0` | PASS | `evidence/r2-2-before-after.txt` |
| R2-2 / AC-2 迟到 bar 应当发信号的正例 + 真实链路 | 真实签名摄入 + 真实 runner，两个标的：A 按 1→2→4→5→3 投递；B 按 1→2→3→5→4 投递（策略为评审同源的模块级 `previous_sma`） | A 信号集合 `[]`（与按时重算一致，旧实现会误发第 3 根 SELL）；B 恰 1 条 `(4,'SELL')`；两标的陈旧行情均零计划零订单 | PASS | `evidence/r2-2-real-chain-late.txt`、`evidence/r2-2-real-chain-late.py` |
| R2-2 / AC-2 回归：本轮新增 8 用例 | `env -u PG_DSN runtime/python/.venv/bin/python -B -m pytest -q -p no:cacheprovider runtime/python/tests/test_strategy_runner_event_order.py` | `8 passed` | PASS | `evidence/r2-2-before-after.txt` |
| R2-2 / AC-2 回归：Python 全目录 | `cd runtime/python && env -u PG_DSN .venv/bin/python -B -m pytest -q -p no:cacheprovider tests` | `768 passed, 20 skipped` | PASS | `evidence/r2-2-python-full.txt` |
| R2-3 / AC-3 零单 → 一单 → 复投仍一单（可复跑入口） | `source $E2E_RUN_DIR/env.sh && python scripts/e2e/paper_lifecycle_check.py --out DIR` | `RESULT: PASS`、`exit=0`、88/88 断言通过；阶段表 signals 1→2→3→3、plans/orders/fills/positions 0→0→1→1、cash 9928.5714288 复投前后不变；复投 `changed=0/unchanged=1` | PASS | `evidence/r2-3-green-console.txt`、`evidence/r2-3-green.json` |
| R2-3 / AC-3 同一脚本在旧未修复栈报红（断言非空转） | 旧 jar + 旧进程（评审时状态），同一脚本、同一环境参数 | `零单：plans / orders / shadow-orders 均为 0: plans=1 orders=1 shadows=0` → `RESULT: FAIL`、`exit=1`，27 项前置检查全通过 | PASS | `evidence/r2-3-red-old-stack-console.txt`、`evidence/r2-3-red-old-stack.json` |
| R2-3 / AC-3 金额、方向、桶、保证金、费用、现金 | 脚本第 6 节 88 项中的金额核对 + 库内直证 | entry 112、qty 1.2755102、stop 104.16、target 135.52；fill 数量价格与订单一致、fee 0；持仓 LONG 1.2755102 @112、margin 71.4285712 = 名义额/2；现金 9928.5714288 = 10000−71.4285712；资金桶 usedAmount 142.8571424 = 持仓名义额、allocated 1000；订单/计划/持仓 `allocation_id` 与 `trade_task_id` 均指向本交易 | PASS | `evidence/r2-3-db-direct.txt`、`evidence/r2-3-db-evidence.sql` |
| R2-3 / AC-3 重启回补不重复建单 | 重启 runner（`kill -TERM` + `env.sh up`），冷启动重扫 5 个标的 | 计数与重启前逐项相同（signals=4 plans=1 orders=1 fills=1 positions=1 cash 不变）；runner 日志显示 `sweep catch-up … 9 bar(s)` | PASS | `evidence/r2-3-runner-restart-backfill.txt` |
| 回归 AC-1 四个对象与归属、开启前后一致 | 绿灯运行的库内直证 | 交易 `enabled=t`、`execution_mode=AUTO`、`subscription_id=1`、`allocation_id=1`；订阅 `ACTIVE` 且 `execution_json.mode=PAPER`；资金桶 1000 `ACTIVE` `origin=MANUAL`；`execution_modes.mode=AUTO`、`acknowledged_risk=t`；日志 `CREATED` → `ENABLED` | PASS | `evidence/r2-3-db-direct.txt` |
| F-04（评审补充）signals 最小权限 | 真实隔离库：清空授权 → 跑仓库脚本；GRANT 整表 SELECT 模拟旧库；重跑脚本 | 三态均为 `整表 SELECT=false INSERT=true`、4 个冲突键列可读、`payload`/`side`/`strength`/`subscription_id` 不可读；sandbox 登录 `SELECT payload`/`SELECT *` 均 `permission denied`；runner 在该权限下实际写入 3 条信号 | PASS | `evidence/f04-real-pg.txt` |
| F-04 回归用例对旧形态转红 | 用第 1 轮等价形态脚本跑 `test_strategy_runner_role_sql.py` 的 5 个用例 | 旧形态 3 红（整表 SELECT、缺 REVOKE、库名写死）；当前文件 5 绿（pytest `5 passed`） | PASS | `evidence/f04-before-after.txt`、`evidence/f04_before_after.py`、`evidence/r1-role/` |
| 回归：Web（本轮未改动） | `cd apps/web && node --experimental-strip-types --test tests/tradeFilters.test.ts tests/tradeFormat.test.ts tests/accountFilters.test.ts` | `# pass 33 / # fail 0`，与第 1 轮基线一致 | PASS | 命令输出见「阶段进度」 |

补充说明（非本轮必达，不改变上述结论）：

- R2-3 的「订单资金桶」以持仓侧直证（`position.allocation_id`）+ 资金桶统计（`ordersCount=1`、`usedAmount=持仓名义额`）+ 库内订单侧直证（`orders.allocation_id`）三重证明；订单 API 响应 DTO 本身不含 `allocationPublicId` 字段（已核对 `OrderResponse.java`），不是脚本遗漏。
- e2e 启停脚本在 `up` 时给 executor 复用了仓库角色脚本（其 `GRANT CONNECT` 写死库名 `tradepulse`，在隔离库报错后由脚本兜底 CONNECT），不额外放宽任何表权限。
- 绿灯运行期间遇到一次 `access token 已刷新`（脚本 token 过期自动续期），属正常路径。

## 阶段进度

- **交付优先级**：P0（R2-1、R2-3）+ P1（R2-2），并处理评审补充 P1（F-04）；回归 AC-1。对应修复计划步骤 2、3 并回归步骤 1。
- **首次实测通过**：
  - R2-1：真实链路首次运行即按预期拦截 P 与 S、放行 F（1 次通过）；守卫生效顺序实验 1 轮完成。
  - R2-2：单元/评审脚本 1 次通过；真实链路检查因**检查脚本自身的投递序列**重复投了建标的那根 bar（返回 `changed=0`）而失败 1 次，修正序列后 1 次通过（属检查脚本缺陷，非产品缺陷）。
  - R2-3：旧栈红灯 1 次复现；新 jar 绿灯 1 次通过（88/88）。
  - F-04：真实库三态 1 轮完成（首轮读数因脚本引用不存在的 `signals.user_id` 列报错，修正为真实列名后重跑）。
- **同轮修复**：无返工到实施者（R2-1/R2-2/F-04 首次验收即通过；R2-3 脚本的两处验收问题——多余 `risk_states` 补授、证据邮箱未打码——由主会话在验收中提出并回派同一实施者修复后重验通过，计 1 次修复）。
- **同级待办**：无，本轮 3 项必达 + F-04 全部通过。
- **批次后续**：AC-4（人工确认、风控拒绝、停用恢复、诊断与多桶隔离）待评审后派工；P1 的 AC-5–AC-7 在其后。
- **回归命令与结果**：
  - Python 全目录：`768 passed, 20 skipped`
  - Java 定向四类：`Tests run: 78, Failures: 0, Errors: 0`
  - Java 全量：`524 tests, 0 failures`
  - Web：`# pass 33 / # fail 0`
- 能从工作记录区分修复用时的：R2-1/R2-2/R2-3/F-04 四路并行实施，主会话负责验收与端到端；R2-3 脚本 1 次回派修复。实际耗时缺少可靠权重，按阶段与计数呈现。

## 相对于提示词的偏离

- 提示词要求「五根行情顺序、迟到、重复输入下逐时点决策与按时重算一致」；实现上迟到 bar 采用**重放**（返回该事件的结果但不安装活状态），而非重算并替换状态。理由见「关键决策」，已用迟到正例与「迟到不污染后续」两个用例锁定行为。
- 提示词要求「保存重复前后同一桶非空持仓、成交总量、余额及 ingest 响应」；本次以脚本内断言 + 证据 JSON + 库内直证三层保存，其中余额为账户 `cash`（PAPER 账户无独立「余额」字段）。
- 提示词的验收环境描述为「隔离 PostgreSQL + 正式 HTTP API + 签名行情 + 默认 plan 路由 + 真实 runner/executor」；本次全部满足，但 jar 在仓库外构建（避免覆盖用户正在运行的服务），并以 `--tradepulse.python-runtime.base-url` 指向隔离 runtime。
- F-04 不在本轮活动派工的必达表内，属评审补充项；已按同一标准自验并单列。

## 未解决问题与风险

- **重放成本**：每次状态重建都重放该标的历史窗口（`BARS_WINDOW=300`）。实测 `trend_smc_combo` 单次重建约 1.4s、按时快路径约 0.3ms；冷启动或频繁迟到时成本随活跃策略数线性增长，30s 总预算可能在策略很多时被触顶。建议后续按「脏标记合并 + 异步预热」优化。
- **迟到正例的 payload 为空**：真实链路 B 的信号 `payload=None`（策略返回值中的 `previous`/`current` 未落库）。不影响信号与决策一致性，但若后续要靠 payload 诊断，需确认快照字段的保存规则。
- **陈旧判定依赖周期映射**：`intervalSeconds` 对新增周期默认返回 null 并回退 `createdAt`（旧行为）。新增周期需同步补映射，否则该周期会退回「按写库时间判新鲜」的旧语义。
- **生效时间取日志时间**：若某条开启路径绕过 `TradeTaskService.doEnable` 而没写 ENABLED/RESUMED 日志，会回退到 `TradeTask.createdAt`，此时开启前的 bar 仍可能通过。已核对现有三条开启路径均写日志。
- **隔离环境仍在运行**：`tradepulse-paper-e2e-pg`（55432）、Java 18080（仓库外 jar）、runtime 18091、runner、executor 均在运行，供评审复验；第 1 轮容器已停止并重命名为 `pir-r1-pg-round1`（数据保留）。结案后应 `scripts/e2e/paper_lifecycle_env.sh down` 并清理 `/tmp/pir-r2-build`、`/tmp/pir-r2-evidence`、`/tmp/pir-r2-before`。
- **构建副本**：`/tmp/pir-r2-build` 为仓库外构建副本，其 `src` 与 `pom.xml` 已核对与工作区逐字节一致；评审如自行构建，请同样避免覆盖仓库 `target/*.jar`。

## 建议评审重点

1. 复核 `barClosedAt` 的周期映射与回退分支，确认 `bar_time` 为空 / 周期未知时的旧行为不会重新引入 P0；确认 `1M`/`1y` 的近似值可接受。
2. 复核两条守卫的**位置**：是否确实在任何写库副作用（`permissionStateService.observe`、影子单、反向平仓）之前；`resolveTaskEffectiveAt` 的 fallback 是否会误放行。
3. 复核 `run_on_bar_window` 的脏状态语义：迟到事件返回结果但不安装状态，下一个按时事件重放——是否与平台策略（`trend_smc_combo` 等有模块级状态者）的既有契约一致；重建预算与超时行为。
4. 复核 `scripts/e2e/paper_lifecycle_check.py` 的断言强度：88 项中是否有可被绕过或恒真的项；红灯对照（旧栈 `plans=1 orders=1`）是否足以证明零单断言有效。
5. 复核 F-04 的列级授权是否恰好覆盖 `db.py` 的 `ON CONFLICT` 冲突键，以及 `REVOKE` 在旧库上的实际效果（证据 `f04-real-pg.txt` 三态）。
6. 复核零单断言是否覆盖「开启前已收盘但完全新鲜」这一最危险组合（证据中 `SIGNAL_BEFORE_TASK_ENABLED` 记录为开启后 2 秒投递）。
