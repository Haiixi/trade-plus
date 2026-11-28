# 指标/策略图表 · 证据与兼容矩阵（AC-12）

本文件是 AC-12 的交付物：按「原稿 × 选项 × 市场 × 模式」列出证据等级、可复跑命令与未达条件。
交付记录（`2026-11-28-indicator-strategy-chart-delivery.md`）里的 AC 状态表引用这里的行号。

## 1. 证据等级

| 代号 | 含义 | 判定 |
| --- | --- | --- |
| **L** | 本地语义：本仓库实现 + 自动测试（含逐根对照、几何断言） | 可复跑，机器判定 |
| **P** | 原平台比对：TradingView 同源导出与逐截点标注 | **缺**（无有权导出） |
| **R** | 盘中实录：有序未收盘记录复播 | **缺**（无合格实录） |
| **D** | 分发权限：可再分发的授权范围 | 部分（见 §2） |

只有 L 等级的证据是本次可交付的；P/R 逐项列在 §4，写明缺什么、谁能提供、拿到后怎么恢复验收。

## 2. 来源与授权

| 原稿 | 位置 | 来源/署名 | 授权（原稿自带声明） | 本仓库用途 | 分发判断 |
| --- | --- | --- | --- | --- | --- |
| SMC 结构/分析（LuxAlgo Smart Money Concepts） | `docs/references/indicator/SMC.txt` | `// © LuxAlgo` | **CC BY-NC-SA 4.0**（文件头第 1 行） | 作为 `chart_scripts/smc_structure.py` 的行为参考；仓库内**不预置**原稿转译产物 | 仅非商业 + 相同方式共享；**不得**随产品分发原稿或其演绎物 |
| 超级趋势特殊形态策略 | `docs/references/strategy/超级趋势特殊形态策略.txt` | 未署名（文件无版权头） | **未核实** | 作为 `chart_scripts/supertrend_special_patterns.py` 与 AC-06 自动转译的输入 | **未取得分发权**，只在不对外分发的场景使用；上线前必须核实 |
| 生成数据（1500 根 5m 等） | `pir/2026-11-27-001-indicator-strategy-chart/evidence/...` | 本仓库生成 | 自有 | 全部逐根对照与端到端 | 可分发 |

结论：**当前只在仓库内部用于研发与验收**；`smc_structure.py` 与 `supertrend_special_patterns.py` 是独立实现（不是原稿的逐句复制），但与原稿算法同源，对外分发前需按上表核实授权。

## 3. 矩阵（原稿 × 选项 × 市场 × 模式）

「模式」列：`confirmed` = 仅收盘 bar；`preview` = 未收盘 bar 预览（AC-10）。所有行都在 **crypto 24×7 / 5m 合成行情** 上验证；「市场」列标注是否覆盖非 24×7 日历。

### 3.1 SMC 结构（`chart_scripts/smc_structure.py`）

| 选项 | 证据等级 | 复跑 | 备注 |
| --- | --- | --- | --- |
| swing/internal 枢轴、BOS/CHoCH | L | `pytest -q tests/test_chart_smc_structure.py` | 129/120 根样本，事件顺序与对象几何断言 |
| 订单块创建/回踩/击穿删除 | L | 同上 | `active → mitigated → deleted` 生命周期；`maxOrderBlocks` 上限 |
| 强弱标记（被扫一侧 `weak` + `sweptAt`） | L | 同上 | id 与枢轴对象一致，按 id 更新 |
| EQH/EQL（容差 + band） | L | 同上 + `tests/test_chart_smc_analysis.py` | 容差外不判定为等高（104.75 vs 108.75 反例） |
| FVG（三根不平衡、回补删除） | L | `tests/test_chart_smc_analysis.py` | `maxFvgs` 限流 |
| 前日/周/月高低（PDH/PDL/PWH/PWL/PMH/PML） | L | 同上 | 只用**已收完**周期（无 lookahead）；`coverage=full/partial`；`sessionOffsetHours` 移动日界 |
| 溢价/折价/均衡 | L | 同上 | 以最近确认的摆动区间为基准，band + 均衡线 |
| 16 类分析事件 | L | 同上（`test_sixteen_event_kinds_are_observable`） | 事件 kind 全部来自 META 声明集合 |
| 蜡烛着色 | L | `tests/test_chart_bar_color.py`、`ac09-candle-colors.txt` | 真实 Chrome 像素：gold 823 / purple 809 vs 0 / 0 |
| 对象渲染（band/level/标签、显隐、预算计数） | L | `apps/web/tests/chartStudyObjects.test.ts`、`ac08-objects-render.txt` | 对象层开启时 ink 87010→106010，关闭时 32390→35154 |
| 非 24×7 日历 / 休市 | **缺** | — | 只有合成 UTC 日界；无真实交易所日历与休市样本 |
| 原平台同源比对 | **P 缺** | — | 见 §4-1 |

### 3.2 超级趋势策略（手写移植 + AC-06 自动转译）

| 选项 | 证据等级 | 复跑 | 备注 |
| --- | --- | --- | --- |
| 手写移植数值（129 根反例、镜像） | L | `pytest -q tests/test_chart_supertrend_reference.py tests/test_chart_supertrend_counterexamples.py` | 10:25 开多、10:40 平多；严格利润阈值三点 |
| 自动转译与原稿一致（129 根 + 240 根生成数据） | L | `pytest -q tests/test_chart_strategy_transpile.py` | 序列值 1e-9、六类事件 kind/锚点/顺序、仓位状态与 ATR 逐根相同 |
| 完整原稿导入产品链路 | L | `ChartStudiesPineImportApiTest`、`ac06-pine-import.txt` | `POST compile(language=pine)` 201 → 建会话 120 根 / 360 点 / 14 事件 |
| 前端渲染（两条断线、隐藏 HL2、两组填充、六类标记） | L | `e4-acceptance/evidence.json`（167 断言，步骤 S0–S12） | 同屏 v1 SMA + 策略 |
| 盘中预览（var 回滚 / varip 延续） | L（仅 Python） | `pytest -q tests/test_chart_preview_revision.py` | 预览尚无 HTTP/WS 通道 |
| 原平台曲线比对 | **P 缺** | — | 见 §4-1 |
| 盘中实录复播 | **R 缺** | — | 见 §4-2 |

### 3.3 v1 指标适配与图表基础设施

| 选项 | 证据等级 | 复跑 | 备注 |
| --- | --- | --- | --- |
| v1 数值契约 | L | `ChartV1IndicatorNumericContractTest`、`CustomIndicatorApiTest`（14） | 主副图、管理 CRUD、交易订阅回归 |
| 计算隔离（v1/v2 都走可终止 worker） | L | `test_indicator_isolation.py`、`ChartComputeWorkerIsolationProbeTest` | 超时杀进程、环境白名单、内存/IO 上限 |
| 三模式零交易副作用 | L | `ChartStudiesNoTradeSideEffectsApiTest`、`test_chart_studies_no_trade_side_effects.py` | OFF/PAPER/模拟 LIVE，含三个正向对照 |
| 历史翻页 / 重连 / 墓碑 | L | `ChartStudiesHistoryApiTest`、`e4-acceptance/evidence.json` | 服务端 + 客户端合并 |
| 渲染预算与基准 | L | `bench/bench-evidence.json`、`bench/README.md` | 逐档计数、DPR1/2、末根更新 p95 |
| 首屏与收盘→推送负载 | L（部分达标） | `ac11-load.txt`、`chart-load.mjs` | 首屏 p95 1.25 s 达标；收盘→推送 1.6–3.2 s 未达标（根因已定位） |
| 部署级回退 | L | `ChartStudiesFeatureFlagApiTest` | `mode=off` → 全部图表入口 503 FEATURE_DISABLED，v1 链路照常 |

「市场」列统一为合成 crypto 24×7；「模式」列统一为 `confirmed`（3.2 的预览行除外）。

## 4. 外部缺口（输入、负责人、恢复方法）

| # | 缺什么 | 具体输入 | 负责人 | 拿到后如何恢复 |
| --- | --- | --- | --- | --- |
| 4-1 | TradingView 有权导出与逐截点标注 | 两份原稿在 TradingView 上的同源导出（CSV：时间、OHLC、指标各分量、事件锚点），以及导出时的合约/场地/量价单位/复权/时区设置 | 产品负责人（需 TradingView 商业账号与再分发许可） | 新增 `test_chart_tradingview_parity.py`：按导出 CSV 逐根比对序列、事件锚点与顺序，容差按最小跳动定；把结果补进 §3.1/3.2 的「原平台比对」行 |
| 4-2 | 合格盘中实录（有序未收盘数据） | 至少一个交易日的逐笔/秒级或 1s 快照序列（含 bar 内多次修订），以及该日收盘后的最终 OHLCV | 数据负责人（行情供应商的 tick 归档） | 用 `preview_bar` 复播：同一根 bar 的每次修订跑预览，收盘跑一次提交；断言预览事件可撤回、收盘只提交一次；补进 §3.2「盘中实录」行 |
| 4-3 | 超级趋势原稿的分发权 | 原稿作者/来源页面的授权声明 | 法务/产品 | 取得书面许可后，才能在产品内预置该策略或分发其转译产物；在此之前只保留仓库内研发用途 |
| 4-4 | 非 24×7 市场日历与休市样本 | 目标交易所的交易日历（含半日市、节假日）与对应 5m/1m 行情 | 数据负责人 | 新增日历组件与测试：日/周/月高低在休市与半日市下的边界、`sessionOffsetHours` 与交易所时区一致；补进 §3.1 |

缺 4-1/4-2 时，§3 的所有行仍然成立（它们是本地语义证据，不依赖原平台数据）；缺 4-3 时不得对外分发；缺 4-4 时不得声称支持非 24×7 市场。

## 5. 维护方式

- 新增能力时在 §3 对应表补一行：选项、证据等级、复跑命令、备注；
- 新增外部输入时同步更新 §4 的「恢复方法」，并把实际结果写进对应行；
- 证据文件统一放在 `docs/handoff/indicator-strategy-chart/evidence/repair-2026-11-28/`，
  每次复跑覆盖同名文件并在交付记录里写明日期与命令。

## 8. 2026-11-29 补充（AC-09/AC-10/AC-11 新增证据）

| 项 | 证据等级 | 复跑 | 备注 |
| --- | --- | --- | --- |
| 两处 lookahead 语义 | L | `pytest -q tests/test_chart_smc_analysis.py` | 默认层 `meta.lookahead="off"`（收完才可见）；前视层 `lookahead:prev:` 前缀、`†` 标签、点线、0.28 透明度、`meta.baseId` 指回默认层，可用 `lookaheadPreview=0` 整体关闭 |
| 休市/缺数据/日界 | L | 同上 | 整天缺失取最近有数据的交易日；`00:00` 归新一天；`sessionOffsetHours` 移动日界 |
| 行情修订 | L | 同上 | 整段重算得到修订后的 PDH/PDL；在线由 `detectRevision` 触发 rebase |
| 客户端预览层 | L | `node --experimental-strip-types --test apps/web/tests/chartStudyRender.test.ts` | 淡紫 `#9a9ad8`、点线、`preview:true`；收盘 patch 时 `clearPreview` 整体撤回 |
| 收盘市场显式声明 | L | `mvn -Dtest=ChartStudiesPreviewDisabledApiTest test` | `capabilities.currentBarPreview=false` + `/preview` 409 `PREVIEW_UNSUPPORTED`（不可重试） |
| 回退演练（两粒度） | L | `evidence/repair-2026-11-28/ac11-rollback.txt` | 整功能 off：503 `FEATURE_DISABLED`、p50 10.8 ms / p95 20.3 ms；单产物撤权：`chart.reset ARTIFACT_REVOKED` |
| 内存定性 | L | `evidence/repair-2026-11-28/ac11-memory.txt` | 150 轮后强 GC 活跃堆 79.6 MB（非泄漏）；RSS 460–520 MB 是 JVM 保留内存 |
| 收盘→推送时延 | L | `chart-load.mjs --sessions 10 --bars 2000 --soak-rounds 60/150` | 60 轮 p95 890.3 ms、150 轮 926.3 ms（max 1,032 ms），前后半段不漂 |
| 浏览器端对象/重连/翻页 | L | `E2E_WITH_SMC=1 ... chart-studies.e2e.mjs` | S13 113 对象/12 类型、S15 2 页 600 根无重复、S14 重连对象模型收敛 121==121 |
| 原平台同源对照（P） | **缺** | — | 仍无有权导出，见 §4-1 |
| 有序盘中实录（R） | **缺** | — | 仍无合格实录，见 §4 |
| 非 24×7 交易所日历 | **缺** | — | 只有合成 UTC 日界样本 |