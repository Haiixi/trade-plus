# PIR 2026-12-13-001 第 29 轮返修提示词

Prompt status: READY
PIR-Iteration: 29
PIR-Required: ["R29-1", "R29-2", "R29-3", "R29-4", "R29-5", "R29-6", "R29-7", "R29-8"]
接收方：B（实施）
来源：A 对第 28 轮交付的独立评审 `iterations/028/review-report.md`（结论 **CHANGES_REQUESTED**，执行者评分 50/100，本轮 1/6 仅 R28-5 PASS；AC-1..AC-6 保持 PASS，AC-7 仍 UNVERIFIED，整体 6/7）。本文件是第 29 轮**缺陷返修**派工，不扩大范围、不重开新能力。

## 一、任务与不可变约束

- 任务 `2026-12-13-001-crypto-trade-lifecycle`，批次 `pir/2026-12-13-001-crypto-trade-lifecycle/`，第 29 轮。基线：A 第 28 轮评审文档提交（`git pull --ff-only` 后 `git log -1` 即本评审提交；其父提交为第 28 轮交付报告 `0cad10f`）。分支 `features/261213-trend-smc-full-chain`。原始被审源码 `85ee23d14dd1181dd6f0ecc2dff9899d519e5c7f` 已在本基线历史中，直接在其上返修。
- 只允许在现有分支推进；允许路径以 `state.yaml` 为准：`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`（`apps/web/` 可改但本轮不要求）。禁止改 A 的历史评审/实施报告（`iterations/028/` 下已有文档不可改）、禁止改 `history`、禁止改 `plan.md` 已裁决结论。若需数据库变更，在 V71 之后追加新迁移（V72+），不要改已合入的 V71（除非仅修正未被使用的注释/索引且报告说明，优先新迁移）。
- **禁止**使用或回显真实 Deepcoin 凭据，禁止真实下单、访问真实交易所/测试网、读取真实资金。验证只用隔离 PostgreSQL（既有 Testcontainers / 本地 docker PG 方式）、测试凭据与本地回环 HTTP 替身。真实执行开关与保护开关默认关闭；不解锁真实使用；不把 AC-7 或其子项标 PASS（AC 状态由 A 评）。
- D3「仅本交易」约束不放宽；既有 `ExecutionBucketGate` 锁序（账户→桶→业务行）与账本 Decimal 口径不变；不调用交易所设置杠杆/保证金模式/持仓模式/划转等写接口。
- 不得降低标准、不得把未运行检查写成 PASS、不得把 B 自述当 A 独立证据。既有通过断言不得删除/弱化；确需调整时说明保护新时序/新契约所必需并保留原测试意图。上一轮报告与实际不符之处（PIR-Checks 全 PASS、`-Dtest` 占位、证据在未提交树运行）本轮必须修正并如实表述。
- 本轮**明确不做**：新的保护能力扩张、Web 保护面板（仍可顺手做，非必达）、真实 Testnet/Demo 的 AC-7 执行（依赖用户准备环境与另行授权）。只修 §三的 S1/S2 与证据问题。

## 二、接手条件与交付步骤

1. **先拉取再动手**：`git pull --ff-only` 取到 A 的第 28 轮评审提交，记录拉取前后 SHA；读 `state.yaml`、本提示词、`iterations/028/review-report.md`（§四逐条 F-44..F-65 及行号）、`iterations/028/implementation-report.md`、`iterations/028/repair-prompt.md`（R28-1..R28-6 原始要求），再读涉及源码。拉取失败或分叉按规则记 `BLOCKED`，不得绕过。
2. 开工前把 `state.yaml` 更新为 `phase: ITERATING` / `status: ITERATING` / `iteration: 29`，`workspace.current_revision` 保持被审源码 `85ee23d14dd1181dd6f0ecc2dff9899d519e5c7f`，写本轮 `next_action`；只改 B 负责的进度字段，不动 A 的约束/历史/AC。
3. 按 §三～§七返修；§八为自验、干净树证据、时间与报告格式。
4. 全部完成后**先提交并推送本轮源码/测试/文档**，得到源码提交 SHA；再在**该提交的干净工作树**（`git status --porcelain` 为空）上重跑 §八要求的回归并保存原始日志（日志头必须记录 `git rev-parse HEAD`、`git status --porcelain`、实际命令）；随后写 `iterations/029/implementation-report.md`（`COMPLETED` 或如实 `PARTIAL`/`BLOCKED`），更新 `state.yaml`：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 29`、`artifacts.repair_prompt: iterations/029/repair-prompt.md`、`artifacts.implementation_report: iterations/029/implementation-report.md`、`artifacts.review_report: iterations/028/review-report.md`、`workspace.current_revision`: 本轮源码提交 SHA、`current_dirty_files` 如实清空、`next_action` 指向 A 独立复核；**不要**自行往 `history` 加条目；提交并推送报告、证据、state。回复 A「执行完成，等待评审」（或如实 PARTIAL/BLOCKED），不要自动开始下一轮。

## 三、R29-1 保护生命周期主路径（F-44、F-45、F-46、F-49、F-53）

**必须做到：**

1. **F-44 部分平仓不得撤销保护**：`PaperPositionService.java:217–238` 的 `markProtectionCancelRequested(position)` / `markCancelRequested(taskId, now)` 目前只在创建平仓单后无条件执行。改为只在该任务真实持仓**即将归零/已归零**（全平单覆盖全部持仓，或平仓成交后剩余持仓为 0）时置 `cancel_requested_at`；部分平仓/减仓后必须保持剩余持仓的保护仍然有效（数量随新持仓更新）。若确因平仓在途需临时停挂，也不能永久置闩锁，须在全平完成、成交入账后由正常归零路径撤腿；任何使剩余仓位裸奔的中间态必须持续裸仓告警、可恢复，不允许 `_update_naked` 被闩锁静默。
2. **F-45 保护撤销闩锁与 REARM 一致**：`PositionProtectionActionExecutor.applyRearm`（L151–186）与消费侧 `protection.py:2650/2850/3796–3798/3959–3968` 必须一致：合法的 `REARM` 在同一个原子迁移里清除 `cancel_requested_at`（以及旧兜底引用/旧重试周期状态，见 F-52），使执行器能按**新代次** `client_order_id` 重挂保护；不得残留旧 `fallback_order_id` 造成误判。非法状态仍 409/422 带错误码并写事件。严禁清除 `cancel_requested_at` 后重发旧代次的通知/旧腿。
3. **F-46 零持仓不等于可跳过 TRIGGERED 腿**：`protection.py:3980–3984` 先 `_handle_zero_position` 即 return，`_handle_zero_position:3697–3774` 只处理 PENDING/OPEN、blockers 含 TRIGGERED，也不执行 `_monitor_legs` 的成交查询入账。改为：零持仓时仍必须先查询并对 `TRIGGERED`（及任何可能已成交）腿做成交入账与终态收敛（含 F-49 的残余量处理），再判断两腿终态是否允许 `CLOSED`；不得因 `pos_qty<=0` 让已成交保护腿永不入账、保护永不终态。
4. **F-49 已触发腿残余量**：`protection.py:3031–3039`（TRIGGERED 只查成交不撤剩余量）、`3120–3158`（仅撤非 triggered 兄弟腿）。任一腿出现任意成交（含部分）后，除撤销兄弟腿外，还要撤销该触发腿自身的剩余未成交量（或证明交易所端已全成/已撤）；入账前/后做“累计平仓量 ≤ 原持仓量”校验，超卖必须显式异常/人工处置并写事件。不得只靠注释声称不超卖。
5. **F-53 终态须核对全部腿**：`PositionProtectionActionExecutor.applyMarkResolved`（L220–258）与 `protection.py` 的 `_cleanup_terminal_legs:2307–2338` / `_transition_closed` 不得跳过 `TRIGGERED`/`UNKNOWN` 等非终态腿而直接 `CLOSED`；`MARK_RESOLVED` 除“真实持仓=0”外还必须确认无在途腿（或对无法确认的腿显式转人工异常态并告警，不得假收敛）。终态清理覆盖所有非终态。

**证据要求**：为以上每条给出先失败后通过的真实 PG/Python 集成或 Java 测试（关键断言行号写入报告）：① 部分平仓 0.2/1.0 后剩余 0.8 仍被保护腿覆盖/可重挂且无静默裸仓，全平后撤腿并 CLOSED；② REARM 后新代次 clOrdId 挂上（REST 与调度两条入口各一）；③ STOP/TP 触发成交 → 一轮执行器 → fills/positions/accounts/allocations/orders 更新且保护 CLOSED，不依赖人工改库；④ 部分成交后残余委托被撤/超卖被拒绝并有事件；⑤ 存在 TRIGGERED/UNKNOWN 腿时 MARk_RESOLVED 被拒或转人工，不直接 CLOSED。

## 四、R29-2 并发挂腿与兜底安全（F-47、F-48、F-50、F-52）

1. **F-47 并发挂腿唯一性**：`protection.py:2647–2679/2700–2719/2766` 的 `attempt_no`/`clOrdId` 在锁外计算、锁内只按保护状态与 `MAX(attempt_no)` 顺延，两个扫描可各插一条并各发一张触发单。改法（择一并写设计）：把“判定该腿是否已有有效代次/在途代次 + 选代次 + 插腿 + 发单意图”合入同一串行化临界区（行锁保护自身/事务/ advisory lock），后到者必须 SKIP/等待而不得插新代次；或锁内先查该保护该腿是否存在非终态腿（含 PENDING/OPEN/UNKNOWN/TRIGGERED 等），存在即不得创建。目标：同一保护同一时刻每腿至多 1 张活触发单、至多 1 条在途腿记录、`clOrdId` 不重复。必须有真实双连接/双线程并发测试（不是顺序两个连接），断言替身请求计数与腿行数。
2. **F-48 自动兜底前先撤活腿**：`protection.py:3200–3255` 建 FULL_CLOSE action 时若仍有 OPEN/PENDING 保护腿（纯单腿失败时常见），必须先确保全部活腿撤销并达到终态（或至少进入可证明不会再成交的状态），再派发全平；`3960–3968` 的撤腿不能只靠 `cancel_requested_at`。测试：TP 仍 OPEN、STOP 重试耗尽触发 FULL_CLOSE → 市价全平前 TP 已被撤（或平仓量扣减防止重复卖），最终持仓=0、无反向仓/超卖，替身成交记录可核对。
3. **F-50 兜底只能复用覆盖全仓的在途平仓单**：`PositionProtectionCloseSupport.java:102–127` 的 `findInFlightCloseOrder` 不得把任意未终态平仓单（例如 0.2/1.0 的减仓单）当作 `EXISTING_CLOSE` 成功；`PositionProtectionActionExecutor.java:267–291` 与 `protection.py:3328–3392/3489–3557` 的 APPLIED/fallback 判定必须要求该单覆盖该任务全部剩余真实持仓，且终态为已成交；覆盖不足的在途单应等其终态（撤单/成交）后再下全量平仓，且不产生第二张全平单。测试：预置部分平仓在途单时 FALLBACK_CLOSE → 最终下全平单并持仓归零；重复调用幂等不出现第二张。
4. **F-52 自动兜底周期幂等键可重入**：`protection.py:3201–3236` 固定 `AUTO_FALLBACK_KEY="auto-fallback"` 且 `ON CONFLICT DO NOTHING` 回查旧行，首次 FAILED 后永不再次派发。改为每轮兜底周期使用可区分幂等键（例如基于保护状态代次/`fallback_cycle`/attempt），同一周期内重复调用仍幂等（不产生第二张全平），REARM 后清除旧周期状态；`_dispatch_fallback_action` 不得因旧 FAILED 行永久空转。测试：第一次兜底被拒 → action FAILED、保护 MANUAL_REVIEW → REARM → 再次耗尽 → 能再次派发并成功；同周期重复只产生一张平仓单。

## 五、R29-3 UNKNOWN 证据口径与 REARM（F-51）

- `protection.py:1823–1869` 的 UNKNOWN 对账目前把空列表、或列表含 `clOrdId` 字段但无匹配，判定 `ambiguous=False` → `_resolve_unknown_not_created`（置腿 REJECTED、允许人工 REARM 重发）。这直接违反 R28-2.2 原文「接口不可用或**查不到** → 保持 UNKNOWN 并升级 MANUAL_REVIEW/告警，绝不自动重复挂单；只有证据证明前次未创建/已撤销且经人工 REARM 才开新代次」。
- 改为：**空列表、无 clOrdId 回显、无匹配、结果不完整/分页未尽、查询失败/超时，一律保持 UNKNOWN（不置 REJECTED、不允许自动或人工开新代次）**；只有当交易所给出明确否定证据（可查证的订单不存在且查询窗口完全覆盖请求时间；或请求方拿到确定的业务拒绝/确定未创建响应；或撤单确已生效）时才可收敛到确定状态，人工 REARM 亦须以旧单已确认无效为前提。`REARM` 在 UNKNOWN 未证实时 409/422 带错误码+事件。
- 测试：覆盖空列表、clOrdId 不回显、分页/窗口未尽、查询超时、确定拒绝、确定撤销六种场景，断言腿状态/保护状态/是否允许 REARM/是否发过新单（替身请求计数）；并保留 `test_deepcoin_trigger_adapter.py` 等既有用例通过。

## 六、R29-4 跨语言接缝与契约统一（F-54、F-55、F-56、F-58、F-60）

1. **F-54 真实跨语言闭环**：Python 保护执行器的内部调用必须对准**真实 Spring 应用**（真实 Java + 真实 PostgreSQL，可用本地 Testcontainers/本地 Docker PG；Python 通过 HTTP 调运行中的真实内部接口；不需真实交易所）。至少覆盖 `FALLBACK_CLOSE` 的：全仓成功、`NO_POSITION`、`EXISTING_CLOSE`（部分在途与全仓在途）、拒绝/失败、UNKNOWN/超时；统一 `NO_POSITION`/`EXISTING_CLOSE`/APPLIED/FAILED 的响应与 Python 处理：真实 Java 返回 `NO_POSITION` 时 Python 不得记为 APPLIED、不得发无对应成交的 `fallback_filled` 事件（并解释真实 Java 当前返回 `applied=true, code=NO_POSITION, STATUS 不变` 的语义，二者必须一致并写入 API 文档）。测试必须证明 Python 实际收到了真实 Java 的 HTTP 响应（如日志/断言行记录真实端口与响应体），不得再用自拟 JSON 假件代替并称“真实全链路”。若环境实在不具备，如实标 BLOCKED 并说明缺口，不得写 PASS。
2. **F-55** 去掉 `fallback_submitted`/`fallback_failed` 重复审计事件（Java `PositionProtectionActionExecutor.java:376–377/475–476` 与 Python `protection.py:3377–3390/3429–3441` 各写一次）；规定唯一写方及事件名并在设计/API 文档写明。
3. **F-56** `admission_api.py:206–213` 区分 4xx 永久错误（401/403/路径/契约错误）与 5xx/超时可恢复错误：4xx 不得无休止 `unavailable` 退避，应显式失败+告警（写事件），重试仅用于可恢复错误。
4. **F-58** `TradeTaskQueryService.java:178–180` 计算 `allowedActions` 必须与 POST 动作执行使用同一规则（考虑在途兜底 `hasInFlightFallback` 等），不得 GET 宣称可 REARM 而 POST 409 `FALLBACK_IN_FLIGHT`；补 API 测试。
5. **F-60** `PositionProtectionRegistrar.java:210–212` 对非 `LONG/SHORT` 的 side 不得 fail-open 当 LONG；建立严格白名单（若需兼容 BUY/SELL 明确映射并校验一致），非法输入拒绝并记可诊断事件。对设计文档声称校验但代码未校验的 `contracts` 缺失/非法（`PositionProtectionRegistrar.java:125–131/152`、设计 §5）二者对齐：要么加校验并按文档拒绝/诊断，要么改文档说明实际行为，不能互相矛盾。

## 七、R29-5 配置、脚本、安全与文档（F-57、F-59、F-61、F-64、F-65）

1. **F-57** `scripts/e2e/ac7_acceptance_check.py:314–318` 的 `network.none` 与 `write_path.disarmed_by_design` 必须从实际配置/环境读取判定（开关默认值、是否有真实凭据 env 名存在、token 是否为空等，不打印秘密值），不得常量自证 True；保留只读、无网络。更新 `iterations/029/evidence/` 自测日志（含 --plan/--preflight/--verify/--rehearsal）。
2. **F-59** 保护轮询与自动全平不应与真实执行主开关无条件绑定：`main.py:105–129/240–245` 增加独立保护扫描/自动兜底开关（默认关闭；测试配置显式开启），并把运营语义写进设计/API 文档（“只观察不自动兜底”可行）。开关默认值不得改变非测试配置的真实执行默认关闭。
3. **F-61** 审计留存与最小权限：`V71__position_protection.sql:12–14/99/113` 的 `ON DELETE CASCADE` 会级联删除保护/腿/事件/动作审计；改为不随业务行硬删的留存策略（`ON DELETE RESTRICT`/软删/归档，任一，写明取舍并迁移，优先 V72 新迁移；确需改 V71 仅在未发布且报告说明）。`create_runtime_executor_role.sql:53–55` 给执行器四表 `DELETE`、事件表 `UPDATE` 超出所需；收紧为事件 append-only、动作/保护按需最小权限，并保证执行器所有正常路径仍有权限（测试/迁移校验）。
4. **F-64** `protection.py:13–14` 过时模块注释与实现一致化；**F-65** 报告与文档表述统一（触发单字段“CCXT 字段 + clOrdId（真实交易所是否接受未验证）”；设计/API 与实现逐字段核对后的 `contracts` 等）。

## 八、R29-6 测试断言补齐（F-63）

- 超卖断言要真实断言 `fills` 实际条数/成交总量/持仓不为负（`test_protection_integration.py:878–898` 目前只有注释）；并发挂腿（F-47）、与真实提交器/对账共存（若保留）必须是真实并发（双连接/双线程/独立事务），不能只顺序执行或新连接；`PositionProtectionRegistrationIntegrationTest.java:322–338` 的“同事务原子性”要补真实 DB 失败回滚验证（如约束冲突/注入异常后断言无保护残留）或改称其证明范围。所有新增/修改测试在报告中列出类、方法、关键断言行号与最坏值。

## 九、R29-7 干净树回归、证据与报告（F-62 及上一轮口径问题）

- **强制顺序**：(a) 提交本轮全部源码/测试/文档并推送 → 得到源码提交 SHA S；(b) `git status --porcelain` 为空后，在 S 的干净工作树运行全部回归；(c) 日志头记录实际 `git rev-parse HEAD`（必须=S）、`git status --porcelain`（必须为空）、实际完整命令（不得再用 `<28 classes>` 占位）；(d) 提交报告、证据、state 并推送。日志文件时间戳必须晚于 S 的提交时间。
- **回归范围**：Java 保护定向测试 + Java 全量（命令写明；上一轮 1576 用例基线，修后更新精确计数）；Python 新增/改单测 + 集成 + 全量（上一轮 1330 passed/3 skipped 基线）；Web 未改则明确未重跑，若改则跑相关测试并报告；若改了 `create_runtime_executor_role.sql` 或迁移，补迁移/权限验证。所有原始完整日志存 `iterations/029/evidence/`（文件名、测试类、总数、失败数、时间与报告一致；不能只存截断摘要）。
- **报告** `iterations/029/implementation-report.md`：顶部 `PIR-Iteration: 29`、状态（COMPLETED/PARTIAL/BLOCKED）、执行者 B、派工提示词路径与来源（`iterations/028/review-report.md`）；Git 拉取前/后 SHA 与新增提交、源码提交 SHA、报告提交 SHA、远端引用核对、工作区剩余改动；开工/恢复/结束时间（带时区）与有效工作分钟、派工预估 vs 开工确认 vs 实际偏差；修改文件（含迁移版本号）；**逐条 F-44..F-65 的关闭/未关闭状态、修改位置、新增测试与关键断言行号（失败→通过）**；未运行项与原因；限制/未验证项（真实触发单、真实测试网、跨语言测试所用 DB/端口）；后台任务与子代理台账（交接时不得有运行中；`COMPLETED` 时 `PIR-Inflight: []`）。
- **PIR-Checks** 逐条列 `R29-1`..`R29-8` 的 PASS/FAIL 及最坏值/关键断言、实际命令；`PIR-Evidence` 逐项对应；不得用第 28 轮结果充数。旧证据不删但不得当作本轮通过依据。
- **时间预估（A 基线）**：约 **180 分钟（120–300 分钟）** 有效工作。依据：生命周期主路径 F-44/45/46/49/53 约 40–80 分钟；并发/兜底 F-47/48/50/52 约 30–60；UNKNOWN/REARM F-51 约 15–30；跨语言接缝 F-54 及契约 F-55/56/58/60 约 30–60；配置/安全/脚本/文档 F-57/59/61/64/65 约 15–30；断言补齐、干净树回归（Java 全量约 36 分钟一轮 + 定向 + Python 全量）与报告约 30–50。若开工复核需修正上界，写明依据；上界超过 A 上界 2 倍（600 分钟）先向用户说明并保存检查点；有效时间超过当前上界且必达未全过时保存 `PARTIAL` 检查点并告知已完成/剩余/在跑/新预估。
- **后台任务与子代理**：按 PIR 规则登记、对账、交接前全部回收或停止（会写文件的不得留运行中）；`COMPLETED` 送审前 `PIR-Inflight` 为空。等待评审/恢复时不得私自继续下一轮。

## 十、交接回复必须包含

拉取前/后 SHA、源码与报告提交 SHA、开工/结束时间与有效工作分钟；实际修改文件（按目录/文件列出）；每条 `R29-1..R29-8` 的 PASS/FAIL 与命令、原始日志路径、关键断言行/最坏值；逐条 F-44..F-65 关闭情况；新增与改动测试清单；所有未运行项与原因；已知限制、未验证项（真实触发单/真实交易网/跨语言测试环境）；是否触及真实凭据/网络（必须为否）；工作区剩余改动。只完成部分则 `PARTIAL`/`BLOCKED` 如实，不写 COMPLETED。
