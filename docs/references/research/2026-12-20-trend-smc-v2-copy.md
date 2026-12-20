# 趋势 + SMC V2 实验副本说明

> 日期：2026-12-20  
> 分支：`features/261220-trend-smc-v2-copy`  
> 目的：复制现有趋势 + SMC 策略作为 V2 实验版本，后续修改 V2，不影响当前 V1 生产策略。

---

## 1. 当前原则

```text
V1：trend_smc_combo.py / TREND_SMC_COMBO 保持不动
V2：trend_smc_combo_v2.py / TREND_SMC_COMBO_V2 独立实验
```

V2 目前与 V1 逻辑一致，只改了名称、builtinKey、文件名和顶部说明；没有新增规则。

---

## 2. 新增/修改文件

### 新增 V2 策略脚本

```text
runtime/python/tradepulse_runtime/chart_scripts/trend_smc_combo_v2.py
tradepulse-bootstrap/src/main/resources/platform-scripts/trend_smc_combo_v2.py
```

说明：

- 平台脚本用于策略执行/回测（`TREND_SMC_COMBO_V2`）。
- 图表脚本副本用于后续编译 V2 图表 artifact；当前生产图表仍使用 V1 artifact，未改动。

### 平台策略 seed

文件：

```text
tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/service/PlatformStrategySeeder.java
```

新增：

```text
builtinKey : TREND_SMC_COMBO_V2
script     : trend_smc_combo_v2.py
name       : 趋势 + SMC 联动策略 V2（实验）
role       : TREND_STRUCTURE
group      : null（不进入现有 TREND_SMC 调度组）
timeframe  : null
barInterval: 15m
execution  : 默认 OFF
```

V2 会作为独立平台策略出现，但不属于现有 `TREND_SMC` 三周期组，也不自动订阅/自动执行。

### 测试

```text
tradepulse-bootstrap/src/test/java/com/tradepulse/strategy/PlatformStrategySeederTest.java
```

补了 V2 seed 查询和参数元数据断言。

---

## 3. 验证

```text
Python py_compile：通过
PlatformStrategySeederTest：1 passed
test_smc_strategy_parity.py + test_p0_acceptance.py：6 passed
```

V1 文件没有改动。

---

## 4. 后续怎么改

1. 只在 V2 文件里加新规则：
   - BSL/SSL sweep
   - IDM / internal structure
   - 精确入场确认
   - 状态机
   - TP1/TP2/TP3 / trailing
2. 修改平台脚本后，重启或重新 seed 平台策略版本；V1 不动。
3. 如需在图表/回放中展示 V2，先把 `runtime/.../chart_scripts/trend_smc_combo_v2.py` 编译成新的 chart artifact，再在图表研究层选择 V2。
4. 用 V2 回测/对照，确认有效后再决定是否复制为生产策略或替换默认；不要直接改 `TREND_SMC_COMBO`。
