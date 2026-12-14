# 行情回放截图汇总（2026-12-14）

> 数据：`BINANCE:SWAP:ETH-USDT` 真实行情；回放截止时间 `2026-12-13T12:00:00Z`（界面显示 +08 时区 2026-12-13 20:00）。
> 工具：`features/261214-market-replay` 的行情回放悬浮控制条；截图由页面「截图」按钮直接导出 PNG，仅包含图表 canvas。
> 说明：这是第一批场景示例，不是策略优劣结论；asOf 之后的数据不会出现在回放会话中。
> 注意：这批图生成于对象版本历史修复之前，个别会随时间移动的标注（溢价/折价区、
> 前日/周/月高低）可能仍带会话终点几何；部署后端后需要重新导出。

## 1. ETH 15m · SMC 结构

![ETH 15m SMC](./replay-screenshots/eth-15m-smc-20261213T1200Z.png)

可见内容：

- 2026-12-12 → 12-13 的 15m 结构
- BOS / CHoCH 标注，EQH / EQL
- Premium / Equilibrium / Discount 区间
- PDH / PDL、Strong High / Strong Low
- 回放截止 20:00，最后一根已收盘 K 线为 19:45

适合场景：`T02/T03` 突破与回踩、`SMC BOS/CHoCH`、流动性池前的结构确认。

## 2. ETH 1d · SMC 结构

![ETH 1d SMC](./replay-screenshots/eth-1d-smc-20261213T1200Z.png)

可见内容：

- 2026-07 → 2026-12 的日线结构
- 多次 BOS / CHoCH、EQH / EQL
- Premium / Equilibrium / Discount
- PMH / PML、PWH / PWL、Strong High / Weak Low

适合场景：`HTF 结构偏向`、`HTF 结构点`、`溢价/折价`、`大级别流动性池`。

## 3. ETH 1d · 超级趋势特殊形态

![ETH 1d SuperTrend](./replay-screenshots/eth-1d-supertrend-20261213T1200Z.png)

可见内容：

- Supertrend 上下轨与方向翻转
- 开多 / 平多 / 开空 / 平空事件
- 趋势延续与反转的完整周期

适合场景：`趋势延续`、`趋势翻转`、`假突破/衰竭`、`纯趋势基线对照`。

## 4. ETH 1d · SMC + 超级趋势叠加

![ETH 1d SMC + SuperTrend](./replay-screenshots/eth-1d-smc-supertrend-20261213T1200Z.png)

可见内容：

- SMC 结构/区域与 Supertrend 同图
- 趋势翻转点与结构 BOS/CHoCH 的相对位置
- 溢价/折价区与趋势方向的冲突/共振

适合场景：`趋势 + SMC 结合`、`HTF 多 + LTF 结构`、`反转前结构确认`。

## 复现步骤

1. 打开 `apps/web`，进入 `/markets/crypto/BINANCE:SWAP:ETH-USDT`。
2. 选择周期（15m / 1d）。
3. 「信号策略」选择研究图层：
   - 只看 SMC：`SMC 结构`
   - 只看趋势：`超级趋势特殊形态策略`
   - 叠加：两者都选
4. 在「行情回放」里填截止时间，例如 `2026-12-13T20:00`（本地时区）。
5. 点击「开始回放」。
6. 用 `◀ / ▶` 单步、`播放` 连续推进、`速度` 调整节奏。
7. 点击「截图」下载 PNG；文件名格式：
   `tradepulse-replay-<instrument>-<interval>-<asOf>.png`
8. 点击「退出回放」恢复实时行情。

## 后续场景扩展

建议按同一流程补：

- ETH 15m：15m SMC 突破回踩、OB 首次触及、FVG 回补
- ETH 1h：HTF 多 + LTF 空冲突、MTF_PERMISSION 否决
- BTC 1d：趋势翻转失败、区间上下沿
- 每个场景固定一个 asOf，截图文件名直接作为场景索引

当前截图只覆盖“结构总览 + 趋势总览 + 叠加总览”，后续可以按场景目录逐条补图。
