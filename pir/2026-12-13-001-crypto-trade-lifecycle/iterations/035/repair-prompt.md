# PIR 2026-12-13-001 第 35 轮派工提示词（缺陷修复 + 目标场景回归）

Prompt status: READY
PIR-Iteration: 35
PIR-Required: ["R35-1", "R35-2", "R35-3", "R35-4"]
接收方：B（实施）
来源：A 第 34 轮评审补充报告 `iterations/034/review-supplement-001.md`（结论 **CHANGES_REQUESTED**；对照用户 2026-12-24 目标「MACD 默认参数金叉买、死叉卖 → 模拟账户 → ETH」的目标导向复核，证据在 `iterations/034/evidence/review-034s1-*`）。本文件是第 35 轮**缺陷修复**派工（R35-1、R35-2、R35-3）加一项**目标场景回归证据**（R35-4），不扩大到真实执行，不新增交易方向约束（F-100 待用户裁决），不做 MACD 策略模板（F-102 列为计划内下一轮候选）。

## 一、任务与不可变约束

- 任务 `2026-12-13-001-crypto-trade-lifecycle`，批次 `pir/2026-12-13-001-crypto-trade-lifecycle/`，第 35 轮。分支 `features/261213-trend-smc-full-chain`。开工前 `git pull --ff-only` 取到 A 的评审补充/第 35 轮派工提交；被审源码仍为第 34 轮送审提交 `S=93bf42ed2be58dd3b647d48d271a9f23724ae365`（已在远端历史中），直接在其上返修。下文行号以 `b9cdf31` 为准。
- 只允许在现有分支推进；允许路径以 `state.yaml` 为准：`apps/web/`、`tradepulse-bootstrap/`、`runtime/python/`、`scripts/e2e/`、`docs/superpowers/specs/`、`docs/superpowers/api/`。禁止改 A 的历史评审/实施报告（`iterations/034/` 及更早文档不可改，含 `review-supplement-001.md` 与 `evidence/review-034s1-*`）、禁止改 `history`、禁止改 `plan.md` 已裁决结论。本轮预计无需数据库变更；如确需，仅在 V72 之后追加 V73+，不得改已合入迁移。
- **工作区现状（开工前先核对）**：`apps/web/src/features/accounts/components/AccountCreateModal.tsx` 有一处未提交改动（+18/−1，2026-12-24 08:12 由上一会话留下，已登记在 `state.yaml` 的 `workspace.current_dirty_files`）。A 已评审其行为正确，归 R35-3 纳入本轮提交；不要回退，也不要重写成另一种实现。另有既有未跟踪文件 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence/r13-2-indicator-ref-attempt-4.txt`，不触碰不提交。
- **不要触碰部署克隆** `/root/workspace/projects/trade-pulse-deploy`（那里有一份相同的未提交弹窗改动和一个仍在运行的 Vite 开发服务器，属用户现场）；本机主栈（8080/8091/5432 及其 worker）与旧隔离栈（18080/18091/55432）也不要停、不要改。验证只用你自行拉起的隔离环境（见 §六第 2 条）。
- **禁止**使用或回显真实 Deepcoin 凭据，禁止真实下单、访问真实交易所/测试网、读取真实资金。**测试与回归期间必须零外网访问**；不得把未运行检查写成 PASS。
- D3「仅本交易」约束不放宽；REAL 渠道的准入（`RealExecutionAdmissionService`）、保护单、`ExecutionBucketGate` 锁序与账本 Decimal 口径不变；本轮**不改 REAL 渠道的任何行为**。不调用交易所写接口。
- 不得降低标准；既有通过断言不得删除/弱化。不得把 B 自述当 A 独立证据。
- 本机资源约束：4 vCPU / 16GB，同一时刻最多运行 1 个重型命令（`mvn test` / `mvn verify` / 调用 Maven 的脚本 / `/opt/chrome-testing/chrome-wrapper.sh` / esbuild、vite、npm build、`tsc -b`）；不要用 `MAVEN_OPTS` 或 `-DargLine` 调高堆上限。
- 本轮**明确不做**：交易方向约束（只做多/只做空，见补充报告 F-100「待用户裁决」）、权限闸门/冷却期与反向平仓的先后关系、真实 Testnet/Demo 的 AC-7、MACD 策略模板、Web 面板新功能。

## 二、接手条件与交付步骤

1. **先拉取再动手**：`git pull --ff-only` 取到 A 的派工提交，记录前后 SHA；读 `state.yaml`、本提示词、`iterations/034/review-supplement-001.md`（§三 F-98/F-99/F-101 与证据索引）、`iterations/034/evidence/review-034s1-*`。拉取失败/分叉按规则记 `BLOCKED`，不得绕过。
2. 开工前把 `state.yaml` 更新为 `phase: IMPLEMENTING` / `status: IMPLEMENTING` / `iteration: 35`，保留 `workspace.current_revision` 为 `93bf42ed2be58dd3b647d48d271a9f23724ae365`（源码完成后再改），写本轮 `next_action`；只改 B 负责的进度字段，不动 A 的约束/历史/AC/plan。
3. 按 §三～§六返修与取证；§七为交接回复必须包含。
4. 全部完成后**先提交并推送本轮源码/测试/文档**，得到源码提交 SHA（S_new）；再在**该提交的独立干净 worktree**（`git status --porcelain` 为空）重跑 §六第 4 条要求的回归并保存原始日志（日志头含 HEAD/预期 S_new/工作树/运行前后 git status/完整命令/起止时间）；随后写 `iterations/035/implementation-report.md`（`COMPLETED` 或如实 `PARTIAL`/`BLOCKED`），更新 `state.yaml`：`phase: READY_FOR_REVIEW`、`status: IMPLEMENTING`、`iteration: 35`、`artifacts.repair_prompt: iterations/035/repair-prompt.md`、`artifacts.implementation_report: iterations/035/implementation-report.md`、`artifacts.review_report: iterations/034/review-supplement-001.md`、`workspace.current_revision`: S_new、`current_dirty_files` 如实（弹窗改动提交后应为空）、`next_action` 指向 A 独立复核；**不要**自行往 `history` 加条目；提交并推送报告、证据、state。回复 A「执行完成，等待评审」（或如实 PARTIAL/BLOCKED），不要自动开始下一轮。

## 三、R35-1 F-98（S1，阻断）AUTO 信号计划被分仓层级额度整单拒绝 → 计划阶段按额度收敛

- **缺陷事实**（A 隔离栈实测，证据 `review-034s1-run1-*`）：HEAD jar、`BINANCE:SWAP:ETH-USDT` 5m、AUTO，自有/模拟/CRYPTO 与 CRYPTO/PAPER/BINANCE 两种账户各一个交易；MACD(12,26,9) 金叉死叉策略，信号只带 `side`/`strength`，止损走 ATR 回退。6 个信号全部生成计划，且计划内校验全部通过（`"allowed": true`：`RISK_TIER_MATCH 风险 1.0%/3.0%`、`MARGIN_CAP 37.23% ≤ 40%`、`RR_MIN`、`CASH_SUFFICIENT`、`LIQ_BUFFER`），但自动执行一律被拒：`executionNote="自动执行被拒：分仓额度 分仓硬顶拦截：LAYER_CAP_EXCEEDED（层级 SATELLITE 额度不足）"`，计划留 DRAFT，影子单 reason=`AUTO_REJECTED`，任务 RUNNING 且 `ordersCount=0`，现金不变。对比：同一策略只把信号改为自带 5% 止损/15% 止盈后正常 FILLED（`review-034s1-run2-*`）。另一条路径（`review-034s1-run3-*`）：交易设 `maxNotionalPerOrder=200`、策略仍为最小信号，计划按风险反推为 246.7 / 230.59 名义，执行阶段以「自动执行被拒：超出 AUTO_LIMITED 单笔名义上限 200」整单拒绝，同样零成交。对照组（`review-034s1-run4-*`）：同一最小信号策略、交易 `riskPct=0.3` 时计划风险预算 3.0、名义 72.0，金叉 `BUY/LONG/OPEN` 与死叉 `SELL/LONG/CLOSE` 均 FILLED——差的是计划阶段的数量收敛，不是成交或记账链路。隔离库里 17 张信号计划的 `computed` 全部 `converged=false`（`review-034s1-plans-computed.txt`）。
- **成因**：`SignalPlanPoller.buildPlanRequest`（`:911` 起）以交易分配金额为权益（实测 `equity=1000`）、按 `Period.riskPct`（SCALP 1%、INTRADAY 2%、SWING 3% 再与账户上限取小）定风险预算，默认杠杆 2（`SizingInput.java:58`）；`PositionSizer.compute`（`:26-60`）只对保证金占用上限收敛（`MARGIN_CAP`），分仓层级额度不参与定仓。层级额度在自动执行预检 `OrderRiskEvaluator` → `AllocationCalculator.checkOpen`（`:82-110`）才检查：卫星层额度 = 权益 × L × u_cap × 卫星比例，默认（中风险、2 倍、卫星 30%）为权益的 24%（实测 240）。于是 名义 = 权益 × 风险% ÷ 止损% 超过 240 时整单拒绝：5m/15m 需止损在 4.17%–8% 之间才通过（A 实测 ATR 回退止损 1.34%–1.79%；按主库真实 ATR 推算 5m/15m/1h/4h 的回退止损约 0.11% / 0.25% / 1.17% / 4.94%，必被拒；1d 约 11.2%，超过 `max_stop_pct` 8% 上限，以 `STOP_TOO_WIDE` 在建计划阶段被拒，属既有 B15 设计，本轮不改）；30m/1h/4h/1d 风险 2%，任何 ≤ 8% 的止损名义都 ≥ 25% 权益，**默认配置下不可能自动执行**（后四档与真实行情结论为按公式推算，A 未实跑）。
- **要求**：
  1. **PAPER 渠道**的信号自动计划不再因额度类原因整单拒绝：计划阶段即把数量收敛到本交易所在层级的剩余额度内（权益口径、层级已用名义口径必须与自动执行预检 `OrderRiskEvaluator` → `AllocationCalculator.checkOpen`（`:82-110`）一致），沿用 `PositionSizer` 的 8 位与 qtyStep 向下取整；只可缩小、不可放大；计划内 RISK/MARGIN/RR 等校验基于收敛后的数量。**实现路径建议（不强制）**：在 `buildPlanRequest` 里把层级剩余额度当作隐含「单笔最大名义」，走既有的「名义上限折算成风险比例、再与周期风险取小」路径（`resolveMaxNotional`，`SignalPlanPoller.java:710-727`，折算在 `:932-943`；该路径目前只读订阅执行配置的 `maxNotional`）。
  2. 收敛事实可追溯：计划 `computed`（或等价结构化字段）记录收敛前/后数量与名义及原因码（如 `converged=true, reason=LAYER_CAP`），`executionNote` 与 `trade_task_logs` 写一句可读说明（含层级、额度上限、收敛前名义、收敛后名义）。
  3. **交易级 `maxNotionalPerOrder` 同样纳入计划阶段收敛**。A 实测（`review-034s1-run3-*`）：交易设 `maxNotionalPerOrder=200`、策略为最小信号时，计划仍按风险反推为 246.7 / 230.59 名义，随后在执行阶段以「自动执行被拒：超出 AUTO_LIMITED 单笔名义上限 200」整单拒绝，零成交——交易级上限与层级额度一样只拒不收敛。要求把交易的 `maxNotionalPerOrder`、订阅执行配置的 `maxNotional`（既有 `resolveMaxNotional` 路径，`:710-727`，折算见 `:932-943`）与层级剩余额度一并作为计划阶段的有效单笔最大名义（三者取小）收敛 `planRisk`；`maxAutoOrdersPerDay` 的每日计数语义不变。
  4. 收敛后数量为 0、低于最小量/最小名义，或仍触发非额度类阻断检查时照旧拒绝，但拒绝原因必须可操作：写明额度上限与本单名义，并给出至少一条可行调整（降低交易 `riskPct`、策略携带更宽止损）。
  5. **REAL 渠道保持现状**：`execution_channel=REAL` 的交易不适用本收敛，仍整单拒绝并走既有准入；用一条回归测试钉住。
  6. **测试**（真实 PostgreSQL，沿用 Testcontainers；成交断言采用 `TradeTaskLegacyPlanOpeningApiTest` r12b2 调真实 Python 执行引擎的方式）：5m ATR 窄止损信号计划 → 数量收敛、订单 FILLED、持仓名义 ≤ 层级额度、现金/保证金一致、收敛记录存在；30m 档（INTRADAY，风险 2%）同样收敛并成交；交易设 `maxNotionalPerOrder=200` + 最小信号 → 计划名义 ≤ 200 且 FILLED；交易 `riskPct=0.3` + 最小信号的既有行为不回归（风险预算 3.0、名义 72.0、FILLED）；负向：额度不足以构成最小仓位 → 拒绝且原因含上限与建议；`maxAutoOrdersPerDay` 的每日上限不被放宽；REAL 渠道不变；**先失败后通过的基线证据**（新增用例在未修改基线上必须失败）。
  7. 同步更新 `docs/superpowers/specs/` 中对应的风控/分仓说明（仅追加本轮口径，不改历史结论）。

## 四、R35-2 F-99（S1，阻断）每日计划上限拦截本交易反向平仓；反向草稿占用额度

- **缺陷事实**（A 实测，证据 `review-034s1-run2-*`）：`SignalPlanPoller.handleSignal` 的闸门顺序是 权限（`:290-298`）→ 结构化拒单（`:303`）→ 冷却（`:308`）→ **每日上限（`:314`）** → REAL 准入 → 反向平仓（`:352-363`）→ 建计划（`:366`）。`dailySignalCapRejection`（`:436-454`）按订阅统计当日**全部**计划（≥3 即拒），包括反向信号留下的「等待人工确认开新仓」草稿（`:811-816`）。实测（自有/模拟/CRYPTO 账户，策略自带 5% 止损）：金叉开多（计划 1，FILLED）→ 死叉平多并留草稿（计划 2）→ 金叉开多（计划 3，FILLED 0.06535947 ETH）→ 第二个死叉信号被 `DAILY_SIGNAL_LIMIT: 3/3` 整体丢弃，**多头未平**，只留下 `PLAN_REJECTED` 影子与一条任务日志，交易仍显示 RUNNING；下一个金叉同样被拒，持仓继续滞留。
- **要求**：
  1. 本交易持有反向自有持仓（D3 作用域）时，**反向平仓先于每日上限执行**；上限只作用于其后的「开新仓」部分。被上限拒绝的开新仓部分仍记 `PLAN_REJECTED` 影子（原因 `DAILY_SIGNAL_LIMIT`），归因不变。
  2. 每日上限的计数只计自动开仓计划：排除因「反向信号已平旧仓、等待人工确认开新仓」而停在 DRAFT 的计划。用明确的结构化标记区分（新增字段或既有字段的明确取值），**不要用匹配 `executionNote` 文案的方式判断**；迁移仅可追加 V73+。
  3. 平仓失败（`REVERSAL_CLOSE_FAILED`）时的既有行为不变。权限闸门、冷却期与反向平仓的先后关系**本轮不改**。
  4. **测试**（`SignalPlanPollerTradeBoundaryTest` / `SignalPlanPollerTest` 风格，真实 PG）：当日已有 3 条计划且本交易持多 → SELL 信号 → 平仓单创建并成交、无新仓、开新仓部分影子 reason 为 `DAILY_SIGNAL_LIMIT`；反向草稿不计入计数（3 条反向草稿后第 4 个开仓信号仍可执行）；MANUAL 与 AUTO 两种执行模式；同账户同标的其他交易持仓不被平（D3 回归）；REAL 渠道回归不变；**先失败后通过的基线证据**。
  5. 更新 `docs/superpowers/specs/` 的 B23 每日上限说明（仅追加口径）。

## 五、R35-3 F-101（S2）自有账户新建向导死路：纳入版本控制并补回归测试

- **缺陷事实**：`b9cdf31` 的 `apps/web/src/features/accounts/components/AccountCreateModal.tsx` 第 2 步在 `category === 'OWN'` 时只渲染不可点的「模拟」卡片（`:276-285`），底部只有「取消」（`:597-603`），无法进入第 3 步——自有账户在界面上建不出来（批次基线 `be19862` 即存在，非本批次引入）。工作区未提交改动补了第 2 步「上一步」与自有账户「下一步」（→ `pickMode('PAPER')` → 第 3 步），第 3 步「上一步」统一回第 2 步；i18n 键 `accounts_create_next` / `accounts_create_back` 已存在（`apps/web/src/shared/i18n.tsx:1285-1286`）。
- **要求**：
  1. 核对工作区改动与上述描述一致后纳入本轮源码提交（不重写）。
  2. 把步骤流转抽成可单测的纯函数（与 `apps/web/tests/accountFilters.test.ts` 同一风格：`node --experimental-strip-types --test`），覆盖：OWN 第 2 步可前进到第 3 步且模式为 PAPER；CRYPTO 第 2 步选 PAPER/LIVE 进入第 3 步；第 2 步「上一步」回第 1 步；第 3 步「上一步」回第 2 步。组件改为调用该纯函数。
  3. `apps/web` 的 `tsc -b` 通过，既有 web 测试全部通过。

## 六、R35-4（目标场景回归证据，AC-3/AC-4）MACD 金叉买/死叉卖 × ETH 永续 × 模拟账户端到端脚本

- **要求**：
  1. 新增 `scripts/e2e/macd_eth_paper_cross_check.py`（可参照 A 的四轮驱动 `review-034s1-run1-driver.py` / `review-034s1-run2-driver.py` / `review-034s1-run3-driver.py` / `review-034s1-run4-driver.py` 与既有 `paper_lifecycle_check.py` 的 HTTP/HMAC 助手）：全部走正式 API（注册 → 两类模拟账户 → 用 `GET /api/v1/custom-indicators/builtins/MACD/template` 复制内置 MACD 为自定义指标（名称取 `suggestedName`）→ 创建 MACD 金叉买/死叉卖 PYTHON 策略（不向 `ctx["indicator"]` 传参，使用默认 12/26/9）→ 在 `BINANCE:SWAP:ETH-USDT` 5m 建交易并开启 → 签名投递构造 K 线），**不读写数据库、不代填信号**。脚本须参数化策略（最小信号 / 显式止损）与交易参数（`riskPct`、`maxNotionalPerOrder`），并固定断言：
     - 金叉 K 线 → BUY 信号 → 计划 → FILLED 订单 → 本交易多头持仓；
     - 持多时的死叉 K 线 → SELL 信号 → 本交易多头被平（FILLED 平仓单），且不自动开空（反向开仓计划停 DRAFT 待人工确认）；
     - R35-1 生效：最小信号（ATR 回退止损）在默认账户配置下不再被分仓层级额度整单拒绝；交易设 `maxNotionalPerOrder` 时计划收敛到上限内并 FILLED；
     - R35-2 生效：同一 UTC 日内第 4 个及之后的反向信号仍能平掉本交易持仓，开新仓部分记 `DAILY_SIGNAL_LIMIT` 影子。
  2. 在 S_new 的干净 worktree + 你自行拉起的隔离栈上跑通（拉起方式：`scripts/e2e/paper_lifecycle_env.sh`，用环境变量换端口/库名/容器名/`E2E_RUN_DIR`/`E2E_JAR`，不得复用 55433/55432/18098/18080/18099/18091；并设置 `TRADEPULSE_MARKETDATA_TRADING_FILTER_REFRESH_ENABLED=false`、`TRADEPULSE_MARKETDATA_TRADING_FILTER_REFRESH_CRON=-`、`TRADEPULSE_CN_POST_MARKET_CRON=-` 关闭会访问外网的定时任务），保存原始输出；结束后 `down` 回收你创建的容器与进程。
  3. **零外网证据**：运行期间对隔离栈各进程做连接采样（可参照 `review-034s1-conn-sampler.py` 的做法），报告 loopback / non-loopback 连接计数，non-loopback 必须为 0。
  4. 干净树回归：Java 定向（`SignalPlanPoller*`、`PositionPlanService*`、`TradeTask*`、`OrderRiskEvaluator*`、新增类）与 Java 全量；Python 单元 + 全量（上一轮基线：全量 1519 passed / 14 skipped）；web 测试与 `tsc -b`；第 34 轮定向测试（21 passed）不回归。串行执行重型命令。
  5. 报告 `iterations/035/implementation-report.md`：顶部 `PIR-Iteration: 35`、状态（COMPLETED/PARTIAL/BLOCKED）、执行者 B、派工提示词路径与来源；Git 拉取前后 SHA、源码/报告提交 SHA、远端核对、工作区剩余改动；开工/结束时间（带时区）与有效工作分钟、预估 vs 实际偏差；修改文件；**R35-1..R35-4 的 PASS/FAIL、修改位置、关闭条件、测试与关键断言行**；先失败后通过证据；未运行项与原因；限制/未验证项（真实 Testnet/Demo、真实凭据/网络、AC-7 仍 UNVERIFIED）；后台任务与子代理台账（`COMPLETED` 时 `PIR-Inflight: []`）；「是否触及真实凭据 / 真实交易所或测试网 / 其它外网」逐项如实。**PIR-Checks** 逐条列 R35-1..R35-4 PASS/FAIL 及关键断言/命令；**PIR-Evidence** 逐项对应；不得用第 34 轮结果充数。
  6. 时间预估（A 基线）：约 **240 分钟（170–330 分钟）** 有效工作。依据：R35-1 定仓收敛 + 真实 PG/执行引擎测试约 60–90；R35-2 闸门顺序 + 计数口径 + 测试约 50–80；R35-3 约 20–30；R35-4 脚本整理 + 实时 K 线跑（受「信号须在 K 线收盘后 300 秒内」约束，单次约 30–40 分钟）+ 干净树回归与证据约 70–110。若开工复核需修正上界，写明依据；上界超过 A 上界 2 倍（660 分钟）先向用户说明并保存检查点。
  7. 后台任务与子代理按 PIR 规则登记、对账，交接前全部回收/停止；等待评审时不得私自继续下一轮。

## 七、交接回复必须包含

拉取前/后 SHA、源码与报告提交 SHA、开工/结束时间与有效工作分钟；实际修改文件；每条 `R35-1..R35-4` 的 PASS/FAIL 与命令、原始日志路径、关键断言行；F-98/F-99/F-101 的修正与测试（含先失败后通过基线）；端到端脚本的逐 K 线结果（信号/计划/订单/成交/持仓）与零外网采样；未运行项与原因；已知限制/未验证项（真实 Testnet/Demo、真实凭据/网络、AC-7 仍 UNVERIFIED）；**是否触及真实凭据 / 真实交易所或测试网 / 其它外网三类分别如实回答**；工作区剩余改动（弹窗改动提交后应为空）。只完成部分则 `PARTIAL`/`BLOCKED` 如实，不写 COMPLETED。
