# 参考 Pine 脚本（第三方原件）

本目录收录用于「Pine 支持路线」评估的 TradingView 社区脚本原件。**仅作离线分析、转译器回归与数值对照用途**，不是产品代码依赖。

| 文件 | 脚本名 | 作者 | 许可 | 规模 |
| --- | --- | --- | --- | --- |
| `2026-11-27-supertrend-huayiqq.pine` | 超级趋势特殊形态策略 | huayiqq | **MPL 2.0** | 216 行，`strategy()` |
| `2026-11-27-smc-luxalgo.pine` | Smart Money Concepts | LuxAlgo | **CC BY-NC-SA 4.0** | 848 行，`indicator()` |

文件为原件逐字节复制（UTF-8 无 BOM、CRLF），未做任何修改。

## 许可证与使用边界（重要）

- **MPL 2.0**（超级趋势）：允许商用与再分发；修改后的文件需继续以 MPL 2.0 分发，并保留版权与许可声明。
- **CC BY-NC-SA 4.0**（SMC）：**禁止商业使用**；分发衍生作品须署名、且同样采用该许可。
- 结论：**SMC 仅可用于内部评估/研究**。平台若要商业化提供等价功能，必须自研实现，不得直接使用本文件或其衍生版本。

## 用途

1. **转译器覆盖度回归**：作为 P0/P1 阶段的高难度语料（详见 [实施计划](../../plans/2026-11-22-indicator-output-contract-mtf.md)）。
2. **运行时数值对照**：用 Pyne 跑原件，作为转译产物的 golden 对照。
3. **契约能力评估**：验证输出契约 v2（markers/bands/levels）与多周期取数是否够用。

## 实测状态（2026-11-22，本机）

| 脚本 | Pine → Python 转译器 | Pyne 运行时（300 根 BTCUSDT 1h） |
| --- | --- | --- |
| 超级趋势 | ❌ `line 29: unexpected indented line` | ✅ ok，2.4 s，11 个 plot + 30 events + 10 alerts |
| SMC | ❌ `line 157: type (UDT) 自定义类型不在 v1 子集` | ✅ ok，3.4 s，但 `drawings=0`（绘图对象未采集） |

**SMC 数据依赖实测**：`high` 30 · `low` 30 · `close` 10 · `open` 6 · `bar_index` 17 · `time` 41 · `request.security` 2 · **`volume` 0**；无订单簿/持仓量/资金费率/财务数据依赖。即纯价格行为指标，自建行情数据足够。

## 备注

- 两份脚本均含 `//@version=5`，属 Pine v5。
- 本目录不进任何运行时加载路径；测试需要时由用例显式读取。
