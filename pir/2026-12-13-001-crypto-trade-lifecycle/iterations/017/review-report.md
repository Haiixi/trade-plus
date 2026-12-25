# 第 17 轮独立评审报告：本交易持仓归属与动作边界

- 任务：`2026-12-13-001-crypto-trade-lifecycle`
- 分支：`features/261213-trend-smc-full-chain`
- 送审源码：`239ed577c354c2e994f3744b0eddafe813a7ce99`
- 评审时间：2026-12-20 03:35–04:05 CST
- **结论：CHANGES_REQUESTED。R17-1 未关闭，F-16 至 F-19 开放；AC-4 仍 FAIL。送审还缺少实施报告、独立证据和状态交接。**
- PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"FAIL","AC-5":"UNVERIFIED","AC-6":"UNVERIFIED","AC-7":"UNVERIFIED"}

## 一、结论与进度

| 项 | 结果 | 依据 |
|---|---|---|
| R17-1 / AC-4（D3）：本交易持仓归属与动作边界 | **FAIL** | 主链路多数实现正确，但止损止盈监控、标签对账仍跨交易取计划；详情读取先全局截断 50 条；V66 探测假阴性窗口回退旧口径写持仓 |
| AC-1、AC-2、AC-3 | PASS（保持） | 前轮已验收；本轮 Java 71、Python 92、Web 44 个独立测试通过，未发现已证实的基础链新增回归 |
| AC-4 | FAIL | R17-1 未关闭；此前已通过项保持，见上轮及本报告 |
| AC-5 至 AC-7 | UNVERIFIED | 实盘准入、对账及测试网成交不在本轮范围 |
| 本轮执行者评分 | **55/100** | 交付 0/1；未交实施报告、证据、真实链路和变异检查 −25；F-16 风险监控跨交易 −10；F-17 标签跨交易 −5；F-19 迁移窗口错误归属 −5 |
| 本轮新增开放发现 | F-16（P1）、F-17（P1）、F-18（P2）、F-19（P1） | 详情及关闭条件见下文 |

- 验收进度：AC-1 至 AC-3 继续 **PASS**，AC-4 仍 **FAIL**；当前 **3/7 = 42.9%**，P0 为 **3/4 = 75%**。
- 本轮目标进度 **0/1**：R17-1 必须在同一轮闭环，不能以“核心链路通过”代替跨交易隔离验收。
- 上一轮 F-15 已关闭，无历史开放缺陷；本轮不重开 F-15。

## 二、送审核验与评审方法

1. 评审开始时 `git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 与本地 HEAD 均为 `239ed577c354c2e994f3744b0eddafe813a7ce99`（提交时间 2026-12-20 00:48:05 +08:00）。相对上轮派工基线 `5f6e920419d817ba53ce97b682f446712a7267c4`，送审提交改动 **46 个文件，+3893/−496**，全部位于本轮允许路径：`apps/web` 8、`docs/superpowers` 6、`runtime/python` 7、`tradepulse-bootstrap` 25。本轮没有修改旧迁移；新增 V66，并修改运行时角色脚本。
2. **送审材料不完整**：`iterations/017/` 只有 `repair-prompt.md`，没有 `implementation-report.md`、没有 `evidence/`；`state.yaml` 仍是 `implementation_report: null`、`current_revision: 5f6e920...`，未由 B 切到送审状态。当前这个本地状态修改和本报告、证据及第 18 轮提示词由 A 生成。B 未提交实施报告列出的实际命令、真实链路前后数值、变异结果、全量回归、例外和限制，因此不能确认其自验范围。
3. 独立评审分三路：Java 交易与存储复核、Python 持仓执行复核、Web/API 契约复核；主评审复读跨模块调用链并独立重跑可行测试。没有修改源码、迁移或测试，没有访问外部真实交易所。
4. 独立实跑并留存日志：
   - **Java 单元聚焦**：`mvn -B -pl tradepulse-bootstrap '-Dtest=PositionRiskMonitorTest,PositionTagReconcilerTest,PositionPlanServiceTest' test` → **71 passed / 0 failed / 0 skipped，BUILD SUCCESS**（34 + 35 + 2），[日志](evidence/review-017-java-unit.txt)。另尝试带 Spring 上下文的 `PositionOwnershipAttributionTimingTest`（4 个错误）与 `SignalPlanPollerTest`（1 个错误）时，在上下文启动阶段因本机无 Docker 报 `Could not find a valid Docker environment`，未运行到断言；不计为通过或失败。
   - **Python 聚焦**：`uv run --no-project --python 3.12 --with pytest --with 'psycopg[binary]' --with fastapi --with uvicorn --with httpx --with 'websockets>=15,<16' --with cryptography -- python -B -m pytest -q -p no:cacheprovider runtime/python/tests/test_execution_margin.py runtime/python/tests/test_execution_liquidation.py runtime/python/tests/test_execution_limit_orders.py` → **92 passed / 0 failed / 0 skipped**，[日志](evidence/review-017-python-focused.txt)。再跑 `test_execution_margin_integration.py`、`test_execution_liquidation_integration.py` 为 **25 skipped**（`PG_DSN` 未设置），不能据此声称真实 PostgreSQL 已验证。
   - **Web 单测**：在 `apps/web` 运行 `node --experimental-strip-types --test tests/positionOwnership.test.ts tests/positionMath.test.ts tests/positionPoll.test.ts` → **44 passed / 0 failed**，[日志](evidence/review-017-web-tests.txt)。工作区没有 `node_modules`，未跑 TypeScript 构建、Vite 构建、lint 或浏览器 E2E。
5. 未取得真实链路证据：未启动隔离 PAPER 栈，未验证新迁移在真实 PostgreSQL 上的回填/CAS/外键、跨任务真实成交、停用并平仓、风控告警或标签落库。上述 71 + 92 + 44 个通过用例只能证明其覆盖路径，不能替代 [第 17 轮提示词](repair-prompt.md) 要求的真实链路、真实 SQL 与变异验证。

## 三、R17-1 关键行为复核

### 1. 已核验正确的核心实现

- **迁移与稳定态归属**：`V66__positions_trade_task.sql` 增加可空 `trade_task_id`、外键及索引，不回填存量；`create_runtime_executor_role.sql` 增加 `DELETE ON positions`（仍需真实角色重跑验证）。在 V66 已识别时，Python `apply_fill`/`apply_margin_fill`/`load_margin_position` 等按 `trade_task_id IS NOT DISTINCT FROM %s::bigint` 定位，新增、更新、部分平、全平及删除只作用于所属份额；同任务加仓加权成本、无本任务反向份额拒单、强平按候选任务重读并只平所属份额的主路径与单测一致。
- **反向预平与计划执行**：Java `SignalPlanPoller` 预平按 `tradeTaskId + 反向 + 数量>0` 逐份额计算；`PositionPlanService.executeReverseSignalCloseOnly` 通过同时带交易与桶条件的 `positionOfBucket` 选择份额，多行异常拒绝；`pendingCloseOrder` 查找 `NEW` 平仓单同时比较桶和交易（NULL 安全），不会复用其他交易的待平单；订单在落库前带正确归属。
- **人工与停用边界**：显式 `positionId` 的人工平仓校验候选归属和桶；无 `positionId` 且存在多个候选时为冲突并说明消歧，单候选仍可用；`TradeTaskService.disable` 只撤销和关闭 `tradeTaskId` 等于目标交易的部分；`TradeTaskQueryService` 的持仓聚合按 `tradeTaskId` 过滤和累计。
- **前端静态契约**：`positionRowKey` 在 `positionId` 存在时生成 `…-pos-<id>` 并兼容旧键；`positionOwnerLabel` 展示归属；`closePositionBodyFor`、`forceDeletePositionQuery` 按需带 `positionId`；后端 DTO 的 long 序列化、400/404/409 文案与前端基本一致，未发现已证实的高/中危前端功能缺陷。

### 2. 关闭条件逐项判定

| R17-1 关闭条件 | 结果 | 说明 |
|---|---|---|
| 1. 持久归属、重启/加仓/部分平/强平不混用 | **未完全关闭** | 稳定态允许路径正确；V66 未确认窗口仍可能按旧四键写入 NULL 或改写其他交易份额（F-19） |
| 2. 预平与执行只使用本交易反向持仓 | **通过静态与单测复核** | 两条入口及 `positionOfBucket` 带 `tradeTaskId`；本交易无反向份额时不把其他交易计入 |
| 3. 订单、待成交单及自动关闭不丢失归因 | **主路径通过；外围未闭环** | 预平、计划平仓、强平与待平单主路径正确；风控/标签仍读取其他交易的计划（F-16、F-17），不属于平仓单主路径，但使交易作用域语义不完整 |
| 4. 详情与停用按交易，共享桶统计正确 | **未完全关闭** | 停用并平仓及聚合过滤正确；详情取本交易止损止盈前先全局截断 50 条，计划多时丢失（F-18）；止损止盈告警跨交易（F-16）；标签跨交易落库（F-17） |
| 5. 旧数据不被追认，人工入口不越权，旧式兼容安全 | **未完全关闭** | 人工平仓消歧与旧持仓保留方向正确；但无归属旧持仓仍会与有归属交易共用旧计划匹配入口（F-16、F-17），且 V66 切换窗口可能把新成交写成无归属（F-19） |
| 6. 账务正确、无重复/负数/少记/桶错账 | **核心单元路径通过，端到端未验证** | 92 个 Python 用例覆盖保证金、强平、限价单核心逻辑且通过；真实 PG 集成、共享桶双交易成交、桶占用与现金守恒无本轮证据，不能判定全链路通过 |

### 3. 需要补强的非阻断观察

- **文档滞后（低）**：`docs/superpowers/api/2026-12-11-paper-margin-short-leverage-api.md` 与 `docs/superpowers/specs/2026-12-11-paper-margin-short-leverage-design.md` 仍描述旧行 key、旧 testid，以及平仓/强删仅传 `direction + allocationPublicId`，与 `positionId` 优先的新契约不一致，应在交付时同步。
- **人工入口消歧体验（低）**：同标的同方向不同交易的持仓，模态框未带入归属标签，确认时虽按 `positionId` 精确操作，但用户正文难以辨别是哪一笔交易；建议将已有 `positionOwnerLabel` 放入平仓/强删确认文案。
- **浏览器用例覆盖不足**：`apps/web/tests/browser/paper-margin.e2e.mjs` 的 fixture 没有 `positionId` 和交易归属，继续走旧行键/旧请求体，不能覆盖 `-pos-<id>`、归属副标题或 409 中文冲突；本轮未跑浏览器回放。

## 四、开放发现与关闭条件

以下发现均为本轮提交引入或本轮必须闭环的行为；代码位置静态可复核，因缺少真实 PG 环境未做独立运行时复现。

### F-16 [P1] 止损/止盈监控仍跨交易匹配计划，告警与去重未按交易隔离

- **位置**：[PositionRiskMonitor.java:311-315](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionRiskMonitor.java#L311-L315) 仅按账户、标的、`EXECUTED` 取最近 50 条计划；[PositionPlanMatcher.java:25-43](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/domain/PositionPlanMatcher.java#L25-L43) 只按方向、优先同桶匹配，不比较 `tradeTaskId`；[PositionRiskMonitor.java:327-331](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionRiskMonitor.java#L327-L331) 清除同账户同标的其他计划的活动告警，[:347-350](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionRiskMonitor.java#L347-L350) 使用仅含 plan 的去重键，[:383](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionRiskMonitor.java#L383) 的事件键只有账户、标的、kind；[AlertEventService.java:55-63](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/alert/service/AlertEventService.java#L55-L63) 合并同键告警。
- **触发与影响**：同账户、同标的、同桶、同方向有两笔交易各自计划，T1 的较早计划 P1 止损 90、止盈 110，T2 的较新计划 P2 止损 50、止盈 200，当前价 85。两条持仓都匹配 P2：T1 已跌破自设止损却不告警；价格 45 时两条都触发但正文只引用 P2。即使修正选择，两条同时触发还会因事件键相同被聚合为一条或引用错误计划。监控只发告警、不自动平仓，因此为 P1。
- **关闭条件**：有归属持仓查询计划时在下推查询层按相同 `tradeTaskId` 过滤（NULL 安全、先过滤后 LIMIT）；无归属旧持仓采用明确的兼容策略，不给任务计划错配；匹配器做运行时归属防御；活动告警清理、去重键和 `AlertEventService` 事件键按持仓/计划/交易隔离；补“同账户、同标的、同桶、同方向、多交易、不同止损止盈”的独立触发与不触发测试。

### F-17 [P1] 标签对账跨交易取计划，持久化错误分层、周期与风险金额

- **位置**：[PositionTagReconciler.java:44-64](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionTagReconciler.java#L44-L64) 对尚无标签的持仓只按账户、标的、`EXECUTED` 取最近 50 条计划，交给不比较交易的 `PositionPlanMatcher.latestFor`；[:71-76](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionTagReconciler.java#L71-L76) 直接用匹配计划写 `layer/period/riskAmount`。
- **触发与影响**：同账户、同标的、同桶、同方向 T1/T2，T1 的 P1 为 `period=POSITION, riskBudget=100`，T2 的 P2 为 `period=SWING, riskBudget=500` 且更晚；给 T1 补标签时选中 P2，写入错误分层（评审静态推导为 `SATELLITE/SWING/500`，应为 `CORE/POSITION/100`）。标签入库后因已有标签而跳过，错误持续存在。应为 P1，因为其持久写入交易归属数据而非仅展示。
- **关闭条件**：按相同 `tradeTaskId` 在仓库查询层过滤后再匹配与 LIMIT；匹配器拒绝跨交易计划；无归属旧持仓不得用他交易计划补标签；补双交易同桶不同计划及 >50 条干扰计划的标签测试，并确认已有错误标签的处置边界。

### F-18 [P2] 交易详情取止损止盈先全局截断 50 条，再按本交易过滤

- **位置**：[PaperPositionViewService.java:217-228](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/paper/service/PaperPositionViewService.java#L217-L228) 先按账户、标的取最近 50 条 `EXECUTED` 计划，再按 `tradeTaskId` 过滤。
- **触发与影响**：T1 有一条较早计划 P1，同账户同标的其他交易有 ≥50 条更晚计划时，P1 被 LIMIT 截掉，过滤后为空，T1 详情止损/止盈为 null。仅影响展示，但直接违反“只展示本交易份额/数据”的关闭条件。
- **关闭条件**：交易归属过滤进入仓库查询与 NULL 安全谓词之后再 LIMIT；补 >50 条他交易干扰计划的回归测试；F-16/F-17 的查询同样处理。

### F-19 [P1] V66 探测为未就绪/异常后的 60 秒缓存窗口，新引擎按旧四键写持仓造成永久错误归属

- **位置**：[db.py:92-118](../../../../runtime/python/tradepulse_runtime/execution_engine/db.py#L92-L118) 的 `position_trade_task_schema_ready()` 在 `known=True, ready=False` 的 TTL 内直接返回 False，探测异常也缓存 False；[db.py:324-377](../../../../runtime/python/tradepulse_runtime/execution_engine/db.py#L324-L377) 的 `load_margin_position` 等成交读写在 False 时去掉任务谓词回退旧四键。新增测试 `runtime/python/tests/test_execution_margin.py:695,726` 只验证 TTL 重探和异常后重探，没有覆盖 False 窗口内写入。
- **触发与影响**：新引擎 worker 在 V66 提交前完成探测并缓存未就绪；V66 提交后、60 秒 TTL 到期前任务 A 的订单成交。或 V66 已存在但一次目录探测异常后缓存 False，随后成交。此时引擎按旧口径查找/插入/更新持仓：A 的新份额可能写成 `trade_task_id=NULL`；若旧口径查询任取到其他交易已有的同桶同方向份额，还会改写其数量/成本，而订单仍归 A。持仓永久错归 NULL 或另一交易，缓存之后变 True 也不会纠正。
- **关闭条件**：带交易归属的 PAPER 成交在 V66 未被确认可写时不得回退旧四键写持仓，必须等待/重试/拒绝并保持订单、现金、持仓无部分记账；确认可写后再按本交易归属完成。补“预迁移 worker → V66 提交 → TTL 内成交 → 后探测恢复”的测试断言：无 NULL 行、无他交易持仓被改写、A 最终正确归属；另补探测异常窗口的测试。不要仅靠延长 TTL 或删除缓存掩盖。

### 相邻但非本轮阻断的既有风险

- **反向计划复用较小待平单（既有 P2，非本提交引入）**：[PositionPlanService.java:364-383](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionPlanService.java#L364-L383) 计划反向数量可能大于此前 `NEW` 待平单数量，命中后直接复用并记为 `EXECUTED`，导致剩余数量未覆盖。第 17 轮要求保持既有不重复下单口径，不列入本轮新增 F 编号，建议后续单独排期。
- **LIVE 影子路径未按任务归属**：本轮明确不改 LIVE 路径，AC-4 的 D3 只覆盖 PAPER，不计为本轮缺陷；后续实盘准入需确认。
- **强平锁后重读忽略候选 `position_id`**：既有模式，本轮未改，不计入本轮。

## 五、限制与评审证据

- 所有新增缺陷均来自静态调用链复核；未在真实数据库上运行新增复现用例，且未取得 B 的真实链路/变异证据。验证缺口包括真实 PostgreSQL/Flyway 外键与 `runtime_executor` DELETE 权限、Spring 上下文集成、共享桶双交易真实成交、详情 API 端到端、风控告警事件合并、标签落库、浏览器构建/E2E。
- 本轮 A 落盘证据：`review-017-java-unit.txt`、`review-017-python-focused.txt`、`review-017-web-tests.txt`。命令输出如实保留，Java 集成上下文因无 Docker 未跑通，Python 集成因无 `PG_DSN` 跳过，不视为缺陷或通过。
- 前端静态复核未发现已证实的高/中危功能缺陷；文档滞后、消歧体验与浏览器覆盖缺口列为观察项。

## 六、下一步

1. 第 18 轮按 [修复提示](../018/repair-prompt.md) 修复 F-16 至 F-19，并补齐第 17 轮原本要求的真实链路、变异与回归交付；修复后由 A 独立复核 R17-1 / AC-4。
2. B 接手后先核对 `state.yaml`、最新远端和 `239ed577c354c2e994f3744b0eddafe813a7ce99` 基线；实施完成后提交并推送源码，再写 `iterations/018/implementation-report.md` 与 `evidence/`，切回 `READY_FOR_REVIEW / IMPLEMENTING`。
3. 在 R17-1 全部关闭前，不将 AC-4 计为通过，不派 AC-5 至 AC-7；不改变已确认的 D3“仅本交易”边界。
