# 策略提醒与仓位风控 · 实施计划

**交付目标**：在现有平台补齐"信号 → 提醒 → 仓位 → 风控 → 执行"的闭环。先做纯计算的仓位计算器与分仓硬顶，再做风控预检与熔断，再打通飞书提醒，最后接深币实盘与保护止损。每一项达到验收标准后再进入下一项。

**相关文档**：[设计](../specs/2026-11-29-strategy-alert-position-risk-design.md) · [API 契约](../api/2026-11-29-strategy-alert-position-risk-api.md) · [指标与信号策略上图设计](../specs/2026-11-27-indicator-strategy-chart-design.md)

---

## 0. 前置与分支

| 项 | 约定 |
| --- | --- |
| 基线分支 | `features/261127_indicator-strategy-optimization`（图表/SMC 已落地，10/12 验收通过） |
| 工作分支 | 建议 `features/261129-position-risk`，从基线切出；不直接改基线 |
| 数据库 | 新迁移从 **V30** 起（V29 已被图表分支占用） |
| 区域来源 | M1 用手工/Agent 录入；M5 再接 SMC 自动落库 |
| 提醒渠道 | M3 先用飞书自定义机器人（文字），M3.5 升级自建应用（发图） |
| 执行通道 | M4 只走 PAPER；深币实盘放 M6 |

**执行纪律**

1. 每项先跑既有回归（`mvn-test`、`pytest`、`tsc -b`），再做本项改动。
2. 每个任务记录：改动文件、验证命令、预期、实测、回滚方式。
3. 接口变更先改 `*-design.md`，再同步 `*-api.md`，最后写代码。
4. 数值一律 `BigDecimal`/字符串，禁止 `double` 参与金额与价格计算。

## 1. M1 仓位计算器（前置：无）

**目标**：给定权益/杠杆/方向/入场/止损（价格或区域）/止盈，算出数量、名义、保证金、占用率、敞口、R:R、手续费，并逐条给出校验结果。

| 任务 | 改动点 | 验收 | 回滚 |
| --- | --- | --- | --- |
| 1.1 领域与公式 | 新增 `com.tradepulse.position.domain`：`SizingInput`、`SizingResult`、`PositionSizer`；周期档风险 r 取 SCALP 1.0% / INTRADAY 2.0% / SWING 3.0% / POSITION 4.0% 与等级上限取严 | 表驱动单测覆盖 §5.1 全部公式；`BigDecimal` 精度到 8 位 | 删除包 |
| 1.2 区域止损 | `ZoneStopResolver`：`stop = edge ∓ buffer`，`buffer = max(0.25×ATR, 10%×height, 2×tick)` | 手工算例 6 组一致：LONG/SHORT × 窄/常规/宽区域 | 删除类 |
| 1.3 校验规则 | `PositionChecks`：`RISK_TIER_MATCH`、`RR_MIN`、`LIQ_BUFFER`、`MIN_NOTIONAL`、`MIN_QTY`、`CASH_SUFFICIENT`、`CONCENTRATION`、`CORRELATION`、`STOP_DISTANCE_DEVIATION`、`ENTRY_OUTSIDE_ZONE`、`MARGIN_CAP` | 每条规则至少 1 正 1 反例；`LIQ_BUFFER` 硬拦截（`allowed=false`）；`STOP_DISTANCE_DEVIATION` 只警告并要求二次确认 | 删除类 |
| 1.4 收敛 | 取整后超 `u_cap` 时按 `q = E × u_cap × L / p0` 二次收敛，标记 `converged`/`convergeReason` | 窄区域用例（1.2% 止损、2x、10,000 U）收敛到 5 ETH；宽区域（12%）拒绝 | 删除逻辑 |
| 1.5 API | `POST /position-plans/calculate`、`POST /position-plans`、`GET/DELETE` | 见 API 文档 §1；`publicId` 对外，禁止 `userId` 入参 | 删 Controller |
| 1.6 前端 | `apps/web/src/features/position/`：表单 + 结果面板 + 逐条 checks + 建议值 | 手算 8 组用例逐项对齐；危险止损红框提示 | 删目录 |
| 1.7 迁移 | `V30__position_plans.sql`、`V31__zones.sql` | Flyway 在空库与既有库各跑一遍 | 新增迁移可空跑回退 |

**M1 退出条件**：8 组用例（含 2x ETH 三档 + 短线/波段两档 + 窄/常规/过宽区域）手算一致；`LIQ_BUFFER` 能拦下危险止损；`mvn-test` 与 `tsc -b` 全绿。

## 2. M1.5 分仓与最大安全仓位（前置：M1）

| 任务 | 改动点 | 验收 |
| --- | --- | --- |
| 2.1 上限核算 | `PositionCapacity`：`u_cap = min(u_tier, 1/(L×D_safe)) × 0.8`，`X_cap = L×u_cap`，`X_abs = 2.0`（**名义合计 ≤ 2 × 权益，即 2 倍满仓**） | 四档杠杆表与设计一致；`X_abs` 不可越过 |
| 2.2 三层额度 | `position_allocations` + `AllocationService`；底仓 60/卫星 30/储备 10；硬约束 底仓≥50、卫星≤40 | 卫星不得占用底仓额度；比例非法时 400 |
| 2.3 锁仓 | 下单前统一校验 `used_u + 新单 > u_cap` 与 `Σ名义 + 新单 > 2E` | 到顶拒绝并提示差额；`POSITION_CAP_REACHED`、`ABSOLUTE_CAP_EXCEEDED` 各 1 例 |
| 2.4 加仓 | 浮盈 ≥1R、结构再确认、最多 2 次、量减半、止损上移保本 | 加仓后合计仍 ≤ 硬顶；越界时按可用额度缩减 |
| 2.5 账本 | `position_tags` 写 `layer/strategy_role/period/zone_id/risk_amount` | 可按层统计盈亏；标签缺失时下单拒绝 |

**退出条件**：到顶后即使有新信号也只入库不执行；账本能回答"底仓赚多少、卫星亏多少"。

## 3. M2 风控等级与限额（前置：M1.5）

| 任务 | 改动点 | 验收 |
| --- | --- | --- |
| 3.1 等级计算 | `RiskLevelEvaluator`：保证金占用、敞口、单笔风险、止损距离 → 低/中/高 | 边界值单测；用户只能选更严等级 |
| 3.2 限额矩阵 | `risk_limits` + 生效优先级（账户 > 用户 > 系统） | 覆盖后生效；系统上限不可放宽（422） |
| 3.3 预检 | `POST /risk/precheck` 签发 `orderToken`（5 分钟、一次有效） | 无 token 直接下单被拒；token 重放被拒 |
| 3.4 熔断 | `POST /risk/kill-switch`；触发后禁开新仓、只许减仓 | 熔断期间开仓 422；恢复需显式 RESET |
| 3.5 冷静期 | 连亏 N 笔自动冷静 4h | 冷静期内开仓拒绝并附原因 |
| 3.6 流动性/时段闸门 | `GET /risk/gates`；5×23 时段外与维护窗口禁开仓、成交额/价差/深度、1 分钟 >3σ 冷却 15 分钟、开收盘前后 15 分钟敞口降至 25%、收盘前 5 分钟强平高杠杆 | 数据缺失按最严（拒绝开仓）；命中发 `LIQUIDITY_GATE_TRIGGERED`；冷却期内开仓被拒并给出剩余时间 |
| 3.7 快照 | `risk_snapshots` 落订单/持仓维度 | 复盘可还原当时权益、敞口、等级、区域 |

**退出条件**：超限订单被拒且给出可执行建议；熔断后只能减仓；PAPER 与 LIVE 走同一预检。

## 4. M2.5 额度阶梯（前置：M2）

| 任务 | 改动点 | 验收 |
| --- | --- | --- |
| 4.1 阶段状态机 | `INCUBATING/PROBATION/PRODUCTION`，按 账户×策略 维度 | 状态迁移有审计 |
| 4.2 晋升判定 | 样本量（60/120 笔，L1 另需满 4 周；样本只取实盘成交——2026-12-04 决策：L0→L1 不以 PAPER 笔数为门槛、由人工确认进入）+ EV 在 95% 置信下 > 0（`n ≈ (1.96σ/EV)²`）+ 回撤在限 + 拒绝率 <5% + 滑点占比 <30% | 构造三类样本：达标晋升、不达标保持、数据不足保持 |
| 4.3 降级判定 | 连亏 3/4/5 笔、日亏超限、回撤超限 → 降档；连续两次降级回 `MANUAL` | 降级自动生效并告警 |
| 4.4 额度映射 | L1 100 U/3 笔、L2 500/10、L3 2,000/20（按权益等比缩放） | 额度与阶梯表一致；超限降级为人工 |
| 4.5 卫星层纪律 | 卫星连亏 N 笔暂停 4 小时；100 笔后 EV<0 则停用卫星层 | 暂停期间卫星单被拒、底仓不受影响；停用有审计 |

## 5. M3 提醒 MVP（前置：M1；可与 M2 并行）

| 任务 | 改动点 | 验收 |
| --- | --- | --- |
| 5.1 事件模型 | `alert_events` + `AlertEventService`：`event_key` 去重、级别、载荷 | 同键 1 分钟内重复只落 1 条 |
| 5.2 事件源 | 订阅 `pg_notify`（`signal_created`/`order_created`）；风控与权限事件由服务直接写入 | 三类事件（信号/成交/熔断）都可产生 |
| 5.3 渠道适配 | `AlertChannelPort` + `FeishuWebhookAdapter`（文字/卡片）；接入约 30–60 分钟（不含审批） | 群内可见；`429`/`5xx` 退避重试，5 次后死信 |
| 5.4 限流 | 令牌桶 5/s、100/min 双桶 | 连发 20 条不丢、不重复 |
| 5.5 站内信 | `GET /alert-events`、已读标记、未读角标 | 外部渠道全挂时站内仍可查 |
| 5.6 规则 | `alert_rules` 静默/聚合窗口 | 静默期内不重复推送；聚合后条数下降 |

**退出条件**：飞书群 5 分钟内收到信号/成交/熔断三类消息；限流下不丢消息；站内信与外部渠道同源。

## 6. M3.5 图表快照（前置：M3）

| 任务 | 改动点 | 验收 |
| --- | --- | --- |
| 6.1 渲染 | 用当前 candle + 指标数据渲染 PNG（120 根 K + 入场/止损/止盈线 + 触发标注） | 图与页面同源数据；尺寸 ≥800×400、≤500 KB |
| 6.2 上传 | 飞书自建应用：`tenant_access_token` 缓存 → `im/v1/images` 拿 `image_key` | token 提前 5 分钟刷新；单图上限校验 |
| 6.3 卡片 | `interactive` 卡片：色标标题 + 数值 + 图 + 深链按钮 | 手机与桌面均可正常显示 |
| 6.4 降级 | 渲染/上传失败 → 文字 + 深链 | 失败不影响事件入库 |

**退出条件**：告警卡片带图，点击可跳到对应页面；渲染失败有降级且可观测。

## 7. M4 联动闭环与执行模式（前置：M2、M3）

| 任务 | 改动点 | 验收 |
| --- | --- | --- |
| 7.1 状态机 | `DRAFT → APPROVED → EXECUTED/EXPIRED/REJECTED`；审批人审计 | 非法迁移 409 |
| 7.2 执行 | 计划执行：预检 → `orderToken` → 下单（PAPER）→ 落 `position_tags` | 端到端脚本跑通"开仓→越级→熔断→平仓" |
| 7.3 模式切换 | `execution-modes` API + 二次确认 + 审计 | 切 AUTO 需 `acknowledgedRisk`；长线档拒绝 |
| 7.4 熔断降级 | 熔断期间 AUTO 自动降 `MANUAL`；连续 3 次被拒降级 | 降级事件可查 |
| 7.5 日报 | `DAILY_REPORT` 定时汇总（权益、盈亏、敞口、告警数） | 每日定时送达 |

## 8. M5 区域自动落库与权限闸门（前置：M1、M2）

| 任务 | 改动点 | 验收 |
| --- | --- | --- |
| 8.1 区域落库 | 图表计算完成后把 OB/FVG/结构对象写入 `zones`（内部端口，不改既有 API） | 同一段历史的区域与图上对象一致；状态机可重放 |
| 8.2 权限闸门 | `permission_states` + `MTF_PERMISSION` 融合策略（趋势 × 结构 × 周期三段） | R1–R8 矩阵逐条单测；否决时下单 `DIRECTION_VETOED` |
| 8.3 事件 | `PERMISSION_CHANGED` / `DIRECTION_VETOED` / `REVERSAL_WATCH` | 持反向仓时 `DIRECTION_VETOED` 升 CRITICAL |
| 8.4 回测重放 | 只用"当时已确认"的区域；同 bar 内先止损后目标 | 与手工回放一致 |

## 9. M6 深币实盘与保护止损（前置：M4；需外部确认）

| 任务 | 改动点 | 验收 |
| --- | --- | --- |
| 9.1 适配器 | `execution/deepcoin`：下单/撤单/持仓/条件单查询 | 只读接口先跑通；密钥加密存储 |
| 9.2 随单 TP/SL | `place_entry_with_protection`：随单提交两腿 | `protectionStatus` 三态正确 |
| 9.3 两腿互斥 | 一腿成交撤另一腿；`reduceOnly`/`closePosition` 校验 | 止盈成交后止损不残留；反向开仓被阻止 |
| 9.4 裸仓兜底 | `!= ATTACHED` → 重试 3 次 → `FULL_CLOSE`/`ALERT_ONLY` | 人为造"挂失败"场景，仓位被平掉并 CRITICAL |
| 9.5 限价单 | 解除 `LIMIT_LIVE_NOT_ENABLED`；LIVE 限价单进入预检 | 限价单可下、可撤、对账一致 |
| 9.6 对账 | 定时核对本地订单与交易所持仓 | 不一致时告警并停止新开仓 |

**外部前置**：深币是否支持 `reduceOnly`/`closePosition`；触发价用标记价还是最新价；是否有测试网；最小下单量与步长；随单 TP/SL 失败语义。

2026-12-04 更正：官方「下单」页（未实测）显示没有随单 TP/SL 参数——9.2 改按「开仓 → 独立接口设置持仓止盈止损 → 失败裸仓兜底」；`reduceOnly` 仅适用于买卖模式（账户模式待确认）；无 `closePosition` 参数；触发价类型三种（最新/指数/标记）；测试网是否存在未知；`clOrdId` 限 1–20 位字母数字（`plan-<publicId>` 41 位需另建映射）。见需求 §4.12.3.1 与设计 §9。

## 10. 验证命令

```bash
# 后端（JDK 25 + Maven；隔离 PostgreSQL 的 tradepulse_test）
mvn -pl tradepulse-bootstrap "-Dtest=Position*Test,Risk*Test,Alert*Test,Zone*Test" test

# Python（本项目改动不涉及，回归即可）
cd runtime/python && python -m pytest -q tests

# 前端
cd apps/web && npx tsc -b && npm run lint

# 端到端（PAPER）
# 脚本未提供：apps/web/tests/browser/position-risk.e2e.mjs 不存在（2026-12-04 核实）
```

## 11. 完成条件

1. M1–M4 的全部退出条件满足，且回归全绿（`mvn-test`、`pytest`、`tsc -b`、`lint`）。
2. 数值用例表（手算对照）随代码入库，覆盖 §5.1/§5.3/§5.4 全部公式。
3. 每个里程碑留下：改动清单、复跑命令、预期/实测、证据位置、回滚方式。
4. M5/M6 若因外部输入未就绪，明确记录输入项、负责人与恢复方法，其余独立工作继续。

## 12. 风险与外部阻塞



| 项 | 影响 | 处理 |
| --- | --- | --- |
| 深币无 `reduceOnly` | 两腿互斥失效风险 | M6.3 前置核实；无该语义则严格数量平仓 + 成交核对 |
| 深币无测试网 | 实盘验证有资金风险 | 小额（≤100 U）+ 只读模式先通 |
| 飞书自建应用审批 | 发图延后 | M3 先机器人文字，M3.5 升级 |
| 区域自动落库依赖图表分支 | M5 延后 | M1 先手工/Agent |
| 权益基准未定 | 额度阶梯无法等比缩放 | 以配置项 `account.equityBase` 参数化，评审时确认取值 |
| 代币化股票时段/流动性数据 | 闸门无法量化 | 无数据按最严（拒绝开仓） |
| PAPER 引擎为现货口径 | 买入须全额现金、卖出须有持仓（不能做空）、手续费为 0；市价单按订单自带价格成交（计划执行传计划入场价），不取行情；限价单按最新 K 线收盘价触发并成交 | 带杠杆仓位表现、做空策略、滑点与手续费影响在 PAPER 上均无法验证；原 §6.2 阶梯准入（PAPER 满 30 笔）对做空策略无说服力（2026-12-04 补） |
| 深币下单接口与原假设不符 | 官方文档（2026-12-04 抓取，未实测）未提供随开仓单附加止盈止损的参数，TP/SL 走独立接口；`reduceOnly` 仅适用于买卖模式（账户模式待确认）；触发价类型有最新/指数/标记三种；`clOrdId` 限 1–20 位字母数字（当前 `plan-<publicId>` 41 位不可直接用）；OCO 侧栏无对应接口 | M6 改按「开仓 → 立即设置持仓止盈止损 → 失败裸仓兜底」设计；详见需求 §4.12.3.1（2026-12-04 补） |
| 维持保证金率固定 0.5% | `SizingInput.DEFAULT_MAINTENANCE_MARGIN_RATE` 无分档配置，止损幅度上限按此推得：L=2 → 29.7%、L=5 → 11.7%、L=10 → 5.7% | 待按交易所分档表核实后参数化（2026-12-04 补） |

## 13. 验收记录

### M1（2026-11-29，提交 `b4ac564`）

**单测**：`PositionCalculatorTest` 9 项 + `ZoneStopResolverTest` 6 项，**15/15 通过**。

**接口冒烟**（8081 实例，独立 PG，登录用户 guojiawei）：

| 用例 | 输入 | 实测 | 判定 |
| --- | --- | --- | --- |
| 常规区域 | 2x、10,000 U、entry 1895、区域 1900/1820、ATR 30、target 2100 | qty 2.4096、名义 4,566.27、保证金 2,283.13、占用 22.83%、敞口 0.4566x、R:R 2.47 | allowed=true；`STOP_DISTANCE_DEVIATION` 警告（4.38% 偏离短线基准） |
| 窄区域收敛 | 同上但区域 1900/1880 | 理论 8.8889 → 实际 4.2216，占用恰好 40.00% | `converged=true / MARGIN_CAP` |
| 强平拦截 | 10x、entry 2000、stop 1700（15%） | `LIQ_BUFFER` blocking 失败（15% > 5.7%） | allowed=false |
| 参数校验 | `stopMode=PRICE` 缺 `stop` | 400 `{"code":"VALIDATION_ERROR","message":"stopMode=PRICE 时必须提供 stop"}` | 符合契约 |
| 参数校验 | 区域上沿 1800 < 下沿 1900 | 400 `{"code":"VALIDATION_ERROR","message":"区域上沿必须大于下沿"}` | 符合契约 |

**未完成**：`position_plans` 落库（V30）、保存/审批/执行接口、前端表单——下一刀。

### M1.5（2026-11-29，提交见下）

**单测**：`AllocationCalculatorTest` 6 项 + 既有 15 项 = **21/21 通过**。

**接口冒烟**（8081 实例，V30 迁移已自动应用）：

| 场景 | 实测 | 判定 |
| --- | --- | --- |
| 默认配置（1 万 U、2x、中风险） | u_cap 40%、X_cap 0.8x、总上限 8,000、绝对硬顶 20,000；三层额度 4,800 / 2,400 / 800 | 与设计表一致 |
| `PUT` 70/25/5 | 三层额度 5,600 / 2,000 / 400 | 生效 |
| `PUT` 和 = 110 | 400 `分仓比例之和必须为 100，实际 110` | 拒绝 |
| `PUT` 底仓 40% | 400 `底仓比例不得低于 50%（实际 40%）` | 拒绝 |
| 锁仓判定（单测） | 已用 = 8,000 → `POSITION_CAP_REACHED`；高风险已用 20,000 → `ABSOLUTE_CAP_EXCEEDED` | 符合 §5.3 |

**新增**：`position_allocations`、`position_tags`、`position_plans` 三张表（V30）；`GET/PUT /positions/allocation`、`GET /positions/capacity`。

**未完成**：加仓规则的服务层接入（领域方法已具备，等计划执行链路）；账本前端。

### M2（2026-11-29，提交见下）

**单测**：`RiskLevelEvaluatorTest` 4 项 + `OrderTokenStoreTest` 3 项 + 既有 21 项 = **28/28 通过**。

**接口冒烟**（本地 PG、8081 实例、新建 $10,000 PAPER 账户）：

| 场景 | 实测 | 判定 |
| --- | --- | --- |
| `GET /risk/level` | 空仓：LOW、占用 0%、敞口 0x | 与等级规则一致 |
| `GET /risk/limits` | 8 条默认矩阵（风险 2/3/5、单笔敞口 0.5/1/2、日亏 2/4/8 等） | 与设计 §6 一致 |
| `POST /risk/precheck`（0.5 ETH、止损 1870） | allowed=true、签发 token、风险 0.15%、敞口 0.095x、7 条检查全过 | 通过 |
| 熔断后再预检 | allowed=false、无 token、`KILL_SWITCH` blocking 失败 | 拒绝 |
| `RESET` 后 | killed=false，预检恢复 | 恢复 |
| `PUT /risk/limits` 用户级覆盖 2/3/5 → 1/2/4 | 生效；其他键沿用系统默认；预检详情改用 1.0% 上限 | 生效 |
| 快照 | `GET /risk/snapshots` 返回 2 条，含占用/敞口/风险/等级 | 留痕 |

**新增**：V31（`risk_limits` + `risk_limit_items` + `risk_states` + `risk_snapshots`）；`RiskLevelEvaluator`、`RiskLimits`（逐键合并）、`OrderTokenStore`（5 分钟一次有效）、`RiskPrecheckService`、`RiskStateService`、`RiskLimitService`；接口 6 个。

**未完成**：冷静期自动触发（需连亏统计）、流动性/时段闸门（当前为放行占位）、`AUTO` 模式与执行链路（M4）。

### M3（2026-11-29，提交见下）

**单测**：`RateAndFeishuTest` 4 项（限流 5/s、URL 提取、JSON 转义、退避 1s/3s/9s）+ 既有 28 项 = **32/32 通过**。

**接口冒烟**（本地 PG、8081 实例）：

| 场景 | 实测 | 判定 |
| --- | --- | --- |
| 新建飞书渠道（假 webhook） | 创建成功；列表返回脱敏配置 `https://***0000` | 脱敏生效 |
| 手工发事件 | `status=FAILED`、`attempts=3`、note 记录飞书 400 响应 | 重试链路生效 |
| 同 `eventKey` 再发（静默窗口内） | 返回同一事件、`aggregatedCount=2` | 去重/聚合生效 |
| 站内信列表 | 未读 1 条，内容与级别正确 | 站内信生效 |
| 标记已读 | `readAt` 写入，未读归零 | 生效 |
| 熔断触发 | 自动产生 `[CRITICAL] RISK_LIMIT_BREACH` 事件 | 风控联动生效 |
| 规则写入/读取 | `SIGNAL_CREATED` / WARN / silence=60 / agg=600 持久化 | 生效 |

**新增**：V32（`alert_channels`、`alert_rules`、`alert_events`、`alert_cursors`）；`AlertEventService`（去重/静默/规则匹配）、`AlertDispatcher`（限流 + 3 次退避重试）、`FeishuWebhookClient`（超时 3s/5s、JSON 转义）、`OutboundRateLimiter`（5/s、100/min 双桶）、`SignalAlertPoller`（按 id 游标增量扫描 signals，重启不重复推送）、`AlertController`（渠道/规则/事件 10 个端点）；熔断触发时发 CRITICAL 提醒。

**未完成**：飞书自建应用（发图，需管理员审批）；成交类事件（待接 orders 轮询/通知）；信号轮询器的真实信号验证（需先跑出信号）。

### M1 收尾 · 后端（2026-11-29，提交见下）

**新增**：`position_plans` 实体/仓库、`V33`（`order_public_id`）、`PositionPlanService` 生命周期（save/list/get/approve/reject/delete/execute）、`PositionPlanController` 7 个端点。

**接口冒烟**（本地 PG、8081 实例、标的 `BINANCE:SPOT:ETHUSDT`）：

| 场景 | 实测 | 判定 |
| --- | --- | --- |
| 保存计划（ZONE 模式、POSITION 档） | DRAFT；computed 快照含 qty/notional/margin/rr | 落库成功 |
| 未审批直接执行 | 409 `计划未审批，当前 DRAFT` | 状态机拦截 |
| 审批 | APPROVED | 生效 |
| 预检取 token → 执行 | EXECUTED，生成订单 `ca603d33…`（BUY 4.22163588 @1895，status=NEW） | 执行链路通 |
| 分仓归层 | 订单未成交（PAPER 市价单停留在 NEW），暂无持仓 → 未打标签 | **已知缺口**：标签需在成交后补 |

**已知缺口**：PAPER 市价单当前停在 NEW（未自动成交），因此 `position_tags` 未写入；待 M4 接成交回调或轮询补标签。

2026-12-04 更正：上述「停在 NEW」不是撮合逻辑的固有限制——PAPER 撮合由独立的 execution-engine 进程异步认领（`runtime/python/tradepulse_runtime/execution_engine`），进程在跑即会成交；当时的冒烟环境多半没有启动该进程（推断）。属误诊，待重验：启动 worker 后重跑。

**未完成**：前端仓位计算器表单（`apps/web/src/features/position`）。

### M1 收尾 · 前端（2026-11-29，提交见下）

**新增**：`features/position`（`types.ts`、`api.ts`、`pages/PositionPage.tsx`）；`App.tsx` 增加 `/position` 路由，`AppShell` 增加「仓位风控」入口。

**能力**：账户选择、标的/权益/杠杆/方向/止损方式（区域或价格）/止盈/周期档/风险等级表单；计算后展示手数、名义、保证金、占用率、敞口、R:R、止损幅度、风险金额 + 逐条校验（通过/拦截/警告）+ 修改建议；保存计划、计划列表（审批/拒绝/执行）、分仓额度表（三层 cap/used/remaining 与锁仓提示）。

**验证**：`tsc -b` 通过、`eslint src/features/position` 通过、既有前端测试 **31 项（30 pass / 1 skip）无回归**；`vite build` 仍受环境 esbuild 临时文件锁影响（既有问题，非本次引入）。

### M1.5 账本（2026-11-29，提交见下）

新增 `GET /api/v1/positions/ledger`：逐笔持仓的层级、标记价、名义、风险金额/比例与按层合计。冒烟：空仓账户返回 `rows=0`、`equity` 正确（HTTP 200）。

### M1.5 加仓规则（2026-11-29，提交见下）

`PyramidRules`：浮盈 ≥1R、最多 2 次、本次 ≤ 前次一半、止损上移至保本、加仓后名义 ≤ 2×权益、敞口 ≤ 等级上限。接口 `POST /positions/add-on-check`。

冒烟：达标用例 6 条检查全过（allowed=true）；浮盈 3 < 1R 时 `ADD_ON_PROFIT` 拦截（allowed=false）。

### M2 流动性/时段闸门（2026-11-29，提交见下）

**V34** `instrument_gates`（`trading_windows` 为 UTC `HH:mm-HH:mm` 逗号列表、`liquidity_enforced`）；`GateEvaluator` 支持跨午夜与非法窗口拒绝；`InstrumentGateService`；接口 `GET /risk/gates`、`PUT /risk/gates/{instrumentId}`；预检新增 `LIQUIDITY_GATE` **blocking** 检查。

冒烟：未配置 → 放行；配置 `00:00-00:01` → `open=false`；预检被 `LIQUIDITY_GATE` 拦截（allowed=false、无 token）；恢复空窗口 → 放行。

**单测**：`PyramidAndGateTest` 9 项（加仓 5 + 闸门 4）+ 既有 32 项 = **41/41 通过**。

## 14. 交付总结（2026-12-04 评审重新评定）

「依据」列说明每个状态对应各自里程碑退出条件（§1/§2/§3/§5/§6/§7）有没有证据。

| 里程碑 | 状态 | 依据 | 说明与证据 |
| --- | --- | --- | --- |
| M1 仓位计算器（后端 + 前端） | 完成 | 退出条件三项中有两项有证据（`LIQ_BUFFER` 冒烟拦截、`mvn-test`/`tsc -b` 绿）；「8 组用例手算一致」**无证据**——手算对照表未随代码入库 | 计算/保存/审批/执行接口 + `/position` 页面；单测 9 项、冒烟 5+5 例。附注：MIN_QTY/MIN_NOTIONAL/CONCENTRATION/CORRELATION 四项校验依赖前端未传的可选入参，实际页面流程不生效 |
| M1.5 分仓与最大安全仓位 | 部分完成 | 退出条件「到顶后新信号只入库不执行」有单测证据（`POSITION_CAP_REACHED`/`ABSOLUTE_CAP_EXCEEDED`）；「账本能回答底仓赚多少、卫星亏多少」**无证据**——账本只冒烟了空仓（rows=0），且同一标的上两层合并为一个持仓、无法区分 | 容量、三层额度、锁仓、加仓、账本。分层额度自本轮起才在预检里生效（`POSITION_CAP` 按 period 归层） |
| M2 风控等级与限额 | 部分完成 | 退出条件「超限订单被拒且给出可执行建议」在三条链路成立（2026-12-04 起直接下单开仓单与信号链路接入同一检查实现 `OrderRiskEvaluator`：直接下单走完整限额评估、信号链路经内部评估接口且失败即不下单；限额矩阵 8 行中 5 行有执行点：单笔风险——无止损价时跳过、单笔名义、单标的敞口、总敞口、单日笔数；日亏损/最大回撤/连亏未执行）；「熔断后只能减仓」在三条链路成立（计划预检、直接下单熔断/冷静期闸门、信号链路熔断/冷静期闸门）；「PAPER 与 LIVE 走同一预检」对限额矩阵成立（同一检查实现） | 限额矩阵、预检令牌、熔断、时段闸门、快照。冷静期无自动触发途径；闸门只做了 UTC 时段窗口（V34 的流动性三列无代码读取） |
| M2.5 额度阶梯 | 完成（2026-12-05 批次 C，§17） | 后端全量 598 个测试通过；升降级判定有单测（`StrategyLadderEvaluatorTest` / `StrategyLadderCheckServiceTest` / `StrategyLadderStateServiceTest` / `StrategyLadderApiTest`） | L0–L3 / HALTED 状态机（V40）、下单校验（仅 SIGNAL + LIVE）、定时先降后升、两个策略阶梯接口与策略页阶梯页签；滑点 / 手续费类条件未执行，近似与缺口见 §17 |
| M3 提醒 MVP | 代码完成，未按退出条件验收 | 退出条件「飞书群 5 分钟内收到三类消息」**未验证**——真实飞书只验证了假 webhook 的失败路径；「限流下不丢消息」未压测；实现是 30 秒数据库轮询，达不到需求 §3.5 的 P95 ≤ 5 秒；重试 3 次（退避 1s/3s），未达需求的 5 次 | 站内信、飞书 webhook、去重聚合、限流重试、熔断联动；单测 4 项、冒烟 7 例 |
| M3.5 图表快照 | 代码完成 | 渲染有单测与接口证据（PNG 200）；「告警卡片带图」未验证——真实飞书应用发图未测，只走了假凭据的错误/降级路径 | 服务端渲染 + 上传链路代码；接口实测 HTTP 200 image/png |
| M4 执行模式与自动执行 | 大部分完成 | 熔断强制降 `MANUAL`、连续 3 次被拒降级、`autoExecuted` 标记已实现（2026-12-05 批次 D，§18；后端全量 618 个测试通过）；验收项「降级事件可查」仍**无证据**——`FORCE_MANUAL` 审计只落库、无查询接口与页面展示；「日报」已于批次 B 实现（§16）；「端到端脚本跑通开仓→越级→熔断→平仓」**无证据**——脚本不存在（§10 已标注） | `execution_modes` + 审计 + auto-execute + 标签对账器 + 执行模式联动（V41）；单测 5 项、冒烟 7 例。`AUTO` 非信号驱动，只是页面自动执行按钮 |
| M5 区域自动落库与权限闸门 | 未开始 | 无任务与证据 | 依赖 SMC 分支 |
| M6 深币实盘与保护止损 | 未开始 | 无任务与证据 | 外部前置结论已更新，见 §12 |

**数据库迁移**：V30（`position_plans`/`position_allocations`/`position_tags`）、V31（`risk_limits`/`risk_limit_items`/`risk_states`/`risk_snapshots`）、V32（`alert_channels`/`alert_rules`/`alert_events`/`alert_cursors`）、V33（`position_plans.order_public_id`）、V34（`instrument_gates`）、V35（`execution_modes`/`execution_audits`）、V36（飞书自建应用列）。

**后端包**：`com.tradepulse.position`（domain/api/service/dto/repo）、`com.tradepulse.alert`（domain/api/service/dto/repo）。

**前端**：`apps/web/src/features/position`（types/api/PositionPage），路由 `/position`，侧边栏「仓位风控」。

**回归**（2026-11-29 记录）：Java 全量 `test-compile` 通过；position/alert 单测 **41/41**（后增至 46/46、54/54）；前端 `tsc -b`、`eslint` 通过，既有测试 **31 项（30 pass / 1 skip）**；`vite build` 受环境 esbuild 临时文件锁影响（既有问题）。

**运行方式**：后端 `SPRING_DATASOURCE_URL=jdbc:postgresql://127.0.0.1:5432/tradepulse` 启动（Flyway 自动到最新版本）；前端 `vite dev` 后访问 `/position`；PAPER 撮合需另起 execution-engine 进程。

### M4 执行模式与自动执行（2026-11-29，提交见下）

**V35** `execution_modes`（账户 × 策略 × 标的，`MANUAL/AUTO/AUTO_LIMITED`）+ `execution_audits`；`ExecutionModeService`（解析优先级：精确 > 策略 > 标的 > 默认 MANUAL；切 AUTO 必须勾选风险声明并留审计）；接口 `GET /execution-modes`、`GET /execution-modes/list`、`PUT /execution-modes`、`POST /position-plans/{id}/auto-execute`；`PositionTagReconciler` 定时（默认 60s）为「有持仓但无标签」的记录补写 `position_tags`，层级按计划周期（POSITION → CORE，其余 → SATELLITE）。

**冒烟**（worktree 独立实例，8081）：

| 场景 | 实测 | 判定 |
| --- | --- | --- |
| 默认模式 | `MANUAL` | 正确 |
| 切 AUTO 未勾风险声明 | 400 `切换到 AUTO / AUTO_LIMITED 前必须勾选风险声明` | 拒绝 |
| 切 AUTO_LIMITED（上限 9,000 / 每日 3） | 生效 | 正确 |
| 短线计划 auto-execute | `EXECUTED`，生成订单 `1d1567ee…` | 通过 |
| 长线（POSITION）auto-execute | 422 `AUTO_NOT_ALLOWED_FOR_PERIOD` | 拒绝 |
| 切回 MANUAL 后 auto-execute | 422 `AUTO_NOT_ALLOWED` | 拒绝 |
| AUTO_LIMITED 单笔名义上限 100 | 422 `RISK_LIMIT_BREACH 超出单笔名义上限` | 拒绝 |

**单测**：`ExecutionModeAndTagTest` 5 项（模式解析/审计校验/标签解析）+ 既有 41 项 = **46/46 通过**。

**已知限制**：PAPER 市价单仍停在 `NEW`（项目现有撮合逻辑），所以对账器要等真实成交链路才会补标签；`AUTO` 的触发仍是「接口调用时判定」，未做后台信号驱动循环。

2026-12-04 更正：「停在 NEW」归因于「项目现有撮合逻辑」有误。撮合由 execution-engine 进程异步认领，进程运行中即会成交；当时观察到的 NEW 停留是冒烟环境未起该进程所致（推断）。待重验：启动 worker 后重跑。

### M4 前端：执行模式面板（2026-11-29，提交见下）

`/position` 页面新增「执行模式（账户 × 标的）」面板：模式下拉（MANUAL / AUTO_LIMITED / AUTO）、单笔名义上限、每日自动笔数、风险声明勾选（非 MANUAL 时必勾）；计划列表在 DRAFT 状态下按当前模式显示「自动执行」按钮。

**验证**：`tsc -b` 通过、`eslint src/features/position` 通过。

### M3 补齐：成交/拒单事件（2026-11-29，提交见下）

`OrderAlertPoller`：按 id 游标增量扫描 `orders`，`FILLED` → `ORDER_FILLED`（INFO）、`REJECTED` 或带拒因 → `ORDER_REJECTED`（WARN），游标持久化在 `alert_cursors`（`orders.last_id`），默认 30 秒一轮。

**验证**：编译通过，既有 46 项单测无回归。**限制**：PAPER 订单当前不自动成交（停在 `NEW`），所以该轮询器要等真实成交链路才会产生事件。

2026-12-04 更正：「停在 `NEW`」并非撮合逻辑缺陷，execution-engine 进程异步认领撮合、在跑即成交；当时应为冒烟环境未启动该进程（推断）。待重验：启动 worker 后重跑。

### M3.5 图表快照（服务端渲染，2026-11-29，提交见下）

`ChartSnapshotService`：Java2D 渲染最近 N 根 K 线（默认 120，上限 400）+ 价格轴网格 + **ENTRY / STOP / TARGET 三条虚线** + 标题（标的、周期、收盘价），输出 900×460 PNG；空数据返回 404。绘制输入与实体解耦（`Bar` 记录），便于单测。

接口：`GET /api/v1/chart-snapshots?instrumentId=&interval=&bars=&entry=&stop=&target=`（`image/png`）。

飞书链路：`FeishuAppClient.sendCard(config, text, imageKey)` 支持卡片内嵌图片；`AlertDispatcher` 对 `FEISHU_APP` 渠道会从事件载荷提取 `instrumentId/interval` → 渲染 PNG → 上传拿 `image_key` → 带图卡片；任一步失败**退化为纯文本卡片**。`SignalAlertPoller` / `OrderAlertPoller` 的 payload 已补 `instrumentId`。

**验证**：单测 54/54（新增快照 4 项：PNG 魔数、价格映射单调、平盘不除零、空数据拒绝）；接口实测 `HTTP 200 image/png 13,501 bytes`，前 4 字节 `89 50 4E 47`，人工查看图形正确（K 线 + 三条线 + 轴标签）。

**限制**：真正带图投递需要飞书自建应用的 App ID/Secret 与群 `chat_id`；目前用假凭据只验证了错误处理与降级路径。

## 15. 2026-12-04 评审修订

### 15.1 本轮实施内容

**J1 等级口径与预检强化（已实施并验收；`com.tradepulse.position` 包 + `apps/web/src/features/position`）**

1. 风险等级按「本单成交后」的账户状态计算：成交后敞口 =（已用名义 + 本单名义）/ 权益；成交后保证金占用 =（已用名义 / 账户分仓配置杠杆 + 本单保证金）/ 权益；本单风险占比（未提供 `stop` 时视为不构成约束）。账户分仓配置里的 `riskTier` 是上限。请求 `riskLevel` 可省略；给了就必须不比计算等级更宽，否则 400 `VALIDATION_ERROR`。生效等级 = 计算等级、请求等级、账户上限三者取最严，所有限额按生效等级取值。`GET /risk/level` 改为同一口径，响应字段：`riskTier`（生效等级）、`equity`、`marginUsagePct`（口径：已用名义 /（配置杠杆 × 权益）× 100）、`exposureMultiple`、`computedTier`（计算等级）。
   涉及：`RiskLevelEvaluator`、`RiskTier`、`RiskPrecheckService`、`RiskController`、`RiskViews`。
2. `PUT /risk/limits`：覆盖只能比上级更严——USER 的上级是系统默认，ACCOUNT 的上级是「系统默认 ← 用户覆盖」合并结果；三档值都不得大于上级同档，`low ≤ medium ≤ high` 且为正数，action 必须与上级相同，未知键拒绝；违反返回 422 `RISK_LIMIT_BREACH` 并写明键、档位、给定值、上级上限。整体替换语义不变。涉及：`RiskLimits`、`RiskLimitService`、`RiskLimitsOverrideTest`。
3. 预检新增两条阻断检查：`INSTRUMENT_EXPOSURE_LIMIT`、`TOTAL_EXPOSURE_LIMIT`（成交后口径，取生效等级的 `MAX_INSTRUMENT_EXPOSURE`、`MAX_TOTAL_EXPOSURE`）。涉及：`RiskPrecheckService`。
4. 预检请求新增可选字段 `period`：`POSITION` → 底仓（CORE），其余 → 卫星（SATELLITE），未传按卫星；分层额度不足时 `POSITION_CAP` 不通过，detail 含 `LAYER_CAP_EXCEEDED`。涉及：`PrecheckRequest`。
5. 预检的 `leverage` 必须是 1–10 的整数，否则 400 `VALIDATION_ERROR`（message「leverage 必须在 1–10 之间」）。
6. 预检令牌绑定标的、方向、数量、入场价；执行时逐项核对，不一致返回 400 `ORDER_TOKEN_INVALID`；令牌消费为原子操作，一个令牌只能成功消费一次；签发时清理过期令牌。涉及：`OrderTokenStore`。
7. 执行计划时重新读取风控状态，熔断或冷静期内返回 422 `RISK_LIMIT_BREACH`；计划保存的结论 `allowed` 不为 true 时，审批返回 409 `CONFLICT`，执行与自动执行返回 422 `RISK_LIMIT_BREACH`。涉及：`PositionPlanService`。
8. 自动执行的内部预检传入计划的 `period`，不传 `riskLevel`。
9. 前端执行计划时的预检参数改为取计划里保存的入场价、杠杆、周期档和所属账户。涉及：`features/position`。

**P 信号链路风控闸门（已实施；Python）**

两条信号链路（普通信号与 book 信号）在生成订单之前读取 `risk_states`：账户已熔断，或冷静期未结束（与数据库时钟比较），则不生成订单，记一条 info 日志，信号记录本身不变；PAPER 与 LIVE 都适用。表不存在（迁移 V31 尚未执行）时视为未熔断继续原流程，只告警一次；表是否存在的探测（`db.load_risk_block`，用 `to_regclass`）不回滚调用方事务，只缓存「表存在」的结果。实现位置：`db.py` 的 `load_risk_block`、`signal_flow.py` 的 `_risk_block_reason`，在 `handle_signal` 与 `handle_book_signal` 两处生成订单之前调用。新增测试 `runtime/python/tests/test_execution_signal_flow.py` 15 个用例。

**J2 直接下单闸门（已完成并验收）**

新接口 `com.tradepulse.paper.support.OrderOpeningGate`，实现 `com.tradepulse.position.service.KillSwitchOrderOpeningGate`（只依赖 `RiskStateRepository` 与 `PositionRepository`），接入点 `PaperService.createOrder`——覆盖 `POST /api/v1/paper/orders` 及所有经过该方法的路径。行为：账户未熔断且不在冷静期时直接放行（不查持仓）；BUY 视为开仓；SELL 数量不超过持有量视为减仓、否则视为开仓；已熔断时开仓返回 422 `RISK_LIMIT_BREACH`（「账户已熔断：<原因>，只允许减仓」），冷静期内开仓返回 422（「账户处于冷静期至 <时间>，禁止开新仓」）；减仓放行；同一 `clientOrderId` 的幂等重放仍返回已有订单。PAPER 与 LIVE 都适用。测试：`KillSwitchOrderOpeningGateTest` 10 个单测；`PaperApiTest` 新增 2 个集成用例（熔断后 BUY 422 且不产生订单、减仓 SELL 放行、RESET 后恢复；冷静期同理）。

**注意覆盖范围（2026-12-04 已由 J4/P2 收敛）**：J2 与 P 原本只覆盖熔断与冷静期，限额矩阵、分仓硬顶、时段闸门当时只在计划执行链路生效；直接下单与信号链路的接入见下文 J4（直接下单 + 内部评估接口）与 P2（信号链路）。

**J3 告警渠道密钥加密（已完成并验收）**

新增 `com.tradepulse.alert.service.AlertChannelCrypto`（存储格式 `enc:v1:<SecretCrypto.seal 结果>`，AES-GCM；不带前缀的存量明文读取时原样返回）与 `com.tradepulse.alert.service.AlertChannelConfigMigrator`（应用启动（`ApplicationReadyEvent`）后一次性加密存量明文行，幂等，日志只记条数与渠道 `publicId`/`kind`，密钥不写日志）。改动：`AlertConfigService` 创建与更新时加密；`AlertDispatcher` 投递前按渠道解密，解密失败按该渠道投递失败处理并继续；`AlertController` 列表脱敏基于解密后的内容，解密失败显示「***（配置无法解密）」。列类型是 TEXT，不需要数据库迁移。V32 建表注释里「上线前需加密」至此落实。测试：`AlertChannelCryptoTest` 8 个单测；`AlertChannelConfigEncryptionApiTest` 3 个集成用例；既有 `RateAndFeishuTest`、`FeishuAppClientTest`、`ChartSnapshotServiceTest` 保持通过。**验证口径注意**：J3 的集成用例是在运行中的 Spring 上下文里直接调用迁移方法验证的，未通过真实启动事件触发——「启动时自动迁移」只验证了方法逻辑，未端到端验证启动钩子。

**J4 限额矩阵接入直接下单与内部评估接口（2026-12-04 完成并验收；Java）**

单一检查实现 `position/service/OrderRiskEvaluator`：预检接口 `POST /api/v1/risk/precheck`、直接下单、内部评估接口 `POST /internal/v1/risk/evaluate` 三处共用同一检查序列；开仓/减仓判定只有 `position/domain/OrderDirection` 一份（BUY 开仓；SELL 数量 ≤ 持有量视为减仓，否则开仓）。直接下单（`PaperService.createOrder`，覆盖 `POST /api/v1/paper/orders` 与 Agent 建单工具）：幂等命中先于一切风控；熔断/冷静期闸门保持原样（消息不变）；其后对**开仓单**执行完整评估（source = DIRECT），减仓单不评估、直接放行；PAPER 与 LIVE 都适用，LIVE 原有的 legacy `risk_rules` 检查保留。上下文缺省口径：无止损价 → 跳过单笔风险校验；杠杆取账户分仓配置；周期档缺省 → 卫星层（SATELLITE）。不通过 → 422 `RISK_LIMIT_BREACH`，message 为各失败项 `code detail` 用「; 」连接（实测样例：`EXPOSURE_LIMIT 单笔敞口 250.0x > 上限 1.0x（MEDIUM）; INSTRUMENT_EXPOSURE_LIMIT 标的敞口 250.0x > 上限 1.0x（MEDIUM）; TOTAL_EXPOSURE_LIMIT 总敞口 250.0x > 上限 2.0x（MEDIUM）; POSITION_CAP 分仓硬顶拦截：ABSOLUTE_CAP_EXCEEDED（已用 0.0 / 上限 8000.0）`）。权益不为正（0 或负）→ 422「账户权益不为正，禁止开仓」，三条路径一致。快照：只有跑了评估才写 `risk_snapshots`（减仓不写）；直接下单被拒时快照以独立事务落库（allowed=false 留痕在 422 之后仍在）；payload 带 `source`（PLAN / DIRECT）。计划单：`PositionPlanService.execute` 把计划的 stop / leverage / period 作为上下文传入（source = PLAN），不会被缺省口径误拒。内部评估接口（`InternalRiskController`）：`SecurityConfig` permitAll，控制器校验请求头 `X-Internal-Token`，与配置 `tradepulse.internal-token`（环境变量 `TRADEPULSE_INTERNAL_TOKEN`）常量时间比较；服务端未配置令牌 → 404，头缺失或不符 → 401，参数非法 → 400 `VALIDATION_ERROR`，账户不存在 → 404，权益不为正 → 422；请求体含 `accountId`（accounts.id 数字）、`instrumentId`、`side`、`qty`、`price`、`stop`、`leverage`、`period`、`source`（缺省 DIRECT）；响应 200 含 `allowed`/`reducing`/`riskTier`/`equity`/`notional`/`margin`/`marginUsagePct`/`exposureMultiple`/`riskPct`/`checks`/`suggestions`（数值为字符串，无止损时 `riskPct` 为 null；减仓单 `allowed=true`、`reducing=true`、`checks=[]`、指标可为 null）；source = SIGNAL 不写快照。Java 新增 28 个测试。

**P2 信号链路接入限额矩阵（2026-12-04 完成并验收；Python 执行引擎）**

新模块 `execution_engine/risk_api.py`。环境变量：`TRADEPULSE_INTERNAL_TOKEN`（必填，空视为未配置）、`TRADEPULSE_RISK_API_BASE_URL`（默认 `http://127.0.0.1:8080`）、`TRADEPULSE_RISK_API_TIMEOUT_SEC`（默认 3.0）、`TRADEPULSE_RISK_RECHECK_SEC`（节流窗口，默认 60）。`signal_flow.py` 普通信号与 book 信号在生成订单前（数据库熔断/冷静期闸门之后）调用内部评估接口：不通过，或评估不可用（未配置、连接失败、超时、401/404/5xx、响应不合法）→ 不生成订单、信号记录不变、不向外抛异常——**失败即不下单**；接口返回 422 按「明确拒绝」处理。PAPER 与 LIVE 都适用。节流与日志：待处理信号的选取条件是「一小时内没有对应订单」，被拦的信号每轮都会被重新选取，所以按 client_order_id 缓存被拦结论 60 秒；限额拦截 → 每信号每窗口一条 warning；未配置或不可用 → 全局每窗口一条 error；熔断/冷静期的跳过日志同样改为每信号每窗口一条 info。信号订单没有止损价和周期档，按缺省口径评估（跳过单笔风险、归卫星层）：默认分仓配置下卫星层额度约相当于权益 24% 的名义值，信号订单规模受此约束；被风控拦下的信号目前没有告警事件，只有执行引擎日志。冒烟脚本 `smoke_p3_paper_signal.py` 的账户现金配比由 2 倍改为 10 倍（否则订单占权益 50%，必然被卫星层额度拦下），它与 `smoke_p2_signal.py` 的说明都补了令牌要求。Python 新增 53 个测试，全量 596 通过 5 跳过。**部署前提**：后端与执行引擎配置同一个 `TRADEPULSE_INTERNAL_TOKEN`；执行引擎未配置时报错并暂停信号下单。**端到端验证**（临时环境：本地临时数据库 + 真实后端 + 执行引擎真实代码）覆盖三种场景：直接下单（小单 201、大单 422 且快照落库）、内部接口（401 / 放行 / 拒绝 / 权益为零拒绝）、信号链路（未配令牌、后端不可达、正常）。
**2026-12-05 批次 A 更新（提交 `f9cb606`、`b275942`）**：本段「被风控拦下的信号目前没有告警事件」已补齐——内部评估接口 source = SIGNAL 被拒时发告警事件（`SignalBlockAlertService`，失败项含 `LIQUIDITY_GATE` → `LIQUIDITY_GATE_TRIGGERED`，否则 `RISK_LIMIT_BREACH`，均 WARN，60 分钟节流）；风控评估请求新增 `clientOrderId` / `strategyId` / `mode` / `interval`（后端接收：`clientOrderId` 用于告警节流、`interval` 随告警 payload 下发）；Python 全量更新为 597 通过 / 5 跳过。详见 §16。

**J5 EMAIL / SMS 停止新增（2026-12-04 完成并验收；Java + 前端）**

用户确认执行「从可配置类型里去掉」而不是补投递实现（后者需要先确定短信服务商与邮件服务器等配置）。`alert/support/AlertChannelKinds` 是类型单一事实来源：只有 FEISHU_WEBHOOK / FEISHU_APP / WECOM_GROUP 有投递实现。创建渠道 `POST /api/v1/alert-channels`：kind 为 EMAIL / SMS → 400 `VALIDATION_ERROR`，message「渠道类型仅支持 FEISHU_WEBHOOK / FEISHU_APP / WECOM_GROUP（EMAIL / SMS 暂无投递实现，已停止新增）」；创建成功仍返回 200。修改渠道 PATCH：带非空且不支持的 kind → 400；支持的 kind 行为不变（不修改渠道类型）。列表视图新增 `supported` 字段：存量 EMAIL / SMS 行可读（kind 原样、`supported=false`）；被规则选中或测试发送时兜底失败，note 为「渠道类型 <kind> 暂无投递实现，请改用飞书或企业微信渠道」。数据库 CHECK 约束保持五类，未加迁移（收窄约束时 PostgreSQL 会校验存量行，库里已有 EMAIL / SMS 记录会让迁移失败）。前端：`ChannelKind` 收窄为三类；列表用中文名显示；不支持的行显示「<kind>（暂无投递实现）」并禁用「测试」按钮。新增 14 个测试。

**测试数量（主会话独立复跑）**

- Maven：position 包单测 **75 个全部通过**。其中新增 `RiskPrecheckServiceTest` 7、`PositionPlanServiceTest` 7、`RiskTierTest` 7、`RiskLimitsOverrideTest` 6；`OrderTokenStoreTest` 增加 4 个（共 7）；`RiskLevelEvaluatorTest` 增加 2 个（共 6）。
- 前端：`npx tsc -b` 与 `npx eslint src/features/position` 通过。
- Python：`cd runtime/python && .venv/bin/python -m pytest -q tests`——**543 通过、5 跳过、0 失败**（跳过的是需要 PG_DSN 的集成用例）；本轮新增 15 个用例。
- 汇总验证命令（本轮选定范围 132 个测试全部通过，含 Testcontainers 集成用例）：
  `mvn -pl tradepulse-bootstrap "-Dtest=Position*Test,Risk*Test,Zone*Test,Allocation*Test,Pyramid*Test,OrderToken*Test,ExecutionMode*Test,Alert*Test,Rate*Test,Feishu*Test,ChartSnapshot*Test,KillSwitch*Test,Paper*Test" test`
- 全量回归（主会话复跑，单 JVM）：`mvn -pl tradepulse-bootstrap -DargLine="-Dspring.test.context.cache.maxSize=8" test`——**433 个测试全部通过**（96 个测试类，0 失败、0 报错、0 跳过）。
- 全量回归的前提：本机的测试库是 Testcontainers 临时容器，`max_connections` 为默认 100；52 个 `@SpringBootTest` 类对应多个不同的 Spring 上下文（24 个带类级 `properties`），每个上下文一个默认 10 连接的连接池，直接跑全量会在中途报 `FATAL: sorry, too many clients already`（仓库既有记录：`pir/2026-11-27-001-indicator-strategy-chart/evidence/environment.md` 第 44 行，开发者本机把上限调到 300）。`cache.maxSize=8` 让旧上下文及时关闭释放连接（实测连接数 86），不改任何仓库文件。本轮没有新增独立的 Spring 上下文。
- 含 J4 / P2 / J5 的最终复跑（2026-12-05，主会话）：后端全量 **475 个测试全部通过**（103 个测试类，0 失败、0 报错、0 跳过；在 433 的基础上 J4 新增 28、J5 新增 14）；Python 全量 **596 通过、5 跳过**（在 543 的基础上 P2 新增 53）；`npx tsc -b` 通过，`npm run lint` 0 error / 13 条既有 warning。信号冒烟脚本 `smoke_p3_paper_signal.py` 在临时环境（本地临时数据库 + 真实后端）完整跑到 `SMOKE OK FILLED`。
- 批次 A / 批次 B 之后（2026-12-05，提交与验证明细见 §16）：后端全量 507 通过（批次 A）→ **552 通过**（批次 B，0 失败 / 0 错误 / 0 跳过）；Python 597 通过 / 5 跳过（批次 A）；`npx tsc -b` 0 错误、`npm run lint` 0 错误（13 条既有警告）。

### 15.2 与设计不符、本轮未修

以下事实以代码为准（2026-12-04 评审核实；2026-12-05 批次 A / 批次 B / 批次 C 更新）。原 #2「计划状态不过期、不回退」、#3「无审批人字段」、#20「被拦信号无告警事件」已修复并移出本表（见 §16）；原 #4 的「日报」、#14 的事件缺口、#15 的重试次数已（部分）完成，行内更新；其余条目编号相应前移：

| # | 差距 | 说明 |
| --- | --- | --- |
| 1 | PAPER 引擎现货口径 | 买入要全额现金、卖出必须有持仓（不能做空）、手续费 0（`runtime/python/.../execution_engine/matching.py`）；市价单按订单自带价格成交、不取行情（`engine.py`，计划执行传计划入场价）；限价单按最新 K 线收盘价触发并按收盘价成交 |
| 2 | 执行模式联动的残余缺口 | 「熔断自动降级 MANUAL」「连续被拒自动降级」「`autoExecuted=true` 标记」已于 2026-12-05 批次 D 实现（§18）；仍存——强制降级覆盖用户配置的 AUTO / AUTO_LIMITED 且 RESET 后不恢复、连拒计数只在进程内存（重启清零、多实例各算各的）、`FORCE_MANUAL` 审计无查询接口与展示；「日报」已于 2026-12-05 实现（§16） |
| 3 | AUTO 非信号驱动 | 只是页面上的自动执行按钮，计划不关联策略或信号；`execution_modes` 的「策略」维度未被使用 |
| 4 | execution_mode 同名异义 | 策略/订阅的 `execution_json.mode`（OFF/PAPER/LIVE，驱动信号自动下单）与 book 的 `execution_mode`（PAPER/LIVE）——两者与 `execution_modes` 表（MANUAL/AUTO/AUTO_LIMITED）同名异义，文档此前未提及前者；需求 §6.2 表中「L1（`AUTO_LIMITED` 默认档）」与执行模式表同样没有联动（2026-12-05 批次 C 复核，见 §17） |
| 5 | 前端不传的可选校验入参 | MIN_QTY / MIN_NOTIONAL 仅在请求带 `minQty`/`minNotional` 才检查；CONCENTRATION / CORRELATION 仅在请求带 `existingInstrumentNotional`/`correlatedNotional` 才评估；前端页面这些字段都不传，实际页面流程不生效 |
| 6 | 暴露数据库 Long id | 风控快照响应里的 `id`、账本行里的 `positionId` |
| 7 | Idempotency-Key 未实现 | 计划执行用 `clientOrderId = plan-<publicId>` 天然幂等；通用写操作幂等头未实现 |
| 8 | STOP_DISTANCE_DEVIATION 无二次确认 | 只产警告，没有二次确认机制 |
| 9 | 止损模式与接针 | PRICE、ZONE 已实现（ZONE 必须给 `zoneTop`/`zoneBottom`，不是 `zonePublicId`）；WITH_STOP 被当成普通 PRICE 处理、无接针约束；NO_STOP 直接 400；§4.12 接针整节未实现 |
| 10 | 维持保证金率固定 | `SizingInput.DEFAULT_MAINTENANCE_MARGIN_RATE = 0.5%`，无分档；止损幅度上限 L=2 → 29.7%、L=5 → 11.7%、L=10 → 5.7% |
| 11 | 闸门只有时段 | 仅 UTC 时段窗口生效；`instrument_gates` 的 `min_turnover_ratio`/`max_spread_ratio`/`min_depth_multiple` 三列无任何代码读取；无星期或日历字段，表达不了「每周 5 天」 |
| 12 | 事件类型缺口（2026-12-05 更新） | 已有产生点：SIGNAL_CREATED、ORDER_FILLED、ORDER_REJECTED、RISK_LIMIT_BREACH（熔断触发与距强平缓冲）、SL_TP_TRIGGERED、RISK_LEVEL_CHANGED、DRAWDOWN_ALERT、DAILY_REPORT、LIQUIDITY_GATE_TRIGGERED（信号被拦时，见 §16）、LADDER_PROMOTED / LADDER_DEMOTED（策略阶梯晋级 / 降级，见 §17）；仍无产生点：ORDER_SUBMITTED、POSITION_CAP_REACHED、PERMISSION_CHANGED、DIRECTION_VETOED、REVERSAL_WATCH |
| 13 | 告警时延（2026-12-05 更新） | 事件来源是数据库轮询（30 秒），不是 pg_notify，P95 ≤ 5 秒未达；重试已于 2026-12-05 改为 5 次（1s/3s/9s 封顶，与需求 A7 对齐）；`OrderAlertPoller` 每个订单只观察一次，之后的状态变化不再触发订单告警 |
| 14 | 告警渠道类型 | 已于 2026-12-04 收敛（见 §15.1 J5）：可配置类型收窄为三类 FEISHU_WEBHOOK / FEISHU_APP / WECOM_GROUP（`AlertChannelKinds`）；EMAIL / SMS 停止新增（创建 400），存量行可读（`supported=false`）但投递与测试发送兜底失败；CHECK 约束仍五类、未加迁移 |
| 15 | zones / permissions 未实现 | `zones`、`permission_states`、`regime_snapshots` 表未建，两组接口不存在；`risk_rules` 未扩展，新旧两套并存 |
| 16 | 对账器扫描上限 | `PositionTagReconciler` 每轮只扫前 200 条持仓 |
| 17 | 信号订单按缺省口径评估 | 信号订单没有止损价与周期档——跳过单笔风险校验、归卫星层（SATELLITE），默认配置下卫星层额度约相当于权益 24% 的名义值（2026-12-04 接入限额矩阵时引入的已知口径，见 §15.1 P2） |
| 18 | 风控服务不可用时信号下单暂停 | 执行引擎未配置 `TRADEPULSE_INTERNAL_TOKEN` 或内部评估接口不可用（连接失败/超时/401/404/5xx/响应不合法）时不生成订单——失败即不下单 |

### 15.3 需求章节 → 计划任务追溯（未排期项）

| 需求章节 | 计划任务 | 状态 |
| --- | --- | --- |
| §4.12 深结构接针（两种止损模式、48h 有效期、同区域 1 笔、额度预占） | 无 | 未排期：没有挂单生命周期与额度预占的任何任务 |
| §4.12.5 watchdog（无止损单的平台侧强平兜底） | 无 | 未排期：没有浮亏监控任务 |
| §4.9.4–4.9.8 失效判定、触发动作、分批止盈、多区域冲突 | 无 | 未排期：区域状态机与 `zones` 表未建，无从谈起 |
| §4.11.6 反向单额度与卫星连亏暂停 | 无 | 未排期：账本区分不了同一标的两层，反向单与连亏统计无落点 |
| §5.4 日亏损 / 最大回撤 / 连亏的自动熔断与冷静期 | §16 批次 A | 已实现（2026-12-05，提交 `f9cb606`）：`RiskBreachDetector` / `AccountRiskTracker` / `ClosedTradeCalculator` 自动触发熔断与冷静期；kill-switch 新增 COOLDOWN，RESET 对齐水位 |
| §6.2 新策略额度阶梯（L0–L3 / HALTED 状态机、下单校验与升降级判定） | §17 批次 C | 已实现（2026-12-05，提交待做）：`strategy/ladder` 包 + `StrategyLadderController`；滑点 / 手续费类条件未执行，近似口径见 §17 |
| §6.1 第 4 条 `autoExecuted=true` 标记 / 第 5 条熔断强制降级 / 第 6 条连拒降级 | §18 批次 D | 已实现（2026-12-05，提交待做，迁移 V41）：`PaperService` / `PositionPlanService` / `RiskStateService` / `ExecutionModeGuard` / `KillSwitchExecutionModeListener` / `AutoExecuteRejectionTracker` |
| §5.6 波动率分级（volMultiplier 等） | 无 | 未排期：设计 §5.5 的 `volMultiplier` 在代码里没有对应入参 |
| §5.7 成交额 / 价差 / 深度 / 3σ 冷却 / 开收盘降敞口 | 无 | 未排期：V34 已建三列流动性阈值但无代码读取，也无星期/日历字段 |

### 15.4 后续决策记录（2026-12-04）

- **额度阶梯准入**：用户确认采纳默认建议——L0→L1 人工确认进入，不以 PAPER 笔数为门槛；L1 起为小额实盘，L1→L2、L2→L3 的晋升样本只认实盘成交。M2.5 的前置阻塞解除，实现未开始。需求 §6.3、§10 第 11 条与设计 §5.3.1 已同步。
- **限额矩阵接入直接下单与信号链路**：用户确认执行（2026-12-04）。直接下单对开仓单、信号链路经内部评估接口接入同一检查实现 `OrderRiskEvaluator`；信号订单按缺省口径评估（无止损、归卫星层）、失败即不下单。结果见 §15.1 J4 / P2。
- **EMAIL / SMS 渠道**：用户确认执行（2026-12-04），采用「从可配置类型里去掉」而不是补投递实现（后者需要先确定短信服务商与邮件服务器等配置）。结果见 §15.1 J5。

---

## 16. 2026-12-05 实施：批次 A / 批次 B

**批次 A · 后端（提交 `f9cb606`）与执行引擎（提交 `b275942`）**

1. 三项账户级限额生效：下单评估唯一入口 `OrderRiskEvaluator.evaluateCore` 在 `ORDERS_PER_DAY` 之后先 `AccountRiskTracker.observe` 更新 `risk_states` 水位（权益峰值 / 当日基线 / `last_risk_tier`；迁移 V38；UTC 新的一天把当日基线重置为当前权益），再 `RiskBreachDetector.detect`：日亏损（按等级 2% / 4% / 8%）与最大回撤（10% / 20% / 30%）**严格超过**上限自动触发熔断（只允许减仓、需人工 RESET）；连亏笔数 ≥ 上限（2 / 3 / 5 笔，只统计 `streak_reset_at` 之后的平仓，FIFO 口径 `ClosedTradeCalculator`）自动强制冷静期至「最近一笔亏损 + `tradepulse.risk.cooldown-minutes`（默认 240）」。亏损只用**已实现盈亏**（FIFO 平仓记录；PAPER 手续费为 0、`fills` 表没有已实现盈亏字段），不含浮动亏损。
2. 熔断接口 `RiskController` 动作为 `TRIGGER` / `RESET` / `COOLDOWN`（`COOLDOWN` 带 `minutes`，1–10080，缺省 240）；`RESET` 同时把峰值、当日基线对齐当前权益并把连亏起点置为当前时间（否则 RESET 后下一次评估会立刻复触）。风控状态的读取与写入改为独立事务（REQUIRES_NEW）：下单因被拒回滚时，触发的熔断 / 冷静期与水位不丢。
3. 信号订单被拦告警 `SignalBlockAlertService`：内部评估接口（source = SIGNAL）被拒时发一条告警事件——失败项含 `LIQUIDITY_GATE` → `LIQUIDITY_GATE_TRIGGERED`（WARN），否则 `RISK_LIMIT_BREACH`（WARN）；eventKey `risk-block:{accountId}:{clientOrderId；为空时 instrumentId@分钟}:{失败项指纹}`（SHA-256 前 16 位十六进制），60 分钟进程内节流；直接下单 / 计划单被拒不发事件（调用方当场拿到 422）。
4. 告警投递重试 `AlertDispatcher.MAX_ATTEMPTS` 3 → 5（对齐需求 A7，退避 1s/3s/9s、9s 封顶）。
5. 执行引擎：风控评估请求带上 `clientOrderId` / `strategyId` / `mode` / `interval`（后端接收：`clientOrderId` 用于告警节流、`interval` 随告警 payload；`strategyId` 与 `mode` 本批只接收、不参与评估）。

**批次 B · 后端（提交 `9aca82f`）与前端（提交 `30f5cf1`）**

1. 持仓中监控 `PositionRiskMonitor`（`@Scheduled`，`tradepulse.position.monitor-millis` 默认 30000）：遍历有持仓的账户，单个账户出错不影响其它账户。当前风险等级按成交后口径（已用名义、本单名义 0）与账户等级上限取严，与上次观察值（`last_risk_tier`）不同 → `RISK_LEVEL_CHANGED`（升到 HIGH 为 CRITICAL，其余 WARN；首次观察不算变化）；三项限额走同一个 `RiskBreachDetector`（评估链路与监控链路行为一致），日亏损 / 回撤超限统一发 `DRAWDOWN_ALERT`（CRITICAL）且**只在熔断新触发时发一次**；连亏 → 冷静期（沿用 `RiskStateService` 的 WARN 事件）；止损 / 止盈取该账户该标的最近一次 EXECUTED 计划 `input` 的 `stop` / `target` / `side` 与标记价比较（多头：现价 ≤ 止损 / ≥ 止盈，空头对称）→ `SL_TP_TRIGGERED`（WARN，正文明确「本系统不会自动平仓，请及时处理」；payload 带 `instrumentId`、`interval`（SCALP→5m、INTRADAY→1h、SWING→4h、POSITION→1d，取不到按 1h）、`planPublicId`、`kind`）；距强平缓冲仅 LIVE 账户且分仓杠杆 > 1，不利变动 ≥ 80% ×（1/杠杆 − 0.5%）→ `RISK_LIMIT_BREACH`（CRITICAL）。事件级去重用结构化键（账户、标的、范围、类型）：条件持续期间同一类型只报一次，条件消失 / 换计划 / 持仓清空后清除。
2. 每日报告 `DailyReportJob`（cron `tradepulse.position.daily-report-cron` 默认 `0 10 0 * * *`，时区 UTC）：对昨日（UTC）创建过订单的账户各发一条 `DAILY_REPORT`（INFO；eventKey `daily-report:{accountId}:{yyyy-MM-dd}`）：昨日平仓笔数 / 胜 / 负 / 已实现盈亏（FIFO，按 closedAt 落在昨日）、昨日订单数、当前权益、当前持仓数；没有订单的账户不发。
3. 计划生命周期（迁移 V39）：`position_plans` 新增 `approved_by`、`approved_at`、`execution_note`；`approve` 与 `auto-execute` 把 DRAFT 升为 APPROVED 时记录审批人与审批时间，并写 `expires_at = 审批时间 + tradepulse.position.plan-ttl-hours`（默认 24；存量计划 `expires_at` 为空视为不过期）；`execute` 遇到已过期的 APPROVED 计划：状态置为 EXPIRED（独立事务），返回 409 `CONFLICT`「计划已过期（审批后 24 小时内有效），请重新计算并审批」；过期扫描 `PositionPlanReconciler.expirePlans`（`tradepulse.position.plan-expire-scan-millis` 默认 300000，每批 200）；订单回退核对 `reconcileOrders`（`tradepulse.position.plan-order-reconcile-millis` 默认 30000，最近 7 天的 EXECUTED 计划，键集分页 + 订单批量查询）：订单 REJECTED / CANCELLED → 写 `execution_note`「订单被拒：<原因>；已回退为待执行，需重新预检」，状态回退为 APPROVED（已过期则 EXPIRED），离开 EXECUTED 后不再命中。`PlanViews.Plan` 新增 `expiresAt`、`approvedBy`、`approvedAt`、`executionNote`。
4. 前端：计划列表对已审批行显示「有效至」、审批人与审批时间，`executionNote` 非空时显示在状态下方；告警页新增事件类型中文名映射，规则配置补 `DRAWDOWN_ALERT / RISK_LEVEL_CHANGED / SL_TP_TRIGGERED / DAILY_REPORT / LIQUIDITY_GATE_TRIGGERED`。

**追溯（实现类 → 测试类）**

| 功能 | 实现类 | 测试类 |
| --- | --- | --- |
| 三项限额与自动触发（批次 A） | `position/service/RiskBreachDetector`、`position/service/AccountRiskTracker`、`position/domain/ClosedTradeCalculator`、`position/service/RiskStateService` | `RiskBreachDetectorTest`、`RiskStateServiceCooldownTest`、`domain/ClosedTradeCalculatorTest`、`PositionOrderRiskEvaluatorTest`、`PaperApiTest`、`InternalRiskEvaluateTokenApiTest` |
| 信号被拦告警（批次 A） | `position/service/SignalBlockAlertService` | `InternalRiskEvaluateTokenApiTest` |
| 持仓中监控（批次 B） | `position/service/PositionRiskMonitor` | `PositionRiskMonitorTest` |
| 每日报告（批次 B） | `position/service/DailyReportJob` | `DailyReportJobTest` |
| 计划生命周期（批次 B） | `position/service/PositionPlanService`、`position/service/PositionPlanReconciler`、`position/dto/response/PlanViews` | `PositionPlanLifecycleApiTest`、`PositionPlanReconcilerTest`、`PositionPlanServiceTest` |

**验证（主会话复跑）**

- 后端全量：批次 A 后 507 个测试通过（新增 32 个）；批次 B 后 **552 个测试全部通过**（0 失败 / 0 错误 / 0 跳过）。
- Python：批次 A 后 **597 通过 / 5 跳过**（新增 1 个）。
- 前端：`npx tsc -b` 0 错误；`npm run lint` 0 错误（13 条既有警告，无新增）。

**已知缺口（如实记录）**

- 止损止盈**只告警不自动平仓**；只有「由计划执行建出的持仓」才有止损 / 止盈可监控（持仓表没有止损字段；信号建仓且没有 EXECUTED 计划的持仓不在监控范围）。
- 日亏损 / 回撤基于已实现盈亏 + 当前标记价权益，标记价取 K 线最新收盘（1d → 1h），监控周期 30 秒，存在检测延迟；没有权益历史表。
- 没有手续费 / 滑点数据，盈亏口径不含费用。
- 定时任务（监控 / 日报 / 过期扫描 / 回退核对）按单实例设计（没有分布式锁），不要多实例部署。
- 执行模式第 4 / 5 / 6 条（`autoExecuted=true` 标记、熔断强制降级为 MANUAL、连拒降级）已于同日批次 D 实施并验收，见 §18。
- 批次 C（策略阶梯 L0–L3）已于同日另行实施并验收，见 §17。

---

## 17. 2026-12-05 实施：批次 C 策略额度阶梯

**范围**：需求 §6.2 的 L0–L3 / HALTED 阶梯落地（提交待做；批次 A / 批次 B 见 §16，评审修订见 §15）。

1. 迁移 V40（`V40__strategy_ladder.sql`）：`strategy_ladder_states`（`strategy_id` 主键 → `strategies(id)` ON DELETE CASCADE，一行一策略、惰性创建默认 L0；`level` CHECK L0/L1/L2/L3/HALTED、`entered_at`、`consecutive_demotions`、`consecutive_blocks`、`attempts`、`blocks`、`last_demoted_at`、`confirmed_by` → `users(id)`、`confirmed_at`、`note`、`updated_at`）；`strategy_ladder_events`（`from_level` / `to_level` / `reason` / `detail` JSONB / `created_at`）；索引 `idx_orders_strategy_mode_created ON orders (strategy_id, mode, created_at)`。
2. 下单校验（仅 `source = SIGNAL` 且 `mode = LIVE`）：`OrderRiskEvaluationRequest` 由 8 分量扩为 10 分量（`strategyId` / `mode`，保留 8 分量兼容构造），`InternalRiskController` 透传；`OrderRiskEvaluator.evaluateCore` 在 `LIQUIDITY_GATE` 之后追加 `appendLadderChecks`——`LADDER_LIVE_GATE`（组合信号无 `strategyId` 默认拒绝，`tradepulse.ladder.allow-book-live=true` 放行；策略不存在 / L0 / HALTED 拒绝，HALTED 附原因）→ `LADDER_NOTIONAL`（等于上限通过）→ `LADDER_ORDERS_PER_DAY`（今日 UTC 该策略 LIVE 订单 `status <> REJECTED` 严格小于上限）→ `LADDER_EXPOSURE`（本账户内该策略 LIVE 成交订单按标的净数量绝对值 × 价格（标记价，取不到用最近成交价）汇总 / 权益；L3 直接通过）→ `LADDER_DAILY_LOSS`（今日 UTC 按平仓时间、按账户分别 FIFO 后汇总，分母为本单账户权益），全部 blocking；任一限额失败附限额建议；对 L1–L3 以 REQUIRES_NEW 记 `attempts` / `blocks`（失败只记日志不影响评估）。执行引擎（Python）无改动：评估请求早已带 `strategyId` / `mode`。
3. 定时晋级 / 降级：`StrategyLadderEvaluator`（默认每 10 分钟）单策略单事务、单独 try / catch、先降后升；`StrategyLadderStatsService` 统计 `entered_at` 之后的 LIVE 平仓样本（按账户分组 FIFO，r = pnl / 平仓名义）；降级任一命中降一档——连亏 ≥ 3/4/5、今日亏损 % 超上限、回撤 > 6%（L2）/ > 15%（L3）、连续被拦 ≥ `tradepulse.ladder.max-consecutive-blocks`（默认 3）——连续两次降级 → HALTED 并把该计数归零，降级后 `entered_at` 重置、三个计数归零、`note` 记原因；晋级全部满足——样本 ≥ 60/120、阶段 ≥ `tradepulse.ladder.min-stage-days`（默认 28）天、平均收益 > 0 且 t > 1.96、回撤 ≤ 6%/10%、年化夏普 ≥ 1.0（仅 L2→L3，按日盈亏序列年化）、`attempts > 0` 时拒绝率 < 5%；`StrategyLadderConditions` 为定时评估与接口 `promotable` / `unmet` 的共用判据与文案；告警在状态事务提交后发布——`LADDER_PROMOTED`（INFO）/ `LADDER_DEMOTED`（WARN，目标 HALTED 时 CRITICAL）发给策略属主，eventKey `ladder:{strategyId}:{toLevel}:{yyyyMMdd'T'HHmm}`，发布失败只记日志。
4. 接口与前端：`StrategyLadderController`（属主限定，非属主 / 平台策略 / 不存在一律 404）暴露 `GET /api/v1/strategies/{publicId}/ladder`（无状态行按 L0 惰性创建）与 `POST /api/v1/strategies/{publicId}/ladder/confirm`（请求体 `{"acknowledgedRisk": true}`；未勾选 400 `VALIDATION_ERROR`，当前非 L0 / HALTED 409 `CONFLICT`；连续降级计数不清零，只有自动晋升清零）；策略列表 / 详情响应新增 `ladderLevel`；前端策略页列表行与详情头部阶梯徽标（L0 纸面 / L1 孵化 / L2 试运行 / L3 生产 / 已暂停）、「策略阶梯」页签（当前等级与限额、距下一级进度、未满足项、最近迁移事件）与「确认风险，进入 L1」勾选弹窗；告警页补 `LADDER_PROMOTED`（策略阶梯晋级）/ `LADDER_DEMOTED`（策略阶梯降级）中文名。
5. 配置与部署：`tradepulse.ladder.evaluate-millis`（默认 600000）、`tradepulse.ladder.allow-book-live`（false）、`tradepulse.ladder.max-consecutive-blocks`（3）、`tradepulse.ladder.min-stage-days`（28）；新增环境变量示例 `deploy/tradepulse.env.example`（覆盖后端与 Python 服务，只放占位符；各 systemd 单元读取 `/etc/tradepulse/tradepulse.env`）。

**追溯（实现类 → 测试类）**

| 功能 | 实现类 | 测试类 |
| --- | --- | --- |
| 等级与限额事实源 | `strategy/ladder/LadderLevel` | 经 CheckService / Evaluator 用例覆盖 |
| 状态行与迁移事件 | `strategy/ladder/StrategyLadderState`、`StrategyLadderEvent`、`StrategyLadderStateRepository`、`StrategyLadderEventRepository`、`StrategyLadderStateService`（`stateOf` / `recordEvaluation` / `confirmEnterL1` 均 REQUIRES_NEW） | `StrategyLadderStateServiceTest` |
| 下单校验 | `strategy/ladder/StrategyLadderCheckService`、`position/service/OrderRiskEvaluator`（`appendLadderChecks`）、`paper/support/OrderRiskEvaluationRequest`、`position/api/InternalRiskController` | `StrategyLadderCheckServiceTest`、`PositionOrderRiskEvaluatorTest` |
| 样本统计与晋级判据 | `strategy/ladder/StrategyLadderStatsService`、`StrategyLadderConditions` | 经 `StrategyLadderEvaluatorTest` 覆盖 |
| 定时晋级 / 降级与告警 | `strategy/ladder/StrategyLadderEvaluator` | `StrategyLadderEvaluatorTest` |
| 接口与视图 | `strategy/api/StrategyLadderController`、`StrategyLadderService`、`strategy/ladder/dto/*`、`StrategyService` / `StrategySummaryResponse` / `StrategyDetailResponse`（`ladderLevel`）、前端 `apps/web/src/features/strategies`、`features/alerts` | `StrategyLadderApiTest`、`StrategyApiTest` |

**验证**

- 后端全量：**598 个测试通过**（批次 B 后 552 → 批次 C 新增 4 个测试类共 46 个用例：`StrategyLadderApiTest` 9、`StrategyLadderCheckServiceTest` 16、`StrategyLadderEvaluatorTest` 15、`StrategyLadderStateServiceTest` 6）。
- 前端：`npx tsc -b` 0 错误；`npm run lint` 0 错误（13 条既有警告，无新增）。
- Python：执行引擎无代码改动，本批验收数字不含 Python 回归（批次 A 后口径为 597 通过 / 5 跳过）。

**已知近似与缺口（如实记录）**

- 没有权益历史：回撤 % 与日亏损 % 的分母取「评估时主账户权益」（最近一笔实盘平仓所在账户的当前权益）；主账户缺失时 `drawdownPct = null`，回撤 / 日亏类降级跳过、晋级记为未满足；多账户时累计盈亏曲线按平仓时间合并。
- `LADDER_DAILY_LOSS` 用该策略跨账户的今日盈亏总和除以本单账户权益。
- `attempts` / `blocks` 按评估调用次数计：执行引擎对同一个被拦信号会按重查间隔重复评估，计数与拒绝率被放大，连续 3 次被拦的降级也可能由同一信号的重复评估触发。
- 超限订单是被拦截而不是裁剪到限额（执行引擎没有改量重提的机制）。
- 需求「L1（`AUTO_LIMITED` 默认档）」与执行模式表（MANUAL / AUTO / AUTO_LIMITED）没有联动（同名异义，见需求 §6.1 实现状态）；执行模式第 4 / 5 / 6 条已于同日批次 D 实现（§18），与阶梯仍无联动。
- 滑点 / 手续费相关条件（条件⑤、滑点 > 0.3% 降级）未执行：没有数据来源。
- 定时任务单实例设计（无分布式锁）。

## 18. 2026-12-05 实施：批次 D 执行模式联动

**范围**：需求 §6.1 第 4 / 5 / 6 条（提交待做；批次 A / 批次 B 见 §16，批次 C 见 §17）。验收：后端全量 618 个测试通过，前端 `npx tsc -b` 0 错误、`npm run lint` 0 错误（13 条既有警告，无新增）。

**做了什么**

1. 迁移 `V41__orders_auto_executed.sql`：`orders` 加 `auto_executed BOOLEAN NOT NULL DEFAULT FALSE`。
2. 第 4 条 · `autoExecuted` 标记：`paper/domain/Order` 新增 `autoExecuted`；`PaperService.createOrder` 新增带 `autoExecuted` 的重载（既有重载传 false）；`PositionPlanService.execute` 委托私有 `doExecute(..., autoExecuted=false)`、`autoExecute` 走 `doExecute(..., true)`——只有计划 auto-execute 链路（AUTO / AUTO_LIMITED）为 true，人工确认执行与直接下单为 false；`OrderResponse` 新增 `autoExecuted`（boolean），前端订单列表（`apps/web/src/features/paper/pages/PaperPage.tsx`）对自动执行订单显示「自动执行」标记。预检快照沿用既有流程（预检一条、执行时按 source = PLAN 再评估一条）；`AUTO_EXECUTE` 审计明细追加 `;autoExecuted=true`。
3. 第 5 条 · 熔断强制降级：`RiskStateService.trigger` 在熔断「从无到有」（fresh）时发布 `KillSwitchTriggeredEvent`（人工 TRIGGER 与日亏损 / 回撤自动触发都经过这里；冷静期走独立的 `cooldown` 方法不触发；已熔断账户重复 TRIGGER 不再发布）；`KillSwitchExecutionModeListener`（`@TransactionalEventListener(AFTER_COMMIT)`）在熔断状态事务提交后调 `ExecutionModeGuard.forceManualForAccount`（REQUIRES_NEW）：该账户所有 `mode <> MANUAL` 的 `execution_modes` 行改 MANUAL（更新 `updated_at`），每行写一条 `FORCE_MANUAL` 审计（detail 形如 `reason=<原因>;from=<原 mode>;strategy=<id 或 ->;instrument=<id 或 ->`），没有需要改的行不写审计。人工 RESET **不恢复**原模式（安全方向，用户需自行重新开启）；降级失败只记 ERROR 日志，不影响熔断本身；「只允许减仓」由熔断闸门保证。
4. 第 6 条 · 连拒降级：`AutoExecuteRejectionTracker`（进程内，键 = 账户 + 标的；条目 24 小时过期、缓存有界——超 1 万条先清过期、再丢最旧一半；**进程重启后计数从零开始**）。`PositionPlanService.autoExecute` 在模式检查通过（确为 AUTO / AUTO_LIMITED）后，凡 `RISK_LIMIT_BREACH` 拒绝（AUTO_LIMITED 额度超限、预检不通过、执行时熔断 / 冷静期拦截）记一次；「计划结论不允许」的检查发生在模式检查之前不计数；计划不存在、令牌无效、409 过期、`AUTO_NOT_ALLOWED` 等不计。连续 ≥ `tradepulse.execution.auto-max-consecutive-rejections`（默认 3，已写入 `application.yml`，环境变量 `TRADEPULSE_EXECUTION_AUTO_MAX_CONSECUTIVE_REJECTIONS`）次调 `ExecutionModeGuard.forceManualForScope`（REQUIRES_NEW，外层事务随后回滚也不影响；优先「账户 + 标的」行、否则账户默认行；都已是 MANUAL 或不存在则不做任何事；每行写 `FORCE_MANUAL` 审计），之后**照常向外抛出原 422**（接口对调用方的响应不变）；一次成功的自动下单清零该（账户, 标的）计数。告警 `RISK_LIMIT_BREACH`（WARN）：标题「自动执行已降级为 MANUAL：{instrumentId}」，正文含连续次数、阈值与最近一次原因；payload `{"accountId":…,"instrumentId":"…","consecutiveRejections":N,"lastReason":"…"}`；eventKey `auto-exec-manual:{accountId}:{instrumentId}:{yyyyMMdd'T'HHmm}`（UTC）；告警发布在自己的 REQUIRES_NEW 独立事务里（`TransactionTemplate`），失败只回滚告警本身、不影响降级与审计。

**追溯（实现类 → 测试类）**

| 功能 | 实现类 | 测试类 |
| --- | --- | --- |
| `autoExecuted` 标记 | `paper/domain/Order`、`paper/service/PaperService`、`paper/dto/response/OrderResponse`、`position/service/PositionPlanService`（`doExecute`）、前端 `PaperPage.tsx` | `position/api/ExecutionModeLinkageApiTest`（`autoExecutedMarkerOnlyOnAutoExecutedOrders`）、`PositionPlanServiceTest`（修改） |
| 熔断强制降级 | `position/service/RiskStateService`（发事件）、`KillSwitchTriggeredEvent`、`KillSwitchExecutionModeListener`、`ExecutionModeGuard.forceManualForAccount` | `KillSwitchExecutionModeListenerTest`、`ExecutionModeGuardTest`、`RiskStateServiceCooldownTest`（修改）、`ExecutionModeLinkageApiTest` |
| 连拒计数与降级 | `position/service/AutoExecuteRejectionTracker`、`PositionPlanService.autoExecute`（`recordAutoRejection`）、`ExecutionModeGuard.forceManualForScope` | `AutoExecuteRejectionTrackerTest`、`ExecutionModeGuardTest`（含「告警发布失败不影响降级」）、`ExecutionModeLinkageApiTest` |
| 真实库集成 | `position/api` 全链路 | `ExecutionModeLinkageApiTest`：人工触发熔断后全部降为 MANUAL 且审计 2 条、重复触发不新增；外层事务回滚后降级与审计仍在；连续 3 次被拒降级 + 审计 + 告警、第 4 次 `AUTO_NOT_ALLOWED`；中间成功一次则不降级；`autoExecuted` 标记只在自动执行的订单上 |

**验证**：后端全量 618 个测试通过（批次 C 后 598 → 本批新增 `AutoExecuteRejectionTrackerTest`、`ExecutionModeGuardTest`、`KillSwitchExecutionModeListenerTest`、`position/api/ExecutionModeLinkageApiTest` 4 个测试类，并修改 `PositionPlanServiceTest`、`RiskStateServiceCooldownTest`）；前端 `npx tsc -b` 0 错误、`npm run lint` 0 错误（13 条既有警告，无新增）。

**已知口径与缺口（如实记录）**

- 强制降为 MANUAL 会**覆盖用户配置的 AUTO / AUTO_LIMITED**，RESET 后不恢复——这是需求原文的要求（第 3 条「切回 MANUAL 立即生效」的安全方向），但对用户是可感知的行为变化。
- 连续被拒计数只在进程内存里，重启清零；多实例部署会各算各的（定时任务本来就按单实例设计）。
- `FORCE_MANUAL` 审计只落库，没有查询接口与页面展示（§14 验收项「降级事件可查」仍无落点）。
- 执行模式与策略额度阶梯（§17）仍无联动：阶梯只管实盘信号单，执行模式只管计划 auto-execute。
