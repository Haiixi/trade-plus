package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.math.RoundingMode;

/**
 * 风险预算驱动的仓位计算（设计 §5.1）。
 *
 * <p>顺序：先定这笔最多亏多少，再由止损距离反推手数，最后按保证金/敞口上限二次收敛。
 * 所有金额与价格使用 {@link BigDecimal}，不参与浮点运算。
 */
public final class PositionSizer {

    /** 强平缓冲安全系数（设计 §5.1 第 12 步）。 */
    private static final BigDecimal LIQ_SAFETY = new BigDecimal("0.6");
    /** 账户级强平安全距离 D_safe：要求能扛 50% 逆向波动。 */
    private static final BigDecimal D_SAFE = new BigDecimal("0.50");
    /** 更保守的安全系数：日常只用 80% 额度。 */
    private static final BigDecimal SAFETY_FACTOR = new BigDecimal("0.80");

    private PositionSizer() {
    }

    public static SizingResult compute(SizingInput input, ResolvedStop resolved) {
        BigDecimal equity = requirePositive(input.equity(), "equity");
        BigDecimal entry = requirePositive(input.entry(), "entry");
        if (input.leverage() < 1 || input.leverage() > 10) {
            throw new IllegalArgumentException("杠杆必须在 1–10 之间");
        }
        RiskTier tier = input.riskTier() == null ? RiskTier.MEDIUM : input.riskTier();
        Period period = input.period() == null ? Period.INTRADAY : input.period();
        BigDecimal leverage = BigDecimal.valueOf(input.leverage());

        BigDecimal riskPct = (input.riskPctOverride() == null ? period.riskPct() : input.riskPctOverride())
                    .min(tier.maxRiskPct());
        BigDecimal riskBudget = equity.multiply(riskPct).divide(Decimals.HUNDRED, Decimals.MC);

        BigDecimal distance = resolved.distance();
        BigDecimal stopPct = resolved.distancePct();
        BigDecimal theoreticalQty = riskBudget.divide(distance, Decimals.MC);

        BigDecimal uCap = uCap(tier, leverage);
        BigDecimal xCap = leverage.multiply(uCap);

        BigDecimal qty = roundDownQty(theoreticalQty, input.qtyStep());
        boolean converged = false;
        String reason = null;

        BigDecimal notional = qty.multiply(entry);
        BigDecimal margin = notional.divide(leverage, Decimals.MC);
        BigDecimal usage = margin.divide(equity, Decimals.MC);

        if (usage.compareTo(uCap) > 0) {
            BigDecimal qtyCap = equity.multiply(uCap).multiply(leverage)
                    .divide(entry, Decimals.MC);
            qty = roundDownQty(qtyCap.min(qty), input.qtyStep());
            converged = true;
            reason = "MARGIN_CAP";
            notional = qty.multiply(entry);
            margin = notional.divide(leverage, Decimals.MC);
            usage = margin.divide(equity, Decimals.MC);
        }

        BigDecimal actualRiskPct = qty.multiply(distance).divide(equity, Decimals.MC)
                .multiply(Decimals.HUNDRED);
        BigDecimal exposure = notional.divide(equity, Decimals.MC);
        BigDecimal rr = null;
        BigDecimal fees = BigDecimal.ZERO;
        BigDecimal expectedProfit = null;
        BigDecimal expectedLoss;
        BigDecimal feeRate = input.feeRateOr();

        if (input.hasTarget()) {
            BigDecimal reward = input.target().subtract(entry).abs();
            rr = reward.divide(distance, Decimals.MC);
            BigDecimal exitNotional = qty.multiply(input.target());
            fees = notional.add(exitNotional).multiply(feeRate);
            expectedProfit = qty.multiply(reward).subtract(fees);
        } else {
            fees = notional.multiply(feeRate).multiply(BigDecimal.TWO);
        }
        expectedLoss = qty.multiply(distance).add(fees);

        return new SizingResult(
                riskBudget,
                actualRiskPct,
                distance,
                stopPct,
                theoreticalQty,
                qty,
                notional,
                margin,
                usage.multiply(Decimals.HUNDRED),
                exposure,
                uCap.multiply(Decimals.HUNDRED),
                xCap,
                rr,
                fees,
                expectedProfit,
                expectedLoss,
                converged,
                reason);
    }

    /** u_cap = min(u_tier, 1 / (L × D_safe)) × safety_factor。 */
    public static BigDecimal uCap(RiskTier tier, BigDecimal leverage) {
        BigDecimal bufferBound = BigDecimal.ONE
                .divide(leverage.multiply(D_SAFE), Decimals.MC);
        return tier.maxMarginUsage().min(bufferBound).multiply(SAFETY_FACTOR);
    }

    /** 强平距离上限：止损幅度必须显著小于 (1/L − 维持保证金率)。 */
    public static BigDecimal maxStopPct(BigDecimal leverage, BigDecimal maintenanceMarginRate) {
        BigDecimal bound = BigDecimal.ONE.divide(leverage, Decimals.MC)
                .subtract(maintenanceMarginRate)
                .multiply(LIQ_SAFETY);
        return bound.multiply(Decimals.HUNDRED);
    }

    private static BigDecimal roundDownQty(BigDecimal qty, BigDecimal step) {
        if (qty.signum() <= 0) {
            return BigDecimal.ZERO;
        }
        BigDecimal value = qty.setScale(Decimals.SCALE_QTY, RoundingMode.DOWN);
        if (step != null && step.signum() > 0) {
            value = value.divide(step, 0, RoundingMode.DOWN).multiply(step)
                    .setScale(Decimals.SCALE_QTY, RoundingMode.DOWN);
        }
        return value;
    }

    private static BigDecimal requirePositive(BigDecimal value, String name) {
        if (value == null || value.signum() <= 0) {
            throw new IllegalArgumentException(name + " 必须为正");
        }
        return value;
    }
}
