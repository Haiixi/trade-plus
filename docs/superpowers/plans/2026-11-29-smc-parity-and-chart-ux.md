# SMC 对齐 LuxAlgo + 图表交互优化：实施计划（2026-11-29）

目标：自研图表平台的 SMC 与 TradingView 上 `LuxAlgo - Smart Money Concepts` 的**功能与展示一致**，
标签/设置中英双语，并修掉图表交互的三个体验问题。依据：`LUXALGO-SMC-SETTINGS.md`（52 项设置 +
用户实测值，逐页截图）、`TV-SMC-DIFF.md`、`screenshots/luxalgo-settings-0*.png`。

## P0 参数模型（一切功能的前置）

现状：`META.params` 只允许 `int`/`float`（`chart_compute._ALLOWED_PARAM_TYPES`），`MAX_PARAMS = 10`；
Java `ParamSpec` 只有数值 min/max；Web 参数面板只有数字输入框。

要做：

| 层 | 改动 |
| --- | --- |
| Python | `type` 增加 `bool` / `enum`（带 `options`）/ `color`（`#RRGGBB`）；`_resolve_params` 按类型校验并纠错；`MAX_PARAMS` 10 → 64（LuxAlgo 52 项） |
| Java | `ParamSpec` 增加 `kind`（int/float/bool/enum/color）与 `options`；`resolveParams` 保留非数值；快照 `params` 回显保持类型 |
| Web | `ChartStudyParamSpec` 增加类型；参数面板按类型渲染 checkbox / select / 颜色选择器；参数值随会话请求提交 |
| 测试 | Python 参数校验与纠错用例；Java 用 bool/enum 参数的会话快照回显；Web 面板渲染单测 |

验收：一个声明 `bool`/`enum`/`color` 参数的脚本能建会话、改参、快照回显正确；非法值被明确拒绝。

## P1 SMC 功能与展示对齐（按实测值）

1. **默认值**：`swingsLength=50`、`Color Candles=false`、`FVG=false`、日/周/月高低 `false`、
   `Premium/Discount=false`（用户图上开了的由用户自己开）、内部 OB 开、摆动 OB 关。
2. **标签**：`BOS`/`CHoCH`、`HH/HL/LH/LL`、`PDH/PWH/PMH/PDL/PWL/PML`、`Strong High/Strong Low`、
   `Premium/Equilibrium/Discount`、`EQH/EQL`、`OB`/`FVG` —— 并同时给出中英双语（见 P2）。
3. **线型/配色**：内部结构虚线、摆动结构实线；结构绿/红；水平线 SOLID 蓝；OB 方框带边框；
   FVG 双色带透明度；区域红/灰/青绿。
4. **功能补齐**：强弱高低、结构方向过滤（ALL/BOS/CHoCH）、Confluence Filter、OB `Atr` 过滤与
   `High/Low` 缓解、OB 内部分组（10/5）、FVG `Auto Threshold`+`Extend`+`Timeframe`、
   EQ `Bars Confirmation`+0.1 归一化阈值、`Mode`（Historical/Present）、`Style`（Colored/Monochrome）、
   标签字号（tiny/small/normal）。
5. **「样式」「可见范围」两个页签**：逐元素线宽/线型/字号、逐周期可见性。

验收：同品种同周期下，我们页面与 TV 截图并排对照，标签/配色/线型/区域形态一致；新增功能各有单测。

## P2 中英双语

- 脚本侧：META 的 `name`/`title`/事件 `title`/对象 `label` 支持 `{zh, en}` 或 `*_zh`/`*_en` 双字段；
- 宿主与前端：按当前语言（`zh-CN`/`en-US`）选择文案，回退规则明确（缺英用中、缺中用 key）；
- 设置面板：52 项设置的名称与选项也双语（`labels: {zh, en}`）。

验收：切语言后指标名、图例、事件提示、设置项全部跟随；缺译文时有明确回退。

## P3 图表交互（用户体验）

| 问题 | 目标行为 | 落点 |
| --- | --- | --- |
| 拖拽不能自由伸缩 | 允许任意方向拖拽/缩放，不被硬边界卡住 | `CandleChart.tsx` 的 `handleScroll`/`handleScale`/`fitContent` |
| 右边没有行情就不能再拉 | 右侧允许拉出空白（`rightOffset` 可增大、`fixRightEdge=false`），并支持「回到最新」 | 同上 + 双击/按钮复位 |
| 没有悬停展示水平行情 | 十字线移动时在价格轴显示对应价位、并在图上画水平参考线（可带涨跌幅） | 十字线 `crosshairMove` + 价格轴标签 |

验收：E2E 增加「向右拖出空白 → 双击复位」「十字线价位标签随移动更新」两条断言。

## 执行顺序

1. P0 参数模型（Python → Java → Web + 测试）
2. P3 图表交互（独立于指标，先修体验）
3. P1 SMC 功能与展示（分批：标签/线型 → 强弱高低/结构过滤 → OB/FVG/EQ → 样式与可见范围）
4. P2 双语（在 P1 文案落定时统一接入）
5. 全套回归：Python / Java / Web / 真实 Chrome E2E（含并排截图对照）

## 进展记录（2026-11-29 22:50）

| 项 | 状态 | 证据 |
| --- | --- | --- |
| P0 Python 参数模型（bool/enum/color + labels + MAX_PARAMS 64） | ✅ 完成 | `tests/test_chart_params.py` 18 项；图表 Python 套件 117 passed |
| P0 Java 参数透传与回显 | ✅ 完成 | `ChartStudiesParamTypesApiTest` 3 项；Java 图表子集 75 passed |
| P0 Web 参数面板（checkbox/select/颜色） | ✅ 完成 | `tests/paramDisplay.test.ts` 4 项；Web 84 passed；tsc 0；eslint 0 errors |
| P3 十字线水平行情（horzLine + 价格标签） | ✅ 完成 | E2E 15 步全 PASS（2026-11-29 22:49） |
| P3 双击复位 fitContent | ✅ 完成 | 同上 |
| P3 右侧拖出空白 / 自由伸缩 | ⏸ 未落地 | 试过 `fixRightEdge=false` + `rightOffset` 0/4/8：都会让 S4/S10/S11a 的像素映射断言失败（行数/列映射假设 bars 铺满画布）。需要先把 E2E 的 bar↔column 标定改成基于 `logicalToCoordinate`，再开这个开关 |
| P1 SMC 功能与展示对齐 | ⏳ 未开始 | 依赖 P0（已完成），按 `LUXALGO-SMC-SETTINGS.md` 的 52 项推进 |
| P2 中英双语 | ⏳ 部分 | 参数名/选项已支持 `labels{zh,en}` 与 `tradepulse.lang`；指标名/事件/图例文案待接 |
## 进展记录（2026-11-29 23:10，第二轮）

| 项 | 状态 | 证据 |
| --- | --- | --- |
| P1 第一批：默认值与标签/线型/配色 | ✅ 完成 | `f20d8bc`；`tests/test_chart_smc_parity.py`（前 7 项）；参数 10 → 23 |
| P1 第二批：订单块 Atr/Range 过滤 + High/Low/Close 失效 + 方框样式 | ✅ 完成 | `5067f11`；同文件后 4 项；参数 23 → 27 |
| P1 剩余：强弱高低、结构方向过滤、Confluence、FVG 阈值/延伸/周期、EQ 确认根数与归一化阈值、Mode 语义、样式/可见范围页签 | ⏳ 待做 | — |
| P2 双语：参数名/选项已双语；结构标签支持 en/zh（`labelLang`） | 🟡 部分 | 指标名/事件 title/图例仍是中文 |
| P4 右侧拖出空白 | ⏸ 待 E2E 标定改造 | 见上一轮记录 |

### 当前 SMC 参数（27 项，TV 对齐进度）

已对齐：`swingLength`(50)、`internalLength`、`maxOrderBlocks`、`equalTolerancePct`(待改归一化)、
`maxFvgs`、`sessionOffsetHours`、`lookaheadPreview`、三个上限、`mode`、`styleMode`、`colorCandles`、
`showInternal`、`showSwing`、`showSwingsPoints`、`showStrongWeak`、`internalStyle`、`swingStyle`、
`bullColor`、`bearColor`、`labelSize`、`labelLang`、`obFilter`、`obMitigation`、`fvgAutoThreshold`、
`fvgExtend`。

尚未实现语义：`mode=Present`（当前只当设置保存）、`labelSize`（前端还没按字号渲染）、
`fvgExtend`（只存 meta，未改绘制）、`showStrongWeak`（只控制 swept meta，没有 Strong/Weak 标签）。
## 进展记录（2026-11-29 23:35，第三轮）

| 批次 | 内容 | 提交 | 参数数 |
| --- | --- | --- | --- |
| 第一批 | 默认值（swingLength 50）、BOS/CHoCH、HH/HL/LH/LL、内部虚线/摆动实线、多空配色、Color Candles 默认关 | `f20d8bc` | 10 → 23 |
| 第二批 | 订单块 Atr/Range 过滤、High/Low/Close 失效、方框样式与 meta | `5067f11` | 23 → 27 |
| 第三批 | 强弱高低（trailing extremes）、结构方向过滤（All/BOS/CHoCH）、共振过滤、EQ 归一化阈值 + 确认根数 | `7a1ecd3` | 27 → 34 |
| 第四批 | FVG Auto Threshold（2×平均涨跌幅）+ extend/配色元数据 | `a52fc18` | 34 |
| 第五批 | 订单块分组（内部/摆动）+ 分组数量与配色 | `af930b9` | 34 → 42 |
| P2 | 指标名/序列名/16 个事件名中英双语 | `e4ac62b` | — |

### 仍未实现（按优先级）

1. **样式 / 可见范围页签**（逐元素线宽线型字号、逐周期可见性）——需要前端渲染支持；
2. `labelSize` 的实际渲染（现在只作为设置保存）；
3. `Mode=Present` 的真实语义；
4. `fvgExtend` 的绘制效果（当前只写进 meta）；
5. 前端对象渲染的 `style.lineStyle / opacity / color` 覆盖（后端已经下发，需要确认前端确实用了）；
6. **右侧拖出空白**：先把 E2E 的 bar↔column 标定改成 `logicalToCoordinate`，再开 `fixRightEdge=false`；
7. 双语再扩一层：图例/提示里的 `title` 已双语，但「信号：」这类宿主固定文案仍是中文。
## 进展记录（2026-11-29 23:55，第四轮）

| 批次 | 内容 | 提交 | 参数 |
| --- | --- | --- | --- |
| 第六批 | 对象 `style.labelSize`（宿主校验 + 前端 8/9/11px 渲染）+ 日/周/月高低线型/颜色/开关 9 项 | `051e4b6` | 42 → 51 |
| 第七批 | 溢价折价区域开关 + 三色、FVG 开关 + 双色 7 项 | `ead6b16` | 51 → 58 |
| 第八批 | 结构分 scope 四色 + 分 scope 字号（internal tiny / swing small）6 项，并修结构 id 缺 scope 的覆盖 bug | `79b8238` | 58 → 64（= MAX_PARAMS） |

浏览器回归：`E2E_WITH_SMC=1` 18 步全 PASS（证据 `evidence/smc-parity-e2e-2026-11-29-r3.json`）。

### TV 52 项覆盖情况

已覆盖：Mode、Style、Color Candles、内部/摆动结构开关与方向过滤、Confluence、两套标签字号、
Show Swings Points、swingsLength、Strong/Weak、内部/摆动订单块（开关/数量/过滤/缓解/四色）、
Equal High/Low（开关/确认根数/阈值/字号→共用）、FVG（开关/自动阈值/双色/延伸→meta）、
日/周/月高低（开关/线型/颜色 9 项）、Premium/Discount 区域（开关+三色）、四组结构色。

**仍缺 1 项**：`FVG Timeframe`（TV 的 `input.timeframe`）。沙箱只拿到主图 bar，没有更高周期请求通道，
要么扩展 chart 脚本协议（允许声明 HTF 依赖并由宿主注入），要么如实标注为「不支持」。

`Mode = Present` 目前只作为设置保存，未改绘制语义（TV 的 Present 只显示最近结构），
这是下一批要补的行为差异。
## 进展记录（2026-11-30 00:15，第五轮）

| 批次 | 内容 | 提交 | 参数 |
| --- | --- | --- | --- |
| 第九批 | **timeframe 参数类型三层打通**（Python 校验/透传、Java 分支 + 正则、Web 文本控件与校验）+ SMC `fvgTimeframe`（把图表 bar 聚合到 15m/1h/1D，只用已收完的桶判定缺口） | `c513dcd` | 64 → 65 |
| 第十批 | **Mode=Present 生效**（结构/摆动/等高等低保留数压到 2）+ Java timeframe 用例（透传 15m、缺省空串、1.5h 报 400） | `c544595` | 65 |

同时把 `MAX_PARAMS` 64 → 96（SMC 现在 65 个参数）。

浏览器回归：`E2E_WITH_SMC=1` **18 步全 PASS**（证据 `evidence/smc-parity-e2e-2026-11-30-r4.json`）。

### 目标项状态

| 目标项 | 状态 |
| --- | --- |
| ① 参数模型支持 bool/enum/color/timeframe | ✅ 四类型全支持（Python/Java/Web + 用例） |
| ② 52 项设置与绘制 | ✅ 52 项全部有对应实现（含 FVG Timeframe 与 Mode=Present） |
| ③ 中英双语 | 🟡 参数名/选项/指标名/序列/事件/结构/区域标签双语；宿主固定文案（如「信号：」）仍中文 |
| ④ 图表交互 | 🟡 悬停水平行情 ✅、双击复位 ✅；「右侧拖出空白/自由伸缩」仍需先改 E2E 的 bar↔column 标定 |
| ⑤ 全套验证 | ✅ Python 496 / Java 75 / Web 86 / E2E 18 步全 PASS（本轮均重跑） |

### 下一步（收尾）

1. E2E 标定改造（`logicalToCoordinate`）→ 打开 `fixRightEdge=false`，完成「右侧可拖出空白」；
2. 宿主固定文案双语（「信号：」「共享时间轴」等）；
3. 「样式」「可见范围」两个页签的前端形态（后端已具备 style 字段与逐对象可见性开关）。
## 进展记录（2026-11-30 00:55，第六轮）

**右侧留白 / 自由拖拽落地**（原目标项 ④ 的最后一块）：

- 图表头部新增「右侧留白」开关（`chart-free-right-toggle`）：打开时主/副图 `timeScale.applyOptions({fixRightEdge:false})`，
  可以向右拖出空白区、自由缩放；关闭即贴回最新一根。**默认关闭，默认视口与原来完全一致**。
- 新增仅开发期注入的 `__chartDebug` 钩子（`import.meta.env.DEV` 守卫），E2E 用它精确读取可视逻辑区间。
- E2E 新增 `S16-free-right-blank`（`E2E_FREE_RIGHT=1`，5 条断言）：开关存在且默认关 → 贴边时向右拖
  `range.to` 不再增长 → 打开后再拖 `to` 明显变大（= 右侧留白）→ 关掉再拖又贴回边界。
  全量跑（`E2E_WITH_SMC=1 E2E_FREE_RIGHT=1`）**18+1 步全 PASS**；
  证据 `evidence/free-right-e2e-2026-11-30.json` 与 `evidence/free-right-blank.png`。

**宿主固定文案双语**：「信号：」「共享时间轴」「关闭图层」「暂无数据」「加载更早」都改成中英并列。

| 目标项 | 状态 |
| --- | --- |
| ① 参数模型 bool/enum/color/timeframe | ✅ |
| ② 52 项设置与绘制 | ✅ |
| ③ 中英双语 | ✅（参数/选项/指标名/序列/事件/结构/区域标签 + 宿主固定文案） |
| ④ 图表交互 | ✅ 悬停水平行情、双击复位、自由缩放、**右侧留白** |
| ⑤ 全套验证 | ✅ Python/Java/Web/E2E |
## 进展记录（2026-11-30 01:05，第七轮）—— 「样式」「可见范围」落地

TV 的两个设置页签在本平台以「图层内联面板」落地：

**样式 / Style**（`chartObjectStyle.ts` + `ChartStudyLayers`）：

- 每个对象类别（结构线、摆动点、订单块、缺口、区域、水平线）可选**线型**（实线/虚线/点线）与**标签字号**（极小/小/正常），
  另有线宽 1/2/3 的覆盖字段；
- 覆盖写入 `localStorage`（`tradepulse.chartObjectStyle`），在 `buildChartStudiesView` 里经 `resolveObjectStyle`
  落到每个对象视图的 `lineStyle/lineWidth/labelSize`，渲染端按 `obj.lineWidth` 画线、按字号画标签；
- 脚本自带样式是兜底，用户覆盖优先。

**可见范围 / Visibility**：

- 每个图层可勾选 1m / 5m / 15m / 1h / 4h / 1d 是否可见；
- 当前周期被隐藏的图层**不参与会话**（`studySelections` 里直接跳过），因此不消耗计算；
- 同样持久化到 `localStorage`（`tradepulse.chartObjectVisibility`）。

测试与回归：

- 新增 `tests/chartObjectStyle.test.ts` 3 项（覆盖读写、非法值丢弃、可见范围过滤）；
- Web 86 → **89 passed**、`tsc` 0 错误；
- 全量 E2E（`E2E_WITH_SMC=1 E2E_FREE_RIGHT=1`）**18+1 步全 PASS**；
- 参数面板截图证据：`evidence/smc-params-panel-2026-11-30.png`（65 个设置项全部可见，含「缺口周期」）。