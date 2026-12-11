# Track A 进度：Python 量化线

> 分支：`features/261211-track-a-python-quant`
> 基线：`5eef0b7`；本文件只由 Track A 更新。

## 已完成

| ID | 状态 | 说明 |
| --- | --- | --- |
| B14 | ◐ | `V55` 增加 `instruments.tick_size`；runner 读取并注入 `ctx.tick_size`/`tickSize`，区域缓冲与计划 payload 已消费。待行情/标的同步回填数值 |
| B15 | ◐ | 策略 8% 上限改为 `params.max_stop_pct` 可配；payload 输出 `stop_pct`/`max_stop_pct`；与单笔风险预算联动仍由 B 的计划侧完成 |
| B27 | ✅ | `permission_core.py`：`core_trend_regime`、`core_trend_strength`、`core_htf_structure_bias`、`core_htf_structure_point`、`core_mtf_zone`、`core_ltf_trigger` |
| B28 | ✅ | R1–R8 矩阵 `core_permission_state`，输出 `state/allowLong/allowShort/sizeMultiplier/reason/checks` |
| B29 | ✅ | HTF 供需区、前高/前低拒绝、HTF CHoCH、LH+LL/HH+HL 结构点，优先级 R1/R2 > R3/R4 > R5/R6 > R7 > R8 |
| B41 | ◐ | `BacktestState` 增加 `signal_count`、`skipped_signals`、`closed_pnls`、`r_multiples`、`average_r`、`expectancy`、`rejection_rate`；DB 列由 B 持久化 |
| B42 | ✅ | `backtest/compare.py` + 真实 ETH 15m/BTC 1h 对照报告（`docs/references/backtest/2026-12-11-track-a-three-way.md`）；平台 seeder/UI 由 B 后续接入 |
| B44 | ◐ | 新增 `platform-scripts/pure_trend.py`，ATR 止损、2R 止盈；平台 seeder 注册由 B 完成 |
| B45 | ◐ | 新增 `platform-scripts/pure_smc.py`，结构事件 + 区域止损；平台 seeder 注册由 B 完成 |
| B46 | ✅ | `test_p0_acceptance.py`：15m 重放一致性 + 区域止损反推手数 |
| B47 | ✅ | `test_hand_calculations.py`：8 组 ETH 2x/短线波段/窄常规宽区域手算 |
| D01 | ✅ | `ta.supertrend(factor, atrPeriod)` 元组转译 + `_supertrend` helper；非标准 `ta.supertrend(ta.atr(...), factor)` 仍作为已知缺口报清晰错误 |
| D02 | ✅ | Heikin Ashi `var haOpen` + `haOpen :=` 递归模式降为 `_heikin_ashi_open` helper；通用 `:=` 仍不在 v1 子集 |
| D03 | ✅ | Swing Points `for i = 0 to right` + `ph/pl :=` 模式降为 `_swing_flags` helper；通用 `for` 仍不在 v1 子集 |
| D04 | ✅ | `request.security(sym, "D"/"1D"/"60"/"4H"..., close)` 支持日线及分钟/小时周期，严格使用已完成的上一桶收盘（无未来函数）；不支持的周期明确拒绝 |
| D05 | ◐ | 后端 `preview_bar` + revision/varip 测试已存在并全绿；预览层默认开关/前端入口由 B 控制 |
| D10 | ✅ | 真实 BTC-USDT 1d/4h fixture 回放护栏已运行；本地 Postgres 807 根 ETH 对齐用例在无 DB 时按设计 skip |
| D15 | ✅ | VWAP 文档已补 2026-12-11 实现说明 |

## 对外契约（已冻结）

策略 payload 新增：

```json
{
  "permission": {
    "state": "LONG_ONLY|SHORT_ONLY|OBSERVE|BOTH_REDUCED|RANGE_BOUND|VETO_LONG|VETO_SHORT",
    "allowLong": true,
    "allowShort": false,
    "sizeMultiplier": 0.5,
    "reason": "R3...",
    "inputs": {
      "trendRegime": "BULL",
      "trendStrength": "0.72",
      "htfStructureBias": "BULLISH",
      "atHtfStructurePoint": false,
      "atHtfBearPoint": false,
      "atHtfBullPoint": false,
      "htfStructureReasons": {"BEAR": [], "BULL": []},
      "mtfZone": "DISCOUNT",
      "ltfTrigger": "BOS",
      "ltfDirection": "BULL",
      "price": "2000",
      "rangeLow": "1900",
      "rangeHigh": "2100",
      "rangeTolerance": "5"
    }
  },
  "size_multiplier": 0.5,
  "strategy_role": "TREND_STRUCTURE",
  "timeframes": {"execution": "15m", "mtf": null, "htf": "1h"},
  "stop_pct": "0.0325",
  "max_stop_pct": "0.08",
  "tick_size": "0.01",
  "tickSize": "0.01"
}
```

- 旧信号可能没有 `permission`；B 侧必须按 `permission == null` 放行（兼容路径）。
- `sizeMultiplier` 只表示建议仓位比例；B 的计划侧负责乘到 `riskPct`/手数。
- `strategy_role` 为 Python 侧角色；B 如需 DB tag，由 B 自行映射。
- `timeframes.mtf` 目前可能为 null；B35 的三周期绑定由 B 的 Java/配置侧完成。

## 待办（A 继续）

- A 侧代码任务已清空；剩余均为 B 接线或可选增强：
  - D05 前端默认开关/入口（B）
  - B41 `backtest_results` 列与透传（B 加列后 A 提交 `backtest/db.py`）
  - B42 平台 seeder/UI（A 报告已完成）
  - B44/B45 平台 seeder 注册
  - B34/B35 DB tag/三周期绑定
  - B14 tick_size 数值回填（B 标的同步）
  - B15 单笔风险预算联动（B 计划侧）
- 可选增强：通用 `:=`/`for`、`ta.supertrend(ta.atr(...), factor)` 旧式写法、`request.security` 周/月周期。

## 验证

- Python 全量：`663 passed, 5 skipped`（本批次完成时）。
- 新增测试：`test_permission_core.py`、`test_baseline_strategies.py`、`test_hand_calculations.py`、`test_p0_acceptance.py`、`test_backtest_compare.py`。
