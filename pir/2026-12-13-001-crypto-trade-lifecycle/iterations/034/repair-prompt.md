# PIR 2026-12-13-001 第 34 轮返修提示词

Prompt status: READY
PIR-Iteration: 34
PIR-Required: ["R34-1", "R34-2", "R34-3"]
接收方：B（实施）
来源：A 对第 33 轮交付的独立评审 `iterations/033/review-report.md`（结论 **CHANGES_REQUESTED**，执行者评分 80/100，本轮 1/3：R33-3 PASS（流程层）、R33-1/R33-2 FAIL；AC-1..AC-6 保持 PASS，AC-7 仍 UNVERIFIED，整体 6/7）。本文件是第 34 轮**缺陷返修**派工，不扩大范围、不重开新能力。

## 一、任务与不可变约束

- 任务 `2026-12-13-001-crypto-trade-lifecycle`，批次 `pir/2026-12-13-001-crypto-trade-lifecycle/`，第 34 轮。分支 `features/261213-trend-smc-full-chain`。开工前 `git pull --ff-only` 取到 A 第 33 轮评审/第 34 轮派工提交（其父提交为第 33 轮交付文档 `2df807444aa9b8a49595da056e6e81da1c61bf30`），记录拉取前后 SHA；被审源码基线/上一轮源码 `S=ad8ce71ccb03c9718458b16e4f8488434309c45c` 已在该历史中，直接在其上返修。
- 只允许在现有分支推进；允许路径以 `state.yaml` 为准：`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`（`apps/web/` 可改但本轮不要求）。禁止改 A 的历史评审/实施报告（`iterations/033/` 及更早文档不可改）、禁止改 `history`、禁止改 `plan.md` 已裁决结论。本轮无需数据库变更；如确需，仅在 V72 之后追加 V73+，不得改已合入 V71/V72。保留轮次前既有未跟踪文件 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`，不触碰不提交。
- **禁止**使用或回显真实 Deepcoin 凭据，禁止真实下单、访问真实交易所/测试网、读取真实资金。**测试与回归期间必须零外网访问**（沿用第 33 轮回环替身、日志/连接扫描与统一日志头）；不得把未运行检查写成 PASS。
- 验证只用隔离 PostgreSQL（既有 Testcontainers / 本地 docker PG 方式，V1..V72）、测试凭据与本地回环 HTTP 替身；真实执行开关与保护开关默认关闭，不解锁真实使用；不把 AC-7 或其子项标 PASS（AC 状态由 A 评）。
- D3「仅本交易」约束不放宽；既有 `ExecutionBucketGate` 锁序与账本 Decimal 口径不变；不调用交易所设置杠杆/保证金模式/持仓模式/划转等写接口。
- 不得降低标准；既有通过断言不得删除/弱化；修正第 33 轮固化的错误夹具假设须在报告列明原意图与新契约。不得把 B 自述当 A 独立证据。
- 本机资源约束：4 vCPU / 16GB，同一时刻最多运行 1 个重型命令（`mvn test` / `mvn verify` / 调用 Maven 的脚本 / `/opt/chrome-testing/chrome-wrapper.sh` / esbuild、vite、npm build）；不要用 `MAVEN_OPTS` 或 `-DargLine` 调高堆上限。
- 本轮**明确不做**：真实 Testnet/Demo 的 AC-7 执行、真实网络/真实凭据、新保护能力、Web 面板、Java 生产行为改造（本轮只修导出器/测试/文档与必要校验；若认为需改 Java/verify 契约，先按现有契约能否兼容处理，确需改动须在报告说明并保持既有测试不弱化）。

## 二、接手条件与交付步骤

1. **先拉取再动手**：`git pull --ff-only` 取到 A 第 34 轮派工提交，记录前后 SHA；读 `state.yaml`、本提示词、`iterations/033/review-report.md`（§四 F-95/F-96/F-97 与行号）、`iterations/033/implementation-report.md`、`iterations/033/repair-prompt.md`、`iterations/033/evidence/`、`scripts/e2e/ac7_evidence_export.py`、`scripts/e2e/ac7_acceptance_check.py`、相关 Java/Python 契约与迁移。拉取失败/分叉按规则记 `BLOCKED`，不得绕过。
2. 开工前把 `state.yaml` 更新为 `phase: IMPLEMENTING` / `status: IMPLEMENTING` / `iteration: 34`，保留 `workspace.current_revision` 为 `ad8ce71ccb03c9718458b16e4f8488434309c45c`（源码完成后再改），写本轮 `next_action`；只改 B 负责的进度字段，不动 A 的约束/历史/AC/plan。
3. 按 §三～§五返修；§六为交接回复必须包含。
4. 全部完成后**先提交并推送本轮源码/测试/文档**，得到源码提交 SHA（S_new）；再在**该提交的独立干净 worktree**（`git status --porcelain` 为空）重跑 §五要求的回归并保存原始日志（日志头含 HEAD/预期 S_new/工作树/运行前后 git status/完整命令/起止时间）；随后写 `iterations/034/implementation-report.md`（`COMPLETED` 或如实 `PARTIAL`/`BLOCKED`），更新 `state.yaml`：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 34`、`artifacts.repair_prompt: iterations/034/repair-prompt.md`、`artifacts.implementation_report: iterations/034/implementation-report.md`、`artifacts.review_report: iterations/033/review-report.md`、`workspace.current_revision`: S_new、`current_dirty_files` 如实清空、`next_action` 指向 A 独立复核；**不要**自行往 `history` 加条目；提交并推送报告、证据、state。回复 A「执行完成，等待评审」（或如实 PARTIAL/BLOCKED），不要自动开始下一轮。

## 三、R34-1 F-95（S1，阻断）真实 Java 计划单外部客户单号映射

- **缺陷事实**：导出器 `scripts/e2e/ac7_evidence_export.py:588-590` 要求 `order_submit_intents.client_order_id == orders.client_order_id`；`:1112/:1140` 输出 `orders[].clientOrderId`/`fills[].clientOrderId` 取 `orders.client_order_id`。真实 Java 计划单 `orders.client_order_id='plan-'+plan.getPublicId()`（`PositionPlanService.java:549`、`:429`；`PaperService.java:581-584`；`F41PlanGateConcurrencyIntegrationTest.java:317` 等断言），外部 `clOrdId` 由 `PaperService.createRealSubmitIntent`（`PaperService.java:1124` 附近）生成 `TP...` 写入 `order_submit_intents.client_order_id`，主代码不回写统一；测试夹具 `test_r33_ac7_evidence_export.py:404/409` 错误写成相同值。A 已复现真实形态抛 `ORDER_CONTRACT_CONFLICT`。
- **要求**：
  1. 导出器为每个订单确定**外部客户单号**：有 `order_submit_intents` 时使用 `intent.client_order_id`（要求非空；不再要求与 `orders.client_order_id` 相等）；仅有保护腿时使用 `protection_legs.client_order_id`，并校验其与 `orders.client_order_id` 一致（保护订单由保护模块按腿号写入）；两者都无仍 fail-closed。将选定的外部单号用于 `orders[].clientOrderId` 与对应 `fills[].clientOrderId`；不要输出 `plan-...` 等内部幂等号替代交易所 `clOrdId`。
  2. 在 `_fetch_rows` 中为 `order_submit_intents` SELECT `venue_order_id`，并在意图/订单 `venue_order_id` 均非空时校验一致（否则 fail-closed；如果订单侧为空则按既有方式处理，保持可解释）。
  3. 测试夹具改为真实 Java 语义：入场订单 `orders.client_order_id='plan-<uuid>'`，意图 `client_order_id='TP...'`（两者不同）；可再覆盖一条 `MANUAL`/平仓订单（`orders.client_order_id` 为 UUID 或 `plan-...`，意图为 `TP...`）；断言导出 JSON 中对应订单/成交 `clientOrderId` 等于意图 `TP...`、保护腿仍为 `TPP...`，且 `--verify` 18/18 PASS。增加一条回归断言：如果错误地回到要求两者相等，测试会失败。
  4. 实施报告新增「第 33 轮报告口径更正」清单，列明第 33 轮报告 `:109` “生产计划单订单/意图 clientOrderId 相同”的表述错误及新契约（不改第 33 轮旧文档）。

## 四、R34-2 F-96（S2，阻断）真实计划数量/保护 `planned_quantity` 契约

- **缺陷事实**：导出器 `:642-646` 对所有订单要求 `quantity == contracts × contractValue`；`:1188-1200` 以 `position_protections.planned_quantity` 作为 `positionQuantity` 并要求等于 `contracts × contractValue`；`:1219-1223` 要求其等于入场 fills 基础量合计。真实 Java 流程中 `SignalPlanPoller.java:959-983` 传 `qtyStep/minQty/minNotional=null`，`PositionSizer.java:120-129` 仅 8 位向下取整，`PositionPlanService.java:1082-1108` 永续 swap 不补 qtyStep；`RealExecutionAdmissionService.java:545-565/1267-1284` 按 `floor(baseQty/(ctVal*lotSz))` 算张数但**不回写** `orders.quantity`；`PaperService.java:619/764/983/1124` 保存原计划量；`PositionProtectionRegistrar.java:165` 写 `planned_quantity=entryOrder.getQuantity()`；Python `protection.py:1798-1832` `_persist_contract_progress` 只更新保护 `contracts`/`contract_value` 为实际持仓张数，不更新 `planned_quantity`。故如计划数量 0.0034、ctVal 0.001 → 3 张=0.003 时，导出器/错误夹具会失败。
- **要求**：
  1. **非 PROTECTION 订单**（有 intent 的 PLAN/MANUAL 等）：`quantity` 取 DB `orders.quantity`（要求 >0）；`contracts`/`contractValue` 仍取意图/保护来源并互校；允许 `quantity >= fills 基础量合计`（按 verifier 口径，FILLED 时校验 `filledContracts == fills sum`、`fills base <= quantity`、fill base == contracts×contractValue）；**不再要求** `quantity == contracts×contractValue`。若 `quantity < contracts×contractValue` 或成交基数量 > quantity 则 fail-closed（由校验/导出器拒绝）。
  2. **PROTECTION 订单**：保持 `quantity == contracts × contractValue` 强校验（保护模块按 base_quantity 写订单数量；如破坏 fail-closed）。
  3. **保护 `positionQuantity`**：以**实际** `position_protections.contracts × contract_value` 作为证据 `positionQuantity`（要求两者非空、contracts 正整数、contract_value>0、实际数量 >0），并校验其等于入场订单 fills 基础量合计；不得再使用 `planned_quantity` 作为 `positionQuantity`，也不得要求 `planned_quantity == contracts × contractValue`。如保留 `planned_quantity` 读取，仅可作登记计划量参考（例如要求实际基础量不高于计划量+容差时校验，否则不阻断真实正常数据；具体写在报告），缺失/异常不得静默补值。保护 `contracts`/`contract_value` 缺失或实际数量与入场成交基础量不符仍 fail-closed。
  4. `ac7_acceptance_check.py --verify` 既有规则已兼容：非保护订单只要求 `quantity>0`、FILLED 时 `fills base <= quantity`（`:1039` 仅保护订单要求 quantity==contracts×ctVal）；保护 `positionQuantity == contracts×ctVal` 与入场 fills base（`:1223-1224`）。除非确认必要，不修改 verifier；如修改须有测试并保持既有校验不弱化。
  5. 测试改造：`ac7_chain` 使用真实非整倍计划量（例如入场 `orders.quantity=0.0034`、意图 `contracts=3/contract_value=0.001`、保护 `planned_quantity=0.0034`、实际成交 3 张=0.003、保护 `contracts=3`）；断言导出 JSON 入场订单 `quantity="0.0034"`、`contracts="3"`、`filledContracts="3"`、`quantity` 与成交 base 不相等但 `--verify` 18/18 PASS；保护 `positionQuantity="0.003"`、`contracts="3"`、`baseQuantity`/腿 `baseQuantity="0.003"`，`closePath=PROTECTION_LEG` 等既有断言保留；增加反向用例：PROTECTION 订单 `quantity != contracts×ctVal` fail-closed；保护实际 `contracts×ctVal` 与入场 fills base 不一致 fail-closed。
  6. 同步更新 `docs/superpowers/specs/2026-12-22-ac7-acceptance-checklist.md` §4.4.1 的映射说明（非保护订单 quantity 为计划基础量可大于实际成交基础量；保护 positionQuantity 为实际 contracts×contractValue；说明 planned_quantity 与契约；`realized_pnl` 目前仅保护腿与 fills 核对、intent 累计核对 filled/fee/avg/feeCcy）。

## 五、R34-3 F-97（S2，阻断）停用检查加固、文档/报告更正与干净树证据

1. **停用检查加固**（`ac7_evidence_export.py`）：
   - `_fetch_rows` 为 `order_submit_intents` 增查 `submit_started_at`（V70 列）；`newSubmissionsAfterDisable` 按订单去重计入 `orders.created_at`、intent `created_at`/`last_submitted_at`/`submit_started_at` 中任一 > `disabledAt` 的记录（提交后/停用后实际开始外部 POST 也要计入；非 0 仍输出真实整数由 `--verify` FAIL）。
   - 若 DB 存在最近 `DISABLED` 日志，以该时间为权威 `disabledAt`；快照若同时提供 `disabledAt`，必须与 DB 日志一致（允许同一时刻秒级/微秒截断差 ≤1 秒），不一致 fail-closed（不得让操作者用更晚快照掩盖停用后新单）；无 DB 日志时保留快照回退并注明限制。保持 `trade_tasks.enabled=false` 校验。
   - 真实 PG 负向测试：意图/订单创建早于停用但 `submit_started_at` 晚于停用 → `newSubmissionsAfterDisable` 计数为 1，`--verify` FAIL；快照 `disabledAt` 晚于 DB DISABLED 日志 >1 秒 → 导出器 fail-closed；无 DB 日志的快照回退路径如有测试则明确边界。
2. **顺手清理（不阻断但同轮完成）**：
   - 删除 `test_r33_ac7_evidence_export.py:725` 的空断言（`"urllib" not in source.splitlines()[0]`），保留/改为有效静态导入断言（AST `analyze_network_imports` 等）；确保测试仍覆盖无网络导入。
   - 更正第 33 轮报告/文档口径并在第 34 轮报告列明（不改第 33 轮旧文档）：14 个 skips 实际为 11 个 `test_protection_cross_language` + 2 个 `test_strategy_runner_integration` + 1 个 `test_chart_smc_realdata`（不是“11+3 策略跑者”）；“不改名为 ac7-evidence.json”与临时 `tmp_path/ac7-evidence.json` 的措辞矛盾；spec `realized_pnl` 核对描述与实现一致。
   - `leg order_id NULL`（历史被拒/本地取消腿）当前 fail-closed 的边界保留并在文档列出已知限制/后续可选改进，不要求本轮实现（除非实现成本低且测试完备，不引入新风险）。
3. **干净树回归与证据**（S_new 独立 worktree；可复用第 33 轮 runner 模式，日志统一字段/HEAD=S_new/前后 porcelain 空/完整命令/起止时间）：
   - 新增/修改测试 `runtime/python/tests/test_r33_ac7_evidence_export.py`（可保留文件名或改名在报告说明）全部通过（应 ≥ 原 12 + 新增）；Python 单元目标 + 集成（真实 PG V1..V72 + 回环替身）+ 全量（第 33 轮基线：单元 225 passed/7 deselected、集成 103 passed/5 deselected、全量 1510 passed/14 skipped；新增测试后如实记录新总数）；`ac7_acceptance_check.py --rehearsal` 与未配置 `--preflight --expect-armed disarmed`（预期 EXIT=1）；如 Java 未改，明确列为未重跑项并说明（本轮不改 Java）；最后做零外网扫描（除扫描自身外全部日志）与连接采样，原始完整日志存 `iterations/034/evidence/`。
   - 报告 `iterations/034/implementation-report.md`：顶部 `PIR-Iteration: 34`、状态（COMPLETED/PARTIAL/BLOCKED）、执行者 B、派工提示词路径与来源（`iterations/033/review-report.md`）；Git 拉取前后 SHA、源码/报告提交 SHA、远端核对、工作区剩余改动；开工/结束时间（带时区）与有效工作分钟、预估 vs 实际偏差；修改文件；**R34-1 F-95、R34-2 F-96、R34-3 F-97 的 PASS/FAIL、修改位置、关闭条件、测试与关键断言行**；第 33 轮报告口径更正清单；未运行项与原因；限制/未验证项（真实 Testnet/Demo、真实凭据/网络、AC-7 仍 UNVERIFIED、整体 6/7）；后台任务与子代理台账（`COMPLETED` 时 `PIR-Inflight: []`）；「是否触及真实凭据/交易所/其它外网」逐项如实。**PIR-Checks** 逐条列 R34-1..R34-3 PASS/FAIL 及关键断言/命令；**PIR-Evidence** 逐项对应；不得用第 33 轮结果充数。
   - 时间预估（A 基线）：约 **45 分钟（30–80 分钟）** 有效工作。依据：F-95/F-96 导出器与测试夹具改造约 20–30；F-97 加固+负向测试约 10–15；文档/报告/干净树回归与零外网证据约 15–25。若开工复核需修正上界，写明依据；上界超过 A 上界 2 倍（160 分钟）先向用户说明并保存检查点。
   - 后台任务与子代理按 PIR 规则登记、对账，交接前全部回收/停止；等待评审时不得私自继续下一轮。

## 六、交接回复必须包含

拉取前/后 SHA、源码与报告提交 SHA、开工/结束时间与有效工作分钟；实际修改文件；每条 `R34-1..R34-3` 的 PASS/FAIL 与命令、原始日志路径、关键断言行；F-95/F-96/F-97 的修正与测试（真实 Java 形态夹具、非整倍计划量、submit_started_at/disabledAt 负向）；第 33 轮报告口径更正清单；未运行项与原因；已知限制/未验证项（真实 Testnet/Demo、真实凭据/网络、AC-7 仍 UNVERIFIED）；**是否触及真实凭据 / 真实交易所或测试网 / 其它外网三类分别如实回答**（含本轮零外网证据）；工作区剩余改动。只完成部分则 `PARTIAL`/`BLOCKED` 如实，不写 COMPLETED。
