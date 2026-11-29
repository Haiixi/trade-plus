package com.tradepulse.position.domain;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;

import org.junit.jupiter.api.Test;

class PositionCalculatorTest {

    private static BigDecimal d(String value) {
        return new BigDecimal(value);
    }

    private static SizingInput.Builder base() {
        return SizingInput.builder()
                .instrumentId("ETH-USDT")
                .equity(d("10000"))
                .leverage(2)
                .period(Period.INTRADAY)
                .riskTier(RiskTier.MEDIUM);
    }

    @Test
    void priceModeFollowsRiskBudgetFormula() {
        Calculation c = PositionCalculator.calculate(base()
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("2000"))
                .stop(d("1900"))
                .target(d("2250"))
                .build());

        SizingResult r = c.result();
        assertThat(r.riskBudget()).isEqualByComparingTo("200");
        assertThat(r.stopDistance()).isEqualByComparingTo("100");
        assertThat(r.theoreticalQty()).isEqualByComparingTo("2");
        assertThat(r.qty()).isEqualByComparingTo("2");
        assertThat(r.notional()).isEqualByComparingTo("4000");
        assertThat(r.margin()).isEqualByComparingTo("2000");
        assertThat(r.marginUsagePct()).isEqualByComparingTo("20");
        assertThat(r.exposureMultiple()).isEqualByComparingTo("0.4");
        assertThat(r.rr()).isEqualByComparingTo("2.5");
        assertThat(r.converged()).isFalse();
        assertThat(c.verdict().allowed()).isTrue();
        assertThat(check(c, "LIQ_BUFFER").pass()).isTrue();
        assertThat(check(c, "RISK_TIER_MATCH").pass()).isTrue();
        assertThat(check(c, "RR_MIN").pass()).isTrue();
    }

    @Test
    void narrowZoneConvergesToMarginCap() {
        Calculation c = PositionCalculator.calculate(base()
                .side(Side.LONG)
                .stopMode(StopMode.ZONE)
                .entry(d("1895"))
                .zone(d("1900"), d("1880"))
                .atr(d("30"))
                .build());

        SizingResult r = c.result();
        // 理论 8.7 手 → 占用 82.5% > 40% 上限 → 收敛到约 4.22 手
        assertThat(r.theoreticalQty()).isGreaterThan(d("8"));
        assertThat(r.converged()).isTrue();
        assertThat(r.convergeReason()).isEqualTo("MARGIN_CAP");
        assertThat(r.marginUsagePct()).isLessThanOrEqualTo(d("40"));
        assertThat(r.qty()).isBetween(d("4.2"), d("4.25"));
        assertThat(r.riskPct()).isLessThan(d("2"));
        assertThat(c.verdict().allowed()).isTrue();
        assertThat(check(c, "MARGIN_CAP").detail()).contains("收敛");
    }

    @Test
    void wideZoneFailsMinNotional() {
        Calculation c = PositionCalculator.calculate(base()
                .side(Side.LONG)
                .stopMode(StopMode.ZONE)
                .entry(d("1895"))
                .zone(d("1900"), d("1660"))
                .atr(d("30"))
                .minNotional(d("2000"))
                .build());

        // 区域高 240 → buffer max(7.5, 24)=24 → 止损 1636，距离 259 → 手数约 0.77，名义约 1,460
        assertThat(c.result().notional()).isLessThan(d("2000"));
        assertThat(check(c, "MIN_NOTIONAL").pass()).isFalse();
        assertThat(c.verdict().allowed()).isFalse();
    }

    @Test
    void liquidationBufferBlocksTooWideStop() {
        Calculation c = PositionCalculator.calculate(base()
                .leverage(10)
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("2000"))
                .stop(d("1700"))
                .build());

        // L=10 时强平缓冲约 5.7%，止损 15% 必须硬拦截
        assertThat(check(c, "LIQ_BUFFER").pass()).isFalse();
        assertThat(check(c, "LIQ_BUFFER").blocking()).isTrue();
        assertThat(c.verdict().allowed()).isFalse();
    }

    @Test
    void rewardRiskFloorBlocksTooNearTarget() {
        Calculation c = PositionCalculator.calculate(base()
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("2000"))
                .stop(d("1900"))
                .target(d("2050"))
                .build());

        assertThat(check(c, "RR_MIN").pass()).isFalse();
        assertThat(c.verdict().allowed()).isFalse();
    }

    @Test
    void entryOutsideZoneOnlyWarns() {
        Calculation c = PositionCalculator.calculate(base()
                .side(Side.LONG)
                .stopMode(StopMode.ZONE)
                .entry(d("1960"))
                .zone(d("1900"), d("1880"))
                .atr(d("30"))
                .target(d("2135"))
                .build());

        CheckResult outside = check(c, "ENTRY_OUTSIDE_ZONE");
        assertThat(outside.pass()).isFalse();
        assertThat(outside.blocking()).isFalse();
        // 警告不拦截
        assertThat(c.verdict().allowed()).isTrue();
    }

    @Test
    void stopDistanceDeviationWarnsWhenAtrGiven() {
        Calculation c = PositionCalculator.calculate(base()
                .period(Period.SCALP)
                .side(Side.LONG)
                .stopMode(StopMode.ZONE)
                .entry(d("1895"))
                .zone(d("1900"), d("1880"))
                .atr(d("5"))
                .build());

        // SCALP 基准 0.5–1.0×ATR(5)/1895 ≈ 0.13%–0.26%，实际 1.19% 明显偏离
        CheckResult deviation = check(c, "STOP_DISTANCE_DEVIATION");
        assertThat(deviation.pass()).isFalse();
        assertThat(deviation.blocking()).isFalse();
    }

    @Test
    void quantityRoundsDownToStep() {
        Calculation c = PositionCalculator.calculate(base()
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("2000"))
                .stop(d("1900"))
                .qtyStep(d("0.1"))
                .build());

        assertThat(c.result().qty()).isEqualByComparingTo("2.0");
        assertThat(c.result().qty().scale()).isLessThanOrEqualTo(Decimals.SCALE_QTY);
    }

    @Test
    void uCapMatchesDesignTable() {
        assertThat(PositionSizer.uCap(RiskTier.HIGH, d("2"))).isEqualByComparingTo("0.8");
        assertThat(PositionSizer.uCap(RiskTier.HIGH, d("3")))
                .isCloseTo(d("0.5333333"), org.assertj.core.data.Offset.offset(d("0.0000001")));
        assertThat(PositionSizer.uCap(RiskTier.HIGH, d("5"))).isEqualByComparingTo("0.32");
        assertThat(PositionSizer.uCap(RiskTier.HIGH, d("10"))).isEqualByComparingTo("0.16");
        assertThat(PositionSizer.uCap(RiskTier.MEDIUM, d("2"))).isEqualByComparingTo("0.4");
    }

    private static CheckResult check(Calculation c, String code) {
        return c.verdict().checks().stream()
                .filter(ch -> ch.code().equals(code))
                .findFirst()
                .orElseThrow(() -> new AssertionError("缺少校验项 " + code));
    }
}
