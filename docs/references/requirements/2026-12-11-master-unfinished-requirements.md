# 未完成需求总清单（2026-12-11）

> 目的：把当前所有需求文档中仍未完成的条目集中列出，作为后续开发与验收的唯一清单。
> 状态：❌ 未实现；◐ 部分实现；⏸ 有意延后 / 待决策；✅ 已完成（不在本清单展开）。
> 范围：账户/交易管理、趋势+SMC 策略、风控/提醒/执行、指标/图表/转译、Backlog、工程/运维。
> 说明：本清单不做“简化版”替代；趋势+SMC 以完整策略链路为验收目标。

---

## A. 账户 / 交易管理

| ID | 需求 | 来源 | 状态 | 说明 |
| --- | --- | --- | --- | --- |
| A01 | 实盘「开启」前置策略阶梯校验 | 账户交易需求 §5.5 | ⏸ | 文档要求等真实自动下单就绪后再加；当前实盘为影子运行 |
| A02 | 按账户 / 交易所配置手续费率 | 账户交易需求 §4.7 A15；issues Backlog | ❌ | 当前固定 0.05%/边 |
| A03 | 深币（DeepCoin）交易适配器 | 账户交易需求 §1.4；issues Backlog | ❌ | 独立里程碑 M6 |
| A04 | 实盘经计划链路自动下单 | 风控需求 §15.3 / §15.9 | ❌ | LIVE 上下文只记影子订单 |
| A05 | 应用内管理员清理入口 | 风控需求 §15.9 | ❌ | 现只有运维脚本 + 前端逐条删除 |
| A06 | 策略仓位区「深币实盘预览」 | 风控需求 §15.2 | ❌ | P2 剩余项，依赖 M6 |
| A07 | A 股零股持仓一次全平 | 风控需求 §16.10 | ✅ | 全平不受整手限制；部分平仓仍要求 100 股整数倍 |
| A08 | 加密货币最小下单量 / 步长元数据 | 风控需求 §16.10 | ❌ | 当前无标的元数据来源，依赖调用方显式传参 |
| A09 | `risk_states_pkey` 并发创建冲突 | 风控需求 §16.10 | ✅ | `INSERT ... ON CONFLICT DO NOTHING` 初始化状态行 |
| A10 | 「剥头皮」周期档命名 | 风控需求 §16.10 | ⏸ | 待产品确认 |
| A11 | 待讨论问题 docx 的 7 条 | 风控需求 §16.10 | ⏸ | 未处理 |
| A12 | PAPER 不支持做空 / 杠杆 | 风控需求 §6.3 | ◐ | 模拟撮合为现货口径，限制仍在 |
| A13 | 账户删除时交易归档 vs 删除 | 账户交易需求 §4.2 | ✅ | 已按 v0.3 改为随账户删除 |

> 说明：T1–T14（交易管理主任务）已完成；A01 是唯一保留的主需求项。

---

## B. 策略核心：趋势 + SMC（完整版，不做简化）

### B1. 单一事实源与共享计算

| ID | 需求 | 状态 | 验收要点 |
| --- | --- | --- | --- |
| B01 | 趋势/SMC 只保留一份服务端纯函数，图表与策略共用 | ✅ | `analysis/trend_core.py` + `analysis/smc_core.py` 由图表/策略沙箱共享注入；`test_smc_strategy_parity.py` 证明同段 K 线 BOS/CHoCH 一致 |
| B02 | 趋势引擎：执行周期 Supertrend + 真正 HTF bias | ✅ | HTF 用已收盘 4× 周期真实 K 线重采样（5m→15m、15m→1h、1h→4h、4h→1d）；runner/preview/backtest 均提供 `htf_bars` |
| B03 | SMC 引擎：摆动/内部结构、BOS、CHoCH、强/弱高低、OB、FVG、EQH/EQL、溢价/折价 | ✅ | 共享核心覆盖 CHoCH/OB/FVG/EQH/EQL/溢价折价；策略用溢价/折价过滤逆势 CHoCH，用 FVG 增强、强/弱高低与 EQH/EQL 检查入场前方空间 |
| B04 | 只使用已确认对象：摆动右侧 N 根确认、OB 至少一次位移确认 | ✅ | 摆动右侧 3 根确认；OB 要求突破 K 线实体 ≥0.5×ATR 的位移确认 |
| B05 | 数据缺口检测：缺 K 线/缺数据不出信号 | ✅ | 策略入口 `core_has_gap` 缺口闸门；缺口窗口内只返回 FLAT |

### B2. 区域（Zone）模型与持久化

| ID | 需求 | 状态 | 验收要点 |
| --- | --- | --- | --- |
| B06 | `zones` 表：类型/方向/top/bottom/anchor/confirmed/status/source/strength/meta | ✅ | V54 `zones` 表 + Python 共享纯函数幂等 upsert；`Zone` 实体/仓库/服务已接入 |
| B07 | 区域类型与优先级：OB > FVG > SWING > STRUCTURE；溢价/折价只过滤不止损 | ✅ | `core_build_zones` 生成四类区域；`ZONE_PRIORITY` 选择；溢价/折价不进入止损区域 |
| B08 | 区域状态机：PROVISIONAL→ACTIVE→MITIGATED/INVALIDATED/EXPIRED | ✅ | `_zone_replay` 按已收盘 K 线回放；DB upsert 状态单调前进 |
| B09 | 区域有效期按周期（5m=144、15m=96、1h=72 根，可配） | ✅ | `ZONE_TTL_BARS` / `core_zone_ttl`；策略与 runner 共用 interval，支持 `ttl_bars` 覆盖 |
| B10 | 区域 API：GET 列表/详情、内部 ingest；图表读取后端 zones | ✅ | `/api/v1/zones`、`/api/v1/zones/{publicId}`、`/internal/v1/zones/ingest` + 前端 B36 已接入 |
| B11 | 区域失效判定：收盘跌破/突破、影线穿透 buffer×2 豁免 | ✅ | `_zone_replay` 收盘越界或影线穿透 2×buffer 失效；touch 转 MITIGATED |
| B12 | 多区域选择：离入场价最近且在入场价后方；同优先级取锚点最新 | ✅ | `core_select_zone` 距离→优先级→锚点；`core_resolve_stop_zone` 策略已接入 |
| B13 | 重叠区域取最外沿；止损区与目标区重叠拒绝；方向冲突拒绝 | ✅ | 重叠区域并集取最外沿；反向区域重叠、目标落入止损区均拒绝 |
| B14 | 区域缓冲：`max(0.25×ATR, 10%×区域高度, 2×tickSize)` | ✅ | 共享纯函数与 Java 同式；交易规则同步从 Binance `PRICE_FILTER.tickSize` / OKX `tickSz` 回填 `instruments.tick_size` |
| B15 | 止损距离超过可接受上限则放弃信号 | ✅ | 计划侧读取 `payload.max_stop_pct`（缺省 8%），超限拒单 `STOP_TOO_WIDE` |
| B16 | 区域状态可回放：同一段 K 线重跑 zones/signals 完全一致 | ✅ | 确定性重放测试覆盖区域几何/状态/信号；runner UUIDv5 幂等 |

### B3. 信号、计划与执行链路

| ID | 需求 | 状态 | 验收要点 |
| --- | --- | --- | --- |
| B17 | 信号字段：`zone_id`、`thesis`、`trend_state`、触发结构锚点 | ✅ | 策略输出 thesis/trend_state/trigger；runner 注入 `zone_id`（UUIDv5，与 zones 表一致） |
| B18 | 计划固化 `entry/stop/target/qty/zone_id` | ✅ | 计划输入/视图含 zonePublicId、zoneTop/zoneBottom；entry/stop/target/qty 已固化 |
| B19 | 计划记录 `stop_source ∈ {ZONE, MANUAL, ATR}`、`zone_id`、`risk_pct` | ✅ | V54 `position_plans.stop_source`；zone_public_id/risk_pct 落库并在 PlanViews 暴露 |
| B20 | 订单/成交/提醒可追溯 signal_id → plan_id → order_id | ✅ | 提醒详情按 `plan-<publicId>` 回查计划，展示计划/信号/区域；订单深链保留持仓/交易 |
| B21 | 结构化拒单原因：`MTF_CONFLICT` / `ZONE_INVALIDATED` / `SIZE_TOO_SMALL` / `LAYER_CAP_EXCEEDED` | ✅ | 计划拒绝写 `PLAN_REJECTED` 影子，`reason_detail` 带 `ZONE_INVALIDATED` / `MTF_CONFLICT`；`MIN_NOTIONAL`、`LAYER_CAP_EXCEEDED` 已存在于计算/风控检查 |
| B22 | 反向信号先平后开（P0 默认只平不开，需人工确认） | ✅ | PAPER 多/空反向均先平旧仓，新计划标记 `auto_attempted_at` 停在 DRAFT 等人工确认 |
| B23 | 单订阅每日信号上限 3 条，超限只记 shadow | ✅ | `SignalPlanPoller` 按订阅统计当日计划，第 4 条起只记 `DAILY_SIGNAL_LIMIT` 影子 |
| B24 | 同一订阅同一根 K 线只允许一个信号 | ✅ | `uq_signals_strategy` 唯一索引 + `ON CONFLICT DO NOTHING`；按策略维度更严格 |
| B25 | 止损离场后冷却 3 根；冷却期内不反向开仓 | ✅ | `SignalPlanPoller` 读最近 STOP 影子，按 K 线根数拒反向单 `COOLDOWN_3_BARS` |
| B26 | 多周期冲突默认不交易并提醒 `MTF_CONFLICT` | ✅ | 计划侧 `MTF_CONFLICT` 拒单 + 新增 `MTF_CONFLICT` 提醒事件（信号去重） |

### B4. 入场权限（趋势 × 结构 × 多周期）

| ID | 需求 | 状态 | 验收要点 |
| --- | --- | --- | --- |
| B27 | 输入：`trendRegime`、`trendStrength`、`htfStructureBias`、`atHtfStructurePoint`、`mtfZone`、`ltfTrigger` | ✅ | Track A `permission_core.py` 纯函数已合并；B 侧按 payload `permission` 持久化/闸门 |
| B28 | 权限矩阵 R1–R8（含 VETO_LONG/VETO_SHORT/OBSERVE/RANGE_BOUND/BOTH_REDUCED） | ✅ | `test_permission_core.py` 全覆盖；B 侧 `PermissionGate`/状态机消费 |
| B29 | 大级别结构点精确定义与优先级裁决 | ✅ | Track A `core_htf_structure_point` 覆盖 HTF 供需区/拒绝/CHoCH/结构点优先级 |
| B30 | `permission_states` 表 + 状态机 + 可观测 | ✅ | V60 表 + 迁移次数/上一状态；`/api/v1/permission-states` 与图表权限条可观测 |
| B31 | `MTF_PERMISSION` 权限闸门接入预检/执行 | ✅ | 信号计划预检 + 人工/自动执行前复核最新权限；旧信号 `permission==null` 放行 |
| B32 | 权限状态影响仓位：半仓、拒绝、区间边缘 | ✅ | `sizeMultiplier=0` 拒单、0.5 半仓乘到 `planRisk`；计划落权限快照 |
| B33 | 权限变化提醒：`PERMISSION_CHANGED` / `DIRECTION_VETOED` / `REVERSAL_WATCH` | ✅ | 状态迁移/方向反转/信号被方向拦截分别发提醒，按信号或状态时间去重 |
| B34 | 策略角色 `TREND` / `STRUCTURE` 或 tag | ✅ | V61 `strategy_role`；纯趋势/纯 SMC/融合策略 seed 与 API/UI 均带角色 |
| B35 | 多周期绑定：同一策略组挂执行/MTF/HTF 三个周期 | ✅ | V61 组/角色字段 + 创建唯一校验；平台 `TREND_SMC` 组三槽（15m/1h/4h）+ `/api/v1/strategy-groups` 完整性可观测 |

### B5. 前端与回测

| ID | 需求 | 状态 | 验收要点 |
| --- | --- | --- | --- |
| B36 | 图表优先读取后端 zones，本地研究层仅预览 | ✅ | `/api/v1/zones` 按标的+周期读取并合并进图表对象层；本地研究层保留为叠加预览 |
| B37 | 图上显示后端 signal 箭头，hover 展示 thesis | ✅ | 新增 `/api/v1/signals` 跨策略查询；图表箭头 + 悬停 legend 展示 `payload.thesis` |
| B38 | 区域面板：状态、锚点、有效期倒计时、失效价 | ✅ | `MarketZonePanel` 展示状态/锚点/倒计时/失效价，30 秒轮询后端 zones |
| B39 | 计划卡显示 stop_source、风险金额、手数推导 | ✅ | 计划行展示 `stop_source`/区域 id、`riskBudget`/`riskPct` 与 `qty × stopDistance` 推导 |
| B40 | 回测按 bar close 重放，禁止未来函数 | ✅ | 策略/共享核心只使用已收盘 K 线；zones 状态机按 bar close 回放 |
| B41 | 回测指标：信号数、胜率、平均 R、期望值、最大回撤、拒单率 | ✅ | V62 列 + Python `upsert_result` 写入 + API + 回测面板展示；pytest 全量通过 |
| B42 | 对照实验：纯趋势 / 纯 SMC / 趋势+SMC | ✅ | `POST /api/v1/backtests/compare` 一次创建三组平台基线回测；回测面板增加三组对照表 |
| B43 | 一致性测试：同一段 K 线重跑两次 zones/signals 完全一致 | ✅ | `test_build_zones_is_deterministic_and_causal` + `test_zone_and_signal_replay_is_deterministic` |
| B44 | 纯趋势可执行策略（对照基线） | ✅ | `pure_trend.py` + `PURE_TREND_BASELINE` 平台 seeder（TREND 角色） |
| B45 | 纯 SMC 可执行策略（对照基线） | ✅ | `pure_smc.py` + `PURE_SMC_BASELINE` 平台 seeder（STRUCTURE 角色） |
| B46 | P0 验收：同一根 15m K 线稳定产出信号并按区域止损算手数 | ✅ | `test_p0_acceptance.py`：同 bar 重放信号一致 + 区域止损/手数断言 |
| B47 | 8 组手算用例（2x ETH 三档 + 短线/波段 + 窄/常规/过宽区域） | ✅ | `test_hand_calculations.py` 已入库并随 pytest 全量通过 |
| B48 | 实盘 LIVE 经计划链路自动下单 | ❌ | 依赖 M6 / 深币适配器；当前只影子 |

---

## C. 风控 / 提醒 / 执行

| ID | 需求 | 来源 | 状态 | 说明 |
| --- | --- | --- | --- | --- |
| C01 | `volMultiplier` / ATR 归一化 | 风控需求 §5.6 | ❌ | 风险预算仍 `min(r_period, r_tier)` |
| C02 | 成交额闸门（近 N 分钟 / 20 日均值） | 风控需求 §5.7 | ❌ | 字段已建，无代码读取 |
| C03 | 买卖价差闸门（> 3× 20 日中位价差） | 风控需求 §5.7 | ❌ | 同上 |
| C04 | 盘口 1% 深度闸门（< 单笔名义×3） | 风控需求 §5.7 | ❌ | 同上 |
| C05 | 3σ 波动异常冷却（15 分钟） | 风控需求 §5.7 | ❌ | 未实现 |
| C06 | 开收盘前后 15 分钟降敞口到 25% | 风控需求 §5.7 | ❌ | 未实现 |
| C07 | 收盘前 5 分钟强制平高杠杆仓位 | 风控需求 §5.7 | ❌ | 未实现 |
| C08 | 星期 / 交易日历字段 | 风控需求 §5.7 | ❌ | 表结构只能按 UTC 时刻配置 |
| C09 | 时段闸门本身触发 `LIQUIDITY_GATE_TRIGGERED` | 风控需求 §5.7 | ◐ | 当前只在信号订单被拦时发事件 |
| C10 | 邮件 / 短信兜底 | 风控需求 §3.4 | ⏸ | 2026-12-04 起停止新增；与“P1 紧急兜底”存在决策冲突 |
| C11 | 免打扰时段（时间段静默） | 风控需求 §3.4 | ❌ | 只有同键 silenceSeconds |
| C12 | 告警 WebSocket / P95 ≤ 5s | 风控需求 §3.5 | ❌ | 当前前端 30 秒轮询 |
| C13 | 真实飞书应用发图验证 | 风控需求 §9 M3.5 | ❌ | 只验证失败路径 |
| C14 | 风险压力测试 | 风控需求 §5.4 | ❌ | 未实现 |
| C15 | 通用 `Idempotency-Key` | 风控需求 API | ❌ | 未实现 |
| C16 | `risk_rules` 旧限额与新矩阵统一 | 风控需求 §8.1 | ❌ | 两套并存，LIVE 提交阶段仍用旧限额 |
| C17 | 持仓中监控自动平仓 | 风控需求 §5.4 | ❌ | 当前只告警 |
| C18 | 分层额度按层统计盈亏 | 风控需求 §9 M1.5 | ❌ | 只冒烟空仓；同标的两层不可区分 |
| C19 | M1 的 8 组手算用例入库 | 风控需求 §9 M1 | ❌ | 未随代码入库 |
| C20 | M2.5 用 P2 冒烟数据模拟升降级 | 风控需求 §9 M2.5 | ❌ | 未执行 |
| C21 | 滑点 / 手续费占比条件⑤与滑点降级 | 风控需求 §6.2 | ❌ | 无数据来源 |
| C22 | M3 真实飞书端到端验收 | 风控需求 §9 M3 | ❌ | 只验证假 webhook 失败路径 |
| C23 | M4 端到端演练脚本 | 风控需求 §9 M4 | ❌ | 脚本不存在 |
| C24 | M5 zones / permission_states / regime_snapshots | 风控需求 §8.2/§9 | ◐ | zones（V54）与 permission_states（V60）已落库；regime_snapshots 未做 |
| C25 | M6 深币实盘与保护止损 | 风控需求 §9 M6 | ❌ | 未开始；缺 API 凭据/测试网 |
| C26 | LIVE 限价单 | 风控需求 §4.12 | ❌ | 当前直接 400 |
| C27 | LIVE 带止损下单 / 随单 TP/SL | 风控需求 §4.12 | ❌ | 官方无随单参数；需开仓后独立设置 + 裸仓兜底 |
| C28 | 实盘自动下单（LIVE 上下文） | 风控需求 §15.3 | ❌ | 只记影子订单 |
| C29 | 深币实盘预览（策略仓位区 P2） | 风控需求 §15.2 | ❌ | 依赖 M6 |
| C30 | A 股零股一次全平 | 风控需求 §16.10 | ❌ | 与 A07 重叠 |
| C31 | 加密最小下单量 / 步长 | 风控需求 §16.10 | ❌ | 与 A08 重叠 |
| C32 | 估值标记价与展示最新价两套口径 | 风控需求 §16.10 | ⏸ | 已知取舍，未统一 |
| C33 | `risk_states_pkey` 并发冲突 | 风控需求 §16.10 | ✅ | `INSERT ... ON CONFLICT (account_id) DO NOTHING` 初始化，避免首次并发主键冲突 |
| C34 | 多渠道路由 / Kelly / MAE/MFE 复盘 | 风控需求 §9 | ⏸ | 未排期 |
| C35 | 企微 / 公众号 / 短信 / 邮件 | 风控需求 §3.1 | ⏸ | 产品决策不做或停止新增 |

---

## D. 指标 / 图表 / Pine 转译

| ID | 需求 | 状态 | 说明 |
| --- | --- | --- | --- |
| D01 | Pine `ta.supertrend` 转译 | ◐ | 元组赋值 + `_supertrend` helper；标准 `ta.supertrend(ta.atr(...), factor)` 仍为已知缺口 |
| D02 | Heikin Ashi `:=` 赋值转译 | ✅ | `_heikin_ashi_open` helper + 测试 |
| D03 | Swing Points 转译 | ✅ | `_swing_flags` helper + 测试 |
| D04 | `request.security` 多周期转译 | ✅ | 日线/小时线周期支持，严格使用已收盘上一桶；不支持周期明确拒绝 |
| D05 | 当前 bar 预览（未收盘） | ◐ | AC-10 PARTIAL；预览层默认关闭 |
| D06 | 预渲染标签、矩形/价格标签/价格线段对象层 | ❌ | 性能/对象层未落地 |
| D07 | 图表读取后端 zones | ✅ | 与 B36 同一实现：`/api/v1/zones` 合并到图表对象层 |
| D08 | 图表显示后端 signal marker | ✅ | 与 B37 同一实现：箭头 + 悬停 thesis |
| D09 | 区域面板 / 有效期倒计时 / 失效价 | ✅ | 与 B38 同一实现：`MarketZonePanel` |
| D10 | SMC 真实数据回放测试 | ◐ | 本地无 DB 时 skip |
| D11 | SMC 源码授权（CC BY-NC-SA 4.0） | ⏸ | 商用/分发需授权确认 |
| D12 | Supertrend 原始策略源码授权 | ⏸ | AC-12 PARTIAL |
| D13 | 图表对象超过约 900 个的抽稀与 TV 一致性 | ◐ | 长历史密集 SMC 可能“自动消失” |
| D14 | 真实飞书图表快照发图 | ❌ | 与 C13 重叠 |
| D15 | VWAP 文档同步 | ✅ | 2026-12-11 已同步文档 |

> 说明：SMC 图表指标的主要 parity 项（默认值、强/弱高低、OB 过滤/缓解、EQ 确认、FVG、溢价折价、日/周/月高低）已有实现与测试；剩余主要是授权、后端区域联动、当前 bar 预览与性能边界。

---

## E. Backlog（`docs/issues/README.md`）

| ID | 需求 | 状态 |
| --- | --- | --- |
| E01 | 深币（DeepCoin）交易适配器 | ❌ |
| E02 | 桶级浮动盈亏改用实时标记价 | ❌ |
| E03 | 按账户 / 交易所配置手续费率 | ❌ |
| E04 | 自动再平衡 / 跨账户调拨 | ❌ |

---

## F. 工程 / 运维 / 合规

| ID | 事项 | 状态 | 说明 |
| --- | --- | --- | --- |
| F01 | CI（后端/前端/Python） | ✅ | `.github/workflows/ci.yml`：Maven test、前端单测/构建/ESLint、pytest |
| F02 | Docker/Testcontainers 集成测试实际执行 | ❌ | 本机无 Docker，只编译 |
| F03 | 数据库全量备份 / 磁盘扩容 | ❌ | DB 56GB，磁盘剩 7.3GB |
| F04 | 默认远端数据库 / 开发默认密钥 | ◐ | 默认数据库已改回 localhost；开发默认 JWT/AES 密钥仍需在部署时强制覆盖 |
| F05 | 单实例假设 | ⏸ | 轮询/监控/日报按单实例设计 |
| F06 | 前端 12 个 ESLint warning | ◐ | 0 error，12 个既有 warning |
| F07 | 生产测试数据清理 | ◐ | 保留策略副本/测试交易/回测任务 |
| F08 | zones 分支与当前 V52 迁移冲突 | ✅ | zones 已进入主线 V54；Track B 新增 V56-V62 顺序衔接 |
| F09 | 源码授权 / 合规 | ⏸ | SMC、Supertrend 原始来源授权未闭环 |
| F10 | 管理员角色 / 清理入口 | ❌ | 系统无管理员角色 |
| F11 | 监控 / 可观测性 | ◐ | 新增 `tradepulse.signal.plan{outcome,reason}` 指标并开放 `/actuator/metrics`；缺统一告警面板 |

---

## G. 依赖关系与建议执行顺序

### G1. 趋势+SMC 完整实现的依赖链

1. **B01 共享纯函数**：先抽 `smc_core` / `trend_core`，图表与策略共用。
2. **B06–B16 zones**：表、状态机、API、失效、回放。
3. **B02/B03/B04 真实 HTF + 完整 SMC + CHoCH**。
4. **B17–B26 信号/计划/执行链路**：zone_id、thesis、stop_source、结构化拒单。
5. **B27–B35 权限矩阵**：permission_states、R1–R8、MTF 闸门、提醒。
6. **B36–B39 前端**：图表读 zones、signal marker、区域面板、计划卡。
7. **B40–B48 回测与验收**：重放、对照实验、8 组手算、15m 稳定性。
8. **B44/B45 对照策略**：纯趋势、纯 SMC，用于验证融合增量。
9. **B48 实盘**：依赖 M6 深币适配器与 LIVE 自动下单。

### G2. 外部阻塞

- 深币 API 凭据 / 测试网（M6）
- 行情深度/价差/成交额数据源（流动性闸门）
- 真实 HTF K 线覆盖（多周期）
- 源码授权（SMC / Supertrend）
- Docker / CI 环境（集成测试）
- 数据库备份/磁盘扩容

### G3. 建议里程碑

| 里程碑 | 内容 | 验收 |
| --- | --- | --- |
| S1 | 共享 SMC/趋势纯函数 + 真 HTF + CHoCH | 图表与策略同一段 K 线输出一致 |
| S2 | zones 表/状态机/API + 图表读取 | 区域可回放，图表与执行同一份区域 |
| S3 | zone 止损 + stop_source/zone_id/thesis + 结构化拒单 | 计划可追溯区域，手数按区域止损反推 |
| S4 | permission_states + R1–R8 + MTF 闸门 + 提醒 | 8 条权限矩阵逐条测试通过 |
| S5 | 回测重放 + 纯趋势/纯 SMC/融合对照 + 8 组手算 | 三组对照有结论，15m 稳定信号 |
| S6 | M6 深币实盘 + 保护止损 + LIVE 自动下单 | TESTNET 全链路 + 裸仓兜底 |
| S7 | 流动性/波动闸门 + 运维/CI/备份 | 闸门逐条生效，集成测试全绿 |

---

## H. 趋势+SMC 的完成定义（Definition of Done）

只有同时满足以下条件，才算“完整实现”，不再接受简化版：

1. 图表显示的 SMC 区域与策略使用的区域是同一份后端数据。
2. 策略使用真实 HTF（4 倍周期）趋势与结构，不是同周期代理。
3. 支持 BOS 与 CHoCH，以及 OB/FVG/EQ/溢价折价过滤。
4. 信号携带 `zone_id`、`thesis`、`trend_state`；计划携带 `stop_source=ZONE`、`zone_id`。
5. 区域状态机可回放，失效/缓冲/多区域冲突规则全部生效。
6. R1–R8 权限矩阵、`permission_states`、`MTF_PERMISSION` 全部生效。
7. 同一段 K 线重跑两次，zones/signals/手数完全一致。
8. 纯趋势、纯 SMC、趋势+SMC 三组回测对照完成，并有胜率/平均 R/期望/最大回撤/拒单率。
9. 8 组手算用例与 15m 稳定性验收通过。
10. 实盘链路（M6）完成前，明确标注为 PAPER/影子验证，不宣称实盘可用。
