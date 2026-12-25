# 实施报告

## 状态
COMPLETED
PIR-Iteration: 32
PIR-Checks: {"R32-1":"PASS","R32-2":"PASS","R32-3":"PASS"}
PIR-Inflight: []
PIR-Evidence: {"R32-1":"evidence/r32-clean-python-integration.txt","R32-2":"implementation-report.md","R32-3":"evidence/r32-clean-99-zero-external-network.txt"}

- 真实终态：COMPLETED（第 32 轮 B 缺陷返修与自验完成，`READY_FOR_REVIEW / IMPLEMENTING`，等待 A 独立复核；不是 A 已验收，不是可上线）。来源：A 第 31 轮评审 `iterations/031/review-report.md`（`CHANGES_REQUESTED`，执行者评分 82/100，F-94 S2 阻断）。
- 任务：`2026-12-13-001-crypto-trade-lifecycle`，第 32 轮（缺陷返修，不扩大范围、不重开新能力）。
- 执行者：B（ZCode 主会话承担 B；源码/测试与证据脚本分片由 `implementer` 子代理按文件实施，范围核对、diff 审读、关键验证复跑与证据运行由主会话亲自完成，属 B 自验）。
- 派工提示词：`iterations/032/repair-prompt.md`（`Prompt status: READY`，`PIR-Iteration: 32`，`PIR-Required: ["R32-1","R32-2","R32-3"]`）。
- 本报告全部源码行号以送审源码提交 S_new `f6700248736cf2458c143d867fabd454375d1db9` 为准；第 31 轮报告更正项的行号以第 31 轮送审源码 `902a3a3ac8139ce4d9d3f049d74fee7d073e8789` 为准；证据位于 `iterations/032/evidence/`。
- **本轮不解锁真实交易**：AC-7 保持 `UNVERIFIED`，真实执行开关与保护开关默认关闭，不授权真实使用，不构成可上线。

## 一、送审范围、Git 与基线

- 仓库：`/root/workspace/projects/trade-pulse`；分支 `features/261213-trend-smc-full-chain`；远端 `origin`。
- 开工前：本地 HEAD 与远端均为 `428cdd09404a69d18c5024621c2f4df10465ce07`（A 第 31 轮评审与第 32 轮派工提交；相对被审源码 `902a3a3` 仅新增 A 评审/派工文档，生产代码一致）；无待拉取提交，无分叉。
- 基线：第 32 轮返修基线为被审源码 S31 = `902a3a3ac8139ce4d9d3f049d74fee7d073e8789`（生产代码与 `428cdd0` 一致）。本轮源码提交 S_new = `f6700248736cf2458c143d867fabd454375d1db9`（2026-12-23T21:17:35+08:00，父提交 `428cdd0`）。
- 源码提交范围：`git diff --numstat 428cdd0 f670024` = **2 files changed, +288 / −29**，全部在 `allowed_paths` 内、无 `pir/` 进入源码提交：
  - `runtime/python/tradepulse_runtime/execution_engine/protection.py`（+163/−22）
  - `runtime/python/tests/test_protection_integration.py`（+125/−7）
- 未改 Java 生产代码、迁移（V71/V72 保持）、`apps/web/`、`docs/superpowers/`、`plan.md`、`iterations/030`/`031` 历史文档、`history`；既有未跟踪文件 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt` 未触碰。

### 1.1 提交、推送与环境

- 源码提交（已推送）：`f6700248736cf2458c143d867fabd454375d1db9` `fix(execution): 持仓保护第32轮返修：周期令牌守卫恢复同周期ATTACHING合法升级与并发REARM防覆盖(PIR 2026-12-13-001 r32 实施)`（2026-12-23T21:17:35+08:00）。
- 推送与远端核对：`git push origin features/261213-trend-smc-full-chain` 成功；`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 与本轮报告提交均指向该源码历史（报告/证据/state 提交在源码之后推送）。
- 证据运行环境：干净 worktree `/tmp/r32-clean`（`git worktree add --detach ... f670024...`），运行前后 `git status --porcelain` 均为空；先失败基线 worktree `/tmp/r32-base`（HEAD=`902a3a3`，仅覆盖 S 的测试文件，porcelain 仅列 `runtime/python/tests/test_protection_integration.py`）；两者在 runner 结束前已删除；`git worktree list` 只剩主检出；`docker ps` 只剩既有 `tradepulse-paper-e2e-pg`（未触碰）；临时容器 `tradepulse-r32-clean-pg`、`tradepulse-r32-base-pg`、`tp-r32-accept-pg`、`tp-r32-accept2-pg` 均已删除。
- 机器约束：同一时刻至多一个重型命令（实施分片期间证据脚本分片只做静态检查；clean runner 与 fail-first 串行；Maven 堆上限沿用仓库配置，未用 `MAVEN_OPTS`/`-DargLine` 调高）。

### 1.2 时间与预估

- A 派工预估：约 **60 分钟（35–100）** 有效工作。
- B 开工：**2026-12-23T20:56:35+08:00**（`state.yaml` 写入 `ITERATING / ITERATING`，`iteration: 32`）；实施分片约 20:57–21:10；主会话验收与隔离 PG 定向验证约 21:10–21:17；源码提交 `f670024`：**21:17:35**。
- 干净树证据运行：**21:17:49–21:43:10**（Java 定向/全量、PG/角色、Python 单测/集成/全量、AC-7、连接采样、98-final、99-零外网）；先失败基线运行：**21:43:47–21:44:06**。
- 报告撰写与状态更新：21:44–21:47；结束：**2026-12-23T21:47:00+08:00**。
- 有效工作：**约 50 分钟**（20:56:35 → 21:47:00 跨度 50.4 分钟；落在 A 基线 35–100 分钟内，低于上界 100）。

## 二、是否触及真实凭据 / 真实交易所 / 其它外网（逐项如实）

1. **真实凭据：否。** 未使用、未读取、未回显任何真实 Deepcoin 凭据或用户凭据。仅使用测试哑值 token/key 与本地一次性容器随机口令（口令只存在于运行时环境变量，未写入任何归档日志；扫描含 `throwaway_password_lines=0`）。
2. **真实交易所或测试网：否。** 未向 Deepcoin 或任何交易所真实/测试网端点发起请求；未真实下单、未读取真实资金。全部交易所交互指向本地回环替身（`127.0.0.1`）。
3. **其它外网：0 次。** 证据：
   - `r32-clean-99-zero-external-network.txt`：**PASS**；最后生成，扫描其余全部 15 份 `r32-clean-*.txt`（唯一未扫描为扫描文件自身且已声明）；逐份 `feishu_send_failed=0`、`feishu_public_host=0`、`throwaway_password_lines=0`、`unexpected_hosts=[]`、统一字段 OK、HEAD=S_new、前后 porcelain 为空；非回环主机名仅 `javadoc.io`（Mockito 自附加帮助文本）与 `docs.pytest.org`（pytest 警告页脚），未请求。
   - `r32-clean-connections-observed.txt`：1396 次采样，归属本次运行的观测 56208 次全部 loopback，`EXTERNAL=0`，`RESULT: PASS`。
   - `r32-fail-first-99-zero-external-network.txt`：**PASS**；扫描其余 5 份 `r32-fail-first-*.txt`（唯一未扫描为自身）；`r32-fail-first-connections-observed.txt` 16 次采样、归属观测 loopback=3、`EXTERNAL=0`、`RESULT: PASS`。
   - 上一轮测试外发开关 `tradepulse.alerts.outbound-enabled=false` 与回环替身继续生效。

## 三、R32-1 F-94（S2，阻断）同周期 `ATTACHING` 合法升级与并发 REARM 周期令牌 — PASS

### 3.1 修改（`runtime/python/tradepulse_runtime/execution_engine/protection.py`）

- 模块顶部注释（`:53-63`）、白名单注释（`:188-195`）与 `_set_manual_review` docstring（`:1550` 起）更新为 R32 周期令牌契约；`ATTACHING` 仍**不**加入静态 `_MANUAL_REVIEW_SOURCE_STATUSES`。
- `_set_manual_review`（`:1550`）新增可选参数 `cycle_token: int | None = None`：
  - 锁内仅当 `cycle_token is not None` 时调用 `_current_cycle_rearm_floor_id(cur, protection_id)` 取当前周期令牌并计算 `cycle_matches`（`:1589-1597`）；
  - 既有分支顺序保持：`observed_status is None` fail-closed（`:1598-1612`）；`fresh_status in ("CLOSED","VOIDED")` 仅显式重开（`:1613-1632`）；
  - 新增 `elif fresh_status == "ATTACHING"` 分支（`:1633-1647`）：仅当 `observed_norm == "ATTACHING"` 且 `cycle_matches` 为真时允许转 `MANUAL_REVIEW`；旧令牌/缺失令牌/状态不一致一律写 `manual_review_skipped_state_changed` 并返回 False；
  - 其他白名单源状态保持既有白名单与 `fresh_status == observed_norm` 守卫；若调用方提供 `cycle_token` 而锁内周期不一致，写 skipped 事件并返回 False（`:1676-1689`）；未提供时保持原行为，避免破坏非扫描辅助调用与既有测试。
- 周期令牌来源：复用既有 `_current_cycle_rearm_floor_id`（`:5540-5554`，最近一条 `action='REARM' AND status='APPLIED'` 动作 id，无则 0）；不使用会被本轮自身更新改变的 `updated_at`。
- 令牌捕获：`_process_protection`（`:6612`）在 `_load_protection` 之后、任何业务写之前捕获 `cycle_token`（`:6629-6635`），随后传给全部扫描处理路径。
- 令牌贯通（函数均新增可选末尾参数 `cycle_token: int | None = None`，沿调用链显式传参）：
  - `_reopen_closed_to_manual_review` `:3368/3397`；`_escalate_terminal_unresolved_legs` `:3425/3466`；`_handle_terminal_protection` `:3477`，并传给 `_monitor_legs` `:3499-3507`、两处 `_reopen_closed_to_manual_review` `:3533/3548`、`:3595/3610`；
  - `_attach_missing_legs` `:3897/3922/3980`（覆盖 `INSTRUMENT_SPEC_UNAVAILABLE` 与 `CLIENT_ORDER_ID_INVALID`）；
  - `_maybe_resize` `:4135/4202`（覆盖 `RESIZE_CANCEL_UNKNOWN`）；
  - `_cancel_oversized_legs_in_review` `:4234/4299`（覆盖 `OVERSIZED_CANCEL_UNKNOWN`）；
  - `_book_collected_fills` `:4318/4359`（`_escalate_fill` 的 `OVERSELL_DETECTED`/`FILL_*` 等路径）；
  - `_monitor_legs` `:4552/4756` → `_book_collected_fills`；
  - `_handle_fallback_filled_on_zero` `:5783/5814`；`_monitor_fallback` `:5836/5890/5909`；
  - `_handle_zero_position` `:6267/6282/6293/6340/6376/6398/6430`（覆盖 `LEGS_UNRESOLVED_ON_ZERO`、`_monitor_legs`、`_monitor_fallback`、`_handle_terminal_protection`、`_handle_fallback_filled_on_zero`）；
  - `_process_protection` 内 `invalid_reason` `:6773`、`_monitor_legs` `:6803`、`_cancel_oversized_legs_in_review` `:6840`、`_maybe_resize` `:6872`、`_attach_missing_legs` `:6903`、`_handle_zero_position` `:6940/:6964`、`_monitor_fallback` `:6948` 等。
- AST 审计：`_set_manual_review` 共 **11 个调用表达式**（`protection.py:3378, 3914, 3972, 4193, 4282, 4346, 5804, 5873, 5895, 6362, 6765`），**11/11** 传入 `cycle_token=cycle_token`；`_handle_retry_exhausted` 不调用 `_set_manual_review`（直接按行锁更新状态），无需令牌。
- 逐路径恢复核对（正常同周期 `ATTACHING` 失败路径）：
  1. `_attach_missing_legs`：`INSTRUMENT_SPEC_UNAVAILABLE`（`:3914-3924`）与 `CLIENT_ORDER_ID_INVALID`（`:3972-3981`）——已恢复；
  2. `_maybe_resize`：`RESIZE_CANCEL_UNKNOWN`（`:4193-4203`）——已恢复；
  3. `_process_protection` `invalid_reason`：`CONTRACT_VALUE_UNAVAILABLE`/`POSITION_DIRECTION_MISMATCH`/`QTY_NOT_INTEGRAL`（`:6765-6775`）——已恢复；
  4. `_handle_zero_position`：`LEGS_UNRESOLVED_ON_ZERO`（`:6362-6378`）——已恢复；
  5. `_book_collected_fills`/`_escalate_fill`：`ATTACHING` 期间触发成交/超卖/入账冲突（`:4346-4360`，经 `_monitor_legs` 贯通）——已恢复；
  6. `_cancel_oversized_legs_in_review`、`_monitor_fallback`、`_handle_fallback_filled_on_zero`、`_reopen_closed_to_manual_review` 等旁路亦传入令牌；并发 REARM 后旧扫描写回仍被令牌不匹配拦截并写 skipped 事件。

### 3.2 新增/调整真实 PG 测试（`runtime/python/tests/test_protection_integration.py`）

- 新增 `test_attach_missing_legs_spec_unavailable_marks_manual_review`（`:6096`）：从 intent `spec_json` 与 `stack.fake.instruments` 移除 `tickSz`，正常 `_scan(fx)`；断言 `status == "MANUAL_REVIEW"`（`:6129`）、`last_error == "INSTRUMENT_SPEC_UNAVAILABLE"`（`:6130`）、`counts["manual_review"] == 1`（`:6131`）、`counts["manual_review_skipped"] == 0`（`:6132`）、无 skipped 事件（`:6133`）、`leg_reconciled` 事件 detail 含该错误（`:6134-6139`）。
- 新增 `test_maybe_resize_cancel_unknown_during_attaching_marks_manual_review`（`:6141`）：先 attach 3 张腿，部分平仓至 2 张，置保护 `ATTACHING`，对止损腿注入 `set_trigger_cancel_behavior("http500", sl["venue_order_id"])`，`_scan(fx)`；断言 `status == "MANUAL_REVIEW"`（`:6191`）、`last_error == "RESIZE_CANCEL_UNKNOWN"`（`:6192`）、`counts["manual_review"] == 1`（`:6193`）、`counts["manual_review_skipped"] == 0`（`:6194`）、腿 `CANCEL_UNKNOWN`（`:6195-6197`）、无 skipped 事件（`:6198`）。
- 重做 `test_attach_missing_legs_spec_unavailable_skips_concurrent_rearm`（`:6201`）：旧扫描在 REARM 前捕获旧令牌 `old_token == 0`（`:6232-6234`），连接 B 完成 APPLIED REARM 落库（`new_token > old_token`，`:6238-6246`），连接 A 以 `cycle_token=old_token` 调用 `_attach_missing_legs`（`:6252-6262`）；断言保护保持 `ATTACHING`（`:6268`）、`last_error is None`（`:6269`）、`manual_review == 0`（`:6270`）、`manual_review_skipped == 1`（`:6271`）、skipped 事件 `error=INSTRUMENT_SPEC_UNAVAILABLE` / `observedStatus=ATTACHING` / `freshStatus=ATTACHING`（`:6273-6277`）。
- 既有守卫用例保留并通过（未修改）：`test_set_manual_review_state_guard_skips_concurrent_rearm`、`test_set_manual_review_without_observed_status_fails_closed`、`test_cancel_oversized_unknown_skips_concurrent_rearm_during_http_window`（`:6280` 起）。

### 3.3 断言/契约调整清单（仅 1 条，已披露）

| 测试 | 原契约（第 31 轮 R31-2） | 新契约（第 32 轮 F-94） | 原因 |
|---|---|---|---|
| `test_attach_missing_legs_spec_unavailable_skips_concurrent_rearm`（S 上 `:6201`） | 「连接 B 先 REARM 置 `ATTACHING`，连接 A 无令牌调用 `_attach_missing_legs` 一律跳过」 | 「旧扫描携带 REARM 前旧周期令牌调用，不得覆盖新周期；REARM 后新周期正常失败应由同周期令牌允许升级」 | 第 31 轮测试把「REARM 后当前周期正常 attach 失败」也当作应跳过，方向与设计契约（`docs/superpowers/specs/2026-12-22-position-protection-design.md:376`）不符；保留原测试意图（并发防覆盖、写 skipped 事件、保持 `ATTACHING`），新增 `old_token`/`new_token` 构造 |

其余既有通过断言未删除/弱化；新增 2 条用例。既有用例 `test_set_manual_review_state_guard_skips_concurrent_rearm` 中「无令牌 `ATTACHING` 最新快照仍被拒、合法源 `ATTACHED` 仍可升级」的控制断言保持不变。

### 3.4 验证结果（B 自验）

- 实施分片：`tests/test_protection_executor_unit.py` 39 passed；隔离 PG 定向 6 条（2 新正向 + 重做并发 + 3 保留守卫）`6 passed, 90 deselected in 7.96s`；`tests/test_protection_integration.py` 全量 `96 passed in 115.19s`。
- 主会话 B 验收（隔离一次性 PG `tp-r32-accept-pg` / `tp-r32-accept2-pg`，运行后删除）：定向 6 条 `6 passed in 6.81s`；`tests/test_protection_executor_unit.py` `39 passed in 0.28s`；`tests/test_protection_integration.py` 全量 `96 passed in 115.38s`。
- 干净树 S_new（`r32-clean-python-integration.txt`）：`96 passed in 116.79s (0:01:56)`，较第 31 轮基线 94 +2（新增 2 条）。
- 先失败（`r32-fail-first-python.txt`，BASE=`902a3a3` 生产代码 + S_new 测试覆盖，`/tmp/r32-base`，生产 diff 为空，测试文件 SHA-256=`246fe195...`）：**`2 failed in 4.55s`**，两条新正向用例均以行为断言失败：
  - `tests/test_protection_integration.py:6129: AssertionError: assert 'ATTACHING' == 'MANUAL_REVIEW'`
  - `tests/test_protection_integration.py:6191: AssertionError: assert 'ATTACHING' == 'MANUAL_REVIEW'`
  - 说明：重做的并发用例 `test_attach_missing_legs_spec_unavailable_skips_concurrent_rearm` 使用了新参数 `cycle_token`，在 BASE 上会因签名不兼容产生 `TypeError` 而非行为断言失败，因此未纳入先失败选择、不以 `TypeError` 冒充基线行为证据；其并发防覆盖断言与 3 条保留守卫用例在新代码 `test_protection_integration.py` 96 passed 中全部通过。

## 四、R32-2 第 31 轮报告口径更正（历史文档未修改）

`iterations/031/implementation-report.md` 为历史文档，未修改；以下为 A 评审 §五 列出的更正项与实际值，本报告及后续报告以此为准：

| 项目 | 第 31 轮报告原表述 | 更正后事实（核对依据） |
|---|---|---|
| 逐文件 diff（`6832d36..902a3a3`） | `protection.py +200/−33`、`test_protection_integration.py +305/−19`、`test_protection_cross_language.py +195/−9`、Java `+83` | 实际 `git diff --numstat`：`protection.py +181/−52`、`test_protection_integration.py +419/−5`、`test_protection_cross_language.py +194/−10`、`ProtectionCrossLanguageContractTest.java +83/−0`；总计 `+877/−67` 正确 |
| `_set_manual_review` 调用点数量 | 「全部 13 处语义调用点」 | 实际 **11 个调用表达式**（`protection.py:3327,3848,3905,4124,4211,4273,5727,5794,5815,6265,6643`；`:1544` 为定义） |
| 先失败 cancel_oversized 断言行 | `:6241` | 实际状态断言 `assert p["status"] == "ATTACHING"` 在 `:6233`（`:6241` 为 `detail = skipped[0]["detail"]`） |
| attach_missing_legs skipped 事件行 | `:6155-6159` | 实际 `len(skipped) == 1` 在 `:6155`，`detail` 字段断言在 `:6156-6159` |
| F-79 `_check_unknown_timeout` 行号 | `protection.py:2303-2344` | 第 31 轮源码 S=`902a3a3` 上实际 `:2334-2414`；语义描述正确 |
| 先失败连接采样（第 31 轮） | 「25 次采样，全部 loopback」 | 日志实际 `samples: 25`，归属观测 `loopback=19`（其余采样无归属 socket），`EXTERNAL=0` |
| 计数与 99 扫描统计 | 「本报告中所有计数……与 `99-zero-external-network` 统计一致」 | `99` 日志只含零外网/统一字段/扫描统计，不含 Java/Python 测试计数；计数应从各测试日志核对 |
| `r31-clean-98-final.txt` 时间 | `19:40:16` | 实际 `started/finished` 均为 `19:40:15`；第 31 轮工作结束 19:45:00 与报告提交 19:45:25 应区分 |
| `_process_protection` 终态分派行 | `:6541-6553 之后`、零持仓 `:6552-6556` | 第 31 轮源码 S 上实际终态分派 `:6543-6551`，零持仓判断 `:6552-6556`；第 32 轮本报告按 S_new 实时行号引用（当前 `_process_protection:6612` 起，`cycle_token` 捕获 `:6634`，终态分派 `:6654-6663`） |

## 五、R32-3 干净树回归、先失败证据与报告 — PASS

### 5.1 干净树回归（`r32-clean-*`，S_new=`f670024`，worktree `/tmp/r32-clean`，统一字段/HEAD=S_new/porcelain 前后为空）

| 证据文件 | 步骤与命令 | 结果 | 时间（+0800） |
|---|---|---|---|
| `r32-clean-00-worktree.txt` | HEAD=S_new、前后 porcelain 空、工具链 symlink、Python 自 worktree 导入、迁移文件 72 个（最新 V72） | EXIT=0 | 21:17:49–21:17:50 |
| `r32-clean-java-targeted.txt` | `mvn -o -B -pl tradepulse-bootstrap -Dtest=<33 类> test` | **474/0/0/0**，BUILD SUCCESS（`ProtectionCrossLanguageContractTest` 11/0/0/0） | 21:17:50–21:23:38 |
| `r32-clean-java-full.txt` | `mvn -o -B -pl tradepulse-bootstrap test` | **1615/0/0/0**，BUILD SUCCESS | 21:23:38–21:33:49 |
| `r32-clean-pg-migrate.txt` | 一次性 `postgres:16-alpine`（`127.0.0.1` 随机 host port），DB `tradepulse`，V1..V72 | **72/72** 应用，66 表，5 个 V72 RESTRICT | 21:33:49–21:33:59 |
| `r32-clean-executor-role.txt` | 原样 `create_runtime_executor_role.sql` + 权限断言（主序列） | EXIT=0；`position_protections insert=false select=true update=true delete=false`；legs/actions `insert/select/update=true delete=false`；events `insert/select=true update/delete=false`；`role login=true superuser=false`；`strategy_allocations update=false` | 21:33:59–21:34:00 |
| `r32-clean-python-unit.txt` | pytest 6 个单测文件（adapter/fake server/executor unit/admission api/deepcoin adapter/scripts unit） | **220 passed** | 21:34:00–21:34:31 |
| `r32-clean-python-integration.txt` | `pytest tests/test_protection_integration.py`（隔离 PG + 回环替身） | **96 passed** | 21:34:31–21:36:28 |
| `r32-clean-python-full.txt` | `pytest -q -rs -p no:cacheprovider`（隔离 PG） | **1498 passed / 14 skipped** | 21:36:28–21:43:08 |
| `r32-clean-ac7-plan.txt` | `ac7_acceptance_check.py --plan` | EXIT=0 | 21:43:08 |
| `r32-clean-ac7-preflight-unconfigured.txt` | 未配置机器 `--preflight` | EXIT=1（6 passed / 7 failed，证明预检非自证） | 21:43:08 |
| `r32-clean-ac7-preflight-testenv.txt` | 回环测试值 `--preflight`（全开关 false） | EXIT=0（13 passed / 0 failed） | 21:43:08 |
| `r32-clean-ac7-rehearsal.txt` | `--rehearsal`（内置 good 样例须通过、corrupted 样例须拒绝） | EXIT=0；good `18 passed/0 failed`；corrupted `14 passed/4 failed`（内置故意损坏） | 21:43:08 |
| `r32-clean-ac7-verify-sample.txt` | `--verify scripts/e2e/ac7_acceptance_evidence_sample.json` | EXIT=0（18 passed / 0 failed） | 21:43:08–21:43:09 |
| `r32-clean-connections-observed.txt` | 每秒 TCP 连接采样 | **1396 次采样**；观测 56208 次全部 loopback，`EXTERNAL=0`，RESULT PASS | 21:17:50–21:43:09 |
| `r32-clean-98-final.txt` | 最终状态（扫描前生成） | HEAD=S_new、前后 porcelain 空、全部 EXIT 汇总 | 21:43:10 |
| `r32-clean-99-zero-external-network.txt` | 对除自身外全部 15 份 `r32-clean-*.txt` 扫描 | **RESULT PASS** | 21:43:10 |

### 5.2 先失败基线（`r32-fail-first-*`，BASE=`902a3a3` 生产代码 + S_new 测试覆盖，`/tmp/r32-base`）

- `r32-fail-first-00-baseline-worktree.txt`：HEAD=BASE=`902a3a3`（生产代码与 `428cdd0`/S31 一致）；覆盖测试文件 SHA-256 记录；`git diff --stat HEAD -- <PROD>` 为空（生产代码未被覆盖）；porcelain 仅 ` M runtime/python/tests/test_protection_integration.py`（overlaid 差异）；EXIT=0。
- `r32-fail-first-pg-migrate.txt`：DB `tradepulse` V1..V72 + 角色脚本，EXIT=0。
- `r32-fail-first-python.txt`：**`2 failed in 4.55s`**，两条新正向用例在基线均以行为断言失败（`:6129` 与 `:6191` 均为 `assert 'ATTACHING' == 'MANUAL_REVIEW'`），`EXIT=1` 按预期记录。
- `r32-fail-first-connections-observed.txt`：16 次采样、归属观测 loopback=3、`EXTERNAL=0`、RESULT PASS。
- `r32-fail-first-98-final.txt`、`r32-fail-first-99-zero-external-network.txt`：扫描 5 份日志（除自身）全部通过，`RESULT PASS`。
- 未纳入先失败选择：重做的并发用例含新关键字参数，BASE 上会是签名 `TypeError` 而非行为失败；按评审要求不以签名错误冒充基线行为证据，改由新代码 96 passed 覆盖。

### 5.3 未运行项、限制与对比

- 未运行 Web 构建/端到端：`apps/web/` 未改。
- 未运行真实交易所/测试网与真实凭据：派工明确排除，AC-7 仍 `UNVERIFIED`。
- 未验证真实触发单/真实 `clOrdId` 接受性（文档已标注）；跨语言测试仅在 JUnit 驱动下运行（`test_protection_cross_language.py` 场景 1–11），Python 全量 14 skipped 含该 11 个跨语言节点 + 3 个既有跳过（`-rs` 原因见 `r32-clean-python-full.txt`）。
- 第 31 轮与第 32 轮对比：Java 定向 474→474、Java 全量 1615→1615（本轮改 Python，Java 回归复跑确认未退化）；Python 单测 220→220、保护集成 94→96（+2 新增）、Python 全量 1496/14 skipped→1498/14 skipped（+2 passed）。
- 限制：周期令牌依赖 Java REARM 动作行以 `action='REARM' AND status='APPLIED'` 记入 `protection_actions`（现有 Java 行为；`_simulate_concurrent_rearm` 与 `_current_cycle_rearm_floor_id` 既有测试已覆盖）；`_handle_retry_exhausted` 与 `_check_unknown_timeout` 直接按行锁写状态、不走 `_set_manual_review`，保持既有契约，不在本轮范围。

## 六、修改文件与新增测试

- 生产/测试源码（2 个文件，全部在 `allowed_paths`）：
  - `runtime/python/tradepulse_runtime/execution_engine/protection.py`：R32-1 周期令牌参数、`ATTACHING` 条件分支、`_process_protection` 捕获与调用链贯通。
  - `runtime/python/tests/test_protection_integration.py`：新增 2 条正向真实 PG 用例；重做 1 条并发用例（见 §3.3）。
- 批次文档/证据（本轮新建，随报告提交）：`iterations/032/implementation-report.md`、`iterations/032/evidence/r32-*`（25 个文件：3 个脚本 + 22 份日志）。
- 未改：Java 生产代码、迁移、`apps/web/`、`docs/superpowers/`、`plan.md`、`iterations/030`/`031` 历史文档、历史 `history`。

## 七、边界与风险

- **真实执行仍关闭**：真实执行与保护开关默认 false，未授权真实使用；AC-5、AC-6 通过不等于可上线。
- **先失败覆盖边界**：两条正向用例已在 BASE 上行为失败；并发用例因新签名未做 BASE 行为对比（其旧令牌语义与 3 条保留守卫在新代码集成全量中验证）。
- **连接采样局限**：每秒采样一次，短于采样间隔的连接可能漏采；不观测 UDP/DNS；归属按进程链 cwd。
- **跨语言环境**：真实 Spring Boot + Testcontainers PostgreSQL + 回环替身，无真实交易所/测试网。
- **报告口径**：第 31 轮报告为历史文档不改写；本报告 §四列出的更正值与 A 评审 §五一致，本轮自身计数/行号/时间均来自 S_new 证据日志与 `git diff --numstat` 实测。

## 八、后台任务与子代理台账（交接时全部已结束，`PIR-Inflight: []`）

| 编号 | 类型 | 目的与写入范围 | 启动（+0800） | 状态 | 结果与主会话核对 |
|---|---|---|---|---|---|
| T-32-01 | `implementer`（F-94 分片） | `protection.py`、`test_protection_integration.py` | 约 20:57 | 已回收 | 完成周期令牌与 2 新 + 1 重做用例；分片自验 39 unit + 6 定向 + 96 集成 passed；主会话核对 diff/行号并复跑 |
| T-32-02 | `implementer`（证据脚本分片） | `iterations/032/evidence/r32-clean-evidence-runner.sh`、`r32-conn-sampler.py`、`r32-fail-first-runner.sh` | 约 20:58 | 已回收 | 纯重命名适配（与 r31 脚本对 r31→r32 替换逐字节一致）；`bash -n`/`py_compile` 通过，无 r31 残留 |
| T-32-03 | 主会话命令（串行） | 隔离 PG 定向验收：6 F-94/守卫用例、`test_protection_executor_unit.py`、`test_protection_integration.py` 全量 | 约 21:10–21:17 | 已结束 | 6 passed / 39 passed / 96 passed；临时容器 `tp-r32-accept-pg`、`tp-r32-accept2-pg` 已删除 |
| T-32-04 | 主会话后台任务 | 干净树证据 runner（S_new=`f670024`） | 21:17:49 | 已结束（21:43:10） | 16 份 clean 日志全通过/按预期；零外网 PASS；临时容器/worktree 清理 |
| T-32-05 | 主会话命令 | 先失败基线 runner（BASE=`902a3a3` + S_new 测试） | 21:43:47 | 已结束（21:44:06） | 2 failed（行为断言）/ 4.55s；零外网 PASS |

## 九、状态与交付

- 本轮 `state.yaml` 更新为：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 32`、`workspace.current_revision: f6700248736cf2458c143d867fabd454375d1db9`、`current_dirty_files: []`、`artifacts.repair_prompt: iterations/032/repair-prompt.md`、`artifacts.implementation_report: iterations/032/implementation-report.md`、`artifacts.review_report: iterations/031/review-report.md`，`next_action` 指向 A 独立复核；未往 `history` 自行添加条目。
- 本轮提交并推送：源码 `f670024`（已于 21:17 推送）；报告/证据/state 提交见交付提交（推送后核对远端）。
- 执行完成，等待评审。B 不自动开始下一轮。
