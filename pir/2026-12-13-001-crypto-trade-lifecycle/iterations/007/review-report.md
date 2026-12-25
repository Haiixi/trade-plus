# 第 7 轮独立评审 · 交易停用后的开仓与诊断

## 结论
CHANGES_REQUESTED

- **整体批次进度 42.9%（3/7）**。AC-1 至 AC-3 通过，P0 为 75%（3/4）。AC-4 仍需处理启停并发、冻结诊断和后续故障恢复与多桶隔离。AC-5 至 AC-7 待实盘阶段。
- **第 7 轮进度 33.3%（1/3）**。R7-2 通过，关闭 F-08。R7-1 的并发关闭和 R7-3 的最近执行链路未通过。
- **执行者评分 76/100**。100 分起，F-07 关闭成功后仍出现新订单扣 17 分，F-09 详情卡给出矛盾操作提示扣 5 分，被拒订单回退说明与重执行为不符扣 2 分。同一问题的证据缺口合并计分。

## 必修问题

### F-07 · 缺陷严重性 P0 · 关闭已成功返回，之前的执行请求仍能建出 NEW 订单

R7-1 → AC-4。第 6 轮七个串行反例已通过。本轮派工明确要求验证启停与派单交错。B 覆盖了预检后关闭再执行，报告保留了并发疑点。A 用两个真实请求和可控线程调度复现。

在仓库根运行 `python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/007/evidence/review-interleave.py`。脚本使用一次性源码副本、Spring MockMvc 与 Testcontainers。复用本轮交易测试的 5m PAPER 夹具，MANUAL 任务开启，生成信号计划、批准、取得预检令牌。用 Mockito spy 调用真实守卫并仅在其返回后暂停执行线程，另一线程经 API 默认关闭，查库确认关闭已经完成，再放行执行线程。结果如下。[复现脚本](evidence/review-interleave.py)

```text
REVIEW disabled before insert enabled=false orders=0
REVIEW execute HTTP=200 final enabled=false orders=[NEW]
```

关闭事务查找并撤销挂单时，执行事务尚未插入订单。执行请求沿用先前的许可，关闭完成后才插入。测试验证到建单，库中没有运行撮合。该结果违背关闭立即生效及零新增开仓单要求。[计划执行](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java#L282) · [交易守卫](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/TradePlanOpeningGuard.java#L32) · [关闭撤单](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java#L549)

**关闭条件**。让建单和关闭、暂停在同一任务上有明确的事务先后关系。关闭先完成时拒绝开仓，建单先完成时关闭须能看见并撤销未成交单。覆盖人工执行、自动执行、预检后状态变化与双线程交错。复验旧计划、新鲜有效信号、无任务计划、合法减仓。证明无遗留 NEW、无错误成交或账务变化，无死锁。若通过行锁串行化，核查锁获取顺序、事务内缓存读及 REQUIRES_NEW 写说明涉及的资源。

### F-09 · 缺陷严重性 P1 · 冻结和解冻待恢复时，详情的最近拦截仍显示等待人工确认

R7-3 → AC-4。LAST_REJECTION 已按冻结、解冻待恢复和真正 MANUAL 给出不同提示。任务 78 在冻结期与解冻后返回的 recentFlow.lastShadow.reason 均为 MANUAL，reasonDetail 为“账户已冻结，未自动执行”。组件先按枚举渲染“等待人工确认”，再显示冻结说明。原回放只排除了“执行方式为人工确认”这一长句，遗漏另一处短标签。[详情渲染](../../../../apps/web/src/features/trades/components/TradeDetail.tsx#L571) · [枚举映射](../../../../apps/web/src/features/position/shadowLabels.ts#L12) · [诊断逻辑](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskDiagnosisService.java#L321)

在仓库根执行 `python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/007/evidence/review-flow.py`。同一离线 Chrome 回放先通过 B 的 10 个检查，再检查真实组件的完整诊断文字。duringFreeze、afterUnfreeze 两个场景均出现“最近拦截 / 等待人工确认 / 账户已冻结，未自动执行”，退出 1。真实 MANUAL 对照正确。[完整页面检查](evidence/review-flow.py) · [送审响应](evidence/r7-1-trade-control-20261215T123219Z.json)

**关闭条件**。冻结、暂停、解冻待恢复和恢复后保留的历史拦截均须准确区分，检查诊断列表和最近执行链路两个区域。保留真实 MANUAL 的人工提示和已验证的恢复动作。兼容旧 MANUAL 影子及已有明细字段。

## 已通过范围和评审裁决

- **F-08 关闭**。第 6 轮关闭后与重开后重执均返回 409，计划 REJECTED，唯一订单 CANCELLED。隔离库历史计划 19、27 和新计划 36 均终止，订单 11、16、21 保持 CANCELLED，无成交。重复对账、历史清理、有效成交和撤单重执回归通过。[对账实现](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanReconciler.java#L68) · [测试](../../../../tradepulse-bootstrap/src/test/java/com/tradepulse/trade/TradePlanOpeningGuardApiTest.java#L459)
- **被拒订单提示为 P2 建议**。A 将一张测试订单置为 REJECTED 并走真实对账、预检与重执。先返回 APPROVED 和“已回退为待执行，需重新预检”，重执得到 409、计划 REJECTED，仍仅原先一张被拒订单。拒单保护和幂等有效，但提示让用户进行无效操作。建议改为说明原订单被拒及重新计算入口，避免暗示凭同一计划可再次建单。保留 clientOrderId 规则。此项不阻断撤单验收。[拒单回退](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanReconciler.java#L163) · [重执处理](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java#L319)
- **允许保留审批状态和自动执行前置检查**。执行时被拦截的已批准计划可保留 APPROVED 和原因，自动执行在升级审批前被拒时保留 DRAFT。两者串行复验均未新增订单。前置检查可避免提前升级审批，F-07 仍需解决事务交错。接口文档第 116 行将两种情形概括为“保持 APPROVED”，建议按原状态分别写明。[接口文档](../../../../docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md#L116)

## 版本、证据与回归

2026-12-15，独立 A 评审 `pir/2026-12-13-001-crypto-trade-lifecycle` 第 7 轮。PIR 自行规划，校验器识别 legacy，沿用 2.3.0 人工核验。[方案](../../plan.md) · [初始派工](../../implementation-prompt.md) · [来源评审](../006/review-report.md) · [本轮派工](repair-prompt.md) · [实施报告](implementation-report.md)

- 分支 `features/261213-trend-smc-full-chain`，基线和 HEAD 均为 `be198625602b82572dfd27949afd4f08a233f338`。基线至 HEAD、暂存区差异为空。范围内 19 份未暂存、8 份未跟踪，单列外部 chart_compute.py。三个原有截图目录排除。26 个归属文件完整摘要匹配，其中前轮 16 个原样沿用，本轮增加 8 份已跟踪改动和 2 份新文件。31 份声明摘要的附件前 16 位全部一致，凭据扫描文件未声明摘要。实施报告 SHA-256 为 `b76737c9ed764037ed64fc5d8ef106bebb43fbb189a2d360ad2b77cb095f0455`。
- A 复跑[原控制探针](../006/evidence/review-control.py)，7/7 返回 409，五组零订单，两组仅原 CANCELLED。独立并发探针运行三个 Java 测试类，原有 32 项均通过，两个附加检查中拒单对照完成、并发关闭失败，总计 33/34。B 的 Java 定向 192 项、Python 804 通过 20 跳过、Web 122 通过记录已核对。[Java](evidence/r7-1-main-java-focused.txt) · [回归](evidence/r7-1-regress.txt)
- A 复查 B 的正式时间线 261/261、模拟成交回归 144/144，两次复投各 19 个字段一致。只读联查隔离库任务 77–80。77 人工成交一笔，78 恢复后自动成交一笔，79 两笔成交一笔撤销，80 一笔成交。前 3 个任务已关闭，账户现金加保证金均为 10000，持仓和订单资金桶一致。A 使用已有签名行情记录及当前库终态，界面检查为真实组件的离线回放。[时间线](evidence/r7-1-trade-control.txt) · [回归快照](evidence/r7-1-real-chain/paper_lifecycle_20261215T131548Z.json)

## 验收与下一步

| 范围 | 结果 | 依据与缺口 |
|---|---|---|
| R7-1 / F-07 | FAIL | 五个串行场景已通过，并发关闭后新增 NEW |
| R7-2 / F-08 | PASS | 撤单终态、重执和历史清理通过 |
| R7-3 / F-09 | FAIL | 诊断主文案通过，最近拦截仍误报 |
| AC-1 | PASS | 新建、订阅和启停归属回归通过 |
| AC-2 | PASS | 运行器及重试沿用第 5、6 轮独立证据，本轮无相关源码变化 |
| AC-3 | PASS | 任务 80 唯一成交、复投及资金一致 |
| AC-4 | FAIL | 第一组 R6-1 通过，R6-2、R6-3 部分修复。停更、指标失效、断线重启及多桶反向隔离待验 |
| AC-5 | UNVERIFIED | 实盘准入待验 |
| AC-6 | UNVERIFIED | 实盘记账和恢复待验 |
| AC-7 | UNVERIFIED | 测试环境成交与核对待验 |

第 6 轮计划内交付 1/3 → 第 7 轮修复 1/3。步骤 4 新关闭 1 个缺陷，第一组整项仍为 1/3。本轮计划内增量 0，P0 3/4，批次 3/7。已执行计划交付 2 轮、修复 5 轮。B 记录本轮约 6 小时 20 分钟，其中代码修复与测试约 2 小时。首条核心链路通过见第 5 轮，首轮生效至通过及累计返工精确用时未知。

第 8 轮集中修复 F-07、F-09。串行前置检查及单一诊断字段都已证实不足，改用双请求交错与同页双区域断言。启停和故障诊断共用执行与展示路径，先恢复这两项，再派剩余 AC-4。全部 P0 通过后派 P1。
