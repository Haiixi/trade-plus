# 指标与信号策略的计算、转译和主图渲染评审

2026-11-27 · 技术评审稿 · 范围为行情图、指标计算和只产生展示信号的策略。

## 路线建议

沿用 **Lightweight Charts 5.2.0 + 后端 Python**。前端根据声明式数据绘制主图和副图，Python 负责行情对齐、逐根计算、图形状态和信号。一个行情图可以同时挂载多个指标实例和信号策略实例，各实例使用独立的参数、图层和对象 ID。第一项端到端验收选「超级趋势特殊形态策略」，第二项用 SMC 验证历史回标和区域对象，最后验证高周期与盘中更新。实施范围在计算与展示路径，沿用已有管理入口。

仓库里实际使用的图表库是 Lightweight Charts，前一版方案还讨论过 KLineChart 和 Pine 运行时 Pyne。没有找到名称为 ChartSpec 或 ChatSpec 的项目依赖。可将前后端之间的图表数据约定独立版本化，无需先引入另一个框架。TradingView Advanced Charts 官方说明自定义指标使用 JavaScript，库内不支持 Pine Script。切换到它仍需处理脚本转换和后端计算。[项目依赖](../../../apps/web/package-lock.json) · [11 月 22 日设计](2026-11-22-indicator-output-contract-mtf-design.md) · [TradingView 自定义指标](https://www.tradingview.com/charting-library-docs/latest/custom_studies/)

对“所有指标”，建议按图层类型公布兼容范围。实现某种曲线、标记或区域后，同类新指标只需提供符合契约的数据。遇到新的画法（例如表格面板）需要增加相应的渲染能力。每份导入脚本还要分别检查函数、行情和时序支持，才能承诺该脚本可用。

## 现状与复核结果

| 检查对象 | 本次结果 | 对设计的影响 |
| --- | --- | --- |
| 前端实际渲染 | 用锁定的 5.2.0 在 Chrome 绘制 12 根合成 K 线。同一根的两个标记均可见，自绘矩形能替换，同时间更新价格后仍是 12 根。普通折线在连续四根空值上仍画出连接线，显式分段后缺口像素消失 | 保留图表库。信号可用 marker，线段、框和填充可用 primitive。为 Pine 的断线指定显式分段 |
| 现有自定义指标 | Python 的 META 支持最多 8 个数值参数、1–6 条 line/histogram。行情页用 HTTP 拉取点集，主图可同时叠加多个指标，副图当前选择一个。组件对自定义线调用 `setData` | 旧数据可直接适配新版序列。支持 SMC 全部选项还需要布尔、枚举、周期和颜色参数 |
| 指标转译 | 本地调用生产入口，SMC 在第 157 行附近遇自定义类型失败。重建的 16 个回归样例有 12 个生成 Python，条件配色与 VWAP 样例带降级警告 | 这个比例只描述该组语料生成代码的结果。数值、时间和图形仍须分别比对 |
| 策略转译 | 超级趋势在策略入口被均线交叉子集拒绝，走指标入口也因缩进块失败。另用两条均线作最小对照，将上穿改为下穿、或在上穿后加价格过滤，三个输入生成逐字相同的 Python | 现有策略入口属于模板识别。只有完整匹配模板才可自动导入，超出范围时返回具体诊断 |
| 既有回归 | 本地 Python 3.12 运行指标计算、指标转译、指标语料和策略转译四组测试，93 项通过，包含预期拒绝的场景 | 建立了改造前基线。尚缺两份真实源码在同一份行情上的 TradingView 参考输出 |

[图表组件](../../../apps/web/src/features/markets/components/CandleChart.tsx) · [指标计算契约](../../../runtime/python/tradepulse_runtime/indicator_compute.py) · [指标解析与代码生成](../../../runtime/python/tradepulse_runtime/indicator_transpile.py) · [策略模板](../../../runtime/python/tradepulse_runtime/transpile/pine_subset.py) · [重建语料口径](../../../runtime/python/tests/test_indicator_transpile_corpus.py) · [5.2.0 图形扩展](https://github.com/tradingview/lightweight-charts/blob/v5.2.0/website/docs/plugins/series-primitives.mdx)

## 两份样例如何落地

### 超级趋势特殊形态策略

输入是单周期 OHLCV。ATR(10) 和递推上下轨只构成趋势部分，完整信号还依赖特殊形态、50 根波段统计、120 根成交量均线、TD 计数，以及脚本保存的多空状态和入场价格。第 t 根才能确认五根前的形态，原脚本把“进/出”画在 t。第一版按原策略默认的收盘计算，展示条件触发所在 K 线。TradingView 策略模拟器的市价单通常在下根开盘成交，成交箭头有独立含义。[策略源码](../../references/strategy/超级趋势特殊形态策略.txt) · [TradingView 策略执行时序](https://www.tradingview.com/pine-script-docs/v5/concepts/strategies/)

主图应画两条交替显示的断线，并分别向隐藏的 HL2 序列填色。两种形态标记“进/出”和四种策略标记“开多/平多/开空/平空”可按图层开关，同根保留多个标记。按原码顺序维护内部状态，以 `long/short/long_clear/short_clear` 导出策略事件。不连接账户也能算出这些条件。优先对照对应的 `plotshape`，TradingView 策略内的 `alertcondition` 不能用于创建此类告警。[策略绘图与信号条件](../../references/strategy/超级趋势特殊形态策略.txt) · [TradingView 告警语义](https://www.tradingview.com/pine-script-docs/v5/concepts/alerts/)

两个针对性的回归用例可防止移植过程中改变策略。默认参数下，空头止盈价经源码两次截断后等于入场价的 96.4%。TD 倒数达到 13 后，计数可能在后续多根保持为 13。对照版应复现这两个行为。滚动窗口起点也会改变长寿命状态，预热长度须结合共同起点或可恢复的状态检查点验证。

### Smart Money Concepts [LuxAlgo]

本样例可由价格与时间序列计算。默认可见部分已包括内部及摆动结构、内部订单块、强弱高低点、等高等低。完整配置另含 FVG（公允价值缺口）、日周月水平、溢价折价区和 K 线着色。源码包含持久数组、自定义类型、循环和绘图对象，线、框、标签分别声明最多 500 个，另有 16 个告警条件。[SMC 源码与选项](../../references/indicator/SMC.txt)

| 切片 | 所需能力 | 验证样例 |
| --- | --- | --- |
| 结构与回标 | 线段、价格坐标标签、时间或 bar 序号锚点。记录对象首次可见时刻 | 默认摆动、内部结构与等高低检测分别使用 50、5、3 根确认跨度。向前回放到确认前，图上仍应看不到后来回画的标签 |
| 订单块与区域 | 带稳定 ID 的矩形和标签、右延伸、更新及删除。区分历史模式和仅显示当前结构的模式 | 重放区域产生、扩展、被价格触及而失效的过程。相同数据重载后，存续对象及其上下边界一致 |
| 多周期与完整外观 | 同标的跨周期 OHLC、交易时段对齐、未来绘图锚点、K 线颜色 | FVG 的高周期分支用 `lookahead_on` 读当前高周期的 high/low，历史显示可能提前。日周月线主要取上一周期高低。按每个表达式及偏移分别处理 |

图形画到未来只改变显示坐标。回放和正式信号只允许读取截至当时可见的数据。若保留 TradingView 的历史外观，应标记使用历史前视的图层，并隔离其对正式信号的影响。高周期表达式先在原周期求值（包括历史下标），再按源交易时段映射到图表 K 线。关闭 FVG 时可跳过它的高周期请求。第三方 Pyne 可作差异排查工具，11 月 22 日旧记录中的 SMC 输出为 `drawings=0`，无从证明绘图一致。[SMC 两处跨周期调用](../../references/indicator/SMC.txt) · [TradingView 跨周期语义](https://www.tradingview.com/pine-script-docs/v5/concepts/other-timeframes-and-data/) · [此前试验记录](2026-11-22-indicator-output-contract-mtf-design.md)

SMC 文件头声明 © LuxAlgo、CC BY-NC-SA 4.0。将原作或改编版作为商业产品功能交付，需要另核授权。超级趋势文件缺少作者和许可声明，旧设计所写 MPL 2.0 无法由本次原稿确认。本次只审查源码与转译、渲染能力。通用渲染器、时间语义和独立用例可以单独验收。[SMC 文件头](../../references/indicator/SMC.txt) · [超级趋势文件](../../references/strategy/超级趋势特殊形态策略.txt) · [CC 许可条款](https://creativecommons.org/licenses/by-nc-sa/4.0/)

## Python 与前端如何配合

**转译。** 保留既有导入入口和可读 Python 产物。Pine 指标和信号策略逐步共用表达式解析、`ta.*`、历史下标、`na` 和按 bar 执行的语义。优先补超级趋势所用的块、赋值、持久状态、复合赋值、绘图和信号输出。SMC 的自定义类型、数组、对象方法和跨周期表达式按切片补充。其他平台在有可读源码、可说明的数据与函数语义时接入独立解析器，复用下游 Python 和图表契约。现有 AISCRIPT 策略入口只接受约定的 JSON 模板。[方言入口](../../../runtime/python/tradepulse_runtime/transpile/service.py) · [AISCRIPT 实现](../../../runtime/python/tradepulse_runtime/transpile/aiscript.py)

**导入结果。** 按源码位置列出成功映射、显示降级和阻断项。颜色或样式降级须说明具体差异，信号条件、时间语义或依赖输入无法映射时停止自动导入。复杂脚本可先手工移植为 Python、保存参数和来源版本，再以通过对照的实现验证自动转译。手工移植和自动转译要分别记录验证结果。

**展示信号。** 策略的展示输出包含曲线、填色以及信号事件数组。同一策略实例的事件有类别、锚点、首次可知时间和稳定 ID。现有交易 runner 在成功后写入 `signals` 并通知执行引擎，而现有信号每根只接受一个 BUY/SELL。图表挂载、刷新、回放应使用独立的只读计算入口。这样即使同一策略另有交易订阅，打开图表也不会触发模拟或实盘订单。[信号标准化](../../../runtime/python/tradepulse_runtime/strategy_runner/sdk.py) · [现有写入路径](../../../runtime/python/tradepulse_runtime/strategy_runner/engine.py) · [交易执行路由](../../../runtime/python/tradepulse_runtime/execution_engine/signal_flow.py)

### 建议的图表输出契约

同屏显示时，指标和策略可各自输出图层。如果策略公式引用某个指标，应让两者使用相同源码版本、参数、行情修订和可见时间的 Python 计算结果。现有策略 runner 已有按属主解析指标的入口，可复用其查询方式并补齐回放截止时间。[现有指标引用](../../../runtime/python/tradepulse_runtime/strategy_runner/engine.py)

| 数据 | 必要字段或语义 | 直接用途 |
| --- | --- | --- |
| 计算实例与图层 | 版本、实例 ID、标的/周期、源码及参数版本、主图/副图 ID、图层 ID、样式和层序 | 切标的、改参数或同一脚本挂两次时隔离结果。旧 `series + points` 映射为普通序列 |
| 数值与填充 | 每根的时间和值、显式分段、可隐藏的数值序列、填充引用的上下两条序列、逐根颜色 | 断线、柱、隐藏 HL2、动态填充与 K 线着色。固定上下界的矩形不能替代两条变化曲线之间的填色 |
| 图形对象 | 稳定对象 ID、图元种类、时间/序号与价格锚点、延伸方向、文字和样式、首次可见时间 | 有限线段、可延伸矩形、精确价格标签。前端随缩放重新投影。未来锚点无需伪造真实 K 线 |
| 信号事件 | 稳定事件 ID、源实例、类别、触发 K 线、首次可知时间、盘中/确认状态、同根顺序 | 一根同时出现形态与开仓。支持重试去重、盘中撤回与历史回放 |
| 传输 | 首次 HTTP 快照附修订号，WS 增量带挂载实例、前后修订号及 upsert/remove 操作 | 正常推送只改末根、图形或事件。断线重订阅，缺修订时补快照 |

下面是一条收盘增量示意。假设 5 分钟 K 线从 10:00 UTC 开始，前端将“开多”画在 10:00 的 K 线上，10:05 才可见。稳定 ID 由计算端发放，`layerId` 的位置和样式已在快照中声明。

```json
{
  "schemaVersion": 2,
  "instanceId": "trend-A",
  "baseRevision": 41,
  "revision": 42,
  "upsert": [
    {
      "kind": "event",
      "id": "entry-long-120",
      "layerId": "strategy-signals",
      "eventType": "enter_long",
      "barOpenTime": "2026-11-27T10:00:00Z",
      "knownAt": "2026-11-27T10:05:00Z",
      "status": "confirmed",
      "order": 0
    }
  ],
  "remove": []
}
```

### 收盘刷新与盘中预览

1. **先接收盘。** 复用已有收盘 K 线通知及行情 WebSocket，新增图表结果消息。首次从同一数据版本装载历史并取得订阅游标，后续按该游标应用变更。Python 的历史计算与逐根更新共用同一套逻辑。现有 runner 拉最近 N 根给 `ctx.bars`，补跑旧事件时可能携带后续 K 线。展示回放必须按事件时点裁剪所有依赖周期。[runner 取数](../../../runtime/python/tradepulse_runtime/strategy_runner/db.py) · [回放上下文](../../../runtime/python/tradepulse_runtime/strategy_runner/engine.py)
2. **再接盘中。** 已检查的 Binance/OKX 采集路径只接受已收盘 K 线。对提供盘中更新的行情源传递同根修订号与收盘标志。盘中试算从上一已提交状态出发，只在收盘时提交一次。明确支持 `varip` 的脚本另保留盘中状态。按原超级趋势默认语义，盘中可以更新行情，正式策略信号仍在收盘确认。历史 OHLCV 无法还原过去每一跳的顺序。[采集模型](../../../runtime/python/tradepulse_runtime/marketdata_collector/models.py) · [TradingView 执行模型](https://www.tradingview.com/pine-script-docs/v5/language/execution-model/)
3. **保证刷新可见。** 行情页目前依赖 `candles.length` 刷新自定义指标，后端缓存锚在最新开盘时间。同根修订会同时绕过这两处。缓存应纳入行情及高周期依赖的修订，订阅按实例去重，重连恢复当前订阅。发生历史更正时，从受影响处之前的检查点重算并下发修正。[行情页](../../../apps/web/src/features/markets/pages/MarketAnalysisPage.tsx) · [WebSocket 客户端](../../../apps/web/src/features/markets/ws.ts) · [计算缓存](../../../tradepulse-bootstrap/src/main/java/com/tradepulse/indicator/service/CustomIndicatorService.java)

## 交付顺序与验收证据

| 阶段 | 交付目标 | 通过条件 |
| --- | --- | --- |
| 1 · 超级趋势收盘上图 | 从合法取得的固定 OHLCV 逐根生成趋势、填色、两种形态和四种开平事件，和另一个指标同时挂主图 | 固定交易所、品种、周期、参数、行情起点与交易时段。比对 TV 导出的可用数值、缺值位置和信号所在 bar。不可导出的标记用带时间截图或带参考值的序列比对。价格容差按品种精度预先约定，事件类型与 bar 逐条一致。挂载、回放、重连产生的订单数均为零 |
| 2 · SMC 单周期切片 | 先交一组 BOS/CHoCH、订单块及其回标、更新和删除 | 用逐根回放检查每个对象首次出现和消失的时刻、锚点与价格边界。重复推送不会多画，向前滚动和重载结果一致。明确列出已支持的选项 |
| 3 · 多周期与实时 | 按源接入盘中修订，补齐 SMC 跨周期与批量绘图 | 对照上一高周期已收盘值、当前高周期变化与边界切换。逐根增量、断线重放与同一输入的全量计算在收盘处一致。测试同根多次修订、重复包、缺包、数据更正 |

性能验收分别记录首屏和增量。建议用当前页面上限 2,000 根、一个指标加一个策略做基线，再用 SMC 开启多类对象测缩放、拖动和更新。分别报告行情接收到 Python 计算、WebSocket 发出到浏览器绘制、以及端到端的 p50/p95，并注明设备、并发数和对象数量。若目标负载下 primitive 达不到约定延迟，再用同一回放数据评估 KLineChart 的收益与迁移成本。

本次验证覆盖现有转译器、四组 Python 回归和锁定版本图表库的合成数据实绘。两份脚本的 TradingView 同源对照、SMC 完整图层负载以及真实行情到屏幕的延迟仍待上述验收。这三项决定后续可以对用户声明的兼容范围。
