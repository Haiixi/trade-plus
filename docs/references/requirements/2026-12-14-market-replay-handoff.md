# 行情回放功能：完成记录

> 日期：2026-12-14
> 状态：**已完成（前端接入 + 单步/播放 + 截图）**
> 分支：`features/261214-market-replay`
> 说明：功能已在本地 Vite 开发环境验证；未部署到生产。

---

## 1. 功能范围

### 后端

历史图表会话已支持：

- 创建会话时传 `asOf`：只返回该时间之前已收盘的 K 线
- `historyStart`：预计算窗口起点
- `historical()`：历史会话只读，不订阅实时 WS
- 研究/指标按 `asOf` 之前的数据计算，不包含未来数据

已验证接口：

```text
POST /api/v1/chart-studies/sessions
asOf = 2026-12-13T12:00:00Z
```

### 前端

- 「行情回放」工具条：时间选择、开始/退出回放
- 单步：上一根 / 下一根（按当前周期推进 asOf）
- 播放/暂停：0.5x / 1x / 2x / 4x
- 截图：把图表容器内多个 canvas 合成为 PNG 下载
- 回放模式：
  - 使用历史会话返回的 K 线
  - 隐藏实时基础指标、zones、signals、权限条、策略仓位窗口
  - 阻止实时 WS 更新回放 K 线
  - 锁定周期切换和指标/研究编辑入口
  - 研究层状态显示「回放」而非「实时」
- 退出回放后自动重新拉取实时 K 线

### 流畅性设计

- 每次「开始回放」只创建 **一个** 历史会话，窗口覆盖游标前后约 300 根
- `◀ / ▶ / 播放` 只移动本地游标，`sliceReplayState` 按游标裁剪 K 线、点位、事件、对象
- 不再每根 K 线重建服务端会话，也不重置图表实例
- 浏览器实测 4x 播放 3 秒推进 17 根 15m K 线；期间 `/chart-studies/sessions` 请求数保持不变

## 2. 关键文件

```text
apps/web/src/features/markets/components/MarketReplayBar.tsx
apps/web/src/features/markets/marketReplay.ts
apps/web/src/features/markets/chartScreenshot.ts
apps/web/src/features/markets/useChartStudies.ts
apps/web/src/features/markets/pages/MarketAnalysisPage.tsx
apps/web/src/features/markets/components/ChartStudyLayers.tsx
apps/web/tests/marketReplay.test.ts
```

## 3. 验证

```text
node node_modules/typescript/bin/tsc -b                 # 通过
node node_modules/eslint/bin/eslint.js <changed files>  # 0 error
node --experimental-strip-types --test tests/*.test.ts  # 446 total / 445 pass / 0 fail / 1 skip
```

浏览器实测：

- ETH-USDT 15m / 1d 历史会话加载成功
- 单步：20:00 → 20:15 正常
- 播放：连续推进 asOf 正常，暂停正常
- 截图：PNG 下载成功，文件名包含 instrument / interval / asOf
- 退出回放恢复实时行情
- 回放中不显示实时 zones/signals/权限条

## 4. 截图汇总

见：

`docs/references/strategy/2026-12-14-replay-screenshot-gallery.md`

已导出四张示例：

- ETH 15m SMC
- ETH 1d SMC
- ETH 1d 超级趋势
- ETH 1d SMC + 超级趋势叠加

## 5. 已知边界

- 截图只包含 CandleChart 的 canvas，不包含页面顶栏/回放工具条
- 回放需要至少选择一个研究图层（SMC 或超级趋势等），否则无法创建历史图表会话
- 周/月 K 的回放会话取决于后端窗口预算；超长窗口需要 `historyStart` 支持
- 未部署生产；生产分支仍是 `merge/track-ab-20261212` 的部署快照
