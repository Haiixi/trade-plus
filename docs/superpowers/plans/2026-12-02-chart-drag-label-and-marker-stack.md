# 图表问题归档：拖拽后标签下移 + 加载慢与标记堆叠（2026-12-02）

用户反馈两条体验问题，截图见 `docs/261202-ref/`：

1. `pmh-label-lowered-01.png` / `pmh-label-lowered-02.png`：拖拽后，画面显示不全时，PMH
   等前日/周/月高低点的标签被往下挪，脱离自己的价格线（红框标注处）。
2. `marker-stack-and-load-01.png`：加载偏慢，随后同一根 K 线上出现一列竖直堆叠的信号标记
   （开空 / 出 / 平多 ×6 / 开空），`docs/261202-perf/261202-perf.docx` 里的语音记录也提到
   「往左拉了拉又出现了一个……还标记了多个前日、周、月高低点」。

## BUG-01 拖拽/平移后对象标签下移、与价格线脱离

### 现象

- 竖直拖拽（或把价格线拖到画布上方）后，PMH 的蓝色水平线已经出画布，但「PMH」文字仍留在
  图内：被固定在一个与线无关的 y 上，看起来像整条线的位置被「下调」了。
- 同样的下移会发生在所有走对象标签绘制的元素上：PDH/PWH/PMH/PDL/PWL/PML、Strong/Weak
  High/Low、Equilibrium/溢价/折价、HH/HL/LH/LL、BOS/CHoCH、EQH/EQL 的标签。

### 根因

`apps/web/src/features/markets/chartStudyRender.ts` 的 `resolveObjectLabelPlacement()`：

```ts
const hitsTopSafe = ... y < topSafeY ...;
if (hitsTopSafe) {
  textBaseline = 'top';
  y = Math.max(topSafeY, input.lineY + 4); // topSafeY = 46（避开 OHLC 栏/右上按钮）
}
```

只要标签落在画布顶部 46px 的「安全区」内，就被强制挪到 `y = max(46, lineY + 4)`：

- 线在 y=20 时标签跳到 46（下移 20+ px），肉眼可见与线脱开；
- 线在 y<0（已出画布）时标签仍被钉在 46，形成「空中浮动的标签」。

截图 1 里 PMH 文字在画布 y≈46、而该 x 范围整行没有任何蓝色线像素，即为此路径。

### 影响面

所有经 `makeObjectPrimitive → drawLabel → resolveObjectLabelPlacement` 的 SMC/研究对象标签
共用同一逻辑，所以是「一处逻辑、全图复现」。副图不使用对象图元，不受影响。

### 修复方案

- 标签永远贴着线画：线进入顶部安全区时，把标签翻到线的下方 `lineY + 3`（baseline=top），
  不再跳到固定 y；
- 线已经出画布（y < 0 或 y > 画布高度）时整条标签不画（线本身也被裁掉，不应留下无主标签）；
- 水平方向原有的「不越过价格轴」规则保留。

### 验收

- 单测：`lineY=20` 时 `|y - lineY| <= fontPx`；`lineY=-30` 时返回的 y 也在画布外（不产生悬浮标签）。
- E2E：把价格线拖到顶部后截图，PMH 标签要么贴线、要么随线一起消失，不存在与线分离的文字。

## BUG-02 加载慢 + 同一根 K 线信号标记竖直堆叠

### 现象

1D 图上同一 x（同一根 bar）纵向排开 8 个标记：开空、出、平多 ×6、开空。轻量图表库
（lightweight-charts v5）对**同一 time** 的多个 marker 会依次上移避免重叠，于是形成一列。

### 现状与根因

- 库行为（`SeriesMarkersPaneView` / `SeriesMarkersPrimitive._recalculateMarkers`）：marker 的
  time 会被 `timeToIndex(time, findNearest=true)` + `dataByIndex(NearestLeft/Right)` 吸附到
  最近的一根 K 线；**时间早于首根或晚于末根的标记会被压到首/末根**，同一 time 的标记再竖直堆叠。
- 页面 K 线与会话数据是两条加载通道：历史页/会话窗口比页面 K 线更长时（翻页、分批加载），
  多出来的事件找不到对应 bar，全部吸附到首根 → 就是截图里那「一列」。
- 本地实测（BTC-USDT 1D，499 根，超级趋势特殊形态策略）：快照 40 个事件，单 bar 最多 2 个；
  正常数据不会产生 6 个平多，说明截图会话里存在越界/重复事件，渲染层必须先兜住。
- 「加载慢」实测：同一会话创建端到端 585ms（499 根 1D + 策略），不是主因；本次修掉的是
  加载过程中/加载后仍然可见的堆叠。

### 修复方案（渲染层兜底，保证任何数据都不会堆叠）

1. `filterMarkersToBars()`：只把「时间能对上某根已加载 K 线」的标记交给库；对应 K 线补齐后
   （按首/末根与数量变化触发的版本号）自动重新上图，不再吸附到首根。
2. `toMarkers()` 内按 `(time, kind, position, shape, color, text)` 去重：同一实例重复投递的
   同一信号只画一次。
3. `dedupeMarkersByIdentity()` 做视图级兜底：同源图层被重复挂载（s0 + m0）时，同 bar 同侧、
   同 kind/文案/样式的标记也只保留一条。

### 遗留（需服务端数据确认）

如果线上仍能从事件计数（图层面板的「开仓/平仓」计数）看出重复，应继续查会话实例是否重复、
历史页事件 id 是否稳定；本次不盲改服务端会话状态机。

## BUG-03 首屏视口被推到「未来空白区」/ 停在旧窗口（K 线显示不全）

### 现象

打开 1D 图时（「右侧留白」默认打开，`fixRightEdge=false`），时间轴被推到最后一根 K 线右侧
一百多根的位置：整个画面只剩最左边一根 K 线，右边一大片空白；或者首屏 fit 发生在只到了
300 根的阶段，后续补齐到 499 根后视口不再跟随尾部，最新一段行情被挤到画外。用户看到的
「K 线不全」「图右边一大块空」即此。

### 实测（Chrome CDP，BTC-USDT 1D，499 根）

- 修复前：首屏 `getVisibleLogicalRange()` = `{from: 497, to: 669.68}`（最后一根才 498），
  即视口右界越过数据末端 171 根；关掉「右侧留白」立刻回到 `{from: 325, to: 498}`。
- 根因有两层：
  1. `fixRightEdge=false` 时首帧 `setVisibleLogicalRange` 之后，视口会被后续的
     `applyOptions`/重排推入未来空白区；
  2. K 线分批到达（先 300 根、后补齐）时，追加分支一律沿用旧视口，首屏 fit 停在 300 根
     窗口，最新行情不在画内。
- 修复后：`{from: 339, to: 514}`（最后 160 根 + 16 根右侧余量）稳定不变。

### 修复方案

- `fitBoth()` 后下一帧与 300ms 各复核一次：用**当前**根数重算初始区间，发现视口右界越过
  `last + rightOffset + 2` 就落回初始区间；
- 追加 K 线的分支增加「是否仍贴在尾部」判断：上一轮视口右界仍在最后一根附近（±2 根）时
  继续跟随尾部重新 fit；用户已经滚到历史里则保持原位。

### 验收

- 单测覆盖不到视口，用 CDP 实测（见上）与 1D/1h 手测：首屏始终是「最新 N 根 + 右侧余量」，
  向左翻页后视口不再被拉回。

## 修复清单

| 项 | 文件 | 状态 |
| --- | --- | --- |
| 标签贴线，不再被顶部安全区强制下移；线出画布不画标签 | `chartStudyRender.ts` | ✅ |
| 同一 bar 标记去重（同实例 + 跨实例）+ 只画落在 K 线上的标记 | `chartStudyRender.ts` / `CandleChart.tsx` | ✅ |
| 首屏视口复核 + 追加 K 线跟随尾部 | `CandleChart.tsx` | ✅ |
| 单测（标签定位、标记去重/过滤） | `apps/web/tests/chartTvRender.test.ts`、`chartStudyRender.test.ts` | ✅ 118 passed |
| 浏览器实测（SMC + 策略、全屏、竖直拖拽、视口区间） | CDP 截图与 `__chartDebug` 读数 | ✅ |
| 归档截图 | `docs/261202-ref/` | ✅ |

## 观察与遗留

- 浏览器实测里 SMC 的 `Premium/Equilibrium/Discount/PDH/PWL/Weak Low` 标签在右下角互相
  重叠（价格接近时标签撞在一起）——属于标签避让的下一层问题，本次未动。
- 服务端事件重复投递的来源未复现（本地 1D 499 根会话单 bar 最多 2 个事件）；渲染层已兜底，
  若线上图层面板的计数仍异常增长，再查会话实例与历史页事件 id。

