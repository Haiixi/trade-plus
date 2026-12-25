# LuxAlgo — Smart Money Concepts：设置清单与实测值（2026-11-29）

对象：`LuxAlgo - Smart Money Concepts`（CC BY-NC-SA 4.0，仓库参考稿 `docs/references/indicator/SMC.txt`）。
实测方式：用户在本机 TV 客户端打开指标设置，我用滚轮逐页翻页截图（`screenshots/luxalgo-settings-0*.png`）。

## 0. 设置总量（按参考稿统计）

参考稿里 `input*` 共 **52 项**，类型分布：

| 类型 | 数量 | 说明 |
| --- | --- | --- |
| `bool`（`input(true/false, …)`） | 22 | 各类开关 |
| `string` + `options`（枚举） | 14 | Mode/Style/结构过滤/字号/线型/OB 过滤与缓解 |
| `color` | 9 | 多空结构色、OB 色、FVG 色、区域色 |
| `int` | 5 | 摆动长度、两个 OB 数量、EQ 确认根数、FVG 延伸 |
| `float` | 1 | EQ 阈值 |
| `timeframe` | 1 | FVG 的相对周期（默认 `图表`） |

另有 3 个页签：**输入 / 样式 / 可见范围**（后两个分别是逐元素线宽线型与逐周期可见性）。
我们目前只有 **10 个数值参数**、没有 bool/enum/color/timeframe，也没有样式与可见性页签。

## 1. 用户在图上实际用的值（逐页截图确认）

### 1.1 SMART MONEY CONCEPTS

| 设置 | 实测值 |
| --- | --- |
| Mode | **Historical** |
| Style | **Colored** |
| Color Candles | ☐ 关 |

### 1.2 REAL TIME INTERNAL STRUCTURE

| 设置 | 实测值 |
| --- | --- |
| Show Internal Structure | ☑ 开 |
| Bullish Structure | **All**（青绿） |
| Bearish Structure | **All**（红） |
| Confluence Filter | ☐ 关 |
| Internal Label Size | **tiny** |

### 1.3 REAL TIME SWING STRUCTURE

| 设置 | 实测值 |
| --- | --- |
| Show Swing Structure | ☑ 开 |
| Bullish Structure | **All**（青绿） |
| Bearish Structure | **All**（红） |
| Swing Label Size | **small** |
| Show Swings Points | ☐ **关**（同一行的 50 是 `swingsLength`） |
| Show Strong/Weak High/Low | ☑ 开 |

### 1.4 ORDER BLOCKS

| 设置 | 实测值 |
| --- | --- |
| Internal Order Blocks | ☑ 开，**10** |
| Swing Order Blocks | ☐ 关，**5** |
| Order Block Filter | **Atr** |
| Order Block Mitigation | **High/Low** |
| Internal Bullish OB / Internal Bearish OB / Bullish OB / Bearish OB | 四个颜色（蓝 / 红 / 蓝 / 红） |

### 1.5 EQH/EQL

| 设置 | 实测值 |
| --- | --- |
| Equal High/Low | ☑ 开 |
| Bars Confirmation | **3** |
| Threshold | **0.1** |
| Label Size | **tiny** |

### 1.6 FAIR VALUE GAPS

| 设置 | 实测值 |
| --- | --- |
| Fair Value Gaps | ☑ **开** |
| Auto Threshold | ☑ 开 |
| Timeframe | **图表**（相对主图） |
| Bullish FVG / Bearish FVG | 绿色 / 红色 |
| Extend FVG | **1** |

### 1.7 HIGHs & LOWs MTF

| 设置 | 实测值 |
| --- | --- |
| Daily | ☑ 开，线型 SOLID，颜色 **蓝** |
| Weekly | ☑ 开，SOLID，蓝 |
| Monthly | ☑ 开，SOLID，蓝 |

### 1.8 PREMIUM & DISCOUNT ZONES

| 设置 | 实测值 |
| --- | --- |
| Premium/Discount Zones | ☑ **开** |
| Premium Zone | 红 |
| Equilibrium Zone | 灰 |
| Discount Zone | 青绿 |

## 2. 结论：与我们的差距（按实测值）

| 维度 | TV 实测 | 我们 | 差距 |
| --- | --- | --- | --- |
| 摆动长度 | 50 | 5 | **差 10 倍**，结构密度完全不同 |
| 蜡烛染色 | 关 | **默认开** | 我们多一层 |
| 结构线 | 内部虚线 / 摆动实线，绿红 | 无 style（宿主默认实线、紫） | 线型与配色都不同 |
| 摆动点 / 结构标签 | `HH/HL/LH/LL` + `BOS/CHoCH` | 「高/低」+「突破/反转」 | 文案语义不同 |
| 强/弱高低 | 开 | **未实现** | 缺一个整层 |
| 订单块 | 内部 10（Atr 过滤 + High/Low 缓解 + 4 个颜色 + 方框） | 单一 `maxOrderBlocks=6`、close 判定、无色带边框 | 缺过滤/缓解/分组/配色 |
| 等高等低 | 确认 3 根、阈值 0.1（0–1 归一化） | 价格百分比 0.05% | 判定尺度不同，缺少确认根数 |
| FVG | 开、Auto Threshold、Timeframe=图表、Extend=1、双色 | 开、仅 `maxFvgs=8` | 缺阈值/延伸/周期/配色 |
| 日周月高低 | 三个都开、SOLID、蓝 | 全开、金色虚线、中文 | 线型/颜色/文案不同 |
| 溢价折价 | 开、三色（红/灰/青绿） | 开、0.06 透明、无标题 | 缺标题与均衡带 |
| 样式页签 | 逐元素线宽/线型/字号 | 无 | 缺 |
| 可见范围页签 | 逐周期可见性 | 无 | 缺 |

## 3. 落地顺序（与 `TV-SMC-DIFF.md` 一致）

1. 扩参数模型：`META.params` 支持 `bool / enum(options) / color / timeframe`，宿主与前端同步；
2. 用实测值做默认：`swingsLength=50`、`Color Candles=false`、内部虚线/摆动实线、结构绿红、
   `PDH/PWH/PMH` 蓝色实线、FVG 关（默认）/阈值/延伸、EQ 3 根/0.1、OB `Atr` + `High/Low` + 方框；
3. 补功能：强/弱高低、结构方向过滤、Confluence、OB 分组、FVG 周期；
4. 补样式与可见范围两个页签（逐元素线宽/线型/字号、逐周期可见性）。
