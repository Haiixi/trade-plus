# 实施报告

## 状态
COMPLETED
PIR-Iteration: 38
PIR-Checks: {"R38-1":"PASS","R38-2":"PASS"}
PIR-Inflight: []
PIR-Evidence: {"R38-1":"evidence/r38-f106-factcheck.txt","R38-2":"evidence/r38-final-summary.txt","R38-1-guide":"docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md"}

- 真实终态：COMPLETED（第 38 轮按 `iterations/038/repair-prompt.md` 完成 R38-1 操作指南 F-106 全部 14 项修正与 R38-2 轻量回归/干净树证据/报告；`READY_FOR_REVIEW / IMPLEMENTING`，等待 A 独立复核；不是 A 已验收，不是可上线）。
- 任务：`2026-12-13-001-crypto-trade-lifecycle`，第 38 轮（仅修正 `docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md`，不改源码/测试/Java/Python/迁移/历史文档）。
- 执行者：B（实施者）；本报告由 B 撰写，文档修正、干净树轻量回归与证据均已自验。
- 派工提示词：`iterations/038/repair-prompt.md`（`Prompt status: READY`，`PIR-Iteration: 38`，`PIR-Required: ["R38-1","R38-2"]`）。
- 来源评审：`iterations/037/review-report.md`（`CHANGES_REQUESTED`，82/100；R37-1/R37-2/R37-4 PASS，R37-3 FAIL 新增 F-106（S2，操作指南 14 类事实错误）；F-102 保持开放）。
- 送审源码（本轮唯一文档改动提交，**S_new**）：`1a2aba7d3fba6e8255899d289f795911d42a32d5`（见 §一）。
- 报告/证据/state 提交：`d3b7dad8436f4f449b2b1c89c21c33e3d6d98585`（R1；随后 R2 仅补记 R1 SHA 并更新 state 对应字段，以 R2 为准）。
- **本轮不解锁真实交易**：AC-7 保持 `UNVERIFIED`；真实执行开关与保护开关默认关闭，不授权真实使用；F-100（交易方向约束）仍待用户裁决，指南如实保留边界且不暗示已支持只做多。本轮测试与回归零真实凭据、零真实交易所/测试网、零其它外网。

## 一、送审范围、Git 与时间

### 1.1 Git 与工作区

- 仓库：`/root/workspace/projects/trade-pulse`；分支 `features/261213-trend-smc-full-chain`；远端 `origin`。
- 开工前拉取（2026-12-25T09:10:32+08:00）：`git pull --ff-only` 返回 `Already up to date.`；拉取前/后 HEAD 均为 `8d263fd905ab57458724c4f98f23f6e9d053bb8e`（A 第 37 轮评审 + 第 38 轮派工提交，2026-12-25 09:09:41 +0800），与 `git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 一致。被修指南基线内容对应第 37 轮送审源码 `7d5e84f82a76acb3fe506b9787ce12afba4f12a7`（A 第 37 轮评审/第 38 轮派工未改源码内容）。
- 本轮提交并推送唯一文档改动提交 **S_new**：
  - `1a2aba7d3fba6e8255899d289f795911d42a32d5`（2026-12-25T09:16:40+08:00）`docs(r38): correct MACD paper trading guide to match current UI and backend (PIR 2026-12-13-001)` — **1 file changed, 48 insertions(+), 46 deletions(-)**，仅 `docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md`，位于 `allowed_paths`（`docs/superpowers/specs/`）内；不含 `pir/`、不含 `history`、不含 `plan.md`、不改 `apps/web/`、`runtime/python/`、`tradepulse-bootstrap/`、`scripts/e2e/`、任何迁移或其他文档。
  - 推送核对：`git push origin features/261213-trend-smc-full-chain` 成功（`8d263fd..1a2aba7`）；`git ls-remote origin refs/heads/features/261213-trend-smc-full-chain` 返回 `1a2aba7d3fba6e8255899d289f795911d42a32d5`，与本地 HEAD 一致。
- 干净树证据：`/tmp/r38-clean` 为 S_new 的独立 detached worktree（`git rev-parse HEAD` = `1a2aba7d...`，父 `8d263fd9...`；`git status --porcelain` 每份日志运行前后均为 `[]`；仅在 gitignore 范围内准备 `apps/web/node_modules` 软链与 `runtime/python/.venv` 目录内 venv 条目软链，不改变任何跟踪文件）；证据见 `evidence/r38-final-*`。运行结束后临时 worktree 已回收（见 §六）。
- 未触碰：`iterations/037/` 及更早文档/证据（A 的 `review-report.md`、`review-037-a-*.txt` 与 `iterations/038/repair-prompt.md` 均未改）、`history`、`plan.md`、`apps/web/`、`runtime/python/`、`tradepulse-bootstrap/`、`scripts/e2e/`、任何迁移、未跟踪用户文件 `docs/issues/2026-12-24-pir-2026-12-13-001-regression-audit.md` 与 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`（保持未跟踪未提交）、主栈（8080/8091/5432 及 worker）、旧隔离栈（18080/18091/55432）、部署克隆 `/root/workspace/projects/trade-pulse-deploy`。
- 暂存核对：S_new 提交仅暂存指南路径（`git diff --cached --name-only` 为单个指南文件）；报告/证据/state 提交仅暂存 `iterations/038/` 与 `state.yaml`；未使用 `git add -A`。

### 1.2 时间与预估

- A 派工预估：约 **45 分钟（30–75 分钟）** 有效工作。
- B 开工：**2026-12-25T09:10:00+08:00**（拉取于 09:10:32；`state.yaml` 更新为 `phase: IMPLEMENTING` / `status: IMPLEMENTING` / `iteration: 38`，`workspace.current_revision` 保留 `7d5e84f82a76acb3fe506b9787ce12afba4f12a7` 至 S_new 完成）；B 确认 A 区间约 45 分钟（30–75 分钟）。
- 主要节点（+08:00）：
  - 09:10–09:16 核对 `state.yaml`、`iterations/037/review-report.md` §四 F-106、`iterations/038/repair-prompt.md` 与指南；逐项对照源码/界面核实 F-106.1–14 代码依据；修正指南。
  - 09:16:40 提交并推送指南修正 **S_new `1a2aba7`**。
  - 09:17:22 建立 S_new 干净 worktree `/tmp/r38-clean` 并记录证明；09:17:28–09:17:30 web 全量测试；09:17:36–09:17:51 `tsc -b`；09:18:04–09:18:12 runner 专项 pytest。
  - 09:19:16 回收 `/tmp/r38-clean`；09:19–09:21 归档 F-106 对照表/摘要、撰写报告、更新 state 与提交。
- 结束：**2026-12-25T09:22:00+08:00**（本报告落盘时间；随后 R1 提交、R2 补记 R1 SHA）。
- 有效工作：**约 12 分钟**（09:10 → 09:22，含读码核对、指南 14 项修正、干净树轻量回归、证据与报告）。
- 预估 vs 实际：实际约 12 分钟，低于 A 的 30–75 分钟区间下界；主因本轮仅改 1 个文档、未改代码，回归仅需 web 全量/`tsc -b`/runner 专项且均在干净树快速通过（总计约 1 分钟）；无需超时预警。

## 二、是否触及真实凭据 / 真实交易所 / 其它外网（逐项如实）

1. **真实凭据：否。** 未使用、读取或回显任何真实 Deepcoin 凭据或用户凭据；本轮仅文档修正与本地测试，无任何真实或测试凭据注入。
2. **真实交易所或测试网：否。** 未向 Deepcoin 或任何交易所真实/测试网端点发起请求；未发送任何真实下单/撤单/触发单/设置杠杆/保证金/持仓模式/划转请求；未读取真实资金。未启动隔离栈，未做任何真实交易所连通。
3. **其它外网：测试与回归期间零外网访问。**
   - 干净树仅运行本地 node 测试（`node --experimental-strip-types --test`）、本地 `tsc -b` 与本地 venv pytest（`tests/test_macd_cross_template.py`，无 PG 依赖、无外网依赖）；证据日志中无任何 `http(s)://` URL 命中，无凭据字样。
   - 本轮未启动隔离栈（文档改动，不需要 E2E）；未创建容器。
   - 为交付要求执行了 `git pull`、`git push`、`git ls-remote`（Gitee 远端，交付操作，不属于测试/回归进程，不涉及真实 Deepcoin 凭据）。

## 三、R38-1 操作指南 F-106 修正与 14 项对照（PASS）

- 修改文件：`docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md`（修改后 309 行，原 306 行；SHA-256 见 §五）。
- 核实方式：B 逐条阅读界面与后端/运行时代码，按 F-106.1–14 修正；修改后对全文 grep 残留错误措辞（如「影子订单」仅保留“仅 LIVE 可见/PAPER 不显示”等解释句、`§五` 指向错误的引用已清除、`账户 > 策略 > 标的` 旧顺序已清除、`预热不足 250` 已清除、`多空半仓` 不再列为拒绝、`DRAFT` 三动作一步执行已清除）；保留已核正确部分（模板前提/复制名「MACD 副本」/默认 12/26/9、金叉 BUY/死叉 SELL、`reversal_pending_confirmation` 仅 PAPER+仅 DRAFT 排除且离开 DRAFT 清除、PAPER 闸门顺序、额度收敛顺序与默认 ATR 回退、F-100 待裁决边界、AC-7 暂缓且 UNVERIFIED、真实执行与保护开关默认关闭、§五验证入口与第 35 轮 E2E 证据声明）。
- 对照表（修改后指南行号 ↔ 代码依据文件:行号 ↔ 新表述摘录；另存 `evidence/r38-f106-factcheck.txt`）：

| F-106 | 指南修改后行号 | 代码依据（文件:行号） | 新表述摘录 |
|---|---|---|---|
| 1 PAPER 开启无确认框/风险声明；422 失败列表 | `:120-121`（另 `:127, :266`） | `apps/web/src/features/trades/pages/TradesPage.tsx:342-344,356-370,1013-1024`；`apps/web/src/features/trades/components/TradeEnableDialog.tsx:108-135,143-217`；`tradepulse-bootstrap/src/main/java/com/tradepulse/trade/service/TradeTaskService.java:678-683` | 「PAPER 账户会直接调用启用，不弹确认框、不要求勾选风险声明……只有实盘（LIVE）账户点「开启」才会弹出确认框……后端仅对 `live && AUTO && !acknowledgedRisk` 返回 `RISK_ACK_REQUIRED`」；失败列表逐条列出 `messageZh`/`hintZh` 与修复入口 |
| 2 `/position` 执行模式卡片只读；我的计划审批/拒绝/执行（precheck 令牌） | `:152`（另 `:260, :262, :263`） | `apps/web/src/features/position/pages/PositionPage.tsx:179-194,749-766,767-818,988-1132,496-532`；`apps/web/src/shared/i18n.tsx:2059-2062`；`apps/web/src/features/position/api.ts:129-133` | 「当前后端就绪时该页的「自动执行方式」卡片是只读展示……没有执行模式编辑控件或风险声明勾选框；可编辑控件仅在旧后端降级（legacy）分支出现」；「`DRAFT` 可「审批」或「拒绝」……审批后状态变为 `APPROVED`，再点「执行」（前端先调用 `POST /api/v1/risk/precheck` 取得 `orderToken`，再调用 `POST /api/v1/position-plans/{publicId}/execute`）」 |
| 3 开启中 AUTO/MANUAL 可改并同步；锁定的是身份/通道/连接 | `:257-258` | `apps/web/src/features/trades/components/TradeCreateModal.tsx:115,408,693-704`；`TradeTaskService.java:279-285,333-357,426-428,470-472,1809-1831`；`apps/web/src/shared/i18n.tsx:1899-1902` | 「开启中可以修改：名称、备注、金额、`riskPct`、`maxNotionalPerOrder`、`maxAutoOrdersPerDay`、自动执行方式（AUTO/MANUAL）等；开启中需要先关闭再改：账户、策略、标的、周期、执行通道（影子/真实）与执行连接。编辑表单的锁定说明里的「执行方式」指执行通道，不是 AUTO/MANUAL」 |
| 4 执行模式解析 5 步顺序 | `:261`（另 `:211`） | `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/ExecutionModeService.java:39-63`；`tradepulse-bootstrap/src/main/java/com/tradepulse/position/domain/ExecutionMode.java:59-69` | 「解析顺序（`ExecutionModeService.resolve`，由高到低）：账户×策略×标的精确行 → 账户×策略（`instrumentId=null`）→ 账户×标的（`strategyId=null`）→ 账户默认（策略/标的均为 null）→ 未命中时新建默认行（`mode=MANUAL`、`maxAutoOrdersPerDay=3`）」 |
| 5 `maxNotionalPerOrder` 清空语义与风险声明入口 | `:262-264, :266`（另 `:121, :127`） | `ExecutionModeController.java:71-84`；`ExecutionModeService.java:96-134`；`PositionPage.tsx:411,807-816`；`position/api.ts:129-133`；`TradeCreateModal.tsx:426-429`；`TradeTaskService.java:440-443,470-472,774-785,1809-1831`；`TradeEnableDialog.tsx:108-135`；`executionFormat.ts:133-143`；`TradeBatchEnableDialog.tsx:30,43-61,69-70`；`TradeTaskService.java:678-683` | 「PUT 区分「请求体缺该 key / 未提供」（保持旧值）与「显式 `null` 或空串」（清空旧值）；legacy 分支清空字段发送 `undefined` 被 JSON.stringify 省略 → 保留旧值；真正清空路径是交易编辑留空保存发 `null` 或 API 显式 `null`/空串」；「PAPER 单笔开启不弹确认框；LIVE 确认框需勾选；批量开启仅 `liveCount > 0` 才勾选；API 切 AUTO/AUTO_LIMITED 必须 `acknowledgedRisk: true`」 |
| 6 `AUTO_REJECTED` 仅 `autoExecute` 异常；暂停/冻结/MANUAL 影子；信号过期跳过 | `:244, :249-251, :134`（另 `:115, :183`） | `tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/SignalPlanPoller.java:1351-1356,1330-1335,1320-1323,1339-1340,263-269,279-285`；`TradeTaskDiagnosisService.java:405-420` | 「`AUTO_REJECTED`：AUTO/AUTO_LIMITED 下已建计划并调用自动执行 `autoExecute` 时抛出异常」；暂停/关闭与账户冻结分别为 `MANUAL` 影子「交易未开启或已暂停，未自动执行」「账户已冻结，未自动执行」；日志 `SIGNAL_STALE` / `SIGNAL_BEFORE_TASK_ENABLED` 直接跳过不建计划/影子；诊断 `STALE_SIGNAL` |
| 7 连续 5 次报错策略置 `ERROR`（非暂停）；恢复/保存新版本语义 | `:236` | `runtime/python/tradepulse_runtime/strategy_runner/db.py:15,550-577`；`TradeTaskStatusResolver.java:85-92`；`StrategyService.java:321-343,355-367`；`apps/web/src/features/strategies/pages/StrategiesPage.tsx:953-956` | 「连续 5 次报错会把策略状态置为 `ERROR`（不是自动暂停）；交易侧把非 `ACTIVE` 推导为交易暂停（`ERROR`→「策略出错」，`PAUSED`→「策略已暂停」）；策略页「恢复」接受 `PAUSED`/`ERROR`；保存新版本仅 `ERROR`+转译 OK 自动 `ACTIVE`，`PAUSED` 保存新版本不会自动恢复」 |
| 8 PAPER 无「影子订单」页签；看运行日志+运行诊断 | `:148-150, :162, :240, :265, :270`（另 `:191, :212`） | `apps/web/src/features/trades/components/TradeDetail.tsx:91,283-286,646-671`；`TradeTaskQueryService.java:711-745`；`TradeTaskDiagnosisService.java:426,475-517` | 「PAPER 交易明细不显示「影子订单」页签（仅 LIVE 账户可见）；拦截/影子记录看「运行日志」（合并 `AUTO_REJECTED`/`PLAN_REJECTED`/`MANUAL`/`POSITION_PERIOD`）与「运行诊断」（最近拦截、最近一次执行链路）」 |
| 9 PAPER 成交手续费恒 0；费率仅用于计划/统计估算 | `:161, :273, :308` | `runtime/python/tradepulse_runtime/execution_engine/db.py:1059-1062,1236-1239`；`matching.py:182-313`；`SizingInput.java:36-40`；`PositionPlanService.java:1119-1124,1191-1192`；`PositionSizer.java:68-82`；`StrategyAllocationService.java:317-335,449-462` | 「PAPER 成交手续费写入恒为 0，现金不扣手续费、无滑点；账户费率/默认 `0.0005` 仅用于计划估算的 `computed.fees` 与资金桶统计估算，不等于实际现金扣除」 |
| 10 `warmup=250` 非硬门槛；MACD 首点 34 根、模板需 35 根 | `:133, :252` | `BuiltinIndicatorTemplates.java:172-179,209-219`；`indicator_compute.py:7,158-161`；`engine.py:286,295,313` | 「`META.warmup = 250` 只是指标/图表窗口稳定性建议，不是运行器硬门槛；运行器默认 `BARS_WINDOW=300` 取数并本地截断；MACD 首点需 34 根（slow26+signal9），模板取最近两点至少需 35 根已收盘 K 线」 |
| 11 `BOTH_REDUCED` 允许半仓乘数 0.5；拒绝类示例 | `:193`（`:210` 保留半仓 0.5 说明） | `runtime/python/tradepulse_runtime/analysis/permission_core.py:304-309`；`PermissionGate.java:46-72` | 「权限不满足（如 `VETO_LONG`/`VETO_SHORT`/`DIRECTION_VETOED`、`OBSERVE`、仓位乘数为 0/`MTF_PERMISSION` 等）……注意 `BOTH_REDUCED`（多空半仓）是允许状态（`sizeMultiplier = 0.5`），不属于拒绝」 |
| 12 AUTO 立即 `autoExecute`，不能靠忽略草稿避免开空；须用 MANUAL | `:183`（另 `:115, :305`） | `SignalPlanPoller.java:1341-1356,1339-1340` | 「AUTO/AUTO_LIMITED 下在 `dispatch` 阶段会立即尝试 `autoExecute`，只有被拒才保留 `DRAFT`……不能靠「在 AUTO 下忽略草稿」来避免自动开空；要避免必须用 MANUAL（或修改策略逻辑不在空仓发出死叉 `SELL`）」 |
| 13 交叉引用修正 | `:42, :175, :162`（另 `:150,:191,:211,:212` 指向 §4.2/§4.3） | 指南 §4.1 标题 `:223`、§4.2 标题 `:238`、§4.3 标题 `:254` | `:42`「见 §4.1」；`:175`「（§4.1）」；`:162`「（§4.2；PAPER 明细不显示「影子订单」页签）」 |
| 14 信号表展示 `createdAt`；手工计划 DRAFT 审批/拒绝→APPROVED 执行 | `:143, :152, :190, :259` | `apps/web/src/features/trades/components/TradeDetail.tsx:901`；`PositionPage.tsx:988-1132,496-532`；`PositionPlanService.java:232-275` | 「记录时间（`createdAt`……当前表格只显示 `createdAt`，不是 K 线时间）」；「`DRAFT` 可审批/拒绝→`APPROVED` 再执行（先 `/api/v1/risk/precheck` 取 `orderToken` 再 execute）」 |

- R38-1 判定：**PASS**。14 项全部与代码事实一致，无与 F-106 冲突的条目，无需 §八 裁决。

## 四、R38-2 干净树轻量回归与证据（PASS）

- 干净树：`/tmp/r38-clean`（detached `S_new=1a2aba7d3fba6e8255899d289f795911d42a32d5`，父 `8d263fd9...`，`is-ancestor yes`）；每份日志头含 HEAD=S_new、expected S_new、worktree、运行前后 porcelain `[]`、完整命令、起止时间与 EXIT；重型命令串行（web 全量 → tsc → pytest）。`evidence/r38-final-00-worktree.txt` 记录 node v22.23.2、Python 3.12.3、venv 从 worktree 导入 `tradepulse_runtime`、指南 SHA-256 与 ignored 依赖软链状态。
- 日志与结果：

| 日志 | 实际命令 | 结果 |
|---|---|---|
| `evidence/r38-final-00-worktree.txt` | `git rev-parse HEAD; git status --porcelain; git log -1; toolchain links`（09:17:22） | HEAD=`1a2aba7d...`、父=`8d263fd9...`、`is-ancestor` yes、porcelain before/after `[]`、EXIT=0 |
| `evidence/r38-final-web-tests.txt` | `cd /tmp/r38-clean/apps/web && node --experimental-strip-types --test tests/*.test.ts`（09:17:28–09:17:30） | **tests 476 / pass 475 / fail 0 / skipped 1；EXIT=0**（与第 37 轮基线一致，未改代码） |
| `evidence/r38-final-web-tsc.txt` | `cd /tmp/r38-clean/apps/web && ./node_modules/.bin/tsc -b`（09:17:36–09:17:51） | **EXIT=0**（无错误输出） |
| `evidence/r38-final-python-runner.txt` | `cd /tmp/r38-clean/runtime/python && .venv/bin/python -m pytest -q -rs -p no:cacheprovider tests/test_macd_cross_template.py`（09:18:04–09:18:12） | **5 passed in 7.55s；EXIT=0**（测试真实加载 worktree 内 `apps/web/src/features/strategies/sampleSource.ts` 真源） |
| `evidence/r38-final-cleanup-worktree.txt` | `git worktree remove --force /tmp/r38-clean` + `git worktree list` + 路径检查（09:19:16） | **remove EXIT=0；worktree list 仅主工作树；`/tmp/r38-clean` 不存在；r38 容器空** |
| `evidence/r38-final-summary.txt` | 汇总行 | **SUMMARY web_test=0 tsc=0 python_runner=0**（EXIT 全部 0） |
| `evidence/r38-f106-factcheck.txt` | F-106 14 项对照表（指南行号↔代码依据↔摘录） | 14/14 条目覆盖 |

- R38-2 判定：**PASS**。干净树日志头/尾、porcelain `[]`、EXIT=0、计数与第 37 轮一致；临时 worktree 已回收，无残留进程/容器。

## 五、修改文件与 SHA-256

| 文件（仓库根为基准） | 说明 | SHA-256 |
|---|---|---|
| `docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md` | R38-1 修正 F-106 全部 14 项事实错误（48 插入/46 删除，306→309 行） | `6f3675b8e915d0295a99763b1d9e294b412197b5654637889dbc741ba16988bd` |

- 批次报告/证据/state（随 R1 提交推送）：`iterations/038/implementation-report.md`、`iterations/038/evidence/r38-f106-factcheck.txt`、`iterations/038/evidence/r38-final-00-worktree.txt`、`r38-final-web-tests.txt`、`r38-final-web-tsc.txt`、`r38-final-python-runner.txt`、`r38-final-cleanup-worktree.txt`、`r38-final-summary.txt`、`state.yaml`（仅 B 负责字段）。
- 未触碰：`apps/web/`、`runtime/python/`、`tradepulse-bootstrap/`、`scripts/e2e/`、其他文档、`iterations/037/` 及更早文档/证据、`history`、`plan.md`、任何迁移；未跟踪用户文件保持未跟踪未提交；未使用 `git add -A`。

## 六、后台任务与子代理台账

| 编号 | 类型 | 目的及写入范围 | 启动时间 | 预计耗时 | 状态 | 结果核对与证据位置 |
|---|---|---|---|---|---|---|
| B-01 | 前台验证（无子代理、无后台任务） | S_new 干净 worktree `/tmp/r38-clean`：worktree 证明、web 全量、`tsc -b`、runner 专项、回收 | 09:17:22 | 约 2 分钟 | 已完成（均 exit 0，09:19:16 回收） | `evidence/r38-final-00-worktree.txt`、`r38-final-web-*.txt`、`r38-final-python-runner.txt`、`r38-final-cleanup-worktree.txt`、`r38-final-summary.txt` |

- 本轮未创建子智能体、未创建后台任务（全部为前台串行命令）；未创建或触碰容器；临时 worktree `/tmp/r38-clean` 已回收；`PIR-Inflight: []`。

## 七、未运行项、限制与未验证项

- **Java 定向/全量、Python 全量、PG 迁移、隔离栈 E2E 未重跑**：理由为本轮唯一改动是操作指南文档（`docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md`），S_new 相对 `7d5e84f` 的代码内容完全一致（无 `apps/web/`、`runtime/python/`、`tradepulse-bootstrap/`、`scripts/e2e/`、迁移改动）；按派工提示词 §四.2 仅要求 web 全量/`tsc -b`/runner 专项并已全部在 S_new 干净树实跑。第 37 轮 S_new `7d5e84f` 干净树全量证据（Java 1641/0/0/0、PG 73/73、Python 1524/14 skipped 等）保留有效，但**不冒充第 38 轮新证据**。
- **F-100（交易方向约束）仍待用户裁决**：本轮不新增方向约束能力，不改权限闸门/反向平仓顺序；指南如实说明空仓死叉在 AUTO/AUTO_LIMITED 下会立即尝试自动开空属既有待裁决行为，当前规避为 MANUAL（或改策略逻辑），不暗示已支持只做多。
- **AC-7 仍为 UNVERIFIED**：按用户 2026-12-24 指示「AC-7 本次先不做，记录一下，等其他全部完成后再做」，本轮及后续计划内轮次不派工 AC-7；真实 Testnet/Demo 外部前提（已确认环境、测试账户/资产、凭据注入方式与另行书面授权）仍全部未满足；批次 AC 维持 AC-1..AC-6 PASS、AC-7 UNVERIFIED，整体 **6/7**。
- **真实执行与保护开关默认关闭**：不授权真实使用；AC-5/AC-6 通过不等于可上线；本轮未改 REAL 渠道行为。
- **未验证 UI 实机点击**：本轮为文档事实修正，对照的是当前代码/界面分支（`tradeBackend==='ready'` 与 legacy 分支）而非浏览器实测；干净树 web 测试 476/475/0/1 通过，非浏览器 E2E。
- 所有本轮要求运行项已运行（R38-1 文档核对 + R38-2 web 全量/tsc/runner 专项/干净树证据/报告）；无其它未运行检查。

## 八、需主会话 A 复核/裁决事项

- 无与 F-106 冲突或超出派工范围的实现/设计取舍；请 A 重点复核：
  1. F-106.1–14 是否逐条修正且无与当前代码/界面不符的残留表述（对照表见 §三与 `evidence/r38-f106-factcheck.txt`）；
  2. S_new `1a2aba7d...` 是否仅改指南 1 个文件、未改源码/测试/历史文档/未跟踪用户文件；
  3. 干净树日志头/尾（HEAD=S_new、porcelain `[]`、EXIT=0）与计数（web 476/475/0/1、tsc EXIT=0、runner 5 passed）；
  4. F-102 关闭条件（R37-1/R37-2/R37-4 已 PASS + 本轮 R38-1 指南修正通过 A 复核）由 A 判定；F-100 待用户裁决、AC-7 暂缓且 UNVERIFIED、整体 6/7。
