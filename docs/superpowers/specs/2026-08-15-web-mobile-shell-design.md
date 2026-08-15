# TradePulse：前端手机适配与壳层矫正

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** web shell  
**API：** 无

## Goals

1. ≤820px：侧栏改为**抽屉**（汉堡打开）；**底栏**保留行情/自选/模拟盘/任务/账户。
2. 窄屏保留市场切换；不再隐藏头像入口（底栏已有账户则头像可保留）。
3. 修复 Paper「新建账户」弹窗缺 `is-open`。
4. 统一 `index.css` / `quant-platform.css` 冲突断点；safe-area + `100dvh`；Books 用 `data-table`。
5. `.panel-head` wrap、`.field-span-2`、`.panel-subtitle`；表格横向滚动保底。

## Non-goals

- 全站卡片化重做、Capacitor 原生插件、暗色主题
