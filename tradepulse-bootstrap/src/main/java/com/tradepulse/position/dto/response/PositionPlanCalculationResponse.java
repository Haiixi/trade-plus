package com.tradepulse.position.dto.response;

import java.util.List;

/** 仓位计算结果响应（设计 API §1.1）。 */
public record PositionPlanCalculationResponse(InputEcho input, Computed computed, VerdictView verdict) {

    public record InputEcho(
            String instrumentId,
            String equity,
            Integer leverage,
            String riskLevel,
            String period,
            String side,
            String stopMode,
            String entry,
            String stop,
            String target,
            String zoneTop,
            String zoneBottom,
            String buffer) {
    }

    public record Computed(
            String riskBudget,
            String riskPct,
            String stopDistance,
            String stopPct,
            String theoreticalQty,
            String qty,
            String notional,
            String margin,
            String marginUsagePct,
            String exposureMultiple,
            String uCapPct,
            String xCap,
            String rr,
            String fees,
            String expectedProfit,
            String expectedLoss,
            boolean converged,
            String convergeReason) {
    }

    public record VerdictView(boolean allowed, List<CheckView> checks, List<String> suggestions) {
    }

    public record CheckView(String code, boolean pass, boolean blocking, String detail) {
    }
}
