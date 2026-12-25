# PIR 2026-12-13-001 第 28 轮实施提示词

Prompt status: READY
PIR-Iteration: 28
PIR-Required: ["R28-1", "R28-2", "R28-3", "R28-4", "R28-5", "R28-6"]
接收方：B（实施）
来源：用户于 2026-12-22 在「是否恢复 AC-7」选项中选定 **C：先补齐 AC-7 的前置能力（保护性止损、两腿互斥、裸仓兜底与异常处置），再准备 AC-7 验收**；A 第 27 轮独立评审 `iterations/027/review-report.md`（ROUND_ACCEPTED，98/100，AC-1..AC-6 PASS、仅 AC-7 UNVERIFIED）。本文件是**第 28 轮计划内交付派工**（`repair_prompt` 字段是历史命名），不是缺陷修复。

## 一、任务与不可变约束

- 任务 `2026-12-13-001-crypto-trade-lifecycle`，批次 `pir/2026-12-13-001-crypto-trade-lifecycle/`，第 28 轮。当前基线 `8cf522a`（A 第 27 轮评审文档提交），分支 `features/261213-trend-smc-full-chain`。
- 为什么现在做：`plan.md` 的「P1 范围裁决（2026-12-20）」写明「真实启用仍须用户另行授权，且须在**后续补充保护性止损、两腿互斥、裸仓兜底和异常处置**」。用户 2026-12-22 选择 C，指示先补这四项再准备 AC-7 验收。本轮把四项做成**经测试证明的能力**并准备 AC-7 验收工具；**不解锁真实交易授权，不改变 AC-7 的 UNVERIFIED 状态**。AC-1..AC-6 继续 PASS，不得回归。
- 只允许在现有分支推进；允许路径以 `state.yaml` 为准：`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`（`apps/web/` 可改但本轮不要求，改了必须回归并在报告说明）。禁止改 A 的历史评审/实施报告、禁止改 `history`、禁止改 `plan.md` 的已裁决结论（可追加第 28 轮说明）。
- **禁止**使用或回显真实 Deepcoin 凭据，禁止真实下单、访问真实交易所/测试网、读取真实资金。全部验证只用隔离 PostgreSQL（项目既有 Testcontainers / 本地 docker PG 方式）、测试凭据与本地回环 HTTP 替身。真实执行开关保持默认关闭；保护执行器不得自行武装真实下单。
- D3「仅本交易」约束不放宽：保护与兜底只能作用于该保护所属交易任务（`trade_task_id`）的真实持仓，不得凭同账户/同标的/同策略/同资金桶推定其他交易持仓的归属，不得平掉或撤销其他来源的挂单/持仓。既有 ExecutionBucketGate 锁序（账户→桶→业务行）与账本 Decimal 口径不变；不调用交易所设置杠杆/保证金模式/持仓模式/划转等写接口。
- 不得降低标准、不得把未运行检查写成 PASS、不得把 B 自述当 A 独立证据。既有通过的测试断言不得删除/弱化；确需调整辅助或替身时先说明保护新时序所必需，并保留原测试意图。
- 本轮**明确不做**（列入后续轮，见 §七文档待办）：Web 保护面板（本轮以 REST + 离线证据验收；若顺手做必须自验且不回归，不计必达）；真实 Testnet/Demo 环境执行 AC-7（依赖用户准备环境与另行授权）；新增真实网络能力。若某必达项确实无法达标，如实保存 `PARTIAL`/`BLOCKED` 与证据，不降范围、不吞失败。

## 二、接手条件与交付步骤

1. **先拉取再动手**：读 `state.yaml`、本提示词、`iterations/027/review-report.md`、`iterations/027/implementation-report.md`、`plan.md`（P1 范围裁决）、`docs/superpowers/specs/2026-12-20-deepcoin-perpetual-real-execution-design.md`、`docs/superpowers/api/2026-12-20-deepcoin-perpetual-real-execution-api.md`、`runtime/python/tradepulse_runtime/exchange/deepcoin.py`、`execution_engine/`、`paper/` 与 `tradepulse-bootstrap/src/main/resources/db/migration/`（当前最新 `V70__real_execution_submit_phase_manual_review.sql`）。按 PIR git-delivery 规则 `git pull --ff-only` 取到 A 的第 28 轮派工提交，记录拉取前后 SHA；失败或分叉按规则记 `BLOCKED`，不得绕过。
2. 开工前把 `state.yaml` 更新为 `phase: IMPLEMENTING` / `status: IMPLEMENTING` / `iteration: 28`，保留 `workspace.current_revision` 为 `8cf522a...`（源码完成后再改），写本轮 `next_action`；只改 B 负责的进度字段，不动 A 的约束/历史/AC。
3. 按 §三～§七实施；§八为自验、时间与报告格式。
4. 全部自验通过后：先提交并推送本轮源码/测试/文档（同一功能分支），再写 `iterations/028/implementation-report.md`（`COMPLETED` 或如实 `PARTIAL`/`BLOCKED`），更新 `state.yaml`：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 28`、`artifacts.repair_prompt: iterations/028/repair-prompt.md`、`artifacts.implementation_report: iterations/028/implementation-report.md`、`artifacts.review_report` 保持 `iterations/027/review-report.md`、`workspace.current_revision`: 本轮源码提交 SHA、`current_dirty_files` 如实清空、`next_action` 指向独立 A 复核；**不要**自行往 `history` 加条目；提交并推送报告与 state。然后回复 A「执行完成，等待评审」（或如实 PARTIAL/BLOCKED），不要自动开始下一轮。

## 三、R28-1 保护域模型与 Java 接入（真实开仓登记 + 只读 API）

**必须做到：**

1. 迁移 `V71__position_protection.sql`（以当时最新迁移 +1 为准，当前最新 V70）。至少三张表（命名可同义，语义必须齐全并在 spec 映射）：
   - `position_protections`：`public_id` 唯一、`account_id`、`trade_task_id`、`allocation_id`、`entry_order_id`（唯一，FK orders）、`instrument_id`、`direction`、`stop_price`、`take_profit_price`（可空，但至少一个非空，CHECK）、`status`、`fallback_mode`（默认 `FULL_CLOSE`，可配/可置 `ALERT_ONLY`）、`retry_count`、`next_retry_at`、`last_error`、`created_at`/`updated_at`。同一 `entry_order_id` 至多一条保护；重复登记幂等返回已有。
   - `protection_legs`：`protection_id`、`leg_type`（`STOP_LOSS`/`TAKE_PROFIT`）、`attempt_no`、`client_order_id`（全局唯一，交易所幂等/对账键）、`venue_order_id`、`trigger_price`、合约/基础数量、`status`、已成交数量/均价、`last_error`、时间戳；唯一 `(protection_id, leg_type, attempt_no)`。
   - `protection_events`：保护/腿的审计事件（event_type、detail jsonb、actor、reason、时间），每次状态迁移、重试、兜底、人工动作至少一条。
   - 可自增命令/手工动作表（手工动作必须持久化，执行器重启不丢；不能只靠内存队列）。
   - 枚举加 CHECK，补齐按保护、按状态扫描（执行器轮询）、按任务查询的索引与外键约束。
2. **登记点**：`PositionPlanService.doExecute` 的真实开仓成功落库路径，在开仓 `orders` 所在**同一数据库事务**中登记保护需求；价格取计划 `input` 的 `stop` / `target`（`entry`、`leverage`、`side` 等既有字段），关联 `account_id`/`trade_task_id`/`allocation_id`/`entry_order_id`/`instrument_id`/`direction`/数量与执行模式。规则：
   - `stop`/`target` 至少一个存在才登记；**两者都为空时保持既有行为不登记**（现有 REAL 集成测试的计划 input 就没有 stop/target，不得为此拒绝计划导致 AC-5/AC-6 回归），在 spec/报告中写明该边界（正常 `SignalPlanPoller` 派生路径总会给出 stop/target）。
   - 方向语义沿用现有计划：LONG 的 stop 必须在入场价下方、target 在上方；SHORT 相反。方向非法（如 stop 在盈利侧）拒绝登记/置可诊断状态并记事件，不得静默。
   - 开仓订单未生成、被拒绝或事务回滚：不得残留保护记录（测试覆盖同一事务原子性）。
3. **与既有真实提交/停用/平仓/对账的兼容（关键）**：
   - 保护挂单必须有自己的幂等键（`client_order_id`）与状态机，**不得**把保护腿塞进 `order_submit_intents` 来代表触发单（会污染停用/平仓的 RESTING/UNKNOWN 在途单判定与真实提交器的唯一性）。不得影响 `POST enable/disable`、`disable+close`、`POST enable` 并发矩阵与 AC-5/6 既有断言。
   - 如为保护腿在 `orders` 建行（例如为了让 `fills.order_id` 与详情可查）：必须处理 `TradeTaskService.disable`（约 L1022-1025）按 `tradeTaskId + status NEW + mode` 批量 `cancelNewOrder` 的清扫——**停用（不并平仓）后既有持仓的保护仍须有效**，不得出现 DB 标 CANCELED 而交易所触发单仍活的账实分叉；停用并平仓/人工平仓/反向信号平仓使该任务真实持仓归零后，保护必须被撤销并收敛终态（写明时延上界）。`order_type`/`order_source` 取值必须让既有 DTO/前端序列化与渲染不报错（不 500、不崩溃），既有订单/成交列表测试不回归。
4. **只读 API**：`GET /api/v1/trade-tasks/{taskPublicId}/protections`（可按任务归属与当前用户鉴权，沿用现有交易接口的认证/所有权模式：未认证 401、非本人 404/403），返回该任务保护的 publicId、状态、fallback 模式、入场订单、标的/方向、stop/target、持仓数量、重试次数、lastError、两腿（类型/状态/触发价/数量/交易所单号/已成交/均价/错误）、允许动作与关键时间戳；字段/状态机/错误码在 `docs/superpowers/api/2026-12-22-position-protection-api.md` 与设计文档定稿。
5. **Java 测试（真实 PostgreSQL/Testcontainers，既有方式）** 至少：a) 带 stop+target 的 REAL 计划执行后同事务存在保护记录且字段/关联正确；b) 仅 stop、仅 target 也能登记；c) 两者皆空不登记且旧行为不变；d) 开仓被拒/回滚无残留；e) 重复登记幂等；f) 读取 API 鉴权/归属；g) 既有 F41/F42 并发、`TradeTaskApiTest`、`DeepcoinRealExecutionIntegrationTest` 等回归通过。

## 四、R28-2 Deepcoin 触发单适配 + 本地替身

1. `runtime/python/tradepulse_runtime/exchange/deepcoin.py` 新增（命名可调，报告列出）：创建触发单、撤销触发单、查当前触发挂单、查历史/已撤销触发单、查成交（复用或新增需说明）；沿用现有 HMAC 签名、鉴权头、错误解析、Decimal 字符串精度与合约数量换算（`ctVal`/`lotSz`/`minSz`——不得假设 1 张=1 币）。字段依据第 20 轮 CCXT 源码证据（证据文件见 `iterations/020/evidence/` 与设计文档）：路径 `/deepcoin/trade/trigger-order`（`orderType=trigger`）、`/deepcoin/trade/trigger-orders-pending`、`/deepcoin/trade/trigger-orders-history`、撤单 `/deepcoin/trade/cancel-trigger-order`（以实现时再次核对的证据为准并写明出处）；请求含 `instType=SWAP`、`instId`（BTC-USDT-SWAP / ETH-USDT-SWAP）、`tdMode=cross`、`mrgPosition=merge`、`side`/`posSide` 方向映射、`orderType=market`、`triggerPrice`、`triggerPxType=last`、数量、`clOrdId`（≤32 字符、唯一、代次后缀）。文档必须标注「真实触发单行为按 CCXT 源码推断，AC-7 真实环境验证前不视为已验证」。
2. **UNKNOWN 严格不重发**：创建触发单请求超时/断线/响应不可解析 → 该腿 `UNKNOWN`，不得直接重发同 `clientOrderId`，也不得换新 `clientOrderId` 新建。先在挂单/历史触发单/成交列表按 `clOrdId` 查证（CCXT 证据显示普通订单查询不支持 clOrdId，只能列表扫描；接口不可用或查不到 → 保持 `UNKNOWN` 并升级 `MANUAL_REVIEW`/告警，绝不自动重复挂单；只有证据证明前次未创建/已撤销且经人工 `REARM` 才开新代次）。撤单 UNKNOWN 同理（列表/历史核对，不重复撤/不误重挂）。可明确判定的失败（余额不足、参数错、触发价非法、最小数量等）区分可重试/不可重试并保留交易所错误码与文案。
3. **本地替身**：扩展 `scripts/e2e/deepcoin_fake_server.py`（及 Python 单测用的局部 fake/stub 如有）支持触发单：创建（校验字段、HMAC、`clOrdId` 幂等/冲突）、挂单/历史/撤单、触发语义（LONG：止损 市价≤trigger 触发、止盈 市价≥trigger；SHORT 反向）、触发后生成成交（同 `ordId`、venue trade id、手续费、数量、价格）并移入历史、可查询成交；普通订单与既有 R20 流程不回归。替身不发起任何外部网络。
4. Python 单测：签名/请求构造、字段映射、响应解析、错误分类、UNKNOWN 不重发、幂等仅限可证明未创建、方向/触发判断；不得访问外网。

## 五、R28-3 保护执行器（两腿互斥 + 保护成交入账）

1. 新建 Python 保护执行器（建议 `runtime/python/tradepulse_runtime/execution_engine/protection.py` + 入口/循环，复用 `execution_engine/` 既有 DB、客户端、配置与运行方式），随真实执行运行时启动；仅在真实执行运行时运行（默认真实开关关闭时不武装真实网络；测试用回环替身/假交易所）。轮询间隔可配置且可测试注入，不靠固定 sleep 保证正确性。
2. **挂保护**：对已登记且该任务真实持仓 > 0 的保护，读取**该任务**真实持仓（与真实执行账本同一口径、按 protection 的 entry order/allocation 归属；D3 仅本交易，不读不平其他交易/其他来源持仓），数量取该任务真实持仓量（口径写清并测试）；先下 `STOP_LOSS`，确认受理（拿到 venue 单号）再下 `TAKE_PROFIT`（或明确记录两腿独立提交顺序）；一腿成功另一腿失败/未知时保留成功腿的追踪/撤销并进入对应状态，不重复创建成功腿。两腿均确认 OPEN → `ATTACHED`；入场未成交、无持仓 → 不挂腿、不判裸仓；入场终态未成交 → 作废终态、不告警。
3. **两腿互斥与竞态**：同一保护任一腿成交（通过成交/挂单查询发现）→ 必须撤销另一腿；撤单前若另一腿也已成交 → 两笔成交都如实入账、不丢成交；撤单 UNKNOWN → 不重复平仓、不重下保护，保持 `MANUAL_REVIEW`/`CLOSING` 由对账最终收敛；两腿都成交时校验总平仓量不超过该任务持仓量，超卖必须显式异常/人工，不静默。
4. **幂等与恢复**：执行器重启/重复轮询不得重复下腿、重复入账、重复撤单（每腿状态机 + `client_order_id` 唯一 + 成交去重）；入场分笔成交时保护数量随持仓更新（部分成交/加仓按规则处理并覆盖）。UNKNOWN 不假设结果，所有状态变更与交易所替身可核对。与真实提交器/对账循环同进程或分进程共存时，不得互相抢提交或重复平仓。
5. **保护成交入账（进入既有账本与账务，Decimal）**：`fills`（venue/venue_trade_id 唯一、`order_id`、账户、标的、方向、`position_effect=CLOSE`、`leverage`、数量、价格、手续费及币种、已实现盈亏）、`positions`（数量减少/部分平仓/归零删除，均价/已实现盈亏同既有平仓口径）、`accounts`（现金、手续费）、`strategy_allocations`（已实现盈亏/占用释放按既有 perp 平仓口径）、`orders`（若建腿订单行则状态/PARTIAL/FILLED 一致，允许无 intent）。重复回报按交易所成交 ID 去重；手续费/已实现盈亏须有独立 Decimal 复算测试。锁序沿用 `ExecutionBucketGate` 规范（账户→桶→业务行），不绕锁、不新造锁序死锁。若因 schema/FK 必须采用替代模型（如无 intent 的平仓成交订单），在 spec 说明并保证既有查询/对账/详情不回归。
6. **与停用/并平仓/人工平仓/反向平仓联动**：任何路径使该任务真实持仓归零 → 执行器下一轮发现后撤销两腿并收敛终态（事件留痕）；停用（不并平仓）时保护继续有效；`disable+close` 不得被保护触发单阻塞成“永久在途”（不插 `order_submit_intents`）；平仓中保护腿撤销有合理时延上界并记录告警。若某路径导致交易所仍有保护腿而本地已归零 → 必须对账发现并补撤，不允许静默残留。
7. **Python 集成测试（真实隔离 PG，项目既有方式；环境不具备时如实 BLOCKED，不得 mock 数据库冒充）** 至少：① 正常全链路：真实计划→REAL 入场单→两腿挂上 `ATTACHED`→TP 触发→STOP 撤销→成交入账→持仓归零→`CLOSED`，核对交易所替身挂单/成交与本地 `fills`/`positions`/`accounts`/`strategy_allocations`/`orders`；② 部分成交后保护数量一致；③ 执行器重启/重复轮询无重复腿/无重复入账；④ 两腿都成交如实入账不超卖；⑤ 单腿失败 → 进入 R28-4 重试/兜底；⑥ 停用不并平仓保护保持、并平仓归零后撤销；⑦ 与真实提交器/对账共存无重复；⑧ 既有 `test_live_reconcile.py`、`test_deepcoin_real_execution.py` 等回归。全程无真实外网。

## 六、R28-4 裸仓检测、兜底与异常处置

1. **裸仓判定**（写入 spec 并有测试）：对需要保护且该任务真实持仓 > 0 的保护，任一保护腿未全部确认 OPEN（缺失/挂单失败/被外部撤销/UNKNOWN 未核实/部分成交后数量不足）即视为裸仓/保护失效；无持仓不算裸仓。检测周期可配置。
2. **自动重试**：可重试失败默认最多 3 次（可配置），退避可配置/可注入（无需固定 sleep 阻塞）；每次新代次 `client_order_id`，且仅当旧腿已确定为未创建/已撤销时；UNKNOWN 不重发（先查证，仍不明转 `MANUAL_REVIEW`）。重试期间状态/事件可见。
3. **重试耗尽兜底**：默认 `FULL_CLOSE`——通过既有市价全平平仓订单链路（该任务真实持仓的全平 `orders` + `order_submit_intents`，走现有真实提交器/账本/风控/归因/对账/幂等）平掉该保护对应任务的真实持仓；不得平其他任务/策略/账户其他来源持仓（D3）。平仓在途/成交/失败/UNKNOWN 全走既有真实执行语义；平仓成交且持仓归零 → 保护 `CLOSED` 并撤残余保护腿；平仓本身失败/未知 → `MANUAL_REVIEW`，不无限反复下单。必须有测试证明：保护被破坏（如替身拒绝止损挂单或外部撤腿）重试耗尽后持仓被市价平掉、本地账本与替身一致、另一任务/交易持仓不被触碰。`ALERT_ONLY` 模式（保护级可配置/可切换）不自动全平，置 `ALERT_ONLY`/`MANUAL_REVIEW` 并持续告警事件，仍可人工全平或重挂。
4. **人工处置（REST，鉴权与幂等）**：在保护资源下新增动作端点（建议 `POST /api/v1/trade-tasks/{taskPublicId}/protections/{protectionPublicId}/actions`，body `{ "action": "...", "reason": "..." }`；或等价设计并在 API 文档写明），动作至少：
   - `REARM`：仅允许在未平仓且处于 `MANUAL_REVIEW`/`ALERT_ONLY`/重试耗尽的合法状态；清零重试、重置 `next_retry_at=now`，执行器用**新代次** `client_order_id` 重新挂保护（不得复用未证实撤销的旧单）；非法状态 409/422 带错误码。
   - `FALLBACK_CLOSE`：立即全平该任务真实持仓；必须幂等（重复调用/重试不产生第二张市价平仓单），走既有真实平仓链路；无持仓时拒绝或幂等完成（写清语义）。
   - `ACCEPT_ALERT_ONLY`：转入仅告警、停止自动兜底，仍可人工全平/重挂。
   - `MARK_RESOLVED`：仅在该任务真实持仓 = 0 时允许 → `CLOSED`；持仓 > 0 拒绝。
   动作全部持久化（重启不丢）、写 `protection_events`（actor、reason、动作前后状态）；归属/鉴权/非法迁移/重复动作均有测试；无 Web 页面可，但必须能经 curl/集成测试走通（REST 文档给请求/响应示例）。
5. **审计事件**：attempt、accepted/rejected、unknown、reconciled、triggered、sibling_cancelled、fill、closed、retry、exhausted、fallback_requested/submitted/failed、alert_only、manual_action 等每步一条。告警可不新造推送通道，但事件必须持久化且可经只读 API/DB 查询。
6. **测试**：重试第 3 次成功不进兜底；重试耗尽 + FULL_CLOSE 成交（见上）；UNKNOWN 不重发、查证明确后收敛、查证不明 → `MANUAL_REVIEW`；外部撤腿被检测并恢复或兜底；`ALERT_ONLY` 不自动平仓且可人工 `FALLBACK_CLOSE`；`REARM` 新代次成功；REST 鉴权/非法迁移/幂等；D3 多任务同账户/同标的持仓隔离反例。

## 七、R28-5 AC-7 验收准备（离线演练脚本 + 清单 + 设计/API 文档）

1. `docs/superpowers/specs/2026-12-22-ac7-acceptance-checklist.md`：前置条件（用户提供 Testnet/Demo 环境、测试账户与资产；凭据仅环境变量/密钥引用、不入库不入日志；真实运行开关与保护配置、风险告知）；操作步骤（建账户→指标/策略/交易→enable→信号→计划→成交→详情核对→保护两腿→触发→停用后无新提交）；交易所侧核对项（外部订单号、成交号、量/价、手续费、余额/持仓、触发单）与本地对照；证据采集/脱敏（保留字段、保存位置、禁存凭据）；失败判定与回滚（停用、撤单、人工处置）；恢复条件；明确哪些只能在真实测试网完成（标注未验证）。
2. `scripts/e2e/ac7_acceptance_check.py`（路径可调但必须在 `scripts/e2e/`）：至少 `--plan`（打印步骤/检查清单）、`--preflight`（只读检查环境变量名称、开关默认关闭、无真实网络；不打印秘密值）、`--verify <evidence.json>`（离线核对导出证据：订单/成交/手续费/持仓/保护腿一致性；不发网络）；合理成本内可加 `--rehearsal` 用替身/隔离 PG 生成并核对样例。附最小脱敏证据模板/样例（占位假数据，禁止真实凭据/真实账户信息）。脚本必须有示例自测运行证据并存 `iterations/028/evidence/`；文档说明它不替代真实 AC-7。
3. `docs/superpowers/specs/2026-12-22-position-protection-design.md` 与 `docs/superpowers/api/2026-12-22-position-protection-api.md`：保护状态机与全部状态/迁移表、表结构、登记规则（含无 stop/target 边界）、触发单请求/响应字段与 CCXT 证据级别、两腿互斥与竞态处理、成交入账字段与口径、裸仓检测/重试/兜底/人工处置/审计、REST 契约（路径/字段/状态码/错误码/幂等/示例）、默认开关与限制、未验证项（真实触发单行为、真实成交查询、真实环境）、与 D3/停用/对账的兼容；并列出后续轮待办（Web 展示保护状态/处置按钮；真实环境 AC-7 验收需用户准备与授权）。

## 八、自验、证据、报告格式、时间与交接

- **回归范围**：Java 新增保护集成测试 + 全量（既有 ≥1545 用例，报告写清精确总数/失败数/BUILD 结果与命令 `mvn -o -B -pl tradepulse-bootstrap test`，如需模块依赖按实际写）；Python 新增单测 + 集成 + 全量（命令与计数）；Web 未改则明确“未重跑/未改”，若改了或其序列化受影响则跑相关测试并报告。
- **证据**：原始命令与完整日志存 `iterations/028/evidence/`（文件名、测试类、测试数、失败数、时间与报告一致；不能只存截断摘要）。`PIR-Checks` 逐条列出 `R28-1`..`R28-6` 的 PASS/FAIL 及最坏值/关键断言、命令、证据路径；`PIR-Evidence` 逐项对应；不得用第 27 轮结果充数。新发现缺陷：先给失败输出/实际值，再最小修复并写回归。
- **报告** `iterations/028/implementation-report.md`：顶部 `PIR-Iteration: 28`、状态（COMPLETED/PARTIAL/BLOCKED）、执行者 B、派工提示词路径与来源（用户 C 决定 + `iterations/027/review-report.md`）；Git 拉取前/后 SHA 与新增提交、源码提交 SHA、报告提交 SHA、远端引用核对、工作区剩余改动；开工/恢复/结束时间（带时区）与有效工作分钟、派工预估 vs 开工确认 vs 实际偏差；修改文件（含迁移版本号）；新增/改动测试与关键断言行；新发现缺陷与修复；限制/未解决风险/未验证项（特别写明真实触发单与真实测试网未验）；后台任务与子代理台账（交接时不得有运行中；`COMPLETED` 时 `PIR-Inflight: []`）。
- **时间预估（A 基线）**：约 **120 分钟（90–240 分钟）**有效工作。依据：保护域/迁移/Java 登记与 API/集成测试约 35–70 分钟；Python 触发单适配+替身+单测约 25–50；保护执行器+成交入账+集成测试约 35–80；兜底/人工处置+REST/测试约 20–40；AC-7 文档/脚本+回归+报告约 15–30（不含排队/环境故障；若受既有提交器/对账耦合返工，上界可能拉长）。B 开工前复核并写明是否修正，记入报告；上界超过 A 上界 2 倍先向用户说明差异并保存检查点；有效时间超过当前上界且必达未全过时保存 `PARTIAL` 检查点并告知已完成/剩余/在跑/新预估。
- **后台任务与子代理**：按 PIR 规则登记、对账、交接前全部回收或停止（会写文件的不得留运行中）；`COMPLETED` 送审前 `PIR-Inflight` 为空。等待评审/恢复时不得私自继续下一轮。

## 九、交接回复必须包含

拉取前/后 SHA、源码与报告提交 SHA、开工/结束时间与有效工作分钟；实际修改文件（按目录/文件列出）；每条 `R28-1..R28-6` 的 PASS/FAIL 与命令、原始日志路径、关键断言行/最坏值；新增与改动测试清单；所有未运行项与原因；已知限制、未验证项（真实触发单/真实交易网）；是否触及真实凭据/网络（必须为否）；工作区剩余改动。只完成部分则 `PARTIAL`/`BLOCKED` 如实，不写 COMPLETED。
