# PIR 2026-12-13-001 第 29 轮独立评审报告

- 结论：**CHANGES_REQUESTED**（返回返修）
- 评审：A（独立评审）；日期：2026-12-23（Asia/Shanghai）；PIR 版本：2.3.0
- 送审实施报告：`iterations/029/implementation-report.md`（B，`COMPLETED`，报告提交 `7c18d4cceaa4da8b76eadf698de097c725c9b9fe`）
- 送审源码：`3036322e619f3a6ec0eb1f7fe1a4ce140f2fd14d`（父提交 `b817910099108ed1616242093dd40d88117f4db2`）
- 送审源码范围：`b817910..3036322` **35 files changed, +10403 / −1042**（全部在 `allowed_paths` 内；无 `pir/` 进入源码提交）
- 评审前状态：`phase: REVIEWING` / `status: REVIEWING`（上一轮 `ITERATING / CHANGES_REQUESTED`，`iteration: 29`）
- 本轮终态：`phase: ITERATING` / `status: CHANGES_REQUESTED`，整体 **6/7**（P1 2/3：AC-5、AC-6 PASS，AC-7 UNVERIFIED）

## 结论

- **CHANGES_REQUESTED**：第 29 轮返修质量较上一轮显著提升（22 项旧发现中 10 项关闭、12 项未关闭或部分修复，新增真实跨语言闭环与干净树证据），但仍有 **7 项 S1 阻断**、20 项 S2 及测试/证据口径问题，批次不能验收。
- `PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"PASS","AC-5":"PASS","AC-6":"PASS","AC-7":"UNVERIFIED"}`（AC-1..AC-6 沿用第 27 轮通过；本轮未重新验收 P0/P1 全量，仅复核本轮交付与 P1 保护能力前置）
- `PIR-Inflight: []`
- 整体进度：AC-1..AC-6 通过，AC-7 仍 `UNVERIFIED`（6/7）；P1 仍 2/3。**本轮不解锁真实交易，AC-5、AC-6 通过不等于可上线。**
- 本轮必达项（R29-1..R29-8）：**2 项 PASS（R29-3、R29-8）、6 项 FAIL（R29-1、R29-2、R29-4、R29-5、R29-6、R29-7）**，本轮进度 2/8（25%）。
- 执行者评分：**64 / 100**（第 28 轮 50 → 第 29 轮 64）。理由：返修覆盖面和证据真实度大幅提升（真实跨语言链路、干净树 14 份原始日志、旧 22 项中发现 F-46/F-47/F-49/F-51/F-55/F-56/F-59/F-60/F-64 等关闭），但同一条 F-44 主线上又暴露 `/orders` 直平与同事务多行全平两个全平入口未置位（F-66/F-67），零持仓/终态清理/撤单核验/REARM 复用旧动作四个核心状态机路径仍会造成假 CLOSED 或旧单复活（F-68..F-71），且报告与交接声称"未触及真实网络=否"与日志中 839 条飞书外网请求相矛盾（F-72）。

## 一、已检查的任务包与证据

- 任务包 `pir/2026-12-13-001-crypto-trade-lifecycle/`：`state.yaml`（评审前 `REVIEWING`；本轮开工时 A 置 `REVIEWING / REVIEWING`）、`plan.md`、`iterations/028/review-report.md`（F-44..F-65）、`iterations/029/repair-prompt.md`（R29-1..R29-8）、`iterations/029/implementation-report.md`（351 行）、`iterations/029/evidence/` 14 个文件。
- 提交链：`b8179100`（A 第 28 轮评审）→ `3036322e`（B 送审源码，2026-12-23 01:54:19 +0800）→ `7c18d4cc`（B 送审报告，2026-12-23 02:56:11 +0800）。A 评审前 `git rev-parse HEAD` 与远端 `origin/features/261213-trend-smc-full-chain` 均为 `7c18d4cc`；源码提交与报告提交时间顺序正确，工作树仅 `pir/.../state.yaml` 待写。
- 证据独立性核对（A 亲自）：`git diff --stat b817910..3036322` 与报告 §1.1 的 35 文件/+10403/−1042 一致；`r29-clean-java-targeted.txt` 353/0/0/0、`r29-clean-java-full.txt` 1598/0/0/0、`r29-clean-python-unit.txt` 126 passed、`r29-clean-python-integration.txt` 58 passed、`r29-clean-python-full.txt` 1396 passed/10 skipped，与报告 §8.1 一致；日志头 `git rev-parse HEAD` = S、`git status --porcelain` 为空；证据文件时间戳晚于 S 提交时间。**上一轮 F-62（证据跑在未提交树）已实修。**
- **证据红灯（F-72）**：`r29-clean-java-full.txt` 共 9675 行（UTF-8），A 亲自统计含 `飞书发送失败` **839 行**（其中 **778 行**带 `400`）、`open.feishu.cn` **61 行**（如 `2026-12-23T02:10:44.487+08:00 WARN … FeishuWebhookClient : 飞书发送失败：400 Bad Request: "{\"code\":9499,\"msg\":\"Bad Request\",\"data\":{}}"`，URL 形如 `https://open.feishu.cn/open-apis/bot/v2/hook/it-abc123`、`…/it-upd456`——哑值测试 webhook，非真实凭据）。测试确实向公网发起 HTTP 请求并得到 400；而报告 §1.2（`implementation-report.md:71`）写"未触及真实凭据、真实交易所或测试网、真实资金、真实订单（全部验证只用 … 本地回环替身）"、§9（`:247`）写"是否触及真实凭据/网络（否，§1.2）"，派工 §十 明文要求"是否触及真实凭据/网络（必须为否）"。**没有动用真实凭据、真实交易所、真实资金或真实订单；但"未触及真实网络=否"这一声明为假。**
- 其它证据小瑕疵（F-91）：`r29-clean-pg-migrate.txt` 头部缺运行前后的 `git status --porcelain` 与完整命令行；`r29-clean-ac7-preflight-testenv.txt` 的 `# cmd:` 行中 `PG_DSN` 口令为 `***`、`TRADEPULSE_INTERNAL_TOKEN` 与 `TRADEPULSE_SECRETS_AES_KEY` 为 `<test-value>`，文件内有 note 但报告 §8.1（`:223`）只披露了令牌/密钥的归档替换、未提 PG 口令的脱敏；报告称 Java 全量日志"唯一 [ERROR]"，日志另有大量 WARN 属正常，但该表述对 WARN 不构成问题，仅记录以免误读。
- 时间与工作量：B 报告开工 2026-12-22 23:43 +0800、结束 2026-12-23 02:56:00 +0800，墙钟约 193 分钟；预估先从 A 的 180（120–300）分钟修正为 450（360–540）分钟，理由合理（上一轮 5 小时内要跨 Java/Python/契约并新建真实跨语言链路），修正上界 540 ≤ 600 未触发中断，符合规则；实际 193 分钟低于下界 360，B 说明了原因（契约一次定准、三路一次通过）。A 认为该偏差可接受但偏乐观，下一轮预估应更贴近实际。
- 评审方式与限制：A 本机无 Docker（`docker` CLI 缺失；WSL Ubuntu vhdx 缺失），**未自行复跑** Maven/pytest/Testcontainers；本轮结论来自静态源码阅读、`git diff`、对 B 原始日志的独立统计与对测试代码的核对。A 启动 5 个只读审计子代理（java-audit29、python-audit29、seam-audit、evidence-audit、tests-audit29，见 §七）；其中 F-66/F-67/F-68/F-69/F-70/F-71 的代码行与 F-72 的日志计数由 A 亲自 read/统计复核，其余行号来自子代理的只读结果，未逐条由 A 重读。

## 二、本轮必达项与批次进度

| 范围（R29 必达项） | 结果 | 证据或未达条件 |
|---|---|---|
| R29-1 保护生命周期主路径（F-44、F-45、F-46、F-49、F-53） | **FAIL** | F-46 零持仓 TRIGGERED 入账、F-49 残余撤单/累计量校验已实现；但 F-44 又漏 `/orders` 直平与同事务多行全平（F-66/F-67）；F-45 被旧 APPLIED 动作复活破坏（F-71）；F-53 对历史 CLOSED 清理会放过正持仓（F-69）；零持仓不查在途 APPLIED 兜底单（F-68） |
| R29-2 并发挂腿与兜底安全（F-47、F-48、F-50、F-52） | **FAIL** | F-47 双连接并发唯一性、F-48 兜底前撤腿主路径成立；F-50 撤单中全量单被当覆盖（F-73）、多行兜底重复调用误报部分在途（F-78）；F-52 因 F-71 旧 APPLIED 动作复活未关闭 |
| R29-3 UNKNOWN 证据口径（F-51） | **PASS** | 空列表/无回显/无匹配不再判未创建（`protection.py:487-554`），保留 UNKNOWN 并靠人工 REARM；新增单测与 PG 集成（遗留 S2 F-79 超时分支每轮重复写事件） |
| R29-4 跨语言接缝与契约统一（F-54、F-55、F-56、F-58、F-60） | **FAIL** | 真实 Spring + Testcontainers PG + 子进程 pytest 的跨语言闭环已建立（7 场景）；但只覆盖拒连（假件把所有 TimeoutException 变 connect-refused，F-85）、真实 NO_POSITION 直调私有 `_dispatch_fallback_action` 且仅本地零仓（F-86）、测试日志打印 Authorization（F-87）；F-58 allowedActions 仍与 POST 不一致（F-74）；F-55/F-56/F-60 核心关闭 |
| R29-5 配置、脚本、安全与文档（F-57、F-59、F-61、F-64、F-65） | **FAIL** | F-64 关闭；F-59 三项按需求实现；F-57 的 disarm 检查漏 `TRADEPULSE_LIVE_TRADING`（F-88）、OSError fail-open（F-89）；F-61 仍多授 `position_protections INSERT`（F-75）、`StrategyService.delete` 间接删除 500（F-76）；F-65 残余 `--plan` 旧 V71 文案与 deepcoin docstring（F-90） |
| R29-6 测试断言补齐（F-63） | **FAIL** | 超卖 SQL 真断言、F-47 双连接并发、真实 DB 回滚注入成立（核心无假通过）；但 UNKNOWN 六场景只跑纯函数单测、REARM 新代次在 Python 侧靠 SQL 造状态、F-46 测试未断言 allocations、F-50 部分成交扣减与多行无 Java 测试、F-58 测试固化不一致（F-92 等） |
| R29-7 干净树回归、证据与报告（F-62） | **FAIL** | 干净 worktree、14 份证据、计数/哈希/时间全部为真；但报告与交接声明"未触及真实网络=否"不实（F-72，839 条飞书外网请求）；另有证据头/披露小瑕疵（F-91） |
| R29-8 映射与交接回复 | **PASS** | 派工文件 `PIR-Required` 列了 R29-8 但正文只有 7 个编号节，B 将 R29-8 映射为 §十「交接回复必须包含」并在报告 §九说明；编号缺口是 A 上一轮派的提示词的问题，不计 B 缺陷。本轮起改正（见 `iterations/030/repair-prompt.md` 的 R30-1..R30-8 与独立 §九交接节） |

批次进度：AC-1..AC-4（P0）PASS 4/4；AC-5、AC-6 PASS；AC-7 UNVERIFIED。P1 2/3，整体 6/7，与第 27、28 轮末相同。

## 三、阶段进度与执行质量

| 口径 | 上次（第 28 轮末） | 本次（第 29 轮末） | 证据与剩余条件 |
|---|---|---|---|
| P0（AC-1..AC-4） | 4/4 PASS | 4/4 PASS | 本轮未重新验收 P0 全量；本轮改动只在 `allowed_paths`，未改 P0 已通过接口结论（Java 全量 1598 用例含 P0 回归通过） |
| AC-5、AC-6（P1 保护前置验收所依赖） | PASS | PASS | 沿用第 27 轮通过；本轮保护能力改动限 `tradepower` 保护域/提交流程，Java 1598 + Python 1396 全量回归通过 |
| AC-7 真实测试网成交 | UNVERIFIED | UNVERIFIED | 未授权真实环境，保持未验证；本轮不解锁真实使用 |
| 本轮必达项 | 1/6 PASS | 2/8 PASS（R29-3、R29-8） | 其余 6 项见 §二 |
| 本轮退出条件 | 未满足 | 未满足（7 项 S1 仍在） | 需按 `iterations/030/repair-prompt.md` 返修后重审 |
| 执行者评分 | 50 | **64** | 见 §结论 |

- 本轮有效工作约 193 分钟（B 自报，连续工作），低于修正预估下界 360 分钟；测试规模：Java 全量 1576 → 1598（+22），Python 全量 1330 passed/3 skipped → 1396 passed/10 skipped（+66 passed，7 个跨语言文件由 JUnit 驱动跳过），Web 未改未重跑。
- 优点（应保留）：真跨语言链路（JUnit 真实随机端口 Spring + Testcontainers PostgreSQL + 子进程 pytest，断言真实 URL/响应片段与 pytest 日志）、干净 worktree 证据顺序、"先提交再运行"流程已落实、F-46/F-47/F-49 的修法用真实 PG/双连接证明、旧断言调整均保留原测试意图并披露。
- 问题根因：多处修复只覆盖"被上一轮评审点名的调用路径"，没有把**所有入口/所有时序/所有终态组合**统一收口（F-44 只改 `/positions/close` 与 `disable` 的逐行路径，漏 `/orders` 与同事务多行；F-45/F-52/F-53 只修被点名的分支，旧 APPLIED 动作、历史 CLOSED、零持仓 APPLIED 兜底三条旁路未收口）；证据与报告口径未按派工"必须为否"逐项核对日志。

## 四、发现的问题

### 4.1 S1 阻断（7 项：F-66..F-72）

**F-66（S1，F-44 复开）`/orders` 直接 CLOSE 全平 REAL 持仓不置 `cancel_requested_at`**
- 位置：`tradepulse-bootstrap/src/main/java/com/tradepulse/paper/service/PaperService.java:348-353`（`createOrder`，`PaperController.java:146-152` 的 `POST /api/v1/paper/orders`）；`:650-690` 解析 `closeTarget` 后 REAL 走 `createRealOrder`；全仓 grep `markProtectionCancelRequested` / `markCancelRequested` 仅在 `PaperPositionService.java:225,230,250` 与 `PositionProtectionRepository.java:58` 命中，`PaperService` 从不调用。
- 场景：REAL 任务有持仓与保护，走 `POST /api/v1/paper/orders`（`side=SELL`、`direction=LONG`、`positionEffect=CLOSE`、全量；或省略 direction/effect 由 SELL 推断 CLOSE）。`resolveOrderIntent` 返回该目标持仓，`createRealOrder` 建全平单与 PENDING 意图，但 `cancel_requested_at` 为 NULL → `protection.py:5419` 不进入撤腿分支，STOP/TP 活腿在执行器全平单在途期间仍可成交，存在超卖/反向仓窗口。F-44 测试 `PositionProtectionApiIntegrationTest.java:1351-1431` 只覆盖 `/positions/{id}/close`。
- 关闭条件：所有使任务该标的真实持仓归零的全平入口（`/positions/{id}/close`、`POST /orders` CLOSE、`TradeTaskService.disable(closePositions=true)`）统一调用同一置位 helper；补 `POST /orders` 全平置位与部分平不置位测试（断言 DB `cancel_requested_at`）。

**F-67（S1，F-44 复开）同事务/同时在途的多行全平不置位**
- 位置：`PaperPositionService.java:180,224-226,230-251`（`markProtectionCancelRequested` 见其它行 `quantity>0` 即 return）；`TradeTaskService.java:1088-1114` 对 `taskPositions` 循环 `closePositionShareWithPreflight/closePositionShare`（同一事务，建单时所有行数量都未变）。
- 场景：REAL 任务同标的同任务 ≥2 行正持仓（不同 allocation），`disable` 或分批在首单未成交前逐行全平：每一行置位检查都看到其它行 `quantity>0` → 全部 return，`cancel_requested_at` 一次也不置。测试 `PositionProtectionApiIntegrationTest.java:1394-1430` 先平第一行后手工把订单/意图置 FILLED、把第一行 `quantity=0`（`:1410-1420`）再平第二行，恰好绕开同事务多行全平。
- 关闭条件：置位判定改为批次级/总量级（本次平仓单未成交合计 ≥ 任务该标的总持仓，或 `disable` 整批完成后统一置位），覆盖不同 allocation 的两行与三行；补同事务多行全平与并发多在途测试。

**F-68（S1，新发现）零持仓时忽略在途 APPLIED 兜底单直接 CLOSED**
- 位置：`runtime/python/tradepulse_runtime/execution_engine/protection.py:5114-5216` `_handle_zero_position`：只调 `_monitor_legs` → 对 PENDING/OPEN 腿收尾 → `_cancel_pending_fallback_action_on_zero`（`:5044-5111`，只取消 `status='PENDING'` 的动作）→ `status == MANUAL_REVIEW` 清裸仓返回 → `status == FALLBACK_CLOSE` 发 `_emit_fallback_filled_once` → `_transition_closed`（`:4932-4968`，只查腿终态）。不查 `protection_actions` 中 `status='APPLIED'` 且绑定订单未终态的兜底全平单。
- 场景：`FALLBACK_CLOSE` 周期已 `APPLIED` 并绑定一张全平单，订单仍在途；外部（对账、另一路径成交）使本地持仓变为 0 → 下一轮零持仓扫描发 `fallback_filled` 并 CLOSED（没有对应成交，订单之后可能成交或失败）；`fallback_filled` 语义与真实成交不一致。与 `_monitor_fallback` 的 `CANCELED/REJECTED → MANUAL_REVIEW` 终态处理互相矛盾。
- 关闭条件：零持仓分支在存在 APPLIED 且非终态（订单/意图）兜底动作时不得 CLOSED/发 `fallback_filled`；等其终态后按既有 `_monitor_fallback` 结果收敛，或转人工；补"在途 APPLIED 兜底单 + 持仓归零"测试（订单随后 FILLED/CANCELED 两种）。

**F-69（S1，F-53 复开）历史 CLOSED 保护带正持仓/活腿被静默清理并清掉告警**
- 位置：`protection.py:5400-5417`：`status in (CLOSED, VOIDED)` 时先 `_cleanup_terminal_legs`（`:2307-2338`，把 OPEN 撤成 CANCELLED，对 TRIGGERED 成交只撤残量不调用 `_book_collected_fills`）→ 若仍 CLOSED 再 `_escalate_terminal_unresolved_legs`（只对非终态腿转人工转状态，撤完腿后全终态不触发升级）→ `_clear_naked` → return。`test_protection_closed_cleanup_cancels_live_legs`（`test_protection_integration.py:3913-3932`）把"CLOSED 清理把活腿撤掉、持仓 .001 仍 CLOSED"固化为预期。
- 场景：保护行已 `CLOSED`（历史数据/对账/外部标记）而同任务标的仍有正持仓且腿仍 OPEN/TRIGGERED；下一轮扫描静默撤腿、不入账、不升级、清裸仓告警，裸仓无人工终态。F-53 要求"终态须核对全部腿"，但这条 CLOSED 旁路既不看持仓也不看腿是否曾成交。
- 关闭条件：CLOSED 历史分支先查持仓与 legs：持仓 >0 且非全终态 → 保持/转 MANUAL_REVIEW + 持续裸仓告警；TRIGGERED 有成交必须走 `_book_collected_fills` 入账；撤腿后若曾存在活腿要写事件/告警；修改该测试期望为"带正持仓不得清成 CLOSED"。

**F-70（S1，F-48/F-51 相关）撤单被拒后的复核把空列表/无匹配当 `CANCELLED`**
- 位置：`protection.py:2233-2259` `_verify_after_cancel_reject`，`:2257-2258` `if pending is not None and history is not None: return "CANCELLED", []`。`:2241-2249` 只有匹配到才处理；若 `pending`/`history` 为空列表、或不含该腿 `clOrdId` 的回显、或查询窗口未覆盖请求时间，流程落到 2257 行 → 判 `CANCELLED`。
- 场景：撤单请求被拒后复核，交易所返回空列表或列表不含该单（分页/窗口/回显缺失），函数判 CANCELLED → 本地腿置 CANCELED/终态，交易所上该触发单可能仍活；随后可能新开代次或 CLOSED 造成双挂/超卖。与 R29-3"宁停不猜"的口径相反。
- 关闭条件：只有在有明确否定证据（`clOrdId` 回显匹配且为已撤、或 `order_state=='canceled'`、或查询窗口完全覆盖且明确不存在）时才返 CANCELLED；空列表/无回显/窗口未尽/查询非 None 但缺证据 → 保持 `CANCEL_UNKNOWN`/`UNKNOWN`；补空列表、无回显、窗口未尽三条真 PG/替身测试。

**F-71（S1，F-45/F-52 复开）`_resolve_fallback_order_id` 在 REARM 后的新周期复活旧 APPLIED 动作**
- 位置：`protection.py:4659-4699`（`:4666-4677` 查 `protection_actions WHERE protection_id=? AND action='FALLBACK_CLOSE' AND status='APPLIED' ORDER BY id DESC LIMIT 1`，不看周期/幂等键/最新 SYSTEM 动作），调用点 `:4713`（`_monitor_fallback`）与 `:4863`；回填 `fallback_order_id` 于 `:4687-4698`。
- 场景：上一周期 FALLBACK_CLOSE 已 APPLIED 且对应订单已终态（成功/撤/拒）；REARM 清空 `fallback_order_id` 并置 ATTACHING；新周期再次触发兜底失败或首次进入 `_monitor_fallback` 时，`_resolve_fallback_order_id` 查到旧 APPLIED 动作，把旧订单 id 填回 `fallback_order_id`，`_monitor_fallback` 见旧单终态 → 置 MANUAL_REVIEW/FALLBACK_REJECTED 或依赖旧记录，新周期被旧动作毒化。F-52 原意"REARM 后清除旧周期状态"未真正落实。
- 关闭条件：只允许绑定**当前周期**（当前兜底动作的幂等键/周期号/`fallback_requested_at` 之后）的 APPLIED 动作与订单；REARM 时清空/标记旧周期动作（或查询加周期条件），无当前周期证据返回 None；补"旧 APPLIED 终态 → REARM → 新周期兜底 → 不绑定旧单"的测试（断言 `fallback_order_id` 指向新单、请求计数）。

**F-72（S1，证据与硬约束口径）报告/交接声明"未触及真实网络=否"不实：Java 全量日志含 839 条飞书外网请求**
- 位置/证据：`iterations/029/evidence/r29-clean-java-full.txt`（A 统计：`飞书发送失败` 839 行、其中 778 行 `400 Bad Request`、`open.feishu.cn` 61 行，webhook 为 `it-abc123`/`it-upd456` 哑值）；报告 `iterations/029/implementation-report.md:71`（"未触及真实凭据、真实交易所或测试网、真实资金、真实订单（全部验证只用 … 本地回环替身）"）、`:247`（"是否触及真实凭据/网络（否，§1.2）"）；派工 `iterations/029/repair-prompt.md:13`（"验证只用隔离 PostgreSQL…测试凭据与本地回环 HTTP 替身"）与 `:80`（"是否触及真实凭据/网络（必须为否）"）。
- 场景/影响：Java 全量回归期间每次告警触发 `FeishuWebhookClient` 向 `https://open.feishu.cn/...` 真实出站（看日志为 `scheduling-2` 线程）。未用真实凭据、未交易、未触及交易所/资金，但"真实网络未触及"的交付声明与硬约束均被违反；若评审与验收依赖"是否触及真实凭据/网络=否"的答复就放行，是证据口径失实。
- 关闭条件：测试/回归时**完全离线**（禁用或桩化飞书 Webhook；不向公网发出任何 HTTP；可加测试断言/网络阻断），重跑证据；报告如实披露上一轮日志中的外网请求（哑值、400、无数据泄漏）与本轮修复；交接回复按"凭据/交易所/其它外网"三类如实分别作答；补回归保护（如默认测试配置关闭 webhook 告警外发）。

### 4.2 S2 重要（20 项：F-73..F-92）

**F-73（S2，F-50 边界）撤单中的全量平仓单被当作可复用 `EXISTING_CLOSE`**
- 位置：`tradepulse-bootstrap/src/main/java/com/tradepulse/protection/service/PositionProtectionCloseSupport.java:42-45,106-122,164-178,197-203`；`PositionProtectionActionExecutor.java:329-361`。场景：覆盖全仓的平仓单已进入撤单流程（意图 `CANCEL_PENDING/CANCEL_SENDING` 或平台 `order.status=CANCELLED` 而意图未终态），`findCoveringInFlightCloseOrder` 只看剩余数量 → 返回 `EXISTING_CLOSE/applied=true`；Python 记 APPLIED 绑定 `fallback_order_id`，待意图 `CANCELED` 时 `_monitor_fallback` 直接 `MANUAL_REVIEW/FALLBACK_REJECTED` 不再下全平单，裸仓。关闭条件：覆盖判定排除撤单中/已撤/已拒订单；这类单走 retryable 等终态；补该场景测试。

**F-74（S2，F-58 残余）`allowedActions` 未反映 UNKNOWN 腿人工确认门槛**
- 位置：`PositionProtectionRules.java:32-41,55-59`；`PositionProtectionQueryService.java:187-190,214-216`；POST 门槛 `PositionProtectionActionExecutor.java:190-193,286-289`。GET 在有 UNKNOWN 腿时仍下发 `REARM`/`MARK_RESOLVED`，POST 无 `acknowledgeUnknownLegs` 必 409 `LEG_UNKNOWN_PENDING`；`PositionProtectionApiIntegrationTest.java:2060-2078` 把该不一致断言为预期。关闭条件：GET 与 POST 同一规则（不下发或显式暴露需确认标志/参数），补 GET×POST（无确认/带确认）成对测试。

**F-75（S2，F-61 残余）执行器仍被授予 `position_protections` 的 INSERT 权限**
- 位置：`tradepulse-bootstrap/scripts/create_runtime_executor_role.sql:57` 对三表统一 `GRANT SELECT, INSERT, UPDATE`；生产 Python 无 `INSERT INTO position_protections`（保护行由 Java `PositionProtectionRegistrar.java:176` 登记）。关闭条件：收紧为 `position_protections` 仅 `SELECT, UPDATE`；保留 legs/actions 所需权限；补 `has_table_privilege(...,'INSERT')=false` 断言。

**F-76（S2，F-61 残余）`StrategyService.delete` 级联路径未显式守卫，返回 500 而非 409**
- 位置：`StrategyService.java:266` `subscriptionRepository.deleteByStrategyId`；V51 `trade_tasks.subscription_id ON DELETE CASCADE`；V72 `position_protections.trade_task_id` RESTRICT → 删策略时 DB 约束异常（事务回滚、审计不丢，但 HTTP 500）。关闭条件：删除策略前检查保护历史，统一抛 409 `PROTECTION_HISTORY_PRESENT`；补该间接路径测试。

**F-77（S2，F-56/F-54 残留风险）可重试冲突无上限升级**
- 位置：`PositionProtectionActionExecutor.java:72-78` 把 `VENUE_POSITION_MISMATCH/POSITION_CHANGED/BUCKET_CHANGED` 等列 `retryable`；`protection.py:4296-4383` 对 `retryable=true` 只加 attempts/退避、写节流 `fallback_retry_scheduled`，无最大次数转 `MANUAL_REVIEW`；`_monitor_fallback:4777-4831` 只按超时发 `naked_alert`；原失败终态测试已换成 `h_fallbackCloseVenueMismatch_retryableRecordsRejectionAndKeepsState`（`PositionProtectionApiIntegrationTest.java:946-984`）。关闭条件：明确策略并在文档写明——要么达到阈值升级 `MANUAL_REVIEW`/告警，要么明确无限退避并有运营可观测；补持续 `VENUE_POSITION_MISMATCH` 达 N 次测试。

**F-78（S2，F-50 多行与测试）多行兜底重复调用误报 `PARTIAL_CLOSE_IN_FLIGHT`；`filledContracts` 扣减分支无 Java 测试**
- 位置：`PositionProtectionActionExecutor.java:392-407` 对每个 `Position` 行各下一张平仓单；`PositionProtectionCloseSupport.java:164-178` 用单张单剩余量 ≥ 任务总持仓；`:332-335` 返回 retryable；同键幂等回放只在 `:140-148`。场景：两行各 0.5，首次兜底下两张 0.5 单后以新键重试 → 没有单张覆盖 1.0 → 返回 `PARTIAL_CLOSE_IN_FLIGHT`（retryable），而非识别"已提交的全平集合"。此外 Java F-50 夹具 `filledContracts` 全为 0（`RealExecutionFixtureService.java:456-461`），`remainingCloseQuantity` 的成交扣减分支无 Java 用例。关闭条件：覆盖判定按"所有在途平仓单剩余量合计 ≥ 总持仓"或首轮下单一笔总量单；补多行兜底重复调用、`filledContracts>0` 的测试。

**F-79（S2，新发现）UNKNOWN 超时分支每轮抢占写 `leg_reconciled` 并覆盖 `last_error`**
- 位置：`protection.py:2919-2945`（UNKNOWN 腿超时且 `not manual_review` → 每轮 `_insert_event("leg_reconciled", …)` 与 `_update_protection_row(last_error=LEG_UNKNOWN_TIMEOUT…)`；之后 `_set_manual_review` 因同错码不写事件、只改状态）。影响：同一 UNKNOWN 腿每轮刷事件，贸易的原始错误（如 SUBMITTING_TIMEOUT）被超时错误覆盖，诊断失真。关闭条件：超时升级事件只在状态/错码变化时写；不覆盖原始 `last_error`（或单独字段）；补重复扫描不刷事件的断言。

**F-80（S2，新发现）`_set_manual_review` 同错码不再写事件：第二笔超卖/新事故无审计**
- 位置：`protection.py:1341-1362`（`if transitioned or last_error != error:` 才插事件）。场景：共享持仓第二笔独立超卖交易触发同一 `error` 码，保护已 MANUAL_REVIEW，无新事件。关闭条件：每次新事故（不同腿集合/交易/attempt）都写事件（可去重但不吞新事故）；补测试。

**F-81（S2，新发现）`408/425/429` 当永久失败；URL/配置类 `URLError` 当可重试不可用**
- 位置：`admission_api.py:204-318`（408/425/429 不重试，直接永久失败）；`_unavailable` `/ :566-589` 所有 `URLError`（含 URL 配置错、证书错）一律 `unavailable` 退避。关闭条件：429/408 按 Retry-After 或期限重试；配置类错误明确失败并写诊断；补对应测试。

**F-82（S2，新发现）升级清理后立即清掉裸仓告警字段**
- 位置：`protection.py:5400-5417` + `_escalate_terminal_unresolved_legs:2860-2945` + `_clear_naked:5263-5295`。CLOSED 历史分支升级为 MANUAL_REVIEW 后仍调 `_clear_naked`，清掉 `naked_since/last_naked_alert_at`；`_locked_protection` 的重升级与告警依赖 `naked_since`，后续裸仓告警被节流/丢失。关闭条件：非正常收敛不清裸仓告警状态；补"CLOSED→升级 MANUAL_REVIEW 后下轮仍发裸仓告警"测试。

**F-83（S2，新发现，F-59 语义）保护扫描仍受真实执行主开关门控**
- 位置：`protection.py:5758-5765`（注释称独立开关开启但 `real_execution.send_allowed()` 为 False 时返回）；`main.py:167-174`。场景：只开 `TRADEPULSE_PROTECTION_SCAN_ARMED` 而主开关关闭（文档允许"只观察不自动兜底"），扫描被静默跳过。关闭条件：按独立开关语义执行（只读对账/告警不需主开关），或修改文档/预检使语义一致；补测试。

**F-84（S2，新发现，并发假设）`_set_manual_review` 无条件覆盖可踩到并发 REARM**
- 位置：`protection.py:1336-1348` 加锁后直接写 `status=MANUAL_REVIEW`，不校验当前状态是否已变为 ATTACHING/CLOSED；`_monitor_legs` 从 `:2997` 起持有连接跨多次 HTTP 调用后写入。场景：Java REARM 置 ATTACHING 清闩锁后，Python 用旧快照写回 MANUAL_REVIEW，新周期被覆盖。关闭条件：写前重读状态/迁移守卫（仅从允许的源状态转），必要时按 `updated_at` 乐观校验；补并发 REARM 测试。

**F-85（S2，F-54 覆盖缺口）跨语言测试把一切超时变拒连，未覆盖真实 UNKNOWN/超时/丢响应/5xx**
- 位置：`runtime/python/tests/support/fakes.py:56-121`（所有 `last_error` 含 `TimeoutException` 的请求改写成 connect-refused）；`protection.py:4257-4290` 只识别 `urllib3` ConnectTimeout/ConnectionRefusedError，read timeout 抛 `TimeoutError` 未分类。关闭条件：真实 read timeout/连接中丢响应/5xx 的跨语言用例（真实 Uvicorn 延迟/断开），并把 `TimeoutError` 等纳入可重试分类；断言语义一致（UNKNOWN/MANUAL_REVIEW）。

**F-86（S2，F-54 覆盖缺口）真实 Java 的 `NO_POSITION` 路径靠直调私有函数且本地仓为零**
- 位置：`runtime/python/tests/test_protection_cross_language.py:789` 直接调 `_dispatch_fallback_action`；本地 `local_pos>0` 仅用假 JSON 测试（`test_protection_integration.py:3377`）。关闭条件：经公共路径 `_dispatch_fallback_action`/`run_protection_scan` 对真实 Java `NO_POSITION` 且 Python 本地仓非零的用例（断言不记 APPLIED、不发 `fallback_filled`、状态语义一致）。

**F-87（S2，测试卫生）跨语言假 HTTP 服务日志打印 Authorization 明文**
- 位置：`runtime/python/tests/support/fakes.py:536-567`（记录 headers，含 `Authorization: Bearer fake-internal-token`）。虽为测试哑值，但违反"不回显令牌"的最低要求且易被复制进真实日志。关闭条件：日志头脱敏（`Authorization: Bearer ***`）；检查其它日志输出。

**F-88（S2，F-57 残余）`write_path.disarmed_by_design` 未检查 `TRADEPULSE_LIVE_TRADING`**
- 位置：`scripts/e2e/ac7_acceptance_check.py:438-468`（检查 `*_REAL_SUBMIT_ARMED`、`TRADEPULSE_ALLOW_MAINNET` 等，不含 `TRADEPULSE_LIVE_TRADING`）；`:510-549`。关闭条件：把 `TRADEPULSE_LIVE_TRADING` 纳入 disarm 预检（默认关闭）与单元测试。

**F-89（S2，F-57 残余）AC-7 preflight 遇到 `OSError` fail-open；未校验 `allow_mainnet` 缺省/取值**
- 位置：`scripts/e2e/ac7_acceptance_check.py:550-622` 只捕获 `ValueError`，`OSError(ENOENT)` 未捕获；`_check` 包装的异常吞成 `NO_EVIDENCE` 通过。关闭条件：OSError 按 FAIL 处理（fail-closed）；`TRADEPULSE_ALLOW_MAINNET` 未设置/非法也明确 FAIL；补单测。

**F-90（S2，F-65 残余）`--plan` 仍写旧 V71 迁移文案；`deepcoin.py` 文档未标 `clOrdId` 未验证**
- 位置：`scripts/e2e/ac7_acceptance_check.py:1350-1361`（创建保护表指向 V71，实际 V71/V72 双迁移）；`runtime/python/tradepulse_runtime/exchange/deepcoin.py:98-113` 文档仍称 CCXT 契约"恰为交易所接受建单字段"未带"真实交易所是否接受未验证"。关闭条件：统一为 V71+V72 与"未验证"口径，并全文 grep 清残留。

**F-91（S2，证据小瑕疵）pg-migrate 日志头缺运行前后 porcelain/命令；preflight 日志脱敏未在报告披露；"[ERROR]" 表述**
- 位置：`iterations/029/evidence/r29-clean-pg-migrate.txt`（缺 `git status --porcelain` 与 `# cmd:`）；`r29-clean-ac7-preflight-testenv.txt`（第 6 行 `PG_DSN` 为 `***`、令牌/密钥为 `<test-value>`）；报告 `:223` 只披露令牌与密钥、未提 PG 口令 `***`；报告 `:225` 称"唯一 [ERROR]"但日志有大量 WARN 飞书行（WARN 非 ERROR，但与前条 F-72 合并看说明未通读日志）。关闭条件：每份证据头统一记录 HEAD/前后 porcelain/完整命令（脱敏处注明）；报告表述与日志一致。

**F-92（S2，F-63 残余，测试覆盖）UNKNOWN 六场景/REST-REARM 新代次/F-46 allocations 断言缺口**
- 位置：`runtime/python/tests/test_protection_executor_unit.py:641`（六场景里分页未尽/查询失败/创建拒绝等只走纯函数构造数据）；PG 集成 `test_protection_integration.py:2850/:1955/:1994/:1905` 只覆盖空列表/无回显/完整否定/回显；REARM 新代次 Python 侧用 SQL 造效果（`:2518/:2850/:2990/:3225`），真实 REST REARM 只验字段清空与 409（`PositionProtectionApiIntegrationTest.java:1434-1494`），不验新 `clOrdId` 挂单；`test_protection_integration.py:2654-2694`（F-46）断言 fills/positions/orders/现金但未断言 allocations。关闭条件：六场景中至少分页未尽/查询失败/确定拒绝走真 PG+替身；补一条真实 REST REARM → 新代次挂单（断言腿/意图/请求计数）；F-46 测试补 allocations 断言。

### 4.3 F-44..F-65 关闭状态（第 28 轮发现逐条）

| 发现 | 第 29 轮状态 | 说明/未闭项 |
|---|---|---|
| F-44 部分平仓撤保护 | **未关闭** | 部分平不置位、全平置位已实现，但 F-66、F-67 两条全平入口/时序仍漏 |
| F-45 REARM 不清闩锁 | **未关闭** | REARM 清字段/409 已实现，但 F-71 旧 APPLIED 动作复活破坏新周期 |
| F-46 零持仓跳过 TRIGGERED | 关闭 | `_monitor_legs` 先跑再判 CLOSED（`protection.py:5125`）；测试 `:2654` |
| F-47 并发挂腿重复 | 关闭 | 真实双连接并发测试 `test_protection_integration.py:3085`（A 核对为真双连接） |
| F-48 兜底前先撤活腿 | 未关闭 | 主路径已做（`:4023/:4096`），但 F-70 撤单复核把空列表当已撤，活腿可假终态 |
| F-49 触发腿残余/超卖 | 关闭 | 残余撤单+累计量校验（`:2582/:2609/:3784/:3611/:397`）；测试 `:1191/:2798` 真实 SQL 断言 |
| F-50 兜底覆盖全仓 | **未关闭** | 部分在途等终态/全仓复用已做，但 F-73 撤单中全量单、F-78 多行重复调用/扣减分支 |
| F-51 UNKNOWN 空列表判未创建 | 关闭（原文） | `protection.py:487-554`；六场景完整实跑缺口见 F-92（新观察 F-79） |
| F-52 固定幂等键卡死 | **未关闭** | 幂等键已可重入，但 F-71 旧 APPLIED 动作使 REARM 后新周期仍被旧单毒化 |
| F-53 MARK_RESOLVED 不校验腿 | **未关闭** | Java `applyMarkResolved` 已核对全部腿；Python 历史 CLOSED 旁路仍可带活腿/正持仓（F-69）；零持仓 APPLIED（F-68） |
| F-54 跨语言假件替代 | **部分（未关闭）** | 真实跨语言链路已建立（JUnit 7 场景，真实 Spring+PG+pytest）；但 F-85（无 UNKNOWN/超时/5xx）、F-86（NO_POSITION 直调私有+本地零仓）、F-87（日志令牌） |
| F-55 重复审计事件 | 关闭 | 成功/失败兜底事件归属唯一，测试 `:1919`、`:811`、`:1618` |
| F-56 4xx 当不可用 | 关闭（核心） | 4xx 永久失败 + 可重试分类已做；边界见 F-81、无上限见 F-77 |
| F-57 脚本常量自证 | **部分（未关闭）** | 真读 env 与单测已做；漏 `TRADEPULSE_LIVE_TRADING`（F-88）、OSError fail-open/`allow_mainnet`（F-89） |
| F-58 allowedActions 与 POST 一致 | **未关闭** | 在途单/意图分支已对齐，UNKNOWN 腿门槛仍不一致（F-74） |
| F-59 独立保护开关 | 关闭（需求三项） | 独立 `TRADEPULSE_PROTECTION_SCAN_ARMED/AUTO_FALLBACK_ARMED` 与文档已加；扫描仍受主开关门控见 F-83（新观察） |
| F-60 side 白名单/contracts | 关闭 | 严格 LONG/SHORT 422、contracts fail-closed 回滚（`PositionProtectionRegistrar.java:224-236,136-146`；测试 `:491/:554`） |
| F-61 审计留存/最小权限 | **部分（未关闭）** | V72 RESTRICT、三处删除守卫、事件 append-only 成立；`position_protections` INSERT 过授（F-75）、`StrategyService.delete` 未守卫（F-76） |
| F-62 证据在未提交树运行 | 关闭 | 干净 worktree、HEAD/porcelain/时间全部核实为真；新发现的网络声明问题为 F-72 |
| F-63 断言薄弱 | **部分（未关闭）** | 超卖真断言、F-47 真并发、真实 DB 回滚在；F-92（UNKNOWN 六场景/REARM 新代次/allocations）、F-78（filledContracts 未测） |
| F-64 模块注释过时 | 关闭 | `protection.py:1-56` 已更新 |
| F-65 表述不统一 | **部分（未关闭）** | 多数已统一；F-90 `--plan` 旧 V71 文案、deepcoin docstring `clOrdId` |

统计：22 项旧发现中 **10 项关闭**（F-46、F-47、F-49、F-51、F-55、F-56、F-59、F-60、F-62、F-64）、**12 项未关闭/部分**（F-44、F-45、F-48、F-50、F-52、F-53、F-54、F-57、F-58、F-61、F-63、F-65）。

## 五、建议（返修顺序）

1. 先收口 F-44 的全部全平入口（F-66 `/orders`、F-67 同事务多行）——同一 helper、批次级判定；这是保护生命线的根。
2. 再修 Python 状态机四个旁路：F-68（零持仓+在途 APPLIED）、F-69（历史 CLOSED+正持仓/活腿）、F-70（撤单复核空列表）、F-71（旧 APPLIED 复活）；每条先写失败测试（真实 PG+替身）再改。
3. 修 F-73/F-77/F-78/F-84 兜底与并发；F-74/F-75/F-76 契约/权限/删除；F-79..F-83 事件/分类/告警/开关。
4. 补跨语言与测试缺口（F-85、F-86、F-87、F-92）；修 AC-7 脚本与文档（F-88、F-89、F-90）。
5. 最关键的口径：F-72 —— 查清 `FeishuWebhookClient` 在测试中的外发路径，使全套测试**零外网**，重跑证据并如实纠正报告与交接（含上一轮已发生的成出请求）；再处理 F-91 小项。
6. 最后按第 30 轮返修提示词在干净树重跑全量回归、重写报告/状态、提交推送，交 A 复审。不要扩大范围，不要碰真实环境。

## 六、核验限制

- 本机无 Docker（`docker` CLI 不在 PATH；WSL Ubuntu 注册但 vhdx 缺失），A **未自行复跑** Maven/Testcontainers/pytest；结论基于静态源码、`git diff`、B 原始日志统计与测试断言核对。F-68..F-71 的触发机理来自代码路径与子代理只读审计，A 已逐条重读关键函数（`_verify_after_cancel_reject`、`_resolve_fallback_order_id`、`_handle_zero_position`、CLOSED 分支、`_set_manual_review`）；未做运行时复现。
- 未验证任何真实交易所/测试网/真实凭据/真实资金；AC-7 保持 UNVERIFIED，不授权真实使用。F-72 的飞书外发仅为哑值测试 webhook 的 HTTP 400 WARN，不含真实凭据或交易数据。
- 5 个只读审计子代理提供线索；F-66/F-67/F-68..F-71/F-72 关键结论经 A 亲自 read/统计复核后写入；S2 中部分行号（如 F-74..F-92）来自子代理结果，未逐行由 A 重读。

## 七、后台任务与子代理

| 编号 | 类型 | 目的及写入范围 | 启动时间 | 结果核对 |
|---|---|---|---|---|
| T-01 | 子代理 `java-audit29`（只读） | 审计第 29 轮 Java 修复与测试；不改文件 | 2026-12-23 约 08:10（+0800） | 已回收；J-01/J-02 等经 A 亲自 read 复核后采用为 F-66/F-67/F-73..F-78 |
| T-02 | 子代理 `python-audit29`（只读） | 审计 Python 保护执行器第 29 轮修复；不改文件 | 约 08:10 | 已回收；N-1..N-10 经 A 重读关键函数后采用为 F-68..F-71、F-79..F-84 |
| T-03 | 子代理 `seam-audit`（只读） | 审计跨语言接缝/脚本/文档；不改文件 | 约 08:10 | 已回收；N-01..N-06 采用为 F-85..F-90（部分行号未逐条重读） |
| T-04 | 子代理 `evidence-audit`（只读） | 审计第 29 轮证据真实性与报告口径；不改文件 | 约 08:10 | 已回收；飞书外网线索经 A 亲自统计日志复核为 839/778/61，采用为 F-72/F-91 |
| T-05 | 子代理 `tests-audit29`（只读） | 审计测试真实性与覆盖缺口；不改文件 | 约 08:10 | 已回收；核心无假通过、覆盖缺口采用为 F-92 与 §二 R29-6 判据 |

- 评审期间后台任务/子代理均只读并已全部结束；未改动被审文件；`PIR-Inflight: []`。

## 八、下一步行动

- 结论 `CHANGES_REQUESTED`；下一轮为 **第 30 轮**，只针对 §四 的 7 项 S1（F-66..F-72）与 20 项 S2（F-73..F-92），不扩大范围、不重构已通过部分（真实跨语言框架、V72、双连接并发测试、F-46/F-47/F-49 修法可保留）。
- 已生成 `iterations/030/repair-prompt.md`（R30-1..R30-8）；B 先拉取本评审提交再实施，修复时给失败测试/场景与最终断言行，更新实施报告并提交推送，重新交 A 独立复核。
- 本轮 A 评审文档写入 `iterations/029/review-report.md`、`iterations/030/repair-prompt.md` 并更新 `state.yaml`（`ITERATING / CHANGES_REQUESTED`，`iteration: 29`，`artifacts.repair_prompt: iterations/030/repair-prompt.md`，`artifacts.implementation_report: null`）；提交并推送成功后才算交接，实际 SHA 与远端核对结果见评审交接回复。
- AC-1..AC-6 保持 PASS、AC-7 仍 UNVERIFIED，整体 6/7；本轮不授权真实使用，真实执行开关与保护开关默认关闭。
