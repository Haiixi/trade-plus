# 行情信号上图实施计划（2026-12-11）

> 设计：[2026-12-11-market-signals-chart-design.md](../specs/2026-12-11-market-signals-chart-design.md) · 接口：[2026-12-11-market-signals-chart-api.md](../api/2026-12-11-market-signals-chart-api.md)
> 工作流：B（第 2 轮）· 分支：`features/261211-track-b-platform` · 状态：已实现，主会话验收通过

## 1. 目标

- 新增 `GET /api/v1/signals`：按标的、周期与可选时间范围返回当前用户自己的策略或策略组合产生的信号，含 `payload`。
- K 线图把买入信号画在 K 线下方（向上箭头、涨色）、卖出信号画在上方（向下箭头、跌色），只画在已加载的 K 线上。
- 信号箭头不受「显示标签」开关与渲染预算降级影响。
- 鼠标停在信号所在 K 线时展示 thesis；没有 thesis 时降级为只显示方向与来源。
- 接口缺失、返回空、请求失败时图表不报错，行为与改动前一致。

## 2. 涉及模块

| 动作 | 路径 | 内容 |
| --- | --- | --- |
| 新增 | `tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/api/SignalQueryController.java` | `GET /api/v1/signals`，参数 `instrumentId`、`interval`、`from`、`to`、`limit` |
| 新增 | `tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/service/SignalQueryService.java` | 原生 SQL 查询、归属过滤、`limit` 归一化、`payload` 解析 |
| 新增 | `tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/dto/response/UserSignalResponse.java` | 单条信号响应记录 |
| 新增 | `tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/dto/response/UserSignalListResponse.java` | 列表响应记录（只含 `items`） |
| 新增 | `tradepulse-bootstrap/src/test/java/com/tradepulse/strategy/UserSignalsApiTest.java` | 接口契约测试 |
| 新增 | `apps/web/src/features/markets/marketSignalsApi.ts` | 类型与 `fetchMarketSignals` |
| 新增 | `apps/web/src/features/markets/marketSignalModel.ts` | 信号 → 标记、thesis 行提取、按时间分组 |
| 新增 | `apps/web/src/features/markets/useMarketSignals.ts` | 取数 hook（清空重取、防抖后台刷新、过期响应丢弃） |
| 修改 | `apps/web/src/features/markets/components/CandleChart.tsx` | 新增可选属性 `marketSignals`；信号箭头与本地标记合并；悬停 thesis 图例；`sr-only` 箭头镜像 |
| 修改 | `apps/web/src/features/markets/pages/MarketAnalysisPage.tsx` | 调用 hook、`useMemo` 生成 overlay、传给 `CandleChart` |
| 修改 | `apps/web/src/shared/i18n.tsx` | 新增 `market_signal_*` 中英文案 |
| 复用 | `apps/web/src/shared/enumLabels.ts` | 不新增映射；信号 thesis 复用既有 `ZONE_TYPE_LABELS`、`ZONE_STATUS_LABELS`、`SIDE_LABELS` |
| 新增 | `apps/web/tests/marketSignalModel.test.ts` | 纯函数单测 |
| 新增 | `apps/web/tests/browser/market-signals.e2e.mjs` | 三阶段浏览器端到端脚本 |
| 新增 | `docs/superpowers/specs/2026-12-11-market-signals-chart-design.md` | 设计 |
| 新增 | `docs/superpowers/api/2026-12-11-market-signals-chart-api.md` | 接口文档 |
| 新增 | `docs/superpowers/plans/2026-12-11-market-signals-chart.md` | 本计划 |

## 3. 实际实施步骤

### 步骤 1：后端查询接口

- `SignalQueryController`：`@RequestMapping("/api/v1/signals")` + `@GetMapping`，用 `@AuthenticationPrincipal` 取当前用户。
- `SignalQueryService`：
  - 原生 SQL 直接查 `signals`，`LEFT JOIN strategies st`、`LEFT JOIN strategy_books b`，同时带出 `sourceName` 与来源 publicId；
  - `WHERE (st.user_id = ? OR b.user_id = ?)`，归属过滤在 SQL 里一次完成；
  - `instrument_id`、`interval` 必填，时间范围按 `bar_time` 闭区间过滤；
  - 时间参数转成 ISO 字符串并以 `CAST(? AS timestamptz)` 传入，避免可空参数在 PostgreSQL 下的类型推断问题；
  - `payload::text` 取出后由 `JsonMapper` 解析为 `Map<String, Object>`，`null` 或非法 JSON 返回 `null`；
  - `ORDER BY s.bar_time DESC, s.id DESC`，`LIMIT` 用归一化后的值；
  - 缺参数抛 `ApiException(VALIDATION_ERROR, 400)` 并带中文；`limit` 用 `Math.max(1, Math.min(limit, 200))`。
- `UserSignalResponse` 字段：`id`、`strategyPublicId`、`bookPublicId`、`sourceName`、`instrumentId`、`interval`、`side`、`strength`、`barTime`、`payload`、`createdAt`；`UserSignalListResponse` 只有 `items`。
- 验证：`mvn -pl tradepulse-bootstrap -Dtest=UserSignalsApiTest test`。

### 步骤 2：前端客户端与纯函数

- `marketSignalsApi.ts`：`MarketSignal` / `MarketSignalList` 类型，`fetchMarketSignals({ instrumentId, interval, limit = 200 })` 走 `apiFetch`。
- `marketSignalModel.ts`：
  - `signalToMarker(signal)`：买入 `belowBar` + `arrowUp` + 涨色，其它 `aboveBar` + `arrowDown` + 跌色，`id` 为 `ms:<id>`，`size` 1.5；
  - `signalThesisLines(signal)`：从 `payload.thesis` 提取五行，跳过空值与错误类型；
  - `groupSignalsByTime(signals)`：按 `barTime` 秒分组，无法解析时间的信号丢弃。
- 验证：`node --experimental-strip-types --test tests/marketSignalModel.test.ts`。

### 步骤 3：取数 hook

- `useMarketSignals({ instrumentId, interval, enabled, refreshKey })`：
  - `enabled` 为假时不发请求，状态 `idle`；
  - 标的或周期变化时清空信号并立即重取；
  - `refreshKey` 变化时防抖 1.5 秒后台重取，期间保留已有信号；
  - 失败时状态 `error` 且信号为空；
  - 用请求代次丢弃过期响应（标的 / 周期已变或组件已卸载）。

### 步骤 4：图表接线

- `CandleChart` 新增可选属性 `marketSignals?: { markers; signalsByTime }`；未传时行为与改动前一致。
- 标记合并：本地标记按「显示标签」过滤，信号标记始终参与，两者都经 `filterMarkersToBars` 过滤到已加载 K 线，合并后按时间升序。
- 悬停：`shownSignals` 取当前 K 线时间（悬停或最后一根）上的信号；有信号时渲染 thesis 图例，位置排在本地事件图例下方。
- `sr-only` 镜像：`drawnSignalRows` 只列已加载 K 线上的信号，供端到端脚本读取。
- 页面：`useMarketSignals` 的 `enabled` 为 `!isTrend`，`refreshKey` 复用 `zoneRefreshKey`；`useMemo` 生成 overlay，无信号时为 `undefined`。

### 步骤 5：单元测试

- `tests/marketSignalModel.test.ts` 覆盖：
  - 买入/卖出标记的位置、形状、颜色与 id；
  - `barTime` 取整到秒；
  - thesis 五行提取、部分字段、空值/错误类型混合、缺失与畸形 thesis；
  - 按时间分组保持输入顺序、无法解析时间的信号被丢弃。
- 验证：`node --experimental-strip-types --test tests/marketSignalModel.test.ts`。

### 步骤 6：浏览器端到端脚本

- `tests/browser/market-signals.e2e.mjs` 只用 Node 标准库与 Chrome DevTools 协议；Chrome 取 `CHROME_BIN`，回退 `/opt/chrome-testing/chrome-linux64/chrome`；基址 `E2E_BASE`，默认 `http://127.0.0.1:5173`；账号取 `E2E_EMAIL` / `E2E_PASSWORD`，标的与周期取 `E2E_INSTRUMENT` / `E2E_INTERVAL`。
- 通过界面登录后打开标的 K 线页，用 Fetch 域拦截 `/api/v1/signals`，三阶段：
  1. 不拦截：走真实接口；本次运行环境该接口返回 404，断言页面不崩、无箭头、无 thesis、无未捕获异常（脚本对真实接口的具体状态只记 note，不写死）；
  2. 先返回空列表并存画布基线，再返回 5 条夹具（含同一根 K 线上的有 thesis 卖出与无 thesis 买入）：断言镜像箭头数量/位置/时间、跨页像素差、悬停 thesis 五行、方向与来源、本地化、无 thesis 降级；
  3. 返回 HTTP 500：页面不崩、无箭头、无 thesis、画布仍有内容、无未捕获异常。
- 断言写入 `--out` 目录的 `evidence.json`，每阶段留截图；全部通过才以 0 退出。
- 验证：`CHROME_BIN=/opt/chrome-testing/chrome-linux64/chrome node apps/web/tests/browser/market-signals.e2e.mjs --out <证据目录>`。

### 步骤 7：文档

- 写 design、api、本 plan 三份同 slug 文档；`README.md` 第 7 节三个清单各加一条。
- 验证：`ls -l` 三份文档；`git diff --stat -- README.md` 只有预期新增行。

## 4. 验证方式与结果

| 验证 | 命令 | 结果 |
| --- | --- | --- |
| 后端接口契约 | `mvn -pl tradepulse-bootstrap -Dtest=UserSignalsApiTest test` | 8 个用例全部通过（验收运行记录） |
| 前端纯函数单测 | `cd apps/web && node --experimental-strip-types --test tests/marketSignalModel.test.ts` | 9 个用例全部通过（0 失败） |
| 前端全量单测 | `cd apps/web && node --experimental-strip-types --test tests/*.test.ts` | 429 个用例：428 通过、1 跳过、0 失败 |
| 浏览器端到端 | `node apps/web/tests/browser/market-signals.e2e.mjs --out <证据目录>` | 40/40 断言通过，退出 0 |
| 前端构建与 lint | `cd apps/web && npm run build && npm run lint` | 本次未运行；实施与验收阶段是否执行未在本次文档补齐中核验 |

> 前端 `npm run build` / `npm run lint` 按任务约束不在本次文档补齐中运行；上表仅记录本次实际重跑或可核对到运行记录的结果。

## 5. 验收标准对照

| AC | 内容 | 证据 |
| --- | --- | --- |
| AC-1 | 只返回当前用户自己的策略 / 组合信号；`limit` 夹在 1–200；401 / 400 契约 | `UserSignalsApiTest` 的归属、组合、过滤、闭区间、200 条上限、401、缺参、非法时间用例 |
| AC-2 | 买入画下方向上箭头涨色、卖出画上方向下箭头跌色；只画已加载 K 线 | `marketSignalModel.test.ts` 的标记用例；浏览器脚本第 2 阶段镜像断言与像素差 |
| AC-3 | 箭头不受显示标签与渲染预算影响 | `CandleChart` 合并逻辑中信号标记不经过 `showLabels` 判断；浏览器脚本第 2 阶段在默认预算下断言箭头存在 |
| AC-4 | 悬停展示 thesis；无 thesis 不显示 | 浏览器脚本第 2 阶段悬停断言（五行存在、无 thesis 信号 `lines.length === 0`） |
| AC-5 | 接口缺失 / 空 / 失败时图表不报错 | 浏览器脚本第 1、2（空夹具）、3 阶段断言 |

## 6. 遗留与后续

- 前端固定 `limit=200`，不分页；更早的信号不展示。
- 信号图例与本地事件图例共用区域，信号较多时图例可能较长，未做折叠。
- 未做信号按类型/来源过滤；如需可扩展接口参数后再改前端。
