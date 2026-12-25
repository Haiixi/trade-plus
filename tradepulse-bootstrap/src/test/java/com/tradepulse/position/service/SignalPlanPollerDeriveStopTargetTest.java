package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.util.function.Supplier;

import org.junit.jupiter.api.Test;

import com.tradepulse.position.domain.Period;
import com.tradepulse.position.domain.Side;

/**
 * {@link SignalPlanPoller#deriveStopTargetPure} 纯计算单测（2026-12-07 止盈取整方向修复）：
 * 入场价 / 止损价先取整到 8 位小数，再从取整后的两者推止盈，止盈按远离入场价的方向取整
 * （做多向上 / 做空向下）——保证「盈利距离 ÷ 止损距离 ≥ 周期最小盈亏比」在取整后仍精确成立。
 * 旧实现先用未取整的止损距离推止盈、再各自四舍五入，取整后的盈亏比有一半概率略低于下限，
 * 信号计划被 RR_MIN 拦成影子单（端到端自动下单时灵时不灵）。
 */
class SignalPlanPollerDeriveStopTargetTest {

    private static final Supplier<BigDecimal> NO_ATR = () -> null;

    @Test
    void payloadStopAndTargetAreHonored() {
        BigDecimal entry = new BigDecimal("100.123456789012");
        SignalPlanPoller.StopTarget derived = SignalPlanPoller.deriveStopTargetPure(
                Side.LONG,
                entry,
                new BigDecimal("90.987654321"),
                null, null,
                new BigDecimal("130.5"),
                Period.INTRADAY,
                NO_ATR);

        assertThat(derived).isNotNull();
        // 止损取整到 8 位小数（HALF_UP）
        assertThat(derived.stop()).isEqualByComparingTo("90.98765432");
        assertThat(derived.stop().scale()).isLessThanOrEqualTo(8);
        // payload 自带且在盈利一侧的止盈保持原样（不重新推导、不做方向取整）
        assertThat(derived.target()).isEqualByComparingTo("130.5");
        assertThat(derived.atr()).isNull();
    }

    @Test
    void wrongSidePayloadTargetIsReDerivedFromRoundedPrices() {
        // SHORT：止盈 205 在亏损一侧 → 用取整后的入场价 / 止损价重推：200 − 10×2.0 = 180（向下取整）
        BigDecimal entry = new BigDecimal("200");
        SignalPlanPoller.StopTarget derived = SignalPlanPoller.deriveStopTargetPure(
                Side.SHORT,
                entry,
                new BigDecimal("210"),
                null, null,
                new BigDecimal("205"),
                Period.INTRADAY,
                NO_ATR);

        assertThat(derived).isNotNull();
        assertThat(derived.stop()).isEqualByComparingTo("210.00000000");
        assertThat(derived.target()).isEqualByComparingTo("180");
        assertThat(derived.target().scale()).isLessThanOrEqualTo(8);
        assertThat(profitDistance(Side.SHORT, entry, derived))
                .isGreaterThanOrEqualTo(stopDistance(Side.SHORT, entry, derived)
                        .multiply(Period.INTRADAY.minRewardRisk()));
    }

    /** 确定性回归样本：ATR 回退推导的止损带十几位小数，止盈必须从取整后的价格推出。 */
    @Test
    void atrFallbackUsesRoundedEntryAndStop() {
        BigDecimal entry = new BigDecimal("103.5276913");
        BigDecimal atr = new BigDecimal("1.23456789");
        SignalPlanPoller.StopTarget derived = SignalPlanPoller.deriveStopTargetPure(
                Side.LONG, entry, null, null, null, null,
                Period.INTRADAY, () -> atr);

        assertThat(derived).isNotNull();
        // stop = 103.5276913 − 1.23456789×1.25 = 101.9844814375 → 8 位 HALF_UP
        assertThat(derived.stop()).isEqualByComparingTo("101.98448144");
        assertThat(derived.atr()).isEqualByComparingTo(atr);
        // target = 取整后 entry + 取整后止损距离 × 2.0（INTRADAY 最小盈亏比），精确相等
        assertThat(derived.target()).isEqualByComparingTo("106.61411102");
        assertThat(profitDistance(Side.LONG, entry, derived))
                .isEqualByComparingTo(stopDistance(Side.LONG, entry, derived)
                        .multiply(Period.INTRADAY.minRewardRisk()));
    }

    /** 无法确定止损（payload 止损 / 区间沿不可用且 ATR 为 null）→ 返回 null。 */
    @Test
    void returnsNullWhenStopCannotBeDerived() {
        assertThat(SignalPlanPoller.deriveStopTargetPure(
                Side.LONG, new BigDecimal("100"), null, null, null, null, Period.INTRADAY, NO_ATR))
                .isNull();
    }

    /**
     * 性质测试：线性同余发生器生成 2000 组（入场价, ATR），覆盖做多 / 做空 × 四个周期档。
     * 不变式（BigDecimal 精确断言，整数乘法无除法舍入）：
     * 盈利距离 ≥ 止损距离 × 周期最小盈亏比，价格 ≤ 8 位小数，止损严格在亏损一侧。
     */
    @Test
    void derivedTargetAlwaysMeetsMinRewardRiskAfterRounding() {
        Period[] periods = Period.values();
        long seed = 20261207L;
        for (int i = 0; i < 2000; i++) {
            seed = lcg(seed);
            long seed2 = lcg(seed);
            Side side = i % 2 == 0 ? Side.LONG : Side.SHORT;
            Period period = periods[(i / 2) % periods.length];
            // 入场价 ∈ [10, 1010)，6 位小数；ATR = 入场价 × (0, 5%]——保证推导出的止损为正、
            // 且「入场 − 止损距离 × 最小盈亏比」恒为正（止盈不会越过 0）
            BigDecimal entry = BigDecimal.valueOf(10_000_000L + seed % 1_000_000_000L, 6);
            BigDecimal atr = entry.multiply(BigDecimal.valueOf(1L + seed2 % 50_000L, 6));

            SignalPlanPoller.StopTarget derived = SignalPlanPoller.deriveStopTargetPure(
                    side, entry, null, null, null, null, period, () -> atr);

            String sample = "sample#" + i + " side=" + side + " period=" + period
                    + " entry=" + entry.toPlainString() + " atr=" + atr.toPlainString();
            assertThat(derived).as(sample).isNotNull();
            assertThat(derived.stop().scale()).as(sample).isLessThanOrEqualTo(8);
            assertThat(derived.target().scale()).as(sample).isLessThanOrEqualTo(8);
            assertThat(derived.target().signum()).as(sample).isPositive();
            BigDecimal entryRounded = entry.setScale(8);
            if (side == Side.LONG) {
                assertThat(derived.stop()).as(sample).isLessThan(entryRounded);
            } else {
                assertThat(derived.stop()).as(sample).isGreaterThan(entryRounded);
            }
            BigDecimal profit = profitDistance(side, entryRounded, derived);
            BigDecimal floor = stopDistance(side, entryRounded, derived).multiply(period.minRewardRisk());
            assertThat(profit).as(sample).isGreaterThanOrEqualTo(floor);
        }
    }

    /** 线性同余发生器（glibc rand 风格，31 位）。 */
    private static long lcg(long s) {
        return (s * 1103515245L + 12345L) & 0x7fffffffL;
    }

    private static BigDecimal profitDistance(Side side, BigDecimal entry, SignalPlanPoller.StopTarget derived) {
        return side == Side.LONG
                ? derived.target().subtract(entry)
                : entry.subtract(derived.target());
    }

    private static BigDecimal stopDistance(Side side, BigDecimal entry, SignalPlanPoller.StopTarget derived) {
        return side == Side.LONG
                ? entry.subtract(derived.stop())
                : derived.stop().subtract(entry);
    }
}
