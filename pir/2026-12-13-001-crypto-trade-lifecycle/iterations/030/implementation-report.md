# 实施报告

## 状态
COMPLETED
PIR-Iteration: 30
PIR-Checks: {"R30-1":"PASS","R30-2":"PASS","R30-3":"PASS","R30-4":"PASS","R30-5":"PASS","R30-6":"PASS","R30-7":"PASS","R30-8":"PASS"}
PIR-Inflight: []

- 真实终态：COMPLETED（第 30 轮 B 缺陷返修与自验完成，`READY_FOR_REVIEW / IMPLEMENTING`，等待 A 独立复核；不是 A 已验收，不是可上线）。A 第 29 轮的 27 项发现 F-66..F-92 逐条状态见 §十（B 自验全部关闭；方案取舍、覆盖边界与评审所述事实的出入见 §十一，请 A 裁决）。
- 任务：`2026-12-13-001-crypto-trade-lifecycle`，第 30 轮（**缺陷返修**，不扩大能力范围）。来源：A 第 29 轮评审 `iterations/029/review-report.md`（`CHANGES_REQUESTED`，执行者评分 64/100）。
- 执行者：B（ZCode 主会话承担 B；源码由 `implementer` 子代理按文件分片实施，范围核对、diff 审读、验收返工与全部关键验证的复跑由主会话亲自完成，属 B 自验）。**执行方式的如实说明**：实施中途子智能体所用模型的周配额耗尽（10:10–11:03 阻塞，见 §十七）；恢复后 Python 执行器分片的接手子智能体再次停摆，该分片剩余的审计、补齐与验证由主会话亲自完成。以上均属 B 自验，不是 A 的独立证据。
- 派工提示词：`iterations/030/repair-prompt.md`（`Prompt status: READY`，`PIR-Iteration: 30`，`PIR-Required: ["R30-1".."R30-8"]`）。
- 本报告全部行号以送审源码提交 S `12fee0db24b1a310d308921e87c76edaffe6280a` 为准；证据位于 `iterations/030/evidence/`。
- **本轮不解锁真实交易**：AC-7 保持 `UNVERIFIED`，真实执行开关与两个保护开关默认关闭，不授权真实使用，不构成可上线。

## 一、送审范围、Git 拉取与基线

- 仓库：`/root/workspace/projects/trade-pulse`；分支 `features/261213-trend-smc-full-chain`；远端 `origin`。
- 开工前拉取：拉取前 HEAD `7c18d4cceaa4da8b76eadf698de097c725c9b9fe`（B 第 29 轮报告提交）。`git fetch` 发现本地落后 1 个提交、无本地独有提交，按 `git merge --ff-only FETCH_HEAD` 快进到 `67e234561f5650233daecae0e2ac429cfce75943`（A 第 29 轮评审 `CHANGES_REQUESTED` 与第 30 轮返修派工；2026-12-23 08:32 +0800）。新增提交只改 `pir/` 下 3 个文件（`iterations/029/review-report.md`、`iterations/030/repair-prompt.md` 新增，`state.yaml`），不涉及源码。拉取后 `git ls-remote` 与本地 HEAD 一致。拉取后重读 `state.yaml`、本提示词、`iterations/029/review-report.md`（§四 F-66..F-92）、`iterations/029/implementation-report.md`、`iterations/029/repair-prompt.md` 与涉及源码。
- 被审源码 `3036322e619f3a6ec0eb1f7fe1a4ce140f2fd14d` 已在基线历史中，直接在其上返修。本轮的「基线」指 S 的父提交 `67e234561f5650233daecae0e2ac429cfce75943`（§9.2 的先失败证据在它上面运行）。
- **源码提交 S**：`12fee0db24b1a310d308921e87c76edaffe6280a`（`fix(execution): 持仓保护第30轮返修：取消闩锁、兜底冲突上限、告警出站开关、准入分类与跨语言故障场景(PIR 2026-12-13-001 r30 实施)`；2026-12-23 12:36:46 +0800 提交，12:37:01 +0800 推送）。推送后 `git rev-parse HEAD`、`git rev-parse @{u}`、`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 三者一致。提交前 `git fetch` 确认远端未前进。提交只含 39 个源码/测试/文档文件，不含 `pir/`。
- **报告/证据/state 提交**：本文件所在的 `docs(pir)` 提交（提交后无法在文件内自述其 SHA；`git log -1 --format=%H -- pir/2026-12-13-001-crypto-trade-lifecycle/iterations/030/implementation-report.md` 即是）。
- **工作区剩余改动**：无。仅既有未跟踪文件 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`（第 13 轮遗留，未触碰）。
- **数据库**：本轮无新增迁移，V1..V72 未改动（`git diff --stat 67e2345 12fee0d -- tradepulse-bootstrap/src/main/resources/db/migration` 为空）。非迁移的脚本改动只有 `tradepulse-bootstrap/scripts/create_runtime_executor_role.sql`（F-75 收紧执行器权限）。
- **文档**：`docs/superpowers/specs/2026-12-22-position-protection-design.md`、`docs/superpowers/api/2026-12-22-position-protection-api.md`、`docs/superpowers/specs/2026-12-22-ac7-acceptance-checklist.md` 按最终代码对齐（取消闩锁、兜底等待码与冲突上限、告警外发开关、执行器最小权限、保护开关与真实执行主开关的关系、AC-7 脚本的三个实盘开关检查）；文首标注「待 A 独立评审」，AC-7 仍 `UNVERIFIED`。

### 1.1 修改文件（S 相对基线：39 个文件，+7000 / −376）

| 范围 | 文件 | 内容 |
|---|---|---|
| Java 主代码与配置（14） | `alert/service/AlertDispatcher.java`、`FeishuAppClient.java`、`FeishuWebhookClient.java`；`paper/service/PaperService.java`、`PaperPositionService.java`；`protection/dto/ProtectionView.java`、`repo/PositionProtectionRepository.java`、`service/PositionProtectionActionExecutor.java`、`PositionProtectionCloseSupport.java`、`PositionProtectionQueryService.java`、`PositionProtectionRules.java`；`strategy/service/StrategyService.java`；`trade/service/TradeTaskService.java`；`resources/application.yml` | 取消闩锁与覆盖判定、`CLOSE_CANCEL_IN_FLIGHT`、allowedActions 收敛、策略删除守卫、告警外发总开关 |
| Java 测试（9）+ 测试配置 | 新增 `alert/AlertOutboundDisabledInTestsTest.java`（211 行）、`protection/PositionProtectionCancelLatchConcurrencyIntegrationTest.java`（192 行）；修改 `PositionProtectionApiIntegrationTest.java`、`ProtectionCrossLanguageContractTest.java`、`DeepcoinMigrationSmokeTest.java`、`RealExecutionFixtureService.java`、`AlertChannelConfigEncryptionApiTest.java`、`AlertChannelKindApiTest.java`、`AlertDispatcherUnsupportedKindTest.java`；`src/test/resources/application.properties` | 见 §十二 |
| 角色脚本 | `tradepulse-bootstrap/scripts/create_runtime_executor_role.sql` | `position_protections` 撤销 INSERT |
| Python 执行器（4） | `execution_engine/protection.py`（+1318）、`admission_api.py`（+306）、`main.py`（+19）、`deepcoin.py`（+5，仅文档字符串） | 见 §三～§六 |
| Python 测试（6） | `test_protection_integration.py`（+1676）、`test_protection_cross_language.py`（+577）、新增 `test_r30_seam_http.py`（515 行）、`test_admission_api.py`（+303）、`test_r29_scripts_unit.py`（+297）、`test_protection_executor_unit.py`（+83） | 见 §十二 |
| 脚本 | `scripts/e2e/ac7_acceptance_check.py`（+268） | F-88/F-89/F-90/F-83 |
| 文档（3） | 上述三份 `docs/superpowers` 文档 | 对齐实现 |

### 1.2 时间与约束

- 开工：2026-12-23 09:19:26 +0800（接手核验与拉取完成即起算）。结束：2026-12-23 14:00:00 +0800（证据核对与报告定稿完成、交付提交之前）。
- 有效工作：**228 分钟** = 总跨度 281 分钟 − 阻塞等待 53 分钟（10:10–11:03，子智能体模型周配额耗尽；其间主会话只做只读核对与测试复跑，未改源码）。
- 预估与实际：A 基线「约 150 分钟（90–240）」。B 开工预估「约 330 分钟（240–420）」，在派发第一个实施分片前记录，理由：① 27 项发现横跨 Java 保护域、Python 执行器状态机、内部接口契约、跨语言测试与脚本，6 项 S1 状态机旁路各需先写失败测试（真实 PG + 替身）再改；② F-66/F-67、F-73/F-78、F-74 的方案需先跨 Java/Python 两侧统一，再按文件分片；③ 本机 Maven 串行，Java 定向与全量不可与其它重型命令并行；④ 跨语言场景依赖 Java 与 Python 两侧改完后的第二阶段。实际 228 分钟，低于 B 预估，落在 A 的区间（90–240）内；B 修正上界 420 未超过 A 上界的 2 倍（480），未触发中断说明。
- 机器约束：全程同一时刻最多一个重型命令（Maven、pytest 全量、证据运行一律串行）；Maven 堆上限沿用仓库 `.mvn/jvm.config` 与 surefire `argLine`，未调高。

### 1.3 证据环境（F-91）

- 干净 worktree：`git worktree add --detach /tmp/r30-clean 12fee0d…`。每份 `r30-clean-*` 日志头记录 `git rev-parse HEAD`（= S）、预期 S、worktree 位置、运行**前后**的 `git status --porcelain`（均为空）、实际完整命令与起止时间；全部时间戳晚于 S 的提交时间 12:36:46。
- gitignore 工具链：干净检出没有 `runtime/python/.venv` 与 `apps/web/node_modules`。运行器在 worktree 内建 `.venv` 实目录，其条目（`bin`、`lib`、`pyvenv.cfg` 等）符号链接到主检出的 venv——**只借用解释器与第三方包**；`tradepulse_runtime` 一律从 worktree 导入（`r30-clean-00-worktree.txt` 打印了导入路径；跨语言测试从 `user.dir` 找仓根，并把 `PYTHONPATH` 与子进程工作目录设为 worktree 的 `runtime/python`）。`apps/web/node_modules` 符号链接到主检出（本轮 Web 未改，未使用）。两者均被 git 忽略，porcelain 保持为空。`r30-clean-00-worktree.txt` 还列出了运行器继承到的、可能影响结果的环境变量名（无）。
- Maven 离线（`-o`）。隔离数据库：Python 套件用一次性容器 `tradepulse-r30-py-pg-clean`（`postgres:16-alpine`，发布在 `127.0.0.1` 的一个由 Docker 在启动时分配的端口上，本轮为 32769），迁移用 psql 从 worktree 的迁移文件逐个应用（`r30-clean-pg-migrate.txt`）；Java 用 Testcontainers。容器口令为运行时随机值，不写入任何文件，日志头写作 `<redacted test-only password>`。
- 归档时的替换（F-91）：本轮证据日志**不做事后替换**。唯一的脱敏发生在运行器写日志头时：`r30-clean-ac7-preflight-testenv.txt` 的命令行把 `PG_DSN` 口令写作 `<redacted>`、两个哑值环境变量写作 `<test-value>`；真实命令里的两个哑值是运行器脚本里的固定占位串（`r30-clean-evidence-runner.sh` 随证据归档，可核对），不是任何系统的凭据。零外网校验文件逐份统计了「含一次性数据库口令的行数」。
- 运行方式：一个运行器脚本串行执行全部步骤（`r30-clean-evidence-runner.sh`，13:12:43–13:37:56）。随证据归档的另有两个脚本与一个只读采样器——`r30-executor-role-rerun.sh`（§9.1 第 6 行的补做步骤）、`r30-fail-first-runner.sh`（§9.2）与 `r30-conn-sampler.py`（TCP 连接采样，两个运行器都用它；干净树运行之后给它加了一个只影响摘要标题的参数 `R30_SAMPLER_LABEL`，供先失败运行区分标题，采样与归属逻辑未变）。

## 二、是否触及真实凭据 / 真实交易所 / 其它外网（逐项如实）

1. **真实凭据：否。** 未使用、未读取、未回显任何真实 Deepcoin 凭据或用户的其它凭据。全部验证使用 Testcontainers / 本地一次性容器（口令运行时随机生成，不写入任何文件）与哑值 token。上一轮（第 29 轮）的 `r29-clean-java-targeted.txt` 与 `r29-clean-java-full.txt` 各有 12 行含准入响应体里的测试用短期 permit token（一次性测试上下文的值，非真实凭据），来源是跨语言测试打印了准入响应原文；本轮已脱敏（F-87），本轮干净树日志中的统计见 §九.1。
2. **真实交易所或测试网：否。** 没有向 Deepcoin 或任何交易所的真实/测试网端点发出任何请求——未真实下单、未读取真实资金，也没有调用任何设置杠杆/保证金模式/持仓模式/划转等写接口。所有交易所交互都指向本地回环替身（Java `DeepcoinTestServer`、Python `deepcoin_fake_server.py --control-api`、标准库 `ThreadingHTTPServer`）；Maven 以 `-o` 离线运行。仓库默认配置里真实执行开关与两个保护开关为关闭；测试只在指向回环替身的测试上下文里用测试属性显式打开它们，不改变任何默认值或部署配置。
3. **其它外网。**
   - **本轮全部测试与回归：0 次外网访问。** 证据三层：
     - (a) **日志扫描**（`r30-clean-zero-external-network.txt`）：逐份统计飞书发送失败消息、飞书公网域名、日志文本中每个 http(s) 地址的主机名、含一次性数据库口令的行数。结果：每份日志的飞书外发行与飞书公网域名均为 0，口令行 0；出现的主机名只有 `127.0.0.1` 和两处工具帮助文本（Mockito 自附加提示里的 `javadoc.io`、pytest 警告汇总页脚里的 `docs.pytest.org`），校验文件逐条打印了命中行，`RESULT: PASS`。
     - (b) **连接采样**（`r30-clean-connections-observed.txt`）：回归期间每秒一次列出已建立/正在建连的 TCP 连接，按进程链的工作目录归属到本次运行，并对端地址分类。结果：1381 次采样（13:12:44–13:37:55，覆盖 Java 两套件、Python 三套件与脚本步骤）；归属到本次运行的套接字观测 55930 次，全部是回环连接，外网 0 次。基线上的「先失败」证据运行（§9.2）同样接了采样器：172 次采样，本次运行套接字观测 644 次全部回环，外网 0 次。
     - (c) **结构性保证**：测试配置 `tradepulse.alerts.outbound-enabled=false`（`src/test/resources/application.properties:17`），`AlertDispatcher`/`FeishuWebhookClient`/`FeishuAppClient` 在关闭时不发任何请求（`AlertOutboundDisabledInTestsTest` 以回环计数服务断言请求数为 0）；原先写入哑值公网 webhook 的测试改为回环地址并清理渠道；其余 HTTP 客户端在测试中全部指向回环替身。
   - **如实披露历史——上一轮及更早轮次发生过飞书哑值 webhook 请求，不止一次。** 批次证据中含 `飞书发送失败` 的 Java 全量日志共 16 份：第 3 轮 `r3-1-java-full-suite.txt` 578 行；第 17 轮 578；第 18 轮 609；第 19 轮 628 与 659；第 20 轮 639 与 639；第 21 轮 649；第 22 轮 689；第 23 轮 678；第 24 轮 689；第 25 轮 769；第 26 轮 809；第 27 轮 808；第 28 轮 819；**第 29 轮 839**。全部证据日志出现过的飞书地址只有 `https://open.feishu.cn/open-apis/bot/v2/hook/it-abc123`（77 行）与 `…/it-upd456`（330 行），另有早期轮次归档时打码的 `***MASKED***`（73 行）；均为哑值 webhook、HTTP 400，无凭据、无交易数据。第 29 轮日志细分（`r29-clean-java-full.txt`，9675 行）：`400 Bad Request` 778 行、`I/O error … Closed by interrupt` 61 行；线程 `scheduling-2` 669 行、`main` 170 行；`r29-clean-java-targeted.txt` 为 0 行。第 29 轮实施报告写的「未触及真实网络=否」与证据不符，**此处更正**：第 29 轮的回归确实向 `open.feishu.cn` 发出过 839 次哑值请求。
   - **根因**（只读排查 T-20，主会话复核）：`FeishuWebhookClient`、`FeishuAppClient`（基址硬编码 `https://open.feishu.cn/open-apis`）与 `AlertDispatcher`（每渠道最多 5 次重试）均无启停开关；`AlertChannelConfigEncryptionApiTest` 经 API 把哑值渠道写进共享的 Testcontainers 库且不清理；随后 `OrderAlertPoller`/`SignalAlertPoller`/`PositionRiskMonitor`（`@Scheduled`，默认 30 秒）与若干 API 测试发布告警，每条事件 2 渠道 × 5 次。仓库默认（非测试）配置中没有任何 webhook 地址。
   - **测试进程之外（如实说明，便于 A 判断证据边界）**：连接采样同时观察到本机其它进程的外网连接——云厂商主机代理、SSH、另一个项目的常驻服务、本会话自己的模型 API 客户端，以及两个此前就在运行的 trade-pulse 常驻 Java 进程（12 月 20 日、21 日启动，分别运行第 19 轮验收 jar 与主检出的 jar，工作目录在主检出）。它们不属于 trade-pulse 的测试进程，采样文件按进程名列出（对端地址与工作目录有意省略，不把无关的基础设施地址写进仓库）。另观察到本机有一个此前就在运行的 `vite preview --host 0.0.0.0 --port 5173`（来自另一检出 `trade-pulse-deploy`），不是本轮启动，未触碰。

## 三、R30-1：全平置位与生命周期状态机旁路（F-66..F-71）— PASS

### F-66 `/orders` CLOSE 全平置位 — 关闭（覆盖边界见 §十一.6）
- 修改：`PaperService.java:882-893`（CLOSE 意图在桶门之后取 `trade_tasks` 行锁，锁序与 `disable`、保护动作执行器一致）、`:1010-1015`（真实提交意图建立后在锁内调用统一置位 helper）；helper `PositionProtectionCloseSupport.java:250`（total = 该任务该账户该标的该方向 quantity>0 的持仓合计，openClose = 同任务同方向 eligible 在途平仓单的未成交量合计，仅 openClose ≥ total 才置位，部分平仓不置位）；`PositionProtectionRepository.java:49-65` `markCancelRequestedForDirection`（按方向批量写，已置位不覆盖）。
- 测试：`PositionProtectionApiIntegrationTest.f66_postOrdersClose_fullSetsCancelRequested_partialDoesNot`（`:2173`）。关键断言：部分平仓 `:2195-2196` `cancel_requested_at` 为 null；全平 `:2215-2216` 非空；并覆盖未显式给方向/开平、由持仓推断为 CLOSE 的多单（`:2238-2241`）。
- 先失败：基线在 `:2216` 失败（全平后 `cancel_requested_at` 仍为 null）。

### F-67 同事务多行全平置位 — 关闭
- 修改：判定改为覆盖合计（同 F-66 helper，不再看「其它行 quantity>0」）；`PaperPositionService.java:213-224`（逐仓平仓入口）；`TradeTaskService.java:1116-1126`（`disable(closePositions=true)` 整批平仓单建完后按方向统一置位一次，覆盖不同 allocation 的行）。并发：后到事务在任务行锁上等先到事务提交后再计算合计。
- 测试：`f67_multiRowDisableWithClose_twoRowsAndThreeRows_setsCancelRequested`（`:2248`），两行 `:2261-2262`、三行 `:2279-2280` 均置位；`f67_sequentialPerPositionClose_twoRowsSetsOnSecond_onlyOneLeavesNull`（`:2284`），第一行平仓后 `:2302-2303` 为 null，第二行平仓后 `:2314-2315` 置位；新增类 `PositionProtectionCancelLatchConcurrencyIntegrationTest.concurrentTwoRowFullClose_bothCommitted_setsCancelRequested`（`:133`），双线程各自独立事务对两行各下一张全平单，置位 `:186-187`，替身写请求 0（`:188`）。
- 先失败：基线 `:2262`、`:2315`、`:187` 失败。

### F-68 零持仓不忽略在途 APPLIED 兜底单 — 关闭（取舍见 §十一.2）
- 修改：`protection.py:5524` `_emit_fallback_in_flight_on_zero_alert`、`:5587` `_handle_fallback_filled_on_zero`，由 `_handle_zero_position`（`:6066`）与 `_monitor_fallback`（`:5639`）接入：零持仓时存在 APPLIED 且订单/意图非终态的兜底动作 → 保持 `FALLBACK_CLOSE`、发 `naked_alert`（reason `FALLBACK_IN_FLIGHT_ON_ZERO`），不 CLOSED、不发 `fallback_filled`；随后订单以未成交终态结束 → 按无成交证据收尾（`closed` 事件 `positionClosedBy=OTHER`）；在已观测到零持仓**之后**才成交 → `MANUAL_REVIEW`/`FALLBACK_FILLED_ON_ZERO` + 事件 `fallback_filled_on_zero`。
- 测试：`test_protection_zero_position_in_flight_applied_fallback_keeps_fallback_then_terminal`（`:4762`，`closed=0` `:4772`、`fallback_filled=0` `:4773`、状态 `FALLBACK_CLOSE` `:4775`、告警 1 条 `:4782-4783`）；`…then_filled_marks_manual_review`（`:4816`，`:4840-4846`）；`test_protection_zero_position_fallback_close_without_fill_evidence_closes_other`（`:4863`，`:4884-4891`）。

### F-69 历史 CLOSED 分支不得静默清理 — 关闭
- 修改：`_handle_terminal_protection`（`:3372`，CLOSED 分支 `:3386-3491`）先查持仓与腿：持仓 >0 且腿非全终态 → 重开为 `MANUAL_REVIEW`/`TERMINAL_LEGS_UNRESOLVED` 并持续裸仓告警，不撤腿、不清 `naked_since`；全部腿终态但仍有持仓 → `MANUAL_REVIEW`/`CLOSED_WITH_OPEN_POSITION`；TRIGGERED 有成交先经 `_book_collected_fills`（`:4182`）入账再收尾；存在更新的活动保护行时不重复告警。
- 测试：`test_protection_closed_with_live_legs_and_position_escalates_not_cancels`（`:3987`，替身挂单仍为 2 `:3996`、`manual_review=1` `:4016`、`naked_alerts=1` `:4017`、状态与错码 `:4019-4020`，并含 F-82 的后续告警断言）；`test_protection_closed_triggered_fill_is_booked_via_monitor`（`:4900`，`fills_booked=1` `:4919`、本地持仓归零 `:4922`）；`test_protection_terminal_with_position_and_all_legs_terminal_reopens_closed_with_open_position`（`:4980`，`:5010-5015`）；反向对照 `test_protection_closed_with_newer_active_protection_row_does_not_raise_alert`（`:4940`，旧行事件不变 `:4974`、无裸仓告警 `:4975`）。
- 按派工要求修正了固化错误契约的 `test_protection_closed_cleanup_cancels_live_legs`（改为上面第一条，见 §十三）。

### F-70 撤单被拒后复核不得把空列表/无匹配当已撤 — 关闭
- 修改：`_verify_after_cancel_reject`（`:2526-2576`）：只有明确否定证据才判 CANCELLED；空列表、无 `clOrdId` 回显、查询窗口未尽、结果不完整、查询失败 → 保持 `CANCEL_UNKNOWN`/`UNKNOWN`，不发新单。
- 测试：`test_protection_cancel_reject_empty_lists_keeps_cancel_unknown`（`:5317`，`legs_cancelled=0` `:5326`、腿仍 `CANCEL_UNKNOWN` `:5329`、未 CLOSED `:5331-5332`）；`…without_clordid_echo_keeps_cancel_unknown`（`:5339`，`:5351`、`:5355`）；`…window_not_covering_keeps_cancel_unknown`（`:5366`，`:5380`、`:5384`）；正向对照 `test_protection_cancel_reject_confirmed_cancelled_marks_cancelled`（`:5395`，`legs_cancelled=1` `:5402`、`CANCELLED` `:5406`）。

### F-71 REARM 不得复活旧 APPLIED 兜底动作 — 关闭
- 修改：`_resolve_fallback_order_id`（`:5399`）：只解析**当前周期**的 APPLIED 兜底动作——晚于最新一条 APPLIED 的 REARM 动作行，且 `created_at >= fallback_requested_at`；无当前周期证据返回 None。
- 测试：`test_protection_rearm_new_cycle_ignores_old_applied_fallback_order`（`:5048`）；`test_protection_half_rearm_without_action_row_does_not_backfill_old_fallback`（`:5179`，三种半截状态下 `fallback_order_id` 均为 None：`:5243`、`:5262`、`:5285`）。

## 四、R30-2：兜底覆盖、重试与并发守卫（F-73、F-77、F-78、F-84）— PASS

### F-73 撤单中的全量平仓单不算覆盖 — 关闭
- 修改：`PositionProtectionCloseSupport.java:201-214`（可用于覆盖的在途平仓单排除意图 `CANCEL_PENDING`/`CANCEL_SENDING`，以及平台已 FILLED/CANCELLED/CANCELED/REJECTED/EXPIRED 而意图未终态的单）；`PositionProtectionActionExecutor.java:77-82` 可重试码加入 `CLOSE_CANCEL_IN_FLIGHT`，`:337-345` 返回可重试等待——不绑定订单、不改状态、不写保护事件；终态后恢复下发。
- 测试：`f73_coveringCloseOrderInCancelFlow_returnsRetryable_thenSubmitsAfterTerminal`（`:2319`）：`applied=false`、`retryable=true`、code `CLOSE_CANCEL_IN_FLIGHT`、状态前后均 ATTACHED、未新建订单（`:2334-2339`），PENDING 动作未被改动、无保护事件（`:2341-2344`），终态后恢复下发（`:2346-2349`）；平台侧已撤而意图未终态的变体同样可重试（`:2411-2439`）。最坏值：撤单流期间新增订单 0 张。
- 先失败：基线 `:2334` 失败。

### F-77 可重试冲突上限/升级 — 关闭（取舍见 §十一.1）
- 修改：采用「达阈值升级」。Java `PositionProtectionActionExecutor.java:62-65` 注明分类：冲突型 `VENUE_POSITION_MISMATCH`/`POSITION_CHANGED`/`BUCKET_CHANGED`/`UNKNOWN_ORDER_PENDING`；等待型 `PARTIAL_CLOSE_IN_FLIGHT`/`CLOSE_CANCEL_IN_FLIGHT`/`RESTING_ORDER_PENDING`。Python `protection.py:148-160`、`:360` 同口径分类，`:4919-4974`：同一动作连续冲突型达上限（环境变量 `TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT`，默认 10，非法值用默认）→ 动作 `FAILED`（`error_code=RETRYABLE_CONFLICT_LIMIT`）、保护 `MANUAL_REVIEW`（`last_error=FALLBACK_RETRY_LIMIT`）、事件 `fallback_retry_exhausted` + `naked_alert`（reason `FALLBACK_RETRY_LIMIT`），此后不再派发；等待型码不计入并重置计数。
- 测试：`test_protection_fallback_conflict_retry_limit_escalates`（`:5451`，首轮冲突计数 1 `:5482`，达上限后升级）；`test_protection_fallback_waiting_code_resets_conflict_counter`（`:5538`，attempts=5 而 `consecutiveConflicts=2` `:5578-5579`、无升级事件 `:5580`）；`test_protection_fallback_waiting_code_repeatedly_never_escalates`（`:5587`，`consecutiveConflicts=0` `:5619`）；单测 `test_fallback_conflict_limit_env_and_retry_code_classification`（`test_protection_executor_unit.py:753`）。
- 评审提到的「原测试 `:946-984`」在第 29 轮基线文件里位于全链路用例 `test_protection_full_chain_attach_tp_trigger_cancel_sl_book_and_close` 的止盈触发段内，不是持续冲突重试的用例；本轮未改动该用例的断言，并新增了上面三条专门用例。

### F-78 多行兜底重复调用与成交扣减 — 关闭
- 修改：`PositionProtectionCloseSupport.java:181-214`：覆盖判定改为「所有 eligible 在途平仓单的未成交剩余量合计 ≥ 总持仓」（原为要求单张覆盖），返回其中 id 最小的一张；多行首次提交后以新幂等键重试返回 `EXISTING_CLOSE`，不再误报 `PARTIAL_CLOSE_IN_FLIGHT`。
- 测试：`f78_multiRowFallback_repeatedCallWithNewKeyReturnsExistingClose_notPartial`（`:2449`，首次 `CLOSE_SUBMITTED` `:2462`、两行两单 `:2466-2469`，重复调用 `applied=true` `:2482`）；`f78_partialFillOrCancelledPair_existingCloseOrPartialRetryable`（`:2497`，`EXISTING_CLOSE` `:2520-2525`）；`f78_remainingCloseQuantityDeductsFilledContracts_andCoverageFollows`（`:2557`，剩余量 0.7 `:2568`，覆盖 `:2574-2578`，不足则 `PARTIAL_CLOSE_IN_FLIGHT` 且不新增订单 `:2590-2593`）。夹具新增 `RealExecutionFixtureService.newAllocationWithNewStrategy`、`seedOrderAndIntentForTaskWithFilledContracts`。
- 先失败：`f78_multiRow…` 基线 `:2482` 失败。另两条在基线上通过：成交扣减逻辑第 29 轮已实现（`remainingCloseQuantity`），本轮按派工补的是 `filledContracts>0` 的覆盖测试。

### F-84 `_set_manual_review` 不得踩并发 REARM — 关闭
- 修改：`_set_manual_review`（`protection.py:1528`）：调用方快照状态与锁内 fresh 状态不一致时跳过并写节流事件 `manual_review_skipped_state_changed`；fresh 为 CLOSED/VOIDED 时除显式重开外一律不写；ATTACHING 不被旧快照覆盖。未采用 `updated_at` 乐观比较（同一轮的数据更新会让它自失效）。
- 测试：`test_set_manual_review_state_guard_skips_concurrent_rearm`（`:5703`）：并发 REARM 后旧快照写回被跳过，状态保持 `ATTACHING`、`last_error` 为空（`:5801-5802`）、`manual_review=0`（`:5803`）、节流事件 1 条（`:5805`）。

## 五、R30-3：契约一致性、最小权限与删除路径（F-74、F-75、F-76）— PASS

### F-74 allowedActions 与 POST 同规则 — 关闭（取舍见 §十一.4）
- 修改：`PositionProtectionRules.java:32-43`（有 UNKNOWN 腿时不下发 REARM/MARK_RESOLVED）；`ProtectionView.java:39` 新增 `requiresUnknownLegAcknowledgement`；`PositionProtectionQueryService.java:112`、`:140`、`:190-192`。
- 测试：`f58_allowedActionsMatchesPostPreconditions`（`:1972`，原固化 GET/POST 不一致的断言已改，见 §十三）：有 UNKNOWN 腿时标志为 true（`:2082`、`:2114`），无腿且持仓为 0 时为 false（`:2152`）；GET × POST（无确认 409 / 带确认通过）成对断言在同一用例内。
- 先失败：基线 `:2080` 失败。

### F-75 收紧执行器权限 — 关闭
- 修改：`tradepulse-bootstrap/scripts/create_runtime_executor_role.sql:53-60`：`position_protections` 仅 `SELECT, UPDATE` 并显式 `REVOKE INSERT`；legs/actions 保留 `SELECT, INSERT, UPDATE`；events 仅追加。
- 测试：`DeepcoinMigrationSmokeTest.r20_executorRoleGrantsAllowRealExecutionStatements`（`:322-341`，原断言三表 INSERT 均为 true，已改，见 §十三）；Python `test_protection_runtime_executor_role_minimal_privileges`（`test_protection_integration.py:3870`，`pp_ins is False` `:3960`，其余 UPDATE/DELETE 均为 false `:3957-3962`）。干净树上把脚本原样应用到名为 `tradepulse` 的一次性库后的权限断言见 `r30-clean-executor-role-2.txt`（第一次因证据库名不符中止，见 §9.1）。
- 先失败：基线 `:332` 失败。

### F-76 带保护历史的策略删除应为 409 — 关闭
- 修改：`PositionProtectionRepository.java:68-81` `countHistoryByStrategyId`；`StrategyService.java:263-273`：删除前检查保护历史，抛统一 409 `PROTECTION_HISTORY_PRESENT`，事务回滚、不删数据。
- 测试：`k_deleteStrategyWithProtection_rejectedWithProtectionHistoryPresent_allRowsRetained`（`:2696`，HTTP 409 `:2744`、消息 `:2746`、策略/订阅/交易/订单/意图/保护/腿/事件全部保留 `:2749-2758`）。
- 先失败：基线上该请求落到 500（`DataIntegrityViolationException`），用例以错误结束。

## 六、R30-4：事件、告警、错误分类与独立开关（F-79..F-83）— PASS

### F-79 UNKNOWN 超时分支重复刷事件 — 关闭
- 修改：`protection.py:2303-2358`：只在状态/错码变化时写 `leg_reconciled`，原始错误保存在事件的 `previousError`，不覆盖 `last_error`。
- 测试：`test_protection_unknown_without_clordid_echo_stays_unknown_until_manual_review`（`test_protection_integration.py:1958`，加强既有用例）：`previousError == "SUBMITTING_TIMEOUT"`（`:2002`），重复扫描 `legs_reconciled=0`（`:2007`）、`updated_at` 不变（`:2011`）。

### F-80 每次新事故都落事件 — 关闭
- 修改：`_manual_review_incident_key`（`protection.py:1441`，事故键 = 错误码 + 排序腿 id 集合 + 关键 detail），`:1488-1514` 只对同一事故键去重。
- 测试：`test_manual_review_records_new_incident_per_event_key`（`:5629`：同事故键不重复 `:5668`，不同腿集合必写 `:5683`，三种事故共 3 条 `:5699`）；单测 `test_manual_review_incident_key_distinguishes_incidents`（`test_protection_executor_unit.py:806`）。

### F-81 408/425/429 与配置类错误分类 — 关闭
- 修改：`admission_api.py:53-54`（`RETRYABLE_HTTP_STATUSES = {408, 425, 429}`）、`:183` `_parse_retry_after`（秒或 HTTP 日期）、`:442-503`（按 Retry-After 或退避重试；单个响应的 Retry-After 超过兜底超时上限按永久失败）、`:355-369`（URL/证书等配置类错误 → `CONFIG_ERROR` 永久失败，诊断文本不回显 token）。
- 测试：`test_admission_api.py` 新增 9 条（`:334`、`:352`、`:372`、`:394`、`:420`、`:513`、`:532`、`:579`、`:597`）；集成 `test_protection_fallback_transport_timeout_or_disconnect_keeps_pending`（`test_protection_integration.py:5879`）、`test_protection_fallback_config_error_is_permanent_failure`（`:5953`，`MANUAL_REVIEW`/`FALLBACK_REJECTED` `:5980-5981`，密钥不出现在 `last_detail` `:5982`）、`test_protection_fallback_429_uses_retry_after_and_waits`（`:6015`，`lastCode == "RATE_LIMITED"` `:6060`）。

### F-82 非正常收敛不清裸仓告警状态 — 关闭
- 修改：CLOSED 分支升级 `MANUAL_REVIEW` 后不再调用 `_clear_naked`（`protection.py:5778`）清 `naked_since`/`last_naked_alert_at`。
- 测试：`test_protection_closed_with_live_legs_and_position_escalates_not_cancels`（`:3987`，第二轮越过节流后仍发裸仓告警 `naked_alerts=1`、累计 2 条）；`test_protection_terminal_with_position_and_all_legs_terminal_reopens_closed_with_open_position`（`:4980`）。

### F-83 保护开关与真实执行主开关 — 关闭（取舍见 §十一.3）
- 修改：选择「修正文档与预检」而非解耦扫描——保护挂单是真实订单，必须受真实执行主开关约束；「只观察模式」是新能力，不在返修范围。`main.py:120-121`、`:175-188` 的注释与日志如实写明扫描需要 `TRADEPULSE_PROTECTION_SCAN_ARMED` 与 `real_execution.send_allowed()` 同时为真；AC-7 脚本 `protection.switch_requires_main_switch`（`ac7_acceptance_check.py:763-784`）按 `send_allowed()` 口径判定保护开关是否满足主开关。
- 测试：`test_run_protection_scan_gate_requires_scan_switch_and_real_send_allowed`（`test_protection_executor_unit.py:779`）；脚本侧 `test_preflight_protection_switch_without_main_switch_fails`、`…with_main_switch_passes`、`…non_loopback_without_mainnet_fails`、`…loopback_without_mainnet_passes`（`test_r29_scripts_unit.py`）。

## 七、R30-5：跨语言与测试卫生（F-85、F-86、F-87）— PASS

- **评审所述事实的出入（如实）**：F-85 所述「`tests/support/fakes.py:56-121` 把含 `TimeoutException` 的错误重写成 connect-refused」与 F-87 所述「`fakes.py:536-567` 打印 `Authorization: Bearer …`」在仓库中不存在——该文件只有 329 行，不重写异常，也不打印任何请求头；全仓 grep `TimeoutException` 只命中生产代码对 `httpx.TimeoutException` 的捕获。真实缺口是：read timeout / 连接中断 / 5xx 无覆盖且 `TimeoutError` 未分类；令牌明文来自跨语言测试打印准入响应原文。本轮按真实缺口修复。
- **F-85 — 关闭**。`admission_api.py:252-254` 把 `TimeoutError`、`socket.timeout` 纳入可重试的传输类，`:323-351` 的 `lastError` 形如 `TRANSPORT_<类名>: <异常类>: …`。测试：新增 `tests/test_r30_seam_http.py`（标准库 `ThreadingHTTPServer` 真实套接字，`test_r30_seam_http_fallback_dispatch_failure_retryable_then_recovers` `:392`，参数化 `read_timeout`/`disconnect`/`http_500`/`http_429_retry_after`；不用 ASGI 服务是因为「连接后不回响应直接断开」会被转成 HTTP 500）；集成 `test_protection_fallback_transport_timeout_or_disconnect_keeps_pending`（`:5879`）；跨语言场景 8 `ProtectionCrossLanguageContractTest.java:711` ↔ `test_protection_cross_language.py:1275`（真实回环服务上的读超时、连接后断开、HTTP 500：动作保持 PENDING、attempts 1→2→3、订单/意图/腿不变、替身 POST 不增长）；`test_admission_api.py:513`、`:597`。
- **F-86 — 关闭**。跨语言场景 9 `ProtectionCrossLanguageContractTest.java:784` ↔ `test_protection_cross_language.py:1364`：扫描开始时本地仓 0.01，转发内部动作请求前经真实 REST 全平 + 替身成交 + 真实入账归零，真实 Java 返回 `NO_POSITION`；动作 `REJECTED/NO_POSITION`、`applied_at` 为空、`fallback_no_position=1`、无 `fallback_filled`，后续扫描 `CLOSED`。时序钩子 `_set_pre_protection_action_hook`（`:126-129`、`:158-163`）只在转发前执行一次真实操作，不伪造响应。
- **F-87 — 关闭**。`test_protection_cross_language.py:65-110`：`_LOG_SECRET_PATTERNS`、`_redact_log`、`_one_line_log`，三个输出点改用脱敏后的单行日志；`test_admission_api.py:532` 断言诊断文本不回显显式 token。本轮干净树日志的令牌统计见 §九.1。

## 八、R30-6：AC-7 脚本、文档口径与告警零外网（F-72、F-88..F-91）— PASS

### F-72 测试零外网 — 关闭
- 修改：新增总开关 `tradepulse.alerts.outbound-enabled`（`application.yml:30-31`，生产默认 `${TRADEPULSE_ALERTS_OUTBOUND_ENABLED:true}`，**不改变生产行为**）；测试配置 `src/test/resources/application.properties:17` 设为 false；`AlertDispatcher.java:41`、`:54-56`（关闭时直接返回 `INBOX_ONLY`、attempts=0）；`FeishuWebhookClient.java:42`、`:64-65` 与 `FeishuAppClient.java:52`、`:82-83`、`:117-118`、`:147-149` 的防御性禁用。
- 测试：新增 `AlertOutboundDisabledInTestsTest`（`testContextOutboundSwitchIsDisabled` `:102`；`publishAndTestChannel_doNotSendAnyRequest_andStayInboxOnly` `:109`，回环计数服务请求数 0、`INBOX_ONLY`、attempts=0；`feishuClients_areDefensivelyDisabled_withoutAnyRequest` `:140`；`mainApplicationYmlKeepsProductionDefaultEnabled` `:162`）。原先写入哑值公网 webhook 的 `AlertChannelConfigEncryptionApiTest`、`AlertChannelKindApiTest` 改为回环 `http://127.0.0.1:1/...` 并增加 `@AfterEach` 清理渠道。
- 回归结果：Java 全量日志的飞书外发行由第 29 轮的 839 行降为 0，全量耗时由约 37 分钟降到约 10 分钟（不再有每条事件 5 次重试的退避等待）。历史披露见 §二.3。

### F-88 — 关闭
- 修改：`ac7_acceptance_check.py:90-92` 把 `TRADEPULSE_LIVE_TRADING`、`TRADEPULSE_EXCHANGE_ALLOW_MAINNET`、`TRADEPULSE_LADDER_ALLOW_BOOK_LIVE` 纳入检查；`_env_switch_state`（`:220`）、`_yaml_switch_state`（`:249`）；预检 `:602-653`。
- 测试：`test_preflight_live_trading_on_fails_disarmed`、`…live_trading_unset_defaults_off`、`…live_trading_invalid_value_fails_without_echo`、`…java_live_switches_on_fail_disarmed`、`…yaml_exchange_and_ladder_defaults_true_fail_disarmed` 等（`test_r29_scripts_unit.py`）。

### F-89 — 关闭
- 评审所述 `_check`/`NO_EVIDENCE` 符号在脚本中不存在；已就实际的文件/异常路径改为 fail-closed。
- 修改：`read_application_yaml_defaults`（`:303`）不再吞 `OSError`；`run_preflight`（`:499`）外层异常 fail-closed；`config.allow_mainnet_valid`（`:629`，缺省/非法即失败）；非法开关值不回显。
- 测试：`test_preflight_allow_mainnet_unset_fails`、`test_preflight_allow_mainnet_invalid_fails_without_echo`、`test_preflight_allow_mainnet_valid_false_passes`、`test_preflight_missing_application_yml_fails_closed`、`test_preflight_application_yml_unexpected_exception_fails_closed_without_leak`、`test_preflight_source_read_oserror_fails_closed`、`test_preflight_unexpected_exception_fails_closed_without_leak`、`test_preflight_invalid_existing_switch_value_fails_without_echo`（`test_r29_scripts_unit.py`）。

### F-90 — 关闭
- 修改：`--plan` 文案改为 V71+V72、最小权限与正确表名（`ac7_acceptance_check.py:150-152`、`:162`）；`execution_engine/deepcoin.py:470-473` 文档字符串标明触发单字段为 CCXT 字段 + `clOrdId`、真实交易所是否接受 `clOrdId` 未验证。测试：`test_plan_text_has_v71_v72_minimal_privileges_and_correct_table_name`、`test_deepcoin_trigger_payload_docstring_marks_clordid_unverified`。

### F-91 — 关闭
- 见 §1.3：每份证据头统一 HEAD / 预期 S / 前后 porcelain / 完整命令 / 起止时间；本轮无事后替换，日志头里的脱敏已逐项说明；报告中对日志的每一处表述（计数、行数、结果）都来自对归档日志的 grep。

## 九、R30-7、R30-8：测试覆盖补齐、干净树回归、证据与报告 — PASS

### 9.1 干净树回归结果（`iterations/030/evidence/`，全部在 S 的独立干净 worktree 上串行运行）

入库证据全部来自 13:12:43–13:37:56 在 S 的干净 worktree 上的**一次连续运行**（`r30-clean-evidence-runner.sh`，同一时刻只有一个重型命令），另有一步补做（见下表第 6 行）。时间均为 2026-12-23 +0800。

| 证据文件 | 步骤与实际命令 | 结果 | 时间 |
|---|---|---|---|
| `r30-clean-00-worktree.txt` | worktree 证明 | HEAD = S；porcelain 为空；`tradepulse_runtime` 自 worktree 导入；迁移 V1..V72；运行器未继承任何相关环境变量 | 13:12:43 |
| `r30-clean-java-targeted.txt` | `mvn -o -B -pl tradepulse-bootstrap -Dtest=<33 个类> test`（第 29 轮 17 类 + 并发置位类、策略删除/查询类 + 13 个告警类） | **473 / 0 / 0 / 0**，`BUILD SUCCESS`；跨语言类 10/0/0/0；飞书外发行 0；令牌明文 0 行（52 条 `[cross-language]` 记录） | 13:12:43–13:18:34（5 分 49 秒） |
| `r30-clean-java-full.txt` | `mvn -o -B -pl tradepulse-bootstrap test` | **1614 / 0 / 0 / 0**，`BUILD SUCCESS`（197 个测试类）；飞书外发行 0；令牌明文 0 行 | 13:18:34–13:28:48（10 分 13 秒） |
| `r30-clean-pg-migrate.txt` | 一次性容器 `tradepulse-r30-py-pg-clean` + psql 逐个应用迁移 | 72/72 应用、0 失败；66 张表；V72 RESTRICT 约束 5 个 | 13:28:48–13:28:59 |
| `r30-clean-executor-role.txt` | 角色脚本用 psql 应用到 Python 证据库 `tradepulse_r30_clean` | **EXIT=3，环境问题，原样保留**：脚本第 21 行 `GRANT CONNECT ON DATABASE tradepulse` 找不到该库，`ON_ERROR_STOP` 停在此处，后续授权未执行，断言全为 false | 13:28:59 |
| `r30-clean-executor-role-2.txt` | 同一脚本**原样**应用到名为 `tradepulse` 的一次性库（`r30-executor-role-rerun.sh`，先迁移 72/72） | 脚本执行 EXIT=0；`position_protections` insert=false / select=true / update=true / delete=false；`protection_legs`、`protection_actions` 可增改不可删；`protection_events` 只增不改不删；角色可登录、非超级用户；正常路径权限保留 | 13:40:37–13:40:50 |
| `r30-clean-python-unit.txt` | `pytest` 6 个单测文件（触发单适配、替身服务、执行器单测、准入、交易所适配、脚本单测） | 220 passed | 13:28:59–13:29:31 |
| `r30-clean-python-integration.txt` | `pytest tests/test_protection_integration.py`（隔离 PG + 回环替身） | 87 passed | 13:29:31–13:31:21 |
| `r30-clean-python-full.txt` | `pytest`（隔离 PG，`-rs`） | **1489 passed / 13 skipped** | 13:31:21–13:37:54（6 分 32 秒） |
| `r30-clean-ac7-plan.txt` | `ac7_acceptance_check.py --plan` | rc=0 | 13:37:55 |
| `r30-clean-ac7-preflight-unconfigured.txt` | 未配置机器 `--preflight` | rc=1（6 passed / 7 failed：必需项缺失即失败，证明预检不是自证） | 13:37:55 |
| `r30-clean-ac7-preflight-testenv.txt` | 回环测试值 `--preflight`（全部写开关为 false） | rc=0（13 passed / 0 failed；未回显任何变量值） | 13:37:55 |
| `r30-clean-ac7-rehearsal.txt` | `--rehearsal` | rc=0（内置好样例 18/0；故意损坏的样例 14/4） | 13:37:55 |
| `r30-clean-ac7-verify-sample.txt` | `--verify scripts/e2e/ac7_acceptance_evidence_sample.json` | rc=0（18/0） | 13:37:55 |
| `r30-clean-connections-observed.txt` | TCP 连接采样，每秒一次 | 1381 次采样；归属本次运行的套接字观测 55930 次，全部回环，外网 0 次 | 13:12:44–13:37:55 |
| `r30-clean-zero-external-network.txt` | 对本轮全部日志的零外网校验 | **PASS**：每份日志飞书外发行 0、飞书公网域名 0、一次性数据库口令行 0；出现的主机名只有 `127.0.0.1` 与两处工具帮助文本（Mockito 提示里的 `javadoc.io`、pytest 页脚里的 `docs.pytest.org`，命中行已打印） | 13:37:55–13:37:56 |
| `r30-clean-99-final.txt` | 最终状态 | HEAD = S；porcelain 为空；各步退出码汇总 | 13:37:56 |

如实说明三点：
- **第一次尝试已作废**（12:43:17–13:09，不计入证据）：Java 定向 473/0/0/0 与 Java 全量 1614/0/0/0 通过后，运行器用固定端口 55450 启动隔离库容器，而 Docker 恰好把该端口临时分配给了一个尚在回收的 Testcontainers 容器（12:59:26 端口被占用），`docker run` 失败；运行器没有检查这一步的退出码，随后的就绪等待变成无限循环。13:09 停止。修正运行器（端口改由 Docker 启动时分配、启动失败即退出、就绪等待上限 60 秒）后从头部完整重跑，上表全部来自重跑。该次尝试中没有任何外网访问（镜像本地已有，未拉取；其连接采样显示本次运行进程外网连接 0 次）。第一次尝试的日志留在仓库外。
- **`r30-clean-executor-role.txt` 的 EXIT=3 不是产品缺陷**：角色脚本是面向部署的脚本，库名写死为应用库 `tradepulse`；Java 的迁移冒烟测试用的 Testcontainers 库就叫 `tradepulse`，Python 的测试辅助函数读取脚本逐条执行、对这一条容错后按实际库名授权（`tests/test_real_execution_integration.py` 的 `_install_runtime_executor_role`），两处在干净树上都通过。补做的 `r30-clean-executor-role-2.txt` 让脚本不经任何改写完整执行。该文件生成于零外网校验之后，不在校验文件的扫描范围内，文件内自带外发迹象行（均为 0）。脚本不可按库名参数化是既有状况，提请 A/用户知悉。
- **`r30-clean-99-final.txt` 里有一行 `grep: … input file is also the output`**：运行器汇总退出码时把正在写入的该文件也纳入了 grep，无影响，未改动日志。

### 9.2 先失败后通过（基线 `67e2345` 的生产代码 + S 的测试文件）

`r30-fail-first-runner.sh` 在基线的分离 worktree 上运行（`git worktree add --detach /tmp/r30-base 67e2345`），只把 S 的 10 个测试文件原样覆盖进去（5 个 Python 测试文件、5 个 Java 测试/夹具文件，逐个记录 SHA-256），并证明生产代码与基线无差异（`r30-fail-first-00-baseline-worktree.txt`）。因此这些日志的 porcelain **不为空是设计使然**，内容恰好是覆盖进去的测试文件。运行时间 13:52:01–13:55:06，同一时刻只有一个重型命令。

| 证据文件 | 运行内容 | 基线上的结果 |
|---|---|---|
| `r30-fail-first-pg-migrate.txt` | 一次性容器 + psql 应用迁移 | 72/72，EXIT=0 |
| `r30-fail-first-python.txt` | 整个 `test_admission_api.py`、`test_r29_scripts_unit.py`、`test_r30_seam_http.py`，加上执行器单测与保护集成两个模块里本轮新增的全部测试函数，以及保护集成里本轮加强或修正了断言的 4 条既有用例 | **145 项：87 失败、58 通过**，EXIT=1 |
| `r30-fail-first-java-protection.txt` | `PositionProtectionApiIntegrationTest`、`PositionProtectionCancelLatchConcurrencyIntegrationTest`、`DeepcoinMigrationSmokeTest` | **45 项：8 失败、1 错误**，EXIT=1 |
| `r30-fail-first-java-alert.txt` | `AlertOutboundDisabledInTestsTest` 的 3 个方法（第 4 个方法在开关不存在时会去调用飞书应用接口，基线上有意不选） | **3 项全部失败**，EXIT=1 |
| `r30-fail-first-connections-observed.txt` | TCP 连接采样，每秒一次 | 172 次采样；本次运行套接字观测 644 次，全部回环，外网 0 次 |
| `r30-fail-first-99-summary.txt` | 汇总与外发迹象扫描 | `RESULT: PASS`（飞书 0；每个非回环主机名都标出来源） |

**在基线上失败、在 S 上通过的测试**（即本轮修复所改变的行为；括号内是基线上的失败断言行）：

| 发现 | 测试 | 基线失败位置 |
|---|---|---|
| F-66 | `f66_postOrdersClose_fullSetsCancelRequested_partialDoesNot` | `:2216`（全平后未置位） |
| F-67 | `f67_multiRowDisableWithClose…`、`f67_sequentialPerPositionClose…`、`concurrentTwoRowFullClose…` | `:2262`、`:2315`、`:187` |
| F-68 | `…in_flight_applied_fallback_keeps_fallback_then_terminal[CANCELED/REJECTED]`、`…then_filled_marks_manual_review`、`…fallback_close_without_fill_evidence_closes_other` | 失败 |
| F-69 | `…closed_with_live_legs_and_position_escalates_not_cancels`、`…closed_triggered_fill_is_booked_via_monitor`、`…terminal_with_position_and_all_legs_terminal_reopens…[CLOSED/VOIDED]` | 失败 |
| F-70 | `…cancel_reject_empty_lists…`、`…without_clordid_echo…`、`…window_not_covering…` | 失败 |
| F-71 | `…rearm_new_cycle_ignores_old_applied_fallback_order`、`…half_rearm_without_action_row…` | 失败 |
| F-72 | `AlertOutboundDisabledInTestsTest` 的 3 个方法 | `:103`（开关为 true）、`:130`（基线真的向测试自己的回环计数服务发了请求）、`:168`（主配置没有该开关） |
| F-73 | `f73_coveringCloseOrderInCancelFlow…` | `:2334` |
| F-74 | `f58_allowedActionsMatchesPostPreconditions` | `:2080` |
| F-75 | `DeepcoinMigrationSmokeTest.r20_executorRoleGrants…` | `:332` |
| F-76 | `k_deleteStrategyWithProtection_rejected…` | `:2740`（请求落到 500：`DataIntegrityViolationException`） |
| F-77 | `…fallback_conflict_retry_limit_escalates`、`…waiting_code_resets_conflict_counter`、`…waiting_code_repeatedly_never_escalates`、单测 `test_fallback_conflict_limit_env_and_retry_code_classification` | 失败 |
| F-78 | `f78_multiRowFallback_repeatedCallWithNewKey…` | `:2482` |
| F-80 | `test_manual_review_records_new_incident_per_event_key`、单测 `test_manual_review_incident_key_distinguishes_incidents` | 失败 |
| F-81 | `test_admission_api.py` 本轮新增的 9 个用例（参数化展开 28 项）、`…config_error_is_permanent_failure`、`…429_uses_retry_after_and_waits` | 失败 |
| F-84 | `test_set_manual_review_state_guard_skips_concurrent_rearm` | 失败 |
| F-85 | `…transport_timeout_or_disconnect_keeps_pending[timeout/reset/remote_disconnected/incomplete_read/bad_status]`、`test_r30_seam_http…[http_429_retry_after]` | 失败 |
| F-79 | 既有用例 `test_protection_unknown_without_clordid_echo_stays_unknown_until_manual_review`（本轮加强，`:2002`、`:2007`、`:2011`） | `KeyError: 'previousError'`（事件里没有原始错误） |
| F-75（Python 侧） | 既有用例 `test_protection_runtime_executor_role_minimal_privileges`（`:3960`） | `assert True is False`（执行器对 `position_protections` 仍有 INSERT） |
| F-69（收尾事件） | 既有用例 `test_protection_fallback_no_position_local_zero_closes_without_fallback_filled`（+3 条断言） | `KeyError: 'positionClosedBy'` |
| F-88 / F-89 / F-83（预检） | `test_r29_scripts_unit.py` 本轮新增的预检用例 18 个（参数化展开 26 项） | 失败 |
| F-90 | `test_plan_text_has_v71_v72_minimal_privileges_and_correct_table_name`、`test_deepcoin_trigger_payload_docstring_marks_clordid_unverified` | 失败 |

**没有“先失败”证据的发现（如实）**：F-82 由 F-69 的新用例覆盖（同一用例内）；F-86、F-87 与跨语言场景 8–10 需要两侧代码同时就绪，无法在基线上单独运行；F-91 是证据格式本身；Java 侧因外发开关而调整断言的 3 个告警测试类见 §十三（其中 `AlertDispatcherUnsupportedKindTest` 的构造函数签名已变，无法在基线上编译）。

**在基线上也通过的测试（如实说明原因）：**
- `test_protection_cancel_reject_confirmed_cancelled_marks_cancelled`——F-70 的正向对照，“有明确证据才判已撤”是既有行为；
- `test_protection_closed_with_newer_active_protection_row_does_not_raise_alert`——F-69 的反向守卫；
- `test_protection_unknown_pagination_incomplete…`、`…read_failure…`、`…creation_rejected…`——R30-7 要求的 UNKNOWN 全路径覆盖，验证的是第 29 轮已实现的 F-51 行为；
- `test_run_protection_scan_gate_requires_scan_switch_and_real_send_allowed`——F-83 钉住既有门控，本轮只改了文档与预检；
- `test_r30_seam_http…[read_timeout]`、`[disconnect]`、`[http_500]`——“保持 PENDING、可重试”这一可观察结果在基线上已成立；本轮新增的是 `TimeoutError` 的分类与 `lastError` 格式，由在基线上失败的准入单测覆盖；
- `f78_partialFillOrCancelledPair…`、`f78_remainingCloseQuantity…`——成交扣减是第 29 轮已实现的行为，本轮补的是覆盖；
- `test_protection_stop_trigger_single_scan_books_and_closes`——F-46/F-92 的 `strategy_allocations` 断言验证的是既有行为，本轮补覆盖；
- `test_r29_scripts_unit.py` 既有的 12 个用例（14 项），以及新增的 `test_preflight_source_read_oserror_fails_closed`（钉住基线上已有的 fail-closed 行为）；
- `test_admission_api.py` 既有的 17 个用例（34 项）。

基线告警日志里出现的交易所与行情站点域名，来自 AssertJ 在 `:168` 断言失败时把整个 `application.yml` 作为“实际值”打印出来（仓库里已公开的开发默认配置），不是请求；汇总文件对每个主机名都打印了首个命中行及其与该断言消息的先后位置。

### 9.3 R30-7 覆盖补齐对应
- UNKNOWN 六场景中「分页未尽 / 查询失败 / 确定业务拒绝」经真 PG + 替身走完整路径：`test_protection_unknown_pagination_incomplete_keeps_unknown_no_resend`（`test_protection_integration.py:6092`，腿保持 UNKNOWN `:6104`、不发新单 `:6105`/`:6107`）；`…read_failure_keeps_unknown_no_resend`（`:6129`，`:6159`）；`…creation_rejected_marks_rejected_and_rearmable`（`:6168`，腿 `REJECTED` `:6188`、`MANUAL_REVIEW` `:6183`）。
- 真实 REST REARM → 新代次 `clOrdId` 实际挂单：跨语言场景 10 `ProtectionCrossLanguageContractTest.java:857` ↔ `test_protection_cross_language.py:1460`（真实 REST REARM → `REARMED`/`ATTACHING` → 下一轮扫描建第 3 代双腿 `attempt_no=3`、`client_order_id` 与旧代次不同、替身恰收到 2 张新触发单且 `clOrdId` 等于新腿、旧 4 条腿保持 CANCELLED）。
- Python 侧不再仅靠 SQL 造 REARM 效果：既有与新增的 REARM 用例均先写入 APPLIED 的 REARM 动作行再置回 ATTACHING（与真实 Java 时序一致），共 9 处；`test_protection_half_rearm_without_action_row_does_not_backfill_old_fallback`（`:5179`）专门覆盖「只改了状态、没有动作行」的半截状态。
- F-46 用例 `test_protection_stop_trigger_single_scan_books_and_closes`（`:2684`）补 `strategy_allocations` 断言（`:2737-2740`：归属分配存在、`allocated_amount=1000`、状态 ACTIVE）。
- F-69、F-74 固化的错误/不一致断言已按新契约修正（§十三）。

### 9.4 与上一轮基线对比
| 套件 | 第 29 轮 | 第 30 轮 | 变化 |
|---|---|---|---|
| Java 全量 | 1598/0/0/0 | 1614/0/0/0 | +16 个测试方法 |
| Java 定向 | 353（17 类） | 473（33 类） | 增加并发置位类、策略删除/查询类与 13 个告警类 |
| Python 全量 | 1396 passed / 10 skipped | 1489 passed / 13 skipped | +93 passed、+3 skipped（跨语言场景 8–10 只由 JUnit 驱动） |
| Python 保护集成 | 58 passed | 87 passed | +29 个运行项 |
| Java 全量耗时 | 约 37 分钟 | 10 分 13 秒 | 飞书外发关闭后不再有重试退避 |

### 9.5 Web
`apps/web/` 本轮未改动，未重跑 Web 构建/端到端（派工允许：「Web 未改则明确未重跑」）。本机此前就在运行的 `vite preview`（来自另一检出）未触碰。

### 9.6 `PIR-Evidence` 对应
| 检查项 | 证据文件 |
|---|---|
| R30-1 | `r30-clean-java-targeted.txt`、`r30-clean-python-integration.txt`、`r30-fail-first-*` |
| R30-2 | `r30-clean-java-targeted.txt`、`r30-clean-python-integration.txt`、`r30-fail-first-*` |
| R30-3 | `r30-clean-java-targeted.txt`、`r30-clean-executor-role-2.txt`（首次中止的 `r30-clean-executor-role.txt` 一并保留）、`r30-clean-python-integration.txt`、`r30-fail-first-*` |
| R30-4 | `r30-clean-python-unit.txt`、`r30-clean-python-integration.txt`、`r30-clean-ac7-*.txt`、`r30-fail-first-python.txt` |
| R30-5 | `r30-clean-java-targeted.txt`（跨语言类）、`r30-clean-python-unit.txt` |
| R30-6 | `r30-clean-java-full.txt`、`r30-clean-zero-external-network.txt`、`r30-clean-connections-observed.txt`、`r30-clean-ac7-*.txt`、`r30-fail-first-java-alert.txt`、`r30-fail-first-99-summary.txt` |
| R30-7 | `r30-clean-java-targeted.txt`、`r30-clean-python-integration.txt`、`r30-clean-python-full.txt`、`r30-fail-first-python.txt` |
| R30-8 | `r30-clean-00-worktree.txt`、`r30-clean-99-final.txt` 及全部 `r30-clean-*` |

## 十、发现逐条状态（F-66..F-92）

| 发现 | 级别 | 状态 | 修改位置 | 测试 |
|---|---|---|---|---|
| F-66 | S1 | 关闭 | `PaperService.java:882-893,1010-1015`；`PositionProtectionCloseSupport.java:250` | `f66_*` `:2173` |
| F-67 | S1 | 关闭 | `PositionProtectionCloseSupport.java:250`；`PaperPositionService.java:213-224`；`TradeTaskService.java:1116-1126` | `f67_*` `:2248`、`:2284`；并发类 `:133` |
| F-68 | S1 | 关闭（取舍 2） | `protection.py:5524`、`:5587`、`:6066` | `:4762`、`:4816`、`:4863` |
| F-69 | S1 | 关闭 | `protection.py:3372-3491`、`:4182` | `:3987`、`:4900`、`:4980`、`:4940` |
| F-70 | S1 | 关闭 | `protection.py:2526-2576` | `:5317`、`:5339`、`:5366`、`:5395` |
| F-71 | S1 | 关闭 | `protection.py:5399` | `:5048`、`:5179` |
| F-72 | S1 | 关闭 | `application.yml:30-31`；测试 `application.properties:17`；`AlertDispatcher`/`FeishuWebhookClient`/`FeishuAppClient` | `AlertOutboundDisabledInTestsTest` `:102`–`:162` |
| F-73 | S2 | 关闭 | `PositionProtectionCloseSupport.java:201-214`；`PositionProtectionActionExecutor.java:77-82,337-345` | `f73_*` `:2319` |
| F-74 | S2 | 关闭（取舍 4） | `PositionProtectionRules.java:32-43`；`ProtectionView.java:39`；`PositionProtectionQueryService.java:112-192` | `f58_*` `:1972` |
| F-75 | S2 | 关闭 | `create_runtime_executor_role.sql:53-60` | `DeepcoinMigrationSmokeTest:322-341`；`test_protection_integration.py:3870` |
| F-76 | S2 | 关闭 | `StrategyService.java:263-273`；`PositionProtectionRepository.java:68-81` | `k_deleteStrategy*` `:2696` |
| F-77 | S2 | 关闭（取舍 1） | `PositionProtectionActionExecutor.java:62-65`；`protection.py:148-160,4919-4974` | `:5451`、`:5538`、`:5587`；单测 `:753` |
| F-78 | S2 | 关闭 | `PositionProtectionCloseSupport.java:181-214` | `f78_*` `:2449`、`:2497`、`:2557` |
| F-79 | S2 | 关闭 | `protection.py:2303-2358` | `:1958`（加强） |
| F-80 | S2 | 关闭 | `protection.py:1441,1488-1514` | `:5629`；单测 `:806` |
| F-81 | S2 | 关闭 | `admission_api.py:53-54,183,355-369,442-503` | `test_admission_api.py` 9 条；`:5879`、`:5953`、`:6015` |
| F-82 | S2 | 关闭 | `protection.py:3372-3491`（不再 `_clear_naked`） | `:3987`、`:4980` |
| F-83 | S2 | 关闭（取舍 3） | `main.py:120-121,175-188`；`ac7_acceptance_check.py:763-784` | 单测 `:779`；脚本单测 |
| F-84 | S2 | 关闭 | `protection.py:1528` | `:5703` |
| F-85 | S2 | 关闭 | `admission_api.py:252-254,323-351` | `test_r30_seam_http.py:392`；跨语言场景 8；`:5879` |
| F-86 | S2 | 关闭 | 测试侧 | 跨语言场景 9 `:784` ↔ `:1364` |
| F-87 | S2 | 关闭 | `test_protection_cross_language.py:65-110` | `test_admission_api.py:532` |
| F-88 | S2 | 关闭 | `ac7_acceptance_check.py:90-92,220,249,602-653` | 脚本单测 |
| F-89 | S2 | 关闭 | `ac7_acceptance_check.py:303,499,629` | 脚本单测 |
| F-90 | S2 | 关闭 | `ac7_acceptance_check.py:150-162`；`deepcoin.py:470-473` | 脚本单测 |
| F-91 | S2 | 关闭 | 证据头与运行器 | `r30-clean-*` 日志头 |

未关闭的发现：无。未验证项与限制见 §十五。

## 十一、取舍、偏离与覆盖边界（请 A 复核）
1. **F-77 选「达阈值升级」而非无限退避**：持续冲突型结果达阈值即转 `MANUAL_REVIEW` 并告警，让需要人工介入的状态显性化；等待型码（如「部分平仓单在途」「撤单流中」）属正常等待，不计入阈值并重置计数，避免误升级。
2. **F-68 比评审示例更保守**：派工写「FILLED→正常收尾；CANCELED/REJECTED→MANUAL_REVIEW，或转人工」。B 的实现：零持仓**之前**已成交的走正常收尾；在已观测到零持仓**之后**兜底单才成交的转 `MANUAL_REVIEW/FALLBACK_FILLED_ON_ZERO`——持仓已为零又出现成交属于疑似超卖或零持仓观测过期，记成正常的 `fallback_filled` 会掩盖问题。
3. **F-83 选「修正文档与预检」而非解耦扫描**：见 §六。
4. **F-74 选「不下发 + 显式标志」**：有 UNKNOWN 腿时 GET 不下发 REARM/MARK_RESOLVED，并暴露 `requiresUnknownLegAcknowledgement` 供界面走人工确认流程。
5. **F-66/F-67 的置位统计用 eligible 口径**（排除撤单中/平台已终态的单），与 F-73 一致。
6. **F-66 的覆盖边界（未做，交 A/用户裁决）**：公开 `POST /api/v1/paper/orders` 平 REAL 持仓时，杠杆 >1 或做空会被 `PaperService.resolveOrderIntent` 的旧 LIVE 校验（`PaperService.java:2064`）先以 400 拦住，而该文件 `:665-672` 的注释本意是在解析出 REAL 归属后交给真实准入。J 分片曾为打通该路径放松此校验，主会话验收时判定为真实下单入口上的行为扩张（评审未要求、派工禁止扩大范围），已发回回退。因此 F-66 经 `/orders` 的暴露面目前只有「多头且杠杆=1」一种，置位已接上并有测试；杠杆 >1 或做空的 REAL 持仓目前无法经 `/orders` 平仓（也就不会产生未置位的全平）。是否放开该校验是独立的产品决定。
7. **F-72 采用外发总开关** `tradepulse.alerts.outbound-enabled`：生产默认开启（不改变生产行为），测试配置关闭；哑值 webhook 改回环并清理测试渠道；加回归保护测试。
8. **派工 §九 F-78 的 `filledContracts>0` 用例在基线上通过**：成交扣减第 29 轮已实现，本轮补的是覆盖测试，不是行为修复。

## 十二、新增与改动的测试清单
- **Java 新增测试方法（16 个 `@Test`，1535 → 1551）**：`PositionProtectionApiIntegrationTest` 29 → 37（`f58` 之外新增 `f66`、`f67` ×2、`f73`、`f78` ×3、`k_deleteStrategy`）；`PositionProtectionCancelLatchConcurrencyIntegrationTest` 1；`AlertOutboundDisabledInTestsTest` 4；`ProtectionCrossLanguageContractTest` 9 → 12（场景 8、9、10）。
- **Java 修改的既有测试**：`f58_allowedActionsMatchesPostPreconditions`、`DeepcoinMigrationSmokeTest.r20_executorRoleGrantsAllowRealExecutionStatements`、`AlertChannelKindApiTest` 的 2 条、`AlertChannelConfigEncryptionApiTest`、`AlertDispatcherUnsupportedKindTest`（见 §十三）。
- **Python 新增测试函数**：集成 24（文件 53 → 76，运行项 58 → 87）；执行器单测 3（23 → 26）；准入 9（17 → 26）；真实套接字 1 个函数 4 个参数用例（新文件）；跨语言 3（7 → 10，仅由 JUnit 驱动）；脚本单测 21（11 → 32）。
- **Python 修改的既有测试**：`test_protection_unknown_without_clordid_echo_stays_unknown_until_manual_review`（F-79 加强）、`test_protection_stop_trigger_single_scan_books_and_closes`（F-46/F-92 加强）、`test_protection_runtime_executor_role_minimal_privileges`（F-75 加强）、`test_protection_fallback_no_position_local_zero_closes_without_fallback_filled`（+3 条 `closed` 事件断言）、`test_protection_closed_cleanup_converts_submitting_and_escalates_unresolved`（仅夹具时序：把 SUBMITTING 时间前移 60 秒并清空替身侧该触发单，使查询窗口覆盖提交时刻；断言未改）、`test_protection_closed_cleanup_cancels_live_legs` → 替换为 `test_protection_closed_with_live_legs_and_position_escalates_not_cancels`（F-69）。

## 十三、既有断言的调整清单（均为新契约所必需，原测试意图保留）
| 测试 | 原断言 | 现断言 | 为什么必需 |
|---|---|---|---|
| `test_protection_closed_cleanup_cancels_live_legs`（已删除，由 `…escalates_not_cancels` 取代） | `assert len(unresolved) >= 1`；`assert p["status"] == "CLOSED"`；`assert all(l["status"] == "CANCELLED" for l in legs)`；`assert stack.fake.trigger_pending(DEEPCOIN_INST) == []` | 状态 `MANUAL_REVIEW`/`TERMINAL_LEGS_UNRESOLVED`、腿保持 OPEN 且挂单仍为 2、无新增下单请求、写重开事件与裸仓告警 | 派工 R30-1.4 明确要求：原用例固化了「带正持仓被静默清成 CLOSED」的错误状态 |
| `f58_allowedActionsMatchesPostPreconditions` | 断言 GET 下发 REARM/MARK_RESOLVED 而 POST 无确认 409（固化不一致） | GET 在有 UNKNOWN 腿时不下发这两项并置 `requiresUnknownLegAcknowledgement=true`；GET × POST 成对断言 | 派工 R30-3.1 明确要求改掉固化不一致的测试 |
| `DeepcoinMigrationSmokeTest.r20_executorRoleGrantsAllowRealExecutionStatements` | `position_protections`/`protection_legs`/`protection_actions` 的 INSERT 均为 true | `position_protections` INSERT 为 false，其余保持 true；正常路径的语句仍可执行 | F-75 收紧权限 |
| `AlertChannelKindApiTest.emailOnlyChannel_publishFails_andTestSendFails`、`legacyWecomRow_ignoredOnDelivery_andTestSendRejected` | 测试上下文里发布结果为 `FAILED`，note 为「暂无投递实现」「已下线忽略」 | 测试上下文外发关闭时为 `INBOX_ONLY`、note 含「已禁用」 | F-72：测试配置关闭外发后不会进入渠道循环；原语义由 `AlertDispatcherUnsupportedKindTest` 在显式开启开关下覆盖（`:42`、`:77`，`newDispatcher` 传 `true` `:128`） |
| `test_r29_scripts_unit.py` 夹具 | 对 `TRADEPULSE_ALLOW_MAINNET` 做 `delenv` | 显式设为 `"false"` | 预检改为 fail-closed 后，缺省即失败 |
| `test_protection_closed_cleanup_converts_submitting_and_escalates_unresolved` | 夹具里 SUBMITTING 时间为 NOW() | 前移 60 秒并清空替身侧该触发单 | F-70：查询窗口必须覆盖提交时刻，否则不能判定不存在（断言未改） |

未删除、未弱化任何其它既有通过断言。

## 十四、先失败后通过
见 §9.2 及 `r30-fail-first-*.txt`。

## 十五、边界、未验证项与建议 A 复核重点
- **未运行项**：(1) Web 构建与端到端——`apps/web/` 未改；(2) 真实交易所/测试网的 AC-7 执行——派工明确排除，需用户准备环境并另行授权；(3) 真实触发单、`clOrdId` 在真实交易所的接受性——未验证，文档已标注；(4) 各 `implementer` 分片按约束未运行 Java 全量，Java 全量与 Python 全量只由主会话在主检出与干净树上各跑一遍。
- **跨语言测试环境**：`test_protection_cross_language.py` 只在 JUnit 驱动下运行（真实 Spring + Testcontainers + 替身），无驱动时 10 项 skipped；Python 全量里的 13 项 skipped = 这 10 项 + 3 项既有跳过（本地行情数据不可用等，`-rs` 原因见 `r30-clean-python-full.txt`）。
- **连接采样的局限**：每秒采样一次，存活短于采样间隔的连接可能漏采；不观测 UDP/DNS；以进程链工作目录归属到本次运行。
- **证据运行的作废与补做（如实）**：干净树证据的第一次尝试因运行器的端口与容错缺陷作废；先失败证据前三次运行作废（未接采样器、选择范围不全、节点名抄写错误）；角色脚本步骤因证据库名不符补做一次。入库的全部证据来自 §9.1、§9.2 所列的那几次运行，作废的日志留在仓库外。
- **角色脚本按库名写死**：`create_runtime_executor_role.sql` 的 `GRANT CONNECT ON DATABASE tradepulse` 假定应用库名为 `tradepulse`（部署时的名字），不可按环境参数化。这是既有状况，本轮未改；提请 A/用户知悉。
- **自验性质**：Python 执行器分片的后半段由主会话亲自完成与验证；全部结论都是 B 的自验，等待 A 独立复核。
- **建议 A 重点复核**：§十一 的 8 项取舍（尤其 F-68 的成交后处置与 F-66 的覆盖边界）；`_set_manual_review` 的状态守卫是否覆盖全部调用点；覆盖合计判定在三个入口（`/orders`、逐仓平仓、`disable`）的一致性；跨语言场景 9 的时序钩子是否只做了一次真实操作。

## 十六、后台任务与子代理台账（交接时全部已结束，`PIR-Inflight: []`）

| 编号 | 类型 | 目的与写入范围 | 启动（+0800） | 状态 |
|---|---|---|---|---|
| T-20 | `Explore`（只读） | 排查 F-72 外发触发条件与测试基础设施；不改文件 | 09:24 | 已回收（09:33）；关键数字由主会话亲自 grep 复核 |
| T-21 | `implementer`（Java 分片 J） | `tradepulse-bootstrap/**`（F-66/67/73/74/76/77/78 与 F-75 断言） | 09:35 | 已回收：首轮 09:59 结束，范围 14 个修改 + 1 个新增测试类；定向 384/1/0/0，唯一失败是跨语言场景 6（Python 分片并行修改 `lastError` 所致，非 Java 改动）。验收发现 1 处越界（放松 `PaperService.resolveOrderIntent` 旧校验）发回，返工 10:03 结束；二次验收主会话复跑 6 个类 85/0/0/0 |
| T-22 | `implementer`（Python 执行器分片 P） | `protection.py`、`admission_api.py` 及其测试（F-68..71/77/79..85） | 09:35 | 失败：约 10:10 因模型周配额耗尽中止，无自述回报；遗留改动由主会话接管核对，11:03 由 T-26 接手 |
| T-23 | `implementer`（脚本分片 S） | `ac7_acceptance_check.py` 及单测、`deepcoin.py` 文档字符串 | 09:35 | 已回收：首轮 09:44 结束，范围 3 文件；验收发现 1 处（主开关一致性检查未按 `send_allowed()` 口径）发回，返工 09:47 结束；二次验收主会话复跑 42 passed、5 个子命令退出码一致 |
| T-24 | `implementer`（跨语言与告警零外网分片 X） | Phase A：Python 测试侧日志脱敏、`test_r30_seam_http.py`；Phase B：F-72 Java、跨语言场景 8–10、R30-7 REARM | 09:45 | Phase A 已回收（09:56）：范围 2 个测试文件，主会话复跑 4 passed、脱敏 5 类模式实测生效。Phase B 10:08 开始，10:44 因模型周配额耗尽中止；11:03 续接，11:21 验收：主会话复跑 8 个类 44/0/0/0，飞书外发行 0，52 条 `[cross-language]` 记录中令牌明文 0 |
| T-25 | 主会话后台命令（只读） | 等待配额重置时间的计时任务 | 10:50 | 已停止（11:03 用户更换模型后停止，未到触发时间，未写任何文件） |
| T-26 | `implementer`（Python 执行器分片 P2，接手） | 审计并补齐 P 的遗留改动 | 11:05 | 失败并已停止：首次回报因上游流中断失败，续接后 70 分钟以上无任何文件写入、无测试运行，主会话 12:23 停止；其后由主会话亲自完成该分片的审计、补齐与验证 |
| T-27 | `implementer`（文档分片 D） | `docs/superpowers` 三份文档对齐；不运行构建或测试 | 11:05 | 已回收：范围 3 文件，均在允许路径内 |
| T-28 | 主会话后台命令 | Java 全量预检（主检出） | 约 11:23 | 已结束（11:33）：1614/0/0/0，`BUILD SUCCESS`，10 分 13 秒，飞书外发行 0 |
| T-29 | 主会话后台命令 | Python 全量预检（主检出，验收用隔离库） | 12:23 | 已结束（12:30）：保护集成 87 passed，全量 1489 passed / 13 skipped |
| T-30 | 主会话命令 | 基线 `67e2345` 上的先失败试跑（排查用，日志无完整头） | 12:30 | 已结束（12:34）：Python 65 项中 56 失败，Java 45 项中 8 失败 + 1 错误；其结论由 T-36 以带完整日志头的方式重做 |
| T-31 | 主会话后台命令 | S 的干净 worktree 证据运行（`r30-clean-*`），第 1 次尝试 | 12:43 | 失败并已停止（13:09）：Java 定向 473/0/0/0、Java 全量 1614/0/0/0 通过后，隔离库容器端口冲突且运行器无限等待（§9.1） |
| T-32 | 主会话后台命令 | 等待 T-31 退出后接续先失败运行的等待任务 | 12:44 | 已停止（13:10，随 T-31 一并停止），未启动任何步骤 |
| T-33 | 主会话后台命令 | S 的干净 worktree 证据运行，修正运行器后从头重跑 | 13:12 | 已结束（13:37）：见 §9.1 |
| T-34 | 主会话后台命令 | 等待 T-33 退出后接续的等待任务与先失败运行第 1 次 | 13:12 | 已结束（13:40）；该次先失败运行未接连接采样，作废另存，由 T-36 取代 |
| T-35 | 主会话命令 | 角色脚本步骤补做（`r30-clean-executor-role-2.txt`，轻量，不属重型命令） | 13:40 | 已结束（13:40）：EXIT=0 |
| T-36 | 主会话后台命令 | 先失败证据运行（`r30-fail-first-*`）：第 2 次（13:43–13:46）选择范围不含既有用例的加强断言与脚本单测，第 3 次（13:49）因节点名抄写错误致 pytest 退出码 4，两次均作废另存；第 4 次 | 13:52 | 已结束（13:55）：见 §9.2 |

验收用隔离库容器 `tradepulse-r30-py-pg-accept`、`tradepulse-r30-py-pg-p2` 与两个临时 worktree 已在交接前删除。

## 十七、阻塞与检查点记录
- **阻塞（10:10–11:03 +0800，`ITERATING / BLOCKED`）**：`implementer` 子智能体所用模型的周配额耗尽。P 分片约 10:10 中止，X 分片 10:44 中止；重置时间 2026-12-23 11:57:20 +0800。等待期间主会话只做只读核对与测试复跑，未修改任何源码，并于 10:47 保存检查点。用户 11:03 更换模型后恢复为 `ITERATING / ITERATING`，检查点记录保留下方。这段时间不计入有效工作。
- **检查点时的实测状态**（主会话 10:44–10:47 亲自运行）：Java `test-compile` → `BUILD SUCCESS`；Python 单测 105 passed；保护集成 87 passed（第 29 轮基线 58）。
- **恢复后的额外说明**：接手 P 的 T-26 再次停摆（见 §十六），主会话接管。两次停摆都没有造成范围外改动：源码提交前以 `git status` 核对，39 个文件全部在派工允许路径内。

<details>
<summary>检查点 2026-12-23 10:47 +0800 的文件清单（相对任务根；当时的字节 SHA-256，仅供追溯，最终内容以 S 为准）</summary>

| 文件 | 状态 | 归属 | SHA-256 |
|---|---|---|---|
| `runtime/python/tests/test_admission_api.py` | 修改 | P | `d3b1321d6ad8294a15165f99f0845054866b2bb914a2b99da6c9a695d1cb0e6f` |
| `runtime/python/tests/test_protection_cross_language.py` | 修改 | X | `4f3a73b61c51ddea313ff420742fc40c9cff5f3082db56d3dfdfac3660776ad4` |
| `runtime/python/tests/test_protection_executor_unit.py` | 修改 | P | `fbc241145ec1b332148e9cf570da98a01799d989d037ad94ff6127b84e126571` |
| `runtime/python/tests/test_protection_integration.py` | 修改 | P | `ab022f9b12c0e214f01ee639c7cc2ee1eb0ff2ff3c6f27c40ae99cfea36b7e93` |
| `runtime/python/tests/test_r29_scripts_unit.py` | 修改 | S（已验收） | `0a27c13429b7a2f4c41dc27c1b56f8b29195094c488f97c414da9e2516d18ca4` |
| `runtime/python/tradepulse_runtime/execution_engine/admission_api.py` | 修改 | P | `71f684c8ec889df611fbef54498ad00d8e79d7f7ebf134bb40199ab16e747500` |
| `runtime/python/tradepulse_runtime/execution_engine/deepcoin.py` | 修改 | S（已验收） | `304c235132a3bce047830ee3ff36b9235818b4c9d1212c486ae90729d693b296` |
| `runtime/python/tradepulse_runtime/execution_engine/main.py` | 修改 | P | `f832b32e09144d49962972d814c685a80591719768a38ded6d37d01d9a92c388` |
| `runtime/python/tradepulse_runtime/execution_engine/protection.py` | 修改 | P | `02413eb62014f705c61f72beba84ac7ab698c1c80521191d70e4565519196848` |
| `scripts/e2e/ac7_acceptance_check.py` | 修改 | S（已验收） | `fb8573291d33371ab7d4d434ff3b51ef0f283ce19d87a773a21aecab2d0a0d20` |
| `tradepulse-bootstrap/scripts/create_runtime_executor_role.sql` | 修改 | 主会话（F-75，单文件例外） | `cf94c6c571538de1bf754bb27ab7a65bc7db5459f0fc11480f9886b2c010aa26` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/alert/service/AlertDispatcher.java` | 修改 | X（Phase B） | `fa71984b761701a52c5c9f1ade6c6bf5e15ba3ad3d3a8b3b1ad8e28c27535c33` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/alert/service/FeishuAppClient.java` | 修改 | X（Phase B） | `5e5122526022e612faca309860cc76480ce1516f78fec3c2e6f9c9294e3d4d0` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/alert/service/FeishuWebhookClient.java` | 修改 | X（Phase B） | `9677accd8a7216448666e7118217110c123070ba474f5d642a7d67c7d012856` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/service/PaperPositionService.java` | 修改 | J（已验收） | `bb129ad226a5e0ab628a0bb306f5e0ed372cb0422d4ef318a4ba561983f75d45` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/service/PaperService.java` | 修改 | J（已验收） | `2fc14167ca1f1e2f3c04096c53f320f70455041ddcc16c5255a302f5745d5282` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/dto/ProtectionView.java` | 修改 | J（已验收） | `53c4cefa293c7a11a7479111323ffe2458218938213f86f62331c871dbe830ed` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/repo/PositionProtectionRepository.java` | 修改 | J（已验收） | `72a00b62b92c81fea744fac1a689b3ec0ac2188a55340890f6dfdce86d9d4c25` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/service/PositionProtectionActionExecutor.java` | 修改 | J（已验收） | `eb5bddb76453059e86d4d8930cbb2fc7c6e9b234ce0287ea24111c3346f86d88` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/service/PositionProtectionCloseSupport.java` | 修改 | J（已验收） | `f761ddec9abb1446c208b1c0e78bb414d00f6e7f79d35a4b3a424d5537eb4c19` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/service/PositionProtectionQueryService.java` | 修改 | J（已验收） | `96674eafd412ddc33a6cb2d259c662227aa32cdbfa94b19f35aeb1df247aae7e` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/service/PositionProtectionRules.java` | 修改 | J（已验收） | `a1dba20969998cc8a581bba37aa2d83abb6795b622cc9ccd2e60ae30147aff20` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/service/StrategyService.java` | 修改 | J（已验收） | `79d3c6a88055e98615578966f1ffdd0eb5e4fce34bc3baabac4c12538fd711f5` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java` | 修改 | J（已验收） | `ac47e79c40b00085414cb18902ff237e35e48ba5f785a120339ff162ec0f321a` |
| `tradepulse-bootstrap/src/main/resources/application.yml` | 修改 | X（Phase B） | `c249b9b14b663d195eaf926323689e8f9dc3fae37f929505cea448c46f1c12e6` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/alert/service/AlertChannelConfigEncryptionApiTest.java` | 修改 | X（Phase B） | `799b21d95aa18900f20e8edd6200e5d79559bad590d3c3a42e5df59f075adf2d` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/alert/service/AlertChannelKindApiTest.java` | 修改 | X（Phase B） | `d483aaaa6789c011f6ae4030a0a34f2f2726e4ee17bab4acebd82cb1d2edb455` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/alert/service/AlertDispatcherUnsupportedKindTest.java` | 修改 | X（Phase B） | `6b19ef0b80e0e887b7883ea3eb577ae506e41d1105c752c090ba1d6cc80b6c41d` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/exchange/deepcoin/DeepcoinMigrationSmokeTest.java` | 修改 | J（已验收） | `a4025f9a7cce507ca76c41010922045e487cca06be8aae575654ec40364cb476` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/execution/support/RealExecutionFixtureService.java` | 修改 | J（已验收） | `63c948d20ad83ab9030a9df004c0873c6516312ceb87d362b81d6572e428da2` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/protection/PositionProtectionApiIntegrationTest.java` | 修改 | J（已验收） | `ebfbd4da56c4c8b10b1c98d6fcb9b9c6670e883219b078d369935c0ba707af94` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/protection/ProtectionCrossLanguageContractTest.java` | 修改 | X（Phase B） | `8ad70f39c86dcefc7b5a1444e98ddc2d2d71983ec9c9dcd790028128a8e22c1c` |
| `tradepulse-bootstrap/src/test/resources/application.properties` | 修改 | X（Phase B） | `a059fd1ae27d754d11c48bb031e8f912320dfba74546fa9c7fc1ba18f5bfd00a` |
| `runtime/python/tests/test_r30_seam_http.py` | 新增 | X | `9e4398efbbeaf00cb55e13d69f269a80c7d862efda92761a545189588b4a09d2` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/alert/AlertOutboundDisabledInTestsTest.java` | 新增 | X（Phase B） | `35c83df8a4ca5f98f192f53063d1c8f70e01939a8dc19d9d465903fdab7098ff` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/protection/PositionProtectionCancelLatchConcurrencyIntegrationTest.java` | 新增 | J（已验收） | `7670c316dac3c16f9061075214b10861cd5a03ac256c39350976b986ec72d987` |

</details>

## 十八、状态文件与交付说明
- `state.yaml` 只改了 B 负责的进度字段：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 30`、`workspace.current_revision: 12fee0db24b1a310d308921e87c76edaffe6280a`、`current_dirty_files: []`、`next_action` 指向 A 独立复核。未改 `constraints`、`acceptance_criteria`、`history`（未自行追加条目）与 `plan.md`；未改 `iterations/029/` 下任何文档。
- 执行完成，等待评审。B 不自动开始下一轮。
