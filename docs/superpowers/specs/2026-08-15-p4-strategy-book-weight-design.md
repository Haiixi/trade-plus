# TradePulse：StrategyBook WEIGHT 融合

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [PRIORITY fusion](2026-08-15-p4-strategy-book-fusion-design.md)  
**API：** 无新 HTTP（worker）

## Goals

- `fusionPolicy=WEIGHT`：对同一 instrument+interval+bar_time，将成员信号映射为分数（BUY=+1, SELL=-1, Flat/其他=0），乘 `weight` 求和。
- 若加权和 > 阈值（默认 `0`，可用 `FUSION_WEIGHT_THRESHOLD`）→ BUY；< -阈值 → SELL；否则不写融合信号。
- 写出规则同 PRIORITY：`book_id` 设、`strategy_id` NULL、payload 含 `source=FUSION`、`fusionPolicy=WEIGHT`、`score`。

## Non-goals

- VOTE / SAME_DIRECTION_SUM / CONFLICT_DROP
- 动态权重学习

## Acceptance

- [x] WEIGHT 路径实现 + 单测（同向加权、对冲抵消不写）
- [x] PRIORITY 回归仍绿
