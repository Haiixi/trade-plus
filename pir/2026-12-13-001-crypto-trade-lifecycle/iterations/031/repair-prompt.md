# PIR 2026-12-13-001 第 31 轮返修提示词

Prompt status: READY
PIR-Iteration: 31
PIR-Required: ["R31-1", "R31-2", "R31-3", "R31-4", "R31-5"]
接收方：B（实施）
来源：A 对第 30 轮交付的独立评审 `iterations/030/review-report.md`（结论 **CHANGES_REQUESTED**，执行者评分 78/100，本轮 4/8：R30-3、R30-4、R30-7、R30-8 PASS，R30-1、R30-2、R30-5、R30-6 FAIL；AC-1..AC-6 保持 PASS，AC-7 仍 UNVERIFIED，整体 6/7）。本文件是第 31 轮**缺陷返修**派工，不扩大范围、不重开新能力。

## 一、任务与不可变约束

- 任务 `2026-12-13-001-crypto-trade-lifecycle`，批次 `pir/2026-12-13-001-crypto-trade-lifecycle/`，第 31 轮。基线：A 第 30 轮评审文档提交（`git pull --ff-only` 后 `git log -1` 即本评审提交；其父提交为第 30 轮交付报告 `08a0343abfb1ef8c06c376e8c0df36a960e4676c`）。分支 `features/261213-trend-smc-full-chain`。被审源码 `12fee0db24b1a310d308921e87c76edaffe6280a` 已在本基线历史中，直接在其上返修。
- 只允许在现有分支推进；允许路径以 `state.yaml` 为准：`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`（`apps/web/` 可改但本轮不要求）。禁止改 A 的历史评审/实施报告（`iterations/030/` 下已有文档不可改）、禁止改 `history`、禁止改 `plan.md` 已裁决结论。本轮无需数据库变更；如确需，在 V72 之后追加新迁移（V73+），不要改已合入的 V71/V72。
- **禁止**使用或回显真实 Deepcoin 凭据，禁止真实下单、访问真实交易所/测试网、读取真实资金。**测试与回归期间必须零外网访问**（沿用第 30 轮的外发总开关、回环替身与日志/连接扫描）；不得把未运行检查写成 PASS。
- 验证只用隔离 PostgreSQL（既有 Testcontainers / 本地 docker PG 方式）、测试凭据与本地回环 HTTP 替身。真实执行开关与保护开关默认关闭；不解锁真实使用；不把 AC-7 或其子项标 PASS（AC 状态由 A 评）。
- D3「仅本交易」约束不放宽；既有 `ExecutionBucketGate` 锁序（账户→桶→业务行）与账本 Decimal 口径不变；不调用交易所设置杠杆/保证金模式/持仓模式/划转等写接口。
- 不得降低标准、不得把 B 自述当 A 独立证据。既有通过断言不得删除/弱化；确需调整时说明是新契约/新时序所必需并保留原测试意图。修正第 30 轮已固化的错误断言（F-84 测试 `test_protection_integration.py:5814-5823` 等）须在报告列明。
- 本轮**明确不做**：新的保护能力扩张、Web 保护面板、真实 Testnet/Demo 的 AC-7 执行（依赖用户准备环境与另行授权）。只修 §三～§七 的 S1/S2 与证据口径问题。

## 二、接手条件与交付步骤

1. **先拉取再动手**：`git pull --ff-only` 取到 A 的第 30 轮评审提交，记录拉取前后 SHA；读 `state.yaml`、本提示词、`iterations/030/review-report.md`（§四 F-93/F-84/F-86/F-91 及行号）、`iterations/030/implementation-report.md`、`iterations/030/repair-prompt.md`（R30-1..R30-8 原始要求），再读涉及源码。拉取失败或分叉按规则记 `BLOCKED`，不得绕过。
2. 开工前把 `state.yaml` 更新为 `phase: ITERATING` / `status: ITERATING` / `iteration: 31`，`workspace.current_revision` 保持被审源码 `12fee0db24b1a310d308921e87c76edaffe6280a`，写本轮 `next_action`；只改 B 负责的进度字段，不动 A 的约束/历史/AC。
3. 按 §三～§七返修；§八为交接回复必须包含。
4. 全部完成后**先提交并推送本轮源码/测试/文档**，得到源码提交 SHA（S）；再在**该提交的干净工作树**（`git status --porcelain` 为空）上重跑 §七 要求的回归并保存原始日志（日志头必须记录 `git rev-parse HEAD`、预期 S、工作树位置、运行前后的 `git status --porcelain`、实际完整命令、起止时间；确非测试日志的须列为明确例外并逐份说明）；随后写 `iterations/031/implementation-report.md`（`COMPLETED` 或如实 `PARTIAL`/`BLOCKED`），更新 `state.yaml`：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 31`、`artifacts.repair_prompt: iterations/031/repair-prompt.md`、`artifacts.implementation_report: iterations/031/implementation-report.md`、`artifacts.review_report: iterations/030/review-report.md`、`workspace.current_revision`: 本轮源码提交 SHA、`current_dirty_files` 如实清空、`next_action` 指向 A 独立复核；**不要**自行往 `history` 加条目；提交并推送报告、证据、state。回复 A「执行完成，等待评审」（或如实 PARTIAL/BLOCKED），不要自动开始下一轮。

## 三、R31-1 F-93/F-69（S1）终态零持仓旁路

- **位置**：`runtime/python/tradepulse_runtime/execution_engine/protection.py` 的 `_process_protection:6408-6418`（`pos_qty <= 0` 先调 `_handle_zero_position`，到 `:6419-6427` 才分派 `CLOSED/VOIDED` 的 `_handle_terminal_protection`）、`_handle_zero_position:6086-6118`（撤 PENDING/OPEN 腿后 `if status in ("CLOSED","VOIDED"): return`，跳过 blockers/告警/人工升级）、`_book_collected_fills:4268-4287`（超卖时 `_set_manual_review(..., observed_status=protection["status"])`）、`_set_manual_review:1560-1581`（CLOSED/VOIDED 非显式重开一律只写 `manual_review_skipped_state_changed` 并返回 False）、`_list_scan_protections:6717-6734`（会选入 CLOSED/VOIDED 但仍有活腿/正持仓的行）。
- **缺陷**：
  1. `CLOSED`/`VOIDED` + 零持仓 + `OPEN` 活腿：下一轮扫描进入 `_handle_zero_position`，直接 `_cancel_leg(reason="POSITION_ZERO")` 后因 `status in (CLOSED,VOIDED)` 返回；不重开 MANUAL_REVIEW、不发 naked_alert、无升级事件——即 F-69 原文禁止的「历史 CLOSED 分支静默清理」。
  2. `CLOSED` + 零持仓 + 止损腿 `TRIGGERED` 且交易所有成交：`_book_collected_fills` 因剩余持仓 0 命中超卖，调 `_set_manual_review(observed_status="CLOSED")` 被拒（只写 skipped 事件、不重开），随后 `_handle_zero_position` 在 `6117` 行提前返回；结果 `fills_booked=0`、腿保持 `TRIGGERED`、保护保持 `CLOSED`、`last_error` 为空，无 `oversell_detected`/`naked_alert`。`VOIDED` 同路径。
- **要求**：
  - 对 `CLOSED/VOIDED` 保护（包括零持仓）在进入零持仓处理前统一走 `_handle_terminal_protection`（或在 `_handle_zero_position` 内按终态分派），不得在 `6117` 行无条件 return；`_handle_terminal_protection`/`_book_collected_fills` 对 CLOSED 行发现未决腿或有成交/超卖时走显式重开 `MANUAL_REVIEW`（`allow_reopen_from_closed=True`）并写事件/告警；不得静默撤销 OPEN/PENDING 活腿；有成交时须按 `_book_collected_fills` 入账或超卖升级。
  - 补真实 PG 测试：`CLOSED` 与 `VOIDED` × 零持仓 ×（`OPEN` 活腿 / `TRIGGERED` 成交/超卖）四条，断言不静默撤腿、不吞成交/超卖、状态/事件/告警正确（重开 `MANUAL_REVIEW`、如 `oversell_detected`/`naked_alert` 或等价事件、`last_error` 非空、成交入账计数符合预期）。
  - 保留既有 `_handle_terminal_protection` 相关测试意图，不删除/弱化既有通过断言。

## 四、R31-2 F-84（S2）`_set_manual_review` 并发 REARM 守卫

- **位置**：`protection.py:1552-1559`（`observed_status is None` 时函数自行 `_load_protection` 取当前状态作为比较基准）、`:3796-3803`（`_attach_missing_legs` 的 `INSTRUMENT_SPEC_UNAVAILABLE` 调用未传 `observed_status`）、`:4155-4171`（`_cancel_oversized_legs_in_review` 的 `OVERSIZED_CANCEL_UNKNOWN` 调用未传 `observed_status`，其前 `_cancel_leg` 含撤单 HTTP 窗口）；锁内仅比较 `fresh_status != observed_status` 与 CLOSED/VOIDED，无合法源状态白名单。
- **缺陷**：若并发 REARM 在函数自读前已把状态置为 `ATTACHING`，`observed_status=None` 自读得到 `ATTACHING`，锁内 fresh 仍 `ATTACHING`，守卫不触发并直接写 `MANUAL_REVIEW`，覆盖并发 REARM 的新周期。现有 `test_protection_integration.py:5703-5828` 只覆盖显式传 `observed_status`，且 `:5814-5823` 还断言 `ATTACHING` 可被覆盖。
- **要求**：所有 `_set_manual_review` 调用点显式传入调用方开头快照（或周期/版本令牌）；函数对未传 `observed_status` 的调用 fail-closed 或禁止覆盖 `ATTACHING` 等源状态；锁内增加合法源状态白名单（至少 `ATTACHING` 不可被覆盖，`CLOSED/VOIDED` 仅显式重开）；为 `3796`/`4155` 两处补双连接并发 REARM 测试（旧快照写回被跳过并写 skipped 事件，`ATTACHING` 保持），覆盖撤单 HTTP 窗口；修正固化缺陷的断言 `:5814-5823` 并在报告列明。

## 五、R31-3 F-86（S2）跨语言 local-positive `NO_POSITION`

- **位置**：`runtime/python/tests/test_protection_cross_language.py:1364-1420` 与 `tradepulse-bootstrap/src/test/java/com/tradepulse/protection/ProtectionCrossLanguageContractTest.java:784-823`。场景 9 用 `_set_pre_protection_action_hook(close_before_dispatch)`（`:1373-1392`）在转发内部保护动作 HTTP 之前，经真实 REST `_create_rest_close` + `_submit_and_fill` 把本地仓从 0.01 归零；随后 Python 在 `_dispatch_fallback_action`（`protection.py:5077-5135`）收到 `NO_POSITION` 后读取本地持仓得到 0，断言 `localPosition == "0"`（`:1417`）、保护 `CLOSED`。
- **缺陷**：`local_pos > 0` 的 `MANUAL_REVIEW/POSITION_VIEW_MISMATCH` 分支在跨语言真实接缝上未被覆盖，仍只由 `test_protection_integration.py:3446-3499` 的假 `stack.admission.protection_actions_response` 单测覆盖。
- **要求**：补一条走真实 Java 端点（或等价真实接缝）且 Python 响应处理时本地仓 >0 的用例（例如在真实 HTTP 响应返回后、`_dispatch_fallback_action` 读取本地持仓前注入本地正仓，制造视图分歧），断言动作 `REJECTED/NO_POSITION`、未记 APPLIED、无 `fallback_filled`、`MANUAL_REVIEW`/`POSITION_VIEW_MISMATCH`；如确认单库无法确定性制造，需提供等效实现并明确披露限制，不得以本地仓已归零的场景冒充。既有场景 4/9 断言不得删除/弱化。

## 六、R31-4 F-91（S2）证据头、零外网覆盖与报告口径

- **事实**：`r30-clean-00-worktree.txt:5` 仅一行 `# git status --porcelain: []`（无运行前后区分、无完整命令）；`r30-clean-99-final.txt:5` 同样仅一行且无 `# cmd:`；`r30-clean-connections-observed.txt:1-10` 无 `git rev-parse HEAD`、无 porcelain 记录；`r30-clean-executor-role-2.txt` 生成于 13:40:37–13:40:50，晚于 `r30-clean-zero-external-network.txt` 的 13:37:55–13:37:56 扫描（该扫描明确排除 99-final 与自身、仅覆盖 14/17 份），故后补日志未被零外网扫描覆盖；`implementation-report.md:48,183,208,60` 仍称「每份 r30-clean 日志统一记录 HEAD/前后 porcelain/完整命令且全部被零外网校验覆盖」；报告 §十 表格只有 F-66..F-91 共 26 行、缺 F-92 状态行，开头「27 项全部关闭」与自身表格不符。
- **要求**：给 00/99/connections/executor-role-2 补齐统一字段（HEAD/预期 S/worktree/前后 porcelain/完整命令/起止时间）或在报告明确列为非测试日志例外并逐份说明；将 executor-role-2 纳入零外网扫描或在报告 §1.3/§八限定扫描范围；修正报告中「每份统一」「全部覆盖」「27 项全部关闭」等不实表述；§十 补齐 F-92 状态行并让表格与正文一致；修正 F-79 的表述（首次升级写入 `last_error=LEG_UNKNOWN_TIMEOUT`，原值保存到事件 `previousError`；重复扫描不再覆盖 `last_error`，详见评审报告 §五）。

## 七、R31-5 干净树回归、证据与报告

- **强制顺序**：(a) 提交本轮全部源码/测试/文档并推送 → 得到源码提交 SHA S；(b) `git status --porcelain` 为空后，在 S 的独立干净 worktree 运行全部回归；(c) 每份日志头记录实际 `git rev-parse HEAD`（必须=S）、运行前后 `git status --porcelain`（必须为空）、实际完整命令、时间（日志时间戳必须晚于 S 的提交时间）；(d) 提交报告、证据、state 并推送。
- **回归范围**：Java 保护定向 + Java 全量（第 30 轮基线 1614/0/0/0）；Python 新增/改单测 + 集成 + 全量（第 30 轮基线 1489 passed/13 skipped）；若改迁移/角色脚本，重跑 pg-migrate 与权限验证；Web 未改则明确未重跑。全部原始完整日志存 `iterations/031/evidence/`（文件名、测试类、总数、失败数、时间与报告一致；不能只存截断摘要）。**回归期间验证零外网请求**（日志扫描 + 按既有方式连接采样）。
- **报告** `iterations/031/implementation-report.md`：顶部 `PIR-Iteration: 31`、状态（COMPLETED/PARTIAL/BLOCKED）、执行者 B、派工提示词路径与来源（`iterations/030/review-report.md`）；Git 拉取前/后 SHA、源码/报告提交 SHA、远端引用核对、工作区剩余改动；开工/结束时间（带时区）与有效工作分钟、预估 vs 实际偏差；修改文件；**逐条 F-93/F-84/F-86/F-91 的关闭/未关闭状态、修改位置、新增测试与关键断言行号（失败→通过）**；未运行项与原因；限制/未验证项（真实触发单、真实测试网、跨语言环境）；后台任务与子代理台账（交接时不得有运行中；`COMPLETED` 时 `PIR-Inflight: []`）；「是否触及真实凭据/交易所/其它外网」逐项如实。
- **PIR-Checks** 逐条列 `R31-1`..`R31-5` 的 PASS/FAIL 及最坏值/关键断言、实际命令；**PIR-Evidence** 逐项对应；不得用第 30 轮结果充数。
- **时间预估（A 基线）**：约 **100 分钟（60–150 分钟）** 有效工作。依据：F-93 状态机收口与四条真实 PG 测试约 25–45；F-84 守卫与双连接测试约 15–25；F-86 真实接缝用例约 15–25；F-91 证据头/报告口径修正约 10–20；干净树全量回归（Java 全量约 10 分钟 + 定向约 5 + Python 全量约 7）与报告约 20–30。若开工复核需修正上界，写明依据；上界超过 A 上界 2 倍（300 分钟）先向用户说明并保存检查点。
- **后台任务与子代理**：按 PIR 规则登记、对账、交接前全部回收或停止（会写文件的不得留运行中）；`COMPLETED` 送审前 `PIR-Inflight` 为空。等待评审/恢复时不得私自继续下一轮。

## 八、交接回复必须包含

拉取前/后 SHA、源码与报告提交 SHA、开工/结束时间与有效工作分钟；实际修改文件（按目录/文件列出）；每条 `R31-1..R31-5` 的 PASS/FAIL 与命令、原始日志路径、关键断言行/最坏值；逐条 F-93/F-84/F-86/F-91 关闭情况；新增与改动测试清单；所有未运行项与原因；已知限制、未验证项（真实触发单/真实交易网/跨语言测试环境）；**是否触及真实凭据 / 真实交易所或测试网 / 其它外网三类分别如实回答**（含本轮零外网证据）；工作区剩余改动。只完成部分则 `PARTIAL`/`BLOCKED` 如实，不写 COMPLETED。
