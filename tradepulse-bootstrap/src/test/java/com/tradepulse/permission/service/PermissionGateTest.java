package com.tradepulse.permission.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.Test;

import com.tradepulse.permission.domain.PermissionPayload;
import com.tradepulse.position.domain.Side;

/** B31/B32：权限闸门纯判定 + 旧信号兼容。 */
class PermissionGateTest {

    private final PermissionGate gate = new PermissionGate();

    @Test
    void nullPermissionAlwaysAllowsLegacySignals() {
        PermissionGate.Decision decision = gate.evaluate(null, Side.LONG);
        assertThat(decision.allowed()).isTrue();
        assertThat(decision.sizeMultiplier()).isEqualByComparingTo(BigDecimal.ONE);
    }

    @Test
    void vetoLongBlocksLongButAllowsShort() {
        PermissionPayload payload = payload("VETO_LONG", false, true, "1", "HTF 空结构点");
        PermissionGate.Decision longDecision = gate.evaluate(payload, Side.LONG);
        PermissionGate.Decision shortDecision = gate.evaluate(payload, Side.SHORT);
        assertThat(longDecision.allowed()).isFalse();
        assertThat(longDecision.code()).isEqualTo("DIRECTION_VETOED");
        assertThat(shortDecision.allowed()).isTrue();
    }

    @Test
    void observeAndZeroMultiplierAreRejected() {
        PermissionPayload observe = payload("OBSERVE", false, false, "0", "只观察");
        assertThat(gate.evaluate(observe, Side.LONG).allowed()).isFalse();
        assertThat(gate.evaluate(observe, Side.LONG).code()).isEqualTo("MTF_PERMISSION");

        PermissionPayload half = payload("BOTH_REDUCED", true, true, "0.5", "区间半仓");
        PermissionGate.Decision decision = gate.evaluate(half, Side.LONG);
        assertThat(decision.allowed()).isTrue();
        assertThat(decision.sizeMultiplier()).isEqualByComparingTo(new BigDecimal("0.5"));
    }

    @Test
    void payloadParsingSupportsCamelCaseAndIgnoresUnknownPermission() {
        PermissionPayload payload = PermissionPayload.from(Map.of(
                "permission",
                Map.of("state", "range_bound", "allowLong", true, "allowShort", false,
                        "sizeMultiplier", "0.5", "reason", "区间下沿",
                        "checks", List.of(Map.of("rule", "R8")))));
        assertThat(payload).isNotNull();
        assertThat(payload.state()).isEqualTo("RANGE_BOUND");
        assertThat(payload.allows(true)).isTrue();
        assertThat(payload.allows(false)).isFalse();
        assertThat(payload.sizeMultiplier()).isEqualByComparingTo(new BigDecimal("0.5"));

        assertThat(PermissionPayload.from(Map.of("permission", Map.of("state", "NOPE")))).isNull();
        assertThat(PermissionPayload.from(Map.of())).isNull();
    }

    private static PermissionPayload payload(
            String state, boolean allowLong, boolean allowShort, String size, String reason) {
        return new PermissionPayload(
                state, allowLong, allowShort, new BigDecimal(size), reason, List.of());
    }
}
