# 指标 Phase II：Agent 工具 · 策略引用指标 · 序列计算缓存

日期：2026-10-16。三个子项均属主隔离（自定义指标仅本人可用/可见）。

## 1. Agent 工具（+3，总数 49→52）

| 工具 | 参数 | 说明 |
| --- | --- | --- |
| `list_custom_indicators` | — | 列出当前用户自定义指标（publicId/名称/状态/参数/序列） |
| `get_custom_indicator` | `publicId`(req) | 指标详情，含 Python 源码与 `lastError` |
| `create_indicator` | `name`(req) · `description` · `sourceText`(req) | 创建自定义指标，走 `CustomIndicatorService.create`（Python 校验+试跑；Pine 源码被 PineScriptGuard 400 拒绝并提示走导入转译） |

Pine 源码请先在指标页「导入转译」，再把产物交给 `create_indicator`。

## 2. 策略引用指标（strategy_runner）

`on_bar(ctx)` 新增 `ctx["indicator"](name, params=None)`：

- 返回 `[{openTime, values:{seriesKey: str}}]`，与 `ctx["bars"]` 同窗口对齐（指标契约 bars 为 camelCase，引擎自动做 snake→camel 适配）；
- 只能引用**策略属主本人**的 ACTIVE 自定义指标（`custom_indicators` 表，上限 50 个/人）；未知名/引用无权指标 → `KeyError`，仅该策略失败并进入 auto-ERROR 流程，不影响同事件其他策略；
- 缺省参数自动取 META `params` 的 `default`（与图表通道 `resolveParams` 对等）；显式传参如 `ctx["indicator"]("My RSI", {"len": 7})`；
- 计算复用 `indicator_compute.compute_series`（同进程，含静态防护与超时）；同事件内按 (name, params) memo，多策略共享一次计算。

注意：回测通道（backtest/engine.py 自建 ctx）暂未注入该键，属后续项。

## 3. 序列计算缓存（Java 进程内 LRU）

`GET /custom-indicators/{id}/series` 结果缓存（`CustomIndicatorSeriesCache`，上限 256 条）：

- **键**：publicId + 源码 SHA-256 + instrumentId + interval + limit + 归一化参数 + **最新源 K 线 openTime（新鲜度锚点）**。指标编辑（源码摘要变）或新 K 线落库（锚点变）自然失效，无需主动失效；
- 锚点取数与 `resolveBars` 同口径：派生周期无原生 bar 时回退 1d 源（`CandleService.latestSourceOpenTime`）；
- 命中直接回放 asOf+points，跳过取 K 线与 Python 计算（线上实测 180ms→20ms）。

## 测试

- Python：`tests/test_strategy_runner_indicator_ctx.py`（注入/默认参数/事件内 memo/失败隔离/跨用户隔离）
- Java：`AgentIndicatorToolsTest`（三工具装配）、`CustomIndicatorApiTest.series_secondCallHitsCache_andNewCandleInvalidates`（命中/参数分键/锚点失效）、`AgentApiTest` 工具计数 52
