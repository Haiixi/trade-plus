package com.tradepulse.position.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.math.BigDecimal;
import java.util.EnumMap;
import java.util.Map;

import org.junit.jupiter.api.Test;

class AllocationCalculatorTest {

    private static BigDecimal d(String value) {
        return new BigDecimal(value);
    }

    private static Map<Layer, BigDecimal> used(String core, String satellite, String reserve) {
        EnumMap<Layer, BigDecimal> map = new EnumMap<>(Layer.class);
        map.put(Layer.CORE, d(core));
        map.put(Layer.SATELLITE, d(satellite));
        map.put(Layer.RESERVE, d(reserve));
        return map;
    }

    @Test
    void defaultConfigCapsFollowDesignTable() {
        AllocationConfig config = AllocationConfig.defaults(2, RiskTier.MEDIUM);
        AllocationSnapshot snapshot = AllocationCalculator.snapshot(
                d("10000"), config, used("0", "0", "0"));

        // 中风险 2x：u_cap=40%，X_cap=0.8x → 总名义上限 8,000
        assertThat(snapshot.uCapPct()).isEqualByComparingTo("40");
        assertThat(snapshot.xCap()).isEqualByComparingTo("0.8");
        assertThat(snapshot.totalCapNotional()).isEqualByComparingTo("8000");
        assertThat(snapshot.absoluteCapNotional()).isEqualByComparingTo("20000");
        assertThat(snapshot.layerCapNotional().get(Layer.CORE)).isEqualByComparingTo("4800");
        assertThat(snapshot.layerCapNotional().get(Layer.SATELLITE)).isEqualByComparingTo("2400");
        assertThat(snapshot.layerCapNotional().get(Layer.RESERVE)).isEqualByComparingTo("800");
        assertThat(snapshot.locked()).isFalse();
    }

    @Test
    void lockWhenTotalReachesExposureCap() {
        AllocationConfig config = AllocationConfig.defaults(2, RiskTier.MEDIUM);
        AllocationSnapshot snapshot = AllocationCalculator.snapshot(
                d("10000"), config, used("4800", "2400", "800"));

        assertThat(snapshot.totalUsedNotional()).isEqualByComparingTo("8000");
        assertThat(snapshot.totalRemainingNotional()).isEqualByComparingTo("0");
        assertThat(snapshot.locked()).isTrue();
        assertThat(snapshot.lockReason()).isEqualTo("POSITION_CAP_REACHED");
        assertThat(snapshot.remainingOf(Layer.CORE)).isEqualByComparingTo("0");
    }

    @Test
    void absoluteCapReportedBeforeExposureCap() {
        AllocationConfig config = AllocationConfig.defaults(2, RiskTier.HIGH);
        // 高风险 2x：u_cap=80%，X_cap=1.6x → 总名义上限 16,000；绝对硬顶 20,000
        AllocationSnapshot snapshot = AllocationCalculator.snapshot(
                d("10000"), config, used("12000", "8000", "0"));

        assertThat(snapshot.totalCapNotional()).isEqualByComparingTo("16000");
        assertThat(snapshot.locked()).isTrue();
        assertThat(snapshot.lockReason()).isEqualTo("ABSOLUTE_CAP_EXCEEDED");
    }

    @Test
    void checkOpenRejectsLayerOverflow() {
        AllocationConfig config = AllocationConfig.defaults(2, RiskTier.MEDIUM);

        assertThat(AllocationCalculator.checkOpen(
                        d("10000"), config, used("4000", "0", "0"), Layer.CORE, d("1000")))
                .isEqualTo("LAYER_CAP_EXCEEDED");
        assertThat(AllocationCalculator.checkOpen(
                        d("10000"), config, used("4000", "0", "0"), Layer.CORE, d("800")))
                .isNull();
    }

    @Test
    void checkOpenRejectsExposureAndAbsolute() {
        AllocationConfig config = AllocationConfig.defaults(2, RiskTier.MEDIUM);

        assertThat(AllocationCalculator.checkOpen(
                        d("10000"), config, used("4800", "2400", "800"), null, d("1")))
                .isEqualTo("POSITION_CAP_REACHED");
    }

    @Test
    void configValidationRejectsIllegalRatios() {
        assertThatThrownBy(() -> new AllocationConfig(
                        d("60"), d("30"), d("20"), 2, RiskTier.MEDIUM))
                .hasMessageContaining("之和必须为 100");
        assertThatThrownBy(() -> new AllocationConfig(
                        d("40"), d("50"), d("10"), 2, RiskTier.MEDIUM))
                .hasMessageContaining("底仓比例不得低于 50%");
        assertThatThrownBy(() -> new AllocationConfig(
                        d("50"), d("45"), d("5"), 2, RiskTier.MEDIUM))
                .hasMessageContaining("卫星比例不得高于 40%");
        assertThatThrownBy(() -> new AllocationConfig(
                        d("60"), d("30"), d("10"), 11, RiskTier.MEDIUM))
                .hasMessageContaining("杠杆必须在 1–10");
    }
}
