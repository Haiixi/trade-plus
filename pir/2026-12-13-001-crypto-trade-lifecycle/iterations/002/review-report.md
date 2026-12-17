# 第 2 轮独立评审 · 数字货币交易全链路

## 结论
CHANGES_REQUESTED

- **整体批次进度 14.3%（1/7）**。AC-1 通过。AC-2、AC-3 待修复，AC-4 运行控制和 AC-5 至 AC-7 实盘交付待验。
- **第 2 轮进度 0%（0/3）**。R2-1 缺日历周期边界，R2-2 存在多发和漏发，R2-3 缺新鲜上穿与两侧复投证据。AC-1 回归和补充项 F-04 通过，均单列。
- **本轮执行者评分 60/100**。从 100 分扣 F-01 日历边界 10 分、F-02 乱序多发 12 分、F-05 写失败后漏发 8 分、F-03 样例与快照缺口 6 分、F-06 清理范围 4 分。按派工逐项判定，计分独立于通过数。

## 发现的问题

### F-02 · P0 · 通知跳过已入库的中间行情时多发 SELL

R2-2 / AC-2。首轮迟到事件读到未来状态的特例已修复。本轮快路径只比较时间大小。库里已有第 4 根，通知先到第 5 根时，策略沿用第 3 根的状态。迟到重放只能修正后续状态，已经发出的第 5 根信号仍在。两个时间键不同，数据库的唯一索引允许两条同时落库。信号可能进入自动交易，严重性据此上调。[executor.py 第 265–305 行](../../../../runtime/python/tradepulse_runtime/strategy_runner/executor.py#L265)

用送审的三期 SMA、模块变量和真实 handle_candle，按事件时间截取相同的已入库五根行情。收盘价为 13、13、13、9、9。顺序通知只在第 4 根 SELL，13 → 11.6667。按 1、2、3、5、4 通知时，先在第 5 根多发 SELL，13 → 10.3333，随后第 4 根也发 SELL。送审正例末值为 14，未区分两种路径。关闭时须核对每个时点及持久化集合，验证通知与补扫交错、重复、第 6 根后续决策。只在有连续处理依据时用增量状态。[独立复现](evidence/review-ordering.py)

### F-01 · P0 · 月线和年线的交易生效边界偏移

R2-1 / AC-3。任务创建支持 1M、1y。新守卫在权限观察、影子和反向平仓之前，位置正确。收盘时间却使用固定 30 天、365 天，偏移可绕过开启时间及陈旧检查。用本次 Maven 编译产物，在 JShell 调用 SignalPlanPoller.barClosedAt，与 ChartBarClock.closeTime 和行情聚合的 UTC 日历口径对照。以下均为 UTC 零点。[周期换算](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java#L1232) · [交易支持周期](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/support/ExecutionConfigFactory.java#L31) · [日历收盘](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/chart/support/ChartBarClock.java#L36)

| 开盘与周期 | 应收盘 | 实际换算 | 差值 |
|---|---|---|---|
| 2026-02-01 1M | 03-01 | 03-03 | +172800 秒 |
| 2026-01-01 1M | 02-01 | 01-31 | −86400 秒 |
| 2024-01-01 1y | 2025-01-01 | 2024-12-31 | −86400 秒 |
| 2026-02-01 5m | 00:05 | 00:05 | 0 |

例如 3 月 1 日 00:01 开启，00:02 补写已收盘的二月线。按计算值 3 月 3 日，代码第 242、259 行的两个 isBefore 均为假。这里实测的是时间函数，守卫结果由条件推导。关闭时统一 UTC 日历计算，实测二月补写零计划、零自动开平仓，31 天月和闰年新鲜合法信号可通过，保留 5m 成交与反向保护。

### F-05 · P1 · 写信号失败后，同一事件重试静默漏发

R2-2 / AC-2，本轮新增。执行器先更新 last_open_time 或安装新状态，随后引擎批写信号。首次 insert_signals 提交前抛错，游标未前移，重试却命中 clean 同时间早退。以 13、13、13、9、14 为输入，第 4 根首次写入注入 ConnectionError，恢复后再处理第 4 根，记录为空，预期恰一条 SELL。需使失败后所有受影响策略都能重算或重送，成功后重复保持幂等。[复现](evidence/review-ordering.py#L21) · [缓存](../../../../runtime/python/tradepulse_runtime/strategy_runner/executor.py#L266) · [批写](../../../../runtime/python/tradepulse_runtime/strategy_runner/engine.py#L387)

### F-03 · P1 · 成交样例未验证有效上穿，复投前快照不足

R2-3 / AC-3。隔离库按任务 1 的订阅联查 candles、signals、position_plans，按 open_time 排序。预热末根 close=100、SMA=101。P、S、F 的 close/SMA 分别为 110/103.6667、111/107、112/111。唯一一次由下向上穿越发生在开启前的 P。策略只判断 close > sma，连续产生 3 条 BUY。时间守卫挡住 P 和 S，F 已在均线上方，能验证过滤和唯一成交，尚缺新鲜行情首次跨阈值触发。[策略](../../../../scripts/e2e/paper_lifecycle_check.py#L110) · [绿灯记录](evidence/r2-3-green.json)

复投前只取持仓数量和现金，成交用条数比较。金额求和与资金桶 ID 核对均取自复投后，阶段表只存计数和现金。复投前缺失成交数量或桶 ID 仍可通过。保留 P/S 反例，另以独立任务或明确的阈值复位段验证预热无信号、新鲜跨越一次、复投零新增。两次都要记录并比较同一桶、非空持仓、成交总量和现金，缺字段即失败。[快照](../../../../scripts/e2e/paper_lifecycle_check.py#L1099) · [金额核对](../../../../scripts/e2e/paper_lifecycle_check.py#L1215)

### F-06 · P1 · 隔离栈清理缺少资源归属核验

本轮新增，关联 R2-3 的隔离要求。up 可复用同名容器，down 在没有本次启动记录时也会按名字强制删除。用导出的 Bash 函数替代 docker，令 inspect 成功、只打印参数，运行目录指向 /dev/null，容器名用 review-unowned-placeholder。down 实际请求了 `docker rm -f review-unowned-placeholder`。模拟调用没有接触真实容器。stop_pid 也只核对 PID 存活，旧 PID 被其他进程复用时有误停风险。关闭时核对创建归属、容器身份与进程启动身份，以替身验证复用资源、陈旧记录和正常重复清理。[启动](../../../../scripts/e2e/paper_lifecycle_env.sh#L143) · [清理](../../../../scripts/e2e/paper_lifecycle_env.sh#L405)

## 已检查的任务包与证据

- 2026-12-14，代理 A 独立复核 `pir/2026-12-13-001-crypto-trade-lifecycle` 第 2 轮。对照[原计划](../../plan.md)、[首次派工](../../implementation-prompt.md)、[首轮报告](../../implementation-report.md)、[来源评审及补充](../../review-report.md)、[活动派工](repair-prompt.md)、[本轮报告](implementation-report.md)。来源 PIR。3.0.0 检查器返回 legacy，沿用 2.3.0 人工核对。
- 分支 `features/261213-trend-smc-full-chain`，基线和 HEAD 均为 `be198625602b82572dfd27949afd4f08a233f338`。基线至 HEAD 和暂存区差异为空，核对 10 个未暂存及 5 个新增业务文件，路径与字节 SHA-256 15/15 匹配。首轮 5 个中 db.py 沿用，4 个续改。三个既有截图目录排除。git diff --check 通过。
- 独立运行 `mvn -o -q -pl tradepulse-bootstrap -Dtest=SignalPlanPollerTest,SignalPlanPollerTradeBoundaryTest,SignalPlanPollerDeriveStopTargetTest,TradeTaskApiTest test`，Surefire 分别 31、6、5、36，合计 78 通过。runtime/python 下运行 `env -u PG_DSN .venv/bin/python -B -m pytest -q -p no:cacheprovider tests`，768 通过、20 跳过、35 警告。原 [R1 复现](../../evidence/review-r1-ordering.py) 两序列均为空。仓库根运行 `runtime/python/.venv/bin/python -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/002/evidence/review-ordering.py` 得到 F-02、F-05，退出 1。
- 只读复核隔离 PG 的任务 1、策略 7、订阅 1、桶 1。订单和计划以 public_id 关联，计划以 signal_id 关联，成交以 order_id 关联。对照[库内查询](evidence/r2-3-db-evidence.sql)、[旧栈反例](evidence/r2-3-red-old-stack.json)、[新栈结果](evidence/r2-3-green.json)、[重启记录](evidence/r2-3-runner-restart-backfill.txt)。旧栈第 28 项捕获 1 计划 1 订单，新栈 88/88 通过。P 早于开启约 2 秒，S 已逾 324 秒，均无计划。仅 F 关联信号 3、计划 1、订单 1，成交 1.2755102 × 112，费用 0，保证金 71.4285712，现金 9928.5714288，合计 10000。复投响应 changed=0、unchanged=1。
- F-04 关闭。对照[安装与收权记录](evidence/f04-real-pg.txt)，实查 sandbox 的 signals 表级 SELECT=false、INSERT=true，可读列恰为 strategy_id、instrument_id、interval、bar_time。SET ROLE 后 EXPLAIN INSERT ON CONFLICT 使用 uq_signals_strategy，读取 payload 被拒。重启补扫后任务 1 仍为 3 条信号。旧宽授权到列授权的过程沿用送审记录。

## 本轮必达项与批次进度

| 范围 | 对应结果 | 判定 | 依据 |
|---|---|---|---|
| 本轮 | R2-1 → AC-3 | FAIL | 5m 守卫通过，支持的日历周期仍有 F-01 |
| 本轮 | R2-2 → AC-2 | FAIL | 原用例和迟到正例通过，F-02、F-05 可复现 |
| 本轮 | R2-3 → AC-3 | FAIL | 一单账务吻合，F-03、F-06 待修 |
| 批次 | AC-1 配置与启用 | PASS | 四个对象 ID 与数据库吻合，账户、策略、指标归属一致，v1 引用 ACTIVE 指标，OFF → AUTO，订阅、桶均 ACTIVE |
| 批次 | AC-2 时点和信号 | FAIL | SMA 第 3/5 根为 11/13，HTF、区域共用截止窗口，权限已修，状态一致性待修 |
| 批次 | AC-3 模拟成交 | FAIL | 日历边界和有效跨越、复投前后证据待闭合 |
| 批次 | AC-4 运行控制 | UNVERIFIED | 待验人工、拒绝、停用恢复、故障诊断及多桶反向范围 |
| 批次 | AC-5 实盘准入 | UNVERIFIED | 当前 LIVE 仍走影子，首发交易所和产品待定 |
| 批次 | AC-6 实盘账务 | UNVERIFIED | 既有 apply_live_fill 的 allocation_id 引用及受理回执处理待后续验证 |
| 批次 | AC-7 测试网成交 | UNVERIFIED | 待选定市场的授权、测试资产和外部对账 |

## 阶段进度与执行质量

第 1 轮首交通过 1/3，第 2 轮返修通过 0/3，两个分母对应不同派工。步骤 1 回归成功，步骤 2 首次关闭列权限问题，步骤 3 首次核实 5m 旧行情零单和新鲜一单账务。首轮四个问题关闭 1/4，新增两项。步骤 2、3 整项新增 0/2，P0 仍为 1/4，批次 1/7 → 1/7。本轮计划增量 0 项。累计计划交付 1 轮、缺陷修复 1 轮。核心链路尚待整体验收，实际返工耗时未记录。

## 核验限制与下一步

本轮复用 B 的签名 HTTP 运行记录并复查隔离库，A 未重建整套环境或重放完整 HTTP 时间线。乱序及写失败反例使用真实引擎与数据库替身。30 秒重放预算按步骤检查，已有单步超时测试，未测大规模并发延迟。Java 全量 524 项仅有 B 的统计摘要。浏览器、实盘和测试网均未在本轮操作。

第 3 轮合并派修 F-01、F-02、F-03、F-05、F-06。先分别对照日历时钟、窗口内已有的前驱、写入提交点和成交两侧快照，再走同一业务入口。AC-4 的恢复、反向隔离和诊断复用信号与订单基线，待该基线通过再推进。P1 在 P0 全部独立通过后派发。
