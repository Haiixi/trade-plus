# 双工作流拆分（2026-12-11）

> 目的：把剩余需求拆成两条可并行执行的机器/分支工作流，减少文件冲突与互相等待。
> 基线：`77997ca`（区域引擎、计划归因、测试修复已提交）。
> 原则：每个剩余 ID 只归一个主责工作流；跨工作流条目明确写“联调”。

## 0. 分支 / 工作区

| 工作流 | 建议分支 | 工作区 |
| --- | --- | --- |
| A 趋势策略与权限 | `features/261211-track-a-trend-permission` | 独立 worktree / 第二台机器 |
| B 平台产品与风控执行 | `features/261211-track-b-platform-risk` | 独立 worktree / 第二台机器 |

合并顺序建议：**A 先合入权限契约与策略 payload，B rebase 后合入**；B 的纯增量项（CI、部分告警、Pine 转译）可随时先合。

## 1. Track A：趋势 + SMC 后端闭环

目标：把趋势+SMC 从“能出信号”推进到“权限矩阵生效、计划可追溯、回测可验收”。

| ID | 任务 | 交付 |
| --- | --- | --- |
| B27 | 权限输入 | `trendRegime` / `trendStrength` / `htfStructureBias` / `atHtfStructurePoint` / `mtfZone` / `ltfTrigger` 的计算与 schema |
| B28 | R1–R8 矩阵 | 纯函数权限引擎 + 单测，覆盖 `VETO_LONG` / `VETO_SHORT` / `OBSERVE` / `RANGE_BOUND` / `BOTH_REDUCED` |
| B29 | 大级别结构点 | HTF 供给/需求、前高前低拒绝、HTF CHoCH、LH+LL 的定义与优先级 |
| B30 | `permission_states` | V55 迁移、状态机、Java 查询 API、可回放快照 |
| B31 | `MTF_PERMISSION` | 预检/执行闸门；与 Track B 的预检接口联调 |
| B32 | 权限影响仓位 | 半仓/拒绝/区间边缘的 `size_multiplier` 与计划风险接入 |
| B33 | 权限提醒 | `PERMISSION_CHANGED` / `DIRECTION_VETOED` / `REVERSAL_WATCH` 事件生产（投递由 B 负责） |
| B34 | 策略角色 | `TREND` / `STRUCTURE` 角色或 tag |
| B35 | 多周期绑定 | 同策略组执行/MTF/HTF 三周期契约 |
| B22 | 反向信号 | 先平后开；P0 默认只平，反向开仓需人工确认 |
| B25 | stop-out 冷却 | 止损离场后 3 根冷却；冷却期内禁止反向开仓 |
| B26 | MTF 冲突 | 冲突时不交易并产出 `MTF_CONFLICT` 事件（提醒由 B 投递） |
| B14 | tickSize | 策略/runner 消费 `ctx.tick_size`；数据源由 B 的 A08 提供 |
| B15 | 止损上限 | 8% 上限与单笔风险预算联动 |
| B20 | 归因 | signal → plan → order → alert 的 zone 维度补齐 |
| B41 | 回测指标 | 平均 R、期望值、拒单率等补齐（回测引擎部分） |
| B48 | 实盘计划链 | 计划/预检/执行链的 A 侧改造；DeepCoin 适配器由 B 的 A03/C25 提供 |
| C24 | M5 状态数据 | zones（已完成）+ `permission_states` + `regime_snapshots` 的 A 侧落库 |
| D10 | SMC 真实数据回放 | 真实 DB 数据回放测试（可与 B 的 F02 联调） |

**A 工作流交付标准**
- 同一段 K 线重复回放，权限状态、信号、区域、计划止损一致。
- R1–R8 每条有单测 + 至少一条端到端信号/计划用例。
- 信号 payload 包含 `permission`/`zone_id`/`thesis`/`trend_state`；计划包含 `stop_source`/`zone_id`。
- B22/B25/B26 有明确拒单/影子原因码。

**A 工作流主要文件**
- `runtime/python/tradepulse_runtime/analysis/*`、`strategy_runner/*`
- `platform-scripts/trend_smc_combo.py`
- Java `com.tradepulse.position/**`（计划/轮询器）、`com.tradepulse.permission/**`
- `V55–V59` 迁移
- 权限/计划相关的 Python/Java 测试

## 2. Track B：平台产品、风控执行与工程

目标：把“策略能力”产品化，并补齐风控/提醒/实盘/工程底座；不修改 A 的权限计算核心。

| 范围 | ID | 交付 |
| --- | --- | --- |
| 前端 | B36–B39、D07–D09、D14 | 图表读后端 zones、signal marker + thesis、区域面板、计划卡 `stop_source`、飞书图表 |
| 回测验收 | B42、B44–B47 | 纯趋势/纯 SMC 基线策略、三组对照、15m 稳定性、8 组手算入库；与 A 的 B41/B48 联调 |
| 账户/交易 | A01–A12 | 手续费配置、DeepCoin 适配器、LIVE 自动下单、管理员清理、零股全平、最小下单量、并发状态、PAPER 做空限制 |
| 流动性/波动/时段闸门 | C01–C09 | volMultiplier、成交额/价差/深度、3σ 冷却、开收盘降敞口、强平高杠杆、交易日历、闸门事件 |
| 告警 | C10–C13、C22、C35 | 免打扰、WebSocket/P95、飞书真实发图、渠道策略 |
| 执行与风控底座 | C14–C18、C23、C26–C29、C33 | 压力测试、Idempotency-Key、限额统一、自动平仓、分层盈亏、M4 演练、LIVE 限价/带止损/自动下单、并发状态 |
| 里程碑验收 | C19–C21、C30–C32、C34 | M1 手算、M2.5 升降级、滑点/手续费、A 股零股、加密步长、估值口径、多渠道路由/Kelly |
| 实盘 M6 | C25、E01 | DeepCoin TESTNET/实盘适配器 + 保护止损；与 A 的 B48 联调 |
| Backlog | E02–E04 | 实时标记价、手续费配置、自动再平衡 |
| 指标/转译 | D01–D06、D11–D13 | Supertrend/HA/Swing/request.security、当前 bar 预览、对象层、授权、900 对象抽稀 |
| 工程 | F01–F11 | CI、Testcontainers 连接池、备份/磁盘、默认 DB/密钥、管理员角色、监控、ESLint、测试数据清理 |

**B 工作流交付标准**
- 图表显示的 zones/signals 与后端 API 同源；计划卡可见 `stop_source`。
- 三组回测有胜率/平均 R/期望/最大回撤/拒单率。
- C01–C09 每条闸门有可配置规则 + 命中记录/告警。
- 全量 Testcontainers 套件稳定通过（先修连接池上限，再谈 CI）。
- LIVE 链路只在实际凭据/TESTNET 可用时启用，默认影子。

**B 工作流主要文件**
- `ui/**`（图表、计划卡、区域面板）
- `tradepulse-bootstrap/src/main/java/com/tradepulse/{risk,alert,paper,exchange,account,chart,indicator,web}/**`
- `runtime/python/tradepulse_runtime/indicator_compute*`、Pine 转译相关
- `runtime/python/tradepulse_runtime/backtest/**`、纯趋势/纯 SMC 策略文件
- `deploy/**`、CI 配置、`V60+` 迁移

## 3. 共享契约（先定后写）

### 3.1 权限 payload（A 产出，B 消费）

```json
{
  "permission": {
    "state": "LONG_ONLY|SHORT_ONLY|OBSERVE|BOTH_REDUCED|RANGE_BOUND|VETO_LONG|VETO_SHORT",
    "allowLong": true,
    "allowShort": false,
    "sizeMultiplier": "0.5",
    "reason": "R3: trend BULL + structure BULLISH",
    "inputs": {
      "trendRegime": "BULL",
      "trendStrength": "0.72",
      "htfStructureBias": "BULLISH",
      "atHtfStructurePoint": false,
      "mtfZone": "DISCOUNT",
      "ltfTrigger": "BOS"
    }
  }
}
```

### 3.2 `permission_states` 最小字段（A 落库，B 读取）

- `public_id UUID`
- `instrument_id` / `interval` / `account_id`（可空）/ `strategy_id`（可空）
- `state VARCHAR(24)`
- `allow_long` / `allow_short` BOOLEAN
- `size_multiplier NUMERIC`
- `reason VARCHAR`
- `inputs JSONB` / `snapshot JSONB`
- `bar_time TIMESTAMPTZ` / `created_at`

### 3.3 迁移编号

- A：`V55–V59`
- B：`V60–V69`
- 禁止两边同时占用同一编号；新增迁移先在本工作流文档登记。

### 3.4 冲突边界

- A 独占：`analysis/**`、`strategy_runner/**`、`trend_smc_combo.py`、`SignalPlanPoller`、`PositionPlanService`、`permission` 核心。
- B 独占：`ui/**`、`risk/**`、`alert/**`、`paper/**`、`exchange/**`、`account/**`、`chart/**`、`indicator/**`、`deploy/**`、CI。
- 共享但小改：`SecurityConfig`、`application.yml`、`pom.xml`；每次改动单独小提交，合并时先 rebase。
- 需求状态主文档只由 A 更新；B 在 `docs/references/requirements/progress-track-b.md` 记录进度，合并后由 A 汇总。

## 4. 启动顺序（两台机器都不空转）

**Day 1–2**
- A：B27/B28 权限输入与 R1–R8 纯函数 + 单测；发布 3.1/3.2 契约。
- B：B36–B38 图表读现有 zones API；B44/B45 纯趋势/纯 SMC 基线策略骨架；F01/F02 CI 与连接池。

**Day 3–5**
- A：B29/B30 `permission_states` + API；B34/B35 角色/多周期契约。
- B：B39 计划卡；C01/C05/C06/C07/C08 闸门；A02/A08/A09/A12。

**Week 2**
- A：B31–B33 闸门/仓位/事件；B22/B25/B26。
- B：B41/B42/B46/B47 回测验收；C11–C17 告警/执行底座。

**Week 3**
- A+B：B48/M6 联调；C25/C26–C29；全量一致性验收。

## 5. 外部阻塞（不占两台机器的主线）

- DeepCoin 凭据/TESTNET：A03/C25/C26–C29/B48
- 流动性/价差/深度数据源：C02–C04/C21
- 源码授权：D11/D12/F09
- DB 备份/磁盘：F03
- 真实飞书应用：C13/C22/D14

阻塞项先做接口/配置/影子实现，不阻塞 A 的权限/回测主线。
