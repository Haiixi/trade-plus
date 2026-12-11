Prompt status: READY

# 实施提示词

你是任务 `2026-12-11-001-track-b-round1` 第 `1` 轮的实施者。

### 目标

在行情 K 线图上实现「优先读取后端区域」和「区域面板」，对应需求 B10、B36、B38。本轮只做前端，不改 Java 和 Python。完成后：

- 区域接口对当前标的与周期返回有效区域时，图表把这些区域画成价格带，本地研究层里与区域同类的四类对象默认隐藏，可以打开「本地预览」叠加查看；
- 接口加载中、返回空或失败时，图表显示与改动前完全一致，面板标明数据来源；
- 面板逐条显示区域的类型、方向、状态、价格区间、锚点时间、有效期倒计时与失效价；
- 仓库里有与实现一致的 design、api、plan 三份文档和工作流 B 的进度文件。

### 已核验背景与当前状态

仓库是一个单仓多模块项目：Java 后端 `tradepulse-bootstrap`、Python Runtime `runtime/python`、前端 `apps/web`（Vite 6、React 19、TypeScript、lightweight-charts 5）。本轮只涉及前端与文档。

**后端区域接口（已存在，本轮不改）**

- `GET /api/v1/zones`：查询参数 `instrumentId`、`interval`、`status`（单值）、`direction`、`zoneType`、`page`（默认 0）、`size`（默认 100，后端夹在 1 到 200），按确认时间倒序。响应 `{ items, page, size, total }`。
- `items` 里每个区域的字段全部是字符串：`publicId`、`instrumentId`、`interval`、`zoneType`、`direction`、`top`、`bottom`、`anchorTime`、`confirmedAt`、`status`、`source`、`strength`、`meta`（对象）、`anchorIndex` 与 `confirmIndex`（数字或 null）、`expiresAt`、`invalidatedAt`、`createdAt`、`updatedAt`。
- `zoneType` 取 `ORDER_BLOCK`、`FVG`、`SWING`、`STRUCTURE`；`direction` 取 `BULL`、`BEAR`；`status` 取 `PROVISIONAL`、`ACTIVE`、`MITIGATED`、`INVALIDATED`、`EXPIRED`。
- `expiresAt` 在月线与年线上是 null。
- 区域只在该标的与周期有活跃策略订阅时才会由后端写入。本机数据库当前没有任何区域，所以「后端有区域」只能靠浏览器脚本拦截接口返回夹具来验证。
- 需要登录；未认证返回 401。

**前端现状（已核对）**

- `apps/web/src/features/markets/chartStudyRender.ts` 的 `buildChartStudiesView(state, toggles, preview?, styleOverrides?)` 产出 `ChartStudiesView`，其中有 `objects: ChartStudyObjectView[]`、`markers`、`series`、`fills`、`eventsByTime`、`candleColors`、`candleColorsSig`、`preview`。`ChartStudyObjectView` 的字段定义在该文件第 279 到 321 行：`instanceId`、`id`、`type`、`direction`、`label`、`status`、`color`、`opacity`、`lineStyle`、`lineWidth`、`labelSize`、`price`、`anchorSec`、`startSec`、`endSec`、`display`，以及可选的 `preview`、`hideLabel` 等。
- `apps/web/src/features/markets/pages/MarketAnalysisPage.tsx` 在第 1017 行附近用 `buildChartStudiesView` 得到 `chartStudiesView`，在第 1772 行以 `studies={chartStudiesView ?? undefined}` 传给 `CandleChart`；`ChartStudyLayers` 在第 1641 行附近渲染。分时周期下 `isTrend` 为真，此时没有 K 线周期。
- `CandleChart` 用单个 primitive 绘制全部对象，已有绘制能力，本轮不需要改它。
- 本地研究层的对象类别定义在 `apps/web/src/features/markets/chartStudyState.ts` 的 `OBJECT_GROUPS`（第 520 到 530 行）。与后端区域同类的四类对象是：`orderBlock`；`fvgUp` 与 `fvgDown`；`swingHigh` 与 `swingLow`；`bos` 与 `choch`。
- 图表配色在 `apps/web/src/features/markets/chartTheme.ts`：涨 `#2e7d5b`，跌 `#b42318`。
- 文案走 `apps/web/src/shared/i18n.tsx` 的 `DICT`（每条 `{ zh, en }`），`useI18n()` 在没有 Provider 时可安全使用。枚举类文案走 `apps/web/src/shared/enumLabels.ts`，已有 `enumLabel` 与 `formatLocaleDateTime(iso, lang)`；`apps/web/tests/enumLabels.test.ts` 用一个映射清单校验每条都有中英文，新增映射要加进去。
- HTTP 请求用 `apps/web/src/shared/http/client.ts` 的 `apiFetch`；`apps/web/src/features/markets/api.ts` 是现成的调用范例。
- 前端单元测试用 `node:test` 加 `node:assert/strict`，直接 import `.ts` 源文件，范例见 `apps/web/tests/chartStudyObjects.test.ts`。没有组件级测试框架。
- 浏览器端到端脚本范例：`apps/web/tests/browser/chart-studies.e2e.mjs`（只用 Node 标准库和 Chrome DevTools 协议，通过界面登录后访问 `/markets/crypto/<encodeURIComponent(instrumentId)>`）。

**环境（已核对）**

- 本机用 systemd 直接从本工作区运行整套服务：前端开发服务器在 `http://127.0.0.1:5173`，后端在 `http://127.0.0.1:8080`。前端改动会被开发服务器即时加载。不要重启任何服务。
- 登录用的种子账号是 `guojiawei@tradepulse.local`，密码 `123456`（README 第 6 节）。`BINANCE:SWAP:BTC-USDT` 的 15 分钟 K 线在本机数据库里存在，可以用来打开图表。
- 本机 PATH 上没有 Chrome。可用的是 Chrome for Testing：`/opt/chrome-testing/chrome-linux64/chrome`（已实测可无头运行）。
- 改动前的基线：`npm run lint` 是 0 个 error、13 个 warning；`npm run build` 通过；`node --experimental-strip-types --test tests/*.test.ts` 是 382 项，381 通过、1 跳过、0 失败。

### 规划来源

- 来源：PIR 自行规划，没有提供 ACP 方案。
- 本批次的 `plan.md`（相对批次目录）是完整方案与验收标准的来源；`state.yaml` 的 `acceptance_criteria` 列出了批次的全部必达标准。

### 工作区与基线

- 根目录：你当前会话目录（`.`），即 `/root/workspace/projects/trade-pulse`
- 批次：`pir/2026-12-11-001-track-b-round1/`（相对于该根目录）
- 原始基线版本或等效源文件基线：`5eef0b7284258f4f2e90dd054814785f577da555`
- 预期当前版本和源文件修改：分支 `features/261211-track-b-platform`，HEAD 等于基线，已跟踪文件没有改动
- 初始未提交文件及归属：未跟踪目录 `.zcode/`、`gui-test-screenshots/`、`gui-test-screenshots-r2/`、`gui-test-screenshots-r11/` 属于用户与既往会话，不是本任务的产物，不要动，也不要清理。本批次目录下的 `state.yaml`、`plan.md`、`implementation-prompt.md` 是规划者生成的 PIR 文档。

编辑前先读取适用的项目规则和本地批次的 `state.yaml`。核对任务 ID、相对批次、`iteration` 和 `artifacts.implementation_prompt`，按该指针读取已落盘的提示词，确认与收到的内容一致且首行是 `Prompt status: READY`。收到旧轮、错误批次或已替换的提示词时只说明当前派工。批次已送审（`READY_FOR_REVIEW`）、正在评审或已经批准（`REVIEWING`）时，返回已有报告或状态。以上情况均保留源文件、报告和状态。

适用的项目规则：`.cursor/rules/superpowers-docs.mdc`（alwaysApply，含文档三件套约定与前端同仓规则）、`docs/superpowers/README.md`、`docs/references/requirements/2026-12-11-parallel-workstreams.md` 第 4 节的零冲突规则。

新派工须为 `READY_FOR_IMPLEMENTATION / PLANNED`。同轮 `IMPLEMENTING / IMPLEMENTING` 按 `next_action` 和已保存的检查点接续。`BLOCKED` 时仅在当前有效派工明确由 B 恢复且已核实解除条件后继续；`NOT_READY` 交由 A 补全派工。动手前核对基线及源文件，保留已有修改。开工核验失败就停止。保留当前 phase、迭代和报告指针，仅将 status 设为 BLOCKED，填写 blocker 和 next_action。尚未开工的轮次不创建实施报告。

### 允许和排除路径

第 1 轮在批次允许路径的基础上进一步收窄。

- 允许：
  - `apps/web/src/features/markets/`（新增文件；修改 `pages/MarketAnalysisPage.tsx`）
  - `apps/web/src/shared/i18n.tsx`、`apps/web/src/shared/enumLabels.ts`
  - `apps/web/tests/`（新增单测与浏览器脚本，修改 `enumLabels.test.ts`）
  - `docs/superpowers/specs/2026-12-11-market-zones-chart-design.md`、`docs/superpowers/api/2026-12-11-market-zones-chart-api.md`、`docs/superpowers/plans/2026-12-11-market-zones-chart.md`（新建）
  - `README.md`（只在第 7 节的规格、API、计划三个清单各加一条入口）
  - `docs/references/requirements/progress-track-b.md`（新建）
  - `pir/2026-12-11-001-track-b-round1/`（实施报告与证据）
- 排除：
  - 其余全部，包括 `tradepulse-bootstrap/`、`runtime/python/`、`deploy/`、`ui/`、`scripts/`
  - `apps/web/src/features/markets/components/CandleChart.tsx`、`chartStudyRender.ts`、`chartStudyState.ts`、`renderBudget.ts`（本轮不改，只读取和复用）
  - A 线独占的 `runtime/python/tradepulse_runtime/` 下 `analysis`、`strategy_runner`、`backtest`、`chart_scripts`、`transpile` 等一律不碰
  - `docs/references/requirements/2026-12-11-master-unfinished-requirements.md`、`docs/references/requirements/2026-12-11-parallel-workstreams.md`

### 约束与假设

- 本轮是纯前端改动。不重启任何服务，不向数据库写入数据（浏览器脚本登录会产生一条正常的会话记录，这是例外）。
- 每批写入源码前后执行 `git status --short --untracked-files=no`。开始前它必须为空；实施期间如果出现不是你造成的已跟踪文件改动，立即停止并在报告里说明。
- `MarketAnalysisPage.tsx` 是 CRLF 行尾，编辑后必须保持 CRLF。`chartStudyRender.ts` 本轮不改。
- 不要修改 `CandleChart.tsx`、`chartStudyRender.ts`、`chartStudyState.ts`、`renderBudget.ts`。合并逻辑放在新文件里，在页面层完成。
- 文案必须同时提供中文和英文；不要在组件里写只有一种语言的硬编码文案。
- 不提交、不推送、不做会改变工作区文件的 git 操作。
- 设计取舍（来自方案，不要自行更改；有异议写进报告）：
  - 后端有有效区域时后端区域为主；本地四类对象默认隐藏，打开「本地预览」后以预览样式叠加。其余本地对象（序列线、事件标记、等高等低、溢价折价、前日周月高低）不受影响。
  - 「有效区域」指状态为 `ACTIVE`、`MITIGATED`、`PROVISIONAL`，且 `expiresAt` 为空或晚于当前时间。状态仍是这三种但已过有效期的区域按过期处理：图上不画，面板里显示为已过期。`INVALIDATED` 与 `EXPIRED` 不画。
  - 接口加载中、返回空、返回的全是无效区域或失败时，传给图表的视图必须与改动前是同一个对象引用，不做任何改写。
  - 失效价显示区域沿：看涨取 `bottom`，看跌取 `top`。真实的收盘失效价还要减缓冲，但缓冲没有落库。面板用一句说明交代这一点，不要把区域沿说成精确失效价。
  - `expiresAt` 为空显示「无有效期」。
  - 区域面板是图表旁的折叠面板，不做可拖动的浮窗。

### 所需修改

1. **新增 `apps/web/src/features/markets/marketZonesApi.ts`**
   - 导出类型 `MarketZone`（字段同上面列出的接口响应）与 `MarketZoneList`。
   - 导出 `fetchMarketZones({ instrumentId, interval, page = 0, size = 200 })`，用 `apiFetch` 请求 `/api/v1/zones`。

2. **新增 `apps/web/src/features/markets/marketZoneModel.ts`**（纯函数，不依赖 React）
   - `LOCAL_ZONE_TYPES`：`orderBlock`、`fvgUp`、`fvgDown`、`swingHigh`、`swingLow`、`bos`、`choch`。
   - `effectiveZoneStatus(zone, nowMs)`、`isZoneVisibleOnChart(zone, nowMs)`。
   - `zoneToStudyObject(zone, nowMs)`：把区域转成 `ChartStudyObjectView`。要求：
     - 价格带 `{ top, bottom }`；价格不是有限正数或 `top` 不大于 `bottom` 时返回 null。
     - `instanceId` 为 `market-zones`，`id` 为 `mz:` 加 `publicId`，`type` 为 `marketZone`。
     - `direction`：`BULL` 为 `bullish`，`BEAR` 为 `bearish`。
     - `label`：`ORDER_BLOCK` 是 `OB`，`FVG` 是 `FVG`，`SWING` 是 `SWING`，`STRUCTURE` 是 `STRUCT`。
     - `color` 用图表配色的涨跌色；`opacity`、`lineStyle` 随状态变化，`ACTIVE` 最醒目，其余更淡。
     - `anchorSec` 取 `anchorTime` 的秒；`startSec` 取 `confirmedAt` 的秒，但只在它晚于锚点时设置，否则为 null；`endSec` 取 `invalidatedAt` 的秒，没有则为 null。
     - `MITIGATED` 与 `PROVISIONAL` 设 `hideLabel: true`。
   - `resolveZoneSource(status, zones, nowMs)`：返回 `backend`、`local-loading`、`local-empty` 或 `local-error`。`ready` 且至少有一条图上可见的区域才是 `backend`。
   - `mergeMarketZones(view, zones, { showZones, localPreview, nowMs })`：
     - `showZones` 为假，或没有图上可见的区域时，原样返回 `view`（同一个引用）。
     - 否则：本地对象里类型属于 `LOCAL_ZONE_TYPES` 的，在 `localPreview` 为假时丢弃，为真时改为预览样式（`preview: true`、`hideLabel: true`、透明度减半、`lineStyle` 为 `dotted`）；其余本地对象保持不变；后端区域对象排在前面。排序沿用现有约定：价格带在前、水平线在后，同类按锚点时间升序。
     - `view` 为 null（没有挂任何研究层）时，返回一个只含区域对象的合法视图：`series`、`fills`、`markers` 为空数组，`eventsByTime`、`candleColors` 为空 Map，`candleColorsSig` 为空字符串，`preview` 为 null。
   - `zoneCountdown(expiresAt, nowMs)`：返回 `{ kind: 'none', ms: 0 }`、`{ kind: 'active', ms }` 或 `{ kind: 'expired', ms }`。
   - `splitCountdown(ms)`：返回 `{ days, hours, minutes, seconds }`。
   - `zoneInvalidationPrice(zone)`：看涨返回 `bottom` 的数值，看跌返回 `top` 的数值，无法解析返回 null。
   - `sortZonesForPanel(zones, nowMs)`：按状态顺序 `ACTIVE`、`MITIGATED`、`PROVISIONAL`、`INVALIDATED`、`EXPIRED` 排，同状态内按锚点时间倒序。

3. **新增 `apps/web/src/features/markets/useMarketZones.ts`**
   - 入参 `{ instrumentId, interval, enabled, refreshKey }`，返回 `{ status, zones, total, error, reload }`，`status` 取 `idle`、`loading`、`ready`、`error`。
   - `enabled` 为假时不发请求，状态为 `idle`。
   - 标的或周期变化时清空区域并重新请求；`refreshKey` 变化时防抖 1.5 秒后在后台重新请求，期间保留已有区域。
   - 请求失败时状态为 `error` 且区域为空。丢弃已经过期的响应（标的或周期已变）。

4. **新增 `apps/web/src/features/markets/components/MarketZonePanel.tsx` 与 `apps/web/src/features/markets/marketZones.css`**
   - 参照现有做法，由组件 `import '../marketZones.css'`。
   - 头部始终可见：标题「区域」、数量、数据来源徽标、展开与折叠按钮。
   - 展开后：显示开关、本地预览开关（仅来源为后端时出现）、重试按钮（仅失败时出现）、区域列表。返回总数超过已取条数时提示「仅显示最近若干条，共多少条」。
   - 每行显示类型、方向、状态、价格区间、锚点时间、有效期倒计时、失效价。
   - 倒计时每秒更新；只在展开且存在未过期区域时启动定时器。
   - 开关与展开状态记在 `localStorage`：`tradepulse.marketZones.show`（默认开）、`tradepulse.marketZones.localPreview`（默认关）、`tradepulse.marketZones.expanded`（默认关）。
   - 窄屏下每行以卡片形式堆叠，不能横向溢出。
   - 固定的 `data-testid`：面板 `market-zone-panel`，展开按钮 `market-zone-toggle`，来源徽标 `market-zone-source`，显示开关 `market-zone-show`，本地预览开关 `market-zone-local-preview`，重试按钮 `market-zone-retry`，空态 `market-zone-empty`，行 `market-zone-row`（带 `data-zone-id`），行内的 `market-zone-type`、`market-zone-direction`、`market-zone-status`、`market-zone-range`、`market-zone-anchor`、`market-zone-countdown`、`market-zone-invalidation`。

5. **修改 `apps/web/src/features/markets/pages/MarketAnalysisPage.tsx`**（CRLF）
   - 调用 `useMarketZones`：`enabled` 为非分时周期，`refreshKey` 取最新一根已收盘 K 线的开盘时间。
   - 用 `useMemo` 调 `mergeMarketZones`，把结果传给 `CandleChart` 的 `studies`。当前时间取首次加载和每次 `refreshKey` 变化时的值。
   - 只替换传给 `CandleChart` 的那一个视图。`chartStudiesView` 的其他使用处保持不变，动手前先搜索它的全部用法。
   - 在图表工具栏下方、与研究图层面板相邻的位置渲染 `MarketZonePanel`；分时周期下不渲染。

6. **文案**
   - `apps/web/src/shared/i18n.tsx` 的 `DICT` 新增 `market_zone_` 前缀的条目（中英都要），覆盖：标题、来源的四种状态、显示开关、本地预览、重试、各列名、无有效期、已过期、失效价说明、仅显示部分区域的提示、后端没有区域时「显示的是本地研究层计算结果，与后端区域不是同一算法」的提示、后端不可用已回退的提示、倒计时的时间单位。
   - `apps/web/src/shared/enumLabels.ts` 新增 `ZONE_STATUS_LABELS`、`ZONE_TYPE_LABELS`、`ZONE_DIRECTION_LABELS`，并把它们加进 `apps/web/tests/enumLabels.test.ts` 的映射清单。中文参考：待确认、有效、已回踩、已失效、已过期；订单块、缺口、摆动点、结构；看涨、看跌。

7. **新增 `apps/web/tests/marketZoneModel.test.ts`**
   - 风格同 `apps/web/tests/chartStudyObjects.test.ts`。
   - 至少覆盖：区域转对象的几何、起点、右边界、方向与标签；非法价格被丢弃；已过有效期的区域被判定为过期且图上不可见；来源判定的四种结果；合并函数在关闭显示、没有有效区域时返回同一个引用；有有效区域时本地四类对象被移除；打开本地预览时它们变为预览样式；不属于四类的本地对象保持不变；视图为 null 时得到只含区域的合法视图；倒计时的未来、已过期、空三种情况与临界值；失效价；面板排序。

8. **新增 `apps/web/tests/browser/market-zones.e2e.mjs`**
   - 只用 Node 标准库和 Chrome DevTools 协议，可以借鉴 `chart-studies.e2e.mjs` 里连接浏览器与登录的写法。
   - Chrome 路径依次取环境变量 `CHROME_BIN`、`/opt/chrome-testing/chrome-linux64/chrome`；都没有时给出明确错误并退出非零。
   - 基址取环境变量 `E2E_BASE`，默认 `http://127.0.0.1:5173`；账号取 `E2E_EMAIL` 与 `E2E_PASSWORD`，默认是种子账号；标的取 `E2E_INSTRUMENT`，默认 `BINANCE:SWAP:BTC-USDT`；周期默认 15 分钟。
   - 用临时用户目录启动无头 Chrome，结束后关闭自己启动的进程并清理临时目录。
   - 通过界面登录，打开标的的 K 线页。用 DevTools 协议的 Fetch 域拦截区域接口，分四个阶段，每个阶段都重新加载页面：
     1. 不拦截，走真实接口。断言面板存在，行数与页面实际收到的响应里 `items` 的条数一致，来源徽标与响应相符。
     2. 返回夹具：一条未过期的看涨 `ORDER_BLOCK`（`expiresAt` 在未来）、一条未过期的看跌 `FVG`、一条 `INVALIDATED`、一条 `expiresAt` 为空的 `ACTIVE` `SWING`。断言：来源徽标为后端；行数为 4；看涨订单块的失效价等于它的 `bottom`，看跌缺口的失效价等于它的 `top`；订单块一行显示剩余时间而不是「无有效期」；摆动点一行显示「无有效期」；本地预览开关出现；把「显示后端区域」关掉再打开，图表画布在两种状态下的像素存在差异（差异像素数写入证据）。
     3. 返回 HTTP 500。断言来源徽标为后端不可用、重试按钮出现、K 线画布仍然有内容。
     4. 返回空列表。断言来源徽标为后端无区域、空态出现。
   - 把每个断言的名称、是否通过和关键读数写进 `--out` 指定目录下的 `evidence.json`，每个阶段留一张截图。只有全部断言通过才以 0 退出。
   - 脚本只发 GET 请求，不向后端写入业务数据。

9. **文档**
   - `docs/superpowers/specs/2026-12-11-market-zones-chart-design.md`：目标、用户可见行为、数据来源与回退规则、与本地研究层的关系、面板内容、已知限制（缓冲未落库所以失效价是区域沿、月线年线无有效期、只取最新 200 条、区域按标的全局可见、本地与后端不是同一算法）。
   - `docs/superpowers/api/2026-12-11-market-zones-chart-api.md`：前端消费的区域接口（参数与响应示例）、刷新时机、本地存储键、`data-testid` 清单。留一个小节标题「信号查询接口」，写明第 2 轮补充。
   - `docs/superpowers/plans/2026-12-11-market-zones-chart.md`：中文，列出步骤与验证命令，指向本 PIR 批次。
   - `README.md` 第 7 节的规格、API、计划三个清单各加一条入口。
   - `docs/references/requirements/progress-track-b.md`：新建。顶部写明批次路径与日期；用表格列出第一轮各项（B10、B36、B38、B37、A02、A08、A09、A12、F01、F02）的状态与所属轮次，本轮三项写「已实施，待独立评审」，其余写「未开始」。不要修改需求总文档和并行工作流文档。

### 本轮必达结果

交付优先级 P0，覆盖原方案步骤 1 与文档部分。本轮退出条件：下表每一项都有 PASS 证据。

| 对应的批次 AC | 必达结果 | 验证入口、输入与步骤 | 预期结果 |
|---|---|---|---|
| AC-1 | 有有效区域时图表以后端区域为主，本地四类对象默认隐藏，可开本地预览 | 在 `apps/web` 下运行 `node --experimental-strip-types --test tests/marketZoneModel.test.ts`；再运行 `CHROME_BIN=/opt/chrome-testing/chrome-linux64/chrome node tests/browser/market-zones.e2e.mjs --out <证据目录>` 的第 2 阶段 | 单测全过；脚本退出 0，`evidence.json` 里行数、来源、像素差异各断言通过 |
| AC-2 | 加载中、空、失败时图表显示不变并标明来源 | 同上的单测来源判定与合并用例；浏览器脚本第 1、3、4 阶段 | 单测全过；三个阶段的来源徽标、空态、重试按钮断言通过 |
| AC-3 | 面板逐行显示类型、方向、状态、区间、锚点、倒计时、失效价 | 单测 `zoneCountdown`、`zoneInvalidationPrice`、`sortZonesForPanel`；浏览器脚本第 2 阶段的行内文本断言 | 单测全过；失效价与倒计时文本断言通过 |
| AC-12 | 进度文件存在，需求总文档未被改动 | `ls docs/references/requirements/progress-track-b.md`；`git diff --stat -- docs/references/requirements/2026-12-11-master-unfinished-requirements.md docs/references/requirements/2026-12-11-parallel-workstreams.md` | 文件存在且状态表与实际一致；后一条命令输出为空 |
| 文档 | design、api、plan 同 slug 存在，README 有入口，内容与实现一致 | 三份文件各自存在；`git diff README.md` 只有三条新增入口；逐项核对 api 文档里的参数、存储键与 `data-testid` 和代码一致 | 全部满足 |
| 回归 | 既有检查不退化 | `npm run build`；`npm run lint`；`node --experimental-strip-types --test tests/*.test.ts`；`file apps/web/src/features/markets/pages/MarketAnalysisPage.tsx` | 构建退出 0；lint 0 个 error 且 warning 不超过 13；单测 0 失败且用例数不少于 382 加新增数；`file` 仍报告 CRLF |

后续批次必达项及其交付优先级（分阶段时填写）。B 只实施上表的本轮必达项，P2 候选留待用户选择。

- P0，第 2 轮：AC-4（后端信号箭头与悬停依据）、AC-5（信号查询接口）。
- P1，第 3 轮：AC-6（风控状态并发创建）、AC-8（账户手续费率）、AC-9（最小下单量元数据）。
- P1，第 4 轮：AC-10（测试连接池固化与全量实跑）、AC-11（统一检查脚本，仓库内 `scripts/ci.sh`）。
- 不在本批次：模拟盘真正支持做空和杠杆（取代原 A12 的限制显式化，即原 AC-7）已于 2026-12-11 按用户决定移出，另立批次。

### 实施与送审

收到本提示词的会话承担代理 B。委派子智能体实施时，主会话对其结果的执行验收属于 B 的自验。送审后本次实施结束，`next_action` 指向独立的 A，由 A 写评审报告并决定后续派工。

只有通过上述全部开工核验后，B 才设置 `IMPLEMENTING / IMPLEMENTING`。逐项验证本轮必达结果，在同一轮修复并重跑受影响项。`PARTIAL`、有修改的 `BLOCKED` 检查点及交接时，在本轮报告记录未提交文件的相对路径、SHA-256 或 DELETED、归属及验证证据，刷新 workspace.current_revision 和 workspace.current_dirty_files。仅余外部阻塞时使用 IMPLEMENTING / BLOCKED，写明实测原因和恢复步骤。全部必达项有 PASS 证据才写 COMPLETED，设置 READY_FOR_REVIEW / IMPLEMENTING 并送审。送审后由 A 或另一位独立评审者核验。只更新本轮 `phase`、`status`、`next_action`、`blocker`、`workspace.current_*` 和报告指针；`history`、`iteration` 与评审结论由 A 写入。

### 报告要求

首轮报告按下方骨架保存为批次根目录的 `implementation-report.md`，更新 state.yaml。保留可复核的最小证据，写入报告及 evidence/ 前遮盖凭据和个人敏感信息。

```markdown
# 实施报告

## 状态
COMPLETED | PARTIAL | BLOCKED

## 摘要

## 工作区与基线
- 任务 ID 和相对批次路径：
- 本地任务根目录：
- 提示词基线版本：
- 当前版本：
- 已有未提交文件：
- 本任务负责的修改文件：
- 生成的 PIR 文档：

## 修改文件
| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `<path>` | | |

## 关键决策
-

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| | | | PASS / FAIL / SKIPPED / ENV_BLOCKED | |

补充受影响项的复验结果和外部阻塞的恢复条件。可选检查单独标明，说明其与本轮验收标准的关系。报告与附件中的证据均应脱敏。

## 阶段进度
记录本轮交付优先级（如适用）、涉及的步骤、首次实测通过的结果及证据、同级待办与恢复条件。同轮包含修复和原目标增量时分别统计。能从工作记录区分修复用时的，附实际耗时和依据，供评审汇总。

## 相对于提示词的偏离
- 无，或逐项描述偏离及其原因。

## 未解决问题与风险
-

## 建议评审重点
-
```
