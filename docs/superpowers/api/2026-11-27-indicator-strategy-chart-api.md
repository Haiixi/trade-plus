# 指标与信号策略图表 API 草案

2026-11-27 · 评审稿 · 协议版本 `schemaVersion: 2`。本文定义拟新增的行情分析接口，现有指标与策略 CRUD、转译和 v1 序列接口继续沿用。服务端负责计算，Web 端消费图表数据，图表策略只产生可视信号。参考[技术方案](../specs/2026-11-27-indicator-strategy-chart-design.md)和[实施计划](../plans/2026-11-27-indicator-strategy-chart.md)。

## 会话和快照

一个会话绑定登录用户、单一标的、周期、行情日历、实时模式和一组独立的研究实例。同一指标可使用不同参数多次挂载，实例使用客户端生成的 `instanceId` 在会话内区分。客户端在切换标的、周期、来源版本或参数时创建新会话，收到新快照后释放旧会话。纯前端显隐和颜色选择可以就地完成。

| 方法与路径 | 结果 |
| --- | --- |
| `POST /api/v1/chart-studies/compile` | 读取授权来源或提交的图表源码。通过能力和运行时校验后保存用户私有的不可变图表产物，返回 `artifactId` 和诊断 |
| `POST /api/v1/chart-studies/sessions` | 校验权限、数据与绘图能力，锁定来源版本，创建实例并返回 `201` 和原子快照。全部成功后对调用方可见 |
| `GET /api/v1/chart-studies/sessions/{sessionId}/snapshot` | 返回同一组已锁定实例的最新快照和新的历史读取凭据 |
| `POST /api/v1/chart-studies/sessions/{sessionId}/history` | 根据固定快照和排他边界或游标返回一页历史 |
| `POST /api/v1/chart-studies/sessions/{sessionId}/preview` | 未收盘 bar 预览（AC-10）：请求 `{"bar":{openTime,closeTime,open,high,low,close,volume}}`，对每个 artifact 研究从「上次收盘检查点」只算这一根；响应 `{schemaVersion,sessionId,epoch,revision,bar,committed:false,studies:[{instanceId,committed,phase:"preview",events,series,objects,varip}]}`。**不写回会话状态、不涨 revision、不广播**；事件 `state="preview"`、`confirmedAt=null`。未知会话 `404`，历史会话/非法 bar `400`。v1 指标暂不参与预览。部署级开关 `tradepulse.chart-studies.current-bar-preview=off`（只提供收盘行情的市场）时，快照 `capabilities.currentBarPreview=false`，本端点返回 `409 PREVIEW_UNSUPPORTED`（不可重试） || `DELETE /api/v1/chart-studies/sessions/{sessionId}` | 释放该会话的所有实例、订阅和计算状态，返回 `204`。同一所有者重试幂等 |
| `/ws/marketdata` | 复用已鉴权的行情连接，新增 `chart.subscribe`、`chart.subscribed`、`chart.patch`、`chart.reset`、`chart.unsubscribe` 消息 |

### 编译图表产物

新来源可提交 `language=pine|python` 与 `sourceText`。也可用 `sourceRef` 读取已有指标或某一策略版本，两种输入互斥。请求声明 `studyKind=indicator|strategy`。服务端解析 Pine 或校验 Python 图表入口，执行图表能力与沙箱校验。编译只读取原来源，持久化通过校验的图表产物。这个入口可以承载旧序列协议容纳不了的策略与复杂图层。私有源码和翻译后的代码留在服务端，编译及诊断不向第三方发送。

```json
{
  "schemaVersion": 2,
  "studyKind": "indicator",
  "language": "pine",
  "sourceText": "//@version=5\nindicator(\"Demo midpoint\", overlay=true)\nplot(hl2)"
}
```

```json
{
  "schemaVersion": 2, "artifactId": "art_mid_1", "studyKind": "indicator",
  "status": "ready", "requiredCapabilities": ["line"], "diagnostics": []
}
```

成功返回 `201`，同一所有者可以复用命中编译缓存的产物并返回 `200`。缓存键涵盖源码摘要、编译器与运行时版本、能力集和语义模式。未知绘图节点、不可审计的调用和影响输出语义的降级返回 `422`，`artifactId=null`，`diagnostics[]` 包含 `code/severity/message/line/column`。需要手工移植的源码可另行提交已审阅的 Python 实现。通过编译代表能执行声明的协议，原平台逐 bar 一致性另有独立对照状态。

### 创建图表会话

创建请求示例。首次请求发送 `Idempotency-Key` 请求头。在用户和有效幂等窗口内，相同键、相同请求返回同一会话，相同键、不同请求体返回冲突。

```json
{
  "schemaVersion": 2,
  "instrumentId": "BINANCE:SPOT:BTCUSDT",
  "interval": "5m",
  "mode": "confirmed",
  "limit": 300,
  "rendererCapabilities": ["line", "segments", "fillBetween", "marker", "rectangle", "label"],
  "studies": [
    {
      "instanceId": "trend",
      "sourceRef": {"kind": "strategy", "publicId": "16800fa4-73af-441c-90ae-e954541c6dc2", "versionNo": 3},
      "params": {"factor": 6.0},
      "paneId": "main"
    },
    {
      "instanceId": "zones",
      "sourceRef": {"kind": "indicator", "publicId": "fd36ef84-166e-48b3-a0ad-b8e28c316812"},
      "params": {},
      "paneId": "main"
    }
  ]
}
```

`sourceRef.kind` 取 `indicator|strategy|artifact`。前两类通过 `publicId` 解析。后者仅以私有 `artifactId` 直接挂载，例如 `{"kind":"artifact","artifactId":"art_mid_1"}`。`versionNo` 适用于存在版本记录的策略。省略时由服务端解析该用户可访问的当前版本，响应回显。指标在创建时固定源码摘要和图表产物。服务端核定 `artifactId`、`sourceDigest`、运行时/对齐策略和所需绘图能力，记录在图表产物元数据中。会话端点只接受已授权引用。源版本、参数或行情能力无法满足请求时，返回明确错误及涉及的实例，整个请求失败。

可选 `asOf` 指定回放观察时刻，仅允许 `confirmed`。服务端锁定这一历史时点可知的行情、依赖和计算状态，返回 `streamable=false`。客户端只读取快照与分页。服务器对该会话的 WS 订阅返回 `HISTORICAL_SESSION`。如果所需的历史数据修订或检查点无法恢复，返回 `HISTORICAL_VERSION_UNAVAILABLE`。省略 `asOf` 时为跟随行情的会话，`streamable=true`。

以下合成快照用两个简化图表产物展示类型关系。行情、图层和实例状态共享同一 `epoch` 与 `revision`。服务端在同一输入行情版本和多周期依赖版本上完成所有实例计算，建立可重放的增量边界后再发快照。单取一次“最新时间”无法保证这项原子性。

```json
{
  "schemaVersion": 2, "sessionId": "cs_demo", "epoch": "e1", "revision": 10,
  "asOf": "2026-11-27T00:05:00Z", "snapshotToken": "snap_demo_10",
  "instrumentId": "BINANCE:SPOT:BTCUSDT", "interval": "5m", "mode": "confirmed", "streamable": true,
  "calendar": {"id": "crypto-24x7", "version": "1", "timeZone": "UTC"},
  "page": {"beforeExclusive": "2026-11-27T00:00:00Z", "hasMore": true},
  "candles": [
    {"openTime": "2026-11-27T00:00:00Z", "closeTime": "2026-11-27T00:05:00Z", "open": "97", "high": "101", "low": "95", "close": "100", "volume": "18", "state": "confirmed"}
  ],
  "studies": [
    {
      "instanceId": "trend", "paneId": "main",
      "sourceRef": {"kind": "strategy", "publicId": "16800fa4-73af-441c-90ae-e954541c6dc2", "versionNo": 3},
      "artifactId": "art_trend_3", "sourceDigest": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "series": [
        {"id": "lower", "kind": "line", "visible": true, "gapPolicy": "segments", "style": {"color": "#E84A54", "width": 2}, "points": [{"t": "2026-11-27T00:00:00Z", "v": "96", "segmentId": "up1"}]},
        {"id": "src", "kind": "line", "visible": false, "gapPolicy": "segments", "points": [{"t": "2026-11-27T00:00:00Z", "v": "98", "segmentId": "src1"}]}
      ],
      "fills": [{"id": "upFill", "a": "lower", "b": "src", "gapPolicy": "intersection", "style": {"color": "#E84A54", "opacity": 0.1}}],
      "objects": [],
      "events": [
        {"id": "trend-0001", "kind": "openLong", "order": 0, "anchorTime": "2026-11-27T00:00:00Z", "observedAt": "2026-11-27T00:05:00Z", "confirmedAt": "2026-11-27T00:05:00Z", "state": "confirmed", "marker": {"position": "belowBar", "text": "开多", "color": "#16813D"}}
      ]
    },
    {
      "instanceId": "zones", "paneId": "main",
      "sourceRef": {"kind": "indicator", "publicId": "fd36ef84-166e-48b3-a0ad-b8e28c316812"},
      "artifactId": "art_zones_1", "sourceDigest": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
      "series": [], "fills": [],
      "objects": [
        {"id": "zone-001", "kind": "rectangle", "from": {"t": "2026-11-26T23:55:00Z", "price": "99"}, "to": {"t": "2026-11-27T00:00:00Z", "price": "95"}, "extend": "right", "visibleFrom": "2026-11-27T00:05:00Z", "style": {"color": "#2157F3", "opacity": 0.2}}
      ],
      "events": []
    }
  ]
}
```

## 图层类型和时间语义

Python、Java、TypeScript 使用相同的枚举、引用和空值语义。价格、成交量及序列值在 JSON 中使用有限的十进制字符串。缺失值用 `null`，拒绝 `NaN`、无穷和越界数值。Web 在渲染边界将它们转换为有限的 JS number。时间采用 UTC RFC 3339 字符串，序列与 K 线以开盘时间精确连接。图层适配器统一把时间转为目标图表库的秒或毫秒单位。

| 字段 | 约定 |
| --- | --- |
| `series[]` | `id` 在实例内唯一。`kind=line\|histogram`，点为 `{t,v,segmentId?,color?}`。按时间递增、同序列同 bar 最多一点。`gapPolicy=segments` 只连接相邻有效且同段的点，换段和空值均断线。隐藏线仍可参与计算和填充 |
| `fills[]` | `a`、`b` 引用同实例同窗格序列。按每根 bar 取两条线的值，仅填两侧都有效且连续的公共区段，任一侧换段就结束当前多边形 |
| `objects[]` | 支持以两个锚点定位的 `line`、`rectangle`，单锚点 `label`，以及以 `barTime` 和 `body/wick/border` 配色的 `candleStyle`。时间锚点 `{t,price}` 或 bar 锚点 `{baseTime,barOffset,price}` 二选一，后者按会话日历的真实 bar 坐标推算。线和矩形的 `extend=none\|right`，标签带 `text`。显隐时间使用 `visibleFrom` 和可选 `visibleUntil`，与左、右绘图锚点独立 |
| `events[]` | `kind` 可为 `openLong\|closeLong\|openShort\|closeShort\|reversalUp\|reversalDown` 或产物声明的指标事件。使用 `id` 标识单个逻辑事件，同 bar 同类型的多个事件仍有独立稳定 ID。同根按源码顺序发放整数 `order`（从 0 起），前端按 `(anchorTime,order,id)` 排列标记。撤回/恢复同一暂态条件复用原 ID。`anchorTime` 是画在哪根 bar，`observedAt` 是该条件首次可知的行情时间，`confirmedAt` 是收盘确认的行情时间。未确认时为 `null`。历史回放按可知时间发出，未来绘图锚点和回标的 pivot 不改变事件时间 |
| `marker` 与样式 | 事件可携带 `position=aboveBar\|belowBar\|atPrice`、文本、形状、颜色，`atPrice` 另需价格。样式使用受限枚举和有限数值，拒绝任意 HTML、脚本、外部 URL。渲染器需声明附加能力，如 `histogram`、`candleStyle`。缺失必需能力在创建时返回错误 |

会话的 `confirmed` 模式只发布收盘确认结果。`preview` 还可发布当前 bar 的 `provisional` K 线、图层和事件，基于最近一次确认状态反复计算。事件收盘时使用同一 ID 转为 `confirmed` 或撤回，跨 bar 状态只在确认时提交。策略作者的确认时机仍由锁定的产物定义。缺少未收盘行情的标的/周期对 `preview` 返回 `MODE_UNAVAILABLE`。源数据事后更正需要重算受影响后缀，范围超出可回放能力时重置会话快照。图表事件没有订单、经纪商或账户字段。

### 新 Python 图表脚本的运行时入口

建议为新脚本固定以下三个名称。Pine 编译器生成相同入口。原有 `META + compute(ctx)` 脚本由 v1 适配器接入。

| 入口 | 输入与产出 |
| --- | --- |
| `META` | 声明 `schemaVersion=2`、指标或策略类别、参数类型与默认值、支持的图层、所需行情周期、最低预热资料与盘中能力。参数支持有边界的整数/浮点数、布尔、枚举、颜色及周期 |
| `init(params)` | 返回该实例的初始状态。状态可序列化为有限数值、布尔、文本、数组和字典，以便检查点恢复。若依赖自起点累计值，元数据声明需从固定起点或兼容检查点启动 |
| `step(ctx, state)` | 按一根 K 线或一次修订调用，返回 `{state, ops}`。上下文提供当前 bar、阶段、历史截止时间、已声明依赖的可见数据和参数。操作仅属于本实例，计算宿主添加实例 ID、版本并依据行情相位提交或撤回。图形引用可存稳定 ID，禁止在状态中保存宿主对象 |

批量计算由宿主按行情顺序重复调用 `step`。原生 v1 指标可以复用历史快照的批算路径。作为正式信号依赖时，必须只给截至当前 bar 的前缀，或使用经逐根验证的等价适配器。v1 批算结果中某个过去的值仅代表该次查询所得，不能据此反推它在过去已经可知。普通临时状态从上一确认状态恢复，声明并支持 `varip` 的变量另有当前 bar 的暂存状态。

**执行边界（R3）。** `POST /v1/indicators/compute` 与 `POST /v1/indicators/validate` 的用户代码一律在独立的 worker 进程中执行：请求体经 stdin 传入，worker 只继承环境白名单（`PATH`/`SYSTEMROOT`/`TEMP` 等，外加 `PYTHONPATH`、`PYTHONIOENCODING`、`PYTHONUTF8`、`PYTHONDONTWRITEBYTECODE`），不继承 `PG_DSN` 或任何 `TRADEPULSE_*`；POSIX 另有地址空间上限，stdin/stdout 各 32MB 上限，并发数由 `INDICATOR_MAX_WORKERS`（默认 4）限制。超时即杀进程并回收，后续请求不受影响。图表 v1 快照/增量经 HTTP 到达该端点，因此这两条通道使用同一可终止边界。

**错误映射（R3）。** 用户代码错误（语法、运行、输出校验、执行超时）→ `400`；worker 起不来、输出不是合法 JSON、超出并发/输出上限 → `503`（非 4xx，调用方可回退本地子进程通道）。`/validate` 永远以 `200 + status=FAILED` 报告校验结论，基础设施工况也按 `FAILED` 返回到 `error`。

## 实时订阅、补发与撤回

取过快照后在已鉴权连接上发送订阅。服务端将接入实时流和登记重放水位作为同一操作，先发送 `chart.subscribed`，再按序补齐 `(afterRevision, 当前水位]`，然后发送其后的实时帧。服务端以每会话单调连续的 revision 编号，所有实例在一帧内原子更新。数据库通知可唤醒计算，版本重放需由有边界的日志或等价快照机制提供。

```json
{"type":"chart.subscribe","sessionId":"cs_demo","epoch":"e1","afterRevision":10}
```

```json
{"type":"chart.subscribed","sessionId":"cs_demo","epoch":"e1","afterRevision":10,"headRevision":11}
```

```json
{
  "type": "chart.patch", "schemaVersion": 2, "sessionId": "cs_demo", "epoch": "e1",
  "baseRevision": 10, "revision": 11, "asOf": "2026-11-27T00:10:00Z",
  "ops": [
    {"op": "candle.upsert", "row": {"openTime": "2026-11-27T00:05:00Z", "closeTime": "2026-11-27T00:10:00Z", "open": "100", "high": "103", "low": "98", "close": "102", "volume": "21", "state": "confirmed"}},
    {"op": "series.point.upsert", "instanceId": "trend", "seriesId": "lower", "row": {"t": "2026-11-27T00:05:00Z", "v": "97", "segmentId": "up1"}},
    {"op": "series.point.upsert", "instanceId": "trend", "seriesId": "src", "row": {"t": "2026-11-27T00:05:00Z", "v": "100.5", "segmentId": "src1"}},
    {"op": "object.delete", "instanceId": "zones", "id": "zone-001"}
  ]
}
```

支持 `candle.upsert/delete`、`series.point.upsert/delete`、`object.upsert/delete`、`event.upsert/delete` 和 `study.status`。更新采用完整行替换，删除按快照中的逻辑主键，K 线按 `openTime`、序列点按 `(instanceId,seriesId,t)`、对象和事件按 `(instanceId,id)`、study 状态按 `(instanceId)` 整体替换（`status` ∈ `ready` | `warmingUp`，与快照内该 study 的 `status` 字段同义）。填充随引用点更新。已删除的对象以版本化删除记录阻止旧分页将其复活。需要展示已失效区间时，用含 `visibleUntil` 和明确右边界的 `object.upsert` 表达。增量可更新已经显示的历史 bar 和图元。前端在一帧内先完成归并，再触发一次重绘。

客户端只接受当前会话和 epoch。帧版本小于等于已应用版本时忽略。`baseRevision` 不等于当前版本时停止应用并带最后已应用版本重新握手。网络重连后重新发送所有有效订阅。若积压溢出、重放窗口过期或 epoch 改变，服务端发重置指示。客户端获取新的原子快照，清理旧快照、历史页和删除记录，依新版本重新订阅。会话已过期则重新创建。切换参数时用请求代次防止旧 HTTP 响应或旧帧覆盖新图。

```json
{"type":"chart.reset","sessionId":"cs_demo","epoch":"e2","reason":"REPLAY_EXPIRED","action":"snapshot"}
```

## 历史翻页与释放

首个历史请求组合使用 `snapshotToken`、当前最早已加载 bar 的 `beforeExclusive` 和 `limit`。后续请求使用同一 token 与服务端返回的 `nextCursor`，游标已编码下一个排他边界。游标与显式时间边界互斥。token 绑定用户、会话、epoch、revision、输入数据版本和日历版本。源数据已修订时，服务端重放固定版本。历史版本不可用则返回 `SNAPSHOT_EXPIRED`，客户端重新获取整张快照。

```json
{"snapshotToken":"snap_demo_10","beforeExclusive":"2026-11-27T00:00:00Z","limit":1}
```

```json
{
  "sessionId":"cs_demo","epoch":"e1","revision":10,"asOf":"2026-11-27T00:05:00Z","snapshotToken":"snap_demo_10",
  "range":{"fromInclusive":"2026-11-26T23:55:00Z","toExclusive":"2026-11-27T00:00:00Z"},"nextCursor":"cur_demo_2355",
  "candles":[{"openTime":"2026-11-26T23:55:00Z","closeTime":"2026-11-27T00:00:00Z","open":"96","high":"99","low":"94","close":"97","volume":"13","state":"confirmed"}],
  "studies":[
    {"instanceId":"trend","points":{"lower":[],"src":[{"t":"2026-11-26T23:55:00Z","v":"96.5","segmentId":"src1"}]},"objects":[],"events":[]},
    {"instanceId":"zones","points":{},"objects":[{"id":"zone-001","kind":"rectangle","from":{"t":"2026-11-26T23:55:00Z","price":"99"},"to":{"t":"2026-11-27T00:00:00Z","price":"95"},"extend":"right","visibleFrom":"2026-11-27T00:05:00Z","style":{"color":"#2157F3","opacity":0.2}}],"events":[]}
  ]
}
```

历史页返回 `[fromInclusive,toExclusive)` 内的 bar 与点。事件取锚点在页内且在该快照时已产生者。画线、区域按与页面时间范围相交查询，左端在前页、旧右边界仍落在本页、或持续向右延伸的对象均要携带完整对象。历史回放到较早观察时刻时，应用 `visibleFrom`、`visibleUntil`、`observedAt` 恢复当时可见图层。逐 bar 重现发生过多次修改的图形需要从对应时刻的状态检查点重放变更，仅一张最终对象快照不能提供全过程。服务端从页之前的合法状态检查点或起始历史预热，按交易所时区、休市/午休及月历划分实际 bar。客户端保留实时侧逐键修订和删除记录，历史页 revision 较旧时只补未被后续修订的数据，并保留屏幕的时间锚点。到达历史起点时 `nextCursor=null`。

离开图表时客户端发送 `chart.unsubscribe` 并释放会话。WS 断开时服务端回收该连接的订阅并在有限保留期内允许重连，空闲到期时释放剩余实例。共享计算按授权范围、来源产物、参数、市场、周期、输入修订和模式区分。释放一个会话不得终止其他会话引用的计算。

旧行情 WS 请求使用 `action`，图表协议帧使用 `type`。握手处理器须先按键分流到相应解码器，同时覆盖同一连接收发两种协议的兼容测试。

## 错误、资源和协议验收

| HTTP 或 WS | 场景与客户端行为 |
| --- | --- |
| `400` | schema 版本、类型、游标、参数取值不合法，返回字段和实例位置 |
| `401 / 404` | 未登录返回 401。不存在或无权查看的来源、版本、会话返回统一的 404。WS 每次订阅重新核验会话所有权 |
| `409` | 幂等键冲突或版本冲突。调用方修正请求或获取新快照 |
| `410` | 自有会话到期或历史版本不可重放。按 `SESSION_EXPIRED` 或 `SNAPSHOT_EXPIRED` 分别重建会话或快照。`HISTORICAL_VERSION_UNAVAILABLE` 表示所请求的历史版本已不可用，用户可另选有记录的时点 |
| `422` | `UNSUPPORTED_CAPABILITY`、`MODE_UNAVAILABLE`、`ARTIFACT_UNAVAILABLE` 或缺少声明的历史/多周期数据。显式报告缺项，用户可重新选择可用产物/模式 |
| `429 / 503` | 每用户实例数、窗口或推送背压达到限额，或计算服务暂不可用。响应提供可重试性。超限的初始计算不得静默截断图层 |

错误兼容现有 `code/message`，图表接口可加 `instanceId`、`missingCapabilities`、`retryable`。会话禁止注入任意代码、通配订阅他人数据或由可视信号路由到执行系统。服务端验证实例数、图元数、消息大小、输出引用、图元样式和数值，能力列表只接受已知值。

```json
{"code":"UNSUPPORTED_CAPABILITY","message":"图表适配器缺少所选指标需要的蜡烛逐根配色","instanceId":"zones","missingCapabilities":["candleStyle"],"retryable":false}
```

上线验收覆盖同一来源不同参数独立、同 bar 多标记、趋势断线与填充空隙、暂态事件撤回/收盘去重、快照期间并发更新、重复帧、重连缺帧、翻页与实时删除交错、早于左边界的延伸对象、跨交易时段和跨用户隔离。对同一行情输入，历史整段计算与连续应用快照及增量后的已确认事件、对象和数值应一致，以实施计划的误差规则判定。

## 第 1 轮实现范围（HTTP 部分）

2026-11-28 实现。本节记录首轮已落地的 HTTP 子集与上文草案的字段级差异；上文其余内容（WS 订阅、历史翻页、preview 模式、Pine 编译等）仍为草案。会话为进程内存态（重启即失，客户端按契约重建），不写任何交易表；`chart` 包仅依赖 auth/marketdata/indicator/config/web。

### 已实现端点

| 方法与路径 | 结果 |
| --- | --- |
| `POST /api/v1/chart-studies/compile` | 校验 Python 图表源码并保存用户私有不可变产物，返回 `201`；同属主 + 同 studyKind + 同语言 + 同源码摘要命中编译缓存返回 `200` 且不创建新产物；该用户产物数已达上限（`tradepulse.chart-studies.max-artifacts-per-user`，默认 200）且非缓存命中 → `429 RATE_LIMITED`（`retryable:true`） |
| `GET /api/v1/chart-studies/artifacts` | 当前用户产物列表（新增于本节），`{"items":[{artifactId, studyKind, name, sourceDigest, requiredCapabilities, overlay, warmup, params, createdAt}]}`，最新在前。`params` 为产物的参数声明数组（与 compile 响应的 `meta.params` 同源，形如 `[{key,type,default,min?,max?,step?}]`），供行情页渲染改参输入 |
| `DELETE /api/v1/chart-studies/artifacts/{artifactId}` | 删除私有产物（AC-05）：先终止所有引用它的会话——订阅者收到 `chart.reset {action:"session", reason:"ARTIFACT_REVOKED"}`——再删产物；响应 `200 {"artifactId","revokedSessions":[...]}`。非法 UUID → `400`，未知或他人产物统一 `404`。删除后同一源码再次编译生成新产物（编译缓存行随删除失效） |
| `POST /api/v1/chart-studies/sessions` | 一次完成全部校验与计算，成功后登记并返回 `201` 快照；幂等键重放返回 `200` 同一会话 |
| `GET /api/v1/chart-studies/sessions/{sessionId}/snapshot` | 由物化状态重建快照，重复读取字节一致，`revision` 不变 |
| `POST /api/v1/chart-studies/sessions/{sessionId}/preview` | 未收盘 bar 预览（AC-10）：请求 `{"bar":{openTime,closeTime,open,high,low,close,volume}}`，对每个 artifact 研究从「上次收盘检查点」只算这一根；响应 `{schemaVersion,sessionId,epoch,revision,bar,committed:false,studies:[{instanceId,committed,phase:"preview",events,series,objects,varip}]}`。**不写回会话状态、不涨 revision、不广播**；事件 `state="preview"`、`confirmedAt=null`。未知会话 `404`，历史会话/非法 bar `400`。v1 指标暂不参与预览。部署级开关 `tradepulse.chart-studies.current-bar-preview=off`（只提供收盘行情的市场）时，快照 `capabilities.currentBarPreview=false`，本端点返回 `409 PREVIEW_UNSUPPORTED`（不可重试） || `DELETE /api/v1/chart-studies/sessions/{sessionId}` | `204`；未知或他人会话统一 `404`；删除后保留短生命周期属主墓碑，同一属主重复删除仍 `204` |

`POST /sessions/{id}/history` 已于 2026-11-28 实现（AC-07）：请求 `{"schemaVersion":2,"snapshotToken":"<会话 token>","beforeExclusive":"<iso>"|"cursor":"cur_…","limit":1..2000}`，`cursor` 与 `beforeExclusive` 互斥（同时给出或都缺 → `400`）；`snapshotToken` 绑定 sessionId/epoch/revision，与当前会话不一致 → `410 SNAPSHOT_EXPIRED`（`retryable:true`，客户端重新拉快照）。响应即上文草案的 `range/nextCursor/candles/studies[{instanceId,points,objects,events}]`；每页都从「页之前的预热窗口」用与创建会话相同的 `computeAll` 例程重算，因此历史页与整段计算在同一行情输入上一致，且不改写会话状态（只读）。到达历史起点时 `nextCursor=null`；发布窗口之前仍有 bar 时快照 `page.hasMore=true`，否则 `false`。

### 编译请求/响应

请求 `{"schemaVersion":2,"studyKind":"indicator|strategy","language":"python|pine","sourceText":"…"}`。`schemaVersion != 2` → `400`；空白或超 256KB 源码 → `400`；`language` 非 `python`/`pine` → `422` `COMPILER_UNAVAILABLE`。

**`language:"pine"`（AC-06，2026-11-28 实现）**：原稿交给 Runtime 的 `POST /v1/chart-strategy/transpile` 做**静态**转译（不执行用户代码），失败按带源行的诊断返回 `422 VALIDATION_FAILED`（`diagnostics[].line` 从 `line N, column C:` 或 `(line N)` 提取）；成功后用转译产物照常过图表沙箱校验，再落库：产物的 `source_text` 是**转译后的 Python**，`language` 列仍是 `PYTHON`，`source_digest` 是**Pine 原稿**的 sha256（同原稿重导入命中缓存），`meta` 追加 `pineSourceDigest`/`pineSourceChars`。响应额外给出 `language:"pine"`、`generatedLanguage:"python"`、`pineSourceDigest`。Runtime 不可达 → `502 UPSTREAM_ERROR`（`retryable:true`）。

Python 校验 FAILED → `422` `VALIDATION_FAILED` 诊断，message 透传 Python 文案，含 `(line N)` 或 `line N:` 时提取行号填入 `line`。产物表 `chart_artifacts`（迁移 V29）含 `kind CHECK (INDICATOR, STRATEGY)`、`language CHECK (PYTHON)` 与 `UNIQUE (user_id, kind, language, source_digest)` 编译缓存键。

成功响应：

```json
{"schemaVersion":2,"artifactId":"<uuid>","studyKind":"strategy","language":"python","status":"ready",
 "name":"超级趋势特殊形态策略","sourceDigest":"<sha256 hex>","requiredCapabilities":["fillBetween","line","marker","segments"],
 "meta":{…校验输出的完整 META…},"createdAt":"2026-11-28T00:00:00Z"}
```

Python worker 不可用（启动失败/超时/非 JSON 输出）→ `502` `UPSTREAM_ERROR`、`retryable:true`。

### 创建会话

请求在上文草案基础上新增可选 `historyStart`（首个计算 bar 的 `openTime`，必须等于已存在 bar，否则 `422 HISTORICAL_VERSION_UNAVAILABLE`；钉住后计算从该 bar 到头部，不再做 `limit+W` 裁剪）。校验顺序：`schemaVersion`（≠2 → 400）→ `instrumentId`（未知 → 404）→ `interval`（`Intervals.requireSupported`）→ `mode`（仅 `confirmed`，否则 `422 MODE_UNAVAILABLE`）→ `limit`（缺省 300，1..2000，越界 400）→ `studies` 1..8、`instanceId` 唯一且 `^[A-Za-z][A-Za-z0-9_-]{0,31}$`、`paneId` 仅 `main`（否则 `422 UNSUPPORTED_CAPABILITY` 带实例名）→ 来源解析 → 能力与参数 → 取数与计算。

- 来源：`artifact` 按属主校验（他人/未知统一 404）；`indicator` 为自有 v1 自定义指标，非 `ACTIVE` → `422 ARTIFACT_UNAVAILABLE` 带 `instanceId`；`strategy` → `422 ARTIFACT_UNAVAILABLE`（"strategy sources are not available for chart sessions in this build (Pine chart compiler pending)"），请求整体失败。
- 能力：请求提供 `rendererCapabilities` 时，各 study 所需能力（产物 META 的 `requiredCapabilities`；v1 指标按声明序列推导 `line`/`histogram`+`segments`）必须为其子集，否则 `422 UNSUPPORTED_CAPABILITY` 带 `instanceId` 与排序后的 `missingCapabilities`。
- 参数：按产物 META 或 v1 `paramsSchema` 装配（缺省用 default，`int` 类型必须整型，`min/max` 有界），未知键或违规 → `400` 并点名 key 与实例。
- 幂等：同属主 + 同 `Idempotency-Key` + 字节一致请求体，10 分钟内返回 `200` 同一会话；同键不同体 → `409 CONFLICT`。
- 上限：每用户在册会话 20 个，超出 `429 RATE_LIMITED`、`retryable:true`。

### 快照

```json
{"schemaVersion":2,"sessionId":"<uuid>","epoch":"<16 位 hex>","revision":1,
 "snapshotToken":"<sessionId>:<epoch>:<revision>","instrumentId":"BINANCE:SPOT:BTCUSDT","interval":"5m",
 "mode":"confirmed","streamable":true,"historyStart":"<首个计算 bar 的 openTime>","asOf":"<最新计入 bar 的 closeTime>",
 "dataAsOf":"<计入 bar 的最大 candle.asOf>","calendar":{"id":"crypto-24x7","version":"1","timeZone":"UTC"},
 "page":{"beforeExclusive":"<首根发布 K 线 openTime>","hasMore":false},
 "candles":[{"openTime","closeTime","open","high","low","close","volume","state":"confirmed"}],
 "studies":[{"instanceId","paneId":"main","sourceRef":{…回显…},"sourceDigest":"<sha256>","status":"ready|warmingUp",
   "params":{…生效参数…},
   "series":[{"id","kind","title","visible","gapPolicy":"segments","style":{"color","width"},"points":[{"t","v","segmentId"}]}],
   "fills":[{"id","a","b","gapPolicy":"intersection","style":{"color","opacity"}}],"objects":[],
   "events":[{"id","kind","order","anchorTime","observedAt","confirmedAt","state":"confirmed","marker":{…}|null}]}]}
```

相对草案的新增/明确字段：`GET /artifacts` 列表端点、请求与快照的 `historyStart`、快照的 `dataAsOf`（计入 bar 的最大 candle.asOf）、study 的 `status` 与 `params`（生效参数）、错误体扩展 `instanceId`/`missingCapabilities`/`retryable`（diagnostics 存在时错误体另附 `artifactId:null`）、422 家族扩充 `MODE_UNAVAILABLE`/`ARTIFACT_UNAVAILABLE`/`HISTORICAL_VERSION_UNAVAILABLE`/`UNSUPPORTED_CAPABILITY`（另有 `COMPUTATION_TOO_LARGE`：计算窗口超过 `tradepulse.chart-studies.max-computed-bars`（缺省 5000）时返回）、429 `RATE_LIMITED`，以及 DELETE 的墓碑幂等语义。日历按标的资产类别描述性标注（CRYPTO → `crypto-24x7`/UTC，CN_STOCK → `cn-stock-exchange`/Asia/Shanghai）。

### 时间与预热规则

- **closeTime 规则**：`closeTime = openTime + 周期`；`5m/15m/1h/4h/1d` 固定时长，`1w` 固定 7 天，`1M/1y` 走 UTC 日历（`plusMonths/plusYears`）。局限：本轮不感知交易日历，CN_STOCK 的休市/午休不做切分，日历字段仅为描述性标注。
- **对外时间**：一律整秒 UTC 字符串 `yyyy-MM-dd'T'HH:mm:ss'Z'`；价格、成交量与序列值保持十进制字符串原样（Python 产出不做再格式化）。
- **计算窗口**：取数一次完成。`asOf` 会话仅计入 `closeTime ≤ asOf` 的 bar，一根都不满足 → `422 HISTORICAL_VERSION_UNAVAILABLE`；无 `asOf` 时取到最新 bar。未钉 `historyStart` 时取最新 `limit + W` 根（`W` = 各 study warmup 的最大值）。发布窗口 = 最新 `min(limit, 计算根数)` 根。
- **预热裁剪**：bar 从首个计算 bar 起计 compute index；study 的输出（series 点与事件）仅发布 compute index ≥ 该 study 自身 warmup 的 bar（预热伪值不达客户端）。发布窗口内没有合格 bar 的 study `status:"warmingUp"`、输出为空，否则 `"ready"`。
- **历史回放（创建时）**：`asOf` 仅限 `confirmed`；必须是合法时刻且不在未来（否则 400）。历史会话 `streamable:false`、快照 `asOf` 为请求值、后续 WS 订阅返回 `HISTORICAL_VERSION_UNAVAILABLE`，且永不接收增量。

### v1 指标适配器

`sourceRef.kind=indicator` 的 study 复用 v1 `compute(ctx)` 批算：取最后「发布窗口 + warmup」根计算 bar（不含 `closeTime`，与 v1 series 同口径）调用现有 Runtime 通道，稀疏点对齐到每个发布 bar——v1 省略键（na）→ `v:null`；`line` 序列每遇缺口递增 `segmentId`（`"s<n>"`），`histogram` 恒为 `"s1"`；序列声明 `{id:<key>, kind, title, visible:true, gapPolicy:"segments", style:{color: META 颜色或 "#7a6ff0", width:1}}`；`fills:[]`、`events:[]`。参数装配与错误映射与 `CustomIndicatorService.series` 一致（用户错误 → 400，Runtime 不可达 → 502）。

### Python worker CLI 契约

Java 以 `python3 -X utf8 -m tradepulse_runtime.chart_compute` 每请求拉起一个 worker：stdin 一个 JSON 请求，stdout 恰一行 JSON；退出码 0 成功、1 用户/校验错误（stderr `{"message":…}`）、2 坏载荷（宿主缺陷）。环境变量为纯白名单（`PATH/SYSTEMROOT/WINDIR/TEMP/TMP/COMSPEC/PATHEXT/HOME/LANG/LC_ALL`），`PG_DSN` 与一切 `TRADEPULSE_*` 不下发，另注入 `PYTHONPATH/PYTHONIOENCODING/PYTHONUTF8/PYTHONDONTWRITEBYTECODE`。`validate` 请求 `{"mode":"validate","sourceText"}` → `{"status":"OK|FAILED","error","meta"}`；`compute` 请求 `{"mode":"compute","sourceText","params","startState","consumedCount","stepFrom","bars"}`（bar 恰七个字符串字段 `openTime/closeTime/open/high/low/close/volume`，openTime 严格升序，≤5000 根）→ `{"state","consumedCount","lastOpenTime","series":{<id>:[{"t","v","segmentId"}]},"events":[{"id","kind","order","anchorTime","observedAt","confirmedAt","state","marker"}]}`，仅覆盖步进 bar、升序。Java 侧墙钟超时 `tradepulse.chart-studies.worker-timeout-seconds`（缺省 30，超时 `destroyForcibly`），stdout 上限 32MB；`startState/consumedCount/stepFrom` 供后续收盘增量续算（本轮恒为 `null/0/0`）。

### 本轮未实现（映射验收项）

- WS 订阅/补发/增量以外的历史相关能力：分页跨左边界对象携带、乱序/缺号与同终点结构比较的验收 → **AC-07 剩余项**。
- Pine/strategy 编译（`sourceRef.kind=strategy`、`language=pine`）→ **AC-06**。
- 产物 CRUD 与撤权重鉴权（当前仅有列表；产物不可删除、撤权不触发会话终止）→ **AC-05**。
- 绘图对象 `objects`、多周期依赖、`preview` 模式 → **AC-08/09/10**。


## 第 1 轮实现范围（收盘增量与 WebSocket）

2026-11-28 实现。本节记录首轮已落地的收盘增量与 WS 子集；仍为草案的部分见文末「本轮未实现」。

### 帧与字段（`/ws/marketdata`，与旧行情协议共存）

客户端 → 服务端（同一已鉴权连接；`type` 键帧分流到图表分发器，`action` 键帧保持旧行为）：

```json
{"type":"chart.subscribe","sessionId":"<uuid>","epoch":"<16 位 hex>","afterRevision":0}
```

```json
{"type":"chart.unsubscribe","sessionId":"<uuid>"}
```

服务端 → 客户端：

| 帧 | 字段 |
| --- | --- |
| `chart.subscribed` | `sessionId`、`epoch`、`afterRevision`（回显）、`headRevision`（当前 revision） |
| `chart.unsubscribed` | `sessionId` |
| `chart.patch` | `type`、`schemaVersion:2`、`sessionId`、`epoch`、`baseRevision`、`revision`、`asOf`（最新计算 bar 的 closeTime）、`ops[]` |
| `chart.reset` | `sessionId`、`epoch`（当前值）、`reason`、`action`；`reason` ∈ `REPLAY_EXPIRED` \| `SOURCE_REVISED` \| `WINDOW_EXPIRED` \| `SESSION_EXPIRED` \| `SESSION_CLOSED` \| `ARTIFACT_REVOKED`（来源产物被删除/撤权，客户端移除该研究后重建）；`action` ∈ `snapshot`（重新 `GET snapshot` 后再订阅）\| `session`（重新创建会话） |
| `chart.error` | `sessionId`（形状可辨时）、`code`、`message`；`code` ∈ `NOT_FOUND` \| `SESSION_EXPIRED` \| `HISTORICAL_SESSION` \| `VALIDATION_ERROR` \| `UPSTREAM_ERROR` |

### 订阅 / 补发 / 重置判定表

| 判定（按序） | 结果 |
| --- | --- |
| 帧形状非法（缺 `sessionId`/`epoch`、`afterRevision` 非整数或 < 0、未知 type） | `chart.error VALIDATION_ERROR`，连接不断开 |
| 会话不存在或非属主；属主墓碑仍在（已 DELETE/回收） | `chart.error NOT_FOUND`；有墓碑时 `chart.error SESSION_EXPIRED` |
| 会话为历史回放（`asOf`） | `chart.error HISTORICAL_SESSION` |
| epoch 不一致；或 `afterRevision > headRevision`；或重放缓冲不再覆盖 `(afterRevision, head]`（缓冲保留最近 512 个 patch，补发必须从 `afterRevision+1` 连续） | `chart.reset {REPLAY_EXPIRED, snapshot}`，附带当前 epoch，不登记订阅 |
| 通过 | 持会话锁登记订阅 → 发 `chart.subscribed` → 按序补发缓冲中 `revision > afterRevision` 的 patch（字节原样） |

登记与补发在同一锁内完成，实时 patch 不会插队在补发之前。`chart.unsubscribe` 移除订阅并回 ack；WS 连接关闭时服务端摘除该连接的全部图表订阅。`DELETE /sessions/{id}` 与空闲/到期回收在移除会话前向订阅者发送 `chart.reset {SESSION_CLOSED | SESSION_EXPIRED, session}`。

### patch 构造与 op 顺序

一个收盘通知对每个匹配会话只构造一个 `chart.patch`（`revision = baseRevision + 1`），op 按以下顺序排列：

1. 窗口滑出删除（发布数将超过 `limit` 时丢弃最老的已发布 bar，按 bar 升序）：`candle.delete {openTime}`、`series.point.delete {instanceId, seriesId, t}`（该时刻每条有序列点的序列各一条，含 v:null 占位点）、`event.delete {instanceId, id}`（锚定在该时刻的事件）；
2. `candle.upsert {row:{openTime, closeTime, open, high, low, close, volume, state:"confirmed"}}`（新 bar 升序，只含落在最终发布窗口内的 bar：整批新 bar 全部参与推进计算，但批内已滑出最终窗口的 bar 不进补丁；删除在前、upsert 在后，同一 `openTime` 不会先删后加回）；
3. artifact study 的 `series.point.upsert {instanceId, seriesId, row:{t, v, segmentId}}`（按声明 series 顺序、bar 升序；预热未满或窗口外的 bar 不发布）与 `event.upsert {instanceId, row:{id, kind, order, anchorTime, observedAt, confirmedAt, state, marker}}`（`order` 升序）；
4. v1 指标的 diff：整窗重算后与上一份点集比对，`series.point.upsert`（新/变更点，含 segmentId 变化引起的后续点重发）与 `series.point.delete`（消失点；滑出时刻已由第 1 步覆盖，不重复）；
5. `study.status {instanceId, status}`：仅当该帧内某 study 的 `ready`/`warmingUp` 状态相对上一状态发生变化时发出（未变化不重复携带），每实例至多一条，按快照 studies 顺序排列。快照仍是权威状态；重放缓冲保存补丁原文，断线补发后客户端按序归并与不重连一致。

artifact study 折叠为一次 `compute` 续算：`bars` = 首 root 新 bar 之前最多 `warmup` 根会话尾部 bar + 全部新 bar，`stepFrom` = 上下文根数，`startState`/`consumedCount` 取会话存储的检查点并回写。同一通知内所有 study 计算全部成功后才替换会话状态并发帧；任一失败则不改会话、按 revision 去重发送一次 `chart.error {UPSTREAM_ERROR | VALIDATION_ERROR}`（重复失败不刷屏），下次通知自动重试。

### 幂等与重算语义

- **重复通知幂等**：无新 bar 且无修订 → 不发帧、revision 不变（按状态判定，与通知次数无关）。
- **SOURCE_REVISED**（会话窗口内有 bar 被删除、OHLCV 变更或窗口内补插）：以最新读到的窗口整体重算（钉住会话仍从原 historyStart 起），换代 epoch、revision 单调 +1、清空重放缓冲，广播 `chart.reset {SOURCE_REVISED, snapshot}`；重算后的快照与同一 `historyStart` 全新会话逐字段等价。
- **WINDOW_EXPIRED**（`computedBars + 新增 > max-computed-bars`）：以最新 `limit + W` 根重算（与未钉 `historyStart` 会话一致），同样换代 epoch、revision +1、清空缓冲，广播 `chart.reset {WINDOW_EXPIRED, snapshot}`。
- **等价验收**：同一 studies、同一 pinned `historyStart` 下，「先建会话再逐 bar 应用全部 patches」与「N 根收盘后全新创建」的 candles 与 studies（含事件 id 与同 bar `order` 0..n−1）解析 JSON 深度相等。

### 监听交接与发送锁

`CandleNotifyListener` 收到 `candle_updated` 后先按旧行为推送 `type:"candle"`，再解析载荷中的 `openTime` 交给 `ChartIncrementService.onCandleChanged(instrumentId, interval, openTime)`：该方法立即返回 `CompletableFuture`（在 `tradepulse.chart-studies.increment-workers:4` 的虚拟线程有界池上执行，K 线监听线程永不被 Python 计算阻塞），future 在全部匹配的实时会话处理完成后完成；意外失败在记日志后使 future 异常完成，绝不同步抛出。K 线推送与 chart 帧经共享的按会话串行化发送助手（`synchronized (wsSession)` 内 `isOpen` 判断后 `sendMessage`，IOException 记 debug）写出，candle 帧与 chart 帧对同一条连接互斥写入；增量广播在持有会话锁的情况下遍历订阅者发送。

### 有界加载

会话创建不再整段加载标的历史：未钉 `historyStart` 无 `asOf` 取最新 `limit + W` 根；未钉且有 `asOf` 取最新 `limit + W + 1` 根（`openTime < asOf`）过滤 `closeTime ≤ asOf` 后取末尾 `limit + W` 根；钉住 `historyStart` 时在 `[historyStart, asOf]` 内最多读取 `max-computed-bars + 1` 根，范围真实存在但超预算 → `422 COMPUTATION_TOO_LARGE`（探测查询只取 1 根判定 historyStart 是否存在）。读取仍在一个只读事务内一致。收盘增量的重读同样有界（最新 `maxComputedBars + 1` 根）。

### 本轮仍未实现

盘中 `preview` 模式、历史翻页 `POST /sessions/{id}/history`、多周期依赖、Pine/strategy 编译保持草案（AC-05/06/07 历史页部分/08/09/10）。会话仍为进程内存态（重启即失），WS 帧在断线后依赖重放缓冲（512 个 patch）补发，超出即按 `REPLAY_EXPIRED` 重置。
