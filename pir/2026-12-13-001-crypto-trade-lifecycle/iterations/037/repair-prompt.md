# PIR 2026-12-13-001 第 37 轮派工提示词（计划内交付：F-102 MACD 金叉/死叉策略模板、runner 级测试与操作指南）

Prompt status: READY
PIR-Iteration: 37
PIR-Required: ["R37-1", "R37-2", "R37-3", "R37-4"]
接收方：B（实施）
来源：A 第 36 轮独立评审报告 `iterations/036/review-report.md`（结论 **ROUND_ACCEPTED**，96/100；R36-1..R36-4 全部 PASS，F-98/F-99/F-103/F-104/F-105 关闭，AC-1..AC-6 PASS、AC-7 UNVERIFIED，整体 6/7）。本轮为计划内交付 **F-102**（第 34 轮补充评审 `iterations/034/review-supplement-001.md` §三 F-102 与 §六候选：没有 MACD 金叉/死叉策略模板、runner 无内置 MACD，处置为「模板 + runner 级测试 + 操作指南」），不涉及缺陷修复，不扩大到 F-100（交易方向约束，待用户裁决）、AC-7（用户 2026-12-24 指示暂缓）或真实交易。

## 一、任务与不可变约束

- 任务 `2026-12-13-001-crypto-trade-lifecycle`，批次 `pir/2026-12-13-001-crypto-trade-lifecycle/`，第 37 轮。分支 `features/261213-trend-smc-full-chain`。开工前 `git pull --ff-only` 取到 A 第 36 轮评审与第 37 轮派工提交；被审源码基线为第 36 轮送审提交 `S=0a06be92f4b429e84aea11d935c7e7ba413060d7` 的源码内容 `a3949e67e166f1a64d3da06ec7eab0b916f18a62`（当前 HEAD 为 `0a06be9`，其源码相对 `a3949e6` 无变化）。下文行号以 `0a06be9` 为准。
- 只允许在现有分支推进；允许路径以 `state.yaml` 为准：`apps/web/`、`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`。**禁止**改 `iterations/036/` 及更早文档/证据（含 `review-report.md`、`evidence/*`、`implementation-report.md`）、禁止改 `history`、禁止改 `plan.md` 已裁决结论。本轮预计无需数据库迁移（如确需，仅在 V73 之后追加 V74+，不得改已合入迁移）。
- **工作区现状（开工前核对，必须保持不触碰、不提交）**：未跟踪用户文件 `docs/issues/2026-12-24-pir-2026-12-13-001-regression-audit.md` 和 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt` 均不得修改、不得删除、不得纳入提交；A 第 36 轮评审新增的 `iterations/036/evidence/review-036-a-java-r36-tests.txt` 与第 37 轮派工文档属 A 评审材料，不触碰。开工前工作区应除上述未跟踪文件外干净；如有偏差先按规则报告。
- **不要触碰部署克隆** `/root/workspace/projects/trade-pulse-deploy`（用户现场）；本机主栈（8080/8091/5432 及其 worker）与旧隔离栈（18080/18091/55432）不要停、不要改。验证只用本地进程与本地容器（如需）；若启动隔离栈须自行换端口/库名/容器名并关闭外网定时任务。
- **禁止**使用或回显真实 Deepcoin 凭据，禁止真实下单、访问真实交易所/测试网、读取真实资金。**测试与回归期间必须零外网访问**；不得把未运行检查写成 PASS。
- **不改 REAL 渠道行为**（准入、保护单、执行模式、闸门顺序、每日上限、收敛）；D3「仅本交易」约束不放宽；不得降低标准或删除/弱化既有通过断言（既有 web 测试 471 项、Python 全量 1519 passed/14 skipped、Java 全量 1641 等基线不得回归；新增测试可增加计数）。
- **F-100 未裁决**：不新增按交易限定方向（只做多/只做空/双向）的能力，不改权限闸门与反向平仓先后关系；模板与操作指南须如实说明「空仓时死叉在 AUTO 下会自动开空」属 F-100 待裁决的既有行为，并给出当前可用规避（如 MANUAL 执行模式或忽略空仓死叉草稿），不得暗示已支持只做多。
- 本机资源约束：4 vCPU / 16GB，同一时刻最多运行 1 个重型命令（`mvn test` / `mvn verify` / 调用 Maven 的脚本 / `/opt/chrome-testing/chrome-wrapper.sh` / esbuild、vite、npm build、`tsc -b`）；不要用 `MAVEN_OPTS` 或 `-DargLine` 调高堆上限。
- 本轮**明确不做**：F-100 交易方向约束、AC-7 真实 Testnet/Demo（用户 2026-12-24 指示「AC-7 本次先不做，记录一下，等其他全部完成后再做」，保持 UNVERIFIED，不派工）、真实执行与保护开关、回测/收益指标、Web 大改版、非本轮范围的审计文件事项、既有 R35-4 脚本小项（除非本轮模板/指南需要引用，不得破坏其行为）。

## 二、接手条件与交付步骤

1. **先拉取再动手**：`git pull --ff-only` 取到 A 的评审/派工提交，记录前后 SHA；读 `state.yaml`、`iterations/036/review-report.md`（§九 与 §五建议）、`iterations/034/review-supplement-001.md`（F-102 与 §六）、`iterations/037/repair-prompt.md`。拉取失败/分叉按规则记 `BLOCKED`，不得绕过。
2. 开工前把 `state.yaml` 更新为 `phase: IMPLEMENTING` / `status: IMPLEMENTING` / `iteration: 37`，保留 `workspace.current_revision` 为 `a3949e67e166f1a64d3da06ec7eab0b916f18a62`（源码完成后再改），写本轮 `next_action`；只改 B 负责的进度字段，不动 A 的约束/历史/AC/plan。
3. 按 §三～§六实施与取证；§七为交接回复必须包含。
4. 全部完成后**先提交并推送本轮源码/测试/文档**，得到源码提交 SHA（S_new）；再在**该提交的独立干净 worktree**（`git status --porcelain` 为空）重跑 §六第 4 条要求的回归并保存原始日志（日志头含 HEAD/预期 S_new/工作树/运行前后 git status/完整命令/起止时间）；随后写 `iterations/037/implementation-report.md`（`COMPLETED` 或如实 `PARTIAL`/`BLOCKED`），更新 `state.yaml`：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 37`、`artifacts.repair_prompt: iterations/037/repair-prompt.md`、`artifacts.implementation_report: iterations/037/implementation-report.md`、`artifacts.review_report: iterations/036/review-report.md`、`workspace.current_revision`: S_new、`current_dirty_files` 如实（应为空）、`next_action` 指向 A 独立复核；**不要**自行往 `history` 加条目；提交并推送报告、证据、state。回复 A「执行完成，等待评审」（或如实 PARTIAL/BLOCKED），不要自动开始下一轮。

## 三、R37-1 策略模板与新建入口：MACD 金叉买/死叉卖模板（默认参数 12/26/9）

- **背景与现状**：
  - `apps/web/src/features/strategies/sampleSource.ts` 现有示例：`SAMPLE_ON_BAR_SOURCE`（双均线 10/30 交叉，`:2`）、`SAMPLE_PINE_SOURCE`（`:21`）、`SAMPLE_AISCRIPT_SOURCE`（`:28`）、`PLATFORM_TREND_TEMPLATE`（`:37`）与 `sampleSourceForDialect(dialect)`（`:83`）；没有任何示例使用 `ctx["indicator"]`，仓库内搜不到「金叉」/「死叉」策略示例。
  - 策略新建表单 `apps/web/src/features/strategies/pages/StrategiesPage.tsx`（`:109-116` `emptyCreateForm`、`:379-402` `startCreate`、`:773-868` 表单与方言下拉 `:808-828`）目前只按方言（PYTHON/PINE_SCRIPT/PINE_LIKE/AISCRIPT）切换示例源码，没有模板选择。
  - `ctx["indicator"]` 的机制：仅按名称查属主的 ACTIVE 自定义指标（`runtime/python/tradepulse_runtime/strategy_runner/engine.py:162-199`），未知名称抛 `IndicatorReferenceError`（`:26-37`，`:181`）。内置指标需在指标页复制为自定义指标后才可被策略引用；内置 MACD 模板默认参数 fast=12/slow=26/signal=9（`tradepulse-bootstrap/src/main/java/com/tradepulse/indicator/support/BuiltinIndicatorTemplates.java:166-170`），内置目录标签为 `MACD`（`BuiltinIndicatorCatalog.java:73`），复制默认名「MACD 副本」（`CustomIndicatorController.java:89` `suggestedName` = `key + " 副本"`；`IndicatorsPage.tsx:189` 复制表单预填 `${item.label} 副本`）。
- **要求**：
  1. 新增 **MACD 金叉/死叉策略模板**（PYTHON 方言、`on_bar(ctx)`）：默认使用内置 MACD 信号（**不向 `ctx["indicator"]` 传参**，走自定义指标默认 12/26/9），引用名称与默认复制名 `MACD 副本` 一致（如用户改名，注释与指南说明修改策略内引用的名称即可）。逻辑要求：
     - 取 `pts = ctx["indicator"]("MACD 副本")`；`pts` 不足 2 根返回 `None`（或 `{"side":"FLAT"}`，两者均不产生开平信号，按现有 runner 约定选择并测试）；
     - 用最后两根的 `values["dif"]` 与 `values["dea"]` 判断：`dif_prev <= dea_prev and dif > dea` → `{"side": "BUY", "strength": "...", "reason": "macd_golden_cross"}`；`dif_prev >= dea_prev and dif < dea` → `{"side": "SELL", "strength": "...", "reason": "macd_dead_cross"}`；否则返回空/无信号；
     - **只使用当时可知数据**（`ctx["indicator"]` 返回的序列与 `ctx["bar"]`，不得读未来 K 线）；不 `import`；信号只带 `side`/`strength`/`reason`（不强制 stop/target，让止损走既有 ATR 回退与 R35-1/R36-1 收敛逻辑；若加可选 stop/target 必须默认不改变既有行为并在报告说明）；
     - 模板内注释写明前提：先在指标页「基础指标」复制内置 `MACD` 为自定义指标并保持名称一致（默认「MACD 副本」）；说明金叉买/死叉卖与空仓死叉自动开空属 F-100 待裁决（当前可用 MANUAL 或忽略草稿）、信号在 K 线收盘后 300 秒新鲜度与每日上限 3 条等既有规则（简要即可，详见 R37-3 指南）。
  2. **新建入口可选择模板**：在策略新建表单（PYTHON 方言）提供模板选择（下拉或等价控件，如「默认（双均线交叉）」/「MACD 金叉/死叉」），选择后填入对应源码且仍可编辑；切换方言保持既有 `sampleSourceForDialect` 行为不回归（PINE/PINE_LIKE/AISCRIPT 示例不变）；所有新增文案走 i18n（`apps/web/src/shared/i18n.tsx`，中英双语键）；不破坏现有表单/提交与复制平台策略路径（`startCreate`）。
  3. 把模板选择/源码生成逻辑抽成可单测的纯函数（放 `sampleSource.ts` 或同目录模块，沿用 `apps/web/tests/*.test.ts` 的 `node --experimental-strip-types --test` 风格）：新增 web 测试覆盖：默认入口模板为既有双均线示例；选择 MACD 模板得到含 `ctx["indicator"]("MACD 副本")`、金叉 BUY/死叉 SELL 判断的源码；切换方言回 EXISTING 示例；模板源码不含 `import` 且可通过简单静态语法检查（若可行）。新增 web 测试与既有 471 项全部通过，`tsc -b` EXIT=0。
  4. 模板真源只保留一份：若放在 `apps/web/src/features/strategies/sampleSource.ts`，R37-2 的 runner 测试须直接加载该真源（见 §四），避免在 Python 里另抄一份产生漂移；若选择共享文本/文件方案，也须保证 web 与 runner 测试同源并有测试校验。
  5. 不要求把 MACD 内置进 runner `ctx`（F-102 候选为模板 + runner 级测试 + 操作指南）；如果选择增加内置回退，必须保持「自定义指标优先、未知名称清晰报错、按属主隔离」的既有语义与测试不回归，并在报告说明取舍。

## 四、R37-2 runner 级测试：模板在真实策略运行器与指标计算路径上正确

- **要求**：
  1. 在 `runtime/python/tests/` 新增测试（建议 `test_macd_cross_template.py` 或同类命名），**直接加载 R37-1 的模板源码真源**（不得在测试中复制一份可能漂移的模板文本；从 `sampleSource.ts` 提取 `MACD_CROSS_TEMPLATE` 常量或读取共享模板文件均可，需在测试内自检提取结果包含 `on_bar` 与 `ctx["indicator"]`）。
  2. 使用与策略运行器相同的指标计算/执行路径，加载一份 MACD 自定义指标源码（**默认参数 fast=12/slow=26/signal=9**，公式与内置模板一致；可在测试夹具中提供或复用现有实现方式），构造足够预热 K 线（≥ 250 根或按模板 warmup，使 DIF/DEA 稳定）与确定性价格序列制造至少 2 次金叉与 2 次死叉，断言：
     - 金叉发生时点返回 `BUY`（reason 含 `macd_golden_cross`），死叉发生时点返回 `SELL`（reason 含 `macd_dead_cross`），其余时点无信号；
     - 信号只在事件时点及之前的数据上计算（无未来泄漏：库/窗口含未来 bar 时指标与 `ctx["bar"]` 仍只到事件时点；可参照 `runtime/python/tests/test_strategy_runner_indicator_ctx.py` 的 lookahead 与 `_cutoff_fetch_bars` 做法）；
     - 指标名称不匹配时的失败路径清晰且隔离：策略引用不存在的指标名（例如改名后未同步）触发 `IndicatorReferenceError`，文案含指标名与「当前有效指标 N 个」，不会误产生信号，不影响其他策略（如 `test_strategy_runner_indicator_ctx.py` 风格）；
     - 默认参数与显式 `params`（如 `{"fast":12,"slow":26,"signal":9}` 或不传参）行为一致/符合预期（至少验证不传参即默认 12/26/9）；
     - 模板源码可通过 runner 的静态防护/语法加载（无 `import`、能被执行/编译）。
  3. 测试在未修改基线 `0a06be9` 上先失败（新模板/常量尚不存在，可为引用缺失/断言失败；如实记录失败类型，不冒充业务断言失败）；修复后通过；并保持 `runtime/python/tests/` 全量不回归（上一轮 1519 passed/14 skipped）。
  4. 如 R37-1 同步新增了策略信号计算（`strategy_signals.py`）相关覆盖，一并纳入；不修改 runner 既有行为与 REAL 相关代码。

## 五、R37-3「MACD 模拟盘操作指南」文档

- **要求**：新增 `docs/superpowers/specs/2026-12-25-macd-paper-trading-guide.md`（文件名可微调，但须在 `docs/superpowers/specs/` 下并在报告说明；仅追加，不改历史文档），面向用户从零完成「MACD 默认参数金叉买、死叉卖 → 模拟账户 → ETH 永续」的操作与原理说明，至少包含：
  1. 目标与适用范围：PAPER 模拟账户、`BINANCE:SWAP:ETH-USDT`（5m/15m 等周期）、默认 MACD(12,26,9)；不涉及真实下单/真实凭据/AC-7（保持 UNVERIFIED，用户 2026-12-24 指示暂缓）。
  2. 完整操作步骤（按界面/API 实际入口）：复制内置 MACD 为自定义指标并保持名称「MACD 副本」（或改名后同步策略引用）→ 新建策略选择 MACD 金叉/死叉模板（或粘贴模板源码）→ 创建模拟账户与 ETH 永续交易、选择策略与周期并开启（AUTO 或 MANUAL）→ 等待已收盘 K 线产生信号（300s 新鲜度）→ 在信号/计划/订单/成交/持仓/影子/日志查看；给出一致性核对方法（现金、保证金、持仓）。
  3. 行为解释：金叉 BUY、死叉 SELL；空仓死叉在 AUTO 下自动开空（F-100 待裁决，当前规避 MANUAL/忽略空仓死叉草稿）；持多遇死叉先平本交易多仓（D3 仅本交易）、反向开仓计划停 DRAFT 待人工确认、不自动开空；每日上限 B23 3 条只排除仍在 DRAFT 的 PAPER 反向等待确认草稿（离开 DRAFT/REAL 照常计入）；额度/单笔名义上限在 PAPER 计划阶段收敛（层级剩余、交易/执行模式行 `maxNotionalPerOrder` 取小、订阅 `maxNotional` 先折算再乘权限 `sizeMultiplier`）；默认 ATR 回退止损；冷却期与权限闸门在反向平仓之前。
  4. 常见问题与排查：策略 ERROR「策略引用的指标「…」不可用；当前有效指标 N 个」→ 检查指标是否已复制且状态 ACTIVE、名称与策略内引用一致；自动执行被拒/影子 `AUTO_REJECTED`、`DAILY_SIGNAL_LIMIT`、冷却、额度不足拒绝原因的可操作提示；切换 AUTO/MANUAL 的 `acknowledgedRisk` 等。
  5. 可复现验证入口：指向第 35 轮 R35-4 脚本 `scripts/e2e/macd_eth_paper_cross_check.py` 与证据 `iterations/035/evidence/e2e-final/`（说明其覆盖 6 组固定断言，属于第 35 轮证据，不作为第 37 轮新证据），以及 R37-1/R37-2 的模板与 runner 测试；不给真实凭据、不写真实下单步骤。
  6. 文档末尾注明：F-100（交易方向约束）仍待用户裁决；AC-7 按用户 2026-12-24 指示暂缓；真实执行与保护开关默认关闭，不授权真实使用。

## 六、R37-4 回归、干净树证据与报告

1. **先失败后通过基线**：R37-1/R37-2 新增测试在未修改基线 `0a06be9` 的独立 worktree 上运行并保存失败原始日志（模板/常量/函数不存在导致引用缺失或断言失败，如实分类，不得写成业务断言失败；日志头含 HEAD=`0a06be9` / 预期 S_new / 前后 porcelain / 完整命令 / 起止时间）。
2. **干净树回归（S_new 独立干净 worktree，串行执行）**：
   - web：`node --experimental-strip-types --test tests/*.test.ts`（上一轮基线 tests 471 / pass 470 / fail 0 / skipped 1，本轮应新增测试且全过）与 `./node_modules/.bin/tsc -b` EXIT=0；
   - Python：全量（上一轮 1519 passed / 14 skipped，本轮应新增测试且全过）；
   - Java：定向（`SignalPlanPoller*`、`PositionPlanService*`、`TradeTask*`、`ExecutionMode*` 等受影响类或全量）与 Java 全量（上一轮 1641/0/0/0），确认未回归（本轮预计不改 Java 生产代码则全量应保持 1641；如新增 Java 测试计数相应增加）；
   - 新 PG 迁移 V1..V73（73/73、66 表，若新增 V74 须通过并在报告说明）、R34 定向带 PG（21 passed）；
   - 是否重跑 R35-4 隔离栈 E2E：本轮预计不改 `scripts/e2e/macd_eth_paper_cross_check.py` 且模板/指南覆盖由 R37-1/R37-2 单测验证，原则上不要求重跑完整 E2E；若你改动了 E2E 脚本或需要验证模板实际可运行，则自行拉起隔离栈（换端口/库/容器，关闭外网定时任务，做连接采样 non-loopback=0）并保存证据；未重跑须在报告说明理由，不得把第 35 轮 E2E 证据冒充第 37 轮新证据。
   - 所有日志头含 HEAD=S_new、前后 porcelain `[]`、EXIT=0；重型命令串行。
3. **零外网**：测试与回归期间零外网访问；若启动隔离栈按既有方式做连接采样（non-loopback 必须为 0）；未启动则在报告如实说明。
4. **报告 `iterations/037/implementation-report.md`**：顶部 `PIR-Iteration: 37`、状态（COMPLETED/PARTIAL/BLOCKED）、执行者 B、派工提示词路径与来源（`iterations/036/review-report.md`）；Git 拉取前后 SHA、源码/报告提交 SHA、远端核对、工作区剩余改动；开工/结束时间（带时区）与有效工作分钟、预估 vs 实际偏差；修改文件（路径、SHA-256）；**R37-1..R37-4 的 PASS/FAIL、修改位置、关闭条件、测试与关键断言行**；先失败后通过证据；模板/指南与 F-102 关闭条件对应；未运行项与原因；限制/未验证项（真实 Testnet/Demo、真实凭据/网络、AC-7 仍 UNVERIFIED、整体 6/7）；后台任务与子代理台账（`COMPLETED` 时 `PIR-Inflight: []`）；「是否触及真实凭据 / 真实交易所或测试网 / 其它外网」逐项如实。**PIR-Checks** 逐条列 R37-1..R37-4 PASS/FAIL 及关键断言/命令；**PIR-Evidence** 逐项对应；不得用第 35/36 轮结果充数。
5. **时间预估（A 基线）**：约 **90 分钟（60–150 分钟）** 有效工作。依据：R37-1 模板源码 + 表单模板选择 + i18n + web 测试约 25–40；R37-2 runner 级测试（加载模板真源、MACD 指标夹具与 lookahead/失败路径）约 20–35；R37-3 操作指南约 10–20；R37-4 基线先失败、干净树全量回归与证据约 25–55。若开工复核需修正上界，写明依据；上界超过 A 上界 2 倍（300 分钟）先向用户说明并保存检查点。
6. 后台任务与子代理按 PIR 规则登记、对账，交接前全部回收/停止；等待评审时不得私自继续下一轮。
7. 清理：只提交本轮源码/测试/文档与批次报告/证据/state；不提交未跟踪用户文件 `docs/issues/2026-12-24-pir-2026-12-13-001-regression-audit.md` 与 `iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`；不使用 `git add -A`，暂存后核对 `git diff --cached --name-only`；回收你创建的隔离容器/进程/worktree。

## 七、交接回复必须包含

拉取前/后 SHA、源码与报告提交 SHA、远端核对；开工/结束时间与有效工作分钟；实际修改文件；每条 `R37-1..R37-4` 的 PASS/FAIL 与命令、原始日志路径、关键断言行；MACD 策略模板源码放置位置与真源说明、新建入口选择方式；runner 级测试的序列/断言行（金叉/死叉/无未来/名称不匹配）；操作指南路径与要点；先失败后通过的基线日志（如实分类）；干净树回归计数与证据；E2E 是否重跑及理由；未运行项与原因；已知限制/未验证项（F-100 待裁决、AC-7 仍 UNVERIFIED、真实 Testnet/Demo、真实凭据/网络、整体 6/7）；**是否触及真实凭据 / 真实交易所或测试网 / 其它外网三类分别如实回答**；工作区剩余改动（仅未跟踪用户文件）；只完成部分则 `PARTIAL`/`BLOCKED` 如实，不写 COMPLETED。
