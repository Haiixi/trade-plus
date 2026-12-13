# 行情回放功能：暂停交接记录

> 日期：2026-12-14  
> 状态：**WIP，未完成，不可部署**  
> 原因：用户暂停任务，明天继续

---

## 1. 当前环境

```text
本地仓库：E:\OpenCode\trade-pulse
当前分支：features/261214-market-replay
生产分支：merge/track-ab-20261212
生产分支最新：396f03f docs(strategy): 补充趋势+SMC全场景图索引与生产图表示例
生产实际运行：89c711e
```

生产状态：

```text
tradepulse-bootstrap.service = active
/actuator/health = UP
登录成功
Flyway 62 个迁移校验通过
```

文档和图片已提交到生产分支：

```text
396f03f docs(strategy): 补充趋势+SMC全场景图索引与生产图表示例
```

---

## 2. 本次已做的代码（未完成）

### 2.1 已修改文件

```text
M apps/web/src/features/markets/chartStudiesApi.ts
M apps/web/src/features/markets/useChartStudies.ts
M apps/web/src/features/markets/pages/MarketAnalysisPage.tsx
```

### 2.2 新增文件

```text
A apps/web/src/features/markets/marketReplay.ts
A apps/web/src/features/markets/chartScreenshot.ts
A apps/web/src/features/markets/components/MarketReplayBar.tsx
```

### 2.3 已完成内容

#### chartStudiesApi.ts

`ChartSessionRequestBody` 已支持：

```ts
asOf?: string | null;
historyStart?: string | null;
```

#### useChartStudies.ts

已支持 `asOf` 参数：

- 历史回放时创建只读历史会话；
- 不依赖实时 WS；
- 历史会话不发送 `chart.subscribe`；
- 实时模式行为不变。

#### marketReplay.ts

已加入：

- `replayIntervalMs`
- `isoToDatetimeLocal`
- `datetimeLocalToIso`
- `shiftReplayAsOf`
- `defaultReplayAsOf`
- `replayScreenshotName`
- `REPLAY_SPEEDS`

#### chartScreenshot.ts

已加入图表截图：

- 把 CandleChart 容器内所有 `canvas` 按 DOM 顺序合成为一张 PNG；
- 下载文件名包含 instrument / interval / asOf。

#### MarketReplayBar.tsx

已加入回放工具条：

- 时间选择
- 开始/退出回放
- 上一根/下一根
- 播放/暂停
- 速度
- 截图

### 2.4 未完成内容（明天继续）

`MarketAnalysisPage.tsx` 只加了 import 和部分 state，**还没有接完**：

1. `useChartStudies` 调用还没有传：
   ```ts
   asOf: replayActive ? replayAsOf : null,
   ws: replayActive ? null : ws,
   ```
2. 回放时还没有用历史会话的 `chartStudies.state.candles` 替换页面 `candles`。
3. 回放时还没有隐藏：
   - 实时基础指标（MA/EMA/MACD/KDJ/RSI）
   - 后端 zones/signals
   - 权限条 / 区域面板 / 策略仓位窗口
4. 还没有阻止实时 WS `handleCandle` 更新回放 K 线。
5. 还没有实现：
   - `startReplay`
   - `stopReplay`
   - `stepReplay`
   - `play/pause` effect
   - `screenshot` 调用
6. 还没有在页面 JSX 插入 `<MarketReplayBar />`。
7. 还没有给 CandleChart 外层加 `chartHostRef`。
8. 还没有 CSS / 单测 / `tsc -b` / 前端测试。

---

## 3. 今天验证过的历史回放 API

已验证：

```text
POST /api/v1/chart-studies/sessions
asOf = 2026-12-13T12:00:00Z
```

返回：

- 300 根截止该时间的 K 线；
- 趋势/SMC 按截止时间计算；
- 不包含 asOf 之后的 K 线。

结论：

**后端历史回放能力已具备，当前任务主要是前端集成。**

---

## 4. 明天继续的顺序

1. 在 `MarketAnalysisPage.tsx` 完成 `asOf` + `ws=null` 接入。
2. 回放模式使用 `chartStudies.state.candles` 作为图表数据。
3. 回放模式清空实时指标/zones/signals/权限条/策略仓位窗口。
4. 给 `handleCandle` 加 `replayActiveRef` 保护。
5. 完成 start/stop/step/play/screenshot。
6. 插入 `<MarketReplayBar />` 和 `chartHostRef`。
7. 跑：
   ```text
   node node_modules/typescript/bin/tsc -b
   node --experimental-strip-types --test tests/*.test.ts
   ```
8. 浏览器验证：
   - 选择 asOf 后只显示截止 K 线；
   - 单步/播放正常；
   - 截图下载成功；
   - 退出回放回到实时；
   - 回放模式不能保存计划/下单。
9. 全绿后再考虑合并到生产分支，**不要直接部署 WIP**。

---

## 5. 重要提醒

- 当前分支 `features/261214-market-replay` 上的代码是 **WIP**，未完成，不能部署。
- 生产分支和线上服务没有被这次 WIP 改动。
- 明天先从这个分支继续，不要从生产分支重新开始。
- 如果要先看 UI，需要先完成页面 JSX 接入，否则 `MarketReplayBar` 只是未使用组件。

---

## 6. 相关文档

```text
docs/references/strategy/2026-12-14-trend-smc-full-atlas.html
docs/references/strategy/2026-12-14-trend-smc-illustrated-examples.html
docs/references/strategy/2026-12-14-trend-smc-scenario-catalog.md
```

当前“全场景图索引”里的场景图片是历史回放标注示例，但部分相邻场景复用同一张图；后续可用本回放功能按 asOf 重新逐场景截图。
