# LuxAlgo — Smart Money Concepts 全部设置清单（42 项）与我们的差距

来源：仓库内参考稿 `docs/references/indicator/SMC.txt`（LuxAlgo SMC，CC BY-NC-SA 4.0）。
「图上实测」一列来自 2026-11-29 用户 TV 客户端截图（`screenshots/` 目录）里的图例与画面观察：

- 图例原文：`LuxAlgo - Smart Money Concepts Historical Colored All All tiny All All small 50 10 5 Atr High/Low 3 0.1 tiny 1`
- 画面上能看到的层：BOS/CHoCH（短虚线+标签）、HH/HL/LH/LL、PDH/PWH/PWL/PDL、Strong High/Strong Low、
  Premium / Equilibrium / Discount 三块区域、订单块方框。

## 1. 全局（SMART_GROUP，3 项）

| 设置 | TV 默认 | 图上实测 | 我们 |
| --- | --- | --- | --- |
| `Mode` | Historical | **Historical** | 无（用数量上限近似 Present） |
| `Style` | Colored | **Colored** | 无（颜色硬编码） |
| `Color Candles` | false | 未知（需面板确认） | **默认开**，与 TV 默认相反 |

## 2. 内部结构（INTERNAL_GROUP，7 项）

| 设置 | TV 默认 | 图上实测 | 我们 |
| --- | --- | --- | --- |
| `Show Internal Structure` | true | 画面有内部 BOS/CHoCH（虚线）→ 开 | 有（`internalLength`，但线型/颜色不可配） |
| `Bullish Structure` | ALL | **All** | 无方向过滤 |
| `Bearish Structure` | ALL | **All** | 无方向过滤 |
| 内部 bullish 颜色 | GREEN | 未知 | 无 |
| 内部 bearish 颜色 | RED | 未知 | 无 |
| `Confluence Filter` | false | 未知 | **未实现** |
| `Internal Label Size` | TINY | **tiny** | 无（字号固定） |

## 3. 摆动结构（SWING_GROUP，9 项）

| 设置 | TV 默认 | 图上实测 | 我们 |
| --- | --- | --- | --- |
| `Show Swing Structure` | true | 画面上有摆动 BOS/CHoCH → 开 | 有 |
| `Bullish Structure` | ALL | **All** | 无方向过滤 |
| `Bearish Structure` | ALL | **All** | 无方向过滤 |
| 摆动 bullish 颜色 | GREEN | 未知 | 无（结构对象无 style） |
| 摆动 bearish 颜色 | RED | 未知 | 无 |
| `Swing Label Size` | SMALL | **small** | 无 |
| `Show Swings Points` | **false** | 画面有 HH/HL/LH/LL → **开** | 默认开，但只标「高/低」 |
| `swingsLength` | 50 | **50** | **5**（差 10 倍） |
| `Show Strong/Weak High/Low` | **true** | 画面有 Strong High/Strong Low → 开 | **未实现** |

## 4. 订单块（BLOCKS_GROUP，6 项）

| 设置 | TV 默认 | 图上实测 | 我们 |
| --- | --- | --- | --- |
| `Internal Order Blocks` | true | 画面有方框 → 开 | 有（`maxOrderBlocks`） |
| `internalOrderBlocksSize` | 5 | **10** | 与摆动共用一个 `maxOrderBlocks = 6` |
| `Swing Order Blocks` | false | 未知 | 无分组 |
| `swingOrderBlocksSize` | 5 | **5** | 同上 |
| `Order Block Filter` | Atr | **Atr** | **未实现**（不按 ATR 过滤） |
| `Order Block Mitigation` | High/Low | **High/Low** | 用 close 穿越 → 等价于 TV 的 `Close` 模式 |

## 5. 等高等低（EQUAL_GROUP，4 项）

| 设置 | TV 默认 | 图上实测 | 我们 |
| --- | --- | --- | --- |
| `Equal High/Low` | true | 未知 | 有 |
| `Bars Confirmation` | 3 | **3** | **未实现**（没有确认根数） |
| `Threshold` | 0.1（0–1 归一化） | **0.1** | `equalTolerancePct = 0.05%`（量纲不同） |
| `Label Size` | TINY | **tiny** | 无 |

## 6. 缺口（GAPS_GROUP，3 项）

| 设置 | TV 默认 | 图上实测 | 我们 |
| --- | --- | --- | --- |
| `Fair Value Gaps` | **false** | 未知（图上未见缺口框） | **默认开**（`maxFvgs = 8`） |
| `Auto Threshold` | true | 未知 | **未实现** |
| `Extend FVG` | 1 | **1** | **未实现**（不延伸） |

## 7. 日/周/月高低（LEVELS_GROUP，9 项）

| 设置 | TV 默认 | 图上实测 | 我们 |
| --- | --- | --- | --- |
| `Daily` / `Weekly` / `Monthly` | **false / false / false** | 画面有 PDH/PWH/PWL/PDL → **都开** | 默认全开 |
| 三者线型 | SOLID | 画面像虚线/点线（需确认） | 固定 dashed |
| 三者颜色 | BLUE | 画面蓝色/红色（多空） | 固定金色 `#F0B90B` |

## 8. 区域（ZONES_GROUP，1 项）

| 设置 | TV 默认 | 图上实测 | 我们 |
| --- | --- | --- | --- |
| `Premium/Discount Zones` | **false** | 画面有 Premium/Equilibrium/Discount → **开** | 默认开（但无标题、无均衡带形态） |

## 9. 结论（按「改起来最划算」排序）

**A. 我们缺的类型能力**（先说结构，不然下面都做不了）

- 42 项里有 24 项是 bool / enum / color，我们的 `META.params` 只支持 int/float → **先扩参数模型**。

**B. 影响「像不像」的 6 件事（P0）**

1. `swingsLength` 5 → **50**；
2. 蜡烛着色默认关；
3. 内部结构**虚线**、摆动结构**实线**，结构线用绿/红；
4. 摆动点标签 `HH/HL/LH/LL`（不是「高/低」）；
5. 水平线：蓝色 + SOLID 默认 + 标签 `PDH/PWH/PMH`（不是金色虚线 + 中文）；
6. 订单块：`Atr` 过滤 + `High/Low` 缓解 + 方框边框（我们目前 close 判定、无色带边框）。

**C. 功能缺口（P1）**

强/弱高低、结构方向过滤（ALL/BOS/CHoCH）、Confluence Filter、FVG 自动阈值与延伸、
EQ 确认根数 3 与 0.1 归一化阈值、`Mode`/`Style`/标签字号/颜色。

**D. 我们多出来的（TV 没有，需要取舍）**

`lookahead` 前视层、对象数量上限与淘汰、渲染降级分档、6 类「破前高/低」事件、`sessionOffsetHours`。
