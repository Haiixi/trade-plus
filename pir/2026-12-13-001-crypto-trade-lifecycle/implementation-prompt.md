Prompt status: READY

# 第 1 轮实施提示词 · 建立可信的数字货币模拟成交

你是 PIR 任务 `2026-12-13-001-crypto-trade-lifecycle` 的代理 B。规划来源为 PIR 2.3.0 自行规划，无 ACP 输入。批次目标是从账户、指标、策略和交易管理完成模拟或实盘交易。首轮交付 P0 的步骤 1–3，在隔离环境从新建对象到一笔模拟成交，修复历史事件使用未来指标的问题。

## 接手与范围

- 在当前会话目录 `.` 找到 `pir/2026-12-13-001-crypto-trade-lifecycle/`。先读本地项目规则（含 `.cursor/rules/superpowers-docs.mdc`）、批次 `state.yaml` 和 `plan.md`。核对任务 ID、轮次 1、相对路径、`artifacts.implementation_prompt` 活动指针、提示词正文与 READY 首行。
- 原始及预期源码基线为 `features/261213-trend-smc-full-chain` 上的 `be198625602b82572dfd27949afd4f08a233f338`。原有三个未跟踪目录为 `gui-test-screenshots/`、`gui-test-screenshots-r2/`、`gui-test-screenshots-r11/`，归属未知。另有本次规划包的三份文档。用 Git 核对版本和已有改动，保留归属，若后续提交仅包含该规划包可记录并继续。
- 首轮可触及 `runtime/python/`、`tradepulse-bootstrap/`（含角色 SQL 和现有测试）、`scripts/e2e/` 与 `apps/web/` 中直接影响下表验收的文件。只有实际接口语义变化才同步 `docs/superpowers/specs/`、`docs/superpowers/api/` 的对应阶段。已有截图、其他 PIR 批次、线上数据库与账户均在范围外。P0 首轮使用独立库、测试用户、PAPER 资金和关闭的 LIVE 开关。
- 从 `READY_FOR_IMPLEMENTATION / PLANNED` 接手。同轮处于 `IMPLEMENTING / IMPLEMENTING` 时核实检查点并沿 `next_action` 继续。收到旧派工、错误批次或状态已送审、评审中、已批准时，只读返回当前状态或报告。处于 BLOCKED 时，仅在当前恢复动作属于 B、解除条件已满足时复核接手。活动派工的基线或输入确实冲突时保留阶段、轮次、报告指针，记录 BLOCKED、原因、解除条件；尚未开工时不创建实施报告。

## 实施入口和首轮验收

建议用正常摄入的 `BINANCE:SPOT:BTCUSDT`、5m 和三期均线，避免依赖外部市场即时出现信号。使用合理的模拟资金、交易金额、止损与目标使有效样例能通过实际风控。保留阈值未跨越的负对照。时钟取测试执行时最近已收盘的对齐窗口，或使用隔离环境可控制的时钟。允许将足够历史行情作为预热输入。不要手工插入 signals、计划、订单、成交或调用 legacy 直接建单路径来满足验收。

| 本轮必达项 | 步骤、输入与入口 | 验收结果 |
|---|---|---|
| AC-1 四个业务对象可用 | 用正常 Web 或其正式 HTTP API，通过 `/api/v1/accounts` 建 CRYPTO/PAPER 账户，通过 `/api/v1/custom-indicators` 校验并保存带参数 n=3 的 SMA，通过 `/api/v1/strategies` 建本人可执行策略，在 `on_bar` 调用 `ctx["indicator"]`。通过 `/api/v1/trade-tasks` 建 AUTO 交易，再 POST `/{publicId}/enable`。 | 保存四个对象 ID、使用版本、标的与周期的脱敏关联。可在交易页复做。开启前为 OFF，开启后订阅和执行模式生效，任务绑定本账户资金桶，预热阶段未产生订单。 |
| AC-2 行情时点正确 | 先复用 `runtime/python/tests/test_strategy_runner_indicator_ctx.py` 的五根 bar 与真实 `handle_candle`，让第 3 根作为事件、第 4–5 根已在库中。当前缺陷是第 3 根事件读到第 5 根 SMA=13。定位 `strategy_runner/db.py:69` 的查询和 `strategy_runner/engine.py:231` 起的窗口装配，确保 bars、指标、HTF 和区域均截至事件时间，保留充足 warmup。 | 收盘 10、11、12、13、14 时，回放第 3 根得到尾点在第 3 根、SMA=11；第 5 根得到 13；用阈值对照证明信号来自指标。事件顺序与补发顺序下同一时点决策一致。按仓库脚本建立 runner/executor 角色，复查指标读取、zones、信号写入与撮合所需权限并按实测最小修复。 |
| AC-3 同一任务真实模拟成交 | 独立 PostgreSQL 上运行 Java API、Python HTTP runtime、strategy runner、execution engine。使常规 Java 信号计划轮询器完成初始化后，通过 `POST /internal/v1/marketdata/crypto/candles` 模拟采集器提交已收盘行情。先喂不触发的 bar，再喂一次跨阈值行情。给策略输出有效的 stop、target 和可核对指标值，不调整风控放行条件。 | 本次同一订阅有预期信号，任务详情的 `signals/plans/orders/fills/positions` 能串起计划、归属本任务的唯一 FILLED 模拟订单、成交明细及正确方向/数量。按当前账户记账模型核对执行前后资金、占用/费用与持仓。重复投递同一根 bar 后单数、成交总量、余额均不再变化。严格验证按本次任务/订阅筛选，未成交、只有影子、超时或只找到旧任务时给出失败。 |

复用正常流程。`CryptoIngestService` 在提交后通知行情，runner 读 ACTIVE 订阅与指标，`SignalPlanPoller` 产出和派发计划，`PositionPlanService` 建单，execution engine 认领并撮合。交易的计划、订单以 `trade_task_id` 归因，成交随订单，信号随订阅，持仓按账户、标的和资金桶核对。严格验收可加独立模式/场景，保留 `scripts/e2e/trade_chain_check.py` 原只读巡检语义。现有 Java 归因测试注入信号，runner 指标用例替换数据库；两者分别复用作局部回归。

规划基线复跑的命令如下。运行 Python 命令时位于 `runtime/python/`，Web 命令位于 `apps/web/`，Maven 命令在仓库根，使用项目 Testcontainers 测试配置。实施报告还要给出此次新增的正常入口端到端命令和结果。

```bash
env -u PG_DSN .venv/bin/python -B -m pytest -q -p no:cacheprovider tests/test_strategy_runner_indicator_ctx.py tests/test_strategy_runner_registry.py tests/test_execution_signal_route.py tests/test_execution_matching.py tests/test_execution_margin.py tests/test_live_reconcile.py tests/test_live_okx.py tests/test_live_okx_reject.py tests/test_live_broker_guards.py
node --experimental-strip-types --test tests/tradeFilters.test.ts tests/tradeFormat.test.ts tests/accountFilters.test.ts
mvn -o -q -pl tradepulse-bootstrap '-Dtest=TradeTaskApiTest#create_leavesEverythingOff+enable_writesSubscriptionAllocationAndExecutionMode+enable_liveAccount_shadowRunFlow+endToEnd_signalPlanOrderCarryTradeTaskId' test
```

基线三组结果依次为 125、33、4 项通过。首轮退出条件为 AC-1、AC-2、AC-3 均有可复验的 PASS 证据。后续 P0 的 AC-4 覆盖停用、恢复、故障诊断和资金桶隔离，之后 P1 的 AC-5–7 覆盖实盘准入、账务/重试与交易所测试环境成交。首轮不接通 LIVE。实盘目标市场和场所待 P1 派工时确定。

## 实施与送审

开工核验通过后先设置 `IMPLEMENTING / IMPLEMENTING`。本会话及委派者的验证均为 B 自验。可修复的失败继续在同轮处理。记录改动、实际命令、结果、未运行项和归属，证据中移除凭据、令牌和无关个人信息。PARTIAL、有修改的 BLOCKED 检查点及送审时，在报告写明相关未提交文件的相对路径、SHA-256（删除记 DELETED），刷新 `workspace.current_*`。仅余外部依赖时记录实测阻塞和恢复动作。

首轮全部必达项通过后写 `implementation-report.md`，置为 `READY_FOR_REVIEW / IMPLEMENTING`，`next_action` 指向独立的代理 A。B 仅更新本轮进度、阻塞、当前版本/修改和实施报告指针。迭代号、评审报告、评审结论和历史由 A 维护。使用以下完整报告格式。

```markdown
# 实施报告

## 状态
COMPLETED | PARTIAL | BLOCKED

## 摘要

## 工作区与基线
- 任务 ID 和相对批次路径：
- 本地任务根目录：
- 提示词基线版本：
- 当前版本：
- 已有未提交文件：
- 本任务负责的修改文件：
- 生成的 PIR 文档：

## 修改文件
| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `<path>` | | |

## 关键决策
-

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| | | | PASS / FAIL / SKIPPED / ENV_BLOCKED | |

补充受影响项的复验结果和外部阻塞的恢复条件。可选检查单独标明，说明其与本轮验收标准的关系。报告与附件中的证据均应脱敏。

## 阶段进度
记录本轮交付优先级（如适用）、涉及的步骤、首次实测通过的结果及证据、同级待办与恢复条件。同轮包含修复和原目标增量时分别统计。能从工作记录区分修复用时的，附实际耗时和依据，供评审汇总。

## 相对于提示词的偏离
- 无，或逐项描述偏离及其原因。

## 未解决问题与风险
-

## 建议评审重点
-
```
