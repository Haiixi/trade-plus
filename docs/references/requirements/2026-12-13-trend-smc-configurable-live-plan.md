# 趋势 + SMC：可配置策略平台与实盘落地方案

> 日期：2026-12-13  
> 适用基线：`merge/track-ab-20261212` @ `89c711e`  
> 远端最新：`8606b75`（仅文档提交，未部署）  
> 状态：方案稿，待评审  
> 目标：趋势 / SMC 可独立、可组合、可多周期配置，支持加仓、反手、回测优化，并最终跑通全链路实盘下单

---

## 1. 结论

当前生产已经具备趋势、SMC、策略组合、权限、区域止损、回测对照等基础能力，但距离“可配置的趋势 + SMC 策略平台”还差一个核心层：

```text
趋势状态 + SMC 事件 + 多周期条件
→ 可配置规则引擎
→ 入场 / 加仓 / 减仓 / 平仓 / 反手
→ 回测优化
→ UI 可视化编排
→ 实盘执行
```

当前系统更接近：

```text
趋势策略
+ SMC 策略
+ 固定融合策略
+ 策略组合投票
+ 写死的 trend_smc_combo
```

还不是：

```text
趋势模块独立提示
+ SMC 每个结构独立提示
+ 条件级组合
+ 多周期状态机
+ 可配置仓位管理
```

因此，本方案的重点不是再写一个固定策略，而是补齐**策略编排层、仓位管理层、回测优化层和实盘执行层**。

---

## 2. 当前生产基线

### 2.1 已有能力

| 能力 | 现状 |
| --- | --- |
| 纯趋势策略 | `pure_trend.py`，可作为独立策略和对照基线 |
| 纯 SMC 策略 | `pure_smc.py`，可作为独立策略和对照基线 |
| 趋势 + SMC 固定策略 | `trend_smc_combo.py`，趋势过滤 + BOS/CHoCH + 区域止损 |
| 策略组合 | Book + `WEIGHT / PRIORITY / VOTE / SAME_DIRECTION_SUM / CONFLICT_DROP` |
| 策略角色 | `TREND / STRUCTURE / TREND_STRUCTURE` |
| 多周期模型 | B35 三槽位：EXECUTION / MTF / HTF |
| 权限矩阵 | B27–B35，`permission_states`、MTF 闸门、方向否决 |
| 区域与止损 | zones、OB/FVG、`ZoneStopResolver`、`stop_source` |
| 对照回测 | B42：纯趋势 / 纯 SMC / 趋势 + SMC |
| 图表 | 趋势线、SMC 结构、后端区域、信号箭头 |
| PAPER | A12 做空 / 杠杆基础实现，四项产品口径待确认 |
| 服务 | 7 个服务 active，`/actuator/health=UP` |

### 2.2 当前已知问题

生产合并评审仍有 14 项遗留，其中 P1：

1. 同一策略订阅多个标的时，K 线被静默跳过。
2. 源码中有硬编码数据库连接串。
3. 策略运行服务启动追赶不生效。

P2/P3 还包括：

- B22 反向平仓资金桶口径不一致。
- 告警规则缺 4 种事件。
- 交易明细不区分开空 / 平空。
- Agent/MCP 下单不能显式开空或指定开平。
- A12 四项产品口径待确认。
- 测试访问真实飞书。
- Python 检查缺未定义名字规则。
- GitHub Actions 不执行。
- 仓库跟踪产物文件。
- `permission_states` 先查后插。
- 主需求文档状态过时。

---

## 3. 与目标的差距

### 3.1 差距总表

| 层 | 目标 | 现状 | 差距 |
| --- | --- | --- | --- |
| 趋势模块 | 独立趋势状态、入场、失效、告警 | 有独立策略和图表线 | 无独立信号合同、告警订阅、状态 API |
| SMC 模块 | 每个 BOS/CHoCH/OB/FVG/EQ 事件独立提示 | 有图表结构和 zones | 无原始结构事件告警、无事件订阅 |
| 组合规则 | 条件级配置：趋势 + SMC + 区域 + 价格 | Book 固定融合策略、写死 combo | 缺规则 DSL、条件树、版本化、校验 |
| 多周期 | HTF 多 + LTF 空等灵活组合 | B35 数据模型 | 缺运行侧调度、状态机、跨周期规则 |
| 入场 | 收盘 / 下一根开盘 / 回踩 / 突破回踩 | 固定信号 K 线收盘 | 缺 `entry_mode`、触发区、信号 payload entry |
| 仓位管理 | 加仓、TP1/TP2、移动止损、保本、反手 | 风险手数、层额度、B22 只平不开 | 缺策略级加仓/减仓/反手规则 |
| 回测优化 | 同配置回测、归因、参数扫描、Walk-forward | B42 固定三组 | 缺配置快照、条件归因、MAE/MFE、样本外 |
| UI | 可视化编排、信号时间线、版本对比 | 参数页 + 组合成员页 | 缺规则编排器、预览、解释、告警开关 |
| 运行 | 多周期组自动调度、多标的隔离 | 部分模型 | 缺调度、修多标的跳过、启动追赶 |
| 实盘 | 深币、LIVE 限价、保护止损、对账 | 只有影子 | 缺适配器、风控闸门、对账、运维 |

### 3.2 策略层的具体缺口

1. 趋势策略没有独立“入场点 / 失效点”提示和告警。
2. SMC 没有每个结构/订单块/FVG 的独立事件提示。
3. 趋势是持续状态，SMC 是事件；当前融合策略无法表达“趋势已经多，等 3 根 K 线后回踩 OB 再开”。
4. 入场仍用信号 K 线收盘，未支持下一根开盘、回踩限价、突破回踩。
5. 止损仍取最近区域，不是触发这次结构的区域。
6. 止盈固定 2.5R，没有对侧流动性 / TP1 / TP2。
7. B35 只有三周期数据模型，没有运行侧联合调度。
8. 没有同方向加仓规则。
9. 反转只平不开，不能配置“平后反手”。
10. 没有配置化回测和胜率归因。

---

## 4. 目标架构

```text
趋势模块 ─┐
SMC 模块 ─┼→ 信号总线 → 规则引擎（多周期状态机）→ 动作计划 → 仓位管理
宏观/时段 ┘                                      ↓
                                            风控 / 执行
                                                ↓
                                          订单 / 成交 / 保护止损
                                                ↓
                                          告警 / 复盘 / 优化
```

### 4.1 模块层

#### 趋势模块

输出：

```text
trend.exec        BULL / BEAR / FLAT
trend.htf         BULL / BEAR / FLAT
trend.state       STRONG / WEAK / FLIP
trend.entry       趋势入场价
trend.invalidate  趋势失效价
trend.strength    强度 / 置信度
```

#### SMC 模块

输出：

```text
smc.event         BOS / CHoCH / OB / FVG / EQH / EQL
smc.direction     BULL / BEAR
smc.zone.type     ORDER_BLOCK / FVG / SWING / STRUCTURE
smc.zone.top
smc.zone.bottom
smc.zone.status   ACTIVE / MITIGATED / INVALIDATED
smc.retest        true / false
smc.confirm       true / false
```

每个模块都必须支持：

- 独立图表标记
- 独立信号列表
- 独立告警订阅
- 独立回测统计

### 4.2 规则编排层

规则使用版本化配置，示例：

```json
{
  "name": "HTF 多 + LTF 多 + BOS + OB 回踩做多",
  "version": 1,
  "when": {
    "all": [
      { "field": "trend.htf", "op": "eq", "value": "BULL" },
      { "field": "trend.exec", "op": "eq", "value": "BULL" },
      { "field": "smc.event", "op": "in", "value": ["BOS", "CHoCH"] },
      { "field": "smc.zone.type", "op": "eq", "value": "ORDER_BLOCK" },
      { "field": "price.location", "op": "eq", "value": "IN_ZONE" },
      { "field": "premium_discount", "op": "eq", "value": "DISCOUNT" }
    ]
  },
  "then": {
    "action": "OPEN_LONG",
    "entryMode": "RETEST",
    "riskPct": 0.75
  },
  "manage": {
    "addOn": "NEW_BOS",
    "maxLayers": 2,
    "tp1R": 1.0,
    "tp1Pct": 50,
    "tp2": "OPPOSITE_LIQUIDITY",
    "trailing": "AFTER_TP1",
    "reverseOn": "HTF_FLIP_AND_CHOCH"
  }
}
```

规则必须支持：

- AND / OR / 优先级
- 区域状态
- 多周期条件
- 溢价 / 折价
- 波动 / 时段 / 流动性过滤
- 版本号
- 配置校验
- 计划记录规则版本

### 4.3 多周期状态机

至少支持以下模式：

| 模式 | 含义 |
| --- | --- |
| `HTF_TREND_ONLY` | HTF 与执行周期同向才开仓 |
| `HTF_TREND_LTF_PULLBACK` | HTF 多，LTF 回踩后顺势开多 |
| `HTF_TREND_LTF_REVERSAL` | HTF 多，但 LTF 出现反转结构时允许短空 |
| `RANGE` | 大周期震荡，只做区间边缘 |
| `REVERSAL` | HTF 翻转 + SMC CHoCH 时平旧仓、开新仓 |

示例：

```text
HTF 多 + LTF 空 + SMC CHoCH + 溢价区
→ 先进入 BEAR_WATCH，不直接开空
→ 反弹到 bearish OB/FVG 并出现拒绝
→ 才开空，默认半仓、只做短线

HTF 多 + LTF 多 + SMC BOS + OB 回踩
→ 顺势开多；加仓也要等回踩，不追 BOS 当根收盘

HTF 翻转 + SMC CHoCH
→ 先平多 / 减仓
→ 等反弹到 bearish OB/FVG 确认后再反手开空
→ 默认不做市价反手
```

### 4.3.1 CHoCH 不是入场信号

CHoCH 只代表结构可能转换，不等于立刻开空。规则必须把“结构事件”和“入场触发”分开：

```text
CHoCH 出现
→ 状态转为 BEAR_WATCH（只告警，不开仓）
→ 等待确认（可配置）
   1. 反弹到 bearish OB/FVG 后拒绝
   2. LTF 再次 BOS/CHoCH 向下
   3. 收盘跌回 CHoCH 结构下方
   4. 立即开空（仅激进模式，默认关闭）
→ 确认后才 OPEN_SHORT
```

同理：

```text
HTF 翻转 + CHoCH
→ 先平多 / 减仓
→ 反手开空等反弹 OB 确认
→ 默认不市价反手

新 BOS
→ 默认不追 BOS 当根收盘
→ 等回踩 BOS 水平或新 OB 确认后再加仓
```

对应配置字段建议：

```text
entryTrigger:
  CHoCH_OBSERVE            # 只观察，不开仓（默认）
  CHoCH_RETEST_OB          # 反弹 OB/FVG 确认后开仓
  CHoCH_MARKET             # 立即开仓（激进，默认关闭）

reverseMode:
  CLOSE_ONLY                    # 只平旧仓（默认）
  CLOSE_AND_REVERSE_ON_RETEST   # 平旧仓，等回踩确认后反手
  CLOSE_AND_REVERSE_MARKET      # 平旧仓并市价反手（高风险）

addOn:
  BOS_CLOSE     # BOS 当根收盘加仓
  BOS_RETEST    # 回踩 BOS 水平加仓（推荐）
  NEW_OB        # 新 OB 确认后加仓
```

### 4.3.2 新 OB 与趋势同向，可以直接开仓

不是所有单都要等 CHoCH。**新 OB 刚形成、方向与趋势一致、价格仍在 OB 附近时，可以直接开仓**，但必须满足质量条件，不能看到任意一根 K 线就叫 OB。

多头 OB 直接入场条件：

```text
1. HTF 与执行周期同向多
2. OB 由有效 BOS/CHoCH + 位移确认，不是随机 K 线
3. OB 位于折价区 / 需求区，不是溢价追多
4. 当前价在 OB 内，或距 OB 边界 ≤ 0.3 × OB 高度（可配）
5. 确认方式可配：
   NONE           OB 形成即入场（激进）
   REJECTION      OB 内出现拒绝 K 线（默认）
   LTF_BOS        LTF 再次 BOS 向上
   CLOSE_BACK     收盘收回 OB 上方
6. 止损 = OB 下沿 - buffer
7. 目标 = 对侧流动性 / 2.5R 下限
```

OB 质量过滤：

```text
位移 ≥ 0.5 × ATR
OB 新鲜度 ≤ N 根
距离现价 ≤ maxChaseAtr
区域状态 ACTIVE
不与反向区域重叠
```

如果 OB 刚形成但价格已经远离，不追，等回踩；如果价格没有回到 OB，就不做。

对应配置：

```text
obEntryMode:
  OB_FORMATION_MARKET    # OB 形成即市价/限价（激进）
  OB_FORMATION_CONFIRM   # OB 内确认后入场（推荐）
  OB_RETEST              # 等回踩 OB 再入场
  OB_BREAK_RETEST        # 突破 OB 后回踩入场

obConfirm:
  NONE
  REJECTION
  LTF_BOS
  CLOSE_BACK

obMaxDistanceAtr: 0.5
obMaxAgeBars: 20
```

### 4.4 仓位管理层

必须支持：

```text
首次开仓
同方向加仓：回踩 BOS / 新 OB / 盈利 R 后（默认不追 BOS 当根收盘）
减仓：TP1 / TP2 / 结构目标
移动止损：保本 / ATR trailing / 结构 trailing
反转：只平 / 平后等回踩 OB 反手 / 市价反手（默认关闭）
约束：最大层数、最大敞口、单笔风险、冷却
```

### 4.5 告警层

需要三层告警：

```text
趋势模块告警
SMC 模块告警
组合规则告警
```

事件类型至少包括：

- 趋势翻转
- 趋势入场 / 失效
- BOS / CHoCH
- OB / FVG 形成、回踩、失效
- 组合条件满足
- 开仓 / 加仓 / 减仓 / 平仓 / 反手
- 保护止损失败
- 数据缺口 / 多标的冲突

当前还缺 4 种告警规则类型，需要一并补齐。

### 4.6 UI 编排层

需要新增「策略编排器」：

- 左侧：趋势模块、SMC 模块、风控模块
- 中间：条件块，可拖拽、可 AND/OR
- 右侧：动作：开多 / 开空 / 加仓 / 减仓 / 平仓 / 反手
- 下方：历史信号预览、胜率、盈亏比、最大回撤
- 每个信号可展开「为什么」
- 配置版本对比
- 告警开关

当前「策略组合」页面只能选成员和融合策略，不是条件编排器。

### 4.7 数据模型

建议新增：

```text
strategy_configs          规则配置
strategy_config_versions  配置版本
signal_components         趋势/SMC 原始事件
plan_config_snapshots     计划使用的配置快照
backtest_config_snapshots 回测配置快照
```

---

## 5. 全链路实盘还需要什么

| 环节 | 需要 |
| --- | --- |
| 行情 | 多标的隔离、HTF K 线、tick_size、流动性数据 |
| 信号 | 趋势/SMC 独立事件、组合规则、配置版本 |
| 计划 | entry/stop/target/zone_id、规则版本、stop_source |
| 风控 | C02–C08 闸门、账户/桶/层额度、日亏/回撤、kill switch |
| 执行 | 深币适配器、市价/限价、只减仓、开平方向 |
| 保护 | 开仓后设置 TP/SL、失败重试、裸仓 watchdog |
| 对账 | 订单/成交/持仓/资金、部分成交、重启恢复 |
| 运维 | API 密钥、IP 白名单、备份、磁盘、监控、审计 |
| 合规 | 交易所授权、资金安全、回滚预案 |
| 上线 | 测试网、canary、小资金、回滚演练 |

### 5.1 深币适配器

- 市价 / 限价 / 只减仓
- 开多 / 开空 / 平多 / 平空
- 逐仓 / 全仓
- 订单状态、部分成交、撤单、改单
- 持仓 / 成交 / 资金查询
- 保护止损设置与查询

### 5.2 LIVE 订单生命周期

- `Idempotency-Key`
- 订单状态机
- 重试 / 撤单 / 改单
- 部分成交
- 成交回报
- 重启对账
- 重复下单保护

### 5.3 风控闸门

- 成交额、价差、盘口深度
- 3σ 波动冷却
- 开收盘前后降敞口
- 交易日历
- 账户日亏损 / 最大回撤 / 连亏冷静期
- 单笔风险、层额度、总敞口、杠杆、强平缓冲
- kill switch / 只减仓

### 5.4 运维与合规

- API 密钥加密、轮换、IP 白名单
- 数据库备份 / 磁盘扩容（F03）
- 监控 / 告警 / 审计
- 管理员角色 / 清理入口
- 交易所合规、资金安全、回滚预案

---

## 6. 里程碑计划

假设团队：2 名后端 + 1 名前端 + 1 名量化/产品；测试网和深币凭据可及时提供。

| 阶段 | 时间 | 交付 |
| --- | --- | --- |
| P0 稳定与策略口径 | 第 1–2 周 | 修多标的跳过、启动追赶、硬编码凭据；统一 entry/zone/target 口径 |
| P1 模块化信号/告警 | 第 3–5 周 | 趋势、SMC 独立信号/告警；图表时间线；补齐 4 种告警 |
| P2 规则引擎 + 多周期 | 第 6–9 周 | 条件配置、版本化、MTF/HTF 状态机、规则 API |
| P3 仓位管理与回测 | 第 10–12 周 | 加仓/反手/TP1/TP2/移动止损；配置回测与归因 |
| P4 UI 编排器 | 第 13–15 周 | 可视化条件块、动作、历史信号预览、版本对比 |
| P5 回测优化 | 第 16–17 周 | 参数扫描、Walk-forward、MAE/MFE、样本外 |
| P6 实盘适配/风控 | 第 16–21 周 | 深币适配器、LIVE 限价、保护止损、对账、风控闸门 |
| P7 E2E/小资金 | 第 22–24 周 | 测试网、canary、小资金实盘、回滚演练 |

### 6.1 工期估算

| 范围 | 估算 |
| --- | --- |
| 可配置 PAPER 策略平台 | 10–14 周 |
| 全链路实盘下单 | 18–24 周（4.5–6 个月） |
| 仅 1–2 名工程师 | 6–9 个月 |

关键路径：

1. 深币 API / 测试网 / 凭据。
2. 规则引擎 + UI 编排器。
3. 风控闸门 + 保护止损 + 对账。
4. 数据迁移与生产回滚预案。

> “胜率优化”不应阻塞实盘。先跑通规则和风控，再用样本外数据优化；否则容易过拟合。

---

## 7. 验收标准

做到以下条件，才算完成：

1. 趋势、SMC、组合三层都能独立告警。
2. 能配置：
   ```text
   HTF 多 + LTF 多 + BOS + OB 回踩 → 开多
   HTF 多 + 新 bullish OB + 价格在 OB 内 + 拒绝确认 → 开多
   HTF 多 + LTF 空 + CHoCH + 溢价
   → 先进入观察，不直接开空
   → 反弹到 bearish OB/FVG 确认后才开空
   新 BOS → 默认等回踩 BOS/新 OB 再加仓
   HTF 翻转 + CHoCH → 先平多，等 OB 确认后再反手开空
   ```
3. 同一份配置可回测，能看胜率、期望值、最大回撤、MAE/MFE。
4. 计划记录规则版本、`zone_id`、`stop_source`。
5. 多标的、多周期、重启追赶都正常。
6. 实盘：开仓、保护止损、部分成交、撤单、对账、裸仓兜底全链路通过。
7. UI 能解释每个信号“为什么触发”，能对比配置版本。

---

## 8. 风险与前置条件

| 风险 | 影响 | 缓解 |
| --- | --- | --- |
| 深币测试网/凭据延期 | 实盘无法按期 | 现在启动申请；先做 PAPER + 模拟撮合 |
| 规则配置过复杂 | UI 难用、误配 | 先做 5–8 个模板，再开放高级条件 |
| 多周期状态竞争 | 信号重复/漏发 | 统一状态机，按组加锁与幂等 |
| 胜率过拟合 | 实盘表现差 | Walk-forward、样本外、交易成本、MAE/MFE |
| 迁移/回滚风险 | 生产停机 | 备份、灰度、回滚脚本、canary |
| 风控缺口 | 实盘亏损 | 先补齐 C02–C08 与 kill switch |

---

## 9. 近期行动项

1. 冻结规则配置 schema 和版本表。
2. 修复 P1：多标的跳过、启动追赶、硬编码凭据。
3. 把 `PURE_TREND` / `PURE_SMC` 暴露为独立信号和告警。
4. 实现规则引擎 v1：AND/OR + 趋势/SMC/区域条件。
5. 做 UI 编排器 v1：条件块 + 动作 + 历史信号预览。
6. 回测直接使用同一份配置，记录配置快照。
7. 同步启动深币测试网/凭据申请，避免实盘阶段被外部依赖卡住。
8. 确认 A12 四项产品口径，以及 CHoCH 默认只观察、反手/加仓默认规则。

---

## 10. 一句话

**当前平台有趋势策略、SMC 策略、固定融合策略和策略组合，但还没有“趋势状态 + SMC 事件 + 多周期 + 仓位管理”的可配置规则引擎。**

先把这一层做出来，再补深币、风控、保护止损和运维，才是完整的趋势 + SMC 实盘平台。
