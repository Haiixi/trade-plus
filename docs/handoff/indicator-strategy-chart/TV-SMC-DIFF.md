# 与 TradingView 上 SMC 指标的差异清单（2026-11-29）

用户给的对照页面：`https://cn.tradingview.com/chart/vm0YR3u4/?symbol=CRYPTO%3AETHUSD`（图上挂了 SMC 指标）。

## 0. 先说清楚这份对照的依据与限制

- **未能直接打开该页面**：本沙箱到 `cn.tradingview.com` 的网络不可达（`web_fetch` 直接失败，
  同一时刻 `example.com` 可正常访问）；即使能打开，TV 图表是 canvas 绘制、且该图带登录态，
  没有浏览器会话也看不到具体画出来的东西。**因此没有做像素级对照。**
- 对照依据是仓库里的**同一份指标的 Pine 参考稿**：`docs/references/indicator/SMC.txt`
  （LuxAlgo Smart Money Concepts，CC BY-NC-SA 4.0，718 行节选，含 42 个输入与各绘制函数），
  以及我们自己的实现 `runtime/python/tradepulse_runtime/chart_scripts/smc_structure.py`。
  下表的「TV 行为」都能在参考稿里找到出处；标了 **〔需截图确认〕** 的才是必须看图才能定的。

## 1. 差异总表

### 1.1 全局模式与样式（我们完全没有）

| # | TV | 我们 | 影响 |
| --- | --- | --- | --- |
| 1 | `Mode = Historical / Present`：Historical 保留全部历史结构，Present 只显示最近 | 无此开关；改用数量上限强制淘汰（`maxSwingPoints` 10、`maxStructureLines` 20、`maxEqualZones` 10） | 我们的「历史结构会消失」，且用户无法切到「全保留」 |
| 2 | `Style = Colored / Monochrome`（单色 `#b2b5be`） | 无；颜色硬编码 | 不能切单色 |
| 3 | 各标签尺寸可配（Internal `TINY`、Swing `SMALL`、EQ `TINY`） | 无 | 字号固定 |
| 4 | `Color Candles` 默认 **false** | 默认**按趋势给蜡烛上色**（barColor 通道，AC-09） | **默认视图差别最明显的一项：我们的 K 线是彩色的，TV 不是** |

### 1.2 结构（Swing / Internal）

| # | TV | 我们 | 影响 |
| --- | --- | --- | --- |
| 5 | 摆动结构长度 `swingsLength = 50`（min 10） | `swingLength = 5`（min 2） | 我们的结构切得碎得多、BOS/CHoCH 出现频率高一个量级 |
| 6 | 内部结构用**虚线**，摆动结构用**实线** | 结构对象**不带 style**（走宿主默认实线） | 图上分不出内部/摆动结构 |
| 7 | 结构线有颜色（绿/红，单色模式另算） | 结构对象无颜色（默认 `#7a6ff0`） | 与 TV 配色不一致 |
| 8 | 每方向可只显示 `ALL / BOS / CHoCH` | 无方向过滤 | 不能只看 BOS 或只看 CHoCH |
| 9 | 内部结构可开 `Confluence Filter`（实体/影线比例） | 无 | 内部结构在震荡区会更多 |
| 10 | 内部结构有额外条件：内部高/低 ≠ 摆动高/低 | 未实现该互斥条件 | 两套结构可能在同一点重复出线 |
| 11 | 标签 `BOS` / `CHoCH` | 标签「突破」/「反转」 | 文案不同 |

### 1.3 摆动点与强/弱高低

| # | TV | 我们 | 影响 |
| --- | --- | --- | --- |
| 12 | `Show Swings Points` 默认 **false** | 默认画（上限 10） | 默认视图多出摆动点 |
| 13 | 摆动点标签按与前值比较分四类：**HH / HL / LH / LL** | 只有「高」/「低」 | 缺"更高/更低"的语义，信息量不同 |
| 14 | `Show Strong/Weak High/Low` 默认 **true**（高亮最近的强/弱高低） | **未实现** | TV 图上会标 strong/weak high/low，我们没有 |
| 15 | 摆动点被突破后保留（仅 Historical/Present 控制） | 被突破即 `invalidateTime` 截断 + 每队列只留 10 条 | 历史摆动点会更少 |

### 1.4 订单块

| # | TV | 我们 | 影响 |
| --- | --- | --- | --- |
| 16 | 分「内部订单块」（默认开，5 个）与「摆动订单块」（默认关，5 个） | 只有一组 `maxOrderBlocks = 6` | 少一个维度，且默认可见集合不同 |
| 17 | `Order Block Filter = Atr`（过滤掉太小的 OB） | 无过滤 | 小 OB 也会画 |
| 18 | `Order Block Mitigation = High/Low`（默认，触碰即缓解），可切 `Close` | 只用 **close 穿越**判定失效 | 我们的 OB 撑得更久，与 TV 默认不同 |

### 1.5 等高等低 / FVG / 溢价折价

| # | TV | 我们 | 影响 |
| --- | --- | --- | --- |
| 19 | EQH/EQL：`Bars Confirmation = 3` + `Threshold = 0.1`（0–1 归一化） | `equalTolerancePct = 0.05%`（价格百分比） | 判定尺度不同，等高/等低数量不可比 |
| 20 | FVG 默认 **false**；有 `Auto Threshold`、`Extend FVG = 1` | 默认**开**（`maxFvgs = 8`）；无阈值/延伸 | 默认视图多出 FVG，且不会延伸 |
| 21 | Premium/Discount Zones 默认 **false** | 默认**开**（溢价/折价/均衡） | 默认多出三块色带 |

### 1.6 日/周/月高低（水平线）

| # | TV | 我们 | 影响 |
| --- | --- | --- | --- |
| 22 | 日/周/月各一个开关，默认**全 false** | 默认**全开** | 默认视图多出 6 条水平线 + 前视层 |
| 23 | 颜色 `BLUE`、线型可选 `SOLID/DASHED/DOTTED` | 金色 `#F0B90B` 虚线（前视层点线 0.28 透明度） | 配色不同 |
| 24 | 标签 `P{timeframe}H/L`（如 PDH/PWL/PMH） | 中文「前日高/低」… | 文案不同 |
| 25 | **不发**「突破前高/低」事件 | 额外发 `pdhBreak/pdlBreak/pwhBreak/...` 共 6 类事件（默认隐藏） | 事件与标记多出一类（默认不显示） |

### 1.7 对象生命周期与性能（我们独有的取舍）

| # | TV | 我们 | 影响 |
| --- | --- | --- | --- |
| 26 | Historical 模式不设上限 | 宿主上限 2,000 对象；脚本侧再按生命周期淘汰（真实 BTC 日线仍有 4,818 → 已被 149f526 压到上限内） | 长时间/大周期图上对象会被淘汰，TV 不会 |
| 27 | 无渲染降级概念 | 新增按对象数量分档：≤200 全画，201–900 交互中隐藏，>900 常态隐藏 | 大图上对象会"自动消失"，TV 不会 |

## 2. 优先级建议（若目标是「默认视图接近 TV」）

**P0（不改用户一眼就能看出不同）**

1. 蜡烛着色默认关（`Color Candles=false`）。
2. 默认值对齐：`swingLength` 5 → **50**；`internalLength` 单独确认为 TV 的内部长度语义。
3. 默认可见性对齐：日/周/月高低、FVG、溢价折价、摆动点默认关；内部结构/摆动结构/强-弱高低/内部 OB/等高等低默认开。
4. 标签：结构 `BOS/CHoCH`、摆动点 `HH/HL/LH/LL`、水平线 `PDH/PWH/PMH…`（或提供中英文开关，默认英文）。
5. 结构线区分：内部虚线、摆动实线；加绿/红配色。

**P1（功能缺口）**

6. 强/弱高低（`drawHighLowSwings`）。
7. OB：内部/摆动两组 + `Atr` 过滤 + `High/Low` 缓解（可切 `Close`）。
8. 结构每方向 `ALL/BOS/CHoCH` 过滤；内部 Confluence 过滤与"内部≠摆动"互斥条件。
9. FVG `Auto Threshold` 与 `Extend`；EQ 的 Bars Confirmation + 归一化阈值。

**P2（体验）**

10. `Mode: Historical/Present`、`Style: Colored/Monochrome`、标签尺寸可配。
11. 我们的「前视层」与生命周期上限要不要在 UI 上明示（TV 没有这两个概念）。

## 3. 需要 TV 截图才能确认的（〔需截图确认〕）

1. 内部结构的虚线粗细/颜色与我们实线观感的差距；
2. 强/弱高低的标注样式（是线上标签还是小圆点）；
3. OB 的填充透明度与边框（参考稿里是 box + 边框，我们是 0.06 透明度的色带）；
4. FVG 的延伸长度与透明度；
5. 摆动点标签字号（TINY vs 我们 `small`）；
6. 默认图上到底显示了哪些层（可由"Settings 面板勾选状态"截图确认）。

> 这三类截图各一张就够：① 默认设置全图；② 打开 Premium/Discount + FVG 后；③ Settings 面板里各分组的勾选状态。

---

# 附：实机截图对照（2026-11-29 21:46，用户在本机 TV 客户端打开）

截图：`screenshots/tv-ethusdt-1d-smc.png`、`screenshots/tv-ethusdt-overview.png`
（ETHUSDT.P 永续，图上同时挂了三个指标）。

## 先纠正一个前提：TV 图上用的**不是** LuxAlgo SMC

图例第一条是 **`Smart Money Structure v3.0.1`**，参数一串 `5.0 0.1 10 30 0.5 0.5 30 100 5m SM 5M AX 50 5.5`；
第二条是 `LuxAlgo - Swing Breakouts, Tests & Retests, Bullish And Bearish ... 6.0.0.0`；第三条是
`超级趋势特殊形态策略 6.3.0 0.8 3.6 1.2`（与我们移植的那份同名策略）。也就是说：

- 我们移植的 SMC 参考稿是 **LuxAlgo 的 Smart Money Concepts**；
- 用户屏幕上画 BOS/CHoCH、Premium/Discount、PDH/PWH 的是 **另一个指标 Smart Money Structure**。

两者的开关、配色、标签、对象生命周期都不保证一致——要对齐"和屏幕上一模一样"，得按
`Smart Money Structure` 的行为来，而不是按仓库里的 LuxAlgo 参考稿。

## 截图上能直接看到的差异（对照我们的实现）

| # | TV 屏幕上的样子 | 我们的样子 | 结论 |
| --- | --- | --- | --- |
| 1 | 结构标签 `BOS`（红）/`CHoCH`（青），只画**短虚线 + 右端标签**，不画箭头标记 | 「突破」/「反转」+ **bar 上的箭头标记** | 文案与画法都不同（我们多一层标记） |
| 2 | 摆动点标 `HH` / `HL` / `LH` / `LL` | 标「高」/「低」 | 缺四分类语义 |
| 3 | 前高/低是 `PDH` / `PWH` / `PWL` / `PDL` 细虚线，右端带标签，颜色随多空（红/蓝） | 金色虚线 + 中文「前日高/低」+ 额外的前视层 | 配色/文案/图层都不同 |
| 4 | `Strong High` / `Strong Low` 文本标签 | **没有** | 缺强/弱高低 |
| 5 | `Premium`（红底）/ `Equilibrium`（灰色带 + 中位线）/ `Discount`（青底）三块区域，带文字标题 | 溢价/折价/均衡三块，0.06 透明度、无标题 | 区域在，但缺少标题与均衡带形态 |
| 6 | 订单块是**带边框的半透明方框**，向右延伸 | 0.06 透明度色带、无边框 | 观感差别明显 |
| 7 | 蜡烛是原始红/绿（**没有**按趋势染色） | 默认按趋势给蜡烛上色 | 我们默认多一层染色 |
| 8 | 图上没有"前视层"这种东西 | 我们额外画了一层更淡的点线（`lookahead`） | 我们独有，TV 没有 |
| 9 | 结构线是**虚线**（内部/摆动都偏虚线观感） | 结构对象不带 style（宿主默认实线） | 线型不同 |
| 10 | 图上没有"破前高/低"事件标记 | 我们会发 6 类破位事件（默认隐藏） | 我们多一层事件 |
| 11 | 数量没有可见上限（历史结构都在） | 有对象上限与淘汰、渲染降级 | 大图上我们会"消失" |
| 12 | 图上还叠了 `LuxAlgo - Swing Breakouts/Tests & Retests` | 我们**没有**这个指标 | 若用户期望"都一样"，还缺一个指标 |

## 还需要用户配合的两件事

1. **打开 `Smart Money Structure v3.0.1` 的设置面板并截图**（各分组勾选状态 + 关键默认值）——
   这样才能把它 12 个参数与我们 10 个参数一一对上，而不是继续拿 LuxAlgo 的默认值猜。
2. 确认对齐目标：是「与屏幕上的 `Smart Money Structure` 一致」，还是「与仓库里的 LuxAlgo SMC 一致」？
   两者默认视图差别很大（例如 LuxAlgo 默认不画 FVG/日周月高低，而屏幕上的脚本默认画 PDH/PWH/PDL/PWL）。
---

# 附二：确认目标为 LuxAlgo — Smart Money Concepts 后的「设置缺口」清单

用户确认：要对照的是图例里的 **LuxAlgo — Smart Money Concepts / Smart Money Structure**，并且强调它
**「有很多设置」**。下面把参考稿 `docs/references/indicator/SMC.txt` 的 **42 个输入**全部列出来，
对照我们目前能调的 **10 个参数**。

## A. 我们目前有的（10 个，全是数值）

| 我们的参数 | 默认 | 对应 TV 的哪个 |
| --- | --- | --- |
| `swingLength` | 5 | `swingsLengthInput`（TV 默认 **50**） |
| `internalLength` | 2 | TV 没有单独暴露（内部结构用固定长度） |
| `maxOrderBlocks` | 6 | `internalOrderBlocksSizeInput`（5）/ `swingOrderBlocksSizeInput`（5） |
| `equalTolerancePct` | 0.05 | `equalHighsLowsThresholdInput`（0.1，**0–1 归一化**） |
| `maxFvgs` | 8 | TV 没有（靠 `Extend FVG` 与开关控制） |
| `sessionOffsetHours` | 0 | TV 没有（按交易所时区） |
| `lookaheadPreview` | 1 | TV **没有**这个层 |
| `maxSwingPoints` / `maxStructureLines` / `maxEqualZones` | 10 / 20 / 10 | TV 没有（用 Mode=Historical 全留） |

## B. TV 有、我们没有的 32 项设置

| 分组 | TV 设置（默认值） | 类型 |
| --- | --- | --- |
| 全局 | `Mode` = Historical / Present；`Style` = Colored / Monochrome；`Color Candles` = false | enum ×2 + bool |
| 内部结构 | `Show Internal Structure` = true；`Bullish Structure` = ALL / BOS / CHoCH；`Bearish Structure` = …；内部多空颜色（GREEN / RED）；`Confluence Filter` = false；`Internal Label Size` = TINY | bool + enum + color |
| 摆动结构 | `Show Swing Structure` = true；`Bullish/Bearish Structure` = ALL/BOS/CHoCH；摆动多空颜色；`Swing Label Size` = SMALL；`Show Swings Points` = false；`swingsLength` = 50 | bool + enum + color + int |
| 强/弱 | `Show Strong/Weak High/Low` = **true** | bool（**功能未实现**） |
| 订单块 | `Internal Order Blocks` = true；数量 5；`Swing Order Blocks` = **false**；数量 5；`Order Block Filter` = Atr；`Order Block Mitigation` = High/Low（可切 Close） | bool ×2 + int ×2 + enum ×2（**过滤与缓解方式未实现**） |
| 等高等低 | `Equal High/Low` = true；`Bars Confirmation` = 3；`Threshold` = 0.1；`Label Size` = TINY | bool + int + float + enum（**确认根数未实现**） |
| FVG | `Fair Value Gaps` = **false**；`Auto Threshold` = true；`Extend FVG` = 1 | bool ×2 + int（**阈值与延伸未实现**） |
| 日/周/月高低 | 三个开关默认 **false**；线型 SOLID/DASHED/DOTTED；颜色 BLUE | bool ×3 + enum ×3 + color ×3（**线型/颜色不可配**） |
| 区域 | `Premium/Discount Zones` = **false** | bool |

## C. 结构性结论：不是"少几个参数"，而是参数类型不够

我们的参数模式只支持 `int` / `float`（`META.params` → 宿主 `ParamSpec` 只有 min/max），
所以 **bool / enum / color / string 类设置现在根本无法表达**，TV 那 32 项里有 24 项属于这三类。
要"有很多设置"，需要先扩参数模型：

1. `META.params` 增加 `type: bool | enum | color`（enum 带 `options`，color 带默认 `#RRGGBB`）；
2. Python 侧 `chart_compute` 的参数归一化按类型校验（bool 只接 0/1/true/false，enum 只接声明项）；
3. Java 侧 `ParamSpec` 增加 `kind` 与 `options`，会话请求透传、快照回显；
4. Web 侧参数面板按类型渲染 checkbox / select / color picker，并进 URL/本地持久化；
5. 脚本侧按开关短路绘制（`show_*` 为 false 时根本不产出对象/事件）。

## D. 建议的实施顺序

1. **先扩参数模型**（上面 5 步，纯加法、不动现有 10 个数值参数）；
2. 再把 TV 的 6 个「开关型」默认值搬过来：`Color Candles=false`、`Show Swings Points=false`、
   `Fair Value Gaps=false`、日/周/月高低 `false`、`Premium/Discount=false`、`Internal OB=true`；
3. 然后补 3 个影响观感的 enum：内部虚线/摆动实线（线型）、`Style`（Colored/Monochrome）、
   水平线颜色/线型；
4. 最后补功能：强/弱高低、OB Atr 过滤与 High/Low 缓解、FVG Auto Threshold/Extend、
   EQ Bars Confirmation + 归一化阈值、结构方向过滤、Confluence。

> 还需要用户配合一次：把 **LuxAlgo SMC 的设置面板**打开并留在屏幕上（各分组勾选状态 + 具体取值），
> 我截图后就能把「他图上实际用的值」和我们 10 个参数的映射定死；参考稿的默认值不等于他图上的值。