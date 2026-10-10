# 自定义指标（Custom Indicators）设计

- 状态：已确认（2026-10-10）
- 分期：Phase I（本设计实现范围）／Phase II（Agent 工具、策略引用）／Phase III（方言转译、选股/预警、广场）
- 背景：现行指标为 Java 硬编码封闭体系（`IndicatorType` 枚举 6 个、参数固定、无新增入口）；参考通达信（一套公式语言指标/选股/交易系统三用）、TradingView（Pine 声明式 META + input 参数面板 + 即时预览）、同花顺问财（AI 生成）、AICoin（指标广场）设计本功能。

## 1. 目标与非目标

**目标（Phase I）**

1. 用户可新建/修改/删除/查看**自定义指标**：一段 Python 源码 + META 声明（参数、输出序列、主/副图）。
2. 保存时做三层校验：语法（ast）→ META 结构 → **合成数据试跑**（dry-run），失败保留实体并回显错误。
3. K 线页选择器接入自定义指标（主图叠加 / 副图），支持参数面板（默认值/上下限来自 META params schema），line/histogram 两类序列通用渲染。
4. 计算走 Python Runtime（与策略 runner 同风格的受限 exec + 墙钟超时），Java 统一出口鉴权与装配。

**非目标（Phase I）**

- 版本化（strategies 式多版本）、社区分享/广场、band/fill/mark 绘图、多时间框架、指标落库持久化（`indicator_series` 不写自定义指标）、Agent 工具与策略 SDK 引用（Phase II）、TDX_LIKE 等方言（Phase III）。

## 2. 已决策

| 决策点 | 结论 |
| --- | --- |
| 主图叠加坐标 | 共享主图价格轴（TradingView 式）；独立右轴推 Phase III |
| 可见性 | MVP 仅属主可见；表结构预留 `visibility`（默认 PRIVATE） |
| 沙箱 | 同进程受限 exec + 白名单 globals + 墙钟超时（默认 5s）；禁 import；子进程隔离留作配置开关（Phase III） |
| 指标语言 | PYTHON DSL（与策略同源）；未来方言转译产物落同一契约 |
| 缓存 | MVP 每请求现算（与内置指标 GET 路径一致）；内存 LRU 缓存 Phase II |

## 3. 领域模型

新表 `custom_indicators`（Flyway **V28**）：

| 列 | 类型 | 说明 |
| --- | --- | --- |
| public_id | UUID UNIQUE | 对外标识 |
| user_id | BIGINT FK users | 属主 |
| name / description | VARCHAR(128) / VARCHAR(512) | |
| overlay | BOOLEAN | true=主图叠加，false=副图 |
| warmup | INT | 计算 warmup bar 数（META 声明，默认 250，上限 5000） |
| params_schema | JSONB | `[{key,type:int|float,default,min,max,step}]`，≤8 个 |
| series | JSONB | `[{key,type:line|histogram,color}]`，≤6 个，key 唯一 |
| source_text | TEXT | Python 源码（≤256KB） |
| status | VARCHAR(32) | ACTIVE / ERROR（校验或试跑失败） |
| last_error | TEXT | 失败原因（含异常行号） |
| visibility | VARCHAR(32) | 预留，默认 PRIVATE |
| created_at / updated_at | TIMESTAMPTZ | |

## 4. 计算契约

指标源码唯一入口是 `compute(ctx)`；META 必须是**模块级字面量赋值**（`ast.literal_eval` 可解析）：

```python
META = {
    "overlay": False,
    "warmup": 50,
    "params": [{"key": "n", "type": "int", "default": 9, "min": 2, "max": 100}],
    "series": [
        {"key": "k", "type": "line", "color": "#f0b90b"},
        {"key": "j", "type": "histogram", "color": "#4a90d9"},
    ],
}

def compute(ctx):
    # ctx = {"params": {...}, "bars": [{openTime, open, high, low, close, volume}, ...]}
    # bars 为字符串值、旧→新排序、长度 = limit + warmup
    ...
    return [{"openTime": bars[i]["openTime"], "values": {"k": "83.2", "j": "91.4"}} for i in ...]
```

约束：

- 禁 `import` / `from ... import`（ast 扫描拒绝）；
- globals 白名单：常用内置（`len/min/max/sum/abs/round/sorted/enumerate/zip/range/list/dict/tuple/set/map/filter/reversed/any/all/divmod/pow/float/int/str` 等）+ `math` 模块；
- 返回点列表：`openTime` 必须取自输入 bars（保证对齐），`values` 的 key 必须是 META series key 子集，数值统一转字符串；点可稀疏（缺 key 即缺口）；
- 计算超时（`INDICATOR_EXEC_TIMEOUT`，默认 5s）后丢弃结果并报错（与策略 runner 同款 ThreadPoolExecutor 模式，不杀失控线程）。

## 5. 校验与试跑（保存时，Python 侧完成）

`validate(source)` 三层：① ast.parse；② META 字面量提取与结构校验（含 compute 存在性）；③ **合成 bars 试跑**（warmup+30 根随机游走，默认参数），异常捕获 traceback 尾行（含行号）返回。Java 将结果写回实体：OK → ACTIVE 并以 META 覆盖 overlay/warmup/params_schema/series；FAILED → ERROR + last_error。**实体仍持久化**（与策略转译失败同语义），修复后重新保存。

## 6. 计算链路（GET 序列）

```
前端 GET /api/v1/custom-indicators/{publicId}/series
      ?instrumentId&interval&limit&p1=v1&p2=v2        （p* 为 META 参数，缺省用 default）
  → Java CustomIndicatorService
      属主校验 + status=ACTIVE（否则 409 + last_error）
      参数按 params_schema 类型装配（int/float，越界/非法 → 400）
      candles = CandleService.loadBarsForCompute(limit + warmup)   ← 复用内置指标取数
  → IndicatorRuntimeClient → FastAPI POST /v1/indicators/compute
      {sourceText, bars, params, limit}
  → 受限 exec compute(ctx)，返回 {series, points}
  → Java 截尾到 limit，响应 {instrumentId, interval, asOf, indicator{name,overlay}, series[], points[]}
```

- Python Runtime 不可达：Java 走子进程兜底 `python3 -m tradepulse_runtime.indicator_compute`（stdin/stdout JSON，与 transpile CLI 同款），两级都失败 → 502 UPSTREAM_ERROR。
- 用户代码运行期报错 → 400 VALIDATION_ERROR，消息透传（前端在图表位显示）。
- 前端与内置指标相同方式按 openTime 对齐蜡烛时间轴渲染。

## 7. 前端（Phase I 范围）

1. **指标工作台 `/indicators`**（导航「研究」组）：列表（名称/主副图徽标/状态/错误）+ 新建/编辑（CodeMirror Python 编辑器，复用策略编辑器组件风格）+ 删除；保存后立即显示校验结果。`POST /api/v1/custom-indicators/validate` 供编辑器「试一试」按钮（不落库）。
2. **K 线页选择器**：主图多选与副图单选菜单追加「我的指标」分组（overlay 匹配）；副图值类型扩展 `custom:${publicId}`。
3. **参数面板**：选中带参数的自定义指标时，工具栏下方出现数字输入行（default/min/max 校验）；参数值记忆在 localStorage（key `customIndicatorParams`）。
4. **通用渲染**：CandleChart 增加自定义序列通道——主图按 series 描述符叠 line；副图复用单一副图窗格，按描述符画 line/histogram；MACD/KDJ 内置路径不动。

## 8. Phase II / III 展望（不在本刀）

- **II**：Agent 工具 `create_indicator` / `update_indicator` / `list_indicators`（AI 问答生成源码直接新建）；策略 SDK `ctx.indicator(name, params)`（共享计算缓存）；内存 LRU 计算缓存（键：指标+参数+标的+周期+最新 bar）；克隆/导入导出。
- **III**：TDX_LIKE/PINE_LIKE 转译到同一契约；band/fill/mark 绘图；多副图窗格；选股扫描与预警；指标广场（visibility=PUBLIC 只读副本）。

## 9. 验收（Phase I）

1. MockMvc：创建合法指标 → 201 ACTIVE；缺 compute / 含 import / META 非法 → 201 ERROR + last_error；series 返回与种子 candles 对齐的点；越界参数 400；跨用户 403；删除 204。
2. pytest：validate 各失败分支、compute 输出裁剪/类型转换、超时、CLI 通道。
3. 前端 `npm run build` 通过；手工验收：建一个「自定义 VOL 均线」副图指标并在 BTC-USDT 15m 图上带参数渲染。
