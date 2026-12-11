# 行情后端区域与区域面板实施计划（2026-12-11）

> 设计：[2026-12-11-market-zones-chart-design.md](../specs/2026-12-11-market-zones-chart-design.md) · 接口：[2026-12-11-market-zones-chart-api.md](../api/2026-12-11-market-zones-chart-api.md)
> 批次：`pir/2026-12-11-001-track-b-round1/`（PIR 2.3.0）· 分支：`features/261211-track-b-platform` · 基线：`5eef0b7`
> 需求：B10、B36、B38（第 1 轮）；B37（第 2 轮）

## 1. 目标

- K 线图对当前标的与周期优先使用后端区域；后端区域可见时，本地研究层中订单块、缺口、摆动点、突破线四类对象默认隐藏，可在「本地预览」开关下以预览样式叠加。
- 加载中、后端无区域或后端不可用三种来源下，图表显示与改动前一致，面板标明来源；失败可重试。
- 新增区域面板，逐条显示类型、方向、状态、价格区间、锚点时间、有效期倒计时与失效价。
- 本轮是纯前端改动，不改 Java、Python、数据库迁移；不重启本机服务。

## 2. 涉及文件

| 动作 | 路径 | 内容 |
| --- | --- | --- |
| 新增 | `apps/web/src/features/markets/marketZonesApi.ts` | `MarketZone`、`MarketZoneList` 类型；`fetchMarketZones({ instrumentId, interval, page = 0, size = 200 })` |
| 新增 | `apps/web/src/features/markets/marketZoneModel.ts` | 纯函数：有效区域判定、区域转图表对象、来源判定、合并视图、倒计时、失效价、面板排序 |
| 新增 | `apps/web/src/features/markets/useMarketZones.ts` | 取数 hook：`{ status, zones, total, error, reload }`，含防抖刷新与过期响应丢弃 |
| 新增 | `apps/web/src/features/markets/components/MarketZonePanel.tsx` | 折叠面板、来源徽标、两个开关、重试、区域列表与倒计时 |
| 新增 | `apps/web/src/features/markets/marketZones.css` | 面板样式，含窄屏卡片堆叠 |
| 修改 | `apps/web/src/features/markets/pages/MarketAnalysisPage.tsx` | 调用 hook、`useMemo` 合并视图、只替换传给 `CandleChart` 的 `studies`、渲染面板（保持 CRLF） |
| 修改 | `apps/web/src/shared/i18n.tsx` | 新增 `market_zone_` 前缀的中英文案 |
| 修改 | `apps/web/src/shared/enumLabels.ts` | 新增 `ZONE_STATUS_LABELS`、`ZONE_TYPE_LABELS`、`ZONE_DIRECTION_LABELS` |
| 修改 | `apps/web/tests/enumLabels.test.ts` | 把三张新映射加入校验清单 |
| 新增 | `apps/web/tests/marketZoneModel.test.ts` | 模型、合并、倒计时、失效价、排序的单测 |
| 新增 | `apps/web/tests/browser/market-zones.e2e.mjs` | 四阶段浏览器端到端脚本，拦截区域接口返回夹具 |
| 新增 | `docs/superpowers/specs/2026-12-11-market-zones-chart-design.md` | 设计 |
| 新增 | `docs/superpowers/api/2026-12-11-market-zones-chart-api.md` | 接口与前端约定 |
| 新增 | `docs/superpowers/plans/2026-12-11-market-zones-chart.md` | 本计划 |
| 修改 | `README.md` | 第 7 节规格 / API / 计划三个清单各加一条入口 |
| 新增 | `docs/references/requirements/progress-track-b.md` | 工作流 B 进度 |

不修改 `CandleChart.tsx`、`chartStudyRender.ts`、`chartStudyState.ts`、`renderBudget.ts`：合并逻辑放在新文件，在页面层完成。

## 3. 实施步骤

### 步骤 1：接口客户端与纯函数模型

- `marketZonesApi.ts`：用 `apiFetch` 请求 `/api/v1/zones`，查询串带 `instrumentId`、`interval`、`page`、`size`；`size` 默认 200。
- `marketZoneModel.ts`：
  - `LOCAL_ZONE_TYPES`：`orderBlock`、`fvgUp`、`fvgDown`、`swingHigh`、`swingLow`、`bos`、`choch`；
  - `effectiveZoneStatus(zone, nowMs)`、`isZoneVisibleOnChart(zone, nowMs)`；
  - `zoneToStudyObject(zone, nowMs)`：价格带、`instanceId` `market-zones`、`id` `mz:` 加 `publicId`、`type` `marketZone`、方向 / 标签 / 颜色 / 状态样式、锚点与起止秒；
  - `resolveZoneSource(status, zones, nowMs)`：`backend`、`local-loading`、`local-empty`、`local-error`；
  - `mergeMarketZones(view, zones, { showZones, localPreview, nowMs })`：无可画区域或开关关闭时原样返回同一个引用；否则按设计第 5 节合并；
  - `zoneCountdown(expiresAt, nowMs)`、`splitCountdown(ms)`、`zoneInvalidationPrice(zone)`、`sortZonesForPanel(zones, nowMs)`。
- 验证：`cd apps/web && npm run build`（类型检查覆盖模型签名与导出）。

### 步骤 2：取数 hook

- `useMarketZones({ instrumentId, interval, enabled, refreshKey })`：
  - `enabled` 为假时不发请求，状态 `idle`；
  - 标的或周期变化时清空区域并立即请求；
  - `refreshKey` 变化时防抖 1.5 秒后台重取，期间保留已有区域；
  - 失败时 `status` 为 `error` 且区域为空；丢弃标的或周期已变化的过期响应；
  - 返回 `{ status, zones, total, error, reload }`。
- 验证：`cd apps/web && npm run build`（类型检查覆盖 hook 签名）。

### 步骤 3：区域面板组件

- `MarketZonePanel.tsx` 按设计第 6 节实现：头部（标题、数量、来源徽标、展开/折叠）、显示开关、本地预览开关（仅后端来源）、重试按钮（仅失败）、空态、部分区域提示、区域行。
- 行内列：类型、方向、状态、价格区间、锚点时间、倒计时、失效价；倒计时每秒更新，只在展开且存在未过期区域时启动。
- 三个 `localStorage` 键与固定 `data-testid` 按 API 文档第 4、5 节。
- `marketZones.css` 由组件 `import '../marketZones.css'`；窄屏卡片堆叠。
- 验证：`cd apps/web && npm run build && npm run lint`。

### 步骤 4：页面接线

- 在 `MarketAnalysisPage.tsx` 调用 `useMarketZones`：`enabled` 为非分时周期，`refreshKey` 取最新一根已收盘 K 线的开盘时间。
- 用 `useMemo` 调 `mergeMarketZones`，只替换传给 `CandleChart` 的那一个 `studies`；`chartStudiesView` 的其他使用处保持不变。当前时间取首次加载和每次 `refreshKey` 变化时的值。
- 在图表工具栏下方、与研究图层面板相邻的位置渲染 `MarketZonePanel`；分时周期下不渲染。
- 验证：`file apps/web/src/features/markets/pages/MarketAnalysisPage.tsx` 仍报告 CRLF；`cd apps/web && npm run build`。

### 步骤 5：单元测试

- `tests/marketZoneModel.test.ts` 覆盖：区域转对象的几何、起点、右边界、方向与标签；非法价格被丢弃；已过有效期判定与图上不可见；来源判定四种结果；合并的同一引用、本地四类移除、本地预览样式、其余对象不变、视图为 `null`；倒计时的未来 / 已过期 / 空与临界值；失效价；面板排序。
- `tests/enumLabels.test.ts` 增加三张新映射。
- 验证：`cd apps/web && node --experimental-strip-types --test tests/marketZoneModel.test.ts tests/enumLabels.test.ts`。

### 步骤 6：浏览器端到端脚本

- `tests/browser/market-zones.e2e.mjs` 只用 Node 标准库与 Chrome DevTools 协议；Chrome 取 `CHROME_BIN`，回退 `/opt/chrome-testing/chrome-linux64/chrome`；基址 `E2E_BASE`，默认 `http://127.0.0.1:5173`；账号取 `E2E_EMAIL` / `E2E_PASSWORD`。
- 通过界面登录后打开标的 K 线页，用 Fetch 域拦截区域接口，分四个阶段（每阶段重新加载页面）：
  1. 不拦截，走真实接口；
  2. 返回夹具：未过期看涨 `ORDER_BLOCK`、未过期看跌 `FVG`、`INVALIDATED`、`expiresAt` 为空的 `ACTIVE` `SWING`；
  3. 返回 HTTP 500；
  4. 返回空列表。
- 断言名称、结果与关键读数写入 `--out` 目录的 `evidence.json`，每阶段留截图；全部通过才以 0 退出。脚本只发 GET。
- 验证：`CHROME_BIN=/opt/chrome-testing/chrome-linux64/chrome node apps/web/tests/browser/market-zones.e2e.mjs --out <证据目录>`。

### 步骤 7：文档

- 写 design、api、本 plan 三份同 slug 文档；`README.md` 第 7 节三个清单各加一条；新建 `progress-track-b.md`。
- 验证：`ls -l docs/superpowers/specs/2026-12-11-market-zones-chart-design.md docs/superpowers/api/2026-12-11-market-zones-chart-api.md docs/superpowers/plans/2026-12-11-market-zones-chart.md docs/references/requirements/progress-track-b.md`；`git diff --stat -- README.md` 只有 3 行新增。

## 4. 本轮验收标准

| AC | 内容 | 验证 |
| --- | --- | --- |
| AC-1 | 有有效区域时图表以后端区域为主，本地四类对象默认隐藏，可开本地预览 | `node --experimental-strip-types --test tests/marketZoneModel.test.ts` 的合并用例；浏览器脚本第 2 阶段（行数、来源、像素差异断言） |
| AC-2 | 加载中、空、失败时图表显示不变并标明来源 | 单测的来源判定与合并用例；浏览器脚本第 1、3、4 阶段（来源徽标、空态、重试按钮） |
| AC-3 | 面板逐行显示类型、方向、状态、区间、锚点、倒计时、失效价 | 单测 `zoneCountdown`、`zoneInvalidationPrice`、`sortZonesForPanel`；浏览器脚本第 2 阶段的行内文本断言 |

## 5. 回归检查

在仓库根执行：

```
(cd apps/web && npm run build)
(cd apps/web && npm run lint)
(cd apps/web && node --experimental-strip-types --test tests/*.test.ts)
file apps/web/src/features/markets/pages/MarketAnalysisPage.tsx
```

预期：构建退出 0；lint 0 个 error 且 warning 不超过 13；单测 0 失败且用例数不少于 382 加新增数；`file` 仍报告 CRLF。

## 6. 后续轮次

- 第 2 轮：B37 后端信号箭头与悬停依据；同时补充信号查询接口（见 API 文档第 7 节），依赖本轮通过独立评审。
- 第 3 轮：A09 风控状态并发创建、A02 账户手续费率、A08 最小下单量元数据。
- 第 4 轮：F01 统一检查脚本（仓库内 `scripts/ci.sh`）、F02 测试连接池固化与全量后端测试实跑。
- 模拟盘真正支持做空与杠杆（A12）已移出本批次，另立批次，设计阶段。
