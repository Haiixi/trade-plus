# PIR 2026-12-13-001 第 37 轮独立评审报告

- 结论：**CHANGES_REQUESTED**（R37-1/R37-2/R37-4 PASS；R37-3「MACD 模拟盘操作指南」FAIL，F-102 保持开放；计划内剩余交付仅操作指南修正与复验）
- 评审：A（独立评审）；日期：2026-12-25（Asia/Shanghai）；PIR 版本：2.3.0（旧批次，`pir_check.py` 返回 `{"valid": false, "legacy": true}`，按原协议人工复核）
- 送审实施报告：`iterations/037/implementation-report.md`（B，`COMPLETED`）；报告/证据/state 提交 `6ed7bd28e44c3a2bc0b86011e31f487cc205dc16`（R1），随后 `5394aa09f840e70e0fc5e403977707bb09627516`（R2）仅补记 R1 SHA（当前 HEAD）
- 送审源码：`7d5e84f82a76acb3fe506b9787ce12afba4f12a7`（S_new；父提交 `6beb4b9a055ca73766531bcd2c8423607d0a4c7a` 即 A 第 36 轮评审/第 37 轮派工提交）
- 送审源码范围：`6beb4b9..7d5e84f` **6 files changed, +1108 / −1**，全部在 `allowed_paths` 内（`apps/web/`、`runtime/python/`、`docs/superpowers/specs/`）；无 `pir/` 进入源码提交，未改 Java 生产代码，无迁移改动（V73 未改，无 V74）
- 评审前状态：`phase: READY_FOR_REVIEW` / `status: IMPLEMENTING`（A 置 `REVIEWING / REVIEWING` 后独立复核；HEAD/远端均 `5394aa0`）
- 本轮终态：`phase: ITERATING` / `status: CHANGES_REQUESTED`，`iteration: 38`，整体 **6/7**（AC-1..AC-6 PASS，AC-7 UNVERIFIED）；计划内交付 F-102 未关闭

## 结论

- **CHANGES_REQUESTED**。第 37 轮必达项中：**R37-1 PASS**（MACD 金叉/死叉策略模板与新建入口、web 测试 5 项）、**R37-2 PASS**（runner 级测试直接加载 web 真源，5 项）、**R37-4 PASS**（先失败分类、干净树回归、证据与报告）；**R37-3 FAIL**（`docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md` 存在多处与当前界面/后端行为不符的事实错误，见新增 **F-106（S2）**）。F-102 按「模板 + runner 级测试 + 操作指南」三项交付，指南不成立故 F-102 保持开放，F-106 不关闭。
- 主路径独立复核（A 亲自读码）：（1）R37-1 模板唯一真源 `apps/web/src/features/strategies/sampleSource.ts:36-76`（`StrategyTemplateId`/`DEFAULT_STRATEGY_TEMPLATE`/`MACD_CROSS_TEMPLATE`），`strategyTemplateSource` 为纯函数（`:144-154`）；`StrategiesPage.tsx:205/397/825/839-861` PYTHON 方言模板下拉、切换方言重置并回到既有示例；i18n 4 键中英双语（`i18n.tsx:914-923`）；模板逻辑 `pts = ctx["indicator"]("MACD 副本")` 不传参、`len(pts) < 2` 返回 `{"side":"FLAT"}`、金叉 `BUY`/`macd_golden_cross`、死叉 `SELL`/`macd_dead_cross`、仅 `side/strength/reason`、无 import；内置 MACD 默认 12/26/9 与复制名「MACD 副本」核对正确（`BuiltinIndicatorTemplates.java:166-170`、`CustomIndicatorController.java:89`、`IndicatorsPage.tsx:189`）。（2）R37-2 `runtime/python/tests/test_macd_cross_template.py` 正则读取 web 真源、测试内自检 `on_bar` 与 `ctx["indicator"]`；360 根 5m 序列 6 个交叉（BUY/SELL 各 3）；无未来测试有效，因为 `engine.py:311-316` 本地截断事件后 bar；默认参数=显式 12/26/9；改名/缺失触发 `IndicatorReferenceError`（`engine.py:29-57`）并隔离其它策略；静态加载无 import。（3）R37-4 先失败日志为导出/模板常量缺失导致的 `AssertionError`（非业务断言失败），B 已如实分类。
- A 亲自复跑（记录 `iterations/037/evidence/review-037-a-web-tests.txt`、`review-037-a-python-runner.txt`）：`strategyTemplates.test.ts` **5/5 pass**；全量 web **476 tests / 475 pass / 0 fail / 1 skipped，RC=0**；`tsc -b` **RC=0**；`test_macd_cross_template.py` **5 passed in 7.44s，EXIT=0**。
- 独立核对 B 证据：S_new 干净树日志头 HEAD 均为 `7d5e84f82a76acb3fe506b9787ce12afba4f12a7`、porcelain 前后 `[]`、EXIT=0；web 全量 476/475/0/1、tsc EXIT=0、Java 定向 **364/0/0/0**、Java 全量 **1641/0/0/0**、PG V1..V73 **73/73（66 表，V73 列在、无 V74）**、R34 带 PG **21 passed**、Python 全量 **1524 passed/14 skipped**（+5）；基线 `0a06be9` 先失败 web 5 failed / Python 5 failed（引用缺失，报告分类正确）；文件 SHA-256 抽核与报告 §五一致；证据 URL 仅 `127.0.0.1`（56）、`javadoc.io`（2）、`docs.pytest.org`（1），未发现凭据/外网；E2E 未重跑理由合规（未改 `scripts/e2e/`，且不冒充第 37 轮新证据）。
- **F-106（S2，阻断 R37-3）**：操作指南多处事实错误，会直接误导用户操作与排障，必须修正后复验（§四逐条给出证据）：
  1. §2.5（`:119-121`）称 PAPER 点击「开启」弹出确认框并勾选「我已了解自动交易风险，同意开启」；实际 `TradesPage.tsx:356-370` 仅 `accountMode === 'LIVE'` 才弹 `TradeEnableDialog`，PAPER 直接 `runEnable(task, false)`；`TradeTaskService.java:678-683` 仅 `live && AUTO` 才校验 `RISK_ACK_REQUIRED`。失败列表视图仍存在（`:342-344, 1013-1024`），需分开描述。
  2. §2.7（`:151`）与 §4.3（`:258`）称 `/position` 页提供自动执行模式切换与风险声明勾选框；当前后端 `loadTradeOptions()` 成功时 `tradeBackend === 'ready'`，该卡片只读并引导到 `/trades`（`PositionPage.tsx:179-194, 749-766`），可编辑控件与勾选框仅 legacy 分支（`:767-818`）；「我的计划」仍可审批/拒绝/执行（`:988-1132`），但当前 UI 没有执行模式行编辑器。
  3. §4.3（`:256`）称开启中 AUTO/MANUAL 执行方式锁定需先关闭；实际 `TradeCreateModal.tsx:115, 408, 693-704` 可编辑，后端仅锁身份字段（`TradeTaskService.java:279-285`）与执行通道/连接（`:333-357`），接受 `executionMode`（`:426-428`）并在开启中同步执行模式行（`:470-472`、`:1809-1831`）；`trades_locked_fields_note` 的「执行方式」指执行通道（真实/影子）。
  4. §4.3（`:259`）解析顺序「账户 > 策略 > 标的 > 默认 MANUAL」与实现不符；`ExecutionModeService.resolve`（`:39-63`）为：账户×策略×标的 → 账户×策略 → 账户×标的 → 账户默认 → 新建默认 MANUAL。
  5. §4.3（`:260-261`）称界面勾选风险声明、页面清空上限会传空串清除旧值；实际当前 `/position` 只读且 `PositionPage.tsx:411` 发送 `undefined`，`position/api.ts:129-133` `JSON.stringify` 省略键，`ExecutionModeController.java:71-84` 只识别显式 null/空串，`ExecutionModeService.java:125-134` 保留旧值；真正清空路径是交易编辑留空（`TradeCreateModal.tsx:426-429` 发 null → `TradeTaskService.java:440-443, 470-472, 1809-1831` 清共享行）或 API 显式 null/空串；`ExecutionModeService.java:114-116` 仅 API 要求 JSON 缺 `acknowledgedRisk` 时切 AUTO 报错；开启风险声明 UI 仅 LIVE 弹窗（`TradeEnableDialog.tsx:108-135`、`TradesPage.tsx:365-368`），批量开启仅 `liveCount > 0` 才要求（`TradeBatchEnableDialog.tsx:30, 43-61, 69-70`），后端仅 live+AUTO 校验。
  6. §4.2（`:243`）把「交易已暂停/关闭、信号过期」列为 `AUTO_REJECTED`；实际暂停/关闭走 `MANUAL` 影子「交易未开启或已暂停，未自动执行」（`SignalPlanPoller.java:1330-1335`），过期信号直接 `SIGNAL_STALE` 跳过不建计划/影子（`:263-269`），早于生效时间走 `SIGNAL_BEFORE_TASK_ENABLED`（`:279-285`）；`AUTO_REJECTED` 仅来自 `dispatch` 捕获 `autoExecute` 异常（`:1351-1356`），诊断侧为 `STALE_SIGNAL`（`TradeTaskDiagnosisService.java:405-420`）。
  7. §4.1（`:235`）称「连续 5 次报错自动暂停口径」；实际 `db.py:15, 550-577` 将策略状态置 `ERROR`（不是 PAUSED），交易侧由 `TradeTaskStatusResolver.java:85-92` 推导为 `PAUSED/STRATEGY_ERROR`；`StrategyService.java:321-343` 的 `resume` 接受 PAUSED/ERROR，`addVersion` 仅 ERROR 且转译 OK 时置 ACTIVE（`:355-367`），PAUSED 状态保存新版本不会自动恢复。
  8. §2.7（`:148`）与 §4.2/§4.4（`:239, 243, 247, 268`）把「影子订单」页签当作 PAPER 可见；实际 `TradeDetail.tsx:91` 该页签 `liveOnly: true`，`:283-286` 对非 LIVE 过滤掉。PAPER 的影子拦截记录应查看「运行日志」（`TradeTaskQueryService.java:711-745` 合并 `AUTO_REJECTED`/`PLAN_REJECTED`/`MANUAL` 等）与「运行诊断」的最近拦截/最近一次执行链路（`TradeTaskDiagnosisService.java:426, 480-517`、`TradeDetail.tsx:646-671`）。
  9. §2.7（`:158-160`）、§4.4（`:271`）、§6（`:306`）称 PAPER 按账户费率扣手续费、未配置为 0；实际 PAPER 成交写库手续费恒为 0（`db.py:1236-1239` 保证金路径与 `:1059-1062` legacy 路径），现金不扣手续费（`matching.py:182-313` apply_open/apply_close）；账户费率/默认 `0.0005`（`SizingInput.java:36-40`）只用于计划估算（`PositionPlanService.java:1119-1124, 1191-1192`、`PositionSizer.java:68-82`）与资金桶统计估算（`StrategyAllocationService.java:317-335, 449-462`）。
  10. §2.6（`:133`）、§4.2（`:250`）把 `warmup=250` 当成运行器硬门槛；实际 250 是指标 `META.warmup` 提示（`BuiltinIndicatorTemplates.java:172-179`、`indicator_compute.py:7, 158-161`），策略运行器按 `BARS_WINDOW` 默认 300 根取到事件 K 线并在本地截断（`engine.py:286, 295, 313`）；MACD 第一个 `dif/dea` 点需要 34 根（slow 26 + signal 9 → 首点下标 25+8=33），模板取最近两点故至少需 35 根 K 线；建议 250 根仅为稳定性建议，不是「预热不足 250 根」才无点。
  11. §3.3（`:192`）把「多空半仓」列为权限不满足导致连平仓都不执行；实际 `BOTH_REDUCED` 允许做多做空且 `sizeMultiplier=0.5`（`permission_core.py:304-309`、`PermissionGate.java:46-72`），应改为拒绝类状态示例（`VETO_LONG`/`VETO_SHORT`/`DIRECTION_VETOED`/`OBSERVE`/`sizeMultiplier<=0` 等）。
  12. §3.2（`:182`）称 AUTO 下可忽略空仓死叉产生的草稿；实际 AUTO 在 dispatch 立即尝试 `autoExecute`（`SignalPlanPoller.java:1341-1356`），只有在被拒后才保留 DRAFT，不能靠「忽略草稿」避免自动开空；要避免应切 MANUAL（`:1339-1340`）。
  13. 交叉引用错误：`:42`、`:174` 的「见 §五」应为 §4.1；`:161` 的「（§五）」应为 §4.2。
  14. 次要表述：§2.7（`:143`）「K 线时间」实际信号表展示 `createdAt`（`TradeDetail.tsx:901`）；`:151/189/257` 手工计划是 DRAFT「审批/拒绝」、APPROVED 后「执行」（执行前预检令牌），不是 DRAFT 一步完成三动作。
- `PIR-AC: {"AC-1":"PASS","AC-2":"PASS","AC-3":"PASS","AC-4":"PASS","AC-5":"PASS","AC-6":"PASS","AC-7":"UNVERIFIED"}`
- `PIR-Inflight: []`
- 整体批次进度：**6/7（86%）**（AC-1..AC-6 沿用历轮与本轮回归；AC-7 UNVERIFIED）。本轮进度：R37-1..R37-4 中 **3/4 PASS**（R37-1/R37-2/R37-4 PASS，R37-3 FAIL）。本轮返工次数：1（R37-3 文档事实错误，第 38 轮返修）。本轮实际耗时约 65 分钟（A 评审 2026-12-25T08:05→09:10；B 实施约 40 分钟，A 派工预估 90 分钟/60–150，落区间下界以下，主因本轮未改 Java 生产代码且 E2E 未重跑）。
- 执行者评分：**82 / 100**。扣分：R37-3 操作指南存在 14 类事实错误（其中 PAPER 开启确认框、`/position` 可编辑、AUTO/MANUAL 锁定、执行模式解析顺序、清空上限语义、`AUTO_REJECTED` 原因、影子订单页签可见性、PAPER 手续费等会直接导致用户按图操作失败或误判，−14）；报告有少量行号端点偏移（如 `sampleSource.ts:144-157` 实际 `:144-154`，不影响行为核对，−2）；模板/入口/web 测试、runner 级测试 5 项、先失败分类、干净树全量回归证据完整真实（保留 82 分主体）；`PIR-Inflight: []`，未触真实凭据/外网。
- 下一步：第 38 轮仅修正 `docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md` 的 F-106 全部事实错误并做轻量回归/证据（`iterations/038/repair-prompt.md`：R38-1 指南修正、R38-2 复验/证据/报告）。F-100（交易方向约束）仍待用户裁决；AC-7 按用户 2026-12-24 指示暂缓，保持 UNVERIFIED；真实执行与保护开关默认关闭，不授权真实使用。

## 一、已检查的任务包与证据

- 任务包 `pir/2026-12-13-001-crypto-trade-lifecycle/`：`state.yaml`（评审前 `READY_FOR_REVIEW / IMPLEMENTING`、`iteration: 37`、`current_revision: 7d5e84f...`）、`plan.md`、`iterations/037/repair-prompt.md`（R37-1..R37-4）、`iterations/037/implementation-report.md`（169 行）、`iterations/037/evidence/` 14 份 B 证据 + A 复核新增 `review-037-a-web-tests.txt`、`review-037-a-python-runner.txt`。
- 提交链核对：`6beb4b9`（A 第 36 轮评审/第 37 轮派工，2026-12-25 07:22:53 +0800）→ `7d5e84f`（B 第 37 轮源码 S_new，07:34:33 +0800，`feat(r37): add MACD golden/dead cross strategy template, runner tests and paper trading guide (PIR 2026-12-13-001)`）→ `6ed7bd2`（B 报告/证据/state R1，08:02:58 +0800，15 files）→ `5394aa0`（B 补记 R1 SHA R2，08:03:17 +0800，2 files）。`git merge-base --is-ancestor 7d5e84f HEAD` 成立；本地 HEAD 与 `git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 均为 `5394aa09f840e70e0fc5e403977707bb09627516`。
- 范围与历史保护：源码提交 `7d5e84f` 仅 6 文件（`apps/web/src/features/strategies/sampleSource.ts`、`StrategiesPage.tsx`、`apps/web/src/shared/i18n.tsx`、`apps/web/tests/strategyTemplates.test.ts`、`runtime/python/tests/test_macd_cross_template.py`、`docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md`），全部在 `allowed_paths` 内，不含 `pir/`、`plan.md`、`history`、`iterations/036/` 及更早文档/证据、`scripts/e2e/`、Java 代码或迁移；B 两次文档提交仅新增 `iterations/037/`（报告 + 14 份证据）并更新 `state.yaml` 的 B 负责字段（`phase/status/iteration/current_revision/current_dirty_files/artifacts/next_action`），`history` 仍 36 条（B 未加）；未跟踪用户文件 `docs/issues/2026-12-24-pir-2026-12-13-001-regression-audit.md` 与 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt` 保持未跟踪、未触碰、未提交。`git worktree list` 仅主检出；临时 `/tmp/r37-clean`、`/tmp/r37-baseline` 已回收（B 证据 `r37-final-cleanup-worktree.txt`），容器仅剩既有 `tradepulse-paper-e2e-pg`（未触碰）。
- 干净树证据独立核对（A 亲自读取每份日志头/尾与计数）：`r37-final-00-worktree.txt`（HEAD `7d5e84f`、父 `6beb4b9`、is-ancestor yes、porcelain before/after `[]`、迁移尾 V73、EXIT=0）、`r37-final-web-tests.txt`（**476 tests / 475 pass / 0 fail / 1 skipped**）、`r37-final-web-tsc.txt`（EXIT=0）、`r37-final-java-targeted.txt`（**364/0/0/0**）、`r37-final-java-full.txt`（**1641/0/0/0**）、`r37-final-pg-migrate.txt`（**73/73、66 表、V73 列 `reversal_pending_confirmation:boolean:NO:false`、V74 无**）、`r37-final-r34-tests-pg.txt`（**21 passed**）、`r37-final-python-full.txt`（**1524 passed/14 skipped**）、`r37-final-summary.txt`（全 0）。所有日志头 HEAD=`7d5e84f...`、前后 porcelain `[]`、EXIT=0。
- 先失败基线证据独立核对：`r37-baseline-fail-web.txt`（`HEAD=0a06be9...`、`tests 5 / pass 0 / fail 5`，`AssertionError`：`sampleSource.ts must export strategyTemplateSource`、`sampleSource.ts must export MACD_CROSS_TEMPLATE`、`strategy_template_label present in DICT`）；`r37-baseline-fail-python.txt`（`5 failed in 0.31s`，`AssertionError: MACD_CROSS_TEMPLATE not found in /tmp/r37-baseline/apps/web/src/features/strategies/sampleSource.ts`）；均为引用/导出缺失，非业务断言失败，B 报告 §1.1/§四 分类如实；`PORCELAIN_BEFORE` 仅两个新测试文件（生产代码未改）。
- 文件 SHA-256 抽核（A 亲自 `sha256sum`，与报告 §五一致）：`sampleSource.ts e97fb33b...`、`StrategiesPage.tsx 0df88a9d...`、`i18n.tsx d8648e61...`、`strategyTemplates.test.ts dda51670...`、`test_macd_cross_template.py 5bcca9ce...`、操作指南 `fe868b1d...`。
- 测试源码核对：`strategyTemplates.test.ts` 5 项覆盖默认模板、MACD 源码关键内容、方言切换、无 import/静态检查、i18n 键；`test_macd_cross_template.py` 5 项（行 364/377/409/454/511）覆盖真源静态加载、360 根序列 6 交叉、无未来、默认=显式 12/26/9、改名/缺失隔离；既有断言未删除/弱化；测试不触网、不使用真实凭据。
- 零外网/凭据扫描（A 亲自）：全部 B 证据 URL 主机仅 `127.0.0.1`（56 次）、`javadoc.io`（2 次）、`docs.pytest.org`（1 次），无 Deepcoin/Feishu 域名；`grep -iE "password=|passwd|api_key=|apiKey\"?:"` 无命中；`PG_DSN` 已 `<redacted>`。
- 时间核对：A 派工预估约 90 分钟（60–150）；B 报告开工 2026-12-25T07:23:26+08:00 → 结束 08:03:00，有效约 40 分钟；Git 时间 `7d5e84f` 07:34:33、`6ed7bd2` 08:02:58、`5394aa0` 08:03:17，首末挂钟约 39.8 分钟，与报告自洽；未超上界 150（低于下界，因未改 Java 生产代码、未重跑 E2E），不扣分。
- 评审方式与限制：A 亲自核对提交链、diff、全部日志头尾/计数、SHA-256、测试源码与关键代码，并亲自复跑 web 专项/全量/tsc 与 runner 专项 5 项（证据 `review-037-a-web-tests.txt`、`review-037-a-python-runner.txt`）；未自行复跑 Java 全量/Python 全量/PG 迁移/隔离栈 E2E，这些依赖 B 干净树日志（已核对 HEAD/porcelain/EXIT/计数/时间）。未使用真实凭据/真实交易所或测试网/真实资金。本轮未派发审查子智能体，A 亲自完成评审（用户授权主会话审查、子代理实施）。

## 二、本轮必达项与批次进度

| 范围（第 37 轮必达项 / 发现） | 结果 | 证据或未达条件 |
|---|---|---|
| R37-1 MACD 金叉/死叉策略模板与新建入口（F-102 部分） | **PASS** | `sampleSource.ts:36-76` 模板真源 + `:144-154` 纯函数；`StrategiesPage.tsx:205/397/825/839-861` 模板下拉、切换方言重置、`startCreate` 重置；i18n 4 键；web 新增 5 项全过、全量 476/475/0/1、`tsc -b` EXIT=0；先失败 web 5 failed（导出缺失）；A 复跑 5/5 + 全量 + tsc 通过；模板默认 12/26/9 与复制名「MACD 副本」核对正确 |
| R37-2 runner 级测试（模板真源×真实运行器/指标路径） | **PASS** | `test_macd_cross_template.py:364/377/409/454/511` 直接读取 web 真源并自检；6 交叉（BUY/SELL 各 3）、无未来（`engine.py:311-316` 截断）、默认=显式 12/26/9、改名/缺失 `IndicatorReferenceError` 且隔离其它策略、无 import；A 复跑 5 passed in 7.44s；全量 Python 1524 passed/14 skipped（+5）；先失败 5 failed（引用缺失） |
| R37-3「MACD 模拟盘操作指南」 | **FAIL** | **F-106（S2）**：指南 14 类事实错误（见 §四），§2.5 PAPER 开启确认框、`/position` 可编辑、AUTO/MANUAL 锁定、解析顺序、清空上限、`AUTO_REJECTED`、影子订单页签、PAPER 手续费、warmup、BOTH_REDUCED、AUTO F-100 规避、交叉引用等与当前代码/界面不符；需第 38 轮修正后复验 |
| R37-4 回归、干净树证据与报告 | **PASS** | 先失败日志分类如实；S_new `7d5e84f` 干净树串行：web 476/475/0/1、tsc EXIT=0、Java 定向 364/0/0/0、Java 全量 1641/0/0/0、PG 73/73+66 表、R34 带 PG 21 passed、Python 1524/14 skipped、summary 全 0；E2E 未重跑理由合规；报告 §一..§八完整；`PIR-Inflight: []`；无真实凭据/外网 |

旧发现状态：**F-98/F-99/F-101/F-103/F-104/F-105 关闭**（第 36 轮已核）；**F-100 待用户裁决**（保持开放）；**F-102 保持开放**（R37-1/R37-2 已具备，R37-3 未过）；**F-106 新增开放（S2）**。

批次 AC 进度：AC-1 PASS、AC-2 PASS、AC-3 PASS、AC-4 PASS、AC-5 PASS、AC-6 PASS、AC-7 UNVERIFIED；整体 **6/7（86%）**。

## 三、阶段进度与执行质量

| 口径 | 上次（第 36 轮） | 本次（第 37 轮） | 证据与剩余条件 |
|---|---|---|---|
| 本轮必达项 | 4/4 PASS | **3/4 PASS**（R37-1/R37-2/R37-4 PASS；R37-3 FAIL） | R37-3 待第 38 轮修正 |
| 批次 AC | 6/7（AC-7 UNVERIFIED） | **6/7（AC-7 UNVERIFIED）** | AC 无变化 |
| 派工预估 vs 实际 | A 180（120–270）；B 79 分钟 | A 90（60–150）；B 40 分钟 | 落在区间下界以下，原因合理，不扣分 |
| 执行者评分 | 96 | **82** | 见 §结论扣分 |
| 本轮返工次数 | 0 | 1（R37-3 文档，待第 38 轮） | — |
| 首次验过的原目标 | F-103/F-104/F-105 修复 | F-102 模板与 runner 测试首次通过；操作指南未通过 | F-102 未关闭 |
| 计划内剩余交付 | F-102、F-100 待裁决、AC-7 暂缓 | **操作指南修正（F-106）**；F-100 待裁决；AC-7 暂缓（用户 2026-12-24） | `iterations/038/repair-prompt.md`（待写） |

## 四、发现的问题

- **F-106（S2，阻断 R37-3 / F-102 关闭）——操作指南 `docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md` 多处事实错误**：
  1. **`:119-121`（§2.5）PAPER 开启无确认框/风险声明**：`TradesPage.tsx:356-370` 仅 `task.accountMode === 'LIVE'` 才 `setEnableConfirmTask(task)`，PAPER 直接 `runEnable(task, false)`；`TradeTaskService.java:678-683` 仅 `live && AUTO && !acknowledgedRisk` 报 `RISK_ACK_REQUIRED`。当前 UI 的 `TradeEnableDialog` 确认视图（含风险声明勾选）只在 LIVE 出现（`TradesPage.tsx:365-368`、`TradeEnableDialog.tsx:80-141`）；开启失败 422 的 `failures` 视图对所有账户显示（`TradesPage.tsx:342-344, 1013-1024`、`TradeEnableDialog.tsx:143-217`）。
  2. **`:151, :258`（§2.7/§4.3）`/position` 执行模式卡片只读**：`PositionPage.tsx:179-194` 通过 `loadTradeOptions()` 探测，`tradeBackend === 'ready'` 时 `:749-766` 展示 `trades_position_readonly_note`（“自动执行方式已统一移到「交易管理」，这里只读展示当前配置。”）与跳转 `/trades` 链接；可编辑下拉与风险声明勾选框只在 legacy 分支 `:767-818`。当前 UI 没有执行模式行编辑器；「我的计划」列表与审批/拒绝/执行按钮仍在 `:988-1132`（DRAFT 可审批/拒绝，APPROVED 执行经预检）。
  3. **`:256`（§4.3）AUTO/MANUAL 未锁定**：`TradeCreateModal.tsx:115` `lockedCore = editing && task.enabled` 仅用于账户/策略/标的/周期与执行通道/连接（`:556, 588, 625, 668, 713, 728, 753`），`executionMode` 下拉 `:693-704` 无 `disabled`，编辑提交 `:408` patch `executionMode`；后端仅身份字段锁定（`TradeTaskService.java:279-285`）、执行通道/连接锁定（`:333-357`），`:426-428` 接受 `executionMode`，`:470-472` 开启中调用 `syncExecutionModeWhileEnabled`（`:1809-1831`）同步行模式/限额。`trades_locked_fields_note`（`i18n.tsx:1899-1902`）的「执行方式」指执行通道（真实/影子），不是 AUTO/MANUAL。
  4. **`:259`（§4.3）解析顺序**：`ExecutionModeService.resolve`（`:39-63`）顺序为：账户×策略×标的精确行 → 账户×策略（instrument null）→ 账户×标的（strategy null）→ 账户默认（均 null）→ 构造默认 MANUAL（`ExecutionMode.of` `:59-69`），不是「账户 > 策略 > 标的 > 默认 MANUAL」。
  5. **`:260-261`（§4.3）清空上限语义与风险声明入口**：`PositionPage.tsx:411` 发送 `maxNotionalPerOrder: modeMaxNotional.trim() || undefined`；`position/api.ts:129-133` `JSON.stringify(body)` 省略 undefined 键；`ExecutionModeController.java:71-84` 仅 `body.containsKey` 且 null/blank 才 `clearMaxNotionalPerOrder=true`，`ExecutionModeService.java:125-134` 否则保留旧值；当前 `/position` 只读，页面根本无法编辑。真正 UI 清空路径为交易编辑留空（`TradeCreateModal.tsx:426-429` 发 `null` → `TradeTaskService.java:440-443, 470-472, 1809-1831` 清共享行），或 API 显式 null/空串。`ExecutionModeService.java:114-116` 对 AUTO/AUTO_LIMITED 要求 `acknowledgedRisk=true`；该勾选框文案只在 legacy `PositionPage.tsx:807-816`；LIVE 开启确认框需勾选（`TradeEnableDialog.tsx:108-135`、`canConfirmRealEnable:133-143`），批量开启仅 `liveCount > 0`（`TradeBatchEnableDialog.tsx:30, 43-61, 69-70`），后端 live+AUTO 才校验 `RISK_ACK_REQUIRED`（`TradeTaskService.java:678-683`）。
  6. **`:243`（§4.2）`AUTO_REJECTED` 归因**：`AUTO_REJECTED` 仅来自 `dispatch` 的 `catch (RuntimeException)`（`SignalPlanPoller.java:1351-1356`）；交易未开启/已暂停走 `MANUAL` 影子 detail「交易未开启或已暂停，未自动执行」（`:1330-1335`）；信号过期 `SIGNAL_STALE` 仅日志跳过、不建计划/影子（`:263-269`）；早于交易生效时间 `SIGNAL_BEFORE_TASK_ENABLED` 跳过（`:279-285`）；诊断提示 `STALE_SIGNAL`（`TradeTaskDiagnosisService.java:405-420`）。
  7. **`:235`（§4.1）策略报错状态**：`db.py:15` `_ERROR_THRESHOLD=5`、`:550-577` `bump_error` 置 `status='ERROR'`（不是自动暂停）；交易侧 `TradeTaskStatusResolver.java:85-92` 将策略 ERROR 推导为 `PAUSED` + `STRATEGY_ERROR`；`StrategyService.java:321-343` `resume` 接受 PAUSED/ERROR 并置 ACTIVE，`:355-367` `addVersion` 仅从 ERROR 且转译 OK 时置 ACTIVE，PAUSED 保存新版本不会自动恢复；需分别写清策略页恢复与保存新版本的效果。
  8. **`:148, :239, :243, :247, :268`（§2.7/§4.2/§4.4）PAPER 无「影子订单」页签**：`TradeDetail.tsx:85-93` 中 `shadow-orders` 标 `liveOnly: true`，`:283-286` `TABS.filter(tab => !tab.liveOnly || view?.accountMode === 'LIVE')`，PAPER 明细不显示该页签；PAPER 的拦截/影子记录看「运行日志」（`TradeTaskQueryService.java:711-745` 把 `AUTO_REJECTED`/`PLAN_REJECTED`/`MANUAL`/`POSITION_PERIOD` 合并为 WARN 行）与「运行诊断」最近拦截/最近一次执行链路（`TradeTaskDiagnosisService.java:426, 475-517`、`TradeDetail.tsx:646-671`）。
  9. **`:158-160, :271, :306` PAPER 手续费**：PAPER 成交手续费恒 0 写入 `fills`（`db.py:1236-1239` 保证金路径、`:1059-1062` legacy 路径），现金不受手续费影响（`matching.py:182-313` 仅现金±保证金±盈亏）；`Account.feeRate` 与默认 `0.0005`（`SizingInput.java:36-40`）仅用于计划估算（`PositionPlanService.java:1119-1124, 1191-1192`、`PositionSizer.java:68-82`）与资金桶统计估算（`StrategyAllocationService.java:317-335, 449-462`），不是从现金扣除。指南应区分「实际 PAPER 成交手续费=0」与「计划/统计估算用费率」。
  10. **`:133, :250` warmup 语义**：`warmup=250` 是内置 MACD `META.warmup`（`BuiltinIndicatorTemplates.java:172-179`、`indicator_compute.py:7, 158-161`），不是运行器硬门槛；策略运行器默认 `BARS_WINDOW=300` 根取到事件并本地截断（`engine.py:286, 295, 313`）；MACD 首点需 34 根（slow 26 + signal 9；下标 25+8=33），模板取最近两点需至少 35 根 K 线；建议 250 根是稳定性建议，不是「预热不足 250 根」才无点。
  11. **`:192`（§3.3）权限拒绝示例**：`BOTH_REDUCED`（多空半仓）是 allowed + `sizeMultiplier=0.5`（`permission_core.py:304-309`、`PermissionGate.java:46-72`），不是权限不满足/连平仓都不执行；应改写为 `VETO_LONG`/`VETO_SHORT`/`DIRECTION_VETOED`/`OBSERVE`/`sizeMultiplier<=0` 等。
  12. **`:182`（§3.2）AUTO 下不能忽略草稿避免开空**：AUTO/AUTO_LIMITED 在 `dispatch` 立即调用 `autoExecute`（`SignalPlanPoller.java:1341-1356`），只有被拒才留 DRAFT；MANUAL 才只停 DRAFT（`:1339-1340`）。应改为「要避免空仓死叉自动开空，需用 MANUAL；AUTO 下信号会立即尝试自动执行」。
  13. **交叉引用错误**：`:42`、`:174`「见 §五」应为 §4.1；`:161`「（§五）」应为 §4.2。
  14. **次要表述**：`:143` 信号表展示的是 `createdAt`（`TradeDetail.tsx:901`）而非 K 线时间；`:151/189/257` 手工计划流程应为 DRAFT 审批/拒绝，APPROVED 后再执行（执行前经 `/api/v1/risk/precheck` 取令牌，`PositionPage.tsx:496-532`、`PositionPlanService.java:232-275`）。
- **O-37-1（非阻断，报告行号端点偏移）**：实施报告 §三 R37-1 写 `sampleSource.ts:144-157` 实际 `:144-154`（差 3 行）；`MACD_CROSS_TEMPLATE` 写 `:36-76` 实际 `:36-76` 正确。行为与测试不受影响，已在评分中轻微扣分。
- **O-37-2（非阻断，观察）**：R37-1 表单下拉对 `dialect` 的判断用 `!= PINE_SCRIPT/PINE_LIKE/AISCRIPT`（`sampleSource.ts:148-150`），与既有 `sampleSourceForDialect` 的 default 分支一致；未来新增方言时需同步检查，不影响本轮。
- **O-37-3（非阻断，边界）**：F-100（空仓死叉 AUTO 自动开空）仍待用户裁决；指南需如实说明且不暗示已支持只做多（R37-3 修正时保留该边界）；AC-7 按用户指示暂缓；F-100 未裁决前不派工。

## 五、建议（不阻断）

- 第 38 轮只改操作指南，不改模板/测试/Java/Python 源码（模板与 runner 测试已 PASS，源 S_new 保持 `7d5e84f` 的代码内容）；修正后请用「代码事实 → 指南句子」对照表逐项自证 F-106.1–14。
- 指南中所有 UI 入口/文案以当前 `tradeBackend === 'ready'` 分支为准；legacy `/position` 编辑分支若要提及，须明确标注「仅旧后端降级时可用」，避免用户在当前界面找不到控件。
- 修改后重跑 web 全量（476/475/0/1）、`tsc -b`、runner 测试 5 项（文档不改代码，可不必重跑 Java/Python 全量，但须在报告说明仅文档改动与理由）；新增一次干净树日志，最终报告以 `iterations/038/implementation-report.md` 提交。
- F-102 关闭条件：R37-1/R37-2/R37-4 已保留 PASS 证据 + 第 38 轮 R38-1 指南修正通过 A 复核；完成后再做批次收尾说明（AC-1..AC-6 PASS、AC-7 UNVERIFIED、6/7；F-100 待用户裁决；AC-7 按用户指示暂缓）。

## 六、核验限制

- A 未自行重跑 Java 全量（1641）、Python 全量（1524）、PG 迁移/隔离栈 E2E；这些基于 B 在 S_new `7d5e84f` 干净 worktree 的原始日志（A 已核对 HEAD/porcelain/EXIT/计数/时间/SHA-256/扫描）及 A 亲自复跑的 web 专项/全量/tsc 与 runner 专项 5 项。
- A 未对 5 个 Python 用例逐个单独执行；已通过 A 复跑整套测试文件 5/5 验证通过。
- 未连接任何真实交易所/测试网、未使用或回显真实凭据/真实资金；AC-7 保持 UNVERIFIED；真实执行与保护开关默认关闭。
- 未派发审查子智能体：用户本次授权为主会话审查、子智能体实施（B），未另行要求审查子智能体；A 亲自完成评审。
- `state.yaml` 为旧版 2.3.0，结构校验器返回 legacy，字段变化由 A 人工复核（已做 YAML 解析校验与 diff 核对）。

## 七、并行审查分工与采纳

- **用户授权**：2026-12-24 用户要求「授权你，使用 navite_subagents 模式，主会话审查，开启子代理实施，直至所有任务完成」。本批次为 `pir_version: 2.3.0`（旧协议），协作方式为 `native_subagents`：主会话担任 A（独立评审），`implementer` 子智能体担任 B（实施、自验、提交推送）。本轮 A 按需不另行派发审查子智能体，亲自完成评审与复跑（与第 35/36 轮一致）。
- 无审查子智能体分工（本轮 0 个）；B 为角色交接（非 A 辅助任务），B 的台账在实施报告 §六（B-01..B-04，均已收口，`PIR-Inflight: []`）。

## 八、后台任务与子代理

| 编号 | 类型（审查子智能体／排查子代理／后台任务） | 目的及写入范围 | 启动时间 | 预计耗时 | 状态 | 结果核对与证据位置 |
|---|---|---|---|---|---|---|
| A-01 | 前台验证命令（A 亲自，非后台） | 复跑 web 专项 `strategyTemplates.test.ts`、全量 web、`tsc -b`；复跑 runner `test_macd_cross_template.py`；不改源码 | 2026-12-25 08:07 | 约 1 分钟 | 已完成 | `iterations/037/evidence/review-037-a-web-tests.txt`（5/5 + 476/475/0/1 + tsc RC=0）、`review-037-a-python-runner.txt`（5 passed in 7.44s，EXIT=0） |
| — | 审查子智能体 | 本轮未派发（A 亲自评审） | — | — | 无 | 见 §七 |

- B 的台账（实施报告 §六）：B-01 开发期定向、B-02 基线先失败、B-03 干净树前半、B-04 干净树后半；均已收口，`PIR-Inflight: []`。

## 九、下一步行动

- 结论 `CHANGES_REQUESTED`；F-102 保持开放（R37-1/R37-2 通过，R37-3 待修）；新增 **F-106（S2，操作指南 14 类事实错误）**；F-100 待用户裁决；AC-1..AC-6 PASS、AC-7 UNVERIFIED，整体 6/7。
- 派发第 38 轮（`iterations/038/repair-prompt.md`，`READY`）：R38-1 修正操作指南全部 F-106 事实错误（仅 `docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md`）；R38-2 轻量回归（web 全量/tsc/runner 专项）、干净树证据与实施报告；不触碰源码/测试/Java/Python/迁移/历史文档/未跟踪用户文件。
- `state.yaml` 置 `phase: ITERATING` / `status: CHANGES_REQUESTED`、`iteration: 38`、`workspace.current_revision: 7d5e84f82a76acb3fe506b9787ce12afba4f12a7`、`current_dirty_files: []`、`artifacts.repair_prompt: iterations/038/repair-prompt.md`、`implementation_report: null`、`review_report: iterations/037/review-report.md`，`history` 追加第 37 轮 `CHANGES_REQUESTED`（passed_criteria AC-1..AC-6、failed_criteria []、passed_round_items R37-1/R37-2/R37-4、failed_round_items R37-3、closed_findings []、open_findings F-100/F-102/F-106、executor_score 82）。
- F-100（交易方向约束）仍待用户裁决，未裁决前不派工；AC-7 按用户 2026-12-24 指示「本次先不做，等其他全部完成后再做」暂缓，保持 UNVERIFIED，不派工。
- 真实执行与保护开关默认关闭，不授权真实使用；AC-5、AC-6 通过不等于可上线。
- 第 38 轮指南修正通过后，F-102 关闭，计划内任务（除 F-100 待裁决与 AC-7 暂缓外）完成，由 A 做最终评审与批次收尾说明。
