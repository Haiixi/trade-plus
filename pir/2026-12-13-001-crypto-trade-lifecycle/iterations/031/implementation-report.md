# 实施报告

## 状态
COMPLETED
PIR-Iteration: 31
PIR-Checks: {"R31-1":"PASS","R31-2":"PASS","R31-3":"PASS","R31-4":"PASS","R31-5":"PASS"}
PIR-Inflight: []
PIR-Evidence: {"R31-1":"evidence/r31-clean-python-integration.txt","R31-2":"evidence/r31-clean-python-integration.txt","R31-3":"evidence/r31-clean-java-targeted.txt","R31-4":"evidence/r31-clean-99-zero-external-network.txt","R31-5":"evidence/r31-clean-99-zero-external-network.txt"}

- 真实终态：COMPLETED（第 31 轮 B 缺陷返修与自验完成，`READY_FOR_REVIEW / IMPLEMENTING`，等待 A 独立复核；不是 A 已验收，不是可上线）。A 第 30 轮评审 4 项未关闭发现 F-93/F-69（S1）、F-84、F-86、F-91（S2）逐条状态见 §五，均已修复并有证据，请 A 裁决。
- 任务：`2026-12-13-001-crypto-trade-lifecycle`，第 31 轮（**缺陷返修**，不扩大能力范围、不重开新能力）。来源：A 第 30 轮评审 `iterations/030/review-report.md`（`CHANGES_REQUESTED`，执行者评分 78/100）。
- 执行者：B（ZCode 主会话承担 B；源码分片由 `implementer` 子代理按文件实施，范围核对、diff 审读、关键验证复跑与证据运行由主会话亲自完成，属 B 自验）。
- 派工提示词：`iterations/031/repair-prompt.md`（`Prompt status: READY`，`PIR-Iteration: 31`，`PIR-Required: ["R31-1".."R31-5"]`）。
- 本报告全部行号以送审源码提交 S `902a3a3ac8139ce4d9d3f049d74fee7d073e8789` 为准；证据位于 `iterations/031/evidence/`。
- **本轮不解锁真实交易**：AC-7 保持 `UNVERIFIED`，真实执行开关与两个保护开关默认关闭，不授权真实使用，不构成可上线。

## 一、送审范围、Git 拉取与基线

- 仓库：`/root/workspace/projects/trade-pulse`；分支 `features/261213-trend-smc-full-chain`；远端 `origin`。
- 开工前拉取：拉取前 HEAD `6832d36f89efd7439a47c86916ef88f8159eaf17`（A 第 30 轮评审提交含笔误更正）；`git fetch origin` 后本地与远端均为 `6832d36`，无新增提交、无分叉；`git pull --ff-only` 无待拉取内容。新增历史仅第 30 轮 A 评审文档与更正（不涉及源码）。拉取后重读 `state.yaml`、`iterations/031/repair-prompt.md`、`iterations/030/review-report.md`、`iterations/030/implementation-report.md` 与涉及源码。
- 基线：第 31 轮返修基线取被审源码提交的父提交 `6832d36`（A 第 30 轮评审与更正提交；生产代码与第 30 轮送审源码 `12fee0db24b1a310d308921e87c76edaffe6280a` 一致）。本轮最终源码提交 S = `902a3a3ac8139ce4d9d3f049d74fee7d073e8789`（在 `58e1b970ac867651f770e0bd54975d397484e239` 之上包含一次测试判别力修正）。
- 源码提交范围：`git diff --stat 6832d36 902a3a3` = **4 files changed, +877 / −67**，全部在 `allowed_paths` 内、无 `pir/` 进入源码提交：
  - `runtime/python/tradepulse_runtime/execution_engine/protection.py`（+200/−33）
  - `runtime/python/tests/test_protection_integration.py`（+305/−19）
  - `runtime/python/tests/test_protection_cross_language.py`（+195/−9）
  - `tradepulse-bootstrap/src/test/java/com/tradepulse/protection/ProtectionCrossLanguageContractTest.java`（+83）
- 未改 `apps/web/`、未改迁移（V71/V72 保持）、未改 Java 生产代码、未改 `plan.md` 或历史文档；未新建能力。

### 1.1 提交与推送

- 开工前拉取：拉取前 `6832d36f89efd7439a47c86916ef88f8159eaf17` → 拉取后 `6832d36f89efd7439a47c86916ef88f8159eaf17`，零新增提交，兼容性 OK。
- 源码提交（两笔，均已推送）：
  - `58e1b970ac867651f770e0bd54975d397484e239`：`fix(execution): 持仓保护第31轮返修：终态零持仓分派、并发守卫白名单与跨语言正仓场景`（2026-12-23T18:44:02+08:00）。
  - `902a3a3ac8139ce4d9d3f049d74fee7d073e8789`：`test(execution): 第31轮F-84用例基线判别力修正：REARM后进入3796调用点`（2026-12-23T19:14:49+08:00）。
- 推送与远端核对：`git push origin features/261213-trend-smc-full-chain` 成功；`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` = `902a3a3ac8139ce4d9d3f049d74fee7d073e8789`，与本地 HEAD 一致。
- 工作区剩余改动：仅 `pir/.../state.yaml`（本报告待提交），`workspace.current_dirty_files` 无源码脏文件。`iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt` 为轮次前既有未跟踪文件，未触碰。
- 证据运行环境：干净 worktree `/tmp/r31-clean`（`git worktree add --detach`），`git rev-parse HEAD` = S，运行前后 `git status --porcelain` 均为空；容器与 worktree 在运行器退出前已清理（`docker ps` 仅剩既有 `tradepulse-paper-e2e-pg`；`git worktree list` 只剩主检出）。

### 1.2 时间与预估

- A 派工预估：**约 100 分钟（60–150）**有效工作（`repair-prompt.md` §七）。
- B 开工前复核：确认约 **100 分钟（60–150）**。依据：四项返修集中在 `protection.py` 一个模块、真实 PG 四条 + 并发三条测试、跨语言接缝一处、证据脚本与全量回归串行运行；与 A 估算一致，未修正上界（≤ A 上界 2 倍）。
- 时间记录（含时区，2026-12-23 +0800）：
  - 开工：**18:15:39**（拉取与接手核验通过，`state.yaml` 写入 `ITERATING / ITERATING`）；实施分片派发 18:18 前后；分片1 18:34 结束，分片3 18:25 结束；证据脚本分片 18:37 结束。
  - 主会话验收（Java 编译/定向与 Python 集成定向、diff 审读）：约 18:35–18:44。
  - 源码提交 `58e1b97`：**18:44:02**；第一次干净树证据运行：18:44:15–19:09:40（分片 `r31-clean-*` 生成）；第一次先失败基线运行：19:10:00–19:10:25（发现 3796 用例判别力不足，作废，见 §六）。
  - 测试判别力修复：19:11–19:14（返修分片 + 主会话隔离库复跑）；提交 `902a3a3`：**19:14:49**。
  - 最终干净树证据重跑：**19:14:58–19:40:16**（全部 `r31-clean-*` 为本次生成）；最终先失败基线运行：**19:40:38–19:41:07**。
  - 报告撰写与状态更新：19:41–19:45；结束：**2026-12-23T19:45:00+08:00**。
- 有效工作：**约 90 分钟**（18:15:39 → 19:45:00 跨度 89.4 分钟，含分片等待与主会话验收/复跑；落在 A 基线 60–150 分钟内，低于上界 150 分钟）。
- 机器约束：全程同一时刻至多一个重型命令（Maven 定向/全量、pytest 全量、证据运行均串行）；Maven 堆上限沿用仓库配置，未调高。

### 1.3 证据头与零外网覆盖（R31-4/F-91 修正）

- `r31-clean-evidence-runner.sh` 与 `r31-conn-sampler.py` 为**每一份** `r31-clean-*.txt`（含 `00-worktree`、`98-final`、`99-zero-external-network`、`connections-observed`、`executor-role`、全部测试与脚本日志）写入统一字段：`started`、`git rev-parse HEAD`（必须=S）、`expected source commit S`、`worktree`、`git status --porcelain (before)`、完整 `cmd`（随机口令/哑值按说明脱敏）、`EXIT`、`git status --porcelain (after)`、`finished`。
- 角色脚本步骤直接并入主序列（数据库名 `tradepulse`，V1..V72），不存在 `executor-role-2` 补做步骤；该日志由最后的零外网扫描覆盖。
- `r31-clean-98-final.txt` 在零外网扫描**之前**生成并被扫描覆盖；`r31-clean-99-zero-external-network.txt` 为**最后**生成，扫描其余全部 15 份日志（含 98-final、connections、executor-role、全部测试/AC-7 日志），并在文件内明确声明唯一未扫描的是该扫描文件自身、无其它事后补做日志。
- 先失败证据同样满足统一字段与最后扫描（`r31-fail-first-*`，扫描其余全部日志，唯一例外为其扫描文件自身）。

## 二、是否触及真实凭据 / 真实交易所 / 其它外网（逐项如实）

1. **真实凭据：否。** 未使用、未读取、未回显任何真实 Deepcoin 凭据或用户凭据。仅使用测试哑值 token/key 与本地一次性容器随机口令（口令只存在于运行时环境变量，未写入任何归档日志）。
2. **真实交易所或测试网：否。** 未向 Deepcoin 或任何交易所真实/测试网端点发起请求；未真实下单、未读取真实资金。全部交易所交互指向本地回环替身（`127.0.0.1`）。
3. **其它外网：0 次。** 证据：
   - `r31-clean-99-zero-external-network.txt`：**PASS**；15 份日志逐份 `feishu_send_failed=0`、`feishu_public_host=0`、`throwaway_password_lines=0`、`unexpected_hosts=[]`、统一字段 OK、HEAD=S、前后 porcelain 为空；非回环主机名仅 `javadoc.io`（Mockito 自附加帮助文本）与 `docs.pytest.org`（pytest 警告页脚），已打印命中行。
   - `r31-clean-connections-observed.txt`：1391 次采样，归属本次运行的套接字观测 55992 次全部 loopback，`EXTERNAL=0`，`RESULT: PASS`。
   - `r31-fail-first-99-zero-external-network.txt`：**PASS**；`r31-fail-first-connections-observed.txt` 25 次采样，全部 loopback，`EXTERNAL=0`。
   - 上一轮（第 30 轮）测试外发开关 `tradepulse.alerts.outbound-enabled=false` 与回环替身继续生效。

## 三、R31-1（F-93/F-69，S1）终态零持仓旁路 — PASS

- 修改（`protection.py`）：
  - `_process_protection:6507` 起，**先**把 `status in ("CLOSED","VOIDED")` 分派到 `_handle_terminal_protection`（:6541-6553 之后），再判断 `pos_qty <= 0`；零持仓的终态保护不再先进入零持仓清理路径。
  - `_handle_zero_position:6182` 入口（:6191-6197）：若状态为 `CLOSED/VOIDED` 直接分派 `_handle_terminal_protection`；原「撤 PENDING/OPEN 腿后 `if status in (CLOSED,VOIDED): return`」改为终态分派（:6241-6245），不再无条件 return 跳过 blockers/告警/人工升级。
  - `_book_collected_fills:4239`：新增 `terminal_reopen` 与内部 `_escalate_fill`（:4262-4307）；对 `CLOSED/VOIDED` 行的超卖、入账冲突（`HELD/OVERCLOSE/POSITION_MISSING/OVERFILL`）、入账失败统一走 `_set_manual_review(..., allow_reopen_from_closed=terminal_reopen, clear_closed_at=terminal_reopen, observed_status=protection["status"])`，重开成功写 `naked_alert`，事件 detail 带 `previousStatus/reopenedFrom/closedAt`。
  - `_handle_terminal_protection:3416` 原有「先监控/入账 → blockers 显式重开或 CLOSED 收敛」语义保持并覆盖零持仓分派。
- 新增真实 PG 测试（`test_protection_integration.py`）：
  - `test_protection_terminal_zero_position_live_leg_reopens_not_cancels`（`:5049`，参数化 CLOSED/VOIDED）：`:5080` `legs_cancelled==0`、`:5081` `manual_review==1`、`:5082` `naked_alerts==1`、`:5083-5084` 无撤单/挂单 POST、`:5086-5090` 状态 `MANUAL_REVIEW` / `last_error=TERMINAL_LEGS_UNRESOLVED` / `closed_at is None` / 裸仓字段非空、`:5093` 双腿仍 `OPEN`、`:5100-5106` `leg_reconciled` 重开事件（`previousStatus/reopenedFrom=terminal_status`、`blockers=["OPEN"]`、`fillsBooked=0`）、`:5112` `naked_alert` 1 条。
  - `test_protection_terminal_zero_position_triggered_fill_reopens_oversell`（`:5116`，参数化 CLOSED/VOIDED）：`:5167-5171` `fills_booked=0`、`oversell_detected==1`、`manual_review==1`、`manual_review_skipped==0`、`naked_alerts==1`、`:5173-5177` 状态 `MANUAL_REVIEW` / `last_error=OVERSELL_DETECTED`、`:5181-5182` TRIGGERED 腿保持、`:5184-5191` `oversell_detected` 事件（`legId/fillQty=3/positionRemaining=0/excess=3/previousStatus`）、`:5194-5197` `naked_alert` 1 条。
- 先失败（基线生产代码 + S 测试，`r31-fail-first-python.txt`）：
  - 四条零持仓用例均在基线失败：活腿两条 `:5080` `assert 2 == 0`（`legs_cancelled` 非 0，静默撤腿）；成交超卖两条 `:5169` `assert 0 == 1`（`manual_review` 为 0，超卖被吞）。
  - 新代码上 8 条定向（含 4 条参数化）全部通过：`r31-clean-python-integration.txt` = **94 passed**（`tests/test_protection_integration.py` 整文件）。
- 既有断言：未删除/弱化任何既有 `_handle_terminal_protection` 相关通过断言。

## 四、R31-2（F-84，S2）`_set_manual_review` 并发 REARM 守卫 — PASS

- 修改（`protection.py`）：
  - 新增合法源状态白名单 `_MANUAL_REVIEW_SOURCE_STATUSES`（:190-200）：`PENDING/ATTACHED/TRIGGERED/RETRY_WAIT/RETRY_EXHAUSTED/ALERT_ONLY/FALLBACK_CLOSE/MANUAL_REVIEW`；不含 `ATTACHING`（并发 REARM 新周期），`CLOSED/VOIDED` 仅显式重开。
  - `_set_manual_review:1544`：删除 `observed_status is None` 时自读当前状态的路径；未传快照时锁内 fail-closed，只写 `manual_review_skipped_state_changed`（`observedStatus=None`）并返回 `False`（:1578-1591）；锁内顺序：fail-closed → `CLOSED/VOIDED` 仅显式重开（`allow_reopen_from_closed` 且 `observed_norm == fresh_status`）→ 源状态不在白名单拒绝（:1612）→ `fresh_status != observed_norm` 拒绝。
  - 全部 13 处语义调用点均显式传入 `observed_status`；本次补齐两处：`_attach_missing_legs:3826` 入口取快照（:3840-3846）并在 `INSTRUMENT_SPEC_UNAVAILABLE` 传 `observed_status=protection["status"]`（:3855）；`_cancel_oversized_legs_in_review:4158` 入口取快照（:4173-4180）并在 `OVERSIZED_CANCEL_UNKNOWN` 传 `observed_status=observed_status`（:4227），覆盖 `_cancel_leg` 撤单 HTTP 窗口。
  - `_handle_fallback_filled_on_zero:5736` 同步改为传 `protection["status"]`（调用方快照）而非硬编码。
- 新增/修改真实 PG 测试（`test_protection_integration.py`）：
  - `test_set_manual_review_state_guard_skips_concurrent_rearm`（`:5860`）：保留旧快照并发 REARM 被跳过（`:5948`、`:5968-5993`），并将第 30 轮固化的错误断言 `:5814-5823`「ATTACHING 可被覆盖」修正为 `:5974-5982 is False`、`:5984-5993` 状态保持 `ATTACHING`/`last_error None`/`manual_review 0`/`manual_review_skipped 1`/skipped 事件（`ESCALATE_ATTACHING`）；另加合法源 `ATTACHED` 新快照可升级的段落（`:5995-6017`）保留原测试意图。
  - `test_set_manual_review_without_observed_status_fails_closed`（`:6023`）：未传 `observed_status` 时 `:6031 is False`、状态保持 `ATTACHED`、`last_error None`、`manual_review 0`、`manual_review_skipped 1`、skipped 事件 `observedStatus=None`。
  - `test_attach_missing_legs_spec_unavailable_skips_concurrent_rearm`（`:6096`）：连接 B 先完成 `RETRY_EXHAUSTED → ATTACHING` 的 REARM，连接 A 进入 `_attach_missing_legs`（`spec.tick_sz=None`）→ `:6150` 状态保持 `ATTACHING`、`:6151 last_error is None`、`:6152 manual_review 0`、`:6153 manual_review_skipped 1`、`:6155-6159` skipped 事件 `error=INSTRUMENT_SPEC_UNAVAILABLE`/`observedStatus=ATTACHING`/`freshStatus=ATTACHING`。
  - `test_cancel_oversized_unknown_skips_concurrent_rearm_during_http_window`（`:6162`）：`ALERT_ONLY` 超大活腿撤单经真实 `_cancel_leg` 回环 HTTP 500 窗口期间连接 B 完成 REARM；`:6231` 窗口命中、`:6233-6236` 状态 `ATTACHING`/错误为空/`manual_review 0`/`manual_review_skipped 1`、`:6238` 腿 `CANCEL_UNKNOWN`、`:6242-6245` skipped 事件 `OVERSIZED_CANCEL_UNKNOWN` + `observedStatus=ALERT_ONLY`/`freshStatus=ATTACHING`。
- 先失败（基线生产代码 + S 测试，`r31-fail-first-python.txt`）：
  - `test_set_manual_review_state_guard_skips_concurrent_rearm` 基线 `:5974` `assert True is False`（旧契约覆盖 ATTACHING）。
  - `test_set_manual_review_without_observed_status_fails_closed` 基线 `:6031` `assert True is False`（自读后写入）。
  - `test_attach_missing_legs_spec_unavailable_skips_concurrent_rearm` 基线 `:6150` `AssertionError: assert 'MANUAL_REVIEW' == 'ATTACHING'`（REARM 后被旧调用点覆盖）。
  - `test_cancel_oversized_unknown_skips_concurrent_rearm_during_http_window` 基线 `:6241` `assert 'MANUAL_REVIEW' == 'ATTACHING'`。
  - 新代码 8 条定向全部通过（`r31-clean-python-integration.txt` 94 passed）。

### 4.1 既有断言调整清单（仅 1 条，新契约所必需，保留原意图）

| 测试 | 原断言 | 现断言 | 原因 |
|---|---|---|---|
| `test_set_manual_review_state_guard_skips_concurrent_rearm`（原 `:5814-5823`） | 重新读取 `ATTACHING` 快照后 `_set_manual_review` 返回 True、升级 `MANUAL_REVIEW` | 返回 False、状态保持 `ATTACHING`、`last_error None`、`manual_review_skipped=1`；另用合法源 `ATTACHED` 新快照验证 `is True`（`:5995-6017`） | R31-2 明确要求 ATTACHING 不被覆盖；原断言固化了第 30 轮缺陷 |

其余既有通过断言未删除或弱化。

## 五、R31-3（F-86，S2）跨语言 local-positive `NO_POSITION` — PASS

- 新增场景 11（真实 Java 端点 + 真实 PostgreSQL + 回环替身）：
  - Python 测试 `test_r31_cross_language_no_position_local_positive_marks_view_mismatch`（`test_protection_cross_language.py:1597`）：先走既有真实夹具准备 `FALLBACK_CLOSE` + 本地仓 `0.01`；新增测试包装 `_POST_PROTECTION_ACTION_HOOK`（`:127`、`:136`、`:190-193`）。`logged_protection` 在转发真实保护动作 HTTP **前** 把本交易持仓临时置 0（真实 Spring 端点据此判定无持仓并返回真实 200 `NO_POSITION` 响应），在收到**真实响应后**、返回调用方前恢复原正持仓 `0.01`。未伪造或篡改 HTTP 响应体。
  - 断言（Python）：`:1686-1687` 保护 `MANUAL_REVIEW` / `last_error=POSITION_VIEW_MISMATCH`、`:1689-1691` `closed_at is None`/`fallback_order_id is None`、动作唯一且 `REJECTED`/`error_code=NO_POSITION`/`applied_at is None`/`result.applied=False`/`orderPublicId=None`（`:1696-1704`）、`:1709` `fallback_dispatch_outcome` `code=NO_POSITION`、`:1711-1712` `localPosition == 0.01 > 0`、`:1713` 真实 Java `fallback_no_position=1`、`:1714-1717` 无 `fallback_filled/submitted/failed/closed`、无平仓/兜底新单（仅入场单 + `fills=1`）、再扫保持状态且无新增动作/事件/订单（`:1740-1755`）。
  - Java 测试 `scenario11_noPositionLocalPositive_marksManualReviewViewMismatch`（`ProtectionCrossLanguageContractTest.java:1016-1098`）：`runPytest` 期望真实 URL、`-> 200` 与 `"code":"NO_POSITION"`；`:1037-1042` `MANUAL_REVIEW`/`POSITION_VIEW_MISMATCH`/`closed_at is Null`/`fallbackOrderId is Null`；`:1043-1052` 唯一动作 `REJECTED/NO_POSITION/appliedAt is Null`；`:1066-1071` `fallback_no_position=1`、`fallback_dispatch_outcome=1`、`localPosition>0` 且 =`0.01`、`fallback_filled/submitted/failed/closed=0`；`:1075-1097` 订单 1、意图 1 `FILLED`、成交 1、正持仓 1 行 0.01、4 条 `REJECTED` 止损腿。
- 运行结果：`r31-clean-java-targeted.txt` 中 `ProtectionCrossLanguageContractTest` **11/0/0/0**（原 10 条 + 场景 11，含场景 4 与场景 9 原断言全部保留）；Java 全量 1615/0/0/0。
- 限制（如实）：单库下 Java 与 Python 读取同一 `positions` 表，为避免真实响应被伪造，测试通过受控测试钩子在真实 HTTP 请求窗口临时隐藏并在响应后恢复该持仓，以制造视图分歧；生产代码未加 hook，Java 仍按真实 SQL 判定 `NO_POSITION`。此限制已在测试模块 docstring 与上述说明中披露。原场景 4/9 断言未删除/弱化。
- 先失败：场景 11 依赖 S 的 Python 测试侧钩子与 Java 测试类，无法在基线单独运行（与第 30 轮跨语言场景 8–10 同理）；该分支的行为由基线/新代码定向对比与 `test_admission_api`/`test_protection_integration` 既有单测覆盖。

## 六、R31-4（F-91，S2）证据头、零外网覆盖与报告口径 — PASS

- 本轮**新建**证据脚本（`iterations/031/evidence/`）：
  - `r31-clean-evidence-runner.sh`：统一 `hdr/ftr` 字段；干净 worktree `/tmp/r31-clean`；角色脚本并入主序列（库名 `tradepulse`，V1..V72），**取消**第 30 轮的 `executor-role-2` 补做步骤；`98-final` 在扫描前生成；`99-zero-external-network` 最后生成并扫描除自身外全部 15 份日志，声明唯一例外。
  - `r31-conn-sampler.py`：同等统一头尾字段 + `R31_EXPECTED_S`/`R31_SAMPLER_EXPECTED_BASE`/`R31_SAMPLER_OVERLAY` 记录，输出 `RESULT`/`EXIT`。
  - `r31-fail-first-runner.sh`：基线 `6832d36` 分离 worktree，覆盖 S 的 Python 测试并记录逐文件 SHA-256；生产代码证明为空；统一字段；最后生成零外网扫描。
- 第 30 轮报告口径问题在本报告中的纠正（逐项）：
  1. 不再声称「每份 `r30-clean` 日志统一」或「全部被零外网校验覆盖」——第 30 轮事实为 `00-worktree`/`99-final`/`connections`/`executor-role-2` 字段不全、`executor-role-2` 在扫描后生成（已在 `iterations/030/review-report.md` 记录）；本报告 §1.3 只陈述第 31 轮实际证据。
  2. 本轮证据无任何事后补做日志；全部 15 份扫描覆盖，唯一未扫描为扫描文件自身并在日志内声明。
  3. 关于上一轮 §十 缺 F-92 行与开头「27 项全部关闭」不一致：第 30 轮报告为历史文档不再改写；本轮证据与结论不依赖该表述，F-92 覆盖已由 `r30` 证据与 `r31` Java 全量 1615 复现确认。
  4. **F-79 表述纠正**：第 30 轮报告 `implementation-report.md:137` 的「原始错误保存在事件的 `previousError`，不覆盖 `last_error`」不准确；实际实现（`protection.py:2303-2344`）为：首次升级写入 `last_error=LEG_UNKNOWN_TIMEOUT`，原值保存到事件 `previousError`；后续重复扫描不再覆盖 `last_error` 且不重复写事件。
- 报告口径核对：本报告中所有计数（474/1615/220/94/1496+14 skipped/72 迁移/66 表/5 RESTRICT 等）均来自对 `iterations/031/evidence/` 归档日志的 grep，且与 `99-zero-external-network` 统计一致。

## 七、R31-5 干净树回归、证据与时间预估 — PASS

- 强制顺序：源码/测试提交并推送（`902a3a3`，19:14:49）→ 干净 worktree 重跑全部回归（19:14:58–19:40:16）→ 日志时间戳均晚于提交时间；报告写完后提交并推送。
- 回归结果（全部来自 `iterations/031/evidence/`，同一时刻只有一个重型命令，S=`902a3a3` 干净 worktree）：

| 证据文件 | 步骤与命令 | 结果 | 时间（+0800） |
|---|---|---|---|
| `r31-clean-00-worktree.txt` | HEAD=S、前后 porcelain 空、工具链 symlink、Python 自 worktree 导入、V72/72 迁移 | EXIT=0 | 19:14:58–19:14:59 |
| `r31-clean-java-targeted.txt` | `mvn -o -B -pl tradepulse-bootstrap -Dtest=<33 类> test` | **474/0/0/0**，BUILD SUCCESS（跨语言类 11/0/0/0） | 19:14:59–19:20:51 |
| `r31-clean-java-full.txt` | `mvn -o -B -pl tradepulse-bootstrap test` | **1615/0/0/0**，BUILD SUCCESS（197 类） | 19:20:51–19:31:02 |
| `r31-clean-pg-migrate.txt` | 一次性 `postgres:16-alpine`（host port 32782，`127.0.0.1`），DB `tradepulse`，psql 应用 V1..V72 | **72/72** 应用，66 表，5 个 V72 RESTRICT | 19:31:02–19:31:12 |
| `r31-clean-executor-role.txt` | 原样 `create_runtime_executor_role.sql` + 权限断言（同主序列） | EXIT=0；`position_protections insert=false select=true update=true delete=false`；legs/actions insert/select/update=true delete=false；events insert/select=true update/delete=false；role login=true superuser=false；db connect/schema usage=true；normal_path positions 全 true、orders delete=false；`strategy_allocations update=false` | 19:31:12 |
| `r31-clean-python-unit.txt` | pytest 6 个单测文件（adapter/fake server/executor unit/admission api/deepcoin adapter/scripts unit） | **220 passed** | 19:31:12–19:31:44 |
| `r31-clean-python-integration.txt` | `pytest tests/test_protection_integration.py`（隔离 PG + 回环替身） | **94 passed** | 19:31:44–19:33:37 |
| `r31-clean-python-full.txt` | `pytest -q -rs -p no:cacheprovider`（隔离 PG） | **1496 passed / 14 skipped** | 19:33:37–19:40:13 |
| `r31-clean-ac7-plan.txt` | `ac7_acceptance_check.py --plan` | EXIT=0 | 19:40:13 |
| `r31-clean-ac7-preflight-unconfigured.txt` | 未配置机器 `--preflight` | EXIT=1（6 passed / 7 failed，证明预检非自证） | 19:40:14 |
| `r31-clean-ac7-preflight-testenv.txt` | 回环测试值 `--preflight`（全开关 false） | EXIT=0（13 passed / 0 failed） | 19:40:14 |
| `r31-clean-ac7-rehearsal.txt` | `--rehearsal` | EXIT=0（14 passed / 4 failed 的内置故意损坏样例） | 19:40:14 |
| `r31-clean-ac7-verify-sample.txt` | `--verify scripts/e2e/ac7_acceptance_evidence_sample.json` | EXIT=0（18 passed / 0 failed） | 19:40:14 |
| `r31-clean-connections-observed.txt` | 每秒 TCP 连接采样 | **1391 次采样**；55992 次观测全部 loopback，`EXTERNAL=0`，RESULT PASS | 19:14:59–19:40:15 |
| `r31-clean-98-final.txt` | 最终状态（扫描前生成） | HEAD=S、前后 porcelain 空、全部 EXIT 汇总 | 19:40:16 |
| `r31-clean-99-zero-external-network.txt` | 对全部 `r31-clean-*.txt`（除自身，15 份）扫描 | **RESULT PASS** | 19:40:16 |

- 先失败证据（`r31-fail-first-*`，基线 `6832d36` 生产代码 + S 测试，`WH=/tmp/r31-base`，19:40:38–19:41:07）：
  - `r31-fail-first-00-baseline-worktree.txt`：HEAD=BASE、生产 diff 为空、覆盖文件 SHA-256、overlay porcelain 说明。
  - `r31-fail-first-pg-migrate.txt`：DB `tradepulse` V1..V72 + 角色脚本，EXIT=0。
  - `r31-fail-first-python.txt`：**8 failed in 14.07s**（8 条选择全部在基线失败：4 条零持仓终态、state_guard、without_observed_status、attach_missing_legs、cancel_oversized_unknown；关键失败行见 §三、§四）。
  - `r31-fail-first-connections-observed.txt`：25 次采样，全部 loopback，`EXTERNAL=0`。
  - `r31-fail-first-98-final.txt`、`r31-fail-first-99-zero-external-network.txt`：**RESULT PASS**（扫描全部 `r31-fail-first-*.txt` 除自身）。
- 未运行项及原因：
  - Web 构建/端到端：`apps/web/` 未改，未重跑。
  - 真实交易所/测试网与真实凭据：派工明确排除，AC-7 仍 `UNVERIFIED`。
  - 真实触发单/`clOrdId` 接受性：未验证（文档已标注）。
  - 跨语言测试仅在 JUnit 驱动下运行（`test_protection_cross_language.py` 的场景 1–11）；Python 全量中 14 skipped 含该 11 个跨语言节点 + 3 个既有跳过（`-rs` 原因见 `r31-clean-python-full.txt`）。
- 第 30 轮与第 31 轮对比：Java 定向 473→474、Java 全量 1614→1615（+1 个跨语言场景 11）；Python 单测 220→220、保护集成 87→94（+7 运行项）、Python 全量 1489/13 skipped→1496/14 skipped（+7 passed、+1 skipped 来自场景 11 跨语言节点）。

## 八、修改文件清单与新增测试

- 生产/测试源码（4 个文件，全部在 `allowed_paths`）：
  - `runtime/python/tradepulse_runtime/execution_engine/protection.py`：R31-1 终态分派与 `_book_collected_fills` 显式重开；R31-2 白名单、fail-closed、调用点补 `observed_status`。
  - `runtime/python/tests/test_protection_integration.py`：新增 4 条零持仓终态参数化用例 + 3 条并发守卫用例 + 1 条 fail-closed 用例；修改 1 条既有断言（见 §4.1）。
  - `runtime/python/tests/test_protection_cross_language.py`：新增 `_POST_PROTECTION_ACTION_HOOK` 与场景 11 Python 测试。
  - `tradepulse-bootstrap/src/test/java/com/tradepulse/protection/ProtectionCrossLanguageContractTest.java`：新增 `@Order(11)` 场景 11 Java 测试。
- 批次文档/证据（本轮新建，待随报告提交）：`iterations/031/implementation-report.md`、`iterations/031/evidence/r31-*`（25 个文件，含 3 个脚本与 22 份日志）。
- 未改：Java 生产代码、迁移、`apps/web/`、`docs/superpowers/`、`plan.md`、`iterations/030/` 下历史文档。

## 九、边界、未验证项与风险

- **真实执行仍关闭**：真实执行与两个保护开关默认 false，未授权真实使用；AC-5、AC-6 通过不等于可上线。
- **场景 11 单库限制**：见 §五；生产代码未引入 hook，测试在真实 HTTP 窗口临时隐藏/恢复持仓以制造视图分歧。
- **R31-2 的 3796 调用点竞态**：用例通过「先 REARM 置 ATTACHING 再调用 `_attach_missing_legs`」复现基线缺陷；生产代码入口快照与 fail-closed 已在真实 PG 上验证。
- **连接采样局限**：每秒采样一次，短于采样间隔的连接可能漏采；不观测 UDP/DNS；归属按进程链 cwd。
- **跨语言测试环境**：真实 Spring Boot + Testcontainers PostgreSQL + 回环替身，无真实交易所/测试网。
- **报告措辞**：本报告不重述第 30 轮历史声明；对第 30 轮历史报告的问题以 `iterations/030/review-report.md` 为准；F-79 表述已在 §六 纠正。

## 十、发现逐条状态（第 30 轮 4 项未关闭）

| 发现 | 级别 | 本轮状态 | 修改位置 | 测试与证据 |
|---|---|---|---|---|
| F-93（F-69/F-53 残余） | S1 | **关闭（B 自验）** | `protection.py:6507/6541-6553`、`:6182/6191-6197/6241-6245`、`:4239-4307`、`:3416` | `test_protection_terminal_zero_position_live_leg_reopens_not_cancels`（`:5049`）、`test_protection_terminal_zero_position_triggered_fill_reopens_oversell`（`:5116`）；先失败 4/4；新代码 94 passed |
| F-84 | S2 | **关闭（B 自验）** | `protection.py:190-200`、`:1544/1578/1612`、`:3826/3855`、`:4158/4227`；全部调用点传 `observed_status` | `test_set_manual_review_state_guard_skips_concurrent_rearm`（`:5860`）、`test_set_manual_review_without_observed_status_fails_closed`（`:6023`）、`test_attach_missing_legs_spec_unavailable_skips_concurrent_rearm`（`:6096`）、`test_cancel_oversized_unknown_skips_concurrent_rearm_during_http_window`（`:6162`）；先失败 4/4；新代码 94 passed |
| F-86 | S2 | **关闭（B 自验）** | `test_protection_cross_language.py:127/136/190-193/1597`；`ProtectionCrossLanguageContractTest.java:1016-1098` | 场景 11（真实 Java `NO_POSITION` + Python 响应时本地仓 0.01 → `MANUAL_REVIEW/POSITION_VIEW_MISMATCH`）；Java 定向跨语言 11/0/0/0；Python 集成 94 passed |
| F-91 | S2 | **关闭（B 自验）** | `iterations/031/evidence/r31-clean-evidence-runner.sh`、`r31-conn-sampler.py`、`r31-fail-first-runner.sh`；本报告 §1.3/§六 | `r31-clean-99-zero-external-network.txt`：15 份日志统一字段/HEAD=S/前后 porcelain 空/零外网 **PASS**；`r31-clean-executor-role.txt` 主序列 EXIT=0 并被扫描；`r31-clean-98-final.txt` 在扫描前生成并被覆盖；唯一未扫描为扫描文件自身且已声明 |

未关闭发现：无（B 自验口径）。未验证项与限制见 §九。请 A 独立复核并裁决（尤其 R31-1 终态分派、R31-2 白名单与 fail-closed、场景 11 的真实接缝构造）。

## 十一、后台任务与子代理台账（交接时全部已结束，`PIR-Inflight: []`）

| 编号 | 类型 | 目的与写入范围 | 启动（+0800） | 状态 | 结果与主会话核对 |
|---|---|---|---|---|---|
| T-31-01 | `implementer`（R31-1/R31-2 分片） | `protection.py`、`test_protection_integration.py` | 18:18 | 已回收 | 首次回报：实现完成，定向 30/39 passed；主会话复核 diff 并发现 3796 用例基线判别力不足后发回返修（见 T-31-05） |
| T-31-02 | `implementer`（R31-3 分片） | `test_protection_cross_language.py`、`ProtectionCrossLanguageContractTest.java` | 18:18 | 已回收 | 实现完成并静态检查；主会话验收于 `r31-clean-java-targeted.txt` 复跑跨语言 11/0/0/0 |
| T-31-03 | `implementer`（证据脚本分片） | `r31-clean-evidence-runner.sh`、`r31-conn-sampler.py`、`r31-fail-first-runner.sh` | 18:18 | 已回收 | 脚本落盘并静态检查通过；主会话运行两套 runner |
| T-31-04 | 主会话命令（串行） | 验收定向：Java 定向（474/0/0/0）、Python 保护集成（94 passed）、定向单测（220 passed） | 18:35–18:44 | 已结束 | 见 §三/§四；临时隔离 PG 容器 `tp-r31-main-pg`、`tp-r31-main2-pg` 已删除 |
| T-31-05 | `implementer`（返修 T-31-01 的 3796 用例） | `test_protection_integration.py:6096-6159` | 19:11 | 已回收 | 修正后主会话在隔离库复跑 8 passed；基线复跑见 `r31-fail-first-python.txt` 8 failed |
| T-31-06 | 主会话命令 | 第一次干净树证据运行（S=`58e1b97`）+ 第一次先失败运行 | 18:44–19:10 | 已结束（已被取代） | 干净树全绿，但先失败发现 3796 用例通过（7 failed, 1 passed），据此返修；第一次日志被最终 S 的运行覆盖，不单独保留 |
| T-31-07 | 主会话后台任务 | 最终干净树证据运行（S=`902a3a3`） | 19:14:58 | 已结束（19:40:16） | 见 §七，全量通过、零外网 PASS |
| T-31-08 | 主会话后台任务 | 最终先失败基线运行（BASE=`6832d36`，S=`902a3a3`） | 19:40:38 | 已结束（19:41:07） | 8 failed，零外网 PASS |

## 十二、状态与交付

- 本轮 `state.yaml` 更新为：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 31`、`workspace.current_revision: 902a3a3ac8139ce4d9d3f049d74fee7d073e8789`、`current_dirty_files: []`、`artifacts.repair_prompt: iterations/031/repair-prompt.md`、`artifacts.implementation_report: iterations/031/implementation-report.md`、`artifacts.review_report: iterations/030/review-report.md`，`next_action` 指向 A 独立复核；未往 `history` 自行添加条目。
- 本轮提交并推送：源码 `902a3a3`（已于 19:14 推送）；报告/证据/state 提交见交付提交（推送后核对远端）。
- 执行完成，等待评审。B 不自动开始下一轮。
