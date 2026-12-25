# 第 18 轮独立评审报告：交易作用域计划隔离与迁移安全

- 任务：`2026-12-13-001-crypto-trade-lifecycle`
- 分支：`features/261213-trend-smc-full-chain`
- 送审源码：`f256c84436285911973254a17cbe9364830b59bf`（父提交 `6934ae7f719848273d2c63f54f81662af5c81223`）
- 评审时间：2026-12-20 15:16–15:34 CST
- **结论：CHANGES_REQUESTED。R18-2、R18-3 通过；R18-1 未关闭，F-17 仍开放并新增 F-20、F-21；AC-4 仍 FAIL。下一轮迭代 19。**
- PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"FAIL","AC-5":"UNVERIFIED","AC-6":"UNVERIFIED","AC-7":"UNVERIFIED"}
- 本轮执行者评分：**82/100**（从 100 逐笔扣分：有归属持仓已有错标不重算 −12；事件键缺少持仓身份导致不同无归属持仓合并告警 −4；全量 Java 非一次全绿且真实迁移跨进程窗口未闭环，交付验收证据仍有限 −2）。

## 一、结论与进度

| 项 | 结果 | 依据 |
|---|---|---|
| R18-1 / F-16 至 F-17 / AC-4 | **FAIL** | 交易作用域查询、匹配器、内存去重和双交易主路径通过；但已有错标的有归属持仓被直接跳过（F-17），无归属持仓共享旧计划时持久事件键仍只含计划不含持仓（F-20） |
| R18-2 / F-18 | **PASS** | 三处计划查询已经在仓库 SQL 内先按 `trade_task_id` 过滤、再 LIMIT 50；详情/风控/标签调用方已切换，有 50 条界限与关联测试 |
| R18-3 / F-19 | **PASS（核心行为）** | V66 未确认时带归属 PAPER 单不被静默按旧四键落账；写路径先确认、失败回滚保持订单 NEW，可重试。真实跨进程迁移窗口未由 A 独立复跑，见限制 |
| AC-1、AC-2、AC-3 | PASS（保持） | 前轮已验收；本轮聚焦回归未发现基础链路由本轮引入的失败 |
| AC-4 | FAIL | R18-1 未全部闭环；不再接受“已有标签不改写”为边界，见 F-17 |
| AC-5 至 AC-7 | UNVERIFIED | 实盘准入、对账及测试网成交不在本轮范围 |
| 本轮执行者评分 | **82/100** | 见逐笔扣分 |
| 本轮新增开放发现 | F-20（P1）、F-21（P2 既有） | F-17 保留开放，关闭条件未满足 |

- 整体验收进度：AC-1 至 AC-3 PASS、AC-4 FAIL、AC-5 至 AC-7 未验证，**3/7 = 42.9%**；P0 为 **3/4 = 75%**。
- 本轮目标进度：**2/3 = 66.7%**（R18-2、R18-3 通过；R18-1 失败）。本轮是缺陷修复轮，不计为计划内增量交付。
- 第 18 轮将 F-16 的跨交易选计划、F-18 的全局截断、F-19 的迁移窗口旧四键写入按原关闭条件闭环；F-17 只闭环“对未打标持仓不再错选”的部分，历史已错标的有归属持仓仍永久保留。

## 二、送审核验与评审方法

1. **基线一致。** 评审前 `git ls-remote origin refs/heads/features/261213-trend-smc-full-chain`、本地 HEAD 及送审文档提交均为 `243bbdde4bae34f398428566806ed8a1572fe20f`，其父提交为源码提交 `f256c84436285911973254a17cbe9364830b59bf`；源码父提交为 `6934ae7`。`6934ae7..f256c84` 共 17 个文件、**+2488/−190**，均为本轮允许路径：Java 5 个主源码、5 个测试、2 个规格/API 文档、Python 2 个主源码、3 个测试。未修改旧迁移，V66 本轮未变；第 17 轮报告/证据补齐在文档提交中，未混入源码提交。
2. **材料齐全。** B 已在 `iterations/018/implementation-report.md` 报告约束、偏离、命令、结果和证据；初评发现的 `history[16].implementation_report: null` 已在本评审状态更新中纠正为 `iterations/017/implementation-report.md`。B 如实披露全量 Java 不是一次全绿：1260 中 1256 通过，4 个出网相关失败在出网可达时复跑 26/26；本评审不把空档描述成一次性全量通过。
3. **三路独立复核 + 主审取证。** 主审复读查询、匹配器、标签对账、告警事件键、Python schema 探测与写路径，并运行可行的聚焦测试；Java 协审复核标签/告警/仓储/视图并运行 59 个纯单元用例；Python 协审复核 schema 确认、claim、成交/强平路径、DDL 权限并运行聚焦与全量；Web 协审复核 API/规格契约、事件键与实际 `AlertEventService` 合并行为。三路均未修改源码、未提交 git。
4. **独立实跑结果：**
   - 主审 Python 聚焦：`test_execution_margin.py`、`test_execution_liquidation.py`、`test_execution_limit_orders.py` → **139 passed**（[日志](evidence/review-r18-python-focused.txt)）。首次调用暴露本机 uv 缺 dev 依赖/`psycopg-binary` 的环境问题，补齐后重跑；生成且已清理未跟踪的 `runtime/python/uv.lock`。
   - 主审 Java 聚焦：5 个测试类共 68 个用例 → **59 passed，9 errors**，全部错误为 `PositionPlanLifecycleApiTest` 的 Spring 启动阶段 `Could not find a valid Docker environment`，没有执行到断言（[日志](evidence/review-r18-java-focused.txt)）。这 9 个不计通过，也不当作业务失败。
   - Python 协审另跑 3 个聚焦文件 **134 passed / 17 skipped**、全量 **879 passed / 34 skipped**（exit 0）；与实施报告的 880/33 差 1 个 skip，无失败。Java 协审的 4 个纯单测类 **59 passed / 0 failed**。两者均未独立复跑真实 PostgreSQL / Spring 环境。
5. **验证限制：** A 本机无 Docker/可用 PostgreSQL，真实 PostgreSQL 用例只能核对源码、B 的落盘证据与协审静态推导；F-17、F-20、F-21 为源码可复核的确定性调用链缺陷，未在本机真实数据库复现。B 的 28 个真实 PostgreSQL 证据、隔离 PAPER 栈 212 + 76 + 59 项和 7 项变异是实施方证据；本轮不把它们计作 A 独立实跑。Python 协审指出跨进程“旧 schema 启动→V66 提交→同一 worker 恢复”尚未端到端串跑，仅有事务级模拟/探测异常与重试用例；该缺口不阻止 R18-3 的核心关闭，但在最终交付中仍需保留为验证边界。

## 三、必达项逐项复核

### R18-1（F-16、F-17）：止损止盈告警与标签对账只认本交易计划 — FAIL

- **通过部分：** `PositionPlanRepository.findExecutedCandidatesFor` 在查询层按 `tradeTaskId` 走相等/`IS NULL` 分支，再 `PageRequest.of(0,50)`；`PositionPlanMatcher.latestFor` 运行时比较 `tradeTaskId`，NULL 仅匹配 NULL。`PositionRiskMonitor` 内存键含 `positionId`，换计划/条件消失只清同一持仓的 `plan:*`；双交易各自触发/节流/清除测试及 42 个风险监控单测通过。`PositionTagReconciler` 对无标签持仓已走同一作用域 helper，同桶双交易未打标时能分别写入本计划标签。未证实有归属持仓的止损止盈再跨交易选计划。
- **未通过部分 1（F-17）：** 标签对账在读取交易归属和计算本交易正确计划前，对所有已有标签行直接 `continue`，有归属的持久错标永远不会被纠正；报告/规格还把“不改写”写成既定边界，与 [R18-1-c](repair-prompt.md#L32) 的硬性要求冲突。
- **未通过部分 2（F-20）：** `AlertEventService` 仍会把同 `eventKey` 的告警在静默窗口内合并。对无归属旧持仓，不同 `positionId` 的持仓可以匹配同一份 NULL 计划；`PositionRiskMonitor` 的进程内键虽含 `positionId`，落库事件键却只含 `planPublicId`，因此不同持仓触发仍合并成一条，违反 R18-1-b。

### R18-2（F-18）：先按交易过滤再 LIMIT — PASS

- `PositionPlanRepository` 已删除无归属过滤的全局查询；`PaperPositionViewService`、`PositionRiskMonitor`、`PositionTagReconciler` 均调用作用域 helper，固定 50 条在过滤后的结果集内截断。新增的 50 条干扰、NULL 归属、详情/告警/标签关联测试覆盖预期；Java 纯单测 59 个与主审可运行的 59 个无失败。真实 PG 下两条新增 API 测试未能由 A 独立执行，保留为环境验证缺口，不否定静态与单元证据已闭环 F-18；下轮不得回退此设计。

### R18-3（F-19）：V66 未确认时带归属 PAPER 成交不回退旧四键 — PASS（核心）

- `db.py` 在 schema 未知/未就绪时重新探测列并缓存结果；PAPER 有归属单在 V66 未确认时由 claim 谓词留在 NEW，无归属旧 PAPER 与 LIVE 仍可领取。`load_account_position` / `load_margin_position` / `apply_fill` / `apply_margin_fill` / 强平单入口在写入前经 `_require_trade_scope_schema`，失败抛 `TradeScopeSchemaNotReady`；`engine._process_paper_order` 捕获后回滚、记录等待且订单不变，下一轮可重试。14 个 schema 用例覆盖旧缓存为假、探测异常、写入拒绝；主审 139 个聚焦用例与 Python 协审全量 879 通过支持主路径。保留验证边界：没有 A 独立运行的真实跨进程迁移时序，且 B 的 28 个真实 PostgreSQL 证据未被 A 复跑。

## 四、开放发现与关闭条件

### F-17 [P1，仍未关闭] 有归属持仓的已有错误标签被永久跳过，未按本交易计划重算

- **位置：** [`PositionTagReconciler.java:48-50`](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionTagReconciler.java#L48-L50) 先检查已有标签即 `continue`；[`:52-63`](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionTagReconciler.java#L52-L63) 才是本交易计划查询、匹配和写入。硬性要求见 [repair-prompt.md:32](repair-prompt.md#L32)。报告 [implementation-report.md:55](../018/implementation-report.md#L55) 及 [设计文档:443](../../../../docs/superpowers/specs/2026-12-11-paper-margin-short-leverage-design.md#L443)、[API 文档:296](../../../../docs/superpowers/api/2026-12-11-paper-margin-short-leverage-api.md#L296) 将“不改写已有标签”列作边界，实际与要求冲突。
- **触发与影响：** 取第 17 轮真实可达情形，同账户/标的/同桶/同方向 T1、T2，T1 持仓 `trade_task_id` 非空，P1 为 `POSITION`、风险预算 100；P2 为 `SWING`、风险预算 500。T1 已被上一轮错写成 `SATELLITE/SWING/500`，现在即使存在可唯一确定属于 T1 的 P1，对账首先看到已有标签便跳过，`Layer/Period/RiskAmount` 永远是错计划的持久值。归属已知，不涉及“猜测旧持仓归属”。这不是仅展示问题，而是把错误交易计划属性持续写给用户。
- **最小关闭条件：**
  1. 对 `trade_task_id != null` 的持仓，不因已有标签跳过；按本交易候选计划计算 `layer/period/riskAmount`（若标签持久化了其他计划派生字段，如 `riskPct`，一并从本交易计划重算）。已有行正确则幂等不写；不一致则原地更新已有行，保留 `id/createdAt`，不新增重复行。仅 `trade_task_id IS NULL` 的旧持仓保留原标签，并在报告写明无法判定的边界。
  2. 覆盖“已有错误标签的有归属持仓 + 两笔同桶同方向交易”：对账后各自改正为本交易计划的层、周期、风险金额；另一持仓不受影响；再次对账幂等、不新增行；另覆盖已正确标签不无谓写入。
  3. 同步删除/更正报告、设计、API 中与 R18-1-c 相冲突的“已有错误标签不改写”表述；错误标签的可判定来源是 `trade_task_id` 与当前作用域候选计划，不是标签表是否有来源列。

### F-20 [P1，新增] 事件键缺少持仓身份；两个无归属持仓共享同一旧计划时告警被合并

- **位置：** [`PositionRiskMonitor.java:401-411`](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionRiskMonitor.java#L401-L411) 的事件键为 `sl-tp:<accountId>:<instrumentId>:<planPublicId>:<kind>`，无 `positionId`；[`:117-121`](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionRiskMonitor.java#L117-L121) 的内存键包含 `positionId`；[`PositionPlanMatcher.java:34-48`](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/domain/PositionPlanMatcher.java#L34-L48) 的 NULL 归属允许任何无归属持仓匹配同一 NULL 计划，并按同方向回退；[`AlertEventService.java:55-63`](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/alert/service/AlertEventService.java#L55-L63) 对相同 `eventKey` 在静默窗口内只累加 `aggregatedCount` 并保存原事件。
- **触发与影响：** 同一账户、同一标的、同方向的两个无归属持仓 A、B（不同资金桶）共享同一份 `trade_task_id=NULL` 的旧计划，A、B 均触及止损。内存去重因 `positionId` 不同分别放行两次 `publish`，但落库键相同：第二条被合并为第一条的 `aggregatedCount=2`，只保留第一条的 `positionId` 和告警追溯信息。R18-1-b 明确要求“不同持仓”的告警不得合并，且本轮专门保留了无归属兼容路径，因此不能以“旧数据”忽略。严重性定 P1 是因为告警归属/独立计数错误直接违反本轮显式验收条件；实际是否已被用户触发取决于同计划多无归属持仓，本机未用真实库复现。
- **最小关闭条件：**
  1. 事件键加入稳定持仓身份（如 `positionId`），保持同持仓同计划重复触发原有静默窗口节流；不能用“多发布一条同键事件”或取消全局静默来规避。核算最坏长度，确保仍不超过 `alert_events.event_key VARCHAR(160)`（现有 139 字符 + 最多 19 位 `positionId` + 分隔符仍小于 160），处理 `positionId == null` 的测试夹具而不让不同已知持仓碰撞。
  2. 新增确定性告警用例：两个无归属、同账户/标的/方向、不同持仓（不同资金桶）共享同一 NULL 计划，各自触发后事件键不同，经真实 `AlertEventService` 或等价事件分发/DB 持久化断言得到两条独立事件，各自 `positionId`、`aggregatedCount=1`；同一持仓/同一计划重复轮询仍只产生一条或按原节流聚合；有归属双交易现有测试继续通过。
  3. 同步更新 [设计文档:444](../../../../docs/superpowers/specs/2026-12-11-paper-margin-short-leverage-design.md#L444) 与 [API 文档:297](../../../../docs/superpowers/api/2026-12-11-paper-margin-short-leverage-api.md#L297) 的事件键契约及长度说明。

### F-21 [P2，既有但影响标签闭环] 标签对账只扫描无排序的前 200 行，目标持仓可能永远不被处理

- **位置：** [`PositionTagReconciler.java:36,45`](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionTagReconciler.java#L36-L45) 固定 `findAll(PageRequest.of(0,200)).getContent()`，不翻页、不筛选待处理行。既有行为，报告第 231 行已披露；不是本轮引入。
- **触发与影响：** 数据库中已有 200 行已打标/零数量/非目标持仓位于首页时，目标未打标持仓或已有错误标签的有归属持仓位于第 201 行，每轮调度都看不到它；`buildTag` 或 F-17 新纠正逻辑永远不会执行。它与 F-17 的“有归属错标必须按当前计划重算”直接相碰，若只修跳过逻辑而保留首页扫描，超过 200 行后的错标仍不会自愈。
- **关闭条件：** 随 F-17 一起改为遍历全部需要核对的持仓（按状态/缺失或错标条件过滤后分页/键集循环均可，避免每轮无界加载），不遗漏已打标但需要重算的有归属行；补“>200 行且目标不在首页”的确定性用例，证明目标错误标签被改正、未打标被补齐或不受影响，二次对账幂等。该既有 P2 不单独作为本轮否决点，但关闭 F-17 时必须一并覆盖。

### 非阻断观察（不新增 F 编号）

- **计划消失时旧内存键未清理（既有 P2 风险，未证实可达）：** [`PositionRiskMonitor.java:333-335`](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionRiskMonitor.java#L333-L335) `plan==null` 直接返回，未清该 `positionId` 的旧 `plan:*` 键。如果已执行计划被回退/删除后同一 `publicId` 再次出现，旧键会抑制提醒直到持仓关闭；未见常规业务 API 有这种回退入口，建议后续补清理与回归，不纳入本轮必达。
- **一个计划对应多条有效持仓的唯一性依赖业务不变量：** V66 无硬唯一约束，而 `TradeTaskService` 允许重新启用时重绑资金桶。若数据异常造成同计划匹配两条有归属持仓，F-20 的事件键即使加入 `positionId` 可避免合并，但其它“一计划一持仓”假设仍需数据一致性测试；本轮不要求新增迁移，报告需保留风险。
- **验证证据边界：** A 无 Docker/PG，未独立执行真实 PostgreSQL、Spring 上下文和跨进程迁移窗口；B 的真实链路、变异与 28 个 PG 用例为实施方证据，A 只核对落盘输出和静态调用链。无归属旧持仓不再借用交易计划、前后端与引擎同批升级 V66、升级后旧持仓的可见代价均与设计一致；但“已有错误标签不改写”不再是可接受边界（F-17）。

## 五、限制与证据索引

- 主审独立日志：[Java 聚焦 68 个用例（59 passed / 9 环境 errors）](evidence/review-r18-java-focused.txt)；[Python 聚焦 139 passed](evidence/review-r18-python-focused.txt)。
- 实施方交付：[implementation-report.md](../018/implementation-report.md)、[evidence/](../018/evidence/)、[第 18 轮修复提示词](repair-prompt.md)。本报告对其实施报告与证据的引用不替代独立复跑。
- 主要局限是真实 PG/Spring/Docker 不可用与旧持仓跨计划共享事件的数据库级复现；F-17/F-20/F-21 均有精确源码位置、调用链与确定性测试设计，下一轮应补真实数据库/服务级断言（环境不可用则至少给确定性单元测试并如实说明）。

## 六、下一步

1. 第 19 轮按 [修复提示词](../019/repair-prompt.md) 修复 F-17、F-20（含既有 F-21），保留 R18-2/R18-3 已通过行为；完成后提交并推送新源码，A 独立复验后决定 R18-1/AC-4 是否关闭。
2. B 接手前先核对 `state.yaml`、最新远端与 `f256c84436285911973254a17cbe9364830b59bf` 基线；实现并提交推送源码后，写 `iterations/019/implementation-report.md` 与证据，切至 `READY_FOR_REVIEW / IMPLEMENTING`。
3. 在 R18-1 / AC-4 全部关闭前，不派 AC-5 至 AC-7；不改 D3“仅本交易”边界和 LIVE 路径。
