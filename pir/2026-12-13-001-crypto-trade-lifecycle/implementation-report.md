# 实施报告

## 状态
COMPLETED

## 摘要

第 1 轮交付 P0 的 AC-1、AC-2、AC-3 三项，均在独立隔离环境用正常业务入口取得当次实测证据。

- **AC-1**：在隔离库（PG 55432）通过正式 HTTP API 建 CRYPTO/PAPER 账户、调用本人指标的三期均线策略和 AUTO 交易，`POST /{publicId}/enable` 后落库核对订阅 ACTIVE、资金桶 1000 ACTIVE、执行模式 AUTO 且已确认风险，开启前为 OFF。四个对象均可用且归属一致。
- **AC-2**：修复 strategy runner 回放历史 bar 时读到事件之后 K 线的前视缺陷。`db.fetch_bars` 新增 `up_to` 截止参数，`handle_candle` 以事件时间调用，使 `bars`、`ctx["bar"]`、`ctx["indicator"]`、`ctx["htf_bars"]`、zones 窗口与过期扫描全部截至事件时点。真实库回放 5 根 bar（收盘 10–14）得到第 3 根 SMA=11、第 5 根 SMA=13，与验收标准一致。补齐 runtime_sandbox 角色脚本缺失的 `custom_indicators`（SELECT）、`zones`（SELECT/INSERT/UPDATE + 序列）、`signals`（SELECT，`ON CONFLICT` 冲突判定所需）授权。
- **AC-3**：同一交易完成模拟成交闭环。信号 → 计划 EXECUTED（`trade_task_id=1`）→ 唯一 FILLED 订单 → 成交明细 → 持仓 2.12167538、加权均价 201.99669964、保证金 214.28571224、现金 9785.71428777，数量与记账自洽。重复投递同一批已收盘 bar 时 `changed:0`，信号/计划/订单/成交/持仓/余额均不变。

三项必达结果均有可复验的 PASS 证据。首轮未接通 LIVE，符合派工约束。

## 工作区与基线
- 任务 ID 和相对批次路径：`2026-12-13-001-crypto-trade-lifecycle`，`pir/2026-12-13-001-crypto-trade-lifecycle/`
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：`be198625602b82572dfd27949afd4f08a233f338`（分支 `features/261213-trend-smc-full-chain`）
- 当前版本：`be198625602b82572dfd27949afd4f08a233f338`（未提交；本轮改动均在工作区）
- 已有未提交文件：本轮开始前仅三个未跟踪截图目录 `gui-test-screenshots/`、`gui-test-screenshots-r2/`、`gui-test-screenshots-r11/`（归属未知，排除在本批范围外），以及本批次 PIR 文档
- 本任务负责的修改文件：见下表 5 个
- 生成的 PIR 文档：`plan.md`（既有）、`implementation-prompt.md`（既有）、`state.yaml`（更新）、`implementation-report.md`（本文件）、`evidence/`（6 份证据）
## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `runtime/python/tradepulse_runtime/strategy_runner/db.py` | `fetch_bars` 新增 `up_to: datetime \| None = None`；非空时 WHERE 追加 `AND open_time <= %s`；参数顺序 `(instrument_id, interval, up_to?, limit*8)`；去重/排序/over-fetch 语义不变，三参旧调用兼容 | `8424e4654e012c20aab335295a863675eda552b9a37c6ab9188757766a37398a` |
| `runtime/python/tradepulse_runtime/strategy_runner/engine.py` | `handle_candle` 改调 `db.fetch_bars(conn, instrument_id, interval, window, up_to=event_ot)` | `2518d396331aaecb62201212774fc657150aa81426c6a0f654da20fe9edfa5e9` |
| `runtime/python/tests/test_strategy_runner_indicator_ctx.py` | 新增 4 个前视回归用例（第 3 根=11、第 5 根=13、补发顺序一致、真实 `fetch_bars` 截止 SQL）；`_patch_db` 增加可选 `fetch_bars` 参数保持旧用例不变 | `52d721fcd024870cbbeaad426819fa5c0873d155d146533cbde30bcc20201543` |
| `runtime/python/tests/test_strategy_runner_role_sql.py` | 新增：从仓库相对路径解析角色 SQL，断言 `signals` 含 SELECT+INSERT、`custom_indicators` 含 SELECT、`zones` 含 SELECT/INSERT/UPDATE，并从 `db.py` 提取所有 `INSERT ... ON CONFLICT` 表断言其具备 SELECT | `0c08f4048870c382e57371f96ccf3400b2a4038258a7e95f090b77464801c0bf` |
| `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` | 补 `custom_indicators` SELECT、`zones` SELECT/INSERT/UPDATE + `zones_id_seq`、`signals` 由 `INSERT` 扩为 `SELECT, INSERT` | `cc169dd31b316894465b1665bcd67bad85c9c3eae269bf9c240aefe0ad6fb840` |

## 关键决策

- **截止时间下沉到一次查询**：`handle_candle` 只有一处 `fetch_bars` 调用，`bars`、`current`、指标入参、HTF 重采样、zones 窗口与 `expire_stale_zones(as_of)` 全部派生自它。只在这一处加 `up_to=event_ot` 即可让整条事件视图遵守同一截止时间，避免在多处单独打补丁造成口径分叉。
- **保留三参兼容**：`up_to` 默认 `None` 且只在非空时改变 SQL，`test_strategy_runner_tick_size.py` 等既有 `lambda conn, *a, **k` 替身继续生效。
- **`signals` 需要 SELECT 而非仅 INSERT**：`insert_signals` 使用 `INSERT ... ON CONFLICT DO NOTHING`，PostgreSQL 要求冲突判定具备 SELECT。该缺口在主会话真实库执行中以 `permission denied for table signals` 复现，故在脚本中扩权并加不依赖数据库的文本回归防止回退。
- **验收参数按现有风控口径调整，不改风控**：5m 属 SCALP 档（minRR 2.5），且 MEDIUM/tier 推导使卫星层额度受限。策略的 stop/target 调整为 7%/21%（RR=3.0，止损距离在 8% 上限内），使样例按现有风控规则合法放行。全程未调整任何风控放行条件。
- **验证环境完全隔离**：另起 PG 容器（55432，库 `tradepulse_e2e`）、Java API（18080）、Python runtime（18091），未触碰用户在同一主机运行的 8080/8091/5173/5432 服务与线上库。`TRADEPULSE_PYTHON_RUNTIME_BASE_URL` 与 `TRADEPULSE_RISK_API_BASE_URL` 均指向隔离端口。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| AC-1 四个业务对象可用 | 隔离 Java API `POST /api/v1/accounts`（CRYPTO/PAPER/BINANCE，cash 10000）→ `POST /api/v1/custom-indicators`（n=3 SMA）→ `POST /api/v1/strategies`（PYTHON，`on_bar` 调用 `ctx["indicator"]("pir-r1-sma3")`）→ `POST /api/v1/trade-tasks`（AUTO，amount 1000）→ `POST /{publicId}/enable` | 创建均 201；交易创建后 `enabled=false` / `status=OFF`；enable 后 200、`ok=true`、`enabled=true`、`status=RUNNING`、`sharedBucket=true`、`allocatedAmount=1000`、`allocationPublicId` 已绑定。落库核对：订阅 `status=ACTIVE`、`execution_json` 含 `mode=PAPER`+账户+桶；资金桶 1000 `ACTIVE`；`execution_modes` = `AUTO`、`acknowledged_risk=t`；`trade_tasks` `enabled=t`、`execution_mode=AUTO`、`subscription_id=1`、`allocation_id=1` | PASS | `evidence/ac1-objects.txt` |
| AC-2 行情时点正确（第 3 根=11、第 5 根=13） | 修复前复现：新用例 3 failed（第 3 根得 13.0、补发序列 `[13.0,13.0]`、`fetch_bars` 报 `unexpected keyword argument 'up_to'`）；修复后同一组用例全绿。真实库：`runtime_sandbox` 角色运行 `python -m tradepulse_runtime.strategy_runner.main`，经签名行情接口投递 5 根已收盘 5m bar（收盘 10,11,12,13,14） | 修复前失败 3/4；修复后 `4 passed`、整套 runner 用例 `13 passed`（含新增角色回归共 `16 passed`）。真实库回放：第 3 根（13:10）`sma=11.0`、第 4 根 `12.0`、第 5 根（13:20）`sma=13.0`。顺序补发（库中已有第 4、5 根时重放第 3 根）仍为 `11.0`，重放第 5 根为 `13.0`，唯一约束保证不重复写信号 | PASS | `evidence/ac2-lookahead-tests.txt`、`evidence/ac2-live-replay.txt` |
| AC-2 角色真实读写权限 | 以 `runtime_sandbox` 运行 runner 全流程（读 candles/instruments/strategies/versions/subscriptions/custom_indicators，写 zones/signals，更新 strategies 错误计数） | 补授权前实测 `permission denied for table zones`；补 `zones` 后仍 `permission denied for table signals`；补齐 `signals` SELECT 后 `permission denied` 计数为 0，成功写入信号。最终授权集合：candles/instruments/strategies/strategy_versions/strategy_subscriptions/custom_indicators = SELECT；strategies = UPDATE；zones = SELECT,INSERT,UPDATE；signals = SELECT,INSERT | PASS | `evidence/ac2-role-readwrite.txt` |
| AC-3 同一任务真实模拟成交 | 隔离库全栈：Java API 18080 + Python runtime 18091 + strategy runner（runtime_sandbox）+ execution engine（runtime_executor，risk API 指向 18080）。经 `POST /internal/v1/marketdata/crypto/candles` 投递已收盘 5m bar | 信号 → 计划 EXECUTED 且 `trade_task_id=1` → 订单唯一 FILLED（BUY，数量/价格与计划一致）→ 成交明细 1:1 对应 → 持仓 `quantity=2.12167538`、`avg_price=201.99669964`、`margin=214.28571224`、`direction=LONG`、`allocation_id=1` → 现金 `9785.71428777`（=10000−214.28571224）。三笔成交数量与加权均价独立复算一致（Σqty=2.12167538，加权均价 201.99669964） | PASS | `evidence/ac3-final-chain.txt` |
| AC-3 重复投递幂等 | 对已入库的同一批 bar（相同 openTime 与收盘价）再次 `POST /internal/v1/marketdata/crypto/candles` | 响应 `received:7, changed:0, unchanged:7`；投递前后 `signals/plans/orders/fills` 计数均为 `5/3/3/3`，持仓数量与账户现金完全相同 | PASS | `evidence/ac3-idempotency-before.txt` |
| 回归：Python 全量相关用例 | `env -u PG_DSN .venv/bin/python -B -m pytest -q -p no:cacheprovider tests/test_strategy_runner_indicator_ctx.py tests/test_strategy_runner_registry.py tests/test_strategy_runner_role_sql.py tests/test_execution_signal_route.py tests/test_execution_matching.py tests/test_execution_margin.py tests/test_live_reconcile.py tests/test_live_okx.py tests/test_live_okx_reject.py tests/test_live_broker_guards.py` | `132 passed`（基线 125 + 本轮新增 7） | PASS | 命令输出见本报告「阶段进度」 |
| 回归：Web | `node --experimental-strip-types --test tests/tradeFilters.test.ts tests/tradeFormat.test.ts tests/accountFilters.test.ts`（`apps/web/`） | `33 pass / 0 fail`，与基线一致 | PASS | 同上 |
| 回归：Java | `mvn -o -q -pl tradepulse-bootstrap '-Dtest=TradeTaskApiTest#create_leavesEverythingOff+enable_writesSubscriptionAllocationAndExecutionMode+enable_liveAccount_shadowRunFlow+endToEnd_signalPlanOrderCarryTradeTaskId' test` | `Tests run: 4, Failures: 0, Errors: 0, Skipped: 0` | PASS | 同上 |

补充说明（非本轮必达，不改变上述结论）：

- 首轮未做浏览器端点击。AC-1 用与同一套 Web 相同的正式 HTTP API 完成，`enable` 前后状态由接口响应与库内行双向核对。
- 5m 周期在现有风控下映射到 SCALP 档、卫星层额度受限。样例通过调整策略 stop/target（RR 3.0、stop 7% 在 8% 上限内）合法放行，未调整任何风控阈值。
- 未运行 `tests/test_strategy_runner_integration.py`（需外部 `PG_DSN` 指向本项目测试库，本轮以隔离库真实运行替代）。

## 阶段进度

- **交付优先级**：本轮为 P0 首轮，覆盖计划步骤 1–3（AC-1、AC-2、AC-3）。
- **首次实测通过**：
  - AC-1：四对象正式 API 建建与 enable，1 次通过（首次尝试创建交易时标的不存在，因标的需先由行情摄入创建；补投递行情后创建成功，属环境准备顺序而非实现缺陷）。
  - AC-2：修复后单元用例 4/4、runner 套件 16/16、真实库回放 3 根事件全部符合预期。
  - AC-3：调整策略参数后首次跑通完整链路，1 次通过。
- **同轮修复**：AC-2 的 `signals` SELECT 授权缺口由主会话验收发现并回派，同一 `implementer` 修复后重验通过（计 1 次修复）。
- **同级待办**：无。本轮 AC-1–AC-3 全部通过。
- **批次后续**：P0 的 AC-4（停用、恢复、故障诊断、资金桶隔离）待评审后派工；P1 的 AC-5–AC-7 在其后。
- **回归命令与结果**：
  - Python：`132 passed in 0.70s`
  - Web：`# pass 33 / # fail 0`
  - Java：`Tests run: 4, Failures: 0, Errors: 0, Skipped: 0`
- 实际耗时缺少可靠权重，按阶段与计数呈现；同轮 1 次修复由验收发现，归因见上。

## 相对于提示词的偏离

- 提示词建议使用「三期均线 + 正常摄入的 BINANCE:SPOT:BTCUSDT 5m」，实际按此执行；但为满足现有 SCALP 档 minRR 2.5 与卫星层额度，将策略 stop/target 由 3%/7% 调整为 7%/21%。未调整任何风控放行条件。
- 提示词要求「不复用 legacy 直接建单路径」，实际只经 `POST /trade-tasks` + `enable` 与签名行情接口驱动，未调用任何 legacy 建单接口。
- 因隔离环境的标的需要先由行情摄入创建，AC-1 的交易创建在首批行情投递之后完成；同一次会话内经正式 API 顺序完成，未手工插入业务对象。

## 未解决问题与风险

- **5m + SCALP 档样例参数较紧**：卫星层额度按 `equity × xCap × 30%` 计算，资金桶 1000 时上限约 150–300。后续 AC-4 若涉及更多并发信号，需在样例设计时先核算额度或在派工中说明可接受的资金规模。
- **未做浏览器 UI 操作**：AC-1 以正式 API 覆盖，若后续要求 Web 复做截图，需另行安排。
- **真实交易所链路未涉及**：AC-5–AC-7 属后续 P1，本轮未接 LIVE、未联网交易所。
- **隔离环境清理**：本轮使用的 PG 容器 `pir-r1-pg`（55432）、Java 18080、runtime 18091 与两个后台 worker 仍在运行，供评审复验；结案后应停止并清理。

## 建议评审重点

1. 复核 `db.fetch_bars` 的 `up_to` 拼接与参数顺序，确认三参调用兼容且无 SQL 注入面（`where` 片段为常量拼接）。
2. 复核 `handle_candle` 单点截止是否覆盖全部派生视图（`ctx["bar"]`、`ctx["bars"]`、`ctx["indicator"]`、`ctx["htf_bars"]`、zones 窗口、`expire_stale_zones`）。
3. 复核角色脚本三条新增 GRANT 的最小性：`signals` 仅 SELECT+INSERT（无 UPDATE/DELETE），`zones` 无 DELETE，`custom_indicators` 仅 SELECT。
4. 复核 AC-3 的账务：现金减少是否仅等于保证金占用、持仓数量与三笔成交数量之和是否精确一致、`trade_task_id` 是否在计划与订单两层都正确落库。
5. 如需独立复验，隔离环境仍在运行；复验后请停止 `pir-r1-pg` 容器与 18080/18091 进程。
