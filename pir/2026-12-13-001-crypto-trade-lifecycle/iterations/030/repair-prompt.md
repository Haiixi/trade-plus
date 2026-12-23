# PIR 2026-12-13-001 第 30 轮返修提示词

Prompt status: READY
PIR-Iteration: 30
PIR-Required: ["R30-1", "R30-2", "R30-3", "R30-4", "R30-5", "R30-6", "R30-7", "R30-8"]
接收方：B（实施）
来源：A 对第 29 轮交付的独立评审 `iterations/029/review-report.md`（结论 **CHANGES_REQUESTED**，执行者评分 64/100，本轮 2/8 仅 R29-3、R29-8 PASS；AC-1..AC-6 保持 PASS，AC-7 仍 UNVERIFIED，整体 6/7）。本文件是第 30 轮**缺陷返修**派工，不扩大范围、不重开新能力。

## 一、任务与不可变约束

- 任务 `2026-12-13-001-crypto-trade-lifecycle`，批次 `pir/2026-12-13-001-crypto-trade-lifecycle/`，第 30 轮。基线：A 第 29 轮评审文档提交（`git pull --ff-only` 后 `git log -1` 即本评审提交；其父提交为第 29 轮交付报告 `7c18d4cc`）。分支 `features/261213-trend-smc-full-chain`。被审源码 `3036322e619f3a6ec0eb1f7fe1a4ce140f2fd14d` 已在本基线历史中，直接在其上返修。
- 只允许在现有分支推进；允许路径以 `state.yaml` 为准：`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`（`apps/web/` 可改但本轮不要求）。禁止改 A 的历史评审/实施报告（`iterations/029/` 下已有文档不可改）、禁止改 `history`、禁止改 `plan.md` 已裁决结论。若需数据库变更，在 V72 之后追加新迁移（V73+）；不要改已合入的 V71/V72（除非仅修正未被使用的注释/索引且报告说明，优先新迁移）。
- **禁止**使用或回显真实 Deepcoin 凭据，禁止真实下单、访问真实交易所/测试网、读取真实资金。**并且本轮必须做到测试/回归期间零外网访问**：任何 webhook/告警/HTTP 客户端（包括 `FeishuWebhookClient`）必须被测试配置禁用或指向本地回环替身；上一轮 Java 全量日志出现了 839 条向 `open.feishu.cn` 的真实外发请求（哑值 URL、HTTP 400），这是 F-72，必须修复并在报告如实披露。
- 验证只用隔离 PostgreSQL（既有 Testcontainers / 本地 docker PG 方式）、测试凭据与本地回环 HTTP 替身。真实执行开关与保护开关默认关闭；不解锁真实使用；不把 AC-7 或其子项标 PASS（AC 状态由 A 评）。
- D3「仅本交易」约束不放宽；既有 `ExecutionBucketGate` 锁序（账户→桶→业务行）与账本 Decimal 口径不变；不调用交易所设置杠杆/保证金模式/持仓模式/划转等写接口。
- 不得降低标准、不得把未运行检查写成 PASS、不得把 B 自述当 A 独立证据。既有通过断言不得删除/弱化；确需调整时说明保护新时序/新契约所必需并保留原测试意图（F-69 的 `test_protection_closed_cleanup_cancels_live_legs` 属于**固化错误状态**的断言，必须按新契约修正并在报告列明）。上一轮报告与实际不符之处（"未触及真实网络=否"）本轮必须修正并如实表述。
- 本轮**明确不做**：新的保护能力扩张、Web 保护面板、真实 Testnet/Demo 的 AC-7 执行（依赖用户准备环境与另行授权）。只修 §三～§八 的 S1/S2 与证据问题。

## 二、接手条件与交付步骤

1. **先拉取再动手**：`git pull --ff-only` 取到 A 的第 29 轮评审提交，记录拉取前后 SHA；读 `state.yaml`、本提示词、`iterations/029/review-report.md`（§四 F-66..F-92 及行号）、`iterations/029/implementation-report.md`、`iterations/029/repair-prompt.md`（R29-1..R29-8 原始要求），再读涉及源码。拉取失败或分叉按规则记 `BLOCKED`，不得绕过。
2. 开工前把 `state.yaml` 更新为 `phase: ITERATING` / `status: ITERATING` / `iteration: 30`，`workspace.current_revision` 保持被审源码 `3036322e619f3a6ec0eb1f7fe1a4ce140f2fd14d`，写本轮 `next_action`；只改 B 负责的进度字段，不动 A 的约束/历史/AC。
3. 按 §三～§八返修；§九为交接回复必须包含。
4. 全部完成后**先提交并推送本轮源码/测试/文档**，得到源码提交 SHA；再在**该提交的干净工作树**（`git status --porcelain` 为空）上重跑 §八要求的回归并保存原始日志（日志头必须记录 `git rev-parse HEAD`、运行前后的 `git status --porcelain`、实际完整命令、时间）；随后写 `iterations/030/implementation-report.md`（`COMPLETED` 或如实 `PARTIAL`/`BLOCKED`），更新 `state.yaml`：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 30`、`artifacts.repair_prompt: iterations/030/repair-prompt.md`、`artifacts.implementation_report: iterations/030/implementation-report.md`、`artifacts.review_report: iterations/029/review-report.md`、`workspace.current_revision`: 本轮源码提交 SHA、`current_dirty_files` 如实清空、`next_action` 指向 A 独立复核；**不要**自行往 `history` 加条目；提交并推送报告、证据、state。回复 A「执行完成，等待评审」（或如实 PARTIAL/BLOCKED），不要自动开始下一轮。

## 三、R30-1 全平置位与生命周期状态机旁路（F-66、F-67、F-68、F-69、F-70、F-71）

1. **F-66 `/orders` CLOSE 全平置位**：`PaperService.createOrder`（`:348-353`）/`doCreateOrder` 解析 `closeTarget` 后 REAL 走 `createRealOrder`（`:650-690`），全程不调用 `markProtectionCancelRequested`。要求：任何使任务该标的真实持仓归零的全平入口（`/positions/{id}/close`、`POST /api/v1/paper/orders` 的 CLOSE 推断、`TradeTaskService.disable(closePositions=true)`）统一走同一置位 helper；部分平仓不得置位。测试：`POST /orders` 全量平仓 → 断言 DB `position_protections.cancel_requested_at` 非空；部分量 → 为空（真实 Spring+PG）。
2. **F-67 同事务多行全平置位**：`PaperPositionService.markProtectionCancelRequested`（`:230-251`）按"同任务同标的其它行 `quantity>0` 即 return"判断，`TradeTaskService.disable`（`:1088-1114`）在同一事务里逐行建全平单时所有行都 >0 → 全部不置位。要求：按批次/总量判定（本次全平单未成交量合计覆盖任务该标的全部剩余正持仓，或 `disable` 整批完成后统一置位）；覆盖不同 allocation 的 2 行与 3 行。测试：不手工改行状态，在同一批/同一事务内多行全平 → 断言置位；并发多在途多行也成立。
3. **F-68 零持仓不忽略在途 APPLIED 兜底单**：`_handle_zero_position`（`protection.py:5114-5216`）只处理 PENDING 兜底动作（`_cancel_pending_fallback_action_on_zero:5044-5111`），对已 `APPLIED` 且绑定订单/意图未终态的兜底全平单直接发 `fallback_filled` 并 `_transition_closed`（`:4932-4968`）。要求：零持仓时若存在 APPLIED 且订单/意图非终态的兜底动作，不得 CLOSED/发 `fallback_filled`，等其终态后按 `_monitor_fallback` 结果收敛（FILLED→正常收尾；CANCELED/REJECTED→MANUAL_REVIEW），或转人工。测试：在途 APPLIED 兜底单 + 持仓归零，分别模拟订单随后 FILLED 与 CANCELED，断言状态/事件/`fallback_filled` 不误发。
4. **F-69 历史 CLOSED 分支不得静默清理**：`protection.py:5400-5417` 在 `status in (CLOSED, VOIDED)` 时 `_cleanup_terminal_legs`（`:2307-2338`）→ `_escalate_terminal_unresolved_legs` → `_clear_naked` → return；正持仓/活腿可被静默撤掉且不入账、不升级、清告警。要求：CLOSED 历史分支先查持仓与腿——持仓 >0 且腿非全终态 → 转 MANUAL_REVIEW + 持续裸仓告警；TRIGGERED 有成交必须走 `_book_collected_fills` 入账；撤腿后若曾存在活腿写事件/告警。修正 `test_protection_closed_cleanup_cancels_live_legs`（`test_protection_integration.py:3913-3932`）为正确契约：带正持仓不得静默清成 CLOSED。
5. **F-70 撤单被拒后复核不得把空列表/无匹配当已撤**：`_verify_after_cancel_reject`（`protection.py:2233-2259`）`:2257-2258` 在 `pending is not None and history is not None` 时直接 `return "CANCELLED", []`。要求：只有明确否定证据（`clOrdId` 回显匹配且为已撤、`order_state=='canceled'`、或查询窗口完全覆盖且明确不存在）才 CANCELLED；空列表、无回显、窗口未尽、结果不完整、查询失败 → 保持 `CANCEL_UNKNOWN`/`UNKNOWN`。测试：空列表、无回显、窗口未尽三条经真 PG+替身走完整路径（断言腿仍 CANCEL_UNKNOWN/UNKNOWN、允许的新单数为 0）。
6. **F-71 REARM 不得复活旧 APPLIED 兜底动作**：`_resolve_fallback_order_id`（`protection.py:4659-4699`，`:4666-4677` 取任意最新 `FALLBACK_CLOSE AND status='APPLIED'`）在 REARM 清空 `fallback_order_id` 后会把上一周期旧单填回（调用点 `:4713`、`:4863`）。要求：只解析**当前周期**的 APPLIED 动作与订单（按当前幂等键/周期号/`fallback_requested_at` 之后，或 REARM 时把旧周期动作标记为非当前）；无当前周期证据返回 None。测试：旧 APPLIED 终态 → REARM → 新周期兜底/监控 → 断言 `fallback_order_id` 不指向旧单、请求计数与状态正确。

## 四、R30-2 兜底覆盖、重试与并发守卫（F-73、F-77、F-78、F-84）

1. **F-73 撤单中的全量平仓单不算覆盖**：`PositionProtectionCloseSupport.java:42-45,106-122,164-178,197-203` 与 `PositionProtectionActionExecutor.java:329-361` 只比剩余数量，会把 `CANCEL_PENDING/CANCEL_SENDING` 意图（或平台已 CANCELLED 而意图未终态）的覆盖单当 `EXISTING_CLOSE/applied=true`，随后 Python 绑定它并在其 CANCELED 时进 MANUAL_REVIEW，不再下全平单。要求：覆盖判定排除撤单中/已撤/已拒订单；这类单返回可重试等待终态；补该场景测试（最终仍下发一张全平单）。
2. **F-77 可重试冲突上限/升级**：`PositionProtectionActionExecutor.java:72-78` 把 `VENUE_POSITION_MISMATCH/POSITION_CHANGED/BUCKET_CHANGED` 等列为 retryable；`protection.py:4296-4383` 只增 attempts/退避，无最大次数转 `MANUAL_REVIEW`；`_monitor_fallback:4777-4831` 只超时发 `naked_alert`。要求：明确并实现策略——达阈值升级 `MANUAL_REVIEW`/告警，或在文档与运维可观测中明确无限退避并给出告警；补持续 `VENUE_POSITION_MISMATCH` 达 N 次测试（若选择保留原测试 `:946-984`，须说明为何满足阻断条件）。
3. **F-78 多行兜底重复调用与成交扣减**：`PositionProtectionActionExecutor.java:392-407` 每行下一张全平单；`PositionProtectionCloseSupport.java:164-178` 要求单张覆盖合计持仓 → 多行首次提交后新幂等键重试误报 `PARTIAL_CLOSE_IN_FLIGHT`（`:332-335`）。要求：覆盖判定按"所有覆盖该任务该标的在途平仓单的未成交剩余量合计 ≥ 总持仓"或改为一张总量单；补多行兜底重复调用测试；补 `filledContracts>0` 时 `remainingCloseQuantity` 扣减的 Java 测试（当前夹具全 0，`RealExecutionFixtureService.java:456-461`）。
4. **F-84 `_set_manual_review` 不得踩并发 REARM**：`protection.py:1336-1348` 加锁后无条件写 `status=MANUAL_REVIEW`；`_monitor_legs` 自 `:2997` 持连接跨 HTTP 写回。要求：写前重读状态/迁移守卫（只允许从合法源状态转，ATTACHING/CLOSED 不被覆盖），必要时按版本/`updated_at` 乐观校验；补并发双连接 REARM 与旧快照写回测试。

## 五、R30-3 契约一致性、最小权限与删除路径（F-74、F-75、F-76）

1. **F-74** `allowedActions` 与 POST 同规则：`PositionProtectionRules.java:32-41,55-59`、`PositionProtectionQueryService.java:187-190,214-216` 目前在有 UNKNOWN 腿时仍下发 `REARM`/`MARK_RESOLVED`，而 POST 无 `acknowledgeUnknownLegs` 必 409（`PositionProtectionActionExecutor.java:190-193,286-289`）；`PositionProtectionApiIntegrationTest.java:2060-2078` 把不一致断言为预期。要求：GET 不下发或显式暴露"需确认"标志/参数，使"GET 可用 ⇒ POST 默认前置不触发 409"；补 GET×POST（无确认/带确认）成对断言，并改掉固化不一致的测试。
2. **F-75** 收紧执行器权限：`tradepulse-bootstrap/scripts/create_runtime_executor_role.sql:57` 仍授予 `position_protections` 的 `INSERT`（生产 Python 不插入，Java `PositionProtectionRegistrar.java:176` 登记）。要求：改为 `position_protections` 仅 `SELECT, UPDATE`；legs/actions 保留所需、events append-only；补 `has_table_privilege('position_protections','INSERT')=false` 断言并确认正常路径仍有权限。
3. **F-76** `StrategyService.delete`（`:266` 删订阅 → V51 `trade_tasks.subscription_id ON DELETE CASCADE` → V72 RESTRICT）应为 409 `PROTECTION_HISTORY_PRESENT` 而非 500。要求：删除策略前检查保护历史并抛统一 409（事务回滚、不删数据）；补真实 Spring+PG 测试（HTTP 状态与全行保留）。

## 六、R30-4 事件、告警、错误分类与独立开关（F-79、F-80、F-81、F-82、F-83）

1. **F-79** `protection.py:2919-2945` 的 UNKNOWN 超时分支每轮都写 `leg_reconciled` 并覆盖 `last_error`；要求只在状态/错码变化时写，保留原始错误字段，补重复扫描不刷事件断言。
2. **F-80** `_set_manual_review`（`:1341-1362`）在状态/错码相同时不写事件，导致共享持仓第二笔独立超卖无审计；要求每次新事故（不同腿集合/交易/attempt）都落事件，补测试。
3. **F-81** `admission_api.py:204-318` 把 408/425/429 当永久失败；`_unavailable`（`:566-589`）把所有 `URLError`（含 URL/证书配置错）当可重试不可用。要求：429/408 按 Retry-After 或期限重试，配置类错误明确失败并写诊断；补测试。
4. **F-82** `_escalate_terminal_unresolved_legs` 把状态升级为 MANUAL_REVIEW 后，CLOSED 分支仍调 `_clear_naked`（`protection.py:5416`）清掉 `naked_since/last_naked_alert_at`，后续告警被节流/丢失；要求非正常收敛不清告警状态，补测试。
5. **F-83** `protection.py:5758-5765` 与 `main.py:167-174`：只开独立 `TRADEPULSE_PROTECTION_SCAN_ARMED` 时不自动执行扫描（注释称只观察，实际需主开关 `real_execution.send_allowed()`）。要求：按文档语义解耦只读对账/扫描与真实执行主开关，或修正文档/预检并说明；补测试。

## 七、R30-5 跨语言与测试卫生（F-85、F-86、F-87）

1. **F-85** `tests/support/fakes.py:56-121` 把所有含 `TimeoutException` 的错误重写成 connect-refused；`protection.py:4257-4290` 只识别 `urllib3` ConnectTimeout/ConnectionRefusedError（read timeout 抛 `TimeoutError` 未分类）。要求：新增真实 read timeout / 连接中丢响应 / 5xx 的跨语言用例（真实 Uvicorn 延迟/断开），把 `TimeoutError` 等纳入可重试分类；断言语义一致（UNKNOWN/MANUAL_REVIEW，不重复下单）。
2. **F-86** `test_protection_cross_language.py:789` 直调私有 `_dispatch_fallback_action` 模拟真实 Java `NO_POSITION` 且仅本地零仓（本地 `local_pos>0` 只见于假 JSON `test_protection_integration.py:3377`）。要求：经公共路径 `_dispatch_fallback_action`/`run_protection_scan` 对真实 Java 返回 `NO_POSITION` 且 Python 本地仓非零的用例，断言不记 APPLIED、不发 `fallback_filled`、保护状态语义一致。
3. **F-87** `tests/support/fakes.py:536-567` 记录请求头时打印 `Authorization: Bearer …`；要求脱敏后记录，并检查其它测试日志不打印令牌/口令。

## 八、R30-6 AC-7 脚本、文档口径与离线证据（F-72、F-88、F-89、F-90、F-91）

1. **F-72 测试零外网**：查清 Java 全量回归中 `FeishuWebhookClient` 外发的触发条件（`scheduling-2` 线程，839 条请求，`open.feishu.cn`，HTTP 400 WARN）。修复为测试/默认配置不向公网发请求（禁用 webhook 告警外发或指向回环替身），重跑全量证据；**在实施报告与交接回复中如实披露上一轮发生过飞书哑值 webhook 请求（无真实凭据、无交易数据），不得再写"未触及真实网络=否"**；交接按"凭据 / 交易所 / 其它外网"三项分别回答。补一条回归保护（如断言测试配置下 webhook 不告警外发 / 无公网地址被配置）。
2. **F-88** `scripts/e2e/ac7_acceptance_check.py:438-468,510-549` 的 `disarmed_by_design`/`write_path` 未检查 `TRADEPULSE_LIVE_TRADING`；纳入检查并补单测。
3. **F-89** `ac7_acceptance_check.py:550-622` 遇 `OSError` 被 `_check` 吞成 `NO_EVIDENCE` 放行（fail-open）；`allow_mainnet` 缺省/非法未校验。要求 fail-closed 并补单测。
4. **F-90** `ac7_acceptance_check.py:1350-1361` 的 `--plan` 仍写旧 V71 迁移文案（应为 V71+V72）；`runtime/python/tradepulse_runtime/exchange/deepcoin.py:98-113` docstring 仍称 CCXT 契约"恰为交易所接受建单字段"未标 `clOrdId` 真实接受性未验证。全文 grep 清残留并统一。
5. **F-91** 证据小瑕疵：`r29-clean-pg-migrate.txt` 头缺运行前后 porcelain 与完整命令；preflight 日志的 `PG_DSN` 口令 `***` 与 `<test-value>` 归档替换须在报告明确披露；"—全量日志唯一 [ERROR]"等表述须与日志一致（WARN 大量飞书行本身不矛盾，但须与 F-72 一并说明）。本轮每份证据头统一 HEAD/前后 porcelain/完整命令/脱敏说明。

## 九、R30-7 测试覆盖补齐（F-92 等）

- UNKNOWN 六场景中至少"分页未尽 / 查询失败 / 确定业务拒绝"经真 PG+替身（或真实 Java）走完整路径，不只跑纯函数单测（`test_protection_executor_unit.py:641` 仅构造数据）。
- 真实 REST REARM → 断言新代次 `clOrdId` 实际挂单（腿/意图/替身请求计数），不只验字段清空与 409（`PositionProtectionApiIntegrationTest.java:1434-1494`）；Python 侧不再仅靠 SQL 造 REARM 效果（`test_protection_integration.py:2518` 等）。
- F-46 测试（`test_protection_integration.py:2654-2694`）补 `strategy_allocations` 断言（真实持仓/资金桶变化）。
- F-69 修正已固化的错误断言（见 R30-1.4）；F-74 修正不一致断言（见 R30-3.1）；所有新/改测试在报告列类、方法、关键断言行号与最坏值。

## 十、R30-8 干净树回归、证据与报告

- **强制顺序**：(a) 提交本轮全部源码/测试/文档并推送 → 得到源码提交 SHA S；(b) `git status --porcelain` 为空后，在 S 的独立干净 worktree 运行全部回归（含 gitignore 工具链说明）；(c) 每份日志头记录实际 `git rev-parse HEAD`（必须=S）、运行前后 `git status --porcelain`（必须为空）、实际完整命令、时间（日志时间戳必须晚于 S 的提交时间）；(d) 提交报告、证据、state 并推送。
- **回归范围**：Java 保护定向 + Java 全量（上一轮 1598 基线，修后更新精确计数）；Python 新增/改单测 + 集成 + 全量（上一轮 1396 passed/10 skipped 基线）；若改迁移/角色脚本，重跑 pg-migrate 与权限验证；Web 未改则明确未重跑。全部原始完整日志存 `iterations/030/evidence/`（文件名、测试类、总数、失败数、时间与报告一致；不能只存截断摘要）。**回归期间验证零外网请求**（可查日志无 `open.feishu.cn`/无 webhook WARN，或网络隔离运行）。
- **报告** `iterations/030/implementation-report.md`：顶部 `PIR-Iteration: 30`、状态（COMPLETED/PARTIAL/BLOCKED）、执行者 B、派工提示词路径与来源（`iterations/029/review-report.md`）；Git 拉取前/后 SHA、源码/报告提交 SHA、远端引用核对、工作区剩余改动；开工/结束时间（带时区）与有效工作分钟、预估 vs 实际偏差；修改文件（含迁移版本号）；**逐条 F-66..F-92 的关闭/未关闭状态、修改位置、新增测试与关键断言行号（失败→通过）**；未运行项与原因；限制/未验证项（真实触发单、真实测试网、跨语言环境）；后台任务与子代理台账（交接时不得有运行中；`COMPLETED` 时 `PIR-Inflight: []`）；"是否触及真实凭据/交易所/其它外网"逐项如实。
- **PIR-Checks** 逐条列 `R30-1`..`R30-8` 的 PASS/FAIL 及最坏值/关键断言、实际命令；`PIR-Evidence` 逐项对应；不得用第 29 轮结果充数。
- **时间预估（A 基线）**：约 **150 分钟（90–240 分钟）** 有效工作。依据：F-66..F-71 六个生命周期旁路约 40–70 分钟；F-73/F-77/F-78/F-84 约 20–40；F-74..F-76 约 15–25；F-79..F-83 约 15–30；F-85..F-90 与 F-72 零外网修复约 20–35；干净树全量回归（Java 全量约 37 分钟 + 定向 + Python 全量约 6 分钟）与报告约 30–45。若开工复核需修正上界，写明依据；上界超过 A 上界 2 倍（480 分钟）先向用户说明并保存检查点。
- **后台任务与子代理**：按 PIR 规则登记、对账、交接前全部回收或停止（会写文件的不得留运行中）；`COMPLETED` 送审前 `PIR-Inflight` 为空。等待评审/恢复时不得私自继续下一轮。

## 十一、交接回复必须包含

拉取前/后 SHA、源码与报告提交 SHA、开工/结束时间与有效工作分钟；实际修改文件（按目录/文件列出）；每条 `R30-1..R30-8` 的 PASS/FAIL 与命令、原始日志路径、关键断言行/最坏值；逐条 F-66..F-92 关闭情况；新增与改动测试清单；所有未运行项与原因；已知限制、未验证项（真实触发单/真实交易网/跨语言测试环境）；**是否触及真实凭据 / 真实交易所或测试网 / 其它外网三类分别如实回答**（含上一轮飞书哑值请求的披露与本轮零外网证据）；工作区剩余改动。只完成部分则 `PARTIAL`/`BLOCKED` 如实，不写 COMPLETED。
