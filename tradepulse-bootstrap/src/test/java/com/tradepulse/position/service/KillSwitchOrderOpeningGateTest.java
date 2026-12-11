package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Optional;

import org.junit.jupiter.api.Test;

import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.repo.RiskStateRepository;

/** 熔断 / 冷静期开仓闸门的放行与拦截规则（设计 §6）。 */
class KillSwitchOrderOpeningGateTest {

    private static final Long ACCOUNT_ID = 7L;
    private static final String INSTRUMENT_ID = "CN:SPOT:000001.SZ";

    private final RiskStateRepository riskStateRepository = mock(RiskStateRepository.class);
    private final PositionRepository positionRepository = mock(PositionRepository.class);
    private final KillSwitchOrderOpeningGate gate =
            new KillSwitchOrderOpeningGate(riskStateRepository, positionRepository);

    private RiskState givenState(RiskState state) {
        when(riskStateRepository.findById(ACCOUNT_ID)).thenReturn(Optional.of(state));
        return state;
    }

    private static RiskState killedState(String reason) {
        RiskState state = RiskState.initial(ACCOUNT_ID);
        state.setKillTriggeredAt(Instant.now());
        state.setKillReason(reason);
        return state;
    }

    private static RiskState cooldownState(Instant cooldownUntil) {
        RiskState state = RiskState.initial(ACCOUNT_ID);
        state.setCooldownUntil(cooldownUntil);
        return state;
    }

    private void givenHolding(String quantity) {
        when(positionRepository.findAllByAccountIdAndInstrumentId(ACCOUNT_ID, INSTRUMENT_ID))
                .thenReturn(List.of(
                        new Position(ACCOUNT_ID, INSTRUMENT_ID, new BigDecimal(quantity), new BigDecimal("10.5"), null)));
    }

    @Test
    void healthyAccount_allowsAnyOrder() {
        givenState(RiskState.initial(ACCOUNT_ID));

        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("100"), null, null)).isNull();
        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("9999"), null, null)).isNull();
    }

    @Test
    void missingState_allowsAnyOrder() {
        when(riskStateRepository.findById(ACCOUNT_ID)).thenReturn(Optional.empty());

        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("100"), null, null)).isNull();
    }

    @Test
    void killed_blocksBuy() {
        givenState(killedState("日内回撤超限"));

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("100"), null, null);

        assertThat(reason).contains("账户已熔断").contains("日内回撤超限").contains("只允许减仓");
    }

    @Test
    void killed_allowsSellWithinHolding() {
        givenState(killedState("日内回撤超限"));
        givenHolding("100");

        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("100"), null, null)).isNull();
        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("50"), null, null)).isNull();
    }

    @Test
    void killed_blocksSellExceedingHolding() {
        givenState(killedState("日内回撤超限"));
        givenHolding("100");

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("150"), null, null);

        assertThat(reason).contains("账户已熔断").contains("只允许减仓");
    }

    @Test
    void killed_blocksSellWithoutPosition() {
        givenState(killedState("日内回撤超限"));

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("10"), null, null);

        assertThat(reason).contains("账户已熔断").contains("只允许减仓");
    }

    @Test
    void cooldown_blocksBuy_butAllowsReducingSell() {
        givenState(cooldownState(Instant.now().plusSeconds(3600)));
        givenHolding("100");

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("100"), null, null);
        assertThat(reason).contains("账户处于冷静期至").contains("禁止开新仓");

        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("100"), null, null)).isNull();
        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("40"), null, null)).isNull();
    }

    @Test
    void cooldown_blocksSellExceedingHolding() {
        givenState(cooldownState(Instant.now().plusSeconds(3600)));
        givenHolding("100");

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("120"), null, null);

        assertThat(reason).contains("账户处于冷静期至").contains("禁止开新仓");
    }

    @Test
    void expiredCooldown_allowsAnyOrder() {
        givenState(cooldownState(Instant.now().minusSeconds(1)));

        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("100"), null, null)).isNull();
        assertThat(gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("9999"), null, null)).isNull();
    }

    @Test
    void killed_withBlankReason_usesFallbackText() {
        givenState(killedState("  "));

        String reason = gate.blockReason(ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("1"), null, null);

        assertThat(reason).contains("账户已熔断：未记录，只允许减仓");
    }

    /** 显式 CLOSE 放行：买入平空、卖出平多都不查持仓（需求 A12）。 */
    @Test
    void killed_allowsExplicitCloseBothDirections() {
        givenState(killedState("日内回撤超限"));

        assertThat(gate.blockReason(
                ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("999"), "CLOSE", "SHORT")).isNull();
        assertThat(gate.blockReason(
                ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("999"), "CLOSE", "LONG")).isNull();
    }

    /** 显式 OPEN 的卖出不因持有多头被当成减仓：即便数量小于持有量也被拦截。 */
    @Test
    void killed_blocksExplicitOpenSellDespiteHolding() {
        givenState(killedState("日内回撤超限"));
        givenHolding("100");

        String reason = gate.blockReason(
                ACCOUNT_ID, INSTRUMENT_ID, "SELL", new BigDecimal("10"), "OPEN", "SHORT");

        assertThat(reason).contains("账户已熔断").contains("只允许减仓");
    }

    /** 冷静期内显式 CLOSE 同样放行。 */
    @Test
    void cooldown_allowsExplicitClose() {
        givenState(cooldownState(Instant.now().plusSeconds(3600)));

        assertThat(gate.blockReason(
                ACCOUNT_ID, INSTRUMENT_ID, "BUY", new BigDecimal("10"), "CLOSE", "SHORT")).isNull();
    }
}
