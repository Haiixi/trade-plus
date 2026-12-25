# PIR 2026-12-13-001 第 32 轮返修提示词

Prompt status: READY
PIR-Iteration: 32
PIR-Required: ["R32-1", "R32-2", "R32-3"]
接收方：B（实施）
来源：A 对第 31 轮交付的独立评审 `iterations/031/review-report.md`（结论 **CHANGES_REQUESTED**，执行者评分 82/100，本轮 4/5：R31-1、R31-3、R31-4、R31-5 PASS，R31-2 FAIL；AC-1..AC-6 保持 PASS，AC-7 仍 UNVERIFIED，整体 6/7）。本文件是第 32 轮**缺陷返修**派工，不扩大范围、不重开新能力。

## 一、任务与不可变约束

- 任务 `2026-12-13-001-crypto-trade-lifecycle`，批次 `pir/2026-12-13-001-crypto-trade-lifecycle/`，第 32 轮。基线：A 第 31 轮评审文档提交（`git pull --ff-only` 后 `git log -1` 即本评审提交；其父提交为第 31 轮交付报告 `a3b60ba7aa66ae4dcca8929516f5ae56bcc4abcf`）。分支 `features/261213-trend-smc-full-chain`。被审源码 `902a3a3ac8139ce4d9d3f049d74fee7d073e8789`（S）已在本基线历史中，直接在其上返修。
- 只允许在现有分支推进；允许路径以 `state.yaml` 为准：`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`（`apps/web/` 可改但本轮不要求）。禁止改 A 的历史评审/实施报告（`iterations/030/`、`iterations/031/` 下已有文档不可改）、禁止改 `history`、禁止改 `plan.md` 已裁决结论。本轮无需数据库变更；如确需，在 V72 之后追加新迁移（V73+），不要改已合入的 V71/V72。保留轮次前既有未跟踪文件 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`，不触碰不提交。
- **禁止**使用或回显真实 Deepcoin 凭据，禁止真实下单、访问真实交易所/测试网、读取真实资金。**测试与回归期间必须零外网访问**（沿用既有回环替身、测试外发关闭与日志/连接扫描）；不得把未运行检查写成 PASS。
- 验证只用隔离 PostgreSQL（既有 Testcontainers / 本地 docker PG 方式）、测试凭据与本地回环 HTTP 替身。真实执行开关与保护开关默认关闭；不解锁真实使用；不把 AC-7 或其子项标 PASS（AC 状态由 A 评）。
- D3「仅本交易」约束不放宽；既有 `ExecutionBucketGate` 锁序（账户→桶→业务行）与账本 Decimal 口径不变；不调用交易所设置杠杆/保证金模式/持仓模式/划转等写接口。
- 不得降低标准、不得把 B 自述当 A 独立证据。既有通过断言不得删除/弱化；确需调整时说明是新契约/新时序所必需并保留原测试意图（本轮 `test_attach_missing_legs_spec_unavailable_skips_concurrent_rearm` 的调整须在报告列明）。修正第 31 轮已固化的错误契约/断言须在报告列明。
- 本机资源约束：4 vCPU / 16GB，同一时刻最多运行 1 个重型命令（`mvn test` / `mvn verify` / 调用 Maven 的脚本 / `/opt/chrome-testing/chrome-wrapper.sh` / esbuild、vite、npm build）；不要用 `MAVEN_OPTS` 或 `-DargLine` 调高堆上限。
- 本轮**明确不做**：新的保护能力扩张、Web 保护面板、真实 Testnet/Demo 的 AC-7 执行（依赖用户准备环境与另行授权）。只修 §三 F-94 回归、§四报告口径与 §五证据/报告。

## 二、接手条件与交付步骤

1. **先拉取再动手**：`git pull --ff-only` 取到 A 的第 31 轮评审提交，记录拉取前后 SHA；读 `state.yaml`、本提示词、`iterations/031/review-report.md`（§四 F-94、§五报告更正项及行号）、`iterations/031/implementation-report.md`、`iterations/031/repair-prompt.md`（R31-1..R31-5 原始要求），再读涉及源码与测试。拉取失败或分叉按规则记 `BLOCKED`，不得绕过。
2. 开工前把 `state.yaml` 更新为 `phase: ITERATING` / `status: ITERATING` / `iteration: 32`，`workspace.current_revision` 保持被审源码 `902a3a3ac8139ce4d9d3f049d74fee7d073e8789`，写本轮 `next_action`；只改 B 负责的进度字段，不动 A 的约束/历史/AC。
3. 按 §三～§五返修；§六为交接回复必须包含。
4. 全部完成后**先提交并推送本轮源码/测试/文档**，得到源码提交 SHA（S_new）；再在**该提交的干净工作树**（`git status --porcelain` 为空）上重跑 §五要求的回归并保存原始日志（日志头必须记录 `git rev-parse HEAD`、预期 S_new、工作树位置、运行前后的 `git status --porcelain`、实际完整命令、起止时间；确非测试日志的须列为明确例外并逐份说明）；随后写 `iterations/032/implementation-report.md`（`COMPLETED` 或如实 `PARTIAL`/`BLOCKED`），更新 `state.yaml`：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 32`、`artifacts.repair_prompt: iterations/032/repair-prompt.md`、`artifacts.implementation_report: iterations/032/implementation-report.md`、`artifacts.review_report: iterations/031/review-report.md`、`workspace.current_revision`: S_new、`current_dirty_files` 如实清空、`next_action` 指向 A 独立复核；**不要**自行往 `history` 加条目；提交并推送报告、证据、state。回复 A「执行完成，等待评审」（或如实 PARTIAL/BLOCKED），不要自动开始下一轮。

## 三、R32-1 F-94（S2，阻断）同周期 `ATTACHING` 合法升级与并发 REARM 周期令牌

- **位置/事实**（以 S=`902a3a3` 为准）：
  - `runtime/python/tradepulse_runtime/execution_engine/protection.py:190-200` 的 `_MANUAL_REVIEW_SOURCE_STATUSES` 全局排除 `ATTACHING`；`:1612-1625` 锁内发现 `fresh_status` 不在白名单即写 `manual_review_skipped_state_changed` 并返回 False。
  - `_process_protection:6543-6556` 之后在 `:6660-6673` 将 `PENDING` 转为 `ATTACHING`；`:6763-6773` 在 `status == "ATTACHING"` 时调用 `_attach_missing_legs`；`_attach_missing_legs:3838-3856` 读取保护后以 `observed_status=protection["status"]`（为 `ATTACHING`）调用 `_set_manual_review(error="INSTRUMENT_SPEC_UNAVAILABLE")`，被白名单拒绝。
  - 设计契约：`docs/superpowers/specs/2026-12-22-position-protection-design.md:376` 要求「`tickSz` 缺失 → `INSTRUMENT_SPEC_UNAVAILABLE` 转 `MANUAL_REVIEW`」；`:414` 要求 resize 撤单 `CANCEL_UNKNOWN` → `MANUAL_REVIEW(RESIZE_CANCEL_UNKNOWN)`。
  - 同源被阻断的正常路径还包括：`_maybe_resize:4060-4135`（`ATTACHING` 为允许状态，`:4124-4132` `RESIZE_CANCEL_UNKNOWN`）；`_process_protection:6630-6650` 规格/张数校验 `invalid_reason`（`ATTACHING` 重扫时）；`_handle_zero_position:6255-6275` 的 `LEGS_UNRESOLVED_ON_ZERO`（`ATTACHING` + 零持仓残留活动腿）；`_book_collected_fills:4262-4302` 的 `_escalate_fill`（`:4273`，`ATTACHING` 期间触发成交/超卖/入账冲突）。
  - 现有测试缺口：唯一覆盖 `INSTRUMENT_SPEC_UNAVAILABLE` 的是 `test_protection_integration.py:6096-6159`，断言「保持 `ATTACHING`」；既有超卖/零持仓未决腿用例从 `ATTACHED` 开始（`:2790`、`:3047`）。第 31 轮 fail-first 8 条也全部基于旧测试，因此未发现该回归。
  - 第 31 轮派工 R31-2 写有「至少 `ATTACHING` 不可被覆盖」，本评审已明确其含义是「当前周期 `ATTACHING` 不得被**旧快照／并发 REARM 前已开始的旧扫描**覆盖」，不是禁止当前周期正常失败升级。
- **要求**：
  1. 用**周期/版本令牌**区分旧扫描与当前周期，不能简单把 `ATTACHING` 无条件加入静态白名单（那样会恢复 F-84 并发覆盖缺陷）。可复用现有 `_current_cycle_rearm_floor_id`（`protection.py:5464-5478`，最近一条 `action='REARM' AND status='APPLIED'` 动作 id）或等效机制；不要把会被本轮自身更新改变的 `updated_at` 当令牌。
  2. 在 `_process_protection` 接管保护后、任何业务写之前捕获当前周期令牌，并沿调用链传给 `_set_manual_review`/相关 helper。锁内规则至少满足：
     - `observed_status is None` 仍 fail-closed（写 skipped 事件、返回 False）；
     - `fresh_status in (CLOSED, VOIDED)` 仍仅显式重开（`allow_reopen_from_closed` 且 `observed_status == fresh_status`）；
     - `fresh_status == "ATTACHING"` 时，仅当 `observed_status == "ATTACHING"` 且调用方令牌等于锁内当前周期令牌（且本条路径确认是合法失败升级）才允许转为 `MANUAL_REVIEW`；旧令牌、缺失令牌或状态不一致一律写 `manual_review_skipped_state_changed` 并返回 False；
     - 其他合法源状态（PENDING/ATTACHED/TRIGGERED/RETRY_WAIT/RETRY_EXHAUSTED/ALERT_ONLY/FALLBACK_CLOSE/MANUAL_REVIEW）保持既有白名单与状态一致性守卫；若提供令牌也校验一致。
  3. 恢复所有正常同周期 `ATTACHING` 失败路径的 `MANUAL_REVIEW` 升级与正确 `last_error`/事件/告警，至少覆盖 `INSTRUMENT_SPEC_UNAVAILABLE`、`CLIENT_ORDER_ID_INVALID`、`RESIZE_CANCEL_UNKNOWN`、`invalid_reason`（`QTY_NOT_INTEGRAL`/`POSITION_DIRECTION_MISMATCH`/`CONTRACT_VALUE_UNAVAILABLE`）、`LEGS_UNRESOLVED_ON_ZERO`、`ATTACHING` 期间触发成交的 `OVERSELL_DETECTED` 等实际可达路径。逐路径核对是否受阻塞并给出结论。
  4. 真实 PG 测试：
     - **正向用例 1**：正常 `PENDING→ATTACHING` 扫描中 `tickSz` 缺失（如替身规格返回空 `tick_sz`）→ 保护转 `MANUAL_REVIEW`、`last_error=INSTRUMENT_SPEC_UNAVAILABLE`、事件正确（含 naked 字段/告警按现有契约断言）；该用例在 S=`902a3a3` 上必须失败（现状保持 `ATTACHING`），新代码通过。
     - **正向用例 2**：至少再覆盖一条同周期 `ATTACHING` 合法升级（`RESIZE_CANCEL_UNKNOWN`，或 `ATTACHING` 期间 oversell/`LEGS_UNRESOLVED_ON_ZERO` 之一），防止只修单一调用点。
     - **并发守卫用例**：保留 `test_set_manual_review_state_guard_skips_concurrent_rearm`、`test_set_manual_review_without_observed_status_fails_closed`、`test_cancel_oversized_unknown_skips_concurrent_rearm_during_http_window`（必要时按新签名调整并保留原断言意图）；重做 `test_attach_missing_legs_spec_unavailable_skips_concurrent_rearm`，以「REARM 前已开始的旧扫描/旧周期令牌」构造，断言旧扫描写回被跳过、`ATTACHING` 保持、skipped 事件存在；不得把 REARM 后新周期正常 attach 失败当作应跳过，也不得靠新签名 `TypeError` 冒充基线失败。若签名变化导致既有断言调整，逐条在报告列明原意图与新契约。
     - 既有通过断言不得删除/弱化；新增/调整测试行号与关键断言写入报告。

## 四、R32-2 第 31 轮报告口径更正（不改历史文档）

- `iterations/031/implementation-report.md` 为历史文档，**不得修改**；第 32 轮 `implementation-report.md` 须设「第 31 轮报告口径更正」清单（或等价段落），并保证本轮报告自身不再重复错误。A 在评审 §五 列出的更正项：
  1. 逐文件 diff：实际 `git diff --numstat 6832d36 902a3a3` = `protection.py +181/−52`、`test_protection_integration.py +419/−5`、`test_protection_cross_language.py +194/−10`、`ProtectionCrossLanguageContractTest.java +83/−0`（总计 +877/−67 正确）；不是 +200/−33、+305/−19、+195/−9、+83。
  2. `_set_manual_review` 调用表达式实际 **11 处**（`3327, 3848, 3905, 4124, 4211, 4273, 5727, 5794, 5815, 6265, 6643`；`:1544` 是定义），不是 13 处。
  3. 先失败 `cancel_oversized_unknown` 状态断言在 `:6233`（`:6241` 是 `detail = skipped[0]["detail"]`）；attach skipped 事件 `detail` 断言在 `:6156-6159`（`:6155` 是 `len(skipped)==1`）。
  4. F-79 的 `_check_unknown_timeout` 位置在 `:2334-2414`（不是 `:2303-2344`）；语义描述本身正确。
  5. 先失败连接采样：`samples: 25`，归属本次运行的观测 `loopback=19`（其余采样无归属 socket）、`EXTERNAL=0`；不得写成「25 次采样，全部 loopback」。
  6. `99-zero-external-network` 日志只含零外网/字段/扫描统计，不含 Java/Python 测试计数；不能称「本报告所有计数与 99 统计一致」。计数应从各测试日志核对。
  7. `r31-clean-98-final.txt` 的 `started/finished` 均为 `19:40:15`（不是 19:40:16）；工作结束 19:45:00 与报告提交 19:45:25 区分清楚。
  8. 第 31 轮报告 §三 的 `_process_protection` 终态分派实际在 `:6543-6551`，零持仓判断 `:6552-6556`；本轮报告引用新源码行号须按 S_new 实时核对。
- 若第 31 轮文件中的其他数字/行号也有误，B 可一并列出更正，但不得修改 `iterations/031/` 下文件。

## 五、R32-3 干净树回归、先失败证据与报告

- **强制顺序**：(a) 提交本轮全部源码/测试/文档并推送 → 得到源码提交 SHA S_new；(b) `git status --porcelain` 为空后，在 S_new 的独立干净 worktree 运行全部回归；(c) 每份日志头记录实际 `git rev-parse HEAD`（必须=S_new）、预期 S_new、运行前后 `git status --porcelain`（必须为空）、实际完整命令、起止时间（日志时间戳必须晚于 S_new 提交时间）；(d) 提交报告、证据、state 并推送。
- **回归范围**：Java 保护定向（跨语言类至少 11/0/0/0 与既有保护定向）+ Java 全量（第 31 轮基线 1615/0/0/0）；Python 新增/改单测 + 集成（`test_protection_integration.py`，第 31 轮基线 94 passed）+ 全量（第 31 轮基线 1496 passed/14 skipped）；若未改迁移/角色脚本，可明确列为未重跑项并说明沿用第 31 轮证据（若改则重跑 pg-migrate 与权限验证）；Web 未改则明确未重跑。全部原始完整日志存 `iterations/032/evidence/`（文件名、测试类、总数、失败数、时间与报告一致；不能只存截断摘要）。**回归期间验证零外网请求**（日志扫描 + 连接采样；最后扫描除自身外全部日志并在日志内声明唯一例外）。同一时刻只运行一个重型命令，Maven 堆上限沿用仓库配置。
- **先失败证据**：基线为送审源码 **S=`902a3a3`（当前 HEAD 生产代码）+ 新测试文件**，在独立分离 worktree 中覆盖 S 的新测试文件并记录 SHA-256、生产代码 proof 为空；新增正向 `ATTACHING` 升级用例必须在 S 上以**行为断言**失败（如停留 `ATTACHING`），新代码通过；并发守卫用例应通过（证明不会重开 F-84 覆盖）。如保留对 BASE `6832d36` 的额外并发覆盖验证（非必须，若签名不兼容导致 TypeError 则不得冒充行为失败），在报告说明。先失败日志也须统一字段与最后零外网扫描。
- **报告** `iterations/032/implementation-report.md`：顶部 `PIR-Iteration: 32`、状态（COMPLETED/PARTIAL/BLOCKED）、执行者 B、派工提示词路径与来源（`iterations/031/review-report.md`）；Git 拉取前/后 SHA、源码/报告提交 SHA、远端引用核对、工作区剩余改动；开工/结束时间（带时区）与有效工作分钟、预估 vs 实际偏差；修改文件；**R32-1 F-94 的关闭/未关闭状态、修改位置、周期令牌设计、逐路径核对结论、新增/调整测试与关键断言行号（失败→通过）**；第 31 轮报告口径更正清单；未运行项与原因；限制/未验证项（真实触发单、真实测试网、跨语言环境）；后台任务与子代理台账（交接时不得有运行中；`COMPLETED` 时 `PIR-Inflight: []`）；「是否触及真实凭据/交易所/其它外网」逐项如实。
- **PIR-Checks** 逐条列 `R32-1`..`R32-3` 的 PASS/FAIL 及关键断言、实际命令；**PIR-Evidence** 逐项对应；不得用第 31 轮结果充数。
- **时间预估（A 基线）**：约 **60 分钟（35–100 分钟）** 有效工作。依据：F-94 令牌设计、代码修复与 2 条正向+并发测试改造约 25–35；报告口径更正约 5–10；干净树回归（Java 全量约 10 + 定向约 5 + Python 集成/全量约 10）与先失败/报告约 15–25。若开工复核需修正上界，写明依据；上界超过 A 上界 2 倍（200 分钟）先向用户说明并保存检查点。
- **后台任务与子代理**：按 PIR 规则登记、对账、交接前全部回收或停止（会写文件的不得留运行中）；`COMPLETED` 送审前 `PIR-Inflight` 为空。等待评审/恢复时不得私自继续下一轮。

## 六、交接回复必须包含

拉取前/后 SHA、源码与报告提交 SHA、开工/结束时间与有效工作分钟；实际修改文件（按目录/文件列出）；每条 `R32-1..R32-3` 的 PASS/FAIL 与命令、原始日志路径、关键断言行/最坏值；R32-1 F-94 的周期令牌实现与逐路径核对；第 31 轮报告口径更正清单；新增与调整测试清单；所有未运行项与原因；已知限制、未验证项（真实触发单/真实交易网/跨语言测试环境）；**是否触及真实凭据 / 真实交易所或测试网 / 其它外网三类分别如实回答**（含本轮零外网证据）；工作区剩余改动。只完成部分则 `PARTIAL`/`BLOCKED` 如实，不写 COMPLETED。
