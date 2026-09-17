# 界面与数据优化（2026-09 会议结论）设计

- 日期：2026-09-17
- 状态：已确认（会议结论 + 4 项澄清定案）
- 范围：web 前端、marketdata 后端、Python runtime、ops 脚本

## 1. 背景

产品侧评审后提出四类改善：行情数据冗余、K 线/指标交互、策略与回测表达、AI 工作台与账户管理。已定案的 4 个澄清：

1. 退市股**打标过滤**（不物理删除）。
2. 加密标的**删除 OKX 与现货数据，重建/保留币安永续 BTC-USDT/ETH-USDT**（采集器默认本就是 BINANCE+SWAP+BTC/ETH）。
3. 分时图**也要挂指标副图**并与主图 crosshair 同步。
4. 模拟盘确认为**虚拟资金 + 实时行情、滚动刷新胜率**（"连真实账户"为口误）。

## 2. 目标

### A. 数据清理
- **A1 退市打标**：新增幂等脚本 `mark_delisted_cn_instruments.sql`，将"最后 1d K 线距今超过 180 天（含从未有 K 线）"的 CN_STOCK instruments 置 `status='DELISTED'`（复用 V3 既有列，无迁移）。`InstrumentRepository.search()` 增加 `status='ACTIVE'` 过滤，行情列表/搜索默认不可见。
- **A2 加密精简**：新增脚本 `trim_crypto_non_binance_swap.sql`（单事务、引用守卫仿 `trim_crypto_candles.sql`）：删除非（BINANCE+SWAP+BTC-USDT/ETH-USDT）的 CRYPTO instruments 及其 candles/indicator_series/instrument_categories/watchlist_items。runbook 更新采集实例 4 → 1。

### B. K 线页交互
- **B1 OHLCV 浮动 legend**：删除图表上方 `ohlc-bar` 与下方 `metric-strip`、`data-note`；K 线与分时图内左上角浮动显示当前悬停（无悬停取最后一根）的时间/开高低收量或时间/现价/均价/昨收/量。
- **B2 指标选择器**：主图指标改多选下拉（MA/EMA/BOLL），副图改单选下拉（MACD/KDJ/关闭）；分时模式下副图提供 MACD（基于分时价格序列前端计算，EMA12/26/DEA9；KDJ 需高低价不适用于分时）。
- **B3 分时副图联动**：分时主图 / 成交量 / MACD 三图时间轴与 crosshair 联动（复用 `crosshairSync`）。
- **B4 视觉样式**（后期另做，本刀不动配色体系）。

### C. 胜率
- **C1 回测胜率**：`backtest_results` 增 `win_count`/`closed_trades`（V27）；Python 全仓翻转模型下 SELL 平仓价 > 买入开仓价记一次盈利；Java API 透出 `winRate`；前端回测面板展示。
- **C2 模拟盘胜率**：Java 侧按 FILLED 订单 FIFO 配对（BUY 开仓 / SELL 平仓，量部分配对），新增 `/api/v1/paper/accounts/{id}/stats`（胜率、已平仓笔数、已实现盈亏）；模拟盘订阅行/账户区展示滚动战绩。

### D. 布局与导航
- **D1 AI 浮窗**：`/agent` 整页改为全局右下悬浮球 + 对话浮窗（挂在 App 层、登录后显示，跨路由保持对话状态；会话列表收纳为浮窗内抽屉）；侧栏/移动底栏移除"AI 工作台"入口；`/agent` 路由重定向到行情页。
- **D2 任务中心隐藏**：侧栏"任务中心"与顶栏 ◷ 入口移除；`/tasks` 路由保留（开发排障）。
- **D3 账户页**：交易所连接默认只展示第一条，其余折叠；"添加连接"内联表单改弹窗（复用 `.modal`）。"登出"→"退出"、"登出全部设备"→"退出全部设备"。
- **D4 策略组合解释**：Books 页顶部增加产品化说明（是什么/何时用/五种融合政策一句话解释），去留观察。

### E. 真 EMA 指标
- `IndicatorType` 增 `EMA`；`EmaCalculator`（窗口 5/10/20，与 MA 对齐）；`resolveIndicatorToken` 中 EMA 不再归并为 MA；paramsHash `EMA_5_10_20`；`/indicators` 请求 `EMA` 返回 `ema5/ema10/ema20`。

## 3. 非目标

- 不做 LIVE 实盘界面改造、不动画布配色体系。
- 不删除退市股的 K 线数据（打标可回滚）。
- 分时不提供 KDJ 副图（分时序列无高低价，计算退化）。
- 策略组合功能本体不改动（仅加说明）。

## 4. 关键取舍

- **退市判据**用"180 天无日 K"而非"涨幅 0%"：避免停牌/涨停误伤；阈值可由脚本参数覆盖。
- **分时 MACD 前端计算**：分时序列仅 ~240 点且不入 candles 表，前端纯函数计算 + 单测，避免后端为分时新开指标通路。
- **模拟盘胜率 Java 计算**：orders/fills 已是事实源，FIFO 配对纯查询聚合，不动 Python engine、不加表。
- **回测胜率落库而非现算**：worker 已持有逐 bar 状态，随 `upsert_result` 一并写入，读取零成本。

## 5. 验收

- 行情列表不再出现退市股与多余加密标的；仅剩 BTC-USDT/ETH-USDT 永续（币安）。
- K 线页无顶部横条/底部指标卡/数据源标识；悬停图内浮动显示 OHLCV；主副图及分时图 crosshair 联动。
- 指标经下拉选择：主图可同时 MA+EMA+BOLL；副图单选切换；分时下可选 MACD。
- 回测结果与模拟盘出现胜率；账户页连接默认一条、弹窗新增；文案为"退出"。
- AI 入口为右下浮窗，导航不再有 AI 工作台与任务中心；`node --test`、pytest、`mvn compile`（release 21 校验）通过。
