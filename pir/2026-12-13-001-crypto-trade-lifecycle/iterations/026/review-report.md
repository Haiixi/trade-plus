# PIR 2026-12-13-001 第 26 轮独立评审报告

- 结论：**CHANGES_REQUESTED**
- 评审：A（独立评审）
- 日期：2026-12-22
- PIR 版本：2.3.0
- 送审实施报告：`iterations/026/implementation-report.md`，报告提交 `48885e22ee07c4fac1103fec9e4773c9c30374e8`
- 送审源码：`0251f5f6341b7c63374f8647e7d92477e19d99aa`（父提交 `666442a5b011c479ad7c1db21f6100fe252b3ad2`）
- 送审源码范围：`git diff 666442a..0251f5f` 共 32 个文件、+3998 / −306；无新增 Flyway 迁移，无 `apps/web/` 改动
- 当前状态：**CHANGES_REQUESTED / ITERATING**，第 27 轮修复提示词已准备

## 结论

CHANGES_REQUESTED

PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"PASS","AC-5":"FAIL","AC-6":"FAIL","AC-7":"UNVERIFIED"}
PIR-Inflight: []

- **整体批次进度**：**4 / 7 = 57.1%**；P0 **4 / 4**；P1 **1 / 3**（AC-5、AC-6 仍 FAIL，AC-7 UNVERIFIED，等待用户授权）。
- **第 26 轮进度**：**1 / 3 = 33.3%**；R26-1 FAIL（验收证据缺口）、R26-2 FAIL（验收证据缺口）、R26-3 PASS。
- **本轮执行者评分**：**90 / 100**（R26-1 强制并发证据未交齐 −5；R26-2 强制并发矩阵未交齐 −5）。
- **总体判断**：独立静态复核未发现 R26-1/R26-2/R26-3 所涉生产代码仍有原 P1 缺陷，F-43 可以关闭；但本轮必达项明确要求的 **真实 `enable` 并发证据** 与 **分配关闭（close）/删除与 update 的并发证据** 没有交付。按本轮提示词“不得降标准”的硬约束，当前证据不能把 R26-1、R26-2 判为 PASS。不是要求重写已通过复核的实现，只要求补齐这两类可复核证据后重新送审。

## 一、已检查的任务包与证据

- 任务与范围：`pir/2026-12-13-001-crypto-trade-lifecycle/iterations/026/`；派工 `repair-prompt.md`（PIR-Iteration 26，PIR-Required R26-1/R26-2/R26-3），实施报告 `implementation-report.md`，证据目录 `evidence/`。
- 方案与本轮目标：继续修复真实执行门/状态机的 P1 项；R26-1 先门后锁与门后重读（F-41），R26-2 账户级总额串行化（F-42），R26-3 撤单与提交同门及条件 CAS（F-43）。
- A 评审前拉取：先保存 `REVIEWING / REVIEWING` 与评审输入，再拉取本仓库及批次文档；分支 `features/261213-trend-smc-full-chain`。评审时 `HEAD=48885e22ee07c4fac1103fec9e4773c9c30374e8`，与 `origin/features/261213-trend-smc-full-chain` 相等；送审源码 `0251f5f` 为 HEAD 祖先，送审后无额外源码提交。评审前工作区只显示 A 的 `state.yaml` 修改。
- B 的提交与推送：源码 `0251f5f`（2026-12-22 15:11:59 +0800）、报告 `48885e2`（15:25:21 +0800）；两者均已在远端分支历史中，没有越权或未提交的源码修改。
- 实际差异：源码 32 文件（已列于实施报告 §十）；`git diff --stat 666442a..0251f5f` 与 B 报告一致；无新迁移、无 Web 源码改动；提交中未混入真实凭据或真实订单。
- 验证输出：已核对 `evidence/` 的日志计数及报告引用的测试类/断言行：旧 `5807a3e` 定向并发 **10 tests / 9 failures**；新 Java focused **387 / 0 failures**、full **1545 / 0 / 0 / 0**、two-fix **25 / 0**、freeze-interleave **17 / 0**；Python focused **518 passed**、integration **85 passed**、full **1262 passed / 3 skipped**；Web **464 passed / 1 skipped**、tsc 与 build 成功。计数与报告一致。
- 时间核对：B 报告给出了 git 时间与测试耗时，但没有单列开工确认、恢复记录和有效工作分钟；本轮 026 提示词也没有明确时间预估区间（2.3.0 旧协议）。A 评审约为 15:30–16:25（+0800），未看到与 Git 时间矛盾或超时未预警的证据。此项不扣分，但建议后续 B 报告补记时间栏。
- 评审方式与限制：A 独立阅读当前源码、派工/报告、测试方法、断言行与实际输出日志，并复核相关设计说明；A **未重新运行** Java/Python/Web 测试，也未另建独立真实 PostgreSQL 并发现场。日志计数来自 B 的原始输出并与报告核对；结论不把日志存在等同于 A 实跑。对真实交易所/测试网、真实成交和真实凭据没有核验（AC-7 不授权）。

## 二、本轮必达项与批次进度

| 范围 | 必达项及批次 AC | 结果 | 证据或待验证条件 |
|---|---|---|---|
| 本轮 | R26-1（F-41 → AC-5/AC-6） | **FAIL** | 源码先门后锁/门后重读经复核通过；但要求 `disable` **和** `enable` 并发证据，本轮仅有真实 disable 并发及既有混合回归，缺 enable 的直接并发证据（见下） |
| 本轮 | R26-2（F-42 → AC-5/AC-6） | **FAIL** | 账户级门、重读、金额与删除/重开/现金/冻结验证通过；但强制矩阵“分配关闭/删除与 create/update 并发”只直接覆盖 reopen-vs-create、delete-vs-create、create-vs-update，缺 ACTIVE→CLOSED 对 create/update 与 delete 对 update（见下） |
| 本轮 | R26-3（F-43 → AC-6） | **PASS** | 撤单先取门、门后重读、订单/意图条件 CAS、旧实现 2 个反例、3 个新并发用例及 Python 提交合同相互印证；关闭 F-43 |
| 批次 | AC-1（P0） | PASS | 历史验收保留，本轮未改相关链路，未发现回退 |
| 批次 | AC-2（P0） | PASS | 历史验收保留，本轮未改指标/收盘时点 |
| 批次 | AC-3（P0） | PASS | 历史验收保留，本轮未改模拟成交可追溯性 |
| 批次 | AC-4（P0） | PASS | 历史验收保留；本轮门/锁与状态修改未发现回退 |
| 批次 | AC-5（P1） | **FAIL** | R26-1 缺 `enable` 必达并发验收证据；R26-2 强制关闭/删除对 update 并发矩阵不完整。实现复核未发现残留生产缺陷，但验收项证据未闭合 |
| 批次 | AC-6（P1） | **FAIL** | 受 R26-1、R26-2 的必达证据缺口影响；R26-3 已通过关闭 F-43 |
| 批次 | AC-7（P1） | UNVERIFIED | 用户明确暂停真实下单；保持默认关闭，不纳入本轮判断 |

### R26-1：源码复核通过，强制验收证据不完整

已独立确认（`tradepulse-bootstrap/.../PositionPlanService.java`、`ExecutionBucketGate.java`、`TradeTaskService.java`、`PaperService.java`）：

- `ExecutionBucketGate` 采用固定排序的规范键，`lockAll` 对 account/桶键取同一事务级咨询锁；同事务重入复用已持有键，禁止持锁后增量扩键，超时失败关闭。
- `TradeTaskService.requireTaskUnderGate` 及 `disable`/`enable` 路径均先取门，再取得 `accountMembershipLock`/`tradeTaskLock`、重读行并执行 `findById`、权限/资格检查；无“先业务行锁后门”的路径。
- 计划执行先读参数并在门前准备键，取完整门集后清一级缓存重读计划/任务/桶/账户/风险，再走 `openingBlockReason`、风险校验和 `createOrder`；只平仓分支不额外取任务锁/门。门内未见外部联网 I/O。
- 新测试 `F41PlanGateConcurrencyIntegrationTest` 的 T1 证明真实 disable 与新实现无锁超时/死锁并最终线性化；T2/T3 证明门后任务关闭/桶归属变化会拒绝，T4 证明只平仓行为。旧 `5807a3e` 的 T1 实际出现 `deadlock detected` 与 disable FAIL，作为反例有效。

未通过的原因（仅验收证据，不是静态代码缺陷）：

- `repair-prompt.md:34` 明确要求“用真实 … `TradeTaskService.disable`/`enable` 并发”，并要求能区分旧锁环与新序列化。实际 `F41PlanGateConcurrencyIntegrationTest` 的 4 个方法只有 `disable`，全文没有调用 `enable`；实施报告 §5.1、§6.2 和 `implementation-report.md:191-195` 的 F41 行也只列 disable。
- `TradeTaskService.enable` 不是 disable 的等价包装：`TradeTaskService.java:532-646` 有独立的 `initialReal`、`preflightTaskEligibility`、桶激活/任务开启写路径；即使它复用同一门，也必须用真实业务入口证明并发下能等待并完成门后重读。
- 既有 `TradeTaskOpeningInterleaveApiTest.java` 同时有手工执行、disable 与 enable 的混合覆盖，但屏障位于守卫后，不能证明“enable 已持门、计划执行等门”或反向的确定性时点，也没有旧代码该交错的失败证据。它只能作为回归证据，不能替代本轮必达的 enable 并发。
- 建议关闭条件：新增真实 PostgreSQL 并发证据（非固定 sleep），驱动真实 `enable` 与真实计划执行入口，在“enable 先得门、计划等待门”及“计划先得门、enable 等待门”至少两种时钟顺序下验证旧实现不稳定失败而新实现线性化，同时断言最终 enabled、订单/意图/桶状态无部分写；报告写明测试方法、输出、最终值。无需修改已通过独立复核的锁序实现，除非新增测试暴露缺陷。

### R26-2：账户门实现复核通过，强制矩阵未交齐

已独立确认：

- `StrategyAllocationService` 的 `create`/`update`/关闭/删除路径与 `AccountManagementService` 的现金/冻结写者统一经 `ExecutionBucketGate` 账户门取得同序排他锁；`lockAll` 先账户后桶，门后清缓存重读账户、分配合计和目标行，不在门前缓存的旧值上决定是否放行。分配更新使用 `@DynamicUpdate`，关闭/重开/删除的金额与状态边界有代码校验。
- `F42AccountAllocationConcurrencyIntegrationTest` 的 7 个用例在真实 PostgreSQL/事务屏障下验证 80+80 仅一方成功、create 与 update 80+20/80+21 边界、reopen、delete-vs-create、cash RESET、freeze 等，断言值（finalSum 等）与实施报告 §5.2 一致；新代码在内的 focused 387 及 Python 相关测试没有失败记录。

未通过的原因（仅验收证据，不是已发现生产竞态）：

- `repair-prompt.md:46` 要求“**至少** … 分配关闭/删除与 create/update 并发不得出现过期合计”，且 `:63` 规定不能证明应如实 FAIL、不得降标准。实施报告 `implementation-report.md:229` 自己明确披露：新增用例未直接覆盖 F-42 的关闭（close）与 create/update 并发、任务导入/删除释放桶并发、Java/Python 混合写者并发。
- 具体到测试矩阵和 `implementation-report.md:149-156`：T1 是 create-vs-create；T2 是 **create vs update**（没有 close，也没有 delete）；T3 是 **CLOSED→ACTIVE reopen vs create**（不是 ACTIVE→CLOSED 的关闭）；T4 是 **delete vs create**（没有 delete vs update）；T5a/T5b 是 cash/freeze 与门的等待，不是分配关闭/删除。因而“close（ACTIVE→CLOSED）对 create/update”“delete 对 update”没有直接确定性用例；以 reopen 和 delete-vs-create 替代属于缩小必达矩阵。
- 建议关闭条件：补齐真实 PostgreSQL 并发证据覆盖 (a) 活动分配关闭（至少 ACTIVE→CLOSED）对 create 和 update，(b) delete 对 update；每个方向同时给出旧 `5807a3e` 反例或可区分的旧行为证据、新实现最终金额合计/PENDING/CLOSED 行状态与断言行。混合 Java/Python 写者与任务导入释放桶如要作为补充验证，也应单列实际运行结果，不能由静态共用门替代。无需重做已通过复核的账户门实现，除非新增用例暴露缺陷。

### R26-3：通过并关闭 F-43

- `PaperService.cancelOrder` 对真实归因订单先取同一执行门，门后重读订单/意图并在条件更新失败时返回 409；真实提交路径的 `mark_submitted`/`mark_submit_started` 条件写在 Python 合同测试中仍被保留，取消不得把已 `SUBMITTED/UNKNOWN/OPEN` 状态写回 `CANCELLED`。
- 3 个新增真实并发用例的最终值与报告一致：worker 先提交时取消 409 且订单/意图保持 `SUBMITTED/OPEN`、1 次外部 POST；取消先提交时 worker 的 `mark_submitted=false` 且 `CANCELED`、0 次外部 POST；在途 POST 时取消 409 且不改本地状态、放行后绑定一致。旧 `5807a3e` 能复现 `CANCELLED + 意图 OPEN/venueOrderId` 与取消后意图未取消两种反例。
- 条件 CAS、0 行回滚/冲突、门内无外部 HTTP 的边界在代码和旧/新证据中闭合。没有发现 F-43 残留生产缺陷；`F-43` 从 `open_findings` 关闭。

## 三、阶段进度与执行质量

| 口径 | 上次 → 本次 | 证据与剩余条件 |
|---|---|---|
| 本轮耗时 | 026 提示词未列时间区间；实际源码提交 15:11:59、报告 15:25:21；A 评审约 15:30–16:25（均 +0800） | 报告未记开工确认/有效工作分钟，无法独立结算 B 预估偏差；未发现矛盾，不扣分。建议后续补齐 |
| 本轮通过 / 必达项 | 第 25 轮 1/2 → 第 26 轮 **1/3 = 33.3%** | R26-3 PASS；R26-1、R26-2 均为证据缺口 FAIL；不是串行修复后又出现生产回归 |
| 相关步骤退出条件 | P1 原方案 3 项中 1 项 PASS；本轮原 P1 代码路径复核通过但验收证据未闭合 | 还需 R26-1 的 enable 并发证据与 R26-2 的 close/delete×update 并发证据；AC-5/AC-6 仍 FAIL |
| 批次整项通过 | 4/7（57.1%）→ **4/7**（P0 4/4，P1 1/3） | 历史 P0 保留；AC-7 仍暂停；未以逻辑修复代替 A 的必须证据 |
| 执行者评分 | 上次 70 → **90 / 100** | 扣分：R26-1 enable 并发必达证据缺失 −5；R26-2 close/delete 对 create/update 必达矩阵缺两组 −5。其余实现、旧实现反例、日志、代码范围均通过。 |

## 四、发现的问题

### F-41（P1 原项，**本轮 S2 验收证据缺口；未发现残留生产代码缺陷**）
- 对应 R26-1 → AC-5/AC-6；位置/来源：`iterations/026/repair-prompt.md:34`、`TradeTaskService.java:545-573`、`iterations/026/implementation-report.md:191-195` 与 `:229`。
- 期望：真实 PostgreSQL 下用真实 `TradeTaskService.enable` 与真实计划执行入口构成确定性并发，旧 `5807a3e` 失败、新代码线性化。实际：只有 disable 并发 1 条旧失败/新通过；enable 仅见于既有混合回归，没有独立确定的并发时点与旧失败证据。不能据此将 enable 的并发验收判为通过。
- 关闭条件：按 §二 R26-1 补真实 enable 双向交错证据与最终状态断言。修复后复验 disable 旧证据与 F41 focused/full 回归。

### F-42（P1 原项，**本轮 S2 验收证据缺口；未发现残留生产代码缺陷**）
- 对应 R26-2 → AC-5/AC-6；位置/来源：`iterations/026/repair-prompt.md:46`、`:63`、`iterations/026/implementation-report.md:149-156`、`:229`。
- 期望：强制并发矩阵覆盖 close/delete 与 create/update 的实际并发并给实际合计值。实际：create-vs-create、create-vs-update、reopen-vs-create、delete-vs-create、delete-only-create 等有证据；缺 ACTIVE→CLOSED 对 create/update 和 delete 对 update 的确定性用例及旧反例。以 reopen 替 close、以 delete-vs-create 替全矩阵，不满足原必达项。
- 关闭条件：按 §二 R26-2 补真实关闭与删除对 create/update 的确定性证据，写断言行与实际值；之后复验 focused/full 与既有 F34/F39/F40 回归。

> F-43 本轮关闭。F-41/F-42 是原 P1 项的验收未闭合，不是新开 F 编号，也没有证据把它们描述成“生产代码仍存在并发漏洞”。

## 五、建议（不阻断）

- **R26-PY-01（P2，现有防御/遗留路径加固）**：`runtime/python/tradepulse_runtime/execution_engine/real_execution.py:996` 与 `:1665-1715` 的若干状态回写仍无门、无 CAS（`db.set_order_status` 基本只按订单 id）。正常状态机中 `claim_one` 只认领 `NEW`，正常路径进入所有非 `PENDING` 状态前订单已由同事务 CAS 改为非 `NEW`，因此本轮未确认正常业务交错；若异常/人工修复留下 `orders.status='NEW'` 而意图非 `PENDING`，仍可能覆盖终态。建议后续加防御性条件写/回归，不新开 F、不作为本轮阻断。
- **R26-PY-02（P3，异常归属数据边界）**：Python 桶键解析未并入 `orders.allocation_id`，与 Java key 集合在正常数据下一致且账户门已串行化；建议作为遗留数据清理/加固项，不阻断。
- 补充 F-42 建议：若后续把 Java/Python 混合写者、任务导入/删除释放桶纳入强制验收，应在报告中给实际运行值和旧/新差异，不要只给静态门共用说明。
- 实施报告可补记开工/恢复时间、有效工作时间与 prompt 预估对照；当前不影响本轮结论。

## 六、核验限制

- A 只读复核源码、派工/报告、日志及测试断言行；未自行启动独立数据库，未重跑 Maven/pytest/Web，不将 B 日志当作 A 运行证据。原始日志文件比结论计数更细的值若需复算，A 可另开只读复验。
- 未验证任何真实交易所/测试网、真实凭据、真实成交或真实资金；AC-7 保持 UNVERIFIED，真实执行默认关闭，均不得在本轮基础上宣称可上线。
- 无外部阻塞；未发现缺失提交、分支漂移、源码未推送或真实凭据泄露。未解决项仅为上述两个强制证据缺口。

## 七、后台任务与子代理

| 编号 | 类型（子代理／后台任务） | 目的及写入范围 | 启动时间 | 预计耗时 | 状态 | 结果核对与证据位置 |
|---|---|---|---|---|---|---|
| T-01 | 子代理 `r26-java-review` | 只读复核 Java F-41/F-42 测试覆盖与风险，不改工作区 | 2026-12-22 约 16:05（+0800） | 10–15 分钟 | 已回收（16:17） | 结论：源码三项 PASS；R26-1/R26-2 仅验收证据失败；A 亲自核对报告/测试与文件行号后采用其事实，不直接以其判定代替 |
| T-02 | 子代理 `r26-python-review` | 只读复核 Python F-43 与人工/遗留路径，不改工作区 | 2026-12-22 约 16:07（+0800） | 10–15 分钟 | 已回收（16:19） | 撤回先前将 R26-1 判 FAIL 的过宽结论；R26-1/R26-2/R26-3 侧 PASS，PY-01/PY-02 作为非阻断建议；A 已核对并在报告 §五 保留 |

## 八、下一步行动

- 结论 `CHANGES_REQUESTED`；下一轮为 **第 27 轮**，仅补齐 R26-1 的真实 `enable` 并发证据与 R26-2 的关闭/删除对 create/update 并发矩阵，不重新设计已通过复核的实现，不扩大业务范围。
- 已生成 `iterations/027/repair-prompt.md`；B 按新提示词先拉取本评审提交，再实施、提交推送源码与报告。B 完成后重新送审，A 只复核新增证据及其回归影响。仍禁止使用真实凭据、真实订单；AC-7 保持暂停。
- 本轮连续返修计数：在第 25 轮改路线后，第 26 轮为改路线后的第 1 轮证据/修复不闭合，尚未达到连续三轮的自动暂停条件；若此证据补充后仍无进展，按 PIR 评审规则暂停并向用户列明选项。
- 本轮 A 评审文档已准备写入 `iterations/026/review-report.md`、`iterations/027/repair-prompt.md` 与更新 `state.yaml`；提交并推送成功后才交接，核实后记录实际 SHA 与远端结果。
