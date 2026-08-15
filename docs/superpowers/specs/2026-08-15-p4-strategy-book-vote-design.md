# TradePulse：VOTE / CONFLICT_DROP 融合

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [PRIORITY](2026-08-15-p4-strategy-book-fusion-design.md)、[WEIGHT](2026-08-15-p4-strategy-book-weight-design.md)  
**API：** [2026-08-15-p4-strategy-book-vote-api](../api/2026-08-15-p4-strategy-book-vote-api.md)

## Goals

在既有 `fusion_engine` 中实现：

### VOTE
- 成员信号 BUY/SELL 计一票（Flat 不计）。
- 多数方向胜出；平票不写融合信号。
- payload：`fusionPolicy=VOTE`, `buyVotes`, `sellVotes`。

### CONFLICT_DROP
- 若存在至少一个 BUY **且** 至少一个 SELL → **不写**（冲突丢弃）。
- 若仅同向（可多个）→ 写出该方向。
- payload：`fusionPolicy=CONFLICT_DROP`。

### SAME_DIRECTION_SUM（本刀一并做完枚举缺口）
- 仅统计同向：若全员同向（忽略 Flat），写出该方向；若出现反向 → 不写（与 CONFLICT_DROP 类似但要求「无反向」且至少一票；若混 Flat+单向仍写出）。
- 若既有 BUY 又有 SELL → 不写。

保留 PRIORITY / WEIGHT 行为不变。

## Non-goals

- 加权投票、前端策略说明大改（Books 下拉若已有枚举则可见）

## Acceptance

- [x] 三政策单测 + 全 fusion 回归绿
- [x] 未实现政策不再出现（或仅日志）
