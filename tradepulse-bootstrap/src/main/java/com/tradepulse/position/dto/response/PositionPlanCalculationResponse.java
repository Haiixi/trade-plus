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
            String buffer,
            /** 实际使用的每边手续费率（请求显式值 → 账户费率 → 默认 0.0005），A02。 */
            String feeRate) {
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

    public record VerdictView(
            boolean allowed,
            List<CheckView> checks,
            List<String> suggestions,
            List<AdjustmentView> adjustments) {
    }

    /**
     * 结构化调整建议（需求 §16.5）：{@code kind} 为 {@code LEVERAGE}（value 是 1–10 的
     * 整数字符串，前端直接替换杠杆）/ {@code STOP} / {@code TARGET}（value 是价格字符串，
     * 前端直接替换止损 / 止盈输入框）；{@code check} 为产生该建议的检查码。
     * 每种 kind 至多一条；每条未通过的检查要么有结构化建议、要么在 suggestions 里有一条文字建议。
     */
    public record AdjustmentView(String kind, String check, String value) {
    }

    public record CheckView(String code, boolean pass, boolean blocking, String detail) {
    }
}
