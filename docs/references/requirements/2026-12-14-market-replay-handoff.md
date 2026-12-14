# 行情回放功能：完成记录

> 日期：2026-12-14
> 状态：**已完成并部署生产（前端接入 + 单步/播放 + 截图 + 对象版本历史 + 悬浮控制条）**
> 分支：`features/261214-market-replay`；生产代码 `7fc1179`
> 说明：2026-12-14 部署到 `117.72.111.152`；前端 `:5173`，后端 `:8080`。

---

## 1. 功能范围

### 后端

历史图表会话已支持：

- 创建会话时传 `asOf`：只返回该时间之前已收盘的 K 线
- `historyStart`：预计算窗口起点
- `historical()`：历史会话只读，不订阅实时 WS
- 研究/指标按 `asOf` 之前的数据计算，不包含未来数据
- **对象版本历史**：`asOf` 会话额外返回 `studies[].objectHistory`
  - 每条带 `at`（版本生效 bar 的 openTime）
  - 覆盖订单块、FVG、BOS/CHoCH、溢价/折价区、前日/周/月高低、强弱高低等
  - 含 `status=deleted` 墓碑，前端可还原“当时仍存在、后来被撤回”的结构

已验证接口：

```text
POST /api/v1/chart-studies/sessions
asOf = 2026-12-13T12:00:00Z
```

### 前端

- 回放入口放在周期工具条内：`回放 + 截止时间 + 开始/跳转`
  - 保留圆形播放图标和「回放」文字，入口始终可见
  - 截止时间显示为 `YYYY / MM / DD | HH : MM`，不显示原生下拉箭头
  - 点击时间打开自定义面板：日历选年/月/日，小时/分钟用按周期对齐的按钮组
  - 时间槽按当前周期生成：5m 只有 `00/05/10…`，15m 只有 `00/15/30/45`
  - 不再出现 `18:01` 这类无意义分钟，也没有 288 项长下拉
  - 面板点外部、按 `Esc` 或点「完成」关闭
- 点击「开始」后入口保留，按钮变为「跳转」：
  - 不隐藏、不造成布局刷新
  - 回放中仍可修改日期/时间，按新时间重新回放
  - 时间输入不跟随播放游标被覆盖
- 回放控制继续使用上一版的**悬浮**形态：
  - 右下角触发器，点击展开完整面板，关闭按钮收回
  - 面板可拖动位置；双击拖动手柄复位；位置记在本地
- 悬浮控制条：
  - 播放/暂停、上一根/下一根
  - **快退/快进 10 根**
  - 0.5x / 1x / 2x / 4x 速度菜单
  - 可拖动的进度条，直接跳到会话任意位置
  - 截图、退出回放、收起面板
- 快捷键：`Space` 播放/暂停，`←/→` 单步，`Shift+←/→` 快退/快进 10 根
- 截图：把图表容器内多个 canvas 合成为 PNG 下载
- 回放模式：
  - 使用历史会话返回的 K 线
  - 隐藏实时基础指标、zones、signals、权限条、策略仓位窗口
  - 阻止实时 WS 更新回放 K 线
  - 锁定周期切换和指标/研究编辑入口
  - 研究层状态显示「回放」而非「实时」
- 退出回放后自动重新拉取实时 K 线
- 播放时视口跟随最新一根，不再让新 K 线跑出画布
- 历史会话加载中先清空旧画布，避免看到上一段实时 K 线

### 标注准确性

原来的本地裁剪直接使用会话终点的 `objects`，但这批对象是**原地更新**的：

- 溢价/折价/均衡、前日/周/月高低、强弱高低会被后续 bar 改写几何
- 超过保留上限的结构线/订单块会在终点被撤回，回放早期就凭空消失
- BOS/CHoCH 的 geometry anchor 可能早于真正确认时间

现在回放按 `objectHistory` 还原游标当时的状态：

- 只取 `at < 游标` 的版本，最新版本生效
- `deleted` 墓碑在删除 bar 收盘后才生效
- 没有版本历史的旧后端仍按 `firstSeenAt` 过滤，作为兼容回退
- 事件按 `confirmedAt/observedAt` 过滤，不再用 `anchorTime` 判断是否已发生

### 流畅性设计

- 每次「开始回放」只创建 **一个** 历史会话，窗口覆盖游标之后约 300 根
- 会话终点取最近已收盘 K 线，避免浏览器/服务端时钟差触发 `asOf must not be in the future`
- `◀ / ▶ / 播放` 只移动本地游标，`sliceReplayState` 按游标裁剪 K 线、点位、事件、对象版本
- 不再每根 K 线重建服务端会话，也不重置图表实例
- 播放时平移可视逻辑区间保持缩放比例；价格轴恢复自动缩放
- 浏览器实测 4x 播放 3 秒推进 17 根 15m K 线；期间 `/chart-studies/sessions` 请求数保持不变

## 2. 关键文件

```text
apps/web/src/features/markets/components/MarketReplayInline.tsx
apps/web/src/features/markets/components/MarketReplayDock.tsx
apps/web/src/features/markets/marketReplayDock.ts
apps/web/src/features/markets/marketReplay.css
apps/web/src/features/markets/marketReplay.ts
apps/web/src/features/markets/chartScreenshot.ts
apps/web/src/features/markets/useChartStudies.ts
apps/web/src/features/markets/pages/MarketAnalysisPage.tsx
apps/web/src/features/markets/components/CandleChart.tsx
apps/web/src/features/markets/replayState.ts
apps/web/src/features/markets/chartStudyState.ts
apps/web/tests/marketReplay.test.ts
runtime/python/tradepulse_runtime/chart_compute.py
tradepulse-bootstrap/src/main/java/com/tradepulse/chart/service/ChartPythonClient.java
tradepulse-bootstrap/src/main/java/com/tradepulse/chart/service/ChartStudyService.java
```

## 3. 验证

```text
node node_modules/typescript/bin/tsc -b                     # 通过
node node_modules/eslint/bin/eslint.js <changed files>      # 0 error
node --experimental-strip-types --test tests/*.test.ts      # 453 total / 452 pass / 0 fail / 1 skip
mvn -q -DskipTests test-compile                             # 通过（JDK 25）
ChartPythonClientTest#compute_recordObjectHistory...        # 通过（临时 Python 3.13 worker）
```

Python 直接验证：用真实 600 根 ETH-USDT 15m K 线跑 SMC，生成 1097 条对象版本；
按 `at < 2026-12-12T02:00:00Z` 还原出的溢价/折价/均衡、强弱高低与同 asOf 的参考会话一致。

浏览器实测：

- ETH-USDT 15m / 1d 历史会话加载成功
- 单步：20:00 → 20:15 正常
- 播放：连续推进 asOf 正常，暂停正常；播放时视口跟随最新 K 线
- 快进/快退：一次 10 根，02:00 → 04:30 / 回到 02:00
- 进度条拖动到 50%：02:00 → 12/13 09:08
- 悬浮控制条默认收起为右下角触发器；点击展开，X 可收回
- 触发器上的播放/暂停无需展开面板
- 快捷键 `Space`、`←/→`、`Shift+←/→` 实测正常
- 历史会话加载时图表显示「暂无数据」，不再残留实时 K 线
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

## 5. 生产部署（2026-12-14 09:24 UTC）

- 生产分支 `origin/merge/track-ab-20261212` 快进到 `3227efa`；部署克隆
  `/root/workspace/projects/trade-pulse-deploy` 同步到同一提交。
- 后端 jar 在部署克隆用 JDK 25 / Maven 3.8.7 构建，替换主目录
  `/root/workspace/projects/trade-pulse/tradepulse-bootstrap/target/` 下的 jar。
- 前端在部署克隆 `apps/web` 用 Node 22 构建，新资源：
  `assets/index-CeCBoTgo.js` / `assets/index-0DMkn02J.css`。
- Python 只替换主目录 `runtime/python/tradepulse_runtime/chart_compute.py`（对象版本历史），
  其他运行时文件未动。
- 部署前备份：
  `/root/tradepulse-deploy-backup/20261214-market-replay/`
  （旧 jar、旧 `web-dist`、旧 `chart_compute.py`、部署前 commit `89c711e`）。
- 只重启 `tradepulse-bootstrap`、`tradepulse-web-merged`；其余 5 个服务保持 active。
- 部署后验证：
  - 7 个服务 active，`/actuator/health` 为 `UP`，后端启动后 0 error / 0 warning
  - 生产前端登录、15m 趋势+SMC 回放、4x 播放、悬浮控制条正常
  - `POST /chart-studies/sessions`（asOf 历史会话）返回 `objectHistory`：
    limit=20 时 4540 条版本；600 根回放会话 2.73MB、5089 条 SMC 版本
- 已知成本：历史会话首次创建约 8–10 秒（对象研究约 2000 根回放窗口 + SMC/SuperTrend 计算）；
  点击开始后悬浮触发器立即可用，图表显示加载态，播放阶段为本地裁剪。
- 回滚：停 `tradepulse-bootstrap` / `tradepulse-web-merged`，从上述备份恢复 jar、
  `web-dist`、`chart_compute.py`；部署克隆切回 `89c711e`；重启两个服务。

### 2026-12-14 10:15 UTC 前端入口调整

- 回放入口从独立卡片移到周期工具条：`回放 + 截止时间 + 开始`，不弹下拉层。
- 点击开始后入口隐藏，恢复上一版的悬浮触发器和控制面板（全部功能不变）。
- 仅重建前端：新资源 `assets/index-CZwv9HGc.js` / `assets/index-g-_e_uT_.css`；
  只重启 `tradepulse-web-merged`，后端和其他服务未动。
- 部署前前端备份：
  `/root/tradepulse-deploy-backup/20261214-replay-toolbar-entry/web-dist`。
- 生产验证：工具条内入口布局正常；开始后悬浮触发器出现，面板可打开/关闭，
  快进快退/速度/截图/seek 均可用。

### 2026-12-14 10:27 UTC 时间槽与回放中跳转

- 工具条入口在回放开始后**保留**，按钮由「开始」变为「跳转」；不隐藏、不造成布局刷新。
- 日期 + 时间拆分为紧凑控件：
  - 时间槽按当前周期生成：5m 只有 `18:00/18:05/18:10…`，15m 只有 `:00/:15/:30/:45`
  - 不再出现 `18:01` 这类无意义分钟
- 回放中时间输入不再被播放游标覆盖；可以改日期/时间后点「跳转」重新回放。
- 悬浮触发器和面板保持上一版行为不变。
- 新前端资源：`assets/index-C2XwrJHp.js` / `assets/index-BHYNs7Hb.css`；
  只重启 `tradepulse-web-merged`。
- 部署前前端备份：
  `/root/tradepulse-deploy-backup/20261214-replay-time-slots/web-dist`。
- 生产验证：5m 时间槽无 `18:01`、有 `18:05`；开始后入口仍在、按钮显示「跳转」，
  悬浮触发器正常出现。

### 2026-12-14 11:05 UTC 日历时间面板与去掉下拉箭头

- 工具条入口保持：`圆形播放图标 + 回放 + 截止时间 + 开始/跳转`，间距与工具条一致（8px）。
- 截止时间显示为 `YYYY / MM / DD | HH : MM`，去掉原生 select 的下拉箭头。
- 点击时间打开自定义面板：
  - 日历选择年/月/日；年/月也可直接切换
  - 小时用 8 列按钮组，分钟按当前周期生成：5m 只有 `00/05/10…`，15m 只有 `00/15/30/45`
  - 不再有 288 项长下拉，也不会出现 `18:01`
  - 面板点外部、按 `Esc` 或点「完成」关闭
- 回放开始后入口保留，按钮变为「跳转」；改时间后可再次跳转，输入不被播放游标覆盖。
- 新前端资源：`assets/index-w9tu5ZWl.js` / `assets/index-BqXcAC10.css`；
  只重启 `tradepulse-web-merged`。
- 部署前前端备份：
  `/root/tradepulse-deploy-backup/20261214-replay-calendar-picker/web-dist`。
- 生产验证：前端加载 `index-w9tu5ZWl.js`；字段无 select/下拉箭头；5m 面板
  有 24 个小时档和 12 个分钟档（`00/05…55`）；开始后入口保留、按钮显示「跳转」，
  悬浮触发器正常出现。

## 6. 已知边界

- 截图只包含 CandleChart 的 canvas，不包含页面顶栏/回放工具条
- 回放需要至少选择一个研究图层（SMC 或超级趋势等），否则无法创建历史图表会话
- 周/月 K 的回放会话取决于后端窗口预算；超长窗口需要 `historyStart` 支持
- 对象版本历史只覆盖会话创建时计算的窗口；极端久远且仍存活的对象可能因窗口起点而缺失
- 历史会话首次创建约 8–10 秒，主要成本是对象研究约 2000 根回放窗口的 SMC/SuperTrend 计算；
  后续单步/播放不再请求服务端
- 生产已部署 `3227efa`；部署克隆保持 `merge/track-ab-20261212` 分支
