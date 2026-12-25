# PIR 2026-12-13-001 第 38 轮修复提示词（F-106：修正 MACD 模拟盘操作指南的事实错误）

Prompt status: READY
PIR-Iteration: 38
PIR-Required: ["R38-1", "R38-2"]
接收方：B（实施）
来源：A 第 37 轮独立评审报告 `iterations/037/review-report.md`（结论 **CHANGES_REQUESTED**，82/100；R37-1/R37-2/R37-4 PASS，R37-3 FAIL；新增 **F-106（S2）**：`docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md` 存在 14 类与当前界面/后端行为不符的事实错误；F-102 保持开放）。本轮仅修正操作指南并做轻量复验，不改源码/测试，不扩大范围到 F-100（交易方向约束，待用户裁决）、AC-7（用户 2026-12-24 指示暂缓）或真实交易。

## 一、任务与不可变约束

- 任务 `2026-12-13-001-crypto-trade-lifecycle`，批次 `pir/2026-12-13-001-crypto-trade-lifecycle/`，第 38 轮。分支 `features/261213-trend-smc-full-chain`。开工前 `git pull --ff-only` 取到 A 第 37 轮评审与第 38 轮派工提交；被修复文件基线的源码提交为 `S=7d5e84f82a76acb3fe506b9787ce12afba4f12a7`（A 第 37 轮评审/第 38 轮派工提交的源码内容相对 `7d5e84f` 无变化；拉取前/后 HEAD 以实际记录为准）。下文行号以 `7d5e84f` 时的文件为准。
- **只允许修改一个文件**：`docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md`（A 第 37 轮评审 F-106 逐条修正）。**禁止**改 `apps/web/`、`runtime/python/`、`tradepulse-bootstrap/`、`scripts/e2e/`、其他文档、`iterations/037/` 及更早文档/证据、`history`、`plan.md`、任何迁移；若发现必须改代码才能成立的点，按 `BLOCKED` 如实报告而不是改代码。
- **工作区现状（开工前核对，必须保持不触碰、不提交）**：未跟踪用户文件 `docs/issues/2026-12-24-pir-2026-12-13-001-regression-audit.md` 和 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt` 均不得修改、不得删除、不得纳入提交；A 第 37 轮评审新增的 `iterations/037/review-report.md`、`iterations/037/evidence/review-037-a-*.txt` 与第 38 轮派工文档属 A 评审材料，不触碰。开工前工作区应除上述未跟踪文件与 A 文档外干净；如有偏差先按规则报告。
- **不要触碰部署克隆** `/root/workspace/projects/trade-pulse-deploy`（用户现场）；本机主栈（8080/8091/5432 及其 worker）与旧隔离栈（18080/18091/55432）不要停、不要改。
- **禁止**使用或回显真实 Deepcoin 凭据，禁止真实下单、访问真实交易所/测试网、读取真实资金。**测试与回归期间必须零外网访问**；不得把未运行检查写成 PASS。
- **不改 REAL 渠道行为**；不降低标准或弱化既有测试断言（web 476/475/0/1、Python 全量 1524/14 skipped、Java 全量 1641 等基线保持）。
- **F-100 未裁决**：指南须继续如实说明「空仓时死叉在 AUTO 下会自动开空」属 F-100 待裁决的既有行为、当前规避是 MANUAL（或拒绝/忽略已生成的 DRAFT），不得暗示已支持只做多；AC-7 保持 UNVERIFIED（按用户 2026-12-24 指示暂缓）。
- 本机资源约束：4 vCPU / 16GB，同一时刻最多运行 1 个重型命令（`mvn test` / `mvn verify` / 调用 Maven 的脚本 / `/opt/chrome-testing/chrome-wrapper.sh` / esbuild、vite、npm build、`tsc -b`）；不要用 `MAVEN_OPTS` 或 `-DargLine` 调高堆上限。
- 本轮**明确不做**：模板/入口/测试/Java/Python 代码修改、F-100、AC-7、真实执行与保护开关、回测/收益指标、新增功能或 UI 改动。

## 二、接手条件与交付步骤

1. **先拉取再动手**：`git pull --ff-only` 取到 A 的评审/派工提交，记录前后 SHA；读 `state.yaml`、`iterations/037/review-report.md`（§四 F-106 逐条）、`iterations/038/repair-prompt.md`。拉取失败/分叉按规则记 `BLOCKED`，不得绕过。
2. 开工前把 `state.yaml` 更新为 `phase: IMPLEMENTING` / `status: IMPLEMENTING` / `iteration: 38`，保留 `workspace.current_revision` 为 `7d5e84f82a76acb3fe506b9787ce12afba4f12a7`，写本轮 `next_action`；只改 B 负责的进度字段，不动 A 的约束/历史/AC/plan。
3. 按 §三～§四修正指南与取证；§五为交接回复必须包含。
4. 全部完成后**先提交并推送指南修正**（源码提交 S_new 即本轮唯一文档改动提交），得到提交 SHA；再在**该提交的独立干净 worktree**（`git status --porcelain` 为空）重跑 §四第 2 条要求的轻量回归并保存原始日志（日志头含 HEAD/预期 S_new/工作树/运行前后 git status/完整命令/起止时间）；随后写 `iterations/038/implementation-report.md`（`COMPLETED` 或如实 `PARTIAL`/`BLOCKED`），更新 `state.yaml`：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 38`、`artifacts.repair_prompt: iterations/038/repair-prompt.md`、`artifacts.implementation_report: iterations/038/implementation-report.md`、`artifacts.review_report: iterations/037/review-report.md`、`workspace.current_revision`: S_new、`current_dirty_files` 如实（应为空）、`next_action` 指向 A 独立复核；**不要**自行往 `history` 加条目；提交并推送报告、证据、state。回复 A「执行完成，等待评审」（或如实 PARTIAL/BLOCKED），不要自动开始下一轮。

## 三、R38-1 修正操作指南的 F-106 全部事实错误

被修文件：`docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md`（306 行）。**以下 14 项逐条修正，修正后不得再出现与代码不符的表述**；建议在报告中给出「F-106 编号 → 指南行号（修改后）→ 代码依据行号」对照表：

1. **PAPER 开启无确认框/风险声明（原 `:119-121`）**：
   - 当前事实：`TradesPage.tsx:356-370` 仅 `task.accountMode === 'LIVE'` 才 `setEnableConfirmTask(task)`（弹 `TradeEnableDialog` 确认视图，含风险声明勾选 `TradeEnableDialog.tsx:108-135`）；**PAPER 直接 `runEnable(task, false)`，不弹确认框、不要求勾选**；`TradeTaskService.java:678-683` 仅 `live && AUTO && !acknowledgedRisk` 报 `RISK_ACK_REQUIRED`。
   - 开启校验失败（422）的 `failures` 视图对 PAPER/LIVE 都显示（`TradesPage.tsx:342-344, 1013-1024`；`TradeEnableDialog.tsx:143-217` 逐条列出 `messageZh`/`hintZh` 并按 code 给账户/策略/编辑入口）。指南应写成：PAPER 点「开启」直接调用启用；若校验未通过会弹出「开启校验未通过」列表并给修复入口；只有实盘账户开启才弹确认框并要求勾选「我已了解自动交易风险，同意开启」。
2. **`/position` 执行模式卡片只读（原 `:151, :258`）**：
   - 当前事实：`PositionPage.tsx:179-194` 用 `loadTradeOptions()` 探测，`tradeBackend === 'ready'` 时 `:749-766` 展示只读卡片（`trades_position_readonly_note`：“自动执行方式已统一移到「交易管理」，这里只读展示当前配置。”）与「前往「交易管理」」链接；可编辑下拉/风险声明勾选框仅 legacy 分支 `:767-818`。当前后端没有 `/position` 编辑执行模式行的 UI（`grep execution-modes apps/web/src` 仅 `position/api.ts`），`PUT /api/v1/execution-modes` 是正式 API 入口。
   - 同时保留正确事实：「我的计划」列表与 DRAFT「审批 / 拒绝」、APPROVED「执行」、DRAFT/EXPIRED/REJECTED「删除」仍可用（`PositionPage.tsx:988-1132`）；执行时前端先调 `POST /api/v1/risk/precheck` 取 `orderToken` 再 `POST /api/v1/position-plans/{publicId}/execute`（`PositionPage.tsx:496-532`）。指南需改为：当前 `/position` 只读展示执行模式，修改请走 `PUT /api/v1/execution-modes`（或交易编辑开启中修改，见第 3 项）；legacy 编辑分支若提及须明确标注仅旧后端降级时可见。
3. **AUTO/MANUAL 开启中可改且同步（原 `:256`）**：
   - 当前事实：`TradeCreateModal.tsx:115` `lockedCore = editing && task.enabled`；`executionMode` 下拉 `:693-704` 无 `disabled`，编辑提交 `:408` 会 patch `executionMode`；后端 `TradeTaskService.java:279-285` 仅锁账户/策略/标的/周期，`:333-357` 锁执行通道/连接，`:426-428` 接受 `executionMode`，`:470-472` 开启中调用 `syncExecutionModeWhileEnabled`（`:1809-1831`）把交易执行方式与限额同步到 `execution_modes` 共享行（AUTO 且无限额→AUTO；任一限额→AUTO_LIMITED；MANUAL→MANUAL；任务上限为空则清空共享行上限）。
   - 指南应写明：开启中可改的是名称/备注/金额/`riskPct`/`maxNotionalPerOrder`/`maxAutoOrdersPerDay`/自动执行方式（AUTO/MANUAL）等；需先关闭再改的是账户、策略、标的、周期、执行通道（影子/真实）与执行连接。`trades_locked_fields_note` 的「执行方式」指执行通道（`i18n.tsx:1808-1819, 1899-1902`），不要与之混淆。
4. **执行模式解析顺序（原 `:259`）**：
   - 当前事实：`ExecutionModeService.resolve`（`:39-63`）按精确度从高到低：账户×策略×标的 → 账户×策略（instrument 为 null）→ 账户×标的（strategy 为 null）→ 账户默认（strategy/instrument 均 null）→ 新建 `ExecutionMode.of(accountId,null,null)`（mode=MANUAL、maxAutoOrdersPerDay=3，`:59-69`）。指南应写成这 5 步，不要写「账户 > 策略 > 标的 > 默认 MANUAL」。
5. **`maxNotionalPerOrder` 清空语义与风险声明入口（原 `:260-261`）**：
   - 当前事实（API）：`PUT /api/v1/execution-modes` 的 `maxNotionalPerOrder` 区分「请求体缺该 key（`body.containsKey` 为 false，保持旧值）」与「显式 null/空串（`clearMaxNotionalPerOrder=true` 清空旧值）」（`ExecutionModeController.java:71-84`、`ExecutionModeService.java:96-134`）；切 `AUTO`/`AUTO_LIMITED` 且无 `acknowledgedRisk=true` 时校验报错（`ExecutionModeService.java:114-116`）。
   - 当前事实（UI）：`PositionPage.tsx:411` 清空字段发送 `maxNotionalPerOrder: undefined`，`position/api.ts:129-133` `JSON.stringify` 会省略该键 → 后端视为未提供并**保留旧值**；且当前 `/position` 只读。真正 UI 清空路径：交易编辑把 `maxNotionalPerOrder` 留空并保存 → `TradeCreateModal.tsx:426-429` 发 `null` → `TradeTaskService.java:440-443` 置空并在开启中 `:470-472` / `:1809-1831` 以 `clearMaxNotionalPerOrder=true` 清空共享行（开启时 `:774-785` 同样清空）。
   - 风险声明：LIVE 单笔开启确认框需勾选（`TradeEnableDialog.tsx:108-135`、`canConfirmRealEnable` `executionFormat.ts:133-143`）；账户页批量开启仅 `liveCount > 0` 时才显示并要求勾选（`TradeBatchEnableDialog.tsx:30, 43-61, 69-70`）；后端开启仅 `live && AUTO && !acknowledgedRisk` 报 `RISK_ACK_REQUIRED`（`TradeTaskService.java:678-683`）。legacy `/position` 勾选框文案（`PositionPage.tsx:807-816`）只在旧后端降级出现；当前后端改执行模式请按 API 传 `acknowledgedRisk: true`。
6. **`AUTO_REJECTED` 与 `MANUAL`/`SIGNAL_STALE`/`SIGNAL_BEFORE_TASK_ENABLED` 区分（原 `:243`）**：
   - 当前事实：`AUTO_REJECTED` 只来自 `dispatch` 的 `catch (RuntimeException ex)`（`SignalPlanPoller.java:1351-1356`），如 `autoExecute` 抛出风控/额度/预检等异常；交易未开启/已暂停走 `MANUAL` 影子 detail「交易未开启或已暂停，未自动执行」（`:1330-1335`）；账户冻结走 `MANUAL` detail「账户已冻结，未自动执行」（`:1320-1323`）；执行模式 MANUAL 走 `MANUAL`（`:1339-1340`）；信号超出 300s 新鲜度在 `handleSignal` 直接 `SIGNAL_STALE` 跳过、不建计划/影子（`:263-269`）；早于交易生效时间 `SIGNAL_BEFORE_TASK_ENABLED` 跳过（`:279-285`）；诊断提示为 `STALE_SIGNAL`（`TradeTaskDiagnosisService.java:405-420`）。
   - 指南应把 `AUTO_REJECTED` 含义改为「AUTO/AUTO_LIMITED 下已建计划、调用自动执行 `autoExecute` 时被拒（风控/额度/预检/执行模式等异常）」，并把交易暂停/关闭、信号过期分别归到 `MANUAL` 影子与 `SIGNAL_STALE` 诊断。
7. **策略连续报错状态（原 `:235`）**：
   - 当前事实：`db.py:15` `_ERROR_THRESHOLD=5`、`:550-577` `bump_error` 第 5 次将策略 `status` 置 `ERROR`（不是 PAUSED）；交易侧 `TradeTaskStatusResolver.java:85-92` 把策略非 ACTIVE 推导为交易 `PAUSED`（`STRATEGY_ERROR`/`STRATEGY_PAUSED`）；`StrategyService.java:321-343` `resume` 接受 PAUSED 或 ERROR 并置 ACTIVE；`:355-367` `addVersion` 仅当当前为 ERROR 且新版本转译 OK 时置 ACTIVE，PAUSED 状态保存新版本不会自动恢复，需恢复按钮（`StrategiesPage.tsx:953-956` 对 PAUSED/ERROR 可点）。
   - 指南应写：连续 5 次报错后策略状态变 `ERROR`（交易页显示为暂停「策略出错」），修复后到策略页点「恢复」（PAUSED/ERROR 均可）或保存新版本（ERROR→ACTIVE）；等待下一根新收盘 K 线，旧 K 线不补单。
8. **PAPER 无「影子订单」页签（原 `:148, :239, :243, :247, :268`）**：
   - 当前事实：`TradeDetail.tsx:91` `shadow-orders` 标 `liveOnly: true`，`:283-286` `TABS.filter(tab => !tab.liveOnly || view?.accountMode === 'LIVE')`，PAPER 明细不显示该页签（页面顶部注释 `:109-111` 亦写明仅实盘账户）。
   - PAPER 拦截记录查看位置：「运行日志」页签把影子侧 `AUTO_REJECTED`/`PLAN_REJECTED`/`MANUAL`/`POSITION_PERIOD`（除 `LIVE_NOT_SUPPORTED`）与生命周期日志按时间倒序合并（`TradeTaskQueryService.java:711-745`）；「运行诊断」显示最近拦截与「最近一次执行链路」（`TradeTaskDiagnosisService.java:426, 475-517`、`TradeDetail.tsx:646-671`，i18n `trades_diagnosis_flow_shadow` 为「最近拦截」）。指南的页签表、§4.2 标题/正文、§4.4 都需改为 PAPER 看「运行日志」+「运行诊断」，不要引导点「影子订单」页签（可补充说明该页签仅实盘账户可见）。
9. **PAPER 手续费实际为 0（原 `:158-160, :271, :306`；另 `:146` 成交手续费列仍可保留）**：
   - 当前事实：PAPER 成交写入 `fills.fee = 0`（`db.py:1236-1239` 保证金路径、`:1059-1062` legacy 路径），现金只按保证金与已实现盈亏变动（`matching.py:182-313` `apply_open`/`apply_close`），**不扣手续费**；账户 `feeRate`/默认 `0.0005`（`SizingInput.java:36-40`）只用于计划估算（`PositionPlanService.java:1119-1124, 1191-1192`、`PositionSizer.java:68-82`）与资金桶统计估算（`StrategyAllocationService.java:317-335, 449-462`）。
   - 指南应区分：PAPER 实际成交/现金手续费为 0（无滑点、按信号入场价/计划入场价成交，结果偏乐观）；计划计算的 `computed.fees` 与资金桶统计使用账户费率或默认 0.0005 估算，不等于现金扣除。§6 的「默认费率 0 或无费率配置」也需改写一致。
10. **warmup 语义（原 `:133, :250`）**：
    - 当前事实：`warmup=250` 是内置 MACD `META.warmup`（`BuiltinIndicatorTemplates.java:172-179`、`indicator_compute.py:7, 158-161`），用于图表/指标的窗口建议；策略运行器按 `BARS_WINDOW` 默认 300 根取到事件 K 线并在本地截断（`engine.py:286, 295, 313`），并不按 250 硬门槛丢弃；MACD 第一个 `dif/dea` 点需 34 根（slow 26 + signal 9；`_ema(dif, signal)` 在 DIF 第 34 个值产生，即 bar 下标 25+8=33），模板取最近两点故至少需 35 根已收盘 K 线；`len(pts) < 2` 返回 `FLAT`。
    - 指南应改为：至少 35 根 K 线后 MACD 才可能有点；建议该周期已有 250 根以上历史（内置模板 warmup=250 的稳定性建议），无点不等于「必须满 250 才计算」；预热不足请等更多 K 线入库。
11. **权限拒绝示例（原 `:192`）**：
    - 当前事实：`permission_core.py:304-309` `BOTH_REDUCED` 为 RANGE 多空均半仓（allowLong=true、allowShort=true、sizeMultiplier=0.5），`PermissionGate.java:46-72` 放行并返回 0.5 乘数；不是拒绝。拒绝类为 `VETO_LONG`/`VETO_SHORT`/`DIRECTION_VETOED`、`OBSERVE`、`MTF_PERMISSION`（sizeMultiplier<=0 或状态 OBSERVE）、方向不允许等。
    - 指南 `:192` 应把「多空半仓」改为「方向被禁止（如 `VETO_LONG`/`VETO_SHORT`/`DIRECTION_VETOED`）、`OBSERVE`、仓位乘数为 0 等」，并可在 §3.5 说明 `BOTH_REDUCED` 半仓乘数 0.5 会缩小计划风险。
12. **F-100 规避表述（原 `:182`）**：
    - 当前事实：AUTO/AUTO_LIMITED 在 `dispatch` 立即尝试 `autoExecute`（`SignalPlanPoller.java:1341-1356`），只有被拒才留 DRAFT；不能靠「在 AUTO 下忽略草稿」避免空仓死叉自动开空。要避免空仓死叉自动开空必须用 MANUAL（`:1339-1340`，信号计划记 `MANUAL` 影子、计划停 DRAFT 等人工审批/拒绝/忽略）。
    - 指南 §3.2 与 §6 应改为：当前规避是 MANUAL 执行模式（或改策略逻辑不发出空仓死叉信号）；AUTO 下空仓死叉会立即尝试自动开空。不得暗示已支持只做多。
13. **交叉引用**：`:42`、`:174` 的「见 §五」改为「见 §4.1」；`:161` 的「（§五）」改为「（§4.2）」；全文交叉引用与章节标题核对一致。
14. **次要表述**：
    - `:143` 信号页签「K 线时间」实际展示 `createdAt`（`TradeDetail.tsx:901`、`TradeSignalItem.createdAt`）；可写为「记录时间（createdAt）」并说明 `barTime` 字段存在但当前表格未显示（`TradeSignalItem` 有 `barTime`，`SignalTable` 只渲染 `createdAt`）。
    - `:151/189/257` 手工确认流程：DRAFT 可「审批」或「拒绝」；审批后状态为 APPROVED，再点「执行」（前端先 `/api/v1/risk/precheck` 取 `orderToken`，再 `POST /api/v1/position-plans/{publicId}/execute`，`PositionPage.tsx:496-532`、`PositionPlanService.java:232-275`）；API 侧 `POST /api/v1/position-plans/{publicId}/approve`、`/reject`、`/execute`（需 `orderToken`，由 `/api/v1/risk/precheck` 签发）。不要写成 DRAFT 可直接执行。
- 修正时保留以下已核正确的部分：模板前提/复制名「MACD 副本」/默认 12/26/9、金叉 BUY/死叉 SELL、`reversal_pending_confirmation` 仅 PAPER + 仅 DRAFT 排除且离开 DRAFT 清除、PAPER 闸门顺序（权限→结构化→冷却→反向平仓→B23→建计划）、B23 3 条与 UTC 自然日、额度收敛顺序（订阅 maxNotional 先折算→sizeMultiplier→有效上限取小）、默认 ATR 回退、F-100 待裁决边界、AC-7 暂缓且 UNVERIFIED、真实执行与保护开关默认关闭、§五验证入口与「第 35 轮 E2E 证据不冒充第 37 轮新证据」声明。

## 四、R38-2 轻量回归、干净树证据与报告

1. **提交与推送**：完成指南修正后提交并推送（建议 commit message 形如 `docs(r38): correct MACD paper trading guide to match current UI and backend (PIR 2026-12-13-001)`），记录 S_new SHA；核对 `git ls-remote` 与本地一致。
2. **干净树轻量回归**（S_new 独立干净 worktree，串行执行；本轮仅改文档，若判断无需重跑 Java/Python 全量须在报告写明理由，但以下至少执行并保存原始日志）：
   - web：`node --experimental-strip-types --test tests/*.test.ts`（预期 476 tests / 475 pass / 0 fail / 1 skipped）与 `./node_modules/.bin/tsc -b` EXIT=0；
   - Python runner 专项：`cd runtime/python && .venv/bin/python -m pytest -q -rs -p no:cacheprovider tests/test_macd_cross_template.py`（预期 5 passed）；
   - 文档事实复核：对修正后的指南逐条 grep/对照 §三 14 项代码依据（至少覆盖 `TradesPage.tsx:356-370`、`PositionPage.tsx:749-766/988-1132`、`TradeCreateModal.tsx:408/693-704`、`ExecutionModeService.java:39-69/114-134`、`ExecutionModeController.java:71-84`、`SignalPlanPoller.java:263-285/1320-1356`、`db.py:15/550-577/1236-1239`、`PermissionGate.java:46-72`、`TradeDetail.tsx:91/283-286`），把对照表写入报告 §三；
   - 所有日志头含 HEAD=S_new、前后 porcelain `[]`、EXIT=0；重型命令串行。
   - Java 全量/Python 全量/PG 迁移未重跑须写理由（仅文档改动，源码与 `7d5e84f` 完全一致，第 37 轮 S_new 干净树全量证据仍有效但不冒充第 38 轮新证据）；如自行选择重跑，按基线记录计数。
3. **零外网**：测试与回归期间零外网访问；未启动隔离栈则在报告如实说明。
4. **报告 `iterations/038/implementation-report.md`**：顶部 `PIR-Iteration: 38`、状态（COMPLETED/PARTIAL/BLOCKED）、执行者 B、派工提示词路径与来源（`iterations/037/review-report.md`）；Git 拉取前后 SHA、源码/报告提交 SHA、远端核对、工作区剩余改动；开工/结束时间（带时区）与有效工作分钟、预估 vs 实际偏差；修改文件（路径、SHA-256）；**R38-1/R38-2 的 PASS/FAIL、修改位置、关闭条件**；F-106 14 项逐条修正对照表（F-106 编号 → 修改后指南行号 → 代码依据文件:行号 → 修改后句子摘录）；回归日志头/计数；未运行项与原因；限制/未验证项（F-100 待裁决、AC-7 仍 UNVERIFIED、整体 6/7）；后台任务与子代理台账（`COMPLETED` 时 `PIR-Inflight: []`）；「是否触及真实凭据 / 真实交易所或测试网 / 其它外网」逐项如实。**PIR-Checks** 逐条列 R38-1/R38-2 PASS/FAIL；**PIR-Evidence** 逐项对应；不得用第 37 轮结果充数。
5. **时间预估（A 基线）**：约 **45 分钟（30–75 分钟）** 有效工作。依据：F-106 14 项对照读码与改写指南约 20–35；干净树 web/tsc/runner 专项与证据约 8–20；报告与提交约 10–20。若开工复核需修正区间，写明依据；超过 A 上界 2 倍（150 分钟）先说明并保存检查点。
6. 后台任务与子代理按 PIR 规则登记、对账，交接前全部回收/停止；等待评审时不得私自继续下一轮。
7. 清理：只提交本轮指南修正与批次报告/证据/state；不提交未跟踪用户文件 `docs/issues/2026-12-24-pir-2026-12-13-001-regression-audit.md` 与 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`；不使用 `git add -A`，暂存后核对 `git diff --cached --name-only`；回收你创建的隔离容器/进程/worktree。

## 五、交接回复必须包含

拉取前/后 SHA、源码与报告提交 SHA、远端核对；开工/结束时间与有效工作分钟；实际修改文件（应为指南 1 个）；**F-106 14 项逐条修正对照**（编号、修改后行号、代码依据、修改后表述要点）；每条 `R38-1/R38-2` 的 PASS/FAIL 与命令、原始日志路径；干净树 web/tsc/runner 计数与证据；Java/Python 全量是否重跑及理由；未运行项与已知限制（F-100 待裁决、AC-7 仍 UNVERIFIED、真实 Testnet/Demo、真实凭据/网络、整体 6/7）；**是否触及真实凭据 / 真实交易所或测试网 / 其它外网三类分别如实回答**；工作区剩余改动（仅未跟踪用户文件）；只完成部分则 `PARTIAL`/`BLOCKED` 如实，不写 COMPLETED。
