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

V2 现已在副本上加入第一轮实验规则：

- BSL/SSL 扫流动性事件（Sweep）
- Sweep 前 IDM / 内部结构诱导（可开关）
- BOS/CHoCH 后 N 根内回踩（eventMaxAge）
- 回踩区域接近过滤（默认 30% 区域高度）
- Pin Bar / 吞没 / 收盘收回等精确入场确认
- 事件、区域、结构、确认的统一序列元数据
- TP1/TP2/TP3 目标元数据（1R / 2.5R / 3.5R）

V1 仍完全不变。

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

### 新增共享纯函数（只新增，不改 V1 调用）

```text
runtime/python/tradepulse_runtime/analysis/smc_core.py
```

新增：

- `core_liquidity_sweep`
- `core_detect_idm`
- `core_entry_confirmation`

V1 脚本没有调用这些函数，原有行为不变。

### V2 可配参数

平台 V2 策略参数元数据：

```text
requireSweep         默认 true   要求同向 BSL/SSL Sweep
requireIdm           默认 false  要求 IDM（先做 A/B，默认关闭）
requireConfirmation  默认 true   要求 Pin Bar / 吞没 / 收盘收回
requireZoneProximity 默认 true   要求入场价接近区域（默认 30% 区域高度）
eventMaxAge          默认 12     BOS/CHoCH 后多少根 K 线内允许回踩
sweepLookback        默认 12     向前寻找 Sweep 的 K 线数
zoneProximityRatio   默认 0.30   区域接近容差
```

> 默认严格过滤下可能出现 0 信号；可先关闭 `requireSweep` / `requireZoneProximity` / `requireConfirmation` 做 A/B。

---

## 3. 验证

```text
Python 全量：755 passed, 21 skipped
PlatformStrategySeederTest：1 passed
test_smc_v2.py：Sweep/IDM/确认/策略元数据测试通过
test_smc_strategy_parity.py + test_p0_acceptance.py：通过
```

V1 文件没有改动。

---

## 4. 当前 V2 的输出

新增 payload：

```text
entry / entry_mode = V2_CONFIRM_CLOSE
targets = [TP1(1R,50%), TP2(2.5R,30%), TP3(3.5R,20%)]
tp1 / tp2 / tp3
v2 = {
  eventAgeBars,
  sweep,
  idm,
  zoneNear,
  confirmation,
  sequence = {sweep,idm,event,zone,confirmation},
  required = {...}
}
```

注意：目前 plan/execution 仍只消费单 `target`，TP1/TP2/TP3 先作为信号元数据，尚未接分批执行。

---

## 5. 后续怎么改

1. 只在 V2 文件里继续加/调规则：
   - Sweep / IDM 参数调优
   - 内部结构 / 多周期 4 层
   - TP1/TP2/TP3 / trailing 执行
2. 修改平台脚本后，重启或重新 seed 平台策略版本；V1 不动。
3. 如需在图表/回放中展示 V2，先把 `runtime/.../chart_scripts/trend_smc_combo_v2.py` 编译成新的 chart artifact，再在图表研究层选择 V2。
4. 用 V2 回测/对照，确认有效后再决定是否复制为生产策略或替换默认；不要直接改 `TREND_SMC_COMBO`。
5. 默认严格过滤可能 0 信号；回测时先逐项关闭做对照，再决定默认参数。
