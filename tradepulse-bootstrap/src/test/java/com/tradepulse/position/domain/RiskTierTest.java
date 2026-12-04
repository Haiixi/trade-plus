package com.tradepulse.position.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import org.junit.jupiter.api.Test;

/** 生效等级的纯函数规则（设计 §6）：账户上限取严、请求等级更宽被拒、更严被采纳。 */
class RiskTierTest {

    @Test
    void accountCapTightensComputedTier() {
        assertThat(RiskTier.effective(RiskTier.HIGH, RiskTier.LOW, null)).isEqualTo(RiskTier.LOW);
        assertThat(RiskTier.effective(RiskTier.LOW, RiskTier.MEDIUM, null)).isEqualTo(RiskTier.LOW);
        // 上限比计算等级宽时不放松
        assertThat(RiskTier.effective(RiskTier.MEDIUM, RiskTier.HIGH, null)).isEqualTo(RiskTier.MEDIUM);
    }

    @Test
    void requestStricterAdoptedWiderRejected() {
        // 请求更严：生效等级取请求
        assertThat(RiskTier.effective(RiskTier.MEDIUM, RiskTier.HIGH, RiskTier.LOW))
                .isEqualTo(RiskTier.LOW);
        // 请求合法（不宽于计算等级）但宽于账户上限：账户上限仍然生效
        assertThat(RiskTier.effective(RiskTier.LOW, RiskTier.LOW, RiskTier.MEDIUM))
                .isEqualTo(RiskTier.LOW);
    }

    @Test
    void parseRequestedAllowsOmission() {
        assertThat(RiskTier.parseRequested(null, RiskTier.MEDIUM)).isNull();
        assertThat(RiskTier.parseRequested("  ", RiskTier.MEDIUM)).isNull();
    }

    @Test
    void parseRequestedRejectsWiderThanComputed() {
        // LOW 最严、HIGH 最宽：计算 MEDIUM 时请求 HIGH 是放宽，必须拒绝
        assertThatThrownBy(() -> RiskTier.parseRequested("HIGH", RiskTier.MEDIUM))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("riskLevel 不得宽于系统计算的等级 MEDIUM");
        assertThatThrownBy(() -> RiskTier.parseRequested("MEDIUM", RiskTier.LOW))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("不得宽于系统计算的等级 LOW");
    }

    @Test
    void parseRequestedAcceptsEqualOrStricter() {
        assertThat(RiskTier.parseRequested("MEDIUM", RiskTier.MEDIUM)).isEqualTo(RiskTier.MEDIUM);
        // 请求比计算等级更严：采纳
        assertThat(RiskTier.parseRequested("LOW", RiskTier.MEDIUM)).isEqualTo(RiskTier.LOW);
        assertThat(RiskTier.parseRequested(" low ", RiskTier.MEDIUM)).isEqualTo(RiskTier.LOW);
    }

    @Test
    void parseRequestedRejectsUnknownValue() {
        assertThatThrownBy(() -> RiskTier.parseRequested("EXTREME", RiskTier.HIGH))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("riskLevel 取值非法");
    }

    @Test
    void stricterPicksLowerOrdinal() {
        assertThat(RiskTier.stricter(RiskTier.HIGH, RiskTier.LOW)).isEqualTo(RiskTier.LOW);
        assertThat(RiskTier.stricter(null, RiskTier.MEDIUM)).isEqualTo(RiskTier.MEDIUM);
        assertThat(RiskTier.stricter(RiskTier.MEDIUM, null)).isEqualTo(RiskTier.MEDIUM);
    }
}
