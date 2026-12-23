# PIR 2026-12-13-001 第 30 轮独立评审报告

- 结论：**CHANGES_REQUESTED**（返回返修）
- 评审：A（独立评审）；日期：2026-12-23（Asia/Shanghai）；PIR 版本：2.3.0
- 送审实施报告：`iterations/030/implementation-report.md`（B，`COMPLETED`，报告提交 `08a0343abfb1ef8c06c376e8c0df36a960e4676c`）
- 送审源码：`12fee0db24b1a310d308921e87c76edaffe6280a`（父提交 `67e234561f5650233daecae0e2ac429cfce75943`）
- 送审源码范围：`67e2345..12fee0d` **39 files changed, +7000 / −376**（全部在 `allowed_paths` 内；无 `pir/` 进入源码提交）
- 评审前状态：`phase: REVIEWING` / `status: REVIEWING`（上一轮 `ITERATING / CHANGES_REQUESTED`，`iteration: 30`）
- 本轮终态：`phase: ITERATING` / `status: CHANGES_REQUESTED`，整体 **6/7**（P1 2/3：AC-5、AC-6 PASS，AC-7 UNVERIFIED）

## 结论

- **CHANGES_REQUESTED**：第 30 轮对本轮 27 项旧发现的修复面明显扩大（F-66/F-67/F-68/F-70/F-71/F-73..F-75/F-77/F-78/F-80..F-83/F-85/F-87..F-90/F-92 等核心关闭，F-72 零外网修复真实且历史披露如实），但仍有 **1 项 S1 阻断（F-93/F-69 残余）** 与 **3 项 S2（F-84、F-86、F-91）未关闭**，本轮不能通过。
- `PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"PASS","AC-5":"PASS","AC-6":"PASS","AC-7":"UNVERIFIED"}`（AC-1..AC-6 沿用第 27 轮通过；本轮未重新验收 P0/P1 全量，仅复核本轮交付与 P1 保护能力前置）
- `PIR-Inflight: []`
- 整体进度：AC-1..AC-6 通过，AC-7 仍 `UNVERIFIED`（6/7）；P1 仍 2/3。**本轮不解锁真实交易，AC-5、AC-6 通过不等于可上线。**
- 本轮必达项（R30-1..R30-8）：**4 项 PASS（R30-3、R30-4、R30-7、R30-8）、4 项 FAIL（R30-1、R30-2、R30-5、R30-6）**，本轮进度 4/8（50%）。
- 执行者评分：**78 / 100**（第 29 轮 64 → 第 30 轮 78）。扣分：F-93/F-69 零持仓终态旁路未收口（−10）；F-84 两个调用点缺 `observed_status` 与源状态白名单（−4）；F-86 跨语言用例在 `NO_POSITION` 前把本地仓归零、未覆盖本地正仓分支（−4）；F-91/F-91 证据头与零外网覆盖声明不实、后补日志未入扫描（−3）；报告 F-79 表述与实现矛盾（−1）。

## 一、已检查的任务包与证据

- 任务包 `pir/2026-12-13-001-crypto-trade-lifecycle/`：`state.yaml`（A 评审前置 `REVIEWING / REVIEWING`，`iteration: 30`）、`plan.md`、`iterations/030/repair-prompt.md`（R30-1..R30-8）、`iterations/030/implementation-report.md`（450 行）、`iterations/030/evidence/` 24 个证据/脚本文件。
- 提交链：`67e2345`（A 第 29 轮评审 `CHANGES_REQUESTED` 与第 30 轮返修派工，2026-12-23 08:32:59 +0800）→ `12fee0d`（B 送审源码，2026-12-23 12:36:46 +0800）→ `08a0343`（B 报告/证据/state，2026-12-23 14:01:17 +0800）。
- 拉取与推送核对：评审前本地 `git rev-parse HEAD` 与远端 `origin/features/261213-trend-smc-full-chain` 均为 `08a0343abfb1ef8c06c376e8c0df36a960e4676c`；`git fetch` 后 `git status --short --branch` 无远端差异，`git pull --ff-only` 无待拉取提交。源码提交 `12fee0d` 是报告提交 `08a0343` 的父提交；`git diff --stat 67e2345 12fee0d` 为 39 files/+7000/−376，全部落在 `allowed_paths`（Java/bootstrap 25 + Python 10 + scripts 1 + docs 3；无 `apps/web`、无 `pir/` 进入源码提交）；工作树仅剩 A 本次 `state.yaml` 未提交修改与原既有未跟踪文件 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`。
- 证据独立核对（A 亲自）：`r30-clean-java-targeted.txt` = `Tests run: 473, Failures: 0, Errors: 0, Skipped: 0`、`BUILD SUCCESS`；`r30-clean-java-full.txt` = 1614/0/0/0、`BUILD SUCCESS`；`r30-clean-python-unit.txt` = 220 passed；`r30-clean-python-integration.txt` = 87 passed；`r30-clean-python-full.txt` = 1489 passed, 13 skipped；`r30-clean-pg-migrate.txt` = 72/72 迁移、66 表、5 个 V72 RESTRICT；`r30-clean-executor-role-2.txt`：`position_protections insert=false select=true update=true delete=false`、legs/actions `insert/select/update=true delete=false`、events `insert/select=true update/delete=false`、`role login=true superuser=false`、`strategy_allocations update=false`。A 另对全部 `r30-clean-*.txt` 逐份 `grep -c '飞书发送失败'`、`open.feishu.cn`、`Authorization: Bearer`，结果均为 0；连接采样文件列出 `loopback=55930 ... EXTERNAL=0`、`RESULT: PASS (0 EXTERNAL observations attributed to a process of the evidence run)`。
- 证据时间/顺序：全部日志头 `git rev-parse HEAD` = `12fee0d`（=S），运行前后 `git status --porcelain` 为空（例外见 F-91），日志时间戳均晚于 S 提交时间 12:36:46；`r30-clean-00-worktree.txt` 13:12:43 起，`r30-clean-java-full.txt` 13:18:34–13:28:48，`r30-clean-python-full.txt` 13:31:21–13:37:54，`r30-clean-99-final.txt` 13:37:56，`r30-clean-executor-role-2.txt` 13:40:37–13:40:50（为补做步骤，见 F-91）。
- 评审方式与限制：A 本机本轮以一次性隔离 Docker PostgreSQL（`postgres:16-alpine`，随机 test 口令，容器与脚本已删除）复现了一个终态旁路缺陷（见 F-93）；另运行了轻量 Python 单元子集（`tests/test_admission_api.py tests/test_protection_executor_unit.py` → 101 passed）；**未自行复跑 Maven/Testcontainers 全量与 pytest 全量**，全量结论依赖 B 的干净树日志（A 已独立核对计数、哈希、时间、零飞书/零外网证据）。未使用真实凭据、真实交易所/测试网或真实资金；AC-7 保持 UNVERIFIED。经用户明确允许（2026-12-23），A 另派 4 个只读审查子智能体对 F-93/F-69、F-84、F-86、F-91 并行复核（见 §七），其独立结论均为 CONFIRMED，A 亲自核对关键代码/证据后全部采纳；正式结论与报告由 A 亲自作出并撰写。
- 时间核对：A 基线预估 150 分钟（90–240）；B 开工预估 330 分钟（240–420，≤ A 上界 2 倍 480）；B 自报开工 2026-12-23 09:19:26 +0800、结束 14:00:00 +0800，有效工作 228 分钟（扣除 10:10–11:03 的 53 分钟模型配额阻塞等待）；Git 时间戳：S 12:36:46、报告提交 14:01:17，墙钟跨度约 280.6 分钟，228 ≤ 墙钟且与扣除等待后的 227.6 分钟一致；实际落在 A 的 90–240 区间内、低于 B 的 240 下界（差 12 分钟）。时间偏差本身不扣分。

## 二、本轮必达项与批次进度

| 范围（R30 必达项） | 结果 | 证据或未达条件 |
|---|---|---|
| R30-1 全平置位与生命周期状态机旁路（F-66、F-67、F-68、F-69、F-70、F-71） | **FAIL** | F-66/F-67 统一 helper 已接入 `/orders`、逐仓平仓与 `disable` 批量（F-66 的 `/orders` 对做空/杠杆>1 仍被既有 `resolveOrderIntent:2064` 拦住，B 在 §十一.6 披露，本轮接受为边界）；F-68 在途 APPLIED 零持仓、F-70 撤单拒绝证据、F-71 当前周期边界均已实现并有测试；**F-69 未关闭**：零持仓路径（`_process_protection:6408-6418` 先于终态分支）仍会静默清理 CLOSED/VOIDED 活腿并吞掉 TRIGGERED 成交/超卖，见 F-93 |
| R30-2 兜底覆盖、重试与并发守卫（F-73、F-77、F-78、F-84） | **FAIL** | F-73 撤单流程/平台终态单排除、F-77 冲突上限升级、F-78 多行覆盖合计/`filledContracts` 扣减均实现并有 Java 测试；**F-84 未收口**：`_set_manual_review` 在 `observed_status=None` 时自读当前状态绕过旧快照守卫，且 3796/4155 两处调用点未传 `observed_status` |
| R30-3 契约一致性、最小权限与删除路径（F-74、F-75、F-76） | **PASS** | F-74 `requiresUnknownLegAcknowledgement` 与 `canRearm`/`canMarkResolved` 规则对齐并有 GET×POST 成对断言；F-75 角色脚本 `position_protections` 仅 SELECT, UPDATE，角色证据 file 独立可核；F-76 `StrategyService.delete` 先查 `countHistoryByStrategyId` 返回 409 `PROTECTION_HISTORY_PRESENT` 并保留数据 |
| R30-4 事件、告警、错误分类与独立开关（F-79、F-80、F-81、F-82、F-83） | **PASS** | F-79 重复扫描不刷事件（原始错误入 `previousError`；报告措辞小误差见 §五）；F-80 事故键去重；F-81 `request_protection_action` 408/425/429 Retry-After/退避与配置类 `CONFIG_ERROR` 永久失败；F-82 终态重开不清 `naked_since`；F-83 文档/预检按「修正文档与预检」明确扫描需双开关；评估/消费接口的 `CONFIG_*` 诊断仅落入 detail、仍合并为 `ADMISSION_UNAVAILABLE` 的边界列入 §五 |
| R30-5 跨语言与测试卫生（F-85、F-86、F-87） | **FAIL** | F-85 真实套接字读超时/断开/5xx/429 用例与 `TimeoutError` 分类通过；F-87 跨语言日志脱敏模式落地且干净树日志 `Bearer` 明文 0；**F-86 未关闭**：场景 9 在转发内部动作请求前经真实 REST 把本地仓归零，`localPosition` 断言为 `"0"`，未覆盖「真实 Java 返回 NO_POSITION 时 Python 本地仓非零」分支 |
| R30-6 AC-7 脚本、文档口径与离线证据（F-72、F-88、F-89、F-90、F-91） | **FAIL** | F-72：本轮全部测试/回归日志飞书外发 0、零外网扫描 PASS，且报告 §二.3 如实披露历史 16 份含飞书哑值请求日志（第 29 轮 839 行）；F-88/F-89/F-90 脚本修正落地；**F-91 未关闭**：3 份支持/汇总类证据头不满足统一字段，`r30-clean-executor-role-2.txt` 生成于零外网扫描之后未被扫描，报告 §1.3/§八对「每份统一」与「全部覆盖」的表述与文件不符 |
| R30-7 测试覆盖补齐（F-92 等） | **PASS** | UNKNOWN 分页未尽/查询失败/确定业务拒绝走真 PG+替身（`test_protection_integration.py:6092/6129/6168`）；真实 REST REARM → 新代次 `attempt_no=3`/新 `clOrdId` 实际挂到替身（跨语言场景 10 `ProtectionCrossLanguageContractTest.java:857` ↔ `test_protection_cross_language.py:1460`）；F-46 用例补 `strategy_allocations` 断言（`:2737-2740`）；F-69/F-74 固化错误断言已按新契约修正 |
| R30-8 干净树回归、证据与报告 | **PASS**（证据执行层面） | 源码提交 `12fee0d` 后独立干净 worktree，日志头 HEAD=S/porcelain 为空/计数与 A 独立统计一致；Java 定向 473、Java 全量 1614、Python 单测 220/集成 87/全量 1489+13 skipped 全部复现为真；零飞书外发、连接采样 EXTERNAL=0；报告 §十「F-66..F-92 全部关闭」的结论因 F-69/F-84/F-86/F-91 未关闭而不成立，需在第 31 轮更新 |

批次进度：AC-1..AC-4（P0）PASS 4/4；AC-5、AC-6 PASS；AC-7 UNVERIFIED。P1 2/3，整体 6/7。

## 三、阶段进度与执行质量

| 口径 | 上次（第 29 轮末） | 本次（第 30 轮末） | 证据与剩余条件 |
|---|---|---|---|
| P0（AC-1..AC-4） | 4/4 PASS | 4/4 PASS | 本轮未重新验收 P0 全量；本轮改动全在 `allowed_paths`，Java 全量 1614、Python 全量 1489/13 skipped 回归通过 |
| AC-5、AC-6 | PASS | PASS | 沿用第 27 轮通过；保护域新增/修改未回归已知接口 |
| AC-7 真实测试网成交 | UNVERIFIED | UNVERIFIED | 未授权真实环境，保持未验证；本轮不解锁真实使用 |
| 本轮必达项 | 2/8 PASS | 4/8 PASS（R30-3、R30-4、R30-7、R30-8） | 其余 4 项见 §二 |
| 本轮退出条件 | 未满足 | 未满足（1 项 S1 + 3 项 S2 未闭） | 按 `iterations/031/repair-prompt.md` 返修后重审 |
| 执行者评分 | 64 | **78** | 见 §结论 |

- 本轮有效工作 228 分钟（B 自报+Git 交叉核对），实际低于 B 预估下界 240 分钟但落在 A 基线 90–240 内；未触发检查点/中断条件。测试规模：Java 定向 33 类 473 个（上一轮 17 类 353），Java 全量 1614（+16 方法），Python 全量 1489 passed/13 skipped（+93 passed、+3 skipped），Python 保护集成 87（+29）。
- 优点（保留）：F-72 修法正确且彻底（测试配置 `tradepulse.alerts.outbound-enabled=false` + 客户端防御性开关 + 历史飞书请求如实披露 16 份日志/第 29 轮 839 行），全量耗时由约 37 分钟降至约 10 分钟；真实跨语言陷阱测试（场景 8 传输故障、场景 10 REST REARM 新代次）与真实 PG 测试覆盖提升明显；干净树证据和日志计数经 A 统计一致。

## 四、发现的问题

### 4.1 S1 阻断（1 项：F-93；F-69 未关闭）

**F-93（S1，新发现／F-69、F-53 残余）历史 CLOSED/VOIDED + 零持仓路径仍静默清理活腿并吞掉成交/超卖**
- 位置：`protection.py:6408-6418`（`_process_protection` 先按 `pos_qty <= 0` 调 `_handle_zero_position`，到 `6419-6427` 才检查 `CLOSED/VOIDED` 调 `_handle_terminal_protection`）；`:6086-6110`（`_handle_zero_position` 对 PENDING/OPEN 腿直接 `_mark_leg_cancelled_local`/`_cancel_leg`）；`:6116-6118`（`if status in ("CLOSED","VOIDED"): return` 直接跳过 blockers/告警/人工升级）；`:4268-4287`（`_book_collected_fills` 超卖时 `_set_manual_review(..., observed_status=protection["status"])`）；`:1560-1581`（`_set_manual_review` 对 `CLOSED/VOIDED` 非显式重开一律只写 `manual_review_skipped_state_changed` 并返回 False）。`_list_scan_protections`（`:6717-6734`）会把 `CLOSED/VOIDED` 但仍有活腿的行选入扫描，因此该路径可达。
- 场景（① OPEN 活腿）：保护行 `CLOSED`/`VOIDED`、任务该标的本地持仓已被外部路径归零，腿仍 `OPEN` → 下一轮扫描进入 `_handle_zero_position`，直接撤掉 OPEN 腿后因 `status in (CLOSED,VOIDED)` 返回；不重开 MANUAL_REVIEW、不发 naked_alert、无升级事件，正是 F-69 原文禁止的「历史 CLOSED 分支静默清理」。
- 场景（② TRIGGERED 成交/超卖）：同上保护行为 `CLOSED`、零持仓，止损腿 `TRIGGERED` 且交易所已成交 3 张 → `_monitor_legs` 检测 `TRIGGERED` 成交，`_book_collected_fills` 因剩余持仓 0 命中超卖，调 `_set_manual_review(error="OVERSELL_DETECTED", observed_status="CLOSED")` 被拒（fresh=CLOSED 不重开），不落 `oversell_detected` 事件、不转 `MANUAL_REVIEW`、不发告警；随后 `_handle_zero_position` 在 6117 行提前返回，`fills_booked=0`、腿保持 `TRIGGERED`、保护保持 `CLOSED`、`last_error` 为空。
- 实测证据（A 亲自在一次性隔离 PG `postgres:16-alpine` 上复现；迁移 V1..V72；数据：入场 3 张/0.003、双腿已挂、保护置 `CLOSED`、`positions.quantity=0`、替身对 STOP_LOSS tick 成交 3 张后执行 `run_protection_scan(limit=1)`）：计数 `{\"legs_triggered\":1,\"legs_cancelled\":1,\"oversell_detected\":1,\"manual_review\":0,\"manual_review_skipped\":1}`；保护行 `status=CLOSED, last_error=None, closed_at 非空`；腿 `STOP_LOSS=TRIGGERED`、`TAKE_PROFIT=CANCELLED`；事件仅有 `manual_review_skipped_state_changed`（`error=OVERSELL_DETECTED`、`observedStatus=CLOSED`、`freshStatus=CLOSED`），无 `oversell_detected`/`naked_alert`；`fills_booked=0`。
- 影响：违反 F-69「CLOSED 历史分支先查持仓与腿；TRIGGERED 有成交必须走 `_book_collected_fills` 入账；不得静默清理」与 F-53「终态须核对全部腿」；超卖/成交证据被吞、审计缺失、真实风险被静默关闭。
- 关闭条件：对 `CLOSED/VOIDED` 保护（包括零持仓）在进入零持仓处理前统一走 `_handle_terminal_protection`（或在 `_handle_zero_position` 内按终态分派），不得在 6117 行无条件 return；`_handle_terminal_protection`/`_book_collected_fills` 对 CLOSED 行发现未决腿或有成交/超卖时走显式重开 `MANUAL_REVIEW`（`allow_reopen_from_closed=True`）并写事件/告警；补真实 PG 测试：`CLOSED` 与 `VOIDED` × 零持仓 × （OPEN 活腿 / TRIGGERED 成交/超卖）四条，断言不静默撤腿、不吞成交/超卖、状态/事件/告警正确。

### 4.2 S2 重要（3 项：F-84、F-86、F-91）

**F-84（S2，未关闭）`_set_manual_review` 并发 REARM 守卫在两个调用点失效且无源状态约束**
- 位置：`protection.py:1552-1559`（`observed_status is None` 时函数自行 `_load_protection` 取当前状态作为比较基准，等于把「调用方快照」换成「刚读到的锁前快照」）；`:3796-3803`（`_attach_missing_legs` 的 `INSTRUMENT_SPEC_UNAVAILABLE` 调用未传 `observed_status`）；`:4155-4171`（`_cancel_oversized_legs_in_review` 的 `OVERSIZED_CANCEL_UNKNOWN` 调用未传 `observed_status`，其前 `_cancel_leg`（`:4144-4153`）包含撤单 HTTP，期间 Java REARM 可把状态从 RETRY_EXHAUSTED/ALERT_ONLY 等改为 ATTACHING）。`_set_manual_review` 的锁内检查仅比较 `fresh_status != observed_status` 及 `CLOSED/VOIDED`，未校验合法源状态白名单，若锁前刚读到 `ATTACHING`（并发 REARM 之后），锁内 fresh 仍 `ATTACHING` 则直接写 `MANUAL_REVIEW`，覆盖并发 REARM 的新周期。
- 证据：现有 `test_set_manual_review_state_guard_skips_concurrent_rearm`（`test_protection_integration.py:5703-5828`）仅直接调用 `_set_manual_review` 并显式传 `observed_status=old_snapshot`，未覆盖上述两个 `observed_status=None` 调用点，也未覆盖 `_cancel_oversized_legs_in_review` 的 HTTP 窗口。F-84 关闭条件「写前重读状态/迁移守卫（只允许从合法源状态转，ATTACHING/CLOSED 不被覆盖）」未满足。
- 关闭条件：所有 `_set_manual_review` 调用点显式传入调用方开头快照（或周期/版本令牌）；函数对未传入 `observed_status` 的调用 fail-closed 或禁止覆盖 `ATTACHING` 等源状态；为 3796/4155 两处补双连接并发 REARM 测试（旧快照写回被跳过并写 skipped 事件，ATTACHING 保持）。

**F-86（S2，未关闭）跨语言场景 9 在 Java 返回 `NO_POSITION` 前把本地仓归零，未覆盖本地正仓分支**
- 位置：`runtime/python/tests/test_protection_cross_language.py:1364-1420` 与 `tradepulse-bootstrap/src/test/java/com/tradepulse/protection/ProtectionCrossLanguageContractTest.java:784-823`。场景 9 用 `_set_pre_protection_action_hook(close_before_dispatch)`（`:1373-1392`）在转发内部保护动作 HTTP 之前，经真实 REST `_create_rest_close` + `_submit_and_fill` 把本地仓从 0.01 归零；随后 Python 在 `_dispatch_fallback_action` 收到 `outcome.code="NO_POSITION"` 后读取 `local_pos`（`protection.py:5074` 附近）得到 0，断言 `localPosition == "0"`（`:1416`）、保护 `CLOSED`。因此「真实 Java 返回 NO_POSITION 且 Python 本地仓非零 → MANUAL_REVIEW/POSITION_VIEW_MISMATCH」仍未在跨语言真实接缝上执行；该分支仍只由假 `stack.admission.protection_actions_response` 的 `test_protection_fallback_no_position_local_positive_marks_view_mismatch`（`test_protection_integration.py:3446-3487`）覆盖。
- 影响：B 报告 §七「F-86 — 关闭」与 R30-5 要求「真实 Java 返回 NO_POSITION 且 Python 本地仓非零的用例，断言不记 APPLIED、不发 fallback_filled、保护状态语义一致」不符。
- 关闭条件：补一条走真实 Java 端点（或等价真实接缝）且 Python 响应处理时本地仓 >0 的用例（例如在真实 HTTP 响应返回后、`_dispatch_fallback_action` 读取本地持仓前注入本地正仓，制造视图分歧），断言动作 `REJECTED/NO_POSITION`、未记 APPLIED、无 `fallback_filled`、`MANUAL_REVIEW`/`POSITION_VIEW_MISMATCH`；如确认单库无法确定性制造，需提供等效实现并明确披露限制，不得以本地仓已归零的场景冒充。

**F-91（S2，未关闭）证据头/零外网覆盖声明与归档文件不一致**
- 位置与事实：`r30-clean-00-worktree.txt:5` 仅一行 `# git status --porcelain: []`（无运行前后区分、无完整命令）；`r30-clean-99-final.txt:5` 同样仅一行 porcelain，且无 `# cmd:`；`r30-clean-connections-observed.txt:1-10` 无 `git rev-parse HEAD`、无 porcelain 记录；`r30-clean-executor-role-2.txt` 生成于 13:40:37–13:40:50，而 `r30-clean-zero-external-network.txt` 的扫描时间为 13:37:55–13:37:56，其文件头明确排除「99-final 与本文件」且当时 `executor-role-2` 尚不存在，故该后补日志未被零外网扫描覆盖（文件内自带 `feishu_send_failed=0` 等统计，B 在报告 §9.1 披露了补做，但 §1.3/§七/§八多处仍称每份 r30-clean 日志统一记录 HEAD/前后 porcelain/完整命令且全部被零外网校验覆盖）。另：报告 §十 标题称 F-66..F-92 逐条状态，实际表格只有 F-66..F-91 共 26 行、缺 F-92 状态行（F-92 仅在 §九/§十二 出现），报告开头「27 项发现 F-66..F-92 逐条状态见 §十（全部关闭）」与报告自身表格不一致。
- 影响：F-91 关闭条件「每份证据头统一记录 HEAD/预期 S/前后 porcelain/完整命令（脱敏处注明）；报告表述与日志一致」未完全满足；R30-6 该项失败。
- 关闭条件：给 00/99/connections/executor-role-2 补齐统一字段或在报告明确列为非测试日志的例外并逐份说明；将 executor-role-2 纳入零外网扫描或在报告§1.3/§八限定扫描范围；修正报告中「每份统一」「全部覆盖」「27 项全部关闭」等不实表述。

## 五、建议（不阻断）

- F-79 实现关闭但报告 §六 `implementation-report.md:137`「原始错误保存在事件的 `previousError`，不覆盖 `last_error`」与代码 `protection.py:2338-2344`（首次升级写入 `last_error=LEG_UNKNOWN_TIMEOUT`，原值仅保存到事件 `previousError`）相矛盾；建议改为「升级时将原值记入事件 `previousError`，后续重复扫描不再覆盖 `last_error`」。
- F-81 的 `request_protection_action` 已正确区分 408/425/429/5xx 与配置类永久失败；但 `evaluate_order`（`admission_api.py:644-695`）与 `consume_order`（`:706-757`）仍将所有异常（含 `CONFIG_INVALID_URL`/证书类）折叠为 `ADMISSION_UNAVAILABLE`/`ADMISSION_CONSUME_UNAVAILABLE`（仅 detail 带分类）；若后续需要在准入/消费路径同样区分配置失败，可单列改进，不阻断本轮。
- F-66 的 `/orders` 对做空或杠杆 >1 的 REAL 持仓仍被既有 `PaperService.resolveOrderIntent`（`:2063-2070`）400 拦截，B 在 §十一.6 披露为覆盖边界；本轮认可未放宽旧校验（未产生未置位全平入口），是否开放该路径属独立产品决定。

## 六、核验限制

- A 未复跑 Maven/Testcontainers 全量与 pytest 全量；这些结论来自 B 的干净 worktree 日志（A 已独立核对计数、SHA、时间、零飞书与零外网证据）。A 本轮运行了 `tests/test_admission_api.py tests/test_protection_executor_unit.py` 子集（101 passed）及一次性隔离 PG 复现 F-93；容器和临时脚本已删除，未修改被审源码。
- 未连接任何真实交易所/测试网、未使用或回显真实凭据、未读取真实资金；AC-7 保持 UNVERIFIED，真实执行与保护开关默认关闭，本轮不授权真实使用。
- 未经 A 独立复核的项：B 报告中未列出的单测细节及未运行的全量 Maven 输出，仅按日志文本与摘要核对；F-93 的复现为最小构造场景（CLOSED + 零持仓 + 替身成交），未覆盖所有交易所异常分支。

## 七、并行审查分工与采纳

- **用户授权**：2026-12-23，用户经 AskUserQuestion 明确允许「子智能体参与第 30 轮正式评审」，无附加限制。本批次为 `pir_version: 2.3.0`（旧协议），按新版技能要求登记授权、分工、独立结论与 A 的采纳。4 个审查子智能体均由 A 创建，与 B 上下文隔离，只读（不修改源码、测试或批次文档，不提交/推送，不创建或修改评审报告）；正式结论、`PIR-AC` 与评审报告由 A 亲自核对、裁决并撰写。
- **分工、独立结论与采纳**：

| 编号 | 分工范围 | 独立结论 | 证据位置 | A 核对与采纳 |
|---|---|---|---|---|
| R-01 | F-93/F-69：CLOSED/VOIDED + 零持仓路径静默清理活腿、吞掉 TRIGGERED 成交/超卖 | **CONFIRMED（S1）** | `protection.py:6408-6418`、`:6066-6118`、`:4268-4287`、`:1552-1581`、`:6717-6734`；`test_protection_integration.py:2766/3015/3987/4077/4900/4979` 未覆盖「CLOSED/VOIDED × 零持仓 ×（OPEN 活腿 / TRIGGERED 成交超卖）」四组合 | A 亲自读上述调用链，确认 `_list_scan_protections` 会选入该类行、零持仓分支先于终态分支且撤腿后 CLOSED/VOIDED 直接 return、超卖 `_set_manual_review` 对 CLOSED 被跳过；采纳，列为 §4.1 F-93 |
| R-02 | F-84：`_set_manual_review` 并发 REARM 守卫与调用点 | **CONFIRMED（S2）** | `protection.py:1552-1595`（`observed_status=None` 自读当前状态、无合法源状态白名单）、`:3796-3803`、`:4155-4171`（两处未传 `observed_status`）；`test_protection_integration.py:5703-5828` 只显式传 `observed_status`，`:5814-5823` 还断言可覆盖 ATTACHING | A 亲自核对两个调用点参数与函数自读逻辑；采纳，列为 §4.2 F-84 |
| R-03 | F-86：跨语言场景 9 在真实 Java 返回 `NO_POSITION` 前把本地仓归零 | **CONFIRMED（S2）** | `test_protection_cross_language.py:1373-1386`、`:1417`；`ProtectionCrossLanguageContractTest.java:823`；`protection.py:5077-5135`；`test_protection_integration.py:3446-3499`（假响应单测） | A 亲自核对场景 9 钩子先于转发执行、`localPosition=="0"` 断言与 `local_pos > 0` 分支未触发；采纳，列为 §4.2 F-86 |
| R-04 | F-91：证据头字段统一、零外网扫描覆盖与报告口径 | **CONFIRMED（S2）** | `r30-clean-00-worktree.txt:5,18`、`r30-clean-99-final.txt:1-5`、`r30-clean-connections-observed.txt:1-4` 缺统一字段；`r30-clean-executor-role-2.txt:2,34`（13:40:37–13:40:50）晚于 `r30-clean-zero-external-network.txt:2,6,32`（13:37:55–13:37:56，仅覆盖 14/17 份）；`implementation-report.md:48,183,208,60,9,302-331` 口径不实且 §十 缺 F-92 行 | A 亲自核对日志头、mtime/时间戳、扫描排除项与报告行；采纳，列为 §4.2 F-91，并在 §四 补记 §十 缺 F-92 行 |
- **分歧与裁决**：子智能体之间无分歧，四份独立结论与 A 亲自核对一致，全部采纳。子智能体在正式结论前全部回收（已结束），未留运行中任务；`PIR-Inflight: []`。

## 八、后台任务与子代理

| 编号 | 类型（子代理／后台任务） | 目的及写入范围 | 启动时间 | 预计耗时 | 状态 | 结果核对与证据位置 |
|---|---|---|---|---|---|---|
| T-01 | 审查子智能体（只读） | 核验 F-93/F-69 零持仓终态旁路；仅读取代码/测试，不写文件 | 2026-12-23 17:45 +0800 | 约 5–10 分钟 | 已回收（CONFIRMED） | 见 §七 R-01；A 亲自读 `protection.py` 对应行后采纳 |
| T-02 | 审查子智能体（只读） | 核验 F-84 并发守卫与调用点；仅读取代码/测试，不写文件 | 2026-12-23 17:45 +0800 | 约 5–10 分钟 | 已回收（CONFIRMED） | 见 §七 R-02；A 亲自核对 3796/4155 调用参数后采纳 |
| T-03 | 审查子智能体（只读） | 核验 F-86 跨语言场景 9；仅读取代码/测试，不写文件 | 2026-12-23 17:45 +0800 | 约 5–10 分钟 | 已回收（CONFIRMED） | 见 §七 R-03；A 亲自核对场景 9 钩子顺序与断言后采纳 |
| T-04 | 审查子智能体（只读） | 核验 F-91 证据头/扫描覆盖/报告口径；仅读取日志与报告，不写文件 | 2026-12-23 17:45 +0800 | 约 5–10 分钟 | 已回收（CONFIRMED） | 见 §七 R-04；A 亲自核对日志头、时间与扫描范围后采纳 |
| 无（其他） | 后台任务 | A 未启动其他后台任务；另仅做只读检查、轻量测试子集和一次性隔离 PG 复现 | - | - | 已结束 | `PIR-Inflight: []` |

## 九、下一步行动

- 结论 `CHANGES_REQUESTED`；下一轮为 **第 31 轮**，仅针对 §四 的 F-93/F-69（S1）与 F-84、F-86、F-91（S2）返修，不扩大范围、不重开新能力、不改动既有验收标准与历史报告。
- 已生成 `iterations/031/repair-prompt.md`（R31-1..R31-5）：F-93/F-69 终态零持仓旁路、F-84 并发守卫、F-86 跨语言 local-positive `NO_POSITION` 覆盖、F-91 证据头/报告口径、干净树回归与报告。
- 已更新 `state.yaml`：`ITERATING / CHANGES_REQUESTED`，`iteration: 31`，`artifacts.repair_prompt: iterations/031/repair-prompt.md`，`artifacts.implementation_report: null`，`artifacts.review_report: iterations/030/review-report.md`，`history` 追加第 30 轮记录；`workspace.current_revision` 保持 B 送审源码 `12fee0db24b1a310d308921e87c76edaffe6280a`。评审文档提交并推送成功后才交接 B。
- AC-1..AC-6 保持 PASS、AC-7 仍 UNVERIFIED，整体 6/7；本轮不授权真实使用，真实执行开关与保护开关默认关闭。
