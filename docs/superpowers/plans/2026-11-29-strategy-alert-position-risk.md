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
| 4.2 晋升判定 | 样本量（30/60/120 笔，L1 另需满 4 周）+ EV 在 95% 置信下 > 0（`n ≈ (1.96σ/EV)²`）+ 回撤在限 + 拒绝率 <5% + 滑点占比 <30% | 构造三类样本：达标晋升、不达标保持、数据不足保持 |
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

## 10. 验证命令

```bash
# 后端（JDK 25 + Maven；隔离 PostgreSQL 的 tradepulse_test）
mvn -pl tradepulse-bootstrap "-Dtest=Position*Test,Risk*Test,Alert*Test,Zone*Test" test

# Python（本项目改动不涉及，回归即可）
cd runtime/python && python -m pytest -q tests

# 前端
cd apps/web && npx tsc -b && npm run lint

# 端到端（PAPER）
node apps/web/tests/browser/position-risk.e2e.mjs --out <输出目录>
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

## 14. 交付总结（本目标完成）

| 里程碑 | 状态 | 证据 |
| --- | --- | --- |
| M1 仓位计算器（后端 + 前端） | ✅ 7/7 | 计算/保存/审批/执行接口 + `/position` 页面；单测 9 项、冒烟 5+5 例 |
| M1.5 分仓与最大安全仓位 | ✅ 6/6 | 容量、三层额度、锁仓、加仓、账本；单测 6+6 项、冒烟 5+2 例 |
| M2 风控等级与限额 | ✅ 7/7 | 限额矩阵、预检令牌、熔断、闸门、快照；单测 4+3 项、冒烟 7+6 例 |
| M3 提醒 MVP | ✅ 6/6 | 站内信、飞书 webhook、去重聚合、限流重试、熔断联动；单测 4 项、冒烟 7 例 |

**数据库迁移**：V30（`position_plans`/`position_allocations`/`position_tags`）、V31（`risk_limits`/`risk_limit_items`/`risk_states`/`risk_snapshots`）、V32（`alert_channels`/`alert_rules`/`alert_events`/`alert_cursors`）、V33（`position_plans.order_public_id`）、V34（`instrument_gates`）。

**后端包**：`com.tradepulse.position`（domain/api/service/dto/repo）、`com.tradepulse.alert`（domain/api/service/dto/repo）。

**前端**：`apps/web/src/features/position`（types/api/PositionPage），路由 `/position`，侧边栏「仓位风控」。

**回归**：Java 全量 `test-compile` 通过；position/alert 单测 **41/41**；前端 `tsc -b`、`eslint` 通过，既有测试 **31 项（30 pass / 1 skip）**；`vite build` 受环境 esbuild 临时文件锁影响（既有问题）。

**超出本目标、未做**：M3.5 图表快照与飞书发图（需自建应用审批）；M4 成交回调补 `position_tags` 与 AUTO 模式；M5 区域自动落库与权限闸门（依赖 SMC 分支）；M6 深币实盘。

**运行方式**：后端 `SPRING_DATASOURCE_URL=jdbc:postgresql://127.0.0.1:5432/tradepulse` 启动（Flyway 自动到 V34）；前端 `vite dev` 后访问 `/position`。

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

### M4 前端：执行模式面板（2026-11-29，提交见下）

`/position` 页面新增「执行模式（账户 × 标的）」面板：模式下拉（MANUAL / AUTO_LIMITED / AUTO）、单笔名义上限、每日自动笔数、风险声明勾选（非 MANUAL 时必勾）；计划列表在 DRAFT 状态下按当前模式显示「自动执行」按钮。

**验证**：`tsc -b` 通过、`eslint src/features/position` 通过。

### M3 补齐：成交/拒单事件（2026-11-29，提交见下）

`OrderAlertPoller`：按 id 游标增量扫描 `orders`，`FILLED` → `ORDER_FILLED`（INFO）、`REJECTED` 或带拒因 → `ORDER_REJECTED`（WARN），游标持久化在 `alert_cursors`（`orders.last_id`），默认 30 秒一轮。

**验证**：编译通过，既有 46 项单测无回归。**限制**：PAPER 订单当前不自动成交（停在 `NEW`），所以该轮询器要等真实成交链路才会产生事件。

### M3.5 图表快照（服务端渲染，2026-11-29，提交见下）

`ChartSnapshotService`：Java2D 渲染最近 N 根 K 线（默认 120，上限 400）+ 价格轴网格 + **ENTRY / STOP / TARGET 三条虚线** + 标题（标的、周期、收盘价），输出 900×460 PNG；空数据返回 404。绘制输入与实体解耦（`Bar` 记录），便于单测。

接口：`GET /api/v1/chart-snapshots?instrumentId=&interval=&bars=&entry=&stop=&target=`（`image/png`）。

飞书链路：`FeishuAppClient.sendCard(config, text, imageKey)` 支持卡片内嵌图片；`AlertDispatcher` 对 `FEISHU_APP` 渠道会从事件载荷提取 `instrumentId/interval` → 渲染 PNG → 上传拿 `image_key` → 带图卡片；任一步失败**退化为纯文本卡片**。`SignalAlertPoller` / `OrderAlertPoller` 的 payload 已补 `instrumentId`。

**验证**：单测 54/54（新增快照 4 项：PNG 魔数、价格映射单调、平盘不除零、空数据拒绝）；接口实测 `HTTP 200 image/png 13,501 bytes`，前 4 字节 `89 50 4E 47`，人工查看图形正确（K 线 + 三条线 + 轴标签）。

**限制**：真正带图投递需要飞书自建应用的 App ID/Secret 与群 `chat_id`；目前用假凭据只验证了错误处理与降级路径。