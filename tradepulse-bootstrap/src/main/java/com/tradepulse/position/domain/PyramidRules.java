package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;

/**
 * 加仓（金字塔）规则：浮盈 ≥1R、最多 2 次、每次为前次一半、止损上移保本、
 * 加仓后总名义不破 2×权益与等级敞口上限（设计 §5.3）。
 */
public final class PyramidRules {

    public static final int MAX_ADDITIONS = 2;

    private PyramidRules() {
    }

    public record Input(
            BigDecimal equity,
            Side side,
            BigDecimal initialEntry,
            BigDecimal initialStop,
            BigDecimal currentPrice,
            BigDecimal positionQty,
            BigDecimal lastAddQty,
            int additionsCount,
            BigDecimal addQty,
            BigDecimal addEntry,
            BigDecimal stopAfter,
            RiskTier riskTier,
            int leverage) {
    }

    public record Verdict(boolean allowed, List<CheckResult> checks) {

        public boolean hasBlockingFailure() {
            return checks.stream().anyMatch(c -> !c.pass() && c.blocking());
        }
    }

    public static Verdict evaluate(Input input) {
        List<CheckResult> checks = new ArrayList<>();
        BigDecimal r = input.initialEntry().subtract(input.initialStop()).abs();
        BigDecimal profitPerUnit = input.side() == Side.LONG
                ? input.currentPrice().subtract(input.initialEntry())
                : input.initialEntry().subtract(input.currentPrice());

        boolean profitOk = r.signum() > 0 && profitPerUnit.compareTo(r) >= 0;
        checks.add(new CheckResult(
                "ADD_ON_PROFIT",
                profitOk,
                true,
                "浮盈 " + Decimals.price(profitPerUnit) + " / 1R " + Decimals.price(r)
                        + (profitOk ? " ≥ 1R" : " < 1R，未达加仓门槛")));

        boolean countOk = input.additionsCount() < MAX_ADDITIONS;
        checks.add(new CheckResult(
                "ADD_ON_COUNT",
                countOk,
                true,
                "已加仓 " + input.additionsCount() + " 次，上限 " + MAX_ADDITIONS + " 次"));

        BigDecimal base = input.lastAddQty() != null && input.lastAddQty().signum() > 0
                ? input.lastAddQty()
                : input.positionQty();
        BigDecimal maxAdd = base.divide(BigDecimal.TWO, Decimals.MC);
        boolean sizeOk = input.addQty().compareTo(maxAdd) <= 0;
        checks.add(new CheckResult(
                "ADD_ON_SIZE",
                sizeOk,
                true,
                "本次 " + Decimals.qtyText(input.addQty()) + " ≤ 前次一半 " + Decimals.qtyText(maxAdd)));

        boolean stopOk = input.side() == Side.LONG
                ? input.stopAfter().compareTo(input.initialEntry()) >= 0
                : input.stopAfter().compareTo(input.initialEntry()) <= 0;
        checks.add(new CheckResult(
                "ADD_ON_BREAKEVEN",
                stopOk,
                true,
                "加仓后止损 " + Decimals.price(input.stopAfter())
                        + (stopOk ? " 已达保本或更好" : " 未上移到保本")));

        BigDecimal totalQty = input.positionQty().add(input.addQty());
        BigDecimal totalNotional = totalQty.multiply(input.addEntry());
        BigDecimal absoluteCap = input.equity().multiply(new BigDecimal("2"));
        boolean absoluteOk = totalNotional.compareTo(absoluteCap) <= 0;
        checks.add(new CheckResult(
                "ADD_ON_ABSOLUTE_CAP",
                absoluteOk,
                true,
                "加仓后名义 " + Decimals.money(totalNotional) + (absoluteOk ? " ≤ " : " > ")
                        + "硬顶 " + Decimals.money(absoluteCap)));

        RiskTier tier = input.riskTier() == null ? RiskTier.MEDIUM : input.riskTier();
        BigDecimal exposure = totalNotional.divide(input.equity(), Decimals.MC);
        boolean exposureOk = exposure.compareTo(tier.maxExposureMultiple()) <= 0;
        checks.add(new CheckResult(
                "ADD_ON_EXPOSURE",
                exposureOk,
                true,
                "加仓后敞口 " + Decimals.multiple(exposure) + " 倍 " + (exposureOk ? "≤" : ">")
                        + " 上限 " + Decimals.multiple(tier.maxExposureMultiple()) + " 倍（" + tier.labelZh() + "）"));

        boolean allowed = checks.stream().noneMatch(c -> !c.pass() && c.blocking());
        return new Verdict(allowed, checks);
    }
}
