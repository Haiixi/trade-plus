# PIR 2026-12-13-001 第 27 轮修复提示词

Prompt status: READY
PIR-Iteration: 27
PIR-Required: ["R27-1", "R27-2"]
接收方：B（实施者）
来源：A 第 26 轮独立评审 `iterations/026/review-report.md`，结论 `CHANGES_REQUESTED`，评分 90/100。

## 一、你的任务与不可变约束

- 任务：`2026-12-13-001-crypto-trade-lifecycle`，批次 `pir/2026-12-13-001-crypto-trade-lifecycle/`，第 27 轮。只补齐 A 第 26 轮指出的两个**强制验收证据缺口**，让 R26-1、R26-2 可按原标准独立复核；R26-3/F-43 已通过并关闭，不重开工。
- 原目标是让用户从账户、指标、策略和新建交易正常入口启停数字货币交易，验证模拟成交并接通经对账验证的实盘执行。P0（AC-1–AC-4）已通过，不得回退；AC-5/AC-6 仍 FAIL 仅因证据缺口；AC-7 因用户 2026-12-20 明确选择暂停，保持 UNVERIFIED。
- 只允许在现有分支 `features/261213-trend-smc-full-chain` 推进；允许路径以 `state.yaml` 为准（`apps/web/`、`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`），排除用户文件与截图；不得推源码以外的仓库。
- 禁止使用或回显真实 Deepcoin 凭据，禁止真实下单、访问真实交易所/测试网、读取真实资金。全部验证只用隔离/Testcontainers PostgreSQL、测试凭据、本地回环 HTTP 替身；真实执行开关保持默认关闭。
- D3 约束保留：仅本交易；不得凭同账户/同标的/同策略/同桶推定其他交易归属，不得改账户设置或扩大产品范围。保护性止损、裸仓兜底、取消真实成交等不在本轮范围。
- 不得降低标准、把未运行的检查写成 PASS、把 B 自述当 A 独立证据。可以只补测试（优先），只有当新增真实并发测试实际发现生产代码缺陷时，才在最小范围内修复并在报告明确写失败证据、代码改动和回归；不得重设计已通过独立复核的门/状态机。不要更新历史报告、不要改 A 的评审结论或 `history` 长度。
- 本轮为第 25 轮改路线后的第 2 轮。如果仍无法完成，立即保存 `PARTIAL` 或 `BLOCKED` 检查点和可核实缺口，不要用降低范围、吞掉失败或增加固定 sleep 的方式变绿。

## 二、接手条件与交付步骤

1. **先核对并拉取再动手。** 阅读 `state.yaml`、`iterations/026/review-report.md`、`iterations/026/implementation-report.md`、本轮 `026/repair-prompt.md` 与 `iterations/027/repair-prompt.md`。本地/远端应包含 A 的评审文档提交；B 必须按 PIR git-delivery 规则 `git pull --ff-only`（或等效 fetch + merge --ff-only）取到 A 的评审与提示词提交后再实施。记录拉取前/后 SHA、新增提交与是否分叉；若无法取得或分叉，按规则记 `BLOCKED`，不要绕过。
2. B 在本轮开始前先把 `state.yaml` 更新为 `phase: IMPLEMENTING`、`status: IMPLEMENTING`、`iteration: 27`，保留 `workspace.current_revision` 为 0251f5f（待本轮源码完成后改），写本轮 `next_action`。只改 B 负责的进度字段。记录开工时间、预估时间与计划命令。
3. 按 §三/§四 补充真实 PostgreSQL 并发测试。优先新增测试文件或测试方法；保留已通过的 R26-1/R26-2/R26-3 用例及原断言，不删除/弱化既有断言。若确实必须调整辅助类/测试替身，先说明是保护新时序所必需，并保留旧测试意图。
4. 运行并保存原始命令和完整日志到 `iterations/027/evidence/`：
   - 新增/修改的 R27 并发测试（真实 Testcontainers PostgreSQL，旧源码 `5807a3e` 的反例证据可在独立临时工作树应用新增测试得到，不得改本轮提交的源码回到旧基线；旧树输出须列出实际旧 SHA）；
   - Java focused（至少 R26-1/R26-2 对应类及相关并发类，含 `ExecutionBucketGateIntegrationTest`、`F41PlanGateConcurrencyIntegrationTest`、`F42AccountAllocationConcurrencyIntegrationTest`、相关 gate/分配/任务交错回归）；Java full（1545+，以本轮实际为准）；Python focused 和 full（若未改 Python 生产源码/测试，核对沿用证据并说明理由，不伪造重跑）；Web 若未触及源码可沿用但需明确“未重跑/仍通过”，如环境允许可跑回归。
   - 对新增场景必须给实际最终值、断言行、屏障类型（latch/spy/pg_stat_activity 轮询等）与旧/新差异；不得只给“测试全绿”或仅用 Thread.sleep 固定延时。
5. 自验全部通过后，先仅提交本轮授权的源码/测试/必要文档并推送同一个远端功能分支，获取源码提交 SHA。随后写 `iterations/027/implementation-report.md`（保持 `COMPLETED`，列出 R27-1/R27-2 的通过情况和限制），更新 `state.yaml` 的 B 字段指向报告/源码、`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 27`、`artifacts.repair_prompt: iterations/027/repair-prompt.md`、`implementation_report: iterations/027/implementation-report.md`、`review_report` 保持 `iterations/026/review-report.md`；写本轮报告提交并推送；不要自行添加 `history` 条目，历史由 A 评审后写。`next_action` 指向独立 A 复核。向 A 报告“执行完成，等待评审”。不要自动开启下一轮。
6. 回复必须含：拉取前后 SHA、开工/结束时间和有效工作分钟、实际修改文件、每条 R27 必达项 PASS/FAIL 与命令/日志/断言行/最终值、所有新增或仍缺的证据、是否触及 AC-7/真实凭据。若只完成一项，保留 `PARTIAL`/`BLOCKED`，不得把部分完成写成 COMPLETED。

## 三、R27-1：为 F-41 补齐真实 `enable` 并发验收

**来源与问题**：`iterations/026/review-report.md` §二 R26-1、§四 F-41；`iterations/026/repair-prompt.md:34` 要求真实 `TradeTaskService.disable` **和** `enable` 并发证据。第 26 轮只交付了 disable 的 T1 旧失败/新通过证据；`F41PlanGateConcurrencyIntegrationTest` 的 4 个方法没有调用 `enable`。`TradeTaskService.java:532-646` 的 `enable` 有独立的 `initialReal` 判定、`preflightTaskEligibility`、桶激活/任务开启写路径，不能以 disable 证据代替。既有 `TradeTaskOpeningInterleaveApiTest.java:537-615` 的混合覆盖发生在守卫后，未构成 `enable` 与计划执行的“先得门/等待门”确定性时点，也没有旧版 enable 反例。

**必须做到**：

1. 在真实 PostgreSQL（Testcontainers 或项目等价隔离 PG，不得 mock 数据库）下，至少新增一个确定性并发场景，驱动真实 `TradeTaskService.enable` 与真实 `PositionPlanService.doExecute`（或真实业务入口给出的同一静止计划），不能只 mock 门对象或手工构造分叉事务。
2. 覆盖两个可区分的顺序（通过 latch/可观测 barrier，不用固定 sleep）：
   - **enable 先取得执行门，计划执行随后尝试进门**：验证计划确实等待该账户/桶门而不是在持业务行锁后等待；enable 提交并完成真实 enable 写后，计划在门后重读最新任务/桶/账户状态并给出符合业务规则的结果（如任务已启用则按原规则执行，不能使用门前旧状态）。
   - **计划执行先取得执行门并推进，enable 随后尝试取门**：验证 enable 等待门，不取得反向业务行锁，计划提交后 enable 再重读并成功/按规定拒绝，无部分状态。
   两个方向都要给出旧 `5807a3e` 或可证明的旧锁环失败证据（如 SQL advisory 等待/业务行锁死锁或明确超时）；若旧版本某一方向天然不失败，必须如实说明原因，并另给足够证明新实现全序的确定性结果，不能把“未复现”写成“旧版失败”。
3. 断言不能只看 HTTP 200：至少检查计划最终状态/无部分写、任务 enabled 状态、桶/分配合法性、订单与执行意图的最终状态、外部下单调用计数（应为测试替身计数，确认无真实网络）、无锁超时/未处理异常/残留事务。报告写出测试方法名、真实业务入口、屏障位置、新旧结果值、断言行。
4. 回归：既有 F41 的 disable 旧失败/新通过、T2 任务关闭拒绝、T3 桶变化拒绝、T4 只平仓零门/零外写必须继续通过；并运行相关 focused/full。若为了屏障改动既有测试/测试替身，保留原业务断言并说明。
5. 不要求新增真实凭据、真实下单或改造 `enable` 业务语义；不得通过删掉守卫、放宽锁、让计划绕过 `openingGuard` 或把 enable 当 disable 来制造通过。

## 四、R27-2：为 F-42 补齐分配关闭/删除与 create/update 并发矩阵

**来源与问题**：`iterations/026/review-report.md` §二 R26-2、§四 F-42；`iterations/026/repair-prompt.md:46` 明确要求“至少 … 分配关闭/删除与 create/update 并发不得出现过期合计”。第 26 轮 `F42AccountAllocationConcurrencyIntegrationTest` 直接覆盖 create-vs-create、create-vs-update、reopen-vs-create、delete-vs-create、cash RESET、freeze；`implementation-report.md:229` 自己披露未新增 close 与 create/update 并发。T3 的 CLOSED→ACTIVE reopen 不是 ACTIVE→CLOSED 关闭，delete-vs-create 也不覆盖 delete-vs-update，原必达矩阵不完整。

**必须做到**：

1. 在真实 PostgreSQL 下，至少新增以下真实业务入口/真实事务的确定性并发场景，并保留原 F42 的 7 个用例全部通过：
   - **活动分配 close（ACTIVE→CLOSED，影响已分配合计）与另一桶 create 并发**，构造“close 已取得/持有账户门、create 等待门”或反向的确定性时点；证明 create 不会用关闭前旧合计放行而越过现金，也不会因旧合计造成过期判断；给最终合计、桶状态、实际成功/拒绝结果与断言行。
   - **活动分配 close 与另一桶 update 并发**，覆盖金额边界（例如现金 100、原占用 80，update 由 20→21 或等价可区分边界；你可以按现有 fixture 选择一个能区分 80+20 与 80+21 的值），验证门后重读最新合计且无过期合计/超现金提交。
   - **delete 与另一桶 update 并发**，确认删除提交后 update 看到最新有效分配集合；不出现已删桶仍计入、或删除/更新任一方未等待同一账户门的现象。
   每组都要是新旧差异可复核的真实并发，不只增加单线程断言或仅给测试总数；旧 `5807a3e` 的结果可在独立旧源码工作树应用新测试获得，需记录旧 SHA、命令与结果。
2. 断言至少包含：账户最终现金/冻结状态未越界、所有存活/关闭分配的行状态与金额、`sumAllocatedByAccount` 最终合计、create/update 的响应或事务结果、无部分写/无未处理锁异常；若规则允许某种合法排序产生两种结果，应明确说明并断言两个合法结果均不超现金/不出现过期合计，不要依赖固定延时伪造顺序。
3. 保持原 R26-2 的账户门、门后重读、关闭/重开/删除条件语义不变；若新增测试发现生产代码还有未覆盖的缺陷，先提供失败输出/实际值，再最小修复并在报告标明新发现/回归，不要掩盖。不得通过关闭 gate、把 update 改为无门、降低合计断言或跳过旧行为来通过。
4. 可选但建议：若容易，为新测试同时记录 Java/Python 混合写者或导入释放桶的额外结果，但不得用它们替代上面的必测方向，也不因此扩大本轮必须范围或引入真实网络。

## 五、报告、证据与交接格式（必须可机器复核）

- 新建 `iterations/027/implementation-report.md`，顶部明确 `PIR-Iteration: 27`、状态、本轮执行者 B、派工提示词路径与来源评审路径。`PIR-Checks` 至少逐项列出 `R27-1`、`R27-2`，并以实际证据标 PASS/FAIL（不是把 R26 的结果重贴）。
- 必须单列“本轮新增/改动测试与断言行、旧 `5807a3e` 最低复现结果、新实现最终值、原始命令与证据文件路径”；同时报告本轮 Git 拉取前/后 SHA、源码提交 SHA、报告提交 SHA、远端引用核对、工作区剩余改动；记录开工/恢复/结束时间和有效工作分钟。
- 证据文件放 `iterations/027/evidence/`：保留完整日志，不要只存截取摘要；文件名、测试类、测试数、失败数要和报告一致。若因环境/权限未跑某项，明确写出未运行及影响，不能标 PASS。
- 写入 `state.yaml` 时只更新 B 字段（见 §二第 5 点）。确保 `phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 27`，`artifacts.repair_prompt` 指向本提示词，`implementation_report` 指向本轮报告，`review_report` 仍指 `iterations/026/review-report.md`；`workspace.current_revision` 指向本轮源码提交。保留 `plan`、`acceptance_criteria`、`history`、`open_findings`、`open_questions` 和 A 结论不动。
- 交付输出建议包括时间预估区间（按当前环境与本轮纯测试范围自定，写在实施报告），如预计会超过区间先按 PIR 规则保存 `PARTIAL` 检查点并告知用户。完成后提交并推送报告及 state（文档提交），确认远端分支含该提交；不要改写 A 的评审提交。
