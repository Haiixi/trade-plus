# 双工作流拆分（无文件冲突版，2026-12-11）

> 结论：可以拆成两个互不修改对方文件的并行工作流，但必须**按代码边界拆**，不能按“权限 / 前端 / 回测”这种功能主题拆。功能主题会共享 `SignalPlanPoller`、`PositionPlanService`、`strategy_runner`，必然冲突。
>
> 基线：`24f3a4b`。

## 0. 两条工作流

| 工作流 | 分支 | 机器职责 | 主要语言 |
| --- | --- | --- | --- |
| A | `features/261211-track-a-python-quant` | Python 量化策略、共享分析、回测、Pine 转译 | Python |
| B | `features/261211-track-b-platform` | Java 后端、UI、DB、执行/风控、运维 | Java / JS / SQL |

合并：两边文件集合不相交，正常 merge 即可；只有两个“接口契约”需要对齐，不是代码冲突。

## 1. Track A：Python 量化线

### 1.1 独占目录（B 不修改）

- `runtime/python/tradepulse_runtime/analysis/**`
- `runtime/python/tradepulse_runtime/strategy_runner/**`
- `runtime/python/tradepulse_runtime/backtest/**`
- `runtime/python/tradepulse_runtime/chart_scripts/**`
- `runtime/python/tradepulse_runtime/transpile/**`
- `runtime/python/tradepulse_runtime/strategy_signals.py`
- `runtime/python/tradepulse_runtime/chart_strategy_transpile.py`
- `runtime/python/tradepulse_runtime/indicator_transpile.py`
- `tradepulse-bootstrap/src/main/resources/platform-scripts/**`
- 上述模块的 Python 测试

### 1.2 负责的剩余需求

| ID | 任务 |
| --- | --- |
| B27 | 权限输入计算：`trendRegime` / `trendStrength` / `htfStructureBias` / `atHtfStructurePoint` / `mtfZone` / `ltfTrigger`，纯 Python |
| B28 | R1–R8 权限矩阵纯函数 + 单测 |
| B29 | 大级别结构点定义与优先级，纯 Python |
| B32 | 只输出 `sizeMultiplier` / `allowLong` / `allowShort`；执行侧由 B 做 |
| B34 | 策略角色 `TREND` / `STRUCTURE`（Python META + payload） |
| B35 | 执行/MTF/HTF 三周期绑定（Python 上下文与 META） |
| B15 | 策略侧 8% 止损上限与风险预算输出 |
| B14 | 消费 `ctx.tick_size`；顺带新增 `V55` 给 `instruments.tick_size` 与 Python 查询 |
| B41 | 回测指标：平均 R、期望值、拒单率等 |
| B42 | 纯趋势 / 纯 SMC / 趋势+SMC 对照实验（Python 侧） |
| B44 | 纯趋势可执行策略（对照基线） |
| B45 | 纯 SMC 可执行策略（对照基线） |
| B46 | 15m 同根 K 线稳定性回测 |
| B47 | 8 组手算用例入库（Python 测试） |
| D01–D05 | Supertrend / HA / Swing / request.security / 当前 bar 预览 |
| D10 | SMC 真实数据回放测试 |
| D15 | VWAP 文档同步（代码已实现） |

> A 不修改 Java、UI、DB 迁移（除 `V55` 的 `tick_size` 列）、执行引擎、风控/提醒。

## 2. Track B：平台产品线

### 2.1 独占目录（A 不修改）

- `tradepulse-bootstrap/**`（Java、资源、`V56+` 迁移、平台策略 seeder）
- `ui/**`
- `runtime/python/tradepulse_runtime/execution_engine/**`
- `runtime/python/tradepulse_runtime/fusion_engine/**`
- `runtime/python/tradepulse_runtime/marketdata_collector/**`
- `runtime/python/tradepulse_runtime/main.py`
- `deploy/**`、CI、运维脚本
- Java/UI 测试

### 2.2 负责的剩余需求

| 范围 | ID |
| --- | --- |
| 区域/信号/计划接线 | B10、B20、B22、B25、B26、B30、B31、B32（执行侧）、B33、B48 |
| 前端 | B36–B39、D06–D09、D13、D14 |
| 账户/交易 | A01–A12 |
| 流动性/波动/时段闸门 | C01–C09 |
| 告警 | C10–C13、C22、C35 |
| 执行/风控底座 | C14–C18、C23、C26–C29、C33 |
| 里程碑验收 | C19–C21、C24、C30–C32、C34 |
| 实盘 M6 | C25、E01 |
| Backlog | E02–E04 |
| 工程 | F01–F11 |

> B 不修改 A 的 `analysis/strategy_runner/backtest/chart_scripts/transpile` 与平台策略脚本。B 需要纯趋势/纯 SMC 策略时，只新增 `runtime/python/tradepulse_runtime/strategies/**` 下的新文件，不碰 A 的目录。

## 3. 两个接口（唯一的跨线约定）

### 3.1 权限 payload（A 产出，B 消费）

冻结 JSON 结构：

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

- A 只负责往信号 payload 写 `permission`。
- B 的 `SignalPlanPoller` / plan 计算读取 `permission`，做 `permission_states` 落库、`MTF_PERMISSION` 闸门、半仓/拒绝、提醒。
- 两边都不需要修改对方的代码。

### 3.2 `instruments.tick_size`

- A 在 `V55__instrument_tick_size.sql` 加列，并在 Python 查询中消费。
- B 的 A08 最小下单量/步长元数据使用 `V56+`，不复用 `V55` 编号。
- 这是唯一一个 A 触达 Java 迁移目录的点，文件名不同，无冲突。

## 4. 零冲突规则

1. A 不提交 `tradepulse-bootstrap/src/main/java/**`、`ui/**`、`deploy/**`。
2. B 不提交 A 的 8 个 Python 目录与平台策略脚本。
3. B 需要新 Python 文件时，只放 `runtime/python/tradepulse_runtime/strategies/**` 和 `runtime/python/tests/test_acceptance_*.py` 新文件。
4. 迁移编号：A=`V55`，B=`V56–V69`。
5. 需求总文档不在两边直接改；A 写 `progress-track-a.md`，B 写 `progress-track-b.md`，合并后统一更新。
6. `application.yml`、`SecurityConfig`、`pom.xml` 只由 B 修改；A 需要配置时通过已有 `ctx`/payload 传递。
7. 两边各自跑自己的测试；A 跑 Python 全量，B 跑 Java 定向/全量。

## 5. 启动顺序

**第一轮（互不等待）**
- A：B27/B28 权限纯函数 + payload 契约；B44/B45 基线策略骨架。
- B：B36–B38 图表接现有 zones API；F01/F02 CI 与连接池；A02/A08/A09/A12。

**第二轮**
- A：B29/B30 结构点与状态输出；B41/B46/B47 回测验收。
- B：B30–B33 `permission_states`/闸门/半仓/提醒；C01–C09 闸门。

**第三轮**
- A：B14/B15/B34/B35；D01–D05/D10。
- B：B20/B22/B25/B26；B39/B48；C10–C18。

**收口**
- A+B 只做接口联调：权限 payload 消费、tick_size、B48 实盘计划链。
- 外部阻塞（DeepCoin 凭据、流动性数据、源码授权）不阻塞两条线的前两轮。

## 6. 外部阻塞

- DeepCoin 凭据/TESTNET：B 的 A03/C25/C26–C29/B48
- 流动性/价差/深度数据：B 的 C02–C04/C21
- 源码授权：D11/D12/F09
- DB 备份/磁盘：F03
- 真实飞书应用：C13/C22/D14

这些先做接口、配置、影子实现，不占用 A 的权限/回测主线。
