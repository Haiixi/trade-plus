package com.tradepulse.position.dto.response;

import java.math.BigDecimal;
import java.util.List;

/** 影子订单视图与汇总（需求 §15.3 Q7：假设仓位统计，不影响真实持仓）。 */
public final class ShadowOrderViews {

    private ShadowOrderViews() {
    }

    public record ShadowOrderItem(
            String publicId,
            Long signalId,
            Long planId,
            String instrumentId,
            String barInterval,
            String period,
            String side,
            String entryPrice,
            String stopPrice,
            String targetPrice,
            String quantity,
            String notional,
            String reason,
            String reasonDetail,
            String status,
            String openedAt,
            String closePrice,
            String closedAt,
            String closeReason,
            String pnl,
            String returnPct) {
    }

    /** 汇总：open/closed 计数、胜负与假设盈亏（REPLACED 不计入胜负与盈亏）。 */
    public record Summary(
            long open,
            long closed,
            long wins,
            long losses,
            String winRate,
            String totalPnl,
            String avgReturnPct) {
    }

    public record ShadowOrderList(
            List<ShadowOrderItem> items,
            int page,
            int size,
            long total,
            Summary summary) {
    }
}
