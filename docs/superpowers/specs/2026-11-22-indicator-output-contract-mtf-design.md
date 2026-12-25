# 指标输出契约扩展与多周期取数设计（Pine 路线决策）

- 状态：草案（2026-11-22，待审）
- 关联：[自定义指标设计](2026-10-10-custom-indicators-design.md) · [指标转译设计](2026-10-14-indicator-transpile-design.md)
- 触发：实测「超级趋势」「SMC（LuxAlgo）」两个 TradingView 脚本后确认，当前指标契约只有 `line`/`histogram` 两种输出、且 `ctx` 只有单一周期，导致价格行为类指标（结构、订单块、区间）无法落地

---

## 1. 背景与实测结论

### 1.1 现状

| 维度 | 现状 |
| --- | --- |
| 自定义指标源码 | Python `META` + `compute(ctx)`，白名单沙箱 |
| 输出契约 | `series: [{key, type: line\|histogram, color}]`，≤6 条 |
| `ctx` | `{params, bars}`，**仅当前周期** |
| Pine 转译 | Pine v5 子集 → Python（规则引擎），转译不落库 |
| 策略 | Python `on_bar`；方言 PINE_LIKE/PINE_SCRIPT/AISCRIPT 转译 |

### 1.2 实测（2026-11-22，本机）

**转译器覆盖率**：16 个常见 TV 指标通过 10 个（62%）。

| 失败项 | 原因 |
| --- | --- |
| 布林带（`[len, mult] = [input.int(...), ...]`） | 列表字面量不支持 |
| VWAP | `ta.vwap` 未实现 |
| Supertrend | `ta.supertrend` 未实现 |
| Heikin Ashi | `var` + `:=` 不支持 |
| 摆动高低点 | `for` 块不支持 |
| 跨周期日线 | `request.security` 不支持 |

> 2026-12-11 更新：`ta.vwap` 已由 `indicator_transpile` 实现并有测试覆盖（见 `runtime/python/tests/test_indicator_transpile*`）；本表保留 2026-11-22 的实测快照，其余项状态以最新转译器测试为准。

**用户提供的两个真实脚本**：

| 脚本 | 规模 | 转译器 | 开源运行时（Pyne 0.7.3） |
| --- | --- | --- | --- |
| 超级趋势（strategy） | 216 行，11 个 `var` 状态 | ❌ line 29（`if` 块） | ✅ 300 bar / 2.4 s，11 个 plot + 30 events + 10 alerts |
| SMC（LuxAlgo） | 848 行，14 UDT、25 函数、36 循环 | ❌ line 157（`type`） | ✅ 300 bar / 3.4 s，但 `drawings=0`（绘图对象未采集） |

**SMC 数据依赖实测**（关键词统计）：`high` 30 · `low` 30 · `close` 10 · `open` 6 · `bar_index` 17 · `time` 41 · `request.security` 2 · **`volume` 0** · 订单簿/持仓量/资金费率/财务 **0**。

结论：**SMC 是纯价格行为指标，不依赖任何 TradingView 专有数据**；自建行情数据足够，缺的是「多周期取数」与「绘图/区间输出」。

---

## 2. 目标与非目标

**目标**

1. 指标输出契约从「只有折线/柱」扩到「折线/柱 + 标记点 + 区间带 + 水平线」，使结构类指标（BOS/CHoCH、订单块、FVG、支撑阻力）可落地。
2. `ctx` 支持按需取其他周期 bars，等价于 `request.security`，并显式区分 `lookahead` 语义。
3. 明确 Pine 支持路线，不再反复摇摆（转译器为主，开源运行时为对照，不内嵌 TV 图表）。

**非目标**

- 不做完整 Pine 运行时（不追求 100% 语义兼容）。
- 不引入绘图自由绘制（任意折线/矩形/文字标注），本期只做受控的四类输出。
- 不在本期内嵌 TradingView Charting Library。
- 不改动策略运行时的信号契约。

---

## 3. 路线决策

| 方案 | 覆盖速度 | 可控性 | 数据闭环 | 结论 |
| --- | --- | --- | --- | --- |
| A. 扩展 Pine 转译器 | 慢（逐条补语义） | **高**（产物是可读 Python，可改可测） | ✅ 天然一致 | **主线** |
| B. 引入 Pyne 运行时 | 快（超级趋势/SMC 实测可跑） | 低（黑盒，语义偏差难 patch） | ⚠️ 需另接绘图与策略 | **仅作对照 oracle / 兜底** |
| C. 内嵌 TradingView Charting Library | — | 低（私有仓库、不可再分发） | ❌ 指标数值拿不回后端 | **不做** |
| D. TV Alert → Webhook 入站 | 快 | 中 | ⚠️ 仅实盘、不可回测 | **后续可加，与本设计解耦** |

**关键事实**：Charting Library 官方文档明确「Pine Script 不支持」，内嵌后再也无法直接使用社区 Pine 脚本（SMC 即属此类），且指标数值不暴露给后端，无法进入信号/回测/Agent 链路。故排除。

**决策**

1. 指标能力主线 = 扩展转译器（P0 补洞 → P1 块/状态 → P2 输出契约 → P3 多周期）。
2. Pyne 仅用于：① 转译结果的数值对照（golden test）；② 转译失败的临时兜底。不作为产品依赖。
3. 不内嵌 TV 图表；图表继续走 `lightweight-charts` + 自绘。

---

## 4. 设计

### 4.1 输出契约 v2

现有 `series` 保留（向后兼容），新增三类输出，统一放在 META 的 `outputs` 里：

```python
META = {
    "overlay": True,
    "warmup": 250,
    "params": [{"key": "len", "type": "int", "default": 20}],
    "series":  [{"key": "basis", "type": "line", "color": "#878b94"}],   # v1，保留
    "markers": [{"key": "bos", "shape": "label_up|label_down|circle|cross",
                 "text": "BOS", "color": "#089981",
                 "location": "above|below|at"}],                          # v2 新增
    "bands":   [{"key": "ob", "color": "#2157f3", "opacity": 0.15}],      # v2 新增
    "levels":  [{"key": "pivot", "style": "solid|dashed|dotted",
                 "color": "#F23645"}],                                    # v2 新增
}
```

`compute(ctx)` 返回值按 key 分组：

```python
return {
    "series":  [{"openTime": ts, "values": {"basis": 123.4}}, ...],
    "markers": [{"openTime": ts, "key": "bos", "text": "BOS"}],           # 单点事件
    "bands":   [{"from": ts1, "to": ts2, "key": "ob",
                 "top": 101.2, "bottom": 99.8}],                          # 区间
    "levels":  [{"openTime": ts, "key": "pivot", "value": 100.5}],        # 逐点水平线
}
```

约束：

- `series ≤ 6`（沿用）；`markers` / `bands` / `levels` 各 ≤ 6 个 key，`markers` 点数 ≤ 2000，`bands` 区间数 ≤ 500，与前端 `max_labels_count/max_boxes_count` 量级对齐。
- 每个输出点的 `openTime` 必须存在于请求的 bars 内（沿用现有校验）。
- `overlay` 语义：`series` 叠加主图或副图；`markers` 依附主图；`bands`/`levels` 依附主图。

### 4.2 `ctx` 扩展：多周期与 lookahead

```python
ctx = {
    "params": {...},
    "bars": [...],                        # 当前周期（不变）
    "tf": lambda interval: [...],         # 新增：取其他周期 bars（已按当前 bar 对齐）
    "lookahead": "strict" | "tv",         # 新增：语义开关
}
```

- `ctx["tf"]("1d")` 返回**与当前 bars 等长、逐 bar 对齐**的高周期 bars（未收盘处按语义裁剪）。
- `lookahead="strict"`（默认）：只暴露**已收盘**的高周期 bar，无未来函数。
- `lookahead="tv"`：暴露进行中的高周期 bar，与 TradingView `barmerge.lookahead_on` 行为对齐；**回测强制 strict**，UI 上标注风险。
- 支持周期集合沿用 `Intervals`（`5m/15m/1h/4h/1d/1w/1M/1y`），非原生周期由聚合器派生。

### 4.3 数据模型

- `custom_indicators` 新增 `outputs JSONB NOT NULL DEFAULT '{}'`（Flyway **V29**），存 markers/bands/levels 的**声明**；`series` 列保留以兼容 v1。
- 无需新增表；`params_schema`、`source_text`、`status` 复用。
- 校验三连（ast → META 结构 → 合成数据试跑）扩展为四连：增加「outputs 结构 + key 唯一 + 点数上限」。

### 4.4 沙箱与配额

- 沿用 `indicator_compute` 白名单沙箱；新增 `ctx["tf"]` 由宿主注入，**不允许**指标自行读取文件/网络。
- bars 上限从 20 000 维持；多周期请求的每周期 bars ≤ 5 000，总内存按 4 个周期封顶。
- 超时：`INDICATOR_EXEC_TIMEOUT` 默认 5 s；带多周期的请求放宽到 8 s。
- 高周期数据缺失时：指标收到短序列并在 `warnings` 里返回提示，不直接 FAIL。

### 4.5 缓存

缓存键扩展为 `(publicId, sourceSha256, instrumentId, interval, limit, paramsKey, latestSourceOpenTime, tfKey, lookahead)`；`tfKey` 为实际取过的周期集合排序拼接。

### 4.6 兼容性

- 旧指标（只有 `series`）行为不变；`outputs` 缺省 `{}`。
- 前端未升级时忽略未知字段。
- 转译器产出的 Python 仍只写 `series`，后续 P2 阶段再产出 markers/bands。

---

## 5. 前端渲染要求

| 输出 | 渲染方式 | 依赖能力 |
| --- | --- | --- |
| `series` | 现有 line/histogram | 已有 |
| `markers` | bar 上/下方小标签或圆点 | lightweight-charts `createSeriesMarkers` / primitive |
| `bands` | 区间填充（两值间） | 需自绘 primitive（lightweight-charts 无内建 band series） |
| `levels` | 水平线（可跨全图） | `createPriceLine` 或 line series |

备选：若 band/marker 自绘成本过高，评估切换到 **KLineChart**（内建画线工具与指标），但需重写现有图表页。

---

## 6. 分期与验收

| 阶段 | 内容 | 验收 |
| --- | --- | --- |
| **P0**（0.5–1 天） | 转译器补洞：列表字面量、`ta.vwap`/`math.sum` 等白名单、`plot(offset=)` 真位移、条件颜色映射 | 16 例语料通过率 62% → ≥75% |
| **P1**（1–2 周） | 转译器补 `var/varip`、`:=`、`if/else`、`for/while` | 语料通过率 ≥85%；Supertrend 转译成功且数值与 Pyne 对照一致 |
| **P2**（2–3 天） | 输出契约 v2 + 沙箱校验 + 前端 markers/bands/levels | 一个「BOS/CHoCH + 订单块」SMC 子集指标可上图 |
| **P3**（1–2 天） | `ctx["tf"]` 多周期 + lookahead 开关 | SMC 的 MTF 高低点可用；strict/tv 两模式数值可对照 |
| **P4**（可选） | 超级趋势转成策略；SMC 完整子集 | 回测可跑，与 Pyne 交易序列对照 |

---

## 7. 风险与未决问题

1. **语义偏差**：转译器与 Pyne 都是「近似 Pine」，`ta.*` 的 seed、`na` 传播、`bar_index` 基准都可能与 TradingView 有差异。对策：建立 golden test（固定标的/周期，逐点 diff 三方数值：转译产物、Pyne、TV 图表导出）。
2. **`lookahead` 未来函数**：`tv` 模式与 TV 一致但回测失真，必须在执行链路强制 `strict`。
3. **许可证**：SMC 为 **CC BY-NC-SA 4.0**（禁止商业使用、衍生需同协议）；超级趋势为 MPL 2.0。商用前需替换自研实现。
4. **前端自绘成本**：lightweight-charts 无 band 原生支持，若 primitive 方案受阻，需重新评估图表库选型。
5. **多周期数据缺口**：A 股目前仅 1d 与部分盘中周期，跨周期指标可能因数据缺失降级。

---

## 8. 附录：实测记录（2026-11-22）

- 16 例语料：RSI/MACD/EMA/ATR/Stoch/Donchian/成交量均线/条件着色/位移线 通过；布林带/VWAP/Supertrend/HeikinAshi/摆动点/跨周期 失败。
- 单点探测：`close[1]`、`nz()`、`ta.cum` 已支持；`ta.vwap`、`math.sum`、列表字面量、`if` 块 不支持。
- Pyne 0.7.3 实测（300 根 BTCUSDT 1h）：RSI 690 ms、Supertrend 594 ms、SMC 3.4 s、超级趋势 2.4 s（均 `ok=true`）。
- 环境：Python 3.12.14；数据来自本机 PostgreSQL `candles` 表。

**参考脚本原件**（第三方，许可证见各文件头）：

- [`references/pine/2026-11-27-supertrend-huayiqq.pine`](../references/pine/2026-11-27-supertrend-huayiqq.pine) — 超级趋势（MPL 2.0，216 行）
- [`references/pine/2026-11-27-smc-luxalgo.pine`](../references/pine/2026-11-27-smc-luxalgo.pine) — SMC（CC BY-NC-SA 4.0，848 行，**禁止商用**）
- 目录说明：[`references/pine/README.md`](../references/pine/README.md)
