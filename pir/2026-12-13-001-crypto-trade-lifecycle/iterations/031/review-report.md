# PIR 2026-12-13-001 第 31 轮独立评审报告

- 结论：**CHANGES_REQUESTED**（返回返修）
- 评审：A（独立评审）；日期：2026-12-23（Asia/Shanghai）；PIR 版本：2.3.0
- 送审实施报告：`iterations/031/implementation-report.md`（B，`COMPLETED`，报告提交 `a3b60ba7aa66ae4dcca8929516f5ae56bcc4abcf`）
- 送审源码：`902a3a3ac8139ce4d9d3f049d74fee7d073e8789`（源码提交 `58e1b970ac867651f770e0bd54975d397484e239` → 判别力修正 `902a3a3`；基线/父提交 `6832d36f89efd7439a47c86916ef88f8159eaf17`）
- 送审源码范围：`6832d36..902a3a3` **4 files changed, +877 / −67**（全部在 `allowed_paths` 内；无 `pir/` 进入源码提交）；逐文件 `protection.py +181/−52`、`test_protection_integration.py +419/−5`、`test_protection_cross_language.py +194/−10`、`ProtectionCrossLanguageContractTest.java +83/−0`
- 评审前状态：`phase: REVIEWING` / `status: REVIEWING`（上一轮 `ITERATING / CHANGES_REQUESTED`，`iteration: 31`）
- 本轮终态：`phase: ITERATING` / `status: CHANGES_REQUESTED`，`iteration: 32`，整体 **6/7**（P1 2/3：AC-5、AC-6 PASS，AC-7 UNVERIFIED）

## 结论

- **CHANGES_REQUESTED**：第 31 轮完成 R31-1（F-93/F-69 终态零持仓旁路）、R31-3（F-86 跨语言本地正仓 `NO_POSITION`）、R31-4（F-91 证据头/零外网覆盖）与 R31-5（干净树回归与先失败证据），并关闭 F-53/F-54 的最后残余；但 R31-2 的实现把 `ATTACHING` 从 `_set_manual_review` 合法源状态白名单中**全局排除**，造成正常同周期 `ATTACHING` 路径无法升级 `MANUAL_REVIEW`（**新增 F-94，S2 阻断**），本轮不能通过。
- `PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"PASS","AC-5":"PASS","AC-6":"PASS","AC-7":"UNVERIFIED"}`（AC-1..AC-6 沿用第 27 轮通过；本轮未重新验收 P0/P1 全量，仅复核本轮交付与 P1 保护能力前置）
- `PIR-Inflight: []`
- 整体进度：AC-1..AC-6 通过，AC-7 仍 `UNVERIFIED`（6/7）；P1 仍 2/3。**本轮不解锁真实交易，AC-5、AC-6 通过不等于可上线。**
- 本轮必达项（R31-1..R31-5）：**4 项 PASS（R31-1、R31-3、R31-4、R31-5）、1 项 FAIL（R31-2）**，本轮进度 4/5（80%）。
- 执行者评分：**82 / 100**（第 30 轮 78 → 第 31 轮 82）。扣分：R31-2 全局排除 `ATTACHING` 导致同周期合法升级回归（F-94，−10）；3796 用例按「REARM 后一律跳过」固化，未覆盖当前周期合法升级且方向偏差（−3）；报告多处事实/行号/统计口径误差（−5）。保留得分：F-93/F-69 四条真实 PG 用例与先失败判别力、场景 11 真实 Java 接缝与披露、证据头统一与零外网扫描覆盖、R31-5 干净树串行回归。

## 一、已检查的任务包与证据

- 任务包 `pir/2026-12-13-001-crypto-trade-lifecycle/`：`state.yaml`（A 评审前置 `REVIEWING / REVIEWING`，`iteration: 31`）、`plan.md`、`iterations/031/repair-prompt.md`（R31-1..R31-5）、`iterations/031/implementation-report.md`（220 行）、`iterations/031/evidence/` 25 个文件（3 个脚本 + 22 份日志：16 份 `r31-clean-*`、6 份 `r31-fail-first-*`）。
- 提交链：`6832d36`（A 第 30 轮评审与笔误更正，基线与基线 worktree）→ `58e1b97`（B 第 31 轮源码，2026-12-23 18:44:02 +0800）→ `902a3a3`（F-84 用例判别力修正，19:14:49 +0800，即送审源码 S）→ `a3b60ba`（B 报告/证据/state，19:45:25 +0800，HEAD）。源码提交仅 4 个文件、均在 `allowed_paths` 内，无 `pir/` 或历史文档进入源码提交；本轮未改 Java 生产代码、迁移、`apps/web/`、`docs/superpowers/`。
- 拉取与推送核对：B 报告拉取前/后均为 `6832d36`；A 评审时本地 `git rev-parse HEAD` 与远端 `origin/features/261213-trend-smc-full-chain` 均为 `a3b60ba7aa66ae4dcca8929516f5ae56bcc4abcf`。工作树仅剩 A 本次 `state.yaml` 未提交修改与原既有未跟踪文件 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`；`git worktree list` 仅主检出；`docker ps` 仅既有 `tradepulse-paper-e2e-pg`（未触碰）。
- 证据独立核对（A 亲自）：`r31-clean-java-targeted.txt` = 474/0/0/0、`BUILD SUCCESS`，其中 `ProtectionCrossLanguageContractTest` = 11/0/0/0；`r31-clean-java-full.txt` = 1615/0/0/0、`BUILD SUCCESS`；`r31-clean-python-unit.txt` = 220 passed；`r31-clean-python-integration.txt` = 94 passed；`r31-clean-python-full.txt` = 1496 passed / 14 skipped；`r31-clean-pg-migrate.txt` = 72/72 迁移、66 表、5 个 V72 RESTRICT；`r31-clean-executor-role.txt` = `position_protections insert=false select=true update=true delete=false`、legs/actions `insert/select/update=true delete=false`、events `insert/select=true update/delete=false`、`role login=true superuser=false`、`strategy_allocations update=false`。全部 `r31-clean-*.txt` 与 `r31-fail-first-*.txt` 的 9 个统一字段（started/HEAD/S/worktree/porcelain before/cmd/EXIT/porcelain after/finished）经扫描为 OK，干净树日志头 HEAD=S 且前后 porcelain 为空，先失败日志头 HEAD=BASE=`6832d36`。
- 零外网证据（A 亲自核对）：`r31-clean-99-zero-external-network.txt` 在最后生成并扫描其余全部 15 份 `r31-clean-*.txt`（唯一例外为扫描文件自身，已在文件内声明），逐份 `feishu_send_failed=0`、`feishu_public_host=0`、`throwaway_password_lines=0`、`unexpected_hosts=[]`，非回环主机名仅 Mockito 帮助文本 `javadoc.io` 与 pytest 页脚 `docs.pytest.org`（未请求），`RESULT: PASS`；`r31-clean-connections-observed.txt` = 1391 次采样、归属本次运行的观测 55992 次全部 loopback、`EXTERNAL=0`、`RESULT: PASS`。`r31-fail-first-99-zero-external-network.txt` 扫描其余 5 份 `r31-fail-first-*.txt`，`RESULT: PASS`；`r31-fail-first-connections-observed.txt` = 25 次采样、归属观测 loopback=19（其余采样无归属 socket）、`EXTERNAL=0`。先失败实际结果：`r31-fail-first-python.txt` = `8 failed in 14.07s`，所选 8 条均在 BASE 生产代码上失败（4 条零持仓终态、state_guard、without_observed_status、attach_missing_legs、cancel_oversized_unknown）。
- 评审方式与限制：A 亲自读取并核对任务包、提交 diff、源码调用链、证据日志与连接采样；运行轻量 Python 单测子集 `tests/test_admission_api.py tests/test_protection_executor_unit.py` → 101 passed（2026-12-23 20:46 +0800）；**未自行复跑 Maven/Testcontainers 全量与 pytest 全量**，全量结论依赖 B 的干净树日志（A 已独立核对计数、SHA、时间、顺序与零外网证据）。F-94 为 A 亲自沿 `protection.py`/设计文档调用链确认，另有两名只读审查子智能体独立提示同一风险（见 §四、§七）；A 未再单独启动隔离 PG 复现 F-94。未使用真实凭据、真实交易所/测试网或真实资金；AC-7 保持 UNVERIFIED。经用户明确允许（2026-12-23），A 派 4 个只读审查子智能体并行复核 R31-1..R31-5 与证据（见 §七），正式结论、评分、`PIR-AC` 与报告由 A 亲自裁决并撰写。
- 时间核对：A 基线预估 100 分钟（60–150）；B 开工 2026-12-23 18:15:39 +0800、报告结束 19:45:00 +0800（报告提交 19:45:25），有效工作约 90 分钟，落在 A 的 60–150 区间内、低于上界 150；源码 S 提交 19:14:49，干净树证据 19:14:58–19:40:16、先失败 19:40:38–19:41:07 均在 S 提交之后，时间顺序成立。时间偏差本身不扣分。

## 二、本轮必达项与批次进度

| 范围（R31 必达项） | 结果 | 证据或未达条件 |
|---|---|---|
| R31-1 F-93/F-69（S1）终态零持仓旁路 | **PASS** | `protection.py:6543-6551` 在 `pos_qty <= 0` 之前统一分派 `CLOSED/VOIDED` 到 `_handle_terminal_protection`；`:6182/6191-6197/6241-6245` 零持仓入口与中段终态分派；`:4239-4307` 超卖/入账冲突/失败显式重开 `MANUAL_REVIEW` 并写 `naked_alert`。真实 PG 用例 `test_protection_terminal_zero_position_live_leg_reopens_not_cancels`（`:5049`，参数化 CLOSED/VOIDED）与 `test_protection_terminal_zero_position_triggered_fill_reopens_oversell`（`:5116`，参数化）先失败 4/4（`:5080`/`:5169`），新代码 94 passed；未删除/弱化既有终态断言。F-93、F-69 及 F-53 最后残余关闭 |
| R31-2 F-84（S2）`_set_manual_review` 并发 REARM 守卫 | **FAIL** | 已完成：全部门调用点传 `observed_status`（实测 11 个调用表达式）、未传快照 fail-closed（`:1578-1591`）、`CLOSED/VOIDED` 显式重开（`:1592-1611`）、源状态白名单（`:190-200`/`:1612-1625`）、HTTP 窗口并发测试（`:6162-6245`）；但白名单**全局排除 `ATTACHING`**，阻断当前周期正常 `ATTACHING → MANUAL_REVIEW` 升级，导致 F-94。另 `test_attach_missing_legs_spec_unavailable_skips_concurrent_rearm`（`:6096-6159`）把「REARM 后进入调用点」整体当作应跳过，未区分旧周期与新周期 |
| R31-3 F-86（S2）跨语言 local-positive `NO_POSITION` | **PASS** | 场景 11（Java `@Order(11)` `:1016-1098` + Python `:1597-1757`）走真实 Spring 端点 + 真实 PG + 回环替身：请求前临时隐藏持仓使真实 Java 返回 200 `NO_POSITION`，收到真实响应后、返回 Python 前恢复本地正仓 0.01；断言动作 `REJECTED/NO_POSITION`、未记 APPLIED、无 `fallback_filled`、`MANUAL_REVIEW/POSITION_VIEW_MISMATCH`，再扫无新增；Java 定向跨语言 11/0/0/0，场景 4/9 断言保持；测试单库钩子限制已在模块 docstring 与本报告披露。F-86 及 F-54 最后覆盖缺口关闭 |
| R31-4 F-91（S2）证据头、零外网覆盖与报告口径 | **PASS**（证据结构） | 新建 `r31-clean-evidence-runner.sh`/`r31-conn-sampler.py`/`r31-fail-first-runner.sh`，全部 22 份日志统一 9 字段；角色脚本并入主序列（无 `executor-role-2` 补做）；`98-final` 在 `99` 扫描前生成；干净树 15 份、先失败 5 份均被扫描且零外网 PASS；旧报告「每份统一」「全部覆盖」「27 项全部关闭」等不实表述未被重复。新增报告仍有若干事实/行号/统计口径误差，列入 §五建议（非阻断，随第 32 轮更正）。F-91 关闭 |
| R31-5 干净树回归、证据与报告 | **PASS**（证据执行层面） | 源码 `902a3a3` 提交并推送后于独立干净 worktree `/tmp/r31-clean` 串行重跑：Java 定向 474/0/0/0、Java 全量 1615/0/0/0、Python 单测 220/集成 94/全量 1496+14 skipped、pg-migrate 72/72、角色权限、AC-7 脚本；先失败基线 `/tmp/r31-base` 生产 diff 为空、覆盖测试 SHA-256 记录、8 failed；全部日志头 HEAD/porcelain/时间/命令齐全，零外网 PASS；临时容器与 worktree 已清理。报告逐条 F 状态因 F-94 未含而不完整（B 自验仅覆盖上轮 4 项） |

旧发现收敛：F-53（终态须核对全部腿）、F-54（跨语言真实接缝）的最后残余由 F-93/F-86 本轮关闭，一并关闭；F-69、F-84 原缺陷、F-86、F-91、F-93 关闭。B 报告宣称的 4 项均已分别有 PASS/FAIL 结论；**新增 F-94 为 S2 未关闭**，当前无其他未关闭 S1/S2。

批次进度：AC-1..AC-4（P0）PASS 4/4；AC-5、AC-6 PASS；AC-7 UNVERIFIED。P1 2/3，整体 6/7。

## 三、阶段进度与执行质量

| 口径 | 上次（第 30 轮末） | 本次（第 31 轮末） | 证据与剩余条件 |
|---|---|---|---|
| P0（AC-1..AC-4） | 4/4 PASS | 4/4 PASS | 本轮未重新验收 P0 全量；改动全在 `allowed_paths`，Java 全量 1615、Python 全量 1496/14 skipped 回归通过 |
| AC-5、AC-6 | PASS | PASS | 沿用第 27 轮通过；保护域修改未回归已知接口 |
| AC-7 真实测试网成交 | UNVERIFIED | UNVERIFIED | 未授权真实环境，保持未验证；本轮不解锁真实使用 |
| 本轮必达项 | 4/8 PASS | 4/5 PASS（R31-1、R31-3、R31-4、R31-5） | R31-2 因 F-94 FAIL |
| 本轮退出条件 | 未满足（1 S1 + 3 S2） | 未满足（新增 1 项 S2：F-94） | 按 `iterations/032/repair-prompt.md` 返修后重审 |
| 执行者评分 | 78 | **82** | 见 §结论 |

- 本轮有效工作约 90 分钟（B 自报 18:15:39–19:45:00，Git 报告提交 19:45:25 交叉核对），落在 A 的 100 分钟（60–150）基线内。测试规模：Java 定向 33 类 474 个（+1）、Java 全量 1615（+1 方法/场景）、Python 单测 220（不变）、保护集成 94（+7 运行项）、Python 全量 1496 passed/14 skipped（+7 passed、+1 skipped，来自场景 11 跨语言节点）。
- 优点：F-93 修复覆盖终态零持仓两类场景并补 4 条真实 PG 参数化用例，先失败判别力成立；首次发现 3796 用例在基线通过后主动返修测试判别力（`58e1b97` → `902a3a3`）并在报告披露重跑，质量意识好；场景 11 用真实 Java 端点产生真实 `NO_POSITION` 响应、只在响应窗口临时隐藏持仓并在文档披露限制，未伪造响应；证据 runner 统一字段、角色并入主序列、零外网最后扫描均真实可核；重活全程串行，未调高堆上限。
- 问题：R31-2 为避免并发 REARM 覆盖而全局禁止 `ATTACHING` 升级，忽略设计契约中当前周期 `ATTACHING` 的正常失败升级，属新引入回归；报告在 diff 计数、调用点数量、失败行号、采样口径等处与证据不符。

## 四、发现的问题

### 4.1 S2 阻断（1 项：F-94，新发现／R31-2 引入回归）

**F-94（S2）`_set_manual_review` 全局排除 `ATTACHING`，正常同周期 `ATTACHING` 失败路径无法升级 `MANUAL_REVIEW`**
- 位置：`runtime/python/tradepulse_runtime/execution_engine/protection.py:190-200`（`_MANUAL_REVIEW_SOURCE_STATUSES` 不含 `ATTACHING`）；`:1612-1625`（`fresh_status` 不在白名单即写 `manual_review_skipped_state_changed` 并返回 False）；`:6660-6673`（`_process_protection` 将 `PENDING` 转为 `ATTACHING` 后继续）；`:6763-6773`（`status == "ATTACHING"` 时调用 `_attach_missing_legs`）；`:3838-3856`（`_attach_missing_legs` 读取当前保护后以 `observed_status=protection["status"]`（此时为 `ATTACHING`）调用 `_set_manual_review(error="INSTRUMENT_SPEC_UNAVAILABLE")`）。
- 触发场景（正常、无并发 REARM）：保护首次/重试挂腿进入 `ATTACHING`，`_resolve_spec` 缺少 `tick_sz` 时，`_attach_missing_legs` 调用 `_set_manual_review`；锁内 `fresh_status="ATTACHING"` 不在白名单，写入 skipped 事件并返回 False。结果保护保持 `ATTACHING`、`last_error` 为空、未进入 `MANUAL_REVIEW`；此后每轮重扫重复同样跳过（`naked_detected`/后续 `naked_alert` 仍可能因缺腿发出，但保护状态机不收敛，Java `REARMABLE_STATUSES = {MANUAL_REVIEW, ALERT_ONLY, RETRY_EXHAUSTED}`（`PositionProtection.java:49-51`）也不允许从 `ATTACHING` REARM）。
- 同类被阻断的合法路径（同一白名单副作用）：
  - `_maybe_resize:4060` 允许状态 `ATTACHING`（`:4070`），其 `RESIZE_CANCEL_UNKNOWN`（`:4124-4132`，`observed_status=protection["status"]` 可为 `ATTACHING`）；
  - `_process_protection` 规格/张数校验 `invalid_reason`（`:6630-6650`，`observed_status=protection["status"]`，重扫时为 `ATTACHING`，错误含 `QTY_NOT_INTEGRAL`/`POSITION_DIRECTION_MISMATCH`/`CONTRACT_VALUE_UNAVAILABLE`）；
  - `_handle_zero_position` 的 `LEGS_UNRESOLVED_ON_ZERO`（`:6255-6275`，保护为 `ATTACHING` 且零持仓仍有活动腿时）；
  - `_book_collected_fills` 的 `_escalate_fill`（`:4262-4302` 内 `:4273`，`observed_status=protection["status"]`，`ATTACHING` 期间触发腿成交/超卖/入账冲突时）。
- 设计契约：`docs/superpowers/specs/2026-12-22-position-protection-design.md:376` 明确「`tickSz` 缺失 → `INSTRUMENT_SPEC_UNAVAILABLE` 转 `MANUAL_REVIEW`」；`:414` 明确 resize 撤单 `CANCEL_UNKNOWN` → `MANUAL_REVIEW(RESIZE_CANCEL_UNKNOWN)`。基线（第 30 轮源码）这些路径均可升级；本轮 R31-2 全局白名单使它们静默失效。
- 现有测试为何未发现：全套测试中唯一覆盖 `INSTRUMENT_SPEC_UNAVAILABLE` 的是本轮新增的并发 REARM 用例 `test_attach_missing_legs_spec_unavailable_skips_concurrent_rearm`（`test_protection_integration.py:6096-6159`），其断言就是「保持 `ATTACHING`」；既有超卖/零持仓未决腿用例从 `ATTACHED` 开始（`:2790`、`:3047`），因此正向 `ATTACHING` 升级无人覆盖。该 6096 用例把「REARM 后调用 `_attach_missing_legs`」直接当旧快照场景，未区分「REARM 前已开始的旧扫描应跳过」与「REARM 后当前周期正常失败应升级」。
- 影响：保护在常见异常（交易所规格缺 `tickSz`、resize 撤单未知、张数/方向校验、零持仓残留触发腿等）下滞留在 `ATTACHING`，`last_error` 为空、无 `MANUAL_REVIEW` 审计与人工 REARM 入口，违反设计文档与保护状态机收敛；不涉及真实资金/真实网络，但属保护正确性回归。
- 责任说明：第 31 轮派工 R31-2 写有「至少 `ATTACHING` 不可被覆盖」，措辞可能被读成全局禁止；本评审明确其准确含义应为「当前周期 `ATTACHING` 不得被**旧快照／并发 REARM 前开始的旧扫描**覆盖」，而非禁止当前周期自身因规格/撤单等失败升级 `MANUAL_REVIEW`。派工同时给出了「周期/版本令牌」方案，B 的全局排除实现未能区分两种语义。
- 关闭条件：
  1. 以**周期/版本令牌**区分旧扫描与当前周期（可复用现有 `_current_cycle_rearm_floor_id`（`protection.py:5464-5478`，最近一条 `action='REARM' AND status='APPLIED'` 动作 id）或等效机制；不要使用会被本轮自身更新改变的 `updated_at`）：在 `_process_protection` 开头捕获当前周期令牌并沿调用链传给 `_set_manual_review`/helper；锁内仅当 `fresh_status == "ATTACHING"` 且 `observed_status == "ATTACHING"` 且调用令牌等于锁内当前周期令牌时才允许 `ATTACHING → MANUAL_REVIEW`。旧令牌、缺失令牌或状态不一致仍写 `manual_review_skipped_state_changed` 并返回 False；`observed_status is None` 保持 fail-closed；`CLOSED/VOIDED` 仅显式重开保持不变；其他合法源状态白名单不放宽。
  2. 恢复 §4.1 所列正常同周期 `ATTACHING` 错误路径进入 `MANUAL_REVIEW` 并写入正确 `last_error`/事件/告警；不得简单把 `ATTACHING` 无条件加入静态白名单（会恢复 F-84 并发覆盖缺陷）。
  3. 真实 PG 测试：
     - 正向：正常 `PENDING→ATTACHING` 扫描中 `tickSz` 缺失 → 保护 `MANUAL_REVIEW`、`last_error=INSTRUMENT_SPEC_UNAVAILABLE`、事件/告警符合预期；该用例在送审源码 S=`902a3a3` 上必须失败（现状保持 `ATTACHING`），新代码通过。
     - 至少再补一条同周期 `ATTACHING` 合法升级（`RESIZE_CANCEL_UNKNOWN`，或 `ATTACHING` 期间超卖 `OVERSELL_DETECTED`/`LEGS_UNRESOLVED_ON_ZERO` 之一），避免只修单一调用点。
     - 保留 `test_set_manual_review_state_guard_skips_concurrent_rearm`、`test_set_manual_review_without_observed_status_fails_closed`、`test_cancel_oversized_unknown_skips_concurrent_rearm_during_http_window`；重做 `test_attach_missing_legs_spec_unavailable_skips_concurrent_rearm`，以「REARM 前已开始的旧扫描/旧周期令牌」构造，断言旧扫描写回被跳过、`ATTACHING` 保持、skipped 事件存在；不得用新签名 `TypeError` 冒充基线行为失败。若签名变化导致既有测试需调整，在报告列明原意图与新契约。
  4. 报告与证据按新一轮流程复跑，给出 F-94 先失败与通过证据。

### 4.2 S1 / 其他 S2

- 本轮无新 S1；上轮 S1 F-93/F-69 已关闭。除 F-94 外无其他新 S2。

## 五、建议（不阻断，随第 32 轮一并更正）

- `iterations/031/implementation-report.md:23-26` 的逐文件 diff 统计与 `git diff --numstat 6832d36 902a3a3` 不符：实际为 `protection.py +181/−52`、`test_protection_integration.py +419/−5`、`test_protection_cross_language.py +194/−10`、`ProtectionCrossLanguageContractTest.java +83/−0`（总计 +877/−67 正确）；报告写为 `+200/−33`、`+305/−19`、`+195/−9`、`+83`。
- `implementation-report.md:90` 称「全部 13 处语义调用点」；实际 `_set_manual_review` 调用表达式为 **11 处**（`protection.py:3327, 3848, 3905, 4124, 4211, 4273, 5727, 5794, 5815, 6265, 6643`；`:1544` 为定义）。
- `implementation-report.md:101` 称 `cancel_oversized_unknown` 先失败行为 `:6241`；实际状态断言 `assert p["status"] == "ATTACHING"` 在 `:6233`（`:6241` 是 `detail = skipped[0]["detail"]`）。另 `:95` 写 skipped 事件行号 `:6155-6159`，实际 `detail` 字段断言在 `:6156-6159`（`:6155` 为 `len(skipped)==1`）。
- `implementation-report.md:132` F-79 行号写 `protection.py:2303-2344`；实际 `_check_unknown_timeout` 在 `:2334-2414`（报告语义描述本身正确）。
- `implementation-report.md:67,163` 写先失败连接采样「25 次采样，全部 loopback」；日志事实为 `samples: 25`、归属本次运行的观测 `loopback=19`（其余采样无归属 socket）、`EXTERNAL=0`。应改为「25 次采样，19 次归属观测全部 loopback，EXTERNAL=0」。
- `implementation-report.md:133` 称「本报告中所有计数……与 `99-zero-external-network` 统计一致」；该扫描日志只包含零外网/字段/扫描统计，不含 Java/Python 测试计数，应从各测试日志核对并改为准确表述。
- `implementation-report.md:156` 将 `r31-clean-98-final.txt` 时间写为 19:40:16；日志实际 `started/finished` 均为 `19:40:15`（`99` 为 19:40:15 起）。`implementation-report.md:49` 写结束 19:45:00、报告提交为 19:45:25（可保留工作结束时间，但建议注明提交时间）。
- `implementation-report.md:73` 引 `_process_protection` 终态分派位置为 `:6541-6553 之后` 再判断 `pos_qty <= 0`；S 上实际终态分派为 `:6543-6551`，零持仓判断 `:6552-6556`。第 32 轮报告应使用新源码提交的实时行号。
- 上述均为报告口径问题，不影响证据文件与测试结果本身；第 31 轮报告属历史文档不改写，第 32 轮报告应列出更正表并以新证据为准。

## 六、核验限制

- A 未复跑 Maven/Testcontainers 全量与 pytest 全量；这些结论来自 B 的干净 worktree 日志（A 已独立核对计数、SHA、时间、顺序、统一字段与零外网证据）。A 本轮运行了 Python 轻量子集（`tests/test_admission_api.py tests/test_protection_executor_unit.py`，101 passed）。
- F-94 由 A 亲自读取源码调用链、设计文档与既有测试确认，另有两名只读子智能体提示；A 未启动隔离 PG 做额外动态复现（调用链确定且现有测试缺口明确）。
- 未连接任何真实交易所/测试网、未使用或回显真实凭据、未读取真实资金；AC-7 保持 UNVERIFIED，真实执行与保护开关默认关闭，本轮不授权真实使用。
- 未经 A 独立复核的项：B 报告中未列出的单测细节、未运行的全量 Maven 原始输出逐行内容；A 仅按归档日志文本与统计数据核对。

## 七、并行审查分工与采纳

- **用户授权**：2026-12-23 本会话中用户明确要求「授权你开启子智能体审查」。本批次为 `pir_version: 2.3.0`（旧协议），按新版技能要求登记授权、分工、独立结论与 A 的采纳。4 个审查子智能体均由 A 创建（Explore，只读），与 B 上下文隔离，不修改源码/测试/批次文档，不提交/推送，不创建评审报告；正式结论、`PIR-AC`、评分与评审报告由 A 亲自核对、裁决并撰写。
- **分工、独立结论与采纳**：

| 编号 | 分工范围 | 独立结论 | 证据位置 | A 核对与采纳 |
|---|---|---|---|---|
| R-01 | R31-1/F-93/F-69：终态零持仓分派、显式重开与 4 条真实 PG 用例 | **PASS**（范围） | `protection.py:6543-6551`、`:6182/6191-6197/6241-6245`、`:4239-4307`；`test_protection_integration.py:5049/5116`；`r31-fail-first-python.txt` 4 条失败 | A 亲自读调用链与关键断言、核对先失败行与原断言未弱化；采纳 F-93/F-69/F-53 残余关闭；另有子智能体观察提示 `ATTACHING` 回归风险（见 R-02） |
| R-02 | R31-2/F-84：`_set_manual_review` 守卫、白名单、调用点与并发 REARM 测试 | **PASS（字面要求）＋关键观察** | `protection.py:190-200/1612-1625`、`:3848-3856`、`:6660-6773`；设计文档 `:376/:414`；`test_protection_integration.py:6096-6159` | 观察指出白名单全局排除 `ATTACHING` 会阻断正常挂腿/失败升级且 6096 用例方向偏差；A 亲自核对设计文档与调用链后采纳该观察，升级为阻断项 F-94，R31-2 FAIL（未采纳其对 R31-2 的 PASS 结论） |
| R-03 | R31-3/F-86：场景 11 真实 Java `NO_POSITION` + 本地正仓视图分歧 | **PASS**（范围） | `test_protection_cross_language.py:127/136/190-194/1597-1757`；`ProtectionCrossLanguageContractTest.java:1016-1098`；Java 定向跨语言 11/0/0/0 | A 亲自核对响应钩子顺序（请求前隐藏、真实响应后恢复）、未伪造响应、场景 4/9 断言保留与 docstring 披露；采纳 F-86/F-54 残余关闭 |
| R-04 | R31-4/R31-5/F-91 及证据：统一字段、角色并入主序列、98→99 顺序、零外网扫描与干净树回归 | **PASS（证据结构）＋观察** | `r31-clean-99-zero-external-network.txt`、`r31-clean-98-final.txt`、`r31-clean-connections-observed.txt`、`r31-fail-first-99-zero-external-network.txt`、全部 25 个 evidence 文件 | 观察包括报告 diff 统计/调用点数/行号/采样口径误差、`/tmp/r29/cross` 旧日志未单独归档等；A 亲自 grep 核对计数与扫描范围，采纳证据结构 PASS 与报告更正建议（§五），F-91 关闭 |
- **分歧与裁决**：四份子智能体范围结论均为 PASS（按派工字面），但复核观察（R-02 及另一份范围复核）提示 `ATTACHING` 全局排除回归；A 结合设计文档与调用链独立判定其构成 S2 阻断，正式结论 CHANGES_REQUESTED，不采用子智能体对 R31-2 的 PASS 结论。子智能体在正式结论前全部回收，未留运行中任务；`PIR-Inflight: []`。

## 八、后台任务与子代理

| 编号 | 类型（子代理／后台任务） | 目的及写入范围 | 启动时间 | 预计耗时 | 状态 | 结果核对与证据位置 |
|---|---|---|---|---|---|---|
| T-01 | 审查子智能体（Explore，只读） | 复核 R31-1/F-93/F-69；仅读取代码/测试/日志，不写文件 | 2026-12-23 约 19:50 +0800 | 约 10 分钟 | 已回收（PASS） | 见 §七 R-01；A 亲自核对调用链与先失败证据后采纳 |
| T-02 | 审查子智能体（Explore，只读） | 复核 R31-2/F-84 守卫、白名单与并发用例；只读 | 2026-12-23 约 19:50 +0800 | 约 10 分钟 | 已回收（PASS＋观察） | 见 §七 R-02；A 亲自核对设计文档与调用链，观察升级为 F-94 |
| T-03 | 审查子智能体（Explore，只读） | 复核 R31-3/F-86 场景 11 与断言；仅读取代码/测试 | 2026-12-23 约 19:50 +0800 | 约 10 分钟 | 已回收（PASS） | 见 §七 R-03；A 亲自核对 NO_POSITION 响应钩子与断言后采纳 |
| T-04 | 审查子智能体（Explore，只读） | 复核 R31-4/R31-5 证据与零外网扫描；仅读取日志/报告 | 2026-12-23 约 19:50 +0800 | 约 10 分钟 | 已回收（PASS＋观察） | 见 §七 R-04；A 亲自 grep 核对计数/扫描覆盖后采纳结构 PASS 与更正建议 |
| 无（其他） | 后台任务 | A 未启动后台重型命令；仅做只读检查与轻量 Python 单测子集 101 passed | - | - | 已结束 | `PIR-Inflight: []` |

## 九、下一步行动

- 结论 `CHANGES_REQUESTED`；下一轮为 **第 32 轮**，仅针对 §四 F-94（S2，R31-2 回归）返修，并随新报告完成 §五口径更正与干净树回归；不扩大范围、不重开新能力、不改动既有验收标准与历史报告。
- 已生成 `iterations/032/repair-prompt.md`（R32-1..R32-3）：R32-1 F-94 周期令牌守卫恢复同周期 `ATTACHING` 合法升级并保持并发 REARM 防覆盖；R32-2 第 31 轮报告口径更正（不修改历史文档）；R32-3 干净树回归、先失败证据、零外网与报告。
- 已更新 `state.yaml`：`ITERATING / CHANGES_REQUESTED`，`iteration: 32`，`artifacts.repair_prompt: iterations/032/repair-prompt.md`，`artifacts.implementation_report: null`，`artifacts.review_report: iterations/031/review-report.md`，`history` 追加第 31 轮记录；`workspace.current_revision` 保持 B 送审源码 `902a3a3ac8139ce4d9d3f049d74fee7d073e8789`。评审文档提交并推送成功后才交接 B。
- AC-1..AC-6 保持 PASS、AC-7 仍 UNVERIFIED，整体 6/7；本轮不授权真实使用，真实执行开关与保护开关默认关闭。
