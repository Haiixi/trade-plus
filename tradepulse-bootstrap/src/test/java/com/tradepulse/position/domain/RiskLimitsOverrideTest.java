package com.tradepulse.position.domain;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.Test;

/** 限额覆盖只能更严的校验规则（设计 §6）：放宽任何一档都拒绝。 */
class RiskLimitsOverrideTest {

    private static final RiskLimits PARENT = RiskLimits.defaults();

    @Test
    void stricterOverridePasses() {
        List<String> violations = PARENT.validateOverrides(Map.of(
                RiskLimits.MAX_RISK_PCT, TieredLimit.of("1", "2", "4", "REJECT"),
                RiskLimits.MAX_ORDERS_PER_DAY, TieredLimit.of("3", "10", "40", "REJECT")));

        assertThat(violations).isEmpty();
    }

    @Test
    void looseningAnyTierIsRejected() {
        // high 6 > 上级 5
        List<String> violations = PARENT.validateOverrides(Map.of(
                RiskLimits.MAX_RISK_PCT, TieredLimit.of("1", "2", "6", "REJECT")));

        assertThat(violations).hasSize(1);
        assertThat(violations.get(0))
                .contains("maxRiskPct").contains("HIGH").contains("6").contains("5");
        // medium 放宽同样拒绝
        assertThat(PARENT.validateOverrides(Map.of(
                RiskLimits.MAX_ORDER_NOTIONAL_MULTIPLE, TieredLimit.of("0.5", "1.5", "2.0", "REJECT"))))
                .anyMatch(msg -> msg.contains("MEDIUM") && msg.contains("1.5"));
    }

    @Test
    void mergedParentActsAsCeiling() {
        // ACCOUNT 覆盖的上级是「系统默认 ← 用户覆盖」合并结果：用户把 high 收到 4，账户就不能再给 5
        RiskLimits parent = RiskLimits.defaults().merge(new RiskLimits(Map.of(
                RiskLimits.MAX_RISK_PCT, TieredLimit.of("1", "2", "4", "REJECT"))));

        assertThat(parent.validateOverrides(Map.of(
                RiskLimits.MAX_RISK_PCT, TieredLimit.of("1", "2", "5", "REJECT")))).isNotEmpty();
        assertThat(parent.validateOverrides(Map.of(
                RiskLimits.MAX_RISK_PCT, TieredLimit.of("1", "2", "4", "REJECT")))).isEmpty();
    }

    @Test
    void tierOrderAndPositiveViolationsRejected() {
        // 档位顺序错误：low > medium
        assertThat(PARENT.validateOverrides(Map.of(
                RiskLimits.MAX_ORDERS_PER_DAY, TieredLimit.of("5", "3", "10", "REJECT"))))
                .anyMatch(msg -> msg.contains("档位顺序错误"));
        // 非正数
        assertThat(PARENT.validateOverrides(Map.of(
                RiskLimits.MAX_RISK_PCT, TieredLimit.of("-1", "2", "3", "REJECT"))))
                .anyMatch(msg -> msg.contains("必须为正数"));
    }

    @Test
    void weakenedActionIsRejected() {
        // 上级 DAILY_LOSS_PCT 的动作是 KILL_SWITCH，覆盖成 REJECT 视为放宽
        List<String> violations = PARENT.validateOverrides(Map.of(
                RiskLimits.DAILY_LOSS_PCT, TieredLimit.of("2", "4", "8", "REJECT")));

        assertThat(violations).hasSize(1);
        assertThat(violations.get(0)).contains("action").contains("KILL_SWITCH");
    }

    @Test
    void unknownKeyIsRejected() {
        assertThat(PARENT.validateOverrides(Map.of("unknownKey", TieredLimit.of("1", "1", "1", "REJECT"))))
                .anyMatch(msg -> msg.contains("不是已知的限额键"));
    }
}
