package com.tradepulse.position.domain;

import java.math.BigDecimal;

/** 仓位计算结果（设计 §5.1 十二条公式的产物）。 */
public record SizingResult(
        BigDecimal riskBudget,
        BigDecimal riskPct,
        BigDecimal stopDistance,
        BigDecimal stopPct,
        BigDecimal theoreticalQty,
        BigDecimal qty,
        BigDecimal notional,
        BigDecimal margin,
        BigDecimal marginUsagePct,
        BigDecimal exposureMultiple,
        BigDecimal uCapPct,
        BigDecimal xCap,
        BigDecimal rr,
        BigDecimal fees,
        BigDecimal expectedProfit,
        BigDecimal expectedLoss,
        boolean converged,
        String convergeReason) {
}
