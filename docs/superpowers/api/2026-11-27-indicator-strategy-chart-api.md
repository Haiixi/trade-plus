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
| `DELETE /api/v1/chart-studies/sessions/{sessionId}` | 释放该会话的所有实例、订阅和计算状态，返回 `204`。同一所有者重试幂等 |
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

支持 `candle.upsert/delete`、`series.point.upsert/delete`、`object.upsert/delete` 和 `event.upsert/delete`。更新采用完整行替换，删除按快照中的逻辑主键，K 线按 `openTime`、序列点按 `(instanceId,seriesId,t)`、对象和事件按 `(instanceId,id)`。填充随引用点更新。已删除的对象以版本化删除记录阻止旧分页将其复活。需要展示已失效区间时，用含 `visibleUntil` 和明确右边界的 `object.upsert` 表达。增量可更新已经显示的历史 bar 和图元。前端在一帧内先完成归并，再触发一次重绘。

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
