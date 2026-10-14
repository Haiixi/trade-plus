# 指标转译设计（Pine Script v5 子集 → 自定义指标）

- 状态：已确认（2026-10-14，方言按用户现有 Pine Script v5 源码定为首个）
- 关联：[自定义指标设计](2026-10-10-custom-indicators-design.md)（转译产物即自定义指标，复用其全部基建）

## 1. 目标

把外部指标源码转译为本系统自定义指标源码（`META` + `compute(ctx)`），**预览后保存**，保存后即为普通自定义指标（改参/上图表/再编辑/再复制）。转译器不落库，保存走既有 create 三层校验——转译产物的最终安全网是沙箱试跑。

## 2. 架构

```
前端「导入转译」(方言选择，默认 AUTO)
  → POST /api/v1/custom-indicators/transpile {dialect, sourceText, name?}
  → Java IndicatorRuntimeClient（HTTP 优先 / 子进程兜底，与校验通道同款）
  → Python indicator_transpile 模块
      AUTO 识别（//@version=5 或 indicator( → PINE_V5，否则报错）
      PINE_V5 子集：词法 → 行式语法 → 降级 → 代码生成
      产物过 validate_source（含合成数据试跑）→ status OK 才返回
  → 返回 {status, sourceText, warnings[], error?}（不落库）
  → 前端编辑器预览（警告黄条）→ 用户「保存」→ 既有 create 链
```

## 3. Pine v5 子集（Phase A 规则引擎范围）

**支持**：
- 头部：`//@version=5`、`indicator("name", overlay=…)`（title/overlay 提取；`strategy(` 明确报错指走策略转译）
- 语句：赋值（`=`）、元组解构（`[a,b,c] = ta.macd(…)`）、`plot(…)`、`hline(…)`（→ 常量线）；`//` 注释；尾随运算符/逗号续行
- 表达式：三元 `?:`、`and/or/not`、比较、`+ - * / %`、一元负号、调用、序列下标 `close[1]`（→ REF）、`na`/`nz`；**全部按元素级（elementwise）语义降级**，None 按_na_传播
- 输入：`input.int/float`（→ META params，minval/maxval/max 8 个）；`input.source` 固定为 close + 警告；`input.bool/string` 固定为默认值 + 警告
- 函数：`ta.` sma/ema/rma/wma/highest/lowest/stdev/dev/tr/atr/rsi/macd(元组)/stoch/change/cum/crossover/crossunder/cross/barssince；`math.` abs/max/min/pow/sqrt/log/exp/round/floor/ceil/sign/avg；基础序列 open/high/low/close/volume/hl2/hlc3/ohlc4
- `plot`：title/color（命名色与 #hex 映射）/style（histogram→histogram，area/circles 等降级 line + 警告）；1..6 条输出线（META 上限）

**明确拒绝**（错误带行号，提示后续可用 LLM 通道）：`if/for/while/switch` 语句块、`:=` 再赋值与 `var` 状态累积、函数定义 `f(x)=>`、`request.security`、`strategy.*`、`label/table/box`、`time` 系列、数组/矩阵。

**跳过并警告**：`bgcolor/hline` 以外的绘图装饰（plotshape/plotchar/fill/linewidth/格式参数等）。

## 4. 代码生成模型

产物结构：helper 前导（仅发射用到的 `_ew/_add/…/_sma/_ema/…`，纯循环实现、无 import、过白名单沙箱）+ `META`（overlay/warmup=250/params/series）+ `compute(ctx)`：

1. 基础序列物化为 list（用到才发射）；
2. 语句按序降级为 Python 赋值：`ta.sma(close, 5)` → `u_x = _sma(close, 5)`；`close[1]` → `_ref(close, 1)`；`a + b` → `_add(a, b)`（标量广播、None 传播）；
3. 每个 plot 的表达式先物化为 list，末尾统一 per-bar 输出（None→缺 key、bool→0/1）。

## 5. API

`POST /api/v1/custom-indicators/transpile`（Bearer JWT）`{dialect: "PINE_V5"|"AUTO", sourceText ≤256KB, name?}` → `200 {status:"OK"|"FAILED", sourceText?, warnings:[…], error?, meta?}`；不落库。Python 内部端点 `/v1/indicators/transpile` 与 CLI mode=transpile 同构。

## 6. 测试

1. 构造级单测：输入/元组/下标/三元/histogram/色映射/AUTO 识别/逐条拒绝分支；
2. **闭环**：全部成功用例的产物必须过 `validate_source`（合成试跑）；
3. **语义比对**：`ta.sma(close,5)` 产物与内置 SMA 模板 fast=5 在合成 bars 上数值一致（容差）；`ta.macd` 与内置 MACD 模板一致；
4. Java MockMvc：transpile 200/FAILED 透传、非法 dialect 400、未登录 401；
5. E2E：真实 Pine 指标脚本（RSI/MACD/BB 三份典型源码）→ 转译 → 保存 ACTIVE → 图表可用；用户自有源码到位后再做实弹验收。

## 7. 分期

- **A（本刀）**：上述全部；
- **B**：LLM 通道（Agent `transpile_indicator` 工具 + 校验失败自动重试环）、TDX_LIKE 方言、子集扩展（if/var 状态）；
- **C**：MAI/EasyLanguage 等按 README 既定路线；TDX 条件公式→策略侧桥接。
