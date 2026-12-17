# 第 3 轮独立评审 · 数字货币交易全链路

## 结论
CHANGES_REQUESTED

- **整体批次进度 28.6%（2/7）**。AC-1 回归通过，AC-3 首次通过。AC-2 仍有补扫漏发，AC-4 运行控制及 AC-5 至 AC-7 实盘交付待验。
- **第 3 轮进度 40%（2/5）**。R3-1、R3-4 通过。R3-2、R3-3 在通知先于补扫时漏发，R3-5 在容器核验与删除之间发生同名替换时误删。
- **本轮执行者评分 78/100**。100 分起，F-02 / F-05 共因导致信号丢失扣 15 分，F-06 仍可能删除其他容器扣 7 分。已通过的范围及未派工项见下表。

## 发现的问题

### F-02、F-05 · 缺陷严重性 P1 · 后到的通知会让补扫越过漏处理或写失败的事件

R3-2、R3-3 → AC-2。第 2 轮发现的多余 SELL 和同一事件立即重试漏发均已修复。本轮按派工复核通知与补扫交错，在真实 RunnerApp 入口发现两条路径仍丢失第 4 根 SELL。两例共用游标推进逻辑，合并修复和计分。

| 五根 5m 行情均已入库 | 通知与补扫顺序 | 实测 |
|---|---|---|
| 13、13、13、9、14 | 1–3 正常，4 首次提交前失败，先补扫再收 5 | 游标 3，查到 4、5，恰一条第 4 根 SELL |
| 同上 | 4 同样失败，5 通知先到，随后补扫两次 | 两次均从 5 以后查，均为空，零信号 |
| 13、13、13、9、9 | 1、2、3、5 通知，第 4 根留给补扫 | 两次均从 5 以后查，均为空，零信号 |

预期三组均只持久化第 4 根 SELL。根目录执行 `runtime/python/.venv/bin/python -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/003/evidence/review-sweep.py`，退出 1。脚本保留实际通知、游标、补扫、策略和引擎，替换连接与查询，返回严格大于游标的已入库时间，并在写入前注入一次异常。[独立复现](evidence/review-sweep.py) · [查询条件](../../../../runtime/python/tradepulse_runtime/strategy_runner/db.py#L282)

第 5 根处理时，重建会运行第 4 根作为预热并丢弃其返回值。第 5 根本身零信号，返回 0，应用把游标推进到 5。后续补扫排除了 4。置脏能让单独重试正确执行，无法让游标已经越过的事件得到重试。送审的交错用例直接循环调用 handle_candle 并手动重送全部行情，绕过了补扫选取事件的逻辑。[预热](../../../../runtime/python/tradepulse_runtime/strategy_runner/executor.py#L218) · [游标推进](../../../../runtime/python/tradepulse_runtime/strategy_runner/app.py#L100) · [补扫](../../../../runtime/python/tradepulse_runtime/strategy_runner/app.py#L191) · [送审测试](../../../../runtime/python/tests/test_strategy_runner_event_order.py#L301)

关闭条件为两种到达次序下均可由正常补扫找回事件。已入库但缺通知、写失败后下一根先到、立即重试、重复通知和双策略批写均应恰一次，继续第 6 根时保持顺序决策。迟到重算仍受自动交易生效时间和新鲜度保护。

### F-06 · 缺陷严重性 P1 · 核验容器 ID 后按名称删除，可能删掉替换容器

R3-5 → 隔离约束。本轮新增了归属记录，能挡住检查时 ID 已变化的情形。但检查与删除是两次调用，最终仍以可复用的名称执行。仓库根执行 `bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/003/evidence/review-container.sh`，退出 1。Docker 替身让 inspect 返回已登记的 owned-id，随后把同一名称指向 replacement-id，实测输出 `mock rm target=replacement-id`。测试仅在临时目录模拟名称变化，未调用真实 Docker。[独立复现](evidence/review-container.sh) · [删除路径](../../../../scripts/e2e/paper_lifecycle_env.sh#L594)

按已核对的不可变 ID 删除。启动时保留 docker run 返回的 ID，避免先丢弃再按名称查找造成同类错认。用替身覆盖创建后和删除前替换、原 ID 已消失、无记录、借用、PID 复用、正常清理和重复执行。旧替身第 4 例把按名删除写成期望，需要改成核对资源身份。[创建路径](../../../../scripts/e2e/paper_lifecycle_env.sh#L255) · [旧断言](evidence/r3-5-stub-test.sh#L156)

## 已检查的任务包与证据

- 2026-12-14，任务 `pir/2026-12-13-001-crypto-trade-lifecycle`，来源 PIR。核对[方案](../../plan.md)、[首轮派工](../../implementation-prompt.md)、[第 2 轮评审](../002/review-report.md)、[第 3 轮派工](repair-prompt.md)和[送审报告](implementation-report.md)。3.0.0 检查器返回 legacy，依 2.3.0 原协议人工复核。报告 SHA-256 为 `16b25a28d828987b9dbf65d0135a66fd17b9d50b324189ba588e61b83d2473e7`。
- 基线与 HEAD 均为 `be198625602b82572dfd27949afd4f08a233f338`，分支 `features/261213-trend-smc-full-chain`。基线至 HEAD、暂存区均为空。范围内 11 份未暂存、5 份未跟踪源文件。扣除外部 chart_compute.py，送审 15/15 路径与 SHA-256 匹配，对比第 2 轮为续改 7、沿用 8。报告概述的“续改 5 个”有误，逐文件表正确。三个原截图目录排除。
- 外部 chart_compute.py 和仓库 target 的 jar 分别与 trade-pulse-deploy 克隆的对应文件同摘要。git diff --check 的空白提示仅来自该外部文件。进程 1745453 所用仓库 jar 的 SignalPlanPoller 缺少 ChartBarClock 和 findLatestEnabledAt，进程 1724887 所用 /tmp/pir-r3-build 独立 jar 包含两者，副本 Java 源码与本工作区一致。隔离结果仅适用于后者。上述核验能确认产物差异，操作人待核实。
- A 实跑 `mvn -o -q -pl tradepulse-bootstrap -Dtest=SignalPlanPollerTest,SignalPlanPollerTradeBoundaryTest,SignalPlanPollerDeriveStopTargetTest,TradeTaskApiTest test`，31+9+5+36=81 项通过。B 的 [Java 全量日志](evidence/r3-1-java-full-suite.txt) 记录 1025 项通过。A 在 runtime/python 运行 `env -u PG_DSN .venv/bin/python -B -m pytest -q -p no:cacheprovider tests`，775 通过、20 跳过、35 警告。分别复跑[第 1 轮](../../evidence/review-r1-ordering.py)和[第 2 轮](../002/evidence/review-ordering.py)复现脚本，均退出 0。invalidate_live_state 在获取每个键的锁前已释放全局锁，原立即重试及双策略测试通过。
- A 复跑 [R3-4 静态检查](evidence/r3-4-selfcheck.py) 3/3 组通过，[离线模拟](evidence/r3-4-simulate.py) 142 项通过。阈值未复位、多成交、订阅暂停、错桶四个反例均命中预期断言。[R3-5 原替身](evidence/r3-5-stub-test.sh) 50/50 通过。另两份独立脚本的失败见上文。

## 本轮必达项与批次进度

| 范围 | 验收 | 判定 | 独立依据 |
|---|---|---|---|
| R3-1 | F-01 → AC-3 | PASS | 复用 UTC 日历时钟，二月线补写零计划、零影子、零订单，31 天月新鲜信号建计划，闰年收盘函数及 5m 正反向回归通过 |
| R3-2 | F-02 → AC-2 | FAIL | 延迟通知已消除多发，缺通知后实际补扫遗漏 |
| R3-3 | F-05 → AC-2 | FAIL | 立即重试成功，下一通知先到时补扫丢失 |
| R3-4 | F-03 → AC-3，回归 AC-1 | PASS | 复位后首次上穿唯一成交，19 个字段前后相同，正反例均复核 |
| R3-5 | F-06 → 隔离安全 | FAIL | 静态身份不符已拦截，检查后同名替换仍误删 |
| 批次 | AC-1 | PASS | 正式 API 创建记录与隔离 PG 同属主，策略 v1 引用 ACTIVE 指标，订阅 PAUSED/OFF → ACTIVE/PAPER，任务 AUTO |
| 批次 | AC-2 | FAIL | SMA、窗口、角色与即时重试已通过，事件覆盖仍缺失 |
| 批次 | AC-3 | PASS | 5m 模拟交易及复投满足原退出条件。环境清理缺陷单列为阻断项 |
| 批次 | AC-4 | UNVERIFIED | 人工确认、风控拒绝、停用恢复、诊断与多桶隔离待验 |
| 批次 | AC-5 | UNVERIFIED | 实盘准入、影子兼容待验 |
| 批次 | AC-6 | UNVERIFIED | 实盘回报、记账、对账恢复待验 |
| 批次 | AC-7 | UNVERIFIED | 交易所测试环境成交与外部核对待验 |

A 读取[交付版端到端证据](evidence/r3-4-green-final/paper_lifecycle_20261214T093325Z.json)核实 144/144，逐字段比对复投前后快照。只读查询隔离库 tradepulse_e2e，按任务 4、订阅 4、策略 9、桶 3 核对对象 ID，按 bar_time、signal_id、订单 public_id、order_id 关联。09:35:02 UTC 开启，09:30 和 09:35 开盘的信号均无计划。09:40 复位时 90 < SMA 103.6667，无信号。09:45 为 112 > SMA 104.3333，信号 7 对应计划 2，唯一 FILLED 买单和成交，持仓同桶。数量 1.2755102 × 112 = 142.8571424，手续费 0，保证金 71.4285712 加现金 9928.5714288 等于 10000。复投 changed=0、unchanged=1，最终信号/计划/订单/成交/持仓/影子为 3/1/1/1/1/0。F-04 回归实查表级 SELECT=false、INSERT=true，可读列仍仅四个冲突键。

## 阶段进度与执行质量

第 2 轮 0/3 → 第 3 轮 2/5。步骤 1 回归通过，步骤 2 整项新增 0/1，步骤 3 新增 1/1。批次 1/7 → 2/7，P0 为 2/4。计划内新派增量 0 项。已执行首交 1 轮、返修 2 轮。首次独立核验单笔成交为本轮，AC-2 尚未通过，完整核心链路历时和实际返工用时未记录。

## 核验限制与下一步

A 复查 B 的完整 HTTP 时间线和当前数据库，未再次等待整段实时行情。游标反例采用数据库替身，容器替换采用 Docker 替身。Java 全量沿用 B 日志。待验实盘场所、产品、授权与测试资产留在原方案。

连续两轮修复后，窗口截止、前驱重建、写失败置脏已分别通过原反例。第 4 轮转到事件调度入口，先记录接收、选取、提交与游标。若缺失事件未被选中，修正补扫进度或保留待重试事件。若已选中却无行，再查执行器去重和提交结果。清理路径同时核查创建返回值和删除目标。AC-4 的断线恢复及停用后零陈旧单都依赖可靠补扫，先收敛该共因，再推进同级验收。
