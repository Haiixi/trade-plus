# AC-7 验收准备清单（真实 Testnet/Demo 环境）与离线演练

> 日期：2026-12-23（第 30 轮返修，PIR `2026-12-13-001-crypto-trade-lifecycle`；初稿 2026-12-22 第 28 轮）
> 状态：**AC-7 仍为 `UNVERIFIED`**。本清单只做准备与提前约定，**不代表已获授权执行真实下单**；在用户提供真实 Testnet/Demo 环境、测试账户与测试资产并**另行书面授权**前，不得在真实环境执行任何下单、撤单或触发单写请求。本文档与 `scripts/e2e/ac7_acceptance_check.py` 的离线检查**不替代真实 AC-7**。
> 关联文档：[持仓保护设计](./2026-12-22-position-protection-design.md) · [保护 API](../api/2026-12-22-position-protection-api.md) · [Deepcoin 真实执行设计](./2026-12-20-deepcoin-perpetual-real-execution-design.md)
> 约束：禁止使用真实主网资金或生产账户；凭据只通过环境变量/密钥引用注入，不入库、不入日志、不入仓库、不入证据、不回显；所有示例/模板均为占位假数据。

## 0. 必须首先明确的边界

1. **AC-7 当前是 `UNVERIFIED`**。仓库内没有已核实的 Deepcoin Testnet/Demo 入口；`Deepcoin` 连接在现有代码中要求 `network=MAINNET`（`ExchangeConnectionService` / 路由校验 `ROUTE_CONNECTION_NETWORK` / `VENUE_NETWORK_UNSUPPORTED`）。真实 AC-7 需要用户提供可用的 Testnet/Demo 访问方式（例如测试环境基址、测试账户），并明确该环境不是生产主网、资金为测试资产；若需要新增 Testnet 网络枚举或路由改造，属于范围变更，须另行授权设计，不在第 28/29/30 轮内完成。
2. **Python 真实写发送门槛与保护开关**：`real_execution.send_allowed()` 要求 `TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED` 为真，且基址为回环地址或额外显式设置 `TRADEPULSE_ALLOW_MAINNET=true`。保护扫描总开关 `TRADEPULSE_PROTECTION_SCAN_ARMED`（默认 false，关闭时整轮跳过、不访问数据库/交易所）必须**与** `real_execution.send_allowed()` 同时为真才会扫描：只开保护开关而主开关未武装时 `run_protection_scan` 返回 `skipped_not_armed=1`，同样不访问数据库/交易所，**不提供只观察模式**（保护挂单是真实订单，必须受真实执行主开关约束）。自动 `FULL_CLOSE` 另受 `TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED`（默认 false）控制。AC-7 真实验证保护链路时必须显式开启 `TRADEPULSE_PROTECTION_SCAN_ARMED=true` 且真实执行主开关武装（`TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED=true`）；若验证自动兜底需开启 `TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED=true`（默认关闭时重试耗尽转 `MANUAL_REVIEW/RETRY_EXHAUSTED_AUTO_FALLBACK_DISABLED` 并告警，只观察不自动兜底）。若用户提供的是非回环 Testnet/Demo 基址，当前代码需要同时设置 `TRADEPULSE_ALLOW_MAINNET=true` 才能发出写请求——该变量名称面向主网，必须在书面授权中逐字确认（含环境基址、账号、最大手数/名义、时间窗）。
3. **Deepcoin 触发单行为未验证**：触发单路径/字段/`clOrdId`/触发语义/成交关联均来自 CCXT 源码 `e6fea731` 推断；**触发单创建字段统一为「CCXT 字段 + clOrdId（真实交易所是否接受未验证）」**，真实环境可能拒绝 `clOrdId`、忽略或返回不同字段。AC-7 的职责之一就是把这些 `UNVERIFIED` 项变成真实证据；**在 AC-7 完成前不得声称真实触发单可用或可上线**。
4. **脚本定位**：`scripts/e2e/ac7_acceptance_check.py` 是纯标准库、无网络、无数据库连接的离线工具：
   - `--plan` 打印步骤/检查清单；
   - `--preflight` 只读检查环境变量**名称**是否设置、真实开关布尔状态（不打印任何值）、脚本不发起网络；`network.none` 来自脚本自身源码的静态 import 分析，`write_path.disarmed_by_design`/`write_path.send_allowed` 来自实际环境变量与 `application.yml` 默认值（`tradepulse.deepcoin.real-submit-armed`、`tradepulse.protection.*`、`tradepulse.exchange.allow-mainnet`、`tradepulse.ladder.allow-book-live`）；新增检查项 `config.allow_mainnet_valid`（`TRADEPULSE_ALLOW_MAINNET` 必须设置且为合法布尔）、`config.switch_values`（各布尔开关取值须为合法布尔拼写）、`config.application_yml.readable`（`application.yml` 不可读/异常时 fail-closed）、`protection.switch_requires_main_switch`（保护开关开启时必须 `real_execution.send_allowed()` 也为真，否则 FAIL 并提示 `skipped_not_armed=1`）以及外层 `preflight.fail_closed`（任何意外异常 fail-closed，只报异常类名，不打印路径/取值）；必需环境变量缺失时 preflight 失败（未配置机器上退出码 1 属预期）。
   - disarm 开关（R30 F-88/F-89）：除真实发送/保护开关外，预检还检查并计入 `write_path.disarmed_by_design`：`TRADEPULSE_LIVE_TRADING`、`TRADEPULSE_EXCHANGE_ALLOW_MAINNET`、`TRADEPULSE_LADDER_ALLOW_BOOK_LIVE`（以及 `application.yml` 的 `tradepulse.exchange.allow-mainnet` 默认值；`tradepulse.ladder.allow-book-live` 在 `application.yml` 未显式配置时按代码默认 `false` 处理）。合法取值：`TRADEPULSE_LIVE_TRADING` 与 `TRADEPULSE_ALLOW_MAINNET` 只认精确 `1/true/TRUE`（真）与 `0/false/FALSE`（假）；`TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED`、`TRADEPULSE_PROTECTION_SCAN_ARMED`、`TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED` 按大小写不敏感匹配 `1/true/yes/on` 与 `0/false/no/off`；`TRADEPULSE_EXCHANGE_ALLOW_MAINNET`、`TRADEPULSE_LADDER_ALLOW_BOOK_LIVE` 与 `application.yml` 开关按 Spring 宽松绑定大小写不敏感 `1/true/yes/on` 与 `0/false/no/off`。空/未设置为 unset（取默认，`TRADEPULSE_ALLOW_MAINNET` 除外——未设置即 `config.allow_mainnet_valid` FAIL），非法拼写记 `config.switch_values` FAIL 且不回显原值。
   - `--verify <evidence.json>` 离线核对导出证据的订单/成交/手续费/持仓/保护腿/停用检查一致性；
   - `--rehearsal` 用内置假数据生成临时样例并立即校验，再验证故意损坏样例被拒绝（不依赖 PG/网络）。
   `--rehearsal` 的假数据与 `scripts/e2e/ac7_acceptance_evidence_sample.json` 都不能作为真实 AC-7 证据；只有真实环境产生的脱敏证据通过 `--verify` 且经 A 独立评审，才可讨论变更 AC-7 状态。

## 1. 前置条件（用户提供与确认）

| # | 前置项 | 要求/确认点 | 记录方式 |
| --- | --- | --- | --- |
| 1 | 测试环境 | 用户提供可用的 Deepcoin Testnet/Demo 环境；说明基址、是否为回环/隔离替身或真实测试网；确认不是生产主网、不含真实资金；若需改代码支持 Testnet 网络，另行授权 | 书面确认（会话/邮件） |
| 2 | 测试账户与资产 | 测试账户具备合约交易权限；存入测试资产（如测试 USDT）；API Key 仅最小权限（读 + 交易，禁止提现/划转），绑定 IP；Passphrase；不使用真实生产账户 | 仅记录“测试账户”标识与 accountPublicId（脱敏） |
| 3 | 凭据注入 | API Key/Secret/Passphrase、JWT/AES/内部令牌等只经环境变量或密钥管理注入；不写入仓库、数据库明文字段、日志、脚本输出、证据 JSON；使用占位符或环境变量引用 | 环境变量名清单，不记录值 |
| 4 | 真实开关与路由 | Java：`TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED=true`、`TRADEPULSE_DEEPCOIN_BASE_URL=<测试环境>`、`TRADEPULSE_INTERNAL_TOKEN` 与 Python 一致；Python：同名武装变量、基址、`TRADEPULSE_INTERNAL_TOKEN`、`TRADEPULSE_RISK_API_BASE_URL`、`PG_DSN`，以及保护扫描总开关 `TRADEPULSE_PROTECTION_SCAN_ARMED=true`（须与 `real_execution.send_allowed()` 同时成立；自动兜底验证还需 `TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED` 按计划确认）；非回环基址需书面确认 `TRADEPULSE_ALLOW_MAINNET=true`；确认 disarm 开关 `TRADEPULSE_LIVE_TRADING=false`、`TRADEPULSE_EXCHANGE_ALLOW_MAINNET=false`、`TRADEPULSE_LADDER_ALLOW_BOOK_LIVE=false`（或未设置时按 `application.yml` 默认关闭）且各自取值拼写合法（合法真值 `1/true/TRUE` 或大小写不敏感 `1/true/yes/on`，合法假值 `0/false/FALSE` 或 `0/false/no/off`，详见 §0 第 4 条）；交易保存时 `executionChannel=REAL` 且连接为 DEEPCOIN/`ACTIVE` | 启动环境清单（仅变量名与布尔值） |
| 5 | 保护配置 | 确认 `tradepulse.protection.default-fallback-mode`（默认 `FULL_CLOSE`，演练可用 `ALERT_ONLY` 做隔离对比）、`tradepulse.protection.max-retries`（默认 3）；Python 保护变量默认值（`PROTECTION_SCAN_SEC=5`、`TRADEPULSE_PROTECTION_SCAN_ARMED=false`、`TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED=false`、`TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT=10`、`TRADEPULSE_PROTECTION_*` 等，见设计 §3.2），并按授权范围设置保护扫描/自动兜底开关；确认执行器（Java）与保护扫描（Python `main.py`）及真实提交器/对账均在运行；确认 `tradepulse.alerts.outbound-enabled`（生产默认 `true`，测试配置 `false`）口径（关闭时告警只入站内、不重试不外发） | 配置核对表 |
| 6 | 数据库与迁移 | 目标库已迁移到 `V71+V72`（`V71__position_protection.sql` 与 `V72__position_protection_retention.sql`，及此前全部迁移）；执行器角色（`create_runtime_executor_role.sql` 已包含）：`protection_events` 仅 `SELECT, INSERT`，`position_protections` 仅 `SELECT, UPDATE`（已 REVOKE INSERT），`protection_legs`/`protection_actions` 仅 `SELECT, INSERT, UPDATE`，四表无 `DELETE`，四序列有 `USAGE, SELECT`；单后端实例部署（既有约束） | 迁移版本查询结果（脱敏） |
| 7 | 风险告知 | 向用户说明：真实测试网/测试环境仍可能产生真实委托与测试资产变动；触发单协议未经真实环境验证，可能被拒/表现不符预期；需要自担测试资产风险；严格限制单笔数量/名义与时间窗；明确停止方法 | 用户确认记录 |
| 8 | 另行书面授权 | **必须**有用户书面授权：环境、账户、交易标的、最大张数/金额、允许时间段、执行人、是否允许 `TRADEPULSE_ALLOW_MAINNET=true`（如适用）、是否允许 AC-7 中触发保护并平仓；未授权前只允许 `--plan/--preflight/--verify/--rehearsal` 离线操作 | 授权原文粘贴至轮次记录（不含凭据） |
| 9 | 离线预检 | 在正确注入的目标环境运行 `python scripts/e2e/ac7_acceptance_check.py --preflight --expect-armed armed`，确认退出码 0（须真实主开关与保护开关同时满足 `send_allowed()`，`config.allow_mainnet_valid`、`config.switch_values`、`config.application_yml.readable`、`protection.switch_requires_main_switch`、`write_path.send_allowed` 全部 PASS）；在干净环境运行 `--preflight --expect-armed disarmed`，因必需环境变量缺失退出码 1 属预期（记录输出并确认不泄漏值；未设置 `TRADEPULSE_ALLOW_MAINNET` 或设置非法布尔值会额外触发 `config.allow_mainnet_valid`/`config.switch_values` FAIL，属预期，正式 disarm 环境须显式设为合法假值如 `false`）；运行 `--plan` 与 `--rehearsal` 自检 | 输出原文保存（脱敏） |
| 10 | 证据目录与脱敏规则 | 准备保存路径（PIR 对应轮次 `evidence/`）；只保存本清单 §4 允许字段；禁止凭据/签名/完整 DSN/真实账户隐私；先约定脱敏映射 | 目录与命名 |

## 2. 操作步骤（真实环境，仅在获得授权后执行）

每一步建议在证据 JSON/日志中记录时间（UTC）、请求/结果摘要与相关 publicId；不得记录凭据或完整 HTTP 头。

1. **建账户与连接**
   - 通过 Web 向导或 API 创建 `LIVE`、`CRYPTO` 测试账户（测试资产），记录 `accountPublicId`（脱敏）。
   - 绑定 Deepcoin 连接（测试环境基址），完成连接校验 `status=ACTIVE`；确认为测试网/Demo 环境且不是生产账户；核对账户授权与余额可读。
2. **指标 / 策略 / 交易**
   - 准备会给出方向与 `stop`/`target` 的指标/策略/信号（或按现有计划生成路径产生带 stop/target 的计划；手动计划需显式填写 `stop`/`target` 且方向满足 LONG: stop<entry<target / SHORT 相反）。
   - 创建交易：`executionChannel=REAL`，选择测试连接；标的 `BINANCE:SWAP:BTC-USDT`（或 `ETH-USDT`，须在映射表内），杠杆 1–10 且与交易所 `leverage-info(cross,merge)` 一致；执行模式 `AUTO` 或 `MANUAL`；金额/数量在授权上限内。
3. **enable 开启**
   - 调用开启（Web 或 API）；确认返回成功、任务进入 `RUNNING`、`realSubmitArmed=true`；若返回 `REAL_SUBMIT_DISARMED` 或其它准入失败，停止并记录（不得在未武装时继续）。
   - 若为 `AUTO`：确认自动执行/信号计划轮询已启用；若为 `MANUAL`：准备人工审批计划。
4. **信号 → 计划**
   - 等待已收盘 K 线产生信号；确认信号进入计划（`PositionPlan` 含 `input.side/entry/stop/target`，状态进入 `EXECUTED`），并生成真实开仓订单 + `order_submit_intents`（`clientOrderId` 符合 `^TP[A-Z0-9]{18}$`）。
   - 确认执行器真实提交器与对账在运行；等待交易所受理（`order_submit_intents.state` → `OPEN/PARTIAL/FILLED`）。
5. **成交核对（入场）**
   - 在测试交易所页面/API 核对入场委托：`ordId`、`clOrdId`、`instId`、`side`/`posSide`、`sz`、`ordType`、成交 `tradeId`、`fillSz`、`fillPx`、`fee`、`feeCcy`、状态。
   - 在本地核对：`orders`（`order_source=PLAN`，`position_effect=OPEN`，归属 `trade_task_id`）、`order_submit_intents`、`fills`（`venue=DEEPCOIN`、`venue_trade_id` 唯一）、`accounts.cash`、`positions`（数量/均价/保证金）、资金桶统计。
   - 确认成交数量与保护预期一致（完全成交或记录部分成交情况）。
6. **保护登记与两腿挂出**
   - 确认 Python 启动日志显示 `protection_scan_armed=true`、`real_execution_send_allowed=true`（以及按授权范围确认 `protection_auto_fallback_armed` 状态），并确认 `position_protections` 已由开仓同事务登记；等待保护执行器扫描后状态从 `PENDING` → `ATTACHING` → `ATTACHED`。
   - 确认 `protection_legs` 有 `STOP_LOSS`/`TAKE_PROFIT` 两腿（按计划非空价格；两条 `client_order_id` 符合 `TPP`+7+`S/T`+3 = 14 字符，同保护两腿不同后缀/代次），状态 `OPEN`；`trigger_price` 分别等于计划 stop/target，`contracts` 与当前持仓换算一致，`base_quantity = contracts × ctVal`。
   - 确认本地 `orders` 有两条 `order_source=PROTECTION`、`order_type=MARKET`、`position_effect=CLOSE`、`mode=LIVE`、`status=SUBMITTED`（永不为 `NEW`），且无对应 `order_submit_intents`。
   - 在交易所核对：触发挂单列表应出现两条对应 `ordId`（`side/posSide` 为平仓方向、`triggerPx`、`sz`、`clOrdId` 若交易所回显）；触发单创建请求与响应是否与 CCXT 推断一致（字段、`clOrdId` 是否被接受/回显、分页/历史字段）。
   - 通过 REST `GET /api/v1/trade-tasks/{taskPublicId}/protections` 核对只读视图字段（`status=ATTACHED`、legs 两条 OPEN、`allowedActions` 含 `FALLBACK_CLOSE`/`ACCEPT_ALERT_ONLY` 等、`requiresUnknownLegAcknowledgement=false`）。
7. **触发一腿并核对两腿互斥/平仓**
   - 在测试环境推动价格到止损或止盈触发条件（按 LONG：止损 `last <= stop`、止盈 `last >= target`；SHORT 相反；真实交易所触发语义以实际为准并记录）。
   - 观察：触发腿在交易所产生成交/进入历史；保护执行器识别触发 → 状态 `TRIGGERED` → 撤销另一腿（另一腿本地/交易所均 `CANCELLED`，`sibling_cancelled` 事件）并撤该触发腿自身残余委托（部分成交残余确认撤销时腿 `CANCELLED`、`error_code=RESIDUAL_CANCELLED`，事件 `leg_residual_cancelled`）→ 成交按 `tradeId` 入账 → 持仓归零且全部腿终态 → 保护 `CLOSED`（正常路径写 `closed`；仅当兜底单确有成交入账且持仓因此归零才写 `fallback_filled`）。
   - 核对交易所：触发单历史（`ordId`、`triggerTime` 非 0）、触发后的普通成交（同 `ordId` 的成交 `tradeId`/`fillSz`/`fillPx`/`fee`/`feeCcy`）；另一腿历史为撤销（`triggerTime=0` 或交易所实际状态）。
   - 核对本地：`protection_legs` 触发腿 `FILLED`（`filled_contracts=contracts`、`avg_fill_px`、`fee_total`、`realized_pnl`），另一腿 `CANCELLED`；`fills` 一条 `CLOSE` 成交（`venue_trade_id` 唯一、`contracts`、`quantity=contracts×ctVal`、`price`、`fee`、`realized_pnl`）；`positions` 该任务持仓归零；`accounts.cash` 与本地/交易所余额变化一致；`strategy_allocations` 统计按 `fills` 归因正确；`protection_actions`/`protection_events` 审计链完整。
   - 若交易所返回与构造不一致（例如拒绝 `clOrdId`、触发后查不到成交、字段缺失）：**判为 AC-7 失败/阻塞**，记录交易所原始错误与响应（脱敏），停止继续，不把失败写成通过。
8. **停用后无新提交**
   - 在保护 `CLOSED`、持仓归零后调用停用（`disable`，`closePositions=false` 或既有流程按授权选择）；记录 `disabledAt`（UTC）。
   - 等待/触发新信号或重复计划路径；确认停用后不再产生新的真实 `orders`（`order_source IN (PLAN, MANUAL)`）或 `order_submit_intents`，交易所无新委托提交（`newSubmissionsAfterDisable=0`）。已有保护腿若因停用（不并平仓）存在应继续有效（本演练若持仓已平则无活动腿）。
   - 若在持仓未平时停用（可选，仅在授权时）：确认保护腿保持 `OPEN`、不被 `disable` 清扫；之后用既有平仓/人工/兜底路径使持仓归零，确认覆盖式全平置位（`PositionProtectionCloseSupport.markProtectionCancelRequestedIfCovered`：本任务本标的同方向 eligible 在途平仓单未成交合计 ≥ 当前持仓合计时置位 `cancel_requested_at`；部分平仓不置位）、执行器撤腿等待且不静默裸仓告警，全部腿终态后保护收敛 `CLOSED`；若测试部分平仓，确认不置位闩锁而在下一轮扫描按剩余持仓 resize（撤旧腿、新代次重挂；期间交易所端触发单实际数量仅在重挂后改变）。
9. **导出证据与离线校验**
   - 按 §4/§5 生成脱敏 `ac7-evidence.json`（字段完整、无凭据）；可选保存交易所页面截图/回执文本（先脱敏）。
   - 运行 `python scripts/e2e/ac7_acceptance_check.py --verify ac7-evidence.json`，要求退出码 0 且全部检查 PASS；保存完整输出。
   - 将证据、命令输出、环境变量名称清单、授权记录提交给 A 独立评审；**AC-7 状态变更由 A 在独立评审后决定**。

## 3. 交易所侧核对项与本地对照表

| 核对项 | 交易所侧（页面/API 原始事实） | 本地位置/字段 | 核对要点 |
| --- | --- | --- | --- |
| 入场外部单号 | 入场委托 `ordId`、`clOrdId`、`instId`、`side/posSide`、`sz`、`ordType` | `orders`（PLAN/OPEN）、`order_submit_intents.client_order_id/venue_order_id` | 一一对应；量=张数（整数）；方向组合 LONG→(buy,long)、SHORT→(sell,short) |
| 入场成交号/量/价 | 成交 `tradeId`、`ordId`、`fillSz`、`fillPx`、`fee`、`feeCcy`、`ts` | `fills.venue_trade_id/contracts/quantity/price/fee/fee_ccy`、`orders`、`protection_legs.filled_contracts` | `tradeId` 全局唯一；`quantity = contracts × ctVal`；`feeCcy=USDT`；成交累计=订单成交量；重复回报不重复入账 |
| 入场手续费与余额 | 手续费扣减、USDT 余额变化 | `fills.fee`、`accounts.cash`、`positions`（保证金）、资金桶统计 | 本地现金变化 = 交易所余额变化（含手续费）；手续费/已实现盈亏可用独立十进制复算 |
| 持仓 | 交易所持仓 `instId/posSide/pos`（张）、均价/保证金 | `positions.quantity/avg_price/direction/leverage/margin/trade_task_id` | D3 仅本任务；交易所持仓与本任务本地持仓一致（无其他任务合并持仓，否则记录 VENUE_POSITION_MISMATCH 限制） |
| 止损/止盈触发单 | 挂单/历史：两腿 `ordId`、`triggerPx`、`sz`、`side`、`posSide`、`clOrdId`（若回显）、`triggerTime`、`errorCode/errorMsg`、`cTime/uTime` | `protection_legs`（`leg_type/attempt_no/client_order_id/venue_order_id/trigger_price/contracts/base_quantity/side/pos_side/status`） | 两腿分别对应 stop/target；`triggerPx` 方向随持仓；`sz` 等于持仓换算张数；`client_order_id` 符合 `TPP`+7+`S/T`+3；本地 `orders` `PROTECTION/MARKET/CLOSE/LIVE/SUBMITTED` 且无 `order_submit_intents` |
| 触发腿成交 | 触发历史非撤销/成交明细：`tradeId`、`fillSz`、`fillPx`、`fee`、`feeCcy`、`ordId` | `fills`（`CLOSE`、`venue_trade_id`、`contracts/quantity/price/fee/realized_pnl`）、`protection_legs.filled_*`、`orders.status` | 成交 `ordId` 关联触发腿；数量/价格/手续费一致；触发腿 `FILLED`、订单 `FILLED`；`realized_pnl` 与方向/均价公式一致 |
| 另一腿撤销与触发腿残余 | 挂单列表无另一腿；另一腿历史 `triggerTime=0`/撤单状态；触发腿残余委托已撤销 | `protection_legs.status=CANCELLED`、`orders.status=CANCELLED`、`sibling_cancelled`/`leg_residual_cancelled` 事件（触发腿残余撤销时 `error_code=RESIDUAL_CANCELLED`） | 任一腿成交后另一腿与该触发腿残余委托必须撤销；两腿同时成交合计不得超过持仓（超卖整笔不入账、写 `oversell_detected` 并转 `MANUAL_REVIEW`，必须暴露异常，不得静默） |
| 手续费合计/现金变化 | 全部成交 `fee` 合计、USDT 余额前后 | `accounting.feesTotal`、`accounting.realizedPnlTotal`、`accounts.cash`、`fills` | 本地 `feesTotal = Σ fills.fee`；`cashAfter - cashBefore = realizedPnlTotal - feesTotal`（持仓归零时）；交易所余额差=本地现金差；无未解释差额 |
| 保护状态与审计 | —（本地审计） | `position_protections`、`protection_events`、`protection_actions`、REST 只读视图 | 状态链完整（PENDING→ATTACHING→ATTACHED→TRIGGERED→CLOSED 或如实失败态）；`CLOSED` 前全部腿终态；每次迁移/动作/人工确认（`leg_manual_resolved`）有事件；`allowedActions` 为静态前置结果（运行时仍以 POST 为准）；无 `MANUAL_REVIEW` 未解释 |
| 停用后无新提交 | 停用时间后的交易所委托/成交无新增（该测试任务） | `trade_tasks.enabled/disabledAt`、`orders`/`order_submit_intents` 创建时间、`disableCheck` | `newSubmissionsAfterDisable=0`；停用不并平仓时保护腿仍有效（若持仓未平）；不得以其他任务/其他账户订单干扰 |

## 4. 证据采集与脱敏

### 4.1 允许保留的字段（模板见 `scripts/e2e/ac7_acceptance_evidence_sample.json`）

- 环境标识（如 `TESTNET`/`DEMO`/环境别名，不含基址密钥）、采集时间（UTC）、执行人/授权记录链接（不含凭据）。
- `account`：`accountPublicId`（或稳定假名映射）、模式/资产类别/币种、交易所余额前后、持仓数量前后。
- `task`：`publicId`、`instrumentId`、`instId`、`direction`、`executionChannel`、`executionConnectionPublicId`（均可用假名映射，但须能对应）。
- `orders`：本地 `orderPublicId`、`clientOrderId`、交易所 `venueOrderId`、`orderSource`、`orderType`、`positionEffect`、`direction`、`side`、`status`、`contracts`、`contractValue`、`quantity`、`filledContracts`、`price`、`avgFillPx`、`feeTotal`、`feeCcy`、时间。
- `fills`：`venue`、`venueTradeId`、`orderPublicId`、`clientOrderId`、`venueOrderId`、`direction`、`positionEffect`、`side`、`posSide`、`contracts`、`baseQuantity`、`price`、`fee`、`feeCcy`、`realizedPnl`、`tradeTime`。
- `protections`：`publicId`、`status`、`fallbackMode`、`direction`、`entryOrderPublicId`、`entryPrice`、`stopPrice`、`takeProfitPrice`、`positionQuantity`、`contracts`、`contractValue`、`closePath`、`fallbackOrderPublicId`、`createdAt`、`closedAt`、`legs[]`（字段同模板）、`events[]`（`eventType/actor` 等）。
- `accounting`：`cashBefore`、`cashAfter`、`feesTotal`、`realizedPnlTotal`、`marginNetChange`（持仓归零应为 `"0"`）。
- `disableCheck`：`disabledAt`、`newSubmissionsAfterDisable`（应为 `0`）、说明。
- 脚本输出：`--preflight`/`--verify` 的完整命令行、时间、退出码、逐项 PASS/FAIL 摘要（不含环境变量值）。

### 4.2 禁止保存/打印的内容

- 任何 API Key/Secret/Passphrase、JWT、`TRADEPULSE_INTERNAL_TOKEN`、`TRADEPULSE_SECRETS_AES_KEY`、`PG_DSN` 中的密码、完整数据库连接串。
- `DC-ACCESS-*` 请求头、HMAC 签名原文/待签名串、`Authorization`/Cookie/会话令牌。
- 真实主网账户、真实姓名/邮箱/手机号/UID、资金流水、未脱敏的原始请求/响应/日志。
- 任何非测试环境凭据或非测试资产信息。

### 4.3 保存位置与命名

- 保存到 PIR 当前轮次的 `pir/2026-12-13-001-crypto-trade-lifecycle/iterations/<NNN>/evidence/`（例如 `ac7-evidence.json`、`ac7-verify-output.txt`、`ac7-preflight-output.txt`、脱敏截图目录），通过受控方式加入轮次记录；不得把凭据或未脱敏日志放入仓库。
- 建议先复制模板 `scripts/e2e/ac7_acceptance_evidence_sample.json` 到本地临时文件再填入脱敏真实值，不要把真实值写回模板文件。
- 校验：`--verify` 含 `sanitized.no_secret_fields` 检查，若证据 JSON 残留凭据字段/字符串会被判 FAIL；但仍需人工复核截图与文本日志。

### 4.4 离线工具用法与字段说明

```bash
# 1) 打印步骤/检查清单
runtime/python/.venv/bin/python scripts/e2e/ac7_acceptance_check.py --plan

# 2) 前置检查（只读、无网络；不打印任何环境变量值；默认期望 disarmed）
#    干净/未注入环境缺少必需环境变量时退出码 1 属预期；
#    network.none 来自脚本源码静态 import 分析；write_path.*、config.* 来自实际环境变量与 application.yml 默认值
#    另检查 config.allow_mainnet_valid / config.switch_values / config.application_yml.readable /
#    protection.switch_requires_main_switch；任何意外异常以 preflight.fail_closed FAIL（只报异常类名）
runtime/python/.venv/bin/python scripts/e2e/ac7_acceptance_check.py --preflight --expect-armed disarmed

#    真实 AC-7 环境（已获授权且武装后）期望 armed；
#    非回环基址还需 TRADEPULSE_ALLOW_MAINNET=true（书面授权确认）
runtime/python/.venv/bin/python scripts/e2e/ac7_acceptance_check.py --preflight --expect-armed armed

# 3) 离线演练：内置假数据生成临时样例并校验；同时验证故意损坏样例被拒绝
runtime/python/.venv/bin/python scripts/e2e/ac7_acceptance_check.py --rehearsal

# 4) 校验真实脱敏证据（不发网络、不连数据库）
runtime/python/.venv/bin/python scripts/e2e/ac7_acceptance_check.py --verify /path/to/ac7-evidence.json
```

#### 4.4.1 AC-7 脱敏证据导出器（`scripts/e2e/ac7_evidence_export.py`）

用途：在真实 Deepcoin Testnet/Demo 环境完成 §2 操作后，操作者只读本地业务库，并提供一个**脱敏外部事实快照 JSON**（从测试环境页面/只读 API 人工填入交易所余额/持仓前后等），由导出器一键生成符合 `ac7_acceptance_check.py --verify` 的 `ac7-evidence.json`，避免手工抄写 DB 字段导致证据错误。该工具也用于隔离 PostgreSQL + 本地回环替身的离线闭环演练。**导出器与离线演练/自检脚本一样都不能替代真实 AC-7：真实环境仍需用户提供已确认的 Testnet/Demo 环境、测试账户/测试资产、凭据注入与另行书面授权；当前 AC-7 仍为 `UNVERIFIED`。**

调用示例（`--out` 为必填并写文件；写入采用同目录临时文件 + `os.replace` 原子替换，失败不留下半成品；DSN 只从环境变量读取，默认 `PG_DSN`，不接受命令行明文 DSN，不打印 DSN/口令/环境变量值；`--environment` 为脱敏环境别名，不含密钥）：

```bash
# 5) 真实环境导出：操作者先准备脱敏快照 snapshot.json，再生成证据并离线校验
runtime/python/.venv/bin/python scripts/e2e/ac7_evidence_export.py \
  --task-public-id <trade_task_public_id_uuid> \
  --environment TESTNET_ALIAS \
  --snapshot /path/to/snapshot.json \
  --out /path/to/ac7-evidence.json
runtime/python/.venv/bin/python scripts/e2e/ac7_acceptance_check.py --verify /path/to/ac7-evidence.json
# 要求 --verify 退出码 0 且 18 项检查全部 PASS（含 sanitized.no_secret_fields / accounting / protections / disableCheck）
```

快照 JSON 字段（全部为脱敏/占位允许；未知字段、凭据类字段/值、完整 DSN、Authorization/DC-ACCESS/Bearer、私钥样式内容会被拒绝且不回显）：

| 字段 | 必填 | 含义与校验 |
| --- | --- | --- |
| `environment` | 是 | 环境别名（如 `TESTNET_ALIAS`/`DEMO_ALIAS`），必须与 `--environment` 一致 |
| `accountPublicId` | 是 | 任务所属账户 public UUID，必须与 DB `accounts.public_id` 一致 |
| `venueBalanceBefore` / `venueBalanceAfter` | 是 | 测试环境交易所 USDT 余额前后（脱敏值）；差值必须等于本地账户现金变化（`accounting.venue_balance`） |
| `cashBefore` | 是 | 本地 `accounts.cash` 交易前值；导出器校验 `cashAfter = cashBefore + ΣrealizedPnl - Σfee` |
| `positionQuantityBefore` / `positionQuantityAfter` | 是 | 本次交易入场后/平仓后的基础持仓数量；必须分别等于 DB `fills` 的 OPEN 基础数量合计与 0（且 `openBase-closeBase = after`） |
| `disabledAt` | 否 | 停用时间（UTC ISO-8601，带时区）；DB 存在 `trade_task_logs` 最近 `event='DISABLED'` 日志时以 DB 日志时间为权威值，快照若同时提供必须与 DB 日志相差 ≤1 秒（否则 fail-closed）；无 DB 日志时回退快照值并注明限制；两者皆无则 fail-closed |
| `note` | 否 | 脱敏说明（不得含凭据/DSN/真实个人信息/原始请求响应） |

只读/离线/脱敏保证：

- 脚本**不导入/使用任何网络模块**，不解析/请求交易所 URL，不访问任何外部主机；只通过 `psycopg` 连接 `--dsn-env`（默认 `PG_DSN`）指向的本地业务库。
- 连接后强制**只读事务**（`conn.read_only = True`，并在事务内校验 `SHOW transaction_read_only = on`），设置会话 UTC 时区；只执行 `SELECT`，不执行 DDL/DML，不写入任何表。
- 只查询必要列/表；不读取 `exchange_secrets` 任何密文/明文列、`order_submit_intents.raw_last_response/last_detail`、`protection_legs.raw_last_response`、`protection_events.detail/reason`、`position_protections.last_detail` 等敏感/原始字段；保护事件只输出 `eventType`/`actor`。
- 输出 JSON 严格只含模板允许的字段（`schemaVersion`、`kind`、`generatedAt`、`environment`、`note`、`account`、`task`、`orders`、`fills`、`protections`、`accounting`、`disableCheck`）；数值使用 `Decimal` 规范十进制字符串（无科学计数法、去掉多余尾零，零为 `"0"`）。
- stdout/stderr 只输出安全摘要（数量/结果类别）；异常只报告错误类别或安全字段，不打印 DSN、环境变量值、数据库原始行值/敏感内容；输出前对证据做禁止字段/凭据样式值扫描，命中即 fail-closed。

DB 映射与关键推导（按 V1..V72 实际列）：

- **task/account**：`trade_tasks.public_id` 查任务，要求 `execution_channel='REAL'`、`execution_connection_id` 指向 `venue='DEEPCOIN'` 且 `status='ACTIVE'` 且绑定同账户的连接；账户要求 `mode='LIVE'`/`asset_class='CRYPTO'`/`currency='USDT'`。`task.instId` 取该任务 `order_submit_intents.inst_id` 与 `position_protections.inst_id` 的唯一一致值，并按 `BINANCE:SWAP:BTC-USDT→BTC-USDT-SWAP` 等既有映射校验；`direction` 取 OPEN 订单与保护记录的一致方向。
- **orders**：查询该 `trade_task_id` 全部 `orders`（按 `created_at, id` 稳定排序），覆盖 PLAN 入场、PROTECTION 两腿、FALLBACK/MANUAL 平仓等实际订单。证据 `clientOrderId` 使用**外部客户单号**：匹配到 `order_submit_intents` 时取 `order_submit_intents.client_order_id`（要求非空；真实 Java 计划单 `orders.client_order_id='plan-<planPublicId>'` 为内部幂等号，两者不要求相等）；仅有保护腿时取 `protection_legs.client_order_id`（TPP...）并校验与 `orders.client_order_id` 一致；两者皆无则 fail-closed。意图与订单的 `venue_order_id` 均非空时校验一致。`contracts`/`contractValue` 优先取匹配 `order_submit_intents`（`contracts`/`contract_value`），否则取 `protection_legs.contracts` + `position_protections.contract_value`；两者同时存在时校验一致。`quantity` 取 DB `orders.quantity`（要求 >0）：**非 PROTECTION 订单**为非保护计划基础量（真实 Java 计划数量不回写张数），允许大于等于实际成交基础量 `contracts × contractValue`（校验 `quantity >= contracts × contractValue` 且该订单 `fills` 基础量合计不超过 `quantity`，不再要求两者相等）；**PROTECTION 订单**保持严格 `quantity == contracts × contractValue`（保护模块按腿 `base_quantity` 写入）。`filledContracts`/`feeTotal`/`avgFillPx`/`feeCcy`/`realizedPnl` 以该订单 `fills` 的十进制汇总/加权均价为准：intent 累计字段核对 `filled_contracts`/`fee_total`/`avg_fill_px`/`fee_ccy`；保护腿累计字段核对 `filled_contracts`/`fee_total`/`avg_fill_px`/`fee_ccy`/`realized_pnl`（intent 的 `realized_pnl` 当前不参与核对）。缺失/冲突/无来源均 fail-closed。订单状态按 DB 值输出（生产写入 `CANCELLED`；校验同时接受 `CANCELED`/`CANCELLED`）。
- **fills**：经 `orders.trade_task_id` 归属查询全部成交（按 `created_at, id` 稳定排序）；`venue` 须 `DEEPCOIN`，`venueTradeId` 唯一，`feeCcy` 须 `USDT`，`side`/`posSide` 按方向/开平四组合推导（与 `--verify` 同口径），`baseQuantity=fills.quantity`、`tradeTime=fills.created_at`（UTC ISO）；`clientOrderId` 与所属订单的外部客户单号一致。DB 方向/开平为空时 fail-closed（AC-7 数据应非空）。
- **protections**：查询该任务全部 `position_protections` 与 `protection_legs` 全代次、`protection_events`（按 id 升序，仅输出 `eventType`/`actor`）。`positionQuantity` 取**实际** `position_protections.contracts × contract_value`（执行器 `_persist_contract_progress` 按实际持仓更新这两个字段），要求 `contracts` 正整数、`contract_value > 0`、实际数量 > 0，并校验等于入场订单 `fills` 基础数量合计；`planned_quantity` 仅为登记时计划量参考（Java 登记写入场订单 `quantity`），不再作为 `positionQuantity`，也不要求等于 `contracts × contractValue`；导出器保留 `planned_quantity` 非空与 >0 校验并要求实际基础量不高于计划量（超容差即 fail-closed，缺失/异常不静默补值）。`closePath` 由真实事实推导：有 `fallback_order_id` 或 `fallback_filled` 事件 → `FALLBACK_CLOSE`；保护腿成交/`leg_triggered`/`fill_booked` 且腿成交基础数量合计=保护数量 → `PROTECTION_LEG`；非保护平仓单成交基础数量=保护数量 → `MANUAL_CLOSE`；否则 `NONE`（平仓证据矛盾则 fail-closed）。腿的累计字段（含 `realized_pnl`）与 `fills` 汇总逐项核对，`lastError` 只允许安全短文本（含 URL/凭据样式/长原始内容则 fail-closed）。
- **accounting**：`cashBefore` 取快照、`cashAfter` 取 `accounts.cash`；`feesTotal`/`realizedPnlTotal` 按 `fills` 十进制汇总；`marginNetChange` 仅在该任务 `positions` 无未平仓行（`quantity <> 0`）时写 `"0"`，否则 fail-closed；快照 `cashBefore`/持仓前后/交易所余额差与 DB/fills 的算术关系均校验，不一致即 fail-closed。
- **disableCheck**：要求 `trade_tasks.enabled=false`。`disabledAt`：存在 `trade_task_logs` 最近 `event='DISABLED'` 时以 DB 日志时间为权威值，快照若同时提供必须与 DB 日志相差 ≤1 秒（绝对差 >1 秒 fail-closed，防止用更晚快照掩盖停用后新单）；无 DB 日志时回退到快照 `disabledAt` 并在 `disableCheck.note` 注明限制；两者皆无则 fail-closed。`newSubmissionsAfterDisable` 为真实整数（不硬编码 0）：按订单去重统计 `orders.created_at`、`order_submit_intents.created_at`、`order_submit_intents.last_submitted_at` 或 `order_submit_intents.submit_started_at` 任一晚于 `disabledAt` 的任务订单（`submit_started_at` 表示 consume 后实际开始外部 POST）；计数非 0 时导出器写出实际值，由 `--verify` 明确 FAIL（`disableCheck.no_new_submissions`）。
- **失败判定**：任务不存在/非 REAL/连接或账户不合法、任务仍 enabled、缺订单/成交/保护/腿/事件、订单合同来源缺失或冲突、订单外部客户单号/`venue_order_id` 冲突、订单/腿累计与 `fills` 冲突、数量合同冲突、方向/instId 不一致、该任务仍有未平仓持仓、缺少 `disabledAt` 或快照与 DB DISABLED 日志不一致、快照不匹配/含敏感内容、只读校验失败或输出写入失败，均非零退出且不写半成品；`--verify` 任何 FAIL 即不通过并保持 AC-7 `UNVERIFIED`。
- **已知限制（后续可选改进）**：`protection_legs.order_id` 对历史被拒/本地取消腿允许为 NULL（`protection.py` 与 `V71`）；当前导出器对此类无订单腿 fail-closed（`PROTECTION_FIELD_MISSING: leg order_id missing`）。AC-7 正常通过路径通常仅产生成功两腿；若真实环境曾重试后成功，可能因历史腿无法导出。后续可支持无订单且 `filled_contracts=0` 的腿输出 `orderPublicId: null`（`--verify` 允许），本轮不实现以保持 fail-closed。

**模板与示例边界**：`scripts/e2e/ac7_acceptance_evidence_sample.json` 与 `--rehearsal` 仍全部为占位假数据，不得写入真实凭据/真实账户；离线演练（隔离 PostgreSQL + 127.0.0.1 回环替身）的临时导出物不提交为 `ac7-evidence.json`，只用于证明导出器/校验器闭环，**不构成 AC-7 证据，不改变 AC-7 的 `UNVERIFIED` 状态**。

模板字段说明（`scripts/e2e/ac7_acceptance_evidence_sample.json`）：

| 字段 | 说明 |
| --- | --- |
| `schemaVersion` / `kind` | 固定 `1` / `ac7_offline_evidence`（脚本校验） |
| `environment` / `generatedAt` / `note` | 环境别名、生成时间（UTC）、脱敏说明（模板为占位假数据） |
| `account` | 账户标识、模式/资产类别/币种、交易所余额前后、持仓数量前后（基础数量） |
| `task` | 交易标识、行情标的/Deepcoin instId、方向、执行信道、执行连接 |
| `orders[]` | 本地订单视图（入场/保护腿/平仓）；金额与数量为十进制字符串；`contracts` 张数整数；`quantity` 基础数量；`feeTotal`/`feeCcy` 手续费 |
| `fills[]` | 成交明细（`venueTradeId` 全局唯一；`orderPublicId` 关联订单；`side`/`posSide` 交易所方向；`positionEffect` OPEN/CLOSE；`realizedPnl`） |
| `protections[]` | 保护视图与执行链：`closePath` 取 `PROTECTION_LEG` / `FALLBACK_CLOSE` / `MANUAL_CLOSE` / `NONE`；`legs[]` 为各代次腿；`events[]` 为审计事件摘要（至少含 `eventType`/`actor`） |
| `legs[]` | `legType`、`attemptNo`、`clientOrderId`、`venueOrderId`、`orderPublicId`、`status`、`triggerPrice`、`contracts`、`baseQuantity`、`filledContracts`、`avgFillPx`、`feeTotal`、`feeCcy`、`realizedPnl`、`errorCode`、`lastError`、时间戳 |
| `accounting` | 本地账本汇总：`cashBefore/cashAfter`、`feesTotal`、`realizedPnlTotal`、`marginNetChange`（持仓归零时 `0`） |
| `disableCheck` | 停用时间与停用后新提交计数（须为 `0`） |

脚本 `--verify` 的检查覆盖：模式/脱敏字段、订单与成交唯一性及关联、数量合同（PROTECTION 订单 `quantity = contracts × contractValue`；非保护订单 `quantity > 0` 且 FILLED 时成交基础量不超过 `quantity`）、买卖/开平方向组合、成交手续费币种与汇总、订单/腿成交累计、保护登记关联与入场数量、止损/止盈方向、`clientOrderId` 代次格式、腿状态与成交一致性、两腿互斥与两腿成交不超卖、腿成交合计=平仓数量（或兜底/人工平仓路径）、保护 `CLOSED` 与事件、账本现金/手续费/已实现盈亏/持仓归零/交易所余额差、停用后无新提交。任何 FAIL 都会使退出码非 0。

## 5. 失败判定、回滚与恢复

### 5.1 失败判定（任一即 AC-7 不通过/阻塞）

- `--preflight` 非 0（缺少必要环境变量、开关未按预期、开关取值非法拼写导致 `config.switch_values` FAIL、`TRADEPULSE_ALLOW_MAINNET` 未设置或取值非法导致 `config.allow_mainnet_valid` FAIL、`application.yml` 不可读导致 `config.application_yml.readable` FAIL、只开保护开关而主开关未武装导致 `protection.switch_requires_main_switch` FAIL、非回环基址未确认 `TRADEPULSE_ALLOW_MAINNET`；干净环境缺少必需变量导致的非 0 仅用于确认预期拒绝，不视为通过证据）。
- 计划/入场订单未生成、准入被拒、订单长期 `UNKNOWN/MANUAL_REVIEW/BOOKING_HELD` 或交易所未受理。
- 入场成交后保护未在合理时延内登记/挂出两腿，或两腿未 `OPEN`；触发单被交易所明确拒绝（尤其 `clOrdId` 不兼容/字段错误/路径不存在）。
- 触发后未识别、另一腿未撤销、成交未入账、账本/持仓/手续费/余额与交易所不一致、出现超卖或未解释的 `MANUAL_REVIEW`。
- 停用后仍产生新真实提交；证据含凭据/敏感信息；`--verify` 有任何 FAIL。
- 真实触发行为与文档假设不一致（记录实际响应并视为未验证项未闭合，不得偷偷改口径）。
- 未按授权范围（环境/账户/时间/数量）执行，或误用真实主网资金。

### 5.2 回滚与止损（立即执行）

1. **停止新提交**：将 `TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED`、`TRADEPULSE_PROTECTION_SCAN_ARMED`、`TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED`（及需要时的 `TRADEPULSE_ALLOW_MAINNET`、`TRADEPULSE_LIVE_TRADING`、`TRADEPULSE_EXCHANGE_ALLOW_MAINNET`、`TRADEPULSE_LADDER_ALLOW_BOOK_LIVE`）置回关闭并重启 Java/Python 相关服务，使保护扫描与真实提交停止外部写（保护扫描开关关闭时整轮跳过，不访问数据库/交易所；即使开启，`send_allowed()` 为假时返回 `skipped_not_armed=1`、同样不发起任何交易所读写）。
2. **停用交易**：对测试任务执行停用；若持仓未平且授权允许，使用既有 `disable+close` 或人工平仓/保护人工 `FALLBACK_CLOSE` 平掉**仅本任务**测试持仓；不得使用其他任务/真实账户。
3. **处理交易所残余触发单**：核对仅属于该测试任务的保护腿 `ordId`；通过交易所测试环境接口/页面撤销残余触发挂单（若本地处于 `MANUAL_REVIEW`/`UNKNOWN`，按保护 API 人工处置前先核实交易所事实；`REARM` 仅用于确认旧单已撤销/未创建后新代次重挂；`MARK_RESOLVED` 仅持仓=0）。
4. **冻结证据**：保存失败现象、交易所原始错误（脱敏）、本地保护/腿/事件/订单/成交/动作记录与日志；不得删除/篡改审计行，不得修改 DB 伪造通过。
5. **通知与修复**：若为适配器/代码问题，按 PIR 缺陷流程修复并补测试；重新从 §1 获取授权与前置条件；AC-7 保持 `UNVERIFIED` 直至完整重跑通过并经 A 独立评审。

### 5.3 恢复条件

- 失败根因已修复并有回归证据；测试环境/账户无残余测试委托与持仓（或已按测试流程清理）；凭据未泄漏（如疑泄漏立即吊销/轮换测试 Key）；用户重新确认授权范围；重新执行 §2 全流程并产出新的脱敏证据与 `--verify` PASS；由 A 独立评审后才可更新 AC-7 状态。

## 6. 只能在真实测试网/Demo 完成并保持「未验证」的事项

以下事项无法由离线脚本、隔离 PostgreSQL 或本地假 Deepcoin 替身证明，**在真实环境验证前一律标注 `UNVERIFIED`**：

1. 真实 Deepcoin 触发单端点存在性与鉴权/签名兼容性、创建请求字段（CCXT 字段 + `clOrdId`；**真实交易所是否接受 `clOrdId` 未验证**）被接受、`clOrdId` 是否接受/回显、响应结构（`ordId/sCode/sMsg` 等）。
2. 真实触发挂单/历史分页（`index`/`after`/`limit`）、`triggerTime=0` 与状态字段语义、历史行是否含成交/回显字段。
3. 真实触发条件（LONG/SHORT 止损/止盈与 `last` 触发价）、触发后同 `ordId` 普通成交、`/deepcoin/trade/fills` 按触发单 `ordId` 查询是否能取到成交及字段（`tradeId/fillSz/fillPx/fee/feeCcy/clOrdId`）。
4. 真实手续费率/计费币种（USDT）、余额/持仓/保证金变化、成交与账本实际一致、交易所是否允许本策略的下单/平仓组合。
5. 真实测试环境网络连通性、测试网基址与 `network=MAINNET` / `TRADEPULSE_ALLOW_MAINNET` 的兼容方式、响应延迟与扫描时延。
6. 停用后交易所侧确实无新提交（脚本只能核对导出 JSON 中 `newSubmissionsAfterDisable=0`，不能证明交易所事实）。
7. 真实环境下保护两腿互斥、裸仓/重试/兜底/人工处置在真实市场波动下的端到端表现（离线集成测试只证明代码路径，不等于真实账户结果）。

再次强调：`scripts/e2e/ac7_acceptance_check.py --rehearsal` 与 `scripts/e2e/ac7_acceptance_evidence_sample.json` 全部为占位假数据，仅证明脚本校验逻辑可用；**不构成 AC-7 证据，不改变 AC-7 的 `UNVERIFIED` 状态。**
